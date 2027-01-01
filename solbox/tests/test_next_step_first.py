"""다음 할 일을 바로 알려 주기 (2027-01-01): 적어 둔 할 일 먼저, 맞지 않는 수주 금액, 프로젝트에서 이어지는 수주 마무리,
짧아진 수주·실패 화면. 이름과 금액은 모두 지어낸 것이다."""
import re
import subprocess
import sys
from datetime import date
from html import unescape

import pytest

from app.models import Contract, OpportunityInsight, Project
from app.opportunities import WON_GUESS
from tests.conftest import nloc
from tests.test_next_step_screens import _blue, _fields, _opp, _strip, _text, world  # noqa: F401  (world 는 고정 장치)

EOK = 100_000_000
DIFFER = "수주 금액과 계약 금액이 달라요"  # 띠는 큰 글이라 마침표가 없고, 다른 화면은 있다


def _won(db, w, by="hana", contract_by="hana", amount=3 * EOK, won_amount=2 * EOK, **kw):
    """수주하고 결재일·계약·프로젝트까지 있는 건 (계약 금액만 다르게 할 수 있다)."""
    o = _opp(db, w, stage="won", won_approved_on=date(2027, 1, 5), won_amount=won_amount, **kw)
    c = Contract(name="가나시 계약", customer_id=o.customer_id, created_by_id=w[contract_by].id, status="signed", amount=amount)
    c.opportunities = [o]
    j = Project(name="가나시 사업", customer_id=o.customer_id, created_by_id=w[by].id)
    db.add_all([c, j])
    db.flush()
    o.project_id = j.id
    db.commit()
    return o, c, j


def test_different_amounts_are_the_next_thing_to_do_on_every_screen(db, world):
    o, c, j = _won(db, world)
    me = world["me"]
    html = me.get(f"/opportunities/{o.id}").text
    assert re.search(rf"{DIFFER} 수주 [23]억 원, 계약 [23]억 원\. 맞는 금액으로 고쳐요\.", _text(_strip(html))) and "마무리가 끝났어요" not in html and "금액 고치기" in _strip(html)
    assert "2억" in html and "3억" in html and _text(html).count(DIFFER) == 1  # 두 금액은 카드에, 같은 말은 한 번
    assert DIFFER in _text(_strip(me.get(f"/contracts/{c.id}").text)) and DIFFER in _text(_strip(me.get(f"/projects/{j.id}").text))
    assert DIFFER in me.get("/goals?year=2027").text
    f = _fields(me.get(f"/opportunities/{o.id}?do=win").text, f"/opportunities/{o.id}/win-date")
    me.post(f"/opportunities/{o.id}/win-date", data={**f, "won_amount": "3억"})
    html = me.get(f"/opportunities/{o.id}").text
    assert _strip(html) == "" and "모두 끝났어요" in html and DIFFER not in _text(html)  # 할 일이 없으면 띠도 없다 (새 모양 2027-01-01). 끝난 것은 마무리 카드가 말한다
    for url in (f"/contracts/{c.id}", f"/projects/{j.id}", "/goals?year=2027"):
        assert DIFFER not in _text(me.get(url).text)


def test_amount_of_a_contract_out_of_view_is_never_compared(db, world):
    o, c, j = _won(db, world, contract_by="sechan", amount=7 * EOK)
    me = world["me"]
    for url in (f"/opportunities/{o.id}", f"/projects/{j.id}", "/goals?year=2027"):
        html = me.get(url).text
        assert DIFFER not in _text(html) and "7억" not in html and "가나시 계약" not in html
    r = me.post(f"/opportunities/{o.id}/win-date", data={"won_approved_on": "틀림"})  # 다시 그린 화면도 같다
    assert r.status_code == 400 and DIFFER not in _text(r.text) and "7억" not in r.text


def test_project_page_carries_on_with_what_the_win_still_needs(db, world):
    o = _opp(db, world, stage="won", won_approved_on=date(2027, 1, 5))
    j = Project(name="가나시 사업", customer_id=o.customer_id, created_by_id=world["hana"].id)
    db.add(j)
    db.flush()
    o.project_id = j.id
    db.commit()
    html = world["me"].get(f"/projects/{j.id}").text
    assert "계약서를 올려요" in _strip(html) and f"/contracts/upload?opportunity_id={o.id}" in _strip(html) and len(_blue(html)) == 1
    c = Contract(name="가나시 계약", customer_id=o.customer_id, created_by_id=world["hana"].id)  # 프로젝트에 바로 이은 계약도 계약서로 본다
    c.projects = [j]
    db.add(c)
    db.commit()
    assert "활동 기록 쓰기" in _strip(world["me"].get(f"/projects/{j.id}").text) and "계약서를 올려요" not in _strip(world["me"].get(f"/projects/{j.id}").text)


def test_win_page_starts_with_the_expected_amount_and_says_so(db, world):
    o = _opp(db, world, amount=35 * EOK // 10)
    me, url = world["me"], f"/opportunities/{o.id}"
    page = me.get(f"{url}/close?to=won").text
    f = _fields(page, f"{url}/close")
    assert f["won_amount"] == ["3.5억"] and WON_GUESS in page and "왜 이겼나요?" in page and len(_blue(page)) == 1
    form = page[page.index(f'action="{url}/close"'):]
    assert form.index('name="won_approved_on"') < form.index("data-with-day") < form.index('name="won_amount"') < form.index('name="joint_win"') < form.index('name="project_name"')  # 결재일 → 금액 → 공동 수주 → 프로젝트 (모양 규칙 7-9 가)
    assert 'id="more"' not in form and 'name="note"' not in form  # 메모는 영업기회 "고치기"에서
    r = me.post(f"{url}/close", data={**f, "reason": "other"}, follow_redirects=False)  # 결재일이 없으면 채워 둔 금액은 확정 금액이 아니다
    db.refresh(o)
    assert (o.stage, o.won_amount, o.won_approved_on) == ("won", None, None) and o.project_id
    assert nloc(r) == f"{url}?prev=discovery&notice=won_converted" and "수주를 축하해요" in _strip(me.get(url).text)


def test_win_page_saves_the_amount_with_or_without_the_date(db, world):
    o = _opp(db, world, amount=35 * EOK // 10)
    me, url = world["me"], f"/opportunities/{o.id}"
    f = {**_fields(me.get(f"{url}/close?to=won").text, f"{url}/close"), "reason": "other"}
    r = me.post(f"{url}/close", data={**f, "won_amount": "3.2억"})  # 고쳐 쓴 금액은 말없이 버리지 않는다
    db.refresh(o)
    assert (o.stage, o.won_amount, o.won_approved_on) == ("won", 32 * EOK // 10, None) and "품의 결재일을 적어요 적으면 실적에 들어가요." in _text(_strip(r.text))
    p = _opp(db, world, name="다른 건", amount=35 * EOK // 10)
    url = f"/opportunities/{p.id}"
    f = {**_fields(me.get(f"{url}/close?to=won").text, f"{url}/close"), "reason": "other"}
    me.post(f"{url}/close", data={**f, "won_approved_on": "2027-01-05"})
    db.refresh(p)
    assert (p.won_amount, p.won_approved_on) == (35 * EOK // 10, date(2027, 1, 5))


def test_an_amount_changed_by_hand_is_never_hidden(db, world):
    """금액 줄은 채워 둔 예상 금액 그대로일 때만 결재일을 적기 전까지 감춘다. 고친 금액은 결재일 없이도 저장되므로, 까닭을 빠뜨려 다시 그린 화면에서도 보인다."""
    o = _opp(db, world, amount=35 * EOK // 10)
    me, url = world["me"], f"/opportunities/{o.id}/close"
    first = me.get(f"{url}?to=won").text
    f = _fields(first, url)
    again = me.post(url, data={**f, "reason": ""}).text
    changed = me.post(url, data={**f, "won_amount": "3.2억", "reason": ""})
    assert "data-with-day" in first and "data-with-day" in again
    assert changed.status_code == 400 and "data-with-day" not in changed.text and "3억 2천만 원" in changed.text and _fields(changed.text, url)["won_amount"] == ["3.2억"]
    assert "data-with-day" not in me.post(url, data={**f, "won_amount": "", "reason": ""}).text  # 지운 것도 고친 것
    o.won_amount = 3 * EOK  # 이미 적어 둔 수주 금액도 보인다
    db.commit()
    assert "data-with-day" not in me.get(f"{url}?to=won").text


def test_win_page_says_which_year_when_it_is_not_this_one(db, world):
    o = _opp(db, world, amount=35 * EOK // 10)
    me, url = world["me"], f"/opportunities/{o.id}/close"
    f = _fields(me.get(f"{url}?to=won").text, url)
    line = re.compile(r'<p class="muted help wide" data-year-of="f-won_approved_on" data-year="(\d{4})" aria-live="polite"( hidden)?>([^<]*)</p>')
    year, hidden, say = line.search(me.get(f"{url}?to=won").text).groups()
    assert hidden and not say
    last = int(year) - 1
    assert line.search(me.post(url, data={**f, "won_approved_on": f"{last}-12-20", "reason": ""}).text).groups() == (year, None, f"{last}년 실적이에요.")
    r = me.post(url, data={**f, "won_approved_on": f"{last}-12-20", "reason": "other"})
    assert f"수주는 저장됐어요. {last}년 실적이에요." in r.text


def test_the_reason_note_is_written_in_the_edit_screen(db, world):
    """이긴 까닭의 메모: 수주로 바꾸는 화면에서 뺀 칸이 고치기의 "수주 확정" 묶음에 있다. 칸이 없는 폼은 적어 둔 메모를 건드리지 않는다."""
    o = _opp(db, world, stage="won", close_reason="other", close_note="처음 메모")
    me, url = world["me"], f"/opportunities/{o.id}"
    page = me.get(f"{url}/edit").text
    fold = page.split('id="win"', 1)[1].split("</details>", 1)[0]
    f = _fields(page, url)
    assert 'name="note"' in fold and f["note"] == ["처음 메모"]
    me.post(url, data={k: v for k, v in f.items() if k != "note"})
    db.refresh(o)
    assert o.close_note == "처음 메모"
    me.post(url, data={**_fields(me.get(f"{url}/edit").text, url), "note": " 끝까지 믿고 맡김 "})
    db.refresh(o)
    assert (o.stage, o.close_reason, o.close_note) == ("won", "other", "끝까지 믿고 맡김")
    wrong = me.post(url, data={**_fields(me.get(f"{url}/edit").text, url), "note": "쓰던 메모", "name": ""})
    assert wrong.status_code == 400 and _fields(wrong.text, url)["note"] == ["쓰던 메모"]
    clash = me.post(url, data={**f, "note": "늦은 메모"})  # 먼저 열어 둔 화면: 덮지 않고 견주어 보인다
    db.refresh(o)
    assert clash.status_code == 409 and o.close_note == "끝까지 믿고 맡김" and _fields(clash.text, url)["note"] == ["늦은 메모"]
    o.stage, o.close_reason, o.close_note = "proposing", "", ""
    db.commit()
    page = me.get(f"{url}/edit").text
    assert 'name="note"' not in page
    me.post(url, data={**_fields(page, url), "note": "끼워 넣은 글"})  # 진행 중인 건에는 사유 메모가 없다
    db.refresh(o)
    assert o.close_note == ""


def test_losing_page_keeps_the_note_open(db, world):
    o = _opp(db, world)
    page = world["me"].get(f"/opportunities/{o.id}/close?to=lost").text
    assert "왜 놓쳤나요?" in page and 'id="more"' not in page and 'name="note"' in page and "won_amount" not in page


def test_detail_says_each_thing_once(db, world):
    """띠와 같은 버튼이 본문에 없고, 자주 보지 않는 카드는 "더 보기" 안에 있다. 적어 둔 할 일은 띠에만 보인다."""
    o = _opp(db, world, next_step="")
    me, url = world["me"], f"/opportunities/{o.id}"
    html = me.get(url).text
    make = f'href="/proposals/new?customer_id={o.customer_id}&amp;opportunity_id={o.id}"'
    assert html.count(make) + html.count(unescape(make)) == 1 and "함께 챙길 것" not in html
    head, more = html.split('id="more"')
    assert not more.startswith(" open") and 'id="checks"' in more and 'id="checks"' not in head and "변경 이력" in more
    o.next_step = "수정 견적 보내기"
    db.commit()
    head = me.get(url).text.split('id="more"')[0]
    assert "수정 견적 보내기" in _strip(head) and "수정 견적 보내기" not in _text(head.split('class="card key-info"')[1].split("</section>")[0])
    o.next_step_due = date(2026, 1, 2)  # 날짜가 지났으면 띠에 폼이 둘이다: 칸의 id 가 겹치지 않는다
    db.commit()
    ids = re.findall(r'\sid="([^"]+)"', me.get(url).text)
    assert sorted({i for i in ids if ids.count(i) > 1}) == []


@pytest.mark.parametrize("path", ["?do=done", "?do=due", "?do=next"])
def test_only_the_opened_form_is_left_in_the_strip(db, world, path):
    o = _opp(db, world, next_step="견적 보내기", next_step_due=date(2026, 1, 2))
    html = world["me"].get(f"/opportunities/{o.id}{path}").text
    assert _strip(html).count('class="ns-form"') == 1 and len(_blue(html)) == 1


def test_waiting_ai_suggestions_fold_into_one_line(db, world):
    o = _opp(db, world)
    me, url = world["me"], f"/opportunities/{o.id}"
    assert 'id="ai-band"' not in me.get(url).text
    db.add(OpportunityInsight(opportunity_id=o.id, briefing={}, basis={}, suggestions=[
        {"id": 1, "kind": "field", "field": "amount", "value": 3 * EOK, "evidence": "3억이라고 했다", "state": "pending", "verified": True}]))
    db.commit()
    html = me.get(url).text
    assert '<details class="ai-band ai-draft" id="ai-band">' in html and '<summary>AI 제안 1건 · 반영할지 골라 주세요</summary>' in html


@pytest.mark.parametrize("name", ["app.main", "app.next_step", "app.lineage", "app.opportunity_sources"])
def test_each_module_opens_on_its_own(name):
    """새 파이썬에서 앱과, 서로 쓰는 세 파일을 하나씩 불러 본다. 부르는 순서가 물리면 앱이 켜지지 않는다."""
    r = subprocess.run([sys.executable, "-c", f"import {name}"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-300:]
