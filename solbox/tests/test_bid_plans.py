"""발주계획 (2026-12-10 2단계): 받기·조건·공고 잇기·별표 알림·화면. 조달청에는 나가지 않고 견본 응답으로만 본다."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select

from app import bid_plans, bids, g2b
from app.models import BidNotice, BidPlan, BidPlanMark, Customer
from tests.conftest import make_user

FIX = Path(__file__).parent / "fixtures" / "g2b"
NOW = datetime(2026, 12, 10, 2, 0)


def fixture(name: str) -> bytes:
    return (FIX / name).read_bytes()


def q(url: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


class Opener:
    def __init__(self, body: bytes = b""):
        self.body = body or fixture("plans_ok.json")
        self.urls: list[str] = []

    def __call__(self, url: str, timeout: float) -> bytes:
        self.urls.append(url)
        return self.body if "OrderPlanSttusService" in url else fixture("bids_empty.json")


def with_key(db, kinds=("cnstwk",), keywords=("전기", "통신")):
    cfg = bids.get_config(db)
    cfg.key, cfg.kinds, cfg.keywords = "test-key", list(kinds), list(keywords)
    bids.save_config(db, cfg)
    db.commit()


# ---- 조달청 응답 읽기 ----

def test_list_plans_params_and_parse():
    opener = Opener()
    got = g2b.list_plans("k", "cnstwk", "통신", NOW - timedelta(days=2), NOW, NOW.date(), opener=opener)
    p = q(opener.urls[0])
    assert "/OrderPlanSttusService/getOrderPlanSttusListCnstwkPPSSrch?" in opener.urls[0]
    assert p["bizNm"] == "통신" and p["orderBgnYm"] == "202609" and p["orderEndYm"] == "202712"
    assert p["inqryBgnDt"] == "202612080200" and p["inqryEndDt"] == "202612100200"
    assert [x.title for x in got] == ["△△공사 통신망 고도화"]  # 사업명에 검색어가 든 것만
    plan = got[0]
    assert plan.notice_nos == ["R26BK00000001", "R26BK00000099"] and plan.year == 2026 and plan.month == 12
    assert plan.amount == 1_500_000_000 and plan.method == "제한경쟁" and plan.dept == "정보팀"


# ---- 저장 ----

def test_upsert_conditions_and_noticed(db):
    with_key(db)
    plans = [x for w in ("전기", "통신") for x in g2b.list_plans("k", "cnstwk", w, NOW - timedelta(days=1), NOW, NOW.date(), opener=Opener())]
    assert bid_plans.upsert(db, plans, NOW) == (2, 0)  # 3억 전기 보수는 최소 금액 밑, 냉난방은 검색어 밖
    db.commit()
    lamp = db.scalar(select(BidPlan).where(BidPlan.title.like("%가로등%")))
    assert lamp.noticed_at is None and lamp.keyword == "전기"
    net = db.scalar(select(BidPlan).where(BidPlan.title.like("%통신망%")))
    assert net.noticed_at == NOW
    later = NOW + timedelta(days=30)
    p = next(x for x in plans if "가로등" in x.title)
    p.notice_nos = ["R27BK00000001"]
    assert bid_plans.upsert(db, [p], later) == (0, 1)
    assert lamp.noticed_at == later and lamp.notice_nos == ["R27BK00000001"]
    assert bid_plans.upsert(db, [p], later + timedelta(days=1)) == (0, 0)  # 그대로면 고치지 않는다


def test_fetch_forward_then_backfill(db):
    with_key(db, keywords=("전기",))
    opener = Opener(fixture("bids_empty.json"))
    bid_plans.fetch(db, NOW, opener=opener)
    db.commit()
    spans = [(q(u)["inqryBgnDt"], q(u)["inqryEndDt"]) for u in opener.urls]
    assert spans[0] == ("202612040000", "202612100200")  # 앞으로: 달력 7일
    back_spans = spans[1:]  # 거꾸로: 그 앞 28일을 7일씩 네 조각
    assert len(back_spans) == bid_plans.BACKFILL_WINDOWS
    assert min(b for b, _ in back_spans) == "202611060000" and max(e for _, e in back_spans) == "202612032359"
    back = bid_plans._when(db, bid_plans.BACK_KEY)
    assert back == datetime(2026, 11, 6)
    opener.urls.clear()
    bid_plans.fetch(db, NOW + timedelta(days=1), opener=opener)
    assert q(opener.urls[0])["inqryBgnDt"] == "202612100200"  # 지난번 성공한 때부터
    assert max(q(u)["inqryEndDt"] for u in opener.urls[1:]) == "202611052359"  # 거꾸로는 이어서


def test_backfill_stops_after_a_year(db):
    with_key(db, keywords=("전기",))
    bids._put(db, bid_plans.FROM_KEY, NOW.isoformat())
    bids._put(db, bid_plans.BACK_KEY, (NOW - timedelta(days=bid_plans.BACKFILL_DAYS + 1)).isoformat())
    opener = Opener(fixture("bids_empty.json"))
    bid_plans.fetch(db, NOW, opener=opener)
    assert len(opener.urls) == 1


def test_run_failure_recorded_and_notices_still_ok(app, db):
    with_key(db)
    app.state.g2b_opener = lambda url, timeout: fixture("error_22.json") if "OrderPlan" in url else fixture("bids_empty.json")
    bids.run_locked(app, NOW)
    db.expire_all()
    assert bids.last_error(db) is None and bids.last_success(db) == NOW
    assert bid_plans.status(db)["kind"] == "error"
    app.state.g2b_opener = Opener()
    bids.run_locked(app, NOW + timedelta(hours=1))
    db.expire_all()
    assert bid_plans.status(db)["kind"] == "ok" and db.scalars(select(BidPlan)).all()


def test_purge_keeps_starred(db):
    old = dict(kind="cnstwk", title="옛 전기", agency="", year=2025, month=11, keyword="전기", first_seen_at=NOW, updated_at=NOW, notice_nos=[], raw={})
    a, b = BidPlan(no="A", **old), BidPlan(no="B", **old)
    keep = BidPlan(no="C", **{**old, "year": 2026, "month": 1})
    db.add_all([a, b, keep])
    user = make_user(db, "plans-purge")
    db.flush()
    db.add(BidPlanMark(user_id=user.id, plan_id=b.id, starred=True))
    db.commit()
    assert bid_plans.purge(db, NOW) == 1
    assert {p.no for p in db.scalars(select(BidPlan))} == {"B", "C"}


# ---- 화면 ----

def stored(db):
    with_key(db)
    plans = [x for w in ("전기", "통신") for x in g2b.list_plans("k", "cnstwk", w, NOW - timedelta(days=1), NOW, NOW.date(), opener=Opener())]
    bid_plans.upsert(db, plans, NOW)
    db.add(BidNotice(no="R26BK00000001", ord="000", kind="cnstwk", title="△△공사 통신망 고도화 공사", keyword="통신",
                     first_seen_at=NOW, updated_at=NOW, raw={}))
    db.commit()
    return db.scalar(select(BidPlan).where(BidPlan.title.like("%가로등%"))), db.scalar(select(BidPlan).where(BidPlan.title.like("%통신망%")))


def test_list_detail_and_links(db, user_client):
    lamp, net = stored(db)
    html = user_client.get("/bid-plans").text
    assert "○○시 스마트 가로등 전기공사" in html and "2027.03" in html and "32억 5천만 원" in html
    assert 'href="/bids/' in html and 'data-code="noticed"' in html
    assert 'aria-current="page"' in html and "/bid-plans" in html  # 입찰 공고 ↔ 발주계획 보기 전환
    assert "가로등" not in user_client.get("/bid-plans?view=noticed").text
    detail = user_client.get(f"/bid-plans/{net.id}").text
    assert "정보팀" in detail and "R26BK00000099" in detail and "조건(검색어·금액·종류) 밖" in detail
    notice = db.scalar(select(BidNotice))
    assert f'href="/bid-plans/{net.id}"' in user_client.get(f"/bids/{notice.id}").text  # 공고 상세에서 발주계획으로


def test_starred_plan_noticed_shows_on_home(db, user_client):
    lamp, _ = stored(db)
    db.add(Customer(name="첫 고객"))  # 막 설치한 서버의 시작 카드가 아닌 홈
    db.commit()
    r = user_client.post(f"/bid-plans/{lamp.id}/star", data={"next": "/bid-plans"}, follow_redirects=False)
    assert "notice=bid_plan_starred" in r.headers["location"]
    assert "관심 발주계획 공고" not in user_client.get("/").text
    p = g2b.Plan(no=lamp.no, kind="cnstwk", title=lamp.title, agency=lamp.agency, year=lamp.year, month=lamp.month, amount=lamp.amount,
                 method=lamp.method, dept=lamp.dept, officer=lamp.officer, tel=lamp.tel, notice_nos=["R27BK00000001"],
                 posted_at=lamp.posted_at, changed_at=None)
    bid_plans.upsert(db, [p], datetime.now())  # 별표를 단 뒤
    db.commit()
    home = user_client.get("/").text
    assert "관심 발주계획 공고" in home
    user_client.get("/bid-plans")  # 목록을 열면 0
    assert "관심 발주계획 공고" not in user_client.get("/").text
