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
