"""AI 작업 상태 조각과 재시도."""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.ai.gate import require_ai_on
from app.ai.queue import enqueue, queue_position
from app.db import get_db
from app.main import render
from app.models import AIJob, User
from app.security import require_user

router = APIRouter(prefix="/jobs")


def _job_for(db: Session, job_id: int, user: User) -> AIJob:
    job = db.get(AIJob, job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="작업을 찾을 수 없어요.")
    if user.role != "admin" and job.requester_id != user.id:
        raise HTTPException(status_code=403, detail="본인이 요청한 작업만 볼 수 있어요.")
    return job


def _safe_next(value: str | None) -> str | None:
    """내부 경로만 허용한다 (`//host`, `/\\host` 같은 우회 차단)."""
    if value and value.startswith("/") and not value.startswith(("//", "/\\")) and "\\" not in value:
        return value
    return None


@router.get("/{job_id}/status")
def status(job_id: int, request: Request, next: str | None = None,
           user: User = Depends(require_user), db: Session = Depends(get_db)):
    job = _job_for(db, job_id, user)
    target = _safe_next(next)
    response = render(request, "jobs/_status.html", job=job, position=queue_position(db, job), next=target)
    if target and job.status in ("done", "failed"):
        response.headers["HX-Redirect"] = quote(target, safe="/?=&%#:@+,;~")
    return response


@router.post("/{job_id}/retry", dependencies=[Depends(require_ai_on)])
def retry(job_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    job = _job_for(db, job_id, user)
    if job.status != "failed":
        raise HTTPException(status_code=400, detail="실패한 작업만 다시 시도할 수 있어요.")
    if job.kind.startswith("cowork_"):  # 대화마다 작업 하나(active_job_id)·한 사람 웹 조사 하나를 지키는 곳은 대화 화면의 [다시 시도] (`cowork.retry_job`)
        raise HTTPException(status_code=400, detail="AI 대화 작업은 그 대화 화면의 [다시 시도]로 다시 해 주세요.")
    if job.kind == "contract_extract":  # 계약서 글은 작업이 끝나면 지운다 (원본·글을 보관하지 않음): 다시 하려면 계약서를 다시 올린다
        raise HTTPException(status_code=400, detail="계약서 읽기는 계약서를 다시 올려 주세요.")
    if job.kind == "memo_minutes":  # 메모와 작업의 짝(record_job_id)을 지키는 곳은 받은 메모의 [다시 시도]
        raise HTTPException(status_code=400, detail="회의록 정리는 받은 메모 화면의 [다시 시도]로 다시 해 주세요.")
    new = enqueue(db, job.kind, dict(job.input or {}), job.requester_id, job.priority)
    return {"job_id": new.id}
