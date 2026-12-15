"""서버를 띄우기 전에 한 번 보는 것: 로그 파일·DB 파일을 이 계정이 쓸 수 있는지 (2026-12-14).

관리자 권한으로 띄운 서버가 남아 파일을 잡고 있거나, 관리자 권한으로 만든 파일을 일반 권한 서버가 못 쓰면
서버가 로그 한 줄 없이 꺼졌다. 이제는 원인을 쉬운 말로 콘솔(server-console.log)과 임시 폴더의 파일에 남기고 끝낸다.
"""
from __future__ import annotations

import sys
import tempfile
from datetime import datetime
from pathlib import Path

from app.config import Settings

FALLBACK_NAME = "solbox-start-problem.log"
EXIT_CODE = 3


def problems(settings: Settings) -> list[str]:
    """쓸 수 없는 파일마다 쉬운 말 한 줄. 문제가 없으면 빈 목록."""
    out: list[str] = []
    log_dir = settings.data_dir / "logs"
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        return [f"데이터 폴더에 로그 폴더를 만들 수 없어요: {log_dir} ({e.strerror or e})"]
    for path, what in ((log_dir / "app.log", "앱 로그 파일"), (settings.db_path, "DB 파일")):
        if what == "DB 파일" and not path.exists():
            continue  # 처음 시작: DB 는 서버가 만든다
        try:
            with path.open("ab"):
                pass
        except OSError as e:
            out.append(f"{what}을 열 수 없어요: {path} ({e.strerror or e})")
    return out


def explain(found: list[str]) -> str:
    lines = ["솔박스를 시작하지 않았어요. 이 계정으로 쓸 수 없는 파일이 있어요."]
    lines += [f"- {p}" for p in found]
    lines += [
        "흔한 원인: 관리자 권한으로 띄운 솔박스가 아직 돌며 파일을 잡고 있거나, 관리자 권한으로 만든 파일이라 일반 권한으로 못 써요.",
        "할 일: 운영가이드 '서버를 일반 권한으로 다시 띄우기' 순서를 따라 주세요 (관리자 권한 서버를 먼저 끄고, 필요하면 데이터 폴더 권한을 고쳐요).",
    ]
    return "\n".join(lines)


def report(message: str) -> Path | None:
    """콘솔(표준 오류)과 임시 폴더 파일에 남긴다. 남긴 파일 경로 (못 남기면 None)."""
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{stamp}] {message}", file=sys.stderr, flush=True)
    fallback = Path(tempfile.gettempdir()) / FALLBACK_NAME
    try:
        with fallback.open("a", encoding="utf-8") as f:
            f.write(f"[{stamp}] {message}\n")
    except OSError:
        return None
    return fallback


def check_or_exit(settings: Settings) -> None:
    found = problems(settings)
    if found:
        where = report(explain(found))
        if where is not None:
            print(f"같은 내용을 이 파일에도 남겼어요: {where}", file=sys.stderr, flush=True)
        raise SystemExit(EXIT_CODE)
