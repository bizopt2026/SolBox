"""발주계획 (2026-12-10 2단계, 설계 docs/superpowers/specs/2026-12-10-bid-notices-design.md "2단계"): 공고보다 몇 달 앞선 신호.

조달청 발주계획현황서비스에서 입찰 공고와 같은 조건(검색어가 사업명에, 발주금액이 최소 금액 이상 또는 없음, 공사·용역·물품)의
발주계획을 하루 한 번 받는다. 게시일시로 지난번 뒤를 받고(앞으로), 그와 따로 지난 1년을 밤마다 조금씩 거꾸로 채운다.
계획에 실린 입찰 공고번호(`notice_nos`)로 입찰 공고와 잇는다. 별표는 사람마다, 별표한 계획이 공고되면 홈에 한 줄.
여기 함수는 커밋하지 않는다 (`run` 만 커밋한다).
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from sqlalchemy import String, cast, delete, func, or_, select
from sqlalchemy.orm import Session

from app import bids, g2b
from app.models import AppSetting, BidNotice, BidPlan, BidPlanMark, BidSeen

log = logging.getLogger(__name__)

FROM_KEY = "bid_plans_from"  # 다음 앞으로 받기의 첫 게시일시 (지난번 성공한 때)
BACK_KEY = "bid_plans_back"  # 거꾸로 채우기가 아직 받지 않은 가장 최근 게시일시 (이 앞으로 채운다)
LAST_KEY = "bid_plans_last"  # 마지막으로 성공한 때
ERROR_KEY = "bid_plans_error"  # {"at", "message"}: 마지막 받기가 실패했을 때만

BACKFILL_DAYS = 365  # 거꾸로 채울 게시일 범위
BACKFILL_WINDOWS = 4  # 하루 밤에 거꾸로 채울 7일 조각 수 (종류 × 검색어마다 한 번씩)
KEEP_MONTHS = 12  # 발주년월이 이만큼 넘게 지난 계획은 지운다 (별표가 있으면 남긴다)


def _setting(db: Session, key: str):
    row = db.get(AppSetting, key)
    return None if row is None else row.value


def _when(db: Session, key: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(_setting(db, key)))
    except ValueError:
        return None


def _matches(p: g2b.Plan, cfg: bids.BidConfig) -> str | None:
    word = bids._matched(p.title, cfg.keywords)
    if word is None or (p.amount is not None and p.amount < cfg.min_eok * bids.EOK):
        return None
    return word


def upsert(db: Session, plans: list[g2b.Plan], now: datetime) -> tuple[int, int]:
    """조건에 맞는 계획을 넣거나 고친다. (새로 넣은 수, 고친 수). 공고번호가 처음 붙으면 `noticed_at` 을 단다."""
    cfg = bids.get_config(db)
    new = changed = 0
    for p in plans:
        word = _matches(p, cfg)
        if word is None:
            continue
        values = dict(kind=p.kind, title=p.title, agency=p.agency, year=p.year, month=p.month, amount=p.amount, method=p.method,
                      dept=p.dept, officer=p.officer, tel=p.tel, notice_nos=list(p.notice_nos), posted_at=p.posted_at,
                      changed_at=p.changed_at, keyword=word)
        row = db.scalar(select(BidPlan).where(BidPlan.no == p.no))
        if row is None:
            db.add(BidPlan(no=p.no, first_seen_at=now, updated_at=now, noticed_at=now if p.notice_nos else None, raw=dict(p.raw), **values))
            db.flush()  # 같은 받기 안에서 같은 번호가 또 와도 위 조회가 찾게
            new += 1
            continue
        if all(getattr(row, k) == v for k, v in values.items()):
            continue
        if p.notice_nos and not row.notice_nos and row.noticed_at is None:
            row.noticed_at = now
        for k, v in values.items():
            setattr(row, k, v)
        row.raw, row.updated_at = dict(p.raw), now
        changed += 1
    return new, changed


def _spans(db: Session, now: datetime) -> tuple[tuple[datetime, datetime], tuple[datetime, datetime] | None]:
    """(앞으로 받을 게시일 범위, 거꾸로 채울 범위 또는 None)."""
    floor = datetime.combine(now.date() - timedelta(days=bids.LOOKBACK_DAYS - 1), datetime.min.time())
    last = _when(db, FROM_KEY)
    forward = (max(last, floor) if last else floor, now)
    back_end = _when(db, BACK_KEY) or floor
    stop = datetime.combine(now.date() - timedelta(days=BACKFILL_DAYS), datetime.min.time())
    if back_end <= stop:
        return forward, None
    begin = max(stop, datetime.combine(back_end.date() - timedelta(days=BACKFILL_WINDOWS * bids.g2b.BID_WINDOW_DAYS), datetime.min.time()))
    return forward, (begin, back_end - timedelta(minutes=1))


def fetch(db: Session, now: datetime, opener=g2b.urlopen_bytes, tally: dict | None = None) -> tuple[int, int]:
    """앞으로 받기와 거꾸로 채우기 한 번. 조달청을 기다리는 동안 DB 에 쓰지 않는다.
    실패하면 받은 만큼은 넣고 G2BError 를 올린다 (다음 시작 시각은 그대로라 같은 범위를 다시 묻는다)."""
    cfg = bids.get_config(db)
    forward, back = _spans(db, now)
    tally = tally if tally is not None else {}
    tally.setdefault("calls", 0)
    db.commit()

    def counter(k: int) -> None:
        tally["calls"] += k

    got: list[g2b.Plan] = []
    try:
        for kind in cfg.kinds:
            for word in cfg.keywords:
                got.extend(g2b.list_plans(cfg.key, kind, word, forward[0], forward[1], now.date(), opener=opener, counter=counter))
        forward_done = True
        if back is not None:
            for kind in cfg.kinds:
                for word in cfg.keywords:
                    got.extend(g2b.list_plans(cfg.key, kind, word, back[0], back[1], now.date(), opener=opener, counter=counter))
    finally:
        result = upsert(db, got, now)
    if forward_done:
        bids._put(db, FROM_KEY, now.isoformat())
        if _when(db, BACK_KEY) is None:
            bids._put(db, BACK_KEY, forward[0].isoformat())
    if back is not None:
        bids._put(db, BACK_KEY, back[0].isoformat())
    return result


def purge(db: Session, now: datetime) -> int:
    """발주년월이 12개월 넘게 지난 계획을 지운다. 누구든 별표를 단 계획은 남긴다."""
    y, m = divmod(now.year * 12 + now.month - 1 - KEEP_MONTHS, 12)
    kept = select(BidPlanMark.plan_id).where(BidPlanMark.starred.is_(True))
    old = or_(BidPlan.year < y, (BidPlan.year == y) & (BidPlan.month < m + 1))
    ids = db.scalars(select(BidPlan.id).where(BidPlan.year.is_not(None), BidPlan.month.is_not(None), old, BidPlan.id.not_in(kept))).all()
    if ids:
        db.execute(delete(BidPlanMark).where(BidPlanMark.plan_id.in_(ids)))
        db.execute(delete(BidPlan).where(BidPlan.id.in_(ids)))
    return len(ids)


def run(db: Session, app, now: datetime) -> None:
    """밤 받기의 한 단계 (`bids.run_locked` 가 공고·개찰 결과 뒤에 부른다). 실패해도 공고 받기는 성공으로 둔다."""
    tally: dict = {"calls": 0}
    try:
        new, changed = fetch(db, now, opener=bids._opener(app), tally=tally)
        purge(db, now)
        bids._put(db, LAST_KEY, now.isoformat())
        row = db.get(AppSetting, ERROR_KEY)
        if row is not None:
            db.delete(row)
        bids.count_calls(db, tally["calls"], now.date())
        db.commit()
        log.info("발주계획 받기: 새 계획 %d, 고침 %d", new, changed)
    except Exception as e:  # noqa: BLE001
        if not isinstance(e, g2b.G2BError):
            db.rollback()
        message = e.message if isinstance(e, g2b.G2BError) else f"솔박스 안에서 오류가 났어요 ({type(e).__name__})."
        if tally["calls"]:
            bids.count_calls(db, tally["calls"], now.date())
        bids._put(db, ERROR_KEY, {"at": now.isoformat(), "message": message})
        db.commit()
        log.warning("발주계획 받기 실패: %s", g2b.mask(str(e)))


# ---- 화면이 쓰는 것 ----

def status(db: Session) -> dict:
    """목록 맨 위 한 줄: 인증키 없음 / 실패 / 마지막 받은 때 / 아직."""
    if not bids.get_config(db).key:
        return {"kind": "nokey"}
    last, err = _when(db, LAST_KEY), _setting(db, ERROR_KEY)
    back = _when(db, BACK_KEY)
    filled = None if back is None else max(0, (datetime.now().date() - back.date()).days)
    if isinstance(err, dict):
        try:
            at = datetime.fromisoformat(err.get("at") or "")
        except ValueError:
            at = None
        if last is None or at is None or at >= last:
            return {"kind": "error", "at": at, "message": err.get("message") or "", "filled": filled}
    if last is not None:
        return {"kind": "ok", "at": last, "filled": filled, "done": filled is not None and filled >= BACKFILL_DAYS}
    return {"kind": "never"}


def notices_by_no(db: Session, nos: list[str]) -> dict[str, BidNotice]:
    if not nos:
        return {}
    return {n.no: n for n in db.scalars(select(BidNotice).where(BidNotice.no.in_(nos)))}


def plans_for_notice(db: Session, no: str) -> list[BidPlan]:
    """이 공고번호를 실은 발주계획 (공고 상세의 "발주계획" 줄)."""
    return list(db.scalars(select(BidPlan).where(cast(BidPlan.notice_nos, String).like(f'%"{no}"%')).order_by(BidPlan.id)))


def mark_seen(db: Session, user, now: datetime) -> None:
    row = db.get(BidSeen, user.id)
    if row is None:
        db.add(BidSeen(user_id=user.id, seen_at=datetime.min, plans_seen_at=now))
    else:
        row.plans_seen_at = now


def noticed_count(db: Session, user) -> int:
    """내가 별표한 계획 중 별표한 뒤, 그리고 발주계획 목록을 마지막으로 연 뒤 공고된 것의 수 (홈 한 줄)."""
    seen = select(BidSeen.plans_seen_at).where(BidSeen.user_id == user.id).scalar_subquery()
    q = (select(func.count()).select_from(BidPlan).join(BidPlanMark, BidPlanMark.plan_id == BidPlan.id)
         .where(BidPlanMark.user_id == user.id, BidPlanMark.starred.is_(True), BidPlan.noticed_at.is_not(None),
                BidPlan.noticed_at > BidPlanMark.updated_at, or_(seen.is_(None), BidPlan.noticed_at > seen)))
    return db.scalar(q) or 0


def when_text(p: BidPlan) -> str:
    if p.year and p.month:
        return f"{p.year}.{p.month:02d}"
    return str(p.year or "")
