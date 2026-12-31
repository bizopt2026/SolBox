"""AI 동료 대화 작업 `cowork_chat` (AI 코워크 ②). 도구 없이, 대상의 사본 글·합의된 사업 방향·공간 자료 글을 자료로 넣어 답한다."""
from __future__ import annotations

import json
import logging
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import cowork, materials, ontology
from app.ai.proposal_tasks import ROLE_LABELS, _chat_answer
from app.ai.runner import ClaudeError, ClaudeRunner
from app.ai.tasks import HANDLERS, load_prompt
from app.config import Settings
from app.knowledge import KnowledgeMirror
from app.models import AIMessage, AIThread

log = logging.getLogger(__name__)
SUGGEST_OPEN, SUGGEST_CLOSE = "<<<SUGGEST", "SUGGEST>>>"
NO_TOOLS: tuple[str, ...] = ()


def _safe(text: str) -> str:
    """자료 글이 구역 표지를 흉내 내지 못하게 바꾼다."""
    for a, b in (("<<<", "< < <"), (">>>", "> > >")):
        text = text.replace(a, b)
    return text


def split_answer(text: str) -> tuple[str, list]:
    head, sep, tail = text.partition(SUGGEST_OPEN)
    if not sep:
        return text.strip(), []
    body = tail.split(SUGGEST_CLOSE, 1)[0].strip()
    try:
        raw = json.loads(body)
    except ValueError:
        start, end = body.find("["), body.rfind("]")
        try:
            raw = json.loads(body[start:end + 1]) if start >= 0 < end else []
        except ValueError:
            raw = []
    return head.strip(), raw if isinstance(raw, list) else []


KIND_HELP = {
    "summary": "이 칸 전체를 새 글로 바꿉니다 (솔루션은 한 줄 소개, 사업 모델은 한 줄 설명)",
    "description": "설명(파트너는 소개) 끝에 덧붙일 한 줄 (기존 글은 그대로)",
    "usage_direction": "활용 방향 전체를 새 글로 바꿉니다",
    "applicable_types": "적용 유형 전체를 새 글로 바꿉니다",
    "tags": "더할 태그 (쉼표로 여러 개 가능, 이미 있는 태그는 건너뜀)",
    "field": "솔루션 분야 이름 (쓰는 중인 분야 이름과 정확히 같아야 함)",
    "stage": "발굴 단계 코드 " + ", ".join(f"`{c}`({n})" for c, n in ontology.STAGES.items()),
    "memo": "메모 끝에 덧붙일 한 줄 (입찰 공고는 [반영]을 누른 사람 본인의 메모)",
    "industry": "고객의 업종 전체를 새 글로 바꿉니다",
    "target_customers": "대상 고객 유형 전체를 새 글로 바꿉니다",
    "revenue_model": "수익 구조 전체를 새 글로 바꿉니다",
    "star": "이 공고에 별표를 켭니다 (값은 별표를 켤 이유 한 줄, [반영]을 누른 사람 본인의 별표). 참여를 검토할 만할 때만",
    "register": "이 리서치 항목을 리서치 자료로 담기 (값은 자료 이름 80자 이내, 선택 키 `summary` 에 한 줄 소개 300자 이내). 담을 만하다고 판단될 때만 1개",
    "web": "웹에서 검색해 확인해 볼 질문 하나(값은 검색 질문 한 문장, 기록은 바뀌지 않음). 기록과 자료만으로는 알 수 없어 웹에서 사실을 확인해야 할 때만, 한 답에 최대 1개. 사람이 [찾아보기]를 눌러야 웹 조사가 돕니다",
}


def _kind_help(k: str) -> str:
    """제안 종류 설명. 칸을 통째로 바꾸는 종류는 글자 수 상한(`cowork.VALUE_MAX`)을 붙인다: 넘는 제안은 정리 때 버려진다."""
    text = KIND_HELP.get(k, "")
    if k in cowork.REPLACE_KINDS and k not in ("field", "stage"):
        text = f"{text} (새 값은 {cowork.VALUE_MAX}자 이내. 넘으면 제안이 버려집니다)"
    return text


def _kinds_text(code: str, target=None) -> str:
    kinds = cowork.kinds_of(code, target)
    if not kinds:
        return "없음 (이 기록에는 제안을 붙이지 말고 글로만 답하세요)"
    return "\n" + "\n".join(f"   - `{k}`({cowork.suggestion_label(k, code)}): {_kind_help(k)}" if _kind_help(k) else f"   - `{k}`({cowork.suggestion_label(k, code)})" for k in kinds)


def _chat_materials(db: Session, thread: AIThread, target, recent: list) -> list[materials.Info]:
    """이 대화가 읽을 리서치 자료 몇 건: 이 기록에 붙인 것, 사업 방향·사업 모델은 기록과 마지막 질문에 맞는 것도 (`ontology.MATERIAL_CHAT_AUTO`)."""
    code = thread.target_type
    if code not in ontology.MATERIAL_TARGETS:
        return []
    auto = code in ontology.MATERIAL_CHAT_AUTO
    asked = next((m.content or "" for m in reversed(recent) if m.role == "user"), "")
    return materials.for_ai(db, code, target.id, materials.text_of(code, target) + "\n" + asked if auto else "", limit=materials.AI_LIMIT if auto else 0)


def _chat(db: Session, input: dict, runner: ClaudeRunner, settings: Settings) -> str:
    thread = db.get(AIThread, input.get("thread_id"))
    if thread is None:
        return "deleted"
    target = cowork.get_target(db, thread.target_type, thread.target_id, thread.target_item)
    if target is None:
        return "deleted"
    ctx = cowork.build_context(db, KnowledgeMirror(settings.knowledge_dir), target)
    # 웹 조사 메모(role "web")는 대화 구역에 넣지 않는다: 웹 조사 메모 구역(`cowork.web_memos`)에 따로 있다
    recent = list(db.scalars(select(AIMessage).where(AIMessage.thread_id == thread.id, AIMessage.role != "web")
                             .order_by(AIMessage.id.desc()).limit(cowork.HISTORY_LIMIT)))[::-1]
    conversation = "\n\n".join(f"[{ROLE_LABELS.get(m.role, m.role)}]\n{_safe(m.content or '')}" for m in recent)
    found = _chat_materials(db, thread, target, recent)
    material_text, material_ids = materials.prompt_block(found), {m.id for m in found}
    prompt = load_prompt(
        "cowork_chat", research_materials=material_text, today=date.today().isoformat(), instructions=_safe(ctx.instructions), strategies=_safe(ctx.strategies),
        record=_safe(ctx.record), files=_safe(ctx.files), web=_safe(cowork.web_memos(thread)) or "(웹 조사 메모 없음)", conversation=conversation or "(없음)",
        suggest_kinds=_kinds_text(thread.target_type, target), status_codes=", ".join(f"`{c}`({n})" for c, n in cowork.status_codes(thread.target_type).items()),
    )
    tid, code, target_id, item, job_id, bind = thread.id, thread.target_type, thread.target_id, thread.target_item, input.get("_job_id"), db.get_bind()
    asker = next((m.user_id for m in reversed(recent) if m.role == "user"), None)
    # 근거 확인 원문에는 본문을 확인한 자료만 넣는다 (웹 메모의 열지 못한 사실과 같은 규칙: 확인하지 않은 글로 "근거 확인됨"이 되지 않게)
    source, said = ctx.source + "\n" + cowork.web_evidence(thread) + "\n" + "\n".join(m.text for m in found if m.proven), "\n".join(m.content or "" for m in recent if m.role == "user")
    basis_rev = cowork.basis_rev(target)  # AI가 읽은 때의 기록: 반영할 때 그 뒤 바뀌었으면 막는다 (리서치 항목은 고치지 않아 "")
    db.rollback()  # 긴 실행 동안 읽기 트랜잭션을 잡지 않는다
    text = _chat_answer(runner, prompt, bind, job_id, settings.ai_timeout_s, allowed_tools=NO_TOOLS).strip()
    answer, raw = split_answer(text)
    if not answer:
        raise ClaudeError("bad_output", "AI 답변이 비어 있어요.")
    thread = db.get(AIThread, tid)
    if thread is None:
        return "deleted"
    if thread.active_job_id != job_id:
        return "superseded"
    cowork.supersede(db, thread)
    moved = (thread.target_type, thread.target_id, thread.target_item) != (code, target_id, item)  # 답을 쓰는 동안 과제로 옮겨졌다: 옛 대상의 제안은 붙이지 않는다
    target = None if moved else cowork.get_target(db, code, target_id, item)
    db.add(AIMessage(thread_id=tid, role="assistant", content=answer, user_id=asker,
                     suggestions=[] if target is None else materials.mark_suggestions(cowork.clean_suggestions(raw, code, source, said, basis_rev, target), answer, found)))
    thread.active_job_id = None
    cited = [i for i in materials.cited_ids(answer) if i in material_ids]
    if cited and target is not None:
        materials.record_citations(db, code, target_id, {i: ["AI 대화"] for i in cited}, merge=True)
    db.commit()
    return answer


HANDLERS["cowork_chat"] = _chat
