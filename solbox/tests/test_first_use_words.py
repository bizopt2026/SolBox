"""처음 쓰는 사람 시험에서 나온 네 줄 (2027-01-01, 디자인 규칙 7-4·7-9): 제안의 영업기회 고르기, 수주 뒤의 말, 활동 기록 안내, 날짜 칸의 이름. 이름은 모두 지어낸 것이다."""
import json
import re

import pytest

from app import notices, ontology
from app.models import Opportunity, Proposal, Solution
from tests.test_easy_forms import _known, _shown
from tests.test_easy_forms_2 import _form
from tests.test_next_step_screens import _fields, _opp, world  # noqa: F401  (world 는 고정 장치)
from tests.test_team_visibility import _login, _world

FRESH = "새로 시작하는 제안이에요"
ASK = "어느 영업기회의 제안인지 골라 주세요."


def _new(me, **q):
    return me.get("/proposals/new", params=q).text


def _options(page):
    return re.findall(r'<option value="([^"]*)"( selected)?>([^<]*)<', re.search(r'<select id="f-opportunity_id".*?</select>', page, re.S).group(0))


def _last(db):
    db.expire_all()
    return db.query(Proposal).order_by(Proposal.id.desc()).first()


# ---- 제안 만들기: 어느 영업기회의 제안인가요? ----

def test_the_only_open_opportunity_is_picked_and_said(world, db):
    me, c, o = world["me"], world["customer"], _opp(db, world)
    form = _form(_new(me, customer_id=c.id))
    assert _known(form)["opportunity_id"] == o.name and _shown(form) == []
    assert _options(form) == [(str(o.id), " selected", f"{o.name} (발굴)"), ("new", "", FRESH)] and "선택 안 함</option>" not in form.split('id="more"')[0]
    me.post("/proposals", data=_fields(form, "/proposals"), follow_redirects=False)
    assert _last(db).opportunity_id == o.id


def test_two_or_more_must_be_picked_and_the_server_asks_again(world, db):
    me, c = world["me"], world["customer"]
    a, b = _opp(db, world), _opp(db, world, name="가나시 그늘막", stage="proposing")
    _opp(db, world, name="끝난 건", stage="lost", close_reason="price")
    form = _form(_new(me, customer_id=c.id))
    assert _shown(form) == ["opportunity_id"] and "어느 영업기회의 제안인가요?" in form and "끝난 건" not in form
    assert [(v, s) for v, s, _t in _options(form)] == [("", ""), (str(b.id), ""), (str(a.id), ""), ("new", "")]
    sent = {**_fields(form, "/proposals"), "request_memo": "짧게 적은 메모"}
    r = me.post("/proposals", data={**sent, "opportunity_id": ""})
    assert r.status_code == 400 and ASK in r.text and 'aria-invalid="true" aria-describedby="e-opportunity_id"' in r.text and "짧게 적은 메모" in r.text
    assert db.query(Proposal).count() == 0
    assert me.post("/proposals", data={**_fields(_form(r.text), "/proposals"), "opportunity_id": str(b.id)}, follow_redirects=False).status_code == 303
    assert _last(db).opportunity_id == b.id


def test_starting_fresh_passes_and_links_nothing(world, db):
    me, c = world["me"], world["customer"]
    _opp(db, world), _opp(db, world, name="가나시 그늘막")
    sent = {**_fields(_form(_new(me, customer_id=c.id)), "/proposals"), "opportunity_id": "new"}
    bad = me.post("/proposals", data={**sent, "solution_id": "9999"})  # 다른 칸이 틀려 다시 그려도 고른 것은 남는다
    assert bad.status_code == 400 and _known(_form(bad.text))["opportunity_id"] == FRESH
    assert me.post("/proposals", data=sent, follow_redirects=False).status_code == 303
    assert _last(db).opportunity_id is None


def test_a_call_without_the_field_is_not_stopped(world, db):
    """화면이 아닌 다른 프로그램은 칸 없이 부른다: 전처럼 받고, 잇지 않는다. 여러 고객 제안도 묻지 않는다."""
    me, c = world["me"], world["customer"]
    _opp(db, world), _opp(db, world, name="가나시 그늘막")
    assert me.post("/proposals", data={"customer_id": str(c.id)}, follow_redirects=False).status_code == 303 and _last(db).opportunity_id is None
    sent = {**_fields(_form(_new(me, customer_id=c.id)), "/proposals"), "opportunity_id": "", "target_kind": "group", "group_name": "전국 지자체"}
    assert me.post("/proposals", data=sent, follow_redirects=False).status_code == 303 and _last(db).group_name == "전국 지자체"


def test_no_open_opportunity_draws_no_row_and_the_link_wins(world, db):
    me, c = world["me"], world["customer"]
    assert "어느 영업기회의 제안인가요?" not in _new(me, customer_id=c.id)
    a, b = _opp(db, world), _opp(db, world, name="가나시 그늘막")
    for o in (a, b):  # 영업기회에서 열고 왔으면 그 건
        assert _known(_form(_new(me, customer_id=c.id, opportunity_id=o.id)))["opportunity_id"] == o.name
    page = _new(me)
    assert "고르면 진행 중인 영업기회에 이어 드려요." in page and "고르면 진행 중인 영업기회에 이어 드려요." not in _new(me, customer_id=c.id)
    data = json.loads(re.search(r'id="opps-by-customer">(.*?)</script>', page, re.S).group(1))
    assert sorted(n for _i, _t, n in data[str(c.id)]) == sorted([a.name, b.name])


@pytest.mark.parametrize("more", [0, 1])
@pytest.mark.parametrize("mine_open", [True, False])
def test_saving_counts_only_what_i_can_see(app, db, more, mine_open):
    """저장할 때도 화면과 같은 보기 범위로 센다: 화면에 없는 건 때문에 되묻지 않는다."""
    db.add(Solution(name="제안할 솔루션"))  # 솔루션이 하나도 없으면 제안을 만들지 않는다 (2027-01-01)
    db.commit()
    w = _world(app, db)
    kim, mine, theirs, c = _login(app, "kim"), w["A"]["opportunity"], w["B"]["opportunity"], w["cust"]
    if not mine_open:
        mine.stage = "hold"
    for n in range(more):
        db.add(Opportunity(name=f"B팀다른건{n}", customer_id=c.id, owner_user_id=w["park"].id, created_by_id=w["park"].id))
    db.commit()
    page = _new(kim, customer_id=c.id)
    assert _known(_form(page)).get("opportunity_id") == (mine.name if mine_open else None) and theirs.name not in page and "B팀다른건" not in page
    sent = {**_fields(_form(_new(kim)), "/proposals"), "customer_id": str(c.id)}
    for picked, linked in (("", None), ("new", None), *([(str(mine.id), mine.id)] if mine_open else [])):
        r = kim.post("/proposals", data={**sent, "_tok": f"t-{picked}", "opportunity_id": picked}, follow_redirects=False)
        assert r.status_code == 303 and _last(db).opportunity_id == linked, picked
    bad = kim.post("/proposals", data={**sent, "_tok": "t-bad", "opportunity_id": "", "solution_id": "9999"})  # 다시 그린 화면도 같다
    assert bad.status_code == 400 and theirs.name not in bad.text and "B팀다른건" not in bad.text
    park = _login(app, "park")
    r = park.post("/proposals", data={**_fields(_form(_new(park)), "/proposals"), "customer_id": str(c.id), "opportunity_id": ""}, follow_redirects=False)
    assert r.status_code == (400 if more else 303)  # 볼 수 있는 사람에게는 묻는다


# ---- 수주로 바꾼 뒤 ----

def test_winning_says_it_is_saved_and_the_contract_can_wait(world, db):
    o = _opp(db, world, stage="negotiating")
    page = world["me"].get(f"/opportunities/{o.id}/close?to=won").text
    assert "바꾸면 바로 저장돼요. 계약서는 나중에 올려도 돼요." in page and "다음은 계약서" not in page
    for code in ("opportunity_stage.won", "won_converted", "opp_win.won-2026", "opp_win.project-now-guess"):
        text = notices.lookup(code).text
        assert text.startswith("수주는 저장됐어요.") and "계약서는 나중에 올려도 돼요." in text, code
    assert "프로젝트도 만들었어요." in notices.lookup("won_converted").text
    assert notices.lookup("opportunity_stage.proposing").text == "제안 중으로 바꿨어요."


# ---- 활동 기록 ----

def test_meeting_notes_have_one_place(world, worker_on):
    me = world["me"]
    form = _form(me.get("/activities/new").text)
    assert _known(form)["customer_id"] == "목록에 없으면 비워 두세요. AI가 메모에서 찾아요" and "저장은 다음 화면에서 해요." in form
    up = me.get("/intake/new").text
    assert "회의 메모는 활동 기록에 적어요." in up and "회의 메모 붙여넣기" not in up and 'placeholder="회의 메모' not in up
    assert "솔루션 소개서나 회의 메모를" not in me.get("/").text


def test_what_ai_does_is_not_said_when_it_is_off(world):
    form = _form(world["me"].get("/activities/new").text)
    assert "찾아요" not in form and "저장은 다음 화면에서" not in form


def test_upload_says_one_thing_a_line(world):
    lines = [re.sub(r"\s+", " ", x).strip() for x in re.findall(r'<span class="dropzone-types[^"]*">(.*?)</span>', world["me"].get("/intake/new").text, re.S)]
    assert len(lines) == 3 and re.fullmatch(r"한 번에 \d+개, 하나에 \d+MB까지", lines[1]) and lines[2].startswith("음성 파일은")


# ---- 결정될 것 같은 날 ----

def test_the_date_is_asked_in_plain_words_and_listed_as_before(world, db):
    me, o = world["me"], _opp(db, world, next_step="")
    ask, short, prop = ontology.TERMS["expected_close_ask"], ontology.TERMS["expected_close_short"], ontology.prop("opportunity", "expected_close")
    assert (ask, short, prop) == ("결정될 것 같은 날", "예상 날짜", "예상 수주일")
    for url in ("/opportunities/new", f"/opportunities/{o.id}/edit"):
        form = _form(me.get(url).text)
        assert re.search(rf'<label for="f-expected_close">{ask}', form) and f"목록에는 {prop}로 보여요." in form, url
    form = _form(me.get("/opportunities/new").text)
    assert f"금액 · {short} · 다음 할 일" in form and form.index('name="amount"') < form.index('name="expected_close"') < form.index('name="next_step"')
    assert prop in me.get("/opportunities").text and prop in me.get(f"/opportunities/{o.id}").text
    me.post(f"/opportunities/{o.id}", data={**_fields(me.get(f"/opportunities/{o.id}/edit").text, f"/opportunities/{o.id}"), "expected_close": "2027-03-02"})
    db.expire_all()
    assert str(db.get(Opportunity, o.id).expected_close) == "2027-03-02"
