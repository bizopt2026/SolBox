"""후속 조치 조회: 홈 카드와 목록 화면이 같은 줄 만들기를 쓴다 (활동 기록·담당·연결된 고객을 한꺼번에 읽는다)."""
from __future__ import annotations

import hashlib
import re
import threading
from datetime import date, datetime
from typing import Sequence
from weakref import WeakKeyDictionary

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import ui
from app.models import Activity, Customer, FollowUp, User, activity_customers

FU_STATUSES = {"open": "남은 일", "soon": "14일 이내", "overdue": "기한 지남", "done": "완료"}  # 목록의 구분 (기본은 남은 일). "14일 이내"는 홈 카드와 같은 기준 (4차 개선)
SOON_DAYS = 14  # 홈 후속 조치 카드와 목록 "14일 이내" 탭이 함께 쓰는 기준
FU_DEFAULT = "open"


def status_condition(status: str, today: date):
    """구분에 맞는 조건. 남은 일 = 끝나지 않은 것 모두, 기한 지남 = 그중 기한이 오늘 전인 것."""
    if status == "done":
        return FollowUp.done.is_(True)
    if status == "soon":
        from datetime import timedelta

        return (FollowUp.done.is_(False)) & (FollowUp.due.is_not(None)) & (FollowUp.due <= today + timedelta(days=SOON_DAYS))
    if status == "overdue":
        return (FollowUp.done.is_(False)) & (FollowUp.due.is_not(None)) & (FollowUp.due < today)
    return FollowUp.done.is_(False)


NOTICE_PARAM = "fu_toggled"  # 방금 완료 표시를 바꾼 후속 조치 번호: 홈·목록이 "되돌리기" 안내를 보인다
NOTICE_PAGES = ("/", "/follow-ups")
RECORD_PAGE = r"/(?:activities|customers)/[1-9][0-9]{0,17}"  # 후속 조치 줄이 있는 상세 화면


def done_mark(fu: FollowUp) -> str:
    """이 줄이 언제 끝난 일이 됐는지를 적은 숫자. 그 사이 남은 일로 돌아갔다가 다시 끝났으면 달라진다. 남은 일이면 빈 글.
    되돌리기 폼이 `seen` 으로 보내고, 저장은 그 완료가 아직 그대로인지 다시 본다 (끝낸 때를 모르는 옛 줄은 "0")."""
    return "" if not fu.done else f"{fu.done_at:%Y%m%d%H%M%S%f}" if fu.done_at is not None else "0"


def owner_mark(fu: FollowUp) -> str:
    """이 줄의 담당(계정과 글)을 짧게 적은 표시. 받기 폼이 화면이 본 담당을 `saw` 로 보내고, 저장은 아직 그대로인 줄만 받는다. 이름은 싣지 않는다."""
    return f"{fu.owner_user_id or 0}.{hashlib.sha256((fu.owner or '').encode()).hexdigest()[:12]}"


def is_free(fu: FollowUp, user) -> bool:
    """아직 담당이 없는 줄: 계정 담당이 없고, 담당 글이 비었거나 내 이름이다."""
    from app.activity_rows import owner_matches_name

    return fu.owner_user_id is None and (not (fu.owner or "").strip() or owner_matches_name(fu.owner, (user.name or user.username).strip()))


def as_seen(fu: FollowUp, user, saw: str) -> bool:
    """받아도 되는 줄인가: 화면이 본 담당(`saw`)이 지금과 같다. 본 담당이 오지 않은 옛 화면은 아직 담당이 없는 줄만."""
    return saw == owner_mark(fu) if saw else is_free(fu, user)


def redirect_after_toggle(referer: str | None, follow_up_id: int, mine: str = "") -> str | None:
    """완료 표시를 바꾼 요청이 홈·후속 조치 목록·활동 기록 상세에서 왔으면 그 화면으로 돌아갈 주소(안내 번호 포함), 아니면 None.
    `mine`: 방금 내가 끝냈다는 표시(`<내 번호>.<done_mark>`). 안내가 되돌리기를 낼지 이것으로 정한다."""
    from urllib.parse import parse_qsl, urlencode, urlsplit

    if not referer:
        return None
    parts = urlsplit(referer)
    record = re.fullmatch(RECORD_PAGE, parts.path, re.ASCII)  # 활동 기록 상세: 띠의 "완료" (2027-01-01), 고객 상세의 후속 조치 줄. 안내가 맨 위에 있어 줄로 내려가지 않는다
    if parts.path not in NOTICE_PAGES and not record:
        return None
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in (NOTICE_PARAM, UNDO_PARAM, TAKEN_PARAM, BLANK_PARAM, "notice", "nt")]  # 방금 받은 일을 바로 끝내도 되돌리기는 하나
    return parts.path + "?" + urlencode(query + [(NOTICE_PARAM, f"{follow_up_id}.{mine}" if mine else str(follow_up_id))]) + (f"#fu-{follow_up_id}" if follow_up_id and not record else "")  # 그 줄로 돌아온다 (홈 비평 2026-12-04 F4)


def back_to_page(referer: str | None, follow_up_id: int) -> str | None:
    """되돌리지 않았을 때 돌아갈 주소: 누른 화면의 고르기는 그대로, 완료 안내만 뺀다 (지난 알림은 `redirect_after_toggle` 이 뺀다)."""
    from urllib.parse import parse_qsl, urlencode, urlsplit

    back = redirect_after_toggle(referer, follow_up_id)
    if back is None:
        return None
    parts = urlsplit(back)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != NOTICE_PARAM]
    return parts.path + ("?" + urlencode(query) if query else "") + (f"#{parts.fragment}" if parts.fragment else "")


TAKEN_PARAM = "fu_taken"  # "내 담당으로 받기" 뒤: 방금 받은 줄 번호들 (점으로 잇는다). 알림의 "되돌리기"가 쓴다 (홈 비평 2026-12-04 F7)
BLANK_PARAM = "fu_blank"  # 옛 주소에 붙던 것: 읽지 않고 주소에서 빼기만 한다
TAKEN_MAX = 200


def join_ids(ids) -> str:
    return ".".join(str(i) for i in ids)


def split_ids(raw: str) -> list[int]:
    """"1.2.3" -> [1, 2, 3]. 숫자가 아닌 조각은 버리고 TAKEN_MAX 개까지."""
    out = []
    for part in (raw or "").split(".")[:TAKEN_MAX]:
        if part.isascii() and part.isdecimal() and len(part) <= 18:
            out.append(int(part))
    return out


# 받기 전의 담당: 서버만 들고 있다 (주소나 폼에 실으면 고쳐 보낸 값으로 아무나 담당으로 넣을 수 있다). 서버를 다시 켜면 잊고, 그때는 되돌리지 않고 알린다.
# {DB: {(사람, 줄): (받기 전 담당 글, 받기 전 계정, 받으며 적은 담당 글, 받은 때)}}. 같은 줄을 다시 받으면 마지막 것만 남는다
_BEFORE: "WeakKeyDictionary[object, dict[tuple[int, int], tuple[str, int | None, str, datetime]]]" = WeakKeyDictionary()
_BEFORE_LOCK = threading.Lock()
BEFORE_MAX = 5000


def _before(db: Session) -> dict:
    return _BEFORE.setdefault(db.get_bind(), {})


def remember(db: Session, user, fu: FollowUp, text: str, account: int | None, now: str, at: datetime) -> None:
    """이 줄을 내가 받기 전의 담당(글 `text`, 계정 `account`)과 받으며 적은 글 `now`, 그때 줄에 적은 고친 때 `at` 을 기억한다."""
    with _BEFORE_LOCK:
        kept = _before(db)
        kept.pop((user.id, fu.id), None)
        kept[(user.id, fu.id)] = (text, account, now, at)
        while len(kept) > BEFORE_MAX:
            kept.pop(next(iter(kept)))


def take(db: Session, user, rows: Sequence[FollowUp]) -> list[FollowUp]:
    """줄들의 담당을 나로 하고, 받은 줄을 돌려준다. "김관리 과장"처럼 이미 내 이름인 글은 그대로 두고 계정만 잇는다. 받기 전의 담당은 받은 줄만 기억해 둔다.
    읽은 담당(글과 계정)이 아직 그대로인 남은 일만 조건을 붙인 UPDATE 로 바꾸므로, 두 사람이 함께 눌러도 먼저 받은 사람의 것이 그대로 남는다 (2027-01-01). 저장(commit)은 부른 쪽이 한다."""
    from app import guards
    from app.activity_rows import owner_matches_name

    name, taken, at = (user.name or user.username).strip(), [], datetime.now()
    for fu in rows:
        text, account = fu.owner or "", fu.owner_user_id
        now = text if text.strip() and owner_matches_name(text, name) else name
        done = db.execute(update(FollowUp).where(FollowUp.id == fu.id, FollowUp.done.is_(False), FollowUp.owner_user_id == account, FollowUp.owner == text)
                          .values(owner_user_id=user.id, owner=now, updated_at=at).execution_options(synchronize_session=False))
        if done.rowcount:
            taken.append(fu)
            remember(db, user, fu, text, account, now, at)
    for fu in rows:
        db.expire(fu)
    for a in {fu.activity_id: fu.activity for fu in taken}.values():  # 바로 고친 줄은 flush 처리기가 못 본다: 활동 기록의 고친 때·사람을 여기서
        guards.touch(a, user)
    return taken


def taken_undo(request, db: Session, user) -> dict | None:
    """주소의 받은 줄 번호들 -> 되돌리기 폼에 넣을 {"ids"}. 내가 받은 것이 아직 그대로인 줄만이고, 없으면 None (되돌리기를 내지 않는다)."""
    ids = split_ids(request.query_params.get(TAKEN_PARAM, ""))
    with _BEFORE_LOCK:
        kept = {i: _before(db)[(user.id, i)] for i in ids if (user.id, i) in _before(db)}
    if not kept:
        return None
    mine = {i for i, *now in db.execute(select(FollowUp.id, FollowUp.owner, FollowUp.updated_at).where(FollowUp.id.in_(kept), FollowUp.done.is_(False), FollowUp.owner_user_id == user.id)) if tuple(now) == kept[i][2:]}
    return {"ids": [i for i in ids if i in mine]} if mine else None


def take_free(db: Session, user, rows: Sequence[FollowUp]) -> list[FollowUp]:
    """아직 담당이 없는 줄만 내 담당으로 한다: 계정 담당이 없고, 담당 글이 비었거나 내 이름이다. 받은 줄을 돌려준다. 저장(commit)은 부른 쪽이 한다."""
    return take(db, user, [fu for fu in rows if is_free(fu, user)])


def give_back(db: Session, user, rows: Sequence[FollowUp]) -> list[FollowUp]:
    """방금 받은 줄을 받기 전의 담당(글과 계정)으로 되돌린다. 되돌린 줄을 돌려준다.
    서버가 기억하는 줄만, 아직 내가 받은 그대로인 남은 일만 바꾼다: 받은 뒤 한 번이라도 바뀐 줄(다시 나에게 맡긴 것도), 그 사이 다른 사람이 받거나 담당을 고친 줄, 끝난 줄, 전 담당의 계정이 없어진 줄은 그대로 둔다 (2027-01-01).
    받을 때처럼 조건을 붙인 UPDATE 로 정한다. 저장(commit)은 부른 쪽이 한다."""
    from app import guards

    with _BEFORE_LOCK:
        kept = {fu.id: _before(db)[(user.id, fu.id)] for fu in rows if (user.id, fu.id) in _before(db)}
    people = {account for _, account, *_ in kept.values() if account is not None}
    here = set(db.scalars(select(User.id).where(User.id.in_(people)))) if people else set()
    given = []
    for fu in rows:
        text, account, now, at = kept.get(fu.id, ("", None, None, None))
        if now is None or (account is not None and account not in here):
            continue
        if db.execute(update(FollowUp).where(FollowUp.id == fu.id, FollowUp.done.is_(False), FollowUp.owner_user_id == user.id, FollowUp.owner == now, FollowUp.updated_at == at)
                      .values(owner=text, owner_user_id=account).execution_options(synchronize_session=False)).rowcount:
            given.append(fu)
    for fu in rows:
        db.expire(fu)
    for a in {fu.activity_id: fu.activity for fu in given}.values():
        guards.touch(a, user)
    return given


UNDO_PARAM = "fu_undo"  # 되돌린 뒤: 같은 자리 같은 모양의 안내를 "되돌렸어요" 로, 되돌리기 버튼 없이 (8차 비평 F13)


def toggled_id(raw: str) -> int | None:
    """`fu_toggled` 값의 후속 조치 번호 (뒤에 붙은 표시는 뺀다)."""
    from app.idparse import parse_id

    return parse_id((raw or "").partition(".")[0])


def of_customer(db: Session, user, number: int | None, customer_id: int) -> bool:
    """이 후속 조치가 그 고객의 활동 기록에서 나왔고 내가 볼 수 있는 것인가."""
    from app import visibility

    fu = db.get(FollowUp, number) if number is not None else None
    return fu is not None and any(c.id == customer_id for c in fu.activity.customers) and bool(visibility.visible_rows(db, user, [fu]))


def toggled_notice(db: Session, raw: str, undone: bool = False, user: User | None = None) -> dict | None:
    """`?fu_toggled=<번호>.<표시>` 가 가리키는 후속 조치의 안내: {"id", "task", "done", "undone", "mark"}. 없는 번호면 None.
    `mark` 는 되돌리기 폼이 보낼 값이다. 내가 방금 끝낸 것이 아직 그대로일 때만 있고, 비면 되돌리기를 내지 않는다."""
    number = toggled_id(raw)
    fu = db.get(FollowUp, number) if number is not None else None
    if fu is None:
        return None
    mark = done_mark(fu)
    mine = bool(mark) and user is not None and raw == f"{fu.id}.{user.id}.{mark}"
    return {"id": fu.id, "task": fu.task, "done": fu.done, "undone": undone, "mark": mark if mine and not undone else ""}


def customers_of(db: Session, activity_ids: Sequence[int]) -> dict[int, list[tuple[int, str]]]:
    """활동 기록 번호 -> 연결된 고객 [(번호, 이름)] (이름순). 질의 한 번."""
    out: dict[int, list[tuple[int, str]]] = {}
    if not activity_ids:
        return out
    stmt = (select(activity_customers.c.activity_id, Customer.id, Customer.name)
            .join(Customer, Customer.id == activity_customers.c.customer_id)
            .where(activity_customers.c.activity_id.in_(list(activity_ids))).order_by(Customer.name, Customer.id))
    for aid, cid, name in db.execute(stmt):
        out.setdefault(aid, []).append((cid, name))
    return out


def rows(db: Session, pairs: Sequence[tuple[FollowUp, Activity]], today: date, with_customers: bool = False) -> list[dict]:
    """(후속 조치, 활동 기록) 쌍들을 화면 줄로: 기한 글(ui.relative_due)과 활동 기록·고객."""
    customers = customers_of(db, [a.id for _, a in pairs]) if with_customers else {}
    out = []
    for fu, a in pairs:
        out.append({
            "id": fu.id, "task": fu.task, "owner": fu.owner, "owner_user_id": fu.owner_user_id, "due": fu.due, "done": fu.done, "mark": done_mark(fu), "owner_mark": owner_mark(fu), "activity": a,
            "overdue": bool(fu.due and fu.due < today and not fu.done),
            "rel": ui.relative_due(fu.due, today, fu.done), "customers": customers.get(a.id, []),
            "when": "날짜 없음" if fu.due is None else ui.short_date(fu.due, today) if fu.done or abs((fu.due - today).days) > 1 and fu.due > today else ui.relative_due(fu.due, today).text,  # 좁은 날짜 칸
        })
    return out


def with_who(items: list[dict], user: User) -> list[dict]:
    """줄마다 누구의 할 일인지: `who_kind` = mine(내 것) / none(맡은 사람이 없다) / other(남의 것), 줄에 적을 `who_text`, 남의 것을 끝낼 때 묻는 글 `ask`.
    담당 글이 내 이름인데 계정이 이어지지 않은 줄은 홈과 같이 "받기" 를 권한다. 이름만 적힌 남의 줄은 그 사람 것으로 본다 (계정이 없다고 함께 알린다)."""
    from app.activity_rows import owner_matches_name

    for f in items:
        name = (f["owner"] or "").strip()
        if f["owner_user_id"] == user.id:
            f["who_kind"], f["who_text"], f["ask"] = "mine", "내 할 일", ""
        elif f["owner_user_id"] is None and (not name or owner_matches_name(name, (user.name or user.username).strip())):
            f["who_kind"], f["who_text"], f["ask"] = "none", "담당 없음" if not name else f"담당 {name} · 계정 연결 전", ""
        else:
            who = name or "다른 사람"
            who = who if who.endswith("님") or not name else f"{who} 님"
            f["who_kind"], f["who_text"] = "other", f"{who} 할 일" + (" · 계정 연결 전" if f["owner_user_id"] is None else "")
            f["ask"] = f"{who}의 할 일이에요. 끝냈다고 적을까요?"
    return items


VIEWS = (("mine", "내 것"), ("team", "우리 팀"), ("none", "담당 없음"), ("all", "전체"), ("done", "끝낸 것"))  # 후속 조치 목록의 고르기 (새 모양 2027-01-01). 첫 번째가 기본
GROUPS = (("late", "밀린 일"), ("today", "오늘"), ("later", "앞으로"), ("undated", "날짜 없음"))


def group_of(due: date | None, today: date) -> str:
    return "undated" if due is None else "late" if due < today else "today" if due == today else "later"
