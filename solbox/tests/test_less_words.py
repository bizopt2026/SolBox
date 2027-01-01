"""덜기 (모양 규칙 7-9 가, 2027-01-01): 뺀 글과 접은 일이 정한 자리에 그대로 있는지. 이름은 모두 지어낸 것이다."""
import re
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app.models import Activity, Customer, CustomerNeed, FollowUp, Opportunity, Proposal, Team, User

TODAY = date.today()


def _day(n):
    return TODAY + timedelta(days=n)


@pytest.fixture
def world(user_client, db):
    kim = db.scalars(select(User).where(User.username == "kim")).one()
    team = Team(name="솔루션팀"); db.add(team); db.flush(); kim.team_id = team.id
    c = Customer(name="다라시"); db.add(c); db.flush()
    o = Opportunity(name="가로등 교체", customer_id=c.id, owner_user_id=kim.id, stage="proposing", amount=90_000_000, expected_close=_day(20)); db.add(o); db.flush()
    db.add_all([CustomerNeed(content=f"밝은 길이 필요함 {i}", customer_id=c.id, opportunity_id=o.id) for i in range(2)])
    db.add(Activity(title="다라시 방문", raw_text="x", date=_day(-3), customers=[c], opportunities=[o], created_by_id=kim.id))
    db.commit()
    return kim, c, o


def _main(page):
    return page[page.index("<main"):page.index("</main>")]


def _section(page, mark):
    i = page.index(mark)
    return page[i:page.index("</section>", i)]


def test_write_button_on_top_is_filled_with_this_record(user_client, world):
    _, c, o = world
    page = user_client.get(f"/opportunities/{o.id}").text
    top = page[page.index('class="button top-write"'):].split(">")[0]
    assert f"opportunity_id={o.id}" in top and f"customer_id={c.id}" in top
    form = user_client.get(f"/activities/new?opportunity_id={o.id}&customer_id={c.id}").text
    assert "다라시" in form and "가로등 교체" in form
    assert 'class="button top-write" href="/activities/new"' in user_client.get("/customers").text


def test_home_says_the_name_and_what_has_passed(user_client, db, world):
    kim, c, o = world
    for i in range(7):
        db.add(Opportunity(name=f"사아공단 {i}", customer_id=c.id, owner_user_id=kim.id, stage="proposing", amount=10_000_000, expected_close=_day(-3 - i)))
    db.add(Activity(title="방문", raw_text="x", date=_day(-1), follow_ups=[FollowUp(position=0, task="수량 확인하기", owner="", due=_day(1))], created_by_id=kim.id))
    p = Proposal(customer_id=c.id, created_by_id=kim.id); db.add(p); db.commit()
    page = _main(user_client.get("/").text)
    rows = re.findall(r'<small class="fu-src">(.*?)</small>', page)
    assert any(re.fullmatch(r"사아공단 \d · 예상 수주일이 지났어요", r) for r in rows) and not any("만 원" in r or "1,000만" in r for r in rows)
    assert "볼 수 있는 기록" not in page and "챙겨야 할" not in page and "건 보기" not in page
    assert "모두 보기 · 담당 없음 1" in page
    fold = page[page.index('id="h-cont"'):]; fold = fold[:fold.index("</details>")]
    assert "만들던 것" in fold and " open" not in fold.split(">")[0] and f"/proposals/{p.id}" in fold
    every = _main(user_client.get("/?rows=all").text)
    assert "수량 확인하기" in every and "내 담당으로 받기" in every, "담당 받기는 모두 보기에 있다"


def test_home_does_not_repeat_a_proposal_already_suggested(user_client, db, world):
    kim, c, o = world
    p = Proposal(customer_id=c.id, opportunity_id=o.id, created_by_id=kim.id); db.add(p); db.commit()
    page = _main(user_client.get("/").text)
    assert f"/proposals/{p.id}" in page and 'id="h-cont"' not in page


def test_list_keeps_one_condition_button(user_client, db, world):
    page = _main(user_client.get("/opportunities").text)
    tools = page[page.index('class="tools'):page.index("<table")]
    assert re.search(r"<summary>급한 순 · 조건", tools)
    inside = tools[tools.index("<summary>"):]
    assert "여러 개 고르기" in inside and 'aria-label="정렬"' in inside and "여러 개 고르기" not in tools[:tools.index("<summary>")]
    assert "일 전 연락" not in page and "오늘 연락" not in page
    assert ">담당<" in page.split("<tbody>")[0].split("<table")[1] and ">담당<" not in _main(user_client.get("/opportunities?who=mine").text).split("<tbody>")[0].split("<table")[1]
    name = _main(user_client.get("/opportunities?sort=name").text)
    assert re.search(r"<summary>이름순 · 조건", name), "지금 순서를 버튼이 말한다"


def test_new_proposal_says_ai_is_off_once(user_client, app, db, world):
    page = _main(user_client.get("/proposals/new").text)
    assert "breadcrumb" not in page and page.count("AI가 켜지면") + page.count("AI가 꺼") <= 1


def test_win_page_order_and_amount_after_the_day(user_client, db, world):
    _, _, o = world
    page = _main(user_client.get(f"/opportunities/{o.id}/close?to=won").text)
    marks = ["왜 이겼나요?", 'name="won_approved_on"', "비워 두면 금액은 예상으로 남아요.", "data-with-day", 'name="joint_win"', 'name="make_project"', "바꾸면 바로 저장돼요. 계약서는 나중에 올려도 돼요."]
    at = [page.index(m) for m in marks]
    assert at == sorted(at) and "breadcrumb" not in page and 'name="note"' not in page
    js = user_client.get("/static/app.js").text
    assert 'querySelectorAll("[data-with-day]")' in js
    lost = _main(user_client.get(f"/opportunities/{o.id}/close?to=lost").text)
    assert 'name="note"' in lost
