"""영업기회 파이프라인 숫자 (영업 C): 기간·단계 구간·체류·전환·닫은 일·월별·사유·팀별. 정의는 이 한 곳이고 화면과 AI 해석이 같이 쓴다.

- 수주·실패는 영업기회마다 **마지막 결과 하나**로 센다(`last_result`): 지금 수주·실패인 건을 그 단계로 닫은 마지막 날. 되돌렸다가 다시 닫은 건을 두 번 세지 않고, 진행 중으로 되돌린 건은 세지 않는다 (팀 업무 보고 `reports.py` 와 같은 기준).
  그 일의 사유는 같은 시각의 필드 이력 `close_reason`, 수주한 건의 금액은 **수주 금액**(`won_amount`)이고, 비었을 때만 그 시각의 예상 금액(`amount_at`)으로 세며 그런 건수(`won_guess`)를 함께 준다 (2027-01-01).
- 단계에 머문 구간은 단계 이력을 시간순(같은 시각은 번호순)으로 이어 만든다. 만든 줄(`from_stage` 빈 글)이 없으면 첫 구간의 시작을 모른다
  (이력 기능 전) → 체류일에서 빼고 몇 건을 뺐는지 알린다.
- 팀은 지금 담당의 팀이다.
- 영업기회·이력을 한 번씩 읽어 파이썬에서 계산한다 (질의 수는 건수와 무관)."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from statistics import median

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app import ontology
from app.models import Opportunity, Proposal, Solution, User, proposal_solutions

PERIODS = {"90d": "최근 90일", "q": "이번 분기", "lq": "지난 분기", "y": "올해", "12m": "최근 12개월"}
PERIOD_DEFAULT = "90d"
TEAM_NONE = "none"
NO_TEAM = "팀 없음"
NO_REASON = "사유 없음"


def _quarter_start(d: date) -> date:
    return date(d.year, 3 * ((d.month - 1) // 3) + 1, 1)


def period_range(code: str, today: date) -> tuple[date, date]:
    """(시작일, 끝일) — 둘 다 포함. 모르는 코드는 기본(최근 90일)."""
    if code == "q":
        return _quarter_start(today), today
    if code == "lq":
        this = _quarter_start(today)
        end = this - timedelta(days=1)
        return _quarter_start(end), end
    if code == "y":
        return date(today.year, 1, 1), today
    if code == "12m":
        try:
            start = today.replace(year=today.year - 1) + timedelta(days=1)
        except ValueError:  # 2월 29일
            start = date(today.year - 1, 3, 1)
        return start, today
    return today - timedelta(days=89), today


def _bounds(start: date, end: date) -> tuple[datetime, datetime]:
    return datetime.combine(start, datetime.min.time()), datetime.combine(end + timedelta(days=1), datetime.min.time())


@dataclass(frozen=True)
class Segment:
    opp_id: int
    stage: str
    start: datetime | None  # None = 이력 전이라 모름
    end: datetime | None  # None = 지금 그 단계
    next_stage: str | None = None


def _changes(opp: Opportunity) -> list:
    return sorted(opp.stage_changes, key=lambda c: (c.changed_at, c.id))


def segments(opp: Opportunity) -> list[Segment]:
    rows = _changes(opp)
    if not rows:
        return [Segment(opp.id, opp.stage, None, None)]
    out: list[Segment] = []
    if rows[0].from_stage:  # 만든 줄이 없다: 첫 단계의 시작을 모른다
        cur_stage, cur_start = rows[0].from_stage, None
    else:
        cur_stage, cur_start = rows[0].to_stage, rows[0].changed_at
        rows = rows[1:]
    for c in rows:
        out.append(Segment(opp.id, cur_stage, cur_start, c.changed_at, c.to_stage))
        cur_stage, cur_start = c.to_stage, c.changed_at
    out.append(Segment(opp.id, cur_stage, cur_start, None))
    return out


@dataclass(frozen=True)
class Close:
    opp_id: int
    stage: str  # won / lost
    at: datetime
    reason: str
    amount: int | None
    days: int | None  # 만든 날부터 닫은 날까지
    guess: bool = False  # 수주 금액을 아직 적지 않아 예상 금액으로 센 수주


def amount_at(opp: Opportunity, at: datetime) -> int | None:
    """그 시각의 예상 금액: 그때까지의 마지막 금액 이력, 없으면 그 뒤 첫 이력의 옛 값, 이력이 없으면 지금 값."""
    rows = sorted((f for f in opp.field_changes if f.field == "amount"), key=lambda f: (f.changed_at, f.id))
    before = [f for f in rows if f.changed_at <= at]
    raw = before[-1].new_value if before else (rows[0].old_value if rows else None)
    if raw is None:
        return opp.amount
    return int(raw) if raw.isdigit() else None


def _reason_at(opp: Opportunity, at: datetime, stage: str) -> str:
    rows = [f for f in opp.field_changes if f.field == "close_reason" and f.changed_at == at]
    code = rows[-1].new_value if rows else (opp.close_reason if opp.stage == stage else "")
    return ontology.close_reasons(stage).get(code, "")


def _created(opp: Opportunity) -> datetime | None:
    rows = _changes(opp)
    if rows and not rows[0].from_stage:
        return rows[0].changed_at
    return opp.created_at


def last_result(opp: Opportunity):
    """지금 수주·실패인 건을 그 단계로 닫은 마지막 변경 줄, 진행 중이면 None. 업무 보고의 수주 건수도 이것으로 센다."""
    rows = [c for c in _changes(opp) if c.to_stage in ontology.OPPORTUNITY_CLOSED_STAGES]
    return rows[-1] if rows and rows[-1].to_stage == opp.stage else None


def closes(opp: Opportunity) -> list[Close]:
    """이 영업기회의 결과: 지금 수주·실패인 건의 마지막 것 하나, 진행 중으로 되돌린 건은 없음. 되돌렸다가 다시 수주한 건을 두 번 세지 않는다 (2027-01-01)."""
    if last_result(opp) is None:
        return []
    last = every_close(opp)[-1]
    if last.stage == ontology.OPPORTUNITY_STAGE_WON:
        last = replace(last, amount=opp.won_amount) if opp.won_amount is not None else replace(last, guess=bool(last.amount))
    return [last]


def every_close(opp: Opportunity) -> list[Close]:
    """수주·실패로 닫은 일 모두, 오래된 것부터 (다시 연 건이 앞서 왜 졌는지를 읽을 때)."""
    made = _created(opp)
    return [Close(opp.id, c.to_stage, c.changed_at, _reason_at(opp, c.changed_at, c.to_stage), amount_at(opp, c.changed_at),
                  (c.changed_at - made).days if made else None)
            for c in _changes(opp) if c.to_stage in ontology.OPPORTUNITY_CLOSED_STAGES]


def _avg(values) -> float | None:
    values = list(values)
    return round(sum(values) / len(values), 1) if values else None


def _days(a: datetime, b: datetime) -> float:
    return (b - a).total_seconds() / 86400


def _stage_rows(opps, lo, hi, today: date) -> tuple[list[dict], int]:
    flow = ontology.OPPORTUNITY_OPEN_STAGES
    segs = [s for o in opps for s in segments(o)]
    excluded = sum(1 for s in segs if s.stage in flow and s.start is None and s.end is not None and lo <= s.end < hi)
    rows = []
    for i, stage in enumerate(flow):
        ended = [s for s in segs if s.stage == stage and s.end is not None and lo <= s.end < hi]
        known = [_days(s.start, s.end) for s in ended if s.start is not None]
        later = (*flow[i + 1:], ontology.OPPORTUNITY_STAGE_WON)
        current = [(today - s.start.date()).days for s in segs if s.stage == stage and s.end is None and s.start is not None]
        n = len(ended)
        rows.append({"stage": stage, "name": ontology.OPPORTUNITY_STAGES[stage], "n": n,
                     "avg": _avg(known), "median": round(median(known), 1) if known else None,
                     "current_n": len(current), "current_avg": _avg(current),
                     "forward": (sum(1 for s in ended if s.next_stage in later) / n) if n else None,
                     "lost": (sum(1 for s in ended if s.next_stage == ontology.OPPORTUNITY_STAGE_LOST) / n) if n else None})
    return rows, excluded


def _months(start: date, end: date) -> list[tuple[date, date]]:
    out, cur = [], date(start.year, start.month, 1)
    while cur <= end:
        nxt = date(cur.year + (cur.month == 12), cur.month % 12 + 1, 1)
        out.append((cur, nxt))
        cur = nxt
    return out


def _tiles(cl: list[Close]) -> dict:
    won = [c for c in cl if c.stage == ontology.OPPORTUNITY_STAGE_WON]
    lost = [c for c in cl if c.stage == ontology.OPPORTUNITY_STAGE_LOST]
    days = [c.days for c in won if c.days is not None]
    return {"won": len(won), "lost": len(lost), "won_amount": sum(c.amount or 0 for c in won), "won_guess": sum(c.guess for c in won),
            "win_rate": (len(won) / (len(won) + len(lost))) if (won or lost) else None,
            "avg_win_days": round(sum(days) / len(days)) if days else None}


def _team_of(opp: Opportunity):
    return opp.owner.team if opp.owner is not None else None


def _matches(opp: Opportunity, team) -> bool:
    if team is None:
        return True
    t = _team_of(opp)
    return t is None if team == TEAM_NONE else (t is not None and t.id == team)


def compute(db: Session, period: str, team, today: date) -> dict:
    """화면·AI 해석이 쓰는 숫자 전부. team = None(전체) / 팀 번호 / TEAM_NONE."""
    from app import opportunities as opps_lib, teams as teams_lib

    period = period if period in PERIODS else PERIOD_DEFAULT
    start, end = period_range(period, today)
    lo, hi = _bounds(start, end)
    every = list(db.scalars(select(Opportunity).options(
        selectinload(Opportunity.stage_changes), selectinload(Opportunity.field_changes), selectinload(Opportunity.owner).selectinload(User.team))))
    chosen = [o for o in every if _matches(o, team)]
    cl = [c for o in chosen for c in closes(o) if lo <= c.at < hi]
    stages, excluded = _stage_rows(chosen, lo, hi, today)
    months = []
    for m_start, m_end in _months(start, end):
        a, b = _bounds(m_start, m_end - timedelta(days=1))
        mc = [c for c in cl if a <= c.at < b]
        label = f"{m_start.month}월" if start.year == end.year else f"{m_start.year % 100}년 {m_start.month}월"
        won = [c for c in mc if c.stage == ontology.OPPORTUNITY_STAGE_WON]
        months.append({"label": label, "won": len(won), "won_amount": sum(c.amount or 0 for c in won), "won_guess": sum(c.guess for c in won),
                       "lost": sum(1 for c in mc if c.stage == ontology.OPPORTUNITY_STAGE_LOST)})
    reasons = {}
    for stage, key in ((ontology.OPPORTUNITY_STAGE_WON, "won"), (ontology.OPPORTUNITY_STAGE_LOST, "lost")):
        counts: dict[str, int] = {}
        for c in cl:
            if c.stage == stage:
                counts[c.reason or NO_REASON] = counts.get(c.reason or NO_REASON, 0) + 1
        reasons[key] = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    # 팀별 비교 (전체를 볼 때)
    team_rows = []
    if team is None:
        open_all = [o for o in every if o.stage in ontology.OPPORTUNITY_OPEN_STAGES]
        touches = opps_lib.last_touches(db, open_all)
        groups = [(t.name, t.id) for t in teams_lib.ordered(db)]
        if any(_team_of(o) is None for o in every):
            groups.append((NO_TEAM, TEAM_NONE))
        for name, key in groups:
            mine = [o for o in every if _matches(o, key)]
            if not mine:
                continue
            opened = [o for o in mine if o.stage in ontology.OPPORTUNITY_OPEN_STAGES]
            tc = [c for o in mine for c in closes(o) if lo <= c.at < hi]
            st, _ = _stage_rows(mine, lo, hi, today)
            tl = _tiles(tc)
            team_rows.append({"name": name, "key": key, "open_n": len(opened), "open_amount": sum(o.amount or 0 for o in opened),
                              "won": tl["won"], "lost": tl["lost"], "win_rate": tl["win_rate"],
                              "dwell": {r["stage"]: r["avg"] for r in st},
                              "stale": sum(1 for o in opened if opps_lib.stale_reasons(o, today, touches.get(o.id)))})
    result = {"period": period, "period_label": PERIODS[period], "range": (start, end), "tiles": _tiles(cl), "stages": stages,
              "excluded": excluded, "months": months, "reasons": reasons, "teams": team_rows}
    def known(row: dict) -> dict:  # 예상 금액으로 센 건이 없으면 그 칸 없이: 전에 받은 해석이 까닭 없이 "숫자가 바뀌었어요"가 되지 않게
        return {k: v for k, v in row.items() if k != "won_guess" or v}

    # 해석에 쓴 숫자와 지금 숫자가 다른지 볼 해시: 날이 지나기만 해도 바뀌는 값(지금 머무는 건의 경과일, 멈춘 건 수)은 넣지 않는다
    steady = {"tiles": known(result["tiles"]), "excluded": excluded, "months": [known(m) for m in months], "reasons": reasons,
              "stages": [{k: v for k, v in r.items() if k != "current_avg"} for r in stages],
              "teams": [{k: v for k, v in r.items() if k != "stale"} for r in team_rows]}
    result["numbers_hash"] = hashlib.sha256(json.dumps(steady, default=str, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]
    return result


# ---- 이긴 건과 솔루션 조합 (2027-01-01) ----

COMBOS_SHOWN = 5  # 화면에 먼저 보이는 조합 수
WINS_SHOWN = 10  # 출발점을 보이는 수주 건 수


@dataclass
class Combo:
    """함께 수주한 솔루션 둘. 금액은 그 영업기회들의 수주 금액 전체다 (솔루션마다 나누지 않는다). `guessed` = 그중 수주한 솔루션을 사람이 확인하지 않아 제안과 검토로 센 건수."""
    solutions: tuple
    opps: list
    amount: int
    guessed: int = 0

    @property
    def basis(self) -> str:
        """확인하지 않은 건이 섞였으면 그 말 (분석과 니즈 화면이 같이 쓴다)."""
        if not self.guessed:
            return ""
        return "검토 기준" if self.guessed == len(self.opps) else f"{self.guessed}건은 검토 기준"


def won_amount(opp: Opportunity) -> int | None:
    """수주 확정 금액, 비었으면 예상 금액."""
    return opp.won_amount if opp.won_amount is not None else opp.amount


def wins(db: Session, user: User | None, period: str, team, today: date) -> list[Opportunity]:
    """기간 안에 수주했고 지금도 수주인 영업기회, 최근 것부터 (다시 연 건은 빠진다). 보는 사람이 볼 수 있는 것만."""
    from app import visibility

    start, end = period_range(period if period in PERIODS else PERIOD_DEFAULT, today)
    lo, hi = _bounds(start, end)
    rows = db.scalars(select(Opportunity).where(Opportunity.stage == ontology.OPPORTUNITY_STAGE_WON,
                                                visibility.visible(Opportunity, visibility.viewer_of(user) if user is not None else None))
                      .options(selectinload(Opportunity.stage_changes), selectinload(Opportunity.customer), selectinload(Opportunity.owner).selectinload(User.team)))
    dated = [(max((c.changed_at for c in o.stage_changes if c.to_stage == o.stage), default=None), o) for o in rows if _matches(o, team)]
    return [o for at, o in sorted(((at, o) for at, o in dated if at is not None and lo <= at < hi), key=lambda x: (x[0], x[1].id), reverse=True)]


def counted_solutions(db: Session, won: list[Opportunity], user: User | None = None) -> dict[int, set[int]]:
    """{수주한 영업기회 번호: 조합에 세는 솔루션 번호들} (`combos` 의 세는 법. 리서치 자료도 들어 있다: 부르는 쪽이 뺀다).
    수주한 솔루션을 남긴 건은 그것으로, 안 적은 건은 제안과 검토로 센다 (`by_review`)."""
    return _counted(db, won, user)[0]


def _counted(db: Session, won: list[Opportunity], user: User | None) -> tuple[dict[int, set[int]], set[int]]:
    """(`counted_solutions`, 사람이 직접 확인한 건의 번호들)."""
    from app import sent_solutions, won_solutions

    stages = {o.id: o.stage for o in won}
    at = sent_solutions.closed_at(db, stages)
    saved = won_solutions.recorded(db, stages, at)
    out = by_review(db, {oid: stage for oid, stage in stages.items() if oid not in saved}, user, at)
    return {**out, **{oid: ids for oid, (_, ids) in saved.items() if ids}}, {oid for oid, (state, _) in saved.items() if state == won_solutions.PICKED}


def by_review(db: Session, stages: dict[int, str], user: User | None = None, at: dict | None = None) -> dict[int, set[int]]:
    """{영업기회 번호: 제안하거나 검토한 솔루션 번호들}: 수주한 솔루션을 안 적은 건을 세는 법이고, 수주 화면이 미리 골라 두는 것이다.
    `at` = 닫은 때 (비우면 이력에서 읽고, 빈 표면 지금 값으로 본다)."""
    from app import sent_solutions, visibility

    if not stages:
        return {}
    part = proposal_solutions.c
    viewer = visibility.viewer_of(user) if user is not None else None
    seen = visibility.visible(Proposal, viewer)
    at = sent_solutions.closed_at(db, stages) if at is None else at
    sent = sent_solutions.of(db, stages, seen, at, visibility.could_see(viewer))
    rest = [oid for oid in stages if oid not in sent]
    last = select(func.max(Proposal.id)).where(Proposal.opportunity_id.in_(rest), Proposal.id.in_(select(part.proposal_id)), seen).group_by(Proposal.opportunity_id)
    pairs = {*((oid, sid) for oid, ids in sent.items() for sid in ids),
             *((oid, sid) for oid, ids in sent_solutions.reviewed(db, {oid: stages[oid] for oid in rest}, at).items() for sid in ids),
             *(tuple(r) for r in db.execute(select(Proposal.opportunity_id, part.solution_id).join(part.proposal_id.table, part.proposal_id == Proposal.id).where(Proposal.id.in_(last))))}
    out: dict[int, set[int]] = {}
    for oid, sid in pairs:
        out.setdefault(oid, set()).add(sid)
    return out


def added_after_win(db: Session, opp: Opportunity, user: User | None = None) -> list[Solution]:
    """수주한 뒤에 더해서 솔루션 조합에 세지 않는 솔루션 (상세가 그 까닭을 말한다). 아무것도 없이 수주했다가 나중에 이은 것은 세므로 들어가지 않는다."""
    from app import candidates, sent_solutions, won_solutions

    if won_solutions.of(db, opp) is not None:  # 수주한 솔루션을 남긴 건은 그 줄이 세는 것을 말한다
        return []
    at = sent_solutions.closed_at(db, {opp.id: opp.stage}).get(opp.id)
    late = sent_solutions.added_since(db, opp.id, at) if at is not None and opp.solutions else set()
    if not late:
        return []
    counted = counted_solutions(db, [opp], user).get(opp.id, set())
    return [x for x in sorted(opp.solutions, key=lambda x: (x.name, x.id)) if x.id in late and x.id not in counted and not candidates.is_candidate(x)]


def combos(db: Session, won: list[Opportunity], user: User | None = None) -> dict:
    """함께 수주된 솔루션 조합 (둘씩). **수주한 솔루션을 남긴 건은 그것만** 센다 (`won_solutions`). 안 적은 건은 아래처럼 세고 화면이 "검토 기준"이라고 밝힌다.
    미리 골라 둔 그대로 저장한 건은 그 목록으로 세되, 사람이 확인하지 않았으므로 역시 "검토 기준"이다. 고른 방향이 있는 제안이 있으면 **실제로 낸 그 방향의 솔루션만** 센다 (`sent_solutions.of`: 버린 방향이나 버린 제안의 것은 뺀다).
    고른 방향이 없으면 닫을 때 그 영업기회에서 **함께 검토한 솔루션**(`sent_solutions.reviewed`)과 마지막 제안의 솔루션(R29→R14)을 합쳐 한 번씩만 센다.
    제안은 `user` 가 볼 수 있는 것만 쓴다.
    리서치 자료는 솔루션으로 세지 않는다. 많이 수주한 조합, 금액이 큰 조합 순. 질의 수는 수주 건수와 상관없이 같다."""
    from itertools import combinations

    by: dict[int, list] = {o.id: [] for o in won}
    sure: set[int] = set()
    if by:
        counted, sure = _counted(db, won, user)
        pairs = {(oid, sid) for oid, ids in counted.items() for sid in ids}
        where: dict[int, list[int]] = {}
        for oid, sid in pairs:
            where.setdefault(sid, []).append(oid)
        for s in db.scalars(select(Solution).where(Solution.id.in_(where)).order_by(Solution.name, Solution.id)):
            for oid in where[s.id]:
                by[oid].append(s)
    found: dict[tuple[int, int], Combo] = {}
    for o in won:
        for a, b in combinations(by[o.id], 2):
            c = found.setdefault((a.id, b.id), Combo((a, b), [], 0))
            c.opps.append(o)
            c.amount += won_amount(o) or 0
            c.guessed += o.id not in sure
    rows = sorted(found.values(), key=lambda c: (-len(c.opps), -c.amount, c.solutions[0].name, c.solutions[1].name))
    return {"rows": rows, "won": len(won), "one": sum(len(v) == 1 for v in by.values()), "none": sum(not v for v in by.values())}


def _nice_max(v: float) -> float:
    """눈금 끝값: 1·2·5 × 10^n 로 올림."""
    import math

    if v <= 0:
        return 1.0
    p = 10 ** math.floor(math.log10(v))
    for m in (1, 2, 5, 10):
        if v <= m * p:
            return m * p
    return 10 * p


def month_chart(months: list[dict], width: int = 560, height: int = 210) -> dict:
    """월별 수주 금액 막대 (서버가 그리는 SVG 좌표, 억 단위 눈금). 막대 위 금액(달이 많으면 억 단위 숫자만), 밑에 달·수주·실패 건수.
    폭이 좁아 달 이름이 겹치면 하나 걸러 적는다. 정확한 금액과 해는 막대의 설명 글과 "표로 보기"에 있다."""
    from app import money

    left, right, top, bottom = 44, 10, 18, 40
    n = max(len(months), 1)
    eok = [m["won_amount"] / 100_000_000 for m in months]
    top_v = _nice_max(max(eok, default=0))
    plot_h, cell = height - top - bottom, (width - left - right) / n
    short, every = n > 6, 2 if cell < 32 and n > 1 else 1
    bars = []
    for i, (m, v) in enumerate(zip(months, eok)):
        w = cell * 0.56
        x = left + i * cell + (cell - w) / 2
        h = plot_h * v / top_v
        bars.append({"x": round(x, 1), "w": round(w, 1), "y": round(height - bottom - h, 1), "h": round(h, 1), "cx": round(x + w / 2, 1),
                     "name": m["label"], "label": "" if (n - 1 - i) % every else m["label"].split("년 ")[-1] if short else m["label"],
                     "value": "" if not m["won_amount"] else f"{v:.1f}".removesuffix(".0") if short and v >= 0.05 else money.chart_amount(m["won_amount"]),
                     "sub": f"수주 {m['won']} · 실패 {m['lost']}" if n <= 6 and cell >= 72 else "",  # 달이 많으면 겹치므로 빼고 툴팁·표로
                     "title": f"{m['label']} 수주 {money.format_amount(m['won_amount']) or '0원'} · 수주 {m['won']}건 · 실패 {m['lost']}건"})
    ticks = [{"y": round(height - bottom - plot_h * t, 1), "label": f"{top_v * t:g}억"} for t in (0, 0.5, 1)]
    return {"width": width, "height": height, "left": left, "right": width - right, "base": height - bottom, "bars": bars, "ticks": ticks}


NOW_SHOWN = 5  # "먼저 볼 건"(기한 지난 할 일·오래 연락 없는 건)은 이만큼
NOW_MONTHS = 6  # 수주 예정 월 칸 수 (이번 달부터)


def current_pipeline(db, team_key, today) -> dict:
    """기간과 상관없는 지금의 진행 중 영업기회 (6차 비평 F29: 닫힌 건·단계 이동이 없으면 분석 화면이 비어 팀장이 볼 것이 없었다).
    단계별 건수·금액, 수주 예정 월별 금액(이번 달부터 NOW_MONTHS 칸 + 지난 예정 + 날짜 없음), 먼저 볼 건(기한 지난 할 일이 많이 밀린 것부터, 그다음 오래 연락 없는 건).
    팀 걸러 보기는 compute 와 같은 기준(지금 담당의 팀). 질의 수는 건수와 무관하다."""
    from app import opportunities as opps

    stmt = (select(Opportunity).options(selectinload(Opportunity.customer))
            .where(Opportunity.stage.in_(ontology.OPPORTUNITY_OPEN_STAGES)).order_by(Opportunity.id))
    if team_key == TEAM_NONE:
        stmt = stmt.outerjoin(User, Opportunity.owner_user_id == User.id).where(User.team_id.is_(None))
    elif team_key is not None:
        stmt = stmt.join(User, Opportunity.owner_user_id == User.id).where(User.team_id == team_key)
    rows = list(db.scalars(stmt))
    stages = [{"stage": st, "n": sum(1 for o in rows if o.stage == st), "amount": sum(o.amount or 0 for o in rows if o.stage == st)}
              for st in ontology.OPPORTUNITY_OPEN_STAGES]
    months, y, m = [], today.year, today.month
    for _ in range(NOW_MONTHS):
        months.append({"key": (y, m), "label": f"{m}월" if y == today.year else f"{y % 100}년 {m}월", "n": 0, "amount": 0})  # 해가 바뀌는 달은 연도도 (8차 F19)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    by_key = {b["key"]: b for b in months}
    past, undated = {"label": "지난 예정", "n": 0, "amount": 0}, {"label": "날짜 없음", "n": 0, "amount": 0}
    for o in rows:
        d = o.expected_close
        b = undated if d is None else (past if (d.year, d.month) < (today.year, today.month) else by_key.get((d.year, d.month)))
        if b is not None:
            b["n"] += 1
            b["amount"] += o.amount or 0
    top = max([b["amount"] for b in months + [past]] + [1])
    for b in months + [past, undated]:
        b["pct"] = round(100 * b["amount"] / top) if b["amount"] else 0
    touches, first = opps.last_touches(db, rows), []
    for o in rows:  # 한 건은 한 번만: 할 일이 밀렸으면 그것이 먼저다
        why = opps.stale_reasons(o, today, touches.get(o.id))
        if "overdue" in why:
            first.append({"opp": o, "late": True, "days": (today - o.next_step_due).days})
        elif "quiet" in why:
            first.append({"opp": o, "late": False, "days": (today - touches[o.id]).days})
    first.sort(key=lambda r: (not r["late"], -r["days"], r["opp"].id))
    return {"n": len(rows), "amount": sum(o.amount or 0 for o in rows), "stages": stages, "months": months, "past": past, "undated": undated,
            "first": first[:NOW_SHOWN], "first_n": len(first)}


# ---- 그림과 표를 읽어 주는 첫 줄 (모양 규칙 7-6): 서버가 채우는 정해진 글이고 AI 가 아니다 ----

SAY_FROM = 3  # 이보다 적은 건수로는 "가장" 이라고 말하지 않는다


def _top(values) -> int | None:
    """가장 큰 값 하나의 자리. 같은 값이 둘 이상이거나 모두 0 이면 None (말하지 않고 막대도 모두 회청)."""
    values = [v or 0 for v in values]
    best = max(values, default=0)
    return values.index(best) if best > 0 and values.count(best) == 1 else None


def readings(stats: dict, now: dict) -> dict:
    """그림·표마다 {"at": 파란 막대의 자리, "say": 첫 줄 문장}. 값은 화면이 그리는 `stats`·`now` 그대로라 보는 사람의 범위를 따른다.
    건수가 SAY_FROM 보다 적거나 가장 큰 값이 하나가 아니면 둘 다 비운다."""
    from app import money
    from app.korean import josa

    def month(rows, key, n) -> dict:
        at = _top(r[key] for r in rows) if n >= SAY_FROM else None
        return {"at": at, "say": f"{josa(rows[at]['label'], '이/가')} {josa(money.format_amount(rows[at][key]), '으로/로')} 가장 많아요." if at is not None else ""}

    known = [(r, round(r["avg"])) for r in stats["stages"] if r["avg"] is not None]
    at = _top(d for _, d in known)
    slow = known[at] if at is not None and len(known) > 1 and known[at][0]["n"] >= SAY_FROM else None
    why = []
    for key, head in (("won", "이긴"), ("lost", "진")):
        rows = stats["reasons"][key]
        i = _top(n for _, n in rows) if sum(n for _, n in rows) >= SAY_FROM else None
        why.append((i if i is not None and rows[i][0] != NO_REASON else None, head, rows))
    said = [f"{head} 까닭은 {josa(rows[i][0], '이/가')}" for i, head, rows in why if i is not None]
    return {"close": month(now["months"], "amount", sum(b["n"] for b in now["months"])),
            "won": month(stats["months"], "won_amount", stats["tiles"]["won"]),
            "stage": {"at": slow[0]["stage"] if slow else None, "say": f"{slow[0]['name']}에 가장 오래 머물러요. 평균 {slow[1]}일이에요." if slow else ""},
            "reason": {"at": why[0][0], "say": f"{', '.join(said)} 가장 많아요." if said else ""}}
