"""후속 조치 목록: 남은 일·기한 지남·완료. 완료 표시는 기존 `POST /follow-ups/{id}/toggle` 를 그대로 쓴다."""
from __future__ import annotations

from datetime import date
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app import follow_ups as fu_lib
from app import relations, ui
from app.db import get_db
from app.main import render
from app.models import Activity, Customer, FollowUp, User
from app.routers._common import PER_PAGE, Page
from app.security import require_user

router = APIRouter(prefix="/follow-ups")
OWNER_ME = "me"


def today() -> date:
    return date.today()


def _view_of(request: Request, view: str, status: str, owner: str) -> str:
    """고르기(`view`): 주소에 없으면 옛 주소의 뜻을 지킨다 (완료 목록, 내 담당, 걸러 보기가 있는 모두의 남은 일). 아무 조건도 없이 열면 내 것."""
    if view in dict(fu_lib.VIEWS):
        return view
    if status == "done":
        return "done"
    if owner == OWNER_ME:
        return "mine"
    return "all" if any(request.query_params.get(k) for k in ("status", "customer_id", "q")) else fu_lib.VIEWS[0][0]


def _view_condition(view: str, user: User):
    """고르기에 맞는 조건. 우리 팀은 홈 "할 일" 화면과 같은 뜻: 담당이 우리 팀 사람이거나, 담당 계정이 없으면 그 활동 기록이 우리 팀(또는 팀 없음)의 것."""
    if view == "done":
        return FollowUp.done.is_(True)
    left = FollowUp.done.is_(False)
    if view == "mine":
        return left & (FollowUp.owner_user_id == user.id)
    if view == "none":  # 정말 비어 있는 것만: 이름만 적히고 계정이 안 이어진 줄은 그 사람 것이라 "우리 팀"·"전체" 에서 보인다
        return left & FollowUp.owner_user_id.is_(None) & (func.trim(func.coalesce(FollowUp.owner, "")) == "")
    if view == "team":
        ours = select(User.id).where(User.team_id == user.team_id)
        return left & (FollowUp.owner_user_id.in_(ours) | (FollowUp.owner_user_id.is_(None) & ((Activity.team_id == user.team_id) | Activity.team_id.is_(None))))
    return left


def _summary(view: str, n: int, late: int, oldest: date | None, due_today: int, now: date) -> str:
    """제목 밑 한 줄: 몇 건이고 무엇이 급한지."""
    if view == "done" or not n:
        return ""
    name = {"mine": "내 할 일", "team": "우리 팀 할 일", "none": "담당 없는 할 일"}.get(view, "남은 할 일")
    if late:
        days = (now - oldest).days
        return f"{name} {n}건 · " + (f"1건이 {days}일 지났어요" if late == 1 else f"{late}건이 지났어요")
    return f"{name} {n}건" + (f" · 오늘 {due_today}건" if due_today else "")


@router.get("")
def list_follow_ups(
    request: Request, view: str = "", status: str = "", customer_id: str = "", owner: str = "", q: str = "", page: str = "1", fu_toggled: str = "",
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    now = today()
    view = _view_of(request, view, status, owner)
    if view == "team" and user.team_id is None:
        view = fu_lib.VIEWS[0][0]
    status = status if status in ("soon", "overdue") and view != "done" else ""  # 기간으로 더 좁힌 주소 (홈의 "14일 이내"). 화면에는 지울 수 있는 칩으로 보인다
    scope, chips = [], []
    rest = [(k, v) for k, v in request.query_params.multi_items() if k not in ("page", "view", "owner", fu_lib.NOTICE_PARAM, fu_lib.UNDO_PARAM, "notice", "nt", fu_lib.TAKEN_PARAM, fu_lib.BLANK_PARAM) and not (k == "status" and v not in ("soon", "overdue"))]

    def clear_of(param: str) -> str:
        return "/follow-ups?" + urlencode([("view", view)] + [(k, v) for k, v in rest if k != param])

    cid = customer_id.strip()
    if cid:
        found = db.get(Customer, int(cid)) if cid.isascii() and cid.isdecimal() and len(cid) <= 18 else None
        # 고객에 연결된 활동 기록에서 나온 모든 후속 조치 (완료한 것 포함): 관계 R5 -> R8 을 따라간다
        ids = [f.id for f in relations.path_query(db, found, ["R5", "R8"])] if found is not None else []
        scope.append(FollowUp.id.in_(ids))
        chips.append({"label": f"고객 '{found.name}'" if found else f"고객 {cid[:20]} (없는 항목)", "clear": clear_of("customer_id")})
    q = q.strip()
    if q:  # 할 일 글에서 찾기 (전체 검색의 "모두 보기"가 여기로 온다)
        from app.search import like_pattern

        scope.append(FollowUp.task.like(like_pattern(q), escape="\\"))
    if status:
        scope.append(fu_lib.status_condition(status, now))
        chips.append({"label": fu_lib.FU_STATUSES[status], "clear": clear_of("status")})
    views = [(code, label) for code, label in fu_lib.VIEWS if code != "team" or user.team_id is not None]
    # 고르기마다의 건수와 제목 밑 한 줄의 수: 지금의 걸러 보기를 적용한 목록 기준, 질의 한 번
    here = _view_condition(view, user)
    late, due_now = here & (FollowUp.due < now), here & (FollowUp.due == now)
    row = db.execute(select(
        *(func.coalesce(func.sum(case((_view_condition(code, user), 1), else_=0)), 0) for code, _ in views),
        func.coalesce(func.sum(case((late, 1), else_=0)), 0), func.coalesce(func.sum(case((due_now, 1), else_=0)), 0), func.min(case((late, FollowUp.due))),
    ).join(Activity, FollowUp.activity_id == Activity.id).where(*scope)).one()
    counts = dict(zip((code for code, _ in views), (int(n) for n in row)))
    late_n, now_n, oldest = int(row[len(views)]), int(row[len(views) + 1]), row[len(views) + 2]
    total = counts[view]
    pages = max(1, -(-total // PER_PAGE))
    try:
        number = int(page)
    except ValueError:
        number = 1
    number = number if 1 <= number <= pages else 1
    toggled = fu_lib.toggled_notice(db, fu_toggled, bool(request.query_params.get(fu_lib.UNDO_PARAM)), user) if fu_toggled else None
    stmt = select(FollowUp, Activity).join(Activity, FollowUp.activity_id == Activity.id).where(here, *scope)
    if view == "done":
        stmt = stmt.order_by(FollowUp.updated_at.desc(), FollowUp.id.desc())
    else:
        stmt = stmt.order_by(FollowUp.due.is_(None), FollowUp.due, Activity.id, FollowUp.position, FollowUp.id)
    pairs = [(f, a) for f, a in db.execute(stmt.offset((number - 1) * PER_PAGE).limit(PER_PAGE))]
    items = fu_lib.with_who(fu_lib.rows(db, pairs, now, with_customers=True), user)
    just = None  # 방금 끝낸 줄: 있던 자리에 "끝냈어요 · 되돌리기" 로 남는다. 쪽을 옮기거나 다시 열면 없어진다
    if toggled is not None and toggled["mark"] and view != "done":
        just = db.get(FollowUp, toggled["id"])
    groups = [("", "", items)] if view == "done" else [(code, label, [f for f in items if fu_lib.group_of(f["due"], now) == code]) for code, label in fu_lib.GROUPS]
    just_group = fu_lib.group_of(just.due, now) if just is not None else ""
    for code, _, found_rows in groups:
        if just is not None and code == just_group:
            key = (just.due or date.max, just.activity_id, just.position, just.id)
            at = next((i for i, f in enumerate(found_rows) if (f["due"] or date.max, f["activity"].id, *_place(pairs, f["id"])) > key), len(found_rows))
            found_rows.insert(at, {"just": True, "id": just.id, "task": just.task, "mark": toggled["mark"]})
    groups = [g for g in groups if g[2]]
    pg = Page(items=items, page=number, pages=pages, total=total, per_page=PER_PAGE)
    base = [(k, v) for k, v in rest]
    tabs = [ui.SegTab(code, label, counts[code], "/follow-ups?" + urlencode([("view", code)] + base), code == view, keep=code in ("mine", "team", "done"))
            for code, label in views if code != "all" or view == "all" or counts["all"] > counts.get("team", counts["mine"])]  # "전체" 는 우리 팀 밖의 것이 더 있을 때만
    return render(request, "follow_ups/list.html", taken_undo=fu_lib.taken_undo(request, db, user), pg=pg, groups=groups, tabs=tabs, q=q, view=view, chips=chips, filtered=bool(chips) or bool(q), today=now,
                  counts=counts, summary=_summary(view, total, late_n, oldest, now_n, now), first_id=items[0]["id"] if items and view == "mine" else None, toggled=toggled if just is None else None)


def _place(pairs, fid: int) -> tuple[int, int]:
    f = next(f for f, _ in pairs if f.id == fid)
    return f.position, f.id
