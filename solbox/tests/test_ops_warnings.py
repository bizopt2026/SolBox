"""운영 경고 줄과 입찰 공고 받지 못한 기간 (2026-12-15 종합 검토 5·6번)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from app import backup, bids, ops_warnings, scheduler
from app.models import AppSetting
from app.research import Schedule, set_schedule
from app.scheduler import tick

FIX = Path(__file__).parent / "fixtures" / "g2b"


class Opener:
    def __init__(self, name: str):
        self.body = (FIX / name).read_bytes()

    def __call__(self, url: str, timeout: float) -> bytes:
        return self.body


def with_key(db):
    cfg = bids.get_config(db)
    cfg.key = "test-key"
    bids.save_config(db, cfg)
    db.commit()


def put(db, key, value):
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value
    db.commit()


def auto_on(app):
    app.state.settings.scheduler_enabled = True  # 시험 서버는 자동 작업이 꺼져 있다: 화면 그리기만 켠 것처럼 본다 (스레드는 시작하지 않는다)


def codes(app, db, now):
    return [w.code for w in ops_warnings.collect(db, app.state.settings, now)]


# ---- 백업 ----

def test_no_warnings_when_scheduler_off(app, db):
    assert ops_warnings.collect(db, app.state.settings, datetime.now()) == []


def test_backup_missing_or_older_than_36_hours(app, db):
    auto_on(app)
    now = datetime.now()
    assert codes(app, db, now) == ["backup"]
    backup.run_backup(app.state.settings, now=now - timedelta(hours=35))
    assert codes(app, db, now) == []
    w = ops_warnings.collect(db, app.state.settings, now + timedelta(hours=2))
    assert [x.code for x in w] == ["backup"] and "37시간 전" in w[0].text


def test_ago_switches_to_days():
    t = datetime(2026, 12, 15, 9, 0)
    assert ops_warnings.ago(t - timedelta(hours=47), t) == "47시간"
    assert ops_warnings.ago(t - timedelta(hours=72), t) == "3일"


# ---- 일일 작업 실패 ----

def test_daily_failure_is_recorded_and_cleared(app, db, monkeypatch):
    state = {"fail": True}

    def _backup_job(app):
        if state["fail"]:
            raise RuntimeError("boom")

    monkeypatch.setattr(scheduler, "DAILY_JOBS", [_backup_job])
    set_schedule(db, Schedule(False, 0, 6, 0))
    t0 = datetime(2026, 11, 18, 2, 0)
    assert tick(app, t0) == ["daily"]
    db.expire_all()
    assert db.get(AppSetting, ops_warnings.DAILY_ERROR_KEY).value == {"at": t0.isoformat(), "jobs": ["_backup_job"]}
    auto_on(app)
    w = [x for x in ops_warnings.collect(db, app.state.settings, t0) if x.code == "daily"]
    assert w and "백업" in w[0].text
    state["fail"] = False
    assert tick(app, t0 + timedelta(hours=1)) == ["daily"]
    db.expire_all()
    assert db.get(AppSetting, ops_warnings.DAILY_ERROR_KEY) is None
    assert "daily" not in codes(app, db, t0 + timedelta(hours=1))


# ---- 조달청 입찰 공고 ----

def test_bids_warning_after_24_hours_without_success(app, db):
    auto_on(app)
    backup.run_backup(app.state.settings)
    now = datetime.now()
    assert codes(app, db, now) == []  # 인증키 없음: 경고하지 않는다
    with_key(db)
    assert codes(app, db, now) == []  # 아직 처음 받기 전
    put(db, bids.LAST_SUCCESS_KEY, (now - timedelta(hours=23)).isoformat())
    assert codes(app, db, now) == []
    put(db, bids.LAST_SUCCESS_KEY, (now - timedelta(hours=30)).isoformat())
    put(db, bids.LAST_ERROR_KEY, {"at": now.isoformat(), "message": "조달청 서버가 응답하지 않아요.", "permanent": False, "key_tail": ""})
    w = ops_warnings.collect(db, app.state.settings, now)
    assert [x.code for x in w] == ["bids"]
    assert "30시간째" in w[0].text and "응답하지 않아요" in w[0].text and w[0].href == "/admin/bids"


def test_bids_warning_when_never_succeeded_but_failed(app, db):
    auto_on(app)
    backup.run_backup(app.state.settings)
    with_key(db)
    now = datetime.now()
    put(db, bids.LAST_ERROR_KEY, {"at": now.isoformat(), "message": "인증키가 맞지 않아요.", "permanent": True, "key_tail": ""})
    w = ops_warnings.collect(db, app.state.settings, now)
    assert [x.code for x in w] == ["bids"] and "아직 받지 못했어요" in w[0].text


# ---- 화면 ----

def test_bar_on_admin_home_and_system_only(app, db, admin_client, user_client):
    auto_on(app)
    home = admin_client.get("/").text
    assert "ops-bar" in home and "운영 확인 1개" in home and "백업이 아직 없어요" in home
    assert "ops-bar" in admin_client.get("/admin/system").text
    assert "ops-bar" not in admin_client.get("/customers").text
    assert "ops-bar" not in user_client.get("/").text  # 관리자만
    backup.run_backup(app.state.settings)
    assert "ops-bar" not in admin_client.get("/").text


# ---- 받지 못한 기간 (6번) ----

NOW = datetime(2026, 12, 15, 2, 0)


def test_gap_is_recorded_when_server_was_off_over_7_days(db):
    with_key(db)
    last = NOW - timedelta(days=12)
    put(db, bids.LAST_SUCCESS_KEY, last.isoformat())
    pending = bids.gaps(db, NOW)
    assert pending == [{"start": last, "end": datetime(2026, 12, 9, 0, 0), "pending": True}]
    bids.refresh(db, NOW, opener=Opener("bids_empty.json"))
    db.commit()
    assert bids.gaps(db, NOW) == [{"start": last, "end": datetime(2026, 12, 9, 0, 0), "pending": False}]
    bids.refresh(db, NOW + timedelta(days=1), opener=Opener("bids_empty.json"))  # 다음 날 받기는 새 기간을 만들지 않는다
    db.commit()
    assert len(bids.gaps(db, NOW + timedelta(days=1))) == 1
    assert [g for g in bids.gaps(db, NOW + timedelta(days=91)) if not g["pending"]] == []  # 적어 둔 기간은 공고 보관 기간이 지나면 보이지 않는다


def test_no_gap_within_7_days(db):
    with_key(db)
    put(db, bids.LAST_SUCCESS_KEY, (NOW - timedelta(days=5)).isoformat())
    bids.refresh(db, NOW, opener=Opener("bids_empty.json"))
    db.commit()
    assert bids.gaps(db, NOW) == []
    assert db.get(AppSetting, bids.GAPS_KEY) is None


def test_gap_keeps_last_five(db):
    with_key(db)
    now = NOW
    for _ in range(7):
        put(db, bids.LAST_SUCCESS_KEY, (now - timedelta(days=10)).isoformat())
        bids.refresh(db, now, opener=Opener("bids_empty.json"))
        db.commit()
        now += timedelta(days=1)
    assert len(json.loads(json.dumps(db.get(AppSetting, bids.GAPS_KEY).value))) == bids.GAPS_KEEP


def test_gap_shown_above_bid_list(user_client, db):
    with_key(db)
    last = datetime.now() - timedelta(days=12)
    put(db, bids.LAST_SUCCESS_KEY, last.isoformat())
    html = user_client.get("/bids").text
    assert "bid-gap" in html and f"{last.month}월 {last.day}일 ~" in html and "나라장터에서 직접 확인" in html
