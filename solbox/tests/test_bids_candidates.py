"""입찰 공고의 파트너 후보 찾기와 파트너사 등록 (2026-12-10). 조달청에는 나가지 않는다."""
from __future__ import annotations

import json
import re
import threading
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app import bids, g2b
from app.models import BidNotice, Partner

FIX = Path(__file__).parent / "fixtures" / "g2b"
EMPTY = json.loads((FIX / "bids_empty.json").read_text(encoding="utf-8"))
AWARDS = json.loads((FIX / "awards_ok.json").read_text(encoding="utf-8"))


def award(amount, biz="1234567890", name="가나전기(주)", title="○○ 전기공사", day=date(2026, 11, 1), bid_no=None):
    return g2b.Award(bid_no=bid_no or f"B{amount}{day}", title=title, winner=name, biz_no=biz, amount=amount, decided_on=day)


def notice_row(est=3_000_000_000, budget=None):
    return BidNotice(id=1, no="N1", ord="000", kind="cnstwk", title="○○ 전기공사", keyword="전기", est_price=est, budget=budget)


def test_candidates_grouped_and_banded():
    rows = bids.candidates_for(notice_row(), [
        award(500_000_000), award(1_200_000_000, day=date(2026, 10, 1)), award(5_000_000_000, day=date(2026, 11, 2)),
        award(9_500_000_000, biz="999", name="큰회사"), award(2_000_000_000, biz="", name="이름만"),
    ])
    by_name = {r["name"]: r for r in rows}
    assert set(by_name) == {"가나전기(주)", "이름만"}
    ga = by_name["가나전기(주)"]
    assert ga["wins"] == 2 and ga["biz_no"] == "1234567890"
    assert ga["last_date"] == "2026-11-02" and ga["last_amount"] == 5_000_000_000
    assert rows[0]["name"] == "가나전기(주)"  # 낙찰 수 많은 순


def test_candidates_band_uses_budget_then_none():
    awards = [award(500_000_000), award(9_500_000_000, biz="2")]
    assert len(bids.candidates_for(notice_row(est=None, budget=3_000_000_000), awards)) == 0
    assert len(bids.candidates_for(notice_row(est=None, budget=None), awards)) == 2  # 금액이 없으면 띠 없이


def test_candidates_same_award_counted_once():
    a = award(2_000_000_000, bid_no="SAME")
    assert bids.candidates_for(notice_row(), [a, a])[0]["wins"] == 1


def test_candidates_capped_at_30():
    rows = bids.candidates_for(notice_row(), [award(2_000_000_000, biz=str(i), name=f"업체{i}") for i in range(40)])
    assert len(rows) == 30


# ---- 배경 찾기 ----

class Opener:
    """첫 응답들을 차례로 주고 그 뒤로는 `rest` (기본 빈 응답). gate 가 있으면 첫 호출에서 기다린다."""

    def __init__(self, *first, rest=EMPTY, gate: threading.Event | None = None):
        self.first, self.rest, self.gate, self.calls, self.urls = list(first), rest, gate, 0, []
        self.lock = threading.Lock()  # 낙찰 조회·업체 정보는 여러 스레드가 동시에 부른다

    @property
    def award_calls(self) -> int:
        return sum("ScsbidInfoService" in u for u in self.urls)

    def __call__(self, url, timeout):
        with self.lock:
            self.calls += 1
            n = self.calls
            self.urls.append(url)
        if self.gate is not None:
            self.gate.wait(5)
        body = self.first[n - 1] if n <= len(self.first) else self.rest
        return json.dumps(body, ensure_ascii=False).encode("utf-8")


def ready(app, db, opener, est=3_250_000_000):
    cfg = bids.get_config(db)
    cfg.key = "k-1234"
    bids.save_config(db, cfg)
    n = g2b.Notice(no="R26BK01234567", ord="000", kind="cnstwk", title="○○시 스마트 가로등 전기공사", agency="○○시", demand_agency="",
                   est_price=est, budget=None, posted_at=datetime.now(), closes_at=datetime.now() + timedelta(days=9), opens_at=None, url="")
    bids.upsert(db, [n], datetime.now())
    db.commit()
    app.state.g2b_opener = opener
    return db.scalar(select(BidNotice))


def wait(app):
    t = getattr(app.state, "bids_cand_thread", None)
    if t is not None:
        t.join(10)


def test_search_stores_results(app, db, admin_client):
    row = ready(app, db, Opener(AWARDS))
    assert bids.start_candidates(app, row.id) == "started"
    wait(app)
    db.expire_all()
    row = db.get(BidNotice, row.id)
    assert [c["name"] for c in row.candidates] == ["가나전기(주)"] and row.candidates[0]["wins"] == 2
    assert row.candidates_partial is False and row.candidates_at is not None
    opener = app.state.g2b_opener  # 낙찰은 12개월을 7일 조각마다 한 번 (조달청 한도), 상한 안. 그 뒤 업체 정보 두 번씩
    assert 50 <= opener.award_calls <= bids.MAX_CALLS_PER_SEARCH
    assert bids.calls_today(db, date.today()) == opener.calls


def test_start_twice_runs_once(app, db):
    gate = threading.Event()
    row = ready(app, db, Opener(AWARDS, gate=gate))
    assert bids.start_candidates(app, row.id) == "started"
    assert bids.start_candidates(app, row.id) == "running"
    gate.set()
    wait(app)


def test_no_key(app, db):
    row = ready(app, db, Opener(AWARDS))
    cfg = bids.get_config(db)
    cfg.key = ""
    bids.save_config(db, cfg)
    db.commit()
    assert bids.start_candidates(app, row.id) == "no_key"


def test_partial_when_call_cap_hit(app, db, user_client):
    big = json.loads(json.dumps(AWARDS))
    body = big["response"]["body"]
    body["items"] = body["items"] * 25  # 100줄
    body["totalCount"] = 1000  # 조각마다 10쪽: 한 번에 7조각이라 날짜와 상관없이(한 달은 많아야 5조각) 첫 번째는 한 달, 두 번째는 한 달을 더 채운다
    row = ready(app, db, Opener(rest=big))
    assert bids.start_candidates(app, row.id) == "started"
    wait(app)
    assert app.state.g2b_opener.award_calls <= bids.MAX_CALLS_PER_SEARCH
    db.expire_all()
    row = db.get(BidNotice, row.id)
    assert row.candidates_partial is True and 1 <= row.candidates_months < bids.LOOKBACK_MONTHS
    assert f"최근 {row.candidates_months}개월까지만 찾았어요" in user_client.get(f"/bids/{row.id}").text
    months = row.candidates_months
    bids.start_candidates(app, row.id)  # 다시 찾으면 받아 둔 조각은 두고 이어서 찾는다
    wait(app)
    db.expire_all()
    assert db.get(BidNotice, row.id).candidates_months > months


def test_quota_blocks_search(app, db, user_client):
    row = ready(app, db, Opener(AWARDS))
    bids.count_calls(db, bids.DAILY_CALL_LIMIT, date.today())
    db.commit()
    assert bids.start_candidates(app, row.id) == "quota"
    r = user_client.post(f"/bids/{row.id}/candidates", follow_redirects=True)
    assert "오늘 조회 한도에 가까워 내일 다시 찾아 주세요" in r.text
    assert app.state.g2b_opener.calls == 0


def test_search_error_is_shown(app, db, user_client):
    err = json.loads((FIX / "error_30.json").read_text(encoding="utf-8"))
    row = ready(app, db, Opener(err))
    bids.start_candidates(app, row.id)
    wait(app)
    html = user_client.get(f"/bids/{row.id}").text
    assert "등록되지 않은 키" in html


def test_post_and_status_fragment(app, db, user_client):
    gate = threading.Event()
    row = ready(app, db, Opener(AWARDS, gate=gate))
    r = user_client.post(f"/bids/{row.id}/candidates", follow_redirects=False)
    assert r.status_code == 303 and "notice=bid_cand_started" in r.headers["location"]
    frag = user_client.get(f"/bids/{row.id}/candidates/status").text
    assert "찾는 중" in frag and "hx-trigger" in frag
    r = user_client.post(f"/bids/{row.id}/candidates", follow_redirects=False)
    assert "notice=bid_cand_running" in r.headers["location"]
    gate.set()
    wait(app)
    frag = user_client.get(f"/bids/{row.id}/candidates/status").text
    assert "가나전기(주)" in frag and "hx-trigger" not in frag


def test_candidates_survive_reload(app, db, user_client):
    row = ready(app, db, Opener(AWARDS))
    bids.start_candidates(app, row.id)
    wait(app)
    html = user_client.get(f"/bids/{row.id}").text
    assert "가나전기(주)" in html and "123-45-67890" in html and "다시 찾기" in html
    assert "낙찰 2" in html


def test_second_notice_reuses_saved_awards(app, db):
    """같은 종류·검색어의 다른 공고(또는 다시 찾기)는 오늘 받아 둔 낙찰 조회를 쓴다: 조달청에 다시 나가지 않는다."""
    row = ready(app, db, Opener(AWARDS))
    bids.start_candidates(app, row.id)
    wait(app)
    first = app.state.g2b_opener.calls
    other = BidNotice(no="N2", ord="000", kind="cnstwk", title="다른 전기공사", keyword="전기", est_price=3_000_000_000)
    db.add(other)
    db.commit()
    bids.start_candidates(app, other.id)
    wait(app)
    assert app.state.g2b_opener.calls == first
    db.expire_all()
    assert [c["name"] for c in db.get(BidNotice, other.id).candidates] == ["가나전기(주)"]


def test_saved_awards_freshness():
    now = datetime(2026, 12, 10, 9, 0)
    old_span = (datetime(2026, 9, 1), datetime(2026, 9, 7, 23, 59))
    new_span = (datetime(2026, 12, 1), datetime(2026, 12, 7, 23, 59))
    assert bids._fresh({"at": "2026-12-10T01:00:00"}, new_span, now)  # 오늘 받은 것
    assert not bids._fresh({"at": "2026-12-09T23:00:00"}, new_span, now)  # 최근 조각은 하루만
    assert bids._fresh({"at": "2026-11-20T10:00:00"}, old_span, now)  # 다 정해진 조각은 30일
    assert not bids._fresh({"at": "2026-10-01T10:00:00"}, old_span, now)  # 받을 때 덜 정해졌던 조각
    assert not bids._fresh({}, old_span, now)


def test_candidate_details(app, db, user_client):
    row = ready(app, db, Opener(AWARDS))
    bids.start_candidates(app, row.id)
    wait(app)
    db.expire_all()
    c = db.get(BidNotice, row.id).candidates[0]
    assert c["ceo"] == "홍길동" and c["tel"] == "031-123-4567" and c["region"] == "경기 수원시"
    assert c["address"] == "경기도 수원시 팔달구 효원로 1"  # 최근 낙찰의 주소
    assert c["total"] == 6_000_000_000 and c["avg_rate"] == 87.92
    assert [w["date"] for w in c["recent"]] == ["2026-11-20", "2026-09-15"] and c["recent"][0]["agency"] == "△△구청"
    html = user_client.get(f"/bids/{row.id}").text
    assert '<details class="cand">' in html and "경기 수원시 · 최근 26.11.20" in html
    assert "홍길동" in html and "031-123-4567" in html and "60.0억 (2건)" in html and "87.92%" in html and "312곳 참가" in html


def test_old_candidates_without_details_still_render(app, db, user_client):
    row = ready(app, db, Opener(AWARDS))
    row.candidates = [{"name": "옛업체", "biz_no": "1112223333", "wins": 1, "last_title": "옛 전기공사", "last_date": "2026-01-01", "last_amount": 100_000_000}]
    db.commit()
    html = user_client.get(f"/bids/{row.id}").text
    assert "옛업체" in html and "옛 전기공사" in html


def test_more_than_ten_candidates_folded(app, db, user_client):
    row = ready(app, db, Opener(AWARDS))
    row.candidates = [{"name": f"업체{i}", "biz_no": f"10000000{i:02d}", "wins": 1, "last_title": "", "last_date": "", "last_amount": None} for i in range(13)]
    db.commit()
    html = user_client.get(f"/bids/{row.id}").text
    assert "나머지 3곳 더 보기" in html and html.count('form="cand-reg-') == 13 and html.count('id="cand-reg-') == 13


# ---- 파트너사 등록 ----

def _tok(html):
    return re.search(r'name="_tok" value="([^"]+)"', html).group(1)


def test_register_partner_once(app, db, user_client):
    row = ready(app, db, Opener(AWARDS))
    bids.start_candidates(app, row.id)
    wait(app)
    html = user_client.get(f"/bids/{row.id}").text
    tok = _tok(html)
    r1 = user_client.post(f"/bids/{row.id}/partner", data={"_tok": tok, "biz_no": "1234567890"}, follow_redirects=False)
    assert r1.status_code == 303 and "notice=bid_partner_created" in r1.headers["location"]
    assert r1.headers["location"].startswith(f"/bids/{row.id}")
    r2 = user_client.post(f"/bids/{row.id}/partner", data={"_tok": tok, "biz_no": "1234567890"}, follow_redirects=False)
    assert r2.status_code == 303
    after = user_client.get(f"/bids/{row.id}").text
    assert "등록됨" in after  # 등록한 뒤에는 등록 단추 대신 링크
    r3 = user_client.post(f"/bids/{row.id}/partner", data={"_tok": "another-tab", "biz_no": "1234567890"}, follow_redirects=False)  # 등록 전에 열어 둔 다른 탭
    assert "notice=bid_partner_exists" in r3.headers["location"]
    db.expire_all()
    partners = db.scalars(select(Partner)).all()
    assert len(partners) == 1
    p = partners[0]
    assert p.name == "가나전기(주)"
    assert p.contact == "031-123-4567" and "대표 홍길동" in p.memo and "경기도 수원시 팔달구 효원로 1" in p.memo
    assert "나라장터 낙찰 2건" in p.memo and "123-45-67890" in p.memo and "△△구 보안등 교체 전기공사" in p.memo and "2026-11-20" in p.memo
    assert "○○시 스마트 가로등 전기공사" in p.memo  # 어느 공고에서 찾았는지
    assert p.origin_type == "manual"


def test_register_matches_existing_alias(app, db, user_client):
    db.add(Partner(name="GANA Electric", aliases="가나전기"))
    db.commit()
    row = ready(app, db, Opener(AWARDS))
    bids.start_candidates(app, row.id)
    wait(app)
    html = user_client.get(f"/bids/{row.id}").text
    existing = db.scalar(select(Partner))
    assert f'href="/partners/{existing.id}"' in html and "등록됨" in html
    assert 'name="biz_no" value="1234567890"' not in html
    r = user_client.post(f"/bids/{row.id}/partner", data={"_tok": "old-tab", "biz_no": "1234567890"}, follow_redirects=False)
    assert "notice=bid_partner_exists" in r.headers["location"]
    db.expire_all()
    assert len(db.scalars(select(Partner)).all()) == 1


def test_register_unknown_candidate_is_rejected(app, db, user_client):
    row = ready(app, db, Opener(AWARDS))
    r = user_client.post(f"/bids/{row.id}/partner", data={"_tok": "x", "biz_no": "000"}, follow_redirects=False)
    assert r.status_code == 303 and "notice=bid_partner_gone" in r.headers["location"]
    assert db.scalars(select(Partner)).all() == []


def test_candidate_search_survives_other_writes(app, db):
    def other_write():
        with app.state.session_factory() as s2:
            from app.models import AppSetting

            s2.add(AppSetting(key=f"w{uuid.uuid4().hex}", value=1))  # 두 스레드가 함께 부를 수 있어 시각 대신 고유 값
            s2.commit()

    class Op(Opener):
        def __call__(self, url, timeout):
            if self.calls == 1:
                other_write()
            return super().__call__(url, timeout)

    row = ready(app, db, Op(AWARDS))
    bids.start_candidates(app, row.id)
    wait(app)
    db.expire_all()
    row = db.get(BidNotice, row.id)
    assert row.candidates_error == "" and [c["name"] for c in row.candidates] == ["가나전기(주)"]
