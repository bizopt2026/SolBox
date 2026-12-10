import uvicorn

from app import update
from app.config import load_settings
from app.main import create_app

# 얌전한 종료에서 끝나지 않은 요청·연결을 기다리는 최대 시간(초). 넘으면 uvicorn 이 남은 것을 끊고 정리(lifespan)로 간다.
# 시스템 업데이트의 강제 종료(update.HARD_EXIT_S, 20초)보다 충분히 짧아야 정리까지 마칠 수 있다.
GRACEFUL_SHUTDOWN_S = 5


def main() -> None:
    s = load_settings()
    config = uvicorn.Config(
        create_app(s),
        host=s.host,
        port=s.port,
        ssl_certfile=s.ssl_certfile,
        ssl_keyfile=s.ssl_keyfile,
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_S,
    )
    server = uvicorn.Server(config)
    # 시스템 업데이트의 다시 시작은 신호(SIGINT) 대신 이 서버의 종료 표시를 직접 세운다 (Windows 에서 다른 스레드의 신호로는 멈추지 않았다).
    update.register_server(server)
    server.run()


if __name__ == "__main__":
    main()
