"""다섯 번째 채점에서 걸린 홈·메뉴·목표 진척·영업기회 목록의 말과 동작 (2027-01-01). 이름은 모두 지어낸 것이다."""
import re
from datetime import date, timedelta

from app import goals, ontology
from app.models import Activity, FollowUp, Intake, Opportunity, Solution
from app.next_step import FINISH_AND_NEXT
from tests.conftest import fu_rows
from tests.test_home_lists_flow import TODAY, _add, _blue, _cust, _kim, _now, _part, _today
from tests.test_team_visibility import _login, _world


def _won(page):
    return _part(page, "h-won")


def test_taking_late_work_says_when_it_was_due(user_client, db):
    """날짜가 있는 일을 받으면 "언제 할지 적어요" 라고 하지 않는다 (지난 날도). 받고 바로 끝내면 되돌리기는 하나다."""
    late, a = date.today() - timedelta(days=7), None
    a = _add(db, Activity(raw_text="x", title="회의", follow_ups=fu_rows(("자료 보내기", "", late.isoformat(), False), ("언젠가", "", "", False))))
    fid, undated = (f.id for f in a.follow_ups)
    for referer in ("/?rows=all", f"/activities/{a.id}", "/follow-ups?view=none"):
        db.expire_all()
        a.follow_ups[0].owner, a.follow_ups[0].owner_user_id, a.follow_ups[0].done = "", None, False
        db.commit()
        r = user_client.post("/follow-ups/bulk", data={"ids": [fid], "action": "mine", "unowned": "1"}, headers={"referer": "http://testserver" + referer}, follow_redirects=False)
        page = user_client.get(r.headers["location"]).text
        assert f"내 담당으로 받았어요. {late.month}월 {late.day}일까지였어요." in page and "언제 할지" not in page, referer
        r = user_client.post(f"/follow-ups/{fid}/toggle", headers={"referer": "http://testserver" + r.headers["location"]}, follow_redirects=False)
        assert "fu_taken" not in r.headers["location"] and "notice=" not in r.headers["location"]
        page = user_client.get(r.headers["location"]).text
        assert 'value="unmine"' not in page and "내 담당으로 받았어요" not in page and ">되돌리기</button>" in page, referer  # 남는 것은 "끝냈어요"의 되돌리기뿐
    r = user_client.post("/follow-ups/bulk", data={"ids": [undated], "action": "mine", "unowned": "1"}, headers={"referer": "http://testserver/?rows=all"}, follow_redirects=False)
    assert "언제 할지 적어요." in user_client.get(r.headers["location"]).text  # 날짜가 없을 때만


def test_late_filter_tells_about_late_follow_ups(app, db):
    """"날짜 지남" 아래의 한 줄: 볼 수 있는 것만 세고, 담당 고르기를 따라가고, 누른 목록의 건수와 같다."""
    w = _world(app, db)
    for key in ("A", "B"):
        w[key]["follow_up"].due = date.today() - timedelta(days=3)
        w[key]["opportunity"].expected_close = date.today() - timedelta(days=3)
    w["A"]["activity"].follow_ups.append(FollowUp(position=1, task="내 일", due=date.today() - timedelta(days=1), owner_user_id=w["kim"].id, owner="kim"))
    w["A"]["activity"].follow_ups.append(FollowUp(position=2, task="끝낸 일", due=date.today() - timedelta(days=1), done=True))
    db.commit()
    c = _login(app, "kim")
    for query, n, view in (("", 2, "all"), ("&who=mine", 1, "mine"), ("&who=team", 2, "team"), ("&view=board", 2, "all")):
        page = c.get(f"/opportunities?stale=late{query}").text
        href = f"/follow-ups?view={view}&amp;status=overdue"
        assert f'<a href="{href}">활동 기록의 지난 할 일 {n}건도 있어요</a> 영업기회가 아니라 회의에서 정한 할 일이에요</p>' in page, query
        listed = c.get(href.replace("&amp;", "&")).text
        assert listed.count('data-fu="') == n or listed.count("fu todo") == n, query
        assert "B팀할일" not in listed
    for url in ("/opportunities", "/opportunities?stale=none", "/opportunities?stale=late&q=A팀"):  # 거르지 않았거나 다른 것으로 더 좁혔으면 말하지 않는다
        assert "fu-late-too" not in c.get(url).text, url


def test_home_says_why_this_years_wins_are_zero(user_client, db, monkeypatch):
    _today(monkeypatch)
    _add(db, Solution(name="가상 솔루션"))
    assert "올해 결재된 수주가 아직 없어요</p>" in _won(user_client.get("/").text)
    c = _cust(db)
    o = _add(db, Opportunity(name="가 건", customer_id=c.id, stage="won", won_amount=100_000_000))
    page = user_client.get("/").text
    assert f'결재일을 적어야 올해 수주에 들어가요<br><a href="/opportunities/{o.id}?do=win#next-step" aria-label="결재일 적기: 가 건">가 건 결재일 적기</a>' in _won(page) and "아직 없어요" not in _won(page)
    o.won_approved_on, o.won_amount = TODAY, None
    db.commit()
    assert "금액이 빠진 수주 1건이 0원으로 들어갔어요<br><a" in _won(page := user_client.get("/").text) and ">가 건 수주 금액 적기</a>" in page
    o.won_amount = 50_000_000
    db.commit()
    assert "won-why" not in _won(user_client.get("/").text)
    o.stage = "negotiating"
    db.commit()
    assert "수주가 아닌데 실적에 든 것 1건<br><a" in _won(user_client.get("/").text)


def test_last_guide_step_is_called_what_its_button_is_called(user_client, db, monkeypatch):
    """같은 일을 두 이름으로 부르지 않는다: 진행 중이면 "수주로 바꾸기", 수주로 바꿨는데 결재일이 없으면 올해 수주 아래와 같은 "결재일 적기"로 그 건을 연다."""
    _today(monkeypatch)
    o = _add(db, Opportunity(name="가 건", customer_id=_cust(db).id, stage="negotiating", created_by_id=_kim(db).id))
    guide = _part(user_client.get("/").text, "h-guide")
    assert "<b>수주로 바꾸기</b>" in guide and "결재일 적기" not in guide
    o.stage = "won"
    db.commit()
    guide = _part(user_client.get("/").text, "h-guide")
    assert f'<a href="/opportunities/{o.id}?do=win#next-step"><b>결재일 적기</b></a>' in guide and "수주로 바꾸기" not in guide


def test_failed_upload_is_not_a_finished_step(user_client, db, monkeypatch):
    """올린 파일을 정리하지 못했으면 "자료 올리기"에 ✓ 하지 않고 다시 올리라고 말한다."""
    _today(monkeypatch)
    it = _add(db, Intake(note="소개서", status="failed", created_by_id=_kim(db).id))
    assert "지난번 파일은 정리하지 못했어요. 다시 올려 주세요." in user_client.get("/").text  # 막 설치한 서버
    _cust(db)
    page = user_client.get("/").text
    guide = _part(page, "h-guide")
    assert "✓" not in guide and "지난번 파일은 정리하지 못했어요" in guide and _blue(page) == ["자료 올리기"]
    it.status = "ready"
    db.commit()
    guide = _part(user_client.get("/").text, "h-guide")
    assert "✓" in guide and "지난번 파일은" not in guide


def test_button_that_opens_a_form_says_so(user_client, db, monkeypatch):
    """바로 끝나는 할 일은 "끝냈어요", 칸이 열리는 영업기회는 "끝내고 다음 할 일 적기". 홈의 맨 위, 줄, 상세의 띠와 편 폼이 같은 말이다."""
    _today(monkeypatch)
    me = _kim(db)
    o = _add(db, Opportunity(name="가 건", customer_id=_cust(db).id, stage="proposing", owner_user_id=me.id, next_step="전화하기", next_step_due=TODAY - timedelta(days=3)))
    assert _blue(user_client.get("/").text) == [FINISH_AND_NEXT]
    for query in ("", "?do=done"):
        page = user_client.get(f"/opportunities/{o.id}{query}").text
        assert f">{FINISH_AND_NEXT}</summary>" in page and ">끝냈어요</summary>" not in page, query
    a = _add(db, Activity(raw_text="x", title="회의", follow_ups=fu_rows(("자료 보내기", me.name, (TODAY - timedelta(days=9)).isoformat(), False))))
    a.follow_ups[0].owner_user_id = me.id
    db.commit()
    page = user_client.get("/").text
    assert _blue(page) == ["끝냈어요"] and f">{FINISH_AND_NEXT}</a>" in page


def test_first_guide_checks_uploads_only(user_client, db, monkeypatch):
    """기록이나 솔루션부터 만든 사람에게 "자료 올리기"를 끝냈다고 하지 않고, 다음 단계를 권한다."""
    _today(monkeypatch)
    _cust(db)
    page = user_client.get("/").text
    assert _blue(page) == ["자료 올리기"] and '<a class="guide-nofile" href="/solutions/new">파일 없이 시작하기</a>' in page
    _add(db, Solution(name="손으로 적은 솔루션", created_by_id=_kim(db).id))
    page = user_client.get("/").text
    guide = _part(page, "h-guide")
    assert "끝냈어요" not in guide and "파일 없이 시작하기" not in guide and _blue(page) == ["제안 만들기"] and "다음은 제안 만들기예요" in _now(page)


def test_menu_tells_the_two_apart(user_client):
    page = user_client.get("/").text
    for path, say in (("/opportunities", "수주까지"), ("/projects", "수주한 뒤의 일")):
        links = re.findall(rf'<a href="{path}"[^>]*>.*?</a>', page, re.S)
        assert [x for x in links if f'<small class="nav-say">{say}</small>' in x], path
    assert set(ontology.NAV_SAYS) <= {i.path for i in ontology.NAV_ITEMS}


def test_goal_rules_use_the_stage_name_and_last_year_shows_numbers(user_client, db, monkeypatch):
    assert "박스 등록" not in "".join(ontology.GOAL_METRIC_RULES.values()) and ontology.STAGES["boxed"] in ontology.GOAL_METRIC_RULES["discovery"]
    _today(monkeypatch)
    c = _cust(db)
    assert 'href="/goals?year=2026"' not in user_client.get("/goals").text  # 지난해 실적이 없으면 길도 없다
    _add(db, Opportunity(name="지난해 건", customer_id=c.id, stage="won", won_amount=230_000_000, won_approved_on=date(2026, 11, 3), joint_win=True),
         Opportunity(name="결재일 없는 건", customer_id=c.id, stage="won"))
    assert 'href="/goals?year=2026">2026년</a>' in user_client.get("/goals").text
    page = user_client.get("/goals?year=2026").text
    assert "2억 3천만 원" in page and "지난해 건" in page and "progressbar" not in page and "결재일 없는 건" not in page and "실적만 보여요." in page
    data = goals.progress(db, 2026, TODAY)
    assert data["results"] and {m.code: m.count for m in data["metrics"]} == {"discovery": 0, "proposal": 0, "won": 1, "joint": 1}
    assert goals.progress(db, 2028, TODAY) is None
