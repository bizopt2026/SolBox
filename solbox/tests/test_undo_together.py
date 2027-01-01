"""되돌리기와 동료의 저장이 겹칠 때 (2027-01-01): 되돌리기가 본 것은 저장할 때까지 그대로다. 먼저 저장한 글은 지워지지 않고, 나중에 온 저장은 그 결과를 보고 답한다."""
import re
import threading

import pytest

from app import dept_opps, follow_ups, materials, research_materials, said
from app.models import CandidateItem, FollowUp, MaterialUse, Solution
from tests.conftest import nloc
from tests.test_followup_undo import _fu, _post as _toggle
from tests.test_more_details_look import _dept
from tests.test_next_step_screens import _opp, world  # noqa: F401  (world 는 고정 장치)
from tests.test_pick_undo import KEPT, _fields, _undo
from tests.test_research_screen import _all, _pick, _run, _trend
from tests.test_undo_places import _material
from tests.test_win_undo import _last, _state, _win, mate  # noqa: F401  (mate = 같은 팀의 다른 사람)

WAIT = 0.4  # 동료의 저장이 끼어들 수 있으면 이 안에 끝난다


@pytest.fixture
def together(monkeypatch):
    """`module.name`(되돌려도 되는지 보는 곳)이 막 답한 뒤, 되돌리기가 저장하기 전에 `do` 를 다른 요청으로 보낸다. 그 답을 모은 목록을 돌려준다."""
    threads = []

    def arm(module, name, do):
        real, got = getattr(module, name), []

        def seen(*args, **kwargs):
            out = real(*args, **kwargs)
            if not threads:
                threads.append(threading.Thread(target=lambda: got.append(do())))
                threads[0].start()
                threads[0].join(WAIT)
            return out

        monkeypatch.setattr(module, name, seen)
        return got

    yield arm, lambda: [t.join(20) for t in threads]


def _edit_form(client, s, **values):
    """열어 둔 수정 화면이 보낼 칸."""
    rev = re.search(r'name="_rev" value="([^"]*)"', client.get(f"/solutions/{s.id}/edit").text).group(1)
    return {"name": s.name, "summary": s.summary, "description": s.description, "stage": s.stage, "_rev": rev, **values}


@pytest.fixture
def picked(world, db):  # noqa: F811
    me = world["me"]
    run, rep = _run(db, _trend("작은 설비 원격 점검"))
    fields = _fields(me.get(_pick(me, run, rep).headers["location"]).text)
    return run, fields, _all(db)[0]


SAVES = {"text": {"summary": "동료가 고친 소개"}, "name": {"name": "동료가 바꾼 이름"}}


@pytest.mark.parametrize("what", ["text", "name", "memo", "link", "item"])
def test_a_save_while_taking_back_a_material_is_never_lost(world, mate, db, together, picked, what):  # noqa: F811
    """지우기로 정한 뒤에 온 저장은 "지운 기록"이라는 답을 받는다: 저장됐다고 하고 지워지는 일이 없다."""
    run, fields, s = picked
    arm, finish = together
    sid, d = s.id, _dept(db)
    other, rep = _run(db, _trend("작은 설비 원격 점검 계약"))
    form = _edit_form(mate, s, **SAVES.get(what, {}))
    do = {"memo": lambda: mate.post(f"/research/candidates/{sid}/memo", data={"memo": "동료의 메모"}, follow_redirects=False),
          "link": lambda: mate.post(f"/materials/dept_opportunity/{d.id}/add", data={"material_ids": sid}, follow_redirects=False),
          "item": lambda: _pick(mate, other, rep, choice=sid)}.get(what, lambda: mate.post(f"/solutions/{sid}", data=form, follow_redirects=False))
    got = arm(research_materials, "can_unpick", do)
    back = _undo(world["me"], run, fields)
    finish()
    db.expire_all()
    assert "candidate_unpicked" in back and db.get(Solution, sid) is None
    assert len(got) == 1 and (got[0].status_code in (404, 409) or "none" in nloc(got[0]))
    assert db.query(MaterialUse).count() == 0 and db.query(CandidateItem).count() == 0


@pytest.mark.parametrize("what", ["text", "name"])
def test_a_save_just_before_taking_back_is_seen(world, mate, db, monkeypatch, picked, what):  # noqa: F811
    """되돌리기가 그 자료를 읽은 바로 뒤, 잠그기 전에 저장된 글은 지우지 않고 알린다."""
    from app.routers import research

    run, fields, s = picked
    form, real = _edit_form(mate, s, **SAVES[what]), research.guards.hold

    def hold(session, obj):
        assert mate.post(f"/solutions/{s.id}", data=form, follow_redirects=False).status_code == 303
        real(session, obj)

    monkeypatch.setattr(research.guards, "hold", hold)
    page = world["me"].get(_undo(world["me"], run, fields)).text
    db.expire_all()
    (key, value), = SAVES[what].items()
    assert KEPT in page and getattr(db.get(Solution, s.id), key) == value


def test_pressing_together_keeps_one_story(world, mate, db, picked):  # noqa: F811
    """두 사람이 정말로 함께 눌러도: 저장됐으면 자료가 그 글로 남고, 지워졌으면 저장됐다고 하지 않는다."""
    run, fields, s = picked
    sid, form, gate, got = s.id, _edit_form(mate, s, name="동료가 바꾼 이름"), threading.Barrier(2), {}

    def press(key, do):
        gate.wait(10)
        got[key] = do()

    jobs = [threading.Thread(target=press, args=("undo", lambda: _undo(world["me"], run, fields))),
            threading.Thread(target=press, args=("save", lambda: mate.post(f"/solutions/{sid}", data=form, follow_redirects=False).status_code))]
    [t.start() for t in jobs]
    [t.join(20) for t in jobs]
    db.expire_all()
    left = db.get(Solution, sid)
    assert (got["save"] == 303) is (left is not None) and ("candidate_unpicked" in got["undo"]) is (left is None)
    assert left is None or left.name == "동료가 바꾼 이름"


def test_links_made_again_while_taking_back_stay(world, mate, db, together):  # noqa: F811
    """본부 건에 고른 솔루션: 내 것을 빼는 사이에 동료가 빼고 다시 골랐으면 동료가 고른 것이 남는다."""
    arm, finish = together
    d, s = _dept(db), world["solution"]
    pick = lambda c: c.post(f"/dept-opportunities/{d.id}/candidates", data={"solution_id": str(s.id), "reason": ""}, follow_redirects=False)  # noqa: E731
    pick(world["me"])
    arm(dept_opps, "picked_by", lambda: (mate.post(f"/dept-opportunities/{d.id}/candidates/{s.id}/remove"), pick(mate)))
    world["me"].post(f"/dept-opportunities/{d.id}/candidates/{s.id}/remove", data={"undo": "1"})
    finish()
    db.expire_all()
    assert [c.solution_id for c in d.candidates] == [s.id]


def test_material_attached_again_while_taking_back_stays(world, mate, db, together):  # noqa: F811
    arm, finish = together
    d, m = _dept(db), _material(db)
    url, data = f"/materials/dept_opportunity/{d.id}", {"material_id": m.id}
    world["me"].post(f"{url}/add", data={"material_ids": m.id})
    arm(materials, "attached_by", lambda: (mate.post(f"{url}/remove", data=data), mate.post(f"{url}/add", data={"material_ids": m.id})))
    world["me"].post(f"{url}/remove", data={**data, "undo": "1"})
    finish()
    db.expire_all()
    assert materials.attached_ids(db, "dept_opportunity", d.id) == [m.id]


def test_note_written_while_the_win_is_undone_is_not_wiped(world, mate, db, together):  # noqa: F811
    """수주를 되돌리는 사이에 동료가 메모를 저장하면 저장됐다고 하지 않고 화면을 견주게 한다."""
    arm, finish = together
    o = _opp(db, world, stage="negotiating")
    _win(world["me"], o)
    rev = re.search(r'name="_rev" value="([^"]*)"', mate.get(f"/opportunities/{o.id}/edit").text).group(1)
    got = arm(said, "stage_kept", lambda: mate.post(f"/opportunities/{o.id}", data={"name": o.name, "customer_id": o.customer_id, "win": "1", "note": "동료 메모", "_rev": rev}, follow_redirects=False))
    world["me"].post(f"/opportunities/{o.id}/stage", data={"stage": "negotiating", "undo": "1", "change": str(_last(db, o))})
    finish()
    assert _state(db, o)[0] == "negotiating" and [r.status_code for r in got] == [409]


def test_task_finished_again_while_taking_back_stays_finished(world, mate, db, together):  # noqa: F811
    """끝낸 일을 되돌리는 사이에 동료가 되돌리고 다시 끝냈으면 동료의 완료가 남는다."""
    arm, finish = together
    f = _fu(db, world)
    _toggle(world["me"], f, "/follow-ups", done="1")
    db.expire_all()
    seen = follow_ups.done_mark(db.get(FollowUp, f.id))
    arm(follow_ups, "done_mark", lambda: (_toggle(mate, f, "/follow-ups", undo="1", seen=seen), _toggle(mate, f, "/follow-ups", done="1")))
    _toggle(world["me"], f, "/follow-ups", undo="1", seen=seen)
    finish()
    db.expire_all()
    assert db.get(FollowUp, f.id).done is True
