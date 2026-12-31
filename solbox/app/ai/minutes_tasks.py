"""받은 메모(전사록) → 회의록 저장 작업 (`memo_minutes`). 규칙은 `app/minutes.py` 한 곳: 여기는 정리를 돌리고 저장을 부르기만 한다.
메모 하나가 작업 하나라서 여러 건 중 하나가 실패해도 나머지는 저장된다."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app import minutes
from app.ai.runner import ClaudeRunner
from app.ai.tasks import HANDLERS, ActivityDraft, _structure_activity
from app.config import Settings


def _memo_minutes(db: Session, job_input: dict, runner: ClaudeRunner, settings: Settings) -> str:
    if minutes.still_wanted(db, job_input.get("memo_id"), job_input.get("_job_id")) is None:  # 그 사이 기록했거나 다시 눌렀다: AI 를 부르지 않는다
        return json.dumps({"skipped": True})
    draft = ActivityDraft.model_validate_json(_structure_activity(db, job_input, runner, settings))
    saved = minutes.save_minutes(db, job_input, draft)
    return json.dumps({"activity_id": saved} if saved is not None else {"skipped": True})


HANDLERS[minutes.KIND] = _memo_minutes
