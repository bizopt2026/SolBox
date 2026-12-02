"""사업부 영업기회 화면 (자리표시: 대시보드·목록·상세는 뒤 과제에서 채운다)."""
from __future__ import annotations

from types import SimpleNamespace

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.main import render
from app.models import DeptOpportunity
from app.security import require_user

router = APIRouter(prefix="/dept-opportunities", dependencies=[Depends(require_user)])


@router.get("")
def dashboard():
    return RedirectResponse("/dept-opportunities/list", status_code=303)


@router.get("/list")
def list_page(request: Request):
    return render(request, "dept_opportunities/placeholder.html", pg=SimpleNamespace(total=0))


@router.get("/{dept_id}")
def detail(dept_id: int, request: Request, db: Session = Depends(get_db)):
    if db.get(DeptOpportunity, dept_id) is None:
        raise HTTPException(404)
    return render(request, "dept_opportunities/placeholder.html", pg=SimpleNamespace(total=0))
