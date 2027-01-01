"""계약 기록 화면 (2026-12-21, BD팀 설계 초안). 규칙은 `app/contracts.py`, 이 파일은 부르기만 한다.

- 목록 `/contracts`(상태 구분 탭·검색·정렬·`?customer_id=`·`?partner_id=`·`?opportunity_id=`·`?project_id=` 걸러 보기), 만들기·고치기·지우기.
- 만들기 `/contracts/new?opportunity_id=|project_id=|customer_id=|partner_id=`: 있는 기록이고 볼 수 있을 때만 미리 채운다 ("직접 입력").
- 계약서 올리기 `/contracts/upload?opportunity_id=` → AI 작업 → 확인 화면 `/contracts/draft/{작업}`(만들기 폼에 채운 값·못 찾은 칸 표시·요약 확인 창)
  → `POST /contracts`(숨은 칸 `draft_job`). 규칙은 `app/contract_upload.py`.
- 상세의 작은 폼: 계약서 판 더하기, 판마다 검토 의견 저장(검토 이력이 저절로 쌓임), 요청 자료, 첨부. 모두 계약 기록의 고침 표시를 쓴다.
- 팀 공유 기록이다 (`visibility.SCOPED`): 같은 팀끼리만 본다. 지식 사본(`knowledge/`)은 만들지 않는다 (계약 내용은 보안팀 검토 전이라 AI가 읽는 폴더에 넣지 않는다).
"""
from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app import contract_upload as cu, contracts as ct, guards, new_customer, next_step, notices, ontology, record_sources, relations, ui, visibility
from app.ai.gate import require_ai_on
from app.ai.queue import enqueue, queue_position
from app.db import get_db
from app.guards import Once, Rev, form_once, rev_form
from app.idparse import parse_id
from app.knowledge import KnowledgeMirror, get_mirror
from app.main import render
from app.models import AIJob, Contract, Customer, Opportunity, Partner, Project, User
from app.redraw import redraws
from app.routers._common import get_deletable_or_404, get_or_404, list_filter, paginate, row_info, sort_rows
from app.security import can_delete, require_user

router = APIRouter(prefix="/contracts")
CUSTOMER_PARTY = "customer:"  # 상대방 칸에서 고객을 뜻하는 값의 앞붙임 (`contracts.party_value`)

STATUS_TABS = (("open", "진행 중"), ("active", "체결·유효"), ("closed", "끝남·보류"))


def _status_group(status: str) -> str:
    for code, members in ontology.CONTRACT_STATUS_GROUPS.items():
        if status in members:
            return code
    return "open"


def _picks(db: Session, user: User):
    """폼의 고르기 목록: 상대방, 볼 수 있는 영업기회·프로젝트, 원 계약, 담당(사용 중인 사람)."""
    opps = list(db.scalars(select(Opportunity).options(selectinload(Opportunity.customer)).order_by(Opportunity.name, Opportunity.id)))
    projects = list(db.scalars(select(Project).options(selectinload(Project.customer)).order_by(Project.name, Project.id)))
    return {
        "party_choices": ct.party_choices(db),
        "opportunity_options": [{"id": o.id, "name": f"{o.name} · {o.customer.name}"} for o in visibility.visible_rows(db, user, opps)],
        "project_options": [{"id": p.id, "name": f"{p.name} · {p.customer.name}"} for p in visibility.visible_rows(db, user, projects)],
        "parent_choices": [("", "없음")] + [(c.id, c.name) for c in visibility.visible_rows(db, user, db.scalars(select(Contract).order_by(Contract.name, Contract.id)))],
        "owner_choices": [("", "선택 안 함")] + [(u.id, u.name or u.username) for u in db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.name, User.id))],
    }


@redraws
def _form_page(request: Request, db: Session, user: User, form: dict, contract: Contract | None = None, error=None, conflict=None, draft=None):
    picks = _picks(db, user)
    owner = db.get(User, contract.owner_user_id) if contract is not None and contract.owner_user_id is not None else None
    if owner is not None and not owner.is_active:  # 사용 중지된 담당도 고를 것에 남긴다: 다른 칸만 고쳐 저장해도 담당이 지워지지 않는다
        picks["owner_choices"].append((owner.id, f"{owner.name or owner.username} (사용 중지)"))
    return render(request, "contracts/form.html", status_code=409 if conflict else 400 if error else 200,
                  form=form, contract=contract, error=error, conflict=conflict, draft=draft, **picks)


async def _read_form(request: Request) -> dict:
    data = await request.form()
    raw = {f: str(data.get(f) or "") for f in ct.FORM_FIELDS}
    raw["opportunity_ids"] = [i for i in (parse_id(x) for x in data.getlist("opportunity_ids")) if i is not None]
    raw["project_ids"] = [i for i in (parse_id(x) for x in data.getlist("project_ids")) if i is not None]
    raw["party_kinds"] = [str(x) for x in data.getlist("xp_party")]
    raw["party_roles"] = [str(x) for x in data.getlist("xp_role")]
    raw["parties"] = [{"value": k, "role": r} for k, r in zip(raw["party_kinds"], raw["party_roles"])]
    raw["draft_job"] = str(data.get("draft_job") or "")
    raw[record_sources.FIELD] = str(data.get(record_sources.FIELD) or "")
    raw["typed"] = new_customer.Typed(str(data.get("new_customer") or ""), str(data.get("new_customer_seen") or ""))
    return raw


def _links(db: Session, user: User, c: Contract, raw: dict) -> None:
    """영업기회·프로젝트 연결을 폼대로 바꾼다 (볼 수 없는 연결은 남기고, 볼 수 없는 번호는 잇지 않는다: `visibility.relink`)."""
    opps = [o for o in (db.get(Opportunity, i) for i in raw["opportunity_ids"]) if o is not None]
    projects = [p for p in (db.get(Project, i) for i in raw["project_ids"]) if p is not None]
    c.opportunities = visibility.relink(db, user, list(c.opportunities), opps)
    c.projects = visibility.relink(db, user, list(c.projects), projects)


# ---- 목록 ----

@router.get("")
def list_contracts(request: Request, q: str = "", tab: str = "", page: str = "1", user: User = Depends(require_user), db: Session = Depends(get_db)):
    stmt = select(Contract).options(selectinload(Contract.customer), selectinload(Contract.partner)).order_by(Contract.updated_at.desc(), Contract.id.desc())
    q = q.strip()
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.outerjoin(Contract.customer).outerjoin(Contract.partner).where(
            or_(Contract.name.like(like, escape="\\"), Customer.name.like(like, escape="\\"), Partner.name.like(like, escape="\\")))
    rows, flt = list_filter(db, request, "contract", sort_rows(request, "contract", list(db.scalars(stmt))))
    counts = {code: sum(1 for c in rows if _status_group(c.status) == code) for code, _ in STATUS_TABS}
    tab = tab if tab in dict(STATUS_TABS) else ""
    shown = [c for c in rows if not tab or _status_group(c.status) == tab]
    pg = paginate(shown, page)
    tabs = ui.seg_tabs(request, "tab", list(STATUS_TABS), counts, tab, len(rows))
    return render(request, "contracts/list.html", pg=pg, q=q, flt=flt, tabs=tabs, info=row_info(db, "contract", pg.items),
                  counterparty=ct.counterparty, amount_text=ct.amount_text, status_note=ct.status_note)


# ---- 만들기 ----

@router.get("/new")
def new_form(request: Request, opportunity_id: str = "", project_id: str = "", customer_id: str = "", partner_id: str = "",
             user: User = Depends(require_user), db: Session = Depends(get_db)):
    opp = db.get(Opportunity, n) if (n := parse_id(opportunity_id)) is not None else None
    project = db.get(Project, n) if (n := parse_id(project_id)) is not None else None
    opp = opp if visibility.sees(db, user, opp) else None
    project = project if visibility.sees(db, user, project) else None
    form = ct.prefill(db, opp, project)
    if opp is None and project is None:
        if (n := parse_id(customer_id)) is not None and db.get(Customer, n) is not None:
            form["party"] = ct.party_value("customer", n)
        elif (n := parse_id(partner_id)) is not None and db.get(Partner, n) is not None:
            form["party"] = ct.party_value("partner", n)
    return _form_page(request, db, user, {**form, "new_customer": new_customer.Draft(form.get("party") or "", prefix=CUSTOMER_PARTY),
                                                 record_sources.FIELD: record_sources.start(db, user, request.query_params)})


@router.post("")
async def create(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db), once: Once = Depends(form_once),
                 mirror: KnowledgeMirror = Depends(get_mirror)):
    raw = await _read_form(request)
    job = _usable_draft(db, user, parse_id(raw["draft_job"]))
    nc = new_customer.read(db, raw["party"], raw["typed"].name, raw["typed"].seen, "party", CUSTOMER_PARTY)
    values, error = ct.parse_form(db, raw, new_party=nc.wanted, user=user)
    error, customer = nc.error or error, None
    if not error and nc.wanted:
        customer, error = nc.make(db, user, "party")
    if error:
        db.rollback()
        return _form_page(request, db, user, {**raw, "party": nc.pick, "new_customer": nc}, error=error, draft=_draft_ctx(db, job) if job is not None else None)
    if customer is not None:
        values["customer_id"] = customer.id
    c = Contract(created_by_id=user.id)
    kept = {"opportunity": raw["opportunity_ids"], "project": raw["project_ids"], "customer": [values.get("customer_id")], "partner": [values.get("partner_id")]}
    c.source_type, c.source_id = record_sources.read(db, user, raw[record_sources.FIELD], kept).values()
    if job is not None and c.source_type == record_sources.MANUAL:
        c.source_type = record_sources.UPLOAD
    db.add(c)
    ct.apply_values(c, values, user)
    c.extra_parties = ct.parse_parties(db, raw["party_kinds"], raw["party_roles"])
    _links(db, user, c, raw)
    if job is not None:  # 계약서 올리기의 확인 화면에서 저장: 파일 이름만 남기고 작업 결과(뽑은 값)는 지운다
        c.source_file = cu.clean_file_name(str((job.input or {}).get("file_name") or ""))
        db.flush()
        cu.consume(job, c.id)
    db.commit()
    if customer is not None:
        mirror.sync(customer)
    return once.done(notices.redirect(f"/contracts/{c.id}", "created.contract"))


# ---- 계약서 올리기 (2026-12-21): 올림 → AI 작업 → 확인 화면 → 저장 ----

def _upload_opportunity(db: Session, user: User, raw_id: str) -> Opportunity | None:
    opp = db.get(Opportunity, n) if (n := parse_id(raw_id)) is not None else None
    return opp if opp is not None and visibility.sees(db, user, opp) else None


@redraws
def _upload_page(request: Request, opp: Opportunity | None, error: str | None = None):
    return render(request, "contracts/upload.html", status_code=400 if error else 200, opp=opp, error=error, exts=cu.EXTS,
                  max_mb=request.app.state.settings.max_upload_mb)


@router.get("/upload")
def upload_form(request: Request, opportunity_id: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)):
    return _upload_page(request, _upload_opportunity(db, user, opportunity_id))


@router.post("/upload", dependencies=[Depends(require_ai_on)])
def upload(request: Request, file: UploadFile | None = None, opportunity_id: str = Form(""), user: User = Depends(require_user),
           db: Session = Depends(get_db), once: Once = Depends(form_once)):
    opp = _upload_opportunity(db, user, opportunity_id)
    settings = request.app.state.settings
    try:
        read = cu.read_upload(settings, file if hasattr(file, "filename") else None)
    except cu.UploadProblem as e:
        return _upload_page(request, opp, e.message)
    try:
        job = enqueue(db, cu.KIND, cu.job_input(read, opp), user.id)
    except BaseException:
        cu.discard_input(settings, read)  # 작업을 넣지 못했으면 읽어 둔 글·파일을 남기지 않는다
        raise
    return once.done(RedirectResponse(f"/contracts/draft/{job.id}", status_code=303))


def _draft_job(db: Session, user: User, job_id: int) -> AIJob:
    job = db.get(AIJob, job_id)
    if job is None or job.kind != cu.KIND or job.requester_id != user.id:  # 본인이 올린 계약서만 (다른 사람에게는 없는 작업)
        raise HTTPException(status_code=404, detail="작업을 찾을 수 없어요.")
    return job


def _usable_draft(db: Session, user: User, job_id: int | None) -> AIJob | None:
    """저장에 쓸 수 있는 확인 화면의 작업: 본인이 올린 끝난 작업이고 아직 저장에 쓰지 않은 것. 아니면 None (보통의 만들기로 저장)."""
    job = db.get(AIJob, job_id) if job_id is not None else None
    if job is None or job.kind != cu.KIND or job.requester_id != user.id or job.status != "done" or cu.result_of(job) is None:
        return None
    return job


def _draft_opportunity(db: Session, user: User, job: AIJob) -> Opportunity | None:
    oid = (job.input or {}).get("opportunity_id")
    opp = db.get(Opportunity, oid) if isinstance(oid, int) else None
    return opp if opp is not None and visibility.sees(db, user, opp) else None


def _draft_ctx(db: Session, job: AIJob, opp: Opportunity | None = None) -> dict:
    data = cu.result_of(job) or {"values": {}, "missing": list(cu.BASIC_FIELDS)}
    _form, marks, lines = cu.draft_form(db, data, opp)
    inp = job.input or {}
    return {"job": job, "marks": marks, "lines": lines, "file_name": str(inp.get("file_name") or ""), "cut": bool(inp.get("cut")),
            "found": len(cu.BASIC_FIELDS) - len(data.get("missing") or []), "total": len(cu.BASIC_FIELDS),
            "notes": len([x for x in (data.get("values") or {}).get("special_notes", "").splitlines() if x.strip()])}


@router.get("/draft/{job_id}")
def draft_page(job_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    job = _draft_job(db, user, job_id)
    if (saved := cu.saved_contract_id(job)) is not None:
        return RedirectResponse(f"/contracts/{saved}", status_code=303)
    inp = job.input or {}
    opp = _draft_opportunity(db, user, job)
    data = cu.result_of(job) if job.status == "done" else None
    if data is None:  # 진행 중·실패 (또는 모양이 틀린 결과)
        return render(request, "contracts/draft.html", job=job, opp=opp, file_name=str(inp.get("file_name") or ""),
                      position=queue_position(db, job), next=f"/contracts/draft/{job.id}")
    form, _marks, _lines = cu.draft_form(db, data, opp)
    orderer = form.pop("new_party_name", "")
    form["new_customer"] = new_customer.offer(db, orderer, CUSTOMER_PARTY, choose=False) if orderer else new_customer.Draft(form.get("party") or "", prefix=CUSTOMER_PARTY)
    form[record_sources.FIELD] = record_sources.start(db, user, {"opportunity_id": opp.id if opp is not None else ""})
    return _form_page(request, db, user, form, draft=_draft_ctx(db, job, opp))


# ---- 상세 ----

@redraws
def _detail_page(request: Request, db: Session, user: User, c: Contract, status_code: int = 200, form: dict | None = None):
    names = {u.id: (u.name or u.username) for u in db.scalars(select(User))}
    children = list(db.scalars(select(Contract).where(Contract.parent_id == c.id).order_by(Contract.id)))
    return render(
        request, "contracts/detail.html", status_code=status_code, contract=c, counterparty=ct.counterparty(c),
        versions=ct.versions(c), waiting=ct.waiting_days(c), alerts=ct.alerts(c), amount=ct.amount_text(c), user_names=names,
        children=visibility.visible_rows(db, user, children), parties=[{**p, "name": ct.party_name(db, p.get("kind"), p.get("ref")) or p.get("name", "")} for p in c.extra_parties or []],
        review_summary=ct.review_summary, iso_day=ct.iso_day, form=form or {}, **relations.page_related(db, c, user),
        can_delete=can_delete(user, c), meta=ui.stamp_info(db, c), source=record_sources.view(db, user, c), today=date.today(),
        ns=next_step.for_contracts(db, user, [c], date.today()).get(c.id), flow_steps=next_step.flow(db, user, c),
        ask=request.query_params.get("do", "") if request.method == "GET" else "",  # 띠의 버튼이 펴 달라는 입력 칸 (version · review)
    )


@router.get("/{contract_id}")
def detail(contract_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    return _detail_page(request, db, user, get_or_404(db, Contract, contract_id))


@router.get("/{contract_id}/edit")
def edit_form(contract_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    c = get_or_404(db, Contract, contract_id)
    return _form_page(request, db, user, ct.form_of(c), c)


@router.post("/{contract_id}")
async def update(contract_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db), rev: Rev = Depends(rev_form)):
    c = get_or_404(db, Contract, contract_id)
    raw = await _read_form(request)
    values, error = ct.parse_form(db, raw, c, user=user)
    if conflict := guards.check_rev(c, rev):
        return _form_page(request, db, user, raw, c, conflict=conflict)
    if error:
        return _form_page(request, db, user, raw, c, error=error)
    if values["parent_id"] is None and c.parent is not None and not visibility.sees(db, user, c.parent):
        values["parent_id"] = c.parent_id  # 고를 것에 없던(볼 수 없는) 원 계약은 이 사람이 비운 것이 아니다 (`_links` 와 같은 규칙)
    ct.apply_values(c, values, user)
    c.extra_parties = ct.parse_parties(db, raw["party_kinds"], raw["party_roles"])
    _links(db, user, c, raw)
    db.commit()
    return notices.redirect(f"/contracts/{c.id}", "saved")


@router.post("/{contract_id}/delete")
def delete(contract_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    c = get_deletable_or_404(db, Contract, contract_id, user)
    for child in db.scalars(select(Contract).where(Contract.parent_id == c.id)):  # 변경 계약은 남고 원 계약 칸만 비워진다
        child.parent_id = None
    c.opportunities, c.projects = [], []
    db.delete(c)
    db.commit()
    return notices.redirect("/contracts", "deleted")


# ---- 상세의 작은 폼 (계약 기록의 고침 표시를 쓴다) ----

def _locked(request: Request, db: Session, user: User, c: Contract, rev: Rev, which: str, values: dict):
    if conflict := guards.check_rev(c, rev):
        return _detail_page(request, db, user, c, 409, {"which": which, "conflict": conflict, "values": values})
    return None


def _locked_rows(request: Request, db: Session, user: User, c: Contract, rev: Rev, which: str, label: str, ids: list[str], rows: list[dict | None], stored: list[dict]):
    """줄 목록 폼의 충돌 검사: 쓴 줄을 번호와 함께 그대로 다시 그리고(저장하지 않은 내용이 사라지지 않게), 저장된 줄이 다르면 무엇이 저장돼 있는지 보인다."""
    typed = [{**row, "id": rid} for rid, row in zip(ids, rows) if row is not None]
    if conflict := guards.check_rev(c, rev, values={"rows": ct.rows_line(typed)}, stored={"rows": ct.rows_line(stored)}, labels={"rows": label}):
        return _detail_page(request, db, user, c, 409, {"which": which, "conflict": conflict, "rows": typed})
    return None


@router.post("/{contract_id}/versions")
async def add_version(contract_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db), rev: Rev = Depends(rev_form)):
    c = get_or_404(db, Contract, contract_id)
    data = await request.form()
    name, day, clauses = str(data.get("v_name") or "").strip(), str(data.get("v_received_on") or ""), str(data.get("v_clauses") or "").strip()
    values = {"v_name": name, "v_received_on": day, "v_clauses": clauses, "v_annex": bool(data.get("v_annex"))}
    if page := _locked(request, db, user, c, rev, "version", values):
        return page
    try:
        received = ct._day(day)
    except ValueError:
        return _detail_page(request, db, user, c, 400, {"which": "version", "error": ct.BAD_DATE, "values": values})
    if not name:
        return _detail_page(request, db, user, c, 400, {"which": "version", "error": "계약서 이름을 적어 주세요 (예: 26.10.22안).", "values": values})
    n = int(clauses) if clauses.isascii() and clauses.isdigit() and len(clauses) <= 5 else None
    ct.add_version(c, name, received, n, values["v_annex"])
    db.commit()
    return notices.redirect(f"/contracts/{c.id}#versions", "contract_version_added")


@router.post("/{contract_id}/versions/{version_id}/reviews")
async def save_reviews(contract_id: int, version_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db),
                       rev: Rev = Depends(rev_form)):
    c = get_or_404(db, Contract, contract_id)
    data = await request.form()
    cols = [[str(x) for x in data.getlist(k)] for k in ("rv_id", "rv_clause", "rv_summary", "rv_grade", "rv_ask")]
    n = max(len(x) for x in cols)
    cols = [x + [""] * (n - len(x)) for x in cols]
    rows = [ct.review_row(cl, su, gr, ask) for cl, su, gr, ask in zip(*cols[1:])]
    stored = next((v.get("reviews") or [] for v in c.versions or [] if v.get("id") == version_id), [])
    if page := _locked_rows(request, db, user, c, rev, f"reviews-{version_id}", "검토 의견", cols[0], rows, stored):
        return page
    if not ct.save_reviews(c, version_id, cols[0], rows, user):
        return notices.redirect(f"/contracts/{c.id}#versions", "contract_version_gone")
    db.commit()
    return notices.redirect(f"/contracts/{c.id}#v-{version_id}", "contract_reviews_saved")


def _rows_post(kind: str):
    async def post(contract_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db), rev: Rev = Depends(rev_form)):
        c = get_or_404(db, Contract, contract_id)
        data = await request.form()
        ids = [str(x) for x in data.getlist(f"{kind}_id")]
        if kind == "rq":
            items = [str(x) for x in data.getlist("rq_item")]
            got = set(str(x) for x in data.getlist("rq_received"))
            rows = [ct.request_row(item, str(i) in got) for i, item in enumerate(items)]
        else:
            labels, urls, notes_ = ([str(x) for x in data.getlist(f"at_{k}")] for k in ("label", "url", "note"))
            n = max(len(labels), len(urls), len(notes_))
            pad = lambda xs: xs + [""] * (n - len(xs))  # noqa: E731
            rows = [ct.attachment_row(a, b, d) for a, b, d in zip(pad(labels), pad(urls), pad(notes_))]
        ids = ids + [""] * (len(rows) - len(ids))
        field = "requests" if kind == "rq" else "attachments"
        if page := _locked_rows(request, db, user, c, rev, kind, ontology.prop("contract", field), ids, rows, list(getattr(c, field) or [])):
            return page
        setattr(c, field, ct.match_rows(list(getattr(c, field) or []), ids, rows))
        db.commit()
        return notices.redirect(f"/contracts/{c.id}#{field}", "saved")
    post.__name__ = f"save_{kind}"
    return post


router.add_api_route("/{contract_id}/requests", _rows_post("rq"), methods=["POST"])
router.add_api_route("/{contract_id}/attachments", _rows_post("at"), methods=["POST"])
