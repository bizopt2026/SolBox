"""통째로 지운 솔루션·사업 방향·과제의 올린 원본 지우기 (보안팀 재현 2026-12-30).

- **지울 때** (`after_delete`): 커밋한 뒤 파일마다 따로 지운다. 하나가 다른 프로그램에 열려 있어도 나머지는 지우고, 남은 것이 있으면 알림 코드로
  알린다. 예외를 올리지 않는다: 기록은 이미 지워졌으므로 뒤이은 지식 사본 갱신이 빠지면 안 된다.
- **서버를 시작할 때** (`clean_at_start`): 그때 남은 원본을 지운다. 되돌릴 수 없으므로 아래가 **모두** 맞는 파일만 지우고, 하나라도 아니면 남겨 알린다.
  1. 대상(솔루션·사업 방향·과제)이 DB 에 없고 삭제 기록(`deletion_logs`)에 있다. DB 에 없다는 것만으로는 지우지 않는다 (DB 가 비었거나 옛 백업일 수 있다).
  2. 자료도 삭제 기록에 있고, 그 기록의 보관 이름·대상 번호가 파일과 같다. 같은 번호의 자료 줄이 살아 있지 않고, 살아 있는 어느 자료 줄도 이 파일을 가리키지 않는다.
  3. 파일이 지운 때보다 먼저 생겼다. 뒤에 생겼으면 백업에서 일부러 되돌린 것일 수 있다.
  4. 정해진 업로드 폴더 안의 보통 파일이다 (폴더·파일이 링크이면 건드리지 않는다).
- 남은 것은 로그와 `AppSetting` `leftover_originals` 에 적고, 관리자의 운영 경고 줄(`ops_warnings`)이 보여 준다. 파일이 없어지면 경고도 사라진다."""
from __future__ import annotations

import logging
import os
import re
import stat
import threading
import time
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import candidates, file_texts
from app.knowledge import TEXT_OWNERS
from app.models import AppSetting, DeletionLog, SolutionFile

log = logging.getLogger(__name__)

KEY = "leftover_originals"  # {"locked": [uploads/ 아래 경로], "unclear": [...]}: 시작할 때 지우지 못한 원본
KEPT = 100  # 종류마다 적어 두는 경로 수 (전체는 로그에)
TRIES, WAIT_S = 20, 0.1  # 잠깐 잡힌 파일(백신·백업)을 기다리는 횟수·간격: 파일마다가 아니라 대상 하나를 지울 때 모두 합쳐서
_STORED = re.compile(r"([0-9]+)(?:\.[A-Za-z0-9]{1,10})?")  # 보관 이름 `<자료 번호><확장자>` (`records.new_solution_file`)
_NUMBER = re.compile(r"[1-9][0-9]*")


def _key(path: Path) -> str:
    """같은 파일인지 견주는 글 (`..` 을 풀고, Windows 는 대소문자를 가리지 않는다)."""
    return os.path.normcase(os.path.normpath(path))


def _safe_folder(uploads_dir: Path, kind: str, number: int) -> Path | None:
    """대상의 업로드 폴더. 폴더나 그 위가 링크여서 정해진 자리가 아니면 None."""
    folder = file_texts.folder_of(uploads_dir, kind, number)
    expected = file_texts.folder_of(Path(uploads_dir).resolve(), kind, number)
    return folder if _key(folder.resolve()) == _key(expected) else None


def _is_plain(path: Path) -> bool:
    return stat.S_ISREG(path.lstat().st_mode)


def _used(db: Session, uploads_dir: Path) -> set[str]:
    """살아 있는 자료 줄이 가리키는 파일 모두."""
    return {_key(file_texts.folder_of(uploads_dir, kind, number) / name)
            for kind, _, file_model, column in TEXT_OWNERS
            for number, name in db.execute(select(getattr(file_model, column), file_model.stored_name)) if number is not None and name}


def _remove(paths: list[Path]) -> list[Path]:
    """파일마다 따로 지운다. 못 지운 것을 돌려준다."""
    left = list(paths)
    for tries_left in reversed(range(TRIES)):
        still = []
        for path in left:
            try:
                path.unlink(missing_ok=True)
            except OSError as e:
                still.append(path)
                if not tries_left:
                    log.warning("지운 기록의 원본 파일을 지우지 못했어요: %s (%s)", path, e)
        left = still
        if not left:
            break
        if tries_left:
            time.sleep(WAIT_S)
    return left


def _drop_folder(folder: Path) -> None:
    """비었을 때만 지운다."""
    try:
        folder.rmdir()
    except OSError:
        pass  # 남은 것이 있거나 이미 없다


# ---------- 지울 때 ----------

def after_delete(db: Session, uploads_dir: Path, kind: str, number: int, names: list[str]) -> str:
    """대상을 지우고 커밋한 뒤에 부른다: 올린 원본(`names` = 지우기 전에 읽어 둔 보관 이름)과 뽑아 둔 글을 지우고 알림 코드를 돌려준다. 예외를 올리지 않는다."""
    try:
        with file_texts.LOCK:  # 뒤에서 도는 글 옮기기가 되살리지 않게
            folder = _safe_folder(uploads_dir, kind, number)
            if folder is None:
                log.warning("업로드 폴더가 링크라서 지우지 않았어요: %s", file_texts.folder_of(uploads_dir, kind, number))
                return "deleted_files_left"
            used, sure, left = _used(db, uploads_dir), [], []
            for name in filter(None, names):
                path = folder / name
                if not os.path.lexists(path):
                    continue
                if _STORED.fullmatch(name) and _is_plain(path) and _key(path) not in used:
                    sure.append(path)
                else:
                    log.warning("이 기록만의 원본인지 확실하지 않아 지우지 않았어요: %s", path)
                    left.append(path)
            left += _remove(sure)
            text_left = not file_texts.drop_all(folder)
            _drop_folder(folder)
        return "deleted_files_left" if left else "deleted_text_left" if text_left else "deleted"
    except Exception:  # noqa: BLE001 - 기록은 이미 지워졌다: 화면에는 "남았다"고 알리고 지식 사본 갱신은 이어 간다
        db.rollback()
        log.exception("지운 %s %s번의 원본을 정리하지 못했어요", kind, number)
        return "deleted_files_left"


# ---------- 시작할 때 ----------

def _numbers(root: Path) -> list[int]:
    return sorted(int(p.name) for p in root.iterdir() if _NUMBER.fullmatch(p.name)) if root.is_dir() else []


def _log_of(db: Session, target_type: str, number: int) -> DeletionLog | None:
    return db.scalar(select(DeletionLog).where(DeletionLog.target_type == target_type, DeletionLog.target_id == number)
                     .order_by(DeletionLog.id.desc()).limit(1))


def _surely_deleted(db: Session, path: Path, file_model, column: str, number: int, used: set[str]) -> bool:
    """이 파일이 지운 자료의 원본이 틀림없는지 (모듈 설명의 2~4)."""
    name = _STORED.fullmatch(path.name)
    if name is None or not _is_plain(path) or _key(path) in used:
        return False
    file_id = int(name[1])
    if db.scalar(select(file_model.id).where(file_model.id == file_id)) is not None:
        return False
    gone = _log_of(db, "solution_file" if file_model is SolutionFile else "workspace_file", file_id)
    if gone is None or not isinstance(gone.snapshot, dict) or gone.snapshot.get("stored_name") != path.name or gone.snapshot.get(column) != number:
        return False
    st = path.lstat()
    return datetime.fromtimestamp(max(st.st_mtime, st.st_ctime)) <= gone.deleted_at  # Windows 의 st_ctime 은 만든 때: 백업에서 복사해 넣으면 새로 찍힌다


def _look(db: Session, uploads_dir: Path, stop: threading.Event | None) -> tuple[list[Path], list[Path]]:
    """확실한 것은 지우고 (지우지 못한 원본, 확실하지 않아 남긴 원본)을 돌려준다."""
    locked: list[Path] = []
    unclear: list[Path] = []
    for kind, model, file_model, column in TEXT_OWNERS:
        for number in _numbers(uploads_dir / file_texts.FOLDERS[kind]):
            if stop is not None and stop.is_set():
                return locked, unclear
            db.rollback()  # 지금의 DB 를 본다 (서버는 이미 요청을 받고 있다)
            alive = db.scalar(select(model.id).where(model.id == number).execution_options(**candidates.WITH)) is not None  # 리서치 자료의 원본도 살아 있는 원본이다
            logged = _log_of(db, kind, number) is not None
            if alive and not logged:
                continue
            folder = _safe_folder(uploads_dir, kind, number)
            if folder is None or not folder.is_dir():
                unclear.append(file_texts.folder_of(uploads_dir, kind, number))
                continue
            used, texts, sure = _used(db, uploads_dir), set(file_texts.made_files(folder)), []
            for path in sorted(folder.iterdir()):
                if path in texts or (alive and _key(path) in used):
                    continue
                if not alive and logged and _surely_deleted(db, path, file_model, column, number, used):
                    log.info("지운 기록의 원본이 남아 있어 지워요: %s", path)
                    sure.append(path)
                else:
                    log.warning("지워도 되는지 확실하지 않아 원본을 남겨 둬요: %s", path)
                    unclear.append(path)
            locked += _remove(sure)
            if not alive and logged:
                _drop_folder(folder)
    return locked, unclear


def clean_at_start(db: Session, uploads_dir: Path, *, stop: threading.Event | None = None) -> None:
    """서버를 시작할 때 한 번 (지식 사본 다시 만들기 다음). DB 를 읽지 못하면 아무것도 지우지 않는다. 예외를 올리지 않는다."""
    try:
        uploads_dir = Path(uploads_dir)
        locked, unclear = _look(db, uploads_dir, stop)
        found = {name: [p.relative_to(uploads_dir).as_posix() for p in paths[:KEPT]] for name, paths in (("locked", locked), ("unclear", unclear)) if paths}
        db.rollback()
        row = db.get(AppSetting, KEY)
        if (row.value if row is not None else None) == (found or None):
            return
        if row is None:
            db.add(AppSetting(key=KEY, value=found))
        else:
            row.value = found or None
        db.commit()
    except Exception:  # noqa: BLE001 - 서버는 그대로 뜬다. 다음 시작 때 다시 한다
        db.rollback()
        log.exception("지운 기록의 남은 원본을 정리하지 못했어요")


def remaining(db: Session, uploads_dir: Path) -> dict[str, list[str]]:
    """시작할 때 남긴 원본 가운데 아직 있는 것: {"locked": [...], "unclear": [...]} (운영 경고 줄)."""
    row = db.get(AppSetting, KEY)
    value = row.value if row is not None and isinstance(row.value, dict) else {}
    return {name: [p for p in value.get(name) or [] if os.path.lexists(Path(uploads_dir) / p)] for name in ("locked", "unclear")}
