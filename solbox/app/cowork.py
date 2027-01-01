"""AI 동료 칸 (AI 코워크 ②) 의 규칙 한 곳: 대상 해석, AI가 읽는 맥락, 작업 시작, 제안 정리·반영, 대상 삭제 때 대화 지우기.

대화는 팀 전체 공개다. AI 결과는 초안이고 제안은 사람이 [반영]해야 기록이 바뀐다."""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime
from urllib.parse import quote

from sqlalchemy import delete, event, func, select, update
from sqlalchemy.orm import Session, object_session

from app.idparse import parse_id
from app import bids, candidates, cowork_items, ontology, workspaces
from app.models import BM, AIJob, AIMessage, AIThread, BidNotice, BidNoticeMark, Customer, CustomerNeed, Initiative, Opportunity, Partner, ResearchReport, Solution, SolutionField, Strategy, User

MAX_MESSAGE = 4000
TITLE_MAX = 40
HISTORY_LIMIT = 20  # 프롬프트에 넣는 최근 메시지 수
FILE_CAP = 12000  # 자료 한 개에서 넣는 글자 수
FILES_CAP = 36000  # 자료 합계
EMPTY_MESSAGE = "메시지를 입력해 주세요."
TOO_LONG = f"메시지는 {MAX_MESSAGE:,}자까지 보낼 수 있어요."
BUSY = "AI가 이 대화에 답하는 중이에요. 답이 끝나면 이어서 물어보세요."
NOT_FOUND_EVIDENCE = "원문에서 근거를 찾지 못했어요"
FROM_CHAT_EVIDENCE = "대화에서 나온 말"

SUGGESTION_LABELS = {"status": "상태", "due": "기한", "progress": "진행 메모 한 줄", "next_step": "다음 할 일", "memo": "메모 한 줄",
                     "summary": "한 줄 요약", "description": "설명 한 줄", "usage_direction": "활용 방향", "applicable_types": "적용 유형",
                     "tags": "태그", "field": "분야", "stage": "단계", "web": "웹에서 찾아볼 것", "register": ontology.CANDIDATE_ACTION, "star": "별표",
                     "industry": "업종", "target_customers": "대상 고객 유형", "revenue_model": "수익 구조"}
TARGET_LABELS = {("bid_notice", "memo"): "내 메모 한 줄", ("bid_notice", "star"): "내 별표",  # 입찰 공고는 [반영]을 누른 사람 본인의 별표·메모
                 ("solution", "summary"): ontology.prop("solution", "summary"), ("bm", "summary"): ontology.prop("bm", "summary"),
                 ("partner", "description"): f"{ontology.prop('partner', 'description')} 한 줄"}  # 칸 이름은 온톨로지 속성 이름


def suggestion_label(kind: str, code: str = "") -> str:
    """제안 종류의 이름표: 대상마다 다른 이름(`TARGET_LABELS`)이 있으면 그것, 없으면 `SUGGESTION_LABELS`."""
    return TARGET_LABELS.get((code, kind)) or SUGGESTION_LABELS.get(kind, kind)


REPLACE_KINDS = ("summary", "usage_direction", "applicable_types", "field", "stage", "industry", "target_customers", "revenue_model")  # 값을 통째로 바꾸는 종류: 제안에 "지금 값"(before)을 싣는다
TARGET_REPLACE_KINDS = {("customer_need", "status")}  # 대상에 따라 바꾸기인 종류 (과제 상태는 "지금 값"을 싣지 않는다)
REGISTER_KIND = "register"  # 리서치 항목을 리서치 자료로 담기 (값 = 이름, 선택 `summary`). 반영은 routers/cowork 가 research.register_item 으로
REGISTER_SUMMARY_MAX = 300
VALUE_MAX = 300  # 제안 값 글자 수 상한: 바꾸기 종류(`REPLACE_KINDS`)는 넘으면 버리고, 덧붙이는 종류는 자른다


# ---- 대상 정의 한 곳 (AI 대화 넓히기 2026-12-10): 대상을 더할 때는 여기에 한 줄 ----

@dataclass(frozen=True)
class TargetDef:
    code: str
    load: Callable[[Session, int, str], object | None]  # (db, 번호, 항목) → 기록. 없으면 None
    name: Callable[[object], str]
    detail_url: Callable[[object], str]  # 기록의 상세 주소 ("기록으로 돌아가기")
    record_text: Callable[[Session, object, object], str]  # (db, 지식 사본, 기록) → AI가 읽는 기록 글
    kinds: tuple[str, ...]  # 받을 수 있는 제안 종류
    facts: Callable[[object], list[tuple[str, str]]]  # 맥락 카드의 핵심 칸 (이름표, 값). 빈 값은 ""
    # 웹 조사(`cowork_web`) 질의에 싣는 칸: 검색어로 쓸 공개 칸만 고른 목록 (설계 §6.4). 연락처·메모·합의·진행·금액·담당·다음 할 일은 넣지 않는다
    web_facts: Callable[[object], list[tuple[str, str]]] = lambda obj: []


def target_name(obj) -> str:
    return getattr(obj, "title", None) or getattr(obj, "name", "") or ""


def _by_id(model):
    """번호로 읽는 기록. 항목을 붙이면 없는 것으로 본다 (항목은 리서치 보고서처럼 기록 안의 줄이 있는 대상만)."""
    return lambda db, target_id, item="": None if item else db.get(model, target_id)


def _mirror_text(db: Session, mirror, obj) -> str:
    return mirror.render_text(obj)


def _solution_text(db: Session, mirror, obj) -> str:
    """솔루션 기록 글. 리서치에서 등록했고 보고서가 남아 있으면 그 원래 항목을 뒤에 붙인다."""
    from app import research

    text = mirror.render_text(obj)
    if obj.origin_type == ontology.ORIGIN_RESEARCH and obj.origin_id and obj.origin_item:
        report = db.get(ResearchReport, obj.origin_id)
        item = research.item_text(db, report, obj.origin_item) if report is not None else ""
        if item:
            text = f"{text}\n\n## 등록한 리서치 항목\n{item}"
    return text


def _detail(code: str):
    return lambda obj: ontology.TYPES[code].url(obj.id)


def _who(user) -> str:
    return (user.name or user.username) if user is not None else ""


def _day_text(value) -> str:
    return value.isoformat() if value else ""


def _strategy_facts(s: Strategy) -> list[tuple[str, str]]:
    period = " ~ ".join(_day_text(d) for d in (s.period_start, s.period_end)) if (s.period_start or s.period_end) else ""
    return [(ontology.prop("strategy", "status"), ontology.STRATEGY_STATUSES.get(s.status, s.status or "")),
            (ontology.prop("strategy", "period"), period),
            (ontology.prop("strategy", "consensus"), (s.consensus or "").strip()),
            (ontology.prop("strategy", "initiatives"), f"{len(s.initiatives)}개" if s.initiatives else "")]


def _initiative_facts(i: Initiative) -> list[tuple[str, str]]:
    return [(ontology.prop("initiative", "status"), ontology.INITIATIVE_STATUSES.get(i.status, i.status or "")),
            (ontology.prop("initiative", "owner"), _who(i.owner)),
            (ontology.prop("initiative", "due"), _day_text(i.due)),
            (ontology.prop("initiative", "strategy"), i.strategy.title if i.strategy else ""),
            (ontology.prop("initiative", "progress"), (i.progress or "").strip().split("\n")[0])]


def _solution_facts(s: Solution) -> list[tuple[str, str]]:
    return [(ontology.prop("solution", "stage"), ontology.STAGES.get(s.stage, s.stage or "")),
            (ontology.prop("solution", "summary"), (s.summary or "").strip()),
            (ontology.prop("solution", "usage_direction"), (s.usage_direction or "").strip()),
            (ontology.prop("solution", "applicable_types"), (s.applicable_types or "").strip()),
            (ontology.prop("solution", "field"), s.field.name if s.field else ""),
            (ontology.prop("solution", "tags"), ", ".join(t for t in (s.tags or "").split(",") if t.strip()))]


def _partner_facts(p: Partner) -> list[tuple[str, str]]:
    return [(ontology.prop("partner", "description"), (p.description or "").strip()),
            (ontology.prop("partner", "solutions"), ", ".join(candidates.name_with_place(x) for x in p.solutions)),
            (ontology.prop("partner", "contact"), (p.contact or "").strip()),
            (ontology.prop("partner", "memo"), (p.memo or "").strip())]


def _opportunity_facts(o: Opportunity) -> list[tuple[str, str]]:
    from app import money

    step = (o.next_step or "").strip()
    if step and o.next_step_due:
        step = f"{step} ({o.next_step_due.isoformat()})"
    return [(ontology.prop("opportunity", "stage"), ontology.OPPORTUNITY_STAGES.get(o.stage, o.stage or "")),
            (ontology.prop("opportunity", "customer"), o.customer.name if o.customer else ""),
            (ontology.prop("opportunity", "amount"), money.format_amount(o.amount)),
            (ontology.prop("opportunity", "expected_close"), _day_text(o.expected_close)),
            (ontology.prop("opportunity", "owner"), _who(o.owner)),
            (ontology.prop("opportunity", "next_step"), step)]


def _customer_facts(c: Customer) -> list[tuple[str, str]]:
    return [(ontology.prop("customer", "industry"), (c.industry or "").strip()),
            (ontology.prop("customer", "contact"), (c.contact or "").strip().split("\n")[0]),
            (ontology.prop("customer", "memo"), (c.memo or "").strip().split("\n")[0]),
            (ontology.prop("customer", "opportunities"), f"{len(c.opportunities)}개" if c.opportunities else "")]


def _bm_facts(b: BM) -> list[tuple[str, str]]:
    return [(ontology.prop("bm", "kind"), ontology.BM_KINDS.get(b.kind, b.kind or "")),
            (ontology.prop("bm", "summary"), (b.summary or "").strip()),
            (ontology.prop("bm", "target_customers"), (b.target_customers or "").strip()),
            (ontology.prop("bm", "revenue_model"), (b.revenue_model or "").strip()),
            (ontology.prop("bm", "memo"), (b.memo or "").strip().split("\n")[0])]


# ---- 웹 조사 질의에 싣는 칸 (`TargetDef.web_facts`): 이름 말고는 검색에 쓸 공개 칸만 ----

def _solution_web_facts(s: Solution) -> list[tuple[str, str]]:
    return [(ontology.prop("solution", "field"), s.field.name if s.field else ""),
            (ontology.prop("solution", "stage"), ontology.STAGES.get(s.stage, s.stage or "")),
            (ontology.prop("solution", "tags"), ", ".join(t.strip() for t in (s.tags or "").split(",") if t.strip()))]


def _partner_web_facts(p: Partner) -> list[tuple[str, str]]:
    return [(ontology.prop("partner", "description"), (p.description or "").strip()),
            (ontology.prop("partner", "solutions"), ", ".join(candidates.name_with_place(x) for x in p.solutions))]


def _opportunity_web_facts(o: Opportunity) -> list[tuple[str, str]]:
    return [(ontology.prop("opportunity", "customer"), o.customer.name if o.customer else "")]


def _customer_web_facts(c: Customer) -> list[tuple[str, str]]:
    return [(ontology.prop("customer", "industry"), (c.industry or "").strip())]


def _bm_web_facts(b: BM) -> list[tuple[str, str]]:
    return [(ontology.prop("bm", "kind"), ontology.BM_KINDS.get(b.kind, b.kind or ""))]


def _record_target(code: str, model, kinds: tuple[str, ...], facts, web_facts=lambda obj: []) -> TargetDef:
    return TargetDef(code=code, load=_by_id(model), name=target_name, detail_url=_detail(code), record_text=_mirror_text, kinds=kinds, facts=facts,
                     web_facts=web_facts)


# 받을 수 있는 제안 종류: 사업 방향은 기록을 고치는 제안 없음(합의 내용은 사람만 고친다).
# `web`(웹에서 찾아볼 질문)은 기록을 고치지 않는 제안이라 모든 대상에 있고, [반영] 대신 [찾아보기]로 웹 조사를 돌린다.
# 리서치 항목(보고서 안의 한 줄, `cowork_items.ResearchItem`)은 기록이 아니라 고칠 칸이 없고, 자료로 담기(`register`)만 받는다.
# 입찰 공고는 공고 줄을 고치지 않는다: `memo`·`star` 는 [반영]을 누른 사람 본인의 별표·메모(`BidNoticeMark`)에 쓴다 (AI 맥락에는 넣지 않는다).
# 고객 니즈의 `status` 는 사람이 고르는 상태(`needs.STORED_STATUSES`)만 받고, 영업기회에 묶인 동안은 받지 않는다 (보이는 상태가 "영업기회로 만듦").
# `memo` 는 어느 대상이든 메모 끝에 한 줄을 덧붙이고, 나머지 칸은 통째로 바꾼다 (`REPLACE_KINDS`·`TARGET_REPLACE_KINDS`).
WEB_KIND = "web"
TARGETS: dict[str, TargetDef] = {
    "strategy": _record_target("strategy", Strategy, (WEB_KIND,), _strategy_facts),
    "initiative": _record_target("initiative", Initiative, ("status", "due", "progress", WEB_KIND), _initiative_facts),
    "solution": replace(_record_target("solution", Solution, ("summary", "description", "usage_direction", "applicable_types", "tags", "field", "stage", WEB_KIND), _solution_facts, _solution_web_facts), record_text=_solution_text),
    "partner": _record_target("partner", Partner, ("memo", "description", WEB_KIND), _partner_facts, _partner_web_facts),
    "opportunity": _record_target("opportunity", Opportunity, ("next_step", WEB_KIND), _opportunity_facts, _opportunity_web_facts),
    "research_report": TargetDef(code="research_report", load=cowork_items.load_research_item, name=target_name, detail_url=cowork_items.detail_url,
                                 record_text=cowork_items.record_text, kinds=(REGISTER_KIND, WEB_KIND), facts=cowork_items.facts,
                                 web_facts=cowork_items.web_facts),
    "bid_notice": TargetDef(code="bid_notice", load=_by_id(BidNotice), name=target_name, detail_url=_detail("bid_notice"),
                            record_text=cowork_items.bid_record_text, kinds=("memo", "star", WEB_KIND), facts=cowork_items.bid_facts,
                            web_facts=cowork_items.bid_web_facts),
    "customer_need": TargetDef(code="customer_need", load=_by_id(CustomerNeed), name=cowork_items.need_name, detail_url=_detail("customer_need"),
                               record_text=cowork_items.need_record_text, kinds=("status", "memo", "field", WEB_KIND), facts=cowork_items.need_facts,
                               web_facts=cowork_items.need_web_facts),
    "customer": _record_target("customer", Customer, ("memo", "industry", WEB_KIND), _customer_facts, _customer_web_facts),
    "bm": _record_target("bm", BM, ("memo", "summary", "target_customers", "revenue_model", WEB_KIND), _bm_facts, _bm_web_facts),
}
SUGGESTION_KINDS: dict[str, tuple[str, ...]] = {code: t.kinds for code, t in TARGETS.items()}  # 바깥 이름 (프롬프트·시험)


def kinds_of(code: str, target=None) -> tuple[str, ...]:
    """이 대상이 받을 수 있는 제안 종류. 리서치 자료는 발굴 단계가 없어 `stage` 를 받지 않는다."""
    kinds = TARGETS[code].kinds if code in TARGETS else ()
    return tuple(k for k in kinds if k != "stage") if candidates.is_candidate(target) else kinds


def target_code(obj) -> str:
    """대화 대상의 유형 코드 (리서치 항목은 그 보고서의 유형)."""
    return "research_report" if isinstance(obj, cowork_items.ResearchItem) else ontology.type_of(obj)


def get_target(db: Session, code: str, target_id: int, item: str = ""):
    t = TARGETS.get(code)
    return t.load(db, target_id, item or "") if t is not None else None


def target_url(code: str, target_id: int, item: str = "") -> str:
    """대상 기록의 상세 주소. 리서치 항목은 상세 화면이 없어 전용 대화 화면 주소다."""
    if code == "research_report":
        return chat_url(code, target_id, item)
    return ontology.TYPES[code].url(target_id)


def has_rev(target) -> bool:
    """고침 표시가 있는 대상인가: 리서치 항목은 보고서를 고치지 않으므로 없다 (`basis_rev`·`_rev` 를 쓰지 않는다)."""
    return not isinstance(target, cowork_items.ResearchItem)


def basis_rev(target) -> str:
    """AI가 읽은 때의 기록 고침 표시. 리서치 항목은 ""."""
    from app import guards

    return guards.kept_rev(target) if has_rev(target) else ""


def chat_url(code: str, target_id: int, item: str = "", thread: int | str | None = None) -> str:
    """전용 대화 화면: `/ai/{code}/{번호}` (+ `/{항목}`) (+ `?thread=`)."""
    url = f"/ai/{code}/{target_id}" + (f"/{quote(item, safe=':')}" if item else "")
    return url if thread is None else f"{url}?thread={thread}"


def home_url(code: str, target_id: int, item: str = "", thread: int | str | None = None) -> str:
    """대화 POST 뒤 돌아갈 곳: 공간(사업 방향·과제)은 상세 화면의 대화 칸, 그 밖은 전용 대화 화면."""
    if code in ontology.COWORK_SPACES:
        base = target_url(code, target_id, item)
        return f"{base}?thread={thread}#cowork" if thread is not None else f"{base}#cowork"
    return chat_url(code, target_id, item, thread)


def thread_home(thread: AIThread) -> str:
    return home_url(thread.target_type, thread.target_id, thread.target_item or "", thread.id)


def threads_for(db: Session, code: str, target_id: int, item: str = "") -> list[AIThread]:
    return list(db.scalars(select(AIThread).where(AIThread.target_type == code, AIThread.target_id == target_id, AIThread.target_item == (item or ""))
                           .order_by(AIThread.updated_at.desc(), AIThread.id.desc())))


def thread_title(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= TITLE_MAX else line[:TITLE_MAX - 1] + "…"


def is_busy(thread: AIThread) -> bool:
    return thread.active_job is not None and thread.active_job.status in ontology.JOB_ACTIVE


def panel(db: Session, code: str, target, chosen: str | None = None, item: str = "") -> dict:
    """대화 칸(공간 상세·전용 대화 화면)의 값: 대화 목록과 지금 연 대화 (`?thread=` 로 고르고, 없으면 가장 최근 대화).
    `pending` 은 이 대상 대화들의 반영 대기 제안 수."""
    threads = threads_for(db, code, target.id, item)
    current = None
    if chosen == "new":
        current = None
    elif chosen and chosen.isdigit():
        current = next((t for t in threads if t.id == parse_id(chosen)), None)
    elif threads:
        current = threads[0]
    pending = pending_count(db, [t.id for t in threads])
    return {"code": code, "item": item or "", "target": target, "threads": threads, "thread": current, "new": chosen == "new" or not threads,
            "starters": ontology.COWORK_CHAT_STARTERS.get(code, ()), "pending": pending, "revisable": has_rev(target),
            "chat_url": chat_url(code, target.id, item or ""), "home": home_url(code, target.id, item or "")}


def pending_by_thread(db: Session, thread_ids: list[int]) -> dict[int, int]:
    """대화 번호 -> 반영 대기 제안 수 (질의 하나, 대기가 없는 대화는 빠진다)."""
    out: dict[int, int] = {}
    if not thread_ids:
        return out
    for tid, sugs in db.execute(select(AIMessage.thread_id, AIMessage.suggestions).where(
            AIMessage.thread_id.in_(thread_ids), AIMessage.role == "assistant", func.json_array_length(AIMessage.suggestions) > 0)):
        n = sum(1 for s in sugs or [] if s.get("state") == "pending")
        if n:
            out[tid] = out.get(tid, 0) + n
    return out


def pending_count(db: Session, thread_ids: list[int]) -> int:
    """대화들의 반영 대기 제안 수 (질의 하나)."""
    return sum(pending_by_thread(db, thread_ids).values())


MOVABLE = {"solution": "solutions", "partner": "partners", "opportunity": "opportunities"}  # 과제로 옮길 수 있는 대화의 대상 → 과제의 연결 칸


def move_choices(db: Session) -> list[Initiative]:
    """대화를 옮길 수 있는 과제: 열린 과제, 최근 수정순."""
    return list(db.scalars(select(Initiative).where(Initiative.status.in_(ontology.INITIATIVE_OPEN))
                           .order_by(Initiative.updated_at.desc(), Initiative.id.desc())))


# ---- 작업 ----

def _claim(db: Session, thread: AIThread, job: AIJob, rows: list | None, check=None) -> AIJob | None:
    """작업을 넣고 대화의 `active_job_id` 를 조건부 UPDATE 로 잡는다 (메시지와 한 트랜잭션). 이미 이 대화에 작업이 돌고 있으면 None.
    `check(db, job)` 은 쓰기 잠금을 잡은 뒤(작업 줄을 넣은 뒤) 부르는 검사: 예외를 내면 되돌리고 그 예외를 그대로 낸다."""
    db.refresh(thread)
    if is_busy(thread):
        return None
    tid, previous = thread.id, thread.active_job_id
    db.add(job)
    db.flush()
    if check is not None:
        try:
            check(db, job)
        except Exception:
            db.rollback()
            raise
    same = AIThread.active_job_id.is_(None) if previous is None else AIThread.active_job_id == previous
    claimed = db.execute(update(AIThread).where(AIThread.id == tid, same).values(active_job_id=job.id, updated_at=datetime.now()))
    if claimed.rowcount != 1:
        db.rollback()
        return None
    for row in rows or []:
        db.add(row)
    db.commit()
    db.refresh(thread)
    return job


def start_job(db: Session, thread: AIThread, user: User | None, rows: list | None = None) -> AIJob | None:
    """대화 작업을 넣는다 (메시지와 한 트랜잭션). 이미 이 대화에 작업이 돌고 있으면 None."""
    job = AIJob(kind="cowork_chat", input={"thread_id": thread.id}, requester_id=getattr(user, "id", None), priority=0, status=ontology.JOB_PENDING)
    return _claim(db, thread, job, rows)


# ---- 웹 보강 조사 (`cowork_web`, AI 대화 넓히기 2026-12-10) ----

WEB_BUSY = "앞의 웹 조사가 끝나면 다시 눌러 주세요."
WEB_UNOPENED = "(열어 보지 못한 출처)"  # 메모 줄 끝 표시: 이 줄은 근거 확인 원문에 넣지 않는다
WEB_MEMOS_COUNT = 3  # 대화 프롬프트에 넣는 최근 웹 메모 수
WEB_MEMOS_CAP = 12000  # 웹 메모 합계 글자 수


class WebBusy(Exception):
    """그 사람의 대기·진행 중인 웹 조사가 이미 있다 (한 사람당 하나)."""


def _one_web_per_person(db: Session, job: AIJob) -> None:
    others = db.scalar(select(func.count()).select_from(AIJob).where(
        AIJob.kind == "cowork_web", AIJob.requester_id == job.requester_id, AIJob.status.in_(ontology.JOB_ACTIVE), AIJob.id != job.id))
    if others:
        raise WebBusy(WEB_BUSY)


def _web_job(thread: AIThread, user: User | None, question: str) -> AIJob:
    return AIJob(kind="cowork_web", input={"thread_id": thread.id, "question": question}, requester_id=getattr(user, "id", None),
                 priority=0, status=ontology.JOB_PENDING)


def start_web_job(db: Session, thread: AIThread, user: User, question: str) -> AIJob | None:
    """웹 조사 작업을 넣는다: 사람 메시지("웹 조사 요청" 표시)와 작업을 한 트랜잭션으로. 이 대화가 바쁘면 None,
    그 사람의 대기·진행 중인 웹 조사가 이미 있으면 `WebBusy` (작업 줄을 넣어 쓰기 잠금을 잡은 뒤 세므로 동시에 눌러도 하나)."""
    row = AIMessage(thread_id=thread.id, role="user", content=question, user_id=user.id, sources=[{"kind": "web_request"}])
    return _claim(db, thread, _web_job(thread, user, question), [row], check=_one_web_per_person)


def retry_job(db: Session, thread: AIThread, user: User | None) -> AIJob | None:
    """실패한 작업을 같은 종류로 다시 넣는다: 웹 조사는 같은 질문으로(질문 메시지는 다시 쌓지 않는다), 그 밖은 대화 답.
    이 대화가 바쁘면 None, 웹 조사가 한 사람당 하나를 넘으면 `WebBusy`."""
    failed = thread.active_job
    if failed is not None and failed.kind == "cowork_web":
        question = str((failed.input or {}).get("question") or "")
        return _claim(db, thread, _web_job(thread, user, question), None, check=_one_web_per_person)
    return start_job(db, thread, user)


def _recent_memos(thread: AIThread) -> list[AIMessage]:
    return [m for m in thread.messages if m.role == "web"][-WEB_MEMOS_COUNT:]


def _memo_parts(m: AIMessage) -> tuple[list[str], list[str]]:
    """웹 메모 하나의 (본문 줄들, 출처 줄들)."""
    sources = []
    for i, s in enumerate(m.sources or [], start=1):
        if isinstance(s, dict) and s.get("url"):
            mark = "" if s.get("opened") else " " + WEB_UNOPENED
            sources.append(f"[출처 {i}] {s.get('title') or ''} {s['url']}{mark}")
    return (m.content or "").splitlines(), sources


WEB_CUT_NOTE = "(…길어서 뒷부분은 잘렸습니다)"  # 프롬프트에 들어가는 글이라 격식체


def _capped(memos: list[tuple[list[str], list[str]]]) -> list[str]:
    """새것부터 합계 상한까지 담고, 차례는 오래된 것부터로 돌린다. 본문 줄은 통째로만 담는다
    (줄 중간에서 자르면 끝의 `WEB_UNOPENED` 표시가 떨어져 확인하지 못한 사실이 표시 없이 보인다).
    메모마다 출처 줄은 늘 함께 싣는다. 가장 새 메모는 혼자 상한을 넘어도 버리지 않고 본문을 줄 단위로 자르고 출처 줄은 지킨다;
    그보다 오래된 메모는 출처 줄과 본문 한 줄도 들어가지 않으면 거기서 멈춘다."""
    out, used = [], 0
    for n, (body, sources) in enumerate(reversed(memos)):
        room = WEB_MEMOS_CAP - used - sum(len(x) + 1 for x in sources)
        if n > 0 and room < 0:
            break
        kept, cut = [], False
        for line in body:
            if len(line) + 1 > room:
                cut = True
                break
            room -= len(line) + 1
            kept.append(line)
        if n > 0 and cut and not kept:
            break
        out.append("\n".join([*kept, *([WEB_CUT_NOTE] if cut else []), *sources]))
        used = WEB_MEMOS_CAP - room
        if cut:
            break
    return out[::-1]


def web_memos(thread: AIThread) -> str:
    """이 대화의 최근 웹 메모 3개 (합계 글자 상한). 대화 프롬프트의 웹 조사 메모 구역에 들어간다. 없으면 빈 글."""
    return "\n\n".join(f"### 웹 조사 메모 {i}\n{t}" for i, t in enumerate(_capped([_memo_parts(m) for m in _recent_memos(thread)]), start=1))


WEB_FACT = "- "  # 메모의 사실 줄 머리 (요약 줄은 "요약: ")


def web_evidence(thread: AIThread) -> str:
    """근거 확인 원문에 더할 웹 메모 줄: 열어 본 출처가 있는 **사실 줄만** (`WEB_UNOPENED` 가 붙은 줄은 뺀다).
    요약 줄은 출처에 묶이지 않은 AI 의 글이라(열지 못한 사실을 되풀이할 수 있다) 넣지 않는다.
    줄은 통째로만 넣는다 (상한에서 잘린 줄은 끝 표시가 떨어져 나가 열어 본 줄처럼 보일 수 있다)."""
    keep, used = [], 0
    for m in reversed(_recent_memos(thread)):
        lines = (m.content or "").splitlines()
        size = sum(len(x) + 1 for x in lines)
        if used + size > WEB_MEMOS_CAP:
            break
        used += size
        keep[:0] = [x for x in lines if x.startswith(WEB_FACT) and not x.rstrip().endswith(WEB_UNOPENED)]
    return "\n".join(keep)


# ---- AI가 읽는 맥락 ----

@dataclass
class Context:
    instructions: str  # 사용자 지시 (공간·속한 방향의 지침)
    strategies: str  # 합의된 사업 방향 (자료)
    record: str  # 대상의 지금 상태 (지식 사본 글, 자료)
    files: str  # 공간 자료의 뽑은 글 (자료)
    source: str  # 근거 확인용 원문 (기록 + 자료)


def _space_files(obj) -> list:
    if isinstance(obj, Strategy):
        return list(obj.files)
    if isinstance(obj, Initiative):
        return [*obj.files, *(obj.strategy.files if obj.strategy else [])]
    return []


def build_context(db: Session, mirror, obj, today: date | None = None) -> Context:
    today = today or date.today()
    instructions = []
    if isinstance(obj, (Strategy, Initiative)) and (obj.instructions or "").strip():
        instructions.append(f"- {ontology.label(ontology.type_of(obj))} 지침: {obj.instructions.strip()}")
    if isinstance(obj, Initiative) and obj.strategy and (obj.strategy.instructions or "").strip():
        instructions.append(f"- 속한 사업 방향의 지침: {obj.strategy.instructions.strip()}")
    active = workspaces.active_strategies(db, today)
    strategies = "\n\n".join(f"### {s.title} (사본 {ontology.rel_path('strategy', id=s.id)})\n{(s.consensus or '').strip() or '(합의 내용 없음)'}" for s in active)
    record = TARGETS[target_code(obj)].record_text(db, mirror, obj)
    parts, used = [], 0
    for f in _space_files(obj):
        path = mirror.path_for(f)
        if f.extract_status != "ok" or not path.is_file():
            parts.append(f"### {f.original_name}\n(글을 뽑지 못한 자료라 읽지 못했습니다)")
            continue
        text = path.read_text(encoding="utf-8")
        room = min(FILE_CAP, FILES_CAP - used)
        if room <= 0:
            parts.append(f"### {f.original_name}\n(자료가 많아 이 파일은 넣지 못했습니다)")
            continue
        cut = text[:room]
        used += len(cut)
        parts.append(f"### {f.original_name}\n{cut}" + ("\n(…길어서 뒷부분은 잘렸습니다)" if len(text) > room else ""))
    files = "\n\n".join(parts)
    return Context("\n".join(instructions) or "(없음)", strategies or "(합의된 사업 방향이 없습니다)", record, files or "(올린 자료 없음)",
                   record + "\n" + "\n".join(parts))


# ---- 제안 ----

def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _day(value) -> str | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except ValueError:
        return None


MIN_EVIDENCE = 4  # 이보다 짧은 근거는 원문에서 찾았다고 보지 않는다 (공백 뺀 글자 수)


def clean_suggestions(raw, code: str, source: str, chat: str = "", basis_rev: str = "", current=None) -> list[dict]:
    """AI가 낸 제안 목록을 대상에 맞게 거른다: 받을 수 없는 종류·빈 값·틀린 값·지금 값과 같은 것은 버린다.
    근거를 기록 사본·자료 글에서 찾았으면 `verified`, 대화에서 사용자가 한 말에서만 찾았으면 `from_chat` (원문 근거로 치지 않는다).
    `basis_rev` 는 AI가 읽은 때의 기록 고침 표시: 그 뒤 기록이 바뀌었으면 반영하지 않는다."""
    allowed = kinds_of(code, current)
    out = []
    src, said = _norm(source), _norm(chat)
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "")
        value = " ".join(str(item.get("value") or "").split())
        if kind not in allowed or not value:
            continue
        if len(value) > VALUE_MAX:
            if kind in REPLACE_KINDS:  # 칸을 통째로 바꾸는 값은 잘라 넣으면 끝이 떨어진 글로 바뀌므로 버린다
                continue
            value = value[:VALUE_MAX]  # 덧붙이는 한 줄(메모·설명·진행 메모 …)은 잘라서 싣는다
        if kind in (WEB_KIND, REGISTER_KIND) and any(x["kind"] == kind for x in out):  # 웹 질문·자료로 담기는 한 답에 하나
            continue
        if kind == REGISTER_KIND and not _registrable(current):
            continue
        due = _day(item.get("due"))
        if kind == "status" and not _status_ok(code, current, value):
            continue
        if kind == "due":
            value = _day(value) or ""
            if not value:
                continue
        if kind == "stage" and value not in ontology.STAGES:
            continue
        if kind == "field" and _active_field(current, value) is None:
            continue
        if kind != WEB_KIND and current is not None and _same_as_now(current, kind, value, due):
            continue
        evidence = " ".join(str(item.get("evidence") or "").split())[:300]
        ev = _norm(evidence)
        long_enough = len(ev) >= MIN_EVIDENCE
        verified = kind != WEB_KIND and long_enough and ev in src
        entry = {"id": len(out) + 1, "kind": kind, "value": value, "due": due if kind == "next_step" else None}
        if kind in REPLACE_KINDS or (code, kind) in TARGET_REPLACE_KINDS:
            entry["before"] = _before(current, kind)
        if kind == REGISTER_KIND:
            entry["value"] = value[:research_name_max()]
            entry["summary"] = " ".join(str(item.get("summary") or "").split())[:REGISTER_SUMMARY_MAX]
        out.append({**entry,
                    "evidence": evidence, "verified": verified, "from_chat": not verified and long_enough and ev in said,
                    "basis_rev": basis_rev, "state": "pending", "decided_by": None, "decided_at": None})
    return out[:5]


def status_codes(code: str) -> dict[str, str]:
    """대상이 받는 `status` 값 (코드 → 이름): 고객 니즈는 사람이 고르는 니즈 상태, 그 밖(과제)은 과제 상태."""
    from app import needs

    if code == "customer_need":
        return {c: ontology.NEED_STATUSES[c] for c in needs.STORED_STATUSES}
    return dict(ontology.INITIATIVE_STATUSES)


def _status_ok(code: str, target, value: str) -> bool:
    if value not in status_codes(code):
        return False
    return not (isinstance(target, CustomerNeed) and target.opportunity_id is not None)  # 묶인 니즈의 상태는 영업기회를 풀 때만 바뀐다


def _registrable(target) -> bool:
    """자료로 담기 제안을 받을 수 있는 리서치 항목인가 (기존 솔루션을 밀자는 `push` 제안은 아니다)."""
    from app.research import can_register

    return isinstance(target, cowork_items.ResearchItem) and can_register(target.data)


def research_name_max() -> int:
    from app.research import REGISTER_NAME_MAX

    return REGISTER_NAME_MAX


def _active_field(target, name: str):
    """쓰는 중인 분야 가운데 이름이 정확히 하나 맞는 것 (없거나 여럿이면 None)."""
    db = object_session(target) if target is not None else None
    if db is None:
        return None
    rows = db.scalars(select(SolutionField).where(SolutionField.active.is_(True), SolutionField.name == name)).all()
    return rows[0] if len(rows) == 1 else None


def _before(target, kind: str) -> str:
    """바꾸기 종류의 지금 값 (사람이 읽는 글)."""
    if target is None:
        return ""
    if kind == "field":
        return target.field.name if getattr(target, "field", None) else ""
    if kind == "stage":
        return ontology.STAGES.get(target.stage, target.stage or "")
    if kind == "status" and isinstance(target, CustomerNeed):
        from app import needs

        return ontology.NEED_STATUSES.get(needs.effective_status(target), "")
    return (getattr(target, kind, "") or "").strip()


def _tags_of(text: str) -> list[str]:
    return [x.strip() for x in (text or "").split(",") if x.strip()]


def _same_as_now(target, kind: str, value: str, due: str | None) -> bool:
    if isinstance(target, BidNotice):  # 별표·메모는 사람마다의 값이라 정리할 때는 누가 [반영]할지 모른다
        return False
    if isinstance(target, (Solution, Partner)) and kind in ("summary", "usage_direction", "applicable_types", "description"):
        now = (getattr(target, kind, "") or "").strip()
        if kind == "description":  # 덧붙이는 한 줄: 줄마다 앞뒤 빈칸을 떼고 줄바꿈 종류(\r\n)와 상관없이 본다
            return value.strip() in {line.strip() for line in now.splitlines()}
        return now == value
    if isinstance(target, Solution) and kind == "tags":
        have = _tags_of(target.tags)
        return all(x in have for x in _tags_of(value))
    if isinstance(target, Solution) and kind == "field":
        return bool(target.field) and target.field.name == value
    if isinstance(target, Solution) and kind == "stage":
        return target.stage == value
    if isinstance(target, CustomerNeed) and kind == "status":
        from app import needs

        return needs.effective_status(target) == value
    if isinstance(target, CustomerNeed) and kind == "field":
        return bool(target.field) and target.field.name == value
    if isinstance(target, (Customer, BM)) and kind in ("industry", "summary", "target_customers", "revenue_model"):
        return (getattr(target, kind, "") or "").strip() == value
    if isinstance(target, Initiative) and kind == "status":
        return target.status == value
    if kind == "due":
        return bool(getattr(target, "due", None)) and target.due.isoformat() == value
    if kind == "next_step":
        now_due = target.next_step_due.isoformat() if getattr(target, "next_step_due", None) else None
        return (target.next_step or "") == value and now_due == due
    if kind == "memo":
        return value in (getattr(target, "memo", "") or "")
    return False


def supersede(db: Session, thread: AIThread) -> None:
    """새 답이 오면 이 대화의 반영 대기 제안을 닫는다."""
    for m in thread.messages:
        if any(s.get("state") == "pending" for s in m.suggestions or []):
            m.suggestions = [{**s, "state": "superseded"} if s.get("state") == "pending" else s for s in m.suggestions]


def suggestion_text(s: dict, code: str = "") -> str:
    """제안 한 줄 ("이름표: 값", 바꾸기 종류는 "지금 값 → 새 값"). `code` 는 대화 대상의 유형 (이름표가 대상마다 다를 수 있다)."""
    v = s.get("value", "")
    if s.get("kind") == "status":
        v = ontology.INITIATIVE_STATUSES.get(v) or ontology.NEED_STATUSES.get(v, v)  # 두 목록의 코드는 겹치지 않는다
    if s.get("kind") == "stage":
        v = ontology.STAGES.get(v, v)
    if s.get("kind") == "next_step" and s.get("due"):
        v = f"{v} ({s['due']})"
    if "before" in s:  # 바꾸기 종류 (`REPLACE_KINDS`·`TARGET_REPLACE_KINDS`)
        v = f"{s.get('before') or '(비어 있음)'} → {v}"
    return f"{suggestion_label(s.get('kind'), code)}: {v}"


class SuggestionError(Exception):
    pass


class MemoFull(SuggestionError):
    """덧붙이면 메모가 상한을 넘는다 (입찰 공고의 내 메모). 알림 `cowork_memo_full` 로 이유를 알린다."""


def _add_line(old: str | None, value: str) -> str:
    return f"{old}\n{value}" if (old or "").strip() else value


def _apply_solution(db: Session, target: Solution, kind: str, value: str) -> None:
    if kind in ("summary", "usage_direction", "applicable_types"):
        setattr(target, kind, value)
    elif kind == "description":
        target.description = _add_line(target.description, value)
    elif kind == "tags":
        have = _tags_of(target.tags)
        target.tags = ", ".join(have + [x for x in dict.fromkeys(_tags_of(value)) if x not in have])
    elif kind == "field":
        found = _active_field(target, value)
        if found is None:
            raise SuggestionError(kind)
        target.field_id = found.id
    elif kind == "stage":
        if value not in ontology.STAGES or candidates.is_candidate(target):  # 리서치 자료에는 발굴 단계가 없다
            raise SuggestionError(kind)
        target.stage = value  # 단계 이력(SolutionChange)은 flush 처리기가 남긴다
    else:
        raise SuggestionError(kind)


def _apply_need(db: Session, need: CustomerNeed, kind: str, value: str) -> None:
    """고객 니즈: `status` 는 화면의 니즈 고치기처럼 저장 상태만 바꾼다 (상태 이력은 guards 의 flush 처리기가 남긴다).
    영업기회에 묶인 니즈는 상태를 바꾸지 않는다 (니즈 고치기 화면도 묶인 동안 상태 칸이 없다)."""
    from app import needs

    if kind == "status":
        if value not in needs.STORED_STATUSES or need.opportunity_id is not None:
            raise SuggestionError(kind)
        need.status = value
    elif kind == "memo":
        need.memo = _add_line(need.memo, value)
    elif kind == "field":
        found = _active_field(need, value)
        if found is None:
            raise SuggestionError(kind)
        need.field_id = found.id
    else:
        raise SuggestionError(kind)


def _apply_text(target, kind: str, value: str, replace_kinds: tuple[str, ...]) -> None:
    """고객·사업 모델: `memo` 는 끝에 한 줄, 나머지는 통째로 바꾼다."""
    if kind == "memo":
        target.memo = _add_line(target.memo, value)
    elif kind in replace_kinds:
        setattr(target, kind, value)
    else:
        raise SuggestionError(kind)


def _apply_bid(db: Session, notice: BidNotice, kind: str, value: str, user: User | None) -> None:
    """입찰 공고의 `memo`(메모 끝에 한 줄)·`star`(별표 켬)는 [반영]을 누른 사람의 줄에 쓴다 (없으면 만든다). 이미 켠 별표는 그대로."""
    if user is None or kind not in ("memo", "star"):
        raise SuggestionError(kind)
    mark = db.scalar(select(BidNoticeMark).where(BidNoticeMark.user_id == user.id, BidNoticeMark.notice_id == notice.id))
    if mark is None:
        mark = BidNoticeMark(user_id=user.id, notice_id=notice.id, starred=False, memo="")
        db.add(mark)
    if kind == "star":
        mark.starred = True
        return
    memo = _add_line(mark.memo, value)
    if len(memo) > bids.MEMO_MAX:
        raise MemoFull(kind)
    mark.memo = memo


def apply(db: Session, target, s: dict, user: User | None = None) -> None:
    """제안 하나를 대상에 반영한다 (커밋하지 않는다). 칸 이력은 guards 가 남긴다."""
    kind, value = s["kind"], s["value"]
    if kind in (WEB_KIND, REGISTER_KIND):  # 웹 질문은 [찾아보기]로, 자료로 담기는 라우터가 research.register_item 으로 (기록을 고치는 반영이 아니다)
        raise SuggestionError(kind)
    if isinstance(target, Initiative):
        if kind == "status":
            target.status = value
        elif kind == "due":
            target.due = date.fromisoformat(value)
        elif kind == "progress":
            target.progress = f"{date.today().isoformat()} {value}\n{target.progress or ''}".strip()
        else:
            raise SuggestionError(kind)
    elif isinstance(target, Opportunity) and kind == "next_step":
        target.next_step = value
        target.next_step_due = date.fromisoformat(s["due"]) if s.get("due") else None
    elif isinstance(target, Partner) and kind == "memo":
        target.memo = (f"{target.memo}\n{value}" if (target.memo or "").strip() else value)
    elif isinstance(target, Partner) and kind == "description":
        target.description = _add_line(target.description, value)
    elif isinstance(target, Solution):
        _apply_solution(db, target, kind, value)
    elif isinstance(target, BidNotice):
        _apply_bid(db, target, kind, value, user)
    elif isinstance(target, CustomerNeed):
        _apply_need(db, target, kind, value)
    elif isinstance(target, Customer):
        _apply_text(target, kind, value, ("industry",))
    elif isinstance(target, BM):
        _apply_text(target, kind, value, ("summary", "target_customers", "revenue_model"))
    else:
        raise SuggestionError(kind)


def decide(message: AIMessage, sid: int, state: str, user: User) -> dict | None:
    """제안 하나의 상태를 바꾼 새 목록을 대입한다 (JSON 은 새 list). 반영 대기가 아니면 None."""
    found = None
    rows = []
    for s in message.suggestions or []:
        if s.get("id") == sid and s.get("state") == "pending":
            found = {**s, "state": state, "decided_by": user.id, "decided_at": datetime.now().isoformat(timespec="seconds")}
            rows.append(found)
        else:
            rows.append(s)
    if found is not None:
        message.suggestions = rows
    return found


def restamp(message: AIMessage, target, old_rev: str, new_rev: str) -> None:
    """한 답의 제안 하나를 반영한 뒤, 같은 답에서 같은 기록(`old_rev`)을 보고 낸 나머지 반영 대기 제안에 새 고침 표시를 찍고
    "지금 값"(`before`)을 새로 읽는다 (JSON 은 새 list). 반영한 그 트랜잭션 안에서만 부른다: 그 앞에 다른 곳이 고쳤다면 반영이 막혀 여기 오지 않는다.
    같은 바꾸기 종류의 다른 제안도 반영 대기로 남는다 (사람이 고른다)."""
    if not old_rev or old_rev == new_rev:
        return
    rows, changed = [], False
    for s in message.suggestions or []:
        if s.get("state") == "pending" and s.get("basis_rev") == old_rev:
            s = {**s, "basis_rev": new_rev}
            if "before" in s:
                s["before"] = _before(target, s.get("kind", ""))
            changed = True
        rows.append(s)
    if changed:
        message.suggestions = rows


# ---- 대상을 지우면 대화도 지운다 (한 곳: 모든 삭제 라우터가 ORM delete 를 쓴다) ----

@event.listens_for(Session, "before_flush")
def _drop_threads_of_deleted(session: Session, _ctx, _instances) -> None:
    models = tuple(ontology.TYPES[code].model for code in TARGETS)
    gone = [(ontology.type_of(o), o.id) for o in session.deleted if isinstance(o, models) and o.id is not None]
    for code, oid in gone:
        session.execute(delete(AIThread).where(AIThread.target_type == code, AIThread.target_id == oid))
