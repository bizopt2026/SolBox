"""사업부 영업기회 화면: 가져오기·목록 (대시보드·상세는 뒤 과제에서 채운다). 걸러 보기는 `app/dept_opps.py` 의 `ListParams`·`list_query` 한 곳이다."""
from __future__ import annotations

import uuid
from pathlib import Path
from dataclasses import replace
from datetime import date
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app import dept_opps, money, notices, ontology, ui
from app.db import get_db
from app.guards import Once, form_once
from app.intake import clean_name, write_upload
from app.main import render
from app.models import DeptOpportunity, DeptOpportunityImport, Solution, User
from app.routers._common import PER_PAGE, Page
from app.security import require_admin, require_user

router = APIRouter(prefix="/dept-opportunities", dependencies=[Depends(require_user)])

NO_FILE = "엑셀 파일을 골라 주세요."
TOO_BIG = "파일이 너무 큽니다 (최대 {mb}MB)."
HISTORY_SHOWN = 10


def _today() -> date:
    from app.routers.home import today

    return today()


@router.get("")
def dashboard(request: Request):
    """대시보드는 뒤 과제: 그때까지 목록으로 보낸다 (가져오기 알림 같은 질의는 그대로 넘긴다)."""
    query = request.url.query
    return RedirectResponse("/dept-opportunities/list" + (f"?{query}" if query else ""), status_code=303)


# ---- 가져오기 ----
def _import_page(request: Request, db: Session, error: str | None = None, status_code: int = 200):
    imports = list(db.scalars(select(DeptOpportunityImport).order_by(DeptOpportunityImport.created_at.desc(), DeptOpportunityImport.id.desc()).limit(HISTORY_SHOWN)))
    ids = {i.created_by_id for i in imports if i.created_by_id}
    people = {u.id: (u.name or u.username) for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    return render(request, "dept_opps/import.html", status_code=status_code, error=error, imports=imports, people=people, today=_today(), ui=ui)


@router.get("/import")
def import_page(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return _import_page(request, db)


@router.post("/import")
def import_excel(
    request: Request, file: UploadFile | None = None,
    admin: User = Depends(require_admin), db: Session = Depends(get_db), once: Once = Depends(form_once),
):
    """엑셀을 읽어 확인 화면 없이 바로 저장한다. 틀린 파일이면 아무것도 저장하지 않고 폼을 다시 그린다 (표를 풀어 다시 낼 수 있다)."""
    settings = request.app.state.settings
    name = clean_name(file.filename or "") if file is not None else ""
    if not name:
        return _import_page(request, db, NO_FILE, 400)
    folder = settings.uploads_dir / "dept_opportunities"
    ext = Path(name).suffix.lower()  # openpyxl 은 파일 이름의 확장자로 형식을 가린다
    tmp = folder / f".incoming-{uuid.uuid4().hex}{ext if ext in ('.xlsx', '.xlsm') else '.xlsx'}"
    try:
        limit_mb = settings.max_upload_mb
        if write_upload(file, tmp, limit_mb * 1024 * 1024) is None:
            return _import_page(request, db, TOO_BIG.format(mb=limit_mb), 400)
        try:
            parsed = dept_opps.parse_workbook(tmp)
        except dept_opps.DeptImportError as e:
            return _import_page(request, db, e.message, 400)
        imp = dept_opps.apply_import(db, parsed, filename=name, user_id=admin.id)
        db.commit()
        try:  # 원본은 가져오기 번호를 붙여 둔다 (저장 실패가 이미 끝난 가져오기를 되돌리지는 않는다)
            tmp.replace(folder / f"{imp.id}_{name}")
        except OSError:
            pass
    finally:
        tmp.unlink(missing_ok=True)
    return once.done(notices.redirect("/dept-opportunities", "dept_import.done"))


# ---- 목록 ----
def _href(request: Request, **changes) -> str:
    """지금 조건에서 `changes` 만 바꾼 목록 주소 (값이 None 이면 그 조건을 뺀다, 쪽 번호·알림은 버린다)."""
    pairs = [(k, v) for k, v in request.query_params.multi_items() if k not in (*changes, "page", "notice", "nt", "fu_toggled")]
    pairs += [(k, v) for k, v in changes.items() if v is not None]
    return request.url.path + (f"?{urlencode(pairs)}" if pairs else "")


def _chip(request: Request, label: str, key: str, value: str, now: str) -> dict:
    on = now == value
    return {"label": label, "href": _href(request, **{key: None if on else value}), "on": on}


def _chip_groups(request: Request, params: dept_opps.ListParams, depts: list[str], cats: list[str]) -> list[dict]:
    flag = lambda label, key, on: {"label": label, "href": _href(request, **{key: None if on else "1"}), "on": on}  # noqa: E731
    groups = [
        {"label": "금액", "chips": [_chip(request, v, "amt", k, params.amt) for k, v in dept_opps.AMT_CHOICES.items()]},
        {"label": "검토", "chips": [_chip(request, v, "review", k, params.review) for k, v in ontology.DEPT_OPP_REVIEW.items()]},
        {"label": "예상수주", "chips": [_chip(request, "지남", "month", "late", params.month), _chip(request, "미정", "month", "none", params.month)]},
        {"label": "그 밖", "chips": [flag("AI 추천 있음", "ai", params.ai), flag("새로 생긴 건", "new", params.new), flag("엑셀에서 빠진 건", "gone", params.gone)]},
    ]
    if depts:
        groups.insert(0, {"label": "본부", "chips": [_chip(request, v, "dept", v, params.dept) for v in depts]})
    if cats:
        groups.insert(1 if depts else 0, {"label": "사업분류", "chips": [_chip(request, v, "category", v, params.category) for v in cats]})
    return groups


def _upsell(d: DeptOpportunity) -> dict:
    """업셀링 칸: 후보 있으면 "첫 후보 외 N", 없고 AI 추천이 있으면 "AI 추천 N", 아니면 검토 상태 이름."""
    if d.candidates:
        extra = len(d.candidates) - 1
        return {"text": d.candidates[0].solution.name + (f" 외 {extra}" if extra else ""), "tone": "ok"}
    if d.ai_suggestions:
        return {"text": f"AI 추천 {len(d.ai_suggestions)}", "tone": "brand"}
    return {"text": ontology.DEPT_OPP_REVIEW.get(d.review_status, ontology.DEPT_OPP_REVIEW[ontology.DEPT_OPP_REVIEW_DEFAULT]),
            "tone": ontology.CODE_TONES["dept_opp_review"].get(d.review_status, "violet")}


def _distinct_sorted(db: Session, kind: str, column) -> list[str]:
    values = [v for v in db.scalars(select(column).where(column != "", DeptOpportunity.active.is_(True)).distinct()) if v]
    return sorted(values, key=lambda v: ontology.dept_opp_order_key(kind, v))


@router.get("/list")
def list_page(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    params = dept_opps.ListParams.from_query(request.query_params)
    today = _today()
    stmt = dept_opps.list_query(db, params, today)
    grouped = request.query_params.get("view") == "group"
    load = selectinload(DeptOpportunity.candidates).selectinload(dept_opps.DeptOppSolution.solution)
    if grouped:  # 묶어 보기: 쪽 나누기 없이 한 번에 읽어 파이썬에서 묶는다
        rows = list(db.scalars(stmt.options(load)))
        total, number, pages = len(rows), 1, 1
        group_list = [
            {"g": g, "href": _href(request, category=g.category, view="group") if g.category else None}
            for g in dept_opps.group_rows(rows)
        ]
        shown = [d for x in group_list for d in x["g"].rows]
    else:
        total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
        try:
            number = int(request.query_params.get("page", "1"))
        except ValueError:
            number = 1
        pages = max(1, -(-total // PER_PAGE))
        number = number if 1 <= number <= pages else 1
        rows = list(db.scalars(stmt.options(load).limit(PER_PAGE).offset((number - 1) * PER_PAGE)))
        group_list, shown = [], rows
    pg = Page(items=rows if not grouped else shown, page=number, pages=pages, total=total, per_page=PER_PAGE)
    # 상태 탭의 건수: 다른 걸러 보기는 그대로, 상태 구분만 푼 목록 기준
    base = dept_opps.list_query(db, replace(params, bucket="all"), today, ordered=False).subquery()
    counts = dict(db.execute(select(base.c.status_bucket, func.count()).group_by(base.c.status_bucket)).all())
    counts["all"] = sum(counts.values())
    tabs = ui.seg_tabs(request, "bucket", [*ontology.DEPT_OPP_BUCKETS.items(), ("all", "전체")], counts, params.bucket, counts["all"], with_all=False)
    depts, cats = _distinct_sorted(db, "dept", DeptOpportunity.dept), _distinct_sorted(db, "category", DeptOpportunity.category)
    notes = []
    if params.solution_id is not None:
        sol = db.get(Solution, params.solution_id)
        notes.append({"label": f"후보 솔루션 '{sol.name}'" if sol else "후보 솔루션 (없는 항목)", "clear": _href(request, solution_id=None)})
    if params.month not in ("", "late", "none"):
        notes.append({"label": f"예상수주월 {params.month}", "clear": _href(request, month=None)})
    if params.theme:
        notes.append({"label": "업셀링 테마", "clear": _href(request, theme=None)})
    latest = dept_opps.latest_import(db)
    default = (params.bucket == "all") if params.gone else (params.bucket == "open")
    searching = not default or any((params.q, params.amt, params.review, params.ai, params.new, params.dept, params.category, params.month,
                                    params.solution_id is not None, params.theme, params.gone))
    groups = _chip_groups(request, params, depts, cats)
    return render(
        request, "dept_opps/list.html", pg=pg, params=params, tabs=tabs, chip_groups=groups, notes=notes,
        extra_on=sum(1 for g in groups for c in g["chips"] if c["on"]),
        upsell={d.id: _upsell(d) for d in shown}, grouped=grouped, group_list=group_list,
        view_links=[("표", _href(request, view=None), not grouped), ("사업분류로 묶기", _href(request, view="group"), grouped)],
        today=today, money=money, searching=searching, new_at=latest.created_at if latest else None,
    )


@router.get("/{dept_id}")
def detail(dept_id: int, request: Request, db: Session = Depends(get_db)):
    d = db.get(DeptOpportunity, dept_id)
    if d is None:
        raise HTTPException(404)
    return render(request, "dept_opps/detail_placeholder.html", d=d)
