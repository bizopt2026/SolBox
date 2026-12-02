"""사업부 영업기회 AI ① 건별 솔루션 매칭 (작업 `dept_opp_upsell`). 도구 없이 프롬프트에 담은 재료만 쓴다.
영업기회 이름·발주처·비고와 솔루션 소개는 신뢰할 수 없는 글이라 `<<<DATA … DATA>>>` 로 감싼다. 결과는 초안(`ai_suggestions`)이다."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import dept_opps, ontology
from app.ai.runner import ClaudeError, ClaudeRunner
from app.ai.tasks import HANDLERS, load_prompt, run_json
from app.config import Settings
from app.models import DeptOppSolution, DeptOpportunity, Solution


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

NO_SOLUTION = "솔루션을 찾을 수 없거나 보류 상태라 사업부 건을 찾지 않습니다."


def _for_solution(db: Session, input: dict, runner: ClaudeRunner, settings: Settings) -> str:
    """AI ② 솔루션 기준 역방향 찾기: 결과를 각 영업기회의 초안(`ai_suggestions`)에 그 솔루션 항목으로 넣는다.
    `ai_checked_at`·`ai_job_id` 는 ①의 몫이라 건드리지 않는다."""
    sid = input.get("solution_id")
    sol = db.get(Solution, sid) if isinstance(sid, int) and not isinstance(sid, bool) else None
    if sol is None or sol.stage == ontology.STAGE_HOLD:
        raise ClaudeError("bad_output", NO_SOLUTION)
    rows = dept_opps.reverse_material(db, sol.id)
    if not rows:
        raise ClaudeError("bad_output", dept_opps.NO_DEPT_OPPS)
    prompt = load_prompt(
        "dept_opp_for_solution", solution=dept_opps.fence(dept_opps.reverse_solution_text(sol)),
        opportunities=dept_opps.fence(dept_opps.reverse_opportunity_text(rows)), max_items=str(dept_opps.REVERSE_MAX),
    )
    sent = {d.id for d in rows}
    out = run_json(db, runner, prompt, UpsellOut, settings, allowed_tools=(), timeout_s=settings.ai_timeout_s)
    sol = db.get(Solution, sol.id)  # 실행 중 지워지거나 보류가 되었을 수 있다
    if sol is None or sol.stage == ontology.STAGE_HOLD:
        return "superseded"
    items = dept_opps.clean_reverse(out.items, opp_ids=sent)
    taken = {oid for (oid,) in db.execute(select(DeptOppSolution.dept_opportunity_id).where(DeptOppSolution.solution_id == sol.id))}
    by_id = {d.id: d for d in db.scalars(select(DeptOpportunity).where(DeptOpportunity.id.in_([x["dept_opportunity_id"] for x in items])))} if items else {}
    for x in items:
        d = by_id.get(x["dept_opportunity_id"])
        if d is not None and d.id not in taken:  # 그 사이 후보가 된 건은 초안으로 되살리지 않는다
            dept_opps.put_suggestion(d, sol.id, x["reason"], x["confidence"])
    db.commit()
    return "ok"


HANDLERS[dept_opps.REVERSE_KIND] = _for_solution
