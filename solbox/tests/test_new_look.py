"""새 모양 1 (모양 규칙 2판, 2027-01-01): 구역과 상자, 버튼, 배지, 알림, 그리고 어느 화면에서도 빠지면 안 되는 AI 표시."""
import re
from pathlib import Path

import pytest

from app import ontology
from tests.css_tokens import APP_CSS, resolved, tokens

ROOT = Path(__file__).resolve().parents[1] / "app"
CSS = resolved()


def _rule(selector: str) -> str:
    """값으로 푼 규칙 하나의 선언."""
    found = re.search(rf"(?:^|\n){re.escape(selector)} \{{([^}}]*)\}}", CSS)
    assert found, selector
    return found.group(1)


def _html(name: str) -> str:
    return (ROOT / "templates" / name).read_text(encoding="utf-8")


def _contrast(a: str, b: str) -> float:
    def light(h):
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        r, g, b_ = (x / 12.92 if x <= .03928 else ((x + .055) / 1.055) ** 2.4 for x in c)
        return .2126 * r + .7152 * g + .0722 * b_
    x, y = sorted((light(a), light(b)), reverse=True)
    return (x + .05) / (y + .05)


def test_text_and_fields_are_easy_to_see_on_white():
    t = tokens(APP_CSS.read_text(encoding="utf-8"))
    assert all(_contrast(t[k], "#ffffff") >= 4.5 for k in ("--ink", "--ink-2", "--ink-3", "--brand", "--ok", "--warn", "--bad"))
    assert all(_contrast(t[k], t[k + "-soft"]) >= 4.5 for k in ("--ok", "--warn", "--bad", "--slate"))
    assert _contrast(t["--field-line"], "#ffffff") >= 3 and _contrast(t["--bar"], "#ffffff") >= 3


def test_a_section_has_no_box_and_a_boxed_card_does():
    assert not re.search(r"border|background|shadow", _rule(".card"))
    box = _rule(".card.boxed, .form-page > .formsec")
    assert "border: 1px solid" in box and "--card-pad: var(--box-pad)" in box
    assert "border-bottom: 1px solid" in _rule(".card > h2:first-child, .card-head")
    assert not re.search(r"border|background|shadow", _rule(".tablewrap"))


BOXED = {  # 입력 묶음, 고르는 카드, 확인을 기다리는 칸
    "auth/login.html": 1, "activities/new.html": 1, "bms/form.html": 2, "contacts/form.html": 1, "contracts/form.html": 6, "customers/form.html": 1,
    "initiatives/form.html": 2, "intake/cards.html": 1, "intake/new.html": 1, "intake/_item_activity.html": 1, "intake/_item_solution.html": 1,
    "merge/preview.html": 2, "needs/form.html": 1, "opportunities/close.html": 1, "opportunities/convert.html": 1, "partners/form.html": 1,
    "projects/form.html": 1, "proposals/_directions.html": 1, "proposals/new.html": 1, "proposals/outline.html": 1, "reports/new.html": 1,
    "reports/_plan.html": 1, "solutions/form.html": 1, "strategies/form.html": 1, "activities/detail.html": 1, "team_chat/_card.html": 1}


@pytest.mark.parametrize("name, least", sorted(BOXED.items()))
def test_places_that_need_a_box_keep_it(name, least):
    assert len(re.findall(r'class="card(?: [\w-]+)* boxed\b', _html(name))) >= least


def test_three_kinds_of_button_and_big_enough_to_press():
    assert "min-height: var(--ctl)" in _rule("button, .button") and tokens(APP_CSS.read_text(encoding="utf-8"))["--ctl"] == "38px"
    assert "background: transparent" in _rule("button.ghost, .button.ghost") and f"color: {tokens(APP_CSS.read_text(encoding='utf-8'))['--brand']}" in _rule("button.ghost, .button.ghost")
    assert re.search(r"@media \(max-width: 759px\) \{ :root \{[^}]*--ctl: 44px; --ctl-sm: 44px;", APP_CSS.read_text(encoding="utf-8"))


def test_only_late_wrong_and_to_check_badges_have_a_colour():
    grey = _rule(".badge.quiet")
    assert _rule(".badge.tone-brand, .badge.tone-violet, .badge.tone-ok, .badge.tone-slate") == grey
    assert _rule(".badge.tone-warn") != grey != _rule(".badge.tone-bad")
    assert ontology.tone_class("opportunity_stage", "proposing") == "tone-warn quiet" and ontology.tone_class("opportunity_stage", "lost") == "tone-bad quiet"
    assert ontology.tone_class("activity_review", "pending") == "tone-warn" and ontology.tone_class("job_status", "failed") == "tone-bad"
    assert ontology.ALERT_LISTS <= set(ontology.CODE_TONES) and all(code in ontology.CODE_TONES[key] for key, code in ontology.ALERT_CODES)
    assert CSS.index("\n.badge.quiet {") > CSS.index("\n.badge.tone-bad {")  # 나중 규칙이 회색으로 덮는다


def test_notices_speak_with_a_line_not_a_painted_box():
    for rule in (_rule(".flash"), _rule(".notice, p.error, div.error, section.error")):
        assert "border-left: 4px solid" in rule and "background" not in rule
    assert "background" in _rule("p.error, div.error, section.error")


def test_the_dotted_line_means_only_unchecked_ai_text():
    assert re.search(r"border-left: 3px dotted", _rule(".ai-draft"))
    others = [r for r in re.findall(r"\n([^{}\n]+) \{[^}]*border(?:-left)?: [^;}]*dotted", CSS) if ".ai-draft" not in r]
    assert others == []


UNCHECKED = ["opportunities/_brief.html", "opportunities/_ai.html", "opportunities/analysis.html", "bms/detail.html", "dept_opps/detail.html", "dept_opps/themes.html",
             "solutions/detail.html", "solutions/form.html", "activities/draft.html", "activities/_review.html", "proposals/_directions.html", "reports/_draft.html",
             "reports/_notes.html", "reports/_result.html", "intake/detail.html"]


@pytest.mark.parametrize("name", UNCHECKED)
def test_unchecked_ai_text_keeps_its_line_and_its_words(name):
    page = _html(name)
    assert "ai-draft" in page and ("AI_UNCHECKED" in page or "ai_line(" in page or "아직 확인 안 함" in page)


NO_SOURCE = ["opportunities/_ai.html", "alignment/_card.html", "ai_inbox.html", "cowork/_thread.html", "proposals/_directions.html", "proposals/outline.html",
             "dept_opps/detail.html", "research/_parts.html"]


@pytest.mark.parametrize("name", NO_SOURCE)
def test_a_sentence_without_a_source_is_marked_everywhere(name):
    assert "no-src" in _html(name) or "unsourced(" in _html(name)


def test_no_source_is_seen_without_colour():
    assert 'content: "?"' in _rule(".unsourced::before, .no-src.alone::before") and "wavy" in _rule(".unsourced")
    macros = _html("_macros.html")
    assert "출처 없음" in macros and 'class="unsourced"' in macros
