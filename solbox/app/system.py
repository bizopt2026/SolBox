"""시스템 점검: 관리자 화면과 `python -m app.cli check` 가 함께 쓰는 도우미."""
from __future__ import annotations

import os
import re
import shutil
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from importlib import metadata
from pathlib import Path

from app import ontology, transcribe
from app.korean import josa
from app.config import Settings

MIN_PYTHON = (3, 11)


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"  # pragma: no cover


def folder_size(path: Path) -> int:
    if not path.is_dir():
        return 0
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file() and not f.is_symlink())


def app_version() -> str:
    try:
        return metadata.version("solbox")
    except metadata.PackageNotFoundError:
        return "알 수 없음"


def sqlite_target(path: Path) -> str:
    """SQLite 에 넘길 경로. file: URI 로 바꾸지 않는다 (UNC 경로는 URI 로 만들면 SQLite 가 거부한다)."""
    return str(path)


def open_readonly(path: Path, timeout: float = 5) -> sqlite3.Connection:
    """쓰지 못하는 연결로 연다. 파일이 있는지는 부른 쪽이 먼저 확인해야 한다."""
    conn = sqlite3.connect(sqlite_target(path), timeout=timeout)
    try:
        conn.execute("PRAGMA query_only=ON")
    except sqlite3.Error:
        conn.close()
        raise
    return conn


Check = tuple[str, str | None, str]  # (항목, 문제 내용 또는 None, 덧붙일 설명)


def _check_python() -> Check:
    v = sys.version_info
    text = f"{v.major}.{v.minor}.{v.micro}"
    if (v.major, v.minor) < MIN_PYTHON:
        return ("Python 버전", f"{text} 입니다. 3.11 이상이 필요해요.", "")
    return ("Python 버전", None, text)


def _check_data_dir(settings: Settings) -> Check:
    d = settings.data_dir
    if not d.exists():
        parent = d.parent
        while not parent.exists() and parent != parent.parent:
            parent = parent.parent
        if os.access(parent, os.W_OK):
            return ("데이터 폴더", None, f"{d} (아직 없음. 처음 실행할 때 만들어져요)")
        return ("데이터 폴더", f"{d} 를 만들 수 없어요 (쓰기 권한이 없어요).", "")
    try:
        with tempfile.TemporaryFile(dir=d):
            pass
    except OSError as e:
        return ("데이터 폴더", f"{d} 에 쓸 수 없어요 ({e}).", "")
    return ("데이터 폴더", None, f"{d} (쓰기 가능)")


def _check_db(settings: Settings) -> Check:
    path = settings.db_path
    if not path.is_file():
        return ("데이터베이스", None, "아직 없음. 처음 실행할 때 만들어져요")
    try:
        conn = open_readonly(path)
        try:
            conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        finally:
            conn.close()
    except sqlite3.Error as e:
        return ("데이터베이스", f"{path} 를 열 수 없어요 ({e}).", "")
    return ("데이터베이스", None, str(path))


def _check_knowledge(settings: Settings) -> Check:
    if settings.knowledge_dir.is_dir():
        return ("지식 폴더", None, str(settings.knowledge_dir))
    if not settings.data_dir.exists() or not settings.db_path.exists():  # 처음 설치: 처음 실행할 때 만들어진다
        return ("지식 폴더", None, "아직 없음. 처음 실행할 때 만들어져요")
    return ("지식 폴더", f"{settings.knowledge_dir} 가 없어요. python -m app.cli rebuild-knowledge 로 만들어 주세요.", "")


VERSION_LINE_MAX = 200  # 화면·캐시에 남기는 `claude --version` 첫 줄의 길이 (이상한 출력이 화면을 채우지 않게)
OUTPUT_CAP = 64 * 1024  # 표준 출력·표준 오류마다 담아 두는 최대 바이트 (나머지는 읽어서 버린다: 자식이 파이프가 차서 멈추지 않게)


def _drain(stream, buf: bytearray) -> None:
    """파이프를 끝까지 읽되 `OUTPUT_CAP` 바이트까지만 담는다."""
    try:
        while True:
            chunk = stream.read1(65536)
            if not chunk:
                return
            room = OUTPUT_CAP - len(buf)
            if room > 0:
                buf += chunk[:room]
    except (OSError, ValueError):
        return


def _wait_exit(proc, timeout: float) -> None:
    """자식이 끝날 때까지 `timeout` 초 기다린다. POSIX 에서는 끝난 자식을 **회수하지 않고**(`waitid(WNOWAIT)`: 좀비로 남아 프로세스 번호가 다른 프로세스에 재사용되지 않는다) 기다려서,
    자식이 끝난 뒤 손자가 파이프를 쥐고 있어 프로세스 그룹을 죽여야 할 때 그 번호가 엉뚱한 그룹을 가리키지 않게 한다. 회수는 `proc.wait()` 가 한다."""
    waitid = getattr(os, "waitid", None)
    if sys.platform == "win32" or waitid is None or not isinstance(getattr(proc, "pid", None), int):
        proc.wait(timeout=max(timeout, 0))
        return
    deadline = time.monotonic() + max(timeout, 0)
    delay = 0.005
    while True:
        try:
            if waitid(os.P_PID, proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None:
                return
        except ChildProcessError:  # 이미 다른 곳에서 회수했다
            return
        if time.monotonic() >= deadline:
            raise subprocess.TimeoutExpired(proc.args, timeout)
        time.sleep(delay)
        delay = min(delay * 2, 0.1)


def run_bounded(cmd: list[str], timeout: float, env: dict[str, str] | None = None) -> tuple[int, str]:
    """`cmd` 를 `timeout` 초까지만 돌리고 (종료 코드, 표준 출력) 을 돌려준다. 입력은 막는다(`stdin=DEVNULL`).
    제한을 넘으면 프로세스와 그 자식·손자까지 죽이고(Windows 는 `taskkill /T /F /PID`, 그 밖에는 새 프로세스 그룹을 `killpg`) `subprocess.TimeoutExpired` 를 낸다.
    출력은 읽기 스레드가 `OUTPUT_CAP` 바이트까지만 담고 나머지는 버린다. 한정 없는 `communicate()` 는 부르지 않고 파이프도 닫지 않는다
    (Windows 의 npm `.cmd` 껍데기 → node 가 파이프를 쥐거나 읽기 스레드가 파이프에 걸려 있어도 기다림은 모두 한정이다: 못 끝낸 읽기 스레드는 데몬으로 버린다)."""
    code, out, _err = run_bounded_ex(cmd, timeout, env)
    return code, out


def run_bounded_ex(cmd: list[str], timeout: float, env: dict[str, str] | None = None) -> tuple[int, str, str]:
    """`run_bounded` 와 같고 (종료 코드, 표준 출력, 표준 오류) 를 돌려준다. `env` 가 있으면 자식의 환경 변수 전체로 쓴다 (업데이트가 `GIT_TERMINAL_PROMPT=0` 을 줄 때)."""
    from app.ai.runner import _kill_tree

    kw: dict = {}
    if env is not None:
        kw["env"] = env
    if sys.platform == "win32":
        kw["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        kw["start_new_session"] = True
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **kw)
    deadline = time.monotonic() + timeout
    out, err = bytearray(), bytearray()
    readers = [threading.Thread(target=_drain, args=(proc.stdout, out), daemon=True), threading.Thread(target=_drain, args=(proc.stderr, err), daemon=True)]
    for t in readers:
        t.start()

    def finish() -> None:
        give_up = time.monotonic() + 2  # 한정: 파이프를 쥔 손자가 남아 있으면 읽기 스레드를 버린다 (둘을 합쳐 2초)
        for t in readers:
            t.join(max(give_up - time.monotonic(), 0))
        for t, stream in zip(readers, (proc.stdout, proc.stderr)):
            if not t.is_alive():  # 읽기가 끝난 파이프만 닫는다 (읽는 스레드가 쥔 파이프의 close() 는 그 스레드를 기다리며 멈출 수 있다)
                try:
                    stream.close()
                except OSError:
                    pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass

    try:
        _wait_exit(proc, timeout)
        for t in readers:  # 자식은 끝났는데 손자가 파이프를 쥐고 있을 수 있다: 남은 시간까지만 기다린다
            t.join(max(deadline - time.monotonic(), 0.2))
        if any(t.is_alive() for t in readers):
            _kill_tree(proc)  # 자식은 아직 회수하지 않았다(좀비): 프로세스 그룹 번호가 재사용되지 않는다
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        finish()
        raise
    except BaseException:
        _kill_tree(proc)
        finish()
        raise
    finish()
    return proc.returncode, bytes(out).decode("utf-8", "replace"), bytes(err).decode("utf-8", "replace")


# 색 지정(`ESC [31m`)·창 제목(`ESC ] … BEL`, 같은 줄 200자 안에서 끝날 때만 통째로)·두 글자 이스케이프를 뺀다 (뒤의 `[31m` 이 남지 않게).
# 끝나지 않은 창 제목은 줄을 넘어 먹지 않고 머리(`ESC ] 0;`)만 뺀다 (버전 줄이 사라지지 않게)
_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b\n]{0,200}(?:\x07|\x1b\\)|\x1b\](?:\d{1,4};)?|\x1b[@-Z\\-_]|\x9b[0-?]*[ -/]*[@-~]")


def _clean_version_text(out: str) -> str:
    """색·제어 이스케이프 순서를 통째로 지우고, 남은 제어 문자(NUL·`\\r` …)와 보이지 않는 글자를 뺀다 (줄바꿈만 남긴다)."""
    out = _ANSI.sub("", out)
    return "".join(ch for ch in out if ch == "\n" or ch.isprintable())


def _check_claude(settings: Settings, timeout: float = 30) -> Check:
    name = settings.claude_cmd[0] if settings.claude_cmd else ""
    exe = shutil.which(name) if name else None
    if exe is None:
        return ("Claude CLI", josa("'" + name + "'", "을/를") + f" 찾을 수 없어요. 설치하고 PATH 를 확인해 주세요.", "")
    try:
        code, out = run_bounded([exe, *settings.claude_cmd[1:], "--version"], timeout)
    except subprocess.TimeoutExpired:
        return ("Claude CLI", f"확인 못 함: --version 이 {timeout:g}초 안에 끝나지 않았어요.", "")
    except (OSError, subprocess.SubprocessError) as e:
        return ("Claude CLI", f"--version 을 실행하지 못했어요 ({e}).", "")
    if code != 0:
        return ("Claude CLI", f"--version 이 실패했어요 (종료 코드 {code}).", "")
    lines = [ln.strip() for ln in _clean_version_text(out).splitlines() if ln.strip()]
    first = lines[0] if lines else ""
    return ("Claude CLI", None, first[:VERSION_LINE_MAX] if first else exe)


def _check_transcriber(settings: Settings) -> Check:
    t = transcribe.get(settings)
    if settings.transcriber == "none":
        return ("음성 받아쓰기", None, ontology.CHECK_OFF)
    if not t.available():
        return ("음성 받아쓰기", t.label(), "")
    return ("음성 받아쓰기", None, t.label())


def _check_pdf(settings: Settings) -> Check:
    """제안서 PDF 만들기 (베타 AJ): 쓸 변환 프로그램. 없어도 문제는 아니다 (PDF 버튼이 보이지 않을 뿐)."""
    from app import pdf_export

    return ("PDF 만들기", None, pdf_export.describe(settings))


def _check_skills() -> Check:
    """제안서 작성 지침(스킬) 파일: 읽은 개수와 건너뛴 파일. 틀린 파일은 그 지침만 쓰지 않는다 (제안서 만들기는 된다)."""
    from app.ai import skills

    found, problems = skills.load_skills()
    if problems:
        return ("작성 지침(스킬)", "읽지 못한 파일: " + "; ".join(problems), f"{len(found)}개 읽음")
    return ("작성 지침(스킬)", None, f"{len(found)}개")


def _check_pptx(settings: Settings) -> Check:
    """PPT 만들기: 빈 서식으로 한 장짜리 파일을 데이터 폴더에 써 보고 다시 읽는다 (베타 AC).
    문서 보안(DRM)·백신이 .pptx 를 바꾸거나 막으면 여기서 드러난다."""
    import zipfile

    try:
        from app.pptx_template import blank_presentation

        prs = blank_presentation()
        prs.slides.add_slide(prs.slide_layouts[6])
    except Exception as e:  # noqa: BLE001
        return ("PPT 만들기", f"빈 서식을 열지 못했어요 ({type(e).__name__}).", "")
    folder = settings.decks_dir
    probe = folder / ".check-pptx.pptx"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        prs.save(probe)
        ok = zipfile.is_zipfile(probe)
    except OSError as e:
        return ("PPT 만들기", f"데이터 폴더에 PPT 파일을 쓰지 못했어요 ({type(e).__name__}).", "")
    finally:
        try:
            probe.unlink(missing_ok=True)
        except OSError:
            pass
    if not ok:
        return ("PPT 만들기", "쓴 PPT 파일을 다시 읽을 수 없어요. 문서 보안(DRM)이나 백신이 파일을 바꾸고 있을 수 있어요.", "")
    return ("PPT 만들기", None, "빈 서식으로 써 보고 다시 읽음")


def _check_cert(settings: Settings) -> Check | None:
    crt, key = settings.ssl_certfile, settings.ssl_keyfile
    if not crt and not key:
        return None
    if not crt or not key:
        return ("인증서", "ssl_certfile 과 ssl_keyfile 을 둘 다 적어야 해요.", "")
    for p in (crt, key):
        if not Path(p).is_file():
            return ("인증서", f"파일이 없어요: {p}", "")
    try:
        ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER).load_cert_chain(crt, key)
    except (ssl.SSLError, OSError) as e:
        return ("인증서", f"인증서와 키를 읽을 수 없어요 ({e}).", "")
    left = _cert_days_left(Path(crt))
    if left is not None and left < CERT_WARN_DAYS:
        when = "이미 지났어요" if left < 0 else f"{left}일 남았어요"
        return ("인증서", f"서버 인증서 만료가 {when}. make-cert --overwrite 로 다시 만들고 서버를 다시 시작해 주세요 (발급자 ca.crt 는 그대로라 기기에 다시 설치하지 않아도 돼요).", "")
    return ("인증서", None, str(crt) + (f" · {left}일 남음" if left is not None else ""))


CERT_WARN_DAYS = 60


def _cert_days_left(crt: Path) -> int | None:
    """서버 인증서(파일의 첫 인증서)의 남은 날. 읽지 못하면 None."""
    try:
        from datetime import datetime, timezone

        from cryptography import x509

        cert = x509.load_pem_x509_certificate(crt.read_bytes())
        return (cert.not_valid_after_utc - datetime.now(timezone.utc)).days
    except Exception:  # noqa: BLE001 - 점검은 다른 줄을 막지 않는다
        return None


def _check_port(settings: Settings) -> Check:
    s = socket.socket(socket.AF_INET6 if ":" in settings.host else socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform != "win32":  # Windows 에서는 이 옵션이 이중 사용을 허용해 버린다
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((settings.host, settings.port))
    except PermissionError:
        return ("포트", f"포트 {settings.port}을 열 수 없어요 (다른 프로그램이 쓰고 있거나 권한이 없어요).", "")
    except OSError as e:
        if isinstance(e, socket.gaierror):
            return ("포트", f"주소 {settings.host} 를 쓸 수 없어요 ({e}).", "")
        return ("포트", f"포트 {settings.port}을 다른 프로그램이 쓰고 있어요 (서버가 이미 실행 중이면 정상이에요).", "")
    finally:
        s.close()
    return ("포트", None, f"{settings.host}:{settings.port} 사용 가능")


# 점검 항목마다 "무슨 점검인지"와 "문제가 있을 때 할 일" (관리자 시스템 화면과 `python -m app.cli check` 가 같은 항목·같은 말을 쓴다)
CHECK_INFO: dict[str, tuple[str, str]] = {
    "설정 파일 읽기": ("config.toml 을 읽어 서버 설정을 불러와요.", "config.toml 의 문법과 항목 이름을 config.example.toml 과 견주어 고치세요."),
    "Python 버전": (f"솔박스는 Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} 이상에서 돌아가요.", f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} 이상을 설치하고 가상환경을 다시 만들어 주세요."),
    "데이터 폴더": ("데이터베이스·올린 파일·지식 사본이 저장되는 폴더이고, 서버가 쓸 수 있어야 해요.", "config.toml 의 data_dir 경로와 그 폴더의 쓰기 권한(서버를 돌리는 계정)을 확인해 주세요."),
    "데이터베이스": ("모든 기록이 든 app.db 파일을 열 수 있는지 봐요.", "파일이 손상됐으면 서버를 멈추고 최근 백업으로 복원해 주세요 (운영 가이드의 복원 항목)."),
    "지식 폴더": ("AI 가 읽는 지식 사본 폴더예요 (원본은 데이터베이스예요).", "python -m app.cli rebuild-knowledge 로 데이터베이스에서 다시 만들어 주세요."),
    "Claude CLI": ("AI 작업이 부르는 Claude 명령을 실행할 수 있는지 봐요.", "Claude CLI 를 설치하고 PATH 를 확인한 뒤, 서버 계정으로 claude 를 한 번 실행해 로그인해 주세요."),
    "음성 받아쓰기": ("음성 파일을 글자로 바꾸는 선택 기능이에요. 꺼 두어도 다른 기능에는 영향이 없어요.",
                 "쓰려면 config.toml 의 transcriber 를 켜고 python -m app.cli stt-setup 으로 모델을 받은 뒤 서버를 다시 시작해 주세요."),
    "PPT 만들기": ("제안서 PPT 를 만들 수 있는지 봐요 (빈 서식으로 한 장을 데이터 폴더에 써 보고 다시 읽어요).",
                "문서 보안(DRM)·백신이 데이터 폴더의 .pptx 파일을 바꾸거나 막지 않도록 데이터 폴더를 예외로 등록해 달라고 전산 담당에게 요청해 주세요."),
    "PDF 만들기": ("제안서 PPT 를 PDF(미리보기·고객 전달용)로 바꿀 프로그램을 봐요. 없어도 다른 기능에는 영향이 없고 PDF 버튼만 보이지 않아요.",
                 "쓰려면 서버 PC 에 PowerPoint 또는 LibreOffice 를 설치해 주세요. 서비스 계정에서 PowerPoint 가 열리지 않으면 config.toml 에 pdf_converter = \"libreoffice\" 를 적어 주세요."),
    "작성 지침(스킬)": ("제안서 구성안을 만들 때 AI 가 고르는 작성 지침 파일(app/ai/skills/*.md)을 읽을 수 있는지 봐요. 틀린 파일은 그 지침만 쓰지 않아요.",
                   "읽지 못한 파일의 머리말(name·kind·when)과 본문 길이를 고치거나, 저장소의 원래 파일로 되돌리세요 (시스템 업데이트)."),
    "인증서": ("HTTPS 접속에 쓰는 인증서와 키 파일을 읽을 수 있는지 봐요.", "python -m app.cli make-cert 로 다시 만들거나 config.toml 의 ssl_certfile·ssl_keyfile 경로를 고치세요."),
    "포트": ("서버가 접속을 받을 주소와 포트를 쓸 수 있는지 봐요.", "다른 프로그램이 같은 포트를 쓰고 있으면 config.toml 의 port 를 바꾸거나 그 프로그램을 끄세요."),
}


def describe(name: str) -> tuple[str, str]:
    """(점검 뜻, 문제일 때 할 일). 모르는 항목은 빈 글."""
    return CHECK_INFO.get(name, ("", ""))


def format_lines(results: list[Check]) -> list[str]:
    """명령줄 `check` 의 출력 줄들. 첫 줄은 항목마다 "이름: 정상 (…)" / "이름: 문제: …", 그 밑에 뜻과 (문제일 때) 할 일."""
    lines = []
    for name, problem, detail in results:
        meaning, todo = describe(name)
        if problem is None:
            lines.append(f"{name}: 정상" + (f" ({detail})" if detail else ""))
        else:
            lines.append(f"{name}: 문제: {problem}")
        if meaning:
            lines.append(f"  뜻: {meaning}")
        if problem is not None and todo:
            lines.append(f"  할 일: {todo}")
    return lines


def run_checks(load: Callable[[], Settings], skip_port: bool = False, claude_timeout: float = 30) -> list[Check]:
    """점검 결과 목록. 설정을 읽지 못하면 그 한 줄만 돌려준다. 서버를 띄우거나 데이터를 바꾸지 않는다."""
    try:
        settings = load()
    except SystemExit as e:
        return [("설정 파일 읽기", str(e.code).strip() or "읽을 수 없어요.", "")]
    results: list[Check] = [("설정 파일 읽기", None, "")]
    results.append(_check_python())
    results.append(_check_data_dir(settings))
    results.append(_check_db(settings))
    results.append(_check_knowledge(settings))
    results.append(_check_claude(settings, claude_timeout))
    results.append(_check_transcriber(settings))
    results.append(_check_pptx(settings))
    results.append(_check_pdf(settings))
    results.append(_check_skills())
    cert = _check_cert(settings)
    if cert is not None:
        results.append(cert)
    if skip_port:  # 서버가 이미 그 포트로 이 화면을 보내고 있다: 새로 열어 보지 않고 쓰는 중이라고 알린다
        results.append(("포트", None, f"{settings.host}:{settings.port} 에서 이 서버가 응답하는 중이에요"))
    else:
        results.append(_check_port(settings))
    return results
