"""클릭 줄이기 (2026-12-21, 디자인팀 시안 추천안): 요약 확인 상자, 수주 → 프로젝트 한 흐름, AI 제안함 종류별 체크·한 번에 반영,
메모함 여러 건 기록, 업무 보고 "한눈에" 3칸 한 번 저장·확정."""
from datetime import date, datetime

from sqlalchemy import select

from app import memo_batch, ontology
from app.models import Activity, Contact, ContactSuggestion, Customer, Memo, Opportunity, OpportunityInsight, Project, Report, ReportPlanItem, User
from tests.conftest import nloc
from tests.test_report_routes import W1, W2, _report
from tests.test_ux_refresh import _world


def _kim(db):
    return db.scalars(select(User).where(User.username == "kim")).one()


# ---------- 수주 → 프로젝트 (A안) ----------

def _opp(db, **kw):
    c = Customer(name="가나시청")
    o = Opportunity(name="가나 주차장 태양광", customer=c, stage="proposing", **kw)
    db.add_all([c, o])
    db.commit()
    return o


def test_won_form_offers_project_checked(user_client, db):
    o = _opp(db)
    page = user_client.get(f"/opportunities/{o.id}/close?to=won").text
    assert 'name="make_project" value="1" checked' in page and 'name="project_offer"' in page
    assert 'value="가나 주차장 태양광"' in page and '<span class="known-l">프로젝트</span> <span class="known-v">수주한 뒤의 일을 적을 프로젝트도 만들어요</span>' in page  # 무엇이 만들어지는지 버튼 위의 줄이 말한다 (확인 창은 없앴다, 2027-01-01)
    lost = user_client.get(f"/opportunities/{o.id}/close?to=lost").text
    assert "make_project" not in lost and "data-summary" not in lost


def test_won_with_project_creates_and_links_project(user_client, db):
    o = _opp(db)
    r = user_client.post(f"/opportunities/{o.id}/close", data={"stage": "won", "reason": "other", "project_offer": "1", "make_project": "1",
                                                              "project_name": "가나 주차장 구축"}, follow_redirects=False)
    db.refresh(o)
    p = db.get(Project, o.project_id)
    assert o.stage == "won" and p is not None and p.name == "가나 주차장 구축" and p.customer_id == o.customer_id
    assert nloc(r) == f"/opportunities/{o.id}?prev=proposing&notice=won_converted"


def test_won_without_check_or_old_form_keeps_old_flow(user_client, db):
    o = _opp(db)
    r = user_client.post(f"/opportunities/{o.id}/close", data={"stage": "won", "reason": "other", "project_offer": "1", "project_name": "x"}, follow_redirects=False)
    db.refresh(o)
    assert o.stage == "won" and o.project_id is None and "opportunity_stage.won" in nloc(r)
    assert db.scalar(select(Project.id)) is None


def test_won_with_project_needs_a_name_and_saves_nothing(user_client, db):
    o = _opp(db)
    r = user_client.post(f"/opportunities/{o.id}/close", data={"stage": "won", "reason": "other", "project_offer": "1", "make_project": "1", "project_name": "  "})
    db.refresh(o)
    assert r.status_code == 400 and o.stage == "proposing" and db.scalar(select(Project.id)) is None


# ---------- AI 제안함 (A안) ----------

def test_inbox_groups_by_kind_with_checks(user_client, db):
    _world(db)
    page = user_client.get("/ai/inbox").text
    assert page.index('id="g-opportunity"') < page.index('id="g-cowork"')
    assert page.count('name="pick"') == 2 and 'form="inbox-bulk"' in page and "고른 제안 반영" in page and "data-summary" in page
    assert 'value="o:' in page and 'value="c:' in page


def test_inbox_bulk_applies_picked_only(user_client, db):
    o, item, t, m = _world(db)
    ins = db.scalars(select(OpportunityInsight)).one()
    r = user_client.post("/ai/inbox/apply", data={"pick": [f"o:{o.id}:{ins.id}:1"]}, follow_redirects=False)
    assert nloc(r) == "/ai/inbox?notice=ai_bulk.1.0"
    db.refresh(o)
    db.refresh(m)
    assert o.next_step == "견적 보내기" and m.suggestions[0]["state"] == "pending"
    r = user_client.post("/ai/inbox/apply", data={"pick": [f"c:{t.id}:{m.id}:1", f"o:{o.id}:{ins.id}:1", "o:x:y:z", "zz:1"]}, follow_redirects=False)
    assert nloc(r) == "/ai/inbox?notice=ai_bulk.1.3"
    db.refresh(item)
    assert item.status == "doing"
    assert "반영을 기다리는 AI 제안이 없어요" in user_client.get("/ai/inbox").text


def test_inbox_bulk_nothing_picked(user_client, db):
    _world(db)
    r = user_client.post("/ai/inbox/apply", data={}, follow_redirects=False)
    assert nloc(r) == "/ai/inbox?notice=ai_bulk_none"


def test_inbox_bulk_contact_suggestion(user_client, db):
    c = Customer(name="다라시청")
    p = Contact(name="홍길동", title="주무관", customer=c)
    db.add_all([c, p])
    db.commit()
    s = ContactSuggestion(contact_id=p.id, field="title", old_value="주무관", new_value="팀장", state="pending")
    db.add(s)
    db.commit()
    r = user_client.post("/ai/inbox/apply", data={"pick": [f"p:{s.id}"]}, follow_redirects=False)
    db.refresh(p)
    assert nloc(r) == "/ai/inbox?notice=ai_bulk.1.0" and p.title == "팀장"


# ---------- 메모함 여러 건 기록 (A안) ----------

def _memo(db, owner, sid, title, notes="", **kw):
    m = Memo(owner_id=owner.id, source="thingz", source_id=sid, title=title, notes=notes, received_at=datetime(2026, 12, 15, 9, 0), **kw)
    db.add(m)
    db.commit()
    return m


def test_guess_customer_needs_exactly_one():
    from app.activity_rows import LinkIndex

    idx = LinkIndex({"가나시청": [1], "가나": [2], "다라테크": [3], "마바": [4, 5]}, {})
    assert memo_batch.guess_customer(idx, "가나시청 통화, 부지 자료 요청") == 1  # 긴 이름 안의 짧은 이름은 보지 않는다
    assert memo_batch.guess_customer(idx, "㈜다라테크 미팅") == 3
    assert memo_batch.guess_customer(idx, "가나시청과 다라테크") is None
    assert memo_batch.guess_customer(idx, "마바 건") is None
    assert memo_batch.guess_customer(idx, "아무 고객 없음") is None


def test_memo_list_picks_nothing_and_fills_what_rules_find(user_client, db):
    """처음에는 아무것도 고르지 않는다 (2026-12-31: AI가 쓴 글이 팀에 바로 보이니 직접 고른다). 고객·날짜의 처음 값은 규칙으로."""
    kim = _kim(db)
    db.add(Customer(name="가나시청"))
    db.commit()
    a = _memo(db, kim, "a", "가나시청 통화, 부지 자료 요청", completed_on=date(2026, 12, 14), status="done")
    b = _memo(db, kim, "b", "견적 다시 보내기")
    page = user_client.get("/memos").text
    for m in (a, b):
        assert f'name="pick" value="{m.id}" form="memo-bulk"' in page
    assert " checked" not in page.split('class="memo-list"')[1].split("</ul>\n<datalist")[0]
    assert f'name="customer_{a.id}" value="가나시청"' in page and f'name="customer_{b.id}" value=""' in page
    assert f'name="date_{a.id}" value="2026-12-14"' in page and "data-summary" in page and "건 기록" in page


def test_memo_record_creates_activities_and_links(user_client, db):
    kim = _kim(db)
    c = Customer(name="가나시청")
    db.add(c)
    db.commit()
    a = _memo(db, kim, "a", "가나시청 미팅 메모", notes="다음 주 현장")
    b = _memo(db, kim, "b", "견적 다시 보내기")
    other = make_other_memo(db)
    r = user_client.post("/memos/record", data={"pick": [str(a.id), str(b.id), str(other.id), "x"], f"customer_{a.id}": "가나시청", f"kind_{a.id}": "meeting",
                                                f"date_{a.id}": "2026-12-15", f"customer_{b.id}": "없는 고객", f"saw_{a.id}": "short", f"saw_{b.id}": "short", f"kind_{b.id}": "nope", f"date_{b.id}": "bad"},
                         follow_redirects=False)
    assert nloc(r) == "/memos?notice=memo_batch.2.0.1.0"  # 바로 저장 2, AI 0, 등록되지 않은 고객 이름 1
    for m in (a, b, other):
        db.refresh(m)
    act_a, act_b = db.get(Activity, a.activity_id), db.get(Activity, b.activity_id)
    assert act_a.kind == "meeting" and act_a.date == date(2026, 12, 15) and [x.id for x in act_a.customers] == [c.id] and "다음 주 현장" in act_a.raw_text
    assert act_b.kind == ontology.ACTIVITY_KIND_OTHER and act_b.customers == [] and act_b.date == date(2026, 12, 15)
    assert other.activity_id is None
    again = user_client.post("/memos/record", data={"pick": [str(a.id)]}, follow_redirects=False)
    assert nloc(again) == "/memos?notice=memo_again" and db.scalar(select(Activity.id).order_by(Activity.id.desc())) == act_b.id
    assert nloc(user_client.post("/memos/record", data={}, follow_redirects=False)) == "/memos?notice=memo_batch_none"


def make_other_memo(db):
    from tests.conftest import make_user

    lee = make_user(db, "lee")
    return _memo(db, lee, "z", "남의 메모")


# ---------- 업무 보고 한눈에 (A안) ----------

def test_report_defaults_to_overview_with_everything_on_one_screen(user_client, db):
    rep = _report(db, W2)
    page = user_client.get(f"/reports/{rep.id}").text
    assert 'aria-current="step"' in page and "한눈에" in page
    assert 'action="/reports/%d/quick"' % rep.id in page and "저장하고 확정" in page and "data-summary" in page
    assert "이 기간의 숫자" in page and "실적 요약 글" in page and "지난 계획 점검" in page and "다음 계획" in page


def test_report_quick_saves_check_plan_and_confirms(user_client, db):
    prev = _report(db, W1, status="confirmed")
    items = [ReportPlanItem(report_id=prev.id, position=i, task=f"할 일 {i}", owner="담당") for i in range(2)]
    db.add_all(items)
    db.commit()
    r = user_client.post("/reports", data={"unit": "week", "day": "2026-11-24"}, follow_redirects=False)
    rep = db.scalars(select(Report).where(Report.period_start == W2[0])).one()
    carried = [i for i in rep.plan_items if i.carried_from_id]
    assert len(carried) == 2
    data = {"item_id": [str(items[0].id), str(items[1].id)], f"result_{items[0].id}": "done", f"result_{items[1].id}": "doing",
            "pi_id": [str(x.id) for x in rep.plan_items] + [""], "pi_task": [x.task for x in rep.plan_items] + ["새 일"],
            "pi_due": [""] * len(rep.plan_items) + ["2026-12-04"], "pi_owner": [x.owner for x in rep.plan_items] + [""],
            "pi_note": [""] * (len(rep.plan_items) + 1), "pi_customer": [""] * (len(rep.plan_items) + 1), "act": "confirm"}
    r = user_client.post(f"/reports/{rep.id}/quick", data=data, follow_redirects=False)
    assert nloc(r) == f"/reports/{rep.id}?step=files&notice=report_confirmed"
    db.expire_all()
    rep = db.get(Report, rep.id)
    assert rep.status == ontology.REPORT_STATUS_CONFIRMED and rep.snapshot
    tasks = [i.task for i in rep.plan_items]
    assert "할 일 0" not in tasks and "할 일 1" in tasks and "새 일" in tasks  # 완료한 항목의 넘어온 줄은 빠진다
    assert db.get(ReportPlanItem, items[0].id).result == "done"
    assert user_client.post(f"/reports/{rep.id}/quick", data=data).status_code == 409


def test_report_quick_save_only_and_conflict(user_client, db):
    rep = _report(db, W2)
    r = user_client.post(f"/reports/{rep.id}/quick", data={"pi_id": [""], "pi_task": ["하나"], "pi_due": [""], "pi_owner": [""], "pi_note": [""], "pi_customer": [""],
                                                         "act": "save"}, follow_redirects=False)
    db.refresh(rep)
    assert nloc(r) == f"/reports/{rep.id}?step=overview&notice=report_planned" and rep.status == ontology.REPORT_STATUS_PLANNING
    assert [i.task for i in rep.plan_items] == ["하나"]
    r = user_client.post(f"/reports/{rep.id}/quick", data={"_rev": "old", "pi_id": [""], "pi_task": ["둘"], "act": "confirm"})
    assert r.status_code == 409 and 'value="둘"' in r.text
    db.refresh(rep)
    assert rep.status == ontology.REPORT_STATUS_PLANNING
