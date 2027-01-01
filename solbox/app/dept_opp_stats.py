"""본부 영업기회 대시보드: 한 번 읽어 파이썬에서 묶는다 (질의 수는 건수와 무관).

영업중(`status_bucket == "open"`)이고 최근 엑셀에 있는(`active`) 건만 센다. 모든 숫자는 그 조건의 목록 주소(`list_url`)를 달고 있고,
그 목록의 건수가 이 숫자와 같아야 한다 (`ListParams`·`list_query` 와 같은 조건: tests/test_dept_opps_dashboard.py)."""
from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import candidates, dept_opps, ontology
from .models import DeptOppSolution, DeptOpportunity, DeptOpportunityImport, Solution, User

LIST_URL = "/dept-opportunities/list"
BIG = 10 * 100_000_000  # 대형건 (ListParams amt=big 과 같은 기준)
SHOWN = 3  # "먼저 볼 건" 한 묶음의 줄 수
FIRST_SHOWN = 5  # 첫 화면의 "먼저 볼 건" 줄 수
SOLUTION_BARS = 8
MONTHS = 6


def list_url(**filters) -> str:
    """목록 주소. 빈 값·False·None 은 걸지 않고, True 는 1 로 쓴다 (`ListParams.from_query` 가 읽는 이름 그대로)."""
    pairs = [(k, "1" if v is True else str(v)) for k, v in filters.items() if v not in (None, "", False)]
    return LIST_URL + (f"?{urlencode(pairs)}" if pairs else "")


@dataclass
class Count:
    """건수·금액 한 칸과 그 목록 주소 (url 이 None 이면 목록으로 거를 수 없는 칸)."""

    count: int = 0
    amount: int = 0
    url: str | None = None


@dataclass
class Tiles:
    open: Count
    new: Count
    unreviewed: Count
    ai_waiting: Count  # 미검토 중 AI 초안이 있는 건
    candidate: Count
    candidate_solutions: int
    with_activity: Count


@dataclass
class Pick:
    id: int
    name: str
    client: str
    amount: int
    expected_date: date | None
    url: str


@dataclass
class Group:
    """"먼저 볼 건" 한 묶음: 앞 3줄 + 모두 보는 주소."""

    picks: list[Pick]
    total: Count


@dataclass
class First:
    """첫 화면의 "먼저 볼 건" 한 줄: 아직 검토하지 않은 건과 먼저 볼 까닭들."""

    pick: Pick
    why: list[str]


@dataclass
class SolutionBar:
    solution_id: int
    name: str
    count: int
    amount: int
    pct: int  # 막대 길이 (가장 긴 막대 = 100)
    url: str


@dataclass
class Cell:
    count: int = 0
    amount: int = 0
    candidates: int = 0
    url: str | None = None


@dataclass
class Matrix:
    categories: list[str]
    depts: list[str]
    cells: dict[tuple[str, str], Cell]
    row_totals: dict[str, Cell]
    col_totals: dict[str, Cell]
    total: Cell


@dataclass
class Month:
    key: str  # YYYY-MM
    label: str
    count: int
    amount: int
    pct: int
    url: str


@dataclass
class Dashboard:
    empty: bool
    latest: DeptOpportunityImport | None
    tiles: Tiles
    closing_big: Group
    new_big: Group
    ai_waiting: Group
    first: list[First]
    by_solution: list[SolutionBar]
    unattached_solutions: int
    matrix: Matrix
    months: list[Month]
    no_date: Count
    late: Count


def _sum(rows) -> int:
    return sum(d.amount or 0 for d in rows)


def _count(rows, url: str | None = None) -> Count:
    rows = list(rows)
    return Count(len(rows), _sum(rows), url)


def _pick(d: DeptOpportunity) -> Pick:
    return Pick(d.id, d.name or d.code, d.client, d.amount or 0, d.expected_date, f"/dept-opportunities/{d.id}")


def _group(rows: list[DeptOpportunity], url: str) -> Group:
    top = sorted(rows, key=lambda d: (-(d.amount or 0), d.id))[:SHOWN]
    return Group([_pick(d) for d in top], _count(rows, url))


def _first(unreviewed: list[DeptOpportunity], closing: list[DeptOpportunity], new: list[DeptOpportunity], ai: list[DeptOpportunity], today: date) -> list[First]:
    """먼저 볼 건을 한 줄로: 3개월 안에 마감하는 큰 건(마감이 가까운 순, 한 달 안이면 "곧 마감") → 이번에 새로 온 건 → AI 추천이 있는 건(금액 순). 한 건은 한 번만, 까닭은 모두 적는다. 검토한 건은 뺀다."""
    todo = {d.id for d in unreviewed}
    by_amount = lambda d: (-(d.amount or 0), d.id)  # noqa: E731
    why: dict[int, list[str]] = {}
    rows: dict[int, DeptOpportunity] = {}
    soon = dept_opps.add_months(today, dept_opps.SOON_MONTHS)
    for label, group in (("", sorted(closing, key=lambda d: (d.expected_date, *by_amount(d)))), ("새로 온 건", sorted(new, key=by_amount)), ("AI 추천 있음", sorted(ai, key=by_amount))):
        for d in group:
            if d.id in todo:
                rows.setdefault(d.id, d)
                why.setdefault(d.id, []).append(label or ("곧 마감" if d.expected_date <= soon else f"{dept_opps.CLOSING_MONTHS}개월 안 마감"))
    return [First(_pick(d), why[i]) for i, d in list(rows.items())[:FIRST_SHOWN]]


def _pct(v: int, top: int) -> int:
    return round(v * 100 / top) if top > 0 else 0


def dashboard(db: Session, today: date, joined: Collection[int] = (), user: User | None = None) -> Dashboard:
    """`joined`: 보는 사람의 영업기회로 이어진 건. 그 사람의 "미검토"와 "먼저 볼 건"에서만 뺀다 (`list_query` 와 같은 조건). `user`: 활동 기록이 있는 건은 그 사람이 볼 수 있는 기록으로 센다."""
    D = DeptOpportunity
    active = list(db.scalars(select(D).where(D.active.is_(True))))
    rows = [d for d in active if d.status_bucket == "open"]
    pairs = list(db.execute(select(DeptOppSolution.dept_opportunity_id, DeptOppSolution.solution_id)))
    with_act = dept_opps.with_activity(db, user)
    everything = list(db.scalars(select(Solution).order_by(Solution.name, Solution.id).execution_options(**candidates.WITH)))
    solutions = [s for s in everything if not candidates.is_candidate(s)]
    latest = dept_opps.latest_import(db)

    cands: dict[int, set[int]] = {}
    for oid, sid in pairs:
        cands.setdefault(oid, set()).add(sid)
    sol_name = {s.id: candidates.name_with_place(s) for s in everything}

    new = [d for d in rows if latest is not None and d.first_seen_at == latest.created_at]
    unreviewed = [d for d in rows if d.review_status == "unreviewed" and d.id not in joined]
    usable = dept_opps.usable_solution_ids(db)
    ai_waiting = [d for d in unreviewed if dept_opps.live_draft_count(d, usable)]
    with_cand = [d for d in rows if d.id in cands]
    tiles = Tiles(
        open=_count(rows, list_url()), new=_count(new, list_url(new=True)), unreviewed=_count(unreviewed, list_url(review="unreviewed")),
        ai_waiting=_count(ai_waiting, list_url(review="unreviewed", ai=True)), candidate=_count(with_cand, list_url(cand=True)),
        candidate_solutions=len({s for d in with_cand for s in cands[d.id]}),
        with_activity=_count((d for d in rows if d.id in with_act), list_url(act=True)),
    )

    end = dept_opps.add_months(today, dept_opps.CLOSING_MONTHS)
    closing = [d for d in unreviewed if d.expected_date and today <= d.expected_date <= end and (d.amount or 0) >= BIG]
    new_open = sorted(new, key=lambda d: (-(d.amount or 0), d.id))
    groups = (
        _group(closing, list_url(review="unreviewed", amt="big", closing=True)),
        _group(new_open, list_url(new=True)),
        _group(ai_waiting, list_url(review="unreviewed", ai=True)),
    )

    per: dict[int, list[DeptOpportunity]] = {}
    for d in with_cand:
        for sid in cands[d.id]:
            per.setdefault(sid, []).append(d)
    ranked = sorted(per.items(), key=lambda kv: (-_sum(kv[1]), -len(kv[1]), sol_name.get(kv[0], ""), kv[0]))[:SOLUTION_BARS]
    top = _sum(ranked[0][1]) if ranked else 0
    bars = [SolutionBar(sid, sol_name.get(sid, "(없는 솔루션)"), len(ds), _sum(ds), _pct(_sum(ds), top), list_url(solution_id=sid)) for sid, ds in ranked]
    attached = {sid for _, sid in pairs}
    unattached = sum(1 for s in solutions if s.stage != ontology.STAGE_HOLD and s.id not in attached)

    return Dashboard(
        empty=not active and latest is None, latest=latest, tiles=tiles, closing_big=groups[0], new_big=groups[1], ai_waiting=groups[2],
        first=_first(unreviewed, closing, new, ai_waiting, today),
        by_solution=bars, unattached_solutions=unattached, matrix=_matrix(rows, cands), months=_months(rows, today),
        no_date=_count((d for d in rows if d.expected_date is None), list_url(month="none")),
        late=_count((d for d in rows if d.expected_date and d.expected_date < today), list_url(month="late")),
    )


def _cell(rows: list[DeptOpportunity], cands: dict[int, set[int]], url: str | None) -> Cell:
    return Cell(len(rows), _sum(rows), sum(1 for d in rows if d.id in cands), url)


def _matrix(rows: list[DeptOpportunity], cands: dict[int, set[int]]) -> Matrix:
    """사업분류(행) × 소관본부(열). 데이터에 있는 값만, 비어 있는 값은 맨 뒤 ("" 키: 목록으로 거를 수 없어 주소가 없다)."""
    def ordered(kind: str, values: set[str]) -> list[str]:
        return sorted(values, key=lambda v: (v == "", ontology.dept_opp_order_key(kind, v)))

    cats = ordered("category", {d.category or "" for d in rows})
    depts = ordered("dept", {d.dept or "" for d in rows})
    by: dict[tuple[str, str], list[DeptOpportunity]] = {}
    for d in rows:
        by.setdefault((d.category or "", d.dept or ""), []).append(d)
    cells = {}
    for (c, k), ds in by.items():
        cells[(c, k)] = _cell(ds, cands, list_url(category=c, dept=k) if c and k else None)
    row_totals = {c: _cell([d for d in rows if (d.category or "") == c], cands, list_url(category=c) if c else None) for c in cats}
    col_totals = {k: _cell([d for d in rows if (d.dept or "") == k], cands, list_url(dept=k) if k else None) for k in depts}
    return Matrix(cats, depts, cells, row_totals, col_totals, _cell(rows, cands, list_url()))


def _months(rows: list[DeptOpportunity], today: date) -> list[Month]:
    keys = [dept_opps.add_months(today.replace(day=1), i).strftime("%Y-%m") for i in range(MONTHS)]
    by: dict[str, list[DeptOpportunity]] = {k: [] for k in keys}
    for d in rows:
        if d.expected_date and (k := d.expected_date.strftime("%Y-%m")) in by:
            by[k].append(d)
    top = max((_sum(v) for v in by.values()), default=0)
    return [Month(k, f"{int(k[5:])}월", len(by[k]), _sum(by[k]), _pct(_sum(by[k]), top), list_url(month=k)) for k in keys]
