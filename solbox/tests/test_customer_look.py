"""고객 상세의 새 모양 (2027-01-01): 지금 할 일의 때와 큰 글, 접촉 이력 셋, 기본 정보와 담당자, 이어진 것, "더 보기" 하나."""
import re
from datetime import date, timedelta

import pytest

from app.models import Activity, Contact, CustomerNeed, Partner
from tests.test_next_step_screens import _blue, _opp, _strip, _text, world  # noqa: F401

T = date(2027, 1, 4)
EOK = 100_000_000


@pytest.fixture(autouse=True)
def this_day(monkeypatch):
    monkeypatch.setattr("app.routers.home.today", lambda: T)


def _page(w, who="me"):
    r = w[who].get(f"/customers/{w['customer'].id}")
    assert r.status_code == 200
    return r.text


def _act(db, w, days, title="통화", by="hana", **kw):
    a = Activity(**{"kind": "call", "date": T - timedelta(days=days), "title": title, "raw_text": "x", "created_by_id": w[by].id, **kw})
    a.customers = [w["customer"]]
    db.add(a)
    db.commit()
    return a


def _says(html):
    return tuple(_text(re.search(rf'<p class="{c}">(.*?)</p>', _strip(html), re.S).group(1)) for c in ("ns-head(?: check)?", "ns-text"))


def test_the_big_words_of_each_state(db, world):
    assert _says(_page(world)) == ("다음 할 일", "만난 이야기를 적어요")
    _act(db, world, 12)
    assert _says(_page(world)) == ("마지막 접촉 12일 전", "만난 이야기를 적어요")
    db.query(Activity).one().date = T - timedelta(days=42)
    db.commit()
    html = _page(world)
    assert _says(html) == ("42일째 연락 없음", "연락해 보고 이야기를 적어요") and 'class="ns-head check"' in html  # 30일이 넘으면 주황
    db.add_all(CustomerNeed(customer_id=world["customer"].id, content=x) for x in ("전기료", "그늘막"))
    db.commit()
    assert _says(_page(world)) == ("니즈 2건", "니즈를 영업기회로 만들어요")
    _opp(db, world, name="좋아요. 가자", amount=EOK, stage="negotiating")
    assert _says(_page(world)) == ("진행 중 1건 · 협상 · 1억 원", '"좋아요. 가자"를 이어 가요')
    _opp(db, world, name="둘째", amount=3 * EOK)
    html = _page(world)
    assert _says(html) == ("진행 중 2건 · 4억 원", "진행 중인 영업기회를 이어 가요") and len(_blue(html)) == 1


def test_one_button_for_making_an_opportunity_and_the_word_for_a_tied_need(db, world):
    """니즈를 담은 만들기가 할 일에 있으면 같은 일을 하는 링크를 아래에 또 두지 않는다. 묶인 니즈의 상태는 "영업기회로 만듦"."""
    need = CustomerNeed(customer_id=world["customer"].id, content="전기료")
    db.add(need)
    db.commit()
    html = _page(world)
    assert f"need_id={need.id}" in _strip(html) and html.count("/opportunities/new?customer_id=") == 1
    need.opportunity_id = _opp(db, world, name="태양광").id
    db.commit()
    html = _page(world)
    assert "영업기회로 만듦" in html and "+ 영업기회 만들기" in html  # 할 일이 "영업기회 보기" 면 더 만드는 링크는 남는다


def test_the_days_never_come_from_a_record_the_viewer_cannot_see(db, world):
    """다른 팀의 비공개 기록에서 나온 날짜는 띠에도 기본 정보에도 나오지 않는다."""
    from app.next_step import last_contacts

    _act(db, world, 50)
    seen = _act(db, world, 5, by="sechan")
    mine = last_contacts(db, world["hana"], [world["customer"].id])
    from app import visibility
    visible = [a for a in visibility.visible_rows(db, world["hana"], [seen])]
    assert mine == {world["customer"].id: T - timedelta(days=5 if visible else 50)}


def test_history_shows_three_and_says_how_many_are_left(db, world):
    for d in range(1, 6):
        _act(db, world, d, title=f"{d}번째")
    box = _page(world).split('id="contact-history"')[1].split("</section>")[0]
    assert [t for t in re.findall(r"(\d)번째</a>", box)] == ["1", "2", "3"] and "모두 보기</a>" in box and "5건" in box
    assert f'href="/customers/{world["customer"].id}/history"' in box
    assert _page(world).count(f'href="/activities/new?customer_id={world["customer"].id}"') == 1  # 지금 할 일의 파란 버튼과 겹치지 않는다


def test_empty_things_are_one_line_with_how_to_start(db, world):
    """없는 것은 구역을 그리지 않고 "이어진 것"의 줄로: 만들기 링크는 잃지 않는다. 띠에 있는 것은 한 번만."""
    html = _page(world)
    cid = world["customer"].id
    assert 'id="rel-R27-opportunity"' not in html and html.count(f'href="/opportunities/new?customer_id={cid}"') == 1  # 띠의 보조 버튼
    linked = html.split('class="card linked"')[1].split("</section>")[0]
    for path in ("/projects/new", "/proposals/new", "/needs/new"):
        assert f'href="{path}?customer_id={cid}"' in linked
    _opp(db, world, next_step="견적 보내기", amount=2 * EOK)
    html = _page(world)
    left = html.split('class="dmain"')[1].split('<aside class="daside"')[0]
    row = left.split('id="rel-R27-opportunity"')[1].split("</section>")[0]
    assert "가나시 태양광" in row and "견적 보내기" in row and "2억" in row and "+ 영업기회 만들기" in row


def test_people_can_be_called_and_changed(db, world):
    db.add(Contact(name="이담당", title="팀장", phone="010-0000-0000", email="dam@example.com", customer_id=world["customer"].id))
    db.commit()
    box = _page(world).split('id="contacts"')[1].split("</section>")[0]
    assert 'href="tel:010-0000-0000"' in box and "mailto:dam@example.com" in box and "/edit" in box and "+ 담당자 만들기" in box


def test_more_is_one_fold_and_keeps_every_tool(db, world):
    c = world["customer"]
    db.add_all([CustomerNeed(customer_name=c.name, content="이름만 적힌 니즈"), Partner(name=c.name)])
    db.commit()
    html = _page(world)
    assert html.count('id="more"') == 1
    top, more = html.split('id="more"')
    summary = _text(more.split("</summary>")[0])
    assert "이름이 같은 니즈 1건 잇기" in summary and "같은 회사 잇기" in summary  # 접혀 있어도 할 일이 있다는 것은 보인다
    for what in (f'action="/customers/{c.id}/link-needs"', f'action="/customers/{c.id}/same-company"', 'id="cowork"', "기록 정보"):
        assert what in more and what not in top
    assert f"/customers/{c.id}/delete" not in top
    assert html.index('id="contact-history"') < html.index('class="card key-info"') < html.index('class="card linked"') < html.index('id="team-chat"') < html.index('id="more"')


def test_wide_screens_hide_only_the_second_write_button():
    """PC 에서는 큰 글 옆의 글자 버튼 "활동 기록 쓰기"만 숨긴다 (큰 버튼일 때는 그대로)."""
    from pathlib import Path

    css = (Path(__file__).resolve().parent.parent / "app/static/app.css").read_text(encoding="utf-8")
    wide = css.split("/* 한 단일 때")[1].split("@media (min-width: 1100px) {")[1].split("\n}\n")[0]
    assert ".detail-look:has(.met-write) .ns-acts > a.button:not(.primary)[data-write-here] { display: none; }" in wide  # 접촉 이력에 같은 링크가 있는 화면에서만
