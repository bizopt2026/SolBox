"""리서치 화면에 보일 모양 (디자인팀 시안 2026-12-31): 조사 목록의 한 줄, 조사 상세의 목차와 읽기 칸, 리서치 자료 한눈판의 묶음. DB 를 바꾸지 않는다.

- 조사의 제목은 날짜가 아니라 핵심 한 줄이다 (`headline`): 정기 조사는 첫 시사점, 질문 조사는 주제. 없으면 "12월 28일 정기 조사".
- 조사 상세의 항목은 한 줄로 이은 목록(`Entry`)이고 순서는 발굴 제안 → 시장 → 기술 → 정책, 질문 조사는 질문과 답 → 이어서 물은 것. 주소의 `?item=` 값은 `Entry.param`."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import Session

from app import ontology, research_materials as materials, ui
from app.models import ResearchReport, ResearchRun, Solution
from app.research import QUESTION_KIND, humanize_ids
from app.research_materials import RUN_KINDS, run_kind
from app.solution_board import order_key

QUESTION_GROUPS = {"question": "질문과 답", "follow": "이어서 물은 것"}
CARD_BASE, ROW = 62, 32  # 자료 카드 높이 어림: 머리·여백 + 한 줄 (app.css `.r-cd`)
MATERIAL_GROUPS = {"kind": "종류별", "run": "조사별"}
MATERIAL_SHOW = {"used": "쓰임", "unused": "아직 안 씀", "shelf": ontology.CANDIDATE_SHELF}


def run_name(run: ResearchRun) -> str:
    return RUN_KINDS[run_kind(run)]


def short_day(d) -> str:
    """"12/28" """
    return f"{d.month}/{d.day}"


def weekday(d) -> str:
    return "월화수목금토일"[d.weekday()]


def _reports(run: ResearchRun, kind: str, done: bool = True) -> list[ResearchReport]:
    order = list(ontology.RESEARCH_AREAS)
    found = [r for r in run.reports if r.kind == kind and (r.status == "done" or not done)]
    return sorted(found, key=lambda r: (order.index(r.area) if r.area in order else len(order), r.id))


def insights(db: Session, run: ResearchRun) -> list[tuple[str, str]]:
    """시사점 [(분야 짧은 이름, 문장)]. 질문 조사는 분야 이름이 비어 있다."""
    if run_kind(run) == "question":
        return [("", humanize_ids(db, i)) for r in _reports(run, QUESTION_KIND) for i in r.insights or [] if i]
    return [(ontology.CANDIDATE_AREAS_SHORT.get(materials.area_of(r), r.area), humanize_ids(db, i))
            for r in (*_reports(run, "suggest"), *_reports(run, "area")) for i in r.insights or [] if i]


def headline(db: Session, run: ResearchRun) -> str:
    """조사를 알아볼 핵심 한 줄. 분야 보고서의 첫 시사점 → 발굴 제안의 첫 시사점 → "12월 28일 정기 조사"."""
    if run_kind(run) == "question":
        q = next((r for r in run.reports if r.kind == QUESTION_KIND), None)
        topic = ((q.request or {}).get("topic") or q.title) if q is not None else ""
        if topic:
            return topic
    else:
        for r in (*_reports(run, "area"), *_reports(run, "suggest")):
            first = next((i for i in r.insights or [] if i), None)
            if first:
                return humanize_ids(db, first).strip().removesuffix(".")  # 제목이라 마침표를 뗀다
    return f"{ui.short_date(run.started_at, date.today())} {run_name(run)}"


def counts_text(run: ResearchRun) -> str:
    """"발굴 제안 2 · 시장 3 · 기술 3 · 정책 2" 또는 "질문 4개"."""
    if run_kind(run) == "question":
        q = next((r for r in run.reports if r.kind == QUESTION_KIND), None)
        n = len((q.request or {}).get("questions") or q.answers or []) if q is not None else 0
        return f"질문 {n}개"
    parts = [("suggest", sum(len(r.suggestions or []) for r in _reports(run, "suggest"))), *((r.area, len(r.trends or [])) for r in _reports(run, "area"))]
    return " · ".join(f"{ontology.CANDIDATE_AREAS_SHORT.get(k, k)} {n}" for k, n in parts if n)


def failed_names(run: ResearchRun) -> list[str]:
    return [("발굴 제안" if r.kind == "suggest" else ontology.CANDIDATE_AREAS_SHORT.get(r.area, r.area)) for r in run.reports if r.status == "failed" and r.kind != QUESTION_KIND]


def item_titles(run: ResearchRun) -> list[tuple[str, str]]:
    """찾기가 보는 항목 [(제목, 제목+내용)]."""
    out = []
    for r in run.reports:
        out += [(t.get("headline", ""), f"{t.get('headline', '')}\n{t.get('summary', '')}") for t in r.trends or [] if isinstance(t, dict)]
        out += [(s.get("title", ""), f"{s.get('title', '')}\n{s.get('detail', '')}\n{s.get('reason', '')}") for s in r.suggestions or [] if isinstance(s, dict)]
        out += [(a.get("question", ""), f"{a.get('question', '')}\n{a.get('answer', '')}") for a in r.answers or [] if isinstance(a, dict)]
        if r.status != "done":
            out += [(str(q), str(q)) for q in (r.request or {}).get("questions") or []]
    return out


def run_row(db: Session, run: ResearchRun, picked: int, q: str = "") -> dict:
    """조사 목록의 한 줄. `hit` 은 제목이 아니라 안의 항목이 찾기에 걸렸을 때 그 항목의 제목."""
    title, hit, needle = headline(db, run), "", q.casefold()
    if needle and needle not in title.casefold():
        hit = next((name for name, text in item_titles(run) if needle in text.casefold()), "")
    fails = failed_names(run)
    status = None
    if run.status == "running":
        status = ("warn", "조사 중")
    elif run.status == "failed":
        status = ("bad", "조사 실패")
    elif fails:
        status = ("warn", f"{fails[0]} 조사 실패" if len(fails) == 1 else f"{len(fails)}개 분야 실패")
    return {"run": run, "title": title, "hit": hit, "status": status, "picked": picked, "kind": run_name(run),
            "counts": counts_text(run) or ("조사하고 있어요" if run.status == "running" else "찾은 동향이 없어요")}


FRESH_DAYS = 14  # 이보다 오래된 결과는 "이번에 볼 조사"로 올리지 않는다


def done_at(run: ResearchRun):
    """결과가 나온 때. 도는 중이거나 읽을 것이 없으면 None."""
    if run.status == "running" or not any(r.status == "done" for r in run.reports):
        return None
    return run.finished_at or run.started_at


def to_read(db: Session, runs: list[ResearchRun], read_until, now) -> dict | None:
    """목록 맨 위의 "이번에 볼 조사" 하나: 가장 최근에 결과가 나왔고 아직 열지 않은 조사. 이미 열었거나 오래됐으면 None (그 앞의 것을 대신 올리지 않는다)."""
    run = max((r for r in runs if done_at(r) is not None), key=lambda r: (done_at(r), r.id), default=None)
    if run is None or (read_until is not None and done_at(run) <= read_until) or (now.date() - done_at(run).date()).days > FRESH_DAYS:
        return None
    days = ui.days_ago(done_at(run).date(), now.date())
    return {"run": run, "when": f"{days}{'에' if days.endswith('전') else ''} 나왔어요", "title": headline(db, run), "note": " · ".join(x for x in (run_name(run), counts_text(run)) if x)}


# ---- 조사 상세 ----

@dataclass
class Entry:
    """목차의 한 줄이자 읽기 칸의 내용."""
    group: str  # suggest / market / tech / policy / question / follow
    title: str
    body: str = ""
    reason: str = ""
    sources: list = field(default_factory=list)
    flag: str = ""
    partly: str = ""  # "근거 3개 중 1개 본문 미확인" (배지는 근거가 모두 미확인일 때만)
    report_id: int = 0
    key: str = ""  # "trend:3" / "suggestion:0" / "answer:1"
    notes: list = field(default_factory=list)  # 본문 미확인·출처 없음 말고 다른 확인 항목
    unverified: list = field(default_factory=list)  # 질문 조사: 확인하지 못한 점
    push: bool = False  # 기존 솔루션을 밀자는 제안: 자료로 담지 않는다
    solutions: list = field(default_factory=list)
    material: Solution | None = None  # 이 항목이 담긴 자료
    chats: int = 0
    who: str = ""  # 이어서 물은 것: 물은 사람과 때

    @property
    def param(self) -> str:
        return materials.item_param(self.report_id, self.key)

    @property
    def group_name(self) -> str:
        return QUESTION_GROUPS.get(self.group) or ontology.CANDIDATE_AREAS.get(self.group, self.group)

    @property
    def pickable(self) -> bool:
        return self.group not in QUESTION_GROUPS and not self.push

    @property
    def source_kind(self) -> tuple[str, int]:
        """담기 폼에 싣는 (종류, 순서)."""
        kind, _, n = self.key.partition(":")
        return kind, int(n)


def _answers(report: ResearchReport, group: str, who: str = "") -> list[Entry]:
    out = []
    for i, a in enumerate(report.answers or []):
        if not isinstance(a, dict):
            continue
        sources = [{"title": s.get("title") or s.get("url") or "", "url": s.get("url") or "", "opened": bool(s.get("opened", True)), "date": s.get("date") or ""}
                   for s in a.get("sources") or [] if isinstance(s, dict)]
        notes = [n for n in a.get("needs_check") or [] if n]
        flag = materials.flag_of(notes, sources)
        out.append(Entry(group, a.get("question") or "", a.get("answer") or "", sources=sources, flag=flag, report_id=report.id, key=f"answer:{i}",
                         notes=_other_notes(notes, flag), unverified=[u for u in a.get("unverified") or [] if u], who=who))
    return out


def _other_notes(notes: list, flag: str) -> list:
    """배지로 이미 보이는 것(본문 미확인·출처 없음)을 뺀 확인 항목."""
    from app import checks

    return [n for n in notes if not (checks.is_unopened(n) or (flag == "nolink" and str(n).startswith((checks.NO_LINK, checks.NO_EVIDENCE))))]


def entries(db: Session, run: ResearchRun, follow_ups: list[dict] = (), picked: dict | None = None, chats: dict | None = None) -> list[Entry]:
    """이 조사의 항목 전부, 화면 순서로. `follow_ups` 는 이어서 물은 보고서들 `[{"report", "who"}]`."""
    picked, chats, out = picked or {}, chats or {}, []
    if run_kind(run) == "question":
        for r in _reports(run, QUESTION_KIND):
            out += _answers(r, "question")
        for f in follow_ups:
            if f["report"].status == "done":
                out += _answers(f["report"], "follow", f["who"])
        return out
    for r in (*_reports(run, "suggest"), *_reports(run, "area")):
        source, rows = ("suggestion", r.suggestions) if r.kind == "suggest" else ("trend", r.trends)
        for i, item in enumerate(rows or []):
            if not isinstance(item, dict):
                continue
            key = f"{source}:{i}"
            data = materials.item_data(db, r, key)
            push = item.get("kind") == "push"
            sols = [s for s in (db.get(Solution, n) for n in item.get("solution_ids") or [] if isinstance(n, int)) if s is not None] if push else []
            out.append(Entry(materials.area_of(r), **data, report_id=r.id, key=key, notes=_other_notes(item.get("needs_check") or [], data["flag"]), push=push, solutions=sols,
                             material=picked.get(f"{r.id}:{key}"), chats=chats.get(f"{r.id}:{key}", 0)))
    from app.materials import item_proofs, partly

    for e, ev in zip(out, item_proofs(db, out)):  # 자료 화면과 같은 기준 하나로 표시한다 (app/materials.py)
        e.flag, e.partly = {"unopened": "unopened", "none": "nolink"}.get(ev.state, ""), partly(ev.state, ev.total, ev.unopened)
    return out


def find_entry(rows: list[Entry], param: str) -> Entry | None:
    return next((e for e in rows if e.param == param), None)


def grouped(rows: list[Entry]) -> list[tuple[str, str, list[Entry]]]:
    """목차의 묶음 [(코드, 이름, 항목들)]. 항목이 있는 묶음만."""
    names = {**ontology.CANDIDATE_AREAS, **QUESTION_GROUPS}
    return [(code, name, found) for code, name in names.items() if (found := [e for e in rows if e.group == code])]


# ---- 리서치 자료 한눈판 ----

@dataclass
class Card:
    key: str
    label: str
    items: list


def material_groups(kind: str, rows: list[Solution], seen: dict[int, list]) -> list[Card]:
    """자료를 종류(기본)나 조사로 묶는다. 카드 안은 최근에 나온 조사부터, 같으면 가나다순."""
    def lead(s):
        return seen[s.id][0] if seen.get(s.id) else None

    def newest(s):
        f = lead(s)
        return (-(f.day.toordinal()) if f and f.day else 0, order_key(s.name), s.id)

    cards: dict[str, Card] = {}
    for s in sorted(rows, key=newest):
        f = lead(s)
        if kind == "run":
            key, label = (f"r{f.run_id}", "") if f and f.run_id else ("gone", "삭제된 조사") if f or s.origin_type == ontology.ORIGIN_RESEARCH else ("old", "조사 기록이 없는 자료")
        else:
            key, label = (f.area, f.area_name) if f and f.area in ontology.CANDIDATE_AREAS else ("none", "종류 모름")
        cards.setdefault(key, Card(key, label, [])).items.append(s)
    if kind == "run":  # 최근 조사부터(카드의 첫 줄이 이미 그 순서), 조사가 없는 것은 맨 뒤
        return sorted(cards.values(), key=lambda c: (c.key in ("gone", "old"), c.key == "old"))
    order = [*ontology.CANDIDATE_AREAS, "none"]
    return sorted(cards.values(), key=lambda c: order.index(c.key))


def spread(cards: list[Card], columns: int = 2) -> list[list[tuple[int, Card]]]:
    """카드를 차례대로 가장 짧은 세로줄에 놓는다 (`solution_board.spread` 와 같은 셈)."""
    out, heights = [[] for _ in range(columns)], [0] * columns
    for n, c in enumerate(cards):
        at = heights.index(min(heights))
        out[at].append((n, c))
        heights[at] += CARD_BASE + ROW * len(c.items)
    return out


def by_month(rows: list[dict]) -> list[tuple[str, list[dict]]]:
    """조사 목록을 달마다 묶는다 (올해가 아니면 연도도)."""
    out: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for r in rows:
        out[r["run"].started_at.year, r["run"].started_at.month].append(r)
    this = date.today().year
    return [(f"{m}월" if y == this else f"{y}년 {m}월", found) for (y, m), found in out.items()]
