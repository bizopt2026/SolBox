"""영업기회 목록의 새 모양 (모양 규칙 7-2, 2027-01-01): 건수 고르기, 급한 순, 네 칸 단계, 할 일과 때, 휴대폰 두 줄."""
import html as html_lib
import re
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from app import ontology, opportunities as opps
from app.models import Activity, Customer, Opportunity, User
from tests.conftest import make_user
from tests.css_tokens import resolved
from tests.test_team_visibility import _login, _team

TODAY = date.today()
CSS = resolved()


def _day(n):
    return None if n is None else TODAY + timedelta(days=n)


@pytest.fixture
def world(app, db):
    """A팀 kim·lee, B팀 park. 이름은 급한 차례의 번호다."""
    a, b = _team(db, "A팀"), _team(db, "B팀")
    for n, t in (("kim", a), ("lee", a), ("park", b)):
        make_user(db, n).team_id = t.id
    db.commit()
    ids = {u.username: u.id for u in db.query(User)}
    rows = [("9번", "discovery", "안내 보내기", 30, None), ("5번", "negotiating", "계약 조건 묻기", 9, 250_000_000), ("2번", "discovery", "견적 보내기", -2, None), ("7번", "won", "", None, 900_000_000), ("1번", "proposing", "일정 잡기", -20, 100_000_000),
            ("3번", "discovery", "", None, 50_000_000), ("6번", "proposing", "날짜 없는 일", None, None), ("4번", "proposing", "오늘 할 일", 0, None), ("8번", "lost", "", None, None)]
    for name, stage, step, due, amount in rows:
        c = Customer(name=f"{name} 고객")
        db.add(c)
        db.flush()
        db.add(Opportunity(name=name, customer_id=c.id, stage=stage, next_step=step, next_step_due=_day(due), amount=amount, owner_user_id=ids["kim"], created_by_id=ids["kim"]))
        db.commit()
    return {n: _login(app, n) for n in ("kim", "lee", "park")}


def _names(page):
    return re.findall(r'class="row-title" title="([^"]+)"', page)


def _cells(page):
    nav = re.search(r'<nav class="count-pick.*?</nav>', page, re.S)
    return {m[1]: (int(m[2]), re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", m[3])).strip()) for m in re.finditer(r'cp-name">([^<]+)</span> <b>(\d+)건</b>\s*<small[^>]*>(.*?)</small>', nav[0], re.S)} if nav else {}


def _row(page, name):
    return next(r for r in page.split("<tr>") if f'title="{name}"' in r)


def test_urgent_rows_come_first_and_other_sorts_stay(world):
    kim = world["kim"]
    assert _names(kim.get("/opportunities").text)[:7] == ["1번", "2번", "3번", "4번", "5번", "9번", "6번"]  # 지남 → 할 일 없음 → 오늘 → 앞날 → 날짜 없음
    assert set(_names(kim.get("/opportunities").text)[7:]) == {"7번", "8번"}  # 끝난 건은 늘 아래
    recent = _names(kim.get("/opportunities?sort=recent").text)
    assert recent[:2] == ["8번", "4번"]
    assert dict(ontology.LIST_SORTS["opportunity"])["urgent"] == "급한 순"


def test_urgent_order_and_needs_care_are_one_judgement(world, db):
    """급한 순의 맨 위 묶음 = "챙겨야 할 건". 둘 다 stale_reasons 로 판단한다: 지난 할 일 → 지난 결정될 날 → 할 일 없음 → 소식만 없음 → 오늘 → 앞날."""
    kim = world["kim"]
    kim_id = db.scalar(select(User.id).where(User.username == "kim"))

    def add(name, touched, **kw):
        c = Customer(name=f"{name} 고객")
        db.add(c)
        db.flush()
        o = Opportunity(name=name, customer_id=c.id, stage="proposing", owner_user_id=kim_id, created_by_id=kim_id, **kw)
        act = Activity(title="만남", raw_text="메모", date=_day(-touched), created_by_id=kim_id)
        act.opportunities.append(o)
        db.add_all([o, act])
        db.flush()
        o.created_at = datetime.combine(_day(-200), datetime.min.time())
        db.commit()

    add("조용한 건", 60, next_step="안부 묻기", next_step_due=_day(3))
    add("더 조용한 건", 90, next_step="안부 묻기", next_step_due=_day(40))
    add("수주일 지난 건", 1, next_step="결정 묻기", next_step_due=_day(2), expected_close=_day(-5))
    names = _names(kim.get("/opportunities").text)
    care = _names(kim.get("/opportunities?stale=1").text)
    assert care == ["1번", "2번", "수주일 지난 건", "3번", "더 조용한 건", "조용한 건"] and names[:len(care)] == care
    chip = re.search(r'class="chip stale-chip on"[^>]*>챙겨야 할 건 <b>(\d+)</b>', kim.get("/opportunities?stale=1").text)
    assert int(chip[1]) == len(care) and names[len(care)] == "4번"
    rows, touches = db.query(Opportunity).all(), {}
    touches = opps.last_touches(db, rows, opps.activity_touches(db, rows))
    for o in rows:
        assert (opps.urgent_key(o, TODAY, touches[o.id])[0] < 4) == bool(opps.stale_reasons(o, TODAY, touches[o.id])), o.name


def test_count_pick_says_count_and_amount_per_stage(world):
    kim = world["kim"]
    page = kim.get("/opportunities").text
    cells = _cells(page)
    assert {k: v[0] for k, v in cells.items()} == {"전체": 9, "발굴": 3, "제안 중": 3, "협상": 1, "수주": 1}
    assert cells["전체"][1].startswith("진행 중 4억") and "금액 없는 4건 빼고" in cells["전체"][1]  # 끝난 건의 금액은 더하지 않는다
    assert cells["전체"][1].endswith("실패 1건 포함") and cells["전체"][0] == sum(v[0] for k, v in cells.items() if k != "전체") + 1  # 칸이 없는 건은 전체 칸이 말한다
    assert cells["수주"][1] == "9억 원" and cells["협상"][1] == "2억 5천만 원"
    nav = re.search(r'<nav class="count-pick.*?</nav>', page, re.S)[0]
    for href, name in re.findall(r'<a href="([^"]+)"[^>]*><span class="cp-name">([^<]+)', nav):
        assert len(_names(kim.get(href.replace("&amp;", "&")).text)) == cells[name][0], name
    assert "six" not in nav.split(">")[0]
    lost = kim.get("/opportunities?stage=lost").text  # 막대에 없는 단계를 보고 있으면 그 칸도 (여섯 칸은 두 줄)
    assert _cells(lost)["실패"][0] == 1 and 'class="count-pick six"' in lost


def test_other_team_sees_no_rows_and_no_counts(world):
    """건수와 금액도 보는 사람이 볼 수 있는 건으로만 센다."""
    page = world["park"].get("/opportunities").text
    assert _names(page) == [] and _cells(page) == {} and "4억" not in page
    assert _cells(world["lee"].get("/opportunities").text) == _cells(world["kim"].get("/opportunities").text)


def test_row_says_the_task_and_when(world):
    page = world["kim"].get("/opportunities").text
    late, empty, today = _row(page, "1번"), _row(page, "3번"), _row(page, "4번")
    assert "일정 잡기" in late and "20일 지남" in late and 'class="late"' in late and "next-link" not in late  # 할 일이 적혀 있으면 그 할 일과 때만
    assert ">할 일 적기</a>" in empty and "?do=next#next-step" in empty and empty.split('class="col-sec c-next"')[1].split("</td>")[0].count("<a ") == 1  # 하나만
    assert "<b>오늘</b>" in today
    assert "badge" not in page[page.index("<tbody>"):page.index("</tbody>")]  # 줄 배지는 없다


def test_stage_is_four_cells_and_words(world):
    page = world["kim"].get("/opportunities").text
    on = {n: _row(page, n).split('class="col-sec c-stage"')[1].split("</td>")[0] for n in ("2번", "1번", "5번", "7번", "8번")}
    assert [on[n].count('class="on"') for n in ("2번", "1번", "5번", "7번")] == [1, 2, 3, 4]
    assert all('class="stage-cells" aria-hidden="true"' in on[n] for n in ("2번", "7번"))
    assert "stage-cells" not in on["8번"] and "실패" in on["8번"]


def test_head_has_one_primary_and_text_links(world):
    page = world["kim"].get("/opportunities").text
    head = page.split('<header class="page-header')[1].split("</header>")[0]
    assert head.count("button primary") == 1 and 'aria-label="영업기회 만들기"' in head
    assert ">보드</a>" in head and ">분석</a>" in head and ">표</a>" not in head
    assert "ph-sub" not in head and "도움말" not in head
    main = page[page.index("<main"):]
    assert main.count("button primary") == 1


@pytest.mark.parametrize("url", ["/customers", "/projects", "/partners", "/proposals", "/contracts", "/needs", "/bms", "/solutions", "/solutions?view=table", "/reports", "/initiatives", "/strategies", "/activities"])
def test_no_list_explains_itself_under_the_title(user_client, url):
    head = user_client.get(url).text.split('<header class="page-header')[1].split("</header>")[0]
    assert "ph-sub" not in head and "도움말" not in head


def test_phone_shows_two_lines_per_row():
    phone = next(x for x in CSS[CSS.index("\n.count-pick {"):].split("@media (max-width: 600px)")[1:] if ".count-pick small" in x)
    assert ".count-pick small { display: none; }" in phone and "repeat(3, minmax(0, 1fr))" in phone
    assert re.search(r"\.line-table \.lt-low \{ display: flex;", phone) and ".line-table .lt-side { display: block;" in phone
    assert "> .tool-more:not([open])) > .tool-search:not(.has-q) { display: none; }" in phone  # 찾기 칸은 화면에 하나 (여러 개 고르기는 어느 폭에서나 조건 안)
    assert "min-height: 44px" in phone.split(".count-pick a, .count-pick .cp-cell {")[1].split("}")[0]


def test_find_row_says_the_order_and_keeps_every_tool(world):
    page = world["kim"].get("/opportunities").text
    tools = page[page.index('<div class="tools tools-plain">'):page.index('class="tablewrap"')]
    assert "<summary>급한 순 · 조건</summary>" in tools and '<a href="/opportunities" aria-current="true">급한 순</a>' in tools and "여러 개 고르기" in tools
    inside = tools[tools.index('<details class="tool-more">'):]
    assert "여러 개 고르기" in inside and ">이름순</a>" in inside and "<select data-nav" not in tools  # 정렬과 여러 개 고르기는 "조건" 하나 안에
    assert 'class="search tool-search"' in tools and 'class="search tool-search has-q"' in world["kim"].get("/opportunities?q=번").text  # 찾은 말이 있으면 휴대폰에서도 찾기 칸이 보인다
    for page in (world["kim"].get("/opportunities?sort=name").text,):
        assert "<summary>이름순 · 조건</summary>" in page and re.search(r'<a href="[^"]*sort=name" aria-current="true">이름순</a>', page)


def _chips(page: str) -> dict[str, tuple[int, str, bool]]:
    box = page.split('class="tool-chips">')[1].split("</div>")[0]
    return {m[3].strip(): (int(m[4]), html_lib.unescape(m[2]), m[1].endswith(" on")) for m in re.finditer(r'<a class="(chip[^"]*)" href="([^"]*)"[^>]*>([^<]+)<b>(\d+)</b>', box)}


def test_two_chips_split_late_from_no_task_and_count_what_they_open(world, db):
    """칩은 "날짜 지남"(할 일이나 결정될 날)과 "할 일 없음" 둘. 둘 다 맞는 건은 날짜 지남에만 세고, 칩의 수 = 누르면 나오는 줄 수. 켜진 칩이 있어도, 다른 조건을 함께 걸어도 같다."""
    kim, kim_id = world["kim"], db.scalar(select(User.id).where(User.username == "kim"))
    c = Customer(name="다라시")
    db.add(c)
    db.flush()
    db.add_all([Opportunity(name="둘 다인 건", customer_id=c.id, stage="negotiating", owner_user_id=kim_id, expected_close=_day(-3), created_by_id=kim_id),
                Opportunity(name="남의 늦은 건", customer_id=c.id, stage="proposing", next_step="회신", next_step_due=_day(-1))])
    db.commit()
    chips = _chips(kim.get("/opportunities").text)
    assert list(chips) == ["내 담당", "날짜 지남", "할 일 없음"]
    for base in ("/opportunities", "/opportunities?who=mine", "/opportunities?stage=proposing", "/opportunities?stale=late", "/opportunities?stale=none&who=mine", "/opportunities?stale=1", "/opportunities?q=번"):
        for name, (n, href, on) in _chips(kim.get(base).text).items():
            shown = _names(kim.get(base if on else href).text)
            assert len(shown) == n, (base, name)
    late, none = (_names(kim.get(f"/opportunities?stale={x}").text) for x in ("late", "none"))
    assert "둘 다인 건" in late and "남의 늦은 건" in late and not set(late) & set(none)
    board = kim.get("/opportunities?view=board").text
    assert {k: v[0] for k, v in _chips(board).items()} == {k: v[0] for k, v in chips.items()} and "view=board" in _chips(board)["날짜 지남"][1]


def test_chips_of_nothing_are_not_drawn_and_old_address_still_works(world, db):
    kim = world["kim"]
    for o in db.query(Opportunity):
        if o.stage in ontology.OPPORTUNITY_OPEN_STAGES:
            o.next_step, o.next_step_due, o.expected_close = "회신", _day(3), None
    db.commit()
    assert list(_chips(kim.get("/opportunities").text)) == ["내 담당"]
    page = kim.get("/opportunities?stale=none").text
    assert _chips(page)["할 일 없음"] [::2] == (0, True) and "조건 지우기" in page  # 켜 둔 칩은 0건이어도 남아 끌 수 있다
    assert kim.get("/opportunities?stale=이상한값").status_code == 200


def test_home_win_step_opens_the_list_ready_to_pick(world):
    """홈 처음 안내의 "수주로 바꾸기": 위에 "수주한 건을 고르세요", 줄마다 "수주로 바꾸기". 끝난 건에는 없고, 그냥 연 목록에는 나오지 않는다."""
    from app.routers.home import GUIDE_STEPS

    kim = world["kim"]
    url = next(href for name, _, href in GUIDE_STEPS if name == "수주로 바꾸기")
    page = kim.get(url).text
    assert "수주한 건을 고르세요" in page and "여러 개 고르기" not in page and "할 일 적기" not in page
    ids = set(re.findall(r'href="/opportunities/(\d+)/close\?to=won"', page))
    assert len(ids) == len(_names(page)) == 7
    assert "왜 이겼나요" in kim.get(f"/opportunities/{ids.pop()}/close?to=won").text
    won = kim.get("/opportunities?pick=won&stage=won").text
    assert _names(won) and "close?to=won" not in won
    plain = kim.get("/opportunities").text
    assert "수주한 건을 고르세요" not in plain and "close?to=won" not in plain


def test_pick_mode_with_nothing_open_says_what_comes_first(user_client):
    page = user_client.get("/opportunities?stage=open&pick=won").text
    assert "아직 진행 중인 영업기회가 없어요" in page and 'href="/opportunities/new"' in page and "조건 지우기" not in page and "수주한 건을 고르세요" not in page


def test_rows_leave_out_what_says_nothing_new(world, db):
    """30일이 안 된 연락은 적지 않고, 내 담당만 볼 때는 담당 칸이 없다."""
    kim, kim_id = world["kim"], db.scalar(select(User.id).where(User.username == "kim"))
    o = db.scalar(select(Opportunity).where(Opportunity.name == "5번"))
    act = Activity(title="만남", raw_text="메모", date=_day(-4), created_by_id=kim_id)
    act.opportunities.append(o)
    db.add(act)
    db.commit()
    page = kim.get("/opportunities").text
    assert "4일 전 연락" not in page and "<th class=\"col-sec\">담당</th>" in page
    assert "<th class=\"col-sec\">담당</th>" not in kim.get("/opportunities?who=mine").text
    act.date = _day(-45)
    o.created_at = datetime.combine(_day(-60), datetime.min.time())
    db.commit()
    assert "45일째 연락 없음" in kim.get("/opportunities").text
