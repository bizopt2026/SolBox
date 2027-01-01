"""활동 기록에서 나온 할 일의 되돌리기 조건 (2027-01-01): 내가 방금 끝낸 것이 아직 그대로일 때만 되돌리고, 아니면 까닭을 말하며 그대로 둔다."""
import re
from datetime import date

import pytest

from app import follow_ups as fu_lib, notices
from app.models import FollowUp
from tests.test_activity_strip import _record
from tests.test_next_step_screens import world  # noqa: F401  (world 는 고정 장치)
from tests.test_win_undo import mate  # noqa: F401  (같은 팀의 다른 사람)

HOST, GONE, OPEN = "http://testserver", notices.NOTICES["fu_undo_gone"][1], notices.NOTICES["fu_undo_open"][1]


def _fu(db, w):
    return _record(db, w, [("견적 보내기", date.today())], customers=[w["customer"]]).follow_ups[0]


def _post(client, f, here, **data):
    return client.post(f"/follow-ups/{f.id}/toggle", data=data, headers={"referer": HOST + here}, follow_redirects=False).headers["location"]


def _reopen(client, db, f):
    """지금 화면을 보고 끝난 일을 남은 일로 돌린다."""
    db.expire_all()
    _post(client, f, "/follow-ups", undo="1", seen=fu_lib.done_mark(db.get(FollowUp, f.id)))
    assert _state(db, f) == (False, None)


def _undo(page: str) -> dict | None:
    """화면에 있는 되돌리기 폼이 보내는 칸들. 없으면 None."""
    forms = [x for x in re.findall(r'<form method="post" action="/follow-ups/\d+/toggle".*?</form>', page, re.S) if 'name="undo"' in x]
    return dict(re.findall(r'name="(\w+)" value="([^"]*)"', forms[0])) if forms else None


def _state(db, f):
    db.expire_all()
    f = db.get(FollowUp, f.id)
    return f.done, f.done_at


def _places(f):
    return "/", "/follow-ups?view=all", f"/activities/{f.activity_id}"


@pytest.mark.parametrize("place", range(3))
def test_undo_puts_back_what_i_just_finished(world, db, place):  # noqa: F811
    f = _fu(db, world)
    url = _post(world["me"], f, _places(f)[place], done="1")
    fields = _undo(world["me"].get(url).text)
    assert fields["undo"] == "1" and fields["seen"]
    after = _post(world["me"], f, url, **fields)
    assert _state(db, f) == (False, None)
    page = world["me"].get(after).text
    assert "되돌렸어요" in page and _undo(page) is None


@pytest.mark.parametrize("who", ["other", "me"])
@pytest.mark.parametrize("place", range(3))
def test_undo_stops_when_it_was_finished_again_since(world, mate, db, place, who):  # noqa: F811
    """그 사이 남은 일로 돌아갔다가 다시 끝났으면 그 완료를 지우지 않고 까닭을 말한다. 보던 화면의 고르기는 그대로다."""
    f = _fu(db, world)
    me, other = world["me"], mate if who == "other" else world["me"]
    url = _post(me, f, _places(f)[place], done="1")
    fields = _undo(me.get(url).text)
    _reopen(other, db, f)
    _post(other, f, "/follow-ups", done="1")
    before = _state(db, f)
    assert before[0] is True
    back = _post(me, f, url, **fields)
    assert _state(db, f) == before and "notice=fu_undo_gone" in back and "fu_toggled" not in back
    assert ("view=all" in back) == (place == 1)
    page = me.get(back).text
    assert GONE in page and "되돌렸어요" not in page
    old = me.get(url).text  # 옛 안내를 다시 열어도 그 안내에는 되돌리기가 없다
    assert "data-just-done" not in old and ("fu-notice" not in old or 'name="undo"' not in old.split("fu-notice")[1].split("</div>")[0])


@pytest.mark.parametrize("sent", [{}, {"seen": ""}, {"seen": " "}, {"seen": "0"}, {"seen": "x"}])
def test_undo_without_what_was_seen_changes_nothing(world, db, sent):  # noqa: F811
    """무엇을 보고 눌렀는지 모르면 되돌리지 않고 까닭을 말한다."""
    f = _fu(db, world)
    _post(world["me"], f, "/follow-ups", done="1")
    before = _state(db, f)
    back = _post(world["me"], f, "/follow-ups", undo="1", **sent)
    assert _state(db, f) == before and GONE in world["me"].get(back).text


def test_undo_says_it_is_already_open(world, mate, db):  # noqa: F811
    """그 사이 남은 일이 됐으면 바꿀 것이 없다: 내가 되돌린 것처럼 말하지 않는다."""
    f = _fu(db, world)
    url = _post(world["me"], f, "/follow-ups", done="1")
    fields = _undo(world["me"].get(url).text)
    _reopen(mate, db, f)
    back = _post(world["me"], f, url, **fields)
    assert _state(db, f) == (False, None) and OPEN in world["me"].get(back).text


def test_notice_undo_is_only_for_the_one_who_finished_it(world, mate, db):  # noqa: F811
    f = _fu(db, world)
    for here in _places(f):
        url = _post(world["me"], f, here, done="1")
        mark = _undo(world["me"].get(url).text)["seen"]
        seen = mate.get(url).text
        assert "fu-notice" not in seen or 'name="undo"' not in seen.split("fu-notice")[1].split("</div>")[0]
        assert "data-just-done" not in seen
        again = _post(mate, f, here, done="1")  # 이미 끝난 일을 또 끝냈다고 눌러도 내 것이 되지 않는다
        assert mark not in again and _state(db, f)[0] is True
        _post(world["me"], f, here, undo="1", seen=mark)


def test_done_button_never_reopens(world, mate, db):  # noqa: F811
    """화면을 연 뒤 다른 사람이 먼저 끝냈어도 "끝냈어요"가 남은 일로 돌리지 않는다 (홈의 두 자리)."""
    f = _fu(db, world)
    for url in ("/", "/?every=1", "/follow-ups?view=all"):
        page = world["me"].get(url).text
        for form in re.findall(r'<form method="post" action="/follow-ups/\d+/toggle".*?</form>', page, re.S):
            assert 'name="done" value="1"' in form, url
    _post(mate, f, "/follow-ups", done="1")
    _post(world["me"], f, "/", done="1")
    assert _state(db, f)[0] is True


@pytest.mark.parametrize("place", ["customer", "home", "list", "activity"])
def test_every_check_says_what_it_does(world, mate, db, place):  # noqa: F811
    """줄의 체크는 끝내는 것인지 되돌리는 것인지를 보낸다. 화면을 연 뒤 동료가 바꾼 표시를 뒤집지 않는다."""
    f = _fu(db, world)
    f.owner, f.owner_user_id = "hana", world["hana"].id  # 담당이 없는 줄에는 "끝냈어요" 대신 받기가 있다
    db.commit()
    here = {"customer": f"/customers/{world['customer'].id}", "home": "/?rows=all", "list": "/follow-ups?view=all", "activity": f"/activities/{f.activity_id}"}[place]
    forms = lambda c: [dict(re.findall(r'name="(\w+)" value="([^"]*)"', x)) for x in re.findall(rf'<form method="post" action="/follow-ups/{f.id}/toggle".*?</form>', c.get(here).text, re.S)]  # noqa: E731
    stale = forms(world["me"])
    assert stale and all(x == {"done": "1"} for x in stale)
    _post(mate, f, here, done="1")
    done = _state(db, f)
    _post(world["me"], f, here, **stale[0])
    assert _state(db, f) == done and done[0] is True
    for sent in forms(world["me"]):  # 끝난 줄이 보이는 화면이면 본 완료를 함께 보낸다
        assert sent == {"undo": "1", "seen": fu_lib.done_mark(db.get(FollowUp, f.id))}


def test_a_check_from_an_old_screen_never_reopens(world, mate, db):  # noqa: F811
    """무엇을 하려는지 보내지 않는 옛 화면의 체크: 남은 일은 끝내고, 이미 끝난 일은 그대로 두고 말한다."""
    f = _fu(db, world)
    here = f"/customers/{world['customer'].id}"
    _post(world["me"], f, here)
    done = _state(db, f)
    back = _post(mate, f, here)
    r = mate.post(f"/activities/{f.activity_id}/followups/0/toggle", follow_redirects=False)
    assert _state(db, f) == done and done[0] is True and back.startswith(here) and "fu_done_already" in r.headers["location"]
    assert "이미 끝낸 일로 되어 있어서 바꾼 것이 없어요." in mate.get(back).text


def test_reopening_from_the_done_list_checks_what_was_seen(world, mate, db):  # noqa: F811
    f = _fu(db, world)
    _post(mate, f, "/follow-ups", done="1")
    fields = _undo(world["me"].get("/follow-ups?view=done").text)
    _reopen(mate, db, f)
    _post(mate, f, "/follow-ups", done="1")
    before = _state(db, f)
    assert "fu_undo_gone" in _post(world["me"], f, "/follow-ups?view=done", **fields) and _state(db, f) == before
    _post(world["me"], f, "/follow-ups?view=done", **_undo(world["me"].get("/follow-ups?view=done").text))
    assert _state(db, f) == (False, None)


def test_old_rows_and_old_addresses_still_work(world, db):  # noqa: F811
    """끝낸 때를 모르는 옛 줄도 되돌릴 수 있고, 표시가 없는 옛 주소는 안내만 보인다."""
    from sqlalchemy import update

    f = _fu(db, world)
    _post(world["me"], f, "/follow-ups", done="1")
    db.execute(update(FollowUp).where(FollowUp.id == f.id).values(done_at=None))
    db.commit()
    fields = _undo(world["me"].get("/follow-ups?view=done").text)
    assert fields["seen"] == "0"
    for raw in (str(f.id), f"{f.id}.9.1", f"{f.id}.", "x.1.2", "." * 9):
        assert world["me"].get("/follow-ups", params={"fu_toggled": raw}).status_code == 200
        assert "data-just-done" not in world["me"].get("/follow-ups", params={"fu_toggled": raw}).text
    _post(world["me"], f, "/follow-ups?view=done", **fields)
    assert _state(db, f) == (False, None)
