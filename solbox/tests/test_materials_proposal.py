"""제안에서 리서치 자료 쓰기: 고르는 칸, AI 재료, 출처 칩과 쓰인 곳, 그리고 본문을 확인하지 않은 자료가 고객에게 사실로 가지 않는 것."""
import json
from dataclasses import replace

import pytest
from pptx import Presentation

from app import checks, materials
from app.ai.proposal_tasks import directions_prompt
from app.knowledge import KnowledgeMirror
from app.models import Proposal
from app.proposals import internal_deck_path
from tests.conftest import make_proposal_world, outlined_proposal, refining_proposal, sample_outline
from tests.test_materials import OPEN, SHUT, material, survey
from tests.test_proposal_directions import _run, _set

pytestmark = pytest.mark.usefixtures("worker_on")

SECRET = "전력 요금이 31.7퍼센트 오른다"  # 확인하지 않은 자료의 주장


@pytest.fixture
def world(db, settings):
    """본문을 확인한 자료 하나와 확인하지 않은 자료 하나 (지식 사본까지)."""
    def add(name, source, text):
        m = material(db, name, text, report=survey(db, [{"headline": name, "summary": text, "sources": [source]}]))
        KnowledgeMirror(settings.knowledge_dir).sync(m)
        return m

    return add("에너지 절감 의무 확대", OPEN, "공공건물 의무 대상이 넓어진다"), add("에너지 요금 전망", SHUT, SECRET)


def two_directions(s1, s2, **sources):
    return {"directions": [
        {"title": "첫 방향", "summary": "", "solutions": [{"solution_id": s1.id}], "rationale": [{"text": t, "sources": [p]} for t, p in sources.items()]},
        {"title": "둘째 방향", "summary": "", "solutions": [{"solution_id": s2.id}], "rationale": [{"text": "근거", "sources": [f"solutions/{s2.id}/card.md"]}]}]}


# ---- 고르기 ----

def test_picker_on_new_and_edit_forms(app, user_client, db, settings, world):
    good, shut = world
    p, c, *_ = make_proposal_world(db, settings)
    page = user_client.get(f"/proposals/new?material_id={shut.id}").text
    assert "참고할 리서치 자료" in page and f'name="material_ids" value="{shut.id}" checked' in page and "본문 미확인" in page and "12/28 조사" in page
    r = user_client.post("/proposals", data={"customer_id": c.id, "material_ids": [good.id, "없는값", 999]}, follow_redirects=False)
    made = db.query(Proposal).order_by(Proposal.id.desc()).first()
    assert r.status_code == 303 and materials.attached_ids(db, "proposal", made.id) == [good.id]
    url = f"/proposals/{made.id}/target"
    user_client.post(url, data={"request_memo": "메모"})  # 고르는 칸이 없는 폼은 붙인 자료를 건드리지 않는다
    assert materials.attached_ids(db, "proposal", made.id) == [good.id]
    user_client.post(url, data={"materials_shown": "1", "material_ids": [shut.id]})
    db.expire_all()
    assert materials.attached_ids(db, "proposal", made.id) == [shut.id]
    assert good.id not in {i.id for i in materials.for_ai(db, "proposal", made.id, "에너지 절감")}  # 뺀 자료는 저절로 다시 고르지 않는다


def test_group_proposal_keeps_picked_materials(app, user_client, db, world):
    user_client.post("/proposals", data={"target_kind": "group", "group_name": "가상 그룹", "material_ids": [world[0].id]})
    assert materials.attached_ids(db, "proposal", db.query(Proposal).one().id) == [world[0].id]


# ---- 방향 ----

def test_directions_read_materials_and_link_back(app, user_client, db, settings, fake_claude, world):
    good, shut = world
    p, c, b, s1, s2, s3 = make_proposal_world(db, settings)
    materials.attach(db, "proposal", p.id, [good.id], None)
    db.commit()
    prompt = directions_prompt(db, p)
    assert materials.path_of(good.id) in prompt and "본문 미확인" in prompt and prompt.count("<<<MATERIAL\n") == 1
    _set(fake_claude, two_directions(s1, s2, **{"의무가 넓어져요": materials.path_of(good.id), "요금이 올라요": materials.path_of(shut.id)}))
    user_client.post(f"/proposals/{p.id}/directions")
    _run(app, settings)
    db.expire_all()
    note = checks.material_unverified(shut.name, True)
    assert note in p.directions[0]["needs_check"] and not any(good.name in n for n in p.directions[0]["needs_check"])
    page = user_client.get(f"/proposals/{p.id}").text
    assert f'href="/research/candidates/{good.id}"' in page and "에너지 절감 의무 확대 · 12/28 조사" in page
    assert "참고한 리서치 자료" in page and "방향 1에 인용" in page
    assert [(u.by, u.where) for u in materials.uses(db, [good])[good.id]] == [("ai", "방향 1")]


# ---- 확인하지 않은 자료는 고객에게 사실로 가지 않는다 ----

def test_unverified_material_never_reaches_the_outline_prompt(app, user_client, db, settings, fake_claude, world):
    good, shut = world
    p = refining_proposal(db, settings)
    p.directions = [{**p.directions[0], "rationale": [{"text": SECRET, "sources": [materials.path_of(shut.id)]}, {"text": "의무 확대", "sources": [materials.path_of(good.id)]}],
                     "needs_check": [checks.material_unverified(shut.name, True)]}, p.directions[1]]
    materials.attach(db, "proposal", p.id, [good.id, shut.id], None)
    db.commit()
    fake_claude.set(mode="ok", result=[json.dumps({"skills": []}), json.dumps(sample_outline(8), ensure_ascii=False), json.dumps(sample_outline(8), ensure_ascii=False)])
    user_client.post(f"/proposals/{p.id}/outline")
    _run(app, replace(settings, proposal_skills=True, proposal_review=True))
    calls = [c["stdin"] for c in fake_claude.calls()]
    assert len(calls) == 3 and all("31.7" not in text for text in calls)  # 지침 고르기, 구성안, 검토
    assert "공공건물 의무 대상" in calls[1] and f"근거로 쓰지 마세요: `{materials.path_of(shut.id)}`" in calls[1]
    db.expire_all()
    assert p.directions[0]["rationale"][0]["text"] == SECRET  # 저장된 방향은 그대로 (화면이 본문 미확인으로 보인다)


def deck_text(path):
    out = []
    for slide in Presentation(path).slides:
        for shape in slide.shapes:
            out.append(shape.text_frame.text if shape.has_text_frame else "")
    return "\n".join(out)


def test_slides_on_unverified_material_stay_out_of_the_customer_deck_until_checked(app, user_client, db, settings, fake_claude, world):
    """AI 가 그래도 인용하면: 그 장에 확인할 점이 붙고 고객용 파일·내보내기에서 빠진다. 사람이 확인함을 눌러야 들어간다."""
    good, shut = world
    p = refining_proposal(db, settings)
    outline = sample_outline(8)
    outline["slides"][0]["cover_facts"] = [{"value": "31.7%", "label": "요금 인상"}]
    outline["slides"][1]["sources"] = [materials.path_of(good.id)]
    outline["slides"][2] = {"kind": "bullets", "title": "요금 전망", "key_message": "", "bullets": [f"전망: {SECRET}"], "sources": [materials.path_of(shut.id)]}
    fake_claude.set(mode="ok", result=json.dumps(outline, ensure_ascii=False))
    user_client.post(f"/proposals/{p.id}/outline")
    _run(app, settings)
    db.expire_all()
    index = next(i for i, s in enumerate(p.outline["slides"]) if s["title"] == "요금 전망")
    note = checks.material_unverified(shut.name, True)
    assert note in p.outline["slides"][index]["needs_check"] and materials.withheld(p.outline) == [index]
    assert f"구성안 {index + 1}장" in materials.uses(db, [shut])[shut.id][0].where

    def build():
        user_client.post(f"/proposals/{p.id}/deck")
        db.expire_all()
        path = settings.decks_dir / str(p.id) / p.deck_name
        return deck_text(path), deck_text(internal_deck_path(path))

    customer, internal = build()
    assert "31.7" not in customer and "31.7" in internal
    page = user_client.get(f"/proposals/{p.id}/outline").text
    assert "1장은 고객용 파일에 넣지 않아요" in page
    export = user_client.get(f"/proposals/{p.id}/outline/export")
    assert export.status_code == 200 and "31.7" not in export.text
    n = p.outline["slides"][index]["needs_check"].index(note)
    user_client.post(f"/proposals/{p.id}/outline/slides/{index}/check", data={"item": str(n), "text": note, "done": "1"})
    customer, _ = build()
    assert "31.7" in customer and "넣지 않아요" not in user_client.get(f"/proposals/{p.id}/outline").text


def test_editing_a_slide_cannot_drop_the_note(app, user_client, db, settings, world):
    p = outlined_proposal(db, settings)
    path = materials.path_of(world[1].id)
    user_client.post(f"/proposals/{p.id}/outline/slides/1", data={"kind": "bullets", "title": "제목", "bullets": "가: 나", "sources": path, "needs_check": ""})
    db.expire_all()
    assert materials.withheld(p.outline) == [1]
    user_client.post(f"/proposals/{p.id}/outline/slides/1", data={"kind": "bullets", "title": "제목", "bullets": "가: 나", "sources": "", "needs_check": checks.material_unverified(world[1].name, True)})
    db.expire_all()
    assert materials.withheld(p.outline) == []  # 그 출처를 빼면 표시도 사라진다


def test_customer_outline_drops_summary_lines_with_withheld_numbers():
    note = checks.material_unverified("가상", True)
    outline = {"slides": [
        {"kind": "cover", "title": "표지", "cover_facts": [{"value": "9.9%", "label": "인상"}, {"value": "2곳", "label": "청사"}]},
        {"kind": "bullets", "bullets": ["효과: 9.9% 인상", "과제: 2곳"], "sources": []},
        {"kind": "bullets", "bullets": ["전망: 9.9% 인상"], "sources": ["x"], "needs_check": [note]},
        {"kind": "bullets", "bullets": ["대상: 2곳"], "sources": ["y"]}]}
    out = materials.customer_outline(outline)
    assert "9.9" not in json.dumps(out) and len(out["slides"]) == 3 and [f["value"] for f in out["slides"][0]["cover_facts"]] == ["2곳"]
    outline["slides"][2]["checked"] = [note]
    assert materials.customer_outline(outline) is outline
