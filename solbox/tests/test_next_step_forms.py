"""직관성 개선 PR 3 (2027-01-01): 만들기 화면의 접힌 줄("나중에 채워도 돼요"), 수주로 바꾸며 품의 결재일 적기, 계약·프로젝트·고객 니즈의 띠. 이름은 모두 지어낸 것이다."""
import re
from datetime import date

from sqlalchemy import select

from app import goals
from app.guards import rev_of
from app.models import Contact, Contract, CustomerNeed, Opportunity, Project, Proposal, Solution
from tests.test_next_step_screens import _blue, _fields, _opp, _strip, world  # noqa: F401  (world 는 고정 장치)


def _more(html):
    """접힌 줄 "나중에 채워도 돼요": (펴져 있는지, 그 안의 글)."""
    m = re.search(r'<details class="formsec form-more" id="more"( open)?>(.*?)</details>\s*(?:<script|<div class="row savebar)', html, re.S)
    assert m, "접힌 줄이 있어야 한다"
    return bool(m.group(1)), m.group(2)


# ---- 새 영업기회 ----

def test_new_opportunity_asks_only_the_customer_and_the_name(world, db):
    page = world["me"].get("/opportunities/new").text
    is_open, inside = _more(page)
    top = page.split('id="more"')[0]
    for name in ("name", "customer_id", "owner_user_id"):  # 담당은 "김하나 (나)" 처럼 글로 보이고 칸은 그 줄 안에 있다
        assert f'name="{name}"' in top and f'name="{name}"' not in inside
    for name in ("next_step", "next_step_due", "amount", "expected_close", "bm_id", "solution_ids", "memo"):
        assert f'name="{name}"' in inside
    assert not is_open
    form = _fields(page, "/opportunities")
    r = world["me"].post("/opportunities", data={**form, "name": "주차장 태양광", "customer_id": world["customer"].id, "next_step": "현장 보기", "next_step_due": "2027-02-01"}, follow_redirects=False)
    assert r.status_code == 303
    o = db.scalars(select(Opportunity)).one()
    assert (o.customer_id, o.next_step, o.next_step_due, o.owner_user_id) == (world["customer"].id, "현장 보기", date(2027, 2, 1), world["hana"].id)


def test_loading_needs_keeps_what_was_typed_and_saves_nothing(world, db):
    n = CustomerNeed(customer_id=world["customer"].id, content="전기료를 줄이고 싶어요")
    k = Contact(customer_id=world["customer"].id, name="홍길동")
    db.add_all([n, k])
    db.commit()
    form = _fields(world["me"].get("/opportunities/new").text, "/opportunities")
    typed = {**form, "name": "주차장 태양광", "customer_id": world["customer"].id, "next_step": "현장 보기", "amount": "3억"}
    r = world["me"].post("/opportunities", data={**typed, "reload": "1"}, follow_redirects=False)
    assert r.status_code == 200 and db.scalars(select(Opportunity)).all() == []
    is_open, inside = _more(r.text)
    assert is_open and "전기료를 줄이고 싶어요" in inside and "홍길동" in inside
    again = _fields(r.text, "/opportunities")
    assert (again["name"], again["next_step"], again["amount"]) == (["주차장 태양광"], ["현장 보기"], ["3억"])
    r = world["me"].post("/opportunities", data={**again, "customer_id": world["customer"].id, "need_ids": [n.id]}, follow_redirects=False)
    assert r.status_code == 303
    db.refresh(n)
    assert n.opportunity_id == db.scalars(select(Opportunity)).one().id


def _filled(html):
    """접힌 줄이 말하는 채워 둔 값 (없으면 빈 글)."""
    m = re.search(r'<span class="muted more-filled">채운 칸 \d+개: (.*?)</span></summary>', html)
    return m.group(1) if m else ""


def test_more_opens_only_for_an_error_inside_and_says_its_values_in_one_line(world, db):
    form = _fields(world["me"].get("/opportunities/new").text, "/opportunities")
    base = {**form, "customer_id": world["customer"].id}
    r = world["me"].post("/opportunities", data={**base, "name": "가", "amount": "많이"})
    assert r.status_code == 400 and _more(r.text)[0]
    r = world["me"].post("/opportunities", data={**base, "name": ""})
    assert r.status_code == 400 and not _more(r.text)[0] and _filled(r.text) == ""
    r = world["me"].post("/opportunities", data={**base, "name": "", "amount": "3억", "expected_close": "2027-05-01", "owner_user_id": "", "memo": "메모", "solution_ids": [world["solution"].id]})
    assert r.status_code == 400 and not _more(r.text)[0] and _filled(r.text) == "금액 3억 원 · 예상 날짜 5월 1일 · 솔루션 1개 · 메모"  # 접혀 있어도 적은 값을 말하고, 칸에 그대로 있다
    assert _fields(r.text, "/opportunities")["amount"] == ["3억"]
    r = world["me"].post("/opportunities", data={**base, "name": "가", "expected_close": "언젠가"})
    assert r.status_code == 400 and _more(r.text)[0] and 'id="e-expected_close"' in _more(r.text)[1] and _filled(r.text) == ""  # 펴져 있으면 칸이 말한다
    n = CustomerNeed(customer_id=world["customer"].id, content="전기료")
    db.add(n)
    db.commit()
    page = world["me"].get(f"/opportunities/new?customer_id={world['customer'].id}&need_id={n.id}").text
    assert not _more(page)[0] and _filled(page) == "고객 니즈 1건" and _fields(page, "/opportunities")["need_ids"] == [str(n.id)]


# ---- 새 제안 ----

def test_new_proposal_asks_customer_and_solution_first(world, db):
    db.add(Opportunity(name="진행 중인 건", customer_id=world["customer"].id))
    db.commit()
    page = world["me"].get("/proposals/new").text
    is_open, inside = _more(page)
    top = page.split('id="more"')[0]
    for name in ("customer_id", "opportunity_id", "solution_id"):
        assert f'name="{name}"' in top and f'name="{name}"' not in inside
    assert top.index('name="customer_id"') < top.index('name="opportunity_id"') < top.index('name="solution_id"')  # 영업기회는 늘 고객 바로 아래 (모양 규칙 7-4)
    for name in ("target_kind", "project_id", "request_memo", "business_types"):
        assert f'name="{name}"' in inside
    assert not is_open
    r = world["me"].post("/proposals", data={**_fields(page, "/proposals"), "customer_id": world["customer"].id, "solution_id": world["solution"].id}, follow_redirects=False)
    assert r.status_code == 303
    p = db.scalars(select(Proposal)).one()
    assert (p.customer_id, p.request_memo) == (world["customer"].id, "주차장 태양광 중심으로 제안")


def test_new_proposal_folds_what_another_screen_filled(world, db):
    pj = Project(name="지붕 태양광", customer_id=world["customer"].id)
    db.add(pj)
    db.commit()
    o = Opportunity(name="주차장 건", customer_id=world["customer"].id, project_id=pj.id, stage="proposing")
    db.add(o)
    db.commit()
    page = world["me"].get(f"/proposals/new?opportunity_id={o.id}").text
    form = _fields(page, "/proposals")
    assert not _more(page)[0] and _filled(page) == "프로젝트" and form["project_id"] == [str(pj.id)] and form["opportunity_id"] == [str(o.id)]


def test_solution_box_goes_into_the_memo_once_and_a_held_one_becomes_a_candidate(world, db):
    held = Solution(name="보류한 충전기", stage="hold")
    db.add(held)
    db.commit()
    form = _fields(world["me"].get(f"/proposals/new?solution_id={held.id}").text, "/proposals")
    assert form["solution_id"] == [str(held.id)]
    memo = "보류한 충전기 중심으로 제안\n가격은 빼고"
    world["me"].post("/proposals", data={**form, "customer_id": world["customer"].id, "request_memo": memo}, follow_redirects=False)
    p = db.scalars(select(Proposal)).one()
    assert p.request_memo == memo and p.extra_solution_ids == [held.id]


def test_a_missing_solution_is_an_error_beside_its_box(world, db):
    form = _fields(world["me"].get("/proposals/new").text, "/proposals")
    r = world["me"].post("/proposals", data={**form, "customer_id": world["customer"].id, "solution_id": "9999"})
    assert r.status_code == 400 and 'id="e-solution_id"' in r.text and db.scalars(select(Proposal)).all() == []


def test_group_proposal_still_works_from_the_folded_box(world, db):
    form = _fields(world["me"].get("/proposals/new").text, "/proposals")
    r = world["me"].post("/proposals", data={**form, "target_kind": "group", "group_name": ""})
    assert r.status_code == 400 and _more(r.text)[0]
    r = world["me"].post("/proposals", data={**form, "target_kind": "group", "group_name": "전국 지자체", "solution_id": world["solution"].id}, follow_redirects=False)
    assert r.status_code == 303
    p = db.scalars(select(Proposal)).one()
    assert p.group_name == "전국 지자체" and p.request_memo.startswith("주차장 태양광 중심으로")


# ---- 수주로 바꾸기 ----

def test_win_page_takes_the_approval_date_in_one_step(world, db):
    o = _opp(db, world, stage="negotiating")
    won = lambda: next(m for m in goals.progress(db, 2027, date(2027, 6, 1))["metrics"] if m.code == "won").count  # noqa: E731
    before = won()
    form = _fields(world["me"].get(f"/opportunities/{o.id}/close?to=won").text, f"/opportunities/{o.id}/close")
    assert form["won_approved_on"] == [""] and form["won_amount"] == [""]
    reason = re.search(r'name="reason" value="(\w+)"', world["me"].get(f"/opportunities/{o.id}/close?to=won").text).group(1)
    r = world["me"].post(f"/opportunities/{o.id}/close", data={**form, "reason": reason, "won_approved_on": "2027-03-02", "won_amount": "3억", "make_project": ""}, follow_redirects=False)
    assert r.status_code == 303
    db.refresh(o)
    assert (o.stage, o.won_approved_on, int(o.won_amount)) == ("won", date(2027, 3, 2), 300_000_000)
    assert won() == before + 1


def test_win_page_leaves_the_boxes_optional_and_never_wipes(world, db):
    o = _opp(db, world, stage="negotiating", won_approved_on=date(2027, 1, 3), won_amount=100)
    url = f"/opportunities/{o.id}/close"
    page = world["me"].get(url + "?to=won").text
    reason = re.search(r'name="reason" value="(\w+)"', page).group(1)
    form = {**_fields(page, url), "reason": reason}
    r = world["me"].post(url, data={**form, "won_approved_on": "", "won_amount": "3억"})
    assert r.status_code == 400 and "품의 결재일을 적어 주세요" in r.text and 'value="3억"' in r.text
    db.refresh(o)
    assert o.stage == "negotiating"
    r = world["me"].post(url, data={**form, "won_approved_on": "", "won_amount": ""}, follow_redirects=False)
    assert r.status_code == 303
    db.refresh(o)
    assert (o.stage, o.won_approved_on, int(o.won_amount)) == ("won", date(2027, 1, 3), 100)


def test_losing_ignores_the_win_boxes(world, db):
    o = _opp(db, world, stage="negotiating")
    url = f"/opportunities/{o.id}/close"
    page = world["me"].get(url + "?to=lost").text
    assert "won_approved_on" not in page
    reason = re.search(r'name="reason" value="(\w+)"', page).group(1)
    world["me"].post(url, data={**_fields(page, url), "reason": reason, "won_approved_on": "2027-01-05"}, follow_redirects=False)
    db.refresh(o)
    assert o.stage == "lost" and o.won_approved_on is None


# ---- 고객 니즈 · 계약 · 프로젝트의 띠 ----

def test_need_points_to_its_opportunity(world, db):
    n = CustomerNeed(customer_id=world["customer"].id, content="전기료")
    db.add(n)
    db.commit()
    page = world["me"].get(f"/needs/{n.id}").text
    assert "영업기회 만들기" in _strip(page) and len(_blue(page)) == 1
    o = _opp(db, world)
    n.opportunity_id = o.id
    db.commit()
    page = world["me"].get(f"/needs/{n.id}").text
    assert f'href="/opportunities/{o.id}"' in _strip(page) and "영업기회 보기" in _strip(page) and len(_blue(page)) == 1


def test_need_says_nothing_about_an_opportunity_out_of_view(world, db):
    n = CustomerNeed(customer_id=world["customer"].id, content="전기료")
    o = _opp(db, world, by="sechan", name="비밀 사업")
    db.add(n)
    db.flush()
    n.opportunity_id = o.id
    db.commit()
    page = world["me"].get(f"/needs/{n.id}").text
    assert "비밀 사업" not in page and f"/opportunities/{o.id}" not in page and _strip(page) == ""


def test_project_leads_with_writing_a_record(world, db):
    p = Project(name="태양광 구축", customer_id=world["customer"].id)
    db.add(p)
    db.commit()
    page = world["me"].get(f"/projects/{p.id}").text
    strip = _strip(page)
    assert f'class="button primary" href="/activities/new?project_id={p.id}"' in strip and "제안 만들기" in strip
    assert len(_blue(page)) == 1 and 'class="bizflow"' in page


def _contract(db, w, **kw):
    c = Contract(**{"name": "태양광 공급 계약", "customer_id": w["customer"].id, "status": "reviewing", "owner_user_id": w["hana"].id, "created_by_id": w["hana"].id, **kw})
    db.add(c)
    db.commit()
    return c


FULL = {"kind": "purchase", "our_role": "buyer", "signed_on": date(2027, 1, 1), "start_on": date(2027, 1, 1), "end_on": date(2028, 1, 1), "amount": 1000,
        "payment_terms": "월말", "auto_renew": False}


def test_contract_has_one_blue_button_and_folded_boxes(world, db):
    c = _contract(db, world)
    page = world["me"].get(f"/contracts/{c.id}").text
    assert "빈 값 채우기" in _strip(page) and len(_blue(page)) == 1 and 'class="bizflow"' in page
    assert re.search(r'<details class="add-fold" id="version-add"><summary>\+ 계약서 버전 추가', page)
    assert page.count('<details class="add-fold"') == 3 and '<details class="add-fold" open' not in page


def test_contract_buttons_open_the_box_they_name(world, db):
    from app import next_step
    c = _contract(db, world, status="waiting", **FULL)
    assert not next_step.contract_blanks(c)  # 빈 값이 남으면 그 줄이 먼저다: 이 시험은 그 다음 줄을 본다
    page = world["me"].get(f"/contracts/{c.id}").text
    href = re.search(r'class="button primary" href="([^"]+)"', _strip(page)).group(1)
    opened = world["me"].get(href.split("#")[0]).text
    assert '<details class="add-fold" id="version-add" open>' in opened
    form = _fields(opened, f"/contracts/{c.id}/versions")
    r = world["me"].post(f"/contracts/{c.id}/versions", data={**form, "v_name": "1차안", "v_received_on": "2027-01-05"}, follow_redirects=False)
    assert r.status_code == 303
    db.refresh(c)
    c.status = "reviewing"
    db.commit()
    page = world["me"].get(f"/contracts/{c.id}").text
    href = re.search(r'class="button primary" href="([^"]+)"', _strip(page)).group(1)
    opened = world["me"].get(href.split("#")[0]).text
    assert "+ 검토 의견 추가" in opened and '<details class="add-fold" open><summary>+ 검토 의견 추가' in opened
    vid = c.versions[0]["id"]
    r = world["me"].post(f"/contracts/{c.id}/versions/{vid}/reviews", data={"_rev": rev_of(c), "rv_id": "", "rv_clause": "3조", "rv_summary": "지체상금", "rv_grade": "high", "rv_ask": "낮추기"}, follow_redirects=False)
    assert r.status_code == 303
    db.refresh(c)
    assert c.versions[0]["reviews"][0]["clause"] == "3조"


def test_contract_of_another_team_stays_closed(world, db):
    c = _contract(db, world, owner_user_id=world["sechan"].id, created_by_id=world["sechan"].id, team_id=world["sechan"].team_id)
    assert world["me"].get(f"/contracts/{c.id}").status_code == 404


# ---- 도움말 ----

def test_help_flow_has_win_and_contract_and_clean_particles(world):
    page = world["me"].get("/help").text
    flow = page.split('class="card stack help-flow"')[1].split("</section>")[0]
    names = re.findall(r'class="fnode" href="[^"]*">([^<]+)<', flow)
    assert names[names.index("제안 건"):names.index("제안 건") + 4] == ["제안 건", "수주", "계약 기록", "프로젝트"]
    for wrong in ("영업기회을", "솔루션를", "프로젝트을", "유래", "박스 등록에", "사전 태핑", "고객 태핑"):
        assert wrong not in page


def test_solution_table_leaves_out_management_columns(world):
    page = world["me"].get("/solutions?view=table").text
    heads = [re.sub(r"<[^>]+>", "", h).strip() for h in re.findall(r"<th[^>]*>(.*?)</th>", page, re.S)]
    assert [h.split("\n")[0].strip() for h in heads] == ["솔루션", "준비 단계", "가능한 사업방식", "분야", "파트너", "최근 활동"]


def test_same_name_notice_lists_only_records_the_viewer_can_open(world, db):
    """같은 이름 안내는 볼 수 있는 기록으로만 나온다: 다른 팀 것만 있으면 안내 없이 저장되고, 섞여 있으면 내 팀 것만 보인다."""
    form = {"name": "가나시 태양광", "customer_id": str(world["customer"].id), "progress": "1"}
    theirs = _opp(db, world, by="sechan")
    assert world["me"].post("/opportunities", data=form, follow_redirects=False).status_code == 303
    mine = db.scalars(select(Opportunity).where(Opportunity.id != theirs.id)).one()
    for extra in ({}, {"proposal_id": ""}):
        page = world["me"].post("/opportunities", data={**form, **extra}).text
        notice = page.split('data-dup="1"')[1].split("</div>")[0]
        assert f'href="/opportunities/{mine.id}"' in notice and f"/opportunities/{theirs.id}" not in page
    page = world["me"].post("/opportunities", data={**form, "reload": "1"}).text  # 불러오기만 누른 화면에는 안내가 없다
    assert "data-dup" not in page and f"/opportunities/{theirs.id}" not in page
