"""본부 영업기회 AI ① 건별 솔루션 매칭 (작업 `dept_opp_upsell`)·② 역방향 찾기·③ 가져오기 뒤 브리핑. 도구 없이 프롬프트에 담은 재료만 쓴다.
영업기회 이름·발주처·비고와 솔루션 소개는 신뢰할 수 없는 글이라 `<<<DATA … DATA>>>` 로 감싼다. 결과는 초안(`ai_suggestions`)이다."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import candidates, dept_opps, materials, ontology
from app.ai.runner import ClaudeError, ClaudeRunner
from app.ai.tasks import HANDLERS, load_prompt, run_json
from app.config import Settings
from app.models import DeptOppSolution, DeptOppThemeRun, DeptOpportunity, DeptOpportunityImport, Solution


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
    found = dept_opps.point_materials(db, rows)  # 리서치 자료 몇 건: 솔루션이 없어도 자료만으로 포인트가 된다 (사용자 결정 2026-12-31)
    if not sols and not found:
        raise ClaudeError("bad_output", dept_opps.NO_SOLUTIONS_OR_MATERIALS)
    prompt = load_prompt(
        "dept_opp_upsell", opportunities=dept_opps.fence(dept_opps.opportunity_text(rows)),
        solutions=dept_opps.fence(dept_opps.material_text(sols) or "(없음)"), max_per=str(dept_opps.SUGGEST_MAX),
        research_materials=materials.prompt_block(found, numbered=True),
    )
    sent_solutions, sent_materials = {s.id for s in sols}, {m.id for m in found}
    out = run_json(db, runner, prompt, UpsellOut, settings, allowed_tools=(), timeout_s=settings.ai_timeout_s)
    rows = _mine(db, ids, job_id)  # 실행 중 바뀐 것을 다시 읽는다
    if not rows:
        return "superseded"
    cleaned = dept_opps.clean_suggestions(db, out.items, opp_ids={d.id for d in rows}, solution_ids=sent_solutions, material_ids=sent_materials)
    now = datetime.now()
    for d in rows:
        dept_opps.set_suggestions(d, cleaned.get(d.id, []), now)
        dept_opps.record_points(db, d)
        d.ai_job_id = None
    db.commit()
    return "ok"


HANDLERS[dept_opps.UPSELL_KIND] = _upsell

NO_SOLUTION = "솔루션을 찾을 수 없거나 보류 상태라 본부 건을 찾지 않아요."


def _for_solution(db: Session, input: dict, runner: ClaudeRunner, settings: Settings) -> str:
    """AI ② 솔루션 기준 역방향 찾기: 결과를 각 영업기회의 초안(`ai_suggestions`)에 그 솔루션 항목으로 넣는다.
    `ai_checked_at`·`ai_job_id` 는 ①의 몫이라 건드리지 않는다."""
    sid = input.get("solution_id")
    sol = candidates.get_solution(db, sid) if isinstance(sid, int) and not isinstance(sid, bool) else None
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
    sol = candidates.get_solution(db, sol.id)  # 실행 중 지워지거나 보류가 되었을 수 있다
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


class BriefingOut(BaseModel):
    summary: str = ""
    picks: list[Any] = []  # 모양이 어긋난 항목은 dept_opps.clean_briefing 이 버린다
    watch: list[Any] = []


NO_BRIEFING_SUMMARY = "AI 브리핑 요약이 비어 있어요."


def _briefing(db: Session, input: dict, runner: ClaudeRunner, settings: Settings) -> str:
    """AI ③ 가져오기 뒤 브리핑: 결과는 `DeptOpportunityImport.briefing`. 가져오기에 적힌 작업 번호가 이 작업일 때만 쓴다 (다시 만들기가 걸렸으면 옛 작업은 버린다)."""
    job_id = input.get("_job_id")
    imp_id = input.get("import_id")
    imp = db.get(DeptOpportunityImport, imp_id) if isinstance(imp_id, int) and not isinstance(imp_id, bool) else None
    if imp is None or imp.briefing_job_id != job_id:
        return "superseded"
    rows = dept_opps.briefing_material(db, imp)
    if not rows:
        raise ClaudeError("bad_output", dept_opps.NO_BRIEFING_MATERIAL)
    sols = dept_opps.solution_material(db)
    if not sols:
        raise ClaudeError("bad_output", dept_opps.NO_SOLUTIONS)
    prompt = load_prompt(
        "dept_opp_briefing", opportunities=dept_opps.fence(dept_opps.briefing_text(rows)), solutions=dept_opps.fence(dept_opps.material_text(sols)),
        max_picks=str(dept_opps.BRIEFING_PICKS_MAX), max_watch=str(dept_opps.BRIEFING_WATCH_MAX),
    )
    opp_ids, sent_solutions = {d.id for d, _ in rows}, {s.id for s in sols}
    out = run_json(db, runner, prompt, BriefingOut, settings, allowed_tools=(), timeout_s=settings.ai_timeout_s)
    db.refresh(imp)  # 실행 중 다시 만들기가 걸렸을 수 있다
    if imp.briefing_job_id != job_id:
        return "superseded"
    ok = set(db.scalars(select(Solution.id).where(Solution.id.in_(sent_solutions), Solution.stage != ontology.STAGE_HOLD)))  # 지금도 보류가 아닌 것
    cleaned = dept_opps.clean_briefing(out.summary, out.picks, out.watch, opp_ids=opp_ids, solution_ids=ok)
    if cleaned is None:
        raise ClaudeError("bad_output", NO_BRIEFING_SUMMARY)
    imp.briefing, imp.briefing_error = cleaned, ""
    db.commit()
    return "ok"


HANDLERS[dept_opps.BRIEFING_KIND] = _briefing


class ThemesOut(BaseModel):
    themes: list[Any] = []  # 모양이 어긋난 항목은 dept_opps.clean_themes 가 버린다


def _themes(db: Session, input: dict, runner: ClaudeRunner, settings: Settings) -> str:
    """AI ④ 업셀링 테마·공백 발굴: 결과는 `DeptOppThemeRun.themes`. 기록에 적힌 작업 번호가 이 작업일 때만 쓴다."""
    job_id = input.get("_job_id")
    rid = input.get("run_id")
    run = db.get(DeptOppThemeRun, rid) if isinstance(rid, int) and not isinstance(rid, bool) else None
    if run is None or run.job_id != job_id:
        return "superseded"
    rows, dropped = dept_opps.theme_material(db)
    if not rows:
        raise ClaudeError("bad_output", dept_opps.NO_THEME_MATERIAL)
    sols = dept_opps.solution_material(db)
    prompt = load_prompt(
        "dept_opp_themes", opportunities=dept_opps.fence(dept_opps.reverse_opportunity_text(rows)),
        solutions=dept_opps.fence(dept_opps.material_text(sols) if sols else "(없음)"),
        topics=dept_opps.fence(dept_opps.active_topic_names(db)), max_themes=str(dept_opps.THEME_MAX), max_keywords=str(dept_opps.THEME_KEYWORDS_MAX),
    )
    opp_ids, sent_solutions = {d.id for d in rows}, {s.id for s in sols}
    out = run_json(db, runner, prompt, ThemesOut, settings, allowed_tools=(), timeout_s=settings.ai_timeout_s)
    db.refresh(run)  # 실행 중 다시 찾기가 걸렸을 수 있다
    if run.job_id != job_id:
        return "superseded"
    ok = set(db.scalars(select(Solution.id).where(Solution.id.in_(sent_solutions), Solution.stage != ontology.STAGE_HOLD))) if sent_solutions else set()
    cleaned = dept_opps.clean_themes(out.themes, opp_ids=opp_ids, solution_ids=ok)
    if not cleaned:
        raise ClaudeError("bad_output", dept_opps.NO_THEMES)
    run.themes, run.sent, run.dropped, run.error = cleaned, len(rows), dropped, ""
    db.commit()
    return "ok"


HANDLERS[dept_opps.THEMES_KIND] = _themes
