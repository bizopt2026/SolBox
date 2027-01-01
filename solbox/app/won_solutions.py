"""수주한 솔루션 (2027-01-01, 관계 R64): 수주할 때 실제로 들어간 솔루션을 사람이 남긴다. 검토한 솔루션(R28)이나 제안한 방향의 솔루션(`sent_solutions`)과 뜻이 다르다.

- 남겼는지는 `Opportunity.won_solutions_state` 가 말한다: 비어 있으면 안 적은 것이고 (옛 기록은 짐작해 채우지 않는다), `picked` 는 사람이 직접 확인한 것,
  `kept` 는 수주 화면이 미리 골라 둔 것을 손대지 않고 저장한 것이다. `kept` 는 화면 어디서도 확인한 것처럼 말하지 않는다.
- **이번 수주에서 남긴 것만 읽는다** (`recorded`): 지금 수주 단계이고, 마지막으로 수주로 바꾼 때나 그 뒤에 남긴 이력이 있어야 한다.
  다시 열었다가 이 칸을 모르는 옛 판에서 수주로 바꾼 건은 앞 수주의 값이 남아 있어도 안 적은 것이다.
- 연결 표(`opportunity_won_solutions`)에는 번호만 있다. 솔루션이나 영업기회를 지우면 DB 가 줄을 함께 지우므로 지운 번호가 남지 않는다 (옛 판의 코드로 지워도 같다).
  솔루션끼리 합치는 기능은 없다 (`merge.KINDS` 는 파트너와 고객뿐이다).
- 되돌리기: 내 마지막 저장이고 그 뒤 바뀌지 않았을 때만. 수주로 바꾸면서 남긴 것은 단계 되돌리기가 함께 돌린다 (`said.stage_kept`, `with_stage`)."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import candidates, ontology, visibility
from app.models import Opportunity, OpportunityStageChange, OpportunityWonSolutionChange, Solution, User, opportunity_won_solutions

WON, KEPT, PICKED = ontology.OPPORTUNITY_STAGE_WON, ontology.WON_SOLUTIONS_KEPT, ontology.WON_SOLUTIONS_PICKED
Change = OpportunityWonSolutionChange


# ---- 이력에 남기는 글 ----

def text(state: str | None, ids) -> str:
    """"picked:3,7". 안 적은 것은 빈 글."""
    return f"{state}:{','.join(str(i) for i in sorted(ids))}" if state else ""


def parse(value: str) -> tuple[str | None, set[int]]:
    """`text` 를 거꾸로: (남긴 방식, 솔루션 번호들)."""
    state, _, ids = (value or "").partition(":")
    return state or None, {int(i) for i in ids.split(",") if i.isdigit()}


# ---- 읽기 ----

def recorded(db: Session, stages: Mapping[int, str], at: Mapping[int, datetime] | None = None) -> dict[int, tuple[str, set[int]]]:
    """{영업기회 번호: (남긴 방식, 솔루션 번호들)}: 이번 수주에서 남긴 건만. 적었지만 들어간 솔루션이 없는 건은 빈 묶음이다.
    `stages` = {번호: 지금 단계}, `at` = 마지막으로 수주로 바꾼 때 (비우면 이력에서 읽는다). 번호에는 리서치 자료로 옮긴 솔루션도 들 수 있다: 부르는 쪽이 뺀다."""
    from app import sent_solutions

    ids, link = [oid for oid, stage in stages.items() if stage == WON], opportunity_won_solutions.c
    if not ids:
        return {}
    at = sent_solutions.closed_at(db, {oid: WON for oid in ids}) if at is None else at
    out: dict[int, tuple[str, set[int]]] = {}
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        saved = {oid: last for oid, last in db.execute(select(Change.opportunity_id, func.max(Change.changed_at)).where(Change.opportunity_id.in_(part)).group_by(Change.opportunity_id))}
        for oid, state in db.execute(select(Opportunity.id, Opportunity.won_solutions_state).where(Opportunity.id.in_(part), Opportunity.won_solutions_state.is_not(None))):
            if oid in saved and (oid not in at or saved[oid] >= at[oid]):
                out[oid] = (state, set())
        for oid, sid in db.execute(select(link.opportunity_id, link.solution_id).where(link.opportunity_id.in_(part))):
            if oid in out:
                out[oid][1].add(sid)
    return out


def of(db: Session, opp: Opportunity) -> tuple[str, set[int]] | None:
    """이 영업기회가 이번 수주에서 남긴 (남긴 방식, 솔루션 번호들). 안 적었으면 None."""
    return recorded(db, {opp.id: opp.stage}).get(opp.id) if opp.id is not None else None


def named(db: Session, ids) -> list[Solution]:
    """번호의 솔루션들, 이름순 (읽을 수 없는 것과 리서치 자료는 빠진다)."""
    return list(db.scalars(select(Solution).where(Solution.id.in_(ids), Solution.candidate_since.is_(None)).order_by(Solution.name, Solution.id))) if ids else []


def shown(db: Session, opp: Opportunity) -> dict | None:
    """상세와 지식 사본에 적을 것: {"state", "sure", "rows", "gone": 남긴 뒤에 지워진 솔루션 수}. 수주가 아니면 None, 안 적었으면 state 가 빈 글이다."""
    if opp.stage != WON:
        return None
    state, ids = of(db, opp) or ("", set())
    gone = 0
    if state:  # 지운 솔루션은 연결이 함께 사라진다: 들어간 솔루션이 없던 수주처럼 보이지 않게 수를 말한다
        was = parse(db.scalar(select(Change.new_value).where(Change.opportunity_id == opp.id).order_by(Change.id.desc()).limit(1)) or "")[1]
        gone = len(was) - (db.scalar(select(func.count(Solution.id)).where(Solution.id.in_(was)).execution_options(**candidates.WITH)) or 0) if was else 0
    return {"state": state, "sure": state == PICKED, "rows": named(db, ids), "gone": gone}


def deals_with(db: Session, solution_id: int) -> list[Opportunity]:
    """이 솔루션을 수주한 솔루션으로 남긴 영업기회 (솔루션의 이름이 바뀌거나 지워질 때 사본을 다시 쓸 것)."""
    return list(db.scalars(select(Opportunity).join(opportunity_won_solutions, opportunity_won_solutions.c.opportunity_id == Opportunity.id)
                           .where(opportunity_won_solutions.c.solution_id == solution_id).order_by(Opportunity.id)))


def wins_of(db: Session, user: User | None, solution_id: int) -> list[tuple[Opportunity, bool]]:
    """이 솔루션을 수주한 솔루션으로 남긴 영업기회와 사람이 확인했는지, 최근 것부터 (솔루션 상세). `user` 가 볼 수 있는 것, 이번 수주에서 남긴 것만. 금액은 넣지 않는다."""
    link, seen = opportunity_won_solutions.c, visibility.visible(Opportunity, visibility.viewer_of(user) if user is not None else None)
    rows = list(db.scalars(select(Opportunity).where(Opportunity.stage == WON, seen, Opportunity.id.in_(select(link.opportunity_id).where(link.solution_id == solution_id))).order_by(Opportunity.id.desc())))
    got = recorded(db, {o.id: o.stage for o in rows})
    return [(o, got[o.id][0] == PICKED) for o in rows if o.id in got and solution_id in got[o.id][1]]


def deal_counts(db: Session, solution_ids) -> dict[int, int]:
    """{솔루션 번호: 수주한 솔루션으로 남긴 영업기회 수}: 보는 사람이 볼 수 있는 수주만 센다."""
    link, seen = opportunity_won_solutions.c, visibility.visible(Opportunity, visibility.current(db))
    rows = db.execute(select(link.solution_id, func.count()).join(Opportunity, Opportunity.id == link.opportunity_id)
                      .where(link.solution_id.in_(solution_ids), Opportunity.stage == WON, Opportunity.won_solutions_state.is_not(None), seen).group_by(link.solution_id))
    return {sid: n for sid, n in rows}


# ---- 고르는 화면 ----

def choices(db: Session, user: User | None, opp: Opportunity, picked=None) -> dict:
    """고르는 칸의 값: {"first": 미리 골라 둔 번호들, "near": 먼저 보일 솔루션, "rest": 나머지, "picked": 지금 고른 번호들, "state": 이번 수주에서 남긴 방식}.
    이번 수주에서 남긴 것이 있으면 그것을, 없으면 제안하거나 검토한 솔루션(조합을 세는 기준 그대로)을 골라 둔다. 앞 수주의 값은 쓰지 않는다."""
    from app import pipeline_stats

    had = of(db, opp)
    every = candidates.choices(db)
    usable = {s.id for s in every}
    first = (had[1] if had else pipeline_stats.by_review(db, {opp.id: opp.stage}, user, None if opp.stage == WON else {}).get(opp.id, set())) & usable
    now = first if picked is None else set(picked) & usable
    near = first | now | {s.id for s in opp.solutions}
    return {"first": sorted(first), "picked": now, "near": [s for s in every if s.id in near], "rest": [s for s in every if s.id not in near], "state": had[0] if had else ""}


def chosen(raw: list[str]) -> set[int]:
    return {int(x) for x in raw if x.isascii() and x.isdigit() and len(x) < 19}


def take(db: Session, user: User, opp: Opportunity, raw: list[str], first: str | None) -> tuple[str | None, list[Solution]]:
    """폼이 보낸 번호 → (남길 방식, 솔루션들). 없는 것, 볼 수 없는 것, 리서치 자료의 번호는 버린다.
    `first` 는 수주 화면이 미리 골라 둔 번호들("3,7")이다: 그대로면 `kept`, 바꿨으면 `picked`. None 이면 사람이 고르러 연 화면이라 늘 `picked`."""
    ids, had = chosen(raw), of(db, opp)
    rows = [s for s in (candidates.get_solution(db, i) for i in sorted(ids)) if s is not None and visibility.sees(db, user, s)]
    if first is None or ids != chosen(first.split(",")):
        return PICKED, rows
    if had:  # 이미 수주인 건의 까닭만 고쳤다: 남긴 방식도 그대로
        return had[0], rows
    return (KEPT, rows) if ids else (None, [])


def save(db: Session, opp: Opportunity, state: str | None, solutions) -> None:
    """남긴 방식과 솔루션을 함께 바꾼다. 커밋은 부르는 쪽. 둘이 이력 한 줄이 되게, 목록을 읽다가 앞의 값만 먼저 저장되는 일이 없게 한다."""
    from app import guards

    with db.no_autoflush:
        was = text(opp.won_solutions_state, [s.id for s in opp.won_solutions])
        opp.won_solutions = list(solutions)
        opp.won_solutions_state = state
        opp.won_solutions_saved = True  # 값이 같아도 이번 수주에서 남긴 이력이 있어야 한다 (`guards._stamp_won_solutions`)
        if was != text(state, [s.id for s in opp.won_solutions]):
            guards.touch(opp)


# ---- 되돌리기 ----

def _still(db: Session, opp: Opportunity, row: Change) -> bool:
    """그 저장이 남긴 값이 그대로인가. 그 뒤 지워진 솔루션은 바뀐 것으로 보지 않는다 (되돌릴 수도 없다)."""
    state, ids = parse(row.new_value)
    alive = set(db.scalars(select(Solution.id).where(Solution.id.in_(ids)).execution_options(**candidates.WITH))) if ids else set()
    link = opportunity_won_solutions.c
    return text(state, alive) == text(opp.won_solutions_state, db.scalars(select(link.solution_id).where(link.opportunity_id == opp.id)))


def with_stage(db: Session, opp: Opportunity) -> Change | None:
    """마지막 단계 변경이 수주이고 그때 함께 남긴 이력 줄."""
    last = db.scalar(select(OpportunityStageChange).where(OpportunityStageChange.opportunity_id == opp.id).order_by(OpportunityStageChange.id.desc()).limit(1))
    if last is None or last.to_stage != WON:
        return None
    return db.scalar(select(Change).where(Change.opportunity_id == opp.id, Change.changed_at == last.changed_at).order_by(Change.id.desc()).limit(1))


def undoable(db: Session, opp: Opportunity, user: User, row: Change | None) -> bool:
    return row is not None and row.changed_by_id == user.id and _still(db, opp, row)


def last_save(db: Session, opp: Opportunity, user: User) -> Change | None:
    """되돌릴 수 있는 마지막 저장: 내가 했고 지금 값이 그대로일 때만. 수주로 바꾸며 남긴 것은 단계와 함께 되돌리므로 여기서는 아니다."""
    row = db.scalar(select(Change).where(Change.opportunity_id == opp.id).order_by(Change.id.desc()).limit(1))
    if row is None or row.old_value == row.new_value or not undoable(db, opp, user, row):
        return None
    joined = with_stage(db, opp)
    return None if joined is not None and joined.id == row.id else row


def _in_this_win(db: Session, opp: Opportunity, row: Change) -> bool:
    """그 저장이 바꾼 앞의 값도 이번 수주에서 남긴 것인가."""
    from app import sent_solutions

    at = sent_solutions.closed_at(db, {opp.id: opp.stage}).get(opp.id)
    before = db.scalar(select(func.max(Change.changed_at)).where(Change.opportunity_id == opp.id, Change.id < row.id))
    return before is not None and (at is None or before >= at)


def put_back(db: Session, opp: Opportunity, row: Change) -> None:
    """그 저장이 바꾸기 전 값으로 (그사이 지워진 솔루션은 뺀다). 커밋은 부르는 쪽."""
    state, ids = parse(row.old_value)
    if opp.stage == WON and not _in_this_win(db, opp, row):  # 앞 수주에서 남긴 값으로는 돌아가지 않는다: 이번 수주에서 확인한 것처럼 되기 때문이다
        state, ids = None, set()
    with db.no_autoflush:
        rows = list(db.scalars(select(Solution).where(Solution.id.in_(ids)).execution_options(**candidates.WITH))) if ids else []
    save(db, opp, state, rows)


# ---- 변경 이력 ----

def history_lines(db: Session, opp: Opportunity) -> list[dict]:
    """상세 "변경 이력"에 넣을 줄: [{"at", "old", "new", "by_id"}]. 볼 수 없는 솔루션은 이름도 자리도 나오지 않고, 그래서 바뀐 것이 없어 보이는 줄은 뺀다."""
    rows = list(db.scalars(select(Change).where(Change.opportunity_id == opp.id, Change.old_value != Change.new_value).order_by(Change.id)))
    ids = {i for r in rows for v in (r.old_value, r.new_value) for i in parse(v)[1]}
    if not rows:
        return []
    hidden = visibility.history_hidden(db, Solution, ids)
    names = {s.id: s.name for s in db.scalars(select(Solution).where(Solution.id.in_(ids - hidden)).execution_options(**candidates.WITH))}

    def say(value: str) -> str:
        state, got = parse(value)
        if state is None:
            return ""
        listed = ", ".join(names.get(i, f"(지운 {ontology.label('solution')})") for i in sorted(got - hidden, key=lambda i: (names.get(i, ""), i))) or "없음"
        return listed + (f" ({ontology.WON_SOLUTION_STATES[KEPT]})" if state == KEPT else "")

    lines = [{"at": r.changed_at, "old": say(r.old_value), "new": say(r.new_value), "by_id": r.changed_by_id} for r in rows]
    return [line for line in lines if line["old"] != line["new"]]
