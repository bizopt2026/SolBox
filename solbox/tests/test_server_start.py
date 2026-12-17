"""서버 시작·끄기 (2026-12-14 회사 PC 장애): 일반 권한으로만 띄우기, 사본 다시 만들기를 포트를 연 뒤로, DRM 문서 건너뛰기,
로그 파일을 못 열 때 원인 남기기. PowerShell 동작은 Windows CI(tests/windows/scripts_smoke.ps1)가 실제로 돌려 본다."""
from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import extract, knowledge, startup_checks
from app.config import load_settings
from app.knowledge import KNOWLEDGE_FORMAT, KnowledgeMirror, RebuildStopped, rebuild_if_stale
from app.main import create_app
from app.models import AppSetting, Solution, SolutionFile

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"


def _script(name: str) -> str:
    return (SCRIPTS / name).read_text(encoding="utf-8-sig")


# ---------- DRM 문서 ----------

@pytest.mark.parametrize("name", ["잠긴.pdf", "잠긴.docx", "잠긴.pptx", "잠긴.xlsx", "잠긴.txt"])
def test_drm_header_is_skipped_without_reading(tmp_path, monkeypatch, name):
    path = tmp_path / name
    path.write_bytes(b"SCDSA004" + b"\x00" * 64)
    # 문서 읽기 도구를 부르면 시험이 실패한다: 머리글만 보고 건너뛰어야 한다
    for suffix in list(extract._READERS):
        monkeypatch.setitem(extract._READERS, suffix, lambda p: pytest.fail("DRM 문서를 읽으려 했다"))
    monkeypatch.setattr(extract, "_plain", lambda p: pytest.fail("DRM 문서를 읽으려 했다"))
    assert extract.extract_text(path) == extract.ExtractResult("drm", "")


def test_normal_text_is_not_drm(tmp_path):
    path = tmp_path / "보통.txt"
    path.write_text("SCD 로 시작하지만 DRM 은 아님", encoding="utf-8")
    assert not extract.is_drm_protected(path)
    assert extract.extract_text(path).status == "ok"
    assert not extract.is_drm_protected(tmp_path / "없는 파일.pdf")


def test_extract_with_time_limit_gives_up_on_a_stuck_file(tmp_path, monkeypatch):
    release = threading.Event()

    def stuck(path):
        release.wait(10)
        return extract.ExtractResult("ok", "늦은 글")

    monkeypatch.setattr(extract, "extract_text", stuck)
    started = time.monotonic()
    try:
        assert extract.extract_text_limited(tmp_path / "a.pdf", 0.2) == extract.ExtractResult("failed", "")
        assert time.monotonic() - started < 5
    finally:
        release.set()


def test_extract_with_time_limit_returns_the_result(tmp_path):
    path = tmp_path / "a.txt"
    path.write_text("내용", encoding="utf-8")
    assert extract.extract_text_limited(path, 5) == extract.ExtractResult("ok", "내용")


def _file(db, settings, name: str, data: bytes) -> SolutionFile:
    s = Solution(name=f"솔루션 {name}")
    db.add(s)
    db.flush()
    f = SolutionFile(solution_id=s.id, original_name=name, stored_name=name, kind="intro", size=len(data))
    db.add(f)
    db.commit()
    folder = settings.uploads_dir / "solutions" / str(s.id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(data)
    return f


def test_rebuild_marks_drm_file_and_goes_on(app, db, settings):
    locked = _file(db, settings, "잠긴.txt", b"SCDSA" + b"x" * 20)
    plain = _file(db, settings, "보통.txt", "보통 자료 글".encode("utf-8"))
    KnowledgeMirror(settings.knowledge_dir).rebuild_all(db, settings.uploads_dir, extract_timeout_s=5)
    db.expire_all()
    assert db.get(SolutionFile, locked.id).extract_status == "drm"
    assert db.get(SolutionFile, plain.id).extract_status == "ok"


def test_rebuild_stops_when_told_and_leaves_no_format_mark(app, db, settings):
    _file(db, settings, "보통.txt", "글".encode("utf-8"))
    stop = threading.Event()
    stop.set()
    with pytest.raises(RebuildStopped):
        KnowledgeMirror(settings.knowledge_dir).rebuild_all(db, settings.uploads_dir, stop=stop)
    assert rebuild_if_stale(KnowledgeMirror(settings.knowledge_dir), db, settings.uploads_dir, stop=stop) is False
    assert db.get(AppSetting, "knowledge_format") is None  # 다음 시작 때 다시 한다


# ---------- 사본 다시 만들기는 포트를 연 뒤 뒤에서 ----------

def test_server_answers_while_knowledge_rebuild_is_stuck(settings, monkeypatch):
    settings.knowledge_rebuild_background = True
    settings.extract_timeout_s = 30
    app = create_app(settings)
    with app.state.session_factory() as db:
        _file(db, settings, "멈춤.pdf", b"%PDF-1.4 ...")
    release = threading.Event()
    entered = threading.Event()

    def stuck(path):
        entered.set()
        release.wait(10)
        return extract.ExtractResult("failed", "")

    monkeypatch.setattr(extract, "extract_text", stuck)
    try:
        with TestClient(app) as c:
            assert entered.wait(5), "뒤 스레드가 자료를 읽기 시작하지 않았다"
            assert c.get("/healthz").status_code == 200  # 사본 만들기가 멈춰 있어도 서버는 답한다
            release.set()
            app.state.knowledge_rebuild_thread.join(5)
            assert not app.state.knowledge_rebuild_thread.is_alive()
        with app.state.session_factory() as db:
            assert db.get(AppSetting, "knowledge_format").value == {"version": KNOWLEDGE_FORMAT}
    finally:
        release.set()
        app.state.engine.dispose()


def test_background_rebuild_stops_at_shutdown(settings, monkeypatch):
    settings.knowledge_rebuild_background = True
    app = create_app(settings)
    calls = []
    monkeypatch.setattr(knowledge.KnowledgeMirror, "rebuild_all", lambda self, db, up, stop=None, extract_timeout_s=None: calls.append((stop, extract_timeout_s)))
    try:
        with TestClient(app):
            app.state.knowledge_rebuild_thread.join(5)
        assert calls and calls[0][1] == settings.extract_timeout_s
        assert app.state.knowledge_rebuild_stop.is_set()
    finally:
        app.state.engine.dispose()


def test_lifespan_rebuild_choice_is_one_setting():
    from app import main

    text = Path(main.__file__).read_text(encoding="utf-8")
    assert "if not settings.knowledge_rebuild_background:" in text
    assert "start_knowledge_rebuild(app)" in text and "stop_knowledge_rebuild(app)" in text


# ---------- 설정 ----------

def _config(tmp_path, extra: str) -> Path:
    p = tmp_path / "config.toml"
    p.write_text(f'data_dir = "{(tmp_path / "data").as_posix()}"\nsecret_key = "x" \n{extra}\n', encoding="utf-8")
    return p


def test_settings_defaults_and_validation(tmp_path):
    s = load_settings(_config(tmp_path, ""))
    assert s.knowledge_rebuild_background is True and s.extract_timeout_s == 60
    assert load_settings(_config(tmp_path, "extract_timeout_s = 5\nknowledge_rebuild_background = false")).extract_timeout_s == 5
    for bad in ("extract_timeout_s = 0", 'extract_timeout_s = "5"', 'knowledge_rebuild_background = "yes"'):
        with pytest.raises(SystemExit):
            load_settings(_config(tmp_path, bad))
    example = (ROOT / "config.example.toml").read_text(encoding="utf-8")
    assert "# knowledge_rebuild_background = true" in example and "# extract_timeout_s = 60" in example


# ---------- 로그·DB 파일을 못 쓰면 원인을 남기고 끝낸다 ----------

def test_start_checks_pass_on_fresh_folder(settings):
    assert startup_checks.problems(settings) == []


def test_start_checks_explain_unwritable_log_and_exit(settings, tmp_path, monkeypatch, capsys):
    (settings.data_dir / "logs" / "app.log").mkdir(parents=True)  # 파일 자리에 폴더: 열 수 없다
    monkeypatch.setattr(startup_checks.tempfile, "gettempdir", lambda: str(tmp_path))
    found = startup_checks.problems(settings)
    assert len(found) == 1 and "앱 로그 파일을 열 수 없어요" in found[0]
    with pytest.raises(SystemExit) as e:
        startup_checks.check_or_exit(settings)
    assert e.value.code == startup_checks.EXIT_CODE
    err = capsys.readouterr().err
    assert "솔박스를 시작하지 않았어요" in err and "관리자 권한" in err
    assert "솔박스를 시작하지 않았어요" in (tmp_path / startup_checks.FALLBACK_NAME).read_text(encoding="utf-8")


def test_main_runs_start_checks_before_creating_app():
    text = (ROOT / "app" / "__main__.py").read_text(encoding="utf-8")
    assert text.index("startup_checks.check_or_exit(s)") < text.index("app = create_app(s)")


# ---------- PowerShell 스크립트 (글로 확인, 실제 실행은 Windows CI) ----------

def test_run_server_refuses_admin_and_second_loop():
    run = _script("run_server.ps1")
    assert "if (Test-Elevated) {" in run and "exit 2" in run
    assert "Test-UacOn" in run  # UAC 를 끈 PC 는 알리고 그대로 시작
    # 부팅 때 시작 작업(세션 0)은 Windows 가 관리자 권한을 줄 수 있어 알리고 시작한다 (2026-12-17 회사 PC exit 2)
    assert "function Test-NoLogonSession" in run and "SessionId -eq 0" in run
    assert run.index("Test-NoLogonSession)") < run.index("exit 2")
    # 서버가 멈춤 신호를 스스로 본다
    assert '$env:SOLBOX_STOP_FILE = $stopFile' in run
    assert run.index("$env:SOLBOX_STOP_FILE") < run.index('-m app >>')
    # PID 파일 둘째 줄은 이 폴더 (옮길 때 복사된 옛 파일 가려내기)
    assert 'Set-Content -Path $pidFile -Value @("$PID", $repo)' in run
    assert 'New-Object System.Threading.Mutex($false, $name)' in run and '"Global\\SolBox-run_server-"' in run
    assert "catch [System.UnauthorizedAccessException]" in run  # 관리자 반복의 뮤텍스도 "이미 돎"
    assert "exit 3" in run and "exit 4" in run
    # 멈춤 신호: 시작 때 지우고, 서버가 끝난 뒤와 기다리는 동안 본다
    assert run.count("Test-Path $stopFile") >= 3
    assert "Remove-Item -Force -Path $stopFile" in run
    # 시험용으로 함수만 불러 쓸 수 있다
    assert '$env:SOLBOX_RUN_SERVER_LIB -eq "1"' in run
    # 로그 파일을 못 열면 다른 파일로
    assert "[System.IO.FileShare]::ReadWrite" in run and "server-console-{0}-{1}.log" in run
    assert "Out-File" not in run  # 나눠 쓰기를 막는 Out-File 로는 쓰지 않는다


def test_server_control_stops_loop_and_children():
    ctl = _script("server_control.ps1")
    assert 'ValidateSet("Start", "Stop", "Restart", "Status")' in ctl
    assert "Set-Content -Path $stopFile" in ctl and "Remove-Item -Force -Path $stopFile" in ctl
    assert '"ParentProcessId=$loop"' in ctl and "taskkill.exe /PID $Id /T /F 2>&1" in ctl
    assert "Start-ScheduledTask -TaskName $TaskName -ErrorAction Stop" in ctl
    assert "[int]$WaitSeconds = 180" in ctl  # 포트 관리자의 25초보다 길게 기다린다
    assert ". $runServer -PythonExe $PythonExe" in ctl
    assert "RunAs" not in ctl and "-Verb" not in ctl  # 관리자 권한으로 올리지 않는다
    # 옮길 때 복사된 옛 PID 파일·다른 폴더 반복 (2026-12-17)
    assert "function Test-OurLoopCommand" in ctl and "$lines[1].ToLowerInvariant() -ne $repo.ToLowerInvariant()" in ctl
    assert "function Get-LoopsElsewhere" in ctl and "Get-LoopsElsewhere)" in ctl
    # 강제로 못 끝내도 멈춤 신호로 끝나길 기다린다: 성공 여부는 포트가 닫혔는가
    assert "if (Wait-Port $false) {" in ctl and "$denied" in ctl


def test_autostart_points_out_startup_folder_items_without_deleting():
    auto = _script("install_autostart.ps1")
    assert 'GetFolderPath("Startup")' in auto and 'GetFolderPath("CommonStartup")' in auto
    assert "-RunLevel Limited" in auto
    startup_part = auto[auto.index('GetFolderPath("Startup")'):]
    assert "Remove-Item" not in startup_part  # 지우는 것은 사람이 한다


def test_windows_script_smoke_test_is_saved_with_bom():
    # 회사 PC 는 solbox/ 만 받으므로(sparse-checkout) 저장소 밖 워크플로 파일은 읽지 않는다.
    # Windows 실행은 Actions 의 scripts-windows 작업이 이 파일을 돌려 확인한다.
    assert (ROOT / "tests" / "windows" / "scripts_smoke.ps1").read_bytes().startswith(b"\xef\xbb\xbf")


def test_docs_explain_running_as_normal_user():
    root = Path(__file__).resolve().parent.parent / "docs"
    guide = (root / "운영가이드.md").read_text(encoding="utf-8")
    sec = guide[guide.index("### 서버를 일반 권한으로 다시 띄우기"):guide.index("**재부팅 뒤에도 항상 켜 두기")]
    for word in ("관리자 권한으로 실행", "-Action Stop", "-Action Start", "shell:startup", "icacls", "Limited", "180초"):
        assert word in sec, word
    rules = (root / "rules" / "시스템-업데이트.md").read_text(encoding="utf-8")
    for word in ("서버 시작·끄기", "data\\run\\stop", "SCDSA", "extract_timeout_s", "knowledge_rebuild_background"):
        assert word in rules, word
    assert "DRM 문서라 못 읽음" in (root / "ontology.md").read_text(encoding="utf-8")
