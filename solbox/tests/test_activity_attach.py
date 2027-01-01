"""활동 기록을 영업기회에 한 번에 붙이기 (직관성 개선 2027-01-01, app/activity_attach.py). 이름은 모두 지어낸 것이다."""
import re
from datetime import date

import pytest
from sqlalchemy import select

from app import activity_attach
from app.activity_attach import Attached
from app.models import Activity, Contact, Customer, CustomerNeed, FollowUp, Opportunity
from tests.conftest import nloc
from tests.test_next_step_screens import _blue, _fields, _opp, _strip, _text, world  # noqa: F401  (world 는 고정 장치)


def _activity(db, w, *needs, by="hana", **kw):
    a = Activity(kind="meeting", date=date(2027, 1, 1), title="첫 만남", raw_text="메모", created_by_id=w[by].id, **kw)
    a.customers = [w["customer"]]
    a.needs = [CustomerNeed(position=i, customer_id=c, content=text) for i, (c, text) in enumerate(needs)]
    db.add(a)
    db.commit()
    return a


def _page(w, a):
    r = w["me"].get(f"/activities/{a.id}")
    assert r.status_code == 200
    return r.text


def _attach(w, a, opp_id):
    return w["me"].post(f"/activities/{a.id}/attach", data={"opportunity_id": str(opp_id)}, follow_redirects=False)


def test_one_press_links_the_record_and_all_its_needs_and_undo_puts_everything_back(world, db):
    cid = world["customer"].id
    o = _opp(db, world)
    a = _activity(db, world, (cid, "전기료"), (cid, "주차 관제"))
    a.needs[1].status = "reviewing"
    kim = Contact(name="김하나", customer_id=cid)
    db.add(kim)
    a.contacts = [kim]
    db.commit()
    before = [n.status for n in a.needs]
    page = _page(world, a)
    assert "니즈 2건을" in _strip(page) and "가나시 태양광" in _strip(page) and _blue(page) == [("button", "")]
    r = _attach(world, a, o.id)
    assert nloc(r).startswith(f"/activities/{a.id}?attached=") and "need_attached.2" in nloc(r)
    db.expire_all()
    assert a.opportunities == [o] and [n.opportunity_id for n in a.needs] == [o.id, o.id] and o.contacts == [kim]
    page = world["me"].get(r.headers["location"]).text
    assert "니즈 2건을 영업기회에 붙였어요." in page and ">되돌리기</button>" in page and _blue(page) == [("a", f"/opportunities/{o.id}")]
    undo = _fields(page, f"/activities/{a.id}/attach/undo")
    r = world["me"].post(f"/activities/{a.id}/attach/undo", data=undo, follow_redirects=False)
    assert "need_attach_undone" in nloc(r)
    db.expire_all()
    assert a.opportunities == [] and o.contacts == [] and [n.opportunity_id for n in a.needs] == [None, None]
    assert [n.status for n in a.needs] == ["new" if s in ("", None, "new") else s for s in before]
    r = world["me"].post(f"/activities/{a.id}/attach/undo", data=undo, follow_redirects=False)
    assert "need_attach_undo_gone" in nloc(r)


def test_undo_leaves_what_was_linked_before(world, db):
    cid = world["customer"].id
    o = _opp(db, world)
    a = _activity(db, world, (cid, "먼저 묶은 것"), (cid, "새 것"))
    a.opportunities = [o]
    a.needs[0].opportunity_id = o.id
    db.commit()
    r = _attach(world, a, o.id)
    page = world["me"].get(r.headers["location"]).text
    world["me"].post(f"/activities/{a.id}/attach/undo", data=_fields(page, f"/activities/{a.id}/attach/undo"))
    db.expire_all()
    assert a.opportunities == [o] and [n.opportunity_id for n in a.needs] == [o.id, None]


def test_two_open_opportunities_are_asked_and_the_next_customer_follows(world, db):
    cid, other = world["customer"].id, Customer(name="다라시")
    db.add(other)
    db.commit()
    first, second = _opp(db, world), _opp(db, world, name="가나시 관제")
    done = _opp(db, world, name="끝난 건", stage="won")
    a = _activity(db, world, (cid, "전기료"), (other.id, "다른 고객 것"), (cid, "주차 관제"))
    page = _page(world, a)
    strip = _strip(page)
    assert "니즈 2건을 어느 영업기회에 붙일까요?" in _text(strip) and strip.count("<option") == 2 and done.name not in strip
    assert len(_blue(page)) == 1
    _attach(world, a, first.id)
    db.expire_all()
    assert [n.opportunity_id for n in a.needs] == [first.id, None, first.id] and second.activities == []
    assert "need_id=" + str(a.needs[1].id) in _strip(_page(world, a)) and "니즈가 1건" in _strip(_page(world, a))


@pytest.mark.parametrize("case", ["other_team", "other_customer", "closed", "none", "junk"])
def test_only_offered_opportunities_are_accepted(world, db, case):
    cid = world["customer"].id
    a = _activity(db, world, (cid, "전기료"))
    if case == "other_team":
        target = _opp(db, world, by="sechan", name="비밀 사업").id
    elif case == "other_customer":
        c = Customer(name="다라시")
        db.add(c)
        db.commit()
        target = _opp(db, world, customer_id=c.id).id
    elif case == "closed":
        target = _opp(db, world, stage="lost").id
    else:
        target = {"none": 9999, "junk": "abc"}[case]
    page = _page(world, a)
    assert "비밀 사업" not in page and "붙이기" not in _strip(page) and "영업기회 만들기" in _strip(page)
    r = _attach(world, a, target)
    assert "need_attach_gone" in nloc(r) and "비밀 사업" not in world["me"].get(r.headers["location"]).text
    db.expire_all()
    assert a.opportunities == [] and a.needs[0].opportunity_id is None


def test_other_team_cannot_reach_the_record_or_undo_with_its_number(world, db):
    cid = world["customer"].id
    mine, secret = _activity(db, world, (cid, "전기료")), _opp(db, world, by="sechan", name="비밀 사업")
    assert world["other"].post(f"/activities/{mine.id}/attach", data={"opportunity_id": str(secret.id)}, follow_redirects=False).status_code == 404
    mine.needs[0].opportunity_id = secret.id  # 볼 수 없는 영업기회에 묶여 있다
    db.commit()
    page = world["me"].get(f"/activities/{mine.id}?attached={secret.id}.0.{mine.needs[0].id}..&notice=need_attached.1").text
    assert "비밀 사업" not in page and "attach/undo" not in page and f"/opportunities/{secret.id}" not in page
    r = world["me"].post(f"/activities/{mine.id}/attach/undo", data={"attached": f"{secret.id}.0.{mine.needs[0].id}.."}, follow_redirects=False)
    assert "need_attach_undo_gone" in nloc(r)
    db.expire_all()
    assert mine.needs[0].opportunity_id == secret.id


@pytest.mark.parametrize("needs", [True, False])
def test_minutes_waiting_for_review_cannot_be_attached(world, db, needs):
    """확인 전 회의록은 띠에도 없고, 주소를 바로 불러도 이어지지 않는다. 확인한 뒤에는 된다."""
    o = _opp(db, world)
    a = _activity(db, world, *([(world["customer"].id, "전기료")] if needs else []), review_state="pending")
    assert "붙이기" not in _strip(_page(world, a))
    assert "need_attach_gone" in nloc(_attach(world, a, o.id))
    db.expire_all()
    assert a.opportunities == [] and all(n.opportunity_id is None for n in a.needs)
    a.review_state = "done"
    db.commit()
    assert "attached" in nloc(_attach(world, a, o.id))


def test_a_colleague_who_linked_first_wins(world, db, monkeypatch):
    cid = world["customer"].id
    o, theirs = _opp(db, world), _opp(db, world, name="동료가 먼저")
    a = _activity(db, world, (cid, "전기료"))
    real = activity_attach.guards.touch
    state = {"done": False}

    def touch(obj, user=None):
        if not state["done"]:  # 고르고 저장하는 사이 다른 사람이 같은 니즈를 묶었다
            state["done"] = True
            db.get(CustomerNeed, a.needs[0].id).opportunity_id = theirs.id
            db.commit()
        real(obj, user)

    monkeypatch.setattr(activity_attach.guards, "touch", touch)
    r = _attach(world, a, o.id)
    assert "need_attach_gone" in nloc(r)
    db.expire_all()
    assert a.needs[0].opportunity_id == theirs.id and a.opportunities == []


def test_strip_always_says_what_is_next(world, db):
    cid = world["customer"].id
    a = _activity(db, world)
    assert "더 할 일은 없어요" in _strip(_page(world, a)) and _blue(_page(world, a)) == []
    a.follow_ups = [FollowUp(task="견적 보내기", position=0)]
    db.commit()
    page = _page(world, a)
    assert "견적 보내기" in _strip(page) and _blue(page) == [("button", "")] and "내 담당으로 받기" in _strip(page) and page.count("견적 보내기") == _strip(page).count("견적 보내기")  # 띠가 말한 할 일은 아래에 다시 적지 않는다 (새 모양 2027-01-01)
    a.needs = [CustomerNeed(position=0, customer_name="모르는 곳", content="이름만 적은 니즈")]
    db.commit()
    assert 'id="ns-customer"' in _strip(_page(world, a)) and "모르는 곳" in _strip(_page(world, a))  # 띠 안에서 고객을 고른다
    a.needs, a.follow_ups = [], []
    o = _opp(db, world)
    db.commit()
    assert "이 기록을" in _strip(_page(world, a)) and _blue(_page(world, a)) == [("button", "")]
    r = _attach(world, a, o.id)
    assert "record_attached" in nloc(r)
    db.expire_all()
    assert a.opportunities == [o] and _blue(_page(world, a)) == [("a", f"/opportunities/{o.id}")]


def test_making_a_new_opportunity_carries_every_need_of_that_customer(world, db):
    cid, other = world["customer"].id, Customer(name="다라시")
    db.add(other)
    db.commit()
    a = _activity(db, world, (cid, "전기료 줄이기"), (cid, "주차 관제"), (other.id, "다른 고객 것"))
    ids = [n.id for n in a.needs]
    [(kind, href)] = _blue(_page(world, a))
    assert href == f"/opportunities/new?customer_id={cid}&need_id={ids[0]}&need_id={ids[1]}"
    f = _fields(world["me"].get(href + f"&need_id={ids[2]}&need_id=abc").text, "/opportunities")  # 다른 고객의 니즈와 숫자가 아닌 값은 버린다
    assert f["need_ids"] == [str(ids[0]), str(ids[1])] and f["name"] == ["전기료 줄이기"]
    world["me"].post("/opportunities", data=f)
    db.expire_all()
    made = db.scalar(select(Opportunity))
    assert [n.opportunity_id for n in a.needs] == [made.id, made.id, None]


def test_detail_keeps_empty_cards_out_and_raw_text_folded(world, db):
    page = _page(world, _activity(db, world))
    main = page.split('<div class="dmain">')[1].split('<section class="card key-info"')[0]
    assert "후속 조치가 없어요" not in page and "<section" not in main and re.search(r'<details class="[^"]*raw-fold">\s*<summary>원문과 파일', page)


@pytest.mark.parametrize("raw", ["", "1", "1.1.2.3", "a.1...", "0.1...", "1-2.1...", "1.1.-1-x..", "1.1." + "9" * 30 + "..", "1.1...." ])
def test_bad_undo_values_are_ignored(raw):
    assert Attached.read(raw) is None


def test_undo_value_round_trip():
    x = Attached(3, True, (4, 5), (5,), ())
    assert Attached.read(x.text()) == x
