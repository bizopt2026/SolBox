"""수주한 솔루션 (2027-01-01, app/won_solutions.py): 자료 칸과 이력."""
import json
from pathlib import Path

from sqlalchemy import select

from app import won_solutions as won
from app.db import Base
from app.models import Customer, LinkChange, Opportunity, OpportunityFieldChange, OpportunityWonSolutionChange, Solution

OLD = json.loads((Path(__file__).parent / "fixtures" / "release_85.json").read_text(encoding="utf-8"))


def _data(db, state=None):
    c = Customer(name="한빛")
    a, b = Solution(name="가 솔루션"), Solution(name="나 솔루션")
    o = Opportunity(name="한빛 건", customer=c, stage="won", solutions=[a, b])
    db.add_all([a, b, o])
    db.commit()
    return o, a, b


def test_nothing_recorded_is_not_an_empty_answer(db):
    o, a, _ = _data(db)
    assert won.recorded(db, {o.id: "won"}) == {}
    o.won_solutions_state = "picked"
    db.commit()
    assert won.recorded(db, {o.id: "won"}) == {o.id: ("picked", set())}
    o.won_solutions = [a]
    db.commit()
    assert won.recorded(db, {o.id: "won"}) == {o.id: ("picked", {a.id})}


def test_each_save_leaves_one_line_of_its_own(db):
    o, a, b = _data(db)
    for state, rows in (("kept", [a, b]), ("picked", [b]), ("picked", [a]), ("picked", [a])):  # 마지막은 그대로 저장
        won.save(db, o, state, rows)
        db.commit()
    rows = [(won.parse(r.old_value), won.parse(r.new_value)) for r in db.scalars(select(OpportunityWonSolutionChange).order_by(OpportunityWonSolutionChange.id))]
    assert rows == [((None, set()), ("kept", {a.id, b.id})), (("kept", {a.id, b.id}), ("picked", {b.id})), (("picked", {b.id}), ("picked", {a.id}))]
    assert not db.scalars(select(OpportunityFieldChange).where(OpportunityFieldChange.field.like("won_solution%"))).all()  # 옛 판이 모르는 칸 이름을 옛 표에 남기지 않는다
    assert not db.scalars(select(LinkChange).where(LinkChange.relation == "R64")).all()


def test_a_deleted_solution_leaves_no_number_behind(db):
    o, a, b = _data(db)
    won.save(db, o, "picked", [a, b])
    db.commit()
    gone = a.id
    db.delete(a)
    db.commit()
    db.expire_all()
    assert won.recorded(db, {o.id: "won"}) == {o.id: ("picked", {b.id})}
    assert not db.execute(select(Base.metadata.tables["opportunity_won_solutions"]).where(Base.metadata.tables["opportunity_won_solutions"].c.solution_id == gone)).all()


def test_the_old_tables_are_untouched():
    assert "opportunity_won_solutions" not in OLD["tables"] and "opportunity_won_solution_changes" not in OLD["tables"]
