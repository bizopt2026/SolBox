"""제안 건 도우미."""
from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import TYPE_CHECKING

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session, selectinload

from app import business_types as bts, candidates, checks, money, ontology, past_results, ui
from app.checks import NO_EVIDENCE_NOTE as NO_SOURCE_NOTE, check_kind  # noqa: F401  (다른 곳에서 여기서 불러다 쓴다)
from app.models import AIJob, CustomerNeed, Proposal, Solution, User

if TYPE_CHECKING:
    from app.ai.proposal_tasks import DirectionsOut, Outline

log = logging.getLogger(__name__)

MAX_DIRECTIONS = 3
SLIDE_KINDS = tuple(ontology.SLIDE_KINDS)  # 정의는 ontology
CK = ontology.CHECK_KINDS
MAX_STEPS = 5
MAX_STEP_TASKS = 2  # 단계마다 적는 하는 일 수
MAX_SLIDES = 16  # 구성안 장 수 상한 (목차·간지는 서버가 더하므로 세지 않는다, 제안서 스킬 3)
NO_COLUMNS = "표의 열 이름을 입력해 주세요."
VISUAL_TEXT_FIELDS = ("chart_type", "unit", "note", "diagram_type", "center", "axis_x", "axis_y")  # 시각 자료 장의 한 줄 칸 (베타 AG)
_NUMBER = re.compile(r"[-+]?\d+(?:\.\d+)?")
_QUADRANT_ALIASES = {
    "왼쪽위": "왼쪽 위", "좌상": "왼쪽 위", "좌측상단": "왼쪽 위", "1": "왼쪽 위",
    "오른쪽위": "오른쪽 위", "우상": "오른쪽 위", "우측상단": "오른쪽 위", "2": "오른쪽 위",
    "왼쪽아래": "왼쪽 아래", "좌하": "왼쪽 아래", "좌측하단": "왼쪽 아래", "3": "왼쪽 아래",
    "오른쪽아래": "오른쪽 아래", "우하": "오른쪽 아래", "우측하단": "오른쪽 아래", "4": "오른쪽 아래",
}


def parse_number(value) -> int | float | None:
    """그래프 값 하나를 숫자로 읽는다 (`1,200`·`"2"`·`3.5`). 숫자가 아니면 None. 단위가 붙은 글(`2주`)은 숫자가 아니다: 단위는 `unit` 칸에 쓴다."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip().replace(",", "")
        if len(text) > 30 or not _NUMBER.fullmatch(text):
            return None
        number = float(text)
    if not math.isfinite(number) or abs(number) >= 1e15:
        return None
    return int(number) if number == int(number) else number


def number_text(value) -> str:
    """그래프 값을 편집 칸에 보일 글로 (`2.0` 이 아니라 `2`)."""
    number = parse_number(value)
    return "" if number is None else str(number)


def matrix_quadrant(text: str) -> str | None:
    """2×2 도식의 자리 이름을 맞춘다 (`우상`·`오른쪽위`·`2` → `오른쪽 위`). 빈 글은 빈 글, 모르는 글은 None."""
    key = "".join(str(text or "").split())
    if not key:
        return ""
    return _QUADRANT_ALIASES.get(key)


# ---- 대상 종류 (베타 W): 특정 고객 / 여러 고객(대상 그룹). 규칙은 여기 한 곳이고 라우터·프롬프트·제안서·목록이 이 함수들을 쓴다 ----

def is_group(p: Proposal) -> bool:
    """여러 고객 제안인가. (모르는 값은 특정 고객으로 본다: 옛 행·깨진 값)"""
    return p.target_kind == ontology.PROPOSAL_TARGET_GROUP


def normalize_group_name(raw: str) -> str:
    """대상 그룹 이름: 줄바꿈·연속 공백을 한 칸으로. 한 줄 글이라 AI 프롬프트에도 그대로 적을 수 있다."""
    return " ".join(str(raw or "").split())


def target_name(p: Proposal) -> str:
    """제안서 표지·제목·목록·AI 프롬프트에 쓰는 대상 이름: 특정 고객은 고객 이름, 여러 고객은 대상 그룹 이름. 비어 있거나 None 이 되는 일이 없다."""
    if is_group(p):
        return normalize_group_name(p.group_name) or "(대상 그룹 이름 없음)"
    return p.customer.name if p.customer is not None and p.customer.name else "(고객 없음)"


def target_search_names(p: Proposal) -> list[str]:
    """목록 검색이 보는 이름들: 특정 고객은 고객 이름, 여러 고객은 그룹 이름과 붙인 고객들의 이름."""
    if is_group(p):
        return [normalize_group_name(p.group_name), *(c.name for c in p.group_customers)]
    return [p.customer.name] if p.customer is not None else []


def candidate_condition(extra_ids):
    """제안 후보 규칙 (한 곳): 보류가 아닌 모든 단계의 솔루션 + 제안 건에 직접 추가한 솔루션 (`extra_solution_ids`)."""
    cond = and_(Solution.stage != ontology.STAGE_HOLD, Solution.candidate_since.is_(None))  # 리서치 자료는 직접 더한 것만
    ids = [i for i in (extra_ids or []) if isinstance(i, int)]
    return or_(cond, Solution.id.in_(ids)) if ids else cond


def _base_candidates(db: Session, p: Proposal) -> list[Solution]:
    ids = [i for i in (p.extra_solution_ids or []) if isinstance(i, int)]
    return list(db.scalars(select(Solution).where(candidate_condition(ids)).options(selectinload(Solution.business_types)).order_by(Solution.name, Solution.id).execution_options(**candidates.WITH)))


SAME_FIELD_CAP = 10  # 우선 검토 묶음에 넣는 "니즈와 분야가 같은 솔루션" 수


def priority_groups(db: Session, p: Proposal, candidates: list[Solution] | None = None) -> list[dict]:
    """제안 후보 중 앞에 둘 솔루션 묶음 (순서대로): 영업기회의 검토 솔루션, 그 영업기회의 BM 의 솔루션
    (영업기회가 없으면 프로젝트가 따르는 BM 의 솔루션). 여러 고객 제안은 신규 사업으로 삼은 BM 의 솔루션 한 묶음뿐이다.
    영업기회가 있으면 마지막에 그 영업기회에 묶은 고객 니즈와 분야가 같은 솔루션이 온다. 각 묶음은 {"reason": 글, "solutions": [...]} (이름순, 앞 묶음에 든 것은 뺀다).
    후보가 아닌 솔루션(보류인데 직접 추가하지 않은 것)은 넣지 않는다: 후보의 집합은 `candidate_condition` 그대로다."""
    pool = {s.id: s for s in (candidates if candidates is not None else _base_candidates(db, p))}
    wanted = p.business_type_codes
    group = is_group(p)
    opp = None if group else p.opportunity  # 여러 고객 제안은 영업기회·프로젝트가 없고, 신규 사업(BM)의 솔루션이 앞선다
    bm = p.bm if group else (opp.bm if opp is not None else (p.project.bm if p.project is not None else None))
    sources = []
    if group:
        if bm is not None:
            sources.append((f"신규 사업 {ontology.label('bm')} '{bm.name}' 의 솔루션", bm.solutions))
        bm = None
    if opp is not None:
        sources.append((f"{ontology.label('opportunity')} '{opp.name}' 의 {ontology.prop('opportunity', 'solutions')}", opp.solutions))
    if bm is not None:
        owner = f"{ontology.label('opportunity')}의" if opp is not None else f"{ontology.label('project')}가 따르는"
        sources.append((f"{owner} {ontology.label('bm')} '{bm.name}' 의 솔루션", bm.solutions))
    if opp is not None:
        sources.append((f"{ontology.label('opportunity')}에 묶은 고객 니즈와 분야가 같은 솔루션 (분야로만 맞춘 것)", _same_field_as_needs(db, opp, pool)))
    groups, placed = [], set()
    for reason, solutions in sources:
        picked = [s for s in sorted(solutions, key=lambda s: (s.name, s.id)) if s.id in pool and s.id not in placed]
        if picked:
            placed.update(s.id for s in picked)
            groups.append({"reason": reason, "solutions": bts.prefer_supporting([pool[s.id] for s in picked], wanted)})  # 베타 Y: 묶음 안에서 고른 사업방식을 지원하는 솔루션이 먼저
    return groups


def _same_field_as_needs(db: Session, opp, pool: dict[int, Solution]) -> list[Solution]:
    """영업기회에 묶은 니즈와 같은 분야인 후보, 많이 진행된 단계부터 `SAME_FIELD_CAP` 개까지 (한 분야에 솔루션이 많아도 앞줄이 길어지지 않게).
    리서치 자료는 직접 더했어도 여기서는 세지 않는다. 니즈 상세의 "맞춰 볼 솔루션"(`matching.py`)과 같은 기준이다."""
    fields = set(db.scalars(select(CustomerNeed.field_id).where(CustomerNeed.opportunity_id == opp.id, CustomerNeed.field_id.is_not(None))))
    if not fields:
        return []
    flow = {code: n for n, code in enumerate(ontology.STAGE_FLOW)}
    same = [s for s in pool.values() if s.field_id in fields and not candidates.is_candidate(s)]
    return sorted(same, key=lambda s: (-flow.get(s.stage, -1), s.name, s.id))[:SAME_FIELD_CAP]


def candidate_solutions(db: Session, p: Proposal) -> list[Solution]:
    """제안에 조합할 수 있는 솔루션: 집합은 `candidate_condition` 이 정한다. 순서만 영업기회의 검토 솔루션 → BM 의 솔루션 → 나머지(이름순).
    베타 Y: 각 묶음 안에서(나머지 포함) 제안 건의 검토 사업방식을 하나라도 지원하는 솔루션이 먼저 온다 (안정 정렬, 아무것도 빼지 않는다)."""
    base = _base_candidates(db, p)
    front = [s for g in priority_groups(db, p, base) for s in g["solutions"]]
    first = {s.id for s in front}
    return front + bts.prefer_supporting([s for s in base if s.id not in first], p.business_type_codes)


def display_title(p: Proposal) -> str:
    return p.title or plain_title(p)


def plain_title(p: Proposal) -> str:
    """대상 이름으로 지은 제목 (제목이 아직 없거나, AI가 지은 제목을 고객에게 보일 수 없을 때: `materials.customer_title`)."""
    if is_group(p):
        return f"{target_name(p)} 제안"
    if p.project is not None:
        # 프로젝트 이름에 고객 이름이 이미 들어 있으면 앞에 다시 붙이지 않는다 ("한빛병원 · 한빛병원 냉방 …" 이 되지 않게, 베타 점검 2026-11-27)
        who = target_name(p)
        return f"{p.project.name} 제안" if who and who in p.project.name else f"{who} · {p.project.name} 제안"
    return f"{target_name(p)} 제안"


KEYWORDS_SHOWN = 3  # 고객 목록 "제안한 솔루션" 칸에 이름으로 보이는 개수 (나머지는 "외 N개")


def keywords_by_customer(db: Session, customer_ids) -> dict[int, list[str]]:
    """고객마다 제안한 것의 짧은 이름표 (고객 목록 "제안한 솔루션" 칸). 질의 둘.

    특정 고객 제안(R12)과 그 고객이 든 여러 고객 제안의 솔루션(R14) 이름을 최근 제안 건부터, 겹치지 않게 모은다.
    아직 방향을 고르지 않아 솔루션이 비어 있는 제안 건은 제안 건 이름으로 대신한다 (무엇을 제안했는지 최소한은 남도록)."""
    from app.models import proposal_customers

    ids = list(dict.fromkeys(customer_ids))
    if not ids:
        return {}
    pairs = [(cid, pid) for cid, pid in db.execute(select(Proposal.customer_id, Proposal.id).where(Proposal.customer_id.in_(ids)))]
    pairs += [(cid, pid) for cid, pid in db.execute(select(proposal_customers.c.customer_id, proposal_customers.c.proposal_id)
                                                    .where(proposal_customers.c.customer_id.in_(ids)))]
    if not pairs:
        return {}
    props = {p.id: p for p in db.scalars(select(Proposal).where(Proposal.id.in_({pid for _, pid in pairs}))
                                         .options(selectinload(Proposal.solutions), selectinload(Proposal.project), selectinload(Proposal.customer)))}
    out: dict[int, list[str]] = {}
    for cid, pid in sorted(pairs, key=lambda x: (props[x[1]].created_at or datetime.min, x[1]), reverse=True):
        p = props[pid]
        names = sorted((s.name for s in p.solutions if s.name), key=str.casefold) or [display_title(p)]
        words = out.setdefault(cid, [])
        words.extend(n for n in names if n not in words)
    return out


def _source_file(root: Path, source: str) -> Path | None:
    """출처 경로 하나가 가리키는 지식 폴더 안의 실제 파일. 폴더 밖·절대 경로·없는 파일은 None."""
    rel = source.strip().replace("\\", "/")
    parts = PurePosixPath(rel).parts  # `./` 와 중복 `/` 는 여기서 정리된다
    usable = (
        rel != "" and "\x00" not in rel
        and not rel.startswith("/") and not PureWindowsPath(rel).is_absolute() and not any(":" in part for part in parts)
        and ".." not in parts
    )
    if not usable:
        return None
    try:
        current = rel  # 저장된 글자는 그대로 두고, 확인할 때만 지금의 사본 경로로 읽는다 (옛 `businesses/N.md` 는 `projects/N.md`)
        if (parsed := ontology.parse_rel(rel)) is not None:
            current = ontology.rel_path(parsed[0], **parsed[1])
        target = (root / current).resolve()
        return target if target.is_relative_to(root) and target.is_file() else None
    except (OSError, ValueError, KeyError):
        return None


def check_sources(knowledge_dir: Path, sources: list[str]) -> tuple[list[str], list[str]]:
    """출처 경로를 (존재하는 것, 존재하지 않는 것) 으로 나눈다. 지식 폴더 밖을 가리키는 경로는 없는 것으로 본다."""
    root = Path(knowledge_dir).resolve()
    found: list[str] = []
    missing: list[str] = []
    for source in sources:
        if _source_file(root, source) is not None:
            found.append(PurePosixPath(source.strip().replace("\\", "/")).as_posix())
        else:
            missing.append(source)
    return found, missing


# ---- 출처 글의 숫자 (정확성 원칙: 자료에 없는 수치를 고객 글에 두지 않는다, 2026-12-11) ----
# 읽는 대로 적은 금액은 숫자 하나로 바꾸고("1억 2천만 원" = "1.2억", `money.one_number`) 쉼표를 떼어(`_numbers`) 견준다. 그 밖의 단위 바꿈("1.2억"과 "12,000만")은 맞추지 않는다: 바꿔 쓴 값은 확인할 점으로 남고 사람이 본다.
# 주장으로 보지 않는 숫자: 10 이하의 정수(항목 수·단계·순서), 연도(1900~2100), 날짜 꼴(`2027.03.02`·`2026-12`·`2027년`·`12월 3일`), `24시간`·`24/7`·`365일`.
_NOT_CLAIM = re.compile(
    r"(?<![\d.,])(?:19|20)\d{2}\s*[./-]\s*(?:0?[1-9]|1[0-2])(?!\d)(?:\s*[./-]\s*\d{1,2}(?!\d))?"
    r"|(?<![\d.,])\d{4}\s*년|(?<![\d.,])\d{1,2}\s*월(?:\s*\d{1,2}\s*일)?"
    r"|(?<![\d.,])24\s*(?:시간|[/x×]\s*7)|(?<![\d.,])365\s*일"
)
SOURCE_READ_MAX = 2_000_000  # 출처 파일 하나에서 숫자를 찾는 글자 수 상한


def _claim_numbers(texts: list[str]) -> list[str]:
    """고객 글 속에서 출처로 확인할 숫자 (나온 순서, 중복 없이)."""
    out: list[str] = []
    for text in texts:
        for m in _REVIEW_NUMBER.findall(_COUNT_WORD.sub("", _NOT_CLAIM.sub(" ", money.one_number(str(text or ""))))):
            n = next(iter(_numbers([m])), "")
            if not n or n in out:
                continue
            if n.isdigit() and (int(n) <= 10 or (len(n) == 4 and 1900 <= int(n) <= 2100)):
                continue
            out.append(n)
    return out


def _source_numbers(knowledge_dir: Path, sources: list[str], cache: dict | None = None) -> set[str]:
    """출처 파일들의 글에 든 숫자 (`_numbers` 와 같은 모양). 읽지 못한 파일은 건너뛴다."""
    root = Path(knowledge_dir).resolve()
    cache = {} if cache is None else cache
    found: set[str] = set()
    for source in sources:
        if source not in cache:
            path = _source_file(root, source)
            try:
                text = path.read_text(encoding="utf-8", errors="replace")[:SOURCE_READ_MAX] if path else ""
            except OSError:
                text = ""
            cache[source] = _numbers(text.splitlines())
        found |= cache[source]
    return found


def unverified_numbers(texts: list[str], knowledge_dir: Path, sources: list[str], cache: dict | None = None) -> list[str]:
    """고객 글의 숫자 중 출처 파일 글에 없는 것 (나온 순서). 출처가 없으면 빈 목록: 출처 없는 글은 다른 규칙(근거 자료 없음)이 본다."""
    if not sources:
        return []
    claims = _claim_numbers(texts)
    if not claims:
        return []
    have = _source_numbers(knowledge_dir, sources, cache)
    return [n for n in claims if n not in have]


NUMBER_NOTE_MAX = 5  # 확인할 점 한 줄에 적는 숫자 개수


# ---- 규격별 가격 (2026-12-30): 서로 다른 규격의 최저값과 최고값을 이어 "80~150만 원" 처럼 자료에 없는 범위를 만들지 않는다 ----
_AMOUNT = r"\d[\d,]*(?:\.\d+)?"
_MONEY = r"(?:[천백십]?만|억|천|백만)?\s*원"
_PRICE_RANGE = re.compile(rf"(?<![\d.,])({_AMOUNT})\s*(?:[천백십]?만|억|천|백만)?\s*원?\s*[~∼～]\s*({_AMOUNT})(?![\d.,]*\s*(?:개월|주|일|년|월|시간|분|명|인치|%))\s*({_MONEY})?")
_PRICE_WORD = re.compile(r"가격|단가|금액|요금|비용|견적|구축비|설치비|이용료|사용료|월정액|[\d만억천]\s*원(?![장소칙격])")
_PRICE_ONE = re.compile(rf"(?<![\d.,~∼～])({_AMOUNT})\s*{_MONEY}(?!\s*[~∼～])")
_SPEC = re.compile(r"(?<![\d.,A-Za-z])(?:\d+(?:\.\d+)?\s*(?:인치|kWh|kW|MW|TB|GB|mm|cm|평|채널|회선|포트|구역|\"|″)|\d+\s*[A-Z]{1,3}/[A-Z]{1,3}|[A-Z]{1,6}-?\d{1,5}[A-Z]?)(?![A-Za-z\d])")


def _norm_number(text: str) -> str:
    return next(iter(_numbers([text])), "")


def _specs(text: str) -> set[str]:
    """글 속 규격 이름 (`43인치`, `100kW`, `3A/C`, `AB-200`): 빈칸을 떼고 견준다."""
    return {re.sub(r"\s+", "", m).replace("″", "인치").replace('"', "인치").casefold() for m in _SPEC.findall(text)}


def _fact_lines(slide: dict) -> list[str]:
    """규격과 가격이 함께 적히는 단위: 표는 행 하나, 핵심 수치는 하나, 나머지는 줄 하나."""
    rows = [" ".join(str(c) for c in row) for row in slide.get("rows") or []]
    kpis = [" ".join(str(i.get(k) or "") for k in ("label", "value", "unit", "note")) for i in slide.get("kpis") or [] if isinstance(i, dict)]
    return [money.one_number(t) for t in _visible_texts({**slide, "rows": [], "kpis": []}) + rows + kpis if t.strip()]


def _source_lines(knowledge_dir: Path, sources: list[str], cache: dict) -> list[str]:
    root = Path(knowledge_dir).resolve()
    out: list[str] = []
    for source in sources:
        key = ("lines", source)
        if key not in cache:
            path = _source_file(root, source)
            try:
                text = path.read_text(encoding="utf-8", errors="replace")[:SOURCE_READ_MAX] if path else ""
            except OSError:
                text = ""
            cache[key] = [money.one_number(line) for line in text.splitlines() if any(ch.isdigit() for ch in line)]
        out += cache[key]
    return out


def _line_ranges(line: str) -> list[tuple[str, str]]:
    return [(_norm_number(a), _norm_number(b)) for a, b, _ in _PRICE_RANGE.findall(line)]


def _line_pairs(line: str) -> set[tuple[str, str]]:
    """한 줄에서 이웃한 두 수 (표에서 최저·최고가 다른 칸에 적힌 경우까지 한 범위로 본다)."""
    values = [_norm_number(m) for m in _REVIEW_NUMBER.findall(line)]
    return set(zip(values, values[1:]))


def price_spec_notes(slide: dict, knowledge_dir: Path, sources: list[str], cache: dict | None = None) -> list[str]:
    """고객 글의 가격이 자료의 규격별 가격과 다르게 섞였으면 확인할 점을 돌려준다.
    1) 범위의 두 값은 자료에 있는데 그 둘이 한 범위로 적힌 줄이 없다 (두 규격을 섞은 범위).
    2) 규격 이름과 함께 적은 가격이 자료에서는 다른 규격의 줄에 있다.
    값 자체가 자료에 없으면 여기서 보지 않는다 (`unverified_numbers` 가 알린다). 출처가 없으면 빈 목록."""
    lines = [t for t in _fact_lines(slide) if _PRICE_WORD.search(t)]
    if not sources or not lines:
        return []
    cache = {} if cache is None else cache
    source_lines = _source_lines(knowledge_dir, sources, cache)
    have = _source_numbers(knowledge_dir, sources, cache)
    notes: list[str] = []
    for text in lines:
        specs = _specs(text)
        for a, b in _line_ranges(text):
            if not {a, b} <= have:
                continue
            hit = [x for x in source_lines if (a, b) in _line_pairs(x)]
            if not hit:
                near = list(dict.fromkeys(f"{x}~{y}" for line in source_lines for x, y in _line_ranges(line) if a in (x, y) or b in (x, y)))
                notes.append(checks.price_mixed(f"{a}~{b}", near[:PRICE_NEAR_MAX]))
            elif specs and not any(specs & _specs(x) for x in hit) and any(specs & _specs(x) and _line_ranges(x) for x in source_lines):
                right = list(dict.fromkeys(f"{x}~{y}" for line in source_lines if specs & _specs(line) for x, y in _line_ranges(line)))
                notes.append(checks.price_mixed(f"{a}~{b}", right[:PRICE_NEAR_MAX]))
        if len(specs) != 1:  # 규격이 여럿이면 어느 값이 어느 규격의 것인지 글만으로 정할 수 없다
            continue
        for m in _PRICE_ONE.findall(text):
            n = _norm_number(m)
            hit = [x for x in source_lines if n in _numbers([x]) and _specs(x)]
            if not n or not hit or any(specs & _specs(x) for x in hit):
                continue
            right = list(dict.fromkeys(_norm_number(v) for line in source_lines if specs & _specs(line) for v in _PRICE_ONE.findall(line)))
            if right:
                notes.append(checks.price_mixed(n, right[:PRICE_NEAR_MAX]))
    return _unique(notes)


PRICE_NEAR_MAX = 3  # 확인할 점에 적는 자료의 가격 개수


def clean_directions(db: Session, p: Proposal, out: "DirectionsOut", knowledge_dir: Path) -> list[dict]:
    """AI가 만든 방향을 저장용 목록으로 바꾼다. 후보에 없는 솔루션과 확인되지 않은 출처는 빼고 `needs_check` 에 남긴다."""
    names = {s.id: s.name for s in candidate_solutions(db, p)}
    cache: dict = {}  # 출처 파일의 숫자 (같은 파일을 한 번만 읽는다)
    cleaned: list[dict] = []
    for d in out.directions:
        needs_check = [n for n in d.needs_check if n.strip()]
        solutions: list[dict] = []
        unknown = False
        for sol in d.solutions:
            if sol.solution_id not in names:
                unknown = True
            elif all(x["solution_id"] != sol.solution_id for x in solutions):
                solutions.append({"solution_id": sol.solution_id, "name": names[sol.solution_id], "role": sol.role})
        if unknown:
            needs_check.append(checks.UNKNOWN_SOLUTION_NOTE)
        if not solutions:
            continue
        rationale: list[dict] = []
        for ev in d.rationale:
            found, missing = check_sources(knowledge_dir, ev.sources)
            needs_check.extend(checks.source_unverified(m) for m in missing)
            if not found:
                needs_check.append(checks.no_evidence(ev.text))
            elif nums := unverified_numbers([ev.text], knowledge_dir, found, cache):
                needs_check.append(checks.number_unverified(nums[:NUMBER_NOTE_MAX]))
            rationale.append({"text": ev.text, "sources": found})
        if not d.rationale:
            needs_check.append(checks.no_evidence())
        # 기대 효과의 숫자는 이 방향의 근거 출처 글에 있어야 한다. 없으면 확인할 점과 화면 배지 ("출처 없음")
        cited = list(dict.fromkeys(src for ev in rationale for src in ev["sources"]))
        effects = [e for e in d.effects if isinstance(e, str)]
        unverified_effects = [e for e in effects if _claim_numbers([e]) and (not cited or unverified_numbers([e], knowledge_dir, cited, cache))]
        needs_check.extend(checks.effect_unverified(e) for e in unverified_effects)
        bt = d.business_type.strip() if isinstance(d.business_type, str) else ""
        cleaned.append({
            "title": d.title, "summary": d.summary, "solutions": solutions, "rationale": rationale,
            "effects": effects, "unverified_effects": unverified_effects, "needs_check": needs_check,
            "business_type": bt if bt in ontology.BUSINESS_TYPES else "",  # 이 방향이 전제하는 사업방식 (목록에 없는 값은 버린다: 오류가 아니다)
        })
    return cleaned[:MAX_DIRECTIONS]


def number_sources(direction: dict) -> dict:
    """방향 카드의 출처에 번호를 붙인다. 같은 경로는 카드 안에서 같은 번호(처음 나온 순서).
    `{"rationale": [{"text", "refs": [1, 2]}], "sources": [경로, ...]}` — 출처 없는 근거는 refs 가 빈 목록."""
    order: list[str] = []
    rationale = []
    for ev in direction.get("rationale") or []:
        if not isinstance(ev, dict):
            continue
        refs: list[int] = []
        for path in ev.get("sources") or []:
            if not isinstance(path, str):
                continue
            if path not in order:
                order.append(path)
            n = order.index(path) + 1
            if n not in refs:
                refs.append(n)
        rationale.append({"text": ev.get("text") or "", "refs": refs})
    return {"rationale": rationale, "sources": order}


def slide_sources(slide: dict) -> list[str]:
    """한 장의 출처 경로. 같은 경로는 한 번만, 처음 나온 순서대로. 장 카드의 출처 번호가 이 순서를 따른다."""
    return list(dict.fromkeys(x for x in slide.get("sources") or [] if isinstance(x, str)))


def _strip_list(items: list[str]) -> list[str]:
    return [x for x in (i.strip() for i in items) if x]


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


# 고객에게 보이는 글에 섞인 "작성자에게 하는 말"을 알아보는 작고 보수적인 규칙: 줄에 분명한 지시 표지가 있을 때만 본다.
# "AI가 초안을 작성", "한계를 보완", "책임 범위를 명시", "○○시청 도입 사례" 같은 보통 문구는 동사만으로는 건드리지 않는다.
# 이 규칙은 어림이다. 한 줄을 분명한 규칙으로 가를 수 없으면 슬라이드에 둔다 (내부 검토용 PPT 와 확인할 점 상자가 안전망).
# 고객 쪽 일이 대상이면("네트워크 구성 확인 필요", "현장 여건 검토 요망", "제안 내용을 검토해 주시기 바랍니다") 고객 문장이다.
# 고객용 PPT 는 격식체라 지시 꼬리는 "바랍니다"·"필요합니다" 가 정본이고, "바라요"·"필요해요" 도 같이 받는다 (UX 2026-12-02 말투 통일 때 꼬리가 "바라요" 로만 바뀌어 "바랍니다" 를 놓친 회귀를 고침).
#
# 베타 I: `…필요`·`…요망`·`…예정`(`_TAIL`)은 줄 끝의 `<동사> 필요|요망|예정` 앞말(`lead`)로 가른다.
#  - 앞말이 없고 동사가 `확인|작성|기재 …` 뿐이면 작성자 말투("확인 필요", "작성 예정").
#  - 앞말이 한두 낱말이고 그 안에 문서 값 낱말(`_DOC_NEAR`: 금액·수치·일정·사례·출처 …)이나 그림 자리(`_VISUAL`: 로고·사진·도표 …) 또는 담당자 이름("담당자 이름 확인 필요")이 있으면 작성자 말투.
#    그림 자리 낱말이 동사 바로 앞이면 앞말이 넉 낱말까지("도입 사례 사진 추가 예정").
#  - 값을 바꾸라는 `교체|업데이트 필요` 는 앞말이 세 낱말까지("최신 통계 수치로 업데이트 필요").
#  - 앞말이 길면("납품 후 검수 기간 확인 필요", "설치 후 통신 품질 수치 검토 필요", "가격은 별도 견적서에 기재 예정") 고객에게 하는 약속·조건이라 슬라이드에 둔다.
#    길어도 옮기는 분명한 표지: `실제 … 로 교체`, `산출 … 추가|보강 …`, `추후 작성|기재|보완|업데이트 (예정)`, `<문서 값>은 … 후 기재|기입|작성|삽입 예정`("금액은 영업팀 확인 후 기재 예정"; `…에 기재 예정` 은 고객 약속).
#  - `담당자`·`규모` 는 고객 쪽 일에도 흔해("현장 담당자 확인 필요", "도입 규모 검토 필요") 앞말이 없을 때(`담당자 확인 필요`)나 `고객사 담당자`·`담당자 이름` 일 때만 센다.
#  - "이 슬라이드(장·페이지·쪽) 삭제" 는 `슬라이드|장|페이지|쪽` 바로 뒤에 조사만 오고 띄어 쓸 때만 본다 ("해당 장비는", "이 장치는" 은 고객 문장). 사이에 고객·관리자·사용자·직접·`…에서` 가 끼면 고객 문장이다.
# 줄이 아주 길어도 느려지지 않는다: 문서 값 낱말 뒤 `.*` 로 줄 끝을 찾는 규칙(`_DOC_THEN`)은 첫 문서 값 낱말 뒤에서 한 번만 찾고, 나머지는 낱말 단위로 센다.
_V_CORE = r"(?:기재|작성|명시|기입|입력|삽입|보완|수정|확인)"
_V_ASK = r"(?:기재|작성|명시|기입|입력|삽입|보완|수정|확인|추가|첨부)"  # "…바랍니다": 검토는 뺀다 ("귀사의 검토 바랍니다")
_V_WRITE = r"(?:기재|작성|명시|기입|입력|삽입|보완|수정|추가|첨부)"  # "…하세요"·"…할 것": 확인·검토는 뺀다 ("성과를 확인할 것", "앱에서 확인해 주세요")
_V_FILL = r"(?:기재|작성|명시|기입|입력|삽입|보완|수정|확인|추가|첨부|보강|업데이트|교체|포함|제시|검토)"  # 문서 값이 대상일 때
_V_FILL_NR = r"(?:기재|작성|명시|기입|입력|삽입|보완|수정|확인|추가|첨부|보강|업데이트|교체|포함|제시)"  # `_V_FILL` 에서 "검토" 를 뺀 것 (하세요·할 것 꼴)
_DOC = r"(?:총액|금액|수치|절감률|가격표?|단가|견적|예산|일정|기간|날짜|비율|건수|수량|통계|실적|사례|레퍼런스|근거|내용|출처|고객사명|고객명|담당자|시기|규모)"
_DOC_NEAR = r"(?:총액|금액|수치|절감률|가격표?|단가|견적|예산|일정|기간|날짜|비율|건수|수량|통계|실적|사례|레퍼런스|근거|내용|출처|고객사명|고객명|시기)"
_VISUAL = r"(?:로고|그림|도표|스크린샷|이미지|사진|차트|그래프|도면|아이콘)"
_NOTE_VERB = r"(?:기재|작성|명시|기입|입력|삽입|보완|수정|확인|재확인|검증|추가|첨부|보강|업데이트|교체|포함|제시|검토)"
_PLAN_VERBS = frozenset({"작성", "기재", "기입", "삽입", "추가", "업데이트", "보완", "교체", "수정"})
_TAIL = re.compile(rf"(?<!\S)(?P<verb>{_NOTE_VERB})\s*(?P<end>(?:이\s*)?필요(?:함|합니다|해요)?|요망|요|예정)$")
_DOC_NEAR_WORD = re.compile(rf"{_DOC_NEAR}\S{{0,2}}$")
_VISUAL_WORD = re.compile(rf"{_VISUAL}\S{{0,2}}$")
# 도면·사진·이미지 같은 그림 낱말은 현장·설치·건물 같은 장소 낱말이 앞에 있으면("현장 도면 확인 필요", "CCTV 이미지 확인 필요") 고객 쪽 일이라 센 그림 자리로 보지 않는다.
_SITE_WORD = re.compile(r"(?:현장|설치|위치|건물|시설|매장|CCTV|카메라|공장|시공|실사|층|사무실|전산실|서버실|기존|장비|센서)")
# "모든 앞말이 문서 값 낱말" 규칙에 쓰는 낱말: 문서 값 낱말·ROI 같은 약어·수량("30%는", "2건")
_DOC_ONLY_WORD = re.compile(rf"(?:(?:{_DOC_NEAR}|ROI|KPI|TCO|BEP)\S{{0,2}}|[\d.,]+\s*(?:%|건|개|곳|원|만원|억원|억|천원|배)\S{{0,2}})$")
_DEICTIC_ONE = frozenset({"이", "위", "위의", "아래", "아래의", "여기", "여기에", "이곳", "이것"})  # `본 계약 기간 …`·`본 견적은 …` 의 `본` 은 고객 문장이 많아 뺐다 (베타 K)
# 지시어 규칙은 고객 쪽 조건·약속 낱말이 든 줄에는 쓰지 않는다 (`위 금액은 VAT 별도이며 계약 시 재확인 필요`, `위 일정은 귀사 사정에 따라 …`)
_DEICTIC_STAY = re.compile(r"귀사|고객사|협의|변동|계약|기준|별도")
_DEICTIC_DOC_PART = re.compile(r"(?:슬라이드|장|페이지|쪽|부분|항목|표)")
_TOPIC_WORD = re.compile(rf"\S*{_DOC_NEAR}(?:은|는)$")
_CONTACT_LEAD = re.compile(r"^(?:(?:고객사|거래처)\s+)?담당자(?:명|\s*(?:이름|성함|연락처))?$")
_LATER_FILL = re.compile(r"(?<!\S)추후\s+(?P<verb>작성|기재|기입|삽입|보완|업데이트|확인)(?:\s*예정)?$")
_REAL_VALUE = re.compile(r"(?<!\S)실제\s+(?P<mid>(?:\S+\s+){0,3}\S*?)(?:으로|로)\s*(?:교체|대체)(?:\s*(?:필요|요망|할\s*것|하세요))?$")
_COMPUTED = re.compile(r"(?<!\S)\S*산출\S*\s")
_SOURCE_NEED = re.compile(r"^(?:(?P<lead>\S+(?:\s+\S+)?)\s+)?(?P<core>출처|근거)(?:\s*자료)?\s*필요$")
_REAL_EXTRA = re.compile(r"(?:데이터|자료|화면|캡처)\S{0,2}$")
_SLIDE_WORD = re.compile(r"(?:슬라이드|장|페이지|쪽)(?:은|는|을|를|에)?$")
_DELETE_TAIL = re.compile(r"(?:삭제|제거)(?:\s*(?:할\s*것|하세요|해\s*주세요|바랍니다|바라요|요망|예정|요))?$")
_CUSTOMER_SIDE = re.compile(r"고객|관리자|사용자|직접|에서")
# 문서 값 낱말 뒤에 `.*` 로 줄 끝 꼴이 오는 규칙: 첫 문서 값 낱말이 끝난 자리부터 한 번만 찾는다 (선형).
_DOC_THEN = tuple(re.compile(p) for p in (
    r"(?:함께|반드시)\s*제시(?:\s*(?:하세요|해\s*주세요|할\s*것))?$",   # "총액과 견적 유효기간을 함께 제시" ("ROI 분석 결과를 함께 제시" 는 고객 문장)
    rf"{_V_FILL_NR}\s*할\s*것$",                                      # "근거를 제시할 것", "가격표를 포함할 것", "근거 자료 보강할 것"
    rf"(?:{_V_FILL_NR}\s*(?:하세요|해\s*주세요)|(?:넣어 주세요|넣어\s*주세요|포함하세요))$",  # "레퍼런스를 포함하세요", "여기에 도입 사례를 넣어 주세요"
))
_DOC_FIRST = re.compile(_DOC)
_PLACEHOLDER = r"(?:○{2,}|O{3,}|△{2,}|□{2,})"
_BLANK = r"(?:○{2,}|△{2,}|□{2,})"  # 칸에 든 자리표시 (라틴 O 는 "담당: OOO 팀" 처럼 이름일 수 있어 뺀다)
AUTHOR_INSTRUCTION_PATTERNS = tuple(re.compile(p) for p in (
    r"(?:함께|반드시)\s*(?:기재|명시|작성)(?:\s*(?:하세요|해\s*주세요|할\s*것))?$",   # "담당자 이름을 함께 기재", "보안 정책을 반드시 명시"
    rf"{_V_WRITE}\s*할\s*것$",                                          # "담당자 연락처를 추가할 것"
    r"^(?:확인|검토)\s*(?:하실\s*|할\s*)?것$",                           # 줄 전체가 "확인할 것"
    r"(?:적을|넣을|쓸)\s*것$",                                           # "도입 사례를 구체적으로 적을 것"
    rf"{_V_ASK}\s*(?:(?:하시기|해\s*주시기)\s*)?(?:바랍니다|바라요)$",  # "자료를 확인하시기 바랍니다"
    r"(?:확인|수정|보완|기재|작성)\s*바람$",                              # "확인 바람"
    rf"^{_V_ASK}\s*요망$|^(?:검토)\s*요망$",                             # "검토 요망" ("현장 여건 검토 요망" 은 고객 문장)
    rf"{_V_WRITE}\s*(?:하세요|해\s*주세요)$",                             # "수치를 입력해 주세요"
    rf"^{_V_CORE}\s*필요$",                                              # 줄 전체가 "확인 필요"
    rf"^(?:도입|구축|계약|착수)\s*전\b(?!.*귀사).*{_V_CORE}\s*필요$",         # "도입 전 네트워크 환경 확인 필요" (앞 묶음이 정한 것; `귀사` 가 든 줄은 고객 쪽 조건이다)
    rf"{_V_CORE}\s*필요\s*[-–—:：(（\[\]]|\[\s*{_V_CORE}\s*필요$",         # "확인 필요: 절감률", "금액 확인 필요 - 견적팀", "확인 필요(영업팀)", 끝의 "[확인 필요]"
    rf"^[\(\[]\s*{_V_CORE}\s*필요\s*[\)\]]",                           # 맨 앞 "[확인 필요]"
    r"^(?:작성|기재|기입|삽입)\s*예정$",                                    # 줄 전체가 "작성 예정"
    r"^(?:TBD|TODO)\s*[:：]",                                            # 맨 앞 "TODO: 수치 확인", "TBD: 일정"
    r"(?:금액|가격|단가|수치|절감률|비용|일정)\s*미정$",                    # "금액 미정"
    r"[\[\(<]\s*(?:TBD|TODO)\s*[\]\)>]|^(?:TBD|TODO)\s*[:：]?$|[:：]\s*(?:TBD|TODO)$|\s(?:TBD|TODO)$",  # 채우지 않은 자리표시 ("TODO 앱 연동", "서비스명: TBD Cloud" 는 고객 문장)
    rf"^[\(\[]?\s*{_PLACEHOLDER}\s*[\)\]]?$",                          # 줄 전체가 "○○" / "(OOO)"
    rf"[:：]\s*[\(\[]?{_BLANK}[\)\]]?\s*[^\s:：]{{0,3}}$",              # "담당자: ○○○", "비용: ○○원"
))
_LINE_TAIL_CHARS = ".。)]!?…"


def _strip_line(text: str) -> str:
    """앞뒤 공백을 떼고 줄 끝의 마침표·닫는 괄호·`!?…` 를 뗀다 (한 번 훑는다: 끝에 공백이 아주 길게 이어져도 선형)."""
    line = text.strip()
    i = len(line)
    while i > 0 and (line[i - 1].isspace() or line[i - 1] in _LINE_TAIL_CHARS):
        i -= 1
    return line[:i]


def _doc_value(word: str, site: bool) -> bool:
    """문서 값 낱말인가 (그림 낱말은 장소 낱말이 앞에 없을 때만)."""
    return _DOC_NEAR_WORD.search(word) is not None or (not site and _VISUAL_WORD.search(word) is not None)


def _real_word(w: str) -> bool:
    """`실제 … 로 교체` 사이의 낱말이 바뀔 값인가: 문서 값·그림 낱말·`데이터|자료|화면|캡처`·`값`."""
    return _DOC_NEAR_WORD.search(w) is not None or _VISUAL_WORD.search(w) is not None or _REAL_EXTRA.search(w) is not None or w.startswith("값")


def _is_real_value(line: str) -> bool:
    """"실제 고객사 수치로 교체", "아래 표는 예시이며 실제 값으로 교체": `실제` 와 `(으)로` 사이에 문서 값 낱말(또는 `값`)이 있을 때만.
    "노후 장비를 실제 운영 장비로 교체", "실제 운영 환경으로 교체" 는 고객 쪽 일이다."""
    m = _REAL_VALUE.search(line)
    return m is not None and any(_real_word(w) for w in m.group("mid").split())


def _is_later_fill(line: str) -> bool:
    """"추후 작성", "수치는 추후 업데이트", "내용 추후 보완": 앞말이 없거나 문서 값 낱말이 든 짧은 앞말일 때만. `추후 확인` 은 앞말이 없을 때만
    ("기능은 추후 업데이트 예정"·"상세 일정은 추후 확인" 은 고객 쪽 약속이다)."""
    m = _LATER_FILL.search(line)
    if m is None:
        return False
    words = line[:m.start()].split()
    if not words:
        return True
    return m.group("verb") != "확인" and len(words) <= 4 and any(_DOC_NEAR_WORD.search(w) for w in words)


def _is_source_need(line: str) -> bool:
    """"출처 필요" 는 앞말이 두 낱말까지면 언제나 작성자 메모다 ("데이터 출처 필요", "인용 출처 필요"). "근거 (자료) 필요" 는 앞말이 없거나 문서 값 낱말 하나일 때만
    ("법적 근거 필요", "증빙 자료 필요", "추가 자료 필요" 는 고객 쪽 일)."""
    m = _SOURCE_NEED.match(line)
    if m is None:
        return False
    lead = m.group("lead")
    return m.group("core") == "출처" or lead is None or _DOC_ONLY_WORD.match(lead) is not None


def _is_note_by_lead(line: str) -> bool:
    """줄 끝 `<동사> 필요|요망|예정` 의 앞말(`lead`)을 보고 작성자 말투인지 가른다 (위 설명)."""
    m = _TAIL.search(line)
    if m is None:
        return False
    verb, end = m.group("verb"), m.group("end")
    plan = end == "예정"
    if plan and verb not in _PLAN_VERBS:
        return False
    lead = line[:m.start()].strip()
    words = lead.split()
    n = len(words)
    if n == 0:
        return verb in ("기재", "작성", "명시", "기입", "입력", "삽입", "보완", "수정", "확인") and (not plan or verb in ("작성", "기재", "기입", "삽입"))
    if lead in ("담당자", "규모"):
        return not plan and verb in ("기재", "작성", "명시", "기입", "입력", "삽입", "보완", "수정", "확인", "추가", "첨부", "보강", "업데이트", "교체", "포함", "제시", "검토")
    if _CONTACT_LEAD.match(lead):
        return True
    if any(w.startswith("실제") for w in words) and verb in ("교체", "대체", "수정") and any(_real_word(w) for w in words):
        before = words[:next(i for i, w in enumerate(words) if w.startswith("실제"))]
        topics = [w for w in before if w.endswith(("은", "는"))]
        if plan and topics and not any(_TOPIC_WORD.match(w) for w in topics):
            return False  # "시범 데이터는 실제 운영 데이터로 교체 예정": 문서 값이 아닌 화제(`…는`)가 앞에 있는 예정은 고객 약속 (베타 L; `금액은 실제 값으로 교체 예정` 은 옮긴다)
        return True  # "실제 고객사 수치로 교체 필요" ("시범 장비는 실제 양산 장비로 교체 예정" 은 고객 쪽 일)
    if _COMPUTED.search(lead + " ") and verb in ("추가", "보강", "첨부", "확인", "보완", "기재") and not plan:
        return True  # "절감률 산출 근거 자료 추가 필요"
    site = verb in ("확인", "검토", "첨부") and any(_SITE_WORD.match(w) for w in words)  # 장소 낱말 + 그림은 고객 쪽 일 (`현장 도면 확인 필요`); 삽입·추가·교체는 작성자 메모 (`현장 사진 삽입 예정`)
    if n <= 2 and any(_doc_value(w, site) for w in words):
        return True
    if n <= 4 and not site and _VISUAL_WORD.search(words[-1]):
        return True
    if n <= 3 and verb in ("교체", "업데이트", "수정") and not plan and _doc_value(words[-1], site):
        return True  # "최신 통계 수치로 업데이트 필요", "고객사 맞춤 내용으로 수정 필요"
    if all(_DOC_ONLY_WORD.match(w) for w in words):
        return True  # "절감률 수치 근거 확인 필요", "ROI 수치 출처 확인 필요", "레퍼런스 사례 2건 추가 필요", "절감률 30%는 근거 확인 필요"
    first = words[0]
    reach = 3 if first == "해당" else 2  # 지시어 바로 뒤 두 낱말 안에 문서 값 낱말이 있어야 한다
    if (not plan and not _DEICTIC_STAY.search(lead) and (first in _DEICTIC_ONE or (first == "해당" and n > 1 and _DEICTIC_DOC_PART.match(words[1])))
            and any(_doc_value(w, site) for w in words[1:1 + reach])):
        return True  # "이 금액은 다시 확인 필요", "이 부분 사례 추가 필요", "여기에 고객 사례 추가 필요" (앞말이 길어도; `예정` 과 고객 쪽 낱말이 든 줄은 고객 약속이다)
    if plan and verb in ("기재", "기입", "작성", "삽입") and _TOPIC_WORD.match(words[0]) and (n == 1 or words[-1] == "후"):
        return True  # "금액은 영업팀 확인 후 기재 예정" ("…에 기재 예정" 은 고객 약속)
    return False


def _is_slide_delete(line: str) -> bool:
    words = line.split()
    if len(words) < 3 or words[0] not in ("이", "해당", "본") or not _SLIDE_WORD.match(words[1]):
        return False
    tail = " ".join(words[2:])
    m = _DELETE_TAIL.search(tail)
    return m is not None and not _CUSTOMER_SIDE.search(tail[:m.start()])


# 자리표시 모양 (베타 L 이 더했고 베타 Q 에서 남겼다): 채우지 않은 `XX%`·`○○`·`OO`·`XX` 같은 **모양**만 본다. 낱말(내부용·초안·오타·폰트·팀장님·작성자·법무팀 검토 …)은 보지 않는다
# (사용자 결정 2026-11-22: 낱말 규칙은 뺐다. 고객 문장이 낱말 때문에 슬라이드에서 빠지면 안 되고, 고객용 PPT 는 사람이 읽고 보낸다).
# `○○`·`OO`·`XX` 는 낱말 하나이거나 단위가 바로 붙을 때만이다 (`○○시청`·`OOO 팀` 은 고객 문장). 알려진 한계: `XX% 이상`·`기존 대비 OO배 빠른 처리`·`○○ 은행 콜센터 적용 사례` 는 자리표시로 보아 옮긴다.
_H = r"(?<![가-힣A-Za-z0-9])"
_PH_UNIT = r"(?:%|원|억|만원|개사|개|명|건|일|월|년|배)"
_PLACEHOLDER_SHAPE = re.compile(
    rf"{_H}(?<!Ｘ)[XxＸ]{{2,}}\s*%"
    rf"|{_H}(?:○{{2}}|OO|XX)(?:\s|{_PH_UNIT}(?![가-힣])|$)"
)


# 괄호 입력 표시 (베타 S, 사용자 결정 2026-11-23: 낱말 규칙을 뺄 때 같이 빠진 것을 되살렸다): 줄 전체가 `(수치 입력)`·`[일정 입력]`·`(입력)` 꼴이거나,
# 줄 끝이 `(문서 값 입력)` 이고 그 앞이 `화면|단계|조건|양식|폼` 이 아닐 때 (`견적 요청 화면 (수량 입력)` 은 고객 문장).
_BRACKET_INPUT_LINE = re.compile(r"^[\[\(][^()\[\]]{0,15}입력[\]\)]?$")
_BRACKET_INPUT_END = re.compile(rf"[\[\(][^()\[\]]{{0,8}}(?:{_DOC_NEAR}|이름|성명|회사명)[^()\[\]]{{0,10}}입력\s*[\]\)]?$")
_BRACKET_INPUT_AFTER_NOT = re.compile(r"(?:화면|단계|조건|양식|폼)$")


def _bracket_input(norm: str) -> bool:
    if len(norm) > 200:  # 자리표시 줄은 짧다. 긴 줄은 보지 않는다 (시간도 묶인다)
        return False
    if _BRACKET_INPUT_LINE.match(norm):
        return True
    m = _BRACKET_INPUT_END.search(norm)
    return m is not None and not _BRACKET_INPUT_AFTER_NOT.search(norm[:m.start()].rstrip())


def _placeholder_shape(line: str) -> bool:
    """채우지 않은 자리표시 모양(`XX%`·`○○`·`OO`·`XX`·괄호 입력 표시)이 든 줄인가. 공백을 한 칸으로 줄인 글에서 본다 (선형)."""
    norm = " ".join(line.split())
    return _PLACEHOLDER_SHAPE.search(norm) is not None or _bracket_input(norm)


def is_author_instruction(text: str) -> bool:
    """고객에게 보이는 줄이 아니라 작성자에게 하는 말처럼 쓰인 줄인가 (줄 끝 말투로만 본다)."""
    line = _strip_line(str(text or ""))
    if not line:
        return False
    if _placeholder_shape(line):
        return True
    if any(p.search(line) for p in AUTHOR_INSTRUCTION_PATTERNS):
        return True
    doc = _DOC_FIRST.search(line)
    if doc is not None and any(p.search(line, doc.end()) for p in _DOC_THEN):
        return True
    return _is_note_by_lead(line) or _is_slide_delete(line) or _is_real_value(line) or _is_later_fill(line) or _is_source_need(line)


# 마무리 장에서 AI가 쓴 연락처 줄: 전화번호·이메일이 든 줄, 또는 "담당: 홍길동"/"연락처:" 같은 이름표만 있는 줄. "문의 환영" 같은 인사는 둔다.
_SEP = r"(?:\s*-\s*|[\s.])?"
_NOT_UNIT = r"(?!\d|[.,]\d|\s*(?:원|만|억|k?Wh?|명|개|%|mm|cm|kg|톤))"
_TEL_WORD = r"(?:전화|팩스|휴대폰|핸드폰|대표\s*번호|콜센터|고객\s*센터|문의|연락처|(?i:tel|phone|fax|mobile))"
_CONTACT = re.compile(  # `_plain_digits` 로 고른 글에서 찾는다. 날짜·금액·장비 번호의 일부는 아니다
    r"(?<![\w.+-])[\w.+-]+@[\w-]+\.[\w.-]+"
    rf"|(?<!\d)(?<!\d[.,\-])(?<![A-Za-z]-)(?:\+\s?82{_SEP}\(?0?\)?|\(?0)(?:2|[3-6]\d|1[016-9]|70|80|50\d)\)?{_SEP}\d{{3,4}}{_SEP}\d{{4}}{_NOT_UNIT}"  # 국내 (지역번호, 휴대전화, 070, 080, 050, +82)
    rf"|(?<![\w+])\+\s?[1-9]\d{{0,2}}(?:(?:[\s\-()]{{1,3}}|\.(?=\d{{3}}))?\d){{7,12}}(?![\s.\-]*\d){_NOT_UNIT}"  # 나라 번호가 붙은 외국 번호
    rf"|{_TEL_WORD}[^\n\d]{{0,12}}(?:1[568]\d\d[-\s]\d{{4}}|\(?\d{{3}}\)?{_SEP}\d{{3}}{_SEP}\d{{4}}){_NOT_UNIT}")  # 이름표가 있는 대표번호와 외국 번호
_SHORT_TEL = re.compile(  # 이름표 없는 대표번호 (1588-1234)
    rf"(?<![\w.,\-])(?<!\d\s-\s)(15(?:22|33|44|66|77|88|99)|16(?:00|44|60|61|66|68|70|88)|18(?:00|11|33|55|77|99))\s*-\s*(\d{{4}})(?!\s*-?\s*\d|[A-Za-z]){_NOT_UNIT}")
_CODE_WORD = re.compile(r"(?:규격|모델|품번|형식|형번|제품|부품|도면|문서|No\.?)\s*(?:번호)?\s*[:：]?\s*$", re.I)
_CONTACT_NAME = re.compile(r"^\s*(?:담당자?|담당\s*부서|연락처|문의처?|Tel|TEL|E-?mail|Email|Contact)\s*[:：]\s*(?:[^\s:：]+(?:\s+[^\s:：]+)?)?\s*$")
_PERSON_LINE = re.compile(r"^\s*담당자?\s*[:：]\s*[^\s:：]+(?:\s+[^\s:：]+)?\s*$")
_NOT_PERSON = re.compile(r"(?:팀|부서|본부|센터|업체|회사|고객|기관|협력사|미정)\s*$")
_DASHES = re.compile(r"[\u2010-\u2015\u2212\u30fc\u3161\uff0d\ufe58\ufe63]")


def _plain_digits(text) -> str:
    """전각 숫자·기호는 반각으로, 모양이 다른 줄표는 `-` 로 (찾기에만 쓴다)."""
    return _DASHES.sub("-", unicodedata.normalize("NFKC", str(text or "")))


def has_contact(text) -> bool:
    """글에 연락처(이메일, 전화번호)가 있는가. 이름만 적은 "담당: 홍길동"은 `names_person` 이 알린다."""
    t = _plain_digits(text)
    if _CONTACT.search(t):
        return True
    # 대표번호와 모양이 같은 범위(1600-1800)와 규격 번호는 뺀다: 뒤의 수가 앞보다 크고 3000 이하이면 범위로 본다
    return any(not int(m[1]) < int(m[2]) <= 3000 and not _CODE_WORD.search(t[:m.start()]) for m in _SHORT_TEL.finditer(t))


def names_person(text) -> bool:
    """"담당: 홍길동" 꼴의 한 줄인가 (부서·기관 이름은 아니다). 고객용에서 빼지 않고 품질 검사로 알린다."""
    t = str(text or "")
    return bool(_PERSON_LINE.match(t) and not _NOT_PERSON.search(t))


def _is_contact_line(text) -> bool:
    """마무리 장에서 AI 가 쓴 연락처 줄인가: 연락처가 있거나 "담당: 홍길동"·"연락처:" 처럼 이름표만 있는 줄."""
    return has_contact(text) or bool(_CONTACT_NAME.match(str(text or "")))


def _move_instructions(s: dict) -> int:
    """슬라이드 본문에서 작성자에게 하는 말을 빼 needs_check(확인할 점)로 옮긴다. 옮긴 줄 수를 돌려준다."""
    moved: list[str] = []

    def keep(items):
        kept = []
        for item in items:
            (moved if is_author_instruction(item) else kept).append(item)
        return kept

    for key in ("bullets", "left", "right"):
        s[key] = keep(s[key])
    s["rows"] = [[("" if is_author_instruction(c) and not moved.append(c) else c) for c in row] for row in s["rows"]]
    for st in s["steps"]:
        for key in ("detail", "output"):
            if is_author_instruction(st.get(key)):
                moved.append(st[key])
                st[key] = ""
        if st.get("tasks"):
            st["tasks"] = keep(st["tasks"])
    if is_author_instruction(s.get("subtitle")):
        moved.append(s["subtitle"])
        s["subtitle"] = ""
    if is_author_instruction(s["key_message"]):
        moved.append(s["key_message"])
        s["key_message"] = ""
    # 시각 자료 장 (베타 AG): 글머리와 같은 규칙. 이름이 작성자 말이면 그 항목을 통째로, 설명만 그러면 설명만 옮긴다
    kept = []
    for item in s.get("kpis") or []:
        if any(is_author_instruction(item[k]) for k in ("value", "label")):
            moved.append(" ".join(x for x in (item["value"] + item["unit"], item["label"], item["note"]) if x))
            continue
        if is_author_instruction(item["note"]):
            moved.append(item["note"])
            item["note"] = ""
        kept.append(item)
    s["kpis"] = kept
    kept = []
    for node in s.get("nodes") or []:
        if is_author_instruction(node["label"]):
            moved.append(" ".join(x for x in (node["label"], node["detail"]) if x))
            continue
        for key in ("detail", "group"):
            if is_author_instruction(node[key]):
                moved.append(node[key])
                node[key] = ""
        kept.append(node)
    s["nodes"] = kept
    categories = s.get("categories") or []
    drop = {i for i, c in enumerate(categories) if is_author_instruction(c)}
    if drop:  # 항목 이름이 작성자 말이면 그 항목과 그 자리의 값을 함께 뺀다
        moved.extend(categories[i] for i in sorted(drop))
        s["categories"] = [c for i, c in enumerate(categories) if i not in drop]
        for series in s.get("series") or []:
            series["values"] = [v for i, v in enumerate(series["values"]) if i not in drop]
    for series in s.get("series") or []:
        if is_author_instruction(series["name"]):
            moved.append(series["name"])
            series["name"] = ""
    for key in ("note", "center", "axis_x", "axis_y"):
        if is_author_instruction(s.get(key)):
            moved.append(s[key])
            s[key] = ""
    if moved:
        s["needs_check"] = _unique(s["needs_check"] + moved)
    return len(moved)


# 보조 칸 (2026-12-30): 본문 줄과 같은 순서로 짝을 이루는 글. {칸: (장 종류, 모양, 짝이 되는 본문 칸)}. 근거가 없는 자리는 빈 글로 둔다
EXTRA_FIELDS = {"remains": ("bullets", ("icon_cards", "split_causes"), "bullets"), "decide": ("two_column", ("risk_cards",), "left"), "how": ("two_column", ("risk_cards",), "left")}
# 근거를 함께 보이는 모양이 쓰는 칸 (`app/deck_evidence.py`): 그 모양이 아니면 폼에서 저장하지 않는다
EVIDENCE_KEYS = {"chart_reasons": ("left_title",), "steps_evidence": ("left_title", "right_title", "right"), "split_causes": ("nodes",), "hex": ("left_title",)}


def extra_main(key: str, s: dict) -> str:
    """이 장에서 보조 칸 `key` 가 짝을 이루는 본문 칸. 그 칸을 쓰지 않는 장이면 빈 글. `how` 는 도입 전후에서 줄마다의 굵은 결론, 마무리에서 할 일의 설명으로도 쓴다."""
    kind = s.get("kind")
    if key == "how" and kind == "closing":
        return "bullets"
    if key == "how" and kind == "diagram":
        return "right" if str(s.get("diagram_type") or "").strip().lower() == "before_after" else ""
    k, variants, main = EXTRA_FIELDS[key]
    return main if kind == k and clean_variant(k, s.get("variant")) in variants else ""


def _align_extras(s: dict) -> None:
    """보조 칸을 본문 줄과 짝 맞춘다 (AI 구성안): 그 모양이 아니면 비우고, 본문에서 빠질 줄(빈 줄, 작성자에게 하는 말)의 자리는 함께 뺀다.
    보조 글이 작성자에게 하는 말이면 확인할 점으로 옮긴다. 채운 자리가 하나도 없으면 빈 목록."""
    for key in EXTRA_FIELDS:
        main = extra_main(key, s)
        values = [str(v or "").strip() for v in s.get(key) or []]
        s[key] = []
        if not main:
            continue
        kept = []
        for i, line in enumerate(s[main]):
            if not line.strip() or is_author_instruction(line.strip()):
                continue
            value = values[i] if i < len(values) else ""
            if value and is_author_instruction(value):
                s["needs_check"] = [*s["needs_check"], value]
                value = ""
            kept.append(value)
        s[key] = kept if any(kept) else []


def aux_kinds(kind: str, variant) -> tuple[str, ...]:
    """이 장이 카드 아래에 함께 그릴 수 있는 보조 내용: 숫자 띠("facts")·그래프("chart"). 핵심 수치 장은 자기 수치가 있으므로 그래프만."""
    v = clean_variant(kind, variant)
    if (kind, v) in (("bullets", "icon_cards"), ("steps", "roadmap"), ("bullets", "chart_reasons")):
        return ("facts", "chart")
    return ("chart",) if (kind, v) in (("kpi", "hex"), ("steps", "steps_evidence")) else ()


def _fit_evidence(s: dict, nodes: list[dict]) -> None:
    """근거를 함께 보이는 모양 (AI 구성안): 근거가 없으면 지금 있던 모양으로 돌린다. 두 구간은 정확히 2개일 때만 쓴다."""
    v = clean_variant(s["kind"], s.get("variant"))
    if v == "split_causes" and nodes:
        if len(nodes) == 2:
            s["nodes"] = nodes
        else:
            s["needs_check"].append("두 구간으로 나뉘지 않아 구간 띠를 뺐어요. 빠진 구간: " + ", ".join(n["label"] for n in nodes))
    elif s["kind"] == "bullets" and v in ("", "icon_cards") and len(nodes) == 2 and len(s["bullets"]) >= 2:  # 카드 장에 두 구간도 적었다: `deck_promote` 가 경계와 원인으로 올리거나 확인할 점으로 옮긴다
        s["nodes"] = nodes
    elif v == "chart_reasons" and not (s["series"] or s["kpis"]):
        s["variant"] = "icon_cards"
    elif v == "steps_evidence" and not (s["series"] or s["right"]):
        s["variant"] = "roadmap"


def _chart_values(categories: list[str], series: list[dict]) -> list[dict] | None:
    """그래프로 그릴 수 있는 계열 (값을 숫자로). 항목·계열이 없거나 개수가 안 맞거나 숫자가 아니면 None."""
    if not (categories and all(categories) and series and len(series) <= ontology.MAX_CHART_SERIES and len(categories) <= ontology.MAX_CHART_POINTS):
        return None
    numbers = [[parse_number(v) for v in x["values"]] for x in series]
    if not all(len(n) == len(categories) and None not in n for n in numbers):
        return None
    return [{"name": x["name"], "values": n} for x, n in zip(series, numbers)]


def _chart_type(value) -> str:
    v = str(value or "").strip().lower()
    return v if v in ontology.CHART_TYPES else ontology.CHART_TYPE_DEFAULT


def strip_title_period(title: str) -> str:
    """장 제목 끝의 마침표를 뗀다 (사용자 결정 2026-11-24: 제목은 마침표로 끝내지 않는다). 물음표·느낌표는 둔다."""
    return str(title or "").strip().rstrip(".。．").rstrip()


SUMMARY_ROW_ITEMS = 3


def summary_rows(rows: list[list[str]], count: int) -> list[list[str]]:
    """핵심 요약 카드의 항목: 카드마다 한 줄, 한 줄에 3개까지. 채운 카드가 하나도 없으면 빈 목록."""
    out = [[c.strip() for c in row if c.strip()][:SUMMARY_ROW_ITEMS] for row in rows[:count]]
    return out if any(out) else []


def _to_bullets(s: dict, lines: list[str]) -> None:
    s["kind"] = "bullets"
    s["bullets"] = s["bullets"] + [line for line in lines if line]


def _node_lines(nodes: list[dict]) -> list[str]:
    return [f"{n['label']}: {n['detail']}" if n["detail"] else n["label"] for n in nodes]


def _clean_visuals(s: dict) -> None:
    """핵심 수치·그래프·도식 장의 칸을 규칙에 맞게 고친다 (AI 구성안). 그릴 수 없는 장은 지어내지 않고 글머리나 표로 바꾼다."""
    kind = s["kind"]
    for key in VISUAL_TEXT_FIELDS:
        s[key] = s[key].strip()
    kpis = [{k: str(item.get(k) or "").strip() for k in ("value", "unit", "label", "note")} for item in s["kpis"]]
    kpis = [item for item in kpis if item["value"]]
    nodes = [{k: str(item.get(k) or "").strip() for k in ("label", "detail", "group")} for item in s["nodes"]]
    nodes = [item for item in nodes if item["label"]]
    categories = [str(c or "").strip() for c in s["categories"]]
    series = [{"name": str(x.get("name") or "").strip(), "values": list(x.get("values") or [])} for x in s["series"]]
    series = [x for x in series if x["values"]]
    s["kpis"], s["nodes"], s["categories"], s["series"] = [], [], [], []
    if kind == "kpi":
        if kpis:
            if len(kpis) > ontology.MAX_KPIS:
                s["needs_check"].append(f"핵심 수치가 많아 앞의 {ontology.MAX_KPIS}개만 담았어요. 빠진 수치: " + ", ".join(i["label"] or i["value"] for i in kpis[ontology.MAX_KPIS:]))
            s["kpis"] = kpis[:ontology.MAX_KPIS]
        else:
            _to_bullets(s, [])
    elif kind == "chart":
        values = _chart_values(categories, series)
        if values is not None:
            s["categories"], s["series"] = categories, values
            s["chart_type"] = _chart_type(s["chart_type"])
        elif categories or series:  # 값이 숫자가 아니거나 개수가 안 맞는다: 그래프로 그리지 않고 받은 글 그대로 표에 담는다
            width = max([len(categories), *(len(x["values"]) for x in series)])
            s["kind"] = "table"
            s["columns"] = ["항목", *((x["name"] or f"값 {i + 1}") for i, x in enumerate(series))]
            s["rows"] = [[categories[r] if r < len(categories) else "", *((number_text(x["values"][r]) or str(x["values"][r]).strip()) if r < len(x["values"]) and x["values"][r] is not None else "" for x in series)]
                         for r in range(width)]
            s["needs_check"].append(checks.CHART_TO_TABLE_NOTE)
        else:
            _to_bullets(s, [])
    elif kind == "diagram":
        dtype = s["diagram_type"].lower()
        if dtype not in ontology.DIAGRAM_TYPES:
            dtype = "before_after" if not nodes and (s["left"] or s["right"]) else ontology.DIAGRAM_TYPE_DEFAULT
        s["diagram_type"] = dtype
        if dtype == "before_after":
            if not (s["left"] or s["right"]):
                _to_bullets(s, _node_lines(nodes))
        elif not nodes:
            _to_bullets(s, [])
        else:
            limit = ontology.DIAGRAM_MAX_NODES[dtype]
            if len(nodes) > limit:
                s["needs_check"].append(f"도식 항목이 많아 앞의 {limit}개만 담았어요. 빠진 항목: " + ", ".join(n["label"] for n in nodes[limit:]))
            s["nodes"] = nodes[:limit]
            if dtype == "matrix":
                for node in s["nodes"]:
                    node["group"] = matrix_quadrant(node["group"]) or ""
    aux = aux_kinds(kind, s.get("variant")) if s["kind"] == kind else ()
    if "chart" in aux and (categories or series):  # 카드 아래 보조 그래프: 그릴 수 없으면 빼고 알린다 (카드는 그대로)
        values = _chart_values(categories, series)
        if values is None:
            s["needs_check"].append(checks.AUX_CHART_DROPPED_NOTE)
        else:
            s["categories"], s["series"], s["chart_type"] = categories, values, _chart_type(s["chart_type"])
    if "facts" in aux and kpis:  # 카드 아래 숫자 띠. 그래프와 함께는 자리가 없어 그래프만 남긴다
        if clean_variant(kind, s.get("variant")) == "chart_reasons":  # 숫자와 까닭: 그래프 아래 숫자 둘까지 함께 둔다
            s["kpis"] = kpis[:2]
            if kpis[2:]:
                s["needs_check"].append("그래프 아래에는 숫자를 2개까지 둬요. 빠진 수치: " + ", ".join(i["label"] or i["value"] for i in kpis[2:]))
        elif s["series"]:
            s["needs_check"].append("보조 그래프와 숫자 띠를 함께 둘 수 없어 그래프만 담았어요. 빠진 수치: " + ", ".join(i["label"] or i["value"] for i in kpis))
        else:
            s["kpis"] = kpis[:ontology.MAX_KPIS]
    if s["kind"] == kind:
        _fit_evidence(s, nodes)
    if s["kind"] != "chart" and not s["series"]:
        s["chart_type"] = s["unit"] = ""
    if s["kind"] == "table":  # 표의 `center` 는 권하는 열 이름이다: 열 이름과 다르면 어느 열인지 알 수 없다
        best = s["center"]
        if best and best not in [c.strip() for c in s["columns"][1:]]:
            s["needs_check"].append(f"추천 열 이름이 표에 없어 강조하지 않았어요: {best}")
            best = ""
    if s["kind"] != "diagram":
        s["diagram_type"] = s["center"] = s["axis_x"] = s["axis_y"] = ""
    if s["kind"] == "table":
        s["center"] = best
    if s["kind"] not in ("kpi", "chart", "diagram") and not s["series"]:
        s["note"] = ""


def _drop_empty_visual(s: dict) -> None:
    """작성자에게 하는 말을 옮긴 뒤 그릴 것이 남지 않은 시각 자료 장은 글머리 장으로 둔다 (빈 그래프·빈 도식을 만들지 않는다)."""
    kind = s["kind"]
    before_after = kind == "diagram" and s["diagram_type"] == "before_after"
    empty = ((kind == "kpi" and not s["kpis"]) or (kind == "chart" and not (s["categories"] and s["series"]))
             or (kind == "diagram" and not before_after and not s["nodes"]) or (before_after and not (s["left"] or s["right"])))
    if empty:
        s["kind"] = "bullets"
        s["kpis"], s["categories"], s["series"], s["nodes"] = [], [], [], []
        for key in VISUAL_TEXT_FIELDS:
            s[key] = ""


COVER_FACT_VALUE_MAX, COVER_FACT_LABEL_MAX, COVER_FACTS_MAX = 8, 10, 3


def _fact_rows(facts) -> list[dict]:
    rows = []
    for f in facts or []:
        if hasattr(f, "model_dump"):
            f = f.model_dump()
        if not isinstance(f, dict):
            continue
        value = " ".join(str(f.get("value") or "").split())[:COVER_FACT_VALUE_MAX].strip()
        label = " ".join(str(f.get("label") or "").split())[:COVER_FACT_LABEL_MAX].strip()
        if value:
            rows.append({"value": value, "label": label})
    return rows


def clean_cover_facts(facts, other_slides: list[dict]) -> list[dict]:
    """AI가 쓴 표지 핵심 세 마디 정리 (제안서 스킬 2): 공백 정리, 빈 값 버림, 값 8자·이름 10자, 값의 숫자가 다른 장의 고객 글에
    모두 있어야 남김(자료에 없는 숫자를 표지에 크게 쓰지 않는다), 앞에서 3개. 사람이 폼에서 넣은 값은 이 검사를 거치지 않는다."""
    allowed = _numbers([t for s in other_slides for t in _visible_texts(s)])
    return [f for f in _fact_rows(facts) if _numbers([f["value"], f["label"]]) <= allowed][:COVER_FACTS_MAX]


def cover_fact_numbers_missing(slides: list[dict]) -> list[str]:
    """표지 세 마디의 숫자 중 다른 장 글에 없는 것 (품질 검사 경고용)."""
    if not slides or not isinstance(slides[0], dict) or slides[0].get("kind") != "cover":
        return []
    facts = _fact_rows(slides[0].get("cover_facts"))
    allowed = _numbers([t for s in slides[1:] if isinstance(s, dict) for t in _visible_texts(s)])
    return sorted(_numbers([t for f in facts for t in (f["value"], f["label"])]) - allowed)


def clean_variant(kind: str, value) -> str:
    """장 모양 정리 (제안서 스킬 3): 그 종류에 있는 모양이면 그대로, 아니면 빈 값(기본). 마무리는 늘 `dark`."""
    if kind == "closing":
        return "dark"
    v = str(value or "").strip().lower()
    return v if v and v in ontology.SLIDE_VARIANTS.get(kind, {}) else ""


def clean_icons(values) -> list[str]:
    """아이콘 이름 목록 정리: 목록에 없는 이름은 빈 값으로 자리만 남기고, 끝의 빈 값은 뗀다 (최대 20)."""
    from app import deck_icons

    out = [deck_icons.clean_icon(v) for v in list(values or [])[:20]]
    while out and not out[-1]:
        out.pop()
    return out


SECTION_MOVE_CHECK = "섹션 순서에 맞춰 이 장의 자리를 옮겼어요. 이야기 흐름을 확인해 주세요"


def _longest_rising(seq: list[int]) -> set[int]:
    """가장 긴 증가 부분 수열의 값들 (장 16개 안쪽이라 O(n²) 로 충분하다)."""
    if not seq:
        return set()
    best = [1] * len(seq)
    prev = [-1] * len(seq)
    for j in range(len(seq)):
        for i in range(j):
            if seq[i] < seq[j] and best[i] + 1 > best[j]:
                best[j], prev[j] = best[i] + 1, i
    k = max(range(len(seq)), key=best.__getitem__)
    out = set()
    while k != -1:
        out.add(seq[k])
        k = prev[k]
    return out


def _arrange_sections(slides: list[dict], sections: tuple[str, ...], ai_sections: list):
    """섹션 정리와 안정 정렬 (제안서 스킬 3): 표지는 맨 앞, 핵심 요약 장은 표지 뒤, 마무리는 맨 뒤. 본문 장의 섹션이 목록에 없으면 앞 장의 섹션
    (첫 장이면 첫 섹션). 본문은 섹션 순서대로 묶되 같은 섹션 안의 순서는 그대로 둔다. 섹션 요약은 AI가 쓴 것 중 이름이 맞는 것만."""
    allowed = list(sections)
    cover = [s for s in slides if s["kind"] == "cover"]
    closing = [s for s in slides if s["kind"] == "closing"]
    rest = [s for s in slides if s["kind"] not in ("cover", "closing")]
    for s in rest:
        if s.get("variant") == "summary_flow":  # 핵심 요약 모양이면 AI가 다른 섹션 이름을 적었어도 핵심 요약 장이다 (목차 뒤, 첫 섹션 앞)
            s["section"] = ontology.SUMMARY_SECTION
    summary = [s for s in rest if s.get("section") == ontology.SUMMARY_SECTION]
    body = [s for s in rest if s.get("section") != ontology.SUMMARY_SECTION]
    prev = allowed[0] if allowed else ""
    for s in body:
        if s.get("section") not in allowed:
            s["section"] = prev
        prev = s["section"]
    order = sorted(range(len(body)), key=lambda i: allowed.index(body[i]["section"]))
    stay = _longest_rising(order)  # 가장 많은 장이 제자리에 있다고 보고, 나머지를 "옮긴 장"으로 센다
    for i in order:
        if i not in stay and SECTION_MOVE_CHECK not in (body[i].get("needs_check") or []):
            body[i]["needs_check"] = [*(body[i].get("needs_check") or []), SECTION_MOVE_CHECK]
    body = [body[i] for i in order]
    for s in cover + closing:
        s["section"] = ""
    used = [n for n in allowed if any(s["section"] == n for s in body)]
    summaries: dict = {}
    for x in ai_sections or []:
        d = x.model_dump() if hasattr(x, "model_dump") else x
        if isinstance(d, dict) and d.get("name") in allowed:
            summaries.setdefault(d["name"], " ".join(str(d.get("summary") or "").split())[:60])
    return cover + summary + body + closing, [{"name": n, "summary": summaries.get(n, "")} for n in used]


_WEB_FOLDER = ontology.mirror_folder("research_report") + "/"  # 웹 리서치 사본 폴더


def clean_outline(out: "Outline", knowledge_dir: Path, sections: tuple[str, ...] | None = None) -> dict:
    """AI 구성안을 저장용 dict 로 바꾼다. 종류·표·단계·출처를 규칙에 맞게 고치고 빈 항목을 버린다."""
    slides: list[dict] = []
    moved_total = dropped_contacts = 0
    cache: dict = {}  # 출처 파일의 숫자 (같은 파일을 한 번만 읽는다)
    for raw in out.slides:
        s = raw.model_dump()
        for key in ("kind", "title", "key_message", "subtitle", "left_title", "right_title"):
            s[key] = s[key].strip()
        s["kind"] = s["kind"].lower()
        s["section"] = " ".join(str(s.get("section") or "").split())[:20]
        if s["kind"] not in SLIDE_KINDS:
            s["kind"] = "bullets"
        _align_extras(s)  # 본문 줄을 추리기 전에: 보조 글은 본문 줄과 같은 자리에 있다
        for key in ("bullets", "left", "right", "needs_check"):
            s[key] = _strip_list(s[key])
        if s["kind"] == "cover" and slides:
            s["kind"] = "bullets"  # 표지는 맨 앞 한 장만
        _clean_visuals(s)
        s["columns"] = _strip_list(s["columns"])
        rows = [[c.strip() for c in row] for row in s["rows"]]
        rows = [row for row in rows if any(row)]
        if s["kind"] == "table" and not s["columns"]:
            s["kind"] = "bullets"
            s["bullets"] = s["bullets"] + [" / ".join(c for c in row if c) for row in rows]
        if s["kind"] == "table":
            n = len(s["columns"])
            s["rows"] = [(row + [""] * n)[:n] for row in rows]
        elif clean_variant(s["kind"], s.get("variant")) == "summary_flow":
            s["columns"], s["rows"] = [], summary_rows(rows, len(s["bullets"]))
        else:
            s["columns"], s["rows"] = [], []
        steps = [{"name": st["name"].strip(), "detail": st["detail"].strip(), "tasks": _strip_list(st.get("tasks") or [])[:MAX_STEP_TASKS], "output": st.get("output", "").strip()}
                 for st in s["steps"]]
        s["steps"] = [st for st in steps if st["name"]][:MAX_STEPS]
        s["checked"] = []  # AI가 새로 만든 구성안은 확인한 항목이 없다
        if s["kind"] == "closing":  # 연락처는 AI가 쓰지 않는다: 지어내거나 자료 속 사람을 옮겨 오기 쉽다. 제안서를 만드는 사람 정보로 서버가 채운다
            keep = [i for i, b in enumerate(s["bullets"]) if not _is_contact_line(b)]
            dropped_contacts += len(s["bullets"]) - len(keep)
            tells = [("" if _is_contact_line(h) else h) for h in (s["how"] + [""] * len(s["bullets"]))[:len(s["bullets"])]]
            s["bullets"], s["how"] = [s["bullets"][i] for i in keep], [tells[i] for i in keep]
            if not any(s["how"]):
                s["how"] = []
        s["title"] = strip_title_period(s["title"])
        moved_total += _move_instructions(s)
        _drop_empty_visual(s)
        found, missing = check_sources(knowledge_dir, _strip_list(s["sources"]))
        s["sources"] = found
        s["needs_check"] = _unique(s["needs_check"] + [checks.source_unverified(m) for m in missing])
        if nums := unverified_numbers(_visible_texts({**s, "cover_facts": []}), knowledge_dir, found, cache):  # 표지 세 마디는 `clean_cover_facts` 가 본다
            s["needs_check"] = _unique(s["needs_check"] + [checks.number_unverified(nums[:NUMBER_NOTE_MAX])])
        s["needs_check"] = _unique(s["needs_check"] + price_spec_notes(s, knowledge_dir, found, cache))
        if any(src.startswith(_WEB_FOLDER) for src in found):
            s["needs_check"] = _unique(s["needs_check"] + [checks.WEB_RESEARCH_CHECK])
        if (s["kind"] in ("kpi", "chart") or s["kpis"] or s["series"]) and not s["sources"]:  # 수치는 읽은 자료에 있는 값만 쓴다: 출처가 없으면 늘 근거 문제로 알린다
            s["needs_check"] = _unique(s["needs_check"] + [checks.NO_FIGURE_SOURCE_NOTE])
        if s["kind"] not in ("cover", "closing") and not s["sources"] and not s["needs_check"]:
            s["needs_check"] = [NO_SOURCE_NOTE]
        slides.append(s)
    if moved_total or dropped_contacts:
        log.info("outline cleanup: %d author-instruction lines moved to needs_check, %d contact lines dropped from closing", moved_total, dropped_contacts)
    title = out.title.strip()
    if not slides or slides[0]["kind"] != "cover":
        from app.ai.proposal_tasks import Slide  # 순환 참조를 피해 늦게 불러온다
        slides.insert(0, Slide(kind="cover", title=title).model_dump())
    from app import deck_art

    for s in slides:  # 모양·아이콘 (제안서 스킬 3)
        s["variant"] = clean_variant(s["kind"], s.get("variant"))
        s["icons"] = clean_icons(s.get("icons"))
    result_sections: list = []
    if sections:
        slides, result_sections = _arrange_sections(slides, tuple(sections), getattr(out, "sections", []))
    for k, s in enumerate(slides):  # 표지 칸은 표지에만 (제안서 스킬 2)
        if k == 0:
            s["cover_art"] = deck_art.clean_art(s.get("cover_art"))
            s["cover_facts"] = clean_cover_facts(s.get("cover_facts"), slides[1:])
        else:
            s["cover_art"], s["cover_facts"] = "", []
    return {"title": title, "slides": slides, **({"sections": result_sections} if sections else {})}


def _lines(text: str) -> list[str]:
    return [line.strip() for line in str(text or "").splitlines() if line.strip()]


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.split("|")]


def slide_from_form(kind: str, form) -> dict:
    """편집 폼 값을 슬라이드 dict 로 바꾼다. 그 종류에 속한 칸만 읽고 나머지는 비운다. 종류가 틀리면 ValueError."""
    if kind not in SLIDE_KINDS:
        raise ValueError(kind)
    from app.ai.proposal_tasks import Slide  # 순환 참조를 피해 늦게 불러온다

    def text(name: str) -> str:
        return str(form.get(name) or "").strip()

    s = Slide(kind=kind).model_dump()
    s["title"], s["key_message"] = text("title"), text("key_message")
    s["subtitle"] = text("subtitle") if kind != "closing" else ""  # 마무리 장에는 부제 자리가 없다
    s["section"] = " ".join(text("section").split())[:20] if kind not in ("cover", "closing") else ""  # 표지·마무리는 섹션이 없다
    s["variant"] = clean_variant(kind, form.get(f"variant_{kind}")) if kind != "closing" else ""
    s["icons"] = clean_icons(str(form.get("icons") or "").splitlines())
    s["sources"], s["needs_check"] = _lines(form.get("sources")), _unique(_lines(form.get("needs_check")))
    if kind == "cover":
        from app import deck_art

        s["cover_art"] = deck_art.clean_art(text("cover_art"))
        s["cover_facts"] = _fact_rows({"value": c[0], "label": c[1] if len(c) > 1 else ""} for c in map(_cells, _lines(form.get("cover_facts"))))[:COVER_FACTS_MAX]
    elif kind in ("bullets", "closing"):  # 마무리의 글머리는 다음 단계(`할 일: 시기`)다. 전에는 읽지 않아 마무리 장을 고쳐 저장하면 다음 단계가 지워졌다
        s["bullets"] = _lines(form.get("bullets"))
        if kind == "bullets" and (raw := _lines(form.get("summary_rows"))):  # 마무리로 바꾼 장에는 숨은 칸에 옛 값이 남아 온다: 쓰지 않는다
            if s["variant"] != "summary_flow":
                raise ValueError("요약 항목 칸은 핵심 요약 흐름 모양에서만 써요. 모양을 바꾸거나 칸을 비우세요.")
            s["rows"] = summary_rows([[c for c in _cells("" if line == BLANK_LINE else line)] for line in raw], len(s["bullets"]))
    elif kind == "two_column":
        s["left_title"], s["right_title"] = text("left_title"), text("right_title")
        s["left"], s["right"] = _lines(form.get("left")), _lines(form.get("right"))
    elif kind == "table":
        columns = [c for c in _cells(str(form.get("columns") or "").replace("\n", " ")) if c]
        rows = [_cells(line) for line in _lines(form.get("rows"))]
        rows = [row for row in rows if any(row)]
        if rows and not columns:
            raise ValueError(NO_COLUMNS)
        s["columns"] = columns
        s["rows"] = [(row + [""] * len(columns))[: len(columns)] for row in rows]
        s["center"] = text("best_column")
        if s["center"] and s["center"] not in columns[1:]:
            raise ValueError("추천 열은 둘째 열부터의 열 이름과 똑같이 써 주세요.")
    elif kind == "steps":
        steps = []
        for line in _lines(form.get("steps")):
            name, _, detail = line.partition(":")
            if name.strip():
                steps.append({"name": name.strip(), "detail": detail.strip()})
        s["steps"] = steps[:MAX_STEPS]
        for key, form_key in (("tasks", "step_tasks"), ("output", "step_outputs")):
            for st, value in zip(s["steps"], _aligned_lines(form.get(form_key), len(s["steps"]), STEP_FORM_NAMES[key], "단계")):
                st[key] = [t for t in (x.strip() for x in value.split(" / ")) if t][:MAX_STEP_TASKS] if key == "tasks" else value
    elif kind == "kpi":
        s["kpis"], s["note"] = _kpis_from_form(form.get("kpis")), text("note")
    elif kind == "chart":
        chart_type = text("chart_type") or ontology.CHART_TYPE_DEFAULT
        if chart_type not in ontology.CHART_TYPES:
            raise ValueError("알 수 없는 그래프 종류예요.")
        s["chart_type"], s["unit"], s["note"] = chart_type, text("unit"), text("note")
        s["categories"], s["series"] = _chart_from_form(form.get("chart_data"))
    elif kind == "diagram":
        dtype = text("diagram_type") or ontology.DIAGRAM_TYPE_DEFAULT
        if dtype not in ontology.DIAGRAM_TYPES:
            raise ValueError("알 수 없는 도식 종류예요.")
        s["diagram_type"], s["note"] = dtype, text("note")
        if dtype == "before_after":
            s["left_title"], s["right_title"] = text("left_title"), text("right_title")
            s["left"], s["right"] = _lines(form.get("left")), _lines(form.get("right"))
        else:
            s["nodes"] = _nodes_from_form(form.get("nodes"), dtype)
        if dtype in ("hub", "cycle"):
            s["center"] = text("center")
        if dtype == "matrix":
            s["axis_x"], s["axis_y"] = text("axis_x"), text("axis_y")
    for key in EXTRA_FIELDS:
        if main := extra_main(key, s):
            values = _aligned_lines(form.get(key), len(s[main]), EXTRA_FORM_NAMES[key], "본문 줄")
            s[key] = values if any(values) else []
    _aux_from_form(s, form)
    _evidence_from_form(s, form)
    return s


STEP_FORM_NAMES = {"tasks": "단계별 하는 일", "output": "단계별 결과물"}
EXTRA_FORM_NAMES = {"remains": "남는 문제", "decide": "정할 것", "how": "정하는 방법"}
BLANK_LINE = "-"  # 짝을 이루는 칸에서 비워 두는 줄


def changed_lines(new, old) -> str:
    """짝을 이루는 칸에서 이번에 새로 쓴 줄만 남긴 글 (그대로인 줄은 비운다). 새로 쓴 줄이 없으면 빈 글."""
    was, now = _lines(old), _lines(new)
    kept = [BLANK_LINE if i < len(was) and x == was[i] else x for i, x in enumerate(now)]
    return "\n".join(kept) if any(x != BLANK_LINE for x in kept) else ""


def _aligned_lines(raw, count: int, name: str, of: str) -> list[str]:
    """본문 줄과 순서가 같은 칸: 한 줄에 하나, 비울 자리는 `-`. 본문보다 줄이 많으면 어느 줄의 것인지 알 수 없으므로 ValueError."""
    values = ["" if line == BLANK_LINE else line for line in _lines(raw)]
    if len(values) > count:
        raise ValueError(f"{name}: 줄 수({len(values)})가 {of} 수({count})보다 많아요. 순서를 맞춰 한 줄에 하나씩 쓰고, 비울 자리에는 '-' 를 쓰세요.")
    return values + [""] * (count - len(values))


def _evidence_from_form(s: dict, form) -> None:
    """근거를 함께 보이는 모양의 칸(그래프 제목, 오른쪽 목록, 두 구간). 그 모양이 아니면 저장하지 않고 알린다."""
    if s["kind"] not in ("bullets", "steps", "kpi"):
        return
    allowed = EVIDENCE_KEYS.get(s["variant"], ())
    for name, key in ontology.EVIDENCE_FIELDS.items():
        raw = str(form.get(name) or "").strip()
        if not raw:
            continue
        if key not in allowed:
            raise ValueError(f"{ontology.SLIDE_FORM_LABELS[name]} 칸은 {'·'.join(ontology.SLIDE_VARIANTS[k][v].split(' (')[0] for v, keys in EVIDENCE_KEYS.items() if key in keys for k in ('bullets', 'steps', 'kpi') if v in ontology.SLIDE_VARIANTS[k])} 모양에서만 써요. 모양을 바꾸거나 칸을 비우세요.")
        if key == "right":
            s[key] = _lines(raw)
            if len(s[key]) > 4:
                raise ValueError("오른쪽 목록은 4줄까지 써요.")
        elif key == "nodes":
            s[key] = _nodes_from_form(raw, "timeline")
            if len(s[key]) != 2:
                raise ValueError("두 구간은 정확히 2줄로 써요 (앞 구간, 뒤 구간).")
        else:
            s[key] = raw


def _aux_from_form(s: dict, form) -> None:
    """카드 아래 보조 내용(숫자 띠·그래프) 칸. 그 모양이 아니면 저장하지 않고 알린다 (쓴 값이 말없이 사라지지 않게)."""
    facts, chart = str(form.get("aux_kpis") or "").strip(), str(form.get("aux_chart_data") or "").strip()
    if s["kind"] not in ("bullets", "steps", "kpi") or not (facts or chart):
        return
    allowed = aux_kinds(s["kind"], s["variant"])
    if (facts and "facts" not in allowed) or (chart and "chart" not in allowed):
        raise ValueError("보조 숫자 띠는 아이콘 카드·로드맵·숫자와 까닭, 보조 그래프는 아이콘 카드·로드맵·육각 배지·숫자와 까닭·단계와 근거 모양에서만 써요. 모양을 바꾸거나 보조 칸을 비우세요.")
    both = s["variant"] == "chart_reasons"
    if facts and chart and not both:
        raise ValueError("보조 숫자 띠와 보조 그래프는 한 장에 하나만 써요.")
    if facts:
        s["kpis"] = _kpis_from_form(facts)
        if both and len(s["kpis"]) > 2:
            raise ValueError("숫자와 까닭 모양에는 숫자를 2개까지 써요.")
        if not chart:
            return
    chart_type = str(form.get("aux_chart_type") or "").strip() or ontology.CHART_TYPE_DEFAULT
    if chart_type not in ontology.CHART_TYPES:
        raise ValueError("알 수 없는 그래프 종류예요.")
    s["chart_type"], s["unit"] = chart_type, str(form.get("aux_unit") or "").strip()
    if s["kind"] != "kpi":  # 핵심 수치 장의 `note` 는 그 장의 기준·조건 한 줄이다
        s["note"] = str(form.get("aux_note") or "").strip()
    s["categories"], s["series"] = _chart_from_form(chart)


def _kpis_from_form(raw) -> list[dict]:
    """핵심 수치 칸: 한 줄에 `값 | 단위 | 이름 | 설명`."""
    items = []
    for n, line in enumerate(_lines(raw), start=1):
        cells = _cells(line)
        if len(cells) > 4:
            raise ValueError(f"핵심 수치 {n}번째 줄: 칸은 '값 | 단위 | 이름 | 설명' 네 개까지 써요.")
        value, unit, label, note = (cells + [""] * 4)[:4]
        if not value:
            raise ValueError(f"핵심 수치 {n}번째 줄: 맨 앞 칸에 값을 쓰세요.")
        items.append({"value": value, "unit": unit, "label": label, "note": note})
    if len(items) > ontology.MAX_KPIS:
        raise ValueError(f"핵심 수치는 한 장에 {ontology.MAX_KPIS}개까지 써요. 장을 나누세요.")
    return items


def _chart_from_form(raw) -> tuple[list[str], list[dict]]:
    """그래프 값 칸: 첫 줄은 `항목 | 계열 이름 …`, 다음 줄부터 `항목 이름 | 값 …`. 값은 숫자만 (단위는 단위 칸에)."""
    lines = _lines(raw)
    if not lines:
        return [], []
    head = _cells(lines[0])
    if len(head) < 2:
        raise ValueError("그래프 값의 첫 줄에는 '항목 | 계열 이름' 처럼 계열 이름을 쓰세요.")
    if all(parse_number(c) is not None for c in head[1:]):
        raise ValueError("그래프 값의 첫 줄은 값이 아니라 이름 줄이에요. '항목 | 계열 이름' 을 첫 줄에 쓰세요.")
    names = head[1:]
    if len(names) > ontology.MAX_CHART_SERIES:
        raise ValueError(f"그래프의 계열은 {ontology.MAX_CHART_SERIES}개까지 써요.")
    if len(lines) - 1 > ontology.MAX_CHART_POINTS:
        raise ValueError(f"그래프의 항목은 {ontology.MAX_CHART_POINTS}개까지 써요.")
    categories, columns = [], [[] for _ in names]
    for n, line in enumerate(lines[1:], start=2):
        cells = _cells(line)
        if not cells[0]:
            raise ValueError(f"그래프 값 {n}번째 줄: 맨 앞 칸에 항목 이름을 쓰세요.")
        if len(cells) != len(names) + 1:
            raise ValueError(f"그래프 값 {n}번째 줄: 값이 {len(names)}개여야 해요 (첫 줄의 계열 수와 같게).")
        for c, cell in enumerate(cells[1:]):
            number = parse_number(cell)
            if number is None:
                raise ValueError(f"그래프 값 {n}번째 줄: 숫자가 아닌 값이 있어요 ('{cell[:20]}'). 값에는 숫자만 쓰고 단위는 단위 칸에 쓰세요.")
            columns[c].append(number)
        categories.append(cells[0])
    if not categories:
        raise ValueError("그래프 값이 없어요. 둘째 줄부터 '항목 이름 | 값' 을 쓰세요.")
    return categories, [{"name": name, "values": values} for name, values in zip(names, columns)]


def _nodes_from_form(raw, dtype: str) -> list[dict]:
    """도식 항목 칸: 한 줄에 `이름 | 설명 | 묶음`. 묶음은 일정에서는 기간, 2×2 에서는 자리(왼쪽 위 …)다."""
    nodes = []
    for n, line in enumerate(_lines(raw), start=1):
        cells = _cells(line)
        if len(cells) > 3:
            raise ValueError(f"도식 항목 {n}번째 줄: 칸은 '이름 | 설명 | 묶음' 세 개까지 써요.")
        label, detail, group = (cells + [""] * 3)[:3]
        if not label:
            raise ValueError(f"도식 항목 {n}번째 줄: 맨 앞 칸에 이름을 쓰세요.")
        if dtype == "matrix":
            place = matrix_quadrant(group)
            if place is None:
                raise ValueError(f"도식 항목 {n}번째 줄: 2×2 도식의 묶음 칸에는 {' · '.join(ontology.MATRIX_QUADRANTS)} 가운데 하나를 쓰세요.")
            group = place
        nodes.append({"label": label, "detail": detail, "group": group})
    limit = ontology.DIAGRAM_MAX_NODES[dtype]
    if len(nodes) > limit:
        raise ValueError(f"{ontology.DIAGRAM_TYPES[dtype]} 도식의 항목은 한 장에 {limit}개까지 써요. 장을 나누세요.")
    return nodes


def _join_cells(cells: list[str]) -> str:
    """칸들을 ` | ` 로 잇는다 (뒤쪽 빈 칸은 뺀다)."""
    cells = list(cells)
    while cells and not cells[-1]:
        cells.pop()
    return " | ".join(cells)


def _join_aligned(values: list[str]) -> str:
    """본문 줄과 순서가 같은 칸의 글: 빈 자리는 `-` 로 (뒤쪽 빈 자리는 뺀다)."""
    values = list(values)
    while values and not values[-1]:
        values.pop()
    return "\n".join(v or BLANK_LINE for v in values)


def slide_to_form(slide: dict) -> dict:
    """슬라이드 dict 를 편집 폼에 보일 문자열로 바꾼다 (slide_from_form 의 역변환)."""
    out = {k: slide.get(k, "") for k in ("title", "key_message", "subtitle", "left_title", "right_title")}
    for key in ("bullets", "left", "right", "sources", "needs_check"):
        out[key] = "\n".join(slide.get(key) or [])
    out["columns"] = " | ".join(slide.get("columns") or [])
    out["rows"] = "\n".join(" | ".join(row) for row in slide.get("rows") or [])
    flow = slide.get("kind") == "bullets"
    out["summary_rows"] = _join_aligned([" | ".join(c for c in row if c) for row in slide.get("rows") or []]) if flow else ""
    if flow:
        out["rows"] = ""
    out["best_column"] = (slide.get("center") or "") if slide.get("kind") == "table" else ""
    out["steps"] = "\n".join(f"{st['name']}: {st['detail']}" if st["detail"] else st["name"] for st in slide.get("steps") or [])
    for key in VISUAL_TEXT_FIELDS:  # 옛 구성안에는 이 키들이 없다
        out[key] = slide.get(key) or ""
    out["kpis"] = "\n".join(_join_cells([str(i.get(k) or "") for k in ("value", "unit", "label", "note")]) for i in slide.get("kpis") or [] if isinstance(i, dict))
    out["nodes"] = "\n".join(_join_cells([str(n.get(k) or "") for k in ("label", "detail", "group")]) for n in slide.get("nodes") or [] if isinstance(n, dict))
    series = [x for x in slide.get("series") or [] if isinstance(x, dict)]
    lines = [" | ".join(["항목", *(str(x.get("name") or "") for x in series)])] if series else []
    for r, category in enumerate(slide.get("categories") or []):
        lines.append(" | ".join([str(category), *(number_text((x.get("values") or [])[r]) if r < len(x.get("values") or []) else "" for x in series)]))
    out["chart_data"] = "\n".join(lines)
    for key in EXTRA_FIELDS:
        out[key] = _join_aligned([str(v or "") for v in slide.get(key) or []])
    steps = [st for st in slide.get("steps") or [] if isinstance(st, dict)]
    out["step_tasks"] = _join_aligned([" / ".join(st.get("tasks") or []) for st in steps])
    out["step_outputs"] = _join_aligned([st.get("output") or "" for st in steps])
    aux = {"aux_kpis": "kpis", "aux_chart_type": "chart_type", "aux_chart_data": "chart_data", "aux_unit": "unit", "aux_note": "note"}
    for name, key in aux.items():  # 카드·단계 장에서는 같은 자료가 보조 칸에 보인다 (핵심 수치 장은 그래프만)
        own = slide.get("kind") in ("bullets", "steps") or (slide.get("kind") == "kpi" and key not in ("kpis", "note"))
        out[name] = out[key] if own else ""
        if own:
            out[key] = ""
    for name, key in ontology.EVIDENCE_FIELDS.items():
        own = slide.get("kind") in ("bullets", "steps", "kpi") and key in EVIDENCE_KEYS.get(slide.get("variant") or "", ())
        out[name] = out[key] if own else ""
        if own:
            out[key] = ""
    out["section"] = slide.get("section") or ""
    out["icons"] = "\n".join(slide.get("icons") or [])
    for k in ("bullets", "two_column", "table", "steps", "kpi", "diagram"):
        out[f"variant_{k}"] = (slide.get("variant") or "") if slide.get("kind") == k else ""
    out["cover_art"] = slide.get("cover_art") or ""
    out["cover_facts"] = "\n".join(_join_cells([str(f.get("value") or ""), str(f.get("label") or "")]) for f in slide.get("cover_facts") or [] if isinstance(f, dict))
    return out


def check_items(texts: list[str] | None, checked: list[str] | None = None) -> list[dict]:
    """확인 항목 문구를 화면용으로 바꾼다: 확인 안 한 근거 문제 → 확인 안 한 확인할 점 → 확인한 것 순서(각각 원래 순서)."""
    done = set(checked or [])
    items = [{"index": n, "text": t, "kind": check_kind(t), "checked": t in done} for n, t in enumerate(texts or []) if isinstance(t, str)]
    return sorted(items, key=lambda i: (i["checked"], i["kind"] != "evidence"))


def handled(slide: dict) -> int:
    """고치거나 빼거나 적어 넣어 항목이 없어진 확인할 곳의 수: 본 것으로 센다 (2027-01-01)."""
    n = slide.get("handled")
    return n if isinstance(n, int) and n > 0 else 0


def check_groups(slide: dict) -> list[list[dict]]:
    """확인할 곳마다 그 항목들(`check_items` 의 꼴과 차례). 이 장의 같은 문장을 가리키는 항목은 한 곳이다 (`slide_text.groups`). 묶음의 차례는 그 안의 첫 항목의 차례."""
    from app import slide_text

    items = [i for i in check_items(slide.get("needs_check"), slide.get("checked")) if not slide_text.name_gone(slide, i["text"])]
    if len(items) < 2:
        return [[i] for i in items]
    at = {text: n for n, texts in enumerate(slide_text.groups(slide)) for text in texts}
    out: dict[int, list[dict]] = {}
    for i in items:
        out.setdefault(at[i["text"]], []).append(i)
    return list(out.values())


def slide_check_state(slide: dict) -> dict:
    """한 장의 확인 현황: 안 한 근거 문제·확인할 점 개수, 확인한 개수, 카드에 쓸 단계(evidence / decide / clear). 세는 단위는 확인할 곳이다 (`check_groups`)."""
    items = [next((i for i in g if not i["checked"]), g[0]) for g in check_groups(slide)]  # 하나라도 안 봤으면 안 본 곳
    evidence = sum(1 for i in items if not i["checked"] and i["kind"] == "evidence")
    decide = sum(1 for i in items if not i["checked"] and i["kind"] == "decide")
    level = "evidence" if evidence else "decide" if decide else "clear"
    return {"evidence": evidence, "decide": decide, "done": sum(1 for i in items if i["checked"]) + handled(slide), "level": level}


def check_progress(outline: dict | None) -> dict:
    """구성안의 확인 진행: {"done": 확인한 곳, "total": 모든 곳, "left": 남은 곳, "text": "3/8 확인함"}. 확인할 것이 없는 구성안은 text 가 빈 글.
    화면은 확인할 곳의 수를 이것 하나로만 말한다 (장 수나 종류별 수를 섞지 않는다, 2027-01-01)."""
    states = [slide_check_state(s) for s in (outline or {}).get("slides") or [] if isinstance(s, dict)]
    done, left = sum(s["done"] for s in states), sum(s["evidence"] + s["decide"] for s in states)
    return {"done": done, "total": done + left, "left": left, "text": f"{done}/{done + left} 확인함" if done + left else ""}


def unresolved_check_count(outline: dict | None) -> int:
    """구성안 전체에서 아직 확인하지 않은 확인 항목(근거 문제 + 확인할 점)의 개수."""
    return sum(st["evidence"] + st["decide"] for st in (slide_check_state(s) for s in (outline or {}).get("slides") or [] if isinstance(s, dict)))


def open_check_slides(outline: dict | None) -> list[dict]:
    """확인하지 않은 항목이 남은 장: [{"index", "title", "open", "evidence"}] (장 번호는 0부터, evidence = 그중 근거 문제가 있는가). 안내가 그 장 카드로 잇는 데 쓴다."""
    found = []
    for i, s in enumerate((outline or {}).get("slides") or []):
        if not isinstance(s, dict):
            continue
        st = slide_check_state(s)
        if st["evidence"] + st["decide"]:
            found.append({"index": i, "title": s.get("title") or "(제목 없음)", "open": st["evidence"] + st["decide"], "evidence": bool(st["evidence"])})
    return found


def next_open_slide(outline: dict | None, index: int) -> int | None:
    """`index` 장의 확인을 마친 뒤 열 장: 그 장에 남은 것이 있으면 그 장, 없으면 뒤쪽의 남은 장, 뒤에 없으면 앞쪽의 남은 장. 다 확인했으면 None. (app.js 도 같은 차례다)"""
    left = [s["index"] for s in open_check_slides(outline)]
    return next((i for i in left if i >= index), left[0] if left else None)


def contact_lines(user: User) -> list[str]:
    """마무리 장에 붙는 연락처 줄: 제안서를 만드는(로그인한) 사용자의 이름과, 계정 화면에서 적어 둔 연락처가 있으면 그것."""
    name = (user.name or user.username or "").strip()
    lines = [f"담당 {name}"] if name else []
    if (user.contact or "").strip():
        lines.append(f"연락처 {user.contact.strip()}")
    return lines


INTERNAL_SUFFIX = "-internal"


def internal_deck_path(path: Path) -> Path:
    """고객용 파일 옆의 내부 검토용 파일 경로 (`deck-….pptx` → `deck-…-internal.pptx`)."""
    return path.with_name(path.stem + INTERNAL_SUFFIX + path.suffix)


def keep_checked(old: dict, new: dict) -> dict:
    """고친 장에서 더 이상 없는 문구는 확인 목록에서도 뺀다."""
    wanted = new.get("needs_check") or []
    return {**new, "checked": [t for t in old.get("checked") or [] if t in wanted], **({"handled": n} if (n := handled(old)) else {})}


def save_outline(db: Session, p: Proposal, slides: list[dict], undo: dict | None = None) -> None:
    """구성안의 장 목록을 저장한다. 저장 시각은 늘 이전보다 커진다.
    `undo`(한 장을 바꾸기 전의 옛 장 `{"index", "slide"}`. AI 다시 쓰기가 아니라 사람이 문장 하나를 고치거나 뺀 것이면 `act` 가 함께 있다)를 주면 "되돌리기" 용으로 남기고, 주지 않으면(다른 모든 저장) 지운다: 장 번호·내용이 바뀌면 옛 장이 맞지 않는다."""
    from app import past_proposals

    if any(checks.is_other_record(n) for s in slides if isinstance(s, dict) for n in s.get("needs_check") or []):
        slides = past_proposals.settle_notes(past_proposals.names(db, p), slides)
    now = datetime.now()
    if p.outline_updated_at is not None and now <= p.outline_updated_at:
        now = p.outline_updated_at + timedelta(microseconds=1)
    rest = {k: v for k, v in (p.outline or {}).items() if k != "slide_undo"}
    rest["made"] = {**(rest.get("made") or {}), "standard": outline_standard(p.outline)}  # 손으로 고쳐도 만든 기준은 그대로다 (고친 장에는 새 칸이 생겨 칸만으로는 가릴 수 없다)
    p.outline = {**rest, "slides": slides, **({"slide_undo": undo} if undo else {})}
    p.outline_updated_at = now
    if p.deck_name and p.status in ("deck", "outlined"):
        p.status = "outlined" if deck_is_stale(p) else "deck"  # 만든 제안서가 구성안과 달라졌으면 다시 만들어야 하는 건으로 되돌린다
    from app import materials

    materials.record_proposal(db, p)
    db.commit()


def reset_for_new_direction(p: Proposal, decks_dir: Path) -> None:
    """방향이 바뀌었을 때 구성안과 만든 제안서를 지우고, 이전 대화는 새 방향에 반영되지 않게 선을 긋는다. 커밋은 호출자가 한다."""
    deck = decks_dir / str(p.id) / p.deck_name if p.deck_name else None
    if deck is not None:
        internal_deck_path(deck).unlink(missing_ok=True)
        deck.with_suffix(".pdf").unlink(missing_ok=True)  # 제안서 PDF (베타 AJ, `pdf_export.pdf_path`)
    p.outline, p.outline_updated_at = None, None
    p.deck_name, p.deck_built_at = "", None
    p.chat_from_id = p.messages[-1].id if p.messages else None
    if deck is not None:
        deck.unlink(missing_ok=True)


def outline_is_legacy(outline: dict | None) -> bool:
    """제안서 스킬 3(섹션·장 모양·아이콘) 전에 만든 구성안인가: 섹션 목록도, 본문 장의 섹션·모양도 하나도 없다 (마무리의 `dark` 는 정리가 늘 붙이므로 보지 않는다).
    덱의 새 양식(목차·섹션 이름표·간지·장 모양·아이콘)은 AI가 구성안에 적은 값으로 그려지므로, 이런 구성안으로 PPT 만 다시 만들면 옛 모양 그대로다."""
    slides = [s for s in (outline or {}).get("slides") or [] if isinstance(s, dict)]
    if not slides or (outline or {}).get("sections"):
        return False
    return not any(s.get("section") or (s.get("variant") and s.get("kind") != "closing") for s in slides)


OUTLINE_STANDARD = 3  # 구성안을 만든 기준. 2 = 부제·보조 칸·규격별 가격 (제안서 PPT 품질 개선 2026-12-31), 3 = 근거를 함께 보이는 모양 넷 (같은 날). 만드는 규칙이 바뀌어 옛 구성안을 다시 만들게 할 때 올린다
_STANDARD_2_KEYS = ("remains", "decide", "how")  # 기준 2 의 구성안 정리가 모든 장에 늘 남기는 칸 (빈 값이라도)


def outline_standard(outline: dict | None) -> int:
    """이 구성안을 만든 기준. 만들 때 적은 표시(`made.standard`)가 있으면 그 값, 없으면(표시를 적기 전) 장마다 기준 2 의 칸이 있는지로 가린다."""
    made = (outline or {}).get("made")
    if isinstance(made, dict) and isinstance(made.get("standard"), int):
        return made["standard"]
    slides = [s for s in (outline or {}).get("slides") or [] if isinstance(s, dict)]
    return 2 if slides and all(k in s for s in slides for k in _STANDARD_2_KEYS) else 1


def outline_is_old(outline: dict | None) -> bool:
    """지금 기준보다 앞서 만든 구성안인가. PPT 만 다시 만들면 저장된 글과 그래프를 다시 그릴 뿐이라 새 품질이 들어가지 않는다."""
    return bool((outline or {}).get("slides")) and outline_standard(outline) < OUTLINE_STANDARD


_DECK_REV = re.compile(r"-[0-9a-f]{6}([0-9a-f]{10})\.pptx$")


def deck_rev(outline: dict | None) -> str:
    """고객용 PPT에 들어가는 구성안의 표시: PPT 파일 이름에 함께 적어 둔다. 확인 표시는 넣지 않는다.
    다만 확인하지 않은 리서치 자료는 확인해야 그 장이 들어가므로(`materials.withheld`) 그 확인은 넣는다."""
    def body(s):
        if not isinstance(s, dict):
            return s
        seen = s.get("checked") or []
        held = [[n, n in seen] for n in s.get("needs_check") or [] if checks.is_material_unverified(n)]
        return {**{k: v for k, v in s.items() if k not in ("checked", "handled", "needs_check")}, "_held": held}

    data = {**{k: v for k, v in (outline or {}).items() if k not in ("slide_undo", "made")}, "slides": [body(s) for s in (outline or {}).get("slides") or []]}
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()[:10]


def deck_is_stale(p: Proposal) -> bool:
    """만든 PPT 와 지금 구성안의 글이 다르면 True. "맞아요"만 눌렀으면 글은 그대로다. 표시가 없는 옛 파일은 구성안이 나중에 저장됐으면 True."""
    if (made := _DECK_REV.search(p.deck_name or "")) is not None and p.outline:
        return made[1] != deck_rev(p.outline)
    return p.deck_built_at is not None and p.outline_updated_at is not None and p.outline_updated_at > p.deck_built_at


def deck_is_old(p: Proposal, decks_dir: Path) -> bool:
    """두 파일로 나누기 전에 만든 제안서인가: 파일 이름은 있는데 내부 검토용(`-internal`) 짝이 없다. 이 파일은 노트가 든 것이라 내려받지 못하게 하고 다시 만들게 한다."""
    if not p.deck_name:
        return False
    return not internal_deck_path(Path(decks_dir) / str(p.id) / p.deck_name).is_file()


def start_job(db: Session, p: Proposal, kind: str, user: User, extra: dict | None = None, rows: list | None = None, new: bool = False) -> AIJob | None:
    """제안 건의 AI 작업을 시작한다. 이미 진행 중이면 None. 동시에 와도 하나만 들어간다.
    `rows`(대화 메시지 같은 함께 저장할 줄)는 작업과 같은 트랜잭션에 넣는다: 잠금·경쟁으로 실패하면 함께 저장되지 않는다.
    아직 커밋하지 않은 새 제안 건(`p.id is None` 이거나 `new`, 제안 건 만들기)은 제안 건·작업·`rows` 를 한 번에 커밋한다 (잠금에 막히면 제안 건도 남지 않는다)."""
    if new or p.id is None:
        db.add(p)
        db.flush()
        job = AIJob(kind=kind, input={"proposal_id": p.id, **(extra or {})}, requester_id=user.id, priority=0, status="pending")
        db.add(job)
        db.flush()
        p.active_job_id = job.id
        for row in rows or []:
            db.add(row)
        db.commit()
        db.refresh(p)
        return job
    db.refresh(p)
    if p.active_job is not None and p.active_job.status in ontology.JOB_ACTIVE:
        return None
    pid, previous = p.id, p.active_job_id
    db.rollback()  # 읽기 트랜잭션을 끝내고 쓰기를 새로 시작한다
    # 작업은 커밋 전에는 워커에게 보이지 않는다. 같은 트랜잭션에서 조건부 UPDATE 로 자리를 잡고, 졌으면 되돌린다.
    job = AIJob(kind=kind, input={"proposal_id": pid, **(extra or {})}, requester_id=user.id, priority=0, status="pending")
    db.add(job)
    db.flush()
    same = Proposal.active_job_id.is_(None) if previous is None else Proposal.active_job_id == previous
    claimed = db.execute(update(Proposal).where(Proposal.id == pid, same).values(active_job_id=job.id))
    if claimed.rowcount != 1:  # 다른 요청이 먼저 잡았다.
        db.rollback()
        return None
    for row in rows or []:
        db.add(row)
    db.commit()
    db.refresh(p)
    return job


STEPS = tuple(ontology.PROPOSAL_STEPS.items())  # 단계 표시줄 (정의는 ontology)
_STATUS_STEP = ontology.PROPOSAL_STATUS_STEP
_JOB_STEP = ontology.JOB_KIND_STEP
RECENT_MESSAGES = 6


def _has_selection(p: Proposal) -> bool:
    return p.selected_index is not None and 0 <= p.selected_index < len(p.directions or [])


def _has_outline(p: Proposal) -> bool:
    return bool(p.outline and p.outline.get("slides"))


def step_states(p: Proposal) -> list[dict]:
    """단계 표시줄의 칸. state: done(끝남) / current(지금 할 단계) / todo(갈 수 있음) / locked(아직 못 감, 링크 없음).

    지금 단계가 아닌 단계의 AI 작업이 돌고 있으면 그 칸은 busy(진행 중)이고, 아직 못 가는 단계여도 링크가 걸린다."""
    keys = [k for k, _ in STEPS]
    current = keys.index(_STATUS_STEP.get(p.status, "directions"))
    reachable = {"target": True, "directions": True, "chat": _has_selection(p), "outline": _has_outline(p), "deck": _has_outline(p)}
    working = open_section(p) if _job_running(p) else None
    steps = []
    for i, (key, label) in enumerate(STEPS):
        state = "done" if i < current else "current" if i == current else "todo" if reachable[key] else "locked"
        busy = working == key and i != current
        steps.append({
            "key": key, "label": label, "state": state, "busy": busy,
            "href": None if state == "locked" and not busy else f"#{key}",
        })
    return steps


def _job_running(p: Proposal) -> bool:
    job = p.active_job
    return job is not None and job.status in ontology.JOB_ACTIVE and job.kind in _JOB_STEP


def open_section(p: Proposal) -> str:
    """처음부터 펼쳐 둘 구역. 진행 중인 AI 작업이 있으면 그 작업의 구역, 아니면 상태가 가리키는 구역."""
    job = p.active_job
    if job is not None and job.status in ontology.JOB_ACTIVE and job.kind in _JOB_STEP:
        return _JOB_STEP[job.kind]
    if job is not None and job.status == "failed" and job.kind == "proposal_chat" and p.messages and p.messages[-1].role == "user":
        return "chat"  # 답변을 못 받은 대화: 실패 안내와 다시 시도가 거기 있다
    return _STATUS_STEP.get(p.status, "directions")


def section_summaries(p: Proposal, candidates: list[Solution]) -> dict[str, str]:
    """접힌 구역에 보이는 한 줄 요약."""
    if is_group(p):
        who = target_name(p) + (f" · 보낼 고객 {len(p.group_customers)}곳" if p.group_customers else "") + (f" · {p.bm.name}" if p.bm is not None else "")
    else:
        # 같은 이름(고객 이름이 든 프로젝트, 수주로 이어진 같은 이름의 영업기회)은 한 번만 (베타 점검 3차 2026-11-27)
        names = [target_name(p)]
        for extra in ((p.project.name if p.project is not None else ""), (p.opportunity.name if p.opportunity is not None else "")):
            if extra and extra not in names:
                if names[0] and names[0] in extra and len(names) == 1:
                    names[0] = extra  # "한빛병원" 다음 "한빛병원 냉방 …" 이면 긴 쪽 하나로
                else:
                    names.append(extra)
        who = " · ".join(n for n in names if n)
    # 숫자는 따로 부른다: 대상 줄은 "후보 솔루션 n개"(AI에 주는 후보), 방향 줄은 고른 방향의 "솔루션 n개"(조합). 방향을 고르기 전에는 조합 이야기를 하지 않는다
    target = f"{who} · 후보 솔루션 {len(candidates)}개" if candidates else who
    directions = p.directions or []
    if _has_selection(p):
        chosen = directions[p.selected_index]
        direction = f"{chosen['title']} · 솔루션 {len(chosen.get('solutions') or [])}개"
    else:
        direction = f"방향 {len(directions)}개" if directions else "아직 만들지 않음"
    if not _has_selection(p):
        chat = "방향을 고르면 시작할 수 있어요"
    elif p.messages:
        chat = f"대화 {len(p.messages)}개 · 마지막 메시지 {ui.short_datetime(p.messages[-1].created_at, date.today())}"
    else:
        chat = "아직 나눈 대화가 없어요"
    if _has_outline(p):
        slides = p.outline["slides"]
        checks = check_progress(p.outline)["text"]
        outline = f"{len(slides)}장" + (f" · {checks}" if checks else "")
    else:
        outline = "아직 만들지 않음"
    deck = f"마지막 생성 {ui.short_datetime(p.deck_built_at, date.today())}" if p.deck_name and p.deck_built_at else "아직 만들지 않음"
    return {"target": target, "directions": direction, "chat": chat, "outline": outline, "deck": deck}


# ---------------------------------------------------------------- 구성안 AI 검토 (베타 AI)

REVIEW_CHANGES_MAX = 8
_REVIEW_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_COUNT_WORD = re.compile(r"([1-9])\s*(?:단계|가지)")  # "4단계", "3가지": 초안의 항목 수를 센 말이라 새 수치로 보지 않는다


def _section_texts(outline: dict) -> list[str]:
    """목차·간지에 보이는 섹션 이름과 요약 (제안서 스킬 3)."""
    return [str(x.get(k) or "") for x in outline.get("sections") or [] if isinstance(x, dict) for k in ("name", "summary")]


def _visible_texts(slide: dict) -> list[str]:
    """고객에게 보이는 글 (출처·확인 항목은 뺀다)."""
    out = [str(slide.get(k) or "") for k in ("title", "key_message", "subtitle", "left_title", "right_title", "unit", "note", "center", "axis_x", "axis_y")]
    out += [str(f.get(k) or "") for f in slide.get("cover_facts") or [] if isinstance(f, dict) for k in ("value", "label")]  # 표지 세 마디 (제안서 스킬 2)
    for key in ("bullets", "left", "right", "columns", "categories", "remains", "decide", "how"):
        out += [str(v) for v in slide.get(key) or []]
    out += [str(c) for row in slide.get("rows") or [] for c in row]
    out += [str(st.get(k) or "") for st in slide.get("steps") or [] if isinstance(st, dict) for k in ("name", "detail", "output")]
    out += [str(t) for st in slide.get("steps") or [] if isinstance(st, dict) for t in st.get("tasks") or []]
    out += [str(i.get(k) or "") for i in slide.get("kpis") or [] if isinstance(i, dict) for k in ("value", "unit", "label", "note")]
    out += [str(n.get(k) or "") for n in slide.get("nodes") or [] if isinstance(n, dict) for k in ("label", "detail", "group")]
    for s in slide.get("series") or []:
        if isinstance(s, dict):
            out.append(str(s.get("name") or ""))
            out += [str(v) for v in s.get("values") or []]
    return out


def _numbers(texts: list[str]) -> set[str]:
    """글 속 숫자들을 같은 모양으로 (읽는 대로 적은 금액은 숫자 하나로, 쉼표 떼기, 소수 끝 0 떼기)."""
    found = set()
    for text in texts:
        text = _COUNT_WORD.sub("", money.one_number(text))
        for m in _REVIEW_NUMBER.findall(text):
            n = m.replace(",", "")
            if "." in n:
                n = n.rstrip("0").rstrip(".")
            found.add(n)
    return found


def review_changes(raw) -> list[str]:
    """AI 검토가 적은 고친 점: 빈 줄을 빼고 8개까지, 한 줄 200자까지."""
    items = [str(c).strip()[:200] for c in (raw or []) if str(c).strip()]
    return _unique(items)[:REVIEW_CHANGES_MAX]


SKILL_LEAK_CHECK = "작성 지침 이름이 슬라이드에 들어 있어요"


def flag_skill_leaks(outline: dict, items: list[dict]) -> dict:
    """고른 작성 지침의 이름이나 id 가 고객에게 보이는 글에 들어간 장의 확인할 점에 `SKILL_LEAK_CHECK` 를 한 번 더한다 (제안서 스킬 1).
    줄은 지우지 않는다: 고객 글일 수도 있다. 새 dict 를 돌려준다."""
    words = [w.casefold() for it in items for w in (it.get("name"), it.get("id")) if w and str(w).strip()]
    if not words:
        return outline
    slides = []
    for s in outline.get("slides") or []:
        text = "\n".join(_visible_texts(s)).casefold()
        checks = list(s.get("needs_check") or [])
        if any(w in text for w in words) and SKILL_LEAK_CHECK not in checks:
            s = {**s, "needs_check": checks + [SKILL_LEAK_CHECK]}
        slides.append(s)
    return {**outline, "slides": slides}


PAST_RESULT_CHECK = "우리의 지난 수주나 실패를 말하는 글인지 확인해 주세요"


def flag_past_results(outline: dict) -> dict:
    """우리의 지난 결과를 말하는 것일 수도 있는 글이 있는 장의 확인할 점에 `PAST_RESULT_CHECK` 를 한 번 더한다 (2027-01-01, `past_results.maybe`).
    줄은 지우지 않는다: 고객 설비의 실패처럼 보통 글일 수도 있다. 분명한 글은 고객용 파일을 만들 때 `deck.has_internal_mark` 가 뺀다. 새 dict 를 돌려준다."""
    slides = []
    for s in outline.get("slides") or []:
        checks = list(s.get("needs_check") or [])
        if PAST_RESULT_CHECK not in checks and any(past_results.maybe(x) for x in _visible_texts(s)):
            s = {**s, "needs_check": checks + [PAST_RESULT_CHECK]}
        slides.append(s)
    return {**outline, "slides": slides}


def _mixed_price_left(note: str, texts: str, numbers: set[str]) -> bool:
    """`checks.price_mixed` 항목이 가리키는 가격이 글에 아직 있는가."""
    value = checks.price_mixed_value(note)
    if "~" in value:
        return any("~".join(pair) == value for line in texts.splitlines() for pair in _line_ranges(line))
    return value in numbers


LOST_MARK = "확인하지 않은 자료의 표시를 옮길 장을 정할 수 없어요"


def _follow_marks(draft: dict, reviewed: dict, slides: list[dict]) -> bool:
    """초안에서 미확인 자료의 장에만 있던 숫자를 검토가 다른 장에 썼으면 그 장에도 같은 확인할 점을 붙인다 (`slides` 를 고친다).
    표시가 있는 장에 그 숫자가 남아 있어 고객용에서 어차피 걸러지는 장은 그대로 둔다. 표시를 붙일 수 없는 자리(제목, 섹션 글)에 남으면 False."""
    from app import materials  # 순환 참조를 피해 늦게 불러온다

    old = draft.get("slides") or []
    marked = [(_numbers(_visible_texts(old[i])), [c for c in old[i].get("needs_check") or [] if checks.is_material_unverified(c)]) for i in materials.withheld(draft)]
    guarded = materials._held_numbers(draft)

    def loose() -> set[str]:
        return guarded - materials._held_numbers({"slides": slides})

    for s in sorted(slides, key=lambda x: not x.get("sources")):  # 출처가 있는 장부터: 그 장이 막히면 숫자가 다시 걸러진다
        if any(checks.is_material_unverified(c) for c in s.get("needs_check") or []):
            continue
        if used := _numbers(_visible_texts(s)) & loose():
            s["needs_check"] = _unique([*(s.get("needs_check") or []), *(c for numbers, notes in marked if numbers & used for c in notes)])
    return not _numbers([str(reviewed.get("title") or ""), *_section_texts(reviewed), *(str(s.get("section") or "") for s in slides)]) & loose()


def accept_review(draft: dict, reviewed: dict) -> tuple[dict | None, str]:
    """AI 검토가 고친 구성안을 받아들일지 정한다. 받으면 (구성안, ""), 버리면 (None, 이유).

    검토자는 자료 파일을 읽지 않으므로 새 사실을 더할 수 없다: 초안에 없는 숫자가 고객에게 보이는 글에 있으면 통째로 버린다.
    출처는 초안에 있던 경로만 남긴다. 초안의 확인 항목 중 검토본에서 빠진 것은 같은 제목의 장(없으면 같은 자리의 본문 장)에 되돌려 붙인다:
    확인 항목은 근거 문제를 알리는 장치라 검토가 지울 수 없다. 확인한 표시(`checked`)는 새 구성안이라 비어 있다.
    확인하지 않은 리서치 자료의 표시는 고객용에서 그 장과 숫자를 막으므로 자리로 짐작하지 않는다: 그 장의 숫자를 쓴 장에 옮기고(`_follow_marks`), 없으면 같은 제목의 장에, 그것도 없으면 검토를 버린다."""
    slides = [dict(s) for s in reviewed.get("slides") or []]
    if not slides:
        return None, "검토본에 슬라이드가 없어요"
    draft_slides = draft.get("slides") or []
    price_notes = [c for s in draft_slides for c in s.get("needs_check") or [] if checks.is_price_mixed(c)]  # 서버가 자료에서 찾아 적은 올바른 가격으로는 고칠 수 있다
    allowed = _numbers([t for s in draft_slides for t in _visible_texts(s)] + _section_texts(draft) + price_notes)
    new = sorted(_numbers([t for s in slides for t in _visible_texts(s)] + _section_texts(reviewed)) - allowed)
    if new:
        return None, "초안에 없는 숫자가 들어갔어요: " + ", ".join(new[:5])
    draft_sources = {src for s in draft_slides for src in s.get("sources") or []}
    for s in slides:
        s["sources"] = [src for src in s.get("sources") or [] if src in draft_sources]
    if not _follow_marks(draft, reviewed, slides):
        return None, LOST_MARK
    present = {c for s in slides for c in s.get("needs_check") or []}
    seen = _numbers([t for s in slides for t in _visible_texts(s)])
    texts = "\n".join(t for s in slides for t in _visible_texts(s))
    present |= {c for c in price_notes if not _mixed_price_left(c, texts, seen)}  # 고친 가격의 확인 항목은 되돌려 붙이지 않는다
    body = [i for i, s in enumerate(slides) if s.get("kind") not in ("cover", "closing")] or list(range(len(slides)))
    by_title = {s.get("title"): i for i, s in enumerate(slides) if s.get("title")}
    for pos, s in enumerate(draft_slides):
        missing = [c for c in s.get("needs_check") or [] if c not in present]
        if not missing:
            continue
        target = by_title.get(s.get("title"))
        if target is None and any(checks.is_material_unverified(c) for c in missing):
            return None, LOST_MARK
        if target is None:
            target = min(body, key=lambda i: abs(i - pos))
        slides[target]["needs_check"] = _unique(list(slides[target].get("needs_check") or []) + missing)
        present.update(missing)
    for s in slides:
        s["checked"] = []
        if s.get("kind") not in ("cover", "closing") and not s.get("sources") and not s.get("needs_check"):
            s["needs_check"] = [NO_SOURCE_NOTE]
    return {**reviewed, "slides": slides}, ""
