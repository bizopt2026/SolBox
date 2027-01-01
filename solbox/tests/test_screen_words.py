"""화면 글과 동작 (2027-01-01): 누른 버튼의 말이 열린 곳의 제목, 남의 할 일은 이름과 함께 한 번 묻기, 새 기록의 니즈를 고른 영업기회에 함께 잇기,
목표의 지난 기한·지난해, 메뉴를 하는 일로 나누기. 이름은 모두 지어낸 것이다."""
import re
from datetime import date, timedelta
from pathlib import Path

from app import deck_gates, goals, ontology
from app.models import Activity, BidNotice, CustomerNeed, Opportunity, Proposal, User
from app.opportunity_sources import _from_bid
from tests.conftest import nloc
from tests.test_activity_strip import _page, _record
from tests.test_goals import _ask, _card
from tests.test_goals import _page as _goal_page
from tests.test_next_step_screens import _blue, _fields, _opp, _strip, world  # noqa: F401

TODAY = date.today()


# ---- 누른 말이 제목 ----

def test_next_form_says_write_when_there_is_nothing_yet(world, db):
    o = _opp(db, world, next_step="")
    strip = _strip(world["me"].get(f"/opportunities/{o.id}?do=next").text)
    assert ">할 일 적기</summary>" in strip and "고치기" not in strip
    o.next_step, o.next_step_due = "견적 보내기", TODAY + timedelta(days=3)
    db.commit()
    assert ">할 일 바꾸기</summary>" in _strip(world["me"].get(f"/opportunities/{o.id}?do=next").text)


def test_joint_opens_the_win_form_under_its_own_name(world, db):
    o = _opp(db, world, stage="won", won_approved_on=TODAY, won_amount=100)
    page = world["me"].get(f"/opportunities/{o.id}?do=joint").text
    assert ">공동 수주 표시하기</summary>" in page and 'name="joint_win"' in page and re.search(r'<details class="ns-form" id="ns-win" open>', page)
    assert ">결재일 적기</summary>" in world["me"].get(f"/opportunities/{o.id}?do=win").text
    o.stage = "proposal"
    db.commit()
    assert "공동 수주 표시하기" not in world["me"].get(f"/opportunities/{o.id}?do=joint").text  # 수주하지 않은 건에서는 무시


# ---- 남의 할 일 ----

def test_my_task_comes_before_someone_elses(world, db):
    a = _record(db, world, [("남의 급한 일", TODAY - timedelta(days=5)), ("내 일", TODAY)], customers=[world["customer"]])
    a.follow_ups[0].owner, a.follow_ups[1].owner_user_id = "이두리", world["hana"].id
    db.commit()
    page = _page(world, a)
    assert "내 일" in _strip(page) and "남의 급한 일" not in _strip(page) and ">끝냈어요</button>" in _strip(page) and "data-confirm" not in _strip(page)


def test_someone_elses_task_is_named_and_asked_once(world, db):
    a = _record(db, world, [("보고서 보내기", TODAY - timedelta(days=2))], customers=[world["customer"]])
    f = a.follow_ups[0]
    f.owner = "이두리 과장"
    db.commit()
    page = _page(world, a)
    strip = _strip(page)
    assert "이두리 과장 담당 · 2일 지났어요" in strip and "보고서 보내기" in strip
    assert 'data-confirm="이두리 과장 담당의 할 일이에요. 끝낸 것으로 표시할까요?"' in strip and 'class="button primary"' not in strip and _blue(page) == []
    send = _fields(page, f"/follow-ups/{f.id}/toggle")
    assert send["done"] == ["1"]


def test_task_with_my_account_or_my_name_is_mine(world, db):
    a = _record(db, world, [("계정", TODAY), ("이름", None)], customers=[world["customer"]])
    a.follow_ups[0].owner, a.follow_ups[0].owner_user_id = "다른 글", world["hana"].id
    a.follow_ups[1].owner = f"{world['hana'].name} 과장"
    db.commit()
    assert "할 일이 2건 남았어요" in _strip(_page(world, a))


# ---- 새 기록의 니즈 ----

def _create(w, opps=(), needs=("전기료를 줄이고 싶다",), customer=None):
    c = customer or w["customer"]
    data = {"kind": "meeting", "date": TODAY.isoformat(), "title": "첫 만남", "raw_text": "메모", "customer_ids": [str(c.id)],
            "opportunity_ids": [str(o.id) for o in opps], "ds_customer": [c.name] * len(needs), "ds_content": list(needs), "ds_field": [""] * len(needs)}
    return w["me"].post("/activities", data=data, follow_redirects=False)


def test_needs_of_a_new_record_follow_the_picked_opportunity(world, db):
    o = _opp(db, world)
    r = _create(world, [o], ("전기료", "주차"))
    assert "activity_created.0.2.2" in nloc(r)
    db.expire_all()
    a = db.query(Activity).one()
    assert [n.opportunity_id for n in a.needs] == [o.id, o.id]
    page = world["me"].get(r.headers["location"]).text
    assert "기록을 저장했어요. 니즈 2건은 고른 영업기회에 붙였어요." in page and ">되돌리기</button>" in page and "영업기회에 이어졌어요" in _strip(page)
    undo = _fields(page, f"/activities/{a.id}/attach/undo")
    world["me"].post(f"/activities/{a.id}/attach/undo", data=undo)
    db.expire_all()
    assert [n.opportunity_id for n in a.needs] == [None, None] and a.opportunities == [o]  # 고른 영업기회는 그대로


def test_needs_wait_when_it_is_not_clear_which(world, db):
    one, two = _opp(db, world), Opportunity(name="둘째 건", customer_id=world["customer"].id, stage="discovery", owner_user_id=world["hana"].id)
    lost = Opportunity(name="지난 건", customer_id=world["customer"].id, stage="lost", owner_user_id=world["hana"].id)
    db.add_all([two, lost])
    db.commit()
    for picked in ([one, two], [], [lost]):
        r = _create(world, picked)
        assert nloc(r).endswith("activity_created.0.1")
    db.expire_all()
    assert [n.opportunity_id for n in db.query(CustomerNeed)] == [None, None, None]


def test_hidden_opportunity_is_never_bound(world, db):
    """다른 팀 영업기회의 번호를 보내도 니즈를 잇지 않는다."""
    away = db.query(User).filter(User.id.not_in([world["hana"].id])).filter(User.team_id.is_not(None), User.team_id != world["hana"].team_id).first()
    o = Opportunity(name="다른 팀 건", customer_id=world["customer"].id, stage="discovery", owner_user_id=away.id)
    db.add(o)
    db.commit()
    r = _create(world, [o])
    db.expire_all()
    assert not re.search(r"activity_created\.0\.1\.\d", r.headers.get("location") or "") and all(n.opportunity_id is None for n in db.query(CustomerNeed))


# ---- 고객 상세의 니즈, 공고 기관 ----

def test_customer_button_carries_every_need(world, db):
    c = world["customer"]
    db.add_all([CustomerNeed(customer_id=c.id, customer_name=c.name, content=t) for t in ("전기료", "주차")])
    db.commit()
    ids = [n.id for n in db.query(CustomerNeed).order_by(CustomerNeed.id)]
    strip = _strip(world["me"].get(f"/customers/{c.id}").text)
    assert "니즈 2건" in strip and f"/opportunities/new?customer_id={c.id}" + "".join(f"&amp;need_id={i}" for i in ids) in strip


def test_bid_memo_names_the_right_office(db):
    both = BidNotice(no="A1", ord="00", title="공사", agency="조달 기관", demand_agency="쓰는 기관")
    only = BidNotice(no="A2", ord="00", title="공사", agency="조달 기관")
    db.add_all([both, only])
    db.commit()
    assert "수요기관 쓰는 기관" in _from_bid(db, None, both.id).form["memo"] and "공고기관 조달 기관" in _from_bid(db, None, only.id).form["memo"]


# ---- 목표 ----

def test_past_deadline_no_longer_promises_a_result(user_client, db, monkeypatch):
    html = _goal_page(user_client, monkeypatch, today=date(2027, 9, 1))
    assert _ask(html, "proposal") == ("기한이 지났어요. 6월 30일까지의 날짜만 더 셀 수 있어요.", None, None) and "6월 30일까지 · 지났어요" in _card(html, "proposal")
    assert "실적에 들어가요" in _ask(html, "won")[0]  # 기한이 남은 지표는 그대로


def test_a_year_opens_as_itself(user_client, monkeypatch):
    html = _goal_page(user_client, monkeypatch, url="/goals?year=2026")
    assert "2026년에는 정해 둔 목표가 없어서 실적만 보여요." in html and 'href="/goals?year=2027"' in html and "progressbar" not in html
    assert "2030년에는 정해 둔 목표가 없어요." in _goal_page(user_client, monkeypatch, today=date(2030, 1, 5), url="/goals?year=2030")
    assert "goal-row" in _goal_page(user_client, monkeypatch, url="/goals?year=99999") and "goal-row" in _goal_page(user_client, monkeypatch, url="/goals")


def test_review_date_says_whether_it_counted(world, db):
    p = Proposal(title="가상 제안", customer_id=world["customer"].id, team_id=world["hana"].team_id)
    db.add(p)
    db.commit()
    for day, code, words in (("2027-05-01", "feasibility_counted.2027", "2027년 제안 실적에 들어갔어요"), ("2027-08-01", "feasibility_late.2027", "실적에는 들어가지 않아요"), ("2025-01-01", "target_saved", "저장했어요"), ("", "target_saved", "저장했어요")):
        r = world["me"].post(f"/proposals/{p.id}/target", data={"feasibility_done_on": day, "request_memo": ""}, follow_redirects=False)
        assert r.status_code == 303 and f"notice={code}" in nloc(r), day
        assert words in world["me"].get(r.headers["location"]).text
    assert goals.proposal_counts(date(2027, 6, 30)) and goals.proposal_counts(date(2027, 7, 1)) is False and goals.proposal_counts(date(2025, 1, 1)) is None


# ---- 메뉴와 PPT ----

def test_menu_keeps_every_place_under_what_you_do():
    groups = {g.label: [i.href for i in g.items] for g in ontology.nav_groups()}
    assert groups["기회 찾기"] == ["/needs", "/bids", "/dept-opportunities", "/research"] and groups["솔루션 준비"] == ["/solutions", "/partners", "/bms"]
    assert "source" in ontology.FOLDED_NAV_GROUPS and "prep" in ontology.FOLDED_NAV_GROUPS


def test_deck_findings_are_one_line_per_page():
    f = deck_gates._finding
    rows = deck_gates.by_slide([f("warn", "#28-W 글자 넘침", 4, "가"), f("error", "본문 최대 y", 4, "나"), f("error", "#1 줄표", 4, "긴 줄이 있어요"), f("warn", "#6 로고", None, "로고"), f("error", "#5b-2 굵게 속성", 2, "다")])
    assert rows == [{"slide": 2, "texts": ["글자나 색이 다른 장과 조금 달라요. 그대로 써도 돼요"]}, {"slide": 4, "texts": ["글이 많아서 넘쳐요. 줄이면 맞아요", "긴 줄이 있어요"]}, {"slide": None, "texts": ["로고"]}]
    assert deck_gates.by_slide([f("warn", "빈 카드", 3, "가"), f("warn", "글이 적은 장", 3, "나")]) == [{"slide": 3, "texts": ["빈 곳이 많아요. 글을 더하거나 앞뒤 장과 합쳐요"]}]
    assert deck_gates.by_slide([f("warn", "빈 카드", 3, "가"), f("warn", "글 분량", 3, "나")])[0]["texts"] == ["글이 많아서 넘쳐요. 줄이면 맞아요"] and deck_gates.by_slide(None) == []
    source = Path(deck_gates.__file__).read_text(encoding="utf-8")
    for gate in deck_gates._PLAIN_OF:
        head = gate if not gate.startswith("최소 글자") else "최소 글자 {deck.MIN_FONT_PT}pt"
        assert source.count(head) >= 2, gate  # 이름이 바뀐 검사가 모음에 남지 않게
