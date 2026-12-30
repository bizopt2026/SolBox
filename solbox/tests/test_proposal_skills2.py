"""제안서 스킬 2: 회사 테마(팔레트·로고)와 새 표지(그림 19종·핵심 세 마디)."""
import io
from datetime import date
from pathlib import Path

import pytest
from pptx import Presentation

from app import deck, deck_gates
from app.deck import build_deck
from tests.conftest import outlined_proposal, sample_outline

_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _build(tmp_path, outline=None, name="d.pptx", **kw):
    out = tmp_path / name
    stats: dict = {}
    build_deck(outline or sample_outline(8), out, audience=kw.pop("audience", "customer"), customer_name=kw.pop("customer_name", "한빛시청"),
               today=date(2026, 12, 1), stats=stats, **kw)
    return Presentation(str(out)), stats


def _colors(prs) -> set[str]:
    return {c.get("val", "").upper() for s in prs.slides for c in s._element.iter(f"{_A}srgbClr")}


# ---------------------------------------------------------------- Task 1: 회사 팔레트


def test_deck_uses_company_palette(tmp_path):
    prs, _ = _build(tmp_path)
    used = _colors(prs)
    assert used <= deck_gates.PALETTE, sorted(used - deck_gates.PALETTE)
    assert not used & deck_gates.PALETTE_RETIRED  # 옛 파랑·오렌지·회색빨강 팔레트는 나오지 않는다 (P1 은 일부러 푸른 슬레이트)
    assert "6FA3B3" in used and "4A6580" in used and not used & {"C00000", "2B2B2D", "706F6F"}  # P1 미스트 슬레이트 (개정 2026-12-02)


def test_quality_gate_has_no_palette_warning(tmp_path):
    _, stats = _build(tmp_path)
    names = [f["gate"] for f in stats["quality"]]
    assert not [n for n in names if "팔레트" in n or "차트 색" in n or "오렌지" in n or "강조색" in n], names


def test_export_rules_name_company_colors():
    from app.outline_export import design_rules

    text = "\n".join(design_rules())
    assert "블루" not in text and "오렌지" not in text and "빨강" not in text
    assert "6FA3B3" in text and "4A6580" in text


# ---------------------------------------------------------------- Task 2: 로고·회사 이름 설정


def _png(path: Path, size=(440, 142), color=(112, 111, 111)) -> Path:
    from PIL import Image

    Image.new("RGB", size, color).save(path)
    return path


def _logos(slide):
    return [sh for sh in slide.shapes if sh.name == "로고"]


def test_config_logo_settings(tmp_path):
    from app.config import load_settings

    cfg = tmp_path / "config.toml"
    base = 'data_dir = "data"\nsecret_key = "' + "k" * 20 + '"\n'
    cfg.write_text(base, encoding="utf-8")
    s = load_settings(cfg)
    assert (s.deck_logo, s.deck_logo_small, s.deck_company) == (None, None, "")
    cfg.write_text(base + 'deck_logo = "brand/logo.png"\ndeck_logo_small = ""\ndeck_company = " kt engineering "\n', encoding="utf-8")
    s = load_settings(cfg)
    assert s.deck_logo == tmp_path.resolve() / "brand" / "logo.png" and s.deck_logo_small is None and s.deck_company == "kt engineering"


def test_body_logo_drawn(tmp_path):
    logo = _png(tmp_path / "logo.png")
    prs, stats = _build(tmp_path, logo=logo)
    body = list(prs.slides)[1:]
    assert all(len(_logos(s)) == 1 for s in body)
    for s in body:
        pic = _logos(s)[0]
        assert abs(pic.height / 914400 - 0.28) < 0.01 and abs((pic.left + pic.width) / 914400 - deck.RIGHT) < 0.01
    assert not [f for f in stats["quality"] if f["gate"] == "#6 로고"]


def test_logo_small_preferred(tmp_path):
    big, small = _png(tmp_path / "big.png", (440, 142)), _png(tmp_path / "small.png", (200, 100), (192, 0, 0))
    prs, _ = _build(tmp_path, logo=big, logo_small=small)
    pic = _logos(list(prs.slides)[1])[0]
    assert abs(pic.width / pic.height - 2.0) < 0.05


def test_bad_logo_file(tmp_path):
    bad = tmp_path / "logo.png"
    bad.write_text("그림 아님", encoding="utf-8")
    prs, stats = _build(tmp_path, logo=bad)
    assert not [sh for s in prs.slides for sh in _logos(s)]
    assert [f["gate"] for f in stats["quality"] if f["slide"] is None] == ["#6 로고"]


def test_no_logo_no_text_logo(tmp_path):
    prs, _ = _build(tmp_path, company="kt engineering")
    for s in list(prs.slides)[1:]:
        assert not _logos(s)
        assert not [sh for sh in s.shapes if sh.has_text_frame and sh.text_frame.text.strip().lower() in ("kt", "kt engineering")]


# ---------------------------------------------------------------- Task 3: 표지 그림 19종

ART_IDS = ("building-energy hvac solar ess power-grid metering-iot telecom-5g fiber datacenter ai-platform "
           "streetlight smart-city cctv-control road-its railway safety-disaster smart-factory water engineering").split()


def test_art_registry():
    from app import deck_art

    assert deck_art.art_ids() == ART_IDS and deck_art.DEFAULT_ART == "engineering"
    assert all(a.name.strip() and a.when.strip() for a in deck_art.ARTS)


def test_art_files_exist():
    import re

    from PIL import Image

    from app import deck_art

    for art_id in ART_IDS:
        jpg = deck_art.art_path(art_id)
        assert jpg is not None and jpg.suffix == ".jpg", art_id
        with Image.open(jpg) as im:
            assert im.size == deck_art.ART_PX == (2400, 1350), art_id
            left = im.crop((0, 0, 600, 1350)).convert("L").resize((1, 1)).getpixel((0, 0))
            assert left < 40, art_id  # 왼쪽 글 자리는 짙다 (흰 글자가 읽힌다)
    assert not list(deck_art.ART_DIR.glob("*.svg")) and not list(deck_art.ART_DIR.glob("*.png"))  # 옛 선 그림은 없다
    script = (deck_art.ART_DIR.parents[2] / "scripts" / "render_deck_art.js").read_text(encoding="utf-8")
    assert all(f"{a}" in script for a in ART_IDS) and not re.search("[가-힣]", (deck_art.ART_DIR.parents[2] / "scripts" / "deck_art" / "kv.html").read_text(encoding="utf-8").split("<script>")[1].split("//")[0])


def test_clean_art():
    from app import deck_art

    assert deck_art.clean_art(" Solar ") == "solar"
    assert deck_art.clean_art("없음") == deck_art.clean_art(None) == deck_art.clean_art("") == "engineering"
    assert deck_art.art_path("nope") is None


def test_prompt_lines():
    from app import deck_art

    lines = deck_art.prompt_lines().splitlines()
    assert len(lines) == 19 and lines[0].startswith("- building-energy: ")


# ---------------------------------------------------------------- Task 4: 새 표지

EMU = 914400


def _named(slide, name):
    return [sh for sh in slide.shapes if sh.name == name]


def _text(slide, name):
    return "\n".join(sh.text_frame.text for sh in _named(slide, name))


def _cover_outline(**cover):
    o = sample_outline(8)
    o["slides"][0] = {"kind": "cover", "title": "공공청사 2곳 BEMS 실증으로 시작하는 전력비 절감", "subtitle": "예산 편성 전에 효과를 확인해요", **cover}
    o["slides"][1] = {**o["slides"][1], "bullets": ["청사 2곳 실증", "설치 2주"]}
    return o


def _inside(sh):
    return sh.left >= 0 and sh.top >= 0 and sh.left + sh.width <= int(13.334 * EMU) and sh.top + sh.height <= int(7.501 * EMU)


def test_cover_layout(tmp_path):
    logo = _png(tmp_path / "logo.png")
    o = _cover_outline(cover_art="solar", cover_facts=[{"value": "2곳", "label": "실증 청사"}, {"value": "2주", "label": "설치 기간"}, {"value": "6월 전", "label": "결과 보고"}])
    prs, stats = _build(tmp_path, o, logo=logo, company="kt engineering", team="에너지팀", customer_line="한빛시청 귀중 · 공공청사 에너지 효율화")
    cover = prs.slides[0]
    assert len(_named(cover, "로고")) == 1 and len(_named(cover, "표지 그림")) == 1
    assert _text(cover, "고객 줄") == "한빛시청 귀중 · 공공청사 에너지 효율화"
    assert _text(cover, "표지 제목").replace("\v", " ") == "공공청사 2곳 BEMS 실증으로 시작하는 전력비 절감"
    assert _text(cover, "표지 요약") == "예산 편성 전에 효과를 확인해요"
    assert [sh.text_frame.text for sh in _named(cover, "세 마디 값")] == ["2곳", "2주", "6월 전"]
    assert [sh.text_frame.text for sh in _named(cover, "세 마디 이름")] == ["실증 청사", "설치 기간", "결과 보고"]
    assert _text(cover, "날짜") == "제안일  2026. 12. 1." and _text(cover, "제안 부서") == "제안  kt engineering 에너지팀"
    art = _named(cover, "표지 그림")[0]
    assert art.left == 0 and art.top == 0 and abs(art.width / EMU - 13.333) < 0.01 and abs(art.height / EMU - 7.5) < 0.01  # 장 전체 ("나" 구조)
    assert cover.shapes[0].name == "표지 그림"  # 그림이 맨 아래, 글이 그 위
    title_run = _named(cover, "표지 제목")[0].text_frame.paragraphs[0].runs[0]
    assert str(title_run.font.color.rgb) == "FFFFFF"
    assert all(_inside(sh) for sh in cover.shapes)
    assert not [f for f in stats["quality"] if f["slide"] == 1 and f["level"] == "error"], stats["quality"]


def test_cover_long_texts_fit(tmp_path):
    o = _cover_outline(title="가" * 80, subtitle="나" * 120)
    prs, _ = _build(tmp_path, o, customer_line="다" * 40 + " 귀중")
    cover = prs.slides[0]
    for name, pt_min in (("표지 제목", deck.T_H1), ("표지 요약", deck.T_SMALL), ("고객 줄", deck.T_SMALL)):
        sh = _named(cover, name)[0]
        size = sh.text_frame.paragraphs[0].runs[0].font.size.pt
        fit = sh.text_frame._txBody.find(f"{_A}bodyPr/{_A}normAutofit")
        scale = int(fit.get("fontScale", "100000")) / 100000 if fit is not None else 1.0
        lines = deck._est_lines(sh.text_frame.text, size * scale, sh.width / EMU)
        assert lines * deck._line_h(size * scale, 1.0) <= sh.height / EMU + 0.05, name
        assert size >= pt_min and _inside(sh)


def test_old_cover_outline(tmp_path):
    o = sample_outline(8)
    o["slides"][0] = {"kind": "cover", "title": "전력비 절감 제안", "subtitle": "한빛시청 · 2026.11"}
    prs, _ = _build(tmp_path, o)
    cover = prs.slides[0]
    assert not _named(cover, "표지 요약") and not _named(cover, "세 마디 값")
    assert _named(cover, "표지 그림")[0].image.sha1 == _art_sha("engineering")
    assert _text(cover, "고객 줄") == "한빛시청 귀중"


def _art_sha(art_id):
    import hashlib

    from app import deck_art

    return hashlib.sha1(deck_art.art_path(art_id).read_bytes()).hexdigest()


def test_cover_group_line(tmp_path):
    prs, _ = _build(tmp_path, _cover_outline(), customer_name="전국 지자체", customer_line="전국 지자체 귀중")
    assert _text(prs.slides[0], "고객 줄") == "전국 지자체 귀중"


def test_cover_without_logo_and_team(tmp_path):
    prs, _ = _build(tmp_path, _cover_outline())
    cover = prs.slides[0]
    assert not _named(cover, "로고") and not _named(cover, "제안 부서") and _text(cover, "날짜").startswith("제안일")
    prs, _ = _build(tmp_path, _cover_outline(), name="t.pptx", team="에너지팀")
    assert _text(prs.slides[0], "제안 부서") == "제안  에너지팀"


def test_cover_every_art(tmp_path):
    for art_id in ART_IDS:
        prs, stats = _build(tmp_path, _cover_outline(cover_art=art_id), name=f"{art_id}.pptx")
        assert _named(prs.slides[0], "표지 그림")[0].image.sha1 == _art_sha(art_id)
        assert not [f for f in stats["quality"] if f["gate"] == "#6 표지 그림"]
    prs, _ = _build(tmp_path, _cover_outline(cover_art="unknown"), name="u.pptx")
    assert _named(prs.slides[0], "표지 그림")[0].image.sha1 == _art_sha("engineering")


def test_cover_missing_art_file(tmp_path):
    prs, stats = _build(tmp_path, _cover_outline(cover_art="solar"), art_dir=tmp_path / "없는 폴더")
    assert not _named(prs.slides[0], "표지 그림") and _named(prs.slides[0], "표지 그림 면")
    assert "#6 표지 그림" in [f["gate"] for f in stats["quality"]]


def test_cover_no_background_image(tmp_path):
    bg = _png(tmp_path / "bg.png", (160, 90), (240, 240, 240))
    prs, _ = _build(tmp_path, _cover_outline(), background=bg)
    assert not _named(prs.slides[0], "배경") and _named(prs.slides[1], "배경")


def test_internal_deck_same_cover(tmp_path):
    prs, _ = _build(tmp_path, _cover_outline(cover_art="water"), audience="internal")
    assert _named(prs.slides[0], "표지 그림")[0].image.sha1 == _art_sha("water")


def test_route_passes_team_and_company(user_client, db, settings, tmp_path):
    from app.models import Team, User

    p = outlined_proposal(db, settings)
    team = Team(name="에너지사업팀")
    db.add(team)
    db.flush()
    for u in db.query(User).all():
        u.team_id = team.id
    db.commit()
    settings.deck_company = "kt engineering"
    assert user_client.post(f"/proposals/{p.id}/deck", follow_redirects=False).status_code == 303
    db.refresh(p)
    prs = Presentation(str(settings.decks_dir / str(p.id) / p.deck_name))
    assert _text(prs.slides[0], "제안 부서") == "제안  kt engineering 에너지사업팀"
    assert _text(prs.slides[0], "고객 줄").startswith(p.customer.name + " 귀중 · ")


# ---------------------------------------------------------------- Task 5: AI가 채우는 표지 칸·편집 폼·검사

import json  # noqa: E402

from app.ai.queue import process_next  # noqa: E402
from app.proposals import clean_cover_facts  # noqa: E402
from tests.conftest import refining_proposal  # noqa: E402

BODY = [{"kind": "bullets", "title": "범위", "bullets": ["청사 2곳 실증", "설치 2주"]}]


def test_clean_cover_facts():
    facts = [{"value": " 2곳 ", "label": "실증 청사"}, {"value": "30%", "label": "절감"}, {"value": "6월 전", "label": "결과 보고"},
             {"value": "", "label": "빈 값"}, {"value": "조달 등록", "label": "구매 방식이 아주 긴 이름이에요"}, {"value": "2주", "label": "설치"}]
    out = clean_cover_facts(facts, BODY)
    assert out == [{"value": "2곳", "label": "실증 청사"}, {"value": "조달 등록", "label": "구매 방식이 아주"}, {"value": "2주", "label": "설치"}]


def test_clean_cover_facts_value_cut():
    assert clean_cover_facts([{"value": "가나다라마바사아자차", "label": "이름"}], BODY)[0]["value"] == "가나다라마바사아"


def test_clean_outline_cover_fields(tmp_path):
    from app.ai.proposal_tasks import Outline
    from app.proposals import clean_outline

    o = sample_outline(8)
    o["slides"][0] = {"kind": "cover", "title": "제목", "cover_art": "UNKNOWN", "cover_facts": [{"value": "99%", "label": "절감"}]}
    o["slides"][2] = {**o["slides"][2], "cover_art": "solar", "cover_facts": [{"value": "1", "label": "x"}]}
    out = clean_outline(Outline.model_validate(o), tmp_path)
    assert out["slides"][0]["cover_art"] == "engineering" and out["slides"][0]["cover_facts"] == []
    assert out["slides"][2]["cover_art"] == "" and out["slides"][2]["cover_facts"] == []


def test_outline_prompt_lists_art(app, user_client, db, settings, fake_claude):
    p = refining_proposal(db, settings)
    fake_claude.set(mode="ok", result=json.dumps(sample_outline(8), ensure_ascii=False))
    user_client.post(f"/proposals/{p.id}/outline", data={"instruction": ""})
    process_next(app.state.session_factory, app.state.runner, settings)
    stdin = fake_claude.calls()[0]["stdin"]
    assert all(f"- {a}: " in stdin for a in ART_IDS) and "cover_facts" in stdin and "고객명 · 날짜" not in stdin


def test_review_counts_cover_facts():
    from app.proposals import accept_review

    draft = sample_outline(8)
    reviewed = json.loads(json.dumps(draft))
    reviewed["slides"][0]["cover_facts"] = [{"value": "77%", "label": "절감"}]
    accepted, why = accept_review(draft, reviewed)
    assert accepted is None and "77" in why


def test_form_cover_facts_parsing():
    from app.proposals import slide_from_form, slide_to_form

    s = slide_from_form("cover", {"title": "t", "cover_art": "water", "cover_facts": "2곳 | 실증 청사\n\n6월 전\nA|B\nC|D"})
    assert s["cover_art"] == "water"
    assert s["cover_facts"] == [{"value": "2곳", "label": "실증 청사"}, {"value": "6월 전", "label": ""}, {"value": "A", "label": "B"}]
    form = slide_to_form(s)
    assert form["cover_art"] == "water" and form["cover_facts"] == "2곳 | 실증 청사\n6월 전\nA | B"
    assert slide_from_form("cover", {"title": "t", "cover_art": "nope"})["cover_art"] == "engineering"


def test_form_cover_art_saved(user_client, db, settings):
    p = outlined_proposal(db, settings)
    page = user_client.get(f"/proposals/{p.id}/outline?open=0").text
    assert 'name="cover_art"' in page and "태양광 발전" in page and 'name="cover_facts"' in page
    r = user_client.post(f"/proposals/{p.id}/outline/slides/0", data={"kind": "cover", "title": "새 제목", "cover_art": "solar", "cover_facts": "99% | 절감"},
                         follow_redirects=False)
    assert r.status_code == 303
    db.refresh(p)
    assert p.outline["slides"][0]["cover_art"] == "solar" and p.outline["slides"][0]["cover_facts"] == [{"value": "99%", "label": "절감"}]
    page = user_client.get(f"/proposals/{p.id}/outline?open=0").text
    assert '<option value="solar" selected>' in page


def test_gate_cover_fact_numbers(tmp_path):
    o = _cover_outline(cover_facts=[{"value": "99%", "label": "절감"}, {"value": "2곳", "label": "실증"}])
    _, stats = _build(tmp_path, o)
    found = [f for f in stats["quality"] if f["gate"] == "표지 세 마디"]
    assert len(found) == 1 and "99" in found[0]["text"] and "2" not in found[0]["text"].split(":")[-1].replace("99", "")


# ---------------------------------------------------------------- 최종 검토 고침


def test_customer_deck_scrubs_cover_facts(tmp_path):
    o = _cover_outline(cover_facts=[{"value": "bms/1", "label": "projects/3"}, {"value": "2곳", "label": "실증 청사"}])
    prs, stats = _build(tmp_path, o)
    texts = [sh.text_frame.text for sh in prs.slides[0].shapes if sh.has_text_frame]
    assert not [t for t in texts if "bms/1" in t or "projects/3" in t] and stats["removed"] >= 1
    assert "2곳" in texts


def _lum(hex6: str) -> float:
    r, g, b = (int(hex6[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


@pytest.mark.parametrize("count", [3, 4])
def test_series_colors_distinguishable(count):
    for colors in (deck._series_colors(count), deck._doughnut_colors(count)):
        lums = sorted(_lum(str(c)) for c in colors)
        assert len(colors) == count and min(b - a for a, b in zip(lums, lums[1:])) >= 25, [str(c) for c in colors]
        assert {str(c) for c in colors} <= deck_gates.PALETTE


def test_summary_with_customer_name_kept(tmp_path):
    o = _cover_outline(subtitle="한빛시청 청사 전력비를 실증으로 먼저 줄이에요")
    prs, _ = _build(tmp_path, o)
    assert _text(prs.slides[0], "표지 요약") == "한빛시청 청사 전력비를 실증으로 먼저 줄이에요"
    for old in ("한빛시청", "한빛시청 · 2026.11", "한빛시청 · 2026. 11. 30.", "한빛시청 · 2026-11-30"):
        prs, _ = _build(tmp_path, _cover_outline(subtitle=old), name="o.pptx")
        assert not _named(prs.slides[0], "표지 요약"), old


def test_skill_select_timeout_allows_real_cli():
    from app.ai import proposal_tasks

    assert proposal_tasks.SKILL_SELECT_TIMEOUT_S >= 180  # 실제 CLI 로 90초에 끝나지 않은 일이 있었다 (2026-12-01 시범)


# ---------------------------------------------------------------- 개정 2026-12-02: 흰색 로고


def _logo_like(path: Path) -> Path:
    """흰 바탕 + 회색 글자 + 빨간 막대 (회사 로고 모양)."""
    from PIL import Image, ImageDraw

    im = Image.new("RGB", (220, 71), (255, 255, 255))
    d = ImageDraw.Draw(im)
    d.rectangle((10, 10, 120, 30), fill=(112, 111, 111))
    d.rectangle((10, 45, 13, 60), fill=(192, 0, 0))
    im.save(path)
    return path


def test_white_logo_conversion(tmp_path):
    from PIL import Image

    data = deck.white_logo(_logo_like(tmp_path / "l.png").read_bytes())
    im = Image.open(io.BytesIO(data)).convert("RGBA")
    assert im.getpixel((2, 2))[3] == 0  # 흰 바탕은 투명
    assert im.getpixel((50, 20))[:3] == (255, 255, 255) and im.getpixel((50, 20))[3] > 200  # 회색 글자는 흰색
    assert im.getpixel((11, 50))[:3] == (192, 0, 0)  # 빨간 막대는 그대로
    assert deck.white_logo(b"not an image") is None and deck.white_logo(None) is None


def test_cover_uses_white_logo_and_override(tmp_path):
    logo = _logo_like(tmp_path / "l.png")
    prs, _ = _build(tmp_path, _cover_outline(), logo=logo)
    from PIL import Image

    pic = _named(prs.slides[0], "로고")[0]
    im = Image.open(io.BytesIO(pic.image.blob)).convert("RGBA")
    assert im.getpixel((2, 2))[3] == 0 and im.getpixel((50, 20))[:3] == (255, 255, 255)  # 표지는 흰색판
    body = _named(prs.slides[1], "로고")[0]
    assert Image.open(io.BytesIO(body.image.blob)).convert("RGB").getpixel((50, 20)) == (112, 111, 111)  # 본문 장은 원래 로고
    white = _png(tmp_path / "w.png", (300, 100), (255, 255, 255))
    prs, _ = _build(tmp_path, _cover_outline(), name="o.pptx", logo=logo, logo_white=white)
    assert _named(prs.slides[0], "로고")[0].image.sha1 == __import__("hashlib").sha1(white.read_bytes()).hexdigest()


def test_config_logo_white(tmp_path):
    from app.config import load_settings

    cfg = tmp_path / "config.toml"
    cfg.write_text('data_dir = "data"\nsecret_key = "' + "k" * 20 + '"\ndeck_logo_white = "brand/w.png"\n', encoding="utf-8")
    assert load_settings(cfg).deck_logo_white == tmp_path.resolve() / "brand" / "w.png"


def test_wide_logo_not_squashed(tmp_path):
    prs, _ = _build(tmp_path, _cover_outline(), logo=_png(tmp_path / "wide.png", (3000, 100)))
    pic = _named(prs.slides[0], "로고")[0]
    assert abs(pic.width / pic.height - 30) < 0.5 and pic.width / EMU <= 6.21
