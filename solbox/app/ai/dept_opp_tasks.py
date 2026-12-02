"""사업부 영업기회 AI ① 건별 솔루션 매칭 (작업 `dept_opp_upsell`). 도구 없이 프롬프트에 담은 재료만 쓴다.
영업기회 이름·발주처·비고와 솔루션 소개는 신뢰할 수 없는 글이라 `<<<DATA … DATA>>>` 로 감싼다. 결과는 초안(`ai_suggestions`)이다."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import dept_opps
from app.ai.runner import ClaudeError, ClaudeRunner
from app.ai.tasks import HANDLERS, load_prompt, run_json
from app.config import Settings
from app.models import DeptOpportunity


class UpsellOut(BaseModel):
    items: list[Any] = []  # 모양이 어긋난 항목은 dept_opps.clean_suggestions 가 버린다


def _ids(input: dict) -> list[int]:
    return [i for i in (input.get("ids") or []) if isinstance(i, int) and not isinstance(i, bool)][: dept_opps.BATCH_MAX]


def _mine(db: Session, ids: list[int], job_id) -> list[DeptOpportunity]:
    """아직 이 작업이 걸린 건 (그 사이 다른 작업이 걸린 건은 그 작업의 몫이다)."""
    if not ids:
        return []
    D = DeptOpportunity
    return list(db.scalars(select(D).where(D.id.in_(ids), D.ai_job_id == job_id).order_by(D.id)))


def _upsell(db: Session, input: dict, runner: ClaudeRunner, settings: Settings) -> str:
    job_id = input.get("_job_id")
    ids = _ids(input)
    rows = _mine(db, ids, job_id)
    if not rows:
        return "superseded"
    sols = dept_opps.solution_material(db)
    if not sols:
        raise ClaudeError("bad_output", dept_opps.NO_SOLUTIONS)
    prompt = load_prompt(
        "dept_opp_upsell", opportunities=dept_opps.fence(dept_opps.opportunity_text(rows)),
        solutions=dept_opps.fence(dept_opps.material_text(sols)), max_per=str(dept_opps.SUGGEST_MAX),
    )
    sent_solutions = {s.id for s in sols}
    out = run_json(db, runner, prompt, UpsellOut, settings, allowed_tools=(), timeout_s=settings.ai_timeout_s)
    rows = _mine(db, ids, job_id)  # 실행 중 바뀐 것을 다시 읽는다
    if not rows:
        return "superseded"
    cleaned = dept_opps.clean_suggestions(db, out.items, opp_ids={d.id for d in rows}, solution_ids=sent_solutions)
    now = datetime.now()
    for d in rows:
        dept_opps.set_suggestions(d, cleaned.get(d.id, []), now)
        d.ai_job_id = None
    db.commit()
    return "ok"


HANDLERS[dept_opps.UPSELL_KIND] = _upsell
