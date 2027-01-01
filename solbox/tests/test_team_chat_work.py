"""팀 대화 ② @부르기 ③ 업무로 바꾸기 (2026-12-31 사용자 결정, app/team_chat.py): 부른 사람은 같은 팀의 사용자 번호로 남기고,
대화에서 만든 후속 조치와 그것을 모은 활동 기록은 그 팀만 본다 — 관리자도, AI 도, 업무 보고도, 팀을 지운 뒤에는 아무도 읽지 않는다 (`visibility.chat_work_visible`).
소속 팀을 바꾼 기록 (보안팀 권고)도 여기서 본다."""
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app import contact_history, cowork_items, impact, merge, opportunity_ai, relations, reports, team_chat, teams, visibility
from app.knowledge import KnowledgeMirror
from app.models import (Activity, Customer, CustomerNeed, DeletionLog, FollowUp, LinkChange, Opportunity, Team, TeamChatMention, TeamChatMessage,
                        User, UserTeamChange)
from tests.conftest import make_user
from tests.test_team_chat import JS, _say, world  # noqa: F401  (world 는 fixture)
from tests.test_team_visibility import _login

TASK = "비밀견적요청"


def _last(db):
    db.expire_all()
    return db.scalar(select(func.max(TeamChatMessage.id)))


def _make(client, mid, task=TASK, owner=None, due="", headers=None, **extra):
    return client.post(f"/team-chat/messages/{mid}/task", data={"task": task, "owner_id": str(owner.id) if owner else "", "due": due, **extra},
                       headers=headers or {}, follow_redirects=False)


def _all(db, model):
    db.expire_all()
    with visibility.all_chat_work(db):
        return list(db.scalars(select(model).order_by(model.id)))


def _work(db):
    return next(a for a in _all(db, Activity) if a.from_team_chat)


def _made(app, db, w, code="opportunity", who="kim", team="a", obj=None, text="견적을 다시 받아 주세요."):
    """`who` 가 글을 쓰고 그 글로 후속 조치를 만든다."""
    c = _login(app, who)
    obj = obj or w["A"]["opportunity"]
    _say(c, code, obj, text, w[team])
    mid = _last(db)
    assert _make(c, mid, owner=w[who]).status_code == 303
    return c, mid


# ---- 부르기 ----

def test_mention_is_stored_by_number_and_shown(app, db, world):
    w = world
    kim, lee = _login(app, "kim"), _login(app, "lee")
    _say(kim, "customer", w["cust"], "@lee 이거 봐 주세요 <b>", w["a"], to=str(w["lee"].id))
    assert [(m.message_id, m.user_id) for m in db.scalars(select(TeamChatMention))] == [(_last(db), w["lee"].id)]
    page = f"/customers/{w['cust'].id}"
    assert '<span class="t-at">@lee</span> 이거 봐 주세요 &lt;b&gt;' in kim.get(page).text
    html = lee.get(page).text
    assert '<span class="t-me">@lee</span>' in html
    assert html.count("data-chat-task>할 일로 만들기") == 1  # 나를 부른 글: 바로 보이는 작은 버튼 하나 (글 메뉴에 또 두지 않는다)
    assert kim.get(page).text.count("data-chat-task>할 일로 만들기") == 1


def test_only_teammates_still_named_in_the_text_are_called(app, db, world):
    w = world
    off = make_user(db, "offuser")
    off.team_id, off.is_active = w["a"].id, False
    db.commit()
    kim = _login(app, "kim")
    ids = [w["park"].id, w["choi"].id, off.id, w["kim"].id, 999999]
    r = _say(kim, "customer", w["cust"], "@park @choi @offuser @kim @lee", w["a"], to=[str(i) for i in ids] + ["abc", ""])
    assert r.status_code == 303
    assert db.scalar(select(func.count()).select_from(TeamChatMention)) == 0  # 다른 팀·팀 없음·사용 중지·나·없는 번호, 그리고 번호 없이 이름만 쓴 lee
    _say(kim, "customer", w["cust"], "이름을 지운 글", w["a"], to=str(w["lee"].id))
    assert db.scalar(select(func.count()).select_from(TeamChatMention)) == 0
    html = kim.get(f"/customers/{w['cust'].id}").text
    people = re.findall(r'role="option"[^>]*data-name="([^"]+)"', html)
    assert people == ["boss", "lee", "wide"]  # 같은 팀의 사용 중인 사람, 나는 뺀다


def test_same_or_overlapping_names():
    called = [(1, "김가"), (2, "김가람")]
    assert team_chat.split_mentions("@김가람 @김가 안녕", called, 2) == [("@김가람", "me"), (" ", ""), ("@김가", "at"), (" 안녕", "")]
    assert team_chat.split_mentions("그냥 글", called, 2) == [("그냥 글", "")]
    assert team_chat.split_mentions("@민수 봐요", [(1, "민수"), (2, "민수")], 1)[0] == ("@민수", "me")


def test_teammates_with_the_same_name_are_told_apart(app, db, world):
    w = world
    for n in ("same1", "same2"):
        u = make_user(db, n)
        u.name, u.team_id = "민수", w["a"].id
    db.commit()
    assert [n for _i, n in team_chat.teammates(db, w["a"].id) if "민수" in n] == ["민수 (same1)", "민수 (same2)"]


def test_reading_the_chat_reads_my_mentions(app, db, world):
    w = world
    kim, lee, boss = _login(app, "kim"), _login(app, "lee"), _login(app, "boss")
    for _ in range(2):
        _say(kim, "customer", w["cust"], "@lee @boss 확인", w["a"], to=[str(w["lee"].id), str(w["boss"].id)])
    first = db.scalar(select(func.min(TeamChatMessage.id)))
    unread = lambda u: db.scalar(select(func.count()).select_from(TeamChatMention).where(TeamChatMention.user_id == u.id, TeamChatMention.read_at.is_(None)))  # noqa: E731
    lee.post(f"/team-chat/customer/{w['cust'].id}/read", data={"last": str(first)})
    assert unread(w["lee"]) == 1 and unread(w["boss"]) == 2
    boss.post(f"/team-chat/customer/{w['cust'].id}/read", data={"last": str(_last(db))})
    assert unread(w["lee"]) == 1 and unread(w["boss"]) == 0


# ---- 할 일로 만들기 ----

def test_form_is_filled_from_the_text(app, db, world):
    w = world
    kim = _login(app, "kim")
    _say(kim, "customer", w["cust"], "@lee 1월 5일까지 견적 3.5억으로 받아 주세요. 부탁해요.", w["a"], to=str(w["lee"].id))
    mid = _last(db)
    db.get(TeamChatMessage, mid).created_at = datetime(2026, 12, 30, 9, 0)
    db.commit()
    html = kim.get(f"/team-chat/messages/{mid}/task", headers=JS).text
    assert ">1월 5일까지 견적 3.5억으로 받아 주세요</textarea>" in html and "<html" not in html
    assert f'<option value="{w["lee"].id}" selected>lee</option>' in html and "park" not in html and 'value="2027-01-05"' in html
    r = kim.get(f"/team-chat/messages/{mid}/task", follow_redirects=False)  # 스크립트가 없으면 그 글 아래에 폼을 펼친 상세 화면
    assert r.status_code == 303 and "t-task" in kim.get(r.headers["location"]).text


@pytest.mark.parametrize("body,day,want", [
    ("1월 5일까지", date(2026, 12, 30), date(2027, 1, 5)), ("12월 30일", date(2026, 12, 30), date(2026, 12, 30)), ("2026년 1월 5일", date(2026, 12, 30), date(2026, 1, 5)),
    ("2월 30일 말고 3월 1일", date(2026, 1, 1), date(2026, 3, 1)), ("날짜 없음", date(2026, 1, 1), None), ("2월 29일", date(2027, 12, 1), None),
])
def test_due_date_in_text(body, day, want):
    assert team_chat.due_in(body, day) == want


def test_tasks_of_one_chat_gather_under_one_hidden_activity(app, db, world):
    w = world
    kim, _ = _made(app, db, w)
    _say(kim, "opportunity", w["A"]["opportunity"], "둘째", w["a"])
    assert _make(kim, _last(db), task="둘째 일", owner=w["lee"], due="2027-01-05").status_code == 303
    a = _work(db)
    assert [x.from_team_chat for x in _all(db, Activity)].count(True) == 1  # 글마다 만들지 않는다
    assert (a.title, a.kind, a.team_id) == (team_chat.WORK_TITLE, "other", w["a"].id) and [o.id for o in a.opportunities] == [w["A"]["opportunity"].id]
    fus = [f for f in _all(db, FollowUp) if f.activity_id == a.id]
    assert [(f.task, f.owner, f.owner_user_id, f.due, f.position) for f in fus] == [
        (TASK, "kim", w["kim"].id, None, 0), ("둘째 일", "lee", w["lee"].id, date(2027, 1, 5), 1)]
    html = _login(app, "lee").get(f"/opportunities/{w['A']['opportunity'].id}").text
    assert f"{TASK} · kim · 기한 없음" in html and html.count(TASK) >= 2  # 글 아래 한 줄과 "열린 후속 조치" 카드
    assert "둘째 일" in _login(app, "lee").get("/follow-ups?owner=me").text


def test_bad_values_keep_what_was_typed(app, db, world):
    w = world
    kim = _login(app, "kim")
    _say(kim, "customer", w["cust"], "글", w["a"])
    mid = _last(db)
    for data, text in ((dict(task="  ", owner=w["kim"]), team_chat.NO_TASK), (dict(task="가" * 301, owner=w["kim"]), team_chat.LONG_TASK),
                       (dict(owner=w["park"]), team_chat.BAD_OWNER), (dict(owner=None), team_chat.BAD_OWNER), (dict(owner=w["kim"], due="내일"), team_chat.BAD_DUE)):
        r = _make(kim, mid, headers=JS, **data)
        assert r.status_code == 400 and r.text == text
    r = _make(kim, mid, task="쓴 할 일", owner=w["park"])
    assert r.status_code == 400 and "쓴 할 일</textarea>" in r.text and team_chat.BAD_OWNER in r.text
    assert not any(a.from_team_chat for a in _all(db, Activity))


def test_one_message_makes_one_task_even_when_pressed_together(app, db, world):
    w = world
    kim, lee = _login(app, "kim"), _login(app, "lee")
    _say(kim, "customer", w["cust"], "한 번만", w["a"])
    mid, owner = _last(db), SimpleNamespace(id=w["kim"].id)  # 스레드 안에서 시험의 DB 세션을 쓰지 않게
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(r.status_code for r in pool.map(lambda c: _make(c, mid, owner=owner, headers=JS), (kim, lee)))
    assert codes == [303, 409]
    assert len([f for f in _all(db, FollowUp) if f.task == TASK]) == 1
    assert kim.get(f"/team-chat/messages/{mid}/task", headers=JS).status_code == 409
    tok = re.search(r'name="_tok" value="([^"]+)"', kim.get(f"/customers/{w['cust'].id}").text).group(1)
    _say(kim, "customer", w["cust"], "같은 폼", w["a"])
    for _ in range(2):  # 같은 폼 표로 두 번
        assert _make(kim, _last(db), task="같은 폼 일", owner=w["kim"], _tok=tok).status_code == 303
    assert len([f for f in _all(db, FollowUp) if f.task == "같은 폼 일"]) == 1


def test_deleting_the_activity_lets_it_be_made_again_and_deleting_the_message_keeps_the_task(app, db, world):
    w = world
    kim, mid = _made(app, db, w)
    a = _work(db)
    assert kim.post(f"/activities/{a.id}/delete", follow_redirects=False).status_code == 303
    assert TASK not in kim.get(f"/opportunities/{w['A']['opportunity'].id}").text
    assert _make(kim, mid, task="다시 만든 일", owner=w["kim"]).status_code == 303
    kim.post(f"/team-chat/messages/{mid}/delete")
    assert [f.task for f in _all(db, FollowUp) if f.activity_id == _work(db).id] == ["다시 만든 일"]
    log = db.scalar(select(DeletionLog).where(DeletionLog.target_type == "activity"))
    assert log.snapshot == {}  # 관리자가 보는 삭제 기록에 글을 남기지 않는다


def test_list_version_changes_when_a_task_is_made_or_done(app, db, world):
    w = world
    kim = _login(app, "kim")
    _say(kim, "customer", w["cust"], "글", w["a"])
    url = f"/team-chat/customer/{w['cust'].id}/list"
    v = lambda: re.search(r'data-v="([^"]+)"', kim.get(url).text).group(1)  # noqa: E731
    v0 = v()
    _make(kim, _last(db), owner=w["kim"])
    v1 = v()
    assert v0 != v1 and kim.get(f"{url}?v={v1}").status_code == 204
    fu = next(f for f in _all(db, FollowUp) if f.task == TASK)
    kim.post(f"/follow-ups/{fu.id}/toggle")
    assert v() != v1 and "완료</span>" in kim.get(url).text


# ---- 누가 보나: 그 팀만 ----

def test_other_team_cannot_make_or_open(app, db, world):
    w = world
    _say(_login(app, "park"), "customer", w["cust"], "B팀 비밀", w["b"])
    mid = _last(db)
    for who in ("kim", "boss", "wide", "choi"):
        c = _login(app, who)
        assert c.get(f"/team-chat/messages/{mid}/task", headers=JS).status_code == 404
        assert _make(c, mid, owner=w[who]).status_code == 404
        assert "B팀 비밀" not in c.get(f"/activities/new?chat_message={mid}").text
    assert not any(a.from_team_chat for a in _all(db, Activity))


def test_work_from_a_chat_is_hidden_from_admins_and_other_teams_everywhere(app, db, world):
    w = world
    park, _ = _made(app, db, w, code="customer", who="park", team="b", obj=w["cust"])
    a = _work(db)
    fu = next(f for f in _all(db, FollowUp) if f.activity_id == a.id)
    pages = ("/", "/activities", "/follow-ups?view=all", f"/customers/{w['cust'].id}", f"/search?q={TASK}", "/search?q=나온")
    assert TASK in park.get("/follow-ups?view=all").text and team_chat.WORK_TITLE in park.get("/activities").text
    for who in ("kim", "boss", "wide", "choi"):
        c = _login(app, who)
        for url in pages:
            html = c.get(url).text.split("<main", 1)[1]
            assert TASK not in html.replace(f'value="{TASK}"', "") or "/search" in url and f"/activities/{a.id}" not in html, (who, url)
            assert team_chat.WORK_TITLE not in html, (who, url)
        assert c.get(f"/activities/{a.id}").status_code == 404 and c.get(f"/activities/{a.id}/edit").status_code == 404
        assert c.post(f"/activities/{a.id}/delete", follow_redirects=False).status_code == 404
        assert c.post(f"/follow-ups/{fu.id}/toggle", follow_redirects=False).status_code == 404
        assert c.post(f"/follow-ups/{fu.id}/mine", follow_redirects=False).status_code == 404
        c.post("/follow-ups/bulk", data={"ids": [str(fu.id)], "action": "done"})
        c.post("/follow-ups/mine-all", data={"ids": [str(fu.id)]})
    after = next(f for f in _all(db, FollowUp) if f.id == fu.id)
    assert not after.done and after.owner_user_id == w["park"].id


def test_counts_and_history_do_not_reveal_it(app, db, world):
    w = world
    boss, page = _login(app, "boss"), f"/customers/{w['cust'].id}"
    main = lambda: re.sub(r'value="[^"]*"|data-tok="[^"]*"', "", boss.get(page).text.split("<main", 1)[1])  # noqa: E731
    before, links = main(), merge.link_counts(db, "customer", w["cust"])
    asked = impact.sentences(db, "customer", w["cust"])
    _made(app, db, w, code="customer", who="park", team="b", obj=w["cust"])
    db.expire_all()
    assert main() == before  # 관리자가 보는 고객 화면은 글자 하나 바뀌지 않는다
    assert merge.link_counts(db, "customer", w["cust"]) == links and impact.sentences(db, "customer", w["cust"]) == asked
    a = _work(db)
    assert db.scalar(select(func.count()).select_from(LinkChange).where(LinkChange.a_id == a.id, LinkChange.a_type == "activity")) == 0


def test_it_is_not_a_customer_contact(app, db, world):
    w = world
    fresh = Customer(name="새고객")
    db.add(fresh)
    db.commit()
    _made(app, db, w, code="customer", obj=fresh)
    with visibility.all_chat_work(db):
        assert contact_history.history(db, fresh) == ([], 0)
        assert relations.latest_activity_dates(db, "customer", [fresh.id]) == {}


def test_deleting_the_team_hides_it_from_everyone(app, db, world):
    w = world
    kim, _ = _made(app, db, w)
    a = _work(db)
    admin = _login(app, "boss")
    admin.post(f"/admin/teams/{w['a'].id}/delete")
    a = next(x for x in _all(db, Activity) if x.id == a.id)
    assert a.team_id is None and a.from_team_chat
    for who in ("kim", "lee", "park", "boss", "wide", "choi"):  # 만든 사람도, 팀이 없는 사람도
        c = _login(app, who)
        assert c.get(f"/activities/{a.id}").status_code == 404
        assert TASK not in c.get("/follow-ups?view=all").text and team_chat.WORK_TITLE not in c.get("/activities").text
        assert TASK not in c.get(f"/opportunities/{w['A']['opportunity'].id}").text
    text = admin.get(f"/admin/teams/{w['b'].id}/delete").text
    assert "아무에게도 보이지 않게 돼요" in text


def test_leaving_the_team_leaves_the_work_behind(app, db, world):
    w = world
    kim, _ = _made(app, db, w)
    db.get(User, w["kim"].id).team_id = w["b"].id
    db.commit()
    assert TASK not in kim.get("/follow-ups?view=all").text and TASK in _login(app, "lee").get("/follow-ups?view=all").text


# ---- AI 와 밖으로 나가는 글 ----

def test_ai_never_reads_it(app, db, world, settings):
    w = world
    opp = w["A"]["opportunity"]
    kim, _ = _made(app, db, w)
    _made(app, db, w, code="customer", obj=w["cust"])
    _made(app, db, w, code="solution", obj=w["sol"])
    works = [a for a in _all(db, Activity) if a.from_team_chat]
    works[0].summary_md = f"{TASK} 정리"  # 팀이 그 기록에 글을 더 적어도
    works[0].needs.append(CustomerNeed(position=0, content="니즈 내용", customer_id=w["cust"].id, opportunity_id=opp.id))
    db.commit()
    need_id = works[0].needs[0].id
    mirror = KnowledgeMirror(settings.knowledge_dir)

    def copies():
        return {p.relative_to(settings.knowledge_dir): p.read_text(encoding="utf-8") for p in settings.knowledge_dir.rglob("*.md")}

    def check(texts):
        for name, text in texts.items():
            assert TASK not in text and team_chat.WORK_TITLE not in text, name
        assert not any(p.name == f"{a.id}.md" and "activities" in p.parts for p in map(lambda x: x, texts) for a in works)

    check(copies())  # 저장하면서 쓴 사본
    kim.post(f"/activities/{works[0].id}", data={"title": team_chat.WORK_TITLE, "raw_text": f"{TASK} 고침", "kind": "other"})  # 고쳐 저장해도
    check(copies())
    with app.state.session_factory() as s:  # 뒤에서 도는 작업의 세션 (사람이 없다)
        mirror.rebuild_all(s, settings.uploads_dir)
    texts = copies()
    assert texts and any("A팀미팅" in t for t in texts.values())  # 보통 기록은 그대로 들어간다
    check(texts)
    with app.state.session_factory() as s:
        o = s.get(Opportunity, opp.id)
        prompt, used = opportunity_ai.build_prompt(s, o, date.today())
        assert TASK not in prompt and not {a.id for a in works} & set(used)
        assert not s.scalars(select(Activity).where(Activity.from_team_chat.is_(True))).all()  # 새 AI 작업이 이 규칙을 몰라도 읽지 못한다
        assert not s.scalars(select(FollowUp).where(FollowUp.task == TASK)).all() and s.get(Activity, works[0].id) is None
    with app.state.session_factory() as s:  # 요청 안에서 만드는 글: 우리 팀 사람이 달려 있고 이미 읽어 둔 연결이 있어도
        s.info[visibility.CHAT_KEY] = visibility.chat_viewer_of(s.get(User, w["kim"].id))
        o = s.get(Opportunity, opp.id)
        assert any(a.from_team_chat for a in o.activities)
        assert TASK not in mirror.render_text(o) and team_chat.WORK_TITLE not in mirror.render_text(o)
        assert TASK not in opportunity_ai.build_prompt(s, o, date.today())[0]
        assert TASK not in cowork_items.need_text(s, s.get(CustomerNeed, need_id))


def test_weekly_research_prompt_skips_it(app, db, world, settings):
    from app.ai import research_tasks

    w = world
    _made(app, db, w)
    with app.state.session_factory() as s:
        titles = [a.title for a in s.query(Activity).filter(Activity.date >= date.today() - timedelta(days=60))]
    assert team_chat.WORK_TITLE not in titles and "db.query(Activity)" in Path(research_tasks.__file__).read_text(encoding="utf-8")


def test_reports_leave_it_out(app, db, world):
    w = world
    _made(app, db, w)
    fu = next(f for f in _all(db, FollowUp) if f.task == TASK)
    fu.done, fu.due = True, date.today()
    db.commit()
    start, end = date.today() - timedelta(days=1), date.today() + timedelta(days=1)
    db.info[visibility.CHAT_KEY] = visibility.chat_viewer_of(w["kim"])
    data = reports.aggregate(db, "week", start, end, w["a"].id)
    assert TASK not in str(data) and team_chat.WORK_TITLE not in str(data) and "A팀미팅" in str(data)


def test_ordinary_records_are_untouched_even_with_an_empty_mark(app, db, world):
    """칸이 새로 생긴 옛 DB 의 빈 값도 보통 기록으로 본다."""
    from sqlalchemy import text

    w = world
    ids = visibility.loadable_ids(db, Activity, [w["A"]["activity"].id])
    assert ids == {w["A"]["activity"].id}
    assert db.scalar(text("SELECT count(*) FROM sqlite_master WHERE name='ix_activities_team_chat'")) == 1


# ---- 활동 기록으로 남기기 ----

def test_message_becomes_an_ordinary_record_after_saving(app, db, world):
    w = world
    kim, opp = _login(app, "kim"), w["A"]["opportunity"]
    _say(kim, "opportunity", opp, "고객이 12대로 늘리고 싶어 해요.", w["a"])
    mid = _last(db)
    page = kim.get(f"/activities/new?chat_message={mid}").text
    assert "고객이 12대로 늘리고 싶어 해요.</textarea>" in page and f'name="chat_message" value="{mid}"' in page and f'name="opportunity_id" value="{opp.id}"' in page
    assert "AI도 읽어요" in page
    here = f"/opportunities/{opp.id}"
    assert "활동 기록</span>" not in kim.get(here).text.split('id="team-chat"')[1].split("</section>")[0]  # 저장하기 전에는 줄이 없다
    r = kim.post("/activities/raw", data={"raw_text": "늘리고 싶어 해요", "opportunity_id": str(opp.id), "chat_message": str(mid)}, follow_redirects=False)
    aid = int(re.search(r"/activities/(\d+)", r.headers["location"]).group(1))
    db.expire_all()
    a = db.get(Activity, aid)
    assert not a.from_team_chat and db.get(TeamChatMessage, mid).activity_id == aid
    assert "늘리고 싶어 해요</a>" in kim.get(here).text.split('id="team-chat"')[1].split("</section>")[0]
    assert _login(app, "boss").get(f"/activities/{aid}").status_code == 200  # 사람이 저장한 보통 기록이다
    assert kim.get(f"/activities/new?chat_message={mid}", follow_redirects=False).headers["location"] == f"/activities/{aid}"
    r = kim.post("/activities/raw", data={"raw_text": "또", "chat_message": str(mid)}, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    assert db.get(TeamChatMessage, mid).activity_id == aid  # 처음 기록에 그대로


def test_manual_form_and_ai_draft_carry_the_message(app, db, world):
    from app.models import AIJob

    w = world
    kim = _login(app, "kim")
    _say(kim, "customer", w["cust"], "직접 채울 글", w["a"])
    mid = _last(db)
    html = kim.get(f"/activities/new?chat_message={mid}&manual=1").text
    assert "직접 채울 글" in html and f'name="chat_message" value="{mid}"' in html
    r = kim.post("/activities", data={"raw_text": "직접 채움", "kind": "other", "chat_message": str(mid)}, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    assert db.get(TeamChatMessage, mid).activity_id is not None
    _say(kim, "customer", w["cust"], "AI로 정리할 글", w["a"])
    mid = _last(db)
    r = kim.post("/activities/draft", data={"raw_text": "AI로 정리할 글", "chat_message": str(mid)}, follow_redirects=False)
    job = db.scalar(select(AIJob).order_by(AIJob.id.desc()))
    assert r.status_code == 303 and job.input["chat_message"] == mid


def test_other_team_message_number_is_ignored(app, db, world):
    w = world
    _say(_login(app, "park"), "customer", w["cust"], "B팀 비밀", w["b"])
    mid = _last(db)
    for who in ("kim", "boss"):
        c = _login(app, who)
        c.post("/activities/raw", data={"raw_text": "끼어들기", "chat_message": str(mid)})
        db.expire_all()
        assert db.get(TeamChatMessage, mid).activity_id is None


# ---- 고객 합치기 ----

def test_merging_customers_moves_every_teams_work(app, db, world, settings):
    w = world
    old = Customer(name="공용고객 옛이름")
    db.add(old)
    db.commit()
    _made(app, db, w, code="customer", who="park", team="b", obj=old)
    a = _work(db)
    boss = _login(app, "boss")
    r = boss.post(f"/customers/{w['cust'].id}/merge", data={"other": str(old.id), "keep": str(w["cust"].id), "confirm": "1"}, follow_redirects=False)
    assert r.status_code == 303, r.text[:300]
    a = next(x for x in _all(db, Activity) if x.id == a.id)
    with visibility.all_chat_work(db):
        assert [c.id for c in a.customers] == [w["cust"].id]
    assert TASK in _login(app, "park").get("/follow-ups?view=all").text and TASK not in boss.get("/follow-ups?view=all").text


# ---- 소속 팀을 바꾼 기록 ----

def _rows(db):
    db.expire_all()
    return [(r.user_name, r.old_team, r.new_team, r.changed_by_name, r.by_self, r.source) for r in db.scalars(select(UserTeamChange).order_by(UserTeamChange.id))]


def _save_user(client, page_user, team):
    from app.guards import rev_of

    return client.post(f"/admin/users/{page_user.id}", data={"name": page_user.name or page_user.username, "role": page_user.role, "is_active": "on", "team_field": "1",
                                                             "team_id": str(team.id) if team else "", "_rev": rev_of(page_user)}, follow_redirects=False)


def test_changing_a_team_is_recorded_and_shown(app, db, world):
    w = world
    db.query(UserTeamChange).delete()
    db.commit()
    boss = _login(app, "boss")
    assert _save_user(boss, w["lee"], w["b"]).status_code == 303
    assert _save_user(boss, w["choi"], None).status_code == 303  # 그대로면 남기지 않는다
    db.expire_all()
    assert _save_user(boss, db.get(User, w["boss"].id), w["b"]).status_code == 303
    assert _rows(db) == [("lee", "A팀", "B팀", "boss", False, ""), ("boss", "A팀", "B팀", "boss", True, "")]
    html = boss.get("/admin/users").text
    assert "소속 팀을 바꾼 기록" in html and html.count("본인이 바꿈") == 1 and "자기 소속 팀을 A팀에서 B팀으로 바꿨어요" in html
    assert _login(app, "kim").get("/admin/users", follow_redirects=False).status_code in (303, 403)
    row = db.scalar(select(UserTeamChange).where(UserTeamChange.by_self.is_(True)))
    row.changed_at = datetime.now() - timedelta(days=teams.SELF_NOTICE_DAYS + 1)
    db.commit()
    html = boss.get("/admin/users").text
    assert "자기 소속 팀을" not in html and "본인이 바꿈" in html  # 알림은 내려가도 기록은 남는다


def test_deleting_a_team_and_other_paths_are_recorded_too(app, db, world):
    w = world
    db.query(UserTeamChange).delete()
    db.commit()
    boss = _login(app, "boss")
    boss.post(f"/admin/teams/{w['b'].id}/delete")
    assert _rows(db) == [("park", "B팀", "", "boss", False, "team_delete")]
    db.add(Team(name="C팀"))
    db.commit()
    c = db.scalar(select(Team).where(Team.name == "C팀"))
    with app.state.session_factory() as s:  # 로그인하지 않은 길 (명령줄·스크립트)
        s.get(User, w["park"].id).team_id = c.id
        s.commit()
        make = User(username="newbie", password_hash="x", team_id=c.id)
        s.add(make)
        s.commit()
    assert _rows(db)[1:] == [("park", "", "C팀", "", False, ""), ("newbie", "", "C팀", "", False, "")]
    assert "명령줄" in boss.get("/admin/users").text


def test_no_code_changes_teams_behind_the_record():
    """팀을 코어 UPDATE 로 바꾸는 곳이 생기면 기록이 빠진다."""
    app_dir = Path(teams.__file__).parent
    bad = [p.name for p in app_dir.rglob("*.py") if re.search(r"update\(User\)[^\n]*team_id=", p.read_text(encoding="utf-8"))]
    assert bad == []
