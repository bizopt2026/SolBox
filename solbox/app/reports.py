"""팀 업무 보고의 실적 집계. 보고서의 모든 숫자는 여기서 센다 (순수 함수: 기간만 받고 오늘 날짜를 보지 않는다).
질의 수는 기록 수와 무관하다 (목록은 selectinload / joinedload 로 한꺼번에 읽는다)."""
from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta

from sqlalchemy import and_, exists, func, or_, select, update
from sqlalchemy.orm import Session, aliased, joinedload, selectinload

from app import materials, money, ontology, report_periods
from app.visibility import belongs
from app.models import (
    AIJob, Activity, Customer, CustomerNeed, FollowUp, Opportunity, OpportunityStageChange, Partner, Proposal, Report, ReportPlanItem, Solution, User,
    Initiative, Strategy, WorkspaceChange, activity_opportunities, AlignmentNote, activity_light,
)


def _bounds(start: date, end: date) -> tuple[datetime, datetime]:
    """[시작 0시, 끝 다음 날 0시) — 끝 날짜의 하루 전체를 포함한다."""
    return datetime.combine(start, time.min), datetime.combine(end + timedelta(days=1), time.min)


def _in(col, lo: datetime, hi: datetime):
    return and_(col >= lo, col < hi)


def _activity_in(start: date, end: date):
    """활동 기록의 날짜 기준: `date`, 없으면 만든 날."""
    lo, hi = _bounds(start, end)
    return or_(and_(Activity.date.is_not(None), Activity.date >= start, Activity.date <= end), and_(Activity.date.is_(None), _in(Activity.created_at, lo, hi)))


def _count(db: Session, model, cond) -> int:
    return db.scalar(select(func.count()).select_from(model).where(cond)) or 0


def _followup_row(f: FollowUp) -> dict:
    return {
        "id": f.id, "task": f.task, "owner": f.owner, "due": f.due, "done_at": f.done_at,
        "activity_id": f.activity_id, "activity_title": f.activity.title if f.activity else "",
    }


BRIEF_LINES, BRIEF_CHARS = 2, 160  # 활동 한 건의 정리 줄: 정리본 앞 두 줄 (없으면 원문 첫 줄), 글자 수 상한


def activity_brief(summary_md: str | None, raw_text: str | None = None) -> str:
    """업무 보고에 넣는 활동 한 건의 짧은 정리: 정리본(마크다운)의 앞 두 줄, 정리본이 없으면 원문 첫 줄."""
    lines = _text_lines(summary_md or "")[:BRIEF_LINES] or _text_lines((raw_text or "")[:2000])[:1]
    text = " · ".join(lines)
    return text if len(text) <= BRIEF_CHARS else text[:BRIEF_CHARS - 1].rstrip() + "…"


def aggregate(db: Session, unit: str, start: date, end: date, team_id: int | None = None) -> dict:
    """기간 실적 (`_aggregate`). 팀 대화에서 나온 일은 넣지 않는다: 보고서는 관리자와 다른 팀도 보고 파일로 밖에 나간다 (2026-12-31)."""
    from app.visibility import without_chat_work

    with without_chat_work(db):
        return _aggregate(db, unit, start, end, team_id)


def _aggregate(db: Session, unit: str, start: date, end: date, team_id: int | None = None) -> dict:
    """`team_id` 팀의 [start, end] 기간 실적 (팀 단위 보고 2026-12-11: 팀 공유 기록은 그 팀 것, 공용 기록은 그 팀 사람이 만든 것만 센다 —
    `visibility.belongs`. 팀이 None 이면 팀이 정해지지 않은 기록이라 팀을 만들기 전에는 예전처럼 전부다). 사업 방향·과제 구역은 팀과 상관없이 TF 전체다. 날짜 기준: 활동은 `Activity.date`(없으면 만든 날), 니즈·영업기회·제안·솔루션·고객·파트너는 `created_at`,
    수주는 단계 변경 기록, 완료는 `done_at`, 기한 지남은 기간 마지막 날 기준 (다시 열어도 같은 값)."""
    lo, hi = _bounds(start, end)
    prev_start, prev_end = report_periods.prev_period(unit, start, end)

    def team(model):
        return belongs(model, team_id)

    from app import minutes  # 순환을 피해 늦게

    # 활동
    acts = db.scalars(
        select(Activity).where(_activity_in(start, end), team(Activity))
        .options(selectinload(Activity.customers), selectinload(Activity.opportunities), selectinload(Activity.projects))
        .order_by(Activity.date, Activity.created_at, Activity.id)
    ).all()
    activities, by_kind = [], {}
    for a in acts:
        by_kind[a.kind] = by_kind.get(a.kind, 0) + 1
        activities.append({
            "id": a.id, "date": a.date or a.created_at.date(), "kind": a.kind, "title": a.title,
            "customers": [c.name for c in a.customers], "brief": activity_brief(a.summary_md, a.raw_text) if minutes.for_ai(a) else "",  # 확인 전 회의록은 세기만 하고 글은 싣지 않는다
            "customer_ids": [c.id for c in a.customers], "opportunity_ids": [o.id for o in a.opportunities], "project_ids": [b.id for b in a.projects],
        })
    activities.sort(key=lambda x: (x["date"], x["id"]))
    activities_prev = _count(db, Activity, and_(_activity_in(prev_start, prev_end), team(Activity)))

    # 영업기회: 기간 중 단계가 바뀐 것 + 새로 생긴 것
    changed_ids = select(OpportunityStageChange.opportunity_id).where(_in(OpportunityStageChange.changed_at, lo, hi))
    opps = db.scalars(
        select(Opportunity)
        .where(or_(Opportunity.id.in_(changed_ids), _in(Opportunity.created_at, lo, hi)), team(Opportunity))
        .options(joinedload(Opportunity.customer), selectinload(Opportunity.stage_changes))
        .order_by(Opportunity.id)
    ).all()
    opportunities = []
    for o in opps:
        mine = sorted((c for c in o.stage_changes if lo <= c.changed_at < hi), key=lambda c: (c.changed_at, c.id))  # 같은 시각이면 번호순
        new = lo <= o.created_at < hi
        opportunities.append({
            "id": o.id, "name": o.name, "customer": o.customer.name if o.customer else "", "customer_id": o.customer_id,
            "from_stage": mine[0].from_stage if mine else "", "to_stage": mine[-1].to_stage if mine else o.stage, "new": new,
            "date": (mine[-1].changed_at if mine else o.created_at).date(),
        })
    won = _count(db, OpportunityStageChange, and_(OpportunityStageChange.to_stage == ontology.OPPORTUNITY_STAGE_WON, _in(OpportunityStageChange.changed_at, lo, hi),
                                                  OpportunityStageChange.opportunity_id.in_(select(Opportunity.id).where(team(Opportunity)))))

    # 제안: 기간 중 만들거나 진행한(고친) 것, 제안서를 만든 것
    prop_in = and_(or_(_in(Proposal.created_at, lo, hi), _in(Proposal.updated_at, lo, hi), _in(Proposal.deck_built_at, lo, hi)), team(Proposal))
    props = db.scalars(select(Proposal).where(prop_in).options(joinedload(Proposal.customer)).order_by(Proposal.id)).all()
    proposals = [
        {"id": p.id, "title": p.title, "customer": p.customer.name if p.customer else p.group_name, "status": p.status,
         "customer_id": p.customer_id, "opportunity_id": p.opportunity_id, "project_id": p.project_id,
         "date": max(d for d in (p.created_at, p.updated_at, p.deck_built_at) if d is not None and lo <= d < hi).date(),
         "deck_built": p.deck_built_at is not None and lo <= p.deck_built_at < hi} for p in props
    ]
    decks_built = _count(db, Proposal, and_(_in(Proposal.deck_built_at, lo, hi), team(Proposal)))

    # 후속 조치
    done_rows = db.scalars(
        select(FollowUp).where(FollowUp.done.is_(True), _in(FollowUp.done_at, lo, hi), team(FollowUp)).options(joinedload(FollowUp.activity).options(*activity_light())).order_by(FollowUp.done_at, FollowUp.id)
    ).all()
    overdue_rows = db.scalars(
        select(FollowUp)
        .where(FollowUp.due.is_not(None), FollowUp.due <= end, or_(FollowUp.done.is_(False), FollowUp.done_at >= hi), team(FollowUp))
        .options(joinedload(FollowUp.activity).options(*activity_light())).order_by(FollowUp.due, FollowUp.id)
    ).all()

    # 날짜를 몰라 빠진 기록 (기능 도입 전): done 인데 done_at 이 없는 후속 조치, 단계 변경 이력이 없는 영업기회 — 기간 안에 고쳐진 것만
    legacy_followups = _count(db, FollowUp, and_(FollowUp.done.is_(True), FollowUp.done_at.is_(None), _in(FollowUp.updated_at, lo, hi), team(FollowUp)))
    legacy_opps = _count(
        db, Opportunity,
        and_(_in(Opportunity.updated_at, lo, hi), ~exists().where(OpportunityStageChange.opportunity_id == Opportunity.id), team(Opportunity)),
    )

    # 새로 생긴 고객 니즈·솔루션·파트너·고객 (보고서의 "소싱·발굴" 묶음: 이름까지 보인다)
    need_rows = db.scalars(select(CustomerNeed).where(_in(CustomerNeed.created_at, lo, hi), team(CustomerNeed)).options(joinedload(CustomerNeed.customer)).order_by(CustomerNeed.created_at, CustomerNeed.id)).all()
    found = {
        "needs": [{"id": x.id, "date": x.created_at.date(), "name": _first_line(x.content) or "(내용 없음)",
                   "customer": x.customer.name if x.customer else (x.customer_name or ""), "customer_id": x.customer_id, "opportunity_id": x.opportunity_id}
                  for x in need_rows],
    }
    for key, model in (("solutions", Solution), ("partners", Partner), ("customers", Customer)):
        found[key] = [{"id": x.id, "date": x.created_at.date(), "name": x.name}
                      for x in db.scalars(select(model).where(_in(model.created_at, lo, hi), team(model)).order_by(model.created_at, model.id))]

    kpis = {
        "activities": len(activities),
        "activities_by_kind": by_kind,
        "activities_prev": activities_prev,
        "needs": len(found["needs"]),
        "opportunities_new": _count(db, Opportunity, and_(_in(Opportunity.created_at, lo, hi), team(Opportunity))),
        "won": won,
        "proposals_new": _count(db, Proposal, and_(_in(Proposal.created_at, lo, hi), team(Proposal))),
        "proposals_active": len(proposals),
        "decks_built": decks_built,
        "solutions_new": len(found["solutions"]),
        "customers_new": len(found["customers"]),
        "partners_new": len(found["partners"]),
        "followups_done": len(done_rows),
        "followups_overdue": len(overdue_rows),
    }
    workspace = workspace_section(db, lo, hi)
    act_ids = [a.id for a in acts]
    linked = set(db.scalars(select(activity_opportunities.c.opportunity_id).where(activity_opportunities.c.activity_id.in_(act_ids)))) if act_ids else set()
    opp_ids = {o["id"] for o in opportunities} | linked
    workspace["alignment"] = alignment_summary(db, opp_ids, {r["id"] for r in workspace["initiatives_changed"]})
    return {
        "workspace": workspace,
        "kpis": kpis,
        "activities": activities,
        "opportunities": opportunities,
        "proposals": proposals,
        "followups_done": [_followup_row(f) for f in done_rows],
        "followups_overdue": [_followup_row(f) for f in overdue_rows],
        "legacy_undated": legacy_followups + legacy_opps,
        "found": found,
        "links": True,  # 기록마다 고객·영업기회·프로젝트 번호가 있다 (이 칸이 없는 옛 스냅숏은 "계획/계획 외"를 가르지 않는다)
    }


# ---- 사업 방향·이슈·과제 (AI 코워크 ①). 기간 판단은 칸 이력(workspace_changes)의 시각, 이력이 없으면(도입 전) 지금 값 ----

def _status_at(obj, hi: datetime, changes: list) -> str | None:
    """기간 끝(hi 직전) 시점의 상태. 그때 아직 없던 기록은 None."""
    if obj.created_at >= hi:
        return None
    status_rows = [c for c in changes if c.field == "status"]
    done = [c for c in status_rows if c.changed_at < hi]
    if done:
        return done[-1].new_value
    return (status_rows[0].old_value or obj.status) if status_rows else obj.status


def _first_line(text: str | None) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return lines[0] if lines else ""


def workspace_section(db: Session, lo: datetime, hi: datetime) -> dict:
    """보고 기간의 사업 방향·이슈·과제. 숫자는 과제 목록(`/initiatives`)과 같은 규칙으로 센다 (기간 끝이 지금이면 목록 건수와 같다)."""
    by_init: dict[int, list] = {}
    by_strat: dict[int, list] = {}
    for ch in db.scalars(select(WorkspaceChange).order_by(WorkspaceChange.changed_at, WorkspaceChange.id)):
        if ch.initiative_id is not None:
            by_init.setdefault(ch.initiative_id, []).append(ch)
        elif ch.strategy_id is not None:
            by_strat.setdefault(ch.strategy_id, []).append(ch)
    items = db.scalars(select(Initiative).options(selectinload(Initiative.owner)).order_by(Initiative.id)).all()
    status_end = {i.id: _status_at(i, hi, by_init.get(i.id, [])) for i in items}

    strategies = []
    for s in db.scalars(select(Strategy).order_by(Strategy.id)):
        st = _status_at(s, hi, by_strat.get(s.id, []))
        if st is None:
            continue
        changed = any(lo <= c.changed_at < hi for c in by_strat.get(s.id, []) if c.field in ontology.STRATEGY_TRACKED_FIELDS) or lo <= s.created_at < hi
        if st != ontology.STRATEGY_STATUS_AGREED and not changed:
            continue
        mine = [i for i in items if i.strategy_id == s.id and status_end[i.id] is not None]
        strategies.append({"id": s.id, "title": s.title, "status": st, "changed": changed,
                           "open_tasks": sum(1 for i in mine if status_end[i.id] in ontology.INITIATIVE_OPEN),
                           "done_tasks": sum(1 for i in mine if status_end[i.id] == "done")})

    issues = [i for i in items if i.kind == ontology.INITIATIVE_KIND_ISSUE]
    issues_open = [{"id": i.id, "title": i.title, "status": status_end[i.id], "owner": (i.owner.name or i.owner.username) if i.owner else ""}
                   for i in issues if status_end[i.id] in ontology.INITIATIVE_OPEN]
    issues_new = sum(1 for i in issues if lo <= i.created_at < hi)
    issues_closed = sum(1 for i in issues if any(c.field == "status" and lo <= c.changed_at < hi for c in by_init.get(i.id, []))
                        and status_end[i.id] in ontology.INITIATIVE_CLOSED)

    changed_rows = []
    for i in items:
        mine = [c for c in by_init.get(i.id, []) if c.field == "status" and lo <= c.changed_at < hi]
        new = lo <= i.created_at < hi
        if not mine and not new:
            continue
        frm = "" if new else (mine[0].old_value if mine else "")
        changed_rows.append({"id": i.id, "title": i.title, "kind": i.kind, "from_status": frm, "to_status": status_end[i.id] or i.status,
                             "new": new, "progress": _first_line(i.progress)})
    return {"strategies": strategies, "issues_open": issues_open, "issues_new": issues_new, "issues_closed": issues_closed,
            "initiatives_changed": changed_rows}


def alignment_summary(db: Session, opp_ids: set[int], initiative_ids: set[int]) -> dict:
    """정렬 요약 (AI 코워크 ③): 기간에 움직인 진행 중 영업기회와 과제 가운데 최신 판단이 "방향 밖"인 것, 점검 전인 것의 수.
    판단은 지금의 최신 판단이다 (확정하면 스냅숏에 그때 값이 남는다)."""
    from app import alignment

    out = {"checked": 0, "unchecked": 0, "misaligned": []}
    from app import workspaces

    if not workspaces.active_strategies(db, date.today()) and not db.scalar(select(func.count()).select_from(AlignmentNote)):
        return out  # 잣대가 없어 점검할 수 없던 기간: "점검 전" 으로 세지 않는다
    for code, model, ids in (("opportunity", Opportunity, opp_ids), ("initiative", Initiative, initiative_ids)):
        objs = [o for o in db.scalars(select(model).where(model.id.in_(sorted(ids))).order_by(model.id)) if alignment.is_target(o)] if ids else []
        notes = alignment.latest_for(db, code, [o.id for o in objs])
        for o in objs:
            n = notes.get(o.id)
            if n is None:
                out["unchecked"] += 1
                continue
            out["checked"] += 1
            if n.verdict == "misaligned":
                out["misaligned"].append({"type": code, "id": o.id, "title": getattr(o, "title", None) or o.name, "reason": n.reason})
    return out


EMPTY_WORKSPACE = {"strategies": [], "issues_open": [], "issues_new": 0, "issues_closed": 0, "initiatives_changed": []}


def workspace_rows(data: dict) -> dict:
    """보고서 파일·화면의 표 행 (글). 옛 확정 스냅숏에는 구역이 없어 빈 것."""
    w = data.get("workspace") or EMPTY_WORKSPACE
    st, ini, kinds = ontology.STRATEGY_STATUSES, ontology.INITIATIVE_STATUSES, ontology.INITIATIVE_KINDS

    def change(r: dict) -> str:
        to = ini.get(r.get("to_status"), r.get("to_status") or "")
        if r.get("new"):
            return f"신규 · {to}"
        frm = ini.get(r.get("from_status"), r.get("from_status") or "")
        return f"{frm} → {to}" if frm else to

    return {
        "strategies": [(s.get("title", ""), st.get(s.get("status"), s.get("status") or ""), f"진행 {s.get('open_tasks', 0)} · 완료 {s.get('done_tasks', 0)}",
                        "이번 기간에 바뀜" if s.get("changed") else "") for s in w.get("strategies") or []],
        "issues": [(i.get("title", ""), ini.get(i.get("status"), i.get("status") or ""), i.get("owner", "")) for i in w.get("issues_open") or []],
        "initiatives": [(r.get("title", ""), kinds.get(r.get("kind"), r.get("kind") or ""), change(r), r.get("progress", "")) for r in w.get("initiatives_changed") or []],
        "issues_new": int(w.get("issues_new") or 0), "issues_closed": int(w.get("issues_closed") or 0),
        "misaligned": [(m.get("title", ""), ontology.label(m.get("type", "initiative")) if m.get("type") in ontology.TYPES else "", m.get("reason", ""))
                       for m in (w.get("alignment") or {}).get("misaligned") or []],
        "align_checked": int((w.get("alignment") or {}).get("checked") or 0), "align_unchecked": int((w.get("alignment") or {}).get("unchecked") or 0),
    }


# ---- 계획 이어짐 규칙 (보고 R 이 어느 보고를 점검하고 어떤 항목을 넘겨받는지는 여기서만 정한다) ----
# 한 보고의 계획 항목은 한 다음 보고만 점검하고 넘겨받는다: 다른 보고가 점검했거나(checked_in_report_id) 넘겨받은(carried_from_id) 항목이 있는
# 보고는 이미 "가져간" 보고다. 한번 점검하거나 넘겨받은 보고는 그 원래 보고에 묶인다 (나중에 사이 기간을 채워 확정해도 바뀌지 않는다).

def _anchored_source(db: Session, report: Report) -> Report | None:
    """이 보고가 이미 묶인 지난 보고: 이 보고가 점검 표시를 단 항목, 없으면 이 보고에 넘어온 줄의 원래 항목이 속한 보고.
    확정 전 보고는 그 원래 보고가 확정일 때만 묶인다 (넘겨준 보고의 확정을 풀면 다시 맞출 때 그 줄이 빠진다)."""
    if report.id is None:
        return None
    src_id = db.scalar(
        select(ReportPlanItem.report_id)
        .where(ReportPlanItem.checked_in_report_id == report.id, ReportPlanItem.report_id != report.id)
        .order_by(ReportPlanItem.id).limit(1)
    )
    if src_id is None:
        line, orig = aliased(ReportPlanItem), aliased(ReportPlanItem)
        src_id = db.scalar(
            select(orig.report_id).join(line, line.carried_from_id == orig.id)
            .where(line.report_id == report.id, orig.report_id != report.id)
            .order_by(line.id).limit(1)
        )
    src = db.get(Report, src_id) if src_id is not None else None
    if src is None or (report.status != ontology.REPORT_STATUS_CONFIRMED and src.status != ontology.REPORT_STATUS_CONFIRMED):
        return None
    return src


def same_team(team_id: int | None):
    """같은 팀의 보고 (팀 단위 보고 2026-12-11: 지난 계획 점검·넘김·같은 기간 보고 찾기는 팀 안에서만)."""
    return Report.team_id.is_(None) if team_id is None else Report.team_id == team_id


def find_existing(db: Session, team_id: int | None, unit: str, start: date) -> Report | None:
    """같은 팀·단위·시작일의 보고 (하나뿐이다: 유일 색인 `ux_reports_team_unit_period`). 거르지 않고 찾는다."""
    from app.visibility import unfiltered

    with unfiltered(db):
        return db.scalars(select(Report).where(same_team(team_id), Report.unit == unit, Report.period_start == start)).first()


def previous_report(db: Session, report: Report) -> Report | None:
    """지난 계획을 점검할 보고. 이 보고가 이미 묶인 보고가 있으면 그 보고 (`_anchored_source`).
    없으면 같은 팀·같은 단위의 확정 보고 중 이 보고보다 앞서는 가장 최근 것 (기간을 건너뛰어도 이어진다).
    그 보고의 항목을 이 보고가 아닌 다른 보고가 이미 점검했거나 넘겨받았으면 건너뛴다."""
    anchored = _anchored_source(db, report)
    if anchored is not None:
        return anchored
    line, orig = aliased(ReportPlanItem), aliased(ReportPlanItem)
    other_checked = ReportPlanItem.checked_in_report_id.is_not(None)
    other_line = line.report_id != Report.id
    if report.id is not None:
        other_checked = and_(other_checked, ReportPlanItem.checked_in_report_id != report.id)
        other_line = and_(other_line, line.report_id != report.id)
    checked = exists().where(ReportPlanItem.report_id == Report.id, other_checked)
    carried = exists().where(orig.report_id == Report.id, line.carried_from_id == orig.id, other_line)
    return db.scalars(
        select(Report)
        .where(Report.unit == report.unit, same_team(report.team_id), Report.status == ontology.REPORT_STATUS_CONFIRMED, Report.period_start < report.period_start, ~checked, ~carried)
        .order_by(Report.period_start.desc(), Report.id.desc())
        .limit(1)
    ).first()


def carry_targets(db: Session, report: Report) -> list[ReportPlanItem]:
    """이 보고가 넘겨받을 지난 항목: 점검할 항목 중 미완료(미착수·진행 중·점검 안 함)이고 다른 보고에 아직 넘어가지 않은 것.
    확정한 보고는 새로 넘겨받지 않는다 (빈 목록)."""
    if report.status == ontology.REPORT_STATUS_CONFIRMED:
        return []
    items = [i for i in items_to_check(db, report) if i.result in ontology.PLAN_CARRY_RESULTS]
    if not items:
        return []
    cond = ReportPlanItem.carried_from_id.in_([i.id for i in items])
    if report.id is not None:
        cond = and_(cond, ReportPlanItem.report_id != report.id)
    taken = set(db.scalars(select(ReportPlanItem.carried_from_id).where(cond)))
    return [i for i in items if i.id not in taken]


# ---- 계획 넘김 · 점검 · 확정 ----

NOTE_KEYS = ("kpi", "activities", "opps", "proposals", "check", "plan", "issues")


def items_to_check(db: Session, report: Report) -> list[ReportPlanItem]:
    """이 보고가 점검할 지난 계획 항목 (앞 보고의 계획 항목 전부, 앞 보고가 없으면 빈 목록)."""
    prev = previous_report(db, report)
    return list(prev.plan_items) if prev else []


def save_check(db: Session, report: Report, results: dict[int, tuple[str, str]]) -> None:
    """점검 결과 저장: 항목 번호 -> (결과 코드, 메모). 점검 대상이 아닌 번호는 무시하고, 코드가 목록 밖이면 빈 값(아직 점검 안 함).
    결과도 메모도 빈 줄은 점검하지 않은 것으로 둔다 (점검한 보고 표시를 달지 않는다).
    확정 전이면 이어서 넘길 항목을 다시 맞춘다 (확정 뒤에는 넘어온 줄을 건드리지 않는다). 커밋은 부르는 쪽이 한다."""
    for item in items_to_check(db, report):
        if item.id not in results:
            continue
        code, note = results[item.id]
        item.result = code if code in ontology.PLAN_RESULTS else ""
        item.result_note = (note or "").strip()
        if item.result or item.result_note:
            item.checked_in_report_id = report.id
        elif item.checked_in_report_id == report.id:  # 빈 줄은 점검한 것으로 치지 않는다 (이 보고가 단 표시면 푼다)
            item.checked_in_report_id = None
    db.flush()
    if report.status != ontology.REPORT_STATUS_CONFIRMED:
        sync_carry(db, report)


def sync_carry(db: Session, report: Report) -> None:
    """미완료(미착수·진행 중·점검 안 함) 지난 항목을 이 보고 계획 맨 앞에 한 줄씩 두고 (task·owner 복사, 기한 비움),
    대상(`carry_targets`)에서 빠진 항목의 넘어온 줄은 지운다 (사용자가 고친 줄도 같다). 이미 있는 줄은 다시 만들지 않는다. 확정된 보고는 그대로 둔다."""
    if report.status == ontology.REPORT_STATUS_CONFIRMED:
        return
    targets = carry_targets(db, report)
    target_ids = {i.id for i in targets}
    for line in list(report.plan_items):
        if line.carried_from_id is not None and line.carried_from_id not in target_ids:
            report.plan_items.remove(line)  # delete-orphan
    have = {l.carried_from_id for l in report.plan_items if l.carried_from_id is not None}
    fresh = [
        ReportPlanItem(report_id=report.id, task=i.task, owner=i.owner, due=None, carried_from_id=i.id)
        for i in targets if i.id not in have
    ]
    if fresh:
        report.plan_items[:0] = fresh
        db.flush()
        fresh_ids = {f.id for f in fresh}
        for pos, line in enumerate(sorted(report.plan_items, key=lambda l: (l.id not in fresh_ids, l.position, l.id))):
            line.position = pos
    db.flush()


def _jsonable(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def note_lines(value) -> list[str]:
    """구역 보고 문구 한 칸의 값을 문장 줄 목록으로: 글(텍스트 칸)이면 빈 줄을 뺀 줄들, 목록이면 빈 항목을 뺀 것."""
    if value is None:
        return []
    if isinstance(value, str):
        value = value.splitlines()
    return [line.strip() for line in (str(v) for v in value) if line.strip()]


def notes_of(report: Report) -> dict[str, list[str]]:
    """저장된 구역별 보고 문구 (아는 구역만, 값은 늘 list[str]). AI 표시(`NOTE_SOURCE_KEY`)는 문구가 아니라 빠진다."""
    saved = report.section_notes or {}
    return {k: note_lines(saved[k]) for k in NOTE_KEYS if k in saved}


# AI 가 쓴 구역 표시: `section_notes` JSON 안의 이 키에 {구역: "ai"} 를 둔다 (DB 칸을 더하지 않는다).
# AI 보고 문구 작업이 바꾼 구역에만 달고, 사람이 그 구역을 저장하면(글을 바꾸지 않아도 확인한 것으로) 지운다.
NOTE_SOURCE_KEY = "_source"
NOTE_SOURCE_AI = "ai"


def ai_note_keys(report: Report) -> list[str]:
    """AI 가 쓰고 아직 사람이 저장하지 않은 구역 (`NOTE_KEYS` 순서, 문구가 있는 구역만)."""
    saved = report.section_notes or {}
    marks = saved.get(NOTE_SOURCE_KEY)
    if not isinstance(marks, dict):
        return []
    return [k for k in NOTE_KEYS if marks.get(k) == NOTE_SOURCE_AI and note_lines(saved.get(k))]


def store_notes(report: Report, notes: dict[str, list[str]], ai_keys) -> None:
    """구역 문구와 AI 표시를 함께 저장한다 (JSON 칸은 새 dict 를 넣는다). 문구가 없는 구역의 표시는 남기지 않는다."""
    value = {k: list(notes[k]) for k in NOTE_KEYS if k in notes}
    marks = {k: NOTE_SOURCE_AI for k in NOTE_KEYS if k in set(ai_keys) and value.get(k)}
    if marks:
        value[NOTE_SOURCE_KEY] = marks
    report.section_notes = value


def rewritable_note_keys(report: Report, defaults: dict[str, list[str]]) -> list[str]:
    """"보고 문구 다시 쓰기"가 바꿔도 되는 구역: 비었거나, 기본 문장 그대로이거나, AI 가 쓰고 사람이 아직 저장하지 않은 구역.
    사람이 고쳐 저장한 구역은 빠진다 (업무 보고는 글 이력이 없어 덮으면 되살릴 수 없다)."""
    notes, ai = notes_of(report), set(ai_note_keys(report))
    return [k for k in NOTE_KEYS if not notes.get(k) or k in ai
            or notes[k] in (list(defaults.get(k) or []), [legacy_default_line(x) for x in defaults.get(k) or []])]


# 2026-12-02 ~ 12-11 에는 기본 문장이 화면 말투("…완료했어요")로 적혔다. 그때 확정한 보고에 남은 기본 문장도 "기본 문장 그대로" 로 본다 (DB 는 고쳐 쓰지 않는다).
_LEGACY_ENDINGS = (("있었습니다", "있었어요"), ("있습니다", "있어요"), ("없습니다", "없어요"), ("만났습니다", "만났어요"), ("남겼습니다", "남겼어요"),
                   ("했습니다", "했어요"), ("넘깁니다", "넘겨요"), ("입니다", "이에요"))


def legacy_default_line(line: str) -> str:
    """기본 문장 한 줄의 옛 화면 말투 꼴 (`default_notes` 가 쓰는 끝말만 바꾼다)."""
    for new, old in _LEGACY_ENDINGS:
        line = line.replace(new, old)
    return line


def confirm(db: Session, report: Report, user) -> None:
    """계획 확정: 지금의 집계를 스냅숏으로 굳히고 비어 있는 구역 문구를 기본 문장으로 채운다. 커밋은 부르는 쪽이 한다."""
    data = _jsonable(data_of(db, report))
    report.snapshot = data
    if trend := data.get(TREND):  # 확정한 보고에 실제로 들어간 자료만 쓰인 곳에 남긴다
        materials.record_citations(db, "report", report.id, {trend["id"]: [TREND_LABEL]})
    report.status = ontology.REPORT_STATUS_CONFIRMED
    report.confirmed_at = datetime.now()
    notes = notes_of(report)
    if any(not notes.get(k) for k in NOTE_KEYS):
        defaults = default_notes(data, items_to_check(db, report), list(report.plan_items))
        for k in NOTE_KEYS:
            if not notes.get(k):
                notes[k] = defaults[k]
    store_notes(report, notes, ai_note_keys(report))  # JSON 칸은 새 값을 넣어야 변경으로 잡힌다 (AI 표시는 그대로)
    db.flush()


TREND, TREND_LABEL = "market_trend", "이번 주 시장 동향"  # 주간 보고에 한 줄 (materials.week_trend). 확정하면 스냅숏에 굳는다


def trend_line(data: dict) -> dict | None:
    """보고서 파일에 넣는 시장 동향 한 줄 {text, source, url, day} (주간 보고가 아니거나 확인된 자료가 없으면 None)."""
    t = data.get(TREND)
    return {"label": TREND_LABEL, "text": t["text"], "source": t["source"], "url": t["url"], "day": _md_day(t["day"])} if t else None


NOT_CONFIRMED = "확정된 보고가 아니라서 풀 것이 없어요."


def unconfirm_problem(db: Session, report: Report) -> str | None:
    """확정을 풀 수 없는 이유 (풀 수 있으면 None): 확정이 아니거나, 다음 보고가 이 보고의 계획을 이미 점검했다. 바꾸지 않는다."""
    if report.status != ontology.REPORT_STATUS_CONFIRMED:
        return NOT_CONFIRMED
    nxt = db.scalars(
        select(Report)
        .join(ReportPlanItem, ReportPlanItem.checked_in_report_id == Report.id)
        .where(ReportPlanItem.report_id == report.id, Report.id != report.id, Report.unit == report.unit, Report.period_start > report.period_start)
        .order_by(Report.period_start)
        .limit(1)
    ).first()
    if nxt is not None:
        when = report_periods.label(nxt.unit, nxt.period_start, nxt.period_end)
        return f"다음 보고({when})가 이 계획을 이미 점검해서 확정을 풀 수 없어요. 그 보고의 점검을 먼저 되돌려 주세요."
    return None


def unconfirm(db: Session, report: Report) -> str | None:
    """확정 풀기. 풀 수 없으면(`unconfirm_problem`) 바꾸지 않고 이유 글을 돌려준다."""
    problem = unconfirm_problem(db, report)
    if problem:
        return problem
    report.status = ontology.REPORT_STATUS_PLANNING
    report.snapshot = None
    materials.record_citations(db, "report", report.id, {})
    report.confirmed_at = None
    db.flush()
    return None


def activity_customers(acts: list[dict]) -> int:
    """활동 기록들에 이어진 서로 다른 고객 수."""
    return len({name for a in acts for name in a.get("customers") or []})


def data_of(db: Session, report: Report) -> dict:
    """보고서에 보일 숫자: 확정이면 그때의 스냅숏, 아니면 지금 새로 센 집계."""
    if report.status == ontology.REPORT_STATUS_CONFIRMED and report.snapshot is not None:
        return report.snapshot
    return {**aggregate(db, report.unit, report.period_start, report.period_end, report.team_id), TREND: materials.week_trend(db, report)}


def default_notes(data: dict, check: list[ReportPlanItem], plan: list[ReportPlanItem]) -> dict[str, list[str]]:
    """AI 없이 만드는 구역별 보고 문구 (숫자만 넣은 틀 문장, 구역마다 한 문장, 보고서 파일·AI 지시문에 들어가므로 합니다체). 빈 구역도 "없음" 문장 한 줄을 돌려준다."""
    k = data.get("kpis") or {}
    n = lambda key: int(k.get(key) or 0)  # noqa: E731
    diff = n("activities") - n("activities_prev")
    versus = "지난 기간과 같음" if diff == 0 else f"지난 기간 대비 {diff:+d}"
    kpi = f"활동 기록 {n('activities')}건({versus}), 수주 {n('won')}건, 새 영업기회 {n('opportunities_new')}건입니다."

    acts = data.get("activities") or []
    if acts:
        kinds = " · ".join(f"{ontology.ACTIVITY_KINDS.get(code, code)} {cnt}건" for code, cnt in (k.get("activities_by_kind") or {}).items())
        met = activity_customers(acts)
        acts_s = f"활동 기록 {len(acts)}건" + (f"({kinds})" if kinds else "") + (f"으로 고객 {met}곳을 만났습니다." if met else "을 남겼습니다.")
    else:
        acts_s = "이 기간에 남긴 활동 기록은 없습니다."

    opps = data.get("opportunities") or []
    if opps:
        new = sum(1 for o in opps if o.get("new"))
        opps_s = f"영업기회 {len(opps)}건에 움직임이 있었습니다(새로 생김 {new}건, 수주 {n('won')}건)."
    else:
        opps_s = "단계가 바뀌거나 새로 생긴 영업기회는 없습니다."

    props = data.get("proposals") or []
    if props:
        props_s = f"제안 {len(props)}건을 진행했습니다(새 제안 {n('proposals_new')}건, 제안서 작성 {n('decks_built')}건)."
    else:
        props_s = "이 기간에 진행한 제안은 없습니다."

    if check:
        done = sum(1 for i in check if i.result == "done")
        left = sum(1 for i in check if i.result in ontology.PLAN_CARRY_RESULTS)
        check_s = f"지난 계획 {len(check)}건 중 {done}건을 완료했습니다({round(done * 100 / len(check))}%)."
        if left:
            check_s += f" 미완료 {left}건은 다음 계획으로 넘깁니다."
    else:
        check_s = "처음 보고이거나 지난 계획이 없어 점검할 항목이 없습니다."

    if plan:
        carried = sum(1 for i in plan if i.carried_from_id is not None)
        plan_s = f"다음 계획은 {len(plan)}건입니다(지난 계획에서 넘어온 항목 {carried}건)."
    else:
        plan_s = "다음 계획 항목이 아직 없습니다."

    if n("followups_overdue"):
        issues_s = f"기한이 지난 후속 조치가 {n('followups_overdue')}건 있습니다(이 기간에 완료한 후속 조치 {n('followups_done')}건)."
    else:
        issues_s = "기한이 지난 후속 조치는 없습니다."
    return {"kpi": [kpi], "activities": [acts_s], "opps": [opps_s], "proposals": [props_s], "check": [check_s], "plan": [plan_s], "issues": [issues_s]}


# ---- 보고서 파일의 내용 모델 (MD·워드·PPT 가 같은 것을 쓴다: app/report_files.py) ----

_BULLET = re.compile(r"^\s*(?:[-*+•■○]\s+|\d+[.)]\s+)")


def _text_lines(text: str) -> list[str]:
    """글(마크다운)에서 보고서에 넣을 줄: 빈 줄·제목 줄을 빼고 글머리 기호를 뗀다."""
    out = []
    for raw in (text or "").splitlines():
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        line = _BULLET.sub("", raw).strip()
        if line:
            out.append(line)
    return out


def _stage_change(o: dict) -> str:
    stages = ontology.OPPORTUNITY_STAGES
    to = stages.get(o.get("to_stage"), o.get("to_stage") or "")
    frm = stages.get(o.get("from_stage"), o.get("from_stage") or "")
    if o.get("new") or not frm:
        return f"신규 · {to}" if o.get("new") else to
    return f"{frm} → {to}"


def report_content(db: Session, report: Report) -> dict:
    """세 형식 파일이 함께 쓰는 보고서 내용 (확정이면 스냅숏 숫자). 표 행은 모두 글(str) 로 돌려준다."""
    data = data_of(db, report)
    k = data.get("kpis") or {}
    n = lambda key: int(k.get(key) or 0)  # noqa: E731
    check = items_to_check(db, report)
    plan = list(report.plan_items)
    nxt = report_periods.next_period(report.unit, report.period_start, report.period_end)
    diff = n("activities") - n("activities_prev")
    overdue = n("followups_overdue")
    kpis = [
        ("활동 기록", str(n("activities")), f"{diff:+d}" if diff else ""),
        ("새 고객 니즈", str(n("needs")), ""),
        ("새 영업기회", str(n("opportunities_new")), ""),
        ("수주", str(n("won")), ""),
        ("제안 진행", str(n("proposals_active")), ""),
        ("새 솔루션", str(n("solutions_new")), ""),
        ("후속 조치 완료", str(n("followups_done")), ""),
        ("기한 지남", str(overdue), "지연" if overdue else ""),
    ]
    notes = notes_of(report)
    defaults = default_notes(data, check, plan)
    author = db.get(User, report.created_by_id) if report.created_by_id else None
    return {
        "title": f"{ontology.REPORT_UNITS.get(report.unit, '')} 업무 보고",
        "unit": report.unit,
        "period": report_periods.period_text(report.unit, report.period_start, report.period_end),
        "next_period": report_periods.period_text(report.unit, *nxt),
        "author": (author.name or author.username) if author else "",
        "confirmed_at": f"{report.confirmed_at:%m-%d %H:%M}" if report.confirmed_at else "",
        "kpis": kpis,
        "summary": _text_lines(report.summary_md),
        "activities": [(str(a.get("date") or "")[5:10], ontology.ACTIVITY_KINDS.get(a.get("kind"), a.get("kind") or ""), a.get("title") or "(제목 없음)",
                        ", ".join(a.get("customers") or []), a.get("brief") or "") for a in data.get("activities") or []],
        "activity_kinds": " · ".join(f"{ontology.ACTIVITY_KINDS.get(code, code)} {cnt}" for code, cnt in (k.get("activities_by_kind") or {}).items()),
        "opps": [(o.get("name", ""), o.get("customer", ""), _stage_change(o)) for o in data.get("opportunities") or []],
        "proposals": [(p.get("title", ""), p.get("customer", ""), ontology.PROPOSAL_STATUSES.get(p.get("status"), p.get("status") or "")) for p in data.get("proposals") or []],
        "check": [(i.task, i.owner, ontology.PLAN_RESULTS.get(i.result, "점검 안 함"), i.result_note) for i in check],
        "done_count": sum(1 for i in check if i.result == "done"),
        "direction": (report.direction or "").strip(),
        "plan": [(i.task, i.owner, f"{i.due:%m-%d}" if i.due else "", "지난 계획" if i.carried_from_id is not None else "") for i in plan],
        "issues": _text_lines(report.highlights_md),
        "notes": {key: notes.get(key) or defaults[key] for key in NOTE_KEYS},
        "legacy_undated": int(data.get("legacy_undated") or 0),
        "trend": trend_line(data),
        "workspace": workspace_rows(data),
        **digest(data, check, plan, notes, defaults, report.unit, report.summary_md, report.highlights_md),
    }


# ---- 보고서 한 장 구성 (2026-12-03 개편): 핵심 요약 → 계획 대비 실적 → 이번 기간에 있었던 일 → 이슈·요청 → 다음 계획 ----
# 파일 네 형식(HTML·PPT·워드·MD)이 같은 순서로 쓴다. 숫자·이름은 모두 스냅숏(확정 때 집계)에서 오고, 계획 항목만 지금 값이다.

TAG_PLAN, TAG_EXTRA = "plan", "extra"  # 기록의 구분: 지난 계획 항목과 같은 고객·영업기회·프로젝트를 가리키면 "계획", 아니면 "계획 외"
TAG_LABELS = {TAG_PLAN: "계획", TAG_EXTRA: "계획 외"}
AREA_ROWS = 8  # 영역 묶음 하나에 보이는 최대 줄 (넘치면 "외 n건")
DID_LINES = 3  # 계획 한 줄의 "실제로 한 일" 최대 줄
ISSUE_CARDS = 6  # 이슈 구역의 기한 지남 카드 최대 수
APPENDIX_CAP = 120  # 부록 활동 기록 전체의 최대 건수
WEEKDAYS = "월화수목금토일"


def _md_day(value) -> str:
    return str(value or "")[5:10]


def _plan_keys(check) -> tuple[set, set, set]:
    return ({i.customer_id for i in check if i.customer_id}, {i.opportunity_id for i in check if i.opportunity_id},
            {i.project_id for i in check if i.project_id})


def _tagger(data: dict, check):
    """기록 하나의 구분을 정하는 함수. 옛 스냅숏(번호 없음)이거나 지난 계획에 연결된 대상이 하나도 없으면 늘 빈 값."""
    keys = _plan_keys(check)
    on = bool(data.get("links")) and any(keys)

    def tag(cust=(), opp=(), proj=()) -> str:
        cust, opp, proj = {x for x in cust if x}, {x for x in opp if x}, {x for x in proj if x}
        if not on or not (cust or opp or proj):
            return ""
        return TAG_PLAN if (cust & keys[0] or opp & keys[1] or proj & keys[2]) else TAG_EXTRA
    return on, tag


def _did(item, data: dict) -> list[str]:
    """계획 항목 하나와 같은 고객·영업기회·프로젝트를 가리키는 이번 기간 기록 (실제로 한 일)."""
    if not data.get("links") or not (item.customer_id or item.opportunity_id or item.project_id):
        return []
    out = []
    for o in data.get("opportunities") or []:
        if (item.opportunity_id and o.get("id") == item.opportunity_id) or (item.customer_id and o.get("customer_id") == item.customer_id):
            out.append((str(o.get("date") or ""), f"{_md_day(o.get('date'))} {ontology.label('opportunity')} {o.get('name', '')}: {_stage_change(o)}"))
    for a in data.get("activities") or []:
        if (item.customer_id in (a.get("customer_ids") or ()) or item.opportunity_id in (a.get("opportunity_ids") or ())
                or item.project_id in (a.get("project_ids") or ())):
            kind = ontology.ACTIVITY_KINDS.get(a.get("kind"), a.get("kind") or "")
            out.append((str(a.get("date") or ""), f"{_md_day(a.get('date'))} {kind} {a.get('title') or '(제목 없음)'}"))
    for p in data.get("proposals") or []:
        if ((item.opportunity_id and p.get("opportunity_id") == item.opportunity_id) or (item.customer_id and p.get("customer_id") == item.customer_id)
                or (item.project_id and p.get("project_id") == item.project_id)):
            st = ontology.PROPOSAL_STATUSES.get(p.get("status"), p.get("status") or "")
            out.append((str(p.get("date") or ""), f"{_md_day(p.get('date'))} 제안 {p.get('title', '')} ({st})"))
    lines = [t for _, t in sorted(out)]
    return lines[:DID_LINES] + ([f"외 {len(lines) - DID_LINES}건"] if len(lines) > DID_LINES else [])


def _area(key: str, title: str, head: tuple, rows: list, summary: str) -> dict:
    rows = sorted(rows, key=lambda r: r[0] or "9999")  # 날짜 순, 날짜 없는 줄은 뒤
    return {"key": key, "title": title, "head": head, "summary": summary, "total": len(rows),
            "rows": [(_md_day(d), main, sub, change, tag) for d, main, sub, change, tag in rows[:AREA_ROWS]],
            "more": max(0, len(rows) - AREA_ROWS), "dates": [r[0] for r in rows], "tags": [r[4] for r in rows]}


def _joined(parts) -> str:
    return " · ".join(p for p in parts if p)


def digest(data: dict, check: list, plan: list, notes: dict, defaults: dict, unit: str, summary_md: str = "", highlights_md: str = "") -> dict:
    """보고서 한 장 구성의 내용. 줄은 모두 글(str)이고 구분 표시는 TAG_* 코드다."""
    k = data.get("kpis") or {}
    n = lambda key: int(k.get(key) or 0)  # noqa: E731
    this, last = {"day": ("오늘", "지난 보고"), "month": ("이번 달", "지난 달")}.get(unit, ("이번 주", "지난 주"))
    tagging, tag = _tagger(data, check)
    acts, opps, props = data.get("activities") or [], data.get("opportunities") or [], data.get("proposals") or []
    found = data.get("found") or {}
    ws = data.get("workspace") or EMPTY_WORKSPACE

    # 핵심 숫자 4개 (값·보조 줄·색)
    total, done = len(check), sum(1 for i in check if i.result == "done")
    pct = round(done * 100 / total) if total else None
    diff = n("activities") - n("activities_prev")
    met = activity_customers(acts)
    won, new_opps = n("won"), sum(1 for o in opps if o.get("new"))
    top = [
        ("지난 계획 완료", f"{done}/{total}" if total else "–", f"{pct}%" if total else "점검할 지난 계획 없음", "ok" if total and done == total else ""),
        ("활동 기록", str(n("activities")), _joined([f"{last} 대비 {diff:+d}" if diff else f"{last}와 같음", f"고객 {met}곳" if met else ""]), ""),
        (f"{ontology.label('opportunity')} 진전", str(len(opps)), _joined([f"수주 {won}", f"새로 생김 {new_opps}"]), "ok" if won else ""),
        ("기한 지난 후속 조치", str(n("followups_overdue")), f"{this} 완료 {n('followups_done')}건", "bad" if n("followups_overdue") else ""),
    ]
    others = _joined(f"{name} {n(key)}" for name, key in (("새 고객 니즈", "needs"), ("제안 진행", "proposals_active"), ("제안서 작성", "decks_built"),
                                                          ("새 솔루션", "solutions_new"), ("새 파트너", "partners_new"), ("새 고객", "customers_new"),
                                                          ("후속 조치 완료", "followups_done")) if n(key))

    # 1. 계획 대비 실적
    tally = {code: sum(1 for i in check if i.result == code) for code in ("done", "doing", "todo", "dropped", "")}
    check_rows = [{"task": i.task, "owner": i.owner, "result": i.result, "result_label": ontology.PLAN_RESULTS.get(i.result, "점검 안 함"),
                   "did": _did(i, data), "note": i.result_note or "", "carried": i.result in ontology.PLAN_CARRY_RESULTS} for i in check]

    # 2. 이번 기간에 있었던 일 (영역별)
    stages = ontology.PROPOSAL_STATUSES
    sales = [(str(o.get("date") or ""), o.get("name", ""), o.get("customer", ""), _stage_change(o), tag([o.get("customer_id")], [o.get("id")]))
             for o in opps]
    sales += [(str(p.get("date") or ""), p.get("title", ""), _joined([p.get("customer", ""), "제안서 작성" if p.get("deck_built") else ""]),
               "제안 " + stages.get(p.get("status"), p.get("status") or ""), tag([p.get("customer_id")], [p.get("opportunity_id")], [p.get("project_id")]))
              for p in props]
    kinds = _joined(f"{ontology.ACTIVITY_KINDS.get(code, code)} {cnt}" for code, cnt in (k.get("activities_by_kind") or {}).items())
    contact = [(str(a.get("date") or ""), f"{ontology.ACTIVITY_KINDS.get(a.get('kind'), a.get('kind') or '')} · {a.get('title') or '(제목 없음)'}",
                a.get("brief") or "", ", ".join(a.get("customers") or []) or "–",
                tag(a.get("customer_ids") or (), a.get("opportunity_ids") or (), a.get("project_ids") or ())) for a in acts]
    sourcing = [(str(x.get("date") or ""), x.get("name", ""), x.get("customer", ""), "고객 니즈", tag([x.get("customer_id")], [x.get("opportunity_id")]))
                for x in found.get("needs") or []]
    for key, name in (("solutions", "새 솔루션"), ("partners", "새 파트너"), ("customers", "새 고객")):
        sourcing += [(str(x.get("date") or ""), x.get("name", ""), "", name, tag([x.get("id")]) if key == "customers" else "") for x in found.get(key) or []]
    init_kinds, init_st = ontology.INITIATIVE_KINDS, ontology.INITIATIVE_STATUSES
    def moved(r: dict) -> str:
        to = init_st.get(r.get("to_status"), r.get("to_status") or "")
        if r.get("new"):
            return f"신규 · {to}"
        frm = init_st.get(r.get("from_status"), r.get("from_status") or "")
        return f"{frm} → {to}" if frm else to

    planning = [("", r.get("title", ""), _joined([init_kinds.get(r.get("kind"), ""), r.get("progress", "")]), moved(r), "")
                for r in ws.get("initiatives_changed") or []]
    planning += [("", s.get("title", ""), f"과제 진행 {s.get('open_tasks', 0)} · 완료 {s.get('done_tasks', 0)}",
                  "사업 방향 " + ontology.STRATEGY_STATUSES.get(s.get("status"), s.get("status") or ""), "") for s in ws.get("strategies") or [] if s.get("changed")]
    fups = [(str(f.get("done_at") or "")[:10], f.get("task", ""), f.get("activity_title", ""), f.get("owner", "") or "–", "")
            for f in data.get("followups_done") or []]
    areas = [
        _area("sales", f"영업 · {ontology.label('opportunity')}와 제안", ("날짜", "내용", "변화", "구분"), sales,
              _joined([f"단계 변화 {len(opps)}" if opps else "", f"수주 {won}" if won else "", f"제안 {len(props)}" if props else ""])),
        _area("contact", "고객 접점 · 활동 기록", ("날짜", "활동과 정리", "고객", "구분"), contact,
              _joined([f"{len(acts)}건", kinds, f"고객 {met}곳" if met else ""])),
        _area("sourcing", "소싱 · 발굴", ("날짜", "내용", "종류", "구분"), sourcing, others_of(n)),
        _area("planning", "사업기획 · 방향과 과제", ("날짜", "과제", "상태"), planning,
              _joined([f"과제 변화 {len(ws.get('initiatives_changed') or [])}", f"새 이슈 {ws.get('issues_new', 0)}", f"닫은 이슈 {ws.get('issues_closed', 0)}"])),
        _area("followups", "후속 조치 완료", ("날짜", "할 일", "담당"), fups, f"{len(fups)}건"),
    ]
    for a in areas:  # 후속 조치는 줄 모양이 (할 일, 나온 곳, 담당) 이라 변화 칸에 담당을 둔다
        if a["key"] == "followups":
            a["rows"] = [(d, main, f"나온 곳: {sub}" if sub else "", owner, t) for d, main, sub, owner, t in a["rows"]]
    shown = [a for a in areas if a["total"]]
    quiet = [a["title"].split(" · ")[0] for a in areas if not a["total"]]
    all_tags = [t for a in areas for t in a["tags"]]

    # 요일(일간은 없음, 월간은 주별) 띠: 기록 수와 그중 계획과 이어진 수
    days = []
    if unit in ("week", "month"):
        counts: dict[str, list[int]] = {}
        for a in areas:
            for d, t in zip(a["dates"], a["tags"]):
                if not d:
                    continue
                key = _day_key(unit, d)
                c = counts.setdefault(key, [0, 0])
                c[0] += 1
                c[1] += t == TAG_PLAN
        days = [(_day_label(unit, key), c[0], c[1]) for key, c in sorted(counts.items(), key=lambda kv: (len(kv[0]), kv[0]))]

    # 3. 이슈·요청
    issues = []
    overdue = data.get("followups_overdue") or []
    for f in overdue[:ISSUE_CARDS]:
        issues.append(("bad", f"기한 지남 · {f.get('task', '')}", _joined([f"{_md_day(f.get('due'))} 기한", f"담당 {f['owner']}" if f.get("owner") else "", f.get("activity_title", "")])))
    if len(overdue) > ISSUE_CARDS:
        issues.append(("bad", f"기한 지남 외 {len(overdue) - ISSUE_CARDS}건", "솔박스 후속 조치 목록에서 볼 수 있습니다."))
    for i in ws.get("issues_open") or []:
        issues.append(("warn", f"열린 이슈 · {i.get('title', '')}", _joined([init_st.get(i.get("status"), i.get("status") or ""), f"담당 {i['owner']}" if i.get("owner") else ""])))
    for m in (ws.get("alignment") or {}).get("misaligned") or []:
        issues.append(("warn", f"사업 방향과 다름 · {m.get('title', '')}", _joined([m.get("reason", ""), "AI 판단, 참고용"])))
    issues += [("ask", "건의", line) for line in _text_lines(highlights_md)]

    headline = _text_lines(summary_md) or [ln for key in ("kpi", "check", "issues") for ln in (notes.get(key) or defaults[key])]
    return {
        "headline": headline, "top": top, "others": others,
        "check_rows": check_rows, "tally": tally, "check_pct": pct,
        "areas": shown, "quiet": quiet, "days": days, "tagging": tagging,
        "event_total": sum(a["total"] for a in areas), "event_plan": all_tags.count(TAG_PLAN), "event_extra": all_tags.count(TAG_EXTRA),
        "issue_cards": issues,
        "area_notes": {"sales": [ln for key, rows in (("opps", opps), ("proposals", props)) if rows for ln in (notes.get(key) or defaults[key])],
                       "contact": list(notes.get("activities") or defaults["activities"])},
        "appendix": [(_md_day(a.get("date")), ontology.ACTIVITY_KINDS.get(a.get("kind"), a.get("kind") or ""), a.get("title") or "(제목 없음)",
                      a.get("brief") or "", ", ".join(a.get("customers") or []) or "–") for a in acts[:APPENDIX_CAP]],
        "appendix_more": max(0, len(acts) - APPENDIX_CAP),
    }


def others_of(n) -> str:
    return _joined(f"{name} {n(key)}" for name, key in (("새 고객 니즈", "needs"), ("새 솔루션", "solutions_new"), ("새 파트너", "partners_new"), ("새 고객", "customers_new")) if n(key))


def _day_key(unit: str, d: str) -> str:
    day = date.fromisoformat(d[:10])
    return d[:10] if unit == "week" else f"{(day.day - 1) // 7 + 1}"


def _day_label(unit: str, key: str) -> str:
    if unit == "week":
        day = date.fromisoformat(key)
        return f"{WEEKDAYS[day.weekday()]} {day:%m-%d}"
    return f"{key}주차"


# ---- 화면 저장 (라우터가 부른다; 커밋은 부르는 쪽이 한다) ----

def start_planning(report: Report) -> None:
    """점검·계획을 저장하면 "실적 확인" 에서 "계획 작성 중" 으로 (확정·이미 계획 중이면 그대로)."""
    if report.status == ontology.REPORT_STATUS_DEFAULT:
        report.status = ontology.REPORT_STATUS_PLANNING


def _day(text: str) -> date | None:
    try:
        return date.fromisoformat(text) if text else None
    except ValueError:
        return None


def _customer_for(item: ReportPlanItem, name: str, index) -> int | None:
    """계획 줄의 고객 번호: 이미 이어진 고객과 이름이 같으면 그 연결을 그대로 두고 (이름이 겹치는 고객이 생겨도 끊기지 않게),
    아니면 `index`(activity_rows.LinkIndex)로 정확히 하나 맞을 때만 잇는다."""
    name = name.strip()
    if not name:
        return None
    if item.customer_id is not None and item.customer is not None and item.customer.name == name:
        return item.customer_id
    return index.customer_id(name)


def save_plan(report: Report, ids: list[int | None], rows: list[tuple[str, str, str, str, str]], index) -> int:
    """계획 항목 표 저장: `rows` = 줄마다 (할 일, 담당, 기한 글자, 메모, 고객 이름), `ids` = 같은 순서의 줄 번호(새 줄은 None).
    활동 기록의 후속 조치 저장처럼 같은 번호는 고치고, 빠진 번호는 지우고, 새 줄은 만든다. 할 일이 빈 줄은 건너뛴다 (그 번호는 지워진다).
    고객은 `index`(activity_rows.LinkIndex)로 정확히 하나 맞을 때만 잇는다. 이름을 썼는데 잇지 못한 줄의 수를 돌려준다.
    영업기회·프로젝트 연결과 넘어온 표시(carried_from_id)는 고친 줄에서 그대로 남는다."""
    by_id = {i.id: i for i in report.plan_items}
    kept: list[ReportPlanItem] = []
    unlinked = 0
    for row_id, (task, owner, due, note, customer) in zip(ids, rows):
        if not task.strip():
            continue
        item = by_id.pop(row_id, None) if row_id is not None else None
        if item is None:
            item = ReportPlanItem(report_id=report.id)
        customer_id = _customer_for(item, customer, index)
        if customer.strip() and customer_id is None:
            unlinked += 1
        item.task, item.owner, item.due, item.note, item.customer_id = task.strip(), owner.strip(), _day(due.strip()), note.strip(), customer_id
        item.position = len(kept)
        kept.append(item)
    report.plan_items = kept  # 빠진 줄은 delete-orphan 으로 지워진다
    return unlinked


def apply_plan_draft(db: Session, report: Report, index) -> int:
    """AI 계획 초안(`plan_draft`)을 계획 항목 표로 옮긴다 ("이 초안 쓰기"). 초안의 `carried_from` 이 이 보고에 넘어온 줄을 가리키면 그 줄을 고치고
    (넘어온 표시 유지), 넘길 대상인데 아직 줄이 없으면 넘어온 줄로 만든다. 초안이 빠뜨린 넘어온 줄은 남긴다 (아직 끝나지 않은 지난 항목이다).
    그 밖의 기존 줄은 초안으로 바뀐다. 넘어온 줄이 맨 앞. 방향은 초안의 것으로. 잇지 못한 고객 이름 수를 돌려준다. 커밋은 부르는 쪽이 한다."""
    draft = report.plan_draft or {}
    by_carry = {l.carried_from_id: l for l in report.plan_items if l.carried_from_id is not None}
    targets = {i.id for i in carry_targets(db, report)}
    carried, fresh, used = [], [], set()
    unlinked = 0
    for d in draft.get("items") or []:
        task = str(d.get("task") or "").strip()
        if not task:
            continue
        cf = d.get("carried_from")
        if isinstance(cf, int) and cf not in used and (cf in by_carry or cf in targets):
            item = by_carry.get(cf) or ReportPlanItem(report_id=report.id, carried_from_id=cf)
            used.add(cf)
            carried.append(item)
        else:
            item = ReportPlanItem(report_id=report.id)
            fresh.append(item)
        customer = str(d.get("customer") or "")
        item.customer_id = _customer_for(item, customer, index)
        if customer.strip() and item.customer_id is None:
            unlinked += 1
        item.task, item.owner, item.note = task, str(d.get("owner") or "").strip(), str(d.get("note") or "").strip()
        item.due = _day(str(d.get("due") or "").strip())
    left = [l for cf, l in by_carry.items() if cf not in used]
    ordered = left + carried + fresh
    for pos, item in enumerate(ordered):
        item.position = pos
    report.plan_items = ordered  # 빠진 줄은 delete-orphan 으로 지워진다
    report.direction = str(draft.get("direction") or "").strip()
    report.plan_draft = None
    return unlinked


def draft_changes(report: Report) -> dict[str, int]:
    """초안이 지금 표와 얼마나 다른지 (띠의 한 줄 요약): 같은 할 일 글이 있으면 그대로, 넘어온 번호나 위치로 짝지은 줄의 글이 바뀌면 고침."""
    draft = (report.plan_draft or {}).get("items") or []
    have = {i.task.strip() for i in report.plan_items}
    by_carry = {i.carried_from_id for i in report.plan_items if i.carried_from_id is not None}
    new_tasks = {str(d.get("task") or "").strip() for d in draft}
    added = changed = 0
    for d in draft:
        task = str(d.get("task") or "").strip()
        if task in have:
            continue
        if d.get("carried_from") in by_carry:
            changed += 1
        else:
            added += 1
    removed = sum(1 for i in report.plan_items if i.task.strip() not in new_tasks and i.carried_from_id is None)
    return {"items": len(draft), "added": added, "changed": changed, "removed": removed}


# ---- AI 작업 자리 (제안 건과 같은 한 자리: `active_job_id`) ----

def start_job(db: Session, report: Report, kind: str, user, extra: dict | None = None, rows: list | None = None) -> AIJob | None:
    """보고 건의 AI 작업을 시작한다. 이미 진행 중이면 None. 동시에 와도 하나만 들어간다 (조건부 UPDATE 로 자리를 잡는다).
    `rows`(대화 메시지)는 작업과 같은 트랜잭션에 넣는다."""
    db.refresh(report)
    if report.active_job is not None and report.active_job.status in ontology.JOB_ACTIVE:
        return None
    rid, previous = report.id, report.active_job_id
    db.rollback()
    job = AIJob(kind=kind, input={"report_id": rid, **(extra or {})}, requester_id=getattr(user, "id", None), priority=0, status="pending")
    db.add(job)
    db.flush()
    same = Report.active_job_id.is_(None) if previous is None else Report.active_job_id == previous
    claimed = db.execute(update(Report).where(Report.id == rid, same).values(active_job_id=job.id))
    if claimed.rowcount != 1:
        db.rollback()
        return None
    for row in rows or []:
        db.add(row)
    db.commit()
    db.refresh(report)
    return job


def last_summary_job(db: Session, report: Report) -> AIJob | None:
    """이 보고의 실적 요약 글을 마지막으로 쓴 AI 작업 (화면의 "AI 초안" 표시)."""
    return db.scalars(
        select(AIJob).where(AIJob.kind == "report_summary", AIJob.status == ontology.JOB_DONE, AIJob.result != "",  # 빈 결과 = 사람 글을 두고 버린 작업
                            AIJob.input["report_id"].as_integer() == report.id)
        .order_by(AIJob.finished_at.desc(), AIJob.id.desc()).limit(1)
    ).first()


# ---- 보고 문구 숫자 확인 (설계 §5.6a) ----

# 날짜·시각 꼴 (숫자 검사에서 뺀다): `12-04`·`12/04`·`2026-12-04`, 점은 끝에도 점이 있을 때만(`12.04.`·`2026.12.04.`; `66.7%`·`14.5건` 같은 소수는 숫자로 검사한다),
# 그리고 `12월`·`3일`·`2주` 처럼 단위가 붙은 것
_DATEISH = re.compile(
    r"\d{1,4}\s*[-/]\s*\d{1,2}(?:\s*[-/]\s*\d{1,2})?|\d{1,4}\.\s?\d{1,2}\.(?:\s?\d{1,2}\.)?|\d+\s*(?:년|월|일|주|시|분|차|분기)"
)
_NUMBER = re.compile(r"(?<![\d.,])(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)(\s*%)?")


def _pct(part: int, whole: int) -> int | None:
    return round(part * 100 / whole) if whole else None


def _note_numbers(data: dict, check, plan, issues_text: str = "") -> dict[str, tuple[set[int], set[int]]]:
    """구역마다 문구에 나와도 되는 (건수, 백분율) 집합. 집계 값·그 구역 표의 건수·그것으로 만든 백분율이다."""
    k = data.get("kpis") or {}
    kpi_vals = {int(v) for v in k.values() if isinstance(v, (int, float)) and not isinstance(v, bool)}
    kpi_vals |= {int(v) for v in (k.get("activities_by_kind") or {}).values()}
    diff = int(k.get("activities") or 0) - int(k.get("activities_prev") or 0)
    kpi_vals.add(abs(diff))
    kpi_pct = {p for p in (_pct(abs(diff), int(k.get("activities_prev") or 0)),) if p is not None}

    acts = data.get("activities") or []
    act_vals = {len(acts), activity_customers(acts), *(int(v) for v in (k.get("activities_by_kind") or {}).values())}
    act_vals |= {int(k.get("activities_prev") or 0), abs(diff)}
    act_pct: set = set()
    for a in acts:  # 활동 제목·정리 줄에 적힌 숫자는 활동 구역 문구에 나와도 된다
        for token, is_pct in _numbers_in(f"{a.get('title') or ''} {a.get('brief') or ''}"):
            (act_pct if is_pct else act_vals).add(token)

    opps = data.get("opportunities") or []
    opp_vals = {len(opps), sum(1 for o in opps if o.get("new")), sum(1 for o in opps if o.get("from_stage")),
                int(k.get("won") or 0), int(k.get("opportunities_new") or 0)}
    for field in ("to_stage", "from_stage"):
        for stage in {o.get(field) for o in opps}:
            opp_vals.add(sum(1 for o in opps if o.get(field) == stage))

    props = data.get("proposals") or []
    prop_vals = {len(props), int(k.get("proposals_new") or 0), int(k.get("proposals_active") or 0), int(k.get("decks_built") or 0)}
    for status in {p.get("status") for p in props}:
        prop_vals.add(sum(1 for p in props if p.get("status") == status))

    check = list(check)
    groups = [sum(1 for i in check if i.result == code) for code in (*ontology.PLAN_RESULTS, "")]
    groups.append(sum(1 for i in check if i.result in ontology.PLAN_CARRY_RESULTS))
    check_vals = {len(check), *groups}
    check_pct = {p for g in groups if (p := _pct(g, len(check))) is not None}

    plan = list(plan)
    carried = sum(1 for i in plan if i.carried_from_id is not None)
    owners = {}
    for i in plan:
        owners[i.owner] = owners.get(i.owner, 0) + 1
    plan_vals = {len(plan), carried, len(plan) - carried, sum(1 for i in plan if i.due), len([o for o in owners if o]), *owners.values()}
    plan_pct = {p for p in (_pct(carried, len(plan)),) if p is not None}

    issue_vals = kpi_vals | {int(data.get("legacy_undated") or 0)}
    issue_pct: set = set()
    for token, is_pct in _numbers_in(issues_text):  # 사용자가 이슈·건의 글에 직접 적은 숫자는 이슈 문구에 나와도 된다
        (issue_pct if is_pct else issue_vals).add(token)
    return {
        "kpi": (kpi_vals, kpi_pct), "activities": (act_vals, act_pct), "opps": (opp_vals, set()), "proposals": (prop_vals, set()),
        "check": (check_vals, check_pct), "plan": (plan_vals, plan_pct), "issues": (issue_vals, issue_pct),
    }


def _numbers_in(text: str) -> list[tuple[str, bool]]:
    """글 속 숫자 (날짜·시각 꼴을 뺀): (쉼표를 뺀 숫자 글, 퍼센트인가)."""
    return [(m.group(1).replace(",", ""), bool(m.group(2))) for m in _NUMBER.finditer(_DATEISH.sub(" ", money.one_number(text or "")))]


def _bad_numbers(text: str, allowed: tuple[set[int], set[int]]) -> list[str]:
    counts, percents = ({str(v) for v in group} for group in allowed)  # 숫자 글로 견준다 (정수는 "14", 사용자 글의 소수는 "1.5" 그대로)
    out = []
    for raw, is_pct in _numbers_in(text):
        if raw not in (percents if is_pct else counts):
            shown = raw + ("%" if is_pct else "")
            if shown not in out:
                out.append(shown)
    return out


def note_line_warnings(notes: dict, data: dict, check=(), plan=(), issues_text: str = "") -> dict[str, list[list[str]]]:
    """구역 문구 줄마다 그 구역 숫자 집합에 없는 숫자 (날짜·시각 꼴은 보지 않는다). 화면이 문장 옆에 "숫자 확인" 을 단다.
    `issues_text` 는 보고 건의 이슈·건의 글(`highlights_md`): 거기 적힌 숫자는 이슈 구역 문구에 나와도 된다."""
    allowed = _note_numbers(data, check, plan, issues_text)
    return {key: [_bad_numbers(line, allowed[key]) for line in note_lines(notes.get(key))] for key in NOTE_KEYS if key in notes}


def note_warnings(notes: dict, data: dict, check=(), plan=(), issues_text: str = "") -> dict[str, list[str]]:
    """문구 속 숫자(정수·소수·퍼센트)가 그 구역 숫자 집합(집계 값·건수·백분율, 이슈는 이슈·건의 글의 숫자도)에 없으면 그 숫자들
    (경고가 없는 구역은 빠진다). 지우지는 않는다."""
    out = {}
    for key, lines in note_line_warnings(notes, data, check, plan, issues_text).items():
        bad = []
        for nums in lines:
            bad += [n for n in nums if n not in bad]
        if bad:
            out[key] = bad
    return out


_LIST_NUMBER = re.compile(r"^\s*\d+[.)]\s+")  # 마크다운 번호 목록 표지 ("1. ") 는 숫자로 보지 않는다


def summary_warnings(summary_md: str, data: dict, check=(), plan=(), issues_text: str = "") -> list[tuple[str, list[str]]]:
    """실적 요약 글(`summary_md`, 보고서 파일 맨 위 "핵심 요약")의 줄마다 집계에 없는 숫자: [(줄, 숫자들)] (경고 없는 줄은 빠진다).
    요약 글은 모든 구역을 아우르므로 허용 값은 모든 구역의 허용 값을 합친 것이다 (이슈·건의 글의 숫자 포함). 지우지는 않는다."""
    allowed = _note_numbers(data, check, plan, issues_text)
    counts = set().union(*(a for a, _ in allowed.values()))
    percents = set().union(*(b for _, b in allowed.values()))
    out = []
    for line in (summary_md or "").splitlines():
        if not line.strip():
            continue
        bad = _bad_numbers(_LIST_NUMBER.sub("", line), (counts, percents))
        if bad:
            out.append((line.strip(), bad))
    return out
