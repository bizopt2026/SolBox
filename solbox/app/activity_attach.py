"""활동 기록을 영업기회에 붙이기 (직관성 개선 2027-01-01): 활동 기록 상세의 다음 할 일 띠에서 한 번 누르면 이 기록과 이 기록의 고객 니즈가 함께 이어진다.

- 한 번에 한 고객: 묶지 않은 첫 니즈의 고객 것만 다루고(`waiting`), 저장한 뒤 띠가 다음 고객으로 넘어간다. 니즈가 없는 기록은 이어진 고객의 영업기회에 기록만 붙인다.
- 고를 수 있는 것은 그 고객의 진행 중 영업기회 중 보는 사람이 볼 수 있는 것뿐이다 (`choices`). 화면(GET)과 저장(POST)이 같은 함수로 찾아, 폼이 다른 번호를 보내면 아무것도 바꾸지 않는다.
- 고객이 없는 기록은 띠에서 먼저 고객을 고른다 (`can_name`·`set_customer`). 니즈에 적힌 이름이 있으면 그 이름을 물을 칸에 채워 둔다.
- 되돌리기(`detach`)는 방금 이은 것만 푼다: 무엇을 이었는지는 돌아온 주소의 `attached` 에 있고, 이 기록과 그 영업기회에 지금도 이어진 것인지, 그 연결을 마지막으로 이은 사람이
  나인지 이력으로 다시 본다 (`_mine`: 니즈는 칸 이력 `customer_need_changes`, 기록과 담당자는 연결 이력 `link_changes`)."""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import guards, link_history, needs as needs_lib, ontology, visibility
from app.ai.tasks import name_key
from app.models import Activity, Customer, CustomerNeed, CustomerNeedChange, Opportunity, User
from app.records import spread_contacts

PARAM = "attached"  # 돌아온 주소의 칸: <영업기회>.<기록도 이었나 1/0>.<이은 니즈>.<그중 새 니즈였던 것>.<더한 담당자> (번호는 - 로 잇는다)


@dataclass(frozen=True)
class Attached:
    opportunity_id: int
    record: bool = False  # 이 기록을 영업기회에 직접 이었다 (이미 이어져 있었으면 거짓)
    needs: tuple[int, ...] = ()
    fresh: tuple[int, ...] = ()  # 이으면서 "새 니즈" 에서 "검토 중" 으로 바뀐 것
    contacts: tuple[int, ...] = ()

    def text(self) -> str:
        return ".".join([str(self.opportunity_id), str(int(self.record)), *("-".join(map(str, x)) for x in (self.needs, self.fresh, self.contacts))])

    @classmethod
    def read(cls, raw: str) -> Attached | None:
        parts = (raw or "").split(".")
        if len(parts) != 5 or len(raw) > 2000:
            return None
        try:
            groups = [tuple(int(x) for x in p.split("-") if x) for p in parts]
        except ValueError:
            return None
        if len(groups[0]) != 1 or not all(0 < n < 2**63 for g in (groups[0], *groups[2:]) for n in g):
            return None
        return cls(groups[0][0], groups[1] == (1,), groups[2], groups[3], groups[4])


def waiting(activity: Activity) -> list[CustomerNeed]:
    """지금 붙일 니즈: 고객이 있고 아직 묶지 않은 첫 니즈와 같은 고객의 것 모두."""
    free = [n for n in activity.needs if n.customer_id is not None and n.opportunity_id is None]
    return [n for n in free if n.customer_id == free[0].customer_id]


def nameless(activity: Activity) -> list[CustomerNeed]:
    """띠의 "고객 고르기" 가 고객을 정할 니즈: 고객이 비어 있는 첫 니즈와 같은 이름으로 적힌 것, 그리고 이름도 비어 있는 것."""
    free = [n for n in activity.needs if n.customer_id is None]
    if not free:
        return []
    key = next((k for n in free if (k := name_key(n.customer_name or "", Customer))), "")
    return [n for n in free if name_key(n.customer_name or "", Customer) in ("", key)]


def no_customer(activity: Activity, see=list) -> bool:
    """고객도, 고객을 대신할 연결(파트너·프로젝트·영업기회·본부 건)도 없는 기록. 팀 대화에서 만든 할 일 묶음과 확인 전 회의록은 묻지 않는다.
    `see`: 볼 수 있는 연결만 남기는 함수 (GET 은 세션이 이미 거르므로 그대로, 저장은 `can_name` 이 넘긴다: 화면과 저장이 같은 답을 한다)."""
    if activity.from_team_chat or activity.review_state == ontology.REVIEW_PENDING:
        return False
    return not (activity.customers or activity.partners or see(activity.projects) or see(activity.opportunities) or activity.dept_opportunities) and not any(n.customer_id for n in activity.needs)


def can_name(db: Session, user: User, activity: Activity) -> bool:
    """지금 이 기록에 고객을 정할 수 있나 (화면과 저장이 같은 물음을 쓴다)."""
    return activity.review_state != ontology.REVIEW_PENDING and (bool(nameless(activity)) or no_customer(activity, lambda rows: visibility.visible_rows(db, user, list(rows))))


def hold(db: Session, user: User, activity: Activity) -> bool:
    """쓰기 잠금을 잡고 다시 읽은 뒤에도 고객을 정할 수 있나. 여기서부터 커밋까지는 다른 요청이 이 기록의 고객을 정할 수 없다."""
    guards.touch(activity, user)
    db.flush()
    db.refresh(activity, ["customers", "partners", "projects", "opportunities", "dept_opportunities", "needs"])
    for n in activity.needs:
        db.refresh(n, ["customer_id", "customer_name"])
    return can_name(db, user, activity)


def set_customer(user: User, activity: Activity, customer: Customer) -> int:
    """이 기록과 고객이 빈 니즈에 고객을 정한다. 정한 니즈 수를 돌려준다. 커밋은 부르는 쪽이 한다."""
    needs = nameless(activity)
    guards.touch(activity, user)
    if customer not in activity.customers:
        activity.customers.append(customer)
    for n in needs:
        n.customer_id, n.customer_name = customer.id, customer.name  # 활동 기록 폼이 같은 이름을 보여 다음 저장 때 풀리지 않게
    return len(needs)


def only_open(db: Session, user: User, customer_ids: list[int]) -> int | None:
    """AI 초안이 미리 고를 영업기회: 고른 고객이 한 곳이고 그 고객의 진행 중 영업기회(볼 수 있는 것)가 하나일 때 그 번호."""
    if len(set(customer_ids)) != 1:
        return None
    rows = db.scalars(select(Opportunity).where(Opportunity.customer_id == customer_ids[0], Opportunity.stage.in_(ontology.OPPORTUNITY_OPEN_STAGES)))
    rows = visibility.visible_rows(db, user, list(rows))
    return rows[0].id if len(rows) == 1 else None


def choices(db: Session, user: User, activity: Activity) -> list[Opportunity]:
    """이 기록을 붙일 수 있는 영업기회 (최근 고친 순). 니즈가 하나도 없는 기록은 이어진 고객의 것이고, 이미 영업기회에 이어졌으면 없다."""
    needs = waiting(activity)
    if activity.review_state == ontology.REVIEW_PENDING:  # 확인 전 회의록은 기록한 사람이 읽고 확인한 뒤에 붙인다 (띠도 붙이기를 권하지 않는다)
        return []
    if needs:
        customers = {needs[0].customer_id}
    elif activity.needs or activity.from_team_chat or visibility.visible_rows(db, user, activity.opportunities):
        return []
    else:
        customers = {c.id for c in activity.customers}
    if not customers:
        return []
    rows = db.scalars(select(Opportunity).where(Opportunity.customer_id.in_(customers), Opportunity.stage.in_(ontology.OPPORTUNITY_OPEN_STAGES))
                      .order_by(Opportunity.updated_at.desc(), Opportunity.id.desc()))
    return visibility.visible_rows(db, user, list(rows))


def bind_needs(db: Session, user: User, activity: Activity) -> Attached | None:
    """새로 만든 기록: 사람이 고른 영업기회에 그 고객의 니즈를 함께 잇는다 (커밋 전, 커밋은 부르는 쪽이 한다). 볼 수 있는 진행 중 영업기회이고,
    같은 고객의 것이 둘 이상이면 어느 건의 니즈인지 몰라 잇지 않는다: 띠가 묻는다. 한 번에 한 고객만 다룬다 (`waiting` 과 같다)."""
    db.flush()
    needs = waiting(activity)
    if not needs:
        return None
    fits = [o for o in activity.opportunities if o.customer_id == needs[0].customer_id and o.stage in ontology.OPPORTUNITY_OPEN_STAGES]
    if len(fits) != 1 or not visibility.sees(db, user, fits[0]):
        return None
    opp = fits[0]
    guards.touch(opp, user)
    fresh = [n.id for n in needs if (n.status or needs_lib.STATUS_NEW) == needs_lib.STATUS_NEW]
    for n in needs:
        needs_lib.mark_bound(n)
        n.opportunity_id = opp.id
    db.flush()
    return Attached(opp.id, False, tuple(n.id for n in needs), tuple(fresh))


def attach(db: Session, user: User, activity: Activity, opportunity_id: int | None) -> Attached | None:
    """`opportunity_id` 에 이 기록과 기다리는 니즈를 잇는다. 고를 수 없는 번호이거나 그 사이 다른 사람이 이었으면 None. 커밋은 부르는 쪽이 한다."""
    opp = next((o for o in choices(db, user, activity) if o.id == opportunity_id), None)
    if opp is None:
        return None
    guards.touch(opp, user)
    guards.touch(activity, user)
    db.flush()  # 쓰기 잠금을 잡은 뒤 다시 읽는다: 여기서부터는 다른 요청이 같은 니즈를 다른 영업기회에 묶을 수 없다
    had_needs = bool(waiting(activity))
    db.refresh(activity, ["opportunities", "needs"])
    for n in activity.needs:
        db.refresh(n, ["opportunity_id", "customer_id", "status"])
    needs = [n for n in waiting(activity) if n.customer_id == opp.customer_id]
    if had_needs and not needs:
        return None
    fresh = [n.id for n in needs if (n.status or needs_lib.STATUS_NEW) == needs_lib.STATUS_NEW]
    for n in needs:
        needs_lib.mark_bound(n)
        n.opportunity_id = opp.id
    record = opp not in activity.opportunities
    if record:
        activity.opportunities.append(opp)
    db.flush()
    before = {c.id for c in opp.contacts}
    spread_contacts(activity)
    return Attached(opp.id, record, tuple(n.id for n in needs), tuple(fresh), tuple(c.id for c in opp.contacts if c.id not in before))


def _mine(db: Session, user: User, activity: Activity, opp: Opportunity, done: Attached) -> Attached:
    """`done` 가운데 지금도 이어져 있고 마지막으로 이은 사람이 나인 것만 (AI·합치기가 이은 것도 내가 이은 것이 아니다)."""
    def by_me(row) -> bool:
        return row is not None and row.changed_by_id == user.id and not row.source

    last: dict[tuple[int, str], CustomerNeedChange] = {}
    if done.needs:
        for row in db.scalars(select(CustomerNeedChange).where(CustomerNeedChange.need_id.in_(done.needs), CustomerNeedChange.field.in_(("opportunity_id", "status"))).order_by(CustomerNeedChange.id)):
            last[(row.need_id, row.field)] = row
    needs = tuple(n.id for n in activity.needs if n.id in done.needs and n.opportunity_id == opp.id and by_me(last.get((n.id, "opportunity_id"))))
    linked = link_history.last_change(db, "R6", "activity", [activity.id], "opportunity", opp.id)
    people = link_history.last_change(db, "R52", "contact", done.contacts, "opportunity", opp.id)
    return Attached(opp.id, done.record and opp in activity.opportunities and by_me(linked.get(activity.id)), needs,
                    tuple(i for i in done.fresh if i in needs and by_me(last.get((i, "status")))), tuple(i for i in done.contacts if by_me(people.get(i))))


def detach(db: Session, user: User, activity: Activity, done: Attached) -> Opportunity | None:
    """방금 붙인 것을 되돌린다. 볼 수 없는 영업기회이거나 내가 이은 것이 남아 있지 않으면 None. 그 사이 다른 영업기회로 옮겼거나 동료가 다시 이은 것은 건드리지 않는다. 커밋은 부르는 쪽이 한다."""
    opp = db.get(Opportunity, done.opportunity_id)
    if not visibility.sees(db, user, opp):
        return None
    guards.touch(opp, user)
    guards.touch(activity, user)
    db.flush()
    db.refresh(activity, ["opportunities", "needs"])
    for n in activity.needs:
        db.refresh(n, ["opportunity_id", "status"])
    done = _mine(db, user, activity, opp, done)  # 쓰기 잠금을 잡은 뒤에 본다
    if not (done.needs or done.record):
        return None
    for n in activity.needs:
        if n.id in done.needs:
            n.opportunity_id = None
            if n.id in done.fresh and n.status == needs_lib.STATUS_REVIEWING:
                n.status = needs_lib.STATUS_NEW
    if done.record:
        activity.opportunities.remove(opp)
    came = {c.id for c in activity.contacts} & set(done.contacts)
    if came:
        opp.contacts = [c for c in opp.contacts if c.id not in came]
    return opp


def undo_view(db: Session, user: User, activity: Activity, raw: str) -> dict | None:
    """돌아온 화면의 "되돌리기": {"to": 영업기회, "n": 니즈 수, "value": 숨은 칸}. 내가 이은 것이 지금도 이어져 있을 때만."""
    done = Attached.read(raw)
    opp = db.get(Opportunity, done.opportunity_id) if done is not None else None
    if opp is None or not visibility.sees(db, user, opp):
        return None
    left = _mine(db, user, activity, opp, done)
    return {"to": opp, "n": len(left.needs), "value": raw} if left.needs or left.record else None
