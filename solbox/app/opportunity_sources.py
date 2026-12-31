"""다른 기록에서 영업기회 만들기 (직관성 개선 2027-01-01): `/opportunities/new?<이름>=<번호>` 로 열면 그 기록의 값으로 폼을 채우고, 저장하면 그 기록과 잇는다.

출처마다 `Source` 하나를 만드는 함수가 있고 `SOURCES` 표에 이름(주소와 숨은 칸의 이름)으로 올린다. 라우터와 화면은 출처의 종류를 모른다:
- 만들기 화면(GET)과 저장(POST)이 같은 `find` 로 찾는다. 볼 수 없는 기록과 없는 기록은 똑같이 None 이다 (번호를 바꿔 남의 팀 기록을 알아내거나 잇지 못하게).
- `blocked`: 이 기록으로는 만들 수 없을 때 보낼 (주소, 알림). 이미 이어진 영업기회가 있으면 새로 만들지 않고 그리로 간다.
- `form`: 처음 값. `stage`: 새 영업기회의 단계 (비면 기본값).
- `customer_name`: 맞는 고객이 없을 때 "새 고객으로 등록"에 채울 이름 (`app/new_customer.py`).
- `link(db, opp)`: 저장할 때 잇는다. 그 사이 다른 요청이 먼저 이었으면 False (부르는 쪽이 되돌린다: 하나만 생긴다).

새 출처는 `_from_proposal` 처럼 함수 하나를 더하고 `SOURCES` 에 올리면 된다.

입찰 공고와 본부 영업기회(`OUTSIDE`)는 새 영업기회의 `source_type`·`source_id` 칸에 어디서 나왔는지 적는다. 둘은 모두가 보는 기록이고 영업기회는 팀 공유라서:
- 보는 사람이 볼 수 있는 영업기회가 이미 그 기록에서 나왔으면 새로 만들지 않고 그리로 간다 (두 번 누르거나 같은 팀 둘이 함께 눌러도 하나).
- 볼 수 없는 팀의 영업기회가 있다는 것은 알리지 않고 막지도 않는다 (팀마다 자기 건을 만든다)."""
from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import aliases, candidates, money, ontology, ui, visibility
from app.idparse import parse_id
from app.models import BM, BidNotice, Customer, DeptOpportunity, Opportunity, Proposal, User
from app.proposals import is_group
from app.ui import FieldError

GONE = "이으려던 기록을 찾을 수 없어요. 그대로 저장하면 잇지 않고 영업기회만 만들어요."
CUSTOMER_FIXED = FieldError("제안과 이으려면 고객이 제안의 고객과 같아야 해요.", "customer_id")


@dataclass(frozen=True)
class Source:
    param: str  # 주소와 숨은 칸의 이름 (proposal_id)
    id: int
    label: str  # 종류 이름 (제안)
    name: str
    url: str
    customer_id: int | None  # 새 영업기회의 고객이 이 고객이어야 한다 (비면 사람이 고른다)
    link: Callable[[Session, Opportunity], bool]
    form: dict = field(default_factory=dict)
    stage: str = ""
    notice: str = "created"
    blocked: tuple[str, str] | None = None
    customer_name: str = ""  # 맞는 고객이 없을 때 새 고객 이름으로 채울 기관·발주처 (`new_customer.offer`). 이름만 넘긴다: 그 밖의 원본 칸은 고객 기록에 넣지 않는다


def _title_as_opportunity(title: str) -> str:
    """제안 제목에서 끝의 "제안"·"제안서" 를 뗀 이름. 남는 글이 없으면 제목 그대로."""
    return re.sub(r"\s*제안(서|\s*건)?$", "", title.strip()).strip(" ·-") or title.strip()


def _from_proposal(db: Session, user: User | None, number: int) -> Source | None:
    p = db.get(Proposal, number)
    if not visibility.sees(db, user, p):
        return None
    from app.next_step import proposal_titles  # 여기서 부른다: next_step 이 lineage 를, lineage 가 이 파일을 쓴다

    url, title = f"/proposals/{p.id}", proposal_titles(db, user, [p])[p.id]  # 보는 사람의 범위 안에서 지은 이름 (저장이 막혀 다시 그릴 때도)
    blocked = None
    if is_group(p):  # 제안의 영업기회 칸은 하나라 여러 고객의 제안은 한 고객의 영업기회에 잇지 않는다
        blocked = (url, "opp_from_group")
    elif p.opportunity_id is not None:  # 덮어쓰지 않는다. 볼 수 없는 영업기회에 이어져 있으면 그 사실도 말하지 않는다
        blocked = (f"/opportunities/{p.opportunity_id}", "opp_from_linked") if visibility.sees(db, user, p.opportunity) else (url, "opp_from_blocked")

    def link(session: Session, opp: Opportunity) -> bool:
        # 새 영업기회를 넣으면서(flush) 이미 쓰기 잠금을 잡았다: 지금 다시 읽은 값은 저장할 때까지 바뀌지 않는다.
        # 코어 UPDATE 대신 ORM 으로 바꿔 연결 이력(R29)과 고친 때가 남는다 (열어 둔 "대상 수정" 화면이 이 연결을 모르고 비우지 못하게)
        session.refresh(p, ["opportunity_id"])
        if p.opportunity_id is not None:
            return False
        p.opportunity_id = opp.id
        return True

    return Source(
        param="proposal_id", id=p.id, label="제안", name=title, url=url, customer_id=p.customer_id, link=link, blocked=blocked,
        stage="proposing", notice="opp_from_proposal",  # 제안을 이미 만들었으니 "발굴" 이 아니라 "제안 중" 에서 시작한다
        form={"name": _title_as_opportunity(title), "customer_id": str(p.customer_id or ""), "business_types": p.business_type_codes,
              "solution_ids": [s.id for s in p.solutions if not candidates.is_candidate(s)]},
    )


def _from_bm(db: Session, user: User | None, number: int) -> Source | None:
    """사업 모델: 여러 영업기회가 같은 사업 모델을 따를 수 있어 막지 않는다 (두 번 눌러 둘 생기는 것은 폼 표 `guards.form_once` 가 막는다).
    연결은 폼의 사업 모델 칸이 한다: 사람이 다른 것으로 바꿨으면 그 값을 따른다."""
    bm = db.get(BM, number)
    if not visibility.sees(db, user, bm):
        return None
    return Source(
        param="from_bm_id", id=bm.id, label="사업 모델", name=bm.name, url=f"/bms/{bm.id}", customer_id=None, link=lambda session, opp: True, notice="created",
        form={"bm_id": bm.id, "business_types": [bm.business_type] if bm.business_type else [], "solution_ids": [s.id for s in bm.solutions if not candidates.is_candidate(s)]},
    )


# ---- 바깥 정보: 입찰 공고, 본부 영업기회 ----

OUTSIDE: dict[str, type] = {"bid_notice": BidNotice, "dept_opportunity": DeptOpportunity}  # `opportunities.source_type` 의 값 -> 모델


def made_from(db: Session, user: User | None, code: str, number: int) -> list[Opportunity]:
    """이 기록에서 나온 영업기회 중 `user` 가 볼 수 있는 것 (만든 순서)."""
    rows = db.scalars(select(Opportunity).where(Opportunity.source_type == code, Opportunity.source_id == number).order_by(Opportunity.id))
    return visibility.visible_rows(db, user, list(rows))


def origin_of(db: Session, opp: Opportunity) -> dict | None:
    """영업기회 상세의 "나온 곳": {"label", "name", "url"}. 직접 만들었으면 None, 그 기록이 지워졌으면 주소가 없다."""
    return origins_of(db, [opp]).get(opp.id)


def origins_of(db: Session, opps) -> dict[int, dict]:
    """영업기회 번호 -> `origin_of` 의 값 (직접 만든 것은 빠진다). 종류마다 질의 하나라 건수와 상관없다."""
    out: dict[int, dict] = {}
    for code, model in OUTSIDE.items():
        mine = {o.id: o.source_id for o in opps if o.source_type == code and o.source_id is not None}
        rows = {r.id: r for r in db.scalars(select(model).where(model.id.in_(set(mine.values()))))} if mine else {}
        for oid, number in mine.items():
            row = rows.get(number)
            out[oid] = {"label": ontology.label(code), "name": _outside_name(row) if row is not None else "지워진 기록", "url": _outside_url(code, row.id) if row is not None else None}
    return out


def _outside_name(row) -> str:
    return (row.title if isinstance(row, BidNotice) else row.name or row.code) or "(제목 없음)"


def _outside_url(code: str, number: int) -> str:
    return ontology.detail_url(code, number)


def _customer_named(db: Session, *names: str) -> int | None:
    """바깥 정보의 기관·발주처 이름과 같은 고객이 꼭 하나면 그 번호 (회사 표기와 띄어쓰기는 무시). 여럿이거나 없으면 사람이 고른다."""
    index = None
    for name in names:
        if not (key := aliases.normalize_name(name or "", True)):
            continue
        index = aliases.index(db, Customer, company=True) if index is None else index
        if len(found := index.get(key, [])) == 1:
            return found[0].id
    return None


def _outside(db: Session, user: User | None, code: str, row, form: dict, customer_name: str = "", after: Callable[[Session, Opportunity], None] | None = None) -> Source:
    number = row.id
    made = made_from(db, user, code, number)

    def link(session: Session, opp: Opportunity) -> bool:
        # 새 영업기회를 넣으면서(flush) 이미 쓰기 잠금을 잡았다: 같은 기록에서 먼저 나온 것이 있는지 지금 다시 보면 저장할 때까지 바뀌지 않는다
        if any(o.id != opp.id for o in made_from(session, user, code, number)):
            return False
        opp.source_type, opp.source_id = code, number
        if after is not None:
            after(session, opp)
        return True

    return Source(
        param=f"{code}_id", id=number, label=ontology.label(code), name=_outside_name(row), url=_outside_url(code, number), customer_id=None, link=link,
        notice="opp_from_outside", blocked=(f"/opportunities/{made[0].id}", "opp_from_made") if made else None,
        form={k: v for k, v in form.items() if v not in (None, "", [])}, customer_name=(customer_name or "").strip(),
    )


def _from_bid(db: Session, user: User | None, number: int) -> Source | None:
    n = db.get(BidNotice, number)
    if n is None:
        return None
    price = n.est_price if n.est_price is not None else n.budget
    buyer = n.demand_agency or n.agency
    memo = " · ".join(x for x in (f"입찰 공고 {n.no}-{n.ord}", f"수요기관 {buyer}" if buyer else "", f"마감 {ui.short_datetime(n.closes_at, date.today())}" if n.closes_at else "") if x)
    return _outside(db, user, "bid_notice", n, {
        "name": n.title.strip(), "customer_id": str(_customer_named(db, n.demand_agency, n.agency) or ""), "amount": money.edit_text(price), "memo": memo}, buyer or "")


def _from_dept(db: Session, user: User | None, number: int) -> Source | None:
    d = db.get(DeptOpportunity, number)
    if d is None:
        return None

    def after(session: Session, opp: Opportunity) -> None:
        """본부 건에도 검토한 것과 고객을 적는다 (2027-01-01): 비어 있을 때만 채우고, 사람이 정해 둔 값은 바꾸지 않는다."""
        session.refresh(d, ["review_status", "customer_id"])
        if d.review_status == ontology.DEPT_OPP_REVIEW_DEFAULT:
            d.review_status = "candidate"
        if d.customer_id is None:
            d.customer_id = opp.customer_id

    ahead = d.expected_date is not None and d.expected_date >= date.today()  # 지난 날짜는 옮기지 않는다
    # 메모는 채우지 않는다: 영업기회의 메모는 지식 사본에 가고, 본부 건의 원본 칸은 사본에 두지 않는다. 어디서 나왔는지는 "나온 곳"이 보여 준다
    return _outside(db, user, "dept_opportunity", d, {
        "name": d.name.strip(), "customer_id": str(d.customer_id or _customer_named(db, d.client) or ""), "amount": money.edit_text(d.amount),
        "expected_close": d.expected_date.isoformat() if ahead else "",
        "solution_ids": [c.solution_id for c in d.candidates if not candidates.is_candidate(c.solution)]}, d.client or "", after)


SOURCES: dict[str, Callable[[Session, User | None, int], Source | None]] = {
    "proposal_id": _from_proposal, "from_bm_id": _from_bm, "bid_notice_id": _from_bid, "dept_opportunity_id": _from_dept}


def asked(params: Mapping) -> dict[str, str]:
    """주소나 폼에 온 출처 칸 (빈 칸은 뺀다)."""
    return {name: str(params.get(name) or "").strip() for name in SOURCES if str(params.get(name) or "").strip()}


def find(db: Session, user: User | None, params: Mapping) -> Source | None:
    """`params` 에 적힌 첫 출처. 번호가 틀렸거나 볼 수 없으면 None."""
    for name, raw in asked(params).items():
        number = parse_id(raw)
        if number is not None and (found := SOURCES[name](db, user, number)) is not None:
            return found
    return None


