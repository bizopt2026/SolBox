"""입찰 공고 (2026-12-10, 설계 docs/superpowers/specs/2026-12-10-bid-notices-design.md): 조건·저장·새 공고 규칙.

조달청 호출은 `app/g2b.py` 가, 화면은 `routers/bids.py` 가 맡는다. 여기 함수는 커밋하지 않는다 (부른 쪽이 커밋한다).
"""
from __future__ import annotations

import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from urllib.parse import urlparse

from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from app import g2b, materials, regions
from app.models import AIThread, AppSetting, BidCorp, BidNotice, BidNoticeMark, BidSeen, MaterialUse, Opportunity

CONFIG_KEY = "bids_config"
CALLS_KEY = "bids_calls"
LAST_SUCCESS_KEY = "bids_last_success"
LAST_ATTEMPT_KEY = "bids_last_attempt"
LAST_ERROR_KEY = "bids_last_error"  # {"at", "message", "permanent", "key_tail"}
RESULTS_ERROR_KEY = "bids_results_error"  # {"at", "message"}: 마지막 결과 확인이 실패했을 때만

DEFAULT_KEYWORDS = ["전기", "통신"]
DEFAULT_MIN_EOK = 10
EOK = 100_000_000
log = logging.getLogger(__name__)

LOOKBACK_DAYS = 7  # 처음 조회와 최대 조회 기간
MEMO_MAX = 4000  # 사람마다의 공고 메모(`BidNoticeMark.memo`) 상한: 메모 폼과 AI 대화의 [반영]이 같이 쓴다
KEEP_DAYS = 90  # 마감이 이만큼 넘게 지난 공고는 지운다 (별표·메모·AI 대화가 있으면 남긴다)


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


def eok(v: int | None) -> str:
    """금액 글 ("32억 5천만 원"). 없으면 빈 글자. 적는 법은 money.format_amount 한 곳이 정한다 (화면·AI 대화 맥락이 같이 쓴다)."""
    from app.money import format_amount

    return format_amount(v)


def key_tail(key: str) -> str:
    """화면에 보일 인증키 끝 4자 (나머지는 가린다)."""
    return key[-4:] if key else ""


# ---- 하루 호출 수 (공고 조회 + 파트너 후보 찾기 합산) ----

def calls_today(db: Session, today: date) -> int:
    row = db.get(AppSetting, CALLS_KEY, populate_existing=True)  # 다른 세션이 막 더한 값을 덮어쓰지 않게 늘 새로 읽는다
    v = None if row is None else row.value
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


def _floor(now: datetime) -> datetime:
    # 달력 날짜로 7일(오늘 포함) 첫머리: 조달청 02 판의 한 번 조회 한도 안이라 나눠 부르지 않는다
    return datetime.combine(now.date() - timedelta(days=LOOKBACK_DAYS - 1), datetime.min.time())


def _window_start(db: Session, now: datetime) -> datetime:
    floor = _floor(now)
    try:
        last = datetime.fromisoformat(str(_setting(db, LAST_SUCCESS_KEY)))
    except ValueError:
        return floor
    return max(last, floor)


# ---- 받지 못한 기간 (2026-12-15 종합 검토): 서버가 7일 넘게 꺼져 있으면 조회 기간 밖의 공고는 다시 받지 않는다.
# 조용히 빠지지 않게 그 기간을 적어 두고 입찰 공고 목록 위에 보인다 (조달청에 거슬러 묻지 않는다: 하루 호출 한도).
GAPS_KEY = "bids_gaps"  # [{"start", "end"}]: 받지 못한 기간 (end 는 다시 받기 시작한 때)
GAPS_KEEP = 5


def _note_gap(db: Session, now: datetime) -> None:
    """받기에 성공하기 직전에 부른다: 마지막 성공이 조회 기간 첫머리보다 앞이면 그 사이를 적는다."""
    last, floor = last_success(db), _floor(now)
    if last is None or last >= floor:
        return
    keep = [g for g in (_setting(db, GAPS_KEY) or []) if isinstance(g, dict)]
    keep.append({"start": last.isoformat(), "end": floor.isoformat()})
    _put(db, GAPS_KEY, keep[-GAPS_KEEP:])


def gaps(db: Session, now: datetime) -> list[dict]:
    """목록 위에 보일 받지 못한 기간 [{"start", "end", "pending"}] (오래된 것부터).
    적어 둔 기간은 공고 보관 기간(`KEEP_DAYS`) 동안 보이고, 마지막 성공이 지금 조회 기간보다 앞이면
    다음 받기에서도 빠질 기간을 `pending` 으로 덧붙인다."""
    out = []
    for g in _setting(db, GAPS_KEY) or []:
        try:
            start, end = datetime.fromisoformat(g["start"]), datetime.fromisoformat(g["end"])
        except (TypeError, KeyError, ValueError):
            continue
        if now - end <= timedelta(days=KEEP_DAYS):
            out.append({"start": start, "end": end, "pending": False})
    last, floor = last_success(db), _floor(now)
    if last is not None and last < floor:
        out.append({"start": last, "end": floor, "pending": True})
    return out


def refresh(db: Session, now: datetime, opener=g2b.urlopen_bytes, tally: dict | None = None) -> RefreshResult:
    """조건의 종류 × 검색어마다 조달청에 묻고 저장한다. 실패하면 `G2BError` 를 그대로 올린다 (마지막 성공 시각은 그대로).
    조달청을 기다리는 동안에는 DB 에 쓰지 않는다 (SQLite 쓰기 잠금을 쥐면 다른 화면의 저장이 "database is locked" 로 실패한다):
    모두 받은 뒤(또는 실패한 그 자리에서) 받은 공고와 호출 수를 한꺼번에 세션에 넣는다. 커밋은 부른 쪽이 한다.
    `tally` 를 주면 부른 호출 수를 `tally["calls"]` 에 적는다 (부른 쪽이 되돌린 뒤에도 셀 수 있게)."""
    cfg = get_config(db)
    if not cfg.key:
        raise g2b.G2BError("nokey", "인증키가 없어요. 관리 › 입찰 공고 설정에서 넣어 주세요.", permanent=True)
    begin = _window_start(db, now)
    tally = tally if tally is not None else {}
    tally["calls"] = 0

    def counter(k: int) -> None:
        tally["calls"] += k

    fetched: list[g2b.Notice] = []

    def store() -> RefreshResult:
        new, corrected = upsert(db, fetched, now)
        if tally["calls"]:
            count_calls(db, tally["calls"], now.date())
        return RefreshResult(new, corrected)

    try:
        for kind in cfg.kinds:
            for word in cfg.keywords:
                fetched.extend(g2b.list_notices(cfg.key, kind, word, begin, now, cfg.min_eok * EOK, opener=opener, counter=counter))
    except Exception:
        store()  # 받은 만큼은 남기고 호출 수도 센다 (다음 조회가 같은 기간을 다시 묻는다)
        raise
    result = store()
    _note_gap(db, now)
    _put(db, LAST_SUCCESS_KEY, now.isoformat())
    return result


# ---- 개찰 결과 따라가기 (낙찰정보, 하루 한 번 공고 조회 뒤) ----

RESULT_WAIT_DAYS = 14  # 개찰 뒤 이만큼 지나도 결과가 없으면 "결과를 찾지 못함" 으로 보인다


def result_of(a: g2b.Award) -> dict:
    return {"winner": a.winner, "biz_no": a.biz_no, "amount": a.amount, "rate": a.rate, "participants": a.participants,
            "opened_at": a.opened_at.isoformat() if a.opened_at else "", "decided_on": a.decided_on.isoformat() if a.decided_on else "",
            "ord": a.ord, "ceo": a.ceo, "address": a.address, "tel": a.tel}


def _better(a: g2b.Award, b: g2b.Award) -> bool:
    """같은 공고의 낙찰 줄이 여럿이면 차수가 높고, 그다음 늦게 정해진 것."""
    return (a.ord, a.decided_on or date.min) > (b.ord, b.decided_on or date.min)


def apply_results(db: Session, awards: list[g2b.Award], now: datetime) -> int:
    """저장한 공고와 공고번호가 같은 낙찰을 그 공고의 결과로 붙인다. 붙인(바뀐) 공고 수."""
    best: dict[str, g2b.Award] = {}
    for a in awards:
        if a.bid_no and (a.bid_no not in best or _better(a, best[a.bid_no])):
            best[a.bid_no] = a
    if not best:
        return 0
    changed = 0
    for row in db.scalars(select(BidNotice).where(BidNotice.no.in_(list(best)))):
        value = result_of(best[row.no])
        if row.result != value:
            row.result, row.result_at = value, now
            changed += 1
    return changed


RESULT_MAX_CALLS = 60  # 하루 결과 확인 호출 상한 (공고마다 한 번)


def results_due(db: Session, now: datetime) -> list[BidNotice]:
    """결과를 물을 공고: 개찰이 지났고 2주 안이며 아직 결과가 없는 것, 오래 기다린 것부터."""
    since = now - timedelta(days=RESULT_WAIT_DAYS)
    return list(db.scalars(select(BidNotice).where(BidNotice.result.is_(None), BidNotice.opens_at.is_not(None),
                                                   BidNotice.opens_at <= now, BidNotice.opens_at >= since)
                           .order_by(BidNotice.opens_at, BidNotice.id).limit(RESULT_MAX_CALLS)))


def fetch_results(db: Session, now: datetime, opener=g2b.urlopen_bytes, tally: dict | None = None) -> int:
    """개찰이 지난 저장 공고마다 낙찰 결과를 공고번호로 묻고 붙인다 (하루 최대 `RESULT_MAX_CALLS` 번).
    조달청을 기다리는 동안에는 DB 에 쓰지 않는다. 실패하면 그때까지 받은 것은 붙이고 G2BError 를 올린다."""
    key = get_config(db).key
    due = [(r.no, r.kind) for r in results_due(db, now) if r.kind in g2b.KINDS]
    tally = tally if tally is not None else {}
    tally.setdefault("calls", 0)
    db.commit()  # 기다리는 동안 트랜잭션을 열어 두지 않는다

    def counter(k: int) -> None:
        tally["calls"] += k

    awards: list[g2b.Award] = []
    try:
        for no, kind in due:
            awards.extend(g2b.awards_for(key, kind, no, opener=opener, counter=counter))
    finally:
        changed = apply_results(db, awards, now)
    row = db.get(AppSetting, RESULTS_ERROR_KEY)
    if row is not None:
        db.delete(row)
    return changed


def result_missing(row: BidNotice, now: datetime) -> bool:
    """개찰 뒤 2주가 지나도 낙찰 결과가 없는지 (유찰·재공고일 수 있다)."""
    return row.result is None and row.opens_at is not None and row.opens_at < now - timedelta(days=RESULT_WAIT_DAYS)


def results_error(db: Session) -> dict | None:
    v = _setting(db, RESULTS_ERROR_KEY)
    return v if isinstance(v, dict) else None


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
    """마감(없으면 처음 본 때)이 90일 넘게 지난 공고를 지운다. 누구든 별표나 메모를 단 공고, AI 대화가 있는 공고, 리서치 자료를 붙인 공고, 영업기회를 만든 공고는 남긴다."""
    cutoff = now - timedelta(days=KEEP_DAYS)
    kept = select(BidNoticeMark.notice_id).where(or_(BidNoticeMark.starred.is_(True), BidNoticeMark.memo != ""))
    talked = select(AIThread.target_id).where(AIThread.target_type == "bid_notice")
    attached = select(MaterialUse.target_id).where(MaterialUse.target_type == "bid_notice", MaterialUse.attached_at.is_not(None))
    ours = select(Opportunity.source_id).where(Opportunity.source_type == "bid_notice", Opportunity.source_id.is_not(None))
    ids = db.scalars(select(BidNotice.id).where(
        func.coalesce(BidNotice.closes_at, BidNotice.first_seen_at) < cutoff, BidNotice.id.not_in(kept), BidNotice.id.not_in(talked),
        BidNotice.id.not_in(attached), BidNotice.id.not_in(ours))).all()
    if not ids:
        return 0
    materials.forget(db, "bid_notice", ids)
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
        tally: dict = {}
        try:
            result = refresh(db, now, opener=_opener(app), tally=tally)
            purge(db, now)
            row = db.get(AppSetting, LAST_ERROR_KEY)
            if row is not None:
                db.delete(row)
            db.commit()
            log.info("입찰 공고 받기: 새 공고 %d, 정정 %d", result.new, result.corrected)
            _run_results(db, app, now)
            from app import bid_plans

            bid_plans.run(db, app, now)  # 발주계획 (2026-12-10 2단계): 실패해도 공고 받기는 성공
        except g2b.G2BError as e:
            _record_error(db, now, e.message, e.permanent, key)
            log.warning("입찰 공고 받기 실패: %s", g2b.mask(str(e)))
        except Exception as e:  # 뜻밖의 오류도 화면에 "실패" 로 보인다 (자세한 것은 로그)
            db.rollback()
            if tally.get("calls"):
                count_calls(db, tally["calls"], now.date())  # 되돌린 뒤에도 이미 부른 호출은 센다
            _record_error(db, now, f"솔박스 안에서 오류가 났어요 ({type(e).__name__}).", False, key)
            log.exception("입찰 공고 받기 오류")


def _run_results(db: Session, app, now: datetime) -> None:
    """개찰 결과 따라가기. 실패해도 공고 받기는 성공으로 둔다 (결과 확인 실패만 따로 적는다)."""
    tally: dict = {"calls": 0}
    try:
        changed = fetch_results(db, now, opener=_opener(app), tally=tally)
        count_calls(db, tally["calls"], now.date())
        db.commit()
        log.info("입찰 공고 개찰 결과: %d건 붙임", changed)
    except Exception as e:  # noqa: BLE001
        if not isinstance(e, g2b.G2BError):
            db.rollback()  # 뜻밖의 오류는 되돌린다 (조달청 오류면 그때까지 붙인 결과는 남긴다)
        message = e.message if isinstance(e, g2b.G2BError) else f"솔박스 안에서 오류가 났어요 ({type(e).__name__})."
        if tally["calls"]:
            count_calls(db, tally["calls"], now.date())
        _put(db, RESULTS_ERROR_KEY, {"at": now.isoformat(), "message": message})
        db.commit()
        log.warning("입찰 공고 개찰 결과 확인 실패: %s", g2b.mask(str(e)))


def _record_error(db: Session, now: datetime, message: str, permanent: bool, key: str) -> None:
    _put(db, LAST_ERROR_KEY, {"at": now.isoformat(), "message": message, "permanent": permanent, "key_tail": key_tail(key)})
    db.commit()


def refresh_running() -> bool:
    """공고 조회(밤 점검이나 "지금 확인")가 지금 돌고 있는지."""
    return _LOCK.locked()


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


# ---- 파트너 후보 찾기 (조달청 낙찰 결과에서, 배경 스레드) ----

MAX_CALLS_PER_SEARCH = 70  # 한 번 누를 때 호출 상한 (낙찰 조회가 달력 7일 조각이라 12개월이 53~60번)
DAILY_CALL_LIMIT = 800  # 하루 호출(공고 조회와 합산)이 이만큼이면 후보 찾기를 막는다 (밤 공고 조회 몫을 남긴다)
LOOKBACK_MONTHS = 12
PRICE_BAND = (1 / 3, 3)  # 이 공고 금액의 1/3 ~ 3배 낙찰만
MAX_CANDIDATES = 30

_CAND_LOCK = threading.Lock()
_CAND_RUNNING: set[int] = set()  # 지금 후보를 찾는 공고 번호들 (공고마다 하나만)


def candidate_key(c: dict) -> str:
    """후보 한 줄의 열쇠: 사업자번호, 없으면 "name:<이름>" (등록 폼의 `biz_no` 칸 값)."""
    return c.get("biz_no") or f"name:{c.get('name', '')}"


RECENT_WINS = 5  # 후보마다 펼쳐 보이는 최근 낙찰 수


def _region(address: str) -> str:
    """소재지의 앞 두 마디, 시·도는 줄여서 (예: "경상북도 울진군 …" → "경북 울진군")."""
    words = address.split()[:2]
    if words:
        words[0] = regions.SIDO_FULL.get(words[0], words[0])
    return " ".join(words)


# ---- 발주 지역과 지역 우선 정렬 (2026-12-15) ----

# 지역 제한 칸 (조달청 응답, 칸 이름은 실제 응답으로 확인 전이라 있는 것만 본다). 참가가능지역이 있으면 그 지역 업체만 참가할 수 있다
LIMIT_FIELDS = ("prtcptPsblRgnNm", "prtcptLmtRgnNm")
LIMIT_BASIS_FIELD = "rgnLmtBidLocplcJdgmBssNm"  # 지역제한 소재지 판단 기준 (예: 본사 소재지). 글로만 보인다
DUTY_FIELDS = ("jntcontrctDutyRgnNm1", "jntcontrctDutyRgnNm2", "jntcontrctDutyRgnNm3")  # 지역의무 공동도급 지역
# 나라장터 지역 칸에 지역 대신 "공고서참조"가 적힌 공고 (2026-12-16 회사 PC: 지역의무 공동도급 조건이 공고서 본문에만 있었다).
# 어느 칸에 오는지 아직 몰라 지역·제한·공동도급 칸 이름(rgn·Rgn·Lmt 가 든 칸)을 모두 본다
_DOC_REF_RE = re.compile(r"공고서\s*참조")
# 공고서 첨부 링크 칸 (예상: ntceSpecDocUrl1~10·ntceSpecFileNm1~10·stdNtceDocUrl, 실제 칸 이름은 회사 PC 에서 확인 전).
# 서버는 받지 않는다: 사내망에서 못 받을 수 있어 사용자 브라우저가 나라장터 주소를 바로 연다 (2026-12-16 실장님 결정)
_DOC_URL_KEY_RE = re.compile(r"(Spec|Std|Atch|File).*Url|Url.*(Doc|File)", re.I)
_DOC_SKIP_KEYS = {"bidNtceDtlUrl", "bidNtceUrl"}
TIER_IN, TIER_NEAR, TIER_OTHER, TIER_UNKNOWN, TIER_OUT = 0, 1, 2, 3, 4  # 지역 내 → 인접 → 다른 지역 → 지역 모름 → 지역 제한 밖


def _raw_text(raw: dict, keys) -> str:
    return ", ".join(v for v in (str(raw.get(k) or "").strip() for k in keys) if v)


def bid_region(notice: BidNotice) -> dict:
    """공고의 발주 지역. 정하는 순서: ① 지역 제한(참가가능지역) ② 지역의무 공동도급 지역 ③ 수요기관 이름 ④ 공고기관 이름 ⑤ 모름.

    수요기관이 공고기관보다 먼저다: 지방조달청은 입찰 절차만 맡고 조달청 본청(대전)은 전국 공고도 내서, 일을 맡기는 곳(현장)과 다를 수 있다.
    돌려주는 것: sidos(지역 내 시·도), near(인접 시·도), source(어디서 정했나), basis(그 글),
    limit(참가 가능 시·도, 없으면 []), limit_text(지역 제한 칸 글), limit_basis(소재지 판단 기준), duty(의무 공동도급 시·도), duty_text,
    doc_ref(지역 조건을 공고서에서 확인해야 함: 칸이 "공고서참조"이거나 칸 글에서 시·도를 못 읽음),
    region_unread(공고 자료에서 지역 제한·공동도급 조건을 하나도 못 읽음: 칸이 없거나 비어 있음).
    """
    raw = notice.raw if isinstance(notice.raw, dict) else {}
    limit_text, duty_text = _raw_text(raw, LIMIT_FIELDS[:1]) or _raw_text(raw, LIMIT_FIELDS[1:]), _raw_text(raw, DUTY_FIELDS)
    limit, duty = regions.sidos_in(limit_text), regions.sidos_in(duty_text)
    if limit:
        sidos, source, basis = limit, "지역 제한", limit_text
    elif duty:
        sidos, source, basis = duty, "지역의무 공동도급", duty_text
    elif (s := regions.sido_of(notice.demand_agency or "")):
        sidos, source, basis = [s], "수요기관", notice.demand_agency
    elif (s := regions.sido_of(notice.agency or "")):
        sidos, source, basis = [s], "공고기관", notice.agency
    else:
        sidos, source, basis = [], "", ""
    near = list(dict.fromkeys(x for s in sidos for x in regions.neighbors(s) if x not in sidos))
    # 지역 조건이 공고서에 있다: 칸이 "공고서참조"이거나, 지역 제한·공동도급 칸에 글은 있는데 시·도를 못 읽었다
    doc_ref = any(isinstance(v, str) and _DOC_REF_RE.search(v) for k, v in raw.items() if re.search("rgn|Lmt", k, re.I)) \
        or bool(limit_text and not limit) or bool(duty_text and not duty)
    # 공고 자료로는 지역 조건을 모른다: 칸이 없거나 비어 있다 (2026-12-16 회사 PC: 나라장터 화면은 "공고서참조"인데 조회 자료에서는 지역 칸을 못 읽은 공고).
    # 칸 이름만 보면 빈 칸("")이 있을 때 놓친다 → 읽은 값으로 정한다.
    region_unread = not (limit or duty or doc_ref)
    return {"doc_ref": doc_ref, "region_unread": region_unread, "sidos": sidos, "near": near, "source": source, "basis": basis, "limit": limit, "limit_text": limit_text,
            "limit_basis": str(raw.get(LIMIT_BASIS_FIELD) or "").strip(), "duty": duty, "duty_text": duty_text}


def _g2b_link(v) -> str:
    """나라장터(g2b.go.kr) http(s) 주소만 (다른 곳 주소는 버린다)."""
    v = str(v or "").strip()
    try:
        u = urlparse(v)
    except ValueError:
        return ""
    host = (u.hostname or "").lower()
    return v if u.scheme in ("http", "https") and (host == "g2b.go.kr" or host.endswith(".g2b.go.kr")) else ""


def doc_files(notice: BidNotice) -> list[dict]:
    """공고서 첨부 [{name, url}] (칸 이름 순, 같은 주소는 한 번). 이름 칸이 없으면 "공고서 n", 표준공고서는 "표준 공고서"."""
    raw = notice.raw if isinstance(notice.raw, dict) else {}
    keys = sorted((k for k in raw if k not in _DOC_SKIP_KEYS and _DOC_URL_KEY_RE.search(k)),
                  key=lambda k: (re.sub(r"\d+$", "", k), int(m.group()) if (m := re.search(r"\d+$", k)) else 0))
    out, seen = [], set()
    for k in keys:
        url = _g2b_link(raw[k])
        if not url or url in seen:
            continue
        seen.add(url)
        name = next((str(raw[n]).strip() for n in (k.replace("DocUrl", "FileNm"), k.replace("Url", "FileNm"), k.replace("Url", "Nm"))
                     if n != k and str(raw.get(n) or "").strip()), "")
        out.append({"name": name or ("표준 공고서" if k.lower().startswith("std") else f"공고서 {len(out) + 1}"), "url": url})
    return out


def firm_sido(c: dict) -> str:
    """후보 업체의 시·도: 낙찰 자료의 소재지 → 조달업체 정보의 주소 → 지역 칸."""
    corp = c.get("corp") or {}
    for text in (c.get("address"), corp.get("address"), corp.get("region")):
        s = regions.sido_of(text or "")
        if s:
            return s
    return ""


def _license_miss(c: dict) -> bool:
    return bool(c.get("corp", {}).get("industries")) and not c.get("fit")


def rank_by_region(rows: list[dict], region: dict) -> None:
    """후보마다 `sido`·`tier`·`limit_ok`(지역 제한이 있을 때 True/False, 업체 지역을 모르면 None)를 달고
    지역 내 → 인접 → 다른 지역 → 지역 모름 → 지역 제한 밖 순, 같은 칸 안에서는 업종 맞음이 위로 다시 늘어놓는다 (그 밖은 지금 순서 그대로).
    발주 지역을 모르면 지역으로 나누지 않는다 (지역 제한 밖만 아래로)."""
    sidos, near, limit = set(region.get("sidos") or ()), set(region.get("near") or ()), set(region.get("limit") or ())
    for c in rows:
        s = firm_sido(c)
        c["sido"] = s
        c["limit_ok"] = (s in limit if s else None) if limit else None
        if c["limit_ok"] is False:
            c["tier"] = TIER_OUT
        elif not sidos:
            c["tier"] = TIER_IN
        elif not s:
            c["tier"] = TIER_UNKNOWN
        else:
            c["tier"] = TIER_IN if s in sidos else TIER_NEAR if s in near else TIER_OTHER
    rows.sort(key=lambda c: (c.get("tier", TIER_IN), _license_miss(c)))


def candidates_for(notice: BidNotice, awards: list[g2b.Award]) -> list[dict]:
    """금액 띠 안의 낙찰을 업체(사업자번호, 없으면 이름)별로 센다. 발주 지역 순(`rank_by_region`) 안에서 낙찰 수 많은 순 → 최근 순, 최대 30줄.
    지역 순으로 먼저 늘어놓은 뒤 자른다 (낙찰 수로 먼저 자르면 지역 업체가 빠진다).

    줄마다 펼쳐 볼 회사 정보(대표자·소재지·전화, 조달청이 준 것만)와 낙찰 합계·평균 낙찰률·최근 낙찰 몇 건을 함께 담는다.
    """
    price = notice.est_price if notice.est_price is not None else notice.budget
    low, high = (price * PRICE_BAND[0], price * PRICE_BAND[1]) if price else (None, None)
    groups: dict[str, dict] = {}
    seen: set[tuple[str, str]] = set()
    for a in awards:
        if low is not None and (a.amount is None or not low <= a.amount <= high):
            continue
        key = a.biz_no or f"name:{a.winner}"
        if (a.bid_no, key) in seen:  # 같은 낙찰이 두 조각에 걸쳐 와도 한 번
            continue
        seen.add((a.bid_no, key))
        g = groups.setdefault(key, {"name": a.winner, "biz_no": a.biz_no, "wins": 0, "last_title": "", "last_date": "", "last_amount": None,
                                    "ceo": "", "address": "", "region": "", "tel": "", "total": 0, "rates": [], "recent": []})
        g["wins"] += 1
        g["total"] += a.amount or 0
        if a.rate:
            g["rates"].append(a.rate)
        day = a.decided_on.isoformat() if a.decided_on else ""
        g["recent"].append({"title": a.title, "date": day, "amount": a.amount, "agency": a.agency, "rate": a.rate, "bidders": a.participants})
        newest = not g["last_title"] or day > g["last_date"]
        if newest:
            g.update(name=a.winner, last_title=a.title, last_date=day, last_amount=a.amount)
        for k in ("ceo", "address", "tel"):  # 최근 낙찰의 값, 비었으면 있는 값
            v = getattr(a, k)
            if v and (newest or not g[k]):
                g[k] = v
    for g in groups.values():
        rates = g.pop("rates")
        g["avg_rate"] = round(sum(rates) / len(rates), 2) if rates else None
        g["region"] = _region(g["address"])
        g["recent"] = sorted(g["recent"], key=lambda r: r["date"], reverse=True)[:RECENT_WINS]
    rows = sorted(groups.values(), key=lambda g: g["last_date"], reverse=True)
    rows.sort(key=lambda g: g["wins"], reverse=True)
    rank_by_region(rows, bid_region(notice))
    return rows[:MAX_CANDIDATES]


# ---- 낙찰 조회 저장 (같은 종류·검색어의 공고끼리 나눠 쓴다) ----

AWARDS_KEY = "bids_awards:{kind}:{keyword}"  # {"spans": {조각 시작(ISO): {"at": 받은 때, "rows": [낙찰…]}}}
SETTLED_DAYS = 35  # 받을 때 이만큼 지난 조각은 낙찰이 다 정해졌다고 보고
SETTLED_KEEP_DAYS = 30  # 이 기간 동안 다시 부르지 않는다. 그보다 최근 조각은 받은 날 하루만 쓴다
_AWARDS_LOCK = threading.Lock()


def _award_out(a: g2b.Award) -> dict:
    d = asdict(a)
    d["decided_on"] = a.decided_on.isoformat() if a.decided_on else None
    d["opened_at"] = a.opened_at.isoformat() if a.opened_at else None
    return d


def _award_in(d: dict) -> g2b.Award | None:
    try:
        d = dict(d)
        d["decided_on"] = date.fromisoformat(d["decided_on"]) if d.get("decided_on") else None
        d["opened_at"] = datetime.fromisoformat(d["opened_at"]) if d.get("opened_at") else None
        return g2b.Award(**d)
    except (TypeError, ValueError, KeyError):
        return None


def _fresh(entry, span: tuple[datetime, datetime], now: datetime) -> bool:
    try:
        at = datetime.fromisoformat(entry["at"])
    except (TypeError, KeyError, ValueError):
        return False
    if at.date() == now.date():
        return True
    return span[1].date() <= at.date() - timedelta(days=SETTLED_DAYS) and now - at <= timedelta(days=SETTLED_KEEP_DAYS)


def cached_awards(db: Session, kind: str, keyword: str, spans: list[tuple[datetime, datetime]], now: datetime) -> dict[int, list[g2b.Award]]:
    """저장해 둔 낙찰 중 아직 쓸 만한 조각 {조각 번호: 낙찰}."""
    v = _setting(db, AWARDS_KEY.format(kind=kind, keyword=keyword))
    stored = v.get("spans") if isinstance(v, dict) else None
    if not isinstance(stored, dict):
        return {}
    out = {}
    for i, span in enumerate(spans):
        entry = stored.get(span[0].isoformat())
        if isinstance(entry, dict) and _fresh(entry, span, now) and isinstance(entry.get("rows"), list):
            out[i] = [a for a in map(_award_in, entry["rows"]) if a is not None]
    return out


def save_awards(app, kind: str, keyword: str, got: dict[int, list[g2b.Award]], spans: list[tuple[datetime, datetime]], now: datetime) -> None:
    """새로 받은 조각을 더해 둔다 (조회 기간보다 오래된 조각은 지운다). 실패해도 후보 찾기는 그대로 간다."""
    if not got:
        return
    k = AWARDS_KEY.format(kind=kind, keyword=keyword)
    oldest = spans[-1][0].isoformat() if spans else ""
    try:
        with _AWARDS_LOCK, app.state.session_factory() as db:
            v = _setting(db, k)
            stored = dict(v.get("spans") or {}) if isinstance(v, dict) else {}
            stored = {s: e for s, e in stored.items() if s >= oldest}
            for i, awards in got.items():
                stored[spans[i][0].isoformat()] = {"at": now.isoformat(timespec="seconds"), "rows": [_award_out(a) for a in awards]}
            _put(db, k, {"spans": stored})
            db.commit()
    except Exception:  # noqa: BLE001
        log.exception("낙찰 조회 저장 실패 (%s %s)", kind, keyword)


def _lookback_start(now: datetime) -> datetime:
    """이번 달 1일에서 11달 앞 (이번 달 포함 12개월)."""
    y, m = now.year, now.month - (LOOKBACK_MONTHS - 1)
    while m <= 0:
        y, m = y - 1, m + 12
    return datetime(y, m, 1)


def candidates_running(notice_id: int) -> bool:
    with _CAND_LOCK:
        return notice_id in _CAND_RUNNING


def start_candidates(app, notice_id: int) -> str:
    """"started" | "running" | "quota" | "no_key". 찾기는 배경 스레드에서 하고 결과를 공고에 붙여 둔다."""
    with app.state.session_factory() as db:
        if not get_config(db).key:
            return "no_key"
        if calls_today(db, datetime.now().date()) >= DAILY_CALL_LIMIT:
            return "quota"
    with _CAND_LOCK:
        if notice_id in _CAND_RUNNING:
            return "running"
        _CAND_RUNNING.add(notice_id)

    def work():
        try:
            _find_candidates(app, notice_id)
        finally:
            with _CAND_LOCK:
                _CAND_RUNNING.discard(notice_id)

    t = threading.Thread(target=work, name=f"bids-cand-{notice_id}", daemon=True)
    app.state.bids_cand_thread = t
    t.start()
    return "started"


def _find_candidates(app, notice_id: int) -> None:
    """모든 예외를 잡아 공고의 `candidates_error` 에 사람이 읽는 글로 남긴다. 이전 결과는 실패해도 그대로 둔다."""
    now = datetime.now()
    with app.state.session_factory() as db:
        row = db.get(BidNotice, notice_id)
        if row is None:
            return
        key, kind, keyword = get_config(db).key, row.kind, row.keyword
        spans = g2b.award_spans(_lookback_start(now), now)  # 최근 것부터
        have = cached_awards(db, kind, keyword, spans, now)
        db.commit()  # 조달청을 기다리는 동안 트랜잭션을 열어 두지 않는다 (쓰기는 모두 끝에서 한 번)
        calls = 0

        def counter(k: int) -> None:
            nonlocal calls
            calls += k

        try:
            todo = [i for i in range(len(spans)) if i not in have]
            got, _, _ = g2b.fetch_awards(key, kind, keyword, [spans[i] for i in todo], opener=_opener(app),
                                         counter=counter, max_calls=MAX_CALLS_PER_SEARCH)
            fetched = {todo[j]: awards for j, awards in got.items()}
            save_awards(app, kind, keyword, fetched, spans, now)
            have.update(fetched)
            upto = next((i for i in range(len(spans)) if i not in have), len(spans))  # 최근부터 빠짐없이 있는 데까지만 쓴다
            months = {(s.year, s.month) for s, _ in spans[:upto]}
            if upto < len(spans):
                months.discard((spans[upto][0].year, spans[upto][0].month))
            rows = candidates_for(row, [a for i in range(upto) for a in have[i]])
            note = enrich_candidates(db, key, rows, keyword, now, opener=_opener(app), counter=counter)
            rank_by_region(rows, bid_region(row))  # 업체 정보로 지역을 새로 안 후보가 있을 수 있다
            row.candidates = rows
            row.candidates_at, row.candidates_partial, row.candidates_months, row.candidates_error = now, upto < len(spans), len(months), ""
            row.corp_note = note
        except g2b.G2BError as e:
            row.candidates_error = e.message
            log.warning("파트너 후보 찾기 실패 (공고 %s): %s", notice_id, g2b.mask(str(e)))
        except Exception as e:  # noqa: BLE001
            row.candidates_error = f"솔박스 안에서 오류가 났어요 ({type(e).__name__})."
            log.exception("파트너 후보 찾기 오류 (공고 %s)", notice_id)
        if calls:
            count_calls(db, calls, now.date())
        db.commit()


CORP_LOOKUPS = 10  # 업체 정보를 붙일 후보 수 (위에서부터, 업체마다 두 번 부른다)
CORP_KEEP_DAYS = 30  # 받아 둔 업체 정보를 다시 받지 않고 쓰는 기간


def license_fit(corp: dict, keyword: str) -> list[str]:
    """유효한 업종 중 이름에 검색어가 든 것 (예: "전기" → 전기공사업)."""
    return [i["name"] for i in corp.get("industries") or [] if i.get("valid") and keyword and keyword in (i.get("name") or "")]


def enrich_candidates(db: Session, key: str, rows: list[dict], keyword: str, now: datetime, opener=g2b.urlopen_bytes, counter=None) -> str:
    """위쪽 후보에 조달업체 정보(대표·주소·전화·업종)를 붙인다 (`BidCorp` 에 30일 보관). 고친 `rows` 는 그 자리에서 바뀐다.
    업종이 확인됐는데 검색어에 맞는 유효한 업종이 없는 후보는 같은 지역 칸 안에서 아래로 내린다. 다 못 붙였으면 그 이유 글을 돌려준다."""
    wanted = list(dict.fromkeys(c["biz_no"] for c in rows[:CORP_LOOKUPS] if c.get("biz_no")))
    if not wanted:
        return ""
    stored = {r.biz_no: r for r in db.scalars(select(BidCorp).where(BidCorp.biz_no.in_(wanted)))}
    infos = {b: dict(r.info or {}) for b, r in stored.items()}
    need = [b for b in wanted if b not in stored or stored[b].fetched_at < now - timedelta(days=CORP_KEEP_DAYS)]
    db.commit()  # 조달청을 기다리는 동안 트랜잭션을 열어 두지 않는다
    fetched: dict[str, dict] = {}
    note = ""
    lock = threading.Lock()

    def counted(k: int) -> None:  # 여러 스레드가 함께 센다
        if counter is not None:
            with lock:
                counter(k)

    def one(b: str):
        try:
            return b, asdict(g2b.corp_info(key, b, opener=opener, counter=counted, today=now.date())), None
        except g2b.G2BError as e:
            return b, None, e

    with ThreadPoolExecutor(max_workers=g2b.AWARD_WORKERS) as pool:  # 업체마다 두 번씩이라 동시에 부른다
        for b, info, err in pool.map(one, need):
            if err is not None:
                if not note:
                    note = f"업체 정보(나라장터 사용자정보)를 다 붙이지 못했어요: {err.message}"
                    log.warning("조달업체 정보 받기 실패: %s", g2b.mask(str(err)))
            else:
                fetched[b] = info
    for b, info in fetched.items():
        row = db.get(BidCorp, b)
        if row is None:
            db.add(BidCorp(biz_no=b, info=info, fetched_at=now))
        else:
            row.info, row.fetched_at = info, now
    infos.update(fetched)
    for c in rows:
        info = infos.get(c.get("biz_no") or "")
        if info is not None:
            c["corp"] = info
            c["fit"] = license_fit(info, keyword)
    rows.sort(key=lambda c: (c.get("tier", TIER_IN), _license_miss(c)))  # 지역 칸 안에서만 업종 없음을 내린다
    return note


def partner_memo(notice: BidNotice, c: dict, today: date) -> str:
    """파트너사로 등록할 때 메모: 낙찰 수·사업자번호·대표·주소·업종·최근 낙찰·찾은 공고."""
    biz = c.get("biz_no") or ""
    biz_text = f"{biz[:3]}-{biz[3:5]}-{biz[5:]}" if len(biz) == 10 else biz
    lines = [f"나라장터 낙찰 {c['wins']}건" + (f" · 사업자번호 {biz_text}" if biz_text else "")]
    corp = c.get("corp") or {}
    who = [f"대표 {c.get('ceo') or corp.get('ceo')}" if c.get("ceo") or corp.get("ceo") else "",
           c.get("address") or corp.get("address") or "", corp.get("size") or ""]
    if any(who):
        lines.append(" · ".join(w for w in who if w))
    licenses = [i["name"] for i in corp.get("industries") or [] if i.get("valid") and i.get("name")]
    if licenses:
        lines.append("업종: " + ", ".join(licenses))
    if c.get("last_title"):
        amount = f", {eok(c['last_amount'])}" if c.get("last_amount") is not None else ""
        lines.append(f"최근 낙찰: {c['last_title']} ({c.get('last_date') or '날짜 모름'}{amount})")
    lines.append(f"입찰 공고 \"{notice.title}\"({notice.no})의 파트너 후보로 찾음 ({today.isoformat()})")
    return "\n".join(lines)


def partner_contact(c: dict) -> str:
    """파트너사 연락처 칸: 나라장터에 실린 대표 전화 (없으면 빈 글자)."""
    return c.get("tel") or (c.get("corp") or {}).get("tel") or ""


_BIZ_IN_MEMO = re.compile(r"사업자번호\s*([0-9][0-9-]{8,12}[0-9])")


def partners_by_biz(db: Session) -> dict:
    """메모에 "사업자번호 123-45-67890" 이 적힌 파트너사: 숫자 10자리 → 파트너사 (나라장터에서 등록한 파트너사를 이름이 달라도 알아본다)."""
    from app.models import Partner

    out = {}
    for p in db.scalars(select(Partner).where(Partner.memo.like("%사업자번호%"))):
        for m in _BIZ_IN_MEMO.finditer(p.memo or ""):
            digits = re.sub(r"\D", "", m.group(1))
            if len(digits) == 10:
                out.setdefault(digits, p)
    return out
