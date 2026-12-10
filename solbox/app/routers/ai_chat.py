"""AI 대화 전용 화면 (AI 대화 넓히기 2026-12-10): `/ai/{대상}/{번호}` — 대화 목록·대화·이 기록의 맥락 카드.

대화 본문·보내기·반영·무시·지우기는 `routers/cowork.py` 의 조각과 POST 를 그대로 쓴다. 대상 정의는 `cowork.TARGETS` 한 곳."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app import cowork, ontology
from app.db import get_db
from app.main import render
from app.models import ResearchReport, Solution, User
from app.security import require_user

router = APIRouter(prefix="/ai")
NOT_FOUND = "항목을 찾을 수 없어요."
CRUMB_CODES = {"research_report": "research_run"}  # 경로(메뉴 묶음 › 메뉴)를 빌려 오는 유형: 리서치 보고서는 메뉴가 없어 리서치 실행의 경로


def _research_origin(db: Session, obj) -> dict | None:
    """솔루션을 리서치에서 등록했고 보고서가 남아 있으면 맥락 카드의 "출처" 줄 (보고서 날짜와 그 조사 화면 주소)."""
    if not isinstance(obj, Solution) or obj.origin_type != ontology.ORIGIN_RESEARCH or not obj.origin_id:
        return None
    report = db.get(ResearchReport, obj.origin_id)
    if report is None:
        return None
    return {"label": f"리서치 {report.run.started_at.date().isoformat()} 보고서", "url": f"/research/runs/{report.run_id}"}


def chat_page(request: Request, db: Session, user: User, code: str, obj, status_code: int = 200, item: str = "", **extra):
    """전용 대화 화면. `extra` 는 대화 칸 값(`cowork_text`·`cowork_error`·`cowork_thread`): 오류로 다시 그릴 때 쓴 글을 지킨다."""
    target = cowork.TARGETS[code]
    chosen = extra.get("cowork_thread") or request.query_params.get("thread")
    cw = cowork.panel(db, code, obj, chosen, item)
    return render(request, "cowork/page.html", status_code=status_code, cw=cw, cw_code=code, cw_obj=obj,
                  name=target.name(obj), back=target.detail_url(obj), crumb_code=CRUMB_CODES.get(code, code), facts=target.facts(obj), origin=_research_origin(db, obj), **extra)


def _open(request: Request, db: Session, user: User, code: str, target_id: int, item: str = ""):
    obj = cowork.get_target(db, code, target_id, item)
    if obj is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return chat_page(request, db, user, code, obj, item=item)


@router.get("/research_report/{report_id}/{item}")
def research_item_chat(report_id: int, item: str, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """리서치 보고서 안의 항목 하나(예 `suggestion:3`)를 두고 하는 대화. 대상 정의에 없으면 404."""
    return _open(request, db, user, "research_report", report_id, item)


@router.get("/{code}/{target_id}")
def record_chat(code: str, target_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    return _open(request, db, user, code, target_id)
