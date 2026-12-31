"""팀 대화 (2026-12-31 사용자 결정, 디자인 1안 "기록 옆 대화"): 영업기회·고객·솔루션 기록 옆에서 같은 팀끼리만 나누는 글.

- 대화는 **기록 하나 + 팀 하나에 하나**다. 고객·솔루션은 모든 팀이 보는 기록이라 대화에 팀을 따로 적는다.
- **누가 보나**는 `visibility.chat_visible` 한 곳이다. 관리자와 "다른 팀 기록 보기"를 켠 사람도 자기 팀 대화만 본다. 이 파일의 읽기·쓰기는 모두 그 조건을 직접 건다
  (GET 세션의 읽기 거르기가 한 번 더 막는다. POST 세션은 거르지 않으므로 여기 조건이 유일한 막이다).
- 글은 글자 그대로 저장하고 글자 그대로 그린다. AI 가 읽는 지식 사본·전체 검색·삭제 기록에는 넣지 않는다.
- 쓰기는 **쓰기 잠금을 먼저 잡고** 팀·기록·대화를 다시 읽는다: 동시에 첫 글을 써도 대화는 하나다 (유일 제약 `uq_team_chats` 은 마지막 막이).
- **부르기**: 부른 사람은 사용자 번호로 남긴다 (`TeamChatMention`). 목록에서 골라 보낸 번호 중 같은 팀의 사용 중인 사람이고 글에 "@이름"이 남아 있는 것만 받는다. 이름만 쓴 글은 부른 것이 아니다.
- **업무로 바꾸기**: 후속 조치는 대화마다 하나인 활동 기록("팀 대화에서 나온 일", `Activity.from_team_chat`) 아래에 모은다. 그 기록과 후속 조치는 그 팀만 보고 AI·업무 보고·삭제 기록·연결 이력에는 나가지 않는다
  (`visibility.chat_work_visible`). "활동 기록으로 남기기"는 사람이 활동 기록 쓰기 화면에서 저장하는 보통 기록이라 이 규칙을 받지 않는다. 글 하나로 각각 한 번만 만든다.
- **받은 함 › 팀 대화** (`/team-chat`): 나를 부른 글 / 내가 낀 대화 / 우리 팀 전체. 메뉴·홈의 숫자는 `called_count` 하나를 쓴다 (나를 부른 글 중 읽지 않은 것).
- 여기 함수는 커밋하지 않는다 (`mark_read`·`mark_all_read` 만 스스로 커밋한다)."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import delete, event, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app import candidates, ontology, ui, visibility
from app.models import Activity, FollowUp, TeamChat, TeamChatMention, TeamChatMessage, TeamChatRead, User

TARGETS = ontology.TEAM_CHAT_TARGETS
MAX_BODY = 4000
MAX_TASK = 300
TASK_CUT = 200  # 할 일 칸에 미리 채우는 첫 문장의 길이
MAX_MENTIONS = 50
WORK_TITLE = "팀 대화에서 나온 일"
WORK_TEXT = "팀 대화에서 만든 후속 조치를 모은 기록이에요."
SHOWN = 100  # 처음 보이는 글 수. "이전 글 더 보기" 가 이만큼씩 늘린다
SHOWN_MAX = 2000
EMPTY = "글을 적어 주세요."
TOO_LONG = f"글은 {MAX_BODY:,}자까지 쓸 수 있어요."
NO_TEAM = "소속 팀이 정해지면 팀 대화를 쓸 수 있어요."
TEAM_CHANGED = "소속 팀이 바뀌었어요. 화면을 새로 고친 뒤 다시 써 주세요."


NO_TASK = "할 일을 적어 주세요."
LONG_TASK = f"할 일은 {MAX_TASK}자까지 쓸 수 있어요."
BAD_OWNER = "담당은 우리 팀 사람 중에서 골라 주세요."
BAD_DUE = "기한은 날짜로 골라 주세요."
MADE_ALREADY = "이미 후속 조치로 만든 글이에요."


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
    parts: list[tuple[str, str]] = field(default_factory=list)  # (글, "" | "at" 부른 이름 | "me" 나를 부름)
    called: bool = False  # 나를 부른 글
    task: dict | None = None  # 이 글로 만든 후속 조치 {"text", "url", "done"}
    record: dict | None = None  # 이 글로 남긴 활동 기록 {"title", "url"}
    form: "TaskForm | None" = None  # 글 아래에 펼친 "후속 조치로 만들기" 폼


@dataclass
class TaskForm:
    message_id: int
    task: str
    owner_id: int | None
    due: str
    owners: list[tuple[int, str]]
    error: str = ""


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
    mates: list[tuple[int, str, str]] = field(default_factory=list)  # 부를 수 있는 사람 (번호, 목록의 이름, 글에 넣는 이름). 나는 뺀다
    state: str = ""  # 업무로 바꾼 것들의 상태 (`version` 에 든다)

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
        """글 목록이 그대로인지 보는 값: 글이 더해지거나 지워지거나 업무로 바뀌면 바뀐다."""
        return f"{self.count}-{self.last_id}-{self.state}"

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


def who_name(user: User | None) -> str:
    return (user.name or user.username) if user is not None else "없는 사용자"


def teammates(db: Session, team_id: int | None) -> list[tuple[int, str]]:
    """그 팀의 사용 중인 사람 [(번호, 이름)] 이름순. 이름이 같으면 아이디를 붙인다."""
    if team_id is None:
        return []
    rows = list(db.scalars(select(User).where(User.team_id == team_id, User.is_active.is_(True))))
    names = [who_name(u) for u in rows]
    return sorted(((u.id, n if names.count(n) == 1 else f"{n} ({u.username})") for u, n in zip(rows, names)), key=lambda x: (x[1], x[0]))


def split_mentions(body: str, called: list[tuple[int, str]], me: int) -> list[tuple[str, str]]:
    """글을 부른 이름에서 나눈다: [(글, "" | "at" | "me")]. 긴 이름부터 맞춰 "@김가" 가 "@김가람" 의 앞을 잘라 가지 않게."""
    kind = {}
    for user_id, name in called:
        if name:
            kind["@" + name] = "me" if user_id == me or kind.get("@" + name) == "me" else "at"
    if not kind:
        return [(body, "")]
    pattern = "(" + "|".join(re.escape(k) for k in sorted(kind, key=len, reverse=True)) + ")"
    return [(p, kind.get(p, "")) for p in re.split(pattern, body) if p]


def _called(db: Session, message_ids) -> dict[int, list[tuple[int, str]]]:
    out: dict[int, list[tuple[int, str]]] = {}
    for mid, u in db.execute(select(TeamChatMention.message_id, User).join(User, User.id == TeamChatMention.user_id)
                             .where(TeamChatMention.message_id.in_(list(message_ids))).order_by(User.id)):
        out.setdefault(mid, []).append((u.id, who_name(u)))
    return out


def _state(db: Session, chat_id: int) -> str:
    """업무로 바꾼 것이 그대로인지: 만든 후속 조치·활동 기록 수와 후속 조치를 마지막으로 고친 때."""
    made, kept, at = db.execute(select(func.count(TeamChatMessage.follow_up_id), func.count(TeamChatMessage.activity_id), func.max(FollowUp.updated_at))
                                .select_from(TeamChatMessage).outerjoin(FollowUp, FollowUp.id == TeamChatMessage.follow_up_id)
                                .where(TeamChatMessage.chat_id == chat_id)).one()
    return f"{made}-{kept}-{at:%y%m%d%H%M%S%f}" if at is not None else f"{made}-{kept}"


def _task_line(f: FollowUp, today: date) -> dict:
    bits = [f.task, f.owner or "담당 없음", ui.short_date(f.due, today) if f.due else "기한 없음"]
    return {"text": " · ".join(bits), "url": ontology.detail_url("activity", f.activity_id), "done": f.done}


def view(db: Session, user: User, code: str, obj, shown: int = SHOWN, text: str = "", error: str = "", form: "int | TaskForm | None" = None) -> View:
    """대화 칸에 그릴 값. 질의 수는 글 수와 무관하다."""
    v = View(code=code, obj_id=obj.id, name=obj.name, team_id=user.team_id, shown=max(SHOWN, min(shown, SHOWN_MAX)), text=text, error=error)
    if user.team is None:
        v.team_id = None
        return v
    v.team = user.team.name
    team = teammates(db, user.team_id)
    raw = dict(db.execute(select(User.id, func.coalesce(func.nullif(User.name, ""), User.username)).where(User.id.in_([i for i, _n in team]))).all())
    v.mates = [(i, label, raw[i]) for i, label in team if i != user.id]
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
    v.state = _state(db, chat.id)
    called = _called(db, [m.id for m in rows])
    tasks = {f.id: f for f in db.scalars(select(FollowUp).where(FollowUp.id.in_([m.follow_up_id for m in rows if m.follow_up_id is not None])))}
    titles = dict(db.execute(select(Activity.id, Activity.title).where(Activity.id.in_([m.activity_id for m in rows if m.activity_id is not None]))).all())
    open_id = form.message_id if isinstance(form, TaskForm) else form
    for m in rows:
        label = _day_label(m.created_at.date(), today)
        if not v.days or v.days[-1][0] != label:
            v.days.append((label, []))
        name = who_name(m.author)
        mine = m.author_id == user.id
        line = Line(m.id, mine, "나" if mine else name, name[:1], f"{m.created_at:%H:%M}", m.body,
                    parts=split_mentions(m.body, called.get(m.id, []), user.id), called=any(i == user.id for i, _n in called.get(m.id, [])))
        if m.follow_up_id is not None:
            line.task = _task_line(tasks[m.follow_up_id], today) if m.follow_up_id in tasks else {"text": "만든 후속 조치", "url": "", "done": False}
        if m.activity_id is not None:  # 활동 기록의 팀이 우리 팀이 아니면 (다른 팀으로 옮긴 사람이 남긴 것) 제목을 보이지 않는다
            line.record = {"title": titles.get(m.activity_id) or "(제목 없음)", "url": ontology.detail_url("activity", m.activity_id)} if m.activity_id in titles else {"title": "남긴 활동 기록", "url": ""}
        if m.id == open_id and line.task is None:
            line.form = form if isinstance(form, TaskForm) else task_form(m, called.get(m.id, []), team, user)
        v.days[-1][1].append(line)
    return v


# ---- 쓰기 ----

def _lock(db: Session, user: User) -> None:
    """쓰기 잠금을 먼저 잡고 사용자를 다시 읽는다: 그 뒤에 읽은 팀·대화는 커밋할 때까지 남이 바꾸지 못한다."""
    db.rollback()
    db.execute(update(TeamChat).where(TeamChat.id == -1).values(last_message_at=None).execution_options(synchronize_session=False))
    db.refresh(user)
    db.info[visibility.CHAT_KEY] = visibility.chat_viewer_of(user)  # 잠근 뒤의 팀으로 읽는다


def send(db: Session, user: User, code: str, obj_id: int, body: str, team_id: int | None, call=()) -> TeamChatMessage:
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
    for u in _callable(db, user, body, call):
        db.add(TeamChatMention(message_id=m.id, user_id=u.id))
    db.flush()
    return m


def _callable(db: Session, user: User, body: str, ids) -> list[User]:
    """부를 수 있는 사람만: 같은 팀의 사용 중인 다른 사람이고 글에 "@이름"이 남아 있다."""
    ids = list(dict.fromkeys(i for i in ids if i is not None))[:MAX_MENTIONS]
    rows = db.scalars(select(User).where(User.id.in_(ids), User.team_id == user.team_id, User.is_active.is_(True), User.id != user.id).order_by(User.id)) if ids else []
    return [u for u in rows if "@" + who_name(u) in body]


def own_message(db: Session, user: User, message_id: int) -> TeamChatMessage | None:
    """지울 수 있는 글: 내 팀 대화에 내가 쓴 글만 (관리자도 남의 글은 지우지 못한다)."""
    return db.scalar(select(TeamChatMessage).where(TeamChatMessage.id == message_id, TeamChatMessage.author_id == user.id,
                                                   visibility.chat_visible(TeamChatMessage, visibility.chat_viewer_of(user))))


def reach_of(db: Session, m: TeamChatMessage) -> int:
    """이 글이 보이려면 몇 개를 보여야 하나 (오래된 글의 폼을 펼친 화면)."""
    newer = db.scalar(select(func.count(TeamChatMessage.id)).where(TeamChatMessage.chat_id == m.chat_id, TeamChatMessage.created_at >= m.created_at)) or 0
    return min(SHOWN_MAX, max(SHOWN, newer))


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
    called = (TeamChatMention.user_id == user_id, TeamChatMention.read_at.is_(None), TeamChatMention.message_id.in_(
        select(TeamChatMessage.id).where(TeamChatMessage.chat_id == chat_id, TeamChatMessage.id <= last)))
    if db.scalar(select(TeamChatMention.message_id).where(*called).limit(1)) is not None:
        db.execute(update(TeamChatMention).where(*called).values(read_at=datetime.now()).execution_options(synchronize_session=False))
        db.commit()  # 나를 부른 글도 읽은 것으로 (받은 함의 숫자가 이 값을 센다)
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


# ---- 받은 함 › 팀 대화 ----

INBOX_VIEWS = (("me", "나를 부른 글"), ("joined", "내가 낀 대화"), ("team", "우리 팀 전체"))
INBOX_CUT = 160  # 줄에 보이는 글의 길이 (넘치는 것은 화면이 줄인다)


@dataclass
class Row:
    """받은 함의 한 줄. "나를 부른 글"은 글마다, 나머지 둘은 대화마다(마지막 글) 한 줄이다."""
    name: str  # 기록 이름
    kind: str
    initial: str
    who: str
    text: str
    time: str
    at: datetime
    href: str
    new: bool
    made: bool  # 후속 조치나 활동 기록으로 바꾼 글


def _my_new_calls(user: User) -> tuple:
    return (TeamChatMention.user_id == user.id, TeamChatMention.read_at.is_(None), visibility.chat_visible(TeamChatMention, visibility.chat_viewer_of(user)))


def called_count(db: Session, user: User) -> int:
    """나를 부른 글 중 읽지 않은 수: 받은 함 메뉴·탭과 홈의 숫자. 지금 볼 수 없는 대화의 글은 세지 않는다."""
    return db.scalar(select(func.count()).select_from(TeamChatMention).where(*_my_new_calls(user))) or 0 if user.team_id is not None else 0


def mark_all_read(db: Session, user: User) -> None:
    """[모두 읽음]: 나를 부른 글의 숫자만 0 으로 만든다 (대화의 읽은 곳은 그대로). 스스로 커밋한다."""
    db.execute(update(TeamChatMention).where(*_my_new_calls(user)).values(read_at=datetime.now()).execution_options(synchronize_session=False))
    db.commit()


def _inbox_conds(user: User, view: str) -> list:
    """보기마다의 조건. 글 하나가 한 줄이다: 대화 보기에서는 그 대화의 마지막 글."""
    m2, call = TeamChatMessage.__table__.alias("m2"), TeamChatMention.__table__  # 바깥 조건이 이미 볼 수 있는 대화로 좁히므로 안쪽은 표를 바로 읽는다
    conds = [visibility.chat_visible(TeamChatMessage, visibility.chat_viewer_of(user))]
    if view == "me":
        return [*conds, TeamChatMention.user_id == user.id]
    conds.append(TeamChatMessage.id == select(m2.c.id).where(m2.c.chat_id == TeamChat.id).order_by(m2.c.created_at.desc(), m2.c.id.desc()).limit(1).correlate(TeamChat).scalar_subquery())
    if view == "joined":
        mine = select(m2.c.chat_id).where(m2.c.author_id == user.id)
        called = select(m2.c.chat_id).join(call, call.c.message_id == m2.c.id).where(call.c.user_id == user.id)
        conds.append(or_(TeamChat.id.in_(mine), TeamChat.id.in_(called)))
    return conds


def _inbox_from(stmt, view: str):
    stmt = stmt.select_from(TeamChatMessage).join(TeamChat, TeamChat.id == TeamChatMessage.chat_id)
    return stmt.join(TeamChatMention, TeamChatMention.message_id == TeamChatMessage.id) if view == "me" else stmt


def inbox_counts(db: Session, user: User) -> dict[str, int]:
    return {code: db.scalar(_inbox_from(select(func.count()), code).where(*_inbox_conds(user, code))) or 0 for code, _n in INBOX_VIEWS}


def _without_my_name(body: str, called: list[tuple[int, str]], me: int) -> str:
    """받은 함 줄의 글: 맨 앞에서 나를 부른 "@내 이름"은 뺀다 (모든 줄이 내 이름으로 시작해 정작 할 말이 잘린다). 부르기만 한 글은 그대로."""
    parts = split_mentions(body.lstrip(), called, me)
    while parts and (parts[0][1] == "me" or not parts[0][0].strip()):
        parts = parts[1:]
    return " ".join("".join(p for p, _k in parts).split()).lstrip(",.:; ") or " ".join(body.split())


def inbox(db: Session, user: User, view: str, limit: int, offset: int = 0) -> list[Row]:
    """받은 함의 줄 (최근 글이 위). 질의 수는 줄 수와 무관하다."""
    later, other = (TeamChatMessage.__table__.alias(n) for n in ("later", "other"))
    reach = select(func.count(later.c.id)).where(later.c.chat_id == TeamChatMessage.chat_id, later.c.created_at >= TeamChatMessage.created_at).correlate(TeamChatMessage).scalar_subquery()
    if view == "me":
        new = TeamChatMention.read_at.is_(None)
    else:
        seen = select(TeamChatRead.last_message_id).where(TeamChatRead.chat_id == TeamChat.id, TeamChatRead.user_id == user.id).correlate(TeamChat).scalar_subquery()
        new = exists().where(other.c.chat_id == TeamChat.id, other.c.author_id.is_distinct_from(user.id), other.c.id > func.coalesce(seen, 0)).correlate(TeamChat)
    stmt = _inbox_from(select(TeamChatMessage, TeamChat.target_type, TeamChat.target_id, new, reach), view).where(*_inbox_conds(user, view))
    found = db.execute(stmt.options(selectinload(TeamChatMessage.author)).order_by(TeamChatMessage.created_at.desc(), TeamChatMessage.id.desc()).limit(limit).offset(offset)).all()
    names: dict[tuple[str, int], str] = {}
    for code in TARGETS:
        if ids := {t for _m, c, t, _new, _r in found if c == code}:
            model = ontology.TYPES[code].model
            names |= {(code, i): n for i, n in db.execute(select(model.id, model.name).where(model.id.in_(ids)).execution_options(**candidates.WITH))}
    today, out, called = date.today(), [], _called(db, [m.id for m, *_rest in found])
    for m, code, target_id, is_new, n in found:
        at, name = m.created_at, who_name(m.author)
        more = f"?chat_n={min(SHOWN_MAX, n)}" if n > SHOWN else ""  # 오래된 글: 그 글까지 보이게 펼친다
        out.append(Row(names.get((code, target_id)) or "(이름 없음)", ontology.label(code), name[:1], "나" if m.author_id == user.id else name,
                       _without_my_name(m.body, called.get(m.id, []), user.id)[:INBOX_CUT], f"{at:%H:%M}" if at.date() == today else ui.short_date(at, today), at,
                       f"{ontology.detail_url(code, target_id)}{more}#chat-m-{m.id}", bool(is_new), m.follow_up_id is not None or m.activity_id is not None))
    return out


# ---- 업무로 바꾸기 ----

_DATE = re.compile(r"(?:(\d{4})년\s*)?(?<!\d)(\d{1,2})월\s*(\d{1,2})일")
_SENTENCE_END = re.compile(r"[.!?。](?=\s|$)|\n")


def due_in(body: str, day: date) -> date | None:
    """글에 "1월 5일"처럼 적힌 첫 날짜. 연도가 없고 글을 쓴 날(`day`)보다 앞이면 다음 해로 본다."""
    for m in _DATE.finditer(body):
        try:
            found = date(int(m[1] or day.year), int(m[2]), int(m[3]))
            return found.replace(year=found.year + 1) if m[1] is None and found < day else found
        except ValueError:
            continue
    return None


def first_sentence(body: str, called: list[tuple[int, str]]) -> str:
    """할 일 칸에 미리 채울 첫 문장 (부른 이름은 뺀다). 문장이 끝나는 점은 뗀다."""
    text = "".join(p for p, k in split_mentions(body, called, 0) if not k)
    for part in _SENTENCE_END.split(text):
        if part := " ".join(part.split()).strip(" ,"):
            return part[:TASK_CUT]
    return ""


def message(db: Session, user: User, message_id) -> TeamChatMessage | None:
    """내 팀 대화의 글 (쓴 사람과 상관없이). 다른 팀 글이면 None."""
    if message_id is None:
        return None
    return db.scalar(select(TeamChatMessage).where(TeamChatMessage.id == message_id, visibility.chat_visible(TeamChatMessage, visibility.chat_viewer_of(user))))


def task_form(m: TeamChatMessage, called: list[tuple[int, str]], owners: list[tuple[int, str]], user: User) -> TaskForm:
    """미리 채운 폼: 할 일 = 첫 문장, 담당 = 불린 사람, 없으면 글쓴이 (팀을 떠났으면 나), 기한 = 글에 적힌 날짜. AI 는 쓰지 않는다."""
    ids = {i for i, _n in owners}
    owner = next((i for i in [*(i for i, _n in called), m.author_id, user.id] if i in ids), None)
    due = due_in(m.body, m.created_at.date())
    return TaskForm(m.id, first_sentence(m.body, called), owner, due.isoformat() if due else "", owners)


def open_task_form(db: Session, user: User, message_id: int) -> TaskForm | None:
    m = message(db, user, message_id)
    return None if m is None or m.follow_up_id is not None else task_form(m, _called(db, [m.id]).get(m.id, []), teammates(db, user.team_id), user)


def make_task(db: Session, user: User, message_id: int, task: str, owner_id: int | None, due: str) -> tuple[str, int]:
    """글로 후속 조치를 만들고 대상 (유형, 번호)를 돌려준다. 대화마다 하나인 활동 기록이 없으면(처음이거나 지워졌으면) 함께 만든다."""
    task = " ".join((task or "").split())
    if not task:
        raise ChatProblem(NO_TASK)
    if len(task) > MAX_TASK:
        raise ChatProblem(LONG_TASK)
    try:
        day = date.fromisoformat(due.strip()) if (due or "").strip() else None
    except ValueError:
        raise ChatProblem(BAD_DUE)
    _lock(db, user)
    m = message(db, user, message_id)
    if m is None:
        raise LookupError(message_id)
    if m.follow_up_id is not None:
        raise ChatProblem(MADE_ALREADY, 409)
    owner = db.scalar(select(User).where(User.id == owner_id, User.team_id == user.team_id, User.is_active.is_(True))) if owner_id is not None else None
    if owner is None:
        raise ChatProblem(BAD_OWNER)
    chat = db.get(TeamChat, m.chat_id)
    work = db.get(Activity, chat.activity_id) if chat.activity_id is not None else None
    if work is None:
        target = db.get(ontology.TYPES[chat.target_type].model, chat.target_id)
        work = Activity(kind=ontology.ACTIVITY_KIND_OTHER, date=date.today(), title=WORK_TITLE, raw_text=WORK_TEXT, summary_md="", created_by_id=user.id,
                        origin_type=ontology.ORIGIN_MANUAL, team_id=chat.team_id, from_team_chat=True)
        db.add(work)
        getattr(work, _LINK[chat.target_type]).append(target)
        db.flush()
        chat.activity_id = work.id
    last = db.scalar(select(func.max(FollowUp.position)).where(FollowUp.activity_id == work.id))
    f = FollowUp(activity_id=work.id, position=0 if last is None else last + 1, task=task, owner=who_name(owner), owner_user_id=owner.id, due=day)
    db.add(f)
    db.flush()
    m.follow_up_id = f.id
    db.flush()
    return chat.target_type, chat.target_id


_LINK = {"opportunity": "opportunities", "customer": "customers", "solution": "solutions"}  # 대상 유형 -> Activity 관계


def link_record(db: Session, user: User, message_id: int | None, activity: Activity) -> None:
    """활동 기록 쓰기 화면에서 저장까지 했으면 그 글에 잇는다. 이미 다른 기록을 남긴 글은 그대로 둔다. 스스로 커밋한다."""
    m = message(db, user, message_id)
    if m is None or activity.id is None:
        return
    db.execute(update(TeamChatMessage).where(TeamChatMessage.id == m.id, TeamChatMessage.activity_id.is_(None)).values(activity_id=activity.id)
               .execution_options(synchronize_session=False))
    db.commit()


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
