"""저장하는 순간 다른 사람이 그 기록을 지웠을 때 (2027-01-01): 어느 버튼이든 오류 화면이 아니라 "지운 기록이에요"라고 말한다. 이름은 모두 지어낸 것이다."""
import sqlite3
from contextlib import closing, contextmanager
from datetime import date

import pytest
from sqlalchemy import event

from app import guards
from app.models import Activity, FollowUp, Opportunity, Solution
from tests.test_next_step_screens import _opp, world  # noqa: F401  (고정 장치)


@contextmanager
def _dropped(app, sql, *args, when="before_write"):
    """첫 쓰기 바로 앞(`before_write`)이나 저장한 바로 뒤(`after_commit`)에 다른 연결로 그 줄을 지운다 (한 번만)."""
    path, done = str(app.state.settings.db_path), []

    def drop(*call):
        if done or (when == "before_write" and not call[2].lstrip().upper().startswith(("UPDATE", "INSERT", "DELETE", "BEGIN IMMEDIATE"))):
            return
        done.append(1)
        with closing(sqlite3.connect(path)) as raw:
            raw.execute("PRAGMA foreign_keys=ON")
            raw.execute(sql, args)
            raw.commit()

    factory = app.state.session_factory
    where = (factory.kw["bind"], "before_cursor_execute") if when == "before_write" else (factory, when)
    event.listen(*where, drop)
    try:
        yield
    finally:
        event.remove(*where, drop)
    assert done


def _todo(db, w, n=2):
    a = Activity(title="가상 회의", raw_text="x", date=date(2027, 1, 1), created_by_id=w["hana"].id)
    a.follow_ups = [FollowUp(task=f"할 일 {i}", owner="하나", owner_user_id=w["hana"].id, position=i) for i in range(n)]
    db.add(a)
    db.commit()
    return a


def _post(w, db, case):
    """(지울 표, 지울 번호, 보낼 주소, 보낼 칸)"""
    if case.startswith("todo"):
        a = _todo(db, w)
        one, two = a.follow_ups
        if case == "todo_mine":  # 받을 수 있는 것은 아직 담당이 없는 할 일이다
            one.owner, one.owner_user_id = "", None
            db.commit()
        return {"todo_done": ("follow_ups", one.id, f"/follow-ups/{one.id}/toggle", {"done": "1"}),
                "todo_undo": ("follow_ups", one.id, f"/follow-ups/{one.id}/toggle", {}),
                "todo_mine": ("follow_ups", one.id, f"/follow-ups/{one.id}/mine", {}),
                "todo_bulk": ("follow_ups", two.id, "/follow-ups/bulk", {"ids": [one.id, two.id], "action": "done"}),
                "todo_bulk_record": ("activities", a.id, "/follow-ups/bulk", {"ids": [one.id, two.id], "action": "done"})}[case]
    o, p = _opp(db, w, name="가상 가", stage="discovery"), _opp(db, w, name="가상 나", stage="discovery")
    s = Solution(name="가상 솔루션", stage="intake")
    db.add(s)
    db.commit()
    return {"bulk_stage": ("opportunities", p.id, "/opportunities/bulk-stage", {"ids": [o.id, p.id], "stage": "proposing"}),
            "stage": ("opportunities", o.id, f"/opportunities/{o.id}/stage", {"stage": "proposing"}),
            "close": ("opportunities", o.id, f"/opportunities/{o.id}/close", {"stage": "lost", "reason": "price"}),
            "solution_stage": ("solutions", s.id, f"/solutions/{s.id}/stage", {"stage": "tapping"})}[case]


CASES = ["todo_done", "todo_undo", "todo_mine", "todo_bulk", "todo_bulk_record", "stage", "close", "solution_stage"]


@pytest.mark.parametrize("case", CASES)
def test_a_record_deleted_while_saving_is_said_plainly(app, world, db, case):  # noqa: F811
    table, number, url, data = _post(world, db, case)
    with _dropped(app, f"DELETE FROM {table} WHERE id = ?", number):
        r = world["me"].post(url, data=data, follow_redirects=False)
    assert r.status_code == 409 and guards.GONE_TEXT in r.text, (r.status_code, r.headers.get("location"), r.text[:200])
    assert 'href="/opportunities"' in r.text and "hana" in r.text, "메뉴와 내 이름이 있는 화면이다 (글 한 줄이 아니라)"
    assert "문제가 생겼어요" not in r.text


@pytest.mark.parametrize("case", [*CASES, "bulk_stage"])
def test_a_record_deleted_right_after_saving_is_not_a_server_error(app, world, db, case):  # noqa: F811
    """저장은 됐고 그 바로 뒤에 지워졌다: 저장했다고 하거나 지운 기록이라고 한다."""
    table, number, url, data = _post(world, db, case)
    with _dropped(app, f"DELETE FROM {table} WHERE id = ?", number, when="after_commit"):
        r = world["me"].post(url, data=data, follow_redirects=False)
    assert r.status_code == 303 or (r.status_code == 409 and guards.GONE_TEXT in r.text), r.status_code


def test_one_of_many_gone_is_all_or_nothing_or_counted(app, world, db):  # noqa: F811
    """여러 건 가운데 하나가 지워졌을 때: 하나도 바꾸지 않고 지운 기록이라고 말한다. 남은 것만 바꾸는 저장이라면(쓰기 전에 줄을 잠그는 `guards.lock_rows`) 바꾼 수를 말한다.
    어느 쪽이든 고른 둘이 다 바뀐 것처럼 말하지 않는다."""
    table, number, url, data = _post(world, db, "bulk_stage")
    with _dropped(app, f"DELETE FROM {table} WHERE id = ?", number):
        r = world["me"].post(url, data=data, follow_redirects=False)
    db.expire_all()
    stages = [o.stage for o in db.query(Opportunity)]
    if r.status_code == 409:
        assert guards.GONE_TEXT in r.text and "hana" in r.text and stages == ["discovery"]
    else:
        assert hasattr(guards, "lock_rows") and stages == ["proposing"] and "영업기회 1건을" in world["me"].get(r.headers["location"]).text
        return
    data["ids"] = [data["ids"][0]]
    assert world["me"].post(url, data=data, follow_redirects=False).status_code == 303
