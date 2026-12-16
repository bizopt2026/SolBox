"""MCP 쓰기 스위치 (2026-12-15): 회사 PC 의 Claude Code MCP 가 쓰기 도구를 쓸 수 있는지를 관리 › 시스템 화면에서 켜고 끈다.

- 스위치 값은 `app_settings` 의 `mcp_write` 한 줄, 바꾼 기록은 `mcp_switch_logs` 표 (언제·누가·켬/끔). 줄이 없으면 꺼짐.
- 켜기·끄기는 웹 화면에서만 한다. 관리자 중에서도 설정 파일의 `mcp_switch_owner` 아이디로 로그인한 사람만 바꿀 수 있고,
  켤 때는 비밀번호를 한 번 더 받는다. 설정 파일은 화면·MCP 로 바꿀 수 없다.
- MCP 프로세스는 스위치를 읽기만 한다: 읽기 전용 연결(`mode=ro`)로 따로 읽고, 자기 DB 연결에는 SQLite 권한 검사기를 달아
  두 표에 쓰거나 지우는 SQL 을 거절한다. ORM 세션에서도 flush 전에 한 번 더 막는다 (`MCP_SESSION` 표시가 있는 세션).
- 예전 환경 변수 `SOLBOX_MCP_WRITE` 는 더는 읽지 않는다 (켜져 있던 PC 도 화면에서 켜기 전까지 꺼짐).
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.models import AppSetting, McpSwitchLog, User

KEY = "mcp_write"
PROTECTED_TABLES = ("app_settings", "mcp_switch_logs")  # MCP 연결이 쓰지 못하는 표 (app_settings 전체: 스위치 말고도 서버 설정 값이 있다)
MCP_SESSION = "mcp_session"  # MCP 가 연 세션 표시 (db.info)
LOG_SHOWN = 20  # 화면에 보이는 최근 기록 수
REFUSED = "MCP 는 쓰기 스위치와 서버 설정을 바꿀 수 없어요. 관리 › 시스템 화면에서 바꿔 주세요."
OLD_ENV = "SOLBOX_MCP_WRITE"


class SwitchRefused(Exception):
    """MCP 세션이 스위치·설정 표를 바꾸려 했다."""


# ---------- 읽기 ----------

def is_on(db: Session) -> bool:
    row = db.get(AppSetting, KEY, populate_existing=True)
    return bool(isinstance(row.value, dict) and row.value.get("on") is True) if row else False


def read_on(db_path: Path) -> bool:
    """MCP 용: DB 를 읽기 전용으로 열어 스위치만 본다. 파일·표·줄이 없거나 읽지 못하면 꺼짐."""
    try:
        uri = f"{Path(db_path).resolve().as_uri()}?mode=ro"
        con = sqlite3.connect(uri, uri=True, timeout=5)
    except (sqlite3.Error, ValueError, OSError):
        return False
    try:
        row = con.execute("SELECT value FROM app_settings WHERE key = ?", (KEY,)).fetchone()
    except sqlite3.Error:
        return False
    finally:
        con.close()
    if not row or row[0] is None:
        return False
    import json

    try:
        value = json.loads(row[0])
    except (TypeError, ValueError):
        return False
    return isinstance(value, dict) and value.get("on") is True


def recent_logs(db: Session, limit: int = LOG_SHOWN) -> list[McpSwitchLog]:
    return list(db.scalars(select(McpSwitchLog).order_by(McpSwitchLog.id.desc()).limit(limit)))


# ---------- 바꾸기 (웹 화면만) ----------

def owner_name(settings) -> str:
    return (getattr(settings, "mcp_switch_owner", "") or "").strip()


def can_change(user: User, settings) -> bool:
    """관리자이면서 설정 파일의 mcp_switch_owner 아이디로 로그인한 사람만. 비어 있으면 아무도 바꿀 수 없다."""
    owner = owner_name(settings)
    return bool(owner) and user.role == "admin" and user.is_active and user.username == owner


def change(db: Session, user: User, on: bool, now: datetime | None = None) -> bool:
    """스위치를 바꾸고 기록을 남긴다 (한 트랜잭션). 이미 그 값이면 아무것도 하지 않고 False."""
    if is_on(db) == on:
        return False
    when = now or datetime.now()
    row = db.get(AppSetting, KEY)
    value = {"on": on, "by": user.username, "at": when.isoformat(timespec="seconds")}
    if row is None:
        db.add(AppSetting(key=KEY, value=value))
    else:
        row.value = value
    db.add(McpSwitchLog(changed_at=when, user_id=user.id, username=user.username, enabled=on))
    db.commit()
    return True


# ---------- MCP 쪽 막기 ----------

def _authorizer(action, arg1, arg2, db_name, trigger):
    if action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_DELETE, sqlite3.SQLITE_DROP_TABLE, sqlite3.SQLITE_ALTER_TABLE):
        table = arg1 if action != sqlite3.SQLITE_ALTER_TABLE else arg2
        if (table or "").lower() in PROTECTED_TABLES:
            return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_UPDATE and (arg1 or "").lower() in PROTECTED_TABLES:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def protect_engine(engine) -> None:
    """MCP 가 만든 엔진의 모든 연결에 권한 검사기를 단다: 스위치·설정·기록 표에 쓰는 SQL 은 SQLite 가 거절한다."""
    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_conn, _record):  # noqa: ANN001
        dbapi_conn.set_authorizer(_authorizer)


@event.listens_for(Session, "before_flush")
def _refuse_in_mcp(session: Session, _ctx, _instances) -> None:
    if not session.info.get(MCP_SESSION):
        return
    for obj in (*session.new, *session.dirty, *session.deleted):
        if isinstance(obj, (AppSetting, McpSwitchLog)):
            raise SwitchRefused(REFUSED)
