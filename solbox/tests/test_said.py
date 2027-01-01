"""누른 뒤의 알림과 되돌리기 (모양 규칙 7-9 다, 2027-01-01): 그 기록의 값으로 말하고, 되돌리기는 같은 저장 주소로 보낸다. 이름은 모두 지어낸 것이다."""
import re
from datetime import date, timedelta
from urllib.parse import unquote

import pytest

from app.guards import rev_of
from app.models import Customer, Opportunity
from sqlalchemy import select

from app.models import User

SOON = date.today() + timedelta(days=5)


def _opp(db, **kw):
    c = Customer(name="한빛"); db.add(c); db.flush()
    kim = db.scalars(select(User).where(User.username == "kim")).one()
    o = Opportunity(name="한빛 절감", customer_id=c.id, owner_user_id=kim.id, **kw); db.add(o); db.commit()
    return o


def _save(client, db, o, path, **data):
    db.refresh(o)
    r = client.post(f"/opportunities/{o.id}/{path}", data={"_rev": rev_of(o), **data}, follow_redirects=False)
    assert r.status_code == 303, r.text[:300]
    page = client.get(r.headers["location"]).text
    db.refresh(o)
    found = re.search(r'<div class="flash [^>]*data-flash[^>]*>.*?<span class="flash-text">(.*?)</span>', page, re.S)
    key = re.search(r'name="undo" value="(\d+)"', page)
    return (found.group(1).replace("&#34;", '"') if found else ""), (key.group(1) if key else None), unquote(r.headers["location"])


def _day(d):
    return f"{d.month}월 {d.day}일"


def test_done_says_what_was_finished_and_can_be_undone(user_client, db):
    o = _opp(db, next_step="견적 보내기", next_step_due=SOON)
    text, key, url = _save(user_client, db, o, "next-step", which="done", next_step="", next_step_due="")
    assert text == '"견적 보내기"를 끝냈어요. 다음에 할 일을 적어요.' and key and "견적" not in url, "주소에는 쓴 글이 없다"
    assert o.next_step == "" and o.next_step_due is None
    text, again, _ = _save(user_client, db, o, "next-step", undo=key)
    assert text == "되돌렸어요. 바꾸기 전 값으로 돌아왔어요." and again is None
    assert o.next_step == "견적 보내기" and o.next_step_due == SOON
    text, _, _ = _save(user_client, db, o, "next-step", undo=key)
    assert "되돌릴 수 없어요" in text and o.next_step == "견적 보내기", "같은 되돌리기를 두 번 보내도 한 번만"
    text, key, _ = _save(user_client, db, o, "next-step", which="done", next_step="회신 받기", next_step_due=SOON.isoformat())
    assert text == '"견적 보내기"를 끝냈어요. 다음은 "회신 받기"예요.' and key


def test_writing_and_moving_a_day(user_client, db):
    o = _opp(db)
    text, key, _ = _save(user_client, db, o, "next-step", next_step="견적 보내기", next_step_due=SOON.isoformat())
    assert text == f"할 일을 적었어요. {_day(SOON)}에 홈 맨 위에 보여요."
    _save(user_client, db, o, "next-step", undo=key)
    assert o.next_step == "" and o.next_step_due is None
    _save(user_client, db, o, "next-step", next_step="견적 보내기", next_step_due=SOON.isoformat())
    later = SOON + timedelta(days=2)
    text, key, _ = _save(user_client, db, o, "next-step", which="due", next_step="견적 보내기", next_step_due=later.isoformat())
    assert text.startswith(f"날짜를 {_day(later)}") and text.endswith("바꿨어요.")
    _save(user_client, db, o, "next-step", undo=key)
    assert o.next_step == "견적 보내기" and o.next_step_due == SOON


def test_undo_stops_when_someone_changed_it(user_client, admin_client, db):
    o = _opp(db, next_step="견적 보내기")
    _, key, _ = _save(user_client, db, o, "next-step", which="done", next_step="")
    _save(admin_client, db, o, "next-step", next_step="회신 받기")
    text, _, _ = _save(user_client, db, o, "next-step", undo=key)
    assert text.startswith("그사이 ") and " 님이 고쳐서 되돌릴 수 없어요." in text and o.next_step == "회신 받기"
    text, _, _ = _save(admin_client, db, o, "next-step", undo="1")
    assert "되돌릴 수 없어요" in text and o.next_step == "회신 받기", "남의 번호나 틀린 번호는 무시"


def test_win_date_says_the_year_and_the_amount(user_client, db):
    o = _opp(db, stage="won", amount=250_000_000)
    today = date.today()
    text, key, _ = _save(user_client, db, o, "win-date", won_approved_on=today.isoformat(), won_amount="2억")
    assert text.startswith(f"결재일을 적었어요. {today.year}년 수주에 ") and text.endswith("들어갔어요.") and "2억" in text
    _save(user_client, db, o, "win-date", undo=key)
    assert o.won_approved_on is None and o.won_amount is None
    text, key, _ = _save(user_client, db, o, "win-date", which="amount", won_amount="3억")
    assert text.startswith("수주 금액을 3억") and key
    last = date(today.year - 1, 12, 30)
    text, _, _ = _save(user_client, db, o, "win-date", won_approved_on=last.isoformat(), won_amount="3억")
    assert f"{last.year}년 수주에" in text


def test_joint_mark_and_partner_come_back_both_ways(user_client, db):
    o = _opp(db, stage="won", won_approved_on=date.today(), won_amount=100_000_000)
    base = {"won_approved_on": date.today().isoformat(), "won_amount": "1억", "joint": "1"}
    _, key, _ = _save(user_client, db, o, "win-date", **base, joint_win="1", joint_with="가온")
    assert o.joint_win and o.joint_with == "가온" and key
    _save(user_client, db, o, "win-date", undo=key)
    assert not o.joint_win and not o.joint_with
    _save(user_client, db, o, "win-date", **base, joint_win="1", joint_with="가온")
    _, key, _ = _save(user_client, db, o, "win-date", **base)
    assert not o.joint_win and not o.joint_with and key
    _save(user_client, db, o, "win-date", undo=key)
    assert o.joint_win and o.joint_with == "가온", "푼 표시를 되돌리면 함께한 곳의 이름도 돌아온다"


def _won(client, db):
    """결재일과 금액, 공동 수주를 막 적은 수주 건 (앞 저장이 방금이다)."""
    o = _opp(db, stage="won")
    base = {"won_approved_on": date.today().isoformat(), "won_amount": "2억", "joint": "1", "joint_win": "1"}
    _, key, _ = _save(client, db, o, "win-date", **base, joint_with="가온")
    assert key and o.won_amount == 200_000_000
    return o, base


def test_only_the_partner_changed(user_client, db):
    o, base = _won(user_client, db)
    text, key, _ = _save(user_client, db, o, "win-date", **base, joint_with="나래")
    assert text == "함께한 곳을 고쳤어요." and key
    _save(user_client, db, o, "win-date", undo=key)
    assert (o.won_approved_on, o.won_amount, o.joint_win, o.joint_with) == (date.today(), 200_000_000, True, "가온")


def test_saving_the_same_win_again_offers_nothing_to_undo(user_client, db):
    o, base = _won(user_client, db)
    text, key, url = _save(user_client, db, o, "win-date", **base, joint_with="가온")
    assert text == "바뀐 것이 없어요. 적어 둔 그대로예요." and key is None and "saved=" not in url
    text, key, _ = _save(user_client, db, o, "win-date", which="amount", won_amount="2억")
    assert text == "바뀐 것이 없어요. 적어 둔 그대로예요." and key is None
    assert (o.won_approved_on, o.won_amount) == (date.today(), 200_000_000)


def test_saving_the_same_task_again_offers_nothing_to_undo(user_client, db):
    o = _opp(db)
    task = {"next_step": "견적 보내기", "next_step_due": SOON.isoformat()}
    _, key, _ = _save(user_client, db, o, "next-step", **task)
    assert key
    for which in ("next", "due"):
        text, key, _ = _save(user_client, db, o, "next-step", which=which, **task)
        assert text == "바뀐 것이 없어요. 적어 둔 그대로예요." and key is None


def test_two_saves_in_a_row_undo_only_the_second(user_client, db):
    o, _ = _won(user_client, db)
    _, key, _ = _save(user_client, db, o, "win-date", which="amount", won_amount="3억")
    _save(user_client, db, o, "win-date", undo=key)
    assert (o.won_approved_on, o.won_amount, o.joint_with) == (date.today(), 200_000_000, "가온")
    day = {"next_step_due": SOON.isoformat()}
    _save(user_client, db, o, "next-step", next_step="견적 보내기", **day)
    _, key, _ = _save(user_client, db, o, "next-step", next_step="회신 받기", **day)
    _save(user_client, db, o, "next-step", undo=key)
    assert (o.next_step, o.next_step_due) == ("견적 보내기", SOON)


def test_the_number_in_the_address_is_checked(user_client, admin_client, db):
    """주소의 번호는 그대로 믿지 않는다: 마지막이 아니거나, 내 저장이 아니거나, 없는 번호면 되돌리기를 그리지 않는다."""
    o, base = _won(user_client, db)
    first = max(ch.id for ch in o.field_changes)
    _, key, url = _save(user_client, db, o, "win-date", which="amount", won_amount="3억")
    assert f"saved={key}" in url and f'name="undo" value="{key}"' in user_client.get(url).text
    for other in (str(first), "", "x", "999999"):
        assert 'name="undo" value="' not in user_client.get(url.replace(f"saved={key}", f"saved={other}")).text
    assert f'name="undo" value="{key}"' not in admin_client.get(url).text


def test_partner_is_in_the_history_of_that_record_only(app, db):
    """함께한 곳의 이력은 그 영업기회의 변경 이력에 보이고, 그 영업기회를 볼 수 없는 사람에게는 화면이 열리지 않는다."""
    from app.models import OpportunityFieldChange
    from tests.test_team_visibility import _login, _world
    w = _world(app, db)
    o = w["B"]["opportunity"]
    o.stage = "won"; db.commit()
    park = _login(app, "park")
    _save(park, db, o, "win-date", won_approved_on=date.today().isoformat(), won_amount="1억", joint="1", joint_win="1", joint_with="가온이음")
    assert [(ch.old_value, ch.new_value) for ch in db.scalars(select(OpportunityFieldChange).where(OpportunityFieldChange.field == "joint_with"))] == [("", "가온이음")]
    assert "함께 수주한 곳" in park.get(f"/opportunities/{o.id}").text
    kim = _login(app, "kim")
    assert kim.get(f"/opportunities/{o.id}").status_code == 404
    for url in ("/opportunities", "/opportunities/analysis", "/", "/search?q=가온이음"):
        assert "가온이음</" not in kim.get(url).text


def test_stage_and_win_say_what_comes_next(user_client, db):
    o = _opp(db, stage="proposing")
    text, _, url = _save(user_client, db, o, "stage", stage="negotiating")
    assert text == "협상으로 바꿨어요. 결과가 나오면 수주로 바꿔요." and "prev=proposing" in url
    o.next_step = "계약 조건 묻기"; db.commit()
    text, _, _ = _save(user_client, db, o, "stage", stage="proposing")
    assert text.endswith('바꿨어요. 다음은 "계약 조건 묻기"예요.') and "확인 항목" not in text
    text, _, _ = _save(user_client, db, o, "close", stage="won", reason="price")
    assert text.startswith("수주를 축하해요! 수주는 저장됐어요. 다음은 결재일 적기예요.")


def test_someone_moved_the_stage_first(user_client, admin_client, db):
    o = _opp(db)
    _save(admin_client, db, o, "stage", stage="proposing")
    text, _, _ = _save(user_client, db, o, "stage", stage="negotiating", seen="discovery")
    assert "님이 먼저 단계를 바꿨어요. 지금 내용을 보여 드려요." in text and o.stage == "proposing"


def test_undo_is_refused_where_the_record_is_not_visible(app, db):
    """되돌리기도 다른 저장과 같은 문을 지난다: 볼 수 없는 영업기회와 로그인하지 않은 사람은 막힌다."""
    from fastapi.testclient import TestClient
    from tests.test_team_visibility import _login, _world
    w = _world(app, db)
    o = w["B"]["opportunity"]
    o.next_step = "견적 보내기"; db.commit()
    park = _login(app, "park")
    _, key, _ = _save(park, db, o, "next-step", which="done", next_step="")
    assert key and o.next_step == ""
    kim, nobody = _login(app, "kim"), TestClient(app)
    for path in ("next-step", "win-date"):
        assert kim.post(f"/opportunities/{o.id}/{path}", data={"undo": key}, follow_redirects=False).status_code == 404
        r = nobody.post(f"/opportunities/{o.id}/{path}", data={"undo": key}, follow_redirects=False)
        assert r.status_code in (303, 401, 403) and "notice" not in r.headers.get("location", "")
    db.refresh(o)
    assert o.next_step == ""
    _save(park, db, o, "next-step", undo=key)
    assert o.next_step == "견적 보내기", "볼 수 있는 사람은 그대로 된다"


@pytest.mark.parametrize("path, fields, kept", [("next-step", {"which": "done", "next_step": ""}, ("next_step", "회신 받기")),
                                                ("win-date", {"won_approved_on": date.today().isoformat(), "won_amount": "2억"}, ("won_amount", 300_000_000))])
def test_undo_never_covers_a_save_that_slips_in_between(user_client, app, db, monkeypatch, path, fields, kept):
    """두 사람이 거의 함께 눌러, 되돌리기가 기록을 읽은 뒤 쓰기 전에 남의 저장이 끼어도 덮지 않는다."""
    from app import said
    o = _opp(db, next_step="견적 보내기", stage="won" if path == "win-date" else "discovery")
    _, key, _ = _save(user_client, db, o, path, **fields)
    real = said.undo

    def slow(opp, *args):
        done = real(opp, *args)
        with app.state.session_factory() as other:  # 그 사이 다른 사람이 저장했다
            setattr(other.get(Opportunity, opp.id), *kept)
            other.commit()
        return done
    monkeypatch.setattr(said, "undo", slow)
    text, again, _ = _save(user_client, db, o, path, undo=key)
    assert "되돌릴 수 없어요" in text and again is None and getattr(o, kept[0]) == kept[1]
