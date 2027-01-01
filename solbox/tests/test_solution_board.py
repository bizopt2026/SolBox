"""솔루션 한눈판 (사용자 2026-12-31 "대안이 좋은거 같애. 그런데 파트너사 이름도 같이 표기하면", "정렬은 … 파트너사명으로 가나다순으로"). 이름은 모두 지어낸 것이다."""
import re
from datetime import date

import pytest
from sqlalchemy import event, func, select

from app import alignment, guards, ontology, solution_board
from app.models import AIJob, Activity, Customer, Opportunity, Partner, Solution, SolutionBusinessType, SolutionField, Team, User
from conftest import make_user


def _me(db):
    return db.scalars(select(User).where(User.username == "kim")).one()


def _field(db, name="환경"):
    found = db.scalars(select(SolutionField).where(SolutionField.name == name)).first()
    if found is None:
        found = SolutionField(name=name, sort_order=99, active=True)
        db.add(found)
        db.commit()
    return found.id


def _add(db, name, partner=None, **kw):
    p = None
    if partner:
        p = db.scalars(select(Partner).where(Partner.name == partner)).first() or Partner(name=partner)
        db.add(p)
        db.flush()
    s = Solution(name=name, partner_id=p.id if p else None, stage=kw.pop("stage", "intake"), **kw)
    db.add(s)
    db.commit()
    return s


def _items(html):
    """[(이름, 옆 칸, 흐린가)] — 화면에 놓인 차례대로."""
    out = []
    for cls, body in re.findall(r'<a class="ov-item([^"]*)"[^>]*>(.*?)</a>', html, re.S):
        side = re.search(r'<span class="ov-side"[^>]*>(?:<span class="dash-none[^>]*>)?([^<]*)', body).group(1)
        out.append((re.search(r'<span class="ov-name"[^>]*>([^<]*)', body).group(1), side, "dim" in cls))
    return out


def _cards(html):
    """{카드 이름: (건수, [솔루션 이름])}, 묶음 차례대로."""
    cards = []
    for order, body in re.findall(r'<details class="ov-card[^"]*"[^>]*data-order="(\d+)"[^>]*>(.*?)</details>', html, re.S):
        cards.append((int(order), re.search(r"<h2[^>]*>([^<]*)", body).group(1), int(re.search(r'class="ov-count">(\d+)', body).group(1)), [i[0] for i in _items(body)]))
    return {name: (n, items) for _o, name, n, items in sorted(cards)}


# ---- 보기 바꾸기 ----

def test_board_is_the_default_and_the_table_is_remembered(user_client, db):
    _add(db, "실내 공기질", "가온전기")
    page = user_client.get("/solutions").text
    assert "data-solution-board" in page and "list-table" not in page
    assert re.search(r'<nav class="view-links view-solution" aria-label="보기"><a class="button ghost" href="/solutions\?view=table">표로 보기</a></nav>', page), "지금 보고 있지 않은 보기만 글자 버튼 하나로"
    r = user_client.get("/solutions?view=table")
    assert "list-table" in r.text and "solution_view=table" in r.headers["set-cookie"] and "Path=/solutions" in r.headers["set-cookie"]
    assert "list-table" in user_client.get("/solutions").text, "고른 보기를 기억한다"
    user_client.get("/solutions?view=board")
    assert "data-solution-board" in user_client.get("/solutions").text


@pytest.mark.parametrize("bad", ["nope", "<b>", "", "표"])
def test_unknown_view_is_the_board(user_client, db, bad):
    _add(db, "솔루션")
    r = user_client.get("/solutions", params={"view": bad})
    assert r.status_code == 200 and "data-solution-board" in r.text and "<b>" not in r.headers.get("set-cookie", "")


def test_conditions_carry_between_board_and_table(user_client, db):
    _add(db, "가 솔루션", stage="boxed", origin_type="intake")
    _add(db, "나 솔루션", stage="boxed")
    _add(db, "다 제품", stage="boxed", origin_type="intake")
    page = user_client.get("/solutions?q=솔루션&stage=boxed&origin=intake&sort=active&view=board").text
    to_table = re.search(r'<a class="button ghost" href="([^"]+)">표로 보기</a>', page).group(1).replace("&amp;", "&")
    for keep in ("q=%EC%86%94", "stage=boxed", "origin=intake", "sort=active", "view=table"):
        assert keep in to_table
    assert [x[0] for x in _items(page) if not x[2]] == ["가 솔루션"]
    table = user_client.get(to_table).text
    assert re.findall(r'class="row-title"[^>]*>([^<]*)', table) == ["가 솔루션"] and "검색 결과 1건" in table and "검색 결과 1건" in page
    back = re.search(r'<a class="button ghost" href="([^"]+)">카드로 보기</a>', table).group(1).replace("&amp;", "&")
    assert all(k in back for k in ("q=", "stage=boxed", "origin=intake", "sort=active", "view=board"))
    assert 'name="stage" value="boxed"' in page and 'name="origin" value="intake"' in page, "찾기 폼도 조건을 들고 간다"


def test_board_basis_choice(user_client, db):
    _add(db, "솔루션", "가온전기", stage="boxed", field_id=_field(db))
    page = user_client.get("/solutions?stage=boxed").text
    pick = re.search(r'<select data-nav aria-label="묶는 기준">(.*?)</select>', page).group(1)
    assert re.findall(r">([^<]+)</option>", pick) == ["분야별", "준비 단계별", "사업방식별", "파트너별"] and pick.count(" selected") == 1
    assert "stage=boxed&amp;group=none" in pick, "기본 기준은 기억하지 않는다: 표로 바꾸면 묶지 않은 목록"
    user_client.get("/solutions?group=stage")
    assert list(_cards(user_client.get("/solutions").text)) == ["제안 준비됨"]
    user_client.get("/solutions?group=none")
    assert list(_cards(user_client.get("/solutions").text)) == ["환경"]
    assert 'aria-label="정렬"' not in page, "순서가 하나라 정렬 칸이 없다"


# ---- 순서와 파트너 이름 ----

@pytest.mark.parametrize("stored,shown", [
    ("(주)한빛소재", "한빛소재"), ("한빛소재(주)", "한빛소재"), ("㈜한빛소재", "한빛소재"), ("한빛소재 주식회사", "한빛소재"), ("주식회사 한빛 소재", "한빛 소재"),
    ("（주）한빛소재", "한빛소재"), ("( 주 ) 한빛소재", "한빛소재"), ("주식회사", "주식회사"), ("주안테크", "주안테크"), ("Hanbit", "Hanbit"),
])
def test_partner_label_drops_only_the_company_marker(stored, shown):
    assert solution_board.partner_label(Partner(name=stored)) == shown
    assert solution_board.partner_label(None) == ""


def test_items_follow_partner_name_then_solution_name_and_no_partner_last(user_client, db):
    field = _field(db)
    for name, partner in [("파트너 없음 나", None), ("숫자", "3대엔진"), ("영문 대", "Zeta"), ("영문 소", "alpha"), ("기호", "[별표]"), ("표지 뒤", "다솜(주)"),
                          ("표지 앞", "(주)나루"), ("원", "㈜가람"), ("하 솔루션", "가람 주식회사"), ("Zoom 솔루션", "(주)나루"), ("5번 솔루션", "(주)나루"), ("파트너 없음 가", None)]:
        _add(db, name, partner, field_id=field)
    page = user_client.get("/solutions").text
    assert [(n, p) for n, p, _d in _items(page)] == [
        ("원", "가람"), ("하 솔루션", "가람"), ("표지 앞", "나루"), ("Zoom 솔루션", "나루"), ("5번 솔루션", "나루"), ("표지 뒤", "다솜"),
        ("영문 소", "alpha"), ("영문 대", "Zeta"), ("숫자", "3대엔진"), ("기호", "[별표]"), ("파트너 없음 가", "–"), ("파트너 없음 나", "–")]
    assert 'title="(주)나루">나루</span>' in page and 'aria-label="파트너 없음">–</span>' in page
    dimmed = user_client.get("/solutions?q=영문").text
    assert [n for n, *_ in _items(dimmed)] == [n for n, *_ in _items(page)], "찾아도 자리는 그대로"
    table = re.findall(r'class="row-title"[^>]*>([^<]*)', user_client.get("/solutions?view=table").text)
    assert table == sorted(table), "표 보기의 이름순은 그대로"
    assert "(주)나루" in user_client.get("/solutions").text


@pytest.mark.parametrize("group", ["field", "stage", "business_type"])
def test_same_order_for_every_basis_but_partner(user_client, db, group):
    for name, partner in [("가", None), ("나", "하늘"), ("다", "가온")]:
        s = _add(db, name, partner, stage="boxed")
        s.business_types = [SolutionBusinessType(business_type="build")]
    db.commit()
    assert [n for n, *_ in _items(user_client.get(f"/solutions?group={group}").text)] == ["다", "나", "가"]


def test_grouped_by_partner_cards_follow_partner_name_and_show_the_field(user_client, db):
    field = _field(db)
    for name, partner in [("나", "㈜하늘"), ("가", "㈜하늘"), ("다", "Beta"), ("라", "7호기"), ("마", "(주)가온"), ("바", None)]:
        _add(db, name, partner, field_id=field if name != "다" else None)
    page = user_client.get("/solutions?group=partner").text
    assert _cards(page) == {"가온": (1, ["마"]), "하늘": (2, ["가", "나"]), "Beta": (1, ["다"]), "7호기": (1, ["라"]), "파트너 없음": (1, ["바"])}
    assert list(_cards(page)) == ["가온", "하늘", "Beta", "7호기", "파트너 없음"]
    assert {n: side for n, side, _d in _items(page)}["나"] == "환경" and {n: side for n, side, _d in _items(page)}["다"] == ontology.SOLUTION_FIELD_NONE


def test_cards_go_to_the_shortest_column():
    from app.solution_fields import Group

    cards = [Group(str(n), str(n), [0] * size, False) for n, size in enumerate((16, 12, 11, 9, 9, 5, 4))]
    assert [[n for n, _g in col] for col in solution_board.spread(cards)] == [[0, 5], [1, 4], [2, 3, 6]]
    assert [len(c) for c in solution_board.spread([])] == [0, 0, 0]


# ---- 흐리게·찾기·건수 ----

def test_stage_dims_the_rest_and_counts_only_matches(user_client, db):
    field = _field(db)
    _add(db, "맞음", stage="boxed", field_id=field)
    _add(db, "안 맞음", stage="hold", field_id=field)
    _add(db, "다른 분야", stage="hold")
    page = user_client.get("/solutions?stage=boxed").text
    assert {n: d for n, _p, d in _items(page)} == {"맞음": False, "안 맞음": True, "다른 분야": True}
    assert _cards(page)["환경"][0] == 1 and _cards(page)[ontology.SOLUTION_FIELD_NONE][0] == 0
    assert page.count('class="ov-card is-miss"') == 1 and page.count("(조건에 맞지 않음)") == 2 and "검색 결과 1건" in page
    tabs = re.search(r'<nav class="count-pick" aria-label="준비 단계">(.*?)</nav>', page, re.S).group(1)
    picks = {re.sub("<[^>]+>", "", name): (name.count('class="on"'), name.count("<i"), int(n)) for name, n in re.findall(r'<span class="cp-name">(.*?)</span> <b>(\d+)건</b>', tabs)}
    assert picks == {"전체": (0, 0, 3), "제안 준비됨": (4, 4, 1), "보류": (0, 0, 2)}, "이름 앞 막대로 어디까지 왔는지, 보류는 막대 없이. 0건 단계는 그리지 않는다"
    none = user_client.get("/solutions?q=없는말").text
    assert "조건에 맞는 항목이 없어요" in none and "조건 지우기" in none and "ov-item" not in none


def test_search_finds_partner_names_in_both_views(user_client, db):
    _add(db, "실내 공기질", "(주)가온전기")
    _add(db, "조명 제어", "라온라이팅")
    _add(db, "파트너 없는 것")
    db.scalars(select(Partner).where(Partner.name == "라온라이팅")).one().aliases = "빛나라"
    db.commit()
    for q, found in (("가온", "실내 공기질"), ("빛나라", "조명 제어")):
        assert [n for n, _p, d in _items(user_client.get(f"/solutions?view=board&q={q}").text) if not d] == [found]
        assert re.findall(r'class="row-title"[^>]*>([^<]*)', user_client.get(f"/solutions?view=table&q={q}").text) == [found]
    assert "조건에 맞는 항목이 없어요" in user_client.get("/solutions?view=board&q=%25").text, "찾는 글의 % 는 글자 그대로"


def test_partner_filter_link_works_on_the_board(user_client, db):
    s = _add(db, "하나", "가온전기")
    _add(db, "둘", "라온라이팅")
    page = user_client.get(f"/solutions?partner_id={s.partner_id}").text
    assert {n: d for n, _p, d in _items(page)} == {"하나": False, "둘": True} and "에 연결된 것만 보는 중" in page


def test_empty_board(user_client):
    page = user_client.get("/solutions").text
    assert "아직 등록된 솔루션이 없어요" in page and "묶는 기준" not in page and "data-solution-board" not in page


# ---- 안전: 특수문자·권한 ----

EVIL = '<img src=x onerror="alert(1)">\'&\u202e'


def test_special_characters_are_escaped_everywhere(user_client, db):
    f = db.get(SolutionField, _field(db))
    f.name = "<i>분야</i>"
    s = _add(db, EVIL, f"(주){EVIL}", field_id=f.id, summary=EVIL, usage_direction=EVIL, applicable_types=EVIL, tags=EVIL, created_by_id=_me(db).id)
    for url in ("/solutions", "/solutions?group=partner", f"/solutions/{s.id}/preview", "/solutions?q=%3Cimg"):
        page = user_client.get(url).text
        assert "<img" not in page and "<i>분야" not in page and "&lt;img src=x onerror=&#34;alert(1)&#34;&gt;&#39;&amp;" in page, url


def _preview(client, s):
    return client.get(f"/solutions/{s.id}/preview")


def test_preview_shows_what_the_list_shows(user_client, db):
    s = _add(db, "실내 공기질", "(주)가온전기", field_id=_field(db), stage="boxed", summary="환기를 조절해요", usage_direction="건물에 제안", applicable_types="오피스", tags="공기, 환기")
    s.business_types = [SolutionBusinessType(business_type="build", memo="메모는 상세에서")]
    db.add(Activity(title="회의", raw_text="x", date=date(2026, 12, 3), solutions=[s]))
    db.commit()
    r = _preview(user_client, s)
    for text in ("실내 공기질", "환기를 조절해요", "(주)가온전기", "제안 준비됨", "환경", "구축형", "건물에 제안", "오피스", "26.12.3", ">공기</span>", f'href="/solutions/{s.id}">상세 열기',
                 f'href="/proposals/new?solution_id={s.id}">제안 만들기', "data-ov-save disabled>수정", "data-ov-close"):
        assert text in r.text, text
    assert "메모는 상세에서" not in r.text and "<html" not in r.text and "delete" not in r.text


def test_preview_needs_a_login_and_an_existing_solution(client, user_client, db):
    s = _add(db, "솔루션")
    fresh = type(client)(client.app)
    assert fresh.get(f"/solutions/{s.id}/preview", follow_redirects=False).status_code in (302, 303, 401)
    assert user_client.get("/solutions/999999/preview").status_code == 404
    assert user_client.get("/solutions/abc/preview").status_code == 404


def test_preview_delete_only_for_owner_or_admin(user_client, admin_client, db):
    mine, other = _add(db, "내 것", created_by_id=_me(db).id), _add(db, "남의 것")
    assert f'data-confirm-post="/solutions/{mine.id}/delete"' in _preview(user_client, mine).text and "정말 삭제할까요?" in _preview(user_client, mine).text
    assert "data-confirm-post" not in _preview(user_client, other).text
    assert f'data-confirm-post="/solutions/{other.id}/delete"' in _preview(admin_client, other).text
    base = str(user_client.base_url).rstrip("/")
    r = user_client.post(f"/solutions/{mine.id}/delete", headers={"referer": f"{base}/solutions?stage=intake&view=board"}, follow_redirects=False)
    assert r.headers["location"].startswith("/solutions?stage=intake&view=board&notice=deleted"), "지운 뒤 보던 한눈판으로"
    assert user_client.post(f"/solutions/{other.id}/delete").status_code == 403


def test_preview_does_not_count_other_teams_records(app, db, client):
    """다른 팀 활동 기록·영업기회는 미리보기의 연결 건수와 최근 활동에 나오지 않는다 (팀 보기 범위)."""
    s = _add(db, "공용 솔루션")
    a, b = make_user(db, "team_a"), make_user(db, "team_b")
    a.team, b.team = Team(name="가팀"), Team(name="나팀")
    cust = Customer(name="고객")
    db.add(cust)
    db.flush()
    db.add_all([Activity(title="가팀 회의", raw_text="x", date=date(2026, 12, 7), solutions=[s], customers=[cust], created_by_id=a.id),
                Opportunity(name="가팀 건", customer_id=cust.id, solutions=[s], created_by_id=a.id, owner_user_id=a.id)])
    db.commit()
    seen = {}
    for name in ("team_a", "team_b"):
        c = type(client)(app)
        assert c.post("/login", data={"username": name, "password": "pw1234"}, follow_redirects=False).status_code == 303
        seen[name] = _preview(c, s).text
        page = c.get("/solutions").text
        assert "가팀" not in page[page.index("<main"):]
        assert name == "team_a" or "가팀" not in page, "메뉴에는 내 팀 이름만 보인다"
    assert "26.12.7" in seen["team_a"] and "26.12.7" not in seen["team_b"]
    assert "영업기회 1" in seen["team_a"] and "영업기회" not in seen["team_b"]


# ---- 많을 때 ----

def _count_queries(app, client, url):
    seen = []

    def grab(*a):
        seen.append(a[2])
    event.listen(app.state.engine, "before_cursor_execute", grab)
    try:
        assert client.get(url).status_code == 200
    finally:
        event.remove(app.state.engine, "before_cursor_execute", grab)
    return len(seen)


@pytest.mark.parametrize("url", ["/solutions", "/solutions?stage=intake&q=솔", "/solutions?group=partner"])
def test_queries_do_not_grow_with_solutions(app, user_client, db, url):
    for n in range(3):
        _add(db, f"솔루션 {n}", f"파트너 {n}", field_id=n + 1)
    user_client.get(url)
    few = _count_queries(app, user_client, url)
    db.add_all([Partner(name=f"새 파트너 {n}") for n in range(40)])
    db.flush()
    ids = list(db.scalars(select(Partner.id)))
    db.add_all([Solution(name=f"많은 솔루션 {n}", partner_id=ids[n % len(ids)], stage="intake", field_id=n % 6 + 1) for n in range(240)])
    db.commit()
    assert _count_queries(app, user_client, url) <= few + 1
    assert len(_items(user_client.get(url).text)) == 243, "쪽을 나누지 않고 모두 보인다"


# ---- 끌어서 분야 옮기기 (사용자 요청 2026-12-31) ----

def _move(client, s, field_id, rev=None, **more):
    return client.post(f"/solutions/{s.id}/field", data={"field_id": field_id or "", "_rev": guards.rev_of(s) if rev is None else rev, **more}, follow_redirects=False)


def test_move_saves_only_the_field_and_tells_where_the_row_goes(user_client, db, app):
    a, b = _field(db, "환경"), _field(db, "안전")
    s = _add(db, "센서", "(주)나루", field_id=a, stage="boxed", tags="가,나")
    first, last = _add(db, "카메라", "가람", field_id=b), _add(db, "점검", None, field_id=b)
    out = _move(user_client, s, b).json()
    assert out["text"] == "‘센서’ · ‘안전’ 분야로 옮겼어요." and out["back"] == str(a)
    assert out["now"]["order"] == [first.id, s.id, last.id] and out["now"]["label"] == "안전" and out["now"]["open"]
    db.refresh(s)
    assert (s.field_id, s.stage, s.tags, s.partner.name) == (b, "boxed", "가,나", "(주)나루") and out["now"]["rev"] == guards.rev_of(s)
    assert s.updated_by_id is not None
    card = next((app.state.settings.knowledge_dir / "solutions").glob(f"{s.id}*/card.md")).read_text(encoding="utf-8")
    assert "안전" in card and "환경" not in card, "지식 사본도 새 분야로"
    undone = _move(user_client, s, a, undo="1", seen=str(b)).json()
    assert undone["text"] == "‘센서’의 분야를 되돌렸어요." and "back" not in undone and undone["now"]["order"] == [s.id]


def test_move_to_no_field_and_back(user_client, db):
    a = _field(db)
    s = _add(db, "센서", field_id=a)
    out = _move(user_client, s, None).json()
    assert out["text"] == "‘센서’의 분야를 비웠어요." and out["now"]["field"] == "" and out["now"]["label"] == "분야 미지정"
    db.refresh(s)
    assert s.field_id is None
    again = _move(user_client, s, a).json()
    assert again["back"] == "" and again["now"]["field"] == str(a), "분야 없음에서 왔으면 되돌릴 곳도 분야 없음"
    db.refresh(s)
    assert _move(user_client, s, a).json()["text"] == "이미 그 분야에 있어요."


def test_move_never_overwrites_someone_else(user_client, admin_client, db):
    a, b, c = _field(db, "환경"), _field(db, "안전"), _field(db, "통신")
    s = _add(db, "센서", field_id=a)
    old = guards.rev_of(s)
    moved = _move(user_client, s, b).json()
    r = _move(admin_client, s, c, rev=old)
    assert r.status_code == 409 and "옮기지 않았어요" in r.json()["text"] and r.json()["now"]["field"] == str(b), "화면은 저장된 값에 맞춘다"
    db.refresh(s)
    _move(admin_client, s, c)
    late = _move(user_client, s, a, rev=moved["now"]["rev"], undo="1", seen=str(b))
    assert late.status_code == 409 and late.json()["text"] == "다른 사람이 분야를 바꿔서 되돌리지 않았어요."
    db.refresh(s)
    assert s.field_id == c
    before = guards.rev_of(s)
    s.name = "센서 2"
    db.commit()
    other = _move(user_client, s, a, rev=before, undo="1", seen=str(c))
    assert other.status_code == 409 and "다른 곳에서 이 솔루션이 바뀌어" in other.json()["text"]
    forced = _move(user_client, s, a, rev=before, _force="1")
    assert forced.status_code == 409, "강제 저장은 없다"
    assert _move(user_client, s, a, rev="").status_code == 400, "고침 표시가 없으면 받지 않는다"
    db.refresh(s)
    assert s.field_id == c


def test_move_checks_the_field_like_the_edit_form(user_client, db):
    a, off = _field(db, "환경"), _field(db, "옛 분야")
    s, kept = _add(db, "센서", field_id=a), _add(db, "카메라", field_id=off)
    db.get(SolutionField, off).active = False
    db.commit()
    for bad in (off, 999999, "9" * 30, "²", "-1", "1 or 1", "<b>"):
        r = _move(user_client, s, bad)
        assert r.status_code == 400 and "<b>" not in r.text and r.json()["now"]["field"] == str(a), bad
    page = user_client.get("/solutions").text
    assert f'data-drop="{a}"' in page and f'data-drop="{off}"' not in page, "사용을 끈 분야의 카드·막대에는 놓지 못한다"
    out = _move(user_client, kept, a).json()
    assert "back" not in out and "되돌릴 수 없어요" in out["text"]


def test_move_needs_a_login_a_real_number_and_a_solution(client, user_client, db):
    a, b = _field(db, "환경"), _field(db, "안전")
    s = _add(db, "센서", field_id=a)
    for number in ("999999", "9" * 30, "²"):
        assert user_client.post(f"/solutions/{number}/field", data={"field_id": b, "_rev": "x"}).status_code in (404, 422), number
    s.candidate_since = s.created_at
    db.commit()
    assert _move(user_client, s, b).status_code in (400, 404), "리서치 자료는 여기서 바꾸지 않는다"
    s.candidate_since = None
    db.commit()
    user_client.post("/logout")
    assert _move(client, s, b).status_code in (303, 401)
    db.refresh(s)
    assert s.field_id == a


def test_moves_do_not_ask_for_ai_checks(app, user_client, db, monkeypatch):
    calls = []
    monkeypatch.setattr(alignment, "request", lambda *a, **k: calls.append(a))
    a, b = _field(db, "환경"), _field(db, "안전")
    rows = [_add(db, f"솔루션 {n}", field_id=a) for n in range(5)]
    for s in rows:
        assert _move(user_client, s, b).status_code == 200
    assert calls == [] and db.scalar(select(func.count()).select_from(AIJob)) == 0


def test_only_the_field_board_has_places_to_drop(user_client, db):
    a, empty = _field(db, "환경"), _field(db, "<i>빈 분야</i>")
    s = _add(db, "센서", field_id=a)
    page = user_client.get("/solutions?group=none").text
    bar = page[page.index("data-ov-bar"):page.index("data-ov-toast")]
    assert f'data-drop="{empty}" title="&lt;i&gt;빈 분야' in bar and re.search(rf'data-drop="{a}" hidden', bar) and re.search(r'data-drop="">분야 미지정', bar)
    assert f'data-id="{s.id}" data-rev="{guards.rev_of(s)}"' in page
    for group in ("stage", "business_type", "partner"):
        other = user_client.get(f"/solutions?group={group}").text
        assert "data-drop" not in other and "data-ov-bar" not in other and f'data-group="{group}"' in other


def test_preview_picks_the_field(user_client, db):
    a, empty, off = _field(db, "환경"), _field(db, "빈 분야"), _field(db, "옛 분야")
    db.get(SolutionField, off).active = False
    s = _add(db, "센서", field_id=a)
    page = _preview(user_client, s).text
    pick = page[page.index("<select"):page.index("</select>")]
    assert f'data-rev="{guards.rev_of(s)}"' in pick and f'<option value="{a}" selected>환경' in pick and f'value="{empty}">빈 분야' in pick
    assert f'data-saved="{a}"' in pick
    assert re.search(r"<button[^>]* data-ov-save disabled>수정</button>", page) and f"/solutions/{s.id}/edit" not in page, "미리보기의 수정은 그 자리에서 저장한다 (바꾼 것이 없으면 잠김)"
    assert f'href="/solutions/{s.id}"' in page and f'href="/solutions/{s.id}/edit">고치기</a>' in user_client.get(f"/solutions/{s.id}").text, "다른 값은 상세 → 고치기"
    assert "옛 분야" not in pick and '<option value="">(분야 미지정)' in pick and '<label for="ov-field">' in page


def test_row_says_the_stage_with_a_bar_and_hold_with_a_word(user_client, db):
    _add(db, "반응 보는 중", stage="tapping")
    _add(db, "멈춘 것", stage="hold")
    page = user_client.get("/solutions").text
    marks = {name: mark for mark, name in re.findall(r'<span class="ov-stage"[^>]*>(.*?)</span><span class="ov-name"[^>]*>([^<]*)', page, re.S)}
    assert marks["반응 보는 중"].count('class="on"') == 2 and marks["반응 보는 중"].count("<i") == 4
    assert marks["멈춘 것"] == ontology.STAGES["hold"]
    assert page.count('<span class="sr-only">고객 반응 확인</span>') == 1, "화면 읽기에는 단계 이름을 글로"


def test_the_title_row_has_one_blue_button(user_client, admin_client, db):
    _add(db, "가나 솔루션")
    for url in ("/solutions?view=board", "/solutions?view=table"):
        head = re.search(r'<header class="page-header.*?</header>', user_client.get(url).text, re.S).group(0)
        assert re.findall(r'class="button primary[^"]*" href="([^"]+)', head) == ["/solutions/new"] and "/intake/new" not in head, head
        assert "분야 관리" not in head and "분야 관리" in admin_client.get(url).text, "분야 관리는 관리자에게만"
    board = user_client.get("/solutions?view=board").text
    assert re.search(r"<summary>분야별 · 조건</summary>", board), "무엇으로 묶었는지 보이고, 누르면 바꾼다"


def test_table_says_it_in_words(user_client, db):
    s = _add(db, "가나 솔루션", "라온", stage="survey", summary="한 줄 소개 <b>", origin_type="intake")
    db.add(SolutionBusinessType(solution_id=s.id, business_type=next(iter(ontology.BUSINESS_TYPES))))
    db.commit()
    page = user_client.get("/solutions?view=table").text
    row = re.search(r"<tbody>(.*?)</tbody>", page, re.S).group(1)
    assert 'class="badge' not in row and "한 줄 소개 &lt;b&gt;" in row and ontology.AI_GENERATED_LABEL in row
    assert next(iter(ontology.BUSINESS_TYPES.values())) in row and row.count("수요조사") == 2 and "활동 없음" in row
