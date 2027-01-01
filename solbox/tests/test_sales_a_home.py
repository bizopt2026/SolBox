"""영업 A 단계: 챙겨야 할 영업기회(2027-01-01 부터 홈의 할 일과 "모두 보기" 안)와 영업기회 카드의 금액 합계."""
import re
from datetime import date, timedelta

from sqlalchemy import event, select

from app import today_work
from app.models import Customer, Opportunity, Team, User
from tests.conftest import make_user

TODAY = date.today()


def _world(db, n_mine=2):
    me = db.scalar(select(User).where(User.username == "kim"))
    t = Team(name="영업1팀")
    db.add(t)
    db.commit()
    mate = make_user(db, "park", name="박하늘")
    other = make_user(db, "lee", name="이현장")
    me.team_id = mate.team_id = t.id
    c = Customer(name="한빛물류")
    db.add(c)
    db.commit()
    for i in range(n_mine):
        db.add(Opportunity(name=f"내 멈춘 건 {i}", customer_id=c.id, owner_user_id=me.id, stage="proposing", next_step="", amount=100_000_000))
    db.add(Opportunity(name="팀 멈춘 건", customer_id=c.id, owner_user_id=mate.id, stage="negotiating", next_step="", amount=50_000_000))
    db.add(Opportunity(name="남의 멈춘 건", customer_id=c.id, owner_user_id=other.id, stage="discovery", next_step=""))
    db.add(Opportunity(name="괜찮은 건", customer_id=c.id, owner_user_id=me.id, stage="discovery", next_step="견적", next_step_due=TODAY + timedelta(days=3), amount=230_000_000))
    db.add(Opportunity(name="수주 건", customer_id=c.id, owner_user_id=me.id, stage="won", next_step="", amount=1_000_000_000))
    db.commit()
    return me


def _card(page, hid="h-fu"):
    return re.search(rf'<section class="hsec" aria-labelledby="{hid}">.*?</section>', page, re.S).group(0)


def test_card_shows_everything_with_mine_first_and_tab_counts(user_client, db):
    _world(db)
    page = user_client.get("/?opp=all").text
    card = _card(page)
    assert all(x in card for x in ("내 멈춘 건 0", "내 멈춘 건 1", "팀 멈춘 건", "남의 멈춘 건")) and "수주 건" not in card
    assert max(card.index("내 멈춘 건 0"), card.index("내 멈춘 건 1")) < min(card.index("팀 멈춘 건"), card.index("남의 멈춘 건"))  # 내 것이 먼저
    # 건수는 14일 안의 다음 할 일(괜찮은 건, 3일 뒤)은 세지 않는다: 제목의 "오늘 할 일 n건"과 같은 수
    assert re.search(r"내 할 일<b>2</b>", card) and re.search(r"우리 팀<b>3</b>", card) and re.search(r"전체<b>4</b>", card)
    assert "고객에게 보일 제안을 만들어요." in card and "1억" in card  # 상세의 띠와 같은 말
    assert "괜찮은 건" not in card and "괜찮은 건" in _card(page, "h-soon")  # 앞으로의 일은 "곧 할 일"에


def test_card_mine_team_and_all_views(user_client, db):
    _world(db)
    mine = _card(user_client.get("/?rows=all").text)
    assert "내 멈춘 건 0" in mine and "팀 멈춘 건" not in mine and "남의 멈춘 건" not in mine
    team = _card(user_client.get("/?opp=team").text)
    assert "팀 멈춘 건" in team and "남의 멈춘 건" not in team
    every = _card(user_client.get("/?opp=all").text)
    assert "남의 멈춘 건" in every


def test_card_empty_mine_message(user_client, db):
    _world(db, n_mine=0)
    ok = db.scalar(select(Opportunity).where(Opportunity.name == "괜찮은 건"))
    ok.next_step_due = TODAY + timedelta(days=60)
    db.commit()
    card = _card(user_client.get("/?rows=all").text)
    assert "담당에 내 이름을 적으면 여기에 모여요." in card and "data-opp=" not in card


def test_card_shows_at_most_five_and_links_to_list(user_client, db):
    _world(db, n_mine=12)
    page = user_client.get("/").text
    card = _card(page)
    assert card.count("data-opp=") == today_work.NEXT_SHOWN == 5 and '<a href="/?rows=all">모두 보기</a>' in card and page.count("내 멈춘 건 ") >= 6  # 맨 위 하나와 다섯 줄
    every = user_client.get("/?rows=all").text
    assert _card(every).count("data-opp=") == 12 and 'href="/opportunities?stale=1&amp;who=mine"' in every


def test_opportunity_card_shows_open_amount_sum(user_client, db):
    _world(db)
    page = user_client.get("/").text
    sec = re.search(r'aria-labelledby="h-opp">.*?</section>', page, re.S).group(0)
    # 진행 중: 1억 + 1억 + 0.5억 + (금액 없음) + 2.3억 = 4.8억, 금액 없는 진행 중 1건
    assert "합계 <b" in sec and "4억 8천만 원" in sec and "금액 미입력 1건" in sec
    assert "10억" in sec  # 수주 막대 옆 금액


def _count(app, fn):
    n = []
    hook = lambda *a, **k: n.append(1)  # noqa: E731
    event.listen(app.state.engine, "before_cursor_execute", hook)
    try:
        fn()
    finally:
        event.remove(app.state.engine, "before_cursor_execute", hook)
    return len(n)


def test_query_count_does_not_grow_with_opportunities(app, user_client, db):
    _world(db, n_mine=2)
    user_client.get("/")
    small = _count(app, lambda: user_client.get("/"))
    c = db.scalar(select(Customer))
    me = db.scalar(select(User).where(User.username == "kim"))
    for i in range(25):
        db.add(Opportunity(name=f"더 {i}", customer_id=c.id, owner_user_id=me.id, stage="proposing", next_step=""))
    db.commit()
    large = _count(app, lambda: user_client.get("/"))
    assert large == small, (small, large)


def test_today_build_counts(db):
    make_user(db, "kim", name="김영업")
    me = _world(db)
    got = today_work.build(db, me, TODAY, "all")
    assert got["counts"] == {"mine": 2, "team": 3, "all": 4} and got["view"] == "all" and len(got["today"]) == 4 and len(got["soon"]) == 1
    assert got["stale_n"] == 4 and got["today_n"] == 4 and got["soon_n"] == 1
