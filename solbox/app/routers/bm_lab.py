"""사업기획 › 신규 사업 (2026-11-27, 설계 docs/superpowers/specs/2026-11-27-planning-bm-design.md).
목록과 "AI로 BM 기획" 화면. 과제 상세의 "+ 신규 사업 기획"(`?initiative_id=`)에서 오면 만든 BM 을 그 과제에 잇는다 (R55, 2026-12-02). 상세·수정·AI 안 쓰기는 BM 화면(`/bms/{id}`, routers/bms.py)이 같이 한다. 규칙은 `app/bm_plan.py`."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Form, Query, Request
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app import bm_plan, candidates, guards, materials, notices, ontology, record_sources, solution_fields as sfields, ui
from app.ai import gate
from app.db import get_db
from app.guards import Once, form_once
from app.idparse import parse_id
from app.knowledge import KnowledgeMirror, get_mirror
from app.main import render
from app.models import BM, CustomerNeed, Initiative, Solution, User
from app.redraw import redraws
from app.routers._common import paginate, row_info, search_by_name, sort_rows
from app.security import require_user

router = APIRouter(prefix="/bm-lab")
TITLE_REQUIRED = ui.FieldError("기획 제목을 적어 주세요.", "name")


@router.get("")
def list_new_bms(request: Request, q: str = "", page: str = "1", stage: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)):
    rows = [b for b in search_by_name(db, BM, q, BM.summary) if bm_plan.is_new(b)]
    counts: dict[str, int] = {}
    for b in rows:
        counts[b.dev_stage or ""] = counts.get(b.dev_stage or "", 0) + 1
    stage_now = stage if stage in ontology.BM_DEV_STAGES else ""
    tabs = ui.seg_tabs(request, "stage", list(ontology.BM_DEV_STAGES.items()), counts, stage_now, len(rows))
    if stage_now:
        rows = [b for b in rows if b.dev_stage == stage_now]
    pg = paginate(sort_rows(request, "bm", rows), page)
    return render(request, "bm_lab/list.html", pg=pg, q=q.strip(), tabs=tabs, stage_now=stage_now, info=row_info(db, "bm", pg.items))


@redraws
def _form(request: Request, db: Session, form: dict, error=None):
    fid = parse_id(form.get("field_id") or "") if form.get("field_id") else None
    stmt = select(CustomerNeed).options(selectinload(CustomerNeed.activity)).where(CustomerNeed.status != "resolved")
    keep_needs = list(form.get("need_ids") or [])
    if fid is not None:  # 좁혀도 이미 고른 니즈는 남긴다
        stmt = stmt.where(or_(CustomerNeed.field_id == fid, CustomerNeed.id.in_(keep_needs)))
    need_rows = list(db.scalars(stmt.order_by(CustomerNeed.created_at.desc(), CustomerNeed.id.desc()).limit(200)))
    needs = [{"id": n.id, "name": f"{ui.first_line(n.content, 70)} · {n.customer_name or '고객 미연결'}"} for n in need_rows]
    keep_sols = set(form.get("solution_ids") or [])
    sols = [s for s in candidates.choices(db, keep_sols) if s.id in keep_sols or (s.stage != ontology.STAGE_HOLD and (fid is None or s.field_id == fid))]
    ini_id = parse_id(str(form.get("initiative_id") or "")) if form.get("initiative_id") else None
    initiative = db.get(Initiative, ini_id) if ini_id is not None else None
    form["initiative_id"] = str(initiative.id) if initiative is not None else ""  # 없는 과제 번호는 버린다
    form["material_ids"] = [m.id for m in materials.by_ids(db, form.get("material_ids") or [])]
    return render(request, "bm_lab/new.html", materials=materials.options(db, form["material_ids"]), status_code=400 if error else 200, form=form, error=error, needs=needs, solutions=sols, initiative=initiative,
                  field_opts=sfields.select_options(db, None, form.get("field_id")), crumbs=bm_plan.crumbs(None, ontology.BM_KIND_NEW, ("AI로 신규 사업 기획", None)))


@router.get("/new")
def new_form(
    request: Request, field_id: str = "", need_id: str = "", name: str = "", memo: str = "", initiative_id: str = "",
    from_source: str = "", need_ids: list[str] = Query([]), solution_ids: list[str] = Query([]), material_ids: list[str] = Query([]), business_types: list[str] = Query([]),
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    """기획 폼. "분야로 좁혀 보기"는 같은 폼을 GET 으로 다시 보내므로 쓴 제목·메모·고른 것을 그대로 다시 채운다."""
    pre_need = parse_id(need_id) if need_id else None
    need = db.get(CustomerNeed, pre_need) if pre_need is not None else None
    fid = field_id or (str(need.field_id) if need is not None and need.field_id else "")
    picked = [n for i in need_ids if (n := parse_id(i)) is not None] or ([need.id] if need else [])
    return _form(request, db, {"name": name, "field_id": fid, "need_ids": picked, "solution_ids": [n for i in solution_ids if (n := parse_id(i)) is not None],
                               "material_ids": [n for i in material_ids if (n := parse_id(i)) is not None],
                               "business_types": [c for c in business_types if c in ontology.BUSINESS_TYPES], "memo": memo, "initiative_id": initiative_id,
                               record_sources.FIELD: from_source or record_sources.start(db, user, {"initiative_id": initiative_id, "need_id": need_id})})


@router.post("")
def create(
    request: Request, name: str = Form(""), field_id: str = Form(""), need_ids: list[str] = Form([]), solution_ids: list[str] = Form([]), material_ids: list[str] = Form([]),
    business_types: list[str] = Form([]), memo: str = Form(""), initiative_id: str = Form(""), from_source: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db), once: Once = Depends(form_once),
    mirror: KnowledgeMirror = Depends(get_mirror),
):
    form = {"name": name, "field_id": field_id, "need_ids": [n for i in need_ids if (n := parse_id(i)) is not None],
            "solution_ids": [n for i in solution_ids if (n := parse_id(i)) is not None], "business_types": business_types, "memo": memo,
            "material_ids": [n for i in material_ids if (n := parse_id(i)) is not None], "initiative_id": initiative_id, record_sources.FIELD: from_source}
    if not name.strip():
        return _form(request, db, form, TITLE_REQUIRED)
    plan = bm_plan.clean_plan(db, field_id, need_ids, solution_ids, business_types, memo)
    ini_id = parse_id(initiative_id) if initiative_id else None
    initiative = db.get(Initiative, ini_id) if ini_id is not None else None
    bm = BM(name=name.strip()[:120], kind=ontology.BM_KIND_NEW, dev_stage=ontology.BM_DEV_STAGE_DEFAULT, plan_input=plan, created_by_id=user.id,
            **record_sources.read(db, user, from_source, {"initiative": [initiative.id] if initiative is not None else [], "customer_need": form["need_ids"]}))
    if initiative is not None:  # 과제에서 시작한 기획 (R55). 없는 번호는 무시한다
        bm.initiatives = [initiative]
        guards.touch(initiative, user)  # 연결만 바뀌어도 과제의 고침 표시가 바뀌어야 열어 둔 옛 수정 폼이 새 연결을 지우지 않는다
    db.add(bm)
    db.flush()
    materials.attach(db, "bm", bm.id, form["material_ids"], user)
    db.commit()
    if initiative is not None:
        mirror.sync(bm)
        mirror.sync(initiative)  # 과제 사본의 "## 연결" 에 새 신규 사업
    if gate.ai_is_off(request):  # 처리기가 꺼져 있으면 등록만 한다 (작업을 넣지 않는다)
        return once.done(notices.redirect(f"/bms/{bm.id}", "bm_ideas_ai_off"))
    bm_plan.start_ideas(db, bm, user)
    return once.done(notices.redirect(f"/bms/{bm.id}", "bm_ideas_started"))
