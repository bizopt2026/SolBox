"""활동 기록 잇기와 글 맞춤 (2027-01-01, 다섯 번째 채점): 시작한 곳의 고객 채우기, AI 초안의 고객 한 줄, 활동 줄의 첫 줄, 저장한 뒤 할 일이 있는 곳,
확인 전 회의록의 차례. 이름은 모두 지어낸 것이다."""
import json
import re
from datetime import date, timedelta
from pathlib import Path

import pytest

from app import notices, ui
from app.ai.queue import process_next
from app.models import Activity, Customer, DeptOpportunity, FollowUp, Project
from tests.conftest import _PageForm, nloc
from tests.test_easy_forms import _known
from tests.test_easy_forms_2 import _form
from tests.test_easy_forms_3 import DRAFT, _text
from tests.test_minutes import _team_world, made  # noqa: F401  (made 는 고정 장치)
from tests.test_next_step_screens import _opp, world  # noqa: F401

SUMMARY = "## 참석자\n- 홍길동\n\n## 논의 내용\n- 냉난방 설비를 바꾸고 싶어 해요\n"


def _send(client, page, action="/activities/raw", **more):
    form = _PageForm("/activities/raw")
    form.feed(page)
    return client.post(action, data={**form.fields, "raw_text": "만나서 이야기했어요", **more}, follow_redirects=False)


def _starts(db, w):
    """시작할 수 있는 곳 셋: 모두 고객 "가나시"의 것."""
    o, p = _opp(db, w), Project(name="시범 사업", customer_id=w["customer"].id, created_by_id=w["hana"].id)
    d = DeptOpportunity(code="D-1", name="청사 개선", active=True, status_bucket="open", customer_id=w["customer"].id)
    db.add_all([p, d])
    db.commit()
    return {"opportunity_id": o.id, "project_id": p.id, "dept_opportunity_id": d.id}


# ---- 시작한 곳의 고객 ----

@pytest.mark.parametrize("start", ["opportunity_id", "project_id", "dept_opportunity_id"])
def test_a_record_started_from_a_deal_keeps_its_customer(world, db, start):
    me, c, n = world["me"], world["customer"], _starts(db, world)[start]
    page = me.get(f"/activities/new?{start}={n}").text
    assert _known(_form(page))["customer_id"] == c.name and ">바꾸기</span>" in page
    assert _send(me, page).status_code == 303
    a = db.query(Activity).one()
    assert [x.id for x in a.customers] == [c.id]
    assert f'href="/activities/{a.id}"' in me.get(f"/customers/{c.id}").text.split('id="contact-history"', 1)[1].split("</section>", 1)[0]


def test_the_by_hand_form_and_the_ai_draft_start_with_that_customer(app, world, db, settings, fake_claude, worker_on):
    me, c, start = world["me"], world["customer"], _starts(db, world)
    assert _known(_form(me.get(f"/activities/new?manual=1&project_id={start['project_id']}").text))["customer_ids"] == c.name
    fake_claude.set(mode="ok", result=json.dumps({**DRAFT, "mentions": {"customers": [], "solutions": [], "partners": [], "projects": []}}, ensure_ascii=False))
    url = _send(me, me.get(f"/activities/new?opportunity_id={start['opportunity_id']}").text, "/activities/draft").headers["location"]
    process_next(app.state.session_factory, app.state.runner, settings)
    basics = me.get(url).text.split('id="basics"', 1)[1]
    assert re.search(r'<span class="known-l">고객</span> <span class="known-v">(.*?)</span>', basics)[1] == c.name


def test_a_customer_the_person_changed_or_cleared_is_respected(world, db):
    me, n = world["me"], _starts(db, world)["opportunity_id"]
    other = Customer(name="다라군")
    db.add(other)
    db.commit()
    page = me.get(f"/activities/new?opportunity_id={n}").text
    for picked, want in ((str(other.id), ["다라군"]), ("", [])):
        _send(me, page, customer_id=picked)
        db.expire_all()
        assert [c.name for c in db.query(Activity).order_by(Activity.id.desc()).first().customers] == want
    me.post("/activities/raw", data={"opportunity_id": str(n), "raw_text": "고객 칸이 없던 화면"})  # 고객이 하나도 없던 화면: 물은 적이 없으니 채운다
    db.expire_all()
    assert [c.name for c in db.query(Activity).order_by(Activity.id.desc()).first().customers] == ["가나시"]


def test_what_someone_cannot_see_is_not_carried_over(world, db):
    n = _starts(db, world)["opportunity_id"]
    assert "가나시 태양광" not in world["other"].get(f"/activities/new?opportunity_id={n}").text
    world["other"].post("/activities/raw", data={"opportunity_id": str(n), "raw_text": "다른 팀"})
    a = db.query(Activity).one()
    assert a.customers == [] and a.opportunities == []


def test_saved_records_stay_as_they_are(world, db):
    a = Activity(raw_text="전에 남긴 기록", title="전 기록", created_by_id=world["hana"].id)
    a.opportunities = [_opp(db, world)]
    db.add(a)
    db.commit()
    world["me"].get(f"/activities/{a.id}"), world["me"].get(f"/customers/{world['customer'].id}")
    db.expire_all()
    assert db.get(Activity, a.id).customers == []


# ---- AI 초안의 고객 한 줄 ----

def _draft(app, world, settings, fake_claude, names):
    fake_claude.set(mode="ok", result=json.dumps({**DRAFT, "mentions": {"customers": names, "solutions": [], "partners": [], "projects": []}}, ensure_ascii=False))
    url = world["me"].post("/activities/draft", data={"raw_text": "회의 메모"}, follow_redirects=False).headers["location"]
    process_next(app.state.session_factory, app.state.runner, settings)
    return world["me"].get(url).text


def _line(page):
    return re.search(r"<span data-ask-line(?: class=\"muted\")?>([^<]*)</span>", page)


def test_a_new_customer_is_said_in_one_line(app, world, db, settings, fake_claude, worker_on):
    page = _draft(app, world, settings, fake_claude, ["마바식품"])
    row = page.split('id="basics"', 1)[1].split("<fieldset", 1)[0]
    assert _line(page)[1] == "새 고객 마바식품 · 저장하면 만들어요" and "안 골랐어요" not in row
    assert page.count("저장하면 만들어요") == 1 and "저장하기 전에는 만들지 않아요" not in page
    assert "고른 고객에 이 기록과 고객 니즈 1건을 이어요." in page  # 고르기를 바꿔도 맞는 말


def test_the_line_does_not_promise_a_customer_nobody_picked(app, world, db, settings, fake_claude, worker_on):
    page = _draft(app, world, settings, fake_claude, ["마바식품", "사아전자"])  # 이름이 둘이면 미리 고르지 않는다
    assert _line(page)[1] == "안 골랐어요" and "저장하면 만들어요" not in page
    js = (Path(ui.__file__).parent / "static" / "app.js").read_text(encoding="utf-8")
    assert "[data-ask-line]" in js and "· 저장하면 만들어요" in js  # 고르기를 바꾸면 이 줄을 다시 쓴다


def test_a_failed_draft_is_short_too(app, world, settings, fake_claude, worker_on):
    fake_claude.set(mode="ok", result="정리하지 못했어요")
    url = world["me"].post("/activities/draft", data={"raw_text": "회의 메모"}, follow_redirects=False).headers["location"]
    for _ in range(4):
        process_next(app.state.session_factory, app.state.runner, settings)
    page = world["me"].get(url).text
    assert "직접 정리해서 저장할 수도 있어요" in page and "회의 메모</textarea>" in page
    assert set(_known(_form(page))) == {"kind", "date", "customer_ids"} and 'id="more"' in page


# ---- 활동 줄 ----

def test_rows_say_what_was_talked_about(world, db):
    o = _opp(db, world)
    a = Activity(raw_text="글", title="정기 회의", summary_md=SUMMARY, kind="meeting", created_by_id=world["hana"].id)
    a.customers, a.opportunities = [world["customer"]], [o]
    db.add(a)
    db.commit()
    for url in (f"/customers/{world['customer'].id}", f"/opportunities/{o.id}"):
        page = _text(world["me"].get(url).text)
        assert "회의 · 냉난방 설비를 바꾸고 싶어 해요" in page and "회의 · 참석자" not in page, url
    assert ui.summary_line("## 참석자\n- 홍길동\n") == ""  # 참석자만 있으면 아무 말도 하지 않는다


def test_rows_keep_quiet_before_it_is_confirmed(made, user_client, db):  # noqa: F811
    a = made[1]
    a.customers, a.summary_md = [db.query(Customer).first()], SUMMARY
    db.commit()
    page = user_client.get(f"/customers/{a.customers[0].id}").text.split('id="contact-history"', 1)[1].split("</section>", 1)[0]
    assert "확인 전" in page and "냉난방" not in page


# ---- 저장한 뒤 할 일이 있는 곳 ----

def _save(w, due, owner="hana"):
    r = w["me"].post("/activities", data={"raw_text": "글", "title": "회의", "kind": "meeting", "date": "2027-01-02", "fu_task": ["견적 보내기"], "fu_owner": [owner],
                                         "fu_due": [due.isoformat() if due else ""], "fu_id": [""]}, follow_redirects=False)
    return notices.lookup(re.search(r"notice=([\w.]+)", nloc(r))[1]).text


def test_the_notice_says_where_the_task_really_is(world, db):
    today = date.today()
    assert _save(world, today) == "기록을 저장했어요. 할 일 1건은 홈에 보여요." and "견적 보내기" in world["me"].get("/").text
    far = "기록을 저장했어요. 할 일 1건은 할 일 목록에 있어요."
    assert _save(world, None) == far  # 날짜가 없으면 홈에 없다
    assert _save(world, today + timedelta(days=90)) == far
    _save(world, today)
    assert _save(world, today + timedelta(days=3)) == far  # 오늘 할 일이 더 있으면 그 뒤의 일은 "모두 보기"에만 있다
    assert world["me"].get("/follow-ups").text.count("견적 보내기") >= 5


def test_the_notice_matches_the_home_screen(world, db):
    soon = date.today() + timedelta(days=3)
    assert _save(world, soon).endswith("홈에 보여요.")  # 오늘 것이 없으면 "곧 할 일"이 홈에 나온다
    assert "견적 보내기" in world["me"].get("/").text
    old = Activity(raw_text="글", title="밀린 기록", created_by_id=world["hana"].id)
    old.follow_ups = [FollowUp(position=i, task=f"밀린 일 {i}", owner_user_id=world["hana"].id, due=date.today() - timedelta(days=i + 1)) for i in range(8)]
    db.add(old)
    db.commit()
    assert _save(world, date.today()).endswith("할 일 목록에 있어요.")


# ---- 확인 전 회의록: 누구 차례인지 ----

def test_someone_else_sees_whose_turn_it_is(app, made, user_client, db):  # noqa: F811
    url, team = f"/activities/{made[1].id}", _team_world(app, db)
    page = team["lee"].get(url).text
    strip = page.split('id="next-step"', 1)[1].split("</section>", 1)[0]
    assert re.search(r'class="ns-text">[^<]+님이 확인할 차례예요</p>', strip) and "<button" not in strip and "ns-acts" not in strip
    assert "확인 전" in page
    assert "확인할 차례예요" not in user_client.get(url).text  # 기록한 본인에게는 "확인함"을 권한다
