"""설정 파일(TOML) 읽기."""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

from app.transcribe import MODEL_NAMES, TRANSCRIBERS, whisper_languages


@dataclass
class Settings:
    data_dir: Path
    secret_key: str
    host: str = "127.0.0.1"
    port: int = 8443
    ssl_certfile: str | None = None
    ssl_keyfile: str | None = None
    claude_cmd: list[str] = field(default_factory=lambda: ["claude"])
    ai_concurrency: int = 1
    ai_timeout_s: int = 600
    research_timeout_s: int = 1800
    cowork_web_timeout_s: int = 600
    ai_worker_enabled: bool = True
    scheduler_enabled: bool = True
    max_upload_mb: int = 100
    backup_dir: Path | None = None
    backup_keep_days: int = 14
    # 본부 영업기회 자동 가져오기 (2026-12-10): SAP 받기 작업(scripts/sap_sync.ps1)이 엑셀을 놓는 폴더. 비우면 data_dir/dept_inbox
    dept_inbox_dir: Path | None = None
    # 명함 수신함 가져오기 (2026-12-15, app/card_inbox.py): 바깥 수신함 주소 (https://card-inbox.<계정>.workers.dev). 비우면 꺼짐.
    # 토큰은 여기 적지 않고 Windows 자격 증명 관리자(일반 자격 증명 'SolBox/card-inbox')에 둔다
    card_inbox_url: str = ""
    card_inbox_interval_min: int = 10
    # 명령줄 실행 계정 (2026-12-17, app/cli.py): 이 PC 에서 명령줄을 쓰는 사람의 솔박스 아이디. 적으면 contact-find·contact-history·
    # card-pending 의 --user 를 생략할 수 있고, 모든 --user 명령이 이 아이디로만 실행된다 (다른 아이디를 주면 거절).
    # 환경 변수·명령 인자로는 바꿀 수 없고 이 설정 파일에서만 바꾼다. 비우면 지금처럼 --user 를 꼭 적는다.
    cli_user: str = ""
    research_internal_domains: list[str] = field(default_factory=list)  # 질문 리서치가 거절할 사내 도메인 (예: ["corp.example.test"]). 사설 IP·localhost·.local 등은 늘 거절
    transcriber: str = "none"
    transcribe_model: str = "small"
    transcribe_language: str = "ko"
    transcribe_threads: int = 0
    transcribe_max_minutes: int = 120
    transcribe_chunk_minutes: int = 10
    deck_background: Path | None = None  # 제안서 PPT 본문 장에 까는 배경 그림 (없으면 옅은 회색 바탕, 표지에는 깔지 않는다)
    deck_logo: Path | None = None  # 제안서 표지(와 deck_logo_small 이 없으면 본문 장 머리)의 회사 로고 그림. 저장소에 올리지 않는다
    deck_logo_small: Path | None = None  # 본문 장 머리의 작은 로고 (슬로건 없는 로고). 없으면 deck_logo 를 작게 쓴다
    deck_logo_white: Path | None = None  # 짙은 표지에 쓰는 흰색 로고. 없으면 deck_logo 에서 자동으로 만든다 (흰 바탕 투명, 글자 흰색, 빨강 유지)
    deck_company: str = ""  # 표지 "제안" 칸에서 팀 이름 앞에 붙는 회사 이름 (예: kt engineering)
    deck_company_aliases: list[str] = field(default_factory=list)  # 회사 이름의 다른 표기 (보통 비워 둔다: 영문과 한글 표기는 deck_company 에서 저절로 만든다, app/our_name.py)
    proposal_review: bool = True  # 구성안을 만든 뒤 AI가 한 번 더 검토해 고친다 (AI 호출이 한 번 늘어 1분쯤 더 걸린다)
    proposal_skills: bool = True  # 구성안을 만들기 전에 AI가 작성 지침(app/ai/skills/*.md)을 골라 적용한다 (짧은 AI 호출이 한 번 는다)
    proposal_past: bool = True  # 제안을 만드는 AI 가 지난 제안의 방향과 장 순서를 참고한다 (app/past_proposals.py)
    pdf_converter: str = "auto"  # 제안서 PDF: auto | powerpoint | libreoffice | none (app/pdf_export.py)
    soffice_path: str | None = None  # LibreOffice soffice 실행 파일 (비우면 PATH·흔한 설치 경로에서 찾는다)
    # 한 PC 에 솔박스를 둘(운영·베타) 띄울 때 (2026-11-27). 브라우저 쿠키는 포트를 가리지 않으므로 로그인 쿠키 이름을 달리해야
    # 한쪽에 로그인해도 다른 쪽 로그인이 풀리지 않는다. instance_label 은 모든 화면 로고 옆·창 제목에 보이는 표시 (예: "베타")
    # 서버 시작 (2026-12-14): 지식 사본 다시 만들기를 포트를 연 뒤 뒤에서 한다 (시험은 끄고 시작 안에서 바로 한다).
    # 자료 파일 하나의 글 읽기는 extract_timeout_s 초까지만 기다린다 (DRM·깨진 파일로 멈추지 않게).
    knowledge_rebuild_background: bool = True
    extract_timeout_s: int = 60
    session_cookie: str = "session"
    instance_label: str = ""

    def __post_init__(self) -> None:
        if self.backup_dir is None:
            self.backup_dir = self.data_dir.parent / "backups"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def uploads_dir(self) -> Path:
        return self.data_dir / "uploads"

    @property
    def knowledge_dir(self) -> Path:
        return self.data_dir / "knowledge"

    @property
    def research_work_dir(self) -> Path:
        return self.data_dir / "research_work"

    @property
    def cowork_web_work_dir(self) -> Path:
        return self.data_dir / "cowork_web_work"

    @property
    def intake_work_dir(self) -> Path:
        return self.data_dir / "intake_work"

    @property
    def contract_work_dir(self) -> Path:
        """계약서 올리기의 작업 폴더: 계약서에서 읽은 글을 AI 작업이 끝날 때까지만 둔다 (원본 파일은 글을 읽은 뒤 바로 지운다)."""
        return self.data_dir / "contract_work"

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def decks_dir(self) -> Path:
        return self.data_dir / "decks"

    @property
    def reports_dir(self) -> Path:
        return self.data_dir / "reports"


# 없앤 기능의 설정 키: 회사 PC 의 config.toml 에 남아 있어도 "알 수 없는 설정 키" 로 멈추지 않고 무시한다.
# mcp_switch_owner: MCP 쓰기 스위치 (2026-12-15 추가, 2026-12-16 MCP 서버와 함께 없앰).
RETIRED_KEYS = ("mcp_switch_owner",)


def _bad(key: str, why: str) -> SystemExit:
    return SystemExit(f"설정 파일의 '{key}' 값이 올바르지 않아요: {why}")


def _check_transcribe_settings(raw: dict, config_path: Path, models_dir: Path) -> None:
    """음성 받아쓰기 설정을 검사한다. 모델이 폴더 경로면 설정 파일 기준 절대 경로로 바꿔 둔다."""
    if "transcribe_model" in raw:
        model = raw["transcribe_model"]
        if not isinstance(model, str) or not model.strip():
            raise _bad("transcribe_model", f"{model!r} (모델 이름이나 모델 폴더 경로를 글로 적어 주세요)")
        model = model.strip()
        if model not in MODEL_NAMES:
            if not any(c in model for c in "/\\") and not model.startswith((".", "~")):
                raise _bad("transcribe_model", f"{model!r}\n쓸 수 있는 이름: {', '.join(MODEL_NAMES)} 또는 모델 폴더 경로")
            folder = Path(model).expanduser()
            if not folder.is_absolute():
                folder = config_path.resolve().parent / folder
            model = str(folder)
        raw["transcribe_model"] = model
    if "transcribe_language" in raw:
        lang = raw["transcribe_language"]
        if not isinstance(lang, str) or not lang.strip():
            raise _bad("transcribe_language", f"{lang!r} (예: \"ko\", 자동 감지는 \"auto\")")
        lang = lang.strip().lower()
        # 받아쓰기를 켠 경우에만 설치된 라이브러리의 언어 목록을 본다 (아니면 내장 목록)
        known = whisper_languages(models_dir if raw.get("transcriber") == "faster-whisper" else None)
        if lang != "auto" and lang not in known:
            raise _bad("transcribe_language", f"{lang!r} (Whisper 언어 코드가 아니에요. 예: \"ko\", 자동 감지는 \"auto\")")
        raw["transcribe_language"] = lang
    for key, minimum in (("transcribe_threads", 0), ("transcribe_max_minutes", 1), ("transcribe_chunk_minutes", 1)):
        if key in raw:
            v = raw[key]
            if isinstance(v, bool) or not isinstance(v, int) or v < minimum:
                raise _bad(key, f"{v!r} ({minimum} 이상의 정수)")


def load_settings(path: Path | None = None) -> Settings:
    if path is None:
        env = os.environ.get("SOLBOX_CONFIG")
        path = Path(env) if env else Path("config.toml")
    path = Path(path)
    if not path.is_file():
        raise SystemExit(f"설정 파일을 찾을 수 없어요: {path}")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    except tomllib.TOMLDecodeError as e:
        raise SystemExit(
            f"설정 파일을 읽을 수 없어요: {path} ({e})\n"
            "Windows 경로는 C:/solbox/data 처럼 / 로 쓰거나 'C:\\solbox\\data' 처럼 작은따옴표로 감싸세요."
        ) from None
    for key in RETIRED_KEYS:  # 없앤 기능의 키는 남아 있어도 서버가 뜬다 (지워도 되고 그대로 둬도 된다)
        raw.pop(key, None)
    known = {f.name for f in fields(Settings)}
    unknown = set(raw) - known
    if unknown:
        raise SystemExit(f"알 수 없는 설정 키: {', '.join(sorted(unknown))}")
    for key in ("data_dir", "secret_key"):
        if key not in raw:
            raise SystemExit(f"설정 파일에 '{key}' 값이 없어요: {path}")
    if str(raw["secret_key"]).strip() in ("", "change-me"):
        raise SystemExit(
            f"설정 파일의 'secret_key' 를 길고 무작위한 값으로 바꿔 주세요: {path}\n"
            'python -c "import secrets; print(secrets.token_urlsafe(32))" 로 만들 수 있어요.'
        )
    transcriber = raw.get("transcriber", "none")
    if transcriber not in TRANSCRIBERS:
        raise SystemExit(
            f"설정 파일의 'transcriber' 값이 올바르지 않아요: {transcriber!r}\n"
            f"쓸 수 있는 값: {', '.join(sorted(TRANSCRIBERS))}"
        )
    data_dir = Path(raw["data_dir"])
    if not data_dir.is_absolute():
        data_dir = path.resolve().parent / data_dir
    raw["data_dir"] = data_dir
    _check_transcribe_settings(raw, path, data_dir / "models")
    if "extract_timeout_s" in raw:
        v = raw["extract_timeout_s"]
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            raise _bad("extract_timeout_s", f"{v!r} (1 이상의 정수, 초)")
    if "knowledge_rebuild_background" in raw and not isinstance(raw["knowledge_rebuild_background"], bool):
        raise _bad("knowledge_rebuild_background", f"{raw['knowledge_rebuild_background']!r} (true 또는 false)")
    cookie = raw.get("session_cookie", "session")
    if not isinstance(cookie, str) or not cookie or not all(c.isascii() and (c.isalnum() or c in "_-") for c in cookie) or len(cookie) > 40:
        raise _bad("session_cookie", f"{cookie!r} (영문·숫자·_·- 로 40자까지. 예: \"solbox_beta\")")
    label = raw.get("instance_label", "")
    if not isinstance(label, str) or len(label.strip()) > 12:
        raise _bad("instance_label", f"{label!r} (12자까지의 짧은 글. 예: \"베타\")")
    raw["instance_label"] = label.strip() if isinstance(label, str) else ""
    if raw.get("pdf_converter", "auto") not in ("auto", "powerpoint", "libreoffice", "none"):
        raise _bad("pdf_converter", "auto, powerpoint, libreoffice, none 가운데 하나여야 해요")
    for key in ("deck_background", "deck_logo", "deck_logo_small", "deck_logo_white"):  # 그림 파일: 상대 경로는 이 설정 파일 기준, 빈 값은 설정 없음
        if raw.get(key):
            value = Path(str(raw[key]))
            raw[key] = value if value.is_absolute() else path.resolve().parent / value
        else:
            raw.pop(key, None)
    if "deck_company" in raw:
        if not isinstance(raw["deck_company"], str) or len(raw["deck_company"].strip()) > 40:
            raise _bad("deck_company", f"{raw['deck_company']!r} (40자까지의 글)")
        raw["deck_company"] = raw["deck_company"].strip()
    if "deck_company_aliases" in raw and not (isinstance(raw["deck_company_aliases"], list) and all(isinstance(x, str) and 2 <= len(x.strip()) <= 40 for x in raw["deck_company_aliases"])):
        raise _bad("deck_company_aliases", '["다른 표기"] 처럼 2~40자 글의 목록')
    if raw.get("dept_inbox_dir"):
        inbox = Path(str(raw["dept_inbox_dir"]))
        raw["dept_inbox_dir"] = inbox if inbox.is_absolute() else path.resolve().parent / inbox
    else:
        raw.pop("dept_inbox_dir", None)
    if "card_inbox_url" in raw:
        from app.card_inbox import PullError, check_url

        if not isinstance(raw["card_inbox_url"], str):
            raise _bad("card_inbox_url", f"{raw['card_inbox_url']!r} (https 주소 글)")
        if raw["card_inbox_url"].strip():
            try:
                raw["card_inbox_url"] = check_url(raw["card_inbox_url"])
            except PullError as e:
                raise _bad("card_inbox_url", f"{raw['card_inbox_url']!r} ({e})") from None
        else:
            raw["card_inbox_url"] = ""
    if "cli_user" in raw:
        v = raw["cli_user"]
        if not isinstance(v, str) or len(v.strip()) > 64 or any(c.isspace() for c in v.strip()):
            raise _bad("cli_user", f"{v!r} (솔박스 아이디 한 개, 빈칸 없이 64자까지)")
        raw["cli_user"] = v.strip()
    if "research_internal_domains" in raw:
        v = raw["research_internal_domains"]
        if not isinstance(v, list) or not all(isinstance(d, str) and d.strip() and " " not in d.strip() for d in v):
            raise _bad("research_internal_domains", f"{v!r} (도메인 글 목록. 예: [\"intra.example.test\"])")
        raw["research_internal_domains"] = [d.strip().lower().lstrip(".") for d in v]
    if "card_inbox_interval_min" in raw:
        v = raw["card_inbox_interval_min"]
        if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 1440:
            raise _bad("card_inbox_interval_min", f"{v!r} (1~1440 사이의 정수, 분)")
    if "backup_dir" in raw:
        backup_dir = Path(raw["backup_dir"])
        if not backup_dir.is_absolute():
            backup_dir = path.resolve().parent / backup_dir
        raw["backup_dir"] = backup_dir
        resolved = backup_dir.resolve()
        for sub in ("uploads", "decks", "reports"):
            if resolved.is_relative_to((data_dir / sub).resolve()):
                raise SystemExit(
                    f"'backup_dir' 는 data_dir 안의 {sub} 폴더 안에 둘 수 없어요 (백업이 자기 자신을 복사하게 돼요): {backup_dir}"
                )
    return Settings(**raw)
