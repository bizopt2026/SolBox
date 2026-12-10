"""조달청 API 클라이언트 (입찰 공고 2026-12-10): 견본 응답으로만 시험한다 (네트워크에 나가지 않는다)."""
from __future__ import annotations

import json
import urllib.error
from datetime import date, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from app import g2b

FIX = Path(__file__).parent / "fixtures" / "g2b"
KEY = "test-key/ab+cd=="
BEGIN, END = datetime(2026, 12, 4, 0, 0), datetime(2026, 12, 10, 2, 0)  # 달력 7일 (한 번에 조회)


def body(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


class Fake:
    """부른 주소를 적어 두고 차례로 응답을 준다 (마지막 응답은 되풀이)."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.urls: list[str] = []

    def __call__(self, url: str, timeout: float) -> bytes:
        self.urls.append(url)
        r = self.responses[min(len(self.urls), len(self.responses)) - 1]
        if isinstance(r, BaseException):
            raise r
        return json.dumps(r, ensure_ascii=False).encode("utf-8")


def q(url: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


def test_list_notices_reads_pages_and_fields():
    page1 = body("bids_ok.json")
    page1["response"]["body"]["totalCount"] = 150
    items = page1["response"]["body"]["items"]
    page1["response"]["body"]["items"] = [dict(items[0], bidNtceNo=f"N{i:03d}") for i in range(100)]
    page2 = body("bids_ok.json")
    page2["response"]["body"]["totalCount"] = 150
    page2["response"]["body"]["items"] = [dict(items[0], bidNtceNo=f"M{i:03d}") for i in range(50)]
    fake = Fake(page1, page2)
    got = g2b.list_notices(KEY, "cnstwk", "전기", BEGIN, END, 1_000_000_000, opener=fake)
    assert len(got) == 150 and len(fake.urls) == 2
    first = got[0]
    assert first.est_price == 3_250_000_000 and first.budget == 3_575_000_000
    assert first.closes_at == datetime(2026, 12, 19, 10, 0) and first.posted_at == datetime(2026, 12, 9, 10, 0)
    assert first.kind == "cnstwk" and first.title == "○○시 스마트 가로등 전기공사" and first.ord == "000"
    assert first.url.startswith("https://www.g2b.go.kr/")
    url = fake.urls[0]
    assert urlsplit(url).path.endswith("/BidPublicInfoService02/getBidPblancListInfoCnstwkPPSSrch02")
    params = q(url)
    assert params["bidNtceNm"] == "전기" and params["presmptPrceBgn"] == "1000000000"
    assert params["inqryDiv"] == "1" and params["type"] == "json" and params["numOfRows"] == "100"
    assert params["inqryBgnDt"] == "202612040000" and params["inqryEndDt"] == "202612100200"
    assert params["serviceKey"] == KEY and q(fake.urls[1])["pageNo"] == "2"


def test_one_item_as_dict_and_empty_string_items():
    assert len(g2b.list_notices(KEY, "servc", "통신", BEGIN, END, 0, opener=Fake(body("bids_one.json")))) == 1
    assert g2b.list_notices(KEY, "thng", "통신", BEGIN, END, 0, opener=Fake(body("bids_empty.json"))) == []


def test_missing_amount_is_none():
    b = body("bids_ok.json")
    got = g2b.list_notices(KEY, "cnstwk", "통신", BEGIN, END, 0, opener=Fake(b))
    assert got[1].budget is None and got[1].est_price == 1_400_000_000


def test_result_code_error_is_raised_with_korean_message():
    with pytest.raises(g2b.G2BError) as e:
        g2b.list_notices(KEY, "cnstwk", "전기", BEGIN, END, 0, opener=Fake(body("error_30.json")))
    assert e.value.code == "30" and e.value.permanent is True and "인증키" in e.value.message


def test_quota_error_is_not_permanent():
    err = {"response": {"header": {"resultCode": "22", "resultMsg": "LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR."}}}
    with pytest.raises(g2b.G2BError) as e:
        g2b.list_notices(KEY, "cnstwk", "전기", BEGIN, END, 0, opener=Fake(err))
    assert e.value.permanent is False and "한도" in e.value.message


@pytest.mark.parametrize("exc", [urllib.error.URLError("refused"), TimeoutError("slow"), ValueError("not json")])
def test_http_error_and_timeout_become_g2berror(exc):
    with pytest.raises(g2b.G2BError) as e:
        g2b.list_notices(KEY, "cnstwk", "전기", BEGIN, END, 0, opener=Fake(exc))
    assert e.value.code == "net" and "조달청에 연결하지 못했어요" in e.value.message
    assert KEY not in str(e.value) and "ab+cd" not in e.value.message


def test_non_json_body_is_an_error():
    with pytest.raises(g2b.G2BError):
        g2b.list_notices(KEY, "cnstwk", "전기", BEGIN, END, 0, opener=lambda url, timeout: b"<OpenAPI_ServiceResponse>SERVICE ERROR</OpenAPI_ServiceResponse>")


def test_mask_hides_service_key():
    assert g2b.mask("https://x/a?serviceKey=abc%2Fdef&b=1") == "https://x/a?serviceKey=***&b=1"
    assert g2b.mask("https://x/a?b=1&serviceKey=abc") == "https://x/a?b=1&serviceKey=***"


def test_counter_called_per_request():
    calls = []
    g2b.list_notices(KEY, "cnstwk", "전기", BEGIN, END, 0, opener=Fake(body("bids_ok.json")), counter=calls.append)
    assert calls == [1]


def test_list_awards_filters_title_and_walks_months_backwards():
    fake = Fake(body("awards_ok.json"))
    got, partial = g2b.list_awards(KEY, "cnstwk", "전기", datetime(2026, 9, 10), datetime(2026, 12, 10), opener=fake)
    assert partial is False
    assert {a.winner for a in got} == {"가나전기(주)"}  # 공고명에 "전기" 없는 줄은 뺀다 (같은 견본을 달마다 받아도)
    a = next(x for x in got if x.title == "◇◇시 변전설비 전기공사")
    assert a.biz_no == "1234567890" and a.amount == 4_800_000_000 and a.decided_on == date(2026, 9, 15)
    assert a.ceo == "홍길동" and a.address.startswith("경기도 수원시") and a.rate == 88.1 and a.agency == "◇◇시" and a.participants == 205
    assert all(q(u)["numOfRows"] == str(g2b.AWARD_ROWS) for u in fake.urls)
    assert urlsplit(fake.urls[0]).path.endswith("/getScsbidListSttusCnstwkPPSSrch")
    spans = sorted(((datetime.strptime(q(u)["inqryBgnDt"], "%Y%m%d%H%M"), datetime.strptime(q(u)["inqryEndDt"], "%Y%m%d%H%M")) for u in fake.urls),
                   reverse=True)  # 동시에 부르므로 부른 차례는 섞인다
    assert all(b < e and (e.date() - b.date()).days <= 6 and b.month == e.month for b, e in spans)  # 달력 7일 한도, 달을 넘지 않는다
    assert all(spans[i][0] > spans[i + 1][1] for i in range(len(spans) - 1))  # 최근 것부터 거꾸로, 겹치지 않게
    assert spans[0][1] == datetime(2026, 12, 10) and spans[-1][0] == datetime(2026, 9, 10)
    assert len(spans) == 15  # 12월 2 + 11월 5 + 10월 5 + 9월 3


def test_list_awards_stops_at_max_calls():
    fake = Fake(body("awards_ok.json"))
    got, partial = g2b.list_awards(KEY, "cnstwk", "전기", datetime(2025, 12, 10), datetime(2026, 12, 10), opener=fake, max_calls=3)
    assert partial is True and len(fake.urls) == 3


def _award_body(n_rows: int, total: int) -> dict:
    b = body("awards_ok.json")
    b["response"]["body"]["items"] = (b["response"]["body"]["items"] * 300)[:n_rows]
    b["response"]["body"]["totalCount"] = total
    return b


def test_fetch_awards_follows_server_page_cap():
    """서버가 쪽 크기를 100 으로 줄이면 그 크기로 나머지 쪽을 센다."""
    fake = Fake(_award_body(100, 250))
    span = (datetime(2026, 12, 4), datetime(2026, 12, 10))
    done, used, cut = g2b.fetch_awards(KEY, "cnstwk", "전기", [span], opener=fake)
    assert cut is False and used == 3 and 0 in done
    pages = sorted((int(q(u)["pageNo"]), q(u)["numOfRows"]) for u in fake.urls)
    assert pages == [(1, str(g2b.AWARD_ROWS)), (2, "100"), (3, "100")]


def test_fetch_awards_spends_budget_on_recent_spans_first():
    """한도가 모자라면 최근 조각부터 끝까지 받고, 나머지 쪽을 다 못 받을 조각은 버린다."""
    fake = Fake(_award_body(100, 500))  # 조각마다 5쪽
    spans = g2b.award_spans(datetime(2026, 9, 1), datetime(2026, 12, 10))
    done, used, cut = g2b.fetch_awards(KEY, "cnstwk", "전기", spans, opener=fake, max_calls=20, workers=3)
    assert cut is True and used <= 20 and len(fake.urls) == used
    assert sorted(done) == [0, 1, 2]  # 첫 쪽 3번 + 나머지 4쪽씩 3조각 = 15, 다음 묶음 첫 쪽 3번 = 18, 남은 2번으로는 못 끝낸다


def test_kinds():
    assert g2b.KINDS == {"cnstwk": "공사", "servc": "용역", "thng": "물품"}


# ---- 최종 검토 고침 (2026-12-10) ----

def test_http_401_with_xml_body_is_permanent_key_error():
    import io

    xml = b"<OpenAPI_ServiceResponse><cmmMsgHeader><returnReasonCode>30</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>"

    def opener(url, timeout):
        raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, io.BytesIO(xml))

    with pytest.raises(g2b.G2BError) as e:
        g2b.list_notices(KEY, "cnstwk", "전기", BEGIN, END, 0, opener=opener)
    assert e.value.permanent and e.value.code == "30"
    assert KEY not in str(e.value) and "serviceKey" not in str(e.value)


def test_http_403_with_json_body_reads_the_reason_code():
    """실제 공공데이터포털 관문의 403 응답 (2026-12-10 확인): JSON 몸통의 returnReasonCode 를 읽는다."""
    import io

    raw = json.dumps({"OpenAPI_ServiceResponse": {"cmmMsgHeader": {"errMsg": "SERVICE_KEY_IS_NOT_REGISTERED_ERROR",
                                                                   "returnAuthMsg": "등록되지 않은 서비스키", "returnReasonCode": "30"}}},
                     ensure_ascii=False, indent=2).encode("utf-8")

    def opener(url, timeout):
        raise urllib.error.HTTPError(url, 403, "Forbidden", {}, io.BytesIO(raw))

    with pytest.raises(g2b.G2BError) as e:
        g2b.list_notices(KEY, "cnstwk", "전기", BEGIN, END, 0, opener=opener)
    assert e.value.permanent and e.value.code == "30" and "등록되지 않은 키" in e.value.message


def test_http_403_without_body_is_permanent_key_error():
    import io

    def opener(url, timeout):
        raise urllib.error.HTTPError(url, 403, "Forbidden", {}, io.BytesIO(b"Forbidden"))

    with pytest.raises(g2b.G2BError) as e:
        g2b.list_notices(KEY, "cnstwk", "전기", BEGIN, END, 0, opener=opener)
    assert e.value.permanent and "인증키" in e.value.message


def test_http_500_is_transient():
    import io

    def opener(url, timeout):
        raise urllib.error.HTTPError(url, 500, "Server Error", {}, io.BytesIO(b"oops"))

    with pytest.raises(g2b.G2BError) as e:
        g2b.list_notices(KEY, "cnstwk", "전기", BEGIN, END, 0, opener=opener)
    assert not e.value.permanent


def test_missing_total_count_keeps_paging_until_short_page():
    full = body("bids_ok.json")
    item = full["response"]["body"]["items"][0]
    page1 = {"response": {"header": {"resultCode": "00"}, "body": {"items": [dict(item, bidNtceNo=f"P{i}") for i in range(g2b.ROWS)]}}}
    page2 = {"response": {"header": {"resultCode": "00"}, "body": {"items": [dict(item, bidNtceNo="LAST")]}}}
    fake = Fake(page1, page2)
    got = g2b.list_notices(KEY, "cnstwk", "전기", BEGIN, END, 0, opener=fake)
    assert len(fake.urls) == 2 and len(got) == g2b.ROWS + 1


# ---- 02 판 조회 기간·오류 봉투 (2026-12-10) ----

def test_bid_window_is_split_into_seven_calendar_days():
    fake = Fake(body("bids_empty.json"))
    g2b.list_notices(KEY, "servc", "통신", datetime(2026, 12, 3, 16, 40), datetime(2026, 12, 10, 16, 40), 0, opener=fake)
    spans = [(q(u)["inqryBgnDt"], q(u)["inqryEndDt"]) for u in fake.urls]
    assert spans == [("202612031640", "202612092359"), ("202612100000", "202612101640")]
    assert g2b._windows(datetime(2026, 12, 4), datetime(2026, 12, 10, 23, 59)) == [(datetime(2026, 12, 4), datetime(2026, 12, 10, 23, 59))]


def test_response_error_envelope_with_http_200_reads_the_code():
    err = {"nkoneps.com.response.ResponseError": {"header": {"resultCode": "07", "resultMsg": "입력범위값 초과 에러"}}}
    with pytest.raises(g2b.G2BError) as e:
        g2b.list_notices(KEY, "servc", "통신", BEGIN, END, 0, opener=Fake(err))
    assert e.value.code == "07" and "7일" in e.value.message and not e.value.permanent


def test_unknown_code_shows_code_and_message():
    err = {"response": {"header": {"resultCode": "77", "resultMsg": "새로운 오류"}}}
    with pytest.raises(g2b.G2BError) as e:
        g2b.list_notices(KEY, "servc", "통신", BEGIN, END, 0, opener=Fake(err))
    assert "코드 77" in e.value.message and "새로운 오류" in e.value.message


def test_nodata_code_is_an_empty_list():
    assert g2b.list_notices(KEY, "servc", "통신", BEGIN, END, 0, opener=Fake({"response": {"header": {"resultCode": "03", "resultMsg": "NODATA_ERROR"}}})) == []
