"""영업기회 목록에서 여러 건을 한꺼번에 바꾼 뒤 (2027-01-01): 몇 건인지 말하고, 되돌리기는 이번에 바꾼 것만. 그 사이 남이 바꾼 건은 둔다. 이름은 모두 지어낸 것이다."""
import re
from datetime import datetime, timedelta

import pytest

from app import notices, opportunities as opps
from app.models import Opportunity, OpportunityStageChange, Team, User
from tests.conftest import make_user, nloc
from tests.test_next_step_screens import _opp, world  # noqa: F401  (고정 장치)
from tests.test_team_visibility import _login

URL = "/opportunities/bulk-stage"


@pytest.fixture
def mate(app, db, world):  # noqa: F811
    u = make_user(db, "dana")
    u.team_id = world["hana"].team_id
    db.commit()
    return _login(app, "dana")


def _bulk(me, rows, stage):
    return me.post(URL, data={"ids": [o.id for o in rows], "stage": stage}, follow_redirects=False).headers["location"]


def _said(page):
    m = re.search(r'<div class="flash [^"]*" data-flash.*?<span class="flash-text">(.*?)</span>(.*?)</div>', page, re.S)
    key = re.search(r'action="/opportunities/bulk-stage" class="inline-form flash-undo"><input type="hidden" name="undo" value="([^"]+)"', m[2])
    return m[1], key and key[1]


def _stages(db, *rows):
    db.expire_all()
    return [db.get(Opportunity, o.id).stage for o in rows]


def _history(db, o):
    return db.query(OpportunityStageChange).filter_by(opportunity_id=o.id).count()


def test_it_says_how_many_and_undo_puts_each_back(world, db):  # noqa: F811
    me = world["me"]
    a, b, c, other = (_opp(db, world, name=f"가상 {i}", stage=s) for i, s in enumerate(("discovery", "proposing", "negotiating", "discovery")))
    lines = [_history(db, o) for o in (a, b, c)]
    text, key = _said(me.get(_bulk(me, [a, b, c], "negotiating")).text)
    assert text == "영업기회 2건을 협상으로 바꿨어요. 1건은 이미 그 단계였어요." and _stages(db, a, b, c) == ["negotiating"] * 3
    r = me.post(URL, data={"undo": key}, follow_redirects=False)
    assert _stages(db, a, b, c, other) == ["discovery", "proposing", "negotiating", "discovery"]
    assert _said(me.get(r.headers["location"]).text) == ("영업기회 2건을 전 단계로 되돌렸어요.", None)
    assert [_history(db, o) for o in (a, b, c)] == lines, "오간 두 줄은 이력에 남지 않는다"
    again = me.post(URL, data={"undo": key}, follow_redirects=False).headers["location"]
    assert "되돌릴 것이 없어요" in _said(me.get(again).text)[0] and _stages(db, a, b) == ["discovery", "proposing"]


@pytest.mark.parametrize("back_to_same", [False, True])
def test_undo_leaves_what_someone_else_moved(world, mate, db, back_to_same):  # noqa: F811
    me = world["me"]
    a, b = _opp(db, world, name="가상 가", stage="discovery"), _opp(db, world, name="가상 나", stage="discovery")
    url = _bulk(me, [a, b], "proposing")
    _, key = _said(me.get(url).text)
    mate.post(f"/opportunities/{b.id}/stage", data={"stage": "hold", "seen": "proposing"})
    if back_to_same:
        mate.post(f"/opportunities/{b.id}/stage", data={"stage": "proposing", "seen": "hold"})
    now = _stages(db, b)[0]
    r = me.post(URL, data={"undo": key}, follow_redirects=False)
    assert _stages(db, a, b) == ["discovery", now]
    assert _said(me.get(r.headers["location"]).text)[0] == "영업기회 1건을 전 단계로 되돌렸어요. 1건은 그 사이 바뀌어 그대로 뒀어요."


def test_undo_keeps_other_edits_made_in_between(world, mate, db):  # noqa: F811
    """단계만 돌린다: 그 사이 적은 메모와 할 일은 남는다."""
    me, a = world["me"], _opp(db, world, stage="discovery")
    _, key = _said(me.get(_bulk(me, [a], "proposing")).text)
    a = db.get(Opportunity, a.id)
    a.memo, a.next_step = "그 사이 적은 메모", "전화하기"
    db.commit()
    me.post(URL, data={"undo": key})
    assert _stages(db, a) == ["discovery"] and (a.memo, a.next_step) == ("그 사이 적은 메모", "전화하기")


def test_only_the_one_who_changed_them_can_undo(world, mate, db):  # noqa: F811
    me, a = world["me"], _opp(db, world, stage="discovery")
    url = _bulk(me, [a], "proposing")
    _, key = _said(me.get(url).text)
    assert _said(mate.get(url).text)[1] is None
    mate.post(URL, data={"undo": key})
    assert _stages(db, a) == ["proposing"]


def test_undo_does_not_touch_what_i_can_no_longer_see(world, db):  # noqa: F811
    """다른 팀으로 넘어가 볼 수 없게 된 건은 두고, 이름 없이 수로만 말한다."""
    me = world["me"]
    a, b = _opp(db, world, name="가상 가", stage="discovery"), _opp(db, world, name="넘긴 건", stage="discovery")
    _, key = _said(me.get(_bulk(me, [a, b], "proposing")).text)
    team = Team(name="가상 먼 팀")
    db.add(team)
    db.flush()
    far = make_user(db, "farone")
    far.team_id = team.id
    b = db.get(Opportunity, b.id)
    b.owner_user_id = b.created_by_id = far.id
    db.commit()
    if me.get(f"/opportunities/{b.id}").status_code != 404:
        pytest.fail("이 시험은 볼 수 없는 건이 있어야 뜻이 있다")
    page = me.get(me.post(URL, data={"undo": key}, follow_redirects=False).headers["location"]).text
    assert _stages(db, a, b) == ["discovery", "proposing"] and "1건은 그 사이 바뀌어 그대로 뒀어요" in _said(page)[0] and "넘긴 건" not in page


def test_undo_brings_back_the_reason_of_a_closed_one(world, db):  # noqa: F811
    """실패에서 한꺼번에 꺼낸 것을 되돌리면 그때의 사유와 메모도 돌아온다 (시간이 지나도)."""
    me, a = world["me"], _opp(db, world, stage="discovery")
    me.post(f"/opportunities/{a.id}/close", data={"stage": "lost", "reason": "price", "note": "예산이 줄었어요"})
    _, key = _said(me.get(_bulk(me, [a], "hold")).text)
    at = datetime.strptime(key, "%Y%m%d%H%M%S%f")
    old = at - timedelta(minutes=30)
    from app.models import OpportunityFieldChange, TextChange

    for model in (OpportunityStageChange, OpportunityFieldChange, TextChange):  # 이력 모두를 30분 전으로 (차례는 그대로)
        for ch in db.query(model):
            ch.changed_at -= timedelta(minutes=30)
    db.commit()
    me.post(URL, data={"undo": old.strftime("%Y%m%d%H%M%S%f")})
    assert _stages(db, a) == ["lost"] and (a.close_reason, a.close_note) == ("price", "예산이 줄었어요")


def test_rows_that_did_not_change_keep_their_time(world, db):  # noqa: F811
    """이미 그 단계인 건은 잠그기만 한다: 고친 때가 바뀌면 열어 둔 고치기 화면이 충돌한다."""
    me, a, b = world["me"], _opp(db, world, name="가상 가", stage="discovery"), _opp(db, world, name="가상 나", stage="proposing")
    before = b.updated_at
    _bulk(me, [a, b], "proposing")
    db.expire_all()
    assert db.get(Opportunity, b.id).updated_at == before


@pytest.mark.parametrize("key", ["", "x", "1", "9" * 20, "20270101000000000000", "²" * 20])
def test_a_wrong_key_changes_nothing(world, db, key):  # noqa: F811
    me, a = world["me"], _opp(db, world, stage="discovery")
    r = me.post(URL, data={"undo": key, "ids": [], "stage": "proposing"}, follow_redirects=False)
    assert ("opp_bulk_undone.0-0" if key else "opp_bulk_none") in nloc(r) and _stages(db, a) == ["discovery"]
    assert opps.bulk_moves(db, db.get(User, world["hana"].id), key) == []


@pytest.mark.parametrize("code", ["opp_bulk_stage.proposing", "opp_bulk_stage.nope-1-0", "opp_bulk_stage.proposing-0-1", "opp_bulk_stage.proposing-x-1",
                                  "opp_bulk_stage.proposing-1", "opp_bulk_undone.1", "opp_bulk_undone.a-b", "opp_bulk_undone.1-2-3", "opp_bulk_undone.1111-0"])
def test_wrong_notice_values_are_ignored(code):
    assert notices.lookup(code) is None


def test_search_result_is_said_only_when_words_were_searched(world, db):  # noqa: F811
    me = world["me"]
    _opp(db, world, name="가상 주차장", stage="discovery")
    count = lambda url: re.search(r'<span class="count">([^<]*)</span>', me.get(url).text)[1]  # noqa: E731
    assert count("/opportunities?stage=discovery") == "1건" and count("/opportunities?q=주차장") == "검색 결과 1건"


def test_undo_keeps_one_whose_win_was_edited_after(world, db):  # noqa: F811
    """한꺼번에 바꾼 뒤 누가 결재일이나 금액을 고친 건은 그대로 둔다 (한 건의 되돌리기와 같다)."""
    me, a, b = world["me"], _opp(db, world, name="가 건", stage="discovery"), _opp(db, world, name="나 건", stage="discovery")
    _, key = _said(me.get(_bulk(me, [a, b], "proposing")).text)
    a = db.get(Opportunity, a.id)
    a.won_amount = 120_000_000
    db.commit()
    page = me.get(me.post(URL, data={"undo": key}, follow_redirects=False).headers["location"]).text
    assert _stages(db, a, b) == ["proposing", "discovery"] and "1건은 그 사이 바뀌어 그대로 뒀어요" in _said(page)[0]
