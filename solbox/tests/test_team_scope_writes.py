"""팀 보기 범위를 쓰기에도 (2026-12-15 검토): 목록의 일괄 처리와 번호 하나를 잇는 폼 칸이 다른 팀 기록을 바꾸거나 잇지 못한다.
주소로 열면 404 인 기록은 폼이 번호를 보내도 건드리지 않는다 (app/visibility.py 의 `sees`·`visible_rows`)."""
from app import visibility
from app.routers.proposals import OPPORTUNITY_MISMATCH, PROJECT_MISMATCH
from app.models import FollowUp, Opportunity, Proposal, User
from tests.test_team_visibility import _login, _world


def test_bulk_stage_skips_other_team_opportunities(app, db):
    w = _world(app, db)
    kim = _login(app, "kim")
    a, b = w["A"]["opportunity"], w["B"]["opportunity"]
    r = kim.post("/opportunities/bulk-stage", data={"ids": [a.id, b.id], "stage": "proposing"}, follow_redirects=False)
    assert r.status_code == 303 and "opp_bulk_stage.proposing" in r.headers["location"]
    db.expire_all()
    assert db.get(Opportunity, a.id).stage == "proposing"
    assert db.get(Opportunity, b.id).stage == "discovery"  # B팀 영업기회는 그대로
    # 다른 팀 것만 보내면 바꾼 것이 없다고 알린다
    r = kim.post("/opportunities/bulk-stage", data={"ids": [b.id], "stage": "negotiating"}, follow_redirects=False)
    assert "opp_bulk_none" in r.headers["location"]
    db.expire_all()
    assert db.get(Opportunity, b.id).stage == "discovery"


def test_bulk_stage_still_reaches_all_for_admin(app, db, admin_client):
    w = _world(app, db)
    ids = [w["A"]["opportunity"].id, w["B"]["opportunity"].id]
    admin_client.post("/opportunities/bulk-stage", data={"ids": ids, "stage": "proposing"}, follow_redirects=False)
    db.expire_all()
    assert all(db.get(Opportunity, i).stage == "proposing" for i in ids)


def test_bulk_follow_ups_skip_other_team(app, db):
    w = _world(app, db)
    kim = _login(app, "kim")
    fa, fb = w["A"]["follow_up"], w["B"]["follow_up"]
    for action in ("mine", "done"):
        kim.post("/follow-ups/bulk", data={"ids": [fa.id, fb.id], "action": action}, follow_redirects=False)
    db.expire_all()
    a, b = db.get(FollowUp, fa.id), db.get(FollowUp, fb.id)
    assert a.done and a.owner_user_id == w["kim"].id
    assert not b.done and b.owner_user_id is None and b.owner in ("", None)  # B팀 할 일은 그대로
    r = kim.post("/follow-ups/bulk", data={"ids": [fb.id], "action": "done"}, follow_redirects=False)
    assert "fu_bulk_none" in r.headers["location"]


def test_take_unowned_follow_ups_skips_other_team(app, db):
    w = _world(app, db)
    kim = _login(app, "kim")
    fa, fb = w["A"]["follow_up"], w["B"]["follow_up"]
    r = kim.post("/follow-ups/mine-all", data={"ids": [fa.id, fb.id]}, follow_redirects=False)
    assert "fu_mine_n.1" in r.headers["location"]
    db.expire_all()
    assert db.get(FollowUp, fa.id).owner_user_id == w["kim"].id and db.get(FollowUp, fb.id).owner_user_id is None


def test_follow_up_i_own_in_other_team_is_still_mine_to_finish(app, db):
    """후속 조치는 내가 담당이면 다른 팀 활동 기록의 것이어도 보인다 (보기 규칙 그대로) → 일괄 완료도 된다."""
    w = _world(app, db)
    fb = db.get(FollowUp, w["B"]["follow_up"].id)
    fb.owner_user_id = w["kim"].id
    db.commit()
    kim = _login(app, "kim")
    kim.post("/follow-ups/bulk", data={"ids": [fb.id], "action": "done"}, follow_redirects=False)
    db.expire_all()
    assert db.get(FollowUp, fb.id).done


def test_new_proposal_cannot_link_other_team_opportunity_or_project(app, db):
    w = _world(app, db)
    kim = _login(app, "kim")
    before = db.query(Proposal).count()
    r = kim.post("/proposals", data={"customer_id": w["cust"].id, "opportunity_id": w["B"]["opportunity"].id})
    assert r.status_code == 400 and OPPORTUNITY_MISMATCH in r.text
    r2 = kim.post("/proposals", data={"customer_id": w["cust"].id, "project_id": w["B"]["project"].id})
    assert r2.status_code == 400 and PROJECT_MISMATCH in r2.text
    db.expire_all()
    assert db.query(Proposal).count() == before  # 둘 다 만들어지지 않았다


def test_proposal_target_cannot_switch_to_other_team_opportunity(app, db):
    w = _world(app, db)
    kim = _login(app, "kim")
    p = w["A"]["proposal"]
    r = kim.post(f"/proposals/{p.id}/target", data={"request_memo": "", "opportunity_id": w["B"]["opportunity"].id}, follow_redirects=False)
    assert r.status_code == 400
    db.expire_all()
    assert db.get(Proposal, p.id).opportunity_id is None
    # 같은 팀 영업기회는 잇는다
    r = kim.post(f"/proposals/{p.id}/target", data={"request_memo": "", "opportunity_id": w["A"]["opportunity"].id}, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    assert db.get(Proposal, p.id).opportunity_id == w["A"]["opportunity"].id


def test_proposal_target_keeps_link_that_became_hidden(app, db):
    """이어진 영업기회의 담당이 다른 팀으로 옮겨 보이지 않게 되어도, 대상 폼을 저장하면 연결은 그대로다 (폼에 나오지 않아 비어 온다)."""
    w = _world(app, db)
    p = db.get(Proposal, w["A"]["proposal"].id)
    o = db.get(Opportunity, w["A"]["opportunity"].id)
    p.opportunity_id = o.id
    o.owner_user_id = w["park"].id
    o.created_by_id = w["park"].id
    db.commit()
    kim = _login(app, "kim")
    for value in ("", str(o.id)):
        r = kim.post(f"/proposals/{p.id}/target", data={"request_memo": "", "opportunity_id": value}, follow_redirects=False)
        assert r.status_code == 303
        db.expire_all()
        assert db.get(Proposal, p.id).opportunity_id == o.id


def test_convert_cannot_link_other_team_project(app, db):
    w = _world(app, db)
    o = db.get(Opportunity, w["A"]["opportunity"].id)
    o.stage = "won"
    db.commit()
    kim = _login(app, "kim")
    r = kim.post(f"/opportunities/{o.id}/convert", data={"mode": "link", "project_id": w["B"]["project"].id}, follow_redirects=False)
    assert r.status_code != 303
    db.expire_all()
    assert db.get(Opportunity, o.id).project_id is None


def test_sees_and_visible_rows(app, db):
    w = _world(app, db)
    kim = db.get(User, w["kim"].id)
    a, b = db.get(Opportunity, w["A"]["opportunity"].id), db.get(Opportunity, w["B"]["opportunity"].id)
    assert visibility.sees(db, kim, a) and not visibility.sees(db, kim, b) and not visibility.sees(db, kim, None)
    assert visibility.visible_rows(db, kim, [b, a]) == [a]
    assert visibility.visible_rows(db, None, [b, a]) == [b, a]  # 사용자 없이(예약 작업) 부르면 거르지 않는다
    cust = w["cust"]
    assert visibility.sees(db, kim, cust)  # 공용 기록은 늘 보인다
