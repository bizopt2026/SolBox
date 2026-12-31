"""칸 이력 (2026-12-02): 솔루션 준비 단계, 고객 니즈의 상태·묶인 영업기회. 남기기는 guards → app/history.py 한 곳."""
import pytest
from sqlalchemy import select

from app import guards, history, opportunities as opps
from app.models import Customer, CustomerNeed, CustomerNeedChange, Opportunity, Solution, SolutionChange, SolutionField, User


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
    assert "준비 단계" in card and "고객 반응 확인" in card and "보류" in card and "kim" in card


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


# ---- 솔루션 분야 (2026-12-31): 끌어 놓기·미리보기·수정 화면 모두 ----

def _fields(db, *names):
    rows = [SolutionField(name=n, sort_order=90 + i, active=True) for i, n in enumerate(names)]
    db.add_all(rows)
    db.commit()
    return [f.id for f in rows]


def _field_rows(db, s):
    return [r[1:] for r in _rows(db, SolutionChange, "solution_id", s.id) if r[0] == "field_id"]


def _move(client, s, field_id, **more):
    r = client.post(f"/solutions/{s.id}/field", data={"field_id": field_id or "", "_rev": guards.rev_of(s), **more})
    assert r.status_code == 200, r.text
    return r.json()


def test_field_changes_are_kept_from_the_board_and_the_form(user_client, db):
    a, b = _fields(db, "가 분야", "나 <b>분야")
    s = Solution(name="센서", field_id=a); db.add(s); db.commit()
    assert _field_rows(db, s) == [], "처음 값은 바꾼 것이 아니다"
    _move(user_client, s, b)
    db.refresh(s)
    form = {"name": s.name, "stage": "tapping", "field_present": "1", "_rev": guards.rev_of(s)}
    assert user_client.post(f"/solutions/{s.id}", data={**form, "field_id": ""}, follow_redirects=False).status_code == 303
    db.refresh(s)
    user_client.post(f"/solutions/{s.id}", data={**form, "field_id": "", "_rev": guards.rev_of(s)})  # 그대로 저장하면 남기지 않는다
    db.refresh(s)
    _move(user_client, s, a)
    assert _field_rows(db, s) == [("가 분야", "나 <b>분야"), ("나 <b>분야", "분야 미지정"), ("분야 미지정", "가 분야")]
    card = user_client.get(f"/solutions/{s.id}").text.split('id="h-hist"')[1].split("</section>")[0]
    assert card.count("분야 <span") == 3 and "나 &lt;b&gt;분야" in card and "<b>분야</b>" not in card and "분야 미지정" in card and "kim" in card and "준비 단계" in card


def test_field_history_keeps_the_name_of_that_day(user_client, admin_client, db):
    a, b = _fields(db, "옛 이름", "지울 분야")
    s = Solution(name="센서", field_id=a); db.add(s); db.commit()
    _move(user_client, s, b)
    db.refresh(s)
    _move(user_client, s, None)
    admin_client.post(f"/admin/solution-fields/{a}", data={"name": "새 이름"})
    admin_client.post(f"/admin/solution-fields/{b}/delete")
    db.expire_all()
    assert db.get(SolutionField, a).name == "새 이름" and db.get(SolutionField, b) is None
    assert _field_rows(db, s) == [("옛 이름", "지울 분야"), ("지울 분야", "분야 미지정")], "이름을 고치거나 지워도 솔루션마다 줄이 늘지 않는다"
    card = user_client.get(f"/solutions/{s.id}").text.split('id="h-hist"')[1].split("</section>")[0]
    assert "옛 이름" in card and "지울 분야" in card and "새 이름" not in card


def test_undo_drops_only_the_round_trip(user_client, admin_client, db):
    a, b = _fields(db, "가 분야", "나 분야")
    for start in (a, None):  # 분야 미지정에서 옮긴 것도 같다
        s = Solution(name="센서", field_id=start); db.add(s); db.commit()
        out = _move(user_client, s, b)
        assert "stamp" not in out
        db.refresh(s)
        _move(user_client, s, start, undo="1", seen=str(b))
        db.refresh(s)
        assert _field_rows(db, s) == [] and s.field_id == start
    s = Solution(name="카메라", field_id=a); db.add(s); db.commit()
    _move(user_client, s, b)
    db.refresh(s)
    _move(admin_client, s, a, undo="1", seen=str(b))
    assert _field_rows(db, s) == [("가 분야", "나 분야"), ("나 분야", "가 분야")], "남이 되돌린 것은 취소가 아니라 또 하나의 변경"


# ---- 되돌리기 뒤 옛 화면의 저장 막기 (2026-12-31) ----

def _undo_case(user_client, db, kind):
    """(기록, 수정 주소, 수정 폼, 옮기고 되돌리는 함수)"""
    if kind == "opportunity":
        c = Customer(name="한빛"); db.add(c); db.flush()
        o = Opportunity(name="한빛 절감", customer_id=c.id); db.add(o); db.commit()

        def go():
            for data in ({"stage": "proposing"}, {"stage": "discovery", "undo": "1", "was": "1.0~"}):  # 옛 화면이 보낸 `was` 는 쓰지 않는다
                assert user_client.post(f"/opportunities/{o.id}/stage", data=data, follow_redirects=False).status_code == 303
        return o, f"/opportunities/{o.id}", {"name": "옛 화면", "customer_id": str(c.id), "stage": "discovery"}, go
    a, b = _fields(db, "가 분야", "나 분야")
    s = Solution(name="센서", field_id=a); db.add(s); db.commit()

    def go():
        if kind == "field":
            _move(user_client, s, b)
            db.refresh(s)
            _move(user_client, s, a, undo="1", seen=str(b), was="1.0~")
            return
        for data in ({"stage": "tapping"}, {"stage": "intake", "undo": "1", "was": "1.0~"}):
            assert user_client.post(f"/solutions/{s.id}/stage", data=data, follow_redirects=False).status_code == 303
    return s, f"/solutions/{s.id}", {"name": "옛 화면", "stage": "intake"}, go


@pytest.mark.parametrize("kind", ["stage", "field", "opportunity"])
def test_old_screens_cannot_save_after_an_undo(user_client, db, kind):
    obj, url, form, go = _undo_case(user_client, db, kind)
    name, rev, at = obj.name, guards.rev_of(obj), obj.updated_at
    go()
    db.refresh(obj)
    kim = db.scalars(select(User).where(User.username == "kim")).one()
    assert obj.updated_at > at and obj.updated_by_id == kim.id and guards.rev_of(obj) != rev
    assert user_client.post(url, data={**form, "_rev": rev}, follow_redirects=False).status_code == 409
    db.refresh(obj)
    assert obj.name == name
    assert user_client.post(url, data={**form, "_rev": guards.rev_of(obj)}, follow_redirects=False).status_code == 303, "지금 화면은 저장된다"


def test_stage_undo_does_not_touch_field_rows(user_client, db):
    a, b = _fields(db, "가 분야", "나 분야")
    s = Solution(name="센서", field_id=a); db.add(s); db.commit()
    user_client.post(f"/solutions/{s.id}/stage", data={"stage": "tapping"})
    db.refresh(s)
    _move(user_client, s, b)
    user_client.post(f"/solutions/{s.id}/stage", data={"stage": "intake", "undo": "1"})
    assert _field_rows(db, s) == [("가 분야", "나 분야")] and [r for r in _rows(db, SolutionChange, "solution_id", s.id) if r[0] == "stage"] == [("stage", "", "intake")]


def test_ai_and_unloaded_changes_keep_the_old_name(db):
    a, b = _fields(db, "가 분야", "나 분야")
    s = Solution(name="센서", field_id=a); db.add(s); db.commit()
    db.expire_all()
    db.info["change_source"] = "ai"
    db.get(Solution, s.id).field_id = b  # 읽지 않은 채 값만 바꿔도
    db.commit()
    db.info.pop("change_source")
    row = db.scalars(select(SolutionChange).where(SolutionChange.field == "field_id")).one()
    assert (row.old_value, row.new_value, row.source) == ("가 분야", "나 분야", "ai")
