"""본부 영업기회의 AI 업셀링 포인트에서 리서치 자료 쓰기: 근거 자료, 자료만으로 낸 포인트, 반영·버리기와 쓰인 곳."""
import json

import pytest
from sqlalchemy import select

from app import dept_opps, materials
from app.ai.queue import process_next
from app.models import DeptOpportunity, MaterialUse, Solution
from tests.conftest import make_user
from tests.test_materials import OPEN, SHUT, material, survey

pytestmark = pytest.mark.usefixtures("worker_on")


def opp(db, name="가상공장 변압기 교체 공사", **kw):
    d = DeptOpportunity(code=kw.pop("code", "GA-1"), name=name, status_bucket="open", active=True, **kw)
    db.add(d)
    db.commit()
    return d


def found(db, name="노후 변압기 교체 수요", source=OPEN, summary="오래된 변압기 교체가 늘었다"):
    return material(db, name, summary, report=survey(db, [{"headline": name, "summary": summary, "sources": [source]}]))


def answer(fake_claude, d, *suggestions):
    fake_claude.set(mode="ok", result=json.dumps({"items": [{"dept_opportunity_id": d.id, "suggestions": list(suggestions)}]}, ensure_ascii=False))


def run(app, settings, client, d, db):
    client.post(f"/dept-opportunities/{d.id}/ai")
    process_next(app.state.session_factory, app.state.runner, settings)
    db.expire_all()


def test_point_with_solution_and_material(app, user_client, db, settings, fake_claude):
    d, m = opp(db), found(db, source=SHUT)
    s = Solution(name="변압기 진단", stage="boxed")
    db.add(s)
    db.commit()
    answer(fake_claude, d, {"solution_id": s.id, "reason": "교체 전에 진단부터 권해요", "confidence": "high", "material_ids": [m.id, 999]})
    run(app, settings, user_client, d, db)
    prompt = fake_claude.calls()[0]["stdin"]
    assert f"번호: {m.id}" in prompt and prompt.count("<<<MATERIAL\n") == 1 and "본문 미확인" in prompt
    assert d.ai_suggestions == [{"solution_id": s.id, "reason": "교체 전에 진단부터 권해요", "confidence": "high", "material_ids": [m.id]}]
    page = user_client.get(f"/dept-opportunities/{d.id}").text
    assert "함께 제안할 것" in page and f'href="/research/candidates/{m.id}"' in page and "본문 미확인" in page and "출처 없음" not in page
    assert [(u.by, u.where) for u in materials.uses(db, [m])[m.id]] == [("ai", "함께 제안할 것")]
    assert db.scalars(select(MaterialUse)).one().cited_places == [dept_opps.CITED_PLACE]  # 저장 값은 그대로, 화면의 말만 다르다 (2027-01-01)
    user_client.post(f"/dept-opportunities/{d.id}/suggestions/{s.id}/apply")
    db.expire_all()
    assert d.candidates[0].reason == f"교체 전에 진단부터 권해요 {materials.MARK}"  # 근거를 확인하지 않은 말은 표시째 옮긴다
    assert [c.solution_id for c in d.candidates] == [s.id] and materials.attached_ids(db, "dept_opportunity", d.id) == [m.id]
    assert [u.by for u in materials.uses(db, [m])[m.id]] == ["user"]


def test_point_from_material_alone(app, user_client, db, settings, fake_claude):
    """맞는 솔루션이 하나도 없어도 자료만으로 포인트가 되고, 반영하면 근거 자료와 권할 말이 남는다."""
    d, m = opp(db), found(db)
    answer(fake_claude, d, {"solution_id": None, "reason": "교체 시기를 앞당기자고 권해요", "confidence": "mid", "material_ids": [m.id]}, {"solution_id": None, "reason": "근거 없음"})
    run(app, settings, user_client, d, db)
    assert d.ai_suggestions == [{"solution_id": None, "reason": "교체 시기를 앞당기자고 권해요", "confidence": "mid", "material_ids": [m.id]}]
    assert dept_opps.live_draft_count(d, dept_opps.usable_solution_ids(db)) == 1
    assert [x.id for x in db.query(DeptOpportunity).filter(dept_opps.live_draft_exists())] == [d.id]
    page = user_client.get(f"/dept-opportunities/{d.id}").text
    assert "아직 맞는 솔루션 없음" in page and f"/dept-opportunities/{d.id}/points/{m.id}/apply" in page
    assert "AI 추천 1" in user_client.get("/dept-opportunities/list").text
    user_client.post(f"/dept-opportunities/{d.id}/points/{m.id}/apply")
    db.expire_all()
    assert d.ai_suggestions == [] and d.candidates == [] and materials.view(db, "dept_opportunity", d.id)[0].note == "교체 시기를 앞당기자고 권해요"
    assert "교체 시기를 앞당기자고 권해요" in user_client.get(f"/dept-opportunities/{d.id}").text


def test_discarding_a_material_point(app, user_client, db, settings, fake_claude):
    d, m = opp(db), found(db)
    d.ai_suggestions = [{"solution_id": None, "reason": "권할 말", "confidence": "low", "material_ids": [m.id]}]
    db.commit()
    url = f"/dept-opportunities/{d.id}/points/{m.id}/discard"
    assert "버리기" in user_client.get(url).text
    user_client.post(url)
    db.expire_all()
    assert d.ai_suggestions == [] and materials.uses(db, [m])[m.id] == []
    r = user_client.post(f"/dept-opportunities/{d.id}/points/{m.id}/apply", follow_redirects=False)
    assert "dept_suggestion_gone" in r.headers["location"]


def test_shelved_material_points_are_hidden(app, user_client, db):
    d, m = opp(db), found(db)
    d.ai_suggestions = [{"solution_id": None, "reason": "권할 말", "confidence": "low", "material_ids": [m.id]}]
    m.candidate_shelved_at = m.candidate_since
    db.commit()
    assert dept_opps.shown_suggestions(db, d) == [] and dept_opps.live_draft_count(d, dept_opps.usable_solution_ids(db)) == 0
    assert db.query(DeptOpportunity).filter(dept_opps.live_draft_exists()).all() == []


def test_point_without_material_says_no_source(app, user_client, db):
    s = Solution(name="가상 솔루션", stage="boxed")
    db.add(s)
    db.commit()
    d = opp(db, ai_suggestions=[{"solution_id": s.id, "reason": "이유", "confidence": "low"}])
    assert '<b class="no-src">출처 없음</b>' in user_client.get(f"/dept-opportunities/{d.id}").text


def test_batch_sends_few_materials(app, db):
    rows = [opp(db, f"가상{n} 변압기 교체", code=f"GA-{n}") for n in range(12)]
    for n in range(30):
        found(db, f"노후 변압기 교체 수요 {n}번째")
    assert len(dept_opps.point_materials(db, rows)) <= dept_opps.POINT_MATERIALS_BATCH and len(dept_opps.point_materials(db, rows[:1])) == dept_opps.POINT_MATERIALS


def test_card_on_the_side_attaches(app, user_client, db):
    d, m = opp(db), found(db)
    page = user_client.get(f"/dept-opportunities/{d.id}").text
    assert "맞는 자료" in page and m.name in page
    user_client.post(f"/materials/dept_opportunity/{d.id}/add", data={"material_ids": [m.id]})
    assert "붙여 둠" in user_client.get(f"/dept-opportunities/{d.id}").text
    assert make_user(db, "park")
