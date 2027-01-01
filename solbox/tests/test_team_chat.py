"""팀 대화 ① 기록 옆 대화 (2026-12-31 사용자 결정, app/team_chat.py): 대화는 기록 + 팀마다 하나이고 **관리자와 "다른 팀 기록 보기"를 켠 사람도 자기 팀 것만** 본다.
읽기·쓰기 막힘, 팀 없는 사람, 동시에 첫 글, 두 번 누르기, 읽은 곳, 고객 합치기, 기록 지우기, 팀 지우기, 지식 사본·검색에 넣지 않기."""
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, inspect, select

from app import impact, merge, ontology, team_chat, teams, visibility
from app.models import (Activity, Customer, Opportunity, Partner, Solution, Team, TeamChat, TeamChatMention, TeamChatMessage, TeamChatRead, User)
from tests.conftest import make_user, nloc
from tests.css_tokens import expand
from tests.test_team_visibility import _login, _world

JS = {"X-Team-Chat": "1"}
APP = Path(__file__).parent.parent / "app"


@pytest.fixture
def world(app, db):
    """A팀 kim·lee, B팀 park, 팀 없는 choi + A팀 관리자 boss, A팀 "다른 팀 기록 보기" wide."""
    w = _world(app, db)
    boss, wide = make_user(db, "boss", role="admin"), make_user(db, "wide")
    boss.team_id = wide.team_id = w["a"].id
    wide.view_all_teams = True
    w["sol"] = Solution(name="공용솔루션")
    db.add(w["sol"])
    db.commit()
    w.update(boss=boss, wide=wide)
    return w


def _say(client, code, obj, text, team, follow=False, headers=None, **extra):
    return client.post(f"/team-chat/{code}/{obj.id}", data={"text": text, "team": str(team.id if hasattr(team, "id") else team), **extra},
                       headers=headers or {}, follow_redirects=follow)


def _bodies(db):
    db.expire_all()
    return list(db.scalars(select(TeamChatMessage.body).order_by(TeamChatMessage.id)))


# ---- 쓰고 읽기 ----

def test_team_mates_share_one_chat_per_record(app, db, world):
    w = world
    kim, lee = _login(app, "kim"), _login(app, "lee")
    for code, obj, page in (("customer", w["cust"], "/customers/"), ("opportunity", w["A"]["opportunity"], "/opportunities/"), ("solution", w["sol"], "/solutions/")):
        r = _say(kim, code, obj, f"{code} 첫 글", w["a"])
        assert r.status_code == 303 and r.headers["location"].startswith(f"{page}{obj.id}?notice=chat_sent") and r.headers["location"].endswith("#team-chat")
        assert _say(lee, code, obj, f"{code} 둘째 글", w["a"]).status_code == 303
        html = kim.get(f"{page}{obj.id}").text
        assert f"{code} 첫 글" in html and f"{code} 둘째 글" in html
        chat = re.search(r'<section class="card t-card boxed" id="team-chat".*?</section>', html, re.S).group(0)  # 화면의 다른 카드(변경 이력 등)에도 이름이 있으므로 대화 칸만 본다
        assert f"{code} 첫 글" in chat and f"{code} 둘째 글" in chat
        assert chat.index("<b>나</b>") < chat.index("<b>lee</b>")  # 내 글은 "나", 쓴 순서대로
    assert db.scalar(select(func.count(TeamChat.id))) == 3  # 기록마다 하나


def test_note_tells_who_can_read(app, db, world):
    kim = _login(app, "kim")
    assert "고객 기록은 모든 팀이 보지만 이 대화는 A팀만 봐요." in kim.get(f"/customers/{world['cust'].id}").text
    assert "솔루션 기록은 모든 팀이 보지만 이 대화는 A팀만 봐요." in kim.get(f"/solutions/{world['sol'].id}").text
    html = kim.get(f"/opportunities/{world['A']['opportunity'].id}").text
    assert "A팀만 봐요." in html and "기록은 모든 팀이 보지만" not in html
    assert "아직 글이 없어요. 첫 글을 남겨 보세요." in html


def test_text_is_shown_as_typed_and_never_as_html(app, db, world):
    kim = _login(app, "kim")
    _say(kim, "customer", world["cust"], "<script>alert(1)</script>\r\nhttp://example.test 둘째 줄", world["a"])
    html = kim.get(f"/customers/{world['cust'].id}").text
    assert "<script>alert(1)" not in html and "&lt;script&gt;alert(1)" in html
    assert 'href="http://example.test' not in html  # 주소를 링크로 바꾸지 않는다
    assert _bodies(db) == ["<script>alert(1)</script>\nhttp://example.test 둘째 줄"]
    source = "".join(p.read_text(encoding="utf-8") for p in (APP / "templates/team_chat").glob("*.html"))
    assert "| safe" not in source and "|safe }}" not in source


# ---- 다른 팀은 관리자도 못 본다 ----

def test_other_team_chat_is_hidden_from_everyone_outside(app, db, world):
    """관리자·"다른 팀 기록 보기"를 켠 사람도: 상세 화면, 글 목록 조각, 되묻기 글, 확인 화면, 지우기 어디에도 B팀 글과 건수가 나오지 않는다."""
    w = world
    park = _login(app, "park")
    for code, obj in (("customer", w["cust"]), ("solution", w["sol"]), ("opportunity", w["B"]["opportunity"])):
        for i in range(3):
            assert _say(park, code, obj, f"B팀비밀{i}", w["b"]).status_code == 303
    secret = db.scalar(select(TeamChatMessage.id))
    for who in ("boss", "wide", "kim", "choi"):
        c = _login(app, who)
        for url in (f"/customers/{w['cust'].id}", f"/solutions/{w['sol'].id}", f"/team-chat/customer/{w['cust'].id}/list", f"/customers/{w['cust'].id}/delete",
                    "/search?q=B팀비밀", "/", "/activities", "/ai/threads"):
            r = c.get(url)
            assert "B팀비밀0" not in r.text and "팀 대화 글 3개" not in r.text, (who, url)  # 검색 화면은 찾은 말을 그대로 되비추므로 뒤 숫자까지 본다
        # 글 하나를 가리키는 주소는 관리자도 404 (GET 확인 화면·POST 지우기)
        assert c.get(f"/team-chat/messages/{secret}/delete").status_code == 404
        assert c.post(f"/team-chat/messages/{secret}/delete", headers=JS).status_code == 404
    assert len(_bodies(db)) == 9
    assert "B팀비밀0" in park.get(f"/customers/{w['cust'].id}").text


def test_admin_sees_other_teams_record_but_talks_in_own_team(app, db, world):
    w = world
    opp = w["B"]["opportunity"]
    _say(_login(app, "park"), "opportunity", opp, "B팀 이야기", w["b"])
    boss = _login(app, "boss")
    assert "B팀 이야기" not in boss.get(f"/opportunities/{opp.id}").text
    assert _say(boss, "opportunity", opp, "A팀 관리자 글", w["a"]).status_code == 303
    assert "A팀 관리자 글" in _login(app, "wide").get(f"/opportunities/{opp.id}").text  # 같은 A팀이고 그 기록을 볼 수 있는 사람
    assert "A팀 관리자 글" not in _login(app, "park").get(f"/opportunities/{opp.id}").text
    # kim 은 A팀이지만 B팀 영업기회를 볼 수 없다: 대화도 볼 수 없고 쓸 수도 없다
    kim = _login(app, "kim")
    assert kim.get(f"/team-chat/opportunity/{opp.id}/list").status_code == 404
    assert _say(kim, "opportunity", opp, "몰래", w["a"]).status_code == 404
    assert kim.post(f"/team-chat/opportunity/{opp.id}/read", data={"last": "1"}).status_code == 404
    mine = db.scalar(select(TeamChatMessage.id).where(TeamChatMessage.body == "A팀 관리자 글"))
    assert kim.get(f"/team-chat/messages/{mine}/delete").status_code == 404


def test_form_cannot_write_into_another_team(app, db, world):
    """화면이 보낸 팀 번호는 "화면을 그릴 때의 팀" 확인용일 뿐이다: 다른 팀 번호를 보내면 저장하지 않는다 (관리자도)."""
    w = world
    for who in ("kim", "boss", "wide"):
        c = _login(app, who)
        r = _say(c, "customer", w["cust"], "끼어들기", w["b"], headers=JS)
        assert r.status_code == 409 and r.text == team_chat.TEAM_CHANGED
        assert _say(c, "customer", w["cust"], "팀 칸 없이", "", headers=JS).status_code == 409
        assert c.get(f"/team-chat/customer/{w['cust'].id}/list?team={w['b'].id}").status_code == 409
    assert _bodies(db) == []


def test_reads_are_filtered_even_without_the_rule_module(app, db, world):
    """GET 세션의 읽기 거르기: 규칙 파일을 거치지 않은 질의도, `unfiltered` 안에서도, 관리자여도 내 팀 것만 나온다."""
    from starlette.requests import Request

    w = world
    _say(_login(app, "park"), "customer", w["cust"], "B팀 글", w["b"])
    _say(_login(app, "kim"), "customer", w["cust"], "A팀 글", w["a"])
    with app.state.session_factory() as s:
        boss = s.get(User, w["boss"].id)
        visibility.attach(Request({"type": "http", "method": "GET", "path": "/", "headers": [], "query_string": b"", "server": ("localhost", 80), "scheme": "http"}), s, boss)
        assert list(s.scalars(select(TeamChatMessage.body))) == ["A팀 글"]
        with visibility.unfiltered(s):
            assert s.scalar(select(func.count(TeamChatMessage.id))) == 1 and len(list(s.scalars(select(TeamChat)))) == 1


def test_only_the_rule_files_touch_chat_tables():
    """팀 대화 표를 읽고 쓰는 코드는 규칙 파일에만 둔다: 예약 작업·AI 작업 세션은 거르지 않으므로 다른 곳에서 읽으면 다른 팀 글이 샌다."""
    allowed = {"models.py", "visibility.py", "team_chat.py"}
    users = {p.name for p in APP.rglob("*.py") if re.search(r"\bTeamChat\w*\b|team_chat_messages|team_chats\b", p.read_text(encoding="utf-8"))}
    assert users <= allowed, users - allowed


# ---- 팀 없는 사람·팀을 옮긴 사람 ----

def test_people_without_a_team_see_the_reason_and_cannot_write(app, db, world, admin_client):
    w = world
    _say(_login(app, "kim"), "customer", w["cust"], "A팀 글", w["a"])
    for c in (_login(app, "choi"), admin_client):  # 관리자도 같다
        html = c.get(f"/customers/{w['cust'].id}").text
        assert team_chat.NO_TEAM in html and "A팀 글" not in html and "data-chat-form" not in html
        r = _say(c, "customer", w["cust"], "팀 없이", "", headers=JS)
        assert r.status_code == 403 and r.text == team_chat.NO_TEAM
        assert _say(c, "customer", w["cust"], "팀 없이", w["a"], headers=JS).status_code == 403
        assert "A팀 글" not in c.get(f"/team-chat/customer/{w['cust'].id}/list").text
    assert _bodies(db) == ["A팀 글"]


def test_moving_to_another_team_leaves_old_messages_behind(app, db, world):
    w = world
    lee = _login(app, "lee")
    _say(lee, "customer", w["cust"], "옮기기 전 글", w["a"])
    db.get(User, w["lee"].id).team_id = w["b"].id
    db.commit()
    assert "옮기기 전 글" not in lee.get(f"/customers/{w['cust'].id}").text  # 내가 쓴 글이어도 예전 팀에 남는다
    mid = db.scalar(select(TeamChatMessage.id))
    assert lee.post(f"/team-chat/messages/{mid}/delete").status_code == 404
    r = _say(lee, "customer", w["cust"], "낡은 화면에서 쓴 글", w["a"], headers=JS)  # 옮기기 전에 열어 둔 화면
    assert r.status_code == 409 and _bodies(db) == ["옮기기 전 글"]


def test_deleting_a_team_hides_its_chats_from_everyone(app, db, world):
    w = world
    _say(_login(app, "park"), "customer", w["cust"], "없어질 팀 글", w["b"])
    teams.remove(db, db.get(Team, w["b"].id))
    db.commit()
    db.expire_all()
    assert db.scalar(select(TeamChat)).team_id is None and _bodies(db) == ["없어질 팀 글"]
    for who in ("boss", "wide", "kim", "park", "choi"):
        c = _login(app, who)
        assert "없어질 팀 글" not in c.get(f"/customers/{w['cust'].id}").text
        assert "없어질 팀 글" not in c.get(f"/team-chat/customer/{w['cust'].id}/list").text


# ---- 저장: 빈 글·긴 글·두 번 누르기·동시에 첫 글 ----

def test_empty_and_too_long_text_keep_what_was_typed(app, db, world):
    w = world
    kim = _login(app, "kim")
    assert _say(kim, "customer", w["cust"], " \n ", w["a"], headers=JS).text == team_chat.EMPTY
    long = "가" * (team_chat.MAX_BODY + 1)
    r = _say(kim, "customer", w["cust"], long, w["a"], headers=JS)
    assert r.status_code == 400 and r.text == team_chat.TOO_LONG
    for code, obj in (("customer", w["cust"]), ("opportunity", w["A"]["opportunity"]), ("solution", w["sol"])):  # 스크립트 없이: 쓴 글이 남은 상세 화면
        r = _say(kim, code, obj, long, w["a"])
        assert r.status_code == 400 and team_chat.TOO_LONG in r.text and long in r.text
    assert _bodies(db) == []
    assert _say(kim, "customer", w["cust"], "가" * team_chat.MAX_BODY, w["a"]).status_code == 303
    assert _say(kim, "customer", w["cust"], "글\x00자", w["a"]).status_code == 303 and _bodies(db)[-1] == "글자"


def test_same_form_twice_makes_one_message(app, db, world):
    w = world
    kim = _login(app, "kim")
    tok = re.search(r'data-chat-form>\s*<input type="hidden" name="_tok" value="([^"]+)"', kim.get(f"/customers/{w['cust'].id}").text).group(1)
    first = _say(kim, "customer", w["cust"], "한 번만", w["a"], headers=JS, _tok=tok)
    again = _say(kim, "customer", w["cust"], "한 번만", w["a"], headers=JS, _tok=tok)
    assert first.status_code == again.status_code == 303 and "/list" in again.headers["location"]
    assert _bodies(db) == ["한 번만"]
    fresh = kim.get(first.headers["location"], headers=JS).text
    new = re.search(r'data-tok="([^"]+)"', fresh).group(1)
    assert new != tok
    _say(kim, "customer", w["cust"], "한 번만", w["a"], headers=JS, _tok=new)  # 같은 말을 일부러 또 보내면 새 글이다
    assert _bodies(db) == ["한 번만", "한 번만"]


def test_first_messages_at_the_same_time_share_one_chat(app, db, world):
    w = world
    clients = [_login(app, n) for n in ("kim", "lee", "boss", "wide")]
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda i: _say(clients[i % 4], "customer", w["cust"], f"글{i}", w["a"]).status_code, range(12)))
    assert codes == [303] * 12
    assert db.scalar(select(func.count(TeamChat.id))) == 1 and sorted(_bodies(db)) == sorted(f"글{i}" for i in range(12))


def test_unknown_or_deleted_record_is_404(app, db, world):
    kim = _login(app, "kim")
    for path in ("/team-chat/partner/1", "/team-chat/customer/999999", "/team-chat/nope/1", f"/team-chat/customer/{10**20}"):
        assert kim.post(path, data={"text": "글", "team": str(world["a"].id)}).status_code == 404
        assert kim.get(path + "/list").status_code == 404
    r = kim.get(f"/team-chat/customer/{world['cust'].id}", follow_redirects=False)  # 저장 주소를 그대로 열면 그 기록으로
    assert r.status_code == 303 and r.headers["location"] == f"/customers/{world['cust'].id}#team-chat"


# ---- 새 글 받기·읽은 곳·이전 글 ----

def test_list_answers_only_when_something_changed(app, db, world):
    w = world
    kim, lee = _login(app, "kim"), _login(app, "lee")
    url = f"/team-chat/customer/{w['cust'].id}/list"
    _say(lee, "customer", w["cust"], "하나", w["a"])
    v = re.search(r'data-v="([^"]+)"', kim.get(url).text).group(1)
    assert kim.get(f"{url}?v={v}").status_code == 204
    _say(lee, "customer", w["cust"], "둘", w["a"])
    r = kim.get(f"{url}?v={v}")
    assert r.status_code == 200 and "둘" in r.text and "<html" not in r.text and "<textarea" not in r.text  # 입력칸은 다시 그리지 않는다
    v = re.search(r'data-v="([^"]+)"', r.text).group(1)
    mid = db.scalar(select(func.min(TeamChatMessage.id)))
    lee.post(f"/team-chat/messages/{mid}/delete", headers=JS)
    assert kim.get(f"{url}?v={v}").status_code == 200  # 지운 것도 바뀐 것이다


def test_new_message_count_and_read_mark(app, db, world):
    w = world
    kim, lee = _login(app, "kim"), _login(app, "lee")
    page, url = f"/customers/{w['cust'].id}", f"/team-chat/customer/{w['cust'].id}"
    new = lambda c: int(re.search(r'data-new="(\d+)"', c.get(page).text).group(1))  # noqa: E731
    for t in ("하나", "둘"):
        _say(lee, "customer", w["cust"], t, w["a"])
    assert new(kim) == 2 and new(lee) == 0  # 내가 쓴 글은 새 글이 아니다
    assert "새 글 2</span>" in kim.get(page).text
    ids = list(db.scalars(select(TeamChatMessage.id).order_by(TeamChatMessage.id)))
    assert kim.post(f"{url}/read", data={"last": str(ids[0])}).status_code == 204
    assert new(kim) == 1
    kim.post(f"{url}/read", data={"last": "999999"})  # 아직 없는 글까지 미리 읽은 것으로 치지 않는다
    assert new(kim) == 0
    kim.post(f"{url}/read", data={"last": str(ids[0])})  # 뒤로 가지 않는다
    assert new(kim) == 0
    _say(lee, "customer", w["cust"], "셋", w["a"])
    assert new(kim) == 1
    for bad in ("", "abc", "-1", "0"):
        assert kim.post(f"{url}/read", data={"last": bad}).status_code == 204
    assert db.scalar(select(func.count()).select_from(TeamChatRead)) == 1


def test_long_chat_shows_the_latest_and_opens_older(app, db, world):
    w = world
    kim = _login(app, "kim")
    _say(kim, "customer", w["cust"], "맨 처음 글", w["a"])
    chat = db.scalar(select(TeamChat))
    start = datetime.now() + timedelta(seconds=1)
    db.add_all([TeamChatMessage(chat_id=chat.id, author_id=w["lee"].id, body=f"글 {i:03d}", created_at=start + timedelta(seconds=i)) for i in range(120)])
    db.commit()
    html = kim.get(f"/customers/{w['cust'].id}").text
    assert "글 119" in html and "글 020" in html and "글 019" not in html and "맨 처음 글" not in html and "이전 글 21개 더 보기" in html
    html = kim.get(f"/customers/{w['cust'].id}?chat_n=200").text
    assert "맨 처음 글" in html and "더 보기" not in html.split("data-chat-list")[1].split("</section>")[0]
    assert kim.get(f"/customers/{w['cust'].id}?chat_n=abc").status_code == 200


# ---- 내 글 지우기 ----

def test_only_the_author_can_delete_a_message(app, db, world):
    w = world
    kim, lee, boss = _login(app, "kim"), _login(app, "lee"), _login(app, "boss")
    _say(kim, "customer", w["cust"], "지울 글", w["a"])
    mid = db.scalar(select(TeamChatMessage.id))
    for c in (lee, boss):  # 같은 팀이어도, 관리자여도 남의 글은 못 지운다
        assert f"/team-chat/messages/{mid}/delete" not in c.get(f"/customers/{w['cust'].id}").text
        assert c.get(f"/team-chat/messages/{mid}/delete").status_code == 404 and c.post(f"/team-chat/messages/{mid}/delete").status_code == 404
    assert f"/team-chat/messages/{mid}/delete" in kim.get(f"/customers/{w['cust'].id}").text
    page = kim.get(f"/team-chat/messages/{mid}/delete").text
    assert "지울 글" in page and f'action="/team-chat/messages/{mid}/delete"' in page
    r = kim.post(f"/team-chat/messages/{mid}/delete", follow_redirects=False)
    assert nloc(r) == f"/customers/{w['cust'].id}?notice=chat_deleted#team-chat" and _bodies(db) == []
    assert db.scalar(select(TeamChat)).last_message_at is None
    assert kim.post(f"/team-chat/messages/{mid}/delete", headers=JS).status_code == 404  # 두 번 눌러도 오류 화면이 아니다


# ---- 고객 합치기·기록 지우기 ----

def test_merging_customers_joins_each_teams_chat(app, db, world, settings):
    w = world
    old = Customer(name="공용 고객 옛이름")
    db.add(old)
    db.commit()
    kim, lee, park = _login(app, "kim"), _login(app, "lee"), _login(app, "park")
    _say(kim, "customer", w["cust"], "A 하나", w["a"])
    _say(lee, "customer", old, "A 둘", w["a"])
    _say(kim, "customer", w["cust"], "A 셋", w["a"])
    _say(park, "customer", old, "B 하나", w["b"])  # 사라지는 쪽에만 있는 B팀 대화
    last = db.scalar(select(func.max(TeamChatMessage.id)))
    lee.post(f"/team-chat/customer/{w['cust'].id}/read", data={"last": str(last)})
    result = merge.execute(db, "customer", w["cust"].id, old.id, w["boss"], settings)
    db.commit()
    db.expire_all()
    chats = list(db.scalars(select(TeamChat).order_by(TeamChat.team_id)))
    assert [(c.target_id, c.team_id) for c in chats] == [(w["cust"].id, w["a"].id), (w["cust"].id, w["b"].id)]
    assert "팀 대화" not in result["summary"] and "팀 대화" not in db.get(Customer, w["cust"].id).memo  # 메모에 다른 팀 대화가 있었다는 흔적을 남기지 않는다
    html = kim.get(f"/customers/{w['cust'].id}").text
    assert html.index("A 하나</p>") < html.index("A 둘</p>") < html.index("A 셋</p>") and "B 하나" not in html
    html = park.get(f"/customers/{w['cust'].id}").text
    assert "B 하나" in html and "A 하나" not in html
    # lee 는 남는 쪽만 읽었다: 옮겨 온 쪽을 읽은 적이 없으니 다시 안 읽은 것으로 본다 (묻히지 않게)
    assert int(re.search(r'data-new="(\d+)"', lee.get(f"/customers/{w['cust'].id}").text).group(1)) == 2
    assert _say(lee, "customer", w["cust"], "합친 뒤", w["a"]).status_code == 303 and db.scalar(select(func.count(TeamChat.id))) == 2


def test_merge_screen_explains_without_counting(app, db, world):
    w = world
    old = Customer(name="공용고객 옛이름")
    db.add(old)
    db.commit()
    _say(_login(app, "park"), "customer", old, "B팀 글", w["b"])
    html = _login(app, "boss").get(f"/customers/{w['cust'].id}/merge?other={old.id}").text
    assert "팀 대화는 팀마다 하나로 모여" in html and "B팀 글" not in html


@pytest.mark.parametrize("code", ["customer", "opportunity", "solution"])
def test_deleting_the_record_deletes_every_teams_chat(app, db, world, code):
    w = world
    obj = {"customer": Customer(name="지울 고객", created_by_id=w["kim"].id), "solution": Solution(name="지울 솔루션", created_by_id=w["kim"].id),
           "opportunity": Opportunity(name="지울 기회", customer_id=w["cust"].id, created_by_id=w["kim"].id, owner_user_id=w["kim"].id)}[code]
    db.add(obj)
    db.commit()
    kim = _login(app, "kim")
    _say(kim, code, obj, "A팀 글", w["a"])
    _say(kim, "customer", w["cust"], "남을 글", w["a"])
    other = TeamChat(target_type=code, target_id=obj.id, team_id=w["b"].id)
    db.add(other)
    db.flush()
    m = TeamChatMessage(chat_id=other.id, author_id=w["park"].id, body="B팀 글")
    db.add(m)
    db.flush()
    db.add_all([TeamChatMention(message_id=m.id, user_id=w["park"].id), TeamChatRead(chat_id=other.id, user_id=w["park"].id, last_message_id=m.id)])
    db.commit()
    path = {"customer": "customers", "opportunity": "opportunities", "solution": "solutions"}[code]
    page = kim.get(f"/{path}/{obj.id}/delete").text
    assert page.count(ontology.TEAM_CHAT_EFFECT) == 1 and "팀 대화 글" not in page  # 건수는 알리지 않는다
    assert ontology.TEAM_CHAT_EFFECT in kim.get(f"/{path}/{obj.id}").text  # 그 자리에서 되묻는 글에도
    assert kim.post(f"/{path}/{obj.id}/delete", follow_redirects=False).status_code == 303
    assert _bodies(db) == ["남을 글"]
    assert db.scalar(select(func.count()).select_from(TeamChatMention)) == db.scalar(select(func.count()).select_from(TeamChatRead)) == 0
    assert "A팀 글" not in kim.get("/account").text  # 삭제 기록에도 대화 글은 남기지 않는다


def test_moved_research_material_keeps_its_chat(app, db, world):
    """솔루션을 리서치 자료로 옮기면 나눈 대화가 있을 때만 그 상세에 대화 칸이 남는다."""
    w = world
    kim = _login(app, "kim")
    empty = Solution(name="대화 없는 자료", candidate_since=datetime.now())
    db.add(empty)
    _say(kim, "solution", w["sol"], "옮기기 전 이야기", w["a"])
    db.get(Solution, w["sol"].id).candidate_since = datetime.now()
    db.commit()
    assert "옮기기 전 이야기" in kim.get(f"/solutions/{w['sol'].id}", follow_redirects=True).text
    assert 'id="team-chat"' not in kim.get(f"/solutions/{empty.id}", follow_redirects=True).text
    assert _say(kim, "solution", w["sol"], "이어서", w["a"], headers=JS).status_code == 303


# ---- AI·검색·표 모양 ----

def test_chat_text_never_reaches_knowledge_copies_or_search(app, db, world, settings):
    from app.knowledge import KnowledgeMirror

    w = world
    kim = _login(app, "kim")
    for code, obj in (("customer", w["cust"]), ("opportunity", w["A"]["opportunity"]), ("solution", w["sol"])):
        _say(kim, code, obj, "사본에없을말", w["a"])
    KnowledgeMirror(settings.knowledge_dir).rebuild_all(db, settings.uploads_dir)
    texts = [p.read_text(encoding="utf-8", errors="replace") for p in settings.knowledge_dir.rglob("*") if p.is_file()]
    assert texts and not any("사본에없을말" in t for t in texts)
    html = kim.get("/search?q=사본에없을말").text
    assert "<mark>" not in html and f"/customers/{w['cust'].id}\"" not in html  # 찾은 기록이 없다


def test_tables_for_the_next_steps_exist(app, db):
    """②③ 이 쓸 자리까지 한 번에 만든다. 활동 기록의 표시는 대화가 지워져도 남아야 해서 활동 기록 쪽에 있다."""
    insp = inspect(db.get_bind())
    assert {"team_chats", "team_chat_messages", "team_chat_mentions", "team_chat_reads"} <= set(insp.get_table_names())
    assert "from_team_chat" in {c["name"] for c in insp.get_columns("activities")}
    a = Activity(raw_text="보통 기록", title="보통")
    db.add(a)
    db.commit()
    assert a.from_team_chat is False


def test_delete_notice_is_the_same_with_or_without_a_chat(app, db, world):
    """대화가 있든 없든 늘 같은 글이라, 다른 팀 대화가 있다는 것이 드러나지 않는다 (보안팀 권고 2026-12-31). 목록의 줄마다 붙는 글도 같다."""
    c = world["cust"]
    before = impact.sentences(db, "customer", c)
    chat = TeamChat(target_type="customer", target_id=c.id, team_id=world["b"].id)
    db.add(chat)
    db.flush()
    db.add(TeamChatMessage(chat_id=chat.id, author_id=world["park"].id, body="B팀 글"))
    db.commit()
    assert impact.sentences(db, "customer", c) == before and before[-1] == ontology.TEAM_CHAT_EFFECT
    sol = world["sol"]
    listed = impact.texts_many(db, "solution", [sol.id])[sol.id]
    assert listed.endswith(ontology.TEAM_CHAT_EFFECT)
    _say(_login(app, "park"), "solution", sol, "B팀 글", world["b"])
    assert impact.texts_many(db, "solution", [sol.id])[sol.id] == listed
    assert ontology.TEAM_CHAT_EFFECT not in " ".join(impact.sentences(db, "partner", _partner(db)))  # 팀 대화가 없는 대상에는 붙이지 않는다


def _partner(db):
    p = Partner(name="지울 파트너")
    db.add(p)
    db.commit()
    return p


# ---- 화면 틀·스크립트 약속 ----

def test_card_is_first_in_the_side_column_and_entry_is_under_the_title(app, db, world):
    w = world
    kim = _login(app, "kim")
    for url in (f"/opportunities/{w['A']['opportunity'].id}",):  # 새 모양 (2027-01-01): 이어진 것 다음에 입구 한 줄(휴대폰)과 대화 칸
        side = kim.get(url).text.split('<aside class="daside"')[1].split("</aside>")[0]
        assert side.index('class="card linked"') < side.index("data-chat-open") < side.index('<section class="card t-card boxed" id="team-chat"'), url
        card = side.split('id="team-chat"')[1].split("</section>")[0]
        assert '<button type="submit">보내기</button>' in card and "data-chat-at-open hidden" in card
    for url in (f"/customers/{w['cust'].id}", f"/solutions/{w['sol'].id}"):
        html = kim.get(url).text
        side = html.split('<aside class="daside"')[1]
        assert re.match(r'[^>]*>\s*<section class="card t-card boxed" id="team-chat"', side), url
        assert html.index("</header>") < html.index("data-chat-open") < html.index('<div class="dgrid">')
        card = side.split("</section>")[0]
        assert '<button type="submit">보내기</button>' in card  # 보조 버튼: 꽉 찬 남색은 제목 줄에 하나
        assert "data-chat-at-open hidden" in card  # 스크립트가 있어야 되는 버튼은 숨겨 둔다


def test_script_keeps_its_promises():
    js = (APP / "static/app.js").read_text(encoding="utf-8").split("// 팀 대화 (기록 옆 대화")[1].split("// 목록 표: 줄의 빈 곳")[0]
    assert "EVERY = 15000" in js and "document.hidden" in js and "isComposing(e)" in js
    assert "e.shiftKey" in js and "phone.matches" in js and "history.pushState" in js and "popstate" in js
    assert "innerHTML = fresh.innerHTML" in js and "area.innerHTML" not in js  # 받은 조각은 글 목록에만 넣는다
    css = (APP / "static/app.css").read_text(encoding="utf-8").split("/* ---- 팀 대화")[1]
    assert "document.fonts.ready.then(keepBottom)" in js and "stuck = atBottom()" in js  # 글꼴이 늦게 떠도 마지막 줄까지, 위쪽을 읽는 중이면 그대로
    assert "padding-bottom: 8px" in expand(css) and "max-height: 460px" in css
    assert "max-height: 236px" in css and "font-size: 16px" in expand(css) and "min-height: 60px" in css
    assert not re.search(r"#[0-9a-fA-F]{3,6}\b", css)  # 새 색 없음
