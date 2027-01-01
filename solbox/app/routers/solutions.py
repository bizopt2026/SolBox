"""솔루션 화면과 발굴 단계."""
from __future__ import annotations

from collections import Counter
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlsplit

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session, selectinload

from app.ai.gate import require_ai_on
from app.idparse import parse_id
from app import business_types as bts, candidates, file_texts, impact, labels, next_step, ontology, origin, relations, solution_board, solution_fields as sfields, ui
from app.ai.queue import enqueue, queue_position
from app.ai.tasks import NO_READABLE_FILES_TEXTS, SolutionDraft
from app import guards, leftovers, notices, said, won_solutions
from app import alignment, history
from app.db import get_db
from app.guards import Once, Rev, form_once, rev_form
from app.knowledge import KnowledgeMirror, get_mirror
from app.main import render
from app.models import AIJob, Activity, Partner, Solution, SolutionField, User
from app.redraw import redraws
from app.routers._common import (
    list_filter, origin_filter,
    activities_linked_to, clear_file_targets, get_deletable_or_404, get_or_404, name_error, newest_first, duplicate_warning, paginate,
    resync_activities, resync_objects, resync_related, row_info, search_by_name, sort_rows,
)
from app import matching, need_fields
from app.security import can_delete, require_user

router = APIRouter(prefix="/solutions")
FIELDS = ("name", "summary", "description", "partner_id", "stage", "usage_direction", "applicable_types", "tags")
BAD_STAGE = ui.FieldError("알 수 없는 단계예요.", "stage")
NO_STAGE = "리서치 자료에는 준비 단계가 없어요."
BAD_PARTNER = ui.FieldError("존재하지 않는 파트너예요.", "partner_id")
PREFILL_NAME_MAX, PREFILL_SUMMARY_MAX = 100, 300  # 주소로 미리 채우는 이름·한 줄 소개 상한


@redraws
def _form_page(
    request: Request, db: Session, form: dict, solution: Solution | None = None, error: str | None = None,
    conflict=None, duplicate=None, bt: dict | None = None, **extra,
):
    return render(
        request, "solutions/form.html", status_code=409 if conflict else 400 if error else 200, nav_item="research" if candidates.is_candidate(solution) else None,
        form=form, solution=solution, partners=search_by_name(db, Partner), error=error, conflict=conflict, duplicate=duplicate,
        bt=bt if bt is not None else bts.form_value_of(solution),
        field_options=sfields.select_options(db, solution, form.get("field_id")), **extra,
    )


@redraws
def detail_page(request: Request, db: Session, user: User, solution: Solution, notice: str | None = None, status_code: int = 200, **extra):
    """솔루션 상세. 리서치 자료면 같은 값으로 리서치 자료 상세를 그린다 (`research/candidate.html`: 단계·본부 건 찾기·정렬 점검이 없다)."""
    from app.routers.team_chat import view_for

    changes = history.change_rows(db, solution)  # 발굴 단계·분야 이력
    if candidates.is_candidate(solution):  # 등록할 때의 첫 단계 줄은 리서치 자료에 뜻이 없다. 솔루션일 때 바꾼 단계는 보인다
        changes = [c for c in changes if c["old"] or c["field"] != ontology.HISTORY_LABELS["solution"]["stage"]]
    if candidates.is_candidate(solution):
        from app.routers.research import detail_ctx

        steps = {} if "ns" in extra else detail_ctx(db, user, solution)
    else:
        steps = {"ns": next_step.for_solutions(db, user, [solution]).get(solution.id), "flow_steps": next_step.flow(db, user, solution)}
    told = {} if candidates.is_candidate(solution) else said.for_stage(request, db, user, solution, labels.STAGES)
    return render(
        request, "research/candidate.html" if candidates.is_candidate(solution) else "solutions/detail.html", status_code=status_code, **extra, **steps, **told,
        nav_item="research" if candidates.is_candidate(solution) else None,
        solution=solution, notice=notice, chat=view_for(request, db, user, "solution", solution),
        can_delete_files={f.id: can_delete(user, f) for f in solution.files},
        **relations.without_strip_actions(relations.page_related(db, solution, user), None if candidates.is_candidate(solution) else steps["ns"]),
        similar=([], 0) if candidates.is_candidate(solution) else need_fields.for_solution(db, user, solution),  # 분야를 안 적은 니즈 가운데 낱말이 비슷한 것
        matches=None if candidates.is_candidate(solution) else matching.for_solution(db, user, solution),  # 리서치 자료는 솔루션으로 맞춰 보지 않는다
        can_delete=can_delete(user, solution), origin=origin.view(db, user, solution), meta=ui.stamp_info(db, solution),
        won_deals=[] if candidates.is_candidate(solution) else won_solutions.wins_of(db, user, solution.id),
        changes=changes, can_undo_move=can_delete(user, solution) and candidates.can_undo_one(db, solution),
    )


def _normalize_tags(tags: str) -> str:
    return ",".join(t for t in (p.strip() for p in tags.split(",")) if t)


def _parse(db: Session, name, summary, description, partner_id, stage, usage_direction, applicable_types, tags):
    """폼 값을 다듬고 오류 문구를 돌려준다. 단계 코드와 파트너가 올바른지 확인한다."""
    values = dict(
        name=name.strip(), summary=summary.strip(), description=description.strip(),
        partner_id=partner_id.strip(), stage=stage.strip() or ontology.STAGE_DEFAULT,
        usage_direction=usage_direction.strip(), applicable_types=applicable_types.strip(),
        tags=_normalize_tags(tags),
    )
    if error := name_error(name):
        return values, error
    if values["stage"] not in labels.STAGES:
        return values, BAD_STAGE
    if values["partner_id"]:
        pid = values["partner_id"]
        if (partner_pk := parse_id(pid)) is None or db.get(Partner, partner_pk) is None:
            return values, BAD_PARTNER
        values["partner_id"] = partner_pk
    else:
        values["partner_id"] = None
    return values, None


@router.get("")
def list_solutions(
    request: Request, q: str = "", stage: str = "", page: str = "1",
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    loaders = (selectinload(Solution.partner), selectinload(Solution.field), selectinload(Solution.business_types))
    solutions = search_by_name(db, Solution, q, Solution.summary, Solution.tags, *solution_board.PARTNER_COLUMNS, loaders=loaders)
    solutions, flt = list_filter(db, request, "solution", sort_rows(request, "solution", solutions, db=db))
    solutions, origin_tabs, origin_now = origin_filter(request, solutions)
    solutions, type_tabs, type_now = bts.type_tabs(request, solutions, lambda s: s.business_type_codes)
    counts = Counter(s.stage for s in solutions)  # 구분 탭의 건수: 검색어·걸러 보기를 적용한 목록 기준 (탭을 누르면 나오는 건수와 같다)
    total = len(solutions)
    if stage:
        solutions = [s for s in solutions if s.stage == stage]
    tabs = ui.seg_tabs(request, "stage", list(labels.STAGES.items()), counts, stage, total)
    group, explicit = sfields.group_param(request)
    view, view_explicit = sfields.view_param(request)
    ctx = dict(today=date.today(), q=q.strip(), stage=stage, flt=flt, tabs=tabs, origin_tabs=origin_tabs, origin_now=origin_now, type_tabs=type_tabs, type_now=type_now,
               view=view, view_links=_view_links(request, view))

    def dels(shown) -> dict[int, str]:
        """지울 수 있는 줄(본인이 등록했거나 관리자)의 번호 → 되묻기에 넣을 영향 글. 없는 줄에는 "삭제"를 그리지 않는다."""
        return impact.texts_many(db, "solution", [s.id for s in shown if can_delete(user, s)])

    if view == "board":  # 카드 보기: 조건에 맞는 솔루션만 묶음마다 모두 펼친다 (쪽 없음)
        base = group or ontology.SOLUTION_BOARD_GROUP
        cards = solution_board.groups(db, base, solutions)
        fields = sfields.active_fields(db) if base == "field" else []
        response = render(request, "solutions/board.html", drops={"": ontology.SOLUTION_FIELD_NONE, **{str(f.id): f.name for f in fields}}, shown_keys={g.key for g in cards}, pg=paginate(solutions, 1, max(len(solutions), 1)),
                          columns=solution_board.spread(cards), partner_label=solution_board.partner_label, group=base, group_choices=_board_choices(request, base), **ctx)
    elif group:  # 묶어 보기: 걸러진 목록 전부를 묶는다 (쪽 나누기 없음 — 한 묶음이 쪽에 걸려 잘리지 않게)
        groups = sfields.build_groups(db, group, solutions)
        info = row_info(db, "solution", solutions)
        response = render(request, "solutions/list.html", pg=paginate(solutions, 1, max(len(solutions), 1)), groups=groups, info=info, dels=dels(solutions),
                          group=group, group_choices=_group_choices(request, group), **ctx)
    else:
        pg = paginate(solutions, page)
        response = render(request, "solutions/list.html", pg=pg, groups=None, info=row_info(db, "solution", pg.items), dels=dels(pg.items),
                          group=group, group_choices=_group_choices(request, group), **ctx)
    _remember(response, ontology.SOLUTION_GROUP_COOKIE, group, explicit)
    _remember(response, ontology.SOLUTION_VIEW_COOKIE, view, view_explicit)
    return response


def _link_with(request: Request, param: str, value: str) -> str:
    """지금 조건(검색어·구분·걸러 보기·정렬)은 그대로 두고 `param` 만 바꾼 목록 주소. 쪽 번호와 결과 알림은 버린다."""
    keep = [(k, v) for k, v in request.query_params.multi_items() if k not in (param, "page", "fu_toggled", "notice", "nt", "undo_id", "prev")]
    return request.url.path + "?" + urlencode(keep + [(param, value)])


def _group_choices(request: Request, current: str) -> list[dict]:
    """"묶어 보기" 선택 링크: 없음 + 기준들. 없음은 `group=none` (기억한 값을 지운다)."""
    return [{"code": c, "label": label, "href": _link_with(request, ontology.SOLUTION_GROUP_PARAM, c or "none"), "active": c == current}
            for c, label in (("", "없음"), *ontology.SOLUTION_GROUPS.items())]


def _board_choices(request: Request, current: str) -> list[dict]:
    """한눈판의 "묶는 기준". 기본 기준(분야)은 `group=none` 이라 표로 바꿔도 묶지 않은 목록이 나온다."""
    return [{"label": f"{label}별", "active": c == current,
             "href": _link_with(request, ontology.SOLUTION_GROUP_PARAM, "none" if c == ontology.SOLUTION_BOARD_GROUP else c)}
            for c, label in ontology.SOLUTION_GROUPS.items()]


def _view_links(request: Request, current: str) -> list[dict]:
    """제목 줄의 보기 전환(한눈판 / 표 보기). 검색어·걸러 보기·정렬을 그대로 이어 간다."""
    return [{"label": label, "href": _link_with(request, ontology.SOLUTION_VIEW_PARAM, c), "active": c == current} for c, label in ontology.SOLUTION_VIEWS.items()]


def _remember(response, cookie: str, value: str, explicit: bool) -> None:
    """주소에 값이 있으면 그 선택을 쿠키에 기억한다 (빈 값은 기억을 지운다). 없으면 쿠키를 건드리지 않는다. DB 에는 두지 않는다."""
    if not explicit:
        return
    if value:
        response.set_cookie(cookie, value, max_age=60 * 60 * 24 * 365, httponly=True, samesite="lax", path="/solutions")
    else:
        response.delete_cookie(cookie, path="/solutions")


@router.get("/new")
def new_form(request: Request, partner_id: str = "", name: str = "", summary: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)):
    """`?partner_id=` 는 파트너 화면의 "+ 솔루션 등록": 존재하는 파트너면 미리 골라 둔다.
    `?name=&summary=` 는 본부 영업기회 테마의 "솔루션 접수로 보내기": 미리 채울 뿐 저장하지 않는다 (너무 긴 값은 자른다)."""
    pid = partner_id.strip()
    chosen = pid if (partner_pk := parse_id(pid)) is not None and db.get(Partner, partner_pk) is not None else ""
    return _form_page(request, db, {**{f: "" for f in FIELDS}, "stage": ontology.STAGE_DEFAULT, "partner_id": chosen, "field_id": "",
                                    "name": " ".join(name.split())[:PREFILL_NAME_MAX], "summary": " ".join(summary.split())[:PREFILL_SUMMARY_MAX]})


@router.post("")
def create(
    request: Request,
    name: str = Form(""), summary: str = Form(""), description: str = Form(""),
    partner_id: str = Form(""), stage: str = Form(ontology.STAGE_DEFAULT), usage_direction: str = Form(""),
    applicable_types: str = Form(""), tags: str = Form(""), confirm_dup: str = Form(""), field_id: str | None = Form(None), field_present: str | None = Form(None),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror), once: Once = Depends(form_once), bt: bts.BTForm = Depends(bts.bt_form),
):
    values, error = _parse(db, name, summary, description, partner_id, stage, usage_direction, applicable_types, tags)
    selection, bt_error = bts.solution_selection(bt) if bt.present else ([], None)
    new_field, field_error = sfields.resolve_form(db, field_id or "")
    values["field_id"] = field_id or ""  # 오류로 다시 그릴 때 고른 값을 그대로 (저장은 아래 `new_field`)
    error = error or bt_error or field_error
    if error:
        return _form_page(request, db, values, error=error, bt=bts.form_value(bt))
    if dup := duplicate_warning(db, Solution, name, confirm_dup):
        return _form_page(request, db, values, duplicate=dup, bt=bts.form_value(bt))
    values["field_id"] = new_field
    solution = Solution(**values, created_by_id=user.id, origin_type=ontology.ORIGIN_MANUAL)
    bts.apply_solution(solution, selection)
    db.add(solution)
    db.commit()
    mirror.sync(solution)
    if solution.partner:
        mirror.sync(solution.partner)
    alignment.request(db, solution, user.id, request)  # 합의된 방향이 있으면 정렬 점검을 뒤에 넣는다 (AI 코워크 ③)
    return once.done(notices.redirect(f"/solutions/{solution.id}", "created.solution"))


@router.get("/{solution_id}")
def detail(solution_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    solution = get_or_404(db, Solution, solution_id)
    if candidates.is_candidate(solution):  # 옛 주소·연결된 기록의 링크로 열어도 리서치 메뉴의 화면으로
        return RedirectResponse(candidates.url(solution.id) + (f"?{request.url.query}" if request.url.query else ""), status_code=303)
    return detail_page(request, db, user, solution)


@router.get("/{solution_id}/preview")
def preview(solution_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """한눈판에서 솔루션을 눌렀을 때의 미리보기 조각. 연결 건수·최근 활동은 목록과 같은 `row_info` 라 다른 팀 기록은 세지 않는다."""
    solution = get_or_404(db, Solution, solution_id)
    can = can_delete(user, solution)
    return render(request, "solutions/_preview.html", s=solution, i=row_info(db, "solution", [solution])[solution.id],
                  field_options=sfields.select_options(db, solution), can_delete=can, ask=impact.texts_many(db, "solution", [solution.id])[solution.id] if can else "")


DRAFT_KIND = "solution_draft"
BAD_DRAFT_JOB = "이 솔루션의 AI 초안 작업이 아니에요."


def _draft_job(db: Session, solution: Solution, raw: str, user: User) -> AIJob:
    job = db.get(AIJob, job_id) if (job_id := parse_id(raw)) is not None else None
    if (job is None or job.kind != DRAFT_KIND or (job.input or {}).get("solution_id") != solution.id
            or job.requester_id != user.id):
        raise HTTPException(status_code=400, detail=BAD_DRAFT_JOB)
    return job


@router.post("/{solution_id}/draft", dependencies=[Depends(require_ai_on)])
def start_draft(solution_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    solution = get_or_404(db, Solution, solution_id)
    job = enqueue(db, DRAFT_KIND, {"solution_id": solution.id}, user.id)
    return RedirectResponse(f"/solutions/{solution.id}/edit?draft_job={job.id}", status_code=303)


@router.get("/{solution_id}/edit")
def edit_form(
    solution_id: int, request: Request, draft_job: str = "",
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    solution = get_or_404(db, Solution, solution_id)
    form = {f: getattr(solution, f) for f in FIELDS}
    form["partner_id"] = solution.partner_id or ""
    form["field_id"] = str(solution.field_id) if solution.field_id else ""
    if not draft_job:
        return _form_page(request, db, form, solution)
    job = _draft_job(db, solution, draft_job, user)
    next_url = f"/solutions/{solution.id}/edit?draft_job={job.id}"
    if job.status in ontology.JOB_ACTIVE:
        return _form_page(request, db, form, solution, job=job, position=queue_position(db, job), next=next_url)
    draft = None
    if job.status == "done":
        try:
            draft = SolutionDraft.model_validate_json(job.result)
        except ValueError:
            draft = None
    if draft is None:
        kind = job.shown_error_kind if job.status == "failed" else "bad_output"
        message = job.error if job.error in NO_READABLE_FILES_TEXTS else labels.ERROR_KINDS.get(kind, labels.ERROR_KINDS["unknown"])
        return _form_page(request, db, form, solution, draft_error=message)
    # AI가 비워 보낸 칸은 기존 값을 그대로 둔다
    form.update(summary=draft.summary.strip() or form["summary"],
                description=draft.description.strip() or form["description"],
                tags=_normalize_tags(",".join(draft.tags)) or form["tags"])
    # 사업방식 제안: 저장된 선택에 더해 미리 체크해 보여 준다 (저장은 사용자가 한다. 이미 있는 선택·메모는 지우지 않는다)
    suggested = bts.clean_suggestions(draft.business_types)
    bt = bts.form_value_of(solution)
    bt["business_types"] = [c for c in ontology.BUSINESS_TYPES if c in bt["business_types"] or c in {s["code"] for s in suggested}]
    # 분야 제안: 사용 중인 분야 이름에서 고른 것만 (모르는 이름은 버린다). 이미 분야가 있으면 그대로 두고 제안은 보이기만 한다
    suggested_field = sfields.suggest_id(db, draft.field)
    if suggested_field is not None and not solution.field_id:
        form["field_id"] = str(suggested_field)
    return _form_page(request, db, form, solution, drafted=True, bt=bt, bt_suggest={s["code"]: s["reason"] for s in suggested},
                      field_suggest=suggested_field)


@router.post("/{solution_id}/stage")
def change_stage(
    solution_id: int, stage: str = Form(""), undo: str = Form(""), seen: str = Form(""), change: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror),
):
    solution = get_or_404(db, Solution, solution_id)
    if stage not in labels.STAGES:
        raise HTTPException(status_code=400, detail=BAD_STAGE)
    if candidates.is_candidate(solution):
        raise HTTPException(status_code=400, detail=NO_STAGE)
    if undo:
        guards.hold(db, solution)
    if guards.stage_moved(db, solution, "stage", seen, stage) or history.undo_moved(db, solution, stage, undo, change, user.id):
        return notices.redirect(f"/solutions/{solution_id}", "stage_moved")
    prev = solution.stage
    if solution.stage != stage:  # 같은 단계로 바꾸는 요청은 쓰지 않는다
        solution.stage = stage
        db.commit()
        if undo and history.cancel_stage_round_trip(db, solution, user.id):  # 되돌리기는 취소: 왕복 이력 두 줄을 지운다 (6차 F5)
            db.commit()
        mirror.sync(solution)
    back = f"/solutions/{solution.id}" + (f"?prev={prev}" if prev != stage and not undo else "")  # 알림 옆 "되돌리기" (재비평 3차 F7). 되돌린 결과에는 달지 않는다 (5차 F7: 핑퐁)
    return notices.redirect(back, f"stage{'_undone' if undo else ''}.{stage}")


FIELD_NO_REV = "화면이 오래됐어요. 새로 고친 뒤 다시 시도해 주세요."
FIELD_CANDIDATE = "리서치 자료의 분야는 리서치 메뉴에서 바꿔 주세요."
FIELD_CHANGED = "다른 곳에서 이 솔루션이 바뀌어 옮기지 않았어요. 지금 분야를 확인하고 다시 해 주세요."
FIELD_UNDO_TAKEN = "다른 사람이 분야를 바꿔서 되돌리지 않았어요."
FIELD_UNDO_CHANGED = "다른 곳에서 이 솔루션이 바뀌어 되돌리지 않았어요."


def _field_reply(db: Session, solution: Solution, text: str, status: int = 200, **more) -> JSONResponse:
    """한눈판에 돌려주는 답: 알림 글과 지금 저장된 분야·고침 표시·카드 안 순서 (충돌이어도 화면이 저장된 값에 맞춘다)."""
    found = solution.field
    return JSONResponse({"text": text, **more, "now": {
        "id": solution.id, "rev": guards.rev_of(solution), "field": str(found.id) if found else "",
        "label": (found.name if found.active else f"{found.name} {ontology.SOLUTION_FIELD_INACTIVE}") if found else ontology.SOLUTION_FIELD_NONE,
        "open": found is None or found.active, "order": solution_board.card_order(db, solution.field_id)}}, status_code=status)


@router.post("/{solution_id}/field")
def change_field(
    solution_id: int, field_id: str = Form(""), undo: str = Form(""), seen: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror), rev: Rev = Depends(rev_form),
):
    """한눈판에서 분야만 바꾼다 (끌어 놓기·미리보기의 "수정"·되돌리기, 2026-12-31). 수정 폼과 같은 사람·분야 검사·고침 표시를 쓰고, 답은 JSON 이다.
    고침 표시가 없는 요청은 받지 않고 `_force` 도 쓰지 않는다. 방향 정렬 점검은 부르지 않는다: 단계 바꾸기처럼 분류만 바뀌고, 여러 건을 이어 옮기면 AI 작업이 그만큼 쌓인다.
    `seen` 은 되돌리기를 누른 화면이 알던 분야다: 그 뒤 분야가 또 바뀌었는지, 다른 칸만 바뀌었는지 글을 가른다.
    되돌리면 변경 이력의 왕복 두 줄을 지운다: 단계 되돌리기와 같은 규칙 (고친 때는 되돌린 때 그대로)."""
    solution = get_or_404(db, Solution, solution_id)
    if candidates.is_candidate(solution):
        return JSONResponse({"text": FIELD_CANDIDATE}, status_code=400)
    if not rev.value.strip():
        return _field_reply(db, solution, FIELD_NO_REV, 400)
    if guards.check_rev(solution, Rev(rev.value, False)):
        text = (FIELD_UNDO_CHANGED if seen.strip() == str(solution.field_id or "") else FIELD_UNDO_TAKEN) if undo else FIELD_CHANGED
        return _field_reply(db, solution, text, 409)
    new_field, error = sfields.resolve_form(db, field_id, solution)
    if error:
        return _field_reply(db, solution, str(error), 400)
    before = solution.field
    if new_field == solution.field_id:
        return _field_reply(db, solution, "이미 그 분야에 있어요.")
    solution.field_id = new_field
    db.expire(solution, ["field"])
    try:
        db.commit()
    except HTTPException as e:  # 검사와 저장 사이에 다른 곳이 바꿨거나(409) 쓰기가 밀렸다(503): 저장되지 않았다
        db.rollback()
        return _field_reply(db, solution, FIELD_CHANGED if e.status_code == 409 else str(e.detail), e.status_code)
    if undo and history.cancel_field_round_trip(db, solution, user.id):
        db.commit()
    db.refresh(solution)
    mirror.sync(solution)  # 분야 이름은 이 솔루션의 사본에만 적힌다
    if undo:
        return _field_reply(db, solution, f"‘{solution.name}’의 분야를 되돌렸어요.")
    text = f"‘{solution.name}’ · ‘{solution.field.name}’ 분야로 옮겼어요." if solution.field else f"‘{solution.name}’의 분야를 비웠어요."
    if before is not None and not before.active:
        return _field_reply(db, solution, f"{text} 원래 분야({before.name})는 사용이 꺼져 있어 되돌릴 수 없어요.")
    return _field_reply(db, solution, text, back=str(before.id) if before else "")


@router.post("/{solution_id}")
def update(
    solution_id: int, request: Request,
    name: str = Form(""), summary: str = Form(""), description: str = Form(""),
    partner_id: str = Form(""), stage: str = Form(ontology.STAGE_DEFAULT), usage_direction: str = Form(""),
    applicable_types: str = Form(""), tags: str = Form(""), confirm_dup: str = Form(""), field_id: str | None = Form(None), field_present: str | None = Form(None),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror), rev: Rev = Depends(rev_form), bt: bts.BTForm = Depends(bts.bt_form),
):
    solution = get_or_404(db, Solution, solution_id)
    if candidates.is_candidate(solution):  # 리서치 자료의 폼에는 단계 칸이 없다: 저장된 값을 그대로 둔다
        stage = solution.stage
    values, error = _parse(db, name, summary, description, partner_id, stage, usage_direction, applicable_types, tags)
    # 분야 칸이 폼에 왔는지는 숨은 칸 `field_present` 로 안다 (빈 선택 "" 은 폼 읽기에서 없는 값과 같아진다). 칸이 오지 않으면 그대로 둔다 (옛 화면·API)
    present = field_present is not None or field_id is not None
    new_field, field_error = sfields.resolve_form(db, field_id or "", solution) if present else (solution.field_id, None)
    values["field_id"] = (field_id or "") if present else str(solution.field_id or "")  # 오류로 다시 그릴 때 고른 값 (저장은 아래 `new_field`)
    shown_field = {"field": _field_text(db, new_field)} if present and not field_error else {}
    selection, bt_error = bts.solution_selection(bt) if bt.present else ([], None)  # 사업방식 칸이 오지 않으면 그대로 둔다 (옛 화면·API)
    shown = bts.form_value(bt) if bt.present else None
    typed = {**values, "business_types": bts.form_text(selection)} if bt.present and not bt_error else dict(values)
    typed.update(shown_field)
    stored = {**{f: getattr(solution, f) for f in values}, "business_types": bts.solution_text(solution), "field": sfields.name_of(solution)} if ("business_types" in typed or shown_field) else None
    if conflict := guards.check_rev(solution, rev, values=typed, stored=stored):
        return _form_page(request, db, values, solution, conflict=conflict, bt=shown)
    error = error or bt_error or field_error
    if error:
        return _form_page(request, db, values, solution, error, bt=shown)
    if dup := duplicate_warning(db, Solution, name, confirm_dup, exclude=solution):
        return _form_page(request, db, values, solution, duplicate=dup, bt=shown)
    old_partner = solution.partner
    values["field_id"] = new_field
    for field, value in values.items():
        setattr(solution, field, value)
    db.expire(solution, ["field"])  # 분야를 바꿨으면 관계가 낡은 값을 들고 있지 않게 (지식 사본·상세가 새 분야를 읽는다)
    if bt.present:
        bts.apply_solution(solution, selection)
    db.commit()
    mirror.sync(solution)
    file_texts.retitle(file_texts.folder_of(request.app.state.settings.uploads_dir, "solution", solution.id), solution.name)
    db.refresh(solution)
    resync_related(db, mirror, solution)  # 새 파트너 사본과 활동 기록
    if old_partner is not None and old_partner.id != solution.partner_id:  # 옛 파트너 사본
        db.refresh(old_partner)
        mirror.sync(old_partner)
    alignment.request(db, solution, user.id, request)  # 합의된 방향이 있으면 정렬 점검을 뒤에 넣는다 (AI 코워크 ③)
    return notices.redirect(f"/solutions/{solution.id}", "saved")


def _field_text(db: Session, field_id) -> str:
    found = db.get(SolutionField, field_id) if field_id else None
    return found.name if found is not None else ""


@router.post("/{solution_id}/delete")
def delete(
    solution_id: int, request: Request,
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror),
):
    solution = get_deletable_or_404(db, Solution, solution_id, user)
    activities = activities_linked_to(db, Activity.solutions, solution)
    partner = solution.partner
    review_links = [*solution.bms, *solution.opportunities, *won_solutions.deals_with(db, solution.id)]  # 이 솔루션이 적힌 BM·영업기회 사본 (연결 행은 함께 지워진다)
    names = [f.stored_name for f in solution.files]
    back = "/research/candidates" if candidates.is_candidate(solution) else _list_back(request)
    mirror.remove(solution)
    clear_file_targets(db, "solution", solution.id)
    db.delete(solution)
    db.commit()
    notice = leftovers.after_delete(db, request.app.state.settings.uploads_dir, "solution", solution_id, names)  # 원본과 뽑아 둔 글(자료글.md). 남아도 아래 갱신은 한다
    resync_activities(db, mirror, activities)
    resync_objects(db, mirror, review_links)
    if partner is not None:
        mirror.sync(partner)
    return notices.redirect(back, notice)


def _list_back(request: Request) -> str:
    """지운 뒤 갈 목록: 목록에서 지웠으면 보던 조건(단계·검색·정렬·쪽)을 그대로 둔 목록, 아니면 처음 목록."""
    ref = urlsplit(request.headers.get("referer", ""))
    if ref.netloc != request.url.netloc or ref.path != "/solutions":
        return "/solutions"
    keep = [(k, v) for k, v in parse_qsl(ref.query) if k not in ("notice", "nt", "undo_id", "prev")]
    return "/solutions" + (f"?{urlencode(keep)}" if keep else "")
