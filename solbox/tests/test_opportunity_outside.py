"""입찰 공고·본부 영업기회에서 영업기회 만들기 (2027-01-01, app/opportunity_sources.py): 값을 채우고 나온 곳을 적는다.
두 번 눌러도 하나이고, 볼 수 없는 팀의 영업기회는 알리지도 막지도 않는다."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from app import bids, opportunity_sources
from app.models import BidNotice, Customer, DeptOpportunity, DeptOppSolution, Opportunity, Project, Solution, User
from tests.conftest import make_user, nloc
from tests.test_next_step_screens import _fields
from tests.test_team_visibility import _login, _team

SOON = date.today() + timedelta(days=60)


@pytest.fixture
def world(app, db):
    a, b = _team(db, "A팀"), _team(db, "B팀")
    kim, lee, park = (make_user(db, n) for n in ("kim", "lee", "park"))
    kim.team_id, lee.team_id, park.team_id = a.id, a.id, b.id
    cust, other = Customer(name="(주)가나 공사"), Customer(name="다른 고객")
    sol, material = Solution(name="조명 제어"), Solution(name="조사 자료", candidate_since=datetime.now())
    bid = BidNotice(no="N1", ord="001", title="청사 조명 교체 공사", agency="조달청", demand_agency="가나공사", est_price=350_000_000, closes_at=datetime(2027, 3, 2, 10, 0))
    dept = DeptOpportunity(code="D1", name="물류센터 구축", dept="본부", client="다른고객", amount=1_200_000_000, expected_date=SOON, remark="우리끼리 비고",
                           candidates=[DeptOppSolution(solution=sol), DeptOppSolution(solution=material)])
    db.add_all([cust, other, sol, material, bid, dept])
    db.commit()
    return {"cust": cust, "other": other, "sol": sol, "bid": bid, "dept": dept, **{n: _login(app, n) for n in ("kim", "lee", "park")}}


def _new(w, kind: str) -> str:
    return f"/opportunities/new?{kind}_id={w[{'bid_notice': 'bid', 'dept_opportunity': 'dept'}[kind]].id}"


def _all(db) -> list[Opportunity]:
    db.expire_all()
    return list(db.scalars(select(Opportunity).order_by(Opportunity.id)))


def test_bid_fills_the_form_and_is_remembered(db, world):
    kim, bid = world["kim"], world["bid"]
    assert f'href="{_new(world, "bid_notice")}"' in kim.get(f"/bids/{bid.id}").text
    page = kim.get(_new(world, "bid_notice")).text
    f = _fields(page, "/opportunities")
    assert (f["name"], f["customer_id"], f["bid_notice_id"]) == (["청사 조명 교체 공사"], [str(world["cust"].id)], [str(bid.id)])
    assert f["amount"] == ["3.5억"] and "N1-001" in f["memo"][0] and "가나공사" in f["memo"][0] and "3월 2일 10:00" in f["memo"][0]
    r = kim.post("/opportunities", data=f, follow_redirects=False)
    [o] = _all(db)
    assert nloc(r) == f"/opportunities/{o.id}?notice=opp_from_outside"
    assert (o.source_type, o.source_id, o.stage, o.amount) == ("bid_notice", bid.id, "discovery", 350_000_000)
    assert f'href="/bids/{bid.id}"' in kim.get(f"/opportunities/{o.id}").text and "나온 곳" in kim.get(f"/opportunities/{o.id}").text
    page = kim.get(f"/bids/{bid.id}").text
    assert f'href="/opportunities/{o.id}"' in page and "영업기회 만들기" not in page


def test_dept_opportunity_fills_the_form(db, world):
    kim, d = world["kim"], world["dept"]
    assert f'href="{_new(world, "dept_opportunity")}"' in kim.get(f"/dept-opportunities/{d.id}").text
    f = _fields(kim.get(_new(world, "dept_opportunity")).text, "/opportunities")
    assert f["name"] == ["물류센터 구축"] and f["customer_id"] == [str(world["other"].id)] and f["expected_close"] == [SOON.isoformat()]
    assert f["solution_ids"] == [str(world["sol"].id)]  # 리서치 자료는 솔루션이 아니라 옮기지 않는다
    assert "D1" in f["memo"][0] and "비고" not in f["memo"][0]
    kim.post("/opportunities", data=f, follow_redirects=False)
    [o] = _all(db)
    assert (o.source_type, o.source_id, o.amount, o.expected_close) == ("dept_opportunity", d.id, 1_200_000_000, SOON)
    assert f'href="/opportunities/{o.id}"' in kim.get(f"/dept-opportunities/{d.id}").text
    d.expected_date = date(2020, 1, 1)
    db.commit()
    assert _fields(world["park"].get(_new(world, "dept_opportunity")).text, "/opportunities")["expected_close"] == [""]  # 지난 날짜는 옮기지 않는다


@pytest.mark.parametrize("kind", ["bid_notice", "dept_opportunity"])
def test_pressed_twice_or_by_two_in_a_team_makes_one(db, world, kind):
    kim, lee, url = world["kim"], world["lee"], _new(world, kind)
    first, second, mate = (_fields(c.get(url).text, "/opportunities") for c in (kim, kim, lee))
    a = kim.post("/opportunities", data=first, follow_redirects=False)
    again = kim.post("/opportunities", data=first, follow_redirects=False)
    [o] = _all(db)
    assert nloc(again) == nloc(a)
    for who, data in ((kim, second), (lee, mate)):
        assert nloc(who.post("/opportunities", data=data, follow_redirects=False)) == f"/opportunities/{o.id}?notice=opp_from_made"
    assert nloc(lee.get(url, follow_redirects=False)) == f"/opportunities/{o.id}?notice=opp_from_made" and len(_all(db)) == 1


def test_made_in_between_is_noticed_before_saving(app, db, world, monkeypatch):
    from app.routers import opportunities as router

    kim, bid = world["kim"], world["bid"]
    f = _fields(kim.get(_new(world, "bid_notice")).text, "/opportunities")
    lee_id = db.scalar(select(Opportunity.id)) or None
    assert lee_id is None

    def meanwhile(*a, **kw):
        with app.state.session_factory() as s:
            s.add(Opportunity(name="먼저 만든 건", customer_id=world["cust"].id, source_type="bid_notice", source_id=bid.id))
            s.commit()

    monkeypatch.setattr(router, "duplicate_warning", meanwhile)
    r = kim.post("/opportunities", data=f, follow_redirects=False)
    [o] = _all(db)
    assert o.name == "먼저 만든 건" and nloc(r) == f"/opportunities/{o.id}?notice=opp_from_made"


def test_other_team_is_neither_told_nor_stopped(db, world):
    kim, park, url = world["kim"], world["park"], _new(world, "bid_notice")
    f = _fields(kim.get(url).text, "/opportunities")
    kim.post("/opportunities", data={**f, "name": "비공개 건"}, follow_redirects=False)
    [theirs] = _all(db)
    for page in (park.get(f"/bids/{world['bid'].id}").text, park.get(url).text):
        assert "비공개" not in page and f"/opportunities/{theirs.id}" not in page
    r = park.post("/opportunities", data=_fields(park.get(url).text, "/opportunities"), follow_redirects=False)
    rows = _all(db)
    assert len(rows) == 2 and nloc(r) == f"/opportunities/{rows[1].id}?notice=opp_from_outside" and rows[1].source_id == world["bid"].id


@pytest.mark.parametrize("kind", ["bid_notice", "dept_opportunity"])
def test_same_name_stays_in_scope(db, world, kind):
    """채워 준 이름을 바꾸지 않고 그대로 저장해도 자기 보기 범위 안에서만 견준다."""
    kim, lee, park, url = world["kim"], world["lee"], world["park"], _new(world, kind)
    kim.post("/opportunities", data=_fields(kim.get(url).text, "/opportunities"), follow_redirects=False)
    [first] = _all(db)
    r = park.post("/opportunities", data=_fields(park.get(url).text, "/opportunities"), follow_redirects=False)
    rows = _all(db)
    assert r.status_code == 303 and nloc(r) == f"/opportunities/{rows[1].id}?notice=opp_from_outside"
    assert [o.name for o in rows] == [first.name] * 2 and rows[1].source_id == first.source_id
    same = lee.post("/opportunities", data={"name": first.name, "customer_id": str(first.customer_id)}, follow_redirects=False)
    assert same.status_code == 200 and f"/opportunities/{first.id}" in same.text and f"/opportunities/{rows[1].id}" not in same.text  # 같은 팀 것은 전처럼 묻는다


def test_same_name_on_edit_and_projects_stays_in_scope(db, world):
    kim, cust = world["kim"], str(world["cust"].id)
    park_id, lee_id = (db.scalar(select(User.id).where(User.username == n)) for n in ("park", "lee"))
    db.add_all([*(Opportunity(name=n, customer_id=world["cust"].id, owner_user_id=park_id, created_by_id=park_id) for n in ("겹치는 하나", "겹치는 둘")),
                *(Project(name=n, customer_id=world["cust"].id, created_by_id=park_id, team_id=db.get(User, park_id).team_id) for n in ("겹치는 하나", "겹치는 둘")),
                Opportunity(name="우리 이름", customer_id=world["cust"].id, owner_user_id=lee_id, created_by_id=lee_id),
                Project(name="우리 이름", customer_id=world["cust"].id, created_by_id=lee_id, team_id=db.get(User, lee_id).team_id)])
    db.commit()
    for path, model in (("/opportunities", Opportunity), ("/projects", Project)):
        assert kim.post(path, data={"name": f"처음 {path}", "customer_id": cust}, follow_redirects=False).status_code == 303
        made = db.scalar(select(model.id).where(model.name == f"처음 {path}"))
        data = _fields(kim.get(f"{path}/{made}/edit").text, f"{path}/{made}")
        asked = kim.post(f"{path}/{made}", data={**data, "name": "우리 이름"}, follow_redirects=False)
        assert asked.status_code == 200 and "우리 이름" in asked.text and "겹치는" not in asked.text, path  # 볼 수 있는 것은 전처럼 묻는다
        assert kim.post(f"{path}/{made}", data={**data, "name": "겹치는 하나"}, follow_redirects=False).status_code == 303, path
        assert kim.post(path, data={"name": "겹치는 둘", "customer_id": cust}, follow_redirects=False).status_code == 303, path
        db.expire_all()
        assert db.get(model, made).name == "겹치는 하나", path


def test_missing_number_makes_nothing_linked(db, world):
    kim = world["kim"]
    assert 'name="bid_notice_id"' not in kim.get("/opportunities/new?bid_notice_id=9999").text
    r = kim.post("/opportunities", data={"name": "건", "customer_id": str(world["cust"].id), "bid_notice_id": "9999"}, follow_redirects=False)
    assert r.status_code == 400 and opportunity_sources.GONE in r.text and _all(db) == []


def test_customer_is_chosen_by_a_person_when_unsure(db, world):
    """이름이 같은 고객이 없으면 고객 칸을 비워 두어 사람이 고르게 하고(고르지 않으면 저장하지 않는다), 고른 뒤에도 공고의 값으로 채운다."""
    kim, bid = world["kim"], world["bid"]
    bid.demand_agency = "모르는 기관"
    db.commit()
    page = kim.get(_new(world, "bid_notice")).text
    f = _fields(page, "/opportunities")
    assert f["customer_id"] == [""] and f["bid_notice_id"] == [str(bid.id)] and f["name"] == ["청사 조명 교체 공사"]
    assert kim.post("/opportunities", data=f, follow_redirects=False).status_code == 400 and _all(db) == []
    f = _fields(kim.get(f"{_new(world, 'bid_notice')}&customer_id={world['other'].id}").text, "/opportunities")
    assert f["customer_id"] == [str(world["other"].id)] and f["name"] == ["청사 조명 교체 공사"]


def test_bid_with_an_opportunity_is_kept_and_a_gone_one_is_said(db, world):
    kim, bid = world["kim"], world["bid"]
    db.add(Opportunity(name="건", customer_id=world["cust"].id, source_type="bid_notice", source_id=bid.id))
    db.add(BidNotice(no="N2", title="오래된 공고", closes_at=datetime(2026, 1, 1)))
    bid.closes_at = datetime(2026, 1, 1)
    db.commit()
    assert bids.purge(db, datetime(2027, 1, 1)) == 1
    db.commit()
    assert [n.no for n in db.scalars(select(BidNotice))] == ["N1"]
    db.delete(db.get(BidNotice, bid.id))
    db.commit()
    [o] = _all(db)
    page = kim.get(f"/opportunities/{o.id}")
    assert page.status_code == 200 and "지워진 기록" in page.text


def test_one_big_button_on_bid_and_dept_pages(db, world):
    """상세의 파란 버튼은 하나: 영업기회 만들기, 볼 수 있는 것이 이미 나왔으면 그리로 (2027-01-01)."""
    from tests.test_next_step_screens import _blue

    for kind, url in (("bid_notice", f"/bids/{world['bid'].id}"), ("dept_opportunity", f"/dept-opportunities/{world['dept'].id}")):
        assert _blue(world["kim"].get(url).text) == [("a", _new(world, kind))], url
        world["kim"].post("/opportunities", data=_fields(world["kim"].get(_new(world, kind)).text, "/opportunities"))
        made = _all(db)[-1]
        assert _blue(world["lee"].get(url).text) == [("a", f"/opportunities/{made.id}")], url
        assert _blue(world["park"].get(url).text) == [("a", _new(world, kind))], url  # 다른 팀에는 있다고 알리지 않는다
