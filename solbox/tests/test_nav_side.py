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
    assert "<nav" not in top and 'href="/help' not in top and "aistat" not in top, "위쪽 줄에 메뉴·도움말·AI 상태가 없다"
    # 자주 쓰는 두 일은 위쪽 줄에 하나씩 (모양 규칙 7-1, 2027-01-01). 휴대폰에서는 메뉴와 아래 탭이 맡는다
    assert '<a class="button top-up" href="/intake/new">파일 올리기</a><a class="button top-write" href="/activities/new">+ 활동 기록</a>' in top
    assert any(".top .top-up, .top .top-write { display: none; }" in x for x in CSS.split("@media (max-width: 759px)")[1:])
    for cls in ("top-tabs", "top-upload", "top-admin", "top-help"):
        assert cls not in top and cls not in CSS


def test_the_top_bar_never_repeats_the_button_of_the_page(user_client):
    """화면의 파란 버튼이나 제목 줄에 같은 일이 있으면 위쪽 줄의 것은 쉰다 (모양 규칙 7-0). 올리기는 위쪽 줄이 맡고 목록의 제목 옆에는 두지 않는다."""
    assert '.main:has(.page a.button.primary[href^="/intake/new"]) .top .top-up { display: none; }' in CSS
    for url in ("/solutions", "/solutions?view=table", "/activities"):
        page = user_client.get(url).text
        assert "/intake/new" not in page.split('<header class="page-header', 1)[1].split("</header>", 1)[0] and "top-up" in _top(page), url
    assert "top-write" not in _top(user_client.get("/activities/new").text) and "top-up" in _top(user_client.get("/activities/new").text)
    assert "top-up" not in _top(user_client.get("/intake/new").text)
    for where in (".page a.button.primary", ".page-header a"):
        assert f'.main:has({where}[href^="/activities/new"]) .top .top-write {{ display: none; }}' in CSS


def test_the_bottom_of_the_menu_holds_me_help_and_ai(user_client, admin_client):
    side = _side(user_client.get("/opportunities").text)
    foot = side.split('<div class="who">', 1)[1]
    assert foot.index('class="who-name"') < foot.index('href="/account"') < foot.index('action="/logout"') < foot.index(">도움말</a>") < foot.index('id="ai-status"')
    assert 'class="side-help" href="/help#sales"' in foot, "그 화면의 도움말 자리로 바로 간다"
    page = admin_client.get("/help").text
    from app import ontology
    for path, anchor in ontology.NAV_HELP.items():
        assert any(i.path == path for i in ontology.NAV_ITEMS) and f'id="{anchor}"' in page, (path, anchor)


def test_ai_status_line_always_has_words(app, user_client, db):
    from app import ontology
    from app.models import AIJob, User

    say = lambda html: re.findall(r'<span class="aistat-say" aria-hidden="true">([^<]+)</span>', html)  # noqa: E731
    assert say(user_client.get("/").text) == ["AI가 꺼져 있어요"] * 2  # 왼쪽 메뉴와 휴대폰 메뉴
    app.state.settings.ai_worker_enabled = True
    assert say(user_client.get("/").text) == ["AI 켜짐"] * 2
    kim = db.query(User).filter_by(username="kim").one()
    db.add(AIJob(kind="solution_draft", status="running", requester_id=kim.id, input={}))
    db.commit()
    page = user_client.get("/").text
    assert say(page) == ["AI가 일하는 중"] * 2 and "hx-swap-oob" not in page
    part = user_client.get("/ui/top-status").text  # 15초마다 받는 조각은 두 자리를 함께 바꾼다
    assert re.findall(r'id="(ai-status[^"]*)" hx-swap-oob="true"', part) == ["ai-status", "ai-status-m"] and "만드는 중" in part
    assert set(ontology.AI_STATUS_SAY) == {"ok", "busy", "off", "down", "warn"}
    assert part.count('class="ai-state"') == 2 and "ai-line" not in part  # "AI가 썼어요" 줄(.ai-line)과 이름을 나눠 모양이 섞이지 않게


def test_new_bids_show_on_the_folded_group(user_client, monkeypatch):
    import app.main as main

    monkeypatch.setattr(main, "_bids_new_count", lambda *a, **k: 2)
    box = _side(user_client.get("/opportunities").text).split('data-group="source"')[1].split("</nav>")[0]
    assert box.count('aria-label="새 입찰 공고 2건"') == 2 and box.index("nav-badge") < box.index("</summary>")
    assert ".navg-fold details[open] summary .nav-badge { display: none; }" in CSS


def test_every_menu_says_what_it_is_for(admin_client):
    """메뉴에 올리면 나오는 한 줄 (2027-01-01): 새 메뉴를 더하면 설명도 더한다. 묶음 설명은 글로 두지 않고 title 로만 (모양 규칙 7-1)."""
    from app import ontology

    items = (*ontology.NAV_ITEMS, *ontology.ADMIN_NAV_ITEMS)
    assert {i.path for i in items} == set(ontology.NAV_HINTS) and set(ontology.NAV_GROUP_LABELS) == set(ontology.NAV_GROUP_HINTS)
    assert all(len(x) <= 25 for x in ontology.NAV_HINTS.values()) and all(len(x) <= 10 for x in ontology.NAV_GROUP_HINTS.values())
    side = _side(admin_client.get("/activities").text)
    for i in items:
        assert re.search(rf'<a href="{i.href}"[^>]* title="{ontology.NAV_HINTS[i.path]}">', side), i.path


def test_my_team_is_in_the_name_menu(app, user_client, client, db):
    from app.models import Team, User

    line = lambda html: re.search(r'<div class="who-pop"><small>([^<]*)</small>', html).group(1)  # noqa: E731
    assert line(user_client.get("/activities").text) == "일반 사용자"  # 팀이 없으면 권한만
    team = Team(name="가상 사업팀")
    db.add(team)
    db.flush()
    db.query(User).filter_by(username="kim").one().team_id = team.id
    db.commit()
    assert line(user_client.get("/activities").text) == "일반 사용자 · 가상 사업팀"
    assert line(user_client.get("/customers/999999").text) == "일반 사용자 · 가상 사업팀"  # 오류 화면도
    team.name = "이름 바꾼 팀"
    db.commit()
    assert line(user_client.get("/activities").text).endswith("이름 바꾼 팀")
    assert "가상 사업팀" not in client.get("/login").text


def test_side_has_every_group_in_order(user_client):
    side = _side(user_client.get("/activities").text)
    groups = re.findall(r'<nav class="navg[^"]*" data-group="([^"]+)"', side)
    assert groups == ["today", "sales", "source", "prep", "planning"], "직원에게는 관리 묶음이 없다"
    today = side.split('data-group="today"')[1].split("</nav>")[0]
    assert re.findall(r'href="([^"]*)"', today) == ["/", "/memos", "/activities", "/ai/threads"]  # 홈 · 받은 함 · 기록·보고 · AI 대화 (2026-12-21)
    assert side.count('aria-current="page"') == 1 and 'href="/activities" aria-current="page"' in side
    assert "/intake/new" not in side and side.index('data-group="sales"') < side.index("자료와 계획</span>") < side.index('data-group="source"')
    assert 'class="ni"' in today and 'class="ni"' not in side.split('data-group="source"')[1], "접는 묶음의 항목은 그림 없이"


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


# ---- 틀이 정하는 이름과 화면이 건네는 이름 (2027-01-01) ----

FRAMES = ("base.html", "_top_status.html", "_ai_status.html")
APP = Path(__file__).resolve().parents[1] / "app"


def _names_set_by(template):
    """틀이 맨 위(반복문·매크로 밖)에서 `{% set %}` 으로 정하는 이름."""
    from jinja2 import Environment, nodes

    out = set()

    def walk(body):
        for n in body:
            if isinstance(n, (nodes.Assign, nodes.AssignBlock)):
                out.update(t.name for t in ([n.target] if isinstance(n.target, nodes.Name) else n.target.find_all(nodes.Name)))
            elif isinstance(n, nodes.If):
                walk(n.body), walk(n.elif_), walk(n.else_)

    walk(Environment(extensions=["jinja2.ext.do", "jinja2.ext.loopcontrols"]).parse((APP / "templates" / template).read_text(encoding="utf-8")).body)
    return out


def _names_given_to_pages():
    """화면이 건네는 이름: `….html` 을 받는 호출의 이름 붙인 값 + 화면 값을 모으는 함수(…ctx·…context·…common)의 사전 열쇠."""
    import ast

    out = {}
    for path in APP.rglob("*.py"):
        for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and any(isinstance(a, ast.Constant) and str(a.value).endswith(".html") for a in n.args):
                found = [k.arg for k in n.keywords if k.arg]
            elif isinstance(n, ast.FunctionDef) and re.search(r"(ctx|context|common)$", n.name):
                found = [k.value for d in ast.walk(n) if isinstance(d, ast.Dict) for k in d.keys if isinstance(k, ast.Constant)]
                found += [k.arg for c in ast.walk(n) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "dict" for k in c.keywords if k.arg]
            else:
                continue
            for name in found:
                out.setdefault(name, path.name)
    return out


def test_the_frame_never_reuses_a_name_a_page_gives():
    """틀이 정한 이름은 화면이 건넨 같은 이름을 덮어쓴다. 겹치면 화면에 다른 값이 나온다."""
    given = _names_given_to_pages()
    assert "team_name" in given and len(given) > 200  # 찾는 방법이 아직 맞는지
    mine = _names_set_by("base.html")
    assert "my_team" in mine and "cur" in mine
    for template in FRAMES:
        assert {n: given[n] for n in _names_set_by(template) if n in given} == {}, template
