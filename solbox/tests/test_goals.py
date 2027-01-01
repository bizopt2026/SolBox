"""'27 목표 진척 (2026-12-15): 세는 법(app/goals.py), 목표 진척 화면, 수주 확정 칸, 제안 건의 사업성 검토 완료일."""
import re
from datetime import date, datetime

from sqlalchemy import select

from app import goals, money, ontology
from app.guards import rev_of
from app.models import Customer, Opportunity, OpportunityFieldChange, Proposal, Solution, SolutionChange, Team, User

TODAY = date(2027, 4, 1)


def _customer(db, name="한빛물류"):
    c = Customer(name=name)
    db.add(c)
    db.commit()
    return c


def _boxed(db, sol, when, old="review"):
    db.add(SolutionChange(solution_id=sol.id, field="stage", old_value=old, new_value=ontology.STAGE_BOXED, changed_at=when))
    db.commit()


def _metric(data, code):
    return next(m for m in data["metrics"] if m.code == code)


def test_targets_and_team_name_match_decision():
    t = ontology.GOAL_TARGETS[2027]
    assert t["discovery"][0] == 20 and t["proposal"][0] == 8 and t["won"][0] == 4_000_000_000
    assert ontology.GOAL_TEAM_NAME == "사업개발팀"
    assert set(ontology.GOAL_METRIC_RULES) == set(ontology.GOAL_METRICS)


def test_discovery_counts_each_solution_once_a_year(db):
    a, b, c = Solution(name="A 솔루션"), Solution(name="B 솔루션"), Solution(name="C 솔루션")
    db.add_all([a, b, c])
    db.commit()
    _boxed(db, a, datetime(2027, 2, 1))
    _boxed(db, a, datetime(2027, 3, 1))  # 내려갔다 다시 들어옴: 한 번만
    _boxed(db, b, datetime(2026, 12, 30))  # 지난해 발굴은 '27 실적이 아니다
    _boxed(db, c, datetime(2027, 1, 5), old="")  # 만들 때부터 제안 준비됨
    m = _metric(goals.progress(db, 2027, TODAY), "discovery")
    assert m.done == 2 and [r["name"] for r in m.rows] == ["C 솔루션", "A 솔루션"]
    assert m.rows[1]["on"] == date(2027, 2, 1)


def test_proposal_counts_feasibility_done_until_due(db):
    c = _customer(db)
    db.add_all([Proposal(title="상반기 안", customer_id=c.id, feasibility_done_on=date(2027, 6, 30)),
                Proposal(title="하반기 안", customer_id=c.id, feasibility_done_on=date(2027, 7, 1)),
                Proposal(title="검토 전", customer_id=c.id)])
    db.commit()
    m = _metric(goals.progress(db, 2027, TODAY), "proposal")
    assert m.due == date(2027, 6, 30) and m.done == 1 and m.rows[0]["name"] == "상반기 안"


def test_won_sums_approved_amount_by_approval_year_with_joint_and_gaps(db):
    c = _customer(db)
    db.add_all([
        Opportunity(name="가 건", customer_id=c.id, stage="won", won_approved_on=date(2027, 3, 2), won_amount=1_500_000_000),
        Opportunity(name="나 건", customer_id=c.id, stage="won", won_approved_on=date(2027, 3, 9), won_amount=500_000_000, joint_win=True, joint_with="협력사"),
        Opportunity(name="다 건", customer_id=c.id, stage="won", won_approved_on=date(2026, 12, 31), won_amount=900_000_000),  # 지난해 결재
        Opportunity(name="라 건", customer_id=c.id, stage="won"),  # 결재일 없음: 세지 않고 알린다
        Opportunity(name="마 건", customer_id=c.id, stage="proposal", won_approved_on=date(2027, 3, 20)),  # 결재일 있음, 금액 없음, 단계 다름
    ])
    db.commit()
    data = goals.progress(db, 2027, TODAY)
    won, joint = _metric(data, "won"), _metric(data, "joint")
    assert won.done == 2_000_000_000 and won.count == 3
    assert [r["name"] for r in joint.rows] == ["나 건"] and joint.done == 1
    why = {g["name"]: g["why"] for g in won.gaps if g["name"] != "마 건"}
    assert set(why) == {"라 건"}
    assert sum(g["name"] == "마 건" for g in won.gaps) == 2  # 금액 빈 칸 + 단계 다름
    assert won.percent == 50


def test_progress_none_for_year_without_targets(db):
    assert goals.progress(db, 2030, TODAY) is None
    assert goals.default_year(date(2026, 12, 15)) == 2027 and goals.default_year(TODAY) == 2027


def test_goal_screen_shows_numbers_and_rules(user_client, db):
    c = _customer(db)
    db.add(Opportunity(name="가 건", customer_id=c.id, stage="won", won_approved_on=date(2027, 3, 2), won_amount=1_500_000_000))
    db.commit()
    page = user_client.get("/goals?year=2027")
    assert page.status_code == 200
    html = page.text
    assert '목표 진척 <span class="count">2027년</span>' in html and "지났어요</p>" not in html  # 올해가 얼마나 지났는지는 막대의 검은 줄이 말한다
    for label in ontology.GOAL_METRICS.values():
        assert label in html
    assert "가 건" in html and 'role="progressbar"' in html
    assert ontology.GOAL_METRIC_RULES["won"] in html
    assert "내가 볼 수 있는 기록만 셌어요" in html  # 다른 팀 기록을 못 보는 사람에게는 범위 안내


def _card(html, code):
    """그 지표 줄 하나의 HTML."""
    return html.split(f'id="goal-{code}"', 1)[1].split("</section>", 1)[0]


def test_pending_target_hides_value_and_percent_but_keeps_actuals(user_client, db):
    """'27 수주 목표는 다시 정하는 중: 목표 값·%·막대는 없고 확정 금액과 건수는 그대로. 다른 지표는 전과 같다."""
    c = _customer(db)
    db.add(Opportunity(name="가 건", customer_id=c.id, stage="won", won_approved_on=date(2027, 3, 2), won_amount=1_500_000_000, joint_win=True))
    db.commit()
    data = goals.progress(db, 2027, TODAY)
    assert [m.code for m in data["metrics"] if m.pending] == ["won"]
    html = user_client.get("/goals?year=2027").text
    won = _card(html, "won")
    assert "목표를 다시 정하고 있어요" in won and "15억" in won and "센 기록 1건" in won
    assert "%" not in won and "progressbar" not in won
    assert money.format_amount(ontology.GOAL_TARGETS[2027]["won"][0]) not in html  # 목표 값은 화면 어디에도 없다
    for code in ("discovery", "proposal", "joint"):
        cell = _card(html, code)
        assert "다시 정하고" not in cell and "progressbar" in cell and "%</" not in cell and f"/ {ontology.GOAL_TARGETS[2027][code][0]}건" in cell


def test_pending_mark_removed_brings_target_back(user_client, db, monkeypatch):
    monkeypatch.setattr(ontology, "GOAL_PENDING", {})
    html = user_client.get("/goals?year=2027").text
    won = _card(html, "won")
    assert money.format_amount(ontology.GOAL_TARGETS[2027]["won"][0]) in won and "progressbar" in won
    assert "다시 정하고" not in html


# ---- 할 일: 맨 위 띠 하나, 0건인 지표마다 버튼 하나 (2027-01-01) ----

def _page(client, monkeypatch, today=TODAY, url="/goals?year=2027"):
    from app.routers import home

    monkeypatch.setattr(home, "today", lambda: today)
    return client.get(url).text


def _band(html):
    m = re.search(r'<section class="nextstep.*?</section>', html, re.S)
    return m.group(0) if m else ""


def _ask(html, code):
    """0건인 줄의 (글, 버튼 이름, 주소)."""
    m = re.search(r'<div class="goal-ask"><p>(.*?)</p>(?:<a class="button" href="([^"]+)">(.*?)</a>)?', _card(html, code), re.S)
    return (m[1], m[3], m[2]) if m else None


def test_empty_start_says_one_thing_and_each_row_has_its_own_button(user_client, monkeypatch):
    """아무 기록도 없을 때: 띠는 영업기회부터, 줄마다 다른 버튼 하나. 버튼은 모두 열린다."""
    html = _page(user_client, monkeypatch)
    assert "아직 올해 수주가 없어요" in _band(html) and "영업기회부터 만들어요<" in _band(html) and html.count('class="button primary"') == 1
    assert _ask(html, "discovery")[1:] == ("솔루션 자료 올리기", "/intake/new") and _ask(html, "proposal")[1:] == ("제안 만들기", "/proposals/new")
    assert _ask(html, "won") == ("수주한 영업기회에 품의 결재일을 적으면 실적에 들어가요.", None, None)  # 띠의 버튼과 같은 곳이라 줄에는 글만
    assert _ask(html, "joint")[1:] == ("함께할 파트너 보기", "/partners")
    for code in ("discovery", "proposal", "joint"):
        assert user_client.get(_ask(html, code)[2]).status_code == 200


def test_rows_lead_to_the_nearest_record(user_client, db, monkeypatch):
    c = _customer(db)
    db.add_all([Solution(name="접수한 것", stage="intake"), Solution(name="조사한 것", stage="survey"),
                Proposal(title="만들던 안", customer_id=c.id),
                Opportunity(name="발굴 건", customer_id=c.id, stage="discovery"), Opportunity(name="협상 건", customer_id=c.id, stage="negotiating")])
    db.commit()
    html = _page(user_client, monkeypatch)
    assert "올해 첫 수주를 챙겨요<" in _band(html) and "지금 진행 중인 영업기회가 2건 있어요." in _band(html) and f'href="/opportunities?stage={ontology.OPPORTUNITY_FILTER_OPEN}"' in _band(html)
    assert _ask(html, "discovery")[2] == "/solutions?stage=survey" and _ask(html, "proposal")[2] == "/proposals/new"
    assert _ask(html, "won")[1:] == (None, None)  # 위 큰 버튼과 같은 일이라 글만


def test_finished_proposals_without_a_review_date_are_named(user_client, db, monkeypatch):
    """PPT 까지 만든 제안에 검토 날짜가 없으면: 위에서 몇 건인지 말하고, 그 줄 아래에서 하나씩 고친다. 기한이 지나면 큰 버튼 자리에 올리지 않는다."""
    c = _customer(db)
    db.add_all([Proposal(title=f"끝난 안 {i}", customer_id=c.id, status="deck") for i in range(5)] + [Proposal(title="만들던 안", customer_id=c.id)])
    db.commit()
    html = _page(user_client, monkeypatch)
    last = max(p.id for p in db.scalars(select(Proposal)) if p.title == "끝난 안 4")
    assert "아직 실적에 안 들어갔어요" in _band(html) and "검토 날짜가 빠진 제안 5건<" in _band(html) and f'href="/proposals/{last}?do=date#f-feasibility_done_on">검토 날짜 적기<' in _band(html)
    row = _card(html, "proposal")
    assert row.count(">검토 날짜 적기</a>") + row.count(">수주 금액 적기</a>") + row.count(">결재일 적기</a>") + row.count(">고치기</a>") == 5 and "고칠 기록 2건 더" in row and "만들던 안" not in row and "goal-ask" not in row
    assert 'name="feasibility_done_on"' in user_client.get(f"/proposals/{last}?do=date").text
    late = _page(user_client, monkeypatch, today=date(2027, 9, 1))
    assert "검토 날짜가 빠진" not in late and "6월 30일까지 · 지났어요" in _card(late, "proposal")
    assert _ask(late, "proposal") == ("기한이 지났어요. 6월 30일까지의 날짜만 더 셀 수 있어요.", "날짜 적기", f"/proposals/{last}?do=date#f-feasibility_done_on")


def test_records_to_fix_come_first_and_open_where_the_date_is_typed(user_client, db, monkeypatch):
    c = _customer(db)
    o = Opportunity(name="라 건", customer_id=c.id, stage="won")
    db.add(o)
    db.commit()
    html = _page(user_client, monkeypatch)
    assert "결재일이 빠진 수주 1건<" in _band(html) and ">결재일 적기<" in _band(html) and "ns-note" not in _band(html) and f'href="/opportunities/{o.id}?do=win#next-step"' in _band(html)
    won = _card(html, "won")
    assert "라 건" in won and "결재일이 비어 세지 않았어요" in won and ">결재일 적기</a>" in won
    assert 'name="won_approved_on"' in user_client.get(f"/opportunities/{o.id}?do=win").text
    o.won_approved_on, o.won_amount = date(2027, 3, 2), 100_000_000
    db.commit()
    html = _page(user_client, monkeypatch)
    assert _band(html) == "" and "센 기록 1건" in _card(html, "won")
    assert _ask(html, "joint")[1:] == ("공동 수주 표시하기", f"/opportunities/{o.id}?do=joint#next-step")
    page = user_client.get(f"/opportunities/{o.id}?do=joint").text
    assert 'name="joint_win"' in page and '>공동 수주 표시하기</summary>' in page and "함께 수주한 곳을 적어요<" in page  # 누른 말이 제목 (2027-01-01)


def test_counted_but_mismatched_record_is_not_called_missing(user_client, db, monkeypatch):
    """이미 센 건(단계만 다른 것)에 "실적에 들어갈" 이라고 하지 않는다."""
    c = _customer(db)
    db.add(Opportunity(name="마 건", customer_id=c.id, stage="proposing", won_approved_on=date(2027, 3, 20), won_amount=100_000_000))
    db.commit()
    band = _band(_page(user_client, monkeypatch))
    assert "맞지 않는 수주 기록 1건을 고쳐요<" in band and "실적에 들어" not in band


def test_past_year_asks_nothing(user_client, monkeypatch):
    html = _page(user_client, monkeypatch, today=date(2028, 2, 1))
    assert _band(html) == "" and "goal-ask" not in html and "2027년이 끝났어요" in html


def test_black_line_shows_how_much_of_the_year_is_gone(user_client, monkeypatch):
    """검은 줄은 올해 지난 만큼: 한 해를 다 쓰는 목표에만, 올해가 10% 넘게 지났을 때만. 설명은 첫 줄에 한 번."""
    html = _page(user_client, monkeypatch, today=date(2027, 7, 2))
    assert _card(html, "discovery").count("<u ") == 1 and "left:49%" in _card(html, "discovery") and html.count("검은 줄은 올해 지난 만큼") == 1
    assert "<u " not in _card(html, "won") and "<u " not in _card(html, "proposal")  # 다시 정하는 목표, 앞당긴 기한
    for day in (date(2027, 1, 20), date(2026, 12, 1), date(2028, 1, 5)):
        assert "<u " not in _page(user_client, monkeypatch, today=day)


def test_goal_buttons_never_point_at_other_teams_records(app, db, monkeypatch):
    """다른 팀의 영업기회·제안은 띠에도 줄 버튼에도 나오지 않는다."""
    from tests.test_team_visibility import _login, _world

    w = _world(app, db)
    b = w["B"]
    b["opportunity"].stage, b["proposal"].status = "won", "deck"
    w["A"]["opportunity"].stage = "discovery"
    db.commit()
    html = _page(_login(app, "kim"), monkeypatch)
    assert "B팀" not in html and f"/opportunities/{b['opportunity'].id}" not in html and f"/proposals/{b['proposal'].id}?" not in html
    assert "올해 첫 수주를 챙겨요<" in _band(html) and "영업기회가 1건 있어요" in _band(html)


def test_pending_marks_name_real_metrics():
    for year, codes in ontology.GOAL_PENDING.items():
        assert set(codes) <= set(ontology.GOAL_TARGETS[year])


def test_goal_screen_for_admin_has_no_partial_notice(admin_client):
    html = admin_client.get("/goals").text
    assert "내가 볼 수 있는 기록만" not in html


def test_goal_in_nav():
    assert any(i.path == "goals" for i in ontology.NAV_ITEMS)
    assert "goals" in ontology.NAV_ICONS


def test_edit_saves_win_fields_and_history(user_client, db):
    c = _customer(db)
    opp = Opportunity(name="건", customer_id=c.id, stage="won")
    db.add(opp)
    db.commit()
    assert 'id="win"' in user_client.get(f"/opportunities/{opp.id}/edit").text
    assert "아직 목표 실적에 들어가지 않았어요" in user_client.get(f"/opportunities/{opp.id}").text
    data = {"name": "건", "customer_id": str(c.id), "_rev": rev_of(opp), "win": "1", "won_approved_on": "2027-02-10",
            "won_amount": "3.5억", "won_approval_ref": "품의 12", "joint_win": "on", "joint_with": "협력사"}
    assert user_client.post(f"/opportunities/{opp.id}", data=data, follow_redirects=False).status_code == 303
    db.expire_all()
    o = db.get(Opportunity, opp.id)
    assert (o.won_approved_on, o.won_amount, o.won_approval_ref, o.joint_win, o.joint_with) == (date(2027, 2, 10), 350_000_000, "품의 12", True, "협력사")
    fields = {ch.field for ch in db.scalars(select(OpportunityFieldChange).where(OpportunityFieldChange.opportunity_id == o.id))}
    assert {"won_approved_on", "won_amount", "joint_win"} <= fields
    page = user_client.get(f"/opportunities/{opp.id}").text
    assert "품의 결재일이 없어" not in page and "3억 5천만 원" in page


def test_edit_without_win_marker_keeps_win_fields(user_client, db):
    c = _customer(db)
    opp = Opportunity(name="건", customer_id=c.id, won_approved_on=date(2027, 1, 3), won_amount=100_000_000, joint_win=True)
    db.add(opp)
    db.commit()
    data = {"name": "건 고침", "customer_id": str(c.id), "_rev": rev_of(opp)}
    assert user_client.post(f"/opportunities/{opp.id}", data=data, follow_redirects=False).status_code == 303
    db.expire_all()
    o = db.get(Opportunity, opp.id)
    assert (o.name, o.won_approved_on, o.won_amount, o.joint_win) == ("건 고침", date(2027, 1, 3), 100_000_000, True)


def test_win_amount_without_date_is_refused(user_client, db):
    c = _customer(db)
    opp = Opportunity(name="건", customer_id=c.id)
    db.add(opp)
    db.commit()
    data = {"name": "건", "customer_id": str(c.id), "_rev": rev_of(opp), "win": "1", "won_amount": "1억"}
    r = user_client.post(f"/opportunities/{opp.id}", data=data, follow_redirects=False)
    assert r.status_code == 400 and "품의 결재일도 적어 주세요" in r.text
    data = {**data, "won_amount": "", "joint_with": "협력사"}
    r = user_client.post(f"/opportunities/{opp.id}", data=data, follow_redirects=False)
    assert r.status_code == 400 and "공동 수주에도 체크" in r.text


def test_creating_opportunity_does_not_log_joint_win(user_client, db):
    c = _customer(db)
    r = user_client.post("/opportunities", data={"name": "새 건", "customer_id": str(c.id)}, follow_redirects=False)
    assert r.status_code == 303
    o = db.scalars(select(Opportunity).order_by(Opportunity.id.desc())).first()
    fields = {ch.field for ch in db.scalars(select(OpportunityFieldChange).where(OpportunityFieldChange.opportunity_id == o.id))}
    assert not fields & {"won_approved_on", "won_amount", "joint_win"}


def test_proposal_target_saves_feasibility_date(user_client, db):
    c = _customer(db)
    p = Proposal(customer_id=c.id, request_memo="메모")
    db.add(p)
    db.commit()
    base = {"_rev": rev_of(p), "request_memo": "메모"}
    r = user_client.post(f"/proposals/{p.id}/target", data={**base, "feasibility_done_on": "2027-03-31"}, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    assert db.get(Proposal, p.id).feasibility_done_on == date(2027, 3, 31)
    assert "사업성 검토 완료일" in user_client.get(f"/proposals/{p.id}").text
    r = user_client.post(f"/proposals/{p.id}/target", data={"_rev": rev_of(db.get(Proposal, p.id)), "request_memo": "메모", "feasibility_done_on": "3월말"}, follow_redirects=False)
    assert r.status_code == 400 and "2027-03-31 처럼" in r.text
    r = user_client.post(f"/proposals/{p.id}/target", data={"_rev": rev_of(db.get(Proposal, p.id)), "request_memo": "메모 고침"}, follow_redirects=False)
    db.expire_all()
    assert r.status_code == 303 and db.get(Proposal, p.id).feasibility_done_on == date(2027, 3, 31)  # 칸이 오지 않으면 그대로


def test_migration_adds_goal_columns(tmp_path):
    """옛 DB(새 칸 없음)를 켜면 칸이 자동으로 붙는다."""
    import sqlite3

    from sqlalchemy import create_engine, inspect

    from app import migrate
    from app.models import Base

    path = tmp_path / "old.db"
    engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    engine.dispose()
    con = sqlite3.connect(path)
    try:
        for col in ("won_approved_on", "won_amount", "won_approval_ref", "joint_win", "joint_with"):
            con.execute(f"ALTER TABLE opportunities DROP COLUMN {col}")
        con.execute("ALTER TABLE proposals DROP COLUMN feasibility_done_on")
        con.commit()
    finally:
        con.close()
    engine = create_engine(f"sqlite:///{path}")
    try:
        added = migrate.add_missing_columns(engine, path)
        assert {"opportunities.won_approved_on", "opportunities.joint_win", "proposals.feasibility_done_on"} <= set(added)
        cols = {c["name"] for c in inspect(engine).get_columns("opportunities")}
        assert {"won_approved_on", "won_amount", "won_approval_ref", "joint_win", "joint_with"} <= cols
    finally:
        engine.dispose()
