"""분야를 안 적은 니즈 챙기기 (2027-01-01, app/need_fields.py): 분야를 권하되 막지 않는다, 누르면 비어 있을 때만 적는다, 두 추천 카드에서 분야를 안 적은 니즈로 간다,
낱말이 비슷한 니즈를 보인다, 볼 수 없는 기록을 짐작하게 하지 않는다, 기록이 많아도 질의 수가 늘지 않는다."""
import re
from types import SimpleNamespace

import pytest

from app import matching, need_fields
from app.models import Activity, Customer, CustomerNeed, Solution, SolutionField, User
from tests.conftest import make_user
from tests.test_matching import card, queries
from tests.test_team_visibility import _login, _team


@pytest.fixture
def w(app, db):
    w = SimpleNamespace(f=SolutionField(name="가상 냉방", sort_order=90), g=SolutionField(name="가상 농장", sort_order=91), off=SolutionField(name="가상 냉방 옛것", sort_order=92, active=False))
    w.a, w.b, w.c, w.d = (Customer(name=n) for n in ("가상병원", "가상물류", "가상제조", "가상호텔"))
    db.add_all([w.f, w.g, w.off, w.a, w.b, w.c, w.d])
    db.flush()
    w.box = Solution(name="냉방 최적화", stage="boxed", field_id=w.f.id, summary="냉방기 전기요금 아끼기", tags="냉방, 전기요금")
    w.farm = Solution(name="스마트팜 양액기", stage="boxed", field_id=w.g.id, tags="온실, 양액")
    w.none = Solution(name="분야 없는 양액 재활용", stage="boxed", tags="양액")
    w.blank = CustomerNeed(customer_id=w.a.id, content="여름에 냉방비가 너무 많이 나와요")
    w.other = CustomerNeed(customer_id=w.b.id, content="창고 냉방비를 줄이고 싶어요")
    w.odd = CustomerNeed(customer_id=w.c.id, content="회의실 예약이 자꾸 겹쳐요")
    w.done = CustomerNeed(customer_id=w.d.id, content="냉방비가 문제였어요", status="resolved")
    db.add_all([w.box, w.farm, w.none, w.blank, w.other, w.odd, w.done])
    db.commit()
    return w


def fields_of(db, text):
    return [s.field.name for s in need_fields.Fields(db).suggest(text)]


# ---- 분야 권하기 ----

def test_suggests_by_words_and_says_why(db, w):
    s = need_fields.Fields(db).suggest(w.blank.content)
    assert s[0].field.id == w.f.id and "냉방" in " ".join(s[0].why)
    assert w.off.id not in {x.field.id for x in s}  # 사용을 끈 분야는 권하지 않는다


def test_does_not_force_a_suggestion(db, w):
    assert fields_of(db, w.odd.content) == [] and fields_of(db, "") == [] and fields_of(db, None) == []


def test_common_words_and_endings_are_not_a_reason(db, w):
    db.add(CustomerNeed(customer_id=w.a.id, content="시스템 관리가 필요해요", field_id=w.g.id))
    db.commit()
    assert "가상 농장" not in fields_of(db, "주차 시스템 관리가 필요해요")


@pytest.mark.parametrize("word", "줄이고 줄이는 줄이려고 줄이기 늘리고 낮추고 나오는 있는 없어서 하는데 맞추고 만들고 더워요 너무 많이 늘었다 늘어났다 줄었다 늘었음 필요하다 필요했다 필요함 부족하다 어렵다 높다 쓴다 아니다 된다 싶다".split())
def test_verbs_are_not_a_reason(word):
    assert need_fields.Text(word).terms == []


@pytest.mark.parametrize("word", "창고 사고 재고 광고 보고서 계약서 안내서 화면 도면 무게 냉방비 승강기 분리기 용접기 쓰레기 화물창고 안전사고 지게차 순서 수요 전력수요 바다 소다 사이다 베란다 캐나다".split())
def test_names_that_only_look_like_verbs_stay(word):
    assert need_fields.Text(word).terms == [word]


def test_a_shared_verb_alone_suggests_nothing(db, w):
    db.add(CustomerNeed(customer_id=w.b.id, content="온실 일손을 줄이고 싶은데 사람이 없어서 걱정", field_id=w.g.id))
    db.commit()
    assert "가상 농장" not in fields_of(db, "회의 시간을 줄이고 자리도 없어서 불편")
    why = need_fields.Fields(db).suggest("창고 냉방비를 줄이고 싶어요")[0].why
    assert "냉방비" in " ".join(why) or "냉방" in why
    assert "줄이고" not in why


def test_needs_that_have_the_field_teach_it(db, w):
    assert fields_of(db, "지하 주차장 만차 안내가 없음") == []
    db.add(CustomerNeed(customer_id=w.b.id, content="주차장 만차 때 줄이 길어요", field_id=w.g.id))
    db.commit()
    assert fields_of(db, "지하 주차장 만차 안내가 없음") == ["가상 농장"]


def test_research_material_does_not_count(db, w):
    from datetime import datetime

    db.add(Solution(name="주차장 만차 안내판", stage="intake", field_id=w.g.id, candidate_since=datetime.now()))
    db.commit()
    assert fields_of(db, "지하 주차장 만차 안내가 없음") == []


def test_saving_without_a_field_is_allowed_and_suggests(user_client, db, w):
    r = user_client.post("/needs", data={"customer_id": str(w.a.id), "content": "냉방비가 많이 나와요", "status": "new"})
    assert r.status_code == 200 and "분야를 적으면 맞는 솔루션을" in r.text
    need = db.query(CustomerNeed).order_by(CustomerNeed.id.desc()).first()
    assert need.field_id is None
    html = card(r.text)
    assert f'action="/needs/{need.id}/field"' in html and f'value="{w.f.id}"' in html and "겹치는 낱말" in html and "다른 분야 고르기" in html


def test_saving_with_a_field_says_nothing_more(user_client, w):
    r = user_client.post("/needs", data={"customer_id": str(w.a.id), "content": "냉방비가 많이 나와요", "status": "new", "field_id": str(w.f.id)})
    assert "분야를 적으면 맞는 솔루션을" not in r.text and "field-picks" not in r.text


def test_no_suggestion_still_offers_the_form(user_client, w):
    html = card(user_client.get(f"/needs/{w.odd.id}").text)
    assert "field-picks" not in html and f'href="/needs/{w.odd.id}/edit">분야 고르기' in html


# ---- 눌러서 적기 ----

def test_press_writes_the_field(user_client, db, w):
    r = user_client.post(f"/needs/{w.blank.id}/field", data={"field_id": str(w.f.id)}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith(f"/needs/{w.blank.id}?") and r.headers["location"].endswith("#matches")
    db.expire_all()
    assert db.get(CustomerNeed, w.blank.id).field_id == w.f.id
    assert "냉방 최적화" in card(user_client.get(f"/needs/{w.blank.id}").text)


def test_press_never_overwrites(user_client, db, w):
    w.blank.field_id = w.g.id
    db.commit()
    r = user_client.post(f"/needs/{w.blank.id}/field", data={"field_id": str(w.f.id)})
    assert "그대로 두었어요" in r.text
    db.expire_all()
    assert db.get(CustomerNeed, w.blank.id).field_id == w.g.id


@pytest.mark.parametrize("bad", ["", "0", "999999", "x"])
def test_press_refuses_unknown_fields(user_client, db, w, bad):
    assert user_client.post(f"/needs/{w.blank.id}/field", data={"field_id": bad}).status_code == 400
    db.expire_all()
    assert db.get(CustomerNeed, w.blank.id).field_id is None


def test_press_refuses_a_field_out_of_use(user_client, w):
    assert user_client.post(f"/needs/{w.blank.id}/field", data={"field_id": str(w.off.id)}).status_code == 400
    assert user_client.post("/needs/999999/field", data={"field_id": str(w.f.id)}).status_code == 404


# ---- 분야를 안 적은 니즈만 보기 ----

def test_list_of_blank_needs_matches_the_count(user_client, db, w):
    n = matching.blank_needs(db)
    assert n == 3
    for url in (f"/needs/{w.blank.id}", f"/solutions/{w.box.id}", f"/solutions/{w.none.id}"):
        assert f'<a href="/needs?field_id=none">분야를 안 적은 니즈 {n}건 보기</a>' in card(user_client.get(url).text), url
    html = user_client.get("/needs?field_id=none").text
    assert all(t in html for t in ("여름에 냉방비가", "창고 냉방비를", "회의실 예약이")) and "냉방비가 문제였어요" not in html
    assert f'action="/needs/{w.blank.id}/field"' in html and f'action="/needs/{w.odd.id}/field"' not in html


def test_press_in_the_list_comes_back_to_the_list(user_client, w):
    r = user_client.post(f"/needs/{w.blank.id}/field", data={"field_id": str(w.f.id), "back": "list"}, follow_redirects=False)
    assert r.headers["location"].startswith("/needs?field_id=none&")
    html = user_client.get(r.headers["location"]).text
    assert "분야를 적었어요" in html and "여름에 냉방비가" not in html


def test_empty_list_says_so(user_client, db, w):
    for n in (w.blank, w.other, w.odd):
        n.field_id = w.f.id
    db.commit()
    html = user_client.get("/needs?field_id=none").text
    assert 'id="blank-only"' in html and "누르면 바로 적어요" not in html
    assert "분야를 안 적은 니즈" not in card(user_client.get(f"/solutions/{w.box.id}").text)


# ---- 낱말이 비슷한 니즈 ----

def similar(html):
    found = re.search(r'id="similar-needs".*?</ul></div>', html, re.S)
    return found.group(0) if found else ""


def test_solution_card_shows_blank_needs_with_like_words(user_client, w):
    html = similar(user_client.get(f"/solutions/{w.box.id}").text)
    assert "가상병원" in html and "가상물류" in html and "겹치는 낱말" in html and "가상제조" not in html and "가상호텔" not in html
    assert "/opportunities/new?" in html and f"need_id={w.blank.id}" in html


def test_solution_without_a_field_also_gets_them(user_client, db, w):
    db.add(CustomerNeed(customer_id=w.c.id, content="버리는 양액이 아까워요"))
    db.commit()
    assert "가상제조" in similar(user_client.get(f"/solutions/{w.none.id}").text)


def test_customer_already_listed_above_is_not_repeated(user_client, db, w):
    db.add(CustomerNeed(customer_id=w.a.id, content="병동이 더워요", field_id=w.f.id))
    db.commit()
    html = similar(user_client.get(f"/solutions/{w.box.id}").text)
    assert "가상병원" not in html and "가상물류" in html


def test_need_card_shows_other_customers(user_client, db, w):
    assert "가상물류" in similar(user_client.get(f"/needs/{w.blank.id}").text)
    w.blank.field_id = w.f.id
    db.commit()
    assert "가상물류" in similar(user_client.get(f"/needs/{w.blank.id}").text)
    w.other.field_id = w.f.id  # 분야가 있으면 "같은 분야" 목록이 이미 보인다
    db.commit()
    assert similar(user_client.get(f"/needs/{w.blank.id}").text) == ""


def test_closed_need_and_held_solution_get_nothing(user_client, db, w):
    assert similar(user_client.get(f"/needs/{w.done.id}").text) == ""
    w.box.stage = "hold"
    db.commit()
    assert similar(user_client.get(f"/solutions/{w.box.id}").text) == ""


def test_hidden_activity_does_not_change_the_list(app, db, w):
    """남의 팀 활동에서 이 솔루션을 이야기한 고객이라고 목록에서 빠지면 그 활동이 있다는 것을 짐작하게 된다."""
    me, you = make_user(db, "me"), make_user(db, "you")
    me.team_id, you.team_id = _team(db, "가상 1팀").id, _team(db, "가상 2팀").id
    db.commit()  # 기록의 팀은 만든 사람의 그때 팀이다
    act = Activity(raw_text="원문", title="가상 미팅", created_by_id=you.id)
    act.customers, act.solutions = [w.a], [w.box]
    db.add(act)
    db.commit()
    assert act.team_id == you.team_id
    assert "가상병원" in similar(_login(app, "me").get(f"/solutions/{w.box.id}").text)
    assert "가상병원" not in similar(_login(app, "you").get(f"/solutions/{w.box.id}").text)


def test_query_count_does_not_grow(db, w):
    user = db.query(User).first()

    def count():
        db.expire_all()
        need, box = db.get(CustomerNeed, w.blank.id), db.get(Solution, w.box.id)
        _ = need.content, box.name, box.field.name
        with queries(db) as seen:
            fields = need_fields.Fields(db)
            for _i in range(50):
                fields.suggest(need.content)
            need_fields.for_need(db, need)
            need_fields.for_solution(db, user, box)
        return len(seen)

    before = count()
    many = [Customer(name=f"가상고객{i}") for i in range(400)]
    db.add_all(many)
    db.flush()
    db.add_all(CustomerNeed(customer_id=c.id, content=f"{i}호기 냉방비가 커요", field_id=w.f.id if i % 3 == 0 else None) for i, c in enumerate(many))
    db.commit()
    assert count() == before
    rows, total = need_fields.for_need(db, db.get(CustomerNeed, w.blank.id))
    assert len(rows) == need_fields.SHOWN and total > 250
