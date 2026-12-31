"""띵즈 연결 (메모함, 2026-12-08): 띵즈 앱이 보낸 업무 할 일을 그 사람의 메모함에 쌓는다.

띵즈 서버(인터넷)는 회사 안의 솔박스에 닿을 수 없으므로, 회사 PC 에서 켜 둔 띵즈 앱이 보낸다 (솔박스는 바깥에 접속하지 않는다).
사람마다 연결 열쇠가 하나 있고(내 정보), 열쇠로 들어온 할 일은 그 사람의 메모로만 들어간다. 열쇠는 해시만 둔다.
"""
from __future__ import annotations

import hashlib
import re
import secrets
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Activity, Memo, ThingzKey, User

KEY_PREFIX = "tz_"
MAX_ITEMS = 500  # 한 번에 받는 할 일 수 (띵즈는 200개씩 나눠 보낸다)
MAX_BODY_BYTES = 4 * 1024 * 1024
TITLE_MAX = 500
NOTES_MAX = 100_000
LIST_MAX = 200  # 체크리스트·링크 줄 수
STATUSES = ("open", "done", "canceled")
STATUS_LABELS = {"open": "진행 중", "done": "완료", "canceled": "취소"}
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}")
MEETING_PREFIX = "[회의]"  # 회의 녹음 메모의 제목 앞머리
_TITLE_DAY = re.compile(r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)")


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def new_key(db: Session, user: User) -> str:
    """새 연결 열쇠를 만들어 돌려준다 (전에 있던 열쇠는 바로 못 쓴다). 열쇠 자체는 저장하지 않는다."""
    key = KEY_PREFIX + secrets.token_urlsafe(32)
    row = db.get(ThingzKey, user.id)
    if row is None:
        row = ThingzKey(user_id=user.id)
        db.add(row)
    row.key_hash, row.created_at, row.last_used_at = _hash(key), datetime.now(), None
    db.commit()
    return key


def forget_key(db: Session, user: User) -> bool:
    """열쇠를 지운다 (있었으면 True). 커밋은 부른 쪽이 한다: 비밀번호를 바꾸는 저장과 함께 되거나 함께 안 된다.
    비밀번호가 바뀌는 곳마다 부른다 (관리자가 정할 때, 본인이 바꿀 때)."""
    row = db.get(ThingzKey, user.id)
    if row is None:
        return False
    db.delete(row)
    return True


def drop_key(db: Session, user: User) -> None:
    if forget_key(db, user):
        db.commit()


def user_for_key(db: Session, authorization: str | None) -> User | None:
    """`Authorization: Bearer <열쇠>` 의 주인 (사용 중이고 비밀번호를 바꿔야 하는 상태가 아닌 계정만). 맞지 않으면 None."""
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    key = authorization[7:].strip()
    if not key.startswith(KEY_PREFIX) or len(key) > 200:
        return None
    row = db.scalar(select(ThingzKey).where(ThingzKey.key_hash == _hash(key)))
    if row is None:
        return None
    user = db.get(User, row.user_id)
    if user is None or not user.is_active or user.must_change_password:
        return None
    row.last_used_at = datetime.now()
    return user


def _text(v, limit: int) -> str:
    return v[:limit] if isinstance(v, str) else ""


def _completed_on(v) -> date | None:
    """띵즈의 완료 시각("2026-12-08T09:30:00+09:00[Asia/Seoul]")에서 그 사람 시간대의 날짜."""
    if not isinstance(v, str) or not _DATE.match(v):
        return None
    try:
        return date.fromisoformat(v[:10])
    except ValueError:
        return None


class BadItems(ValueError):
    pass


def clean_item(raw) -> dict:
    """띵즈가 보낸 할 일 하나를 검사해 메모 칸 값으로. 형식이 틀리면 BadItems."""
    if not isinstance(raw, dict):
        raise BadItems("할 일 형식이 맞지 않아요.")
    sid = raw.get("id")
    if not isinstance(sid, str) or not sid.strip() or len(sid) > 100:
        raise BadItems("할 일 번호(id)가 없어요.")
    if raw.get("removed") is True:
        return {"source_id": sid, "removed": True}
    status = raw.get("status")
    checklist = [{"title": _text(c.get("title"), TITLE_MAX), "done": c.get("done") is True}
                 for c in (raw.get("checklist") or [])[:LIST_MAX] if isinstance(c, dict) and _text(c.get("title"), TITLE_MAX).strip()]
    links = [{"url": _text(lk.get("url"), 2000), "title": _text(lk.get("title"), TITLE_MAX)}
             for lk in (raw.get("links") or [])[:LIST_MAX] if isinstance(lk, dict) and _text(lk.get("url"), 2000).startswith(("http://", "https://"))]
    return {
        "source_id": sid, "removed": False,
        "title": _text(raw.get("title"), TITLE_MAX).strip(), "notes": _text(raw.get("notes"), NOTES_MAX).strip(),
        "checklist": checklist, "links": links,
        "area": _text(raw.get("area"), TITLE_MAX).strip(), "project": _text(raw.get("project"), TITLE_MAX).strip(),
        "status": status if status in STATUSES else "open",
        "completed_on": _completed_on(raw.get("completedAt")) if status == "done" else None,
    }


def save_items(db: Session, user: User, items: list) -> dict:
    """받은 할 일들을 그 사람의 메모로 (같은 할 일은 고쳐 쓴다). 지운 할 일은 숨기고, 아직 없던 지운 할 일은 만들지 않는다."""
    if not isinstance(items, list):
        raise BadItems("items 는 목록이어야 해요.")
    if len(items) > MAX_ITEMS:
        raise BadItems(f"한 번에 {MAX_ITEMS}개까지 보낼 수 있어요.")
    cleaned = [clean_item(x) for x in items]
    ids = [c["source_id"] for c in cleaned]
    have = {m.source_id: m for m in db.scalars(select(Memo).where(Memo.owner_id == user.id, Memo.source == "thingz", Memo.source_id.in_(ids)))} if ids else {}
    created = updated = removed = 0
    now = datetime.now()
    for c in cleaned:
        memo = have.get(c["source_id"])
        if c["removed"]:
            if memo is not None and not memo.removed:
                memo.removed, memo.received_at = True, now
                removed += 1
            continue
        if memo is None:
            memo = Memo(owner_id=user.id, source="thingz", source_id=c["source_id"])
            db.add(memo)
            have[c["source_id"]] = memo
            created += 1
        else:
            updated += 1
        for k in ("title", "notes", "checklist", "links", "area", "project", "status", "completed_on"):
            setattr(memo, k, c[k])
        memo.removed, memo.received_at = False, now
    db.commit()
    return {"created": created, "updated": updated, "removed": removed}


def is_meeting(memo: Memo) -> bool:
    """회의 녹음 메모인가: 제목이 `[회의]` 로 시작한다 (띵즈 단축어 입력이 그렇게 만든다. 띵즈도 같은 규칙으로 알아본다)."""
    return (memo.title or "").lstrip().startswith(MEETING_PREFIX)


def meeting_day(memo: Memo) -> date | None:
    """회의를 녹음한 날: 제목의 첫 `YYYY-MM-DD` (있는 날짜일 때), 없으면 띵즈의 완료 날짜."""
    for found in _TITLE_DAY.findall(memo.title or ""):
        try:
            return date.fromisoformat(found)
        except ValueError:
            continue
    return memo.completed_on


def place(memo: Memo) -> str:
    return " › ".join(x for x in (memo.area, memo.project) if x)


def memo_text(memo: Memo) -> str:
    """활동 기록 메모 칸에 채울 글: 제목, 프로젝트, 완료 날짜, 메모, 체크리스트, 링크."""
    lines = [memo.title or "(제목 없음)"]
    if memo.project:
        lines.append(f"프로젝트: {memo.project}")
    if memo.completed_on:
        lines.append(f"완료: {memo.completed_on.isoformat()}")
    if memo.notes:
        lines += ["", memo.notes]
    if memo.checklist:
        lines += [""] + [f"{'[x]' if c.get('done') else '[ ]'} {c.get('title', '')}" for c in memo.checklist]
    if memo.links:
        lines += [""] + [(f"{lk['title']} {lk['url']}" if lk.get("title") and lk["title"] != lk["url"] else lk["url"]) for lk in memo.links]
    return "\n".join(lines)


def own_memo(db: Session, user: User, memo_id) -> Memo | None:
    """그 사람의 메모 (숫자가 아니거나 남의 메모면 None)."""
    try:
        n = int(str(memo_id))
    except (TypeError, ValueError):
        return None
    memo = db.get(Memo, n)
    return memo if memo is not None and memo.owner_id == user.id else None


def link_memo(db: Session, user: User, memo_id, activity: Activity) -> None:
    """메모에서 시작한 활동 기록을 저장했으면 그 메모에 잇는다 ("기록함"). 이미 다른 기록에 이어진 메모는 그대로 둔다."""
    memo = own_memo(db, user, memo_id)
    if memo is not None and memo.activity_id is None and activity.id is not None:
        memo.activity_id = activity.id
        db.commit()
