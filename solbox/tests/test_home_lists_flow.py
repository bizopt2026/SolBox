"""직관성 개선 PR 2 와 새 모양 (2027-01-01): 홈(처음 안내·지금 할 일 하나·그다음 할 일·올해 수주·만들던 것)과 제안·영업기회 목록의 "다음 할 일".
숫자가 목표 진척과 같은지, 볼 수 없는 기록이 새지 않는지, 예전 주소·걸러 보기, 질의 수, DB 칸을 더한 뒤에도 옛 앱이 여는지."""
import re
import sqlite3
from datetime import date, datetime, timedelta

from sqlalchemy import event, inspect, select

from app import goals, migrate, money, next_step, ontology, today_work
from app.db import Base, make_engine
from app.models import Activity, Customer, FollowUp, Intake, Opportunity, Project, Proposal, User
from app.routers import home as home_mod
from app.routers._common import next_href
from tests.conftest import fu_rows, make_user
from tests.test_team_visibility import _login, _world

TODAY = date(2027, 4, 1)


def _today(monkeypatch, day=TODAY):
    monkeypatch.setattr(home_mod, "today", lambda: day)


def _kim(db):
    return db.scalar(select(User).where(User.username == "kim"))


def _cust(db, name="한빛물류"):
    c = Customer(name=name)
    db.add(c)
    db.commit()
    return c


def _add(db, *rows):
    db.add_all(rows)
    db.commit()
    return rows[0]


def _part(page, hid):
    return page.split(f'id="{hid}"', 1)[1].split("</section>", 1)[0]


def _now(page):
    """맨 위 "지금 할 일"."""
    return page.split('id="do-now"', 1)[1].split("</section>", 1)[0]


def _count(app, fn):
    n = []
    hook = lambda *a, **k: n.append(1)  # noqa: E731
    event.listen(app.state.engine, "before_cursor_execute", hook)
    try:
        fn()
    finally:
        event.remove(app.state.engine, "before_cursor_execute", hook)
    return len(n)


# ---- 올해 수주 ----

def test_results_use_the_goal_screen_numbers(user_client, db, monkeypatch):
    """홈의 수주·공동 수주는 목표 진척(goals.progress)의 값 그대로이고, 결재일을 적으면 바로 바뀐다."""
    _today(monkeypatch)
    c = _cust(db)
    o = _add(db, Opportunity(name="가 건", customer_id=c.id, stage="won", won_amount=1_500_000_000, joint_win=True),
             Opportunity(name="나 건", customer_id=c.id, stage="won", won_approved_on=date(2027, 3, 2), won_amount=300_000_000),
             Proposal(title="기획", customer_id=c.id, feasibility_done_on=date(2027, 2, 1)))
    page = user_client.get("/").text
    assert "3억" in _part(page, "h-won") and "내가 볼 수 있는" not in _part(page, "h-won") and "공동 수주" not in _part(page, "h-won")
    assert '결재일을 적어야 올해 수주에 들어가요<br><a href="/opportunities/' in _part(page, "h-won") and "고쳐야 셀 수 있는" not in page  # 결재일이 빈 수주: 까닭과 그 칸을 여는 버튼
    o.won_approved_on = date(2027, 3, 30)
    db.commit()
    page = user_client.get("/").text
    m = {x.code: x for x in goals.progress(db, 2027, TODAY)["metrics"]}
    assert m["won"].done == 1_800_000_000 and m["won"].count == 2 and m["joint"].count == 1
    assert money.format_amount(m["won"].done) in _part(page, "h-won") and "2건 · 공동 수주 1건" in _part(page, "h-won")
    assert "won-why" not in page
    assert 'href="/goals?year=2027#goal-won"' in page and 'id="goal-won"' in user_client.get("/goals?year=2027").text


def test_progress_only_picks_metrics_without_changing_them(db):
    c = _cust(db)
    _add(db, Opportunity(name="가 건", customer_id=c.id, stage="won", won_approved_on=date(2027, 3, 2), won_amount=100, joint_win=True))
    full = {m.code: (m.done, m.count, len(m.gaps)) for m in goals.progress(db, 2027, TODAY)["metrics"]}
    some = {m.code: (m.done, m.count, len(m.gaps)) for m in goals.progress(db, 2027, TODAY, home_mod.GOAL_METRICS_SHOWN)["metrics"]}
    assert set(some) == set(home_mod.GOAL_METRICS_SHOWN) and all(full[k] == v for k, v in some.items())


def test_results_hide_a_target_that_is_being_reset(user_client, db, monkeypatch):
    """목표 값을 다시 정하는 중인 지표(목표 진척의 `Metric.pending`)는 홈도 목표 값·%·막대 없이. 그 표시가 없는 판에서도 홈은 열린다."""
    _today(monkeypatch)
    _cust(db)
    real = goals.progress
    target, again = money.format_amount(ontology.GOAL_TARGETS[2027]["won"][0]), [True]

    def marked(*a, **k):
        data = real(*a, **k)
        for m in data["metrics"]:
            m.pending = again[0] and m.code == "won"
        return data
    monkeypatch.setattr(goals, "progress", marked)
    page = user_client.get("/").text
    won = _part(page, "h-won")
    assert "목표 재설정 중" in won and "%" not in won and "progressbar" not in won and target not in page
    again[0] = False
    won = _part(user_client.get("/").text, "h-won")
    assert "progressbar" in won and target in won and "재설정" not in won


def test_whose_records_are_counted_is_said_on_the_goal_page(user_client, admin_client, db):
    """누구의 기록을 셌는지는 홈이 아니라 목표 화면에 (모양 규칙 7-9 가)."""
    _cust(db)
    assert all("기록 기준" not in _part(c.get("/").text, "h-won") and "기록" in c.get("/goals").text for c in (user_client, admin_client))


# ---- 보기 범위 ----

def test_other_teams_records_leak_nowhere_on_home(app, db, monkeypatch):
    """B팀의 영업기회·후속 조치·제안·수주는 A팀 사람의 홈에 이름도 건수도 금액도 없다."""
    _today(monkeypatch)
    w = _world(app, db)
    b, a = w["B"], w["A"]
    for side, amount in ((b, 7_700_000_000), (a, 100_000_000)):
        side["follow_up"].due = TODAY - timedelta(days=1)
        side["opportunity"].next_step, side["opportunity"].next_step_due = "전화하기", TODAY
        db.add(Opportunity(name=f"수주 {amount}", customer_id=w["cust"].id, owner_user_id=side["opportunity"].owner_user_id, created_by_id=side["opportunity"].created_by_id,
                           stage="won", won_approved_on=TODAY, won_amount=amount))
    db.commit()
    kim = _login(app, "kim")
    for url in ("/", "/?fu=mine", "/?rows=all", "/?opp=team", "/?opp=all"):
        page = kim.get(url).text
        assert not [x for x in ("B팀미팅", "B팀할일", "B팀기회", "B팀제안", "B팀프로젝트", "77억", "78억") if x in page], url
    page = kim.get("/?opp=all").text
    assert "A팀할일" in page and "A팀기회" in page and re.search(r"전체<b>2</b>", page)
    page = kim.get("/").text
    assert ">1억 원</a>" in _part(page, "h-won") and "모두 보기" in _part(page, "h-open") and re.search(r"1건</", _part(page, "h-open"))
    boss = make_user(db, "boss", role="admin")
    boss_client = _login(app, boss.username)
    page = boss_client.get("/?opp=all").text
    assert "B팀할일" in page and "78억" in _part(boss_client.get("/").text, "h-won") and re.search(r"전체<b>4</b>", page)


def test_lists_leave_out_other_teams_and_their_links(app, db):
    """목록의 다음 할 일은 볼 수 없는 기록에 이어진 자리를 말하지 않는다: 내 제안이 다른 팀 영업기회에 이어져 있어도 그 이름·주소가 없다."""
    w = _world(app, db)
    hidden = w["B"]["opportunity"]
    p = _add(db, Proposal(title="이어진 제안", customer_id=w["cust"].id, created_by_id=w["kim"].id, opportunity_id=hidden.id, status="deck"))
    kim = _login(app, "kim")
    page = kim.get("/proposals").text
    row = page.split(f'href="/proposals/{p.id}" class="row-title"', 1)[1].split("</tr>", 1)[0]
    assert f"/opportunities/{hidden.id}" not in row and "B팀" not in page
    for url in ("/opportunities", "/opportunities?view=board"):
        page = kim.get(url).text
        assert "A팀기회" in page and "B팀" not in page and f"/opportunities/{hidden.id}" not in page


def test_untitled_proposal_never_names_a_hidden_project(app, db):
    """제목이 빈 제안은 프로젝트 이름으로 짓는다. 그 프로젝트를 볼 수 없으면 대상 이름만 쓰고, 그 이름으로 찾아도 나오지 않는다."""
    w = _world(app, db)
    hidden, shown = w["B"]["project"], w["A"]["project"]
    _add(db, Proposal(title="", customer_id=w["cust"].id, created_by_id=w["kim"].id, project_id=hidden.id),
         Proposal(title="", customer_id=w["cust"].id, created_by_id=w["kim"].id, project_id=shown.id))
    kim = _login(app, "kim")
    for url in ("/", "/proposals"):
        page = kim.get(url).text
        assert "B팀프로젝트" not in page and "공용고객 제안" in page and "A팀프로젝트 제안" in page, url
    assert "공용고객 제안" not in kim.get("/proposals?q=B팀프로젝트").text.split("<tbody>")[-1]
    assert "A팀프로젝트 제안" in kim.get("/proposals?q=A팀프로젝트").text


def test_missing_next_step_leaves_the_cell_empty(app, db, monkeypatch):
    """규칙이 돌려주지 않은 번호(볼 수 없는 기록)는 칸을 비운다. 화면은 열린다."""
    _world(app, db)
    monkeypatch.setattr(next_step, "for_proposals", lambda *a, **k: {})
    monkeypatch.setattr(next_step, "for_opportunities", lambda *a, **k: {})
    kim = _login(app, "lee")
    for url, name in (("/", "A팀제안"), ("/proposals", "A팀제안"), ("/opportunities", "A팀기회"), ("/opportunities?view=board", "A팀기회")):
        r = kim.get(url)
        assert r.status_code == 200 and name in r.text, url
        assert 'class="next-link' not in re.sub(r'<a class="next-link next-text".*?</a>', "", r.text), url  # "할 일 적기" 는 규칙이 아니라 비어 있는 칸의 말


def test_pending_minutes_and_others_drafts_are_not_in_todo_or_continue(app, db, monkeypatch):
    """확인 전 회의록이 만들려는 후속 조치, 같은 팀 다른 사람이 만들던 제안·올린 파일은 할 일·만들던 것에 나오지 않는다."""
    _today(monkeypatch)
    w = _world(app, db)
    _add(db, Activity(raw_text="원문", title="확인 전 회의", created_by_id=w["lee"].id, team_id=w["a"].id, review_state="pending",
                      review_draft={"follow_ups": [{"task": "확인 전 할 일", "owner": "kim", "due": TODAY.isoformat()}]}),
         Intake(note="남의 묶음", status="ready", created_by_id=w["lee"].id))
    kim = _login(app, "kim")
    page = kim.get("/").text
    assert "확인 전 할 일" not in page and "남의 묶음" not in page and 'id="h-cont"' not in page  # A팀제안은 lee 가 만들던 것
    lee = _part(_login(app, "lee").get("/").text, "h-cont")
    assert "A팀제안" in lee and "남의 묶음" in lee and "B팀" not in lee


# ---- 오늘 할 일 ----

def test_one_row_per_opportunity_in_late_today_undated_order(user_client, db, monkeypatch):
    _today(monkeypatch)
    me, c = _kim(db), _cust(db)
    days = lambda n: TODAY + timedelta(days=n)  # noqa: E731
    kw = {"customer_id": c.id, "stage": "proposing", "owner_user_id": me.id, "created_at": datetime(2027, 3, 25)}
    a = Activity(raw_text="x", title="회의", date=TODAY, follow_ups=fu_rows(("늦은 조치", "", days(-5).isoformat(), False), ("오늘 조치", "", days(0).isoformat(), False)))
    _add(db, a, Opportunity(name="늦고 수주일도 지남", next_step="견적", next_step_due=days(-2), expected_close=days(-9), **kw),
         Opportunity(name="오늘 건", next_step="방문", next_step_due=days(0), **kw), Opportunity(name="빈 건", next_step="", **kw),
         Opportunity(name="다음 주 건", next_step="보고", next_step_due=days(7), **kw), Opportunity(name="먼 건", next_step="먼 일", next_step_due=days(40), **kw))
    page = user_client.get("/").text  # 기본은 내 것만: 담당 없는 후속 조치는 빠진다 (목록 밑에 몇 건인지만 말한다)
    assert "늦은 조치" not in page and "모두 보기 · 담당 없음 2" in page
    assert "견적" in _now(page) and "2일 지났어요" in _now(page) and 'class="nextstep warn"' in page and "견적" not in _part(page, "h-fu")  # 맨 위로 올라간 줄은 되풀이하지 않는다
    page = user_client.get("/?opp=all").text
    now, soon = _part(page, "h-fu"), _part(page, "h-soon")
    names = ("늦은 조치", "늦고 수주일도 지남", "오늘 건", "오늘 조치", "빈 건")
    places = [now.index(f">{n}") for n in names]  # 글이거나(후속 조치) 그 밑의 어디서 나온 일인지(영업기회)
    assert places == sorted(places)
    assert now.count("data-opp=") == 3 and "다음 주 건" in soon and "먼 건" not in page
    assert '<span class="count">5건</span>' in now.split("</h2>")[0]


def test_done_returns_and_can_be_undone(user_client, db, monkeypatch):
    _today(monkeypatch)
    a = _add(db, Activity(raw_text="x", title="회의", date=TODAY, follow_ups=fu_rows(("견적 보내기", "", TODAY.isoformat(), False))))
    fid = a.follow_ups[0].id
    r = user_client.post(f"/follow-ups/{fid}/toggle", headers={"referer": "http://testserver/"}, follow_redirects=False)
    page = user_client.get(r.headers["location"].split("#")[0]).text
    assert "다 했어요" in _now(page) and 'id="h-fu"' not in page and "되돌리기" in page
    db.expire_all()
    assert db.get(FollowUp, fid).done is True


def test_old_home_addresses_still_open(user_client, db):
    for url in ("/?rows=all", "/?opp=all&rows=all", "/?fu=mine", "/?fu=", "/?opp=mine", "/?opp=team", "/?opp=all", "/?fu=mine&opp=team", "/?opp=이상한값"):
        assert user_client.get(url).status_code == 200, url


# ---- 처음 안내 ----

def test_guide_closes_for_the_person_who_pressed(app, user_client, db):
    page = user_client.get("/").text
    assert "가진 파일부터 올려 주세요" in page and "처음 오셨나요?" not in page  # 막 설치한 빈 서버에는 올리기 하나
    _cust(db)
    page = user_client.get("/").text
    guide = _part(page, "h-guide")
    assert "처음 오셨나요?" in guide and 'action="/home/guide/close"' in guide and "가진 파일부터" not in page and "button primary" not in guide
    steps = ("자료 올리기", "솔루션 만들기", "영업기회로 관리하기", "수주로 바꾸기")  # 제안할 솔루션이 아직 없다
    assert [guide.index(x) for x in steps] == sorted(guide.index(x) for x in steps)
    for href in re.findall(r'href="([^"]+)"', guide):
        assert user_client.get(href).status_code == 200, href
    r = user_client.post("/home/guide/close", follow_redirects=False)
    assert r.status_code == 303 and "notice=guide_closed" in r.headers["location"]
    assert "처음 오셨나요?" not in user_client.get("/").text
    db.expire_all()
    first = _kim(db).guide_closed_at
    user_client.post("/home/guide/close")
    db.expire_all()
    assert first is not None and _kim(db).guide_closed_at == first
    make_user(db, "lee")
    assert "처음 오셨나요?" in _login(app, "lee").get("/").text  # 다른 사람에게는 그대로


def _main(page):
    return page.split("<main", 1)[1].split("</main>", 1)[0]


def _blue(page):
    """본문의 파란 버튼들의 글."""
    return [x.strip() for x in re.findall(r'<(?:a|button|summary)\b[^>]*class="[^"]*\bprimary\b[^"]*"[^>]*>(.*?)</(?:a|button|summary)>', _main(page), re.S)]


def test_empty_server_shows_one_card_with_one_thing_to_do(user_client, db):
    """막 설치한 홈: 네 단계가 수주까지 보이고, 누를 것은 1번의 파일 올리기(와 작은 링크)뿐이다."""
    page = user_client.get("/").text
    main = _main(page)
    assert _blue(page) == ["파일 올리기"] and "가진 파일부터 올려 주세요</h1>" in main and "이 순서로 하면 돼요" in main
    steps = ("자료 올리기", "제안 만들기", "영업기회로 관리하기", "수주로 바꾸기")
    assert [main.index(f"<b>{x}</b>") for x in steps] == sorted(main.index(f"<b>{x}</b>") for x in steps)
    assert set(re.findall(r'href="([^"]+)"', main)) == {"/intake/new", "/activities/new", "/solutions/new"} and ">파일 없이 시작하기</a>" in main
    for gone in ('id="h-fu"', 'id="h-won"', 'id="h-open"', "그 밖의 현황"):
        assert gone not in main, gone
    assert main.count("활동 기록 쓰기") == 1 and "회의 메모는 활동 기록에 적어요." in main and "솔루션 소개서를 올리면 AI가 정리해요." in main  # 회의 메모의 자리는 한 곳


def test_empty_server_leads_to_the_upload_that_is_waiting(user_client, db):
    it = _add(db, Intake(note="소개서", status="ready", created_by_id=_kim(db).id))
    page = user_client.get("/").text
    assert _blue(page) == ["AI 초안 확인하기"] and f'href="/intake/{it.id}"' in _main(page)
    assert '<p class="guide-did">파일을 올렸어요</p>' in _main(page) and "올린 파일의 AI 초안을 확인해 주세요" in _now(page)  # 끝낸 일은 끝냈다고 말한다
    it.status = "analyzing"
    db.commit()
    page = user_client.get("/").text
    assert _blue(page) == ["정리하는 모습 보기"] and "AI가 올린 파일을 정리하고 있어요" in _now(page)


def test_one_blue_button_and_the_first_work_on_top(user_client, db, monkeypatch):
    """할 일이 없으면 기록 쓰기가 파란색, 있으면 맨 위 "지금 할 일"의 버튼만 파란색이다. 그 아래는 다음 다섯 줄."""
    _today(monkeypatch)
    c = _cust(db)
    page = user_client.get("/").text
    assert _blue(page) == ["자료 올리기"] and "다음은 자료 올리기예요" in _now(page) and "only-side" in page  # 처음 안내가 열려 있고 할 일이 없으면 안내의 다음 단계
    user_client.post("/home/guide/close")
    page = user_client.get("/").text
    assert _blue(page) == ["활동 기록 쓰기"] and '<p class="ns-head">4월 1일 목요일</p>' in page and "오늘 할 일을 다 했어요" in _now(page) and "만난 고객이 있으면 기록해요" in _now(page)
    kw = {"customer_id": c.id, "stage": "proposing", "owner_user_id": _kim(db).id, "created_at": datetime(2027, 3, 25)}
    _add(db, *[Opportunity(name=f"건{i}", next_step="방문", next_step_due=TODAY, **kw) for i in range(7)])
    page = user_client.get("/").text
    assert _blue(page) == ["끝내고 다음 할 일 적기"] and "4월 1일 목요일 · 오늘까지" in _now(page) and page.count("<h1") == 1
    assert "그다음 할 일" in _part(page, "h-fu") and _part(page, "h-fu").count("data-opp=") == today_work.NEXT_SHOWN == 5
    more = re.search(r'<a href="([^"]+)">모두 보기</a>', _part(page, "h-fu"))[1]
    every = user_client.get(more).text
    assert more == "/?rows=all" and _part(every, "h-fu").count("data-opp=") == 7 and _blue(every) == []  # 보는 화면에는 큰 버튼이 없다


def test_many_late_works_are_counted_and_shown_oldest_first(user_client, db, monkeypatch):
    """많이 밀린 날: 맨 위는 가장 오래된 것 하나, 아래는 "밀린 일 n건"과 다섯 줄, 나머지 수."""
    _today(monkeypatch)
    c, me = _cust(db), _kim(db)
    kw = {"customer_id": c.id, "stage": "proposing", "owner_user_id": me.id, "created_at": datetime(2027, 3, 1)}
    _add(db, *[Opportunity(name=f"밀린{i}", next_step=f"일{i}", next_step_due=TODAY - timedelta(days=20 - i), **kw) for i in range(9)],
         Opportunity(name="오늘", next_step="오늘 일", next_step_due=TODAY, **kw))
    page = user_client.get("/").text
    card = _part(page, "h-fu")
    assert "일0" in _now(page) and "20일 지났어요" in _now(page) and "밀린 일 8건" in card and "오늘 일" not in card
    assert re.findall(r">(일\d)</a>", card) == [f"일{i}" for i in range(1, 6)] and '<a href="/?rows=all">모두 보기</a>' in card
    for o in db.scalars(select(Opportunity).where(Opportunity.next_step != "일0")):
        o.next_step_due, o.created_at = TODAY + timedelta(days=3), datetime(2027, 3, 31)  # 오래 조용한 건은 오늘 할 일이라 방금 만든 것으로
    db.commit()
    page = user_client.get("/").text
    assert "일0" in _now(page) and "곧 할 일" in _part(page, "h-fu") and _part(page, "h-fu").count("data-opp=") == today_work.SOON_SHOWN  # 오늘 것이 하나뿐이면 곧 할 일을 보인다


def test_a_finished_day_says_so_and_names_the_next(user_client, db, monkeypatch):
    _today(monkeypatch)
    c, me = _cust(db), _kim(db)
    _add(db, Opportunity(name="다음 건", customer_id=c.id, stage="proposing", owner_user_id=me.id, created_at=datetime(2027, 3, 25), next_step="방문하기", next_step_due=TODAY + timedelta(days=4)))
    assert _blue(user_client.get("/").text) == ["자료 올리기"]  # 처음 안내가 열려 있으면 안내의 지금 단계
    me.guide_closed_at = datetime.now()
    db.commit()
    page = user_client.get("/").text
    assert "오늘 할 일을 다 했어요" in _now(page) and "방문하기" in _now(page) and _blue(page) == ["활동 기록 쓰기"] and "곧 할 일" in _part(page, "h-fu")


def test_dates_are_words_and_amber_is_not_used_for_them():
    """"오늘", "2일 지남", "날짜 없음"은 알약이 아니라 글자다. 빨강은 지난 날에만, 주황은 확인이 필요한 것에만 (모양 규칙 2판)."""
    from tests.test_polish import _css
    css = _css()
    rule = re.search(r"\.todo-due \{([^}]*)\}", css)[1]
    assert "background" not in rule and "border" not in rule and ".todo-due.today" not in css
    assert ".todo-due.late { color: var(--bad); }" in css and "var(--warn" not in css.split(".todo-list .fu-task", 1)[1].split(".todo-foot", 1)[0]


def test_row_buttons_open_the_small_form_on_the_detail(user_client, db, monkeypatch):
    """적어 둔 할 일은 "끝내고 다음 할 일 적기", 비었으면 단계의 다음 일(협상 중이면 결과를 적는 화면): 긴 수정 화면이 아니라 상세의 띠에서 그 폼이 펴진다. 미루려는 사람은 그 안의 "날짜 바꾸기"로."""
    _today(monkeypatch)
    c, me = _cust(db), _kim(db)
    kw = {"customer_id": c.id, "stage": "proposing", "owner_user_id": me.id, "created_at": datetime(2027, 3, 25)}
    late = _add(db, Opportunity(name="늦은 건", next_step="전화하기", next_step_due=TODAY - timedelta(days=2), **kw))
    soon = _add(db, Opportunity(name="다음 건", next_step="방문하기", next_step_due=TODAY + timedelta(days=3), **kw))
    none = _add(db, Opportunity(name="빈 건", next_step="", **kw | {"stage": "negotiating"}))
    _add(db, Proposal(title="끝낸 제안", customer_id=c.id, opportunity_id=none.id, status="deck", created_by_id=me.id))
    card = _main(user_client.get("/?rows=all").text)
    for o, do, label in ((late, "done", "끝내고 다음 할 일 적기"), (soon, "done", "끝내고 다음 할 일 적기"), (none, "next", "")):
        href = rf"/opportunities/{o.id}\?do={do}#next-step" if label else rf"/opportunities/{o.id}/close\?to=won"
        assert re.search(rf'href="{href}"[^>]*>{label or "수주로 바꾸기"}</a>', card), o.name
        page = user_client.get(f"/opportunities/{o.id}?do={do}").text
        form = re.search(rf'<details class="ns-form" id="ns-{do}" open>.*?</details>', page, re.S)[0]
        assert 'name="next_step"' in form and (f'href="/opportunities/{o.id}?do=due#next-step"' in form) == (do == "done")
    assert 'name="next_step_due"' in re.search(r'<details class="ns-form" id="ns-due" open>.*?</details>', user_client.get(f"/opportunities/{late.id}?do=due").text, re.S)[0]


def test_guide_close_needs_login(client):
    r = client.post("/home/guide/close", follow_redirects=False)
    assert r.status_code in (303, 401, 403) and "guide_closed" not in r.headers.get("location", "")


# ---- 목록 ----

def test_opportunity_next_cell_shows_own_words_first(user_client, db):
    c = _cust(db)
    late = date.today() - timedelta(days=2)
    _add(db, Opportunity(name="적은 건", customer_id=c.id, stage="proposing", next_step="설명회 잡기", next_step_due=late),
         Opportunity(name="빈 건", customer_id=c.id, stage="negotiating", next_step=""))
    for url in ("/opportunities", "/opportunities?view=board"):
        page = user_client.get(url).text
        assert "설명회 잡기" in page and ('class="num due overdue"' in page if "board" in url else "2일 지남" in page) and ">할 일 적기</a>" in page, url
        assert "다음 할 일 2일 지남" not in page  # 칸이 말한 것은 배지로 되풀이하지 않는다
    page = user_client.get("/opportunities").text
    heads = re.findall(r"<th[^>]*>(.*?)</th>", page, re.S)
    assert ["단계" in h for h in heads].index(True) + 1 == ["다음 할 일" in h for h in heads].index(True)  # 단계 바로 옆


def test_next_href_never_downloads_from_a_list():
    deck = next_step.NextStep("done", "", "고객 반응 적기", "/proposals/3", next_step.Action("내려받기", "/proposals/3/deck"))
    told = next_step.NextStep("done", "", "고객 반응 적기", "/proposals/3", next_step.Action("내려받기", "/proposals/3/deck"), go=next_step.Action("고객 반응 적기", "/opportunities/5#rel-R6-activity"))
    assert next_href(told) == "/opportunities/5#rel-R6-activity"
    make = next_step.NextStep("propose", "", "제안 만들기", "/solutions/3", next_step.Action("제안 만들기", "/proposals/new?solution_id=3"))
    assert next_href(deck) == "/proposals/3" and next_href(make) == "/proposals/new?solution_id=3"


def test_folded_filter_opens_when_it_has_a_value(user_client, db):
    c = _cust(db)
    _add(db, Opportunity(name="건", customer_id=c.id, stage="proposing"))
    opened = lambda url: "open" in user_client.get(url).text.split('<details class="tool-more"')[1].split(">")[0]  # noqa: E731
    for base in ("/opportunities?", "/opportunities?view=board&"):
        assert not opened(base) and not opened(base + "who=mine") and not opened(base + "stale=1"), base
        assert opened(base + "ai=1") and opened(base + f"business_type={next(iter(ontology.BUSINESS_TYPES))}"), base


# ---- 질의 수 ----

def test_query_counts_do_not_grow_with_records(app, user_client, db):
    """기록이 천 건으로 늘어도 홈·목록의 질의 수는 그대로다. 보드는 카드를 모두 그리므로 500건마다 나눠 읽는 만큼만 는다."""
    me, c = _kim(db), _cust(db)

    def fill(n, tag):
        db.add_all([Opportunity(name=f"{tag}{i}", customer_id=c.id, owner_user_id=me.id, stage=("discovery", "proposing", "negotiating")[i % 3],
                                next_step="" if i % 2 else "전화", next_step_due=None if i % 2 else date.today() + timedelta(days=i % 20 - 5)) for i in range(n)])
        proj = Project(name=f"{tag}프로젝트", customer_id=c.id, created_by_id=me.id)
        db.add(proj)
        db.flush()
        db.add_all([Proposal(title="" if i % 2 else f"{tag}제안{i}", customer_id=c.id, created_by_id=me.id, project_id=proj.id if i % 2 else None) for i in range(n)])
        db.add(Activity(raw_text="x", title=tag, date=date.today(), follow_ups=[FollowUp(position=i, task=f"일{i}", due=date.today()) for i in range(n)]))
        db.commit()
    urls = ("/", "/opportunities", "/proposals", "/opportunities?view=board")
    fill(60, "처음")  # 한 쪽(50줄)을 넘게
    measure = lambda: {u: _count(app, lambda: user_client.get(u)) for u in urls}  # noqa: E731
    measure()
    small = measure()
    fill(1000, "더")
    large = measure()
    for u in urls[:3]:
        assert large[u] <= small[u] + 3, (u, small, large)  # 번호를 500개씩 나눠 읽는 자리의 몫 (줄마다 늘지 않는다)
    assert large[urls[3]] <= small[urls[3]] + 12, (small, large)


# ---- DB: 칸 하나를 더해도 옛 앱(#85)이 그대로 연다 ----

def test_guide_column_is_optional_for_the_old_app(app, db):
    """새 칸은 비어도 되고 기본값이 필요 없다: 이 칸을 모르는 옛 앱의 INSERT·SELECT·UPDATE 가 그대로 된다 (되돌린 뒤에도 DB 를 손대지 않는다)."""
    make_user(db, "old")
    cols = {c["name"]: c for c in inspect(app.state.engine).get_columns("users")}
    assert cols["guide_closed_at"]["nullable"] is True
    known = [n for n in cols if n not in ("id", "guide_closed_at")]  # 옛 앱이 아는 칸
    con = sqlite3.connect(app.state.engine.url.database)
    try:
        row = con.execute(f"SELECT {', '.join(known)} FROM users WHERE username = 'old'").fetchone()
        values = dict(zip(known, row)) | {"username": "older"}
        con.execute(f"INSERT INTO users ({', '.join(values)}) VALUES ({', '.join('?' * len(values))})", list(values.values()))
        con.execute("UPDATE users SET name = '옛 앱' WHERE username = 'older'")
        con.commit()
    finally:
        con.close()
    db.expire_all()
    u = db.scalar(select(User).where(User.username == "older"))
    assert u.name == "옛 앱" and u.guide_closed_at is None


def test_old_database_gets_the_column_and_keeps_rows(tmp_path):
    """옛 DB(칸 없음)를 새 앱이 열면 칸만 더해지고 있던 사용자는 그대로다."""
    path = tmp_path / "old.db"
    engine = make_engine(path)
    Base.metadata.create_all(engine)
    with engine.begin() as con:
        con.exec_driver_sql("INSERT INTO users (username, name, password_hash, role, is_active, created_at) VALUES ('kim', '김', 'x', 'user', 1, '2026-12-01 00:00:00')")
        con.exec_driver_sql("ALTER TABLE users DROP COLUMN guide_closed_at")
    missing = migrate.missing_columns(engine)
    assert [(t, c.name) for t, c in missing] == [("users", "guide_closed_at")]
    migrate.add_missing_columns(engine, path)
    with engine.connect() as con:
        assert con.exec_driver_sql("SELECT username, name, guide_closed_at FROM users").fetchall() == [("kim", "김", None)]
    engine.dispose()


def test_team_view_counts_unlinked_rows_of_my_team(db):
    """담당 계정이 없는 후속 조치는 그 활동 기록의 팀으로 우리 팀 보기에 넣는다."""
    from app.models import Team
    a, b = _add(db, Team(name="A")), _add(db, Team(name="B"))
    me = make_user(db, "me")
    me.team_id = a.id
    for t, name in ((a, "우리"), (b, "저쪽")):
        db.add(Activity(raw_text="x", title=name, team_id=t.id, date=TODAY, follow_ups=fu_rows((f"{name} 일", "", TODAY.isoformat(), False))))
    db.commit()
    got = today_work.build(db, me, TODAY, "team")
    assert [r["fu"]["task"] for r in got["today"]] == ["우리 일"] and got["counts"]["team"] == 1
