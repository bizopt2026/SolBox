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
    assert "zap(전력·에너지)" in stdin and "80~240자" in stdin and '"sections": [{"name"' in stdin
    from app.ai.proposal_tasks import SLIDE_RULES_START, slide_prompt_parts  # 한 장 다시 쓰기의 규칙 구역에도 모양·아이콘 안내가 든다
    _, rules = slide_prompt_parts(db, p, p.directions[0])
    assert rules.startswith(SLIDE_RULES_START) and "### 장 모양" in rules and "zap(" in rules


# ---------------------------------------------------------------- Task 4: 덱 뼈대 (이름표·목차·간지·짙은 마무리)


def _named(slide, name):
    return [sh for sh in slide.shapes if sh.name == name]


def _texts(slide):
    return "\n".join(sh.text_frame.text for sh in slide.shapes if sh.has_text_frame)


def _sectioned(n_body, sections=("과제", "제안", "실행")):
    o = sample_outline(8)
    body = [dict(o["slides"][1], title=f"본문 {i}", section=sections[min(i * len(sections) // n_body, len(sections) - 1)]) for i in range(n_body)]
    summary = {"kind": "bullets", "section": "핵심 요약", "variant": "summary_flow", "title": "요약", "key_message": "결론", "bullets": ["과제: 가", "제안: 나", "효과: 다"]}
    closing = {"kind": "closing", "title": "함께 시작하겠습니다", "variant": "dark", "bullets": ["진단 일정 협의: 협의", "범위 확정: 1월"]}
    return {"title": "통합 제안", "sections": [{"name": s, "summary": f"{s} 요약"} for s in sections], "slides": [o["slides"][0], summary, *body, closing]}


def _build(tmp_path, outline, name="d.pptx", **kw):
    stats: dict = {}
    build_deck(outline, tmp_path / name, audience=kw.pop("audience", "customer"), customer_name="대한물류", today=date(2026, 12, 2), stats=stats,
               contact=kw.pop("contact", ["담당 홍길동"]), **kw)
    return Presentation(str(tmp_path / name)), stats


def test_agenda_and_dividers(tmp_path):
    prs, stats = _build(tmp_path, _sectioned(6))  # 본문 7장(요약 포함) < 12 → 간지 없음
    slides = list(prs.slides)
    assert _named(slides[1], "목차") and "01" in _texts(slides[1]) and "과제" in _texts(slides[1]) and "제안 요약" in _texts(slides[1])
    assert not [s for s in slides if _named(s, "간지 제목")]
    assert len(slides) == 1 + 1 + 1 + 6 + 1
    prs, _ = _build(tmp_path, _sectioned(12), name="big.pptx")  # 본문 13장 ≥ 12 → 섹션마다 간지
    slides = list(prs.slides)
    divs = [i for i, s in enumerate(slides) if _named(s, "간지 제목")]
    assert len(divs) == 3 and [_named(slides[i], "간지 제목")[0].text_frame.text for i in divs] == ["과제", "제안", "실행"]
    assert all(_named(slides[i], "표지 그림") for i in divs) and "PART 01" in _texts(slides[divs[0]])
    assert slides[divs[0] + 1].shapes and "본문 0" in _texts(slides[divs[0] + 1])


def test_section_tag_header(tmp_path):
    prs, stats = _build(tmp_path, _sectioned(6))
    body = list(prs.slides)[3]
    tag = _named(body, "챕터")
    assert tag and any(sh.has_text_frame and sh.text_frame.text == "01  과제" for sh in tag)
    summary = list(prs.slides)[2]
    assert any(sh.has_text_frame and sh.text_frame.text == "핵심 요약" for sh in _named(summary, "챕터"))
    assert not [f for f in stats["quality"] if f["level"] == "error"], stats["quality"]


def test_dark_closing(tmp_path):
    o = _sectioned(6)
    o["slides"][0] = {**o["slides"][0], "cover_art": "datacenter"}
    prs, _ = _build(tmp_path, o)
    last = list(prs.slides)[-1]
    import hashlib
    from app import deck_art
    assert _named(last, "표지 그림")[0].image.sha1 == hashlib.sha1(deck_art.art_path("datacenter").read_bytes()).hexdigest()
    t = _texts(last)
    assert "다음 단계" in t and "NEXT STEPS" not in t and "함께 시작하겠습니다" in t and "진단 일정 협의" in t and "담당 홍길동" in t
    assert [sh.text_frame.text for sh in _named(last, "다음 단계 시기")] == ["협의", "1월"]


def test_old_outline_unchanged(tmp_path):
    prs, stats = _build(tmp_path, sample_outline(8))
    slides = list(prs.slides)
    assert len(slides) == 8 and not _named(slides[1], "목차") and not [s for s in slides if _named(s, "간지 제목")]
    assert any(sh.has_text_frame and sh.text_frame.text.startswith("02") for sh in _named(slides[1], "챕터"))  # 옛 챕터 라벨
    assert not _named(slides[-1], "표지 그림")  # 옛 마무리 모양


# ---------------------------------------------------------------- Task 5: 새 모양 7종

VARIANT_SLIDES = {
    "icon_cards": {"kind": "bullets", "section": "과제", "variant": "icon_cards", "title": "노후 설비가 출고를 멈춥니다", "key_message": "정비가 먼저입니다",
                   "bullets": ["노후 전산실: 15년 사용 설비", "장애 전파: 코어·센터 구간", "출고 지연: 2025년 4회", "흩어진 관제: 설비·망 따로"], "icons": ["server", "network", "truck", "monitor"]},
    "summary_flow": {"kind": "bullets", "section": "핵심 요약", "variant": "summary_flow", "title": "인프라부터 정비합니다", "key_message": "한 번에 해결합니다",
                     "bullets": ["과제: 노후 전산실로 출고 지연", "제안: 무중단 통합 정비", "효과: 장애에도 출고 유지"], "icons": ["triangle-alert", "layers", "bot"]},
    "risk_cards": {"kind": "two_column", "section": "실행", "variant": "risk_cards", "title": "위험마다 대응을 정했습니다", "key_message": "출고는 멈추지 않습니다",
                   "left_title": "위험", "left": ["이전 중 장애", "출고 성수기", "회선 전환 지연"], "right_title": "대응", "right": ["단계별 이전·원복 시험", "성수기 피해 일정", "센터 1곳씩 순차"], "icons": ["triangle-alert", "truck", "network"]},
    "comparison": {"kind": "table", "section": "왜 우리인가", "variant": "comparison", "title": "통합 수행으로 위험을 줄입니다", "key_message": "한 팀이 책임집니다",
                   "columns": ["항목", "이번 제안", "개별 발주", "장비 교체만"], "rows": [["무중단 이전 실적", "2곳", "–", "-"], ["한 팀 수행", "✓", "✗", "✗"], ["원복 계획", "✓", "✓", "✗"]]},
    "roadmap": {"kind": "steps", "section": "실행", "variant": "roadmap", "title": "다섯 단계로 마칩니다", "key_message": "출고 영향이 없습니다",
                "steps": [{"name": "진단·설계", "detail": "현황 조사"}, {"name": "1단계 이전", "detail": "신규 모듈"}, {"name": "2단계 이전", "detail": "남은 시스템"}, {"name": "망 이중화", "detail": "센터 3곳"}],
                "icons": ["search-check", "server", "refresh-cw", "network"]},
    "hex": {"kind": "kpi", "section": "효과", "variant": "hex", "title": "출고가 이어집니다", "key_message": "AI 준비가 끝납니다",
            "kpis": [{"value": "0", "unit": "시간", "label": "운영 중단 목표", "note": "무중단 이전"}, {"value": "3", "unit": "곳", "label": "센터 이중화", "note": "순차 전환"}, {"value": "1", "unit": "화면", "label": "통합 관제", "note": "설비·망·IT"}],
            "icons": ["timer", "network", "monitor"], "sources": ["solutions/1/card.md"]},
    "ring": {"kind": "diagram", "section": "제안", "variant": "ring", "diagram_type": "hub", "title": "네 영역을 함께 정비합니다", "key_message": "연결 공백이 없습니다", "center": "통합 고도화",
             "nodes": [{"label": "모듈형 DC", "detail": "랙·UPS·항온항습"}, {"label": "백본 이중화", "detail": "자동 절체"}, {"label": "통합 관제", "detail": "DCIM·NMS"}, {"label": "AI 기반", "detail": "수집 계층"}],
             "icons": ["database", "network", "monitor", "bot"]},
}


def _variant_deck(tmp_path, *slides, name="v.pptx", facts=None):
    cover = {"kind": "cover", "title": "통합 정비", "cover_facts": facts or [{"value": "4회", "label": "출고 지연"}, {"value": "3곳", "label": "센터"}]}
    o = {"title": "t", "sections": [{"name": n, "summary": ""} for n in ("과제", "제안", "실행", "효과", "왜 우리인가")],
         "slides": [cover, *slides, {"kind": "closing", "title": "끝", "variant": "dark", "bullets": ["협의: 협의"]}]}
    return _build(tmp_path, o, name=name)


def _by_title(prs, title):
    """제목으로 장을 찾는다 (쓰인 섹션이 없으면 목차가 빠져 장 번호가 달라진다)."""
    return next(s for s in prs.slides if title in _texts(s) and not _named(s, "목차"))  # 목차에도 섹션 첫 장의 제목이 결론 줄로 보인다


def _inside(sh):
    return sh.left >= 0 and sh.top >= 0 and sh.left + sh.width <= int(13.334 * EMU) and sh.top + sh.height <= int(7.501 * EMU)


@pytest.mark.parametrize("variant", list(VARIANT_SLIDES))
def test_variant_drawn(tmp_path, variant):
    prs, stats = _variant_deck(tmp_path, VARIANT_SLIDES[variant])
    slide = _by_title(prs, VARIANT_SLIDES[variant]["title"])  # 표지 → (목차) → 이 장
    assert _named(slide, f"모양 {variant}"), [sh.name for sh in slide.shapes]
    assert all(_inside(sh) for sh in slide.shapes)
    if variant in ("icon_cards", "risk_cards", "roadmap", "hex", "ring", "summary_flow"):
        assert len([sh for sh in slide.shapes if sh.name == "아이콘"]) >= 3
    number = list(prs.slides).index(slide) + 1
    assert not [f for f in stats["quality"] if f["level"] == "error" and f["slide"] == number], stats["quality"]


def test_summary_flow_strip_uses_cover_facts(tmp_path):
    prs, _ = _variant_deck(tmp_path, VARIANT_SLIDES["summary_flow"])
    slide = _by_title(prs, VARIANT_SLIDES["summary_flow"]["title"])
    assert [sh.text_frame.text for sh in _named(slide, "숫자 띠 값")] == ["4회", "3곳"]


def test_comparison_fills_body_and_marks(tmp_path):
    prs, _ = _variant_deck(tmp_path, VARIANT_SLIDES["comparison"])
    slide = list(prs.slides)[2]
    table = [sh for sh in slide.shapes if sh.has_table][0]
    assert abs(table.width / EMU - deck.CONTENT_W) < 0.02 and table.height / EMU > 2.5  # 본문 폭·높이를 채운다
    assert len(_named(slide, "비교 표시")) == 6  # ✓·✗ 6칸 (나머지는 글)


def test_variant_overflow_falls_back(tmp_path):
    many = {**VARIANT_SLIDES["icon_cards"], "bullets": [f"항목 {i}: 설명" for i in range(7)], "icons": ["zap"] * 7}
    ring3 = {**VARIANT_SLIDES["ring"], "nodes": VARIANT_SLIDES["ring"]["nodes"][:3]}
    prs, _ = _variant_deck(tmp_path, many, ring3)
    slides = list(prs.slides)
    assert not [s for s in slides if _named(s, "모양 icon_cards") or _named(s, "모양 ring")]
    assert deck.paginate(many)[0].get("variant") == ""


def test_variant_missing_icon_uses_number(tmp_path):
    s = {**VARIANT_SLIDES["icon_cards"], "icons": ["server", "", "없음"]}
    prs, _ = _variant_deck(tmp_path, s)
    slide = list(prs.slides)[2]
    assert not _named(slide, "아이콘") and len(_named(slide, "아이콘 번호")) == len(s["bullets"])  # 하나라도 없으면 그 묶음은 모두 번호 (디자인팀 2026-12-31)


# ---------------------------------------------------------------- Task 6: 글 분량 검사


def test_gate_text_amount(tmp_path):
    long = {"kind": "bullets", "title": "긴 장", "key_message": "결론", "bullets": [("가나다라마바사아자차" * 5) + f" {i}" for i in range(5)]}
    short = {"kind": "bullets", "title": "짧은 장", "key_message": "결론", "bullets": ["항목: 짧은 설명", "항목: 짧은 설명"]}
    prs, stats = _build(tmp_path, {"title": "t", "slides": [{"kind": "cover", "title": "x"}, long, short]})
    found = [f for f in stats["quality"] if f["gate"] == "글 분량"]
    assert [f["slide"] for f in found] == [2] and "자라 많아요" in found[0]["text"]
    assert [f["slide"] for f in stats["quality"] if f["gate"] == "글이 적은 장"] == [3]  # 60자보다 적은 장 (2026-12-30)


def test_dark_closing_long_detail_not_pill(tmp_path):
    """콜론 뒤가 시기가 아니라 긴 설명이면 둥근 칸에 넣지 않고 할 일 아래 작은 글로 쓴다 (실제 AI 출력: 칸 밖으로 넘쳐 그림 위에 겹침)."""
    o = _sectioned(6)
    o["slides"][-1] = {**o["slides"][-1], "bullets": ["범위 결정: 추진 범위와 사업방식 협의", "진단 착수: 1월"]}
    prs, _ = _build(tmp_path, o)
    last = list(prs.slides)[-1]
    assert [sh.text_frame.text for sh in _named(last, "다음 단계 시기")] == ["1월"]
    assert [sh.text_frame.text for sh in _named(last, "다음 단계 설명")] == ["추진 범위와 사업방식 협의"]


# ---------------------------------------------------------------- 옛 구성안으로 PPT 를 다시 만들 때 새 양식 적용


def test_outline_is_legacy_detects_pre_deck3_outline():
    from app.proposals import outline_is_legacy

    slides = [{"kind": "cover", "title": "t"}, {"kind": "bullets", "title": "b", "section": "", "variant": ""}]
    assert outline_is_legacy({"slides": slides})
    assert outline_is_legacy({"slides": slides + [{"kind": "closing", "title": "c", "variant": "dark"}]})  # 정리가 늘 다는 마무리 모양은 보지 않는다
    assert not outline_is_legacy({"slides": slides, "sections": [{"name": "과제", "summary": ""}]})
    assert not outline_is_legacy({"slides": [slides[0], {**slides[1], "section": "과제"}]})
    assert not outline_is_legacy({"slides": [slides[0], {**slides[1], "variant": "icon_cards"}]})
    assert not outline_is_legacy(None) and not outline_is_legacy({"slides": []})


def test_rebuild_of_legacy_outline_restarts_outline_with_new_style(user_client, db, settings, worker_on):
    from app.models import AIJob

    p = outlined_proposal(db, settings)
    assert all(not s.get("section") and (not s.get("variant") or s["kind"] == "closing") for s in p.outline["slides"])
    r = user_client.post(f"/proposals/{p.id}/deck", follow_redirects=False)
    assert r.status_code == 303 and "notice=deck_restyle" in r.headers["location"]
    db.refresh(p)
    assert not p.deck_name  # 옛 모양 PPT 를 만들지 않았다
    job = db.query(AIJob).filter_by(kind="proposal_outline").one()
    assert p.active_job_id == job.id


def test_rebuild_of_new_style_outline_builds_deck(user_client, db, settings, worker_on):
    p = outlined_proposal(db, settings)
    p.outline = {**p.outline, "sections": [{"name": "과제", "summary": ""}]}
    p.outline["slides"][1]["section"] = "과제"
    db.commit()
    r = user_client.post(f"/proposals/{p.id}/deck", follow_redirects=False)
    assert "notice=deck_built" in r.headers["location"]
