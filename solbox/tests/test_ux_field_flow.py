"""UX 2026-12-02 4단계 (현장 기록 흐름): 메모 화면의 고객 칸, 원문 메모 위치, 후속 조치 줄 통일, 내가 지운 기록."""
import re
from datetime import date, timedelta

from sqlalchemy import select

from app.models import Activity, Customer, FollowUp


def test_memo_page_offers_customer_and_raw_save_links_it(user_client, db):
    c = Customer(name="한빛에너지")
    db.add(c)
    db.commit()
    page = user_client.get("/activities/new").text
    assert 'name="customer_id"' in page and "AI가 메모에서 찾아요" not in page and f'<option value="{c.id}">한빛에너지</option>' in page
    form = page[page.index('class="form-page ask memo-form"'):]
    assert form.index('name="raw_text"') < form.index('name="customer_id"') < form.index('class="row savebar go"'), "고객은 글 바로 밑, 붙박이가 아닌 저장 버튼 위라 숨지 않는다 (5차 F9)"
    r = user_client.post("/activities/raw", data={"raw_text": "현장 메모", "customer_id": str(c.id)}, follow_redirects=False)
    assert r.status_code == 303
    a = db.scalars(select(Activity)).one()
    db.refresh(a)
    assert [x.id for x in a.customers] == [c.id]
    # 상세에서 시작해 고객이 이미 정해졌으면 칸 대신 글로 보이고 "바꾸기"로 고친다
    page = user_client.get(f"/activities/new?customer_id={c.id}").text
    assert re.search(r'known-l">고객</span> <span class="known-v">한빛에너지</span> <span class="known-go">바꾸기', page) and f'<option value="{c.id}" selected>' in page


def test_memo_error_keeps_chips_and_says_alternative(user_client, db):
    c = Customer(name="가람")
    db.add(c)
    db.commit()
    r = user_client.post("/activities/raw", data={"raw_text": " ", "customer_id": str(c.id)})
    assert r.status_code == 400 and ".txt, .md)을 골라" in r.text and f'<option value="{c.id}" selected>가람</option>' in r.text


def test_manual_form_asks_for_the_memo_first(user_client):
    page = user_client.get("/activities/new?manual=1").text
    assert page.index('id="raw-memo"') < page.index('name="kind"') < page.index('name="summary_md"')


def test_activity_detail_follow_up_rows_match_home(user_client, db):
    a = Activity(raw_text="x", title="회의", date=date.today(), follow_ups=[
        FollowUp(task="지난 일", due=date.today() - timedelta(days=2), position=0),
        FollowUp(task="끝난 일", due=date.today() - timedelta(days=3), done=True, position=1)])
    db.add(a)
    db.commit()
    from app.models import User
    a.follow_ups[0].owner_user_id = db.query(User).filter_by(username="kim").one().id  # 내 할 일
    db.commit()
    page = user_client.get(f"/activities/{a.id}").text
    strip = page.split('<section class="nextstep')[1].split("</section>")[0]  # 남은 일 하나는 띠가 말하고 아래에는 끝낸 일만 (새 모양 2027-01-01)
    card = page.split('<ul class="fu-list todo-list">')[1].split("</ul>")[0]
    assert "지난 일" in strip and "2일 지났어요" in strip and "지난 일" not in card
    assert "끝난 일" in card and "fu-state" not in card and f'href="/activities/{a.id}"' not in card


def test_customer_page_marks_overdue_follow_ups(user_client, db):
    c = Customer(name="한빛")
    a = Activity(raw_text="x", title="회의", date=date.today(), customers=[c], follow_ups=[FollowUp(task="샘플 요청", due=date.today() - timedelta(days=1), position=0)])
    db.add(a)
    db.commit()
    card = user_client.get(f"/customers/{c.id}").text.split('id="rel-D6"')[1].split("</section>")[0]
    assert "1일 지남" in card and "due late" in card  # 홈과 같은 후속 조치 줄 (7차 F7)


def test_my_deletions_lists_only_mine(user_client, db):
    from app.models import User

    kim = db.scalars(select(User).where(User.username == "kim")).one()
    c = Customer(name="지울 고객", created_by_id=kim.id)
    db.add(c)
    db.commit()
    r = user_client.post(f"/customers/{c.id}/delete", follow_redirects=False)
    assert r.status_code == 303
    page = user_client.get("/account/deletions").text
    assert "내가 지운 기록" in page and "지울 고객" in page
    assert "내가 지운 기록" in user_client.get("/account").text


# ---- 6단계 효율 기능 ----

def test_search_suggest_fragment_and_create_with_name(user_client, db):
    db.add(Customer(name="한빛에너지"))
    db.commit()
    frag = user_client.get("/search/suggest?q=한빛").text
    assert '<span class="sg-label"><b>한빛</b>에너지</span>' in frag and "모든 결과 보기" in frag and "<html" not in frag
    none = user_client.get("/search/suggest?q=없는이름").text
    assert "맞는 것이 없어요" in none and "/customers/new?name=" in none
    assert user_client.get("/search/suggest?q=").text.strip() == ""
    page = user_client.get("/search?q=없는이름").text
    assert "‘없는이름’ 새 고객" in page
    form = user_client.get("/customers/new?name=없는이름").text
    assert 'value="없는이름"' in form
    assert 'hx-get="/search/suggest"' in user_client.get("/").text


def test_follow_up_bulk_done_and_mine(user_client, db):
    a = Activity(raw_text="x", title="회의", date=date.today(), follow_ups=[
        FollowUp(task="하나", position=0), FollowUp(task="둘", position=1, owner="박과장"), FollowUp(task="셋", position=2)])
    db.add(a)
    db.commit()
    page = user_client.get("/follow-ups?view=all").text
    assert 'id="fu-bulk"' in page and page.count('form="fu-bulk"') == 3
    ids = [f.id for f in a.follow_ups]
    r = user_client.post("/follow-ups/bulk", data={"ids": ids[:2], "action": "mine", "saw": re.findall(r'name="saw" value="([^"]+)"', page)}, follow_redirects=False)
    assert "notice=fu_mine_n." in r.headers["location"]
    r = user_client.post("/follow-ups/bulk", data={"ids": [ids[2]], "action": "done"}, follow_redirects=False)
    assert "notice=fu_bulk_done" in r.headers["location"]
    db.expire_all()
    fus = {f.task: f for f in a.follow_ups}
    assert fus["하나"].owner_user_id and fus["둘"].owner_user_id and fus["셋"].done and not fus["하나"].done
    r = user_client.post("/follow-ups/bulk", data={"action": "done"}, follow_redirects=False)
    assert "notice=fu_bulk_none" in r.headers["location"]


def test_help_has_toc_find_and_list_heads_link_to_it(user_client):
    page = user_client.get("/help").text
    assert 'id="help-find"' in page and "무엇이 궁금한가요?" in page
    from app import ontology
    for anchor in {*ontology.NAV_HELP.values(), "report", "merge", "upload", "contacts", "my-work", "memo"}:
        assert f'id="{anchor}"' in page, anchor
    page = user_client.get("/opportunities").text  # 제목 밑이 아니라 왼쪽 메뉴 맨 아래 하나 (2027-01-01)
    assert 'class="side-help" href="/help#sales"' in page and "ph-help" not in page and 'class="ph-sub"' not in page


# ---- 3차 비평: 후속 조치 담당 고르기·이름·단계 막대 ----

def test_follow_up_owner_offers_users_and_defaults_to_me(user_client, db):
    page = user_client.get("/activities/new?manual=1").text
    assert 'id="fu-owner-list"' in page and 'list="fu-owner-list"' in page
    rows = page.split('id="fu-rows"')[1].split("</div>\n  </div>")[0]
    assert 'data-default="' in rows and 'name="fu_owner" value=""' not in rows, "새 줄의 기본 담당은 나"


def test_stage_jump_asks_and_change_offers_undo(user_client, db):
    from app.models import Solution

    s = Solution(name="단계 시험", stage="intake")
    db.add(s)
    db.commit()
    page = user_client.get(f"/solutions/{s.id}").text
    near = page.split('class="nextstep')[1].split("</section>")[0] + page.split('class="stage-path"')[1].split('class="stage-other"')[0]
    assert 'value="tapping"' in near and "data-confirm-step" not in near, "바로 옆 단계는 바로"
    side = page.split('class="stage-other"')[1].split("</form>")[0]  # 나머지는 "다른 단계로 바꾸기" 에 (7-10 다)
    assert 'data-confirm-step="수요조사"' in side and 'data-confirm-step="보류"' in side, "건너뛰기·보류는 되묻는다"
    r = user_client.post(f"/solutions/{s.id}/stage", data={"stage": "survey"}, follow_redirects=False)
    loc = r.headers["location"]
    assert "prev=intake" in loc and "notice=stage.survey" in loc
    undo = user_client.get(loc).text.split('class="stage-undo"')[1].split("</form>")[0]
    assert 'name="stage" value="intake"' in undo and "되돌리기" in undo
    assert 'class="stage-undo"' not in user_client.get(f"/solutions/{s.id}?prev=intake").text, "알림이 없으면(옛 주소) 되돌리기도 없다"
    assert 'name="undo" value="1"' in undo and "data-flash-undo" in undo
    r = user_client.post(f"/solutions/{s.id}/stage", data={"stage": "intake", "undo": "1"}, follow_redirects=False)
    assert "prev=" not in r.headers["location"] and "notice=stage_undone.intake" in r.headers["location"], "되돌린 결과에는 되돌리기를 또 달지 않는다 (5차 F7)"


def test_follow_up_undo_does_not_ping_pong(user_client, db):
    """5차 F7: 후속 조치 완료 알림은 결과 알림 모양, 되돌리면 '되돌렸어요'만 (되돌리기 핑퐁 없음)."""
    a = Activity(raw_text="x", title="회의", date=date.today())
    a.follow_ups = [FollowUp(task="견적 보내기", position=0)]
    db.add(a)
    db.commit()
    fid = a.follow_ups[0].id
    r = user_client.post(f"/follow-ups/{fid}/toggle", headers={"referer": "http://testserver/follow-ups"}, follow_redirects=False)
    page = user_client.get(r.headers["location"]).text
    assert 'class="flash ok fu-notice"' not in page and "data-just-done" in page and 'name="undo" value="1"' in page  # 있던 자리에 "끝냈어요 · 되돌리기" (새 모양 2027-01-01)
    seen = re.search(r'name="seen" value="(\d+)"', page).group(1)
    r = user_client.post(f"/follow-ups/{fid}/toggle", data={"undo": "1", "seen": seen}, headers={"referer": "http://testserver" + r.headers["location"]}, follow_redirects=False)
    loc = r.headers["location"]
    assert "fu_undo=1" in loc
    undone = user_client.get(loc).text
    assert "fu-notice" in undone and 'name="undo" value="1"' not in undone
    db.expire_all()
    assert db.get(FollowUp, fid).done is False


# ---- 4차 개선 1: 작고 확실한 것 ----

def test_login_failure_keeps_username_and_focuses_password(client):
    r = client.post("/login", data={"username": "nobody", "password": "x"})
    assert r.status_code == 401 and 'name="username" value="nobody"' in r.text
    assert 'name="password" autocomplete="current-password" required autofocus' in r.text


def test_need_customer_prefills_the_single_linked_customer(user_client, db):
    c = Customer(name="가람")
    db.add(c)
    db.commit()
    page = user_client.get(f"/activities/new?manual=1&customer_id={c.id}").text
    rows = page.split('id="ds-rows"')[1].split("</datalist>")[0]
    assert 'name="ds_customer" value="가람"' in rows


# ---- 4차 개선 3: 기능 추가 ----

def test_opportunity_bulk_stage_change(user_client, db):
    from app.models import Opportunity

    c = Customer(name="한빛")
    a, b = Opportunity(name="가 건", customer=c, stage="discovery"), Opportunity(name="나 건", customer=c, stage="discovery")
    db.add_all([a, b])
    db.commit()
    page = user_client.get("/opportunities").text
    assert 'id="opp-bulk"' in page and page.count('form="opp-bulk"') == 2
    assert 'value="won"' not in page.split('id="opp-bulk"')[1].split("</form>")[0], "수주·실패는 고를 수 없다"
    r = user_client.post("/opportunities/bulk-stage", data={"ids": [a.id, b.id], "stage": "proposing"}, follow_redirects=False)
    assert "notice=opp_bulk_stage.proposing" in r.headers["location"]
    db.expire_all()
    assert {a.stage, b.stage} == {"proposing"}
    r = user_client.post("/opportunities/bulk-stage", data={"ids": [a.id], "stage": "won"}, follow_redirects=False)
    assert "notice=opp_bulk_none" in r.headers["location"]
    db.expire_all()
    assert a.stage == "proposing"


def test_keyboard_shortcuts_are_documented_and_wired(user_client):
    help_page = user_client.get("/help").text
    assert "<kbd>j</kbd>" in help_page and "<kbd>n</kbd>" in help_page and "<kbd>w</kbd>" in help_page
    js = user_client.get("/static/app.js").text
    assert 'key === "j" || key === "k"' in js and 'key === "n"' in js and '"/activities/new?" + param[m[1]]' in js and "data-write-here" in js


# ---- 5차 개선: 현장 기록 ----

def test_memo_page_recent_customers_and_customer_write_button(user_client, db):
    """5차 F9·F10: 메모 화면 위 최근 고객 칩, 고객 상세의 "활동 기록 쓰기"(그 고객 미리 연결), 연락처 메모의 전화번호는 눌러 건다."""
    old, new = Customer(name="오래된 고객"), Customer(name="최근 고객사", contact="박팀장 010-1234-5678")
    db.add_all([old, new])
    db.flush()
    db.add_all([Activity(raw_text="x", title="옛 미팅", date=date.today() - timedelta(days=30), customers=[old]),
                Activity(raw_text="y", title="새 미팅", date=date.today(), customers=[new])])
    db.commit()
    page = user_client.get("/activities/new").text
    chips = re.findall(r'data-cust="(\d+)"[^>]*>([^<]+)<', page)
    assert chips[:2] == [(str(new.id), "최근 고객사"), (str(old.id), "오래된 고객")]
    detail = user_client.get(f"/customers/{new.id}").text
    assert f'href="/activities/new?customer_id={new.id}" data-write-here' in detail
    assert '<a href="tel:01012345678">010-1234-5678</a>' in detail


def test_intake_paste_offers_activity_route_and_save_bar(user_client):
    """5차 F17: 올리기 화면은 다른 폼과 같은 저장 막대, 글만 붙였을 때 활동 기록으로 바로 쓰는 길(스크립트가 보인다)."""
    page = user_client.get("/intake/new").text
    assert 'class="row savebar go"' in page and "savebar-inline" not in page.split('action="/intake"')[1].split("</form>")[0]
    assert 'formaction="/activities/raw"' in page and re.search(r"data-paste-route[^>]* hidden>", page)
