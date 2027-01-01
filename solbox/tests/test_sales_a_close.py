"""영업 A 단계: 수주·실패로 바꿀 때 사유 받기 (사유 화면, 단계 막대, 되돌리면 비움)."""
import pytest
from sqlalchemy import select

from app import opportunities as opps
from app.models import Customer, Opportunity, OpportunityFieldChange, OpportunityStageChange
from tests.conftest import nloc


def _opp(db, stage="negotiating"):
    c = Customer(name="한빛물류")
    db.add(c)
    db.commit()
    o = Opportunity(name="태양광 PPA", customer_id=c.id, stage=stage)
    db.add(o)
    db.commit()
    return o


def _fresh(db, o):
    db.expire_all()
    return db.get(Opportunity, o.id)


def test_stage_bar_won_or_lost_goes_to_reason_page_without_changing(user_client, db):
    o = _opp(db)
    for stage in ("won", "lost"):
        r = user_client.post(f"/opportunities/{o.id}/stage", data={"stage": stage}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == f"/opportunities/{o.id}/close?to={stage}"
        assert _fresh(db, o).stage == "negotiating"


def test_reason_page_lists_reasons_for_target_stage(user_client, db):
    o = _opp(db)
    page = user_client.get(f"/opportunities/{o.id}/close?to=lost").text
    assert "실패로 바꾸기" in page and 'value="competitor"' in page and "경쟁사 선택" in page and "가격 경쟁력" not in page
    assert f'action="/opportunities/{o.id}/close"' in page and 'name="stage" value="lost"' in page and 'name="note"' in page
    page = user_client.get(f"/opportunities/{o.id}/close?to=won").text
    assert "수주로 바꾸기" in page and "가격 경쟁력" in page
    assert user_client.get(f"/opportunities/{o.id}/close?to=hold", follow_redirects=False).status_code == 303


def test_close_requires_a_reason_of_that_stage(user_client, db):
    o = _opp(db)
    r = user_client.post(f"/opportunities/{o.id}/close", data={"stage": "lost", "reason": "", "note": "메모"})
    assert r.status_code == 400 and opps.REASON_REQUIRED in r.text and "메모" in r.text
    r = user_client.post(f"/opportunities/{o.id}/close", data={"stage": "lost", "reason": "tech"})  # 수주 사유 코드
    assert r.status_code == 400
    r = user_client.post(f"/opportunities/{o.id}/close", data={"stage": "hold", "reason": "other"})
    assert r.status_code == 400
    assert _fresh(db, o).stage == "negotiating"


def test_close_saves_stage_reason_note_and_history(user_client, db):
    o = _opp(db)
    r = user_client.post(f"/opportunities/{o.id}/close", data={"stage": "lost", "reason": "competitor", "note": " A사가 8원 낮게 "}, follow_redirects=False)
    assert r.status_code == 303 and nloc(r) == f"/opportunities/{o.id}?prev=negotiating&notice=opportunity_stage.lost"
    f = _fresh(db, o)
    assert (f.stage, f.close_reason, f.close_note) == ("lost", "competitor", "A사가 8원 낮게")
    assert db.scalar(select(OpportunityStageChange.to_stage).order_by(OpportunityStageChange.id.desc())) == "lost"
    assert db.scalar(select(OpportunityFieldChange.new_value).where(OpportunityFieldChange.field == "close_reason")) == "competitor"
    page = user_client.get(f"/opportunities/{o.id}").text
    assert "실패 까닭" in page and "경쟁사 선택" in page and "A사가 8원 낮게" in page


def test_reopening_clears_reason_but_history_keeps_it(user_client, db):
    o = _opp(db)
    user_client.post(f"/opportunities/{o.id}/close", data={"stage": "lost", "reason": "competitor", "note": "메모"})
    r = user_client.post(f"/opportunities/{o.id}/stage", data={"stage": "proposing"}, follow_redirects=False)
    assert r.status_code == 303
    f = _fresh(db, o)
    assert (f.stage, f.close_reason, f.close_note) == ("proposing", "", "")
    vals = list(db.scalars(select(OpportunityFieldChange.new_value).where(OpportunityFieldChange.field == "close_reason").order_by(OpportunityFieldChange.id)))
    assert vals == ["competitor", ""]


def test_switching_between_won_and_lost_goes_through_reason_page(user_client, db):
    o = _opp(db, stage="lost")
    r = user_client.post(f"/opportunities/{o.id}/stage", data={"stage": "won"}, follow_redirects=False)
    assert r.headers["location"] == f"/opportunities/{o.id}/close?to=won"
    user_client.post(f"/opportunities/{o.id}/close", data={"stage": "won", "reason": "trust"})
    f = _fresh(db, o)
    assert (f.stage, f.close_reason) == ("won", "trust")
    assert "수주 까닭" in user_client.get(f"/opportunities/{o.id}").text


def test_close_from_a_stale_tab_shows_the_conflict_screen(user_client, db):
    """두 탭에서 수주·실패 사유 화면을 따로 열고 차례로 저장하면 늦은 쪽은 충돌 화면 (베타 점검 2026-11-27)."""
    import re

    o = _opp(db)
    won_page = user_client.get(f"/opportunities/{o.id}/close?to=won").text
    lost_page = user_client.get(f"/opportunities/{o.id}/close?to=lost").text
    rev = lambda page: re.search(r'name="_rev" value="([^"]+)"', page).group(1)  # noqa: E731
    won_reason = re.search(r'name="reason" value="([^"]+)"', won_page).group(1)
    lost_reason = re.search(r'name="reason" value="([^"]+)"', lost_page).group(1)
    r = user_client.post(f"/opportunities/{o.id}/close", data={"stage": "won", "reason": won_reason, "_rev": rev(won_page)}, follow_redirects=False)
    assert r.status_code == 303
    r = user_client.post(f"/opportunities/{o.id}/close", data={"stage": "lost", "reason": lost_reason, "_rev": rev(lost_page)}, follow_redirects=False)
    assert r.status_code == 409
    db.expire_all()
    assert db.get(type(o), o.id).stage == "won"


# ---- 되돌리기 (2027-01-01) ----

def _closed(client, db, stage="won", reason="trust", note="끝까지 믿고 맡김"):
    o = _opp(db)
    client.post(f"/opportunities/{o.id}/close", data={"stage": stage, "reason": reason, "note": note})
    return _fresh(db, o)


@pytest.mark.parametrize("stage, reason", [("won", "trust"), ("lost", "competitor")])
@pytest.mark.parametrize("back", ["", "board"])
def test_undo_brings_the_reason_and_the_note_back(user_client, db, stage, reason, back):
    """수주·실패를 잘못 눌러 진행 중으로 옮겼다가 되돌리면 사유 화면을 다시 거치지 않고 옛 사유와 메모가 돌아온다."""
    o = _closed(user_client, db, stage, reason)
    closed = [c.changed_at for c in o.stage_changes if c.to_stage == stage]
    r = user_client.post(f"/opportunities/{o.id}/stage", data={"stage": "negotiating", "back": back}, follow_redirects=False)
    assert (_fresh(db, o).close_reason, _fresh(db, o).close_note) == ("", "")
    page = user_client.get(r.headers["location"]).text
    form = page.split("data-flash-undo", 1)[1].split("</form>", 1)[0]
    assert f'name="stage" value="{stage}"' in form and 'name="undo" value="1"' in form
    r = user_client.post(f"/opportunities/{o.id}/stage", data={"stage": stage, "undo": "1", "seen": "negotiating", "back": back}, follow_redirects=False)
    assert "/close" not in r.headers["location"] and "stage_undone" in r.headers["location"]
    o = _fresh(db, o)
    assert (o.stage, o.close_reason, o.close_note) == (stage, reason, "끝까지 믿고 맡김")
    assert [c.changed_at for c in o.stage_changes if c.to_stage == stage] == closed  # 닫은 날도 그대로


def test_undo_after_changing_the_result_returns_to_the_old_one(user_client, db):
    """실패를 수주로 잘못 바꿨다: 되돌리면 실패 때의 사유와 메모."""
    o = _closed(user_client, db, "lost", "competitor", "값 차이")
    user_client.post(f"/opportunities/{o.id}/close", data={"stage": "won", "reason": "trust", "note": "잘못 누름"})
    user_client.post(f"/opportunities/{o.id}/stage", data={"stage": "lost", "undo": "1"})
    o = _fresh(db, o)
    assert (o.stage, o.close_reason, o.close_note) == ("lost", "competitor", "값 차이")


def test_only_my_own_press_of_just_now_is_undone_without_the_reason_page(app, user_client, db):
    from datetime import timedelta

    from tests.conftest import make_user
    from tests.test_team_visibility import _login

    o = _closed(user_client, db)
    user_client.post(f"/opportunities/{o.id}/stage", data={"stage": "negotiating"})
    data = {"stage": "won", "undo": "1"}
    make_user(db, "other")
    assert _login(app, "other").post(f"/opportunities/{o.id}/stage", data=data, follow_redirects=False).headers["location"] == f"/opportunities/{o.id}/close?to=won"
    last = max(_fresh(db, o).stage_changes, key=lambda c: c.id)
    last.changed_at -= timedelta(minutes=30)
    db.commit()
    assert user_client.post(f"/opportunities/{o.id}/stage", data=data, follow_redirects=False).headers["location"] == f"/opportunities/{o.id}/close?to=won"
    assert user_client.post(f"/opportunities/{o.id}/stage", data={"stage": "won"}, follow_redirects=False).headers["location"] == f"/opportunities/{o.id}/close?to=won"


def test_one_deal_counts_once_with_its_last_result(user_client, db):
    """수주 → 되돌림 → 다시 수주는 수주 하나, 실패 → 다시 해서 수주도 수주 하나, 진행 중으로 되돌린 건은 결과가 없다."""
    from datetime import date, timedelta

    from app import pipeline_stats as ps

    def results():
        db.expire_all()
        got = ps.compute(db, "90d", None, date.today())["tiles"]
        return got["won"], got["lost"]

    o = _closed(user_client, db)
    for c in _fresh(db, o).stage_changes:
        c.changed_at -= timedelta(minutes=30)  # 바로 되돌린 것이 아니다
    db.commit()
    user_client.post(f"/opportunities/{o.id}/stage", data={"stage": "negotiating"})
    assert results() == (0, 0)
    user_client.post(f"/opportunities/{o.id}/close", data={"stage": "lost", "reason": "competitor"})
    assert results() == (0, 1)
    user_client.post(f"/opportunities/{o.id}/close", data={"stage": "won", "reason": "trust"})
    assert results() == (1, 0)
    assert [c.stage for c in ps.every_close(_fresh(db, o))] == ["won", "lost", "won"]
