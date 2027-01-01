"""웹 리서치: 실행 목록·상세, 질문 리서치 의뢰(로그인한 누구나), 자료로 담기와 리서치 자료 목록·상세·옮기기(app/candidates.py), 지금 조사, 실행 상태, 실패한 분야 다시 시도, 실행 삭제."""
from __future__ import annotations

import secrets
from datetime import date, datetime
from urllib.parse import parse_qsl, urlencode, urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, selectinload

from app import candidates, cowork, lineage, materials as using, next_step, next_step_sources, ontology, origin, research_materials as materials, research_view as view, ui
from app.ai.gate import keeps_text, require_ai_on
from app.ai.queue import queue_position
from app import notices
from app.db import get_db
from app import guards
from app.guards import Once, form_once
from app.idparse import parse_id
from app.knowledge import KnowledgeMirror, get_mirror
from app.labels import RESEARCH_AREAS, WEEKDAYS
from app.main import render
from app.models import AIJob, AIThread, ResearchReport, ResearchRun, Solution, User
from app.redraw import redraws
from app.research import (
    QUESTION_DAILY_PER_USER, QUESTION_DUE_MAX_DAYS, QUESTION_JOB_KIND, QUESTION_KIND, QUESTION_MAX_COUNT, QUESTION_OPEN_PER_USER,
    QUESTION_TEXT_MAX, QUESTION_TOPIC_MAX, QUESTION_TRIGGER, QUESTION_VIA_WEB, QuestionProblem, can_register, clean_url, item_thread_counts, move_item_threads,
    follow_ups, get_schedule, register_item, root_report_id, running_weekly, start_follow_up, start_question, start_run,
)
from app.routers._common import clear_file_targets, get_or_404, paginate, resync_related
from app.routers.solutions import detail_page
from app.security import can_delete, require_admin, require_user
from app.sources import SourceLookup

router = APIRouter(prefix="/research")

ADMIN_PAGE = "/admin/research"
JOB_KINDS = {"area": "research_area", "suggest": "research_suggest", QUESTION_KIND: QUESTION_JOB_KIND}  # 보고서 종류 -> 다시 시도할 AI 작업
RUNNING_DELETE = "진행 중인 조사는 지울 수 없어요."


def _link(url: str) -> dict:
    """화면에 낼 출처 주소. 안전한 http(s) 주소가 아니면 `href` 를 비워 글자만 보이게 한다."""
    safe = clean_url(url) if isinstance(url, str) else None
    return {"href": safe, "host": urlsplit(safe).hostname if safe else ""}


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


def _follow_up_root(run: ResearchRun) -> int | None:
    """후속 질문 실행이면 원래 보고서 번호."""
    return next((rid for rid in (root_report_id(r) for r in run.reports if r.kind == QUESTION_KIND) if rid is not None), None)


def _without_follow_ups(db: Session, runs: list[ResearchRun]) -> list[ResearchRun]:
    roots = {rid for rid in (_follow_up_root(r) for r in runs) if rid is not None}
    alive = set(db.scalars(select(ResearchReport.id).where(ResearchReport.id.in_(roots)))) if roots else set()
    return [r for r in runs if _follow_up_root(r) not in alive]


def _tab_counts(db: Session) -> dict[str, int]:
    """구역 탭의 숫자: 조사 수(이어서 물은 것은 원래 조사에 든다)와 보관을 뺀 자료 수."""
    runs = _without_follow_ups(db, db.query(ResearchRun).options(selectinload(ResearchRun.reports)).all())
    return {"research": len(runs), "research/candidates": materials.active_count(db)}


def _keep_tabs(tabs):
    return [t._replace(keep=True) for t in tabs]  # 0건이어도 늘 같은 자리에 (휴대폰은 칸을 똑같이 나눈다)


READ_COOKIE = "research_read"  # 이 사람이 연 조사 가운데 가장 늦게 나온 것의 때 ("사람번호:때"). 읽음 표시는 이 브라우저에만 남긴다 (DB 에 두지 않는다)


def _read_until(request: Request, user: User) -> datetime | None:
    who, _, when = request.cookies.get(READ_COOKIE, "").partition(":")
    if who != str(user.id):  # 같은 컴퓨터를 다른 사람이 썼다
        return None
    try:
        return datetime.fromisoformat(when).replace(tzinfo=None)
    except ValueError:
        return None


def _mark_read(request: Request, response: Response, user: User, run: ResearchRun) -> None:
    done, before = view.done_at(run), _read_until(request, user)
    if done is not None and (before is None or done > before):
        response.set_cookie(READ_COOKIE, f"{user.id}:{done.isoformat()}", max_age=60 * 60 * 24 * 400, path="/research", httponly=True, samesite="lax")


@router.get("")
def list_runs(request: Request, q: str = "", kind: str = "", page: str = "1", user: User = Depends(require_user), db: Session = Depends(get_db)):
    """리서치 › 조사 내용: 핵심 한 줄이 제목인 조사 목록 (시안 2026-12-31)."""
    runs = db.query(ResearchRun).options(selectinload(ResearchRun.reports)).order_by(ResearchRun.started_at.desc(), ResearchRun.id.desc()).all()
    runs = _without_follow_ups(db, runs)  # 후속 질문은 원래 조사 화면에 이어 붙어 보인다 (2026-12-21)
    everything = len(runs)
    q = q.strip()
    fresh = view.to_read(db, runs, _read_until(request, user), datetime.now()) if not q and not kind and page in ("", "1") else None  # 찾거나 걸러 볼 때는 목록만
    if q:
        runs = [r for r in runs if q.lower() in _search_text(r) or q.casefold() in view.headline(db, r).casefold()]
    counts = {code: sum(1 for r in runs if view.run_kind(r) == code) for code in view.RUN_KINDS}  # 구분 탭의 건수: 검색어를 적용한 목록 기준
    total = len(runs)
    kind = kind if kind in view.RUN_KINDS else ""
    if kind:
        runs = [r for r in runs if view.run_kind(r) == kind]
    pg = paginate(runs, page)
    picked = materials.counts_by_run(db, [r.id for r in pg.items])
    schedule = get_schedule(db)
    return render(request, "research/list.html", pg=pg, months=view.by_month([view.run_row(db, r, picked.get(r.id, 0), q) for r in pg.items]), q=q, kind=kind,
                  tabs=_keep_tabs(ui.seg_tabs(request, "kind", list(view.RUN_KINDS.items()), counts, kind, total)), everything=everything, view=view, fresh=fresh,
                  schedule_day=WEEKDAYS[schedule.weekday] if schedule.enabled else None, scope_counts=_tab_counts(db), scope_in_page=True)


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
        raise HTTPException(status_code=403, detail="질문 맡기기 화면을 다시 열어 주세요 (보안 확인 값이 맞지 않아요).")


@redraws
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
    typed = {"topic": topic, "questions": questions, "due": due}  # 오류로 다시 그릴 때는 적은 그대로 (비운 주제를 채워 돌려주지 않는다)
    first = next((q for q in map(str.strip, questions.splitlines()) if q), "")
    if not first or (len(first) < 2 and not topic.strip()):  # 질문이 주제가 될 때 "주제를 적어 주세요" 라고 말하지 않는다
        return _ask_page(request, status_code=400, error=ui.FieldError("질문은 2글자 이상 적어 주세요." if first else "질문을 적어 주세요.", "questions"), form=typed)
    topic = topic.strip() or first[:QUESTION_TOPIC_MAX]  # 주제를 비우면 첫 질문이 주제다 (입력 쉽게 2027-01-01)
    try:
        report = start_question(db, user.id, topic, questions, due, via=QUESTION_VIA_WEB,
                                internal_domains=request.app.state.settings.research_internal_domains)
    except QuestionProblem as e:
        said = str(e)  # 고칠 칸을 가리킨다: 접힌 칸이면 화면이 그 줄을 펴서 보낸다
        field = next((f for word, f in (("질문", "questions"), ("주제", "topic"), ("기한", "due")) if said.startswith(word)), None)
        return _ask_page(request, status_code=400, error=ui.FieldError(said, field) if field else said, form=typed)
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
        rep = run.reports[0] if run.reports else None
        query = f"?{request.url.query}" if request.url.query else ""
        if not query and rep is not None and rep.status == "done":  # 끝난 답은 읽기 칸에 바로 편다
            query = f"?item={rep.id}-answer-0"
        return RedirectResponse(f"/research/runs/{root.run_id}{query}#fu-{rep.id if rep else ''}", status_code=303)
    response = _run_page(request, db, run)
    _mark_read(request, response, user, run)
    return response


def _run_ctx(db: Session, run: ResearchRun, item: str = "") -> dict:
    """조사 상세의 목차·읽기 칸에 필요한 값 (전체 화면과 읽기 칸 조각이 함께 쓴다). `item` 이 없거나 틀리면 첫 항목."""
    report_ids = [r.id for r in run.reports]
    question_report = next((r for r in run.reports if r.kind == QUESTION_KIND), None)
    fus = []
    for rep in follow_ups(db, question_report.id) if question_report is not None else []:
        asker = db.get(User, rep.run.requester_id) if rep.run is not None and rep.run.requester_id else None
        name = (asker.name or asker.username) if asker else ""
        day = ui.short_datetime(rep.run.started_at, date.today()) if rep.run is not None else ""
        fus.append({"report": rep, "run": rep.run, "who": " · ".join(x for x in (name, day) if x), "questions": [x for x in (rep.request or {}).get("questions") or [] if isinstance(x, str)]})
    rows = view.entries(db, run, fus, materials.registered(db, report_ids), item_thread_counts(db, report_ids))
    chosen = view.find_entry(rows, item)
    trends = [e for e in rows if e.group in RESEARCH_AREAS]
    # 모든 동향이 같은 "본문 미확인" 이유뿐이면 줄마다 배지를 달지 않고 조사 전체에 안내 한 번 (서버가 웹 페이지를 열 수 없을 때는 늘 이렇다)
    unopened_all = bool(trends) and all(e.flag == "unopened" and not e.notes for e in trends)
    return {"run": run, "rows": rows, "groups": view.grouped(rows), "entry": chosen or (rows[0] if rows else None), "chosen": chosen is not None, "follow_ups": fus,
            "question_report": question_report, "unopened_all": unopened_all, "picked": len({e.material.id for e in rows if e.material is not None}),
            "src": SourceLookup(db, ui=True), "link": _link, "view": view}


@redraws
def _run_page(request: Request, db: Session, run: ResearchRun, *, status_code: int = 200, fu_error: str | None = None, fu_text: str = "", flash=None):
    ctx = _run_ctx(db, run, request.query_params.get("item", ""))
    question = question_view(ctx["question_report"])
    requester = db.get(User, run.requester_id) if run.requester_id else None
    failed = [{"report": r, "name": report_name(r), "area": materials.area_of(r)} for r in run.reports if r.status == "failed" and r.kind != QUESTION_KIND]
    waiting = [{"report": r, "name": report_name(r)} for r in run.reports if r.status not in ("done", "failed") and r.kind != QUESTION_KIND]
    kw = {"flash": flash} if flash is not None else {}
    return render(request, "research/run.html", status_code=status_code, fu_error=fu_error, fu_text=fu_text, title=view.headline(db, run), counts=view.counts_text(run),
                  insights=view.insights(db, run), csrf=_ask_csrf(request), fu_limits={"count": QUESTION_MAX_COUNT, "daily": QUESTION_DAILY_PER_USER, "open": QUESTION_OPEN_PER_USER},
                  question=question, requester=requester, failed=failed, waiting=waiting, undo=_undo_pick(request, db, ctx),
                  similar=_asking(request, db, ctx), **kw, **ctx)


def _asking(request: Request, db: Session, ctx: dict) -> dict | None:
    """스크립트 없이 담기를 눌러 돌아왔을 때(`?ask=1`) 비슷한 자료를 묻는다."""
    entry = ctx["entry"]
    if request.query_params.get("ask") != "1" or entry is None or not entry.pickable or entry.material is not None:
        return None
    return _similar_view(db, db.get(ResearchReport, entry.report_id), entry.key)


def _undo_pick(request: Request, db: Session, ctx: dict) -> dict | None:
    """방금 담은 것의 "되돌리기" (알림이 보이는 동안만): 담기가 돌려보낸 주소의 `undo_id` 가 이 항목의 자료이고, 그 뒤 다른 사람이 손대지 않았을 때."""
    entry, raw = ctx["entry"], request.query_params.get("undo_id", "")
    if entry is None or entry.material is None or str(entry.material.id) != raw.partition("-")[0]:
        return None
    row, user = materials.joined(db, entry.material, entry.report_id, entry.key), request.state.user
    if user is None or (row.created_by_id != user.id if row is not None else not materials.still_mine(entry.material, user.id)):
        return None
    return {"material": entry.material, "entry": entry, "shelf": raw.endswith("-shelf")}


@redraws
def _reader(request: Request, db: Session, run_id: int, item: str, **extra):
    """읽기 칸 조각 (app.js 와 htmx 가 갈아 끼운다)."""
    run = db.get(ResearchRun, run_id)
    ctx = _run_ctx(db, run, item) if run is not None else None
    if ctx is None or not ctx["chosen"]:
        raise HTTPException(status_code=404, detail="항목을 찾을 수 없어요.")
    return render(request, "research/_reader.html", **ctx, **extra)


@router.get("/runs/{run_id}/read")
def read_item(run_id: int, request: Request, item: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)):
    return _reader(request, db, run_id, item)


@router.post("/runs/{run_id}/candidate")
def register_candidate(
    run_id: int, request: Request, source: str = Form(""), report_id: int = Form(...), index: int = Form(...), choice: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror),
):
    """조사 항목을 리서치 자료로 담는다. 보던 자리에 남는다. 비슷한 자료가 있으면 먼저 묻고(`choice` 가 비어 있을 때),
    `choice` 가 "new" 면 따로 담고 자료 번호면 그 자료에 묶는다."""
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
        raise HTTPException(status_code=400, detail=f"기존 솔루션을 밀자는 제안은 {ontology.CANDIDATE_SHORT}로 담지 않아요.")
    key, fragment = f"{source}:{index}", bool(request.headers.get("HX-Request"))
    param = materials.item_param(report.id, key)
    back = f"/research/runs/{run_id}?item={param}"
    if not choice and materials.registered(db, [report.id]).get(f"{report.id}:{key}") is None and materials.similar(db, report, key) is not None:
        return _reader(request, db, run_id, param, similar=_similar_view(db, report, key)) if fragment else RedirectResponse(f"{back}&ask=1", status_code=303)
    shelf = False
    if choice not in ("", "new"):
        material = db.get(Solution, wanted) if (wanted := parse_id(choice)) is not None else None
        if material is None or not candidates.is_candidate(material):
            raise HTTPException(status_code=404, detail="묶을 자료를 찾을 수 없어요.")
        shelf = material.candidate_shelved_at is not None
        created, code = materials.join(db, material, report, key, user.id), "candidate_joined"
        if not created:
            material = materials.registered(db, [report.id]).get(f"{report.id}:{key}") or material
    else:
        material, created = register_item(db, report, source, index, user)
        code = "candidate_registered"
        if not created and materials.shelve(db, material, False):  # 보관해 둔 그 자료를 다시 꺼낸다
            created, shelf, code = True, True, "candidate_unshelved"
    moved = move_item_threads(db, report.id, key, material)  # 그 항목의 대화는 자료를 따라간다 (대화 화면 등록과 같은 규칙)
    if created or moved:
        db.commit()
        mirror.sync(material)
    else:
        db.rollback()
    if not created:
        code = "already_registered"
    if fragment:
        db.expire_all()
        return _reader(request, db, run_id, param, done=notices.lookup(code), undo_shelf=shelf, undoable=created)
    return notices.redirect(back + (f"&undo_id={material.id}{'-shelf' if shelf else ''}" if created else ""), code)


def _similar_view(db: Session, report: ResearchReport, key: str) -> dict | None:
    found = materials.similar(db, report, key)
    if found is None:
        return None
    first = next(iter(materials.seen(db, [found])[found.id]), None)
    return {"material": found, "found": first}


@router.post("/runs/{run_id}/candidate/undo")
def undo_candidate(
    run_id: int, request: Request, material_id: int = Form(...), item: str = Form(""), shelf: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror),
):
    """방금 담은 것을 되돌린다: 묶었으면 풀고, 다시 꺼낸 것이면 도로 보관하고, 새로 만들었으면 지운다(그 사이 누가 고쳤거나 메모·첨부·연결이 생겼으면 그대로 두고 알린다)."""
    material = get_or_404(db, Solution, material_id)
    report_id, _, rest = item.partition("-")
    rid, key = parse_id(report_id), rest.replace("-", ":", 1)
    if rid is None or not candidates.is_candidate(material):
        raise HTTPException(status_code=404, detail="되돌릴 자료를 찾을 수 없어요.")
    guards.hold(db, material)  # 아래에서 본 것이 지울 때까지 그대로이게
    code = "candidate_unpicked"
    if materials.joined(db, material, rid, key) is not None:
        if materials.unjoin(db, material, rid, key, user.id, shelve_again=bool(shelf)):
            db.commit()
            mirror.sync(material)
        else:
            db.rollback()
            code = "candidate_unpick_kept"
    elif shelf and materials.still_mine(material, user.id) and materials.shelve(db, material, True):
        db.commit()
        mirror.sync(material)
    elif can_delete(user, material) and materials.can_unpick(db, material, rid, key, user.id):
        materials.threads_back(db, material)
        db.flush()
        mirror.remove(material)
        clear_file_targets(db, "solution", material.id)
        db.delete(material)
        db.commit()
    else:
        db.rollback()
        code = "candidate_unpick_kept"
    if request.headers.get("HX-Request"):
        db.expire_all()
        return _reader(request, db, run_id, item, done=notices.lookup(code))
    return notices.redirect(f"/research/runs/{run_id}?item={item}", code)


CANDIDATES = "/research/candidates"


MOVED_SEEN_COOKIE = "research_moved_seen"  # 옮겨 온 안내를 닫은 때 (옮긴 때와 같으면 다시 보이지 않는다)


def _group_choices(request: Request, current: str) -> list[dict]:
    keep = [(k, v) for k, v in request.query_params.multi_items() if k not in ("group", "page", "notice", "nt", "undo_id", "pick")]
    return [{"code": c, "label": label, "href": f"{CANDIDATES}?{urlencode([*keep, ('group', c)])}", "active": c == current} for c, label in view.MATERIAL_GROUPS.items()]


@router.get("/candidates")
def list_candidates(request: Request, q: str = "", show: str = "", group: str = "kind", run: str = "", moved: str = "",
                    user: User = Depends(require_user), db: Session = Depends(get_db)):
    """리서치 › 리서치 자료 한눈판: 담은 자료를 종류나 조사로 묶어 모두 펼친다 (시안 2026-12-31)."""
    state = candidates.move_state(db) or {}
    if moved == "seen":  # "옮겨 왔어요" 안내의 확인
        response = RedirectResponse(CANDIDATES, status_code=303)
        response.set_cookie(MOVED_SEEN_COOKIE, state.get("at", ""), max_age=60 * 60 * 24 * 400, path=CANDIDATES, httponly=True, samesite="lax")
        return response
    everything = candidates.listing(db, selectinload(Solution.partner), selectinload(Solution.field), selectinload(Solution.business_types), selectinload(Solution.files))
    seen, uses, infos = materials.seen(db, everything), using.uses(db, everything, user), using.describe(db, everything)
    q, show, group = q.strip(), show if show in view.MATERIAL_SHOW else "", group if group in view.MATERIAL_GROUPS else "kind"
    only = db.get(ResearchRun, int(run)) if run.isascii() and run.isdigit() and len(run) < 18 else None
    needle = q.casefold()

    def match(s: Solution) -> bool:
        if only is not None and not any(f.run_id == only.id for f in seen[s.id]):
            return False
        text = [s.name, s.summary, s.description, s.candidate_memo, s.tags, *(u.name or "" for u in uses[s.id]), *(f"{f.title}\n{f.body}\n{f.reason}" for f in seen[s.id])]
        return not needle or needle in "\n".join(x or "" for x in text).casefold()

    rows = [s for s in everything if match(s)]
    active = [s for s in rows if s.candidate_shelved_at is None]
    lists = {"": active, "used": [s for s in active if uses[s.id]], "unused": [s for s in active if not uses[s.id]], "shelf": [s for s in rows if s.candidate_shelved_at is not None]}
    if only is not None and not show and not active and lists["shelf"]:  # 그 조사의 자료를 모두 보관했으면 보관을 보여 준다
        show = "shelf"
    tabs = _keep_tabs(ui.seg_tabs(request, "show", list(view.MATERIAL_SHOW.items()), {k: len(v) for k, v in lists.items()}, show, len(active)))
    admin = user.role == ontology.USER_ROLE_ADMIN
    undo = request.query_params.get("undo_id", "")
    undo = next((s for s in everything if str(s.id) == undo and s.candidate_shelved_at is not None and materials.still_mine(s, user.id)), None)
    return render(request, "research/candidates.html", total=len(everything), shown=lists[show], columns=view.spread(view.material_groups(group, lists[show], seen)), seen=seen, uses=uses, infos=infos,
                  q=q, show=show, tabs=tabs, group=group, group_choices=_group_choices(request, group), only=only, view=view, undo=undo,
                  moved=len(candidates.undoable(db)) if state.get("moved") and request.cookies.get(MOVED_SEEN_COOKIE) != state.get("at") else 0,
                  suspects=[] if q or show or only else [(s, can_delete(user, s)) for s in candidates.suspects(db)], waiting=candidates.waiting_count(db) if admin else 0,
                  undoable=len(candidates.undoable(db)) if admin else 0, scope_counts=_tab_counts(db), scope_in_page=True)


def _candidate(db: Session, solution_id: int) -> Solution:
    solution = get_or_404(db, Solution, solution_id)
    if not candidates.is_candidate(solution):
        raise HTTPException(status_code=404, detail="리서치 자료를 찾을 수 없어요.")
    return solution


USE_ROWS = 5  # "쓰기" 칸에 보이는 최근 기록 수 (더 있을 때만 찾기 칸을 보인다)


def _use_kinds() -> dict[str, str]:
    """"쓰기"의 탭: 자료를 받을 수 있는 유형만 (눌러도 아무 일이 없는 탭을 두지 않는다)."""
    return {code: label for code, label in ontology.MATERIAL_PICKS.items() if code in ontology.MATERIAL_PICKS_ON}


def _use_ctx(db: Session, user: User, s: Solution, kind: str = "", q: str = "") -> dict | None:
    """"쓰기" 칸: 고른 유형의 최근 기록과 붙어 있는지. 보관한 자료는 쓰지 않으므로 None. 붙이기는 `POST /materials/<유형>/<번호>/add` 가 한다."""
    if s.candidate_shelved_at is not None:
        return None
    kinds = _use_kinds()
    kind = kind if kind in kinds else next(iter(kinds))
    new, rows = ontology.MATERIAL_NEW.get(kind), using.targets(db, user, s.id, kind, q, limit=USE_ROWS + 1)
    return {"kind": kind, "label": kinds[kind], "kinds": list(kinds.items()), "q": q.strip(),
            "rows": rows[:USE_ROWS], "find": bool(q.strip()) or len(rows) > USE_ROWS, "new": new.format(id=s.id) if new else None}


def _candidate_ctx(db: Session, user: User, s: Solution, kind: str = "", q: str = "") -> dict:
    found = materials.seen(db, [s])[s.id]
    chats = db.scalar(select(func.count()).select_from(AIThread).where(AIThread.target_type == "solution", AIThread.target_id == s.id)) or 0
    info = using.info(db, s)
    return {"s": s, "found": found, "info": info, "partly": using.partly(info.state, info.sources_total, info.sources_unopened),
            "uses": using.uses(db, [s], user)[s.id], "wins": lineage.material_wins(db, user, s.id), "added": materials.added(db, s, found), "chats": chats, "memo_max": materials.MEMO_MAX, "use": _use_ctx(db, user, s, kind, q), "src": SourceLookup(db, ui=True), "link": _link, "view": view}


@router.get("/candidates/{solution_id}/preview")
def candidate_preview(solution_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """한눈판 미리보기 조각."""
    return render(request, "research/_material.html", **_candidate_ctx(db, user, _candidate(db, solution_id)))


@router.get("/candidates/{solution_id}/use")
def candidate_use(solution_id: int, request: Request, kind: str = "", uq: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)):
    """"쓰기" 칸 조각: 유형을 바꾸거나 이름으로 찾을 때."""
    s = _candidate(db, solution_id)
    use = _use_ctx(db, user, s, kind, uq)
    if use is None:
        raise HTTPException(status_code=404, detail="보관한 자료예요. 다시 꺼낸 뒤에 쓸 수 있어요.")
    return render(request, "research/_use.html", s=s, use=use, in_panel=request.headers.get("X-In-Panel") == "1")


def _shelf_back(request: Request, solution_id: int) -> str:
    """보관·꺼내기 뒤 갈 곳: 보던 한눈판(조건 그대로), 아니면 그 자료."""
    ref = urlsplit(request.headers.get("referer", ""))
    if ref.netloc != request.url.netloc or ref.path != CANDIDATES:
        return candidates.url(solution_id)
    keep = [(k, v) for k, v in parse_qsl(ref.query) if k not in ("notice", "nt", "undo_id", "prev")]
    return CANDIDATES + (f"?{urlencode(keep)}" if keep else "")


@router.post("/candidates/{solution_id}/shelf")
def shelf_candidate(solution_id: int, request: Request, on: str = Form(""), undo: str = Form(""), seen: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db),
                    mirror: KnowledgeMirror = Depends(get_mirror)):
    """보관하기(on=1)·다시 꺼내기. 지우지 않으므로 묻지 않고, 내가 보관했으면 되돌리기를 준다 (동료가 먼저 보관해 둔 것에는 주지 않는다).
    되돌리기는 `undo` 와 `seen`(내가 보관한 때)을 함께 보낸다: 마지막으로 고친 사람이 나이고 보관한 때가 그대로일 때만 꺼낸다.
    그사이 다른 사람이 고쳤거나 꺼냈다가 다시 보관했으면, 또는 `seen` 이 비었으면 그대로 두고 알린다 (2027-01-01)."""
    solution = _candidate(db, solution_id)
    back = _shelf_back(request, solution_id)
    if undo or seen:
        guards.hold(db, solution)
        if solution.candidate_shelved_at is None:
            return notices.redirect(back, "candidate_unshelved")
        if solution.candidate_shelved_at.isoformat() != seen or not materials.still_mine(solution, user.id):
            return notices.redirect(back, "candidate_shelf_kept")
    changed = materials.shelve(db, solution, on == "1")
    if changed:
        db.commit()
        mirror.sync(solution)
    if on == "1" and changed:
        back += ("&" if "?" in back else "?") + f"undo_id={solution_id}"
    return notices.redirect(back, "candidate_shelved" if on == "1" else "candidate_unshelved")


@router.post("/candidates/{solution_id}/memo")
def candidate_memo(solution_id: int, request: Request, memo: str = Form(""), was: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db),
                   mirror: KnowledgeMirror = Depends(get_mirror)):
    """자료에 사람이 덧붙이는 메모. 여는 동안 다른 사람이 고쳤으면(`was` 가 지금 글과 다르면) 지우지 않고 뒤에 이어 붙인다."""
    solution = _candidate(db, solution_id)
    text, was, now = (x.replace("\r\n", "\n").strip() for x in (memo, was, solution.candidate_memo or ""))
    if was != now and now and now not in text:
        text = f"{now}\n{text}" if text else now
    solution.candidate_memo = text[:materials.MEMO_MAX]
    db.commit()
    mirror.sync(solution)
    return notices.redirect(_shelf_back(request, solution_id), "saved")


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


def detail_ctx(db: Session, user: User, solution: Solution, use: str = "", uq: str = "") -> dict:
    """리서치 자료 상세가 더 받는 값. 자료를 올린 뒤처럼 다른 라우터가 다시 그릴 때도 같다 (`solutions.detail_page` 가 부른다)."""
    ctx = _candidate_ctx(db, user, solution, use, uq)
    ns = next_step.for_materials(db, user, [solution], {solution.id: len(ctx["uses"])}).get(solution.id)
    first = ctx["info"].found or (ctx["found"][0] if ctx["found"] else None)
    source = next((href for x in (first.sources if first else []) if (href := _link(x.get("url") or "")["href"])), "")
    ns = next_step_sources.for_material(solution, ns, ctx["info"].state, len(ctx["uses"]), source)
    return {**{k: v for k, v in ctx.items() if k != "s"}, "use_open": bool(use) and ctx["use"] is not None, "ns": ns}


@router.get("/candidates/{solution_id}")
def candidate_page(solution_id: int, request: Request, use: str = "", uq: str = "", notice: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)):
    solution = get_or_404(db, Solution, solution_id)
    if not candidates.is_candidate(solution):
        return RedirectResponse(f"/solutions/{solution.id}" + (f"?{request.url.query}" if request.url.query else ""), status_code=303)
    if request.headers.get("X-In-Panel") == "1":  # 미리보기의 "쓰기"에서 붙이고 돌아왔다: 화면을 옮기지 않고 미리보기만 다시 그린다
        kind, _, target = request.headers.get("X-Used", "").partition(":")
        code = notices.lookup(notice)
        return render(request, "research/_material.html", use_open=True, done=code, put=(kind, target) if code and notice == "material_attached" and kind in _use_kinds() and target.isdigit() else None,
                      **_candidate_ctx(db, user, solution, kind))
    return detail_page(request, db, user, solution, **detail_ctx(db, user, solution, use, uq))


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
    materials.keep_items(db, report_ids)  # 담은 자료의 내용·출처·날짜는 남긴다 (조사를 지워도 자료는 지워지지 않는다)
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
