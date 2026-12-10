"""AI 대화 넓히기 1: 대화 칸(target_item·origin_item·sources)과 웹 조사 설정."""
import sqlite3

from app import migrate
from app.db import make_engine
from app.models import AIMessage, AIThread, Base

NEW_COLUMNS = {"ai_threads.target_item", "ai_threads.origin_item", "ai_messages.sources"}


def _old_db(db_path):
    """새 모양으로 만든 뒤 대화 두 표를 새 칸 없이 다시 만들고 줄을 넣는다."""
    engine = make_engine(db_path)
    Base.metadata.create_all(engine)
    engine.dispose()
    con = sqlite3.connect(db_path)
    con.execute("DROP TABLE ai_messages")
    con.execute("DROP TABLE ai_threads")
    con.execute("""CREATE TABLE ai_threads (
        id INTEGER NOT NULL, target_type VARCHAR NOT NULL, target_id INTEGER NOT NULL, title VARCHAR NOT NULL,
        origin_type VARCHAR NOT NULL, origin_id INTEGER, active_job_id INTEGER,
        created_by_id INTEGER, updated_by_id INTEGER,
        created_at DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL,
        updated_at DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL,
        PRIMARY KEY (id))""")
    con.execute("""CREATE TABLE ai_messages (
        id INTEGER NOT NULL, thread_id INTEGER NOT NULL, role VARCHAR NOT NULL, content TEXT NOT NULL,
        user_id INTEGER, suggestions JSON NOT NULL,
        created_at DATETIME DEFAULT (CURRENT_TIMESTAMP) NOT NULL,
        PRIMARY KEY (id))""")
    con.execute("INSERT INTO ai_threads (id, target_type, target_id, title, origin_type) VALUES (1, 'solution', 1, '옛 대화', '')")
    con.execute("INSERT INTO ai_messages (id, thread_id, role, content, suggestions) VALUES (1, 1, 'user', '안녕', '[]')")
    con.commit()
    con.close()


def test_new_columns_added_to_old_db(tmp_path):
    db_path = tmp_path / "app.db"
    _old_db(db_path)
    engine = make_engine(db_path)
    added = migrate.add_missing_columns(engine, db_path)
    assert NEW_COLUMNS <= set(added)
    from sqlalchemy.orm import Session
    with Session(engine) as db:
        thread = db.get(AIThread, 1)
        msg = db.get(AIMessage, 1)
        assert (thread.target_item, thread.origin_item) == ("", "")
        assert msg.sources == []
    engine.dispose()


def test_settings_cowork_web_defaults(settings):
    assert settings.cowork_web_timeout_s == 600
    assert settings.cowork_web_work_dir == settings.data_dir / "cowork_web_work"
