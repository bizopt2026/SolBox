"""팀 보기 범위 (2026-12-11 사용자 결정): 메뉴의 기록을 개인·팀 공유·공용으로 나눈다. 규칙은 이 파일 한 곳이다.

- **팀 공유 기록** (`SCOPED`): 활동 기록(과 그 후속 조치), 영업기회, 제안 건, 프로젝트, 업무 보고.
  기록의 팀은 활동 기록·제안 건·프로젝트·업무 보고는 만들 때 적은 `team_id`(만든 사람의 그때 팀, `stamp_new`),
  영업기회는 담당의 지금 팀(`teams.py` 의 규칙 그대로), 후속 조치는 그 활동 기록의 팀이다.
- **누가 보나**: 관리자와 "다른 팀 기록 보기"를 켠 사람(`users.view_all_teams`, 관리 › 사용자에서 관리자가 켠다)은 모두 본다.
  그 밖의 사람은 ① 팀이 정해지지 않은 기록(팀이 빈 기록 = 경계 없음, 팀을 만들기 전 기록도 여기에), ② 내 팀 기록, ③ 내가 만든(영업기회는 담당인, 후속 조치는 내가 담당인) 기록만 본다.
- **공용 기록**: 고객·파트너·솔루션·고객니즈·사업 모델·리서치·입찰 공고·본부 영업기회·사업 방향·과제는 모두가 본다 (여기서 거르지 않는다).
- **개인 기록**: 메모함·올리기 묶음·입찰 공고의 별표와 메모는 그 화면이 원래대로 본인 것만 다룬다.

어떻게 거르나:
- 로그인한 요청(`security.current_user`)이 `attach` 를 부른다. 주소가 팀 공유 기록 하나를 가리키면(`/activities/12/…`) 볼 수 없는 기록은 모든 방법(GET·POST)에서 404 다 (`_guard_path`).
- 화면을 그리는 GET 요청의 DB 세션에는 보는 사람을 달아 두고, 그 세션의 모든 ORM 읽기(목록·홈·검색·연결된 것·건수·연결 따라 읽기)에 `with_loader_criteria` 로 보기 조건을 더한다 (`_scope_reads`).
  POST 는 거르지 않는다: 지우기 전 딸린 기록 세기·연쇄 삭제·지식 사본 쓰기가 전부를 봐야 해서다 (대상 기록 자체는 위의 주소 검사가 막는다).
- AI 작업·예약 작업·지식 사본(`knowledge/`)은 거르지 않는다 (요청 세션이 아니다). 그래서 AI 초안에는 다른 팀 기록 내용이 섞일 수 있다 (알려진 한계).
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from dataclasses import dataclass

from fastapi import HTTPException, Request
from sqlalchemy import and_, event, or_, select, true, update
from sqlalchemy.orm import Session, with_loader_criteria

from app.models import AIThread, Activity, AppSetting, FollowUp, Opportunity, OpportunityInsight, Project, Proposal, Report, User

VIEWER_KEY = "team_viewer"  # 세션 info: 거를 때 보는 사람 (Viewer)
OFF_KEY = "team_viewer_off"  # 세션 info: 잠시 거르지 않는다 (`unfiltered`)
BACKFILL_KEY = "team_scope_backfill"  # app_settings: 옛 기록의 팀을 한 번 채웠다는 표시

STAMPED = (Activity, Proposal, Project, Report)  # 만들 때 팀을 적는 기록 (`team_id` 칸)
STAMP_ON_CREATE = (Activity, Proposal, Project)  # 만든 사람의 팀을 저절로 적는 기록 (업무 보고는 만들 때 팀을 고른다: routers/reports.py)
SCOPED = (*STAMPED, Opportunity, FollowUp)  # 팀 공유 기록 전부
NOT_FOUND = "항목을 찾을 수 없어요."


@dataclass(frozen=True)
class Viewer:
    user_id: int
    team_id: int | None


def sees_all(user: User | None) -> bool:
    """모든 팀의 기록을 보는 사람: 관리자, 또는 관리자가 "다른 팀 기록 보기"를 켜 준 사람."""
    return user is not None and (user.role == "admin" or bool(user.view_all_teams))


def viewer_of(user: User) -> Viewer | None:
    """거를 때 쓰는 보는 사람. 모두 보는 사람이면 None (거르지 않는다)."""
    return None if sees_all(user) else Viewer(user.id, user.team_id)


# ---- 조건 ----

def members(team_id: int | None):
    """그 팀 사람의 번호 (team_id 가 None 이면 팀이 없는 사람)."""
    return select(User.id).where(User.team_id.is_(None) if team_id is None else User.team_id == team_id)


def belongs(model, team_id: int | None):
    """`model` 의 기록 중 `team_id` 팀의 것 (None = 팀이 정해지지 않은 기록). 업무 보고 집계도 이 조건으로 센다.
    팀 공유가 아닌(공용) 대상은 만든 사람의 팀으로 가른다 (보고서의 "우리 팀이 새로 등록한" 수)."""
    if model in STAMPED:
        return model.team_id.is_(None) if team_id is None else model.team_id == team_id
    if model is Opportunity:
        if team_id is None:
            return or_(Opportunity.owner_user_id.is_(None), Opportunity.owner_user_id.in_(members(None)))
        return Opportunity.owner_user_id.in_(members(team_id))
    if model is FollowUp:
        return FollowUp.activity_id.in_(select(Activity.id).where(belongs(Activity, team_id)))
    if team_id is None:
        return or_(model.created_by_id.is_(None), model.created_by_id.in_(members(None)))
    return model.created_by_id.in_(members(team_id))


def visible(model, viewer: Viewer | None):
    """`viewer` 가 볼 수 있는 `model` 기록의 조건 (viewer 가 None 이면 거르지 않음 = 참). 팀 공유 기록에만 쓴다."""
    if viewer is None:
        return true()
    if model is AIThread:
        return _thread_visible(viewer)
    if model is OpportunityInsight:
        return OpportunityInsight.opportunity_id.in_(select(Opportunity.id).where(visible(Opportunity, viewer)))
    if model is FollowUp:  # 그 활동 기록을 볼 수 있거나 내가 담당인 할 일
        return or_(FollowUp.activity_id.in_(select(Activity.id).where(visible(Activity, viewer))), FollowUp.owner_user_id == viewer.user_id)
    conds = [belongs(model, None)]
    if viewer.team_id is not None:
        conds.append(belongs(model, viewer.team_id))
    if model is Opportunity:
        conds += [Opportunity.owner_user_id == viewer.user_id, Opportunity.created_by_id == viewer.user_id]
    else:
        conds.append(model.created_by_id == viewer.user_id)
    return or_(*conds)


def _scoped_codes() -> dict[str, type]:
    from app import ontology

    names = {m.__name__ for m in SCOPED}
    return {code: t.model for code, t in ontology.TYPES.items() if t.model_name in names}


def _thread_visible(viewer: Viewer):
    """AI 대화: 내가 시작한 대화, 또는 대상이 팀 공유 기록이 아니거나 볼 수 있는 기록인 대화."""
    codes = _scoped_codes()
    conds = [AIThread.created_by_id == viewer.user_id, AIThread.target_type.not_in(list(codes))]
    for code, model in codes.items():
        conds.append(and_(AIThread.target_type == code, AIThread.target_id.in_(select(model.id).where(visible(model, viewer)))))
    return or_(*conds)


# ---- 요청에 달기 ----

def _path_targets() -> list[tuple[re.Pattern, type]]:
    from app import ontology

    out = []
    for code, model in _scoped_codes().items():
        url = ontology.TYPES[code].detail_url
        if url:
            out.append((re.compile("^" + re.escape(url).replace(re.escape("{id}"), r"(\d+)") + r"(?:/|$)"), model))
            out.append((re.compile(rf"^/(?:cowork|ai)/{re.escape(code)}/(\d+)(?:/|$)"), model))  # 대상의 AI 대화
    out.append((re.compile(r"^/follow-ups/(\d+)(?:/|$)"), FollowUp))
    out.append((re.compile(r"^/cowork/threads/(\d+)(?:/|$)"), AIThread))
    return out


_TARGETS: list[tuple[re.Pattern, type]] | None = None


def _guard_path(db: Session, path: str, viewer: Viewer) -> None:
    """주소가 가리키는 팀 공유 기록을 볼 수 없으면 404 (없는 기록은 화면이 원래대로 404 를 낸다)."""
    global _TARGETS
    if _TARGETS is None:
        _TARGETS = _path_targets()
    for pattern, model in _TARGETS:
        m = pattern.match(path)
        if m is None:
            continue
        obj_id = int(m.group(1))
        if obj_id > 2**63 - 1:  # SQLite 정수 밖: 없는 기록이다 (화면이 404 를 낸다)
            return
        with unfiltered(db):
            exists = db.scalar(select(model.id).where(model.id == obj_id)) is not None
            ok = not exists or db.scalar(select(model.id).where(model.id == obj_id, visible(model, viewer))) is not None
        if not ok:
            raise HTTPException(status_code=404, detail=NOT_FOUND)


def attach(request: Request, db: Session, user: User) -> None:
    """로그인한 요청에 보기 범위를 단다: 주소 검사(모든 방법) + GET 의 읽기 거르기."""
    viewer = viewer_of(user)
    if viewer is None:
        db.info.pop(VIEWER_KEY, None)
        return
    _guard_path(db, request.url.path, viewer)
    if request.method in ("GET", "HEAD"):
        db.info[VIEWER_KEY] = viewer


@contextmanager
def unfiltered(db: Session):
    """이 안에서는 거르지 않고 모두 읽는다 (규칙 검사·지식 사본처럼 전부를 봐야 하는 곳)."""
    before = db.info.get(OFF_KEY)
    db.info[OFF_KEY] = True
    try:
        yield db
    finally:
        if before is None:
            db.info.pop(OFF_KEY, None)
        else:
            db.info[OFF_KEY] = before


@event.listens_for(Session, "do_orm_execute")
def _scope_reads(state) -> None:
    if not state.is_select or state.is_column_load:
        return
    info = state.session.info
    viewer = info.get(VIEWER_KEY)
    if viewer is None or info.get(OFF_KEY):
        return
    state.statement = state.statement.options(
        *(with_loader_criteria(model, visible(model, viewer), include_aliases=True) for model in (*SCOPED, AIThread, OpportunityInsight))
    )


# ---- 쓰기 ----

def stamp_new(session: Session) -> None:
    """새 활동 기록·제안 건·프로젝트에 팀을 적는다: 정해 두지 않았으면 만든 사람의 지금 팀 (guards 의 flush 처리기가 부른다)."""
    cache: dict[int, int | None] = {}
    for obj in session.new:
        if isinstance(obj, STAMP_ON_CREATE) and obj.team_id is None and obj.created_by_id is not None:
            if obj.created_by_id not in cache:
                with session.no_autoflush:
                    cache[obj.created_by_id] = session.scalar(select(User.team_id).where(User.id == obj.created_by_id))
            obj.team_id = cache[obj.created_by_id]


def clear_team(db: Session, team_id: int) -> None:
    """팀을 지울 때: 그 팀으로 적힌 기록의 팀을 비운다 (모두가 보는 기록이 된다). 커밋하지 않는다."""
    for model in STAMPED:
        db.execute(update(model).where(model.team_id == team_id).values(team_id=None, updated_at=model.updated_at)
                   .execution_options(synchronize_session="fetch"))


def backfill_teams_once(engine) -> dict | None:
    """시작할 때 한 번만: 팀이 빈 옛 활동 기록·제안 건·프로젝트·업무 보고의 팀을 만든 사람의 지금 팀으로 채운다 (고친 시각은 그대로).
    표시(app_settings)가 있으면 아무것도 하지 않는다 (나중에 팀이 생긴 사람의 옛 기록을 다시 옮기지 않게)."""
    with Session(engine) as db:
        if db.get(AppSetting, BACKFILL_KEY) is not None:
            return None
        filled = {}
        for model in STAMPED:
            team = select(User.team_id).where(User.id == model.created_by_id).scalar_subquery()
            filled[model.__tablename__] = db.execute(
                update(model).where(model.team_id.is_(None), model.created_by_id.is_not(None)).values(team_id=team, updated_at=model.updated_at)
                .execution_options(synchronize_session=False)).rowcount
        db.add(AppSetting(key=BACKFILL_KEY, value=filled))
        db.commit()
        return filled
