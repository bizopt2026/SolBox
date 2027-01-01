"""받은 메모 → 회의록 (사용자 결정 2026-12-31 "메모함에 들어오는건 전사록이야. 그래서 기록을 하면, AI를 사용하여 회의록으로 보관해줘.").

흐름: `기록` → 메모마다 작업 하나(`memo_minutes`, `Memo.record_job_id`) → 끝나면 서버가 활동 기록을 저장(창을 닫아도 된다, `save_minutes`) → "확인 전"
→ 기록한 사람이 읽고 `확인함`(`confirm`). 짧은 메모(`MIN_AI_CHARS` 글자 미만)는 AI 없이 내용 그대로, `원문만 보관`은 AI에 보내지 않고 저장한다.

지키는 것:
- 전사록 원문은 **기록한 사람만** 본다 (사용자 결정 2026-12-31, 관리자도 못 본다). `activities.raw_text` 에 넣지 않고 `activity_transcripts` 에 따로 두며,
  읽는 곳은 `transcript_for` 하나다. 그래서 검색·내보내기·지식 사본·글 이력·AI 재료에는 처음부터 원문이 없다. 이 표에 줄이 있는 기록만 해당한다.
- 확인 전에는 다른 곳으로 번지지 않는다: 후속 조치·고객 니즈·새 고객·새 담당자는 `확인함`에서 고른 것만 만들고, 지식 사본과 AI 재료에도 넣지 않는다 (`for_ai`).
- 메모 하나에 기록 하나: 저장은 `record_job_id` 가 그 작업 번호이고 `activity_id` 가 비었을 때만 된다 (조건부 UPDATE).
여기 함수 중 `press`·`save_minutes`·`confirm`·`skip`·`unskip` 은 스스로 커밋한다 (잠금 안에서 읽고 쓰기를 끝내려고)."""
from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import or_, select, update
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from app import activity_rows, memo_batch, ontology, thingz, visibility
from app.ai.runner import ClaudeError
from app.ai.tasks import ActivityDraft, draft_summary_md, match_mentions, normalize_name
from app.guards import is_busy_error, lock_failure
from app.models import AIJob, Activity, ActivityTranscript, Customer, CustomerNeed, FollowUp, Memo, Partner, Project, User

log = logging.getLogger(__name__)

KIND = "memo_minutes"  # AI 작업 종류
MIN_AI_CHARS = 100  # 내용 + 체크리스트에서 빈칸을 뺀 글자가 이보다 적으면 AI 를 쓰지 않고 그대로 저장한다 (제목은 세지 않는다)
UNCERTAIN = "(받아쓰기 확인 필요)"  # AI가 확실하지 않은 문장 끝에 붙이는 표시 (activity_transcript_rules.md)
SAVE_FAILED = "회의록을 저장하지 못했어요. 다시 시도해 주세요."

# 메모 한 줄의 상태
TODO, BUSY, FAILED, SKIPPED, REVIEW, KEPT, SHORT, RECORDED = "todo", "busy", "failed", "skipped", "review", "kept", "short", "recorded"


# ---- 메모 읽기 ----

def body_chars(memo: Memo) -> int:
    """내용과 체크리스트에서 빈칸을 뺀 글자 수."""
    text = (memo.notes or "") + "".join(str(c.get("title") or "") for c in (memo.checklist or []))
    return len(re.sub(r"\s", "", text))


def needs_ai(memo: Memo) -> bool:
    return body_chars(memo) >= MIN_AI_CHARS


_TITLE_HEAD = re.compile(r"^(?:\d{4}-\d{2}-\d{2})?\s*")
_CLOCK = re.compile(r"^\d{1,2}:\d{2}$")


def shown_title(memo: Memo) -> str:
    """화면에 보일 제목: 회의 녹음 메모의 `[회의]` 와 맨 앞 날짜를 뗀다 (날짜 칸과 같은 값). 시각만 남거나 비면 "회의 녹음 10:58". 저장 값은 그대로다."""
    return clean_title(memo.title)


def record_title(activity: Activity) -> str:
    """활동 기록 화면에 보일 제목: "원문만" 기록은 메모 제목을 그대로 저장하므로 화면에서만 `[회의]` 와 앞 날짜를 뗀다."""
    return clean_title(activity.title) if activity.review_state == ontology.REVIEW_KEPT else (activity.title or "(제목 없음)")


def clean_title(title: str | None) -> str:
    title = (title or "").strip()
    if not title.startswith(thingz.MEETING_PREFIX):
        return title or "(제목 없음)"
    rest = _TITLE_HEAD.sub("", title[len(thingz.MEETING_PREFIX):].strip(), count=1).strip()
    if not rest or _CLOCK.match(rest):
        return f"회의 녹음 {rest}".strip()
    return rest


def default_kind(memo: Memo) -> str:
    """종류의 처음 값: 전사록은 회의, 짧은 메모만 낱말로 짐작한다."""
    return ontology.ACTIVITY_KIND_DEFAULT if needs_ai(memo) else memo_batch.guess_kind(memo)


def visible_memos(user: User):
    """그 사람의 메모 중 화면에 보일 것: 띵즈에서 지웠어도 정리 중·실패·확인 전이거나 활동 기록을 지워 돌아온 것이면 보인다 (누른 것의 결과와 원문을 잃지 않게)."""
    waiting = select(Activity.id).where(Activity.id == Memo.activity_id, Activity.review_state == ontology.REVIEW_PENDING).exists()
    return select(Memo).where(Memo.owner_id == user.id, or_(Memo.removed.is_(False), Memo.returned_at.is_not(None), Memo.record_job_id.is_not(None), waiting))


def jobs_of(db: Session, memos) -> dict[int, AIJob]:
    ids = {m.record_job_id for m in memos if m.record_job_id is not None and m.activity_id is None}
    return {j.id: j for j in db.scalars(select(AIJob).where(AIJob.id.in_(ids)))} if ids else {}


def state_of(memo: Memo, job: AIJob | None, activity: Activity | None = None) -> str:
    if memo.activity_id is not None:
        review = activity.review_state if activity is not None else ""
        if review == ontology.REVIEW_PENDING:
            return REVIEW
        if review == ontology.REVIEW_KEPT:
            return KEPT
        plain = activity is not None and not review and not (activity.summary_md or "").strip()
        return SHORT if plain and not needs_ai(memo) else RECORDED
    if memo.record_job_id is not None:
        return BUSY if job is not None and job.status in ontology.JOB_ACTIVE else FAILED
    return SKIPPED if memo.skipped_at is not None else TODO


def failure_text(job: AIJob | None) -> str:
    kind = job.shown_error_kind if job is not None else "unknown"
    return ontology.ERROR_KINDS.get(kind, ontology.ERROR_KINDS["unknown"])


# ---- 원문 ----

def transcript_for(db: Session, user: User | None, activity: Activity) -> str | None:
    """이 기록의 전사록 원문. **기록한 사람에게만** 준다 (관리자·"다른 팀 기록 보기"도 None). 원문을 읽는 단 한 곳."""
    if user is None or activity.id is None:
        return None
    return db.scalar(select(ActivityTranscript.text).where(ActivityTranscript.activity_id == activity.id, ActivityTranscript.owner_id == user.id))


def has_transcript(db: Session, activity: Activity) -> bool:
    """원문을 따로 둔 기록인가 (글은 읽지 않는다: 누구나 물어도 된다)."""
    return db.scalar(select(ActivityTranscript.activity_id).where(ActivityTranscript.activity_id == activity.id)) is not None


def for_ai(activity: Activity) -> bool:
    """AI가 읽어도 되는 기록인가: 확인 전 회의록과 "원문만" 기록은 지식 사본·분석·보고 문구·대화·리서치 재료에서 뺀다."""
    return activity.review_state not in ontology.REVIEW_NOT_FOR_AI


# ---- 기록 누르기 ----

@dataclass
class Pressed:
    saved: list[Activity] = field(default_factory=list)  # 바로 저장한 기록 (짧은 메모, 원문만)
    queued: int = 0  # AI 정리에 건 메모
    off: int = 0  # AI가 꺼져 있어 기록하지 못한 긴 메모
    unlinked: int = 0  # 적은 고객 이름이 등록된 고객이 아니라 잇지 않은 수 (바로 저장한 것만. AI 정리는 확인할 때 고른다)
    again: int = 0  # 이미 정리 중이거나 기록한 메모
    unseen: int = 0  # 짧은 메모로 보이지 않았던 짧은 메모: 내용 그대로 팀이 보므로 저장하지 않고 다시 보여 준다


def _lock(db: Session, user: User) -> None:
    """쓰기 잠금을 먼저 잡는다: 이 뒤로 읽는 메모의 상태는 커밋할 때까지 다른 창·작업자가 바꾸지 못한다."""
    db.commit()
    try:
        db.execute(update(Memo).where(Memo.owner_id == user.id).values(id=Memo.id).execution_options(synchronize_session=False))
    except OperationalError as e:
        db.rollback()
        raise lock_failure(e) from None


def _own(db: Session, user: User, ids) -> list[Memo]:
    """그 사람의 메모를 준 순서대로, 지금 값으로 다시 읽어서."""
    from app.idparse import parse_id

    wanted = [n for n in dict.fromkeys(parse_id(i) for i in ids) if n is not None][:memo_batch.MAX_BATCH]
    found = {m.id: m for m in db.scalars(visible_memos(user).where(Memo.id.in_(wanted)).execution_options(populate_existing=True))} if wanted else {}
    return [found[i] for i in wanted if i in found]


def _customer(db: Session, index: activity_rows.LinkIndex, name: str) -> Customer | None:
    cid = index.customer_id(name) if (name or "").strip() else None
    return db.get(Customer, cid) if cid is not None else None


def _forget_text(db: Session, job_id: int | None, memo_id: int) -> None:
    """끝난(다시 쓰지 않을) 작업의 입력에서 전사록을 비운다: 작업 기록에는 메모 번호만 남는다."""
    if job_id is not None:
        db.execute(update(AIJob).where(AIJob.id == job_id, AIJob.kind == KIND).values(input={"memo_id": memo_id}))


def press(db: Session, user: User, ids, values: dict[int, dict[str, str]], *, ai_off: bool, keep_only: bool = False) -> Pressed:
    """`기록`: 짧은 메모는 바로 저장하고 나머지는 AI 정리에 건다. `keep_only` 는 `원문만 보관`(AI에 보내지 않고 원문은 본인만 본다).
    이미 정리 중이거나 기록한 메모는 건너뛴다 (두 번 눌러도, 창 두 개에서 눌러도 한 건). `values` = {메모 번호: {"customer","kind","date","saw"}}.
    `saw` 는 누른 화면이 그 줄을 어떻게 보였는지("long"·"short"). 짧은 메모는 내용 그대로 팀이 보므로, 짧은 메모로 보고 누른 것만 저장한다: 긴 메모로 보였거나(그사이 짧아졌다)
    값이 없으면(옛 화면) 저장하지 않고 센다 (`unseen`). 긴 메모와 `keep_only` 는 원문을 본인만 보므로 묻지 않는다."""
    out = Pressed()
    _lock(db, user)
    memos = _own(db, user, ids)
    jobs = jobs_of(db, memos)
    index = activity_rows.load_index(db) if memos else None
    for memo in memos:
        if memo.activity_id is not None or state_of(memo, jobs.get(memo.record_job_id)) == BUSY:
            out.again += 1
            continue
        got = values.get(memo.id, {})
        if not keep_only and not needs_ai(memo) and got.get("saw") != SHORT:
            out.unseen += 1
            continue
        kind = got.get("kind") if got.get("kind") in ontology.ACTIVITY_KINDS else default_kind(memo)
        day = memo_batch.parse_day(got.get("date", "")) or memo_batch.guess_day(memo)
        name = (got.get("customer") or "").strip()[:200]
        old_job = memo.record_job_id
        if keep_only or not needs_ai(memo):
            customer = _customer(db, index, name)
            out.unlinked += bool(name and customer is None)
            out.saved.append(_save_plain(db, user, memo, kind, day, customer, private=keep_only))
            memo.record_job_id, memo.skipped_at = None, None
        elif ai_off:
            out.off += 1
            continue
        else:
            job = AIJob(kind=KIND, requester_id=user.id, status=ontology.JOB_PENDING, input={
                "memo_id": memo.id, "raw_text": thingz.memo_text(memo), "transcript": True, "day": day.isoformat(), "kind": kind, "customer": name})
            db.add(job)
            db.flush()
            memo.record_job_id, memo.skipped_at = job.id, None
            out.queued += 1
        _forget_text(db, old_job, memo.id)
    db.commit()
    return out


def _save_plain(db: Session, user: User, memo: Memo, kind: str, day: date, customer: Customer | None, private: bool) -> Activity:
    """AI 없이 저장: 짧은 메모는 내용을 원문 칸에(팀이 함께 본다), "원문만"은 원문을 본인만 보게 따로 둔다."""
    from app.records import auto_link_contacts, first_line, spread_contacts

    text = thingz.memo_text(memo)
    a = Activity(kind=kind, date=day, title=first_line(memo.title or text), raw_text="" if private else text, summary_md="", created_by_id=user.id,
                 origin_type=ontology.ORIGIN_MANUAL, review_state=ontology.REVIEW_KEPT if private else "")
    db.add(a)
    if customer is not None:
        a.customers.append(customer)
    if private:
        db.flush()
        db.add(ActivityTranscript(activity_id=a.id, owner_id=user.id, text=text))
    else:
        auto_link_contacts(db, a)
        spread_contacts(a)
        db.flush()
    memo.activity_id = a.id
    return a


# ---- 작업이 끝난 뒤 저장 ----

def still_wanted(db: Session, memo_id, job_id) -> Memo | None:
    """이 작업이 아직 그 메모의 정리인가 (그 사이 기록했거나, 다시 눌러 새 작업이 생겼거나, 메모가 사라졌으면 None)."""
    memo = db.get(Memo, memo_id) if isinstance(memo_id, int) else None
    return memo if memo is not None and memo.activity_id is None and memo.record_job_id == job_id else None


def save_minutes(db: Session, job_input: dict, draft: ActivityDraft) -> int | None:
    """AI 정리안을 활동 기록으로 저장하고 메모를 잇는다. 그 사이 다른 길로 기록됐으면 아무것도 만들지 않고 None.
    오류 글에 전사록이 섞이지 않게(SQL 오류는 넣던 값을 그대로 싣는다) 저장 오류는 정해진 글로 바꿔 올린다."""
    for attempt in range(1, 6):
        try:
            return _save_minutes(db, job_input, draft)
        except SQLAlchemyError as e:
            db.rollback()
            busy = is_busy_error(e)
            log.warning("회의록 저장 실패 (%s번째, %s)", attempt, "쓰기 잠금" if busy else type(e).__name__)
            if not busy or attempt == 5:
                raise ClaudeError("unknown", SAVE_FAILED) from None
            time.sleep(0.5)
    return None


def _save_minutes(db: Session, job_input: dict, draft: ActivityDraft) -> int | None:
    from app.contacts import attendee_list
    from app.records import auto_link_contacts

    memo_id, job_id = job_input.get("memo_id"), job_input.get("_job_id")
    db.rollback()
    claimed = db.execute(update(Memo).where(Memo.id == memo_id, Memo.record_job_id == job_id, Memo.activity_id.is_(None))
                         .values(record_job_id=None, skipped_at=None).execution_options(synchronize_session=False))
    if claimed.rowcount != 1:
        db.rollback()
        return None
    memo = db.get(Memo, memo_id, populate_existing=True)
    user = db.get(User, memo.owner_id)
    text = str(job_input.get("raw_text") or "")
    kind = job_input.get("kind")
    title = draft.title.strip()
    a = Activity(
        kind=kind if kind in ontology.ACTIVITY_KINDS else ontology.ACTIVITY_KIND_DEFAULT, date=memo_batch.parse_day(str(job_input.get("day") or "")) or date.today(),
        title=title if title and title != "제목 없음" else shown_title(memo), raw_text="", summary_md=draft_summary_md(draft),
        created_by_id=user.id, origin_type=ontology.ORIGIN_MANUAL, review_state=ontology.REVIEW_PENDING,
    )
    db.add(a)
    found = match_mentions(db, draft.mentions)
    typed = str(job_input.get("customer") or "").strip()
    customer = _customer(db, activity_rows.load_index(db), typed)
    # 줄에서 고른 고객이 AI가 찾은 고객보다 먼저다. 적은 이름이 등록되지 않았으면 확인할 때 고를 후보로 둔다
    a.customers = [customer] if customer is not None else ([] if typed else [db.get(Customer, i) for i in found["customers"]["matched"]])
    a.partners = [db.get(Partner, i) for i in found["partners"]["matched"]]
    a.solutions = [db.get(ontology.model_for("solution"), i) for i in found["solutions"]["matched"]]
    seen = visibility.visible_ids(db, Project, found["projects"]["matched"], visibility.viewer_of(user))  # 기록한 사람이 볼 수 있는 프로젝트만
    a.projects = [db.get(Project, i) for i in found["projects"]["matched"] if i in seen]
    names = {rel: [*found[rel]["new"], *(x["name"] for x in found[rel]["ambiguous"])] for rel in ("customers", "partners")}
    if typed and customer is None:
        names["customers"] = [typed, *(n for n in names["customers"] if n != typed)]
    elif customer is not None:
        names["customers"] = []
    if customer is None:  # 니즈에만 나온 고객 이름도 확인할 때 고를 수 있게 (고객을 이어야 니즈를 저장한다)
        index = activity_rows.load_index(db)
        for n in (s.customer.strip() for s in draft.demand_signals if s.content.strip()):
            if n and index.customer_id(n) is None and _key(n) not in {_key(x) for x in names["customers"]}:
                names["customers"].append(n)
    a.review_draft = {"draft": draft.model_dump(), "names": names}
    auto_link_contacts(db, a, attendee_list(draft.attendees), text=f"{text}\n{a.summary_md}")
    db.flush()
    db.add(ActivityTranscript(activity_id=a.id, owner_id=user.id, text=text))
    memo.activity_id = a.id
    _forget_text(db, job_id, memo.id)
    db.commit()
    return a.id


# ---- 기록 안 함 ----

def skip(db: Session, user: User, ids) -> list[int]:
    """`기록 안 함`: 남길 메모·실패한 메모만 옮긴다 (정리 중이거나 기록한 메모는 그대로). 옮긴 번호. 띵즈로는 아무것도 보내지 않는다."""
    _lock(db, user)
    memos = _own(db, user, ids)
    jobs = jobs_of(db, memos)
    moved = []
    for memo in memos:
        if memo.activity_id is None and state_of(memo, jobs.get(memo.record_job_id)) in (TODO, FAILED):
            _forget_text(db, memo.record_job_id, memo.id)
            memo.skipped_at, memo.record_job_id = datetime.now(), None
            if memo.removed:
                memo.returned_at = memo.skipped_at  # 띵즈에서 지운 메모도 '기록 안 함'에 남아 되돌릴 수 있게
            moved.append(memo.id)
    db.commit()
    return moved


def bring_back(db: Session, activity: Activity) -> None:
    """활동 기록을 지우기 전에: 이어진 메모를 받은 메모로 돌려보낸다. 원문은 기록과 함께 지워지니, 띵즈에서 할 일을 지웠어도 메모는 보여야 한다. 저장은 부르는 쪽이."""
    for memo in db.scalars(select(Memo).where(Memo.activity_id == activity.id)):
        memo.activity_id, memo.record_job_id, memo.returned_at = None, None, datetime.now()


def unskip(db: Session, user: User, ids) -> int:
    _lock(db, user)
    back = [m for m in _own(db, user, ids) if m.skipped_at is not None and m.activity_id is None]
    for memo in back:
        memo.skipped_at = None
    db.commit()
    return len(back)


# ---- 확인 ----

def can_review(user: User | None, activity: Activity) -> bool:
    """`확인함`을 누를 수 있는 사람: 기록한 본인만 (관리자도 안 된다: 원문과 견줄 수 있는 사람이 확인한다)."""
    return user is not None and activity.review_state == ontology.REVIEW_PENDING and activity.created_by_id == user.id


def draft_of(activity: Activity) -> ActivityDraft:
    raw = (activity.review_draft or {}).get("draft")
    return ActivityDraft.model_validate(raw) if isinstance(raw, dict) else ActivityDraft()


def new_names(activity: Activity) -> list[dict]:
    """확인할 때 고를 새 이름: [{"field": 폼 칸, "rel", "name", "label"}]."""
    names = (activity.review_draft or {}).get("names") or {}
    return [{"field": f"name_{rel}_{i}", "rel": rel, "name": n, "label": ontology.label(code)}
            for rel, code in (("customers", "customer"), ("partners", "partner")) for i, n in enumerate(names.get(rel) or [])]


def _people(db: Session, activity: Activity, draft: ActivityDraft) -> list[dict]:
    """담당자로 더할 수 있는 새 참석자 (이어진 회사가 하나뿐일 때만)."""
    from app import contacts as ct
    from app.records import contact_scope

    companies = [*activity.customers, *activity.partners]
    if len(companies) != 1:
        return []
    rows = ct.match_attendees(contact_scope(activity), ct.attendee_list(draft.attendees), ct.staff_names(db))
    return [{"value": f"{r['name']}|{r['title']}", "label": " · ".join(x for x in (r["name"], r["title"]) if x), "company": companies[0].name}
            for r in rows if r["status"] == "new"]


def _key(name: str) -> str:
    return normalize_name(name or "", True)


def _need_rows(db: Session, activity: Activity, draft: ActivityDraft, picked: dict | None = None) -> list[dict]:
    """AI 가 찾은 니즈와 이을 고객: [{"i", "need", "customer"(이어질 고객 또는 None), "field"(그 고객을 고르는 폼 칸)}].
    확인할 때 고르는 이름이면 고른 고객(`picked`: 폼 칸 → 고객), 등록된 이름이면 그 고객, 아니면 기록에 이어진 하나뿐인 고객. 없으면 저장하지 않는다."""
    index, picked = activity_rows.load_index(db), picked or {}
    fields = {_key(n["name"]): n["field"] for n in new_names(activity) if n["rel"] == "customers"}
    only = activity.customers[0] if len(activity.customers) == 1 else None
    out = []
    for i, s in enumerate(draft.demand_signals):
        if not s.content.strip():
            continue
        name = s.customer.strip()
        field = fields.get(_key(name)) if name else (next(iter(fields.values())) if only is None and len(fields) == 1 else None)
        found = index.customer_id(name) if name else None
        customer = picked.get(field) or (db.get(Customer, found) if found is not None else None if field else only)
        out.append({"i": i, "need": s, "customer": customer, "field": field})
    return out


def _owner_name(db: Session, index, owner: str) -> str:
    """할 일 담당이 솔박스 사용자면 로그인 이름 대신 사람 이름."""
    owner = owner.strip()
    user = db.get(User, uid) if owner and (uid := index.user_id(owner)) is not None else db.scalar(select(User).where(User.username == owner, User.is_active.is_(True))) if owner else None
    return (user.name or user.username).strip() if user is not None else owner


def review_view(db: Session, user: User, activity: Activity) -> dict:
    """`activities/_review.html` 의 재료. 원문은 본인에게만 (`transcript_for`)."""
    mine = can_review(user, activity)
    if not mine:
        return {"mine": False}
    draft = draft_of(activity)
    names, index = new_names(activity), activity_rows.load_index(db)
    return {
        "mine": True, "names": names, "people": _people(db, activity, draft), "transcript": transcript_for(db, user, activity),
        "follow_ups": [(i, f, _owner_name(db, index, f.owner)) for i, f in enumerate(draft.follow_ups) if f.task.strip()],
        "needs": _need_rows(db, activity, draft),
        "existing": {rel: db.execute(select(m.id, m.name).order_by(m.name, m.id).limit(memo_batch.CUSTOMER_LIST_MAX)).all()
                     for rel, m in (("customers", Customer), ("partners", Partner)) if any(n["rel"] == rel for n in names)},
    }


def confirm(db: Session, user: User, activity: Activity, form) -> tuple[int, int] | None:
    """`확인함`: 고른 할 일·니즈·새 이름을 저장하고 "확인 전"을 뗀다. (저장한 할 일 수, 니즈 수). 이미 확인한 기록이면 아무것도 하지 않고 None.
    지식 사본과 영업기회 분석은 호출자가 이어서 한다."""
    from app import solution_fields as sfields
    from app.idparse import parse_id
    from app.records import NEW_TYPES, get_or_create, link_contacts, spread_contacts

    draft, names = draft_of(activity), new_names(activity)
    try:  # 두 창에서 함께 눌러도 한 번만: 먼저 "확인 전"을 차지한 쪽만 저장한다 (고친 시각은 그대로 두어 고침 표시 검사와 부딪치지 않게)
        claimed = db.execute(update(Activity).where(Activity.id == activity.id, Activity.review_state == ontology.REVIEW_PENDING)
                             .values(review_state=ontology.REVIEW_DONE, updated_at=Activity.updated_at).execution_options(synchronize_session=False))
    except OperationalError as e:
        db.rollback()
        raise lock_failure(e) from None
    if claimed.rowcount != 1:
        db.rollback()
        return None
    chosen: dict[str, object] = {}
    for n in names:
        choice, model, current = str(form.get(n["field"]) or ""), NEW_TYPES[n["rel"]], getattr(activity, n["rel"])
        picked = get_or_create(db, model, n["name"], user)[0] if choice == "new" else db.get(model, i) if (i := parse_id(choice)) is not None else None
        chosen[n["field"]] = picked
        if picked is not None and picked not in current:
            current.append(picked)
    index = activity_rows.load_index(db)  # 방금 등록한 고객도 포함
    ticked = {k: {n for x in form.getlist(k) if (n := parse_id(x)) is not None} for k in ("fu", "need")}
    todos = [f for i, f in enumerate(draft.follow_ups) if i in ticked["fu"] and f.task.strip()]
    db.flush()
    needs = [r for r in _need_rows(db, activity, draft, chosen) if r["i"] in ticked["need"] and r["customer"] is not None]  # 이을 고객이 없는 니즈는 저장하지 않는다
    start = len(activity.follow_ups)
    for pos, f in enumerate(todos, start):
        owner = _owner_name(db, index, f.owner)
        activity.follow_ups.append(FollowUp(task=f.task.strip(), owner=owner, owner_user_id=index.user_id(owner), due=memo_batch.parse_day(f.due), position=pos))
    start = len(activity.needs)
    for pos, r in enumerate(needs, start):
        s = r["need"]
        activity.needs.append(CustomerNeed(customer_id=r["customer"].id, customer_name=r["customer"].name, content=s.content.strip(), position=pos,
                                           field_id=sfields.suggest_id(db, s.field), created_by_id=user.id))
    people = [p for p in (str(x) for x in form.getlist("new_people")) if p in {q["value"] for q in _people(db, activity, draft)}]
    if people:
        link_contacts(db, user, activity, [str(p.id) for p in activity.contacts], people)
    spread_contacts(activity)
    mark_reviewed(activity)
    db.commit()
    return len(todos), len(needs)


def rows_locked(user: User | None, activity: Activity | None) -> bool:
    """확인 전에는 기록한 본인만 후속 조치·고객 니즈를 더할 수 있다: 남이 고쳐 저장해도 그 두 가지는 그대로다."""
    return activity is not None and activity.review_state == ontology.REVIEW_PENDING and not can_review(user, activity)


def mark_reviewed(activity: Activity) -> None:
    activity.review_state, activity.review_draft, activity.reviewed_at = ontology.REVIEW_DONE, None, datetime.now()
