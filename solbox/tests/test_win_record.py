"""수주로 바꾸기와 수주 확정 칸 (2027-01-01): 공동 수주 표시, 어느 해 실적인지, 결재일보다 먼저 적는 금액, 예상 금액 그대로인지, 계약 여럿의 합계, 목표 진척의 안내."""
import re
from datetime import date

import pytest

from app import goals, lineage, notices, opportunities as opps
from app.models import Contract
from tests.test_next_step_screens import _blue, _fields, _opp, _strip, nloc, world  # noqa: F401

EOK = 100_000_000


@pytest.fixture(autouse=True)
def this_year(monkeypatch):
    """화면이 쓰는 오늘. 실제 날짜가 흘러도 같은 결과."""
    monkeypatch.setattr("app.routers.home.today", lambda: date(2027, 6, 1))


def _close(me, o, **typed):
    url = f"/opportunities/{o.id}/close"
    return me.post(url, data={**_fields(me.get(f"{url}?to=won").text, url), "reason": "other", **typed}, follow_redirects=False)


def _save(me, o, do="win", **typed):
    url = f"/opportunities/{o.id}"
    return me.post(f"{url}/win-date", data={**_fields(me.get(f"{url}?do={do}").text, f"{url}/win-date"), **typed}, follow_redirects=False)


def _said(r) -> str:
    return notices.lookup(nloc(r).split("notice=")[1]).text


def _contract(db, o, amount, name="계약", **kw):
    c = Contract(name=name, customer_id=o.customer_id, status=kw.pop("status", "signed"), amount=amount, created_by_id=o.created_by_id, **kw)
    c.opportunities = [o]
    db.add(c)
    db.commit()
    return c


# ---- 공동 수주 ----

def test_joint_win_is_marked_while_winning(db, world):
    o = _opp(db, world, amount=EOK)
    page = world["me"].get(f"/opportunities/{o.id}/close?to=won").text
    assert "공동 수주예요" in page.split('id="more"')[0] and 'name="joint_with"' in page and len(_blue(page)) == 1
    _close(world["me"], o, won_approved_on="2027-03-02", joint_win="on", joint_with="협력사")
    db.refresh(o)
    assert (o.stage, o.joint_win, o.joint_with) == ("won", True, "협력사")
    joint = next(m for m in goals.progress(db, 2027, date(2027, 6, 1))["metrics"] if m.code == "joint")
    assert joint.count == 1


def test_joint_mark_can_be_added_and_removed_in_the_strip(db, world):
    o = _opp(db, world, stage="won", won_approved_on=date(2027, 3, 2), won_amount=EOK)
    r = _save(world["me"], o, joint_win="on", joint_with="협력사")
    db.refresh(o)
    assert o.joint_win and o.joint_with == "협력사" and _said(r) == "공동 수주로 표시했어요. 올해 실적에 들어가요."
    f = _fields(world["me"].get(f"/opportunities/{o.id}?do=win").text, f"/opportunities/{o.id}/win-date")
    f.pop("joint_win", None)
    r = world["me"].post(f"/opportunities/{o.id}/win-date", data=f, follow_redirects=False)
    db.refresh(o)
    assert not o.joint_win and o.joint_with == "" and _said(r) == "공동 수주 표시를 풀었어요."


@pytest.mark.parametrize("path", ["close", "win-date"])
def test_forms_without_the_joint_box_leave_the_mark_alone(db, world, path):
    o = _opp(db, world, stage="negotiating" if path == "close" else "won", joint_win=True, joint_with="협력사")
    world["me"].post(f"/opportunities/{o.id}/{path}", data={"stage": "won", "reason": "other", "won_approved_on": "2027-03-02", "won_amount": "1억"})
    db.refresh(o)
    assert o.won_amount == EOK and (o.joint_win, o.joint_with) == (True, "협력사")


# ---- 어느 해 실적인지 ----

def test_a_date_in_another_year_says_which_year_it_counts_for(db, world):
    o = _opp(db, world)
    r = _close(world["me"], o, won_approved_on="2026-12-29", won_amount="1억", make_project="")
    assert _said(r) == "수주는 저장됐어요. 계약서는 나중에 올려도 돼요. 결재일이 2026년이라 올해가 아니라 2026년 실적이에요."
    assert "2026년 실적" in world["me"].get(f"/opportunities/{o.id}").text
    r = _save(world["me"], o, won_approved_on="2025-12-29")
    assert "2025년 실적이에요" in _said(r)
    r = _save(world["me"], o, won_approved_on="2027-02-01")
    assert _said(r) == "품의 결재일을 적었어요. 올해 실적에 들어가요."
    assert "2027년 실적" not in world["me"].get(f"/opportunities/{o.id}").text
    assert "올해 실적에 들어가요. 아직이면" not in world["me"].get(f"/opportunities/{_opp(db, world, name='다음 건').id}/close?to=won").text


# ---- 결재일보다 먼저 적는 금액 ----

def test_amount_can_be_saved_before_the_date_and_is_not_counted_yet(db, world):
    o = _opp(db, world, stage="won")
    r = _save(world["me"], o, won_amount="3억")
    db.refresh(o)
    assert (o.won_amount, o.won_approved_on) == (3 * EOK, None) and _said(r) == "확정 금액을 저장했어요. 품의 결재일을 적으면 실적에 들어가요."
    assert "확정 금액 3억 원은 적어 두었어요" in world["me"].get(f"/opportunities/{o.id}").text
    won = next(m for m in goals.progress(db, 2027, date(2027, 6, 1))["metrics"] if m.code == "won")
    assert won.done == 0 and won.gaps[0]["id"] == o.id
    r = _save(world["me"], o)  # 바꾼 것이 없으면 결재일을 묻는다
    assert r.status_code == 400 and "품의 결재일을 적어 주세요" in r.text


def test_edit_screen_saves_a_won_record_with_only_the_amount(db, world):
    o = _opp(db, world, stage="won", won_amount=3 * EOK)
    url = f"/opportunities/{o.id}"
    f = _fields(world["me"].get(f"{url}/edit").text, url)
    assert world["me"].post(url, data={**f, "name": "고친 이름", "confirm_dup": "1"}, follow_redirects=False).status_code == 303
    db.refresh(o)
    assert (o.name, o.won_amount) == ("고친 이름", 3 * EOK)
    r = world["me"].post(url, data={**_fields(world["me"].get(f"{url}/edit").text, url), "won_approval_ref": "품의 7"}, follow_redirects=False)
    assert r.status_code == 400  # 품의 근거는 결재일과 함께


def test_the_small_form_never_wipes_a_saved_date(db, world):
    o = _opp(db, world, stage="won", won_approved_on=date(2027, 3, 2), won_amount=EOK)
    assert _save(world["me"], o, won_approved_on="", won_amount="2억").status_code == 400
    db.refresh(o)
    assert (o.won_approved_on, o.won_amount) == (date(2027, 3, 2), EOK)


# ---- 예상 금액 그대로 ----

def test_says_after_saving_that_the_amount_is_still_the_estimate(db, world):
    o = _opp(db, world, amount=35 * EOK // 10)
    r = _close(world["me"], o, won_approved_on="2027-03-02")
    assert "수주는 저장됐어요. 프로젝트도 만들었어요. 계약서는 나중에 올려도 돼요." in _said(r) and "예상 금액 그대로예요" in _said(r)
    assert "예상 금액과 같아요" in world["me"].get(f"/opportunities/{o.id}").text
    p = _opp(db, world, name="고친 건", amount=35 * EOK // 10)
    assert nloc(_close(world["me"], p, won_approved_on="2027-03-02", won_amount="3.2억")).endswith("notice=won_converted")
    assert "예상 금액과 같아요" not in world["me"].get(f"/opportunities/{p.id}").text


def test_the_estimate_hint_stays_when_the_page_is_drawn_again(db, world):
    o = _opp(db, world, amount=EOK)
    r = _close(world["me"], o, won_approved_on="틀림")
    assert r.status_code == 400 and opps.WON_GUESS in r.text


# ---- 금액 고치기 ----

def test_fix_the_amount_opens_and_answers_with_the_amount(db, world):
    o = _opp(db, world, stage="won", won_approved_on=date(2027, 3, 2), won_amount=EOK, joint_win=True, joint_with="협력사")
    _contract(db, o, 2 * EOK)
    url = f"/opportunities/{o.id}"
    assert f'href="{url}?do=amount#next-step"' in world["me"].get(url).text
    html = _strip(world["me"].get(f"{url}?do=amount").text)
    assert "금액 고치기" in html and "결재일 적기" not in html and "계약 금액 2억" in html
    f = _fields(html, f"{url}/win-date")
    assert "won_approved_on" not in f and "joint_win" not in f
    assert _save(world["me"], o, "amount", won_amount="").status_code == 400
    r = _save(world["me"], o, "amount", won_amount="2억")
    db.refresh(o)
    assert _said(r) == "확정 금액을 저장했어요. 올해 실적에 들어가요."
    assert (o.won_amount, o.won_approved_on, o.joint_win, o.joint_with) == (2 * EOK, date(2027, 3, 2), True, "협력사")


def test_open_form_carries_its_own_sentence(db, world):
    o = _opp(db, world, stage="won", won_approved_on=date(2027, 3, 2), won_amount=EOK)  # 띠는 계약서를 권한다
    html = _strip(world["me"].get(f"/opportunities/{o.id}?do=win").text)
    assert "수주 확정 내용을 적어요" in html and "계약서를 올려요" not in html


# ---- 계약이 둘 이상 ----

def _two(db, world, won, *amounts, **kw):
    o = _opp(db, world, stage="won", won_approved_on=date(2027, 3, 2), won_amount=won)
    return o, [_contract(db, o, a, f"계약 {i}", **kw) for i, a in enumerate(amounts)]


def test_several_contracts_are_added_up(db, world):
    o, (a, b) = _two(db, world, 5 * EOK, EOK, 2 * EOK)
    html = world["me"].get(f"/opportunities/{o.id}").text
    assert "계약 2건의 합계가 달라요" in _strip(html) and f'"/contracts/{a.id}">계약 0' in html and f'"/contracts/{b.id}">계약 1' in html
    for c in (a, b):
        assert "계약 2건의 합계가 달라요" in _strip(world["me"].get(f"/contracts/{c.id}").text)
    assert any(g["id"] == o.id for m in goals.progress(db, 2027, date(2027, 6, 1), user=world["hana"])["metrics"] for g in m.gaps)
    o.won_amount = 3 * EOK
    db.commit()
    assert lineage.amount_notes(db, world["hana"], [o]) == {}


@pytest.mark.parametrize("vat", [True, None])
def test_the_sum_may_differ_by_vat(db, world, vat):
    o, _ = _two(db, world, 3 * EOK, 11 * EOK // 10, 22 * EOK // 10, vat_included=vat)
    assert lineage.amount_notes(db, world["hana"], [o]) == {}


def test_asks_to_check_when_only_one_of_them_matches(db, world):
    from app.models import Project

    o, (a, b) = _two(db, world, 3 * EOK, 3 * EOK, EOK)
    o.project = Project(name="이어진 프로젝트", customer_id=o.customer_id, created_by_id=o.created_by_id)
    db.commit()
    html = world["me"].get(f"/opportunities/{o.id}").text
    assert "프로젝트 보기" in _strip(html) and "수주 금액이 맞는지 확인해 주세요" in _strip(html)  # 막지 않고 확인만 권한다
    assert "금액만 확인해 주세요" in html and "모두 끝났어요" not in html
    assert "금액" not in _strip(world["me"].get(f"/contracts/{a.id}").text)
    assert not [g for m in goals.progress(db, 2027, date(2027, 6, 1), user=world["hana"])["metrics"] for g in m.gaps]


def test_asks_to_check_when_a_contract_cannot_be_compared(db, world):
    o, _ = _two(db, world, 3 * EOK, EOK)
    assert lineage.amount_notes(db, world["hana"], [o])[o.id].sure
    unit = _contract(db, o, None, "단가 계약", unit_price=True)
    note = lineage.amount_notes(db, world["hana"], [o])[o.id]
    assert not note.sure and "견줄 수 없는 계약이 1건" in note.text
    unit.unit_price, unit.kind = False, "nda_mou"  # 금액이 없는 계약은 세지 않는다
    db.commit()
    assert lineage.amount_notes(db, world["hana"], [o])[o.id].sure


# ---- 목표 진척 ----

def test_goal_screen_lists_recent_wins_to_mark_as_joint(db, world):
    rows = [_opp(db, world, name=f"수주 {i}", stage="won", won_approved_on=date(2027, 3, i + 1), won_amount=EOK) for i in range(4)]
    html = world["me"].get("/goals?year=2027").text
    picks = re.search(r'<ul class="goal-picks">.*?</ul>', html, re.S).group(0)
    assert re.findall(r'href="([^"]+)"', picks) == [f"/opportunities/{o.id}?do=joint#next-step" for o in reversed(rows[1:])]
    rows[0].joint_win = True
    db.commit()
    assert "goal-picks" not in world["me"].get("/goals?year=2027").text


# ---- 알림 코드 ----

@pytest.mark.parametrize("code", ["opp_win.", "opp_win.date", "opp_win.date-", "opp_win.date-20", "opp_win.date-now-x", "opp_win.x-now", "opp_win.date-<b>"])
def test_unknown_values_say_nothing(code):
    assert notices.lookup(code) is None
