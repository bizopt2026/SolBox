"""본부 영업기회 자동 가져오기 (2026-12-10): 받은 편지함 폴더에 놓인 SAP 영업기회 엑셀을 스케줄러가 가져온다.

SAP 에서 엑셀을 받는 일은 서버 밖의 Windows 작업(`scripts/sap_sync.ps1`, 매주 목요일, SAP GUI 가 있는 로그온 세션)이 하고
여기는 폴더만 본다. 받는 작업과 서버가 같은 PC 가 아니어도 공유 폴더를 `dept_inbox_dir` 로 정하면 된다.

- 다 써진 파일만 집는다: 이름이 `.`·`~$` 로 시작하지 않는 .xlsx/.xlsm 이고 마지막으로 바뀐 지 `SETTLE` 가 지난 것.
- 여러 개가 쌓여 있으면 가장 새 파일 하나만 가져오고 나머지는 `skipped/` 로 옮긴다 (옛 주 스냅숏을 차례로 덮으면
  "바뀐 건" 이 엉뚱해진다).
- 가져온 원본은 손으로 올린 것과 같이 `uploads/dept_opportunities/<가져오기 번호>_<이름>` 으로 옮긴다.
  읽을 수 없는 파일은 `failed/` 로 옮기고 오류를 남긴다 (가져오기 화면에 보인다).
- 옮기지 못한 파일(Windows 에서 잡혀 있음)을 다시 가져오지 않도록 마지막으로 가져온 파일의 이름·크기·시각을 기억한다.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import dept_opps, guards
from app.ai import gate
from app.models import AppSetting

log = logging.getLogger(__name__)

SETTLE = timedelta(seconds=30)  # 받는 쪽이 아직 쓰고 있을 수 있는 파일은 이만큼 기다린다
EXTS = (".xlsx", ".xlsm")
STATUS_FILE = "sap-sync-status.txt"  # scripts/sap_sync.ps1 이 마지막 결과를 한 줄로 적는 파일 (`시각|OK·FAIL|글`)
ACCOUNT_FILE = "sap-sync-account.txt"  # 받기 작업이 돈 PC·Windows 계정·저장한 SAP 계정이 있었는지 (`시각|PC|도메인\\이름|1·0`). SAP 아이디·비밀번호는 없다
LAST_KEY = "dept_inbox_last"  # {"at", "file", "import_id", "sig"}
AUTO_IDS_KEY = "dept_inbox_import_ids"  # 자동으로 가져온 가져오기 번호 (최근 AUTO_IDS_KEEP 개, 이력의 "사람" 칸에 "자동")
AUTO_IDS_KEEP = 100
ERROR_KEY = "dept_inbox_error"  # {"at", "file", "message", "sig"}
_LOCK = threading.Lock()


def inbox_dir(settings) -> Path:
    return settings.dept_inbox_dir or settings.data_dir / "dept_inbox"


def _sig(p: Path) -> str:
    try:
        st = p.stat()
    except OSError:
        return ""
    return f"{p.name}|{st.st_size}|{int(st.st_mtime)}"


def waiting(folder: Path, now: datetime) -> list[Path]:
    """가져올 수 있는 파일 (오래된 것부터). 폴더가 없으면 빈 목록."""
    if not folder.is_dir():
        return []
    out = []
    for p in folder.iterdir():
        if not p.is_file() or p.name.startswith((".", "~$")) or p.suffix.lower() not in EXTS:
            continue
        try:
            mtime = datetime.fromtimestamp(p.stat().st_mtime)
        except OSError:
            continue
        if now - mtime >= SETTLE:
            out.append((mtime, p.name, p))
    return [p for _, _, p in sorted(out)]


def _get(db: Session, key: str):
    row = db.get(AppSetting, key)
    return None if row is None else row.value


def _put(db: Session, key: str, value) -> None:
    row = db.get(AppSetting, key)
    if value is None:
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


def _move(p: Path, dest: Path) -> bool:
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            dest = dest.with_name(f"{dest.stem}-{datetime.now():%H%M%S%f}{dest.suffix}")
        p.replace(dest)
        return True
    except OSError:
        log.warning("본부 영업기회 자동 가져오기: 파일을 옮기지 못했어요 (%s)", p.name)
        return False


def run(app, now: datetime) -> int | None:
    """한 번 본다. 가져왔으면 가져오기 번호, 아니면 None. 예외는 부른 쪽(스케줄러 tick)이 막는다."""
    if not _LOCK.acquire(blocking=False):
        return None
    try:
        return _run(app, now)
    finally:
        _LOCK.release()


def _run(app, now: datetime) -> int | None:
    settings = app.state.settings
    folder = inbox_dir(settings)
    files = waiting(folder, now)
    if not files:
        return None
    with app.state.session_factory() as db:
        done = {v.get("sig") for v in (_get(db, LAST_KEY), _get(db, ERROR_KEY)) if isinstance(v, dict)}
        files = [p for p in files if _sig(p) not in done]  # 옮기지 못해 남은, 이미 가져왔거나 읽지 못한 파일
        if not files:
            return None
        newest, older = files[-1], files[:-1]
        for p in older:
            _move(p, folder / "skipped" / p.name)
        if older:
            log.info("본부 영업기회 자동 가져오기: 옛 파일 %d개는 건너뛰었어요 (가장 새 파일만 가져와요)", len(older))
        sig = _sig(newest)
        try:
            parsed = dept_opps.parse_workbook(newest, newest.name)
        except dept_opps.DeptImportError as e:
            _put(db, ERROR_KEY, {"at": now.isoformat(), "file": newest.name, "message": e.message, "sig": sig})
            db.commit()
            _move(newest, folder / "failed" / newest.name)
            log.warning("본부 영업기회 자동 가져오기 실패 (%s): %s", newest.name, e.message)
            return None
        imp = dept_opps.apply_import(db, parsed, filename=newest.name, user_id=None, now=now)
        _put(db, LAST_KEY, {"at": now.isoformat(), "file": newest.name, "import_id": imp.id, "sig": sig})
        _put(db, ERROR_KEY, None)
        ids = _get(db, AUTO_IDS_KEY)
        _put(db, AUTO_IDS_KEY, ([i for i in ids if isinstance(i, int)] if isinstance(ids, list) else [])[-(AUTO_IDS_KEEP - 1):] + [imp.id])
        db.commit()
        imp_id = imp.id
        log.info("본부 영업기회 자동 가져오기: %s (새 %d · 바뀜 %d · 빠짐 %d)", newest.name, imp.created, imp.updated, imp.removed)
        _move(newest, settings.uploads_dir / "dept_opportunities" / f"{imp_id}_{newest.name}")
        if not gate.ai_is_off(app):
            try:
                dept_opps.start_briefing(db, imp, None)
            except (OperationalError, guards.WriteBusy):  # 가져오기는 이미 저장됐다: 브리핑만 버린다 (대시보드에서 다시 만들 수 있다)
                db.rollback()
                log.warning("본부 영업기회 브리핑 작업이 쓰기 잠금에 막혀 건너뜀 (가져오기 %s)", imp_id)
        return imp_id


def _when(v) -> datetime | None:
    try:
        return datetime.fromisoformat(str(v).strip())
    except ValueError:
        return None


def read_sync_status(folder: Path) -> dict | None:
    """SAP 받기 작업이 남긴 마지막 결과 한 줄: {"at", "ok", "message"}. 없거나 읽을 수 없으면 None."""
    try:
        line = (folder / STATUS_FILE).read_text(encoding="utf-8-sig", errors="replace").strip().splitlines()[0]
    except (OSError, IndexError):
        return None
    parts = line.split("|", 2)
    if len(parts) < 2:
        return None
    return {"at": _when(parts[0]), "ok": parts[1].strip().upper() == "OK", "message": parts[2].strip() if len(parts) > 2 else ""}


def read_sync_account(folder: Path) -> dict | None:
    """SAP 받기 작업이 마지막으로 돈 PC·Windows 계정: {"at", "pc", "user", "saved"}. 없거나 읽을 수 없으면 None."""
    try:
        with (folder / ACCOUNT_FILE).open(encoding="utf-8-sig", errors="replace") as f:
            parts = [p.strip()[:120] for p in f.readline(600).split("|")]
    except OSError:
        return None
    if len(parts) != 4 or not parts[1] or not parts[2]:
        return None
    return {"at": _when(parts[0]), "pc": parts[1], "user": parts[2], "saved": parts[3] == "1"}


def auto_import_ids(db: Session) -> set[int]:
    ids = _get(db, AUTO_IDS_KEY)
    return {i for i in ids if isinstance(i, int)} if isinstance(ids, list) else set()


def status(db: Session, settings) -> dict:
    """가져오기 화면의 "자동 가져오기" 카드에 쓰는 값."""
    folder = inbox_dir(settings)
    last = _get(db, LAST_KEY)
    err = _get(db, ERROR_KEY)
    done = {v.get("sig") for v in (last, err) if isinstance(v, dict)}
    left = [p for p in waiting(folder, datetime.now()) if _sig(p) not in done]
    last = {**last, "at": _when(last.get("at"))} if isinstance(last, dict) else None
    err = {**err, "at": _when(err.get("at"))} if isinstance(err, dict) else None
    return {
        "folder": str(folder),
        "exists": folder.is_dir(),
        "last": last,
        "error": err,
        "sync": read_sync_status(folder),
        "waiting": len(left),
    }
