"""홈 비평 2026-12-04 (impeccable critique, 25/40) 반영: F1~F27."""
from datetime import date, timedelta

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


def _row(page, o):
    card = _stale_card(page)
    assert card.count(f'data-opp="{o.id}"') == 1  # 영업기회 하나는 한 줄
    return card.split(f'data-opp="{o.id}"', 1)[1].split("</li>", 1)[0]


def test_stale_row_shows_one_badge_and_a_fix_link(user_client, db):
    me = _me(db)
    _, o = _opp(db, stage="proposing", owner_user_id=me.id, next_step="견적", next_step_due=date.today() - timedelta(days=3),
                expected_close=date.today() - timedelta(days=1))
    page = user_client.get("/").text
    row = _row(page, o)
    assert row.count('class="todo-due') == 1 and 'class="todo-due late"' in row and "3일 지남" in row  # 가장 심한 사유 하나만 배지
    small = row.split('class="fu-src"', 1)[1].split("</small>", 1)[0]
    assert "예상 수주일" in small and "지남" in small and "3일 지남" not in small  # 나머지는 흐린 글, 배지가 말한 것은 되풀이하지 않는다
    assert f'href="/opportunities/{o.id}?do=done#next-step" aria-label="끝냈어요: 관제 도입">끝냈어요</a>' in row


def test_warn_only_reason_is_text_not_badge(user_client, db):
    me = _me(db)
    _, o = _opp(db, stage="discovery", owner_user_id=me.id, next_step="")
    row = _row(user_client.get("/").text, o)
    assert "badge" not in row and "late" not in row and '<b>' not in row.replace('<b class="todo-kind">', "")
    assert '<span class="todo-due">날짜 없음</span>' in row and "고객에게 보일 제안을 만들어요." in row and "다음 할 일 없음" not in row  # 같은 말을 두 번 하지 않는다
    assert f'href="/proposals/new?customer_id={o.customer_id}&amp;opportunity_id={o.id}" aria-label="제안 만들기: 관제 도입">제안 만들기</a>' in row  # 상세의 띠와 같은 글과 버튼


def test_stale_chip_hidden_when_card_is_shown(user_client, db):
    _, o = _opp(db, stage="discovery", owner_user_id=_me(db).id, next_step="")
    page = user_client.get("/").text
    assert _row(page, o) and 'data-work="stale"' not in page and page.count('data-work="fu"') == 0  # 카드에 있는 것은 칩으로 되풀이하지 않는다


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
    """받기 띠는 "내 할 일" 탭에만 있고, 무엇을 받는지 펴서 볼 수 있다. 남의 이름이 적힌 것은 넣지 않는다."""
    _blank_fu(db, "", "kim", "lee")
    assert "건 받기</button>" not in user_client.get("/?opp=all").text  # 전체 보기의 줄은 읽기 쉽게 둔다
    page = user_client.get("/?fu=mine").text
    assert "내 담당으로 2건 받기</button>" in page and "담당이 정해지지 않은 후속 조치 2건" in page
    band = page.split('class="fu-bulk"', 1)[1].split("</form>", 1)[0]
    assert "일 0" in band and "일 1" in band and "일 2" not in band


def test_take_notice_has_count_and_undo(user_client, db):
    a = _blank_fu(db, "", "kim 과장")
    ids = [f.id for f in a.follow_ups]
    r = user_client.post("/follow-ups/bulk", data={"ids": ids, "action": "mine"}, headers={"referer": "http://testserver/"}, follow_redirects=False)
    loc = r.headers["location"]
    assert r.status_code == 303 and "notice=fu_mine_n.2" in loc and f"fu_taken={ids[0]}.{ids[1]}" in loc and f"fu_blank={ids[0]}" in loc
    page = user_client.get(loc).text
    assert "후속 조치 2건을 내 담당으로 받았어요." in page
    undo = page.split("data-flash-undo", 1)[1].split("</form>", 1)[0]
    assert 'value="unmine"' in undo and "되돌리기" in undo
    assert page.index("data-flash-undo") < page.index('class="page-head')  # 알림 자리는 제목 위 한 곳 (F9)
    assert "담당 나" in page  # F18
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
    assert page.index("fu-notice") < page.index('class="page-head')


def test_upload_card_uses_ontology_name(user_client, db):
    from app import ontology
    assert ontology.label("intake") == "올린 파일"
    tpl = (__import__("pathlib").Path(__file__).resolve().parents[1] / "app" / "templates" / "home.html").read_text(encoding="utf-8")
    assert '<b class="todo-kind">{{ ont.label("intake") }}</b>' in tpl and '<a href="/intake">{{ ont.label("intake") }} 모두 보기</a>' in tpl and "올리기 목록" not in tpl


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
    a = _blank_fu(db, "")
    page = user_client.get("/?opp=all").text
    assert f'<a class="fu-task" href="/activities/{a.id}">일 0</a>' in page
    assert 'aria-label="완료로 표시: 일 0"' in page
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
    head = lambda url: user_client.get(url).text.split('id="h-fu"', 1)[1].split("</header>", 1)[0]
    assert "기한 지남 2건" in head("/?opp=all")
    mine = head("/?fu=mine")
    assert "기한 지남 1건" in mine and "owner=me" in mine and "badge" not in mine


def test_flash_actions_do_not_wrap():
    assert ".flash .flash-undo, .flash-undo button, .flash-x { white-space: nowrap; }" in _css()


# ---- F13·F15·F21: 폭별 ----

def test_tablet_top_bar_has_upload_and_phone_header_button_is_secondary(user_client, db):
    db.add(Customer(name="첫 고객")); db.commit()  # 막 설치한 서버의 시작 카드가 아닌 홈
    page = user_client.get("/").text
    assert '<a class="top-up" href="/intake/new">+ 파일 올리기</a>' in page
    assert 'aria-keyshortcuts="w"' in page.split('class="page-header', 1)[1].split("</header>", 1)[0]
    css = _css()
    assert '.page-header .actions a.button.primary[href="/activities/new"] { background: var(--surface);' in css
    wide = css.split("@media (min-width: 1100px) and (max-width: 1319px) {", 1)[1].split("\n}", 1)[0]
    assert ".aistat-text { position: absolute;" in wide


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
    assert "확인 대기 1건" in cont and page.index('id="h-fu"') < page.index('id="h-cont"') < page.index('class="home-more"')  # 접힌 구역 밖, 오늘 할 일 바로 다음


# ---- F25·F26·F27: 작은 것 ----

def test_small_text_and_tap_targets():
    css = _css()
    assert ".search kbd { font: inherit; font-size: var(--fs-small);" in css
    assert ".flow-hold a, .open-opps a { display: inline-flex; align-items: center; min-height: 24px;" in css
    assert ".todo-act .small { min-height: var(--ctl-sm);" in css and ".next-link { display: inline-flex; align-items: center; min-height: 28px;" in css
