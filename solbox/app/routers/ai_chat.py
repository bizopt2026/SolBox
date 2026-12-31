"""AI 대화 전용 화면 (AI 대화 넓히기 2026-12-10): `/ai/{대상}/{번호}` — 대화 목록·대화·이 기록의 맥락 카드.

대화 본문·보내기·반영·무시·지우기는 `routers/cowork.py` 의 조각과 POST 를 그대로 쓴다. 대상 정의는 `cowork.TARGETS` 한 곳."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app import candidates, cowork, cowork_items, ontology, ui
from app.db import get_db
from app.main import render
from app.models import AIJob, AIMessage, AIThread, ResearchReport, Solution, User
from app.redraw import redraws
from app.routers._common import paginate
from app.search import like_pattern
from app.security import require_user

router = APIRouter(prefix="/ai")
NOT_FOUND = "항목을 찾을 수 없어요."
CRUMB_CODES = {"research_report": "research_run"}  # 경로(메뉴 묶음 › 메뉴)를 빌려 오는 유형: 리서치 보고서는 메뉴가 없어 리서치 실행의 경로
# (메뉴 항목만 따로 있는 유형, 예 입찰 공고는 `ui.crumbs` 가 NavItem 에서 찾으므로 여기에 적지 않는다)


def _research_origin(db: Session, obj) -> dict | None:
    """솔루션을 리서치에서 등록했고 보고서가 남아 있으면 맥락 카드의 "출처" 줄 (보고서 날짜와 그 조사 화면 주소)."""
    if not isinstance(obj, Solution) or obj.origin_type != ontology.ORIGIN_RESEARCH or not obj.origin_id:
        return None
    report = db.get(ResearchReport, obj.origin_id)
    if report is None:
        return None
    return {"label": f"리서치 {report.run.started_at.date().isoformat()} 보고서", "url": f"/research/runs/{report.run_id}"}


@redraws
def chat_page(request: Request, db: Session, user: User, code: str, obj, status_code: int = 200, item: str = "", **extra):
    """전용 대화 화면. `extra` 는 대화 칸 값(`cowork_text`·`cowork_error`·`cowork_thread`): 오류로 다시 그릴 때 쓴 글을 지킨다."""
    target = cowork.TARGETS[code]
    chosen = extra.get("cowork_thread") or request.query_params.get("thread")
    cw = cowork.panel(db, code, obj, chosen, item)
    name, back = target.name(obj), target.detail_url(obj)
    crumbs = ui.crumbs(CRUMB_CODES.get(code, code), name, back, "AI 대화")
    if candidates.is_candidate(obj):  # 리서치 자료: 리서치 메뉴 아래의 화면이다
        back = candidates.url(obj.id)
        crumbs = ui.candidate_crumbs(name, back, "AI 대화")
    return render(request, "cowork/page.html", status_code=status_code, cw=cw, cw_code=code, cw_obj=obj,
                  name=name, back=back, crumbs=crumbs, facts=target.facts(obj), origin=_research_origin(db, obj), **extra)


def _open(request: Request, db: Session, user: User, code: str, target_id: int, item: str = ""):
    obj = cowork.get_target(db, code, target_id, item)
    if obj is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return chat_page(request, db, user, code, obj, item=item)


THREAD_TABS = (("mine", "내가 쓴 대화"), ("pending", "반영 대기 있음"))


def _visible_targets(db: Session, threads: list[AIThread]) -> dict[int, object]:
    """대화 번호 -> 그 대화의 대상 기록 (대상이 지워졌거나 리서치 항목이 없어졌으면 빠진다). 대상은 종류별로 한 번에 읽는다."""
    out: dict[int, object] = {}
    by_type: dict[str, list[AIThread]] = {}
    for t in threads:
        if t.target_type in cowork.TARGETS:
            by_type.setdefault(t.target_type, []).append(t)
    for code, group in by_type.items():
        model = ontology.TYPES[code].model
        found = {o.id: o for o in db.scalars(select(model).where(model.id.in_({t.target_id for t in group})).execution_options(**candidates.WITH))}
        for t in group:
            obj = found.get(t.target_id)
            if obj is None:
                continue
            if code == "research_report":
                obj = cowork_items.research_item_of(obj, t.target_item)
                if obj is None:
                    continue
            elif t.target_item:
                continue
            out[t.id] = obj
    return out


def thread_rows(db: Session, user: User, q: str):
    """모아보기의 줄 전부 (대상이 남아 있는 대화만). 질의 수는 대화 수와 무관: 대화 한 번, 대상 종류별 한 번, 마지막 메시지·반영 대기·진행 중 한 번씩."""
    stmt = select(AIThread).options(selectinload(AIThread.creator))
    if q.strip():
        stmt = stmt.where(AIThread.title.ilike(like_pattern(q.strip()), escape="\\"))
    threads = list(db.scalars(stmt))
    targets = _visible_targets(db, threads)
    threads = [t for t in threads if t.id in targets]
    ids = [t.id for t in threads]
    last: dict[int, object] = {}
    pending: dict[int, int] = {}
    running: set[int] = set()
    if ids:
        last = dict(db.execute(select(AIMessage.thread_id, func.max(AIMessage.created_at)).where(AIMessage.thread_id.in_(ids)).group_by(AIMessage.thread_id)).all())
        pending = cowork.pending_by_thread(db, ids)
        running = set(db.scalars(select(AIThread.id).join(AIJob, AIJob.id == AIThread.active_job_id).where(AIThread.id.in_(ids), AIJob.status.in_(ontology.JOB_ACTIVE))))
    return [{"thread": t, "target": targets[t.id], "last": last.get(t.id) or t.updated_at, "pending": pending.get(t.id, 0), "running": t.id in running,
             "mine": t.created_by_id == user.id} for t in threads]


@router.get("/threads")
def thread_list(request: Request, q: str = "", tab: str = "", kind: str = "", page: str = "1", user: User = Depends(require_user), db: Session = Depends(get_db)):
    """모든 대상의 AI 대화를 모아 본다. 구분 탭 = 전체 / 내가 쓴 대화 / 반영 대기 있음, 걸러 보기 = 대상 종류, 정렬 = 최근 대화순·만든 순."""
    tab = tab if tab in dict(THREAD_TABS) else ""
    kind = kind if kind in cowork.TARGETS else ""
    rows = thread_rows(db, user, q)

    by_tab = [r for r in rows if r["mine"]] if tab == "mine" else [r for r in rows if r["pending"]] if tab == "pending" else rows
    kind_counts: dict[str, int] = {}
    for r in by_tab:
        kind_counts[r["thread"].target_type] = kind_counts.get(r["thread"].target_type, 0) + 1
    kind_tabs = ui.seg_tabs(request, "kind", [(c, ontology.label(c)) for c in cowork.TARGETS if kind_counts.get(c) or c == kind], kind_counts, kind, len(by_tab))
    of_kind = [r for r in rows if not kind or r["thread"].target_type == kind]
    tab_counts = {"mine": sum(1 for r in of_kind if r["mine"]), "pending": sum(1 for r in of_kind if r["pending"])}
    tabs = ui.seg_tabs(request, "tab", THREAD_TABS, tab_counts, tab, len(of_kind))
    rows = [r for r in by_tab if not kind or r["thread"].target_type == kind]
    sort = ui.current_sort(request)
    rows.sort(key=(lambda r: (r["thread"].created_at, r["thread"].id)) if sort == "created" else (lambda r: (r["last"], r["thread"].id)), reverse=True)
    pg = paginate(rows, page)
    return render(request, "cowork/list.html", pg=pg, q=q.strip(), tabs=tabs, kind_tabs=kind_tabs, searching=bool(q.strip() or tab or kind), kind_now=kind,
                  target_name=lambda r: cowork.TARGETS[r["thread"].target_type].name(r["target"]), thread_url=lambda r: cowork.thread_home(r["thread"]))


@router.get("/research_report/{report_id}/{item}")
def research_item_chat(report_id: int, item: str, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """리서치 보고서 안의 항목 하나(예 `suggestion:3`)를 두고 하는 대화. 대상 정의에 없으면 404."""
    return _open(request, db, user, "research_report", report_id, item)


@router.get("/{code}/{target_id}")
def record_chat(code: str, target_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    return _open(request, db, user, code, target_id)
