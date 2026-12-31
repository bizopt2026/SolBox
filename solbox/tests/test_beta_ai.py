"""베타 AI (2026-11-26): 구성안 AI 검토 단계와 핵심 요약·왜 우리인가 장.

구성안을 만든 뒤 두 번째 AI(도구 없음)가 초안을 검토해 고친다. 초안에 없는 숫자를 넣거나 실패하면 초안을 그대로 쓴다.
`tests/conftest.py` 의 `settings` 는 검토를 끈다 (기존 시험이 마지막 호출을 구성안 프롬프트로 본다). 이 파일은 켜고 돈다."""

import copy
import json
from pathlib import Path

import pytest

from app.ai.queue import process_next
from app.config import load_settings
from app import checks, materials
from app.ai.proposal_tasks import ReviewedOutline
from app.ai.review_merge import merge_review
from app.proposals import NO_SOURCE_NOTE, accept_review, review_changes
from tests.conftest import refining_proposal, sample_outline

ROOT = Path(__file__).resolve().parents[1]
REVIEW_MARK = "검토자입니다"


def _draft():
    """clean_outline 을 거친 모양의 초안 (필요한 키만)."""
    return {"title": "제안", "slides": [
        {"kind": "cover", "title": "제안", "sources": [], "needs_check": []},
        {"kind": "bullets", "title": "과제", "bullets": ["전력비 12% 증가"], "sources": ["customers/1.md"], "needs_check": ["증가율 출처 확인"]},
        {"kind": "kpi", "title": "효과", "kpis": [{"value": "30", "unit": "%", "label": "절감", "note": ""}], "sources": ["solutions/1/card.md"], "needs_check": []},
        {"kind": "closing", "title": "마무리", "bullets": [], "sources": [], "needs_check": []},
    ]}


def _reviewed(draft):
    r = copy.deepcopy(draft)
    r["slides"].insert(1, {"kind": "bullets", "title": "핵심 요약", "bullets": ["과제: 전력비 12% 증가", "효과: 30% 절감"], "sources": [], "needs_check": []})
    return r


def test_accept_review_keeps_draft_facts():
    draft = _draft()
    out, why = accept_review(draft, _reviewed(draft))
    assert why == "" and [s["title"] for s in out["slides"]] == ["제안", "핵심 요약", "과제", "효과", "마무리"]
    assert out["slides"][1]["needs_check"] == [NO_SOURCE_NOTE]  # 근거 없는 내용 장에는 늘 확인 항목
    assert all(s["checked"] == [] for s in out["slides"])


@pytest.mark.parametrize("text", ["효과: 35% 절감", "효과: 30% 절감, 투자 회수 6개월", "효과: 1,200만원 절감"])
def test_accept_review_rejects_new_numbers(text):
    draft = _draft()
    reviewed = _reviewed(draft)
    reviewed["slides"][1]["bullets"][1] = text
    out, why = accept_review(draft, reviewed)
    assert out is None and "초안에 없는 숫자" in why


def test_accept_review_allows_counting_words_and_number_formats():
    draft = _draft()
    draft["slides"][2]["kpis"][0]["value"] = "1,200.0"
    reviewed = _reviewed(draft)
    reviewed["slides"][1]["title"] = "3가지로 정리한 4단계 제안"
    reviewed["slides"][1]["bullets"][1] = "효과: 1200 절감"
    assert accept_review(draft, reviewed)[1] == ""


def test_accept_review_restores_dropped_checks_and_filters_sources():
    draft = _draft()
    reviewed = _reviewed(draft)
    reviewed["slides"][2]["needs_check"] = []  # 같은 제목의 장에서 빠뜨림
    reviewed["slides"][2]["sources"] = ["customers/1.md", "solutions/9/card.md"]  # 초안에 없던 경로
    reviewed["slides"][3]["title"] = "기대 효과"
    out, why = accept_review(draft, reviewed)
    assert why == ""
    assert out["slides"][2]["needs_check"] == ["증가율 출처 확인"] and out["slides"][2]["sources"] == ["customers/1.md"]
    reviewed = _reviewed(draft)
    reviewed["slides"][2]["title"] = "이름이 바뀐 과제 장"
    reviewed["slides"][2]["needs_check"] = []
    out, _ = accept_review(draft, reviewed)
    assert "증가율 출처 확인" in [c for s in out["slides"] for c in s["needs_check"]]  # 제목이 바뀌어도 가까운 본문 장에 되돌린다


def test_review_changes_trims():
    assert review_changes(["", " 가 ", "가", "나" * 300] + [f"고침 {i}" for i in range(20)]) == ["가", "나" * 200] + [f"고침 {i}" for i in range(6)]


# ---------------------------------------------------------------- 작업 흐름

def _run(app, settings, db, p, fake_claude, review_answer):
    settings.proposal_review = True
    fake_claude.set(mode="ok", result=json.dumps(sample_outline(8), ensure_ascii=False), by_prompt=[[REVIEW_MARK, review_answer]])
    process_next(app.state.session_factory, app.state.runner, settings)
    db.refresh(p)
    return fake_claude.calls()


def _start(user_client, p):
    assert user_client.post(f"/proposals/{p.id}/outline", data={"instruction": ""}).status_code in (200, 303)


def test_review_applied(app, user_client, db, settings, fake_claude):
    p = refining_proposal(db, settings)
    _start(user_client, p)
    reviewed = sample_outline(8)
    reviewed["slides"].insert(1, {"kind": "bullets", "title": "핵심 요약", "key_message": "전력비를 줄입니다.", "bullets": ["과제: 전력비 증가", "제안: 자동 제어"]})
    reviewed["slides"].pop(-2)
    reviewed["changes"] = ["핵심 요약 장을 표지 뒤에 더했습니다.", ""]
    calls = _run(app, settings, db, p, fake_claude, json.dumps(reviewed, ensure_ascii=False))
    assert len(calls) == 2 and REVIEW_MARK not in calls[0]["stdin"] and REVIEW_MARK in calls[1]["stdin"]
    argv = calls[1]["argv"]
    assert argv[argv.index("--tools") + 1] == ""  # 검토는 도구 없이 초안 글만 본다
    assert '"title": "고객 현황과 과제"' in calls[1]["stdin"] and "<<<MATERIAL" in calls[1]["stdin"]
    assert p.status == "outlined" and p.active_job_id is None
    assert p.outline["slides"][1]["title"] == "핵심 요약" and len(p.outline["slides"]) == 8
    assert p.outline["review"] == {"status": "applied", "changes": ["핵심 요약 장을 표지 뒤에 더했습니다."]}
    page = user_client.get(f"/proposals/{p.id}").text
    assert "AI 검토에서 고친 점 1가지" in page and "핵심 요약 장을 표지 뒤에 더했습니다." in page


def test_review_with_new_number_falls_back_to_draft(app, user_client, db, settings, fake_claude):
    p = refining_proposal(db, settings)
    _start(user_client, p)
    reviewed = sample_outline(8)
    reviewed["slides"][1]["bullets"] = ["전력비 25% 증가", "노후 설비"]
    reviewed["changes"] = ["수치를 더했습니다."]
    _run(app, settings, db, p, fake_claude, json.dumps(reviewed, ensure_ascii=False))
    assert p.status == "outlined" and p.outline["slides"][1]["bullets"] == ["전력비 증가", "노후 설비"]
    assert p.outline["review"] == {"status": "rejected", "changes": []}
    assert "초안을 그대로 두었어요 (검토가 규칙을 어겼어요)" in user_client.get(f"/proposals/{p.id}").text


def test_broken_review_does_not_fail_the_job(app, user_client, db, settings, fake_claude):
    p = refining_proposal(db, settings)
    _start(user_client, p)
    calls = _run(app, settings, db, p, fake_claude, "JSON 이 아닌 답")
    assert len(calls) == 3  # 구성안 1 + 검토 2 (형식 오류는 한 번 다시)
    assert p.status == "outlined" and len(p.outline["slides"]) == 8 and p.outline["review"] == {"status": "failed", "changes": []}
    assert "초안을 그대로 두었어요." in user_client.get(f"/proposals/{p.id}").text


def test_review_off_makes_one_call(app, user_client, db, settings, fake_claude):
    p = refining_proposal(db, settings)
    _start(user_client, p)
    fake_claude.set(mode="ok", result=json.dumps(sample_outline(8), ensure_ascii=False))
    process_next(app.state.session_factory, app.state.runner, settings)
    db.refresh(p)
    assert len(fake_claude.calls()) == 1 and "review" not in p.outline
    assert "AI 검토" not in user_client.get(f"/proposals/{p.id}").text


def test_review_notes_survive_slide_edit_save(app, user_client, db, settings, fake_claude):
    p = refining_proposal(db, settings)
    _start(user_client, p)
    reviewed = sample_outline(8)
    reviewed["changes"] = ["제목을 결론으로 바꿨습니다."]
    _run(app, settings, db, p, fake_claude, json.dumps(reviewed, ensure_ascii=False))
    from app.proposals import save_outline  # noqa: PLC0415
    save_outline(db, p, p.outline["slides"][:-1])
    db.refresh(p)
    assert p.outline["review"]["changes"] == ["제목을 결론으로 바꿨습니다."]


# ---------------------------------------------------------------- 고친 장만 받기 (2026-12-31)

def _as_changes(draft, reviewed, order):
    """전체를 다시 쓴 검토본을 고친 장만 적은 답으로: `order` 는 장마다 초안 번호(그대로) 또는 [번호들](고침·새 장)."""
    kept = {n for x in order for n in ([x] if isinstance(x, int) else x)}
    return {"title": reviewed["title"], "changes": reviewed.get("changes", []), "removed": [n for n in range(1, len(draft["slides"]) + 1) if n not in kept],
            "slides": [{"keep": x} if isinstance(x, int) else {"draft": x, **s} for x, s in zip(order, reviewed["slides"])]}


def _edit(outline, how):
    """(전체를 다시 쓴 검토본, 장마다의 바탕)"""
    r, order = copy.deepcopy(outline), list(range(1, len(outline["slides"]) + 1))
    s = r["slides"]
    if how == "title":
        s[2]["title"], order[2] = "손으로 하던 일을 자동으로 바꿉니다", [3]
    elif how == "move":
        s.insert(2, s.pop(4)), order.insert(2, order.pop(4))
    elif how == "new":
        s.insert(1, {"kind": "bullets", "title": "핵심 요약", "bullets": ["과제: 전력비 증가", "제안: 자동 제어"]}), order.insert(1, [])
    elif how == "merge":
        s[5]["bullets"] += s.pop(6)["bullets"]
        order[5:7] = [[6, 7]]
    elif how == "remove":
        s.pop(5), order.pop(5)
    return {**r, "changes": ["고쳤습니다."]}, order


@pytest.mark.parametrize("how", ["same", "title", "move", "new", "merge", "remove"])
def test_changed_slides_only_give_the_same_outline(app, user_client, db, settings, fake_claude, how):
    """고친 장만 적은 답과 전체를 다시 쓴 답의 결과가 같다 (받는 규칙까지 거친 뒤에)."""
    draft = sample_outline(9 if how in ("merge", "remove") else 8)
    draft["slides"][1]["needs_check"] = ["증가율 출처 확인"]
    reviewed, order = _edit(draft, how)
    got = []
    whole = {**_as_changes(draft, reviewed, order), "slides": [{**s, "draft": [x] if isinstance(x, int) else x} for x, s in zip(order, reviewed["slides"])]}
    for answer in (whole if len(order) < len(draft["slides"]) else reviewed, _as_changes(draft, reviewed, order)):
        p = refining_proposal(db, settings)
        _start(user_client, p)
        settings.proposal_review = True
        fake_claude.set(mode="ok", result=json.dumps(draft, ensure_ascii=False), by_prompt=[[REVIEW_MARK, json.dumps(answer, ensure_ascii=False)]])
        process_next(app.state.session_factory, app.state.runner, settings)
        db.refresh(p)
        got.append({k: v for k, v in p.outline.items() if k in ("title", "slides", "review", "sections")})
    assert got[0] == got[1] and got[1]["review"] == {"status": "applied", "changes": ["고쳤습니다."]}
    assert "증가율 출처 확인" in got[1]["slides"][2 if how == "new" else 1]["needs_check"]


@pytest.mark.parametrize("slides, removed, why", [
    ([{"keep": 1}, {"keep": 2}, {"keep": 9}, {"keep": 4}], [3], "초안에 없는"),
    ([{"keep": 0}, {"keep": 1}, {"keep": 2}, {"keep": 3}, {"keep": 4}], [], "초안에 없는"),
    ([{"keep": 1}, {"keep": 2}, {"keep": 2}, {"keep": 3}, {"keep": 4}], [], "겹친"),
    ([{"keep": 1}, {"draft": [2, 3], "kind": "bullets", "title": "합침"}, {"keep": 3}, {"keep": 4}], [], "겹친"),
    ([{"keep": 1}, {"keep": 2}, {"keep": 3}, {"keep": 4}], [3], "겹친"),
    ([{"keep": 1}, {"keep": 2}, {"keep": 4}], [], "적지 않은 장"),
    ([{"keep": 1}, {"title": "내용 없음"}, {"keep": 2}, {"keep": 3}, {"keep": 4}], [], "본문이 없어요"),
])
def test_unclear_numbers_keep_the_draft(slides, removed, why):
    out, told = merge_review(_draft(), ReviewedOutline.model_validate({"slides": slides, "removed": removed}))
    assert out is None and why in told


def test_unclear_review_saves_the_draft(app, user_client, db, settings, fake_claude):
    p = refining_proposal(db, settings)
    _start(user_client, p)
    calls = _run(app, settings, db, p, fake_claude, json.dumps({"slides": [{"keep": 1}, {"keep": 1}]}))
    assert len(calls) == 2 and p.status == "outlined" and len(p.outline["slides"]) == 8 and p.outline["review"] == {"status": "rejected", "changes": []}
    assert '{"no": 1, "kind": "cover"' in calls[1]["stdin"]


def test_changed_slide_still_follows_the_rules(app, user_client, db, settings, fake_claude):
    """고친 장에 초안에 없는 숫자가 있으면 지금처럼 검토를 버린다."""
    p = refining_proposal(db, settings)
    _start(user_client, p)
    answer = {"slides": [{"keep": 1}, {"draft": [2], "kind": "bullets", "title": "전력비 25% 증가", "bullets": ["노후 설비"]}, *({"keep": n} for n in range(3, 9))]}
    _run(app, settings, db, p, fake_claude, json.dumps(answer, ensure_ascii=False))
    assert p.outline["review"]["status"] == "rejected" and p.outline["slides"][1]["title"] == "고객 현황과 과제"


# ---------------------------------------------------------------- 꼴이 조금 다른 답: 장의 내용이 사라지지 않는다

RICH = {"title": "제안", "slides": [
    {"kind": "cover", "title": "제안", "sources": [], "needs_check": []},
    {"kind": "bullets", "variant": "icon_cards", "title": "과제", "subtitle": "세 곳을 봤습니다", "key_message": "늘었습니다", "bullets": ["전력: 늘었습니다", "설비: 오래됐습니다", "기록: 없습니다"], "remains": ["요금", "", "늦음"], "icons": ["zap", "wrench", "gauge"],
     "sources": ["customers/1.md"], "needs_check": ["증가율 출처 확인"]},
    {"kind": "table", "title": "비교", "columns": ["항목", "가", "나"], "rows": [["값", "낮음", "높음"], ["기간", "짧음", "긺"]], "center": "가", "sources": ["solutions/1/card.md"], "needs_check": ["표 확인"]},
    {"kind": "steps", "variant": "roadmap", "title": "일정", "steps": [{"name": "진단", "detail": "봅니다", "tasks": ["잰다"], "output": "기록"}, {"name": "설치", "detail": "답니다", "tasks": ["단다"], "output": "사진"}], "sources": ["solutions/2/card.md"], "needs_check": []},
    {"kind": "closing", "variant": "dark", "title": "다음 단계", "bullets": ["진단: 1주"], "how": ["함께 봅니다"], "sources": [], "needs_check": []}]}


def _merge(*slides, **kw):
    out, why = merge_review(RICH, ReviewedOutline.model_validate({"slides": list(slides), **kw}))
    return [s.model_dump() for s in out.slides] if out else why


def _plain(slide):
    return {k: v for k, v in slide.items() if v not in ("", [], None)}


@pytest.mark.parametrize("third", [{"keep": 3}, {"no": 3}, {"draft": [3]}, {"keep": 3, "kind": "table"}, {"keep": 3, "title": "새 제목"}, {"keep": 3, "kind": "bullets", "title": "새 제목", "section": "비교"}])
def test_keep_without_body_is_the_draft_slide(third):
    got = _merge({"keep": 1}, {"keep": 2}, third, {"keep": 4}, {"keep": 5})
    assert [_plain(s) for s in got] == [_plain(s) for s in RICH["slides"]]


@pytest.mark.parametrize("ref", [{"draft": [3]}, {"draft": 3}, {"keep": 3, "columns": ["항목", "가", "나"]}, {"no": 3}])
def test_missing_fields_are_filled_from_the_same_slide(ref):
    got = _merge({"keep": 1}, {"keep": 2}, {**ref, "title": "가가 낫습니다", "kind": "table"}, {"keep": 4}, {"keep": 5})[2]
    assert _plain(got) == {**_plain(RICH["slides"][2]), "title": "가가 낫습니다"}


def test_empty_value_is_on_purpose():
    got = _merge({"keep": 1}, {"draft": [2], "kind": "bullets", "title": "과제", "key_message": "", "remains": []}, {"keep": 3}, {"keep": 4}, {"keep": 5})[1]
    assert got["key_message"] == "" and got["remains"] == [] and got["subtitle"] == "세 곳을 봤습니다" and len(got["bullets"]) == 3


def test_changed_kind_or_variant_is_never_mixed_with_the_old_fields():
    two = {"kind": "two_column", "title": "과제", "left": ["가"], "right": ["나"]}
    got = _merge({"keep": 1}, {"draft": [2], **two}, {"keep": 3}, {"keep": 4}, {"keep": 5})[1]
    assert got["bullets"] == [] and got["remains"] == [] and got["subtitle"] == "" and got["left"] == ["가"]
    assert "본문이 없어요" in _merge({"keep": 1}, {"draft": [2], "kind": "two_column", "title": "과제"}, {"keep": 3}, {"keep": 4}, {"keep": 5})
    assert "본문이 없어요" in _merge({"keep": 1}, {"draft": [2], "variant": "split_causes"}, {"keep": 3}, {"keep": 4}, {"keep": 5})
    assert "본문이 없어요" in _merge({"keep": 1}, {"draft": [], "kind": "bullets", "title": "핵심 요약"}, *({"keep": n} for n in range(2, 6)))
    assert "본문이 없어요" in _merge({"keep": 1}, {"draft": [2, 3], "kind": "bullets", "title": "합침"}, {"keep": 4}, {"keep": 5})
    assert "본문이 없어요" in _merge({"keep": 1}, {"draft": [2], "kind": "bullets", "bullets": []}, {"keep": 3}, {"keep": 4}, {"keep": 5})


def test_paired_fields_are_filled_only_when_the_lines_did_not_move():
    def second(bullets):
        return _merge({"keep": 1}, {"draft": [2], "bullets": bullets}, {"keep": 3}, {"keep": 4}, {"keep": 5})

    got = second(["전력: 해마다 늘었습니다", "설비: 오래됐습니다", "기록: 없습니다"])[1]
    assert got["remains"] == ["요금", "", "늦음"] and got["icons"] == ["zap", "wrench", "gauge"]
    assert "짝이 되는 칸" in second(["설비: 오래됐습니다", "전력: 늘었습니다", "기록: 없습니다"]) and "짝이 되는 칸" in second(["전력: 늘었습니다", "기록: 없습니다"])
    got = _merge({"keep": 1}, {"draft": [2], "bullets": ["전력: 늘었습니다", "기록: 없습니다"], "remains": ["요금", "늦음"]}, {"keep": 3}, {"keep": 4}, {"keep": 5})[1]
    assert got["icons"] == [] and got["remains"] == ["요금", "늦음"]


def test_steps_keep_the_parts_left_out():
    got = _merge({"keep": 1}, {"keep": 2}, {"keep": 3}, {"draft": [4], "steps": [{"name": "설치", "detail": "밤에 답니다"}, {"name": "점검", "detail": "봅니다", "output": ""}]}, {"keep": 5})[3]
    assert got["steps"] == [{"name": "설치", "detail": "밤에 답니다", "tasks": ["단다"], "output": "사진"}, {"name": "점검", "detail": "봅니다", "tasks": [], "output": ""}]


def test_table_with_only_one_side_changed_must_fit():
    assert "열 수" in _merge({"keep": 1}, {"keep": 2}, {"draft": [3], "columns": ["항목", "가"]}, {"keep": 4}, {"keep": 5})


def test_only_changed_slides_with_no_is_not_the_whole_outline():
    """바꾼 장만 `no` 를 달아 적은 답: 빠진 장이 있으므로 초안을 쓴다. 번호가 아예 없고 장이 줄어든 답도 같다."""
    assert "적지 않은 장이 3개" in _merge({**RICH["slides"][0], "no": 1}, {**RICH["slides"][2], "no": 3, "title": "새 제목"})
    assert "번호 없이" in _merge(RICH["slides"][0], RICH["slides"][2], RICH["slides"][4])
    got = _merge(*({**s, "no": n} for n, s in enumerate(RICH["slides"], 1)))
    assert [_plain(s) for s in got] == [_plain(s) for s in RICH["slides"]]
    assert len(_merge({"no": 1, "keep": 1}, {"no": 2, "draft": [], "kind": "bullets", "bullets": ["과제: 전력"]}, *({"no": n + 1, "keep": n} for n in range(2, 6)))) == 6  # 새 순서를 적은 `no` 는 보지 않는다


def test_sources_and_checks_follow_their_slide():
    """옮기고 제목을 바꾸며 출처와 확인할 점을 빠뜨려도 그 장에 되돌려 붙인다. 합친 장은 모두 모은다."""
    note = checks.material_unverified("가상", True)
    draft = copy.deepcopy(RICH)
    draft["slides"][2]["needs_check"] = [note]
    answer = {"slides": [{"keep": 1}, {"draft": [3], "kind": "table", "title": "가가 낫습니다", "columns": ["항목", "가"], "rows": [["값", "낮음"]]}, {"draft": [2, 4], "kind": "bullets", "title": "합침", "bullets": ["전력: 늘었습니다"]}, {"keep": 5}]}
    out, why = merge_review(draft, ReviewedOutline.model_validate(answer))
    accepted, why2 = accept_review(draft, {"title": "제안", "slides": [s.model_dump() for s in out.slides]})
    assert why == why2 == ""
    table, both = accepted["slides"][1:3]
    assert table["sources"] == ["solutions/1/card.md"] and table["needs_check"] == [note]
    assert both["sources"] == ["customers/1.md", "solutions/2/card.md"] and both["needs_check"] == ["증가율 출처 확인"]


def test_log_has_reasons_and_counts_only(app, user_client, db, settings, fake_claude, caplog):
    caplog.set_level("INFO")
    for answer in ({"slides": [{"keep": 1}, {"draft": [2], "title": "비밀 제목"}, *({"keep": n} for n in range(3, 9))]}, {"slides": [{"keep": 1}, {"draft": [2], "kind": "table", "title": "비밀 제목"}, *({"keep": n} for n in range(3, 9))]},
                   {"slides": [{"keep": 1}, {"draft": [2], "title": "비밀 제목 25%"}, *({"keep": n} for n in range(3, 9))]}):
        p = refining_proposal(db, settings)
        _start(user_client, p)
        _run(app, settings, db, p, fake_claude, json.dumps(answer, ensure_ascii=False))
    assert "채운 칸 3개" in caplog.text and "본문이 없어요" in caplog.text and "초안에 없는 숫자가 들어갔어요 (1개)" in caplog.text
    assert "비밀 제목" not in caplog.text and "25" not in "".join(r.getMessage() for r in caplog.records if "검토" in r.getMessage())


# ---------------------------------------------------------------- 프롬프트·설정

def test_outline_prompt_has_summary_and_why_us():
    prompt = (ROOT / "app" / "ai" / "prompts" / "proposal_outline.md").read_text(encoding="utf-8")
    assert "표지 → **핵심 요약**" in prompt and "[왜 우리인가]" in prompt and "**위험과 대응**" in prompt  # 제안서 스킬 3: 섹션별 기본 구성
    assert "`과제: …`, `제안: …`, `효과: …`" in prompt and "\"글머리 장 2장까지\" 제한에 세지 않습니다" in prompt
    assert "차별점·실적 자료 확인" in prompt


def test_review_prompt_rules():
    prompt = (ROOT / "app" / "ai" / "prompts" / "proposal_outline_review.md").read_text(encoding="utf-8")
    for needle in ("새 사실을 더하지 마세요", "초안에 없는 숫자가 하나라도 들어가면 이 검토는 버려집니다", "`sources` 와 `needs_check` 는 지우지 마세요",
                   "핵심 요약 장", "제목은 결론", "<<<MATERIAL", "{{draft}}", "{{direction}}", "\"changes\"", "담당자·연락처를 쓰지 마세요"):
        assert needle in prompt, needle


def test_config_proposal_review(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text('data_dir = "data"\nsecret_key = "' + "k" * 20 + '"\n', encoding="utf-8")
    assert load_settings(cfg).proposal_review is True
    cfg.write_text(cfg.read_text(encoding="utf-8") + "proposal_review = false\n", encoding="utf-8")
    assert load_settings(cfg).proposal_review is False
    assert "proposal_review = true" in (ROOT / "config.example.toml").read_text(encoding="utf-8")


def test_no_source_note_is_shared():
    assert NO_SOURCE_NOTE == checks.NO_EVIDENCE_NOTE


# ---------------------------------------------------------------- 확인하지 않은 자료의 표시는 숫자를 따라간다

HELD = checks.material_unverified("가상 자료", True)


def _held_draft():
    """확인하지 않은 자료의 장(37%)이 하나 있는 초안. 30% 는 출처가 있는 장에도 있다."""
    draft = _draft()
    draft["slides"].insert(3, {"kind": "bullets", "title": "전망", "bullets": ["수요 37% 증가", "효과 30%"], "sources": [], "needs_check": [HELD]})
    draft["slides"].insert(4, {"kind": "bullets", "title": "일정", "bullets": ["진단: 두 주"], "sources": [], "needs_check": ["일정 확인"]})
    return draft


def _marked_titles(out):
    return [s["title"] for s in out["slides"] if HELD in s["needs_check"]]


@pytest.mark.parametrize("target", [1, 2, 3])
@pytest.mark.parametrize("numbered", [True, False])
def test_mark_follows_the_number_of_a_removed_slide(target, numbered):
    """뺀 장의 숫자를 쓴 장이 표시를 받고 고객용에 그 숫자가 없다 (출처가 있는 장, 없는 장, 새 장)."""
    draft = _held_draft()
    if numbered:
        slides = [{"keep": 1}, {"keep": 2}, {"keep": 3}, {"keep": 5}, {"keep": 6}]
        slides[target] = {"draft": [slides[target]["keep"]], "kind": "bullets", "title": "옮긴 장", "bullets": ["수요 37% 증가"]}
        merged, why = merge_review(draft, ReviewedOutline.model_validate({"slides": slides, "removed": [4]}))
        reviewed = merged.model_dump()
    else:
        reviewed = copy.deepcopy(draft)
        del reviewed["slides"][3]
        reviewed["slides"][target].update(kind="bullets", title="옮긴 장", bullets=["수요 37% 증가"], kpis=[])
    out, why = accept_review(draft, reviewed)
    assert why == "" and _marked_titles(out) == ["옮긴 장"]
    assert "37" not in json.dumps(materials.customer_outline(out)["slides"], ensure_ascii=False)


def test_mark_also_follows_a_number_moved_from_a_slide_that_stays():
    draft = _held_draft()
    reviewed = copy.deepcopy(draft)
    reviewed["slides"][1]["bullets"].append("수요 37% 증가")
    out, _ = accept_review(draft, reviewed)
    assert _marked_titles(out) == ["과제", "전망"] and out["slides"][1]["needs_check"] == ["증가율 출처 확인", HELD]
    reviewed = copy.deepcopy(draft)
    reviewed["slides"][4]["bullets"].append("수요 37% 증가")  # 출처 없는 장: 표시가 있는 장이 남아 있어 그 줄만 걸러진다
    out, _ = accept_review(draft, reviewed)
    assert _marked_titles(out) == ["전망"] and "37" not in json.dumps(materials.customer_outline(out)["slides"], ensure_ascii=False)


def test_unmoved_marks_stay_and_shared_numbers_do_not_spread():
    draft = _held_draft()
    out, _ = accept_review(draft, _reviewed(draft))
    assert _marked_titles(out) == ["전망"]  # 30% 는 출처가 있는 장의 숫자다


@pytest.mark.parametrize("where", ["none", "title", "section"])
def test_mark_without_a_place_keeps_the_draft(where):
    draft = _held_draft()
    reviewed = copy.deepcopy(draft)
    del reviewed["slides"][3]
    if where == "title":
        draft["title"] = reviewed["title"] = "수요 37% 시대의 제안"
    if where == "section":
        draft["sections"] = reviewed["sections"] = [{"name": "전망", "summary": "수요 37% 증가"}]
    out, why = accept_review(draft, reviewed)
    assert out is None and "표시를 옮길 장" in why


def test_mark_moves_to_the_slide_with_the_same_title():
    draft = _held_draft()
    reviewed = copy.deepcopy(draft)
    reviewed["slides"][3].update(bullets=["수요가 늡니다"], needs_check=[])
    out, _ = accept_review(draft, reviewed)
    assert _marked_titles(out) == ["전망"]


def test_review_log_reaches_the_log_file(settings):
    """맞춘 장의 개수가 app.log 에 남고, 장의 글은 남지 않는다."""
    from fastapi.testclient import TestClient

    from app.main import create_app

    app = create_app(settings)
    with TestClient(app):
        assert isinstance(_merge({"keep": 1}, {"draft": [2], "title": "새 과제"}, *({"keep": n} for n in range(3, 6))), list)
    app.state.engine.dispose()
    text = (settings.data_dir / "logs" / "app.log").read_text(encoding="utf-8")
    assert "app.ai.review_merge: 구성안 검토 맞추기: 그대로 4장, 고침 1장" in text and "새 과제" not in text
