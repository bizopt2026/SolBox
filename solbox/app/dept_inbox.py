"""본부 영업기회 자동 가져오기 (2026-12-10): 받은 편지함 폴더에 놓인 SAP 영업기회 엑셀을 스케줄러가 가져온다.

엑셀을 놓는 일은 서버 밖의 Windows 작업(`scripts/sap_sync.ps1`, 매주 목요일)이 하고 (영업기회 파이프라인 앱이 받은 엑셀을 복사, 그 앱이 없는 PC 는 SAP 에서 직접)
여기는 폴더만 본다. 받는 작업과 서버가 같은 PC 가 아니어도 공유 폴더를 `dept_inbox_dir` 로 정하면 된다.

- 다 써진 파일만 집는다: 이름이 `.`·`~$` 로 시작하지 않는 .xlsx/.xlsm 이고 마지막으로 바뀐 지 `SETTLE` 가 지난 것.
- 여러 개가 쌓여 있으면 가장 새 파일 하나만 가져오고 나머지는 `skipped/` 로 옮긴다 (옛 주 스냅숏을 차례로 덮으면
  "바뀐 건" 이 엉뚱해진다).
- 가져온 원본은 손으로 올린 것과 같이 `uploads/dept_opportunities/<가져오기 번호>_<이름>` 으로 옮긴다.
  읽을 수 없는 파일은 `failed/` 로 옮기고 오류를 남긴다 (가져오기 화면에 보인다).
- 바로 앞에 가져온 것과 내용이 같은 파일은 `skipped/` 로 옮긴다 (같은 엑셀이 두 길로 들어와도 브리핑과 "이번 신규"가 다시 만들어지지 않게).
- 사람이 보지 않고 가져오므로, 열이 빠졌거나 지금 목록의 건이 많이 사라지는 파일(본부·기간 조건이 달라졌을 수 있다)은 가져오지 않고
  `failed/` 로 옮긴다 (`why_not`). 맞는 파일이면 관리자가 손으로 올린다.
- 옮기지 못한 파일(Windows 에서 잡혀 있음)을 다시 가져오지 않도록 마지막으로 가져온 파일의 이름·크기·시각을 기억한다.
"""
from __future__ import annotations

import hashlib
import logging
import threading
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import dept_opps, guards
from app.ai import gate
from app.models import AppSetting, DeptOpportunity

log = logging.getLogger(__name__)

SETTLE = timedelta(seconds=30)  # 받는 쪽이 아직 쓰고 있을 수 있는 파일은 이만큼 기다린다
EXTS = (".xlsx", ".xlsm")
STATUS_FILE = "sap-sync-status.txt"  # scripts/sap_sync.ps1 이 마지막 결과를 한 줄로 적는 파일 (`시각|OK·FAIL|글`)
ACCOUNT_FILE = "sap-sync-account.txt"  # 받기 작업이 돈 PC·Windows 계정·저장한 SAP 계정이 있었는지 (`시각|PC|도메인\\이름|1·0·P`, P = 파이프라인 엑셀을 같이 써 SAP 에 로그인하지 않음). SAP 아이디·비밀번호는 없다
LAST_KEY = "dept_inbox_last"  # {"at", "file", "import_id", "sig"}
AUTO_IDS_KEY = "dept_inbox_import_ids"  # 자동으로 가져온 가져오기 번호 (최근 AUTO_IDS_KEEP 개, 이력의 "사람" 칸에 "자동")
AUTO_IDS_KEEP = 100
LOST_MIN, LOST_SHARE = 20, 0.3  # 지금 목록에서 이만큼 넘게(건수와 비율 모두) 사라지면 조건이 다른 엑셀로 본다
ERROR_KEY = "dept_inbox_error"  # {"at", "file", "message", "sig", "path"}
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


def _move(p: Path, dest: Path) -> Path | None:
    """옮긴 자리. 옮기지 못했으면 None."""
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            dest = dest.with_name(f"{dest.stem}-{datetime.now():%H%M%S%f}{dest.suffix}")
        p.replace(dest)
        return dest
    except OSError:
        log.warning("본부 영업기회 자동 가져오기: 파일을 옮기지 못했어요 (%s)", p.name)
        return None


def _digest(p: Path) -> str:
    try:
        with p.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    except OSError:
        return ""


def _same_as_last(db: Session, settings, p: Path) -> bool:
    """바로 앞 가져오기의 원본과 내용이 같은가 (손으로 올린 것도 본다)."""
    imp = dept_opps.latest_import(db)
    if imp is None:
        return False
    olds = list((settings.uploads_dir / "dept_opportunities").glob(f"{imp.id}_*"))
    return bool(olds) and _digest(p) != "" and _digest(p) in {_digest(o) for o in olds}


def _filled(db: Session, field: str) -> bool:
    col = getattr(DeptOpportunity, field)
    conds = [DeptOpportunity.active.is_(True), col.is_not(None)] + ([col != ""] if field in dept_opps.TEXT_FIELDS else [])
    return db.scalar(select(DeptOpportunity.id).where(*conds).limit(1)) is not None


def why_not(db: Session, parsed: dept_opps.Parsed) -> str | None:
    """저절로 가져오면 안 되는 까닭. 괜찮으면 None."""
    gone = [h for h in parsed.missing if _filled(db, dept_opps.HEADER_MAP[h])]  # 원래 없던 열은 괜찮다: 지금 값이 있는 열이 빠지면 그 값이 모두 지워진다
    if gone:
        return f"엑셀에 열이 빠져 있어 가져오지 않았어요 ({', '.join(gone)}). SAP 표의 열 구성이 바뀌었는지 확인해 주세요."
    have = set(db.scalars(select(DeptOpportunity.code).where(DeptOpportunity.active.is_(True))))
    lost = len(have - {r.code for r in parsed.rows})
    if lost > LOST_MIN and lost > len(have) * LOST_SHARE:
        return (f"지금 목록 {len(have):,}건 가운데 {lost:,}건이 이 엑셀에 없어요. 본부나 기간 조건이 다른 엑셀일 수 있어 가져오지 않았어요.")
    return None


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
        if _same_as_last(db, settings, newest) and _move(newest, folder / "skipped" / newest.name):
            log.info("본부 영업기회 자동 가져오기: 마지막으로 가져온 것과 같은 엑셀이라 건너뛰었어요 (%s)", newest.name)
            return None
        try:
            parsed = dept_opps.parse_workbook(newest, newest.name)
            if why := why_not(db, parsed):
                raise dept_opps.DeptImportError(why)
        except dept_opps.DeptImportError as e:
            err = {"at": now.isoformat(), "file": newest.name, "message": e.message, "sig": sig, "path": str(newest)}
            _put(db, ERROR_KEY, err)
            db.commit()
            if moved := _move(newest, folder / "failed" / newest.name):
                _put(db, ERROR_KEY, {**err, "path": str(moved)})  # 화면이 "어느 파일을 손으로 올릴지" 알려 준다
                db.commit()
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
    """SAP 받기 작업이 마지막으로 돈 PC·Windows 계정: {"at", "pc", "user", "saved", "shared"}. `shared` = 파이프라인 엑셀을 같이 써 SAP 에 로그인하지 않음. 없거나 읽을 수 없으면 None."""
    try:
        with (folder / ACCOUNT_FILE).open(encoding="utf-8-sig", errors="replace") as f:
            parts = [p.strip()[:120] for p in f.readline(600).split("|")]
    except OSError:
        return None
    if len(parts) != 4 or not parts[1] or not parts[2]:
        return None
    return {"at": _when(parts[0]), "pc": parts[1], "user": parts[2], "saved": parts[3] == "1", "shared": parts[3] == "P"}


def auto_import_ids(db: Session) -> set[int]:
    ids = _get(db, AUTO_IDS_KEY)
    return {i for i in ids if isinstance(i, int)} if isinstance(ids, list) else set()


def open_error(db: Session) -> dict | None:
    """아직 풀리지 않은 자동 가져오기 오류. 그 뒤에 손으로든 저절로든 가져왔으면 끝난 일이다."""
    err = _get(db, ERROR_KEY)
    if not isinstance(err, dict):
        return None
    at, imp = _when(err.get("at")), dept_opps.latest_import(db)
    return None if at and imp is not None and imp.created_at > at else {**err, "at": at}


def status(db: Session, settings) -> dict:
    """가져오기 화면의 "자동 가져오기" 카드에 쓰는 값."""
    folder = inbox_dir(settings)
    last = _get(db, LAST_KEY)
    err = _get(db, ERROR_KEY)
    done = {v.get("sig") for v in (last, err) if isinstance(v, dict)}
    left = [p for p in waiting(folder, datetime.now()) if _sig(p) not in done]
    last = {**last, "at": _when(last.get("at"))} if isinstance(last, dict) else None
    return {
        "folder": str(folder),
        "exists": folder.is_dir(),
        "last": last,
        "error": open_error(db),
        "sync": read_sync_status(folder),
        "waiting": len(left),
    }
