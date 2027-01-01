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
    assert "예상 수주일" in small and "지남" in small and "3일 지남" not in small  # 나머지는 흐린 글, 배지가 말한 것은 되풀이하지 않는다
    assert f'href="/opportunities/{o.id}?do=done#next-step" aria-label="끝냈어요: 관제 도입">끝냈어요</a>' in row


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
    assert r.status_code == 303 and "notice=fu_mine_n.2" in loc and f"fu_taken={ids[0]}.{ids[1]}" in loc and f"fu_blank={ids[0]}" in loc
    page = user_client.get(loc).text
    assert "후속 조치 2건을 내 담당으로 받았어요." in page
    flash = page.split('<div class="flash ok"', 1)[1].split("</div>", 1)[0]  # 알림 한 줄 안에 되돌리기까지 (2027-01-01)
    undo = flash.split("flash-undo", 1)[1].split("</form>", 1)[0]
    assert page.count("내 담당으로 받았어요") == 1
    assert 'value="unmine"' in undo and "되돌리기" in undo
    assert page.index("flash-undo") < page.index('id="do-now"')  # 알림 자리는 제목 위 한 곳 (F9)
    db.expire_all()
    assert a.follow_ups[1].owner == "kim 과장" and a.follow_ups[1].owner_user_id is not None  # 내 이름 글은 그대로, 계정만 잇는다
    r = user_client.post("/follow-ups/bulk", data={"ids": ids, "blank": [ids[0]], "action": "unmine"}, follow_redirects=False)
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
    assert "notice=fu_mine_none" in r.headers["location"]
    db.expire_all()
    assert a.follow_ups[0].owner_user_id == other.id


def test_toggle_notice_sits_above_title(user_client, db):
    a = _blank_fu(db, "")
    fid = a.follow_ups[0].id
    page = user_client.get(f"/?fu_toggled={fid}").text
    assert page.index("fu-notice") < page.index('id="do-now"')


def test_upload_card_uses_ontology_name(user_client, db):
    from app import ontology
    assert ontology.label("intake") == "올린 파일"
    tpl = (__import__("pathlib").Path(__file__).resolve().parents[1] / "app" / "templates" / "home.html").read_text(encoding="utf-8")
    assert '{{ ont.label("intake") }} 정리안 확인하기' in tpl and "올리기 목록" not in tpl


# ---- F4·F5·F6·F11·F19·F20·F22: 완료 뒤 자리·키보드·기한 지남 ----

def _css():
    from pathlib import Path
    return (Path(__file__).resolve().parents[1] / "app" / "static" / "app.css").read_text(encoding="utf-8")


def _js():
    from pathlib import Path
    return (Path(__file__).resolve().parents[1] / "app" / "static" / "app.js").read_text(encoding="utf-8")


def test_toggle_returns_to_the_row(user_client, db):
    a = _blank_fu(db, "")
    fid = a.follow_ups[0].id
    r = user_client.post(f"/follow-ups/{fid}/toggle", headers={"referer": "http://testserver/"}, follow_redirects=False)
    assert r.headers["location"].endswith(f"#fu-{fid}")
    r = user_client.post(f"/follow-ups/{fid}/toggle", data={"undo": "1"}, headers={"referer": "http://testserver/?fu_toggled=1"}, follow_redirects=False)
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
