"""조달청 나라장터 OpenAPI 를 부르는 곳 (입찰 공고 2026-12-10, 설계 docs/superpowers/specs/2026-12-10-bid-notices-design.md).

HTTP 와 응답 읽기만 한다 (DB 를 모른다). 여는 함수(`opener`)를 바꿔 끼울 수 있어 시험은 견본 응답을 쓴다.
조달청은 오류도 HTTP 200 에 `resultCode` 로 주고, 키 문제는 JSON 대신 XML 로 주기도 한다. 둘 다 `G2BError` 로 바꾼다.
인증키는 주소의 `serviceKey` 로만 가고, 로그·오류 글에는 `mask` 를 거친 주소만 쓴다.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

KINDS = {"cnstwk": "공사", "servc": "용역", "thng": "물품"}
_PATH = {"cnstwk": "Cnstwk", "servc": "Servc", "thng": "Thng"}
# 입찰공고는 2026-11-03 개편된 02 판 (서비스·오퍼레이션 이름 끝에 02; 02 판으로 승인받은 키로 옛 주소를 부르면 코드 30)
BID_URL = "https://apis.data.go.kr/1230000/ad/BidPublicInfoService02/getBidPblancListInfo{kind}PPSSrch02"
AWARD_URL = "https://apis.data.go.kr/1230000/as/ScsbidInfoService/getScsbidListSttus{kind}PPSSrch"
AWARD_ONE_URL = "https://apis.data.go.kr/1230000/as/ScsbidInfoService/getScsbidListSttus{kind}"  # 공고번호 하나의 낙찰 (inqryDiv=4)
CORP_URL = "https://apis.data.go.kr/1230000/ao/UsrInfoService02/{op}"  # 사용자정보서비스 (조달업체 기본정보·업종)
ROWS = 100
BID_WINDOW_DAYS = 7  # 입찰공고 한 번 조회의 달력 날짜 수 상한 (조달청 02 판, 2026-11 공지)
TIMEOUT_S = 20.0
MAX_PAGES = 50  # 한 번 조회의 쪽 수 상한 (검색어가 너무 넓을 때 끝없이 돌지 않게)

Opener = Callable[[str, float], bytes]

# 공공데이터포털 오류 코드 → (사람이 읽는 글, 고칠 때까지 다시 해도 소용없는지)
_CODES = {
    "01": ("조달청 서버가 잠시 오류를 냈어요. 잠시 뒤 다시 확인해요.", False),
    "06": ("조회 날짜 형식이 잘못됐어요 (솔박스 문제예요).", False),
    "07": ("조회 기간이 조달청 한도(7일)를 넘었어요 (솔박스 문제예요).", False),
    "08": ("조회에 꼭 필요한 값이 빠졌어요 (솔박스 문제예요).", False),
    "11": ("조회에 꼭 필요한 값이 빠졌어요 (솔박스 문제예요).", False),
    "1": ("조달청 서버 오류예요. 잠시 뒤 다시 확인해요.", False),
    "4": ("조달청 서버가 잠시 응답하지 않아요.", False),
    "10": ("조회 조건이 잘못됐어요 (솔박스 문제일 수 있어요).", False),
    "12": ("이 오픈API 서비스를 찾지 못했어요. 서비스 주소가 바뀌었을 수 있어요.", True),
    "20": ("이 인증키로 쓸 수 없는 서비스예요. 공공데이터포털에서 활용 신청이 승인됐는지 확인해 주세요.", True),
    "22": ("오늘 조회 한도를 넘었어요. 내일 다시 확인해요.", False),
    "30": ("조달청이 등록되지 않은 키라고 해요. 인증키를 다시 붙여 넣어 보고, 활용 신청이 승인된 지 1~2시간이 안 됐으면 조금 뒤 \"지금 확인\"을 눌러 주세요.", True),
    "31": ("인증키 사용 기간이 끝났어요. 공공데이터포털에서 연장해 주세요.", True),
    "32": ("이 PC 의 IP 로는 쓸 수 없는 인증키예요.", True),
    "99": ("조달청이 알 수 없는 오류를 돌려줬어요.", False),
    "auth": ("조달청이 인증키를 받아 주지 않았어요. 관리 › 입찰 공고 설정의 인증키(일반 인증키 Decoding)와 공공데이터포털 활용 신청 승인을 확인해 주세요.", True),
}


class G2BError(Exception):
    def __init__(self, code: str, message: str, permanent: bool = False):
        super().__init__(f"[{code}] {message}")
        self.code, self.message, self.permanent = code, message, permanent


def mask(url: str) -> str:
    return re.sub(r"(serviceKey=)[^&]*", r"\1***", url)


def urlopen_bytes(url: str, timeout: float) -> bytes:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "solbox"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (주소는 이 모듈의 상수)
        return resp.read()


@dataclass
class Notice:
    no: str
    ord: str
    kind: str
    title: str
    agency: str
    demand_agency: str
    est_price: int | None
    budget: int | None
    posted_at: datetime | None
    closes_at: datetime | None
    opens_at: datetime | None
    url: str
    raw: dict = field(default_factory=dict)


@dataclass
class Award:
    bid_no: str
    title: str
    winner: str
    biz_no: str
    amount: int | None
    decided_on: date | None
    ord: str = ""
    participants: int | None = None  # 참가 업체 수
    rate: float | None = None  # 낙찰률 (%)
    opened_at: datetime | None = None  # 실제 개찰일시
    ceo: str = ""
    address: str = ""
    tel: str = ""
    agency: str = ""  # 수요기관


@dataclass
class Corp:
    """조달업체 한 곳 (사용자정보서비스: 기본정보 + 업종). 칸 이름은 실제 응답으로 확인 전이라 여러 이름을 차례로 본다."""

    biz_no: str
    name: str = ""
    ceo: str = ""
    address: str = ""
    tel: str = ""
    region: str = ""
    size: str = ""  # 기업 구분 (중소기업 등)
    opened_on: str = ""  # 개업일
    industries: list[dict] = field(default_factory=list)  # [{"name", "code", "valid"}]


def _amount(v) -> int | None:
    s = str(v or "").replace(",", "").strip()
    if not s:
        return None
    try:
        n = int(float(s))
    except ValueError:
        return None
    return n if n > 0 else None


def _pick(r: dict, *keys: str) -> str:
    """여러 후보 칸 이름 중 값이 있는 첫 칸 (응답 칸 이름을 실제로 확인하기 전이라)."""
    for k in keys:
        v = str(r.get(k) or "").strip()
        if v:
            return v
    return ""


def _int(v) -> int | None:
    s = str(v or "").replace(",", "").strip()
    try:
        return int(float(s)) if s else None
    except ValueError:
        return None


def _float(v) -> float | None:
    s = str(v or "").replace(",", "").replace("%", "").strip()
    try:
        return float(s) if s else None
    except ValueError:
        return None


def _when(v) -> datetime | None:
    s = str(v or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y%m%d%H%M%S", "%Y%m%d%H%M", "%Y-%m-%d", "%Y%m%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _call(url: str, opener: Opener, counter: Callable[[int], None] | None) -> tuple[list[dict], int | None]:
    """한 번 불러 (줄들, 전체 건수). 오류는 모두 G2BError."""
    if counter is not None:
        counter(1)
    try:
        raw = opener(url, TIMEOUT_S)
    except urllib.error.HTTPError as e:  # 4xx·5xx: 몸통에 공공데이터포털 오류 코드가 있으면 그것으로, 401·403 은 인증키 문제로 (주소·키는 싣지 않는다)
        raise _http_error(e) from None
    except Exception as e:  # 연결·시간 초과: 이유 글에 주소(키)를 싣지 않는다
        raise G2BError("net", f"조달청에 연결하지 못했어요 ({type(e).__name__}).") from None
    text = raw.decode("utf-8", errors="replace")
    try:
        data = json.loads(text)
    except ValueError:
        m = re.search(r"<returnReasonCode>\s*(\d+)\s*</returnReasonCode>", text)
        if m:
            raise _code_error(m.group(1)) from None
        raise G2BError("net", "조달청에 연결하지 못했어요 (응답을 읽지 못함).") from None
    resp = _envelope(data)
    header = resp.get("header") or {}
    code = str(header.get("resultCode", "")).strip()
    if code in ("03", "3"):  # NODATA: 맞는 공고가 없다 (오류가 아니다)
        return [], 0
    if code not in ("00", "0"):
        raise _code_error(code or "99", str(header.get("resultMsg") or ""))
    body = resp.get("body") or {}
    items = body.get("items")
    if isinstance(items, dict):
        items = items.get("item", items)
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list):
        items = []
    try:
        total: int | None = int(body["totalCount"])
    except (KeyError, TypeError, ValueError):
        total = None  # 전체 건수가 없으면 쪽이 덜 찰 때까지 넘긴다 (`_pages`)
    return [i for i in items if isinstance(i, dict)], total


def _http_error(e) -> G2BError:
    try:
        text = e.read(20_000).decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        text = ""
    # 공공데이터포털 관문은 XML(<returnReasonCode>) 또는 JSON("returnReasonCode": "30") 으로 사유를 싣는다 (2026-12-10 실제 403 응답은 JSON)
    m = (re.search(r"<returnReasonCode>\s*(\d+)\s*</returnReasonCode>", text)
         or re.search(r'"returnReasonCode"\s*:\s*"?(\d+)', text) or re.search(r'"resultCode"\s*:\s*"?(\d+)', text))
    if m and m.group(1) not in ("00", "0"):
        return _code_error(m.group(1))
    if e.code in (401, 403):
        return _code_error("auth")
    return G2BError("net", f"조달청에 연결하지 못했어요 (HTTP {e.code}).")


def _envelope(data) -> dict:
    """응답 봉투: 보통 {"response": {...}}, 02 판 오류는 HTTP 200 의 {"nkoneps.com.response.ResponseError": {"header": ...}}."""
    if not isinstance(data, dict):
        return {}
    if isinstance(data.get("response"), dict):
        return data["response"]
    if "header" in data:
        return data
    for v in data.values():
        if isinstance(v, dict) and "header" in v:
            return v
    return data


def _code_error(code: str, detail: str = "") -> G2BError:
    """표에 없는 코드는 조달청이 준 코드와 글을 그대로 붙여 보인다 (고칠 때 무엇인지 알 수 있게)."""
    if code in _CODES:
        message, permanent = _CODES[code]
        return G2BError(code, message, permanent)
    message, permanent = _CODES["99"]
    detail = re.sub(r"\s+", " ", detail).strip()[:80]
    return G2BError(code, f"{message} (코드 {code}{': ' + detail if detail else ''})", permanent)


def _windows(begin: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """조달청(입찰공고 02 판·낙찰정보)은 조회 기간이 달력 날짜로 7일(양 끝 포함)을 넘으면 코드 07 이다: 7일씩 나눈다."""
    out = []
    cur = begin
    while cur <= end:
        stop = min(end, datetime.combine(cur.date() + timedelta(days=BID_WINDOW_DAYS - 1), datetime.max.time()).replace(second=0, microsecond=0))
        out.append((cur, stop))
        cur = datetime.combine(stop.date() + timedelta(days=1), datetime.min.time())
    return out


def _pages(base: str, params: dict, opener: Opener, counter, max_calls: int | None = None) -> tuple[list[dict], int, bool]:
    """모든 쪽을 넘겨 (줄들, 부른 수, 한도로 멈췄는지)."""
    out: list[dict] = []
    calls = 0
    for page in range(1, MAX_PAGES + 1):
        if max_calls is not None and calls >= max_calls:
            return out, calls, True
        rows, total = _call(base + "?" + urlencode({**params, "pageNo": page}), opener, counter)
        calls += 1
        out.extend(rows)
        if not rows or (page * ROWS >= total if total is not None else len(rows) < ROWS):
            break
    return out, calls, False


def _common(key: str, keyword: str, begin: datetime, end: datetime) -> dict:
    return {"serviceKey": key, "type": "json", "numOfRows": ROWS, "inqryDiv": 1,
            "inqryBgnDt": begin.strftime("%Y%m%d%H%M"), "inqryEndDt": end.strftime("%Y%m%d%H%M"), "bidNtceNm": keyword}


def list_notices(key: str, kind: str, keyword: str, begin: datetime, end: datetime, min_price: int,
                 opener: Opener = urlopen_bytes, counter: Callable[[int], None] | None = None) -> list[Notice]:
    """게시일이 begin~end 인 `kind` 공고 중 공고명에 keyword 가 든 것 (금액 거름은 조달청 조건 + 저장 쪽에서 다시)."""
    rows: list[dict] = []
    for b, e in _windows(begin, end):
        params = _common(key, keyword, b, e)
        if min_price > 0:
            params["presmptPrceBgn"] = min_price
        rows.extend(_pages(BID_URL.format(kind=_PATH[kind]), params, opener, counter)[0])
    return [Notice(
        no=str(r.get("bidNtceNo") or "").strip(), ord=str(r.get("bidNtceOrd") or "000").strip(), kind=kind,
        title=str(r.get("bidNtceNm") or "").strip(), agency=str(r.get("ntceInsttNm") or "").strip(),
        demand_agency=str(r.get("dminsttNm") or "").strip(), est_price=_amount(r.get("presmptPrce")),
        budget=_amount(r.get("asignBdgtAmt")), posted_at=_when(r.get("bidNtceDt")), closes_at=_when(r.get("bidClseDt")),
        opens_at=_when(r.get("opengDt")), url=str(r.get("bidNtceDtlUrl") or r.get("bidNtceUrl") or "").strip(), raw=r,
    ) for r in rows if str(r.get("bidNtceNo") or "").strip()]


def month_windows(begin: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """end 부터 거꾸로 달 경계에서 자른 조각들 (낙찰 조회는 한 번에 한 달 안쪽만 받는다)."""
    out = []
    cur = end
    while cur > begin:
        first = (cur - timedelta(minutes=1)).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        start = max(begin, first)
        out.append((start, cur))
        cur = start
    return out


def award_from(r: dict) -> Award | None:
    """낙찰정보 한 줄 → Award (낙찰 업체가 없으면 None)."""
    winner = _pick(r, "bidwinnrNm")
    no = _pick(r, "bidNtceNo")
    if not winner or not no:
        return None
    decided = _when(r.get("fnlSucsfDate") or r.get("rlOpengDt"))
    return Award(bid_no=no, title=_pick(r, "bidNtceNm"), winner=winner, biz_no=re.sub(r"\D", "", _pick(r, "bidwinnrBizno")),
                 amount=_amount(r.get("sucsfbidAmt")), decided_on=decided.date() if decided else None, ord=_pick(r, "bidNtceOrd"),
                 participants=_int(r.get("prtcptCnum")), rate=_float(r.get("sucsfbidRate")), opened_at=_when(r.get("rlOpengDt")),
                 ceo=_pick(r, "bidwinnrCeoNm"), address=_pick(r, "bidwinnrAdrs"), tel=_pick(r, "bidwinnrTelNo"), agency=_pick(r, "dminsttNm"))


AWARD_ROWS = 999  # 낙찰 조회 한 쪽 크기: 크게 받아 7일 조각마다 대개 한 번에 끝낸다 (서버가 더 작게 자르면 받은 줄 수로 맞춘다)
AWARD_WORKERS = 6  # 낙찰 조회를 동시에 부르는 수


def award_spans(begin: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
    """begin~end 를 달 경계와 달력 7일로 자른 조각, 최근 것부터 (2026-11 부터 낙찰정보도 한 번 조회가 달력 7일 한도)."""
    return [w for start, stop in month_windows(begin, end)
            for w in reversed(_windows(start, stop - timedelta(minutes=1) if stop != end else stop))]


def award_page(key: str, kind: str, keyword: str, span: tuple[datetime, datetime], page: int, size: int,
               opener: Opener = urlopen_bytes) -> tuple[list[Award], int | None, int]:
    """낙찰 조회 한 쪽: (keyword 가 공고명에 든 낙찰, 전체 건수, 받은 줄 수)."""
    params = {**_common(key, keyword, span[0], span[1]), "numOfRows": size, "pageNo": page}
    rows, total = _call(AWARD_URL.format(kind=_PATH[kind]) + "?" + urlencode(params), opener, None)
    return [a for a in (award_from(r) for r in rows) if a is not None and keyword in a.title], total, len(rows)


def fetch_awards(key: str, kind: str, keyword: str, spans: list[tuple[datetime, datetime]], opener: Opener = urlopen_bytes,
                 counter: Callable[[int], None] | None = None, max_calls: int | None = None,
                 workers: int = AWARD_WORKERS) -> tuple[dict[int, list[Award]], int, bool]:
    """조각들(최근 것부터)을 동시에 불러 ({다 받은 조각 번호: 낙찰}, 부른 수, 한도로 멈췄는지).

    호출 한도는 앞(최근) 조각부터 쓴다: 조각마다 첫 쪽으로 전체 건수를 보고, 나머지 쪽을 다 부를 수 있을 때만 부른다.
    """
    done: dict[int, list[Award]] = {}
    used, cut = 0, False

    def room(n: int) -> bool:
        return max_calls is None or used + n <= max_calls

    def spend(n: int) -> None:
        nonlocal used
        used += n
        if counter is not None and n:
            counter(n)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for i0 in range(0, len(spans), max(1, workers)):
            batch = []
            for i in range(i0, min(i0 + max(1, workers), len(spans))):
                if not room(len(batch) + 1):
                    cut = True
                    break
                batch.append(i)
            spend(len(batch))
            firsts = list(pool.map(lambda i: award_page(key, kind, keyword, spans[i], 1, AWARD_ROWS, opener), batch))
            jobs: list[tuple[int, int, int]] = []
            for i, (got, total, n) in zip(batch, firsts):
                size = n if 0 < n < AWARD_ROWS else AWARD_ROWS  # 서버가 쪽 크기를 줄였으면 그 크기로 다음 쪽을 센다
                if total is None:  # 전체 건수가 없으면 쪽이 덜 찰 때까지 (드묾)
                    pages = 1 if n < AWARD_ROWS else MAX_PAGES
                else:
                    pages = min(MAX_PAGES, -(-total // size)) if n and total > n else 1
                if pages > 1 and (cut or not room(pages - 1 if total is not None else 1)):
                    cut = True
                    continue
                done[i] = got
                if pages > 1 and total is None:  # 하나씩 차례로
                    for page in range(2, pages + 1):
                        if not room(1):
                            cut = True
                            done.pop(i)
                            break
                        spend(1)
                        more, _, m = award_page(key, kind, keyword, spans[i], page, size, opener)
                        done[i].extend(more)
                        if m < size:
                            break
                    continue
                spend(pages - 1)
                jobs += [(i, page, size) for page in range(2, pages + 1)]
            for (i, _, _), (more, _, _) in zip(jobs, pool.map(lambda j: award_page(key, kind, keyword, spans[j[0]], j[1], j[2], opener), jobs)):
                done[i].extend(more)
            if cut:
                break
    return done, used, cut


def list_awards(key: str, kind: str, keyword: str, begin: datetime, end: datetime, opener: Opener = urlopen_bytes,
                counter: Callable[[int], None] | None = None, max_calls: int | None = None) -> tuple[list[Award], bool]:
    """begin~end 의 `kind` 낙찰 결과 중 공고명에 keyword 가 든 것, 최근 조각부터. (결과, 한도로 멈췄는지)."""
    spans = award_spans(begin, end)
    done, _, cut = fetch_awards(key, kind, keyword, spans, opener, counter, max_calls)
    return [a for i in sorted(done) for a in done[i]], cut or len(done) < len(spans)


def awards_for(key: str, kind: str, bid_no: str, opener: Opener = urlopen_bytes, counter: Callable[[int], None] | None = None) -> list[Award]:
    """공고번호 하나의 낙찰 결과 (개찰 결과 따라가기). 아직 없으면 빈 목록."""
    params = {"serviceKey": key, "type": "json", "numOfRows": ROWS, "pageNo": 1, "inqryDiv": 4, "bidNtceNo": bid_no}
    rows, _ = _call(AWARD_ONE_URL.format(kind=_PATH[kind]) + "?" + urlencode(params), opener, counter)
    return [a for a in (award_from(r) for r in rows) if a is not None and a.bid_no == bid_no]


_INVALID_LICENSE = re.compile(r"말소|취소|정지|만료|폐업|휴업|반납")


def _license(r: dict, today: date) -> dict:
    name, status = _pick(r, "indstrytyNm"), _pick(r, "indstrytyStatsNm")
    expiry = _when(r.get("vldPrdExprtDt"))
    valid = not _INVALID_LICENSE.search(status) and (expiry is None or expiry.date() >= today)
    return {"name": name, "code": _pick(r, "indstrytyCd"), "status": status, "valid": valid,
            "main": _pick(r, "rprsntIndstrytyYn").upper() == "Y"}


def corp_info(key: str, biz_no: str, opener: Opener = urlopen_bytes, counter: Callable[[int], None] | None = None,
              today: date | None = None) -> Corp:
    """사업자번호 하나의 조달업체 기본정보와 업종 (두 번 부른다). 나라장터에 없는 업체면 이름이 빈 Corp."""
    today = today or date.today()
    common = {"serviceKey": key, "type": "json", "numOfRows": ROWS, "pageNo": 1, "bizno": biz_no}
    rows, _ = _call(CORP_URL.format(op="getPrcrmntCorpBasicInfo02") + "?" + urlencode({**common, "inqryDiv": 3}), opener, counter)
    r = next((r for r in rows if re.sub(r"\D", "", _pick(r, "bizno")) == biz_no), rows[0] if rows else {})
    corp = Corp(biz_no=biz_no, name=_pick(r, "corpNm"), ceo=_pick(r, "ceoNm"),
                address=" ".join(x for x in (_pick(r, "adrs"), _pick(r, "dtlAdrs")) if x), tel=_pick(r, "telNo"),
                region=_pick(r, "rgnNm"), size=_pick(r, "corpBsnsDivNm"), opened_on=_pick(r, "opbizDt"))
    rows, _ = _call(CORP_URL.format(op="getPrcrmntCorpIndstrytyInfo02") + "?" + urlencode({**common, "inqryDiv": 1}), opener, counter)
    seen: set[str] = set()
    for r in rows:
        lic = _license(r, today)
        if lic["name"] and lic["name"] not in seen:
            seen.add(lic["name"])
            corp.industries.append(lic)
    return corp


# ---- 발주계획현황서비스 (2026-12-10 2단계) ----

PLAN_URL = "https://apis.data.go.kr/1230000/ao/OrderPlanSttusService/getOrderPlanSttusList{kind}PPSSrch"  # 나라장터 검색조건 조회


@dataclass
class Plan:
    """발주계획 한 건. 칸 이름은 공개 명세 사본(조달청 참고자료를 옮긴 저장소)에서 모았고 실제 응답으로 확인 전이다."""

    no: str  # 발주계획통합번호 (orderPlanUntyNo)
    kind: str
    title: str  # 사업명
    agency: str  # 발주기관
    year: int | None
    month: int | None
    amount: int | None  # 합계발주금액
    method: str  # 계약방법
    dept: str
    officer: str
    tel: str
    notice_nos: list[str]  # 이어진 입찰 공고번호 (bidNtceNoList, 쉼표)
    posted_at: datetime | None  # 게시일시
    changed_at: datetime | None  # 변경일시
    raw: dict = field(default_factory=dict)


def _ym_add(d: date, months: int) -> str:
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    return f"{y:04d}{m + 1:02d}"


PLAN_MONTHS_BACK = 3  # 발주년월이 이만큼 지난 계획까지 (늦어지는 사업이 많다)
PLAN_MONTHS_AHEAD = 12


def plan_from(r: dict, kind: str) -> Plan | None:
    no = _pick(r, "orderPlanUntyNo")
    if not no:
        return None
    nos = [re.sub(r"-\d{1,3}$", "", s.strip()) for s in re.split(r"[,\s]+", _pick(r, "bidNtceNoList")) if s.strip()]
    return Plan(no=no, kind=kind, title=_pick(r, "bizNm", "prdctClsfcNoNm"), agency=_pick(r, "orderInsttNm", "totlmngInsttNm"),
                year=_int(r.get("orderYear")), month=_int(r.get("orderMnth")), amount=_amount(r.get("sumOrderAmt") or r.get("orderContrctAmt")),
                method=_pick(r, "cntrctMthdNm"), dept=_pick(r, "deptNm"), officer=_pick(r, "ofclNm"), tel=_pick(r, "telNo"),
                notice_nos=list(dict.fromkeys(nos)), posted_at=_when(r.get("nticeDt")), changed_at=_when(r.get("chgDt")), raw=r)


def list_plans(key: str, kind: str, keyword: str, begin: datetime, end: datetime, today: date,
               opener: Opener = urlopen_bytes, counter: Callable[[int], None] | None = None) -> list[Plan]:
    """게시일시가 begin~end 이고 발주년월이 석 달 전~열두 달 뒤인 `kind` 발주계획 중 사업명에 keyword 가 든 것 (7일씩 나눠 부른다)."""
    out: list[Plan] = []
    for b, e in _windows(begin, end):
        params = {"serviceKey": key, "type": "json", "numOfRows": ROWS, "bizNm": keyword,
                  "orderBgnYm": _ym_add(today, -PLAN_MONTHS_BACK), "orderEndYm": _ym_add(today, PLAN_MONTHS_AHEAD),
                  "inqryBgnDt": b.strftime("%Y%m%d%H%M"), "inqryEndDt": e.strftime("%Y%m%d%H%M")}
        for r in _pages(PLAN_URL.format(kind=_PATH[kind]), params, opener, counter)[0]:
            p = plan_from(r, kind)
            if p is not None and keyword in p.title:
                out.append(p)
    return out
