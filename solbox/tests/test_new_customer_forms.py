"""만들기 화면에서 처음 보는 고객을 그 자리에서 등록 (2027-01-01, app/new_customer.py): 영업기회 · 제안 · 니즈 · 프로젝트 · 계약."""
import html
import json
import re
import threading

import pytest

from app import new_customer
from app.models import AIJob, BidNotice, Contract, Customer, CustomerNeed, DeptOpportunity, FormToken, Opportunity, Partner, Project, Proposal, Solution
from tests.conftest import make_user, nloc
from tests.test_next_step_screens import _fields
from tests.test_team_visibility import _login

FORMS = {  # 주소: (모델, 고객 칸, 새로 만들기 값, 꼭 필요한 다른 칸, 적어 둔 칸)
    "/opportunities": (Opportunity, "customer_id", "new", {"name": "공장 조명 교체"}, {"next_step": "현장 보기", "amount": "3억", "memo": "적던 메모"}),
    "/proposals": (Proposal, "customer_id", "new", {}, {"request_memo": "적던 요청"}),
    "/needs": (CustomerNeed, "customer_id", "new", {"content": "전기료 절감"}, {"memo": "적던 메모"}),
    "/projects": (Project, "customer_id", "new", {"name": "조명 공사"}, {"period": "2027년", "memo": "적던 메모"}),
    "/contracts": (Contract, "party", "customer:new", {"name": "공급 계약"}, {"reviewers": "검토하는 사람", "memo": "적던 메모"}),
}
EACH = pytest.mark.parametrize("url", FORMS)


@pytest.fixture
def me(app, db):
    make_user(db, "kim")
    db.add_all([Customer(name="한빛에너지"), Solution(name="조명 제어")])
    db.commit()
    return _login(app, "kim")


def _open(client, url, query=""):
    return _fields(client.get(f"{url}/new{query}").text, url)


def _typed(url, **more):
    _m, _f, _n, need, rest = FORMS[url]
    return {**need, **rest, **more}


def _count(db, *models):
    db.expire_all()
    return tuple(db.query(m).count() for m in models)


def _kept(page, url):
    """적어 둔 칸이 다시 그린 화면에 그대로 있다."""
    f = _fields(page, url)
    for name, value in {**FORMS[url][3], **FORMS[url][4]}.items():
        assert f[name] == [value], (url, name)
    return f


@EACH
def test_typing_a_name_makes_the_customer_and_the_record_together(me, db, url):
    model, field, _new, _need, _rest = FORMS[url]
    page = me.get(f"{url}/new").text
    assert page.count("+ 고객 만들기") == 1 and "새 고객으로 등록" not in page.split("</select>")[0]
    r = me.post(url, data={**_open(me, url), **_typed(url, new_customer=" 새솔제조 ")}, follow_redirects=False)
    assert r.status_code == 303, r.text[-500:]
    db.expire_all()
    made, row = db.query(Customer).filter(Customer.name == "새솔제조").one(), db.query(model).one()
    assert row.customer_id == made.id and (made.origin_type, made.memo, made.contact) == ("manual", "", "")
    assert "새솔제조" in me.get(nloc(r)).text
    assert me.get(f"{url}/new?customer_id={made.id}").text.count("selected") >= 1


@EACH
def test_pressing_twice_makes_one_of_each(me, db, url):
    data = {**_open(me, url), **_typed(url, new_customer="새솔제조")}
    first, second = (me.post(url, data=data, follow_redirects=False) for _ in range(2))
    assert (first.status_code, second.status_code) == (303, 303) and nloc(first).split("?")[0] == nloc(second).split("?")[0]
    assert _count(db, Customer, FORMS[url][0]) == (2, 1)


@EACH
def test_nothing_is_left_when_the_record_cannot_be_saved(me, db, url, monkeypatch):
    """고객을 만든 뒤에 실패하면 고객도 되돌린다. 다시 누르면 둘 다 하나씩 생긴다."""
    data = {**_open(me, url), **_typed(url, new_customer="새솔제조")}
    real, broken = new_customer.Draft.make, []

    def make(self, session, user, field="customer_id"):
        got = real(self, session, user, field)
        session.flush()
        assert session.query(Customer).count() == 2
        broken.append(True)
        raise RuntimeError("저장하다 멈춤")

    monkeypatch.setattr(new_customer.Draft, "make", make)
    with pytest.raises(RuntimeError):
        me.post(url, data=data)
    assert broken and _count(db, Customer, FORMS[url][0], AIJob) == (1, 0, 0)
    monkeypatch.setattr(new_customer.Draft, "make", real)
    assert me.post(url, data=data, follow_redirects=False).status_code == 303
    assert _count(db, Customer, FORMS[url][0]) == (2, 1)


@EACH
@pytest.mark.parametrize("name", ["(주)한빛 에너지", "한빛에너지", "HB에너지"])
def test_a_registered_customer_is_offered_instead(me, db, url, name):
    """이름이나 다른 이름이 같으면 만들지 않고 그 고객을 골라 둔다. 적던 칸은 그대로다."""
    known = db.query(Customer).one()
    known.aliases = "HB에너지"
    db.commit()
    r = me.post(url, data={**_open(me, url), **_typed(url, new_customer=name)}, follow_redirects=False)
    assert r.status_code == 400 and "이미 등록된 고객이라" in r.text and _count(db, Customer, FORMS[url][0]) == (1, 0)
    f = _kept(r.text, url)
    assert f[FORMS[url][1]] == [("customer:" if url == "/contracts" else "") + str(known.id)] and f["new_customer"] == [""]
    assert me.post(url, data=f, follow_redirects=False).status_code == 303
    db.expire_all()
    assert _count(db, Customer) == (1,) and db.query(FORMS[url][0]).one().customer_id == known.id


@EACH
def test_a_similar_name_is_asked_once_then_a_person_decides(me, db, url):
    _m, field, new, _need, _rest = FORMS[url]
    known = db.query(Customer).one()
    r = me.post(url, data={**_open(me, url), **_typed(url, new_customer="한빛에너지 부산공장", **{field: new})}, follow_redirects=False)
    assert r.status_code == 400 and "비슷한 고객이 있어요" in r.text and '<optgroup label="이름이 비슷한 고객">' in r.text
    f = _kept(r.text, url)
    assert f[field] == [""] and f["new_customer"] == ["한빛에너지 부산공장"]
    assert me.post(url, data=f, follow_redirects=False).status_code == 400 and _count(db, Customer, FORMS[url][0]) == (1, 0)  # 고르지 않으면 만들지 않는다
    assert me.post(url, data={**f, field: new}, follow_redirects=False).status_code == 303
    assert _count(db, Customer, FORMS[url][0]) == (2, 1)
    pick = ("customer:" if url == "/contracts" else "") + str(known.id)
    assert me.post(url, data={**f, "_tok": "다른-화면", field: pick, "confirm_dup": "1"}, follow_redirects=False).status_code == 303  # 비슷한 고객을 고르면 채워 둔 이름은 쓰지 않는다
    db.expire_all()
    assert _count(db, Customer) == (2,) and db.query(FORMS[url][0]).order_by(FORMS[url][0].id.desc()).first().customer_id == known.id


@EACH
@pytest.mark.parametrize("more, words", [
    ({"new_customer": "㈜"}, "새 고객 이름을 적어 주세요."),
    ({"new_customer": "", "pick": True}, "새 고객 이름을 적어 주세요."),
    ({"new_customer": "새솔제조", "both": True}, "하나만 남겨 주세요"),
])
def test_unclear_answers_save_nothing(me, db, url, more, words):
    _m, field, new, _need, _rest = FORMS[url]
    known, more = db.query(Customer).one(), dict(more)
    if more.pop("pick", False):
        more[field] = new
    if more.pop("both", False):
        more[field] = ("customer:" if url == "/contracts" else "") + str(known.id)
    r = me.post(url, data={**_open(me, url), **_typed(url, **more)})
    assert r.status_code == 400 and words in r.text and _count(db, Customer, FORMS[url][0]) == (1, 0)
    _kept(r.text, url)


def test_an_error_in_another_box_keeps_the_new_name(me, db):
    f = _open(me, "/opportunities")
    r = me.post("/opportunities", data={**f, **_typed("/opportunities", new_customer="새솔제조", amount="많이")})
    again = _fields(r.text, "/opportunities")
    assert r.status_code == 400 and again["customer_id"] == ["new"] and again["new_customer"] == ["새솔제조"] and _count(db, Customer) == (1,)
    assert me.post("/opportunities", data={**again, "amount": "3억"}, follow_redirects=False).status_code == 303
    r = me.post("/opportunities", data={**_open(me, "/opportunities"), **_typed("/opportunities", new_customer="다솜전자")})  # 같은 이름의 영업기회가 있다는 안내
    again = _fields(r.text, "/opportunities")
    assert "그래도 새로 만들기" in r.text and again["new_customer"] == ["다솜전자"] and _count(db, Customer, Opportunity) == (2, 1)
    assert me.post("/opportunities", data={**again, "confirm_dup": "1"}, follow_redirects=False).status_code == 303
    assert _count(db, Customer, Opportunity) == (3, 2)


def test_loading_needs_keeps_the_new_name(me, db):
    r = me.post("/opportunities", data={**_open(me, "/opportunities"), **_typed("/opportunities", new_customer="새솔제조", reload="1")})
    assert r.status_code == 200 and _fields(r.text, "/opportunities")["new_customer"] == ["새솔제조"] and _count(db, Customer, Opportunity) == (1, 0)


def test_two_same_named_customers_are_never_guessed(me, db):
    db.add_all([Customer(name="새솔제조"), Customer(name="㈜새솔제조")])
    db.commit()
    r = me.post("/needs", data={**_open(me, "/needs"), **_typed("/needs", new_customer="새솔제조", customer_id="new", new_customer_seen="새솔제조")})
    assert r.status_code == 400 and "이름이 같은 고객이 여럿이에요" in r.text and _count(db, Customer, CustomerNeed) == (3, 0)


def test_a_partner_with_the_name_is_said(me, db):
    db.add(Partner(name="새솔제조"))
    db.commit()
    r = me.post("/contracts", data={**_open(me, "/contracts"), **_typed("/contracts", new_customer="새솔제조")})
    assert r.status_code == 400 and "파트너로 등록된 이름이에요" in r.text and _count(db, Customer, Contract) == (1, 0)
    assert me.post("/contracts", data={**_fields(r.text, "/contracts"), "party": "customer:new"}, follow_redirects=False).status_code == 303


def test_two_people_saving_together_make_one_customer(app, me, db):
    make_user(db, "lee")
    lee, data = _login(app, "lee"), {**_open(me, "/needs"), **_typed("/needs", new_customer="새솔제조")}
    gate, seen = threading.Barrier(2), []

    def press(client, tok):
        gate.wait()
        seen.append(client.post("/needs", data={**data, "_tok": tok}, follow_redirects=False).status_code)

    threads = [threading.Thread(target=press, args=x) for x in ((me, "가"), (lee, "나"))]
    [t.start() for t in threads]
    [t.join() for t in threads]
    db.expire_all()
    assert db.query(Customer).filter(Customer.name == "새솔제조").count() == 1
    assert sorted(seen) in ([303, 303], [303, 400])  # 나중 사람은 그 고객에 이어지거나, 골라 둔 화면을 본다


# ---- 입찰 공고 · 본부 영업기회 ----

@pytest.fixture
def outside(db, me):
    bid = BidNotice(no="N1", ord="001", title="청사 조명 교체", agency="조달하는 곳", demand_agency="가나공사")
    dept = DeptOpportunity(code="D-7788", name="물류센터 구축", dept="아무개본부", client="다라물류", remark="원본 비고")
    db.add_all([bid, dept])
    db.commit()
    return {"bid_notice_id": (bid, "가나공사"), "dept_opportunity_id": (dept, "다라물류")}


@pytest.mark.parametrize("kind", ["bid_notice_id", "dept_opportunity_id"])
def test_an_unknown_agency_becomes_a_customer_with_plain_save(me, db, outside, kind):
    row, name = outside[kind]
    page = me.get(f"/opportunities/new?{kind}={row.id}").text
    f = _fields(page, "/opportunities")
    assert f["customer_id"] == ["new"] and f["new_customer"] == [name] and _count(db, Customer) == (1,)
    r = me.post("/opportunities", data=f, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    c, o = db.query(Customer).filter(Customer.name == name).one(), db.query(Opportunity).one()
    assert o.customer_id == c.id and o.source_id == row.id
    assert (c.memo, c.contact, c.industry, c.aliases) == ("", "", "", "")  # 이름만 고객이 된다: 부서·관리코드·비고는 고객 기록에 넣지 않는다
    assert nloc(me.post("/opportunities", data={**f, "_tok": "다른-화면"}, follow_redirects=False)).startswith(f"/opportunities/{o.id}?")
    assert _count(db, Customer, Opportunity) == (2, 1)


def test_the_first_agency_name_is_used_and_a_similar_one_is_not_chosen(me, db, outside):
    bid, _name = outside["bid_notice_id"]
    db.add(Customer(name="가나공사 서울본부"))
    db.commit()
    page = me.get(f"/opportunities/new?bid_notice_id={bid.id}").text
    f = _fields(page, "/opportunities")
    assert f["customer_id"] == [""] and f["new_customer"] == ["가나공사"] and "이름이 비슷한 고객이 있어요: 가나공사 서울본부" in page
    bid.demand_agency = ""
    db.commit()
    assert _open(me, "/opportunities", f"?bid_notice_id={bid.id}")["new_customer"] == ["조달하는 곳"]


def test_a_failed_link_leaves_no_customer(me, db, outside, monkeypatch):
    """그 사이 다른 요청이 같은 공고로 먼저 만들었으면 영업기회도 고객도 남지 않는다."""
    from dataclasses import replace

    from app import opportunity_sources as sources

    bid, _name = outside["bid_notice_id"]
    f = _open(me, "/opportunities", f"?bid_notice_id={bid.id}")
    real = sources.find
    monkeypatch.setattr(sources, "find", lambda *a: replace(real(*a), link=lambda session, opp: False))
    assert me.post("/opportunities", data=f, follow_redirects=False).status_code == 303
    assert _count(db, Customer, Opportunity) == (1, 0)


def test_proposal_as_a_source_keeps_its_own_customer(me, db):
    p = Proposal(customer_id=db.query(Customer).one().id, title="조명 제안")
    db.add(p)
    db.commit()
    page = me.get(f"/opportunities/new?proposal_id={p.id}").text
    assert "+ 고객 만들기" not in page
    f = _fields(page, "/opportunities")
    r = me.post("/opportunities", data={**f, "customer_id": "", "new_customer": "새솔제조"})
    assert r.status_code == 400 and "제안의 고객과 같아야" in r.text and _count(db, Customer, Opportunity) == (1, 0)


# ---- 제안 만들기 ----

def test_new_proposal_screen(me, db):
    page = me.get("/proposals/new").text
    assert "방향은 AI가 켜지면 받아요." in page and "고객만 고르면" not in page and page.count('class="primary"') == 1 and ">제안 만들기</button>" in page
    for words in ("누구에게 제안하나요?", "어떤 솔루션으로?", "비워 두면 AI가 골라요.", "여러 고객에게 같은 제안 만들기", "만든 뒤에는 바꿀 수 없어요."):
        assert page.count(words) == 1, words
    assert "어느 영업기회의 제안인가요?" not in page  # 진행 중인 영업기회가 없으면 칸을 그리지 않는다
    c = db.query(Customer).one()
    db.add_all([Opportunity(name="진행하는 건", customer_id=c.id), Opportunity(name="끝난 건", customer_id=c.id, stage="lost", close_reason="가격")])
    db.commit()
    page = me.get(f"/proposals/new?customer_id={c.id}").text
    assert '<span class="known-v">진행하는 건</span>' in page and "어느 영업기회의 제안인가요?" in page and "끝난 건" not in page
    done = db.query(Opportunity).filter(Opportunity.name == "끝난 건").one()
    assert f'value="{done.id}" selected' in me.get(f"/proposals/new?opportunity_id={done.id}").text  # 그 건에서 왔으면 채운다


def _opportunity_box(page):
    """ "어느 영업기회의 제안인가요?" 칸: (감췄는지, [고를 수 있는 건])."""
    m = re.search(r'<div class="wide only-customer" data-hide-empty="f-opportunity_id"( hidden)?>(.*?)</select>', page, re.S)
    return bool(m.group(1)), re.findall(r"<option value=\"\d+\"[^>]*>([^<]*)<", m.group(2))


def test_only_the_chosen_customers_opportunities_are_offered(me, db):
    """고른 고객의 진행 중인 건만 보인다. 고객을 고르기 전이나 고를 건이 없으면 칸이 없고, 스크립트가 없으면 불러오기 버튼으로 같은 것을 본다."""
    a, b, empty = db.query(Customer).one(), Customer(name="다온제조"), Customer(name="마루물산")
    db.add_all([b, empty])
    db.flush()
    db.add_all([Opportunity(name="가 건", customer_id=a.id), Opportunity(name="나 건", customer_id=b.id)])
    db.commit()
    page = me.get("/proposals/new").text
    assert _opportunity_box(page) == (True, [])
    assert _opportunity_box(me.get(f"/proposals/new?customer_id={a.id}").text) == (False, ["가 건 (발굴)"])
    assert _opportunity_box(me.get(f"/proposals/new?customer_id={empty.id}").text) == (True, [])
    f = _fields(page, "/proposals")
    assert re.search(r'<noscript>.*?name="reload" value="1" formnovalidate>고른 고객의 영업기회 불러오기<', page, re.S)
    r = me.post("/proposals", data={**f, "customer_id": b.id, "request_memo": "짧게", "reload": "1"})
    assert r.status_code == 200 and _opportunity_box(r.text) == (False, ["나 건 (발굴)"]) and "짧게" in r.text and _count(db, Proposal) == (0,)
    data = json.loads(re.search(r'id="opps-by-customer">(.*?)</script>', page, re.S).group(1))  # 고객을 바꾸면 화면이 이 자료로 칸을 바꾼다
    assert {k: [n for _i, *n in v] for k, v in data.items()} == {str(a.id): [["가 건 (발굴)", "가 건"]], str(b.id): [["나 건 (발굴)", "나 건"]]}


def test_words_name_the_button_that_is_there(me, db):
    """이미 등록된 고객이라는 안내가 그 화면의 버튼 이름을 말한다."""
    name = db.query(Customer).one().name
    for path, button in (("/proposals", "제안 만들기"), ("/opportunities", "영업기회 만들기"), ("/projects", "프로젝트 만들기"), ("/needs", "고객 니즈 만들기")):
        r = me.post(path, data={**_open(me, path), "name": "새 건", "new_customer": name})
        text = html.unescape(r.text)
        assert r.status_code == 400 and f'맞으면 아래 "{button}"' in text and f">{button}</button>" in text and "저장해 주세요" not in text


def test_empty_solbox_says_what_to_do(app, db):
    make_user(db, "lee")
    page = _login(app, "lee").get("/proposals/new").text
    assert "아직 등록된 고객이 없어요." in page and page.index("제안할 솔루션이 없어요.") < page.index('name="new_customer"') and "제안할 솔루션이 없어요. 먼저 등록해요." in page and 'href="/solutions/new"' in page
    assert re.search(r'<label for="f-new_customer">새 고객 이름을 적어 주세요', page) and 'name="customer_id"' not in page
    r = _login(app, "lee").post("/proposals", data={**_fields(page, "/proposals")})
    assert r.status_code == 400 and "고객을 선택해 주세요." in r.text


def test_group_proposal_ignores_the_new_name(me, db):
    r = me.post("/proposals", data={**_open(me, "/proposals"), "target_kind": "group", "group_name": "전국 지자체", "new_customer": "새솔제조"}, follow_redirects=False)
    assert r.status_code == 303 and _count(db, Customer, Proposal) == (1, 1) and db.query(Proposal).one().customer_id is None


def test_a_new_customer_cannot_take_another_customers_opportunity(me, db):
    o = Opportunity(name="남의 건", customer_id=db.query(Customer).one().id)
    db.add(o)
    db.commit()
    r = me.post("/proposals", data={**_open(me, "/proposals"), "new_customer": "새솔제조", "opportunity_id": str(o.id)})
    assert r.status_code == 400 and _count(db, Customer, Proposal) == (1, 0)


# ---- 계약서 확인 화면의 이름 ----

def test_offer_can_leave_the_choice_to_a_person(me, db):
    d = new_customer.offer(db, "새솔제조", "customer:", choose=False)
    assert (d.pick, d.name, d.new_value) == ("", "새솔제조", "customer:new")
    assert new_customer.offer(db, "새솔제조").pick == "new" and new_customer.offer(db, "㈜").name == ""
