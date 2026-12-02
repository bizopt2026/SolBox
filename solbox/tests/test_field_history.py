"""칸 이력 (2026-12-02): 솔루션 발굴 단계, 고객 니즈의 상태·묶인 영업기회. 남기기는 guards → app/history.py 한 곳."""
from sqlalchemy import select

from app import history, opportunities as opps
from app.models import Customer, CustomerNeed, CustomerNeedChange, Opportunity, Solution, SolutionChange, User


def _rows(db, model, col, oid):
    db.expire_all()
    return [(c.field, c.old_value, c.new_value) for c in db.scalars(select(model).where(getattr(model, col) == oid).order_by(model.id))]


def test_solution_stage_history_from_button_and_form(user_client, db):
    s = Solution(name="AI 공조"); db.add(s); db.commit()
    assert _rows(db, SolutionChange, "solution_id", s.id) == [("stage", "", "intake")]
    user_client.post(f"/solutions/{s.id}/stage", data={"stage": "tapping"})
    user_client.post(f"/solutions/{s.id}/stage", data={"stage": "tapping"})  # 같은 값은 남기지 않는다
    user_client.post(f"/solutions/{s.id}/stage", data={"stage": "hold"})
    assert _rows(db, SolutionChange, "solution_id", s.id)[1:] == [("stage", "intake", "tapping"), ("stage", "tapping", "hold")]
    kim = db.scalars(select(User).where(User.username == "kim")).one()
    assert db.scalars(select(SolutionChange).order_by(SolutionChange.id.desc())).first().changed_by_id == kim.id
    card = user_client.get(f"/solutions/{s.id}").text.split('id="h-hist"')[1].split("</section>")[0]
    assert "발굴 단계" in card and "사전 태핑" in card and "보류" in card and "kim" in card


def test_need_status_and_opportunity_history_including_release(user_client, db):
    c = Customer(name="한빛"); db.add(c); db.flush()
    n = CustomerNeed(customer_id=c.id, customer_name=c.name, content="전기요금 부담")
    o = Opportunity(name="한빛 절감", customer_id=c.id)
    db.add_all([n, o]); db.commit()
    assert _rows(db, CustomerNeedChange, "need_id", n.id) == [("status", "", "new")]
    assert opps.apply_needs(db, o, [n.id]) is None
    db.commit()
    assert _rows(db, CustomerNeedChange, "need_id", n.id)[1:] == [("status", "new", "reviewing"), ("opportunity_id", "", str(o.id))]
    page = user_client.get(f"/needs/{n.id}").text
    card = page.split('id="h-hist"')[1].split("</section>")[0]
    assert "영업기회" in card and "한빛 절감" in card and "검토 중" in card
    # 영업기회를 지우면 풀린 것도 남고, 지운 영업기회는 번호로 보인다
    oid = o.id
    opps.release_opportunity(db, db.get(Opportunity, oid))
    db.delete(db.get(Opportunity, oid)); db.commit()
    assert _rows(db, CustomerNeedChange, "need_id", n.id)[-1] == ("opportunity_id", str(oid), "")
    rows = history.change_rows(db, db.get(CustomerNeed, n.id))
    assert rows[0]["old"] == f"(지운 영업기회 {oid})" and rows[0]["new"] == ""


def test_history_goes_with_the_record(db):
    s = Solution(name="지울 것"); c = CustomerNeed(content="지울 니즈")
    db.add_all([s, c]); db.commit()
    db.delete(s); db.delete(c); db.commit()
    assert db.scalars(select(SolutionChange)).all() == [] and db.scalars(select(CustomerNeedChange)).all() == []
