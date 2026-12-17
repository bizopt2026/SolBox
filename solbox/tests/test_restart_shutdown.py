"""시스템 업데이트의 다시 시작이 신호 없이 uvicorn 서버를 얌전히 멈추는지 본다 (Windows 에서 SIGINT 로는 멈추지 않아 매번 20초 강제 종료됐다)."""
from __future__ import annotations

import threading
import time

import uvicorn

from app import __main__ as entry
from app import update


class _FakeServer:
    should_exit = False


def test_request_shutdown_sets_flag_on_registered_server(monkeypatch):
    server = _FakeServer()
    monkeypatch.setattr(update, "_SERVER", None)
    signals = []
    monkeypatch.setattr(update.signal, "raise_signal", lambda sig: signals.append(sig))
    update.register_server(server)
    update.request_shutdown()
    assert server.should_exit is True
    assert signals == []  # 신호는 보내지 않는다


def test_request_shutdown_falls_back_to_sigint_without_server(monkeypatch):
    monkeypatch.setattr(update, "_SERVER", None)
    signals = []
    monkeypatch.setattr(update.signal, "raise_signal", lambda sig: signals.append(sig))
    update.request_shutdown()
    assert signals == [update.signal.SIGINT]


def test_entry_registers_server_with_graceful_timeout(monkeypatch, settings):
    seen = {}

    class Recorder(uvicorn.Server):
        def run(self, sockets=None):
            seen["server"] = self

    monkeypatch.setattr(entry, "load_settings", lambda: settings)
    monkeypatch.setattr(entry.uvicorn, "Server", Recorder)
    monkeypatch.setattr(update, "_SERVER", None)
    entry.main()
    server = seen["server"]
    assert update._SERVER is server
    assert server.config.timeout_graceful_shutdown == entry.GRACEFUL_SHUTDOWN_S < update.HARD_EXIT_S
    seen["server"].config.app.state.engine.dispose()


def test_real_server_stops_quickly_and_runs_lifespan_cleanup(monkeypatch, app):
    config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning",
                            timeout_graceful_shutdown=entry.GRACEFUL_SHUTDOWN_S)
    server = uvicorn.Server(config)
    monkeypatch.setattr(update, "_SERVER", None)
    update.register_server(server)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    deadline = time.monotonic() + 10
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started
    start = time.monotonic()
    update.request_shutdown()
    t.join(timeout=10)
    assert not t.is_alive()
    assert time.monotonic() - start < 3
    log_text = (app.state.settings.data_dir / "logs" / "app.log").read_text(encoding="utf-8")
    assert "서버 종료: 요청 처리를 마치고" in log_text


# ---------- 멈춤 신호 파일 (2026-12-17: 부팅 때 시작 작업이 관리자 권한으로 띄운 서버도 일반 권한으로 끌 수 있게) ----------

def test_stop_watch_needs_supervised_and_path(monkeypatch, tmp_path):
    monkeypatch.delenv(update.STOP_FILE_ENV, raising=False)
    monkeypatch.setenv(update.SUPERVISED_ENV, "1")
    assert update.start_stop_watch() is False  # 경로가 없으면(직접 실행) 보지 않는다
    monkeypatch.setenv(update.STOP_FILE_ENV, str(tmp_path / "stop"))
    monkeypatch.delenv(update.SUPERVISED_ENV, raising=False)
    assert update.start_stop_watch() is False  # run_server.ps1 이 띄운 서버만


def test_stop_watch_shuts_server_down_when_signal_appears(monkeypatch, tmp_path):
    stop = tmp_path / "run" / "stop"
    stop.parent.mkdir()
    server = _FakeServer()
    monkeypatch.setattr(update, "_SERVER", None)
    update.register_server(server)
    exits = []
    monkeypatch.setattr(update, "hard_exit", lambda: exits.append("hard"))
    monkeypatch.setenv(update.SUPERVISED_ENV, "1")
    monkeypatch.setenv(update.STOP_FILE_ENV, str(stop))
    assert update.start_stop_watch(poll=0.05, hard_after=0.1) is True
    time.sleep(0.3)
    assert server.should_exit is False  # 신호가 없으면 그대로
    stop.write_text("2026-12-17 15:00:00", encoding="ascii")
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and not exits:
        time.sleep(0.05)
    assert server.should_exit is True
    assert exits == ["hard"]  # 얌전한 종료가 시간 안에 안 끝나면 강제로 끝낸다
    monkeypatch.setattr(update, "_SERVER", None)


def test_entry_starts_stop_watch_after_registering_server():
    text = (__import__("pathlib").Path(entry.__file__)).read_text(encoding="utf-8")
    assert text.index("update.register_server(server)") < text.index("update.start_stop_watch()") < text.index("server.run()")
