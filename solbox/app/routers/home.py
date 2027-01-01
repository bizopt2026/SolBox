"""홈 화면: 막 설치한 서버는 파일 올리기 하나와 순서뿐이다. 자료가 있으면 지금 할 일 하나(`do_now`) → 처음 안내(닫기 전까지) → 왼쪽 그다음 할 일(`app/today_work.py`)·만들던 것, 오른쪽 올해 수주·진행 중 → 접힌 "그 밖의 현황"(영업기회 단계·제안·최근 활동·리서치·솔루션 흐름).
질의 수는 기록 수와 무관하다."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Request
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session, selectinload

from app import follow_ups as fu_lib
from app import bid_plans, bids, candidates, goals, labels, money, next_step, notices, ontology, opportunities as opps, research, team_chat, today_work, ui
from app.db import get_db
from app.main import render
from app.models import AIJob, Activity, Customer, CustomerNeed, FollowUp, Intake, IntakeFile, Opportunity, Proposal, ResearchRun, Solution, SolutionFile, User
from app.proposals import candidate_condition
from app.routers._common import proposal_title_of
from app.security import require_user
from app.today_work import upcoming_follow_ups  # noqa: F401  (예전부터 여기서 불러 쓰던 이름)

router = APIRouter()
RECENT_LIMIT = 8  # 왼쪽 열이 오른쪽보다 길어지지 않게 (나머지는 "모두 보기")
OPEN_PROPOSAL_LIMIT = 5
LATEST_INSIGHTS, LATEST_SUGGESTIONS = 5, 3
INTAKE_LINK_LIMIT = 5
INTAKE_ANALYZING_LIMIT = 3
GOAL_METRICS_SHOWN = ("won", "joint", "proposal")  # 성과 한 줄이 쓰는 목표 지표 (세는 법은 `app/goals.py` 그대로)
AI_PROBLEMS = ("not_installed", "auth", "limit", "network")


def today() -> date:
    return date.today()


def stage_flow(db: Session, today: date) -> dict:
    """발굴 흐름: 단계 4개(순서대로)의 솔루션 수, 막대 길이(가장 많은 단계 = 100%), 이번 주(7일) 새로 생겨 지금 그 단계에 있는 수. 보류는 따로. 질의 한 번."""
    since = datetime.combine(today - timedelta(days=7), datetime.min.time())
    rows = db.execute(select(Solution.stage, func.count(), func.coalesce(func.sum(case((Solution.created_at >= since, 1), else_=0)), 0))
                      .group_by(Solution.stage)).all()
    count = {stage: n for stage, n, _ in rows}
    fresh = {stage: int(w) for stage, _, w in rows}
    top = max((count.get(c, 0) for c in ontology.STAGE_FLOW), default=0)
    cells = [{"code": c, "name": ontology.STAGES[c], "count": count.get(c, 0), "week": fresh.get(c, 0),
              "pct": round(100 * count.get(c, 0) / top) if top else 0} for c in ontology.STAGE_FLOW]
    return {"cells": cells, "hold": count.get(ontology.STAGE_HOLD, 0), "total": sum(count.values())}


def opportunity_bars(db: Session) -> dict:
    """영업기회: 진행 중 단계 + 수주의 건수(막대 길이는 가장 많은 단계 = 100%)와 금액 합, 진행 중 합계(건수·금액·금액 없는 건수), 전체. 질의 한 번.
    금액 합은 늘 전체 기준이다 (오늘 할 일 카드의 보기 탭을 따르지 않는다)."""
    rows = db.execute(select(Opportunity.stage, func.count(), func.sum(Opportunity.amount), func.count(Opportunity.amount)).group_by(Opportunity.stage)).all()
    count = {r[0]: r[1] for r in rows}
    amount = {r[0]: r[2] or 0 for r in rows}
    missing = {r[0]: r[1] - r[3] for r in rows}
    codes = (*ontology.OPPORTUNITY_OPEN_STAGES, ontology.OPPORTUNITY_STAGE_WON)
    # 막대 길이는 금액 기준 (금액이 하나도 없으면 건수 기준). 막대 옆에 금액을 쓰므로 길이가 건수면 "금액이 같다"로 읽힌다 (UX 2026-12-02 F7)
    by_amount = any(amount.get(c) for c in codes)
    size = {c: (amount.get(c) or 0) if by_amount else count.get(c, 0) for c in codes}
    top = max(size.values(), default=0)
    moves = opps.week_moves(db, date.today())  # 이번 주(최근 7일) 들어오고 나간 수 (5차 F21)
    bars = [{"code": c, "name": ontology.OPPORTUNITY_STAGES[c], "count": count.get(c, 0), "pct": round(100 * size[c] / top) if top else 0,
             "amount": money.format_amount(amount.get(c) or None), "moves": moves.get(c, {"in": 0, "out": 0})} for c in codes]
    open_codes = ontology.OPPORTUNITY_OPEN_STAGES
    return {"bars": bars, "by_amount": by_amount, "open": sum(count.get(c, 0) for c in open_codes), "total": sum(count.values()),
            "open_amount": money.format_amount(sum(amount.get(c, 0) for c in open_codes) or None), "open_missing": sum(missing.get(c, 0) for c in open_codes)}


def ai_problem(db: Session) -> str | None:
    """가장 최근에 끝난 AI 작업이 환경 문제로 실패했으면 안내문을 돌려준다."""
    job = db.scalars(
        select(AIJob).where(AIJob.finished_at.is_not(None)).order_by(AIJob.finished_at.desc(), AIJob.id.desc()).limit(1)  # 한 줄만 (LIMIT 없이 .first() 는 작업 기록 전체를 읽었다)
    ).first()
    if job and job.status == "failed" and job.error_kind in AI_PROBLEMS:
        return labels.ERROR_KINDS[job.error_kind]
    return None


def open_proposals(db: Session) -> list[Proposal]:
    """아직 제안서를 끝내지 않은 제안 건, 최근 수정순."""
    stmt = select(Proposal).where(Proposal.status != ontology.PROPOSAL_STATUS_DECK).options(selectinload(Proposal.customer))
    return list(db.scalars(stmt.order_by(Proposal.updated_at.desc(), Proposal.id.desc()).limit(OPEN_PROPOSAL_LIMIT)))


def latest_research(db: Session) -> dict | None:
    """가장 최근에 마감된 주간 조사 실행의 시사점(5개)과 발굴 방향 제안(3개). 없으면 None. 질문 리서치 의뢰는 빼고 본다."""
    stmt = select(ResearchRun).where(ResearchRun.status.in_(("done", "partial")), ResearchRun.trigger != research.QUESTION_TRIGGER)  # 주간 조사만
    run = db.scalars(stmt.order_by(ResearchRun.finished_at.desc(), ResearchRun.id.desc()).limit(1)).first()
    if run is None:
        return None
    done = [r for r in run.reports if r.status == "done"]
    insights = [i for r in done if r.kind == "area" for i in r.insights or []]
    insights += [i for r in done if r.kind == "suggest" for i in r.insights or []]
    suggestions = [s for r in done if r.kind == "suggest" for s in r.suggestions or []]
    return {"run": run, "insights": insights[:LATEST_INSIGHTS], "suggestions": suggestions[:LATEST_SUGGESTIONS]}


def intake_summary(db: Session, user: User) -> dict:
    """올리기 묶음 중 확인 대기(최대 5개 목록과 전체 수)와 정리 중(최대 3개 목록과 전체 수). 관리자도 내 것만 (남의 묶음은 올리기 목록에서 본다).
    각 묶음에는 파일 수(`files_n`)를 담는다. 질의 네 번 이하."""
    mine = Intake.created_by_id == user.id
    counts = dict(db.execute(select(Intake.status, func.count()).where(mine, Intake.status.in_(("ready", "analyzing"))).group_by(Intake.status)).all())

    def top(status: str, limit: int) -> list[Intake]:
        if not counts.get(status):
            return []
        return list(db.scalars(select(Intake).where(mine, Intake.status == status).order_by(Intake.id.desc()).limit(limit)))

    ready, analyzing = top("ready", INTAKE_LINK_LIMIT), top("analyzing", INTAKE_ANALYZING_LIMIT)
    ids = [i.id for i in (*ready, *analyzing)]
    files = dict(db.execute(select(IntakeFile.intake_id, func.count()).where(IntakeFile.intake_id.in_(ids)).group_by(IntakeFile.intake_id)).all()) if ids else {}
    for it in (*ready, *analyzing):
        it.files_n = files.get(it.id, 0)
    return {"ready": ready, "ready_count": counts.get("ready", 0), "analyzing": analyzing, "analyzing_count": counts.get("analyzing", 0)}


def recent_activities(db: Session) -> list[dict]:
    """최근 활동 기록 8건 (일자 최신순, 일자 없는 것은 뒤)과 각각의 고객 니즈·후속 조치 수. 질의 세 번."""
    rows = list(db.scalars(select(Activity).order_by(Activity.date.is_(None), Activity.date.desc(), Activity.id.desc()).limit(RECENT_LIMIT)))
    ids = [a.id for a in rows]
    needs = dict(db.execute(select(CustomerNeed.activity_id, func.count()).where(CustomerNeed.activity_id.in_(ids)).group_by(CustomerNeed.activity_id)).all()) if ids else {}
    fus = dict(db.execute(select(FollowUp.activity_id, func.count()).where(FollowUp.activity_id.in_(ids)).group_by(FollowUp.activity_id)).all()) if ids else {}
    return [{"a": a, "needs": needs.get(a.id, 0), "follow_ups": fus.get(a.id, 0)} for a in rows]


def my_work(db: Session, user: User, now: date, ai_n: int | None = None, bids_new: int = 0, plans_noticed: int = 0, called: int = 0) -> list[dict]:
    """홈 "그 밖에 챙길 것" 칩: 오늘 할 일 목록에 없는 것의 건수와 바로 가기. 화면에는 0 이 아닌 칸만 보인다. 후속 조치·챙겨야 할 영업기회는
    오늘 할 일에, 올린 파일의 확인 대기는 이어서 하기에 있으므로 여기 다시 두지 않는다 (2027-01-01). 질의 수는 기록 수와 무관하다 (과제 한 번, AI 제안함, 정렬 판단 한 번)."""
    from app import ai_inbox, alignment
    from app.models import Initiative

    mine = [i for i in db.scalars(select(Initiative).where(Initiative.owner_user_id == user.id, Initiative.status.in_(ontology.INITIATIVE_OPEN)))]
    late = sum(1 for i in mine if i.due and i.due < now)
    off = sum(len(ids) for ids in alignment.misaligned_by(db, ("initiative", "opportunity")).values())
    return [
        {"key": "initiative", "label": "내 열린 과제", "n": len(mine), "sub": f"기한 지남 {late}" if late else "", "href": "/initiatives?who=mine", "tone": "bad" if late else ""},
        {"key": "ai", "label": "반영 대기 AI 제안", "n": ai_inbox.pending_count(db, ai_n), "href": "/ai/inbox", "tone": "brand"},
        {"key": "align", "label": "사업 방향과 안 맞는 기록", "n": off, "href": "/initiatives?align=off", "tone": "warn" if off else ""},
        {"key": "chat", "label": "나를 부른 글", "n": called, "href": "/team-chat", "tone": "brand"},  # 팀 대화 (2026-12-31)
        {"key": "bids", "label": "새 입찰 공고", "n": bids_new, "href": "/bids", "tone": "brand"},  # 목록을 마지막으로 연 뒤 들어온 공고 (2026-12-10)
        {"key": "bid_plans", "label": "관심 발주계획 공고", "n": plans_noticed, "href": "/bid-plans?view=starred", "tone": "brand"},  # 별표한 발주계획이 공고됨 (2026-12-10 2단계)
    ]


def is_fresh_install(db: Session) -> bool:
    """솔루션·활동 기록·고객이 하나도 없으면 막 설치한 상태다 (홈이 "솔박스 시작하기" 카드 하나만 보인다). 질의 한 번."""
    found = [select(m.id).limit(1).scalar_subquery() for m in (Solution, Activity, Customer)]
    return not any(x is not None for x in db.execute(select(*found).execution_options(**candidates.WITH)).one())


def business_results(db: Session, user: User, now: date) -> dict | None:
    """홈 "사업 성과 한 줄": 목표 진척 화면(`/goals`)과 같은 해·같은 계산(`goals.progress`)에서 수주·공동 수주·제안 기획만 뽑는다. 목표가 없으면 None.
    세는 기록은 보는 사람의 범위이고, 그 점은 목표 화면이 말한다."""
    year = goals.default_year(now)
    data = goals.progress(db, year, now, GOAL_METRICS_SHOWN) if year is not None else None
    if data is None:
        return None
    m = {x.code: x for x in data["metrics"]}
    return {"year": year, "won": m.get("won"), "joint": m.get("joint"), "proposal": m.get("proposal"), "why": goals.won_why(m["won"], year, now) if "won" in m else []}


def summary_sentence(late: int, ready: int, called: int = 0, now: int = 0) -> str:
    """제목 줄 한 문장: 실제 숫자로 만들고 0 인 부분은 뺀다. 모두 0 이면 그렇다고 말한다.
    `late` 는 지금 보는 오늘 할 일 가운데 기한이 지난 것(후속 조치·영업기회), `now` 는 그 목록 전체: 밑의 목록과 다른 말을 하지 않게 같은 셈을 쓴다."""
    parts = []
    if late:
        parts.append(f"기한이 지난 일 {late}건")
    elif now:
        parts.append(f"오늘 할 일 {now}건")
    if ready:
        parts.append(f"확인할 파일 {ready}건")
    if called and not parts:
        return f"나를 부른 글이 {called}개 있어요"
    if called:
        parts.append(f"나를 부른 글 {called}개")
    return ", ".join(parts) + ("가 있어요" if parts[-1].endswith("개") else "이 있어요") if parts else "지금 처리할 급한 일은 없어요"


NO_FILE = ("파일 없이 시작하기", "/solutions/new")  # 첫 단계 밑의 작은 링크: 올릴 파일이 없는 사람은 솔루션의 이름과 한 줄 소개부터 적는다 (모양 규칙 7-10 나)
GUIDE_STEPS = (  # 홈 "처음 안내": (이름, 한 줄, 주소). 사업이 이어지는 순서 그대로. 막 설치한 서버는 1번만 할 수 있어 나머지는 흐린 글로 보인다
    ("자료 올리기", "솔루션 소개서를 올리면 AI가 정리해요.", "/intake/new"),
    ("제안 만들기", "고객과 솔루션을 고르면 AI가 제안서를 만들어요.", "/proposals/new"),
    ("영업기회로 관리하기", "다음에 할 일과 날짜를 적어요.", "/opportunities"),
    ("수주로 바꾸기", "수주한 건을 골라 결재일을 적으면 실적에 들어가요.", f"/opportunities?stage={ontology.OPPORTUNITY_FILTER_OPEN}&pick=won"),  # pick=won: 수주할 건을 고르는 목록
)


def guide_steps(db: Session, user: User, fresh: bool = False) -> list[dict]:
    """처음 안내의 네 단계와 이 사람이 끝낸 것: [{"name", "text", "href", "done", "now", "skip"}]. `now` 는 아직 안 한 첫 단계다. 남이 한 일은 세지 않는다. 질의 한 번.
    "자료 올리기" 는 올린 파일이 있을 때만 끝낸 것이다. 정리에 실패한 것은 끝낸 것이 아니다.
    파일 없이 기록이나 솔루션부터 만든 사람에게는 끝냈다고 하지 않고(`skip`) 다음 단계를 권한다. 수주로 바꿨는데 결재일이 없으면 마지막 단계는 그 건의 "결재일 적기"다. 제안할 솔루션이 하나도 없으면 둘째 단계는 "솔루션 만들기"다 (2027-01-01)."""
    def mine(model, *more):
        who = (model.created_by_id == user.id) | (model.owner_user_id == user.id) if model is Opportunity else model.created_by_id == user.id
        return select(model.id).where(who, *more).limit(1).scalar_subquery()

    row = db.execute(select(mine(Activity), mine(Solution), mine(Intake, Intake.status.not_in(("discarded", "failed"))), mine(SolutionFile), mine(Proposal), mine(Opportunity),
                            mine(Opportunity, Opportunity.stage == ontology.OPPORTUNITY_STAGE_WON, Opportunity.won_approved_on.is_not(None)),
                            mine(Intake, Intake.status == "failed"), mine(Opportunity, Opportunity.stage == ontology.OPPORTUNITY_STAGE_WON, Opportunity.won_approved_on.is_(None)),
                            select(Solution.id).where(candidate_condition(())).limit(1).scalar_subquery())).one()
    *row, failed, undated, offer = row
    started, done = any(x is not None for x in row[:2]), [any(x is not None for x in row[2:4]), *(x is not None for x in row[4:])]
    steps = list(GUIDE_STEPS)
    if failed is not None:
        steps[0] = (steps[0][0], "지난번 파일은 정리하지 못했어요. 다시 올려 주세요.", steps[0][2])
    if offer is None and not done[1] and not fresh:  # 막 설치한 서버는 그대로: 올린 자료에서 솔루션이 나온다
        steps[1] = ("솔루션 만들기", "이름과 한 줄 소개를 적으면 제안을 만들 수 있어요.", "/solutions/new")
    if undated is not None:
        steps[3] = ("결재일 적기", "결재일을 적어야 올해 수주에 들어가요.", f"/opportunities/{undated}?do=win#next-step")
    now = next((i for i, d in enumerate(done) if not d and not (i == 0 and started)), None)
    return [{"name": name, "text": text, "href": href, "done": done[i], "now": i == now, "skip": i == 0 and started and not done[0]} for i, (name, text, href) in enumerate(steps)]


def do_now(todo: dict, date_line: str, fresh: bool, sent=None, sent_ready: bool = False, step: dict | None = None) -> dict:
    """홈 맨 위 "지금 할 일" 하나: {"when", "late", "text", "href", "more", "note", "primary", "second"} (`_donow.html`). 화면의 파란 버튼은 여기 하나다.
    첫날(자료 없음) → 오늘 할 일의 첫 줄 → 처음 안내가 열려 있으면 그 안내의 지금 단계(`step`: 곧 할 일이나 남의 일이 있어도) → 다 했으면 활동 기록 쓰기. 영업기회의 글과 버튼, 때와 할 일을 나누는 법(`NextStep.when`·`parts`)은 상세의 띠와 같다."""
    write = {"label": "활동 기록 쓰기", "href": "/activities/new", "key": "w"}
    if fresh and sent is not None:
        words = ("올린 파일의 AI 초안을 확인해 주세요", "저장하면 솔루션과 고객이 만들어져요", "AI 초안 확인하기") if sent_ready else ("AI가 올린 파일을 정리하고 있어요", "끝나면 AI 초안을 확인하고 저장해요", "정리하는 모습 보기")
        return {"when": "처음 오셨네요", "late": False, "text": words[0], "href": "", "note": words[1], "primary": {"label": words[2], "href": f"/intake/{sent.id}"}, "second": None}
    if fresh:
        return {"when": "처음 오셨네요", "late": False, "text": "가진 파일부터 올려 주세요", "href": "", "note": "제안서나 소개 자료를 올리면 AI가 솔루션과 고객을 찾아 적어 드려요",
                "primary": {"label": "파일 올리기", "href": "/intake/new"}, "second": {"label": "활동 기록 쓰기", "href": "/activities/new"}}
    if not todo["today"]:
        soon = todo["soon"][0] if todo["soon"] else None
        what = (soon["fu"]["task"] if soon["type"] == "follow_up" else soon["title"]) if soon else ""
        others = todo["counts"]["all"] - todo["counts"]["mine"]
        if step is not None:  # 안내가 열려 있으면 파란 버튼은 안내의 지금 단계다: 한 단계를 끝낸 뒤에도, 남의 자료가 이미 있는 서버에 처음 온 사람에게도
            return {"when": date_line, "late": False, "text": f"다음은 {step['name']}예요", "href": "", "note": step["text"], "primary": {"label": step["name"], "href": step["href"]},
                    "second": {"label": "전체 할 일 보기", "href": "/?opp=all"} if others else None}
        note = f"다음은 {soon['due'].text} \"{what}\"" if soon else "담당에 내 이름을 적으면 여기에 모여요" if others or todo["others_soon"] else "만난 고객이 있으면 기록해요"
        second = {"label": "전체 할 일 보기", "href": "/?opp=all"} if others else None
        return {"when": date_line, "late": False, "text": "오늘 할 일을 다 했어요" if not others else "내가 할 일은 없어요", "href": "", "note": note, "primary": write, "second": second}
    r = todo["today"][0]
    days = -(r["day"] - today()).days if r["day"] else 0
    late = r["group"] == today_work.LATE
    ago = f"{days}일 지났어요"
    what = "" if r["type"] == "follow_up" else "결정될 날이 " if r["past"] == "close" else "적어 둔 날짜가 " if r["code"] == "no_next" and r["past"] else ""  # 적어 둔 할 일이 큰 글이면 무엇이 지났는지 이미 안다
    when = what + ago if late else f"{date_line} · 오늘까지" if r["day"] else date_line
    out = {"when": when, "late": late, "note": r["source"] + (f" · {r['passed']}" if r["type"] != "follow_up" and not late and r["passed"] else ""), "second": None}
    if r["type"] == "follow_up":
        f = r["fu"]
        return {**out, "text": f["task"], "href": f"/activities/{f['activity'].id}", "primary": {"label": "끝냈어요", "post": f"/follow-ups/{f['id']}/toggle", "fields": (("done", "1"),), "toggle": True, "aria": f"끝냈어요: {f['task'][:60]}"}}
    o, act, step = r["opp"], r["act"], r["step"]
    if step is not None and act is step.primary:  # 띠의 말 그대로: 위 작은 글은 때, 큰 글은 할 일, 나머지는 밑에
        big, rest = step.parts
        said = step.when.removeprefix("다음 할 일").removeprefix(" · ")
        out |= {"text": big, "more": rest, "when": when if late and said != when else said if late else " · ".join(x for x in (date_line, said) if x)}
    else:
        out["text"] = r["title"]
    first = {"label": act.label, "href": act.href, "aria": f"{act.label}: {o.name[:60]}"}
    if act.post:
        first |= {"post": act.post, "fields": (*act.fields, ("seen", o.stage))}
    second = {"label": r["second"].label, "href": r["second"].href, "aria": f"{r['second'].label}: {o.name[:60]}"} if r["second"] else None
    return {**out, "href": f"/opportunities/{o.id}", "primary": first, "second": second}


def todo_view(fu: str, opp: str) -> str:
    """주소 -> 오늘 할 일의 보기. 그냥 `/` 와 예전 주소 `?fu=mine` 은 내 할 일, `?opp=team` 은 우리 팀, `?opp=all` 은 전체다."""
    return opp if opp in ("team", "all") and fu != "mine" else "mine"


@router.get("/")
def home(request: Request, fu_toggled: str = "", fu: str = "", opp: str = "", rows: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)):
    from app.activity_rows import owner_matches_name

    now = today()
    every = rows == "all" or todo_view(fu, opp) != "mine"  # 모두 보기: 보기 고르기·담당 받기·곧 할 일까지. 그냥 홈은 맨 위 하나와 다섯 줄
    todo = today_work.build(db, user, now, todo_view(fu, opp), every_row=every)
    view = todo["view"]
    todo_tabs = [ui.SegTab("mine", "내 할 일", todo["counts"]["mine"], "/?rows=all", view == "mine", keep=True)]
    if todo["has_team"]:
        todo_tabs.append(ui.SegTab("team", "우리 팀", todo["counts"]["team"], "/?opp=team", view == "team"))
    todo_tabs.append(ui.SegTab("all", "전체", todo["counts"]["all"], "/?opp=all", view == "all", keep=True))
    intake = intake_summary(db, user)
    flow, bars = stage_flow(db, now), opportunity_bars(db)
    # 담당이 비었거나, 담당 글은 내 이름인데 계정과 이어지지 않은 줄. "내 할 일" 탭에서만 무엇인지 보여 주고 한 번에 받는다 (2027-01-01)
    take = [f for f in todo["unlinked"] if not (f["owner"] or "").strip() or owner_matches_name(f["owner"], user.name or user.username)] if view == "mine" else []
    work = my_work(db, user, now, todo["ai_n"], bids_new := bids.new_count(db, user), bid_plans.noticed_count(db, user), called := team_chat.called_count(db, user))
    fresh_install, mine, opened, settings = is_fresh_install(db), today_work.my_proposals(db, user, skip=today_work.said_proposals(todo)), open_proposals(db), request.app.state.settings
    guide = guide_steps(db, user, fresh_install) if fresh_install or user.guide_closed_at is None else None
    if guide and not fresh_install and all(s["done"] for s in guide):  # 네 단계를 다 해 본 사람에게는 안내가 더 할 말이 없다
        guide = None
    sent = next(iter(intake["ready"] + intake["analyzing"]), None) if fresh_install else None  # 이미 올린 파일이 있으면 그 정리안으로
    return render(
        request, "home.html", every=every and not fresh_install, sent=sent, now_do=do_now(todo, ui.today_line(now), fresh_install, sent, bool(intake["ready"]), None if fu_toggled else next((s for s in guide or [] if s["now"]), None)), next_rows=today_work.next_rows(todo),
        today=now, date_line=ui.today_line(now), summary=summary_sentence(todo["late_n"], intake["ready_count"], called, todo["today_n"]), fresh_install=fresh_install,
        guide=guide, no_file=NO_FILE,
        results=business_results(db, user, now), money=money, todo=todo, todo_tabs=todo_tabs, soon_days=today_work.SOON_DAYS,
        take=take, intake=intake, my_proposals=mine, my_next=next_step.for_proposals(db, user, mine, settings.decks_dir, ai_off=not settings.ai_worker_enabled) if mine else {},
        recent=recent_activities(db), flow=flow, opp=bars, research=latest_research(db), proposals=opened, title_of=proposal_title_of(db, user, [*mine, *opened]), ai_problem=ai_problem(db),
        taken_undo=fu_lib.taken_undo(request, db, user), cont_max=today_work.CONTINUE_SHOWN,
        toggled=fu_lib.toggled_notice(db, fu_toggled, bool(request.query_params.get(fu_lib.UNDO_PARAM)), user) if fu_toggled else None,
        work=[w for w in work if w["n"]],
        nav_called_count=lambda: called,
        nav_ready_count=lambda: intake["ready_count"],
        nav_bids_count=lambda: bids_new,  # 메뉴 숫자도 같은 값 (질의 한 번)
    )


@router.post("/home/guide/close")
def close_guide(user: User = Depends(require_user), db: Session = Depends(get_db)):
    """홈 "처음 안내" 닫기: 누른 사람에게만 다시 보이지 않는다. 두 번 눌러도 처음 닫은 때가 남는다."""
    if user.guide_closed_at is None:
        user.guide_closed_at = datetime.now()
        db.commit()
    return notices.redirect("/", "guide_closed")


@router.get("/ui/top-status")
def top_status(request: Request, user: User = Depends(require_user)):
    """위쪽 줄의 "AI 작업" 조각 (`_top_status.html`)과 메뉴 맨 아래의 AI 상태 두 자리(`_ai_status.html`, 함께 바꾼다): 작업이 진행 중일 때 화면이 15초마다 다시 받는다."""
    return render(request, "_top_status.html", user=user, poll=True)

