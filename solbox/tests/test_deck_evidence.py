"""근거를 함께 보이는 장 모양 넷 (`app/deck_evidence.py`)과 2026-12-31 다듬기: 빈 요약 카드, 표지 숫자 크기, 표·목차·실적·위험 카드.
글은 모두 지어낸 회사·수치다."""
import copy
from datetime import date

import pytest
from pptx import Presentation

from app import deck, deck_evidence, deck_layouts, ontology
from app.proposals import clean_outline, slide_from_form, slide_to_form

R = ['solutions/1/card.md']
A={"kind":"bullets","variant":"chart_reasons","section":"과제","title":"오래된 배관일수록 공기가 많이 샙니다","subtitle":"공장 40곳을 재 보니 이음부 몇 곳이 손실을 키웠습니다","key_message":"이음부부터 고치면 새는 전력을 가장 빨리 줄입니다",
 "left_title":"작은 이음부 누설이 손실의 대부분입니다","note":"배관 점검 40건의 건수와 손실 전력 비중, 2023~2025년","unit":"%","chart_type":"bar","categories":["손실 전력","누설 건수"],"series":[{"name":"이음부 누설","values":[82.5,35]},{"name":"그 밖의 누설","values":[17.5,65]}],
 "kpis":[{"value":"40","unit":"건 중 14건","label":"이음부에서 시작된 누설","note":""},{"value":"6.5~7.2","unit":"bar","label":"누설이 시작되는 압력","note":""}],
 "bullets":["점검 제외: 2021년 이전 배관은 검사 목록에 없어 고장 난 뒤에야 손을 봅니다","부분 교체: 새 구역에만 계측기가 있어 옛 구역은 얼마나 새는지 모릅니다","예산 승인: 손실 금액이 보이지 않아 공장마다 품의가 다음 해로 넘어갑니다"],"icons":["calendar-clock","construction","wallet"],"sources":R}
B={"kind":"bullets","variant":"split_causes","section":"원인","title":"배관 나이와 구매비가 누설을 남깁니다","subtitle":"배관을 놓은 해에 따라 검사 여부가 달라집니다",
 "nodes":[{"label":"2021년 이전 배관","group":"검사 제외","detail":"공장이 알아서 살핌"},{"label":"2022년 이후 신설 배관","group":"점검 의무","detail":"해마다 한 번 검사"}],
 "bullets":["설치 시기: 2021년 이전 배관은 검사 목록에 없습니다","부분 교체: 새 배관에만 계측기가 있습니다","높은 구매비: 계측기 값이 첫해에 몰립니다","설치 뒤 관리: 두 해 뒤에는 돌볼 사람이 없습니다"],
 "remains":["다음 점검일이 없음","옛 구역은 값을 모름","공장별 품의가 늦어짐","고장 나면 직접 수리"],"icons":["calendar-clock","construction","wallet","wrench"],"sources":R}
C={"kind":"table","variant":"cause_method","section":"해결","title":"원인마다 다른 방법으로 누설을 줄입니다","subtitle":"공장 사정에 따라 빌리거나 삽니다",
 "columns":["원인","도입 방법","공장이 얻는 점"],"rows":[["설치 시기","분기 점검: 분기마다 전 구역을 초음파로 잽니다","옛 배관도 새 배관과 같게"],["부분 교체","구축형 묶음: 배관을 바꿀 때 계측기까지 답니다","계측까지 함께 끝남"],["높은 구매비","대여형 이용료: 달마다 쓰는 만큼 냅니다","첫해 구매비 부담 없음"],["설치 뒤 관리","관리 포함: 전담 기사가 분기마다 방문합니다","담당자 출동 횟수 감소"]],"icons":["shield-check","construction","wallet","headset"],"sources":R}
D={"kind":"steps","variant":"steps_evidence","section":"해결","title":"새는 곳을 바로 찾아 잠급니다","subtitle":"센서가 압력을 재고 구역 밸브가 스스로 잠깁니다",
 "steps":[{"name":"감지","detail":"초음파와 압력 센서"},{"name":"경보","detail":"압력 저하 예비경보"},{"name":"차단","detail":"구역 밸브 자동 차단"},{"name":"수리","detail":"이음부 교체 키트"},{"name":"기록","detail":"구역별 기록 보관"}],
 "left_title":"라인마다 경보 압력이 다릅니다","chart_type":"column","categories":["도장 라인","포장 라인","조립 라인"],"series":[{"name":"예비경보","values":[62,58,51]},{"name":"자동 차단","values":[48,44,39]}],"unit":"","note":"",
 "right_title":"사무실에서도 배관 상태를 봅니다","right":["지금 압력: 라인마다 압력과 센서 연결을 화면에 표시","문자 알림: 압력이 떨어지면 당번에게 문자를 보냄","점검 기록: 누가 언제 고쳤는지 월별로 남김"],
 "icons": ["radar","triangle-alert","power","wrench","clipboard-list","monitor","smartphone","database"],"sources":R}

FOUR = {s["variant"]: s for s in (A, B, C, D)}
PT = 12700


def _build(tmp_path, slides, name="d.pptx", **kw):
    stats = {}
    outline = {"title": "누설 관리 제안", "sections": [{"name": n, "summary": ""} for n in ("과제", "원인", "해결")],
               "slides": [{"kind": "cover", "title": "표지 제목", "cover_facts": []}, *slides]}
    kw.setdefault("audience", "customer")
    deck.build_deck(outline, tmp_path / name, today=date(2026, 12, 31), stats=stats, customer_name="가온정밀", **kw)
    return list(Presentation(tmp_path / name).slides), stats["quality"]


def _named(slide, *names):
    return [sh for sh in slide.shapes if sh.name in names]


def _box(sh):
    return tuple(round(v / PT, 1) for v in (sh.left, sh.top, sh.width, sh.height))


def _text(slide):
    out = []
    for sh in slide.shapes:
        if sh.has_text_frame:
            out.append(sh.text_frame.text)
        if sh.has_table:
            out += [c.text_frame.text for r in sh.table.rows for c in r.cells]
    return "\n".join(out)


def _flat(s):
    return "".join(str(s).split())


def _hard(quality):
    """새 모양 때문에 나온 검사 결과 (글 분량·시각 자료 비율처럼 글 자체를 보는 검사는 뺀다)."""
    return [q for q in quality if q["gate"] not in ("시각 자료 비율", "글 분량", "글이 적은 장", "같은 끝맺음")]


def _page(slides, variant):
    return next(s for s in slides if _named(s, f"모양 {variant}"))


@pytest.mark.parametrize("variant", list(FOUR))
def test_drawn_on_one_page_and_gates_pass(tmp_path, variant):
    slides, quality = _build(tmp_path, [FOUR[variant]])
    assert len(slides) == 3  # 표지, 목차, 이 장
    page = _page(slides, variant)
    assert _hard(quality) == []
    seen = _flat(_text(page))
    s = FOUR[variant]
    for part in [*s.get("bullets", []), *s.get("right", []), *s.get("remains", []), *(c for r in s.get("rows", []) for c in r), s.get("left_title", ""), s.get("right_title", ""),
                 *(st["detail"] for st in s.get("steps", [])), *(n["detail"] for n in s.get("nodes", []))]:
        for piece in str(part).split(": ", 1):
            assert _flat(piece) in seen, piece
    sizes = {r.font.size.pt for sh in page.shapes if sh.has_text_frame for p in sh.text_frame.paragraphs for r in p.runs}
    assert sizes <= set(deck.TYPE_SCALE)
    assert all(sh.left >= 0 and sh.top >= 0 and sh.left + sh.width <= 960 * PT + 9525 and sh.top + sh.height <= 540 * PT for sh in page.shapes)


def _near(got, want, tol=1.0):
    assert len(got) == len(want) and all(abs(a - b) <= tol for a, b in zip(got, want)), (got, want)


def test_places_match_the_design_standard(tmp_path):
    """자리와 크기가 디자인팀 기준(샘플 4·5·6·8쪽)과 1pt 안쪽으로 같다."""
    slides, _ = _build(tmp_path, [A, B, C, D])
    a, b, c, d = (_page(slides, v) for v in FOUR)
    _near(_box(_named(a, "그래프 카드")[0]), (30.4, 142.6, 439.2, 293.0))
    for sh, y in zip(_named(a, "까닭 카드"), (142.6, 243.8, 345.1), strict=True):
        _near(_box(sh), (484.0, y, 445.7, 90.5))
    _near(_box(_named(b, "경계 카드")[0]), (30.4, 142.6, 899.3, 102.0))
    assert [_box(x)[0] for x in _named(b, "경계 띠")] == [52.0, 534.0]
    for sh, x in zip(_named(b, "원인 카드"), (30.4, 258.8, 487.2, 715.6), strict=True):
        _near(_box(sh), (x, 261.0, 214.0, 212.0), 1.5)
    for left, right, y in zip(_named(c, "원인 칸"), _named(c, "방법 칸"), (168.0, 245.0, 322.0, 399.0), strict=True):
        _near(_box(left), (30.4, y, 216.0, 67.0))
        _near(_box(right), (271.6, y, 658.1, 67.0))
    for sh, x in zip(_named(d, "단계 띠"), (30.4, 212.4, 394.4, 576.4, 758.4), strict=True):
        _near(_box(sh), (x, 142.6, 171.2, 78.0))
    _near(_box(_named(d, "그래프 카드")[0]), (30.4, 237.0, 475.2, 237.0))
    _near(_box(_named(d, "기능 카드")[0]), (520.0, 237.0, 409.7, 237.0))
    names = [sh.text_frame.text for sh in _named(d, "기능 이름")]
    assert names == [x.split(": ")[0] for x in D["right"]]


def test_share_chart_is_stacked_and_values_are_kept(tmp_path):
    slides, _ = _build(tmp_path, [A, D])
    chart = _named(_page(slides, "chart_reasons"), "그래프")[0].chart
    assert "STACKED_100" in str(chart.chart_type)
    assert {s.name: list(s.values) for s in chart.plots[0].series} == {"이음부 누설": [35, 82.5], "그 밖의 누설": [65, 17.5]}
    assert "CLUSTERED" in str(_named(_page(slides, "steps_evidence"), "그래프")[0].chart.chart_type)  # 비율이 아니면 누적으로 그리지 않는다


def _cut(s, **kw):
    return {**copy.deepcopy(s), **kw}


NO_CHART = {"categories": [], "series": [], "unit": "", "note": "", "chart_type": ""}
SHORTER = {
    "까닭 둘": _cut(A, bullets=A["bullets"][:2], icons=A["icons"][:2]),
    "까닭 넷": _cut(A, bullets=[*(b.split(":")[0] + ": 짧은 설명입니다" for b in A["bullets"]), "점검 인력: 한 사람이 네 곳을 봅니다"], icons=[]),
    "그래프 없이 숫자만": _cut(A, **NO_CHART),
    "숫자 없이 그래프만": _cut(A, kpis=[]),
    "그래프 제목 없음": _cut(A, left_title="", note=""),
    "그래프도 숫자도 없음": _cut(A, kpis=[], left_title="", key_message="", **NO_CHART),
    "구간 없음": _cut(B, nodes=[]),
    "구간도 남는 문제도 없음": _cut(B, nodes=[], remains=[]),
    "원인 셋": _cut(B, bullets=B["bullets"][:3], remains=B["remains"][:3]),
    "원인 둘, 남는 문제 없음": _cut(B, bullets=B["bullets"][:2], remains=[]),
    "두 줄": _cut(C, rows=C["rows"][:2]),
    "세 줄": _cut(C, rows=C["rows"][:3]),
    "다섯 줄": _cut(C, rows=[*C["rows"], ["교육", "담당자 교육: 분기마다 한 번 교육합니다", "담당자가 바뀌어도 이어짐"]], icons=[]),
    "얻는 것 없음": _cut(C, columns=C["columns"][:2], rows=[r[:2] for r in C["rows"]]),
    "단계 셋": _cut(D, steps=D["steps"][:3]),
    "단계 넷": _cut(D, steps=D["steps"][:4]),
    "목록 없음": _cut(D, right=[], right_title=""),
    "그래프 없이 목록만": _cut(D, left_title="", **NO_CHART),
    "목록 둘": _cut(D, right=D["right"][:2]),
    "목록 넷": _cut(D, right=[*D["right"], "보고서: 달마다 한 번 보냄"]),
    "단계 설명 없음": _cut(D, steps=[{"name": s["name"], "detail": ""} for s in D["steps"]]),
}


@pytest.mark.parametrize("case", list(SHORTER))
def test_missing_or_fewer_items_still_fit(tmp_path, case):
    """개수가 적거나 자료가 없는 칸이 있어도 같은 모양으로 그리고 검사를 통과한다. 없는 자리에 글을 지어 채우지 않는다."""
    s = SHORTER[case]
    assert deck_layouts.fits(s), case
    slides, quality = _build(tmp_path, [s])
    assert _page(slides, s["variant"]) and _hard(quality) == [], case


LONG = "설비마다 점검 기준과 담당이 달라 같은 누설도 어떤 곳은 바로 고치고 어떤 곳은 다음 분기까지 미뤄 두는 일이 되풀이됩니다 "


@pytest.mark.parametrize("variant", list(FOUR))
def test_long_text_moves_to_other_pages_without_losing_words(tmp_path, variant):
    """글이 칸에 들지 않으면 글자를 줄이거나 자르지 않고 지금 있던 모양의 장으로 나눈다. 적힌 글과 숫자는 모두 남는다."""
    s = copy.deepcopy(FOUR[variant])
    if variant == "cause_method":
        s["rows"] = [[a, f"{b.split(':')[0]}: {LONG * 2}", c] for a, b, c in s["rows"]]
    elif variant == "steps_evidence":
        s["right"] = [f"{x.split(':')[0]}: {LONG * 2}" for x in s["right"]]
    else:
        s["bullets"] = [f"{x.split(':')[0]}: {LONG * 2}" for x in s["bullets"]]
    assert not deck_layouts.fits(s)
    slides, quality = _build(tmp_path, [s])
    assert not [q for q in quality if q["level"] == "error"]
    seen = _flat("\n".join(map(_text, slides)))
    assert seen.count(_flat(LONG)) == 2 * len(s.get("rows") or (s["right"] if variant == "steps_evidence" else s["bullets"]))
    for word in [*(x.split(":")[0] for x in s.get("bullets", []) + s.get("right", [])), *(r[2] for r in s.get("rows", [])), *(st["detail"] for st in s.get("steps", [])), *(n["label"] for n in s.get("nodes", [])),
                 *(k["label"] for k in s.get("kpis", []))]:
        assert _flat(word) in seen, word
    if s.get("series"):
        values = [v for page in slides for g in _named(page, "그래프") for x in g.chart.plots[0].series for v in x.values]
        assert sorted(values) == sorted(v for x in s["series"] for v in x["values"])


def test_more_rows_than_fit_repeat_the_same_layout(tmp_path):
    s = _cut(C, rows=[[f"원인 {i}", f"방법 {i}: 한 줄 설명", f"얻는 것 {i}"] for i in range(7)], icons=["wrench"] * 7)
    slides, _ = _build(tmp_path, [s])
    pages = [p for p in slides if _named(p, "모양 cause_method")]
    assert [len(_named(p, "원인 칸")) for p in pages] == [4, 3]


def test_cause_names_can_be_checked_across_pages():
    assert [x.split(":")[0] for x in B["bullets"]] == [r[0] for r in C["rows"]]


# ---------------------------------------------------------------- 구성안 정리·폼·내보내기

def _clean(tmp_path, *slides):
    from app.ai.proposal_tasks import Outline

    out = Outline(title="t", slides=[{"kind": "cover", "title": "표지"}, *copy.deepcopy(slides), {"kind": "closing", "title": "끝"}])
    return clean_outline(out, tmp_path)["slides"][1:-1]


@pytest.mark.parametrize("variant", list(FOUR))
def test_ai_outline_keeps_the_layout_fields(tmp_path, variant):
    s, = _clean(tmp_path, FOUR[variant])
    assert s["variant"] == variant
    for key in ("bullets", "remains", "nodes", "kpis", "rows", "right", "left_title", "right_title", "categories", "icons"):
        assert s[key] == FOUR[variant].get(key, type(s[key])()), key


def test_ai_layout_without_evidence_goes_back_to_the_old_one(tmp_path):
    """그래프나 숫자가 없으면 '숫자와 까닭'·'단계와 근거' 를 쓰지 않는다. 구간이 둘이 아니면 띠를 빼고 알린다. 숫자는 셋째부터 알리고 뺀다."""
    a, d, b, k = _clean(tmp_path, _cut(A, kpis=[], **NO_CHART), _cut(D, right=[], **NO_CHART), _cut(B, nodes=B["nodes"][:1]), _cut(A, kpis=[*A["kpis"], {"value": "9", "unit": "곳", "label": "셋째 숫자", "note": ""}]))
    assert (a["variant"], d["variant"]) == ("icon_cards", "roadmap")
    assert b["nodes"] == [] and any("2021년 이전 배관" in c for c in b["needs_check"])
    assert len(k["kpis"]) == 2 and k["series"] and any("셋째 숫자" in c for c in k["needs_check"])


def test_ai_chart_that_cannot_be_drawn_is_dropped_not_guessed(tmp_path):
    s, = _clean(tmp_path, _cut(A, series=[{"name": "이음부", "values": [82.5]}]))
    assert s["series"] == [] and s["categories"] == [] and s["variant"] == "chart_reasons" and s["kpis"]


@pytest.mark.parametrize("variant", list(FOUR))
def test_edit_form_round_trip(variant):
    s = FOUR[variant]
    form = slide_to_form(s)
    back = slide_from_form(s["kind"], form)
    for key, value in s.items():
        if key == "steps":
            value = [{**v, "tasks": [], "output": ""} for v in value]
        assert back[key] == value, key


def test_form_refuses_fields_of_another_layout():
    form = {**slide_to_form(B), "variant_bullets": "icon_cards"}
    with pytest.raises(ValueError, match="두 구간"):
        slide_from_form("bullets", form)
    with pytest.raises(ValueError, match="2줄"):
        slide_from_form("bullets", {**slide_to_form(B), "ev_sides": "하나만"})
    with pytest.raises(ValueError, match="4줄"):
        slide_from_form("steps", {**slide_to_form(D), "ev_list": "\n".join("가나" + str(i) for i in range(5))})
    with pytest.raises(ValueError, match="2개까지"):
        slide_from_form("bullets", {**slide_to_form(A), "aux_kpis": "1\n2\n3"})


def test_edit_screen_shows_and_saves_the_new_fields(user_client, db, settings):
    from tests.test_proposal_deck3 import outlined_proposal

    p = outlined_proposal(db, settings)
    slides = [dict(s) for s in p.outline["slides"]]
    slides[1] = {**slides[1], **slide_from_form("steps", slide_to_form(D))}
    p.outline = {**p.outline, "slides": slides}
    db.commit()
    page = user_client.get(f"/proposals/{p.id}/outline?open=1").text
    for text in ("오른쪽 목록 제목", D["right_title"], D["left_title"], "그래프 제목: " + D["left_title"], ontology.SLIDE_VARIANTS["steps"]["steps_evidence"], "두 구간"):
        assert text in page
    form = {**slide_to_form(slides[1]), "kind": "steps", "ev_list_title": "바꾼 목록 제목"}
    r = user_client.post(f"/proposals/{p.id}/outline/slides/1", data=form, follow_redirects=False)
    assert r.status_code in (302, 303), r.text[:300]
    db.refresh(p)
    assert p.outline["slides"][1]["right_title"] == "바꾼 목록 제목" and p.outline["slides"][1]["right"] == D["right"]


def test_customer_copy_drops_internal_lines_with_their_icons():
    s = _cut(D, right=[D["right"][0], "내부 자료: solutions/3/card.md 참고", D["right"][2]])
    out = deck._scrub_customer(s)
    assert out["right"] == [D["right"][0], D["right"][2]] and out["icons"] == [*D["icons"][:6], D["icons"][7]]
    c = deck._scrub_customer(_cut(C, rows=[C["rows"][0], ["원인", "방법: solutions/3/card.md", ""], *C["rows"][2:]]))
    assert len(c["rows"]) == 3 and c["icons"] == [C["icons"][0], *C["icons"][2:]]


def test_export_text_carries_every_field():
    from app.outline_export import _slide_lines

    text = "\n".join("\n".join(_slide_lines(s)) for s in FOUR.values())
    for part in (A["left_title"], D["left_title"], D["right_title"], "지금 압력", "검사 제외", "2022년 이후 신설 배관"):
        assert part in text


# ---------------------------------------------------------------- 결함 둘과 다듬기

SUMMARY = {"kind": "bullets", "variant": "summary_flow", "section": "핵심 요약", "title": "오래된 배관부터 누설을 줄입니다", "bullets": ["과제: 오래된 배관의 누설", "제안: 대여형 중심 도입", "효과: 전력과 관리 부담 경감"]}
AFTER = {"kind": "diagram", "diagram_type": "before_after", "section": "효과", "title": "손실과 부담이 함께 줄어듭니다", "key_message": "손실을 줄입니다", "left_title": "도입 전", "right_title": "도입 후",
         "left": ["설치: 계측 없음", "투자: 한 번에 구매", "관리: 직접 점검"], "right": ["설치: 옛 구역까지 계측", "투자: 초기 구매 없음", "관리: 원격 확인"]}
CHART = {"kind": "chart", "section": "과제", "title": "이음부 누설의 손실이 큽니다", "key_message": "이음부부터 봅니다", "chart_type": "bar", "categories": ["손실 전력", "건수"], "series": [{"name": "이음부", "values": [82.5, 35]}], "unit": "%"}


def _summary_items(slides):
    page = next(s for s in slides if _named(s, "모양 summary_flow"))
    return page, [sh.text_frame.text.split("\n") for sh in sorted(_named(page, "요약 항목"), key=lambda x: x.left)]


def test_summary_cards_are_not_empty_when_section_names_differ(tmp_path):
    """결함: '제안' 섹션이 없고 '해결'·'원인' 을 쓰거나, 과제가 그래프뿐이고 효과가 도입 전후뿐이면 카드 아래 글이 비었다."""
    slides, _ = _build(tmp_path, [SUMMARY, CHART, B, C, AFTER])
    page, items = _summary_items(slides)
    assert items[:2] == [B["bullets"][:3], [r[1] for r in C["rows"][:3]]]  # 이름만 옮기지 않고 설명까지 (2026-12-31 "뜻이 안 통함")
    assert items[2:] == [["옛 구역까지 계측", "초기 구매 없음", "원격 확인"]]
    everything = _flat("\n".join(_text(s) for s in slides if s is not page))
    assert all(_flat(part) in everything for card in items for x in card for part in x.split(": "))  # 뒤의 장에 있는 글만 옮긴다


def test_summary_card_uses_page_titles_when_only_a_chart_is_left(tmp_path):
    slides, _ = _build(tmp_path, [SUMMARY, CHART, C, AFTER])
    _, items = _summary_items(slides)
    assert items[0] == [CHART["title"]] and all(items)


def test_summary_without_any_match_gets_low_cards_in_the_middle(tmp_path):
    """옮길 글이 없으면 지어내지 않고 카드를 낮춰 숫자 띠와 함께 본문 가운데에 둔다."""
    odd = [_cut(CHART, section="첫째"), _cut(AFTER, section="둘째")]
    facts = [{"value": "40곳", "label": "점검한 공장"}, {"value": "24시간 이내", "label": "긴급 투입"}]
    outline = {"title": "t", "sections": [{"name": "첫째", "summary": ""}, {"name": "둘째", "summary": ""}], "slides": [{"kind": "cover", "title": "표지", "cover_facts": facts}, SUMMARY, *odd]}
    deck.build_deck(outline, tmp_path / "x.pptx", today=date(2026, 12, 31))
    page = next(s for s in Presentation(tmp_path / "x.pptx").slides if _named(s, "모양 summary_flow"))
    assert not _named(page, "요약 항목")
    card, strip = _box(_named(page, "요약 카드")[0]), _box(_named(page, "숫자 띠")[0])
    top, bottom = card[1] - deck.BODY_Y_TIGHT * 72, deck.BODY_BOTTOM_FREE * 72 - strip[1] - strip[3]
    assert card[3] < 140 and abs(top - bottom) < 3 and top > 20


@pytest.mark.parametrize("values,size", [(["1,240곳", "24시간 이내", "3년 이상"], 26), (["2곳", "2주", "6월 전"], 26), (["가나다라마바사아", "2주", "6월 전"], 18)])
def test_cover_facts_share_one_size(tmp_path, values, size):
    """결함: '24시간 이내' 만 18 로 줄었다. 나란한 숫자는 늘 같은 크기이고, 하나라도 넘치면 셋을 함께 줄인다."""
    outline = {"title": "t", "slides": [{"kind": "cover", "title": "표지", "cover_facts": [{"value": v, "label": "이름"} for v in values]}, CHART]}
    deck.build_deck(outline, tmp_path / "c.pptx", today=date(2026, 12, 31))
    cover = Presentation(tmp_path / "c.pptx").slides[0]
    got = [(sh.text_frame.text, sh.text_frame.paragraphs[0].runs[0].font.size.pt) for sh in _named(cover, "세 마디 값")]
    assert got == [(v, size) for v in values]
    assert not [sh for sh in _named(cover, "세 마디 값") if sh.text_frame._txBody.bodyPr.find("{http://schemas.openxmlformats.org/drawingml/2006/main}normAutofit") is not None]


def test_plain_table_has_dark_header_and_no_guessed_pick(tmp_path):
    t = {"kind": "table", "section": "해결", "title": "대여형이 맞습니다", "key_message": "승인이 어려우면 대여형입니다", "columns": ["비교 항목", "대여형", "구매형"],
         "rows": [["소유", "공급사", "공장"], ["초기 비용", "없음", "한 번에 지급"], ["맞는 곳", "승인이 어려운 공장", "공사 예정 공장"]]}
    slides, quality = _build(tmp_path, [t])
    shape = next(sh for s in slides for sh in s.shapes if sh.name == "표")
    fills = [[str(c.fill.fore_color.rgb) for c in r.cells] for r in shape.table.rows]
    assert fills[0] == ["66717D", "5A7690", "5A7690"] and all(r[1:] == ["FFFFFF", "FFFFFF"] for r in fills[1:])  # 권하는 열은 구성안에 칸이 없어 강조하지 않는다
    assert _box(shape)[0] == 30.4 and abs(_box(shape)[2] - 899.3) < 1 and _hard(quality) == []


def test_agenda_shows_first_page_title_as_the_conclusion(tmp_path):
    slides, quality = _build(tmp_path, [CHART, B, C])
    page = next(s for s in slides if _named(s, "목차"))
    assert [sh.text_frame.text for sh in _named(page, "목차 결론")] == [CHART["title"], B["title"], C["title"]]
    assert "CONTENTS" not in _text(page) and _hard(quality) == []


def test_risk_cards_do_not_say_the_same_thing_twice(tmp_path):
    r = {"kind": "two_column", "variant": "risk_cards", "section": "해결", "title": "도입 전에 조건을 정합니다", "left_title": "위험", "right_title": "대응", "left": ["임대 조건", "신고 명의", "오경보", "부품 교체"],
         "right": ["이용료를 먼저 맞춥니다", "주체를 나눕니다", "범위를 남깁니다", "비용을 정합니다"], "decide": ["이용료와 기간", "신고 주체", "무상 범위", "교체 비용"], "how": ["계약 전에 합의", "착수 회의에서 결정", "계약서에 기재", "계약서에 기재"]}
    slides, quality = _build(tmp_path, [r])
    page = _page(slides, "risk_cards")
    assert not _named(page, "위험 대응") and len(_named(page, "물음 이름표")) == 8 and _hard(quality) == []
    slides, _ = _build(tmp_path, [_cut(r, how=["", "", "", ""])], name="e.pptx")
    assert len(_named(_page(slides, "risk_cards"), "위험 대응")) == 4  # 하나라도 없으면 대응 문장을 그대로 보인다


def test_record_chart_sums_only_countable_units(tmp_path):
    k = {"kind": "kpi", "variant": "hex", "section": "해결", "title": "전국에서 바로 투입합니다", "kpis": [{"value": "310", "unit": "곳", "label": "점검한 공장", "note": "3년 합계"}, {"value": "8", "unit": "개사", "label": "협력사", "note": "전국"}],
         "chart_type": "column", "categories": ["동부", "서부", "남부"], "series": [{"name": "투입 인력", "values": [12, 7, 5]}], "unit": "명", "note": "하루 안에 투입하는 인력", "icons": ["award", "wrench"]}
    slides, _ = _build(tmp_path, [k])
    assert [sh.text_frame.text for sh in _named(_page(slides, "hex"), "그래프 합계")] == ["24명"]
    slides, _ = _build(tmp_path, [_cut(k, unit="%")], name="p.pptx")
    assert not _named(_page(slides, "hex"), "그래프 합계")


def test_split_off_only_touches_its_own_layouts():
    assert deck_evidence.split_off({**B, "variant": "icon_cards"}) == [] and deck_evidence.split_off(CHART) == []
