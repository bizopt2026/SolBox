"""본부 영업기회 자동 가져오기 (받는 폴더 → 스케줄러)."""
import os
from datetime import datetime, timedelta

from sqlalchemy import select

from app import dept_inbox, scheduler
from app.config import load_settings
from app.models import AIJob, AppSetting, DeptOpportunity, DeptOpportunityImport, Solution
from tests.test_dept_opps_import import make_xlsx, row


def _drop(folder, name, rows, age_s=120, headers=None):
    folder.mkdir(parents=True, exist_ok=True)
    p = make_xlsx(folder / name, rows) if headers is None else make_xlsx(folder / name, rows, headers)
    t = (datetime.now() - timedelta(seconds=age_s)).timestamp()
    os.utime(p, (t, t))
    return p


def _inbox(settings):
    return dept_inbox.inbox_dir(settings)


def test_default_inbox_and_nothing_to_do(app, settings):
    assert _inbox(settings) == settings.data_dir / "dept_inbox"
    assert dept_inbox.run(app, datetime.now()) is None  # 폴더가 없어도 조용히


def test_imports_newest_file(app, db, settings):
    db.add(Solution(name="솔루션"))
    db.commit()
    folder = _inbox(settings)
    _drop(folder, "ZPSE0001_20261203_143500.xlsx", [row("OLD")], age_s=7 * 86400)
    newest = _drop(folder, "ZPSE0001_20261210_143500.xlsx", [row("A"), row("B", amount=5)])
    _drop(folder, ".ZPSE0001_20261210_150000.xlsx", [row("X")])  # 쓰는 중 (점 이름)
    _drop(folder, "~$lock.xlsx", [row("Y")])
    (folder / "notes.txt").write_text("x", encoding="utf-8")

    imp_id = dept_inbox.run(app, datetime.now())
    assert imp_id is not None
    imp = db.get(DeptOpportunityImport, imp_id)
    assert (imp.filename, imp.total, imp.created, imp.created_by_id) == (newest.name, 2, 2, None)
    assert sorted(db.scalars(select(DeptOpportunity.code))) == ["A", "B"]  # 옛 파일은 가져오지 않았다
    assert not newest.exists()
    assert (settings.uploads_dir / "dept_opportunities" / f"{imp_id}_{newest.name}").is_file()
    assert (folder / "skipped" / "ZPSE0001_20261203_143500.xlsx").is_file()
    assert (folder / ".ZPSE0001_20261210_150000.xlsx").is_file() and (folder / "~$lock.xlsx").is_file()
    assert imp_id in dept_inbox.auto_import_ids(db)
    db.expire_all()
    assert db.get(DeptOpportunityImport, imp_id).briefing_job_id is not None  # 손으로 올린 것과 같이 브리핑
    assert db.scalar(select(AIJob).where(AIJob.id == imp.briefing_job_id)).requester_id is None

    assert dept_inbox.run(app, datetime.now()) is None  # 할 일 없음


def test_waits_for_settle(app, settings):
    folder = _inbox(settings)
    _drop(folder, "ZPSE0001_new.xlsx", [row("A")], age_s=5)
    assert dept_inbox.run(app, datetime.now()) is None
    assert dept_inbox.run(app, datetime.now() + timedelta(minutes=1)) is not None


def test_bad_file_goes_to_failed(app, db, settings):
    folder = _inbox(settings)
    _drop(folder, "wrong.xlsx", [["a", "b"]], headers=["이름", "값"])
    assert dept_inbox.run(app, datetime.now()) is None
    assert (folder / "failed" / "wrong.xlsx").is_file()
    st = dept_inbox.status(db, settings)
    assert st["error"]["file"] == "wrong.xlsx" and "영업기회 엑셀이 아니에요" in st["error"]["message"]
    assert db.scalar(select(DeptOpportunityImport.id)) is None

    _drop(folder, "ok.xlsx", [row("A")])
    assert dept_inbox.run(app, datetime.now()) is not None
    db.expire_all()
    assert dept_inbox.status(db, settings)["error"] is None  # 성공하면 오류 표시를 지운다


def test_unmovable_file_not_imported_twice(app, db, settings, monkeypatch):
    monkeypatch.setattr(dept_inbox, "_move", lambda p, dest: False)  # Windows 에서 파일이 잡혀 있음
    folder = _inbox(settings)
    _drop(folder, "a.xlsx", [row("A")])
    assert dept_inbox.run(app, datetime.now()) is not None
    assert (folder / "a.xlsx").is_file()
    assert dept_inbox.run(app, datetime.now()) is None
    assert len(list(db.scalars(select(DeptOpportunityImport)))) == 1
    assert dept_inbox.status(db, settings)["waiting"] == 0


def test_scheduler_tick_runs_inbox(app, settings):
    _drop(_inbox(settings), "a.xlsx", [row("A")])
    assert "dept_inbox" in scheduler.tick(app, datetime.now())


def test_sync_status_file(settings):
    folder = _inbox(settings)
    assert dept_inbox.read_sync_status(folder) is None
    folder.mkdir(parents=True)
    (folder / dept_inbox.STATUS_FILE).write_text("﻿2026-12-10 14:35:10|FAIL|login failed: 비밀번호", encoding="utf-8")
    st = dept_inbox.read_sync_status(folder)
    assert st == {"at": datetime(2026, 12, 10, 14, 35, 10), "ok": False, "message": "login failed: 비밀번호"}
    (folder / dept_inbox.STATUS_FILE).write_text("엉망", encoding="utf-8")
    assert dept_inbox.read_sync_status(folder) is None


def test_import_page_shows_auto_card(app, admin_client, db, settings):
    folder = _inbox(settings)
    page = admin_client.get("/dept-opportunities/import").text
    assert "자동 가져오기 (SAP)" in page and "아직 기록이 없어요" in page
    _drop(folder, "ZPSE0001_x.xlsx", [row("A")])
    dept_inbox.run(app, datetime.now())
    (folder / dept_inbox.STATUS_FILE).write_text("2026-12-10 14:35:10|OK|ZPSE0001_x.xlsx (1줄)", encoding="utf-8")
    page = admin_client.get("/dept-opportunities/import").text
    assert "성공" in page and "ZPSE0001_x.xlsx" in page and "자동(SAP)" in page


def test_config_inbox_dir(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text('data_dir = "data"\nsecret_key = "abc"\ndept_inbox_dir = "inbox"\n', encoding="utf-8")
    assert load_settings(cfg).dept_inbox_dir == tmp_path / "inbox"
    cfg.write_text('data_dir = "data"\nsecret_key = "abc"\ndept_inbox_dir = ""\n', encoding="utf-8")
    assert load_settings(cfg).dept_inbox_dir is None


def test_auto_ids_capped(app, db, settings):
    db.add(AppSetting(key=dept_inbox.AUTO_IDS_KEY, value=list(range(1000, 1000 + dept_inbox.AUTO_IDS_KEEP))))
    db.commit()
    _drop(_inbox(settings), "a.xlsx", [row("A")])
    imp_id = dept_inbox.run(app, datetime.now())
    db.expire_all()
    ids = db.get(AppSetting, dept_inbox.AUTO_IDS_KEY).value
    assert len(ids) == dept_inbox.AUTO_IDS_KEEP and ids[-1] == imp_id and 1000 not in ids
