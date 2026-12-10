"""브라우저가 먼저 끊은 연결의 asyncio 소음(Windows WinError 10054)을 로그에서 걸러내는지 본다."""
from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from app.main import _is_client_reset_noise, _quiet_client_resets

NOISE_MESSAGE = "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)"


def _run_with_handler(contexts):
    """새 루프에 원래 처리기(받은 것을 모으는 처리기)를 달고 걸러내기를 씌운 뒤 각 context 를 흘려 본다."""
    seen = []
    loop = asyncio.new_event_loop()
    try:
        loop.set_exception_handler(lambda lp, ctx: seen.append(ctx))
        previous = _quiet_client_resets(loop)
        for ctx in contexts:
            loop.call_exception_handler(ctx)
        loop.set_exception_handler(previous)
    finally:
        loop.close()
    return seen


def test_connection_lost_reset_is_dropped():
    ctx = {"message": NOISE_MESSAGE, "exception": ConnectionResetError(10054, "원격 호스트가 끊음")}
    assert _is_client_reset_noise(ctx)
    assert _run_with_handler([ctx]) == []


def test_connection_lost_abort_is_dropped():
    ctx = {"message": NOISE_MESSAGE, "exception": ConnectionAbortedError(10053, "끊김")}
    assert _run_with_handler([ctx]) == []


def test_other_errors_still_reach_previous_handler():
    other_place = {"message": "Exception in callback something_else()", "exception": ConnectionResetError()}
    other_error = {"message": NOISE_MESSAGE, "exception": RuntimeError("진짜 오류")}
    no_exception = {"message": NOISE_MESSAGE}
    seen = _run_with_handler([other_place, other_error, no_exception])
    assert seen == [other_place, other_error, no_exception]


def test_default_handler_used_when_none_was_set(caplog):
    loop = asyncio.new_event_loop()
    try:
        _quiet_client_resets(loop)
        loop.call_exception_handler({"message": NOISE_MESSAGE, "exception": ConnectionResetError()})
        loop.call_exception_handler({"message": "다른 문제", "exception": RuntimeError("진짜 오류")})
    finally:
        loop.close()
    messages = [r.getMessage() for r in caplog.records if r.name == "asyncio"]
    assert messages == ["다른 문제"]


def test_server_loop_gets_filter_and_restores_it(app):
    with TestClient(app) as c:
        loop = c.portal.call(asyncio.get_running_loop)
        handler = loop.get_exception_handler()
        assert handler is not None and "_quiet_client_resets" in handler.__qualname__
    assert loop.get_exception_handler() is None  # 서버가 끝나면 원래 처리기(없음)로 되돌린다
