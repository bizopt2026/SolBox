"""팀 대화 화면 조각과 저장 (`app/team_chat.py` 가 규칙). 대화 칸은 영업기회·고객·솔루션 상세 화면 안에 그린다 (`templates/team_chat/`).

스크립트가 있으면 머리글 `X-Team-Chat: 1` 로 불러 글 목록 조각만 주고받고, 없으면 상세 화면으로 돌아간다. 볼 수 없는 대화의 주소는 `visibility` 가 404 로 막는다."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse, RedirectResponse
from sqlalchemy.orm import Session

from app import notices, team_chat, ui
from app.db import get_db
from app.guards import Once, form_once
from app.idparse import parse_id
from app.main import render
from app.models import User
from app.routers._common import PER_PAGE, Page
from app.security import require_user

router = APIRouter(prefix="/team-chat")
NOT_FOUND = "항목을 찾을 수 없어요."
ANCHOR = "#team-chat"


def _by_script(request: Request) -> bool:
    return request.headers.get("X-Team-Chat") == "1"


def shown_of(request: Request) -> int:
    """`?chat_n=200`: 보일 글 수 ("이전 글 더 보기"). 틀린 값은 기본."""
    return parse_id(request.query_params.get("chat_n", "")) or team_chat.SHOWN


def view_for(request: Request, db: Session, user: User, code: str, obj) -> team_chat.View:
    """상세 화면이 부른다: 저장하지 못한 글이 있으면(`_failed`) 그 글과 이유도 함께."""
    text, error = getattr(request.state, "team_chat_failed", ("", ""))
    form = getattr(request.state, "team_chat_form", None) or parse_id(request.query_params.get("chat_form", ""))
    return team_chat.view(db, user, code, obj, shown_of(request), text, error, form)


def _target_or_404(db: Session, user: User, code: str, target_id: int):
    obj = team_chat.find_target(db, user, code, target_id)
    if obj is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return obj


def _page(request: Request, db: Session, user: User, code: str, obj) -> Response:
    from app.routers import customers, opportunities, solutions

    if code == "opportunity":
        return opportunities._detail_page(request, db, user, obj)
    if code == "customer":
        return customers._detail_page(request, db, user, obj)
    return solutions.detail_page(request, db, user, obj)


def _failed(request: Request, db: Session, user: User, code: str, target_id: int, problem: team_chat.ChatProblem, text: str) -> Response:
    """저장하지 못했다: 쓴 글을 잃지 않게. 스크립트에는 이유만(글은 입력칸에 남아 있다), 없으면 글을 채운 상세 화면."""
    if _by_script(request):
        return PlainTextResponse(problem.text, status_code=problem.status)
    obj = _target_or_404(db, user, code, target_id)
    request.state.team_chat_failed = (text, problem.text)
    response = _page(request, db, user, code, obj)
    response.status_code = problem.status
    return response


@router.get("")
def inbox(request: Request, view: str = "me", page: str = "1", user: User = Depends(require_user), db: Session = Depends(get_db)):
    """받은 함 › 팀 대화: 나를 부른 글(처음) / 내가 낀 대화 / 우리 팀 전체."""
    view = view if view in dict(team_chat.INBOX_VIEWS) else "me"
    counts = team_chat.inbox_counts(db, user)
    new = team_chat.called_count(db, user)
    pages = max(1, -(-counts[view] // PER_PAGE))
    at = min(max(parse_id(page) or 1, 1), pages)
    pg = Page(items=team_chat.inbox(db, user, view, PER_PAGE, (at - 1) * PER_PAGE), page=at, pages=pages, total=counts[view], per_page=PER_PAGE)
    tabs = [ui.SegTab(code, name, counts[code], "/team-chat" if code == "me" else f"/team-chat?view={code}", code == view, keep=True, badge=new if code == "me" else 0)
            for code, name in team_chat.INBOX_VIEWS]
    return render(request, "team_chat/inbox.html", pg=pg, tabs=tabs, view=view, new=new, team=user.team, no_team=team_chat.NO_TEAM, nav_called_count=lambda: new)


@router.post("/read-all")
def read_all(user: User = Depends(require_user), db: Session = Depends(get_db)):
    team_chat.mark_all_read(db, user)
    return notices.redirect("/team-chat", "chat_all_read")


@router.get("/{code}/{target_id}")
def open_chat(code: str, target_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """저장 주소를 그대로 열었을 때(다시 열기·처리하는 중에 끊긴 제출): 그 기록의 대화 칸으로."""
    obj = _target_or_404(db, user, code, target_id)
    v = team_chat.View(code=code, obj_id=obj.id, name="", team_id=None)
    return RedirectResponse(f"{v.url}/list" if _by_script(request) else v.page + ANCHOR, status_code=303)


@router.get("/{code}/{target_id}/list")
def chat_list(code: str, target_id: int, request: Request, v: str = "", team: str = "",
              user: User = Depends(require_user), db: Session = Depends(get_db)):
    """글 목록 조각. `v` 가 지금과 같으면 204 (바뀐 것 없음), `team` 이 지금 내 팀과 다르면 409 (화면의 팀 이름이 낡았다)."""
    obj = _target_or_404(db, user, code, target_id)
    if team and parse_id(team) != user.team_id:
        return PlainTextResponse(team_chat.TEAM_CHANGED, status_code=409)
    chat = team_chat.view(db, user, code, obj, shown_of(request))
    if v and v == chat.version:
        return Response(status_code=204)
    return render(request, "team_chat/_list.html", chat=chat)


@router.post("/{code}/{target_id}")
def send(code: str, target_id: int, request: Request, text: str = Form(""), team: str = Form(""), to: list[str] = Form([]),
         user: User = Depends(require_user), db: Session = Depends(get_db), once: Once = Depends(form_once)):
    try:
        team_chat.send(db, user, code, target_id, text, parse_id(team), [parse_id(i) for i in to[:team_chat.MAX_MENTIONS]])
    except team_chat.ChatProblem as e:
        return _failed(request, db, user, code, target_id, e, text)
    except LookupError:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    db.commit()
    v = team_chat.View(code=code, obj_id=target_id, name="", team_id=None)
    if _by_script(request):
        return once.done(RedirectResponse(f"{v.url}/list?chat_n={shown_of(request)}", status_code=303))
    return once.done(notices.redirect(v.page + ANCHOR, "chat_sent"))


@router.post("/{code}/{target_id}/read")
def read(code: str, target_id: int, last: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db)):
    """`last` 번 글까지 읽었다 (PC 는 상세를 열 때, 휴대폰은 대화를 펼칠 때 스크립트가 보낸다)."""
    _target_or_404(db, user, code, target_id)
    team_chat.mark_read(db, user, code, target_id, parse_id(last) or 0)
    return Response(status_code=204)


@router.get("/messages/{message_id}/task")
def task_form(message_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """"후속 조치로 만들기" 폼. 스크립트에는 폼 조각만, 없으면 그 글 아래에 폼을 펼친 상세 화면으로."""
    m = team_chat.message(db, user, message_id)
    if m is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    code, target_id = team_chat.target_of(db, m)
    if not _by_script(request):
        page = team_chat.View(code=code, obj_id=target_id, name="", team_id=None).page
        return RedirectResponse(f"{page}?chat_form={m.id}&chat_n={team_chat.reach_of(db, m)}#chat-m-{m.id}", status_code=303)
    form = team_chat.open_task_form(db, user, message_id)
    if form is None:
        return PlainTextResponse(team_chat.MADE_ALREADY, status_code=409)
    return render(request, "team_chat/_task_form.html", form=form)


@router.post("/messages/{message_id}/task")
def make_task(message_id: int, request: Request, task: str = Form(""), owner_id: str = Form(""), due: str = Form(""),
              user: User = Depends(require_user), db: Session = Depends(get_db), once: Once = Depends(form_once)):
    try:
        code, target_id = team_chat.make_task(db, user, message_id, task, parse_id(owner_id), due)
    except LookupError:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    except team_chat.ChatProblem as e:
        if _by_script(request):
            return PlainTextResponse(e.text, status_code=e.status)
        m = team_chat.message(db, user, message_id)
        if m is None:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        code, target_id = team_chat.target_of(db, m)
        request.state.team_chat_form = team_chat.TaskForm(m.id, task, parse_id(owner_id), due, team_chat.teammates(db, user.team_id), e.text)
        response = _page(request, db, user, code, _target_or_404(db, user, code, target_id))
        response.status_code = e.status
        return response
    db.commit()
    v = team_chat.View(code=code, obj_id=target_id, name="", team_id=None)
    if _by_script(request):
        return once.done(RedirectResponse(f"{v.url}/list?chat_n={shown_of(request)}", status_code=303))
    return once.done(notices.redirect(f"{v.page}#chat-m-{message_id}", "chat_task"))


@router.post("/messages/{message_id}/delete")
def delete_message(message_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    try:
        code, target_id = team_chat.remove(db, user, message_id)
    except LookupError:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    db.commit()
    if _by_script(request):
        return Response(status_code=204)
    return notices.redirect(team_chat.View(code=code, obj_id=target_id, name="", team_id=None).page + ANCHOR, "chat_deleted")
