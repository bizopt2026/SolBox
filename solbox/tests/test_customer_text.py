"""고객용 장의 모든 칸을 같은 기준으로 거른다 (`app/customer_text.py`). 짝이 되는 칸은 밀리지 않고, 확인한 숫자는 남는다."""
import copy
import json
from datetime import date

import pytest
from pptx import Presentation

from app import checks, customer_text, materials, ontology
from app.ai.proposal_tasks import AISlide, CoverFact, Kpi, Node, Series, Step
from app.deck import build_deck
from app.proposals import has_contact
from tests.conftest import outlined_proposal, refining_proposal
from tests.test_materials import OPEN, SHUT, material, survey

NOTE = checks.material_unverified("가상", True)
CODES = {"kind", "variant", "chart_type", "diagram_type", "icons", "cover_art", "sources", "needs_check"}  # 고객에게 글로 보이지 않는 칸. 새 칸이 글이면 여기에 넣지 말고 `customer_text` 에서 거른다
PARTS = {"steps": Step, "kpis": Kpi, "nodes": Node, "series": Series, "cover_facts": CoverFact}
BAD = "글 7.3%"
CONTACT = "가상 담당 hong@example.test"


def _held(*texts):
    return {"kind": "bullets", "title": "전망", "bullets": list(texts), "sources": ["x"], "needs_check": [NOTE]}


def _outline(*slides, held=("전망: 7.3%",), **kw):
    return {"title": "제안", "slides": [{"kind": "cover", "title": "표지", "cover_facts": []}, *slides, _held(*held), {"kind": "bullets", "title": "대상", "bullets": ["대상: 25곳"], "sources": ["y"]}], **kw}


def _body(slide, **kw):
    """거른 뒤의 그 장 (넣지 않았으면 None)."""
    out = materials.customer_outline(_outline(slide, **kw))
    return None if out.get("_left_out") else out["slides"][1]


def _full(kind, variant="", diagram=""):
    """모든 칸을 채운 장."""
    return {**AISlide(kind=kind).model_dump(), "kind": kind, "variant": variant, "diagram_type": diagram, "title": "제목", "section": "과제", "key_message": "결론입니다", "subtitle": "부제", "note": "기준", "unit": "명",
            "left_title": "왼쪽", "right_title": "오른쪽", "axis_x": "가로", "axis_y": "세로", "center": "나",
            "bullets": ["가: 하나", "나: 둘", "다: 셋"], "remains": ["남음", "", "더 남음"], "left": ["가: 하나", "나: 둘", "다: 셋"], "right": ["가: 넷", "나: 다섯", "다: 여섯"],
            "decide": ["정함", "함께", "따로"], "how": ["표로", "만나서", "글로"], "columns": ["항목", "가", "나"], "rows": [["첫째", "하나", "둘"], ["둘째", "셋", "넷"], ["셋째", "다섯", "여섯"]],
            "steps": [{"name": f"단계 {x}", "detail": "봅니다", "tasks": ["본다", "잰다"], "output": "기록"} for x in "가나다"],
            "kpis": [{"value": "25", "unit": "곳", "label": f"청사 {x}", "note": "기준"} for x in "가나다"], "nodes": [{"label": f"층 {x}", "detail": "장치", "group": "앞"} for x in "가나다"],
            "chart_type": "column", "categories": ["전", "후", "뒤"], "series": [{"name": "사용", "values": [25, 25, 25]}], "icons": ["zap", "gauge", "wrench"],
            "cover_facts": [{"value": "25곳", "label": "청사"}], "sources": [], "needs_check": []}


SHAPES = [(k, v, "") for k in ontology.SLIDE_KINDS if k != "diagram" for v in ("", *ontology.SLIDE_VARIANTS.get(k, {}))] + [("diagram", v, d) for d in ontology.DIAGRAM_TYPES for v in ("", *ontology.SLIDE_VARIANTS.get("diagram", {}))]


def _spots(slide, text=BAD):
    """글이 든 자리 하나씩에 거를 숫자를 넣은 장들 `(자리 이름, 장)`. 칸 목록은 AI 가 채우는 장의 정의에서 읽는다."""
    for key in AISlide.model_fields:
        if key in CODES:
            continue
        if key in PARTS:
            for field in PARTS[key].model_fields:
                s = copy.deepcopy(slide)
                s[key][1 % len(s[key])][field] = ([7.3, 25, 25] if text == BAD else [25, 25, 25]) if field == "values" else [text, "본다"] if field == "tasks" else text
                yield f"{key}.{field}", s
        elif key == "rows":
            for i in (0, 1):
                s = copy.deepcopy(slide)
                s["rows"][1][i] = text
                yield f"rows.{i}", s
        else:
            s = copy.deepcopy(slide)
            if isinstance(s[key], list):
                s[key][1] = text
            else:
                s[key] = text
            yield key, s


@pytest.mark.parametrize("shape", SHAPES, ids=lambda x: "-".join(p for p in x if p))
def test_every_text_field_is_filtered(shape):
    clean = _full(*shape)
    assert materials.customer_outline(_outline(clean))["slides"][1] == clean  # 거를 것이 없으면 그대로
    for name, slide in _spots(clean):
        out = materials.customer_outline(_outline(slide))
        assert "7.3" not in json.dumps(out, ensure_ascii=False), name
        assert out.get("_left_out") or out["slides"][1] == clean or out["slides"][1].get("_cut") or name == "section", name
    for name, slide in _spots(clean, CONTACT):  # 연락처는 출처가 있는 장에서도, 뺀 장이 없어도 거른다
        out = materials.customer_outline({"title": "제안", "slides": [{"kind": "cover", "title": "표지"}, {**slide, "sources": ["y"]}]})
        assert "@" not in json.dumps(out, ensure_ascii=False), name


@pytest.mark.parametrize("shape", SHAPES, ids=lambda x: "-".join(p for p in x if p))
def test_filtered_slides_draw(tmp_path, shape):
    """거른 장도 PPT 로 그려지고, 파일의 글과 그래프에 그 숫자와 연락처가 없다."""
    slides = [s for _, s in _spots(_full(*shape))] + [s for _, s in _spots(_full(*shape), CONTACT)]
    out = materials.customer_outline(_outline(*slides))
    build_deck(out, tmp_path / "a.pptx", audience="customer", today=date(2026, 12, 31))
    seen = []
    for slide in Presentation(tmp_path / "a.pptx").slides:
        for sh in slide.shapes:
            seen.append(sh.text_frame.text if sh.has_text_frame else "")
            if sh.has_table:
                seen += [c.text for r in sh.table.rows for c in r.cells]
            if sh.has_chart:
                seen += [str(v) for pl in sh.chart.plots for x in pl.series for v in x.values]
    assert "7.3" not in "\n".join(seen) and "@" not in "\n".join(seen)


# ---------------------------------------------------------------- 짝과 뜻

def _bad(slide, key, i, field=None):
    s = copy.deepcopy(slide)
    if field:
        s[key][i][field] = BAD
    else:
        s[key][i] = BAD
    return s


@pytest.mark.parametrize("side", ["left", "right"])
def test_risk_and_before_after_drop_the_whole_pair(side):
    risk = _body(_bad(_full("two_column", "risk_cards"), side, 1))
    assert risk["left"] == ["가: 하나", "다: 셋"] and risk["right"] == ["가: 넷", "다: 여섯"]
    assert risk["decide"] == ["정함", "따로"] and risk["how"] == ["표로", "글로"] and risk["icons"] == ["zap", "wrench"]
    ba = _body(_bad(_full("diagram", "", "before_after"), side, 0))
    assert ba["left"] == ["나: 둘", "다: 셋"] and ba["right"] == ["나: 다섯", "다: 여섯"] and ba["how"] == ["만나서", "글로"] and ba["icons"] == ["gauge", "wrench"]


def test_unpaired_columns_drop_only_that_line():
    s = {**_full("two_column"), "left": ["손으로 적음", "늦게 앎"], "right": ["바로 앎", "함께 봄"]}
    out = _body(_bad(s, "left", 0))
    assert out["left"] == ["늦게 앎"] and out["right"] == ["바로 앎", "함께 봄"]


def test_paired_cells_are_blanked_in_place():
    out = _body(_bad(_full("two_column", "risk_cards"), "how", 1))
    assert out["how"] == ["표로", "", "글로"] and len(out["left"]) == 3
    out = _body(_bad(_full("bullets", "icon_cards"), "bullets", 0))
    assert out["bullets"] == ["나: 둘", "다: 셋"] and out["remains"] == ["", "더 남음"] and out["icons"] == ["gauge", "wrench"]


def test_steps_icons_follow_steps_and_list():
    full = {**_full("steps", "steps_evidence"), "icons": ["a", "b", "c", "d", "e", "f"]}
    assert _body(_bad(full, "steps", 1, "name"))["icons"] == ["a", "c", "d", "e", "f"]
    out = _body(_bad(full, "right", 0))
    assert out["icons"] == ["a", "b", "c", "e", "f"] and len(out["steps"]) == 3
    out = _body(_bad(full, "steps", 1, "detail"))
    assert [st["detail"] for st in out["steps"]] == ["봅니다", "", "봅니다"]


def test_table_drops_named_row_and_column_and_blanks_a_cell():
    full = _full("table")
    assert _body(_bad(full, "columns", 2)) | {} and _body(_bad(full, "columns", 2))["rows"] == [["첫째", "하나"], ["둘째", "셋"], ["셋째", "다섯"]]
    cell, row = copy.deepcopy(full), copy.deepcopy(full)
    cell["rows"][1][2], row["rows"][1][0] = BAD, BAD
    assert _body(cell)["rows"][1] == ["둘째", "셋", ""] and _body(cell)["center"] == "나"
    assert [r[0] for r in _body(row)["rows"]] == ["첫째", "셋째"]


def test_chart_goes_whole():
    card = _body(_bad(_full("bullets", "icon_cards"), "categories", 0))
    assert card["series"] == [] and card["categories"] == [] and len(card["bullets"]) == 3
    assert _body(_bad(_full("chart"), "categories", 0)) is None


def test_title_becomes_the_section_name():
    assert _body({**_full("steps"), "title": BAD})["title"] == "과제"
    assert _body({**_full("steps"), "title": BAD, "section": ""}) is None
    assert _body({**_full("closing"), "title": BAD})["title"] == customer_text.CLOSING_TITLE


# ---------------------------------------------------------------- 확인한 숫자와 짧은 숫자

def test_confirmed_numbers_stay():
    s = {**_full("steps"), "title": "25곳부터 시작", "key_message": "25곳과 7.3%"}
    out = _body(s, held=("전망: 7.3%, 25곳",))
    assert out["title"] == "25곳부터 시작" and out["key_message"] == "" and out["kpis"] == s["kpis"]  # 25 는 출처가 있는 다른 장에 있다
    assert _body({**_full("table"), "title": BAD, "sources": ["y"]})["title"] == BAD  # 출처를 적은 장은 거르지 않는다
    done = {**_full("bullets"), "title": BAD, "needs_check": [NOTE], "checked": [NOTE]}
    assert _body(done) == done  # 사람이 확인한 장


def test_short_numbers_and_years_are_filtered_too():
    s = {**_full("steps"), "title": "2031년까지 끝냅니다", "key_message": "8곳부터 봅니다"}
    out = _body(s, held=("전망: 2031년 8곳",))
    assert out["title"] == "과제" and out["key_message"] == ""


def test_sections_and_titles(db, settings):
    p = refining_proposal(db, settings)
    p.title = "7.3% 아끼는 제안"
    p.outline = _outline({**_full("steps"), "section": "7.3% 과제"}, {**_full("bullets"), "section": "방법", "sources": ["y"]},
                         sections=[{"name": "7.3% 과제", "summary": "봅니다"}, {"name": "방법", "summary": "7.3% 줄임"}])
    p.outline = {**p.outline, "title": "7.3% 아끼는 제안", "slides": [{**p.outline["slides"][0], "title": "7.3% 아끼는 제안"}, *p.outline["slides"][1:]]}
    db.commit()
    out = materials.customer_deck(db, p)
    assert "7.3" not in json.dumps(out, ensure_ascii=False) and "7.3" not in materials.customer_title(db, p)
    assert out["sections"] == [{"name": "방법", "summary": ""}] and out["slides"][0]["title"] == out["title"] != ""


def test_author_is_told(tmp_path):
    outline = _outline({**_full("steps"), "key_message": BAD}, {**_full("chart"), "categories": ["전", BAD, "뒤"]})
    out, stats = materials.customer_outline(outline), {}
    assert out["_left_out"] == {"number": [3]} and "_cut" not in json.dumps(outline)
    build_deck(out, tmp_path / "a.pptx", audience="customer", stats=stats, today=date(2026, 12, 31))
    told = [f for f in stats["quality"] if f["gate"] == "확인하지 않은 숫자"]
    assert len(told) == 2 and any("구성안 3장" in f["text"] for f in told) and "7.3" not in json.dumps(told, ensure_ascii=False)


# ---------------------------------------------------------------- 연락처

@pytest.mark.parametrize("text", ["02-123-4567", "(02) 1234-5678", "031.123.4567", "010 1234 5678", "01012345678", "070-1234-5678", "+82 10-1234-5678", "0505-123-4567", "전화02-123-4567", "T.02-123-4567로",
                                  "대표번호 1588-1234", "문의: 1600 1234", "hong@example.test", "메일은 hong.g@mail.example.test 입니다",
                                  "02–123–4567", "010 — 1234 — 5678", "02 - 123 - 4567", "０２－１２３－４５６７", "０１０ １２３４ ５６７８", "1588-1234", "１５８８–１２３４", "1577 - 0100", "가맹 문의 1600–1800",
                                  "+1 415-555-0100", "+44 20 7946 0958", "+81-3-1234-5678", "+1 (415) 555-0100", "Tel. 415-555-0100", "phone: (415) 555-0100"])
def test_contacts_are_found(text):
    assert has_contact(text) and has_contact(f"가나 {text}")


@pytest.mark.parametrize("text", ["2026-12-31", "2026.01.02 ~ 2027.02.2028", "2026. 1. 2.", "20261231", "120만 원", "1,200,000,000원", "3000000000원", "1000 2000 3000", "0.021 1234 5678", "1500-2000 kWh", "1600-1800명",
                                  "024 1234원", "설비 AB-02-123-4567", "2027-02-1234-5678", "담당: 시설팀", "담당: 사람마다 다릅니다", "24시간 365일", "연락처를 한곳에 모읍니다", "2026년 1588 1234", "02 1억 2000만 원", "단계 01 2027 2028",
                                  "2019–2023", "2019 – 2023년", "２０１９－２０２３", "1600–1800", "1588-1600", "1800 - 2400", "1,500–2,000만 원", "1588-1234mm", "규격 1588-1234", "모델: 1588-1234", "AB-1588-1234", "1588-1234-01", "문서 번호 1544-0001",
                                  "+15 000 000 000원", "+3.2%p", "+120 000 000 원", "415-555-0100", "문의 2026-12-31", "문의: 2026. 12. 31. 까지", "2027-01-15 ~ 2027-02-28", "₩1588-", "250–300–4000"])
def test_dates_amounts_and_codes_are_not_contacts(text):
    assert not has_contact(text)
    slide = {**_full("table"), "rows": [["첫째", text, "둘"], ["둘째", "셋", "넷"]]}
    outline = {"title": "제안", "slides": [{"kind": "cover", "title": "표지"}, slide]}
    assert materials.customer_outline(outline) is outline


def test_our_contact_line_stays(user_client, db, settings):
    from app.models import User
    from tests.test_materials_proposal import deck_text

    p = outlined_proposal(db, settings)
    for u in db.query(User):
        u.contact = "02-555-0100 / we@example.test"
    slides = [*p.outline["slides"]]
    slides[1] = {**slides[1], "bullets": ["전력비 증가", "문의: 031-555-0199"]}
    slides[-1] = {**slides[-1], "bullets": ["진단: 1주", "설치: 김가상 010-5555-0123"]}
    p.outline = {**p.outline, "slides": slides}
    db.commit()
    user_client.post(f"/proposals/{p.id}/deck")
    db.expire_all()
    for text in (deck_text(settings.decks_dir / str(p.id) / p.deck_name), user_client.get(f"/proposals/{p.id}/outline/export").text):
        assert "02-555-0100 / we@example.test" in text and "031-555-0199" not in text and "010-5555-0123" not in text and "진단" in text
    assert [f["slide"] for f in p.deck_quality if f["gate"] == "연락처"]


def test_title_with_contact_is_replaced(db, settings):
    p = refining_proposal(db, settings)
    p.title = "제안 010-5555-0123"
    p.outline = {"title": p.title, "slides": [{"kind": "cover", "title": p.title}, _full("bullets")]}
    db.commit()
    out = materials.customer_deck(db, p)
    assert "5555" not in json.dumps(out) and "5555" not in materials.customer_title(db, p) and out["slides"][0]["title"] == out["title"] != ""


def test_long_text_is_read_quickly():
    import time

    start = time.perf_counter()
    for text in ("a" * 60000, "a.b-" * 15000, "0" * 60000, "+1 " * 20000, "문의 " * 20000, "1588-" * 12000):
        assert not has_contact(text)
    assert time.perf_counter() - start < 3


def test_title_never_takes_a_section_name_with_the_other_kind():
    s = {**_full("steps"), "title": CONTACT, "section": "7.3% 과제"}
    for slide in (s, {**s, "title": BAD, "section": CONTACT}, {**s, "sources": ["y"]}):
        out = json.dumps(materials.customer_outline(_outline(slide)), ensure_ascii=False)
        assert "7.3" not in out and "@" not in out


def test_person_line_is_told_not_removed(tmp_path):
    outline = {"title": "제안", "slides": [{"kind": "cover", "title": "표지"}, {**_full("bullets"), "bullets": ["담당: 김가상", "점검: 달마다"]}, {**_full("bullets"), "bullets": ["담당: 시설팀", "점검: 달마다"]}]}
    out, stats = materials.customer_outline(outline), {}
    assert out is outline
    build_deck(out, tmp_path / "a.pptx", audience="customer", stats=stats, contact=["담당: 이우리"], today=date(2026, 12, 31))
    assert len([f for f in stats["quality"] if f["gate"] == "담당 이름"]) == 1
    build_deck(out, tmp_path / "b.pptx", audience="internal", stats=stats, today=date(2026, 12, 31))
    assert not [f for f in stats["quality"] if f["gate"] == "담당 이름"]


@pytest.mark.parametrize("attached", [True, False])
def test_customer_file_and_export_use_the_filter(user_client, db, settings, attached):
    from app.proposals import internal_deck_path
    from tests.test_materials_proposal import deck_text

    p = outlined_proposal(db, settings)
    good, shut = (material(db, n, n, report=survey(db, [{"headline": n, "summary": n, "sources": [s]}])) for n, s in (("확인한 자료", OPEN), ("확인하지 않은 자료", SHUT)))
    if attached:
        materials.attach(db, "proposal", p.id, [shut.id], None)
    held = {**_held("전망: 8곳 2031년"), "sources": [materials.path_of(shut.id)], "needs_check": [checks.material_unverified(shut.name, True)]}
    plan = {**_full("steps"), "title": "2031년 추진 일정", "key_message": "8곳부터 시작합니다", "kpis": [], "right": [], "left": [], "nodes": [], "series": [], "rows": [], "columns": [], "bullets": []}
    p.outline = {"title": "제안", "slides": [{"kind": "cover", "title": "제안"}, plan, held, {**_full("bullets"), "kpis": [], "rows": [], "nodes": [], "sources": [materials.path_of(good.id)]}, {"kind": "closing", "title": "다음 단계", "bullets": ["진단: 8주"]}]}
    db.commit()
    user_client.post(f"/proposals/{p.id}/deck")
    db.expire_all()
    path = settings.decks_dir / str(p.id) / p.deck_name
    for text in (deck_text(path), user_client.get(f"/proposals/{p.id}/outline/export").text.split("## 장별 내용")[1].split("## 작성자")[0]):
        assert "2031" not in text and "8곳" not in text and "8주" not in text and "단계 가" in text
    assert "2031" in deck_text(internal_deck_path(path))
