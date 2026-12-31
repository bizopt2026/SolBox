"""다른 기록에서 영업기회 만들기 (직관성 개선 2027-01-01): `/opportunities/new?<이름>=<번호>` 로 열면 그 기록의 값으로 폼을 채우고, 저장하면 그 기록과 잇는다.

출처마다 `Source` 하나를 만드는 함수가 있고 `SOURCES` 표에 이름(주소와 숨은 칸의 이름)으로 올린다. 라우터와 화면은 출처의 종류를 모른다:
- 만들기 화면(GET)과 저장(POST)이 같은 `find` 로 찾는다. 볼 수 없는 기록과 없는 기록은 똑같이 None 이다 (번호를 바꿔 남의 팀 기록을 알아내거나 잇지 못하게).
- `blocked`: 이 기록으로는 만들 수 없을 때 보낼 (주소, 알림). 이미 이어진 영업기회가 있으면 새로 만들지 않고 그리로 간다.
- `form`: 처음 값. `stage`: 새 영업기회의 단계 (비면 기본값).
- `link(db, opp)`: 저장할 때 잇는다. 그 사이 다른 요청이 먼저 이었으면 False (부르는 쪽이 되돌린다: 하나만 생긴다).

새 출처(입찰 공고, 본부 영업기회 …)는 `_from_proposal` 처럼 함수 하나를 더하고 `SOURCES` 에 올리면 된다."""
from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app import candidates, visibility
from app.idparse import parse_id
from app.models import BM, Opportunity, Proposal, User
from app.next_step import proposal_titles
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
    customer_id: int | None  # 저장할 때 고객이 이 고객이어야 한다. None 이면 고객은 폼에서 고른다
    link: Callable[[Session, Opportunity], bool]
    form: dict = field(default_factory=dict)
    stage: str = ""
    notice: str = "created"
    blocked: tuple[str, str] | None = None


def _title_as_opportunity(title: str) -> str:
    """제안 제목에서 끝의 "제안"·"제안서" 를 뗀 이름. 남는 글이 없으면 제목 그대로."""
    return re.sub(r"\s*제안(서|\s*건)?$", "", title.strip()).strip(" ·-") or title.strip()


def _from_proposal(db: Session, user: User | None, number: int) -> Source | None:
    p = db.get(Proposal, number)
    if not visibility.sees(db, user, p):
        return None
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


SOURCES: dict[str, Callable[[Session, User | None, int], Source | None]] = {"proposal_id": _from_proposal, "from_bm_id": _from_bm}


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


