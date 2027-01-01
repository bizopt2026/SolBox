"""수주의 출발점 (2027-01-01): 이긴 영업기회가 어느 활동·니즈·조사·솔루션·제안에서 왔는지 보여 준다. 규칙은 이 파일 한 곳이다.

- **저장된 연결만 따라간다**: 짐작하거나 이름으로 맞추지 않고 AI 도 부르지 않는다. 아무것도 저장하지 않는다.
  - 활동 기록: 묶은 니즈가 나온 기록(R26→R9)과 영업기회에 이은 기록(R6). 날짜가 가장 이른 것이 "시작한 활동"이다 (날짜가 없으면 만든 날).
  - 나온 곳: 입찰 공고·본부 영업기회에서 만든 영업기회의 `source_type`·`source_id` (`opportunity_sources.origins_of`). 활동 기록이 없어도 어디서 왔는지 말한다.
  - 리서치 자료: 영업기회와 그 제안 건에 붙였거나 AI 가 근거로 든 것(`material_uses`), 솔루션이던 때 이은 것(R28·R14).
  - 솔루션: 영업기회에서 검토한 것(R28). 실제로 납품한 것이 아니므로 화면이 "검토한 솔루션"이라고 밝힌다.
- 활동 기록·제안 건·계약 기록은 보는 사람이 볼 수 있는 것만 쓴다 (질의마다 보기 조건을 건다: `_seen`).
- **계약 금액과 견주기** (`amount_notes`): 그 고객과 맺은 원화 계약이 이 영업기회에만 이어졌을 때 견준다. 계약이 둘 이상이면 합계와 견준다.
  단가 계약, 다른 돈, 변경 계약이 있거나 여러 건이 함께 쓰는 계약은 어느 금액이 맞는지 앱이 알 수 없어 견주지 않는다. 그런 계약이 섞였거나 계약 하나하고만 맞으면
  "다르다"가 아니라 확인하라고 말한다 (`AmountNote.sure`). 고치지 않고 알리기만 한다.
- 질의 수는 영업기회 수와 상관없이 같다 (`tests/test_lineage.py`)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app import candidates, money, ontology, opportunity_sources, visibility
from app.models import (Activity, Contract, CustomerNeed, MaterialUse, Opportunity, Proposal, Solution, User, activity_opportunities, opportunity_contracts,
                        opportunity_solutions, proposal_solutions)

WON = ontology.OPPORTUNITY_STAGE_WON
NO_AMOUNT_KINDS = ("nda_mou",)  # 금액이 없는 것이 당연한 계약 종류: 금액을 견줄 때 세지 않는다
SHOWN = 5  # 한 줄(활동·니즈·자료·솔루션·제안)에 보이는 수


@dataclass
class Origin:
    """영업기회 하나의 출발점. 목록은 모두 오래된 것부터."""
    activities: list[Activity] = field(default_factory=list)
    needs: list[CustomerNeed] = field(default_factory=list)
    materials: list[Solution] = field(default_factory=list)
    solutions: list[Solution] = field(default_factory=list)
    proposals: list[Proposal] = field(default_factory=list)
    source: dict | None = None  # 나온 곳 (입찰 공고·본부 영업기회): {"label", "name", "url"}

    @property
    def start(self) -> Activity | None:
        return self.activities[0] if self.activities else None


def _seen(model, user: User | None):
    return visibility.visible(model, visibility.viewer_of(user) if user is not None else None)


def activity_day(a: Activity) -> date | None:
    return a.date or (a.created_at.date() if a.created_at else None)


def _group(pairs) -> dict[int, set[int]]:
    out: dict[int, set[int]] = {}
    for a, b in pairs:
        out.setdefault(a, set()).add(b)
    return out


def origins(db: Session, user: User | None, opps) -> dict[int, Origin]:
    """영업기회 번호 -> 출발점. 영업기회는 부르는 쪽이 볼 수 있는 것만 준다."""
    ids = [o.id for o in opps]
    out = {i: Origin() for i in ids}
    if not ids:
        return out
    for oid, came in opportunity_sources.origins_of(db, opps).items():
        out[oid].source = came
    needs = list(db.scalars(select(CustomerNeed).where(CustomerNeed.opportunity_id.in_(ids)).order_by(CustomerNeed.id)))
    acts = _group(db.execute(select(activity_opportunities.c.opportunity_id, activity_opportunities.c.activity_id).where(activity_opportunities.c.opportunity_id.in_(ids))))
    for n in needs:
        out[n.opportunity_id].needs.append(n)
        if n.activity_id is not None:
            acts.setdefault(n.opportunity_id, set()).add(n.activity_id)
    wanted = {a for group in acts.values() for a in group}
    found = {a.id: a for a in db.scalars(select(Activity).where(Activity.id.in_(wanted), _seen(Activity, user)))}
    props = list(db.scalars(select(Proposal).where(Proposal.opportunity_id.in_(ids), _seen(Proposal, user)).order_by(Proposal.id)))
    owner = {p.id: p.opportunity_id for p in props}
    linked = _group(db.execute(select(opportunity_solutions.c.opportunity_id, opportunity_solutions.c.solution_id).where(opportunity_solutions.c.opportunity_id.in_(ids))))
    in_props = _group((owner[p], s) for p, s in db.execute(select(proposal_solutions.c.proposal_id, proposal_solutions.c.solution_id)
                                                            .where(proposal_solutions.c.proposal_id.in_(owner))))
    used: dict[int, set[int]] = {}
    for u in db.scalars(select(MaterialUse).where(or_(MaterialUse.attached_at.is_not(None), MaterialUse.cited_at.is_not(None)),
                                                  or_((MaterialUse.target_type == "opportunity") & MaterialUse.target_id.in_(ids),
                                                      (MaterialUse.target_type == "proposal") & MaterialUse.target_id.in_(owner)))):
        used.setdefault(u.target_id if u.target_type == "opportunity" else owner[u.target_id], set()).add(u.solution_id)
    every = {s for group in (*linked.values(), *in_props.values(), *used.values()) for s in group}
    solutions = list(db.scalars(select(Solution).where(Solution.id.in_(every)).order_by(Solution.name, Solution.id).execution_options(**candidates.WITH)))
    for i, o in out.items():
        o.activities = sorted((found[a] for a in acts.get(i, ()) if a in found), key=lambda a: (activity_day(a) or date.max, a.id))
        o.proposals = [p for p in props if p.opportunity_id == i]
        here = linked.get(i, set())
        o.solutions = [s for s in solutions if s.id in here and not candidates.is_candidate(s)]
        paper = here | in_props.get(i, set()) | used.get(i, set())
        o.materials = [s for s in solutions if s.id in paper and candidates.is_candidate(s)]
    return out


# ---- 리서치 자료 → 수주 ----

def material_wins(db: Session, user: User | None, solution_id: int) -> list[Opportunity]:
    """이 자료를 쓴 영업기회나 제안에서 수주한 영업기회 (볼 수 있는 것만, 최근 것부터). `origins` 의 자료 쪽을 거꾸로 따라간 것이다."""
    live = or_(MaterialUse.attached_at.is_not(None), MaterialUse.cited_at.is_not(None))
    used = lambda code: select(MaterialUse.target_id).where(MaterialUse.solution_id == solution_id, MaterialUse.target_type == code, live)  # noqa: E731
    props = select(Proposal.opportunity_id).where(_seen(Proposal, user), Proposal.opportunity_id.is_not(None), or_(
        Proposal.id.in_(used("proposal")), Proposal.id.in_(select(proposal_solutions.c.proposal_id).where(proposal_solutions.c.solution_id == solution_id))))
    return list(db.scalars(select(Opportunity).where(Opportunity.stage == WON, _seen(Opportunity, user), or_(
        Opportunity.id.in_(used("opportunity")), Opportunity.id.in_(props),
        Opportunity.id.in_(select(opportunity_solutions.c.opportunity_id).where(opportunity_solutions.c.solution_id == solution_id)))).order_by(Opportunity.id.desc())))


# ---- 계약 금액과 견주기 ----

@dataclass
class AmountNote:
    """수주 확정 금액과 견준 결과. `sure` 가 아니면 고칠 일이 아니라 확인할 일이다: 마무리를 막지 않고 목표·계약 화면에도 올리지 않는다."""
    contracts: tuple[Contract, ...]  # 견준 계약
    won: int | None  # 수주 확정 금액 (비었으면 None)
    sure: bool = True
    blind: int = 0  # 이어졌고 금액이나 단가가 있지만 견줄 수 없는 계약 수

    @property
    def contract(self) -> Contract:
        return self.contracts[0]

    @property
    def total(self) -> int:
        return sum(c.amount for c in self.contracts)

    @property
    def pair(self) -> str:
        """나란히 놓고 견주는 두 금액: "수주 3억 원, 계약 3억 2천만 원"."""
        n, total = len(self.contracts), self.total
        return f"수주 {_exact(self.won, total)}, 계약{'' if n == 1 else f' {n}건'} {_exact(total, self.won)}" + (" (부가세 포함)" if any(c.vat_included for c in self.contracts) else "")

    @property
    def text(self) -> str:
        """"수주 금액 3억 원, 계약 금액 3억 2천만 원으로 서로 달라요" (고치지 않고 알리기만 한다)."""
        n, total = len(self.contracts), self.total
        name = "계약 금액" if n == 1 else f"계약 {n}건의 합계"
        amount = _exact(total, self.won) + (" (부가세 포함)" if any(c.vat_included for c in self.contracts) else "")
        if self.won is None:
            return f"{name}{'은' if n == 1 else '는'} {amount}인데 수주 금액이 비어 있어요."
        both = f"수주 금액 {_exact(self.won, total)}, {name} {amount}"
        if self.sure:
            return f"{both}으로 서로 달라요."
        return f"{both}이에요. " + (f"금액을 견줄 수 없는 계약이 {self.blind}건 더 있어요. " if self.blind else "") + "수주 금액이 맞는지 확인해 주세요."


def _exact(value: int, other: int | None) -> str:
    """단위로 줄여 쓴 글이 상대와 같아 보이면 원 단위로."""
    return f"{value:,}원" if other is not None and money.format_amount(value) == money.format_amount(other) else money.format_amount(value)


def _differs(c: Contract, won: int | None) -> bool:
    if won is None:
        return True
    return c.amount != won and not (c.vat_included is not False and abs(c.amount - won * 1.1) < 1)  # 부가세만큼만 다르면 같은 금액으로 본다 (포함인지 적지 않은 계약도)


def _sum_differs(group: list[Contract], won: int) -> bool:
    """계약 여럿의 합계가 수주 금액과 다른가. 부가세를 뺀 합계와 같아도 같은 금액으로 본다 (포함이라고 적은 계약만 뺀 합계, 적지 않은 계약까지 뺀 합계)."""
    sums = [sum(c.amount for c in group), sum(c.amount / 1.1 if c.vat_included else c.amount for c in group),
            sum(c.amount if c.vat_included is False else c.amount / 1.1 for c in group)]
    return all(abs(s - won) >= len(group) for s in sums)


def _amount_note(group: list[Contract], blind: int, won: int | None) -> AmountNote | None:
    """이 수주에 이어진, 견줄 수 있는 계약들(번호순)과 수주 금액. 같으면 None."""
    if not group:
        return None
    if won is None:
        return AmountNote(tuple(group), None)
    if not (_differs(group[0], won) if len(group) == 1 else _sum_differs(group, won)):
        return None
    alone = len(group) > 1 and any(not _differs(c, won) for c in group)  # 계약 하나하고만 맞는다: 나머지가 이 수주의 몫인지는 사람이 안다
    return AmountNote(tuple(group), won, sure=not (alone or blind), blind=blind)


def amount_notes(db: Session, user: User | None, opps) -> dict[int, AmountNote]:
    """영업기회 번호 -> 계약과 다르거나 확인할 금액 (`AmountNote`). 수주한 건만 보고, 견줄 수 없거나 같으면 빠진다. 볼 수 없는 계약은 있다는 것도 말하지 않는다."""
    return compare(db, user, opps)[0]


def compare(db: Session, user: User | None, opps) -> tuple[dict[int, AmountNote], set[int]]:
    """(`amount_notes`, 금액이 적힌 계약이 있지만 하나도 견줄 수 없는 영업기회 번호들). 뒤의 것은 "모두 끝났어요" 대신 직접 확인하라고 말할 때 쓴다."""
    won = {o.id: o for o in opps if o.stage == WON}
    if not won:
        return {}, set()
    link = opportunity_contracts.c
    pairs = db.execute(select(link.opportunity_id, link.contract_id).where(link.opportunity_id.in_(won))).all()
    linked = {c for _, c in pairs}
    shared = set(db.scalars(select(link.contract_id).where(link.contract_id.in_(linked)).group_by(link.contract_id).having(func.count() > 1)))
    changed = set(db.scalars(select(Contract.parent_id).where(Contract.parent_id.in_(linked), _seen(Contract, user))))
    found = {c.id: c for c in db.scalars(select(Contract).where(Contract.id.in_(linked), _seen(Contract, user), Contract.status.in_(ontology.CONTRACT_STATUS_GROUPS["active"])))}
    fits = {i for i, c in found.items() if i not in shared and i not in changed and c.parent_id is None and not c.unit_price and c.amount is not None
            and c.currency == ontology.CONTRACT_CURRENCY_DEFAULT}
    out, blind = {}, set()
    for oid, group in _group(pairs).items():
        mine = [found[c] for c in sorted(group) if c in found and found[c].customer_id == won[oid].customer_id and found[c].kind not in NO_AMOUNT_KINDS]
        clear, dim = [c for c in mine if c.id in fits], sum(c.id not in fits and (c.unit_price or c.amount is not None) for c in mine)
        note = _amount_note(clear, dim, won[oid].won_amount)
        if note is not None:
            out[oid] = note
        elif dim and not clear:
            blind.add(oid)
    return out, blind
