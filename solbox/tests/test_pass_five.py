"""통과 고침 (2027-01-01): 검색 결과라는 말, 프로젝트의 같은 제안, 고객 반응을 적는 자리, 솔루션이 없을 때의 처음 안내, 도움말의 버튼 이름. 이름은 모두 지어낸 것이다."""
import re
from datetime import date

import pytest

from app import ontology
from app.models import Activity, Customer, DeptOpportunity, Opportunity, Project, Proposal, Solution, User
from tests.test_home_lists_flow import _add, _blue, _cust, _kim, _now, _part, _today


def _head(page):
    return re.search(r'<header class="page-header.*?</header>', page, re.S).group(0)


@pytest.mark.parametrize("url", ["/activities?kind=meeting", "/solutions?stage=boxed", "/solutions?stage=boxed&view=table", "/proposals?status=new", "/opportunities?stage=discovery", "/needs?status=new", "/strategies?status=draft",
                                 "/bm-lab?stage=idea", "/reports?unit=weekly", "/intake?status=ready", "/ai/threads?tab=mine", "/initiatives?open=0", "/dept-opportunities/list?bucket=all", "/dept-opportunities/list?bucket=won", "/dept-opportunities/list", "/activities?origin=manual", "/opportunities?stale=none", "/dept-opportunities/list?amt=big"])
def test_picking_a_kind_or_condition_is_not_a_search(user_client, db, url):
    """종류·상태·단계나 조건을 고른 것은 찾은 것이 아니다: 건수만 말한다."""
    c = _cust(db)
    _add(db, Activity(raw_text="x", title="회의", kind="meeting"), Solution(name="가", stage="boxed"), Opportunity(name="나", customer_id=c.id, stage="discovery"), Proposal(title="다", customer_id=c.id, status="new"),
         DeptOpportunity(code="A1", name="라", status_raw="영업기회", amount=5_000_000_000, status_bucket="open", active=True))
    assert "검색 결과" not in _head(user_client.get(url).text)


@pytest.mark.parametrize("url", ["/activities?q=회의", "/activities?kind=meeting&q=회의", "/solutions?q=가", "/proposals?q=다", "/opportunities?q=나", "/dept-opportunities/list?q=라",
                                 "/customers?q=가", "/needs?q=가", "/strategies?q=가", "/bm-lab?q=가", "/bms?q=가", "/ai/threads?q=가", "/initiatives?q=가", "/partners?q=가", "/contracts?q=가", "/projects?q=가", "/solutions?view=table&q=가"])
def test_words_are_a_search(user_client, db, url):
    c = _cust(db)
    _add(db, Activity(raw_text="x", title="회의", kind="meeting"), Solution(name="가", stage="boxed"), Opportunity(name="나", customer_id=c.id, stage="discovery"), Proposal(title="다", customer_id=c.id, status="new"),
         DeptOpportunity(code="A1", name="라", status_raw="영업기회", amount=5_000_000_000, status_bucket="open", active=True))
    assert re.search(r"검색 결과 \d+건", _head(user_client.get(url).text)), url


def test_project_from_a_win_shows_each_proposal_once(user_client, db):
    """수주로 생긴 프로젝트: 프로젝트와 영업기회에 함께 이어진 제안은 한 번. 영업기회에만 이어진 제안은 따로 보인다."""
    c = _cust(db)
    p = _add(db, Project(name="가 사업", customer_id=c.id))
    o = _add(db, Opportunity(name="가 건", customer_id=c.id, stage="won", project_id=p.id))
    both = _add(db, Proposal(title="함께 이은 제안", customer_id=c.id, opportunity_id=o.id, project_id=p.id, status="new"))
    linked = lambda: re.search(r'<section class="card linked".*?</section>', user_client.get(f"/projects/{p.id}").text, re.S).group(0)  # noqa: E731
    assert linked().count(f'href="/proposals/{both.id}"') == 1 and "rel-D15" not in linked()
    other = _add(db, Proposal(title="영업기회만 이은 제안", customer_id=c.id, opportunity_id=o.id, status="new"))
    assert linked().count(f'href="/proposals/{both.id}"') == 1 and linked().count(f'href="/proposals/{other.id}"') == 1


def test_first_guide_offers_a_solution_when_there_is_none(user_client, db, monkeypatch):
    """제안할 솔루션이 없으면 둘째 단계가 "솔루션 만들기"다 (보류한 것뿐이어도). 하나 생기면 "제안 만들기"로 돌아온다."""
    _today(monkeypatch)
    assert "<b>제안 만들기</b>" in _part(user_client.get("/").text, "h-guide")  # 막 설치한 서버: 올린 자료에서 솔루션이 나온다
    _add(db, Activity(raw_text="x", title="회의", created_by_id=_kim(db).id), Solution(name="멈춘 것", stage="hold"))
    page = user_client.get("/").text
    assert _blue(page) == ["솔루션 만들기"] and "다음은 솔루션 만들기예요" in _now(page) and '<a href="/solutions/new"><b>솔루션 만들기</b></a>' in _part(page, "h-guide") and "제안 만들기" not in _part(page, "h-guide")
    _add(db, Solution(name="가 솔루션"))
    page = user_client.get("/").text
    assert _blue(page) == ["제안 만들기"] and "솔루션 만들기" not in _part(page, "h-guide")


def test_help_uses_the_names_on_the_buttons(user_client, db):
    page = user_client.get("/help").text
    assert "카드 보기" not in page and "표 보기" not in page and "3개월 안 마감" in page
    _add(db, Solution(name="가 솔루션"))
    for view, label in (("board", "표로 보기"), ("table", "카드로 보기")):
        assert f">{label}</a>" in user_client.get(f"/solutions?view={view}").text and label in page
