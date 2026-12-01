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
    assert not [c for c in used if deck_gates._is_blue(c)]
    assert "C00000" in used and "2B2B2D" in used


def test_quality_gate_has_no_palette_warning(tmp_path):
    _, stats = _build(tmp_path)
    names = [f["gate"] for f in stats["quality"]]
    assert not [n for n in names if "팔레트" in n or "차트 색" in n or "오렌지" in n or "강조색" in n], names


def test_export_rules_name_company_colors():
    from app.outline_export import design_rules

    text = "\n".join(design_rules())
    assert "블루" not in text and "오렌지" not in text
    assert "C00000" in text and "706F6F" in text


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
        svg = deck_art.ART_DIR / f"{art_id}.svg"
        png = deck_art.art_path(art_id)
        assert svg.is_file() and png is not None and png.is_file(), art_id
        assert not re.search("[가-힣]", svg.read_text(encoding="utf-8")), art_id  # 그림에 한국어 글자를 굽지 않는다
        with Image.open(png) as im:
            assert im.size == (1640, 2160), art_id


def test_clean_art():
    from app import deck_art

    assert deck_art.clean_art(" Solar ") == "solar"
    assert deck_art.clean_art("없음") == deck_art.clean_art(None) == deck_art.clean_art("") == "engineering"
    assert deck_art.art_path("nope") is None


def test_prompt_lines():
    from app import deck_art

    lines = deck_art.prompt_lines().splitlines()
    assert len(lines) == 19 and lines[0].startswith("- building-energy: ")
