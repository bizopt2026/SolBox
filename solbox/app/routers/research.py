"""웹 리서치: 실행 목록·상세, 질문 리서치 의뢰(로그인한 누구나), 자료로 담기와 리서치 자료 목록·상세·옮기기(app/candidates.py), 지금 조사, 실행 상태, 실패한 분야 다시 시도, 실행 삭제."""
from __future__ import annotations

import secrets
from dataclasses import replace
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, selectinload

from app import candidates, cowork, ontology, origin, ui
from app.ai.gate import keeps_text, require_ai_on
from app.ai.queue import queue_position
from app import notices
from app.db import get_db
from app.guards import Once, form_once
from app.knowledge import KnowledgeMirror, get_mirror
from app.labels import RESEARCH_AREAS
from app.main import render
from app.models import AIJob, AIThread, ResearchReport, ResearchRun, Solution, User
from app.research import (
    QUESTION_DAILY_PER_USER, QUESTION_DUE_MAX_DAYS, QUESTION_JOB_KIND, QUESTION_KIND, QUESTION_MAX_COUNT, QUESTION_OPEN_PER_USER,
    QUESTION_TEXT_MAX, QUESTION_TOPIC_MAX, QUESTION_TRIGGER, QUESTION_VIA_WEB, QuestionProblem, can_register, clean_url, humanize_ids, item_thread_counts, move_item_threads,
    follow_ups, register_item, root_report_id, running_weekly, start_follow_up, start_question, start_run,
)
from app.routers._common import get_or_404, paginate, resync_related, row_info
from app.routers.solutions import detail_page
from app.security import can_delete, require_admin, require_user
from app.checks import is_unopened
from app.sources import SourceLookup

router = APIRouter(prefix="/research")

ADMIN_PAGE = "/admin/research"
JOB_KINDS = {"area": "research_area", "suggest": "research_suggest", QUESTION_KIND: QUESTION_JOB_KIND}  # 보고서 종류 -> 다시 시도할 AI 작업
RUNNING_DELETE = "진행 중인 조사는 삭제할 수 없어요."


def _link(url: str) -> dict:
    """화면에 낼 출처 주소. 안전한 http(s) 주소가 아니면 `href` 를 비워 글자만 보이게 한다."""
    safe = clean_url(url) if isinstance(url, str) else None
    return {"href": safe, "host": urlsplit(safe).hostname if safe else ""}


def _trend_view(trend: dict) -> dict:
    sources = []
    for s in trend.get("sources") or []:
        url = s.get("url", "") if isinstance(s, dict) else ""
        title = s.get("title", "") if isinstance(s, dict) else ""
        opened = s.get("opened", True) if isinstance(s, dict) else True  # 옛 기록은 열어 본 것으로 본다
        sources.append({"title": title or url, "url": url, "opened": bool(opened), **_link(url)})
    return {**trend, "sources": sources}


def report_name(report: ResearchReport) -> str:
    """진행·실패 목록에 보이는 보고서 이름: 분야 이름, 발굴 방향 제안, 질문 리서치."""
    return RESEARCH_AREAS.get(report.area, report.area) if report.kind == "area" else ontology.REPORT_KINDS.get(report.kind, report.kind)


def _source_view(s) -> dict:
    url = s.get("url", "") if isinstance(s, dict) else ""
    title = s.get("title", "") if isinstance(s, dict) else ""
    opened = s.get("opened", True) if isinstance(s, dict) else True  # 옛 기록은 열어 본 것으로 본다
    date = s.get("date", "") if isinstance(s, dict) else ""
    return {"title": title or url, "url": url, "opened": bool(opened), "date": date, **_link(url)}


def question_view(report: ResearchReport | None) -> dict | None:
    """질문 리서치 보고서를 화면 모양으로: 의뢰(주제·질문·기한)와 질문별 답."""
    if report is None:
        return None
    req = report.request or {}
    answers = [{**a, "sources": [_source_view(s) for s in a.get("sources") or []]} for a in report.answers or [] if isinstance(a, dict)]
    return {"report": report, "topic": req.get("topic", "") or report.title, "questions": [q for q in req.get("questions") or [] if isinstance(q, str)],
            "due": req.get("due", ""), "answers": answers, "insights": [i for i in report.insights or [] if i]}


def _search_text(run: ResearchRun) -> str:
    parts: list[str] = []
    for r in run.reports:
        parts.append(r.title or "")
        req = r.request or {}
        parts += [str(req.get("topic", "")), *(str(q) for q in req.get("questions") or [])]
        parts += [str(a.get("answer", "")) for a in r.answers or [] if isinstance(a, dict)]
        for t in r.trends or []:
            parts += [t.get("headline", ""), t.get("summary", "")]
        parts += [str(i) for i in r.insights or []]
        parts += [s.get("title", "") for s in r.suggestions or []]
    return "\n".join(parts).lower()


def run_summary(run: ResearchRun) -> dict:
    if run.trigger == QUESTION_TRIGGER:  # 질문 리서치: 주제, 질문 수, 첫 답
        q = next((r for r in run.reports if r.kind == QUESTION_KIND), None)
        view = question_view(q)
        first = next((a["answer"] for a in (view["answers"] if view else []) if a.get("answer")), "")
        return {"run": run, "question": view, "counts": [], "insight": first}
    done = [r for r in run.reports if r.kind == "area" and r.status == "done"]
    insights = [i for r in done for i in r.insights or []]
    return {
        "run": run,
        "question": None,
        "counts": [(RESEARCH_AREAS.get(r.area, r.area), len(r.trends or [])) for r in done],
        "insight": insights[0] if insights else "",
    }


def _follow_up_root(run: ResearchRun) -> int | None:
    """후속 질문 실행이면 원래 보고서 번호."""
    return next((rid for rid in (root_report_id(r) for r in run.reports if r.kind == QUESTION_KIND) if rid is not None), None)


def _without_follow_ups(db: Session, runs: list[ResearchRun]) -> list[ResearchRun]:
    roots = {rid for rid in (_follow_up_root(r) for r in runs) if rid is not None}
    alive = set(db.scalars(select(ResearchReport.id).where(ResearchReport.id.in_(roots)))) if roots else set()
    return [r for r in runs if _follow_up_root(r) not in alive]


@router.get("")
def list_runs(request: Request, q: str = "", area: str = "", page: str = "1", user: User = Depends(require_user), db: Session = Depends(get_db)):
    runs = db.query(ResearchRun).options(selectinload(ResearchRun.reports)).order_by(ResearchRun.started_at.desc(), ResearchRun.id.desc()).all()
    runs = _without_follow_ups(db, runs)  # 후속 질문은 원래 조사 화면에 이어 붙어 보인다 (2026-12-21)
    q = q.strip()
    if q:
        runs = [r for r in runs if q.lower() in _search_text(r)]
    # 구분 탭의 건수: 검색어를 적용한 목록에서 그 분야 보고서가 있는 조사 수
    counts = {code: sum(1 for r in runs if any(rep.kind == "area" and rep.area == code for rep in r.reports)) for code in RESEARCH_AREAS}
    total = len(runs)
    if area in RESEARCH_AREAS:
        runs = [r for r in runs if any(rep.kind == "area" and rep.area == area for rep in r.reports)]
    else:
        area = ""
    pg = paginate(runs, page)
    pg = replace(pg, items=[run_summary(r) for r in pg.items])
    tabs = ui.seg_tabs(request, "area", list(RESEARCH_AREAS.items()), counts, area, total)
    return render(request, "research/list.html", pg=pg, q=q, area=area, tabs=tabs)


ASK_URL = "/research/ask"
ASK_CSRF_KEY = "research_ask_csrf"  # 세션에 둔 의뢰 폼의 CSRF 토큰 (보안팀 2026-12-21)
ASK_CSRF_FIELD = "csrf"


def _ask_csrf(request: Request) -> str:
    """로그인 세션의 의뢰 폼 CSRF 토큰 (없으면 만든다). 폼의 숨은 칸에 넣고 POST 에서 맞춰 본다."""
    token = request.session.get(ASK_CSRF_KEY)
    if not isinstance(token, str) or len(token) < 16:
        token = secrets.token_urlsafe(24)
        request.session[ASK_CSRF_KEY] = token
    return token


async def require_ask_csrf(request: Request, user: User = Depends(require_user)) -> None:
    """의뢰 POST 의 CSRF 검사: 로그인을 먼저 보고(로그인하지 않은 요청은 로그인 화면으로), 세션 토큰과 폼의 `csrf` 가 같아야 한다.
    AI 꺼짐 검사(`require_ai_on`)보다 앞에 둔다."""
    expected = request.session.get(ASK_CSRF_KEY)
    try:
        given = (await request.form()).get(ASK_CSRF_FIELD)
    except Exception:  # noqa: BLE001  (폼이 아니면 토큰 없음)
        given = None
    if not isinstance(expected, str) or not isinstance(given, str) or not secrets.compare_digest(expected, given):
        raise HTTPException(status_code=403, detail="의뢰 화면을 다시 열어 주세요 (보안 확인 값이 맞지 않아요).")


def _ask_page(request: Request, *, status_code: int = 200, error: str | None = None, form: dict | None = None, flash=None) -> Response:
    """질문 리서치 의뢰 화면 (2026-12-21): 로그인한 누구나 주제·질문(한 줄에 하나)·기한을 적어 서버의 AI 웹 조사를 맡긴다.
    오류·AI 꺼짐으로 다시 그릴 때도 쓴 글을 잃지 않는다."""
    form = form or {"topic": "", "questions": "", "due": ""}
    limits = {"topic": QUESTION_TOPIC_MAX, "count": QUESTION_MAX_COUNT, "text": QUESTION_TEXT_MAX, "daily": QUESTION_DAILY_PER_USER,
              "open": QUESTION_OPEN_PER_USER, "due_days": QUESTION_DUE_MAX_DAYS}
    kw = {"flash": flash} if flash is not None else {}
    return render(request, "research/ask.html", status_code=status_code, error=error, form=form, limits=limits, csrf=_ask_csrf(request), **kw)


@router.get("/ask")
def ask_page(request: Request, user: User = Depends(require_user)):
    return _ask_page(request)


def _ask_ai_off(request: Request, exc) -> Response | None:
    """AI 꺼짐: 쓴 주제·질문·기한을 채운 의뢰 화면을 다시 그린다 (알림 `ai_off`)."""
    form = {k: exc.first(k) for k in ("topic", "questions", "due")}
    if not any(v.strip() for v in form.values()):
        return None  # 쓴 글이 없으면 보통의 돌려보내기
    return _ask_page(request, status_code=409, form=form, flash=notices.inline("ai_off", ASK_URL))


@router.post("/ask", dependencies=[Depends(require_ask_csrf), Depends(require_ai_on)])
@keeps_text(_ask_ai_off)
def ask(
    request: Request, topic: str = Form(""), questions: str = Form(""), due: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db), once: Once = Depends(form_once),
):
    """질문 리서치 의뢰를 받는다 (명령줄 `research-ask` 와 같은 `start_question`: 같은 글 검사·남용 제한, 의뢰한 사람 이름으로 남는다)."""
    try:
        report = start_question(db, user.id, topic, questions, due, via=QUESTION_VIA_WEB,
                                internal_domains=request.app.state.settings.research_internal_domains)
    except QuestionProblem as e:
        return _ask_page(request, status_code=400, error=str(e), form={"topic": topic, "questions": questions, "due": due})
    return once.done(notices.redirect(f"/research/runs/{report.run_id}", "question_started"))


def _root_run(db: Session, run_id: int) -> tuple[ResearchRun, ResearchReport]:
    run = db.get(ResearchRun, run_id)
    root = next((r for r in run.reports if r.kind == QUESTION_KIND), None) if run is not None else None
    if run is None or root is None or root_report_id(root) is not None:
        raise HTTPException(status_code=404, detail="이어서 물을 질문 리서치를 찾을 수 없어요.")
    return run, root


def _follow_up_ai_off(request: Request, exc) -> Response | None:
    """AI 꺼짐: 쓴 후속 질문을 채운 실행 화면을 다시 그린다 (알림 `ai_off`)."""
    text = exc.first("questions")
    if not text.strip():
        return None
    with request.app.state.session_factory() as db:
        try:
            run, _root = _root_run(db, int(request.path_params.get("run_id")))
        except (HTTPException, TypeError, ValueError):
            return None
        return _run_page(request, db, run, status_code=409, fu_text=text, flash=notices.inline("ai_off", f"/research/runs/{run.id}"))


@router.post("/runs/{run_id}/follow-up", dependencies=[Depends(require_ask_csrf), Depends(require_ai_on)])
@keeps_text(_follow_up_ai_off)
def follow_up(
    run_id: int, request: Request, questions: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db), once: Once = Depends(form_once),
):
    """결과 화면에서 이어서 묻기 (2026-12-21): 앞선 질문·답을 맥락으로 넘긴 후속 질문 리서치. 의뢰와 같은 한도·사내망 거절·CSRF,
    결과는 원래 결과와 같이 모두에게 보이고 원래 실행 화면에 이어 붙는다."""
    run, root = _root_run(db, run_id)
    try:
        report = start_follow_up(db, user.id, root, questions, QUESTION_VIA_WEB,
                                 internal_domains=request.app.state.settings.research_internal_domains)
    except QuestionProblem as e:
        run, _root = _root_run(db, run_id)  # start_follow_up 이 되돌린 뒤 다시 읽는다
        return _run_page(request, db, run, status_code=400, fu_error=str(e), fu_text=questions)
    return once.done(notices.redirect(f"/research/runs/{run_id}#fu-{report.id}", "follow_up_started"))


@router.get("/runs/{run_id}")
def run_page(run_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    run = db.get(ResearchRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="조사 실행을 찾을 수 없어요.")
    root_id = _follow_up_root(run)
    root = db.get(ResearchReport, root_id) if root_id is not None else None
    if root is not None:  # 후속 질문은 원래 조사 화면의 그 자리로
        query = f"?{request.url.query}" if request.url.query else ""
        return RedirectResponse(f"/research/runs/{root.run_id}{query}#fu-{run.reports[0].id if run.reports else ''}", status_code=303)
    return _run_page(request, db, run)


def _run_page(request: Request, db: Session, run: ResearchRun, *, status_code: int = 200, fu_error: str | None = None, fu_text: str = "", flash=None):
    suggest = next((r for r in run.reports if r.kind == "suggest" and r.status == "done"), None)
    suggestions = []
    for index, s in enumerate(suggest.suggestions if suggest else []):
        ids = [i for i in s.get("solution_ids") or [] if isinstance(i, int)]
        solutions = [x for x in (db.get(Solution, i) for i in ids) if x is not None]
        shown = {k: humanize_ids(db, s.get(k) or "") for k in ("title", "detail", "reason")}
        suggestions.append({**s, **shown, "index": index, "solutions": solutions})
    report_ids = [r.id for r in run.reports]  # 이 조사에서 등록된 솔루션 (유래 키로 찾는다)
    registered = {}
    if report_ids:
        for sol in db.scalars(select(Solution).where(Solution.origin_type == ontology.ORIGIN_RESEARCH, Solution.origin_id.in_(report_ids)).order_by(Solution.id.desc()).execution_options(**candidates.WITH)):
            registered[f"{sol.origin_id}:{sol.origin_item}"] = sol  # 같은 항목이 둘이면 가장 먼저 등록한 것
    areas = []
    for r in run.reports:
        if r.kind != "area":
            continue
        trends = [{**_trend_view(t), "index": i} for i, t in enumerate(r.trends or [])]
        insights = [humanize_ids(db, i) for i in r.insights or []]
        areas.append({"report": r, "name": RESEARCH_AREAS.get(r.area, r.area), "trends": trends, "insights": insights})
    suggest_insights = [humanize_ids(db, i) for i in (suggest.insights if suggest else None) or []]
    all_trends = [t for a in areas if a["report"].status == "done" for t in a["trends"]]
    # 모든 동향이 같은 "본문 미확인" 이유뿐이면 줄마다 배지를 달지 않고 조사 전체에 안내 한 번 (서버가 웹 페이지를 열 수 없을 때는 늘 이렇다)
    unopened_all = bool(all_trends) and all(t.get("needs_check") and all(is_unopened(n) for n in t["needs_check"]) for t in all_trends)
    # 일부만 실패한 조사: 무엇이 실패했는지와 (관리자에게) 다시 시도 (베타 점검 2026-11-27: 배지만 "일부 실패"였다)
    failed = [{"report": r, "name": report_name(r)} for r in run.reports if r.status == "failed"]
    chats = item_thread_counts(db, report_ids)
    question_report = next((r for r in run.reports if r.kind == QUESTION_KIND), None)
    question = question_view(question_report)
    requester = db.get(User, run.requester_id) if run.requester_id else None
    fus = []
    if question_report is not None:
        for rep in follow_ups(db, question_report.id):
            asker = db.get(User, rep.run.requester_id) if rep.run is not None and rep.run.requester_id else None
            fus.append({**question_view(rep), "asker": asker, "run": rep.run})
    kw = {"flash": flash} if flash is not None else {}
    return render(request, "research/run.html", status_code=status_code, follow_ups=fus, fu_error=fu_error, fu_text=fu_text,
                  csrf=_ask_csrf(request), fu_limits={"count": QUESTION_MAX_COUNT, "daily": QUESTION_DAILY_PER_USER, "open": QUESTION_OPEN_PER_USER},
                  **kw, question=question, requester=requester, chats=chats, failed=failed, unopened_all=unopened_all, run=run, suggest=suggest, suggestions=suggestions, areas=areas,
                  suggest_insights=suggest_insights, src=SourceLookup(db, ui=True), registered=registered)


@router.post("/runs/{run_id}/candidate")
def register_candidate(
    run_id: int, source: str = Form(""), report_id: int = Form(...), index: int = Form(...),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror),
):
    if source not in ("suggestion", "trend"):
        raise HTTPException(status_code=400, detail="알 수 없는 등록 종류예요.")
    report = db.get(ResearchReport, report_id)
    wanted_kind = "suggest" if source == "suggestion" else "area"
    if report is None or report.run_id != run_id or report.kind != wanted_kind or report.status != "done":
        raise HTTPException(status_code=404, detail="보고서를 찾을 수 없어요.")
    items = report.suggestions if source == "suggestion" else report.trends
    if not 0 <= index < len(items or []):
        raise HTTPException(status_code=404, detail="항목을 찾을 수 없어요.")
    if not isinstance(items[index], dict) or not can_register(items[index]):
        raise HTTPException(status_code=400, detail="기존 솔루션을 밀자는 제안은 자료로 담지 않아요.")
    solution, created = register_item(db, report, source, index, user)
    moved = move_item_threads(db, report.id, f"{source}:{index}", solution)  # 그 항목의 대화는 솔루션으로 따라간다 (대화 화면 등록과 같은 규칙)
    if not created:
        if moved:
            db.commit()
        else:
            db.rollback()
        return notices.redirect(cowork.chat_url("solution", solution.id), "already_registered")
    db.commit()
    mirror.sync(solution)
    return notices.redirect(cowork.chat_url("solution", solution.id), "candidate_registered")


CANDIDATES = "/research/candidates"


def _sources(db: Session, rows: list[Solution]) -> dict[int, dict]:
    """리서치 자료마다 어느 조사에서 나왔나: {번호: {"label", "url", "day"}}. 유래가 없거나 조사가 지워졌으면 주소 없이 이름만. 질의 한 번."""
    ids = {s.origin_id for s in rows if s.origin_type == ontology.ORIGIN_RESEARCH and s.origin_id}
    reports = {r.id: r for r in db.scalars(select(ResearchReport).where(ResearchReport.id.in_(ids)).options(selectinload(ResearchReport.run)))} if ids else {}
    out = {}
    for s in rows:
        r = reports.get(s.origin_id) if s.origin_type == ontology.ORIGIN_RESEARCH else None
        if r is None:
            out[s.id] = {"label": "조사 삭제됨" if s.origin_type == ontology.ORIGIN_RESEARCH else "옛 등록", "url": None, "day": None}
            continue
        anchor = "#suggestions" if r.kind == "suggest" else f"#{r.area}"
        out[s.id] = {"label": report_name(r), "url": f"/research/runs/{r.run_id}{anchor}", "day": r.run.started_at}
    return out


@router.get("/candidates")
def list_candidates(request: Request, q: str = "", page: str = "1", user: User = Depends(require_user), db: Session = Depends(get_db)):
    """리서치 › 리서치 자료: 조사에서 담은 것 (조사 내용과 나눠 본다, 사용자 결정 2026-12-31)."""
    rows = candidates.listing(db, selectinload(Solution.partner), selectinload(Solution.field))
    q = q.strip()
    if q:
        needle = q.casefold()
        rows = [s for s in rows if needle in "\n".join((s.name, s.summary or "", s.description or "", s.tags or "")).casefold()]
    pg = paginate(rows, page)
    return render(request, "research/candidates.html", pg=pg, q=q, info=row_info(db, "solution", pg.items), sources=_sources(db, pg.items),
                  suspects=[] if q else [(s, can_delete(user, s)) for s in candidates.suspects(db)], waiting=candidates.waiting_count(db) if user.role == ontology.USER_ROLE_ADMIN else 0,
                  undoable=len(candidates.undoable(db)) if user.role == ontology.USER_ROLE_ADMIN else 0)


def _resync(db: Session, mirror: KnowledgeMirror, ids: list[int]) -> None:
    """구분이 바뀐 기록과 그 이름이 적힌 사본을 다시 쓴다 (커밋한 뒤에 부른다)."""
    for i in ids:
        solution = db.get(Solution, i)
        if solution is not None:
            db.refresh(solution)
            mirror.sync(solution)
            resync_related(db, mirror, solution)


@router.get("/candidates/move")
def move_page(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """옮기기 전 미리보기 (관리자): 몇 건을 옮기고 그중 이어진 것·발굴 실적에 든 것이 몇 건인지. 아무것도 바꾸지 않는다."""
    return render(request, "research/candidates_move.html", preview=candidates.preview(db), state=candidates.move_state(db), undoable=len(candidates.undoable(db)))


@router.post("/candidates/move")
def move_all(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror)):
    ids = candidates.move_all(db, admin.id, request.app.state.settings.db_path)
    _resync(db, mirror, ids)
    return notices.redirect(CANDIDATES if ids else f"{CANDIDATES}/move", "candidates_moved" if ids else "candidates_none")


@router.post("/candidates/move/undo")
def undo_move(admin: User = Depends(require_admin), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror)):
    ids = candidates.undo_move(db, admin.id)
    _resync(db, mirror, ids)
    return notices.redirect(f"{CANDIDATES}/move", "candidates_undone" if ids else "candidates_undo_none")


@router.get("/candidates/{solution_id}")
def candidate_page(solution_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    solution = get_or_404(db, Solution, solution_id)
    if not candidates.is_candidate(solution):
        return RedirectResponse(f"/solutions/{solution.id}" + (f"?{request.url.query}" if request.url.query else ""), status_code=303)
    return detail_page(request, db, user, solution)


def _ensure_can_move(user: User, solution: Solution) -> None:
    """한 건 옮기기·되돌리기는 만든 사람과 관리자만 (지우기와 같은 기준, 2026-12-31)."""
    if not can_delete(user, solution):
        raise HTTPException(status_code=403, detail="본인이 등록한 것만 옮길 수 있어요.")


@router.post("/candidates/{solution_id}/move")
def move_one(solution_id: int, user: User = Depends(require_user), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror)):
    """유래가 빈 옛 솔루션을 손으로 옮긴다. 유래가 있는 것(직접 입력·올리기)은 리서치에서 온 것이 아니라 옮기지 않는다."""
    solution, user_id = get_or_404(db, Solution, solution_id), user.id
    _ensure_can_move(user, solution)
    if solution.origin_type is not None or not candidates.move_one(db, solution_id, user_id):
        db.rollback()
        return notices.redirect(f"/solutions/{solution_id}", "candidate_not_moved")
    db.commit()
    _resync(db, mirror, [solution_id])
    return notices.redirect(candidates.url(solution_id), "candidate_moved")


@router.post("/candidates/{solution_id}/undo")
def undo_one(solution_id: int, user: User = Depends(require_user), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror)):
    """손으로 옮긴 것 하나를 되돌린다 (나중에 다시 열어도 된다)."""
    solution, user_id = get_or_404(db, Solution, solution_id), user.id
    _ensure_can_move(user, solution)
    if solution.origin_type is not None or not candidates.undo_one(db, solution_id, user_id):
        db.rollback()
        return notices.redirect(f"/solutions/{solution_id}", "candidate_not_moved")
    db.commit()
    _resync(db, mirror, [solution_id])
    return notices.redirect(f"/solutions/{solution_id}", "candidate_move_undone")


@router.post("/runs/{run_id}/delete")
def delete_run(run_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db),
               mirror: KnowledgeMirror = Depends(get_mirror)):
    run = db.get(ResearchRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="조사 실행을 찾을 수 없어요.")
    if run.status == "running":
        raise HTTPException(status_code=400, detail=RUNNING_DELETE)
    for report in list(run.reports):  # 사본 경로는 보고서 행에서 나오므로 지우기 전에 먼저 지운다
        mirror.remove(report)
    report_ids = [r.id for r in run.reports]
    origin.clear_dangling(db, ontology.ORIGIN_RESEARCH, report_ids)  # 같은 트랜잭션에서 유래의 번호를 비운다
    # 일부러 Core delete 로 직접 지운다 (cowork 의 ORM before_flush 처리기도 지운 보고서의 대화를 지우지만, 실행→보고서 연쇄 삭제에 기대지 않는다)
    if report_ids:  # 리서치 항목 대화도 같은 트랜잭션에서 (솔루션으로 옮긴 대화는 남는다)
        db.execute(delete(AIThread).where(AIThread.target_type == "research_report", AIThread.target_id.in_(report_ids)))
    db.delete(run)
    db.commit()
    return notices.redirect("/research", "deleted")


@router.post("/run", dependencies=[Depends(require_admin), Depends(require_ai_on)])
def run_now(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        run = start_run(db, "manual", admin.id)
    except ValueError:
        return notices.redirect(ADMIN_PAGE, "no_topics")
    return notices.redirect(ADMIN_PAGE, "research_started" if run else "research_busy")


@router.get("/runs/{run_id}/status")
def run_status(run_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    run = db.get(ResearchRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="조사 실행을 찾을 수 없어요.")
    rows = []
    for r in run.reports:
        job = db.get(AIJob, r.job_id) if r.job_id else None
        position = queue_position(db, job) if job is not None else 0
        label = report_name(r)
        rows.append({"report": r, "area": label, "job": job, "position": position})
    return render(request, "research/_run_status.html", run=run, rows=rows, show_note=request.query_params.get("note") != "0")


@router.post("/reports/{report_id}/retry", dependencies=[Depends(require_admin), Depends(require_ai_on)])
def retry_report(report_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    report = db.get(ResearchReport, report_id)
    if report is None:
        raise HTTPException(status_code=404, detail="보고서를 찾을 수 없어요.")
    if report.status == ontology.JOB_PENDING:  # 다른 요청이 먼저 다시 시도했다 (늦게 누른 쪽도 오류 없이 돌아간다).
        return RedirectResponse(ADMIN_PAGE, status_code=303)
    if report.status != "failed":
        raise HTTPException(status_code=400, detail="실패한 보고서만 다시 시도할 수 있어요.")
    run = report.run
    if run.status != "running" and run.trigger != QUESTION_TRIGGER:  # 질문 리서치는 주간 조사와 따로 돈다
        other = running_weekly(db).filter(ResearchRun.id != run.id).first()
        if other is not None:  # 주간 조사는 한 번에 하나만 돈다.
            return notices.redirect(ADMIN_PAGE, "research_busy")
    rid, run_id = report.id, run.id
    job_kind = JOB_KINDS.get(report.kind, "research_suggest")
    db.rollback()  # 쓰기를 새로 시작한다
    job = AIJob(kind=job_kind, input={"report_id": rid}, requester_id=admin.id, priority=10, status="pending")
    db.add(job)
    db.flush()
    claimed = db.execute(update(ResearchReport).where(ResearchReport.id == rid, ResearchReport.status == "failed")
                         .values(job_id=job.id, status="pending", error=""))
    if claimed.rowcount != 1:  # 다른 요청이 먼저 다시 시도했다.
        db.rollback()
        return RedirectResponse(ADMIN_PAGE, status_code=303)
    db.execute(update(ResearchRun).where(ResearchRun.id == run_id).values(status="running", finished_at=None))
    db.commit()
    return RedirectResponse(ADMIN_PAGE, status_code=303)
