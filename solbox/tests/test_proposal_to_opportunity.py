"""제안의 솔루션을 영업기회에 잇기 (2027-01-01): 방향을 고르면 그 솔루션이 이어진 영업기회의 검토 솔루션에 더해지고,
지난 실패의 사유·함께 수주된 조합·수주의 출발점이 그 연결을 읽는다."""
import re
from datetime import datetime

import pytest

from app import matching, past_results, pipeline_stats as ps
from app.models import (BidNotice, Customer, CustomerNeed, DeptOpportunity, LinkChange, Opportunity, Proposal, Solution, SolutionField)
from tests.conftest import make_user
from tests.test_lineage import NOW, _win, section
from tests.test_proposal_directions import _with_directions
from tests.test_team_visibility import _login, _team


def _opp(db, p, **kw):
    o = Opportunity(name="가상 절감 건", customer_id=p.customer_id, stage=kw.pop("stage", "proposing"), **kw)
    db.add(o)
    db.flush()
    p.opportunity_id = o.id
    db.commit()
    return o


def _pick(client, p, index=0):
    return client.post(f"/proposals/{p.id}/select", data={"index": str(index)}, follow_redirects=False)


# ---- 방향 고르기 → 영업기회 ----

def test_choosing_a_direction_adds_its_solutions_and_says_so(user_client, db, settings):
    p, s1, s2 = _with_directions(db, settings)
    own = Solution(name="원래 검토하던 것", stage="boxed")
    db.add(own)
    o = _opp(db, p)
    o.solutions = [own, s2]
    db.commit()
    before = o.updated_at
    r = _pick(user_client, p)
    assert "notice=direction_linked.1" in r.headers["location"]
    db.expire_all()
    assert {s.id for s in o.solutions} == {own.id, s1.id, s2.id} and o.updated_at > before
    assert db.query(LinkChange).filter_by(relation="R28", a_id=o.id, b_id=s1.id, action="added").count() == 1
    page = user_client.get(r.headers["location"]).text
    assert "솔루션 1개를 이어진 영업기회의 검토 솔루션에 더했어요" in page
    line = section(page, "opp-solutions")
    assert f"/opportunities/{o.id}" in line and s1.name in line and s2.name in line and "원래 검토하던 것" not in line
    # 다시 고르거나 방향을 바꿔도 두 번 넣지 않고 빼지도 않는다
    assert "notice=direction_selected" in _pick(user_client, p).headers["location"]
    assert "notice=direction_selected" in _pick(user_client, p, 1).headers["location"]
    db.expire_all()
    assert {s.id for s in o.solutions} == {own.id, s1.id, s2.id}


@pytest.mark.parametrize("stage", ["won", "lost"])
def test_a_closed_opportunity_is_not_changed(user_client, db, settings, stage):
    p, s1, s2 = _with_directions(db, settings)
    o = _opp(db, p, stage=stage, close_reason="price")
    r = _pick(user_client, p)
    db.expire_all()
    assert "direction_selected" in r.headers["location"] and o.solutions == [] and p.selected_index == 0
    line = section(user_client.get(f"/proposals/{p.id}").text, "opp-solutions")
    assert "기록은 바꾸지 않았어요" in line and s1.name in line


def test_an_opportunity_the_person_cannot_see_is_left_alone_and_not_mentioned(app, db, settings):
    p, s1, s2 = _with_directions(db, settings)
    kim, park = make_user(db, "kim"), make_user(db, "park")
    kim.team_id, park.team_id = _team(db, "A팀").id, _team(db, "B팀").id
    p.team_id = kim.team_id
    db.commit()
    o = _opp(db, p, owner_user_id=park.id)
    c = _login(app, "kim")
    r = _pick(c, p)
    db.expire_all()
    assert r.headers["location"].split("&")[0].endswith("notice=direction_selected") and o.solutions == []
    page = c.get(f"/proposals/{p.id}").text
    assert 'id="opp-solutions"' not in page and o.name not in page


def test_materials_and_group_proposals_are_not_linked(user_client, db, settings):
    p, s1, s2 = _with_directions(db, settings)
    o = _opp(db, p)
    s1.candidate_since = datetime.now()
    db.commit()
    _pick(user_client, p)
    db.expire_all()
    assert s1.id not in {s.id for s in o.solutions}
    p.target_kind, p.group_name, p.selected_index = "group", "가상 병원들", None
    o.solutions = []
    db.commit()
    assert _pick(user_client, p).status_code == 303
    db.expire_all()
    assert o.solutions == []


# ---- 지난 실패의 사유 ----

def test_reason_of_the_very_deal_being_proposed_again(user_client, db, settings):
    p, s1, s2 = _with_directions(db, settings)
    o = _opp(db, p, stage="lost", close_reason="price")
    o.solutions = [s1]
    db.commit()
    assert past_results.reasons(db, p, [s1.id, s2.id]) == {s1.id: {"lost": ["가격"]}}
    form = user_client.get(f"/proposals/new?opportunity_id={o.id}").text
    assert "(실패한 건)" in form and "까닭: 가격" in section(form, "lost-opportunity")
    o.stage = "won"
    db.commit()
    assert past_results.reasons(db, p, [s1.id]) == {}  # 이 제안으로 이긴 결과는 스스로를 가리킨다
    assert 'id="lost-opportunity"' not in user_client.get(f"/proposals/new?opportunity_id={o.id}").text


def test_reason_stays_after_the_deal_is_opened_again(user_client, db, settings):
    p, s1, s2 = _with_directions(db, settings)
    o = _opp(db, p)
    o.solutions = [s1]
    db.commit()
    user_client.post(f"/opportunities/{o.id}/close", data={"stage": "lost", "to": "lost", "reason": "competitor", "close_reason": "competitor"})
    db.expire_all()
    assert o.stage == "lost" and o.close_reason == "competitor"
    user_client.post(f"/opportunities/{o.id}/stage", data={"stage": "proposing"})
    _pick(user_client, p)  # 실패한 뒤에 이은 솔루션에는 그 사유를 붙이지 않는다
    db.expire_all()
    assert o.stage == "proposing" and o.close_reason == "" and {s.id for s in o.solutions} == {s1.id, s2.id}
    assert past_results.reasons(db, p, [s1.id, s2.id]) == {s1.id: {"lost": ["경쟁사 선택"]}}


def test_reason_of_another_teams_deal_is_not_read(db, settings):
    p, s1, s2 = _with_directions(db, settings)
    park = make_user(db, "park")
    park.team_id, p.team_id = _team(db, "B팀").id, _team(db, "A팀").id
    o = _opp(db, p, stage="lost", close_reason="price", owner_user_id=park.id)
    o.solutions = [s1]
    db.commit()
    assert past_results.reasons(db, p, [s1.id]) == {}


# ---- 조합 ----

@pytest.fixture
def m(db):
    f = SolutionField(name="가상 냉방", sort_order=90)
    a, b = Customer(name="가상병원"), Customer(name="가상물류")
    db.add_all([f, a, b])
    db.flush()
    cool, light, gate = (Solution(name=n, stage="boxed", field_id=x) for n, x in (("냉방 최적화", f.id), ("조명 제어", None), ("출입 관리", None)))
    need = CustomerNeed(customer_id=b.id, content="창고 냉방비", field_id=f.id)
    db.add_all([cool, light, gate, need])
    db.commit()
    return type("M", (), dict(f=f, a=a, b=b, cool=cool, light=light, gate=gate, need=need))


def _proposal(db, o, solutions, **kw):
    p = Proposal(title="가상 제안", customer_id=o.customer_id, opportunity_id=o.id, **kw)
    db.add(p)
    db.flush()
    p.solutions = list(solutions)
    db.commit()
    return p


def _pairs(rows):
    return [(tuple(s.name for s in c.solutions), len(c.opps)) for c in rows["rows"]]


def test_combos_count_proposal_solutions_once(db, m):
    o = _win(db, "병동", m.a, [m.cool])
    _proposal(db, o, [m.cool, m.gate])  # 먼저 낸 제안
    _proposal(db, o, [m.cool, m.light])  # 마지막 제안: 냉방은 양쪽에 있어도 한 번
    _proposal(db, o, [])  # 방향을 고르지 않은 제안
    rows = ps.combos(db, [o])
    assert _pairs(rows) == [(("냉방 최적화", "조명 제어"), 1)] and rows["one"] == rows["none"] == 0


def test_combos_use_only_proposals_the_person_can_see(app, db, m):
    kim, park = make_user(db, "kim"), make_user(db, "park")
    kim.team_id, park.team_id = _team(db, "A팀").id, _team(db, "B팀").id
    db.commit()
    o = _win(db, "병동", m.a, [m.cool])
    _proposal(db, o, [m.light], team_id=park.team_id, created_by_id=park.id)
    assert _pairs(ps.combos(db, [o], kim)) == [] and len(_pairs(ps.combos(db, [o], park))) == 1
    o.owner_user_id = park.id
    db.commit()
    assert matching.for_need(db, kim, m.need).combos == [] and len(matching.for_need(db, park, m.need).combos) == 1
    assert "함께 수주된 조합" not in _login(app, "kim").get(f"/needs/{m.need.id}").text


def test_need_recommends_a_combo_with_its_wins(user_client, db, m):
    _win(db, "병동", m.a, [m.cool, m.light])
    _proposal(db, _win(db, "외래", m.a, days_ago=300), [m.cool, m.light])
    _win(db, "다른 분야", m.a, [m.light, m.gate])
    html = section(user_client.get(f"/needs/{m.need.id}").text, "matches")
    box = html[html.index('id="won-combos"'):html.index("</div></div>") if "</div></div>" in html else None]
    assert "수주 2건" in box and "병동" in box and "외래" in box and "출입 관리" not in box
    url = f"/opportunities/new?customer_id={m.b.id}&need_id={m.need.id}&solution_id={m.cool.id}&solution_id={m.light.id}"
    assert url.replace("&", "&amp;") in box
    form = user_client.get(url).text
    picked = [x for x in re.findall(r'<input[^>]*name="solution_ids"[^>]*>', form) if "checked" in x]
    assert len(picked) == 2
    m.light.stage = "hold"
    db.commit()
    html = user_client.get(f"/needs/{m.need.id}").text
    assert "won-combos" not in html and "내가 볼 수 있는 수주에는 권할 조합이 없어요." in html  # 없으면 없다고 말한다


# ---- 실패한 건임을 보이기 ----

def test_failed_deals_say_so_and_open_ones_come_first(user_client, db, m):
    lost = Opportunity(name="실패한 건", customer_id=m.b.id, stage="lost", close_reason="price", solutions=[m.cool])
    db.add(lost)
    db.commit()
    card = section(user_client.get(f"/needs/{m.need.id}").text, "matches")
    assert "이 고객의 실패한 영업기회에서 검토했어요 (까닭: 가격)" in card
    card = section(user_client.get(f"/solutions/{m.cool.id}").text, "matches")
    assert "실패한 영업기회에서 검토했어요 (까닭: 가격)" in card and "다시 제안하기" in card and f"opportunity_id={lost.id}" in card
    live = Opportunity(name="진행 중", customer_id=m.b.id, stage="proposing", solutions=[m.cool])
    db.add(live)
    db.flush()
    again = Opportunity(name="또 실패", customer_id=m.b.id, stage="lost", close_reason="price", solutions=[m.cool])
    db.add(again)
    db.commit()
    card = section(user_client.get(f"/solutions/{m.cool.id}").text, "matches")
    assert f"opportunity_id={live.id}" in card and "실패" not in card


# ---- 수주의 출발점 ----

@pytest.mark.parametrize("code", ["bid_notice", "dept_opportunity"])
def test_origin_card_reads_where_the_deal_came_from(user_client, db, m, code):
    row = BidNotice(no="T-1", title="가상 냉방 공고") if code == "bid_notice" else DeptOpportunity(code="T-1", name="가상 본부 건")
    db.add(row)
    db.flush()
    o = _win(db, "병동", m.a, [m.cool], source_type=code, source_id=row.id)
    name = "가상 냉방 공고" if code == "bid_notice" else "가상 본부 건"
    card = section(user_client.get(f"/opportunities/{o.id}").text, "origin")
    assert name in card and "알 수 없어요" not in card and "에서 시작한 건이에요" in card
    wins = section(user_client.get("/opportunities/analysis").text, "win-origins")
    assert name in wins and "이어진 활동 기록 없음" not in wins
    db.delete(row)
    db.commit()
    assert "지워진 기록" in section(user_client.get(f"/opportunities/{o.id}").text, "origin")
