"""MCP 쓰기 스위치 (app/mcp_switch.py, 2026-12-15): 관리 › 시스템에서 소유 관리자만 켜고 끄고, 바꿀 때마다 기록하고, MCP 는 읽기만 한다."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DatabaseError

from app import mcp_server, mcp_switch
from app.config import load_settings
from app.models import AppSetting, BidNotice, BidNoticeMark, McpSwitchLog, User
from tests.conftest import make_user


@pytest.fixture
def kim(db):
    return make_user(db, "kim", name="김영업")


@pytest.fixture
def notice(db):
    n = BidNotice(no="R26SW001", title="원격 검침 시스템 구축", agency="조달청", closes_at=datetime.now() + timedelta(days=2),
                  first_seen_at=datetime.now())
    db.add(n)
    db.commit()
    return n


def _config(tmp_path, settings, owner: str = "") -> Path:
    cfg = tmp_path / "mcp-config.toml"
    body = f'data_dir = "{settings.data_dir.as_posix()}"\nsecret_key = "test"\n'
    if owner:
        body += f'mcp_switch_owner = "{owner}"\n'
    cfg.write_text(body, encoding="utf-8")
    return cfg


def _tools(tmp_path, settings, env_extra=None):
    env = {"SOLBOX_CONFIG": str(_config(tmp_path, settings)), "SOLBOX_MCP_USER": "kim", **(env_extra or {})}
    return mcp_server.make_tools(env)


def _logs(db):
    db.expire_all()
    return list(db.scalars(select(McpSwitchLog).order_by(McpSwitchLog.id)))


# ---------- 기본값·설정 ----------

def test_default_is_off(app, db, settings, admin_client):
    assert not mcp_switch.is_on(db)
    assert not mcp_switch.read_on(settings.db_path)
    page = admin_client.get("/admin/system").text
    assert "MCP 쓰기 권한" in page and "꺼짐" in page
    assert "설정 파일에 mcp_switch_owner 가 없어 아무도 켤 수 없어요" in page


def test_read_on_is_off_when_db_or_row_is_missing_or_broken(tmp_path, app, db, settings):
    assert not mcp_switch.read_on(tmp_path / "nothing.db")
    db.add(AppSetting(key=mcp_switch.KEY, value="on"))  # 모양이 틀린 값
    db.commit()
    assert not mcp_switch.read_on(settings.db_path) and not mcp_switch.is_on(db)


def test_owner_setting_is_read_from_config(tmp_path, settings):
    assert load_settings(_config(tmp_path, settings)).mcp_switch_owner == ""
    assert load_settings(_config(tmp_path, settings, owner="admin")).mcp_switch_owner == "admin"
    bad = tmp_path / "bad.toml"
    bad.write_text(f'data_dir = "{settings.data_dir.as_posix()}"\nsecret_key = "test"\nmcp_switch_owner = 3\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="mcp_switch_owner"):
        load_settings(bad)


# ---------- 화면: 누가 바꿀 수 있나 ----------

def test_nobody_can_turn_on_without_owner_setting(admin_client, db):
    r = admin_client.post("/admin/system/mcp-write", data={"on": "1", "password": "pw1234"})
    assert r.status_code == 403 and "mcp_switch_owner 계정만" in r.text
    assert not mcp_switch.is_on(db) and _logs(db) == []


def test_owner_turns_on_with_password_and_off_and_each_change_is_logged(admin_client, db, settings):
    settings.mcp_switch_owner = "admin"
    page = admin_client.get("/admin/system").text
    assert "쓰기 권한 켜기" in page and 'type="password"' in page

    r = admin_client.post("/admin/system/mcp-write", data={"on": "1", "password": "wrong-pass"})
    assert r.status_code == 400 and "비밀번호가 맞지 않아" in r.text
    assert not mcp_switch.is_on(db) and _logs(db) == []

    r = admin_client.post("/admin/system/mcp-write", data={"on": "1", "password": "pw1234"})
    assert r.status_code == 200 and "MCP 쓰기 권한을 켰어요" in r.text
    db.expire_all()
    assert mcp_switch.is_on(db) and mcp_switch.read_on(settings.db_path)
    (first,) = _logs(db)
    admin = db.scalar(select(User).where(User.username == "admin"))
    assert first.enabled is True and first.username == "admin" and first.user_id == admin.id
    assert abs((datetime.now() - first.changed_at).total_seconds()) < 60
    assert "쓰기 권한 끄기" in r.text and "admin · 켬" in r.text

    r = admin_client.post("/admin/system/mcp-write", data={"on": "1", "password": "pw1234"})  # 이미 켜짐: 기록을 늘리지 않는다
    assert "이미 그 상태예요" in r.text and len(_logs(db)) == 1

    r = admin_client.post("/admin/system/mcp-write", data={"on": "0"})  # 끄기는 비밀번호 없이 (안전한 쪽)
    assert "MCP 쓰기 권한을 껐어요" in r.text
    db.expire_all()
    assert not mcp_switch.is_on(db) and not mcp_switch.read_on(settings.db_path)
    assert [g.enabled for g in _logs(db)] == [True, False]


def test_other_admin_and_users_cannot_change(app, db, settings, user_client):
    settings.mcp_switch_owner = "admin"
    make_user(db, "boss", role="admin")
    boss = TestClient(app)
    assert boss.post("/login", data={"username": "boss", "password": "pw1234"}, follow_redirects=False).status_code == 303
    assert "이 스위치는 admin 계정만 바꿀 수 있어요" in boss.get("/admin/system").text
    r = boss.post("/admin/system/mcp-write", data={"on": "1", "password": "pw1234"})
    assert r.status_code == 403
    assert user_client.post("/admin/system/mcp-write", data={"on": "1", "password": "pw1234"}).status_code == 403
    assert not mcp_switch.is_on(db) and _logs(db) == []


def test_owner_must_be_an_active_admin(db, settings):
    settings.mcp_switch_owner = "kim"
    kim = make_user(db, "kim")  # 같은 아이디라도 관리자가 아니면 못 바꾼다
    assert not mcp_switch.can_change(kim, settings)
    kim.role = "admin"
    kim.is_active = False
    assert not mcp_switch.can_change(kim, settings)


# ---------- MCP 쪽: 읽기만 ----------

def test_mcp_follows_the_switch_and_ignores_old_env(app, db, settings, tmp_path, kim, notice):
    admin = make_user(db, "admin", role="admin")
    tools = _tools(tmp_path, settings, {"SOLBOX_MCP_WRITE": "1"})  # 예전 환경 변수는 켜지 않는다
    try:
        assert not tools.write_enabled
        assert tools.set_bid_mark(notice.id, starred=True).startswith("⚠ 쓰기 도구가 꺼져 있어요")
    finally:
        tools.close()

    mcp_switch.change(db, admin, True)
    tools = _tools(tmp_path, settings)
    try:
        assert tools.write_enabled
        assert not tools.set_bid_mark(notice.id, starred=True).startswith("⚠")  # 켜져 있으면 보통 쓰기는 된다 (권한 검사기가 막지 않는다)
        db.expire_all()
        assert db.scalar(select(BidNoticeMark)).starred
        mcp_switch.change(db, admin, False)  # 화면에서 끄면 다시 띄우지 않아도 바로 막힌다
        out = tools.set_bid_mark(notice.id, starred=False)
        assert out.startswith("⚠ 쓰기 도구가 꺼져 있어요")
        db.expire_all()
        assert db.scalar(select(BidNoticeMark)).starred
    finally:
        tools.close()


def test_mcp_session_cannot_turn_the_switch_on(app, db, settings, tmp_path, kim):
    tools = _tools(tmp_path, settings)
    try:
        # ORM: MCP 세션 표시가 있으면 flush 전에 거절
        with tools.session_factory() as s:
            s.info[mcp_switch.MCP_SESSION] = True
            s.add(AppSetting(key=mcp_switch.KEY, value={"on": True}))
            with pytest.raises(mcp_switch.SwitchRefused):
                s.flush()
            s.rollback()
        # SQL: MCP 엔진의 연결은 표시와 상관없이 SQLite 가 거절한다
        for sql in (
            "INSERT INTO app_settings (key, value) VALUES ('mcp_write', '{\"on\": true}')",
            "UPDATE app_settings SET value = '{\"on\": true}'",
            "DELETE FROM app_settings",
            "INSERT INTO mcp_switch_logs (username, enabled) VALUES ('ai', 1)",
            "DELETE FROM mcp_switch_logs",
            "DROP TABLE mcp_switch_logs",
        ):
            with tools.engine.connect() as conn:
                with pytest.raises(DatabaseError, match="not authorized"):
                    conn.exec_driver_sql(sql)
                conn.rollback()
        with tools.engine.connect() as conn:  # 읽기는 된다
            assert conn.execute(text("SELECT count(*) FROM app_settings")).scalar() >= 0
    finally:
        tools.close()
    assert not mcp_switch.is_on(db) and not mcp_switch.read_on(settings.db_path) and _logs(db) == []


def test_web_session_is_not_blocked(db):
    """막는 것은 MCP 세션뿐: 웹(관리 화면·스케줄러)은 설정 표를 그대로 쓴다."""
    db.add(AppSetting(key="something_else", value={"x": 1}))
    db.commit()
    assert db.get(AppSetting, "something_else").value == {"x": 1}


def test_no_mcp_tool_touches_the_switch():
    """도구 몸통에 스위치를 바꾸는 길이 없다 (지우는 도구도 없다)."""
    src = (Path(mcp_server.__file__).parent / "mcp_tools.py").read_text(encoding="utf-8")
    assert "mcp_switch.change" not in src and "McpSwitchLog" not in src
    assert "AppSetting(" not in src
    names = [n for n in dir(mcp_server.SolboxTools) if not n.startswith("_")]
    assert not [n for n in names if n.startswith(("delete", "remove", "set_switch", "enable"))]
