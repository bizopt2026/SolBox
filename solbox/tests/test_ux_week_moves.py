"""5차 F21·F20: 영업기회 "이번 주" 움직임(홈·보드·목록 걸러 보기)과 도움말 묶음·단축키 안내."""
from datetime import date, datetime, timedelta

from sqlalchemy import select

from app import opportunities as opps
from app.models import Customer, Opportunity, OpportunityStageChange


def _world(db):
    c = Customer(name="한빛")
    db.add(c)
    db.commit()
    a = Opportunity(name="움직인A", customer_id=c.id, stage="discovery")
    b = Opportunity(name="조용한B", customer_id=c.id, stage="discovery")
    db.add_all([a, b])
    db.commit()
    a.stage = "proposing"
    db.commit()
    old = datetime.now() - timedelta(days=30)  # B 의 기록은 한 달 전으로 밀어 이번 주에서 빠지게
    for ch in db.scalars(select(OpportunityStageChange).where(OpportunityStageChange.opportunity_id == b.id)):
        ch.changed_at = old
    db.commit()
    return a, b


def test_week_moves_counts_in_and_out(db):
    a, b = _world(db)
    moves = opps.week_moves(db, date.today())
    assert moves["discovery"] == {"in": 1, "out": 1}  # A 가 만들어져 들어왔다가 나감 (B 는 한 달 전)
    assert moves["proposing"] == {"in": 1, "out": 0}
    assert opps.week_moved_ids(db, date.today()) == {a.id}


def test_list_moved_filter_and_board_badge(user_client, db):
    _world(db)
    page = user_client.get("/opportunities").text
    assert "이번 주 움직임 <b>1</b>" in page
    page = user_client.get("/opportunities?moved=week").text
    assert "움직인A" in page and "조용한B" not in page
    board = user_client.get("/opportunities?view=board").text
    assert 'title="최근 7일: 들어옴 1 · 나감 0"' in board and "wk-move" not in board


def test_help_groups_and_keys(user_client):
    page = user_client.get("/help").text
    for gid in ("g-record", "g-sales", "g-plan", "g-etc"):
        assert f'id="{gid}"' in page
    assert "<kbd>?</kbd>" in page


def test_undo_removes_the_round_trip_from_history(user_client, db):
    """6차 F5: 알림 옆 "되돌리기"는 또 하나의 변경이 아니라 취소 — 왕복 두 줄이 이력·이번 주 움직임에 남지 않는다."""
    from app.models import Solution, SolutionChange

    c = Customer(name="한빛")
    db.add(c)
    db.commit()
    o = Opportunity(name="건", customer_id=c.id, stage="discovery")
    s = Solution(name="솔", stage="intake")
    db.add_all([o, s])
    db.commit()
    user_client.post(f"/opportunities/{o.id}/stage", data={"stage": "negotiating"})
    user_client.post(f"/opportunities/{o.id}/stage", data={"stage": "discovery", "undo": "1"})
    db.expire_all()
    steps = [(r.from_stage, r.to_stage) for r in db.scalars(select(OpportunityStageChange).where(OpportunityStageChange.opportunity_id == o.id))]
    assert steps == [("", "discovery")]
    assert opps.week_moves(db, date.today()) == {"discovery": {"in": 1, "out": 0}}
    user_client.post(f"/solutions/{s.id}/stage", data={"stage": "survey"})
    user_client.post(f"/solutions/{s.id}/stage", data={"stage": "intake", "undo": "1"})
    db.expire_all()
    assert [(r.old_value, r.new_value) for r in db.scalars(select(SolutionChange).where(SolutionChange.solution_id == s.id, SolutionChange.field == "stage"))] == [("", "intake")]
    # 되돌리기가 아닌 같은 왕복은 그대로 남는다
    user_client.post(f"/solutions/{s.id}/stage", data={"stage": "survey"})
    user_client.post(f"/solutions/{s.id}/stage", data={"stage": "intake"})
    db.expire_all()
    assert len(db.scalars(select(SolutionChange).where(SolutionChange.solution_id == s.id, SolutionChange.field == "stage")).all()) == 3
