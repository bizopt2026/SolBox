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
