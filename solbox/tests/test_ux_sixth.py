"""6차 비평 개선 (2026-12-03): 홈의 영업기회 다음 할 일(F3), 영업기회 상세의 최근 접촉(F4),
손으로 쓰는 활동 기록 폼 접기(F25), 휴대폰 "+"가 보는 기록을 이어받기(F28), 글 속 링크 누름 높이."""
from datetime import date, timedelta
from pathlib import Path

from app.models import Activity, Customer, Opportunity

STATIC = Path(__file__).resolve().parents[1] / "app" / "static"


def _opp(db, **kw):
    c = Customer(name="한빛병원")
    db.add(c); db.flush()
    o = Opportunity(name="관제 도입", customer_id=c.id, **kw)
    db.add(o); db.commit()
    return c, o


def test_home_lists_opportunity_next_steps_due_soon(user_client, db):
    _opp(db, next_step="견적 보내기", next_step_due=date.today() + timedelta(days=1))
    page = user_client.get("/?opp=all").text
    card = page.split('id="h-fu"', 1)[1].split("</section>", 1)[0]
    assert '<b class="todo-kind">영업기회</b>' in card and "내일" in card and "견적 보내기" in card and "한빛병원" in card


def test_home_skips_far_or_missing_next_steps(user_client, db):
    _opp(db, next_step="먼 일", next_step_due=date.today() + timedelta(days=90))
    assert "먼 일" not in user_client.get("/").text


def test_opportunity_detail_shows_recent_contact(user_client, db):
    c, o = _opp(db)
    a = Activity(kind="meeting", date=date.today(), title="첫 미팅", raw_text="x")
    a.customers.append(c)
    db.add(a); db.commit()
    page = user_client.get(f"/opportunities/{o.id}").text
    assert "한빛병원 최근 접촉" in page and "첫 미팅" in page
    assert f"opportunity_id={o.id}" in page


def test_manual_form_folds_optional_sections(user_client):
    page = user_client.get("/activities/new?manual=1").text
    assert '<details class="formsec" id="summary-sec">' in page
    assert '<details class="formsec" id="needs-sec">' in page
    assert page.count("어떤 이야기를 했나요?") == 1 and "원문 메모" not in page[page.index("<form method"):], "글 칸의 이름은 한 번만 보인다"


def test_tab_plus_follows_the_record_on_screen():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    block = js.split('document.querySelector(".tabbar .tab-add")', 1)[1].split("})();", 1)[0]
    assert "data-write-here" in block and "customer_id" in block


def test_inline_links_get_taller_tap_area():
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    rule = css.split(".list-table a.row-title, .result-list a.row-title, .li-row span.grow a", 1)[1].split("}", 1)[0]
    assert "padding-block: 5px" in rule and "margin-block: -5px" in rule
