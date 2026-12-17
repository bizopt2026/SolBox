import uvicorn

import sys
import time

from app import startup_checks, update
from app.config import load_settings
from app.main import create_app

# 얌전한 종료에서 끝나지 않은 요청·연결을 기다리는 최대 시간(초). 넘으면 uvicorn 이 남은 것을 끊고 정리(lifespan)로 간다.
# 시스템 업데이트의 강제 종료(update.HARD_EXIT_S, 20초)보다 충분히 짧아야 정리까지 마칠 수 있다.
GRACEFUL_SHUTDOWN_S = 5


def main() -> None:
    s = load_settings()
    # 로그·DB 파일을 쓸 수 없으면 원인을 쉬운 말로 남기고 끝낸다 (2026-12-14: 로그 없이 꺼지던 일)
    startup_checks.check_or_exit(s)
    started = time.monotonic()
    print("솔박스 시작 준비 중 (DB 확인·이관)…", file=sys.stderr, flush=True)
    app = create_app(s)
    print(f"솔박스 준비 끝 ({time.monotonic() - started:.1f}초). 포트 {s.port} 를 열어요. 지식 사본 확인은 뒤에서 해요.", file=sys.stderr, flush=True)
    config = uvicorn.Config(
        app,
        host=s.host,
        port=s.port,
        ssl_certfile=s.ssl_certfile,
        ssl_keyfile=s.ssl_keyfile,
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_S,
    )
    server = uvicorn.Server(config)
    # 시스템 업데이트의 다시 시작은 신호(SIGINT) 대신 이 서버의 종료 표시를 직접 세운다 (Windows 에서 다른 스레드의 신호로는 멈추지 않았다).
    update.register_server(server)
    # server_control.ps1 -Action Stop 의 멈춤 신호를 서버가 스스로 본다 (강제로 끝낼 권한이 없을 때도 끌 수 있게, 2026-12-17)
    update.start_stop_watch()
    server.run()


if __name__ == "__main__":
    main()
