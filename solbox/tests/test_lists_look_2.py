"""고객·제안·계약·프로젝트·파트너·니즈 목록의 새 모양 (모양 규칙 7-2, 2027-01-01). 이름은 모두 지어낸 것이다."""
import re
from datetime import date, timedelta

import pytest

from app import contracts as ct
from app.models import Activity, Contract, Customer, CustomerNeed, Opportunity, Partner, Project, Proposal
from tests.conftest import make_user
from tests.test_list_look import CSS
from tests.test_team_visibility import _login, _team

TODAY = date.today()
LISTS = ("/customers", "/proposals", "/contracts", "/projects", "/partners", "/needs")


@pytest.fixture
def six(app, db):
    team, other = _team(db, "가팀"), _team(db, "나팀")
    kim, park = make_user(db, "kim", name="김하나"), make_user(db, "park", name="박세찬")
    kim.team_id, park.team_id = team.id, other.id
    c = Customer(name="가나시", industry="공공", contact="031-000-0110\n둘째 줄")
    db.add_all([c, Partner(name="나사전기", contact="02-000-0001", description="태양광 모듈")])
    db.flush()
    db.add_all([
        Opportunity(name="공영주차장", customer_id=c.id, stage="proposing", amount=250_000_000, owner_user_id=kim.id, created_by_id=kim.id),
        Proposal(title="주차장 제안", customer_id=c.id, status="refining", team_id=team.id, created_by_id=kim.id), Project(name="주차장 구축", customer_id=c.id, team_id=team.id, created_by_id=kim.id),
        Contract(name="임대 계약", customer_id=c.id, status="waiting", waiting_since=TODAY - timedelta(days=9), amount=250_000_000, team_id=team.id, created_by_id=kim.id),
        Contract(name="끝나 가는 계약", customer_id=c.id, status="valid", end_on=TODAY + timedelta(days=25), team_id=team.id, created_by_id=kim.id),
        CustomerNeed(content="그늘이 필요해요", customer_id=c.id, status="new"), Activity(title="만남", raw_text="x", date=TODAY - timedelta(days=2), customers=[c], team_id=team.id, created_by_id=kim.id)])
    db.commit()
    return {"kim": _login(app, "kim"), "park": park, "customer": c, "db": db}


@pytest.mark.parametrize("url", LISTS)
def test_rows_are_lines_with_words_and_one_blue_button(six, url):
    page = six["kim"].get(url).text
    main = page[page.index("<main"):page.index("</main>")]
    table = main.split('class="list-table line-table')[1].split("</table>")[0]
    assert 'class="badge' not in table and table.count('class="lt-top"') == table.count('class="lt-low"') == table.count("<tr>") - 1
    assert main.count("button primary") == 1 and ">+ " not in main
    assert '<div class="tools tools-plain">' in main and "조건</summary>" in main and "도움말" not in main


def _table(page):
    return page.split("<tbody>")[1].split("</tbody>")[0]


def test_customer_row_says_open_deals_and_last_contact(six, db):
    page = six["kim"].get("/customers").text
    row = _table(page)
    assert "공공 · 031-000-0110" in row and "둘째 줄" not in row and "2일 전" in row and "<small>2억 5천만 원</small>" in row
    assert "연락 없음 <b>" not in page  # 오래 연락이 없는 고객이 없으면 칩도 없다
    db.add(Customer(name="새고객"))
    db.commit()
    page = six["kim"].get("/customers").text
    assert re.search(r"연락 없음 <b>1</b>", page) and "연락 기록 없음" in _table(page)
    assert _table(six["kim"].get("/customers?quiet=1").text).count('class="lt-top"') == 1


def test_counts_sum_to_the_whole(six):
    for url in ("/proposals", "/contracts"):
        cells = [int(n) for n in re.findall(r'<b>(\d+)건</b>', six["kim"].get(url).text.split('class="count-pick')[1].split("</nav>")[0])]
        assert cells[0] == sum(cells[1:]) and 0 not in cells


def test_contract_state_says_how_long(six, db):
    row = _table(six["kim"].get("/contracts").text)
    assert '<small class="warn-text">9일째 기다림</small>' in row and '<small class="warn-text">25일 뒤 끝남</small>' in row
    assert "확인 필요" in row  # 종료일이 빈 계약
    c = Contract(name="n", status="waiting", waiting_since=TODAY - timedelta(days=3))
    assert ct.status_note(c, TODAY) == ("3일째 기다림", False, False)
    c = Contract(name="n", status="signed", end_on=TODAY + timedelta(days=60))
    assert ct.status_note(c, TODAY) == ("", False, False)
    assert ct.status_note(Contract(name="n", status="valid", end_on=TODAY), TODAY).text == "오늘 끝남"


def test_need_row_starts_an_opportunity(six, db):
    c, url = six["customer"], "/needs"
    n = db.query(CustomerNeed).one()
    link = f'href="/opportunities/new?customer_id={c.id}&amp;need_id={n.id}"'
    assert link in _table(six["kim"].get(url).text)
    for status in ("hold", "resolved"):
        n.status = status
        db.commit()
        assert link not in _table(six["kim"].get(url).text)  # 보류하거나 해결한 니즈에는 권하지 않는다
    o = Opportunity(name="나팀 건", customer_id=c.id, created_by_id=six["park"].id, owner_user_id=six["park"].id)
    db.add(o)
    db.flush()
    n.status, n.opportunity_id = "reviewing", o.id
    db.commit()
    row = _table(six["kim"].get(url).text)
    assert "나팀 건" not in row and "/opportunities/" not in row  # 볼 수 없는 건에 묶였으면 이름도 버튼도 없다


def test_phone_keeps_the_sort_and_wraps_the_chips():
    assert ".tools:not(.tools-plain) > .tool-more.only-sort { display: none; }" in CSS
    assert ".tool-chips > nav { display: flex; flex-wrap: wrap;" in CSS
