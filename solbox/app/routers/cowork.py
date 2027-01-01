"""AI 동료 칸 화면 (AI 코워크 ②): 새 대화·보내기·다시 시도·실시간 조각·제안 반영/무시·과제로 옮기기·대화 지우기. 규칙은 `app/cowork.py`."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import update
from sqlalchemy.orm import Session

from app import candidates, cowork, cowork_items, guards, notices, ontology
from app.ai.gate import keeps_text, require_ai_on
from app.db import get_db
from app.guards import Once, form_once, rev_form, Rev
from app.idparse import parse_id
from app.knowledge import KnowledgeMirror, get_mirror
from app.main import render
from app.models import AIMessage, AIThread, Initiative, User
from app.routers._common import get_or_404, resync_objects
from app.routers.ai_inbox import back_target
from app.security import ensure_can_delete, require_user

router = APIRouter(prefix="/cowork")


def _target_or_404(db: Session, code: str, target_id: int, item: str = ""):
    if code not in ontology.COWORK_TARGETS:
        raise HTTPException(status_code=404, detail="항목을 찾을 수 없어요.")
    obj = cowork.get_target(db, code, target_id, item)
    if obj is None:
        raise HTTPException(status_code=404, detail="항목을 찾을 수 없어요.")
    return obj


def _thread_url(t: AIThread) -> str:
    """POST 뒤 돌아갈 곳 (`cowork.thread_home`): 공간은 상세 화면의 대화 칸, 그 밖은 전용 대화 화면."""
    return cowork.thread_home(t)


def page(request: Request, db: Session, user: User, code: str, obj, status_code: int, item: str = "", **extra):
    """대화 칸 값(쓴 글·오류)과 함께 다시 그린다: 공간(사업 방향·과제)은 상세 화면, 그 밖은 전용 대화 화면."""
    from app.routers import ai_chat, initiatives, strategies

    if code == "strategy":
        return strategies._detail_page(request, db, user, obj, status_code=status_code, **extra)
    if code == "initiative":
        return initiatives._detail_page(request, db, user, obj, status_code=status_code, **extra)
    return ai_chat.chat_page(request, db, user, code, obj, status_code=status_code, item=item, **extra)


def _problem(text: str) -> str | None:
    if not text:
        return cowork.EMPTY_MESSAGE
    if len(text) > cowork.MAX_MESSAGE:
        return cowork.TOO_LONG
    return None


def _new_ai_off(request: Request, exc):
    text = exc.first("message").strip()
    if not text:
        return None
    with request.app.state.session_factory() as db:
        code, tid = request.path_params.get("code"), parse_id(str(request.path_params.get("target_id")))
        item = exc.first("item").strip()
        obj = cowork.get_target(db, code, tid, item) if tid is not None and code in ontology.COWORK_TARGETS else None
        if obj is None:
            return None
        return page(request, db, request.state.user, code, obj, 409, item, cowork_text=text, cowork_thread="new")


@router.post("/{code}/{target_id}/threads", dependencies=[Depends(require_ai_on)])
@keeps_text(_new_ai_off)
def new_thread(
    code: str, target_id: int, request: Request, message: str = Form(""), item: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db), once: Once = Depends(form_once),
):
    """새 대화: 첫 메시지와 작업을 한 번에 (대화 제목은 첫 메시지에서)."""
    item = item.strip()
    obj = _target_or_404(db, code, target_id, item)
    text = message.strip()
    if problem := _problem(text):
        return page(request, db, user, code, obj, 400, item, cowork_text=text, cowork_error=problem, cowork_thread="new")
    thread = AIThread(target_type=code, target_id=obj.id, target_item=item, title=cowork.thread_title(text), created_by_id=user.id)
    db.add(thread)
    db.flush()
    if cowork.start_job(db, thread, user, rows=[AIMessage(thread_id=thread.id, role="user", content=text, user_id=user.id)]) is None:
        raise HTTPException(status_code=409, detail=cowork.BUSY)
    return once.done(RedirectResponse(_thread_url(thread), status_code=303))


@router.post("/{code}/{target_id}/threads/web", dependencies=[Depends(require_ai_on)])
@keeps_text(_new_ai_off)
def new_web_thread(
    code: str, target_id: int, request: Request, message: str = Form(""), item: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db), once: Once = Depends(form_once),
):
    """새 대화를 웹 질문으로 시작: 첫 메시지가 웹 조사 요청이 된다."""
    item = item.strip()
    obj = _target_or_404(db, code, target_id, item)
    text = message.strip()
    if problem := _problem(text):
        return page(request, db, user, code, obj, 400, item, cowork_text=text, cowork_error=problem, cowork_thread="new")
    thread = AIThread(target_type=code, target_id=obj.id, target_item=item, title=cowork.thread_title(text), created_by_id=user.id)
    db.add(thread)
    db.flush()
    try:
        job = cowork.start_web_job(db, thread, user, text)
    except cowork.WebBusy:  # 대화는 만들지 않고, 쓴 글을 남긴 채 다시 그린다
        db.rollback()
        return page(request, db, user, code, obj, 409, item, cowork_text=text, cowork_error=cowork.WEB_BUSY, cowork_thread="new")
    if job is None:
        raise HTTPException(status_code=409, detail=cowork.BUSY)
    return once.done(RedirectResponse(_thread_url(thread), status_code=303))


def _thread_ai_off(request: Request, exc):
    text = exc.first("message").strip()
    if not text:
        return None
    with request.app.state.session_factory() as db:
        t = db.get(AIThread, request.path_params.get("thread_id"))
        obj = cowork.get_target(db, t.target_type, t.target_id, t.target_item) if t is not None else None
        if obj is None:
            return None
        return page(request, db, request.state.user, t.target_type, obj, 409, t.target_item, cowork_text=text, cowork_thread=str(t.id))


def _thread_and_target(db: Session, thread_id: int):
    t = get_or_404(db, AIThread, thread_id)
    obj = cowork.get_target(db, t.target_type, t.target_id, t.target_item)
    if obj is None:
        raise HTTPException(status_code=404, detail="항목을 찾을 수 없어요.")
    return t, obj


@router.post("/threads/{thread_id}/messages", dependencies=[Depends(require_ai_on)])
@keeps_text(_thread_ai_off)
def send(thread_id: int, request: Request, message: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db)):
    t, obj = _thread_and_target(db, thread_id)
    text = message.strip()
    extra = dict(item=t.target_item, cowork_text=text, cowork_thread=str(t.id))
    if problem := _problem(text):
        return page(request, db, user, t.target_type, obj, 400, cowork_error=problem, **extra)
    if cowork.is_busy(t):
        return page(request, db, user, t.target_type, obj, 409, cowork_error=cowork.BUSY, **extra)
    code, url = t.target_type, _thread_url(t)
    if cowork.start_job(db, t, user, rows=[AIMessage(thread_id=t.id, role="user", content=text, user_id=user.id)]) is None:
        return page(request, db, user, code, obj, 409, cowork_error=cowork.BUSY, **extra)
    return RedirectResponse(url, status_code=303)


@router.post("/threads/{thread_id}/web", dependencies=[Depends(require_ai_on)])
@keeps_text(_thread_ai_off)
def web_search(thread_id: int, request: Request, message: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db)):
    """[웹에서 찾기]: 입력칸의 글을 웹 조사 질문으로 보낸다 (사람 메시지와 작업을 한 번에)."""
    t, obj = _thread_and_target(db, thread_id)
    text = message.strip()
    extra = dict(item=t.target_item, cowork_text=text, cowork_thread=str(t.id))
    if problem := _problem(text):
        return page(request, db, user, t.target_type, obj, 400, cowork_error=problem, **extra)
    if cowork.is_busy(t):
        return page(request, db, user, t.target_type, obj, 409, cowork_error=cowork.BUSY, **extra)
    url = _thread_url(t)
    try:
        job = cowork.start_web_job(db, t, user, text)
    except cowork.WebBusy:  # 쓴 글을 남긴 채 다시 그린다 (보내기의 BUSY 와 같게)
        db.rollback()
        return page(request, db, user, t.target_type, obj, 409, cowork_error=cowork.WEB_BUSY, **extra)
    if job is None:
        return page(request, db, user, t.target_type, obj, 409, cowork_error=cowork.BUSY, **extra)
    return RedirectResponse(url, status_code=303)


@router.post("/threads/{thread_id}/retry", dependencies=[Depends(require_ai_on)])
def retry(thread_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    t, obj = _thread_and_target(db, thread_id)
    job = t.active_job
    last = t.messages[-1] if t.messages else None
    # 마지막 메시지가 사람의 말(또는 이어진 답이 실패한 웹 조사 메모)일 때만: 실패한 작업과 같은 종류로 다시 넣는다
    if job is None or job.status != ontology.JOB_FAILED or last is None or last.role not in ("user", "web"):
        raise HTTPException(status_code=400, detail="다시 시도할 수 있는 대화 작업이 없어요.")
    url = _thread_url(t)
    try:
        again = cowork.retry_job(db, t, user)
    except cowork.WebBusy:
        return notices.redirect(url, "cowork_web_busy")
    if again is None:
        return notices.redirect(url, "busy")
    return RedirectResponse(url, status_code=303)


@router.get("/threads/{thread_id}/live")
def live(thread_id: int, request: Request, kind: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)):
    """대화 조각: 대기·진행 중에는 맨 끝 말풍선만 스스로 다시 부르고, 끝나면 대화 구역 전체로 바꾼다.
    `kind` 는 조각이 그려질 때의 작업 종류: 작업이 바뀌었으면(웹 조사 → 이어진 답) 대화 전체를 다시 그려 웹 조사 메모를 바로 보인다."""
    t = db.get(AIThread, thread_id)
    obj = cowork.get_target(db, t.target_type, t.target_id, t.target_item) if t is not None else None
    if obj is None:
        return Response("", headers={"HX-Refresh": "true"})
    pnl = cowork.panel(db, t.target_type, obj, str(t.id), t.target_item)
    if cowork.is_busy(t) and (not kind or t.active_job is None or t.active_job.kind == kind):
        return render(request, "cowork/_tail.html", cw=pnl, thread=t)
    response = render(request, "cowork/_thread.html", cw=pnl, thread=t)
    response.headers["HX-Retarget"] = "#cowork-thread"
    response.headers["HX-Reswap"] = "outerHTML"
    return response


def _decide(db: Session, thread_id: int, message_id: int, sid: int):
    """대화·대상·메시지·제안. 메시지 줄에 먼저 쓰기 잠금을 잡고 다시 읽는다 (두 사람이 같은 답의 제안을 동시에 반영·무시해도 덮어쓰지 않게)."""
    t, obj = _thread_and_target(db, thread_id)
    db.execute(update(AIMessage).where(AIMessage.id == message_id).values(role=AIMessage.role))  # 쓰기 잠금
    m = db.get(AIMessage, message_id)
    if m is None or m.thread_id != t.id:
        raise HTTPException(status_code=404, detail="제안을 찾을 수 없어요.")
    db.refresh(m)
    s = next((x for x in m.suggestions or [] if x.get("id") == sid), None)
    if s is None:
        raise HTTPException(status_code=404, detail="제안을 찾을 수 없어요.")
    return t, obj, m, s


@router.post("/threads/{thread_id}/messages/{message_id}/suggestions/{sid}/apply")
def apply_suggestion(
    thread_id: int, message_id: int, sid: int, request: Request, back: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror),
    rev: Rev = Depends(rev_form),
):
    """제안 반영: AI가 읽은 뒤(`basis_rev`) 또는 화면을 연 뒤(`_rev`) 기록이 바뀌었으면 반영하지 않고 알린다. 이력에 "AI 제안"과 근거를 남긴다."""
    t, obj, m, s = _decide(db, thread_id, message_id, sid)
    url = back_target(back, _thread_url(t))  # AI 제안함에서 눌렀으면 제안함으로
    if s.get("kind") == cowork.WEB_KIND:  # 웹 질문은 기록에 반영하지 않는다 ([찾아보기] 로 웹 조사)
        db.rollback()
        return notices.redirect(url, "cowork_not_applicable")
    if s.get("state") != "pending":
        db.rollback()
        return notices.redirect(url, "cowork_decided")
    if s.get("kind") == cowork.REGISTER_KIND:
        return _register(db, mirror, t, obj, m, s, user)
    return notices.redirect(url, apply_one(db, mirror, t, obj, m, s, user, rev))


def apply_one(db: Session, mirror: KnowledgeMirror, t: AIThread, obj, m: AIMessage, s: dict, user: User, rev: Rev | None = None) -> str:
    """기록을 고치는 제안 하나를 반영하고 알림 코드를 돌려준다 (반영이면 커밋, 아니면 되돌린다). 제안 하나 [반영]과
    AI 제안함의 "고른 n건 반영"(클릭 줄이기 2026-12-21, `routers/ai_inbox.py`)이 함께 쓴다. 등록(`register`)·웹 질문은 여기서 다루지 않는다."""
    code = t.target_type
    if not cowork.has_rev(obj):  # 고칠 칸이 없는 대상 (리서치 항목): 등록 말고는 반영할 것이 없다
        db.rollback()
        return "cowork_not_applicable"
    if s.get("basis_rev") and s["basis_rev"] != guards.kept_rev(obj) or (rev is not None and guards.check_rev(obj, rev)):
        db.rollback()
        return "cowork_stale"
    old_rev = guards.kept_rev(obj)  # 위 검사를 통과했으니 AI가 읽은 기록 그대로 (같은 답의 나머지 제안을 이어서 반영하게 새 표시를 찍는다)
    db.info["change_source"], db.info["change_evidence"] = "ai", s.get("evidence", "")
    try:
        cowork.apply(db, obj, s, user=user)
    except cowork.MemoFull:
        db.rollback()
        return "cowork_memo_full"
    except cowork.SuggestionError:
        db.rollback()
        return "cowork_not_applicable"
    cowork.decide(m, s["id"], "applied", user)
    try:
        db.flush()  # 고친 기록의 updated_at 이 찍힌다
        db.refresh(obj)
        cowork.restamp(m, obj, old_rev, guards.kept_rev(obj))
        db.commit()
    finally:
        db.info.pop("change_source", None)
        db.info.pop("change_evidence", None)
    db.refresh(obj)
    if ontology.TYPES[code].mirror_path:  # 사본이 없는 대상(입찰 공고)은 건너뛴다
        mirror.sync(obj)
    if code == "opportunity":
        resync_objects(db, mirror, [obj.customer, obj.bm])
    if code == "customer_need":  # 고객 사본에 니즈의 상태와 분야가 적힌다
        resync_objects(db, mirror, [obj.customer])
    return "cowork_applied"


def _register(db: Session, mirror: KnowledgeMirror, t: AIThread, obj, m: AIMessage, s: dict, user: User):
    """`register` 제안 반영: 실행 화면 등록과 같은 함수(`research.register_item`, 쓰기 잠금 안에서 조회 뒤 만들기)로 등록하고,
    새로 만든 솔루션에만 제안의 이름·요약을 쓴 뒤 그 항목의 모든 대화를 솔루션으로 옮긴다. 이미 등록된 항목이면 덮어쓰지 않고 대화만 옮긴다.
    보고서는 고치지 않으므로 고침 표시 검사는 없다."""
    from app import research

    if not isinstance(obj, cowork_items.ResearchItem) or not research.can_register(obj.data):
        db.rollback()
        return notices.redirect(_thread_url(t), "cowork_not_applicable")
    db.info["change_source"], db.info["change_evidence"] = "ai", s.get("evidence", "")  # 다른 AI 반영처럼 이력에 "AI 제안"
    try:
        sol, created = research.register_item(db, obj.report, obj.source, obj.index, user)
        if created:
            sol.name = (s.get("value") or "").strip()[:research.REGISTER_NAME_MAX] or sol.name
            if (s.get("summary") or "").strip():
                sol.summary = s["summary"].strip()
        cowork.decide(m, s["id"], "applied", user)  # 옮기기(남은 제안 닫기)보다 먼저: 이 제안은 "반영함"
        research.move_item_threads(db, obj.report.id, obj.key, sol)
        db.commit()
    finally:
        db.info.pop("change_source", None)
        db.info.pop("change_evidence", None)
    mirror.sync(sol)
    return notices.redirect(cowork.chat_url("solution", sol.id, thread=t.id), "cowork_registered" if created else "already_registered")


@router.post("/threads/{thread_id}/messages/{message_id}/suggestions/{sid}/search", dependencies=[Depends(require_ai_on)])
def search_suggestion(
    thread_id: int, message_id: int, sid: int, back: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    """`web` 제안의 [찾아보기]: 제안 값을 질문으로 웹 조사를 넣고 제안을 "찾아봄"(applied)으로. 둘은 한 트랜잭션이라,
    앞의 웹 조사가 있거나 이 대화가 바쁘면 둘 다 되돌려 제안은 반영 대기로 남는다."""
    t, obj, m, s = _decide(db, thread_id, message_id, sid)
    url = back_target(back, _thread_url(t))
    if s.get("kind") != cowork.WEB_KIND:
        db.rollback()
        return notices.redirect(url, "cowork_not_applicable")
    if cowork.decide(m, sid, "applied", user) is None:
        db.rollback()
        return notices.redirect(url, "cowork_decided")
    try:
        job = cowork.start_web_job(db, t, user, s["value"])
    except cowork.WebBusy:
        db.rollback()
        return notices.redirect(url, "cowork_web_busy")
    if job is None:
        db.rollback()
        return notices.redirect(url, "busy")
    return notices.redirect(url, "cowork_web_started")


@router.post("/threads/{thread_id}/messages/{message_id}/suggestions/{sid}/dismiss")
def dismiss_suggestion(thread_id: int, message_id: int, sid: int, back: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db)):
    t, obj, m, s = _decide(db, thread_id, message_id, sid)
    url = back_target(back, _thread_url(t))
    if cowork.decide(m, sid, "dismissed", user) is None:
        db.rollback()
        return notices.redirect(url, "cowork_decided")
    db.commit()
    return notices.redirect(url, "cowork_dismissed")


@router.post("/threads/{thread_id}/move")
def move(thread_id: int, initiative_id: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db),
         mirror: KnowledgeMirror = Depends(get_mirror)):
    """솔루션·파트너·영업기회 화면에서 연 대화를 과제 공간으로 옮긴다. 처음 대상은 과제의 연결에 더한다."""
    t, obj = _thread_and_target(db, thread_id)
    if t.target_type in ontology.COWORK_SPACES:
        raise HTTPException(status_code=400, detail="이미 공간에 있는 대화예요.")
    if t.target_type not in cowork.MOVABLE:
        raise HTTPException(status_code=400, detail="이 대화는 과제로 옮길 수 없어요.")
    if candidates.is_candidate(obj):  # 옮기면 리서치 자료가 과제에 이어진다: 리서치 자료의 대화는 리서치에 둔다
        raise HTTPException(status_code=400, detail="리서치 자료의 대화는 과제로 옮길 수 없어요.")
    iid = parse_id(initiative_id)
    item = db.get(Initiative, iid) if iid is not None else None
    if item is None:
        return notices.redirect(_thread_url(t), "cowork_pick_initiative")
    rel = cowork.MOVABLE[t.target_type]
    linked = getattr(item, rel)
    if obj not in linked:
        setattr(item, rel, [*linked, obj])
    cowork.supersede(db, t)  # 옛 대상에 맞춘 제안은 과제에 반영할 수 없다
    t.origin_type, t.origin_id, t.origin_item = t.target_type, t.target_id, t.target_item
    t.target_type, t.target_id, t.target_item = "initiative", item.id, ""
    t.updated_at = datetime.now()
    db.commit()
    db.refresh(item)
    mirror.sync(item)
    mirror.sync(obj)
    return notices.redirect(_thread_url(t), "cowork_moved")


@router.post("/threads/{thread_id}/delete")
def delete_thread(thread_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    t = get_or_404(db, AIThread, thread_id)
    ensure_can_delete(user, t)
    url = cowork.home_url(t.target_type, t.target_id, t.target_item)
    db.delete(t)
    db.commit()
    return notices.redirect(url, "deleted")
