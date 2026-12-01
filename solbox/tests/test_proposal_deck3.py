"""제안서 스킬 3 (덱 재구성): 아이콘, 섹션·모양·아이콘 칸, 목차·간지·마무리, 새 모양 7종, 글 분량."""
import json
from datetime import date
from pathlib import Path

import pytest
from pptx import Presentation

from app import deck, deck_icons
from app.deck import build_deck
from tests.conftest import outlined_proposal, sample_outline

EMU = 914400


# ---------------------------------------------------------------- Task 1: 아이콘


def test_icon_registry_and_files():
    from PIL import Image

    names = deck_icons.icon_names()
    assert len(names) >= 120 and len(set(names)) == len(names)
    for n in names:
        for tone in deck_icons.TONES:
            p = deck_icons.icon_path(n, tone)
            assert p is not None, (n, tone)
    with Image.open(deck_icons.icon_path("zap", "white")) as im:
        assert im.size == (128, 128) and im.mode == "RGBA" and im.getpixel((0, 0))[3] == 0
    assert (deck_icons.ICON_DIR / "LICENSE-lucide.txt").read_text(encoding="utf-8").startswith("ISC License")
    assert deck_icons.clean_icon(" ZAP ") == "zap" and deck_icons.clean_icon("없음") == "" and deck_icons.icon_path("nope") is None
    assert "zap(전력·에너지)" in deck_icons.prompt_lines()


# ---------------------------------------------------------------- Task 2: 칸·정리·폼·지침 섹션


def _clean(slides, sections=None, outline_sections=None, tmp_path=Path(".")):
    from app.ai.proposal_tasks import Outline
    from app.proposals import clean_outline

    o = Outline.model_validate({"title": "t", "slides": slides, "sections": outline_sections or []})
    return clean_outline(o, tmp_path, sections=sections)


BODY = lambda **kw: {"kind": "bullets", "title": "장", "key_message": "결론", "bullets": ["가: 나"], "sources": [], **kw}  # noqa: E731


def test_clean_section_variant_icons(tmp_path):
    secs = ["과제", "제안", "실행"]
    out = _clean([
        {"kind": "cover", "title": "표지", "section": "과제"},
        BODY(section="핵심 요약", variant="SUMMARY_FLOW", icons=["zap", "없는것", " Truck "]),
        BODY(section="실행", variant="roadmap"),  # bullets 에 없는 모양 → 기본
        {"kind": "steps", "title": "단계", "section": "제안", "variant": "roadmap", "steps": [{"name": "a"}, {"name": "b"}, {"name": "c"}], "icons": ["flag"]},
        BODY(section="모르는 섹션", variant="icon_cards"),
        BODY(section="과제"),
        {"kind": "closing", "title": "끝", "section": "실행", "variant": "x"},
    ], sections=secs, outline_sections=[{"name": "제안", "summary": "청사 2곳 실증"}, {"name": "엉뚱", "summary": "x"}], tmp_path=tmp_path)
    s = out["slides"]
    assert [x["kind"] for x in s][0] == "cover" and s[0]["section"] == "" and s[-1]["kind"] == "closing" and s[-1]["section"] == "" and s[-1]["variant"] == "dark"
    assert s[1]["section"] == "핵심 요약" and s[1]["variant"] == "summary_flow" and s[1]["icons"] == ["zap", "", "truck"]
    # 본문은 섹션 순으로 안정 정렬: 과제(원래 5번째) → 제안(steps) → 실행(원래 2번째) → 모르는 섹션은 앞 장(제안)의 섹션
    body = s[2:-1]
    assert [x["section"] for x in body] == ["과제", "제안", "제안", "실행"]
    assert body[1]["kind"] == "steps" and body[1]["variant"] == "roadmap" and body[1]["icons"] == ["flag"]
    assert body[2]["variant"] == "icon_cards" and body[3]["variant"] == ""
    assert out["sections"] == [{"name": "과제", "summary": ""}, {"name": "제안", "summary": "청사 2곳 실증"}, {"name": "실행", "summary": ""}]


def test_clean_without_sections_keeps_order(tmp_path):
    out = _clean([{"kind": "cover", "title": "표지"}, BODY(section="실행"), BODY(section="과제")], tmp_path=tmp_path)
    assert [x["section"] for x in out["slides"][1:]] == ["실행", "과제"] and out.get("sections", []) == []


def test_form_round_trip_new_fields():
    from app.ai.proposal_tasks import Slide
    from app.proposals import slide_from_form, slide_to_form

    for kind, variant, extra in (("bullets", "icon_cards", {"bullets": ["가: 나", "다: 라"]}), ("steps", "roadmap", {"steps": [{"name": "a", "detail": ""}, {"name": "b", "detail": "x"}]}),
                                 ("table", "comparison", {"columns": ["항목", "우리", "다른"], "rows": [["a", "✓", "✗"]]}), ("kpi", "hex", {"kpis": [{"value": "2", "unit": "곳", "label": "청사", "note": ""}]}),
                                 ("two_column", "risk_cards", {"left": ["위험"], "right": ["대응"]})):
        s = Slide(kind=kind, title="t", section="실행", variant=variant, icons=["zap", "", "flag"], **extra).model_dump()
        back = slide_from_form(kind, slide_to_form(s))
        assert (back["section"], back["variant"], back["icons"]) == ("실행", variant, ["zap", "", "flag"]), kind
    old = Slide(kind="bullets", title="t", bullets=["a"]).model_dump()
    assert slide_from_form("bullets", slide_to_form(old)) == old  # 옛 장은 그대로 (빈 칸 = 기본)
    assert slide_from_form("bullets", {"title": "t", "variant_bullets": "nope"})["variant"] == ""


def test_form_page_and_save(user_client, db, settings):
    p = outlined_proposal(db, settings)
    page = user_client.get(f"/proposals/{p.id}/outline?open=1").text
    assert 'name="variant_bullets"' in page and "아이콘 카드" in page and 'name="section"' in page and 'name="icons"' in page
    r = user_client.post(f"/proposals/{p.id}/outline/slides/1", data={"kind": "bullets", "title": "새", "bullets": "가: 나\n다: 라\n마: 바", "variant_bullets": "icon_cards",
                                                                       "section": "과제", "icons": "zap\ntruck\nflag", "sources": "solutions/1/card.md"}, follow_redirects=False)
    assert r.status_code == 303
    db.refresh(p)
    s = p.outline["slides"][1]
    assert (s["variant"], s["section"], s["icons"]) == ("icon_cards", "과제", ["zap", "truck", "flag"])


def test_skill_sections(tmp_path):
    from app.ai import skills

    (tmp_path / "a.md").write_text("---\nname: A\nkind: content\nwhen: 늘\nsections: 결론 | 근거 |요청\n---\n본문\n", encoding="utf-8")
    (tmp_path / "b.md").write_text("---\nname: B\nkind: content\nwhen: 늘\n---\n본문\n", encoding="utf-8")
    a, b = skills.load_skills(tmp_path)[0]
    assert a.sections == ("결론", "근거", "요청") and b.sections == ()
    assert all(s.sections for s in skills.load_skills()[0])  # 앱의 지침 5종은 모두 섹션을 적었다


def test_outline_sections_from_skill(app, user_client, db, settings, fake_claude, monkeypatch, tmp_path):
    from app.ai import skills
    from app.ai.queue import process_next
    from tests.conftest import refining_proposal

    folder = tmp_path / "sk"; folder.mkdir()
    (folder / "x.md").write_text("---\nname: X\nkind: content\nwhen: 늘\nsections: 결론|근거\n---\nX-BODY\n", encoding="utf-8")
    monkeypatch.setattr(skills, "SKILL_DIR", folder)
    settings.proposal_skills = True
    p = refining_proposal(db, settings)
    o = sample_outline(8)
    for i, sl in enumerate(o["slides"][1:-1], 1):
        sl["section"] = "근거" if i % 2 else "결론"
    fake_claude.set(mode="ok", result=json.dumps(o, ensure_ascii=False), by_prompt=[["작성 지침 고르기", '{"skills":[{"id":"x","reason":"r"}]}']])
    user_client.post(f"/proposals/{p.id}/outline", data={"instruction": ""})
    process_next(app.state.session_factory, app.state.runner, settings)
    db.refresh(p)
    secs = [s["section"] for s in p.outline["slides"][1:-1]]
    assert secs == sorted(secs, key=["결론", "근거"].index) and [x["name"] for x in p.outline["sections"]] == ["결론", "근거"]
    assert "결론 → 근거" in fake_claude.calls()[1]["stdin"]


# ---------------------------------------------------------------- Task 3: 프롬프트


def test_outline_prompt_teaches_sections_variants_icons(app, user_client, db, settings, fake_claude):
    from app.ai.queue import process_next
    from tests.conftest import refining_proposal

    p = refining_proposal(db, settings)
    fake_claude.set(mode="ok", result=json.dumps(sample_outline(8), ensure_ascii=False))
    user_client.post(f"/proposals/{p.id}/outline", data={"instruction": ""})
    process_next(app.state.session_factory, app.state.runner, settings)
    stdin = fake_claude.calls()[0]["stdin"]
    assert "과제 → 제안 → 실행 → 효과 → 왜 우리인가" in stdin and "`section` 은 `핵심 요약`" in stdin
    for v in ("icon_cards", "summary_flow", "risk_cards", "comparison", "roadmap", "hex", "ring"):
        assert f"`{v}`" in stdin, v
    assert "zap(전력·에너지)" in stdin and "150자 안쪽" in stdin and '"sections": [{"name"' in stdin
    from app.ai.proposal_tasks import SLIDE_RULES_START, slide_prompt_parts, _outline_prompt  # 한 장 다시 쓰기의 규칙 구역에도 모양·아이콘 안내가 든다
    _, rules = slide_prompt_parts(_outline_prompt(db, p, p.directions[0], "", ""))
    assert rules.startswith(SLIDE_RULES_START) and "### 장 모양" in rules and "zap(" in rules
