"""본부 영업기회 엑셀 자동 가져오기 (매주 목요일 14:30, `app/dept_opp_auto.py`)."""
import os
from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app import dept_opp_auto
from app.dept_opp_auto import latest_slot
from app.models import AIJob, DeptOpportunity, DeptOpportunityImport, Solution
from app.scheduler import tick
from tests.test_dept_opps_import import make_xlsx, row

THU = datetime(2026, 12, 10, 14, 30)  # 목요일


def put_file(folder, name, rows, mtime: datetime):
    p = make_xlsx(folder / name, rows)
    os.utime(p, (mtime.timestamp(), mtime.timestamp()))
    return p


@pytest.fixture
def folder(tmp_path):
    f = tmp_path / "sap"
    f.mkdir()
    return f


@pytest.fixture
def auto_app(app, folder):
    app.state.settings = replace(app.state.settings, dept_opp_import_dir=folder)
    return app


def imports(db):
    db.expire_all()
    return list(db.scalars(select(DeptOpportunityImport).order_by(DeptOpportunityImport.id)))


def test_latest_slot_is_thursday_1430():
    assert latest_slot(THU) == THU
    assert latest_slot(THU - timedelta(minutes=1)) == THU - timedelta(days=7)
    assert latest_slot(datetime(2026, 12, 14, 9, 0)) == THU  # 다음 월요일


def test_off_without_folder(app, db, folder):
    put_file(folder, "a.xlsx", [row("C1")], THU - timedelta(hours=1))
    assert tick(app, THU) == []
    assert imports(db) == []


def test_imports_newest_file_once_per_week(auto_app, db, folder):
    put_file(folder, "old.xlsx", [row("C0")], THU - timedelta(days=1))
    put_file(folder, "new.xlsx", [row("C1"), row("C2")], THU - timedelta(hours=1))
    (folder / "~$new.xlsx").write_bytes(b"lock")  # 엑셀이 여는 동안 만드는 파일은 보지 않는다
    assert tick(auto_app, THU - timedelta(minutes=1)) == []  # 예정 시각 전
    assert tick(auto_app, THU) == ["dept_import"]
    [imp] = imports(db)
    assert imp.filename == "new.xlsx" and imp.created == 2 and imp.created_by_id is None
    assert {d.code for d in db.scalars(select(DeptOpportunity))} == {"C1", "C2"}
    assert (auto_app.state.settings.uploads_dir / "dept_opportunities" / f"{imp.id}_new.xlsx").is_file()
    assert (folder / "new.xlsx").is_file()  # 원본은 그대로
    assert dept_opp_auto.auto_import_ids(db) == {imp.id}
    # 같은 주에는 새 파일이 생겨도 다시 하지 않는다 (다음 주 목요일 14:30 에)
    put_file(folder, "newer.xlsx", [row("C3")], THU + timedelta(hours=1))
    assert tick(auto_app, THU + timedelta(hours=2)) == []
    assert tick(auto_app, THU + timedelta(days=7)) == ["dept_import"]
    assert [i.filename for i in imports(db)] == ["new.xlsx", "newer.xlsx"]


def test_waits_for_file_dropped_after_slot(auto_app, db, folder):
    assert tick(auto_app, THU) == []
    assert dept_opp_auto.status(db)["kind"] == "waiting"
    put_file(folder, "late.xlsx", [row("C1")], THU + timedelta(hours=2))
    assert tick(auto_app, THU + timedelta(hours=2)) == []  # 방금 생긴 파일은 아직 쓰는 중일 수 있다
    assert tick(auto_app, THU + timedelta(hours=2, minutes=2)) == ["dept_import"]
    assert dept_opp_auto.status(db)["kind"] == "done"


def test_skips_file_already_imported_by_hand(auto_app, db, folder):
    from app.dept_opps import apply_import, parse_workbook

    p = put_file(folder, "a.xlsx", [row("C1")], THU - timedelta(days=1))
    apply_import(db, parse_workbook(p), filename="a.xlsx", user_id=None, now=THU - timedelta(hours=3))
    db.commit()
    assert tick(auto_app, THU) == []
    assert len(imports(db)) == 1


def test_bad_file_is_reported_and_not_retried(auto_app, db, folder):
    put_file(folder, "drm.xlsx", [], THU - timedelta(hours=1))
    (folder / "drm.xlsx").write_bytes(b"not a zip")
    os.utime(folder / "drm.xlsx", ((THU - timedelta(hours=1)).timestamp(),) * 2)
    assert tick(auto_app, THU) == []
    st = dept_opp_auto.status(db)
    assert st["kind"] == "error" and st["file"] == "drm.xlsx" and "문서보안" in st["message"]
    assert tick(auto_app, THU + timedelta(minutes=1)) == []
    assert imports(db) == []
    put_file(folder, "fixed.xlsx", [row("C1")], THU + timedelta(minutes=5))  # 고친 파일을 두면 그 주에 가져온다
    assert tick(auto_app, THU + timedelta(minutes=10)) == ["dept_import"]


def test_missing_folder_is_reported(auto_app, db, folder):
    folder.rmdir()
    assert tick(auto_app, THU) == []
    assert dept_opp_auto.status(db)["kind"] == "no_folder"


def test_briefing_job_when_ai_on(auto_app, db, folder, monkeypatch):
    from app.ai import gate

    monkeypatch.setattr(gate, "ai_is_off", lambda source: False)
    db.add(Solution(name="솔루션"))
    db.commit()
    put_file(folder, "a.xlsx", [row("C1")], THU - timedelta(hours=1))
    assert tick(auto_app, THU) == ["dept_import"]
    [imp] = imports(db)
    job = db.get(AIJob, imp.briefing_job_id)
    assert job is not None and job.kind == "dept_opp_briefing" and job.requester_id is None


def test_no_briefing_when_ai_off(auto_app, db, folder, monkeypatch):
    from app.ai import gate

    monkeypatch.setattr(gate, "ai_is_off", lambda source: True)
    db.add(Solution(name="솔루션"))
    db.commit()
    put_file(folder, "a.xlsx", [row("C1")], THU - timedelta(hours=1))
    assert tick(auto_app, THU) == ["dept_import"]
    assert imports(db)[0].briefing_job_id is None
    assert db.scalar(select(AIJob.id)) is None


def test_import_page_shows_auto_status(auto_app, admin_client, db, folder):
    r = admin_client.get("/dept-opportunities/import")
    assert "자동 가져오기" in r.text and str(folder) in r.text and "매주 목요일 14:30" in r.text
    put_file(folder, "a.xlsx", [row("C1")], THU - timedelta(hours=1))
    tick(auto_app, THU)
    r = admin_client.get("/dept-opportunities/import")
    assert "마지막 자동 가져오기" in r.text and "<td class=\"col-sec\">자동</td>" in r.text


def test_import_page_when_off(admin_client):
    r = admin_client.get("/dept-opportunities/import")
    assert "꺼져 있어요" in r.text and "dept_opp_import_dir" in r.text


def test_config_reads_folder(tmp_path):
    from app.config import load_settings

    cfg = tmp_path / "config.toml"
    cfg.write_text('data_dir = "data"\nsecret_key = "x' + 'y' * 20 + '"\ndept_opp_import_dir = "sap"\n', encoding="utf-8")
    assert load_settings(cfg).dept_opp_import_dir == tmp_path.resolve() / "sap"
    cfg.write_text('data_dir = "data"\nsecret_key = "x' + 'y' * 20 + '"\ndept_opp_import_dir = ""\n', encoding="utf-8")
    assert load_settings(cfg).dept_opp_import_dir is None
