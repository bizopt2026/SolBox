"""메모함 (2026-12-08): 띵즈 업무 할 일을 받아 두는 곳과, 띵즈가 부르는 받기 API.

- 화면 `/memos`: 내 메모만. "남길 메모 / 기록함 / 전체", 메모마다 "활동 기록으로 남기기" (`/activities/new?memo=<번호>`).
  회의 녹음 메모(제목 `[회의]`, `thingz.is_meeting`)는 "회의 정리" (`POST /activities/draft/memo/<번호>`: 바로 AI 정리).
- 내 정보의 "띵즈 연결": 연결 열쇠 만들기(한 번만 보여 준다)·끊기.
- API `/api/thingz/*`: 로그인 쿠키가 아니라 `Authorization: Bearer <열쇠>` 로만 받는다. 띵즈 앱(다른 주소)이 회사 PC 브라우저에서
  부르므로 CORS 를 열고 사내망 접근 사전 요청(`Access-Control-Request-Private-Network`)에도 답한다. 쿠키를 쓰지 않으니 출처는 `*`.
"""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import notices, thingz
from app.db import get_db
from app.main import render
from app.models import Memo, ThingzKey, User
from app.routers._common import paginate
from app.security import current_user, require_user
from app import ui

router = APIRouter()
api = APIRouter(prefix="/api/thingz")

BOXES = (("todo", "남길 메모"), ("recorded", "기록함"), ("all", "전체"))
DESCRIPTION = "띵즈의 업무 할 일이 저절로 모여요. 필요한 메모를 골라 활동 기록으로 남겨요. 나만 볼 수 있어요."


@router.get("/memos")
def memo_list(request: Request, box: str = "todo", q: str = "", page: str = "1", user: User = Depends(require_user), db: Session = Depends(get_db)):
    stmt = select(Memo).where(Memo.owner_id == user.id, Memo.removed.is_(False))
    q = q.strip()
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(or_(Memo.title.like(like, escape="\\"), Memo.notes.like(like, escape="\\"), Memo.project.like(like, escape="\\")))
    rows = list(db.scalars(stmt.order_by(Memo.received_at.desc(), Memo.id.desc())))
    counts = {"todo": sum(1 for m in rows if m.activity_id is None), "recorded": sum(1 for m in rows if m.activity_id is not None), "all": len(rows)}
    if box not in dict(BOXES):
        box = "todo"
    shown = [m for m in rows if box == "all" or (m.activity_id is None) == (box == "todo")]
    pg = paginate(shown, page)
    tabs = [t._replace(keep=True) if t.code == "todo" else t for t in ui.seg_tabs(request, "box", list(BOXES), counts, box, len(rows), with_all=False)]
    key = db.get(ThingzKey, user.id)
    return render(request, "memos/list.html", pg=pg, q=q, box=box, tabs=tabs, connected=key is not None, key=key,
                  description=DESCRIPTION, place=thingz.place, status_labels=thingz.STATUS_LABELS, is_meeting=thingz.is_meeting)


# ---------- 내 정보 › 띵즈 연결 ----------

@router.post("/account/thingz-key")
def make_key(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """새 연결 열쇠 (전 열쇠는 바로 못 쓴다). 열쇠는 이 응답에만 보인다 (다시 보여 줄 수 없다)."""
    from app.routers.account import _page

    key = thingz.new_key(db, user)
    return _page(request, user, new_key=key)


@router.post("/account/thingz-key/disconnect")
def delete_key(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    thingz.drop_key(db, user)
    return notices.redirect("/account", "thingz_disconnected")


# ---------- 띵즈가 부르는 API ----------

def _cors(resp: Response) -> Response:
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
    resp.headers["Access-Control-Allow-Private-Network"] = "true"  # 인터넷 주소의 띵즈가 사내망의 솔박스를 부르는 사전 요청 (Chrome)
    resp.headers["Access-Control-Max-Age"] = "600"
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _json(status: int, **body) -> Response:
    return _cors(JSONResponse(body, status_code=status))


@api.options("/memos")
@api.options("/ping")
def preflight() -> Response:
    return _cors(Response(status_code=204))


def _who(request: Request, db: Session) -> User | None:
    return thingz.user_for_key(db, request.headers.get("authorization"))


@api.get("/ping")
def ping(request: Request, db: Session = Depends(get_db)) -> Response:
    """띵즈 설정의 "연결 확인": 열쇠가 맞으면 누구의 메모함인지."""
    user = _who(request, db)
    if user is None:
        return _json(401, ok=False, error="연결 열쇠가 맞지 않아요. 솔박스 내 정보에서 새 열쇠를 만들어 넣어 주세요.")
    db.commit()
    return _json(200, ok=True, name=user.name or user.username)


@api.post("/memos")
async def receive(request: Request, db: Session = Depends(get_db)) -> Response:
    """띵즈 업무 할 일 묶음 `{"items": [...]}` 을 열쇠 주인의 메모로 (같은 할 일은 고쳐 쓴다)."""
    user = _who(request, db)
    if user is None:
        return _json(401, ok=False, error="연결 열쇠가 맞지 않아요. 솔박스 내 정보에서 새 열쇠를 만들어 넣어 주세요.")
    body = await request.body()
    if len(body) > thingz.MAX_BODY_BYTES:
        return _json(413, ok=False, error="한 번에 보낸 내용이 너무 커요.")
    try:
        data = json.loads(body.decode("utf-8"))
        result = thingz.save_items(db, user, data.get("items") if isinstance(data, dict) else None)
    except (ValueError, UnicodeDecodeError) as e:  # json.JSONDecodeError·thingz.BadItems 포함
        db.rollback()
        return _json(400, ok=False, error=str(e) if isinstance(e, thingz.BadItems) else "보낸 내용을 읽지 못했어요.")
    return _json(200, ok=True, **result)
