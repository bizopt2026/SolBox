"""계약 기록 화면 (2026-12-21, BD팀 설계 초안). 규칙은 `app/contracts.py`, 이 파일은 부르기만 한다.

- 목록 `/contracts`(상태 구분 탭·검색·정렬·`?customer_id=`·`?partner_id=`·`?opportunity_id=`·`?project_id=` 걸러 보기), 만들기·고치기·지우기.
- 만들기 `/contracts/new?opportunity_id=|project_id=|customer_id=|partner_id=`: 있는 기록이고 볼 수 있을 때만 미리 채운다 (수주한 영업기회의 "계약 기록 초안").
- 상세의 작은 폼: 계약서 판 더하기, 판마다 검토 의견 저장(검토 이력이 저절로 쌓임), 요청 자료, 첨부. 모두 계약 기록의 고침 표시를 쓴다.
- 팀 공유 기록이다 (`visibility.SCOPED`): 같은 팀끼리만 본다. 지식 사본(`knowledge/`)은 만들지 않는다 (계약 내용은 보안팀 검토 전이라 AI가 읽는 폴더에 넣지 않는다).
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app import contracts as ct, guards, notices, ontology, relations, ui, visibility
from app.db import get_db
from app.guards import Once, Rev, form_once, rev_form
from app.idparse import parse_id
from app.main import render
from app.models import Contract, Customer, Opportunity, Partner, Project, User
from app.routers._common import get_deletable_or_404, get_or_404, list_filter, paginate, row_info, sort_rows
from app.security import can_delete, require_user

router = APIRouter(prefix="/contracts")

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


def _form_page(request: Request, db: Session, user: User, form: dict, contract: Contract | None = None, error=None, conflict=None):
    return render(request, "contracts/form.html", status_code=409 if conflict else 400 if error else 200,
                  form=form, contract=contract, error=error, conflict=conflict, **_picks(db, user))


async def _read_form(request: Request) -> dict:
    data = await request.form()
    raw = {f: str(data.get(f) or "") for f in ct.FORM_FIELDS}
    raw["opportunity_ids"] = [i for i in (parse_id(x) for x in data.getlist("opportunity_ids")) if i is not None]
    raw["project_ids"] = [i for i in (parse_id(x) for x in data.getlist("project_ids")) if i is not None]
    raw["party_kinds"] = [str(x) for x in data.getlist("xp_party")]
    raw["party_roles"] = [str(x) for x in data.getlist("xp_role")]
    raw["parties"] = [{"value": k, "role": r} for k, r in zip(raw["party_kinds"], raw["party_roles"])]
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
                  counterparty=ct.counterparty, amount_text=ct.amount_text)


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
    return _form_page(request, db, user, form)


@router.post("")
async def create(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db), once: Once = Depends(form_once)):
    raw = await _read_form(request)
    values, error = ct.parse_form(db, raw)
    if error:
        return _form_page(request, db, user, raw, error=error)
    c = Contract(created_by_id=user.id)
    db.add(c)
    ct.apply_values(c, values, user)
    c.extra_parties = ct.parse_parties(db, raw["party_kinds"], raw["party_roles"])
    _links(db, user, c, raw)
    db.commit()
    return once.done(notices.redirect(f"/contracts/{c.id}", "created"))


# ---- 상세 ----

def _detail_page(request: Request, db: Session, user: User, c: Contract, status_code: int = 200, form: dict | None = None):
    names = {u.id: (u.name or u.username) for u in db.scalars(select(User))}
    children = list(db.scalars(select(Contract).where(Contract.parent_id == c.id).order_by(Contract.id)))
    return render(
        request, "contracts/detail.html", status_code=status_code, contract=c, counterparty=ct.counterparty(c),
        versions=ct.versions(c), waiting=ct.waiting_days(c), alerts=ct.alerts(c), amount=ct.amount_text(c), user_names=names,
        children=visibility.visible_rows(db, user, children), parties=[{**p, "name": ct.party_name(db, p.get("kind"), p.get("ref")) or p.get("name", "")} for p in c.extra_parties or []],
        review_summary=ct.review_summary, iso_day=ct.iso_day, form=form or {}, **relations.page_related(db, c, user),
        can_delete=can_delete(user, c), meta=ui.stamp_info(db, c),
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
    values, error = ct.parse_form(db, raw, c)
    if conflict := guards.check_rev(c, rev):
        return _form_page(request, db, user, raw, c, conflict=conflict)
    if error:
        return _form_page(request, db, user, raw, c, error=error)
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

def _locked(request: Request, db: Session, user: User, c: Contract, rev: Rev, which: str, values):
    if conflict := guards.check_rev(c, rev):
        return _detail_page(request, db, user, c, 409, {"which": which, "conflict": conflict, "values": values})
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
        return _detail_page(request, db, user, c, 400, {"which": "version", "error": "판 이름을 적어 주세요 (예: 26.10.22안).", "values": values})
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
    if page := _locked(request, db, user, c, rev, f"reviews-{version_id}", rows):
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
        if page := _locked(request, db, user, c, rev, kind, rows):
            return page
        field = "requests" if kind == "rq" else "attachments"
        setattr(c, field, ct.match_rows(list(getattr(c, field) or []), ids, rows))
        db.commit()
        return notices.redirect(f"/contracts/{c.id}#{field}", "saved")
    post.__name__ = f"save_{kind}"
    return post


router.add_api_route("/{contract_id}/requests", _rows_post("rq"), methods=["POST"])
router.add_api_route("/{contract_id}/attachments", _rows_post("at"), methods=["POST"])
