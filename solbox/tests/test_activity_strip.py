"""활동 상세의 "끝냈어요"와 "고객 고르기", AI 초안이 미리 고르는 영업기회 (직관성 개선 2027-01-01). 이름은 모두 지어낸 것이다."""
import json
import re
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app import activity_attach, follow_ups as fu_lib, ui
from app.models import Activity, AIJob, Customer, CustomerNeed, FollowUp, Opportunity, Partner
from tests.conftest import nloc
from tests.test_next_step_screens import _blue, _fields, _opp, _strip, world  # noqa: F401  (world 는 고정 장치)

TODAY = date.today()


def _record(db, w, tasks=(), needs=(), customers=(), **kw):
    a = Activity(kind="meeting", date=TODAY, title="첫 만남", raw_text="메모", created_by_id=w["hana"].id, **kw)
    a.customers = list(customers)
    a.follow_ups = [FollowUp(position=i, task=t, due=d) for i, (t, d) in enumerate(tasks)]
    a.needs = [CustomerNeed(position=i, customer_name=n, content=t) for i, (n, t) in enumerate(needs)]
    db.add(a)
    db.commit()
    return a


def _page(w, a, tail=""):
    r = w["me"].get(f"/activities/{a.id}{tail}")
    assert r.status_code == 200
    return r.text


# ---- 완료 ----

def test_strip_finishes_the_most_urgent_task_and_can_be_undone(world, db):
    a = _record(db, world, [("자료 정리", None), ("견적 보내기", TODAY - timedelta(days=3)), ("전화하기", TODAY + timedelta(days=2))], customers=[world["customer"]])
    for f in a.follow_ups:
        f.owner_user_id = world["hana"].id
    db.commit()
    page = _page(world, a)
    assert "견적 보내기" in _strip(page) and "3일 지났어요" in _strip(page) and "할 일이 3건 남았어요" in _strip(page)
    f = a.follow_ups[1]
    send = _fields(page, f"/follow-ups/{f.id}/toggle")
    assert _blue(page) == [("button", "")]
    here = {"referer": f"http://testserver/activities/{a.id}"}
    r = world["me"].post(f"/follow-ups/{f.id}/toggle", data=send | {"done": "1"}, headers=here, follow_redirects=False)
    assert re.sub(r"(fu_toggled=\d+)\.\d+\.\d{20}", r"\1", r.headers["location"]) == f"/activities/{a.id}?fu_toggled={f.id}"  # 번호 뒤에는 누가 언제 끝냈는지
    page = world["me"].get(r.headers["location"]).text
    assert "</b> 끝냈어요. 다음 할 일: " in page and ">되돌리기</button>" in page and "전화하기" in _strip(page) and "할 일이 2건 남았어요" in _strip(page)
    world["me"].post(f"/follow-ups/{f.id}/toggle", data={"done": "1"}, headers=here)  # 옛 화면에서 한 번 더 눌러도 남은 일로 돌아가지 않는다
    db.expire_all()
    assert f.done
    r = world["me"].post(f"/follow-ups/{f.id}/toggle", data={"undo": "1", "seen": fu_lib.done_mark(f)}, headers={"referer": "http://testserver" + r.headers["location"]}, follow_redirects=False)
    db.expire_all()
    assert not f.done and "되돌렸어요" in world["me"].get(r.headers["location"]).text


def test_task_without_an_owner_is_taken_first(world, db):
    """담당이 없는 일: 띠는 "내 담당으로 받기" 를 권하고, 받으면 같은 일의 "끝냈어요" 로 바뀐다. 그 화면에 남고 되돌릴 수 있다. 아래 줄에 같은 버튼이 또 없다."""
    a = _record(db, world, [("견적 보내기", TODAY - timedelta(days=3)), ("자료 정리", None)], customers=[world["customer"]])
    f, url = a.follow_ups[0], f"/activities/{a.id}"
    page = _page(world, a)
    strip = _strip(page)
    assert "담당 없음 · 3일 지났어요" in strip and ">내 담당으로 받기</button>" in strip and "끝냈어요" not in strip and _blue(page) == [("button", "")]
    assert page.count(f'name="ids" value="{f.id}"') == 1 and f"/follow-ups/{f.id}/mine" not in page  # 이 일을 받는 버튼은 화면에 하나
    assert "내 담당으로" in page.split(f'id="fu-{a.follow_ups[1].id}"', 1)[1].split("</li>", 1)[0]
    send = {"ids": str(f.id), "action": "mine", "unowned": "1"}
    assert all(f'name="{k}" value="{v}"' in strip for k, v in send.items())
    r = world["me"].post("/follow-ups/bulk", data=send, headers={"referer": f"http://testserver{url}?notice=saved"}, follow_redirects=False)
    assert r.headers["location"].startswith(f"{url}?") and "fu_mine_n.1" in r.headers["location"]
    page = world["me"].get(r.headers["location"]).text
    assert "내 담당으로 받았어요." in page and ">되돌리기</button>" in page and ">끝냈어요</button>" in _strip(page) and "견적 보내기" in _strip(page)
    world["me"].post("/follow-ups/bulk", data={"ids": str(f.id), "blank": str(f.id), "action": "unmine"}, headers={"referer": f"http://testserver{url}"})
    db.expire_all()
    assert (f.owner, f.owner_user_id) == ("", None)


def test_my_task_is_said_before_one_without_an_owner_and_a_taken_one_is_kept(world, db):
    a = _record(db, world, [("담당 없는 급한 일", TODAY - timedelta(days=5)), ("내 일", TODAY + timedelta(days=3))], customers=[world["customer"]])
    a.follow_ups[1].owner_user_id = world["hana"].id
    db.commit()
    assert "내 일" in _strip(_page(world, a)) and ">끝냈어요</button>" in _strip(_page(world, a))
    f = a.follow_ups[0]
    f.owner_user_id = world["sechan"].id  # 화면을 연 뒤에 다른 사람이 받았다 (담당 글은 비어 있어도 그 사람 것이다)
    db.commit()
    r = world["me"].post("/follow-ups/bulk", data={"ids": str(f.id), "action": "mine", "unowned": "1"}, headers={"referer": f"http://testserver/activities/{a.id}"}, follow_redirects=False)
    db.expire_all()
    assert f.owner_user_id == world["sechan"].id and "fu_mine_part.0.1" in r.headers["location"]
    a.follow_ups[1].done = True
    db.commit()
    assert "다른 사람 담당" in _strip(_page(world, a)) and "내 담당으로" not in _page(world, a)


def test_undo_always_means_left_to_do(world, db):
    """되돌리기는 두 번 눌러도, 그 사이 누가 먼저 되돌렸어도 남은 일로 둔다. 남은 일로 돌린 알림에는 되돌리기가 없다."""
    a = _record(db, world, [("견적 보내기", TODAY)], customers=[world["customer"]])
    f, here = a.follow_ups[0], {"referer": "http://testserver/follow-ups"}
    world["me"].post(f"/follow-ups/{f.id}/toggle", data={"done": "1"}, headers=here)
    db.expire_all()
    seen = fu_lib.done_mark(f)
    for _ in range(2):
        world["me"].post(f"/follow-ups/{f.id}/toggle", data={"undo": "1", "seen": seen}, headers=here)
        db.expire_all()
        assert f.done is False
    page = world["me"].get(f"/follow-ups?fu_toggled={f.id}").text
    assert "다시 남은 일이에요" in page and ">되돌리기</button>" not in page


def test_customer_picked_meanwhile_is_kept(world, db, monkeypatch):
    """고객을 고르는 사이 다른 사람이 정했으면 그대로 두고, 적은 새 고객도 만들지 않는다."""
    from app.routers import activities as route

    a, other, read = _record(db, world), Customer(name="먼저 정한 고객"), route.new_customer.read
    db.add(other)
    db.commit()

    def meanwhile(*args, **kw):
        out = read(*args, **kw)
        db.expire_all()
        a.customers.append(other)
        db.commit()
        return out

    monkeypatch.setattr(route.new_customer, "read", meanwhile)
    r = world["me"].post(f"/activities/{a.id}/customer", data={"customer_id": "new", "new_customer": "새봄물산", "new_customer_seen": "새봄물산"}, follow_redirects=False)
    assert "activity_customer_gone" in nloc(r)
    db.expire_all()
    assert a.customers == [other] and db.scalar(select(Customer).where(Customer.name == "새봄물산")) is None


def test_another_records_task_is_not_announced(world, db):
    a, b = _record(db, world, customers=[world["customer"]]), _record(db, world, [("남의 할 일", None)], customers=[world["customer"]])
    assert "표시했어요" not in _page(world, a, f"?fu_toggled={b.follow_ups[0].id}")


def test_strip_and_list_name_the_same_day_alike(world, db):
    """내일 할 일: 띠는 "1월 2일까지", 아래 목록은 "내일" 이라고 적어 다른 날처럼 보였다."""
    for due, said in ((TODAY, "오늘"), (TODAY + timedelta(days=1), "내일"), (TODAY + timedelta(days=9), ui.short_date(TODAY + timedelta(days=9), TODAY))):
        page = _page(world, _record(db, world, [("견적 보내기", due), ("전화하기", due)], customers=[world["customer"]]))
        assert f"{said}까지" in _strip(page) and re.search(rf'<span class="(todo-)?due[^"]*"[^>]*>{said}</span>', page), said


def test_open_task_does_not_hide_the_opportunity(world, db):
    o = _opp(db, world)
    a = _record(db, world, [("견적 보내기", TODAY)], customers=[world["customer"]])
    page = _page(world, a)
    assert "오늘까지" in _strip(page) and "영업기회에 붙이기" in _strip(page)
    assert _fields(page, f"/activities/{a.id}/attach")["opportunity_id"] == [str(o.id)]


# ---- 고객 고르기 ----

def test_record_without_a_customer_asks_and_one_choice_settles_it(world, db):
    _opp(db, world)
    a = _record(db, world)
    page = _page(world, a)
    assert "어느 고객의 이야기인지 골라요<" in _strip(page) and "그대로 두어도 돼요" in _strip(page)
    r = world["me"].post(f"/activities/{a.id}/customer", data={"customer_id": str(world["customer"].id)}, follow_redirects=False)
    assert "activity_customer" in nloc(r)
    db.expire_all()
    assert a.customers == [world["customer"]]
    page = world["me"].get(r.headers["location"]).text
    assert "고객을 정했어요." in page and "붙여요" in _strip(page)  # 이어서 영업기회로


def test_new_customer_is_made_in_place_and_same_named_needs_follow(world, db):
    a = _record(db, world, needs=[("새봄물산", "전기료"), ("", "주차"), ("다른곳", "난방")])
    page = _page(world, a, "?do=customer")
    assert re.search(r'<details class="ns-form" id="ns-customer" open>', page) and 'value="새봄물산"' in page  # 적힌 이름이 채워져 있다
    send = {"customer_id": "new", "new_customer": "새봄물산", "new_customer_seen": "새봄물산"}
    world["me"].post(f"/activities/{a.id}/customer", data=send)
    db.expire_all()
    made = db.scalar(select(Customer).where(Customer.name == "새봄물산"))
    assert made in a.customers and [n.customer_id for n in a.needs] == [made.id, made.id, None] and a.needs[1].customer_name == "새봄물산"
    assert db.query(Customer).filter(Customer.name == "새봄물산").count() == 1


@pytest.mark.parametrize("send", [{}, {"customer_id": "999999"}, {"customer_id": "글"}, {"customer_id": "new", "new_customer": " "}])
def test_bad_choice_is_asked_again_and_changes_nothing(world, db, send):
    a = _record(db, world)
    r = world["me"].post(f"/activities/{a.id}/customer", data=send)
    assert r.status_code == 400 and 'id="ns-customer" open' in r.text and "field-err" in r.text
    db.expire_all()
    assert a.customers == []


def test_customer_already_set_is_not_changed_by_an_old_screen(world, db):
    a = _record(db, world, customers=[world["customer"]])
    other = Customer(name="다른곳")
    db.add(other)
    db.commit()
    r = world["me"].post(f"/activities/{a.id}/customer", data={"customer_id": str(other.id)}, follow_redirects=False)
    assert "activity_customer_gone" in nloc(r)
    db.expire_all()
    assert a.customers == [world["customer"]]


def test_partner_talk_team_chat_and_unread_minutes_do_not_ask(world, db):
    p = Partner(name="가온기술")
    for a in (_record(db, world, partners=[p]), _record(db, world, from_team_chat=True), _record(db, world, review_state="pending")):
        assert not activity_attach.no_customer(a) and "어느 고객의" not in _page(world, a)
        r = world["me"].post(f"/activities/{a.id}/customer", data={"customer_id": str(world["customer"].id)}, follow_redirects=False)
        assert "activity_customer_gone" in nloc(r)
        db.expire_all()
        assert a.customers == []


def test_other_team_cannot_set_the_customer(world, db):
    a = _record(db, world, team_id=world["hana"].team_id)
    r = world["other"].post(f"/activities/{a.id}/customer", data={"customer_id": str(world["customer"].id)}, follow_redirects=False)
    db.expire_all()
    assert r.status_code == 404 and a.customers == []


# ---- AI 초안 ----

def _draft(db, w, customer="가나시"):
    found = {"solutions": [], "customers": [customer], "projects": [], "partners": []}
    result = {"title": "미팅", "kind": "meeting", "date": TODAY.isoformat(), "summary": ["만남"], "attendees": [], "discussions": [], "decisions": [],
              "follow_ups": [], "demand_signals": [], "mentions": found}
    j = AIJob(kind="activity_structure", status="done", requester_id=w["hana"].id, input={"raw_text": "메모"}, result=json.dumps(result, ensure_ascii=False))
    db.add(j)
    db.commit()
    page = w["me"].get(f"/activities/draft/{j.id}").text
    assert "AI가 썼어요 · 아직 확인 안 함" in page
    return page


def _open_text(page):
    """접힌 곳을 뺀 영업기회 칸."""
    box = page.split('data-field="opportunity_ids"', 1)[1].split("</fieldset>", 1)[0]
    return re.sub(r"<details.*?</details>", "", box, flags=re.S), box


def test_draft_picks_the_only_open_opportunity_and_says_so(world, db):
    o = _opp(db, world)
    lost = Opportunity(name="지난 건", customer_id=world["customer"].id, stage="lost", owner_user_id=world["hana"].id)
    db.add(lost)
    db.commit()
    page = _draft(db, world, world["customer"].name)
    shown, box = _open_text(page)
    assert re.search(rf'value="{o.id}" checked', shown) and "하나라 골라 두었어요" in page.split('data-field="opportunity_ids"', 1)[0].rsplit("<summary>", 1)[1]  # 접힌 줄에서 까닭까지 읽힌다
    assert "지난 건" not in shown and "지난 건" in box and "끝난 건" in box and not re.search(rf'value="{lost.id}" checked', box)
    assert f'name="auto_opportunity" value="{o.id}"' in page


def test_draft_does_not_pick_when_there_are_two(world, db):
    _opp(db, world)
    db.add(Opportunity(name="둘째 건", customer_id=world["customer"].id, stage="discovery", owner_user_id=world["hana"].id))
    db.commit()
    page = _draft(db, world, world["customer"].name)
    shown, _ = _open_text(page)
    assert "checked" not in shown and "둘째 건" in shown and 'name="auto_opportunity"' not in page


@pytest.mark.parametrize("same", [True, False])
def test_picked_opportunity_goes_away_when_the_customer_is_changed(world, db, same):
    o = _opp(db, world)
    other = Customer(name="다른곳")
    db.add(other)
    db.commit()
    who = world["customer"] if same else other
    world["me"].post("/activities", data={"title": "미팅", "raw_text": "메모", "customer_ids": str(who.id), "opportunity_ids": str(o.id), "auto_opportunity": str(o.id)})
    a = db.scalars(select(Activity).order_by(Activity.id.desc())).first()
    assert a.customers == [who] and a.opportunities == ([o] if same else [])


def test_a_hidden_link_gives_the_same_answer_on_screen_and_on_save(world, db):
    """볼 수 없는 영업기회에만 이어진 기록: 화면이 고객을 물었으면 저장도 받는다. 그 연결이 있다고 말하지 않는다."""
    o = _opp(db, world, by="sechan", name="옆 팀 건")
    a = _record(db, world, opportunities=[o])
    page = _page(world, a)
    assert "어느 고객의 이야기인지 골라요<" in _strip(page) and "옆 팀 건" not in page
    r = world["me"].post(f"/activities/{a.id}/customer", data={"customer_id": str(world["customer"].id)}, follow_redirects=False)
    assert nloc(r).endswith("notice=activity_customer")
    db.expire_all()
    assert a.customers == [world["customer"]] and a.opportunities == [o]
