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
  코어 질의(연결 따라가기의 걸음 `relations.Edge.pairs`, 단계 이동 세기)는 걸러지지 않으므로 그 자리에서 `current`·`visible_ids` 로 거른다.
  POST 는 거르지 않는다: 지우기 전 딸린 기록 세기·연쇄 삭제·지식 사본 쓰기가 전부를 봐야 해서다 (대상 기록 자체는 위의 주소 검사가 막는다).
  POST 가 화면을 다시 그릴 때(오류·충돌 알림)는 새 세션에서 GET 과 같은 범위로 그린다 (`app/redraw.py` 의 `@redraws`).
  연결 목록을 통째로 바꾸는 폼 저장은 `relink` 로: 볼 수 없는 번호는 잇지 않고, 지금 이어진 것 중 볼 수 없는 것은 그대로 둔다.
  폼이 보낸 번호 하나를 잇는 칸(제안 건의 영업기회·프로젝트, 수주 전환의 기존 프로젝트)은 `sees` 로, 목록의 일괄 처리(영업기회 단계,
  후속 조치 완료·담당)는 `visible_rows` 로 거른다 (2026-12-15 검토: 일괄 처리가 다른 팀 기록을 바꿨다).
- **팀 대화** (`chat_visible`, 2026-12-31 사용자 결정)만 규칙이 다르다: 관리자와 "다른 팀 기록 보기"를 켠 사람도 **자기 팀 대화만** 보고, 팀이 빈 대화는 아무도 못 본다.
  그래서 `SCOPED`·`READ_SCOPED` 에 넣지 않고 따로 건다: 주소 검사(`_guard_chat`)와 GET 읽기 거르기를 모든 로그인 사용자에게 하고, `unfiltered` 로도 풀리지 않는다.
  POST 는 `app/team_chat.py` 가 같은 조건을 쓰기 잠금 안에서 다시 확인한다.
- **팀 대화에서 나온 일** (`activities.from_team_chat` 표시가 있는 활동 기록과 그 후속 조치, 2026-12-31)은 팀 대화와 같다: 대화의 팀 사람만 보고, 관리자도 다른 팀 것은 못 보며,
  팀이 비면 아무도 못 본다. **모든 세션의 읽기에서 기본으로 뺀다** (`_scope_chat_work`): 보는 사람이 달린 요청에서만 자기 팀 것이 보인다. 그래서 AI 작업·예약 작업·지식 사본·명령줄은
  새 코드가 이 규칙을 몰라도 읽지 못한다. 요청 안에서 AI 가 읽을 글이나 밖으로 나가는 글(사본·업무 보고)을 만들 때는 `without_chat_work` 로 감싼다.
  팀과 상관없이 전부를 옮겨야 하는 곳(고객 합치기)만 `all_chat_work` 를 쓴다.
- AI 작업·예약 작업·지식 사본(`knowledge/`)은 거르지 않는다 (요청 세션이 아니다). AI 가 읽는 지식은 팀 간 공유하고(사용자 결정 2026-12-11),
  사본에 팀 공유 기록의 팀을 적어 출처를 밝힌다 (`team_name`, `knowledge.py`).
"""
from __future__ import annotations

import re
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache

from fastapi import HTTPException, Request
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import and_, event, false, or_, select, true, update
from sqlalchemy.orm import Session, with_loader_criteria

from app.idparse import path_number
from app.models import AIThread, Activity, AppSetting, Contract, DeletionLog, FollowUp, Opportunity, OpportunityInsight, Project, Proposal, Report, ReportPlanItem, Team, TeamChat, TeamChatMention, TeamChatMessage, TeamChatRead, User

VIEWER_KEY = "team_viewer"  # 세션 info: 거를 때 보는 사람 (Viewer)
OFF_KEY = "team_viewer_off"  # 세션 info: 잠시 거르지 않는다 (`unfiltered`)
CHAT_KEY = "chat_viewer"  # 세션 info: 팀 대화를 보는 사람 (ChatViewer). 관리자도 단다
CHAT_READS_KEY = "chat_reads"  # 세션 info: GET 의 읽기에 거는 팀 대화 조건 (요청마다 한 번 만든다)
WORK_KEY = "chat_work"  # 세션 info: 팀 대화에서 나온 일을 "none" 모두 빼거나 "all" 모두 읽는다 (없으면 보는 사람의 팀 것만)
BACKFILL_KEY = "team_scope_backfill"  # app_settings: 옛 기록의 팀을 한 번 채웠다는 표시

STAMPED = (Activity, Proposal, Project, Report, Contract)  # 만들 때 팀을 적는 기록 (`team_id` 칸)
STAMP_ON_CREATE = (Activity, Proposal, Project, Contract)  # 만든 사람의 팀을 저절로 적는 기록 (업무 보고는 만들 때 팀을 고른다: routers/reports.py)
SCOPED = (*STAMPED, Opportunity, FollowUp)  # 팀 공유 기록 전부
READ_SCOPED = (*SCOPED, AIThread, OpportunityInsight)  # GET 세션의 ORM 읽기에 보기 조건을 거는 모델 (`_scope_reads`)
# 손으로 거를 때(`visible_ids`: 연결 따라가기 걸음·폼 저장) 보는 모델. 업무 보고 계획 항목은 그 보고를 볼 수 있을 때만 보인다.
# 계획 항목은 `_scope_reads` 에 넣지 않는다: 업무 보고 화면이 계획 항목을 자기 자신과 잇는 질의(넘어온 항목)에서
# 별칭 둘의 조건이 바르게 옮겨지지 않아 SQL 오류가 났다. 업무 보고 화면은 보고 자체가 주소 검사로 막히고, 다른 화면은 연결 따라가기로만 읽는다.
FILTERED = (*READ_SCOPED, ReportPlanItem)
CHAT_MODELS = (TeamChat, TeamChatMessage, TeamChatMention, TeamChatRead)  # 팀 대화 (`chat_visible`)
CHAT_WORK = (Activity, FollowUp)  # 팀 대화에서 나온 일이 섞여 있는 모델 (`chat_work_visible`)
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
    if model is ReportPlanItem:  # 업무 보고의 계획 항목: 그 보고를 볼 수 있을 때만
        return ReportPlanItem.report_id.in_(select(Report.id).where(visible(Report, viewer)))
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


def could_see(viewer: Viewer | None):
    """지운 팀 공유 기록의 보기 조건: 삭제 기록에 남은 칸 값(`DeletionLog.snapshot`)을 받아 `visible` 과 같은 답을 내는 함수. 지울 때의 팀과 만든 사람으로 본다."""
    if viewer is None:
        return lambda was: True
    return lambda was: was.get("team_id") in (None, viewer.team_id) or was.get("created_by_id") == viewer.user_id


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


# ---- 팀 대화 ----

@dataclass(frozen=True)
class ChatViewer:
    team_id: int | None
    viewer: Viewer | None  # 대상 기록을 볼 수 있는지 볼 때 (모두 보는 사람이면 None)


def chat_viewer_of(user: User) -> ChatViewer:
    return ChatViewer(user.team_id, viewer_of(user))


def chat_visible(model, who: ChatViewer):
    """`who` 가 볼 수 있는 팀 대화·글·부름·읽은 곳의 조건. 둘 다 맞아야 한다: 대화의 팀 = 내 지금 팀, 그리고 그 기록을 볼 수 있음.
    관리자라고 넓어지지 않는다. 소속 팀이 없으면 아무것도 보이지 않는다."""
    if who.team_id is None:
        return false()
    if model is TeamChat:
        hidden = [and_(TeamChat.target_type == code, TeamChat.target_id.not_in(select(m.id).where(visible(m, who.viewer))))
                  for code, m in _scoped_codes().items()] if who.viewer is not None else []
        return and_(TeamChat.team_id == who.team_id, *(~h for h in hidden))
    if model is TeamChatMention:
        return TeamChatMention.message_id.in_(select(TeamChatMessage.id).where(chat_visible(TeamChatMessage, who)))
    return model.chat_id.in_(select(TeamChat.id).where(chat_visible(TeamChat, who)))


# ---- 팀 대화에서 나온 일 ----

def chat_work_visible(model, team_id: int | None):
    """보통 기록이거나, `team_id` 팀의 대화에서 나온 일이라는 조건 (team_id 가 None 이면 보통 기록만).
    `is_not(True)`: 칸이 새로 생긴 옛 줄의 빈 값도 보통 기록으로 본다."""
    if model is Activity:
        plain = Activity.from_team_chat.is_not(True)
        return plain if team_id is None else or_(plain, Activity.team_id == team_id)
    t = Activity.__table__  # 표를 바로 쓴다: 모델로 쓰면 이 안쪽 질의에도 위의 활동 기록 조건이 걸려 숨길 것을 찾지 못한다
    hidden = select(t.c.id).where(t.c.from_team_chat.is_(True))
    if team_id is not None:
        hidden = hidden.where(or_(t.c.team_id.is_(None), t.c.team_id != team_id))
    return FollowUp.activity_id.not_in(hidden)


@lru_cache(maxsize=256)
def _work_options(team_id: int | None) -> tuple:
    return tuple(with_loader_criteria(m, chat_work_visible(m, team_id), include_aliases=True, propagate_to_loaders=False) for m in CHAT_WORK)


@event.listens_for(Session, "do_orm_execute")
def _scope_chat_work(state) -> None:
    if not state.is_select or state.is_column_load:
        return
    info = state.session.info
    mode = info.get(WORK_KEY)
    if mode == "all":
        return
    who = info.get(CHAT_KEY) if mode is None else None
    state.statement = state.statement.options(*_work_options(who.team_id if who is not None else None))


@contextmanager
def _work_mode(db: Session, mode: str):
    before = db.info.get(WORK_KEY)
    db.info[WORK_KEY] = mode
    try:
        yield db
    finally:
        if before is None:
            db.info.pop(WORK_KEY, None)
        else:
            db.info[WORK_KEY] = before


def without_chat_work(db: Session):
    """이 안에서는 우리 팀 것이라도 팀 대화에서 나온 일을 읽지 않는다: AI 가 읽을 글, 지식 사본, 업무 보고를 만들 때.
    이미 읽어 둔 연결(`opp.activities`)은 세션에 남아 있으므로 그 자리에서 `is_chat_work` 로도 거른다."""
    return _work_mode(db, "none")


def all_chat_work(db: Session):
    """이 안에서는 모든 팀의 팀 대화에서 나온 일을 읽는다: 고객 합치기처럼 연결을 빠짐없이 옮겨야 하는 곳만. 화면에 그리는 값에는 쓰지 않는다."""
    return _work_mode(db, "all")


def is_chat_work(obj) -> bool:
    """팀 대화에서 나온 활동 기록이거나 그 후속 조치인가."""
    if isinstance(obj, FollowUp):
        obj = obj.activity
    return isinstance(obj, Activity) and bool(obj.from_team_chat)


def loadable_ids(db: Session, model, ids) -> set[int]:
    """코어 질의가 준 번호 중 이 세션이 읽을 수 있는 것 (팀 대화에서 나온 일을 뺀다). 그 밖의 모델은 그대로."""
    ids = set(ids)
    if model not in CHAT_WORK or not ids or db.info.get(WORK_KEY) == "all":
        return ids
    out, ordered = set(), sorted(ids)
    for i in range(0, len(ordered), 500):
        out.update(db.scalars(select(model.id).where(model.id.in_(ordered[i:i + 500]))))
    return out


_CHAT_PATH = re.compile(r"^/team-chat/messages/([0-9]+)(?:/|$)")


def _guard_chat(db: Session, path: str, who: ChatViewer) -> None:
    """글 하나를 가리키는 주소: 내 팀 대화의 글이 아니면 관리자도 404."""
    m = _CHAT_PATH.match(path)
    if m is None:
        return
    message_id = path_number(m.group(1))
    if message_id is None or db.scalar(select(TeamChatMessage.id).where(TeamChatMessage.id == message_id, chat_visible(TeamChatMessage, who))) is None:
        raise HTTPException(status_code=404, detail=NOT_FOUND)


# ---- 요청에 달기 ----

def _path_targets() -> list[tuple[re.Pattern, type]]:
    from app import ontology

    out = []
    for code, model in _scoped_codes().items():
        url = ontology.TYPES[code].detail_url
        if url:
            out.append((re.compile("^" + re.escape(url).replace(re.escape("{id}"), r"([0-9]+)") + r"(?:/|$)"), model))
            out.append((re.compile(rf"^/(?:cowork|ai)/{re.escape(code)}/([0-9]+)(?:/|$)"), model))  # 대상의 AI 대화
        out.append((re.compile(rf"^/team-chat/{re.escape(code)}/([0-9]+)(?:/|$)"), model))  # 대상의 팀 대화 (기록을 볼 수 없으면 대화도 404)
        out.append((re.compile(rf"^/alignment/{re.escape(code)}/([0-9]+)(?:/|$)"), model))  # 대상의 정렬 점검 (다시 점검·진행 조각)
    out.append((re.compile(r"^/follow-ups/([0-9]+)(?:/|$)"), FollowUp))
    out.append((re.compile(r"^/cowork/threads/([0-9]+)(?:/|$)"), AIThread))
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
        obj_id = path_number(m.group(1))
        if obj_id is None:  # 번호가 될 수 없는 수: 없는 기록이다 (화면이 404 를 낸다)
            return
        with unfiltered(db):
            exists = db.scalar(select(model.id).where(model.id == obj_id)) is not None
            ok = not exists or db.scalar(select(model.id).where(model.id == obj_id, visible(model, viewer))) is not None
        if not ok:
            raise HTTPException(status_code=404, detail=NOT_FOUND)


_INT = TypeAdapter(int)


def _check_numbers(request: Request) -> None:
    """주소의 번호 칸은 숫자만 받는다 (`idparse.path_number`): 화면이 번호로 읽을 수 있는 글이 아래의 주소 검사에는 다르게 보이는 일이 없게. 번호로 읽을 수 없는 글은 원래대로 입력 검증이 답한다."""
    dependant = getattr(request.scope.get("route"), "dependant", None)
    texts = {p.name for p in dependant.path_params if p.field_info.annotation is str} if dependant is not None else set()
    for name, raw in request.path_params.items():
        if name in texts or not isinstance(raw, str) or path_number(raw) is not None:
            continue
        try:
            _INT.validate_python(raw)
        except ValidationError:
            continue
        raise HTTPException(status_code=404, detail=NOT_FOUND)


def attach(request: Request, db: Session, user: User) -> None:
    """로그인한 요청에 보기 범위를 단다: 주소 검사(모든 방법) + GET 의 읽기 거르기."""
    _check_numbers(request)
    path = request.scope["path"]  # 주소를 화면에 이어 준 그 값 (`request.url` 은 다시 조립한 것이다)
    request.state.scope_db = db  # POST 가 다시 그리는 화면에 보기 범위가 빠졌을 때 쓴다 (app/redraw.py)
    chat = db.info[CHAT_KEY] = chat_viewer_of(user)  # 팀 대화는 모두 보는 사람도 거친다
    _guard_chat(db, path, chat)
    if (viewer := viewer_of(user)) is not None:
        _guard_path(db, path, viewer)
    db.info.pop(VIEWER_KEY, None)
    if request.method in ("GET", "HEAD"):
        scope_reads(db, user)


def scope_reads(db: Session, user: User) -> None:
    """이 세션의 읽기를 `user` 가 볼 수 있는 것으로 거른다: GET 요청의 세션과, POST 가 화면을 다시 그리는 세션 (app/redraw.py)."""
    chat = db.info[CHAT_KEY] = chat_viewer_of(user)
    db.info[CHAT_READS_KEY] = tuple(with_loader_criteria(m, chat_visible(m, chat), include_aliases=True) for m in CHAT_MODELS)
    if (viewer := viewer_of(user)) is not None:
        db.info[VIEWER_KEY] = viewer


@contextmanager
def unfiltered(db: Session):
    """이 안에서는 거르지 않고 모두 읽는다 (규칙 검사·지식 사본처럼 전부를 봐야 하는 곳). 팀 대화만은 여기서도 거른다."""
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
    if chat := info.get(CHAT_READS_KEY):
        state.statement = state.statement.options(*chat)
    viewer = info.get(VIEWER_KEY)
    if viewer is None or info.get(OFF_KEY):
        return
    state.statement = state.statement.options(
        *(with_loader_criteria(model, visible(model, viewer), include_aliases=True) for model in READ_SCOPED)
    )


def current(db: Session) -> Viewer | None:
    """이 세션이 지금 거르는 보는 사람 (GET 요청 세션). 거르지 않으면 None. 코어 질의를 손으로 거를 때 쓴다."""
    if db.info.get(OFF_KEY):
        return None
    return db.info.get(VIEWER_KEY)


def visible_ids(db: Session, model, ids, viewer: Viewer | None) -> set[int]:
    """`ids` 중 `viewer` 가 볼 수 있는 번호. 거르는 모델이 아니거나 viewer 가 None 이면 그대로. 질의 수는 번호 500개마다 하나."""
    ids = set(ids)
    if viewer is None or model not in FILTERED or not ids:
        return ids
    out: set[int] = set()
    ordered = sorted(ids)
    with unfiltered(db):
        for i in range(0, len(ordered), 500):
            chunk = ordered[i:i + 500]
            out.update(db.scalars(select(model.id).where(model.id.in_(chunk), visible(model, viewer))))
    return out


def sees(db: Session, user: User | None, obj) -> bool:
    """POST 에서 폼이 보낸 번호 하나를 이을 때 쓴다: `user` 가 `obj` 를 볼 수 있나 (거르는 모델이 아니거나 모두 보는 사람이면 참, 없는 기록은 거짓).
    POST 세션은 거르지 않으므로, 번호를 짐작해 남의 팀 기록에 잇거나 바꾸지 못하게 이 검사를 거친다."""
    if obj is None:
        return False
    viewer = viewer_of(user) if user is not None else None
    return obj.id in visible_ids(db, type(obj), [obj.id], viewer)


def history_hidden(db: Session, model, ids) -> set[int]:
    """이력 줄의 상대 번호 `ids` 중 그 줄을 보이지 않을 것 (칸·연결 이력, 2027-01-01).
    - 있는 기록: 이 세션이 읽을 수 없으면 뺀다 (다른 팀 기록, 다른 팀 대화에서 나온 일).
    - 지운 기록: 누구 팀 것이었는지 알 수 없으므로 팀 공유 기록이면 모두 보는 사람에게만 보인다. 팀 대화에서 나온 일을 지운 것은 누구에게도 보이지 않는다."""
    ids = set(ids)
    if model not in FILTERED or not ids:
        return set()
    ordered = sorted(ids)
    seen: set[int] = set()
    for i in range(0, len(ordered), 500):
        seen.update(db.scalars(select(model.id).where(model.id.in_(ordered[i:i + 500]))))
    if model not in READ_SCOPED:  # 세션이 스스로 거르지 않는 모델 (업무 보고의 계획 항목)
        seen = visible_ids(db, model, seen, current(db))
    left = sorted(ids - seen)
    if not left or current(db) is not None:
        return set(left)
    table, out = model.__table__, set()
    for i in range(0, len(left), 500):
        part = left[i:i + 500]
        out.update(db.connection().scalars(select(table.c.id).where(table.c.id.in_(part))))  # 있는데 읽을 수 없는 것
        if model is Activity:  # 팀 대화에서 나온 일은 삭제 기록에 칸 값이 없다 (`deletions.record`)
            logs = db.execute(select(DeletionLog.target_id, DeletionLog.snapshot).where(DeletionLog.target_type == "activity", DeletionLog.target_id.in_(part)))
            out.update(target for target, snap in logs if not snap)
    return out


HISTORY_BATCH = 50  # 이력 줄을 한 번에 읽는 수


def recent_shown(db: Session, stmt, model, limit: int, shown) -> list:
    """이력 줄을 최신부터 묶음으로 읽어 `shown`(보일 것만 남기는 함수)을 거친 것이 `limit` 줄이 될 때까지 모은다. `stmt` 는 `model.id` 내림차순이다."""
    out: list = []
    last = None
    while len(out) < limit:
        batch = list(db.scalars((stmt if last is None else stmt.where(model.id < last)).limit(max(limit, HISTORY_BATCH))))
        if not batch:
            break
        out += shown(batch)
        last = batch[-1].id
    return out[:limit]


def visible_rows(db: Session, user: User | None, rows) -> list:
    """일괄 처리용: 폼이 보낸 번호로 읽은 `rows` 중 `user` 가 볼 수 있는 것만 (순서 그대로). 볼 수 없는 기록은 조용히 빠진다
    (주소로 열면 404 인 기록을 목록의 "여러 개 고르기"로 바꾸지 못하게)."""
    rows = list(rows)
    viewer = viewer_of(user) if user is not None else None
    if viewer is None or not rows:
        return rows
    seen = visible_ids(db, type(rows[0]), [r.id for r in rows], viewer)
    return [r for r in rows if r.id in seen]


def relink(db: Session, user: User | None, current_objs, picked) -> list:
    """폼이 고른 연결 목록으로 바꿀 때 쓴다 (POST 는 거르지 않는 세션이라 사용자를 받아 직접 거른다).
    볼 수 없는 기록은 고른 것에서 빼고(번호를 짐작해 남의 팀 기록에 잇지 못하게), 지금 이어진 것 중 볼 수 없는 것은 그대로 남긴다
    (폼에는 볼 수 있는 연결만 보이므로, 받은 값으로 통째로 바꾸면 보이지 않던 연결이 조용히 지워진다)."""
    picked = list(picked)
    viewer = viewer_of(user) if user is not None else None
    if viewer is None:
        return picked
    everything = [*current_objs, *picked]
    by_model: dict[type, set[int]] = {}
    for o in everything:
        by_model.setdefault(type(o), set()).add(o.id)
    seen = {m: visible_ids(db, m, ids, viewer) for m, ids in by_model.items()}
    out = [o for o in picked if o.id in seen[type(o)]]
    out += [o for o in current_objs if o.id not in seen[type(o)] and o not in out]
    return out


def team_name(db: Session, obj) -> str:
    """팀 공유 기록의 팀 이름 (지식 사본에 출처로 적는다). 팀이 정해지지 않았거나 팀 공유 기록이 아니면 빈 글.
    팀·사람은 `db.get` 으로 읽어 세션의 식별 맵에 남으므로, 기록이 많아도 질의는 서로 다른 팀·담당 수만큼이다."""
    team_id = None
    if isinstance(obj, STAMPED):
        team_id = obj.team_id
    elif isinstance(obj, Opportunity):
        owner = db.get(User, obj.owner_user_id) if obj.owner_user_id is not None else None
        team_id = owner.team_id if owner is not None else None
    elif isinstance(obj, FollowUp):
        team_id = obj.activity.team_id if obj.activity is not None else None
    elif isinstance(obj, ReportPlanItem):
        team_id = obj.report.team_id if obj.report is not None else None
    if team_id is None:
        return ""
    with unfiltered(db):
        team = db.get(Team, team_id)
    return team.name if team is not None else ""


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
