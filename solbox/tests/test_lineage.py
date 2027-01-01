"""수주의 출발점과 조합 (2027-01-01, app/lineage.py·pipeline_stats.wins/combos): 저장된 연결만 따라간다, 볼 수 있는 기록만 쓴다,
조합은 영업기회에서 검토한 솔루션 기준이라고 밝힌다, 수주 금액이 계약과 다르면 알린다, 기록이 많아도 질의 수가 같다."""
import re
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from app import lineage, pipeline_stats as ps
from app.models import Activity, Contract, Customer, CustomerNeed, MaterialUse, Opportunity, OpportunityStageChange, Proposal, Solution, User
from tests.conftest import make_user
from tests.test_ai_chat_list import _count
from tests.test_team_visibility import _login, _team

NOW = datetime.now()
EOK = 100_000_000


def _win(db, name, customer, solutions=(), days_ago=3, **kw):
    o = Opportunity(name=name, customer_id=customer.id, stage=kw.pop("stage", "won"), **kw)
    db.add(o)
    db.flush()
    o.stage_changes.clear()  # 만들 때 저절로 남는 줄 대신 시험의 이력을 쓴다
    db.flush()
    o.stage_changes = [OpportunityStageChange(from_stage="", to_stage="discovery", changed_at=NOW - timedelta(days=40)),
                       OpportunityStageChange(from_stage="discovery", to_stage="won", changed_at=NOW - timedelta(days=days_ago))]
    o.solutions = list(solutions)
    db.commit()
    return o


@pytest.fixture
def w(app, db):
    w = SimpleNamespace(a=Customer(name="가상병원"), b=Customer(name="가상물류"))
    w.cool, w.light, w.guard = (Solution(name=n, stage="boxed") for n in ("냉방 최적화", "조명 제어", "출입 관리"))
    w.paper = Solution(name="냉방 시장 조사", stage="intake", candidate_since=NOW)
    db.add_all([w.a, w.b, w.cool, w.light, w.guard, w.paper])
    db.commit()
    w.o = _win(db, "병동 냉방", w.a, [w.cool, w.light, w.paper], won_amount=3 * EOK)
    first, later = Activity(raw_text="r", title="첫 미팅", date=date(2026, 9, 1)), Activity(raw_text="r", title="다음 미팅", date=date(2026, 10, 1))
    db.add_all([first, later])
    db.flush()
    first.needs = [CustomerNeed(customer_id=w.a.id, content="병동이 더워요", opportunity_id=w.o.id)]
    later.opportunities = [w.o]
    w.p = Proposal(title="병동 제안", customer_id=w.a.id, opportunity_id=w.o.id)
    db.add(w.p)
    db.commit()
    w.first, w.later = first, later
    return w


def section(html: str, id_: str) -> str:
    found = re.search(rf'<(section|p|ul)[^>]*id="{id_}".*?</\1>', html, re.S)
    return found.group(0) if found else ""


# ---- 출발점 ----

def test_origin_follows_only_saved_links(user_client, db, w):
    other = Activity(raw_text="r", title="같은 고객의 다른 미팅", date=date(2026, 8, 1))
    db.add(other)
    db.flush()
    other.customers = [w.a]  # 고객만 같고 이 영업기회와 이어지지 않았다: 출발점으로 짐작하지 않는다
    db.commit()
    html = section(user_client.get(f"/opportunities/{w.o.id}").text, "origin")
    assert html.index("첫 미팅") and "그 뒤 활동 1건" in html and "같은 고객의 다른 미팅" not in html
    assert all(x in html for x in ("병동이 더워요", "냉방 시장 조사", "냉방 최적화", "조명 제어", "병동 제안"))
    assert "검토한 솔루션" in html and "서로 이어 둔 기록만" in html and "<script" not in html
    assert re.search(r"쓴 리서치 자료</dt><dd><a href=\"/research/candidates/\d+\">냉방 시장 조사", html)  # 솔루션 줄에는 넣지 않는다


def test_origin_only_for_won_and_says_when_unknown(user_client, db, w):
    lone = _win(db, "이어진 것 없음", w.b)
    html = section(user_client.get(f"/opportunities/{lone.id}").text, "origin")
    assert "알 수 없어요" in html and f"/activities/new?customer_id={w.b.id}&amp;opportunity_id={lone.id}" in html
    w.o.stage = "proposing"
    db.commit()
    assert 'id="origin"' not in user_client.get(f"/opportunities/{w.o.id}").text


def test_material_page_says_whether_it_led_to_a_win(user_client, db, w):
    assert "수주로 이어진 건 1건" in section(user_client.get(f"/research/candidates/{w.paper.id}").text, "material-wins")
    cited = Solution(name="근거로 든 조사", stage="intake", candidate_since=NOW)
    unused = Solution(name="쓰지 않은 조사", stage="intake", candidate_since=NOW)
    db.add_all([cited, unused])
    db.flush()
    use = MaterialUse(solution_id=cited.id, target_type="proposal", target_id=w.p.id, cited_at=NOW)
    db.add(use)
    db.commit()
    user = db.query(User).filter_by(username="kim").one()
    assert lineage.material_wins(db, user, cited.id) == [w.o] and lineage.material_wins(db, user, unused.id) == []
    assert cited in lineage.origins(db, user, [w.o])[w.o.id].materials
    use.cited_at, use.excluded_at = None, NOW  # 뺀 자료는 쓴 것이 아니다
    db.commit()
    assert lineage.material_wins(db, user, cited.id) == []


# ---- 조합 ----

def test_combos_count_solutions_reviewed_together(user_client, db, w):
    _win(db, "물류 냉방", w.b, [w.cool, w.light, w.guard], amount=EOK)
    _win(db, "하나만", w.b, [w.cool])
    _win(db, "없음", w.b)
    _win(db, "오래전 수주", w.b, [w.cool, w.guard], days_ago=200)
    lost = _win(db, "다시 연 건", w.b, [w.cool, w.light], stage="negotiating")
    html = section(user_client.get("/opportunities/analysis").text, "combos")
    first = html[html.index("<li>"):html.index("</li>")]
    assert "냉방 최적화" in first and "조명 제어" in first and "수주 2건" in first and "4억" in first
    assert html.count("<li>") == 3 and "리서치" not in html and "냉방 시장 조사" not in html and lost.name not in html
    assert ">검토 기준</span>" in html and "함께 검토한 솔루션으로" in html and "솔루션이 하나인 1건, 고르지 않은 1건" in html
    origins = section(user_client.get("/opportunities/analysis").text, "win-origins")
    assert "첫 미팅" in origins and "조사 " in origins and "오래전 수주" not in origins


def test_analysis_without_wins_draws_nothing(user_client, db, w):
    db.delete(w.p)
    w.o.stage = "lost"
    db.commit()
    html = user_client.get("/opportunities/analysis").text
    assert 'id="combos"' not in html and 'id="win-origins"' not in html


def test_ai_reading_gets_the_same_numbers_as_before(db, w):
    assert set(ps.compute(db, "90d", None, date.today())) == {"period", "period_label", "range", "tiles", "stages", "excluded", "months", "reasons", "teams", "numbers_hash"}


# ---- 계약 금액 ----

def _contract(db, w, amount=32 * EOK // 10, opps=None, **kw):
    c = Contract(name="냉방 계약", customer_id=kw.pop("customer_id", w.a.id), status=kw.pop("status", "signed"), amount=amount, **kw)
    db.add(c)
    db.flush()
    c.opportunities = [w.o] if opps is None else opps
    db.commit()
    return c


def test_tells_when_the_contract_amount_differs(user_client, db, w):
    w.o.won_approved_on = date(2026, 12, 1)  # 결재일이 비었으면 그것이 먼저다 (`next_step.win_tasks` 의 차례)
    c = _contract(db, w)
    html = section(user_client.get(f"/opportunities/{w.o.id}").text, "amount-note")
    assert "수주 금액 3억 원, 계약 금액 3억 2천만 원으로 서로 달라요" in html and f"/contracts/{c.id}" in html
    strip = section(user_client.get(f"/opportunities/{w.o.id}").text, "next-step")
    assert "수주 금액과 계약 금액이 달라요" in strip and "금액 고치기" in strip
    assert "병동 냉방" in section(user_client.get("/opportunities/analysis").text, "win-gaps")
    w.o.won_amount = None
    db.commit()
    assert "수주 금액이 비어 있어요" in section(user_client.get(f"/opportunities/{w.o.id}").text, "amount-note")
    assert w.o.won_amount is None and c.amount == 32 * EOK // 10  # 알리기만 하고 고치지 않는다


def test_close_amounts_are_written_in_won(db, w):
    _contract(db, w, amount=3 * EOK + 1000)
    assert "300,001,000원" in lineage.amount_notes(db, None, [w.o])[w.o.id].text


@pytest.mark.parametrize("kw", [
    {"amount": 3 * EOK}, {"amount": 33 * EOK // 10, "vat_included": True}, {"amount": 33 * EOK // 10},  # 같은 금액, 부가세만큼만 다른 금액
    {"unit_price": True}, {"amount": None}, {"currency": "USD"}, {"status": "reviewing"}, {"status": "ended"}, {"customer_id": None},  # 견줄 수 없는 계약
])
def test_says_nothing_when_amounts_match_or_cannot_be_compared(db, w, kw):
    _contract(db, w, **kw)
    assert lineage.amount_notes(db, None, [w.o]) == {}


def test_says_nothing_for_shared_or_changed_and_adds_up_several_contracts(db, w):
    c = _contract(db, w, opps=[w.o, _win(db, "같은 계약", w.a, won_amount=EOK)])  # 여러 건이 함께 쓰는 기본 계약
    assert lineage.amount_notes(db, None, [w.o]) == {}
    c.opportunities = [w.o]
    db.commit()
    assert w.o.id in lineage.amount_notes(db, None, [w.o])
    child = Contract(name="변경 계약", customer_id=w.a.id, status="signed", amount=EOK, parent_id=c.id)
    db.add(child)
    db.commit()
    assert lineage.amount_notes(db, None, [w.o]) == {}
    child.parent_id = None
    child.opportunities = [w.o]
    db.commit()
    note = lineage.amount_notes(db, None, [w.o])[w.o.id]  # 계약이 둘이면 합계와 견준다
    assert note.sure and note.contracts == (c, child) and "계약 2건의 합계 4억 2천만 원" in note.text


# ---- 팀 보기 범위 ----

def test_only_records_the_person_can_see(app, db, w):
    kim, park = make_user(db, "kim"), make_user(db, "park")
    kim.team_id, park.team_id = _team(db, "A팀").id, _team(db, "B팀").id
    db.flush()
    w.o.owner_user_id = kim.id
    for x in (w.first, w.p):
        x.team_id, x.created_by_id = park.team_id, park.id
    theirs = _win(db, "B팀 수주", w.b, [w.cool, w.guard, w.paper], owner_user_id=park.id, created_by_id=park.id)
    c = _contract(db, w, team_id=park.team_id, created_by_id=park.id)
    got = lineage.origins(db, kim, [w.o])[w.o.id]
    assert [a.title for a in got.activities] == ["다음 미팅"] and got.proposals == [] and lineage.amount_notes(db, kim, [w.o]) == {}
    assert lineage.material_wins(db, kim, w.paper.id) == [w.o] and lineage.material_wins(db, park, w.paper.id) == [theirs]
    assert ps.wins(db, kim, "90d", kim.team_id, date.today()) == [w.o] and lineage.amount_notes(db, park, [w.o])[w.o.id].contract is c
    html = _login(app, "kim").get(f"/opportunities/{w.o.id}").text
    assert "첫 미팅" not in html and "병동 제안" not in html and 'id="amount-note"' not in html
    page = _login(app, "kim").get("/opportunities/analysis").text
    assert "병동 냉방" in page and "B팀 수주" not in page and "출입 관리" not in page and 'id="win-gaps"' not in page
    assert "B팀 수주" not in _login(app, "kim").get(f"/research/candidates/{w.paper.id}").text


# ---- 기록이 많아도 ----

def test_query_count_does_not_grow(app, db, w):
    def measure():
        won = ps.wins(db, None, "90d", None, date.today())
        return [_count(app, lambda: ps.wins(db, None, "90d", None, date.today())), _count(app, lambda: ps.combos(db, won)),
                _count(app, lambda: lineage.origins(db, None, won)), _count(app, lambda: lineage.amount_notes(db, None, won)),
                _count(app, lambda: lineage.material_wins(db, None, w.paper.id))]

    few = measure()
    for i in range(300):
        o = Opportunity(name=f"많은 수주 {i}", customer_id=w.b.id, stage="won", won_amount=EOK)
        a, p = Activity(raw_text="r", title=f"미팅 {i}"), Proposal(title=f"제안 {i}", customer_id=w.b.id, opportunity=o)
        o.solutions, a.opportunities, p.solutions = [w.cool, w.light, w.guard], [o], [w.paper]
        db.add_all([o, a, p])
    db.commit()
    assert measure() == few
    assert len(ps.wins(db, None, "90d", None, date.today())) == 301 and len(lineage.material_wins(db, None, w.paper.id)) == 301
