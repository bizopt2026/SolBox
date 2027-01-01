"""사업기획 › 목표 진척 ('27 목표, 2026-12-15): 연간 목표 대비 실적. 읽기만 하는 화면이고 세는 법은 `app/goals.py` 한 곳이다."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app import goals, money, ontology, visibility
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
    picked = goals.asked_year(parse_id(year), now)
    data = goals.progress(db, picked, now, user=user) if picked is not None else None
    won = next((m for m in data["metrics"] if m.code == "won"), None) if data else None
    band = goals.band(db, data, now) if data else None
    asks = goals.asks(db, data, now) if data else {}
    if band is not None:  # 띠의 버튼과 같은 곳으로 가거나 같은 일(첫 수주)을 하는 줄 버튼은 두지 않는다 (같은 버튼은 한 화면에 한 번)
        same = {"won"} if band.code.startswith("goal_first_") else set()
        asks = {code: a._replace(label="", href="") if code in same or a.href == band.primary.href else a for code, a in asks.items()}
    marks = {m.code: at for m in (data["metrics"] if data else []) if (at := goals.mark(data, m, now)) is not None}
    return render(request, "goals/progress.html", data=data, year=picked, home_year=goals.default_year(now), other_years=goals.link_years(db, picked, now), why=goals.won_why(won, picked, now) if won is not None else [], gaps_shown=goals.GAPS_SHOWN, fix_label=goals.fix_label, marks=marks, money=money, today=now,
                  ns=band, asks=asks, year_line=goals.year_line(data, now) if data else "", partial=not visibility.sees_all(user), team=ontology.GOAL_TEAM_NAME)
