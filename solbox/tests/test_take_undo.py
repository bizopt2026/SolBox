"""할 일을 내 담당으로 받은 뒤의 되돌리기 (2027-01-01): 받기 전의 담당(글과 계정)으로 돌아가고, 그사이 바뀐 줄은 그대로 두고 말한다."""
import re
import threading
from datetime import date
from urllib.parse import unquote

import pytest

from app import follow_ups as fu_lib, notices
from app.models import FollowUp, User
from tests.conftest import make_user
from tests.test_activity_strip import _record
from tests.test_next_step_screens import world  # noqa: F401  (world 는 고정 장치)
from tests.test_team_visibility import _login
from tests.test_win_undo import mate  # noqa: F401  (같은 팀의 다른 사람)

HOST, NONE = "http://testserver", notices.NOTICES["fu_unmine_none"][1]


def _rows(db, w, n=4):
    """동료의 일, 계정 없이 이름만 적힌 일, 담당이 없는 일, 내 이름만 적힌 일."""
    dana = db.query(User).filter_by(username="dana").one()
    a = _record(db, w, [(f"일 {i}", date.today()) for i in range(n)], customers=[w["customer"]])
    me = (w["hana"].name or w["hana"].username).strip()
    for f, (text, account) in zip(a.follow_ups, [("다나 책임", dana.id), ("박 과장", None), ("", None), (f"{me} 과장", None)]):
        f.owner, f.owner_user_id = text, account
    db.commit()
    return a.follow_ups


def _owners(db, fus):
    db.expire_all()
    return [(f.owner, f.owner_user_id) for f in fus]


def _saw(client, ids):
    """방금 연 화면이 줄마다 보내는 담당 표시."""
    with client.app.state.session_factory() as s:
        return [f"{i}.{fu_lib.owner_mark(s.get(FollowUp, i))}" for i in ids]


def _bulk(client, ids, action, here="/follow-ups?view=all", **more):
    if action == "mine":
        more.setdefault("saw", _saw(client, ids))
    return client.post("/follow-ups/bulk", data={"ids": ids, "action": action, **more}, headers={"referer": HOST + here}, follow_redirects=False).headers["location"]


def _undo(page: str) -> dict | None:
    """알림 안의 되돌리기 폼이 보내는 칸들."""
    forms = [x for x in re.findall(r'<form method="post" action="/follow-ups/bulk".*?</form>', page, re.S) if 'value="unmine"' in x]
    if not forms:
        return None
    pairs = re.findall(r'name="(\w+)" value="([^"]*)"', forms[0])
    assert {k for k, _ in pairs} == {"ids", "action"}  # 전 담당은 폼에 싣지 않는다
    return {"ids": [v for k, v in pairs if k == "ids"]}


def test_undo_gives_every_row_back_to_its_owner(world, mate, db):  # noqa: F811
    fus = _rows(db, world)
    before, ids = _owners(db, fus), [f.id for f in fus]
    url = _bulk(world["me"], ids, "mine")
    assert "다나" not in unquote(url) and "박 과장" not in unquote(url)
    assert {u for _, u in _owners(db, fus)} == {world["hana"].id}
    fields = _undo(world["me"].get(url).text)
    assert fields["ids"] == [str(i) for i in ids]
    back = _bulk(world["me"], fields["ids"], "unmine", url)
    assert _owners(db, fus) == before
    page = world["me"].get(back).text
    assert "담당이 처음대로 돌아왔어요" in page and _undo(page) is None and "view=all" in back


def test_rows_changed_since_are_left_and_counted(world, mate, db):  # noqa: F811
    """그사이 동료가 받았거나, 담당을 고쳤거나, 끝난 줄은 그대로 두고 몇 건인지 말한다."""
    fus = _rows(db, world)
    before, ids = _owners(db, fus), [f.id for f in fus]
    url = _bulk(world["me"], ids, "mine")
    form = _undo(world["me"].get(url).text)["ids"]
    _bulk(mate, ids[1:2], "mine")
    fus[2].owner = "이 대리"
    fus[3].done = True
    db.commit()
    now = _owners(db, fus)
    assert _undo(world["me"].get(url).text)["ids"] == form[:1]  # 다시 연 화면은 되돌릴 수 있는 줄만 담는다
    back = _bulk(world["me"], form, "unmine", url)
    assert _owners(db, fus) == [before[0], *now[1:]]
    assert "할 일 1건은 처음 담당으로 되돌렸어요. 3건은 그사이 바뀌었거나 끝나서 그대로 두었어요." in world["me"].get(back).text


@pytest.mark.parametrize("why", ["restart", "never", "gone"])
def test_undo_stops_when_the_owner_is_not_known(world, mate, db, why):  # noqa: F811
    """전 담당을 모르면(서버를 다시 켰거나 내가 받은 적이 없거나 그 계정이 없어졌으면) 담당을 지우지 않고 알린다."""
    fus = _rows(db, world, 1)
    if why == "gone":
        lee = make_user(db, "lee2")
        fus[0].owner, fus[0].owner_user_id = "이 대리", lee.id
        db.commit()
    if why == "never":
        fus[0].owner, fus[0].owner_user_id = "hana", world["hana"].id
        db.commit()
    else:
        _bulk(world["me"], [fus[0].id], "mine")
    if why == "restart":
        fu_lib._BEFORE.clear()
    if why == "gone":
        db.delete(lee)
        db.commit()
    now = _owners(db, fus)
    back = _bulk(world["me"], [fus[0].id], "unmine", blank=[fus[0].id], owner="박 과장", owner_user_id="1")  # 보낸 담당 값은 읽지 않는다
    assert _owners(db, fus) == now and NONE in world["me"].get(back).text
    if why != "gone":
        assert _undo(world["me"].get(f"/follow-ups?view=all&fu_taken={fus[0].id}&notice=fu_mine_n.1").text) is None


@pytest.mark.parametrize("ids", [[], ["x"], ["0"], ["99999"]])
def test_empty_or_unknown_rows_change_nothing(world, mate, db, ids):  # noqa: F811
    fus = _rows(db, world)
    before = _owners(db, fus)
    r = world["me"].post("/follow-ups/bulk", data={"ids": ids, "action": "unmine"}, follow_redirects=False)
    assert r.status_code in (303, 422) and _owners(db, fus) == before


def test_undo_is_only_for_the_one_who_took_it(world, mate, db):  # noqa: F811
    fus = _rows(db, world)
    ids = [f.id for f in fus]
    url = _bulk(world["me"], ids, "mine")
    now = _owners(db, fus)
    assert _undo(mate.get(url).text) is None
    _bulk(mate, ids, "unmine")
    assert _owners(db, fus) == now


def test_other_team_cannot_take_or_undo(app, world, mate, db):  # noqa: F811
    fus = _rows(db, world)
    make_user(db, "outside")
    other, ids = _login(app, "outside"), [f.id for f in fus]
    _bulk(world["me"], ids, "mine")
    now = _owners(db, fus)
    _bulk(other, ids, "unmine")
    _bulk(other, ids, "mine")
    assert other.post(f"/follow-ups/{ids[0]}/mine").status_code == 404 and _owners(db, fus) == now


@pytest.mark.parametrize("place", ["customer", "activity", "list"])
def test_one_row_button_stays_on_the_screen_and_can_be_undone(world, mate, db, place):  # noqa: F811
    """줄의 "내 담당으로"는 누른 화면에 남고, 그 알림에서 되돌릴 수 있다."""
    fus = _rows(db, world)
    f, before = fus[1], _owners(db, fus)
    here = {"customer": f"/customers/{world['customer'].id}", "activity": f"/activities/{f.activity_id}", "list": "/follow-ups?view=all"}[place]
    mark = fu_lib.owner_mark(f)
    if place == "customer":
        assert f'action="/follow-ups/{f.id}/mine" class="fu-mine"><input type="hidden" name="saw" value="{mark}">' in world["me"].get(here).text
    url = world["me"].post(f"/follow-ups/{f.id}/mine", data={"saw": mark}, headers={"referer": HOST + here}, follow_redirects=False).headers["location"]
    assert url.startswith(here) and _owners(db, fus)[1][1] == world["hana"].id
    page = world["me"].get(url).text
    assert "내 담당으로 받았어요" in page
    back = _bulk(world["me"], _undo(page)["ids"], "unmine", url)
    assert back.startswith(here) and _owners(db, fus) == before and "담당이 처음대로 돌아왔어요" in world["me"].get(back).text


def test_one_row_button_leaves_a_row_taken_meanwhile(world, mate, db):  # noqa: F811
    fus = _rows(db, world)
    here = f"/customers/{world['customer'].id}"
    mate.post(f"/follow-ups/{fus[1].id}/mine", data={"saw": fu_lib.owner_mark(fus[1])})
    fus[2].done = True
    db.commit()
    now = _owners(db, fus)
    for f, code in ((fus[1], "fu_mine_part.0.1"), (fus[2], "fu_mine_none")):
        r = world["me"].post(f"/follow-ups/{f.id}/mine", headers={"referer": HOST + here}, follow_redirects=False)
        assert f"notice={code}" in r.headers["location"] and _owners(db, fus) == now


def test_finishing_on_the_customer_page_can_be_undone_there(world, mate, db):  # noqa: F811
    fus = _rows(db, world)
    f, here = fus[0], f"/customers/{world['customer'].id}"
    url = world["me"].post(f"/follow-ups/{f.id}/toggle", headers={"referer": HOST + here}, follow_redirects=False).headers["location"]
    page = world["me"].get(url).text
    notice = page.split("fu-notice", 1)[1].split("</div>", 1)[0]
    seen = re.search(r'name="seen" value="(\d+)"', notice).group(1)
    assert url.startswith(here) and "끝냈어요" in notice
    back = world["me"].post(f"/follow-ups/{f.id}/toggle", data={"undo": "1", "seen": seen}, headers={"referer": HOST + url}, follow_redirects=False).headers["location"]
    db.expire_all()
    assert db.get(FollowUp, f.id).done is False and "되돌렸어요" in world["me"].get(back).text
    assert "fu-notice" not in world["me"].get(f"{here}?fu_toggled=99999").text


@pytest.mark.parametrize("path", ["one", "bulk", "mine-all"])
def test_two_people_taking_together_leave_one_owner_each(world, mate, db, monkeypatch, path):  # noqa: F811
    """둘 다 담당이 없는 것을 읽은 뒤에 받는다: 줄마다 한 사람만 받고, 못 받은 사람에게는 그렇다고 말하고 되돌리기도 내지 않는다."""
    fus = _rows(db, world)
    for f in fus:
        f.owner, f.owner_user_id = "", None
    db.commit()
    ids = [fus[0].id] if path == "one" else [f.id for f in fus]
    url, data = {"one": (f"/follow-ups/{ids[0]}/mine", {}), "bulk": ("/follow-ups/bulk", {"ids": ids, "action": "mine"}), "mine-all": ("/follow-ups/mine-all", {"ids": ids})}[path]
    ready, real, got, went = threading.Barrier(2), fu_lib.take, {}, {}

    def together(s, user, rows):
        assert all(f.owner_user_id is None for f in rows)
        ready.wait(10)
        got[user.id] = [f.id for f in real(s, user, rows)]
        return [s.get(FollowUp, i) for i in got[user.id]]

    monkeypatch.setattr(fu_lib, "take", together)
    people = {"hana": world["me"], "mate": mate}
    threads = [threading.Thread(target=lambda k=k, c=c: went.update({k: c.post(url, data=data, headers={"referer": HOST + "/follow-ups?view=all"}, follow_redirects=False).headers["location"]})) for k, c in people.items()]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert len(got) == 2 and sorted(i for v in got.values() for i in v) == sorted(ids)  # 빠진 줄도, 두 번 받은 줄도 없다
    db.expire_all()
    assert {f.id: f.owner_user_id for f in fus if f.id in ids} == {i: who for who, v in got.items() for i in v}
    for k, c in people.items():
        mine = got.get(world["hana"].id, []) if k == "hana" else next(v for who, v in got.items() if who != world["hana"].id)
        page = c.get(went[k]).text
        assert ("다른 사람이" in page or "그 사이 담당이 바뀌어" in page) is (len(mine) < len(ids)) and (_undo(page) or {"ids": []})["ids"] == [str(i) for i in mine]


def test_a_row_finished_or_rewritten_while_taking_stays(app, world, mate, db):  # noqa: F811
    """읽은 뒤 끝났거나 담당 글이 바뀐 줄은 받지 않고, 전 담당도 기억하지 않는다."""
    fus = _rows(db, world)
    ids = [f.id for f in fus]
    with app.state.session_factory() as s:
        me, rows = s.get(User, world["hana"].id), [s.get(FollowUp, i) for i in ids]
        assert all(f.activity for f in rows)
        s.commit()
        fus[0].done, fus[1].owner = True, "이 대리"
        db.commit()
        assert [f.id for f in fu_lib.take(s, me, rows)] == ids[2:]
        s.commit()
        assert {i for who, i in fu_lib._before(s) if who == me.id} == set(ids[2:])
    assert _owners(db, fus)[1] == ("이 대리", None)


def _list_saw(page: str) -> list[str]:
    bar = page.split('id="fu-bulk"', 1)[1].split("</form>", 1)[0]
    return re.findall(r'name="saw" value="([^"]+)"', bar)


def test_picking_from_the_list_leaves_rows_whose_owner_changed(world, mate, db):  # noqa: F811
    """목록을 연 뒤 담당(계정이나 글)이 달라진 줄은 두고 몇 건인지 말한다. 그대로인 줄은 동료의 것이라도 고른 대로 받는다."""
    fus = _rows(db, world)
    ids, before = [f.id for f in fus], _owners(db, fus)
    page = world["me"].get("/follow-ups?view=all").text
    saw = _list_saw(page)
    assert sorted(saw) == sorted(_saw(world["me"], ids)) and not any("다나" in x or "박" in x for x in saw)
    _bulk(mate, ids[2:3], "mine")
    fus[1].owner = "이 대리"
    db.commit()
    now = _owners(db, fus)
    url = _bulk(world["me"], ids, "mine", saw=saw)
    assert "fu_mine_kept.2.2" in url and "대리" not in unquote(url) and _owners(db, fus)[1:3] == now[1:3]
    assert [u for _, u in _owners(db, fus)][::3] == [world["hana"].id] * 2
    page = world["me"].get(url).text
    assert "할 일 2건을 받았어요. 2건은 그 사이 담당이 바뀌어 그대로 두었어요." in page
    _bulk(world["me"], _undo(page)["ids"], "unmine", url)
    assert _owners(db, fus) == [before[0], *now[1:3], before[3]]
    url = _bulk(world["me"], ids[1:2], "mine", saw=saw)
    assert "fu_mine_kept.0.1" in url and "fu_taken" not in url and "그 사이 담당이 바뀌어 그대로 두었어요" in world["me"].get(url).text


@pytest.mark.parametrize("sent", [[], [""], ["x"], ["1"], [".", "1.", "0.0.x"]])
def test_a_list_without_what_was_seen_takes_only_free_rows(world, mate, db, sent):  # noqa: F811
    """본 담당이 오지 않은 옛 화면은 아직 담당이 없거나 내 이름만 적힌 줄만 받는다."""
    fus = _rows(db, world)
    ids, before = [f.id for f in fus], _owners(db, fus)
    url = _bulk(world["me"], ids, "mine", saw=sent)
    assert "fu_mine_kept.2.2" in url and _owners(db, fus)[:2] == before[:2] and {u for _, u in _owners(db, fus)[2:]} == {world["hana"].id}


def test_one_row_button_checks_the_owner_it_showed(world, mate, db):  # noqa: F811
    fus = _rows(db, world)
    f, mark = fus[1], fu_lib.owner_mark(fus[1])
    f.owner = "이 대리"
    db.commit()
    now = _owners(db, fus)
    for data in ({"saw": mark}, {}):  # 본 담당이 다르거나, 오지 않았다
        r = world["me"].post(f"/follow-ups/{f.id}/mine", data=data, follow_redirects=False)
        assert "fu_mine_kept.0.1" in r.headers["location"] and _owners(db, fus) == now
    world["me"].post(f"/follow-ups/{f.id}/mine", data={"saw": fu_lib.owner_mark(f)})
    world["me"].post(f"/follow-ups/{fus[2].id}/mine")  # 담당이 없는 줄은 옛 화면에서도
    assert {u for _, u in _owners(db, fus)[1:3]} == {world["hana"].id}


@pytest.mark.parametrize("how", ["again", "due"])
def test_a_row_given_to_me_again_is_not_sent_back(world, mate, db, how):  # noqa: F811
    """받은 뒤 그 줄이 한 번이라도 바뀌었으면(다른 사람에게 갔다가 다시 나에게 온 것도) 옛 되돌리기가 처음 담당에게 돌려보내지 않는다."""
    fus = _rows(db, world)
    ids = [f.id for f in fus[:2]]
    url = _bulk(world["me"], ids, "mine")
    form = _undo(world["me"].get(url).text)["ids"]
    f, text = db.get(FollowUp, ids[0]), _owners(db, fus)[0][0]
    if how == "again":
        f.owner, f.owner_user_id = "이 대리", None
        db.commit()
        f.owner, f.owner_user_id = text, world["hana"].id
    else:
        f.due = date(2027, 3, 2)
    db.commit()
    now = _owners(db, fus)
    assert now[0] == (text, world["hana"].id) and _undo(world["me"].get(url).text)["ids"] == form[1:]
    back = _bulk(world["me"], form, "unmine", url)
    assert _owners(db, fus)[0] == now[0] and _owners(db, fus)[1] == ("박 과장", None) and "fu_unmine_part.1.1" in back
