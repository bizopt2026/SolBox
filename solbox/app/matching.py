"""니즈와 솔루션 맞춰 보기 (2027-01-01): 이미 있는 기록만으로 "이 니즈에 권할 솔루션"과 "이 솔루션을 제안해 볼 고객"을 찾는다. 규칙은 이 파일 한 곳이다.

- **기준은 분야다**: 니즈와 솔루션이 같은 분야(R54·R36)면 맞는 것으로 본다. 내용을 읽고 고른 것이 아니라서 화면이 늘 "분야로 맞췄다"고 밝히고,
  분야가 비어 견주지 못한 기록 수도 알린다. AI 를 부르지 않고 아무것도 저장하지 않는다.
- **솔루션** = 보류가 아닌 솔루션. 리서치 자료는 세지 않는다 (`candidates` 가 모든 `select(Solution)` 에서 뺀다).
- **열린 니즈** = 보류·해결됨이 아닌 니즈 (`OPEN`).
- **제안했나·이야기했나·영업기회가 있나**는 보는 사람이 볼 수 있는 제안 건·활동 기록·영업기회로만 판단한다.
  질의마다 보기 조건을 건다 (`_seen`). 어느 화면에서 불러도 답이 같다.
- **실패한 영업기회**는 실패한 건임을 사유와 함께 밝히고 버튼도 "다시 제안하기"라고 적는다. 실패하지 않은 것이 있으면 그것을 먼저 쓴다.
- **함께 수주된 조합** (`won_combos`): 이 분야의 솔루션이 든 조합을 수주 건수와 함께 니즈 카드 맨 위에 권한다.
- **질의 수는 기록 수와 상관없이 같다**: 줄마다 질의하지 않고, 번호 목록 대신 안쪽 질의로 잇는다 (`tests/test_matching.py`)."""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import Row, case, func, or_, select
from sqlalchemy.orm import Session

from app import needs as needs_lib, ontology, pipeline_stats, solution_fields as sfields, visibility
from app.models import (Activity, Customer, CustomerNeed, Opportunity, Proposal, Solution, SolutionField, User, activity_customers, activity_solutions,
                        opportunity_solutions, opportunity_won_solutions, proposal_customers, proposal_solutions)

SHOWN = 6  # 카드 하나에 먼저 보이는 줄 수 (나머지는 수로 알리고 목록으로 잇는다)
COMBOS = 2  # 니즈 카드에 보이는 조합 수
LOST = ontology.OPPORTUNITY_STAGE_LOST
CLOSED = ("hold", "resolved")
OPEN = or_(CustomerNeed.opportunity_id.is_not(None), CustomerNeed.status.is_(None), CustomerNeed.status.not_in(CLOSED))  # `needs.effective_status` 와 같은 뜻
USABLE = Solution.stage != ontology.STAGE_HOLD
_STAGE_ORDER = case({code: -n for n, code in enumerate(ontology.STAGE_FLOW)}, value=Solution.stage, else_=1)  # 많이 진행된 단계가 먼저


@dataclass
class Match:
    """맞은 것 한 줄: 솔루션 또는 고객. `action` 은 바로 할 일 하나 (글, 주소)."""
    obj: object
    action: tuple[str, str] | None = None
    marks: list[str] = field(default_factory=list)  # "이미 제안했어요" 같은 짧은 사실
    needs: list = field(default_factory=list)  # 고객 줄: 같은 분야의 열린 니즈 (최근 것부터)


@dataclass
class Matches:
    field: SolutionField | None  # 견준 분야. 없으면 맞춰 보지 못한다
    items: list[Match] = field(default_factory=list)
    total: int = 0
    blank: int = 0  # 분야가 비어 견주지 못한 상대편 기록 수
    skipped: int = 0  # 솔루션 쪽: 이미 제안해서 뺀 고객 수 (볼 수 있는 제안 기준)
    unlinked: int = 0  # 솔루션 쪽: 등록된 고객과 이어지지 않은 니즈 수
    others: list = field(default_factory=list)  # 니즈 쪽: 같은 분야의 니즈가 있는 다른 고객 (번호, 이름, 니즈 수)
    others_total: int = 0
    combos: list = field(default_factory=list)  # 니즈 쪽: 이 분야의 솔루션이 든, 함께 수주된 조합 (`pipeline_stats.Combo`, 할 일)
    combos_total: int = 0

    @property
    def hidden(self) -> int:
        return max(0, self.total - len(self.items))


@dataclass
class Gap:
    """열린 니즈는 있는데 솔루션이 없는 분야."""
    field: SolutionField
    needs: int


def _seen(model, user: User | None):
    return visibility.visible(model, visibility.viewer_of(user) if user is not None else None)


def blank_solutions(db: Session) -> int:
    return db.scalar(select(func.count(Solution.id)).where(Solution.field_id.is_(None), USABLE)) or 0


def blank_needs(db: Session) -> int:
    return db.scalar(select(func.count(CustomerNeed.id)).where(CustomerNeed.field_id.is_(None), OPEN)) or 0


def solution_counts(db: Session) -> dict[int, int]:
    """분야 번호 -> 권할 수 있는 솔루션 수 (보류·리서치 자료 빼고)."""
    return {fid: n for fid, n in db.execute(select(Solution.field_id, func.count(Solution.id)).where(Solution.field_id.is_not(None), USABLE).group_by(Solution.field_id))}


def gaps(db: Session, counts: dict[int, int] | None = None) -> list[Gap]:
    """열린 니즈가 있는데 권할 솔루션이 없는 분야, 니즈가 많은 순."""
    have = solution_counts(db) if counts is None else counts
    waiting = dict(db.execute(select(CustomerNeed.field_id, func.count(CustomerNeed.id)).where(CustomerNeed.field_id.is_not(None), OPEN).group_by(CustomerNeed.field_id)).all())
    out = [Gap(f, waiting[f.id]) for f in sfields.all_fields(db) if waiting.get(f.id) and not have.get(f.id)]
    return sorted(out, key=lambda g: -g.needs)


# ---- 볼 수 있는 기록으로만 보는 사실 ----

def _proposed_solutions(db: Session, user: User | None, customer_id: int) -> set[int]:
    """이 고객에게 한 제안(여러 고객 제안에 붙은 것 포함)에 든 솔루션."""
    group = select(proposal_customers.c.proposal_id).where(proposal_customers.c.customer_id == customer_id)
    return set(db.scalars(select(proposal_solutions.c.solution_id).join(Proposal, Proposal.id == proposal_solutions.c.proposal_id)
                          .where(or_(Proposal.customer_id == customer_id, Proposal.id.in_(group)), _seen(Proposal, user))))


def _reviewed_solutions(db: Session, user: User | None, customer_id: int) -> dict[int, str]:
    """이 고객의 영업기회에서 검토한 솔루션 -> 화면에 적을 사실. 실패한 영업기회뿐이면 실패한 건임을 밝힌다."""
    rows = db.execute(select(opportunity_solutions.c.solution_id, Opportunity.id, Opportunity.stage, Opportunity.close_reason)
                      .join(Opportunity, Opportunity.id == opportunity_solutions.c.opportunity_id)
                      .where(Opportunity.customer_id == customer_id, _seen(Opportunity, user)))
    return {sid: _lost_mark(o, "이 고객의 ") if o.stage == LOST else "이 고객의 영업기회에서 검토했어요" for sid, o in _pick(rows).items()}


def _proposed_customers(db: Session, user: User | None, solution_id: int) -> set[int]:
    seen = select(Proposal.id).join(proposal_solutions, proposal_solutions.c.proposal_id == Proposal.id).where(proposal_solutions.c.solution_id == solution_id, _seen(Proposal, user))
    direct = db.scalars(select(Proposal.customer_id).where(Proposal.id.in_(seen), Proposal.customer_id.is_not(None)))
    return {*direct, *db.scalars(select(proposal_customers.c.customer_id).where(proposal_customers.c.proposal_id.in_(seen)))}


def _talked_customers(db: Session, user: User | None, solution_id: int) -> set[int]:
    seen = select(Activity.id).join(activity_solutions, activity_solutions.c.activity_id == Activity.id).where(activity_solutions.c.solution_id == solution_id, _seen(Activity, user))
    return set(db.scalars(select(activity_customers.c.customer_id).join(Activity, Activity.id == activity_customers.c.activity_id).where(Activity.id.in_(seen))))


def _reviewing(db: Session, user: User | None, solution_id: int) -> dict[int, Row]:
    """이 솔루션을 검토한 영업기회: 고객 -> 실패하지 않은 가장 최근 것, 없으면 실패한 가장 최근 것."""
    return _pick(db.execute(select(Opportunity.customer_id, Opportunity.id, Opportunity.stage, Opportunity.close_reason)
                            .join(opportunity_solutions, opportunity_solutions.c.opportunity_id == Opportunity.id)
                            .where(opportunity_solutions.c.solution_id == solution_id, _seen(Opportunity, user))))


def _opportunity(db: Session, user: User | None, need: CustomerNeed) -> Row | None:
    if need.opportunity_id is None:
        return None
    return db.execute(select(Opportunity.id, Opportunity.stage, Opportunity.close_reason).where(Opportunity.id == need.opportunity_id, _seen(Opportunity, user))).first()


def _pick(rows) -> dict[int, Row]:
    """(묶는 번호, 영업기회 번호, 단계, 사유) 줄 -> 묶음마다 하나: 실패하지 않은 것이 먼저, 그다음 최근 것."""
    out: dict[int, Row] = {}
    for r in sorted(rows, key=lambda r: (r.stage != LOST, r.id)):
        out[r[0]] = r
    return out


def _lost_mark(opp: Row, whose: str = "") -> str:
    reason = ontology.close_reasons(LOST).get(opp.close_reason, "")
    return f"{whose}실패한 영업기회에서 검토했어요" + (f" (사유: {reason})" if reason else "")


def won_combos(db: Session, user: User | None, field_id: int) -> list[pipeline_stats.Combo]:
    """이 분야의 솔루션이 든, 함께 수주된 조합 (많이 수주한 순). 볼 수 있는 수주만 세고, 지금 권할 수 없는(보류) 솔루션이 든 조합은 뺀다."""
    here = select(Solution.id).where(Solution.field_id == field_id, USABLE)
    reviewed = select(opportunity_solutions.c.opportunity_id).where(opportunity_solutions.c.solution_id.in_(here))
    saved = select(opportunity_won_solutions.c.opportunity_id).where(opportunity_won_solutions.c.solution_id.in_(here))  # 검토에 없던 솔루션을 수주한 건도
    proposed = (select(Proposal.opportunity_id).join(proposal_solutions, proposal_solutions.c.proposal_id == Proposal.id)
                .where(proposal_solutions.c.solution_id.in_(here), Proposal.opportunity_id.is_not(None), _seen(Proposal, user)))
    won = list(db.scalars(select(Opportunity).where(Opportunity.stage == ontology.OPPORTUNITY_STAGE_WON, _seen(Opportunity, user),
                                                    or_(Opportunity.id.in_(reviewed), Opportunity.id.in_(proposed), Opportunity.id.in_(saved))).order_by(Opportunity.id.desc())))
    rows = pipeline_stats.combos(db, won, user)["rows"] if won else []
    return [c for c in rows if any(s.field_id == field_id for s in c.solutions) and all(s.stage != ontology.STAGE_HOLD for s in c.solutions)]


# ---- 바로 할 일 하나 ----

def _action(customer_id: int | None, solution_id: int, need: CustomerNeed | None, opp: Row | None) -> tuple[str, str] | None:
    """영업기회가 있으면 그 영업기회로 제안을, 없으면 니즈와 솔루션을 담아 영업기회를 만든다. 니즈가 없거나 이미 영업기회가 된 니즈면 그 고객에게 제안을 만든다."""
    if opp is not None:
        return "다시 제안하기" if opp.stage == LOST else "제안 만들기", f"/proposals/new?opportunity_id={opp.id}&solution_id={solution_id}"
    if customer_id is None:
        return None
    if need is not None and need.opportunity_id is None:
        return "영업기회 만들기", f"/opportunities/new?customer_id={customer_id}&need_id={need.id}&solution_id={solution_id}"
    return "제안 만들기", f"/proposals/new?customer_id={customer_id}&solution_id={solution_id}"


# ---- 니즈 → 솔루션 ----

def for_need(db: Session, user: User | None, need: CustomerNeed) -> Matches | None:
    """이 니즈에 권할 솔루션과, 같은 분야의 니즈가 있는 다른 고객. 보류·해결된 니즈면 None (권할 것이 없다)."""
    if needs_lib.effective_status(need) in CLOSED:
        return None
    if need.field_id is None:
        return Matches(None)
    cond = (Solution.field_id == need.field_id, USABLE)
    out = Matches(need.field, total=db.scalar(select(func.count(Solution.id)).where(*cond)) or 0, blank=blank_solutions(db))
    cid = need.customer_id
    proposed = _proposed_solutions(db, user, cid) if cid is not None and out.total else set()
    reviewed = _reviewed_solutions(db, user, cid) if cid is not None and out.total else {}
    opp = _opportunity(db, user, need) if out.total else None
    for s in db.scalars(select(Solution).where(*cond).order_by(_STAGE_ORDER, Solution.name, Solution.id).limit(SHOWN)):
        marks = ["이 고객에게 이미 제안했어요"] if s.id in proposed else [reviewed[s.id]] if s.id in reviewed else []
        out.items.append(Match(s, _action(cid, s.id, need, opp), marks))
    combos = won_combos(db, user, need.field_id) if out.total else []
    out.combos_total = len(combos)
    for c in combos[:COMBOS]:
        a, b = c.solutions
        out.combos.append((c, ("이 조합으로 영업기회 만들기", f"/opportunities/new?customer_id={cid}&need_id={need.id}&solution_id={a.id}&solution_id={b.id}")
                           if cid is not None and need.opportunity_id is None else None))
    same = [CustomerNeed.field_id == need.field_id, OPEN, *([CustomerNeed.customer_id != cid] if cid is not None else [])]
    n = func.count(CustomerNeed.id)
    rows = db.execute(select(Customer.id, Customer.name, n).join(CustomerNeed, CustomerNeed.customer_id == Customer.id).where(*same)
                      .group_by(Customer.id, Customer.name).order_by(n.desc(), Customer.name, Customer.id)).all()
    out.others, out.others_total = [tuple(r) for r in rows[:SHOWN]], len(rows)
    return out


# ---- 솔루션 → 고객 ----

def for_solution(db: Session, user: User | None, solution: Solution) -> Matches | None:
    """이 솔루션을 제안해 볼 고객: 같은 분야의 열린 니즈가 있거나, 이야기했거나 영업기회에서 검토한 고객 중 아직 제안하지 않은 곳. 보류 솔루션이면 None."""
    if solution.stage == ontology.STAGE_HOLD:
        return None
    proposed = _proposed_customers(db, user, solution.id)
    talked, reviewing = _talked_customers(db, user, solution.id), _reviewing(db, user, solution.id)
    out = Matches(solution.field, blank=blank_needs(db))
    by: dict[int, list] = {}
    if solution.field_id is not None:
        rows = db.execute(select(CustomerNeed.id, CustomerNeed.customer_id, CustomerNeed.content, CustomerNeed.opportunity_id)
                          .where(CustomerNeed.field_id == solution.field_id, OPEN).order_by(CustomerNeed.id.desc()))
        for r in rows:
            if r.customer_id is None:
                out.unlinked += 1
            else:
                by.setdefault(r.customer_id, []).append(r)
    every = {*by, *talked, *reviewing}
    out.skipped = len(every & proposed)
    left = every - proposed
    # 니즈도 있고 이야기도 나눈 고객이 먼저, 그다음 니즈가 있는 고객, 이야기만 나눈 고객
    order = sorted(left, key=lambda c: (-(c in by) * 2 - (c in talked or c in reviewing), -(by[c][0].id if c in by else 0), c))
    out.total, shown = len(order), order[:SHOWN]
    names = {c.id: c for c in db.scalars(select(Customer).where(Customer.id.in_(shown)))}
    wanted = {r.opportunity_id for c in shown for r in by.get(c, []) if r.opportunity_id is not None}
    seen = {o.id: o for o in db.execute(select(Opportunity.id, Opportunity.stage, Opportunity.close_reason).where(Opportunity.id.in_(wanted), _seen(Opportunity, user)))}
    for c in shown:
        mine = by.get(c, [])
        opp = reviewing.get(c) or next((seen[r.opportunity_id] for r in mine if r.opportunity_id in seen), None)
        need = next((r for r in mine if r.opportunity_id is None), mine[0] if mine else None)
        marks = [_lost_mark(reviewing[c]) if reviewing[c].stage == LOST else "영업기회에서 검토했어요"] if c in reviewing else ["활동 기록에서 이야기했어요"] if c in talked else []
        out.items.append(Match(names[c], _action(c, solution.id, need, opp), marks, mine))
    return out
