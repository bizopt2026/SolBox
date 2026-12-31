"""내 정보: 이름·아이디·권한 보기와 비밀번호 바꾸기 (로그인한 누구나)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.orm import Session

from app import notices, thingz
from app.db import get_db
from app.main import render
from app.models import User
from app.redraw import redraws
from app.security import PASSWORD_RULE, current_user, require_user, hash_password, password_problem, password_version, verify_password

router = APIRouter(prefix="/account")

WRONG_CURRENT = "현재 비밀번호가 맞지 않아요."
MISMATCH = "새 비밀번호와 확인이 서로 달라요."
SAME_AS_CURRENT = "현재 비밀번호와 다른 비밀번호를 정해 주세요."


@redraws
def _page(request: Request, user: User, error=None, status_code: int = 200, new_key: str | None = None):
    from sqlalchemy.orm import object_session

    from app.models import ThingzKey

    db = object_session(user)
    thingz_key = db.get(ThingzKey, user.id) if db is not None else None
    base_url = str(request.base_url).rstrip("/")  # 띵즈 설정에 넣을 솔박스 주소 (지금 이 화면을 연 주소)
    return render(request, "account/index.html", status_code=status_code, user=user, error=error, rule=PASSWORD_RULE,
                  must_change=bool(user.must_change_password), thingz_key=thingz_key, new_key=new_key, base_url=base_url)


@router.get("")
def account_page(request: Request, user: User = Depends(current_user)):
    return _page(request, user)


MAX_CONTACT = 200


@router.get("/deletions")
def my_deletions(request: Request, type: str = "", q: str = "", page: str = "1", user: User = Depends(require_user), db: Session = Depends(get_db)):
    """내가 지운 기록 (UX 2026-12-02 F20): 지운 뒤에도 무엇을 지웠는지 직접 확인한다. 되살리기는 관리자에게 (백업에서 복원)."""
    from app.routers.admin import deletions_view

    return deletions_view(request, db, type, q, page, mine=user)


@router.post("/contact")
def save_contact(
    request: Request, contact: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    """제안서 마무리 장에 쓰는 연락처 (전화·이메일 등 한 줄). 비우면 이름만 쓴다."""
    value = " ".join(contact.split())
    if len(value) > MAX_CONTACT:
        return _page(request, user, error=_field(f"연락처는 {MAX_CONTACT}자까지 쓸 수 있어요.", "contact"), status_code=400)
    user.contact = value or None
    db.commit()
    return notices.redirect("/account", "saved")


@router.post("/password")
def change_password(
    request: Request,
    current_password: str = Form(""), new_password: str = Form(""), confirm_password: str = Form(""),
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    if not verify_password(current_password, user.password_hash):
        return _page(request, user, error=_field(WRONG_CURRENT, "current_password"), status_code=400)
    if problem := password_problem(new_password, user.username):
        return _page(request, user, error=_field(problem, "new_password"), status_code=400)
    if new_password == current_password:
        return _page(request, user, error=_field(SAME_AS_CURRENT, "new_password"), status_code=400)
    if new_password != confirm_password:
        return _page(request, user, error=_field(MISMATCH, "confirm_password"), status_code=400)
    user.password_hash = hash_password(new_password)
    user.must_change_password = None
    had_key = thingz.forget_key(db, user)
    db.commit()
    request.session["pv"] = password_version(user)  # 이 로그인은 그대로, 다른 곳의 로그인은 끝난다
    return notices.redirect("/account", "password_changed_key" if had_key else "password_changed")


def _field(text: str, field: str):
    from app.ui import FieldError

    return FieldError(text, field)
