"""영업 C 단계: 영업기회 분석 화면."""
import re
from datetime import date, datetime, timedelta

from sqlalchemy import event, select

from app.models import Customer, Opportunity, OpportunityFieldChange, OpportunityStageChange, Team, User


def _world(db, n=3):
    me = db.scalar(select(User).where(User.username == "kim"))
    t = Team(name="영업1팀")
    db.add(t)
    db.commit()
    me.team_id = t.id
    c = Customer(name="한빛")
    db.add(c)
    db.commit()
    now = datetime.now()
    for i in range(n):
        o = Opportunity(name=f"건{i}", customer_id=c.id, stage="discovery", owner_user_id=me.id, amount=100_000_000)
        db.add(o)
        db.commit()
        o.stage = "proposing"
        db.commit()
        if i == 0:
            o.stage, o.close_reason = "won", "trust"
            db.commit()
        if i == 1:
            o.stage, o.close_reason = "lost", "competitor"
            db.commit()
    return t


def test_page_sections(user_client, db):
    _world(db)
    from sqlalchemy import select as _select

    from app.models import User as _User

    db.scalar(_select(_User).where(_User.username == "kim")).view_all_teams = True  # "전체"·팀별 비교는 모든 팀을 보는 사람만 (팀 보기 범위 2026-12-11)
    db.commit()
    page = user_client.get("/opportunities/analysis").text
    assert "영업기회 분석" in page and "최근 90일" in page and "이번 분기" in page and "영업1팀" in page
    for label in ("수주", "실패", "수주율", "평균 수주 기간", "먼저 볼 건", "수주 예정 달", "어디서 오래 걸리나", "달마다 수주 금액", "왜 이기고 졌나", "팀별 비교", "숫자를 세는 법"):
        assert label in page, label
    assert "<svg" in page and "관계·신뢰" in page and "경쟁사 선택" in page
    assert "50%" in page  # 수주 1 · 실패 1
    assert '<nav class="crumbs"' in page or "영업기회" in page


def test_team_filter_hides_compare_table(user_client, db):
    t = _world(db)
    page = user_client.get(f"/opportunities/analysis?team={t.id}").text
    assert "팀별 비교" not in page and 'aria-current="page">영업1팀' in page


def test_the_title_names_the_chosen_team_not_mine(user_client, admin_client, db):
    """제목 밑의 팀 이름은 고른 팀이다. 틀(base.html)이 정하는 "내 팀" 이름이 덮어쓰지 않는다 (2027-01-01)."""
    chosen = _world(db)
    mine = Team(name="관리자의 팀")
    db.add(mine)
    db.flush()
    db.scalar(select(User).where(User.role == "admin")).team_id = mine.id
    db.commit()

    def sub(query):
        return re.search(r'class="ph-sub"[^>]*>\s*(.*?) · ', admin_client.get("/opportunities/analysis" + query).text, re.S).group(1).strip()

    assert sub(f"?team={chosen.id}") == "영업1팀" and sub(f"?team={mine.id}") == "관리자의 팀"
    assert sub("?team=none") == "팀 없음" and sub("?team=all") == "전체"


def test_bad_params_fall_back(user_client, db):
    _world(db)
    assert user_client.get("/opportunities/analysis?period=zzz&team=abc").status_code == 200


def test_excluded_notice(user_client, db):
    c = Customer(name="옛")
    db.add(c)
    db.commit()
    o = Opportunity(name="옛 건", customer_id=c.id, stage="discovery")
    db.add(o)
    db.commit()
    db.query(OpportunityStageChange).filter_by(opportunity_id=o.id).delete()
    db.add(OpportunityStageChange(opportunity_id=o.id, from_stage="discovery", to_stage="proposing", changed_at=datetime.now() - timedelta(days=1)))
    o.stage = "proposing"
    db.commit()
    page = user_client.get("/opportunities/analysis").text
    assert "1건은 머문 날에서 뺐어요" in page


def _count(app, fn):
    n = []
    hook = lambda *a, **k: n.append(1)  # noqa: E731
    event.listen(app.state.engine, "before_cursor_execute", hook)
    try:
        fn()
    finally:
        event.remove(app.state.engine, "before_cursor_execute", hook)
    return len(n)


def test_query_count_is_flat(app, user_client, db):
    _world(db, 3)
    user_client.get("/opportunities/analysis")
    small = _count(app, lambda: user_client.get("/opportunities/analysis"))
    _world_more = Customer(name="더")
    db.add(_world_more)
    db.commit()
    me = db.scalar(select(User).where(User.username == "kim"))
    for i in range(20):
        o = Opportunity(name=f"더{i}", customer_id=_world_more.id, stage="discovery", owner_user_id=me.id)
        db.add(o)
        db.commit()
    assert _count(app, lambda: user_client.get("/opportunities/analysis")) == small


def test_one_team_viewer_sees_own_team_without_compare_table(user_client, db):
    t = _world(db)
    page = user_client.get("/opportunities/analysis").text  # 다른 팀 기록을 못 보는 사람: 기본이 내 팀, "전체"·팀별 비교 없음
    assert "팀별 비교" not in page and 'aria-current="page">영업1팀' in page and ">전체<" not in page
