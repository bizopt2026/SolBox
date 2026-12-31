"""메뉴 한곳 모으기 (2026-11-30): 화면을 옮기는 메뉴는 모든 폭에서 사이드 한 곳. 위쪽 줄은 도구(검색·AI 상태)만.
(2026-11-27 메뉴 개편의 "오늘" 위쪽 탭·관리 펼침은 메뉴가 두 곳으로 나뉘어 찾기 어려워 거뒀다)"""
import re
from pathlib import Path

CSS = (Path(__file__).resolve().parents[1] / "app" / "static" / "app.css").read_text(encoding="utf-8")


def _top(html):
    return html.split('<div class="top">', 1)[1].split('<details class="m-menu">', 1)[0]


def _side(html):
    return re.search(r'<aside class="side".*?</aside>', html, re.S).group(0)


def test_top_bar_holds_tools_only(admin_client):
    top = _top(admin_client.get("/activities").text)
    assert 'id="global-search"' in top
    rest = top.replace('<a class="top-up" href="/intake/new">+ 파일 올리기</a>', "")
    assert "<nav" not in top and "/intake/new" not in rest and 'href="/help"' not in top, "위쪽 줄에 메뉴·도움말이 없다. 올리기는 태블릿 전용 하나뿐"
    assert ".top-up { display: none; }" in CSS  # 태블릿(760~1099px)에서만 보인다 (홈 비평 2026-12-04 F13)
    for cls in ("top-tabs", "top-upload", "top-admin", "top-help"):
        assert cls not in top and cls not in CSS


def test_every_menu_says_what_it_is_for(admin_client):
    """묶음 이름 옆 한마디와 메뉴마다 한 줄 (2027-01-01): 새 메뉴를 더하면 설명도 더한다."""
    from app import ontology

    items = (*ontology.NAV_ITEMS, *ontology.ADMIN_NAV_ITEMS)
    assert {i.path for i in items} == set(ontology.NAV_HINTS) and set(ontology.NAV_GROUP_LABELS) == set(ontology.NAV_GROUP_HINTS)
    assert all(len(x) <= 25 for x in ontology.NAV_HINTS.values()) and all(len(x) <= 10 for x in ontology.NAV_GROUP_HINTS.values())
    side = _side(admin_client.get("/activities").text)
    for i in items:
        assert re.search(rf'<a href="{i.href}"[^>]* title="{ontology.NAV_HINTS[i.path]}">', side), i.path


def test_the_line_under_the_logo_is_my_team(app, user_client, client, db):
    from app.models import Team, User

    line = lambda html: re.search(r'<span class="brand-text">.*?<small title="([^"]*)">([^<]*)</small>', html, re.S).groups()  # noqa: E731
    assert line(user_client.get("/activities").text) == ("솔루션 사업 워크스페이스",) * 2  # 팀이 없으면 제품 설명
    team = Team(name="가상 사업팀")
    db.add(team)
    db.flush()
    db.query(User).filter_by(username="kim").one().team_id = team.id
    db.commit()
    assert line(user_client.get("/activities").text) == ("가상 사업팀",) * 2
    assert line(user_client.get("/customers/999999").text) == ("가상 사업팀",) * 2  # 오류 화면도
    team.name = "이름 바꾼 팀"
    db.commit()
    assert line(user_client.get("/activities").text)[1] == "이름 바꾼 팀"
    assert "가상 사업팀" not in client.get("/login").text


def test_side_has_every_group_in_order(user_client):
    side = _side(user_client.get("/activities").text)
    groups = re.findall(r'<nav class="navg[^"]*" data-group="([^"]+)"', side)
    assert groups == ["today", "planning", "source", "sales"], "직원에게는 관리 묶음이 없다"
    today = side.split('data-group="today"')[1].split("</nav>")[0]
    assert re.findall(r'href="([^"]*)"', today) == ["/", "/memos", "/activities", "/ai/threads"]  # 홈 · 받은 함 · 기록·보고 · AI 대화 (2026-12-21)
    assert side.count('aria-current="page"') == 1 and 'href="/activities" aria-current="page"' in side
    assert side.index('class="cta" href="/intake/new"') < side.index('data-group="today"')
    assert 'class="side-help" href="/help"' in side


def test_admin_group_is_folded_in_the_side_unless_on_an_admin_page(admin_client):
    home = _side(admin_client.get("/").text)
    box = home.split('data-group="admin"')[1].split("</nav>")[0]
    assert "<details" in box and re.findall(r'href="([^"]*)"', box) == ["/admin/users", "/admin/system", "/admin/jobs", "/admin/duplicates", "/admin/deletions"]
    sys_page = _side(admin_client.get("/admin/system").text)
    assert "<details open>" in sys_page.split('data-group="admin"')[1] and 'href="/admin/system" aria-current="page"' in sys_page


def test_wide_screen_css_no_longer_hides_side_groups():
    assert 'navg[data-group="today"]' not in CSS and 'navg[data-group="admin"]' not in CSS
    assert ".side > .cta, .side > .side-help" not in CSS


def test_feature_settings_live_on_their_feature_screens(admin_client, user_client):
    """리서치 설정·솔루션 분야는 관리 메뉴가 아니라 그 기능 화면의 입구로 (관리자만). 주소·권한은 그대로 (2026-11-27)."""
    assert 'class="button ghost setting-link" href="/admin/research">설정</a>' in admin_client.get("/research").text
    page = user_client.get("/research").text + user_client.get("/solutions").text + user_client.get("/needs").text
    assert "setting-link" not in page, "직원에게는 설정 입구가 없다"
    assert user_client.get("/admin/research").status_code == 403
    side = _side(admin_client.get("/admin/research").text)
    assert 'href="/research" aria-current="page"' in side


def test_ai_threads_page_highlights_its_own_menu_item(user_client):
    side = _side(user_client.get("/ai/threads").text)
    assert 'href="/ai/threads" aria-current="page"' in side and 'href="/ai/inbox"' not in side
    assert 'href="/ai/threads" aria-current="page"' in _side(user_client.get("/ai/inbox").text)  # AI 제안함은 AI 대화 메뉴 안 (2026-12-21)


TODAY_SCOPES = {  # 오늘 묶음 7개 → 4개 (2026-12-21 사용자 결정): 메뉴 항목 -> 탭 (이름, 주소)
    "/memos": [("받은 메모", "/memos"), ("올린 파일", "/intake"), ("팀 대화", "/team-chat")],
    "/activities": [("기록", "/activities"), ("보고", "/reports")],
    "/ai/threads": [("대화", "/ai/threads"), ("반영 대기", "/ai/inbox")],
}


def _tabs(html):
    m = re.search(r'<nav class="viewtog scope-tog" aria-label="보기">(.*?)</nav>', html, re.S)
    return m and [(re.sub(r"<[^>]+>|\s*\d+$", "", t).strip(), h, bool(cur)) for h, cur, t in re.findall(r'<a href="([^"]+)"( aria-current="page")?>(.*?)</a>', m.group(1), re.S)]


def test_today_menu_tabs_join_the_old_screens(user_client):
    """묶인 화면마다 메뉴 안 탭이 있고, 지금 화면 탭이 켜지며 메뉴는 묶은 항목이 켜진다. 옛 주소는 그대로 열린다."""
    for menu, tabs in TODAY_SCOPES.items():
        for name, href in tabs:
            r = user_client.get(href)
            assert r.status_code == 200, href
            assert _tabs(r.text) == [(n, h, h == href) for n, h in tabs], href
            assert f'href="{menu}" aria-current="page"' in _side(r.text), href


def test_scope_tabs_only_on_list_screens(user_client):
    for url in ("/intake/new", "/activities/new", "/reports/new", "/"):
        r = user_client.get(url)
        assert r.status_code == 200 and _tabs(r.text) is None, url
