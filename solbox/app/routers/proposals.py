"""제안 건 화면."""
from __future__ import annotations

import logging
import secrets
from collections import Counter
import shutil
from datetime import date, datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.ai import gate
from app.ai.gate import keeps_text, require_ai_on
from app.idparse import parse_id
from app import business_types as bts, candidates, deck_sources, labels, materials, new_customer, next_step, ontology, opportunities as opps, outline_view, past_proposals, record_sources, relations, ui, visibility
from app.ai.queue import queue_position
from app import guards, notices
from app.db import get_db
from app.guards import Once, Rev, form_once, rev_form
from app.deck import build_deck, replace_retry
from app import pdf_export
from app.sources import SourceLookup
from app.knowledge import KnowledgeMirror, get_mirror, safe_name
from app.main import render
from app.models import BM, Customer, Opportunity, Project, Proposal, ProposalMessage, Solution, User
from app.proposals import (
    candidate_solutions, contact_lines, deck_is_stale, deck_rev, display_title, internal_deck_path, outline_is_legacy, is_group, normalize_group_name, open_check_slides, open_section, reset_for_new_direction,
    section_summaries, start_job, step_states, target_name, target_search_names,
)
from app.redraw import redraws
from app.routers._common import get_deletable_or_404, get_or_404, list_filter, next_href, paginate, proposal_title_of, resync_objects, search_by_name, submitted_fields, sort_rows
from app.security import can_delete, require_user

log = logging.getLogger(__name__)
router = APIRouter(prefix="/proposals")
CUSTOMER_REQUIRED = ui.FieldError("고객을 선택해 주세요.", "customer_id")
SOLUTION_FIRST = "제안할 솔루션이 아직 없어요. 솔루션을 먼저 만들어 주세요. 적은 글은 그대로 있어요."
TARGET_KIND_INVALID = ui.FieldError("대상 종류를 선택해 주세요 (특정 고객 / 여러 고객).", "target_kind")
GROUP_NAME_REQUIRED = ui.FieldError("대상 그룹 이름을 적어 주세요 (예: 전국 지자체).", "group_name")
GROUP_NAME_TOO_LONG = ui.FieldError(f"대상 그룹 이름은 {ontology.PROPOSAL_GROUP_NAME_MAX}자까지 쓸 수 있어요.", "group_name")
GROUP_CUSTOMER_INVALID = ui.FieldError("보낼 고객 중 등록되지 않은 고객이 있어요. 목록에서 다시 골라 주세요.", "group_customer_ids")
GROUP_BM_INVALID = ui.FieldError("선택한 BM 이 없어요. 목록에서 다시 골라 주세요.", "bm_id")
BAD_FEASIBILITY_DATE = ui.FieldError("사업성 검토 완료일은 2027-03-31 처럼 적어 주세요.", "feasibility_done_on")
PROJECT_MISMATCH = ui.FieldError("선택한 고객의 프로젝트가 아니에요.", "project_id")
OPPORTUNITY_MISMATCH = ui.FieldError(opps.OPPORTUNITY_MISMATCH, "opportunity_id")
OPPORTUNITY_PICK = ui.FieldError("어느 영업기회의 제안인지 골라 주세요. 새로 시작하는 제안이면 맨 아래 줄을 골라요.", "opportunity_id")
FRESH = "new"  # "어느 영업기회의 제안인가요?" 의 마지막 줄 "새로 시작하는 제안이에요": 진행 중인 건이 있어도 잇지 않는다고 사람이 고른 것
SOLUTION_GONE = ui.FieldError("고른 솔루션을 찾지 못했어요. 다시 골라 주세요.", "solution_id")
NO_DIRECTION = "먼저 제안 방향을 선택해 주세요."
EMPTY_MESSAGE = "메시지를 적어 주세요."
MAX_MESSAGE, MAX_INSTRUCTION, MAX_MEMO = 4000, 500, 2000
TOO_LONG_MESSAGE = f"메시지는 {MAX_MESSAGE}자까지 보낼 수 있어요."
TOO_LONG_INSTRUCTION = f"추가 지시는 {MAX_INSTRUCTION}자까지 쓸 수 있어요."
TOO_LONG_MEMO = ui.FieldError(f"요청 메모는 {MAX_MEMO}자까지 쓸 수 있어요.", "request_memo")
DECK_BUSY = "AI 작업이 끝난 뒤 'PPT 만들기'를 눌러 주세요."
DECK_FAILED = "PPT 파일을 만들지 못했어요."
DECK_FAILED_LOCKED = "PPT 파일을 만들지 못했어요. 파일이 다른 프로그램(PowerPoint, 백신 검사 등)에 잡혀 있어 저장하지 못했어요. 잠시 뒤 다시 눌러 주세요."
DECK_FAILED_DISK = "PPT 파일을 만들지 못했어요. 데이터 폴더에 파일을 쓸 수 없어요 (디스크 공간이나 폴더 권한을 확인해 주세요)."


def deck_failure_text(exc: BaseException) -> str:
    """제안서 만들기 실패를 사람이 할 일로 바꾼다. 알 수 없는 오류는 종류 이름만 붙인다 (자세한 내용은 app.log)."""
    if isinstance(exc, PermissionError):
        return DECK_FAILED_LOCKED
    if isinstance(exc, OSError):
        return DECK_FAILED_DISK
    return f"{DECK_FAILED} (원인: {type(exc).__name__}. 관리자는 데이터 폴더의 logs\\app.log 에서 자세한 내용을 볼 수 있어요.)"
PPTX_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation"
CHAT_BUSY = "이미 AI 작업이 진행 중이라 보내지 못했어요. 쓴 글은 아래에 남겨 두었으니 작업이 끝나면 다시 보내세요."


def _parse_id(raw: str) -> int | None:
    """ASCII 숫자만 담긴 짧은 문자열이면 정수로, 아니면 None."""
    return parse_id(raw)


def _solution_ids(db: Session, raw: list[str]) -> list[int]:
    """폼에서 온 솔루션 번호 중 실제로 있는 것만, 중복 없이 입력 순서대로."""
    ids: list[int] = []
    for r in raw:
        sid = _parse_id(r)
        if sid is not None and sid not in ids and candidates.get_solution(db, sid) is not None:
            ids.append(sid)
    return ids


def _extra_candidates(db: Session) -> list[Solution]:
    """보류 단계 솔루션 (제안 건에 직접 추가해야 후보가 되는 것). 후보 규칙은 `proposals.candidate_rule`."""
    return list(db.scalars(select(Solution).where(Solution.stage == ontology.STAGE_HOLD).order_by(Solution.name, Solution.id)))


def _group_name_problem(raw: str) -> tuple[str, ui.FieldError | None]:
    """대상 그룹 이름 검사: (다듬은 이름, 오류). 줄바꿈·연속 공백은 한 칸으로 다듬고 60자까지다."""
    name = normalize_group_name(raw)
    if not name:
        return name, GROUP_NAME_REQUIRED
    if len(name) > ontology.PROPOSAL_GROUP_NAME_MAX:
        return name, GROUP_NAME_TOO_LONG
    return name, None


def _group_customers(db: Session, raw: list[str]) -> tuple[list[Customer], bool]:
    """폼에서 온 붙일 고객 번호 -> (고객들, 틀린 번호가 있는가). 중복은 한 번만, 입력 순서대로. 빈 값은 건너뛴다."""
    found: list[Customer] = []
    bad = False
    for r in raw:
        if not r.strip():
            continue
        cid = _parse_id(r.strip())
        customer = db.get(Customer, cid) if cid is not None else None
        if customer is None:
            bad = True
        elif all(c.id != customer.id for c in found):
            found.append(customer)
    return found, bad


def _group_bm(db: Session, raw: str) -> tuple[BM | None, bool]:
    """폼에서 온 신규 사업 BM 번호 -> (BM, 틀렸는가). 비어 있으면 (None, False)."""
    if not raw.strip():
        return None, False
    bid = _parse_id(raw.strip())
    bm = db.get(BM, bid) if bid is not None else None
    return bm, bm is None


def _id_list(raw) -> list[int]:
    """폼의 번호 글 목록 -> 정수 목록 (체크 상자가 지금 값을 비교할 때 쓴다). 숫자가 아닌 것은 건너뛴다."""
    return [n for r in raw or [] if (n := _parse_id(str(r).strip())) is not None]


def _with_focus(form: dict, focus: Solution | None) -> dict:
    """새 제안의 "솔루션" 칸 → 저장할 값. 칸을 따로 두지 않고 요청 메모 첫 줄에 "<이름> 중심으로 제안" 을 적는다 (AI가 방향을 만들 때 읽는 글).
    보류 단계 솔루션은 "직접 추가" 에도 넣어야 후보가 된다."""
    if focus is None:
        return form
    line, memo, extra = f"{focus.name} 중심으로 제안", form["request_memo"], form["extra_solution_ids"]
    if line not in memo:
        memo = f"{line}\n{memo}" if memo else line
    if focus.stage == ontology.STAGE_HOLD and focus.id not in extra:
        extra = [*extra, focus.id]
    return {**form, "request_memo": memo, "extra_solution_ids": extra}


def _opportunity_text(o: Opportunity) -> str:
    """제안 만들기의 영업기회 고르기 한 줄: 이름과 단계. 고른 고객의 것만 보이므로 고객 이름은 붙이지 않는다."""
    return o.name + (f" ({ontology.OPPORTUNITY_STAGES['lost']}한 건)" if o.stage == "lost" else f" ({ontology.OPPORTUNITY_STAGES[o.stage]})")


def _open_of(db: Session, user: User, customer_id: int) -> list[Opportunity]:
    """이 고객의 진행 중인 영업기회. 저장(POST)에서도 화면과 같은 보기 범위로 센다. 하나면 미리 고르고, 둘 이상이면 꼭 고르게 한다 (처음 쓰는 사람 시험 2027-01-01)."""
    return [o for o in visibility.visible_rows(db, user, opps.opportunities_of_customer(db, customer_id)) if o.stage in ontology.OPPORTUNITY_OPEN_STAGES]


@redraws
def _new_page(request: Request, db: Session, form: dict, error: str | None = None):
    customers = search_by_name(db, Customer)
    projects = search_by_name(db, Project)
    form = {"target_kind": ontology.PROPOSAL_TARGET_DEFAULT, "group_name": "", "group_customer_ids": [], "bm_id": "", "business_types": [], "business_types_auto": True, "material_ids": [], "solution_id": "", **form}
    form["group_customer_ids"] = _id_list(form["group_customer_ids"])
    form.setdefault("new_customer", new_customer.Draft(str(form.get("customer_id") or "")))
    cid = _parse_id(str(form.get("customer_id") or ""))
    if not form.get("opportunity_id") and cid is not None and form["target_kind"] != ontology.PROPOSAL_TARGET_GROUP and len(only := _open_of(db, request.state.user, cid)) == 1:
        form["opportunity_id"] = str(only[0].id)  # 하나면 글로 보이고 "바꾸기"로 바꾼다
    chosen = str(form.get("opportunity_id") or "")
    all_opportunities = [o for o in opps.opportunities_of_customer(db, None) if o.stage in ontology.OPPORTUNITY_OPEN_STAGES or str(o.id) == chosen]  # 진행 중인 건과 이미 고른 건
    mine = [o for o in all_opportunities if str(o.customer_id) == str(form.get("customer_id") or "")]  # 고른 고객의 것만 고르기 칸에 그린다
    by_customer: dict[str, list] = {}  # 고객을 바꾸면 app.js 가 이 자료로 칸을 다시 채운다. 모두 이 사람이 볼 수 있는 건이다
    for o in all_opportunities:
        by_customer.setdefault(str(o.customer_id), []).append([str(o.id), _opportunity_text(o), o.name])
    all_bms = search_by_name(db, BM)
    # 사업방식 기본값을 폼에서 바로 따라가게 하는 자료 (JS 보강용. 서버도 같은 규칙으로 정한다: bts.proposal_default)
    bt_defaults = {"opportunities": {str(o.id): {"types": o.business_type_codes, "bm": str(o.bm_id or "")} for o in all_opportunities},
                   "projects": {str(p.id): str(p.bm_id or "") for p in projects}, "bms": {str(b.id): b.business_type or "" for b in all_bms}}
    return render(
        request, "proposals/new.html", status_code=400 if error else 200,
        form=form, error=error, customers=customers, projects=projects, opportunities=mine, opps_by_customer=by_customer, opp_text=_opportunity_text,
        bms=all_bms, extra_candidates=_extra_candidates(db), focus_options=candidates.choices(db), bt_defaults=bt_defaults,
        mat_options=materials.options(db, form["material_ids"]),
    )


def _default_types(db: Session, opportunity: Opportunity | None, project: Project | None, bm: BM | None = None) -> list[str]:
    """제안 건의 검토 사업방식 기본값 (`bts.proposal_default`): 영업기회의 것 → 없으면 BM(영업기회의 BM, 없으면 프로젝트의 BM, 여러 고객 제안은 신규 사업 BM)의 대표 사업방식."""
    if bm is None:
        bm = opportunity.bm if opportunity is not None else (project.bm if project is not None else None)
    return bts.proposal_default(opportunity, bm)


@router.get("")
def list_proposals(
    request: Request, q: str = "", status: str = "", page: str = "1",
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    stmt = select(Proposal).options(selectinload(Proposal.customer), selectinload(Proposal.group_customers), selectinload(Proposal.bm))  # 여러 고객 제안은 고객이 없다 (join 하지 않는다)
    proposals = list(db.scalars(stmt.order_by(Proposal.updated_at.desc(), Proposal.id.desc())))
    q, title_of = q.strip(), proposal_title_of(db, user, proposals)
    if q:
        proposals = [p for p in proposals if q in title_of(p) or any(q in n for n in target_search_names(p))]
    proposals, flt = list_filter(db, request, "proposal", sort_rows(request, "proposal", proposals, title_of))
    counts = Counter(p.status for p in proposals)  # 구분 탭의 건수: 검색어·걸러 보기를 적용한 목록 기준
    total = len(proposals)
    status = status if status in labels.PROPOSAL_STATUSES else ""
    if status:
        proposals = [p for p in proposals if p.status == status]
    tabs = ui.seg_tabs(request, "status", list(labels.PROPOSAL_STATUSES.items()), counts, status, total)
    pg = paginate(proposals, page)
    settings = request.app.state.settings
    nexts = next_step.for_proposals(db, user, pg.items, settings.decks_dir, ai_off=not settings.ai_worker_enabled)  # 이 쪽의 줄만 한 번에 (질의 수는 줄 수와 무관)
    return render(request, "proposals/list.html", today=date.today(), pg=pg, nexts=nexts, next_href=next_href, title_of=title_of, q=q, flt=flt, status=status, tabs=tabs)


@router.get("/new")
def new_form(
    request: Request, customer_id: str = "", project_id: str = "", opportunity_id: str = "", solution_id: str = "", material_id: str = "",
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    """`?customer_id=`·`?project_id=`·`?opportunity_id=`·`?solution_id=` 는 다른 화면의 "+ 제안 만들기": 있는 기록일 때만 미리 채우고 틀린 값은 무시한다.
    `solution_id`: "솔루션" 칸에 미리 고른다. 저장할 때 `_with_focus` 가 요청 메모에 "<이름> 중심으로 제안" 을 적고, 보류 단계면 후보에도 넣는다 (후보 순서는 바뀌지 않는다)."""
    cid = _parse_id(customer_id)
    pid = _parse_id(project_id)
    form = {"customer_id": str(cid) if cid is not None and db.get(Customer, cid) is not None else "",
            "project_id": str(pid) if pid is not None and db.get(Project, pid) is not None else "",
            "opportunity_id": "", "request_memo": "", "extra_solution_ids": []}
    focus = candidates.get_solution(db, _parse_id(solution_id))
    form["solution_id"] = str(focus.id) if focus is not None else ""
    form["material_ids"] = [s.id for s in materials.by_ids(db, [_parse_id(material_id)])]  # 리서치 자료의 "+ 이 자료로 새 제안 만들기"
    oid = _parse_id(opportunity_id)
    opp = db.get(Opportunity, oid) if oid is not None else None
    if opp is not None and customer_id.strip() and customer_id.strip() != str(opp.customer_id):
        opp = None
    if opp is None and form["customer_id"] and len(only := _open_of(db, user, int(form["customer_id"]))) == 1:
        opp = only[0]
    if opp is not None:
        # 영업기회에서 만들기: 고객을 채우고, 프로젝트가 이어져 있으면 미리 채운다 (고칠 수 있다)
        form.update(customer_id=str(opp.customer_id), opportunity_id=str(opp.id))
        if not form["project_id"] and opp.project_id:
            form["project_id"] = str(opp.project_id)
    chosen_opp = db.get(Opportunity, int(form["opportunity_id"])) if form["opportunity_id"] else None
    chosen_project = db.get(Project, int(form["project_id"])) if form["project_id"] else None
    form[record_sources.FIELD] = record_sources.start(db, user, request.query_params)
    form["business_types"] = _default_types(db, chosen_opp, chosen_project)  # 영업기회에서 만들면 그 사업방식이 미리 체크된다 (바꿀 수 있다)
    return _new_page(request, db, form)


@router.post("")
def create(
    request: Request,
    customer_id: str = Form(""), project_id: str = Form(""), opportunity_id: str = Form(""), request_memo: str = Form(""),
    extra_solution_ids: list[str] = Form([]),
    target_kind: str = Form(ontology.PROPOSAL_TARGET_DEFAULT), group_name: str = Form(""), group_customer_ids: list[str] = Form([]), bm_id: str = Form(""),
    material_ids: list[str] = Form([]), solution_id: str = Form(""), reload: str = Form(""), from_source: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db), once: Once = Depends(form_once), mirror: KnowledgeMirror = Depends(get_mirror),
    bt: bts.BTForm = Depends(bts.bt_form), typed: new_customer.Typed = Depends(new_customer.typed), fields: frozenset = Depends(submitted_fields),
):
    nc = new_customer.read(db, customer_id, typed.name, typed.seen, button="제안 만들기")
    form = {
        "customer_id": nc.pick, "new_customer": nc, "project_id": project_id.strip(), "opportunity_id": opportunity_id.strip(),
        "request_memo": request_memo.strip(), "extra_solution_ids": _solution_ids(db, extra_solution_ids),
        "target_kind": target_kind.strip(), "group_name": group_name.strip(), "group_customer_ids": [r.strip() for r in group_customer_ids if r.strip()], "bm_id": bm_id.strip(),
        "business_types": ontology.clean_business_types(bt.codes), "business_types_auto": bt.auto,
        "material_ids": [s.id for s in materials.by_ids(db, _id_list(material_ids))], "solution_id": solution_id.strip(), record_sources.FIELD: from_source,
    }
    if reload:  # 스크립트가 없을 때의 "고른 고객의 영업기회 불러오기": 저장하지 않고 적은 내용 그대로 다시 그린다
        return _new_page(request, db, form)
    if not candidates.choices(db):  # 솔루션이 하나도 없으면 AI가 고를 것도 없다: 만들지 않고 솔루션부터 만들게 한다
        return _new_page(request, db, form, SOLUTION_FIRST)
    focus = candidates.get_solution(db, _parse_id(form["solution_id"]))
    saved = _with_focus(form, focus)  # 오류로 다시 그릴 때는 적은 그대로(form)를 보인다
    if form["target_kind"] not in ontology.PROPOSAL_TARGETS:
        return _new_page(request, db, {**form, "target_kind": ontology.PROPOSAL_TARGET_DEFAULT}, TARGET_KIND_INVALID)
    if len(saved["request_memo"]) > MAX_MEMO:
        return _new_page(request, db, form, TOO_LONG_MEMO)
    if form["solution_id"] and focus is None:
        return _new_page(request, db, form, SOLUTION_GONE)
    if (bt_problem := bts.codes_problem(bt.codes)):
        return _new_page(request, db, form, bt_problem)
    # 사업방식을 직접 고르지 않았으면(칸이 없거나 건드리지 않은 채 비어 있으면) 영업기회·BM 의 것을 기본값으로 쓴다. 직접 고른 값은 그대로 따른다
    use_default = not form["business_types"] and (bt.auto or not bt.present)
    if form["target_kind"] == ontology.PROPOSAL_TARGET_GROUP:
        return _create_group(request, db, form, saved, user, once, mirror, use_default)
    if nc.error:
        return _new_page(request, db, form, nc.error)
    cid = _parse_id(form["customer_id"])
    customer = db.get(Customer, cid) if cid is not None else None
    if customer is None and not nc.wanted:
        return _new_page(request, db, form, new_customer.missing(db, CUSTOMER_REQUIRED))
    owner = customer.id if customer is not None else None  # 저장할 때 함께 만들 고객이면 비어 있다: 있던 프로젝트·영업기회는 이을 수 없다
    project = None
    if form["project_id"]:
        bid = _parse_id(form["project_id"])
        project = db.get(Project, bid) if bid is not None else None
        if not visibility.sees(db, user, project) or project.customer_id != owner:  # 다른 팀 프로젝트는 고를 수 없다
            return _new_page(request, db, form, PROJECT_MISMATCH)
    opportunity = None
    if not form["opportunity_id"] and "opportunity_id" in fields and customer is not None and len(_open_of(db, user, customer.id)) > 1:
        return _new_page(request, db, form, OPPORTUNITY_PICK)  # 화면에서 고르지 않고 보냈다. 칸 없이 부르는 다른 프로그램은 전처럼 막지 않는다
    if form["opportunity_id"] and form["opportunity_id"] != FRESH:
        oid = _parse_id(form["opportunity_id"])
        opportunity = db.get(Opportunity, oid) if oid is not None else None
        if not visibility.sees(db, user, opportunity) or opportunity.customer_id != owner:  # 다른 팀 영업기회는 고를 수 없다 (2026-12-15 검토)
            return _new_page(request, db, form, OPPORTUNITY_MISMATCH)
    types = _default_types(db, opportunity, project) if use_default else form["business_types"]
    if nc.wanted:  # 다른 칸의 검사가 모두 끝난 뒤에 만든다: 제안 건과 한 번에 커밋한다
        customer, problem = nc.make(db, user)
        if problem:
            db.rollback()
            return _new_page(request, db, form, problem)
    proposal = Proposal(
        customer_id=customer.id, project_id=project.id if project else None, opportunity_id=opportunity.id if opportunity else None,
        request_memo=saved["request_memo"], extra_solution_ids=saved["extra_solution_ids"], business_types=",".join(types),
        created_by_id=user.id, **_source_of(db, user, form, customer=customer, project=project, opportunity=opportunity),
    )
    db.add(proposal)
    db.flush()
    materials.attach(db, "proposal", proposal.id, form["material_ids"], user)  # 방향 만들기 작업이 읽기 전에 붙인다
    if gate.ai_is_off(request):  # 처리기가 꺼져 있으면 방향 만들기 작업을 넣지 않는다 (제안 건은 등록된다)
        db.commit()
        if nc.wanted:
            mirror.sync(customer)
        return once.done(notices.redirect(f"/proposals/{proposal.id}", "created_ai_off"))
    start_job(db, proposal, "proposal_directions", user, new=True)  # 제안 건과 작업을 한 번에 커밋한다
    if nc.wanted:
        mirror.sync(customer)
    return once.done(notices.redirect(f"/proposals/{proposal.id}", "created.proposal"))


def _source_of(db: Session, user: User, form: dict, **linked) -> dict:
    """새 제안의 나온 곳 (`record_sources.read`): 시작한 기록이 저장하는 값에 남아 있을 때만. 여러 고객 제안은 고객·영업기회·프로젝트를 잇지 않으므로 솔루션만 본다."""
    solutions = [_parse_id(form["solution_id"]), *form["material_ids"]]
    return record_sources.read(db, user, form[record_sources.FIELD], {"solution": solutions, **{code: [row.id] for code, row in linked.items() if row is not None}})


def _create_group(request: Request, db: Session, form: dict, saved: dict, user: User, once: Once, mirror: KnowledgeMirror, use_default: bool = False):
    """여러 고객 제안 만들기: 대상 그룹 이름 필수(60자까지), 붙일 고객 0..n(모두 등록된 고객이어야 한다), 신규 사업 BM 선택.
    특정 고객 칸(고객·프로젝트·영업기회)은 와도 무시한다: 영업기회·프로젝트는 한 고객의 것이라 여러 고객 제안에는 연결하지 않는다."""
    name, problem = _group_name_problem(form["group_name"])
    form["group_name"] = name or form["group_name"]
    if problem:
        return _new_page(request, db, form, problem)
    customers, bad_customer = _group_customers(db, form["group_customer_ids"])
    if bad_customer:
        return _new_page(request, db, form, GROUP_CUSTOMER_INVALID)
    bm, bad_bm = _group_bm(db, form["bm_id"])
    if bad_bm:
        return _new_page(request, db, form, GROUP_BM_INVALID)
    types = bts.proposal_default(None, bm) if use_default else form["business_types"]  # 여러 고객 제안은 영업기회가 없다: 신규 사업 BM 의 대표 사업방식
    proposal = Proposal(
        target_kind=ontology.PROPOSAL_TARGET_GROUP, group_name=name, customer_id=None, bm_id=bm.id if bm else None,
        request_memo=saved["request_memo"], extra_solution_ids=saved["extra_solution_ids"], business_types=",".join(types), created_by_id=user.id,
        **_source_of(db, user, form),
    )
    proposal.group_customers = customers
    db.add(proposal)
    db.flush()
    materials.attach(db, "proposal", proposal.id, form["material_ids"], user)
    if gate.ai_is_off(request):
        db.commit()
        notice = "created_ai_off"
    else:
        start_job(db, proposal, "proposal_directions", user, new=True)
        notice = "created.proposal"
    resync_objects(db, mirror, [*customers, bm])  # 붙은 고객·신규 사업의 지식 사본 "연결" 에 이 제안 건(그룹 이름)이 적히도록
    return once.done(notices.redirect(f"/proposals/{proposal.id}", notice))


@router.get("/{proposal_id}")
def detail(
    proposal_id: int, request: Request,
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    proposal = get_or_404(db, Proposal, proposal_id)
    return _detail_page(request, db, proposal, user)


@redraws
def _detail_page(
    request: Request, db: Session, proposal: Proposal, user: User, notice: str | None = None,
    status_code: int = 200, **extra,
):
    candidates = candidate_solutions(db, proposal)
    ask_date = request.method == "GET" and request.query_params.get("do") == "date"  # 흐름 줄 밑의 "날짜 적기": 대상 수정 폼을 펴서 연다
    # 방금 실패한 폼이 들어 있는 구역은 열어 둔다
    open_key = ("chat" if extra.get("chat_error") or extra.get("chat_text") else "outline" if extra.get("instruction_text") else "deck" if extra.get("deck_error") else "target" if extra.get("target_conflict") or extra.get("target_error")
                else "target" if ask_date else open_section(proposal))
    settings = request.app.state.settings
    ns = _strip(db, user, proposal, settings)
    return render(
        request, "proposals/detail.html", status_code=status_code, proposal=proposal, title=display_title(proposal),
        candidates=candidates, extra_candidates=_extra_candidates(db),
        notice=notice, can_delete=can_delete(user, proposal),
        position=_position(db, proposal), steps=step_states(proposal), open_key=open_key,
        customer_opportunities=[] if is_group(proposal) else opps.opportunities_of_customer(db, proposal.customer_id),
        all_customers=search_by_name(db, Customer) if is_group(proposal) else [], all_bms=search_by_name(db, BM) if is_group(proposal) else [],
        related=relations.related_for_page(db, proposal, user), ns=ns, source=record_sources.view(db, user, proposal), flow_steps=next_step.flow(db, user, proposal),
        edit_target=bool(ask_date or extra.get("target_conflict") or extra.get("target_error")),
        summaries=section_summaries(proposal, candidates), src=SourceLookup(db, ui=True),
        past_shown=past_proposals.shown(db, user, proposal), **{"opp_solutions": opps.proposal_solutions_view(db, user, proposal), **extra},
    )


def _strip(db: Session, user: User, proposal: Proposal, settings):
    """맨 위 지금 할 일 (구성안 화면과 같은 띠)."""
    ai_off = not settings.ai_worker_enabled
    return outline_view.strip(next_step.for_proposals(db, user, [proposal], settings.decks_dir, ai_off=ai_off).get(proposal.id), proposal, ai_off)


def _position(db: Session, proposal: Proposal) -> int:
    job = proposal.active_job
    return queue_position(db, job) if job is not None else 0


@router.get("/{proposal_id}/status")
def status(
    proposal_id: int, request: Request,
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    proposal = db.get(Proposal, proposal_id)
    if proposal is None:  # 그 사이 지워졌다. 조회를 멈추고 목록으로 보낸다.
        return Response("제안 건이 없어요.", headers={"HX-Redirect": "/proposals"})
    job = proposal.active_job
    if job is not None and job.status in ontology.JOB_ACTIVE:
        return render(request, "proposals/_status.html", proposal=proposal, job=job, position=_position(db, proposal), poll=True)
    return Response("작업이 끝났어요.", headers={"HX-Redirect": f"/proposals/{proposal.id}"})


@router.get("/{proposal_id}/progress")
def progress(
    proposal_id: int, request: Request, section: str = "outline",
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    """구역 안 진행 상자 조각 (`_job_box.html`). 그 구역의 작업이 끝나면 쪽을 새로 고쳐(HX-Refresh) 새 결과를 보인다."""
    proposal = db.get(Proposal, proposal_id)
    if proposal is None:
        return Response("제안 건이 없어요.", headers={"HX-Redirect": "/proposals"})
    section = section if section in ("outline", "directions") else "outline"
    job = proposal.active_job
    if job is not None and job.status in ontology.JOB_ACTIVE and ontology.JOB_KIND_STEP.get(job.kind) == section:
        return render(request, "proposals/_job_box.html", proposal=proposal, section=section, position=_position(db, proposal))
    return Response("작업이 끝났어요.", headers={"HX-Refresh": "true"})


@router.get("/{proposal_id}/chat/live")
def chat_live(
    proposal_id: int, request: Request,
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    """대화 구역 조각. 대기·진행 중에는 스스로 다시 부르고, 끝나면(완료·실패) 최종 모양과 함께 위쪽 안내·단계 표시줄·요약을
    같은 응답으로 바꾼다 (쪽 전체를 새로 불러오지 않는다)."""
    proposal = db.get(Proposal, proposal_id)
    if proposal is None or not _has_selection(proposal):  # 지워졌거나 방향이 바뀌었다. 쪽을 새로 불러온다.
        return Response("", headers={"HX-Redirect": "/proposals" if proposal is None else f"/proposals/{proposal.id}"})
    finished = not _is_busy(proposal)
    if not finished:  # 아직 대기·진행: 맨 끝 말풍선 한 덩어리만 돌려준다 (앞선 메시지·펼침·입력칸은 그대로)
        return render(request, "proposals/_chat_tail.html", proposal=proposal, src=SourceLookup(db, ui=True))
    settings = request.app.state.settings
    extra = dict(steps=step_states(proposal), summaries=section_summaries(proposal, candidate_solutions(db, proposal)),
                 ns=_strip(db, user, proposal, settings))
    response = render(request, "proposals/_chat_live.html", proposal=proposal, oob_done=True, src=SourceLookup(db, ui=True), **extra)
    # 끝났다: 대화 구역 전체(입력칸 켜짐·최종 말풍선)로 바꾸고, 위쪽 안내·단계 표시줄·요약도 같은 응답으로 바꾼다
    response.headers["HX-Retarget"] = "#chat-live"
    response.headers["HX-Reswap"] = "outerHTML"
    return response


def _start(
    db: Session, proposal: Proposal, kind: str, user: User, extra: dict | None = None, anchor: str = "",
) -> RedirectResponse:
    started = start_job(db, proposal, kind, user, extra)
    if not started:
        return notices.redirect(f"/proposals/{proposal.id}", "busy")
    return RedirectResponse(f"/proposals/{proposal.id}{anchor}", status_code=303)  # 작업이 시작됨: 진행 표시가 알림을 대신한다


@router.post("/{proposal_id}/directions", dependencies=[Depends(require_ai_on)])
def make_directions(
    proposal_id: int, user: User = Depends(require_user), db: Session = Depends(get_db),
):
    proposal = get_or_404(db, Proposal, proposal_id)
    return _start(db, proposal, "proposal_directions", user, anchor="#directions")


@router.post("/{proposal_id}/select")
def select_direction(
    proposal_id: int, request: Request, index: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror),
):
    proposal = get_or_404(db, Proposal, proposal_id)
    job = proposal.active_job
    if job is not None and job.status in ontology.JOB_ACTIVE:
        return notices.redirect(f"/proposals/{proposal.id}", "busy")
    i = _parse_id(index)
    directions = proposal.directions or []
    if i is None or i >= len(directions):
        raise HTTPException(status_code=400, detail="없는 방향이에요.")
    chosen = directions[i]
    solutions = [s for sid in (x.get("solution_id") for x in chosen.get("solutions", [])) if (s := db.get(Solution, sid))]
    if not solutions:
        raise HTTPException(status_code=400, detail="선택한 방향의 솔루션이 더 이상 없어요. 방향을 다시 만들어 주세요.")
    if proposal.selected_index is not None and proposal.selected_index != i:
        reset_for_new_direction(proposal, request.app.state.settings.decks_dir)
    proposal.selected_index = i
    proposal.status = "refining"
    proposal.solutions = solutions
    if not proposal.title:
        proposal.title = chosen.get("title", "")
    guards.touch(proposal, user)
    db.flush()  # 쓰기 잠금을 먼저 잡는다: 아래에서 다시 읽은 영업기회의 솔루션이 커밋할 때까지 바뀌지 않는다
    opp, added = opps.add_proposal_solutions(db, user, proposal)
    db.commit()
    if added:
        resync_objects(db, mirror, [opp, *opps.dependents(db, opp)])
    else:
        resync_objects(db, mirror, [proposal.opportunity])  # 더한 것이 없어도 낸 솔루션은 바뀐다 (사본의 "제안한 솔루션")
    return notices.redirect(f"/proposals/{proposal.id}", f"direction_linked.{added}" if added else "direction_selected")


def _has_selection(p: Proposal) -> bool:
    return p.selected_index is not None and 0 <= p.selected_index < len(p.directions or [])


def _is_busy(p: Proposal) -> bool:
    return p.active_job is not None and p.active_job.status in ontology.JOB_ACTIVE


def _ai_off_detail(request: Request, exc, **extra):
    """AI 꺼짐: 쓴 글을 채운 제안 화면을 다시 그린다 (AI 꺼짐 줄 하나만 보인다). 제안 건이 없으면 None (보통의 돌려보내기)."""
    with request.app.state.session_factory() as db:
        proposal = db.get(Proposal, request.path_params.get("proposal_id"))
        if proposal is None:
            return None
        # 안내는 화면의 AI 꺼짐 줄(`ai_note`) 하나만 보인다 (알림·입력칸 오류를 더 얹지 않는다). 쓴 글은 입력칸에 남는다.
        return _detail_page(request, db, proposal, request.state.user, status_code=409, **extra)


def _chat_ai_off(request: Request, exc):
    if not exc.first("message").strip():
        return None
    return _ai_off_detail(request, exc, chat_text=exc.first("message"))


def _outline_ai_off(request: Request, exc):
    if not exc.first("instruction").strip():
        return None
    return _ai_off_detail(request, exc, instruction_text=exc.first("instruction"))


@router.post("/{proposal_id}/chat", dependencies=[Depends(require_ai_on)])
@keeps_text(_chat_ai_off)
def chat(
    proposal_id: int, request: Request, message: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    proposal = get_or_404(db, Proposal, proposal_id)
    if not _has_selection(proposal):
        raise HTTPException(status_code=400, detail=NO_DIRECTION)
    text = message.strip()
    if not text:
        return _detail_page(request, db, proposal, user, status_code=400, chat_error=EMPTY_MESSAGE)
    if len(text) > MAX_MESSAGE:
        return _detail_page(request, db, proposal, user, status_code=400, chat_error=TOO_LONG_MESSAGE)
    if _is_busy(proposal):  # 쓴 글은 입력칸에 남겨 둔다 (끝난 뒤 다시 보내면 된다)
        return _detail_page(request, db, proposal, user, status_code=409, chat_error=CHAT_BUSY, chat_text=text)
    pid = proposal.id
    # 메시지와 작업은 한 트랜잭션이다 (잠금에 막혀 503 이 나도 메시지만 남지 않는다: 다시 보내면 정확히 하나)
    if start_job(db, proposal, "proposal_chat", user, rows=[ProposalMessage(proposal_id=pid, role="user", content=text)]) is None:  # 그 사이 다른 요청이 먼저 작업을 잡았다.
        if not db.scalar(select(func.count()).select_from(Proposal).where(Proposal.id == pid)):  # 제안 건이 그 사이 지워졌다
            return RedirectResponse("/proposals", status_code=303)
        return _detail_page(request, db, proposal, user, status_code=409, chat_error=CHAT_BUSY, chat_text=text)
    return RedirectResponse(f"/proposals/{pid}#chat", status_code=303)


@router.post("/{proposal_id}/chat/retry", dependencies=[Depends(require_ai_on)])
def chat_retry(
    proposal_id: int, user: User = Depends(require_user), db: Session = Depends(get_db),
):
    proposal = get_or_404(db, Proposal, proposal_id)
    job = proposal.active_job
    last = proposal.messages[-1] if proposal.messages else None
    if (
        not _has_selection(proposal) or job is None or job.kind != "proposal_chat" or job.status != "failed"
        or last is None or last.role != "user"
    ):
        raise HTTPException(status_code=400, detail="다시 시도할 수 있는 대화 작업이 없어요.")
    return _start(db, proposal, "proposal_chat", user, anchor="#chat")


@router.post("/{proposal_id}/outline", dependencies=[Depends(require_ai_on)])
@keeps_text(_outline_ai_off)
def make_outline(
    proposal_id: int, instruction: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    proposal = get_or_404(db, Proposal, proposal_id)
    if not _has_selection(proposal):
        raise HTTPException(status_code=400, detail=NO_DIRECTION)
    if len(instruction.strip()) > MAX_INSTRUCTION:
        raise HTTPException(status_code=400, detail=TOO_LONG_INSTRUCTION)
    return _start(db, proposal, "proposal_outline", user, {"instruction": instruction.strip()}, anchor="#outline")


@router.post("/{proposal_id}/deck")
def build(
    proposal_id: int, request: Request, back: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    p = get_or_404(db, Proposal, proposal_id)
    if not p.outline or not p.outline.get("slides"):
        raise HTTPException(status_code=400, detail="구성안이 없어요.")
    if _is_busy(p):
        raise HTTPException(status_code=400, detail=DECK_BUSY)
    if outline_is_legacy(p.outline) and request.app.state.settings.ai_worker_enabled:
        # 새 양식(목차·섹션·장 모양·아이콘)은 구성안에 적힌 값으로 그려진다. 옛 구성안으로 PPT 만 다시 만들면 옛 모양 그대로이므로 구성안부터 새 양식으로 다시 만든다 (끝나면 "PPT 만들기"를 다시 누른다)
        instruction = "이전 구성안의 주제와 흐름을 이어서, 새 양식(섹션·장 모양·아이콘)으로 다시 구성해요."
        if start_job(db, p, "proposal_outline", user, {"instruction": instruction}) is None:
            return notices.redirect(f"/proposals/{p.id}", "busy")
        return notices.redirect(f"/proposals/{p.id}#outline", "deck_restyle")
    folder = request.app.state.settings.decks_dir / str(p.id)
    now = datetime.now()
    name = f"deck-{now:%Y%m%d-%H%M%S}-{secrets.token_hex(3)}{deck_rev(p.outline)}.pptx"  # 끝의 열 글자로 그 뒤에 구성안의 글이 바뀌었는지 안다 (`deck_is_stale`)
    temp, final = folder / f"{name}.tmp", folder / name
    internal_temp = internal_deck_path(temp)
    old_name = p.deck_name
    try:
        folder.mkdir(parents=True, exist_ok=True)
        removed, quality = _write_deck_pair(db, p, temp, user, settings=request.app.state.settings)
        replace_retry(temp, final)
        replace_retry(internal_temp, internal_deck_path(final))
        p.deck_name, p.deck_built_at, p.status, p.deck_removed, p.deck_quality = name, now, "deck", removed, quality
        db.commit()
    except Exception as exc:
        log.exception("제안서 %s 파일을 만들지 못했어요", p.id)  # 원인을 app.log 에 남긴다 (예전에는 남지 않았다)
        db.rollback()
        for f in (temp, internal_temp, final, internal_deck_path(final)):
            try:
                f.unlink(missing_ok=True)
            except OSError:
                log.warning("만들다 만 제안서 파일을 지우지 못했어요: %s", f, exc_info=True)
        db.refresh(p)
        return _detail_page(request, db, p, user, status_code=400, deck_error=deck_failure_text(exc))
    if old_name and old_name != name:
        # 옛 파일 지우기는 힘껏만 한다: 새 제안서는 이미 저장됐다. Windows 에서 파워포인트가 연 파일은 PermissionError 가 난다 (남겨 두고 로그만).
        for old in (folder / old_name, internal_deck_path(folder / old_name), pdf_export.pdf_path(folder / old_name)):
            try:
                old.unlink(missing_ok=True)
            except OSError:
                log.warning("이전 제안서 파일을 지우지 못했어요 (열려 있을 수 있음, 새 파일은 정상): %s", old, exc_info=True)
    suffix = "/outline#deck" if back == "outline" else "#deck"
    return notices.redirect(f"/proposals/{p.id}{suffix}", "deck_built_check" if open_check_slides(p.outline) else "deck_built")  # 확인할 곳이 남았으면 전하라고 하지 않는다


def _write_deck_pair(db: Session, p: Proposal, customer_path, user: User, settings=None) -> tuple[int, list | None]:
    """같은 구성안으로 고객용(`customer_path`)과 내부 검토용(그 옆 `-internal`) 파일을 쓴다 (각각 임시 파일에 쓴 뒤 바꿔치기: `build_deck`).
    (고객용에서 뺀 줄 수, 고객용 파일의 품질 검사 결과)를 돌려준다. `settings` 의 배경 그림·로고·회사 이름을 쓴다 (없으면 꾸밈 없이)."""
    paths = [src for s in p.outline["slides"] if isinstance(s, dict) for src in s.get("sources") or [] if isinstance(src, str)]
    team = user.team.name if getattr(user, "team", None) is not None else ""
    line = f"{target_name(p)} 귀중" + (f" · {p.project.name}" if p.project is not None and p.project.name else "")
    common = dict(customer_name=target_name(p), today=date.today(), contact=contact_lines(user), team=team, customer_line=line,
                  background=getattr(settings, "deck_background", None), logo=getattr(settings, "deck_logo", None),
                  logo_small=getattr(settings, "deck_logo_small", None), logo_white=getattr(settings, "deck_logo_white", None),
                  company=getattr(settings, "deck_company", ""))
    stats: dict = {}
    outline = materials.customer_deck(db, p)
    build_deck(outline, customer_path, audience="customer", stats=stats, customer_sources=deck_sources.customer_labels(db, p, outline), **common)
    build_deck(p.outline, internal_deck_path(customer_path), audience="internal", source_labels=SourceLookup(db).labels(paths), **common)
    return stats.get("removed", 0), stats.get("quality")


DECK_VERSIONS = {"customer": "고객용", "internal": "내부검토용"}  # 파일 이름에 붙는 말
DECK_ASCII = {"customer": "customer", "internal": "internal"}


@router.get("/{proposal_id}/deck")
def download(
    proposal_id: int, request: Request, version: str = "customer",
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    """`?version=customer`(기본, 고객용: 발표자 노트 없음) / `internal`(내부 검토용: 노트에 출처·확인 항목)."""
    p = get_or_404(db, Proposal, proposal_id)
    version = version if version in DECK_VERSIONS else "customer"
    customer_path = request.app.state.settings.decks_dir / str(p.id) / p.deck_name if p.deck_name else None
    if customer_path is None or not customer_path.is_file():
        raise HTTPException(status_code=404, detail="만든 PPT 파일이 없어요.")
    internal_path = internal_deck_path(customer_path)
    if not internal_path.is_file():
        # 두 파일로 나누기 전에 만든 제안서: 그 파일은 노트가 든 것이라 고객용으로도 내부용으로도 내려보내지 않는다.
        # 읽기 요청 안에서 파일을 다시 쓰지 않고, 제안 화면으로 돌려보내 사용자가 "다시 만들기" 를 누르게 한다.
        return notices.redirect(f"/proposals/{p.id}#deck", "deck_old")
    path = customer_path if version == "customer" else internal_path
    suffix = f"_{DECK_VERSIONS[version]}.pptx"
    title = materials.customer_title(db, p) if version == "customer" else display_title(p)
    disposition = f'attachment; filename="proposal-{p.id}-{DECK_ASCII[version]}.pptx"; filename*=UTF-8\'\'' + quote(safe_name(title) + suffix)
    return FileResponse(path, media_type=PPTX_TYPE, headers={"Content-Disposition": disposition})


def _customer_deck(request: Request, p: Proposal):
    """지금 고객용 제안서 파일. 없거나 두 파일로 나누기 전의 옛 파일이면 None."""
    if not p.deck_name:
        return None
    path = request.app.state.settings.decks_dir / str(p.id) / p.deck_name
    return path if path.is_file() and internal_deck_path(path).is_file() else None


@router.post("/{proposal_id}/deck/pdf")
def make_pdf(
    proposal_id: int, request: Request, back: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    """고객용 제안서를 PDF 로 바꾼다 (베타 AJ, `app/pdf_export.py`). 요청 안에서 끝까지 기다린다 (보통 수십 초, 최대 `PDF_TIMEOUT_S`).
    PDF 는 고객용 파일에서만 만든다 (내부 검토용 노트가 PDF 에 들어가지 않게)."""
    p = get_or_404(db, Proposal, proposal_id)
    settings = request.app.state.settings
    suffix = "/outline#deck" if back == "outline" else "#deck"
    deck = _customer_deck(request, p)
    if deck is None or deck_is_stale(p):
        raise HTTPException(status_code=400, detail="먼저 PPT 를 (다시) 만들어 주세요.")
    if not pdf_export.methods(settings):
        return notices.redirect(f"/proposals/{p.id}{suffix}", "pdf_unavailable")
    db.rollback()  # 긴 변환 동안 읽기 트랜잭션을 잡고 있지 않는다
    try:
        pdf_export.convert(deck, settings)
    except pdf_export.PdfError as e:
        log.warning("제안서 %s PDF 를 만들지 못했어요: %s", proposal_id, e)
        return notices.redirect(f"/proposals/{proposal_id}{suffix}", "pdf_failed")
    return notices.redirect(f"/proposals/{proposal_id}{suffix}", "pdf_built")


@router.get("/{proposal_id}/deck/pdf")
def download_pdf(
    proposal_id: int, request: Request, download: str = "",
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    """고객용 제안서의 PDF. 기본은 브라우저에서 여는 미리보기(`inline`), `?download=1` 이면 내려받기."""
    p = get_or_404(db, Proposal, proposal_id)
    deck = _customer_deck(request, p)
    pdf = pdf_export.pdf_path(deck) if deck is not None else None
    if pdf is None or not pdf.is_file():
        raise HTTPException(status_code=404, detail="만든 PDF 가 없어요.")
    mode = "attachment" if download else "inline"
    disposition = f'{mode}; filename="proposal-{p.id}-customer.pdf"; filename*=UTF-8\'\'' + quote(safe_name(materials.customer_title(db, p)) + "_고객용.pdf")
    return FileResponse(pdf, media_type="application/pdf", headers={"Content-Disposition": disposition})


@router.post("/{proposal_id}/target")
def update_target(
    proposal_id: int, request: Request,
    request_memo: str = Form(""), extra_solution_ids: list[str] = Form([]), opportunity_id: str = Form(""),
    group_name: str = Form(""), group_customer_ids: list[str] = Form([]), bm_id: str = Form(""), feasibility_done_on: str = Form(""),
    material_ids: list[str] = Form([]),
    user: User = Depends(require_user), db: Session = Depends(get_db), fields: frozenset = Depends(submitted_fields),
    rev: Rev = Depends(rev_form), mirror: KnowledgeMirror = Depends(get_mirror), bt: bts.BTForm = Depends(bts.bt_form),
):
    proposal = get_or_404(db, Proposal, proposal_id)
    group = is_group(proposal)
    shown_types = ontology.clean_business_types(bt.codes) if bt.present else proposal.business_type_codes
    linked_before = proposal.opportunity_id
    before = [*proposal.group_customers, proposal.bm] if group else []  # 대상 종류는 만든 뒤 바꾸지 않는다 (방향·구성안·제안서가 대상에 묶여 있어 바꾸면 무엇을 지킬지 정할 수 없다). 폼의 종류 칸은 읽지 않는다
    typed = {"request_memo": request_memo, **({"group_name": group_name} if group else {}), **({"business_types": ontology.business_types_text(bt.codes)} if bt.present else {})}
    stored = {"request_memo": proposal.request_memo, "group_name": proposal.group_name, "business_types": ontology.business_types_text(proposal.business_types)}
    feasibility = "feasibility_done_on" in fields  # '27 목표 제안 실적 기준일. 칸이 오지 않으면 그대로 둔다
    if feasibility:
        typed["feasibility_done_on"] = feasibility_done_on.strip()
        stored["feasibility_done_on"] = proposal.feasibility_done_on.isoformat() if proposal.feasibility_done_on else ""
    if conflict := guards.check_rev(proposal, rev, values=typed, stored=stored):  # 대상 폼: 쓴 내용을 그대로 두고 다시 보여 준다
        return _detail_page(request, db, proposal, user, status_code=409, target_conflict=conflict,
                            target_form={"request_memo": request_memo, "opportunity_id": opportunity_id, "extra_solution_ids": _solution_ids(db, extra_solution_ids),
                                         "group_name": group_name, "group_customer_ids": _id_list(group_customer_ids), "bm_id": bm_id.strip(), "material_ids": _id_list(material_ids),
                                         "business_types": shown_types})
    if len(request_memo.strip()) > MAX_MEMO:
        raise HTTPException(status_code=400, detail=TOO_LONG_MEMO)
    done_on = None
    if feasibility and feasibility_done_on.strip():
        try:
            done_on = date.fromisoformat(feasibility_done_on.strip())
        except ValueError:
            return _detail_page(request, db, proposal, user, status_code=400, target_error=BAD_FEASIBILITY_DATE,
                                target_form={"request_memo": request_memo, "opportunity_id": opportunity_id, "extra_solution_ids": _solution_ids(db, extra_solution_ids),
                                             "group_name": group_name, "group_customer_ids": _id_list(group_customer_ids), "bm_id": bm_id.strip(), "material_ids": _id_list(material_ids),
                                             "business_types": shown_types, "feasibility_done_on": feasibility_done_on})
    if bt.present and (bt_problem := bts.codes_problem(bt.codes)):
        return _detail_page(request, db, proposal, user, status_code=400, target_error=bt_problem,
                            target_form={"request_memo": request_memo, "opportunity_id": opportunity_id, "extra_solution_ids": _solution_ids(db, extra_solution_ids),
                                         "group_name": group_name, "group_customer_ids": _id_list(group_customer_ids), "bm_id": bm_id.strip(), "material_ids": _id_list(material_ids), "business_types": shown_types})
    if group:
        # 여러 고객 제안: 그룹 이름(필수)·붙인 고객·신규 사업. 영업기회는 칸이 와도 무시한다 (이 제안은 한 고객의 영업기회에 묶이지 않는다)
        name, problem = _group_name_problem(group_name)
        customers, bad_customer = _group_customers(db, group_customer_ids)
        bm, bad_bm = _group_bm(db, bm_id)
        problem = problem or (GROUP_CUSTOMER_INVALID if bad_customer else None) or (GROUP_BM_INVALID if bad_bm else None)
        if problem:
            db.rollback()
            return _detail_page(request, db, proposal, user, status_code=400, target_error=problem,
                                target_form={"request_memo": request_memo, "opportunity_id": "", "extra_solution_ids": _solution_ids(db, extra_solution_ids),
                                             "group_name": group_name, "group_customer_ids": _id_list(group_customer_ids), "bm_id": bm_id.strip(), "material_ids": _id_list(material_ids),
                                             "business_types": shown_types})
        proposal.group_name = name
        proposal.group_customers = customers
        proposal.bm_id = bm.id if bm else None
    elif "opportunity_id" in fields:  # 칸이 오지 않으면 그대로 둔다. 비어 오면 비운다. 그 고객의 영업기회여야 한다
        if opportunity_id.strip():
            oid = _parse_id(opportunity_id)
            opportunity = db.get(Opportunity, oid) if oid is not None else None
            if opportunity is not None and opportunity.id == proposal.opportunity_id:
                pass  # 이미 이어진 영업기회는 그대로 (그 사이 담당이 다른 팀으로 옮겨 보이지 않아도)
            elif not visibility.sees(db, user, opportunity) or opportunity.customer_id != proposal.customer_id:  # 다른 팀 영업기회는 이을 수 없다 (2026-12-15 검토)
                raise HTTPException(status_code=400, detail=OPPORTUNITY_MISMATCH)
            else:
                proposal.opportunity_id = opportunity.id
        elif proposal.opportunity is None or visibility.sees(db, user, proposal.opportunity):
            proposal.opportunity_id = None  # 비어 오면 비운다. 볼 수 없는 영업기회는 폼에 나오지 않으므로 비어 와도 그대로 둔다 (relink 와 같은 규칙)
    ids = _solution_ids(db, extra_solution_ids)
    # 폼에는 보류 단계 솔루션만 나온다. 그 사이 보류에서 풀린 솔루션의 기존 선택은 그대로 둔다.
    for sid in proposal.extra_solution_ids or []:
        solution = db.get(Solution, sid)
        if solution is not None and (solution.stage != ontology.STAGE_HOLD or candidates.is_candidate(solution)) and sid not in ids:  # 리서치 자료도 폼에 나오지 않으므로 그대로
            ids.append(sid)
    proposal.request_memo = request_memo.strip()
    proposal.extra_solution_ids = ids
    if bt.present:  # 칸이 오지 않으면 그대로 둔다. 이미 만든 방향·구성안은 건드리지 않는다 (다음 방향 만들기·대화·구성안부터 새 사업방식이 쓰인다)
        proposal.business_types = ",".join(ontology.clean_business_types(bt.codes))
    dated = feasibility and done_on is not None and done_on != proposal.feasibility_done_on
    if feasibility:
        proposal.feasibility_done_on = done_on
    if "materials_shown" in fields:  # 고르는 칸이 온 폼만 (없으면 붙인 자료를 그대로 둔다)
        materials.set_attached(db, "proposal", proposal.id, _id_list(material_ids), user)
    db.commit()
    if group:
        resync_objects(db, mirror, [*before, *proposal.group_customers, proposal.bm])
    elif proposal.opportunity_id != linked_before:
        resync_objects(db, mirror, [db.get(Opportunity, i) for i in (linked_before, proposal.opportunity_id) if i is not None])
    from app import goals

    counted = goals.proposal_counts(done_on) if dated else None  # 날짜를 새로 적었으면 목표 실적에 들어갔는지도 말한다
    return notices.redirect(f"/proposals/{proposal.id}", "target_saved" if counted is None else f"feasibility_counted.{done_on.year}" if counted else f"feasibility_late.{done_on.year}")


@router.post("/{proposal_id}/delete")
def delete(
    proposal_id: int, request: Request,
    user: User = Depends(require_user), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror),
):
    proposal = get_deletable_or_404(db, Proposal, proposal_id, user)
    pid = proposal.id
    linked = [*proposal.group_customers, proposal.bm] if is_group(proposal) else [proposal.opportunity]
    db.delete(proposal)
    db.commit()
    resync_objects(db, mirror, linked)
    shutil.rmtree(request.app.state.settings.decks_dir / str(pid), ignore_errors=True)
    return notices.redirect("/proposals", "deleted")
