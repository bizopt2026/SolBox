"""전체 검색 화면."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app import search
from app.db import get_db
from app.main import render
from app.models import User
from app.security import require_user

router = APIRouter()


@router.get("/search")
def search_page(request: Request, q: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)):
    result = search.search(db, q)
    return render(request, "search/results.html", result=result, quick=search.quick_actions(q, with_name=result["state"] == "none"), min_chars=search.MIN_CHARS, per_type=search.PER_TYPE)


@router.get("/search/suggest")
def search_suggest(request: Request, q: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)):
    """위쪽 검색칸 미리보기 조각 (UX 2026-12-02 F18): 입력하는 동안 종류별 첫 줄들을 최대 SUGGEST_LIMIT 줄, 아래에 "모두 보기"·바로 만들기.
    검색 화면과 같은 search.search 를 쓴다 (질의 수는 기록 수와 무관). 스크립트가 없으면 이 조각을 부르지 않는다 (Enter 로 검색 화면)."""
    result = search.search(db, q)
    rows = []
    for g in result["groups"]:
        for i in g["rows"][:2]:
            rows.append({**i, "kind": g["label"], "marked": search.marked(i["label"], result["q"])})
    return render(request, "search/_suggest.html", result=result, rows=rows[: search.SUGGEST_LIMIT],
                  quick=search.quick_actions(q, with_name=result["state"] == "none"))
