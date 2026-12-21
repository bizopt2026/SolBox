"""계약서 읽기 (`contract_extract`, 2026-12-21): 올린 계약서의 글로 계약 기록의 기본 항목을 채우고 특이사항을 요약한다.

글 길은 도구 없이 글을 프롬프트에 넣고, 파일 길(스캔 PDF·사진)은 작업 폴더 안만 읽는 Read 로 Claude CLI 가 파일을 직접 본다. 결과는 작업 결과에 초안으로만 남고, 사람이 확인 화면에서 고쳐 저장해야 계약 기록이 생긴다.
읽은 글은 성공·실패와 상관없이 작업이 끝나면 지운다. 오류 글·로그에 계약서 본문을 넣지 않는다. 규칙은 `app/contract_upload.py` 한 곳이다."""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app import contract_upload as cu
from app.ai.parsing import parse_json_output
from app.ai.runner import ClaudeError, ClaudeRunner
from app.ai.tasks import BAD_OUTPUT_MESSAGE, HANDLERS
from app.config import Settings


def _run_quiet(db: Session, runner: ClaudeRunner, prompt: str, settings: Settings, cwd=None) -> cu.ExtractOut:
    """`tasks.run_json` 과 같되 (형식 오류면 한 번 더) 형식 오류 글을 로그·작업 오류에 남기지 않는다:
    검증 오류 글에는 AI 답의 일부(계약서에서 뽑은 값)가 들어가기 때문이다. 오류 글은 늘 `BAD_OUTPUT_MESSAGE` 하나다."""
    for _attempt in (1, 2):
        db.rollback()
        if cwd is None:
            text = runner.run(prompt, allowed_tools=(), timeout_s=settings.ai_timeout_s)
        else:  # 파일 길: 작업 폴더 안의 Read 만 (`file_scope`)
            text = runner.run(prompt, allowed_tools=("Read",), timeout_s=settings.ai_timeout_s, cwd=cwd, file_scope=True)
        try:
            return parse_json_output(text, cu.ExtractOut)
        except ClaudeError as e:
            if e.kind != "bad_output":
                raise
    raise ClaudeError("bad_output", BAD_OUTPUT_MESSAGE)


def _extract(db: Session, job_input: dict, runner: ClaudeRunner, settings: Settings) -> str:
    try:
        if job_input.get("work_dir"):
            doc = cu.doc_path(settings, job_input.get("work_dir"), job_input.get("doc"))
            if doc is None or not doc.is_file():
                raise ClaudeError("unknown", cu.TEXT_GONE)
            out = _run_quiet(db, runner, cu.build_file_prompt(doc.name), settings, cwd=doc.parent)
        else:
            path = cu.text_path(settings, job_input.get("text_file"))
            if path is None or not path.is_file():
                raise ClaudeError("unknown", cu.TEXT_GONE)
            out = _run_quiet(db, runner, cu.build_prompt(path.read_text(encoding="utf-8"), bool(job_input.get("cut"))), settings)
    finally:
        cu.discard_input(settings, job_input)
    return json.dumps(cu.clean(out), ensure_ascii=False)


HANDLERS[cu.KIND] = _extract
