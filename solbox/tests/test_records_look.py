"""기록을 다루는 네 화면의 새 모양 (2027-01-01, 모양 규칙 7-7): 활동 상세, 후속 조치, 업무 보고, 받은 메모.
후속 조치 목록의 고르기는 tests/test_follow_ups_page.py."""
import re
from datetime import date, timedelta
from pathlib import Path

from app.models import Activity, Customer, CustomerNeed, FollowUp, Memo, Report
from tests.conftest import make_user
from tests.test_memo_report_screens import _waiting, primaries
from tests.test_memos import TODO, _key, _send
from tests.test_report_routes import W2, _form_rev, _prev_with_items, _report

APP = Path(__file__).resolve().parents[1] / "app"
TODAY = date.today()


def band(html: str) -> str:
    return html.split('<section class="nextstep')[1].split("</section>")[0]


def key_info(html: str) -> str:
    return html.split('<section class="card key-info"')[1].split("</section>")[0]


# ---- 활동 상세 ----

def _record(db, **kw) -> Activity:
    a = Activity(raw_text="가상 원문", title="가상 회의", kind="meeting", date=TODAY, summary_md="- 정리한 글", **kw)
    db.add(a)
    db.commit()
    return a


def test_record_reads_summary_then_tasks_then_needs(user_client, db):
    c = Customer(name="가람시")
    a = _record(db, customers=[c], follow_ups=[FollowUp(task="견적 보내기", position=0), FollowUp(task="현장 보기", position=1), FollowUp(task="지난 일", position=2, done=True)],
                needs=[CustomerNeed(position=0, customer_name="가람시", customer=c, content="전기료를 줄이고 싶다")])
    html = user_client.get(f"/activities/{a.id}").text
    main = html.split('<div class="dmain">')[1].split('<section class="card key-info"')[0]
    assert main.index("정리한 내용") < main.index("할 일") < main.index("전기료를 줄이고 싶다")
    assert main.count("가람시") == 0  # 모두 그 고객의 니즈면 고객은 핵심 정보에만
    assert "가람시" in key_info(html) and "끝낸 일 1건" in main and len(primaries(html)) == 1
    assert "되돌리기: 지난 일" in main


def test_the_band_task_is_not_repeated(user_client, db):
    """띠가 말하는 할 일은 아래에 다시 적지 않는다: 담당이 없으면 띠에서 받고, 받으면 띠에서 끝낸다."""
    from app.models import User
    a = _record(db, follow_ups=[FollowUp(task="견적 보내기", position=0)])
    html = user_client.get(f"/activities/{a.id}").text
    assert "견적 보내기" in band(html) and "내 담당으로 받기" in band(html) and "견적 보내기" not in html.split('<div class="dgrid')[1]
    a.follow_ups[0].owner_user_id = db.query(User).filter_by(username="kim").one().id
    db.commit()
    html = user_client.get(f"/activities/{a.id}").text
    assert "견적 보내기" in band(html) and "견적 보내기" not in html.split('<div class="dgrid')[1]


def test_record_without_customer_can_pick_one_in_the_side(user_client, db):
    a = _record(db, needs=[CustomerNeed(position=0, customer_name="", content="니즈")])
    db.add(Customer(name="나래시"))
    db.commit()
    html = user_client.get(f"/activities/{a.id}").text
    assert "없음" in key_info(html) and "고르기" in key_info(html)


def test_taking_a_task_on_the_record_stays_there_and_can_be_undone(user_client, db):
    a = _record(db, follow_ups=[FollowUp(task="견적 보내기", position=0), FollowUp(task="현장 보기", position=1)])
    f, here = a.follow_ups[1], {"referer": f"http://testserver/activities/{a.id}"}
    r = user_client.post("/follow-ups/bulk", data={"ids": f.id, "action": "mine", "unowned": "1"}, headers=here, follow_redirects=False)
    assert r.headers["location"].startswith(f"/activities/{a.id}?")
    html = user_client.get(r.headers["location"]).text
    assert 'name="action" value="unmine"' in html
    r = user_client.post("/follow-ups/bulk", data={"ids": f.id, "action": "unmine", "blank": f.id}, headers=here, follow_redirects=False)
    db.expire_all()
    assert f.owner_user_id is None and r.headers["location"].startswith(f"/activities/{a.id}")


def test_bulk_never_returns_to_a_made_up_address(user_client, db):
    a = _record(db, follow_ups=[FollowUp(task="견적 보내기", position=0)])
    for path in ("/activities/1/delete", "//other.example.test/activities/1", "/activities/01", "/activities/"):
        r = user_client.post("/follow-ups/bulk", data={"ids": a.follow_ups[0].id, "action": "mine"}, headers={"referer": "http://testserver" + path}, follow_redirects=False)
        assert r.headers["location"].startswith("/follow-ups?"), path


# ---- 받은 메모 ----

def test_memo_band_has_one_thing_at_a_time(user_client, client, db):
    assert "띵즈와 이어요" in band(user_client.get("/memos").text)
    _send(client, _key(db), [TODO])
    html = user_client.get("/memos").text
    assert "남길 메모를 골라요" in band(html) and "긴 메모의 원문은 나만 봐요. 짧은 메모는 내용 그대로 팀이 봐요." in band(html) and primaries(html) == []
    _waiting(db)
    html = user_client.get("/memos").text
    assert "회의록 1건을 확인해요" in band(html) and primaries(html) == ["확인하기"]
    assert '<section class="nextstep' not in user_client.get("/memos?box=skipped").text and '<section class="nextstep' not in user_client.get("/memos?q=견적").text


def test_folded_memo_row_has_no_fields(user_client, client, db):
    """접힌 줄에는 글만: 고객·날짜·종류 칸과 "기록 안 함"은 펴는 자리 안에 있고, 접혀 있어도 값은 함께 간다."""
    _send(client, _key(db), [TODO])
    row = user_client.get("/memos").text.split('<li class="memo-row')[1].split("<datalist")[0]
    shut, opened = row.split('<div class="memo-x"')
    m = db.query(Memo).one()
    assert shut.count("<input") == 1 and 'name="pick"' in shut and "data-memo-who" in shut and "data-memo-day" in shut
    assert all(f'name="{n}_{m.id}"' in opened for n in ("customer", "date", "kind")) and "기록 안 함" in opened and "원문만 보관" in opened
    css = (APP / "static" / "app.css").read_text(encoding="utf-8")
    assert re.search(r"\.memo-x \{ display: none;", css) and re.search(r"scripting: none\).*?\.memo-x \{ display: grid;", css, re.S)  # 스크립트가 없으면 펴진 채


# ---- 업무 보고 ----

def _quick(html: str, rep: Report, **more) -> dict:
    return {"_rev": _form_rev(html, f"/reports/{rep.id}/quick"), **more}


def test_report_band_counts_blanks_and_goes_to_the_first(user_client, db):
    _, (a, b) = _prev_with_items(db, 2)
    rep = _report(db, W2)
    html = user_client.get(f"/reports/{rep.id}").text
    assert "빈 곳 4곳을 채워요" in band(html) and f'href="?step=overview#ov-r-{a.id}" data-go-blank' in band(html)
    a.result = b.result = "done"
    rep.summary_md = "가상 요약"
    db.commit()
    html = user_client.get(f"/reports/{rep.id}").text
    assert "빈 곳 1곳을 채워요" in band(html) and 'href="?step=overview#ov-new"' in band(html) and 'id="ov-new"' in html


def test_report_band_offers_to_confirm_when_filled(user_client, db):
    rep = _report(db, W2, summary_md="가상 요약")
    data = _quick(user_client.get(f"/reports/{rep.id}").text, rep, pi_id=[""], pi_task=["가상 할 일"], pi_owner=[""], pi_due=[""], pi_note=[""], pi_customer=[""], act="save")
    user_client.post(f"/reports/{rep.id}/quick", data=data)
    html = user_client.get(f"/reports/{rep.id}").text
    assert "읽고 맞으면 보고를 확정해요" in band(html) and primaries(html) == ["저장하고 확정"]
    assert 'form="report-quick"' in band(html) and 'value="confirm"' in band(html)
    user_client.post(f"/reports/{rep.id}/confirm")
    html = user_client.get(f"/reports/{rep.id}?step=files").text
    assert "AI가 보고 문구를 다듬고 있어요" in band(html) and "report-build" not in band(html) and "확정 풀고 고치기" in band(html)
    db.expire_all()
    db.get(Report, rep.id).active_job.status = "done"
    db.commit()
    html = user_client.get(f"/reports/{rep.id}?step=files").text
    assert "보고서 파일을 만들어요" in band(html) and 'form="report-build"' in band(html) and "확정 풀고 고치기" in band(html)


def test_enter_in_the_overview_only_saves(user_client, db):
    """칸에서 Enter 를 누르면 그 폼의 첫 제출 단추가 눌린다 (form= 으로 밖에 있는 것도 센다): 확정이 아니라 저장이어야 한다."""
    rep = _report(db, W2)
    html = user_client.get(f"/reports/{rep.id}").text
    first = next(b for b in re.findall(r"<button[^>]*>", html) if 'form="report-quick"' in b)
    assert 'value="save"' in first and 'aria-hidden="true"' in first and 'tabindex="-1"' in first


def test_report_says_whose_it_is(user_client, db):
    lee = make_user(db, "lee", name="이대리")
    rep = _report(db, W2, created_by_id=lee.id)
    assert "이대리 님이 쓰는 중" in band(user_client.get(f"/reports/{rep.id}").text)
