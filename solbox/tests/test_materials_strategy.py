"""사업 방향에서 리서치 자료 쓰기: 만들 때 고르기, 옆 칸 카드, AI 대화가 읽고 출처를 다는 것."""
import pytest

from app import materials
from app.ai.queue import process_next
from app.models import AIThread, Initiative, Strategy
from tests.test_materials import OPEN, SHUT, material, survey

pytestmark = pytest.mark.usefixtures("worker_on")


def found(db, name, source=OPEN, text="요약"):
    return material(db, name, text, report=survey(db, [{"headline": name, "summary": text, "sources": [source]}]))


def ask(app, settings, client, url, text="근거를 정리해 줘"):
    client.post(url, data={"message": text})
    process_next(app.state.session_factory, app.state.runner, settings)


def test_pick_when_creating_and_card_on_detail(app, user_client, db):
    m = found(db, "공공 태양광 의무화", SHUT)
    page = user_client.get(f"/strategies/new?material_id={m.id}").text
    assert f'value="{m.id}" checked' in page and "본문 미확인" in page
    bad = user_client.post("/strategies", data={"title": "", "material_ids": [m.id]})
    assert bad.status_code == 400 and f'value="{m.id}" checked' in bad.text
    user_client.post("/strategies", data={"title": "공공 에너지", "material_ids": [m.id]})
    s = db.query(Strategy).one()
    page = user_client.get(f"/strategies/{s.id}").text
    assert materials.attached_ids(db, "strategy", s.id) == [m.id] and "참고한 리서치 자료" in page and "붙여 둠" in page
    user_client.post(f"/materials/strategy/{s.id}/remove", data={"material_id": m.id})
    assert materials.attached_ids(db, "strategy", s.id) == []
    assert m.name not in user_client.get(f"/strategies/{s.id}").text.split("자료 고르기")[0]  # 뺀 자료는 "맞는 자료"로 다시 권하지 않는다


def test_chat_reads_materials_and_cites_them(app, user_client, db, settings, fake_claude):
    m, far = found(db, "공공 태양광 의무화", SHUT, "지붕 의무 설치가 늘어난다"), found(db, "도서관 좌석 예약")
    s = Strategy(title="공공 태양광 확대")
    db.add(s)
    db.commit()
    fake_claude.set(mode="ok", result=f"의무 설치가 늘어요 ({materials.path_of(m.id)}). 없는 자료 ({materials.path_of(far.id)}).")
    ask(app, settings, user_client, f"/cowork/strategy/{s.id}/threads")
    prompt = fake_claude.calls()[0]["stdin"]
    assert "지붕 의무 설치가 늘어난다" in prompt and "본문 미확인" in prompt and "도서관 좌석" not in prompt and prompt.count("<<<MATERIAL\n") == 1
    page = user_client.get(f"/strategies/{s.id}").text
    assert f'href="/research/candidates/{m.id}"' in page and "AI 대화에 인용" in page
    assert [u.where for u in materials.uses(db, [m])[m.id]] == ["AI 대화"] and materials.uses(db, [far])[far.id] == []  # 주지 않은 자료의 인용은 세지 않는다


def test_other_targets_do_not_get_materials_by_themselves(app, user_client, db, settings, fake_claude):
    found(db, "공공 태양광 의무화")
    i = Initiative(title="공공 태양광 과제")
    db.add(i)
    db.commit()
    fake_claude.set(mode="ok", result="답")
    ask(app, settings, user_client, f"/cowork/initiative/{i.id}/threads")
    assert "공공 태양광 의무화" not in fake_claude.calls()[0]["stdin"] and db.query(AIThread).count() == 1
