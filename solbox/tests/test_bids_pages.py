"""입찰 공고 화면 (2026-12-10): 목록·상세·별표·메모·홈 한 줄·메뉴 숫자."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from sqlalchemy import select

from app import bids, g2b
from app.models import AppSetting, BidNotice, Customer, Opportunity, User
from tests.conftest import _logged_in_client


def add(db, no, title="○○ 전기공사", est=3_250_000_000, posted=None, closes=None, kind="cnstwk", first_seen=None):
    now = datetime.now()
    n = g2b.Notice(no=no, ord="000", kind=kind, title=title, agency="○○시", demand_agency="○○시 도로과", est_price=est, budget=None,
                   posted_at=posted or now - timedelta(days=1), closes_at=closes or now + timedelta(days=5), opens_at=None,
                   url=f"https://www.g2b.go.kr/n/{no}", raw={})
    bids.upsert(db, [n], first_seen or now - timedelta(minutes=5))
    db.commit()
    return db.scalar(select(BidNotice).where(BidNotice.no == no))


def test_bid_pages_need_login(client, db):
    row = add(db, "A1")
    for url in ("/bids", f"/bids/{row.id}"):
        r = client.get(url, follow_redirects=False)
        assert r.status_code in (302, 303, 401)
    r = client.post(f"/bids/{row.id}/star", follow_redirects=False)
    assert r.status_code in (302, 303, 401, 403)


def test_list_shows_open_notices_newest_first(user_client, db):
    now = datetime.now()
    add(db, "OLD", title="옛 전기공사", posted=now - timedelta(days=3))
    add(db, "NEW", title="새 통신공사", posted=now - timedelta(hours=2), est=1_400_000_000, kind="servc")
    add(db, "PAST", title="지난 전기공사", closes=now - timedelta(days=1))
    html = user_client.get("/bids").text
    assert "지난 전기공사" not in html
    table = html.split("<tbody>")[1]
    assert table.index("새 통신공사") < table.index("옛 전기공사")
    assert "32억 5천만 원" in html and "14억 원" in html
    assert "공사" in html and "용역" in html
    assert re.search(r'href="https://www\.g2b\.go\.kr/n/NEW"[^>]*target="_blank"[^>]*rel="noopener', html)
    assert "나라장터 공고 중 조건에 맞는 것을 하루 한 번 모아요" not in html  # 설명 글은 목록이 아니라 도움말에 (모양 규칙 7-0, 2027-01-01)
    assert "조달청 공고가 매일 새벽 모여요" in user_client.get("/help").text
    assert "지난 전기공사" in user_client.get("/bids?past=1").text


def _first_up(html):
    m = re.search(r'<section class="nextstep bid-now".*?</section>', html, re.S)
    return m and re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", m.group(0))).strip()


def test_the_nearest_deadline_comes_first(user_client, db):
    """목록 맨 위의 공고 하나: 일주일 안에 마감하는 것 가운데 별표한 것 먼저, 그다음 가까운 순. 찾거나 걸러 볼 때와 없을 때는 그리지 않는다."""
    now = datetime.now()
    add(db, "FAR", title="석 달 뒤 전기공사", closes=now + timedelta(days=90))
    add(db, "EIGHT", title="여드레 뒤 전기공사", closes=now + timedelta(days=8))
    add(db, "PAST", title="지난 전기공사", closes=now - timedelta(hours=1))
    assert _first_up(user_client.get("/bids").text) is None
    five, two = add(db, "FIVE", title="닷새 뒤 전기공사", closes=now + timedelta(days=5)), add(db, "TWO", title="이틀 뒤 전기공사", closes=now + timedelta(days=2))
    html = user_client.get("/bids").text
    assert _first_up(html).startswith("2일 뒤 마감 이틀 뒤 전기공사") and "32억 5천만 원" in _first_up(html) and _first_up(html).endswith("공고 보기")
    assert re.findall(r'class="button primary" href="([^"]+)"', html.split('<main id="main"')[1]) == [f"/bids/{two.id}"], "파란 버튼은 하나"
    for url in ("/bids?q=공사", "/bids?view=starred", "/bids?past=1"):
        assert _first_up(user_client.get(url).text) is None, url
    user_client.post(f"/bids/{five.id}/star")
    assert _first_up(user_client.get("/bids").text).startswith("5일 뒤 마감 · 별표한 공고 닷새 뒤 전기공사")


def test_a_notice_already_made_into_an_opportunity_is_not_first(user_client, db):
    row = add(db, "ONE", title="하루 뒤 전기공사", closes=datetime.now() + timedelta(days=1))
    assert "내일 마감" in _first_up(user_client.get("/bids").text)
    c = Customer(name="가상 기관")
    db.add(c)
    db.flush()
    db.add(Opportunity(name="가상 건", customer_id=c.id, source_type="bid_notice", source_id=row.id))
    db.commit()
    assert _first_up(user_client.get("/bids").text) is None


def test_new_label_and_seen(user_client, db):
    add(db, "A1")
    add(db, "A2", title="△△ 통신공사")
    db.add(Customer(name="첫 고객")); db.commit()  # 막 설치한 서버의 시작 카드가 아닌 홈
    home = user_client.get("/").text
    assert re.search(r'data-work="bids"[^>]*>새 입찰 공고 <b>2</b>', home)
    first = user_client.get("/bids").text
    assert first.count("새로 옴</b>") == 4  # 두 건, 넓은 화면의 줄과 휴대폰의 줄
    second = user_client.get("/bids").text
    assert "새로 옴" not in second
    assert 'data-work="bids"' not in user_client.get("/").text


def test_star_is_per_user(user_client, app, db):
    row = add(db, "A1")
    r = user_client.post(f"/bids/{row.id}/star", data={"next": "/bids"}, follow_redirects=False)
    assert r.status_code == 303 and "notice=bid_starred" in r.headers["location"]
    assert "○○ 전기공사" in user_client.get("/bids?view=starred").text
    other = _logged_in_client(app, db, "lee", "user")
    assert "○○ 전기공사" not in other.get("/bids?view=starred").text
    r = user_client.post(f"/bids/{row.id}/star", data={"next": "/bids"}, follow_redirects=False)
    assert "notice=bid_unstarred" in r.headers["location"]
    assert "○○ 전기공사" not in user_client.get("/bids?view=starred").text


def test_star_next_must_be_local(user_client, db):
    row = add(db, "A1")
    r = user_client.post(f"/bids/{row.id}/star", data={"next": "https://evil.example/"}, follow_redirects=False)
    assert r.headers["location"].startswith(f"/bids/{row.id}")


def test_memo_saves_and_conflict(user_client, db):
    row = add(db, "A1")
    page = user_client.get(f"/bids/{row.id}").text
    assert "메모" in page
    r = user_client.post(f"/bids/{row.id}/memo", data={"memo": "가나전기와 같이 볼 것"}, follow_redirects=False)
    assert r.status_code == 303 and "notice=saved" in r.headers["location"]
    page = user_client.get(f"/bids/{row.id}").text
    assert "가나전기와 같이 볼 것" in page
    old_rev = re.search(r'name="_rev" value="([^"]+)"', page).group(1)
    r = user_client.post(f"/bids/{row.id}/memo", data={"memo": "두 번째", "_rev": old_rev}, follow_redirects=False)
    assert r.status_code == 303
    r = user_client.post(f"/bids/{row.id}/memo", data={"memo": "옛 화면에서", "_rev": old_rev}, follow_redirects=False)
    assert r.status_code == 409 and 'data-conflict="changed"' in r.text and "옛 화면에서" in r.text
    assert "두 번째" in user_client.get(f"/bids/{row.id}").text


def test_memo_is_per_user(user_client, app, db):
    row = add(db, "A1")
    user_client.post(f"/bids/{row.id}/memo", data={"memo": "나만 보는 메모"})
    other = _logged_in_client(app, db, "lee", "user")
    assert "나만 보는 메모" not in other.get(f"/bids/{row.id}").text


def test_status_line(user_client, admin_client, db):
    assert "관리자가 인증키를 넣어야 해요" in user_client.get("/bids").text
    assert 'href="/admin/bids"' in admin_client.get("/bids").text
    assert 'href="/admin/bids"' not in user_client.get("/bids").text
    cfg = bids.get_config(db)
    cfg.key = "k-1234"
    bids.save_config(db, cfg)
    db.add(AppSetting(key=bids.LAST_SUCCESS_KEY, value=datetime(2026, 12, 10, 2, 3).isoformat()))
    db.commit()
    html = user_client.get("/bids").text
    assert "마지막 확인" in html and "02:03" in html
    db.add(AppSetting(key=bids.LAST_ERROR_KEY, value={"at": datetime(2026, 12, 11, 2, 0).isoformat(), "message": g2b._CODES["30"][0], "permanent": True, "key_tail": "1234"}))
    db.commit()
    html = user_client.get("/bids").text
    assert "마지막 확인 실패" in html and "등록되지 않은 키" in html
    # 받는 중에는 지난 실패 줄 대신 "받는 중" 을 보이고, 설정 화면의 상태 줄은 끝날 때까지 다시 부른다
    assert bids._LOCK.acquire(blocking=False)
    try:
        html = user_client.get("/bids").text
        assert "받는 중이에요" in html and "마지막 확인 실패" not in html
        page = admin_client.get("/admin/bids").text
        assert 'hx-get="/admin/bids/status"' in page and "마지막 확인 실패" not in page
        part = admin_client.get("/admin/bids/status").text
        assert "받는 중이에요" in part and 'hx-trigger="every 2s"' in part
    finally:
        bids._LOCK.release()
    part = admin_client.get("/admin/bids/status").text
    assert "마지막 확인 실패" in part and "hx-get" not in part
    assert user_client.get("/admin/bids/status").status_code in (302, 303, 403)


def test_detail_shows_fields(user_client, db):
    row = add(db, "R26BK01234567")
    html = user_client.get(f"/bids/{row.id}").text
    assert "R26BK01234567" in html and "32억 5천만 원" in html and "○○시 도로과" in html
    assert "파트너 후보" in html
    assert user_client.get("/bids/999999").status_code == 404


def test_corrected_label(user_client, db):
    row = add(db, "A1")
    n = g2b.Notice(no="A1", ord="001", kind="cnstwk", title="○○ 전기공사(정정)", agency="", demand_agency="", est_price=3_250_000_000,
                   budget=None, posted_at=datetime.now(), closes_at=datetime.now() + timedelta(days=5), opens_at=None, url="")
    bids.upsert(db, [n], datetime.now())
    db.commit()
    assert "정정됨" in user_client.get("/bids").text


def test_nav_badge_and_icon(user_client, db):
    add(db, "A1")
    html = user_client.get("/").text
    assert 'href="/bids"' in html and "입찰 공고" in html
    assert 'aria-label="새 입찰 공고 1건"' in html
    from app import ontology

    item = next(i for i in ontology.NAV_ITEMS if i.path == "bids")
    assert item.group == "source" and item.badge == "bids"
    assert "bids" in ontology.NAV_ICONS


def test_detail_shows_bid_method_and_region_when_present(user_client, db):
    row = add(db, "A1")
    row.raw = {"bidMethdNm": "전자입찰", "cntrctCnclsMthdNm": "제한경쟁", "prtcptLmtRgnNm": "서울특별시"}
    db.commit()
    html = user_client.get(f"/bids/{row.id}").text
    assert "전자입찰" in html and "제한경쟁" in html and "서울특별시" in html
