"""팀 (영업 A 단계): 관리자가 만들고 사람을 배정한다. 영업기회의 팀은 담당의 팀에서 읽는다 (따로 저장하지 않는다).
규칙은 여기 한 곳이고 라우터·템플릿은 이 함수만 부른다. 여기 함수는 커밋하지 않는다."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, inspect as sa_inspect, select
from sqlalchemy.orm import Session

from app.models import Team, User, UserTeamChange
from app.ui import FieldError

NAME_MAX = 30
NAME_REQUIRED = FieldError("팀 이름을 입력해 주세요.", "name")
NAME_TOO_LONG = FieldError(f"팀 이름은 {NAME_MAX}자까지 쓸 수 있어요.", "name")
DUPLICATE = FieldError("같은 이름의 팀이 이미 있어요.", "name")
BAD_TEAM = FieldError("존재하지 않는 팀이에요.", "team_id")
NO_TEAM = "팀 없음"
SOURCE_KEY = "team_change_source"  # 세션 info: 팀이 바뀌는 까닭 (`UserTeamChange.source`)
CHANGES_SHOWN = 10  # 사용자 관리 화면에 보이는 기록 수 (나머지는 접어 둔다)
CHANGES_MAX = 200
SELF_NOTICE_DAYS = 30  # 본인이 자기 팀을 바꾼 것을 화면 맨 위에 알리는 기간


# ---- 팀을 바꾼 기록 (보안팀 권고 2026-12-31) ----

def _name(user: User | None) -> str:
    return (user.name or user.username) if user is not None else ""


def record_changes(session: Session, uid: int | None, now: datetime) -> None:
    """이번 flush 에서 소속 팀이 바뀐 사람마다 한 줄 (`guards` 의 flush 처리기가 부른다). 처음부터 팀을 정해 만든 계정도 남긴다."""
    rows = []
    for user in [*session.new, *session.dirty]:
        if not isinstance(user, User):
            continue
        hist = sa_inspect(user).attrs.team_id.history
        old = next((v for v in hist.deleted if v is not None), None)
        if hist.has_changes() and old != user.team_id:
            rows.append((user, old))
    if not rows:
        return
    with session.no_autoflush:
        by = session.get(User, uid) if uid is not None else None
        for user, old in rows:
            names = {i: getattr(session.get(Team, i), "name", "") if i is not None else "" for i in (old, user.team_id)}
            session.add(UserTeamChange(user_id=user.id, user_name=_name(user), old_team=names[old], new_team=names[user.team_id], changed_at=now,
                                       changed_by_id=uid, changed_by_name=_name(by), by_self=uid is not None and user.id == uid,
                                       source=session.info.get(SOURCE_KEY) or ""))


def changes(db: Session) -> list[UserTeamChange]:
    return list(db.scalars(select(UserTeamChange).order_by(UserTeamChange.changed_at.desc(), UserTeamChange.id.desc()).limit(CHANGES_MAX)))


def recent_self_changes(rows: list[UserTeamChange], now: datetime) -> list[UserTeamChange]:
    """화면 맨 위에 알릴 것: 요즘 본인이 자기 팀을 다른 팀으로 바꾼 줄."""
    return [r for r in rows if r.by_self and r.new_team and r.changed_at >= now - timedelta(days=SELF_NOTICE_DAYS)]


def clean_name(name: str) -> str:
    return " ".join((name or "").split())


def ordered(db: Session) -> list[Team]:
    return list(db.scalars(select(Team).order_by(Team.position, Team.name, Team.id)))


def member_counts(db: Session) -> dict[int, int]:
    return dict(db.execute(select(User.team_id, func.count()).where(User.team_id.is_not(None)).group_by(User.team_id)).all())


def name_problem(db: Session, name: str, exclude: Team | None = None) -> FieldError | None:
    name = clean_name(name)
    if not name:
        return NAME_REQUIRED
    if len(name) > NAME_MAX:
        return NAME_TOO_LONG
    stmt = select(Team.id).where(Team.name == name)
    if exclude is not None:
        stmt = stmt.where(Team.id != exclude.id)
    return DUPLICATE if db.scalar(stmt) is not None else None


def add(db: Session, name: str) -> Team:
    top = db.scalar(select(func.max(Team.position))) or 0
    team = Team(name=clean_name(name), position=top + 1)
    db.add(team)
    return team


def remove(db: Session, team: Team) -> None:
    """팀을 지운다. 그 팀 사람의 팀은 비워지고, 그 팀으로 적힌 기록(활동 기록·제안 건·프로젝트·업무 보고)의 팀도 비워져 모두가 보는 기록이 된다 (영업기회는 그대로).
    팀 대화와 팀 대화에서 나온 일은 반대로 아무에게도 보이지 않는다 (`visibility.chat_visible`·`chat_work_visible`)."""
    from app import visibility

    visibility.clear_team(db, team.id)
    before = db.info.get(SOURCE_KEY)
    db.info[SOURCE_KEY] = "team_delete"
    for user in db.scalars(select(User).where(User.team_id == team.id)):  # 한 사람씩: 팀을 바꾼 기록이 남게
        user.team_id = None
    db.flush()  # 팀이 있는 동안 기록한다 (이름을 읽어야 한다)
    db.info[SOURCE_KEY] = before
    db.delete(team)


def parse_team_id(db: Session, raw: str) -> tuple[int | None, FieldError | None]:
    """폼의 팀 칸: 빈 값 = 팀 없음, 등록된 팀 번호만."""
    raw = (raw or "").strip()
    if not raw:
        return None, None
    if not (raw.isascii() and raw.isdecimal() and len(raw) <= 18) or db.get(Team, int(raw)) is None:
        return None, BAD_TEAM
    return int(raw), None


def owned_opportunities(db: Session, user_ids) -> list:
    """이 사람들이 담당인 영업기회 (지식 사본에 "담당: 이름 (팀)" 이 적혀 있어, 이름·팀이 바뀌면 사본을 다시 쓴다)."""
    from app.models import Opportunity

    ids = [i for i in user_ids if i is not None]
    return list(db.scalars(select(Opportunity).where(Opportunity.owner_user_id.in_(ids)))) if ids else []


def team_name(user: User | None) -> str:
    return user.team.name if user is not None and user.team is not None else ""


def grouped_users(db: Session, keep: User | None = None) -> list[tuple[str, list[User]]]:
    """담당 고르기 칸: 사용 중인 계정을 팀 순서대로 묶고(팀 없음은 맨 끝), 묶음 안은 이름순. `keep`(지금 담당)은 사용 중지여도 넣는다."""
    users = list(db.scalars(select(User).where(User.is_active.is_(True))))
    if keep is not None and all(u.id != keep.id for u in users):
        users.append(keep)
    by_team: dict[int | None, list[User]] = {}
    for u in users:
        by_team.setdefault(u.team_id, []).append(u)
    out = []
    for team in ordered(db):
        if team.id in by_team:
            out.append((team.name, sorted(by_team[team.id], key=lambda u: (u.name or u.username, u.id))))
    if None in by_team:
        out.append((NO_TEAM, sorted(by_team[None], key=lambda u: (u.name or u.username, u.id))))
    return out
