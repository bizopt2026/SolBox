"""사용자 관리 (관리자 전용)."""
from __future__ import annotations

import hmac
import json
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import backup, dept_inbox, ontology, research, sap_account, scheduler, teams, thingz, transcribe, ui, update
from app.ai import failures
from app.ai.gate import require_ai_on
from app.ai.queue import enqueue
from app import notices
from app.db import get_db
from app.main import job_link, render
from app.labels import ERROR_KINDS, RESEARCH_AREAS, WEEKDAYS
from app.models import AIJob, ResearchRun, ResearchTopic, Team, User
from app.redraw import redraws
from app.research import KEYWORDS_JOB_KIND, Schedule, get_schedule, set_schedule
from app import guards
from app.guards import Once, Rev, form_once, rev_form
from app.knowledge import KnowledgeMirror, get_mirror
from app.routers._common import resync_objects
from app.security import PASSWORD_RULE, hash_password, password_problem, password_version, require_admin, verify_password
from app.system import app_version, describe, folder_size, human_size, run_checks

router = APIRouter(prefix="/admin")

ROLES = ontology.USER_ROLES  # 정의는 ontology
USER_CHANGED = "이 사용자 정보가 다른 곳에서 바뀌었거나 다른 계정으로 바뀌었어요. 저장하지 않았어요. 아래 목록에서 현재 내용을 확인한 뒤 다시 고쳐 주세요."


@redraws
def _page(request: Request, db: Session, error: str | None = None, status_code: int = 200, team_error_id: int | None = None, typed: str = ""):
    role = request.query_params.get("role", "")
    counts = dict(db.execute(select(User.role, func.count()).group_by(User.role)).all())
    stmt = db.query(User).order_by(User.id)
    if role in ROLES:
        stmt = stmt.filter(User.role == role)
    else:
        role = ""
    tabs = ui.seg_tabs(request, "role", list(ROLES.items()), counts, role, total=sum(counts.values()))
    moved = teams.changes(db)
    return render(request, "admin/users.html", team_changes=moved, team_changes_shown=teams.CHANGES_SHOWN, self_changes=teams.recent_self_changes(moved, datetime.now()), status_code=status_code, users=stmt.all(), roles=ROLES, error=error, tabs=tabs, role=role,
                  password_rule=PASSWORD_RULE, teams=teams.ordered(db), team_counts=teams.member_counts(db), team_error_id=team_error_id, typed=typed,
                  team_name_max=teams.NAME_MAX)


@router.get("/users")
def users_page(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return _page(request, db)


@router.post("/users")
def create_user(
    request: Request,
    username: str = Form(""),
    name: str = Form(""),
    password: str = Form(""),
    role: str = Form("user"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
    once: Once = Depends(form_once),
):
    username = username.strip()
    if not username or not password:
        return _page(request, db, "아이디와 비밀번호를 입력해 주세요.", 400)
    if role not in ROLES:
        return _page(request, db, "권한 값이 올바르지 않아요.", 400)
    if db.query(User).filter_by(username=username).first():
        return _page(request, db, "이미 사용 중인 아이디예요.", 400)
    if problem := password_problem(password, username):
        return _page(request, db, problem, 400)
    # 관리자가 정해 준 비밀번호: 이 사용자는 처음 로그인한 뒤 새 비밀번호로 바꿔야 다른 화면을 쓸 수 있다
    db.add(User(username=username, name=name.strip(), password_hash=hash_password(password), role=role, must_change_password=True))
    db.commit()
    return once.done(notices.redirect("/admin/users", "created"))


@router.post("/users/{user_id}")
def update_user(
    user_id: int,
    request: Request,
    name: str = Form(""),
    role: str = Form("user"),
    is_active: str | None = Form(None),
    password: str = Form(""),
    team_id: str = Form(""),
    team_field: str = Form(""),
    view_all_teams: str | None = Form(None),
    scope_field: str = Form(""),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror),
    rev: Rev = Depends(rev_form),
):
    target = db.get(User, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="사용자를 찾을 수 없어요.")
    if guards.check_rev(target, rev) is not None:  # 사용자 줄은 "그래도 저장" 없이 새로 고쳐 다시 고치게 한다
        return _page(request, db, USER_CHANGED, 409)
    if role not in ROLES:
        return _page(request, db, "권한 값이 올바르지 않아요.", 400)
    active = is_active is not None
    if target.id == admin.id and (not active or role != "admin"):
        return _page(request, db, "자기 자신을 비활성화하거나 관리자 권한을 내릴 수 없어요.", 400)
    shown_before = (target.name, target.team_id)  # 영업기회 사본에 보이는 이름·팀
    if team_field:  # 팀 칸이 있는 화면만 (숨은 칸 team_field). 팀 칸이 없는 옛 화면은 팀을 그대로 둔다. 빈 값은 "팀 없음"
        tid, problem = teams.parse_team_id(db, team_id)
        if problem:
            return _page(request, db, f"{target.username}: {problem}", 400)
        target.team_id = tid
    if scope_field:  # "다른 팀 기록 보기" 칸이 있는 화면만 (숨은 칸 scope_field). 옛 화면은 그대로 둔다 (팀 보기 범위: app/visibility.py)
        target.view_all_teams = view_all_teams is not None
    target.name = name.strip()
    target.role = role
    target.is_active = active
    if password:
        if problem := password_problem(password, target.username):
            db.rollback()
            return _page(request, db, f"{target.username}: {problem}", 400)
        target.password_hash = hash_password(password)
        thingz.forget_key(db, target)  # 띵즈 연결은 새 열쇠로 다시 한다
        if target.id == admin.id:  # 내가 내 비밀번호를 정했다: 이 로그인은 그대로, 바꿔야 하는 표시는 달지 않는다
            request.session["pv"] = password_version(target)
        else:  # 정해 준 비밀번호: 이 사용자는 다음 로그인 뒤 바꿔야 한다
            target.must_change_password = True
    shown_changed = (target.name, target.team_id) != shown_before
    db.commit()
    if shown_changed:  # 영업기회 사본의 "담당: 이름 (팀)" 을 다시 쓴다
        resync_objects(db, mirror, teams.owned_opportunities(db, [target.id]))
    return notices.redirect("/admin/users", "saved")


# ---- 팀 (영업 A 단계) ----

TEAM_CHANGED = "이 팀 이름이 다른 곳에서 바뀌었어요. 저장하지 않았어요. 아래에서 지금 이름을 확인한 뒤 다시 고쳐 주세요."


def _team_or_404(db: Session, team_id: int) -> Team:
    team = db.get(Team, team_id)
    if team is None:
        raise HTTPException(status_code=404, detail="팀을 찾을 수 없어요.")
    return team


@router.post("/teams")
def create_team(
    request: Request, name: str = Form(""),
    admin: User = Depends(require_admin), db: Session = Depends(get_db), once: Once = Depends(form_once),
):
    if problem := teams.name_problem(db, name):
        return _page(request, db, problem, 400, typed=name)
    teams.add(db, name)
    db.commit()
    return once.done(notices.redirect("/admin/users", "team_created"))


@router.post("/teams/{team_id}")
def rename_team(
    team_id: int, request: Request, name: str = Form(""),
    admin: User = Depends(require_admin), db: Session = Depends(get_db), rev: Rev = Depends(rev_form),
    mirror: KnowledgeMirror = Depends(get_mirror),
):
    team = _team_or_404(db, team_id)
    if guards.check_rev(team, rev) is not None:  # 사용자 줄처럼 "그래도 저장" 없이 새로 보고 다시 고치게 한다
        return _page(request, db, TEAM_CHANGED, 409)
    if problem := teams.name_problem(db, name, exclude=team):
        return _page(request, db, problem, 400, team_error_id=team.id, typed=name)
    new = teams.clean_name(name)
    if new != team.name:
        team.name = new
        db.commit()
        resync_objects(db, mirror, teams.owned_opportunities(db, [u.id for u in team.members]))  # 사본의 "담당: 이름 (팀)"
    return notices.redirect("/admin/users", "team_saved")


@router.post("/teams/{team_id}/delete")
def delete_team(team_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror)):
    team = _team_or_404(db, team_id)
    member_ids = [u.id for u in team.members]
    teams.remove(db, team)
    db.commit()
    resync_objects(db, mirror, teams.owned_opportunities(db, member_ids))  # 사본의 "담당: 이름 (팀)" 에서 팀이 빠진다
    return notices.redirect("/admin/users", "team_deleted")


def _duration(seconds: float | None) -> str:
    """"1시간 3분" / "2분 5초" / "8초" (끝나지 않았거나 시각이 없으면 빈 글)."""
    if seconds is None or seconds < 0:
        return ""
    s = int(round(seconds))
    h, rest = divmod(s, 3600)
    m, sec = divmod(rest, 60)
    if h:
        return f"{h}시간 {m}분" if m else f"{h}시간"
    if m:
        return f"{m}분 {sec}초" if sec else f"{m}분"
    return f"{sec}초"


def _retry_target(admin: User, job: AIJob, proposals: dict, intakes: dict, reports: dict) -> str | None:
    """실패한 작업을 다시 시도하는 기존 POST 경로 (새 작업 규칙을 만들지 않고 각 화면의 "다시 시도" 와 같은 주소를 쓴다). 지금 그 대상의 현재 작업이 아니면 None."""
    inp = job.input or {}
    pid, iid, rid = inp.get("proposal_id"), inp.get("intake_id"), inp.get("report_id")
    if job.kind == "activity_structure":  # 활동 기록 초안은 요청한 본인만 다시 시도할 수 있다 (메모 내용이 든 작업이라 남의 것은 열지 않는다)
        return f"/activities/draft/{job.id}/retry" if job.requester_id == admin.id else None
    if job.kind == "solution_draft" and isinstance(inp.get("solution_id"), int):
        return f"/solutions/{inp['solution_id']}/draft"
    if job.kind == "proposal_directions" and proposals.get(pid) == job.id:
        return f"/proposals/{pid}/directions"
    if job.kind == "proposal_chat" and proposals.get(pid) == job.id:
        return f"/proposals/{pid}/chat/retry"
    if job.kind == "proposal_outline" and proposals.get(pid) == job.id:
        return f"/proposals/{pid}/outline"
    if job.kind in ("research_area", "research_suggest", "research_question") and reports.get(rid) == job.id:
        return f"/research/reports/{rid}/retry"
    if job.kind == "intake_analyze" and intakes.get(iid) == job.id:
        return f"/intake/{iid}/analyze"
    if job.kind == PING_KIND:
        return "/admin/system/ai-check"
    return None


@router.get("/jobs")
def jobs_page(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    from app.models import Intake, Proposal, ResearchReport

    status = request.query_params.get("status", "")
    kind = request.query_params.get("kind", "")
    counts = dict(db.execute(select(AIJob.status, func.count()).group_by(AIJob.status)).all())  # 구분 탭의 건수: 전체 작업 기준
    stmt = db.query(AIJob).order_by(AIJob.id.desc())
    if status in ontology.JOB_STATUSES:
        stmt = stmt.filter(AIJob.status == status)
    else:
        status = ""
    if kind in ontology.JOB_KINDS:
        stmt = stmt.filter(AIJob.kind == kind)
    else:
        kind = ""
    jobs = stmt.limit(100).all()
    requesters = {u.id: u.name or u.username for u in db.query(User).all()}
    failed = [j for j in jobs if j.status == "failed"]
    ids = lambda key: [j.input.get(key) for j in failed if isinstance((j.input or {}).get(key), int)]  # noqa: E731
    proposals = dict(tuple(r) for r in db.execute(select(Proposal.id, Proposal.active_job_id).where(Proposal.id.in_(ids("proposal_id"))))) if failed else {}
    intakes = dict(tuple(r) for r in db.execute(select(Intake.id, Intake.job_id).where(Intake.id.in_(ids("intake_id"))))) if failed else {}
    reports = dict(tuple(r) for r in db.execute(select(ResearchReport.id, ResearchReport.job_id).where(ResearchReport.id.in_(ids("report_id"))))) if failed else {}
    rows = []
    for j in jobs:
        waited = (j.started_at - j.created_at).total_seconds() if j.started_at and j.created_at else None
        took = (j.finished_at - j.started_at).total_seconds() if j.finished_at and j.started_at else None
        rows.append({"job": j, "wait": _duration(waited), "took": _duration(took),
                     "retry": _retry_target(admin, j, proposals, intakes, reports) if j.status == "failed" else None})
    tabs = ui.seg_tabs(request, "status", list(ontology.JOB_STATUSES.items()), counts, status, total=sum(counts.values()))
    keep = [(k, v) for k, v in request.query_params.multi_items() if k not in ("kind", "page", "notice", "nt", "undo_id", "prev")]
    return render(request, "admin/jobs.html", rows=rows, requesters=requesters, tabs=tabs, status=status, kind=kind, kinds=ontology.JOB_KINDS,
                  keep=keep, total=sum(counts.values()), shown=len(jobs))


NAME_MAX = 100
KEYWORDS_MAX = 500


def _next_run(schedule, settings=None) -> datetime | None:
    """다음 자동 조사 시각 (자동 실행이 꺼져 있거나, 서버 설정 `scheduler_enabled = false`(베타 서버 등)라 예약 작업이 돌지 않으면 None)."""
    if not schedule.enabled or (settings is not None and not settings.scheduler_enabled):
        return None
    return scheduler.latest_slot(schedule, datetime.now()) + timedelta(days=7)


def _keywords_view(db: Session, topics: list[ResearchTopic]) -> dict:
    """"AI 추천 주제·키워드" 카드의 상태: 진행 중인 작업, 마지막 실패, 가장 최근 성공한 추천(분야별)."""
    jobs = db.query(AIJob).filter_by(kind=KEYWORDS_KIND).order_by(AIJob.id.desc()).limit(20).all()
    latest = jobs[0] if jobs else None
    active = latest if latest is not None and latest.status in ontology.JOB_ACTIVE else None
    failed = latest if latest is not None and latest.status == "failed" else None
    done = next((j for j in jobs if j.status == "done"), None)
    groups = {code: [] for code in RESEARCH_AREAS}
    if done is not None:
        try:
            items = json.loads(done.result or "{}").get("suggestions", [])
        except (ValueError, AttributeError):
            items = []
        existing = {t.name.strip().casefold() for t in topics}
        for i, item in enumerate(items if isinstance(items, list) else []):
            if isinstance(item, dict) and item.get("area") in groups:
                groups[item["area"]].append({**item, "index": i, "keywords_text": ", ".join(item.get("keywords") or []),
                                             "exists": str(item.get("name", "")).strip().casefold() in existing})
    failed_text = None
    if failed is not None:
        failed_text = failed.error if failed.error_kind == "bad_output" and failed.error else ERROR_KINDS.get(failed.shown_error_kind, ERROR_KINDS["unknown"])
    return {"active": active, "failed": failed, "failed_text": failed_text, "done": done,
            "groups": groups, "count": sum(len(v) for v in groups.values())}


@redraws
def _research_page(request: Request, db: Session, error: str | None = None, status_code: int = 200, form: dict | None = None):
    topics = db.query(ResearchTopic).order_by(ResearchTopic.id).all()
    groups = research.topic_groups(topics)
    area_counts = {code: sum(1 for g in groups if code in g.areas and g.is_active) for code in RESEARCH_AREAS}
    runs = db.query(ResearchRun).order_by(ResearchRun.id.desc()).limit(5).all()
    return render(
        request,
        "admin/research.html",
        status_code=status_code,
        groups=groups,
        area_counts=area_counts,
        areas=RESEARCH_AREAS,
        weekdays=WEEKDAYS,
        schedule=get_schedule(db),
        next_run=_next_run(get_schedule(db), request.app.state.settings), scheduler_off=not request.app.state.settings.scheduler_enabled,
        runs=runs,
        error=error,
        form=form or {},
        kw=_keywords_view(db, topics),
    )


def _topic_error(name: str, keywords: str, area: str) -> str | None:
    if not name:
        return "주제 이름을 입력해 주세요."
    if len(name) > NAME_MAX:
        return f"주제 이름은 {NAME_MAX}자 이내로 입력해 주세요."
    if len(keywords) > KEYWORDS_MAX:
        return f"키워드는 {KEYWORDS_MAX}자 이내로 입력해 주세요."
    if area not in RESEARCH_AREAS:
        return "분야 값이 올바르지 않아요."
    return None


@router.get("/research")
def research_page(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """`?name=&keywords=&area=` 는 본부 영업기회 테마의 "리서치 키워드에 더하기": "주제 추가" 폼을 미리 채울 뿐 저장하지 않는다 (너무 긴 값은 자르고, 모르는 분야는 시장)."""
    q = request.query_params
    name, keywords = " ".join(q.get("name", "").split())[:NAME_MAX], " ".join(q.get("keywords", "").split())[:KEYWORDS_MAX]
    form = {"name": name, "keywords": keywords, "areas": [q.get("area") if q.get("area") in RESEARCH_AREAS else "market"], "src": ""} if name or keywords else None
    return _research_page(request, db, form=form)


NO_AREA = "분야를 하나 이상 골라 주세요."


@router.post("/research/topics")
def create_topic(
    request: Request,
    name: str = Form(""),
    keywords: str = Form(""),
    area: list[str] = Form(default=[]),
    src: str = Form(""),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
    once: Once = Depends(form_once),
):
    """고른 분야마다 같은 이름·키워드의 주제를 하나씩 한 트랜잭션으로 만든다 (같은 이름이 이미 있어도 막지 않는다: 주제에는 중복 규칙이 없다).
    이름·키워드가 모두 같은 주제가 이미 있으면 새 줄을 겹쳐 만들지 않고 그 주제에 고른 분야를 더하고 사용으로 돌린다 (2026-12-10).
    `src` 는 AI 추천 카드에서 보낸 폼의 추천 번호 (오류일 때 그 폼의 입력을 되돌려 주려는 표시)."""
    name, keywords = name.strip(), keywords.strip()
    src = src.strip() if src.strip().isdigit() else ""
    form = {"name": name, "keywords": keywords, "areas": list(area), "src": src}
    areas = [code for code in RESEARCH_AREAS if code in area]
    if not areas and not any(a not in RESEARCH_AREAS for a in area):
        return _research_page(request, db, NO_AREA, 400, form)
    if any(a not in RESEARCH_AREAS for a in area):
        return _research_page(request, db, "분야 값이 올바르지 않아요.", 400, form)
    error = _topic_error(name, keywords, areas[0])
    if error:
        return _research_page(request, db, error, 400, form)
    key = research.topic_key(name, keywords)
    same = [t for t in db.query(ResearchTopic).order_by(ResearchTopic.id).all() if research.topic_key(t.name, t.keywords) == key]
    merged = [code for code in RESEARCH_AREAS if code in areas or any(t.area == code for t in same)]
    research.save_topic_group(db, same, name, keywords, merged, True, admin.id)
    db.commit()
    return once.done(notices.redirect("/admin/research", "created"))


KEYWORDS_KIND = KEYWORDS_JOB_KIND


@router.post("/research/keywords", dependencies=[Depends(require_admin), Depends(require_ai_on)])
def start_keywords(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """AI 추천 시작. 한 번에 하나만: 진행 중인 작업이 있으면 새로 만들지 않는다."""
    waiting = db.query(AIJob.id).filter(AIJob.kind == KEYWORDS_KIND, AIJob.status.in_(ontology.JOB_ACTIVE)).first()
    if waiting is None:
        enqueue(db, KEYWORDS_KIND, {}, admin.id)
    return notices.redirect("/admin/research", "keywords_started")


@router.get("/research/keywords/status")
def keywords_status(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    topics = db.query(ResearchTopic).order_by(ResearchTopic.id).all()
    return render(request, "admin/_research_keywords.html", areas=RESEARCH_AREAS, form={}, kw=_keywords_view(db, topics))


@router.post("/research/topics/{topic_id}")
def update_topic(
    topic_id: int,
    request: Request,
    name: str = Form(""),
    keywords: str = Form(""),
    area: list[str] = Form(default=[]),
    is_active: str | None = Form(None),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    """주제 한 줄(같은 이름·키워드의 분야별 줄 묶음)을 고친다: 고른 분야마다 한 줄이 남고 고르지 않은 분야의 줄은 지운다.
    `topic_id` 는 묶음 안의 아무 줄 번호 (화면은 가장 먼저 만든 줄)."""
    topic = db.get(ResearchTopic, topic_id)
    if topic is None:
        raise HTTPException(status_code=404, detail="주제를 찾을 수 없어요.")
    name, keywords = name.strip(), keywords.strip()
    if any(a not in RESEARCH_AREAS for a in area):
        return _research_page(request, db, "분야 값이 올바르지 않아요.", 400)
    areas = [code for code in RESEARCH_AREAS if code in area]
    if not areas:
        return _research_page(request, db, NO_AREA + " 조사에서 잠시 빼려면 \"사용\"을 끄세요.", 400)
    error = _topic_error(name, keywords, areas[0])
    if error:
        return _research_page(request, db, error, 400)
    research.save_topic_group(db, research.group_of(db, topic), name, keywords, areas, is_active is not None, admin.id)
    db.commit()
    return notices.redirect("/admin/research", "saved")


@router.post("/research/topics/{topic_id}/delete")
def delete_topic(topic_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """주제 한 줄을 지운다: 같은 이름·키워드의 모든 분야 줄을 함께."""
    topic = db.get(ResearchTopic, topic_id)
    if topic is None:
        raise HTTPException(status_code=404, detail="주제를 찾을 수 없어요.")
    for t in research.group_of(db, topic):
        db.delete(t)
    db.commit()
    return notices.redirect("/admin/research", "deleted")


def _parse_int(text: str, low: int, high: int) -> int | None:
    try:
        value = int(text.strip())
    except ValueError:
        return None
    return value if low <= value <= high else None


@router.post("/research/schedule")
def save_schedule(
    request: Request,
    enabled: str | None = Form(None),
    weekday: str = Form(""),
    hour: str = Form(""),
    minute: str = Form(""),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    day, hh, mm = _parse_int(weekday, 0, 6), _parse_int(hour, 0, 23), _parse_int(minute, 0, 59)
    if day is None or hh is None or mm is None:
        return _research_page(
            request, db, "요일은 0~6, 시는 0~23, 분은 0~59 사이의 숫자로 입력해 주세요.", 400
        )
    set_schedule(db, Schedule(enabled=enabled is not None, weekday=day, hour=hh, minute=mm))
    return notices.redirect("/admin/research", "saved")


PING_KIND = "ai_ping"


def _ping_state(db: Session) -> dict:
    job = db.query(AIJob).filter_by(kind=PING_KIND).order_by(AIJob.id.desc()).first()
    if job is None:
        return {"state": "none"}
    if job.status in ontology.JOB_ACTIVE:
        return {"state": "waiting"}
    if job.status == "done":
        return {"state": "ok", "at": job.finished_at}
    text = ERROR_KINDS.get(job.shown_error_kind, ERROR_KINDS["unknown"])
    if job.error_kind == "bad_output" and job.error:
        text = job.error
    return {"state": "failed", "text": text, "at": job.finished_at}


_CHECK_CACHE: dict = {}
_CHECK_LOCK = threading.Lock()
WEB_CLAUDE_TIMEOUT_S = 5  # 화면(GET)에서 도는 `claude --version` 의 제한: 넘으면 "확인 못 함" (명령줄 `check` 는 30초)


def _check_rows(settings) -> list[dict]:
    """명령줄 `check` 와 같은 점검 항목(`app.system.run_checks`)을 뜻·할 일과 함께. Claude CLI 점검은 느릴 수 있어 1분 동안 결과를 다시 쓴다 (포트는 이 서버가 쓰는 중이라 새로 열어 보지 않는다)."""
    import time

    key = id(settings)
    cached = _CHECK_CACHE.get(key)
    if cached is None or time.monotonic() - cached[0] > 60:
        with _CHECK_LOCK:  # 캐시가 빈 채 동시에 열린 화면들이 점검 명령을 각각 띄우지 않게: 한 요청이 채우는 동안 나머지는 기다렸다가 그 결과를 쓴다
            cached = _CHECK_CACHE.get(key)
            if cached is None or time.monotonic() - cached[0] > 60:
                _CHECK_CACHE[key] = cached = (time.monotonic(), run_checks(lambda: settings, skip_port=True, claude_timeout=WEB_CLAUDE_TIMEOUT_S))
    rows = []
    for name, problem, detail in cached[1]:
        meaning, todo = describe(name)
        rows.append({"name": name, "problem": problem, "detail": detail, "meaning": meaning, "todo": todo,
                     "id": "transcriber" if name == "음성 받아쓰기" else None})
    return rows


def _update_ctx(request: Request) -> dict:
    """'시스템 업데이트' 카드에 보일 것: 돌고 있는 커밋, 마지막 확인(메모리), 마지막 업데이트 기록(app_settings), 한 번만 보일 결과 알림."""
    sf = request.app.state.session_factory
    record = update.read_record(sf)
    notice = update.take_notice(sf)  # 화면을 그리기 전에 한 번 읽고 끈다
    at = None
    if record and record.get("at"):
        try:
            at = datetime.fromisoformat(record["at"])
        except ValueError:
            at = None
    return {"boot": update.boot_commit(), "check": update.last_check(), "record": record, "record_at": at, "notice": notice,
            "running": update.state()["state"] == "running", "supervised": update.is_supervised()}


def _failed_href(request: Request, job: AIJob | None) -> str | None:
    """"최근 AI 오류" 줄에서 그 작업의 화면으로 가는 주소. 후속 질문은 실행 주소가 원래 조사의 그 질문 자리로 보낸다 (`research.run_page`).
    활동 기록 초안은 요청한 사람만 열 수 있어 남의 것이면 링크를 두지 않는다."""
    if job is None or (job.kind in ("activity_structure", "memo_minutes") and job.requester_id != request.state.user.id):
        return None
    return job_link(request.app.state.session_factory, job)


@redraws
def _system_page(request: Request, db: Session, error: str | None = None, status_code: int = 200):
    s = request.app.state.settings
    now = datetime.now()
    schedule = get_schedule(db)
    next_run = _next_run(schedule, s)  # 서버 설정으로 예약 작업이 꺼져 있으면 예정 없음 (베타 점검 4차)
    last_failed = failures.latest_unresolved(db, skip=(PING_KIND,))  # 같은 작업이 나중에 성공했으면 보이지 않는다 (2026-12-30)
    return render(
        request,
        "admin/system.html",
        status_code=status_code,
        version=app_version(),
        data_dir=s.data_dir,
        data_size=human_size(folder_size(s.data_dir)),
        last_backup=backup.latest(s.backup_dir),
        backup_dir=s.backup_dir,
        pending=db.query(AIJob).filter_by(status="pending").count(),
        running=db.query(AIJob).filter_by(status="running").count(),
        schedule=schedule,
        next_run=next_run, scheduler_off=not s.scheduler_enabled,
        last_failed=last_failed, failed_href=_failed_href(request, last_failed),
        failed_text=ERROR_KINDS.get(last_failed.shown_error_kind, ERROR_KINDS["unknown"]) if last_failed else None,
        ping=_ping_state(db),
        checks=_check_rows(s),
        upd=_update_ctx(request),
        fresh_backup=request.query_params.get("notice") == "backup_done",
        error=error,
        sap=sap_account.status(dept_inbox.read_sync_account(dept_inbox.inbox_dir(s))), sap_here=sap_account.on_this_pc(request.scope), sap_csrf=_sap_csrf(request),
    )


@router.get("/system")
def system_page(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return _system_page(request, db)


@router.get("/system/ai-check/status")
def ai_check_status(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return render(request, "admin/_ai_check.html", ping=_ping_state(db))


@router.post("/system/ai-check", dependencies=[Depends(require_admin), Depends(require_ai_on)])
def ai_check(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    waiting = db.query(AIJob.id).filter(AIJob.kind == PING_KIND, AIJob.status.in_(ontology.JOB_ACTIVE)).first()
    if waiting is None:  # 한 번에 하나만 확인한다
        enqueue(db, PING_KIND, {}, admin.id)
    return notices.redirect("/admin/system", "ai_check")


@router.post("/system/ai-error/{job_id}/seen")
def ai_error_seen(job_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """"확인함": 그 실패만 "최근 AI 오류" 줄과 맨 위 "확인할 것"에서 뺀다. 작업 기록은 관리 › AI 작업에 그대로 있다."""
    if not failures.mark_seen(db, job_id):
        raise HTTPException(status_code=404, detail="실패한 작업을 찾을 수 없어요.")
    return notices.redirect("/admin/system", "ai_error_seen")


@router.post("/system/backup")
def manual_backup(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        backup.run_backup(request.app.state.settings)
    except (OSError, ValueError, sqlite3.Error) as e:
        return _system_page(request, db, f"백업하지 못했어요: {e}")
    return notices.redirect("/admin/system", "backup_done")


@router.post("/system/update/check")
def update_check(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """업데이트 확인(읽기만): git fetch 로 새 커밋을 보고 결과를 메모리에 둔다."""
    result = update.run_check(request.app.state.session_factory)
    if result.get("busy"):
        return _system_page(request, db, result["busy"])
    return notices.redirect("/admin/system", "update_checked")


@router.post("/system/update/apply")
def update_apply(request: Request, admin: User = Depends(require_admin), once: Once = Depends(form_once)):
    """지금 업데이트: 백그라운드에서 다시 확인 → 백업 → pull → (pip) → 다시 시작. 두 번 눌러도 한 번만 돈다 (폼 표 + 모듈 잠금)."""
    update.start_apply(request.app, admin.name or admin.username)
    return once.done(RedirectResponse("/admin/system/update/progress", status_code=303))


@router.get("/system/update/progress")
def update_progress(request: Request, admin: User = Depends(require_admin)):
    if update.state()["state"] == "idle":
        return RedirectResponse("/admin/system", status_code=303)
    return render(request, "admin/update_progress.html")


@router.get("/system/update/status")
def update_status(admin: User = Depends(require_admin)):
    st = update.state()
    return JSONResponse({"state": st["state"], "steps": [{"text": t, "status": s} for t, s in st["steps"]], "error": st["error"], "to": st["to"], "from": st["from"]},
                        headers={"Cache-Control": "no-store"})


# ---- SAP 계정 (2026-12-23, app/sap_account.py): Windows 자격 증명 관리자에만 저장 ----

SAP_CSRF_KEY = "sap_csrf"  # 세션에 둔 SAP 계정 폼의 CSRF 토큰


def _sap_csrf(request: Request) -> str:
    token = request.session.get(SAP_CSRF_KEY)
    if not isinstance(token, str) or not token:
        token = request.session[SAP_CSRF_KEY] = secrets.token_urlsafe(32)
    return token


def _sap_change(request: Request, csrf: str, act) -> RedirectResponse:
    """저장·옮기기·지우기 공통: 폼 토큰과 "이 PC 에서 연 화면" 을 본 뒤 한다. 결과는 알림 코드로만 (받은 값은 어디에도 되돌려 그리지 않는다)."""
    expected = request.session.get(SAP_CSRF_KEY)
    if not isinstance(expected, str) or not expected or not hmac.compare_digest(expected.encode(), csrf.encode("utf-8", "replace")):
        raise HTTPException(status_code=403, detail="화면이 오래됐어요. 시스템 화면을 다시 연 뒤 해 주세요.")
    if not sap_account.on_this_pc(request.scope):
        code = "sap_not_here"
    else:
        try:
            code = act()
        except sap_account.SapAccountError as e:
            code = e.code
    return notices.redirect("/admin/system#sap-account", code)


@router.post("/system/sap")
def sap_save(request: Request, sap_user: str = Form(""), sap_password: str = Form(""), csrf: str = Form(""), admin: User = Depends(require_admin)):
    return _sap_change(request, csrf, lambda: sap_account.save(sap_user, sap_password, admin.id))


@router.post("/system/sap/move")
def sap_move(request: Request, csrf: str = Form(""), admin: User = Depends(require_admin)):
    return _sap_change(request, csrf, lambda: sap_account.move_from_file(admin.id))


@router.post("/system/sap/clear")
def sap_clear(request: Request, csrf: str = Form(""), admin: User = Depends(require_admin)):
    return _sap_change(request, csrf, lambda: sap_account.clear(admin.id))


# ---- 삭제 기록 (2026-12-02, app/deletions.py) ----

@router.get("/deletions")
def deletions_page(request: Request, type: str = "", q: str = "", page: str = "1", admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return deletions_view(request, db, type, q, page)


@redraws
def deletions_view(request: Request, db: Session, type: str, q: str, page: str, mine: User | None = None):
    """지운 기록의 흔적: 종류 탭·이름 검색, 최신이 위. 칸 값은 줄마다 접어 둔다. `mine` 이면 그 사람이 지운 것만 (내 정보 › 내가 지운 기록, UX 2026-12-02 F20)."""
    from app.models import DeletionLog
    from app.routers._common import Page, paginate
    from app.search import like_pattern

    stmt = select(DeletionLog)
    if mine is not None:
        stmt = stmt.where(DeletionLog.deleted_by_id == mine.id)
    if q.strip():
        stmt = stmt.where(DeletionLog.name.like(like_pattern(q.strip()), escape="\\"))
    counts = dict(db.execute(stmt.with_only_columns(DeletionLog.target_type, func.count()).group_by(DeletionLog.target_type)).all())
    type_now = type if type in ontology.DELETION_TRACKED else ""
    if type_now:
        stmt = stmt.where(DeletionLog.target_type == type_now)
    tabs = ui.seg_tabs(request, "type", [(c, ontology.TYPES[c].label) for c in ontology.DELETION_TRACKED if counts.get(c)], counts, type_now, sum(counts.values()))
    total = counts.get(type_now, 0) if type_now else sum(counts.values())  # 칸 값 사본이 큰 줄을 모두 읽지 않고 이 쪽만 읽는다
    shape = paginate(range(total), page)
    rows = db.scalars(stmt.order_by(DeletionLog.id.desc()).limit(shape.per_page).offset((shape.page - 1) * shape.per_page)).all()
    pg = Page(items=list(rows), page=shape.page, pages=shape.pages, total=total, per_page=shape.per_page)
    users = {u.id: u.name or u.username for u in db.query(User).all()}
    return render(request, "admin/deletions.html", pg=pg, tabs=tabs, q=q.strip(), type_now=type_now, users=users, mine=mine is not None,
                  base_url="/account/deletions" if mine is not None else "/admin/deletions")

