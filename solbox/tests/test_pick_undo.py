"""리서치 자료 담기·보관의 되돌리기 (2027-01-01): 그사이 다른 사람이 고쳤거나 묶었으면 되돌리지 않고 알린다."""
import re

import pytest

from app import notices
from app.models import CandidateItem, Solution, User
from tests.conftest import make_user, nloc
from tests.test_research_screen import _all, _material, _pick, _run, _trend
from tests.test_team_visibility import _login

KEPT, SHELF_KEPT = (notices.NOTICES[k][1] for k in ("candidate_unpick_kept", "candidate_shelf_kept"))


@pytest.fixture
def mate(app, db, user_client):
    """자료를 함께 쓰는 다른 사람."""
    make_user(db, "dana")
    return _login(app, "dana")


def _fields(page: str) -> dict | None:
    form = re.search(r'<form[^>]*class="inline-form stage-undo".*?</form>', page, re.S)
    return dict(re.findall(r'name="(\w+)" value="([^"]*)"', form.group(0))) if form else None


def _edit(client, db, s, **values):
    """수정 화면에서 그 자료의 글을 고친다."""
    page = client.get(f"/solutions/{s.id}/edit").text
    rev = re.search(r'name="_rev" value="([^"]*)"', page).group(1)
    r = client.post(f"/solutions/{s.id}", data={"name": s.name, "summary": s.summary, "description": s.description, "stage": s.stage, "_rev": rev, **values}, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()


def _undo(client, run, fields):
    return client.post(f"/research/runs/{run.id}/candidate/undo", data=fields, follow_redirects=False).headers["location"]


@pytest.mark.parametrize("what", [{"summary": "동료가 고친 소개"}, {"name": "동료가 바꾼 이름"}, {"description": "동료가 쓴 설명"}])
def test_undo_keeps_what_a_colleague_changed(user_client, mate, db, what):
    run, rep = _run(db, _trend("작은 설비 원격 점검"))
    url = _pick(user_client, run, rep).headers["location"]
    fields, s = _fields(user_client.get(url).text), _all(db)[0]
    _edit(mate, db, s, **what)
    assert _fields(user_client.get(url).text) is None  # 다시 연 화면에는 버튼이 없다
    back = _undo(user_client, run, fields)
    kept = _all(db)
    assert len(kept) == 1 and all(getattr(kept[0], k) == v for k, v in what.items()) and KEPT in user_client.get(back).text


def test_undo_keeps_my_own_later_text(user_client, db):
    run, rep = _run(db, _trend("작은 설비 원격 점검"))
    fields = _fields(user_client.get(_pick(user_client, run, rep).headers["location"]).text)
    _edit(user_client, db, _all(db)[0], summary="내가 고친 소개")
    _undo(user_client, run, fields)
    assert [s.summary for s in _all(db)] == ["내가 고친 소개"]


def test_undo_works_when_nothing_changed(user_client, mate, db):
    run, rep = _run(db, _trend("작은 설비 원격 점검"))
    url = _pick(user_client, run, rep).headers["location"]
    fields = _fields(user_client.get(url).text)
    assert _fields(mate.get(url).text) is None  # 되돌리기는 담은 사람에게만
    assert "candidate_unpick_kept" in _undo(mate, run, fields) and len(_all(db)) == 1
    assert "candidate_unpicked" in _undo(user_client, run, fields) and _all(db) == []


def _join(client, db, shelved=False):
    """있던 자료에 새 조사의 항목을 묶는다."""
    _r, _p, s = _material(client, db, days=7)
    if shelved:
        client.post(f"/research/candidates/{s.id}/shelf", data={"on": "1"})
    run, rep = _run(db, _trend("작은 설비 원격 점검 서비스"))
    url = _pick(client, run, rep, choice=s.id).headers["location"]
    return s, run, url, _fields(client.get(url).text)


def test_only_the_one_who_joined_can_take_it_apart(user_client, mate, db):
    s, run, url, fields = _join(user_client, db)
    assert _fields(mate.get(url).text) is None and "candidate_unpick_kept" in _undo(mate, run, fields)
    assert db.query(CandidateItem).count() == 1
    _edit(mate, db, db.get(Solution, s.id), summary="동료가 고친 소개")
    assert "candidate_unpicked" in _undo(user_client, run, fields)  # 묶은 줄만 푼다: 동료가 고친 글은 그대로
    assert db.query(CandidateItem).count() == 0 and _all(db)[0].summary == "동료가 고친 소개"


@pytest.mark.parametrize("what", ["text", "item"])
def test_undo_does_not_shelve_what_a_colleague_is_using(user_client, mate, db, what):
    s, run, _url, fields = _join(user_client, db, shelved=True)
    assert fields["shelf"] == "1"
    if what == "text":
        _edit(mate, db, db.get(Solution, s.id), summary="동료가 고친 소개")
    else:
        other, rep = _run(db, _trend("작은 설비 원격 점검 계약"))
        _pick(mate, other, rep, choice=s.id)
    n = db.query(CandidateItem).count()
    assert KEPT in user_client.get(_undo(user_client, run, fields)).text
    assert _all(db)[0].candidate_shelved_at is None and db.query(CandidateItem).count() == n


def test_shelf_undo_stops_after_a_colleague_changed_it(user_client, mate, db):
    _r, _p, s = _material(user_client, db)
    here = {"referer": "http://testserver/research/candidates"}
    shelve = lambda c: nloc(c.post(f"/research/candidates/{s.id}/shelf", data={"on": "1"}, headers=here, follow_redirects=False))  # noqa: E731
    url = shelve(user_client)
    page = user_client.get(url + "&nt=" + str(int(__import__("time").time()))).text
    form = _fields(page)
    assert form == {"undo": "1", "seen": _all(db)[0].candidate_shelved_at.isoformat()}
    mate.post(f"/research/candidates/{s.id}/shelf")
    shelve(mate)
    r = user_client.post(f"/research/candidates/{s.id}/shelf", data=form, headers=here, follow_redirects=False)
    assert _all(db)[0].candidate_shelved_at is not None and SHELF_KEPT in user_client.get(r.headers["location"]).text
    r = mate.post(f"/research/candidates/{s.id}/shelf", data={"undo": "1", "seen": _all(db)[0].candidate_shelved_at.isoformat()}, headers=here, follow_redirects=False)
    assert "candidate_unshelved" in nloc(r) and _all(db)[0].candidate_shelved_at is None


@pytest.mark.parametrize("item", ["", "x", "0-trend-0", "999-trend-0"])
def test_empty_or_wrong_item_changes_nothing(user_client, db, item):
    run, _rep, s = _material(user_client, db)
    user_client.post(f"/research/runs/{run.id}/candidate/undo", data={"material_id": s.id, "item": item}, follow_redirects=False)
    assert len(_all(db)) == 1


def test_undo_keeps_a_new_name_even_after_i_touched_it_again(user_client, mate, db):
    """동료가 이름만 고친 것도 고친 것이다: 그 뒤에 내가 그 자료를 다시 만졌어도 지우지 않는다. 이름을 도로 돌려놓았으면 되돌릴 수 있다."""
    run, rep = _run(db, _trend("작은 설비 원격 점검"))
    fields = _fields(user_client.get(_pick(user_client, run, rep).headers["location"]).text)
    s = _all(db)[0]
    old = s.name
    _edit(mate, db, s, name="동료가 바꾼 이름")
    for on in ("1", ""):
        user_client.post(f"/research/candidates/{s.id}/shelf", data={"on": on})
    db.expire_all()
    me = db.query(User).filter_by(username="kim").one()
    assert _all(db)[0].updated_by_id == me.id
    back = _undo(user_client, run, fields)
    assert [x.name for x in _all(db)] == ["동료가 바꾼 이름"] and KEPT in user_client.get(back).text
    _edit(user_client, db, _all(db)[0], name=old)
    assert "candidate_unpicked" in _undo(user_client, run, fields) and _all(db) == []
