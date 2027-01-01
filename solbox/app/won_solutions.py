"""수주한 솔루션 (2027-01-01, 관계 R64): 수주할 때 실제로 들어간 솔루션을 사람이 남긴다. 검토한 솔루션(R28)이나 제안한 방향의 솔루션(`sent_solutions`)과 뜻이 다르다.

- 남겼는지는 `Opportunity.won_solutions_state` 가 말한다: 비어 있으면 안 적은 것이고 (옛 기록은 짐작해 채우지 않는다), `picked` 는 사람이 직접 확인한 것,
  `kept` 는 수주 화면이 미리 골라 둔 것을 손대지 않고 저장한 것이다. `kept` 는 화면 어디서도 확인한 것처럼 말하지 않는다.
- 연결 표(`opportunity_won_solutions`)에는 번호만 있다. 솔루션이나 영업기회를 지우면 DB 가 줄을 함께 지우므로 지운 번호가 남지 않는다 (옛 판의 코드로 지워도 같다).
- 지금 수주 단계인 건에서만 뜻이 있다. 다시 연 건의 값은 남아 있다가, 다시 수주로 바꿀 때 먼저 골라 둔 것으로 쓴다."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Opportunity, opportunity_won_solutions


def text(state: str | None, ids) -> str:
    """이력에 남기는 글: "picked:3,7". 안 적은 것은 빈 글."""
    return f"{state}:{','.join(str(i) for i in sorted(ids))}" if state else ""


def parse(value: str) -> tuple[str | None, set[int]]:
    """`text` 를 거꾸로: (남긴 방식, 솔루션 번호들)."""
    state, _, ids = (value or "").partition(":")
    return state or None, {int(i) for i in ids.split(",") if i.isdigit()}


def save(db: Session, opp: Opportunity, state: str | None, solutions) -> None:
    """남긴 방식과 솔루션을 함께 바꾼다. 커밋은 부르는 쪽. 둘이 이력 한 줄이 되게, 목록을 읽다가 앞의 값만 먼저 저장되는 일이 없게 한다."""
    with db.no_autoflush:
        opp.won_solutions = list(solutions)
        opp.won_solutions_state = state


def recorded(db: Session, opp_ids) -> dict[int, tuple[str, set[int]]]:
    """{영업기회 번호: (남긴 방식, 솔루션 번호들)}. 안 적은 건은 들어가지 않는다. 적었지만 들어간 솔루션이 없는 건은 빈 묶음이다."""
    ids, link = list(opp_ids), opportunity_won_solutions.c
    out: dict[int, tuple[str, set[int]]] = {}
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        out.update({oid: (state, set()) for oid, state in db.execute(
            select(Opportunity.id, Opportunity.won_solutions_state).where(Opportunity.id.in_(part), Opportunity.won_solutions_state.is_not(None)))})
        for oid, sid in db.execute(select(link.opportunity_id, link.solution_id).where(link.opportunity_id.in_(part))):
            if oid in out:
                out[oid][1].add(sid)
    return out
