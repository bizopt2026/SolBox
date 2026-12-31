"""옛 모양으로 온 AI 구성안을 근거를 함께 보이는 모양으로 올리기, 요약 카드 글, 추천 열, 아이콘 묶음 (사용자 요청 2026-12-31 "품질이 그대로인거 같은데")."""
import copy
import json

import pytest

from app import deck, deck_evidence, deck_layouts, deck_promote
from app.ai.proposal_tasks import AISlide
from app.proposals import _visible_texts, clean_outline, slide_from_form, slide_to_form
from test_deck_evidence import FOUR, SUMMARY, _build, _clean, _page, _text
from conftest import outlined_proposal, refining_proposal, sample_outline
from test_job_progress import _finish, _start

R = ["solutions/1/card.md"]


def _old(variant):
    """새 모양과 같은 내용을 옛 모양으로 적은 장."""
    s = copy.deepcopy(FOUR[variant])
    if variant == "chart_reasons":
        s.update(variant="icon_cards", left_title="", kpis=[])
    elif variant == "steps_evidence":
        s.update(variant="roadmap", left_title="", right_title="", right=[], icons=s["icons"][:5])
    elif variant == "split_causes":
        s["variant"] = "icon_cards"
    else:
        s["variant"] = ""
    return s


def _kept(slide):
    """모양 이름을 뺀 장의 모든 내용."""
    return {k: v for k, v in slide.items() if k != "variant"}


@pytest.mark.parametrize("variant", list(FOUR))
def test_old_layout_is_raised_without_touching_a_word(tmp_path, variant):
    before = [copy.deepcopy(FOUR["split_causes"])] if variant == "cause_method" else []
    slides = _clean(tmp_path, *before, _old(variant))
    raised, count = deck_promote.promote(slides)
    assert count == 1 and raised[-1]["variant"] == variant
    assert [_kept(s) for s in raised] == [_kept(s) for s in slides]  # 글·숫자·출처·확인할 점·아이콘이 그대로다
    assert deck_promote.evidence_count(raised) == 1 + len(before)
    page = _page(_build(tmp_path, raised)[0], variant)
    shown = _text(page)
    for text in [t for b in slides[-1]["bullets"] for t in b.split(": ")] + slides[-1]["remains"] + [n["label"] for n in slides[-1]["nodes"]] + [st["name"] for st in slides[-1]["steps"]]:
        assert text in shown, text


def test_both_messages_survive_when_steps_are_raised(tmp_path):
    """보조 그래프가 있는 로드맵에는 결론 띠가 있다. 부제도 있으면 옮길 데가 없으므로 띠를 둔 채로 올린다."""
    s = {**_old("steps_evidence"), "key_message": "밸브가 먼저 잠겨 손실이 커지지 않습니다", "subtitle": "센서가 압력을 재고 밸브가 잠깁니다"}
    raised, count = deck_promote.promote(_clean(tmp_path, s))
    assert count == 1
    prs, quality = _build(tmp_path, raised)
    text = _text(_page(prs, "steps_evidence"))
    assert s["key_message"] in text and s["subtitle"] in text
    assert not [q for q in quality if "결론 문장" in str(q)]


@pytest.mark.parametrize("why, change", [
    ("그래프가 없다", {"series": [], "categories": []}),
    ("남는 문제가 있다", {"remains": ["점검일이 없음", "값을 모름", "품의가 늦어짐"]}),
    ("설명이 없는 줄이 있다", {"bullets": ["점검 제외", "부분 교체: 새 구역에만 계측기가 있습니다", "예산 승인: 손실 금액이 보이지 않습니다"]}),
    ("한 장에 들어가지 않는다", {"bullets": [f"까닭 {i}: " + "설비마다 점검 기준과 담당이 달라 같은 누설도 어떤 곳은 고치고 어떤 곳은 미뤄 둡니다 " * 3 for i in "가나다"]}),
])
def test_cards_stay_when_evidence_is_missing(tmp_path, why, change):
    slides = _clean(tmp_path, {**_old("chart_reasons"), **change})
    raised, count = deck_promote.promote(slides)
    assert count == 0 and raised == slides, why


def test_causes_without_two_sides_are_not_raised(tmp_path):
    slides = _clean(tmp_path, {**_old("split_causes"), "nodes": []})
    assert deck_promote.promote(slides) == (slides, 0)


def test_two_sides_that_cannot_be_drawn_become_a_check(tmp_path):
    long = {**_old("split_causes"), "bullets": [f"원인 {i}: " + "배관을 언제 놓았는지에 따라 점검 여부가 갈려 같은 공장에서도 손실을 모르는 곳이 남습니다 " * 3 for i in "가나다라"]}
    raised, count = deck_promote.promote(_clean(tmp_path, long))
    s = raised[-1]
    assert count == 0 and not s["nodes"]
    assert any(all(n["label"] in c for n in long["nodes"]) for c in s["needs_check"])


@pytest.mark.parametrize("change", [
    {"rows": [["배관 나이", *r[1:]] if i == 0 else r for i, r in enumerate(FOUR["cause_method"]["rows"])]},  # 이름 하나가 다르다
    {"rows": [[r[0], r[1].split(": ")[0], r[2]] for r in FOUR["cause_method"]["rows"]]},  # 방법에 설명이 없다
    {"columns": ["원인", "도입 방법"], "rows": [r[:2] for r in FOUR["cause_method"]["rows"]]},
])
def test_table_is_a_pair_only_when_names_match_letter_by_letter(tmp_path, change):
    slides = _clean(tmp_path, FOUR["split_causes"], {**_old("cause_method"), **change})
    assert deck_promote.promote(slides)[1] == 0


def test_table_before_the_cause_page_is_left_alone(tmp_path):
    slides = _clean(tmp_path, _old("cause_method"), FOUR["split_causes"])
    assert deck_promote.promote(slides)[1] == 0


def test_steps_with_tasks_and_the_summary_stay(tmp_path):
    steps = _old("steps_evidence")
    steps["steps"] = [{**st, "tasks": ["현장 확인"], "output": "점검표"} for st in steps["steps"]]
    slides = _clean(tmp_path, SUMMARY, steps)
    raised, count = deck_promote.promote(slides)
    assert count == 0 and [s["variant"] for s in raised] == [s["variant"] for s in slides]


def _run(app, user_client, db, settings, fake_claude, *, review, reviewed=None):
    settings.proposal_skills, settings.proposal_review = False, review
    p = refining_proposal(db, settings)
    o = sample_outline(8)
    o["slides"][3:3] = [{**_old("chart_reasons"), "sources": []}]
    draft = json.dumps(o, ensure_ascii=False)
    fake_claude.set(mode="ok", result=[draft, *([reviewed if reviewed is not None else draft] if review else [])])
    _start(user_client, p)
    assert _finish(app, settings, db, p).status == "done"
    return p


@pytest.mark.parametrize("review, reviewed, status", [(False, None, None), (True, None, "applied"), (True, "JSON 아님", "failed")])
def test_made_outline_is_raised_whatever_the_review_did(app, user_client, db, settings, fake_claude, review, reviewed, status):
    if reviewed:  # 형식 오류는 한 번 다시 묻는다
        settings.proposal_skills, settings.proposal_review = False, True
        p = refining_proposal(db, settings)
        o = sample_outline(8)
        o["slides"][3:3] = [{**_old("chart_reasons"), "sources": []}]
        fake_claude.set(mode="ok", result=[json.dumps(o, ensure_ascii=False), reviewed, reviewed])
        _start(user_client, p)
        assert _finish(app, settings, db, p).status == "done"
    else:
        p = _run(app, user_client, db, settings, fake_claude, review=review)
    assert (p.outline.get("review") or {}).get("status") == status
    assert [s["variant"] for s in p.outline["slides"]].count("chart_reasons") == 1
    assert "숫자나 근거를 함께 보이는 장 1장" in user_client.get(f"/proposals/{p.id}").text


def test_layout_the_user_picked_is_never_raised(app, user_client, db, settings, fake_claude):
    p = _run(app, user_client, db, settings, fake_claude, review=False)
    i = next(k for k, s in enumerate(p.outline["slides"]) if s["variant"] == "chart_reasons")
    form = {**slide_to_form(p.outline["slides"][i]), "kind": "bullets", "variant_bullets": "icon_cards", "ev_chart_title": ""}
    assert user_client.post(f"/proposals/{p.id}/outline/slides/{i}", data=form, follow_redirects=False).status_code == 303
    db.refresh(p)
    assert p.outline["slides"][i]["variant"] == "icon_cards"


# ---------------------------------------------------------------- 요약 카드 글

def _items(tmp_path, *slides):
    page = _page(_build(tmp_path, [SUMMARY, *slides])[0], "summary_flow")
    return [[p.text for p in sh.text_frame.paragraphs] for sh in page.shapes if sh.name == "요약 항목"]


def test_summary_items_say_more_than_a_name(tmp_path):
    cards = {"kind": "bullets", "variant": "icon_cards", "section": "과제", "title": "공기가 새고 있습니다", "bullets": ["높은 압력: 이음부가 먼저 벌어집니다", "점검 밖: 옛 배관은 목록에 없습니다", "밤 가동: 소리를 들을 사람이 없습니다"]}
    first = _items(tmp_path, cards, FOUR["cause_method"] | {"section": "제안"}, {**cards, "section": "효과"})[0]
    assert first[0] == "높은 압력: 이음부가 먼저 벌어집니다" and all(": " in x for x in first)


def test_summary_uses_titles_rather_than_bare_names(tmp_path):
    names = {"kind": "bullets", "variant": "icon_cards", "section": "과제", "title": "공기가 새고 있습니다", "bullets": ["높은 압력", "점검 밖", "밤 가동"]}
    more = {"kind": "chart", "section": "과제", "title": "이음부 손실이 가장 큽니다", "chart_type": "column", "categories": ["가", "나"], "series": [{"name": "손실", "values": [3, 5]}]}
    assert deck.summary_points(SUMMARY, [names, more])[0] == ["공기가 새고 있습니다", "이음부 손실이 가장 큽니다"]


def test_summary_items_from_the_outline_come_first(tmp_path):
    rows = [["옛 배관은 점검 목록에 없습니다", "새는 양을 모릅니다"], ["분기마다 전 구역을 잽니다", "달마다 쓴 만큼 냅니다"], ["손실을 석 달 안에 줄입니다", "담당자 출동이 줄어듭니다", "기록이 남습니다", "넷째는 뺍니다"]]
    s = _clean(tmp_path, {**SUMMARY, "rows": rows})[-1]
    assert s["rows"] == [r[:3] for r in rows] and all(t in _visible_texts(s) for r in s["rows"] for t in r)
    page = _page(_build(tmp_path, [s])[0], "summary_flow")
    got = [[p.text for p in sh.text_frame.paragraphs] for sh in page.shapes if sh.name == "요약 항목"]
    assert got == s["rows"]
    form = slide_to_form(s)
    assert form["rows"] == "" and slide_from_form("bullets", {**form, "variant_bullets": "summary_flow"})["rows"] == s["rows"]
    with pytest.raises(ValueError):
        slide_from_form("bullets", {**form, "variant_bullets": "icon_cards"})


def test_customer_copy_keeps_summary_cards_in_place(tmp_path):
    s = {**SUMMARY, "rows": [["옛 배관은 점검 목록에 없습니다", "customers/12/card.md 참고"], ["solutions/1/card.md"], ["손실을 석 달 안에 줄입니다"]]}
    stats = {}
    out = deck._scrub_customer(s, stats)
    assert out["rows"] == [["옛 배관은 점검 목록에 없습니다"], [], ["손실을 석 달 안에 줄입니다"]] and stats["removed"] == 2
    out = deck._scrub_customer({**s, "bullets": ["과제: customers/12/card.md", *SUMMARY["bullets"][1:]]})
    assert out["bullets"] == SUMMARY["bullets"][1:] and out["rows"] == [[], ["손실을 석 달 안에 줄입니다"]]
    # 빈 카드는 거른 뒤의 장에서만 채운다
    cards = {"kind": "bullets", "variant": "icon_cards", "section": "제안", "title": "분기마다 봅니다", "bullets": ["점검: customers/12/card.md 에서 봅니다", "수리: 전담 기사가 옵니다", "기록: 구역별로 쌓입니다", "요금: 달마다 냅니다"]}
    page = _page(_build(tmp_path, [s, cards])[0], "summary_flow")
    text = _text(page)
    assert "card.md" not in text and "수리: 전담 기사가 옵니다" in text and "옛 배관은 점검 목록에 없습니다" in text


def test_recommended_column_name_is_filtered_with_the_header():
    out = deck._scrub_customer({**PLANS, "columns": ["견줄 항목", "customers/12/card.md", "구축형"], "center": "customers/12/card.md"})
    assert out["columns"][1] == "" and out["center"] == "" and deck.best_column(out) == 0


# ---------------------------------------------------------------- 추천 열

PLANS = {"kind": "table", "variant": "", "section": "제안", "title": "예산이 빠듯하면 대여형이 맞습니다", "key_message": "예산이 빠듯하면 대여형으로 시작합니다", "columns": ["견줄 항목", "대여형", "구축형"], "center": "대여형",
         "rows": [["처음 드는 돈", "없음", "한 번에 냄"], ["고장 수리", "요금에 포함", "따로 계약"], ["맞는 곳", "예산이 빠듯한 공장", "증설하는 공장"]], "sources": R}


def _table(prs):
    return next(sh for s in prs for sh in s.shapes if sh.has_table).table


def _fill(cell):
    return str(cell.fill.fore_color.rgb)


def test_recommended_column_is_marked(tmp_path):
    s = _clean(tmp_path, PLANS)[-1]
    t = _table(_build(tmp_path, [s])[0])
    assert _fill(t.cell(0, 1)) == str(deck.BRAND_DEEP) and _fill(t.cell(0, 2)) == str(deck.STEP_RAMP[0])
    assert _fill(t.cell(1, 1)) == str(deck.BRAND_PALE) and _fill(t.cell(1, 2)) == str(deck.WHITE)
    assert _fill(t.cell(3, 1)) == str(deck.BEST_LAST) and _fill(t.cell(3, 2)) == str(deck.PAGE_BG)


def test_marked_table_passes_the_quality_check(tmp_path):
    _, quality = _build(tmp_path, [PLANS])
    assert not [q for q in quality if q["level"] == "error"] and not [q for q in quality if "팔레트" in q["gate"]], quality


def test_no_recommended_column_means_no_mark(tmp_path):
    t = _table(_build(tmp_path, [{**PLANS, "center": ""}])[0])
    assert {_fill(t.cell(r, c)) for r in range(1, 4) for c in (1, 2)} == {str(deck.WHITE)}


def test_unknown_recommended_column_is_a_check_not_a_guess(tmp_path):
    s = _clean(tmp_path, {**PLANS, "center": "임대"})[-1]
    assert s["center"] == "" and any("추천 열" in c for c in s["needs_check"])
    with pytest.raises(ValueError):
        slide_from_form("table", {**slide_to_form(PLANS | {"steps": []}), "best_column": "임대"})
    assert slide_from_form("table", slide_to_form(PLANS | {"steps": []}))["center"] == "대여형"


def test_comparison_that_recommends_another_column_is_a_plain_table():
    s = {**PLANS, "variant": "comparison"}
    assert deck_layouts.fits(s) and not deck_layouts.fits({**s, "center": "구축형"})


# ---------------------------------------------------------------- 아이콘 묶음, 위험 카드

def test_one_missing_icon_turns_its_group_into_numbers(tmp_path):
    s = copy.deepcopy(FOUR["steps_evidence"])
    s["icons"][6] = ""  # 목록 둘째
    page = _page(_build(tmp_path, [s])[0], "steps_evidence")
    assert sum(sh.name == "아이콘" for sh in page.shapes) == 5  # 단계 묶음은 그대로
    assert [sh.text_frame.text for sh in page.shapes if sh.name == "아이콘 번호"] == ["1", "2", "3"]
    assert deck_layouts.whole_icons({**FOUR["chart_reasons"], "icons": ["wallet"]}) == ["", "", ""]


def test_hidden_answers_stay_in_internal_notes(tmp_path):
    risk = {"kind": "two_column", "variant": "risk_cards", "title": "바꾸기 전에 네 가지를 정합니다", "left_title": "위험", "right_title": "대응", "left": ["가동 중단", "자료 이관", "계약 기간", "현장 출입"],
            "right": [f"{x} 문장입니다" for x in ("쉬는 날 바꾸는", "두 달 함께 쓰는", "해마다 다시 보는", "미리 명단을 내는")],
            "decide": ["바꾸는 날", "옮길 범위", "계약 햇수", "출입 명단"], "how": ["생산표로 정함", "목록으로 정함", "예산표로 정함", "안전팀과 정함"], "sources": R}
    prs, _ = _build(tmp_path, [risk], audience="internal")
    page = _page(prs, "risk_cards")
    assert "쉬는 날 바꾸는 문장입니다" not in _text(page) and "가동 중단: 쉬는 날 바꾸는 문장입니다" in page.notes_slide.notes_text_frame.text
    customer = _page(_build(tmp_path, [risk], name="c.pptx")[0], "risk_cards")
    assert not customer.has_notes_slide


# ---------------------------------------------------------------- 줄 간격, 단계 카드

def test_line_spacing_and_step_corner_follow_the_standard(tmp_path):
    prs, _ = _build(tmp_path, [*map(copy.deepcopy, FOUR.values())])
    seen = set()
    for slide in prs:
        for sh in slide.shapes:
            if not sh.has_text_frame or sh._element.find(".//{*}cNvSpPr[@txBox='1']") is None:
                continue
            for p in sh.text_frame.paragraphs:
                sizes = [r.font.size.pt for r in p.runs if r.font.size]
                if sizes and p.line_spacing is not None:
                    seen.add((max(sizes) <= 14, p.line_spacing))
    assert seen == {(True, 1.2), (False, 1.0)}
    step = next(sh for sh in _page(prs, "steps_evidence").shapes if sh.name == "단계 띠")
    assert step.adjustments[0] * min(step.width, step.height) / 12700 == pytest.approx(6.1, abs=0.05)


# ---------------------------------------------------------------- 도입 전후의 굵은 결론, 마무리의 설명, 그래프 값과 제목

AFTER = {"kind": "diagram", "diagram_type": "before_after", "section": "효과", "title": "손실과 부담이 함께 줄어듭니다", "key_message": "손실과 부담이 함께 줄어듭니다", "left_title": "도입 전", "right_title": "도입 후",
         "left": ["점검: 고장 난 뒤에 봄", "기록: 종이에 적음"], "right": ["점검: 분기마다 전 구역을 잼", "기록: 구역별로 쌓임"], "how": ["누설을 먼저 앎", "찾는 시간 감소"], "icons": ["radar", "database"], "sources": R}


def _names(page, name):
    return [sh.text_frame.text for sh in page.shapes if sh.name == name]


def _last(slides, text):
    return next(s for s in slides if text in _text(s) and s is not slides[1])


def test_after_side_shows_a_bold_conclusion_and_the_detail(tmp_path):
    s = _clean(tmp_path, AFTER)[-1]
    assert s["how"] == AFTER["how"]
    slides, quality = _build(tmp_path, [s])
    page = next(p for p in slides if _names(p, "짝 결론"))
    assert _names(page, "짝 결론") == AFTER["how"] and _names(page, "짝 글")[1::2] == ["분기마다 전 구역을 잼", "구역별로 쌓임"]
    assert sum(sh.name == "아이콘" for sh in page.shapes) == 2 and not [q for q in quality if q["level"] == "error"]
    assert slide_from_form("diagram", slide_to_form(s))["how"] == AFTER["how"]


@pytest.mark.parametrize("change", [
    {"how": ["누설을 먼저 앎", ""]},                                    # 한 줄만 있다
    {"right": ["새 점검: 분기마다 전 구역을 잼", "기록: 구역별로 쌓임"]},    # 머리말이 짝이 아니다
    {"how": ["누설을 아주 일찍 알아차려 큰 손실로 번지기 전에 이음부부터 막을 수 있게 됩니다", "찾는 시간 감소"]},
])
def test_conclusions_that_cannot_be_drawn_join_the_lines(tmp_path, change):
    s = {**AFTER, **change}
    slides, _ = _build(tmp_path, [s])
    text = "\n".join(_text(p) for p in slides)
    assert not any(_names(p, "짝 결론") for p in slides) and all(h in text for h in s["how"] if h)


CLOSE = {"kind": "closing", "variant": "dark", "title": "현장부터 함께 보겠습니다", "bullets": ["배관 현황 공유: 협의", "조건 안내: 1월", "현장 실사: 협의"], "how": ["배관 도면과 점검 기록을 함께 봅니다", "", "이음부를 재고 견적을 드립니다"]}


def test_closing_shows_how_under_each_step(tmp_path):
    slides, quality = _build(tmp_path, [CLOSE])
    page = slides[-1]
    assert _names(page, "다음 단계 설명") == [h for h in CLOSE["how"] if h] and _names(page, "다음 단계 시기") == ["협의", "1월", "협의"]
    assert not [q for q in quality if q["level"] == "error"]
    form = slide_to_form(CLOSE | {"steps": []})
    again = slide_from_form("closing", form)
    assert again["bullets"] == CLOSE["bullets"] and again["how"] == CLOSE["how"]  # 전에는 저장하면 다음 단계가 지워졌다


def test_contact_lines_are_dropped_with_their_description(tmp_path):
    from app.ai.proposal_tasks import Outline

    c = {**CLOSE, "bullets": ["배관 현황 공유: 협의", "담당: 홍길동 010-0000-0000", "현장 실사: 협의"], "how": ["도면을 봅니다", "전화 주세요", "이음부를 잽니다"]}
    s = clean_outline(Outline(title="t", slides=[{"kind": "cover", "title": "표지"}, c]), tmp_path)["slides"][-1]
    assert s["bullets"] == ["배관 현황 공유: 협의", "현장 실사: 협의"] and s["how"] == ["도면을 봅니다", "이음부를 잽니다"]


def test_number_already_in_the_chart_is_not_repeated(tmp_path):
    s = copy.deepcopy(FOUR["chart_reasons"])
    s["kpis"] = [{"value": "82.5", "unit": "%", "label": "이음부 누설의 손실 비중", "note": ""}, {"value": "40", "unit": "곳", "label": "재 본 공장", "note": ""}]
    page = _page(_build(tmp_path, [s])[0], "chart_reasons")
    assert _names(page, "그래프 숫자") == ["40곳"] or _names(page, "그래프 숫자") == ["40 곳"]
    chart = next(sh for sh in page.shapes if sh.has_chart).chart
    assert chart.plots[0].data_labels.number_format == "#,##0.0#"  # 35 와 82.5 가 섞이면 35.0 과 82.5


def test_record_chart_uses_its_own_title(tmp_path):
    s = {"kind": "kpi", "variant": "hex", "section": "제안", "title": "네 공장을 맡아 왔습니다", "kpis": [{"value": "120", "unit": "곳", "label": "점검한 공장", "note": ""}, {"value": "24", "unit": "시간", "label": "출동", "note": ""}],
         "left_title": "공장별 점검 인력", "chart_type": "column", "categories": ["가 공장", "나 공장", "다 공장"], "series": [{"name": "인력", "values": [5, 7, 4]}], "unit": "명", "note": "", "icons": ["factory", "clock"], "sources": R}
    clean = _clean(tmp_path, s)[-1]
    page = _page(_build(tmp_path, [clean])[0], "hex")
    assert _names(page, "그래프 이름") == ["공장별 점검 인력"] and _names(page, "그래프 합계") == ["16명"]
    box = next(sh for sh in page.shapes if sh.name == "그래프 합계")
    assert {r.font.size.pt for r in box.text_frame.paragraphs[0].runs} == {40}
    assert slide_from_form("kpi", slide_to_form(clean))["left_title"] == "공장별 점검 인력"


def test_edit_screen_and_export_show_the_descriptions(user_client, db, settings):
    from datetime import date

    from app.outline_export import export_markdown
    from tests.conftest import outlined_proposal

    p = outlined_proposal(db, settings)
    slides = [dict(s) for s in p.outline["slides"]]
    slides[1], slides[-1] = {**slides[1], **slide_from_form("diagram", slide_to_form(AFTER | {"steps": []}))}, {**slides[-1], "bullets": CLOSE["bullets"], "how": CLOSE["how"]}
    p.outline = {**p.outline, "slides": slides}
    db.commit()
    last = len(slides) - 1
    for i, label, texts in ((1, "줄마다 굵은 결론", AFTER["how"]), (last, "할 일 설명", CLOSE["bullets"] + [CLOSE["how"][0]])):
        page = user_client.get(f"/proposals/{p.id}/outline?open={i}").text
        assert label in page and all(t in page for t in texts)
    form = {**slide_to_form(slides[-1]), "kind": "closing", "how": "\n".join(["도면을 함께 봅니다", "-", "이음부를 잽니다"])}
    assert user_client.post(f"/proposals/{p.id}/outline/slides/{last}", data=form, follow_redirects=False).status_code == 303
    db.refresh(p)
    assert p.outline["slides"][-1]["bullets"] == CLOSE["bullets"] and p.outline["slides"][-1]["how"] == ["도면을 함께 봅니다", "", "이음부를 잽니다"]
    text = export_markdown(p.outline, deck_title="제안", target="", contact=[], today=date(2026, 12, 31))
    assert "굵은 결론: " + AFTER["how"][0] in text and "설명: 도면을 함께 봅니다" in text


# ---------------------------------------------------------------- 장 종류를 바꾼 저장, 단위까지 같은 값

def _save(client, db, p, index, slide, **change):
    from app.proposals import slide_to_form

    p.outline = {**p.outline, "slides": [slide if i == index else s for i, s in enumerate(p.outline["slides"])]}
    db.commit()
    form = {k: v for k, v in slide_to_form(slide).items() if isinstance(v, str)}
    r = client.post(f"/proposals/{p.id}/outline/slides/{index}", data={"kind": slide["kind"], **form, **change}, follow_redirects=False)
    db.expire_all()
    return r, p.outline["slides"][index]


def test_summary_slide_can_become_the_closing(user_client, db, settings):
    p = outlined_proposal(db, settings)
    index = len(p.outline["slides"]) - 1
    full = {**AISlide(kind="bullets").model_dump(), **SUMMARY, "sources": [], "needs_check": [], "checked": [], "rows": [["가"], ["나"], ["다"]]}
    r, saved = _save(user_client, db, p, index, full, kind="closing")
    assert r.status_code == 303 and saved["kind"] == "closing" and saved["rows"] == [] and saved["bullets"] == SUMMARY["bullets"]


def test_how_is_cleared_when_the_kind_changes(user_client, db, settings):
    p = outlined_proposal(db, settings)
    risk = {**AISlide(kind="two_column").model_dump(), "variant": "risk_cards", "title": "위험", "left": ["가: 하나", "나: 둘"], "right": ["가: 셋", "나: 넷"], "how": ["표로 정함", "만나서 정함"], "sources": [], "needs_check": [], "checked": []}
    assert _save(user_client, db, p, 2, risk)[1]["how"] == ["표로 정함", "만나서 정함"]  # 종류가 그대로면 남는다
    assert _save(user_client, db, p, 2, risk, kind="diagram", diagram_type="before_after")[1]["how"] == []
    assert _save(user_client, db, p, 2, risk, kind="diagram", diagram_type="before_after", how="부담 감소\n만나서 정함")[1]["how"] == ["부담 감소", ""]  # 이번에 새로 쓴 줄만


def test_facts_drop_only_when_the_unit_is_the_same():
    from app.deck_evidence import _facts

    data = {"chart_type": "bar", "categories": ["가", "나"], "series": [{"name": "비율", "values": [44, 60]}], "unit": "%",
            "kpis": [{"value": "44", "unit": "", "label": "곳"}, {"value": "60", "unit": "%", "label": "나"}]}
    assert [k["value"] for k in _facts(data)] == ["44"]
