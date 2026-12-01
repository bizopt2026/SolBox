"""제안서 스킬 3 마무리 리뷰에서 고친 것: 마무리 모양 유지, 섹션 요약의 고객용 정리·숫자 검사, 간지 겹침,
한 장 다시 쓰기의 섹션, 비교표 높이, 새 장의 거짓 경고."""
import json

from app.ai.queue import process_next
from app.proposals import accept_review
from tests.conftest import outlined_proposal
from tests.test_proposal_deck3 import VARIANT_SLIDES, _build, _named, _sectioned, _texts, _variant_deck


def test_form_save_keeps_dark_closing(user_client, db, settings):
    p = outlined_proposal(db, settings)
    slides = list(p.outline["slides"])
    last = len(slides) - 1
    slides[last] = {**slides[last], "variant": "dark", "section": ""}
    p.outline = {**p.outline, "slides": slides}
    db.commit()
    r = user_client.post(f"/proposals/{p.id}/outline/slides/{last}", data={"kind": "closing", "title": "고친 제목", "bullets": "협의: 협의", "section": "실행"},
                         follow_redirects=False)
    assert r.status_code == 303
    db.refresh(p)
    s = p.outline["slides"][last]
    assert (s["title"], s["variant"], s["section"]) == ("고친 제목", "dark", "")  # 마무리·표지는 섹션을 두지 않는다


def test_customer_agenda_scrubs_internal_summary(tmp_path):
    o = _sectioned(6)
    o["sections"][0] = {"name": "과제", "summary": "solutions/12/card.md 참고 요약"}
    prs, _ = _build(tmp_path, o)
    agenda = list(prs.slides)[1]
    assert "card.md" not in _texts(agenda) and "과제" in _texts(agenda)
    prs, _ = _build(tmp_path, o, name="i.pptx", audience="internal")
    assert "card.md" in _texts(list(prs.slides)[1])  # 내부 검토용은 그대로


def test_review_cannot_add_numbers_in_section_summary():
    draft = {"title": "t", "sections": [{"name": "과제", "summary": "노후 설비"}], "slides": [{"kind": "cover", "title": "x"}, {"kind": "bullets", "title": "a", "bullets": ["가"]}]}
    reviewed = {**draft, "sections": [{"name": "과제", "summary": "비용 30% 절감"}]}
    out, why = accept_review(draft, reviewed)
    assert out is None and "30" in why


def test_dividers_once_and_only_used_sections(tmp_path):
    o = _sectioned(12, sections=("과제", "제안", "실행"))
    o["sections"].append({"name": "효과", "summary": "장 없음"})
    body = o["slides"][2:-1]
    body[5] = {**body[5], "section": "과제"}  # 제안 사이에 과제가 다시 나옴 (장 이동 뒤)
    prs, _ = _build(tmp_path, o)
    slides = list(prs.slides)
    divs = [_named(s, "간지 제목")[0].text_frame.text for s in slides if _named(s, "간지 제목")]
    assert divs == ["과제", "제안", "실행"]
    agenda = _texts(slides[1])
    assert "효과" not in agenda


def test_slide_rewrite_keeps_section(app, user_client, db, settings, fake_claude):
    p = outlined_proposal(db, settings)
    slides = list(p.outline["slides"])
    slides[3] = {**slides[3], "section": "제안"}
    p.outline = {**p.outline, "slides": slides}
    db.commit()
    new = {"kind": "table", "title": "새 장", "key_message": "결론", "section": "엉뚱한 섹션", "columns": ["a", "b"], "rows": [["1", "2"]], "sources": [], "needs_check": []}
    fake_claude.set(mode="ok", result=json.dumps(new, ensure_ascii=False))
    r = user_client.post(f"/proposals/{p.id}/outline/slides/3/ai", data={"instruction": ""}, follow_redirects=False)
    assert r.status_code == 303
    process_next(app.state.session_factory, app.state.runner, settings)
    db.refresh(p)
    assert p.outline["slides"][3]["title"] == "새 장" and p.outline["slides"][3]["section"] == "제안"


def test_comparison_tall_cells_fall_back(tmp_path):
    from app import deck_layouts

    tall = {**VARIANT_SLIDES["comparison"], "rows": [[f"항목 {i}", "가나다라마바사아자차카타파하 " * 3, "✓", "✗"] for i in range(7)]}
    assert not deck_layouts.fits(tall)
    assert deck_layouts.fits(VARIANT_SLIDES["comparison"])


def test_new_slides_no_false_warnings(tmp_path):
    prs, stats = _variant_deck(tmp_path, *VARIANT_SLIDES.values())
    noisy = {"#21 좌우 라인 정렬", "면 색 5종 초과", "#15 세로 컬러바", "#28-W 글자 넘침", "#9 카드 라인"}
    found = [(f["gate"], f["slide"]) for f in stats["quality"] if f["gate"] in noisy]
    assert not found, found
