"""팀 보기 범위 (2026-12-11): 팀 공유 기록(활동 기록·후속 조치·영업기회·제안 건·프로젝트·업무 보고)은 같은 팀끼리만 보고,
관리자와 "다른 팀 기록 보기"를 켠 사람은 모두 본다. 공용 기록(고객·솔루션·고객니즈 …)은 모두가 본다. 업무 보고는 팀 단위다 (app/visibility.py)."""
import sqlite3
from datetime import date, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from app import migrate, report_periods, reports, teams, visibility
from app.db import Base, make_engine
from app.guards import rev_of
from app.models import Activity, AppSetting, Customer, CustomerNeed, FollowUp, Opportunity, Project, Proposal, Report, Team, User
from tests.conftest import make_user, nloc


def _team(db, name):
    t = Team(name=name)
    db.add(t)
    db.commit()
    return t


def _login(app, username):
    c = TestClient(app)
    assert c.post("/login", data={"username": username, "password": "pw1234"}, follow_redirects=False).status_code == 303
    return c


def _world(app, db):
    """A팀 kim·lee, B팀 park, 팀 없는 choi. 각 팀의 활동 기록·영업기회·제안 건·프로젝트 하나씩과 팀이 정해지지 않은 활동 기록 하나."""
    a, b = _team(db, "A팀"), _team(db, "B팀")
    kim, lee, park, choi = (make_user(db, n) for n in ("kim", "lee", "park", "choi"))
    kim.team_id, lee.team_id, park.team_id = a.id, a.id, b.id
    cust = Customer(name="공용고객")
    db.add(cust)
    db.commit()
    w = {"a": a, "b": b, "kim": kim, "lee": lee, "park": park, "choi": choi, "cust": cust}
    for key, owner in (("A", lee), ("B", park)):
        act = Activity(raw_text=f"{key}팀 미팅 원문", title=f"{key}팀미팅", created_by_id=owner.id)
        act.customers = [cust]
        act.follow_ups = [FollowUp(position=0, task=f"{key}팀할일")]
        opp = Opportunity(name=f"{key}팀기회", customer_id=cust.id, owner_user_id=owner.id, created_by_id=owner.id)
        prop = Proposal(title=f"{key}팀제안", customer_id=cust.id, created_by_id=owner.id)
        proj = Project(name=f"{key}팀프로젝트", customer_id=cust.id, created_by_id=owner.id)
        db.add_all([act, opp, prop, proj])
        db.commit()
        w[key] = {"activity": act, "opportunity": opp, "proposal": prop, "project": proj, "follow_up": act.follow_ups[0]}
    open_act = Activity(raw_text="팀없음 원문", title="팀없는미팅", created_by_id=choi.id)
    db.add(open_act)
    db.add(CustomerNeed(position=0, customer_id=cust.id, content="B팀이적은니즈", created_by_id=park.id))
    db.commit()
    w["open"] = open_act
    return w


def test_new_records_get_the_creators_team(app, db):
    w = _world(app, db)
    assert w["A"]["activity"].team_id == w["a"].id and w["B"]["proposal"].team_id == w["b"].id and w["B"]["project"].team_id == w["b"].id
    assert w["open"].team_id is None  # 팀 없는 사람이 만든 기록 = 팀이 정해지지 않은 기록 (모두가 본다)


def test_lists_show_only_my_team_open_and_own_records(app, db):
    w = _world(app, db)
    kim = _login(app, "kim")
    for url, mine, other in (
        ("/activities", "A팀미팅", "B팀미팅"), ("/opportunities", "A팀기회", "B팀기회"), ("/proposals", "A팀제안", "B팀제안"),
        ("/projects", "A팀프로젝트", "B팀프로젝트"), ("/follow-ups?view=all", "A팀할일", "B팀할일"),
    ):
        html = kim.get(url).text
        assert mine in html and other not in html, url
    assert "팀없는미팅" in kim.get("/activities").text  # 팀이 정해지지 않은 기록은 모두가 본다
    # 공용 기록: 고객 상세는 보이지만, 연결된 것에서 B팀 기록은 빠진다. 고객니즈는 공용이라 B팀이 적은 것도 보인다
    html = kim.get(f"/customers/{w['cust'].id}").text
    assert "A팀기회" in html and "B팀기회" not in html and "B팀미팅" not in html
    assert "B팀이적은니즈" in kim.get("/needs").text
    # 검색도 같다
    html = kim.get("/search?q=미팅").text  # 맞은 글자는 <mark> 로 감싸져 팀 이름만 본다
    assert "A팀" in html and "B팀" not in html
    # 팀 없는 사람은 팀이 정해지지 않은 기록과 자기 기록만
    choi = _login(app, "choi")
    html = choi.get("/activities").text
    assert "팀없는미팅" in html and "A팀미팅" not in html and "B팀미팅" not in html


def test_other_team_record_is_404_for_get_and_post(app, db):
    w = _world(app, db)
    kim = _login(app, "kim")
    b = w["B"]
    for url in (f"/activities/{b['activity'].id}", f"/activities/{b['activity'].id}/edit", f"/opportunities/{b['opportunity'].id}",
                f"/proposals/{b['proposal'].id}", f"/projects/{b['project'].id}", f"/ai/opportunity/{b['opportunity'].id}"):
        assert kim.get(url).status_code == 404, url
    assert kim.get(f"/activities/{w['A']['activity'].id}").status_code == 200
    # 쓰기도 막힌다: 지우기·완료 처리
    assert kim.post(f"/activities/{b['activity'].id}/delete").status_code == 404
    assert kim.post(f"/follow-ups/{b['follow_up'].id}/mine").status_code == 404
    db.expire_all()
    assert db.get(Activity, b["activity"].id) is not None and db.get(FollowUp, b["follow_up"].id).owner_user_id is None


def test_my_own_record_stays_visible_after_moving_team(app, db):
    w = _world(app, db)
    lee = db.get(User, w["lee"].id)
    lee.team_id = w["b"].id  # A팀에서 B팀으로 옮겼다: A팀 시절 기록은 A팀에 남고, 본인은 계속 본다
    db.commit()
    c = _login(app, "lee")
    assert c.get(f"/activities/{w['A']['activity'].id}").status_code == 200
    assert "B팀미팅" in c.get("/activities").text
    kim = _login(app, "kim")
    assert "A팀미팅" in kim.get("/activities").text  # A팀 기록은 A팀에 남는다


def test_admin_and_view_all_teams_see_everything(app, db, admin_client):
    w = _world(app, db)
    html = admin_client.get("/activities").text
    assert "A팀미팅" in html and "B팀미팅" in html
    kim = db.get(User, w["kim"].id)
    kim.view_all_teams = True
    db.commit()
    c = _login(app, "kim")
    assert "B팀미팅" in c.get("/activities").text and c.get(f"/activities/{w['B']['activity'].id}").status_code == 200


def test_admin_turns_on_view_all_teams_in_user_screen(app, db, admin_client):
    w = _world(app, db)
    kim = db.get(User, w["kim"].id)
    form = {"_rev": rev_of(kim), "name": "kim", "role": "user", "is_active": "on", "team_field": "1", "team_id": str(w["a"].id), "scope_field": "1"}
    assert "다른 팀 보기" in admin_client.get("/admin/users").text
    r = admin_client.post(f"/admin/users/{kim.id}", data={**form, "view_all_teams": "on"}, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    assert db.get(User, kim.id).view_all_teams is True
    r = admin_client.post(f"/admin/users/{kim.id}", data={**form, "_rev": rev_of(db.get(User, kim.id))}, follow_redirects=False)  # 끄기 (칸이 안 옴)
    db.expire_all()
    assert r.status_code == 303 and db.get(User, kim.id).view_all_teams is False


def test_removing_a_team_opens_its_records(app, db):
    w = _world(app, db)
    teams.remove(db, db.get(Team, w["b"].id))
    db.commit()
    db.expire_all()
    assert db.get(Activity, w["B"]["activity"].id).team_id is None
    assert "B팀미팅" in _login(app, "kim").get("/activities").text


# ---- 업무 보고: 팀 단위 ----

def test_each_team_has_its_own_report_for_the_same_period(app, db):
    w = _world(app, db)
    kim, park = _login(app, "kim"), _login(app, "park")
    day = date.today().isoformat()
    r1 = kim.post("/reports", data={"unit": "week", "day": day}, follow_redirects=False)
    r2 = park.post("/reports", data={"unit": "week", "day": day}, follow_redirects=False)
    assert r1.status_code == r2.status_code == 303
    a_id, b_id = int(nloc(r1).split("/")[2].split("?")[0]), int(nloc(r2).split("/")[2].split("?")[0])
    assert a_id != b_id
    assert db.get(Report, a_id).team_id == w["a"].id and db.get(Report, b_id).team_id == w["b"].id
    # 같은 팀이 다시 만들면 그 보고로
    r3 = _login(app, "lee").post("/reports", data={"unit": "week", "day": day}, follow_redirects=False)
    assert nloc(r3).startswith(f"/reports/{a_id}?notice=report_exists")
    # 다른 팀 보고는 목록에 없고 열 수도 없다
    assert kim.get(f"/reports/{b_id}").status_code == 404
    # A팀 보고의 숫자는 A팀 기록만
    data = reports.data_of(db, db.get(Report, a_id))
    assert [a["title"] for a in data["activities"]] == ["A팀미팅"]
    assert [o["name"] for o in data["opportunities"]] == ["A팀기회"]
    assert data["kpis"]["proposals_new"] == 1 and data["found"]["needs"] == []  # B팀이 적은 니즈는 B팀 보고에
    assert [n["name"] for n in reports.data_of(db, db.get(Report, b_id))["found"]["needs"]] == ["B팀이적은니즈"]


def test_report_team_choice_only_for_view_all(app, db, admin_client):
    w = _world(app, db)
    day = date.today().isoformat()
    kim = _login(app, "kim")
    assert 'name="team"' not in kim.get("/reports/new").text
    r = kim.post("/reports", data={"unit": "week", "day": day, "team": str(w["b"].id)})
    assert r.status_code == 400  # 다른 팀 보고는 못 만든다
    assert 'name="team"' in admin_client.get("/reports/new").text
    r = admin_client.post("/reports", data={"unit": "week", "day": day, "team": str(w["b"].id)}, follow_redirects=False)
    assert r.status_code == 303 and db.scalars(select(Report)).one().team_id == w["b"].id


def test_previous_report_is_from_the_same_team(app, db):
    w = _world(app, db)
    start, end = report_periods.period_of("week", date.today() - timedelta(days=7))
    db.add(Report(unit="week", period_start=start, period_end=end, status="confirmed", team_id=w["b"].id))
    db.commit()
    now_start, _ = report_periods.period_of("week", date.today())
    from types import SimpleNamespace

    assert reports.previous_report(db, SimpleNamespace(id=None, unit="week", period_start=now_start, team_id=w["a"].id)) is None
    assert reports.previous_report(db, SimpleNamespace(id=None, unit="week", period_start=now_start, team_id=w["b"].id)) is not None


# ---- 옛 DB 옮기기 ----

def test_migration_rebuilds_reports_and_backfills_teams_once(tmp_path):
    db_path = tmp_path / "app.db"
    engine = make_engine(db_path)
    Base.metadata.create_all(engine)
    con = sqlite3.connect(db_path)
    con.execute("INSERT INTO teams (id, name, position) VALUES (1, 'A팀', 0)")
    con.execute("INSERT INTO users (id, username, name, password_hash, role, is_active, team_id) VALUES (1, 'kim', 'kim', '', 'user', 1, 1)")
    # 옛 모양: reports 에 (단위, 시작일) 유일 제약·team_id 없음, activities 에 team_id 없음
    con.execute("DROP TABLE reports")
    con.execute("CREATE TABLE reports (id INTEGER NOT NULL PRIMARY KEY, unit VARCHAR NOT NULL, period_start DATE NOT NULL, period_end DATE NOT NULL, "
                "status VARCHAR NOT NULL, summary_md TEXT NOT NULL, highlights_md TEXT NOT NULL, section_notes JSON NOT NULL, snapshot JSON, confirmed_at DATETIME, "
                "active_job_id INTEGER, chat_from_id INTEGER, file_names JSON NOT NULL, files_built_at DATETIME, plan_draft JSON, direction TEXT NOT NULL, "
                "created_by_id INTEGER REFERENCES users (id), updated_by_id INTEGER, created_at DATETIME NOT NULL DEFAULT (CURRENT_TIMESTAMP), updated_at DATETIME NOT NULL DEFAULT (CURRENT_TIMESTAMP), "
                "CONSTRAINT uq_reports_unit_period UNIQUE (unit, period_start))")
    con.execute("INSERT INTO reports (id, unit, period_start, period_end, status, summary_md, highlights_md, section_notes, file_names, direction, created_by_id) "
                "VALUES (5, 'week', '2026-11-30', '2026-12-06', 'draft', '', '', '{}', '{}', '', 1)")
    con.execute("INSERT INTO activities (id, kind, raw_text, summary_md, title, follow_ups, demand_signals, created_by_id, team_id) VALUES (7, 'meeting', '원문', '', '옛 활동', '[]', '[]', 1, NULL)")  # 칸이 막 더해진 옛 줄
    con.execute("DELETE FROM app_settings WHERE key = ?", (visibility.BACKFILL_KEY,))
    con.commit()
    con.close()

    migrate.run_startup_migrations(engine, db_path)
    assert migrate.reports_need_rebuild(engine) is False
    con = sqlite3.connect(db_path)
    assert con.execute("SELECT id, team_id FROM reports").fetchall() == [(5, 1)]
    assert con.execute("SELECT team_id FROM activities WHERE id = 7").fetchone() == (1,)
    # 이제 다른 팀은 같은 기간 보고를 만들 수 있고, 같은 팀은 못 만든다
    cols = "unit, period_start, period_end, status, summary_md, highlights_md, section_notes, file_names, direction"
    con.execute(f"INSERT INTO reports (team_id, {cols}) VALUES (NULL, 'week', '2026-11-30', '2026-12-06', 'draft', '', '', '{{}}', '{{}}', '')")
    try:
        con.execute(f"INSERT INTO reports (team_id, {cols}) VALUES (NULL, 'week', '2026-11-30', '2026-12-06', 'draft', '', '', '{{}}', '{{}}', '')")
        raise AssertionError("팀이 빈 보고도 같은 기간에 하나만")
    except sqlite3.IntegrityError:
        pass
    # 표시가 있으니 다시 돌려도 팀을 다시 채우지 않는다
    con.execute("UPDATE activities SET team_id = NULL WHERE id = 7")
    con.commit()
    con.close()
    migrate.run_startup_migrations(engine, db_path)
    con = sqlite3.connect(db_path)
    assert con.execute("SELECT team_id FROM activities WHERE id = 7").fetchone() == (None,)
    con.close()
    from sqlalchemy.orm import Session

    with Session(engine) as s:
        assert s.get(AppSetting, visibility.BACKFILL_KEY) is not None
    engine.dispose()


def test_analysis_has_no_all_tab_for_one_team_viewers(app, db, admin_client):
    w = _world(app, db)
    kim = _login(app, "kim")
    html = kim.get("/opportunities/analysis").text
    assert f"team={w['a'].id}" in html and f"team={w['b'].id}" not in html
    html = kim.get(f"/opportunities/analysis?team={w['b'].id}").text  # 다른 팀은 고를 수 없다: 내 팀으로
    assert f"team={w['b'].id}" not in html
    assert f"team={w['b'].id}" in admin_client.get("/opportunities/analysis").text


def test_ai_inbox_count_skips_threads_on_hidden_records(app, db):
    from app import ai_inbox
    from app.models import AIMessage, AIThread

    w = _world(app, db)
    t = AIThread(target_type="opportunity", target_id=w["B"]["opportunity"].id, title="B팀대화", created_by_id=w["park"].id)
    db.add(t)
    db.flush()
    db.add(AIMessage(thread_id=t.id, role="assistant", content="답", suggestions=[{"id": 1, "state": "pending"}]))
    db.commit()
    assert ai_inbox.pending_count(db) == 1
    db.info[visibility.VIEWER_KEY] = visibility.viewer_of(db.get(User, w["kim"].id))
    try:
        assert ai_inbox.pending_count(db) == 0
        assert "B팀대화" not in _login(app, "kim").get("/ai/threads").text
    finally:
        db.info.pop(visibility.VIEWER_KEY, None)
