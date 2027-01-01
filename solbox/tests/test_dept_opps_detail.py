"""본부 영업기회 상세·수정·업셀링 후보·고객 안내·활동 기록 연결."""
import re
from datetime import date, datetime

from sqlalchemy import select

from app import dept_opps
from app.guards import rev_of
from app.models import Activity, Customer, DeptOppSolution, DeptOpportunity, Solution

T0 = datetime(2026, 12, 1, 9, 0)


def _opp(db, code="A1", name="스마트 관제 고도화", **kw):
    kw.setdefault("client", "○○공사")
    d = DeptOpportunity(code=code, name=name, first_seen_at=T0, last_seen_at=T0, dept="B2B", team="공공1팀", status_raw="영업기회",
                        amount=1_230_000_000, expected_date=date(2027, 3, 15), owner="홍길동", remark="원본 비고", **kw)
    db.add(d)
    db.flush()
    return d


def _sol(db, name="AI 영상분석", stage="boxed"):
    s = Solution(name=name, stage=stage)
    db.add(s)
    db.flush()
    return s


def _selected(page, field):
    if f'data-field="{field}"' not in page:
        return []
    box = page.split(f'data-field="{field}"')[1].split("</fieldset>")[0]
    return [int(v) for v in re.findall(r'value="(\d+)" checked', box)]


def test_detail_shows_source_readonly(user_client, db):
    d = _opp(db)
    db.commit()
    page = user_client.get(f"/dept-opportunities/{d.id}").text
    assert "스마트 관제 고도화" in page and "○○공사" in page and "공공1팀" in page and "홍길동" in page and "원본 비고" in page
    assert "12.3억" in page or "12억" in page
    assert f'href="/dept-opportunities/{d.id}/edit"' in page
    assert f'href="/activities/new?dept_opportunity_id={d.id}"' in page
    assert "함께 제안할 것" in page and "AI에게 추천받기" in page and "직접 고르기" in page
    assert f"/dept-opportunities/{d.id}/delete" not in page  # 삭제 없음 (원본이 SAP)
    form = user_client.get(f"/dept-opportunities/{d.id}/edit").text
    assert 'name="review_status"' in form and 'name="customer_id"' in form and 'name="memo"' in form and 'name="_rev"' in form
    for f in ("name", "client", "amount", "owner", "remark", "code"):
        assert f'name="{f}"' not in form
    # 원본 칸을 보내도 바뀌지 않는다
    r = user_client.post(f"/dept-opportunities/{d.id}/edit", data={"_rev": rev_of(d), "review_status": "skip", "memo": "메모 한 줄", "customer_id": "",
                                                                    "name": "바꾼 이름", "client": "바꾼 발주처"}, follow_redirects=False)
    assert r.status_code == 303 and "notice=saved" in r.headers["location"]
    db.expire_all()
    d = db.get(DeptOpportunity, d.id)
    assert (d.name, d.client, d.review_status, d.memo) == ("스마트 관제 고도화", "○○공사", "skip", "메모 한 줄")
    assert user_client.get("/dept-opportunities/999999").status_code == 404


def test_edit_rev_conflict(user_client, db):
    d = _opp(db)
    db.commit()
    old = rev_of(d)
    assert user_client.post(f"/dept-opportunities/{d.id}/edit", data={"_rev": old, "review_status": "skip", "memo": "첫 저장"}, follow_redirects=False).status_code == 303
    r = user_client.post(f"/dept-opportunities/{d.id}/edit", data={"_rev": old, "review_status": "unreviewed", "memo": "옛 화면"}, follow_redirects=False)
    assert r.status_code == 409 and "옛 화면" in r.text and "저장하지 않았어요" in r.text
    db.expire_all()
    assert db.get(DeptOpportunity, d.id).memo == "첫 저장"
    bad = user_client.post(f"/dept-opportunities/{d.id}/edit", data={"_rev": rev_of(db.get(DeptOpportunity, d.id)), "review_status": "zzz", "memo": ""}, follow_redirects=False)
    assert bad.status_code == 400


def test_candidate_add_remove(user_client, db):
    d = _opp(db)
    s = _sol(db)
    hold = _sol(db, "보류 솔루션", stage="hold")
    db.commit()
    page = user_client.get(f"/dept-opportunities/{d.id}").text
    assert f'value="{s.id}"' in page and f'value="{hold.id}"' not in page  # 보류 솔루션은 고를 수 없다
    before = db.get(DeptOpportunity, d.id).updated_at
    r = user_client.post(f"/dept-opportunities/{d.id}/candidates", data={"solution_id": str(s.id), "reason": "관제 영상 활용"}, follow_redirects=False)
    assert r.status_code == 303 and "notice=dept_candidate_added" in r.headers["location"]
    user_client.post(f"/dept-opportunities/{d.id}/candidates", data={"solution_id": str(s.id), "reason": "두 번째"}, follow_redirects=False)
    db.expire_all()
    d = db.get(DeptOpportunity, d.id)
    assert d.review_status == "candidate"
    assert [(c.solution_id, c.reason, c.source) for c in d.candidates] == [(s.id, "관제 영상 활용", "")]
    assert d.updated_at >= before
    page = user_client.get(f"/dept-opportunities/{d.id}").text
    assert "관제 영상 활용" in page and f"/dept-opportunities/{d.id}/candidates/{s.id}/remove" in page
    # 틀린 값은 저장하지 않는다
    assert user_client.post(f"/dept-opportunities/{d.id}/candidates", data={"solution_id": "abc", "reason": ""}, follow_redirects=False).status_code == 400
    assert user_client.post(f"/dept-opportunities/{d.id}/candidates", data={"solution_id": str(hold.id), "reason": ""}, follow_redirects=False).status_code == 400
    r = user_client.post(f"/dept-opportunities/{d.id}/candidates/{s.id}/remove", follow_redirects=False)
    assert r.status_code == 303 and "notice=dept_candidate_removed" in r.headers["location"]
    db.expire_all()
    assert db.scalars(select(DeptOppSolution)).all() == []
    # 모듈 함수: 이미 있으면 False, skip 이면 그대로 둔다
    d = db.get(DeptOpportunity, d.id)
    d.review_status = "skip"
    assert dept_opps.add_candidate(db, d, s.id, "다시") is True and d.review_status == "skip"
    assert dept_opps.add_candidate(db, d, s.id, "또") is False
    assert dept_opps.remove_candidate(db, d, s.id) is True and dept_opps.remove_candidate(db, d, s.id) is False


def test_customer_hint(user_client, db):
    d = _opp(db, client="(주)한빛물류")
    hanbit = Customer(name="한빛물류")
    alias = Customer(name="HB 로지스", aliases="한빛 물류 주식회사")
    other = Customer(name="대성병원")
    db.add_all([hanbit, alias, other])
    db.commit()
    hints = dept_opps.customer_hints(db, d)
    assert {c.id for c in hints} == {hanbit.id, alias.id}
    page = user_client.get(f"/dept-opportunities/{d.id}").text
    assert "이 고객인가요?" in page and "한빛물류" in page and "대성병원" not in page
    assert db.get(DeptOpportunity, d.id).customer_id is None  # 자동 연결 없음
    r = user_client.post(f"/dept-opportunities/{d.id}/customer", data={"customer_id": str(hanbit.id)}, follow_redirects=False)
    assert r.status_code == 303 and "notice=dept_customer_linked" in r.headers["location"]
    db.expire_all()
    assert db.get(DeptOpportunity, d.id).customer_id == hanbit.id
    assert hanbit.id not in {c.id for c in dept_opps.customer_hints(db, db.get(DeptOpportunity, d.id))}
    page = user_client.get(f"/dept-opportunities/{d.id}").text
    hist = page.split('id="h-link-hist"')[1].split("</section>")[0]  # 접힌 "연결 이력" 카드 (main 2026-12-02): 고객을 이은 줄 (R58)
    assert f'href="/customers/{hanbit.id}"' in hist and "이음" in hist
    assert page.replace(hist, "").count(f'href="/customers/{hanbit.id}"') == 1  # 검토 카드에만 (연결된 것에 다시 나오지 않는다)
    cust = user_client.get(f"/customers/{hanbit.id}").text
    assert f'href="/dept-opportunities/{d.id}"' in cust and "본부 영업기회" in cust
    # 빈 값은 연결을 푼다
    user_client.post(f"/dept-opportunities/{d.id}/customer", data={"customer_id": ""}, follow_redirects=False)
    db.expire_all()
    assert db.get(DeptOpportunity, d.id).customer_id is None
    assert user_client.post(f"/dept-opportunities/{d.id}/customer", data={"customer_id": "999999"}, follow_redirects=False).status_code == 400


def test_activity_prefill(user_client, db):
    c = Customer(name="한빛물류")
    db.add(c)
    db.flush()
    d = _opp(db, customer_id=c.id)
    s = _sol(db)
    db.add(DeptOppSolution(dept_opportunity_id=d.id, solution_id=s.id, reason="r"))
    db.commit()
    page = user_client.get(f"/activities/new?manual=1&dept_opportunity_id={d.id}").text
    assert _selected(page, "dept_opportunity_ids") == [d.id]
    assert _selected(page, "solution_ids") == [s.id] and _selected(page, "customer_ids") == [c.id]
    memo = user_client.get(f"/activities/new?dept_opportunity_id={d.id}").text
    assert f'<input type="hidden" name="dept_opportunity_id" value="{d.id}">' in memo and "에 연결해 저장해요" in memo
    # 원문만 저장: 셋 다 이어받는다
    r = user_client.post("/activities/raw", data={"raw_text": "통화 메모", "dept_opportunity_id": str(d.id), "solution_id": str(s.id),
                                                  "customer_id": str(c.id), "_tok": "t-raw"}, follow_redirects=False)
    assert r.status_code == 303
    a = db.scalars(select(Activity)).one()
    db.refresh(a)
    assert [x.id for x in a.dept_opportunities] == [d.id] and [x.id for x in a.solutions] == [s.id] and [x.id for x in a.customers] == [c.id]
    detail = user_client.get(f"/dept-opportunities/{d.id}").text
    assert f'href="/activities/{a.id}"' in detail
    assert f'href="/dept-opportunities/{d.id}"' in user_client.get(f"/activities/{a.id}").text  # 활동 기록 상세 "연결된 것" (R57)
    # 직접 입력 폼으로 저장해도 연결된다, 모두 풀면 비운다
    r = user_client.post("/activities", data={"raw_text": "직접", "dept_opportunity_ids": ["", str(d.id)], "_tok": "t-form"}, follow_redirects=False)
    assert r.status_code == 303
    a2 = db.get(Activity, int(r.headers["location"].split("/")[2].split("?")[0]))
    db.refresh(a2)
    assert [x.id for x in a2.dept_opportunities] == [d.id]
    edit = user_client.get(f"/activities/{a2.id}/edit").text
    assert _selected(edit, "dept_opportunity_ids") == [d.id]
    user_client.post(f"/activities/{a2.id}", data={"raw_text": "직접", "dept_opportunity_ids": "", "_rev": rev_of(a2)}, follow_redirects=False)
    db.expire_all()
    assert db.get(Activity, a2.id).dept_opportunities == []
    # 칸이 오지 않은 옛 화면의 저장은 연결을 그대로 둔다
    a = db.get(Activity, a.id)
    user_client.post(f"/activities/{a.id}", data={"raw_text": "통화 메모", "_rev": rev_of(a)}, follow_redirects=False)
    db.expire_all()
    assert [x.id for x in db.get(Activity, a.id).dept_opportunities] == [d.id]


def test_activity_prefill_two_candidates_no_solution(user_client, db):
    d = _opp(db)
    s1, s2 = _sol(db, "가"), _sol(db, "나")
    db.add_all([DeptOppSolution(dept_opportunity_id=d.id, solution_id=s1.id), DeptOppSolution(dept_opportunity_id=d.id, solution_id=s2.id)])
    db.commit()
    page = user_client.get(f"/activities/new?manual=1&dept_opportunity_id={d.id}").text
    assert _selected(page, "dept_opportunity_ids") == [d.id] and _selected(page, "solution_ids") == [] and _selected(page, "customer_ids") == []
    assert _selected(user_client.get("/activities/new?manual=1&dept_opportunity_id=abc").text, "dept_opportunity_ids") == []


def test_solution_detail_shows_dept_candidates(user_client, db):
    s = _sol(db)
    d = _opp(db, name="진행 건")
    won = _opp(db, code="B2", name="끝난 건", status_bucket="won")
    db.add_all([DeptOppSolution(dept_opportunity_id=won.id, solution_id=s.id), DeptOppSolution(dept_opportunity_id=d.id, solution_id=s.id)])
    db.commit()
    page = user_client.get(f"/solutions/{s.id}").text
    assert "업셀링 후보 본부 영업기회" in page
    assert page.index(f'href="/dept-opportunities/{d.id}"') < page.index(f'href="/dept-opportunities/{won.id}"')  # 진행 중인 것 먼저
