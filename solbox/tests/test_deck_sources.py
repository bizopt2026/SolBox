"""고객용 PPT 의 "자료:" 줄 (사용자 결정 2026-12-31 "통계·가격 장에만 넣어"): 통계·가격 장에만, 고객에게 보여도 되는 이름만."""
import json
import zipfile
from datetime import date

import pytest
from pptx import Presentation

from app import deck_sources, materials
from app.deck import build_deck
from app.models import Activity, Contact, Customer, Opportunity, Partner, Project, Solution
from app.proposals import internal_deck_path
from tests.conftest import outlined_proposal
from tests.test_materials import OPEN, SHUT, material, survey

CHART = {"kind": "chart", "title": "전력 사용이 줄었습니다", "chart_type": "column", "categories": ["전", "후"], "series": [{"name": "사용량", "values": [82, 61]}], "unit": "%"}
PRICE = {"kind": "table", "title": "규격마다 가격이 다릅니다", "columns": ["규격", "가격"], "rows": [["작은 것", "120만 원"], ["큰 것", "240만 원"]]}
PLAIN = {"kind": "bullets", "title": "AI 에너지 절감으로 시작합니다", "bullets": ["진단: 한 달", "설치: 두 달"]}


def _slide(base, *paths):
    return {"key_message": "", "needs_check": [], "checked": [], **base, "sources": list(paths)}


def _outline(*slides):
    return {"title": "제안", "slides": [{"kind": "cover", "title": "제안"}, *slides, {"kind": "closing", "title": "다음 단계", "bullets": ["진단: 1주"]}]}


def _lines(path):
    return [(n, sh.text_frame.text) for n, s in enumerate(Presentation(path).slides, 1) for sh in s.shapes if sh.name == "출처"]


def _all_text(path):
    """파일 안의 모든 글 (슬라이드, 노트, 파일 속성, 그래프 자료까지)."""
    out = []
    with zipfile.ZipFile(path) as z:
        for name in z.namelist():
            data = z.read(name)
            if name.endswith(".xlsx"):
                import io
                with zipfile.ZipFile(io.BytesIO(data)) as inner:
                    out += [inner.read(n).decode("utf-8", "ignore") for n in inner.namelist()]
            elif name.endswith((".xml", ".rels")):
                out.append(data.decode("utf-8", "ignore"))
    return "\n".join(out)


def _trend(db, name, url=OPEN, **kw):
    return material(db, name, "본문", report=survey(db, [{"headline": name, "summary": "본문", "sources": [url]}]), **kw)


def _make(client, db, settings, p, *slides):
    p.outline = _outline(*slides)
    db.commit()
    client.post(f"/proposals/{p.id}/deck")
    db.expire_all()
    path = settings.decks_dir / str(p.id) / p.deck_name
    return path, [f for f in p.deck_quality or [] if f["gate"] == "자료 줄"]


# ---------------------------------------------------------------- 어느 장에 적나

@pytest.mark.parametrize("slide, wanted", [
    (CHART, True), (PRICE, True), (PLAIN, False), ({**CHART, "kind": "cover"}, False), ({**PRICE, "kind": "closing"}, False),
    ({"kind": "kpi", "kpis": [{"value": "3", "unit": "곳", "label": "청사"}]}, True),
    ({"kind": "bullets", "variant": "icon_cards", "bullets": ["가: 나"], "kpis": [{"value": "3", "label": "청사"}]}, True),
    ({"kind": "table", "columns": ["규격", "값(만 원)"], "rows": [["작은 것", "120"]]}, True),
    ({"kind": "bullets", "bullets": ["원인: 3 원인을 봅니다", "인원: 2명"]}, False),
])
def test_line_only_on_stat_and_price_slides(slide, wanted):
    assert deck_sources.wants_line(slide) is wanted


def _words(text):
    return {"kind": "bullets", "bullets": [f"머리말: {text}"]}


@pytest.mark.parametrize("text", ["120만 원", "₩120,000", "$1,200", "５백원", "5백원", "3천 원입니다", "1억 2천만 원", "월 1,200원씩", "120만", "가격은 80만~120만", "2.5억", "100억 원대"])
def test_amounts_are_price(text):
    assert deck_sources.is_price(_words(text))


@pytest.mark.parametrize("text", ["2원화", "3 원스톱", "제2 원료 창고", "제2원 창고", "3 원인을 봅니다", "120만 명", "3만 곳", "2억 건", "1만 kWh", "원가 관리"])
def test_other_words_are_not_price(text):
    assert not deck_sources.is_price(_words(text))


@pytest.mark.parametrize("text", ["250곳", "37%", "0.5%p 줄어듦", "３７％", "1.5배", "120만 명", "3만 곳", "1,250대 설치", "12건", "80톤", "1만 kWh", "120개"])
def test_quantities_and_rates_are_statistics(text):
    assert deck_sources.is_stat(_words(text)) and not deck_sources.is_price(_words(text))


@pytest.mark.parametrize("text", ["2027년", "2026-12-31", "2026. 12. 31.", "12월 31일", "3개월", "12개월", "24개월 뒤", "52주", "24시간", "2단계", "3가지", "단계 10", "3곳부터", "2명이 맡음", "3대 과제", "10대 과제",
                                  "제12건물", "100kW", "43인치", "250 채널", "10년", "24시간 365일", "AB-200 장비", "2배관", "12.31 회의", "3교대", "연 12회"])
def test_dates_periods_steps_and_specs_get_no_line(text):
    assert not deck_sources.wants_line(_words(text))


def test_table_with_unit_in_the_header_is_statistics():
    table = {"kind": "table", "columns": ["지역", "대상(곳)"], "rows": [["가", "8"], ["나", "9"]]}
    assert deck_sources.is_stat(table) and deck_sources.is_stat({**table, "columns": ["지역", "비율 (%)"]}) and not deck_sources.is_stat({**table, "columns": ["지역", "순서"]})


def test_customer_deck_shows_solution_names_on_stat_and_price_slides_only(user_client, db, settings):
    p = outlined_proposal(db, settings)
    a, b = "solutions/1/card.md", "solutions/2/card.md"  # AI 에너지 절감, 스마트 조명
    path, found = _make(user_client, db, settings, p, _slide(PLAIN, a), _slide({**PLAIN, "title": "스마트 조명을 더합니다"}, b), _slide(CHART, a, b), _slide(PRICE, a),
                        _slide({**PLAIN, "bullets": ["대상: 250곳", "절감: 37%"]}, a))
    assert [t for _, t in _lines(path)] == ["자료: AI 에너지 절감, 스마트 조명", "자료: AI 에너지 절감", "자료: AI 에너지 절감"] and not found
    sizes = {r.font.size.pt for s in Presentation(path).slides for sh in s.shapes if sh.name == "출처" for par in sh.text_frame.paragraphs for r in par.runs}
    assert sizes == {12.0}
    assert "card.md" not in _all_text(path)
    assert any("Source: " in t for _, t in _lines(internal_deck_path(path)))  # 내부 검토용은 그대로


@pytest.mark.parametrize("other", ["opportunities/1.md", "research"])
def test_one_hidden_source_blanks_the_line(user_client, db, settings, other):
    """일부만 적으면 그것만 근거인 것처럼 읽힌다: 하나라도 쓸 수 없으면 줄을 쓰지 않고 알린다."""
    p = outlined_proposal(db, settings)
    if other == "research":
        other = materials.path_of(_trend(db, "공공건물 의무 대상 확대").id)  # 본문을 확인한 자료도 이름은 쓰지 않는다
    path, found = _make(user_client, db, settings, p, _slide(PLAIN), _slide(CHART, "solutions/1/card.md", other), _slide(PRICE, "solutions/1/card.md"))
    assert [t for _, t in _lines(path)] == ["자료: AI 에너지 절감"]  # 가격 장의 줄만
    assert len(found) == 1 and "1개" in found[0]["text"] and "의무 대상" not in _all_text(path)


def test_every_page_of_a_split_chart_keeps_the_line(tmp_path):
    many = {**CHART, "categories": [f"{i}월" for i in range(1, 31)], "series": [{"name": "사용량", "values": list(range(10, 40))}]}
    out, stats = tmp_path / "a.pptx", {}
    build_deck(_outline(_slide(many, "solutions/1/card.md")), out, audience="customer", customer_sources={"solutions/1/card.md": "가상 자료"}, stats=stats, today=date(2026, 12, 31))
    assert len(_lines(out)) >= 2 and {t for _, t in _lines(out)} == {"자료: 가상 자료"}
    build_deck(_outline(_slide(many, "solutions/1/card.md", "x")), out, audience="customer", customer_sources={"solutions/1/card.md": "가상 자료"}, stats=stats, today=date(2026, 12, 31))
    assert not _lines(out) and len([f for f in stats["quality"] if f["gate"] == "자료 줄"]) == 1  # 알림은 한 번


def test_long_list_is_shortened_not_hidden(tmp_path):
    labels = {f"solutions/{i}/card.md": f"가상 솔루션 이름이 조금 긴 것 {'가나다라마바사'[i]}" for i in range(7)}
    out, stats = tmp_path / "a.pptx", {}
    build_deck(_outline(_slide(CHART, *labels)), out, audience="customer", customer_sources=labels, stats=stats, today=date(2026, 12, 31))
    assert _lines(out)[0][1].startswith("자료: 가상 솔루션") and " 외 " in _lines(out)[0][1] and not [f for f in stats["quality"] if f["gate"] == "자료 줄"]


# ---------------------------------------------------------------- 어떤 이름을 적나

def _labels(db, p, name, *, stage="boxed", text=None):
    s = Solution(name=name, stage=stage)
    db.add(s)
    db.commit()
    path = materials.path_of(s.id)
    return deck_sources.customer_labels(db, p, _outline(_slide({**PLAIN, "title": name if text is None else text}), _slide(CHART, path))), path


def test_registered_solution_needs_box_and_visible_name(db, settings):
    p = outlined_proposal(db, settings)
    labels, path = _labels(db, p, "가상 공조 제어")
    assert labels == {path: "가상 공조 제어"}
    assert _labels(db, p, "가상 급수 제어", text="다른 글")[0] == {}  # 이 파일에 보이지 않는 이름
    assert _labels(db, p, "가상 조명 제어", stage="hold")[0] == {}


@pytest.mark.parametrize("name", [
    "사내 공조 검토안", "공조 제어 초안", "공조 원가표", "영업용 공조", "공조 할인안", "공조 리베이트", "공조 협의안", "공조 PoC", "공조 poc", "공조제어.pptx", "자료/공조", "https://a.test 공조", "공조 021234567", "나래전자 공조 제어", "나래 전자 공조",
    "가온테크 공조", "공조 이하늘", "공조 새 청사 이전 사업", "가상시장 확대 영업 공조", "공조 분기 점검 방문 기록", "아주 긴 이름 " * 20,
])
def test_doubtful_names_stay_out(db, settings, name):
    p = outlined_proposal(db, settings)
    other = Customer(name="(주)나래전자")
    db.add_all([other, Partner(name="가온테크")])
    db.flush()
    db.add_all([Contact(name="이하늘", customer_id=other.id), Project(name="새 청사 이전 사업", customer_id=other.id), Opportunity(name="가상시장 확대 영업", customer_id=other.id),
                Activity(title="분기 점검 방문 기록", date=date(2026, 12, 1), raw_text="x")])
    db.commit()
    assert _labels(db, p, name.strip())[0] == {}


def test_research_material_names_are_never_used(db, settings):
    """리서치 자료의 이름은 AI 가 쓴 한 줄이라 원문 제목처럼 보이면 안 된다: 본문을 확인했어도, 그 글이 파일에 보여도 쓰지 않는다."""
    p = outlined_proposal(db, settings)
    for m in (_trend(db, "공공건물 의무 대상 확대"), _trend(db, "요금 전망", SHUT), _trend(db, "박스에 담은 동향")):
        m.stage = "boxed"
        db.commit()
        assert deck_sources.customer_labels(db, p, _outline(_slide({**PLAIN, "title": m.name}), _slide(CHART, materials.path_of(m.id)))) == {}


def test_hidden_names_do_not_leak_anywhere_in_the_customer_file(user_client, db, settings):
    p = outlined_proposal(db, settings)
    db.add(Partner(name="가온테크"))
    names = ["가온테크 공조 제어", "사내 공조 검토안"]
    rows = [Solution(name=n, stage="boxed") for n in names]
    db.add_all(rows)
    db.commit()
    shut = _trend(db, "요금 전망 조사", SHUT)
    paths = [materials.path_of(s.id) for s in (*rows, shut)] + ["opportunities/1.md"]
    path, found = _make(user_client, db, settings, p, _slide(PLAIN), _slide(CHART, *paths))
    text = _all_text(path)
    assert not _lines(path) and not any(n in text for n in [*names, "요금 전망 조사", "card.md", "opportunities"])
    assert not any(s.has_notes_slide for s in Presentation(path).slides)
    assert len(found) == 1 and "출처 가운데 4개" in found[0]["text"] and not any(n in json.dumps(found, ensure_ascii=False) for n in names)
