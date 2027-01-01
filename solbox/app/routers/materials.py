"""리서치 자료 붙이기·빼기 (2026-12-31, 규칙은 app/materials.py). 자료 화면의 "쓰기"와 쓰는 기록의 "참고한 리서치 자료" 카드가 같은 주소를 쓴다."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException
from sqlalchemy.orm import Session

from app import candidates, guards, materials, notices, ontology, visibility
from app.db import get_db
from app.models import User
from app.security import require_user

router = APIRouter(prefix="/materials")


def _target(db: Session, user: User, target_type: str, target_id: int):
    """쓰는 기록. 없거나 볼 수 없는 팀 기록이면 404 (번호를 짐작해 남의 팀 기록에 붙이지 못하게)."""
    obj = materials.target(db, target_type, target_id)
    if obj is None or not visibility.sees(db, user, obj):
        raise HTTPException(status_code=404, detail=visibility.NOT_FOUND)
    if target_type == "report" and obj.status == ontology.REPORT_STATUS_CONFIRMED:  # 확정한 보고의 내용은 스냅숏이라 바뀌지 않는다
        raise HTTPException(status_code=409, detail="확정한 보고예요. 확정을 푼 뒤에 바꿔 주세요.")
    return obj


def _back(target_type: str, target_id: int, material_id: int | None, back: str) -> str:
    """누른 자리로 돌아간다: 자료 화면(`back=material`)이면 그 자료, 아니면 쓰는 기록의 자료 카드."""
    if back == "material" and material_id is not None:
        return candidates.url(material_id)
    step = "?step=result" if target_type == "report" else ""
    return f"{ontology.detail_url(target_type, target_id)}{step}#materials"


@router.post("/{target_type}/{target_id}/add")
def add(target_type: str, target_id: int, material_ids: list[int] = Form([]), back: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db)):
    _target(db, user, target_type, target_id)
    wanted = [s for s in materials.by_ids(db, material_ids) if s.candidate_shelved_at is None]
    if target_type == "report":  # 보고에는 한 줄만 넣는다: 새로 고르면 바뀐다
        wanted = wanted[:1]
        materials.set_attached(db, target_type, target_id, [s.id for s in wanted] or materials.attached_ids(db, target_type, target_id), user)
        done = wanted
    else:
        done = materials.attach(db, target_type, target_id, [s.id for s in wanted], user)
    db.commit()
    return notices.redirect(_back(target_type, target_id, wanted[0].id if wanted else None, back), "material_attached" if done else "material_attach_none")


@router.post("/{target_type}/{target_id}/remove")
def remove(target_type: str, target_id: int, material_id: int = Form(...), back: str = Form(""), undo: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db)):
    target = _target(db, user, target_type, target_id)
    if undo:
        guards.hold(db, target)
    if undo and not materials.attached_by(db, target_type, target_id, material_id, user):  # 그 사이 다른 사람이 빼거나 다시 붙였다
        return notices.redirect(_back(target_type, target_id, material_id, back), "link_undo_gone")
    done = materials.remove(db, target_type, target_id, material_id)
    db.commit()
    return notices.redirect(_back(target_type, target_id, material_id if done else None, back), "material_removed" if done else "material_attach_none")
