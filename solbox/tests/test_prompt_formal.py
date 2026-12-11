"""AI 지시문·보고서 파일 글은 격식체다 (`solbox/CLAUDE.md` 말투 규칙: 화면만 "-어요/-해요").

화면 말투를 "-어요" 로 통일할 때(2026-12-02) 프롬프트에 들어가는 자리 글·보고 기본 문장까지 바뀐 회귀를 막는다.
"""
import re
from pathlib import Path

import pytest

from app import cowork, reports
from app.ai import proposal_tasks

APP = Path(__file__).resolve().parents[1] / "app"
# 해요체 끝말 ("…없어요", "…이에요", "…돼요"). 시키는 말 "…하세요" 는 프롬프트에서도 쓰므로 보지 않는다.
INFORMAL = re.compile(r"(?:어요|아요|해요|예요|에요|돼요|봐요|줘요|워요|져요|겨요|려요|쳐요|켜요|혀요|여요)(?![가-힣])")


@pytest.mark.parametrize("path", sorted([*(APP / "ai" / "prompts").glob("*.md"), *(APP / "ai" / "skills").glob("*.md")]), ids=lambda p: p.name)
def test_prompt_files_are_formal(path):
    bad = [line for line in path.read_text(encoding="utf-8").splitlines() if INFORMAL.search(line)]
    assert not bad, bad


def test_prompt_side_constants_are_formal():
    for text in (cowork.WEB_CUT_NOTE, proposal_tasks.INVEST_SLIDE_RULE, proposal_tasks.DIRECTIONS_TYPE_RULE):
        assert not INFORMAL.search(text), text


def test_report_default_notes_are_formal():
    """기본 문장은 AI 지시문("기본 문장")과 보고서 파일에 그대로 들어간다."""
    empty = reports.default_notes({"kpis": {}}, [], [])
    full = reports.default_notes({
        "kpis": {"activities": 3, "activities_prev": 1, "won": 1, "opportunities_new": 2, "followups_overdue": 1, "followups_done": 2,
                 "proposals_new": 1, "decks_built": 1, "activities_by_kind": {"meeting": 3}},
        "activities": [{"customers": ["가나"]}], "opportunities": [{"new": True}], "proposals": [{}],
    }, [], [])
    for notes in (empty, full):
        for key, lines in notes.items():
            for line in lines:
                assert not INFORMAL.search(line) and re.search(r"다(?:\([^)]*\))?\.$", line), (key, line)


def test_old_informal_default_notes_still_count_as_default():
    """12-02 ~ 12-11 에 확정한 보고에는 기본 문장이 "-어요" 꼴로 남아 있다. "보고 문구 다시 쓰기"는 그 구역도 기본 문장 그대로로 보아 바꾼다."""
    from app.models import Report

    defaults = reports.default_notes({"kpis": {"activities": 3}}, [], [])
    old = {k: [reports.legacy_default_line(x) for x in v] for k, v in defaults.items()}
    assert old["kpi"] == ["활동 기록 3건(지난 기간 대비 +3), 수주 0건, 새 영업기회 0건이에요."]
    assert old["check"] == ["처음 보고이거나 지난 계획이 없어 점검할 항목이 없어요."]
    edited = {**old, "kpi": ["사람이 고친 문구입니다."]}
    assert set(reports.rewritable_note_keys(Report(section_notes=old), defaults)) == set(reports.NOTE_KEYS)
    assert set(reports.rewritable_note_keys(Report(section_notes=defaults), defaults)) == set(reports.NOTE_KEYS)
    assert "kpi" not in reports.rewritable_note_keys(Report(section_notes=edited), defaults)
