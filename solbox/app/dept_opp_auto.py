"""본부 영업기회 엑셀 자동 가져오기 (2026-12-10, 사용자 결정: 매주 목요일 14:30).

솔박스는 SAP 에 접속하지 않는다. SAP(ZPSE0001)에서 받은 엑셀을 설정 `dept_opp_import_dir` 폴더에 두면,
매주 목요일 14:30 부터 그 폴더에서 **마지막 가져오기보다 나중에 생긴 가장 새 엑셀** 하나를 가져온다.

- 처음 켠 때는 지난 예정 시각을 따라잡지 않고 다음 목요일 14:30 부터 한다.
- 그 시각에 새 파일이 없으면 다음 예정 시각(다음 주 목요일 14:30) 전까지 1분마다 다시 본다 (파일을 늦게 둬도 그 주에 들어온다).
- 이미 손으로 가져온 파일(가져오기 시각보다 먼저 생긴 파일)은 다시 가져오지 않는다.
- 읽지 못한 파일(문서보안·다른 엑셀)은 그 파일이 바뀔 때까지 다시 시도하지 않고, 가져오기 화면에 이유를 보인다.
- 원본 폴더의 파일은 옮기거나 지우지 않는다. 사본을 `uploads/dept_opportunities/<가져오기 번호>_<이름>` 에 둔다 (손 가져오기와 같다).
- 가져오기 뒤 브리핑 AI 작업은 손 가져오기처럼 넣는다 (AI 가 꺼져 있으면 넣지 않는다).
"""
from __future__ import annotations

import json
import logging
import shutil
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy.exc import OperationalError

from app import dept_opps, guards
from app.models import AppSetting

log = logging.getLogger(__name__)

WEEKDAY = 3  # 목요일 (월요일 = 0)
HOUR, MINUTE = 14, 30
SETTLE = timedelta(minutes=1)  # 이보다 최근에 바뀐 파일은 아직 쓰는 중일 수 있어 다음 점검에 본다
EXTS = (".xlsx", ".xlsm")
SLOT_KEY = "dept_auto_last_slot"  # 가져오기를 끝낸 마지막 예정 시각
STATUS_KEY = "dept_auto_status"  # 마지막 점검 결과 (가져오기 화면이 읽는다)
FAILED_KEY = "dept_auto_failed"  # 읽지 못한 파일의 지문 (바뀔 때까지 다시 하지 않는다)
IMPORTS_KEY = "dept_auto_imports"  # 자동으로 한 가져오기 번호 (최근 50개, 화면의 "사람" 칸에 "자동")
KEEP_IDS = 50

SCHEDULE_TEXT = "매주 목요일 14:30"


def latest_slot(now: datetime) -> datetime:
    """now 이전(같은 시각 포함)의 가장 최근 목요일 14:30."""
    slot = (now - timedelta(days=(now.weekday() - WEEKDAY) % 7)).replace(hour=HOUR, minute=MINUTE, second=0, microsecond=0)
    return slot - timedelta(days=7) if slot > now else slot


def _get(db, key: str) -> str | None:
    row = db.get(AppSetting, key)
    return row.value if row is not None else None


def _put(db, key: str, value: str) -> None:
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    elif row.value != value:
        row.value = value


def status(db) -> dict:
    """가져오기 화면에 보일 마지막 결과 ({"at", "kind", "file", "message", "import_id"}). 없으면 빈 dict."""
    raw = _get(db, STATUS_KEY)
    try:
        v = json.loads(raw) if raw else {}
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def auto_import_ids(db) -> set[int]:
    raw = _get(db, IMPORTS_KEY)
    try:
        v = json.loads(raw) if raw else []
    except ValueError:
        return set()
    return {i for i in v if isinstance(i, int)} if isinstance(v, list) else set()


def _set_status(db, now: datetime, kind: str, file: str = "", message: str = "", import_id: int | None = None) -> None:
    """같은 결과면 시각만 바뀌므로 쓰지 않는다 (1분마다 DB 를 쓰지 않게)."""
    old = status(db)
    if old.get("kind") == kind and old.get("file") == file and kind in ("waiting", "no_folder"):
        return
    _put(db, STATUS_KEY, json.dumps({"at": now.isoformat(timespec="minutes"), "kind": kind, "file": file,
                                     "message": message, "import_id": import_id}, ensure_ascii=False))
    db.commit()


def _fingerprint(p: Path, st) -> str:
    return f"{p.name}|{st.st_size}|{int(st.st_mtime)}"


def newest_file(folder: Path, now: datetime) -> tuple[Path, object] | None:
    """폴더 바로 안의 가장 최근에 바뀐 엑셀 (엑셀이 여는 동안 만드는 `~$` 파일·숨은 파일·아직 쓰는 중인 파일은 뺀다)."""
    best = None
    for p in folder.iterdir():
        if p.suffix.lower() not in EXTS or p.name.startswith(("~$", ".")):
            continue
        try:
            if not p.is_file():
                continue
            st = p.stat()
        except OSError:
            continue
        if now - datetime.fromtimestamp(st.st_mtime) < SETTLE:
            continue
        if best is None or st.st_mtime > best[1].st_mtime:
            best = (p, st)
    return best


def run(app, now: datetime) -> bool:
    """예정 시각이 지났고 새 파일이 있으면 가져온다. 가져왔으면 True."""
    folder = getattr(app.state.settings, "dept_opp_import_dir", None)
    if folder is None:
        return False
    slot = latest_slot(now)
    with app.state.session_factory() as db:
        done = _get(db, SLOT_KEY)
        if done is None:  # 처음 켠 때: 지난 예정 시각은 따라잡지 않고 다음 목요일 14:30 부터 (켜자마자 가져오지 않는다)
            start = slot - timedelta(days=7) if now == slot else slot
            _put(db, SLOT_KEY, start.isoformat())
            db.commit()
            done = start.isoformat()
        try:
            if done and datetime.fromisoformat(done) >= slot:
                return False
        except ValueError:
            pass
        if not folder.is_dir():
            _set_status(db, now, "no_folder", message=str(folder))
            return False
        found = newest_file(folder, now)
        last = dept_opps.latest_import(db)
        if found is None or (last is not None and datetime.fromtimestamp(found[1].st_mtime) <= last.created_at):
            _set_status(db, now, "waiting")
            return False
        path, st = found
        fp = _fingerprint(path, st)
        if _get(db, FAILED_KEY) == fp:
            return False
        settings = app.state.settings
        dest = settings.uploads_dir / "dept_opportunities"
        dest.mkdir(parents=True, exist_ok=True)
        tmp = dest / f".incoming-{uuid.uuid4().hex}{path.suffix.lower()}"
        try:
            try:
                shutil.copyfile(path, tmp)
            except OSError as e:  # 동기화 중이거나 다른 프로그램이 잡고 있다: 다음 점검에 다시
                log.warning("본부 영업기회 자동 가져오기: 파일을 복사하지 못했어요 (%s): %s", path.name, e)
                return False
            try:
                parsed = dept_opps.parse_workbook(tmp, path.name)
            except dept_opps.DeptImportError as e:
                _put(db, FAILED_KEY, fp)
                _set_status(db, now, "error", path.name, e.message)
                log.warning("본부 영업기회 자동 가져오기 실패 (%s): %s", path.name, e.message)
                return False
            imp = dept_opps.apply_import(db, parsed, filename=path.name, user_id=None, now=now)
            ids = sorted(auto_import_ids(db) | {imp.id})[-KEEP_IDS:]
            _put(db, IMPORTS_KEY, json.dumps(ids))
            _put(db, SLOT_KEY, slot.isoformat())
            db.commit()
            try:
                tmp.replace(dest / f"{imp.id}_{path.name}")
            except OSError:
                pass
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
        from app.ai import gate

        db.info["ai_off"] = gate.ai_is_off(app)
        try:
            dept_opps.start_briefing(db, imp, None)
        except (OperationalError, guards.WriteBusy):
            db.rollback()
            log.warning("본부 영업기회 브리핑 작업이 쓰기 잠금에 막혀 건너뜀 (자동 가져오기 %s)", imp.id)
        _set_status(db, now, "done", path.name, f"새 {imp.created} · 바뀜 {imp.updated} · 빠짐 {imp.removed} · 건너뜀 {imp.skipped}", imp.id)
        log.info("본부 영업기회 자동 가져오기: %s (가져오기 %s)", path.name, imp.id)
        return True
