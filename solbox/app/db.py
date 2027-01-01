"""SQLAlchemy 엔진, 세션, 의존성."""
from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from fastapi import Request
from sqlalchemy import Engine, create_engine, event, inspect
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    pass


def make_engine(db_path: Path) -> Engine:
    engine = create_engine(
        f"sqlite:///{db_path}", connect_args={"check_same_thread": False}
    )

    @event.listens_for(engine, "connect")
    def _set_pragmas(dbapi_conn, _record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.close()

    return engine


SQLITE_INT_MAX = 2**63 - 1


class AppSession(Session):
    """번호가 SQLite 정수 범위를 넘으면 (주소에 19자리 숫자가 온 경우 등) 질의 없이 "없음"으로 답한다 (OverflowError 로 500 이 되지 않게)."""

    def get(self, entity, ident, *args, **kwargs):
        if isinstance(ident, int) and not -SQLITE_INT_MAX - 1 <= ident <= SQLITE_INT_MAX:
            return None
        # 번호로 여는 읽기는 리서치 자료도 연다 (목록·건수에서만 뺀다, app/candidates.py)
        kwargs["execution_options"] = {**(kwargs.get("execution_options") or {}), "with_candidates": True}
        return super().get(entity, ident, *args, **kwargs)


def make_session_factory(engine: Engine, info: dict | None = None) -> sessionmaker[Session]:
    """`info` 는 모든 세션이 지니는 값 (우리 회사 이름의 표기 `our_names`)."""
    return sessionmaker(bind=engine, class_=AppSession, expire_on_commit=False, info=info or {})


def get_db(request: Request) -> Iterator[Session]:
    session = request.app.state.session_factory()
    from app.ai import gate

    session.info["ai_off"] = gate.ai_is_off(request)  # 꺼진 서버에서는 AI 작업 줄을 넣지 못한다 (app/ai/gate.py)
    try:
        yield session
    finally:
        _keep_user_loaded(request, session)
        session.close()


def _keep_user_loaded(request: Request, session: Session) -> None:
    """요청이 `db.rollback()` 한 뒤(저장 실패·잠금)에는 로그인한 사용자 줄의 값이 모두 낡은 것으로 표시된다. 세션이 닫힌 뒤 오류 화면(503·409 …)이 사용자 이름을 읽으면
    `DetachedInstanceError` 로 500 이 되므로, 닫기 전에 한 번 다시 읽어 둔다 (읽기는 쓰기 잠금에 막히지 않는다. 못 읽어도 요청은 그대로 끝낸다).
    저장하다 오류가 나면 세션은 되돌리기 전까지 아무것도 읽지 못한다: 그때는 먼저 되돌린다 (그 사이 지워진 기록을 저장한 때, 2027-01-01)."""
    user = getattr(request.state, "user", None)
    try:
        if not session.is_active:
            session.rollback()
        if user is not None and user in session and inspect(user).expired_attributes:
            with session.no_autoflush:  # 롤백 뒤 세션에 남은 새 줄이 이 읽기에서 INSERT 되지 않게 (잠금에 막히지도 않게)
                session.refresh(user)
    except Exception:  # noqa: BLE001  (오류 화면을 그리는 일이 우선이다)
        pass
