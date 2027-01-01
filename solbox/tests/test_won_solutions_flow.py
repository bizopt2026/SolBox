"""수주한 솔루션 (2027-01-01, app/won_solutions.py): 수주 화면에서 남기고, 나중에 고치고, 되돌리고, 조합을 세는 길. 이름은 모두 지어낸 것이다."""
import re
from datetime import datetime

import pytest

from app import matching, ontology, past_results, pipeline_stats as ps, won_solutions as won
from app.knowledge import KnowledgeMirror
from app.models import CustomerNeed, Opportunity, OpportunityStageChange, OpportunityWonSolutionChange, Partner, Proposal, Solution, SolutionField
from tests.conftest import make_user
from tests.test_next_step_screens import _opp, world  # noqa: F401  (world 는 고정 장치)
from tests.test_team_visibility import _login
from tests.test_win_undo import _last, _state, _undo


@pytest.fixture
def s(db):
    field = SolutionField(name="주차", sort_order=1)
    partner = Partner(name="지어낸 파트너")
    rows = [Solution(name=n, partner=partner, field=field) for n in ("가 냉방", "나 주차", "다 출입")]
    db.add_all(rows)
    db.commit()
    return rows


def _ids(o, db):
    db.expire_all()
    o = db.get(Opportunity, o.id)
    return won.of(db, o)


def _form(page):
    """수주 화면이 그대로 보낼 솔루션 칸."""
    box = re.search(r'<fieldset class="reason-pick won-pick.*?</fieldset>\s*(?:</details>)?', page, re.S)[0]
    first = re.search(r'name="won_first" value="([^"]*)"', box)
    return {"won_pick": "1", **({"won_first": first[1]} if first else {}), "won_solution_ids": re.findall(r'name="won_solution_ids" value="(\d+)" checked', box)}


def _close(me, o, **kw):
    data = {"stage": "won", "reason": "other", "joint": "1", **kw}
    return me.post(f"/opportunities/{o.id}/close", data=data, follow_redirects=False).headers["location"]


def _two(db, world, s, **kw):  # noqa: F811
    o = _opp(db, world, **{"stage": "negotiating", **kw})
    o.solutions = s[:2]
    db.commit()
    return o


def test_win_keeps_the_reviewed_ones_without_calling_them_confirmed(world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    page = me.get(f"/opportunities/{o.id}/close?to=won").text
    sent = _form(page)
    assert sent["won_solution_ids"] == [str(s[0].id), str(s[1].id)] and "미리 골라 뒀어요. 모르면 그대로 두세요. 나중에 고칠 수 있어요." in page and "이름 바꾸거나 만들지 않기" in page
    page = me.get(_close(me, o, **sent)).text
    assert _ids(o, db) == ("kept", {s[0].id, s[1].id})
    row = page[page.index('id="won-solutions"'):][:1500]
    assert "가 냉방" in row and "미리 골라 둔 그대로예요. 실제와 같나요?" in row and "맞아요" in row
    combo = ps.combos(db, [db.get(Opportunity, o.id)])["rows"][0]
    assert combo.basis == "검토 기준"


def test_one_press_confirms_and_can_be_undone(world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    page = me.get(_close(me, o, **_form(me.get(f"/opportunities/{o.id}/close?to=won").text))).text
    box = re.search(r'class="won-sure">(.*?)</form>', page, re.S)[1]
    sent = {"_rev": re.search(r'name="_rev" value="([^"]+)"', box)[1], "won_pick": "1", "won_solution_ids": re.findall(r'name="won_solution_ids" value="(\d+)"', box)}
    r = me.post(f"/opportunities/{o.id}/won-solutions", data=sent, follow_redirects=False)
    done = me.get(r.headers["location"]).text
    assert _ids(o, db) == ("picked", {s[0].id, s[1].id}) and "수주한 솔루션을 남겼어요. 분석의 &#34;함께 수주된 솔루션&#34;에 쓰여요." in done and "실제와 같나요" not in done
    assert ps.combos(db, [db.get(Opportunity, o.id)])["rows"][0].basis == ""
    key = re.search(r'name="undo" value="(\d+)"', done)[1]
    me.post(f"/opportunities/{o.id}/won-solutions", data={"undo": key})
    assert _ids(o, db) == ("kept", {s[0].id, s[1].id})
    assert "opp_undo_gone" in me.post(f"/opportunities/{o.id}/won-solutions", data={"undo": key}, follow_redirects=False).headers["location"]


def test_changing_the_choice_while_winning_is_a_confirmation(world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    sent = _form(me.get(f"/opportunities/{o.id}/close?to=won").text)
    _close(me, o, **{**sent, "won_solution_ids": [str(s[1].id), str(s[2].id), "999999", "x"]})  # 없는 번호는 버린다
    assert _ids(o, db) == ("picked", {s[1].id, s[2].id})
    o = db.get(Opportunity, o.id)
    rows = ps.combos(db, [o])["rows"]
    assert [[x.name for x in r.solutions] for r in rows] == [["나 주차", "다 출입"]] and rows[0].basis == ""
    assert {x.name for x in o.solutions} == {"가 냉방", "나 주차"}  # 검토한 솔루션은 그대로


def test_a_form_without_the_field_changes_nothing(world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    _close(me, o)
    assert _ids(o, db) is None
    page = me.get(f"/opportunities/{o.id}").text
    assert f'href="/opportunities/{o.id}/won-solutions">적기</a>' in page
    assert ps.combos(db, [db.get(Opportunity, o.id)])["rows"][0].basis == "검토 기준"


def test_nothing_reviewed_is_left_unrecorded(world, db, s):  # noqa: F811
    me, o = world["me"], _opp(db, world, stage="negotiating")
    page = me.get(f"/opportunities/{o.id}/close?to=won").text
    assert "들어간 솔루션 고르기" in page
    _close(me, o, **_form(page))
    assert _ids(o, db) is None


def test_an_error_keeps_the_choice(world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    sent = _form(me.get(f"/opportunities/{o.id}/close?to=won").text)
    r = me.post(f"/opportunities/{o.id}/close", data={"stage": "won", "reason": "", **sent, "won_solution_ids": [str(s[2].id)]})
    assert r.status_code == 400 and _form(r.text) == {**sent, "won_solution_ids": [str(s[2].id)]}


def test_undoing_the_win_takes_the_solutions_back(world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    page = me.get(_close(me, o, **_form(me.get(f"/opportunities/{o.id}/close?to=won").text))).text
    ask, fields = _undo(page)
    assert ask == "협상으로 되돌릴까요? 방금 적은 수주한 솔루션은 지워져요."
    me.post(f"/opportunities/{o.id}/stage", data=fields)
    assert _state(db, o)[0] == "negotiating"
    o = db.get(Opportunity, o.id)
    assert o.won_solutions_state is None and o.won_solutions == []


def test_undoing_the_win_stops_when_the_solutions_were_changed(world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    page = me.get(_close(me, o, **_form(me.get(f"/opportunities/{o.id}/close?to=won").text))).text
    _, fields = _undo(page)
    me.post(f"/opportunities/{o.id}/won-solutions", data={"won_pick": "1", "won_solution_ids": [str(s[2].id)]})
    r = me.post(f"/opportunities/{o.id}/stage", data=fields, follow_redirects=False)
    assert "stage_kept" in r.headers["location"] and _state(db, o)[0] == "won" and _ids(o, db) == ("picked", {s[2].id})


def test_only_my_own_last_save_can_be_undone(app, world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    _close(me, o)
    mate = make_user(db, "dana")
    mate.team_id = world["hana"].team_id
    db.commit()
    url = f"/opportunities/{o.id}/won-solutions"
    me.post(url, data={"won_pick": "1", "won_solution_ids": [str(s[0].id)]})
    key = str(max(r.id for r in db.query(OpportunityWonSolutionChange)))
    other = _login(app, "dana")
    other.post(url, data={"undo": key})
    assert _ids(o, db) == ("picked", {s[0].id})
    other.post(url, data={"won_pick": "1", "won_solution_ids": [str(s[1].id)]})
    me.post(url, data={"undo": key})
    assert _ids(o, db) == ("picked", {s[1].id})


def test_a_stale_screen_does_not_overwrite(world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    _close(me, o)
    url = f"/opportunities/{o.id}/won-solutions"
    rev = re.search(r'name="_rev" value="([^"]+)"', me.get(url).text)[1]
    me.post(url, data={"won_pick": "1", "won_solution_ids": [str(s[0].id)], "_rev": rev})
    r = me.post(url, data={"won_pick": "1", "won_solution_ids": [str(s[1].id)], "_rev": rev})
    assert r.status_code == 409 and _ids(o, db) == ("picked", {s[0].id})


def test_only_a_won_one_takes_solutions(world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    url = f"/opportunities/{o.id}/won-solutions"
    assert me.get(url, follow_redirects=False).status_code == 303
    assert me.post(url, data={"won_pick": "1", "won_solution_ids": [str(s[0].id)]}).status_code == 400
    assert db.get(Opportunity, o.id).won_solutions_state is None


def test_another_teams_win_cannot_be_opened_or_changed(app, world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    _close(me, o)
    make_user(db, "eun")
    other, url = _login(app, "eun"), f"/opportunities/{o.id}/won-solutions"
    assert other.get(url).status_code == 404 and other.post(url, data={"won_pick": "1", "won_solution_ids": [str(s[0].id)]}).status_code == 404
    assert _ids(o, db) is None


def test_saving_none_says_none(world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    _close(me, o)
    me.post(f"/opportunities/{o.id}/won-solutions", data={"won_pick": "1"})
    page = me.get(f"/opportunities/{o.id}").text
    assert _ids(o, db) == ("picked", set()) and "없음" in page[page.index('id="won-solutions"'):].split("</dd>")[0]
    assert ps.combos(db, [db.get(Opportunity, o.id)]) == {"rows": [], "won": 1, "one": 0, "none": 1}


# ---- 앞 수주의 값이 이번 수주의 것처럼 보이지 않기 ----

def _old_code_moves(db, o, stage):
    """이 칸을 모르는 옛 판이 단계만 바꾼 것과 같은 자국: 단계와 단계 이력만 달라진다."""
    db.expire_all()
    o = db.get(Opportunity, o.id)
    db.execute(Opportunity.__table__.update().where(Opportunity.id == o.id).values(stage=stage))
    db.execute(OpportunityStageChange.__table__.insert().values(opportunity_id=o.id, from_stage=o.stage, to_stage=stage, changed_at=datetime.now(), source="", evidence=""))
    db.commit()
    db.expire_all()


def test_a_later_win_does_not_inherit_the_old_answer(world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    _close(me, o, won_pick="1", won_first="", won_solution_ids=[str(s[2].id), str(s[1].id)])
    assert _ids(o, db) == ("picked", {s[1].id, s[2].id})
    _old_code_moves(db, o, "negotiating")
    assert _ids(o, db) is None
    assert _form(me.get(f"/opportunities/{o.id}/close?to=won").text)["won_solution_ids"] == [str(s[0].id), str(s[1].id)]  # 앞 수주의 값이 아니라 지금 검토한 것
    _old_code_moves(db, o, "won")
    assert _ids(o, db) is None
    page = me.get(f"/opportunities/{o.id}").text
    row = page[page.index('id="won-solutions"'):].split("</dd>")[0]
    assert "안 적음" in row and "다 출입" not in row
    combo = ps.combos(db, [db.get(Opportunity, o.id)])["rows"]
    assert [[x.name for x in c.solutions] for c in combo] == [["가 냉방", "나 주차"]] and combo[0].basis == "검토 기준"
    me.post(f"/opportunities/{o.id}/won-solutions", data={"won_pick": "1", "won_solution_ids": [str(s[2].id)]})
    assert _ids(o, db) == ("picked", {s[2].id})
    key = str(max(r.id for r in db.query(OpportunityWonSolutionChange)))
    me.post(f"/opportunities/{o.id}/won-solutions", data={"undo": key})
    assert _ids(o, db) is None  # 되돌려도 앞 수주의 값이 이번 수주의 것이 되지 않는다


def test_winning_again_with_the_same_solutions_counts_as_this_win(world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    sent = _form(me.get(f"/opportunities/{o.id}/close?to=won").text)
    _close(me, o, **sent)
    me.post(f"/opportunities/{o.id}/stage", data={"stage": "proposing"})
    assert _ids(o, db) is None
    page = me.get(_close(me, o, **sent)).text
    assert _ids(o, db) == ("kept", {s[0].id, s[1].id})
    _, fields = _undo(page)
    me.post(f"/opportunities/{o.id}/stage", data=fields)
    assert _state(db, o)[0] == "proposing"


def test_changing_only_the_reason_of_a_win_keeps_the_answer(world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    _close(me, o, won_pick="1", won_first="", won_solution_ids=[str(s[2].id)])
    sent = _form(me.get(f"/opportunities/{o.id}/close?to=won").text)
    assert sent["won_solution_ids"] == [str(s[2].id)]
    _close(me, o, **{**sent, "reason": "price"})
    assert _ids(o, db) == ("picked", {s[2].id})


# ---- 세는 곳 ----

def test_needs_use_the_confirmed_solutions_first(world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    other = SolutionField(name="냉방", sort_order=2)
    db.add(other)
    db.flush()
    s[0].field, s[1].field = other, other
    need = CustomerNeed(content="출입을 바꾸고 싶다", customer=o.customer, field=s[2].field)
    db.add(need)
    db.commit()
    _close(me, o)
    assert matching.for_need(db, world["hana"], need).combos == []
    me.post(f"/opportunities/{o.id}/won-solutions", data={"won_pick": "1", "won_solution_ids": [str(s[0].id), str(s[2].id)]})
    db.expire_all()
    (combo, _), = matching.for_need(db, world["hana"], need).combos
    assert [x.name for x in combo.solutions] == ["가 냉방", "다 출입"] and combo.basis == ""
    page = me.get(f"/needs/{need.id}").text
    assert 'id="won-combos"' in page and "수주 1건</b><span" not in page


def test_reasons_follow_the_won_solutions_but_losses_stay_as_they_were(world, db, s):  # noqa: F811
    me = world["me"]
    a, b = _two(db, world, s), _two(db, world, s)
    _close(me, a, won_pick="1", won_first="", won_solution_ids=[str(s[2].id)], reason="price")
    me.post(f"/opportunities/{b.id}/close", data={"stage": "lost", "reason": "no_budget"})
    p = Proposal(title="새 제안", customer=a.customer, team_id=a.owner.team_id)
    db.add(p)
    db.commit()
    db.expire_all()
    got = past_results.reasons(db, p, [x.id for x in s])
    won_names, lost_names = ontology.close_reasons("won"), ontology.close_reasons("lost")
    assert got == {s[0].id: {"lost": [lost_names["no_budget"]]}, s[1].id: {"lost": [lost_names["no_budget"]]}, s[2].id: {"won": [won_names["price"]]}}


def test_mixed_wins_say_how_many_are_not_confirmed(world, db, s):  # noqa: F811
    me = world["me"]
    a, b = _two(db, world, s), _two(db, world, s)
    _close(me, a, won_pick="1", won_first="", won_solution_ids=[str(s[0].id), str(s[1].id)])
    _close(me, b)
    page = me.get("/opportunities/analysis").text
    box = page[page.index('id="combos"'):].split("</section>")[0]
    assert "수주 2건" in box and "1건은 검토 기준" in box


# ---- 화면의 이름과 솔루션 상세 ----

def _won_row(page):
    return page.split('id="rel-won-opportunity"')[1].split("</dd>")[0] if 'id="rel-won-opportunity"' in page else ""


def test_the_deal_calls_the_linked_ones_reviewed_at_every_stage(world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    row = lambda: re.search(r'data-link="solution"><dt>([^<]+)</dt>', me.get(f"/opportunities/{o.id}").text)[1]  # noqa: E731
    assert row() == "검토한 솔루션"
    _close(me, o, won_pick="1", won_first="", won_solution_ids=[str(s[2].id)])
    assert row() == "검토한 솔루션"
    page = me.get(f"/opportunities/{o.id}/won-solutions").text
    assert "분석의 &#34;함께 수주된 솔루션&#34;에 쓰여요" in page or '분석의 "함께 수주된 솔루션"에 쓰여요' in page
    assert "모르면 그대로 두세요" not in page  # 고치러 온 화면이다


def test_a_solution_shows_the_wins_it_was_in(world, db, s):  # noqa: F811
    me, a, b = world["me"], _two(db, world, s), _two(db, world, s)
    a.name, b.name = "확인한 건", "그대로 둔 건"
    db.commit()
    _close(me, a, won_pick="1", won_first="", won_solution_ids=[str(s[0].id), str(s[2].id)])
    _close(me, b, **_form(me.get(f"/opportunities/{b.id}/close?to=won").text))
    first, second, third = (_won_row(me.get(f"/solutions/{x.id}").text) for x in s)
    assert "확인한 건</a>" in first and "그대로 둔 건</a> <small class=\"muted\">확인 전" in first
    assert "확인한 건" not in second and "그대로 둔 건" in second  # 검토만 하고 빠진 솔루션에는 나오지 않는다
    assert "확인한 건" in third and "그대로 둔 건" not in third  # 검토에 없던 솔루션에도 나온다
    _old_code_moves(db, a, "negotiating")
    assert _won_row(me.get(f"/solutions/{s[2].id}").text) == ""
    _old_code_moves(db, a, "won")
    assert _won_row(me.get(f"/solutions/{s[2].id}").text) == ""  # 앞 수주에서 남긴 값은 이번 수주의 것이 아니다


def test_a_solution_does_not_show_another_teams_wins(app, world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    _close(me, o, won_pick="1", won_first="", won_solution_ids=[str(s[0].id)])
    eun = make_user(db, "eun")
    page = _login(app, "eun").get(f"/solutions/{s[0].id}").text
    assert _won_row(page) == "" and o.name not in page and "수주한 영업기회" not in page
    db.expire_all()
    assert won.wins_of(db, eun, s[0].id) == [] and [x.id for x, _ in won.wins_of(db, world["hana"], s[0].id)] == [o.id]


# ---- 지우기와 이력 ----

def test_history_names_solutions_and_survives_a_deleted_one(world, db, s):  # noqa: F811
    me, o = world["me"], _two(db, world, s)
    _close(me, o, **_form(me.get(f"/opportunities/{o.id}/close?to=won").text))
    me.post(f"/opportunities/{o.id}/won-solutions", data={"won_pick": "1", "won_solution_ids": [str(s[0].id)]})
    lines = won.history_lines(db, db.get(Opportunity, o.id))
    assert [(x["old"], x["new"]) for x in lines] == [("", "가 냉방, 나 주차 (미리 골라 둔 그대로)"), ("가 냉방, 나 주차 (미리 골라 둔 그대로)", "가 냉방")]
    assert "수주한 솔루션" in me.get(f"/opportunities/{o.id}").text
    gone = db.get(Solution, s[1].id)
    db.delete(gone)
    db.commit()
    db.expire_all()
    assert "(지운 솔루션)" in won.history_lines(db, db.get(Opportunity, o.id))[1]["old"]


def test_history_leaves_out_what_the_person_cannot_see(world, db, s, monkeypatch):  # noqa: F811
    """볼 수 없는 솔루션은 이름도 자리도 나오지 않는다 (지금 솔루션은 모두가 보지만, 가리는 길은 다른 이력과 같다)."""
    from app import visibility

    me, o = world["me"], _two(db, world, s)
    _close(me, o, won_pick="1", won_first="", won_solution_ids=[str(s[0].id), str(s[2].id)])
    monkeypatch.setattr(visibility, "history_hidden", lambda db_, model, ids: {s[2].id} & set(ids))
    assert [x["new"] for x in won.history_lines(db, db.get(Opportunity, o.id))] == ["가 냉방"]


def test_deleting_a_solution_says_so_first_and_leaves_no_number(world, db, s, admin_client):  # noqa: F811
    from app import impact

    me, o = world["me"], _two(db, world, s)
    _close(me, o, won_pick="1", won_first="", won_solution_ids=[str(s[0].id), str(s[2].id)])
    assert "영업기회 1건의 수주한 솔루션에서 빠져요." in " ".join(impact.sentences(db, "solution", s[2]))
    admin_client.post(f"/solutions/{s[2].id}/delete")
    assert _ids(o, db) == ("picked", {s[0].id})
    row = lambda: (page := me.get(f"/opportunities/{o.id}").text)[page.index('id="won-solutions"'):].split("</dd>")[0]  # noqa: E731
    assert "다 출입" not in row() and "지운 솔루션 1개" in row()
    admin_client.post(f"/solutions/{s[0].id}/delete")
    assert "없음" not in row() and "지운 솔루션 2개" in row()  # 들어간 솔루션이 없던 수주로 말하지 않는다


def test_solutions_are_not_a_kind_that_can_be_merged():
    from app import merge

    assert set(merge.KINDS) == {"partner", "customer"}  # 솔루션 합치기가 생기면 연결 표와 이력의 번호도 옮겨야 한다


def test_the_knowledge_copy_says_when_nobody_checked(world, db, s, settings):  # noqa: F811
    me, o = world["me"], _two(db, world, s)

    def copy():
        db.expire_all()
        return KnowledgeMirror(settings.knowledge_dir).path_for(db.get(Opportunity, o.id)).read_text(encoding="utf-8")

    _close(me, o)
    assert "## 수주한 솔루션" not in copy()
    me.post(f"/opportunities/{o.id}/stage", data={"stage": "negotiating"})
    _close(me, o, **_form(me.get(f"/opportunities/{o.id}/close?to=won").text))
    assert "## 수주한 솔루션 (미리 골라 둔 그대로이고 사람이 확인하지 않음)" in copy()
    me.post(f"/opportunities/{o.id}/won-solutions", data={"won_pick": "1", "won_solution_ids": [str(s[0].id)]})
    assert "## 수주한 솔루션\n" in copy()
