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
