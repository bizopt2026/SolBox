"""입찰 공고 파트너 후보의 발주 지역 우선 정렬 (2026-12-15). 조달청에는 나가지 않는다."""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from app import bids, cowork, g2b, regions
from app.models import BidNotice


@pytest.mark.parametrize("text,want", [
    ("부산광역시교육청", "부산"), ("조달청 부산지방조달청", "부산"), ("조달청", ""), ("", ""),
    ("경기도 부천시 원미구 ○○로 1", "경기"), ("김해시청", "경남"), ("한국전력공사 부산울산본부", "부산"),
    ("서울특별시 세종문화회관", "서울"), ("충청북도 청주시 흥덕구", "충북"), ("세종특별자치시 한누리대로", "세종"),
    ("전북특별자치도 전주시", "전북"), ("강원특별자치도 춘천시", "강원"), ("○○시 도로과", ""),
])
def test_sido_of(text, want):
    assert regions.sido_of(text) == want


def test_sidos_in_and_neighbors_symmetric():
    assert regions.sidos_in("부산광역시, 경상남도, 부산광역시") == ["부산", "경남"]
    assert set(regions.NEIGHBORS) == set(regions.SIDO_SHORT)
    for a, near in regions.NEIGHBORS.items():
        for b in near:
            assert a in regions.NEIGHBORS[b], (a, b)
    assert regions.neighbors("부산") == ("울산", "경남") and regions.neighbors("제주") == ()


@pytest.mark.parametrize("text,want", [
    # 광주광역시: 온 이름, 광주 + 자치구, 광주지방조달청
    ("광주광역시교육청", ["광주"]), ("광주광역시 북구 ○○로", ["광주"]), ("광주 광산구 하남산단", ["광주"]),
    ("조달청 광주지방조달청", ["광주"]), ("광주시 북구 ○○로", ["광주"]),
    # 경기 광주시: "광주시", 경기 뒤의 광주, 광주하남 (예전엔 모두 광주광역시로 읽었다)
    ("광주시청", ["경기"]), ("광주시 오포읍 ○○로", ["경기"]), ("경기도 광주시 초월읍", ["경기"]), ("경기 광주시", ["경기"]),
    ("경기 광주", ["경기"]), ("광주하남교육지원청", ["경기"]),
    # 쉼표로 나뉜 지역 목록은 따로
    ("경기, 광주", ["경기", "광주"]), ("경기도 광주시, 광주광역시", ["경기", "광주"]),
])
def test_gwangju_two_places(text, want):
    assert regions.sidos_in(text) == want


def test_gwangju_firm_ranked_by_right_region():
    """경기 광주시 업체가 광주광역시 공고에서 '지역 내'로, 경기 공고에서 '다른 지역'으로 잡히던 것."""
    awards = [award("오포통신", "경기도 광주시 오포읍 ○○로", n=i) for i in range(3)] + [award("광산통신", "광주광역시 광산구 ○○로")]
    rows = bids.candidates_for(notice(demand="광주광역시교육청", agency="조달청 광주지방조달청"), awards)
    assert [(c["name"], c["sido"], c["tier"]) for c in rows] == [
        ("광산통신", "광주", bids.TIER_IN), ("오포통신", "경기", bids.TIER_OTHER)]
    rows = bids.candidates_for(notice(demand="광주시청", agency="조달청"), awards)
    assert [(c["name"], c["tier"]) for c in rows] == [("오포통신", bids.TIER_IN), ("광산통신", bids.TIER_OTHER)]
    # 지역 제한 "경기도 광주시" 는 경기만 (광주광역시 업체는 제한 밖)
    rows = bids.candidates_for(notice(raw={"prtcptPsblRgnNm": "경기도 광주시"}), awards)
    assert [(c["name"], c["limit_ok"]) for c in rows] == [("오포통신", True), ("광산통신", False)]


def notice(demand="부산광역시교육청", agency="조달청 부산지방조달청", raw=None, est=1_160_000_000):
    return BidNotice(id=1, no="N1", ord="000", kind="cnstwk", title="(긴급) ○○고등학교 교사신축 정보통신공사", keyword="통신",
                     agency=agency, demand_agency=demand, est_price=est, budget=None, raw=raw or {})


def test_region_prefers_demand_agency_over_notice_agency():
    r = bids.bid_region(notice())
    assert (r["sidos"], r["source"], r["basis"]) == (["부산"], "수요기관", "부산광역시교육청")
    assert r["near"] == ["울산", "경남"] and r["limit"] == [] and r["limit_text"] == ""
    # 조달청 본청이 낸 공고라도 수요기관 지역이 먼저
    assert bids.bid_region(notice(demand="경상남도 김해시", agency="조달청"))["sidos"] == ["경남"]
    # 수요기관에서 못 읽으면 공고기관 (지방조달청)
    r = bids.bid_region(notice(demand="한국○○공사", agency="조달청 광주지방조달청"))
    assert (r["sidos"], r["source"]) == (["광주"], "공고기관")
    # 둘 다 모르면 지역 없음
    assert bids.bid_region(notice(demand="한국○○공사", agency="조달청"))["sidos"] == []


def test_region_limit_and_duty_fields_come_first():
    r = bids.bid_region(notice(demand="서울특별시", raw={"prtcptPsblRgnNm": "부산광역시, 경상남도", "rgnLmtBidLocplcJdgmBssNm": "본사 소재지"}))
    assert (r["sidos"], r["source"], r["limit"]) == (["부산", "경남"], "지역 제한", ["부산", "경남"])
    assert r["near"] == ["울산", "대구", "경북", "전북", "전남"] and r["limit_basis"] == "본사 소재지"
    r = bids.bid_region(notice(demand="서울특별시", raw={"jntcontrctDutyRgnNm1": "울산광역시"}))
    assert (r["sidos"], r["source"], r["limit"], r["duty"]) == (["울산"], "지역의무 공동도급", [], ["울산"])
    # 지역 제한 글을 읽지 못하면 확인 대상 없이 글만 둔다
    r = bids.bid_region(notice(raw={"prtcptLmtRgnNm": "○○권역"}))
    assert (r["limit"], r["limit_text"], r["source"]) == ([], "○○권역", "수요기관")


def award(name, address, amount=1_000_000_000, biz=None, day=date(2026, 11, 1), n=0):
    return g2b.Award(bid_no=f"B-{name}-{n}", title="○○ 통신공사", winner=name, biz_no=biz or name, amount=amount, decided_on=day, address=address)


def test_candidates_region_first_then_wins():
    """사용자 예: 부산광역시교육청 공고에 경기·울산·충북 업체가 낙찰 수로 위에 오던 것 → 부산, 인접, 다른 지역 순."""
    awards = ([award("부천통신", "경기도 부천시 ○○로", n=i) for i in range(5)] + [award("울산통신", "울산광역시 남구", n=i) for i in range(3)]
              + [award("부산통신", "부산광역시 해운대구", n=0)] + [award("주소없음", "", n=i) for i in range(4)]
              + [award("청주통신", "충청북도 청주시", n=i) for i in range(4)])
    rows = bids.candidates_for(notice(), awards)
    assert [(c["name"], c["sido"], c["tier"]) for c in rows] == [
        ("부산통신", "부산", bids.TIER_IN), ("울산통신", "울산", bids.TIER_NEAR), ("부천통신", "경기", bids.TIER_OTHER),
        ("청주통신", "충북", bids.TIER_OTHER), ("주소없음", "", bids.TIER_UNKNOWN)]
    assert all(c["limit_ok"] is None for c in rows)


def test_region_sorted_before_cap():
    """낙찰 수로 먼저 30곳을 자르면 낙찰 1건인 지역 업체가 빠진다: 지역 순으로 늘어놓은 뒤 자른다."""
    awards = [award(f"서울{i}", "서울특별시 중구", n=k) for i in range(40) for k in range(2)] + [award("부산1건", "부산광역시 중구")]
    rows = bids.candidates_for(notice(), awards)
    assert len(rows) == bids.MAX_CANDIDATES and rows[0]["name"] == "부산1건"


def test_no_region_keeps_wins_order():
    awards = [award("부산통신", "부산광역시 중구")] + [award("서울통신", "서울특별시 중구", n=i) for i in range(2)]
    rows = bids.candidates_for(notice(demand="한국○○공사", agency="조달청"), awards)
    assert [c["name"] for c in rows] == ["서울통신", "부산통신"] and {c["tier"] for c in rows} == {bids.TIER_IN}


def test_limit_marks_outside_and_moves_down():
    raw = {"prtcptPsblRgnNm": "부산광역시"}
    awards = ([award("울산통신", "울산광역시 남구", n=i) for i in range(3)] + [award("부산통신", "부산광역시 중구")]
              + [award("주소없음", "", n=i) for i in range(2)])
    rows = bids.candidates_for(notice(raw=raw), awards)
    assert [(c["name"], c["tier"], c["limit_ok"]) for c in rows] == [
        ("부산통신", bids.TIER_IN, True), ("주소없음", bids.TIER_UNKNOWN, None), ("울산통신", bids.TIER_OUT, False)]


def test_rank_uses_corp_address_and_keeps_license_order_inside_tier():
    rows = [{"name": "가", "address": "", "corp": {"address": "부산광역시 중구", "industries": [{"name": "전기공사업", "valid": True}]}, "fit": []},
            {"name": "나", "address": "부산광역시 동구", "corp": {"industries": [{"name": "정보통신공사업", "valid": True}]}, "fit": ["정보통신공사업"]},
            {"name": "다", "address": "경상남도 김해시"}]
    bids.rank_by_region(rows, bids.bid_region(notice()))
    assert [(c["name"], c["sido"], c["tier"]) for c in rows] == [("나", "부산", 0), ("가", "부산", 0), ("다", "경남", 1)]


def test_enrich_resort_keeps_region_tier(db):
    """업종 없음은 같은 지역 칸 안에서만 내려간다 (보관한 업체 정보를 써서 조달청은 부르지 않는다)."""
    from app.models import BidCorp

    now = datetime(2026, 12, 15)
    db.add_all([BidCorp(biz_no="1111111111", info={"industries": [{"name": "전기공사업", "valid": True}]}, fetched_at=now),
                BidCorp(biz_no="2222222222", info={"industries": [{"name": "정보통신공사업", "valid": True}]}, fetched_at=now)])
    db.commit()
    rows = [{"name": "부산", "biz_no": "1111111111", "tier": bids.TIER_IN}, {"name": "울산", "biz_no": "2222222222", "tier": bids.TIER_NEAR}]

    def no_call(url, timeout):
        raise AssertionError(url)

    assert bids.enrich_candidates(db, "k", rows, "통신", now, opener=no_call) == ""
    assert [(c["name"], c["fit"]) for c in rows] == [("부산", []), ("울산", ["정보통신공사업"])]


# ---- 화면 ----

def add_notice(db, **kw):
    n = notice(**kw)
    n.id = None
    n.closes_at = datetime.now() + timedelta(days=5)
    db.add(n)
    db.commit()
    return n


def test_panel_explains_region_rule(db, user_client):
    row = add_notice(db)
    html = user_client.get(f"/bids/{row.id}").text
    assert '검색어 "통신"으로' in html and 'data-code="bid-region">부산</b> 업체 먼저' in html and "인접 지역(울산·경남)" in html
    assert "수요기관: 부산광역시교육청" in html and "전국)" not in html
    row.candidates = bids.candidates_for(row, [award("울산통신", "울산광역시 남구"), award("청주통신", "충청북도 청주시")])
    db.commit()
    html = user_client.get(f"/bids/{row.id}").text
    assert 'data-code="region-none"' in html and "부산 업체는 후보에 없었어요. 인접 지역 업체부터 보여요." in html
    assert 'data-code="region-near"' in html and 'data-code="region-in"' not in html
    row.candidates = bids.candidates_for(row, [award("부산통신", "부산광역시 중구")])
    db.commit()
    html = user_client.get(f"/bids/{row.id}").text
    assert 'data-code="region-in"' in html and 'data-code="region-none"' not in html


def test_panel_unknown_region_and_old_results(db, user_client):
    row = add_notice(db, demand="한국○○공사", agency="조달청")
    row.candidates = [{"name": "옛후보", "biz_no": "", "wins": 1, "last_title": "", "last_date": "", "last_amount": None}]
    db.commit()
    html = user_client.get(f"/bids/{row.id}").text
    assert "발주 지역을 알 수 없어 전국에서 낙찰 수 순이에요." in html and 'data-code="region-old"' in html


def test_panel_limit_notice_and_badges(db, user_client):
    row = add_notice(db, raw={"prtcptPsblRgnNm": "부산광역시", "rgnLmtBidLocplcJdgmBssNm": "본사 소재지"})
    row.candidates = bids.candidates_for(row, [award("부산통신", "부산광역시 중구"), award("울산통신", "울산광역시 남구"), award("주소없음", "")])
    db.commit()
    html = user_client.get(f"/bids/{row.id}").text
    assert 'data-code="region-limit"' in html and "<b>부산광역시</b> 업체만 들어갈 수 있는 지역 제한 입찰이에요 (본사 소재지)" in html
    assert 'data-code="region-out"' in html and 'data-code="region-unknown"' in html
    assert html.index("부산통신") < html.index("주소없음") < html.index("울산통신")
    assert "지역 제한: 부산광역시" in cowork.cowork_items.bid_text(row)


@pytest.mark.parametrize("raw", [
    {"prtcptLmtRgnNm": "공고서참조"},  # 2026-12-16 회사 PC 공고: 지역제한 "공고서참조", 참가가능지역 빈칸
    {"prtcptPsblRgnNm": "", "rgnLmtBidLocplcJdgmBssNm": "공고서 참조"},  # 다른 지역 칸에 와도
    {"prtcptLmtRgnNm": "○○권역"},  # 시·도를 못 읽은 글
    {"jntcontrctDutyRgnNm1": "공고서참조"},
])
def test_region_doc_ref(raw):
    r = bids.bid_region(notice(raw=raw))
    assert r["doc_ref"] and r["limit"] == [] and (r["sidos"], r["source"]) == (["부산"], "수요기관")


def test_region_doc_ref_off_for_plain_notice():
    assert not bids.bid_region(notice())["doc_ref"]
    assert not bids.bid_region(notice(raw={"prtcptPsblRgnNm": "부산광역시", "bidNtceNm": "공고서참조 바랍니다"}))["doc_ref"]


def test_panel_doc_ref_notice_and_link(db, user_client):
    """첨부 링크 칸이 없으면 '공고서 확인하기'가 나라장터 공고 화면을 연다."""
    row = add_notice(db, raw={"prtcptLmtRgnNm": "공고서참조", "prtcptPsblRgnNm": ""})
    row.url = "https://www.g2b.go.kr/link/PNPE027_01/single/?bidPbancNo=R26BK01234567"
    db.commit()
    html = user_client.get(f"/bids/{row.id}").text
    assert 'data-code="region-doc"' in html and "지역 조건은 공고서에 있어요." in html
    assert "공고서에서 확인해 주세요. 후보 순서는 수요기관 기준이에요." in html
    assert 'data-code="doc-open" href="https://www.g2b.go.kr/link/PNPE027_01/' in html and "나라장터 공고 화면의 첨부에서 받아요" in html
    assert 'target="_blank" rel="noopener noreferrer">공고서 확인하기</a>' in html
    assert 'data-code="region-limit"' not in html and "지역 이름을 읽지 못해" not in html
    assert "- 지역 조건: 공고서에 있음" in cowork.cowork_items.bid_text(row)
    # 공고 링크도 없으면 단추 없이 글만
    row.url = ""
    db.commit()
    html = user_client.get(f"/bids/{row.id}").text
    assert "지역 조건은 공고서에 있어요." in html and 'data-code="doc-open"' not in html


G2B_FILE = "https://www.g2b.go.kr:8081/ep/co/fileDownload.do?fnum="


def test_doc_files_picks_g2b_links_in_order():
    raw = {"prtcptLmtRgnNm": "공고서참조", "bidNtceDtlUrl": "https://www.g2b.go.kr/link/x",
           "ntceSpecDocUrl10": G2B_FILE + "10", "ntceSpecFileNm10": "열번째.pdf",
           "ntceSpecDocUrl1": G2B_FILE + "1", "ntceSpecFileNm1": "입찰공고문.hwp",
           "ntceSpecDocUrl2": G2B_FILE + "2", "ntceSpecFileNm2": "",
           "ntceSpecDocUrl3": "https://evil.example/a.hwp", "ntceSpecFileNm3": "다른곳.hwp",
           "ntceSpecDocUrl4": G2B_FILE + "1",  # 같은 주소는 한 번
           "ntceSpecDocUrl5": "javascript:alert(1)", "stdNtceDocUrl": "https://www.g2b.go.kr/std/1"}
    files = bids.doc_files(notice(raw=raw))
    assert files == [{"name": "입찰공고문.hwp", "url": G2B_FILE + "1"}, {"name": "공고서 2", "url": G2B_FILE + "2"},
                     {"name": "열번째.pdf", "url": G2B_FILE + "10"}, {"name": "표준 공고서", "url": "https://www.g2b.go.kr/std/1"}]
    assert bids.doc_files(notice()) == []


def test_panel_doc_button_one_file_and_list(db, user_client):
    row = add_notice(db, raw={"prtcptLmtRgnNm": "공고서참조", "ntceSpecDocUrl1": G2B_FILE + "1", "ntceSpecFileNm1": "입찰공고문.hwp"})
    row.url = "https://www.g2b.go.kr/link/x"
    db.commit()
    html = user_client.get(f"/bids/{row.id}").text
    assert f'data-code="doc-open" href="{G2B_FILE}1"' in html and '<span class="muted">입찰공고문.hwp</span>' in html
    assert 'data-code="doc-list"' not in html and "나라장터 공고 화면의 첨부에서 받아요" not in html
    row.raw = {**row.raw, "ntceSpecDocUrl2": G2B_FILE + "2", "ntceSpecFileNm2": "과업지시서.pdf"}
    db.commit()
    html = user_client.get(f"/bids/{row.id}").text
    assert 'data-code="doc-list"' in html and "공고서 확인하기 (2개)" in html
    assert f'href="{G2B_FILE}2" target="_blank" rel="noopener noreferrer">과업지시서.pdf</a>' in html
    # 지역을 읽은 공고에는 단추가 없다
    row.raw = {"prtcptPsblRgnNm": "부산광역시", "ntceSpecDocUrl1": G2B_FILE + "1"}
    db.commit()
    html = user_client.get(f"/bids/{row.id}").text
    assert 'data-code="region-doc"' not in html and "공고서 확인하기" not in html


def test_panel_no_doc_ref_notice_when_region_read(db, user_client):
    row = add_notice(db, raw={"prtcptPsblRgnNm": "부산광역시"})
    html = user_client.get(f"/bids/{row.id}").text
    assert 'data-code="region-doc"' not in html and 'data-code="region-limit"' in html


def test_region_unread_flag():
    """2026-12-16 회사 PC: 나라장터 화면은 지역제한 "공고서참조"인데 조회 자료에서는 지역 칸을 못 읽은 공고. 칸이 없거나 비어도 같다."""
    assert bids.bid_region(notice(raw={"bidNtceNo": "R26BK01902546"}))["region_unread"]
    assert bids.bid_region(notice(raw={"prtcptPsblRgnNm": "", "prtcptLmtRgnNm": None, "jntcontrctDutyRgnNm1": " "}))["region_unread"]
    assert bids.bid_region(notice(raw={"rgnLmtBidLocplcJdgmBssNm": "본사 소재지"}))["region_unread"]
    # 지역을 읽었거나 공고서참조면 아니다
    assert not bids.bid_region(notice(raw={"prtcptPsblRgnNm": "부산광역시"}))["region_unread"]
    assert not bids.bid_region(notice(raw={"jntcontrctDutyRgnNm1": "부산광역시"}))["region_unread"]
    assert not bids.bid_region(notice(raw={"prtcptPsblRgnNm": "공고서참조"}))["region_unread"]


@pytest.mark.parametrize("raw", [{"prtcptPsblRgnNm": ""}, {"prtcptPsblRgnNm": "", "jntcontrctDutyRgnNm1": "", "rgnLmtBidLocplcJdgmBssNm": ""}])
def test_panel_empty_region_fields_show_doc_button(db, user_client, raw):
    """빈 지역 칸만 있는 공고에도 회색 안내와 공고서 확인하기 단추가 보인다."""
    row = add_notice(db, raw={**raw, "ntceSpecDocUrl1": G2B_FILE + "1", "ntceSpecFileNm1": "입찰공고문.hwp"})
    html = user_client.get(f"/bids/{row.id}").text
    assert 'data-code="region-nofield"' in html and f'data-code="doc-open" href="{G2B_FILE}1"' in html


def test_panel_no_region_fields_shows_doc_button(db, user_client):
    row = add_notice(db, raw={"bidNtceNo": "R26BK01902546", "ntceSpecDocUrl1": G2B_FILE + "1", "ntceSpecFileNm1": "입찰공고문.hwp"})
    row.url = "https://www.g2b.go.kr/link/x"
    db.commit()
    html = user_client.get(f"/bids/{row.id}").text
    assert 'data-code="region-nofield"' in html and "조달청 자료에는 지역 제한·지역의무 공동도급 내용이 없어요." in html
    assert f'data-code="doc-open" href="{G2B_FILE}1"' in html and 'data-code="region-doc"' not in html
    # 정렬은 그대로 수요기관 기준
    assert 'data-code="bid-region">부산</b> 업체 먼저' in html and "수요기관: 부산광역시교육청" in html


def test_ai_text_names_region_and_tier(db):
    row = add_notice(db)
    row.candidates = bids.candidates_for(row, [award("부산통신", "부산광역시 중구"), award("울산통신", "울산광역시 남구")])
    db.commit()
    text = cowork.cowork_items.bid_text(row)
    assert "발주 지역: 부산 (수요기관 부산광역시교육청)" in text
    assert "- 부산통신 (부산, 지역 내): 낙찰 1건" in text and "- 울산통신 (울산, 인접 지역)" in text


def test_detail_ai_card_under_memo_left_column(db, user_client):
    """12/16 사용자 결정: 입찰 상세의 AI 대화 카드는 왼쪽 '내 메모' 바로 아래 (파트너 후보도 왼쪽으로: 새 모양 2027-01-01)."""
    row = add_notice(db)
    html = user_client.get(f"/bids/{row.id}").text
    main = html.split('<div class="dmain">', 1)[1].split('id="more"')[0].split('<aside class="daside"')[0]
    assert 'id="h-cowork"' in main and html.count('id="h-cowork"') == 1
    assert main.index('id="h-memo"') < main.index('id="h-cowork"')
    assert 'id="h-cand">파트너 후보' in main and "파트너 후보와 AI 대화" not in html
