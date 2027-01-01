"""영업기회 상세의 핵심 정보에서 바로 고치기 (2027-01-01): 예상 금액·예상 수주일·담당. 수정 화면과 같은 주소, 같은 겹침 확인과 변경 이력을 쓴다."""
import re
from datetime import date

import pytest

from app.models import CustomerNeed, Opportunity
from tests.conftest import make_user, nloc
from tests.test_next_step_screens import _blue, _opp, world  # noqa: F401

EOK = 100_000_000


def _form(html, field, cls="ki-form"):
    """그 줄의 폼을 화면이 보내는 그대로."""
    row = html.split(f'id="ki-{field}"')[1].split("</dd></div>")[0]
    form = row.split(f'class="{cls}"')[1].split("</form>")[0]
    data = {}
    for name, value in re.findall(r'<input type="[a-z]+" name="([^"]+)" value="([^"]*)"', form):
        data.setdefault(name, []).append(value)
    if "<select" in form:
        data["owner_user_id"] = re.findall(r'value="(\d+)" selected', form) or [""]
    return data


def _rich(db, w):
    o = _opp(db, w, amount=2 * EOK, expected_close=date(2027, 1, 29), memo="메모 줄", business_types="lease", next_step="견적 보내기", next_step_due=date(2099, 1, 8), won_approval_ref="품의 1")
    o.solutions = [w["solution"]]
    db.add(CustomerNeed(customer_id=o.customer_id, content="전기료를 줄이고 싶다", opportunity_id=o.id))
    db.commit()
    return o


def _all(o):
    return {c.name: getattr(o, c.name) for c in Opportunity.__table__.columns if c.name not in ("updated_at", "updated_by_id")}


@pytest.mark.parametrize("field,typed,stored", [("amount", "2.5억", 25 * EOK // 10), ("expected_close", "2027-02-10", date(2027, 2, 10)), ("owner_user_id", None, None)])
def test_only_that_value_changes_and_the_history_keeps_it(db, world, field, typed, stored):
    o = _rich(db, world)
    me, url = world["me"], f"/opportunities/{o.id}"
    if field == "owner_user_id":
        stored = make_user(db, "duri", name="최두리").id
        typed = str(stored)
    before, solutions = _all(o), [s.id for s in o.solutions]
    r = me.post(url, data={**_form(me.get(url).text, field), field: typed}, follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (303, f"{url}?did={field}#ki-{field}")
    db.expire_all()
    assert _all(o) == {**before, field: stored}  # 다른 칸, 니즈, 솔루션은 그대로
    assert [s.id for s in o.solutions] == solutions and db.query(CustomerNeed).filter_by(opportunity_id=o.id).count() == 1
    last = max(o.field_changes, key=lambda c: c.id)
    assert (last.field, last.new_value, last.changed_by_id) == (field, str(stored), world["hana"].id)
    html = me.get(f"{url}?did={field}").text  # 그 줄에서만 되돌리기를 보이고, 누르면 옛 값으로
    assert html.count("바꿨어요") == 1 and len(_blue(html)) == 1
    me.post(url, data=_form(html, field, "ki-undo"))
    db.expire_all()
    assert _all(o) == before


def test_an_old_screen_never_overwrites(db, world):
    o = _rich(db, world)
    me, url = world["me"], f"/opportunities/{o.id}"
    old = _form(me.get(url).text, "amount")
    me.post(url, data={**_form(me.get(url).text, "expected_close"), "expected_close": "2027-03-01"})
    r = me.post(url, data={**old, "amount": "9억"}, follow_redirects=False)
    db.expire_all()
    assert r.status_code == 409 and "9억" in r.text and (o.amount, o.expected_close) == (2 * EOK, date(2027, 3, 1))


def test_a_wrong_value_opens_the_edit_screen_with_what_was_typed(db, world):
    o = _rich(db, world)
    me, url = world["me"], f"/opportunities/{o.id}"
    r = me.post(url, data={**_form(me.get(url).text, "amount"), "amount": "많이"}, follow_redirects=False)
    db.expire_all()
    assert r.status_code == 400 and 'value="많이"' in r.text and o.amount == 2 * EOK


def test_nothing_changed_says_saved_and_offers_no_undo(db, world):
    o = _rich(db, world)
    me, url = world["me"], f"/opportunities/{o.id}"
    assert nloc(me.post(url, data=_form(me.get(url).text, "amount"), follow_redirects=False)) == f"{url}?notice=saved"
    for did in ("amount", "name", "zz"):  # 이력이 없거나 고치는 칸이 아니면 되돌리기도 없다
        assert "바꿨어요" not in me.get(f"{url}?did={did}").text


def test_undo_is_only_for_my_own_last_change(db, world):
    o = _rich(db, world)
    me, url = world["me"], f"/opportunities/{o.id}"
    me.post(url, data={**_form(me.get(url).text, "amount"), "amount": "3억"})
    other = make_user(db, "duri").id
    db.expire_all()
    max((c for c in o.field_changes if c.field == "amount"), key=lambda c: c.id).changed_by_id = other
    db.commit()
    assert "바꿨어요" not in me.get(f"{url}?did=amount").text


def test_without_script_the_pen_goes_to_the_edit_field(db, world):
    o = _opp(db, world)
    me, url = world["me"], f"/opportunities/{o.id}"
    html = me.get(url).text
    assert html.count("data-quick-form hidden") == 3  # 폼은 접혀 있고 연필은 언제나 링크다
    edit = me.get(f"{url}/edit").text
    for f in ("amount", "expected_close", "owner_user_id"):
        assert f'href="{url}/edit#f-{f}" data-quick="{f}"' in html and f'id="f-{f}"' in edit
    assert world["other"].get(url).status_code in (200, 404)


def test_a_won_one_keeps_its_guesses_out_of_the_way(db, world):
    """수주한 건은 예상 값 대신 확정 값을 보이므로 바로 고치는 칸은 담당 하나다. 그 저장이 확정 값을 건드리지 않는다."""
    o = _rich(db, world)
    o.stage, o.won_amount, o.won_approved_on = "won", 3 * EOK, date(2027, 1, 3)
    db.commit()
    me, url = world["me"], f"/opportunities/{o.id}"
    html = me.get(url).text
    assert re.findall(r'data-quick="(\w+)"', html) == ["owner_user_id"]
    other, before = make_user(db, "duri").id, _all(o)
    me.post(url, data={**_form(html, "owner_user_id"), "owner_user_id": str(other)})
    db.expire_all()
    assert _all(o) == {**before, "owner_user_id": other}


@pytest.mark.parametrize("screen", ["quick", "edit"])
def test_handing_over_to_another_team_asks_once_then_goes_to_the_list(app, db, world, screen):
    """넘기면 내가 볼 수 없게 된다: 저장 전에 한 번 묻고(스크립트 없이), 저장한 뒤에는 목록에서 누구에게 넘겼는지 말한다."""
    o = _rich(db, world)
    me, url, other = world["me"], f"/opportunities/{o.id}", world["sechan"]
    o.created_by_id = other.id  # 내가 만든 것이면 넘겨도 계속 보인다 (묻지 않는다)
    db.commit()
    data = {**_form(me.get(url).text, "owner_user_id"), "owner_user_id": str(other.id), "amount": "3억"}
    if screen == "edit":
        data.pop("quick")
    before = _all(o)
    r = me.post(url, data=data, follow_redirects=False)
    db.expire_all()
    assert r.status_code == 200 and _all(o) == before and not [c for c in o.field_changes if c.field == "owner_user_id" and c.new_value == str(other.id)]
    ask = r.text.split('data-handover="1"')[1].split("</div>")[0]
    assert "다른 팀으로 넘기면 내 목록에서 사라져요." in ask and "sechan님에게 넘기기" in ask and 'name="confirm_hand" value="1"' in ask
    assert f'value="{other.id}" selected' in r.text and re.search(r'name="amount"[^>]*value="3억"', r.text)  # 고른 값은 그대로 남는다
    data["_rev"] = re.search(r'name="_rev" value="([^"]+)"', r.text).group(1)
    r = me.post(url, data={**data, "confirm_hand": "1"}, follow_redirects=False)
    db.expire_all()
    assert nloc(r) == "/opportunities?notice=opp_handed" and (o.owner_user_id, o.amount) == (other.id, 3 * EOK)
    page = me.get(r.headers["location"]).text
    assert "다른 팀에 넘겼어요. 이제 그 팀의 영업기회 목록에 있어요." in page and "sechan" not in page.split("data-flash")[1].split("</div>")[0] and me.get(url).status_code == 404 and world["other"].get(url).status_code == 200


def test_who_can_still_see_it_is_not_asked(app, db, world):
    from tests.test_next_step_screens import _login

    o = _rich(db, world)
    make_user(db, "boss", role="admin")
    boss, url = _login(app, "boss"), f"/opportunities/{o.id}"
    r = boss.post(url, data={**_form(boss.get(url).text, "owner_user_id"), "owner_user_id": str(world["sechan"].id)}, follow_redirects=False)
    db.expire_all()
    assert r.headers["location"] == f"{url}?did=owner_user_id#ki-owner_user_id" and o.owner_user_id == world["sechan"].id


def test_handed_notice_says_no_name_whatever_the_address_says(world):
    from app import notices

    for code in ("opp_handed.", "opp_handed.x", f"opp_handed.{world['sechan'].id}", "opp_handed.<b>"):
        assert "넘겼어요" not in world["me"].get(notices.with_notice("/opportunities", code)).text


@pytest.mark.parametrize("stored", ["첫 줄\n둘째 줄", "첫 줄\r\n둘째 줄"])
def test_line_breaks_alone_are_not_a_change(db, world, stored):
    """브라우저는 숨은 칸의 줄바꿈을 바꿔 보낸다. 금액만 고쳤으면 메모와 메모 이력은 그대로다. 새로 쓴 메모는 한 가지 줄바꿈으로 남는다."""
    from app.models import TextChange

    o = _opp(db, world, amount=2 * EOK, memo=stored)
    me, url = world["me"], f"/opportunities/{o.id}"
    for memo, amount in (("첫 줄\r\n둘째 줄", "3억"), ("첫 줄\n둘째 줄", "4억")):
        me.post(url, data={**_form(me.get(url).text, "amount"), "amount": amount, "memo": memo})
        db.expire_all()
        assert o.memo == stored and db.query(TextChange).filter_by(target_type="opportunity", target_id=o.id, field="memo").count() == 0
    assert o.amount == 4 * EOK
    me.post(url, data={**_form(me.get(url).text, "amount"), "memo": "첫 줄\r\n고친 줄"})
    db.expire_all()
    assert o.memo == "첫 줄\n고친 줄" and db.query(TextChange).filter_by(target_type="opportunity", target_id=o.id, field="memo").count() == 1
