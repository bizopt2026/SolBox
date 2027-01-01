"""되돌리기가 있는 나머지 자리 (2027-01-01): 그사이 다른 사람이 한 일은 돌리지 않고, 고른 것이 없으면 바꾸지 않는다."""
import re
from datetime import datetime

import pytest

from app import candidates, notices
from app.models import Memo, Solution
from tests.conftest import make_user
from tests.test_minutes import _memo
from tests.test_more_details_look import _dept
from tests.test_next_step_screens import _opp, world  # noqa: F401  (world 는 고정 장치)
from tests.test_opp_quick_edit import _form
from tests.test_win_undo import mate  # noqa: F401  (같은 팀의 다른 사람)

GONE = notices.NOTICES["link_undo_gone"][1]


def _flash_undo(page: str) -> dict | None:
    forms = re.findall(r'<form[^>]*action="([^"]+)" class="(?:stage-undo|inline-form flash-undo)".*?</form>', page, re.S)
    blocks = re.findall(r'<form[^>]*class="(?:stage-undo|inline-form flash-undo)".*?</form>', page, re.S)
    return {"url": forms[0], "data": dict(re.findall(r'name="(\w+)" value="([^"]*)"', blocks[0]))} if forms else None


def test_picked_solution_is_taken_back_only_by_the_one_who_picked_it(world, mate, db):  # noqa: F811
    """본부 건: 그사이 동료가 빼고 다시 고른 솔루션은 되돌리기가 빼지 않는다."""
    d, s, me = _dept(db), world["solution"], world["me"]
    add = lambda c: c.post(f"/dept-opportunities/{d.id}/candidates", data={"solution_id": str(s.id), "reason": ""}, follow_redirects=False).headers["location"]  # noqa: E731
    url = add(me)
    undo = _flash_undo(me.get(url).text)
    assert undo["data"] == {"undo": "1"} and _flash_undo(mate.get(url).text) is None
    assert GONE in mate.post(undo["url"], data=undo["data"]).text
    mate.post(f"/dept-opportunities/{d.id}/candidates/{s.id}/remove")
    assert GONE in me.post(undo["url"], data=undo["data"]).text  # 이미 빠졌다
    add(mate)
    assert GONE in me.post(undo["url"], data=undo["data"]).text and _flash_undo(me.get(url).text) is None
    db.expire_all()
    assert [c.solution_id for c in d.candidates] == [s.id]
    assert GONE not in mate.post(undo["url"], data=undo["data"]).text
    db.expire_all()
    assert d.candidates == []


def _material(db, name="원격 점검"):
    s = Solution(name=name, candidate_since=datetime.now(), origin_type="research", stage="intake")
    db.add(s)
    db.commit()
    return s


def test_attached_material_is_taken_back_only_by_the_one_who_attached_it(world, mate, db):  # noqa: F811
    from app import materials

    m, me = _material(db), world["me"]
    d = _dept(db)
    url, there = f"/materials/dept_opportunity/{d.id}", lambda: (db.expire_all(), materials.attached_ids(db, "dept_opportunity", d.id))[1]
    me.post(f"{url}/add", data={"material_ids": m.id, "back": "material"})
    undo = {"material_id": m.id, "back": "material", "undo": "1"}
    assert GONE in mate.post(f"{url}/remove", data=undo).text and there() == [m.id]
    mate.post(f"{url}/remove", data={"material_id": m.id})
    mate.post(f"{url}/add", data={"material_ids": m.id})
    assert GONE in me.post(f"{url}/remove", data=undo).text and there() == [m.id]
    assert GONE not in mate.post(f"{url}/remove", data=undo).text and there() == []
    assert GONE in mate.post(f"{url}/remove", data=undo).text  # 두 번째는 되돌릴 것이 없다


def test_quick_edit_undo_does_not_cover_a_colleagues_other_field(world, mate, db):  # noqa: F811
    """핵심 정보의 되돌리기를 본 뒤 동료가 다른 칸을 고쳤으면 그 글을 덮지 않고 견주게 한다."""
    me, o = world["me"], _opp(db, world, amount=100000000)
    url = f"/opportunities/{o.id}"
    me.post(url, data=_form(me.get(url).text, "amount", "ki-form") | {"amount": "2억"})
    fields = _form(me.get(f"{url}?did=amount").text, "amount", "ki-undo")
    mate.post(f"{url}/next-step", data={"next_step": "동료가 적은 일", "next_step_due": "2027-06-01"})
    r = me.post(url, data=fields)
    db.expire_all()
    assert r.status_code == 409 and o.amount == 200000000 and o.next_step == "동료가 적은 일"


@pytest.mark.parametrize("pick", ["none", "other"])
def test_skipped_memo_comes_back_only_for_its_owner(app, user_client, db, pick):
    make_user(db, "park")
    m = _memo(db, owner="park")
    m.skipped_at = at = datetime(2026, 12, 30, 9)
    db.commit()
    user_client.post("/memos/unskip", data={"pick": [] if pick == "none" else [str(m.id)]})
    db.expire_all()
    assert db.get(Memo, m.id).skipped_at == at


def test_moved_back_solutions_keep_what_was_written_meanwhile(admin_client, db, settings):
    """리서치 자료로 옮긴 뒤 누가 글을 고쳤어도 하나씩이나 한꺼번에 되돌리면 글은 그대로이고, 새로 담은 자료는 남는다."""
    db.add_all([Solution(name=f"옛 등록 {i}", origin_type="research" if i else None, description="리서치(2026-11-01)에서 등록") for i in range(3)])
    db.commit()
    one = db.query(Solution).filter_by(name="옛 등록 0").one().id
    admin_client.post("/research/candidates/move")
    admin_client.post(f"/research/candidates/{one}/move")
    new = _material(db, "새로 담은 자료").id
    db.expire_all()
    moved = candidates.undoable(db)
    for i in moved:
        db.get(Solution, i).summary = "그사이 고친 소개"
    db.commit()
    admin_client.post(f"/research/candidates/{one}/undo")
    db.expire_all()
    assert one in moved and candidates.undoable(db) == [i for i in moved if i != one]  # 하나씩 되돌린 것은 한꺼번에 되돌릴 목록에서 빠진다
    admin_client.post("/research/candidates/move/undo")
    db.expire_all()
    rows = {s.id: s for s in db.query(Solution).execution_options(**candidates.WITH)}
    assert len(moved) == 3 and all(not candidates.is_candidate(rows[i]) and rows[i].summary == "그사이 고친 소개" for i in moved)
    assert candidates.is_candidate(rows[new])
