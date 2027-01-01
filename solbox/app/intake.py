"""올리기 묶음: 여러 파일을 한 번에 받아 저장하고, 묶음별 작업 폴더(글 사본·줄인 사진)를 준비한다."""
from __future__ import annotations

import io
import logging
import re
import secrets
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from fastapi import UploadFile
from PIL import Image, ImageOps
from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session, object_session

from app import aliases, business_types as bts, candidates, labels, ontology, origin, solution_fields as sfields, transcribe, ui
from app.ai.tasks import ActivityDraft, draft_summary_md, match_mentions, normalize_draft, name_key, normalize_name, rel_key
from app.config import Settings
from app.extract import ExtractResult, extract_text
from app.knowledge import KnowledgeMirror, safe_name
from app.models import AIJob, Activity, Customer, Intake, IntakeFile, Partner, Project, Solution, User

if TYPE_CHECKING:
    from app.ai.intake_tasks import IntakePlanOut

log = logging.getLogger(__name__)

CHUNK = 1024 * 1024
MAX_FILES = 20
MAX_NOTE = 500
MAX_PASTE = 200_000  # 붙여넣은 글의 글자 수 상한
MAX_PASTE_TITLE = 60
MAX_IMAGE_SIDE = 2000
MAX_IMAGE_PIXELS = 40_000_000  # 이보다 큰 사진은 열지 않고 읽지 못한 것으로 둔다
MAX_COPY_NAME_BYTES = 150  # 작업 폴더 사본 이름의 UTF-8 바이트 상한 (파일 시스템 이름 길이 제한 대비)
MAX_RAW_TEXT = 200_000
MAX_TAGS = 5
NO_READABLE = "읽을 수 있는 파일이 없어요."
# 저장된 오류 글과 맞춰 보는 글: 2026-12-02 말투 통일 전에 적힌 "…없습니다." 도 같은 글로 본다 (DB 의 옛 행은 고쳐 쓰지 않는다)
NO_READABLE_TEXTS = (NO_READABLE, "읽을 수 있는 파일이 없습니다.")
NOT_PLACED = "정리 대상에 포함되지 않음"
NO_FILES = "파일을 고르거나 글을 붙여넣어 주세요."
PASTE_TOO_LONG = f"붙여넣은 글은 {MAX_PASTE:,}자까지 올릴 수 있어요."
FILE_LIST_NAME = "파일목록.md"
HINT_MAX_CHARS = 200  # 받아쓰기 힌트(초기 프롬프트) 전체 글자 수: 모델이 읽는 창이 작다
HINT_NOTE_CHARS = 80
TRANSCRIPT_SUFFIX = ".transcript.txt"
TRANSCRIPT_HEADER = "#model: "
TRANSCRIPT_LANGUAGE = "#language: "
AUDIO_LISTED_KIND = "음성(받아쓰기)"

_EXT = re.compile(r"\.[a-z0-9]{1,10}")
_KINDS = {
    "document": {".pptx", ".pdf", ".docx", ".xlsx", ".txt", ".md", ".csv"},
    "image": {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"},
    "audio": {".mp3", ".m4a", ".wav", ".aac", ".ogg", ".flac", ".wma"},
}
_IMAGE_ERRORS = (OSError, SyntaxError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning)
_CONTROL = re.compile(r"[\x00-\x1f\x7f\u0085\u2028\u2029]+")
_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]")  # 폭 없는 글자와 글자 방향 제어 (글을 가리거나 뒤집는 데 쓰인다)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"\+?\d[\d\-\s().]{5,}\d")


def clean_name(filename: str) -> str:
    """브라우저가 경로째 보낸 이름에서 파일명만 남긴다. 브라우저는 따옴표를 %22 로 보낸다."""
    filename = filename.replace("%22", '"').replace("%0D", "").replace("%0A", "")
    return Path(filename.replace("\\", "/")).name


def paste_upload(text: str, title: str = "", now: datetime | None = None) -> UploadFile | None:
    """붙여넣은 글을 올린 `.txt` 파일 하나로 만든다 (메모리 안, UTF-8, 줄바꿈은 `\\n`). 글이 공백뿐이면 None.
    이름은 `<제목>.txt` (올린 파일 이름과 같은 `clean_name` 으로 거른다), 제목이 없으면 `붙여넣은 글 <날짜 시각>.txt`."""
    body = text.replace("\r\n", "\n").replace("\r", "\n")
    if not body.strip():
        return None
    base = clean_name(_flat(title))[:MAX_PASTE_TITLE].strip(" .")
    if not base:
        base = "붙여넣은 글 " + (now or datetime.now()).strftime("%Y-%m-%d %H:%M")
    name = base if base.lower().endswith(".txt") else base + ".txt"
    return UploadFile(file=io.BytesIO(body.encode("utf-8")), filename=name)


def extension(name: str) -> str:
    """저장 이름에 붙일 확장자: 소문자 `[a-z0-9]{1,10}` 만, 아니면 빈 문자열."""
    ext = Path(name).suffix.lower()
    return ext if _EXT.fullmatch(ext) else ""


def file_kind(name: str) -> str:
    ext = Path(name).suffix.lower()
    for kind, exts in _KINDS.items():
        if ext in exts:
            return kind
    return "other"


def write_upload(upload: UploadFile, path: Path, limit: int) -> int | None:
    """업로드를 조각 단위로 `path` 에 쓴다. 쓴 바이트 수를, 크기 제한(`limit`)을 넘으면 파일을 지우고 None 을 돌려준다.
    쓰다 실패하면 부분 파일을 지우고 예외를 그대로 올린다."""
    path.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    try:
        with path.open("wb") as out:
            while chunk := upload.file.read(CHUNK):
                size += len(chunk)
                if size > limit:
                    break
                out.write(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    if size > limit:
        path.unlink(missing_ok=True)
        return None
    return size


def intake_upload_dir(settings: Settings, intake_id: int) -> Path:
    return settings.uploads_dir / "intake" / str(intake_id)


def stored_path(settings: Settings, f: IntakeFile) -> Path:
    return intake_upload_dir(settings, f.intake_id) / f.stored_name


def _sha256(path: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def file_sha(settings: Settings, f: IntakeFile) -> str | None:
    """올린 파일의 내용 해시: 저장된 값, 없으면(옛 파일) 지금 읽어 채운다 (비교할 때만). 파일이 없으면 None."""
    if f.sha256:
        return f.sha256
    try:
        f.sha256 = _sha256(stored_path(settings, f))
    except OSError:
        return None
    return f.sha256


def earlier_copies(db: Session, settings: Settings, intake: Intake, viewer: User) -> dict[int, dict]:
    """이 묶음의 파일 중 `viewer` 가 볼 수 있는 이전의 저장이 끝난 묶음에 내용이 같은 파일이 있는 것: {파일 번호: {"intake_id", "date", "name"}}.
    같은 크기의 파일만 해시를 비교하므로 옛 파일(해시 없음)도 값싸게 맞춰 본다 (비교하며 해시를 채운다)."""
    mine = {file_number(intake, f): f for f in intake.files if f.read_status == "ok"}
    sizes = {f.size for f in mine.values()}
    if not mine:
        return {}
    stmt = (select(IntakeFile, Intake).join(Intake, Intake.id == IntakeFile.intake_id)
            .where(Intake.status == "applied", Intake.id != intake.id, IntakeFile.size.in_(sizes)).order_by(Intake.id))
    if viewer.role != ontology.USER_ROLE_ADMIN:
        stmt = stmt.where(Intake.created_by_id == viewer.id)
    found: dict[int, dict] = {}
    candidates = list(db.execute(stmt))
    for number, f in mine.items():
        sha = file_sha(settings, f)
        if not sha:
            continue
        for other, earlier in candidates:
            if other.size == f.size and file_sha(settings, other) == sha:
                when = earlier.applied_at or earlier.created_at
                found[number] = {"intake_id": earlier.id, "date": when, "name": other.original_name}
                break
    return found


def create_intake(db: Session, settings: Settings, user: User, note: str,
                  uploads: list[UploadFile | str], pasted_text: str = "", pasted_title: str = "", source: str = "") -> tuple[Intake, list[str]]:
    """묶음을 만들고 파일을 저장한다. (묶음, 받지 못한 파일 안내 목록). 받은 파일이 없으면 ValueError.
    붙여넣은 글(`pasted_text`)은 올린 `.txt` 파일 하나와 똑같이 다룬다 (같은 저장·크기 제한·파일 수 한도). 글이 잘려 나가지 않게 파일보다 앞에 둔다."""
    pasted = paste_upload(pasted_text, pasted_title)
    if pasted is not None:
        uploads = [pasted, *uploads]
    limit_mb = settings.max_upload_mb
    intake = Intake(note=note.strip(), created_by_id=user.id, source=source)
    db.add(intake)
    db.flush()
    skipped: list[str] = []
    empties: list[str] = []
    accepted = 0
    try:
        for upload in uploads:
            if isinstance(upload, str):  # 파일을 고르지 않고 보낸 빈 칸은 문자열로 들어온다
                continue
            name = clean_name(upload.filename or "")
            if not name:
                continue
            if accepted >= MAX_FILES:
                skipped.append(f"{name} (한 번에 {MAX_FILES}개까지)")
                continue
            f = IntakeFile(intake_id=intake.id, original_name=name, kind=file_kind(name))
            db.add(f)
            db.flush()  # file_id 를 얻는다
            f.stored_name = f"{f.id}{extension(name)}"
            size = write_upload(upload, stored_path(settings, f), limit_mb * 1024 * 1024)
            if size is None or size == 0:
                if size == 0:
                    stored_path(settings, f).unlink(missing_ok=True)
                db.delete(f)
                db.flush()
                skipped.append(f"{name} ({'빈 파일' if size == 0 else f'크기 제한 {limit_mb}MB 초과'})")
                if size == 0:
                    empties.append(name)
                continue
            f.size = size
            f.sha256 = _sha256(stored_path(settings, f))
            accepted += 1
        if not accepted:
            if empties:  # 고른 파일이 모두 빈 파일이면 "파일을 골라 주세요" 가 아니라 무엇이 문제인지 알린다
                raise ValueError(f"빈 파일은 올릴 수 없어요: {', '.join(empties)}")
            raise ValueError(NO_FILES)
        db.commit()
    except BaseException:
        db.rollback()
        shutil.rmtree(intake_upload_dir(settings, intake.id), ignore_errors=True)
        raise
    return intake, skipped


def purge_new(db: Session, settings: Settings, intake: Intake) -> None:
    """방금 만든 묶음을 흔적 없이 지운다 (명함 파일을 읽지 못했을 때: 정리안 없이 남는 묶음이 생기지 않게)."""
    intake_id = intake.id
    db.delete(intake)
    db.commit()
    shutil.rmtree(intake_upload_dir(settings, intake_id), ignore_errors=True)


def file_number(intake: Intake, f: IntakeFile) -> int:
    """묶음 안에서 파일의 1부터의 순번 (id 순). 정리안의 "파일 번호"다."""
    return [x.id for x in sorted(intake.files, key=lambda x: x.id)].index(f.id) + 1


def work_dir(settings: Settings, intake: Intake) -> Path:
    return settings.intake_work_dir / str(intake.id)


def _flat(name: str) -> str:
    """줄바꿈·탭 같은 제어 문자를 공백 하나로 줄인다 (글 사본의 `# 이름` 줄과 파일목록 표가 깨지지 않게)."""
    return _CONTROL.sub(" ", _INVISIBLE.sub("", name)).strip()


def _copy_base(number: int, name: str, reserve: int = 5) -> str:
    """사본 이름의 앞부분 `<번호>-<안전한 이름>`. 뒤에 붙을 확장자 `reserve` 바이트를 남기고 전체를 UTF-8 150바이트 이하로 줄인다."""
    prefix = f"{number}-"
    room = MAX_COPY_NAME_BYTES - len(prefix.encode("utf-8")) - reserve
    safe = safe_name(name).encode("utf-8")[:max(room, 1)].decode("utf-8", errors="ignore").strip(" .")
    return prefix + (safe or "file")


def doc_copy_name(number: int, f: IntakeFile) -> str:
    """문서 글 사본의 이름."""
    return _copy_base(number, f.original_name) + ".md"


def _shrink_image(src: Path, dest_base: Path) -> Path | None:
    """사진을 열어 방향을 바로잡고 긴 변 2,000px 이하로 줄여 저장한다. 저장한 경로, 열지 못하거나 너무 크면 None."""
    try:
        with Image.open(src) as opened:
            width, height = opened.size  # 그림을 풀기 전에 PIL 이 알려 주는 크기
            if width * height > MAX_IMAGE_PIXELS:
                return None
            img = ImageOps.exif_transpose(opened)
            img.load()
        has_alpha = img.mode in ("RGBA", "LA", "PA") or "transparency" in img.info
        if has_alpha:
            img = img.convert("RGBA")
            dest = dest_base.with_name(dest_base.name + ".png")
        else:
            img = img.convert("RGB")
            dest = dest_base.with_name(dest_base.name + ".jpg")
        img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
        try:
            img.save(dest, "PNG" if has_alpha else "JPEG", **({} if has_alpha else {"quality": 88}))
        except BaseException:
            dest.unlink(missing_ok=True)  # 쓰다 만 사본을 남기지 않는다
            raise
        return dest
    except _IMAGE_ERRORS:
        return None


# ---- 음성 받아쓰기 (작업 폴더 사본·저장해 둔 글·힌트) ----

def transcript_cache_path(settings: Settings, f: IntakeFile) -> Path:
    """받아쓴 글을 원본 옆에 저장해 두는 곳. 다시 정리·작업 폴더 재생성 때 다시 받아쓰지 않으려고 쓴다."""
    return stored_path(settings, f).with_name(f.stored_name + TRANSCRIPT_SUFFIX)


def read_transcript_cache(settings: Settings, f: IntakeFile, model: str, language: str = "") -> str | None:
    """저장해 둔 받아쓴 글. 없거나 다른 모델·다른 언어 설정으로 받아쓴 것이면 None. (`f` 는 `stored_name` 등을 가진 어떤 객체든 된다.)"""
    try:
        head, lang, body = transcript_cache_path(settings, f).read_text(encoding="utf-8").split("\n", 2)
    except (OSError, ValueError):
        return None
    if head != TRANSCRIPT_HEADER + model or lang != TRANSCRIPT_LANGUAGE + language:
        return None
    return body.strip() or None


def write_transcript_cache(settings: Settings, f: IntakeFile, model: str, text: str, language: str = "") -> None:
    path = transcript_cache_path(settings, f)
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(f"{TRANSCRIPT_HEADER}{model}\n{TRANSCRIPT_LANGUAGE}{language}\n{text}\n", encoding="utf-8")
        tmp.replace(path)
    except OSError:
        tmp.unlink(missing_ok=True)
        log.warning("받아쓴 글을 저장해 두지 못했어요 (파일 %s)", f.id, exc_info=True)


def write_audio_copy(folder: Path, number: int, f: IntakeFile, text: str) -> str:
    """받아쓴 글을 문서처럼 글 사본(.md)으로 쓴다. 사본 이름."""
    name = doc_copy_name(number, f)
    try:
        (folder / name).write_text(f"# {_flat(f.original_name)}\n\n{text}\n", encoding="utf-8")
    except OSError:
        (folder / name).unlink(missing_ok=True)
        raise
    return name


def _prepare_audio(settings: Settings, f: IntakeFile, number: int, folder: Path, transcriber: transcribe.Transcriber) -> str:
    """음성: 요청 안에서는 받아쓰지 않는다. 엔진이 없으면 받아쓰기 필요, 있으면 받아쓰기 대기(정리 작업이 받아쓴다).
    이미 받아쓴 글이 저장돼 있으면 그대로 써서 바로 읽음으로 둔다."""
    f.read_error, f.progress = None, None
    if not transcriber.available():
        f.read_status = "needs_transcript"
        return ""
    cached = read_transcript_cache(settings, f, transcriber.model_name(), transcriber.language_name())
    if cached:
        f.read_status = "ok"
        return write_audio_copy(folder, number, f, cached)
    f.read_status = "pending_transcript"
    return ""


def registered_names(db: Session) -> list[str]:
    """등록된 솔루션·고객·파트너·프로젝트 이름, 최근 것 먼저."""
    rows: list[tuple[datetime, int, str]] = []
    for model in (Solution, Customer, Partner, Project):
        rows.extend((o.created_at or datetime.min, o.id, o.name) for o in db.scalars(select(model)))
    rows.sort(key=lambda r: (r[0], r[1]), reverse=True)
    return [r[2] for r in rows]


def build_hints(names: list[str], note: str, limit: int = HINT_MAX_CHARS) -> str:
    """받아쓰기 힌트: 등록된 이름(최근 먼저, 겹치는 것 뺌, 이름은 중간에서 자르지 않음) 뒤에 묶음 메모. 전체 `limit` 글자 이하."""
    note = _flat(note or "")[:HINT_NOTE_CHARS].strip()
    room = limit - (len(note) + 1 if note else 0)
    picked: list[str] = []
    seen: set[str] = set()
    used = 0
    for raw in names:
        name = _flat(raw or "")
        key = normalize_name(name)
        if len(key) < 2 or key in seen:
            continue
        cost = len(name) + (2 if picked else 0)
        if used + cost > room:
            continue
        picked.append(name)
        seen.add(key)
        used += cost
    return " ".join(x for x in (", ".join(picked), note) if x)


def transcribing_file(intake: Intake) -> IntakeFile | None:
    """지금 받아쓰고 있는(받아쓰기 대기 중 가장 앞) 음성 파일."""
    pending = [f for f in sorted(intake.files, key=lambda x: x.id) if f.kind == "audio" and f.read_status == "pending_transcript"]
    return pending[0] if pending else None


def has_audio_to_transcribe(db: Session, intake_id: int) -> bool:
    return db.scalar(
        select(func.count()).select_from(IntakeFile).where(
            IntakeFile.intake_id == intake_id, IntakeFile.kind == "audio",
            IntakeFile.read_status.in_(("pending_transcript", "failed")),
        )
    ) > 0


def _first_text(path: Path) -> str:
    """전에 뽑아 둔 문서 글 사본의 본문 (`# 이름` 머리줄을 뺀 것). 없거나 못 읽으면 빈 글."""
    try:
        return path.read_text(encoding="utf-8").partition("\n\n")[2].strip()
    except (OSError, UnicodeDecodeError):
        return ""


def _prepare_file(settings: Settings, f: IntakeFile, number: int, src: Path, folder: Path, transcriber: transcribe.Transcriber, first: str = "") -> str:
    """파일 하나의 작업 폴더 사본을 만들고 읽기 상태를 정한다. 사본 이름(없으면 빈 글). `first` 는 전에 뽑아 둔 글
    ("다시 정리" 때 원본에 DRM 이 걸려 읽지 못하면 이것을 쓴다)."""
    copy_name = ""
    if f.kind == "document":
        result = extract_text(src)
        if result.status != "ok" and first:
            result = ExtractResult("ok", first)
        f.read_status = result.status
        if result.status == "ok":
            name = doc_copy_name(number, f)
            try:
                (folder / name).write_text(f"# {_flat(f.original_name)}\n\n{result.text}\n", encoding="utf-8")
            except OSError:
                (folder / name).unlink(missing_ok=True)  # 쓰다 만 사본을 AI가 읽지 않게 한다
                raise
            copy_name = name
    elif f.kind == "image":
        dest = _shrink_image(src, folder / _copy_base(number, f.original_name))
        f.read_status = "ok" if dest else "failed"
        copy_name = dest.name if dest else ""
    elif f.kind == "audio":
        copy_name = _prepare_audio(settings, f, number, folder, transcriber)
    else:
        f.read_status = "unsupported"
    return copy_name


def prepare_workdir(settings: Settings, intake: Intake) -> None:
    """`intake_work/<id>/` 를 비우고 다시 만든다: 문서는 글 사본(.md), 사진은 줄인 사본, 파일목록.md.
    한 파일의 사본을 만들지 못해도(어떤 오류든) 그 파일만 읽지 못함으로 두고 나머지를 계속한다."""
    folder = work_dir(settings, intake)
    first = {f.id: _first_text(folder / doc_copy_name(file_number(intake, f), f)) for f in intake.files if f.kind == "document"}
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)
    transcriber = transcribe.get(settings)
    for f in sorted(intake.files, key=lambda x: x.id):
        number = file_number(intake, f)
        try:
            _prepare_file(settings, f, number, stored_path(settings, f), folder, transcriber, first.get(f.id, ""))
        except Exception:  # noqa: BLE001 - 파일 하나가 깨져도 묶음 전체의 준비를 멈추지 않는다
            log.exception("올리기 묶음 %s 의 파일 %s 사본을 만들지 못했어요", intake.id, f.id)
            f.read_status = "failed"
    write_file_list(settings, intake)
    session = object_session(intake)
    if session is not None:
        session.commit()


def _existing_copy(folder: Path, number: int, f: IntakeFile) -> str:
    """작업 폴더에 실제로 있는 사본의 이름 (없으면 빈 글)."""
    if f.read_status != "ok":
        return ""
    if f.kind in ("document", "audio"):
        name = doc_copy_name(number, f)
        return name if (folder / name).is_file() else ""
    if f.kind == "image":
        base = _copy_base(number, f.original_name)
        for ext in (".jpg", ".png"):
            if (folder / (base + ext)).is_file():
                return base + ext
    return ""


def write_file_list(settings: Settings, intake: Intake) -> None:
    """`파일목록.md` 를 지금의 읽기 상태와 작업 폴더 사본대로 다시 쓴다."""
    folder = work_dir(settings, intake)
    lines = ["# 파일 목록", "", "| 번호 | 원래 이름 | 종류 | 읽기 상태 | 사본 파일 |", "|---|---|---|---|---|"]
    for f in sorted(intake.files, key=lambda x: x.id):
        number = file_number(intake, f)
        name = _flat(f.original_name).replace("|", "\\|")
        kind = AUDIO_LISTED_KIND if f.kind == "audio" and f.read_status == "ok" else labels.INTAKE_FILE_KINDS.get(f.kind, f.kind)
        lines.append(
            f"| {number} | {name} | {kind} | "
            f"{labels.READ_STATUSES.get(f.read_status, f.read_status)} | {_existing_copy(folder, number, f) or '(없음)'} |"
        )
    (folder / FILE_LIST_NAME).write_text("\n".join(lines) + "\n", encoding="utf-8")


def remove_workdir(settings: Settings, intake: Intake) -> None:
    shutil.rmtree(work_dir(settings, intake), ignore_errors=True)


def needs_prepare(settings: Settings, intake: Intake) -> bool:
    """작업 폴더 준비가 끝나지 않았거나(읽기 상태가 비었거나 읽지 못함) 파일목록이 없으면 True."""
    if any(f.read_status in ("", "failed") for f in intake.files):
        return True
    if intake.status not in ("applied", "discarded") and any(f.kind == "audio" and f.read_status == "needs_transcript" for f in intake.files):
        if transcribe.get(settings).available():  # 엔진을 나중에 켰다: 받아쓰기 필요였던 음성을 대기로 바꾼다
            return True
    return not (work_dir(settings, intake) / FILE_LIST_NAME).is_file()


def ensure_workdir(settings: Settings, intake: Intake) -> None:
    """정리를 시작하기 전에 필요하면 작업 폴더를 다시 준비한다 (일시적인 실패가 다음 시도에서 낫도록).
    준비 자체가 실패해도 올리지 못하는 것은 아니므로 기록만 남긴다 (읽을 수 있는 파일이 없으면 정리 시작이 실패로 둔다)."""
    if not needs_prepare(settings, intake):
        return
    try:
        prepare_workdir(settings, intake)
    except Exception:  # noqa: BLE001
        session = object_session(intake)
        if session is not None:
            session.rollback()
        log.exception("올리기 묶음 %s 작업 폴더 준비 실패", intake.id)


# ---- 정리안 검증 ----

def _ordered(numbers: list[int], valid: set[int]) -> list[int]:
    """파일 번호에서 이 묶음의 읽은 파일만, 중복 없이 처음 나온 순서로 남긴다."""
    seen: list[int] = []
    for n in numbers:
        if n in valid and n not in seen:
            seen.append(n)
    return seen


def _merge_into(base: dict, other: dict, fields: tuple[str, ...]) -> None:
    """같은 이름의 항목을 하나로 합친다: 파일은 합치고, 비어 있는 칸은 뒤 항목의 값으로 채운다."""
    base["files"] = base["files"] + [n for n in other["files"] if n not in base["files"]]
    for field in fields:
        if not base.get(field) and other.get(field):
            base[field] = other[field]


def _raw_text(settings: Settings | None, intake: Intake, number: int, f: IntakeFile) -> str | None:
    """문서 파일의 추출 글 전체 (작업 폴더 사본에서 `# 이름` 머리줄을 뺀 것). 읽지 못하면 None."""
    if settings is None or f.kind not in ("document", "audio"):
        return None
    path = work_dir(settings, intake) / doc_copy_name(number, f)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    head, _, body = text.partition("\n")
    body = (body if head.startswith("# ") else text).strip()
    return body[:MAX_RAW_TEXT] or None


CONTACT_FIELDS = ("person", "role", "phone", "email", "address", "note")
USABLE_CONTACT_FIELDS = ("person", "phone", "email", "address")  # 이 중 하나는 있어야 덧붙일 연락처다
CONTACT_NOTE_PLAN_CAP = 60  # 정리안에서 연락처 메모는 이 글자 수까지만 (줄 하나가 너무 길어지지 않게)
CONTACT_CAPS = {"person": 100, "role": 100, "phone": 100, "email": 100, "address": 200, "note": 200}  # 칸마다 글자 수 제한


def _digits_only(text: str) -> str:
    return re.sub(r"\D", "", text or "")


def split_contact(text: str) -> tuple[str, str, str]:
    """한 줄 연락처 글에서 (전화, 이메일, 나머지)를 나눈다. 새 파트너·고객 항목을 연락처 덧붙이기로 바꿀 때 쓴다."""
    text = str(text or "")
    email = _EMAIL.search(text)
    rest = text.replace(email.group(0), " ") if email else text
    phone = _PHONE.search(rest)
    rest = rest.replace(phone.group(0), " ") if phone else rest
    rest = re.sub(r"\s+", " ", rest).strip(" \t·,/;|-")
    return (phone.group(0).strip() if phone else ""), (email.group(0) if email else ""), rest


def clean_plan(db: Session, intake: Intake, out: "IntakePlanOut", today: date, settings: Settings | None = None) -> dict:
    """AI 정리안을 저장용으로 검증·보정한다: `{"items": [...]}`.

    항목 순서는 파트너, 고객, 새 솔루션, 솔루션에 추가, 연락처 추가, 활동, 정리하지 못한 파일. `settings` 가 있으면 활동의 원문을
    작업 폴더의 글 사본에서 읽는다 (없으면 정리본을 원문으로 쓴다)."""
    by_number = {file_number(intake, f): f for f in intake.files}
    readable = {n for n, f in by_number.items() if f.read_status == "ok"}
    used: set[int] = set()

    def files_of(numbers: list[int]) -> list[int]:
        return _ordered(numbers, readable)

    solutions = {normalize_name(s.name): s.id for s in db.scalars(select(Solution).order_by(Solution.id)) if normalize_name(s.name)}
    solution_ids = set(db.scalars(select(Solution.id)))
    solution_name_of = {s.id: s.name for s in db.scalars(select(Solution))}
    customer_rows = list(db.scalars(select(Customer).order_by(Customer.id)))
    customers = {k: o.id for k, o in aliases.lookup(db, Customer, company=True).items()}  # 이름과 다른 이름 (베타 AE), 회사 표지 무시
    target_name_of = {"partner": {p.id: p.name for p in db.scalars(select(Partner))},
                      "customer": {c.id: c.name for c in customer_rows}}
    contacts: dict[tuple, dict] = {}

    def add_contact(target_type: str, target_id: int, numbers: list[int], reason: str, **fields: str) -> None:
        item = {"kind": "add_contact", "reason": reason.strip(), "files": files_of(numbers), "target_type": target_type,
                "target_id": target_id, "target_name": target_name_of[target_type][target_id],
                **{f: _flat(fields.get(f, ""))[:CONTACT_CAPS[f]].strip() for f in CONTACT_FIELDS}}
        if not any(item[f] for f in USABLE_CONTACT_FIELDS):
            return
        if len(item["note"]) > CONTACT_NOTE_PLAN_CAP:
            item["note"] = item["note"][:CONTACT_NOTE_PLAN_CAP - 1].rstrip() + "…"
        same = (target_type, target_id, normalize_name(item["person"]), _digits_only(item["phone"]), item["email"].lower())
        if same in contacts:
            _merge_into(contacts[same], item, ("role", "address", "note", "reason"))
        else:
            contacts[same] = item
    partners = {k: o.id for k, o in aliases.lookup(db, Partner, company=True).items()}  # 이름과 다른 이름 (베타 AE), 회사 표지 무시

    new_partners: dict[str, dict] = {}
    for p in out.partners:
        key = name_key(p.name, Partner)
        if not key:
            continue
        if key in partners:  # 이미 등록된 파트너: 연락처가 있으면 연락처 덧붙이기로 바꾼다 (없으면 버린다)
            if p.contact.strip():
                phone, email, rest = split_contact(p.contact)
                add_contact("partner", partners[key], p.files, p.reason, phone=phone, email=email, note=rest)
            continue
        item = {"kind": "new_partner", "reason": p.reason.strip(), "files": files_of(p.files), "name": p.name.strip(),
                "contact": p.contact.strip(), "description": p.description.strip(), "memo": p.memo.strip()}
        if key in new_partners:
            _merge_into(new_partners[key], item, ("contact", "description", "memo", "reason"))
        else:
            new_partners[key] = item

    new_customers: dict[str, dict] = {}
    for c in out.customers:
        key = name_key(c.name, Customer)
        if not key:
            continue
        if key in customers:
            if c.contact.strip():
                phone, email, rest = split_contact(c.contact)
                add_contact("customer", customers[key], c.files, c.reason, phone=phone, email=email, note=rest)
            continue
        item = {"kind": "new_customer", "reason": c.reason.strip(), "files": files_of(c.files), "name": c.name.strip(),
                "industry": c.industry.strip(), "contact": c.contact.strip(), "memo": c.memo.strip()}
        if key in new_customers:
            _merge_into(new_customers[key], item, ("industry", "contact", "memo", "reason"))
        else:
            new_customers[key] = item

    new_solutions: dict[str, dict] = {}
    additions: dict[int, dict] = {}

    def add_addition(solution_id: int, numbers: list[int], note: str, reason: str) -> None:
        item = {"kind": "add_to_solution", "reason": reason.strip(), "files": files_of(numbers),
                "solution_id": solution_id, "solution_name": solution_name_of.get(solution_id, ""), "note": note.strip()}
        if not item.get("files", []):
            return
        if solution_id in additions:
            _merge_into(additions[solution_id], item, ("note", "reason"))
        else:
            additions[solution_id] = item

    for s in out.solutions:
        key = normalize_name(s.name)
        if not key:
            continue
        if key in solutions:  # 이미 등록된 솔루션이면 새로 만들지 않고 자료만 더한다
            add_addition(solutions[key], s.files, s.summary, s.reason)
            continue
        partner_key = name_key(s.partner, Partner)
        item = {
            "kind": "new_solution", "reason": s.reason.strip(), "files": files_of(s.files), "name": s.name.strip(),
            "summary": s.summary.strip(), "description": s.description.strip(),
            "tags": list(dict.fromkeys(t.strip() for t in s.tags if t.strip()))[:MAX_TAGS],
            "partner_id": partners.get(partner_key) if partner_key else None,
            "partner_new": s.partner.strip() if partner_key and partner_key not in partners else "",
            "business_types": bts.clean_suggestions(s.business_types),  # 제안일 뿐이다: 확인 화면에서 미리 체크되고 사용자가 바꾼 뒤에야 저장된다
            "field_id": sfields.suggest_id(db, s.field),  # 분야 제안 (베타 AD): 사용 중인 분야 이름에 맞을 때만 번호로, 모르는 이름은 버린다. 이것도 제안일 뿐이다
        }
        if key in new_solutions:
            _merge_into(new_solutions[key], item, ("summary", "description", "reason", "partner_id", "partner_new"))
            merged = new_solutions[key]
            merged["tags"] = list(dict.fromkeys(merged["tags"] + item["tags"]))[:MAX_TAGS]
            merged["business_types"] = bts.clean_suggestions([*merged["business_types"], *item["business_types"]])
            merged["field_id"] = merged.get("field_id") or item["field_id"]
        else:
            new_solutions[key] = item

    for a in out.additions:
        if a.solution_id in solution_ids:
            add_addition(a.solution_id, a.files, a.note, a.reason)

    for c in out.contacts:
        if c.target_type in target_name_of and c.target_id in target_name_of[c.target_type]:
            add_contact(c.target_type, c.target_id, c.files, c.reason, person=c.person, role=c.role, phone=c.phone,
                        email=c.email, address=c.address, note=c.note)

    activities: list[dict] = []
    for act in out.activities:
        if act.draft is None:  # 쓸 수 없는 초안은 그 항목만 버린다
            continue
        draft = normalize_draft(act.draft, today)
        numbers = files_of(act.files)
        raw = None
        if act.raw_from in readable:
            raw = _raw_text(settings, intake, act.raw_from, by_number[act.raw_from])
            if raw is not None and act.raw_from not in numbers:
                numbers.append(act.raw_from)
        summary = draft_summary_md(draft)
        matches = match_mentions(db, draft.mentions)
        dumped = draft.model_dump()
        for sig, row in zip(draft.demand_signals, dumped.get("demand_signals", [])):  # 니즈 분야 제안 (2026-11-27): 사용 중인 분야 이름일 때만 번호로
            row["field_id"] = sfields.suggest_id(db, sig.field)
        activities.append({
            "kind": "activity", "reason": act.reason.strip(), "files": numbers, "raw_from": act.raw_from if raw is not None else None,
            "draft": dumped, "summary_md": summary, "raw_text": raw or summary,
            "matched": {rel: m["matched"] for rel, m in matches.items()},
            "new": {rel: m["new"] for rel, m in matches.items()},
            "ambiguous": {rel: m["ambiguous"] for rel, m in matches.items()},
        })

    groups = [list(new_partners.values()), list(new_customers.values()), list(new_solutions.values()),
              list(additions.values()), list(contacts.values()), activities]
    prefixes = ["p", "c", "s", "a", "ct", "act"]
    items: list[dict] = []
    for prefix, group in zip(prefixes, groups):
        for i, item in enumerate(group, 1):
            items.append({"kind": item["kind"], "key": f"{prefix}{i}", **{k: v for k, v in item.items() if k != "kind"}})
            used.update(item.get("files", []))

    flag_similar_follow_ups(items)
    unused = [n for n in sorted(readable) if n not in used]
    unread = [n for n in sorted(by_number) if n not in readable]
    if unused or unread:
        reasons = []
        if unused:
            given = [u.reason.strip() for u in out.unplaced if u.reason.strip() and set(files_of(u.files)) & set(unused)]
            reasons.append(" / ".join(dict.fromkeys(given)) or NOT_PLACED)
        if unread:
            states = dict.fromkeys(labels.READ_STATUSES.get(by_number[n].read_status, by_number[n].read_status) for n in unread)
            reasons.append("읽을 수 없는 파일 (" + ", ".join(states) + ")")
        items.append({"kind": ontology.INTAKE_ITEM_UNPLACED, "key": "u1", "reason": " · ".join(reasons), "files": unused + unread})
    return {"items": items}


_PARTICLES = "을를은는이가의에로과와도"
_PUNCT = re.compile(r"[^\w\s]")


def _task_text(task: str) -> str:
    return " ".join(_PUNCT.sub(" ", str(task or "").lower()).split())


def _task_tokens(task: str) -> list[str]:
    """할 일 글의 낱말 (끝의 조사 한 글자는 뗀다)."""
    return [t[:-1] if len(t) >= 3 and t[-1] in _PARTICLES else t for t in _task_text(task).split()]


def _same_token(a: str, b: str) -> bool:
    return a == b or (min(len(a), len(b)) >= 3 and (a.startswith(b) or b.startswith(a)))


def similar_tasks(a: dict, b: dict) -> bool:
    """두 후속 조치가 같은 할 일로 보이는가: 정리한 글이 같거나, 기한이 같고 낱말이 대부분 겹친다."""
    ta, tb = _task_text(a.get("task", "")), _task_text(b.get("task", ""))
    if not ta or not tb:
        return False
    if ta == tb:
        return True
    due_a, due_b = str(a.get("due") or "").strip(), str(b.get("due") or "").strip()
    if not due_a or due_a != due_b:
        return False
    wa, wb = _task_tokens(ta), _task_tokens(tb)
    small, large = (wa, wb) if len(wa) <= len(wb) else (wb, wa)
    if len(small) < 2:
        return False
    return sum(1 for t in small if any(_same_token(t, u) for u in large)) / len(small) >= 0.7


def flag_similar_follow_ups(items: list[dict]) -> None:
    """같은 묶음의 다른 활동 기록에 이미 있는 후속 조치와 비슷한 것을 뒤쪽 항목에 표시한다
    (`dup_follow_ups: [{"row", "task", "of"}]`). 지우지는 않는다: 사용자가 확인 화면에서 고른다."""
    seen: list[tuple[str, dict]] = []
    for item in items:
        if item.get("kind") != "activity":
            continue
        rows = (item.get("draft") or {}).get("follow_ups", [])
        flagged = []
        for i, row in enumerate(rows):
            for key, other in seen:
                if similar_tasks(row, other):
                    flagged.append({"row": i, "task": str(row.get("task", "")), "of": key})
                    break
        if flagged:
            item["dup_follow_ups"] = flagged
        seen.extend((item["key"], row) for row in rows if str(row.get("task", "")).strip())


# ---- 정리 시작·복구 ----

def _fail_analysis(db: Session, intake_id: int, job_id: int | None, message: str) -> bool:
    """정리 중인 묶음(그 작업이 지금 작업일 때만)을 실패로 바꾼다. 조건부 UPDATE 라 한 번만 반영된다."""
    same_job = Intake.job_id.is_(None) if job_id is None else Intake.job_id == job_id
    result = db.execute(
        update(Intake).where(Intake.id == intake_id, Intake.status == "analyzing", same_job)
        .values(status="failed", error=message)
    )
    db.commit()
    return result.rowcount == 1


def job_failure_message(job: AIJob | None) -> str:
    """실패한 정리 작업의 화면용 한국어 문구."""
    if job is None or job.status != "failed":
        return labels.ERROR_KINDS["unknown"]
    if job.error_kind == "bad_output" and job.error:
        return job.error
    return labels.ERROR_KINDS.get(job.shown_error_kind or "", labels.ERROR_KINDS["unknown"])


def is_archived(intake: Intake) -> bool:
    """읽을 수 있는 파일이 없는데 그 까닭이 "음성이 받아쓰기를 기다리는 것"뿐이라 보관만 된 묶음인가 (실패가 아니다).
    올림 상태이거나, 예전에 이 까닭으로 실패 처리된 묶음(오류 글이 `NO_READABLE_TEXTS` 중 하나 그대로)이면 참이다. 저장된 데이터는 고치지 않고 보이는 모양만 바꾼다.
    음성을 받아쓰다 실패한 파일(`failed`)이나 아직 읽기 상태가 비어 있는 파일이 있으면 거짓이다."""
    if intake.status not in ("uploaded", "failed"):
        return False
    if intake.status == "failed" and (intake.error or "").strip() not in NO_READABLE_TEXTS:
        return False
    states = [f.read_status for f in intake.files]
    if any(st in ("ok", "pending_transcript", "failed", "") for st in states):
        return False
    return any(f.kind == "audio" and f.read_status == "needs_transcript" for f in intake.files)


def start_analysis(db: Session, intake: Intake, user: User, note: str | None = None) -> bool:
    """묶음을 정리 중으로 바꾸고 정리 작업을 넣는다. 올림·확인 대기·실패 상태에서만, 동시에 와도 한 번만 시작된다.
    읽을 수 있는 파일이 없으면 작업 없이 실패로 둔다 (False).
    `note`(고친 메모)는 작업을 넣는 같은 트랜잭션에서 저장한다: 잠금에 막혀 못 시작했는데 메모만 바뀌어 남지 않게."""
    if intake.source == "cards":  # 명함 파일 묶음은 파서가 정리안을 만든다: AI 정리를 시작하지 않는다
        return False
    memo = {"note": note} if note is not None else {}
    db.refresh(intake)
    intake_id = intake.id
    startable = Intake.status.in_(("uploaded", "ready", "failed"))
    if not any(f.read_status == "ok" or (f.kind == "audio" and f.read_status == "pending_transcript") for f in intake.files):
        db.rollback()
        if is_archived(intake):  # 음성만 있고 받아쓰기가 꺼져 있다: 실패가 아니라 보관만 한다 (올림 상태 그대로)
            if memo:
                db.execute(update(Intake).where(Intake.id == intake_id, startable).values(**memo))
                db.commit()
            return False
        db.execute(update(Intake).where(Intake.id == intake_id, startable).values(status="failed", error=NO_READABLE, **memo))
        db.commit()
        db.refresh(intake)
        return False
    db.rollback()  # 읽기 트랜잭션을 끝내고 쓰기를 새로 시작한다
    job = AIJob(kind="intake_analyze", input={"intake_id": intake_id}, requester_id=user.id, priority=0, status=ontology.JOB_PENDING)
    db.add(job)
    db.flush()
    claimed = db.execute(
        update(Intake).where(Intake.id == intake_id, startable)
        .values(status="analyzing", job_id=job.id, plan=None, error="", **memo)
    )
    if claimed.rowcount != 1:  # 이미 정리 중이거나 끝난 묶음이다
        db.rollback()
        db.refresh(intake)
        return False
    # 새 정리를 시작하면 지난 받아쓰기의 퍼센트·실패 이유는 지운다 (묵은 값이 화면에 남지 않게)
    db.execute(update(IntakeFile).where(IntakeFile.intake_id == intake_id, IntakeFile.kind == "audio")
               .values(progress=None, read_error=None))
    db.commit()
    db.refresh(intake)
    return True


def finish_failed_analysis(db: Session, intake_id: int) -> bool:
    """작업이 끝났는데 묶음이 아직 정리 중이면 그 작업의 실패(또는 이상 종료)를 묶음에 기록한다."""
    intake = db.get(Intake, intake_id)
    if intake is None or intake.status != "analyzing":
        return False
    job = db.get(AIJob, intake.job_id) if intake.job_id is not None else None
    if job is not None and job.status not in ("failed", "done"):
        return False  # 아직 대기·진행 중이다 (작업이 없는 묶음은 멈춘 것이므로 아래에서 실패로 둔다)
    return _fail_analysis(db, intake_id, intake.job_id, job_failure_message(job))


def recover(db: Session) -> int:
    """앱을 시작할 때 정리 작업이 이미 실패했는데 정리 중으로 남은 묶음을 실패로 바꾼다."""
    ids = list(db.scalars(select(Intake.id).where(Intake.status == "analyzing")))
    return sum(finish_failed_analysis(db, i) for i in ids)


# ---- 정리안 확인과 저장 ----

SAVEABLE_KINDS = ontology.INTAKE_SAVEABLE_KINDS  # 정의는 ontology
NOTHING_TO_SAVE = "저장할 항목이 없어요."
APPLY_FAILED = "저장하지 못했어요. 아무것도 저장되지 않았으니 잠시 후 다시 저장해 주세요. 계속 안 되면 관리자에게 알려 주세요."
APPLY_INTERRUPTED = "저장하는 도중 서버가 멈췄어요. 아무것도 저장되지 않았으니 다시 저장해 주세요."
SAVE_SUPERSEDED = "다른 저장이나 다시 정리가 먼저 시작되어 이 저장은 취소했어요. 화면을 새로 고쳐 확인해 주세요."
PLAN_CHANGED = "AI 초안이 그 사이 바뀌었어요."
TARGET_GONE = "대상 솔루션이 지워져 자료를 더하지 못했어요."
CONTACT_TARGET_GONE = {"partner": "대상 파트너가 지워져 연락처를 더하지 못했어요.",
                       "customer": "대상 고객이 지워져 연락처를 더하지 못했어요."}
TARGET_CHANGED = "대상이 바뀌었거나 지워져 자료를 더하지 못했어요. 대상을 다시 골라 주세요."
CONTACT_TARGET_CHANGED = "대상이 바뀌었거나 지워져 연락처를 더하지 못했어요. 대상을 다시 골라 주세요."
CONTACT_EXISTS = "이미 있는 연락처"
CONTACT_PERSON_EXISTS = "이미 있는 담당자"
CONTACT_NAME_TWIN = "같은 이름의 담당자가 있어 같은 사람인지 제안으로 물어요"
NO_CONTACT_FIELD = "담당자·전화·이메일·주소 중 하나는 적어 주세요."
_FILE_KIND_HINTS = (("intro", ("소개", "intro", "brochure", "카탈로그", "catalog")), ("spec", ("스펙", "spec", "사양", "규격", "datasheet")))


class NotReady(Exception):
    """확인 대기(ready) 상태가 아니거나 다른 요청이 먼저 저장을 시작했다."""


class Superseded(NotReady):
    """이 저장이 끝나기 전에 선점이 풀리거나 다른 저장·정리가 시작되어 이 저장을 취소했다."""


class ApplyFailed(Exception):
    """저장 도중 오류가 나 모두 되돌렸다. 메시지는 화면에 보일 한국어 문구."""


class _Fields:
    """제출된 폼. Starlette FormData 도, `{이름: 값 또는 값 목록}` dict 도 받는다 (파일 칸은 무시)."""

    def __init__(self, form):
        pairs = form.multi_items() if hasattr(form, "multi_items") else [
            (k, v) for k, vs in dict(form).items() for v in (vs if isinstance(vs, (list, tuple)) else [vs])
        ]
        self.data: dict[str, list[str]] = {}
        for name, value in pairs:
            if isinstance(value, str):
                self.data.setdefault(name, []).append(value)

    def flag(self, name: str) -> bool:
        return name in self.data

    def text(self, name: str, default: str = "") -> str:
        values = self.data.get(name)
        return values[0] if values else default

    def many(self, name: str) -> list[str]:
        return list(self.data.get(name, []))

    def has_prefix(self, prefix: str) -> bool:
        return any(name.startswith(prefix) for name in self.data)


def guess_file_kind(name: str) -> str:
    """파일 이름에서 솔루션 자료 종류를 짐작한다: 소개 / 스펙 / 관련."""
    lowered = name.lower()
    for kind, hints in _FILE_KIND_HINTS:
        if any(h in lowered for h in hints):
            return kind
    return "related"


def _digits(value) -> int | None:
    text = str(value if value is not None else "").strip()
    return int(text) if text.isascii() and text.isdecimal() and len(text) < 19 else None


def item_values(item: dict, fields: _Fields | None, file_names: dict[int, str]) -> dict:
    """항목 하나의 입력칸 값. `fields` 가 없으면 정리안의 기본값. 항목의 칸이 하나라도 제출됐으면 제출된 값을 쓰되
    빠진 글 칸은 기본값으로 채운다. 항목 종류·번호·파일 번호는 언제나 정리안(`item`)에서 온다."""
    key, kind = item["key"], item["kind"]
    use = fields is not None and fields.has_prefix(f"{key}__")

    def text(field: str, default) -> str:
        return fields.text(f"{key}__{field}", str(default or "")) if use else str(default or "")

    def many(field: str, default: list) -> list[str]:
        return fields.many(f"{key}__{field}") if use else [str(x) for x in default]

    v: dict = {"skip": bool(fields and fields.flag(f"skip_{key}"))}
    if kind in ("new_solution", "add_to_solution"):
        kinds = {}
        for n in item.get("files", []):
            guessed = guess_file_kind(file_names.get(n, ""))
            picked = text(f"kind_{n}", guessed)
            kinds[n] = picked if picked in labels.FILE_KINDS else guessed
        v["kinds"] = kinds
    if kind in ("new_partner", "new_customer"):
        own = kind.removeprefix("new_")
        picked = text("as", own)
        v["as_kind"] = picked if picked in ("customer", "partner") else own  # 새 회사를 고객으로 둘지 파트너로 둘지 (명함 가져오기 확인 화면의 "분류")
    if kind == "new_partner":
        v.update(name=text("name", item.get("name")), contact=text("contact", item.get("contact")),
                 description=text("description", item.get("description")), memo=text("memo", item.get("memo")))
    elif kind == "new_customer":
        v.update(name=text("name", item.get("name")), industry=text("industry", item.get("industry")),
                 contact=text("contact", item.get("contact")), memo=text("memo", item.get("memo")))
    elif kind == "new_solution":
        v.update(name=text("name", item.get("name")), summary=text("summary", item.get("summary")),
                 description=text("description", item.get("description")), tags=text("tags", ", ".join(item.get("tags") or [])),
                 partner=text("partner", item.get("partner_id") or ""), partner_new=text("partner_new", item.get("partner_new")))
        suggested = bts.clean_suggestions(item.get("business_types"))
        v["business_types"] = ontology.clean_business_types(many("business_types", [s["code"] for s in suggested]))
        v["business_type_why"] = {s["code"]: s["reason"] for s in suggested}
        v["field"] = text("field", item.get("field_id") or "")
        v["field_ai"] = bool(item.get("field_id"))  # AI가 제안한 분야가 미리 골라져 있다 (화면 표시)
    elif kind == "add_to_solution":
        v["solution"] = text("solution", item.get("solution_id"))
    elif kind == "add_contact":
        v["target"] = text("target", item.get("target_id"))
        for field in CONTACT_FIELDS:
            v[field] = _flat(text(field, item.get(field)))[:CONTACT_CAPS[field]]
        v["target_ok"] = bool(fields and fields.flag(f"{key}__target_ok"))
    elif kind == "activity":
        d = item.get("draft") or {}
        fus = [f for f in d.get("follow_ups", []) if str(f.get("task", "")).strip()]
        dss = [x for x in d.get("demand_signals", []) if str(x.get("content", "")).strip()]
        matched = item.get("matched", {})
        v.update(
            kind=text("kind", d.get("kind")), date=text("date", d.get("date")), title=text("title", d.get("title")),
            summary_md=text("summary_md", item.get("summary_md")), raw_text=text("raw_text", item.get("raw_text")),
            fu_task=many("fu_task", [f.get("task", "") for f in fus]), fu_owner=many("fu_owner", [f.get("owner", "") for f in fus]),
            fu_due=many("fu_due", [f.get("due", "") for f in fus]),
            ds_customer=many("ds_customer", [x.get("customer", "") for x in dss]),
            ds_content=many("ds_content", [x.get("content", "") for x in dss]),
            ds_field=many("ds_field", [str(x.get("field_id") or "") for x in dss]),
            solution_ids=many("solution_ids", matched.get("solutions", [])),
            customer_ids=many("customer_ids", matched.get("customers", [])),
            project_ids=many("project_ids", matched["projects"] if "projects" in matched else matched.get("businesses", [])),  # 옛 정리안은 businesses 키
            partner_ids=many("partner_ids", matched.get("partners", [])),
        )
        names = {rel: [n.strip() for n in many(f"new_{rel}", []) if n.strip()] for rel in ("solutions", "customers", "partners")}
        v["new_options"] = {}
        for rel, checked in names.items():
            candidates = list(item.get("new", {}).get(rel, []))
            v["new_options"][rel] = [(n, n in checked) for n in candidates] + [(n, True) for n in checked if n not in candidates]
        v["new_names"] = {f"new_{rel}": [n for n, on in opts if on] for rel, opts in v["new_options"].items()}
        v["fu_rows"] = [{"task": t, "owner": o, "due": d_} for t, o, d_ in _rows(v["fu_task"], v["fu_owner"], v["fu_due"])]
        flagged = {d["row"] for d in item.get("dup_follow_ups", []) if isinstance(d.get("row"), int)}
        v["fu_drop"] = {n for n in (_digits(x) for x in (fields.many(f"{key}__fu_drop") if use else [])) if n in flagged}
        v["ds_rows"] = [{"customer": c, "content": t, "field_id": _digits(fd)} for c, t, fd in _rows(v["ds_customer"], v["ds_content"], v["ds_field"])]
        v["selected"] = {t: [n for n in (_digits(i) for i in v[f"{t}_ids"]) if n is not None]
                         for t in ontology.ACTIVITY_LINKS}
    return v


def kept_follow_up_positions(item: dict, v: dict) -> list[int]:
    """폼의 후속 조치 줄 번호(위치) 중 저장할 것. `v["fu_drop"]` 은 정리안에서 표시된 행 번호(빈 할 일을 뺀 줄 순서가
    아니라 초안의 행 번호)이므로, 표시된 행이 폼에서 몇 번째 줄인지 정리안의 초안으로 센다."""
    rows = (item.get("draft") or {}).get("follow_ups", [])
    tasks = v.get("fu_task", [])
    drop_positions = set()
    for n in v.get("fu_drop", ()):
        if n >= len(rows) or not str(rows[n].get("task", "")).strip():
            continue
        pos = sum(1 for r in rows[:n] if str(r.get("task", "")).strip())
        # 그 줄의 글을 사용자가 고쳐 다른 할 일이 됐다면 빼지 않는다
        if pos < len(tasks) and " ".join(str(tasks[pos]).split()) == " ".join(str(rows[n]["task"]).split()):
            drop_positions.add(pos)
    return [i for i in range(len(v["fu_task"])) if i not in drop_positions]


def _pad_list(values: list[str], n: int) -> list[str]:
    """분야 칸 줄 수를 내용 칸에 맞춘다 (모자라면 빈 값)."""
    return [*values[:n], *([""] * max(0, n - len(values)))]


def _rows(*columns: list[str]) -> list[tuple[str, ...]]:
    count = max((len(c) for c in columns), default=0)
    return [tuple((c[i] if i < len(c) else "").strip() for c in columns) for i in range(count)]


def item_error(item: dict, v: dict) -> str | None:
    """저장할 수 없는 입력이면 화면에 보일 문구."""
    label = labels.INTAKE_ITEM_KINDS.get(item["kind"], item["kind"])
    if item["kind"] in ("new_partner", "new_customer", "new_solution") and not v["name"].strip():
        return f"{label}: 이름을 적어 주세요."
    if item["kind"] == "add_contact" and not any(v[f].strip() for f in USABLE_CONTACT_FIELDS):
        return f"{label}: {NO_CONTACT_FIELD}"
    if item["kind"] == "activity" and not v["raw_text"].strip() and not v["summary_md"].strip():
        return f"{label}: 원문 메모나 정리한 내용을 적어 주세요."
    return None


def _file_names(intake: Intake) -> dict[int, str]:
    return {file_number(intake, f): f.original_name for f in intake.files}


plain_lines = ui.plain_lines  # 정리본 앞 몇 줄 (규칙은 ui.plain_lines 한 곳: 활동 기록 목록·검색의 한 줄 요약과 같다)


_SIG_SKIP = {"skip", "fu_drop", "fu_task", "fu_owner", "fu_due", "ds_customer", "ds_content", "ds_field", "selected", "new_names"}


def _signature(v: dict) -> dict:
    """사용자가 고쳤는지 비교할 값 (빈 줄·줄바꿈 방식·선택 순서 차이는 무시)."""
    def norm(x):
        return x.replace("\r\n", "\n") if isinstance(x, str) else x

    sig = {}
    for k, val in v.items():
        if k in _SIG_SKIP:
            continue
        if k.endswith("_ids"):
            sig[k] = sorted(str(x) for x in val)
        elif k in ("fu_rows", "ds_rows"):
            sig[k] = [tuple(norm(x) for x in r.values()) for r in val if any(x for x in r.values())]
        else:
            sig[k] = norm(val)
    return sig


CONTACT_MODELS = {t: ontology.model_for(t) for t in ontology.CONTACT_TYPES}  # 정의는 ontology


def contact_body(v: dict) -> str:
    """덧붙일 연락처 줄의 본문: `담당자 직책 · 전화 · 이메일 · 주소 · 메모` (빈 칸은 건너뛰고, 줄바꿈은 공백으로)."""
    who = " ".join(x for x in (_flat(v.get("person", "")), _flat(v.get("role", ""))) if x)
    parts = [who] + [_flat(v.get(f, "")) for f in ("phone", "email", "address", "note")]
    return " · ".join(p for p in parts if p)


def contact_source(files: list[IntakeFile]) -> str:
    """연락처 줄 끝에 적을 출처 말: 이름에 "명함" 이 든 파일이 있으면 명함, 아니면 파일 종류(사진·문서·음성)."""
    if any("명함" in f.original_name for f in files):
        return "명함"
    if any(getattr(f.intake, "source", "") == "cards" for f in files):
        return "명함 파일"
    kinds = list(dict.fromkeys(labels.INTAKE_FILE_KINDS.get(f.kind, "") for f in files))
    return "·".join(k for k in kinds if k)


def contact_line(v: dict, files: list[IntakeFile], today: date) -> str:
    """대상의 연락처 칸에 덧붙일 한 줄. 본문이 비면 빈 글."""
    body = contact_body(v)
    if not body:
        return ""
    source = contact_source(files)
    return f"{body} ({source + ', ' if source else ''}{today.isoformat()} 올리기)"


def _item_files(intake: Intake, item: dict) -> list[IntakeFile]:
    by_number = {file_number(intake, f): f for f in intake.files}
    return [by_number[n] for n in item.get("files", []) if n in by_number]


def _brief(db: Session, item: dict, v: dict, names: dict[int, str], intake: Intake) -> dict:
    """접힌 카드에 보일 요약."""
    from app import records

    kind = item["kind"]
    b: dict = {"title": "", "facts": []}
    if kind == "activity":
        b["title"] = v["title"].strip() or "(제목 없음)"
        b["date"], b["kind_label"] = v["date"], labels.ACTIVITY_KINDS.get(v["kind"], v["kind"])
        b["lines"] = plain_lines(v["summary_md"])
        b["tasks"] = [" · ".join(x for x in (r["task"].strip(), r["owner"].strip(), ui.iso_date_text(r["due"], date.today()) if r["due"] else "") if x) for r in v["fu_rows"] if r["task"].strip()]
        b["needs"] = [" · ".join(x for x in (r["content"].strip(), r["customer"].strip()) if x) for r in v["ds_rows"] if r["content"].strip()]
        linked = []
        for t, (model, _) in records.LINK_TYPES.items():
            for number in v["selected"][t]:
                obj = db.get(model, number)
                if obj is not None:
                    linked.append(obj.name)
        b["linked"] = linked
        b["new_names"] = [n for rel in ("solutions", "customers", "partners") for n, on in v["new_options"][rel] if on]
        b["new_candidates"] = [n for rel in ("solutions", "customers", "partners") for n, on in v["new_options"][rel] if not on]
        dups = {str(d.get("task", "")).strip() for d in item.get("dup_follow_ups", [])}
        titles = {i.get("key"): str((i.get("draft") or {}).get("title") or "").strip() or "(제목 없음)"
                  for i in (intake.plan or {}).get("items", []) if i.get("kind") == "activity"}
        b["dup_of"] = {str(d.get("task", "")).strip(): titles.get(d.get("of"), "") for d in item.get("dup_follow_ups", [])}
        b["dup_tasks"] = dups
        now = {r["task"].strip() for r in v["fu_rows"]}
        b["dup_rows"] = [{"row": d["row"], "task": str(d.get("task", "")).strip(), "checked": d["row"] in v["fu_drop"]}
                         for d in item.get("dup_follow_ups", []) if str(d.get("task", "")).strip() in now]
        b["dup_count"] = sum(1 for r in v["fu_rows"] if r["task"].strip() in dups)
    elif kind == "new_solution":
        b["title"] = v["name"].strip() or "(이름 없음)"
        partner = db.get(Partner, int(v["partner"])) if str(v["partner"]).isdecimal() and len(str(v["partner"])) < 18 else None
        b["partner"] = partner.name if partner is not None else v["partner_new"].strip()
        b["summary"] = v["summary"].strip()
        b["tags"] = [t.strip() for t in v["tags"].split(",") if t.strip()]
        b["business_types"] = v["business_types"]
        b["field"] = next((o.name for o in sfields.all_fields(db) if str(o.id) == str(v["field"])), "")
    elif kind == "add_to_solution":
        number = _digits(v["solution"])
        target = candidates.get_solution(db, number)
        b["title"] = target.name if target is not None else "(대상 솔루션을 골라 주세요)"
    elif kind == "add_contact":
        number = _digits(v["target"])
        target = db.get(CONTACT_MODELS[item["target_type"]], number) if number is not None else None
        stored = item.get("target_name")
        # 정리안을 만든 뒤 대상의 이름이 바뀌었으면 (또는 번호를 다른 기록이 물려받았으면) 같은 대상이라고 보여 주지 않는다
        same_id = not str(v["target"]).strip() or number == item.get("target_id")
        current = db.get(CONTACT_MODELS[item["target_type"]], item.get("target_id")) if same_id and item.get("target_id") is not None else None
        b["target_changed"] = bool(current is not None and stored and normalize_name(stored) != normalize_name(current.name))
        b["target_current"] = current.name if b["target_changed"] else ""
        b["title"] = "(대상을 다시 골라 주세요)" if b["target_changed"] else target.name if target is not None else "(대상을 골라 주세요)"
        b["line"] = contact_line(v, _item_files(intake, item), date.today())
        b["type_label"] = "파트너" if item["target_type"] == "partner" else "고객"
    elif kind in ("new_customer", "new_partner"):
        b["title"] = v["name"].strip() or "(이름 없음)"
        b["contact"] = v["contact"].strip()
        b["industry"] = v.get("industry", "").strip()
    return b


CARD_KIND_LABELS = {"unplaced": "정리하지 못한 것"}  # 명함 가져오기 묶음에서 항목 종류 이름이 다른 것


def plan_summary(intake: Intake) -> str:
    """정리안 확인 화면 맨 위 한 줄 (저장된 정리안 기준): "파일 7개에서 6건을 제안했어요 · 새 고객 1 · 솔루션에 자료 추가 2 · …".
    종류 이름은 ontology.INTAKE_ITEM_KINDS, 0 건인 종류는 뺀다 (정리하지 못한 파일은 건수에 넣지 않고 종류로만 센다)."""
    items = (intake.plan or {}).get("items", [])
    counts = {kind: sum(1 for it in items if it.get("kind") == kind) for kind in ontology.INTAKE_ITEM_KINDS}
    proposed = sum(n for kind, n in counts.items() if kind in SAVEABLE_KINDS)
    if intake.source == "cards":
        unplaced_cards = sum(int(it.get("line_count") or 0) for it in items if it.get("kind") == ontology.INTAKE_ITEM_UNPLACED)
        parts = [f"{CARD_KIND_LABELS.get(kind, ontology.INTAKE_ITEM_KINDS[kind])} {unplaced_cards if kind == ontology.INTAKE_ITEM_UNPLACED else n}" for kind, n in counts.items() if n]
        head = f"명함 {(intake.plan or {}).get('cards', 0)}장을 읽어 {proposed}건으로 정리했어요"
        return " · ".join([head, *parts])
    parts = [f"{ontology.INTAKE_ITEM_KINDS[kind]} {n}" for kind, n in counts.items() if n]
    return " · ".join([f"파일 {len(intake.files)}개에서 {proposed}건을 제안했어요", *parts])


def outcome_text(intake: Intake) -> str:
    """저장을 마친 묶음의 결과 한 줄: "6건 중 5건 저장 · 1건 제외" (저장 때 `plan["outcome"]` 에 적어 둔다. 옛 묶음은 빈 글)."""
    o = (intake.plan or {}).get("outcome")
    if not isinstance(o, dict) or not isinstance(o.get("proposed"), int):
        return ""
    text = f"{o['proposed']}건 중 {o['saved']}건 저장"
    return text + (f" · {o['excluded']}건 제외" if o.get("excluded") else "")


def saved_count(intake: Intake) -> tuple[int, int] | None:
    """저장을 마친 묶음의 (저장한 건수, 제안한 건수). 셈을 적어 두지 않던 옛 묶음은 None."""
    o = (intake.plan or {}).get("outcome")
    return (o["saved"], o["proposed"]) if isinstance(o, dict) and isinstance(o.get("proposed"), int) and isinstance(o.get("saved"), int) else None


def left_out(intake: Intake) -> str:
    """저장하지 않은 것을 말하는 한 줄 (없으면 빈 글): "나머지 1건은 저장하지 않았어요. 기록이 되지 않은 파일이 1개 있어요." """
    count, files = saved_count(intake), sum(1 for e in intake.result or [] if e.get("type") == "unsaved")
    rest = count[1] - count[0] if count else 0
    return " ".join(x for x in (f"나머지 {rest}건은 저장하지 않았어요." if rest > 0 else "", f"기록이 되지 않은 파일이 {files}개 있어요." if files else "") if x)


HANGUL_EXTS = (".hwp", ".hwpx")  # 한글 파일: 보관만 하고 글은 읽지 못한다 (app/extract.py)
HANGUL_ADVICE = "한글 파일은 글을 읽지 못해요. 한글에서 PDF로 저장해서 올려 주세요."


def unreadable_advice(intake: Intake) -> str:
    """실패한 묶음이 모두 읽을 수 없는 형식의 파일이면 어떻게 바꿔 올릴지 (다시 정리해도 같으므로). 아니면 빈 글."""
    if not intake.files or any(f.read_status != "unsupported" for f in intake.files):
        return ""
    if any(extension(f.original_name) in HANGUL_EXTS for f in intake.files):
        return HANGUL_ADVICE
    return "이 형식의 파일은 글을 읽지 못해요. PDF로 저장해서 올려 주세요."


def raw_source_number(item: dict) -> int | None:
    """활동 기록 항목의 원문이 된 파일 번호: 정리안에 적힌 `raw_from`, 없는 옛 정리안은 파일이 하나뿐일 때 그 파일."""
    if item.get("kind") != "activity":
        return None
    if isinstance(item.get("raw_from"), int):
        return item["raw_from"]
    files = item.get("files") or []
    return files[0] if len(files) == 1 else None


def review_cards(db: Session, intake: Intake, form=None, settings: Settings | None = None, viewer: User | None = None) -> list[dict]:
    """정리안 확인 화면의 항목 카드: `{"item", "v", "files", "ambiguous", "brief", "open"}`. `form` 이 있으면 제출한 값을 유지한다.
    `open` 은 고치기를 펼쳐 둘 카드 (저장할 수 없는 입력이거나, 제출한 값이 기본값과 다른 카드)."""
    from app import records

    fields = _Fields(form) if form is not None else None
    names = _file_names(intake)
    copies = earlier_copies(db, settings, intake, viewer) if settings is not None and viewer is not None else {}
    cards = []
    for item in (intake.plan or {}).get("items", []):
        v = item_values(item, fields, names)
        card = {"item": item, "v": v, "files": [(n, names.get(n, "")) for n in item.get("files", [])], "ambiguous": {},
                "file_ids": {file_number(intake, f): f.id for f in intake.files},
                "file_status": {file_number(intake, f): f.read_status for f in intake.files}}
        from_cards = intake.source == "cards"
        card["dup_notes"] = [] if from_cards else [{**copies[n], "number": n} for n in item.get("files", []) if n in copies]  # 명함 묶음은 화면 맨 위에 한 번만 알린다
        if fields is None and item.get("skip_default"):
            v["skip"] = True  # 이미 있는 연락처로 보이는 명함 (사용자가 풀 수 있다)
        if fields is None and copies.get(raw_source_number(item)) is not None:
            v["skip"] = True  # 원문 파일을 이미 저장한 활동 기록이면 처음부터 "이 항목 제외" (사용자가 풀 수 있다)
        if item["kind"] == "activity":
            for t, (model, rel) in records.LINK_TYPES.items():
                amb = item.get("ambiguous", {})
                card["ambiguous"][t] = records.ambiguous_view(db, model, amb[rel] if rel in amb else amb.get("businesses", []) if rel == "projects" else [])
        if item["kind"] != ontology.INTAKE_ITEM_UNPLACED:
            card["brief"] = _brief(db, item, v, names, intake)
            card["open"] = item_error(item, v) is not None or card["brief"].get("target_changed", False) or (
                fields is not None and _signature(v) != _signature(item_values(item, None, names)))
        cards.append(card)
    return cards


def _release_once(db: Session, intake_id: int, token: str, message: str) -> None:
    db.execute(
        update(Intake).where(Intake.id == intake_id, Intake.status == "applying", Intake.apply_token == token)
        .values(status="ready", error=message, apply_token=None)
    )
    db.commit()


def _release(db: Session, intake_id: int, token: str, message: str) -> None:
    """이 저장(token)이 선점한 묶음을 다시 확인 대기로 돌린다 (오류 문구와 함께). 그 사이 다른 저장이 선점했거나 다시 정리가 시작됐으면
    건드리지 않는다. 실패하면 한 번 더 해 보고, 그래도 안 되면 기록만 남긴다 (그 묶음은 화면의 "다시 확인" 이나 서버를 다시 시작할 때 풀린다)."""
    for attempt in (1, 2):
        try:
            _release_once(db, intake_id, token, message)
            return
        except Exception:  # noqa: BLE001
            db.rollback()
            log.exception("올리기 묶음 %s 를 확인 대기로 되돌리지 못했어요 (시도 %s)", intake_id, attempt)


APPLYING_STALE = timedelta(minutes=5)


def is_stale_applying(intake: Intake) -> bool:
    return intake.status == "applying" and datetime.now() - intake.updated_at > APPLYING_STALE


def recheck_applying(db: Session, intake: Intake) -> bool:
    """오래 저장 중으로 남은 묶음을 확인 대기로 되돌린다. 조건부 UPDATE 라 그 사이 끝났거나 아직 새로운 저장은 건드리지 않는다."""
    result = db.execute(
        update(Intake).where(Intake.id == intake.id, Intake.status == "applying", Intake.updated_at < datetime.now() - APPLYING_STALE)
        .values(status="ready", error=APPLY_INTERRUPTED, apply_token=None)
    )
    db.commit()
    db.refresh(intake)
    return result.rowcount == 1


def recover_applying(db: Session) -> int:
    """앱을 시작할 때 저장 중으로 남은 묶음을 확인 대기로 되돌린다. 저장은 한 번에 커밋되므로 그 묶음의 기록은 만들어지지 않았다."""
    result = db.execute(update(Intake).where(Intake.status == "applying").values(status="ready", error=APPLY_INTERRUPTED, apply_token=None))
    db.commit()
    return result.rowcount


def discard(db: Session, settings: Settings, intake: Intake) -> bool:
    """묶음을 버린다 (작업 폴더만 지우고 원본은 둔다). 저장 중이거나 저장이 끝난 묶음이면 False. 이미 버렸으면 True."""
    intake_id = intake.id
    result = db.execute(
        update(Intake).where(Intake.id == intake_id, Intake.status.in_(("uploaded", "analyzing", "ready", "failed")))
        .values(status="discarded")
    )
    db.commit()
    db.refresh(intake)
    if result.rowcount == 1:
        remove_workdir(settings, intake)
        return True
    return intake.status == "discarded"


class _Run:
    """저장 한 번의 진행 기록: 결과 목록, 이름으로 다시 찾을 기록, 지식 사본을 갱신할 기록."""

    def __init__(self, db: Session, settings: Settings, intake: Intake, user: User, extracted: dict[int, ExtractResult], copied: list[Path]):
        self.db, self.settings, self.intake, self.user = db, settings, intake, user
        self.extracted, self.copied = extracted, copied
        self.by_number = {file_number(intake, f): f for f in intake.files}
        # 이 저장이 새로 만드는 기록의 유래. 명함 파일 가져오기는 AI가 만들지 않았으므로 "AI 생성" 이 아닌 유래(import)다
        self.origin = origin.import_origin(intake.id) if intake.source == "cards" else origin.intake_origin(intake.id)
        self.result: list[dict] = []
        self.skipped: list[dict] = []
        self.same_files: list[str] = []  # 같은 내용이라 솔루션 자료로 만들지 않은 파일 ("이름 (이미 있는 자료 이름)")
        self.unsaved: list[dict] = []  # 저장하지 않은 파일 (정리하지 못한 파일, 제외한 항목의 파일)
        self.known: dict[str, dict[str, object]] = {"solutions": {}, "customers": {}, "partners": {}}
        self.sync: list = []
        self.file_texts: list[tuple] = []
        self.attached: set[tuple[int, int]] = set()
        # 이 저장 전에 있던 기록의 번호. 그 사이 지워진 번호를 이 저장에서 새로 만든 기록이 물려받아도 (SQLite 는 번호를 다시 쓴다) 섞이지 않는다.
        self.existing = {m: set(db.scalars(select(m.id))) for m in (Solution, Customer, Partner, Project)}

    def existing_id(self, model, value) -> int | None:
        number = _digits(value)
        return number if number in self.existing[model] else None

    def remember(self, rel: str, obj) -> None:
        self.known[rel][rel_key(rel, obj.name)] = obj
        if obj not in self.sync:
            self.sync.append(obj)

    def attach(self, solution: Solution, item: dict, v: dict) -> int:
        """항목의 파일을 솔루션 자료로 복사한다 (원본은 그대로 둔다). 만든 자료 수."""
        from app import records

        made = 0
        for number in item.get("files", []):
            f = self.by_number.get(number)
            if f is None or f.read_status != "ok" or (solution.id, f.id) in self.attached:
                continue
            src = stored_path(self.settings, f)

            def write(path: Path, src: Path = src) -> int:
                path.parent.mkdir(parents=True, exist_ok=True)
                self.copied.append(path)  # 복사하다 실패해도 지울 수 있게 먼저 적어 둔다
                shutil.copyfile(src, path)
                return path.stat().st_size

            try:
                saved = records.new_solution_file(self.db, self.settings, solution, f.original_name, v["kinds"][number], self.user,
                                                  write, extracted=self.extracted.get(f.id))
            except records.DuplicateFile as dup:  # 같은 내용의 자료가 이미 이 솔루션에 있다: 건너뛰고 알린다
                note = ""
                if dup.recovered is not None:  # 그 자료에 글이 없었다: 이번에 뽑은 글만 채운다
                    self.file_texts.append((dup.existing, dup.recovered))
                    note = ", 비어 있던 글을 채움"
                self.same_files.append(f"{f.original_name} (이미 있는 자료 {dup.existing.original_name}{note})")
                self.attached.add((solution.id, f.id))
                continue
            sf, extract = saved  # 크기 제한 없이 복사하므로 None 이 아니다
            self.attached.add((solution.id, f.id))
            self.file_texts.append((sf, extract))
            if not f.target_type:
                f.target_type, f.target_id = "solution", solution.id
            made += 1
        return made

    def partner_for(self, v: dict):
        """새 솔루션의 파트너: 고른 등록 파트너, 없으면 새 이름 (같은 이름이 있으면 그것)."""
        from app import records

        chosen = self.existing_id(Partner, v["partner"])
        if chosen is not None:
            return self.db.get(Partner, chosen)
        if v["partner_new"].strip():
            partner, created = records.get_or_create(self.db, Partner, v["partner_new"], self.user, origin=self.origin)
            if created:
                self.result.append({"type": "partner", "id": partner.id, "label": partner.name})
            if partner is not None:
                self.remember("partners", partner)
            return partner
        return None


def _same_note(run) -> str:
    """방금 처리한 항목에서 같은 내용이라 건너뛴 자료 안내 (한 번 보이고 비운다)."""
    if not run.same_files:
        return ""
    text = f" — 같은 내용이라 건너뜀: {', '.join(run.same_files)}"
    run.same_files.clear()
    return text


def _item_title(item: dict, v: dict) -> str:
    return str(v.get("title") or v.get("name") or item.get("solution_name") or item.get("target_name") or "").strip()


def _unsaved_files(intake: Intake, chosen: list[tuple[dict, dict]], fields: _Fields, names: dict[int, str]) -> list[dict]:
    """저장하지 않은 파일: 정리하지 못한 파일과, 제외한 항목에만 쓰인 파일. 확인 화면이 작업 폴더 없이 보여 줄 수 있게
    저장 결과에 이름·이유·파일 번호를 적어 둔다."""
    by_number = {file_number(intake, f): f for f in intake.files}
    used = {n for item, _ in chosen for n in item.get("files", [])}
    out: list[dict] = []
    seen: set[int] = set()
    for item in (intake.plan or {}).get("items", []):
        if item["kind"] == ontology.INTAKE_ITEM_UNPLACED:
            reason = str(item.get("reason") or "").strip() or NOT_PLACED
        elif item["kind"] in SAVEABLE_KINDS and fields.flag(f"skip_{item['key']}"):
            title = _item_title(item, item_values(item, fields, names))
            reason = f"직접 제외한 항목 ({labels.INTAKE_ITEM_KINDS[item['kind']]}{': ' + title if title else ''})"
        else:
            continue
        for n in item.get("files", []):
            f = by_number.get(n)
            if f is None or n in used or n in seen:
                continue
            seen.add(n)
            out.append({"type": "unsaved", "id": None, "label": f.original_name, "reason": reason, "file_id": f.id})
    return out


def _extract_for_solutions(settings: Settings, intake: Intake, chosen: list[tuple[dict, dict]]) -> dict[int, ExtractResult]:
    """솔루션 자료가 될 파일의 글을 미리 읽는다 (쓰기 트랜잭션을 길게 잡지 않으려고 저장 전에). 사진 등은 읽지 않고 보관만."""
    by_number = {file_number(intake, f): f for f in intake.files}
    out: dict[int, ExtractResult] = {}
    for item, _ in chosen:
        if item["kind"] not in ("new_solution", "add_to_solution"):
            continue
        for number in item.get("files", []):
            f = by_number.get(number)
            if f is None or f.read_status != "ok" or f.id in out:
                continue
            if f.kind != "document":
                out[f.id] = ExtractResult("unsupported", "")
                continue
            result = extract_text(stored_path(settings, f))
            if result.status != "ok" and (first := _first_text(work_dir(settings, intake) / doc_copy_name(number, f))):
                result = ExtractResult("ok", first)  # 올린 뒤 원본에 DRM 이 걸렸다: 정리할 때 뽑아 둔 글을 쓴다
            out[f.id] = result
    return out


def _phone_key(text: str) -> str:
    """전화번호 비교용 숫자: 숫자만 남기고, 앞의 국가 번호 82 는 0 으로 (+82 10-1234-5678 = 010-1234-5678)."""
    digits = _digits_only(text)
    if digits.startswith("82") and len(digits) > 9:
        digits = "0" + digits[2:].lstrip("0")
    return digits


def _phone_keys(text: str) -> set[str]:
    """글 안의 전화번호들 (숫자 비교용). 전화 모양이 아니어도 5자리 이상 숫자 덩어리는 번호로 본다 (내선)."""
    found = {_phone_key(m.group(0)) for m in _PHONE.finditer(text)}
    found |= {m.group(0) for m in re.finditer(r"(?<![\d\-])\d{5,}(?![\d\-])", text)}
    return {k for k in found if len(k) >= 5}


def _email_keys(text: str) -> set[str]:
    return {m.group(0).lower() for m in _EMAIL.finditer(text)}


def _already_listed(existing: str, v: dict) -> bool:
    """덧붙일 연락처가 이미 적혀 있는가. 새 연락처의 전화·이메일이 하나라도 있고 모두 이미 있으며(전화는 숫자만·국가 번호 맞춰,
    이메일은 대소문자 무시·주소 전체 비교), 담당자 이름이 있으면 그 이름도 이미 적혀 있을 때만 그렇다.
    전화·이메일이 하나도 없으면 같은 본문이 이미 있는지만 본다."""
    phones = _phone_keys(v["phone"]) or ({_phone_key(v["phone"])} if len(_phone_key(v["phone"])) >= 5 else set())
    emails = _email_keys(v["email"]) or ({v["email"].strip().lower()} if v["email"].strip() else set())
    if not phones and not emails:
        body = contact_body(v)
        return bool(body) and body.lower() in _flat(existing).lower()
    if not phones <= _phone_keys(existing) or not emails <= _email_keys(existing):
        return False
    person = re.sub(r"\s+", "", _flat(v.get("person", ""))).lower()
    return not person or person in re.sub(r"\s+", "", _flat(existing)).lower()


def _pick_target(run: _Run, model, raw, plan_id) -> tuple[int | None, bool]:
    """대상 고르기: (번호, 정리안의 대상인가). 폼에 비지 않은 값이 있고 정리안의 번호와 다르면 직접 고른 것이라
    같은 종류의 실제 기록일 때만 쓴다 (아니면 None: 정리안 대상으로 돌아가지 않고 건너뛴다). 폼에 값이 없거나 비어 있으면 정리안의 대상."""
    text = str(raw if raw is not None else "").strip()
    if text and _digits(text) != _digits(plan_id):
        return run.existing_id(model, text), False
    return run.existing_id(model, plan_id), True


def _skip(run: _Run, kind: str, reason: str, files: list[dict], label: str = "") -> None:
    title = f"{labels.INTAKE_ITEM_KINDS[kind]}: {label + ' — ' if label else ''}{reason}"
    run.skipped.append({"type": "skipped", "id": None, "label": title, "reason": reason, "files": files})


def _append_contact(run: _Run, item: dict, v: dict) -> None:
    """연락처 덧붙이기: 대상의 연락처 칸 끝에 한 줄을 더한다. 기존 글은 바꾸지 않고, 같은 전화·이메일이 있으면 건너뛴다.
    읽기-수정-쓰기 사이에 다른 저장이 끼어도 한 줄도 잃지 않게, 쓰기 잠금을 먼저 잡고 다시 읽은 뒤 SQL 한 문장으로 덧붙인다."""
    model, db = CONTACT_MODELS[item["target_type"]], run.db
    table = model.__table__
    files = [{"id": f.id, "name": f.original_name} for f in _item_files(run.intake, item)]
    gone = CONTACT_TARGET_GONE[item["target_type"]]
    target, from_plan = _pick_target(run, model, v["target"], item.get("target_id"))
    if target is None:
        _skip(run, "add_contact", gone, files)
        return
    # 쓰기 잠금: 이 문장 뒤의 읽기는 다른 저장이 이미 끝낸 값을 본다. 행이 없으면 그 사이 지워진 것이다
    if db.execute(update(table).where(table.c.id == target).values(id=table.c.id)).rowcount != 1:
        _skip(run, "add_contact", gone, files)
        return
    obj = db.get(model, target)
    if obj is None:
        _skip(run, "add_contact", gone, files)
        return
    db.refresh(obj)
    stored = item.get("target_name")
    # 번호를 다시 쓰는 다른 기록이거나 이름이 바뀐 기록을 정리안의 번호로 가리키게 된 경우 (사용자가 같은 대상이라고 확인했으면 쓴다)
    if from_plan and not v.get("target_ok") and stored and normalize_name(stored) != normalize_name(obj.name):
        _skip(run, "add_contact", CONTACT_TARGET_CHANGED, files)
        return
    if _flat(v.get("person", "")):  # 사람 이름이 있으면 담당자 기록만 만든다 (영업 D: 연락처 글에는 덧붙이지 않는다)
        _add_person(run, item, v, obj, files)
        return
    if _already_listed(obj.contact or "", v):
        _skip(run, "add_contact", CONTACT_EXISTS, files, obj.name)
        return
    line = contact_line(v, _item_files(run.intake, item), date.today())
    col = table.c.contact
    appended = case((func.trim(func.coalesce(col, ""), " \t\r\n") == "", line), else_=func.rtrim(col, "\r\n") + "\n" + line)
    db.execute(update(table).where(table.c.id == target).values(contact=appended))
    db.refresh(obj)  # 덧붙인 값을 읽어 와야 지식 사본이 새 값으로 써진다
    for f in _item_files(run.intake, item):
        if not f.target_type and run.intake.source != "cards":  # 명함 파일 하나가 여러 회사의 것이라 한 회사에 묶지 않는다
            f.target_type, f.target_id = item["target_type"], obj.id
    run.remember("partners" if item["target_type"] == "partner" else "customers", obj)
    run.result.append({"type": item["target_type"], "id": obj.id, "label": f"{obj.name} (연락처 추가)"})


def _new_contact(run: _Run, company, company_type: str, fields: dict):
    """회사에 담당자 기록 하나를 만든다 (유래 = 이 묶음). 같은 사람이 이미 있으면 None."""
    from app import contacts as ct
    from app.models import Contact

    if ct.same_person(company.contacts, fields["name"], " ".join((fields["phone"], fields["office_phone"])), fields["email"]) is not None:
        return None
    person = Contact(**fields, created_by_id=run.user.id, origin_type=run.origin[0], origin_id=run.origin[1])
    setattr(person, company_type, company)
    run.db.add(person)
    run.db.flush()
    return person


def _add_person(run: _Run, item: dict, v: dict, obj, files: list[dict]) -> None:
    from app import contacts as ct

    from app import contact_suggestions as cs

    incoming = ct.from_intake(v)
    same = ct.same_person(obj.contacts, v["person"], v["phone"], v["email"])
    if same is not None:  # 같은 사람: 담당자는 그대로, 바뀐 직함·번호·이메일은 제안으로 (④)
        n = cs.propose_changes(run.db, same, incoming, run.origin)
        _skip(run, "add_contact", CONTACT_PERSON_EXISTS + (f", 바뀐 정보 {n}건 제안" if n else ""), files, f"{obj.name} {same.name}")
        return
    twin = cs.same_name(obj, incoming["name"]) if (incoming["phone"] or incoming["email"]) else None
    if twin is not None:  # 이름만 같고 번호·이메일이 모두 다르다: 만들지 않고 묻는다 (사용자 결정 2026-11-27)
        cs.propose_person(run.db, twin, incoming, run.origin)
        _skip(run, "add_contact", CONTACT_NAME_TWIN, files, f"{obj.name} {twin.name}")
        return
    person = _new_contact(run, obj, item["target_type"], incoming)
    for f in _item_files(run.intake, item):
        if not f.target_type and run.intake.source != "cards":
            f.target_type, f.target_id = item["target_type"], obj.id
    run.remember("partners" if item["target_type"] == "partner" else "customers", obj)
    run.result.append({"type": item["target_type"], "id": obj.id, "label": f"{obj.name} (담당자 추가: {person.name})"})


def _propose_skipped_cards(run: _Run, items: list[dict]) -> None:
    """명함 확인 화면에서 처음부터 제외된 같은 사람 명함: 담당자는 만들지 않고 바뀐 정보만 제안으로 올린다 (④)."""
    from app import contact_suggestions as cs
    from app import contacts as ct

    for item in items:
        target = run.db.get(CONTACT_MODELS[item["target_type"]], item.get("target_id"))
        if target is None:
            continue
        same = ct.same_person(target.contacts, item.get("person", ""), item.get("phone", ""), item.get("email", ""))
        if same is None:
            continue
        n = cs.propose_changes(run.db, same, ct.from_intake(item), run.origin)
        if n:
            run.result.append({"type": item["target_type"], "id": target.id, "label": f"{target.name} · {same.name} (바뀐 정보 {n}건 제안)"})
        else:  # 저장 셈(run.skipped)에는 넣지 않는다: 사람이 제외한 항목이다
            reason = "이미 있는 담당자, 바뀐 정보 없음"
            run.result.append({"type": "skipped", "id": None, "label": f"{labels.INTAKE_ITEM_KINDS['add_contact']}: {target.name} {same.name} — {reason}",
                               "reason": reason, "files": []})


def _people_into(run: _Run, company, company_type: str, people: list[dict]) -> int:
    """새 회사 항목의 연락처 글에서 이름이 잡힌 줄을 담당자로 (같은 사람은 건너뛴다). 만든 수."""
    return sum(1 for fields in people if _new_contact(run, company, company_type, fields) is not None)


def _people_note(n: int) -> str:
    return f" (담당자 {n}명 추가)" if n else ""


def entity_kind(item: dict, v: dict) -> str:
    """새 회사 항목이 실제로 만들 종류: 정리안의 종류, 확인 화면에서 "분류" 를 바꿨으면 그것 (`new_customer` / `new_partner`)."""
    if item["kind"] in ("new_customer", "new_partner") and v.get("as_kind") in ("customer", "partner"):
        return "new_" + v["as_kind"]
    return item["kind"]


def _create_records(run: _Run, chosen: list[tuple[dict, dict]]) -> None:
    """고른 항목으로 기록을 만든다 (커밋하지 않는다): 파트너, 고객, 솔루션, 솔루션 자료, 활동 기록 순서."""
    from app import contacts as ct
    from app import records

    db, user = run.db, run.user
    partners_for: dict[str, object] = {}
    for item, v in chosen:
        if entity_kind(item, v) == "new_partner":
            people, rest = ct.split_for_new_company(v["contact"])  # 영업 D: 이름이 잡힌 줄은 담당자로, 남은 줄만 연락처 메모로
            partner, created = records.get_or_create(db, Partner, v["name"], user, origin=run.origin, contact=rest.strip(),
                                                     description=v.get("description", "").strip(), memo=v["memo"].strip())
            if partner is not None:
                made = _people_into(run, partner, "partner", people)
                if created:
                    run.result.append({"type": "partner", "id": partner.id, "label": partner.name + _people_note(made)})
                elif made:
                    run.result.append({"type": "partner", "id": partner.id, "label": f"{partner.name} (이미 있는 파트너에 담당자 {made}명 추가)"})
            run.remember("partners", partner)
    for item, v in chosen:
        if item["kind"] == "new_solution":
            partners_for[item["key"]] = run.partner_for(v)
    for item, v in chosen:
        if entity_kind(item, v) == "new_customer":
            people, rest = ct.split_for_new_company(v["contact"])
            customer, created = records.get_or_create(db, Customer, v["name"], user, origin=run.origin, industry=v.get("industry", "").strip(),
                                                      contact=rest.strip(), memo=v["memo"].strip())
            if customer is not None:
                made = _people_into(run, customer, "customer", people)
                if created:
                    run.result.append({"type": "customer", "id": customer.id, "label": customer.name + _people_note(made)})
                elif made:
                    run.result.append({"type": "customer", "id": customer.id, "label": f"{customer.name} (이미 있는 고객에 담당자 {made}명 추가)"})
            run.remember("customers", customer)

    for item, v in chosen:
        if item["kind"] != "new_solution":
            continue
        partner = partners_for.get(item["key"])
        tags = ",".join(t for t in (p.strip() for p in v["tags"].split(",")) if t)
        solution, created = records.get_or_create(
            db, Solution, v["name"], user, origin=run.origin, summary=v["summary"].strip(), description=v["description"].strip(), tags=tags,
            partner_id=partner.id if partner is not None else None,
        )
        if created:  # 새로 만든 솔루션에만 (이미 있던 솔루션의 사업방식은 AI 정리가 건드리지 않는다)
            bts.apply_solution(solution, [(c, "") for c in v["business_types"]])
            solution.field_id = sfields.resolve_form(db, v.get("field", ""))[0]  # 사용 중인 분야일 때만 (그 사이 지웠거나 껐으면 비운다)
        made = run.attach(solution, item, v)
        run.remember("solutions", solution)
        label = solution.name if created else f"{solution.name} (이미 등록된 솔루션에 자료 {made}개 추가)"
        run.result.append({"type": "solution", "id": solution.id, "label": label + _same_note(run)})
    for item, v in chosen:
        if item["kind"] != "add_to_solution":
            continue
        target, from_plan = _pick_target(run, Solution, v["solution"], item.get("solution_id"))
        reason = TARGET_GONE
        if target is not None and from_plan:
            current = candidates.get_solution(db, target)
            stored = item.get("solution_name")
            # 번호를 다시 쓰는 다른 솔루션이거나 이름이 바뀐 경우는 대상이 바뀐 것으로 본다
            if current is None or (stored and normalize_name(stored) != normalize_name(current.name)):
                target, reason = None, TARGET_CHANGED
        if target is None:
            files = [{"id": run.by_number[n].id, "name": run.by_number[n].original_name} for n in item.get("files", []) if n in run.by_number]
            _skip(run, "add_to_solution", reason, files)
            continue
        solution = db.get(Solution, target)
        made = run.attach(solution, item, v)
        run.remember("solutions", solution)
        run.result.append({"type": "solution", "id": solution.id, "label": f"{solution.name} (자료 {made}개 추가)" + _same_note(run)})
    for item, v in chosen:
        if item["kind"] == "add_contact":
            _append_contact(run, item, v)

    db.flush()
    for item, v in chosen:
        if item["kind"] != "activity":
            continue
        keep = kept_follow_up_positions(item, v)

        def pick(column: list[str], keep=keep) -> list[str]:
            return [column[i] if i < len(column) else "" for i in keep]
        a = Activity(created_by_id=user.id, raw_text=v["raw_text"].strip(), origin_type=run.origin[0], origin_id=run.origin[1])
        db.add(a)
        ids = {t: [i for i in v[f"{t}_ids"] if run.existing_id(model, i) is not None] for t, (model, _) in records.LINK_TYPES.items()}
        for rel, t in (("solutions", "solution"), ("customers", "customer"), ("partners", "partner")):
            for name in item.get("new", {}).get(rel, []):  # 이 묶음에서 만들었거나 같은 이름으로 찾은 기록과도 연결한다
                obj = run.known[rel].get(rel_key(rel, name))
                if obj is not None and str(obj.id) not in ids[t]:
                    ids[t].append(str(obj.id))
        records.apply_activity_fields(
            db, user, a, kind=v["kind"], date_=v["date"], title=v["title"], raw_text=v["raw_text"].strip(), summary_md=v["summary_md"],
            fu_task=pick(v["fu_task"]), fu_owner=pick(v["fu_owner"]), fu_due=pick(v["fu_due"]), fu_done=[],
            ds_customer=v["ds_customer"], ds_content=v["ds_content"], ds_field=_pad_list(v["ds_field"], len(v["ds_content"])),
            solution_ids=ids["solution"], customer_ids=ids["customer"], project_ids=ids["project"], partner_ids=ids["partner"],
            new_solutions=v["new_names"]["new_solutions"], new_customers=v["new_names"]["new_customers"],
            new_partners=v["new_names"]["new_partners"], origin=run.origin,
        )
        db.flush()
        attended = records.auto_link_contacts(db, a, ((item.get("draft") or {}).get("attendees") or []))  # 참석한 담당자 (확인 화면 칩 없음: 정확히 맞는 사람만)
        records.spread_contacts(a)
        for number in item.get("files", []):
            f = run.by_number.get(number)
            if f is not None:  # 활동 기록이 우선: 솔루션에는 자기 사본이 이미 있다
                f.target_type, f.target_id = "activity", a.id
        run.result.append({"type": "activity", "id": a.id, "label": (a.title or "(제목 없음)") + (f" (참석 담당자 {attended}명 연결)" if attended else "")})
        run.sync.append(a)
    run.result.extend(run.skipped)
    run.result.extend(run.unsaved)


def _sync_knowledge(db: Session, mirror: KnowledgeMirror, run: _Run) -> None:
    """커밋 뒤에 만들거나 바뀐 기록과, 그 사본에 이름이 적히는 연결된 기록의 지식 사본을 다시 쓴다."""
    from app import records

    objs: list = []
    seen: set = set()

    def add(obj) -> None:
        if obj is not None and (type(obj), obj.id) not in seen:
            seen.add((type(obj), obj.id))
            objs.append(obj)

    for obj in run.sync:
        add(obj)
        if isinstance(obj, Activity):
            for related in records.linked(obj):
                add(related)
        if isinstance(obj, Solution):
            add(obj.partner)
    for obj in objs:
        db.refresh(obj)
    for sf, extract in run.file_texts:
        if extract.status == "ok":
            mirror.keep_file_text(run.settings.uploads_dir, sf, extract.text)
    for obj in objs:
        mirror.sync(obj)


def apply(db: Session, settings: Settings, mirror: KnowledgeMirror, intake: Intake, user: User, form) -> list[dict]:
    """확인 화면의 폼 값을 반영해 기록을 만든다. `[{"type", "id", "label"}]` (저장하지 못한 항목은 type "skipped").

    항목 종류·번호·파일 번호·솔루션 번호는 저장된 정리안(`intake.plan`)에서만 오고, 폼은 고친 글 값, 제외 표시,
    연결·대상 선택만 준다 (고른 번호는 실제로 있는 기록일 때만 쓴다). 입력 오류와 "저장할 항목이 없어요." 는 ValueError,
    확인 대기 상태가 아니거나 다른 요청이 먼저 저장하면 NotReady, 저장 도중 오류는 ApplyFailed (아무것도 남기지 않고 ready 로 돌린다)."""
    if intake.status != "ready":
        raise NotReady
    plan = intake.plan
    fields, names = _Fields(form), _file_names(intake)
    chosen: list[tuple[dict, dict]] = []
    for item in (plan or {}).get("items", []):
        if item["kind"] not in SAVEABLE_KINDS or fields.flag(f"skip_{item['key']}"):
            continue
        v = item_values(item, fields, names)
        if error := item_error(item, v):
            raise ValueError(error)
        chosen.append((item, v))
    dup_cards = [it for it in (plan or {}).get("items", []) if it.get("dup_person") and fields.flag(f"skip_{it['key']}")]
    if not chosen and not dup_cards:  # 같은 사람 명함만 있으면 바뀐 정보 제안을 위해 저장을 진행한다
        raise ValueError(NOTHING_TO_SAVE)

    intake_id = intake.id
    # 느린 글 추출은 선점 전에 한다 (선점 구간을 짧게 두어 "다시 확인" 과 겹칠 일을 줄인다). 새 기록이 필요 없는 일이다.
    try:
        extracted = _extract_for_solutions(settings, intake, chosen)
    except Exception as e:  # noqa: BLE001 - 아직 선점 전이라 되돌릴 것이 없다
        db.rollback()
        log.exception("올리기 묶음 %s 글 추출 실패", intake_id)
        raise ApplyFailed(APPLY_FAILED) from e
    db.commit()  # 읽기 트랜잭션을 끝내고, 선점 UPDATE 를 짧은 쓰기 트랜잭션으로 한다
    token = secrets.token_hex(16)
    claimed = db.execute(
        update(Intake).where(Intake.id == intake_id, Intake.status == "ready")
        .values(status="applying", error="", apply_token=token)
    )
    db.commit()
    if claimed.rowcount != 1:
        db.refresh(intake)
        raise NotReady

    copied: list[Path] = []
    try:
        db.refresh(intake)
        if intake.plan != plan:  # 선점 사이에 다시 정리되어 정리안이 바뀌었다
            raise NotReady
        run = _Run(db, settings, intake, user, extracted, copied)
        run.unsaved = _unsaved_files(intake, chosen, fields, names)
        _create_records(run, chosen)
        _propose_skipped_cards(run, dup_cards)
        proposed = sum(1 for it in (plan or {}).get("items", []) if it["kind"] in SAVEABLE_KINDS)
        saved_n = len(chosen) - len(run.skipped)  # 제외 = 직접 뺀 항목 + 저장하지 못하고 건너뛴 항목
        outcome = {"proposed": proposed, "saved": saved_n, "excluded": proposed - saved_n}
        # 끝내는 전환은 내 선점일 때만 된다: 그 사이 "다시 확인" 으로 풀렸거나 다른 저장·정리가 시작됐으면 모두 되돌린다
        done = db.execute(
            update(Intake).where(Intake.id == intake_id, Intake.status == "applying", Intake.apply_token == token)
            .values(status="applied", result=list(run.result), plan={**(plan or {}), "outcome": outcome}, applied_at=datetime.now(), error="", apply_token=None)
        )
        if done.rowcount != 1:
            raise Superseded(SAVE_SUPERSEDED)
        db.commit()
    except BaseException as e:
        for path in copied:  # 파일을 먼저 지운다 (rollback 이 실패해도 복사본이 남지 않게)
            path.unlink(missing_ok=True)
            try:
                path.parent.rmdir()  # 새 솔루션의 빈 폴더 (자료가 남은 폴더는 그대로 둔다)
            except OSError:
                pass
        db.rollback()
        if isinstance(e, Superseded):
            db.refresh(intake)  # 이 저장의 선점은 이미 없다. 다른 쪽의 상태를 건드리지 않는다
            raise
        _release(db, intake_id, token, PLAN_CHANGED if isinstance(e, NotReady) else APPLY_FAILED)
        db.refresh(intake)
        if isinstance(e, NotReady):
            raise
        if isinstance(e, Exception):
            log.exception("올리기 묶음 %s 저장 실패", intake_id)
            raise ApplyFailed(APPLY_FAILED) from e
        raise
    try:
        _sync_knowledge(db, mirror, run)
    except Exception:  # noqa: BLE001 - 기록은 이미 저장됐다. 지식 사본은 `rebuild-knowledge` 로 다시 만들 수 있다
        log.exception("올리기 묶음 %s 지식 사본 갱신 실패", intake_id)
    finally:
        remove_workdir(settings, intake)
    return run.result
