"""프로젝트 화면 (옛 "기존 사업"). 옛 주소 /businesses 는 /projects 로 영구 이동한다."""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session, selectinload

from app.idparse import parse_id
from app import money, new_customer, next_step, ontology, opportunities as opps, record_sources, relations, ui
from app import guards, notices
from app.db import get_db
from app.guards import Once, Rev, form_once, rev_form
from app.knowledge import KnowledgeMirror, get_mirror
from app.main import render
from app.models import BM, Activity, Customer, Project, User
from app.redraw import redraws
from app.routers._common import (
    list_filter,
    activities_linked_to, get_deletable_or_404, get_or_404, name_error, newest_first, duplicate_warning, submitted_fields,
    resync_activities, resync_objects, resync_related, row_info, search_by_name, paginate, sort_rows,
)
from app.security import can_delete, require_user

router = APIRouter(prefix="/projects")
FIELDS = ("name", "customer_id", "description", "period", "status", "memo", "bm_id")
CUSTOMER_REQUIRED = ui.FieldError("고객을 선택해 주세요.", "customer_id")


BAD_STATUS = ui.FieldError("알 수 없는 상태예요. 목록에서 골라 주세요.", "status")


def status_options(current: str | None = None) -> list[tuple[str, str]]:
    """상태 선택 칸의 항목: "선택 안 함" + 정해진 목록(`ontology.PROJECT_STATUSES`). 지금 값이 목록에 없는 옛 글이면 그 글을 "(이전 입력)" 항목으로 더한다."""
    options = [("", "선택 안 함"), *ontology.PROJECT_STATUSES.items()]
    if current and current not in ontology.PROJECT_STATUSES:
        options.append((current, ontology.project_status_text(current)))
    return options


@redraws
def _form_page(
    request: Request, db: Session, form: dict, project: Project | None = None, error: str | None = None, conflict=None, duplicate=None
):  # 옛 글 항목은 이 기록에 저장돼 있는 값이 목록 밖일 때만 (폼의 값이 아니라 기록의 값: 틀린 값을 보냈다고 항목이 생기지 않는다)
    return render(
        request, "projects/form.html", status_code=409 if conflict else 400 if error else 200,
        form=form, project=project, customers=search_by_name(db, Customer), bms=search_by_name(db, BM), error=error, conflict=conflict, duplicate=duplicate,
        status_options=status_options(project.status if project is not None else None),
    )


def _parse(
    name, customer_id, description, period, status, memo, db: Session, bm_id: str | None = None, current_status: str | None = None, new: bool = False
) -> tuple[dict, str | None]:
    """폼 값을 다듬고 오류 문구를 돌려준다. `customer_id` 는 존재하는 고객이어야 하고 (`new`: 저장할 때 함께 만들 고객이라 아직 비어 있다) `bm_id` 는 있으면 등록된 BM 이어야 한다
    (칸이 아예 오지 않으면(None) BM 은 그대로 둔다). 상태는 비었거나 정해진 목록의 값이어야 한다. 단, 고치는 기록의 지금 값(목록 밖의 옛 글)은 그대로 다시 받는다."""
    values = dict(
        name=name.strip(), customer_id=customer_id.strip(), description=description.strip(),
        period=period.strip(), status=status, memo=memo.strip(),
    )
    keep_legacy = bool(current_status) and status == current_status and current_status not in ontology.PROJECT_STATUSES  # 옛 글은 한 글자도 고치지 않는다
    if not keep_legacy:
        values["status"] = status.strip()
    if error := name_error(name):
        return values, error
    if not keep_legacy and values["status"] and values["status"] not in ontology.PROJECT_STATUSES:
        return values, BAD_STATUS
    cid = parse_id(values["customer_id"])
    if not new and (cid is None or db.get(Customer, cid) is None):
        return values, new_customer.missing(db, CUSTOMER_REQUIRED)
    values["customer_id"] = None if new else cid
    if bm_id is not None:
        values["bm_id"] = bm_id.strip()
        if values["bm_id"]:
            if (bid := parse_id(values["bm_id"])) is None or db.get(BM, bid) is None:
                return values, opps.BAD_BM
            values["bm_id"] = bid
        else:
            values["bm_id"] = None
    return values, None


@router.get("")
def list_projects(
    request: Request, q: str = "", page: str = "1",
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    projects = search_by_name(db, Project, q, Customer.name, joins=(Project.customer,), loaders=(selectinload(Project.customer),))
    projects, flt = list_filter(db, request, "project", sort_rows(request, "project", projects, db=db))
    pg = paginate(projects, page)
    return render(request, "projects/list.html", today=date.today(), pg=pg, q=q.strip(), flt=flt, info=row_info(db, "project", pg.items))


@router.get("/new")
def new_form(
    request: Request, customer_id: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)
):
    cid = parse_id(customer_id)
    pre = str(cid) if cid is not None and db.get(Customer, cid) is not None else ""
    return _form_page(request, db, {**{f: "" for f in FIELDS}, "customer_id": pre, "new_customer": new_customer.Draft(pre), record_sources.FIELD: record_sources.start(db, user, request.query_params)})


@router.post("")
def create(
    request: Request,
    name: str = Form(""), customer_id: str = Form(""), description: str = Form(""),
    period: str = Form(""), status: str = Form(""), memo: str = Form(""), bm_id: str = Form(""), confirm_dup: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror), fields: frozenset = Depends(submitted_fields), once: Once = Depends(form_once),
    typed: new_customer.Typed = Depends(new_customer.typed), from_source: str = Form(""),
):
    nc = new_customer.read(db, customer_id, typed.name, typed.seen, button="프로젝트 만들기")
    values, error = _parse(name, customer_id, description, period, status, memo, db, bm_id if "bm_id" in fields else None, new=nc.wanted)
    form = {**{f: "" for f in FIELDS}, **values, "customer_id": nc.pick, "new_customer": nc, record_sources.FIELD: from_source}
    if nc.error or error:
        return _form_page(request, db, form, error=nc.error or error)
    if dup := duplicate_warning(db, Project, name, confirm_dup):
        return _form_page(request, db, form, duplicate=dup)
    if nc.wanted:
        customer, problem = nc.make(db, user)
        if problem:
            db.rollback()
            return _form_page(request, db, form, error=problem)
        values["customer_id"] = customer.id
    project = Project(**values, **record_sources.read(db, user, from_source, {"customer": [values["customer_id"]]}), created_by_id=user.id)
    db.add(project)
    db.commit()
    db.refresh(project.customer)
    mirror.sync(project)
    mirror.sync(project.customer)  # 고객 사본의 프로젝트 목록
    resync_objects(db, mirror, [project.bm])  # BM 사본의 따르는 프로젝트 목록
    return once.done(notices.redirect(f"/projects/{project.id}", "created.project"))


@router.get("/{project_id}")
def detail(project_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    project = get_or_404(db, Project, project_id)
    ns, opp = next_step.for_projects(db, user, [project]).get(project.id), opps.opportunity_of_project(db, project)
    return render(
        request, "projects/detail.html", project=project, today=date.today(), money=money,
        **relations.without_strip_actions(relations.page_related(db, project, user), ns),
        opportunity=opp, win_tasks=[t for t in next_step.won_state(db, user, opp) if t.code != "project"] if opp is not None and opp.stage == ontology.OPPORTUNITY_STAGE_WON else [],  # 볼 수 없는 영업기회면 빈 목록
        can_delete=can_delete(user, project), meta=ui.stamp_info(db, project),
        ns=ns, source=record_sources.view(db, user, project),
    )


@router.get("/{project_id}/edit")
def edit_form(project_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    project = get_or_404(db, Project, project_id)
    return _form_page(request, db, {**{f: getattr(project, f) for f in FIELDS}, "bm_id": project.bm_id or ""}, project)


@router.post("/{project_id}")
def update(
    project_id: int, request: Request,
    name: str = Form(""), customer_id: str = Form(""), description: str = Form(""),
    period: str = Form(""), status: str = Form(""), memo: str = Form(""), bm_id: str = Form(""), confirm_dup: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror), fields: frozenset = Depends(submitted_fields), rev: Rev = Depends(rev_form),
):
    project = get_or_404(db, Project, project_id)
    values, error = _parse(name, customer_id, description, period, status, memo, db, bm_id if "bm_id" in fields else None, project.status)
    if conflict := guards.check_rev(project, rev, values=values):
        return _form_page(request, db, {**{f: getattr(project, f) for f in FIELDS}, **values}, project, conflict=conflict)
    if error is None:
        error = opps.project_customer_problem(db, project, values["customer_id"])
    if error:
        return _form_page(request, db, {**{f: getattr(project, f) for f in FIELDS}, **values}, project, error)
    if dup := duplicate_warning(db, Project, name, confirm_dup, exclude=project):
        return _form_page(request, db, {**{f: getattr(project, f) for f in FIELDS}, **values}, project, duplicate=dup)
    old_customer, old_bm = project.customer, project.bm
    for field, value in values.items():
        setattr(project, field, value)
    db.commit()
    db.refresh(project)
    mirror.sync(project)
    resync_related(db, mirror, project)  # 새 고객 사본의 프로젝트 목록과 활동 기록
    if old_customer.id != project.customer_id:  # 옛 고객 사본의 프로젝트 목록
        db.refresh(old_customer)
        mirror.sync(old_customer)
    resync_objects(db, mirror, [old_bm])  # 옛 BM 사본의 따르는 프로젝트 목록 (새 BM 은 resync_related 가 다시 쓴다)
    return notices.redirect(f"/projects/{project.id}", "saved")


@router.post("/{project_id}/delete")
def delete(
    project_id: int,
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror),
):
    project = get_deletable_or_404(db, Project, project_id, user)
    customer, bm = project.customer, project.bm
    activities = activities_linked_to(db, Activity.projects, project)
    freed = opps.release_project(db, project)  # 이어진 영업기회의 프로젝트 연결을 비운다 (영업기회는 남는다)
    mirror.remove(project)
    db.delete(project)  # 활동 기록과의 연결 행만 함께 지워진다
    db.commit()
    db.refresh(customer)
    mirror.sync(customer)
    resync_activities(db, mirror, activities)
    resync_objects(db, mirror, [*freed, bm])
    return notices.redirect("/projects", "deleted")


# ---- 옛 주소 (/businesses...) 는 새 주소로 영구 이동한다 (GET: 북마크·옛 링크용. POST: 업그레이드 때 열려 있던 옛 화면의 저장) ----
legacy_router = APIRouter()


@legacy_router.get("/businesses", include_in_schema=False)
@legacy_router.get("/businesses/{rest:path}", include_in_schema=False)
def legacy_redirect(request: Request, rest: str = ""):
    old, new = next(iter(ontology.LEGACY_URL_PREFIXES.items()))
    target = new + (f"/{rest}" if rest else "")
    if request.url.query:
        target += "?" + request.url.query
    return RedirectResponse(target, status_code=301)


@legacy_router.post("/businesses", include_in_schema=False)
@legacy_router.post("/businesses/{rest:path}", include_in_schema=False)
def legacy_post_redirect(request: Request, rest: str = ""):
    """업그레이드 때 열려 있던 옛 화면의 저장·삭제: 방식과 내용을 그대로 두고 새 주소로 보낸다 (307)."""
    old, new = next(iter(ontology.LEGACY_URL_PREFIXES.items()))
    target = new + (f"/{rest}" if rest else "")
    if request.url.query:
        target += "?" + request.url.query
    return RedirectResponse(target, status_code=307)
