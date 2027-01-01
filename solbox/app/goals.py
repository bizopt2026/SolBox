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
- 기록 하나씩 읽어 파이썬에서 센다 (질의 수는 건수와 무관).
- **할 일** (2027-01-01): 0건인 지표마다 무엇을 하면 세는지와 갈 곳 하나(`asks`), 화면 맨 위 띠 하나(`band`: 빠진 실적 → 맞지 않는 기록 → 올해 첫 수주).
  둘 다 GET 화면만 부른다: 보기 범위는 위와 같이 세션이 거른다."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import NamedTuple

from sqlalchemy import case, func, select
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
    gaps: list[dict] = field(default_factory=list)  # 고칠 기록: {id, name, url, why, lost, kind?}. lost = 고치지 않으면 실적(건수나 금액)에서 빠지는 것, kind = 무엇이 빠졌나 (`FIX` 의 키)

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


def link_years(db: Session, picked: int | None, now: date) -> list[int]:
    """제목 오른쪽의 다른 해: 목표가 있는 해와, 결재한 수주가 있는 지난해 (실적만 본다)."""
    ys, last = set(years()), now.year - 1
    if last not in ys and db.scalar(select(Opportunity.id).where(Opportunity.won_approved_on >= date(last, 1, 1), Opportunity.won_approved_on <= date(last, 12, 31)).limit(1)) is not None:
        ys.add(last)
    return sorted(ys - {picked})


def default_year(today: date) -> int | None:
    """처음 보일 해: 올해 목표가 있으면 올해, 없으면 올해 뒤 가장 가까운 해, 그것도 없으면 가장 최근 해. 목표가 하나도 없으면 None."""
    ys = years()
    if not ys:
        return None
    if today.year in ys:
        return today.year
    later = [y for y in ys if y > today.year]
    return later[0] if later else ys[-1]


def asked_year(raw: int | None, today: date) -> int | None:
    """주소가 물은 해. 목표를 정하지 않은 해도 그 해로 연다 (다른 해를 대신 보이지 않는다). 말이 되지 않는 해는 `default_year`."""
    return raw if raw is not None and (raw in ontology.GOAL_TARGETS or 2000 <= raw <= today.year + 1) else default_year(today)


def proposal_counts(done_on: date) -> bool | None:
    """이 사업성 검토 완료일이 그 해의 제안 실적에 들어가나. 그 해에 제안 목표가 없으면 None."""
    target = ontology.GOAL_TARGETS.get(done_on.year, {}).get("proposal")
    return None if target is None else done_on <= _due(done_on.year, target[1])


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


def _proposal_name(p: Proposal) -> str:
    return p.title or (p.group_name if p.target_kind == ontology.PROPOSAL_TARGET_GROUP else (p.customer.name if p.customer else "")) or f"제안 건 {p.id}"


def _proposal(db: Session, m: Metric, year: int, today: date) -> None:
    rows = db.scalars(select(Proposal).options(selectinload(Proposal.customer)).where(
        Proposal.feasibility_done_on >= date(year, 1, 1), Proposal.feasibility_done_on <= m.due)
        .order_by(Proposal.feasibility_done_on, Proposal.id)).all()
    for p in rows:
        m.rows.append({"name": _proposal_name(p), "url": f"/proposals/{p.id}", "on": p.feasibility_done_on})
    m.count = m.done = len(m.rows)
    if year == today.year and today <= m.due:  # PPT 까지 만들었는데 검토 날짜가 없는 제안: 날짜를 적어야 센다. 기한이 지났거나 다른 해면 지금 적는 날짜가 들어가지 않으므로 알리지 않는다
        for p in db.scalars(select(Proposal).options(selectinload(Proposal.customer)).where(
                Proposal.status == ontology.PROPOSAL_STATUS_DECK, Proposal.feasibility_done_on.is_(None)).order_by(Proposal.updated_at.desc(), Proposal.id.desc())):
            m.gaps.append({"id": p.id, "name": _proposal_name(p), "url": f"/proposals/{p.id}?do=date#f-feasibility_done_on", "why": "검토를 마쳤으면 날짜를 적어요", "lost": True, "kind": "review"})


def _win_url(o: Opportunity, form: str = "win") -> str:
    """수주 확정 칸을 적는 곳: 수주한 건은 상세의 띠에서 바로(`win` 결재일·금액·공동 수주, `joint` 같은 폼을 공동 수주로, `amount` 금액만), 아직 수주 단계가 아니면 수정 화면."""
    return f"/opportunities/{o.id}?do={form}#next-step" if o.stage == ontology.OPPORTUNITY_STAGE_WON else f"/opportunities/{o.id}/edit#win"


def _won(db: Session, won: Metric, joint: Metric | None, year: int, user=None) -> None:
    from app import lineage
    from app.next_step import amount_say

    opps = db.scalars(select(Opportunity).options(selectinload(Opportunity.customer)).where(
        Opportunity.won_approved_on >= date(year, 1, 1), Opportunity.won_approved_on <= won.due)
        .order_by(Opportunity.won_approved_on, Opportunity.id)).all()
    differ = {i: n for i, n in lineage.amount_notes(db, user, opps).items() if n.sure} if user is not None else {}  # 볼 수 있는 계약과만 견준다. 누가 보는지 모르면 (홈의 한 줄) 견주지 않는다
    for o in opps:
        row = {"name": o.name, "url": f"/opportunities/{o.id}", "on": o.won_approved_on, "amount": o.won_amount,
               "customer": o.customer.name if o.customer else "", "joint": bool(o.joint_win), "joint_with": o.joint_with or "", "win_url": _win_url(o, "joint")}
        won.rows.append(row)
        won.done += o.won_amount or 0
        if o.won_amount is None:
            won.gaps.append({"id": o.id, "name": o.name, "url": _win_url(o, "amount"), "why": "수주 금액이 비어 0원으로 셌어요", "lost": True, "kind": "amount"})
        elif o.id in differ:
            won.gaps.append({"id": o.id, "name": o.name, "url": _win_url(o, "amount"), "why": amount_say(differ[o.id]), "lost": False})
        if o.stage != ontology.OPPORTUNITY_STAGE_WON:
            stage = ontology.OPPORTUNITY_STAGES.get(o.stage, o.stage)
            won.gaps.append({"id": o.id, "name": o.name, "url": f"/opportunities/{o.id}", "why": f"결재일로 셌는데 아직 '{stage}' 단계예요", "lost": False, "kind": "stage"})
        if joint is not None and o.joint_win:
            joint.rows.append(row)
    won.count = len(won.rows)
    if joint is not None:
        joint.count = joint.done = len(joint.rows)
    # 수주 단계인데 결재일이 없는 건: 어느 해에도 세지 않는다 (결재일을 넣어야 센다). 해와 상관없이 모두 알린다
    for o in db.scalars(select(Opportunity).where(Opportunity.stage == ontology.OPPORTUNITY_STAGE_WON, Opportunity.won_approved_on.is_(None))
                        .order_by(Opportunity.id)):
        won.gaps.append({"id": o.id, "name": o.name, "url": _win_url(o), "why": "결재일이 비어 세지 않았어요", "lost": True, "kind": "date"})


def progress(db: Session, year: int, today: date, only: tuple[str, ...] | None = None, user=None) -> dict | None:
    """그해 지표들. 목표를 정하지 않은 지난해는 실적만 세고(`results`, 2027-01-01), 아직 안 끝난 해에 목표가 없으면 None. elapsed = 그해가 지난 비율(%) — 올해면 오늘까지, 지난해 100, 앞으로의 해 0.
    `only` 는 그 지표들만 센다 (홈의 성과 한 줄: 세는 법은 같고 쓰지 않는 지표의 질의만 뺀다).
    `user` 를 주면 계약과 금액이 다른 수주도 알린다 (그 사람이 볼 수 있는 계약만)."""
    targets = {code: v for code, v in ontology.GOAL_TARGETS.get(year, {}).items() if only is None or code in only}
    bare = not targets and year < today.year  # 목표 없는 지난해: 견줄 값 없이 그해 실적만
    if bare:
        targets = {code: (0, None) for code in ontology.GOAL_METRICS if only is None or code in only}
    if not targets:
        return None
    metrics = {code: Metric(code, label, ontology.GOAL_METRIC_RULES[code], targets[code][0], _due(year, targets[code][1]),
                           pending=code in ontology.GOAL_PENDING.get(year, ()))
               for code, label in ontology.GOAL_METRICS.items() if code in targets}
    if "discovery" in metrics:
        _discovery(db, metrics["discovery"], year)
    if "proposal" in metrics:
        _proposal(db, metrics["proposal"], year, today)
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
    if bare:  # 결재일이 빈 수주는 어느 해 것인지 모르므로 목표가 없는 지난해에서는 말하지 않는다 (올해 화면이 알린다)
        for m in metrics.values():
            m.gaps = [g for g in m.gaps if g.get("kind") != "date"]
    return {"year": year, "team": ontology.GOAL_TEAM_NAME, "metrics": list(metrics.values()), "elapsed": elapsed, "results": bare}


class Ask(NamedTuple):
    """0건인 지표의 할 일: 무엇을 하면 세는지 한 문장과 버튼 하나. `picks` 가 있으면 버튼 앞에 고를 기록 (이름, 그 칸이 펴지는 주소)."""
    say: str
    label: str
    href: str
    picks: tuple[tuple[str, str], ...] = ()


PICKS_SHOWN = 3  # 공동 수주를 표시할 최근 수주
GAPS_SHOWN = 3  # 줄 아래 펴 두는 고칠 기록 수. 나머지는 접는다


OPEN_OPPORTUNITIES = f"/opportunities?stage={ontology.OPPORTUNITY_FILTER_OPEN}"


def _first_open(db: Session) -> Opportunity | None:
    """진행 중 영업기회 가운데 수주에 가장 가까운 것: 단계가 앞선 것 → 예상 수주일이 빠른 것."""
    order = case({code: i for i, code in enumerate(ontology.OPPORTUNITY_OPEN_STAGES)}, value=Opportunity.stage, else_=-1)
    return db.scalars(select(Opportunity).where(Opportunity.stage.in_(ontology.OPPORTUNITY_OPEN_STAGES))
                      .order_by(order.desc(), Opportunity.expected_close.is_(None), Opportunity.expected_close, Opportunity.id).limit(1)).first()


def asks(db: Session, data: dict, today: date) -> dict[str, Ask]:
    """아직 0건인 지표 -> 할 일 (`Ask`). 고칠 기록이 있는 지표는 그 줄이 할 일이라 비운다. 지난해의 숫자는 이제 바꿀 일이 아니므로 비운다."""
    if data["year"] < today.year:
        return {}
    empty = {m.code for m in data["metrics"] if not m.count and not m.gaps}
    over = {m.code: f"{m.due.month}월 {m.due.day}일" for m in data["metrics"] if m.due < today}  # 기한이 지난 지표: 그날까지의 것만 센다
    out: dict[str, Ask] = {}
    if "discovery" in empty:
        say = f'솔루션을 "{ontology.STAGES[ontology.STAGE_BOXED]}"으로 바꾸면 실적에 들어가요.'
        ready = [s for s in ontology.STAGE_FLOW if s != ontology.STAGE_BOXED]
        found = set(db.scalars(select(Solution.stage).where(Solution.stage.in_(ready)).distinct()))
        near = next((s for s in reversed(ready) if s in found), None)  # 준비에 가장 가까운 단계의 목록
        if "discovery" in over:
            out["discovery"] = Ask(f"기한이 지났어요. {over['discovery']}까지 준비한 솔루션만 세요.", "", "")
        else:
            out["discovery"] = Ask(say, "준비할 솔루션 보기", f"/solutions?stage={near}") if near else Ask(say, "솔루션 자료 올리기", "/intake/new")
    if "proposal" in empty:
        say = "제안서를 만들고 사업성 검토 완료일을 적으면 실적에 들어가요."
        pid = db.scalar(select(Proposal.id).where(Proposal.status == ontology.PROPOSAL_STATUS_DECK, Proposal.feasibility_done_on.is_(None))
                        .order_by(Proposal.updated_at.desc(), Proposal.id.desc()).limit(1))
        if "proposal" in over:  # 지금 만드는 제안은 들어가지 않는다: 그때 끝낸 검토의 날짜를 빠뜨렸을 때만 할 일이 있다
            say = f"기한이 지났어요. {over['proposal']}까지의 날짜만 더 셀 수 있어요."
        if pid is not None:
            out["proposal"] = Ask(say, "날짜 적기", f"/proposals/{pid}?do=date#f-feasibility_done_on")
        else:
            out["proposal"] = Ask(say, "", "") if "proposal" in over else Ask(say, "제안 만들기", "/proposals/new")
    if "won" in empty:
        say, first = "수주한 영업기회에 결재일을 적으면 실적에 들어가요.", _first_open(db)
        if "won" in over:
            out["won"] = Ask(f"기한이 지났어요. {over['won']}까지의 결재일만 더 셀 수 있어요.", "수주한 건 보기", f"/opportunities?stage={ontology.OPPORTUNITY_STAGE_WON}")
        else:
            out["won"] = Ask(say, "수주에 가장 가까운 건 열기", f"/opportunities/{first.id}") if first is not None else Ask(say, "영업기회 만들기", "/opportunities/new")
    if "joint" in empty:
        counted = next((m.rows for m in data["metrics"] if m.code == "won"), [])  # 결재일 순서: 최근 것부터 보인다
        picks = tuple((r["name"], r["win_url"]) for r in reversed(counted[-PICKS_SHOWN:]))
        if len(counted) == 1:
            out["joint"] = Ask('함께 수주한 건에 "공동 수주"를 표시하면 실적에 들어가요.', "공동 수주 표시하기", picks[0][1])
        elif counted:
            out["joint"] = Ask('함께 수주한 건을 골라 "공동 수주"를 표시하면 실적에 들어가요.', "수주한 건 모두 보기", f"/opportunities?stage={ontology.OPPORTUNITY_STAGE_WON}", picks)
        elif {"won", "joint"} & set(over):
            out["joint"] = Ask(f"기한이 지났어요. {over.get('won') or over['joint']}까지 결재한 수주만 세요.", "", "")
        else:
            out["joint"] = Ask('수주로 바꿀 때 "공동 수주"를 표시하면 실적에 들어가요.', "함께할 파트너 보기", "/partners")
    return out


FIX = {  # 빠진 것 -> (큰 글, 버튼). 앞의 것부터 챙긴다: 결재일이 없으면 건수도 금액도 빠진다
    "date": ("결재일이 빠진 수주 {n}건", "결재일 적기"),
    "amount": ("금액이 빠진 수주 {n}건", "수주 금액 적기"),
    "review": ("검토 날짜가 빠진 제안 {n}건", "검토 날짜 적기"),
}


WON_WHY = {  # 수주 금액 아래의 까닭 -> (한 건일 때, 여럿일 때, 버튼). 버튼은 첫 기록의 이름과 함께, 누르면 그 칸이 열린다
    "date": ("결재일을 적어야 {year} 수주에 들어가요", "수주 {n}건은 결재일을 적어야 {year} 수주에 들어가요", FIX["date"][1]),
    "amount": ("금액이 빠진 수주 {n}건이 0원으로 들어갔어요",) * 2 + (FIX["amount"][1],),
    "stage": ("수주가 아닌데 실적에 든 것 {n}건",) * 2 + ("열어 보기",),
}


def fix_label(gap: dict) -> str:
    """고칠 기록 한 줄의 버튼: 빠진 것이 무엇인지 알면 맨 위 띠와 같은 말, 맞지 않는 기록이면 "고치기"."""
    return FIX[gap["kind"]][1] if gap.get("kind") in FIX else "고치기"


def won_why(won: Metric, year: int, today: date) -> list[dict]:
    """수주 금액 바로 아래의 까닭 (홈과 목표 화면이 같은 말, 모양 규칙 7-10 나): [{"say", "name", "label", "href"}]. 실적에서 빠졌거나 맞지 않는 수주를 까닭마다 한 줄,
    빠진 것이 없는데 0건이면 결재된 수주가 없다고 말한다. 계약과 금액이 다른 것은 상세의 띠가 말하므로 여기서는 뺀다."""
    by = {kind: [g for g in won.gaps if g.get("kind") == kind] for kind in WON_WHY}
    out = []
    word = "올해" if year == today.year else f"{year}년"
    for kind, (one, many, label) in WON_WHY.items():
        if n := len(by[kind]):
            first = by[kind][0]
            out.append({"say": (one if n == 1 else many).format(n=n, year=word), "name": first["name"], "label": label, "href": first["url"]})
    if not out and not won.count:
        out.append({"say": "올해 결재된 수주가 아직 없어요" if year == today.year else f"{year}년에 결재된 수주가 없어요", "name": "", "label": "", "href": ""})
    return out


def band(db: Session, data: dict, today: date):
    """화면 맨 위 띠 하나 (`next_step.NextStep`, 없으면 None): 실적에서 빠진 수주 → 맞지 않는 수주 기록 → 검토 날짜가 빠진 제안 → 올해 첫 수주.
    큰 글의 건수는 그 버튼이 말하는 것만 센다 (나머지는 각 줄 아래 "고치기"에 있다)."""
    from app.next_step import Action, NextStep, Say

    gaps = [g for m in data["metrics"] for g in m.gaps]
    by = {kind: [g for g in gaps if g.get("kind") == kind] for kind in FIX}

    def missing(*kinds):
        for kind in kinds:
            if by[kind]:
                big, label = FIX[kind]
                return NextStep("goal_fix", big.format(n=len(by[kind])), label, "/goals", Action(label, by[kind][0]["url"]), when="아직 실적에 안 들어갔어요", hue="check")

    lost = missing("date", "amount")
    if lost:
        return lost
    wrong = {g["id"]: g for g in reversed(gaps) if not g["lost"]}
    if wrong:
        first = next(g for g in gaps if not g["lost"])
        return NextStep("goal_fix", Say(f"맞지 않는 수주 기록 {len(wrong)}건을 고쳐요.", "첫 기록부터 열어요."), "고치러 가기", "/goals", Action("고치러 가기", first["url"]), when="고칠 기록이 있어요", hue="check")
    review = missing("review")
    if review:
        return review
    won = next((m for m in data["metrics"] if m.code == "won"), None)
    if won is not None and not won.count and data["year"] == today.year:
        n = db.scalar(select(func.count(Opportunity.id)).where(Opportunity.stage.in_(ontology.OPPORTUNITY_OPEN_STAGES)))
        if n:
            return NextStep("goal_first_win", Say("올해 첫 수주를 챙겨요.", f"지금 진행 중인 영업기회가 {n}건 있어요."), "영업기회 보기", "/goals", Action("진행 중 영업기회 보기", OPEN_OPPORTUNITIES), when="아직 올해 수주가 없어요")
        return NextStep("goal_first_opportunity", Say("영업기회부터 만들어요.", "올해 첫 수주로 이어져요."), "영업기회 만들기", "/goals", Action("영업기회 만들기", "/opportunities/new"), when="아직 올해 수주가 없어요")
    return None


def year_line(data: dict, today: date) -> str:
    """제목 밑 한 줄: 아직 시작 전이거나 끝난 해만. 올해가 얼마나 지났는지는 막대의 검은 줄이 말한다 (`mark`)."""
    year = data["year"]
    if today.year < year:
        return f"{year}년은 아직 시작 전이에요."
    if data.get("results"):
        return f"{year}년에는 정해 둔 목표가 없어서 실적만 보여요."
    return f"{year}년이 끝났어요." if today.year > year else ""


MARK_FROM = 10  # 올해가 이만큼(%) 지나야 검은 줄을 긋는다: 그 전에는 막대의 끝과 구별되지 않는다


def mark(data: dict, m: Metric, today: date) -> int | None:
    """막대 위 검은 줄의 자리(%): 올해 지난 만큼. 한 해를 다 쓰는 목표(기한 12월 31일)에만 긋는다. 앞당긴 기한이나 다시 정하는 목표는 견줄 것이 없다."""
    whole = (m.due.month, m.due.day) == (12, 31)
    return data["elapsed"] if whole and not m.pending and data["year"] == today.year and data["elapsed"] > MARK_FROM else None
