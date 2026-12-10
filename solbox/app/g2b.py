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
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

KINDS = {"cnstwk": "공사", "servc": "용역", "thng": "물품"}
_PATH = {"cnstwk": "Cnstwk", "servc": "Servc", "thng": "Thng"}
# 입찰공고는 2026-11-03 개편된 02 판 (서비스·오퍼레이션 이름 끝에 02; 02 판으로 승인받은 키로 옛 주소를 부르면 코드 30)
BID_URL = "https://apis.data.go.kr/1230000/ad/BidPublicInfoService02/getBidPblancListInfo{kind}PPSSrch02"
AWARD_URL = "https://apis.data.go.kr/1230000/as/ScsbidInfoService/getScsbidListSttus{kind}PPSSrch"
ROWS = 100
TIMEOUT_S = 20.0
MAX_PAGES = 50  # 한 번 조회의 쪽 수 상한 (검색어가 너무 넓을 때 끝없이 돌지 않게)

Opener = Callable[[str, float], bytes]

# 공공데이터포털 오류 코드 → (사람이 읽는 글, 고칠 때까지 다시 해도 소용없는지)
_CODES = {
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


def _amount(v) -> int | None:
    s = str(v or "").replace(",", "").strip()
    if not s:
        return None
    try:
        n = int(float(s))
    except ValueError:
        return None
    return n if n > 0 else None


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
    resp = data.get("response", data) if isinstance(data, dict) else {}
    header = resp.get("header") or {}
    code = str(header.get("resultCode", "")).strip()
    if code not in ("00", "0"):
        raise _code_error(code or "99")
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


def _code_error(code: str) -> G2BError:
    message, permanent = _CODES.get(code, _CODES["99"])
    return G2BError(code, message, permanent)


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
    params = _common(key, keyword, begin, end)
    if min_price > 0:
        params["presmptPrceBgn"] = min_price
    rows, _, _ = _pages(BID_URL.format(kind=_PATH[kind]), params, opener, counter)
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


def list_awards(key: str, kind: str, keyword: str, begin: datetime, end: datetime, opener: Opener = urlopen_bytes,
                counter: Callable[[int], None] | None = None, max_calls: int | None = None) -> tuple[list[Award], bool]:
    """begin~end 의 `kind` 낙찰 결과 중 공고명에 keyword 가 든 것, 최근 달부터. (결과, 한도로 멈췄는지)."""
    out: list[Award] = []
    used = 0
    for start, stop in month_windows(begin, end):
        left = None if max_calls is None else max_calls - used
        if left is not None and left <= 0:
            return out, True
        params = _common(key, keyword, start, stop - timedelta(minutes=1) if stop != end else stop)
        rows, calls, cut = _pages(AWARD_URL.format(kind=_PATH[kind]), params, opener, counter, left)
        used += calls
        for r in rows:
            title = str(r.get("bidNtceNm") or "").strip()
            winner = str(r.get("bidwinnrNm") or "").strip()
            if keyword not in title or not winner:
                continue
            decided = _when(r.get("fnlSucsfDate") or r.get("rlOpengDt"))
            out.append(Award(bid_no=str(r.get("bidNtceNo") or "").strip(), title=title, winner=winner,
                             biz_no=re.sub(r"\D", "", str(r.get("bidwinnrBizno") or "")), amount=_amount(r.get("sucsfbidAmt")),
                             decided_on=decided.date() if decided else None))
        if cut:
            return out, True
    return out, False
