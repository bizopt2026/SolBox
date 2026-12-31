"""사업기획 › 목표 진척 ('27 목표, 2026-12-15): 연간 목표 대비 실적. 읽기만 하는 화면이고 세는 법은 `app/goals.py` 한 곳이다."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app import goals, money, ontology, ui, visibility
from app.db import get_db
from app.idparse import parse_id
from app.main import render
from app.models import User
from app.security import require_user

router = APIRouter()


def _today() -> date:
    from app.routers.home import today

    return today()


@router.get("/goals")
def goal_progress(request: Request, year: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)):
    now = _today()
    ys = goals.years()
    picked = n if (n := parse_id(year)) in ys else goals.default_year(now)
    data = goals.progress(db, picked, now, user=user) if picked is not None else None
    tabs = [ui.SegTab(str(y), f"{y}년", None, f"/goals?year={y}", y == picked) for y in ys]
    return render(request, "goals/progress.html", data=data, tabs=tabs, money=money, today=now,
                  partial=not visibility.sees_all(user), team=ontology.GOAL_TEAM_NAME)
