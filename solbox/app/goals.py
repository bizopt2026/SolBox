"""연간 목표 진척 ('27 목표, 2026-12-15 사용자 결정): 지표마다 목표 대비 실적. 세는 법은 이 한 곳이고 화면(`routers/goals.py`)이 그대로 쓴다.

- 발굴: 솔루션 발굴 단계 이력(`solution_changes`, 칸 stage)에서 '박스 등록'으로 들어간 줄. 그해 처음 들어간 날 하나만 센다
  (같은 솔루션이 한 해에 박스 등록에서 내려갔다 다시 들어와도 한 번). 만들 때부터 박스 등록이면 만든 날이 그 줄이다.
- 제안사업 기획: 제안 건의 사업성 검토 완료일(`proposals.feasibility_done_on`)이 그해 1월 1일부터 목표 기한(없으면 그해 끝)까지인 건.
- 수주: 영업기회의 수주 품의 결재일(`won_approved_on`)이 그해인 건. 금액은 수주 확정 금액(`won_amount`)을 더한다 (비면 0, 빈 칸 알림).
  공동 수주도 금액 전부를 센다 (배분 칸 없음). 단계는 보지 않는다: 결재가 확정이다 (단계가 수주가 아니면 알림만).
- 공동 수주: 수주로 센 건 중 `joint_win` 인 건.
- 목표 값을 다시 정하는 중인 지표(`ontology.GOAL_PENDING`)도 실적은 똑같이 센다. 화면만 목표 값 대신 '재설정 중' 을 보인다 (`Metric.pending`).
- 팀 보기 범위: 영업기회·제안 건은 팀 공유 기록이라 GET 세션의 ORM 읽기가 보는 사람의 범위로 거른다 (`visibility`). 그래서 다른 팀 기록을
  못 보는 사람에게는 자기 범위 안의 숫자만 보인다. 솔루션은 팀 공유 기록이 아니라 모두에게 같다.
- 기록 하나씩 읽어 파이썬에서 센다 (질의 수는 건수와 무관)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import ontology
from app.models import Opportunity, Proposal, Solution, SolutionChange


@dataclass
class Metric:
    code: str
    label: str
    rule: str
    target: int
    due: date
    pending: bool = False  # 목표 값을 다시 정하는 중 (`ontology.GOAL_PENDING`): 화면은 목표 값·% 를 보이지 않는다. 실적은 그대로 센다
    done: int = 0  # 건수 지표는 건수, 금액 지표는 원
    count: int = 0  # 센 기록 수 (금액 지표도 건수를 같이 보인다)
    rows: list[dict] = field(default_factory=list)  # 센 기록: {name, url, on, amount?, note?} 날짜순
    gaps: list[dict] = field(default_factory=list)  # 고쳐야 셀 수 있는 기록: {name, url, why}

    @property
    def money(self) -> bool:
        return self.code in ontology.GOAL_MONEY_METRICS

    @property
    def percent(self) -> int:
        """목표 대비 % (내림, 목표가 0 이면 0). 100 을 넘을 수 있다."""
        return self.done * 100 // self.target if self.target > 0 else 0


def years() -> list[int]:
    """목표가 정해진 해 (오래된 순)."""
    return sorted(ontology.GOAL_TARGETS)


def default_year(today: date) -> int | None:
    """처음 보일 해: 올해 목표가 있으면 올해, 없으면 올해 뒤 가장 가까운 해, 그것도 없으면 가장 최근 해. 목표가 하나도 없으면 None."""
    ys = years()
    if not ys:
        return None
    if today.year in ys:
        return today.year
    later = [y for y in ys if y > today.year]
    return later[0] if later else ys[-1]


def _due(year: int, raw: str | None) -> date:
    if not raw:
        return date(year, 12, 31)
    month, day = (int(x) for x in raw.split("-"))
    return date(year, month, day)


def _discovery(db: Session, m: Metric, year: int) -> None:
    start, end = datetime(year, 1, 1), datetime(year + 1, 1, 1)
    first: dict[int, datetime] = {}
    for ch in db.scalars(select(SolutionChange).where(
            SolutionChange.field == "stage", SolutionChange.new_value == ontology.STAGE_BOXED,
            SolutionChange.changed_at >= start, SolutionChange.changed_at < end)):
        if ch.solution_id not in first or ch.changed_at < first[ch.solution_id]:
            first[ch.solution_id] = ch.changed_at
    # 이미 센 실적은 리서치 자료로 옮긴 뒤에도 그대로 센다 (`ontology.GOAL_COUNTS_MOVED`). 빼려면 그 값을 False 로
    found = db.scalars(select(Solution).where(Solution.id.in_(first)).execution_options(with_candidates=ontology.GOAL_COUNTS_MOVED)) if first else ()
    names = {s.id: s.name for s in found}
    for sid, at in sorted(first.items(), key=lambda kv: (kv[1], kv[0])):
        if sid in names and at.date() <= m.due:
            m.rows.append({"name": names[sid], "url": f"/solutions/{sid}", "on": at.date()})
    m.count = m.done = len(m.rows)


def _proposal(db: Session, m: Metric, year: int) -> None:
    rows = db.scalars(select(Proposal).options(selectinload(Proposal.customer)).where(
        Proposal.feasibility_done_on >= date(year, 1, 1), Proposal.feasibility_done_on <= m.due)
        .order_by(Proposal.feasibility_done_on, Proposal.id)).all()
    for p in rows:
        name = p.title or (p.group_name if p.target_kind == ontology.PROPOSAL_TARGET_GROUP else (p.customer.name if p.customer else "")) or f"제안 건 {p.id}"
        m.rows.append({"name": name, "url": f"/proposals/{p.id}", "on": p.feasibility_done_on})
    m.count = m.done = len(m.rows)


def _won(db: Session, won: Metric, joint: Metric | None, year: int, user=None) -> None:
    from app import lineage
    from app.next_step import amount_say

    opps = db.scalars(select(Opportunity).options(selectinload(Opportunity.customer)).where(
        Opportunity.won_approved_on >= date(year, 1, 1), Opportunity.won_approved_on <= won.due)
        .order_by(Opportunity.won_approved_on, Opportunity.id)).all()
    differ = lineage.amount_notes(db, user, opps) if user is not None else {}  # 볼 수 있는 계약과만 견준다. 누가 보는지 모르면 (홈의 한 줄) 견주지 않는다
    for o in opps:
        row = {"name": o.name, "url": f"/opportunities/{o.id}", "on": o.won_approved_on, "amount": o.won_amount,
               "customer": o.customer.name if o.customer else "", "joint": bool(o.joint_win), "joint_with": o.joint_with or ""}
        won.rows.append(row)
        won.done += o.won_amount or 0
        if o.won_amount is None:
            won.gaps.append({"name": o.name, "url": f"/opportunities/{o.id}/edit#win", "why": "수주 확정 금액이 비어 있어요 (0원으로 셌어요)"})
        elif o.id in differ:
            won.gaps.append({"name": o.name, "url": f"/opportunities/{o.id}?do=win#next-step", "why": amount_say(differ[o.id])})
        if o.stage != ontology.OPPORTUNITY_STAGE_WON:
            won.gaps.append({"name": o.name, "url": f"/opportunities/{o.id}", "why": f"결재일은 있는데 단계가 '{ontology.OPPORTUNITY_STAGES.get(o.stage, o.stage)}'예요 (결재일로 셌어요)"})
        if joint is not None and o.joint_win:
            joint.rows.append(row)
    won.count = len(won.rows)
    if joint is not None:
        joint.count = joint.done = len(joint.rows)
    # 수주 단계인데 결재일이 없는 건: 어느 해에도 세지 않는다 (결재일을 넣어야 센다). 해와 상관없이 모두 알린다
    for o in db.scalars(select(Opportunity).where(Opportunity.stage == ontology.OPPORTUNITY_STAGE_WON, Opportunity.won_approved_on.is_(None))
                        .order_by(Opportunity.id)):
        won.gaps.append({"name": o.name, "url": f"/opportunities/{o.id}/edit#win", "why": "수주 단계인데 수주 품의 결재일이 비어 있어 세지 않았어요"})


def progress(db: Session, year: int, today: date, only: tuple[str, ...] | None = None, user=None) -> dict | None:
    """그해 지표들. 목표가 없는 해면 None. elapsed = 그해가 지난 비율(%) — 올해면 오늘까지, 지난해 100, 앞으로의 해 0.
    `only` 는 그 지표들만 센다 (홈의 성과 한 줄: 세는 법은 같고 쓰지 않는 지표의 질의만 뺀다).
    `user` 를 주면 계약과 금액이 다른 수주도 알린다 (그 사람이 볼 수 있는 계약만)."""
    targets = {code: v for code, v in ontology.GOAL_TARGETS.get(year, {}).items() if only is None or code in only}
    if not targets:
        return None
    metrics = {code: Metric(code, label, ontology.GOAL_METRIC_RULES[code], targets[code][0], _due(year, targets[code][1]),
                           pending=code in ontology.GOAL_PENDING.get(year, ()))
               for code, label in ontology.GOAL_METRICS.items() if code in targets}
    if "discovery" in metrics:
        _discovery(db, metrics["discovery"], year)
    if "proposal" in metrics:
        _proposal(db, metrics["proposal"], year)
    if "won" in metrics:
        _won(db, metrics["won"], metrics.get("joint"), year, user)
    elif "joint" in metrics:  # 수주 목표 없이 공동 수주만 둔 해: 같은 규칙으로 세고 수주 지표는 버린다
        _won(db, Metric("won", "", "", 0, metrics["joint"].due), metrics["joint"], year)
    if today.year > year:
        elapsed = 100
    elif today.year < year:
        elapsed = 0
    else:
        elapsed = (today - date(year, 1, 1)).days * 100 // ((date(year + 1, 1, 1) - date(year, 1, 1)).days)
    return {"year": year, "team": ontology.GOAL_TEAM_NAME, "metrics": list(metrics.values()), "elapsed": elapsed}
