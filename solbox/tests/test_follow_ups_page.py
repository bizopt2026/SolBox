"""후속 조치 목록(GET /follow-ups): 누구의 할 일인지 고르기(새 모양 2027-01-01)와 건수, 걸러 보기, 권한, 줄 내용, 홈·고객 연결에서 오는 길."""
import re
from datetime import date, timedelta

import pytest

from app import ontology
from app.models import Activity, Customer, FollowUp, Team
from tests.conftest import fu_rows, make_user
from tests import relfix

TODAY = date.today()


def iso(days):
    return (TODAY + timedelta(days=days)).isoformat()


@pytest.fixture
def fus(db):
    kim = make_user(db, "kim", name="김과장")
    lee = make_user(db, "lee", name="이대리")
    c1, c2 = Customer(name="한빛병원"), Customer(name="대성물류")
    db.add_all([c1, c2])
    db.flush()
    a1 = Activity(raw_text="x", title="한빛 킥오프", date=TODAY, follow_ups=fu_rows(
        ("견적 보내기", "김과장", iso(-3), False), ("자료 수령", "이대리", iso(1), False), ("미팅록 정리", "김과장", iso(-10), True), ("기한 없는 일", "", "", False)))
    a1.follow_ups[0].owner_user_id = kim.id
    a1.follow_ups[1].owner_user_id = lee.id
    a1.customers = [c1]
    a2 = Activity(raw_text="x", title="대성 태핑", date=TODAY, follow_ups=fu_rows(("현장 방문", "", iso(5), False), ("먼 훗날", "", iso(90), False)))
    a2.customers = [c2]
    db.add_all([a1, a2])
    db.commit()
    return type("W", (), dict(kim=kim, lee=lee, c1=c1, c2=c2, a1=a1, a2=a2))


def login(app, username):
    from fastapi.testclient import TestClient
    c = TestClient(app)
    assert c.post("/login", data={"username": username, "password": "pw1234"}, follow_redirects=False).status_code == 303
    return c


def tasks(html):
    return re.findall(r'<a class="fu-task" href="[^"]*">([^<]*)</a>', html)


def test_requires_login(client):
    r = client.get("/follow-ups", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].split("?")[0] == "/login"


def seg(html):
    return re.search(r'<nav class="seg".*?</nav>', html, re.S).group(0)


def test_default_is_mine_and_the_summary_says_how_late(app, fus):
    """처음에는 내 것만: 밀린 일이 몇 건이고 며칠 지났는지를 제목 밑에서 말하고, 파란 버튼은 맨 위 줄 하나."""
    html = login(app, "kim").get("/follow-ups").text
    assert tasks(html) == ["견적 보내기"] and re.search(r'aria-current="page">내 것<b[^>]*>1</b>', seg(html))
    assert "3일" in html.split("<h1")[1].split("</header>")[0] and "밀린 일" in html
    main = html.split("<main")[1]
    assert len(re.findall(r'<button[^>]*class="button primary"', main)) == 1 and "끝냈어요" in main


def test_all_view_keeps_the_old_order(app, fus):
    c = login(app, "kim")
    want = ["견적 보내기", "자료 수령", "현장 방문", "먼 훗날", "기한 없는 일"]  # 기한순, 기한 없는 것은 맨 뒤
    html = c.get("/follow-ups?view=all").text
    assert tasks(html) == want
    for text, n in (("내 것", 1), ("담당 없음", 3), ("끝낸 것", 1), ("전체", 5)):
        assert re.search(rf"{text}\s*<b[^>]*>{n}</b>", seg(html)), (text, seg(html))
    heads = re.findall(r'<header class="hsec-head"><h2>([^<]*)</h2>', html)
    assert heads == ["밀린 일", "앞으로", "날짜 없음"]
    assert "button primary" not in html.split("<main")[1]  # 파란 버튼은 "내 것" 에만


def test_old_addresses_keep_their_meaning(app, fus):
    """새 고르기(view)가 없는 옛 주소: 완료 목록, 내 담당, 걸러 보기가 있는 모두의 남은 일."""
    c = login(app, "kim")
    assert tasks(c.get("/follow-ups?status=open").text) == tasks(c.get("/follow-ups?view=all").text)
    assert tasks(c.get("/follow-ups?q=현장").text) == ["현장 방문"]
    assert tasks(c.get("/follow-ups?status=soon").text) == ["견적 보내기", "자료 수령", "현장 방문"]  # 홈의 "14일 이내"는 지난 것도 센다
    assert tasks(c.get("/follow-ups?view=bogus").text) == ["견적 보내기"]


def test_overdue_and_done_tabs(app, fus):
    c = login(app, "kim")
    assert tasks(c.get("/follow-ups?status=overdue").text) == ["견적 보내기"]
    done = c.get("/follow-ups?status=done").text
    assert tasks(done) == ["미팅록 정리"] and ">되돌리기</button>" in done and "끝냈어요</button>" not in done
    assert done.count('name="status"') == 1  # 검색 칸이 구분을 이어 간다 (다른 폼에는 없다)
    assert tasks(c.get("/follow-ups?status=bogus").text)[0] == "견적 보내기"  # 모르는 값은 남은 일


def test_row_content(app, fus):
    html = login(app, "kim").get("/follow-ups?view=all").text
    assert f'action="/follow-ups/{fus.a1.follow_ups[0].id}/toggle"' in html
    assert "3일 지" in html and 'class="todo-due late"' in html
    assert "내일" in html and "한빛 킥오프" in html and "이대리" in html
    assert f'href="/activities/{fus.a1.id}"' in html
    assert f'href="/customers/{fus.c2.id}">대성물류</a>' in html  # 기록 제목에 고객 이름이 없을 때만 고객을 더 적는다


def test_someone_elses_task_asks_once_and_unowned_is_taken_first(app, fus):
    """남의 할 일은 이름을 먼저 적고 한 번 묻는다. 담당이 없는 일에는 "내 담당으로 받기" 하나뿐이다."""
    html = login(app, "kim").get("/follow-ups?view=all").text
    row = lambda f: re.search(rf'<li class="fu todo[^"]*" id="fu-{f.id}">.*?</li>', html, re.S).group(0)  # noqa: E731
    mine, lees, free = (row(fus.a1.follow_ups[i]) for i in (0, 1, 3))
    assert "data-confirm" not in mine and "김과장" not in mine
    assert 'data-confirm="' in lees and "이대리" in lees and "끝냈어요" in lees
    assert "내 담당으로 받기" in free and "끝냈어요" not in free and 'name="unowned" value="1"' in free


def test_no_owner_view_leaves_out_rows_with_a_name(app, fus, db):
    """이름만 적히고 계정이 안 이어진 줄은 그 사람 것이다: "담당 없음" 에는 없고 전체에는 이름과 함께 있다."""
    f = fus.a2.follow_ups[0]
    f.owner = "김하나"
    db.commit()
    c = login(app, "kim")
    html = c.get("/follow-ups?view=none").text
    assert tasks(html) == ["먼 훗날", "기한 없는 일"] and "김하나" not in html and re.search(r"담당 없음<b>2</b>", seg(html))
    assert "김하나 님 할 일" in c.get("/follow-ups?view=all").text


def test_take_keeps_the_view_and_can_be_undone(app, fus, db):
    c, f = login(app, "kim"), fus.a1.follow_ups[3]
    r = c.post("/follow-ups/bulk", data={"ids": f.id, "action": "mine", "unowned": "1"}, headers={"referer": "http://testserver/follow-ups?view=none"}, follow_redirects=False)
    assert r.headers["location"].startswith("/follow-ups?view=none&") and "되돌리기" in c.get(r.headers["location"]).text
    db.expire_all()
    assert f.owner_user_id == fus.kim.id


def test_finished_row_stays_in_place_until_the_next_page(app, fus):
    c, f = login(app, "kim"), fus.a1.follow_ups[0]
    r = c.post(f"/follow-ups/{f.id}/toggle", data={"done": "1"}, headers={"referer": "http://testserver/follow-ups?view=all"}, follow_redirects=False)
    html = c.get(r.headers["location"]).text
    row = re.search(rf'<li class="fu todo just-done" id="fu-{f.id}".*?</li>', html, re.S).group(0)
    assert "견적 보내기" in row and 'name="undo" value="1"' in row and html.index(row) < html.index("자료 수령")
    assert "견적 보내기" not in c.get("/follow-ups?view=all").text


def test_team_view_is_our_people_and_our_records(app, fus, db):
    """우리 팀: 담당이 우리 팀 사람이거나, 담당 계정이 없고 우리 팀(또는 팀 없는) 기록의 일. 팀이 없으면 고르기에 없다."""
    c = login(app, "kim")
    assert "우리 팀" not in seg(c.get("/follow-ups?view=all").text)
    team = Team(name="가상 1팀")
    db.add(team)
    db.flush()
    fus.kim.team_id = team.id
    db.commit()
    html = c.get("/follow-ups?view=team").text
    assert tasks(html) == ["견적 보내기", "현장 방문", "먼 훗날", "기한 없는 일"] and "우리 팀" in seg(html)


def test_customer_filter_and_counts_follow_filter(app, fus):
    c = login(app, "kim")
    html = c.get(f"/follow-ups?customer_id={fus.c2.id}").text
    assert tasks(html) == ["현장 방문", "먼 훗날"]
    assert "대성물류" in html and re.search(r"전체\s*<b[^>]*>2</b>", seg(html))
    assert 'class="chip chip-x filter-note" href="/follow-ups?view=all"' in html
    assert f"customer_id={fus.c2.id}" in seg(html)  # 탭 링크가 걸러 보기를 지킨다
    assert tasks(c.get("/follow-ups?customer_id=999999").text) == [] and tasks(c.get("/follow-ups?customer_id=abc").text) == []


def test_owner_me_filter(app, fus):
    c = login(app, "kim")
    html = c.get("/follow-ups?owner=me").text
    assert tasks(html) == ["견적 보내기"] and re.search(r'aria-current="page">내 것', html)
    assert tasks(login(app, "lee").get("/follow-ups?owner=me").text) == ["자료 수령"]
    assert tasks(c.get("/follow-ups?owner=me&status=done").text) == ["미팅록 정리"]  # 끝낸 것은 한 목록 (새 모양 2027-01-01)


def test_done_filter_with_customer_includes_done_ones(app, fus):
    assert tasks(login(app, "kim").get(f"/follow-ups?status=done&customer_id={fus.c1.id}").text) == ["미팅록 정리"]


def test_empty_states(app, db):
    make_user(db, "kim")
    c = login(app, "kim")
    empty = re.search(r'<div class="empty">.*?</div>', c.get("/follow-ups").text, re.S).group(0)
    assert "활동 기록을 쓰면 할 일이 여기에 모여요" in empty and "활동 기록 쓰기" in empty
    html = c.get("/follow-ups?status=overdue").text
    assert "조건에 맞는 항목이 없어요." in html and "조건 지우기" in html and 'class="empty"' not in html


def test_toggle_returns_to_filtered_list(app, fus):
    c = login(app, "kim")
    fid = fus.a1.follow_ups[0].id
    r = c.post(f"/follow-ups/{fid}/toggle", headers={"referer": "http://testserver/follow-ups?owner=me"}, follow_redirects=False)
    assert r.status_code == 303 and re.sub(r"(fu_toggled=\d+)\.\d+\.\d{20}", r"\1", r.headers["location"]) == f"/follow-ups?owner=me&fu_toggled={fid}#fu-{fid}"  # 걸러 보기는 그대로, 안내 번호가 붙는다
    assert sorted(tasks(c.get("/follow-ups?status=done").text)) == ["견적 보내기", "미팅록 정리"]


def test_pagination(app, db):
    make_user(db, "kim")
    db.add(Activity(raw_text="x", title="많다", follow_ups=fu_rows(*[(f"일{i:03d}", "", iso(i), False) for i in range(60)])))
    db.commit()
    html = login(app, "kim").get("/follow-ups?view=none&page=2").text
    assert len(tasks(html)) == 10 and "51–60 / 전체 60건" in html
    assert "view=none" in html and "page=1" in html


def test_registered_in_ontology_and_customer_more_link(app, db):
    assert ontology.TYPES["follow_up"].list_url == "/follow-ups"
    w = relfix.build(db, owner=make_user(db, "kim", name="kim"))
    from app import relations
    groups = relations.related(db, w.c_hanbit, limit=1)
    g = next(g for g in groups if g.key == "D6")
    assert g.hidden >= 1 and g.more_url == f"/follow-ups?customer_id={w.c_hanbit.id}"
