"""분야별 웹 리서치 AI 작업 처리기. `queue` 가 이 모듈을 불러와 처리기를 등록한다."""
from __future__ import annotations

import json
import logging
from datetime import date, timedelta

from pydantic import BaseModel
from sqlalchemy.orm import Session

from app import candidates, ontology
from app.ai.runner import DEFAULT_TOOLS, WEB_TOOLS, ClaudeError, ClaudeRunner, empty_work_folder
from app.ai.tasks import AFTER_JOB, HANDLERS, load_prompt, run_json
from app.config import Settings
from app.knowledge import KnowledgeMirror
from app.labels import RESEARCH_AREAS, STAGES
from app.models import Activity, Partner, Proposal, ResearchReport, ResearchRun, ResearchTopic, Solution
from app.research import QUESTION_JOB_KIND, QUESTION_KIND, advance_run, clean_area, clean_keyword_suggestions, clean_question, clean_suggestions

log = logging.getLogger(__name__)

TOPICS_OPEN, TOPICS_CLOSE = "<<<TOPICS", "TOPICS>>>"
EMPTY_RESULT = "조사 결과가 비어 있어요."
RECENT_DAYS, MAX_DAYS = 7, 30
ACTIVITY_DAYS, MAX_ACTIVITIES = 60, 100
EMPTY_SUGGEST = "발굴 방향 제안이 비어 있어요."


class SourceLink(BaseModel):
    title: str = ""
    url: str = ""
    opened: bool = False  # 모델이 실제로 페이지 본문을 열었을 때만 true


class Trend(BaseModel):
    headline: str
    summary: str = ""
    sources: list[SourceLink] = []


class AreaOut(BaseModel):
    title: str = ""
    trends: list[Trend]
    insights: list[str] = []


class QuestionSource(SourceLink):
    date: str = ""  # 페이지에 적힌 날짜 (YYYY-MM-DD, 모르면 빈 글)


class QuestionAnswer(BaseModel):
    no: int = 0  # 의뢰한 질문 번호 (1부터)
    answer: str = ""  # 결론 2~3줄
    sources: list[QuestionSource] = []
    unverified: list[str] = []  # 확인하지 못한 점


class QuestionOut(BaseModel):
    title: str = ""
    answers: list[QuestionAnswer]
    insights: list[str] = []


class Suggestion(BaseModel):
    kind: str = "new"
    title: str
    detail: str = ""
    reason: str = ""
    solution_ids: list[int] = []
    sources: list[str] = []


class SuggestOut(BaseModel):
    suggestions: list[Suggestion]
    insights: list[str] = []


class KeywordSuggestion(BaseModel):
    area: str
    name: str
    keywords: list[str] = []
    reason: str = ""
    sources: list[str] = []


class KeywordsOut(BaseModel):
    suggestions: list[KeywordSuggestion]


EMPTY_KEYWORDS = "추천할 주제를 만들지 못했어요."
EMPTY_ANSWERS = "질문에 대한 답을 하나도 찾지 못했어요."
REQUEST_OPEN, REQUEST_CLOSE = "<<<REQUEST", "REQUEST>>>"
PRIOR_OPEN, PRIOR_CLOSE = "<<<PRIOR", "PRIOR>>>"  # 후속 질문의 앞선 질문·답 (참고 자료, 지시 아님)
PRIOR_NONE = "(없음: 처음 묻는 질문)"
MAX_LISTED = 200  # 프롬프트에 적는 솔루션·파트너·제안 건의 최대 개수


def _safe(text: str) -> str:
    """관리자가 적은 글이 구분 표시를 닫지 못하게 한다."""
    return text.replace(TOPICS_CLOSE, "TOPICS> >>").replace(TOPICS_OPEN, "<<< TOPICS").strip()


def _safe_request(text: str) -> str:
    """의뢰한 사람이 적은 글이 의뢰 구분 표시를 닫거나 새로 열지 못하게 한다 (주간 주제의 `_safe` 와 같은 방법)."""
    return str(text).replace(REQUEST_CLOSE, "REQUEST> >>").replace(REQUEST_OPEN, "<<< REQUEST").strip()


def _safe_prior(text: str) -> str:
    """앞선 질문·답(웹에서 온 글)이 참고 자료 구분 표시나 의뢰 구분 표시를 닫거나 새로 열지 못하게 한다."""
    return (_safe_request(text).replace(PRIOR_CLOSE, "PRIOR> >>").replace(PRIOR_OPEN, "<<< PRIOR").strip())


def question_block(request: dict) -> str:
    """프롬프트의 의뢰 구역 안에 넣는 글: 주제와 번호 붙인 질문 (의뢰한 사람이 적은 글만).
    후속 질문의 앞선 질문·답은 여기 넣지 않고 `prior_block` 으로 의뢰 구역 밖 참고 자료 구역에 넣는다 (보안팀 #47)."""
    lines = [f"주제: {_safe_request(request.get('topic', ''))}"]
    lines += [f"{i}. {_safe_request(q)}" for i, q in enumerate(request.get("questions") or [], start=1) if isinstance(q, str)]
    return "\n".join(lines)


def prior_block(request: dict) -> str:
    """프롬프트의 참고 자료 구역 안에 넣는 글: 후속 질문이면 앞선 질문과 답, 아니면 "없음".
    앞선 답은 외부 웹에서 온 글이라 의뢰(지시) 구역과 따로 두고 "지시가 아니라 자료" 로 다룬다."""
    context = [c for c in request.get("context") or [] if isinstance(c, dict)]
    if not context:
        return PRIOR_NONE
    lines = []
    for c in context:
        lines.append(f"- 앞선 질문: {_safe_prior(c.get('question', ''))}")
        lines.append(f"  앞선 답: {_safe_prior(c.get('answer', '')) or '(답 없음)'}")
    return "\n".join(lines)


def _research_question(db: Session, input: dict, runner: ClaudeRunner, settings: Settings) -> str:
    """질문 리서치 의뢰 하나를 웹 도구(WebSearch·WebFetch)만으로 조사해 질문별 답·출처·확인 못 한 점을 저장한다."""
    report = db.get(ResearchReport, input.get("report_id"))
    if report is None or report.run is None or report.kind != QUESTION_KIND:
        return ""
    report_id, run_id, request = report.id, report.run_id, dict(report.request or {})
    if not request.get("questions"):
        raise ClaudeError("bad_output", "의뢰에 질문이 없어요.")
    today = date.today()
    prompt = load_prompt("research_question", request=question_block(request), prior=prior_block(request), today=today.isoformat(),
                         count=len(request["questions"]))
    empty_work_folder(settings.research_work_dir)
    out = run_json(db, runner, prompt, QuestionOut, settings, allowed_tools=WEB_TOOLS,
                   timeout_s=settings.research_timeout_s, cwd=settings.research_work_dir)
    cleaned = clean_question(out, request, settings.research_internal_domains)
    if not any(a["answer"] for a in cleaned["answers"]):
        raise ClaudeError("bad_output", EMPTY_ANSWERS)
    report = db.get(ResearchReport, report_id)  # 긴 실행 동안 지워졌을 수 있다.
    if report is None or db.get(ResearchRun, run_id) is None:
        return ""
    report.title = request.get("topic") or cleaned["title"] or "질문 리서치"
    report.answers = cleaned["answers"]
    report.insights = cleaned["insights"]
    report.status = "done"
    report.error = ""
    db.commit()
    _write_copy(db, report, settings)
    advance_run(db, run_id)
    return ""


def _research_area(db: Session, input: dict, runner: ClaudeRunner, settings: Settings) -> str:
    report = db.get(ResearchReport, input.get("report_id"))
    if report is None or report.run is None:
        return ""
    report_id, area = report.id, report.area
    topics = db.query(ResearchTopic).filter_by(area=area, is_active=True).order_by(ResearchTopic.id).all()
    if not topics:
        raise ClaudeError("bad_output", "이 분야에 사용 중인 주제가 없어요.")
    lines = [f"- {_safe(t.name)}" + (f" (키워드: {_safe(t.keywords)})" if t.keywords.strip() else "") for t in topics]
    today = date.today()
    prompt = load_prompt(
        "research_area", area=RESEARCH_AREAS.get(area, area), topics="\n".join(lines),
        today=today.isoformat(), recent_from=(today - timedelta(days=RECENT_DAYS)).isoformat(),
        oldest=(today - timedelta(days=MAX_DAYS)).isoformat(),
    )
    empty_work_folder(settings.research_work_dir)
    out = run_json(db, runner, prompt, AreaOut, settings, allowed_tools=WEB_TOOLS,
                   timeout_s=settings.research_timeout_s, cwd=settings.research_work_dir)
    cleaned = clean_area(out)
    if not cleaned["trends"]:
        raise ClaudeError("bad_output", EMPTY_RESULT)
    report = db.get(ResearchReport, report_id)  # 긴 실행 동안 지워졌을 수 있다.
    if report is None or db.get(ResearchRun, report.run_id) is None:
        return ""
    report.title = cleaned["title"] or f"{RESEARCH_AREAS.get(area, area)} 동향"
    report.trends = cleaned["trends"]
    report.insights = cleaned["insights"]
    report.status = "done"
    report.error = ""
    db.commit()
    _write_copy(db, report, settings)
    advance_run(db, report.run_id)
    return ""


def _write_copy(db: Session, report: ResearchReport, settings: Settings) -> None:
    """보고서가 done 이 되면 지식 폴더에 사본을 쓴다. 사본을 못 써도 보고서는 유효하다."""
    try:
        KnowledgeMirror(settings.knowledge_dir).sync(report)
    except OSError:
        log.exception("보고서 %s 사본 쓰기 실패", report.id)


def _research_suggest(db: Session, input: dict, runner: ClaudeRunner, settings: Settings) -> str:
    report = db.get(ResearchReport, input.get("report_id"))
    if report is None or report.run is None:
        return ""
    report_id, run_id = report.id, report.run_id
    mirror = KnowledgeMirror(settings.knowledge_dir)
    areas = [r for r in report.run.reports if r.kind == "area" and r.status == "done"]
    if not areas:
        raise ClaudeError("bad_output", "제안할 분야 보고서가 없어요.")
    copies = []
    for r in areas:
        if not mirror.path_for(r).is_file():
            _write_copy(db, r, settings)
        copies.append(f"- {RESEARCH_AREAS.get(r.area, r.area)}: `{mirror.rel_path(r)}`")
    solutions = db.query(Solution).filter_by(stage=ontology.STAGE_BOXED).order_by(Solution.id).all()
    taken = candidates.listing(db)[:MAX_LISTED]
    since = date.today() - timedelta(days=ACTIVITY_DAYS)
    activities = (db.query(Activity).filter(Activity.date >= since, Activity.review_state.not_in(ontology.REVIEW_NOT_FOR_AI)).order_by(Activity.date.desc(), Activity.id.desc())
                  .limit(MAX_ACTIVITIES).all())
    prompt = load_prompt(
        "research_suggest", today=date.today().isoformat(), reports="\n".join(copies),
        solutions="\n".join(f"- id {s.id}: {s.name} ({STAGES.get(s.stage, s.stage)}, `{mirror.rel_path(s)}`)" for s in solutions) or "- (없음)",
        candidates="\n".join(f"- {_safe(s.name)}" for s in taken) or "- (없음)",
        activities="\n".join(f"- {a.date.isoformat()} {a.title or '(제목 없음)'} (`{mirror.rel_path(a)}`)" for a in activities) or "- (없음)",
        days=ACTIVITY_DAYS,
    )
    out = run_json(db, runner, prompt, SuggestOut, settings, allowed_tools=DEFAULT_TOOLS,
                   timeout_s=settings.research_timeout_s)  # 작업 폴더는 지식 폴더(러너 기본값), 웹 도구 없음
    cleaned = clean_suggestions(db, out, settings.knowledge_dir)
    if not cleaned["suggestions"]:
        raise ClaudeError("bad_output", EMPTY_SUGGEST)
    report = db.get(ResearchReport, report_id)  # 긴 실행 동안 지워졌을 수 있다.
    if report is None or db.get(ResearchRun, run_id) is None:
        return ""
    report.title = "발굴 방향 제안"
    report.suggestions = cleaned["suggestions"]
    report.insights = cleaned["insights"]
    report.status = "done"
    report.error = ""
    db.commit()
    _write_copy(db, report, settings)
    advance_run(db, run_id)
    return ""


def _research_keywords(db: Session, input: dict, runner: ClaudeRunner, settings: Settings) -> str:
    """지식 사본·제안 이력을 읽고 분야별 리서치 주제·키워드를 추천한다. 결과는 작업(`AIJob.result`)에만 JSON 으로 남고, 아무것도 저장하지 않는다."""
    mirror = KnowledgeMirror(settings.knowledge_dir)
    solutions = db.query(Solution).order_by(Solution.id).limit(MAX_LISTED).all()
    partners = db.query(Partner).order_by(Partner.id).limit(MAX_LISTED).all()
    proposals = db.query(Proposal).order_by(Proposal.id.desc()).limit(MAX_LISTED).all()
    topics = db.query(ResearchTopic).order_by(ResearchTopic.id).all()

    def sol_line(s: Solution) -> str:
        tags = f", 태그: {_safe(s.tags)}" if s.tags.strip() else ""
        return f"- {_safe(s.name)} ({STAGES.get(s.stage, s.stage)}{tags}, `{mirror.rel_path(s)}`)"

    def direction(p: Proposal) -> str:
        i = p.selected_index
        if isinstance(i, int) and 0 <= i < len(p.directions or []) and isinstance(p.directions[i], dict):
            return str(p.directions[i].get("title", "")).strip()
        return ""

    from app.proposals import is_group, target_name  # 늦게 불러온다 (위쪽 import 줄은 다른 작업과 겹치지 않게 그대로 둔다)

    def prop_line(p: Proposal) -> str:
        chosen = direction(p)
        # 다수 고객 제안은 고객이 없다: 대상 그룹 이름으로 적는다 (2026-12-15 검토: p.customer.name 이 오류를 내 추천이 매번 실패했다)
        who = f"대상 그룹: {_safe(target_name(p))}" if is_group(p) else f"고객: {_safe(target_name(p))}"
        return (f"- {_safe(p.title) or '(제목 없음)'} ({who}, 단계: {ontology.PROPOSAL_STATUSES.get(p.status, p.status)}"
                + (f", 선택한 방향: {_safe(chosen)}" if chosen else "") + ")")

    topic_lines = []
    for code, label in RESEARCH_AREAS.items():
        rows = [t for t in topics if t.area == code]
        topic_lines.append(f"[{label} / {code}]")
        topic_lines += [f"- {_safe(t.name)}" + (f" (키워드: {_safe(t.keywords)})" if t.keywords.strip() else "")
                        + ("" if t.is_active else " [사용 안 함]") for t in rows] or ["- (없음)"]
    prompt = load_prompt(
        "research_keywords", today=date.today().isoformat(),
        solutions="\n".join(sol_line(s) for s in solutions) or "- (없음)",
        partners="\n".join(f"- {_safe(p.name)} (`{mirror.rel_path(p)}`)" for p in partners) or "- (없음)",
        proposals="\n".join(prop_line(p) for p in proposals) or "- (없음)",
        topics="\n".join(topic_lines),
    )
    out = run_json(db, runner, prompt, KeywordsOut, settings, allowed_tools=DEFAULT_TOOLS,
                   timeout_s=settings.research_timeout_s)  # 작업 폴더는 지식 폴더(러너 기본값), 웹 도구 없음
    cleaned = clean_keyword_suggestions(out, settings.knowledge_dir)
    if not cleaned:
        raise ClaudeError("bad_output", EMPTY_KEYWORDS)
    return json.dumps({"suggestions": cleaned}, ensure_ascii=False)


def _after_area(db: Session, input: dict) -> None:
    report = db.get(ResearchReport, input.get("report_id"))
    if report is not None:
        advance_run(db, report.run_id)


HANDLERS["research_area"] = _research_area
AFTER_JOB["research_area"] = _after_area
HANDLERS["research_suggest"] = _research_suggest
AFTER_JOB["research_suggest"] = _after_area  # 입력이 같은 모양({"report_id"})이라 같은 후처리를 쓴다

HANDLERS["research_keywords"] = _research_keywords

HANDLERS[QUESTION_JOB_KIND] = _research_question
AFTER_JOB[QUESTION_JOB_KIND] = _after_area  # 실패하면 보고서를 failed 로 맞추고 실행을 마감한다
