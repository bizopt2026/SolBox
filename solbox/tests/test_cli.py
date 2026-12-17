import pytest

from app import cli
from app.models import User


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    path = tmp_path / "config.toml"
    path.write_text('data_dir = "data"\nsecret_key = "k"\n', encoding="utf-8")
    monkeypatch.setenv("SOLBOX_CONFIG", str(path))
    return path


def _users(settings_path):
    from app.config import load_settings
    from app.db import make_engine, make_session_factory
    engine = make_engine(load_settings(settings_path).db_path)
    try:
        with make_session_factory(engine)() as db:
            return [u.username for u in db.query(User)]
    finally:
        engine.dispose()


def test_create_admin_prompts_for_password_when_omitted(cfg, monkeypatch):
    answers = iter(["비밀번호12345", "비밀번호12345"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(answers))
    cli.main(["create-admin", "--username", "boss", "--name", "관리자"])
    assert _users(cfg) == ["boss"]


def test_create_admin_prompt_mismatch_exits(cfg, monkeypatch):
    answers = iter(["a1", "b2"])
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": next(answers))
    with pytest.raises(SystemExit) as e:
        cli.main(["create-admin", "--username", "boss", "--name", "관리자"])
    assert "일치" in str(e.value)
    assert not (cfg.parent / "data" / "app.db").exists()  # 계정도 DB도 만들지 않았다


def test_cli_adds_missing_columns_to_an_older_database(cfg, monkeypatch):
    import sqlite3

    data = cfg.parent / "data"
    data.mkdir()
    conn = sqlite3.connect(data / "app.db")
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT, name TEXT, password_hash TEXT, role TEXT)")
    conn.commit()
    conn.close()
    seen = []
    from app import migrate

    real = migrate.add_missing_columns
    monkeypatch.setattr(migrate, "add_missing_columns", lambda *a, **k: seen.append(1) or real(*a, **k))
    cli.main(["create-admin", "--username", "boss", "--name", "관리자", "--password", "pw123456"])
    cli.main(["rebuild-knowledge"])
    assert len(seen) == 2
    assert _users(cfg) == ["boss"]


# ---------- 명함 확인·질문 리서치 (2026-12-16 MCP 서버를 없애며 옮겨 온 명령) ----------

def _admin(cfg, monkeypatch):
    cli.main(["create-admin", "--username", "boss", "--name", "관리자", "--password", "pw123456"])


def _db(cfg):
    from app.config import load_settings
    from app.db import make_engine, make_session_factory
    engine = make_engine(load_settings(cfg).db_path)
    return engine, make_session_factory(engine)


def test_contact_find_prints_masked_result(cfg, monkeypatch, capsys):
    from app.models import Contact, Customer
    _admin(cfg, monkeypatch)
    engine, factory = _db(cfg)
    try:
        with factory() as db:
            kt = Customer(name="KT")
            db.add(kt)
            db.flush()
            db.add(Contact(name="홍길동", phone="010-1234-5678", email="hong.gd@kt.com", customer_id=kt.id))
            db.commit()
    finally:
        engine.dispose()
    capsys.readouterr()
    cli.main(["contact-find", "--user", "boss", "--phone", "+82 10 1234 5678"])
    out = capsys.readouterr().out
    assert out.startswith("솔박스에 등록된 사람이에요: 홍길동 (고객 KT)")
    assert "010-****-5678" in out and "1234-5678" not in out and "hong.gd" not in out
    cli.main(["contact-history", "--user", "boss", "고객", "1"])
    assert "활동 기록 0건" in capsys.readouterr().out
    with pytest.raises(SystemExit, match="이름·회사·전화·이메일"):
        cli.main(["contact-find", "--user", "boss"])
    with pytest.raises(SystemExit, match="없는 아이디"):
        cli.main(["contact-find", "--user", "nobody", "--name", "홍길동"])


def test_card_pending_and_done(cfg, monkeypatch, capsys):
    from datetime import datetime
    from app.models import PendingCard
    _admin(cfg, monkeypatch)
    engine, factory = _db(cfg)
    try:
        with factory() as db:
            card = PendingCard(inbox_id="c_cli000001", name="이도령", company="가평군청", phones=["010-2222-3333"],
                               emails=["lee@korea.kr"], uploader="김영업", pulled_at=datetime(2026, 12, 15, 10, 0))
            db.add(card)
            db.commit()
            card_id = card.id
    finally:
        engine.dispose()
    capsys.readouterr()
    cli.main(["card-pending", "--user", "boss"])
    out = capsys.readouterr().out
    assert f"[대기 #{card_id}] 이도령" in out and "010-****-3333" in out and "2222" not in out
    with pytest.raises(SystemExit, match="찾지 못했어요"):
        cli.main(["card-done", "--user", "boss", str(card_id), "등록함"])
    cli.main(["card-done", "--user", "boss", str(card_id), "넘김"])
    assert "등록하지 않고 넘겼어요" in capsys.readouterr().out
    cli.main(["card-pending", "--user", "boss"])
    assert "등록 대기 중인 명함이 없어요." in capsys.readouterr().out


def test_research_ask_creates_question_run(cfg, monkeypatch, capsys):
    from sqlalchemy import select

    from app.models import AIJob, ResearchReport
    _admin(cfg, monkeypatch)
    capsys.readouterr()
    cli.main(["research-ask", "--user", "boss", "--topic", "EdgeDC 사업 검토", "--question", "엣지 DC 동향은?", "--question", "가스터빈 제도는?"])
    out = capsys.readouterr().out
    assert "질문 리서치를 의뢰했어요: [리서치 보고서 #1] EdgeDC 사업 검토" in out and "/research/runs/" in out and "#answers" in out
    assert "1. 엣지 DC 동향은?" in out and "2. 가스터빈 제도는?" in out
    engine, factory = _db(cfg)
    try:
        with factory() as db:
            report = db.scalar(select(ResearchReport))
            assert report.request == {"topic": "EdgeDC 사업 검토", "questions": ["엣지 DC 동향은?", "가스터빈 제도는?"], "due": "", "via": "cli"}
            job = db.get(AIJob, report.job_id)
            assert (job.kind, job.status, report.run.trigger) == ("research_question", "pending", "question")
    finally:
        engine.dispose()


def test_research_ask_problem_leaves_nothing(cfg, monkeypatch):
    from sqlalchemy import select

    from app.models import AIJob, ResearchRun
    _admin(cfg, monkeypatch)
    with pytest.raises(SystemExit, match="기한은 YYYY-MM-DD"):
        cli.main(["research-ask", "--user", "boss", "--topic", "주제", "--question", "질문", "--due", "17일까지"])
    engine, factory = _db(cfg)
    try:
        with factory() as db:
            assert db.scalar(select(ResearchRun)) is None and db.scalar(select(AIJob)) is None
    finally:
        engine.dispose()


def test_research_ask_refused_when_ai_worker_off(cfg, monkeypatch):
    _admin(cfg, monkeypatch)
    cfg.write_text(cfg.read_text(encoding="utf-8") + "ai_worker_enabled = false\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="AI 처리기가 꺼져"):
        cli.main(["research-ask", "--user", "boss", "--topic", "주제", "--question", "질문"])


def test_contact_find_runs_as_child_process(cfg, monkeypatch):
    """회사 PC 처럼 자식 프로세스로 돌려 본다 (Windows 콘솔·파이프에서 한글 출력이 끊기지 않게)."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    _admin(cfg, monkeypatch)
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONIOENCODING", "PYTHONUTF8")}
    env["SOLBOX_CONFIG"] = str(cfg)
    root = Path(cli.__file__).resolve().parent.parent
    done = subprocess.run([sys.executable, "-m", "app.cli", "contact-find", "--user", "boss", "--company", "가평군 기획예산과"],
                          cwd=root, env=env, capture_output=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip()


# ---------- 명령줄 실행 계정 고정 cli_user (2026-12-17) ----------

def _with_cli_user(cfg, name):
    cfg.write_text(f'data_dir = "data"\nsecret_key = "k"\ncli_user = "{name}"\n', encoding="utf-8")


def test_read_commands_need_user_without_cli_user(cfg, monkeypatch):
    _admin(cfg, monkeypatch)
    for argv in (["contact-find", "--name", "홍길동"], ["contact-history", "고객", "1"], ["card-pending"]):
        with pytest.raises(SystemExit, match="cli_user"):
            cli.main(argv)


def test_cli_user_is_default_for_read_commands(cfg, monkeypatch, capsys):
    _admin(cfg, monkeypatch)
    _with_cli_user(cfg, "boss")
    capsys.readouterr()
    cli.main(["contact-find", "--name", "없는사람"])
    assert capsys.readouterr().out.strip()
    cli.main(["card-pending"])
    assert "등록 대기 중인 명함이 없어요." in capsys.readouterr().out
    cli.main(["contact-find", "--user", "boss", "--name", "없는사람"])  # 같은 아이디를 적어도 된다


def test_cli_user_refuses_other_user(cfg, monkeypatch):
    _admin(cfg, monkeypatch)
    cli.main(["create-admin", "--username", "other", "--name", "다른 사람", "--password", "pw123456"])
    _with_cli_user(cfg, "boss")
    for argv in (["contact-find", "--user", "other", "--name", "홍길동"],
                 ["contact-history", "--user", "other", "고객", "1"],
                 ["card-pending", "--user", "other"],
                 ["card-done", "--user", "other", "1", "넘김"],
                 ["research-ask", "--user", "other", "--topic", "주제", "--question", "질문"]):
        with pytest.raises(SystemExit, match="'boss' 로 정해져"):
            cli.main(argv)


def test_cli_user_not_changed_by_environment(cfg, monkeypatch):
    _admin(cfg, monkeypatch)
    _with_cli_user(cfg, "boss")
    monkeypatch.setenv("SOLBOX_CLI_USER", "other")
    monkeypatch.setenv("CLI_USER", "other")
    from app.config import load_settings
    assert load_settings(cfg).cli_user == "boss"


def test_write_commands_still_need_user_with_cli_user(cfg, monkeypatch):
    _admin(cfg, monkeypatch)
    _with_cli_user(cfg, "boss")
    with pytest.raises(SystemExit):  # argparse: --user 는 쓰기 명령에서 필수
        cli.main(["card-done", "1", "넘김"])


@pytest.mark.parametrize("value", ['"a b"', "3", '"' + "x" * 65 + '"'])
def test_cli_user_setting_is_checked(tmp_path, value):
    from app.config import load_settings
    path = tmp_path / "config.toml"
    path.write_text(f'data_dir = "data"\nsecret_key = "k"\ncli_user = {value}\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="cli_user"):
        load_settings(path)
