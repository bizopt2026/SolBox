"""AI 대화 웹 보강 조사 작업 `cowork_web` (AI 대화 넓히기 2026-12-10). 웹 도구(`WEB_TOOLS`)만, 매번 비운 작업 폴더에서 돈다.

결과는 대화에 웹 조사 메모(`AIMessage(role="web")`)로 남고, 같은 트랜잭션에서 이어진 답(`cowork_chat`)을 넣는다."""
from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import cowork, ontology
from app.ai.cowork_tasks import _safe
from app.ai.research_tasks import _empty_folder
from app.ai.runner import WEB_TOOLS, ClaudeError, ClaudeRunner
from app.ai.tasks import HANDLERS, load_prompt, run_json
from app.config import Settings
from app.models import AIJob, AIMessage, AIThread
from app.research import clean_url

EMPTY_WEB = "웹 조사 결과가 비어 있어요."
SAID_LIMIT = 3  # 프롬프트에 넣는 최근 사용자 말 수 (질문 빼고)
SAID_CAP = 1000  # 사용자 말 하나의 글자 수
SUMMARY_CAP, CLAIM_CAP, TITLE_CAP = 2000, 500, 200
MAX_FINDINGS, MAX_SOURCES = 10, 15


class WebSource(BaseModel):
    title: str = ""
    url: str = ""
    opened: bool = False  # 모델이 실제로 페이지 본문을 열었을 때만 true


class Finding(BaseModel):
    claim: str
    sources: list[int] = []


class WebOut(BaseModel):
    summary: str
    findings: list[Finding] = []
    sources: list[WebSource] = []


def _line(text: str, cap: int) -> str:
    """한 줄로 (줄 끝 표시로 열어 본 출처를 가르므로 글 안의 줄바꿈을 없앤다)."""
    return " ".join((text or "").split())[:cap]


def memo(out: WebOut) -> tuple[str, list[dict]]:
    """메모 글과 출처 목록. 주소는 `clean_url` 로 거르고 같은 주소는 하나로(연 적이 있으면 연 것으로). 사실 줄마다 `[출처 n]`,
    열어 본 출처가 하나도 없는 줄 끝에는 `cowork.WEB_UNOPENED`. 요약 줄은 열어 본 출처가 하나도 없을 때 표시가 붙고,
    출처에 묶이지 않은 글이라 근거 원문(`cowork.web_evidence`)에는 들어가지 않는다."""
    by_url: dict[str, dict] = {}
    number: dict[int, int] = {}  # AI가 적은 자리(0부터) → 메모의 출처 번호(1부터)
    for i, s in enumerate(out.sources):
        url = clean_url(s.url)
        if url is None:
            continue
        if url not in by_url:
            if len(by_url) >= MAX_SOURCES:
                continue
            by_url[url] = {"title": _line(s.title, TITLE_CAP), "url": url, "opened": False}
        by_url[url]["opened"] = by_url[url]["opened"] or bool(s.opened)
        number[i] = list(by_url).index(url) + 1
    sources = list(by_url.values())
    lines = []
    for f in out.findings:
        claim = _line(f.claim, CLAIM_CAP)
        if not claim:
            continue
        nums = list(dict.fromkeys(number[i] for i in f.sources if isinstance(i, int) and i in number))
        cites = "".join(f" [출처 {n}]" for n in nums)
        opened = any(sources[n - 1]["opened"] for n in nums)
        lines.append(f"{cowork.WEB_FACT}{claim}{cites}" + ("" if opened else " " + cowork.WEB_UNOPENED))
        if len(lines) >= MAX_FINDINGS:
            break
    summary = _line(out.summary, SUMMARY_CAP)
    if not summary and not lines:
        return "", sources
    head = f"요약: {summary or '(요약 없음)'}" + ("" if any(s["opened"] for s in sources) else " " + cowork.WEB_UNOPENED)
    return "\n".join([head, *lines]), sources


def _said(db: Session, thread_id: int, question: str) -> str:
    rows = list(db.scalars(select(AIMessage).where(AIMessage.thread_id == thread_id, AIMessage.role == "user")
                           .order_by(AIMessage.id.desc()).limit(SAID_LIMIT + 1)))
    if rows and (rows[0].content or "").strip() == question:
        rows = rows[1:]  # 질문 자신은 위 구역에 있다
    return "\n".join(f"- {_safe(_line(m.content, SAID_CAP))}" for m in reversed(rows[:SAID_LIMIT])) or "(없음)"


def _web(db: Session, input: dict, runner: ClaudeRunner, settings: Settings) -> str:
    thread = db.get(AIThread, input.get("thread_id"))
    if thread is None:
        return "deleted"
    target = cowork.get_target(db, thread.target_type, thread.target_id, thread.target_item)
    if target is None:
        return "deleted"
    question = str(input.get("question") or "").strip()
    if not question:
        raise ClaudeError("bad_output", "찾을 질문이 비어 있어요.")
    tdef = cowork.TARGETS[thread.target_type]
    facts = "\n".join(f"{label}: {_safe(_line(value, CLAIM_CAP))}" for label, value in tdef.web_facts(target) if (value or "").strip())
    prompt = load_prompt(
        "cowork_web", today=date.today().isoformat(), question=_safe(question), target_kind=ontology.label(thread.target_type),
        target_name=_safe(_line(tdef.name(target), TITLE_CAP)), facts=facts, said=_said(db, thread.id, question),
    )
    tid, job_id = thread.id, input.get("_job_id")
    asker = db.scalar(select(AIJob.requester_id).where(AIJob.id == job_id)) if job_id is not None else None
    _empty_folder(settings.cowork_web_work_dir)
    out = run_json(db, runner, prompt, WebOut, settings, allowed_tools=WEB_TOOLS,
                   timeout_s=settings.cowork_web_timeout_s, cwd=settings.cowork_web_work_dir)  # 실행 전에 읽기 트랜잭션을 끝낸다
    content, sources = memo(out)
    if not content:
        raise ClaudeError("bad_output", EMPTY_WEB)
    thread = db.get(AIThread, tid)  # 긴 실행 동안 지워졌거나 다른 작업이 대화를 잡았을 수 있다
    if thread is None or cowork.get_target(db, thread.target_type, thread.target_id, thread.target_item) is None:
        return "deleted"
    if thread.active_job_id != job_id:
        return "superseded"
    chat = AIJob(kind="cowork_chat", input={"thread_id": tid}, requester_id=asker, priority=0, status=ontology.JOB_PENDING)
    db.add(AIMessage(thread_id=tid, role="web", content=content, sources=sources, user_id=asker))
    db.add(chat)
    db.flush()
    passed = db.execute(update(AIThread).where(AIThread.id == tid, AIThread.active_job_id == job_id)
                        .values(active_job_id=chat.id, updated_at=datetime.now()))
    if passed.rowcount != 1:
        db.rollback()
        return "superseded"
    db.commit()
    return content


HANDLERS["cowork_web"] = _web
