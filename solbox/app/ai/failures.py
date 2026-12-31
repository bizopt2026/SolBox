"""관리 › 시스템 "최근 AI 오류" 줄: 아직 해결되지 않은 실패 가운데 가장 최근 것 (사용자 결정 2026-12-30).

해결 = 같은 작업이 나중에 성공함. 같은 작업 = 종류 + 대상 기록이다 ("다시 시도"는 새 `AIJob` 을 만들지만 입력의 기록 번호가 같아 옛 실패와 이어진다).
종류만 보면 A 보고서의 실패가 B 보고서의 성공에 가려지므로 대상까지 본다. 다만
- 구성안 한 장 다시 쓰기는 제안 건 + 장 번호로 본다 (3번 장의 실패가 5번 장의 성공에 가려지지 않게).
- 주간 조사는 매주 새 보고서를 만들므로 분야 조사는 분야로, 발굴 방향 제안은 종류로 본다 (지난주 실패가 이번 주 성공 뒤에도 남지 않게).
- 돌아갈 기록이 없는 작업(메모 글 정리, 계약서 읽기, 주제 추천, 테마 찾기 등 `RECORDS` 에 없는 종류)은 종류로 본다.
- 대상 기록이 지워졌거나 끝나 다시 할 수 없으면 해결할 길이 없으므로 보이지 않는다.
- 관리자가 "확인함"을 누른 실패는 그 작업 번호만 `app_settings` 에 적어 두고 보이지 않는다. 같은 작업이 또 실패하면 새 번호라 다시 보인다 (사용자 요청 2026-12-31).
실패 기록(`ai_jobs`)은 읽기만 하고 바꾸지 않는다: 관리 › AI 작업에는 그대로 남는다."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import alignment, ontology
from app.models import BM, AIJob, AIThread, AppSetting, Intake, Memo, Opportunity, Proposal, Report, ResearchReport, Solution

AREA_KIND = "research_area"
SLIDE_KIND = "proposal_slide"
SEEN_KEY = "ai_failures_seen"  # app_settings: 관리자가 "확인함"을 누른 실패 작업 번호 목록

# 작업 종류 → (작업 입력에서 대상 번호가 든 칸, 그 번호의 기록). 여기에 없는 종류는 종류 하나를 같은 작업으로 본다.
RECORDS = {
    **dict.fromkeys(("proposal_directions", "proposal_chat", "proposal_outline", SLIDE_KIND), ("proposal_id", Proposal)),
    **dict.fromkeys(("report_summary", "report_plan", "report_chat", "report_notes"), ("report_id", Report)),
    **dict.fromkeys((AREA_KIND, "research_question"), ("report_id", ResearchReport)),
    **dict.fromkeys(("cowork_chat", "cowork_web"), ("thread_id", AIThread)),
    **dict.fromkeys(("solution_draft", "dept_opp_for_solution"), ("solution_id", Solution)),
    "intake_analyze": ("intake_id", Intake),
    "opportunity_review": ("opportunity_id", Opportunity),
    "bm_ideas": ("bm_id", BM),
    "memo_minutes": ("memo_id", Memo),
}


def _target_columns(kind: str) -> list:
    if kind == alignment.KIND:  # 대상이 여러 유형이라 유형 코드와 번호로 가린다
        return [AIJob.input["target_type"].as_string(), AIJob.input["target_id"].as_integer()]
    if kind == SLIDE_KIND:  # 장 번호가 없는 줄은 None 으로 남아 다른 장과 섞이지 않는다
        return [AIJob.input["proposal_id"].as_integer(), AIJob.input["index"].as_integer()]
    return [AIJob.input[RECORDS[kind][0]].as_integer()] if kind in RECORDS else []


def _closed(db: Session, kind: str, target: tuple) -> bool:
    """대상 기록이 지워졌거나 끝나서 그 작업을 다시 할 수 없는가. 대상을 알 수 없는 작업은 아니라고 본다 (실패를 숨기지 않는다)."""
    if not target or target[0] is None:
        return False
    if kind == alignment.KIND:
        model = alignment.MODELS.get(target[0])
        obj = db.get(model, target[1]) if model is not None else None
        return obj is None or not alignment.is_target(obj)
    obj = db.get(RECORDS[kind][1], target[0])
    if kind == SLIDE_KIND and obj is not None and target[1] is not None:  # 구성안이 짧아져 그 장이 없으면 다시 쓸 수 없다
        return target[1] >= len((obj.outline or {}).get("slides") or [])
    if isinstance(obj, Memo):  # 원문만 보관했거나 "기록 안 함"으로 옮겼으면 다시 할 일이 없다
        return obj.record_job_id is None
    if isinstance(obj, Intake):
        return obj.status in ("applied", "discarded")
    if isinstance(obj, Report):
        return obj.status == ontology.REPORT_STATUS_CONFIRMED
    return obj is None


def _open_failures(db: Session, kind: str) -> list[int]:
    """이 종류에서 같은 작업마다 마지막으로 끝난 것이 실패인 작업의 번호. 대기·진행 중인 다시 시도는 아직 해결이 아니다."""
    rows = db.execute(select(AIJob.id, AIJob.status, *_target_columns(kind))
                      .where(AIJob.kind == kind, AIJob.status.in_((ontology.JOB_DONE, ontology.JOB_FAILED))).order_by(AIJob.id)).all()
    areas = {rid: area for rid, area in db.execute(select(ResearchReport.id, ResearchReport.area))} if kind == AREA_KIND else {}
    last: dict[tuple, tuple] = {}
    for job_id, status, *found in rows:
        target = tuple(found)
        same = (areas[target[0]],) if target and target[0] in areas else target
        last[same] = (job_id, status, target)
    return [job_id for job_id, status, target in last.values() if status == ontology.JOB_FAILED and not _closed(db, kind, target)]


def _seen(db: Session) -> set[int]:
    row = db.get(AppSetting, SEEN_KEY)
    return set(row.value) if row is not None and isinstance(row.value, list) else set()


def mark_seen(db: Session, job_id: int) -> bool:
    """이 실패를 확인한 것으로 적는다 (여러 번 눌러도 같다). 실패한 작업이 아니면 False. 작업 줄은 바꾸지 않는다."""
    for attempt in (1, 2):
        job = db.get(AIJob, job_id)
        if job is None or job.status != ontology.JOB_FAILED:
            return False
        value = sorted(_seen(db) | {job_id})
        row = db.get(AppSetting, SEEN_KEY)
        if row is None:
            db.add(AppSetting(key=SEEN_KEY, value=value))
        else:
            row.value = value
        try:
            db.commit()
            return True
        except IntegrityError:  # 처음 누르는 두 요청이 겹쳐 줄이 막 생겼다: 다시 읽고 더한다
            db.rollback()
            if attempt == 2:
                raise
    return False


def latest_unresolved(db: Session, skip: tuple[str, ...] = ()) -> AIJob | None:
    """해결되지 않았고 "확인함"도 누르지 않은 실패 중 가장 최근 작업. `skip` 의 종류는 보지 않는다. 질의 수는 실패한 적이 있는 종류 수와 아직 열린 실패 수만큼이다."""
    kinds = db.scalars(select(AIJob.kind).where(AIJob.status == ontology.JOB_FAILED, AIJob.kind.not_in(skip)).distinct()).all()
    seen = _seen(db)
    found = [job_id for kind in kinds for job_id in _open_failures(db, kind) if job_id not in seen]
    return db.get(AIJob, max(found)) if found else None
