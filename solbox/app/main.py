"""FastAPI 앱 생성."""
from __future__ import annotations

import asyncio
import functools
import logging
import threading
import time
from contextlib import asynccontextmanager
from http import HTTPStatus
from datetime import date, datetime, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from jinja2 import pass_context
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy import case, func, or_, select
from sqlalchemy.exc import IntegrityError, InvalidRequestError, OperationalError
from sqlalchemy.orm.exc import StaleDataError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.sessions import SessionMiddleware

from app.ai.gate import AIOff
from app import candidates as candidate_rules, guards, job_progress as _job_progress, job_tray, labels, leftovers, materials, models, money, notices, ontology, redraw, scheduler, security, ui, visibility  # noqa: F401  (모델을 메타데이터에 등록, guards 는 flush 처리기를 단다)
from sqlalchemy.orm import object_session
from app.ai.queue import fail_stale_running, jobs_ahead, start_workers, stop_workers
from app.ai.runner import ClaudeRunner
from app.config import Settings
from app import our_name, past_proposals
from app.db import Base, make_engine, make_session_factory
from app.knowledge import KnowledgeMirror, rebuild_if_stale
from app.models import AIJob, Intake, Team
from app.intake import recover as recover_intakes
from app.intake import recover_applying
from app.research import recover_runs
from app.migrate import run_startup_migrations
from app.security import MustChangePassword, LoginRequired

APP_DIR = Path(__file__).resolve().parent
LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_BACKUPS = 5


def _open_log_file(settings: Settings) -> tuple[logging.Logger, RotatingFileHandler, int]:
    """앱·대기열·스케줄러 로그(`app.*`)를 data_dir/logs/app.log 에 쓰는 처리기를 붙인다."""
    log_dir = settings.data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        log_dir / "app.log", maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger = logging.getLogger("app")
    previous_level = logger.level
    logger.addHandler(handler)
    if logger.getEffectiveLevel() > logging.INFO:
        logger.setLevel(logging.INFO)
    return logger, handler, previous_level


def _is_client_reset_noise(context: dict) -> bool:
    """브라우저가 먼저 끊은 연결을 닫다가 Windows 의 asyncio(Proactor)가 내는 `ConnectionResetError` 인가.

    탭 닫기·새로고침마다 생기는 무해한 오류(WinError 10054)로, 요청 처리와 서버에는 영향이 없다.
    연결을 닫는 콜백(`_call_connection_lost`)에서 난 연결 끊김만 고른다: 다른 곳의 오류는 그대로 둔다.
    """
    exc = context.get("exception")
    if not isinstance(exc, (ConnectionResetError, ConnectionAbortedError)):
        return False
    where = f"{context.get('message', '')} {context.get('handle', '')!r}"
    return "_call_connection_lost" in where


def _quiet_client_resets(loop: asyncio.AbstractEventLoop):
    """이벤트 루프의 예외 처리기를 감싸 연결 끊김 소음만 버린다. 원래 처리기를 돌려준다 (끝날 때 되돌린다)."""
    previous = loop.get_exception_handler()

    def handler(lp: asyncio.AbstractEventLoop, context: dict) -> None:
        if _is_client_reset_noise(context):
            return
        if previous is not None:
            previous(lp, context)
        else:
            lp.default_exception_handler(context)

    loop.set_exception_handler(handler)
    return previous


def _intake_ready_count(session_factory, user) -> int:
    """메뉴의 "올리기" 배지: 내 묶음 중 확인 대기 수. 요청 세션과 따로 짧은 세션을 열어 COUNT 하나만 세고 닫는다.
    로그인 화면(사용자 없음)이거나 어떤 이유로든 읽지 못하면 0 (배지 때문에 화면이 깨지면 안 된다)."""
    if user is None:
        return 0
    try:
        with session_factory() as db:
            return db.scalar(select(func.count()).select_from(Intake).where(Intake.status == "ready", Intake.created_by_id == user.id)) or 0
    except Exception:  # noqa: BLE001
        return 0


def _team_name(session_factory, user) -> str:
    """사이드 메뉴 로고 밑의 글: 내 팀 이름 (2027-01-01). 팀이 없거나 읽지 못하면 빈 글이라 제품 설명이 보인다. 오류 화면에서는 요청의 세션이 이미 닫혀 있어 따로 읽는다."""
    if user is None:
        return ""
    try:
        if user.team_id is None:
            return ""
        with session_factory() as db:
            return db.scalar(select(Team.name).where(Team.id == user.team_id)) or ""
    except Exception:  # noqa: BLE001
        return ""


def _chat_called_count(session_factory, user) -> int:
    """받은 함 배지에 더하는 수: 팀 대화에서 나를 부른 새 글. 못 읽으면 0."""
    if user is None:
        return 0
    try:
        from app import team_chat

        with session_factory() as db:
            return team_chat.called_count(db, user)
    except Exception:  # noqa: BLE001
        return 0


def _ops_warnings(app, user) -> list:
    """관리자 운영 경고 줄 (app/ops_warnings.py). 관리자가 아니거나 못 읽으면 빈 목록."""
    if user is None or user.role != "admin":
        return []
    try:
        from app import ops_warnings

        with app.state.session_factory() as db:
            return ops_warnings.collect(db, app.state.settings, datetime.now())
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).exception("운영 경고 줄을 만들지 못함")
        return []


def _bids_new_count(session_factory, user) -> int:
    """메뉴의 "입찰 공고" 배지: 그 사람이 목록을 마지막으로 연 뒤 들어온 공고 수. 못 읽으면 0."""
    if user is None:
        return 0
    try:
        from app import bids

        with session_factory() as db:
            return bids.new_count(db, user)
    except Exception:  # noqa: BLE001
        return 0


AI_HARD_PROBLEMS = ("not_installed", "auth")  # CLI 가 없거나 로그인이 안 됨: 이때만 "사용 불가" (한도·네트워크·시간 초과·형식은 그 작업의 실패일 뿐이다)


def _ai_status_data(session_factory, settings) -> dict:
    """상단 줄의 AI 상태: {"state": "ok"|"busy"|"warn"|"down"|"off", "text"}. 작은 조회 두 번 (대기·실행 수, 마지막으로 끝난 작업).
    꺼짐(처리기 꺼짐) → 사용 불가(CLI 없음·로그인 안 됨) → 작업 중 → 마지막 작업 실패(주의 색, 성공하는 작업이 나올 때까지) → 사용 가능."""
    if not settings.ai_worker_enabled:
        return {"state": "off", "text": labels.AI_OFF_STATUS}
    with session_factory() as db:
        counts = dict(db.execute(select(AIJob.status, func.count()).where(AIJob.status.in_(("pending", "running"))).group_by(AIJob.status)).all())
        last = db.scalars(select(AIJob).where(AIJob.finished_at.is_not(None)).order_by(AIJob.finished_at.desc(), AIJob.id.desc()).limit(1)).first()
    failed = last if last is not None and last.status == "failed" else None
    pending, running = counts.get("pending", 0), counts.get("running", 0)
    if failed is not None and failed.error_kind in AI_HARD_PROBLEMS:
        return {"state": "down", "text": "AI 사용 불가"}
    if running:
        return {"state": "busy", "text": f"AI 작업 중 {running}" + (f" · 대기 {pending}" if pending else ""), "active": pending + running}
    if failed is not None:
        return {"state": "warn", "text": f"마지막 AI 작업 실패 ({labels.JOB_KINDS.get(failed.kind, 'AI 작업')})"}
    return {"state": "ok", "text": f"AI 사용 가능 · 대기 {pending}"}


def _ai_status(session_factory, settings, user) -> dict | None:
    """로그인하지 않았거나 어떤 이유로든 읽지 못하면 None (상태 표시 때문에 화면이 깨지면 안 된다)."""
    if user is None:
        return None
    try:
        return _ai_status_data(session_factory, settings)
    except Exception:  # noqa: BLE001
        return None


TRAY_HOURS, TRAY_LIMIT = 24, 6


def job_link(session_factory, job) -> str | None:
    """작업이 다루는 화면 (위쪽 줄의 "AI 작업" 목록에서 누르면 갈 곳). 모르면 None."""
    inp = job.input or {}
    if job.kind.startswith("research_"):  # 리서치 작업의 report_id 는 리서치 보고서 번호다 (업무 보고가 아니다, 베타 점검 2026-11-27)
        from app.models import ResearchReport

        if isinstance(inp.get("report_id"), int):
            with session_factory() as db:
                rr = db.get(ResearchReport, inp["report_id"])
                if rr is not None:
                    return f"/research/runs/{rr.run_id}"
        return "/research"
    for key, url in (("proposal_id", "/proposals/{}"), ("report_id", "/reports/{}"), ("intake_id", "/intake/{}"),
                     ("opportunity_id", "/opportunities/{}"), ("solution_id", "/solutions/{}")):
        if isinstance(inp.get(key), int):
            return url.format(inp[key])
    if inp.get("target_type") in ontology.TYPES and isinstance(inp.get("target_id"), int):
        return ontology.TYPES[inp["target_type"]].url(inp["target_id"])
    if isinstance(inp.get("thread_id"), int):
        from app.models import AIThread

        with session_factory() as db:
            t = db.get(AIThread, inp["thread_id"])
            if t is not None and t.target_type in ontology.COWORK_TARGETS:
                from app import cowork

                return cowork.thread_home(t)
    if job.kind == "dept_opp_upsell" and isinstance(inp.get("ids"), list) and inp["ids"]:
        ids = inp["ids"]
        return f"/dept-opportunities/{ids[0]}" if len(ids) == 1 and isinstance(ids[0], int) else "/dept-opportunities/list?ai=1"
    if job.kind == "dept_opp_briefing" and isinstance(inp.get("import_id"), int):
        return f"/dept-opportunities?imp={inp['import_id']}"
    if job.kind == "dept_opp_themes" and isinstance(inp.get("run_id"), int):
        return f"/dept-opportunities/themes?run={inp['run_id']}"
    if job.kind == "memo_minutes":  # 받은 메모 회의록: 저장됐으면 그 기록, 아니면 받은 메모의 그 줄 (본인만 보는 화면이다)
        from app.models import Memo

        with session_factory() as db:
            memo = db.get(Memo, inp["memo_id"]) if isinstance(inp.get("memo_id"), int) else None
            if memo is None:
                return "/memos"
            return f"/activities/{memo.activity_id}" if memo.activity_id is not None else f"/memos#memo-{memo.id}"
    if job.kind == "activity_structure" or job.kind.startswith("activity"):
        return f"/activities/draft/{job.id}"
    return None


def _dept_search_view(db, solution) -> dict:
    """솔루션 상세 "AI가 찾은 본부 건" 카드의 재료: 그 솔루션의 초안들(건·항목)과 진행 중인 역방향 작업·대기 순서."""
    from app import dept_opps, money
    from app.ai.queue import queue_position

    job = dept_opps.reverse_job(db, solution.id)
    return {"drafts": dept_opps.drafts_for_solution(db, solution.id), "job": job, "position": queue_position(db, job) if job else 0, "money": money}


def _my_jobs(session_factory, user) -> list[dict]:
    """내가 시작한 최근 AI 작업 (24시간, 6개): 진행 중·대기가 먼저, 그다음 방금 끝난 것 (UX 개선 2026-11-26). 읽지 못하면 빈 목록.

    왼쪽 메뉴 숫자 = 내가 확인할 것, 위쪽 숫자 = 지금 AI 가 하는 것 (2026-12-23 사용자 "동일 내용으로 알림이 옴 … 정리해줘").
    그래서 끝난 올린 파일 정리는 빼고 받은 함(확인 대기 배지)에만 보인다. 정리가 실패해 묶음이 지금도 실패로 남아 있으면 여기에 "실패" 로 남긴다
    (받은 함 배지에는 실패가 없다. 다시 정리했거나 버린 묶음의 옛 실패는 빠진다)."""
    if user is None:
        return []
    try:
        since = datetime.now() - timedelta(hours=TRAY_HOURS)
        with session_factory() as db:
            active = AIJob.status.in_(ontology.JOB_ACTIVE)
            intake_failed = select(Intake.id).where(Intake.job_id == AIJob.id, Intake.status == "failed").exists()
            rows = db.scalars(select(AIJob).where(AIJob.requester_id == user.id, AIJob.created_at >= since,
                                                  or_(AIJob.kind != "intake_analyze", active, intake_failed))
                              .order_by(case((active, 0), else_=1), AIJob.id.desc()).limit(TRAY_LIMIT)).all()
            # 음성을 받아쓰지 못한 정리는 작업이 "완료" 로 끝나고 묶음만 실패다: 끝난 채 여기 남은 정리는 모두 실패로 적는다
            visibility.scope_reads(db, user)  # 대상 이름은 볼 수 있는 기록만 (app/job_tray.py)
            names, current = job_tray.names(db, user, rows), job_tray.current_jobs(db, [j for j in rows if j.status == ontology.JOB_FAILED or j.kind == "intake_analyze"])
            jobs = [{"id": j.id, "text": job_tray.text(j, names.get(j.id)), "finished_at": j.finished_at, "job": j, "hidden": j.id in names and names[j.id] is None,
                     "status": ontology.JOB_FAILED if j.kind == "intake_analyze" and j.status not in ontology.JOB_ACTIVE else j.status} for j in rows]
            for j in jobs:
                j["again"] = job_tray.again(user, j["job"], current) if j["status"] == ontology.JOB_FAILED and not j["hidden"] else None
        for j in jobs:
            href = job_link(session_factory, j.pop("job"))
            if j.pop("hidden") and href != "/research":  # 볼 수 없거나 지워진 기록으로는 보내지 않는다
                href = None
            if href:  # "?from=tray" 를 붙인다: 화면의 링크 수를 세는 곳(목록·연결 카드)과 섞이지 않게 (조각 `#…` 앞에)
                base, _, frag = href.partition("#")
                href = base + ("&" if "?" in base else "?") + "from=tray" + (f"#{frag}" if frag else "")
            j["href"] = href
        jobs.sort(key=lambda j: (j["status"] not in ontology.JOB_ACTIVE, -j["id"]))
        return jobs
    except Exception:  # noqa: BLE001  (위쪽 줄 때문에 화면이 깨지면 안 된다)
        return []


def ai_gate(status: dict | None, user=None) -> dict | None:
    """AI를 쓰는 동작 곁 안내용: 상단 줄과 같은 상태(`_ai_status`)에 더한 것. 읽지 못했으면 None.
    `blocked`: 처리기가 꺼진 "off" 일 때만 참 (버튼을 막는다). "down"(지난 AI 작업이 설치·로그인 문제로 실패)은 막지 않는다:
    성공하는 작업이 하나 나오면 저절로 풀리므로 다시 눌러 볼 수 있어야 한다. `down` 일 때 안내만 보인다.
    `reason`, `upload`: 안내 글(ontology). `admin`: 관리자면 안내에 "AI 연결 확인" 링크를 건다."""
    if status is None:
        return None
    state = status.get("state")
    admin = getattr(user, "role", "") == "admin"
    reason = ontology.AI_BLOCK_REASON_ADMIN_OFF_SHORT if admin and state == "off" else ontology.AI_BLOCK_REASONS.get(state, "")
    return {**status, "blocked": state == "off", "down": state == "down",
            "reason": reason, "upload": ontology.AI_BLOCK_UPLOAD.get(state, ""),
            "admin": getattr(user, "role", "") == "admin"}


GENERIC_AHEAD_AFTER_S = 5  # 이만큼 기다리게 되면 일반 대기 안내에도 앞선 작업을 적는다


def _queue_ahead(session_factory, job, min_wait_s: float = 0) -> dict:
    """대기 안내용: 대기 중인 `job` 앞에 무엇이 있는지 {"count", "lines"}. 기다린 지 `min_wait_s` 초가 안 됐으면 비어 있다."""
    empty = {"count": 0, "lines": []}
    if job is None or job.status != "pending":
        return empty
    if min_wait_s and (datetime.now() - job.created_at).total_seconds() < min_wait_s:
        return empty
    with session_factory() as db:
        ahead = jobs_ahead(db, job)
    return {"count": len(ahead), "lines": labels.ahead_lines(ahead)} if ahead else empty


def render(request: Request, template: str, status_code: int = 200, **ctx) -> HTMLResponse:
    """템플릿을 그린다. `user`, `labels` 는 항상 넣어 준다."""
    redraw.check(request, template, ctx)
    ctx.setdefault("user", getattr(request.state, "user", None))
    ctx.setdefault("labels", labels)
    ctx.setdefault("queue_ahead", functools.partial(_queue_ahead, request.app.state.session_factory))
    ctx.setdefault("nav_ready_count", functools.partial(_intake_ready_count, request.app.state.session_factory, ctx["user"]))
    ctx.setdefault("nav_team_name", functools.partial(_team_name, request.app.state.session_factory, ctx["user"]))
    ctx.setdefault("nav_called_count", functools.partial(_chat_called_count, request.app.state.session_factory, ctx["user"]))
    ctx.setdefault("nav_bids_count", functools.partial(_bids_new_count, request.app.state.session_factory, ctx["user"]))
    ctx.setdefault("ops_warnings", functools.partial(_ops_warnings, request.app, ctx["user"]))
    ctx.setdefault("ai_off", not request.app.state.settings.ai_worker_enabled)  # 대기 작업이 시작되지 않는다: 화면은 계속 다시 불러오지 않는다
    if request.method == "GET" and status_code < 400:
        ctx.setdefault("flash", notices.from_request(request))  # 결과 알림 (app/notices.py): 맨 위 한 줄
    ai_cache: dict = {}

    def cached_ai_status():
        """상단 줄과 동작 곁 안내가 한 번만 조회하도록 요청마다 한 번 저장한다."""
        if "v" not in ai_cache:
            ai_cache["v"] = _ai_status(request.app.state.session_factory, request.app.state.settings, ctx["user"])
        return ai_cache["v"]

    ctx.setdefault("ai_status", cached_ai_status)
    ctx.setdefault("ai_gate", lambda: ai_gate(cached_ai_status(), ctx["user"]))
    ctx.setdefault("my_jobs", lambda: _my_jobs(request.app.state.session_factory, ctx["user"]))
    ctx.setdefault("can_delete_thread", lambda t: ctx["user"] is not None and security.can_delete(ctx["user"], t))  # AI 동료 대화 지우기  # 템플릿: {% set aig = ai_gate() %}, 매크로 ai_note(aig)
    return request.app.state.templates.TemplateResponse(request, template, ctx, status_code=status_code)


def _same_screen(request: Request) -> str:
    """AI를 시작하지 못하고 돌려보낼 "같은 화면": 보낸 화면(Referer)의 경로, 없거나 다른 서버면 홈."""
    ref = request.headers.get("referer", "")
    parts = urlsplit(ref)
    if ref and parts.netloc == request.url.netloc and parts.path.startswith("/") and not parts.path.startswith("//"):
        return urlunsplit(("", "", parts.path, parts.query, parts.fragment))
    return "/"


def _ai_off_handler(request: Request, exc: AIOff) -> Response:
    view = getattr(request.scope.get("endpoint"), "ai_off_view", None)  # 쓴 글이 있는 라우터는 글을 채운 같은 폼을 돌려준다 (gate.keeps_text)
    if view is not None and exc.items and not request.headers.get("HX-Request"):
        try:
            response = view(request, exc)
        except Exception:  # noqa: BLE001  (글을 되돌리지 못해도 보통의 돌려보내기로)
            logging.getLogger("app").exception("AI 꺼짐 화면을 그리지 못했어요 %s", request.url.path)
            response = None
        if response is not None:
            return response
    target = notices.with_notice(_same_screen(request), "ai_off")
    if request.headers.get("HX-Request"):
        return Response(status_code=204, headers={"HX-Redirect": target})
    return RedirectResponse(target, status_code=303)


def _login_required_handler(request: Request, exc: LoginRequired) -> Response:
    """로그인 화면으로. 로그인이 풀린 채 연 화면(GET)은 `?next=` 로 주소를 넘겨 로그인 뒤 그 화면으로 돌아간다
    (할 일 앱의 "솔박스에 기록" 링크가 `?text=` 로 채운 글을 잃지 않게). 첫 화면·폼 보내기·HTMX 조각은 그냥 /login."""
    if request.headers.get("HX-Request"):
        return Response(status_code=401, headers={"HX-Redirect": "/login"})
    from app.security import login_url

    here = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    return RedirectResponse(login_url(here) if request.method == "GET" else "/login", status_code=303)


def _must_change_handler(request: Request, exc: MustChangePassword) -> Response:
    """관리자가 정해 준 비밀번호를 아직 안 바꿨다: 비밀번호 바꾸기 화면으로 (다른 화면은 바꾼 뒤에)."""
    if request.headers.get("HX-Request"):
        return Response(status_code=401, headers={"HX-Redirect": "/account"})
    return RedirectResponse("/account", status_code=303)


def _duplicate_submit_handler(request: Request, exc: guards.DuplicateSubmit) -> Response:
    """같은 폼 표가 다시 제출됐다: 새로 만들지 않고 처음 결과로 (알림 표시는 새로 붙여 성공 알림이 보이게)."""
    return RedirectResponse(notices.refresh(exc.url), status_code=303)


async def _validation_error_handler(request: Request, exc: RequestValidationError) -> Response:
    """주소 번호 자리에 글자·소수가 온 GET 화면(/customers/abc)은 다른 없는 주소처럼 "찾을 수 없어요" 화면으로.
    그 밖의 검증 오류(POST 폼, HTMX 요청)는 FastAPI 기본 응답 그대로다."""
    path_only = bool(exc.errors()) and all(e.get("loc", ())[:1] == ("path",) for e in exc.errors())
    if request.method == "GET" and path_only and not request.headers.get("HX-Request"):
        if request.url.path in GET_FALLBACKS:  # POST 전용 주소가 다른 상세 주소(/activities/{번호})에 걸려 들어왔다: 404 가 아니라 폼으로
            return RedirectResponse(GET_FALLBACKS[request.url.path], status_code=303)
        return _http_error_handler(request, StarletteHTTPException(404, NOT_FOUND_TEXT))
    return await request_validation_exception_handler(request, exc)


NOT_FOUND_TEXT = "항목을 찾을 수 없어요."
GET_FALLBACKS = {"/activities/raw": "/activities/new", "/activities/draft": "/activities/new"}


def _get_fallback(request: Request) -> str | None:
    """POST 전용 주소를 GET 으로 열었을 때(오류 화면이 그 주소에 떠 있다가 새로 고침·다시 열기) 405 대신 보낼 화면: 같은 일을 하는 폼·목록·상세 화면.
    정해 둔 것(`GET_FALLBACKS`)이 없으면 주소의 뒤쪽을 하나씩 떼며 GET 으로 열리는 첫 화면 (/admin/users/1 → /admin/users, /solutions/5/stage → /solutions/5)."""
    path = request.url.path
    routes = []
    for r in request.app.routes:
        inner = getattr(r, "original_router", None)
        routes.extend(x for x in (inner.routes if inner is not None else [r]) if getattr(x, "methods", None))

    def opens(candidate: str) -> bool:
        return any("GET" in x.methods and x.path_regex.match(candidate) for x in routes if hasattr(x, "path_regex"))

    if GET_FALLBACKS.get(path):
        return GET_FALLBACKS[path]
    parts = path.rstrip("/").split("/")
    while len(parts) > 1:
        parts.pop()
        candidate = "/".join(parts) or "/"
        if opens(candidate):
            return candidate
    return "/"


TOO_LONG_FIELD = "붙여넣은 글이 너무 길어요 (한 칸에 한글 약 30만 자까지). 글을 나누어 저장하거나 .txt 파일로 올려 주세요. 뒤로 가면 쓴 글이 남아 있을 수 있어요."
ERROR_TITLES = {404: "항목을 찾을 수 없어요", 403: "권한이 없어요", 400: "요청을 확인해 주세요", 500: "문제가 생겼어요", 409: "저장하지 않았어요", 503: "잠시 후 다시 시도해 주세요"}


def error_title(status_code: int) -> str:
    """오류 화면 제목. 상태 코드에 맞추고, 모르는 코드는 일반 문구."""
    return ERROR_TITLES.get(status_code, "요청을 처리하지 못했어요")


def _server_error_handler(request: Request, exc: Exception) -> Response:
    """처리하지 못한 오류: 예외 내용은 로그에만 남기고, 화면에는 친절한 문구만 보인다 (HTMX 요청에는 짧은 글)."""
    logging.getLogger("app").error("처리하지 못한 오류 %s %s", request.method, request.url.path, exc_info=exc)
    message = "서버에서 문제가 생겨 요청을 마치지 못했어요."
    if request.headers.get("HX-Request"):
        return PlainTextResponse(message, status_code=500)
    try:
        return render(request, "error.html", status_code=500, message=error_title(500), title=error_title(500), code=500)
    except Exception:  # 화면을 그리다 또 실패해도 예외 글은 내보내지 않는다
        return PlainTextResponse(message, status_code=500)


def _operational_error_handler(request: Request, exc: OperationalError) -> Response:
    """쓰기 잠금을 제때 잡지 못한 SQLite 오류(어느 쓰기 단계에서든)는 500 이 아니라 "잠시 후 다시 시도"(503)다. 다른 운영 오류는 500 화면."""
    if guards.is_busy_error(exc):
        logging.getLogger("app").warning("쓰기 잠금 대기 초과 %s %s", request.method, request.url.path)
        return _http_error_handler(request, guards.WriteBusy())
    return _server_error_handler(request, exc)


def _gone_handler(request: Request, exc: Exception) -> Response:
    """저장하는 순간 다른 사람이 그 기록을 지웠으면 500 이 아니라 "지운 기록이에요"(409). 같은 종류의 다른 오류는 500 화면."""
    if guards.is_gone_error(exc):
        logging.getLogger("app").warning("저장하는 사이에 지워진 기록 %s %s", request.method, request.url.path)
        return _http_error_handler(request, guards.GoneWrite())
    return _server_error_handler(request, exc)


def _load_viewer(request: Request) -> None:
    """오류 화면용: 세션의 로그인이 유효하면 `request.state.user` 를 채운다 (`security.current_user` 와 같은 조건, 실패해도 조용히 지나간다)."""
    from app.models import User
    from app.security import password_version

    try:
        user_id = request.session.get("user_id") if "session" in request.scope else None
        if not user_id:
            return
        with request.app.state.session_factory() as db:
            user = db.get(User, user_id)
            if user is not None and user.is_active and request.session.get("pv") == password_version(user):
                db.expunge(user)
                request.state.user = user
    except Exception:  # noqa: BLE001 - 오류 화면을 그리다 또 실패하지 않게
        logging.getLogger("app").debug("오류 화면의 로그인 확인 실패", exc_info=True)


def _http_error_handler(request: Request, exc: StarletteHTTPException) -> Response:
    """HTTPException 을 브라우저에는 한국어 오류 화면으로, HTMX 요청에는 짧은 글로 돌려준다."""
    message = exc.detail if isinstance(exc.detail, str) and exc.detail else "요청을 처리하지 못했어요."
    try:
        default_phrase = HTTPStatus(exc.status_code).phrase
    except ValueError:
        default_phrase = None
    if message == default_phrase:
        message = error_title(exc.status_code)
    elif message.startswith("Part exceeded maximum size"):  # 폼 한 칸이 1MB(한글 약 30만 자)를 넘음: Starlette 기본 한도의 영어 문구 대신 (베타 점검 2026-11-27)
        message = TOO_LONG_FIELD  # 프레임워크 기본 영어 문구("Not Found" …)는 한국어 제목으로 (베타 점검 2026-11-27)
    if getattr(request.state, "user", None) is None:
        _load_viewer(request)  # 없는 주소(라우트가 없어 로그인 확인을 거치지 않음)에서도 로그인한 사람에게는 메뉴가 있는 화면을
    if exc.status_code == 405 and request.method in ("GET", "HEAD") and not request.headers.get("HX-Request"):
        return RedirectResponse(_get_fallback(request) or "/", status_code=303)
    if request.headers.get("HX-Request"):
        return PlainTextResponse(message, status_code=exc.status_code, headers=exc.headers)
    response = render(request, "error.html", status_code=exc.status_code, message=message, title=error_title(exc.status_code), code=exc.status_code)
    for key, value in (exc.headers or {}).items():
        response.headers[key] = value
    return response



def snapshot_loader(templates_dir: Path):
    """templates 폴더의 모든 파일을 지금 읽어 메모리에 둔 Jinja 로더 (실행 중에 폴더가 바뀌어도 그대로)."""
    from jinja2 import DictLoader

    files = {}
    for path in sorted(templates_dir.rglob("*")):
        if path.is_file() and path.suffix in (".html", ".txt", ".xml", ".md", ".j2"):
            files[path.relative_to(templates_dir).as_posix()] = path.read_text(encoding="utf-8")
    return DictLoader(files)

def start_knowledge_rebuild(app: FastAPI) -> threading.Thread:
    """지식 사본 다시 만들기(`rebuild_if_stale`)를 뒤 스레드에서 돌린다: 서버는 기다리지 않고 바로 포트를 연다.

    2026-12-14 회사 PC: 사본 형식이 바뀐 뒤 첫 시작에서 DRM 으로 잠긴 자료를 읽다 멈춰 포트가 열리지 않았다. 이제는 사본을
    만드는 동안에도 접속되고, 자료 하나는 `extract_timeout_s` 초까지만 기다린다. 서버가 끝나면 다음 항목 앞에서 멈춘다."""
    stop = threading.Event()

    def work() -> None:
        try:
            with app.state.session_factory() as db:
                rebuild_if_stale(app.state.mirror, db, app.state.settings.uploads_dir, stop=stop,
                                 extract_timeout_s=app.state.settings.extract_timeout_s)
                leftovers.clean_at_start(db, app.state.settings.uploads_dir, stop=stop)
        except Exception:  # noqa: BLE001 - 뒤 스레드 밖으로 올리지 않는다 (서버는 그대로)
            logging.getLogger("app").exception("지식 사본 다시 만들기 스레드가 실패했어요")

    t = threading.Thread(target=work, name="knowledge-rebuild", daemon=True)
    app.state.knowledge_rebuild_stop = stop
    app.state.knowledge_rebuild_thread = t
    t.start()
    return t


def stop_knowledge_rebuild(app: FastAPI, join_timeout: float = 3.0) -> None:
    """뒤 스레드에 멈춤을 알리고 잠깐 기다린다 (읽기가 멈춘 파일이면 기다리지 않고 넘어간다: daemon 스레드)."""
    stop = getattr(app.state, "knowledge_rebuild_stop", None)
    if stop is None:
        return
    stop.set()
    t = getattr(app.state, "knowledge_rebuild_thread", None)
    if t is not None:
        t.join(timeout=join_timeout)


def create_app(settings: Settings) -> FastAPI:
    for d in (settings.data_dir, settings.uploads_dir, settings.knowledge_dir, settings.decks_dir):
        d.mkdir(parents=True, exist_ok=True)

    from app import update as update_lib

    update_lib.remember_boot_commit()  # 지금 돌고 있는 코드의 커밋 (업데이트 뒤 다시 시작했는지 /healthz 가 알린다)
    engine = make_engine(settings.db_path)
    Base.metadata.create_all(engine)
    run_startup_migrations(engine, settings.db_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # 로그 파일은 서버가 도는 동안만 연다 (끝나면 처리기를 떼고 파일을 닫는다).
        logger, handler, previous_level = _open_log_file(settings)
        loop = asyncio.get_running_loop()
        previous_loop_handler = _quiet_client_resets(loop)
        with app.state.session_factory() as db:
            if not settings.knowledge_rebuild_background:
                rebuild_if_stale(app.state.mirror, db, settings.uploads_dir)
                leftovers.clean_at_start(db, settings.uploads_dir)
            fail_stale_running(db)
            recover_runs(db, worker_on=settings.ai_worker_enabled)
            recover_intakes(db)
            recover_applying(db)
        start_workers(app)
        scheduler.start(app)
        if settings.knowledge_rebuild_background:
            start_knowledge_rebuild(app)
        try:
            yield
        finally:
            # 요청 처리를 마치고 정리에 들어왔다는 표시 (다시 시작이 멈추면 어디까지 왔는지 app.log 로 본다)
            logger.info("서버 종료: 요청 처리를 마치고 작업자·스케줄러를 정리해요")
            stop_knowledge_rebuild(app)
            scheduler.stop(app)
            stop_workers(app)
            logger.removeHandler(handler)
            handler.close()
            logger.setLevel(previous_level)
            loop.set_exception_handler(previous_loop_handler)

    app = FastAPI(title="솔박스", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)  # 주소 목록 화면은 열지 않는다 (2027-01-01). 시험은 `app.openapi()` 를 바로 부른다
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine, {"our_names": our_name.spellings(settings.deck_company, settings.deck_company_aliases)})
    app.state.mirror = KnowledgeMirror(settings.knowledge_dir)
    app.state.runner = ClaudeRunner(settings.claude_cmd, settings.knowledge_dir)

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key,
        session_cookie=settings.session_cookie,  # 운영·베타를 한 PC 에 띄울 때 쿠키가 겹치지 않게 (config.toml)
        same_site="lax",
        https_only=bool(settings.ssl_certfile),
    )
    from app.web_perf import CachedStatic, GZipText

    app.add_middleware(GZipText)  # 화면 HTML·CSS·JS 를 줄여 보낸다 (속도 개선 2026-12-10, app/web_perf.py)
    app.add_exception_handler(AIOff, _ai_off_handler)
    app.add_exception_handler(LoginRequired, _login_required_handler)
    app.add_exception_handler(MustChangePassword, _must_change_handler)
    app.add_exception_handler(guards.DuplicateSubmit, _duplicate_submit_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(StarletteHTTPException, _http_error_handler)
    app.add_exception_handler(OperationalError, _operational_error_handler)
    app.add_exception_handler(InvalidRequestError, _gone_handler)
    app.add_exception_handler(StaleDataError, _gone_handler)
    app.add_exception_handler(IntegrityError, _gone_handler)
    app.add_exception_handler(Exception, _server_error_handler)

    static_dir = APP_DIR / "static"
    templates_dir = APP_DIR / "templates"
    static_dir.mkdir(exist_ok=True)
    templates_dir.mkdir(exist_ok=True)
    app.mount("/static", CachedStatic(directory=static_dir), name="static")  # ?v= 붙은 파일은 1년, 글꼴·아이콘은 30일 캐시 (app/web_perf.py)
    app.state.templates = Jinja2Templates(directory=templates_dir)
    # 화면 파일을 시작할 때 한 번 모두 읽어 둔다 (베타 Z): 서버가 도는 중에 git pull 로 파일이 바뀌어도
    # 다시 시작할 때까지는 시작 때의 프로그램과 화면이 짝을 이룬다 (옛 코드 + 새 화면 = 500 을 막는다).
    app.state.templates.env.loader = snapshot_loader(templates_dir)
    app.state.templates.env.auto_reload = False
    from app.update import code_changed_on_disk

    app.state.templates.env.globals["code_changed_on_disk"] = code_changed_on_disk
    from app.markdown_lite import render_markdown
    from app.sources import SourceLookup
    from app import outline_view
    from app.proposals import check_items, check_progress, number_sources, deck_is_old, deck_is_stale, display_title, is_group, outline_is_legacy, outline_is_old, target_name, unresolved_check_count

    app.state.templates.env.globals["instance_label"] = settings.instance_label  # 운영·베타 구분 표시 (config.toml, 비면 없음)
    app.state.templates.env.globals["display_title"] = display_title
    app.state.templates.env.globals["target_name"] = target_name  # 제안 건의 대상 이름 (특정 고객은 고객 이름, 여러 고객은 대상 그룹 이름)
    app.state.templates.env.globals["is_group"] = is_group
    app.state.templates.env.globals["deck_is_stale"] = deck_is_stale
    app.state.templates.env.globals["deck_is_old"] = deck_is_old
    from app import pdf_export

    def _deck_pdf(p) -> dict:
        """제안서 상자의 PDF 줄: 이 PC 에서 만들 수 있는지, 지금 고객용 파일의 PDF 가 있는지 (베타 AJ)."""
        exists = bool(p.deck_name) and pdf_export.pdf_path(settings.decks_dir / str(p.id) / p.deck_name).is_file()
        return {"can": bool(pdf_export.methods(settings)), "exists": exists}

    app.state.templates.env.globals["deck_pdf"] = _deck_pdf
    from app.deck_gates import by_slide as _deck_by_slide

    app.state.templates.env.globals["deck_by_slide"] = _deck_by_slide  # PPT 상자의 "모양을 손볼 장 N장"
    app.state.templates.env.globals["check_items"] = check_items
    app.state.templates.env.globals["number_sources"] = number_sources
    app.state.templates.env.globals["unresolved_check_count"] = unresolved_check_count
    from app.korean import josa as _josa

    app.state.templates.env.globals["josa"] = _josa
    from app.relations import report_label as _report_label

    app.state.templates.env.globals["report_label"] = _report_label  # 업무 보고 건 이름 ("주간 2026-11-23 ~ 11-29")
    app.state.templates.env.globals["current_sort"] = ui.current_sort
    from app.checks import is_unopened as _is_unopened

    app.state.templates.env.globals["is_unopened"] = _is_unopened
    from app import backup as _backup, impact as _impact

    app.state.templates.env.globals["backup_left_note"] = lambda: _backup.left_note(settings)  # 지운 자료·글이 백업에 남는 기간 (설정 값)
    app.state.templates.env.globals["delete_impact"] = _impact.text_for  # 상세 화면 삭제 버튼의 "연결이 끊겨요" 안내
    from app.intake import is_archived as _intake_archived

    app.state.templates.env.globals["intake_archived"] = _intake_archived
    app.state.templates.env.globals["check_progress"] = check_progress
    app.state.templates.env.globals["labels"] = labels  # 매크로에서도 쓴다
    app.state.templates.env.globals["ontology"] = ontology  # 대상 이름·속성 이름표·목록은 템플릿도 여기서 읽는다
    app.state.templates.env.globals["ont"] = ontology
    app.state.templates.env.globals["wait_detail"] = labels.wait_detail
    app.state.templates.env.globals["job_progress"] = lambda job: _job_progress.view(object_session(job), job)  # 제안 작업의 단계·비율·지난 시간 (app/job_progress.py)
    app.state.templates.env.globals["job_times"] = _job_progress.times_text  # 관리 › AI 작업의 단계별 시간
    app.state.templates.env.globals["outline_is_old"] = outline_is_old
    app.state.templates.env.globals["outline_is_legacy"] = outline_is_legacy
    app.state.templates.env.globals["slide_open_count"] = outline_view.open_count  # 한 장에 남은 확인할 곳
    app.state.templates.env.globals["rebuilds_outline"] = outline_view.rebuilds_outline  # 띠의 큰 버튼이 이미 "구성안 다시 만들기" 인가
    from app.proposals import open_check_slides
    app.state.templates.env.globals["open_check_slides"] = open_check_slides
    app.state.templates.env.globals["kdate"] = lambda d: ui.short_date(d, date.today())  # "11월 24일", 다른 해는 "26.12.28"
    app.state.templates.env.globals["kdatetime"] = lambda d: ui.short_datetime(d, date.today())  # "11월 24일 14:30"
    app.state.templates.env.globals["kmonth"] = lambda d: ui.short_month(d, date.today())  # "3월" (다른 해는 연도도, 5차 F14)
    app.state.templates.env.globals["now_ts"] = lambda: int(time.time())  # "새로 고침" 링크가 늘 새 주소가 되게
    app.state.templates.env.globals["ui"] = ui
    app.state.templates.env.globals["rev_of"] = guards.rev_of  # 고치기 폼의 숨은 고침 표시 (app/guards.py)
    app.state.templates.env.globals["new_token"] = guards.new_token  # 만들기 폼의 한 번 쓰는 표
    versions = ui.asset_versions(static_dir)  # 시작할 때 한 번: 파일이 바뀌면 주소가 바뀐다
    app.state.templates.env.globals["asset"] = lambda name: f"/static/{name}?v={versions.get(name, '0')}"
    app.state.templates.env.globals["error_field"] = ui.error_field
    from app import cowork as cowork_rules  # AI 동료 칸 (AI 코워크 ②): 상세 화면이 대화 칸을 그릴 때 그 화면의 DB 세션으로 읽는다

    app.state.templates.env.globals["cowork_panel"] = lambda code, obj, chosen=None, item="": cowork_rules.panel(object_session(obj), code, obj, chosen, item)
    app.state.templates.env.globals["cowork_suggestion_text"] = cowork_rules.suggestion_text
    app.state.templates.env.globals["cowork_no_evidence"] = cowork_rules.NOT_FOUND_EVIDENCE
    from app.research import UNOPENED_LABEL

    app.state.templates.env.globals["web_unopened_label"] = UNOPENED_LABEL  # 웹 조사 메모의 열지 못한 출처 표시 (리서치와 같은 말)
    app.state.templates.env.globals["cowork_from_chat"] = cowork_rules.FROM_CHAT_EVIDENCE
    from app import alignment as alignment_rules  # 정렬 점검 카드 (AI 코워크 ③)

    app.state.templates.env.globals["is_candidate"] = candidate_rules.is_candidate  # 리서치 자료인가 (app/candidates.py)
    app.state.templates.env.globals["material_options"] = lambda obj, selected=(): materials.options(object_session(obj), selected)  # 고르는 칸의 리서치 자료 (app/materials.py)
    app.state.templates.env.globals["material_ids_of"] = lambda code, obj: materials.attached_ids(object_session(obj), code, obj.id)
    app.state.templates.env.globals["material_rows"] = lambda code, obj: materials.view(object_session(obj), code, obj.id)
    app.state.templates.env.globals["material_matches"] = lambda code, obj, have=(): materials.matches(object_session(obj), code, obj, have)
    app.state.templates.env.globals["material_infos"] = lambda obj, ids: materials.infos(object_session(obj), ids)
    app.state.templates.env.globals["withheld_slides"] = materials.withheld
    app.state.templates.env.globals["leans_unverified"] = lambda p: materials.leans_unverified(object_session(p), p)
    app.state.templates.env.globals["customer_cuts"] = lambda p: past_proposals.cuts(object_session(p), p)
    app.state.templates.env.globals["customer_title"] = lambda p: materials.customer_title(object_session(p), p)
    app.state.templates.env.globals["dept_search_view"] = lambda sol: _dept_search_view(object_session(sol), sol)  # 솔루션 상세 "AI가 찾은 본부 건" 카드
    app.state.templates.env.globals["alignment_view"] = lambda obj: alignment_rules.view(object_session(obj), obj)
    app.state.templates.env.globals["move_choices"] = lambda target: cowork_rules.move_choices(object_session(target))
    app.state.templates.env.globals["cowork_movable"] = tuple(cowork_rules.MOVABLE)
    app.state.templates.env.filters["first_line"] = ui.first_line
    app.state.templates.env.filters["summary_line"] = ui.summary_line  # 정리본 한 줄 요약 (제목 줄·참석자 건너뜀)
    app.state.templates.env.filters["period_text"] = ui.period_text  # 연·월 범위 기간 글을 화면 날짜 규칙으로 (6차 F23)
    app.state.templates.env.filters["tel_links"] = ui.tel_links  # 글 속 전화번호를 tel: 링크로 (5차)
    app.state.templates.env.filters["amount_text"] = money.shown_text  # 칸에 적은 금액 글 -> "3억 5천만 원" (접힌 줄과 글로 보이는 값)
    app.state.templates.env.filters["kdate_text"] = lambda t: ui.iso_date_text(t, date.today())  # ISO 날짜 글 -> "11월 17일"
    @pass_context
    def md_filter(ctx, text):
        """Markdown 조각. 화면이 출처 조회(`src`)를 가졌으면 지식 사본 경로를 출처 칩으로 바꾼다 (제안 대화 답변)."""
        return render_markdown(text, ctx.get("src"))

    app.state.templates.env.filters["md"] = md_filter

    @pass_context
    def material_md(ctx, text):
        """AI 대화의 답: 리서치 자료를 인용한 답이면 사본 경로를 출처 칩으로 (그 밖의 답은 `md` 그대로)."""
        target = (ctx.get("cw") or {}).get("target")
        if not materials.cited_ids(text) or target is None or (session := object_session(target)) is None:
            return render_markdown(text)
        return render_markdown(text, SourceLookup(session, ui=True))

    app.state.templates.env.filters["material_md"] = material_md

    from app.routers import (
        activities, admin, auth, bms, contacts as contacts_router, customers, files, home, intake, jobs, opportunities, dept_opportunities, partners, projects, proposal_outline,
        follow_ups, proposals, research, search, solutions, solution_fields as solution_fields_router, confirm, help as help_router, account, health, duplicates, reports, strategies, initiatives, workspace_files, cowork, alignment as alignment_router, ai_inbox as ai_inbox_router, ai_chat, needs as needs_router, bm_lab, pwa, memos, bids as bids_router, goals as goals_router, contracts as contracts_router, materials as materials_router, team_chat as team_chat_router,
    )  # 지연 임포트: 라우터가 render 를 쓴다

    app.include_router(health.router)
    app.include_router(pwa.router)  # 앱으로 설치: /manifest.webmanifest·/sw.js (로그인 없이)
    app.include_router(auth.router)
    app.include_router(account.router)
    app.include_router(bids_router.router)  # 입찰 공고 (2026-12-10)
    app.include_router(memos.router)  # 메모함·내 정보의 띵즈 연결 (2026-12-08)
    app.include_router(memos.api)  # 띵즈가 부르는 받기 API (연결 열쇠, 로그인 없이)
    app.include_router(home.router)
    app.include_router(admin.router)
    app.include_router(solution_fields_router.router)
    app.include_router(duplicates.admin)
    app.include_router(duplicates.router)  # 고객·파트너 합치기 (/partners/{id}/merge, /customers/{id}/merge)
    app.include_router(partners.router)
    app.include_router(customers.router)
    app.include_router(contacts_router.router)  # 담당자 (영업 D): /contacts/…, /customers|partners/{id}/contacts/split
    app.include_router(opportunities.router)
    app.include_router(dept_opportunities.router)
    app.include_router(dept_opportunities.solution_router)
    app.include_router(bms.router)
    app.include_router(bm_lab.router)  # 사업기획 › 신규 사업 (2026-11-27)
    app.include_router(needs_router.router)  # 기회 찾기 › 고객 니즈 (2026-11-27)
    app.include_router(strategies.router)
    app.include_router(initiatives.router)
    app.include_router(goals_router.router)  # 사업기획 › 목표 진척 ('27 목표, 2026-12-15)
    app.include_router(workspace_files.router)
    app.include_router(cowork.router)
    app.include_router(team_chat_router.router)  # 기록 옆 팀 대화 (2026-12-31)
    app.include_router(alignment_router.router)
    app.include_router(ai_inbox_router.router)
    app.include_router(ai_chat.router)  # AI 대화 전용 화면 /ai/{대상}/{번호} (2026-12-10)
    app.include_router(projects.router)
    app.include_router(projects.legacy_router)
    app.include_router(contracts_router.router)  # 영업 › 계약 기록 (2026-12-21)
    app.include_router(solutions.router)
    app.include_router(files.router)
    app.include_router(intake.router)
    app.include_router(jobs.router)
    app.include_router(activities.router)
    app.include_router(activities.follow_up_router)
    app.include_router(follow_ups.router)
    app.include_router(search.router)
    app.include_router(proposals.router)
    app.include_router(proposal_outline.router)
    app.include_router(research.router)
    app.include_router(materials_router.router)
    app.include_router(reports.router)
    app.include_router(help_router.router)
    app.include_router(confirm.router)  # 삭제 확인 화면 (GET …/delete): 기존 POST 라우터와 같은 주소
    return app
