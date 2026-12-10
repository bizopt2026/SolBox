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


def _window_start(db: Session, now: datetime) -> datetime:
    # 달력 날짜로 7일(오늘 포함) 첫머리: 조달청 02 판의 한 번 조회 한도 안이라 나눠 부르지 않는다
    floor = datetime.combine(now.date() - timedelta(days=LOOKBACK_DAYS - 1), datetime.min.time())
    try:
        last = datetime.fromisoformat(str(_setting(db, LAST_SUCCESS_KEY)))
    except ValueError:
        return floor
    return max(last, floor)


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
    _put(db, LAST_SUCCESS_KEY, now.isoformat())
    return result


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
        tally: dict = {}
        try:
            result = refresh(db, now, opener=_opener(app), tally=tally)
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
            if tally.get("calls"):
                count_calls(db, tally["calls"], now.date())  # 되돌린 뒤에도 이미 부른 호출은 센다
            _record_error(db, now, f"솔박스 안에서 오류가 났어요 ({type(e).__name__}).", False, key)
            log.exception("입찰 공고 받기 오류")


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


_SIDO = {"서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주", "대전광역시": "대전",
         "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기", "강원도": "강원", "강원특별자치도": "강원", "충청북도": "충북",
         "충청남도": "충남", "전라북도": "전북", "전북특별자치도": "전북", "전라남도": "전남", "경상북도": "경북", "경상남도": "경남",
         "제주특별자치도": "제주"}


def _region(address: str) -> str:
    """소재지의 앞 두 마디, 시·도는 줄여서 (예: "경상북도 울진군 …" → "경북 울진군")."""
    words = address.split()[:2]
    if words:
        words[0] = _SIDO.get(words[0], words[0])
    return " ".join(words)


def candidates_for(notice: BidNotice, awards: list[g2b.Award]) -> list[dict]:
    """금액 띠 안의 낙찰을 업체(사업자번호, 없으면 이름)별로 센다. 낙찰 수 많은 순 → 최근 순, 최대 30줄.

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
        g["recent"].append({"title": a.title, "date": day, "amount": a.amount, "agency": a.agency, "rate": a.rate, "bidders": a.bidders})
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
    return rows[:MAX_CANDIDATES]


# ---- 낙찰 조회 저장 (같은 종류·검색어의 공고끼리 나눠 쓴다) ----

AWARDS_KEY = "bids_awards:{kind}:{keyword}"  # {"spans": {조각 시작(ISO): {"at": 받은 때, "rows": [낙찰…]}}}
SETTLED_DAYS = 35  # 받을 때 이만큼 지난 조각은 낙찰이 다 정해졌다고 보고
SETTLED_KEEP_DAYS = 30  # 이 기간 동안 다시 부르지 않는다. 그보다 최근 조각은 받은 날 하루만 쓴다
_AWARDS_LOCK = threading.Lock()


def _award_out(a: g2b.Award) -> dict:
    d = asdict(a)
    d["decided_on"] = a.decided_on.isoformat() if a.decided_on else None
    return d


def _award_in(d: dict) -> g2b.Award | None:
    try:
        d = dict(d)
        d["decided_on"] = date.fromisoformat(d["decided_on"]) if d.get("decided_on") else None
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
            row.candidates = candidates_for(row, [a for i in range(upto) for a in have[i]])
            row.candidates_at, row.candidates_partial, row.candidates_months, row.candidates_error = now, upto < len(spans), len(months), ""
        except g2b.G2BError as e:
            row.candidates_error = e.message
            log.warning("파트너 후보 찾기 실패 (공고 %s): %s", notice_id, g2b.mask(str(e)))
        except Exception as e:  # noqa: BLE001
            row.candidates_error = f"솔박스 안에서 오류가 났어요 ({type(e).__name__})."
            log.exception("파트너 후보 찾기 오류 (공고 %s)", notice_id)
        if calls:
            count_calls(db, calls, now.date())
        db.commit()


def partner_memo(notice: BidNotice, c: dict, today: date) -> str:
    """파트너사로 등록할 때 메모: 낙찰 수·사업자번호·대표·소재지·전화·최근 낙찰·찾은 공고."""
    biz = c.get("biz_no") or ""
    biz_text = f"{biz[:3]}-{biz[3:5]}-{biz[5:]}" if len(biz) == 10 else biz
    lines = [f"나라장터 낙찰 {c['wins']}건" + (f" · 사업자번호 {biz_text}" if biz_text else "")]
    info = [f"{label} {c[k]}" for k, label in (("ceo", "대표"), ("address", "소재지"), ("tel", "전화")) if c.get(k)]
    if info:
        lines.append(" · ".join(info))
    if c.get("last_title"):
        amount = f", {c['last_amount'] / EOK:.1f}억" if c.get("last_amount") is not None else ""
        lines.append(f"최근 낙찰: {c['last_title']} ({c.get('last_date') or '날짜 모름'}{amount})")
    lines.append(f"입찰 공고 \"{notice.title}\"({notice.no})의 파트너 후보로 찾음 ({today.isoformat()})")
    return "\n".join(lines)
