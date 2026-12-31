"""미팅 메모에서 새 고객 잇기 (배포 전 개선 2027-01-01, app/customer_links.py)."""
import json
import re
import threading

import pytest

from app.ai.queue import process_next
from app.ai.tasks import ActivityDraft
from app.models import Activity, Contact, Customer, CustomerNeed, Opportunity, Partner
from app.routers.activities import draft_values
from tests.conftest import _PageForm, need_rows, nloc

MEMO = "새솔제조 박도윤 대리 미팅. 전력비를 줄이고 싶고 설비 고장을 미리 알고 싶다고 함"


def _draft(customers=("새솔제조",), needs=(("새솔제조", "전력비 절감"), ("", "설비 고장 예측")), **more):
    return {"kind": "meeting", "date": "2026-12-20", "title": "새솔제조 첫 미팅", "discussion": ["전력비"],
            "attendees": [{"name": "박도윤", "title": "대리"}], "mentions": {"customers": list(customers)},
            "demand_signals": [{"customer": c, "content": t} for c, t in needs], **more}


@pytest.fixture
def draft_page(app, user_client, settings, fake_claude):
    def make(draft, memo=MEMO, **pre):
        r = user_client.post("/activities/draft", data={"raw_text": memo, **pre}, follow_redirects=False)
        fake_claude.set(mode="ok", result=json.dumps(draft, ensure_ascii=False))
        assert process_next(app.state.session_factory, app.state.runner, settings)
        return user_client.get(nloc(r)).text
    return make


def _fields(page):
    form = _PageForm("/activities")
    form.feed(page)
    assert form.fields
    return form.fields


def test_one_new_customer_is_asked_first_and_plain_save_links_everything(user_client, db, draft_page):
    page = draft_page(_draft())
    assert "처음 보는 고객이 있어요" in page and "고객 니즈 2건을 이어요" in page
    assert page.index('id="new-customer"') < page.index("기본 정보")  # 초안 맨 위
    assert db.query(Customer).count() == 0  # 저장하기 전에는 생기지 않는다
    fields = _fields(page)
    assert fields["cust_name_0"] == ["새솔제조"] and fields["cust_pick_0"] == ["new"] and "new_customers" not in {k for k, v in fields.items() if any(v)}
    r = user_client.post("/activities", data=fields, follow_redirects=False)
    assert r.status_code == 303
    c = db.query(Customer).one()
    a = db.query(Activity).one()
    assert (c.name, c.origin_type) == ("새솔제조", "manual") and a.customers == [c]
    assert [(n.customer_id, n.customer_name, n.content) for n in a.needs] == [(c.id, "새솔제조", "전력비 절감"), (c.id, "새솔제조", "설비 고장 예측")]
    detail = user_client.get(nloc(r)).text
    assert f'href="/opportunities/new?customer_id={c.id}' in detail and all(f"need_id={n.id}" in detail for n in a.needs if n.customer_id == c.id)  # 니즈를 모두 넘긴다. 저장하면 바로 영업기회로 간다
    assert "전력비 절감" in user_client.get(f"/customers/{c.id}").text


def test_new_attendee_can_join_the_new_customer(user_client, db, draft_page):
    page = draft_page(_draft())
    assert 'name="new_people" value="박도윤|대리">' in page and "(새 담당자: 새솔제조)" in page  # 사람은 미리 고르지 않는다
    fields = _fields(page)
    user_client.post("/activities", data={**fields, "new_people": ["박도윤|대리"]})
    p = db.query(Contact).one()
    assert (p.name, p.customer.name) == ("박도윤", "새솔제조") and db.query(Activity).one().contacts == [p]


def test_not_linking_creates_nothing(user_client, db, draft_page):
    fields = {**_fields(draft_page(_draft())), "cust_pick_0": [""]}
    user_client.post("/activities", data=fields)
    a = db.query(Activity).one()
    assert db.query(Customer).count() == 0 and a.customers == [] and [n.customer_id for n in a.needs] == [None, None]


@pytest.mark.parametrize("registered, mention, words", [
    (["한빛병원"], "한빛", "이름이 비슷한 고객이 있어요: 한빛병원"),
    (["한빛병원", "한빛의원"], "한빛", "여러 항목과 비슷해요: 한빛병원, 한빛의원"),
    (["케이티"], "KT", "이름이 비슷한 고객이 있어요: 케이티"),
    (["한빛", "㈜한빛"], "한빛", "이름이 같은 고객이 여럿이에요"),
])
def test_similar_or_repeated_names_are_not_linked_but_asked(user_client, db, draft_page, registered, mention, words):
    db.add_all([Customer(name=n) for n in registered])
    db.commit()
    page = draft_page(_draft([mention], [(mention, "전력비 절감")]))
    assert words in page
    fields = _fields(page)
    assert fields["cust_pick_0"] == [""] and not fields.get("customer_ids")
    # 고르지 않고 저장: 아무 고객에도 이어지지 않고 새로 생기지도 않는다
    user_client.post("/activities", data=fields)
    a = db.query(Activity).one()
    assert a.customers == [] and a.needs[0].customer_id is None and db.query(Customer).count() == len(registered)


def test_picking_a_similar_customer_moves_its_needs_there(user_client, db, draft_page):
    c = Customer(name="한빛병원")
    db.add(c)
    db.commit()
    fields = {**_fields(draft_page(_draft(["한빛"], [("한빛", "전력비 절감"), ("다른회사", "주차")]))), "cust_pick_0": [str(c.id)]}
    user_client.post("/activities", data=fields)
    a = db.query(Activity).one()
    assert a.customers == [c] and [(n.customer_id, n.customer_name) for n in a.needs] == [(c.id, "한빛병원"), (None, "다른회사")]


def test_picking_one_of_the_same_named_customers(user_client, db, draft_page):
    one, two = Customer(name="한빛", industry="병원"), Customer(name="㈜한빛", industry="물류")
    db.add_all([one, two])
    db.commit()
    page = draft_page(_draft(["한빛"], [("한빛", "전력비 절감")]))
    assert "한빛 · 병원" in page and "㈜한빛 · 물류" in page  # 어느 쪽인지 가려 볼 수 있게
    user_client.post("/activities", data={**_fields(page), "cust_pick_0": [str(two.id)]})
    a = db.query(Activity).one()
    assert a.customers == [two] and a.needs[0].customer_id == two.id


def test_nothing_is_preselected_when_a_known_customer_or_two_names_or_a_partner_is_there(db):
    db.add_all([Customer(name="대성"), Partner(name="그린테크")])
    db.commit()
    known = db.query(Customer).one()

    def picks(customers, needs=(), prefill=None):
        v = draft_values(db, ActivityDraft(**_draft(customers, needs)), "원문", prefill)
        return v["selected"]["customer"], [(q.name, q.pick) for q in v["customer_asks"]]

    assert picks(["대성", "새솔제조"]) == ([known.id], [("새솔제조", "")])  # 아는 고객과의 회의에 나온 다른 회사
    assert picks(["새솔제조"], prefill={"customer": [known.id]}) == ([known.id], [("새솔제조", "")])  # 고객 화면에서 시작
    assert picks(["새솔제조", "푸른물류"]) == ([], [("새솔제조", ""), ("푸른물류", "")])
    assert picks(["그린테크"]) == ([], [("그린테크", "")])  # 파트너로 등록된 이름
    assert picks(["새솔제조"], [("대성", "x")]) == ([], [("새솔제조", "")])  # 니즈의 고객이 아는 고객
    assert picks([], [("새솔제조", "x")]) == ([], [("새솔제조", "new")])  # 니즈에만 나온 이름도 묻는다
    assert picks(["대성"]) == ([known.id], [])


def test_error_page_keeps_the_answer(user_client, db, draft_page):
    fields = _fields(draft_page(_draft()))
    r = user_client.post("/activities", data={**fields, "raw_text": ""})
    assert r.status_code == 400 and db.query(Customer).count() == 0
    again = _fields(r.text)
    assert again["cust_name_0"] == ["새솔제조"] and again["cust_pick_0"] == ["new"]
    assert user_client.post("/activities", data={**again, "raw_text": MEMO}, follow_redirects=False).status_code == 303
    assert db.query(Customer).count() == 1


def test_pressing_twice_or_saving_two_drafts_makes_one_customer(user_client, db, draft_page):
    fields = _fields(draft_page(_draft()))
    first = user_client.post("/activities", data=fields, follow_redirects=False)
    assert nloc(user_client.post("/activities", data=fields, follow_redirects=False)).split("?")[0] == nloc(first).split("?")[0]  # 같은 화면에서 두 번
    assert (db.query(Customer).count(), db.query(Activity).count()) == (1, 1)
    user_client.post("/activities", data={**fields, "_tok": ["다른-화면"], "cust_name_0": ["(주)새솔제조"]})  # 다른 화면에서 같은 회사
    db.expire_all()
    assert (db.query(Customer).count(), db.query(Activity).count()) == (1, 2)


def test_two_people_saving_together_make_one_customer(app, user_client, db, draft_page):
    from fastapi.testclient import TestClient
    from tests.conftest import make_user

    make_user(db, "lee")
    lee = TestClient(app)
    lee.post("/login", data={"username": "lee", "password": "pw1234"})
    fields = _fields(draft_page(_draft()))
    gate, seen = threading.Barrier(2), []

    def press(client, tok):
        gate.wait()
        seen.append(client.post("/activities", data={**fields, "_tok": [tok]}, follow_redirects=False).status_code)

    threads = [threading.Thread(target=press, args=x) for x in ((user_client, "가"), (lee, "나"))]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert seen == [303, 303]
    db.expire_all()
    assert db.query(Customer).count() == 1 and all(len(a.customers) == 1 for a in db.query(Activity))


def test_new_is_refused_when_two_same_named_customers_appeared_meanwhile(user_client, db, draft_page):
    fields = _fields(draft_page(_draft()))
    db.add_all([Customer(name="새솔제조"), Customer(name="㈜새솔제조")])
    db.commit()
    r = user_client.post("/activities", data=fields)
    assert r.status_code == 400 and "이름이 같은 고객이 여럿이라" in r.text and db.query(Activity).count() == 0
    assert "이름이 같은 고객이 여럿이에요" in r.text


@pytest.mark.parametrize("pick", ["9999", "²", "9" * 40, "abc"])
def test_wrong_pick_saves_nothing(user_client, db, draft_page, pick):
    r = user_client.post("/activities", data={**_fields(draft_page(_draft())), "cust_pick_0": [pick]})
    assert r.status_code == 400 and "그사이 없어졌어요" in r.text
    assert db.query(Activity).count() == 0 and db.query(Customer).count() == 0


# ---- 활동 기록에 고객을 나중에 이을 때 ----

def _saved(db, *needs, customers=()):
    a = Activity(kind="meeting", title="t", raw_text="원문", created_by_id=1)
    a.customers = list(customers)
    db.add(a)
    a.needs = need_rows(*needs)
    db.commit()
    return a


def _edit(user_client, a, **more):
    data = {"kind": "meeting", "title": "t", "raw_text": "원문", "ds_id": [str(n.id) for n in a.needs], "ds_customer": [n.customer_name for n in a.needs],
            "ds_content": [n.content for n in a.needs], **more}
    assert user_client.post(f"/activities/{a.id}", data=data, follow_redirects=False).status_code == 303


def test_linking_a_customer_to_the_record_also_links_its_same_named_needs(user_client, db):
    a = _saved(db, ("㈜새솔제조", "전력비"), ("다른회사", "주차"))
    c = Customer(name="새솔제조")
    db.add(c)
    db.commit()
    _edit(user_client, a, customer_ids=[str(c.id)])
    db.expire_all()
    assert [n.customer_id for n in db.get(Activity, a.id).needs] == [c.id, None]


def test_a_need_left_without_customer_on_purpose_stays_that_way(user_client, db):
    c = Customer(name="새솔제조")
    db.add(c)
    db.commit()
    a = _saved(db, ("새솔제조", "전력비"), customers=[c])  # 고객은 처음부터 이어져 있고 니즈만 비워 둔 기록
    _edit(user_client, a, customer_ids=[str(c.id)])
    db.expire_all()
    assert db.get(Activity, a.id).needs[0].customer_id is None


def test_linking_does_not_guess_between_two_same_named_customers(user_client, db):
    a = _saved(db, ("새솔제조", "전력비"))
    one, two = Customer(name="새솔제조"), Customer(name="㈜새솔제조")
    db.add_all([one, two])
    db.commit()
    _edit(user_client, a, customer_ids=[str(one.id)])
    db.expire_all()
    assert db.get(Activity, a.id).needs[0].customer_id is None


# ---- 고객 화면: 이름이 같은 니즈 잇기 ----

def test_customer_page_joins_same_named_needs_once(app, user_client, db):
    c, other = Customer(name="새솔제조", aliases="Saesol"), Customer(name="푸른물류")
    db.add_all([c, other])
    db.commit()
    a = _saved(db, ("㈜새솔제조", "전력비"), ("SAESOL", "설비"), ("푸른물류", "주차"), ("새솔제조", "이미 이어진 것"))
    taken = a.needs[3]
    taken.customer_id = other.id
    db.commit()
    page = user_client.get(f"/customers/{c.id}").text
    assert "이름이 같은 니즈 2건 잇기" in page
    ids = re.findall(r'name="need_ids" value="(\d+)"', page)
    assert ids == [str(a.needs[0].id), str(a.needs[1].id)]
    # 화면에 없던 번호(다른 고객의 니즈 포함)를 보내도 잇지 않는다
    r = user_client.post(f"/customers/{c.id}/link-needs", data={"need_ids": [*ids, str(taken.id), str(a.needs[2].id), "x"]}, follow_redirects=False)
    assert "needs_joined.2" in r.headers["location"]
    db.expire_all()
    a = db.get(Activity, a.id)
    assert [n.customer_id for n in a.needs] == [c.id, c.id, None, other.id] and a.needs[0].customer_name == "새솔제조"
    assert "전력비" in app.state.mirror.path_for(db.get(Customer, c.id)).read_text(encoding="utf-8")
    assert "이름이 같은 니즈" not in user_client.get(f"/customers/{c.id}").text
    r = user_client.post(f"/customers/{c.id}/link-needs", data={"need_ids": ids}, follow_redirects=False)  # 두 번 눌러도
    assert "needs_joined_none" in r.headers["location"]


def test_customer_page_does_not_join_when_another_customer_has_the_same_name(user_client, db):
    c, twin = Customer(name="새솔제조"), Customer(name="㈜새솔제조")
    db.add_all([c, twin])
    db.commit()
    a = _saved(db, ("새솔제조", "전력비"))
    page = user_client.get(f"/customers/{c.id}").text
    assert "이름이 같은 고객이 또 있어서" in page and "/link-needs" not in page and f'/needs/{a.needs[0].id}/edit' in page
    user_client.post(f"/customers/{c.id}/link-needs", data={"need_ids": [str(a.needs[0].id)]})
    db.expire_all()
    assert db.get(CustomerNeed, a.needs[0].id).customer_id is None


def test_joined_need_can_become_an_opportunity(user_client, db):
    c = Customer(name="새솔제조")
    db.add(c)
    db.commit()
    a = _saved(db, ("새솔제조", "전력비"))
    n = a.needs[0].id
    user_client.post(f"/customers/{c.id}/link-needs", data={"need_ids": [str(n)]})
    r = user_client.post("/opportunities", data={"name": "전력비 절감", "customer_id": str(c.id), "need_ids": [str(n)]}, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    assert db.get(CustomerNeed, n).opportunity_id == db.query(Opportunity).one().id


# ---- 받은 메모의 "확인 전" 회의록 ----

def test_minutes_before_confirmation_stay_out_of_the_customer_page(app, worker_on, user_client, db, settings, fake_claude):
    """확인하기 전에는 고객도 니즈도 생기지 않고, 나중에 등록한 고객 화면에도 그 니즈가 이름이나 건수로 나오지 않는다. `확인함`에서 고른 것만 생긴다."""
    from tests.test_minutes import DRAFT, _memo, _record, _work

    fake_claude.set(mode="ok", result=json.dumps(DRAFT))
    m = _memo(db)
    _record(user_client, m)
    assert _work(app, settings) == 1
    db.expire_all()
    a = db.get(Activity, m.activity_id)
    assert a.review_state == "pending" and db.query(Customer).count() == 0 and db.query(CustomerNeed).count() == 0
    page = user_client.get(f"/activities/{a.id}").text
    assert 'name="name_customers_0"' in page and 'name="cust_pick_0"' not in page  # 확인하기의 물음은 전과 같다 (미리 고르지 않는다)
    c = Customer(name="가나시청")
    db.add(c)
    db.commit()
    assert "전기요금을 낮추고 싶다" not in user_client.get(f"/customers/{c.id}").text
    from app.guards import rev_of

    user_client.post(f"/activities/{a.id}/review", data={"_rev": rev_of(a), "name_customers_0": str(c.id), "need": ["0"]}, follow_redirects=False)
    db.expire_all()
    assert [n.customer_id for n in db.get(Activity, a.id).needs] == [c.id] and db.query(Customer).count() == 1


def test_form_choices_follow_the_team_scope(app, db):
    from tests.test_team_visibility import _login, _world

    w = _world(app, db)
    r = _login(app, "kim").post("/activities", data={"raw_text": "", "cust_name_0": "새솔제조", "cust_pick_0": "new"})
    assert r.status_code == 400
    for kind in ("opportunity", "project"):
        assert w["A"][kind].name in r.text and w["B"][kind].name not in r.text
