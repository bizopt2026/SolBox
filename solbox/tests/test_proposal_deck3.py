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
