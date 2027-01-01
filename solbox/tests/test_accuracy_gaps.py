"""정확성 원칙(본질과 매니페스토 원칙 1)의 빈틈 메우기 (2026-12-11).

사람에게 건네는 정보는 출처가 있고, 확인이 필요한 것은 그렇다고 드러난다. 자료에 없는 수치·실적은 만들지 않는다."""
import json
from pathlib import Path

import pytest

from app import checks
from app.ai.proposal_tasks import DirectionsOut, Outline
from app.proposals import clean_directions, clean_outline, unverified_numbers
from tests.conftest import make_proposal_world, make_research_world

PROMPTS = Path(__file__).resolve().parents[1] / "app" / "ai" / "prompts"


def _write(root: Path, rel: str, text: str) -> str:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return rel


def _outline(*middle) -> Outline:
    return Outline.model_validate({"title": "제안", "slides": [{"kind": "cover", "title": "제안"}, *middle, {"kind": "closing", "title": "감사합니다"}]})


def _number_notes(slide: dict) -> list[str]:
    return [n for n in slide["needs_check"] if n.startswith(checks.NUMBER_UNVERIFIED)]


# ---- 1. 구성안 장의 숫자를 출처 파일에서 찾는다 ----

def test_numbers_missing_from_sources_become_checks(tmp_path):
    src = _write(tmp_path, "solutions/1/card.md", "# 공조 제어\n- 절감률 23% (2025년 시범)\n- 설치 1,200대\n")
    out = clean_outline(_outline(
        {"kind": "kpi", "title": "기대 효과", "kpis": [{"value": "23", "unit": "%", "label": "절감률"}, {"value": "45", "unit": "%", "label": "비용"}],
         "sources": [src]},
        {"kind": "bullets", "title": "도입 실적", "bullets": ["1200대 설치", "운영비 3,400만원 절감"], "sources": [src]},
        {"kind": "table", "title": "범위", "columns": ["항목", "값"], "rows": [["대수", "1,200"]], "sources": [src]},
    ), tmp_path)["slides"]
    kpi, bullets, table = out[1], out[2], out[3]
    assert _number_notes(kpi) == [checks.number_unverified(["45"])]
    assert _number_notes(bullets) == [checks.number_unverified(["3400"])]  # 쉼표만 떼고 견준다 (만원 단위를 맞추지 않는다)
    assert _number_notes(table) == []
    assert checks.check_kind(_number_notes(kpi)[0]) == "decide"  # 확인할 점 (근거 문제는 출처가 없거나 열지 못한 것)


def test_small_numbers_years_dates_and_counts_are_not_claims(tmp_path):
    src = _write(tmp_path, "solutions/1/card.md", "# 공조 제어\n아무 숫자 없음\n")
    out = clean_outline(_outline(
        {"kind": "steps", "title": "2027년 3단계 추진", "steps": [{"name": "착수", "detail": "2027.03.02 시작, 3개월"}, {"name": "구축", "detail": "12월 3일까지 5곳"}],
         "sources": [src]},
        {"kind": "bullets", "title": "24시간 운영", "bullets": ["365일 무중단 관제", "2026-12 착수", "1차 대상 10곳"], "sources": [src]},
    ), tmp_path)["slides"]
    assert _number_notes(out[1]) == [] and _number_notes(out[2]) == []


def test_unsourced_slides_keep_old_rules(tmp_path):
    out = clean_outline(_outline(
        {"kind": "kpi", "title": "효과", "kpis": [{"value": "45", "unit": "%", "label": "절감"}]},
        {"kind": "bullets", "title": "현황", "bullets": ["전력비 300억"]},
    ), tmp_path)["slides"]
    assert out[1]["needs_check"] == [checks.NO_FIGURE_SOURCE_NOTE]
    assert out[2]["needs_check"] == [checks.NO_EVIDENCE_NOTE]


def test_unverified_numbers_helper(tmp_path):
    src = _write(tmp_path, "customers/1.md", "연간 전력비 4.50억 원, 1,000대")
    assert unverified_numbers(["전력비 4.5억", "1000대", "새 수치 77%"], tmp_path, [src]) == ["77"]
    assert unverified_numbers(["77%"], tmp_path, []) == []  # 출처가 없으면 이 검사는 하지 않는다 (기존 규칙이 본다)


# ---- 3. 웹 조사 사본이 출처인 장 ----

def test_research_source_adds_web_check(tmp_path):
    web = _write(tmp_path, "research/2026-12-01-market-1.md", "# 시장 동향\n시장 규모 30% 성장\n")
    card = _write(tmp_path, "solutions/1/card.md", "# 공조\n")
    out = clean_outline(_outline(
        {"kind": "bullets", "title": "시장", "bullets": ["시장 30% 성장"], "sources": [web, card]},
        {"kind": "bullets", "title": "솔루션", "bullets": ["공조 제어"], "sources": [card]},
    ), tmp_path)["slides"]
    assert checks.WEB_RESEARCH_CHECK in out[1]["needs_check"] and _number_notes(out[1]) == []
    assert checks.WEB_RESEARCH_CHECK not in out[2]["needs_check"]


# ---- 1·2. 제안 방향: 근거와 기대 효과의 숫자 ----

def _directions(s1, card_rel, rationale_text, effects):
    return DirectionsOut.model_validate({"directions": [{
        "title": "전력비 절감", "solutions": [{"solution_id": s1.id}],
        "rationale": [{"text": rationale_text, "sources": [card_rel]}], "effects": effects}]})


def test_direction_rationale_and_effect_numbers(db, settings):
    p, c, b, s1, s2, s3 = make_proposal_world(db, settings)
    card = f"solutions/{s1.id}/card.md"
    _write(settings.knowledge_dir, card, "# AI 에너지 절감\n시범 현장 절감률 18%\n")
    out = _directions(s1, card, "시범 현장에서 18% 절감, 회수 기간 2.5년", ["전력비 18% 절감", "운영비 40% 절감", "운영 편의 향상"])
    d = clean_directions(db, p, out, settings.knowledge_dir)[0]
    assert checks.number_unverified(["2.5"]) in d["needs_check"]
    assert d["unverified_effects"] == ["운영비 40% 절감"]  # 숫자가 든 효과만, 출처 글에 없는 것만
    assert checks.effect_unverified("운영비 40% 절감") in d["needs_check"]
    assert d["effects"] == ["전력비 18% 절감", "운영비 40% 절감", "운영 편의 향상"]


def test_direction_effects_without_any_source(db, settings):
    p, c, b, s1, s2, s3 = make_proposal_world(db, settings)
    out = DirectionsOut.model_validate({"directions": [{"title": "t", "solutions": [{"solution_id": s1.id}], "effects": ["비용 30% 절감"]}]})
    d = clean_directions(db, p, out, settings.knowledge_dir)[0]
    assert d["unverified_effects"] == ["비용 30% 절감"]


def test_direction_card_shows_badge_on_unverified_effect(user_client, db, settings):
    p, c, b, s1, s2, s3 = make_proposal_world(db, settings)
    p.directions = [{"title": "전력비 절감", "summary": "", "rationale": [], "needs_check": [],
                     "solutions": [{"solution_id": s1.id, "name": s1.name, "role": ""}],
                     "effects": ["전력비 18% 절감", "운영비 40% 절감"], "unverified_effects": ["운영비 40% 절감"]}]
    p.status = "directions"
    db.commit()
    page = user_client.get(f"/proposals/{p.id}").text
    assert '<li><span class="unsourced">운영비 40% 절감</span> <b class="no-src">출처 없음</b></li>' in page
    assert "<li>전력비 18% 절감</li>" in page


# ---- 4. 프롬프트 문구 ----

AI_RULE = '사본 맨 위에 "- {{ai_label}}: 예" 줄이 있는 기록은 AI 가 만든 것이라'


@pytest.mark.parametrize("name", ["proposal_directions", "research_keywords", "proposal_outline", "proposal_chat", "research_suggest"])
def test_prompts_treat_ai_generated_records_as_unverified(name):
    text = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
    assert AI_RULE in text and "확인되지 않은 자료로 다루세요" in text


def test_cowork_prompt_cites_material_and_puts_accuracy_first():
    text = (PROMPTS / "cowork_chat.md").read_text(encoding="utf-8")
    assert "근거가 된 자료 이름을 괄호로" in text
    assert "정확성 규칙을 먼저 따릅니다" in text


# ---- 5. 발굴 방향 제안의 출처가 비면 배지 ----

def test_suggestion_without_sources_shows_badge(app, admin_client, db, settings, fake_claude):
    from app.ai.queue import process_next
    from app.models import ResearchRun
    from tests.test_research_area import AREA_JSON

    world = make_research_world(db, settings)
    data = {"suggestions": [
        {"kind": "push", "title": "출처 있는 제안", "solution_ids": [world.s1.id], "sources": [f"solutions/{world.s1.id}/card.md"]},
        {"kind": "new", "title": "출처를 잃은 제안", "sources": ["nope.md"]}], "insights": []}
    fake_claude.set(mode="ok", result=[AREA_JSON, AREA_JSON, json.dumps(data, ensure_ascii=False)])
    admin_client.post("/research/run")
    while process_next(app.state.session_factory, app.state.runner, settings):
        pass
    run = db.query(ResearchRun).one()
    page = admin_client.get(f"/research/runs/{run.id}").text
    row = lambda t: page.split(f'<span title="{t}">')[1].split("</a>")[0]  # noqa: E731
    assert 'data-code="nolink"' in row("출처를 잃은 제안") and "badge tone-" not in row("출처 있는 제안").replace("tone-slate", "")  # 배지는 그 제안 줄에만


# ---- 6. 대화 답의 사본 경로가 없으면 표시 ----

def test_unresolved_mirror_path_is_marked():
    from app.markdown_lite import render_markdown

    def resolve(path):
        return {"url": "/solutions/2", "label": "공조", "kind": "솔루션"} if path == "solutions/2/card.md" else {"url": None, "label": path, "kind": ""}

    html = str(render_markdown("근거 solutions/2/card.md 와 customers/99.md, solutions/9 그리고 `customers/98.md`", resolve))
    assert html.count('class="chip"') == 1
    assert html.count(f'<b class="no-src alone">{checks.SOURCE_UNVERIFIED}</b>') == 3
    assert "customers/99.md" in html and "solutions/9" in html and "customers/98.md" in html
    assert checks.SOURCE_UNVERIFIED not in str(render_markdown("customers/99.md"))  # 출처 조회가 없는 화면은 그대로


# ---- 7. 출처 칩이 열 수 없는 다른 팀 기록을 가리키면 어느 팀 자료인지 보인다 ----

def test_source_chip_names_other_team_record(user_client, db, settings):
    from app.models import Activity, Opportunity, Team, User
    from tests.conftest import make_user

    p, c, b, s1, s2, s3 = make_proposal_world(db, settings)
    ta, tb = Team(name="A팀"), Team(name="B팀")
    db.add_all([ta, tb])
    db.commit()
    kim = db.query(User).filter_by(username="kim").one()
    park = make_user(db, "park")
    kim.team_id, park.team_id = ta.id, tb.id
    db.commit()
    act = Activity(raw_text="B팀 미팅", title="B팀미팅", created_by_id=park.id)
    mine = Activity(raw_text="A팀 미팅", title="A팀미팅", created_by_id=kim.id)
    opp = Opportunity(name="B팀기회", customer_id=c.id, owner_user_id=park.id, created_by_id=park.id)
    db.add_all([act, mine, opp])
    db.commit()
    srcs = [f"activities/2026/{act.id}.md", f"activities/2026/{mine.id}.md", f"opportunities/{opp.id}.md", "activities/2026/99999.md"]
    p.directions = [{"title": "전력비 절감", "summary": "", "needs_check": [], "effects": [],
                     "solutions": [{"solution_id": s1.id, "name": s1.name, "role": ""}],
                     "rationale": [{"text": "근거", "sources": srcs}]}]
    p.status = "directions"
    db.commit()
    page = user_client.get(f"/proposals/{p.id}").text
    assert "B팀 활동 기록 · 볼 수 없음" in page and "B팀 영업기회 · 볼 수 없음" in page
    assert "B팀미팅" not in page  # 다른 팀 기록의 제목은 보이지 않는다
    assert f'href="/activities/{mine.id}"' in page and "A팀미팅" in page  # 내 팀 기록은 그대로 링크
    assert "activities/2026/99999.md" in page  # 정말 없는 기록은 경로 그대로


def test_chat_answer_marks_other_team_record(db, settings):
    from app import visibility
    from app.markdown_lite import render_markdown
    from app.models import Activity, Team, User
    from app.sources import SourceLookup
    from tests.conftest import make_user

    tb = Team(name="B팀")
    db.add(tb)
    db.commit()
    park, kim = make_user(db, "park"), make_user(db, "kim")
    park.team_id = tb.id
    db.commit()
    act = Activity(raw_text="B팀 미팅", title="B팀미팅", created_by_id=park.id)
    db.add(act)
    db.commit()
    db.expunge_all()  # 세션에 남은 기록은 거르기 전에 읽은 것이다
    db.info[visibility.VIEWER_KEY] = visibility.viewer_of(db.get(User, kim.id))
    try:
        html = str(render_markdown(f"근거 activities/2026/{act.id}.md", SourceLookup(db, ui=True)))
    finally:
        db.info.pop(visibility.VIEWER_KEY, None)
    assert '<span class="chip raw">B팀 활동 기록 · 볼 수 없음</span>' in html and checks.SOURCE_UNVERIFIED not in html


@pytest.mark.parametrize("name", ["proposal_directions", "proposal_outline", "proposal_chat"])
def test_proposal_prompts_require_paths_for_other_team_records(name):
    text = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
    assert "다른 팀 기록" in text and "그 경로를 꼭 적으세요" in text


@pytest.mark.parametrize("told", ["1억 2천만 원", "7천만 원", "1,234억 5천만 원", "3만 5천 원", "1.3억", "3,600만 원"])
def test_an_amount_the_source_does_not_have_is_caught_however_it_is_written(tmp_path, told):
    """읽는 대로 적은 금액은 작은 수 둘로 읽혀 검사를 지나갔다 ("1억 2천만 원" → 1과 2). 이제 금액 하나로 견준다."""
    src = _write(tmp_path, "s.md", "구축비 9.9억 원, 1단계 2곳")
    assert len(unverified_numbers([f"구축비 {told}"], tmp_path, [src])) == 1


@pytest.mark.parametrize("told, have", [("1억 2천만 원", "1.2억"), ("1.2억 원", "1억 2천만 원"), ("7천만 원", "7,000만 원"), ("1,234억 5천만 원", "1,234.5억 원"), ("3,500만 원", "3천 5백만 원"), ("3,500만 원", "3,500만 원"), ("1.2억", "1.2억")])
def test_the_same_amount_matches_in_either_shape(tmp_path, told, have):
    src = _write(tmp_path, "s.md", f"구축비는 {have}이에요.")
    assert unverified_numbers([f"구축비 {told}"], tmp_path, [src]) == []


def test_price_slides_ranges_and_reports_read_spoken_amounts(tmp_path):
    from app import deck_sources, reports
    from app.proposals import _numbers, price_spec_notes

    assert all(deck_sources.is_price({"kind": "bullets", "bullets": [f"구축비 {x}"]}) for x in ("1억 2천만 원", "7천만 원", "1,234억 5천만 원", "1.2억", "3,500만 원"))
    src = _write(tmp_path, "s.md", "43인치 견적 1억 2천만 원~1억 5천만 원\n55인치 견적 2억 1천만 원~2억 4천만 원")
    assert price_spec_notes({"kind": "bullets", "bullets": ["43인치 가격 1.2억~1.5억 원"]}, tmp_path, [src]) == []
    assert len(price_spec_notes({"kind": "bullets", "bullets": ["가격 1억 2천만 원~2억 4천만 원"]}, tmp_path, [src])) == 1  # 두 규격을 섞은 범위
    assert _numbers(["1억 2천만 원"]) == _numbers(["1.2억"]) == {"1.2"}
    assert reports._bad_numbers("수주 1억 2천만 원", ({1, 2}, set())) == ["1.2"]
