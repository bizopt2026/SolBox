"""받은 함 › 팀 대화 (2026-12-31, 디자인팀 기준 5번): 나를 부른 글 / 내가 있는 대화 / 우리 팀 전체, 메뉴·탭·홈의 숫자, 모두 읽음.
숫자와 줄은 `visibility.chat_visible` 을 거친다: 다른 팀 대화, 볼 수 없게 된 기록, 팀을 옮기거나 지운 뒤의 글은 줄에도 숫자에도 없다."""
import re

from sqlalchemy import event, func, select

from app import team_chat
from app.models import Opportunity, TeamChatMention, TeamChatMessage, TeamChatRead, User
from tests.conftest import make_user
from tests.test_team_chat import _say, world  # noqa: F401  (world 는 fixture)
from tests.test_team_chat_work import _last, _make
from tests.test_team_visibility import _login


def _rows(client, view=""):
    html = client.get("/team-chat" + (f"?view={view}" if view else "")).text
    return [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r)).strip() for r in re.findall(r"<li><a href=\"[^\"]*\">\s*<span class=\"av\".*?</li>", html, re.S)]


def _hrefs(client, view=""):
    return re.findall(r'<li><a href="([^"]*#chat-m-\d+)">', client.get("/team-chat" + (f"?view={view}" if view else "")).text)


def _badge(client, url="/help"):
    m = re.search(r'href="/memos"[^>]*>.*?</a>', client.get(url).text, re.S)
    b = re.search(r'aria-label="([^"]*)">(\d+)</span>', m[0])
    return b.groups() if b else None


def _call(app, w, body="@lee 봐 주세요", code="customer", obj=None, who="kim", to="lee"):
    assert _say(_login(app, who), code, obj or w["cust"], body, w["a"], to=str(w[to].id)).status_code == 303


def test_three_views(app, db, world):
    w = world
    _call(app, w, "@lee <b>첫 부름</b>")
    _call(app, w, "@lee 둘째 부름")
    _say(_login(app, "boss"), "opportunity", w["A"]["opportunity"], "기회 이야기", w["a"])
    lee = _login(app, "lee")
    me = _rows(lee)
    assert len(me) == 2 and "둘째 부름" in me[0] and "첫 부름" in me[1] and all("새 글" in r and "고객" in r for r in me)  # 글마다 한 줄, 최근 것이 위
    assert "&lt;b&gt;첫 부름" in lee.get("/team-chat").text
    assert len(_rows(lee, "joined")) == 1 and "둘째 부름" in _rows(lee, "joined")[0]  # 대화마다 한 줄 (마지막 글)
    assert len(_rows(lee, "team")) == 2 and "기회 이야기" in _rows(lee, "team")[0]
    kim = _login(app, "kim")
    assert _rows(kim) == [] and "아직 온 글이 없어요" in kim.get("/team-chat").text
    assert len(_rows(kim, "joined")) == 1 and "나: @lee 둘째 부름" in _rows(kim, "joined")[0] and "새 글" not in _rows(kim, "joined")[0]  # 내가 쓴 대화
    boss = _login(app, "boss")
    assert ["기회 이야기" in r for r in _rows(boss, "joined")] == [True]
    assert lee.get("/team-chat?view=nope&page=99").status_code == 200


def test_empty_words_and_no_team(app, db, world):
    lee = _login(app, "lee")
    assert "아직 글을 쓴 대화가 없어요" in lee.get("/team-chat?view=joined").text
    team = lee.get("/team-chat?view=team").text
    assert "우리 팀 대화가 아직 없어요" in team and "고객이나 영업기회 화면에서 팀에 글을 남길 수 있어요." in team
    none = _login(app, "choi").get("/team-chat").text
    assert team_chat.NO_TEAM in none and "모두 읽음" not in none
    assert "모두 읽음" not in lee.get("/team-chat").text  # 읽을 글이 없으면 버튼도 없다 (새 모양 2027-01-01)


def test_numbers_on_the_menu_tab_and_home(app, db, world):
    w = world
    lee = _login(app, "lee")
    assert _badge(lee) is None and "나를 부른 글" not in lee.get("/").text
    _call(app, w)
    _call(app, w)
    assert _badge(lee) == ("나를 부른 글 2개", "2")
    assert re.search(r'data-work="chat">나를 부른 글 <b>2</b>', lee.get("/").text)
    assert _badge(lee, "/") == ("나를 부른 글 2개", "2")
    page = lee.get("/team-chat").text
    assert re.search(r'<a href="/team-chat" aria-current="page">팀 대화 <span class="nav-badge" role="img" aria-label="나를 부른 글 2개">2</span>', page)
    assert page.index('<a href="/memos">받은 메모') < page.index('<a href="/intake">올린 파일') < page.index('<a href="/team-chat" aria-current="page">팀 대화')
    assert re.search(r'<span class="m-open">메뉴</span><span class="m-close">닫기</span> <span class="nav-badge m-open"[^>]*>2</span></summary>', page)
    assert _badge(_login(app, "kim")) is None  # 부른 사람에게는 없다
    from app.models import Intake

    db.add(Intake(status="ready", created_by_id=w["lee"].id))
    db.commit()
    assert _badge(lee) == ("확인 대기 1건, 나를 부른 글 2개", "3")


def test_read_all_clears_only_my_calls(app, db, world):
    w = world
    _call(app, w)
    _call(app, w, "@boss 확인", to="boss")
    lee, boss = _login(app, "lee"), _login(app, "boss")
    r = lee.post("/team-chat/read-all", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/team-chat?notice=chat_all_read")
    assert _badge(lee) is None and "새 글" not in _rows(lee)[0]
    assert _badge(boss) == ("나를 부른 글 1개", "1")
    assert db.scalar(select(func.count()).select_from(TeamChatRead)) == 0 and "새 글" in _rows(lee, "joined")[0]  # 대화의 읽은 곳은 그대로


def test_opening_the_chat_lowers_the_number(app, db, world):
    w = world
    _call(app, w)
    lee = _login(app, "lee")
    lee.post(f"/team-chat/customer/{w['cust'].id}/read", data={"last": str(_last(db))})
    assert _badge(lee) is None and "새 글" not in _rows(lee, "team")[0]


def test_made_into_work(app, db, world):
    w = world
    _call(app, w)
    lee = _login(app, "lee")
    mid = _last(db)
    lee.post(f"/team-chat/customer/{w['cust'].id}/read", data={"last": str(mid)})
    assert "처리함" not in _rows(lee)[0]
    assert _make(lee, mid, owner=w["lee"]).status_code == 303
    assert "처리함" in _rows(lee)[0] and "처리함" in _rows(lee, "team")[0]


def test_row_opens_that_message_even_when_old(app, db, world):
    w = world
    _call(app, w, "@lee 옛 글")
    mid = _last(db)
    lee = _login(app, "lee")
    page = f"/customers/{w['cust'].id}"
    assert _hrefs(lee) == [f"{page}#chat-m-{mid}"]
    chat_id = db.scalar(select(TeamChatMessage.chat_id))
    db.add_all([TeamChatMessage(chat_id=chat_id, author_id=w["kim"].id, body=f"글 {i}") for i in range(120)])
    db.commit()
    href = _hrefs(lee)[0]
    assert href == f"{page}?chat_n=121#chat-m-{mid}"
    assert f'id="chat-m-{mid}"' in lee.get(href.split("#")[0]).text and f'id="chat-m-{mid}"' not in lee.get(page).text


def test_other_teams_never_see_rows_or_numbers(app, db, world):
    w = world
    _call(app, w, "@lee 비밀이야기")
    _call(app, w, "@lee 비밀이야기", "opportunity", w["A"]["opportunity"])
    head = make_user(db, "bhead", role="admin")
    head.team_id = w["b"].id
    db.commit()
    for name in ("park", "bhead", "choi"):  # 다른 팀, 다른 팀 관리자, 팀 없음
        c = _login(app, name)
        for view in ("me", "joined", "team"):
            assert "비밀이야기" not in c.get(f"/team-chat?view={view}").text, (name, view)
        assert _badge(c) is None
    moved = db.get(User, w["lee"].id)
    moved.team_id = w["b"].id  # 팀을 옮기면 예전 팀에서 불린 글은 줄에도 숫자에도 없고, 모두 읽음도 건드리지 않는다
    db.commit()
    lee = _login(app, "lee")
    assert _badge(lee) is None and _rows(lee) == [] and _rows(lee, "joined") == [] and _rows(lee, "team") == []
    lee.post("/team-chat/read-all")
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(TeamChatMention).where(TeamChatMention.read_at.is_not(None))) == 0


def test_record_i_can_no_longer_see(app, db, world):
    w = world
    _call(app, w, "@lee 담당이 바뀔 기회", "opportunity", w["A"]["opportunity"])
    lee = _login(app, "lee")
    assert len(_rows(lee)) == 1 and _badge(lee)
    o = db.get(Opportunity, w["A"]["opportunity"].id)
    o.owner_user_id = o.created_by_id = w["park"].id
    db.commit()
    assert _rows(lee) == [] and _rows(lee, "team") == [] and _badge(lee) is None


def test_query_count_does_not_grow(app, db, world):
    w = world
    lee = _login(app, "lee")

    def count(view):
        seen = []
        hook = lambda *a: seen.append(a[2])  # noqa: E731
        engine = db.get_bind()
        event.listen(engine, "before_cursor_execute", hook)
        lee.get(f"/team-chat?view={view}")
        event.remove(engine, "before_cursor_execute", hook)
        return len(seen)

    _call(app, w)
    before = {v: count(v) for v in ("me", "joined", "team")}
    for i in range(12):
        _call(app, w, f"@lee {i}")
    assert {v: count(v) for v in before} == before


def test_long_list_is_paged(app, db, world):
    w = world
    _call(app, w)
    chat_id = db.scalar(select(TeamChatMessage.chat_id))
    for i in range(60):
        m = TeamChatMessage(chat_id=chat_id, author_id=w["kim"].id, body=f"@lee 글{i}")
        db.add(m)
        db.flush()
        db.add(TeamChatMention(message_id=m.id, user_id=w["lee"].id))
    db.commit()
    lee = _login(app, "lee")
    assert len(_rows(lee)) == 50 and "page=2" in lee.get("/team-chat").text
    assert lee.get("/team-chat?page=2").text.count('class="t-inbox-main"') == 11


def test_phone_heading_says_who_reads_in_one_short_line(app, db, world):
    w = world
    kim = _login(app, "kim")
    for page in (f"/customers/{w['cust'].id}", f"/solutions/{w['sol'].id}", f"/opportunities/{w['A']['opportunity'].id}"):
        assert "<small>팀 대화 · A팀만 봐요.</small>" in kim.get(page).text, page


def test_row_text_drops_my_name_only_at_the_front(app, db, world):
    called = [(1, "김가"), (2, "김가람")]
    cut = team_chat._without_my_name
    assert cut("@김가람 @김가 봐 주세요", called, 2) == "@김가 봐 주세요"
    assert cut("@김가람, 봐 주세요 @김가람", called, 2) == "봐 주세요 @김가람"
    assert cut("@김가람 봐 주세요", called, 1) == "@김가람 봐 주세요"  # 남을 부른 것
    assert cut("@김가람", called, 2) == "@김가람"  # 부르기만 한 글
    assert cut("@김가람 봐", [], 2) == "@김가람 봐"  # 이름만 쓴 글은 부른 것이 아니다
    w = world
    _call(app, w, "@lee 봐 주세요")
    lee = _login(app, "lee")
    assert "kim: 봐 주세요" in _rows(lee)[0] and "kim: 봐 주세요" in _rows(lee, "team")[0]
    assert '<span class="t-me">@lee</span>' in lee.get(f"/customers/{w['cust'].id}").text  # 대화 안의 글은 그대로


def test_home_sentence_counts_the_calls(app, db, world):
    from app.routers.home import summary_sentence

    assert summary_sentence(0, 0, 2) == "나를 부른 글이 2개 있어요"
    assert summary_sentence(1, 2, 3) == "기한이 지난 일 1건, 확인할 파일 2건, 나를 부른 글 3개가 있어요"
    lee = _login(app, "lee")
    assert "나를 부른 글" not in lee.get("/?rows=all").text.split('class="ph-sub"')[1].split("</p>")[0]  # 요약 문장은 모두 보기에, 홈은 메뉴의 수로 (2027-01-01)
    _call(app, world)
    page = lee.get("/?rows=all").text
    assert "나를 부른 글 1개가 있어요" in page.split('class="ph-sub"')[1].split("</p>")[0]


def test_making_work_never_touches_minutes_waiting_for_the_recorder(app, db, world):
    """확인 전 회의록에는 기록한 본인만 후속 조치·니즈를 더한다: 같은 고객의 팀 대화에서 후속 조치를 만들어도 그 기록에는 붙지 않는다."""
    from app import visibility
    from app.models import Activity, CustomerNeed, FollowUp

    w = world
    a = Activity(kind="other", title="확인 전 회의록", raw_text="", summary_md="요지", team_id=w["a"].id, created_by_id=w["kim"].id, review_state="pending", customers=[w["cust"]])
    db.add(a)
    db.commit()
    _call(app, w)
    lee = _login(app, "lee")
    assert _make(lee, _last(db), owner=w["lee"]).status_code == 303
    db.expire_all()
    with visibility.all_chat_work(db):
        made = db.scalars(select(FollowUp).join(Activity, Activity.id == FollowUp.activity_id).where(Activity.from_team_chat.is_(True))).all()
        assert len(made) == 1 and made[0].activity_id != a.id
        assert db.scalar(select(func.count()).select_from(FollowUp).where(FollowUp.activity_id == a.id)) == 0
    assert db.scalar(select(func.count()).select_from(CustomerNeed).where(CustomerNeed.activity_id == a.id)) == 0 and db.get(Activity, a.id).review_state == "pending"


def test_three_inbox_tabs_stay_together(app, db, world):
    lee = _login(app, "lee")
    for here in ("/memos", "/intake", "/team-chat"):
        tabs = re.search(r'<nav class="viewtog scope-tog.*?</nav>', lee.get(here).text, re.S)[0]
        assert re.findall(r'href="([^"]+)"', tabs) == ["/memos", "/intake", "/team-chat"] and f'href="{here}" aria-current="page"' in tabs
