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
def test_line_only_on_figure_and_price_slides(slide, wanted):
    assert deck_sources.wants_line(slide) is wanted


def test_customer_deck_shows_names_on_figure_and_price_slides_only(user_client, db, settings):
    p = outlined_proposal(db, settings)
    good = _trend(db, "공공건물 의무 대상 확대")
    a, b = "solutions/1/card.md", materials.path_of(good.id)
    path, found = _make(user_client, db, settings, p, _slide(PLAIN, a), _slide(CHART, a, b), _slide(PRICE, a))
    lines = _lines(path)
    assert [t for _, t in lines] == ["자료: AI 에너지 절감, 공공건물 의무 대상 확대", "자료: AI 에너지 절감"] and not found
    sizes = {r.font.size.pt for s in Presentation(path).slides for sh in s.shapes if sh.name == "출처" for par in sh.text_frame.paragraphs for r in par.runs}
    assert sizes == {12.0}
    assert "card.md" not in _all_text(path)
    assert any("Source: " in t for _, t in _lines(internal_deck_path(path)))  # 내부 검토용은 그대로


def test_every_page_of_a_split_chart_keeps_the_line(tmp_path):
    many = {**CHART, "categories": [f"{i}월" for i in range(1, 31)], "series": [{"name": "사용량", "values": list(range(10, 40))}]}
    out, stats = tmp_path / "a.pptx", {}
    build_deck(_outline(_slide(many, "solutions/1/card.md", "x")), out, audience="customer", customer_sources={"solutions/1/card.md": "가상 자료"}, stats=stats, today=date(2026, 12, 31))
    assert len(_lines(out)) >= 2 and {t for _, t in _lines(out)} == {"자료: 가상 자료"}
    assert len([f for f in stats["quality"] if f["gate"] == "자료 줄"]) == 1  # 알림은 한 번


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
    "사내 공조 검토안", "공조 제어 초안", "공조 원가표", "공조제어.pptx", "자료/공조", "https://a.test 공조", "공조 021234567", "나래전자 공조 제어", "나래 전자 공조",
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


def test_research_material_needs_every_source_opened(db, settings):
    p = outlined_proposal(db, settings)

    def labels(m):
        return deck_sources.customer_labels(db, p, _outline(_slide(CHART, materials.path_of(m.id))))

    good = _trend(db, "공공건물 의무 대상 확대")
    assert labels(good) == {materials.path_of(good.id): "공공건물 의무 대상 확대"}
    assert labels(_trend(db, "요금 전망", SHUT)) == {}  # 본문 미확인
    assert labels(_trend(db, "의무 대상 38.4% 확대")) == {}  # 본문에 없는 숫자
    good.name = "의무 대상 확대 (우리 메모용)"  # 사람이 바꾼 이름
    db.commit()
    assert labels(good) == {}
    idea = material(db, "발굴한 생각", "본문", report=survey(db, suggestions=[{"title": "발굴한 생각", "reason": "본문", "sources": []}]), item="suggestion:0")
    assert labels(idea) == {} and labels(material(db, "조사를 모르는 자료", "본문")) == {}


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
    assert len(found) == 1 and "출처 4개" in found[0]["text"] and not any(n in json.dumps(found, ensure_ascii=False) for n in names)
