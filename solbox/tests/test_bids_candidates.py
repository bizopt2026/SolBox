"""입찰 공고의 파트너 후보 찾기와 파트너사 등록 (2026-12-10). 조달청에는 나가지 않는다."""
from __future__ import annotations

import json
import re
import threading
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

    @property
    def award_calls(self) -> int:
        return sum("ScsbidInfoService" in u for u in self.urls)

    def __call__(self, url, timeout):
        self.calls += 1
        self.urls.append(url)
        if self.gate is not None:
            self.gate.wait(5)
        body = self.first[self.calls - 1] if self.calls <= len(self.first) else self.rest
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
    body["totalCount"] = 1500  # 조각마다 15쪽
    row = ready(app, db, Opener(rest=big))
    assert bids.start_candidates(app, row.id) == "started"
    wait(app)
    assert app.state.g2b_opener.award_calls == bids.MAX_CALLS_PER_SEARCH
    db.expire_all()
    row = db.get(BidNotice, row.id)
    assert row.candidates_partial is True and 1 <= row.candidates_months < bids.LOOKBACK_MONTHS
    assert f"최근 {row.candidates_months}개월까지만 찾았어요" in user_client.get(f"/bids/{row.id}").text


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
    assert "이미 등록됨" in after  # 등록한 뒤에는 등록 단추 대신 링크
    r3 = user_client.post(f"/bids/{row.id}/partner", data={"_tok": "another-tab", "biz_no": "1234567890"}, follow_redirects=False)  # 등록 전에 열어 둔 다른 탭
    assert "notice=bid_partner_exists" in r3.headers["location"]
    db.expire_all()
    partners = db.scalars(select(Partner)).all()
    assert len(partners) == 1
    p = partners[0]
    assert p.name == "가나전기(주)"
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
    assert f'href="/partners/{existing.id}"' in html and "이미 등록됨" in html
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

            s2.add(AppSetting(key=f"w{datetime.now().timestamp()}", value=1))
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
