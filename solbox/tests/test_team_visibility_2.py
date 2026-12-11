"""팀 보기 범위 점검 고침 (2026-12-11): 다른 팀 계획 항목·숨은 연결 지키기·보는 사람 기준 건수·정렬 점검 주소·니즈의 나온 곳·
지식 사본의 팀 표시 (AI 가 읽는 지식은 팀 간 공유하고 출처의 팀을 밝힌다). 기본 세상은 tests/test_team_visibility.py 의 `_world`."""
from datetime import date, datetime
from html.parser import HTMLParser

from app import opportunities as opps, relations, visibility
from app.knowledge import KnowledgeMirror
from app.models import Activity, Customer, CustomerNeed, Initiative, Opportunity, OpportunityStageChange, Project, Report, ReportPlanItem, User
from tests.test_team_visibility import _login, _world


class _Form(HTMLParser):
    """화면의 POST 폼이 지금 보내는 값 (체크된 칸·고른 값·글 칸)."""

    def __init__(self, action: str):
        super().__init__()
        self.action, self.inside, self.data, self.textarea, self.select = action, False, [], None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form" and (a.get("method") or "").lower() == "post" and (a.get("action") or "").split("?")[0] == self.action:
            self.inside = True
        if not self.inside:
            return
        if tag == "input" and a.get("name"):
            kind = a.get("type", "text")
            if kind in ("checkbox", "radio"):
                if "checked" in a:
                    self.data.append((a["name"], a.get("value", "on")))
            elif kind not in ("submit", "button", "file"):
                self.data.append((a["name"], a.get("value") or ""))
        elif tag == "textarea" and a.get("name"):
            self.textarea = a["name"]
            self.data.append((self.textarea, ""))
        elif tag == "select" and a.get("name"):
            self.select = a["name"]
        elif tag == "option" and self.select and "selected" in a:
            self.data.append((self.select, a.get("value", "")))

    def handle_endtag(self, tag):
        if tag == "form":
            self.inside = False
        elif tag == "textarea":
            self.textarea = None
        elif tag == "select":
            self.select = None

    def handle_data(self, d):
        if self.textarea:
            name, value = self.data[-1]
            self.data[-1] = (name, value + d)


def _form_of(html: str, action: str) -> dict[str, list[str]]:
    f = _Form(action)
    f.feed(html)
    out: dict[str, list[str]] = {}
    for name, value in f.data:
        out.setdefault(name, []).append(value)
    assert out, f"폼을 찾지 못했어요: {action}"
    return out


def _as(db, user) -> None:
    db.info[visibility.VIEWER_KEY] = visibility.viewer_of(db.get(User, user.id))


# ---- 1. 다른 팀 업무 보고의 계획 항목 ----

def test_other_team_plan_item_is_hidden_and_page_works(app, db):
    w = _world(app, db)
    r = Report(unit="week", period_start=date(2026, 11, 30), period_end=date(2026, 12, 6), status="confirmed", team_id=w["b"].id)
    db.add(r)
    db.commit()
    db.add(ReportPlanItem(report_id=r.id, position=0, task="B팀계획항목", customer_id=w["cust"].id,
                          opportunity_id=w["B"]["opportunity"].id, project_id=w["B"]["project"].id))
    db.commit()
    kim = _login(app, "kim")
    resp = kim.get(f"/customers/{w['cust'].id}")
    assert resp.status_code == 200 and "B팀계획항목" not in resp.text
    # 같은 팀은 본다
    assert "B팀계획항목" in _login(app, "park").get(f"/customers/{w['cust'].id}").text
    _as(db, w["kim"])
    assert visibility.visible_ids(db, ReportPlanItem, [1], visibility.current(db)) == set()
    groups = relations.related(db, db.get(Customer, w["cust"].id))
    assert all(g.target_type != "report_item" for g in groups)


def test_describe_survives_missing_report(app, db):
    """보고를 읽지 못한 계획 항목이 와도 화면 글을 만들다 멈추지 않는다."""
    item = ReportPlanItem(id=1, report_id=99, position=0, task="떠 있는 항목")
    out = relations._describe(db, "report_item", [item], "customer")
    assert out[1].note == ""


# ---- 2·7. 연결 목록을 통째로 바꾸는 폼 ----

def test_saving_activity_keeps_links_i_cannot_see(app, db):
    w = _world(app, db)
    act = db.get(Activity, w["open"].id)  # 팀이 정해지지 않은 활동 기록 (모두가 본다)
    act.opportunities = [db.get(Opportunity, w["B"]["opportunity"].id)]
    act.projects = [db.get(Project, w["B"]["project"].id)]
    db.commit()
    kim = _login(app, "kim")
    html = kim.get(f"/activities/{act.id}/edit").text
    assert "B팀기회" not in html  # 폼에는 볼 수 있는 연결만
    data = _form_of(html, f"/activities/{act.id}")
    data["opportunity_ids"] = [str(w["A"]["opportunity"].id)]  # 내 팀 영업기회를 더한다
    r = kim.post(f"/activities/{act.id}", data=data, follow_redirects=False)
    assert r.status_code == 303, r.text[:500]
    db.expire_all()
    a = db.get(Activity, act.id)
    assert sorted(o.name for o in a.opportunities) == ["A팀기회", "B팀기회"]
    assert [p.name for p in a.projects] == ["B팀프로젝트"]


def test_activity_cannot_link_to_other_team_record_by_number(app, db):
    w = _world(app, db)
    kim = _login(app, "kim")
    act = w["A"]["activity"]
    data = _form_of(kim.get(f"/activities/{act.id}/edit").text, f"/activities/{act.id}")
    data["opportunity_ids"] = [str(w["B"]["opportunity"].id), str(w["A"]["opportunity"].id)]
    data["project_ids"] = [str(w["B"]["project"].id)]
    assert kim.post(f"/activities/{act.id}", data=data, follow_redirects=False).status_code == 303
    db.expire_all()
    a = db.get(Activity, act.id)
    assert [o.name for o in a.opportunities] == ["A팀기회"] and a.projects == []


def test_saving_initiative_keeps_links_i_cannot_see(app, db):
    w = _world(app, db)
    item = Initiative(title="공용과제", created_by_id=w["choi"].id)
    item.opportunities = [db.get(Opportunity, w["B"]["opportunity"].id), db.get(Opportunity, w["A"]["opportunity"].id)]
    item.projects = [db.get(Project, w["B"]["project"].id)]
    db.add(item)
    db.commit()
    kim = _login(app, "kim")
    html = kim.get(f"/initiatives/{item.id}/edit").text
    assert "B팀기회" not in html
    data = _form_of(html, f"/initiatives/{item.id}")
    data["opportunity_ids"] = []  # 내 팀 영업기회는 뺀다
    r = kim.post(f"/initiatives/{item.id}", data=data, follow_redirects=False)
    assert r.status_code == 303, r.text[:500]
    db.expire_all()
    got = db.get(Initiative, item.id)
    assert [o.name for o in got.opportunities] == ["B팀기회"] and [p.name for p in got.projects] == ["B팀프로젝트"]


def test_relink_without_viewer_is_plain_replace(app, db):
    w = _world(app, db)
    admin = User(username="boss", name="boss", role="admin", password_hash="x")
    b_opp, a_opp = db.get(Opportunity, w["B"]["opportunity"].id), db.get(Opportunity, w["A"]["opportunity"].id)
    assert visibility.relink(db, admin, [b_opp], [a_opp]) == [a_opp]
    assert visibility.relink(db, db.get(User, w["kim"].id), [b_opp], [a_opp]) == [a_opp, b_opp]


# ---- 3. 보는 사람 기준 건수 ----

def test_related_and_list_counts_are_for_the_viewer(app, db):
    w = _world(app, db)
    cust = db.get(Customer, w["cust"].id)
    assert relations.link_counts(db, "customer", [cust.id], "R2", "project") == {cust.id: 2}  # 거르지 않는 세션은 전부
    _as(db, w["kim"])
    assert relations.link_counts(db, "customer", [cust.id], "R2", "project") == {cust.id: 1}
    assert relations.link_counts(db, "customer", [cust.id], "R12", "proposal") == {cust.id: 1}
    groups = {g.target_type: g for g in relations.related(db, cust) if not g.derived}
    for code in ("opportunity", "project", "proposal", "activity"):
        assert groups[code].total == len(groups[code].items) == 1, code
    db.info.pop(visibility.VIEWER_KEY)
    kim = _login(app, "kim")
    html = kim.get(f"/customers/{cust.id}").text
    assert "외 1건" not in html
    row = kim.get("/customers").text
    assert "프로젝트 2" not in row and "제안 2" not in row


def test_week_moves_count_only_visible_opportunities(app, db):
    w = _world(app, db)
    for key in ("A", "B"):
        db.add(OpportunityStageChange(opportunity_id=w[key]["opportunity"].id, from_stage="", to_stage="lead", changed_at=datetime.now()))
    db.commit()
    assert opps.week_moves(db, date.today())["lead"]["in"] == 2
    _as(db, w["kim"])
    assert opps.week_moves(db, date.today())["lead"]["in"] == 1


# ---- 5. 정렬 점검 주소 ----

def test_alignment_urls_of_other_team_record_are_404(app, db):
    w = _world(app, db)
    kim = _login(app, "kim")
    assert kim.post(f"/alignment/opportunity/{w['B']['opportunity'].id}/check", follow_redirects=False).status_code == 404
    assert kim.get(f"/alignment/opportunity/{w['B']['opportunity'].id}/progress").status_code == 404
    assert kim.post(f"/alignment/opportunity/{w['A']['opportunity'].id}/check", follow_redirects=False).status_code != 404


# ---- 6. 니즈의 나온 곳 ----

def test_need_from_hidden_activity_says_other_team(app, db):
    w = _world(app, db)
    need = CustomerNeed(position=0, customer_id=w["cust"].id, content="B팀회의니즈", activity_id=w["B"]["activity"].id, created_by_id=w["park"].id)
    direct = CustomerNeed(position=0, customer_id=w["cust"].id, content="직접적은니즈", created_by_id=w["park"].id)
    db.add_all([need, direct])
    db.commit()
    kim = _login(app, "kim")
    html = kim.get(f"/customers/{w['cust'].id}").text
    assert "다른 팀 활동 기록" in html and "B팀미팅" not in html
    assert "다른 팀 활동 기록" in kim.get(f"/needs/{need.id}").text
    listing = kim.get("/needs").text
    assert "다른 팀 활동 기록" in listing and "직접 입력" in listing
    assert "다른 팀 활동 기록" not in _login(app, "park").get(f"/needs/{need.id}").text


# ---- 4. 지식 사본(AI 가 읽는 글)은 팀 간 공유하고 출처의 팀을 적는다 ----

def test_mirror_names_the_team_of_team_records(app, db, tmp_path):
    w = _world(app, db)
    m = KnowledgeMirror(tmp_path / "k")
    text = m.render_text(db.get(Customer, w["cust"].id))
    b_opp = w["B"]["opportunity"]
    assert f"B팀기회 (opportunities/{b_opp.id}.md, B팀)" in text  # 본문 줄
    assert ", B팀)" in text.split("## 연결")[1]  # "## 연결" 줄도
    assert "B팀프로젝트" in text and "A팀기회" in text  # 거르지 않는다 (팀 간 공유)
    opp_text = m.render_text(db.get(Opportunity, b_opp.id))
    assert "- 팀: B팀" in opp_text
    assert "- 팀:" not in m.render_text(db.get(Activity, w["open"].id))  # 팀이 정해지지 않은 기록은 줄이 없다
    assert "- 팀: A팀" in m.render_text(db.get(Activity, w["A"]["activity"].id))


def test_cowork_context_shows_team_of_sources(app, db, tmp_path):
    from app import cowork, cowork_items

    w = _world(app, db)
    ctx = cowork.build_context(db, KnowledgeMirror(tmp_path / "k"), db.get(Customer, w["cust"].id))
    assert "B팀기회" in ctx.record and ", B팀)" in ctx.record
    need = CustomerNeed(position=0, customer_id=w["cust"].id, content="니즈", activity_id=w["B"]["activity"].id, opportunity_id=w["B"]["opportunity"].id)
    db.add(need)
    db.commit()
    text = cowork_items.need_text(db, need)
    assert "B팀기회 (B팀)" in text and "B팀미팅 (B팀)" in text
