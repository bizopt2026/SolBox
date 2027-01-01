"""끝난 영업기회에서 실제로 낸 솔루션 (2027-01-01): 수주·실패를 셀 때 쓰는 단 하나의 기준.

방향을 고르면 그 솔루션이 영업기회의 검토 솔루션(R28)에 더해지고 빠지지 않는다. 그래서 검토 솔루션만 보면 버린 방향의 것까지 함께 낸 것이 된다.
- 닫을 때 **고른 방향이 있던 제안이 하나라도 있으면 그 방향의 솔루션만** 낸 것으로 본다. 여럿이면 가장 멀리 간 제안(PPT → 구성안 → 다듬기), 같으면 나중 제안 하나.
- 그 방향을 고른 **뒤에 사람이 영업기회의 솔루션을 더하거나 뺐으면** 그것도 따른다 (방향에서 하나를 빼고 내거나, 하나를 얹어 낸 것이다). 다른 제안의 방향을 골라 함께 더해진 것은 사람이 더한 것이 아니다.
- 모두 **닫은 그때**로 본다. 닫은 뒤에 방향을 바꾸거나, 다시 제안하거나, 제안을 지우거나, 연결을 풀거나, 솔루션을 고쳐도 답이 바뀌지 않는다: 연결 이력(R14 제안-솔루션, R28 영업기회-솔루션, R29 제안-영업기회)과 삭제 기록으로 되돌려 읽는다.
  합치기로 바뀐 번호는 되돌리지 않는다. 이력을 남기기 전의 기록은 지금 값으로 센다.
- 닫은 뒤에야 방향을 고르거나 이은 제안뿐이면 실패한 건에서는 쓰지 않고(다시 하는 제안이다), 수주한 건에서는 쓴다(수주를 먼저 적고 제안을 나중에 올린 것이다). 이때는 지금 이어져 있는 제안만 본다.
- 고른 방향이 없으면 `of` 는 답하지 않는다: 부르는 쪽이 닫을 때의 검토 솔루션(`reviewed`)으로 센다.
- 제안은 부르는 쪽이 준 보기 조건 안의 것만 쓴다 (볼 수 없는 제안이 있다는 것이 숫자로 드러나지 않게). 지운 제안은 지울 때의 팀과 만든 사람으로 같은 조건을 본다.
- 알 수 없는 것: 여러 제안 가운데 가장 멀리 간 것은 지금 상태로 고른다 (제안이 어느 단계였는지의 이력은 없다). 만들기 화면에서 방향의 솔루션을 처음부터 빼고 저장한 것은 연결 이력이 없어 사람이 뺀 것으로 보지 못한다.
질의 수는 영업기회 수와 상관없이 같다. 쓰는 곳: `pipeline_stats.combos` (화면·니즈의 조합), `past_results.py` (AI 재료), `knowledge.py` (지식 사본)."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import ontology
from app.models import DeletionLog, LinkChange, OpportunityStageChange, Proposal, opportunity_solutions, proposal_solutions

_FAR = list(ontology.PROPOSAL_STATUSES)  # 앞에서 뒤로 갈수록 멀리 간 제안
SAME_SAVE = timedelta(seconds=1)  # 한 번의 저장에서 단계와 솔루션이 함께 바뀌면 이력의 때가 조금 다르다: 그만큼은 닫을 때의 것으로 본다


def closed_at(db: Session, stages: Mapping[int, str]) -> dict[int, datetime]:
    """영업기회 번호 -> 지금 단계(수주·실패)로 닫은 마지막 때. 이력이 없으면 빠진다."""
    c = OpportunityStageChange
    rows = db.execute(select(c.opportunity_id, c.to_stage, func.max(c.changed_at)).where(c.opportunity_id.in_(stages), c.to_stage.in_(set(stages.values()))).group_by(c.opportunity_id, c.to_stage))
    return {oid: at for oid, stage, at in rows if stages[oid] == stage}


@dataclass
class _Deal:
    """제안 하나: 지금 값과 그 이력. 지운 제안은 지울 때의 값(`gone_at`)이고 솔루션은 이력으로만 안다."""
    id: int
    opp: int | None
    status: str
    picked: bool
    made: datetime | None
    gone_at: datetime | None = None
    now: set[int] = field(default_factory=set)
    solutions: list = field(default_factory=list)  # R14 줄, 오래된 것부터
    links: list = field(default_factory=list)  # R29 줄, 오래된 것부터

    def opps_at(self, end: datetime) -> set[int]:
        """그때 이어져 있던 영업기회."""
        return _back({self.opp} if self.opp is not None else set(), self.links, end)

    def solutions_at(self, end: datetime) -> set[int]:
        if self.gone_at is None:
            return _back(self.now, self.solutions, end)
        out: set[int] = set()
        for c in self.solutions:
            if c.changed_at <= end:
                (out.add if c.action == "added" else out.discard)(c.b_id)
        return out

    def chosen_at(self, end: datetime | None) -> set[int]:
        """그때 고른 방향의 솔루션 (고른 방향이 없었으면 빈 집합). 그 뒤에 바뀐 적이 없으면 지금 고른 표시로 안다."""
        if end is None:
            return self.now if self.picked and self.gone_at is None else set()
        changed = any(c.changed_at > end for c in self.solutions)
        return self.solutions_at(end) if changed or self.picked else set()


def _back(now: set[int], changes, end: datetime) -> set[int]:
    """지금 값에서 `end` 뒤의 바뀜을 새것부터 하나씩 되돌린 값."""
    out = set(now)
    for c in reversed(changes):
        if c.changed_at > end:
            (out.discard if c.action == "added" else out.add)(c.b_id)
    return out


def _history(db: Session, relation: str, side, ids) -> dict[int, list]:
    """{번호: 이력 줄, 오래된 것부터}. 합치기가 남긴 줄은 뺀다 (번호만 바뀐 것이다)."""
    out: dict[int, list] = {}
    for c in db.execute(select(LinkChange.a_id, LinkChange.b_id, LinkChange.action, LinkChange.changed_at)
                        .where(LinkChange.relation == relation, side.in_(ids), LinkChange.source != "merge").order_by(LinkChange.id)):
        out.setdefault(c.a_id, []).append(c)
    return out


def _deals(db: Session, stages: Mapping[int, str], seen, gone_seen: Callable[[dict], bool]) -> list[_Deal]:
    """이 영업기회들에 이어져 있거나 이어진 적이 있는 제안 (지운 것도). 보기 조건 밖의 것은 뺀다."""
    here = select(LinkChange.a_id).where(LinkChange.relation == "R29", LinkChange.b_type == "opportunity", LinkChange.b_id.in_(stages))
    out = [_Deal(p.id, p.opportunity_id, p.status, p.selected_index is not None, p.created_at) for p in db.execute(
        select(Proposal.id, Proposal.opportunity_id, Proposal.selected_index, Proposal.status, Proposal.created_at)
        .where(Proposal.opportunity_id.in_(stages) | Proposal.id.in_(here), seen).order_by(Proposal.id))]
    log = DeletionLog
    for row in db.execute(select(log.target_id, log.snapshot, log.deleted_at).where(
            log.target_type == "proposal", log.target_id.in_(here) | log.snapshot["opportunity_id"].as_integer().in_(stages)).order_by(log.id)):
        was = row.snapshot or {}
        if was and gone_seen(was):
            out.append(_Deal(row.target_id, was.get("opportunity_id"), was.get("status") or "", was.get("selected_index") is not None, _when(was.get("created_at")), row.deleted_at))
    if not out:
        return []
    ids = {d.id for d in out}
    links, parts = _history(db, "R29", LinkChange.a_id, ids), _history(db, "R14", LinkChange.a_id, ids)
    now: dict[int, set[int]] = {}
    for pid, sid in db.execute(select(proposal_solutions.c.proposal_id, proposal_solutions.c.solution_id).where(proposal_solutions.c.proposal_id.in_(ids))):
        now.setdefault(pid, set()).add(sid)
    for d in out:  # 지운 번호를 새 제안이 다시 쓸 수 있다: 그 제안이 살아 있던 동안의 줄만
        alive = lambda c, d=d: (d.made is None or c.changed_at >= d.made - SAME_SAVE) and (d.gone_at is None or c.changed_at <= d.gone_at)  # noqa: E731
        d.solutions, d.links = list(filter(alive, parts.get(d.id, ()))), list(filter(alive, links.get(d.id, ())))
        if d.gone_at is None:
            d.now = now.get(d.id, set())
    return out


def _when(text) -> datetime | None:
    try:
        return datetime.fromisoformat(text) if text else None
    except (TypeError, ValueError):
        return None


def _shared_only(was: dict) -> bool:
    return was.get("team_id") is None


def of(db: Session, stages: Mapping[int, str], seen, at: Mapping[int, datetime] | None = None, gone_seen: Callable[[dict], bool] = _shared_only) -> dict[int, set[int]]:
    """{영업기회 번호: 낸 솔루션 번호들}. 고른 방향이 있던 영업기회만 들어 있다. `stages` = {번호: 닫은 단계}, `seen` = 제안의 보기 조건, `at` = 닫은 때(비우면 이력에서 읽는다),
    `gone_seen` = 지운 제안의 보기 조건 (지울 때의 칸 값을 받는다. 주지 않으면 모두가 보던 것만)."""
    if not stages:
        return {}
    deals = _deals(db, stages, seen, gone_seen)
    if not deals:
        return {}
    at = closed_at(db, stages) if at is None else at
    edits = _history(db, "R28", LinkChange.a_id, set(stages))
    near: dict[int, list[_Deal]] = {}
    for d in deals:
        for oid in {d.opp, *(c.b_id for c in d.links)} & stages.keys():
            near.setdefault(oid, []).append(d)
    out: dict[int, set[int]] = {}
    for oid, mates in near.items():
        stage, end = stages[oid], at.get(oid)
        if end is None:
            mine = [d for d in mates if d.gone_at is None and d.opp == oid]
        else:
            mine = [d for d in mates if (d.gone_at is None or d.gone_at > end) and (d.made is None or d.made <= end) and oid in d.opps_at(end)]
        then = [(d, got) for d in mine if (got := d.chosen_at(end))]
        if then:
            best, got = max(then, key=lambda x: _rank(x[0]))
            out[oid] = _as_people_left_it(got, best, edits.get(oid, ()), end, mates)
        elif stage == ontology.OPPORTUNITY_STAGE_WON:
            later = [d for d in mates if d.gone_at is None and d.opp == oid and d.picked and d.now]
            if later:
                out[oid] = set(max(later, key=_rank).now)
    return out


def _rank(d: _Deal) -> tuple[int, int]:
    return (_FAR.index(d.status) if d.status in _FAR else 0, d.id)


def _as_people_left_it(chosen: set[int], deal: _Deal, edits, end: datetime | None, mates: list[_Deal]) -> set[int]:
    """고른 방향의 솔루션에, 그 방향을 고른 뒤부터 닫을 때까지 사람이 영업기회에서 더하고 뺀 것을 얹는다."""
    until = end + SAME_SAVE if end is not None else None
    picks = [c.changed_at for c in deal.solutions if end is None or c.changed_at <= end]
    if not picks:  # 언제 골랐는지 모르는 옛 기록: 무엇이 뒤의 일인지 가릴 수 없다
        return set(chosen)
    since = max(picks)
    out = set(chosen)
    for c in edits:
        if c.changed_at <= since or (until is not None and c.changed_at > until):
            continue
        if c.action != "added":
            out.discard(c.b_id)
        elif not any(x.b_id == c.b_id and x.action == "added" and abs(x.changed_at - c.changed_at) <= SAME_SAVE for d in mates for x in d.solutions):
            out.add(c.b_id)
    return out


def added_since(db: Session, opportunity_id: int, end: datetime) -> set[int]:
    """`end` 뒤에 영업기회에 더한 솔루션 번호들 (그 뒤 뺀 것도 들어 있다)."""
    return {c.b_id for c in _history(db, "R28", LinkChange.a_id, {opportunity_id}).get(opportunity_id, ()) if c.action == "added" and c.changed_at > end + SAME_SAVE}


def reviewed(db: Session, stages: Mapping[int, str], at: Mapping[int, datetime] | None = None) -> dict[int, set[int]]:
    """{영업기회 번호: 닫을 때 검토하던 솔루션(R28)}. 닫은 뒤에 더하거나 뺀 것은 되돌린다. 닫은 때를 모르면 지금 것.
    수주한 건에서 닫을 때 하나도 없었으면 지금 것으로 본다 (수주를 먼저 적고 솔루션을 나중에 이은 것이다)."""
    if not stages:
        return {}
    at = closed_at(db, stages) if at is None else at
    now: dict[int, set[int]] = {oid: set() for oid in stages}
    for oid, sid in db.execute(select(opportunity_solutions.c.opportunity_id, opportunity_solutions.c.solution_id).where(opportunity_solutions.c.opportunity_id.in_(stages))):
        now[oid].add(sid)
    edits = _history(db, "R28", LinkChange.a_id, set(stages))
    out = {}
    for oid, have in now.items():
        end = at.get(oid)
        then = _back(have, edits.get(oid, ()), end + SAME_SAVE) if end is not None else have
        out[oid] = then if then or stages[oid] != ontology.OPPORTUNITY_STAGE_WON else have
    return {oid: ids for oid, ids in out.items() if ids}
