"""입찰 공고 1단계 보강 (2026-12-10): 개찰 결과 따라가기, 파트너 후보의 업체 정보·업종(사용자정보서비스), 사업자번호로 같은 업체 알아보기.
조달청에는 나가지 않고 견본 응답·가짜 opener 로만 본다."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select

from app import bids, g2b
from app.models import BidCorp, BidNotice, Partner

FIX = Path(__file__).parent / "fixtures" / "g2b"
NOW = datetime(2026, 12, 10, 2, 0)


def fixture(name: str) -> bytes:
    return (FIX / name).read_bytes()


def q(url: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


class Routed:
    """주소에 든 오퍼레이션 이름으로 견본을 고른다. `fail` 에 든 이름이면 오류 견본."""

    def __init__(self, fail: tuple[str, ...] = ()):
        self.urls: list[str] = []
        self.fail = fail

    def __call__(self, url: str, timeout: float) -> bytes:
        self.urls.append(url)
        if any(f in url for f in self.fail):
            return fixture("error_22.json")
        if "getPrcrmntCorpBasicInfo02" in url:
            return fixture("corp_basic.json")
        if "getPrcrmntCorpIndstrytyInfo02" in url:
            return fixture("corp_industry.json")
        if "getScsbidListSttus" in url and "PPSSrch" not in url:
            return fixture("award_one.json") if q(url).get("bidNtceNo") == "R26BK00000001" else fixture("bids_empty.json")
        return fixture("awards_ok.json")


def with_key(db):
    cfg = bids.get_config(db)
    cfg.key = "test-key"
    bids.save_config(db, cfg)
    db.commit()


def add_notice(db, no="R26BK00000001", opens=NOW - timedelta(days=2), title="○○ 전기공사", est=2_000_000_000) -> BidNotice:
    row = BidNotice(no=no, ord="000", kind="cnstwk", title=title, agency="○○시", demand_agency="○○시", est_price=est,
                    posted_at=NOW - timedelta(days=20), closes_at=(opens or NOW) - timedelta(hours=1), opens_at=opens,
                    keyword="전기", first_seen_at=NOW - timedelta(days=20), updated_at=NOW, raw={})
    db.add(row)
    db.commit()
    return row


# ---- 조달청 응답 읽기 ----

def test_awards_for_asks_one_notice():
    opener = Routed()
    got = g2b.awards_for("k", "cnstwk", "R26BK00000001", opener=opener)
    url = opener.urls[0]
    assert "/ScsbidInfoService/getScsbidListSttusCnstwk?" in url
    assert q(url)["inqryDiv"] == "4" and q(url)["bidNtceNo"] == "R26BK00000001"
    a = got[0]
    assert a.winner == "가나전기(주)" and a.participants == 214 and a.rate == pytest.approx(87.745)
    assert a.ceo == "홍길동" and a.address.startswith("경기도") and a.ord == "000"


def test_corp_info_reads_basic_and_licenses():
    opener = Routed()
    corp = g2b.corp_info("k", "1234567890", opener=opener, today=date(2026, 12, 10))
    basic, industry = (q(u) for u in opener.urls)
    assert basic["inqryDiv"] == "3" and basic["bizno"] == "1234567890" and "UsrInfoService02/getPrcrmntCorpBasicInfo02" in opener.urls[0]
    assert industry["inqryDiv"] == "1" and "getPrcrmntCorpIndstrytyInfo02" in opener.urls[1]
    assert corp.name == "가나전기(주)" and corp.ceo == "홍길동" and corp.address.endswith("2층") and corp.region == "경기도"
    valid = {i["name"]: i["valid"] for i in corp.industries}
    assert valid == {"전기공사업": True, "정보통신공사업": False, "소방시설공사업": False}  # 말소·유효기간 지남은 무효


# ---- 개찰 결과 따라가기 ----

def test_fetch_results_attaches_latest_round(db):
    with_key(db)
    due = add_notice(db)
    add_notice(db, no="OLD", opens=NOW - timedelta(days=bids.RESULT_WAIT_DAYS + 1))  # 2주 지난 것은 묻지 않는다
    add_notice(db, no="LATER", opens=NOW + timedelta(days=1))  # 개찰 전
    add_notice(db, no="NOOPEN", opens=None)
    opener = Routed()
    assert bids.fetch_results(db, NOW, opener=opener) == 1
    db.commit()
    assert [q(u)["bidNtceNo"] for u in opener.urls] == ["R26BK00000001"]
    db.refresh(due)
    assert due.result["winner"] == "다라전력" and due.result["ord"] == "001"  # 차수가 높은 줄
    assert due.result_at == NOW
    assert bids.fetch_results(db, NOW, opener=opener) == 0  # 결과가 붙은 공고는 다시 묻지 않는다
    assert len(opener.urls) == 1


def test_fetch_results_error_keeps_what_came(db):
    with_key(db)
    add_notice(db)
    add_notice(db, no="R26BK00000002", opens=NOW - timedelta(days=1))
    seq = iter([fixture("award_one.json"), fixture("error_22.json")])
    with pytest.raises(g2b.G2BError):
        bids.fetch_results(db, NOW, opener=lambda url, timeout: next(seq))
    db.commit()
    assert db.scalar(select(BidNotice).where(BidNotice.no == "R26BK00000001")).result is not None


def test_results_failure_does_not_fail_refresh(app, db):
    """밤 받기: 공고 받기는 성공으로 두고 결과 확인 실패만 따로 적는다."""
    with_key(db)
    add_notice(db)
    app.state.g2b_opener = Routed(fail=("getScsbidListSttusCnstwk?",))
    bids.run_locked(app, NOW)
    db.expire_all()
    assert bids.last_error(db) is None and bids.last_success(db) == NOW
    assert bids.results_error(db)["message"]
    app.state.g2b_opener = Routed()
    bids.run_locked(app, NOW + timedelta(minutes=5))
    db.expire_all()
    assert bids.results_error(db) is None
    assert db.scalar(select(BidNotice).where(BidNotice.no == "R26BK00000001")).result["winner"] == "다라전력"


def test_result_shown_on_detail_and_list(db, user_client):
    row = add_notice(db, opens=NOW - timedelta(days=2))
    row.closes_at = datetime.now() + timedelta(days=1)  # 목록 기본 보기(마감 안 지난 것)에 보이게
    row.result = bids.result_of(g2b.Award(bid_no=row.no, title=row.title, winner="가나전기(주)", biz_no="1234567890",
                                          amount=1_750_000_000, decided_on=date(2026, 12, 9), rate=87.745, participants=214))
    db.commit()
    html = user_client.get(f"/bids/{row.id}").text
    assert "개찰 결과" in html and "가나전기(주)" in html and "87.745%" in html and "214곳" in html and "17억 5천만 원" in html
    assert 'data-code="awarded"' in user_client.get("/bids").text


def test_missing_result_after_two_weeks(db, user_client):
    row = add_notice(db, opens=datetime.now() - timedelta(days=bids.RESULT_WAIT_DAYS + 1))
    assert "유찰됐거나 다시 공고됐을 수 있어요" in user_client.get(f"/bids/{row.id}").text
    row2 = add_notice(db, no="R2", opens=datetime.now() - timedelta(days=1))
    assert "매일 새벽 조달청에서 확인해" in user_client.get(f"/bids/{row2.id}").text
    row3 = add_notice(db, no="R3", opens=datetime.now() + timedelta(days=1))
    assert "개찰 결과" not in user_client.get(f"/bids/{row3.id}").text


# ---- 파트너 후보의 업체 정보 ----

def cand(name="가나전기(주)", biz="1234567890", wins=2):
    return {"name": name, "biz_no": biz, "wins": wins, "last_title": "", "last_date": "", "last_amount": None, "ceo": "", "address": "", "tel": ""}


def test_enrich_adds_corp_and_fit_and_caches(db):
    with_key(db)
    rows = [cand(), cand("다른업체", "2345678901", 1), cand("번호없음", "", 1)]
    opener = Routed()
    assert bids.enrich_candidates(db, "k", rows, "전기", NOW, opener=opener) == ""
    db.commit()
    assert len(opener.urls) == 4  # 사업자번호가 있는 두 곳 × 기본정보·업종
    ga = next(c for c in rows if c["name"] == "가나전기(주)")
    assert ga["corp"]["ceo"] == "홍길동" and ga["fit"] == ["전기공사업"]
    # "통신" 으로 찾은 공고: 정보통신공사업은 말소라 맞는 업종 없음 → 업종이 확인된 후보는 아래로
    rows2 = [cand("번호없음", "", 3), cand()]
    assert bids.enrich_candidates(db, "k", rows2, "통신", NOW + timedelta(days=1), opener=opener) == ""
    assert len(opener.urls) == 4  # 30일 안이면 보관한 정보를 쓴다
    assert rows2[-1]["name"] == "가나전기(주)" and rows2[-1]["fit"] == []
    assert db.get(BidCorp, "1234567890") is not None


def test_enrich_failure_leaves_note(db):
    rows = [cand()]
    note = bids.enrich_candidates(db, "k", rows, "전기", NOW, opener=Routed(fail=("UsrInfoService02",)))
    assert "업체 정보" in note and "corp" not in rows[0]


def test_candidates_show_corp_and_register_fills_contact(app, db, user_client):
    with_key(db)
    row = add_notice(db, opens=None)
    row.candidates = [{**cand(), "tel": "031-000-0000",
                       "corp": {"ceo": "홍길동", "region": "경기도", "size": "중소기업", "address": "경기도 수원시",
                                "industries": [{"name": "전기공사업", "valid": True}]}, "fit": ["전기공사업"]}]
    db.commit()
    html = user_client.get(f"/bids/{row.id}").text
    assert "<dt>대표</dt><dd>홍길동</dd>" in html and "경기도" in html and 'data-code="license-fit"' in html
    tok = re.search(r'name="_tok" value="([^"]+)"', html).group(1)
    r = user_client.post(f"/bids/{row.id}/partner", data={"_tok": tok, "biz_no": "1234567890"}, follow_redirects=False)
    assert "notice=bid_partner_created" in r.headers["location"]
    p = db.scalar(select(Partner))
    assert p.contact == "031-000-0000" and "사업자번호 123-45-67890" in p.memo and "업종: 전기공사업" in p.memo


def test_same_biz_no_is_known_even_with_other_name(db, user_client):
    row = add_notice(db, opens=None)
    db.add(Partner(name="가나 일렉트릭", memo="나라장터 낙찰 1건 · 사업자번호 123-45-67890"))
    row.candidates = [cand("가나전기(주)")]
    db.commit()
    html = user_client.get(f"/bids/{row.id}").text
    assert "이미 등록됨 · 가나 일렉트릭" in html



def test_results_error_shown_to_admin(db, admin_client):
    from app.models import AppSetting

    db.add(AppSetting(key=bids.RESULTS_ERROR_KEY, value={"at": NOW.isoformat(), "message": "오늘 조회 한도를 넘었어요."}))
    db.commit()
    assert "개찰 결과 확인 실패" in admin_client.get("/admin/bids").text
    assert "개찰 결과 확인 실패" in admin_client.get("/admin/bids/status").text
