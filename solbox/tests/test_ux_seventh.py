"""7차 개선 (2026-12-03, 6차 비평 F1~F37): 같은 건수 구분 탭 숨김, 건너뛴 단계, 되돌린 알림, 원문 메모 필수 문구,
되돌리기, 고객 상세의 다음 동작·후속 조치 줄, 분석의 지금 파이프라인, 칩 빼기, AI 꺼짐 안내, 백업 카드."""
import re
from datetime import date, datetime, timedelta

from app import notices
from app.models import Activity, Customer, FollowUp, Opportunity
from tests.conftest import nloc


def _opp(db, **kw):
    c = Customer(name="한빛병원")
    db.add(c); db.flush()
    o = Opportunity(name="관제 도입", customer_id=c.id, **kw)
    db.add(o); db.commit()
    return c, o


def test_seg_hidden_when_every_tab_has_same_count(user_client, db):
    _opp(db)  # 진행 중 1 = 전체 1, 나머지 0 → 걸러도 결과가 같아 보이는 탭만 남지는 않는다
    html = user_client.get("/opportunities?q=관제").text
    nav = re.search(r'<nav class="seg".*?</nav>', html, re.S)
    if nav:
        counts = set(re.findall(r"<b>(\d+)</b>", nav.group(0)))
        assert len(counts) > 1, "모든 탭 건수가 같으면 탭 줄을 그리지 않는다 (6차 F5)"


def test_skipped_stage_is_marked(user_client, db):
    _c, o = _opp(db)
    user_client.post(f"/opportunities/{o.id}/stage", data={"stage": "negotiating"}, follow_redirects=False)
    page = user_client.get(f"/opportunities/{o.id}").text
    bar = re.search(r'class="stagebar".*?</form>', page, re.S).group(0)
    assert "skipped" in bar and "건너뜀" in bar


def test_undo_notice_says_undone():
    assert notices.lookup("stage_undone.tapping").text == "되돌렸어요: '태핑'" or "되돌렸어요" in notices.lookup("stage_undone.tapping").text
    assert notices.lookup("opportunity_stage_undone.discovery").text == "되돌렸어요: '발굴'"


def test_undo_keeps_the_time_moving_forward(user_client, db):
    _c, o = _opp(db)
    db.refresh(o)
    before = o.updated_at
    r = user_client.post(f"/opportunities/{o.id}/stage", data={"stage": "proposing"}, follow_redirects=False)
    assert re.search(r"prev=([^&]+)", nloc(r)).group(1) == "discovery"
    db.refresh(o)
    moved = o.updated_at
    r = user_client.post(f"/opportunities/{o.id}/stage", data={"stage": "discovery", "undo": "1"}, follow_redirects=False)
    assert "opportunity_stage_undone.discovery" in nloc(r)
    db.expire_all()
    o = db.get(Opportunity, o.id)
    assert o.stage == "discovery" and before < moved < o.updated_at


def test_manual_form_requires_raw_memo_without_file_words(user_client):
    page = user_client.get("/activities/new?manual=1").text
    assert 'id="raw-memo"' in page and "어떤 이야기를 했나요?" in page
    r = user_client.post("/activities", data={"raw_text": "", "title": "회의", "kind": "meeting", "date": date.today().isoformat()})
    assert "어떤 이야기를 했는지 적어 주세요" in r.text and ".txt, .md" not in r.text.split("어떤 이야기를 했는지 적어 주세요")[1][:200]


def test_customer_detail_primary_is_activity_and_follow_ups_are_rows(user_client, db):
    c = Customer(name="가람")
    a = Activity(raw_text="x", title="회의", date=date.today(), customers=[c],
                 follow_ups=[FollowUp(task="견적 보내기", due=date.today() + timedelta(days=2), position=0)])
    db.add(a); db.commit()
    page = user_client.get(f"/customers/{c.id}").text
    head = re.search(r'<section class="nextstep".*?</section>', page, re.S).group(0)  # 제목 줄 밑 띠 (직관성 개선 2027-01-01)
    assert f'class="button primary" href="/activities/new?customer_id={c.id}"' in head and "활동 기록 쓰기" in head
    assert "영업기회 만들기" in head
    card = page.split('id="rel-D6"')[1].split("</section>")[0]
    assert "견적 보내기" in card and "내 담당으로" in card


def test_analysis_shows_current_pipeline(user_client, db):
    _opp(db, amount=1000)
    page = user_client.get("/opportunities/analysis").text
    assert "먼저 볼 건" in page and "지난 기간 돌아보기" in page
    assert page.index("먼저 볼 건") < page.index("수주 예정 달") < page.index("지난 기간 돌아보기")


def test_prefill_chip_can_be_removed(user_client, db):
    c = Customer(name="가람")
    db.add(c); db.commit()
    _, o = _opp(db)
    page = user_client.get(f"/activities/new?customer_id={c.id}&opportunity_id={o.id}").text
    assert 'data-unchip="opportunity_id"' in page and '<option value="">' in page.split('id="f-customer_id"')[1]  # 고객은 "바꾸기"를 누르면 비울 수 있다


def test_admin_sees_how_to_turn_ai_on(admin_client):  # 시험 서버는 처리기가 꺼져 있다 (conftest)
    page = admin_client.get("/bm-lab").text
    assert 'href="/admin/system#ai-note">켜는 법</a>' in page
    assert 'AI 대화 <span class="sr-only">(꺼짐)</span>' in admin_client.get("/").text


def test_system_page_keeps_backup_button_with_folder(admin_client):
    page = admin_client.get("/admin/system").text
    card = page.split('id="backup-card"')[1].split("</section>")[0]
    assert 'action="/admin/system/backup"' in card and "데이터 크기" in page and "지금 백업" in page
