"""수주한 뒤와 실패로 바꿀 때의 안내 (2027-01-01): 계약, 나중에 더한 솔루션, 실적에 남는 결재일, 그사이 지워진 기록. 이름은 모두 지어낸 것이다."""
import re
import sqlite3
from datetime import date, datetime, timedelta

from sqlalchemy import event

from app import goals, guards, next_step as ns, ontology
from app.models import Contract, LinkChange, Opportunity, OpportunityStageChange, Project, Solution
from tests.test_next_step_screens import _opp, world  # noqa: F401  (world 는 고정 장치)

MILLION = 1_000_000


def _won(db, w, **kw):
    return _opp(db, w, stage="won", next_step="", won_approved_on=date(2027, 1, 4), won_amount=300 * MILLION, **kw)


def _contract(db, w, opps=(), projects=(), **kw):
    c = Contract(**{"name": "가나시 계약", "customer_id": w["customer"].id, "created_by_id": w["hana"].id, "amount": 300 * MILLION, "status": "signed", **kw})
    c.opportunities, c.projects = list(opps), list(projects)
    db.add(c)
    db.commit()
    return c


def _project(db, w, o):
    p = Project(name="가나시 주차장 구축", customer_id=w["customer"].id, created_by_id=w["hana"].id)
    db.add(p)
    db.flush()
    o.project_id = p.id
    db.commit()
    return p


def _card(page):
    return page.split('id="win"', 1)[1].split("</section>", 1)[0]


def test_one_name_for_each_date(world, db):
    """두 날짜는 어디서나 한 이름이다. 적는 칸의 이름만 무엇을 적는지 말한다."""
    o = _opp(db, world, stage="negotiating", expected_close=date(2027, 1, 20))
    me, url = world["me"], f"/opportunities/{o.id}"
    assert (ontology.prop("opportunity", "expected_close"), ontology.prop("opportunity", "won_approved_on")) == ("결정될 날", "결재일")
    for path in (url, f"{url}/edit", "/opportunities", "/opportunities?view=board", "/opportunities/analysis"):
        html = me.get(path).text
        assert not re.search("예상 수주일|예상 날짜|결정될 것 같은 날|품의 결재일", html), path
    assert "결정될 날" in me.get(f"{url}/edit").text and "사내 결재가 난 날" in me.get(f"{url}/close?to=won").text
    w = _won(db, world, name="다른 건")
    html = me.get(f"/opportunities/{w.id}").text
    assert "결재일" in html and ">수주일<" not in html and "품의 결재일" not in html


def test_contract_on_the_project_is_not_asked_for_again(world, db):
    o = _won(db, world)
    p = _project(db, world, o)
    c = _contract(db, world, projects=[p])
    task = next(t for t in ns.won_state(db, world["hana"], o) if t.code == "contract")
    assert task.done and task.records == (c,) and task.detail == ns.FROM_PROJECT
    html = world["me"].get(f"/opportunities/{o.id}").text
    assert "계약서를 올려요" not in html and "프로젝트에 이어 둔 계약이에요." in _card(html)


def test_contract_of_another_deal_or_another_team_is_not_borrowed(world, db):
    """같은 프로젝트라도 다른 영업기회의 계약이거나 내가 볼 수 없는 계약이면, 있다고 말하지 않고 그대로 올리라고 한다."""
    o = _won(db, world)
    p = _project(db, world, o)
    _contract(db, world, opps=[_opp(db, world, name="다른 건")], projects=[p])
    hidden = _contract(db, world, projects=[p], name="비공개 계약", created_by_id=world["sechan"].id)
    hidden.team_id = world["sechan"].team_id
    db.commit()
    task = next(t for t in ns.won_state(db, world["hana"], o) if t.code == "contract")
    html = world["me"].get(f"/opportunities/{o.id}").text
    assert not task.done and task.detail == "" and "비공개 계약" not in html


def test_contract_that_cannot_be_compared_asks_to_look(world, db):
    o = _won(db, world)
    _project(db, world, o)
    c = _contract(db, world, opps=[o], currency="USD")
    me, url = world["me"], f"/opportunities/{o.id}"
    card = _card(me.get(url).text)
    assert ns.NOT_COMPARED in card and "금액만 확인해 주세요" in card and "모두 끝났어요" not in card
    c.currency = ontology.CONTRACT_CURRENCY_DEFAULT
    db.commit()
    card = _card(me.get(url).text)
    assert ns.NOT_COMPARED not in card and "모두 끝났어요" in card


def test_solution_added_after_the_win_says_it_is_not_counted(world, db):
    from app import pipeline_stats as ps

    o = _opp(db, world, stage="negotiating")
    o.solutions = [world["solution"]]
    db.commit()
    me = world["me"]
    me.post(f"/opportunities/{o.id}/close", data={"stage": "won", "reason": "other"})
    assert 'id="late-solutions"' not in me.get(f"/opportunities/{o.id}").text
    row = db.query(OpportunityStageChange).filter_by(opportunity_id=o.id, to_stage="won").one()
    row.changed_at = datetime.now() - timedelta(hours=1)
    for link in db.query(LinkChange).filter_by(relation="R28", a_id=o.id):  # 처음 이은 솔루션은 수주하기 전부터 있었다
        link.changed_at = datetime.now() - timedelta(hours=2)
    late = Solution(name="충전기 관제")
    db.add(late)
    db.flush()
    db.refresh(o)
    o.solutions = [*o.solutions, late]
    db.commit()
    html = me.get(f"/opportunities/{o.id}").text
    assert "충전기 관제는 수주한 뒤에 더해서, 영업기회 분석의 솔루션 조합에는 세지 않아요." in html
    assert ps.combos(db, [o], world["hana"])["rows"] == []  # 말과 셈이 같다


def test_solution_linked_to_an_empty_win_is_counted(world, db):
    """솔루션 없이 수주를 먼저 적고 나중에 이은 것은 세므로 아무 말도 하지 않는다."""
    o = _opp(db, world, stage="negotiating")
    world["me"].post(f"/opportunities/{o.id}/close", data={"stage": "won", "reason": "other"})
    db.query(OpportunityStageChange).filter_by(opportunity_id=o.id, to_stage="won").one().changed_at = datetime.now() - timedelta(hours=1)
    db.refresh(o)
    o.solutions = [world["solution"]]
    db.commit()
    assert 'id="late-solutions"' not in world["me"].get(f"/opportunities/{o.id}").text


def test_losing_a_dated_win_asks_about_the_result(world, db):
    """결재일이 있는 건을 실패로 바꾸면 실적에 남는다고 말하고, 고른 때만 결재일을 비운다."""
    me = world["me"]
    count = lambda: next(m for m in goals.progress(db, 2027, date(2027, 6, 1))["metrics"] if m.code == "won").count  # noqa: E731
    for drop, left in (("", 1), ("1", 0)):
        o = _won(db, world, name=f"건 {left}")
        page = me.get(f"/opportunities/{o.id}/close?to=lost").text
        assert "2027년 수주 실적에는 그대로 남아요" in page and 'name="drop_win" value="1">' in page  # 처음에는 꺼져 있다
        again = me.post(f"/opportunities/{o.id}/close", data={"stage": "lost", "reason": "", "drop_win": "1"}).text
        assert 'name="drop_win" value="1" checked' in again
        me.post(f"/opportunities/{o.id}/close", data={"stage": "lost", "reason": "price", **({"drop_win": drop} if drop else {})})
        db.expire_all()
        o = db.get(Opportunity, o.id)
        assert (o.stage, o.won_approved_on is not None, o.won_amount) == ("lost", bool(left), 300 * MILLION)
        assert count() == left
        me.post(f"/opportunities/{o.id}/stage", data={"stage": "won", "undo": "1"})  # 되돌리면 비운 결재일도 돌아온다
        db.expire_all()
        o = db.get(Opportunity, o.id)
        assert (o.stage, str(o.won_approved_on), count()) == ("won", "2027-01-04", 1)
        db.delete(o)
        db.commit()
    plain = _opp(db, world, stage="negotiating")
    assert "drop_win" not in me.get(f"/opportunities/{plain.id}/close?to=lost").text
    assert "drop_win" not in me.get(f"/opportunities/{_won(db, world).id}/close?to=won").text


def test_record_deleted_while_saving_says_so(app, world, db):
    o = _opp(db, world)
    oid, path = o.id, str(app.state.settings.db_path)

    def drop(session):
        raw = sqlite3.connect(path)
        raw.execute("DELETE FROM opportunities WHERE id = ?", (oid,))
        raw.commit()
        raw.close()

    factory = app.state.session_factory
    event.listen(factory, "after_commit", drop)
    try:
        r = world["me"].post(f"/opportunities/{oid}/next-step", data={"next_step": "회신 받기"}, follow_redirects=False)
    finally:
        event.remove(factory, "after_commit", drop)
    assert r.status_code == 409 and guards.GONE_TEXT in r.text


def test_other_errors_of_the_same_kind_stay_server_errors():
    from sqlalchemy.exc import InvalidRequestError
    from sqlalchemy.orm.exc import StaleDataError

    assert guards.is_gone_error(StaleDataError("x")) and not guards.is_gone_error(InvalidRequestError("This session is in a bad state"))
