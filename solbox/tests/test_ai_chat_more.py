"""AI 대화 넓히기 Task 10: 고객 니즈·고객·사업 모델 대화. 니즈 상태 제안은 사람이 고르는 상태(`needs.STORED_STATUSES`)만,
대화가 있는 니즈는 "손대지 않은 니즈"가 아니어서 활동 기록에서 빠져도 남는다."""
import json
import re

import pytest
from sqlalchemy import select

from app import cowork, cowork_items, guards, needs, ontology
from app.ai.queue import process_next
from app.knowledge import KnowledgeMirror
from app.models import BM, AIMessage, AIThread, Activity, Customer, CustomerNeed, CustomerNeedChange, Opportunity, SolutionField
from tests.conftest import nloc


def _tok(client, url):
    m = re.search(r'name="_tok" value="([^"]+)"', client.get(url).text)
    return m.group(1) if m else ""


def _thread(db, code, obj, raw):
    t = AIThread(target_type=code, target_id=obj.id, title="t")
    db.add(t)
    db.flush()
    m = AIMessage(thread_id=t.id, role="assistant", content="a",
                  suggestions=cowork.clean_suggestions(raw, code, "", basis_rev=cowork.basis_rev(obj), current=obj))
    db.add(m)
    db.commit()
    return t, m


def _apply(client, t, m, sid=1):
    return client.post(f"/cowork/threads/{t.id}/messages/{m.id}/suggestions/{sid}/apply", follow_redirects=False)


def _apply_each(client, db, code, model, obj_id, raw):
    """제안마다 새 답으로 반영한다 (제안 하나씩 따로 확인)."""
    for one in raw:
        db.expire_all()
        t, m = _thread(db, code, db.get(model, obj_id), [one])
        assert "notice=cowork_applied" in nloc(_apply(client, t, m)), one


def _need_world(db):
    c = Customer(name="가나제지", industry="제지")
    energy = SolutionField(name="에너지", sort_order=90, active=True)
    db.add_all([c, energy])
    db.flush()
    a = Activity(kind="meeting", title="11월 통화", raw_text="원문", summary_md="전기요금이 부담이라 절감 방안을 찾고 있어요.")
    opp = Opportunity(name="가나 ESS", customer=c)
    db.add_all([a, opp])
    db.flush()
    n = CustomerNeed(activity_id=a.id, customer_name="가나제지", customer_id=c.id, content="전기요금 부담", field_id=energy.id,
                     memo="통화 때 다시 묻기")
    db.add(n)
    db.commit()
    return c, energy, a, opp, n


def test_need_targets_and_starters(db):
    for code in ("customer_need", "customer", "bm"):
        assert code in ontology.COWORK_TARGETS
        assert ontology.COWORK_CHAT_STARTERS[code][-1] == "지금까지 대화로 결론을 정리해 줘"
    assert ontology.COWORK_CHAT_STARTERS["customer_need"][:2] == ("어떤 솔루션으로 풀 수 있을까?", "영업기회로 만들 만한지 봐 줘")
    assert ontology.COWORK_CHAT_STARTERS["customer"][:2] == ("이 고객에 어떻게 접근할까?", "다음에 할 일을 정리해 줘")
    assert ontology.COWORK_CHAT_STARTERS["bm"][:2] == ("사업성을 점검해 줘", "빠진 고리는?")
    assert cowork.TARGETS["customer_need"].kinds == ("status", "memo", "field", cowork.WEB_KIND)
    assert cowork.TARGETS["customer"].kinds == ("memo", "industry", cowork.WEB_KIND)
    assert cowork.TARGETS["bm"].kinds == ("memo", "summary", "target_customers", "revenue_model", cowork.WEB_KIND)
    c, energy, a, opp, n = _need_world(db)
    t = cowork.TARGETS["customer_need"]
    assert cowork.get_target(db, "customer_need", n.id) is n and t.name(n) == "전기요금 부담" and t.detail_url(n) == f"/needs/{n.id}"
    assert cowork.basis_rev(n) == guards.kept_rev(n) != ""
    facts = dict(t.facts(n))
    assert facts[ontology.prop("customer_need", "customer")] == "가나제지" and facts[ontology.prop("customer_need", "status")] == "새 니즈"


def test_need_text_has_context(db):
    c, energy, a, opp, n = _need_world(db)
    text = cowork_items.need_text(db, n)
    for part in ("전기요금 부담", "가나제지", "에너지", "새 니즈", "통화 때 다시 묻기", "11월 통화", "절감 방안"):
        assert part in text, part
    n.opportunity_id = opp.id
    db.commit()
    text = cowork_items.need_text(db, n)
    assert "가나 ESS" in text and ontology.NEED_STATUSES["opportunity"] in text
    a.summary_md = "가" * 1000
    db.commit()
    assert "가" * 301 not in cowork_items.need_text(db, n)


def test_need_chat_context_and_status_suggestion(app, user_client, db, settings, fake_claude):
    c, energy, a, opp, n = _need_world(db)
    url = f"/ai/customer_need/{n.id}"
    page = user_client.get(url)
    assert page.status_code == 200 and "어떤 솔루션으로 풀 수 있을까?" in page.text and f'href="/needs/{n.id}"' in page.text
    sug = [{"kind": "status", "value": "opportunity", "evidence": "전기요금 부담"},
           {"kind": "status", "value": "reviewing", "evidence": "전기요금 부담"},
           {"kind": "status", "value": "doing", "evidence": "x"}]
    fake_claude.set(mode="stream", chunks=["검토해 볼 만해요.", "\n<<<SUGGEST\n", json.dumps(sug, ensure_ascii=False), "\nSUGGEST>>>"])
    r = user_client.post(f"/cowork/customer_need/{n.id}/threads", data={"message": "어떻게 풀까?", "_tok": _tok(user_client, url)},
                         follow_redirects=False)
    t = db.scalars(select(AIThread)).one()
    assert nloc(r) == f"{url}?thread={t.id}"
    process_next(app.state.session_factory, app.state.runner, settings)
    stdin = fake_claude.calls()[0]["stdin"]
    assert "전기요금 부담" in stdin and "가나제지" in stdin and "`reviewing`" in stdin and "`doing`" not in stdin
    m = db.scalars(select(AIMessage).where(AIMessage.role == "assistant")).one()
    assert [(s["kind"], s["value"], s["before"]) for s in m.suggestions] == [("status", "reviewing", "새 니즈")]
    assert cowork.suggestion_text(m.suggestions[0]) == "상태: 새 니즈 → 검토 중"
    from app import ai_inbox

    rows = [x for x in ai_inbox.pending(db) if x["source"] == "cowork"]
    assert rows[0]["url"] == f"{url}?thread={t.id}" and rows[0]["title"] == "전기요금 부담"  # 니즈는 title·name 이 없어 내용 첫 줄
    inbox = user_client.get("/ai/inbox")
    assert inbox.status_code == 200 and f'href="{url}?thread={t.id}">전기요금 부담</a>' in inbox.text
    assert "notice=cowork_applied" in nloc(_apply(user_client, t, m))
    db.expire_all()
    assert db.get(CustomerNeed, n.id).status == "reviewing"
    rows = db.scalars(select(CustomerNeedChange).where(CustomerNeedChange.need_id == n.id)).all()
    assert (rows[-1].field, rows[-1].old_value, rows[-1].new_value) == ("status", "new", "reviewing")


def test_need_status_same_as_now_and_bound(db):
    c, energy, a, opp, n = _need_world(db)
    assert cowork.clean_suggestions([{"kind": "status", "value": "new"}], "customer_need", "", current=n) == []
    other = SolutionField(name="물류", sort_order=91, active=True)
    db.add(other)
    db.commit()
    sugs = cowork.clean_suggestions([{"kind": "field", "value": "에너지"}, {"kind": "field", "value": "물류"}, {"kind": "memo", "value": "새 메모"}],
                                    "customer_need", "", current=n)
    assert [(s["kind"], s["value"], s.get("before")) for s in sugs] == [("field", "물류", "에너지"), ("memo", "새 메모", None)]
    n.opportunity_id = opp.id
    db.commit()
    assert cowork.clean_suggestions([{"kind": "status", "value": "hold"}], "customer_need", "", current=n) == []  # 묶인 동안 상태는 영업기회로
    with pytest.raises(cowork.SuggestionError):
        cowork.apply(db, n, {"kind": "status", "value": "hold"})
    with pytest.raises(cowork.SuggestionError):
        cowork.apply(db, n, {"kind": "status", "value": "opportunity"})


def test_need_memo_and_field_apply(user_client, db):
    c, energy, a, opp, n = _need_world(db)
    other = SolutionField(name="물류", sort_order=91, active=True)
    db.add(other)
    db.commit()
    _apply_each(user_client, db, "customer_need", CustomerNeed, n.id, [{"kind": "memo", "value": "견적 요청 예정"}, {"kind": "field", "value": "물류"}])
    db.expire_all()
    got = db.get(CustomerNeed, n.id)
    assert got.memo == "통화 때 다시 묻기\n견적 요청 예정" and got.field_id == other.id


def test_need_with_thread_survives_activity_edit(user_client, db):
    c = Customer(name="가나제지")
    db.add(c)
    db.commit()
    user_client.post("/activities", data={"raw_text": "원문", "ds_id": ["", ""], "ds_customer": ["가나제지", "가나제지"],
                                          "ds_content": ["전기요금", "초기 투자"]}, follow_redirects=False)
    a = db.query(Activity).one()
    n1, n2 = a.needs
    assert needs.is_untouched(n1)
    db.add(AIThread(target_type="customer_need", target_id=n1.id, title="풀이"))
    db.add(AIThread(target_type="solution", target_id=n2.id, title="다른 대상의 같은 번호"))
    db.commit()
    assert not needs.is_untouched(n1) and needs.is_untouched(n2)
    assert needs.is_untouched(CustomerNeed(content="x", status="new", memo=""))  # 세션 밖의 줄은 대화를 보지 않는다
    ids = (n1.id, n2.id)
    db.expire_all()
    a = db.get(Activity, a.id)
    assert user_client.post(f"/activities/{a.id}", data={"raw_text": "원문", "ds_id": [], "ds_customer": [], "ds_content": []},
                            follow_redirects=False).status_code == 303
    db.expire_all()
    kept = db.get(CustomerNeed, ids[0])
    assert kept is not None and kept.activity_id is None and kept.content == "전기요금"
    assert db.get(CustomerNeed, ids[1]) is None
    assert db.scalar(select(AIThread).where(AIThread.target_type == "customer_need")).target_id == ids[0]


def test_deleting_need_customer_bm_drops_threads(db):
    c, energy, a, opp, n = _need_world(db)
    bm = BM(name="공장 에너지 절감")
    db.add(bm)
    db.commit()
    for code, obj in (("customer_need", n), ("bm", bm)):
        db.add(AIThread(target_type=code, target_id=obj.id, title="t"))
    db.commit()
    db.delete(n)
    db.delete(bm)
    db.commit()
    assert db.scalars(select(AIThread)).all() == []
    lone = Customer(name="다라물류")
    db.add(lone)
    db.commit()
    db.add(AIThread(target_type="customer", target_id=lone.id, title="t"))
    db.commit()
    db.delete(lone)
    db.commit()
    assert db.scalars(select(AIThread)).all() == []


def test_customer_and_bm_suggestions_apply(user_client, db, settings):
    c = Customer(name="가나제지", industry="제지", memo="첫 메모")
    bm = BM(name="공장 에너지 절감", summary="옛 요약", target_customers="중소 제조", revenue_model="구독")
    db.add_all([c, bm])
    db.commit()
    mirror = KnowledgeMirror(settings.knowledge_dir)
    assert "가나제지" in cowork.build_context(db, mirror, c).record and "공장 에너지 절감" in cowork.build_context(db, mirror, bm).record
    assert cowork.clean_suggestions([{"kind": "industry", "value": "제지"}, {"kind": "memo", "value": "첫 메모"}], "customer", "", current=c) == []
    t, m = _thread(db, "customer", c, [{"kind": "industry", "value": "제지·포장"}, {"kind": "memo", "value": "12월 방문"}])
    assert [(s["kind"], s.get("before")) for s in m.suggestions] == [("industry", "제지"), ("memo", None)]
    assert cowork.suggestion_text(m.suggestions[0]) == "업종: 제지 → 제지·포장"
    assert "notice=cowork_applied" in nloc(_apply(user_client, t, m, 1))
    assert "notice=cowork_applied" in nloc(_apply(user_client, t, m, 2))  # 같은 답의 나머지 제안은 새 고침 표시를 받아 이어서 반영된다
    db.expire_all()
    got = db.get(Customer, c.id)
    assert got.industry == "제지·포장" and got.memo == "첫 메모\n12월 방문"
    assert "제지·포장" in (settings.knowledge_dir / ontology.rel_path("customer", id=c.id)).read_text(encoding="utf-8")

    raw = [{"kind": "summary", "value": "새 요약"}, {"kind": "target_customers", "value": "중견 제조"},
           {"kind": "revenue_model", "value": "구독"}, {"kind": "memo", "value": "수익성 재점검"}]
    t, m = _thread(db, "bm", db.get(BM, bm.id), raw)
    assert [(s["kind"], s.get("before")) for s in m.suggestions] == [("summary", "옛 요약"), ("target_customers", "중소 제조"), ("memo", None)]
    _apply_each(user_client, db, "bm", BM, bm.id, [x for x in raw if x["kind"] != "revenue_model"])  # 수익 구조는 지금 값과 같아 버려졌다
    db.expire_all()
    got = db.get(BM, bm.id)
    assert (got.summary, got.target_customers, got.revenue_model, got.memo) == ("새 요약", "중견 제조", "구독", "수익성 재점검")


def test_detail_pages_have_entry_card(user_client, db):
    c, energy, a, opp, n = _need_world(db)
    bm = BM(name="공장 에너지 절감")
    new_bm = BM(name="신규 사업 안", kind=ontology.BM_KIND_NEW)
    db.add_all([bm, new_bm])
    db.commit()
    for code, obj, path in (("customer_need", n, f"/needs/{n.id}"), ("customer", c, f"/customers/{c.id}"),
                            ("bm", bm, f"/bms/{bm.id}"), ("bm", new_bm, f"/bms/{new_bm.id}")):
        t = AIThread(target_type=code, target_id=obj.id, title=f"{code} 대화")
        db.add(t)
        db.commit()
        page = user_client.get(path)
        assert page.status_code == 200, path
        assert 'id="cowork"' in page.text and f'href="/ai/{code}/{obj.id}?thread={t.id}"' in page.text and f"{code} 대화" in page.text, path


def _sol_thread(db):
    from app.models import Solution

    sol = Solution(name="태양광 모니터링", summary="옛 소개", usage_direction="옛 방향", tags="태양광")
    db.add(sol)
    db.commit()
    raw = [{"kind": "summary", "value": "새 소개"}, {"kind": "tags", "value": "ESS"}, {"kind": "usage_direction", "value": "새 방향"}]
    return sol, *_thread(db, "solution", sol, raw)


def test_one_answer_several_suggestions_apply_in_turn(user_client, db):
    """한 답의 제안 여럿: 하나를 반영하면 같은 답의 반영 대기 제안에 새 고침 표시와 새 "지금 값"을 찍어 이어서 반영된다."""
    from app.models import Solution

    sol, t, m = _sol_thread(db)
    assert "notice=cowork_applied" in nloc(_apply(user_client, t, m, 1))
    db.expire_all()
    got = db.get(AIMessage, m.id).suggestions
    now = guards.kept_rev(db.get(Solution, sol.id))
    assert [(s["state"], s["basis_rev"]) for s in got[1:]] == [("pending", now), ("pending", now)]
    assert got[0]["basis_rev"] != now  # 반영한 제안은 그대로
    assert "notice=cowork_applied" in nloc(_apply(user_client, t, m, 2))
    db.expire_all()
    got = db.get(AIMessage, m.id).suggestions
    assert got[2]["before"] == "옛 방향" and got[2]["basis_rev"] == guards.kept_rev(db.get(Solution, sol.id))
    assert "notice=cowork_applied" in nloc(_apply(user_client, t, m, 3))
    db.expire_all()
    s = db.get(Solution, sol.id)
    assert (s.summary, s.usage_direction) == ("새 소개", "새 방향") and "ESS" in s.tags


def test_restamp_refreshes_before_of_same_kind(user_client, db):
    """같은 바꾸기 종류의 제안 둘: 하나를 반영해도 나머지는 반영 대기로 남고 "지금 값"이 새 값으로 바뀐다 (사람이 고른다)."""
    from app.models import Solution

    sol = Solution(name="태양광 모니터링", summary="옛 소개")
    db.add(sol)
    db.commit()
    t, m = _thread(db, "solution", sol, [{"kind": "summary", "value": "소개 하나"}, {"kind": "summary", "value": "소개 둘"}])
    assert "notice=cowork_applied" in nloc(_apply(user_client, t, m, 1))
    db.expire_all()
    got = db.get(AIMessage, m.id).suggestions
    assert (got[1]["state"], got[1]["before"]) == ("pending", "소개 하나")


def test_outside_edit_before_first_apply_still_stale(user_client, db):
    """AI 답과 첫 반영 사이에 다른 곳에서 기록을 고쳤으면 여전히 막고, 다른 제안에 새 표시를 찍지 않는다."""
    from datetime import datetime, timedelta

    from app.models import Solution

    sol, t, m = _sol_thread(db)
    old = [s["basis_rev"] for s in m.suggestions]
    s = db.get(Solution, sol.id)
    s.name, s.updated_at = "태양광 모니터링 2", datetime.now() + timedelta(seconds=5)
    db.commit()
    assert "notice=cowork_stale" in nloc(_apply(user_client, t, m, 1))
    assert "notice=cowork_stale" in nloc(_apply(user_client, t, m, 2))
    db.expire_all()
    assert [x["basis_rev"] for x in db.get(AIMessage, m.id).suggestions] == old
