"""홈 비평 2026-12-04 (impeccable critique, 25/40) 반영: F1~F27."""
from datetime import date, datetime, timedelta

from sqlalchemy import select

from app.models import Customer, Opportunity, User


def _me(db):
    return db.scalar(select(User).where(User.username == "kim"))


def _opp(db, name="관제 도입", **kw):
    c = Customer(name="한빛병원")
    db.add(c)
    db.flush()
    o = Opportunity(name=name, customer_id=c.id, **kw)
    db.add(o)
    db.commit()
    return c, o


# ---- F1: 다음 할 일 날짜만 있고 글이 빈 건 ----

def test_form_rejects_due_date_without_step_text(user_client, db):
    c = Customer(name="한빛물류")
    db.add(c)
    db.commit()
    data = {"name": "태양광 PPA", "customer_id": str(c.id), "progress": "1", "amount": "", "expected_close": "",
            "owner_user_id": "", "next_step": " ", "next_step_due": "2026-12-20"}
    r = user_client.post("/opportunities", data=data, follow_redirects=False)
    assert r.status_code == 400
    assert "무엇을 할지도 적어 주세요" in r.text and 'id="f-next_step"' in r.text and 'aria-invalid="true" aria-describedby="e-next_step"' in r.text
    assert db.scalar(select(Opportunity).where(Opportunity.name == "태양광 PPA")) is None


def test_home_lists_date_only_step_as_fix_link(user_client, db):
    _, o = _opp(db, stage="proposing", next_step="", next_step_due=date.today() - timedelta(days=3))
    page = user_client.get("/?opp=all").text
    card = page.split('id="h-fu"', 1)[1].split("</section>", 1)[0]
    row = card.split(f'data-opp="{o.id}"', 1)[1].split("</li>", 1)[0]
    assert f'href="/proposals/new?customer_id={o.customer_id}&amp;opportunity_id={o.id}" aria-label="제안 만들기: 관제 도입">제안 만들기</a>' in row  # 상세의 띠와 같은 글과 버튼
    assert "고객에게 보일 제안을 만들어요." in row and "3일 지남" in row


# ---- F2·F3·F16·F17·F23: 챙겨야 할 영업기회 줄 (2027-01-01 부터 "오늘 할 일" 카드 안) ----

def _stale_card(page):
    return page.split('id="h-fu"', 1)[1].split("</section>", 1)[0]


ALL = "/?rows=all"  # 내 할 일 모두 보기: 맨 위로 올라간 첫 줄까지 한 목록에 있다 (모양 규칙 4장 나, 2027-01-01)


def _row(page, o):
    card = _stale_card(page)
    assert card.count(f'data-opp="{o.id}"') == 1  # 영업기회 하나는 한 줄
    return card.split(f'data-opp="{o.id}"', 1)[1].split("</li>", 1)[0]


def test_stale_row_shows_one_badge_and_a_fix_link(user_client, db):
    me = _me(db)
    _, o = _opp(db, stage="proposing", owner_user_id=me.id, next_step="견적", next_step_due=date.today() - timedelta(days=3),
                expected_close=date.today() - timedelta(days=1))
    page = user_client.get(ALL).text
    row = _row(page, o)
    assert row.count('class="todo-due') == 1 and 'class="todo-due late"' in row and "3일 지남" in row  # 가장 심한 사유 하나만 배지
    small = row.split('class="fu-src"', 1)[1].split("</small>", 1)[0]
    assert small.endswith("관제 도입 · 적어 둔 날짜가 지났어요")  # 줄 아래 글은 이름과 무엇이 지났는지만 (모양 규칙 7-9 가)
    assert f'href="/opportunities/{o.id}?do=done#next-step" aria-label="끝내고 다음 할 일 적기: 관제 도입">끝내고 다음 할 일 적기</a>' in row


def test_warn_only_reason_is_text_not_badge(user_client, db):
    me = _me(db)
    _, o = _opp(db, stage="discovery", owner_user_id=me.id, next_step="")
    row = _row(user_client.get(ALL).text, o)
    assert "badge" not in row and "late" not in row and "<b" not in row
    assert '<span class="todo-due none">날짜 없음</span>' in row and "고객에게 보일 제안을 만들어요." in row and "다음 할 일 없음" not in row  # 같은 말을 두 번 하지 않는다
    assert f'href="/proposals/new?customer_id={o.customer_id}&amp;opportunity_id={o.id}" aria-label="제안 만들기: 관제 도입">제안 만들기</a>' in row  # 상세의 띠와 같은 글과 버튼


def test_stale_chip_hidden_when_card_is_shown(user_client, db):
    _, o = _opp(db, stage="discovery", owner_user_id=_me(db).id, next_step="")
    page = user_client.get("/").text
    assert o.name in page.split('id="do-now"', 1)[1].split("</section>", 1)[0] and 'data-work="stale"' not in page and page.count('data-work="fu"') == 0  # 카드에 있는 것은 칩으로 되풀이하지 않는다


def test_work_chip_text_uses_tone_color():
    from pathlib import Path
    css = (Path(__file__).resolve().parents[1] / "app" / "static" / "app.css").read_text(encoding="utf-8")
    assert ".work-chip.tone-warn { border-color: var(--warn-line); background: var(--warn-soft); color: var(--warn); }" in css


# ---- F7·F8·F9·F12·F18: 받기 띠·알림 자리·이름·담당 나 ----

def _blank_fu(db, *owners):
    from app.models import Activity
    from tests.conftest import fu_rows
    a = Activity(raw_text="x", title="회의", date=date.today(), follow_ups=fu_rows(
        *[(f"일 {i}", o, (date.today() + timedelta(days=1)).isoformat(), False) for i, o in enumerate(owners)]))
    db.add(a)
    db.commit()
    return a


def test_take_band_says_what_it_does_and_shows_the_rows(user_client, db):
    """담당 없는 일은 "내 할 일" 탭에 접지 않고 줄마다 "담당 없음"과 받기 버튼으로. 남의 이름이 적힌 것은 넣지 않는다 (디자인팀 2027-01-01)."""
    _blank_fu(db, "", "kim", "lee")
    every = user_client.get("/?opp=all").text
    assert "건 모두 받기</button>" not in every and every.count("담당 없음") == 1 and every.count("내 담당으로 받기</button>") == 1 and "담당 lee" in every  # 다른 보기에서도 담당 없는 줄은 받을 수 있다
    page = user_client.get(ALL).text
    assert "내 담당으로 2건 모두 받기</button>" in page
    band = page.split('aria-labelledby="h-take"', 1)[1].split("</section>", 1)[0]
    assert '<span class="count">2건</span>' in band and "<details" not in band and band.count("내 담당으로 받기</button>") == 2 and "담당 없음 · " in band and "담당 kim · " in band
    assert "일 0" in band and "일 1" in band and "일 2" not in band


def test_take_notice_has_count_and_undo(user_client, db):
    a = _blank_fu(db, "", "kim 과장")
    ids = [f.id for f in a.follow_ups]
    r = user_client.post("/follow-ups/bulk", data={"ids": ids, "action": "mine"}, headers={"referer": "http://testserver/"}, follow_redirects=False)
    loc = r.headers["location"]
    assert r.status_code == 303 and "notice=fu_mine_n.2" in loc and f"fu_taken={ids[0]}.{ids[1]}" in loc and "kim" not in loc and "fu_blank" not in loc  # 받기 전의 담당은 주소에 싣지 않는다
    page = user_client.get(loc).text
    assert "할 일 2건을 내 담당으로 받았어요." in page
    flash = page.split('<div class="flash ok"', 1)[1].split("</div>", 1)[0]  # 알림 한 줄 안에 되돌리기까지 (2027-01-01)
    undo = flash.split("flash-undo", 1)[1].split("</form>", 1)[0]
    assert page.count("내 담당으로 받았어요") == 1
    assert 'value="unmine"' in undo and "되돌리기" in undo
    assert page.index("flash-undo") < page.index('id="do-now"')  # 알림 자리는 제목 위 한 곳 (F9)
    db.expire_all()
    assert a.follow_ups[1].owner == "kim 과장" and a.follow_ups[1].owner_user_id is not None  # 내 이름 글은 그대로, 계정만 잇는다
    r = user_client.post("/follow-ups/bulk", data={"ids": ids, "action": "unmine"}, follow_redirects=False)
    assert "notice=fu_unmine" in r.headers["location"]
    db.expire_all()
    assert [(f.owner, f.owner_user_id) for f in a.follow_ups] == [("", None), ("kim 과장", None)]


def test_unmine_leaves_rows_of_others(user_client, db):
    from tests.conftest import make_user
    other = make_user(db, "park", name="박하늘")
    a = _blank_fu(db, "박하늘")
    a.follow_ups[0].owner_user_id = other.id
    db.commit()
    r = user_client.post("/follow-ups/bulk", data={"ids": [a.follow_ups[0].id], "action": "unmine"}, follow_redirects=False)
    assert "notice=fu_unmine_none" in r.headers["location"]
    db.expire_all()
    assert a.follow_ups[0].owner_user_id == other.id


# ---- 담당 받기는 먼저 받은 사람 기준 (2027-01-01) ----

def _take(client, ids):
    return client.post("/follow-ups/bulk", data={"ids": ids, "action": "mine", "unowned": "1"}, headers={"referer": "http://testserver/"}, follow_redirects=False).headers["location"]


def _second_client(app, db):
    from tests.conftest import _logged_in_client
    return _logged_in_client(app, db, "park", "user")


def _owners(db, a):
    from app.models import User
    db.expire_all()
    return [(f.owner, db.get(User, f.owner_user_id).username if f.owner_user_id else None) for f in a.follow_ups]


def test_take_forms_ask_only_for_rows_without_an_owner(user_client, db):
    _blank_fu(db, "", "kim")
    page = user_client.get(ALL).text
    forms = [x.split("</form>", 1)[0] for x in page.split('action="/follow-ups/bulk"')[1:]]
    assert len(forms) == 3 and all('name="unowned" value="1"' in x for x in forms)
    a = _blank_fu(db, "")
    page = user_client.get("/follow-ups?view=none").text  # 목록에서도 줄의 버튼은 담당이 없을 때만 받고, "여러 개 고르기"는 고른 줄을 그대로 바꾼다
    assert 'name="unowned"' not in page.split('id="fu-bulk"')[1].split("</form>")[0] and page.count('name="unowned" value="1"') >= 1 and a


def test_first_taker_keeps_the_row(app, user_client, db):
    a = _blank_fu(db, "", "", "kim 과장")
    park, ids = _second_client(app, db), [f.id for f in a.follow_ups]
    assert "fu_mine_n.1" in _take(user_client, ids[:1])
    late = _take(park, ids[:1])
    assert "fu_mine_part.0.1" in late and "fu_taken" not in late
    page = park.get(late).text
    assert "그 사이 다른 사람이 받았어요." in page and "data-flash-undo" not in page
    some = _take(park, ids)  # 하나는 먼저 받은 사람 것, 하나는 비었고, 하나는 남의 이름이 적힌 것
    assert "fu_mine_part.1.2" in some and f"fu_taken={ids[1]}&" in some + "&"
    assert "할 일 1건을 받았어요. 2건은 다른 사람이 먼저 받았어요." in park.get(some).text
    assert _owners(db, a) == [("kim", "kim"), ("park", "park"), ("kim 과장", None)]
    assert "notice=fu_mine&" in _take(user_client, ids[:1]) + "&"  # 두 번 눌러도 내 것 그대로
    assert "fu_mine_n.1" in _take(user_client, ids[2:]) and _owners(db, a)[2] == ("kim 과장", "kim")


def test_take_at_the_same_time_has_one_winner(app, user_client, db):
    """둘 다 "담당 없음"을 읽은 뒤에 쓴다: 한 사람만 받고, 다른 사람은 못 받은 줄로 안다."""
    import threading

    from app import follow_ups as fu_lib
    from app.models import FollowUp, User
    from tests.conftest import make_user

    a = _blank_fu(db, *[""] * 5)
    ids, people = [f.id for f in a.follow_ups], ["kim", make_user(db, "park").username]
    ready, got = threading.Barrier(2), {}

    def run(username):
        with app.state.session_factory() as s:
            user = s.scalar(select(User).where(User.username == username))
            rows = [s.get(FollowUp, i) for i in ids]
            ready.wait(10)
            taken = fu_lib.take_free(s, user, rows)
            s.commit()
            got[username] = [f.id for f in taken]
            assert sorted(i for (who, i), old in fu_lib._before(s).items() if who == user.id and old[:2] == ("", None)) == sorted(got[username])  # 받은 줄만 전 담당을 기억한다

    threads = [threading.Thread(target=run, args=(p,)) for p in people]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert sorted(got["kim"] + got["park"]) == ids and not set(got["kim"]) & set(got["park"])
    owners = _owners(db, a)
    assert all(owners[ids.index(i)] == (who, who) for who in got for i in got[who])


def test_undo_does_not_take_back_a_row_someone_else_took_meanwhile(app, user_client, db):
    """되돌리기가 줄을 읽은 바로 뒤에 다른 사람이 받았으면 그 사람의 것으로 남고, 아직 내 것인 줄만 되돌린다."""
    from app import follow_ups as fu_lib
    from app.models import FollowUp, User
    from tests.conftest import make_user

    a = _blank_fu(db, "", "", "")
    ids, park = [f.id for f in a.follow_ups], make_user(db, "park").id
    _take(user_client, ids)
    with app.state.session_factory() as mine:
        kim = mine.scalar(select(User).where(User.username == "kim"))
        rows = [mine.get(FollowUp, i) for i in ids]
        assert all(f.owner_user_id == kim.id and f.activity for f in rows)
        mine.commit()
        with app.state.session_factory() as other:
            fu = other.get(FollowUp, ids[1])
            fu.owner_user_id, fu.owner = park, "park"
            other.get(FollowUp, ids[2]).done = True
            other.commit()
        given = fu_lib.give_back(mine, kim, rows)
        mine.commit()
        assert [f.id for f in given] == ids[:1]
    assert _owners(db, a) == [("", None), ("park", "park"), ("kim", "kim")]


def test_late_undo_leaves_the_first_taker(app, user_client, db):
    a = _blank_fu(db, "")
    park, ids = _second_client(app, db), [a.follow_ups[0].id]
    _take(user_client, ids)
    _take(park, ids)
    r = park.post("/follow-ups/bulk", data={"ids": ids, "blank": ids, "action": "unmine"}, follow_redirects=False)
    assert "fu_unmine_none" in r.headers["location"] and _owners(db, a) == [("kim", "kim")]
    user_client.post("/follow-ups/bulk", data={"ids": ids, "blank": ids, "action": "unmine"})
    assert _owners(db, a) == [("", None)]
    _take(park, ids)
    user_client.post("/follow-ups/bulk", data={"ids": ids, "blank": ids, "action": "unmine"})  # 늦게 다시 누른 되돌리기
    assert _owners(db, a) == [("park", "park")]


def test_take_stamps_the_record_and_its_knowledge_copy(app, user_client, db):
    from datetime import datetime

    from app.models import User
    a = _blank_fu(db, "", "")
    park, ids = _second_client(app, db), [f.id for f in a.follow_ups]
    a.updated_at = datetime(2026, 1, 1)
    db.commit()
    _take(user_client, ids[:1])
    db.refresh(a)
    kim = db.scalar(select(User).where(User.username == "kim"))
    assert a.updated_by_id == kim.id and a.updated_at > datetime(2026, 1, 1)
    copy = app.state.settings.knowledge_dir / "activities" / str(a.date.year) / f"{a.id}.md"
    assert "kim" in copy.read_text(encoding="utf-8")
    before = a.updated_at
    _take(park, ids[:1])  # 못 받았으면 기록도 그대로
    db.refresh(a)
    assert a.updated_by_id == kim.id and a.updated_at == before


def test_toggle_notice_sits_above_title(user_client, db):
    a = _blank_fu(db, "")
    fid = a.follow_ups[0].id
    page = user_client.get(f"/?fu_toggled={fid}").text
    assert page.index("fu-notice") < page.index('id="do-now"')


def test_upload_card_uses_ontology_name(user_client, db):
    from app import ontology
    assert ontology.label("intake") == "올린 파일"
    tpl = (__import__("pathlib").Path(__file__).resolve().parents[1] / "app" / "templates" / "home.html").read_text(encoding="utf-8")
    assert '{{ ont.label("intake") }} AI 초안 확인하기' in tpl and "올리기 목록" not in tpl


# ---- F4·F5·F6·F11·F19·F20·F22: 완료 뒤 자리·키보드·기한 지남 ----

def _css():
    from pathlib import Path
    return (Path(__file__).resolve().parents[1] / "app" / "static" / "app.css").read_text(encoding="utf-8")


def _js():
    from pathlib import Path
    return (Path(__file__).resolve().parents[1] / "app" / "static" / "app.js").read_text(encoding="utf-8")


def test_toggle_returns_to_the_row(user_client, db):
    from app import follow_ups as fu_lib
    from app.models import FollowUp

    a = _blank_fu(db, "")
    fid = a.follow_ups[0].id
    r = user_client.post(f"/follow-ups/{fid}/toggle", headers={"referer": "http://testserver/"}, follow_redirects=False)
    assert r.headers["location"].endswith(f"#fu-{fid}")
    db.expire_all()
    r = user_client.post(f"/follow-ups/{fid}/toggle", data={"undo": "1", "seen": fu_lib.done_mark(db.get(FollowUp, fid))}, headers={"referer": "http://testserver/?fu_toggled=1"}, follow_redirects=False)
    assert r.headers["location"].endswith(f"&fu_undo=1#fu-{fid}")
    assert f'id="fu-{fid}"' in user_client.get("/?opp=all").text
    assert 'sessionStorage.setItem("fu-scroll"' in _js() and ".fu-notice.is-floating" in _css()


def test_task_text_links_to_activity_and_check_names_the_task(user_client, db):
    a = _blank_fu(db, "lee")
    page = user_client.get("/?opp=all").text
    assert f'<a class="fu-task" href="/activities/{a.id}">일 0</a>' in page
    assert 'aria-label="끝냈어요: 일 0"' in page
    assert 'key === "x"' in _js() and "[data-fu-toggle]" in _js()


def test_overdue_link_counts_the_visible_list(user_client, db):
    from app.models import Activity
    from tests.conftest import fu_rows
    late = (date.today() - timedelta(days=1)).isoformat()
    a = Activity(raw_text="x", title="회의", date=date.today(), follow_ups=fu_rows(("내 일", "kim", late, False), ("남의 일", "박과장", late, False)))
    db.add(a)
    db.commit()
    a.follow_ups[0].owner_user_id = _me(db).id
    db.commit()
    head = lambda url: user_client.get(url).text.split('class="page-header', 1)[1].split("</header>", 1)[0]
    assert "기한이 지난 일 2건" in head("/?opp=all") and "기한이 지난 일 1건" in head(ALL)


def test_flash_actions_do_not_wrap():
    assert ".flash .flash-undo, .flash-undo button, .flash-x { white-space: nowrap; }" in _css()


# ---- F13·F15·F21: 폭별 ----

def test_top_bar_has_upload_and_the_empty_home_has_the_write_key(user_client, db):
    db.add(Customer(name="첫 고객"))  # 막 설치한 서버의 시작 카드가 아닌 홈
    _me(db).guide_closed_at = datetime.now()  # 처음 안내도 닫은 사람
    db.commit()
    page = user_client.get("/").text
    assert '<a class="button top-up" href="/intake/new">파일 올리기</a>' in page
    assert 'aria-keyshortcuts="w"' in page.split('id="do-now"', 1)[1].split("</section>", 1)[0]
    css = _css()
    assert '.page-header .actions a.button.primary[href="/activities/new"] { background: var(--surface);' in css


# ---- F10·F14·F24: 배치 ----

def test_flow_bars_are_grey_and_only_last_is_done_color():
    css = _css()
    assert ".flow-cell i u { display: block; height: 100%; border-radius: 2px; background: var(--bar); }" in css
    assert ".flow-cell.last i u { background: var(--ok); }" in css and ".flow-cell.last { background" not in css


def test_empty_research_takes_no_room(user_client, db):
    db.add(Customer(name="첫 고객")); db.commit()  # 막 설치한 서버의 시작 카드가 아닌 홈
    page = user_client.get("/").text
    assert 'id="h-res"' not in page and "아직 리서치 결과가 없어요" not in page


def test_upload_bundle_sits_right_after_today(user_client, db, settings):
    from tests.conftest import ready_intake
    ready_intake(db, settings)
    page = user_client.get("/").text
    cont = page.split('id="h-cont"', 1)[1].split("</section>", 1)[0]
    assert ">확인하기</a>" in cont and page.index('id="do-now"') < page.index('id="h-cont"') < page.index('class="home-more"')  # 접힌 구역 밖, 할 일 바로 다음


# ---- F25·F26·F27: 작은 것 ----

def test_small_text_and_tap_targets():
    css = _css()
    assert ".search kbd" not in css  # "/" 표시는 거뒀다: 안내는 title (2027-01-01)
    assert ".flow-hold a, .open-opps a { display: inline-flex; align-items: center; min-height: 24px;" in css
    assert ".todo-act .button { min-height: var(--ctl);" in css and ".next-link { display: inline-flex; align-items: center; min-height: 28px;" in css
