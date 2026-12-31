"""니즈와 솔루션 맞춰 보기 (2027-01-01, app/matching.py): 분야로 맞추고 그렇다고 밝힌다, 이미 제안한 고객은 뺀다, 리서치 자료는 세지 않는다,
제안·활동 기록·영업기회는 보는 사람이 볼 수 있는 것만 본다, 기록이 많아도 질의 수가 늘지 않는다."""
import re
from contextlib import contextmanager
from datetime import datetime
from types import SimpleNamespace

import pytest
from sqlalchemy import event

from app import matching, proposals
from app.models import Activity, Customer, CustomerNeed, Opportunity, Proposal, Solution, SolutionField, User
from tests.conftest import make_user
from tests.test_team_visibility import _login, _team


@pytest.fixture
def w(app, db):
    w = SimpleNamespace(f=SolutionField(name="가상 냉방", sort_order=90), g=SolutionField(name="가상 농장", sort_order=91))
    w.a, w.b, w.c = (Customer(name=n) for n in ("가상병원", "가상물류", "가상제조"))
    db.add_all([w.f, w.g, w.a, w.b, w.c])
    db.flush()
    w.box = Solution(name="냉방 최적화", stage="boxed", field_id=w.f.id, summary="전기 아끼기")
    w.new = Solution(name="가 냉방 진단", stage="intake", field_id=w.f.id)
    w.hold = Solution(name="멈춘 냉방", stage="hold", field_id=w.f.id)
    w.blank = Solution(name="분야 없는 것", stage="boxed")
    w.paper = Solution(name="냉방 리서치 자료", stage="intake", field_id=w.f.id, candidate_since=datetime.now())
    w.na = CustomerNeed(customer_id=w.a.id, content="병동이 더워요", field_id=w.f.id)
    w.nb = CustomerNeed(customer_id=w.b.id, content="창고 냉방비가 커요", field_id=w.f.id)
    w.done = CustomerNeed(customer_id=w.c.id, content="이미 풀린 것", field_id=w.f.id, status="resolved")
    db.add_all([w.box, w.new, w.hold, w.blank, w.paper, w.na, w.nb, w.done])
    db.commit()
    return w


@contextmanager
def queries(db):
    seen = []

    def hook(conn, cursor, statement, *_):
        seen.append(statement)

    engine = db.get_bind()
    event.listen(engine, "before_cursor_execute", hook)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", hook)


def card(html: str) -> str:
    found = re.search(r'<section class="card stack main-rel" id="matches".*?</section>', html, re.S)
    return found.group(0) if found else ""


def names(m):
    return [i.obj.name for i in m.items]


# ---- 니즈 → 솔루션 ----

def test_need_shows_same_field_solutions_and_says_it_is_by_field(user_client, db, w):
    html = card(user_client.get(f"/needs/{w.na.id}").text)
    assert html.index("냉방 최적화") < html.index("가 냉방 진단")  # 많이 진행된 단계가 먼저
    assert all(x not in html for x in ("멈춘 냉방", "분야 없는 것", "냉방 리서치 자료"))
    assert "같은 분야(가상 냉방)" in html and "내용까지 견준 것은 아니니" in html and "분야가 비어 견주지 못한 솔루션이 1개" in html
    assert f"/opportunities/new?customer_id={w.a.id}&amp;need_id={w.na.id}&amp;solution_id={w.box.id}" in html
    assert html.count("item-act") == 2 and "<script" not in html  # 결과마다 버튼 하나, 스크립트 없이
    assert "가상물류" in html and "가상제조" not in html  # 같은 분야의 니즈가 있는 다른 고객 (풀린 니즈는 세지 않는다)


def test_need_button_opens_a_filled_opportunity_form(user_client, db, w):
    html = user_client.get(f"/opportunities/new?customer_id={w.a.id}&need_id={w.na.id}&solution_id={w.box.id}").text
    picked = re.findall(r'<input[^>]*name="solution_ids"[^>]*>', html)
    assert [x for x in picked if "checked" in x and f'value="{w.box.id}"' in x] and sum("checked" in x for x in picked) == 1
    for bad in (w.paper.id, 999999, "abc"):  # 리서치 자료·없는 번호·글자는 무시한다
        page = user_client.get(f"/opportunities/new?customer_id={w.a.id}&solution_id={bad}")
        assert page.status_code == 200 and not [x for x in re.findall(r'<input[^>]*name="solution_ids"[^>]*>', page.text) if "checked" in x]


def test_need_with_an_opportunity_goes_to_a_proposal(user_client, db, w):
    opp = Opportunity(name="병동 냉방", customer_id=w.a.id, stage="discovery")
    db.add(opp)
    db.flush()
    opp.solutions, w.na.opportunity_id = [w.new], opp.id
    db.commit()
    html = card(user_client.get(f"/needs/{w.na.id}").text)
    assert f"/proposals/new?opportunity_id={opp.id}&amp;solution_id={w.box.id}" in html and "영업기회 만들기" not in html
    assert "이 고객의 영업기회에서 검토했어요" in html


def test_need_marks_solutions_already_proposed_even_in_a_group_proposal(user_client, db, w):
    p = Proposal(title="묶음", target_kind="group", group_name="병원들")
    db.add(p)
    db.flush()
    p.group_customers, p.solutions = [w.a], [w.box]
    db.commit()
    assert "이 고객에게 이미 제안했어요" in card(user_client.get(f"/needs/{w.na.id}").text)


def test_need_without_field_customer_or_solution(user_client, db, w):
    blank = CustomerNeed(customer_id=w.a.id, content="분야를 모르는 니즈")
    loose = CustomerNeed(customer_name="처음 듣는 곳", content="고객이 없는 니즈", field_id=w.f.id)
    alone = CustomerNeed(customer_id=w.a.id, content="온실 습도", field_id=w.g.id)
    db.add_all([blank, loose, alone])
    db.commit()
    assert f'href="/needs/{blank.id}/edit">분야 고르기' in card(user_client.get(f"/needs/{blank.id}").text)
    html = card(user_client.get(f"/needs/{loose.id}").text)
    assert "item-act" not in html and f'href="/needs/{loose.id}/edit">고객 잇기' in html
    assert "아직 솔루션이 없어요" in card(user_client.get(f"/needs/{alone.id}").text)
    assert card(user_client.get(f"/needs/{w.done.id}").text) == ""  # 풀린 니즈에는 권하지 않는다


# ---- 솔루션 → 고객 ----

def test_solution_shows_customers_not_yet_proposed(user_client, db, w):
    p = Proposal(title="물류 냉방", customer_id=w.b.id)
    act = Activity(raw_text="원문", title="제조 미팅")
    db.add_all([p, act, CustomerNeed(content="이름만 적힌 니즈", customer_name="모르는 곳", field_id=w.f.id), CustomerNeed(customer_id=w.c.id, content="분야 빈 니즈")])
    db.flush()
    p.solutions, act.solutions, act.customers = [w.box], [w.box], [w.c]
    db.commit()
    html = card(user_client.get(f"/solutions/{w.box.id}").text)
    assert html.index("가상병원") < html.index("가상제조") and "가상물류" not in html
    assert "병동이 더워요" in html and "활동 기록에서 이야기했어요" in html
    assert "이미 제안한 고객 1곳은 뺐어요" in html and "이어지지 않은 니즈가 1건" in html and "견주지 못한 니즈가 1건" in html
    assert "니즈는 분야로만 맞춘 것이니" in html and "내가 볼 수 있는 것만" in html
    assert f"/opportunities/new?customer_id={w.a.id}&amp;need_id={w.na.id}&amp;solution_id={w.box.id}" in html
    assert f"/proposals/new?customer_id={w.c.id}&amp;solution_id={w.box.id}" in html  # 니즈가 없으면 그 고객에게 바로 제안


def test_solution_without_field_or_on_hold_or_a_material(user_client, db, w):
    assert f'href="/solutions/{w.blank.id}/edit">분야 고르기' in card(user_client.get(f"/solutions/{w.blank.id}").text)
    assert card(user_client.get(f"/solutions/{w.hold.id}").text) == ""
    assert 'id="matches"' not in user_client.get(f"/research/candidates/{w.paper.id}").text


# ---- 팀 보기 범위 ----

def _other_team(app, db, w):
    kim, park = make_user(db, "kim"), make_user(db, "park")
    kim.team_id, park.team_id = _team(db, "A팀").id, _team(db, "B팀").id
    db.commit()
    p = Proposal(title="B팀 제안", customer_id=w.a.id, created_by_id=park.id)
    act = Activity(raw_text="원문", title="B팀 미팅", created_by_id=park.id)
    opp = Opportunity(name="B팀 기회", customer_id=w.c.id, owner_user_id=park.id, created_by_id=park.id)
    mine = Opportunity(name="B팀 물류 기회", customer_id=w.b.id, owner_user_id=park.id, created_by_id=park.id)
    db.add_all([p, act, opp, mine])
    db.flush()
    p.solutions, act.solutions, act.customers, opp.solutions = [w.box], [w.box], [w.c], [w.box]
    w.nb.opportunity_id = mine.id
    db.commit()
    return kim, park


def _facts(m):
    return [(i.obj.name, i.action, tuple(i.marks)) for i in m.items], m.total, m.skipped


@pytest.mark.parametrize("scoped", [True, False])  # 화면으로 볼 때와 함수를 바로 부를 때 답이 같다
def test_answers_use_only_records_the_person_can_see(app, db, w, scoped):
    kim, park = _other_team(app, db, w)
    if scoped:
        html = card(_login(app, "kim").get(f"/solutions/{w.box.id}").text)
        assert "가상병원" in html and "가상제조" not in html and "이미 제안한" not in html and "검토했어요" not in html
        need = card(_login(app, "kim").get(f"/needs/{w.na.id}").text)
        assert "이미 제안했어요" not in need
        assert "가상제조" in card(_login(app, "park").get(f"/solutions/{w.box.id}").text)
        return
    rows, total, skipped = _facts(matching.for_solution(db, kim, w.box))
    assert [r[0] for r in rows] == ["가상물류", "가상병원"] and (total, skipped) == (2, 0) and not any(r[2] for r in rows)
    assert all("opportunity_id=" not in r[1][1] for r in rows)  # 볼 수 없는 영업기회로 잇지 않는다
    assert not any(i.marks for i in matching.for_need(db, kim, w.na).items)
    assert "opportunity_id=" not in matching.for_need(db, kim, w.nb).items[0].action[1]
    rows, total, skipped = _facts(matching.for_solution(db, park, w.box))
    assert [r[0] for r in rows] == ["가상물류", "가상제조"] and skipped == 1
    assert matching.for_need(db, park, w.na).items[0].marks == ["이 고객에게 이미 제안했어요"]


# ---- 목록 ----

def test_need_list_tells_fields_without_solutions_and_blank_ones(user_client, db, w):
    db.add_all([CustomerNeed(customer_id=w.a.id, content="온실 습도", field_id=w.g.id), CustomerNeed(customer_id=w.a.id, content="분야 빈 것")])
    db.commit()
    html = user_client.get("/needs").text
    note = re.search(r'id="match-gaps".*?</div>', html, re.S).group(0)
    assert f'href="/needs?field_id={w.g.id}">가상 농장 1건' in note and "가상 냉방" not in note and '#field-none">1건' in note
    grouped = user_client.get("/needs?group=field").text
    assert 'id="field-none"' in grouped and "같은 분야 솔루션 2개" in grouped and "솔루션 없음" in grouped
    assert 'id="match-gaps"' not in user_client.get(f"/needs?field_id={w.f.id}").text  # 걸러 본 목록의 수가 아니라서 그리지 않는다


# ---- AI 제안 후보의 순서 ----

def test_proposal_puts_same_field_solutions_after_the_reviewed_ones(db, w):
    opp = Opportunity(name="병동 냉방", customer_id=w.a.id, stage="discovery")
    db.add(opp)
    db.flush()
    opp.solutions, w.na.opportunity_id = [w.blank], opp.id
    p = Proposal(title="t", customer_id=w.a.id, opportunity_id=opp.id, extra_solution_ids=[w.paper.id])
    db.add(p)
    db.commit()
    groups = proposals.priority_groups(db, p)
    assert [[s.name for s in g["solutions"]] for g in groups] == [["분야 없는 것"], ["가 냉방 진단", "냉방 최적화"]]  # 리서치 자료·보류는 넣지 않는다
    assert "분야로만 맞춘 것" in groups[1]["reason"]
    every = {s.id for s in proposals.candidate_solutions(db, p)}
    assert every == {w.blank.id, w.box.id, w.new.id, w.paper.id}  # 후보의 집합은 그대로다


# ---- 기록이 많아도 ----

def test_query_count_does_not_grow_with_a_thousand_records(app, db, w, user_client):
    user = db.query(User).filter_by(username="kim").one()

    def measure():
        db.expire_all()
        db.refresh(user), db.refresh(w.box), db.refresh(w.na)
        out = []
        for run in (lambda: matching.for_need(db, user, w.na), lambda: matching.for_solution(db, user, w.box), lambda: matching.gaps(db)):
            with queries(db) as seen:
                run()
            out.append(len(seen))
        for url in (f"/needs/{w.na.id}", "/needs"):  # 솔루션 상세의 "연결된 것"은 이어진 기록 500건마다 질의를 나눈다 (원래 있던 `relations`): 위에서 이 카드의 몫만 센다
            with queries(db) as seen:
                assert user_client.get(url).status_code == 200
            out.append(len(seen))
        return out

    def add(n, start):
        custs = [Customer(name=f"많은 고객 {i}") for i in range(start, start + n)]
        db.add_all(custs)
        db.flush()
        db.add_all([CustomerNeed(customer_id=c.id, content=f"니즈 {c.id}", field_id=w.f.id) for c in custs])
        db.add_all([Solution(name=f"많은 솔루션 {i}", stage="boxed", field_id=w.f.id) for i in range(start, start + n)])
        for c in custs[: n // 2]:
            p, a = Proposal(title=f"제안 {c.id}", customer_id=c.id), Activity(raw_text="r", title=f"미팅 {c.id}")
            p.solutions, a.solutions, a.customers = [w.box], [w.box], [c]
            db.add_all([p, a])
        db.commit()

    add(12, 0)
    few = measure()
    add(1000, 12)
    assert measure() == few
    m = matching.for_solution(db, user, w.box)
    assert len(m.items) == matching.SHOWN and m.total == 2 + 6 + 500 and m.skipped == 6 + 500
