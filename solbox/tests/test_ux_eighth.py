"""8차 개선 (2026-12-03, 7차 비평 F1~F27): 지금 단계의 "건너뜀" 제거, 동작 이름 규칙, 사업 모델 이름, 분석 화면, 후속 조치 되돌림 알림,
도움말 찾기 0건, 시스템 화면 순서, 오류 화면 숫자, 원문 메모 required, "AI가" 붙여 쓰기."""
import re
from pathlib import Path

from app import notices, ontology
from app.models import Customer, FollowUp, Activity, Opportunity

APP = Path(__file__).resolve().parents[1] / "app"


def _opp(db, **kw):
    c = Customer(name="한빛병원")
    db.add(c); db.flush()
    o = Opportunity(name="관제 도입", customer_id=c.id, **kw)
    db.add(o); db.commit()
    return c, o


def test_current_stage_is_never_skipped(user_client, db):
    _c, o = _opp(db)
    bar = re.search(r'class="stagebar".*?</form>', user_client.get(f"/opportunities/{o.id}").text, re.S).group(0)
    assert "건너뜀" not in bar and "skipped" not in bar
    user_client.post(f"/opportunities/{o.id}/stage", data={"stage": "negotiating"}, follow_redirects=False)
    bar = re.search(r'class="stagebar".*?</form>', user_client.get(f"/opportunities/{o.id}").text, re.S).group(0)
    current = re.search(r'<button[^>]*class="step current"[^>]*>.*?</button>', bar, re.S).group(0)
    assert "건너뜀" not in current and bar.count("건너뜀") == 1  # 제안 중만 (처음 단계 발굴은 들어간 적이 있는 단계)


def test_create_labels_follow_one_rule(user_client):
    for url, label in (("/customers", "고객 만들기"), ("/proposals", "제안 만들기"), ("/opportunities", "영업기회 만들기")):
        assert f'aria-label="{label}"' in user_client.get(url).text, url  # 목록의 만들기 버튼은 앞의 "+" 없이 (2027-01-01)
    assert 'href="/intake/new">파일 올리기</a>' in user_client.get("/solutions").text
    page = user_client.get("/customers/new").text
    assert "고객 만들기" in page and "고객 등록" not in page


def test_bm_is_called_business_model_on_screen():
    assert ontology.label("bm") == "사업 모델"


def test_analysis_period_sits_by_the_period_tabs(user_client, db):
    _opp(db, amount=1000)
    page = user_client.get("/opportunities/analysis").text
    head = re.search(r'<header class="page-header.*?</header>', page, re.S).group(0)
    assert "최근 90일" not in head and "기준" in head
    assert re.search(r"지난 기간 돌아보기 <small[^>]*>최근 90일", page)
    assert "tone-bar" not in page  # 막대는 회청, 첫 줄이 말하는 값 하나만 파랑 (2027-01-01)


def test_follow_up_undo_notice_says_what():
    assert notices.lookup("fu_undone.open").text == "되돌렸어요. 다시 남은 할 일이에요."
    assert notices.lookup("fu_undone.done").text == "되돌렸어요. 다시 끝낸 일이에요."


def test_follow_up_list_offers_mine_on_unowned_rows(user_client, db):
    c = Customer(name="가람")
    a = Activity(raw_text="x", title="회의", customers=[c], follow_ups=[FollowUp(task="샘플 보내기", position=0)])
    db.add(a); db.commit()
    page = user_client.get("/follow-ups?view=none").text
    row = re.search(r'<li class="fu todo[^"]*" id="fu-\d+">.*?샘플 보내기.*?</li>', page, re.S).group(0)
    assert 'name="action" value="mine"' in row and "내 담당으로 받기" in row and "끝냈어요" not in row


def test_help_find_has_next_step_when_nothing_matches(user_client):
    page = user_client.get("/help").text
    assert 'id="help-find-search"' in page
    js = (APP / "static" / "app.js").read_text(encoding="utf-8")
    assert "dl.keys > div" in js and "help-find-search" in js


def test_system_page_puts_backup_under_status(admin_client):
    page = admin_client.get("/admin/system").text
    assert page.index('id="backup-card"') < page.index('id="checks"')


def test_error_page_hides_status_number(user_client):
    page = user_client.get("/customers/999999").text
    assert 'class="error-code"' not in page


def test_manual_raw_memo_is_natively_required(user_client):
    page = user_client.get("/activities/new?manual=1").text
    area = re.search(r'<textarea id="f-raw_text"[^>]*>', page).group(0)
    assert " required" in area


def test_ai_particle_is_attached_in_screen_text():
    bad = re.compile(r"AI (가|를|는|로|에서|의|와)(?=[\s.,·)'\"<])")
    hits = [str(p.relative_to(APP)) for p in (APP / "templates").rglob("*.html") if bad.search(p.read_text(encoding="utf-8"))]
    hits += [n for n in ("ontology.py", "notices.py") if bad.search((APP / n).read_text(encoding="utf-8"))]
    assert hits == []
