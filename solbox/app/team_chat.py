"""팀 대화 (2026-12-31 사용자 결정, 디자인 1안 "기록 옆 대화"): 영업기회·고객·솔루션 기록 옆에서 같은 팀끼리만 나누는 글.

- 대화는 **기록 하나 + 팀 하나에 하나**다. 고객·솔루션은 모든 팀이 보는 기록이라 대화에 팀을 따로 적는다.
- **누가 보나**는 `visibility.chat_visible` 한 곳이다. 관리자와 "다른 팀 기록 보기"를 켠 사람도 자기 팀 대화만 본다. 이 파일의 읽기·쓰기는 모두 그 조건을 직접 건다
  (GET 세션의 읽기 거르기가 한 번 더 막는다. POST 세션은 거르지 않으므로 여기 조건이 유일한 막이다).
- 글은 글자 그대로 저장하고 글자 그대로 그린다. AI 가 읽는 지식 사본·전체 검색·삭제 기록에는 넣지 않는다.
- 쓰기는 **쓰기 잠금을 먼저 잡고** 팀·기록·대화를 다시 읽는다: 동시에 첫 글을 써도 대화는 하나다 (유일 제약 `uq_team_chats` 은 마지막 막이).
- 여기 함수는 커밋하지 않는다 (`mark_read` 만 스스로 커밋한다)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import delete, event, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app import ontology, ui, visibility
from app.models import TeamChat, TeamChatMessage, TeamChatRead, User

TARGETS = ontology.TEAM_CHAT_TARGETS
MAX_BODY = 4000  # 활동 기록 `?text=` 와 같은 길이 (다음 PR 의 "활동 기록으로 남기기")
SHOWN = 100  # 처음 보이는 글 수. "이전 글 더 보기" 가 이만큼씩 늘린다
SHOWN_MAX = 2000
EMPTY = "글을 적어 주세요."
TOO_LONG = f"글은 {MAX_BODY:,}자까지 쓸 수 있어요."
NO_TEAM = "소속 팀이 정해지면 팀 대화를 쓸 수 있어요."
TEAM_CHANGED = "소속 팀이 바뀌었어요. 화면을 새로 고친 뒤 다시 써 주세요."


class ChatProblem(Exception):
    """저장할 수 없다 (문구는 화면에 그대로 보인다)."""

    def __init__(self, text: str, status: int = 400):
        super().__init__(text)
        self.text, self.status = text, status


@dataclass
class Line:
    id: int
    mine: bool
    name: str
    initial: str
    time: str
    body: str


@dataclass
class View:
    code: str
    obj_id: int
    name: str  # 기록 이름
    team_id: int | None
    team: str = ""
    count: int = 0
    older: int = 0  # 아직 보이지 않은 앞쪽 글 수
    shown: int = SHOWN
    last_id: int = 0
    new: int = 0  # 내가 읽은 곳 뒤에 다른 사람이 쓴 글 수
    days: list[tuple[str, list[Line]]] = field(default_factory=list)
    text: str = ""  # 저장하지 못한 글 (폼에 그대로 남긴다)
    error: str = ""

    @property
    def url(self) -> str:
        return f"/team-chat/{self.code}/{self.obj_id}"

    @property
    def page(self) -> str:
        return ontology.detail_url(self.code, self.obj_id)

    @property
    def latest(self) -> Line | None:
        return self.days[-1][1][-1] if self.days else None

    @property
    def version(self) -> str:
        """글 목록이 그대로인지 보는 값: 글이 더해지거나 지워지면 바뀐다."""
        return f"{self.count}-{self.last_id}"

    @property
    def note(self) -> str:
        if self.code == "opportunity":
            return f"{self.team}만 봐요."
        return f"{ontology.label(self.code)} 기록은 모든 팀이 보지만 이 대화는 {self.team}만 봐요."


def clean(text: str) -> str:
    return (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "").strip()


def problem(body: str) -> str | None:
    return EMPTY if not body else TOO_LONG if len(body) > MAX_BODY else None


def find_target(db: Session, user: User, code: str, obj_id: int):
    """`user` 가 볼 수 있는 대상 기록 (리서치 자료로 옮긴 솔루션도). 없거나 볼 수 없으면 None."""
    if code not in TARGETS:
        return None
    obj = db.get(ontology.TYPES[code].model, obj_id)
    return obj if obj is not None and visibility.sees(db, user, obj) else None


def _chat(db: Session, user: User, code: str, obj_id: int) -> TeamChat | None:
    return db.scalar(select(TeamChat).where(TeamChat.target_type == code, TeamChat.target_id == obj_id,
                                            visibility.chat_visible(TeamChat, visibility.chat_viewer_of(user))))


# ---- 읽기 ----

def _day_label(d: date, today: date) -> str:
    return "오늘" if d == today else f"{ui.short_date(d, today)} {ui.WEEKDAYS[d.weekday()]}요일"


def view(db: Session, user: User, code: str, obj, shown: int = SHOWN, text: str = "", error: str = "") -> View:
    """대화 칸에 그릴 값. 질의 수는 글 수와 무관하다."""
    v = View(code=code, obj_id=obj.id, name=obj.name, team_id=user.team_id, shown=max(SHOWN, min(shown, SHOWN_MAX)), text=text, error=error)
    if user.team is None:
        v.team_id = None
        return v
    v.team = user.team.name
    chat = _chat(db, user, code, obj.id)
    if chat is None:
        return v
    v.count, v.last_id = db.execute(select(func.count(TeamChatMessage.id), func.coalesce(func.max(TeamChatMessage.id), 0))
                                    .where(TeamChatMessage.chat_id == chat.id)).one()
    if not v.count:
        return v
    rows = list(db.scalars(select(TeamChatMessage).where(TeamChatMessage.chat_id == chat.id).options(selectinload(TeamChatMessage.author))
                           .order_by(TeamChatMessage.created_at.desc(), TeamChatMessage.id.desc()).limit(v.shown)))[::-1]
    v.older = v.count - len(rows)
    read = db.scalar(select(TeamChatRead.last_message_id).where(TeamChatRead.chat_id == chat.id, TeamChatRead.user_id == user.id)) or 0
    v.new = db.scalar(select(func.count(TeamChatMessage.id)).where(
        TeamChatMessage.chat_id == chat.id, TeamChatMessage.id > read, TeamChatMessage.author_id.is_distinct_from(user.id))) or 0
    today = date.today()
    for m in rows:
        label = _day_label(m.created_at.date(), today)
        if not v.days or v.days[-1][0] != label:
            v.days.append((label, []))
        name = (m.author.name or m.author.username) if m.author is not None else "없는 사용자"
        mine = m.author_id == user.id
        v.days[-1][1].append(Line(m.id, mine, "나" if mine else name, name[:1], f"{m.created_at:%H:%M}", m.body))
    return v


def counts(db: Session, code: str, ids) -> dict[int, int]:
    """지우기 전에 알리는 **우리 팀** 대화의 글 수 (0은 뺀다). 다른 팀 대화가 있는지는 숫자로도 드러내지 않는다."""
    who = db.info.get(visibility.CHAT_KEY)
    if code not in TARGETS or who is None or not ids:
        return {}
    return dict(db.execute(select(TeamChat.target_id, func.count(TeamChatMessage.id)).join(TeamChatMessage, TeamChatMessage.chat_id == TeamChat.id)
                           .where(TeamChat.target_type == code, TeamChat.target_id.in_(list(ids)), visibility.chat_visible(TeamChat, who))
                           .group_by(TeamChat.target_id)).all())


# ---- 쓰기 ----

def _lock(db: Session, user: User) -> None:
    """쓰기 잠금을 먼저 잡고 사용자를 다시 읽는다: 그 뒤에 읽은 팀·대화는 커밋할 때까지 남이 바꾸지 못한다."""
    db.rollback()
    db.execute(update(TeamChat).where(TeamChat.id == -1).values(last_message_at=None).execution_options(synchronize_session=False))
    db.refresh(user)


def send(db: Session, user: User, code: str, obj_id: int, body: str, team_id: int | None) -> TeamChatMessage:
    """글 하나를 넣는다. `team_id` 는 화면을 그릴 때의 팀: 그 사이 팀을 옮겼으면 새 팀에 잘못 쓰지 않게 막는다."""
    body = clean(body)
    if text := problem(body):
        raise ChatProblem(text)
    _lock(db, user)
    if user.team_id is None:
        raise ChatProblem(NO_TEAM, 403)
    if team_id != user.team_id:
        raise ChatProblem(TEAM_CHANGED, 409)
    if find_target(db, user, code, obj_id) is None:
        raise LookupError(code)
    chat = _chat(db, user, code, obj_id)
    if chat is None:
        chat = TeamChat(target_type=code, target_id=obj_id, team_id=user.team_id)
        db.add(chat)
        db.flush()
    m = TeamChatMessage(chat_id=chat.id, author_id=user.id, body=body, created_at=datetime.now())
    chat.last_message_at = m.created_at
    db.add(m)
    db.flush()
    return m


def own_message(db: Session, user: User, message_id: int) -> TeamChatMessage | None:
    """지울 수 있는 글: 내 팀 대화에 내가 쓴 글만 (관리자도 남의 글은 지우지 못한다)."""
    return db.scalar(select(TeamChatMessage).where(TeamChatMessage.id == message_id, TeamChatMessage.author_id == user.id,
                                                   visibility.chat_visible(TeamChatMessage, visibility.chat_viewer_of(user))))


def target_of(db: Session, message: TeamChatMessage) -> tuple[str, int]:
    chat = db.get(TeamChat, message.chat_id)
    return chat.target_type, chat.target_id


def remove(db: Session, user: User, message_id: int) -> tuple[str, int]:
    """내 글을 지우고 대상 (유형, 번호)를 돌려준다. 부름은 DB 가 함께 지우고, 이미 만든 후속 조치·활동 기록은 남는다."""
    _lock(db, user)
    m = own_message(db, user, message_id)
    if m is None:
        raise LookupError(message_id)
    where = target_of(db, m)
    chat_id = m.chat_id
    db.delete(m)
    db.flush()
    db.get(TeamChat, chat_id).last_message_at = db.scalar(select(func.max(TeamChatMessage.created_at)).where(TeamChatMessage.chat_id == chat_id))
    db.flush()
    return where


def mark_read(db: Session, user: User, code: str, obj_id: int, up_to: int) -> None:
    """`up_to` 번 글까지 읽은 것으로 적고 커밋한다. 뒤로 가지 않고, 이 대화에 없는 번호까지 앞서 읽은 것으로 치지 않는다."""
    chat = _chat(db, user, code, obj_id)
    if chat is None:
        return
    chat_id, user_id = chat.id, user.id
    last = min(up_to, db.scalar(select(func.max(TeamChatMessage.id)).where(TeamChatMessage.chat_id == chat_id)) or 0)
    if last <= 0:
        return
    mine = (TeamChatRead.chat_id == chat_id, TeamChatRead.user_id == user_id)
    for _ in range(2):
        before = db.scalar(select(TeamChatRead.last_message_id).where(*mine))
        if before is not None:
            if before < last:
                db.execute(update(TeamChatRead).where(*mine, TeamChatRead.last_message_id < last).values(last_message_id=last).execution_options(synchronize_session=False))
                db.commit()
            return
        try:
            db.add(TeamChatRead(chat_id=chat_id, user_id=user_id, last_message_id=last))
            db.commit()
            return
        except IntegrityError:  # 창 두 개가 동시에 처음 읽었거나(다시 돌며 앞선 쪽을 남긴다) 대화가 막 지워졌다
            db.rollback()


# ---- 합치기·지우기 ----

def merge_targets(db: Session, code: str, keep_id: int, absorb_id: int) -> None:
    """기록을 합칠 때: 같은 팀 대화가 양쪽에 있으면 글을 남는 대화로 모으고(보이는 순서는 쓴 때), 한쪽에만 있으면 번호만 바꾼다.
    읽은 곳은 더 앞쪽을 쓴다: 안 읽은 글이 읽은 것으로 묻히지 않게."""
    plain = {"synchronize_session": False}
    db.flush()
    chats = list(db.execute(select(TeamChat.id, TeamChat.team_id, TeamChat.activity_id, TeamChat.last_message_at)
                            .where(TeamChat.target_type == code, TeamChat.target_id == absorb_id)))
    for chat_id, team_id, activity_id, last_at in chats:
        twin = db.execute(select(TeamChat.id, TeamChat.activity_id, TeamChat.last_message_at).where(
            TeamChat.target_type == code, TeamChat.target_id == keep_id, TeamChat.team_id == team_id)).first() if team_id is not None else None
        if twin is None:
            db.execute(update(TeamChat).where(TeamChat.id == chat_id).values(target_id=keep_id).execution_options(**plain))
            continue
        here = dict(db.execute(select(TeamChatRead.user_id, TeamChatRead.last_message_id).where(TeamChatRead.chat_id == twin.id)).all())
        there = dict(db.execute(select(TeamChatRead.user_id, TeamChatRead.last_message_id).where(TeamChatRead.chat_id == chat_id)).all())
        for user_id, last in here.items():
            db.execute(update(TeamChatRead).where(TeamChatRead.chat_id == twin.id, TeamChatRead.user_id == user_id)
                       .values(last_message_id=min(last, there.get(user_id, 0))).execution_options(**plain))
        db.execute(update(TeamChatMessage).where(TeamChatMessage.chat_id == chat_id).values(chat_id=twin.id).execution_options(**plain))
        db.execute(update(TeamChat).where(TeamChat.id == twin.id).values(
            last_message_at=max((t for t in (twin.last_message_at, last_at) if t is not None), default=None),
            activity_id=twin.activity_id if twin.activity_id is not None else activity_id).execution_options(**plain))
        db.execute(delete(TeamChat).where(TeamChat.id == chat_id).execution_options(**plain))


@event.listens_for(Session, "before_flush")
def _drop_chats_of_deleted(session: Session, _ctx, _instances) -> None:
    """대상 기록을 지우면 모든 팀의 대화도 지운다 (글·부름·읽은 곳은 DB 가 함께 지운다). `cowork._drop_threads_of_deleted` 와 같은 자리."""
    models = tuple(ontology.TYPES[code].model for code in TARGETS)
    for code, oid in [(ontology.type_of(o), o.id) for o in session.deleted if isinstance(o, models) and o.id is not None]:
        session.execute(delete(TeamChat).where(TeamChat.target_type == code, TeamChat.target_id == oid).execution_options(synchronize_session=False))
