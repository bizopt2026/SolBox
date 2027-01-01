"""제안서 PPT 품질 (2026-12-30): 역할별 글자 크기, 글 높이에 맞춘 카드, 보조 칸, 새 검사, 핵심 요약 자리, 낱말 줄바꿈, 규격별 가격.

시험 글과 숫자는 모두 지어낸 회사의 것이다."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest
from pptx import Presentation

from app import checks, deck, deck_gates, deck_layouts, ontology
from app.ai.proposal_tasks import AISlide, Outline, Slide
from app.deck import build_deck, paginate
from app.outline_export import export_markdown
from app.proposals import _arrange_sections, accept_review, clean_outline, price_spec_notes, slide_from_form, slide_to_form

EMU = 914400
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
ROLES = {12, 14, 18, 26, 40}
CHART = {"chart_type": "bar", "categories": ["1공장", "2공장", "3공장"], "series": [{"name": "피크 전력", "values": [420, 380, 310]}], "unit": "kW", "note": "지난해 7월 기준"}
FACTS = [{"value": "3", "unit": "곳", "label": "공장", "note": ""}, {"value": "40", "unit": "대", "label": "주요 설비", "note": ""}]
KM = "공장마다 줄일 곳을 먼저 찾을 수 있습니다."

SPARSE = {
    "icon_cards": {"kind": "bullets", "bullets": ["수기 집계: 월말에 적음", "늦은 대응: 뒤늦게 확인", "자료 분산: 양식이 다름"], "icons": ["clipboard-list", "timer", "database"]},
    "summary_flow": {"kind": "bullets", "bullets": ["과제: 전력을 모름", "제안: 한 화면에 모음", "효과: 피크를 낮춤"]},
    "risk_cards": {"kind": "two_column", "left_title": "위험", "right_title": "대응", "left": ["설치 시간", "자료 누락"], "right": ["휴일에 설치", "이중 저장"]},
    "comparison": {"kind": "table", "columns": ["항목", "이번 제안", "장비 교체"], "rows": [["초기 비용", "낮음", "높음"], ["설치 기간", "6주", "6개월"]]},
    "roadmap": {"kind": "steps", "steps": [{"name": "진단", "detail": "배전반 확인"}, {"name": "시범", "detail": "한 공장"}, {"name": "확대", "detail": "두 공장"}]},
    "hex": {"kind": "kpi", "kpis": [{"value": "18", "unit": "%", "label": "피크 절감", "note": ""}, {"value": "6", "unit": "주", "label": "시범 기간", "note": ""}]},
    "ring": {"kind": "diagram", "diagram_type": "hub", "center": "통합 관리", "nodes": [{"label": n, "detail": "", "group": ""} for n in ("계측", "분석", "알림", "보고")]},
}
LONG_NAME, LONG_TEXT = "여러 공장의 설비별 전력 사용 자료", "설비마다 전력을 1분 단위로 재고 공장 세 곳의 자료를 한곳에 모아 견줍니다"
RICH = {
    "icon_cards": {**SPARSE["icon_cards"], "bullets": [f"{LONG_NAME}: {LONG_TEXT}"] * 3, "remains": ["한 달 안의 변화를 알 수 없음", "", "공장끼리 견줄 수 없음"]},
    "summary_flow": {**SPARSE["summary_flow"], "bullets": [f"{k}: {LONG_TEXT}" for k in ("과제", "제안", "효과")]},
    "risk_cards": {**SPARSE["risk_cards"], "left": ["생산을 멈춰야 하는 설치 작업", "통신이 끊길 때의 자료 누락", "현장 적응", "비용 증가"], "right": [LONG_TEXT] * 4,
                   "decide": ["설치 날짜", "보관 기간", "", "추가 계측 수"], "how": ["생산 계획표로 함께 정함", "정보 부서와 협의", "교대조마다 교육", ""]},
    "comparison": {**SPARSE["comparison"], "rows": [[f"{n} 항목의 이름", "설비를 그대로 두고 계측만 더함", "공장을 멈추고 설비를 바꿈"] for n in ("비용", "기간", "운영", "확대")]},
    "roadmap": {**SPARSE["roadmap"], "steps": [{"name": "한 공장 시범 설치와 검증", "detail": LONG_TEXT, "tasks": ["배전반과 계량기 위치 확인", "계측 지점 선정"], "output": "계측 대상 목록"}] * 3},
    "hex": {**SPARSE["hex"], "kpis": [{"value": "1,240", "unit": "만원", "label": "연간 전력 요금 절감 예상 금액", "note": LONG_TEXT}] * 3},
    "ring": {**SPARSE["ring"], "nodes": [{"label": LONG_NAME, "detail": LONG_TEXT, "group": ""}] * 4},
}


def _slide(variant, data, **extra):
    return {"title": "공장마다 줄일 곳을 먼저 찾습니다", "key_message": KM, "section": "과제", "variant": variant, **data, **extra}


def _build(tmp_path, slides, name="q.pptx", **outline):
    stats: dict = {}
    build_deck({"title": "전력 관리 제안", "slides": [{"kind": "cover", "title": "공장 전력을 한 화면으로 모읍니다", "subtitle": "설비는 그대로 둡니다"}, *slides], **outline}, tmp_path / name,
               customer_name="가온정밀", today=date(2026, 12, 30), stats=stats, audience="customer")
    return list(Presentation(tmp_path / name).slides), stats["quality"]


def _sizes(slide):
    return {int(r.get("sz")) / 100 for tag in ("rPr", "defRPr") for r in slide._element.iter(A + tag) if r.get("sz")}


def _box(sh):
    return sh.left / EMU, sh.top / EMU, (sh.left + sh.width) / EMU, (sh.top + sh.height) / EMU


def _named(slide, *names):
    return [sh for sh in slide.shapes if sh.name in names]


def _text(slide):
    return "\n".join(sh.text_frame.text for sh in slide.shapes if sh.has_text_frame)


def _overlaps(slide):
    """글이 든 상자끼리 겹친 쌍: 글이 실제로 차지하는 높이(어림)로 잰다."""
    out = []
    boxes = []
    for sh in slide.shapes:
        if not sh.has_text_frame or not sh.text_frame.text.strip() or sh.name in ("배경",):
            continue
        g = deck_gates._Shape(sh._element)
        need = min(deck_gates._text_need(g), 9)
        top = g.y if sh.name in deck.TOP_TEXT else g.y + (g.h - need) / 2
        boxes.append((sh.name, g.x, top, g.right, top + need))
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            if min(a[3], b[3]) - max(a[1], b[1]) > 0.05 and min(a[4], b[4]) - max(a[2], b[2]) > 0.05:
                out.append((a[0], b[0]))
    return out


# ---------------------------------------------------------------- 1) 역할별 글자 크기

@pytest.mark.parametrize("amount", ["sparse", "rich"])
@pytest.mark.parametrize("variant", list(SPARSE))
def test_variant_sizes_and_no_overlap(tmp_path, variant, amount):
    """7가지 모양을 글이 적을 때와 많을 때 그린다: 글자는 12·14·18·26·40, 이름·설명이 두 줄이어도 겹치지 않고, 오류가 없다."""
    data = _slide(variant, (SPARSE if amount == "sparse" else RICH)[variant])
    assert deck_layouts.fits(data), variant  # 기본 모양으로 돌아가지 않았다
    slides, quality = _build(tmp_path, [data])
    body = next(s for s in slides if _named(s, "대제목") and "줄일 곳" in _named(s, "대제목")[0].text_frame.text)
    assert _sizes(body) <= ROLES
    assert _overlaps(body) == []
    assert not [f for f in quality if f["level"] == "error" or f["gate"] in ("#28-W 글자 넘침", "글자 크기 체계", "역할별 글자 크기")], quality
    for sh in body.shapes:
        x1, y1, x2, y2 = _box(sh)
        assert x1 > -0.01 and y1 > -0.01 and x2 < 13.35 and y2 < 7.51, sh.name


def test_every_role_has_one_size_across_the_deck(tmp_path):
    slides, quality = _build(tmp_path, [_slide(v, d[v]) for v in SPARSE for d in (SPARSE, RICH)])
    assert set().union(*(_sizes(s) for s in slides)) <= ROLES
    names, descs = set(), set()
    for s in slides:
        for sh in _named(s, "카드 이름", "위험 이름", "로드맵 이름", "배지 이름", "링 칸 이름"):
            names |= {r.font.size.pt for p in sh.text_frame.paragraphs for r in p.runs}
        for sh in _named(s, "카드 설명", "위험 대응", "로드맵 설명", "배지 설명", "링 칸 설명"):
            descs |= {r.font.size.pt for p in sh.text_frame.paragraphs for r in p.runs}
    assert names == {deck.T_H2} and descs == {deck.T_BODY}
    assert not [f for f in quality if f["gate"] == "역할별 글자 크기"]


# ---------------------------------------------------------------- 2) 카드 높이와 보조 구역

def test_description_sits_right_below_its_name(tmp_path):
    for variant, name, desc in (("icon_cards", "카드 이름", "카드 설명"), ("hex", "배지 이름", "배지 설명"), ("roadmap", "아이콘 원", "로드맵 설명")):
        slides, _ = _build(tmp_path, [_slide(variant, RICH[variant])], name=f"{variant}.pptx")
        body = slides[-1]
        for d in _named(body, desc):
            assert d._element.find(f".//{A}bodyPr").get("anchor") == "t"
            above = [_box(n) for n in _named(body, name) if n.left <= d.left + 9525 and n.left + n.width >= d.left]
            gap = min(abs(d.top / EMU - n[3]) for n in above)
            assert gap <= 0.45, (variant, gap)  # 이름과 설명이 멀리 떨어지지 않는다 (전에는 상자 가운데로 밀려 1in 넘게 벌어졌다)


def test_aux_strip_and_chart_go_below_the_cards(tmp_path):
    for variant in ("icon_cards", "roadmap"):
        strip, chart = _slide(variant, SPARSE[variant], kpis=FACTS), _slide(variant, SPARSE[variant], **CHART)
        slides, quality = _build(tmp_path, [strip, chart], name=f"{variant}.pptx")
        a, b = slides[-2:]
        cards = _named(a, "아이콘 카드", "로드맵 카드", "줄 설명 칸")
        assert len(_named(a, "숫자 띠")) == 1 and [sh.text_frame.text for sh in _named(a, "숫자 띠 값")] == ["3곳", "40대"]
        assert max(_box(c)[3] for c in cards) < _box(_named(a, "숫자 띠")[0])[1]
        graph = next(sh for sh in b.shapes if sh.has_chart)
        assert [round(v) for v in graph.chart.plots[0].series[0].values] == [420, 380, 310] or [round(v) for v in graph.chart.plots[0].series[0].values] == [310, 380, 420]
        assert max(_box(c)[3] for c in _named(b, "아이콘 카드", "로드맵 카드", "줄 설명 칸")) < _box(graph)[1]
        assert not [f for f in quality if f["level"] == "error"]


def test_aux_moves_to_the_next_page_when_it_does_not_fit():
    rich = _slide("icon_cards", RICH["icon_cards"], **CHART)
    rich["bullets"] = [f"{LONG_NAME}: {LONG_TEXT} {LONG_TEXT}"] * 4
    pages = paginate(rich)
    assert len(pages) >= 2 and pages[-1]["kind"] == "chart" and pages[-1]["categories"] == CHART["categories"]
    assert not any(p.get("categories") for p in pages[:-1])


def test_extras_fold_into_text_when_the_variant_does_not_fit():
    """한도를 넘어 기본 모양으로 돌아가도 보조 글은 사라지지 않는다."""
    s = _slide("icon_cards", {"kind": "bullets", "bullets": [f"항목 {i}: 설명" for i in range(6)], "remains": ["남음"] + [""] * 5})
    assert not deck_layouts.fits(s)
    assert "남는 문제: 남음" in "\n".join(b for p in paginate(s) for b in p["bullets"])
    s = _slide("roadmap", {"kind": "steps", "steps": [{"name": "진단", "detail": "확인", "tasks": ["배전반 확인"], "output": "대상 목록"}] * 2})
    text = "\n".join(st["detail"] for p in paginate(s) for st in p["steps"])
    assert "배전반 확인" in text and "결과물: 대상 목록" in text


def test_old_outlines_without_new_fields_still_draw(tmp_path):
    """저장된 옛 구성안: 새 칸이 아예 없거나 null 이어도 그린다."""
    new = ("remains", "decide", "how", "subtitle", "kpis", "categories", "series", "chart_type", "unit", "note")
    old = []
    for v, d in SPARSE.items():
        s = _slide(v, d)
        old += [{k: x for k, x in s.items() if k not in new or k in d}, {**s, **{k: None for k in new if k not in d}}]
    slides, quality = _build(tmp_path, old)
    assert len(slides) >= len(old) and not [f for f in quality if f["level"] == "error"]


# ---------------------------------------------------------------- 3) 보조 칸 정리와 폼

def _clean(tmp_path, *slides, sections=None):
    out = Outline(title="제안", slides=[AISlide(kind="cover", title="제안"), *(AISlide(**{"title": "장", **s}) for s in slides)])
    return clean_outline(out, tmp_path, sections=sections)["slides"][1:]


def test_clean_keeps_extras_next_to_their_lines(tmp_path):
    [s] = _clean(tmp_path, {"kind": "bullets", "variant": "icon_cards", "bullets": ["가: 하나", "", "금액 확인 필요", "나: 둘", "다: 셋"], "remains": ["첫째", "빈 줄 것", "빠질 것", None, " 셋째 "]})
    assert s["bullets"] == ["가: 하나", "나: 둘", "다: 셋"] and s["remains"] == ["첫째", "", "셋째"]
    assert "금액 확인 필요" in s["needs_check"]
    [s] = _clean(tmp_path, {"kind": "two_column", "variant": "risk_cards", "left": ["설치", "자료"], "right": ["휴일", "저장"], "decide": ["날짜"], "how": ["확인 필요", "협의"]})
    assert s["decide"] == ["날짜", ""] and s["how"] == ["", "협의"] and "확인 필요" in s["needs_check"]
    [s] = _clean(tmp_path, {"kind": "steps", "variant": "roadmap", "steps": [{"name": "진단", "tasks": ["하나", " ", "둘", "셋"], "output": " 목록 "}, {"name": "시범"}]})
    assert s["steps"][0]["tasks"] == ["하나", "둘"] and s["steps"][0]["output"] == "목록" and s["steps"][1]["tasks"] == []


def test_clean_blanks_extras_that_the_variant_cannot_draw(tmp_path):
    base, summary = _clean(tmp_path, {"kind": "bullets", "bullets": ["가"], "remains": ["x"], "kpis": FACTS, **CHART},
                           {"kind": "bullets", "variant": "summary_flow", "bullets": ["과제: 가", "제안: 나", "효과: 다"], "remains": ["x"]})
    assert base["remains"] == [] and base["kpis"] == [] and base["series"] == [] and base["unit"] == "" and base["note"] == "" and summary["remains"] == []


def test_clean_aux_values(tmp_path):
    card = {"kind": "bullets", "variant": "icon_cards", "bullets": ["가: 1", "나: 2", "다: 3"]}
    strip, chart, both, bad, hexa = _clean(tmp_path, {**card, "kpis": FACTS}, {**card, **CHART}, {**card, **CHART, "kpis": FACTS},
                                           {**card, **CHART, "series": [{"name": "값", "values": ["모름", 1, 2]}]}, {"kind": "kpi", "variant": "hex", "kpis": FACTS, **CHART})
    assert strip["kpis"] == FACTS and strip["series"] == [] and strip["chart_type"] == ""
    assert chart["categories"] == CHART["categories"] and chart["unit"] == "kW" and chart["note"] == CHART["note"]
    assert both["kpis"] == [] and both["series"] and any("공장" in c for c in both["needs_check"])
    assert bad["series"] == [] and bad["kind"] == "bullets" and checks.AUX_CHART_DROPPED_NOTE in bad["needs_check"]
    assert hexa["kpis"] == FACTS and hexa["series"]
    assert all(checks.NO_FIGURE_SOURCE_NOTE in s["needs_check"] for s in (strip, chart, both, hexa))  # 보조 숫자도 출처가 없으면 근거 문제


def test_form_round_trip_with_new_fields():
    full = [
        Slide(kind="bullets", title="원인", subtitle="한 줄 설명", variant="icon_cards", bullets=["가: 1", "나: 2", "다: 3"], remains=["", "남음", ""], **CHART).model_dump(),
        Slide(kind="bullets", title="원인", variant="icon_cards", bullets=["가: 1", "나: 2", "다: 3"], kpis=FACTS).model_dump(),
        Slide(kind="two_column", title="위험", variant="risk_cards", left=["가", "나"], right=["다", "라"], decide=["", "기간"], how=["협의", ""]).model_dump(),
        Slide(kind="steps", title="일정", variant="roadmap", steps=[{"name": "진단", "detail": "확인", "tasks": ["하나", "둘"], "output": ""}, {"name": "시범", "detail": "", "tasks": [], "output": "보고"}]).model_dump(),
        Slide(kind="kpi", title="효과", variant="hex", kpis=FACTS, **{**CHART, "note": "기준 한 줄"}).model_dump(),
    ]
    for s in full:
        assert slide_from_form(s["kind"], slide_to_form(s)) == s


def test_form_errors_do_not_lose_input():
    card = {"variant_bullets": "icon_cards", "bullets": "가\n나\n다"}
    with pytest.raises(ValueError, match="남는 문제"):
        slide_from_form("bullets", {**card, "remains": "1\n2\n3\n4"})
    with pytest.raises(ValueError, match="보조"):
        slide_from_form("bullets", {"bullets": "가", "aux_kpis": "3 | 곳 | 공장"})  # 기본 모양에는 보조 칸이 없다
    with pytest.raises(ValueError, match="하나만"):
        slide_from_form("bullets", {**card, "aux_kpis": "3 | 곳 | 공장", "aux_chart_data": "항목 | 값\n가 | 1"})
    assert slide_from_form("table", {"columns": "a", "aux_kpis": "3"})["kpis"] == []  # 다른 종류로 바꾸면 그 종류의 칸만 읽는다


def test_every_new_form_field_has_a_label():
    from app.routers.proposal_outline import FIELDS

    assert set(FIELDS) <= set(ontology.SLIDE_FORM_LABELS) | {"kind"}
    assert set(FIELDS) <= set(slide_to_form(Slide(kind="bullets").model_dump()))


def test_internal_paths_are_scrubbed_from_new_fields(tmp_path):
    mark = "solutions/1/card.md"
    s = [_slide("icon_cards", SPARSE["icon_cards"], remains=[f"{mark} 참고", "남음", ""], subtitle=f"{mark}"),
         _slide("risk_cards", SPARSE["risk_cards"], decide=[mark, "날짜"], how=["협의", mark]),
         _slide("roadmap", {"kind": "steps", "steps": [{"name": f"단계 {i}", "detail": "확인", "tasks": [mark, "점검"], "output": mark} for i in range(3)]})]
    slides, _ = _build(tmp_path, s)
    text = "\n".join(_text(x) for x in slides)
    assert "card.md" not in text and "남음" in text and "점검" in text and "협의" in text


def test_export_carries_extras():
    o = {"slides": [_slide("icon_cards", SPARSE["icon_cards"], remains=["변화를 모름", "", ""], subtitle="부제 한 줄", kpis=FACTS),
                    _slide("risk_cards", SPARSE["risk_cards"], decide=["날짜", ""], how=["협의", ""]), _slide("roadmap", RICH["roadmap"], **CHART)]}
    t = export_markdown(o, deck_title="제안", target="가온정밀", contact=[], today=date(2026, 12, 30))
    for needle in ("- 부제: 부제 한 줄", "월말에 적음 (남는 문제: 변화를 모름)", "뒤늦게 확인\n", "- 카드 아래 숫자 띠:", "휴일에 설치 (정할 것: 날짜, 정하는 방법: 협의)", "- 결과물: 계측 대상 목록",
                   "- 하는 일: 계측 지점 선정", "- 카드 아래 그래프: 가로 막대, 단위 kW", "| 1공장 | 420 |"):
        assert needle in t, needle


# ---------------------------------------------------------------- 4)·9) 새 검사

def _gate(quality, name):
    return [f for f in quality if f["gate"] == name]


def test_gate_few_text_and_empty_card(tmp_path):
    few = {"kind": "bullets", "title": "두 가지입니다", "key_message": KM, "bullets": ["가", "나"]}
    rich = _slide("icon_cards", RICH["icon_cards"], section="")
    kpi = {"kind": "kpi", "title": "숫자입니다", "key_message": KM, "kpis": FACTS}
    _, quality = _build(tmp_path, [few, rich, kpi])
    assert [f["slide"] for f in _gate(quality, "글이 적은 장")] == [2] and [f["slide"] for f in _gate(quality, "빈 카드")] == [2]
    assert all(f["level"] == "warn" for f in quality)


def test_gate_role_sizes_across_slides(tmp_path):
    from pptx.util import Pt

    build_deck({"title": "t", "slides": [_slide("icon_cards", RICH["icon_cards"], section="")] * 3}, tmp_path / "r.pptx")
    prs = Presentation(tmp_path / "r.pptx")
    assert not _gate(deck_gates.check_presentation(prs, kinds=["bullets"] * 3), "역할별 글자 크기")
    for p in _named(prs.slides[1], "카드 이름")[0].text_frame.paragraphs:
        for r in p.runs:
            r.font.size = Pt(26)
    [f] = _gate(deck_gates.check_presentation(prs, kinds=["bullets"] * 3), "역할별 글자 크기")
    assert f["slide"] is None and "카드 이름" in f["text"] and "2쪽" in f["text"] and f["level"] == "warn"


def test_gate_minimum_size_is_12(tmp_path):
    from pptx.util import Pt

    build_deck({"title": "t", "slides": [_slide("icon_cards", RICH["icon_cards"], section="")]}, tmp_path / "m.pptx")
    prs = Presentation(tmp_path / "m.pptx")
    _named(prs.slides[0], "카드 설명")[0].text_frame.paragraphs[0].runs[0].font.size = Pt(10)
    assert _gate(deck_gates.check_presentation(prs), "최소 글자 12pt")


@pytest.mark.parametrize("text, bad", [
    ("설치 날짜 미정", True), ("금액은 미정입니다", True), ("추후 확정", True), ("견적 작성 중", True), ("보관 기간 확인 필요", True), ("가안: 여섯 주", True), ("일정 TBD", True), ("내부 검토용", True), ("대외비", True),
    ("미정산 요금을 돌려받습니다", False), ("설치 날짜: 협의", False), ("작성 중심의 업무를 줄입니다", False), ("추후 확대", False), ("확인이 쉽습니다", False), ("초미정밀 계측", False), ("검토 결과를 보고합니다", False),
])
def test_gate_internal_state_words(text, bad):
    assert bool(deck_gates._INTERNAL_STATE.search(text)) is bad


def test_gate_internal_state_reports_slide(tmp_path):
    _, quality = _build(tmp_path, [{"kind": "bullets", "title": "일정입니다", "key_message": KM, "bullets": ["설치 날짜: 미정", "보관 기간: 협의"]}])
    [f] = _gate(quality, "내부 상태 표현")
    assert f["slide"] == 2 and "어떻게 정할지" in f["text"] and f["level"] == "warn"


# ---------------------------------------------------------------- 5) 프롬프트

def test_prompts_teach_the_new_rules():
    from app.ai.tasks import PROMPT_DIR

    outline, review = ((PROMPT_DIR / f"{n}.md").read_text(encoding="utf-8") for n in ("proposal_outline", "proposal_outline_review"))
    for needle in ("숫자가 3개 이상", "그래프를 먼저 검토", "`remains`", "`tasks`", "`output`", "`decide`", "`how`", "`subtitle`", "지어내지 마세요", "가격은 규격별로", "미정", "80~240자"):
        assert needle in outline, needle
    for needle in ("규격별 가격 확인", "보조 칸", "미정", "80~240자"):
        assert needle in review, needle
    assert "150자" not in outline + review


# ---------------------------------------------------------------- 6) 핵심 요약 자리

def test_summary_comes_right_after_agenda_even_with_a_wrong_section(tmp_path):
    summary = _slide("summary_flow", SPARSE["summary_flow"], section="제안", title="요약하면 이렇습니다")
    slides = [_slide("icon_cards", SPARSE["icon_cards"]), summary, _slide("roadmap", SPARSE["roadmap"], section="실행")]
    drawn, _ = _build(tmp_path, slides, sections=[{"name": "과제", "summary": ""}, {"name": "실행", "summary": ""}])
    heads = ["목차" if _named(s, "목차") else (_named(s, "대제목") or _named(s, "간지 제목") or [None])[0] for s in drawn]
    at = next(i for i, h in enumerate(heads) if h is not None and h != "목차" and "요약하면" in h.text_frame.text)
    assert heads[at - 1] == "목차" and at == 2
    arranged, _ = _arrange_sections([{"kind": "cover"}, *[dict(s) for s in slides], {"kind": "closing"}], ontology.DEFAULT_SECTIONS, [])
    assert arranged[1]["title"] == "요약하면 이렇습니다" and arranged[1]["section"] == ontology.SUMMARY_SECTION
    assert not any("자리를 옮겼어요" in c for c in arranged[1].get("needs_check") or [])


# ---------------------------------------------------------------- 7) 낱말 줄바꿈

def test_titles_break_between_words(tmp_path):
    title = "별관에서 먼저 확인한 절감 방법을 본관과 물류 창고까지 차례로 넓혀 갑니다"
    drawn, _ = _build(tmp_path, [{"kind": "bullets", "title": title, "key_message": KM, "bullets": ["가: 나"]}])
    for slide, name, whole in ((drawn[0], "표지 제목", "공장 전력을 한 화면으로 모읍니다"), (drawn[1], "대제목", title)):
        shape = _named(slide, name)[0]
        lines = shape.text_frame.text.split("\v")
        assert " ".join(lines) == whole  # 줄은 낱말 사이에서만 나뉘고 글은 그대로다
        assert all(p.get("eaLnBrk") == "0" for p in shape._element.iter(f"{A}pPr"))
    assert len(_named(drawn[1], "대제목")[0].text_frame.text.split("\v")) == 2


# ---------------------------------------------------------------- 8) 규격별 가격

@pytest.fixture
def prices(tmp_path):
    (tmp_path / "solutions").mkdir()
    (tmp_path / "solutions" / "p.md").write_text("# 가격\n\n| 규격 | 가격 |\n|---|---|\n| 43인치 | 81~123만 원 |\n| 55인치 | 134~156만 원 |\n| 65인치 | 210만 원 |\n\n설치비 최저 12만 원, 최고 34만 원\n",
                                                             encoding="utf-8")
    return tmp_path


def _notes(root, *bullets, **extra):
    return price_spec_notes(Slide(kind="bullets", bullets=list(bullets), **extra).model_dump(), root, ["solutions/p.md"])


def test_price_range_mixing_two_specs_is_flagged(prices):
    [note] = _notes(prices, "표시 장치: 한 대에 81~156만 원입니다")
    assert checks.is_price_mixed(note) and "'81~156'" in note and "81~123" in note and "134~156" in note
    assert _notes(prices, "43인치: 81~123만 원", "55인치: 134만 원 ~ 156만 원", "설치비: 12~34만 원") == []  # 자료와 같은 범위, 두 칸에 나뉘어 적힌 범위
    assert _notes(prices, "기간은 12~34주 걸립니다") == []  # 가격이 아닌 범위
    assert _notes(prices, "가격: 90~99만 원") == []  # 자료에 없는 값은 숫자 확인이 따로 알린다
    assert price_spec_notes(Slide(kind="bullets", bullets=["가격: 81~156만 원"]).model_dump(), prices, []) == []


def test_price_specs_on_one_source_line(tmp_path):
    (tmp_path / "p.md").write_text("설치비는 3A/C 110만~230만원, 4A/C 340만~560만원입니다\n", encoding="utf-8")

    def notes(text):
        return price_spec_notes(Slide(kind="bullets", bullets=[text]).model_dump(), tmp_path, ["p.md"])

    [note] = notes("3A/C 설치비: 110만~560만원")
    assert "110~230" in note and "340~560" in note
    assert notes("3A/C 설치비: 110만~230만원") == [] and notes("4A/C: 340만 원~560만 원") == []


def test_price_of_another_spec_is_flagged(prices):
    [note] = _notes(prices, "43인치: 한 대 134~156만 원")
    assert "81~123" in note
    [note] = price_spec_notes(Slide(kind="table", columns=["규격", "가격"], rows=[["43인치", "81~123만 원"], ["55인치", "81~123만 원"]]).model_dump(), prices, ["solutions/p.md"])
    assert "'81~123'" in note and "134~156" in note
    assert _notes(prices, "65인치: 210만 원") == []


def test_clean_outline_adds_price_note_and_review_may_fix_it(prices):
    def outline(text):
        return clean_outline(Outline(title="제안", slides=[AISlide(kind="cover", title="제안"), AISlide(kind="bullets", title="가격", bullets=[text], sources=["solutions/p.md"])]), prices)

    draft = outline("표시 장치: 81~156만 원")
    assert any(checks.is_price_mixed(c) for c in draft["slides"][1]["needs_check"])
    fixed, why = accept_review(draft, outline("표시 장치: 81~123만 원"))  # 확인할 점에 적힌 자료의 가격으로는 고칠 수 있다
    assert why == "" and not any(checks.is_price_mixed(c) for c in fixed["slides"][1]["needs_check"])
    same, _ = accept_review(draft, {**draft, "slides": [{**s, "needs_check": []} for s in draft["slides"]]})
    assert any(checks.is_price_mixed(c) for c in same["slides"][1]["needs_check"])  # 고치지 않았으면 확인할 점은 남는다
    rejected, why = accept_review(draft, outline("표시 장치: 77만 원"))
    assert rejected is None and "77" in why


# ---------------------------------------------------------------- 디자인팀이 다듬은 기준 (2026-12-30)

NODES = [{"label": f"영역 {i}", "detail": "한 곳에서 봅니다"} for i in range(4)]
BAND_CASES = [
    ({"kind": "table", "columns": ["항목", "이번 제안", "개별 발주"], "rows": [["창구", "하나", "여럿"], ["기간", "6주", "12주"]], "variant": "comparison"}, True),
    ({"kind": "chart", "chart_type": "column", "categories": ["1월", "2월"], "series": [{"name": "값", "values": [3, 2]}]}, True),
    ({"kind": "two_column", "left_title": "지금", "left": ["집계: 손으로"], "right_title": "제안", "right": ["집계: 자동"]}, True),
    ({"kind": "diagram", "diagram_type": "before_after", "left_title": "전", "left": ["집계: 손으로"], "right_title": "후", "right": ["집계: 자동"]}, True),
    ({"kind": "diagram", "diagram_type": "matrix", "nodes": NODES}, True),
    ({**RICH["hex"], "variant": "hex", "chart_type": "column", "categories": ["1월", "2월", "3월"], "series": [{"name": "값", "values": [3, 2, 1]}]}, True),
    ({**RICH["icon_cards"], "variant": "icon_cards"}, False),
    ({**RICH["summary_flow"], "variant": "summary_flow"}, False),
    ({**RICH["risk_cards"], "variant": "risk_cards"}, False),
    ({**RICH["roadmap"], "variant": "roadmap"}, False),
    ({**RICH["ring"], "variant": "ring"}, False),
    ({"kind": "kpi", "kpis": FACTS}, False),
    ({"kind": "bullets", "bullets": ["가: 나", "다: 라"]}, False),
    ({"kind": "diagram", "diagram_type": "layers", "nodes": NODES}, False),
]


@pytest.mark.parametrize("data,wanted", BAND_CASES, ids=[f"{d['kind']}-{d.get('variant') or d.get('diagram_type') or ''}" for d, _ in BAND_CASES])
def test_band_only_where_the_reader_compares(tmp_path, data, wanted):
    """결론 띠는 견주거나 숫자를 읽는 장에만. 다른 장에 적힌 결론 문장은 부제로 옮겨져 사라지지 않는다. 영어 머리표는 없다."""
    base = {"title": "공장마다 줄일 곳을 먼저 찾습니다", "key_message": KM, **data}
    assert deck.wants_band(base) is wanted
    slides, quality = _build(tmp_path, [base])
    bands = [sh for s in slides for sh in _named(s, "결론 띠")]
    assert [b.text_frame.text for b in bands] == ([KM] if wanted else [])
    assert [sh.text_frame.text for s in slides for sh in _named(s, "부제")] == ([] if wanted else [KM.rstrip(".")])
    assert "SO WHAT" not in "".join(_text(s) for s in slides)
    assert not [f for f in quality if f["level"] == "error" or f["gate"] in ("#13 결론 띠", "쓰지 않은 결론 문장")], quality


def test_old_message_is_never_lost_silently(tmp_path):
    """부제도 결론 문장도 있는 옛 구성안: 부제를 두고, 쓰지 않은 문장은 품질 검사와 내부 노트에 남긴다. 구성안 자체는 고치지 않는다."""
    old = {"kind": "bullets", "title": "원인은 두 가지입니다", "subtitle": "지난달 점검 기준", "key_message": KM, "bullets": ["가: 나", "다: 라"]}
    before = dict(old)
    slides, quality = _build(tmp_path, [old])
    assert old == before
    assert "지난달 점검 기준" in _text(slides[-1]) and KM not in _text(slides[-1])
    (found,) = [f for f in quality if f["gate"] == "쓰지 않은 결론 문장"]
    assert found["level"] == "warn" and found["slide"] and KM[:10] in found["text"]
    assert deck.settle_message({**old, "subtitle": "", "key_message": old["title"] + "."})[1] == ""  # 제목과 같은 문장
    moved, unused = deck.settle_message({**old, "subtitle": ""})
    assert moved["subtitle"] == KM.rstrip(".") and moved["key_message"] == "" and unused == ""
    assert deck.settle_message({"kind": "closing", "title": "끝", "key_message": KM})[0]["key_message"] == KM


def test_message_follows_its_chart_when_split():
    """카드와 보조 그래프가 한 장에 안 들어가 나뉘면 결론 문장은 그래프 장으로 간다."""
    data = {**RICH["icon_cards"], "kind": "bullets", "variant": "icon_cards", "title": "원인", "key_message": KM, "chart_type": "column", "categories": ["1월", "2월", "3월"], "series": [{"name": "값", "values": [3, 2, 1]}],
            "bullets": [b + " " + "그래서 월말까지 원인을 알 수 없는 날이 많습니다 " * 5 for b in RICH["icon_cards"]["bullets"]]}
    pages = deck.paginate(data)
    assert len(pages) > 1
    assert [p["kind"] for p in pages if p.get("key_message")] == ["chart"]


def test_missing_message_warns_only_on_band_slides(tmp_path):
    _, quality = _build(tmp_path, [{"kind": "table", "title": "견줍니다", "columns": ["가", "나"], "rows": [["1", "2"]]}, {"kind": "kpi", "title": "숫자입니다", "kpis": FACTS}])
    assert len([f for f in quality if f["gate"] == "#13 결론 띠"]) == 1


def test_repeated_can_ending_warns_once(tmp_path):
    def gates(*lines):
        _, quality = _build(tmp_path, [{"kind": "bullets", "title": "할 일입니다", "bullets": [f"항목 {i}: {t}" for i, t in enumerate(lines)]}])
        return [f for f in quality if f["gate"] == "같은 끝맺음"]
    assert gates("바로 볼 수 있습니다", "함께 고를 수 있습니다", "바로 봅니다") == []
    (found,) = gates("바로 볼 수 있습니다", "함께 고를 수 있습니다", "줄일 수 있습니다")
    assert found["level"] == "warn" and "3번" in found["text"]


def test_icon_colour_is_one_and_steps_darken(tmp_path):
    slides, _ = _build(tmp_path, [_slide(v, d[v]) for v in SPARSE for d in (SPARSE, RICH)])
    fills = {str(sh.fill.fore_color.rgb) for s in slides for sh in _named(s, "아이콘 원", "육각 배지", "해결 링", "목차 번호")}
    assert fills == {str(deck.BRAND), str(deck.BRAND_PALE)}
    pale = {str(sh.fill.fore_color.rgb) for s in slides if _named(s, "로드맵 막대") for sh in _named(s, "아이콘 원")}
    assert pale == {str(deck.BRAND_PALE)}  # 로드맵은 진한 단계 띠 아래 카드 안에 옅은 원 (2026-12-31)
    assert not [sh for s in slides for sh in _named(s, "카드 머리 선")]
    for s in slides:
        bars = [sh.fill.fore_color.rgb for sh in _named(s, "로드맵 막대")]
        light = [sum(c) for c in bars]
        assert light == sorted(light, reverse=True) and len(set(light)) == len(light)  # 뒤로 갈수록 진하게


def test_summary_label_beside_icon_and_headline_below(tmp_path):
    data = _slide("summary_flow", {"kind": "bullets", "bullets": ["과제: 공장별 수기 집계", "제안: 통합 계측", "효과: 피크 전력 절감"]})
    slides, quality = _build(tmp_path, [data])
    body = next(s for s in slides if _named(s, "요약 카드"))
    icons, labels, heads = _named(body, "아이콘 원"), _named(body, "요약 이름표"), _named(body, "요약 소제목")
    assert [x.text_frame.text for x in labels] == ["과제", "제안", "효과"] and len(icons) == len(heads) == 3
    for icon, label, head in zip(icons, labels, heads):
        assert label.left >= icon.left + icon.width and abs(label.top - icon.top) < 0.02 * EMU  # 아이콘 옆
        assert head.top >= icon.top + icon.height and head.left == icon.left                     # 그 아래 한 줄
        assert label.text_frame.paragraphs[0].runs[0].font.size.pt == 12 and head.text_frame.paragraphs[0].runs[0].font.size.pt == 18
    assert _overlaps(body) == [] and not [f for f in quality if f["level"] == "error"]


def test_sparse_rows_shrink_to_the_text(tmp_path):
    """글이 아주 적은 장: 줄 높이와 칸 너비를 글에 맞추고, 합치라고 알린다."""
    slides, quality = _build(tmp_path, [_slide("icon_cards", {"kind": "bullets", "bullets": ["집계: 월 1회", "대응: 늦음", "자료: 흩어짐"]})])
    body = next(s for s in slides if _named(s, "줄 설명 칸"))
    cells = _named(body, "줄 설명 칸")
    assert all(c.height / EMU < 0.95 for c in cells) and max(c.left + c.width for c in cells) / EMU < deck.RIGHT - 2
    (few,) = [f for f in quality if f["gate"] == "글이 적은 장"]
    assert "앞뒤 장과 합치거나" in few["text"] and "자료에 있는 숫자" in few["text"]
    assert not [f for f in quality if f["gate"].startswith("#21")]


def test_prompts_teach_band_names_and_endings():
    folder = Path(__file__).resolve().parent.parent / "app/ai/prompts"
    for name in ("proposal_outline.md", "proposal_outline_review.md"):
        text = (folder / name).read_text(encoding="utf-8")
        assert "할 수 있습니다" in text and "같은 방식·제품·단계" in text and "before_after" in text and "SO WHAT" not in text


# ---------------------------------------------------------------- 목차 쪽 번호 · 마무리 이름표 · 비교표 머리

def _deck_of(tmp_path, body, sections=("과제", "제안", "실행"), **closing):
    end = {"kind": "closing", "variant": "dark", "title": "함께 시작하겠습니다", "bullets": ["범위 확정: 1월"], **closing}
    return _build(tmp_path, [*body, end], sections=[{"name": s, "summary": f"{s} 요약"} for s in sections])


def _agenda(slides):
    """목차에 적힌 {섹션: 쪽 글}."""
    page = next(s for s in slides if _named(s, "목차"))
    names, pages = _named(page, "목차 섹션"), _named(page, "목차 쪽")
    assert len(names) == len(pages)
    return {n.text_frame.text: p.text_frame.text for n, p in zip(names, pages)}


def _real_pages(slides):
    """파일을 다시 읽어 센 {섹션: 쪽 번호들}: 본문 장의 섹션 이름표와 간지 제목으로 찾는다."""
    out: dict = {}
    for no, s in enumerate(slides, start=1):
        for sh in _named(s, "챕터", "간지 제목"):
            text = sh.text_frame.text if sh.has_text_frame else ""
            name = text.split("  ")[-1].strip()
            if name and name != "핵심 요약":
                out.setdefault(name, []).append(no)
    return out


def _expand(text):
    out = []
    for part in text.split(", "):
        a, _, b = part.partition("~")
        out += range(int(a), int(b or a) + 1)
    return out


def _plain(section, i, **extra):
    return {"kind": "bullets", "title": f"{section} 이야기 {i}", "section": section, "bullets": ["가: 나", "다: 라"], **extra}


SUMMARY = {"kind": "bullets", "variant": "summary_flow", "title": "요약입니다", "bullets": ["과제: 가", "제안: 나", "효과: 다"]}


@pytest.mark.parametrize("counts", [(1, 1, 1), (1, 4, 2), (5, 5, 4)])
@pytest.mark.parametrize("summary_at", [None, 0, 2])
def test_agenda_pages_match_the_file(tmp_path, counts, summary_at):
    """장이 늘거나 줄고(간지가 끼는 긴 덱까지) 핵심 요약이 뒤에 적혀 옮겨져도 목차의 쪽 번호가 파일의 쪽과 같다. 넘쳐서 나뉜 장도 센다."""
    body = [_plain(s, i) for s, n in zip(("과제", "제안", "실행"), counts) for i in range(n)]
    body[-1]["bullets"] = [f"항목 {i}: 설명" for i in range(23)]  # 세 장으로 나뉜다
    if summary_at is not None:
        body.insert(summary_at, {**SUMMARY, "section": "과제" if summary_at else "핵심 요약"})
    slides, quality = _deck_of(tmp_path, body)
    shown, real = _agenda(slides), _real_pages(slides)
    assert {k: _expand(v) for k, v in shown.items()} == real and list(shown) == ["과제", "제안", "실행"]
    assert len(slides) not in real["실행"]  # 마무리 장은 세지 않는다
    assert not [f for f in quality if f["level"] == "error" or f["gate"] in ("#28-W 글자 넘침", "글자 크기 체계")], quality


def test_agenda_pages_of_a_section_that_returns(tmp_path):
    """손으로 순서를 바꿔 섹션이 떨어져 있어도 맞는 쪽을 쓴다."""
    slides, _ = _deck_of(tmp_path, [_plain("과제", 1), _plain("과제", 2), _plain("제안", 1), _plain("과제", 3), _plain("실행", 1)])
    assert _agenda(slides) == {"과제": "3~4, 6", "제안": "5", "실행": "7"}
    assert {k: _expand(v) for k, v in _agenda(slides).items()} == _real_pages(slides)
    assert deck._page_ranges([3, 5, 7, 9]) == "3" and deck._page_ranges([4]) == "4" and deck._page_ranges([]) == ""


def test_old_outline_without_sections_has_no_agenda(tmp_path):
    slides, _ = _build(tmp_path, [{"kind": "bullets", "title": "옛 장입니다", "key_message": KM, "bullets": ["가: 나", "다: 라"]}, {"kind": "closing", "title": "감사합니다"}])
    assert len(slides) == 3 and not [s for s in slides if _named(s, "목차", "목차 쪽")]


def test_closing_label_is_korean_and_not_repeated(tmp_path):
    slides, _ = _deck_of(tmp_path, [_plain("과제", 1)])
    assert [sh.text_frame.text for sh in _named(slides[-1], "마무리 라벨")] == ["다음 단계"]
    slides, _ = _deck_of(tmp_path, [_plain("과제", 1)], title="다음 단계")
    assert not _named(slides[-1], "마무리 라벨") and "NEXT" not in _text(slides[-1])


def test_comparison_head_colours(tmp_path):
    slides, quality = _build(tmp_path, [_slide("comparison", SPARSE["comparison"])])
    table = next(sh for s in slides for sh in _named(s, "비교표")).table
    head = [table.cell(0, c) for c in range(3)]
    assert [str(c.fill.fore_color.rgb) for c in head] == ["66717D", "2E4359", "5A7690"]
    assert {str(c.text_frame.paragraphs[0].runs[0].font.color.rgb) for c in head} == {"FFFFFF"}
    assert not [f for f in quality if f["level"] == "error" or f["gate"].startswith("#14")]
