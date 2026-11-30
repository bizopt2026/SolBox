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
