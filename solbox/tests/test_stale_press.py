"""옛 화면에서 누른 버튼 (2027-01-01): 그 사이 동료가 바꾼 단계를 되돌리지 않는다, 되돌리기는 내가 이은 것만 푼다, 확정한 뒤에도 연결하지 않은 고객 이름을 알린다.
이름은 모두 지어낸 것이다."""
import re
from pathlib import Path

import pytest

from app.models import BM, Activity, Contact, CustomerNeed, CustomerNeedChange, LinkChange, Opportunity, Report, ReportPlanItem, Solution
from tests.conftest import make_user, nloc
from tests.test_activity_attach import _activity, _attach
from tests.test_next_step_screens import _fields, _opp, world  # noqa: F401  (world 는 고정 장치)
from tests.test_report_routes import W2, _form_rev, _report
from tests.test_team_visibility import _login

APP = Path(__file__).resolve().parents[1] / "app"


# ---- 단계 ----

def _bm(stage="idea"):
    return BM(name="가상 신규 사업", kind="new", dev_stage=stage, summary="한 줄")


CASES = [  # (만들기, 주소, 칸, 화면이 본 단계, 동료가 옮긴 단계, 누른 단계)
    (_bm, "bms", "dev_stage", "idea", "pilot", "review"),
    (lambda: Solution(name="가상 솔루션", stage="intake"), "solutions", "stage", "intake", "survey", "tapping"),
    (lambda: Opportunity(name="가상 영업기회", stage="discovery"), "opportunities", "stage", "discovery", "negotiating", "proposing"),
]


@pytest.fixture(params=CASES, ids=["bm", "solution", "opportunity"])
def case(request, world, db):
    make, path, field, seen, moved, wanted = request.param
    obj = make()
    if path == "opportunities":
        obj.customer_id = world["customer"].id
        obj.created_by_id = obj.owner_user_id = world["hana"].id
    db.add(obj)
    db.commit()
    return obj, f"/{path}/{obj.id}", field, seen, moved, wanted


def _press(world, url, stage, seen=None, **kw):
    return world["me"].post(f"{url}/stage", data={"stage": stage, **({"seen": seen} if seen is not None else {}), **kw}, follow_redirects=False)


def test_old_screen_does_not_move_the_stage_back(world, db, case):
    obj, url, field, seen, moved, wanted = case
    setattr(obj, field, moved)
    db.commit()
    r = _press(world, url, wanted, seen)
    assert nloc(r) == f"{url}?notice=stage_moved"
    db.expire_all()
    assert getattr(obj, field) == moved
    assert "그 사이 단계가 바뀌어 옮기지 않았어요" in world["me"].get(r.headers["location"]).text


def test_current_screen_moves_and_same_stage_is_fine(world, db, case):
    obj, url, field, seen, moved, wanted = case
    assert "stage_moved" not in nloc(_press(world, url, wanted, seen))
    db.expire_all()
    assert getattr(obj, field) == wanted
    assert "stage_moved" not in nloc(_press(world, url, wanted, seen))  # 동료가 같은 단계로 이미 옮겼다: 바꿀 것이 없다
    assert "stage_moved" not in nloc(_press(world, url, moved))  # 본 단계를 보내지 않는 옛 화면은 전과 같다


def test_every_stage_button_sends_what_the_screen_saw(world, db, case):
    obj, url, field, seen, *_ = case
    forms = re.findall(r'<form[^>]*action="%s/stage".*?</form>' % url, world["me"].get(url).text, re.S)
    assert forms and all(f'name="seen" value="{seen}"' in f for f in forms)


def test_undo_from_an_old_screen_is_refused(world, db, case):
    obj, url, field, seen, moved, wanted = case
    r = _press(world, url, wanted, seen)
    page = world["me"].get(r.headers["location"]).text
    undo = re.search(r'<form[^>]*class="stage-undo".*?</form>', page, re.S)
    if "/bms/" in url:  # 신규 사업에는 단계 되돌리기가 없다
        assert undo is None
        return
    assert f'name="seen" value="{wanted}"' in undo.group(0)
    setattr(obj, field, moved)
    db.commit()
    assert "stage_moved" in nloc(_press(world, url, seen, wanted, undo="1"))
    db.expire_all()
    assert getattr(obj, field) == moved


def test_new_business_without_a_stage(world, db):
    bm = _bm(None)
    db.add(bm)
    db.commit()
    assert 'name="seen" value="-"' in world["me"].get(f"/bms/{bm.id}").text
    assert "bm_dev_stage.review" in nloc(_press(world, f"/bms/{bm.id}", "review", "-"))
    assert "stage_moved" in nloc(_press(world, f"/bms/{bm.id}", "pilot", "-"))


def test_old_screen_does_not_open_the_close_page(world, db):
    o = _opp(db, world)
    old, o.stage = o.stage, "negotiating"
    db.commit()
    assert nloc(_press(world, f"/opportunities/{o.id}", "lost", old)).endswith("notice=stage_moved")
    assert "/close?to=lost" in _press(world, f"/opportunities/{o.id}", "lost", "negotiating").headers["location"]


def test_board_sends_the_stage_it_showed(world, db):
    o = _opp(db, world)
    page = world["me"].get("/opportunities?view=board").text
    form = re.search(r'<form[^>]*action="/opportunities/%d/stage".*?</form>' % o.id, page, re.S).group(0)
    assert f'name="seen" value="{o.stage}"' in form
    assert '["seen", fromStage]' in (APP / "static" / "app.js").read_text(encoding="utf-8")
    old, o.stage = o.stage, "negotiating"
    db.commit()
    loc = nloc(_press(world, f"/opportunities/{o.id}", "proposing", old, back="board"))
    assert "view=board" in loc and "stage_moved" in loc


# ---- 붙이기 되돌리기 ----

@pytest.fixture
def mate(app, db, world):
    who = make_user(db, "mate")
    who.team_id = world["hana"].team_id
    db.commit()
    return _login(app, "mate")


def _attached(world, db, *needs):
    cid = world["customer"].id
    o = _opp(db, world)
    a = _activity(db, world, *[(cid, n) for n in needs])
    kim = Contact(name="김하나", customer_id=cid)
    db.add(kim)
    a.contacts = [kim]
    db.commit()
    r = _attach(world, a, o.id)
    page = world["me"].get(r.headers["location"]).text
    return a, o, _fields(page, f"/activities/{a.id}/attach/undo"), r.headers["location"]


def _undo(client, a, value):
    return client.post(f"/activities/{a.id}/attach/undo", data=value, follow_redirects=False)


def test_old_screen_does_not_undo_what_a_colleague_linked(world, db, mate):
    a, o, value, url = _attached(world, db, "전기료", "주차 관제")
    assert "need_attach_undone" in nloc(_undo(world["me"], a, value))
    r = mate.post(f"/activities/{a.id}/attach", data={"opportunity_id": str(o.id)}, follow_redirects=False)
    assert "need_attached.2" in nloc(r)
    assert "attach/undo" not in world["me"].get(url).text  # 옛 주소를 다시 열어도 되돌리기가 없다
    r = _undo(world["me"], a, value)
    assert "need_attach_undo_gone" in nloc(r) and "되돌리지 않았어요" in world["me"].get(r.headers["location"]).text
    db.expire_all()
    assert a.opportunities == [o] and {n.opportunity_id for n in a.needs} == {o.id} and len(o.contacts) == 1


def test_a_colleague_cannot_undo_mine_with_the_same_value(world, db, mate):
    a, o, value, _ = _attached(world, db, "전기료")
    assert "need_attach_undo_gone" in nloc(_undo(mate, a, value))
    db.expire_all()
    assert a.opportunities == [o] and a.needs[0].opportunity_id == o.id


def test_only_my_part_is_undone(world, db, mate):
    """니즈 둘 가운데 하나를 동료가 풀었다가 다시 묶었다: 내 것만 풀린다."""
    a, o, value, _ = _attached(world, db, "전기료", "주차 관제")
    mine, theirs = a.needs
    who = db.query(LinkChange.changed_by_id).order_by(LinkChange.id.desc()).first()[0]
    from app.models import User

    other = db.query(User).filter_by(username="mate").one().id
    assert who == world["hana"].id
    db.add_all([CustomerNeedChange(need_id=theirs.id, field="opportunity_id", old_value=str(o.id), new_value="", changed_by_id=other),
                CustomerNeedChange(need_id=theirs.id, field="opportunity_id", old_value="", new_value=str(o.id), changed_by_id=other)])
    db.commit()
    assert "need_attach_undone" in nloc(_undo(world["me"], a, value))
    db.expire_all()
    assert mine.opportunity_id is None and theirs.opportunity_id == o.id and a.opportunities == []


def test_record_only_link_follows_the_same_rule(world, db, mate):
    o = _opp(db, world)
    a = _activity(db, world)
    r = _attach(world, a, o.id)
    assert "record_attached" in nloc(r)
    value = _fields(world["me"].get(r.headers["location"]).text, f"/activities/{a.id}/attach/undo")
    assert "need_attach_undo_gone" in nloc(_undo(mate, a, value))
    assert "need_attach_undone" in nloc(_undo(world["me"], a, value))
    db.expire_all()
    assert db.get(Activity, a.id).opportunities == []


# ---- 업무 보고: 확정 뒤 알림 ----

@pytest.mark.parametrize("path,step", [("plan", "plan"), ("quick", "overview")])
def test_confirm_tells_names_that_were_not_linked(user_client, db, path, step):
    for name, code in (("없는 고객", "report_confirmed_unlinked"), ("", "report_confirmed")):
        rep = _report(db, W2)
        data = {"_rev": _form_rev(user_client.get(f"/reports/{rep.id}?step={step}").text, f"/reports/{rep.id}/{path}"), "pi_id": [""], "pi_task": ["가상 할 일"],
                "pi_owner": [""], "pi_due": [""], "pi_note": [""], "pi_customer": [name], "act": "confirm"}
        r = user_client.post(f"/reports/{rep.id}/{path}", data=data, follow_redirects=False)
        assert nloc(r) == f"/reports/{rep.id}?step=files&notice={code}"
        assert ("고객 이름은 연결하지 않았어요" in user_client.get(r.headers["location"]).text) == bool(name)
        db.expire_all()
        assert db.get(Report, rep.id).status == "confirmed" and db.query(ReportPlanItem).filter_by(report_id=rep.id).one().customer_id is None
        db.delete(db.get(Report, rep.id))
        db.commit()


def test_needs_of_other_records_are_not_touched(world, db):
    a, o, value, _ = _attached(world, db, "전기료")
    n = CustomerNeed(customer_id=world["customer"].id, content="다른 니즈", opportunity_id=o.id, status="reviewing")
    db.add(n)
    db.commit()
    _undo(world["me"], a, value)
    db.expire_all()
    assert n.opportunity_id == o.id
