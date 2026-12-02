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
    assert 'name="customer_id"' in page and "고객 (선택)" in page and f'<option value="{c.id}">한빛에너지</option>' in page
    assert page.index('name="raw_text"') < page.index('name="customer_id"'), "메모 칸이 먼저 (휴대폰 첫 화면)"
    r = user_client.post("/activities/raw", data={"raw_text": "현장 메모", "customer_id": str(c.id)}, follow_redirects=False)
    assert r.status_code == 303
    a = db.scalars(select(Activity)).one()
    db.refresh(a)
    assert [x.id for x in a.customers] == [c.id]
    # 상세에서 시작해 고객이 이미 정해졌으면 칸 대신 칩
    page = user_client.get(f"/activities/new?customer_id={c.id}").text
    assert "고객 (선택)" not in page and "한빛에너지" in page


def test_memo_error_keeps_chips_and_says_alternative(user_client, db):
    c = Customer(name="가람")
    db.add(c)
    db.commit()
    r = user_client.post("/activities/raw", data={"raw_text": " ", "customer_id": str(c.id)})
    assert r.status_code == 400 and ".txt 파일" in r.text and 'class="chip">고객 가람' in r.text.replace("고객 가람", "고객 가람")


def test_manual_form_puts_raw_memo_right_after_basic_info(user_client):
    page = user_client.get("/activities/new?manual=1").text
    assert page.index("기본 정보") < page.index('id="raw-memo"') < page.index('name="summary_md"')


def test_activity_detail_follow_up_rows_match_home(user_client, db):
    a = Activity(raw_text="x", title="회의", date=date.today(), follow_ups=[
        FollowUp(task="지난 일", due=date.today() - timedelta(days=2), position=0),
        FollowUp(task="끝난 일", due=date.today() - timedelta(days=3), done=True, position=1)])
    db.add(a)
    db.commit()
    page = user_client.get(f"/activities/{a.id}").text
    card = page.split('<ul class="fu-list">')[1].split("</ul>")[0]
    assert 'class="due late"' in card and "2일 지남" in card and "fu-state" not in card and f'href="/activities/{a.id}"' not in card


def test_customer_page_marks_overdue_follow_ups(user_client, db):
    c = Customer(name="한빛")
    a = Activity(raw_text="x", title="회의", date=date.today(), customers=[c], follow_ups=[FollowUp(task="샘플 요청", due=date.today() - timedelta(days=1), position=0)])
    db.add(a)
    db.commit()
    card = user_client.get(f"/customers/{c.id}").text.split('id="rel-D6"')[1].split("</section>")[0]
    assert "1일 지남" in card and "tone-bad" in card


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
