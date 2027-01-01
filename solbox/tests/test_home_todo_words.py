"""홈이 "내 할 일"부터 열리고, 줄의 말이 상세의 띠와 같으며, 처음 안내가 끝낸 단계를 표시하는지 (직관성 개선 2027-01-01). 이름은 모두 지어낸 것이다."""
import re
from datetime import date, datetime, timedelta

import pytest

from app import next_step, today_work
from app.models import Activity, Intake, Opportunity, Proposal, Solution
from tests.conftest import fu_rows, make_user
from tests.test_home_lists_flow import TODAY, _add, _blue, _cust, _kim, _main, _now, _part, _today
from tests.test_next_step_screens import _strip


def _opp(db, name="가나시 태양광", **kw):
    me = _kim(db)
    return _add(db, Opportunity(**{"name": name, "customer_id": _cust(db, name + " 고객").id, "stage": "discovery", "next_step": "", "owner_user_id": me.id,
                                   "created_by_id": me.id, "created_at": datetime(2027, 3, 25), **kw}))


ALL = "/?rows=all"  # 내 할 일 모두 보기


def _row(page, o):
    return _part(page, "h-fu").split(f'data-opp="{o.id}"', 1)[1].split("</li>", 1)[0]


def test_home_opens_on_my_work_and_points_to_the_rest(user_client, db, monkeypatch):
    _today(monkeypatch)
    lee = make_user(db, "lee")
    his = _opp(db, "동료 건", owner_user_id=lee.id, created_by_id=lee.id)
    page = user_client.get("/").text  # 남의 자료가 있는 서버에 처음 온 사람: 안내의 지금 단계, 전체 할 일은 옆 글자 버튼
    assert "다음은 자료 올리기예요" in _now(page) and '<a class="button ghost" href="/?opp=all">전체 할 일 보기</a>' in _now(page)
    _kim(db).guide_closed_at = datetime.now()
    db.commit()
    page = user_client.get("/").text
    assert "동료 건" not in page and "내가 할 일은 없어요" in _now(page) and '<a class="button ghost" href="/?opp=all">전체 할 일 보기</a>' in _now(page)
    assert 'aria-current="page">내 할 일<b>0</b>' in user_client.get(ALL).text
    assert _row(user_client.get("/?opp=all").text, his)
    mine = _opp(db, "내 건")
    card = _main(user_client.get(ALL).text)
    assert "내 건" in card and "동료 건" not in card and card.index("내 할 일<b>") < card.index("전체<b>2</b>")
    assert "내 건" in _now(user_client.get("/?fu=mine").text) and mine  # 예전 주소도 내 할 일


def test_longest_overdue_comes_first_in_every_view(user_client, db, monkeypatch):
    _today(monkeypatch)
    lee = make_user(db, "lee")
    late = lambda n: {"next_step": "전화", "next_step_due": TODAY - timedelta(days=n)}  # noqa: E731
    _opp(db, "이틀", **late(2))
    _opp(db, "열흘", owner_user_id=lee.id, **late(10))
    _opp(db, "닷새", **late(5))
    _opp(db, "수주일 이레", next_step="방문", next_step_due=TODAY + timedelta(days=3), expected_close=TODAY - timedelta(days=7))
    order = lambda url: re.findall(r'class="fu-src">(이틀|열흘|닷새|수주일 이레)', _part(user_client.get(url).text, "h-fu"))  # noqa: E731
    assert order(ALL) == ["수주일 이레", "닷새", "이틀"] and order("/?opp=all") == ["열흘", "수주일 이레", "닷새", "이틀"]
    _opp(db, "오래 조용", created_at=datetime(2027, 1, 5))
    _opp(db, "어제 만듦", created_at=datetime(2027, 3, 31))
    names = [r["opp"].name for r in today_work.build(db, _kim(db), TODAY)["today"] if r["type"] == "opportunity"]
    assert names[-2:] == ["오래 조용", "어제 만듦"]


@pytest.mark.parametrize("stage,deck,words,button", [
    ("discovery", None, "고객에게 보일 제안을 만들어요.", "제안 만들기"),
    ("discovery", "direction", "만들던 제안을 이어서 써요.", "제안 이어 하기"),
    ("discovery", "deck", "제안서를 고객에게 전했나요?", "제안 중으로 바꾸기"),
    ("proposing", "deck", "조건을 맞추기 시작했으면 협상으로 바꿔요.", "협상으로 바꾸기"),
])
def test_row_says_what_the_detail_says(user_client, db, monkeypatch, stage, deck, words, button):
    _today(monkeypatch)
    o = _opp(db, stage=stage, expected_close=TODAY - timedelta(days=4))  # 예상 수주일이 지났어도 띠의 말이 먼저다
    if deck:
        _add(db, Proposal(title="제안", customer_id=o.customer_id, opportunity_id=o.id, status=deck, created_by_id=_kim(db).id))
    row, strip = _row(user_client.get(ALL).text, o), _strip(user_client.get(f"/opportunities/{o.id}").text)
    assert words in row and words.split(". ")[0].rstrip(".") in strip and f">{button}</" in row and button in strip and "예상 수주일이 지났어요" in row
    top = _now(user_client.get("/").text)  # 맨 위로 올라가도 같은 말과 버튼
    big, rest = next_step.for_opportunities(db, _kim(db), [o], TODAY)[o.id].parts
    assert f">{big}</a></h1>" in top and rest in top and f">{button}</" in top and "4일 지났어요" in top
    assert next_step.for_opportunities(db, _kim(db), [o], TODAY)[o.id].text == words


def test_stage_button_works_from_home_and_an_old_screen_changes_nothing(user_client, db, monkeypatch):
    _today(monkeypatch)
    o = _opp(db)
    _add(db, Proposal(title="제안", customer_id=o.customer_id, opportunity_id=o.id, status="deck", created_by_id=_kim(db).id))
    row = _row(user_client.get(ALL).text, o)
    assert re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', _now(user_client.get("/").text)) == [("stage", "proposing"), ("seen", "discovery")]
    send = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', row))
    assert f'action="/opportunities/{o.id}/stage"' in row and send == {"stage": "proposing", "seen": "discovery"}
    r = user_client.post(f"/opportunities/{o.id}/stage", data=send, follow_redirects=False)
    db.expire_all()
    assert o.stage == "proposing" and r.headers["location"].startswith(f"/opportunities/{o.id}") and "prev=discovery" in r.headers["location"]  # 되돌리기는 상세에서
    o.stage = "negotiating"
    db.commit()
    user_client.post(f"/opportunities/{o.id}/stage", data=send)
    db.expire_all()
    assert o.stage == "negotiating"


# ---- 처음 안내 ----

def _steps(page):
    guide = page.split('class="hsec guide guide-flow"', 1)[1].split("</section>", 1)[0]
    return re.findall(r'<li class="(did|now|later)"', guide), guide


def test_guide_checks_what_i_finished_and_points_at_the_next(user_client, db, monkeypatch):
    _today(monkeypatch)
    lee, me = make_user(db, "lee"), _kim(db)
    c = _cust(db)
    _add(db, Activity(raw_text="x", title="동료 기록", created_by_id=lee.id), Proposal(title="동료 제안", customer_id=c.id, created_by_id=lee.id))
    assert _steps(user_client.get("/").text)[0] == ["now", "later", "later", "later"]  # 동료가 한 일은 내가 끝낸 것이 아니다
    _add(db, Activity(raw_text="x", title="내 기록", created_by_id=me.id))
    kinds, guide = _steps(user_client.get("/").text)
    assert kinds == ["later", "now", "later", "later"] and "✓" not in guide and "파일 없이 시작하기" not in guide  # 올린 파일이 없으면 끝냈다고 하지 않는다. 파일 없이 시작했으니 다음 단계를 권한다
    it = _add(db, Intake(note="소개서", status="ready", created_by_id=me.id))
    kinds, guide = _steps(user_client.get("/").text)
    assert it.id and kinds == ["did", "now", "later", "later"] and "✓" in guide and "끝냈어요" in guide and "4단계 중 1단계 끝" in guide and guide.count('aria-current="step"') == 1
    o = _opp(db)
    assert _steps(user_client.get("/").text)[0] == ["did", "now", "did", "later"]  # 순서를 바꿔 해도 한 것은 한 것이다
    _add(db, Proposal(title="내 제안", customer_id=c.id, created_by_id=me.id))
    o.stage, o.won_approved_on = "won", TODAY
    db.commit()
    assert "guide-flow" not in user_client.get("/").text  # 네 단계를 다 하면 스스로 사라진다


def test_applied_upload_counts_as_the_first_step(user_client, db, monkeypatch):
    _today(monkeypatch)
    _add(db, Solution(name="주차장 태양광"), Intake(note="소개서", status="applied", created_by_id=_kim(db).id))
    assert _steps(user_client.get("/").text)[0][0] == "did"


def test_writing_without_a_file_goes_to_the_activity_form(user_client, db):
    page = user_client.get("/").text
    assert re.search(r'<a class="button ghost" href="/activities/new"[^>]*>활동 기록 쓰기</a>', _main(page)) and _blue(page) == ["파일 올리기"]


def test_take_band_sits_under_my_list(user_client, db, monkeypatch):
    _today(monkeypatch)
    _opp(db, next_step="전화", next_step_due=TODAY)
    _add(db, Activity(raw_text="x", title="회의", follow_ups=fu_rows(("담당 없는 일", "", date(2027, 4, 1).isoformat(), False))))
    page = user_client.get(ALL).text
    assert page.index('id="h-fu"') < page.index("전화") < page.index('id="h-take"') < page.index("담당 없는 일")  # 내 할 일이 먼저 보인다


def test_taking_returns_to_the_list_i_was_reading(user_client, db):
    a = _add(db, Activity(raw_text="x", title="회의", follow_ups=fu_rows(("담당 없는 일", "", TODAY.isoformat(), False))))
    for query, back in (("rows=all", "/?rows=all&"), ("opp=all", "/?opp=all&"), ("x=1&rows=//evil", "/?")):
        a.follow_ups[0].owner, a.follow_ups[0].owner_user_id = "", None
        db.commit()
        r = user_client.post("/follow-ups/bulk", data={"ids": [a.follow_ups[0].id], "action": "mine"}, headers={"referer": f"http://testserver/?{query}"}, follow_redirects=False)
        assert r.headers["location"].startswith(back) and "evil" not in r.headers["location"] and "notice=fu_mine_n.1" in r.headers["location"]
        db.expire_all()


def test_a_date_without_a_task_says_what_has_passed(user_client, db, monkeypatch):
    """할 일이 빈 건의 "6일 지남"은 무엇이 지났는지 함께 말한다: 맨 위는 작은 글, 줄은 밑의 글."""
    _today(monkeypatch)
    _opp(db, "빈 건", next_step="", next_step_due=TODAY - timedelta(days=6))
    _opp(db, "또 빈 건", next_step="", next_step_due=TODAY - timedelta(days=5))
    page = user_client.get("/").text
    assert "적어 둔 날짜가 6일 지났어요" in _now(page)
    row = _part(page, "h-fu")
    assert "5일 지남" in row and "적어 둔 날짜가 지났어요" in row


def test_tab_counts_equal_the_title_after_the_press(user_client, db, monkeypatch):
    """탭의 수, 누른 뒤 제목의 수가 모두 같다. 곧 할 일은 세지 않는다."""
    _today(monkeypatch)
    lee = make_user(db, "lee")
    _kim(db).guide_closed_at = datetime.now()
    _opp(db, "내 다음 주", next_step="방문", next_step_due=TODAY + timedelta(days=5))
    assert "오늘 할 일 <span class=\"count\">0건</span>" in user_client.get(ALL).text and "다른 사람의 곧 할 일" not in _now(user_client.get("/").text)
    _opp(db, "동료 다음 주", owner_user_id=lee.id, next_step="방문", next_step_due=TODAY + timedelta(days=5))
    assert "다른 사람의 곧 할 일" not in _now(user_client.get("/").text)  # 내 일을 다 한 날 남의 곧 할 일을 권하지 않는다 (디자인팀 2027-01-01)
    for n in (1, 2):
        _opp(db, f"동료 {n}", owner_user_id=lee.id)
    assert ">전체 할 일 보기</a>" in _now(user_client.get("/").text)
    for url in (ALL, "/?opp=all"):
        card = _main(user_client.get(url).text)
        title, tab = re.search(r'<span class="count">(\d+)건', card)[1], re.search(r'aria-current="page"[^>]*>[^<]*<b>(\d+)</b>', card)[1]
        assert title == tab, url
    assert title == "2"
