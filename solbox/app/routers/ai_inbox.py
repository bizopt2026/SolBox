"""AI 제안함 화면 (UX 개선 2026-11-26): 반영을 기다리는 모든 AI 제안. 반영·무시는 각 출처의 POST 로 보내고 `back` 으로 여기 돌아온다.

클릭 줄이기 (2026-12-21, 디자인팀 시안 A안): 종류별로 묶고 줄마다 체크해 "고른 n건 반영"(`POST /ai/inbox/apply`) 한 번에 반영한다.
반영은 줄 하나씩 각 출처의 반영 함수를 그대로 부른다 (영업기회 분석 `opportunity_ai.decide`, AI 대화 `routers.cowork.apply_one`,
담당자 정보 `contact_suggestions.apply`). 그 사이 바뀌었거나 이미 처리한 제안은 건너뛰고 몇 건인지 알린다."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy.orm import Session

from app import ai_inbox, notices
from app.db import get_db
from app.idparse import parse_id
from app.knowledge import KnowledgeMirror, get_mirror
from app.main import render
from app.models import User
from app.security import require_user

router = APIRouter(prefix="/ai")
INBOX = "/ai/inbox"
MAX_PICKS = 200  # 한 번에 반영하는 줄 수 상한


@router.get("/inbox")
def inbox(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    rows = ai_inbox.pending(db)
    return render(request, "ai_inbox.html", rows=rows, groups=ai_inbox.grouped(rows), checked=ai_inbox.checked_by_default, back=INBOX)


def back_target(back: str, default: str) -> str:
    """반영·무시 뒤에 돌아갈 곳: AI 제안함에서 눌렀으면 제안함, 아니면 원래 화면 (다른 주소는 받지 않는다)."""
    return INBOX if back == INBOX else default


def _ids(key: str, n: int) -> list[int] | None:
    parts = key.split(":")[1:]
    ids = [parse_id(x) for x in parts]
    return ids if len(ids) == n and all(i is not None for i in ids) else None


def _apply_opportunity(db: Session, mirror: KnowledgeMirror, user: User, key: str) -> bool:
    from app import opportunity_ai as oai, visibility
    from app.models import Opportunity
    from app.routers._common import resync_objects

    ids = _ids(key, 3)
    opp = db.get(Opportunity, ids[0]) if ids else None
    if opp is None or not visibility.sees(db, user, opp):
        return False
    try:
        code = oai.decide(db, opp, ids[1], ids[2], user.id, True)
        if code == "ai_stale":
            db.rollback()
            return False
        db.commit()
    finally:
        db.info.pop("change_source", None)
        db.info.pop("change_evidence", None)
    db.refresh(opp)
    mirror.sync(opp)
    resync_objects(db, mirror, [opp.customer, opp.bm])
    return True


def _apply_cowork(db: Session, mirror: KnowledgeMirror, user: User, key: str) -> bool:
    from app import cowork
    from app.routers import cowork as cowork_routes

    ids = _ids(key, 3)
    if ids is None:
        return False
    try:
        t, obj, m, s = cowork_routes._decide(db, *ids)
    except HTTPException:
        db.rollback()
        return False
    if s.get("state") != "pending" or s.get("kind") in (cowork.WEB_KIND, cowork.REGISTER_KIND):
        db.rollback()
        return False
    return cowork_routes.apply_one(db, mirror, t, obj, m, s, user) == "cowork_applied"


def _apply_contact(db: Session, mirror: KnowledgeMirror, user: User, key: str) -> bool:
    from app import contact_suggestions as cs
    from app.models import ContactSuggestion
    from app.routers.contacts import _sync_company, _sync_opportunities

    ids = _ids(key, 1)
    s = db.get(ContactSuggestion, ids[0]) if ids else None
    if s is None or s.state != "pending" or s.field == "person":
        return False
    contact = s.contact
    done = cs.apply(db, s, user) == "applied"
    db.commit()
    _sync_company(db, mirror, contact.company)
    _sync_opportunities(db, mirror, [contact])
    return done


APPLIERS = {"o": _apply_opportunity, "c": _apply_cowork, "p": _apply_contact}


@router.post("/inbox/apply")
def apply_picked(
    pick: list[str] = Form([]), user: User = Depends(require_user), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror),
):
    """고른 제안을 한 번에 반영한다. 고른 것이 없으면 아무것도 바꾸지 않는다. 결과 알림은 `ai_bulk.<반영 수>.<건너뛴 수>`."""
    keys = list(dict.fromkeys(k for k in pick if isinstance(k, str)))[:MAX_PICKS]
    if not keys:
        return notices.redirect(INBOX, "ai_bulk_none")
    applied = skipped = 0
    for key in keys:
        fn = APPLIERS.get(key.split(":", 1)[0])
        if fn is not None and fn(db, mirror, user, key):
            applied += 1
        else:
            skipped += 1
    return notices.redirect(INBOX, f"ai_bulk.{applied}.{skipped}")
