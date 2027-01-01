"""영업 A 단계: 고객 목록·상세의 마지막 접촉과 진행 중 영업기회."""
import re
from datetime import date, timedelta

from app.models import Activity, Customer, Opportunity

TODAY = date.today()


def _customer(db, name, days_ago=None):
    c = Customer(name=name)
    db.add(c)
    db.commit()
    if days_ago is not None:
        a = Activity(kind="meeting", date=TODAY - timedelta(days=days_ago), title=f"{name} 회의", raw_text="r")
        a.customers = [c]
        db.add(a)
        db.commit()
    return c


def _row(page, name):
    return re.search(rf"<tr>(?:(?!</tr>).)*>{name}</a>.*?</tr>", page, re.S).group(0)


def test_last_contact_column_with_days_and_warning(user_client, db):
    _customer(db, "최근고객", 24)
    _customer(db, "경계고객", 90)
    _customer(db, "오랜고객", 91)
    _customer(db, "기록없음")
    page = user_client.get("/customers").text
    assert "마지막 연락" in page.split("<thead>")[1].split("</thead>")[0]
    assert "24일 전" in _row(page, "최근고객") and "warn-text" not in _row(page, "최근고객")
    assert "warn-text" not in _row(page, "경계고객")
    assert "91일째 연락 없음" in _row(page, "오랜고객") and "warn-text" in _row(page, "오랜고객")
    assert "기록 없음" in _row(page, "기록없음")


def test_quiet_chip_keeps_old_and_never_contacted(user_client, db):
    _customer(db, "최근고객", 24)
    _customer(db, "오랜고객", 120)
    _customer(db, "기록없음")
    page = user_client.get("/customers?quiet=1").text
    assert "오랜고객" in page and "기록없음" in page and "최근고객" not in page
    assert "90일 넘게 연락 없음" in user_client.get("/customers").text


def test_quiet_sort_oldest_first_and_none_first(user_client, db):
    _customer(db, "최근고객", 3)
    _customer(db, "오랜고객", 120)
    _customer(db, "기록없음")
    page = user_client.get("/customers?sort=quiet").text
    assert page.index(">기록없음</a>") < page.index(">오랜고객</a>") < page.index(">최근고객</a>")


def test_open_opportunity_column_and_detail_line(user_client, db):
    c = _customer(db, "한빛물류", 24)
    db.add_all([Opportunity(name="a", customer_id=c.id, stage="proposing", amount=300_000_000),
                Opportunity(name="b", customer_id=c.id, stage="discovery", amount=100_000_000),
                Opportunity(name="c", customer_id=c.id, stage="won", amount=900_000_000)])
    db.commit()
    page = user_client.get("/customers").text
    assert "2건 · 4억" in _row(page, "한빛물류")
    detail = user_client.get(f"/customers/{c.id}").text
    assert "진행 중 2건 · 4억 원" in detail and "24일 전" in detail.split("마지막 접촉</dt>")[1].split("</dd>")[0]


def test_detail_line_is_quiet_without_contact_or_open_opportunities(user_client, db):
    c = _customer(db, "새고객")
    assert "마지막 접촉" not in user_client.get(f"/customers/{c.id}").text


def test_proposed_solutions_column(user_client, db):
    from app.models import Proposal, Solution

    c = _customer(db, "가나시청")
    other = _customer(db, "마바시청")
    s1, s2, s3, s4 = (Solution(name=n) for n in ("스마트 가로등", "AI CCTV", "드론 순찰", "침수 센서"))
    db.add_all([s1, s2, s3, s4])
    db.commit()
    p1 = Proposal(customer_id=c.id, title="첫 제안")
    p1.solutions = [s1, s2]
    p2 = Proposal(customer_id=c.id, title="방향 고르기 전")  # 솔루션이 비면 제안 건 이름
    g = Proposal(target_kind="group", group_name="전국 지자체", title="묶음 제안")
    g.solutions = [s3, s4, s1]
    g.group_customers = [c]
    db.add_all([p1, p2, g])
    db.commit()
    page = user_client.get("/customers").text
    assert "제안한 솔루션" in page.split("<thead>")[1].split("</thead>")[0]
    row = _row(page, "가나시청")
    for word in ("스마트 가로등", "AI CCTV", "드론 순찰", "침수 센서", "방향 고르기 전"):
        assert word in row
    assert "외 2개" in row
    assert row.count("스마트 가로등") == 1  # 겹친 솔루션은 한 번만. 휴대폰의 두 줄에는 영업기회와 업종만 (2027-01-01)
    assert "제안:" not in _row(page, "마바시청")
