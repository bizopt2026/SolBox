"""리서치 자료의 보관·묶기·메모·쓰인 곳 (디자인팀 시안 2026-12-31, 화면 `research/candidates.html`·`run.html`). 무엇이 리서치 자료인지는 `app/candidates.py` 가 정한다.

- **보관** (`shelve`): 지우지 않고 치워 둔다 (`solutions.candidate_shelved_at`). 이어진 곳은 그대로다. 고르는 칸과 AI 재료는 `usable()` 조건을 써서 보관한 것을 뺀다.
- **묶기** (`join`): 같은 이야기가 다른 조사에 또 나오면 새로 만들지 않고 그 자료에 묶는다 (`candidate_items` 한 줄). 자동으로 묶지 않고, 담을 때 `similar` 가 찾으면 물어본다.
- **나온 조사** (`seen`): 처음 만든 항목(`solutions.origin_*`)과 묶은 항목을 함께, 최근 조사부터. 조사를 지우면 `keep_items` 가 지우기 전에 글을 떠 둬서 내용과 출처가 남는다.
- **쓰인 곳** (`uses`): 이미 이어진 기록(제안·영업기회·본부 영업기회 …). 볼 수 없는 기록은 이름 없이 종류만 준다."""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import and_, func, select, update
from sqlalchemy.orm import Session, selectinload

from app import candidates, checks, ontology
from app.models import AIThread, CandidateItem, ResearchReport, ResearchRun, Solution
from app.sources import describe_source

MEMO_MAX = 2000
SIMILAR_NAME = 0.72  # 이름의 두 글자 조각이 이만큼 겹치면 비슷한 자료로 보고 묻는다
SIMILAR_WITH_SOURCE = 0.4  # 같은 출처를 함께 가리키면 이만큼만 겹쳐도 묻는다
REPORT_CODE = "research_report"  # AI 대화의 대상 코드 (보고서 안의 항목)


RUN_KINDS = {"regular": "정기 조사", "question": "질문 조사"}


def run_kind(run: ResearchRun) -> str:
    return "question" if run.trigger == "question" else "regular"


def usable():
    """쓰는 리서치 자료(보관하지 않은 것)의 조건. 고르는 칸과 AI 재료가 쓴다: `select(Solution).where(usable()).execution_options(**candidates.WITH)`."""
    return and_(Solution.candidate_since.is_not(None), Solution.candidate_shelved_at.is_(None))


# ---- 조사 항목 하나 ----

@dataclass
class Found:
    """자료가 나온 조사 항목 하나. `run_id` 가 없으면 조사가 지워졌다."""
    area: str  # suggest / market / tech / policy, 모르면 ""
    day: date | None
    title: str = ""
    body: str = ""
    reason: str = ""
    sources: list = field(default_factory=list)  # 웹 출처 {"title", "url", "opened"} 또는 우리 기록 {"path"}
    flag: str = ""  # "unopened" 본문 미확인 / "nolink" 출처 없음
    run_id: int | None = None
    run_name: str = ""  # 정기 조사 / 질문 조사
    report_id: int | None = None
    item_key: str = ""
    row_id: int | None = None  # 묶은 줄이면 그 번호

    @property
    def area_name(self) -> str:
        return ontology.CANDIDATE_AREAS.get(self.area, "종류 모름")

    @property
    def area_short(self) -> str:
        return ontology.CANDIDATE_AREAS_SHORT.get(self.area, "종류 모름")

    @property
    def param(self) -> str:
        return item_param(self.report_id, self.item_key) if self.report_id else ""

    @property
    def url(self) -> str | None:
        return f"/research/runs/{self.run_id}?item={self.param}" if self.run_id else None


def item_param(report_id: int, item_key: str) -> str:
    """조사 상세의 `?item=` 값: "12-trend-3"."""
    return f"{report_id}-{item_key.replace(':', '-')}"


def flag_of(notes, sources) -> str:
    """확인 표시: 출처가 하나도 없으면 "nolink", 출처는 있지만 본문을 열어 보지 못했으면 "unopened"."""
    if not sources:
        return "nolink"
    return "unopened" if any(checks.is_unopened(n) for n in notes or []) else ""


def area_of(report: ResearchReport) -> str:
    return "suggest" if report.kind == "suggest" else report.area


def item_data(db: Session, report: ResearchReport, item_key: str) -> dict | None:
    """보고서 항목의 글 `{"title", "body", "reason", "sources", "flag"}` (솔루션 번호는 이름으로 바꾼다). 없는 항목이면 None."""
    from app import research

    found = research._item(report, item_key)
    if found is None:
        return None
    source, item = found
    say = lambda k: research.humanize_ids(db, item.get(k) or "").strip()  # noqa: E731
    if source == "suggestion":
        sources = [{"path": p} for p in item.get("sources") or [] if isinstance(p, str) and p]
        return {"title": say("title"), "body": say("detail"), "reason": say("reason"), "sources": sources, "flag": flag_of([], sources)}
    sources = [{"title": s.get("title") or s.get("url") or "", "url": s.get("url") or "", "opened": bool(s.get("opened", True))}
               for s in item.get("sources") or [] if isinstance(s, dict)]
    return {"title": say("headline"), "body": say("summary"), "reason": "", "sources": sources, "flag": flag_of(item.get("needs_check"), sources)}


def _found(db: Session, report: ResearchReport | None, item_key: str) -> Found | None:
    data = item_data(db, report, item_key) if report is not None else None
    if data is None:
        return None
    return Found(area_of(report), report.run.started_at.date(), **data, run_id=report.run_id, run_name=RUN_KINDS[run_kind(report.run)], report_id=report.id, item_key=item_key)


def _reports(db: Session, ids) -> dict[int, ResearchReport]:
    ids = sorted({i for i in ids if i})
    return {r.id: r for start in range(0, len(ids), candidates.CHUNK) for r in db.scalars(
        select(ResearchReport).where(ResearchReport.id.in_(ids[start:start + candidates.CHUNK])).options(selectinload(ResearchReport.run)))}


def _rows(db: Session, ids) -> dict[int, list[CandidateItem]]:
    ids, out = sorted(set(ids)), defaultdict(list)
    for start in range(0, len(ids), candidates.CHUNK):
        for row in db.scalars(select(CandidateItem).where(CandidateItem.solution_id.in_(ids[start:start + candidates.CHUNK])).order_by(CandidateItem.id)):
            out[row.solution_id].append(row)
    return out


def seen(db: Session, materials: list[Solution]) -> dict[int, list[Found]]:
    """자료마다 나온 조사 항목, 최근 조사부터 (같은 날이면 나중 것부터). 유래가 없는 옛 등록은 빈 목록. 질의 수는 자료 수와 무관."""
    rows = _rows(db, [s.id for s in materials])
    first = {s.id: s.origin_id for s in materials if s.origin_type == ontology.ORIGIN_RESEARCH and s.origin_id and s.origin_item}
    reports = _reports(db, [*first.values(), *(r.report_id for group in rows.values() for r in group)])
    out: dict[int, list[Found]] = {}
    for s in materials:
        found = [_found(db, reports.get(first.get(s.id)), s.origin_item or "")] if s.id in first else []
        for r in rows.get(s.id, []):
            live = _found(db, reports.get(r.report_id), r.item_key) if r.report_id else None
            f = live or Found(r.area, r.day, **{k: v for k, v in (r.data or {}).items() if k in ("title", "body", "reason", "sources", "flag")})
            f.row_id = r.id
            found.append(f)
        out[s.id] = sorted((f for f in found if f), key=lambda f: (f.day or date.min, f.run_id or 0, f.row_id or 0), reverse=True)
    return out


def registered(db: Session, report_ids) -> dict[str, Solution]:
    """이 보고서들의 항목에서 나온 기록 `{"<보고서>:<항목 키>": 기록}`: 처음 만든 것과 묶은 것."""
    ids, out = [i for i in report_ids if i], {}
    if not ids:
        return out
    for row, s in db.execute(select(CandidateItem, Solution).join(Solution, Solution.id == CandidateItem.solution_id).where(CandidateItem.report_id.in_(ids))
                             .execution_options(**candidates.WITH)):
        out[f"{row.report_id}:{row.item_key}"] = s
    for s in db.scalars(select(Solution).where(Solution.origin_type == ontology.ORIGIN_RESEARCH, Solution.origin_id.in_(ids)).order_by(Solution.id.desc())
                        .execution_options(**candidates.WITH)):
        out[f"{s.origin_id}:{s.origin_item}"] = s  # 같은 항목이 둘이면 가장 먼저 등록한 것
    return out


def counts_by_run(db: Session, run_ids) -> dict[int, int]:
    """조사마다 자료로 담은 수 (한 자료에 여러 항목을 묶었으면 하나로 센다)."""
    ids, sets = sorted(set(run_ids)), defaultdict(set)
    for start in range(0, len(ids), candidates.CHUNK):
        chunk = ids[start:start + candidates.CHUNK]
        for run_id, sid in db.execute(select(ResearchReport.run_id, Solution.id).join(Solution, and_(
                Solution.origin_type == ontology.ORIGIN_RESEARCH, Solution.origin_id == ResearchReport.id, Solution.candidate_since.is_not(None)))
                .where(ResearchReport.run_id.in_(chunk)).execution_options(**candidates.WITH)):
            sets[run_id].add(sid)
        for run_id, sid in db.execute(select(ResearchReport.run_id, CandidateItem.solution_id).join(CandidateItem, CandidateItem.report_id == ResearchReport.id)
                                      .where(ResearchReport.run_id.in_(chunk))):
            sets[run_id].add(sid)
    return {k: len(v) for k, v in sets.items()}


def active_count(db: Session) -> int:
    """보관을 뺀 자료 수 (구역 탭의 숫자)."""
    return db.scalar(select(func.count()).select_from(Solution).where(usable()).execution_options(**candidates.WITH)) or 0


# ---- 비슷한 자료 찾기와 묶기 ----

def _letters(text: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text or "").casefold())


def closeness(a: str, b: str) -> float:
    """두 이름의 닮음 0~1: 띄어쓰기·기호를 뺀 두 글자 조각이 겹치는 비율 (Dice)."""
    a, b = _letters(a), _letters(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    x, y = {a[i:i + 2] for i in range(len(a) - 1)}, {b[i:i + 2] for i in range(len(b) - 1)}
    return 2 * len(x & y) / (len(x) + len(y)) if x and y else 0.0


def similar(db: Session, report: ResearchReport, item_key: str) -> Solution | None:
    """담으려는 항목과 비슷한 자료 하나 (보관한 것도 본다). 확신이 없으면 None: 묻지 않고 그냥 담는다."""
    data = item_data(db, report, item_key)
    if data is None:
        return None
    links = {s["url"] for s in data["sources"] if s.get("url")}
    materials = candidates.listing(db)
    found_of = seen(db, materials)
    best, score = None, 0.0
    for s in materials:
        found = found_of[s.id]
        near = max([closeness(data["title"], s.name), *(closeness(data["title"], f.title) for f in found)])
        shared = bool(links) and any(x.get("url") in links for f in found for x in f.sources)
        if near >= (SIMILAR_WITH_SOURCE if shared else SIMILAR_NAME) and near + shared > score:
            best, score = s, near + shared
    return best


def _lock(db: Session, report_id: int) -> None:
    db.execute(update(ResearchReport).where(ResearchReport.id == report_id).values(id=ResearchReport.id).execution_options(synchronize_session=False))


def join(db: Session, material: Solution, report: ResearchReport, item_key: str, user_id: int | None) -> bool:
    """항목을 있는 자료에 묶는다. 보관한 자료면 다시 꺼낸다. 이미 담긴 항목이면 아무것도 하지 않고 False. 커밋은 부르는 쪽."""
    _lock(db, report.id)
    if registered(db, [report.id]).get(f"{report.id}:{item_key}") is not None:
        return False
    data = item_data(db, report, item_key)
    if data is None or not candidates.is_candidate(material):
        return False
    db.add(CandidateItem(solution_id=material.id, report_id=report.id, item_key=item_key, area=area_of(report), day=report.run.started_at.date(), data=data,
                         created_by_id=user_id))
    material.candidate_shelved_at = None
    db.flush()
    return True


def unjoin(db: Session, material: Solution, report_id: int, item_key: str, *, shelve_again: bool = False) -> bool:
    """방금 묶은 것을 푼다. `shelve_again` 은 보관에서 꺼내 묶었던 것이면 다시 보관한다."""
    row = db.scalar(select(CandidateItem).where(CandidateItem.solution_id == material.id, CandidateItem.report_id == report_id, CandidateItem.item_key == item_key))
    if row is None:
        return False
    db.delete(row)
    if shelve_again:
        material.candidate_shelved_at = datetime.now()
    db.flush()
    return True


def keep_items(db: Session, report_ids: list[int]) -> None:
    """조사를 지우기 전에 부른다: 이 보고서들에서 나온 자료의 항목 글을 떠 두고 번호를 비운다. 그래서 조사를 지워도 자료의 내용·출처·날짜가 남는다. 커밋은 부르는 쪽."""
    if not report_ids:
        return
    reports = _reports(db, report_ids)
    for s in db.scalars(select(Solution).where(Solution.origin_type == ontology.ORIGIN_RESEARCH, Solution.origin_id.in_(report_ids), Solution.origin_item.is_not(None))
                        .execution_options(**candidates.WITH)).all():
        report = reports.get(s.origin_id)
        data = item_data(db, report, s.origin_item) if report is not None else None
        if data is not None:
            db.add(CandidateItem(solution_id=s.id, report_id=None, item_key=s.origin_item, area=area_of(report), day=report.run.started_at.date(), data=data))
    for row in db.scalars(select(CandidateItem).where(CandidateItem.report_id.in_(report_ids))).all():
        row.report_id = None  # 글(data)·분야·날짜는 묶을 때 이미 떠 두었다
    db.flush()


# ---- 보관·메모·담기 되돌리기 ----

def shelve(db: Session, material: Solution, on: bool) -> bool:
    """보관하거나 다시 꺼낸다. 바뀐 것이 없으면 False. 커밋은 부르는 쪽."""
    if not candidates.is_candidate(material) or bool(material.candidate_shelved_at) == on:
        return False
    material.candidate_shelved_at = datetime.now() if on else None
    db.flush()
    return True


def can_unpick(db: Session, material: Solution, report_id: int, item_key: str) -> bool:
    """담기를 되돌려도 잃는 것이 없는가: 그 항목으로 만들었고, 묶은 것·메모·첨부·이어진 기록이 없고, 솔루션에서 옮겨 온 것이 아니다."""
    if not candidates.is_candidate(material) or (material.origin_type, material.origin_id, material.origin_item) != (ontology.ORIGIN_RESEARCH, report_id, item_key):
        return False
    if material.candidate_memo or material.files or _rows(db, [material.id]) or candidates.links_of(db, [material.id]):
        return False
    return material.id not in ((candidates.move_state(db) or {}).get("moved") or [])


def threads_back(db: Session, material: Solution) -> None:
    """담을 때 자료로 옮긴 AI 대화를 조사 항목으로 돌려보낸다 (`research.move_item_threads` 의 반대). 자료에서 새로 시작한 대화는 그 항목의 대화가 된다."""
    for t in db.scalars(select(AIThread).where(AIThread.target_type == "solution", AIThread.target_id == material.id)):
        t.target_type, t.target_id, t.target_item = REPORT_CODE, material.origin_id, material.origin_item
        t.origin_type = t.origin_id = None
        t.origin_item = ""


# ---- 쓰인 곳 ----

@dataclass(frozen=True)
class Use:
    """자료가 쓰인 곳 하나. `name` 이 None 이면 볼 수 없는 기록이라 종류만 보인다."""
    kind: str  # 대상 유형 코드 ("proposal", "opportunity" …)
    label: str
    id: int | None = None
    name: str | None = None
    href: str | None = None
    by: str = "user"  # "ai" AI가 근거로 인용 / "user" 사람이 붙여 둠
    where: str = ""  # 어디에 ("방향 1", "구성안 3쪽")


def uses(db: Session, materials: list[Solution]) -> dict[int, list[Use]]:
    """자료마다 쓰인 곳. 팀 보기 범위에 걸린 기록은 이름 없이 센다. 같은 기록은 한 번만."""
    from app import relations, visibility

    ids = [s.id for s in materials]
    out: dict[int, list[Use]] = {i: [] for i in ids}
    if not ids:
        return out
    reach: dict[tuple[str, int], set[int]] = defaultdict(set)  # (유형, 자료) -> 이어진 번호
    with visibility.unfiltered(db), candidates.included(db):
        for _label, key, to in candidates.LINKS:
            for start in range(0, len(ids), candidates.CHUNK):
                for i, found in relations._reach(db, "solution", ids[start:start + candidates.CHUNK], key, to).items():
                    reach[to, i] |= found
    for kind in dict.fromkeys(to for _l, _k, to in candidates.LINKS):
        wanted = set().union(*(v for (k, _i), v in reach.items() if k == kind))
        shown = {o.id: o for o in relations._load(db, kind, wanted)} if wanted else {}
        items = relations._describe(db, kind, list(shown.values()), "solution") if shown else {}
        for i in ids:
            for target in sorted(reach.get((kind, i), ()), reverse=True):
                it = items.get(target)
                out[i].append(Use(kind, ontology.TYPES[kind].label, target if it else None, it.label if it else None, it.url if it else None))
    return out


def added(db: Session, material: Solution, found: list[Found]) -> list[tuple[str, str]]:
    """사람이 덧붙인 내용 [(이름, 글)]: 메모, 고친 설명, 파트너·분야·사업방식·활용 방향·발굴 단계 가운데 있는 것만."""
    from app import business_types

    first = next((f for f in found if (f.report_id, f.item_key) == (material.origin_id, material.origin_item)), None) or (found[-1] if found else None)
    out = [("메모", material.candidate_memo)]
    if first is not None:  # 담을 때 넣은 글과 다르면 사람이 고친 것
        if material.summary.strip() and material.summary.strip() not in (first.body, first.reason):
            out.append(("고친 한 줄 소개", material.summary))
        if (text := _own_text(db, material.description, first)):
            out.append(("고친 설명", text))
    out += [("파트너", material.partner.name if material.partner else ""), (ontology.prop("solution", "field"), material.field.name if material.field else ""),
            (ontology.prop("solution", "business_types"), ", ".join(ontology.BUSINESS_TYPES[c] for c in material.business_type_codes)),
            ("활용 방향", material.usage_direction), ("적용 가능 유형", material.applicable_types), ("태그", ", ".join(t.strip() for t in (material.tags or "").split(",") if t.strip())),
            ("바꾼 발굴 단계", ontology.STAGES.get(material.stage, "") if material.stage != ontology.STAGE_DEFAULT else "")]
    return [(k, v.strip()) for k, v in out if v and v.strip()]


_REGISTERED = re.compile(r"리서치\(\d{4}-\d{2}-\d{2}\)에서 등록")


def _own_text(db: Session, description: str, first: Found) -> str:
    """설명에서 담을 때 저절로 들어간 줄(내용·근거·출처·등록 표시, `research._item_lines`)을 뺀 나머지: 사람이 쓴 글."""
    auto = {line.strip() for line in f"{first.body}\n{first.reason}\n근거: {first.reason}".splitlines()}
    auto |= {f"- {describe_source(db, s['path'])['label']}" for s in first.sources if s.get("path")}
    links = [s["url"] for s in first.sources if s.get("url")]

    def own(line: str) -> bool:
        return bool(line) and line not in auto and not _REGISTERED.fullmatch(line) and not (line.startswith("- ") and any(u in line for u in links))

    return "\n".join(line for line in (description or "").splitlines() if own(line.strip()))
