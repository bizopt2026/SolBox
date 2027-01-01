"""본부 영업기회 화면: 대시보드·가져오기·목록·상세(수정·업셀링 후보·고객 잇기). 걸러 보기는 `app/dept_opps.py` 의 `ListParams`·`list_query` 한 곳이다."""
from __future__ import annotations

import logging
import uuid
from pathlib import Path
from dataclasses import replace
from datetime import date
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, selectinload

from app import candidates, dept_inbox, dept_opp_stats, dept_opps, guards, history, link_history, money, next_step_sources, notices, ontology, relations, ui
from app.ai import gate
from app.ai.gate import require_ai_on
from app.ai.queue import queue_position
from app.db import get_db
from app.guards import Once, Rev, form_once, rev_form
from app.idparse import parse_id
from app.intake import clean_name, write_upload
from app.main import render
from app.opportunity_sources import joined, made_from
from app.models import AIJob, Customer, DeptOppThemeRun, DeptOpportunity, DeptOpportunityImport, Solution, User
from app.redraw import redraws
from app.routers._common import PER_PAGE, Page
from app.security import require_admin, require_user

log = logging.getLogger(__name__)

router = APIRouter(prefix="/dept-opportunities", dependencies=[Depends(require_user)])
solution_router = APIRouter(dependencies=[Depends(require_user)])  # 솔루션 상세에서 들어오는 AI ② (솔루션 라우터는 건드리지 않는다)

NO_FILE = "엑셀 파일을 골라 주세요."
TOO_BIG = "파일이 너무 커요 (최대 {mb}MB)."
HISTORY_SHOWN = 10


def _today() -> date:
    from app.routers.home import today

    return today()


@router.get("")
def dashboard(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    """대시보드 (입구). 영업중·엑셀에 있는 건만 한 번 읽어 묶는다 (`app/dept_opp_stats.py`).
    `?imp=<가져오기 번호>` 는 그 가져오기의 브리핑을 보려는 값이다 (없는 번호면 마지막 가져오기)."""
    imp_id = parse_id(request.query_params.get("imp", ""))
    imp = (db.get(DeptOpportunityImport, imp_id) if imp_id is not None else None) or dept_opps.latest_import(db)
    job = db.get(AIJob, imp.briefing_job_id) if imp is not None and imp.briefing_job_id else None
    running = job is not None and job.status in ontology.JOB_ACTIVE
    return render(
        request, "dept_opps/dashboard.html", dash=dept_opp_stats.dashboard(db, _today(), joined(db, user, "dept_opportunity"), user), imp_id=imp_id, money=money,
        imp=imp, brief=dept_opps.briefing_view(db, imp) if imp is not None else None, brief_job=job, brief_running=running,
        position=queue_position(db, job) if running else 0, next=f"/dept-opportunities?imp={imp.id}" if imp is not None else "",
        can_watch=running and (user.role == "admin" or job.requester_id == user.id),
        held=dept_inbox.open_error(db) if user.role == "admin" else None,
    )


def _imp(db: Session, imp_id: int) -> DeptOpportunityImport:
    imp = db.get(DeptOpportunityImport, imp_id)
    if imp is None:
        raise HTTPException(404)
    return imp


# ---- AI ③ 가져오기 뒤 브리핑: 다시 만들기·"AI 추천으로 담기" ----
@router.post("/imports/{imp_id}/briefing", dependencies=[Depends(require_ai_on)])
def briefing_again(imp_id: int, db: Session = Depends(get_db), user: User = Depends(require_user)):
    """대시보드 카드의 "만들기"·"다시 만들기". 진행 중이면 새 작업을 넣지 않고, 재료가 없으면 알린다."""
    imp = _imp(db, imp_id)
    url = f"/dept-opportunities?imp={imp.id}"
    job = db.get(AIJob, imp.briefing_job_id) if imp.briefing_job_id else None
    if job is not None and job.status in ontology.JOB_ACTIVE:
        return notices.redirect(url, "busy")
    if dept_opps.start_briefing(db, imp, user.id) is None:
        return notices.redirect(url, "dept_briefing_none")
    return notices.redirect(url, "dept_briefing_started")


@router.post("/imports/{imp_id}/picks/{n}/draft")
def briefing_pick_draft(imp_id: int, n: int, db: Session = Depends(get_db)):
    """"AI 추천으로 담기": 브리핑 pick 의 솔루션들을 그 건의 AI 추천 초안에 덧붙인다 (후보는 만들지 않는다. 반영은 ①과 같다)."""
    imp = _imp(db, imp_id)
    res = dept_opps.draft_pick(db, imp, n)
    if res is None:
        raise HTTPException(404)
    db.commit()
    return notices.redirect(f"/dept-opportunities?imp={imp.id}", "dept_pick_drafted" if res[1] else "dept_suggestion_gone")


# ---- AI ④ 업셀링 테마·공백 발굴 ----
@router.get("/themes")
def themes_page(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    """테마 화면. `?run=<번호>` 로 지난 실행을 본다 (없거나 틀리면 가장 최근 실행). 지난 실행은 최근 10개까지 고른다."""
    runs = list(db.scalars(select(DeptOppThemeRun).order_by(DeptOppThemeRun.id.desc()).limit(dept_opps.THEME_RUNS_SHOWN)))
    rid = parse_id(request.query_params.get("run", ""))
    run = (db.get(DeptOppThemeRun, rid) if rid is not None else None) or (runs[0] if runs else None)
    job = db.get(AIJob, run.job_id) if run is not None and run.job_id else None
    running = job is not None and job.status in ontology.JOB_ACTIVE
    failed = job is not None and job.status == "failed"
    cards = dept_opps.theme_cards(db, run) if run is not None and not running and not failed else []
    later = db.scalar(select(func.count()).select_from(DeptOpportunityImport).where(DeptOpportunityImport.created_at > run.created_at)) if run is not None else 0
    return render(
        request, "dept_opps/themes.html", run=run, runs=runs, cards=cards, job=job, running=running, failed=failed, later=later or 0, money=money,
        position=queue_position(db, job) if running else 0, next=f"/dept-opportunities/themes?run={run.id}" if run is not None else "",
        can_watch=running and (user.role == "admin" or job.requester_id == user.id), is_admin=user.role == "admin", urlencode=urlencode,
    )


@router.post("/themes", dependencies=[Depends(require_ai_on)])
def themes_again(db: Session = Depends(get_db), user: User = Depends(require_user)):
    """"테마 다시 찾기": 진행 중이면 새 작업을 넣지 않는다."""
    if dept_opps.theme_job(db) is not None:
        return notices.redirect("/dept-opportunities/themes", "busy")
    run = dept_opps.start_themes(db, user.id)
    return notices.redirect(f"/dept-opportunities/themes?run={run.id}", "dept_themes_started")


@router.post("/themes/{run_id}/{n}/draft")
def theme_draft(run_id: int, n: int, db: Session = Depends(get_db)):
    """"이 건들에 AI 추천으로 담기": 테마의 솔루션을 테마 건들의 AI 추천 초안에 덧붙인다 (후보는 만들지 않는다)."""
    run = db.get(DeptOppThemeRun, run_id)
    res = dept_opps.draft_theme(db, run, n) if run is not None else None
    if res is None:
        raise HTTPException(404)
    db.commit()
    return notices.redirect(f"/dept-opportunities/themes?run={run.id}", "dept_theme_drafted" if res[1] else "dept_theme_none")


# ---- 가져오기 ----
@redraws
def _import_page(request: Request, db: Session, error: str | None = None, status_code: int = 200):
    imports = list(db.scalars(select(DeptOpportunityImport).order_by(DeptOpportunityImport.created_at.desc(), DeptOpportunityImport.id.desc()).limit(HISTORY_SHOWN)))
    ids = {i.created_by_id for i in imports if i.created_by_id}
    people = {u.id: (u.name or u.username) for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    settings = request.app.state.settings
    return render(
        request, "dept_opps/import.html", status_code=status_code, error=error, imports=imports, people=people, today=_today(), ui=ui,
        auto=dept_inbox.status(db, settings), auto_ids=dept_inbox.auto_import_ids(db),
    )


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
            parsed = dept_opps.parse_workbook(tmp, name)
        except dept_opps.DeptImportError as e:
            return _import_page(request, db, e.message, 400)
        imp = dept_opps.apply_import(db, parsed, filename=name, user_id=admin.id)
        db.commit()
        try:  # 원본은 가져오기 번호를 붙여 둔다 (저장 실패가 이미 끝난 가져오기를 되돌리지는 않는다)
            tmp.replace(folder / f"{imp.id}_{name}")
        except OSError:
            pass
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:  # 윈도우에서 파일이 아직 잡혀 있으면 지우지 못한다 (다음 가져오기에 영향 없음)
            pass
    try:
        job = dept_opps.start_briefing(db, imp, admin.id)  # 가져오기가 끝난 뒤에 넣는다 (AI 꺼짐·재료 없음이면 None)
    except (OperationalError, guards.WriteBusy):  # 가져오기는 이미 저장됐다: 잠금에 막힌 브리핑만 버린다 (대시보드 [만들기]로 다시 할 수 있다)
        db.rollback()
        log.warning("본부 영업기회 브리핑 작업이 쓰기 잠금에 막혀 건너뜀 (가져오기 %s)", imp.id)
        job = None
    return once.done(notices.redirect("/dept-opportunities", "dept_import.done" if job else "dept_import.done_noai"))


# ---- 목록 ----
def _href(request: Request, **changes) -> str:
    """지금 조건에서 `changes` 만 바꾼 목록 주소 (값이 None 이면 그 조건을 뺀다, 쪽 번호·알림은 버린다)."""
    pairs = [(k, v) for k, v in request.query_params.multi_items() if k not in (*changes, "page", "notice", "nt", "fu_toggled", "undo_id", "prev")]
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


def _upsell(d: DeptOpportunity, usable: set[int], mine: set[int]) -> dict:
    """업셀링 칸: 내가 볼 수 있는 영업기회로 이어졌으면 그것부터, 후보 있으면 "첫 후보 외 N", 없고 AI 추천이 있으면 "AI 추천 N", 아니면 검토 상태 이름."""
    if d.id in mine:
        return {"text": ontology.DEPT_OPP_JOINED, "tone": "ok"}
    if d.candidates:
        extra = len(d.candidates) - 1
        return {"text": d.candidates[0].solution.name + (f" 외 {extra}" if extra else ""), "tone": "ok"}
    n = dept_opps.live_draft_count(d, usable)
    if n:
        return {"text": f"AI 추천 {n}", "tone": "brand"}
    return {"text": ontology.DEPT_OPP_REVIEW.get(d.review_status, ontology.DEPT_OPP_REVIEW[ontology.DEPT_OPP_REVIEW_DEFAULT]),
            "tone": ontology.CODE_TONES["dept_opp_review"].get(d.review_status, "violet")}


def _distinct_sorted(db: Session, kind: str, column) -> list[str]:
    values = [v for v in db.scalars(select(column).where(column != "", DeptOpportunity.active.is_(True)).distinct()) if v]
    return sorted(values, key=lambda v: ontology.dept_opp_order_key(kind, v))


@router.get("/list")
def list_page(request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    params = dept_opps.ListParams.from_query(request.query_params)
    today = _today()
    mine = joined(db, user, "dept_opportunity")
    stmt = dept_opps.list_query(db, params, today, joined=mine, user=user)
    grouped = request.query_params.get("view") == "group"
    load = selectinload(DeptOpportunity.candidates).selectinload(dept_opps.DeptOppSolution.solution)
    if grouped:  # 묶어 보기: 쪽 나누기 없이 한 번에 읽어 파이썬에서 묶는다
        rows = list(db.scalars(stmt.options(load)))
        total, number, pages = len(rows), 1, 1
        group_list = [
            {"g": g, "href": _href(request, category=g.category, view="group") if g.category else None}
            for g in dept_opps.group_rows(rows, mine)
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
    usable = dept_opps.usable_solution_ids(db)
    pg = Page(items=rows if not grouped else shown, page=number, pages=pages, total=total, per_page=PER_PAGE)
    # 상태 탭의 건수: 다른 걸러 보기는 그대로, 상태 구분만 푼 목록 기준
    base = dept_opps.list_query(db, replace(params, bucket="all"), today, ordered=False, joined=mine, user=user).subquery()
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
    for on, label, key in ((params.closing, f"{dept_opps.CLOSING_MONTHS}개월 안 마감", "closing"), (params.cand, "함께 제안할 것 있음", "cand"), (params.act, "활동 기록 있음", "act")):
        if on:
            notes.append({"label": label, "clear": _href(request, **{key: None})})
    if params.theme and (found := dept_opps.theme_of(db, params.theme)) is not None:
        notes.append({"label": f"함께 제안할 테마 '{found[2].get('name') or ''}'", "clear": _href(request, theme=None)})
    latest = dept_opps.latest_import(db)
    default = (params.bucket == "all") if params.gone else (params.bucket == "open")
    found = any((params.q, params.amt, params.review, params.ai, params.new, params.dept, params.category, params.month,
                                    params.solution_id is not None, params.theme, params.gone, params.closing, params.cand, params.act))  # 찾는 말이나 조건. 상태(영업중·수주…)를 고른 것은 건수가 그 칸에 있어 찾은 것으로 치지 않는다
    searching = not default or found
    groups = _chip_groups(request, params, depts, cats)
    return render(
        request, "dept_opps/list.html", pg=pg, params=params, tabs=tabs, chip_groups=groups, notes=notes,
        extra_on=sum(1 for g in groups for c in g["chips"] if c["on"]),
        upsell={d.id: _upsell(d, usable, mine) for d in shown}, grouped=grouped, group_list=group_list,
        view_links=[("표", _href(request, view=None), not grouped), ("사업분류로 묶기", _href(request, view="group"), grouped)],
        today=today, money=money, searching=searching, found=found, new_at=latest.created_at if latest else None,
        batch_count=len(dept_opps.batch_targets(db)), batch_max=dept_opps.BATCH_MAX,
    )


# ---- 상세·수정·업셀링 후보·고객 잇기 ----
NO_SOLUTION = ui.FieldError("함께 제안할 솔루션을 골라 주세요. 보류 솔루션은 고를 수 없어요.", "solution_id")
NO_CUSTOMER = "고객을 찾을 수 없어요. 목록에서 다시 골라 주세요."
BAD_REVIEW = ui.FieldError("검토 상태를 목록에서 골라 주세요.", "review_status")


def _get(db: Session, dept_id: int) -> DeptOpportunity:
    d = db.get(DeptOpportunity, dept_id)
    if d is None:
        raise HTTPException(404)
    return d


def _solution_choices(db: Session, d: DeptOpportunity) -> list[Solution]:
    """후보로 붙일 수 있는 솔루션: 보류가 아니고 아직 후보가 아닌 것 (이름순)."""
    taken = {c.solution_id for c in d.candidates}
    return [s for s in db.scalars(select(Solution).where(Solution.stage != ontology.STAGE_HOLD).order_by(Solution.name, Solution.id)) if s.id not in taken]


@redraws
def _detail_page(request: Request, db: Session, user: User, d: DeptOpportunity, error=None, form: dict | None = None):
    job = dept_opps.job_of(db, d)
    running = job is not None and job.status in ontology.JOB_ACTIVE
    suggestions, our_opps = dept_opps.shown_suggestions(db, d), made_from(db, user, "dept_opportunity", d.id)
    return render(
        request, "dept_opps/detail.html", status_code=400 if error else 200, d=d, error=error, form=form or {"solution_id": "", "reason": ""},
        job=job, ai_running=running, position=queue_position(db, job) if running else 0, next=f"/dept-opportunities/{d.id}#ai",
        can_watch=running and (user.role == "admin" or job.requester_id == user.id),  # 진행 조각(/jobs/…/status)은 요청한 사람·관리자만 볼 수 있다
        suggestions=suggestions, our_opps=our_opps, picked_by_me=lambda sid: dept_opps.picked_by(db, d, sid, user),
        ns=next_step_sources.for_dept(d, our_opps, len(suggestions), running, gate.ai_is_off(request), _today()),
        solutions=_solution_choices(db, d), hints=dept_opps.customer_hints(db, d),
        related=relations.related_for_page(db, d, user), meta=ui.stamp_info(db, d), today=_today(), money=money,
        link_history=link_history.rows_for(db, d), text_history=history.text_rows(db, d),  # 연결 이력·글 이력 (main 2026-12-02)
    )


@router.get("/{dept_id}")
def detail(dept_id: int, request: Request, db: Session = Depends(get_db), user: User = Depends(require_user)):
    return _detail_page(request, db, user, _get(db, dept_id))


def _customers(db: Session) -> list[Customer]:
    return list(db.scalars(select(Customer).order_by(Customer.name, Customer.id)))


@redraws
def _edit_page(request: Request, db: Session, d: DeptOpportunity, form: dict, error=None, conflict=None):
    return render(
        request, "dept_opps/edit.html", status_code=409 if conflict else 400 if error else 200,
        d=d, form=form, error=error, conflict=conflict, customers=_customers(db),
    )


@router.get("/{dept_id}/edit")
def edit_form(dept_id: int, request: Request, db: Session = Depends(get_db)):
    d = _get(db, dept_id)
    return _edit_page(request, db, d, {"review_status": d.review_status, "customer_id": str(d.customer_id or ""), "memo": d.memo or ""})


@router.post("/{dept_id}/edit")
def update(
    dept_id: int, request: Request, review_status: str = Form(""), customer_id: str = Form(""), memo: str = Form(""),
    db: Session = Depends(get_db), rev: Rev = Depends(rev_form),
):
    """솔박스가 더한 칸(검토 상태·고객·메모)만 고친다. 원본 칸(엑셀)은 이 폼으로 오지 않고, 와도 무시한다."""
    d = _get(db, dept_id)
    form = {"review_status": review_status.strip(), "customer_id": customer_id.strip(), "memo": memo.strip()}
    if conflict := guards.check_rev(d, rev, values={k: form[k] for k in ("review_status", "memo")}):  # 고객 칸은 번호라 다른 칸 표에 넣지 않는다
        return _edit_page(request, db, d, form, conflict=conflict)
    if form["review_status"] not in ontology.DEPT_OPP_REVIEW:
        return _edit_page(request, db, d, form, BAD_REVIEW)
    customer = None
    if form["customer_id"]:
        cid = parse_id(form["customer_id"])
        customer = db.get(Customer, cid) if cid is not None else None
        if customer is None:
            return _edit_page(request, db, d, form, ui.FieldError(NO_CUSTOMER, "customer_id"))
    d.review_status, d.customer_id, d.memo = form["review_status"], customer.id if customer else None, form["memo"]
    db.commit()
    return notices.redirect(f"/dept-opportunities/{d.id}", "saved")


@router.post("/{dept_id}/candidates")
def add_candidate(
    dept_id: int, request: Request, solution_id: str = Form(""), reason: str = Form(""),
    db: Session = Depends(get_db), user: User = Depends(require_user),
):
    """업셀링 후보 추가: 같은 솔루션을 두 번 보내도 하나만 (이미 있으면 이유는 그대로 두고 같은 알림)."""
    d = _get(db, dept_id)
    sid = parse_id(solution_id)
    sol = candidates.get_solution(db, sid)
    if sol is None or sol.stage == ontology.STAGE_HOLD:
        return _detail_page(request, db, user, d, NO_SOLUTION, {"solution_id": solution_id, "reason": reason})
    added = all(c.solution_id != sol.id for c in d.candidates)
    dept_opps.add_candidate(db, d, sol.id, reason)
    db.commit()
    return notices.redirect(f"/dept-opportunities/{d.id}" + (f"?undo_id={sol.id}" if added else ""), "dept_candidate_added")


@router.post("/{dept_id}/candidates/{solution_id}/remove")
def remove_candidate(dept_id: int, solution_id: int, undo: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db)):
    """업셀링 후보 빼기: 다시 더할 수 있어 확인 화면을 거치지 않는다. 이미 빠졌어도 같은 알림.
    `undo` = 방금 고른 것의 되돌리기: 그 사이 다른 사람이 빼고 다시 골랐으면 그 사람의 것을 빼지 않고 알린다."""
    d = _get(db, dept_id)
    if undo and not dept_opps.picked_by(db, d, solution_id, user):
        return notices.redirect(f"/dept-opportunities/{d.id}", "link_undo_gone")
    dept_opps.remove_candidate(db, d, solution_id)
    db.commit()
    return notices.redirect(f"/dept-opportunities/{d.id}", "dept_candidate_removed")


@router.post("/{dept_id}/customer")
def link_customer(
    dept_id: int, request: Request, customer_id: str = Form(""),
    db: Session = Depends(get_db), user: User = Depends(require_user),
):
    """고객 안내의 [잇기] (빈 값이면 연결을 푼다). 사람이 누를 때만 잇는다."""
    d = _get(db, dept_id)
    customer = None
    if customer_id.strip():
        cid = parse_id(customer_id)
        customer = db.get(Customer, cid) if cid is not None else None
        if customer is None:
            return _detail_page(request, db, user, d, NO_CUSTOMER)
    d.customer_id = customer.id if customer else None
    db.commit()
    return notices.redirect(f"/dept-opportunities/{d.id}", "dept_customer_linked" if customer else "saved")


# ---- AI ① 건별 솔루션 매칭: 초안 → 반영·버리기 ----
def _running(db: Session, d: DeptOpportunity) -> bool:
    job = dept_opps.job_of(db, d)
    return job is not None and job.status in ontology.JOB_ACTIVE


@router.post("/ai-batch", dependencies=[Depends(require_ai_on)])
def ai_batch(db: Session = Depends(get_db), user: User = Depends(require_user)):
    """목록의 "미검토 건 AI 추천": 영업중·미검토·후보 없음·AI 초안 없음인 건을 최근 생긴 순으로 30건까지 한 작업에 담는다."""
    rows = dept_opps.batch_targets(db)
    if not rows:
        return notices.redirect("/dept-opportunities/list", "dept_ai_none")
    dept_opps.start_upsell(db, rows, user.id)
    return notices.redirect("/dept-opportunities/list", "dept_ai_started")


@router.post("/{dept_id}/ai", dependencies=[Depends(require_ai_on)])
def ai_one(dept_id: int, db: Session = Depends(get_db), user: User = Depends(require_user)):
    """상세의 "AI 추천"(한 건): 결과가 오면 그 건의 초안을 통째로 바꾼다. 진행 중이면 새 작업을 넣지 않는다."""
    d = _get(db, dept_id)
    if _running(db, d):
        return notices.redirect(f"/dept-opportunities/{d.id}", "busy")
    dept_opps.start_upsell(db, [d], user.id)
    return notices.redirect(f"/dept-opportunities/{d.id}", "dept_ai_started")


@router.post("/{dept_id}/suggestions/{solution_id}/apply")
def apply_suggestion(dept_id: int, solution_id: int, db: Session = Depends(get_db), user: User = Depends(require_user)):
    """초안 "반영": `source="ai"` 로 업셀링 후보가 된다. 이미 없는 항목·지워졌거나 보류가 된 솔루션이면 저장하지 않고 알린다."""
    d = _get(db, dept_id)
    outcome = dept_opps.apply_suggestion(db, d, solution_id, user)
    dept_opps.record_points(db, d)
    db.commit()
    code = {dept_opps.APPLIED: "dept_suggestion_applied", dept_opps.EXISTS: "dept_suggestion_exists"}.get(outcome, "dept_suggestion_gone")
    return notices.redirect(f"/dept-opportunities/{d.id}", code)


@router.post("/{dept_id}/suggestions/{solution_id}/discard")
def discard_suggestion(dept_id: int, solution_id: int, db: Session = Depends(get_db)):
    """초안 "버리기" (스크립트가 없으면 확인 화면 `routers/confirm.py` 를 거친다). 이미 없어도 같은 알림."""
    d = _get(db, dept_id)
    dept_opps.discard_suggestion(d, solution_id)
    dept_opps.record_points(db, d)
    db.commit()
    return notices.redirect(f"/dept-opportunities/{d.id}", "dept_suggestion_discarded")


@router.post("/{dept_id}/points/{material_id}/apply")
def apply_point(dept_id: int, material_id: int, db: Session = Depends(get_db), user: User = Depends(require_user)):
    """맞는 솔루션 없이 리서치 자료만으로 낸 포인트의 "반영": 근거 자료가 이 건에 붙고 권할 말이 함께 남는다."""
    d = _get(db, dept_id)
    outcome = dept_opps.apply_point(db, d, material_id, user)
    dept_opps.record_points(db, d)
    db.commit()
    return notices.redirect(f"/dept-opportunities/{d.id}#materials", "dept_point_applied" if outcome == dept_opps.APPLIED else "dept_suggestion_gone")


@router.post("/{dept_id}/points/{material_id}/discard")
def discard_point(dept_id: int, material_id: int, db: Session = Depends(get_db)):
    """자료만으로 낸 포인트 "버리기" (스크립트가 없으면 확인 화면을 거친다)."""
    d = _get(db, dept_id)
    dept_opps.discard_point(d, material_id)
    dept_opps.record_points(db, d)
    db.commit()
    return notices.redirect(f"/dept-opportunities/{d.id}", "dept_suggestion_discarded")


# ---- AI ② 솔루션 기준 역방향 찾기 (솔루션 상세의 "본부 건 찾기") ----
@solution_router.post("/solutions/{solution_id}/dept-search", dependencies=[Depends(require_ai_on)])
def dept_search(solution_id: int, db: Session = Depends(get_db), user: User = Depends(require_user)):
    """그 솔루션에 맞는 본부 영업기회를 찾는다 (결과는 각 건의 AI 추천 초안). 보류 솔루션은 안 하고, 진행 중이면 새 작업을 넣지 않는다."""
    sol = candidates.get_solution(db, solution_id)
    if sol is None:
        raise HTTPException(404)
    url = f"/solutions/{sol.id}"
    if sol.stage == ontology.STAGE_HOLD:
        return notices.redirect(url, "dept_search_hold")
    if dept_opps.reverse_job(db, sol.id) is not None:
        return notices.redirect(url, "busy")
    dept_opps.start_reverse(db, sol.id, user.id)
    return notices.redirect(url, "dept_search_started")
