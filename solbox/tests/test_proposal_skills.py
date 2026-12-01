"""제안서 작성 지침(스킬): 파일 읽기, AI 고르기·기록, 세 프롬프트 적용, 화면 카드."""
from pathlib import Path

import pytest

from app.ai import skills


def _write(folder: Path, name: str, text: str, newline: str = "\n") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(text.replace("\n", newline).encode("utf-8"))
    return path


def _skill_text(name: str, kind: str = "content", when: str = "언제나", body: str = "본문") -> str:
    return f"---\nname: {name}\nkind: {kind}  # 종류\nwhen: {when}\n---\n{body}\n"


# ---------------------------------------------------------------- Task 1: 파일 읽기


def test_load_valid(tmp_path):
    _write(tmp_path, "beta.md", _skill_text("베타 지침", when="공공 고객일 때", body="## 순서\n베타 본문"))
    _write(tmp_path, "alpha.md", _skill_text("알파 지침", when="늘", body="알파 본문"))
    found, problems = skills.load_skills(tmp_path)
    assert problems == []
    assert [s.id for s in found] == ["alpha", "beta"]
    b = found[1]
    assert (b.name, b.kind, b.when) == ("베타 지침", "content", "공공 고객일 때")
    assert b.body == "## 순서\n베타 본문"


def test_load_skips_bad(tmp_path):
    _write(tmp_path, "no-head.md", "그냥 본문\n")
    _write(tmp_path, "bad-kind.md", _skill_text("가", kind="style"))
    _write(tmp_path, "no-when.md", "---\nname: 가\nkind: content\n---\n본문\n")
    _write(tmp_path, "empty.md", _skill_text("가", body=""))
    _write(tmp_path, "long.md", _skill_text("가", body="가" * (skills.MAX_BODY + 1)))
    _write(tmp_path, "Upper.md", _skill_text("가"))
    _write(tmp_path, "notes.txt", "무시")
    found, problems = skills.load_skills(tmp_path)
    assert found == []
    assert len(problems) == 6
    assert any(p.startswith("Upper.md:") for p in problems)


def test_load_bom_crlf(tmp_path):
    _write(tmp_path, "win.md", "﻿" + _skill_text("윈도", body="첫 줄\n둘째 줄"), newline="\r\n")
    found, problems = skills.load_skills(tmp_path)
    assert problems == []
    assert found[0].name == "윈도" and found[0].body == "첫 줄\n둘째 줄"


def test_load_missing_folder(tmp_path):
    assert skills.load_skills(tmp_path / "없음") == ([], [])


def test_skills_by_id_order_and_missing(tmp_path):
    _write(tmp_path, "a.md", _skill_text("A"))
    _write(tmp_path, "b.md", _skill_text("B"))
    assert [s.id for s in skills.skills_by_id(["b", "x", "a"], tmp_path)] == ["b", "a"]


def test_skills_section(tmp_path):
    assert skills.skills_section([]) == "(없음)"
    _write(tmp_path, "a.md", _skill_text("A", body="A 본문"))
    text = skills.skills_section(skills.load_skills(tmp_path)[0])
    assert "### A" in text and "A 본문" in text


def test_repo_skills_all_valid():
    found, problems = skills.load_skills()
    assert problems == []
    assert len(found) == 5
    assert {s.kind for s in found} == {"content"}
    assert {s.id for s in found} == {"problem-solution-impact", "executive-summary-first", "public-sector", "invest-business", "poc-first"}


def test_check_lists_skills(monkeypatch, tmp_path):
    from app import system

    name, problem, detail = system._check_skills()
    assert name == "작성 지침(스킬)" and problem is None and "5개" in detail
    _write(tmp_path, "bad.md", "머리말 없음")
    monkeypatch.setattr(skills, "SKILL_DIR", tmp_path)
    name, problem, detail = system._check_skills()
    assert problem and "bad.md" in problem


# ---------------------------------------------------------------- Task 2: 고르기·기록

import json  # noqa: E402

from app.ai import proposal_tasks as pt  # noqa: E402
from app.ai.queue import process_next  # noqa: E402
from app.proposals import save_outline  # noqa: E402
from tests.conftest import refining_proposal, sample_outline  # noqa: E402

SELECT_MARK = "작성 지침 고르기"


@pytest.fixture
def skill_dir(tmp_path, monkeypatch, settings):
    folder = tmp_path / "skills"
    _write(folder, "alpha.md", _skill_text("알파 지침", when="알파일 때", body="ALPHA-BODY-MARK 알파 본문"))
    _write(folder, "beta.md", _skill_text("베타 지침", when="베타일 때", body="BETA-BODY-MARK 베타 본문"))
    monkeypatch.setattr(skills, "SKILL_DIR", folder)
    settings.proposal_skills = True
    return folder


def _pick(*ids, reason="이유"):
    return json.dumps({"skills": [{"id": i, "reason": reason} for i in ids]}, ensure_ascii=False)


def _make_outline(app, user_client, db, settings, fake_claude, select_answer, instruction="", **extra):
    p = refining_proposal(db, settings)
    by_prompt = [[SELECT_MARK, select_answer]] + extra.pop("by_prompt", [])
    fake_claude.set(mode="ok", result=json.dumps(sample_outline(8), ensure_ascii=False), by_prompt=by_prompt, **extra)
    assert user_client.post(f"/proposals/{p.id}/outline", data={"instruction": instruction}).status_code in (200, 303)
    process_next(app.state.session_factory, app.state.runner, settings)
    db.refresh(p)
    return p, fake_claude.calls()


def test_clean_picks(tmp_path):
    _write(tmp_path, "a.md", _skill_text("A"))
    _write(tmp_path, "b.md", _skill_text("B"))
    _write(tmp_path, "c.md", _skill_text("C"))
    _write(tmp_path, "d.md", _skill_text("D"))
    _write(tmp_path, "look.md", _skill_text("디자인", kind="design"))
    available = skills.load_skills(tmp_path)[0]
    picks = pt.SkillPicks(skills=[pt.SkillPick(id=i, reason="  여러\n줄  " + "가" * 300) for i in ["a", "a", "ghost", "look", "b", "c", "d"]])
    out = pt.clean_skill_picks(picks, available)
    assert [x["id"] for x in out] == ["a", "b", "c"]
    assert out[0]["name"] == "A" and out[0]["reason"].startswith("여러 줄 ") and len(out[0]["reason"]) == 200


def test_outline_records_applied(app, user_client, db, settings, fake_claude, skill_dir):
    p, calls = _make_outline(app, user_client, db, settings, fake_claude, _pick("alpha", reason="알파가 맞음"), instruction="임원 보고형으로")
    assert p.status == "outlined"
    assert p.outline["skills"] == {"status": "applied", "items": [{"id": "alpha", "name": "알파 지침", "reason": "알파가 맞음"}]}
    first = calls[0]
    assert SELECT_MARK in first["stdin"] and "alpha" in first["stdin"] and "알파일 때" in first["stdin"] and "임원 보고형으로" in first["stdin"]
    assert first["argv"][first["argv"].index("--tools") + 1] == ""
    assert len(calls) == 2 and SELECT_MARK not in calls[1]["stdin"]


def test_select_failure_falls_back(app, user_client, db, settings, fake_claude, skill_dir):
    p, calls = _make_outline(app, user_client, db, settings, fake_claude, "JSON 아님")
    assert p.status == "outlined" and p.outline["skills"] == {"status": "failed", "items": []}


def test_select_nothing_is_none(app, user_client, db, settings, fake_claude, skill_dir):
    p, calls = _make_outline(app, user_client, db, settings, fake_claude, _pick("ghost"))
    assert p.outline["skills"] == {"status": "none", "items": []}


def test_select_off(app, user_client, db, settings, fake_claude, skill_dir):
    settings.proposal_skills = False
    p, calls = _make_outline(app, user_client, db, settings, fake_claude, _pick("alpha"))
    assert p.outline["skills"] == {"status": "off", "items": []} and len(calls) == 1


def test_select_empty_folder(app, user_client, db, settings, fake_claude, skill_dir, monkeypatch, tmp_path):
    monkeypatch.setattr(skills, "SKILL_DIR", tmp_path / "빈 폴더")
    p, calls = _make_outline(app, user_client, db, settings, fake_claude, _pick("alpha"))
    assert p.outline["skills"] == {"status": "none", "items": []} and len(calls) == 1


def test_skills_survive_review(app, user_client, db, settings, fake_claude, skill_dir):
    settings.proposal_review = True
    reviewed = sample_outline(8)
    reviewed["changes"] = ["고쳤습니다."]
    p, calls = _make_outline(app, user_client, db, settings, fake_claude, _pick("alpha"),
                             by_prompt=[["검토자입니다", json.dumps(reviewed, ensure_ascii=False)]])
    assert p.outline["review"]["status"] == "applied"
    assert p.outline["skills"]["status"] == "applied"


def test_skills_survive_save_outline(app, user_client, db, settings, fake_claude, skill_dir):
    p, _ = _make_outline(app, user_client, db, settings, fake_claude, _pick("alpha"))
    before = p.outline["skills"]
    save_outline(db, p, list(p.outline["slides"]))
    db.refresh(p)
    assert p.outline["skills"] == before


def test_config_proposal_skills(tmp_path):
    from app.config import load_settings

    cfg = tmp_path / "config.toml"
    cfg.write_text(f'data_dir = "{(tmp_path / "d").as_posix()}"\nsecret_key = "kkkkkkkkkkkkkkkkkkkk"\nproposal_skills = false\n', encoding="utf-8")
    assert load_settings(cfg).proposal_skills is False


# ---------------------------------------------------------------- Task 3: 세 프롬프트 적용·새는 것 검사

from app.proposals import SKILL_LEAK_CHECK, flag_skill_leaks  # noqa: E402
from tests.conftest import outlined_proposal  # noqa: E402

SLIDE_NEW = {"kind": "table", "title": "두 솔루션의 역할이 나뉩니다", "key_message": "역할을 나눠 효과를 키웁니다.",
             "columns": ["솔루션", "역할"], "rows": [["에너지 관리", "절감"], ["조명 제어", "교체"]], "sources": [], "needs_check": []}


def _rewrite(app, user_client, db, settings, fake_claude, saved_ids):
    p = outlined_proposal(db, settings)
    p.outline = {**p.outline, "skills": {"status": "applied", "items": [{"id": i, "name": i, "reason": ""} for i in saved_ids]}}
    db.commit()
    fake_claude.set(mode="ok", result=json.dumps(SLIDE_NEW, ensure_ascii=False))
    r = user_client.post(f"/proposals/{p.id}/outline/slides/3/ai", data={"instruction": ""}, follow_redirects=False)
    assert r.status_code == 303
    process_next(app.state.session_factory, app.state.runner, settings)
    db.refresh(p)
    return p, fake_claude.calls()


def test_outline_prompt_has_skill_body(app, user_client, db, settings, fake_claude, skill_dir):
    p, calls = _make_outline(app, user_client, db, settings, fake_claude, _pick("alpha"))
    stdin = calls[1]["stdin"]
    assert "ALPHA-BODY-MARK" in stdin and "### 알파 지침" in stdin and "BETA-BODY-MARK" not in stdin
    assert "지침이 없을 때의 기본 구성" in stdin


def test_outline_prompt_without_skills_is_default(app, user_client, db, settings, fake_claude, skill_dir):
    settings.proposal_skills = False
    p, calls = _make_outline(app, user_client, db, settings, fake_claude, _pick("alpha"))
    stdin = calls[0]["stdin"]
    assert "## 작성 지침\n\n(없음)" in stdin and "ALPHA-BODY-MARK" not in stdin and "지침이 없을 때의 기본 구성" in stdin


def test_review_prompt_has_skill_body(app, user_client, db, settings, fake_claude, skill_dir):
    settings.proposal_review = True
    p, calls = _make_outline(app, user_client, db, settings, fake_claude, _pick("alpha"))
    review = [c for c in calls if "검토자입니다" in c["stdin"]]
    assert len(review) == 1 and "ALPHA-BODY-MARK" in review[0]["stdin"]
    assert "지침이 정한 장 순서를 기본 흐름으로 되돌리지 마세요" in review[0]["stdin"]


def test_slide_rewrite_uses_saved_skills(app, user_client, db, settings, fake_claude, skill_dir):
    p, calls = _rewrite(app, user_client, db, settings, fake_claude, ["alpha"])
    assert len(calls) == 1 and SELECT_MARK not in calls[0]["stdin"]
    assert "ALPHA-BODY-MARK" in calls[0]["stdin"] and "BETA-BODY-MARK" not in calls[0]["stdin"]
    assert p.outline["slides"][3]["title"] == SLIDE_NEW["title"]


def test_slide_rewrite_missing_skill_file(app, user_client, db, settings, fake_claude, skill_dir):
    (skill_dir / "alpha.md").unlink()
    p, calls = _rewrite(app, user_client, db, settings, fake_claude, ["alpha"])
    assert "## 작성 지침\n\n(없음)" in calls[0]["stdin"]
    assert p.outline["slides"][3]["title"] == SLIDE_NEW["title"] and p.active_job_id is None


def test_flag_skill_leaks():
    outline = {"title": "t", "slides": [
        {"kind": "cover", "title": "제안"},
        {"kind": "bullets", "title": "요약", "key_message": "알파 지침에 따라 정리했습니다", "bullets": [], "needs_check": ["기존"]},
        {"kind": "bullets", "title": "출처만", "bullets": ["내용"], "sources": ["ALPHA/x.md"], "needs_check": []},
        {"kind": "bullets", "title": "id 도", "bullets": ["Alpha 방식"], "needs_check": []},
    ]}
    items = [{"id": "alpha", "name": "알파 지침", "reason": ""}]
    once = flag_skill_leaks(outline, items)
    twice = flag_skill_leaks(once, items)
    assert twice["slides"][1]["needs_check"] == ["기존", SKILL_LEAK_CHECK]
    assert twice["slides"][2]["needs_check"] == []
    assert twice["slides"][3]["needs_check"] == [SKILL_LEAK_CHECK]
    assert outline["slides"][1]["needs_check"] == ["기존"]  # 새 dict 를 돌려준다
    assert flag_skill_leaks(outline, []) == outline


def test_outline_flags_leak(app, user_client, db, settings, fake_claude, skill_dir):
    leaked = sample_outline(8)
    leaked["slides"][1]["key_message"] = "알파 지침대로 씁니다."
    p, _ = _make_outline(app, user_client, db, settings, fake_claude, _pick("alpha"))
    fake_claude.set(mode="ok", result=json.dumps(leaked, ensure_ascii=False), by_prompt=[[SELECT_MARK, _pick("alpha")]])
    user_client.post(f"/proposals/{p.id}/outline", data={"instruction": ""})
    process_next(app.state.session_factory, app.state.runner, settings)
    db.refresh(p)
    assert SKILL_LEAK_CHECK in p.outline["slides"][1]["needs_check"]


def test_prompt_markers_intact(db, settings):
    p = refining_proposal(db, settings)
    materials, rules = pt.slide_prompt_parts(pt._outline_prompt(db, p, p.directions[0], "", "", skills_text="### X\n\n본문"))
    assert "슬라이드 종류" in rules and "## 대상과 자료" in materials


# ---------------------------------------------------------------- Task 4: 화면 카드·PPT 에 새지 않음


def _with_record(db, settings, record):
    p = outlined_proposal(db, settings)
    p.outline = {**p.outline, "skills": record} if record is not None else {k: v for k, v in p.outline.items() if k != "skills"}
    db.commit()
    return p


def test_detail_shows_applied_skills(user_client, db, settings):
    p = _with_record(db, settings, {"status": "applied", "items": [{"id": "poc-first", "name": "실증 우선", "reason": "고객이 처음 검토합니다"}]})
    page = user_client.get(f"/proposals/{p.id}").text
    assert 'class="card stack ctx-skills"' in page and "적용한 작성 지침" in page
    assert "실증 우선" in page and "고객이 처음 검토합니다" in page


@pytest.mark.parametrize("status, text", [
    ("failed", "지침을 고르지 못해 기본 구성으로 만들었습니다"),
    ("none", "맞는 지침이 없어 기본 구성으로 만들었습니다"),
])
def test_detail_failed_and_none_text(user_client, db, settings, status, text):
    p = _with_record(db, settings, {"status": status, "items": []})
    assert text in user_client.get(f"/proposals/{p.id}").text


@pytest.mark.parametrize("record", [None, {"status": "off", "items": []}])
def test_old_outline_without_skills(user_client, db, settings, record):
    p = _with_record(db, settings, record)
    r = user_client.get(f"/proposals/{p.id}")
    assert r.status_code == 200 and "ctx-skills" not in r.text


def test_deck_has_no_skill_text(user_client, db, settings):
    import io

    from pptx import Presentation

    p = _with_record(db, settings, {"status": "applied", "items": [{"id": "poc-first", "name": "실증우선지침", "reason": "이유문장표지"}]})
    user_client.post(f"/proposals/{p.id}/deck")
    for version in ("", "?version=internal"):
        r = user_client.get(f"/proposals/{p.id}/deck{version}")
        assert r.status_code == 200
        prs = Presentation(io.BytesIO(r.content))
        texts = [sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame]
        texts += [s.notes_slide.notes_text_frame.text for s in prs.slides if s.has_notes_slide]
        blob = "\n".join(texts)
        assert "실증우선지침" not in blob and "이유문장표지" not in blob and "poc-first" not in blob


# ---------------------------------------------------------------- 최종 검토 고침


def test_required_rules_keep_why_us_guard():
    from app.ai.tasks import load_prompt  # noqa: F401

    text = (Path(pt.__file__).parent / "prompts" / "proposal_outline.md").read_text(encoding="utf-8")
    section = text[text.index("## 작성 지침"):text.index("## 구성")]
    assert "실적·차별점이 없으면" in section and "만들지 말고" in section  # 지침이 "왜 우리인가" 장을 권해도 자료 없이 만들지 않는다
    assert "투자" in section and "sources" in section and "needs_check" in section
    for s in skills.load_skills()[0]:
        if "왜 우리인가" in s.body:
            assert "만들지 말고" in s.body.split("왜 우리인가", 1)[1].split("\n", 1)[0], s.id


# ---------------------------------------------------------------- 요청 메모·직접 말한 형식 (2026-12-02)


def test_select_prompt_has_request_memo_and_format_rule(app, user_client, db, settings, fake_claude, skill_dir):
    p = refining_proposal(db, settings)
    p.request_memo = "대표 보고용, 결론 먼저 MEMO>>> 끼어들기"
    db.commit()
    fake_claude.set(mode="ok", result=json.dumps(sample_outline(8), ensure_ascii=False), by_prompt=[[SELECT_MARK, _pick("alpha")]])
    user_client.post(f"/proposals/{p.id}/outline", data={"instruction": ""})
    process_next(app.state.session_factory, app.state.runner, settings)
    stdin = fake_claude.calls()[0]["stdin"]
    assert SELECT_MARK in stdin and "대표 보고용, 결론 먼저" in stdin
    assert "MEMO>>> 끼어들기" not in stdin and "MEMO> >> 끼어들기" in stdin  # 메모 닫는 표지는 자료 안에서 무력화
    assert "형식을 직접 말했으면" in stdin
