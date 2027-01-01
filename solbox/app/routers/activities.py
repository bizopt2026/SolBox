"""활동 기록 화면."""
from __future__ import annotations

import logging
import re
from dataclasses import replace

from collections import Counter
from datetime import date
from urllib.parse import urlencode
from pathlib import Path
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse, Response
from pydantic import ValidationError
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.ai.gate import keeps_text, require_ai_on
from app.idparse import parse_id, real_ids
from app import activity_attach, needs as needs_lib, next_step, solution_fields as sfields
from app import follow_ups as fu_lib
from app import candidates, customer_links, labels, minutes, new_customer, ontology, origin, relations, ui, visibility
from app.ai.queue import enqueue, queue_position
from app.ai.tasks import ActivityDraft, draft_summary_md, match_mentions, normalize_draft
from app import guards, notices
from app.db import get_db
from app.guards import Once, Rev, form_once, rev_form
from app.extract import decode_text
from app.knowledge import KnowledgeMirror, get_mirror
from app.main import render
from app.models import AIJob, Activity, Project, Customer, DeptOpportunity, FollowUp, IntakeFile, Opportunity, Partner, Solution, User, activity_customers, activity_light, load_summaries
from app.records import (
    LINK_TYPES, NEW_TYPES, ambiguous_view, apply_activity_fields, auto_link_contacts, first_line, link_contacts, linked, rows, spread_contacts, sync_all,
)
from app.redraw import redraws
from app.routers._common import (
    clear_file_targets, get_deletable_or_404, get_or_404, list_filter, newest_first, origin_filter, paginate, row_info, submitted_fields, sort_rows,
)
from app.security import can_delete, require_user

log = logging.getLogger(__name__)
router = APIRouter(prefix="/activities")

MEMO_REQUIRED = ui.FieldError("메모를 쓰거나 텍스트 파일(.txt, .md)을 골라 주세요.", "raw_text")  # 다른 길도 알린다 (UX 2026-12-02 F17)
RAW_REQUIRED = ui.FieldError("어떤 이야기를 했는지 적어 주세요. 짧아도 괜찮아요.", "raw_text")  # 칸을 직접 채우는 폼에는 파일 칸이 없다 (6차 비평 F12)
BAD_MEMO_FILE = "텍스트 파일(.txt, .md)만 올릴 수 있어요."


def read_memo(raw_text: str, memo_file: UploadFile | None, required: ui.FieldError = MEMO_REQUIRED) -> str:
    """입력창 글과 파일 내용을 빈 줄 하나로 이어 붙인다. 둘 다 비면 400."""
    parts = [raw_text.strip()]
    if memo_file is not None and memo_file.filename:
        if Path(memo_file.filename).suffix.lower() not in (".txt", ".md"):
            raise HTTPException(status_code=400, detail=BAD_MEMO_FILE)
        parts.append(decode_text(memo_file.file.read()).strip())
    text = "\n\n".join(p for p in parts if p)
    if not text:
        raise HTTPException(status_code=400, detail=required)
    return text


def prefill_from(db: Session, params, user: User | None) -> dict[str, list[int]]:
    """`?customer_id=` 같은 미리 고르기 값 중 `user` 가 볼 수 있는 기록만 {유형: [번호]} 로 (숫자가 아니거나 없는 번호는 무시한다).
    영업기회·프로젝트·본부 영업기회에서 시작했으면 그 고객도 채운다 (2027-01-01: 고객 없이 남아 그 고객의 접촉 이력에 안 나왔다).
    고객 칸이 온 폼이면 그 답이 먼저다: 사람이 비우거나 바꾼 고객을 되살리지 않는다."""
    if user is None:
        return {}
    out: dict[str, list[int]] = {}
    for param, code in ontology.ACTIVITY_PREFILL.items():
        n = parse_id(params.get(param))
        found = db.get(ontology.TYPES[code].model, n) if n is not None else None
        if found is not None and not candidates.is_candidate(found) and visibility.visible_rows(db, user, [found]):
            out[code] = [n]
    if "dept_opportunity" in out:  # 본부 영업기회에서 시작: 후보 솔루션이 하나뿐이면 그 솔루션도 (직접 준 값이 먼저)
        d = db.get(DeptOpportunity, out["dept_opportunity"][0])
        if len(d.candidates) == 1:
            out.setdefault("solution", [d.candidates[0].solution_id])
    if "customer_id" not in params:
        for code in ("opportunity", "project", "dept_opportunity"):
            if code in out and "customer" not in out and (cid := db.get(ontology.TYPES[code].model, out[code][0]).customer_id) is not None:
                out["customer"] = [cid]
    return out


def prefill_form(customer_id: str = Form(""), partner_id: str = Form(""), project_id: str = Form(""), solution_id: str = Form(""),
                 opportunity_id: str = Form(""), dept_opportunity_id: str = Form(""), fields: frozenset = Depends(submitted_fields)) -> dict[str, str]:
    """등록 화면이 숨은 칸으로 다시 보내는 미리 고르기 값. 고객 칸이 없던 폼이면 `customer_id` 를 넣지 않는다 (비운 것과 가른다)."""
    return {**({"customer_id": customer_id} if "customer_id" in fields else {}), "partner_id": partner_id, "project_id": project_id, "solution_id": solution_id, "opportunity_id": opportunity_id,
            "dept_opportunity_id": dept_opportunity_id}


def prefill_chips(db: Session, selected: dict[str, list[int]]) -> list[dict]:
    """화면에 보일 "연결: 고객 한빛병원" 칩과 다시 보낼 숨은 칸 (param, value)."""
    param_of = {code: param for param, code in ontology.ACTIVITY_PREFILL.items()}
    chips = []
    for code, ids in selected.items():
        obj = db.get(ontology.TYPES[code].model, ids[0])
        if obj is None:  # 다시 그리는 화면에서 볼 수 없는 기록 (app/redraw.py)
            continue
        chips.append({"code": code, "label": ontology.label(code), "name": obj.name, "param": param_of[code], "value": ids[0]})
    return chips


def _dept_choices(db: Session, keep=()) -> list[SimpleNamespace]:
    """활동 기록에 이을 본부 영업기회: 최근 엑셀에 있는 영업중 건 + 이미 고른 건 (몇백 건이라 끝난 건은 고른 것만). 발주처를 뒤에 붙인다."""
    keep = [i for i in keep if isinstance(i, int)]
    cond = and_(DeptOpportunity.active.is_(True), DeptOpportunity.status_bucket == "open")
    rows = db.scalars(select(DeptOpportunity).where(or_(cond, DeptOpportunity.id.in_(keep)) if keep else cond).order_by(DeptOpportunity.name, DeptOpportunity.id))
    return [SimpleNamespace(id=d.id, name=" · ".join(x for x in (d.name or d.code, d.client) if x)) for d in rows]


def _choices(db: Session, user: User, selected: dict | None = None) -> dict:
    """연결 후보. 팀 공유 기록(프로젝트·영업기회)은 보는 사람 기준으로 여기서 거른다."""
    return {
        "dept_opportunity": _dept_choices(db, (selected or {}).get("dept_opportunity", ())),
        "solution": candidates.choices(db, (selected or {}).get("solution", ())),
        "customer": list(db.scalars(select(Customer).order_by(Customer.name))),
        "project": visibility.visible_rows(db, user, list(db.scalars(select(Project).order_by(Project.name)))),
        "partner": list(db.scalars(select(Partner).order_by(Partner.name))),
        # 후속 조치 담당 고르기 (재비평 3차 F6): 사용 중인 사용자 이름. 고르면 저장 때 LinkIndex 가 그 계정에 잇는다 (바깥 사람은 글 그대로)
        "user": [n for n in db.scalars(select(User.name).where(User.is_active.is_(True), User.name != "").order_by(User.name))],
        # 영업기회는 이름만으로 새로 만들 수 없고 여기서 고르기만 한다. 같은 이름이 있을 수 있어 고객 이름을 앞에 붙인다
        "opportunity": [SimpleNamespace(id=o.id, name=f"{o.customer.name} · {o.name}", stage=ontology.OPPORTUNITY_STAGES[o.stage], closed=o.stage not in ontology.OPPORTUNITY_OPEN_STAGES) for o in
                        visibility.visible_rows(db, user, list(db.scalars(select(Opportunity).join(Opportunity.customer).order_by(Customer.name, Opportunity.name, Opportunity.id))))],
    }


def blank_values() -> dict:
    """`activities/_form_fields.html` 이 받는 값 묶음의 기본형."""
    return {
        "kind": ontology.ACTIVITY_KIND_DEFAULT, "date": date.today().isoformat(), "title": "", "raw_text": "", "summary_md": "",
        "follow_ups": [], "demand_signals": [],
        "selected": {t: [] for t in (*LINK_TYPES, *ontology.ACTIVITY_MANUAL_LINKS)},
        "new_names": {t: [] for t in NEW_TYPES},        # 체크된 채로 보이는 새 이름
        "new_candidates": {t: [] for t in NEW_TYPES},   # 체크 해제로 보이는 새 이름 후보 (AI 초안)
        "contacts": None,  # 참석한 담당자 칸 (None 이면 칸이 없다: 직접 입력 새 폼은 저장할 때 자동 연결)
        "customer_asks": [],  # AI 초안 맨 위에서 물을 고객 이름 (customer_links.Ask)
        "auto_opportunity": "",  # AI 초안이 미리 고른 영업기회 번호 (고른 고객의 진행 중인 건이 하나일 때)
        "sole_customer": "",  # 새 니즈 줄의 고객 칸에 미리 적을 이름 (비면 고른 고객이 하나일 때 그 이름)
    }


def contact_choices(scope, checked_ids, new_people=(), ambiguous=()) -> dict:
    """참석한 담당자 칸 값: options [{id, label, checked}], new_people [{value, label}], ambiguous [이름]."""
    from app import contacts as ct

    return {
        "options": [{"id": p.id, "label": " · ".join(x for x in (p.name, p.title, ct.role_label(p.role), p.company.name if p.company else "") if x),
                     "checked": p.id in checked_ids} for p in scope],
        "new_people": list(new_people), "ambiguous": list(ambiguous),
    }


def form_values(a: Activity) -> dict:
    values = blank_values()
    values.update(
        kind=a.kind, date=a.date.isoformat() if a.date else "", title=a.title, raw_text=a.raw_text,
        summary_md=a.summary_md,
        follow_ups=[{"id": f.id, "task": f.task, "owner": f.owner, "due": f.due.isoformat() if f.due else "", "done": f.done,
                     "linked": f.owner_user_id is not None} for f in a.follow_ups],
        demand_signals=[{"id": n.id, "customer": n.customer_name, "content": n.content, "customer_id": n.customer_id, "field_id": n.field_id}
                        for n in a.needs],
        selected={**{t: [o.id for o in getattr(a, rel)] for t, (_, rel) in LINK_TYPES.items()},
                  **{t: [o.id for o in getattr(a, rel)] for t, rel in ontology.ACTIVITY_MANUAL_LINKS.items()}},
    )
    from app.records import contact_scope

    scope = sorted(dict.fromkeys([*contact_scope(a), *a.contacts]), key=lambda p: p.id)
    values["contacts"] = contact_choices(scope, {p.id for p in a.contacts})
    return values


def pending_values(db: Session, a: Activity) -> dict:
    """"확인 전" 회의록을 기록한 사람이 고칠 때: 저장된 값에 AI 가 찾은 할 일·니즈·새 이름을 더해 채운다 (저장하면 확인한 것으로 본다)."""
    values, d = form_values(a), minutes.draft_of(a)
    values["follow_ups"] += [{**f.model_dump(), "id": None, "done": False} for f in d.follow_ups if f.task.strip()]
    values["demand_signals"] += [{"customer": s.customer, "content": s.content, "field_id": sfields.suggest_id(db, s.field), "id": None}
                                 for s in d.demand_signals if s.content.strip()]
    for n in minutes.new_names(a):
        values["new_candidates"][n["rel"]].append(n["name"])
    return values


@redraws
def _form_page(request: Request, db: Session, values: dict, activity: Activity | None = None, error: str | None = None, conflict=None):
    apart = activity is not None and minutes.has_transcript(db, activity)  # 전사록을 본인만 보게 따로 둔 기록: 원문 칸을 그리지 않는다
    return render(
        request, "activities/form.html", status_code=409 if conflict else 400 if error else 200,
        activity=activity, f=values, choices=_choices(db, request.state.user, values["selected"]), error=error, conflict=conflict, today_iso=date.today().isoformat(),
        transcript_apart=apart, transcript_mine=apart and activity.created_by_id == request.state.user.id, reviewing=minutes.can_review(request.state.user, activity) if activity is not None else False, rows_locked=minutes.rows_locked(request.state.user, activity), need_fields=sfields.active_fields(db),
    )


def _int_or_none(raw) -> int | None:
    return parse_id(raw)


def _pad(ids: list[str], column: list[str]) -> list[str]:
    """줄 번호 칸이 없거나 개수가 안 맞는 옛 화면의 제출은 번호 없이 보여 준다."""
    return list(ids) if len(ids) == len(column) else [""] * len(column)


def _submitted_values(
    kind, date_, title, raw_text, summary_md, fu_task, fu_owner, fu_due, ds_customer, ds_content,
    solution_ids, customer_ids, project_ids, partner_ids, new_solutions, new_customers, new_partners,
    fu_id=(), ds_id=(), fu_done=(), opportunity_ids=(), ds_field=None, dept_opportunity_ids=(),
) -> dict:
    """제출된 값을 오류 화면에 다시 보여 줄 형태로 모은다."""
    ids = dict(solution=solution_ids, customer=customer_ids, project=project_ids, partner=partner_ids, opportunity=opportunity_ids,
               dept_opportunity=dept_opportunity_ids)
    return {
        "kind": kind, "date": date_, "title": title, "raw_text": raw_text, "summary_md": summary_md,
        "follow_ups": [{"id": _int_or_none(i), "task": t, "owner": o, "due": d, "done": str(n) in set(fu_done)}
                       for n, (i, t, o, d) in enumerate(rows(_pad(fu_id, fu_task), fu_task, fu_owner, fu_due))],
        "demand_signals": [{"id": _int_or_none(i), "customer": c, "content": t, "field_id": _int_or_none(fd)}
                           for i, c, t, fd in rows(_pad(ds_id, ds_content), ds_customer, ds_content, list(ds_field or []))],
        "selected": {t: [n for i in v if (n := parse_id(i)) is not None] for t, v in ids.items()},
        "new_names": {
            rel: [n.strip() for n in names if n.strip()]
            for rel, names in (("solutions", new_solutions), ("customers", new_customers), ("partners", new_partners))
        },
        "new_candidates": {t: [] for t in NEW_TYPES},
        "contacts": None,  # 오류로 다시 그린 폼에는 참석 칸을 두지 않는다 (다시 저장하면 새 기록은 자동 연결, 고치기는 그대로)
    }


def _resubmitted_contacts(db: Session, customer_ids, partner_ids, contact_ids, new_people) -> dict:
    from app.models import Contact, Customer, Partner

    companies = [db.get(Customer, n) for i in customer_ids if (n := parse_id(i)) is not None] + [db.get(Partner, n) for i in partner_ids if (n := parse_id(i)) is not None]
    picked = {n for i in contact_ids if (n := parse_id(i)) is not None}
    scope = sorted(dict.fromkeys([*(p for c in companies if c is not None for p in c.contacts), *(x for x in (db.get(Contact, i) for i in picked) if x is not None)]),
                   key=lambda p: p.id)
    new = [{"value": v, "label": v.replace("|", " · ").strip(" ·"), "company": "", "checked": True} for v in new_people if str(v).strip()]
    return contact_choices(scope, picked, new)


def review_linked(db: Session, activity: Activity, user: User, request: Request) -> None:
    """영업 B: 저장한 활동 기록에 연결된 진행 중 영업기회의 AI 분석을 자동으로 요청한다 (AI 꺼짐이면 아무것도 안 함)."""
    from sqlalchemy.exc import OperationalError

    from app import opportunity_ai

    db.refresh(activity)
    try:
        opportunity_ai.request_review(db, [o.id for o in activity.opportunities], user.id, request)
    except (OperationalError, guards.WriteBusy):  # 활동 기록은 이미 저장됐다: 잠금에 막힌 분석 요청만 버린다 ([다시 분석]으로 다시 할 수 있다)
        db.rollback()
        log.warning("영업기회 AI 분석 요청이 쓰기 잠금에 막혀 건너뜀 (활동 기록 %s)", activity.id)


def _save(request, db, user, mirror, activity: Activity | None, raw_text, memo_file, kind, date_, title, summary_md,
          fu_task, fu_owner, fu_due, fu_done, ds_customer, ds_content, solution_ids, customer_ids, project_ids,
          partner_ids, new_solutions, new_customers, new_partners, fu_id=(), ds_id=(), opportunity_ids=(),
          contact_ids=None, new_people=(), rev: Rev | None = None, once: Once | None = None, ds_field=None, dept_opportunity_ids=None, memo_id="", chat_message="", customer_answers=(), auto_opportunity=""):
    submitted = _submitted_values(
        kind, date_, title, raw_text, summary_md, fu_task, fu_owner, fu_due, ds_customer, ds_content,
        solution_ids, customer_ids, project_ids, partner_ids, new_solutions, new_customers, new_partners,
        fu_id=fu_id, ds_id=ds_id, fu_done=fu_done, opportunity_ids=opportunity_ids or (), ds_field=ds_field,
        dept_opportunity_ids=dept_opportunity_ids or (),
    )
    if memo_id:  # 메모함에서 시작한 새 기록: 오류로 다시 그려도 메모 연결을 잃지 않게
        submitted["memo_id"] = str(memo_id)
    if chat_message:
        submitted["chat_message"] = str(chat_message)
    submitted["auto_opportunity"] = auto_opportunity
    submitted["customer_asks"] = customer_links.asks_again(db, customer_answers)
    if contact_ids is not None:  # 오류로 다시 그려도 참석 칸과 고른 값을 그대로 (푼 사람이 자동 연결로 되살아나지 않게)
        submitted["contacts"] = _resubmitted_contacts(db, customer_ids, partner_ids, contact_ids, new_people)
    if activity is not None and rev is not None and (conflict := guards.check_rev(activity, rev, values={k: submitted[k] for k in ("kind", "date", "title", "raw_text", "summary_md")})):
        # 그 사이 다른 곳에서 바뀌었거나 같은 번호의 다른 기록이다: 후속 조치·니즈 줄까지 쓴 내용 그대로 보여 주고 저장하지 않는다
        return _form_page(request, db, submitted, activity, conflict=conflict)
    if activity is not None and minutes.has_transcript(db, activity):  # 원문을 따로 둔 기록: 누가 고쳐도 원문은 그대로이고 원문 칸 없이 저장한다
        text = activity.raw_text
    else:
        try:
            text = read_memo(raw_text, memo_file, RAW_REQUIRED)
        except HTTPException as e:
            return _form_page(request, db, submitted, activity, e.detail)
    old = linked(activity) if activity is not None else []
    picked = customer_links.resolve(db, user, customer_answers)
    if picked.error:
        db.rollback()  # 먼저 답한 이름으로 만든 고객도 남기지 않는다
        return _form_page(request, db, submitted, activity, ui.FieldError(picked.error, f"{customer_links.PICK_FIELD}0"))
    is_new = activity is None
    if activity is None:
        activity = Activity(created_by_id=user.id, raw_text=text, origin_type=ontology.ORIGIN_MANUAL)
        db.add(activity)
    apply_activity_fields(
        db, user, activity, kind=kind, date_=date_, title=title, raw_text=text, summary_md=summary_md,
        fu_task=fu_task, fu_owner=fu_owner, fu_due=fu_due, fu_done=fu_done,
        ds_customer=ds_customer, ds_content=ds_content, solution_ids=solution_ids, customer_ids=customer_ids,
        project_ids=project_ids, partner_ids=partner_ids,
        new_solutions=new_solutions, new_customers=new_customers, new_partners=new_partners,
        fu_id=fu_id, ds_id=ds_id, opportunity_ids=opportunity_ids, ds_field=ds_field, dept_opportunity_ids=dept_opportunity_ids,
        keep_rows=minutes.rows_locked(user, activity), picked_customers=picked.by_key,
    )  # 새 이름으로 만든 기록은 직접 입력 유래 (기본값)
    if (auto := parse_id(auto_opportunity)) is not None:  # 화면이 미리 고른 영업기회: 그 고객을 다른 고객으로 바꿨으면 함께 푼다
        activity.opportunities = [o for o in activity.opportunities if o.id != auto or o.customer_id in {c.id for c in activity.customers}]
    if contact_ids is not None:  # 참석한 담당자 칸이 있는 폼: 체크가 정본 (푼 사람은 다시 붙지 않는다)
        link_contacts(db, user, activity, contact_ids, new_people)
    elif is_new:  # 칸이 없는 새 폼: 글에 이름이 나온 담당자를 잇는다
        auto_link_contacts(db, activity)
    spread_contacts(activity)
    if minutes.can_review(user, activity) or (activity.review_state == ontology.REVIEW_KEPT and activity.summary_md):  # 본인이 고쳐 저장하면 읽고 확인한 것, "원문만" 기록에 정리본을 쓰면 회의록이 된 것
        minutes.mark_reviewed(activity)
    bound = activity_attach.bind_needs(db, user, activity) if is_new else None  # 새 기록: 고른 영업기회에 그 고객의 니즈도 함께 잇는다
    db.commit()
    if is_new:
        _link_memo(db, user, memo_id, activity)
        _link_chat(db, user, chat_message, activity)
    sync_all(mirror, activity, old)
    review_linked(db, activity, user, request)
    todos, on_home = _my_todos(db, activity, user) if is_new else (0, False)
    response = notices.redirect(f"/activities/{activity.id}" + (f"?{activity_attach.PARAM}={bound.text()}" if bound else ""),
                                f"{'activity_created' if on_home or not todos else 'activity_created_list'}.{todos}.{len(activity.needs)}" + (f".{len(bound.needs)}" if bound else "") if is_new else "saved")
    return once.done(response) if once is not None else response


@router.get("")
def list_activities(
    request: Request, q: str = "", kind: str = "", page: str = "1", user: User = Depends(require_user), db: Session = Depends(get_db),
):
    stmt = select(Activity).options(*activity_light())  # 걸러 보기·정렬·쪽 나누기에는 원문·정리본이 필요 없다: 이 쪽의 요약 줄만 아래에서 한 번에 읽는다
    q = q.strip()
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        like = f"%{escaped}%"
        stmt = stmt.where(or_(*(c.like(like, escape="\\") for c in (Activity.title, Activity.raw_text, Activity.summary_md)),
                              Activity.customers.any(Customer.name.like(like, escape="\\"))))  # 이어진 고객의 이름으로도 (2027-01-01)
    rows, flt = list_filter(db, request, "activity", sort_rows(request, "activity", newest_first(db.scalars(stmt)), lambda a: a.title or ""))
    rows, origin_tabs, origin_now = origin_filter(request, rows)
    counts = Counter(a.kind for a in rows)  # 구분 탭의 건수: 검색어·걸러 보기를 적용한 목록 기준
    total = len(rows)
    if kind in labels.ACTIVITY_KINDS:
        rows = [a for a in rows if a.kind == kind]
    else:
        kind = ""
    pg = paginate(rows, page)
    load_summaries(db, pg.items)
    tabs = ui.seg_tabs(request, "kind", list(labels.ACTIVITY_KINDS.items()), counts, kind, total)
    return render(request, "activities/list.html", pg=pg, q=q, kind=kind, flt=flt, tabs=tabs, origin_tabs=origin_tabs, origin_now=origin_now, info=row_info(db, "activity", pg.items), record_title=minutes.record_title,
                  customers=customer_names(db, [a.id for a in pg.items]))


def customer_names(db: Session, ids: list[int]) -> dict[int, list[tuple[int, str]]]:
    """목록 한 쪽의 활동 기록마다 연결된 고객 (번호, 이름), 이름순. "연결" 칸이 건수 대신 고객 이름을 보인다 (UX 2순위 2026-11-27).
    쪽의 번호만 한 번에 묻는다 (줄 수와 상관없이 질의 하나)."""
    out: dict[int, list[tuple[int, str]]] = {i: [] for i in ids}
    if ids:
        rows = db.execute(select(activity_customers.c.activity_id, Customer.id, Customer.name)
                          .join(Customer, Customer.id == activity_customers.c.customer_id)
                          .where(activity_customers.c.activity_id.in_(ids)).order_by(Customer.name, Customer.id))
        for aid, cid, name in rows:
            out[aid].append((cid, name))
    return out


@router.get("/new")
def new_form(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """`?customer_id=`·`?partner_id=`·`?project_id=`·`?solution_id=`·`?opportunity_id=`·`?dept_opportunity_id=` 는 상세 화면의 "+ 활동 기록 쓰기": 그 연결을 미리 골라 둔다.
    메모 화면에서는 저장·AI 정리가 그 연결을 이어받고, `?manual=1` 은 모든 칸이 있는 직접 입력 폼의 연결 칸에 미리 고른다.
    `?text=` 는 메모 칸에 미리 채울 글, `?memo=<번호>` 는 메모함의 내 메모 (그 내용으로 채우고, 저장하면 메모를 이 기록에 잇는다).
    `?chat_message=<번호>` 는 우리 팀 대화의 글 (그 글과 대상으로 채우고, 저장하면 글 아래에 이 기록이 남는다). 저장은 사람이 누른다."""
    chat = _chat_message(db, user, request.query_params.get("chat_message"))
    if chat is not None and chat.activity_id is not None:  # 이미 남긴 글: 그 기록으로
        return RedirectResponse(f"/activities/{chat.activity_id}", status_code=303)
    selected = prefill_from(db, {**request.query_params, **_chat_target(db, chat)}, user)
    if request.query_params.get("manual") == "1":
        values = blank_values()
        values["selected"].update(selected)
        if chat is not None:
            values.update(raw_text=chat.body, chat_message=chat.id)
        return _form_page(request, db, values)
    from app import thingz

    if chat is not None:
        return _memo_page(request, db, selected, raw_text=chat.body, chat=chat)
    memo = thingz.own_memo(db, user, request.query_params.get("memo"))
    if memo is not None and (memo.activity_id is not None or memo.record_job_id is not None):  # 이미 기록한 메모는 그 기록으로, 정리 중이면 받은 메모로
        return RedirectResponse(f"/activities/{memo.activity_id}" if memo.activity_id is not None else "/memos", status_code=303)
    if memo is not None:
        return _memo_page(request, db, selected, raw_text=thingz.memo_text(memo), memo=memo)
    return _memo_page(request, db, selected, raw_text=request.query_params.get("text", "")[:PREFILL_TEXT_LIMIT])


PREFILL_TEXT_LIMIT = 4000  # `?text=` 로 받는 글의 최대 길이 (주소로 넘기는 글이라 짧다. 긴 글은 붙여 넣는다)


MEMO_CUSTOMER_LIMIT = 1000  # 메모 화면 "고객(선택)" 목록 (이보다 많으면 칸을 직접 채우기에서 찾는다)


@redraws
def _memo_page(request: Request, db: Session, selected: dict, *, status_code: int = 200, error: str | None = None, raw_text: str = "", flash=None, memo=None, chat=None) -> Response:
    """메모 화면(`activities/new.html`): 미리 고른 연결 칩 + 고객을 아직 고르지 않았으면 "고객(선택)" 칸 (UX 2026-12-02 F10: 현장 메모가
    어느 고객에 붙는지 보이게, AI가 꺼진 날에도 고객에 이어진 기록이 남게). 오류로 다시 그릴 때도 칩·고른 고객을 잃지 않는다."""
    chips = prefill_chips(db, selected)
    manual = "/activities/new?" + urlencode([("manual", "1")] + [(c["param"], c["value"]) for c in chips] + ([("chat_message", chat.id)] if chat is not None else []))
    customer_options, recent = None, []
    # 고객 칩이 있어도 고객 칸을 숨겨 그려 둔다: 칩의 ×로 빼면 그 자리에서 다른 고객을 고를 수 있다 (6차 비평 F32)
    customer_fixed = any(c["param"] == "customer_id" for c in chips)
    rows = db.execute(select(Customer.id, Customer.name).order_by(Customer.name, Customer.id).limit(MEMO_CUSTOMER_LIMIT)).all()
    if rows:
        customer_options = [("", "선택 안 함")] + [(cid, name) for cid, name in rows]
        recent = [] if customer_fixed else _recent_customers(db)
    kw = {"flash": flash} if flash is not None else {}
    return render(request, "activities/new.html", status_code=status_code, error=error, raw_text=raw_text, chips=chips, manual_url=manual, memo=memo, chat=chat,
                  long_memo=memo is not None and minutes.needs_ai(memo), customer_options=customer_options, recent_customers=recent, customer_fixed=customer_fixed, **kw)


MEMO_RECENT_CUSTOMERS = 4  # 메모 화면 위 "최근 고객" 칩 수 (5차 F9: 휴대폰에서 고객 칸이 저장 막대 뒤로 숨었다)


def _recent_customers(db: Session) -> list[tuple[int, str]]:
    """최근 활동 기록에 이어진 고객 (가장 최근 기록 날짜 순, 한 번에 한 질의)."""
    from sqlalchemy import func

    from app.models import activity_customers

    last = func.max(Activity.date)
    q = (select(Customer.id, Customer.name)
         .join(activity_customers, activity_customers.c.customer_id == Customer.id)
         .join(Activity, Activity.id == activity_customers.c.activity_id)
         .group_by(Customer.id, Customer.name).order_by(last.desc(), func.max(Activity.id).desc()).limit(MEMO_RECENT_CUSTOMERS))
    return [(cid, name) for cid, name in db.execute(q).all()]


@router.post("/raw")
def save_raw(
    request: Request, raw_text: str = Form(""), memo_file: UploadFile | None = None, pre: dict = Depends(prefill_form), memo_id: str = Form(""),
    chat_message: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror), once: Once = Depends(form_once),
):
    try:
        text = read_memo(raw_text, memo_file)
    except HTTPException as e:
        return _memo_page(request, db, prefill_from(db, pre, user), status_code=400, error=e.detail, raw_text=raw_text, memo=_own_memo(db, user, memo_id), chat=_chat_message(db, user, chat_message))
    activity = Activity(
        kind=ontology.ACTIVITY_KIND_DEFAULT, date=date.today(), title=first_line(text), raw_text=text, summary_md="",
        created_by_id=user.id, origin_type=ontology.ORIGIN_MANUAL,
    )
    db.add(activity)  # 연결을 붙이기 전에 세션에 넣는다 (다음 연결을 읽을 때의 자동 flush 가 세션 밖 기록을 만나지 않게)
    for code, ids in prefill_from(db, pre, user).items():  # 상세 화면에서 시작했으면 그 연결을 이어받는다
        rel = LINK_TYPES[code][1] if code in LINK_TYPES else ontology.ACTIVITY_MANUAL_LINKS[code]
        getattr(activity, rel).append(db.get(ontology.TYPES[code].model, ids[0]))
    auto_link_contacts(db, activity)  # 메모 "저장": 확인 화면이 없으니 글에 이름이 정확히 나온 담당자만 잇는다
    spread_contacts(activity)
    db.commit()
    _link_memo(db, user, memo_id, activity)
    _link_chat(db, user, chat_message, activity)
    sync_all(mirror, activity)
    review_linked(db, activity, user, request)
    return once.done(notices.redirect(f"/activities/{activity.id}", "activity_created.0.0"))


def _own_memo(db: Session, user: User, memo_id):
    from app import thingz

    return thingz.own_memo(db, user, memo_id)


def _link_memo(db: Session, user: User, memo_id, activity: Activity) -> None:
    """메모함에서 시작한 기록이면 그 메모를 이 기록에 잇는다 (메모함의 "기록함")."""
    if memo_id:
        from app import thingz

        thingz.link_memo(db, user, memo_id, activity)


def _chat_message(db: Session, user: User, raw):
    """"활동 기록으로 남기기"로 온 우리 팀 대화의 글 (없거나 다른 팀 글이면 None)."""
    from app import team_chat

    return team_chat.message(db, user, parse_id(str(raw))) if raw else None


def _chat_target(db: Session, message) -> dict[str, str]:
    """그 글의 대상 기록을 미리 고르는 값 {"customer_id": "3"}."""
    if message is None:
        return {}
    from app import team_chat

    code, target_id = team_chat.target_of(db, message)
    return {next(p for p, c in ontology.ACTIVITY_PREFILL.items() if c == code): str(target_id)}


def _link_chat(db: Session, user: User, message_id, activity: Activity) -> None:
    if message_id:
        from app import team_chat

        team_chat.link_record(db, user, parse_id(str(message_id)), activity)


DRAFT_KIND = "activity_structure"


def _draft_job(db: Session, job_id: int, user: User) -> AIJob:
    job = get_or_404(db, AIJob, job_id)
    if job.kind != DRAFT_KIND:
        raise HTTPException(status_code=404, detail="작업을 찾을 수 없어요.")
    if job.requester_id != user.id:
        raise HTTPException(status_code=403, detail="본인이 요청한 초안만 볼 수 있어요.")
    return job


def draft_values(db: Session, d: ActivityDraft, raw_text: str, prefill: dict | None = None) -> dict:
    """AI 초안을 정리 폼 값으로 바꾼다. 새 이름은 체크 해제 후보로 둔다."""
    d = normalize_draft(d, date.today())
    found = match_mentions(db, d.mentions)
    signals = [s for s in d.demand_signals if s.content.strip()]
    given = (prefill or {}).get("customer")
    linked_ids, asks = customer_links.draft_asks(db, d.mentions.customers, [s.customer for s in signals], given if isinstance(given, list) else ())
    chosen = list(dict.fromkeys([*linked_ids, *(i for i in (given if isinstance(given, list) else ()) if isinstance(i, int))]))
    only = db.get(Customer, chosen[0]) if len(chosen) == 1 and not asks else None
    sole = only.name if only is not None else next((a.name for a in asks if a.pick == customer_links.PICK_NEW), "")  # 이 메모의 고객이 한 곳뿐이면 그 이름
    values = blank_values()
    values.update(
        kind=d.kind, date=d.date, title=d.title, raw_text=raw_text, summary_md=draft_summary_md(d),
        follow_ups=[{**f.model_dump(), "id": None, "done": False} for f in d.follow_ups if f.task.strip()],
        demand_signals=[{"customer": s.customer if s.customer.strip() else sole, "content": s.content, "field_id": sfields.suggest_id(db, s.field), "id": None}
                        for s in signals],
        customer_asks=asks, sole_customer=sole,
        selected={"solution": found["solutions"]["matched"], "customer": linked_ids,
                  "project": found["projects"]["matched"], "partner": found["partners"]["matched"], "opportunity": [], "dept_opportunity": []},
        new_candidates={rel: found[rel]["new"] if rel != "customers" else [] for rel in NEW_TYPES},  # 고객은 맨 위에서 묻는다 (customer_asks)
        ambiguous={t: ambiguous_view(db, model, found[rel]["ambiguous"]) for t, (model, rel) in LINK_TYPES.items() if t != "customer"},
    )
    merge_prefill(values, prefill)
    values["contacts"] = _draft_contacts(db, d, values)
    return values


def _draft_contacts(db: Session, d: ActivityDraft, values: dict) -> dict:
    """AI 초안의 참석자를 고른 고객·파트너의 담당자와 맞춘다: 정확히 맞은 사람·글에 이름이 나온 사람은 미리 체크,
    여럿이면 이름만 알리고, 새 사람은 고른 회사가 하나뿐일 때 체크 안 된 칩으로."""
    from app import contacts as ct
    from app.models import Customer, Partner

    companies = [db.get(Customer, i) for i in values["selected"]["customer"]] + [db.get(Partner, i) for i in values["selected"]["partner"]]
    companies = [c for c in companies if c is not None]
    scope = sorted(dict.fromkeys(p for c in companies for p in c.contacts), key=lambda p: p.id)
    rows = ct.match_attendees(scope, ct.attendee_list(d.attendees), ct.staff_names(db))
    checked = {r["contact_id"] for r in rows if r["status"] == "matched"}
    checked |= {p.id for p in ct.found_in_text(scope, f"{values['raw_text']}\n{values['summary_md']}", ct.staff_names(db))}
    new = []
    if len(companies) == 1:
        new = [{"value": f"{r['name']}|{r['title']}", "label": r["name"] + (f" · {r['title']}" if r["title"] else ""), "company": companies[0].name}
               for r in rows if r["status"] == "new"]
    elif not companies and len(values["customer_asks"]) == 1:  # 아직 등록되지 않은 회사 하나: 저장할 때 그 회사가 이어지면 함께 더한다
        new = [{"value": f"{r['name']}|{r['title']}", "label": r["name"] + (f" · {r['title']}" if r["title"] else ""), "company": values["customer_asks"][0].name}
               for r in rows if r["status"] == "new"]
    return {**contact_choices(scope, checked, new, [r["name"] for r in rows if r["status"] == "ambiguous"]), "draft": True}


def merge_prefill(values: dict, prefill: dict | None) -> None:
    """등록 화면에서 이어받은 연결을 폼 값의 선택에 더한다 (AI가 찾은 연결은 그대로 두고 중복은 뺀다). 형식이 틀린 값은 무시한다."""
    for code, ids in (prefill or {}).items():
        if code in values["selected"] and isinstance(ids, list):
            values["selected"][code] += [i for i in ids if isinstance(i, int) and i not in values["selected"][code]]


def _draft_ai_off(request: Request, exc) -> Response:
    """AI 꺼짐: 쓴 메모와 연결 칩을 그대로 채운 메모 화면을 다시 그린다 (알림 `ai_off`). 폼 표는 쓰지 않았다 (새 화면의 새 표)."""
    if not exc.first("raw_text").strip():
        return None  # 쓴 글이 없으면 보통의 돌려보내기
    pre = {param: value for param in ontology.ACTIVITY_PREFILL if (value := exc.first(param, None)) is not None}
    with request.app.state.session_factory() as db:
        user = db.get(User, request.session.get("user_id")) if request.session.get("user_id") else None
        memo = _own_memo(db, user, exc.first("memo_id")) if user is not None else None
        chat = _chat_message(db, user, exc.first("chat_message")) if user is not None else None
        return _memo_page(request, db, prefill_from(db, pre, user), status_code=409, raw_text=exc.first("raw_text"), flash=notices.inline("ai_off", "/activities/new"), memo=memo, chat=chat)


@router.post("/draft", dependencies=[Depends(require_ai_on)])
@keeps_text(_draft_ai_off)
def start_draft(
    request: Request, raw_text: str = Form(""), memo_file: UploadFile | None = None, pre: dict = Depends(prefill_form), memo_id: str = Form(""),
    chat_message: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db), once: Once = Depends(form_once),
):
    try:
        text = read_memo(raw_text, memo_file)
    except HTTPException as e:
        return _memo_page(request, db, prefill_from(db, pre, user), status_code=400, error=e.detail, raw_text=raw_text, memo=_own_memo(db, user, memo_id), chat=_chat_message(db, user, chat_message))
    prefill = prefill_from(db, pre, user)
    memo, chat = _own_memo(db, user, memo_id), _chat_message(db, user, chat_message)
    if memo is not None and (memo.activity_id is not None or memo.record_job_id is not None):  # 이미 기록했거나 정리 중인 메모를 옛 화면에서 다시 보냈다: AI 에 보내지 않는다 ("원문만" 보관한 글이 나가지 않게)
        return once.done(RedirectResponse(f"/activities/{memo.activity_id}" if memo.activity_id is not None else "/memos", status_code=303))
    job = enqueue(db, DRAFT_KIND, {"raw_text": text, **({"prefill": prefill} if prefill else {}), **({"memo_id": memo.id} if memo else {}), **({"chat_message": chat.id} if chat else {}), **_transcript_input(memo)}, user.id)
    return once.done(RedirectResponse(f"/activities/draft/{job.id}", status_code=303))


def _transcript_input(memo) -> dict:
    """받은 메모(짧은 메모가 아니면 모두 전사록, 2026-12-31)에서 시작한 AI 정리에 싣는 것: 받아쓰기 규칙 표시와 회의 날 (`ai.tasks._structure_activity`)."""
    from app import memo_batch, minutes

    if memo is None or not minutes.needs_ai(memo):
        return {}
    return {"transcript": True, "day": memo_batch.guess_day(memo).isoformat()}


@router.get("/draft/{job_id}")
def draft_page(job_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    job = _draft_job(db, job_id, user)
    raw_text = str((job.input or {}).get("raw_text", ""))
    ctx = dict(job=job, raw_text=raw_text, next=f"/activities/draft/{job.id}", f=None, choices=None, error_kind="", memo_id=(job.input or {}).get("memo_id") or "", chat_message=(job.input or {}).get("chat_message") or "")
    if job.status in ontology.JOB_ACTIVE:
        return render(request, "activities/draft.html", need_fields=sfields.active_fields(db), position=queue_position(db, job), **ctx)
    draft = None
    if job.status == "done":
        try:
            draft = ActivityDraft.model_validate_json(job.result)
        except ValidationError:
            draft = None
    if draft is None:
        values = blank_values()
        values["raw_text"] = raw_text
        merge_prefill(values, (job.input or {}).get("prefill"))
        ctx["error_kind"] = job.shown_error_kind if job.status == "failed" else "bad_output"
    else:
        values = draft_values(db, draft, raw_text, (job.input or {}).get("prefill"))
        if not values["selected"]["opportunity"] and not values["customer_asks"] and (one := activity_attach.only_open(db, user, values["selected"]["customer"])) is not None:
            values["selected"]["opportunity"], values["auto_opportunity"] = [one], str(one)  # 고를 것이 하나뿐이면 골라 두고, 골라 두었다고 말한다
    ctx["choices"] = _choices(db, user, values["selected"])
    return render(request, "activities/draft.html", need_fields=sfields.active_fields(db), position=0, f=values, **{k: v for k, v in ctx.items() if k != "f"})


@router.post("/draft/{job_id}/retry", dependencies=[Depends(require_ai_on)])
def retry_draft(job_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    job = _draft_job(db, job_id, user)
    if job.status != "failed":
        raise HTTPException(status_code=400, detail="실패한 작업만 다시 시도할 수 있어요.")
    new = enqueue(db, DRAFT_KIND, dict(job.input or {}), user.id, job.priority)
    return RedirectResponse(f"/activities/draft/{new.id}", status_code=303)


async def _customer_answers(request: Request) -> list[tuple[str, str]]:
    """AI 초안 맨 위 "처음 보는 고객" 물음의 답 (없는 화면이면 빈 목록)."""
    return customer_links.answers(await request.form())


def _form_params(
    kind: str = Form(ontology.ACTIVITY_KIND_DEFAULT), date_: str = Form("", alias="date"), title: str = Form(""),
    raw_text: str = Form(""), memo_file: UploadFile | None = None, summary_md: str = Form(""),
    fu_task: list[str] = Form([]), fu_owner: list[str] = Form([]), fu_due: list[str] = Form([]),
    fu_done: list[str] = Form([]), ds_customer: list[str] = Form([]), ds_content: list[str] = Form([]),
    fu_id: list[str] = Form([]), ds_id: list[str] = Form([]), ds_field: list[str] = Form([]),
    solution_ids: list[str] = Form([]), customer_ids: list[str] = Form([]),
    project_ids: list[str] = Form([]), partner_ids: list[str] = Form([]), opportunity_ids: list[str] = Form([]),
    dept_opportunity_ids: list[str] = Form([]),
    new_solutions: list[str] = Form([]), new_customers: list[str] = Form([]), new_partners: list[str] = Form([]),
    contact_ids: list[str] = Form([]), new_people: list[str] = Form([]), auto_opportunity: str = Form(""),
    fields: frozenset = Depends(submitted_fields), customer_answers: list = Depends(_customer_answers),
) -> dict:
    if "opportunity_ids" not in fields:  # 영업기회 칸이 없던 옛 화면에서 온 저장: 영업기회 연결은 그대로 둔다 (칸이 와서 비어 있으면 비운다)
        opportunity_ids = None
    if "dept_opportunity_ids" not in fields:  # 본부 영업기회 칸도 같다
        dept_opportunity_ids = None
    if "ds_field" not in fields:  # 분야 칸이 없던 옛 화면: 니즈의 분야는 그대로 둔다
        ds_field = None
    return dict(ds_field=ds_field,
        kind=kind, date_=date_, title=title, raw_text=raw_text, memo_file=memo_file, summary_md=summary_md,
        fu_task=fu_task, fu_owner=fu_owner, fu_due=fu_due, fu_done=fu_done, fu_id=fu_id, ds_id=ds_id,
        ds_customer=ds_customer, ds_content=ds_content, solution_ids=solution_ids, customer_ids=customer_ids,
        project_ids=project_ids, partner_ids=partner_ids, opportunity_ids=opportunity_ids, dept_opportunity_ids=dept_opportunity_ids,
        new_solutions=new_solutions, new_customers=new_customers, new_partners=new_partners,
        contact_ids=contact_ids if "contact_field" in fields else None, new_people=new_people, customer_answers=customer_answers, auto_opportunity=auto_opportunity,
    )


@router.post("")
def create(
    request: Request, params: dict = Depends(_form_params), memo_id: str = Form(""), chat_message: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror), once: Once = Depends(form_once),
):
    return _save(request, db, user, mirror, None, **params, once=once, memo_id=memo_id, chat_message=chat_message)


@router.get("/{activity_id}")
def detail(activity_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    return _detail_page(request, db, user, get_or_404(db, Activity, activity_id))


@redraws
def _detail_page(request: Request, db: Session, user: User, a: Activity, *, status_code: int = 200, customer: new_customer.Draft | None = None) -> Response:
    """활동 기록 상세. `customer` 는 띠의 "고객 고르기"를 오류로 다시 그릴 때 쓴 값 (그 폼을 편 채 보인다)."""
    originals = list(db.scalars(  # 올리기로 만든 기록이면 올린 원본 파일
        select(IntakeFile).where(IntakeFile.target_type == "activity", IntakeFile.target_id == a.id).order_by(IntakeFile.id)
    ))
    bundled = {o.id: o for o in db.scalars(select(Opportunity).where(Opportunity.id.in_({n.opportunity_id for n in a.needs if n.opportunity_id})))}
    attachable = activity_attach.choices(db, user, a)  # 띠의 "붙이기" 가 고를 영업기회 (2027-01-01: 한 번 눌러 이 기록과 니즈를 함께 잇는다)
    ordered = sorted(a.follow_ups, key=lambda f: (f.done, f.due is None, f.due or date.max, f.id or 0))  # 남은 일 → 기한 빠른 순 (홈·후속 조치 목록과 같게, 8차 F14)
    fu_rows = fu_lib.with_who(fu_lib.rows(db, [(fu, a) for fu in ordered], date.today()), user)  # 홈·후속 조치 목록과 같은 줄 (기한 지남 빨강, UX 2026-12-02 F6)
    apart = minutes.has_transcript(db, a)
    meta = ui.stamp_info(db, a)
    ns = next_step.for_activity(a, attachable, [*bundled.values(), *a.opportunities], minutes.can_review(user, a), date.today(), user, writer=meta["author"] or "")
    strip_asks = ns is not None and any(x is not None and x.form == "customer" for x in (ns.primary, ns.secondary))
    asks = strip_asks or activity_attach.can_name(db, user, a)  # 띠가 묻지 않아도 핵심 정보의 고객 줄에서 고를 수 있다 (새 모양 2027-01-01)
    spoken = next((f for f in fu_rows if ns is not None and f["id"] == ns.task), None)
    left = [f for f in fu_rows if not f["done"] and f is not spoken]  # 띠가 큰 글로 말하는 할 일은 아래에 다시 적지 않는다
    left.sort(key=lambda f: ("mine", "none", "other").index(f["who_kind"]))  # 내 것 → 담당 없음 → 남의 것 (그 안은 기한순 그대로)
    names = [n.customer_name for n in activity_attach.nameless(a) if (n.customer_name or "").strip()]
    toggled = request.query_params.get(fu_lib.NOTICE_PARAM, "")
    return render(request, "activities/detail.html", status_code=status_code, activity=a, shown_title=minutes.record_title(a), review=minutes.review_view(db, user, a), transcript_apart=apart,
                  transcript=minutes.transcript_for(db, user, a) if apart else None, can_delete=can_delete(user, a), originals=originals, tasks_left=left, tasks_done=[f for f in fu_rows if f["done"]], strip_task=spoken is not None,
                  today=date.today(), strip_asks=strip_asks, asks=asks,
                  origin=origin.view(db, user, a), need_opportunities=bundled, attach_choices=attachable,
                  attach_undo=activity_attach.undo_view(db, user, a, request.query_params.get(activity_attach.PARAM, "")),
                  ns=ns, ns_open="customer" if customer is not None or request.query_params.get("do") == "customer" else "",
                  nc=(customer or new_customer.offer(db, names[0] if names else "")) if asks else None,
                  customer_options=[("", "선택해 주세요"), *((c.id, c.name) for c in db.execute(select(Customer.id, Customer.name).order_by(Customer.name, Customer.id)))] if asks else [],
                  taken_undo=fu_lib.taken_undo(request, db, user), toggled=fu_lib.toggled_notice(db, toggled, bool(request.query_params.get(fu_lib.UNDO_PARAM)), user) if toggled and fu_lib.toggled_id(toggled) in {f.id for f in a.follow_ups} else None,
                  related=relations.related_for_page(db, a, user), meta=meta)


@router.get("/{activity_id}/edit")
def edit_form(activity_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    a = get_or_404(db, Activity, activity_id)
    return _form_page(request, db, pending_values(db, a) if minutes.can_review(user, a) else form_values(a), a)


@router.get("/{activity_id}/review")
def review_part(activity_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """기록함 줄을 펼칠 때 부르는 "확인하기" 조각 (활동 기록 상세 맨 위와 같은 조각)."""
    a = get_or_404(db, Activity, activity_id)
    return render(request, "activities/_review.html", activity=a, review=minutes.review_view(db, user, a), in_list=True)


@router.post("/{activity_id}/review")
async def confirm_review(
    activity_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror), rev: Rev = Depends(rev_form),
):
    """"확인함": 기록한 본인만. 고른 할 일·니즈·새 이름을 저장하고 "확인 전"을 뗀다. 두 번 눌러도 한 번만 저장한다."""
    a = get_or_404(db, Activity, activity_id)
    form = await request.form()
    back = "/memos?box=recorded" if form.get("back") == "memos" else f"/activities/{a.id}"
    if a.created_by_id != user.id:
        raise HTTPException(status_code=403, detail="회의록은 기록한 사람만 확인할 수 있어요.")
    if a.review_state != ontology.REVIEW_PENDING:
        return notices.redirect(back, "review_already")
    if guards.check_rev(a, rev) is not None:
        return notices.redirect(f"/activities/{a.id}", "review_changed")
    old = linked(a)
    done = minutes.confirm(db, user, a, form)
    if done is None:
        return notices.redirect(back, "review_already")
    sync_all(mirror, a, old)
    review_linked(db, a, user, request)
    return notices.redirect(back, f"review_done.{done[0]}.{done[1]}")


def _attached(request: Request, db: Session, user: User, mirror: KnowledgeMirror, a: Activity, old: list) -> None:
    """붙이기·되돌리기 뒤: 사본을 다시 쓰고, 이어진 영업기회의 AI 분석을 저장할 때와 같이 요청한다."""
    db.commit()
    db.refresh(a)
    sync_all(mirror, a, old)
    review_linked(db, a, user, request)


@router.post("/{activity_id}/customer")
def pick_customer(
    activity_id: int, request: Request, customer_id: str = Form(""), typed: new_customer.Typed = Depends(new_customer.typed),
    user: User = Depends(require_user), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror),
):
    """띠의 "고객 고르기": 고객이 없는 이 기록과, 고객이 빈 니즈에 고객을 정한다. 처음 보는 고객은 그 자리에서 등록한다. 이미 고객이 있으면 바꾸지 않는다."""
    a = get_or_404(db, Activity, activity_id)
    old, url = linked(a), f"/activities/{a.id}"
    if not activity_attach.can_name(db, user, a):
        return notices.redirect(url, "activity_customer_gone")
    nc = new_customer.read(db, customer_id, typed.name, typed.seen)
    if nc.error is None and not nc.wanted and (parse_id(nc.pick) is None or db.get(Customer, parse_id(nc.pick)) is None):
        nc = replace(nc, error=new_customer.missing(db, ui.FieldError("고객을 골라 주세요.", "customer_id")))
    if nc.error is not None:
        return _detail_page(request, db, user, a, status_code=400, customer=nc)
    if not activity_attach.hold(db, user, a):  # 쓰기 잠금을 잡고 다시 본다: 그 사이 다른 사람이 정했으면 새 고객도 만들지 않는다
        db.rollback()
        return notices.redirect(url, "activity_customer_gone")
    customer, problem = nc.make(db, user) if nc.wanted else (db.get(Customer, parse_id(nc.pick)), None)
    if problem is not None:
        db.rollback()
        return _detail_page(request, db, user, a, status_code=400, customer=replace(nc, error=problem))
    activity_attach.set_customer(user, a, customer)
    auto_link_contacts(db, a)
    _attached(request, db, user, mirror, a, old)
    return notices.redirect(url, "activity_customer")


@router.post("/{activity_id}/attach")
def attach_to_opportunity(
    activity_id: int, request: Request, opportunity_id: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror),
):
    """띠의 "붙이기": 이 기록과 이 기록의 같은 고객 니즈를 고른 영업기회에 한 번에 잇는다."""
    a = get_or_404(db, Activity, activity_id)
    old, url = linked(a), f"/activities/{a.id}"
    done = activity_attach.attach(db, user, a, parse_id(opportunity_id))
    if done is None:
        db.rollback()
        return notices.redirect(url, "need_attach_gone")
    _attached(request, db, user, mirror, a, old)
    return notices.redirect(f"{url}?{activity_attach.PARAM}={done.text()}", f"need_attached.{len(done.needs)}" if done.needs else "record_attached")


@router.post("/{activity_id}/attach/undo")
def undo_attach(
    activity_id: int, request: Request, attached: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror),
):
    a = get_or_404(db, Activity, activity_id)
    guards.hold(db, a)
    old, done = linked(a), activity_attach.Attached.read(attached)
    if done is None or activity_attach.detach(db, user, a, done) is None:
        db.rollback()
        return notices.redirect(f"/activities/{a.id}", "need_attach_undo_gone")
    _attached(request, db, user, mirror, a, old)
    return notices.redirect(f"/activities/{a.id}", "need_attach_undone")


@router.post("/{activity_id}")
def update(
    activity_id: int, request: Request, params: dict = Depends(_form_params),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror), rev: Rev = Depends(rev_form),
):
    return _save(request, db, user, mirror, get_or_404(db, Activity, activity_id), **params, rev=rev)


@router.post("/{activity_id}/delete")
def delete(
    activity_id: int, user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror),
):
    a = get_deletable_or_404(db, Activity, activity_id, user)
    related = linked(a)
    mirror.remove(a)
    clear_file_targets(db, "activity", a.id)  # 번호를 다시 쓰는 새 기록이 올린 원본을 물려받지 않게
    minutes.bring_back(db, a)  # 받은 메모에서 기록했으면 그 메모가 "남길 메모"로 돌아온다
    needs_lib.before_activity_delete(db, a)  # 손댄 고객 니즈는 남긴다 (나온 곳만 비운다)
    db.delete(a)
    db.commit()
    for obj in related:
        mirror.sync(obj)
    return notices.redirect("/activities", "deleted")


def _toggle(db: Session, mirror: KnowledgeMirror, fu: FollowUp, request: Request, user: User, undo: bool = False, only_done: bool = False, seen: str = "") -> RedirectResponse:
    """완료 표시를 바꾼다. 되돌리기는 화면이 본 완료(`seen`, `follow_ups.done_mark`)가 아직 그대로일 때만 한다: 그 사이 바뀌었거나 본 값이 없으면 그대로 두고 까닭을 말한다."""
    if undo:
        guards.hold(db, fu)
    if undo and (not fu.done or seen != fu_lib.done_mark(fu)):
        code = "fu_undo_gone" if fu.done else "fu_undo_open"
        db.rollback()
        return notices.redirect(fu_lib.back_to_page(request.headers.get("referer"), fu.id) or f"/activities/{fu.activity_id}", code)
    if fu.done and not undo and not only_done:  # 무엇을 하려는지 말하지 않는 옛 화면의 체크: 이미 끝난 일을 다시 열지 않는다
        db.rollback()
        return notices.redirect(fu_lib.back_to_page(request.headers.get("referer"), fu.id) or f"/activities/{fu.activity_id}", "fu_done_already")
    was = fu.done
    fu.done = not undo  # `undo`: 완료 알림의 "되돌리기"는 늘 남은 일로 (두 번 누르거나 그 사이 누가 되돌렸어도 다시 완료가 되지 않는다).
    # `only_done`: 화면의 체크와 "끝냈어요". 그 사이 누가 끝냈어도 다시 남은 일로 돌리지 않는다
    db.commit()
    mirror.sync(fu.activity)
    mine = f"{user.id}.{fu_lib.done_mark(fu)}" if fu.done and not was else ""  # 내가 방금 끝낸 것만 되돌리기를 단다
    back = fu_lib.redirect_after_toggle(request.headers.get("referer"), fu.id, mine)
    if undo and back:  # 되돌리기: 결과만 알리고 또 되돌리기를 달지 않는다 (5차 F7: 핑퐁). 완료 안내와 같은 자리·모양 (8차 F13)
        path, _, frag = back.partition("#")
        return RedirectResponse(path + f"&{fu_lib.UNDO_PARAM}=1" + (f"#{frag}" if frag else ""), status_code=303)
    return RedirectResponse(back or request.headers.get("referer") or f"/activities/{fu.activity_id}", status_code=303)


@router.post("/{activity_id}/followups/{index}/toggle")
def toggle_follow_up_by_index(
    activity_id: int, index: int, request: Request,
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror),
):
    """옛 주소: 열려 있던 화면이 순번으로 보내는 요청. 순번은 그 활동 기록 안의 위치(순서)로 행을 찾는다."""
    a = get_or_404(db, Activity, activity_id)
    if not 0 <= index < len(a.follow_ups):
        raise HTTPException(status_code=404, detail="후속 조치를 찾을 수 없어요.")
    return _toggle(db, mirror, a.follow_ups[index], request, user)


follow_up_router = APIRouter(prefix="/follow-ups")


@follow_up_router.post("/{follow_up_id}/mine")
def take_follow_up(
    follow_up_id: int, request: Request, saw: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror),
):
    """"내 할 일로": 담당을 내 이름으로 하고 나에게 연결한다 (담당 칸 글이 이름과 달라 연결되지 않은 줄을 위해).
    화면을 연 뒤 다른 사람이 받았거나 끝낸 줄은 건드리지 않고 알린다. 누른 화면에 남고, 알림에서 되돌릴 수 있다."""
    fu = get_or_404(db, FollowUp, follow_up_id)
    back = fu_lib.back_to_page(request.headers.get("referer"), fu.id) or f"/activities/{fu.activity_id}"
    if fu.owner_user_id == user.id and not fu.done:
        return notices.redirect(back, "fu_mine")  # 두 번 눌렀으면 이미 내 것이다
    if fu.done or fu.owner_user_id is not None:
        return notices.redirect(back, "fu_mine_none" if fu.done else "fu_mine_part.0.1")
    if not fu_lib.as_seen(fu, user, saw):  # 화면을 연 뒤 담당 글이 바뀌었다
        return notices.redirect(back, "fu_mine_kept.0.1")
    taken = fu_lib.take(db, user, [fu])
    db.commit()
    if not taken:  # 읽은 뒤에 다른 사람이 먼저 받았거나 지웠다
        if db.get(FollowUp, follow_up_id, populate_existing=True) is None:
            raise guards.GoneWrite()
        return notices.redirect(back, "fu_mine_part.0.1")
    mirror.sync(fu.activity)
    return _taken_redirect(back, taken)


def _my_todos(db: Session, activity: Activity, user: User) -> tuple[int, bool]:
    """활동 기록을 저장한 뒤의 알림: 이 기록에서 내가 맡은 남은 할 일이 몇 건인지와, 그것이 모두 홈 첫 화면에 보이는지.
    날짜가 없거나 먼 일은 홈에 없고, 먼저 할 일이 많으면 "모두 보기"에만 있다: 그때는 후속 조치에 있다고 말한다 (2027-01-01)."""
    from app import today_work

    mine = {fu.id for fu in activity.follow_ups if not fu.done and fu.owner_user_id == user.id}
    return min(9999, len(mine)), bool(mine) and mine <= today_work.home_follow_ups(db, user, date.today())


def _taken_redirect(back: str, rows: list[FollowUp], missed: int = 0, code: str = "fu_mine_part"):
    """"내 담당으로 받기" 뒤: 몇 건 받았는지 알리고, 알림 안의 "되돌리기"가 쓸 줄 번호를 주소에 싣는다 (홈 비평 2026-12-04 F7)."""
    from urllib.parse import parse_qsl, urlencode, urlsplit

    parts = urlsplit(back)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in (fu_lib.TAKEN_PARAM, fu_lib.BLANK_PARAM)]
    query.append((fu_lib.TAKEN_PARAM, fu_lib.join_ids(fu.id for fu in rows)))
    due = f".{rows[0].due:%Y%m%d}" if len(rows) == 1 and rows[0].due else ""  # 지난 날짜도 넘긴다: 날짜가 있는 일에 "언제 할지 적어요" 라고 하지 않는다 ("까지였어요")
    return notices.redirect(parts.path + "?" + urlencode(query) + (f"#{parts.fragment}" if parts.fragment else ""), f"{code}.{len(rows)}.{missed}" if missed else f"fu_mine_n.{len(rows)}{due}")


def _taken_or_missed(back: str, taken: list[FollowUp], wanted: int, code: str = "fu_mine_part"):
    """받으려던 줄 중 받은 것과 못 받은 것의 수를 말한다: 다른 사람이 먼저 받았거나(`fu_mine_part`), 화면이 본 담당과 달라졌다(`fu_mine_kept`)."""
    missed = wanted - len(taken)
    return _taken_redirect(back, taken, missed, code) if taken else notices.redirect(back, f"{code}.0.{missed}")


@follow_up_router.post("/bulk")
def bulk_follow_ups(
    request: Request, ids: list[int] = Form(default=[]), action: str = Form(""), unowned: str = Form(""), saw: list[str] = Form(default=[]),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror),
):
    """후속 조치 목록의 "여러 개 고르기" (UX 2026-12-02 F15): done = 고른 남은 일을 완료로, mine = 고른 남은 일의 담당을 나로,
    unmine = 방금 받은 줄을 받기 전의 담당으로 되돌린다 (서버가 기억하는 것만, `follow_ups.give_back`. 되돌리지 못한 줄은 그대로 두고 몇 건인지 말한다).
    mine 에 `unowned` 가 함께 오면(홈의 "내 담당으로 받기"·"모두 받기") 아직 담당이 없는 줄만 받고, 그 사이 다른 사람이 받은 줄은 그렇다고 알린다 (2027-01-01).
    목록의 mine 은 화면이 본 담당(`saw` = "줄 번호.표시", `follow_ups.owner_mark`)이 아직 그대로인 줄만 받고, 달라진 줄은 두고 몇 건인지 알린다 (2027-01-01).
    끝난 줄은 건드리지 않는다. 고른 것이 없거나 모르는 동작이면 바꾸지 않고 알린다."""
    back = "/follow-ups"
    referer = request.headers.get("referer") or ""
    from urllib.parse import urlsplit

    if urlsplit(referer).path == "/":  # 홈과 모두 보기: 보던 목록으로 돌아간다
        seen = [p for p in urlsplit(referer).query.split("&") if p in ("rows=all", "opp=team", "opp=all")]
        back = "/?" + seen[0] if seen else "/"
    elif re.fullmatch(fu_lib.RECORD_PAGE, urlsplit(referer).path, re.ASCII):  # 활동 기록·고객 상세의 "내 담당으로 받기": 그 화면에 남아 되돌릴 수 있다
        back = urlsplit(referer).path
    elif urlsplit(referer).path == "/follow-ups" and urlsplit(referer).query:
        back = "/follow-ups?" + "&".join(p for p in urlsplit(referer).query.split("&") if not p.startswith(("notice=", "nt=", "fu_toggled=", "fu_taken=", "fu_blank=")))
    rows = list(db.scalars(select(FollowUp).where(FollowUp.id.in_(real_ids(ids)[:500]), FollowUp.done.is_(False)))) if ids and action in ("done", "mine", "unmine") else []
    rows = visibility.visible_rows(db, user, rows)  # 볼 수 없는 할 일(다른 팀 활동 기록의 것)은 번호가 와도 건드리지 않는다 (2026-12-15 검토)
    if action == "unmine":
        rows = fu_lib.give_back(db, user, rows)  # 아직 내가 받은 그대로인 줄만
        db.commit()
        left = len(set(ids)) - len(rows)
        if not rows:
            return notices.redirect(back, "fu_unmine_none")
        for a in {fu.activity.id: fu.activity for fu in rows if fu.activity is not None}.values():
            mirror.sync(a)
        return notices.redirect(back, f"fu_unmine_part.{len(rows)}.{min(left, 9999)}" if left else "fu_unmine")
    if action == "mine" and unowned:
        free = [fu for fu in rows if fu.owner_user_id != user.id]
        if not free:
            return notices.redirect(back, "fu_mine" if rows else "fu_mine_none")  # 두 번 눌렀으면 이미 내 것이다
        taken = fu_lib.take_free(db, user, free)
        db.commit()
        for a in {fu.activity.id: fu.activity for fu in taken if fu.activity is not None}.values():
            mirror.sync(a)
        return _taken_or_missed(back, taken, len(free))
    if action == "mine":
        rows = [fu for fu in rows if fu.owner_user_id != user.id]  # 이미 내 것인 줄은 받은 수에 세지 않는다
    if not rows:
        return notices.redirect(back, "fu_bulk_none")
    wanted = len(rows)
    if action == "mine":
        seen = dict(x.split(".", 1) for x in saw if "." in x)
        rows = fu_lib.take(db, user, [fu for fu in rows if fu_lib.as_seen(fu, user, seen.get(str(fu.id), ""))])  # 화면이 본 담당과 달라진 줄과, 함께 누른 다른 사람이 먼저 받은 줄은 빠진다
    else:
        for fu in rows:
            fu.done = True
    db.commit()
    for a in {fu.activity.id: fu.activity for fu in rows if fu.activity is not None}.values():
        mirror.sync(a)
    return notices.redirect(back, "fu_bulk_done") if action == "done" else _taken_or_missed(back, rows, wanted, "fu_mine_kept")


@follow_up_router.post("/mine-all")
def take_unowned_follow_ups(
    request: Request, ids: list[int] = Form(default=[]),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror),
):
    """홈 "담당 없는 n건 모두 내 할 일로" (UX 2026-12-02): 화면에 보이던 줄 중 아직 끝나지 않았고 담당 칸이 빈 것만 내 것으로 한다.
    담당 글이 있는 줄(다른 사람일 수 있다)은 건드리지 않는다."""
    rows = list(db.scalars(select(FollowUp).where(FollowUp.id.in_(real_ids(ids)[:200]), FollowUp.done.is_(False), FollowUp.owner_user_id.is_(None)))) if ids else []
    rows = [fu for fu in visibility.visible_rows(db, user, rows) if not (fu.owner or "").strip()]  # 다른 팀 할 일은 받지 않는다
    wanted = len(rows)
    rows = fu_lib.take_free(db, user, rows)
    db.commit()
    for a in {fu.activity.id: fu.activity for fu in rows if fu.activity is not None}.values():
        mirror.sync(a)
    referer = fu_lib.redirect_after_toggle(request.headers.get("referer"), 0)
    back = referer.split("?")[0] if referer else "/"
    return _taken_or_missed(back, rows, wanted) if wanted else notices.redirect(back, "fu_mine_none")


@follow_up_router.post("/{follow_up_id}/toggle")
def toggle_follow_up(
    follow_up_id: int, request: Request, undo: str = Form(""), done: str = Form(""), seen: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror),
):
    return _toggle(db, mirror, get_or_404(db, FollowUp, follow_up_id), request, user, undo=bool(undo), only_done=bool(done), seen=seen)
