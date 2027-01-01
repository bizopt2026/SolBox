"""입찰 공고 화면 (2026-12-10, 설계 docs/superpowers/specs/2026-12-10-bid-notices-design.md).

- `/bids`: 조건에 맞아 모은 공고. 기본은 마감 안 지난 것, 게시일 최신순. 보기 전체/별표, "마감 지난 것도" 칩.
  목록을 열면 그때가 그 사람의 "마지막으로 본 때"가 된다 (`bids.mark_seen`: 홈 한 줄·메뉴 숫자의 기준).
- `/bids/{id}`: 공고 정보, 내 메모(고치기 폼, 고침 표시), 파트너 후보 카드.
- 별표·메모는 사람마다 (`BidNoticeMark`).
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import aliases, bid_plans, bids, g2b, guards, next_step_sources, notices, ui
from app.ai.tasks import normalize_name
from app.db import get_db
from app.guards import Once, Rev, form_once, rev_form
from app.knowledge import KnowledgeMirror, get_mirror
from app.main import render
from app.opportunity_sources import joined, made_from
from app.models import BidNotice, BidNoticeMark, BidPlan, BidPlanMark, Partner, User
from app.redraw import redraws
from app.routers._common import get_or_404, paginate
from app.security import require_admin, require_user, safe_next

router = APIRouter()

DESCRIPTION = "나라장터 공고 중 조건에 맞는 것을 하루 한 번 모아요. 별표와 메모는 나만 봐요."
VIEWS = (("starred", "별표"),)
MEMO_MAX = bids.MEMO_MAX


# 상세에 덧붙여 보이는 조달청 응답 칸 (설계 9번 "조달청 응답에 있는 만큼"). 칸 이름은 실제 응답으로 확인 전이라 있는 것만 보인다
RAW_FIELDS = (("입찰 방식", ("bidMethdNm",)), ("계약 방법", ("cntrctCnclsMthdNm",)),
              ("지역 제한", ("prtcptLmtRgnNm", "rgnLmtBidLocplcJdgmBssNm", "prtcptPsblRgnNm")))


def raw_rows(n: BidNotice) -> list[tuple[str, str]]:
    raw = n.raw if isinstance(n.raw, dict) else {}
    out = []
    for label, keys in RAW_FIELDS:
        value = next((str(raw[k]).strip() for k in keys if str(raw.get(k) or "").strip()), "")
        if value:
            out.append((label, value))
    return out


eok = bids.eok  # 금액을 억 단위로 ("32.5억")


def price_of(n: BidNotice) -> int | None:
    return n.est_price if n.est_price is not None else n.budget


SOON_DAYS = 7  # 목록 맨 위에 두는 공고: 마감이 이만큼 안으로 남은 것만


def first_up(db: Session, user: User, rows: list[BidNotice], marks: dict, now: datetime) -> dict | None:
    """목록 맨 위의 공고 하나 (모양 규칙 7-9 라): 일주일 안에 마감하는 것 가운데 내가 별표한 것 먼저, 그다음 마감이 가까운 순.
    이미 영업기회로 만든 것은 뺀다. 없으면 None 이고 띠를 그리지 않는다."""
    near = [r for r in rows if r.closes_at is not None and now < r.closes_at and (r.closes_at.date() - now.date()).days <= SOON_DAYS and not r.result]
    made = joined(db, user, "bid_notice") if near else set()
    near = [r for r in near if r.id not in made]
    if not near:
        return None
    star = lambda r: marks.get(r.id) is not None and marks[r.id].starred  # noqa: E731
    row = min(near, key=lambda r: (not star(r), r.closes_at, r.id))
    days = (row.closes_at.date() - now.date()).days
    left = f"{days}일 뒤 마감" if days > 1 else "내일 마감" if days else f"오늘 {row.closes_at:%H:%M} 마감"
    price = price_of(row)
    return {"row": row, "when": left + (" · 별표한 공고" if star(row) else ""), "note": " · ".join(x for x in (row.demand_agency or row.agency, eok(price) if price is not None else "") if x)}


def status_line(db: Session) -> dict:
    """목록 맨 위 한 줄: 인증키 없음 / 받는 중 / 마지막 확인 실패 / 마지막 확인 시각 / 아직 확인 전.
    받는 중에는 지난 결과(실패 줄)를 보이지 않는다: 방금 누른 "지금 확인" 의 결과로 읽히지 않게."""
    cfg = bids.get_config(db)
    if not cfg.key:
        return {"kind": "nokey"}
    if bids.refresh_running():
        return {"kind": "running"}
    ok, err = bids.last_success(db), bids.last_error(db)
    if err:
        try:
            at = datetime.fromisoformat(err.get("at") or "")
        except ValueError:
            at = None
        if ok is None or at is None or at >= ok:
            return {"kind": "error", "at": at, "message": err.get("message") or "", "permanent": bool(err.get("permanent"))}
    if ok is not None:
        return {"kind": "ok", "at": ok}
    return {"kind": "never"}


def _marks(db: Session, user: User, ids: list[int]) -> dict[int, BidNoticeMark]:
    if not ids:
        return {}
    rows = db.scalars(select(BidNoticeMark).where(BidNoticeMark.user_id == user.id, BidNoticeMark.notice_id.in_(ids)))
    return {m.notice_id: m for m in rows}


def _mark(db: Session, user: User, notice_id: int) -> BidNoticeMark | None:
    return db.scalar(select(BidNoticeMark).where(BidNoticeMark.user_id == user.id, BidNoticeMark.notice_id == notice_id))


@router.get("/bids")
def bid_list(request: Request, view: str = "", past: str = "", q: str = "", page: str = "1",
             user: User = Depends(require_user), db: Session = Depends(get_db)):
    now = datetime.now()
    stmt = select(BidNotice)
    show_past = past == "1"
    if not show_past:
        stmt = stmt.where((BidNotice.closes_at.is_(None)) | (BidNotice.closes_at >= now))
    q = q.strip()
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(BidNotice.title.like(like, escape="\\") | BidNotice.agency.like(like, escape="\\") | BidNotice.demand_agency.like(like, escape="\\"))
    rows = list(db.scalars(stmt.order_by(BidNotice.posted_at.desc().nulls_last(), BidNotice.id.desc())))
    marks = _marks(db, user, [r.id for r in rows])
    starred = [r for r in rows if marks.get(r.id) is not None and marks[r.id].starred]
    if view not in dict(VIEWS):
        view = ""
    shown = starred if view == "starred" else rows
    pg = paginate(shown, page)
    tabs = ui.seg_tabs(request, "view", list(VIEWS), {"starred": len(starred)}, view, len(rows))
    tabs = [t._replace(keep=True) if t.code == "starred" else t for t in tabs]
    seen_before = bids.seen_at(db, user)
    bids.mark_seen(db, user, now)
    db.commit()
    past_href = ui_toggle(request, "past", "" if show_past else "1")
    return render(request, "bids/list.html", today=now.date(), now=now, pg=pg, q=q, view=view, tabs=tabs, marks=marks, show_past=show_past, past_href=past_href,
                  is_new=lambda r: bids.is_new(r, seen_before), status=status_line(db), gaps=bids.gaps(db, now), description=DESCRIPTION,
                  kinds=g2b.KINDS, eok=eok, price_of=price_of, is_admin=user.role == "admin",
                  first=first_up(db, user, rows, marks, now) if not (q or view or show_past) and pg.page == 1 else None)


def ui_toggle(request: Request, param: str, value: str) -> str:
    """지금 주소에서 `param` 만 바꾼(빈 값이면 뺀) 주소. 쪽 번호와 알림은 버린다."""
    from urllib.parse import urlencode

    pairs = [(k, v) for k, v in request.query_params.multi_items() if k not in (param, "page", "notice", "nt")]
    if value:
        pairs.append((param, value))
    return request.url.path + (f"?{urlencode(pairs)}" if pairs else "")


@redraws
def _detail(request: Request, db: Session, user: User, row: BidNotice, status_code: int = 200, conflict=None, memo: str | None = None, error=None):
    mark = _mark(db, user, row.id)
    now = datetime.now()
    our_opps = made_from(db, user, "bid_notice", row.id)
    result_partner = None
    if row.result:
        result_partner = _existing_partners(db, [{"name": row.result.get("winner") or "", "biz_no": row.result.get("biz_no") or ""}])
        result_partner = next(iter(result_partner.values()), None)
    return render(request, "bids/detail.html", status_code=status_code, n=row, mark=mark, conflict=conflict, error=error,
                  opened=row.opens_at is not None and row.opens_at < now, plans=bid_plans.plans_for_notice(db, row.no), when_text=bid_plans.when_text, result_missing=bids.result_missing(row, now), result_partner=result_partner,
                  memo=memo if memo is not None else (mark.memo if mark else ""), kinds=g2b.KINDS, eok=eok, price_of=price_of,
                  memo_max=MEMO_MAX, raw_rows=raw_rows(row), our_opps=our_opps, files=bids.doc_files(row), left=next_step_sources.bid_left(row, now), ns=next_step_sources.for_bid(row, our_opps, now), **_cand_ctx(db, row))


def _existing_partners(db: Session, rows: list[dict] | None) -> dict[str, Partner]:
    """후보 열쇠 → 이미 등록된 파트너사 (메모의 사업자번호가 같거나, 이름·다른 이름이 회사 표기를 빼고 같으면)."""
    if not rows:
        return {}
    known = aliases.lookup(db, Partner, company=True)
    by_biz = bids.partners_by_biz(db)
    out = {}
    for c in rows:
        p = by_biz.get(c.get("biz_no") or "") or known.get(normalize_name(c.get("name") or "", True))
        if p is not None:
            out[bids.candidate_key(c)] = p
    return out


def biz_text(biz: str) -> str:
    return f"{biz[:3]}-{biz[3:5]}-{biz[5:]}" if biz and len(biz) == 10 else (biz or "")


def region_summary(row: BidNotice) -> dict:
    """파트너 후보 칸 위 안내에 쓰는 발주 지역 (`bids.bid_region`) + 결과가 지역 순으로 찾은 것인지(`ranked`, 옛 결과에는 `tier` 가 없다)와 칸마다 업체 수."""
    reg = bids.bid_region(row)
    rows = [c for c in row.candidates or [] if isinstance(c, dict)]
    ranked = bool(rows) and all("tier" in c for c in rows)
    counts = {t: sum(1 for c in rows if c.get("tier") == t) for t in (bids.TIER_IN, bids.TIER_NEAR, bids.TIER_OUT)}
    return {**reg, "doc_files": bids.doc_files(row) if reg["doc_ref"] or reg["region_unread"] else [], "ranked": ranked, "in_count": counts[bids.TIER_IN], "near_count": counts[bids.TIER_NEAR], "out_count": counts[bids.TIER_OUT]}


def _cand_ctx(db: Session, row: BidNotice) -> dict:
    return {"cand_running": bids.candidates_running(row.id), "existing": _existing_partners(db, row.candidates), "cand_key": bids.candidate_key,
            "biz_text": biz_text, "max_calls": bids.MAX_CALLS_PER_SEARCH, "lookback": bids.LOOKBACK_MONTHS, "breg": region_summary(row)}


@router.get("/bids/{notice_id}")
def bid_detail(request: Request, notice_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    return _detail(request, db, user, get_or_404(db, BidNotice, notice_id))


@router.post("/bids/{notice_id}/star")
def bid_star(notice_id: int, next: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db)):
    row = get_or_404(db, BidNotice, notice_id)
    mark = _mark(db, user, row.id)
    if mark is None:
        mark = BidNoticeMark(user_id=user.id, notice_id=row.id, starred=True, memo="")
        db.add(mark)
    else:
        mark.starred = not mark.starred
    starred = mark.starred
    db.commit()
    back = safe_next(next) or f"/bids/{row.id}"
    return notices.redirect(back, "bid_starred" if starred else "bid_unstarred")


@router.post("/bids/{notice_id}/memo")
def bid_memo(request: Request, notice_id: int, memo: str = Form(""), rev: Rev = Depends(rev_form),
             user: User = Depends(require_user), db: Session = Depends(get_db)):
    row = get_or_404(db, BidNotice, notice_id)
    mark = _mark(db, user, row.id)
    text = memo.strip()
    if mark is not None:
        if conflict := guards.check_rev(mark, rev, values={"memo": text}, stored={"memo": mark.memo}, labels={"memo": "메모"}):
            return _detail(request, db, user, row, status_code=409, conflict=conflict, memo=memo)
    if len(text) > MEMO_MAX:
        return _detail(request, db, user, row, status_code=400, memo=memo, error=f"메모는 {MEMO_MAX:,}자까지 쓸 수 있어요.")
    if mark is None:
        db.add(BidNoticeMark(user_id=user.id, notice_id=row.id, starred=False, memo=text))
    else:
        mark.memo = text
    db.commit()
    return notices.redirect(f"/bids/{row.id}", "saved")


# ---------- 파트너 후보 ----------

@router.post("/bids/{notice_id}/candidates")
def bid_candidates(request: Request, notice_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    row = get_or_404(db, BidNotice, notice_id)
    db.close()  # 배경 스레드가 따로 세션을 연다
    result = bids.start_candidates(request.app, row.id)
    return notices.redirect(f"/bids/{notice_id}#candidates", f"bid_cand_{result}")


@router.get("/bids/{notice_id}/candidates/status")
def bid_candidates_status(request: Request, notice_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """찾는 동안 2초마다 다시 받는 조각. 끝나면 결과를 그리고 더는 다시 받지 않는다."""
    row = get_or_404(db, BidNotice, notice_id)
    return render(request, "bids/_candidates.html", n=row, eok=eok, **_cand_ctx(db, row))


@router.post("/bids/{notice_id}/partner")
def bid_partner(notice_id: int, biz_no: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db),
                mirror: KnowledgeMirror = Depends(get_mirror), once: Once = Depends(form_once)):
    """후보 한 줄을 파트너사로 등록한다. 같은 이름(다른 이름 포함, 회사 표기 무시)이 있으면 새로 만들지 않는다. 유래는 직접 입력."""
    row = get_or_404(db, BidNotice, notice_id)
    c = next((c for c in row.candidates or [] if bids.candidate_key(c) == biz_no.strip()), None)
    back = f"/bids/{row.id}#candidates"
    if c is None:
        return once.done(notices.redirect(back, "bid_partner_gone"))
    if _existing_partners(db, [c]):
        return once.done(notices.redirect(back, "bid_partner_exists"))
    from app import ontology

    partner = Partner(name=c["name"].strip(), memo=bids.partner_memo(row, c, datetime.now().date()), contact=bids.partner_contact(c), created_by_id=user.id,
                      origin_type=ontology.ORIGIN_MANUAL)
    db.add(partner)
    db.commit()
    mirror.sync(partner)
    return once.done(notices.redirect(back, "bid_partner_created"))


# ---------- 관리 › 입찰 공고 설정 (관리 메뉴가 아니라 입찰 공고 화면의 "입찰 공고 설정"으로 들어간다) ----------

MIN_EOK_RANGE = (1, 100_000)


@redraws
def _admin_page(request: Request, db: Session, form: dict | None = None, error: str | None = None, status_code: int = 200) -> Response:
    cfg = bids.get_config(db)
    shown = form or {"keywords": ", ".join(cfg.keywords), "min_eok": str(cfg.min_eok), "kinds": cfg.kinds}
    return render(request, "admin/bids.html", status_code=status_code, form=shown, error=error, key_tail=bids.key_tail(cfg.key),
                  kinds=g2b.KINDS, status=status_line(db), min_eok_range=MIN_EOK_RANGE, calls=bids.calls_today(db, datetime.now().date()),
                  daily_limit=bids.DAILY_CALL_LIMIT, results_error=bids.results_error(db))


@router.get("/admin/bids/status")
def bids_settings_status(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """설정 화면의 상태 줄만 (받는 중이면 2초마다 다시 부른다)."""
    return render(request, "admin/_bids_status.html", status=status_line(db), key_tail=bids.key_tail(bids.get_config(db).key),
                  calls=bids.calls_today(db, datetime.now().date()), daily_limit=bids.DAILY_CALL_LIMIT, results_error=bids.results_error(db))


@router.get("/admin/bids")
def bids_settings(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return _admin_page(request, db)


@router.post("/admin/bids")
def bids_settings_save(request: Request, key: str = Form(""), clear_key: str = Form(""), keywords: str = Form(""), min_eok: str = Form(""),
                       kinds: list[str] = Form([]), admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """인증키 칸은 비워 두면 그대로 (화면에 키를 다시 싣지 않는다), `clear_key` 면 지운다. 다시 그리는 폼에도 키는 싣지 않는다."""
    words = [w.strip() for w in keywords.replace("\n", ",").split(",") if w.strip()]
    form = {"keywords": keywords, "min_eok": min_eok, "kinds": kinds}
    if not words:
        return _admin_page(request, db, form, "검색어를 하나 이상 넣어 주세요.", 400)
    try:
        eok_n = int(min_eok.strip())
    except ValueError:
        eok_n = 0
    if not MIN_EOK_RANGE[0] <= eok_n <= MIN_EOK_RANGE[1]:
        return _admin_page(request, db, form, f"최소 금액은 {MIN_EOK_RANGE[0]}~{MIN_EOK_RANGE[1]:,} 사이의 억 원 단위 숫자로 넣어 주세요.", 400)
    picked = [k for k in g2b.KINDS if k in kinds]
    if not picked:
        return _admin_page(request, db, form, "공고 종류(공사·용역·물품)를 하나 이상 골라 주세요.", 400)
    cfg = bids.get_config(db)
    if clear_key:
        cfg.key = ""
    elif key.strip():
        cfg.key = "".join(key.split())  # 붙여 넣을 때 섞인 공백·줄바꿈은 뺀다
        if "%" in cfg.key:  # 일반 인증키(Encoding)를 넣었으면 Decoding 키로 바꾼다 (호출 때 다시 인코딩되므로)
            from urllib.parse import unquote

            cfg.key = unquote(cfg.key)
    cfg.keywords, cfg.min_eok, cfg.kinds = list(dict.fromkeys(words)), eok_n, picked
    bids.save_config(db, cfg)
    db.commit()
    return notices.redirect("/admin/bids", "saved")


@router.post("/admin/bids/refresh")
def bids_refresh(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """"지금 확인": 배경에서 바로 받는다 (밤 점검과 같은 일, 한 번에 하나만)."""
    if not bids.get_config(db).key:
        return notices.redirect("/admin/bids", "bid_cand_no_key")
    db.close()
    started = bids.refresh_now(request.app, admin.username)
    return notices.redirect("/admin/bids", "bid_refresh_started" if started else "bid_refresh_running")


# ---------- 발주계획 (2026-12-10 2단계): 입찰 공고 메뉴 안의 두 번째 보기 ----------

PLAN_DESCRIPTION = "공고보다 몇 달 앞서 나라장터에 올라오는 발주계획이에요. 입찰 공고와 같은 조건으로 하루 한 번 모아요."
PLAN_VIEWS = (("starred", "별표"), ("noticed", "공고됨"), ("waiting", "공고 전"))


def _plan_marks(db: Session, user: User, ids: list[int]) -> dict[int, BidPlanMark]:
    if not ids:
        return {}
    rows = db.scalars(select(BidPlanMark).where(BidPlanMark.user_id == user.id, BidPlanMark.plan_id.in_(ids)))
    return {m.plan_id: m for m in rows}


@router.get("/bid-plans")
def plan_list(request: Request, view: str = "", q: str = "", page: str = "1", user: User = Depends(require_user), db: Session = Depends(get_db)):
    """발주시기 순(가까운 달부터, 없으면 끝). 지난 달 계획도 남긴다 (늦어지는 사업이 많다)."""
    stmt = select(BidPlan)
    q = q.strip()
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(BidPlan.title.like(like, escape="\\") | BidPlan.agency.like(like, escape="\\"))
    rows = list(db.scalars(stmt.order_by(BidPlan.year.is_(None), BidPlan.year, BidPlan.month, BidPlan.id)))
    marks = _plan_marks(db, user, [r.id for r in rows])
    groups = {"starred": [r for r in rows if marks.get(r.id) is not None and marks[r.id].starred],
              "noticed": [r for r in rows if r.notice_nos], "waiting": [r for r in rows if not r.notice_nos]}
    if view not in dict(PLAN_VIEWS):
        view = ""
    pg = paginate(groups[view] if view else rows, page)
    tabs = ui.seg_tabs(request, "view", list(PLAN_VIEWS), {k: len(v) for k, v in groups.items()}, view, len(rows))
    tabs = [t._replace(keep=True) if t.code == "starred" else t for t in tabs]  # 별표가 없어도 탭은 보인다 (입찰 공고 목록과 같게)
    linked = bid_plans.notices_by_no(db, sorted({no for r in pg.items for no in r.notice_nos or []}))
    bid_plans.mark_seen(db, user, datetime.now())
    db.commit()
    return render(request, "bids/plans.html", pg=pg, q=q, view=view, tabs=tabs, marks=marks, linked=linked, status=bid_plans.status(db),
                  description=PLAN_DESCRIPTION, kinds=g2b.KINDS, eok=eok, when_text=bid_plans.when_text, is_admin=user.role == "admin",
                  backfill_days=bid_plans.BACKFILL_DAYS)


@router.get("/bid-plans/{plan_id}")
def plan_detail(request: Request, plan_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    row = get_or_404(db, BidPlan, plan_id)
    mark = db.scalar(select(BidPlanMark).where(BidPlanMark.user_id == user.id, BidPlanMark.plan_id == row.id))
    return render(request, "bids/plan_detail.html", p=row, mark=mark, linked=bid_plans.notices_by_no(db, list(row.notice_nos or [])),
                  kinds=g2b.KINDS, eok=eok, when_text=bid_plans.when_text)


@router.post("/bid-plans/{plan_id}/star")
def plan_star(plan_id: int, next: str = Form(""), user: User = Depends(require_user), db: Session = Depends(get_db)):
    row = get_or_404(db, BidPlan, plan_id)
    mark = db.scalar(select(BidPlanMark).where(BidPlanMark.user_id == user.id, BidPlanMark.plan_id == row.id))
    if mark is None:
        mark = BidPlanMark(user_id=user.id, plan_id=row.id, starred=True)
        db.add(mark)
    else:
        mark.starred = not mark.starred
    starred = mark.starred
    db.commit()
    return notices.redirect(safe_next(next) or f"/bid-plans/{row.id}", "bid_plan_starred" if starred else "bid_unstarred")
