"""리서치 자료 붙이기·빼기 (2026-12-31, 규칙은 app/materials.py). 자료 화면의 "쓰기"와 쓰는 기록의 "참고한 리서치 자료" 카드가 같은 주소를 쓴다."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException
from sqlalchemy.orm import Session

from app import candidates, materials, notices, ontology, visibility
from app.db import get_db
from app.models import User
from app.security import require_user

router = APIRouter(prefix="/materials")


def _target(db: Session, user: User, target_type: str, target_id: int):
    """쓰는 기록. 없거나 볼 수 없는 팀 기록이면 404 (번호를 짐작해 남의 팀 기록에 붙이지 못하게)."""
    obj = materials.target(db, target_type, target_id)
    if obj is None or not visibility.sees(db, user, obj):
        raise HTTPException(status_code=404, detail=visibility.NOT_FOUND)
    return obj


def _back(target_type: str, target_id: int, material_id: int | None, back: str) -> str:
    """누른 자리로 돌아간다: 자료 화면(`back=material`)이면 그 자료, 아니면 쓰는 기록의 자료 카드."""
    if back == "material" and material_id is not None:
        return candidates.url(material_id)
    return f"{ontology.detail_url(target_type, target_id)}#materials"


@router.post("/{target_type}/{target_id}/add")
def add(target_type: str, target_id: int, material_ids: list[int] = Form([]), back: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db)):
    _target(db, user, target_type, target_id)
    wanted = [s for s in materials.by_ids(db, material_ids) if s.candidate_shelved_at is None]
    done = materials.attach(db, target_type, target_id, [s.id for s in wanted], user)
    db.commit()
    return notices.redirect(_back(target_type, target_id, wanted[0].id if wanted else None, back), "material_attached" if done else "material_attach_none")


@router.post("/{target_type}/{target_id}/remove")
def remove(target_type: str, target_id: int, material_id: int = Form(...), back: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db)):
    _target(db, user, target_type, target_id)
    done = materials.remove(db, target_type, target_id, material_id)
    db.commit()
    return notices.redirect(_back(target_type, target_id, material_id if done else None, back), "material_removed" if done else "material_attach_none")
