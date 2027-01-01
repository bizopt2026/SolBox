"""영업기회 화면: 목록·상세·등록·수정·삭제, 단계 변경, 프로젝트로 전환. 행위 조건은 `app/opportunities.py` 한 곳이다."""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
from datetime import date, datetime
from urllib.parse import urlencode
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.idparse import parse_id, real_ids
from app import business_types as bts, candidates, money, ontology, opportunities as opps, opportunity_ai as oai, relations, teams, ui, visibility
from app import guards, notices, said, won_solutions
from app import alignment, contact_history, history, new_customer, next_step as next_steps, opportunity_sources as sources
from app.db import get_db
from app.guards import Once, Rev, form_once, rev_form
from app.knowledge import KnowledgeMirror, get_mirror
from app.main import render
from app import next_step
from app.models import BM, Customer, CustomerNeed, Opportunity, Project, Solution, User
from app.proposals import display_title
from app.records import pick
from app.redraw import redraws
from app.routers._common import (
    list_filter, next_href,
    get_deletable_or_404, get_or_404, newest_first, duplicate_warning, paginate, resync_objects, search_by_name, sort_rows,
)
from app.ai.gate import require_ai_on
from app import lineage
from app.security import can_delete, require_user

router = APIRouter(prefix="/opportunities")


@redraws
def _form_page(request: Request, db: Session, form: dict, opp: Opportunity | None = None, error: str | None = None, conflict=None, duplicate=None, source: "sources.Source | None" = None, more: bool = False, handover: str = "", dup_ok: bool = False, from_needs=()):
    cid = opps.parse_id(form.get("customer_id"))
    customer = db.get(Customer, cid) if cid is not None else None
    needs = [SimpleNamespace(id=n.id, name=opps.need_label(n)) for n in opps.bundlable_needs(db, cid, opp)]
    return render(
        request, "opportunities/form.html", status_code=409 if conflict else 400 if error else 200, note_max=opps.NOTE_MAX,
        form=form, opp=opp, error=error, conflict=conflict, duplicate=duplicate, handover=handover, dup_ok=dup_ok, source=source, more=more, from_needs=from_needs, customer=customer, customers=search_by_name(db, Customer),
        bms=search_by_name(db, BM), solutions=candidates.choices(db, form.get("solution_ids")), needs=needs, contact_options=opps.contact_choices(db, cid),
        unlinked_needs=opps.unlinked_same_name_needs(db, customer),
        owners=teams.grouped_users(db, keep=opp.owner if opp is not None else None),
    )


def _blank_form(customer_id: str = "", owner_id: int | None = None) -> dict:
    return {"name": "", "customer_id": customer_id, "new_customer": new_customer.Draft(customer_id), "bm_id": "", "memo": "", "need_ids": [], "solution_ids": [], "contact_ids": [], "business_types": [],
            **opps.progress_form(None, owner_id)}


class ProgressForm:
    """폼의 진행 칸 (영업 A). `present` 는 숨은 칸 progress=1 이 왔는지: 없는 옛 화면·API 는 진행 칸을 건드리지 않는다."""

    def __init__(self, progress: str = Form(""), amount: str = Form(""), expected_close: str = Form(""), owner_user_id: str = Form(""),
                 next_step: str = Form(""), next_step_due: str = Form("")):
        self.present = bool(progress)
        self.typed = {"amount": amount.strip(), "expected_close": expected_close.strip(), "owner_user_id": owner_user_id.strip(),
                      "next_step": next_step.strip(), "next_step_due": next_step_due.strip()}

    def parse(self, db: Session, current_owner_id: int | None = None) -> tuple[dict, str | None]:
        t = self.typed
        return opps.parse_progress(db, t["amount"], t["expected_close"], t["owner_user_id"], t["next_step"], t["next_step_due"], current_owner_id)


class WinForm:
    """폼의 수주 확정 칸 ('27 목표). `present` 는 숨은 칸 win=1 이 왔는지: 고치기 폼만 보낸다 (새로 만들 때는 아직 수주가 아니다)."""

    def __init__(self, win: str = Form(""), won_approved_on: str = Form(""), won_amount: str = Form(""), won_approval_ref: str = Form(""),
                 joint_win: str = Form(""), joint_with: str = Form(""), note: str | None = Form(None)):
        self.present, self.note = bool(win), note  # note = 이긴 까닭의 메모. 수주로 바꾸는 화면과 같은 이름이고, 칸이 오지 않은 폼은 적어 둔 메모를 건드리지 않는다
        self.typed = {"won_approved_on": won_approved_on.strip(), "won_amount": won_amount.strip(), "won_approval_ref": won_approval_ref.strip(),
                      "joint_win": bool(joint_win), "joint_with": joint_with.strip()}

    def parse(self, opp: Opportunity) -> tuple[dict, str | None]:
        t = self.typed
        return opps.parse_win(t["won_approved_on"], t["won_amount"], t["won_approval_ref"], t["joint_win"], t["joint_with"],
                              waits=opp.stage == ontology.OPPORTUNITY_STAGE_WON, kept=opp.won_amount)


def _parse(db: Session, name: str, customer_id: str, bm_id: str, memo: str, new: bool = False) -> tuple[dict, str | None]:
    """폼 값을 다듬고 오류 문구를 돌려준다. 고객은 필수이고 BM 은 있으면 등록된 것이어야 한다. `new`: 고객을 저장할 때 함께 만든다 (고객 번호는 아직 비어 있다)."""
    values = {"name": name.strip(), "customer_id": customer_id.strip(), "bm_id": bm_id.strip(), "memo": memo.strip()}
    if not values["name"]:
        return values, opps.NAME_REQUIRED
    cid = opps.parse_id(values["customer_id"])
    if not new and (cid is None or db.get(Customer, cid) is None):
        return values, new_customer.missing(db, opps.CUSTOMER_REQUIRED)
    values["customer_id"] = None if new else cid
    if values["bm_id"]:
        bid = opps.parse_id(values["bm_id"])
        if bid is None or db.get(BM, bid) is None:
            return values, opps.BAD_BM
        values["bm_id"] = bid
    else:
        values["bm_id"] = None
    return values, None


def _submitted(values: dict, need_ids, solution_ids, bt: "bts.BTForm | None" = None, opp: Opportunity | None = None, contact_ids=None) -> dict:
    """오류로 폼을 다시 그릴 때의 값. 사업방식 칸이 안 왔으면 저장된 값(고치기)이나 빈 값(만들기)."""
    shown = ontology.clean_business_types(bt.codes) if bt is not None and bt.present else (opp.business_type_codes if opp is not None else [])
    return {**values, "business_types": shown, "need_ids": [n for i in need_ids if (n := parse_id(i)) is not None],
            "solution_ids": [n for i in solution_ids if (n := parse_id(i)) is not None],
            "contact_ids": [n for i in (contact_ids or []) if (n := parse_id(i)) is not None] if contact_ids is not None else [c.id for c in opp.contacts] if opp is not None else []}


def _today():
    from app.routers.home import today

    return today()


OPP_CONTACT_SHOWN = 3  # 영업기회 상세의 "고객 최근 접촉" 줄 수


STRIP_FORMS = {"next": "할 일 바꾸기", "done": next_steps.FINISH_AND_NEXT, "due": "날짜 바꾸기", "win": "결재일 적기", "amount": "금액 고치기", "joint": "공동 수주 표시하기"}  # 띠 안에서 펴는 폼 (`opportunities/_step_forms.html`). joint 는 결재일 폼을 공동 수주를 적으러 연 것
NO_STEP_YET = "할 일 적기"  # 아직 할 일이 없는 건의 "next" 폼


STRIP_SAYS = {"win": next_steps.Say("수주 확정 내용을 적어요.", "결재한 해의 실적에 들어가요."), "amount": "결재된 금액을 적어요.",
              "joint": next_steps.Say("함께 수주한 곳을 적어요.", "\"공동 수주\"를 켜면 공동 수주 실적에도 들어가요."), "next": next_steps.Say("할 일을 적어요.", "날짜까지 적으면 그날 홈에서 먼저 보여요.")}  # 수주 확정 칸을 편 폼의 문장


def _asked_form(request: Request, opp: Opportunity) -> str:
    """주소의 `?do=` 가 펴 달라는 폼 (목록·홈과 마무리 카드의 링크). 지금 단계에 맞지 않으면 무시한다."""
    asked = request.query_params.get("do", "") if request.method == "GET" else ""
    going = opp.stage in ontology.OPPORTUNITY_OPEN_STAGES
    fits = {"next": going, "done": going and bool(opp.next_step), "due": going and bool(opp.next_step), "win": opp.stage == ontology.OPPORTUNITY_STAGE_WON, "amount": opp.stage == ontology.OPPORTUNITY_STAGE_WON}
    fits["joint"] = fits["win"]
    return asked if fits.get(asked) else ""


@redraws
def _detail_page(request: Request, db: Session, user: User, opp: Opportunity, error: str | None = None, status_code: int | None = None, **extra):
    now = _today()
    touch = opps.last_touches(db, [opp])[opp.id]
    from app.routers.team_chat import view_for

    ns = strip = next_steps.for_opportunities(db, user, [opp], now).get(opp.id)  # strip: 폼을 펴기 전의 할 일 (알림의 "다음은 …" 이 쓴다)
    # 띠가 이미 말한 까닭(날짜 지남, 할 일 없음)은 빼고, 남은 까닭만 띠의 작은 글로 보인다
    stale_rest = [opps.stale_text(code, opp, now, touch) for code in opps.stale_reasons(opp, now, touch) if ns is None or code not in ("overdue", "no_next") and not (code == "close_past" and ns.code == "negotiating")]
    ns_open = extra.pop("ns_open", "") or _asked_form(request, opp)
    why_open, ns_open = ns_open, "win" if ns_open == "joint" else ns_open  # 공동 수주를 적으러 열어도 폼은 결재일 폼 하나다
    if ns is not None and ns_open:
        # 폼을 펴서 열면 그 폼만 띠에 놓는다: 파란 버튼은 하나이고, 충돌로 그 사이 띠가 바뀌었어도 쓴 값은 그대로
        label = next_steps.amount_label(opp.won_amount) if ns_open == "amount" else NO_STEP_YET if ns_open == "next" and not opp.next_step else STRIP_FORMS[why_open]
        if why_open in STRIP_SAYS and (why_open == "joint" or ns.primary is None or ns.primary.form != ns_open) and not (ns_open == "next" and opp.next_step):  # 띠가 다른 일을 권하던 중이면 문장도 편 폼의 것으로
            ns = replace(ns, text=STRIP_SAYS[why_open])
        ns = replace(ns, primary=next_steps.Action(label, f"/opportunities/{opp.id}?do={ns_open}#next-step", form=ns_open), secondary=None, note="")

    if ns is not None and opp.stage in ontology.OPPORTUNITY_OPEN_STAGES:
        ns = replace(ns, note="")  # 언제 누르는지는 버튼이 말한다 (모양 규칙 7-9 가: 옆 버튼과 같은 말은 적지 않는다). 수주한 건의 확인할 말은 둔다
    win_tasks = next_steps.won_state(db, user, opp) if opp.stage == ontology.OPPORTUNITY_STAGE_WON else []
    from app import pipeline_stats as ps

    told = said.for_opportunity(request, db, user, opp, strip, win_tasks, now) if not error else {}
    return render(
        request, "opportunities/detail.html", status_code=status_code or (400 if error else 200), **extra, **told, chat=view_for(request, db, user, "opportunity", opp),
        opp=opp, error=error, write_href=f"/activities/new?opportunity_id={opp.id}&customer_id={opp.customer_id}", **(related := relations.without_strip_actions(relations.page_related(db, opp, user), ns)), cards={c.key: c for c in related["main"]}, ns=ns, won_amount_first=opps.won_amount_first, WON_GUESS=opps.WON_GUESS, ns_open=ns_open, stale_rest=stale_rest, flow_steps=next_steps.flow(db, user, opp),
        win_tasks=win_tasks, won_sols=won_solutions.shown(db, opp),
        can_delete=can_delete(user, opp), can_convert=opps.can_convert(opp), meta=ui.stamp_info(db, opp),
        close_reason=opps.close_reason_label(opp), today=now, money=money, came_from=sources.origin_of(db, opp),
        decision_gaps=opps.decision_gaps(db, opp, now),
        history=opps.history_rows(db, opp, now), history_shown=opps.HISTORY_SHOWN, open_fus=opps.open_follow_ups(opp),
        quick=_stored_form(db, opp), owners=teams.grouped_users(db, keep=opp.owner), quick_undo=opps.quick_undo(opp, request.query_params.get("did", "") if request.method == "GET" else "", user),
        checks=oai.check_view(opp), ai_job=oai.pending_job(db, opp.id), insight=(insight := oai.latest_insight(db, opp.id)), ai_failed=oai.failed_review(db, opp.id, insight),
        ai_rows=oai.suggestion_rows(db, opp, insight, now),
        step_dates={s: ui.short_date(d, now) for s, d in opps.stage_dates(opp).items()},
        step_skipped=opps.skipped_stages(opp),  # 단계 이력에 없는 지난 단계만 "건너뜀" (8차 비평 F1; 확인 0개는 "확인 0/n" 으로만)
        contact=contact_history.history(db, opp.customer, limit=OPP_CONTACT_SHOWN, outside=opp) if opp.customer else ([], 0),  # 그 고객의 최근 접촉 (6차 F4)
        last_touch=touch,
        origin=lineage.origins(db, user, [opp])[opp.id] if opp.stage == lineage.WON else None, amount_note=lineage.amount_notes(db, user, [opp]).get(opp.id), origin_shown=lineage.SHOWN, late_solutions=ps.added_after_win(db, opp, user) if opp.stage == lineage.WON else [], origin_day=lineage.activity_day, proposal_title=display_title,
    )


def _board_undo(db: Session, request: Request, user: User):
    """보드에서 단계를 옮긴 직후의 "되돌리기" 대상 (6차 F16): (영업기회, 이전 단계, 단계 이력 번호) 또는 None. 틀린 값은 무시."""
    oid, prev = parse_id(request.query_params.get("undo_id", "")), request.query_params.get("prev", "")
    if oid is None or prev not in ontology.OPPORTUNITY_STAGES:
        return None
    opp = db.get(Opportunity, oid)
    if opp is None or opp.stage == prev or (opps.needs_reason(prev) and opps.just_left(db, opp, prev, user.id) is None):
        return None
    change = opps.undo_from(db, opp, prev, user.id)
    return (opp, prev, change) if change is not None and not said.stage_kept(db, opp, user) else None


def _late_follow_ups(db: Session, user: User, who: str, now: date) -> dict | None:
    """"날짜 지남" 으로 거른 영업기회 아래의 한 줄: 활동 기록에서 나온 지난 할 일은 여기 없다고 알리고 그 목록으로 보낸다 (2027-01-01 처음 쓰는 사람 시험).
    담당 고르기를 따라가고, 누르면 열리는 목록과 같은 셈이다 (볼 수 있는 활동 기록의 것만). 없으면 None."""
    from app.models import Activity, FollowUp
    from app.routers.follow_ups import _view_condition

    view = who or "all"
    n = db.scalar(select(func.count(FollowUp.id)).join(Activity, FollowUp.activity_id == Activity.id).where(_view_condition(view, user), FollowUp.due < now))
    return {"n": n, "href": f"/follow-ups?view={view}&status=overdue"} if n else None


@router.get("")
def list_opportunities(
    request: Request, q: str = "", stage: str = "", page: str = "1", who: str = "", stale: str = "", ai: str = "", align: str = "", view: str = "", moved: str = "", pick: str = "",
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    found = search_by_name(db, Opportunity, q, Customer.name, joins=(Opportunity.customer,),
                           loaders=(selectinload(Opportunity.customer), selectinload(Opportunity.owner).selectinload(User.team)))
    found.sort(key=lambda o: (o.updated_at, o.id), reverse=True)  # 기본(최근 수정순)
    found, flt = list_filter(db, request, "opportunity", sort_rows(request, "opportunity", found, db=db))
    found, type_tabs, type_now = bts.type_tabs(request, found, lambda o: o.business_type_codes)
    now = _today()
    contacts = opps.activity_touches(db, found)  # 목록·보드의 "마지막 접촉" = 활동 기록 일자만 (6차 F4, 8차 F2)
    touches = opps.last_touches(db, found, contacts)  # 멈춘 사유의 기준일 (활동이 없으면 만든 날)
    care = {o.id: opps.stale_reasons(o, now, touches[o.id]) for o in found}  # 멈춘 까닭 (걸러 보기 칩과 줄의 글)
    care_in = {"1": lambda o: bool(care[o.id]), **{c: (lambda o, c=c: opps.care_chip(care[o.id]) == c) for c in ontology.OPPORTUNITY_CARE_CHIPS}}  # "1" 은 까닭이 하나라도 있는 건 모두 (홈의 "챙겨야 할 건")
    if ui.current_sort(request) == ontology.LIST_SORTS["opportunity"][0][0]:
        # 기본 순서는 진행 중이 위이고 급한 건부터 (2027-01-01), 같으면 최근 수정순 (닫힌 수주·실패·보류가 맨 위에 오지 않게. UX 2순위 2026-11-27)
        found.sort(key=lambda o: opps.urgent_key(o, now, touches[o.id]))
    stale = stale if stale in care_in else ""
    before_care = found  # 칩마다의 건수는 그 칩으로 바꿔 눌렀을 때 나오는 줄 수다: 지금 켜진 칩만 빼고 센다
    if stale:
        found = [o for o in found if care_in[stale](o)]
    ai_all = oai.pending_counts(db, [o.id for o in before_care])  # 반영 대기 AI 제안 수 (영업 B)
    ai_on = ai == "1"
    if ai_on:
        found = [o for o in found if ai_all.get(o.id)]
    off_ids = alignment.misaligned_ids(db, "opportunity")  # 정렬 점검의 최신 판단이 "방향 밖" (AI 코워크 ③)
    align_on = align == "off"
    align_n = sum(1 for o in found if o.id in off_ids)
    if align_on:
        found = [o for o in found if o.id in off_ids]
    moved_ids = opps.week_moved_ids(db, now)  # 이번 주(최근 7일) 단계가 바뀌었거나 새로 생긴 건 (5차 F21)
    moved_on = moved == "week"
    moved_n = sum(1 for o in found if o.id in moved_ids)
    if moved_on:
        found = [o for o in found if o.id in moved_ids]
    stages = ontology.OPPORTUNITY_OPEN_STAGES if stage == ontology.OPPORTUNITY_FILTER_OPEN else (stage,) if stage in ontology.OPPORTUNITY_STAGES else ontology.OPPORTUNITY_STAGES
    stage = stage if len(stages) < len(ontology.OPPORTUNITY_STAGES) else ""  # 틀린 값은 전체
    counted = [o for o in found if o.stage in stages]  # 담당 칩의 수도 고른 단계 안에서 센다: 누르면 나오는 줄 수와 같게
    who_n, who_total = opps.who_counts(counted, user), len(counted)
    found, who = opps.who_filter(found, user, who)
    who_choices = [c for c in ontology.OPPORTUNITY_WHO if c[0] != "team" or user.team_id is not None]
    who_tabs = ui.seg_tabs(request, "who", who_choices, who_n, who, who_total)
    board_rows = list(found)  # 보드는 단계 탭을 쓰지 않는다 (영업 C)
    counts = Counter(o.stage for o in found)  # 구분 탭의 건수: 검색어·걸러 보기를 적용한 목록 기준
    counts[ontology.OPPORTUNITY_FILTER_OPEN] = sum(counts[c] for c in ontology.OPPORTUNITY_OPEN_STAGES)
    total = len(found)
    found = [o for o in found if o.stage in stages]
    pg = paginate(found, page)
    # 단계는 목록 위 "건수 고르기" 한 줄에서 고른다 (2027-01-01: 탭 줄과 합계 줄을 하나로). 진행 중·실패·보류는 "조건 고르기" 안
    tabs = ui.seg_tabs(request, "stage", [(ontology.OPPORTUNITY_FILTER_OPEN, "진행 중"), *ontology.OPPORTUNITY_STAGES.items()], counts, stage, total)
    cells = opps.stage_cells(tabs, board_rows)
    other_tabs = [t for t in tabs if t.code and t.code not in ontology.OPPORTUNITY_FLOW and (t.count or t.active)]
    rest = [o for o in before_care if (not ai_on or ai_all.get(o.id)) and (not align_on or o.id in off_ids) and (not moved_on or o.id in moved_ids)]
    rest = [o for o in opps.who_filter(rest, user, who)[0] if o.stage in stages]
    keep = [(k, v) for k, v in request.query_params.multi_items() if k not in ("stale", "page", "notice", "nt", "undo_id", "prev")]
    from urllib.parse import urlencode

    care_chips = [{"label": label, "count": sum(1 for o in rest if care_in[c](o)), "on": stale == c, "href": ("/opportunities?" + urlencode(keep + ([] if stale == c else [("stale", c)]))).rstrip("?")}
                  for c, label in [(c, label) for c, (label, _) in ontology.OPPORTUNITY_CARE_CHIPS.items()] + ([("1", "챙겨야 할 건")] if stale == "1" else [])]
    care_chips = [c for c in care_chips if c["count"] or c["on"]]  # 0건이면 그리지 않는다
    fu_late = _late_follow_ups(db, user, who, now) if stale == "late" and not (q.strip() or flt or type_now or ai_on or align_on or moved_on) else None
    picking = pick == "won" and view != "board"  # 홈 처음 안내의 "수주로 바꾸기"로 온 때: 줄마다 "수주로 바꾸기"
    keep_ai = [(k, v) for k, v in request.query_params.multi_items() if k not in ("ai", "page", "notice", "nt", "undo_id", "prev")]
    ai_href = ("/opportunities?" + urlencode(keep_ai + ([] if ai_on else [("ai", "1")]))).rstrip("?")
    ai_n = sum(1 for o in found if ai_all.get(o.id))
    keep_al = [(k, v) for k, v in request.query_params.multi_items() if k not in ("align", "page", "notice", "nt", "undo_id", "prev")]
    align_href = ("/opportunities?" + urlencode(keep_al + ([] if align_on else [("align", "off")]))).rstrip("?")
    keep_mv = [(k, v) for k, v in request.query_params.multi_items() if k not in ("moved", "page", "notice", "nt", "undo_id", "prev")]
    moved_href = ("/opportunities?" + urlencode(keep_mv + ([] if moved_on else [("moved", "week")]))).rstrip("?")
    board = view == "board"
    columns = opps.board_columns(board_rows, now, opps.week_moves(db, now)) if board else []
    nexts = {} if board else next_step.for_opportunities(db, user, pg.items, now)  # 그리는 줄만 한 번에. 보드 카드는 적어 둔 할 일만 말한다
    why = {o.id: {c: opps.stale_text(c, o, now, touches[o.id]) for c in opps.stale_reasons(o, now, touches[o.id])} for o in pg.items}  # 표: 까닭마다 그 칸에서 글자로 말한다
    # 보드 카드의 둘째 줄: 할 일 줄이 이미 말한 까닭(날짜 지남, 할 일 없음)은 뺀다. 걸러 보기와 건수는 모든 까닭 그대로다
    shown_stale = {o.id: [opps.stale_text(c, o, now, touches[o.id]) for c in opps.stale_reasons(o, now, touches[o.id]) if c not in ("overdue", "no_next")]
                   for o in (board_rows if board else [])}
    view_qs = urlencode([(k, v) for k, v in request.query_params.multi_items() if k in opps.BOARD_QS_KEYS])
    common = dict(view_qs=view_qs, board=board)
    common |= dict(nexts=nexts, next_href=next_href, fu_late=fu_late)
    if board:
        undo_opp, closed = _board_undo(db, request, user), opps.recent_closes(board_rows, now, db)
        open_stage = (undo_opp[1] if undo_opp and undo_opp[1] in ontology.OPPORTUNITY_OPEN_STAGES else "closed" if undo_opp and closed else "") or next((col["stage"] for col in columns if col["n"]), "closed" if closed else columns[0]["stage"])  # 휴대폰에서 먼저 펴는 단계
        return render(request, "opportunities/board.html", pg=pg, q=q.strip(), flt=flt, type_tabs=type_tabs, type_now=type_now,
                      who_tabs=who_tabs, who=who, stale_on=bool(stale), care_chips=care_chips,
                      stale=shown_stale, touches=contacts, today=now, money=money, ai_counts=ai_all, ai_on=ai_on, ai_href=ai_href, ai_n=ai_n,
                      columns=columns, closed=closed, open_stage=open_stage,
                      hold_n=sum(1 for o in board_rows if o.stage == "hold"), undo_opp=undo_opp, **common)
    return render(request, "opportunities/list.html", **common, pg=pg, q=q.strip(), stage=stage, flt=flt, cells=cells, other_tabs=other_tabs, type_tabs=type_tabs, type_now=type_now,
                  who_tabs=who_tabs, who=who, stale_on=bool(stale), care_chips=care_chips, picking=picking,
                  why=why, touches=contacts, today=now, money=money, ai_counts=ai_all, ai_on=ai_on, ai_href=ai_href, ai_n=ai_n,
                  align_on=align_on, align_n=align_n, align_href=align_href, off_ids=off_ids,
                  moved_on=moved_on, moved_n=moved_n, moved_href=moved_href, moved_ids=moved_ids)


@router.get("/analysis")
def analysis(request: Request, period: str = "", team: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)):
    """영업기회 분석 (영업 C): 기간·팀을 골라 수주율·단계 체류·전환·월별·사유·팀별 비교. 숫자 정의는 `app/pipeline_stats.py` 한 곳."""
    from app import pipeline_stats as ps

    team_list, see_all = _analysis_teams(db, user)
    team_key = ps.TEAM_NONE if team == ps.TEAM_NONE else next((t.id for t in team_list if str(t.id) == team), None)  # 없는 팀은 전체
    if team_key is None and not see_all:  # 다른 팀 기록을 못 보는 사람에게는 "전체" 가 없다: 내 팀 (팀 보기 범위 2026-12-11)
        team_key = user.team_id if user.team_id is not None else ps.TEAM_NONE
    now = _today()
    stats = ps.compute(db, period, team_key, now)

    def href(p: str, t) -> str:
        pairs = ([("period", p)] if p != ps.PERIOD_DEFAULT else []) + ([("team", str(t))] if t is not None else [])
        return "/opportunities/analysis" + (("?" + urlencode(pairs)) if pairs else "")

    period_tabs = [ui.SegTab(code, label, None, href(code, team_key), code == stats["period"]) for code, label in ps.PERIODS.items()]
    team_tabs = [ui.SegTab("", "전체", None, href(stats["period"], None), team_key is None)] if see_all else []
    team_tabs += [ui.SegTab(str(t.id), t.name, None, href(stats["period"], t.id), team_key == t.id) for t in team_list]
    team_tabs.append(ui.SegTab(ps.TEAM_NONE, ps.NO_TEAM, None, href(stats["period"], ps.TEAM_NONE), team_key == ps.TEAM_NONE))
    if not team_list and team_key is None:  # 팀이 하나도 없으면 "전체 | 팀 없음" 은 뜻이 없다 (6차 F13)
        team_tabs = []
    from app.ai import pipeline_tasks

    team_raw = "" if team_key is None else str(team_key)
    ai_job, ai_done = pipeline_tasks.find_jobs(db, stats["period"], team_raw)
    team_name = "전체" if team_key is None else (ps.NO_TEAM if team_key == ps.TEAM_NONE else next(t.name for t in team_list if t.id == team_key))
    now_pipe = ps.current_pipeline(db, team_key, now)  # 기간과 상관없는 지금 (6차 비평 F29)
    # 위 숫자를 누르면 그 단계의 표로: 표에서 같은 팀만 볼 수 있을 때만 (전체, 내 팀). 다른 팀을 골랐으면 글로만 보인다 (누른 곳의 건수가 다르지 않게)
    now_who = "" if team_key is None else "&who=team" if team_key == user.team_id else None
    won = ps.wins(db, user, stats["period"], team_key, now)  # 이긴 건의 솔루션 조합과 출발점 (2027-01-01). AI 해석에 주는 숫자(stats)에는 넣지 않는다
    wins = {"combos": ps.combos(db, won, user), "rows": won[:ps.WINS_SHOWN], "origins": lineage.origins(db, user, won[:ps.WINS_SHOWN]), "gaps": {i: n for i, n in lineage.amount_notes(db, user, won).items() if n.sure},
            "names": {o.id: o.name for o in won}, "shown": ps.COMBOS_SHOWN, "amount": ps.won_amount, "day": lineage.activity_day}
    return render(request, "opportunities/analysis.html", wins=wins, stats=stats, chart=ps.month_chart(stats["months"]), chart_narrow=ps.month_chart(stats["months"], width=340, height=230), period_tabs=period_tabs, now_pipe=now_pipe,
                  team_tabs=team_tabs, team_key=team_key, team_name=team_name, money=money, generated=datetime.now(), today=now, now_who=now_who, read=ps.readings(stats, now_pipe),
                  team_raw=team_raw, ai_job=ai_job, ai_done=ai_done)


def _analysis_url(period: str, team_raw: str) -> str:
    from app import pipeline_stats as ps

    pairs = ([("period", period)] if period != ps.PERIOD_DEFAULT else []) + ([("team", team_raw)] if team_raw else [])
    return "/opportunities/analysis" + (("?" + urlencode(pairs)) if pairs else "")


def _analysis_teams(db: Session, user: User) -> tuple[list, bool]:
    """분석 화면의 팀 탭: 모든 팀 기록을 보는 사람은 모든 팀과 "전체", 아니면 내 팀만 (팀이 정해지지 않은 기록의 "팀 없음" 탭은 모두에게)."""
    team_list = teams.ordered(db)
    if not team_list or visibility.sees_all(user):  # 팀이 없으면 모든 기록이 팀 없는 기록이라 예전과 같다
        return team_list, True
    return [t for t in team_list if t.id == user.team_id], False


def _analysis_params(db: Session, user: User, period: str, team: str) -> tuple[str, str]:
    from app import pipeline_stats as ps

    period = period if period in ps.PERIODS else ps.PERIOD_DEFAULT
    if team == ps.TEAM_NONE:
        return period, team
    team_list, see_all = _analysis_teams(db, user)
    team = team if team.isdigit() and any(str(t.id) == team for t in team_list) else ""
    if not team and not see_all:  # AI 해석 작업은 거르지 않고 세므로 볼 수 있는 팀으로만 (화면과 같은 규칙)
        team = str(user.team_id) if user.team_id is not None else ps.TEAM_NONE
    return period, team


@router.post("/analysis/ai", dependencies=[Depends(require_ai_on)])
def start_insight(period: str = Form(""), team: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db)):
    """[AI 해석 받기] (영업 C): 지금 고른 기간·팀의 숫자를 AI가 읽고 해석을 쓴다. 같은 기간·팀 작업이 있으면 그것을 기다린다."""
    from app.ai import pipeline_tasks
    from app.ai.queue import enqueue

    period, team_raw = _analysis_params(db, user, period, team)
    url = _analysis_url(period, team_raw)
    running, _ = pipeline_tasks.find_jobs(db, period, team_raw)
    if running is not None:
        return notices.redirect(url, "ai_insight_waiting")
    enqueue(db, pipeline_tasks.JOB_KIND, {"period": period, "team": team_raw}, user.id, 0)
    return notices.redirect(url, "ai_insight_started")


@router.get("/analysis/ai/progress")
def insight_progress(request: Request, period: str = "", team: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)):
    from app.ai import pipeline_tasks

    period, team_raw = _analysis_params(db, user, period, team)
    running, _ = pipeline_tasks.find_jobs(db, period, team_raw)
    if running is None:
        return Response("끝났어요.", headers={"HX-Refresh": "true"})
    return render(request, "opportunities/_insight_job.html", job=running, period=period, team_raw=team_raw)


@router.get("/new")
def new_form(
    request: Request, customer_id: str = "", need_id: list[str] = Query([]), solution_id: list[str] = Query([]),
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    cid = opps.parse_id(customer_id)
    form = _blank_form(str(cid) if cid is not None and db.get(Customer, cid) is not None else "", user.id)  # 없는 고객 번호는 무시한다
    source = sources.find(db, user, request.query_params)  # 제안에서 만들기 (`?proposal_id=`). 없거나 볼 수 없는 번호는 무시한다
    if source is not None:
        if source.blocked:
            return notices.redirect(*source.blocked)
        form.update({k: v for k, v in source.form.items() if k != "customer_id" or not form["customer_id"]})  # 이미 고른 고객은 그대로
        form["new_customer"] = new_customer.offer(db, source.customer_name) if source.customer_name and not form["customer_id"] else new_customer.Draft(form["customer_id"])
        return _form_page(request, db, form, source=source)
    asked = {n for raw in need_id if (n := opps.parse_id(raw)) is not None}
    if needs := [n for n in opps.bundlable_needs(db, opps.parse_id(customer_id)) if n.id in asked]:
        form["need_ids"], need = [n.id for n in needs], needs[0]  # 고객 니즈·활동 기록에서 만들기: 그 니즈들을 체크해 둔다 (그 고객의, 아직 묶이지 않은 니즈일 때만)
        # 이름 칸도 비워 두지 않는다: 니즈 첫 줄을 고쳐 쓰면 된다. 고객 이름은 화면마다 따로 붙으므로 넣지 않는다 (베타 점검 1·4차 2026-11-27)
        form["name"] = ui.first_line(need.content, 40)
    # 니즈와 솔루션 맞춰 보기에서 만들기 (`matching.py`): 그 솔루션을 골라 둔다 (함께 수주된 조합이면 여럿). 리서치 자료·없는 번호는 무시한다
    if picked := [s.id for raw in dict.fromkeys(solution_id[:10]) if (s := candidates.get_solution(db, opps.parse_id(raw))) is not None]:
        form["solution_ids"] = picked
    return _form_page(request, db, form, from_needs=needs)


@router.post("")
def create(
    request: Request,
    name: str = Form(""), customer_id: str = Form(""), bm_id: str = Form(""), memo: str = Form(""),
    need_ids: list[str] = Form([]), solution_ids: list[str] = Form([]), confirm_dup: str = Form(""),
    contact_ids: list[str] = Form([]), contact_field: str = Form(""), proposal_id: str = Form(""), from_bm_id: str = Form(""), reload: str = Form(""),
    bid_notice_id: str = Form(""), dept_opportunity_id: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror), once: Once = Depends(form_once), bt: bts.BTForm = Depends(bts.bt_form),
    pf: ProgressForm = Depends(), typed: new_customer.Typed = Depends(new_customer.typed),
):
    given = {"proposal_id": proposal_id, "from_bm_id": from_bm_id, "bid_notice_id": bid_notice_id, "dept_opportunity_id": dept_opportunity_id}
    source = sources.find(db, user, given)
    if source is not None and source.blocked:  # 두 화면에서 따로 눌렀거나 그 사이 이어졌다: 새로 만들지 않고 이어진 곳으로
        return once.done(notices.redirect(*source.blocked))
    nc = new_customer.read(db, customer_id, typed.name, typed.seen, button="영업기회 만들기")
    values, error = _parse(db, name, customer_id, bm_id, memo, new=nc.wanted)
    form = {**_submitted(values, need_ids, solution_ids, bt, contact_ids=contact_ids), **(pf.typed if pf.present else opps.progress_form(None, user.id)),
            "customer_id": nc.pick, "new_customer": nc}
    if reload:  # "고른 고객의 니즈와 담당자 불러오기": 저장하지 않고 적은 내용 그대로 다시 그린다 (스크립트 없이도 한 쪽에서 끝나게)
        return _form_page(request, db, form, source=source, more=True)
    error = nc.error or error or (bts.codes_problem(bt.codes) if bt.present else None)
    progress, problem = pf.parse(db) if pf.present else ({"owner_user_id": user.id}, None)
    error = error or problem
    if sources.asked(given) and source is None:
        error = error or sources.GONE
    elif source is not None and source.customer_id is not None and source.customer_id != values["customer_id"]:
        error = error or sources.CUSTOMER_FIXED
    if error:
        return _form_page(request, db, form, error=error, source=source)
    if dup := duplicate_warning(db, Opportunity, name, confirm_dup):
        return _form_page(request, db, form, duplicate=dup, source=source)
    if nc.wanted:  # 다른 칸의 검사가 모두 끝난 뒤에 만든다: 아래에서 하나라도 실패하면 고객도 함께 되돌린다
        customer, problem = nc.make(db, user)
        if problem:
            db.rollback()
            return _form_page(request, db, form, error=problem, source=source)
        values["customer_id"] = customer.id
    opp = Opportunity(**values, **progress, business_types=",".join(ontology.clean_business_types(bt.codes)) if bt.present else "", created_by_id=user.id,
                      **({"stage": source.stage} if source is not None and source.stage else {}))
    db.add(opp)
    db.flush()
    if source is not None and not source.link(db, opp):  # 그 사이 다른 요청이 먼저 이었다: 방금 만든 것은 되돌린다
        db.rollback()
        again = sources.find(db, user, given)
        return once.done(notices.redirect(*(again.blocked if again is not None and again.blocked else ("/opportunities", "opp_from_blocked"))))
    if error := opps.apply_needs(db, opp, need_ids):
        db.rollback()
        return _form_page(request, db, form, error=error, source=source)
    opp.solutions = pick(db, Solution, solution_ids)
    opps.apply_contacts(db, opp, contact_ids)
    db.commit()
    db.refresh(opp)
    mirror.sync(opp)
    resync_objects(db, mirror, opps.dependents(db, opp))
    alignment.request(db, opp, user.id, request)  # 합의된 방향이 있으면 정렬 점검을 뒤에 넣는다 (AI 코워크 ③)
    return once.done(notices.redirect(f"/opportunities/{opp.id}", source.notice if source is not None and source.notice != "created" else "created.opportunity"))


@router.post("/bulk-stage")
def bulk_stage(
    request: Request, ids: list[int] = Form(default=[]), stage: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror),
):
    """목록의 "여러 개 고르기" (4차 개선): 고른 영업기회들의 단계를 한 번에. 수주·실패는 사유 화면을 거쳐야 하므로 받지 않는다.
    이미 그 단계인 건은 건드리지 않는다. 바꾼 건마다 이력은 guards 가 남기고, 사본과 고객·BM 사본을 갱신한다."""
    if opps.stage_problem(stage) or opps.needs_reason(stage) or not ids:
        return notices.redirect("/opportunities", "opp_bulk_none")
    # 볼 수 없는 영업기회(다른 팀)는 번호가 와도 건드리지 않는다: 주소로 열면 404 인 기록 (2026-12-15 검토)
    rows = [o for o in visibility.visible_rows(db, user, db.scalars(select(Opportunity).where(Opportunity.id.in_(real_ids(ids)[:200])))) if o.stage != stage]
    if not rows:
        return notices.redirect("/opportunities", "opp_bulk_none")
    for o in rows:
        opps.apply_stage(o, stage)
    db.commit()
    for o in rows:
        mirror.sync(o)
    resync_objects(db, mirror, [x for o in rows for x in (o.customer, o.bm)])
    return notices.redirect("/opportunities", f"opp_bulk_stage.{stage}")


@router.get("/{opportunity_id}")
def detail(opportunity_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    return _detail_page(request, db, user, get_or_404(db, Opportunity, opportunity_id))


def _stored_form(db: Session, opp: Opportunity) -> dict:
    """저장된 값으로 채운 폼 값: 수정 화면과 바로 고치기가 같은 것을 쓴다."""
    return {"name": opp.name, "customer_id": opp.customer_id, "bm_id": opp.bm_id or "", "memo": opp.memo, "business_types": opp.business_type_codes,
            "need_ids": [n.id for n in opps.needs_of(db, opp)], "solution_ids": [s.id for s in opp.solutions], "contact_ids": [c.id for c in opp.contacts], **opps.progress_form(opp), **opps.win_form(opp), "close_note": opp.close_note or ""}


@router.get("/{opportunity_id}/edit")
def edit_form(opportunity_id: int, request: Request, need_id: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)):
    opp = get_or_404(db, Opportunity, opportunity_id)
    form = _stored_form(db, opp)
    # 활동 기록의 "영업기회에 붙이기" (UX 2026-12-02 F12): 같은 고객의 아직 묶이지 않은 니즈면 미리 체크해 둔다 (저장해야 묶인다, 틀린 값은 무시)
    nid = opps.parse_id(need_id)
    need = db.get(CustomerNeed, nid) if nid is not None else None
    if need is not None and need.customer_id == opp.customer_id and need.opportunity_id is None and need.id not in form["need_ids"]:
        form["need_ids"] = [*form["need_ids"], need.id]
        return _form_page(request, db, form, opp, more=True)  # 미리 체크한 니즈가 보이게 "이어진 것"을 펴서 연다
    return _form_page(request, db, form, opp, more=request.query_params.get("open") == "links")  # 상세의 "고객 니즈 고르기" 로 왔으면 그 칸이 든 묶음을 편다


@router.post("/{opportunity_id}")
def update(
    opportunity_id: int, request: Request,
    name: str = Form(""), customer_id: str = Form(""), bm_id: str = Form(""), memo: str = Form(""),
    need_ids: list[str] = Form([]), solution_ids: list[str] = Form([]), confirm_dup: str = Form(""),
    contact_ids: list[str] = Form([]), contact_field: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror), rev: Rev = Depends(rev_form), bt: bts.BTForm = Depends(bts.bt_form),
    pf: ProgressForm = Depends(), wf: WinForm = Depends(), quick: str = Form(""), confirm_hand: str = Form(""),
):
    """수정 화면과 상세의 "핵심 정보에서 바로 고치기"(`quick` = 고친 칸 이름)가 함께 쓰는 저장. `quick` 은 저장한 뒤 돌아갈 자리만 정한다.
    담당을 다른 팀 사람으로 바꿔 내가 볼 수 없게 되면 저장하기 전에 한 번 묻고(`confirm_hand`), 저장한 뒤에는 목록으로 간다."""
    opp = get_or_404(db, Opportunity, opportunity_id)
    before_quick = opps.stored_text(opp, quick) if quick in opps.QUICK_FIELDS else None
    values, error = _parse(db, name, customer_id, bm_id, memo)
    values["memo"] = opps.same_lines(values["memo"], opp.memo)
    form = {**_submitted(values, need_ids, solution_ids, bt, opp, contact_ids if contact_field else None), **(pf.typed if pf.present else opps.progress_form(opp)),
            **(wf.typed if wf.present else opps.win_form(opp)), "close_note": opp.close_note or ""}
    win_note = opps.same_lines(wf.note.strip(), opp.close_note) if wf.present and wf.note is not None and opp.stage == ontology.OPPORTUNITY_STAGE_WON else None
    typed = {**values, "business_types": ontology.business_types_text(bt.codes)} if bt.present else dict(values)
    stored = {**{f: getattr(opp, f) for f in values}, "business_types": ontology.business_types_text(opp.business_types)}
    if pf.present:  # 진행 칸도 견준다 (담당은 이름표가 없는 번호 칸이라 diff_fields 가 건너뛴다)
        typed.update(pf.typed)
        stored.update(opps.progress_form(opp))
    if wf.present:  # 수주 확정 칸도 견준다 (공동 수주 체크는 예/아니요 글로)
        typed.update({**wf.typed, "joint_win": "예" if wf.typed["joint_win"] else "아니요"})
        stored.update({**opps.win_form(opp), "joint_win": "예" if opp.joint_win else "아니요"})
    if win_note is not None:
        form["close_note"] = typed["close_note"] = win_note
        stored["close_note"] = opp.close_note or ""
    if conflict := guards.check_rev(opp, rev, values=typed, stored=stored):
        return _form_page(request, db, form, opp, conflict=conflict)
    error = error or (bts.codes_problem(bt.codes) if bt.present else None)
    progress, problem = pf.parse(db, opp.owner_user_id) if pf.present else ({}, None)
    error = error or problem
    win, problem = wf.parse(opp) if wf.present else ({}, None)
    error = error or problem
    if error is None:
        error = opps.customer_change_problem(db, opp, values["customer_id"])
    if error:
        return _form_page(request, db, form, opp, error)
    if dup := duplicate_warning(db, Opportunity, name, confirm_dup, exclude=opp):
        return _form_page(request, db, form, opp, duplicate=dup)
    before = opps.dependents(db, opp)
    needs_before = {n.id for n in opps.needs_of(db, opp)}
    if win_note is not None:
        opp.close_note = win_note[:opps.NOTE_MAX]
    for field, value in {**values, **progress, **win}.items():
        setattr(opp, field, value)
    if bt.present:
        opp.business_types = ",".join(ontology.clean_business_types(bt.codes))
    db.flush()
    gone = not visibility.sees(db, user, opp)  # 저장하면 내 목록에서 사라지나 (담당의 팀이 바뀜)
    if gone and not confirm_hand:
        db.rollback()
        return _form_page(request, db, form, opp, handover=next((u.name or u.username for u in [db.get(User, progress.get("owner_user_id") or 0)] if u), ""), dup_ok=bool(confirm_dup))
    if error := opps.apply_needs(db, opp, need_ids):
        db.rollback()
        return _form_page(request, db, form, opp, error)
    opp.solutions = pick(db, Solution, solution_ids)
    contacts_before = {c.id for c in opp.contacts}
    if contact_field:  # 숨은 칸: 담당자 칸이 있는 폼만 담당자를 바꾼다 (빈 선택 = 모두 풀기)
        opps.apply_contacts(db, opp, contact_ids)
    else:
        opps.drop_foreign_contacts(opp)
    if {n.id for n in opps.needs_of(db, opp)} != needs_before or {c.id for c in opp.contacts} != contacts_before:
        guards.touch(opp, user)  # 묶인 니즈만 바뀐 저장도 고친 표시를 올린다 (니즈 줄은 코어 UPDATE 라 기록 자신은 그대로이므로)
    db.commit()
    db.refresh(opp)
    mirror.sync(opp)
    resync_objects(db, mirror, [*before, *opps.dependents(db, opp)])
    alignment.request(db, opp, user.id, request)  # 합의된 방향이 있으면 정렬 점검을 뒤에 넣는다 (AI 코워크 ③)
    if gone:
        return notices.redirect("/opportunities", "opp_handed")
    if before_quick is not None and before_quick != opps.stored_text(opp, quick):  # 바뀐 줄에서 "바꿨어요 · 되돌리기" 를 보인다
        return RedirectResponse(f"/opportunities/{opp.id}?did={quick}#ki-{quick}", status_code=303)
    return notices.redirect(f"/opportunities/{opp.id}", "saved")


@router.post("/{opportunity_id}/stage")
def change_stage(
    opportunity_id: int, request: Request, stage: str = Form(""), back: str = Form(""), qs: str = Form(""), undo: str = Form(""), seen: str = Form(""), change: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror),
):
    opp = get_or_404(db, Opportunity, opportunity_id)
    if error := opps.stage_problem(stage):
        raise HTTPException(status_code=400, detail=error)
    if undo:
        guards.hold(db, opp)
    if guards.stage_moved(db, opp, "stage", seen, stage):
        return notices.redirect(opps.back_url(back, qs, opportunity_id), "stage_moved")
    mine = opps.undo_from(db, opp, stage, user.id) if undo and opp.stage != stage else None  # 되돌리기: 내가 본 그 단계 변경이 아직 마지막이고 내가 한 것일 때만
    if undo and opp.stage != stage and change and change != str(mine):
        db.rollback()
        return notices.redirect(opps.back_url(back, qs, opportunity_id), "stage_moved")
    was = opps.just_left(db, opp, stage, user.id) if undo else None  # 방금 수주·실패에서 옮긴 것을 되돌린다: 옛 사유와 메모 그대로
    # 수주·실패로 되돌리는데 때가 지났으면 사유 화면이 열리므로(아래) 여기서 막지 않는다
    if undo and opp.stage != stage and mine is not None and (was is not None or not opps.needs_reason(stage)) and said.stage_kept(db, opp, user):
        db.rollback()
        return notices.redirect(opps.back_url(back, qs, opportunity_id), "stage_kept")
    if opp.stage != stage and opps.needs_reason(stage) and was is None:  # 수주·실패는 사유 화면을 거친다 (스크립트 없이도 같은 길)
        from urllib.parse import quote

        tail = f"&back=board&qs={quote(qs)}" if back == "board" else ""
        return RedirectResponse(f"/opportunities/{opp.id}/close?to={stage}{tail}", status_code=303)
    if undo and opp.stage != stage and mine is None:
        db.rollback()
        return notices.redirect(opps.back_url(back, qs, opportunity_id), "stage_moved")
    code = f"opportunity_stage{'_undone' if undo else ''}.{stage}"
    prev = opp.stage
    with_win = said.saved_with_win(db, opp, user) if undo and opps.needs_reason(prev) else []  # 수주로 바꾸면서 함께 적은 결재일과 금액, 실패로 바꾸면서 비운 결재일도 전으로
    with_sols = won_solutions.with_stage(db, opp) if undo and prev == ontology.OPPORTUNITY_STAGE_WON else None  # 수주로 바꾸면서 남긴 솔루션도 함께
    if opp.stage != stage:  # 어디서 어디로든 바꿀 수 있다
        code = (None if undo else oai.leftovers_notice(opp, opp.stage, stage)) or code  # 앞으로 넘기면 떠난 단계의 남은 확인 항목을 알린다 (막지 않는다)
        opps.apply_stage(opp, stage, *(was or ()))
        said.put_back(opp, with_win)
        if with_sols is not None:
            won_solutions.put_back(db, opp, with_sols)
        db.commit()
        undone = bool(undo) and history.cancel_stage_round_trip(db, opp, user.id)  # 되돌리기는 취소: 왕복 이력 두 줄을 지운다 (6차 F5)
        if undone:
            db.commit()
        db.refresh(opp)
        mirror.sync(opp)
        resync_objects(db, mirror, [opp.customer, opp.bm])
        if not undone:
            alignment.request(db, opp, user.id, request)  # 단계가 바뀌면 정렬 점검 (AI 코워크 ③). 취소한 왕복은 다시 점검하지 않는다
    url = opps.back_url(back, qs, opp.id)
    if prev != stage and not undo:  # 되돌린 결과에는 달지 않는다 (5차 F7)
        url = _with_undo(url, opp, prev, back)
    return notices.redirect(url, code)


def _with_undo(url: str, opp: Opportunity, prev: str, back: str) -> str:
    """단계를 바꾼 뒤 돌아갈 주소에 떠난 단계를 싣는다: 알림 옆 "되돌리기" (재비평 3차 F7). 보드에서 옮겨도, 실패로 바꿔도 단다 (6차 F16)."""
    return url + ("&" if "?" in url else "?") + (f"undo_id={opp.id}&" if back == "board" else "") + f"prev={prev}" if prev else url


def _yes_no(value):
    """충돌 화면에 보일 체크 칸의 글 (나머지는 그대로)."""
    return ("예" if value else "아니요") if isinstance(value, bool) else value


def _save_small(request: Request, db: Session, user: User, mirror: KnowledgeMirror, opp: Opportunity, rev: Rev, which: str, typed: dict, stored: dict,
                values: dict, problem: str | None, notice, **kept):
    """띠에서 펴는 작은 폼 하나를 저장한다 (다른 칸은 그대로). 오류나 충돌이면 폼을 편 채 쓴 값을 돌려준다.
    `notice` 는 알림 코드이거나, 저장한 뒤 코드를 정하는 함수다 (저장하기 전의 값을 받는다). `kept` 는 다시 그릴 폼에 그대로 돌려줄 것이다."""
    shown = {"ns_open": which, "ns_typed": {**typed, **kept}}
    if conflict := guards.check_rev(opp, rev, values={k: _yes_no(v) for k, v in typed.items()}, stored={k: _yes_no(stored[k]) for k in typed}):
        return _detail_page(request, db, user, opp, status_code=409, ns_conflict=conflict, **shown)
    if problem:
        return _detail_page(request, db, user, opp, status_code=400, ns_error=problem, **shown)
    before, mark = {f: getattr(opp, f) for f in opps.WIN_SMALL_FIELDS}, said.newest(db, opp)
    same = all((getattr(opp, name) or None) == (value or None) for name, value in values.items())  # 그대로 다시 저장했다
    for name, value in values.items():
        setattr(opp, name, value)
    db.commit()
    db.refresh(opp)
    mirror.sync(opp)
    resync_objects(db, mirror, opps.dependents(db, opp))
    return notices.redirect(said.saved_url(db, opp, user, mark), "opp_same" if same else notice if isinstance(notice, str) else notice(before))


def _undo_small(db: Session, user: User, mirror: KnowledgeMirror, opp: Opportunity, fields: tuple[str, ...], key: str):
    """작은 폼 저장의 "되돌리기" (`undo` = 그 저장의 이력 줄 번호): 그 뒤 바뀌지 않았을 때만 옛 값으로.
    읽은 뒤 저장하는 사이에 남이 바꾼 것도 덮지 않는다: 다른 저장처럼 쓰기 잠금을 잡은 뒤 고침 표시를 다시 읽는다 (`guards.check_rev` → `StaleWrite`)."""
    gone = f"/opportunities/{opp.id}", "opp_undo_gone"
    guards.check_rev(opp, Rev(guards.rev_of(opp), False))
    try:
        if not said.undo(opp, user, fields, key.strip()):
            return notices.redirect(*gone)
        db.commit()
    except guards.StaleWrite:
        db.rollback()
        return notices.redirect(*gone)
    db.refresh(opp)
    mirror.sync(opp)
    resync_objects(db, mirror, opps.dependents(db, opp))
    return notices.redirect(f"/opportunities/{opp.id}", "opp_undone")


@router.post("/{opportunity_id}/next-step")
def save_next_step(
    opportunity_id: int, request: Request, next_step: str = Form(""), next_step_due: str = Form(""), which: str = Form(""), was: str = Form(""), undo: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror), rev: Rev = Depends(rev_form),
):
    """띠의 "할 일 적기"·"끝내고 다음 할 일 적기"·"날짜 바꾸기" (직관성 개선 2027-01-01): 할 일과 날짜만 바꾼다. 옛 할 일은 변경 이력에 남는다.
    `which` 는 어느 폼에서 왔는지다: "done" 만 비운 채 저장할 수 있다. `was` 는 그 폼이 본 할 일이다: 다시 그릴 때 "방금 끝낸 일" 로 말한다 (저장하지 않는다)."""
    opp = get_or_404(db, Opportunity, opportunity_id)
    if undo:
        return _undo_small(db, user, mirror, opp, said.NEXT_FIELDS, undo)
    which = which if which in ("done", "due") else "next"
    values, problem = opps.parse_next_step(next_step, next_step_due, may_clear=which == "done", need_due=which == "due")
    typed = {"next_step": next_step.strip(), "next_step_due": next_step_due.strip()}
    return _save_small(request, db, user, mirror, opp, rev, which, typed, opps.progress_form(opp), values, problem, "opp_next_done" if which == "done" else "opp_next_saved", was=was.strip()[:500])


@router.post("/{opportunity_id}/win-date")
def save_win_date(
    opportunity_id: int, request: Request, won_approved_on: str = Form(""), won_amount: str = Form(""), which: str = Form(""),
    joint: str = Form(""), joint_win: str = Form(""), joint_with: str = Form(""), undo: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror), rev: Rev = Depends(rev_form),
):
    """띠의 "결재일 적기"(품의 결재일, 확정 금액, 공동 수주)와 "금액 고치기"(`which` = amount, 확정 금액만): 수주한 건의 수주 확정 칸만 바꾼다.
    `joint` 는 공동 수주 칸이 있는 폼이 보내는 숨은 칸이다: 없으면 공동 수주를 건드리지 않는다."""
    opp = get_or_404(db, Opportunity, opportunity_id)
    if opp.stage != ontology.OPPORTUNITY_STAGE_WON:
        return _detail_page(request, db, user, opp, "결재일은 수주한 영업기회에만 적어요.")
    if undo:
        return _undo_small(db, user, mirror, opp, said.WIN_FIELDS, undo)
    typed: dict = {"won_amount": won_amount.strip()}
    if which == "amount":
        values, problem = opps.parse_win_amount(won_amount)
    else:
        which = "win"
        values, problem = opps.parse_win_date(opp, won_approved_on, won_amount, bool(joint_win) if joint else None, joint_with)
        typed = {"won_approved_on": won_approved_on.strip(), **typed, **({"joint_win": bool(joint_win), "joint_with": joint_with.strip()} if joint else {})}
    guess = "won_amount" in values and opps.is_guess(opp, won_amount)
    return _save_small(request, db, user, mirror, opp, rev, which, typed, opps.win_form(opp), values, problem, lambda before: opps.win_notice(opp, before, _today(), guess=guess))


@redraws
def _won_solutions_page(request: Request, db: Session, user: User, opp: Opportunity, picked=None, conflict=None):
    return render(request, "opportunities/won_solutions.html", status_code=409 if conflict else 200, opp=opp, conflict=conflict, pick=won_solutions.choices(db, user, opp, picked))


NOT_WON = "수주한 솔루션은 수주한 영업기회에만 적어요."


@router.get("/{opportunity_id}/won-solutions")
def won_solutions_form(opportunity_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    opp = get_or_404(db, Opportunity, opportunity_id)
    if opp.stage != ontology.OPPORTUNITY_STAGE_WON:
        return RedirectResponse(f"/opportunities/{opp.id}", status_code=303)
    return _won_solutions_page(request, db, user, opp)


@router.post("/{opportunity_id}/won-solutions")
def save_won_solutions(
    opportunity_id: int, request: Request, won_pick: str = Form(""), won_solution_ids: list[str] = Form([]), undo: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror), rev: Rev = Depends(rev_form),
):
    """수주한 솔루션을 적거나 고친다, 그리고 상세의 "맞아요" (2027-01-01, app/won_solutions.py): 사람이 이 화면에서 저장한 것은 확인한 것이다.
    `undo` = 되돌릴 저장의 이력 번호: 내 마지막 저장이고 그 뒤 바뀌지 않았을 때만."""
    opp = get_or_404(db, Opportunity, opportunity_id)
    here = f"/opportunities/{opp.id}"
    if opp.stage != ontology.OPPORTUNITY_STAGE_WON:
        return _detail_page(request, db, user, opp, NOT_WON)
    if undo:
        guards.hold(db, opp)
        row = won_solutions.last_save(db, opp, user) if opp.stage == ontology.OPPORTUNITY_STAGE_WON else None
        if row is None or str(row.id) != undo.strip():
            db.rollback()
            return notices.redirect(here, "opp_undo_gone")
        touched = list(opp.won_solutions)
        won_solutions.put_back(db, opp, row)
        code = "opp_undone"
    else:
        if conflict := guards.check_rev(opp, rev):
            return _won_solutions_page(request, db, user, opp, won_solutions.chosen(won_solution_ids), conflict)
        if not won_pick:
            return notices.redirect(here, "opp_same")
        state, rows = won_solutions.take(db, user, opp, won_solution_ids, None)
        if won_solutions.of(db, opp) == (state, {s.id for s in rows}):
            return notices.redirect(here, "opp_same")
        touched = list(opp.won_solutions)
        won_solutions.save(db, opp, state, rows)
        code = "opp_won_solutions"
    db.commit()
    db.refresh(opp)
    mirror.sync(opp)
    resync_objects(db, mirror, [*touched, *opps.dependents(db, opp)])
    row = won_solutions.last_save(db, opp, user) if code == "opp_won_solutions" else None
    return notices.redirect(here + (f"?{said.SAVED}={row.id}" if row is not None else ""), code)


@router.post("/{opportunity_id}/ai/review", dependencies=[Depends(require_ai_on)])
def start_review(opportunity_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """[다시 분석] (영업 B): 사람이 누른 분석은 대기열 앞쪽(우선순위 0). 같은 영업기회의 작업이 이미 있으면 그것을 기다린다."""
    opp = get_or_404(db, Opportunity, opportunity_id)
    if opp.stage not in ontology.OPPORTUNITY_OPEN_STAGES:
        return notices.redirect(f"/opportunities/{opp.id}", "ai_not_open")
    if oai.pending_job(db, opp.id) is not None:
        return notices.redirect(f"/opportunities/{opp.id}", "ai_review_waiting")
    if not oai.has_activities(db, opp):
        return notices.redirect(f"/opportunities/{opp.id}", "ai_no_activity")
    from app.ai.queue import enqueue

    enqueue(db, oai.REVIEW_KIND, {"opportunity_id": opp.id}, user.id, 0)
    return notices.redirect(f"/opportunities/{opp.id}", "ai_review_started")


@router.post("/{opportunity_id}/ai/{insight_id}/{sid}/{what}")
def decide_suggestion(
    opportunity_id: int, insight_id: int, sid: int, what: str, back: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror),
):
    """AI 제안 하나 [반영] (`apply`) 또는 [무시] (`dismiss`). 반영은 이력에 'AI 제안'과 근거를 남긴다."""
    if what not in ("apply", "dismiss"):
        raise HTTPException(status_code=404, detail="없는 동작이에요.")
    opp = get_or_404(db, Opportunity, opportunity_id)
    code = oai.decide(db, opp, insight_id, sid, user.id, what == "apply")
    db.commit()
    db.info.pop("change_source", None)
    db.info.pop("change_evidence", None)
    if code != "ai_stale" and what == "apply":
        db.refresh(opp)
        mirror.sync(opp)
        resync_objects(db, mirror, [opp.customer, opp.bm])
    from app.routers.ai_inbox import back_target

    return notices.redirect(back_target(back, f"/opportunities/{opp.id}"), code)


@router.get("/{opportunity_id}/ai/progress")
def review_progress(opportunity_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """분석 진행 상자 조각: 끝나면 쪽을 새로 고쳐(HX-Refresh) 제안·브리핑을 보인다."""
    opp = db.get(Opportunity, opportunity_id)
    if opp is None:
        return Response("", headers={"HX-Redirect": "/opportunities"})
    job = oai.pending_job(db, opp.id)
    if job is not None:
        return render(request, "opportunities/_ai_job.html", opp=opp, job=job)
    return Response("분석이 끝났어요.", headers={"HX-Refresh": "true"})


@redraws
def _checks_part(request: Request, db: Session, opp: Opportunity):
    return render(request, "opportunities/_checks.html", opp=opp, checks=oai.check_view(opp))


@router.post("/{opportunity_id}/checks")
def toggle_check(
    opportunity_id: int, request: Request, item: str = Form(""), checked: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror),
):
    """확인 항목 켜기·끄기 (영업 B). 알림 없이 상세의 카드로 돌아간다. HTMX 면 카드 조각만."""
    opp = get_or_404(db, Opportunity, opportunity_id)
    from sqlalchemy.exc import IntegrityError

    try:
        changed = oai.set_check(db, opp, item, checked == "1", user.id)
        if changed:
            db.commit()
    except ValueError:
        raise HTTPException(status_code=400, detail="알 수 없는 확인 항목이에요.") from None
    except IntegrityError:  # 다른 탭이 같은 항목을 방금 켰다: 이미 켜져 있으니 그대로 보인다
        db.rollback()
        changed = False
    if changed:
        db.refresh(opp)
        mirror.sync(opp)
    if request.headers.get("HX-Request"):
        return _checks_part(request, db, opp)
    return RedirectResponse(f"/opportunities/{opp.id}?more=1#checks", status_code=303)


@redraws
def _close_page(request: Request, db: Session, user: User, opp: Opportunity, stage: str, reason: str = "", note: str = "", error: str | None = None, back: str = "", qs: str = "", conflict=None,
                make_project: bool = True, project_name: str | None = None, win: dict | None = None, drop_win: bool = False, won_picked=None):
    back = "board" if back == "board" else ""
    return render(
        request, "opportunities/close.html", status_code=409 if conflict else (400 if error else 200),
        opp=opp, stage=stage, reasons=ontology.close_reasons(stage), reason=reason, note=note, error=error, note_max=opps.NOTE_MAX, conflict=conflict,
        back=back, qs=qs if back else "", cancel_url=opps.back_url(back, qs, opp.id),
        pick=won_solutions.choices(db, user, opp, won_picked) if stage == ontology.OPPORTUNITY_STAGE_WON else None,
        make_project=make_project, drop_win=drop_win, project_name=opp.name if project_name is None else project_name,
        win={**(win := {**opps.win_form(opp), "won_amount": opps.won_amount_first(opp)["text"], **(win or {})}), "guess": opps.is_guess(opp, win["won_amount"])}, WON_GUESS=f"{opps.WON_GUESS} {opps.WON_GUESS_WAITS}", this_year=_today().year,
    )


@router.get("/{opportunity_id}/close")
def close_form(opportunity_id: int, request: Request, to: str = "", back: str = "", qs: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)):
    opp = get_or_404(db, Opportunity, opportunity_id)
    if not opps.needs_reason(to):
        return RedirectResponse(f"/opportunities/{opp.id}", status_code=303)
    same = opp.stage == to
    return _close_page(request, db, user, opp, to, opp.close_reason if same else "", opp.close_note if same else "", back=back, qs=qs)


@router.post("/{opportunity_id}/close")
def close(
    opportunity_id: int, request: Request, stage: str = Form(""), reason: str = Form(""), note: str = Form(""),
    back: str = Form(""), qs: str = Form(""), project_offer: str = Form(""), make_project: str = Form(""), project_name: str = Form(""),
    won_approved_on: str = Form(""), won_amount: str = Form(""), joint: str = Form(""), joint_win: str = Form(""), joint_with: str = Form(""), drop_win: str = Form(""),
    won_pick: str = Form(""), won_first: str = Form(""), won_solution_ids: list[str] = Form([]),
    user: User = Depends(require_user), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror),
    rev: Rev = Depends(rev_form),
):
    """수주·실패로 바꾸면서 사유(필수)와 메모를 한 번에 저장한다. 사유 화면을 연 뒤 다른 곳에서 바뀌었으면 충돌 화면 (베타 점검 2026-11-27:
    두 탭에서 수주·실패를 따로 열면 늦은 쪽이 알림 없이 덮어썼다).
    수주 화면의 "프로젝트도 만들기"(클릭 줄이기 2026-12-21, `project_offer` 가 있는 폼에서 `make_project` 체크)는 수주를 저장한 다음
    "프로젝트로 전환 › 새로 만들기" 와 같은 `opps.convert_create` 로 프로젝트를 만든다 (전환 규칙·한 번만 규칙 그대로).
    품의 결재일과 확정 금액, 공동 수주(모두 선택)도 같이 저장한다 (직관성 개선 2027-01-01). 비워 두면 지금 값을 건드리지 않는다.
    실제로 들어간 솔루션도 (`won_pick` 이 있는 폼에서): 미리 골라 둔 그대로면 확인하지 않은 것으로, 바꿨으면 확인한 것으로 남긴다 (`won_solutions.take`).
    실적은 결재일로 세므로, 결재일이 있는 건을 실패로 바꾸면 `drop_win` 을 골랐을 때만 결재일을 비운다 (고르지 않으면 지금처럼 남고 화면이 그렇다고 말한다)."""
    opp = get_or_404(db, Opportunity, opportunity_id)
    want_project = bool(project_offer) and bool(make_project) and stage == ontology.OPPORTUNITY_STAGE_WON
    name = project_name.strip()
    winning = stage == ontology.OPPORTUNITY_STAGE_WON
    typed_win = {"won_approved_on": won_approved_on.strip(), "won_amount": won_amount.strip()} if winning else {}
    if winning and joint:
        typed_win.update({"joint_win": bool(joint_win), "joint_with": joint_with.strip()})
    keep = {"make_project": want_project or not project_offer, "project_name": project_name, "win": typed_win, "drop_win": bool(drop_win), "won_picked": won_solutions.chosen(won_solution_ids) if won_pick else None}
    if conflict := guards.check_rev(opp, rev):
        return _close_page(request, db, user, opp, stage, reason, note, back=back, qs=qs, conflict=conflict, **keep)
    if error := opps.close_problem(stage, reason):
        if not opps.needs_reason(stage):
            raise HTTPException(status_code=400, detail=error)
        return _close_page(request, db, user, opp, stage, reason, note, error, back=back, qs=qs, **keep)
    if want_project and opp.project_id is None and not name:
        return _close_page(request, db, user, opp, stage, reason, note, ui.FieldError(opps.NAME_REQUIRED, "project_name"), back=back, qs=qs, **keep)
    won, problem = opps.parse_win_date(opp, **typed_win, closing=True) if winning else ({}, None)
    if problem:
        return _close_page(request, db, user, opp, stage, reason, note, problem, back=back, qs=qs, **keep)
    guess = "won_amount" in won and opps.is_guess(opp, won_amount)
    before = {f: getattr(opp, f) for f in opps.WIN_SMALL_FIELDS}
    sols = won_solutions.take(db, user, opp, won_solution_ids, won_first) if winning and won_pick else None
    left = opp.stage if opp.stage != stage else ""
    here = f"/opportunities/{opp.id}" + (f"?prev={left}" if left else "")  # 수주로 바꾼 알림 옆 "되돌리기" (단계 버튼과 같은 길)
    opps.apply_stage(opp, stage, reason, note)
    if drop_win and not winning:
        opp.won_approved_on = None
    for field, value in won.items():
        setattr(opp, field, value)
    if sols is not None and sols[0] is not None:
        won_solutions.save(db, opp, *sols)
    db.commit()
    db.refresh(opp)
    mirror.sync(opp)
    resync_objects(db, mirror, [opp.customer, opp.bm])
    if want_project and opps.convert_problem(opp) is None:
        project = opps.convert_create(db, opp, name, user)
        if project is None:  # 그 사이 다른 요청이 먼저 전환했다: 수주는 저장됐고 있던 프로젝트를 보여 준다
            db.refresh(opp)
            return notices.redirect(here, opps.win_notice(opp, before, _today(), "won", guess))
        db.commit()
        db.refresh(opp)
        mirror.sync(project)
        mirror.sync(opp)
        resync_objects(db, mirror, [opp.customer, opp.bm])
        return notices.redirect(here, opps.win_notice(opp, before, _today(), "project", guess))  # 프로젝트가 아니라 여기로: 띠가 결재일과 계약서를 이어서 권한다 (직관성 개선 2027-01-01)
    if winning:
        return notices.redirect(here, opps.win_notice(opp, before, _today(), "won", guess))
    return notices.redirect(_with_undo(opps.back_url(back, qs, opp.id), opp, left, back), f"opportunity_stage.{stage}")


@redraws
def _convert_page(request: Request, db: Session, opp: Opportunity, form: dict, error: str | None = None):
    return render(
        request, "opportunities/convert.html", status_code=400 if error else 200,
        opp=opp, form=form, error=error, projects=opps.linkable_projects(db, opp),
    )


@router.get("/{opportunity_id}/convert")
def convert_form(opportunity_id: int, request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    opp = get_or_404(db, Opportunity, opportunity_id)
    if opp.project_id is not None:  # 두 번째부터는 있던 프로젝트를 보여 준다
        return RedirectResponse(f"/projects/{opp.project_id}", status_code=303)
    if error := opps.convert_problem(opp):
        return _detail_page(request, db, user, opp, error)
    return _convert_page(request, db, opp, {"mode": "create", "name": opp.name, "project_id": ""})


def _lost_claim(request: Request, db: Session, user: User, opp: Opportunity, form: dict, error: str):
    """프로젝트 자리를 차지하지 못했을 때: 이미 이어진 프로젝트가 있으면 거기로, 없으면(다른 영업기회가 그 프로젝트를 먼저 이은 경우) 오류 화면."""
    db.refresh(opp)
    if opp.project_id is not None:
        return RedirectResponse(f"/projects/{opp.project_id}", status_code=303)
    return _convert_page(request, db, opp, form, error)


@router.post("/{opportunity_id}/convert")
def convert(
    opportunity_id: int, request: Request,
    mode: str = Form("create"), name: str = Form(""), project_id: str = Form(""),
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror),
):
    """수주한 영업기회를 프로젝트로: 새 프로젝트를 만들거나 같은 고객의 기존 프로젝트를 잇는다. 한 번만."""
    opp = get_or_404(db, Opportunity, opportunity_id)
    if opp.project_id is not None:
        return RedirectResponse(f"/projects/{opp.project_id}", status_code=303)
    if error := opps.convert_problem(opp):
        return _detail_page(request, db, user, opp, error)
    form = {"mode": "link" if mode == "link" else "create", "name": name.strip(), "project_id": project_id.strip()}
    if form["mode"] == "link":
        pid = opps.parse_id(project_id)
        project = db.get(Project, pid) if pid is not None else None
        if not visibility.sees(db, user, project):  # 다른 팀 프로젝트는 없는 프로젝트처럼 (번호를 짐작해 잇지 못하게)
            project = None
        if error := opps.link_problem(db, opp, project):
            return _convert_page(request, db, opp, form, error)
        if error := opps.link_project(db, opp, project):
            return _lost_claim(request, db, user, opp, form, error)
    else:
        if not form["name"]:
            return _convert_page(request, db, opp, form, opps.NAME_REQUIRED)
        project = opps.convert_create(db, opp, form["name"], user)
        if project is None:  # 그 사이 다른 요청이 먼저 전환했다: 새로 만든 프로젝트는 되돌려졌고 있던 프로젝트를 보여 준다
            return _lost_claim(request, db, user, opp, form, "")
    db.commit()
    db.refresh(opp)
    mirror.sync(project)
    mirror.sync(opp)
    resync_objects(db, mirror, [opp.customer, opp.bm])
    return notices.redirect(f"/projects/{project.id}", "linked_project" if form["mode"] == "link" else "converted")


@router.post("/{opportunity_id}/delete")
def delete(
    opportunity_id: int,
    user: User = Depends(require_user), db: Session = Depends(get_db),
    mirror: KnowledgeMirror = Depends(get_mirror),
):
    opp = get_deletable_or_404(db, Opportunity, opportunity_id, user)
    related = opps.dependents(db, opp)  # 묶인 니즈의 활동 기록까지 (지우기 전에 알아 둔다)
    opps.release_opportunity(db, opp)
    mirror.remove(opp)
    db.delete(opp)
    db.commit()
    resync_objects(db, mirror, related)
    return notices.redirect("/opportunities", "deleted")
