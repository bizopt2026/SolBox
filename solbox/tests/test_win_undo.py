"""수주로 바꾼 뒤의 되돌리기 (2027-01-01, 모양 규칙 7-9 다의 9): 한 번 묻고, 전 단계와 적기 전 값으로. 이름은 모두 지어낸 것이다."""
import html
import re
from datetime import timedelta

import pytest

from app import notices
from app.models import Opportunity, OpportunityFieldChange, OpportunityStageChange, Project, TextChange, User
from tests.conftest import make_user
from tests.test_next_step_screens import _opp, world  # noqa: F401  (world 는 고정 장치)
from tests.test_team_visibility import _login


def _win(me, o, **kw):
    data = {"stage": "won", "reason": "other", "won_approved_on": "", "won_amount": "", "joint": "1", **kw}
    return me.post(f"/opportunities/{o.id}/close", data=data, follow_redirects=False).headers["location"]


def _undo(page):
    """알림 옆 되돌리기: (묻는 글, 보낼 칸). 없으면 None."""
    m = re.search(r'<form method="post" action="[^"]+/stage" class="stage-undo"([^>]*)>(.*?)</form>', page, re.S)
    if not m:
        return None
    ask = re.search(r'data-confirm="([^"]*)"', m[1])
    return html.unescape(ask[1]) if ask else None, dict(re.findall(r'name="(\w+)" value="([^"]*)"', m[2]))


def _state(db, o):
    db.expire_all()
    o = db.get(Opportunity, o.id)
    return o.stage, o.won_approved_on, o.won_amount, o.joint_win, o.joint_with or "", o.close_reason or "", o.close_note or ""


def _last(db, o):
    """마지막 단계 변경의 이력 번호."""
    return max(ch.id for ch in db.query(OpportunityStageChange).filter_by(opportunity_id=o.id))


@pytest.fixture
def mate(app, db, world):  # noqa: F811
    """같은 팀이라 이 영업기회를 볼 수 있는 다른 사람."""
    u = make_user(db, "dana")
    u.team_id = world["hana"].team_id
    db.commit()
    return _login(app, "dana")


KEPT = notices.NOTICES["stage_kept"][1]
PLAIN = ("negotiating", None, None, False, "", "", "")
PROJECT = {"project_offer": "1", "make_project": "1", "project_name": "주차장 구축"}


@pytest.mark.parametrize("typed,ask", [
    ({}, "협상으로 되돌릴까요?"),
    (PROJECT, "협상으로 되돌릴까요? 함께 만든 프로젝트는 남아요."),
    ({"won_approved_on": "2027-01-04", "won_amount": "3.2억"}, "협상으로 되돌릴까요? 방금 적은 결재일, 금액은 지워져요."),
    ({**PROJECT, "won_approved_on": "2027-01-04", "won_amount": "3.2억", "joint_win": "on", "joint_with": "협력사", "note": "메모"},
     "협상으로 되돌릴까요? 방금 적은 결재일, 금액, 공동 수주 표시는 지워져요. 함께 만든 프로젝트는 남아요."),
])
def test_win_can_be_undone_after_one_question(world, db, typed, ask):
    me, o = world["me"], _opp(db, world, stage="negotiating", amount=350000000)
    page = me.get(_win(me, o, **typed)).text
    assert "수주는 저장됐어요." in page and _state(db, o)[0] == "won"
    said, fields = _undo(page)
    assert said == ask and fields == {"stage": "negotiating", "undo": "1", "seen": "won", "change": str(_last(db, o))}
    r = me.post(f"/opportunities/{o.id}/stage", data=fields, follow_redirects=False)
    done = me.get(r.headers["location"]).text
    assert _state(db, o) == PLAIN and "협상으로 되돌렸어요." in done and _undo(done) is None  # 되돌린 결과에는 다시 달지 않는다
    assert db.query(Project).count() == (1 if "make_project" in typed else 0)
    assert db.query(OpportunityStageChange).filter_by(opportunity_id=o.id, to_stage="won").count() == 0  # 왕복은 이력에도 남지 않는다


def test_values_from_before_come_back(world, db):
    """전에 적어 둔 확정 금액이 있었으면 그 값으로 돌아간다."""
    me, o = world["me"], _opp(db, world, stage="negotiating", won_amount=100000000)
    ask, fields = _undo(me.get(_win(me, o, won_approved_on="2027-01-04", won_amount="3.2억")).text)
    assert ask == "협상으로 되돌릴까요? 방금 적은 결재일은 지워지고 금액은 적기 전 값으로 돌아가요."
    me.post(f"/opportunities/{o.id}/stage", data=fields)
    assert _state(db, o)[:3] == ("negotiating", None, 100000000)


def test_joint_mark_turned_off_while_winning_comes_back(world, db):
    """수주로 바꾸며 공동 수주 표시를 껐으면 표시와 함께한 곳, 금액이 함께 돌아온다."""
    me, o = world["me"], _opp(db, world, stage="negotiating", won_amount=100000000, joint_win=True, joint_with="협력사")
    ask, fields = _undo(me.get(_win(me, o, won_approved_on="2027-01-04", won_amount="3.2억")).text)
    assert _state(db, o)[3:5] == (False, "")
    assert ask == "협상으로 되돌릴까요? 방금 적은 결재일은 지워지고 금액, 공동 수주 표시, 함께한 곳은 적기 전 값으로 돌아가요."
    me.post(f"/opportunities/{o.id}/stage", data=fields)
    assert _state(db, o)[:5] == ("negotiating", None, 100000000, True, "협력사")


def test_partner_changed_while_winning_comes_back_and_later_edits_stay(world, db):
    me, o = world["me"], _opp(db, world, stage="negotiating", joint_win=True, joint_with="협력사")
    ask, fields = _undo(me.get(_win(me, o, joint_win="on", joint_with="다른 협력사")).text)
    assert ask == "협상으로 되돌릴까요? 함께한 곳은 적기 전 값으로 돌아가요."
    me.post(f"/opportunities/{o.id}/stage", data=fields)
    assert _state(db, o)[:5] == ("negotiating", None, None, True, "협력사")
    _, fields = _undo(me.get(_win(me, o, won_approved_on="2027-01-04", won_amount="3.2억", joint_win="on", joint_with="협력사")).text)
    me.post(f"/opportunities/{o.id}/win-date", data={"won_approved_on": "2027-01-04", "won_amount": "3.2억", "joint": "1", "joint_win": "on", "joint_with": "나중 협력사"})
    me.post(f"/opportunities/{o.id}/stage", data=fields)  # 수주 뒤에 함께한 곳만 고쳤어도 함께 돌릴 수 없으므로 단계도 적힌 값도 그대로 둔다
    s = _state(db, o)
    assert (s[0], str(s[1]), s[2], s[4]) == ("won", "2027-01-04", 320000000, "나중 협력사")


def test_joint_partner_stays_when_the_mark_was_not_touched(world, db):
    me, o = world["me"], _opp(db, world, stage="negotiating", joint_win=True, joint_with="협력사")
    _, fields = _undo(me.get(_win(me, o, won_approved_on="2027-01-04", won_amount="3.2억", joint_win="on", joint_with="협력사")).text)
    me.post(f"/opportunities/{o.id}/stage", data=fields)
    assert _state(db, o)[:5] == ("negotiating", None, None, True, "협력사")


def test_what_was_changed_later_is_kept(world, db):
    """수주로 바꾼 뒤 결재일을 따로 고쳤으면 단계만 되돌리지 않고, 그대로 둔 채 까닭을 말한다."""
    me, o = world["me"], _opp(db, world, stage="negotiating")
    _, fields = _undo(me.get(_win(me, o, won_approved_on="2027-01-04", won_amount="3.2억")).text)
    o = db.get(Opportunity, o.id)
    db.refresh(o)
    me.post(f"/opportunities/{o.id}/win-date", data={"won_approved_on": "2027-01-05", "won_amount": "3.2억"})
    r = me.post(f"/opportunities/{o.id}/stage", data=fields)
    assert str(_state(db, o)[1]) == "2027-01-05" and _state(db, o)[0] == "won" and KEPT in r.text


@pytest.mark.parametrize("minutes", [9, 11, 60 * 24])
def test_values_go_back_with_the_stage_however_late(world, db, minutes):
    """시간이 지난 뒤 눌러도 물음이 말한 대로 결재일과 금액까지 함께 돌아간다: 단계만 돌아가지 않는다."""
    me, o = world["me"], _opp(db, world, stage="negotiating")
    _, fields = _undo(me.get(_win(me, o, won_approved_on="2027-01-04", won_amount="3.2억", note="메모")).text)
    back = timedelta(minutes=minutes)
    for model, key in ((OpportunityStageChange, "opportunity_id"), (OpportunityFieldChange, "opportunity_id"), (TextChange, "target_id")):
        for row in db.query(model).filter(getattr(model, key) == o.id):
            row.changed_at -= back
    db.commit()
    me.post(f"/opportunities/{o.id}/stage", data=fields)
    assert _state(db, o) == PLAIN


@pytest.mark.parametrize("back", ["", "board"])
@pytest.mark.parametrize("what", ["memo", "reason", "amount"])
@pytest.mark.parametrize("who", ["mate", "me"])
def test_undo_stops_when_the_win_was_written_on_since(world, mate, db, who, what, back):
    """수주로 바꾼 뒤 누가 메모나 까닭, 금액을 고쳤으면 그 글을 지우지 않고 까닭을 말한다. 되돌리기 버튼도 없다."""
    me, other, o = world["me"], mate if who == "mate" else world["me"], _opp(db, world, stage="negotiating")
    url = _win(me, o)
    _, fields = _undo(me.get(url).text)
    if what == "memo":
        other.post(f"/opportunities/{o.id}", data={"name": o.name, "customer_id": o.customer_id, "win": "1", "note": "결재 조건이 바뀌었다"})
    elif what == "reason":
        _win(other, o, reason="price")
    else:
        other.post(f"/opportunities/{o.id}/win-date", data={"which": "amount", "won_amount": "4억"})
    before = _state(db, o)
    assert (before[0], *{"memo": before[6:], "reason": before[5:6], "amount": before[2:3]}[what]) == ("won", {"memo": "결재 조건이 바뀌었다", "reason": "price", "amount": 400000000}[what])
    r = me.post(f"/opportunities/{o.id}/stage", data={**fields, "back": back}, follow_redirects=False)
    assert "notice=stage_kept" in r.headers["location"] and _state(db, o) == before
    assert KEPT in me.get(r.headers["location"]).text and _undo(me.get(url).text) is None


@pytest.mark.parametrize("who", ["old", "other"])
def test_someone_elses_or_old_win_keeps_its_values(world, db, who):
    """이력이 맞지 않는 수주나 다른 사람이 바꾼 수주는 적힌 결재일과 금액을 둔다."""
    me, o = world["me"], _opp(db, world, stage="negotiating")
    _, fields = _undo(me.get(_win(me, o, won_approved_on="2027-01-04", won_amount="3.2억")).text)
    row = db.query(OpportunityStageChange).filter_by(opportunity_id=o.id, to_stage="won").one()
    if who == "old":
        row.changed_at -= timedelta(days=1)
    else:
        row.changed_by_id = next(u.id for u in db.query(User) if u.id != row.changed_by_id)
    db.commit()
    me.post(f"/opportunities/{o.id}/stage", data=fields)
    assert str(_state(db, o)[1]) == "2027-01-04"


def test_undo_does_not_cover_a_later_move(world, db):
    """그 사이 단계가 또 바뀌었으면 되돌리지 않고 알린다."""
    me, o = world["me"], _opp(db, world, stage="negotiating")
    _, fields = _undo(me.get(_win(me, o)).text)
    me.post(f"/opportunities/{o.id}/stage", data={"stage": "hold", "seen": "won"})
    r = me.post(f"/opportunities/{o.id}/stage", data=fields, follow_redirects=False)
    assert "stage_moved" in r.headers["location"] and _state(db, o)[0] == "hold"


def test_fixing_a_won_record_has_no_stage_undo(world, db):
    """이미 수주인 건에서 사유만 고쳤으면 단계를 되돌리는 버튼이 없다."""
    me, o = world["me"], _opp(db, world, stage="negotiating")
    _win(me, o)
    assert _undo(me.get(_win(me, o, reason="price")).text) is None


@pytest.mark.parametrize("who", ["other", "me"])
@pytest.mark.parametrize("stage", ["won", "proposing"])
def test_undo_stops_when_the_stage_moved_again_to_the_same_name(world, mate, db, who, stage):
    """화면을 연 뒤 단계가 다시 바뀌었으면, 이름이 같은 단계로 돌아와 있어도 되돌리지 않고 알린다."""
    me, other, o = world["me"], mate if who == "other" else world["me"], _opp(db, world, stage="negotiating")
    url = _win(me, o, won_approved_on="2027-01-04", won_amount="3.2억") if stage == "won" else \
        me.post(f"/opportunities/{o.id}/stage", data={"stage": stage}, follow_redirects=False).headers["location"]
    _, fields = _undo(me.get(url).text)
    other.post(f"/opportunities/{o.id}/stage", data={"stage": "hold", "seen": stage})
    if stage == "won":
        _win(other, o)
    else:
        other.post(f"/opportunities/{o.id}/stage", data={"stage": stage, "seen": "hold"})
    before = _state(db, o)
    assert before[0] == stage
    r = me.post(f"/opportunities/{o.id}/stage", data=fields, follow_redirects=False)
    assert "notice=stage_moved" in r.headers["location"] and _state(db, o) == before
    if who == "other":
        assert "먼저 단계를 바꿨어요" in me.get(r.headers["location"]).text


@pytest.mark.parametrize("back", ["", "board"])
@pytest.mark.parametrize("stage", ["won", "proposing"])
def test_undo_is_shown_and_run_only_for_the_one_who_moved_it(world, mate, db, stage, back):
    """같은 주소를 연 다른 사람에게는 되돌리기가 없고, 보내도 바뀌지 않는다."""
    me, other, o = world["me"], mate, _opp(db, world, stage="negotiating")
    url = _win(me, o) if stage == "won" else me.post(f"/opportunities/{o.id}/stage", data={"stage": stage, "back": back}, follow_redirects=False).headers["location"]
    assert 'class="stage-undo"' in me.get(url).text and 'class="stage-undo"' not in other.get(url).text
    for change in (str(_last(db, o)), ""):
        r = other.post(f"/opportunities/{o.id}/stage", data={"stage": "negotiating", "undo": "1", "seen": stage, "change": change, "back": back}, follow_redirects=False)
        assert "notice=stage_moved" in r.headers["location"] and _state(db, o)[0] == stage


# ---- 실패로 바꾼 뒤에도 같은 길 (2027-01-01) ----

def _lose(me, o, **kw):
    return me.post(f"/opportunities/{o.id}/close", data={"stage": "lost", "reason": "price", "note": "", **kw}, follow_redirects=False).headers["location"]


@pytest.mark.parametrize("before,typed,ask", [
    ({}, {}, "협상으로 되돌릴까요? 방금 적은 까닭은 지워져요."),
    ({}, {"note": "값이 높았어요"}, "협상으로 되돌릴까요? 방금 적은 까닭과 메모는 지워져요."),
    ({"stage": "won", "close_reason": "trust", "close_note": "관계", "won_amount": 100_000_000}, {"note": "다시 살펴보니 진 건"}, "수주로 되돌릴까요? 방금 적은 까닭과 메모는 적기 전 값으로 돌아가요."),
])
def test_loss_can_be_undone_after_one_question(world, db, before, typed, ask):  # noqa: F811
    o = _opp(db, world, **{"stage": "negotiating", "next_step": "", **before})
    first = _state(db, o)
    url = _lose(world["me"], o, **typed)
    assert url.startswith(f"/opportunities/{o.id}?prev={first[0]}&notice=opportunity_stage.lost")
    asked, fields = _undo(world["me"].get(url).text)
    assert asked == ask and fields == {"stage": first[0], "undo": "1", "seen": "lost", "change": str(_last(db, o))}
    world["me"].post(f"/opportunities/{o.id}/stage", data=fields)
    assert _state(db, o) == first


def test_a_cleared_approval_date_comes_back(world, db):  # noqa: F811
    from datetime import date

    o = _opp(db, world, stage="negotiating", next_step="", won_approved_on=date(2027, 1, 4), won_amount=100_000_000)
    first = _state(db, o)
    asked, fields = _undo(world["me"].get(_lose(world["me"], o, drop_win="1")).text)
    assert asked.endswith("비운 결재일은 돌아와요.") and _state(db, o)[1] is None
    world["me"].post(f"/opportunities/{o.id}/stage", data=fields)
    assert _state(db, o) == first


def test_loss_undo_is_only_for_my_last_move(world, mate, db):  # noqa: F811
    o = _opp(db, world, stage="negotiating", next_step="")
    url = _lose(world["me"], o)
    asked, fields = _undo(world["me"].get(url).text)
    assert asked and _undo(mate.get(url).text) is None  # 다른 사람의 화면에는 없다
    assert "stage_moved" in mate.post(f"/opportunities/{o.id}/stage", data=fields, follow_redirects=False).headers["location"]
    mate.post(f"/opportunities/{o.id}/stage", data={"stage": "hold", "seen": "lost"})
    assert _undo(world["me"].get(url).text) is None
    world["me"].post(f"/opportunities/{o.id}/stage", data=fields)
    assert _state(db, o)[0] == "hold"


def test_loss_from_the_board_is_undone_on_the_board(world, db):  # noqa: F811
    o = _opp(db, world, stage="negotiating", next_step="")
    url = _lose(world["me"], o, back="board", note="값이 높았어요")
    assert url.startswith("/opportunities?view=board") and f"undo_id={o.id}&prev=negotiating" in url
    asked, fields = _undo(world["me"].get(url).text)
    assert asked == "협상으로 되돌릴까요? 방금 적은 까닭과 메모는 지워져요." and fields["change"] == str(_last(db, o))
    r = world["me"].post(f"/opportunities/{o.id}/stage", data=fields, follow_redirects=False)
    assert r.headers["location"].startswith("/opportunities?view=board") and _state(db, o) == PLAIN


def test_fixing_the_reason_of_a_lost_deal_has_no_stage_undo(world, db):  # noqa: F811
    o = _opp(db, world, stage="lost", next_step="", close_reason="price")
    url = _lose(world["me"], o, reason="competitor")
    assert "prev=" not in url and _undo(world["me"].get(url).text) is None


@pytest.mark.parametrize("back", ["", "board"])
def test_lost_has_an_undo_too(world, mate, db, back):  # noqa: F811
    """실패로 바꾼 뒤에도 알림 옆에 되돌리기가 있다: 상세와 보드 모두, 바꾼 사람에게만."""
    me, o = world["me"], _opp(db, world, stage="proposing")
    url = _win(me, o, stage="lost", reason="price", note="가격 차이", back=back)
    assert ("undo_id=" in url) is bool(back) and "prev=proposing" in url
    _, fields = _undo(me.get(url).text)
    assert fields["stage"] == "proposing" and fields["change"] == str(_last(db, o)) and _undo(mate.get(url).text) is None
    done = me.post(f"/opportunities/{o.id}/stage", data=fields, follow_redirects=False).headers["location"]
    assert _state(db, o) == ("proposing", *PLAIN[1:]) and _undo(me.get(done).text) is None
    again = _win(me, o, stage="lost", reason="price", back=back)
    assert "prev=" not in _win(me, o, stage="lost", reason="other", back=back)  # 까닭만 고친 저장은 단계를 바꾼 것이 아니다
    assert _undo(me.get(again).text) is None


@pytest.mark.parametrize("with_win", [False, True])
def test_values_put_back_do_not_block_the_stage(world, mate, db, with_win):  # noqa: F811
    """수주로 바꾼 뒤 결재일을 적었다가 도로 돌려놓았으면 값이 처음과 같으므로 수주도 되돌릴 수 있다."""
    me, o = world["me"], _opp(db, world, stage="negotiating")
    first = {"won_approved_on": "2027-01-04", "won_amount": "3.2억"} if with_win else {}
    url = _win(me, o, **first)
    _, fields = _undo(me.get(url).text)
    start = _state(db, o)
    later = me.post(f"/opportunities/{o.id}/win-date", data={"won_approved_on": "2027-01-05", "won_amount": "4억"}, follow_redirects=False).headers["location"]
    assert _undo(me.get(url).text) is None
    key = re.search(r'action="/opportunities/\d+/win-date"[^>]*>.*?name="undo" value="(\d+)"', me.get(later).text, re.S).group(1)
    me.post(f"/opportunities/{o.id}/win-date", data={"undo": key})
    assert _state(db, o) == start and _undo(me.get(url).text)[1] == fields
    me.post(f"/opportunities/{o.id}/stage", data=fields)
    assert _state(db, o) == PLAIN


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("what", ["amount", "note", "date"])
def test_putting_my_value_back_does_not_hide_a_colleagues_edit(world, mate, db, when, what):  # noqa: F811
    """내가 결재일을 고쳤다가 돌려놓아도, 그 앞이나 뒤에 동료가 고친 금액·메모·결재일이 있으면 수주를 되돌리지 않고 버튼도 내지 않는다."""
    me, o = world["me"], _opp(db, world, stage="negotiating")
    url = _win(me, o, won_approved_on="2027-01-04", won_amount="3.2억", note="처음 메모")
    _, fields = _undo(me.get(url).text)
    start = _state(db, o)

    def other():
        if what == "note":
            _win(mate, o, note="동료 메모", won_approved_on="2027-01-04", won_amount="3.2억")
        else:
            mate.post(f"/opportunities/{o.id}/win-date", data={"won_approved_on": "2027-01-06" if what == "date" else str(_state(db, o)[1]), "won_amount": "7억" if what == "amount" else "3.2억"})
        assert _state(db, o) != start

    if when == "before":
        other()
    mine = {"won_approved_on": "2027-01-05", "won_amount": "7억" if (what, when) == ("amount", "before") else "3.2억"}
    later = me.post(f"/opportunities/{o.id}/win-date", data=mine, follow_redirects=False).headers["location"]
    key = re.search(r'action="/opportunities/\d+/win-date"[^>]*>.*?name="undo" value="(\d+)"', me.get(later).text, re.S).group(1)
    if when == "after":
        other()
    me.post(f"/opportunities/{o.id}/win-date", data={"undo": key})
    before = _state(db, o)
    assert before[0] == "won" and before != start
    r = me.post(f"/opportunities/{o.id}/stage", data=fields)
    assert _state(db, o) == before and KEPT in r.text and _undo(me.get(url).text) is None
