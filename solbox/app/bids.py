"""입찰 공고 (2026-12-10, 설계 docs/superpowers/specs/2026-12-10-bid-notices-design.md): 조건·저장·새 공고 규칙.

조달청 호출은 `app/g2b.py` 가, 화면은 `routers/bids.py` 가 맡는다. 여기 함수는 커밋하지 않는다 (부른 쪽이 커밋한다).
"""
from __future__ import annotations

import logging
import threading
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app import g2b
from app.models import AppSetting, BidNotice, BidNoticeMark, BidSeen

CONFIG_KEY = "bids_config"
CALLS_KEY = "bids_calls"
LAST_SUCCESS_KEY = "bids_last_success"
LAST_ATTEMPT_KEY = "bids_last_attempt"
LAST_ERROR_KEY = "bids_last_error"  # {"at", "message", "permanent", "key_tail"}

DEFAULT_KEYWORDS = ["전기", "통신"]
DEFAULT_MIN_EOK = 10
EOK = 100_000_000
log = logging.getLogger(__name__)

LOOKBACK_DAYS = 7  # 처음 조회와 최대 조회 기간
KEEP_DAYS = 90  # 마감이 이만큼 넘게 지난 공고는 지운다 (별표·메모가 있으면 남긴다)


@dataclass
class BidConfig:
    key: str = ""
    keywords: list[str] = field(default_factory=lambda: list(DEFAULT_KEYWORDS))
    min_eok: int = DEFAULT_MIN_EOK
    kinds: list[str] = field(default_factory=lambda: list(g2b.KINDS))


@dataclass
class RefreshResult:
    new: int
    corrected: int


def _setting(db: Session, key: str):
    row = db.get(AppSetting, key)
    return None if row is None else row.value


def _put(db: Session, key: str, value) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


def get_config(db: Session) -> BidConfig:
    v = _setting(db, CONFIG_KEY)
    if not isinstance(v, dict):
        return BidConfig()
    cfg = BidConfig()
    cfg.key = str(v.get("key") or "")
    words = [str(w).strip() for w in v.get("keywords") or [] if str(w).strip()]
    cfg.keywords = words or list(DEFAULT_KEYWORDS)
    try:
        cfg.min_eok = max(0, int(v.get("min_eok", DEFAULT_MIN_EOK)))
    except (TypeError, ValueError):
        cfg.min_eok = DEFAULT_MIN_EOK
    kinds = [k for k in v.get("kinds") or [] if k in g2b.KINDS]
    cfg.kinds = kinds or list(g2b.KINDS)
    return cfg


def save_config(db: Session, cfg: BidConfig) -> None:
    _put(db, CONFIG_KEY, asdict(cfg))


def key_tail(key: str) -> str:
    """화면에 보일 인증키 끝 4자 (나머지는 가린다)."""
    return key[-4:] if key else ""


# ---- 하루 호출 수 (공고 조회 + 파트너 후보 찾기 합산) ----

def calls_today(db: Session, today: date) -> int:
    v = _setting(db, CALLS_KEY)
    if isinstance(v, dict) and v.get("date") == today.isoformat():
        return int(v.get("n") or 0)
    return 0


def count_calls(db: Session, n: int, today: date) -> int:
    total = calls_today(db, today) + n
    _put(db, CALLS_KEY, {"date": today.isoformat(), "n": total})
    return total


# ---- 저장 ----

def _price(n: g2b.Notice) -> int | None:
    """금액 기준: 추정가격, 없으면 배정예산 (둘 다 없으면 None = 넣는다)."""
    return n.est_price if n.est_price is not None else n.budget


def _matched(title: str, keywords: list[str]) -> str | None:
    for w in keywords:
        if w and w in title:
            return w
    return None


def upsert(db: Session, notices: list[g2b.Notice], now: datetime) -> tuple[int, int]:
    """조건(검색어가 공고명에, 금액 기준 이상)에 맞는 공고를 넣거나 정정한다. (새로 넣은 수, 정정한 수)."""
    cfg = get_config(db)
    floor = cfg.min_eok * EOK
    new = corrected = 0
    for n in notices:
        word = _matched(n.title, cfg.keywords)
        price = _price(n)
        if not n.no or word is None or (price is not None and price < floor):
            continue
        row = db.scalar(select(BidNotice).where(BidNotice.no == n.no))
        if row is None:
            db.add(BidNotice(no=n.no, ord=n.ord, kind=n.kind, title=n.title, agency=n.agency, demand_agency=n.demand_agency,
                             est_price=n.est_price, budget=n.budget, posted_at=n.posted_at, closes_at=n.closes_at,
                             opens_at=n.opens_at, url=n.url, keyword=word, corrected=False, first_seen_at=now,
                             updated_at=now, raw=dict(n.raw)))
            db.flush()  # 같은 호출 안에서 같은 공고번호가 또 와도 위 조회가 찾게
            new += 1
        elif n.ord > row.ord:
            row.ord, row.kind, row.title, row.agency, row.demand_agency = n.ord, n.kind, n.title, n.agency, n.demand_agency
            row.est_price, row.budget, row.posted_at, row.closes_at, row.opens_at = n.est_price, n.budget, n.posted_at, n.closes_at, n.opens_at
            row.url, row.keyword, row.raw = n.url, word, dict(n.raw)
            row.corrected, row.updated_at = True, now
            corrected += 1
    return new, corrected


def _window_start(db: Session, now: datetime) -> datetime:
    floor = now - timedelta(days=LOOKBACK_DAYS)
    try:
        last = datetime.fromisoformat(str(_setting(db, LAST_SUCCESS_KEY)))
    except ValueError:
        return floor
    return max(last, floor)


def refresh(db: Session, now: datetime, opener=g2b.urlopen_bytes) -> RefreshResult:
    """조건의 종류 × 검색어마다 조달청에 묻고 저장한다. 실패하면 `G2BError` 를 그대로 올린다 (마지막 성공 시각은 그대로).
    그때까지 받은 공고·호출 수는 세션에 남는다: 부른 쪽이 오류를 적고 커밋해도 된다 (다음 조회가 같은 기간을 다시 묻는다)."""
    cfg = get_config(db)
    if not cfg.key:
        raise g2b.G2BError("nokey", "인증키가 없어요. 관리 › 입찰 공고 설정에서 넣어 주세요.", permanent=True)
    begin = _window_start(db, now)
    today = now.date()
    total = RefreshResult(0, 0)
    for kind in cfg.kinds:
        for word in cfg.keywords:
            notices = g2b.list_notices(cfg.key, kind, word, begin, now, cfg.min_eok * EOK, opener=opener,
                                       counter=lambda k: count_calls(db, k, today))
            new, corrected = upsert(db, notices, now)
            total.new += new
            total.corrected += corrected
    _put(db, LAST_SUCCESS_KEY, now.isoformat())
    return total


# ---- 새 공고 ----

def seen_at(db: Session, user) -> datetime | None:
    row = db.get(BidSeen, user.id)
    return None if row is None else row.seen_at


def new_count(db: Session, user) -> int:
    """그 사람이 목록을 마지막으로 연 뒤 들어온 공고 수 (한 번도 안 열었으면 모두)."""
    seen = select(BidSeen.seen_at).where(BidSeen.user_id == user.id).scalar_subquery()
    q = select(func.count()).select_from(BidNotice).where(or_(seen.is_(None), BidNotice.first_seen_at > seen))  # 질의 하나 (홈·모든 화면의 메뉴 숫자)
    return db.scalar(q) or 0


def is_new(row: BidNotice, seen: datetime | None) -> bool:
    return seen is None or row.first_seen_at > seen


def mark_seen(db: Session, user, now: datetime) -> None:
    row = db.get(BidSeen, user.id)
    if row is None:
        db.add(BidSeen(user_id=user.id, seen_at=now))
    else:
        row.seen_at = now


# ---- 보관 ----

def purge(db: Session, now: datetime) -> int:
    """마감(없으면 처음 본 때)이 90일 넘게 지난 공고를 지운다. 누구든 별표나 메모를 단 공고는 남긴다."""
    cutoff = now - timedelta(days=KEEP_DAYS)
    kept = select(BidNoticeMark.notice_id).where(or_(BidNoticeMark.starred.is_(True), BidNoticeMark.memo != ""))
    ids = db.scalars(select(BidNotice.id).where(
        func.coalesce(BidNotice.closes_at, BidNotice.first_seen_at) < cutoff, BidNotice.id.not_in(kept))).all()
    if not ids:
        return 0
    db.execute(delete(BidNoticeMark).where(BidNoticeMark.notice_id.in_(ids)))
    db.execute(delete(BidNotice).where(BidNotice.id.in_(ids)))
    return len(ids)


# ---- 하루 한 번 받기 · 지금 확인 (스케줄러 `scheduler._run_bids` 와 관리 화면이 부른다) ----

_LOCK = threading.Lock()  # 공고 조회는 한 번에 하나만 (밤 점검과 "지금 확인" 이 겹치지 않게)


def _opener(app):
    return getattr(app.state, "g2b_opener", None) or g2b.urlopen_bytes


def last_error(db: Session) -> dict | None:
    v = _setting(db, LAST_ERROR_KEY)
    return v if isinstance(v, dict) else None


def last_success(db: Session) -> datetime | None:
    try:
        return datetime.fromisoformat(str(_setting(db, LAST_SUCCESS_KEY)))
    except ValueError:
        return None


def run_locked(app, now: datetime) -> None:
    """`_LOCK` 을 쥔 쪽이 부른다. 받고, 오래된 것을 지우고, 결과(성공 시각 또는 오류)를 적는다. 예외를 밖으로 내지 않는다."""
    with app.state.session_factory() as db:
        _put(db, LAST_ATTEMPT_KEY, now.isoformat())
        db.commit()
        key = get_config(db).key
        try:
            result = refresh(db, now, opener=_opener(app))
            purge(db, now)
            row = db.get(AppSetting, LAST_ERROR_KEY)
            if row is not None:
                db.delete(row)
            db.commit()
            log.info("입찰 공고 받기: 새 공고 %d, 정정 %d", result.new, result.corrected)
        except g2b.G2BError as e:
            _record_error(db, now, e.message, e.permanent, key)
            log.warning("입찰 공고 받기 실패: %s", g2b.mask(str(e)))
        except Exception as e:  # 뜻밖의 오류도 화면에 "실패" 로 보인다 (자세한 것은 로그)
            db.rollback()
            _record_error(db, now, f"솔박스 안에서 오류가 났어요 ({type(e).__name__}).", False, key)
            log.exception("입찰 공고 받기 오류")


def _record_error(db: Session, now: datetime, message: str, permanent: bool, key: str) -> None:
    _put(db, LAST_ERROR_KEY, {"at": now.isoformat(), "message": message, "permanent": permanent, "key_tail": key_tail(key)})
    db.commit()


def refresh_now(app, who: str) -> bool:
    """관리자의 "지금 확인": 배경 스레드로 돌린다. 이미 돌고 있으면 False."""
    if not _LOCK.acquire(blocking=False):
        return False

    def work():
        try:
            run_locked(app, datetime.now())
        finally:
            _LOCK.release()

    log.info("입찰 공고 지금 확인: %s", who)
    t = threading.Thread(target=work, name="bids-refresh", daemon=True)
    app.state.bids_thread = t
    t.start()
    return True
