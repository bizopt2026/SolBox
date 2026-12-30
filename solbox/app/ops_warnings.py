"""운영 경고 줄 (2026-12-15 종합 검토): 자동 작업이 멈췄거나 실패한 것을 관리자에게 알리는 한 줄.

관리자가 홈이나 관리 화면을 열 때 `base.html` 이 맨 위에 그린다. 자동 작업(스케줄러)이 켜진 서버에서만 본다:
꺼 둔 서버는 백업·공고 받기를 손으로 하므로 시스템 화면의 안내로 충분하다.
- 백업: 마지막 백업이 없거나 36시간보다 오래됨 (매일 자동 백업이 하루 넘게 빠졌다).
- 일일 작업 실패: 마지막 일일 작업(백업·폼 표 정리)이 실패했고 아직 성공하지 못함 (`scheduler.DAILY_ERROR_KEY`).
- 남은 원본: 통째로 지운 솔루션·사업 방향·과제의 원본을 서버를 시작할 때도 지우지 못했거나, 지워도 되는지 확실하지 않아 남겼다 (`leftovers`).
- 조달청 입찰 공고: 인증키가 있는데 마지막 성공이 24시간보다 오래됨, 또는 아직 한 번도 성공하지 못하고 실패함.
글은 여기 한 곳에만 있다. 사용자가 쓴 글은 들어가지 않는다 (조달청 오류 글은 `bids` 가 만든 글)."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import NamedTuple

from sqlalchemy.orm import Session

from app.models import AppSetting

BACKUP_MAX_AGE = timedelta(hours=36)
BIDS_MAX_AGE = timedelta(hours=24)
DAILY_ERROR_KEY = "daily_last_error"  # {"at", "jobs": [작업 함수 이름]}: 마지막 일일 작업이 실패했을 때만 있다
JOB_LABELS = {"_backup_job": "백업", "_form_token_job": "폼 표 정리"}


class OpsWarning(NamedTuple):
    code: str  # "backup" / "daily" / "leftover_locked" / "leftover_unclear" / "bids"
    text: str
    href: str


def ago(then: datetime, now: datetime) -> str:
    """"30시간" / "3일": 48시간까지는 시간, 그 뒤는 날."""
    hours = max(0, int((now - then).total_seconds() // 3600))
    return f"{hours}시간" if hours < 48 else f"{hours // 24}일"


def _backup(settings, now: datetime) -> OpsWarning | None:
    from app import backup

    last = backup.latest(settings.backup_dir)
    if last is None:
        return OpsWarning("backup", "백업이 아직 없어요", "/admin/system#backup-card")
    if now - last["created_at"] > BACKUP_MAX_AGE:
        return OpsWarning("backup", f"마지막 백업이 {ago(last['created_at'], now)} 전이에요", "/admin/system#backup-card")
    return None


def _daily(db: Session) -> OpsWarning | None:
    row = db.get(AppSetting, DAILY_ERROR_KEY)
    if row is None or not isinstance(row.value, dict):
        return None
    names = [JOB_LABELS.get(str(j), "일일 작업") for j in row.value.get("jobs") or []]
    what = "·".join(dict.fromkeys(names)) or "일일 작업"
    return OpsWarning("daily", f"매일 하는 작업({what})이 실패했어요. 한 시간 뒤 다시 해요", "/admin/system")


def _leftovers(db: Session, settings) -> list[OpsWarning]:
    from app import leftovers

    left, out = leftovers.remaining(db, settings.uploads_dir), []
    for name, text in (("locked", "지운 기록의 원본 파일 {n}가 열려 있어 남아 있어요. 파일을 닫고 솔박스를 다시 시작해 주세요"),
                       ("unclear", "지워도 되는지 확실하지 않아 원본 파일 {n}를 남겨 두었어요. 솔박스 PC에서 보고 필요 없으면 직접 지워 주세요")):
        if paths := left[name]:
            n = f"{len(paths)}개" if len(paths) < leftovers.KEPT else f"여러 개({leftovers.KEPT}개 이상)"
            out.append(OpsWarning(f"leftover_{name}", f"{text.format(n=n)} (uploads/{paths[0]}{' 등' if len(paths) > 1 else ''})", "/admin/system"))
    return out


def _bids(db: Session, now: datetime) -> OpsWarning | None:
    from app import bids

    if not bids.get_config(db).key or bids.refresh_running():
        return None
    ok, err = bids.last_success(db), bids.last_error(db)
    if ok is not None and now - ok <= BIDS_MAX_AGE:
        return None
    if ok is None and not err:
        return None  # 아직 처음 받기 전 (새벽 2시에 처음 받는다)
    head = f"조달청 입찰 공고를 {ago(ok, now)}째 받지 못했어요" if ok is not None else "조달청 입찰 공고를 아직 받지 못했어요"
    message = (err or {}).get("message") or ""
    return OpsWarning("bids", f"{head}: {message}" if message else head, "/admin/bids")


def collect(db: Session, settings, now: datetime) -> list[OpsWarning]:
    """지금 보일 운영 경고 (백업 → 일일 작업 → 남은 원본 → 입찰 공고 순). 자동 작업이 꺼진 서버는 빈 목록."""
    if not settings.scheduler_enabled:
        return []
    found = [_backup(settings, now), _daily(db), *_leftovers(db, settings), _bids(db, now)]
    return [w for w in found if w is not None]
