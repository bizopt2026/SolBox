"""끝난 영업기회에서 실제로 낸 솔루션 (2027-01-01): 수주·실패를 셀 때 쓰는 단 하나의 기준.

방향을 고르면 그 솔루션이 영업기회의 검토 솔루션(R28)에 더해지고 빠지지 않는다. 그래서 검토 솔루션만 보면 버린 방향의 것까지 함께 낸 것이 된다.
- 닫을 때 **고른 방향이 있던 제안이 하나라도 있으면 그 방향의 솔루션만** 낸 것으로 본다. 여럿이면 가장 멀리 간 제안(PPT → 구성안 → 다듬기), 같으면 나중 제안 하나.
- 닫은 **그때** 고른 것으로 본다: 닫은 뒤에 방향을 바꾸거나 다시 제안했으면 연결 이력(R14)으로 되돌려 읽는다. 합치기로 바뀐 번호는 되돌리지 않는다.
- 닫은 뒤에야 방향을 고르거나 이은 제안뿐이면 실패한 건에서는 쓰지 않고(다시 하는 제안이다), 수주한 건에서는 쓴다(수주를 먼저 적고 제안을 나중에 올린 것이다).
- 고른 방향이 없으면 여기서는 답하지 않는다: 부르는 쪽이 검토 솔루션으로 센다.
- 제안은 부르는 쪽이 준 보기 조건 안의 것만 쓴다 (볼 수 없는 제안이 있다는 것이 숫자로 드러나지 않게).
질의 수는 영업기회 수와 상관없이 같다. 쓰는 곳: `pipeline_stats.combos` (화면·니즈의 조합), `past_results.py` (AI 재료)."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import ontology
from app.models import LinkChange, OpportunityStageChange, Proposal, proposal_solutions

_FAR = list(ontology.PROPOSAL_STATUSES)  # 앞에서 뒤로 갈수록 멀리 간 제안


def closed_at(db: Session, stages: Mapping[int, str]) -> dict[int, datetime]:
    """영업기회 번호 -> 지금 단계(수주·실패)로 닫은 마지막 때. 이력이 없으면 빠진다."""
    c = OpportunityStageChange
    rows = db.execute(select(c.opportunity_id, c.to_stage, func.max(c.changed_at)).where(c.opportunity_id.in_(stages), c.to_stage.in_(set(stages.values()))).group_by(c.opportunity_id, c.to_stage))
    return {oid: at for oid, stage, at in rows if stages[oid] == stage}


def of(db: Session, stages: Mapping[int, str], seen, at: Mapping[int, datetime] | None = None) -> dict[int, set[int]]:
    """{영업기회 번호: 낸 솔루션 번호들}. 고른 방향이 있던 영업기회만 들어 있다. `stages` = {번호: 닫은 단계}, `seen` = 제안의 보기 조건, `at` = 닫은 때(비우면 이력에서 읽는다)."""
    if not stages:
        return {}
    props = db.execute(select(Proposal.id, Proposal.opportunity_id, Proposal.selected_index, Proposal.status, Proposal.created_at)
                       .where(Proposal.opportunity_id.in_(stages), seen).order_by(Proposal.id)).all()
    if not props:
        return {}
    at = closed_at(db, stages) if at is None else at
    now: dict[int, set[int]] = {p.id: set() for p in props}
    for pid, sid in db.execute(select(proposal_solutions.c.proposal_id, proposal_solutions.c.solution_id).where(proposal_solutions.c.proposal_id.in_(now))):
        now[pid].add(sid)
    changes: dict[int, list] = {}
    for c in db.execute(select(LinkChange.a_id, LinkChange.b_id, LinkChange.action, LinkChange.changed_at)
                        .where(LinkChange.relation == "R14", LinkChange.a_id.in_(now), LinkChange.source != "merge").order_by(LinkChange.id.desc())):
        changes.setdefault(c.a_id, []).append(c)
    joined = {(r.a_id, r.b_id): r.changed_at for r in db.execute(select(LinkChange.a_id, LinkChange.b_id, LinkChange.changed_at).where(
        LinkChange.relation == "R29", LinkChange.action == "added", LinkChange.a_id.in_(now), LinkChange.source != "merge").order_by(LinkChange.id))}  # 제안을 그 영업기회에 이은 마지막 때
    then: dict[int, list] = {}
    later: dict[int, list] = {}
    for p in props:
        rank, end = (_FAR.index(p.status) if p.status in _FAR else 0, p.id), at.get(p.opportunity_id)
        after = [c for c in changes.get(p.id, ()) if end is not None and c.changed_at > end]
        was = set(now[p.id])
        for c in after:  # 새것부터 하나씩 되돌린다
            (was.discard if c.action == "added" else was.add)(c.b_id)
        picked = p.selected_index is not None and bool(now[p.id])
        start = joined.get((p.id, p.opportunity_id), p.created_at)
        there = end is None or start is None or start <= end  # 닫을 때 이 영업기회의 제안이었나
        if after:
            if was and there:
                then.setdefault(p.opportunity_id, []).append((rank, was))
        elif picked and there:
            then.setdefault(p.opportunity_id, []).append((rank, was))
            continue
        if picked:
            later.setdefault(p.opportunity_id, []).append((rank, now[p.id]))
    out = {oid: max(found, key=lambda f: f[0])[1] for oid, found in then.items()}
    for oid, found in later.items():
        if oid not in out and stages[oid] == ontology.OPPORTUNITY_STAGE_WON:
            out[oid] = max(found, key=lambda f: f[0])[1]
    return out
