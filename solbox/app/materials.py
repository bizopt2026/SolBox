"""리서치 자료를 다른 업무의 근거로 쓰기 (사용자 결정 2026-12-31): 자료 고르기 · 쓰인 곳 · 출처 표시. 규칙은 이 파일 한 곳이다.
(리서치 자료가 무엇이고 솔루션과 어떻게 가르는지는 `app/candidates.py`)

- **고르기** (`related`, `for_ai`): 대상의 글(고객·이름·요청 메모)과 자료의 이름·요약·본문에서 겹치는 낱말로 고른다. AI 를 부르지 않으므로 사용량이 늘지 않고 같은 글에는 늘 같은 답이다.
  AI 에게는 사람이 붙인 자료를 먼저, 모자라면 관련 있는 것을 채워 몇 건만 준다 (`AI_LIMIT`). 보관한 자료와 사람이 그 기록에서 뺀 자료는 주지 않는다.
- **쓰인 곳** (`uses`, 표 `material_uses`): 자료 하나와 쓰는 기록 하나가 한 줄. `attached_at` 은 사람이 붙인 것, `cited_at` 은 AI 가 근거로 인용한 것, `excluded_at` 은 사람이 뺀 것이다.
  솔루션이던 때 이미 이어져 있던 기록(`candidates.LINKS`)도 "붙여 둠"으로 함께 보인다. 볼 수 없는 팀 기록은 이름 없이 종류만 보인다.
- **출처**: AI 는 자료를 지식 사본 경로(`solutions/<번호>/card.md`)로 인용한다. 화면은 이미 있는 출처 칩(`source_chip`, `md` 거르개)이 그 경로를
  "리서치 자료 | 이름 · 12/28 조사" 로 바꿔 자료로 잇고, 자료에서 원래 조사로 간다 (두 번 눌러 원래 조사까지).
- **근거 상태** (`Info.state`): 원래 조사의 출처를 서버가 열어 봤으면 ok, 링크만 있으면 unopened(본문 미확인), 링크가 없으면 none(출처 없음). 쓰는 곳까지 따라가 표시된다.
  발굴 제안은 근거로 든 조사에 확인된 본문이 하나라도 있으면 ok 다 (사용자에게 보이는 배지는 이 값 하나).
  고객에게 보이는 글의 근거로는 더 엄하게, 근거로 든 동향이 **모두** 확인된 자료만 준다 (`Info.proven`, `customer_safe`).
- 자료의 글은 웹에서 온 데이터다. 프롬프트에는 `prompt_block` 의 울타리 안에만 넣고, 그 안의 지시를 따르지 않게 한다."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import delete, event, func, or_, select
from sqlalchemy.orm import Session

from app import candidates, checks, ontology, research_materials
from app.models import AIJob, MaterialUse, ResearchReport, Solution, User
from app.research_materials import Use

AI_LIMIT = 4  # AI 에게 저절로 골라 주는 자료 수
AI_MAX = 8  # 사람이 붙인 것까지 합친 상한 (느려지거나 사용량이 늘지 않게)
SUGGEST_LIMIT = 5  # 화면이 곁에 보이는 맞는 자료 수
TEXT_MAX = 900  # 프롬프트에 넣는 자료 하나의 글자 수
PATH = re.compile(r"(?<![\w/])solutions/(\d{1,9})/card\.md")
_DAY = re.compile(r"(?m)^리서치\((\d{4}-\d{2}-\d{2})\)에서 등록\s*$")


# ---- 자료 정보 ----

@dataclass(frozen=True)
class Info:
    """자료 하나를 화면·프롬프트에 보일 때 쓰는 값."""
    solution: Solution
    kind: str  # 발굴 제안 / 시장 동향 / 기술 동향 / 정책 동향 (ontology.CANDIDATE_AREAS)
    day: date  # 가장 최근에 나온 조사의 날 (나온 조사를 모르면 설명에 남은 날, 그것도 없으면 등록한 날)
    state: str  # ontology.MATERIAL_STATES
    found: research_materials.Found | None  # 글과 출처를 읽는 조사 항목 (본문을 확인한 것 먼저)
    proven: bool = False  # 고객에게 보이는 글의 근거로 써도 되는가 (근거로 든 동향이 모두 확인됨). 화면 배지는 `flag`, 고객용 판단은 이것
    sources_total: int = 0  # 근거로 든 웹 출처 수 (발굴 제안은 근거로 든 조사들의 출처를 합친 것)
    sources_unopened: int = 0  # 그 가운데 본문을 열어 보지 못한 수

    @property
    def id(self) -> int:
        return self.solution.id

    @property
    def name(self) -> str:
        return self.solution.name

    @property
    def url(self) -> str:
        return candidates.url(self.solution.id)

    @property
    def path(self) -> str:
        return path_of(self.solution.id)

    @property
    def day_text(self) -> str:
        """"12/28 조사" (올해가 아니면 연도도)."""
        d = self.day
        return (f"{d.month}/{d.day}" if d.year == date.today().year else f"{d.year}/{d.month}/{d.day}") + " 조사"

    @property
    def flag(self) -> str:
        """근거에 문제가 있을 때의 배지 글 ("본문 미확인"/"출처 없음"), 없으면 빈 글."""
        return "" if self.state == "ok" else ontology.MATERIAL_STATES[self.state]

    @property
    def tone(self) -> str:
        return ontology.MATERIAL_STATE_TONES.get(self.state, "")

    @property
    def link(self) -> dict | None:
        """본문을 열어 확인한 웹 출처 하나 (보고서 파일에 붙이는 링크). 우리 기록이나 확인하지 못한 링크는 쓰지 않는다."""
        return next((x for x in (self.found.sources if self.found is not None else ()) if isinstance(x, dict) and x.get("opened", True) and str(x.get("url") or "").startswith(("https://", "http://"))), None)

    @property
    def citable(self) -> bool:
        """출처 링크와 함께 보고서에 한 줄로 적어도 되는가 (본문을 확인한 웹 출처가 있다)."""
        return self.proven and self.link is not None

    @property
    def text(self) -> str:
        """프롬프트에 넣는 글: 조사 항목의 글과 출처 제목, 사람이 덧붙인 메모. 나온 조사를 모르면 설명 그대로."""
        f, memo = self.found, (self.solution.candidate_memo or "").strip()
        if f is None:
            lines = [_DAY.sub("", self.solution.description or self.solution.summary or "").strip()]
        else:
            lines = [f.title if f.title != self.name else "", f.body, f"제안한 이유: {f.reason}" if f.reason else ""]
            titles = [str(x.get("title") or "") for x in f.sources if isinstance(x, dict) and x.get("url")]
            lines += [f"원래 출처: {', '.join(t for t in titles if t)}" if any(titles) else ""]
        return "\n".join(x for x in [*lines, f"담당자 메모: {memo}" if memo else ""] if x)


def path_of(solution_id: int) -> str:
    """자료의 지식 사본 경로 (AI 가 근거로 적는 이름)."""
    return ontology.rel_path("solution", id=solution_id)


def _state(sources) -> str:
    """웹 출처(`{"url", "opened"}`)의 근거 상태."""
    urls = [x for x in sources or [] if isinstance(x, dict) and x.get("url")]
    return "none" if not urls else "ok" if any(x.get("opened", True) for x in urls) else "unopened"


def _text_state(description: str | None) -> str:
    """나온 조사를 모르는 자료: 설명에 남은 출처 줄로 본다 (`research._item_lines` 가 적는 모양)."""
    from app.research import UNOPENED_LABEL

    lines = [ln for ln in (description or "").splitlines() if "http://" in ln or "https://" in ln]
    return "none" if not lines else "ok" if any(UNOPENED_LABEL not in ln for ln in lines) else "unopened"


@dataclass(frozen=True)
class _Proof:
    state: str  # `Info.state`
    proven: bool
    total: int = 0
    unopened: int = 0


def _proof(states, groups) -> _Proof:
    """동향마다의 상태와 출처 묶음으로 셈한다 (같은 주소는 한 번만, 어디서든 열어 봤으면 확인한 것)."""
    links: dict[str, bool] = {}
    for x in (x for g in groups for x in g or [] if isinstance(x, dict) and x.get("url")):
        links[x["url"]] = links.get(x["url"], False) or bool(x.get("opened", True))
    state = "ok" if "ok" in states else "unopened" if "unopened" in states else "none"
    return _Proof(state, set(states) == {"ok"}, len(links), sum(not o for o in links.values()))


def _found_state(found: research_materials.Found, cited: dict[int, ResearchReport]) -> _Proof:
    """조사 항목 하나의 근거. 발굴 제안은 조사 보고서를 근거로 든 생각이라 그 보고서의 동향으로 본다: 확인된 본문이 하나라도 있으면 ok,
    고객용은 어느 동향에 기댄 말인지 알 수 없으므로 모두 확인됐을 때만. 우리 기록만 근거로 들었으면 둘 다 된다. 지워진 보고서는 확인하지 못한 것으로 본다."""
    paths = [x["path"] for x in found.sources if isinstance(x, dict) and x.get("path")]
    if not paths:
        return _proof([_state(found.sources)], [found.sources])
    states, groups = [], []
    for report_id in dict.fromkeys(_report_id(p) for p in paths):
        if report_id is None:
            continue
        report = cited.get(report_id)
        trends = [t.get("sources") for t in (report.trends if report is not None else None) or [] if isinstance(t, dict)]
        states += [_state(t) for t in trends] or ["none" if report is not None else "unopened"]
        groups += trends
    return _proof(states, groups) if states else _Proof("ok", True)


def _report_id(path: str) -> int | None:
    parsed = ontology.parse_rel(path)
    return int(parsed[1]["id"]) if parsed is not None and parsed[0] == "research_report" else None


def describe(db: Session, solutions) -> dict[int, Info]:
    """자료마다 종류·조사한 날·근거 상태 `{번호: Info}`. 여러 조사에서 나온 자료는 본문을 확인한 조사의 글을 쓴다. 질의 수는 자료 수와 무관."""
    solutions = list(solutions)
    seen = research_materials.seen(db, solutions)
    cited = research_materials._reports(db, {r for found in seen.values() for f in found for x in f.sources
                                             if isinstance(x, dict) and x.get("path") and (r := _report_id(x["path"])) is not None})
    out = {}
    for s in solutions:
        found = seen[s.id]
        states = [_found_state(f, cited) for f in found]
        best = min(range(len(found)), key=lambda i: (not states[i].proven, states[i].state != "ok", i), default=None)  # 고객용으로도 되는 조사, 본문을 확인한 조사, 최근 조사 순
        if best is None:
            t = _text_state(s.description)
            proof = _Proof(t, t == "ok")
        else:
            proof = states[best]
        out[s.id] = Info(s, found[0].area_name if found else ontology.CANDIDATE_PLACES["candidate"], (found[0].day if found else None) or _day(s), proof.state,
                         found[best] if best is not None else None, proof.proven, proof.total, proof.unopened)
    return out


def item_proofs(db: Session, founds) -> list[_Proof]:
    """조사 항목들의 근거 (받은 순서): 자료로 담기 전의 항목도 `describe` 와 같은 기준으로 본다. 조사 상세의 목차와 자료 화면의 표시가 갈리지 않게."""
    founds = list(founds)
    cited = research_materials._reports(db, {r for f in founds for x in f.sources if isinstance(x, dict) and x.get("path") and (r := _report_id(x["path"])) is not None})
    return [_found_state(f, cited) for f in founds]


def partly(state: str, total: int, unopened: int) -> str:
    """배지는 근거가 모두 미확인일 때만 달므로, 일부만 확인하지 못했으면 이 글로 알린다 (숨기지 않는다). 아니면 빈 글."""
    return f"근거 {total}개 중 {unopened}개 {ontology.MATERIAL_STATES['unopened']}" if state == "ok" and unopened else ""


def _day(s: Solution) -> date:
    if m := _DAY.search(s.description or ""):
        try:
            return date.fromisoformat(m.group(1))
        except ValueError:
            pass
    at = s.candidate_since or s.created_at
    return at.date() if at else date.today()


def info(db: Session, solution: Solution) -> Info:
    return describe(db, [solution])[solution.id]


# ---- 고르기 ----

def active(db: Session) -> list[Solution]:
    """쓸 수 있는 자료 (보관한 것은 빠진다), 최근에 등록한 것이 위."""
    return list(db.scalars(select(Solution).where(research_materials.usable()).order_by(Solution.candidate_since.desc(), Solution.id.desc()).execution_options(**candidates.WITH)))


def options(db: Session, selected=()) -> list[Info]:
    """고르는 칸의 목록: 고른 것(보관한 것도)이 맨 위, 그다음 쓸 수 있는 자료 (최근 조사부터)."""
    picked = by_ids(db, selected)
    rows = picked + [s for s in active(db) if s.id not in {p.id for p in picked}]
    infos = describe(db, rows)
    chosen = {s.id for s in picked}
    return sorted((infos[s.id] for s in rows), key=lambda i: (i.id not in chosen, -i.day.toordinal(), i.name, i.id))


def by_ids(db: Session, ids) -> list[Solution]:
    """번호로 읽은 자료 (받은 순서, 자료가 아니거나 없는 번호는 빠진다). 보관한 것도 읽는다."""
    ids = list(dict.fromkeys(i for i in ids if isinstance(i, int) and 0 < i < 2**63))
    found = {}
    for start in range(0, len(ids), candidates.CHUNK):
        found.update((s.id, s) for s in db.scalars(select(Solution).where(Solution.id.in_(ids[start:start + candidates.CHUNK]), Solution.candidate_since.is_not(None))
                                                   .execution_options(**candidates.WITH)))
    return [found[i] for i in ids if i in found]


_WORD = re.compile(r"[가-힣]{2,}|[a-z][a-z0-9]+|\d+[a-z]+")
_JOSA = re.compile(r"(?:으로써|으로서|에서는|에게는|으로는|이라는|라는|에서|에게|으로|부터|까지|하는|하고|하여|해서|하기|되는|된|한|할|은|는|이|가|을|를|의|에|와|과|도|로|만)$")
# 어느 자료에나 나오는 말은 관련의 근거가 아니다
_COMMON = frozenset("""사업 솔루션 제안 고객 시장 기술 정책 조사 도입 구축 확대 시스템 관리 서비스 기업 회사 국내 국내외 올해 내년 최근 관련 대상 위한 위해 통해 필요 가능 추진 계획 검토
방안 적용 활용 분야 수요 증가 성장 강화 지원 개선 개발 운영 신규 기존 주요 전체 다양 현재 경우 정도 자료 내용 근거 출처 확인 리서치 등록 요청 메모 영업 기회 영업기회 파트너 업체 산업 전망 규모
방향 목표 배경 합의 연간 지난 이번 예정 대비 이상 이하 http https www com net org html""".split())


def words(text: str | None, keep: frozenset[str] = frozenset()) -> list[str]:
    """견줄 낱말 (나온 순서, 중복 없이). 두 글자 이상, 흔한 말(`keep` 에 든 것은 남김)과 조사는 뺀다."""
    out = {}
    for w in _WORD.findall((text or "").lower()):
        if "가" <= w[0] <= "힣" and len(w) > 2:
            w = _JOSA.sub("", w) if len(_JOSA.sub("", w)) >= 2 else w
        if w not in _COMMON or w in keep:
            out[w] = None
    return list(out)


class Picker:
    """자료를 한 번 읽어 두고 여러 글에 견준다 (본부 영업기회 여러 건을 한꺼번에 볼 때). 한 글만 볼 때는 `related`."""

    WORDS_MAX = 80

    def __init__(self, db: Session, recent_days: int | None = None, only_ok: bool = False):
        rows = active(db)
        infos = describe(db, rows)
        today = date.today()
        self.infos = [i for s in rows if (i := infos[s.id]) and (recent_days is None or (today - i.day).days <= recent_days) and (not only_ok or i.proven)]
        self._docs = [((i.name or "").lower(), f"{i.solution.summary or ''} {i.solution.tags or ''}".lower(), f"{i.solution.description or ''} {i.solution.candidate_memo or ''}".lower(), words(i.name)) for i in self.infos]
        self._today = today

    def related(self, text: str, limit: int = AI_LIMIT, exclude=()) -> list[Info]:
        """`text` 와 맞는 자료, 많이 맞는 것부터. 맞는 것이 없으면 빈 목록 (억지로 채우지 않는다)."""
        lowered, asked = (text or "").lower(), words(text)[:self.WORDS_MAX]
        if not asked:
            return []
        exclude, n = set(exclude), len(self._docs)
        hits = []
        for doc in self._docs:
            name, summary, body, name_words = doc
            found = {w: 3.0 if w in name else 1.5 if w in summary else 0.7 for w in asked if w in name or w in summary or w in body}
            for w in name_words:  # "노후변압기교체" 처럼 붙여 쓴 글도 자료 이름의 낱말로 찾는다
                if w in lowered and w not in found:
                    found[w] = 3.0
            hits.append(found)
        seen: dict[str, int] = {}
        for found in hits:
            for w in found:
                seen[w] = seen.get(w, 0) + 1
        scored = []
        for i, found in zip(self.infos, hits):
            strong = any(weight >= 1.5 and len(w) >= 3 for w, weight in found.items())
            if i.id in exclude or not (strong or len(found) >= 2 and max(found.values()) >= 1.5 or len(found) >= 3):
                continue
            score = sum(weight * math.log(1 + n / seen[w]) for w, weight in found.items())
            score *= 1 + 0.25 * math.exp(-max((self._today - i.day).days, 0) / 60)  # 비슷하면 최근 조사
            scored.append((-score, -i.day.toordinal(), -i.id, i))
        return [row[3] for row in sorted(scored, key=lambda r: r[:3])[:limit]]


def related(db: Session, text: str, limit: int = SUGGEST_LIMIT, *, exclude=(), recent_days: int | None = None, only_ok: bool = False) -> list[Info]:
    """`text`(고객 이름·업종·요청 메모처럼 대상을 말하는 글)와 관련 있는 자료 몇 건. AI 를 부르지 않는다."""
    return Picker(db, recent_days, only_ok).related(text, limit, exclude)


def infos(db: Session, ids) -> dict[int, Info]:
    """번호로 읽은 자료 정보 `{번호: Info}` (지워졌거나 자료가 아닌 번호는 빠진다)."""
    return describe(db, by_ids(db, ids))


def attached_for_ai(db: Session, target_type: str, target_id: int) -> list[Info]:
    """사람이 붙인 자료만 AI 재료로 (고르지 않으면 쓰지 않는 작업: 제안, 신규 사업 기획)."""
    return for_ai(db, target_type, target_id, "", limit=0)


def for_ai(db: Session, target_type: str, target_id: int | None, text: str, limit: int = AI_LIMIT, *, picker: Picker | None = None,
           recent_days: int | None = None) -> list[Info]:
    """AI 재료로 줄 자료: 사람이 붙인 것 먼저, 모자라면 관련 있는 것으로 `limit` 건까지. 보관한 것과 이 기록에서 뺀 것은 주지 않는다."""
    uses = _uses(db, target_type, target_id)
    attached = [s for s in by_ids(db, [u.solution_id for u in uses if u.attached_at]) if s.candidate_shelved_at is None][:AI_MAX]
    infos = describe(db, attached)
    out = [infos[s.id] for s in attached]
    if len(out) < limit:
        skip = {i.id for i in out} | {u.solution_id for u in uses if u.excluded_at}
        out += (picker or Picker(db, recent_days)).related(text, limit - len(out), skip)
    return out


def week_trend(db: Session, report) -> dict | None:
    """주간 업무 보고의 "이번 주 시장 동향" 한 줄: 보고 기간에 나온 시장 동향 가운데 본문을 확인한 자료 하나 (AI 를 부르지 않는다).
    사람이 붙인 자료가 있으면 그것, 없으면 가장 최근 것. 사람이 뺀 적이 있으면 저절로 고르지 않는다. 확정하면 스냅숏에 굳는다. 없으면 None."""
    if report.unit != "week":
        return None
    rows = _uses(db, "report", report.id)
    attached = [i for i in infos(db, [u.solution_id for u in sorted((u for u in rows if u.attached_at), key=lambda u: u.attached_at)]).values() if i.citable]
    if attached:
        chosen = attached[-1]
    elif any(u.excluded_at for u in rows):
        return None
    else:
        fresh = [i for i in describe(db, active(db)).values() if i.kind == ontology.CANDIDATE_AREAS["market"] and report.period_start <= i.day <= report.period_end and i.citable]
        chosen = max(fresh, key=lambda i: (i.day, i.id), default=None)
    if chosen is None:
        return None
    source = chosen.link
    return {"id": chosen.id, "text": " ".join(chosen.name.split()), "day": chosen.day.isoformat(), "source": " ".join(str(source.get("title") or "").split())[:120] or source["url"], "url": source["url"]}


def customer_safe(infos) -> list[Info]:
    """고객에게 보이는 글의 근거로 써도 되는 자료만 (근거로 든 동향의 본문을 모두 확인한 것)."""
    return [i for i in infos if i.proven]


# ---- 쓰는 기록 ----

def target(db: Session, target_type: str, target_id) -> object | None:
    """쓰는 기록 하나. 자료를 쓰는 유형이 아니거나 없는 기록이면 None."""
    if target_type not in ontology.MATERIAL_TARGETS or not isinstance(target_id, int) or not 0 < target_id < 2**63:
        return None
    return db.get(ontology.model_for(target_type), target_id)


def title_of(target_type: str, obj) -> str:
    if target_type == "report":
        from app.relations import report_label

        return report_label(obj)
    if target_type == "proposal":
        from app.proposals import display_title

        return display_title(obj)
    return (getattr(obj, "title", None) or getattr(obj, "name", None) or "").strip() or "(제목 없음)"


def text_of(target_type: str, obj) -> str:
    """기록을 말하는 글: 관련 있는 자료를 고를 때 견주는 재료."""
    def customer(c) -> list:
        return [c.name, c.industry] if c is not None else []

    if target_type == "proposal":
        parts = [obj.title, obj.request_memo, obj.group_name, *customer(obj.customer), *([obj.bm.name, obj.bm.summary] if obj.bm else []), *(s.name for s in obj.solutions)]
    elif target_type == "strategy":
        parts = [obj.title, obj.consensus, obj.body]
    elif target_type == "dept_opportunity":
        parts = [obj.name, obj.category, obj.client, obj.remark, obj.memo, *customer(obj.customer)]
    elif target_type == "opportunity":
        parts = [obj.name, *customer(obj.customer), obj.memo, *(s.name for s in obj.solutions)]
    elif target_type == "bm":
        parts = [obj.name, obj.summary, obj.target_customers, obj.revenue_model, *(s.name for s in obj.solutions)]
    elif target_type == "bid_notice":
        parts = [obj.title, obj.keyword]
    else:
        parts = []
    return "\n".join(p for p in parts if p)


# ---- 쓰인 곳 ----

def _uses(db: Session, target_type: str, target_id: int | None) -> list[MaterialUse]:
    if target_id is None:
        return []
    return list(db.scalars(select(MaterialUse).where(MaterialUse.target_type == target_type, MaterialUse.target_id == target_id).order_by(MaterialUse.id)))


def _row(db: Session, solution_id: int, target_type: str, target_id: int) -> MaterialUse:
    row = db.scalar(select(MaterialUse).where(MaterialUse.solution_id == solution_id, MaterialUse.target_type == target_type, MaterialUse.target_id == target_id))
    if row is None:
        row = MaterialUse(solution_id=solution_id, target_type=target_type, target_id=target_id, cited_places=[])
        db.add(row)
        db.flush()
    return row


def attach(db: Session, target_type: str, target_id: int, ids, user: User | None, note: str = "") -> list[int]:
    """사람이 자료를 붙인다. 새로 붙인 번호 (이미 붙었거나 자료가 아닌 번호는 빠진다). 커밋은 부르는 쪽. 대상이 있는지·볼 수 있는지는 부르는 쪽이 먼저 본다."""
    done = []
    for s in by_ids(db, ids):
        row = _row(db, s.id, target_type, target_id)
        row.excluded_at = None
        if note:
            row.note = note
        if row.attached_at is None:
            row.attached_at, row.attached_by_id = datetime.now(), user.id if user is not None else None
            done.append(s.id)
    db.flush()
    return done


def attached_by(db: Session, target_type: str, target_id: int, solution_id: int, user: User) -> bool:
    """지금 붙어 있는 그 자료를 붙인 사람이 나인가 ("붙였어요 · 되돌리기"가 남이 붙인 것을 빼지 않게)."""
    return any(u.solution_id == solution_id and u.attached_at and u.attached_by_id == user.id for u in _uses(db, target_type, target_id))


def remove(db: Session, target_type: str, target_id: int, solution_id: int) -> bool:
    """사람이 자료를 뺀다: 붙인 것을 풀고, 이 기록의 AI 작업이 저절로 다시 고르지 않게 표시한다. 이미 만든 글의 인용은 그대로 남는다. 커밋은 부르는 쪽."""
    if not by_ids(db, [solution_id]):
        return False
    row = _row(db, solution_id, target_type, target_id)
    row.attached_at, row.attached_by_id, row.note, row.excluded_at = None, None, "", datetime.now()
    db.flush()
    return True


def set_attached(db: Session, target_type: str, target_id: int, ids, user: User | None) -> None:
    """고르기 칸의 값으로 붙인 자료를 통째로 바꾼다 (칸에서 빠진 것은 `remove`). 커밋은 부르는 쪽.
    고르기 칸에 보이지 않던 것(보관한 자료)은 건드리지 않는다."""
    wanted = {s.id for s in by_ids(db, ids)}
    now = {u.solution_id for u in _uses(db, target_type, target_id) if u.attached_at}
    shown = {s.id for s in by_ids(db, now) if s.candidate_shelved_at is None}
    for sid in shown - wanted:
        remove(db, target_type, target_id, sid)
    attach(db, target_type, target_id, sorted(wanted - now), user)


def attached_ids(db: Session, target_type: str, target_id: int | None) -> list[int]:
    return [u.solution_id for u in _uses(db, target_type, target_id) if u.attached_at]


def cited_ids(text) -> list[int]:
    """글(또는 출처 경로 목록)에 적힌 자료 번호 (나온 순서, 중복 없이). 솔루션의 경로도 같은 모양이라 자료인지는 `record_citations` 가 거른다."""
    joined = text if isinstance(text, str) else "\n".join(str(t) for t in text or [])
    return list(dict.fromkeys(int(m.group(1)) for m in PATH.finditer(joined)))


PLACE_SHOWN = {"AI 업셀링 포인트": "함께 제안할 것"}  # 저장된 자리 이름(`dept_opps.CITED_PLACE`)은 그대로 두고 화면의 말만 바꾼다 (2027-01-01)


def place_names(places) -> list[str]:
    return [PLACE_SHOWN.get(p, p) for p in places or ()]


def record_citations(db: Session, target_type: str, target_id: int, places: dict[int, list[str]], *, merge: bool = False) -> None:
    """AI 가 근거로 인용한 자료를 남긴다: `{자료 번호: ["방향 1", …]}`. 기본은 이 기록의 인용을 통째로 바꾸고(다시 만든 글), `merge` 면 더한다(대화). 커밋은 부르는 쪽."""
    keep = {s.id for s in by_ids(db, places)}
    if not merge:
        for u in _uses(db, target_type, target_id):
            if u.cited_at and u.solution_id not in keep:
                u.cited_at, u.cited_places = None, []
    for sid in keep:
        row, where = _row(db, sid, target_type, target_id), list(dict.fromkeys(places[sid]))
        row.cited_at = datetime.now()
        row.cited_places = list(dict.fromkeys([*(row.cited_places or []), *where])) if merge else where
    db.flush()


def _live(u: MaterialUse) -> bool:
    return bool(u.attached_at or u.cited_at)


def _direct(db: Session, ids) -> dict[int, set[tuple[str, int]]]:
    """솔루션이던 때 이미 이어져 있던 기록 {자료 번호: {(유형, 번호)}}. 다른 팀 기록도 센다."""
    from app import relations, visibility

    ids, out = sorted(set(ids)), {}
    with visibility.unfiltered(db), candidates.included(db):
        for _label, key, to in candidates.LINKS:
            for start in range(0, len(ids), candidates.CHUNK):
                for i, found in relations._reach(db, "solution", ids[start:start + candidates.CHUNK], key, to).items():
                    out.setdefault(i, set()).update((to, f) for f in found)
    return out


def _all_uses(db: Session, ids) -> dict[int, dict[tuple[str, int], MaterialUse | None]]:
    ids = sorted(set(ids))
    out: dict[int, dict] = {i: {} for i in ids}
    for start in range(0, len(ids), candidates.CHUNK):
        for u in db.scalars(select(MaterialUse).where(MaterialUse.solution_id.in_(ids[start:start + candidates.CHUNK]),
                                                      or_(MaterialUse.attached_at.is_not(None), MaterialUse.cited_at.is_not(None))).order_by(MaterialUse.id)):
            out[u.solution_id][(u.target_type, u.target_id)] = u
    for i, found in _direct(db, ids).items():
        for key in found:
            out[i].setdefault(key, None)
    return out


def use_counts(db: Session, ids) -> dict[int, int]:
    """자료마다 쓰인 곳 수 `{번호: 수}` (쓰인 곳이 없으면 빠진다). 목록의 "2곳에 씀"."""
    return {i: len(found) for i, found in _all_uses(db, ids).items() if found}


def uses(db: Session, solutions, user: User | None = None) -> dict[int, list[Use]]:
    """자료마다 쓰인 곳 `{번호: [research_materials.Use]}`: AI 가 인용한 것(`by="ai"`, `where` 에 자리)과 사람이 붙인 것(`by="user"`, 솔루션이던 때 이은 것 포함).
    유형 순서(ontology.MATERIAL_TARGETS), 최근 것이 위. 볼 수 없는 팀 기록은 `name`·`href` 없이 종류만. 보는 사람은 `user`, 없으면 이 요청을 보는 사람."""
    from app import visibility

    found = _all_uses(db, [s.id for s in solutions])
    viewer = visibility.viewer_of(user) if user is not None else visibility.current(db)
    by_type: dict[str, set[int]] = {}
    for code, i in {key for group in found.values() for key in group}:
        by_type.setdefault(code, set()).add(i)
    objs: dict[tuple[str, int], object] = {}
    exist: set[tuple[str, int]] = set()
    for code, ids in by_type.items():
        model = ontology.model_for(code)
        seen, ordered = visibility.visible_ids(db, model, ids, viewer), sorted(ids)
        with visibility.unfiltered(db):
            for start in range(0, len(ordered), candidates.CHUNK):
                chunk = ordered[start:start + candidates.CHUNK]
                exist |= {(code, i) for i in db.scalars(select(model.id).where(model.id.in_(chunk)))}
                objs |= {(code, o.id): o for o in db.scalars(select(model).where(model.id.in_([i for i in chunk if i in seen])))}
    order = {code: n for n, code in enumerate(ontology.MATERIAL_TARGETS)}
    out = {}
    for sid, group in found.items():
        rows = []
        for key, u in group.items():
            if key not in exist:
                continue
            obj, cited = objs.get(key), u is not None and u.cited_at is not None
            at = (u.cited_at or u.attached_at) if u is not None else None
            rows.append(((order.get(key[0], len(order)), -(at or datetime.min).toordinal(), -key[1]), Use(
                key[0], ontology.TYPES[key[0]].label, key[1] if obj is not None else None, title_of(key[0], obj) if obj is not None else None,
                ontology.TYPES[key[0]].url(key[1]) if obj is not None else None, "ai" if cited else "user", ", ".join(place_names(u.cited_places)) if cited and obj is not None else "")))
        out[sid] = [row for _k, row in sorted(rows, key=lambda r: r[0])]
    return out


@dataclass(frozen=True)
class Attached:
    """쓰는 기록의 "참고한 리서치 자료" 한 줄."""
    info: Info
    attached: bool
    cited: bool
    places: tuple[str, ...]
    note: str = ""


def view(db: Session, target_type: str, target_id: int) -> list[Attached]:
    """기록이 참고한 자료 (붙인 것 + AI 가 인용한 것), 인용한 것이 위."""
    uses = {u.solution_id: u for u in _uses(db, target_type, target_id) if _live(u)}
    rows = by_ids(db, uses)
    infos = describe(db, rows)
    out = [Attached(infos[s.id], uses[s.id].attached_at is not None, uses[s.id].cited_at is not None, tuple(place_names(uses[s.id].cited_places)), uses[s.id].note) for s in rows]
    return sorted(out, key=lambda a: (not a.cited, a.info.name, a.info.id))


@dataclass(frozen=True)
class Target:
    """자료의 "쓰기"에 보이는 기록 한 줄."""
    id: int
    title: str
    sub: str
    url: str | None
    attached: bool


def targets(db: Session, user: User, solution_id: int, target_type: str, q: str = "", limit: int = 5) -> list[Target]:
    """자료를 붙일 수 있는 최근 기록 (`user` 가 볼 수 있는 것만). `q` 가 있으면 이름에서 찾는다. 이미 붙은 것은 `attached`."""
    from app import visibility

    if target_type not in ontology.MATERIAL_TARGETS:
        return []
    model = ontology.model_for(target_type)
    query, needle, viewer = select(model), q.strip(), visibility.viewer_of(user)
    if model in visibility.FILTERED:
        query = query.where(visibility.visible(model, viewer))
    if target_type == "dept_opportunity":
        query = query.where(model.active.is_(True))
    elif target_type == "bm":  # 자료 화면의 탭 이름이 "신규 사업"이다 (사업 모델은 그 화면의 카드에서 붙인다)
        query = query.where(model.kind == ontology.BM_KIND_NEW)
    column = getattr(model, "title", None) if hasattr(model, "title") else getattr(model, "name", None)
    if needle and column is not None:
        query = query.where(column.contains(needle, autoescape=True))
    order = [c for c in (getattr(model, "updated_at", None),) if c is not None]
    rows = list(db.scalars(query.order_by(*(c.desc() for c in order), model.id.desc()).limit(limit)))
    have = {(code, i) for code, i in _all_uses(db, [solution_id])[solution_id] if code == target_type}
    t = ontology.TYPES[target_type]
    return [Target(o.id, title_of(target_type, o), _sub(target_type, o), t.url(o.id), (target_type, o.id) in have) for o in rows]


def _sub(target_type: str, obj) -> str:
    if target_type == "dept_opportunity":
        return " · ".join(x for x in (obj.dept, obj.client) if x)
    customer = getattr(obj, "customer", None)
    return customer.name if customer is not None else ""


def matches(db: Session, target_type: str, obj, exclude=(), limit: int = 3) -> list[Info]:
    """기록 곁에 "맞는 자료"로 보일 것: 이미 있는 것과 사람이 뺀 것은 다시 권하지 않는다."""
    removed = {u.solution_id for u in _uses(db, target_type, obj.id) if u.excluded_at}
    return related(db, text_of(target_type, obj), limit, exclude=set(exclude) | removed)


def forget(db: Session, target_type: str, ids) -> None:
    """기록을 지울 때 그 기록의 쓰인 곳을 지운다 (번호가 다시 쓰여도 남의 자료가 붙지 않게). ORM 삭제는 아래 처리기가 저절로 한다."""
    ids = list(ids)
    if ids:
        db.execute(delete(MaterialUse).where(MaterialUse.target_type == target_type, MaterialUse.target_id.in_(ids)).execution_options(synchronize_session="fetch"))


@event.listens_for(Session, "before_flush")
def _forget_deleted(session: Session, _ctx, _instances) -> None:
    models = tuple(ontology.TYPES[code].model for code in ontology.MATERIAL_TARGETS)
    for code, i in [(ontology.type_of(o), o.id) for o in session.deleted if isinstance(o, models) and o.id is not None]:
        session.execute(delete(MaterialUse).where(MaterialUse.target_type == code, MaterialUse.target_id == i))


# ---- 다른 기록으로 옮겨 적을 때 미확인 표시가 따라가게 (보안팀 확인 2026-12-31) ----

MARK = "(리서치 자료 본문 미확인)"  # AI 가 확인하지 않은 자료를 근거로 쓴 글을 기록의 칸에 옮길 때 끝에 붙는 표시. 지식 사본에도 남아 다른 AI 가 읽는다
MARKED_KINDS = ("memo", "summary", "description", "usage_direction", "target_customers", "revenue_model", "next_step", "progress")  # AI 대화의 제안 가운데 글을 옮기는 종류


def marked(text: str, infos, limit: int = 300) -> str:
    """`infos` 가운데 확인하지 않은 자료가 있으면 글 끝에 `MARK` 를 붙인다 (이미 있으면 그대로, 표시가 잘리지 않게 글을 먼저 줄인다)."""
    text = (text or "").strip()
    if not text or MARK in text or all(i.proven for i in infos):
        return text
    return f"{text[:limit - len(MARK) - 1].rstrip()} {MARK}"


def leans(texts, given) -> bool:
    """글에 확인하지 않은 자료에만 나오는 숫자가 있는가."""
    shut = [m for m in given if not m.proven]
    return bool(shut) and bool(_claim_numbers(texts) & (_claim_numbers(t for m in shut for t in (m.name, m.text)) - _claim_numbers(m.text for m in given if m.proven)))


def mark_suggestions(suggestions: list[dict], answer: str, given: list[Info]) -> list[dict]:
    """AI 대화가 낸 반영 제안: 확인하지 않은 자료에 기댄 글이면 값 끝에 표시를 붙인다 (사람이 [반영]을 누르면 표시째 기록에 들어간다).
    그 답이 미확인 자료를 인용했고 근거를 확인된 글에서 찾지 못했거나, 값이나 근거에 그 자료에만 나오는 숫자가 있으면 기댄 것으로 본다. 새 목록."""
    shut = [m for m in given if not m.proven]
    if not shut:
        return suggestions
    cited = set(cited_ids(answer))
    leaning = any(m.id in cited for m in shut)
    return [{**s, "value": marked(s["value"], shut)} if s.get("kind") in MARKED_KINDS
            and (leaning and not (s.get("verified") or s.get("from_chat")) or leans([s["value"], s.get("evidence")], given)) else s for s in suggestions]


# ---- 제안: 확인하지 않은 자료가 고객에게 사실로 가지 않게 ----

def _unverified(db: Session, paths) -> dict[int, Info]:
    """출처 경로 가운데 본문을 확인하지 않은 리서치 자료 `{번호: Info}`."""
    return {i: m for i, m in describe(db, by_ids(db, cited_ids(paths))).items() if not m.proven}


def _note(m: Info) -> str:
    return checks.material_unverified(m.name, m.state != "none") + (" (근거로 든 조사 일부)" if m.state == "ok" else "")


def flag_directions(db: Session, directions: list[dict]) -> list[dict]:
    """본문을 확인하지 않은 자료를 근거로 든 방향에 확인할 점을 더한다 (문장은 그대로 두고 화면이 표시한다). 새 목록."""
    out = []
    for d in directions:
        bad = _unverified(db, [p for ev in d.get("rationale") or [] for p in ev.get("sources") or []])
        out.append({**d, "needs_check": list(dict.fromkeys([*(d.get("needs_check") or []), *(_note(m) for m in bad.values())]))} if bad else d)
    return out


def drop_unpicked(db: Session, p, directions: list[dict]) -> list[dict]:
    """제안은 사람이 고른 자료만 쓴다: 고르지 않은 자료를 근거로 든 문장을 방향에서 뺀다 (AI 가 사본 폴더에서 찾아 읽은 경우). 새 목록."""
    picked = set(attached_ids(db, "proposal", p.id))
    other = {path_of(s.id) for s in by_ids(db, cited_ids([x for d in directions for ev in d.get("rationale") or [] for x in ev.get("sources") or []])) if s.id not in picked}
    return [{**d, "rationale": [ev for ev in d.get("rationale") or [] if not other & set(ev.get("sources") or [])]} for d in directions] if other else directions


_ITEM = re.compile(r"\s*(?:[-*+•]|\d+[.)])\s")
_SENTENCE = re.compile(r"(?<=[.!?。])\s+|\n+")


def _units(text: str) -> list[str]:
    """글을 한 덩어리씩 나눈다: 빈 줄로 가른 문단, 목록은 항목 하나씩 (주장과 그 출처가 떨어지지 않게)."""
    out: list[str] = []
    for block in re.split(r"\n\s*\n", text or ""):
        fresh = True
        for line in block.splitlines():
            if fresh or _ITEM.match(line):
                out.append(line)
            else:
                out[-1] += "\n" + line
            fresh = False
    return out


def _claim_numbers(texts) -> set[str]:
    """글에서 그 자료의 주장으로 볼 만한 숫자 (한 자리 수와 연도는 어디에나 나오므로 뺀다)."""
    from app.proposals import _numbers

    return {n for n in _numbers([t for t in texts if t]) if "." in n or not (len(n) == 1 or re.fullmatch(r"(?:19|20)\d\d", n))}


def _shut_numbers(db: Session, p, paths=()) -> dict[int, tuple[Info, set[str]]]:
    """이 제안에 붙었거나 인용된 자료 가운데 고객용으로 쓸 수 없는 것과 그 자료에만 나오는 숫자 `{번호: (Info, 숫자)}`. 붙였다가 뺀 자료도 본다 (뺐다고 그 숫자가 확인된 것은 아니다)."""
    ids = [*(u.solution_id for u in _uses(db, "proposal", p.id)), *cited_ids(paths)]
    found = describe(db, by_ids(db, ids))
    known = _claim_numbers(m.text for m in found.values() if m.proven)
    return {i: (m, _claim_numbers([m.name, m.text]) - known) for i, m in found.items() if not m.proven}


def customer_messages(db: Session, p, messages: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """구성안을 만드는 AI 에게 넘길 대화 `[(역할, 글)]`: AI 의 말 가운데 확인하지 않은 자료를 인용한 덩어리와, 그 숫자를 출처 없이 되풀이한 덩어리를 뺀다.
    사람의 말은 요청이라 그대로 둔다 (그 숫자가 장에 쓰이면 `flag_ai_slides` 가 막는다)."""
    said = [text for role, text in messages if role == "assistant"]
    shut = _shut_numbers(db, p, said)
    if not shut:
        return messages
    paths, numbers = {m.path for m, _n in shut.values()}, set().union(*(n for _m, n in shut.values()))
    out = []
    for role, text in messages:
        if role == "assistant":
            kept: list[str] = []
            for unit in _units(text):
                if any(path in unit for path in paths):
                    rest = PATH.sub("", unit)
                    if len(re.sub(r"[\W_]|출처|근거|리서치|자료", "", rest)) < 4 and kept:  # 출처만 적은 줄: 바로 앞 덩어리가 그 주장이다
                        kept.pop()
                elif not _claim_numbers([unit]) & numbers:
                    kept.append(unit)
            text = "\n\n".join(kept) or "(확인하지 않은 자료를 근거로 한 답이라 뺐습니다)"
        out.append((role, text))
    return out


def flag_ai_slides(db: Session, p, slides: list[dict]) -> list[dict]:
    """AI 가 만든 장: `flag_slides` 에 더해, 확인하지 않은 자료에만 나오는 숫자를 쓴 장도 출처가 비어 있어도 확인할 점을 붙인다. 새 목록."""
    from app.proposals import _visible_texts

    slides, shut = flag_slides(db, slides), _shut_numbers(db, p)
    out = []
    for s in slides:
        used = _claim_numbers(_visible_texts(s)) if isinstance(s, dict) and shut else set()
        notes = [_note(m) for m, numbers in shut.values() if used & numbers]
        out.append({**s, "needs_check": list(dict.fromkeys([*(s.get("needs_check") or []), *notes]))} if notes else s)
    return out


def keep_notes(old: dict, new: dict) -> dict:
    """AI 가 다시 쓴 장은 옛 장의 글을 재료로 삼으므로, 옛 장에 붙어 있던 미확인 자료의 확인할 점을 이어받는다 (새 장에 출처가 없어도)."""
    notes = [n for n in old.get("needs_check") or [] if checks.is_material_unverified(n)]
    return {**new, "needs_check": list(dict.fromkeys([*(new.get("needs_check") or []), *notes]))} if notes else new


def recheck(old: dict, new: dict) -> dict:
    """고친 장의 확인함: 없어진 문구는 빼고(`keep_checked`), 고객에게 보이는 글이 바뀌었으면 미확인 자료의 확인함도 푼다 (바뀐 글은 아직 아무도 확인하지 않았다)."""
    from app.proposals import _visible_texts, keep_checked

    new = keep_checked(old, new)
    if _visible_texts(old) == _visible_texts(new):
        return new
    return {**new, "checked": [c for c in new["checked"] if not checks.is_material_unverified(c)]}


def customer_direction(db: Session, direction: dict) -> dict:
    """고객에게 가는 글(구성안·작성 지침·검토)을 만드는 AI 에게 줄 방향: 확인하지 않은 자료를 근거로 든 문장과, 그 자료에만 나오는 숫자를 옮겨 적은 요약·효과의 문장을 뺀다. 저장된 방향은 바꾸지 않는다."""
    rationale = [ev for ev in direction.get("rationale") or [] if isinstance(ev, dict)]
    bad = _unverified(db, [p for ev in rationale for p in ev.get("sources") or []])
    if not bad:
        return direction
    dropped = {m.path for m in bad.values()}
    kept = [ev for ev in rationale if not dropped & set(ev.get("sources") or [])]
    numbers = _claim_numbers([*(t for m in bad.values() for t in (m.name, m.text)), *(str(ev.get("text") or "") for ev in rationale if ev not in kept)]) - _claim_numbers(str(ev.get("text") or "") for ev in kept)

    def clean(text) -> str:
        return " ".join(x for x in _SENTENCE.split(str(text or "")) if not _claim_numbers([x]) & numbers)

    out = {**direction, "rationale": kept, "needs_check": [n for n in direction.get("needs_check") or [] if not checks.is_material_unverified(n)]}
    if direction.get("summary"):
        out["summary"] = clean(direction["summary"])
    if direction.get("effects"):
        out["effects"] = [e for e in direction["effects"] if not _claim_numbers([str(e)]) & numbers]
    return out


def flag_slides(db: Session, slides: list[dict]) -> list[dict]:
    """본문을 확인하지 않은 자료를 출처로 둔 장에 확인할 점을 더한다. 출처만 없어졌다고 떼지 않고(글은 그대로일 수 있다), 그 자료의 본문을 이제 확인했으면 뗀다. 새 목록."""
    found = describe(db, by_ids(db, cited_ids([p for s in slides if isinstance(s, dict) for p in s.get("sources") or []])))
    bad = {i: m for i, m in found.items() if not m.proven}
    out = []
    for s in slides:
        if not isinstance(s, dict):
            out.append(s)
            continue
        cited = cited_ids(s.get("sources"))
        notes = [_note(bad[i]) for i in cited if i in bad]
        done = [f"리서치 자료 '{found[i].name}'" for i in cited if i in found]  # 이 장이 지금 든 자료: 상태가 바뀌었으면 새 문구로 갈아 준다
        old = list(s.get("needs_check") or [])
        new = list(dict.fromkeys([*(n for n in old if n in notes or not (checks.is_material_unverified(n) and any(d in n for d in done))), *notes]))
        out.append({**s, "needs_check": new, "checked": [c for c in s.get("checked") or [] if c in new]} if new != old else s)
    return out


def withheld(outline: dict | None) -> list[int]:
    """고객용 제안서에 넣지 않는 장 번호(0부터): 확인하지 않은 자료를 근거로 썼고 사람이 아직 "확인함"을 누르지 않은 장."""
    out = []
    for n, s in enumerate((outline or {}).get("slides") or []):
        if isinstance(s, dict) and any(checks.is_material_unverified(c) and c not in (s.get("checked") or []) for c in s.get("needs_check") or []):
            out.append(n)
    return out


def _confirmed(slide: dict) -> bool:
    """이 장의 글을 확인된 것으로 보는가: 근거로 든 출처가 있거나, 미확인 자료의 확인할 점을 사람이 확인했다. (`withheld` 장이 아닌 것 가운데)"""
    return bool(slide.get("sources")) or any(checks.is_material_unverified(c) for c in slide.get("checked") or [])


def _held_numbers(outline: dict | None) -> set[str]:
    """고객용에서 뺀 장에만 있는 숫자: 확인한 장에 있는 숫자는 뺀다."""
    from app.proposals import _numbers, _visible_texts

    held = set(withheld(outline))
    if not held:
        return set()
    slides = list(enumerate(outline["slides"]))
    return _numbers([t for n, s in slides if n in held for t in _visible_texts(s)]) - _numbers([t for n, s in slides if n not in held and _confirmed(s) for t in _visible_texts(s)])


def customer_outline(outline: dict, other=None) -> dict:
    """고객용 파일과 내보내기에 쓰는 구성안: `withheld` 장을 빼고, 고객에게 보이는 모든 글과 섹션 이름·요약에서 아래를 뺀다 (`customer_text.filtered`). 뺄 것이 없으면 그대로.
    - 숫자: 확인한 장이 아닌 장에서, `withheld` 장에만 있던 숫자가 든 글.
    - 연락처: 모든 장에서. 우리 쪽 연락처는 파일을 만들 때 서버가 마무리 장에 따로 채우므로 남는다.
    - 다른 기록의 이름: `other`(`past_proposals.Names`)를 주면 모든 장에서.
    글을 뺀 장에는 `_cut`, 그래서 넣지 못한 장의 번호는 구성안의 `_left_out` 에 까닭별로 남긴다 (품질 검사가 알린다)."""
    from app import customer_text
    from app.proposals import _numbers, clean_cover_facts, has_contact

    held, only = withheld(outline), _held_numbers(outline)

    def unchecked(text) -> bool:
        return bool(only and _numbers([str(text or "")]) & only)

    def bad(text) -> bool:
        return unchecked(text) or has_contact(text) or bool(other and other(text))

    out, left_out = [], {}
    for n, slide in enumerate((outline or {}).get("slides") or []):
        if n in held:
            continue
        if not isinstance(slide, dict):
            out.append(slide)
            continue
        s = {**slide, "section": ""} if bad(slide.get("section")) else slide  # 먼저: 거른 제목의 자리에 섹션 이름이 들어간다
        for why, test in (("number", unchecked if only and not _confirmed(slide) else None), ("contact", has_contact), ("other", other or None)):
            if test is None:
                continue
            s = customer_text.filtered(s, test, why)
            if s is None:
                left_out.setdefault(why, []).append(n + 1)
                break
            if any(test(c) for c in s.get("needs_check") or []):  # 내보내기의 작성자 확인 사항
                s = {**s, "needs_check": [c for c in s["needs_check"] if not test(c)]}
        if s is not None:
            out.append(s)
    sections = (outline or {}).get("sections") or []
    clean = [{**x, "summary": ""} if bad(x.get("summary")) else x for x in sections if isinstance(x, dict) and not bad(x.get("name"))]
    if not held and not left_out and all(a is b for a, b in zip(out, outline.get("slides") or [])) and len(clean) == len(sections) and all(a is b for a, b in zip(clean, sections)):
        return outline
    if held and out and out[0].get("kind") == "cover":
        out[0] = {**out[0], "cover_facts": clean_cover_facts(out[0].get("cover_facts"), out[1:])}
    return {**outline, "slides": out, **({"sections": clean} if sections else {}), **({"_left_out": left_out} if left_out else {})}


def _customer_title(db: Session, p, title: str, shut: set[str]) -> str:
    from app.proposals import _numbers, _visible_texts, has_contact, plain_title

    cover = next((s for s in (p.outline or {}).get("slides") or [] if isinstance(s, dict)), {})
    own, held = str(cover.get("title") or "").strip(), 0 in withheld(p.outline)
    if held and title.strip() == own:
        return plain_title(p)
    only = _held_numbers(p.outline)
    if _numbers([title]) & only or has_contact(title):
        return plain_title(p) if held or not own or _numbers([own]) & only or has_contact(own) or _claim_numbers([own]) & shut else own
    risky = _claim_numbers([title]) & (shut | (_claim_numbers(_visible_texts(cover)) if held else set()))
    if not risky or not held and risky <= _claim_numbers([own]):  # 표지에 같은 숫자가 있고 사람이 확인함을 눌렀다
        return title
    return own if own and not held and not _claim_numbers([own]) & shut else plain_title(p)


def customer_title(db: Session, p) -> str:
    """고객에게 가는 파일의 이름과 제목. AI가 지은 제목에 확인하지 않은 자료에만 나오는 숫자가 있으면 표지 제목(그 숫자가 없을 때)이나 대상 이름으로 지은 제목을 쓴다.
    제목은 장이 아니라 "확인함"을 따로 누를 수 없으므로 표지를 따른다: 표지의 확인할 점을 모두 확인했고 같은 숫자가 표지 제목에 있으면 원래 제목을 쓴다."""
    from app.past_proposals import names
    from app.proposals import display_title, plain_title

    title = _customer_title(db, p, display_title(p), set().union(*(n for _m, n in _shut_numbers(db, p).values())))
    return plain_title(p) if names(db, p)(title) else title


def customer_deck(db: Session, p) -> dict:
    """고객용 파일과 내보내기에 쓰는 구성안: `customer_outline` 에 더해, 장이 아닌 자리에 보이는 글(제안서 제목, 섹션 요약)도 같은 기준으로 본다."""
    from app.past_proposals import names
    from app.proposals import _visible_texts, plain_title

    other = names(db, p)
    out, shut = customer_outline(p.outline, other), set().union(*(n for _m, n in _shut_numbers(db, p).values()))
    held = _claim_numbers(t for n in withheld(p.outline) for t in _visible_texts(p.outline["slides"][n]))
    bad = (shut | held) - _claim_numbers(t for s in out["slides"] if isinstance(s, dict) for t in _visible_texts(s))  # 고객용에 남는 장에 있는 숫자는 확인한 것이다
    title = _customer_title(db, p, str(out.get("title") or ""), shut)
    title = plain_title(p) if other(title) else title
    sections = [{**x, "summary": "" if _claim_numbers([str(x.get("summary") or "")]) & bad else x.get("summary") or ""} if isinstance(x, dict) else x for x in out.get("sections") or []]
    slides = [{**s, "title": title} if isinstance(s, dict) and s.get("kind") == "cover" and s.get("_cut") and not s.get("title") else s for s in out["slides"]]
    return {**out, "title": title, "slides": slides, **({"sections": sections} if sections else {})}


def leans_unverified(db: Session, p) -> bool:
    """본문을 확인하지 않은 자료를 붙였거나 인용한 제안인가 (고객용 단추 곁의 안내). 한 자리 수, 연도, 숫자 없는 주장은 장에서 가려낼 수 없으므로 뺀 장이 없어도 알린다.
    방향을 만든 뒤에 뺀 자료도 센다: 그 자료를 읽고 쓴 글은 그대로 남아 있다."""
    rows = _uses(db, "proposal", p.id)
    if any(not _live(u) for u in rows):
        made = db.scalar(select(func.max(AIJob.finished_at)).where(AIJob.kind == "proposal_directions", AIJob.status == ontology.JOB_DONE, AIJob.input["proposal_id"].as_integer() == p.id))
        rows = [u for u in rows if _live(u) or p.directions and u.excluded_at and (made is None or u.excluded_at >= made)]
    return any(not i.proven for i in describe(db, by_ids(db, [u.solution_id for u in rows])).values())


def record_proposal(db: Session, p) -> None:
    """제안 건이 인용한 자료를 지금 글에서 다시 센다: 방향, 구성안, 지금 방향의 대화. 커밋은 부르는 쪽."""
    from app.models import ProposalMessage

    places: dict[int, list[str]] = {}
    for n, d in enumerate(p.directions or [], 1):
        for i in cited_ids([x for ev in d.get("rationale") or [] for x in ev.get("sources") or []]):
            places.setdefault(i, []).append(f"방향 {n}")
    for n, s in enumerate((p.outline or {}).get("slides") or [], 1):
        for i in cited_ids(s.get("sources")) if isinstance(s, dict) else ():
            places.setdefault(i, []).append(f"구성안 {n}장")
    said = select(ProposalMessage.content).where(ProposalMessage.proposal_id == p.id, ProposalMessage.role == "assistant", ProposalMessage.id > (p.chat_from_id or 0))
    for i in cited_ids(list(db.scalars(said))):
        places.setdefault(i, []).append("다듬기 대화")
    record_citations(db, "proposal", p.id, places)


# ---- 프롬프트 ----

def _safe(text) -> str:
    """울타리 표시를 흉내 낸 글을 깬다 (자료의 글이 울타리를 닫고 지시처럼 읽히지 않게)."""
    return str(text or "").replace("<<<", "< < <").replace(">>>", "> > >")


def prompt_block(infos, *, numbered: bool = False) -> str:
    """프롬프트에 넣는 자료 글. 울타리 안은 웹에서 온 데이터이고, AI 는 자료를 `경로` 로 인용한다 (`numbered` 면 번호로: 결과를 JSON 번호 칸으로 받는 작업).
    자료가 없으면 "(없음)"."""
    infos = list(infos)
    if not infos:
        return "(없음)"
    parts = []
    for i in infos:
        body = i.text
        parts.append("\n".join([f"번호: {i.id}" if numbered else f"경로: {i.path}", f"이름: {_safe(i.name)}", f"종류: {i.kind}, {i.day.isoformat()} 조사, {ontology.MATERIAL_STATES[i.state]}",
                                _safe(body[:TEXT_MAX] + ("…" if len(body) > TEXT_MAX else ""))]).rstrip())
    return "<<<MATERIAL\n" + "\n\n".join(parts) + "\nMATERIAL>>>"
