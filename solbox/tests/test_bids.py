"""입찰 공고 저장·조건·새 공고 규칙 (2026-12-10). 조달청에는 나가지 않고 견본 응답·가짜 opener 로만 본다."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import inspect, select

from app import bids, g2b
from app.config import Settings
from app.main import create_app
from app.models import AppSetting, BidNotice, BidNoticeMark
from tests.conftest import make_user

FIX = Path(__file__).parent / "fixtures" / "g2b"
NOW = datetime(2026, 12, 10, 2, 0)


def notice(no="R26BK00000001", ord="000", title="○○ 전기공사", est=2_000_000_000, budget=None, closes=None, **kw) -> g2b.Notice:
    return g2b.Notice(no=no, ord=ord, kind=kw.get("kind", "cnstwk"), title=title, agency="○○시", demand_agency="○○시",
                      est_price=est, budget=budget, posted_at=NOW - timedelta(days=1), closes_at=closes or NOW + timedelta(days=9),
                      opens_at=None, url="https://example.invalid/n", raw={"bidNtceNo": no})


class Opener:
    def __init__(self, body: dict):
        self.body = body
        self.urls: list[str] = []

    def __call__(self, url: str, timeout: float) -> bytes:
        self.urls.append(url)
        return json.dumps(self.body, ensure_ascii=False).encode("utf-8")


def fixture(name: str) -> dict:
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def q(url: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


def with_key(db):
    cfg = bids.get_config(db)
    cfg.key = "test-key"
    bids.save_config(db, cfg)
    db.commit()


def test_config_defaults(db):
    cfg = bids.get_config(db)
    assert cfg.keywords == ["전기", "통신"]
    assert cfg.min_eok == 10
    assert cfg.kinds == ["cnstwk", "servc", "thng"]
    assert cfg.key == ""


def test_config_roundtrip(db):
    cfg = bids.get_config(db)
    cfg.keywords = ["소방"]
    cfg.min_eok = 5
    bids.save_config(db, cfg)
    db.commit()
    again = bids.get_config(db)
    assert again.keywords == ["소방"] and again.min_eok == 5


def test_upsert_counts_new_once(db):
    assert bids.upsert(db, [notice()], NOW) == (1, 0)
    assert bids.upsert(db, [notice()], NOW + timedelta(hours=1)) == (0, 0)
    db.commit()
    assert len(db.scalars(select(BidNotice)).all()) == 1


def test_correction_updates_and_keeps_marks(db):
    user = make_user(db, "kim")
    bids.upsert(db, [notice()], NOW)
    db.commit()
    row = db.scalars(select(BidNotice)).one()
    db.add(BidNoticeMark(user_id=user.id, notice_id=row.id, starred=True, memo="같이 볼 것"))
    db.commit()
    first_seen = row.first_seen_at

    assert bids.upsert(db, [notice(ord="001", title="○○ 전기공사(정정)", est=3_000_000_000)], NOW + timedelta(days=1)) == (0, 1)
    db.commit()
    db.refresh(row)
    assert row.title == "○○ 전기공사(정정)" and row.est_price == 3_000_000_000 and row.ord == "001"
    assert row.corrected is True
    assert row.first_seen_at == first_seen
    mark = db.scalars(select(BidNoticeMark).where(BidNoticeMark.user_id == user.id, BidNoticeMark.notice_id == row.id)).one()
    assert mark.starred and mark.memo == "같이 볼 것"

    # 같거나 옛 판은 무시
    assert bids.upsert(db, [notice(ord="001", title="다른 제목")], NOW + timedelta(days=2)) == (0, 0)
    assert bids.upsert(db, [notice(ord="000", title="옛 제목")], NOW + timedelta(days=2)) == (0, 0)
    db.commit()
    db.refresh(row)
    assert row.title == "○○ 전기공사(정정)"


def test_price_rule_budget_fallback(db):
    got = bids.upsert(db, [
        notice(no="A", est=None, budget=900_000_000),  # 배정예산 9억: 뺀다
        notice(no="B", est=None, budget=None),  # 둘 다 없음: 넣는다
        notice(no="C", est=1_000_000_000),  # 정확히 10억: 넣는다
        notice(no="D", est=999_999_999, budget=5_000_000_000),  # 추정가격이 있으면 그것으로 본다
    ], NOW)
    db.commit()
    assert got == (2, 0)
    assert sorted(db.scalars(select(BidNotice.no)).all()) == ["B", "C"]


def test_keyword_must_be_in_title(db):
    got = bids.upsert(db, [notice(no="A", title="○○ 도로 포장공사"), notice(no="B", title="○○ 통신망 공사")], NOW)
    db.commit()
    assert got == (1, 0)
    row = db.scalars(select(BidNotice)).one()
    assert row.no == "B" and row.keyword == "통신"


def test_refresh_saves_fixture_notices(db):
    with_key(db)
    cfg = bids.get_config(db)
    cfg.kinds = ["cnstwk"]
    bids.save_config(db, cfg)
    db.commit()
    opener = Opener(fixture("bids_ok.json"))
    result = bids.refresh(db, NOW, opener=opener)
    db.commit()
    assert result.new == 2 and result.corrected == 0
    assert len(opener.urls) == 2  # 공사 × (전기, 통신)
    assert db.get(AppSetting, bids.LAST_SUCCESS_KEY).value == NOW.isoformat()
    assert bids.calls_today(db, NOW.date()) == 2


@pytest.mark.parametrize("last, expected", [
    (None, datetime(2026, 12, 4, 0, 0)),  # 달력 7일 (조달청 02 판 한도)
    (NOW - timedelta(days=2), NOW - timedelta(days=2)),
    (NOW - timedelta(days=30), datetime(2026, 12, 4, 0, 0)),
])
def test_refresh_window(db, last, expected):
    with_key(db)
    if last is not None:
        db.add(AppSetting(key=bids.LAST_SUCCESS_KEY, value=last.isoformat()))
        db.commit()
    opener = Opener(fixture("bids_empty.json"))
    bids.refresh(db, NOW, opener=opener)
    assert opener.urls
    for url in opener.urls:
        assert q(url)["inqryBgnDt"] == expected.strftime("%Y%m%d%H%M")
        assert q(url)["inqryEndDt"] == NOW.strftime("%Y%m%d%H%M")


def test_refresh_error_keeps_last_success(db):
    with_key(db)
    before = (NOW - timedelta(days=1)).isoformat()
    db.add(AppSetting(key=bids.LAST_SUCCESS_KEY, value=before))
    db.commit()
    with pytest.raises(g2b.G2BError) as e:
        bids.refresh(db, NOW, opener=Opener(fixture("error_30.json")))
    assert e.value.permanent
    db.rollback()
    assert db.get(AppSetting, bids.LAST_SUCCESS_KEY).value == before


def test_refresh_without_key_is_permanent_error(db):
    with pytest.raises(g2b.G2BError) as e:
        bids.refresh(db, NOW, opener=Opener(fixture("bids_empty.json")))
    assert e.value.permanent


def test_new_count_per_user(db):
    a, b = make_user(db, "a"), make_user(db, "b")
    bids.upsert(db, [notice(no=f"N{i}") for i in range(3)], NOW)
    db.commit()
    assert bids.new_count(db, a) == 3
    bids.mark_seen(db, a, NOW + timedelta(minutes=1))
    db.commit()
    assert bids.new_count(db, a) == 0
    bids.upsert(db, [notice(no="N9")], NOW + timedelta(minutes=2))
    db.commit()
    assert bids.new_count(db, a) == 1
    assert bids.new_count(db, b) == 4


def test_purge_keeps_marked(db):
    user = make_user(db, "kim")
    bids.upsert(db, [
        notice(no="OLD1", closes=NOW - timedelta(days=91)),
        notice(no="OLD2", closes=NOW - timedelta(days=91)),
        notice(no="OLD3", closes=NOW - timedelta(days=91)),
        notice(no="RECENT", closes=NOW - timedelta(days=89)),
    ], NOW - timedelta(days=100))
    db.commit()
    rows = {r.no: r for r in db.scalars(select(BidNotice))}
    db.add(BidNoticeMark(user_id=user.id, notice_id=rows["OLD1"].id, starred=True))
    db.add(BidNoticeMark(user_id=user.id, notice_id=rows["OLD3"].id, starred=False, memo="메모"))
    db.commit()
    assert bids.purge(db, NOW) == 1
    db.commit()
    assert sorted(db.scalars(select(BidNotice.no)).all()) == ["OLD1", "OLD3", "RECENT"]


def test_purge_drops_empty_marks(db):
    user = make_user(db, "kim")
    bids.upsert(db, [notice(no="OLD", closes=NOW - timedelta(days=91))], NOW - timedelta(days=100))
    db.commit()
    row = db.scalars(select(BidNotice)).one()
    db.add(BidNoticeMark(user_id=user.id, notice_id=row.id, starred=False, memo=""))  # 별표를 껐고 메모도 비움
    db.commit()
    assert bids.purge(db, NOW) == 1
    db.commit()
    assert db.scalars(select(BidNoticeMark)).all() == []


def test_calls_reset_daily(db):
    today = date(2026, 12, 10)
    assert bids.calls_today(db, today) == 0
    assert bids.count_calls(db, 3, today) == 3
    assert bids.count_calls(db, 2, today) == 5
    db.commit()
    assert bids.calls_today(db, today) == 5
    assert bids.calls_today(db, today + timedelta(days=1)) == 0
    assert bids.count_calls(db, 1, today + timedelta(days=1)) == 1


def test_new_tables_created_on_old_db(tmp_path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    settings = Settings(data_dir=data_dir, secret_key="test", ai_worker_enabled=False, scheduler_enabled=False)
    con = sqlite3.connect(settings.db_path)
    con.execute("CREATE TABLE app_settings (key VARCHAR PRIMARY KEY, value JSON)")
    con.commit()
    con.close()
    app = create_app(settings)
    try:
        names = set(inspect(app.state.engine).get_table_names())
        assert {"bid_notices", "bid_notice_marks", "bid_seen"} <= names
    finally:
        app.state.engine.dispose()


# ---- 최종 검토 고침 (2026-12-10): 조달청을 기다리는 동안 DB 쓰기 잠금을 쥐지 않는다 ----

import threading as _threading  # noqa: E402


class _SlowOpener:
    """두 번째 호출에서 `other()` 를 부른 뒤 돌려준다 (조달청을 기다리는 사이 다른 화면이 저장하는 상황)."""

    def __init__(self, body, other):
        self.body, self.other, self.calls = body, other, 0

    def __call__(self, url, timeout):
        self.calls += 1
        if self.calls == 2:
            self.other()
        return json.dumps(self.body, ensure_ascii=False).encode("utf-8")


def test_refresh_does_not_block_other_writers(app, db):
    with_key(db)
    done = {}

    def other():
        t0 = datetime.now()
        with app.state.session_factory() as s2:  # 다른 요청의 쓰기
            s2.add(AppSetting(key="other_write", value=1))
            s2.commit()
        done["s"] = (datetime.now() - t0).total_seconds()

    opener = _SlowOpener(fixture("bids_ok.json"), other)
    result = bids.refresh(db, NOW, opener=opener)
    db.commit()
    assert done["s"] < 2
    assert result.new == 2 and bids.calls_today(db, NOW.date()) == opener.calls


def test_refresh_error_midway_keeps_partial_and_counts_calls(db):
    with_key(db)
    good = json.dumps(fixture("bids_ok.json"), ensure_ascii=False).encode("utf-8")
    bad = json.dumps(fixture("error_22.json")).encode("utf-8")
    seq = iter([good, bad])
    with pytest.raises(g2b.G2BError):
        bids.refresh(db, NOW, opener=lambda url, timeout: next(seq))
    db.commit()
    assert bids.calls_today(db, NOW.date()) == 2
    assert db.get(AppSetting, bids.LAST_SUCCESS_KEY) is None
    assert db.scalars(select(BidNotice)).all()  # 받은 만큼은 남는다 (다음 조회가 같은 기간을 다시 묻는다)


def test_call_count_is_an_increment_not_a_stale_overwrite(app, db):
    today = NOW.date()
    bids.count_calls(db, 5, today)
    db.commit()
    assert bids.calls_today(db, today) == 5  # 이 세션이 값을 읽어 둔다
    with app.state.session_factory() as s2:
        bids.count_calls(s2, 7, today)
        s2.commit()
    bids.count_calls(db, 1, today)
    db.commit()
    with app.state.session_factory() as s3:
        assert bids.calls_today(s3, today) == 13


def test_encoding_key_is_decoded_when_saved(admin_client, db):
    admin_client.post("/admin/bids", data={"key": "ab%2Bcd%3D%3D", "keywords": "전기", "min_eok": "10", "kinds": ["cnstwk"]})
    db.expire_all()
    assert bids.get_config(db).key == "ab+cd=="
