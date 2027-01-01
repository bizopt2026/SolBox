"""남은 목록의 새 모양 (사용자 2027-01-01 "ui 디자인도 손 많이 댔으면 좋겠어. 직관적으로."): 배지 대신 글자, 급한 것만 눈에 띄게."""
import re
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from app.models import Activity, AIThread, BidNotice, BidPlan, Customer, DeptOpportunity, Initiative, Intake, Report, Strategy, User

TODAY = date.today()


def _me(db):
    return db.scalars(select(User).where(User.username == "kim")).one()


def _add(db, *rows):
    db.add_all(rows)
    db.commit()
    return rows[0]


def _rows(html):
    return re.findall(r"<tr>(.*?)</tr>", html.split("<tbody>", 1)[1].split("</tbody>", 1)[0], re.S)


def _text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _notice(no, left, **kw):
    return BidNotice(no=no, title=no, kind="Servc", agency="조달청", demand_agency="가나시", closes_at=datetime.combine(TODAY, datetime.max.time()) + timedelta(days=left), **kw)


def test_lists_speak_in_words_and_lines(user_client, db):
    me = _me(db)
    c = _add(db, Customer(name="가나시"))
    _add(db, Activity(title="만남", raw_text="x", date=TODAY, customers=[c], review_state="pending", created_by_id=me.id), Initiative(title="견적표"), Strategy(title="주차장 먼저"),
         Report(unit="week", period_start=TODAY, period_end=TODAY, created_by_id=me.id, team_id=me.team_id), Intake(status="ready", created_by_id=me.id),
         _notice("공고", 9), BidPlan(no="P1", title="계획"), DeptOpportunity(code="D1", name="냉방"), AIThread(target_type="strategy", target_id=1, title="대화", created_by_id=me.id))
    for url in ("/activities", "/initiatives", "/strategies", "/reports", "/intake", "/bids", "/bid-plans", "/dept-opportunities/list", "/ai/threads"):
        page = user_client.get(url).text
        row = _rows(page)[0]
        assert 'class="list-table line-table' in page and 'class="badge' not in row, url
        assert 'class="lt-low"' in row, f"{url}: 휴대폰의 둘째 줄"
        assert 'class="tools tools-plain"' in page and not re.search(r'<nav class="seg" aria-label="(종류|상태|보기|대화 구분)"', page), url
    assert "확인 전" in _text(_rows(user_client.get("/activities").text)[0])


def test_upload_row_waiting_for_me_has_the_button(user_client, db):
    me = _me(db)
    ready = _add(db, Intake(status="ready", created_by_id=me.id))
    done = _add(db, Intake(status="applied", created_by_id=me.id))
    page = user_client.get("/intake").text
    assert re.search(rf'<a class="button small" href="/intake/{ready.id}"[^>]*>확인하기</a>', page) and f'class="button small" href="/intake/{done.id}"' not in page
    assert 'href="/intake/cards"' in page.split("</header>")[0] or 'href="/intake/cards">명함 파일 가져오기</a>' in page


@pytest.mark.parametrize("left,text,warn", [(0, "오늘 마감", True), (3, "3일 남음", True), (4, "4일 남음", False)])
def test_bid_says_how_many_days_are_left(user_client, db, left, text, warn):
    _add(db, _notice("공고", left))
    row = _rows(user_client.get("/bids").text)[0]
    small = re.search(r'<small class="([^"]*)">([^<]*)</small></td>', row)
    assert small.group(2) == text and (small.group(1) == "warn-text") == warn


def test_past_bid_is_not_called_due_today(user_client, db):
    _add(db, BidNotice(no="1", title="지난 공고", kind="Servc", closes_at=datetime.now() - timedelta(seconds=5)))
    assert "지난 공고" in _text(_rows(user_client.get("/bids?past=1").text)[0].split("lt-low")[1]) and "오늘 마감" not in user_client.get("/bids?past=1").text


def test_bid_names_both_offices_when_they_differ(user_client, db):
    _add(db, _notice("공고", 9), BidNotice(no="같음", title="같음", agency="다라시", demand_agency="다라시"))
    page = user_client.get("/bids").text
    assert "공고기관 조달청" in page and "공고기관 다라시" not in page


def test_late_task_says_the_days_and_chips_follow_what_is_there(user_client, db):
    _add(db, Initiative(title="견적표", due=TODAY - timedelta(days=3)))
    page = user_client.get("/initiatives").text
    assert "3일 지남" in page and "내 담당 <b>" not in page and "사업 방향과 다름" not in page and "담당 없음" in page
    db.scalars(select(Initiative)).one().owner_user_id = _me(db).id
    db.commit()
    assert "내 담당 <b>1</b>" in user_client.get("/initiatives").text


def test_department_first_screen_folds_into_three(user_client, db):
    _add(db, DeptOpportunity(code="D1", name="냉방", amount=100_000_000, expected_date=TODAY + timedelta(days=20)))
    page = user_client.get("/dept-opportunities").text
    folds = re.findall(r'<details class="formsec more-fold dept-fold" id="(\w+)"[^>]*>\s*<summary>([^<]+)', page)
    assert [(i, n.strip()) for i, n in folds if i != "briefing"] == [("numbers", "숫자와 달마다 예상 수주"), ("matrix", "사업분류와 본부 표")]
    assert page.index('id="dept-first"') < page.index('id="numbers"') < page.index('id="matrix"')
    assert page.index('id="numbers"') < page.index('id="dept-months"') < page.index('id="matrix"') < page.index('class="list-table dept-matrix"')


def test_department_list_marks_only_what_needs_a_look(user_client, db):
    _add(db, DeptOpportunity(code="D1", name="지난 건", expected_date=date(TODAY.year - 1, 3, 1), client="가나공단"), DeptOpportunity(code="D2", name="앞으로", expected_date=TODAY + timedelta(days=40)))
    rows = {re.search(r'class="row-title"[^>]*>([^<]+)', r).group(1): r for r in _rows(user_client.get("/dept-opportunities/list").text)}
    assert "지남" in rows["지난 건"] and "가나공단" in rows["지난 건"] and "지남" not in rows["앞으로"] and "발주처 없음" in rows["앞으로"]


def test_upsell_word_is_gone_from_the_dept_screens(admin_client, db):
    """본부 영업기회는 어디서나 "함께 제안할" 로 말한다 (2027-01-01). 저장된 자리 이름은 그대로 두고 화면의 말만 바꾼다."""
    from app import dept_opps, materials, notices, ontology
    _add(db, DeptOpportunity(code="U1", name="건", status_bucket="open"))
    for url in ("/dept-opportunities", "/dept-opportunities/list", "/dept-opportunities/list?cand=1", "/dept-opportunities/themes", "/help", "/admin/jobs"):
        page = admin_client.get(url).text
        assert "업셀링" not in page, url
    assert "함께 제안할 테마" in admin_client.get("/dept-opportunities").text
    assert materials.place_names([dept_opps.CITED_PLACE, "방향 1"]) == ["함께 제안할 것", "방향 1"]
    assert not [k for k, v in ontology.JOB_KINDS.items() if "업셀링" in v] and "업셀링" not in str(notices.NOTICES)
