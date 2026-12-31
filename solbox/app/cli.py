"""관리용 명령줄: python -m app.cli create-admin ..."""
from __future__ import annotations

import argparse
import getpass
import sys
import time
from pathlib import Path

from contextlib import contextmanager

from sqlalchemy import select

from app import backup, card_lookup, card_pending, certs, ontology, research, transcribe, visibility
from app.config import load_settings
from app.db import Base, make_engine, make_session_factory
from app.knowledge import KnowledgeMirror
from app.migrate import run_startup_migrations
from app.models import User
from app.security import PASSWORD_RULE, hash_password, password_problem
from app.system import folder_size, format_lines, human_size, run_checks


def create_admin(session_factory, username: str, name: str, password: str) -> None:
    if problem := password_problem(password, username):  # 웹과 같은 비밀번호 규칙 (security.password_problem)
        raise SystemExit(f"비밀번호가 규칙에 맞지 않아 계정을 만들지 않았어요: {problem}\n규칙: 비밀번호는 {PASSWORD_RULE}")
    with session_factory() as db:
        if db.query(User).filter_by(username=username).first():
            raise SystemExit(f"이미 있는 아이디예요: {username}")
        db.add(User(username=username, name=name, password_hash=hash_password(password), role="admin"))
        db.commit()


def _backup_command(verify_folder: str | None) -> None:
    if verify_folder is not None:
        problems = backup.verify(Path(verify_folder))
        if problems:
            print("백업에 문제가 있어요:")
            for p in problems:
                print(f"- {p}")
            raise SystemExit(1)
        print("이상 없음")
        return
    settings = load_settings()
    try:
        path = backup.run_backup(settings)
    except FileNotFoundError:
        raise SystemExit(f"데이터베이스 파일이 없어요: {settings.db_path}") from None
    print(f"백업했어요: {path} ({human_size(folder_size(path))})")


def _make_cert_command(hosts: list[str], out: str, overwrite: bool, new_ca: bool = False) -> None:
    had_ca = (Path(out) / "ca.crt").is_file()
    try:
        crt, key = certs.make_self_signed(Path(out), hosts, overwrite=overwrite, new_ca=new_ca)
    except FileExistsError as e:
        raise SystemExit(f"이미 있는 파일이에요: {e}\n덮어쓰려면 --overwrite 를 붙이세요.") from None
    except ValueError as e:
        raise SystemExit(str(e)) from None
    print(f"인증서를 만들었어요: {crt}")
    print("config.toml 에 아래 두 줄을 넣어 주세요.")
    print(f'ssl_certfile = "{crt.resolve().as_posix()}"')
    print(f'ssl_keyfile = "{key.resolve().as_posix()}"')
    ca = (Path(out) / "ca.crt").resolve()
    if had_ca and not new_ca:
        print(f"발급자 인증서는 전에 만든 것을 그대로 썼어요: {ca}")
        print("이미 이 발급자를 신뢰로 설치한 PC·휴대폰은 다시 설치하지 않아도 돼요.")
    else:
        print(f"직원 PC·휴대폰에는 이 발급자 인증서를 한 번 신뢰로 설치해 주세요: {ca}")
        print("(서버가 켜져 있으면 https://<접속 주소>:<포트>/ca.crt 에서도 받을 수 있어요. 운영가이드 4장)")
    print(f"서버 인증서 유효기간은 {certs.SERVER_DAYS}일이에요. 만료 전에 --overwrite 로 다시 만들어 주세요 (점검 명령이 60일 전부터 알려 줘요).")


def _check_command() -> None:
    results = run_checks(load_settings)
    for line in format_lines(results):  # 관리자 시스템 화면과 같은 항목·같은 말 (app.system.CHECK_INFO)
        print(line)
    problems = sum(1 for _, problem, _ in results if problem is not None)
    if problems:
        print(f"문제가 {problems}개 있어요.")
        raise SystemExit(1)
    print("모두 정상이에요.")


# ---------- 명함 확인·질문 리서치 (2026-12-16 MCP 서버를 없애며 옮겨 온 명령) ----------

AI_OFF = "솔박스 서버의 AI 처리기가 꺼져 있어(config.toml 의 ai_worker_enabled) 리서치를 의뢰할 수 없어요."


@contextmanager
def _as_user(session_factory, username: str, write: bool = False):
    """실행 계정(--user)으로 세션을 연다. 읽기는 웹 GET 과 같은 팀 보기 범위, 쓰기는 고친 사람을 남긴다 (웹의 require_user 와 같다)."""
    name = (username or "").strip()
    with session_factory() as db:
        user = db.scalar(select(User).where(User.username == name)) if name else None
        if user is None:
            raise SystemExit(f"솔박스에 없는 아이디예요: {name}")
        if not user.is_active:
            raise SystemExit(f"사용이 중지된 계정이에요: {name}")
        if write:
            db.info["user_id"] = user.id
        elif (viewer := visibility.viewer_of(user)) is not None:
            db.info[visibility.VIEWER_KEY] = viewer
        yield db, user


NO_USER = ("--user <솔박스 아이디> 를 적어 주세요. 이 PC 에서 늘 같은 사람이 쓰면 config.toml 에 "
           'cli_user = "<본인 아이디>" 를 넣어 생략할 수 있어요.')


def _resolve_user(settings, given: str | None) -> str:
    """--user 와 설정의 cli_user 를 맞춘다. cli_user 가 있으면 그 아이디로만 실행한다 (비밀번호 없는 --user 로 남의 아이디를 쓰지 못하게).
    기본값은 설정 파일에서만 오고 환경 변수로는 바꾸지 않는다."""
    fixed = settings.cli_user
    name = (given or "").strip()
    if not name:
        if not fixed:
            raise SystemExit(NO_USER)
        return fixed
    if fixed and name != fixed:
        raise SystemExit(f"이 PC 의 명령줄 계정은 설정 파일(cli_user)에서 '{fixed}' 로 정해져 있어요. 다른 아이디({name})로는 실행할 수 없어요.")
    return name


def _contact_find(session_factory, args) -> None:
    with _as_user(session_factory, args.user) as (db, _user):
        try:
            print(card_lookup.find_contact(db, args.name, args.company, args.phone, args.email))
        except card_lookup.LookupProblem as e:
            raise SystemExit(str(e)) from None


def _contact_history(session_factory, args) -> None:
    with _as_user(session_factory, args.user) as (db, _user):
        try:
            print(card_lookup.contact_history(db, args.kind, args.id, args.limit))
        except card_lookup.LookupProblem as e:
            raise SystemExit(str(e)) from None


def _research_ask(session_factory, settings, args) -> None:
    if not settings.ai_worker_enabled:
        raise SystemExit(AI_OFF)
    with _as_user(session_factory, args.user, write=True) as (db, user):
        try:
            report = research.start_question(db, user.id, args.topic, args.question or [], args.due or "", via=research.QUESTION_VIA_CLI,
                                             internal_domains=settings.research_internal_domains)
        except research.QuestionProblem as e:
            raise SystemExit(str(e)) from None
        req = report.request or {}
        print(f"질문 리서치를 의뢰했어요: [리서치 보고서 #{report.id}] {req.get('topic', '')}" + (f" (기한 {req['due']})" if req.get("due") else ""))
        for i, q in enumerate(req.get("questions") or [], start=1):
            print(f"{i}. {q}")
        print("서버의 AI 가 웹에서 조사해요 (앞에 다른 AI 작업이 있으면 그 뒤에 시작해요). 솔박스 서버가 켜져 있어야 해요.")
        print(f"결과는 웹 화면 리서치에서 보세요: {ontology.detail_url('research_run', report.run_id)}#answers")


def _card_pending(session_factory, args) -> None:
    with _as_user(session_factory, args.user) as (db, _user):
        print(card_pending.list_pending(db, args.limit))


def _card_done(session_factory, args) -> None:
    with _as_user(session_factory, args.user, write=True) as (db, user):
        try:
            print(card_pending.mark_done(db, user.username, args.id, args.outcome))
        except card_pending.PendingProblem as e:
            raise SystemExit(str(e)) from None


def _candidates_undo(session_factory, settings) -> None:
    from app import candidates
    from app.routers.research import _resync

    with session_factory() as db:
        ids = candidates.undo_move(db, None)
        _resync(db, KnowledgeMirror(settings.knowledge_dir), ids)
    print(f"솔루션으로 되돌렸어요: {len(ids)}건" if ids else "되돌릴 것이 없어요.")


def _configure_console() -> None:
    """한글을 못 쓰는 콘솔(Windows cp949 등)이나 파일로 돌릴 때 출력이 글자 오류로 끊기지 않게, 못 쓰는 글자는 ?로 바꿔 쓴다.
    표준 라이브러리의 `reconfigure` 만 쓴다 (코드 페이지는 바꾸지 않는다). 없는 스트림은 그대로 둔다."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def _error_text(e: transcribe.TranscribeError) -> str:
    """사용자용 안내 뒤에 관리자용 원인을 붙인다 (명령줄은 서버 PC 관리자가 본다)."""
    cause = getattr(e, "cause", "")
    return f"{e}\n원인: {cause}" if cause and cause not in str(e) else str(e)


def _stt_engine(settings) -> transcribe.Transcriber:
    """받아쓰기 명령은 설정의 `transcriber` 값과 상관없이 faster-whisper 로 점검한다 (켜기 전에 먼저 확인할 수 있게)."""
    return transcribe.TRANSCRIBERS["faster-whisper"].from_settings(settings)


def _stt_setup_command() -> None:
    settings = load_settings()
    engine = _stt_engine(settings)
    try:
        engine.prepare_model(print)
        print(engine.self_test())
    except transcribe.TranscribeError as e:
        raise SystemExit(_error_text(e)) from None
    print(f"준비가 끝났어요. 모델은 {settings.models_dir} 에 있어요.")
    if settings.transcriber != "faster-whisper":
        print('받아쓰기를 쓰려면 config.toml 에 transcriber = "faster-whisper" 를 적고 서버를 다시 시작해 주세요.')
    print("실제 녹음으로 속도를 보려면: python -m app.cli stt-test <음성 파일>")


def _stt_test_command(audio: str) -> None:
    path = Path(audio)
    if not path.is_file():
        raise SystemExit(f"음성 파일을 찾을 수 없어요: {path}")
    settings = load_settings()
    engine = _stt_engine(settings)
    if not engine.available():
        raise SystemExit(engine.label())
    steps = [10]

    def show(fraction: float) -> None:
        pct = int(fraction * 100)
        if pct >= steps[0]:
            print(f"진행 {pct}%", flush=True)
            steps[0] = (pct // 10 + 1) * 10

    started = time.monotonic()
    try:
        text = transcribe.run(engine, path, on_progress=show)
    except transcribe.TranscribeError as e:
        raise SystemExit(_error_text(e)) from None
    elapsed = time.monotonic() - started
    print(text or "(받아쓴 글이 없어요)")
    print(f"\n모델: {engine.label()}")
    minutes, seconds = divmod(int(elapsed), 60)
    print("걸린 시간: " + (f"{minutes}분 {seconds}초" if minutes else f"{seconds}초"))
    audio_s = engine.last_audio_seconds
    if audio_s and elapsed > 0:
        print(f"음성 길이: 약 {audio_s / 60:.1f}분, 속도: {audio_s / elapsed:.1f}배 (음성 {audio_s / elapsed:.1f}분을 실제 1분에)")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("create-admin", help="관리자 계정 만들기")
    p.add_argument("--username", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--password", help="생략하면 입력창에서 두 번 입력받는다")
    sub.add_parser("rebuild-knowledge", help="knowledge 폴더를 DB 기준으로 다시 만들기")
    p = sub.add_parser("backup", help="app.db, uploads, decks, reports 를 백업 폴더에 복사하기")
    p.add_argument("--verify", metavar="폴더", help="백업을 만들지 않고 이 백업 폴더를 점검한다")
    p = sub.add_parser("make-cert", help="HTTPS 인증서 만들기 (자체 발급자 ca.crt + 서버 인증서)")
    p.add_argument("--host", action="append", required=True, help="접속 주소(IP 또는 이름). 여러 번 쓸 수 있고 첫 항목이 대표 이름이 된다")
    p.add_argument("--out", default="certs", help="저장할 폴더 (기본 certs)")
    p.add_argument("--overwrite", action="store_true", help="이미 있는 서버 인증서를 덮어쓴다 (발급자 ca.crt 는 그대로 다시 쓴다)")
    p.add_argument("--new-ca", action="store_true", help="발급자 인증서(ca.crt)도 새로 만든다 (모든 PC·휴대폰에 다시 설치해야 한다)")
    sub.add_parser("stt-setup", help="음성 받아쓰기 모델을 data_dir/models 에 받고 점검하기 (인터넷 필요, 처음 한 번)")
    p = sub.add_parser("stt-test", help="음성 파일 하나를 받아써서 글·걸린 시간·속도 보기")
    p.add_argument("audio", metavar="음성파일")
    sub.add_parser("check", help="설치 상태 점검 (서버를 띄우거나 데이터를 바꾸지 않는다)")
    p = sub.add_parser("contact-find", help="명함 확인: 이름·회사·전화·이메일로 고객·파트너·담당자와 활동 기록 찾기 (읽기만)")
    p.add_argument("--user", help="솔박스 아이디 (이 사람의 팀 보기 범위로 찾는다). 설정의 cli_user 가 있으면 생략 가능")
    p.add_argument("--name", default="", help="이름")
    p.add_argument("--company", default="", help="회사(소속)")
    p.add_argument("--phone", default="", help="전화")
    p.add_argument("--email", default="", help="이메일")
    p = sub.add_parser("contact-history", help="고객·파트너·담당자 한 건의 활동 기록 (최근 순, 읽기만)")
    p.add_argument("--user", help="솔박스 아이디 (이 사람의 팀 보기 범위로 보인다). 설정의 cli_user 가 있으면 생략 가능")
    p.add_argument("kind", help="고객·파트너·담당자")
    p.add_argument("id", type=int, help="[# 번호]")
    p.add_argument("--limit", type=int, default=card_lookup.HISTORY_LIMIT)
    p = sub.add_parser("research-ask", help="질문 리서치 의뢰: 서버의 AI 가 웹에서 질문별로 조사한다 (서버가 켜져 있어야 함)")
    p.add_argument("--user", required=True, help="의뢰하는 사람의 솔박스 아이디")
    p.add_argument("--topic", required=True, help="주제")
    p.add_argument("--question", action="append", required=True, help=f"질문 (여러 번 쓸 수 있다, 최대 {research.QUESTION_MAX_COUNT}개)")
    p.add_argument("--due", default="", help="기한 YYYY-MM-DD (생략 가능)")
    p = sub.add_parser("card-pending", help="명함 수신함 등록 대기 목록 (가린 전화·이메일, 같은 사람·회사 후보, 등록 구분 제안; 읽기만)")
    p.add_argument("--user", help="솔박스 아이디 (이 사람의 팀 보기 범위로 찾는다). 설정의 cli_user 가 있으면 생략 가능")
    p.add_argument("--limit", type=int, default=card_pending.LIST_LIMIT, help=f"최대 {card_pending.LIST_MAX}")
    p = sub.add_parser("card-done", help="등록 대기 명함 한 장 처리 표시: 등록함(웹에서 등록한 뒤) 또는 넘김. 명함 내용을 지운다")
    p.add_argument("--user", required=True, help="처리한 사람의 솔박스 아이디")
    p.add_argument("id", type=int, help="[대기 # 번호]")
    p.add_argument("outcome", help="등록함 또는 넘김")
    sub.add_parser("candidates-undo", help="리서치 자료로 옮긴 것을 모두 솔루션으로 되돌리기 (웹의 리서치 › 리서치 자료 › 옮기기와 같다)")
    _configure_console()
    args = parser.parse_args(argv)
    if args.cmd == "make-cert":
        _make_cert_command(args.host, args.out, args.overwrite, args.new_ca)
        return
    if args.cmd == "stt-setup":
        _stt_setup_command()
        return
    if args.cmd == "stt-test":
        _stt_test_command(args.audio)
        return
    if args.cmd == "check":
        _check_command()
        return
    if args.cmd == "backup":
        _backup_command(args.verify)
        return

    password = None
    if args.cmd == "create-admin":
        password = args.password
        if password is None:
            password = getpass.getpass("비밀번호: ")
            if password != getpass.getpass("비밀번호 확인: "):
                raise SystemExit("비밀번호가 일치하지 않아요.")

    settings = load_settings()
    if hasattr(args, "user"):  # 명함 확인·리서치 의뢰·명함 수신함 명령: 설정의 cli_user 와 맞춘 실행 계정 (DB 를 열기 전에 거절)
        args.user = _resolve_user(settings, args.user)
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    engine = make_engine(settings.db_path)
    Base.metadata.create_all(engine)
    run_startup_migrations(engine, settings.db_path)
    session_factory = make_session_factory(engine)
    try:
        if args.cmd == "contact-find":
            _contact_find(session_factory, args)
        elif args.cmd == "contact-history":
            _contact_history(session_factory, args)
        elif args.cmd == "research-ask":
            _research_ask(session_factory, settings, args)
        elif args.cmd == "card-pending":
            _card_pending(session_factory, args)
        elif args.cmd == "card-done":
            _card_done(session_factory, args)
        elif args.cmd == "candidates-undo":
            _candidates_undo(session_factory, settings)
        elif args.cmd == "rebuild-knowledge":
            with session_factory() as db:
                KnowledgeMirror(settings.knowledge_dir).rebuild_all(db, settings.uploads_dir)
            print(f"knowledge 폴더를 다시 만들었어요: {settings.knowledge_dir}")
        else:
            create_admin(session_factory, args.username, args.name, password)
            print(f"관리자 계정을 만들었어요: {args.username}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
