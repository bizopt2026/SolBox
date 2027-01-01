"""입력과 만들기 화면 쉽게 2 (2027-01-01, 디자인 규칙 7-4): 영업기회 고치기, 수주·실패로 바꾸기, 계약 올리기·적기·고치기. 이름은 모두 지어낸 것이다."""
import html as html_lib
import re
from datetime import date

import pytest

from app import notices
from app.models import BM, Contact, Contract, CustomerNeed, Opportunity, Partner, Project, Team, User
from tests.test_easy_forms import _known, _shown
from tests.test_next_step_screens import _fields, _opp, world  # noqa: F401  (world 는 고정 장치)

EOK = 100_000_000


def _form(page):
    return re.search(r'<form method="post"[^>]*class="form-page ask[^"]*".*?</form>', page, re.S).group(0)


def _folds(form):
    """접힌 묶음: {id: (펴졌나, 줄의 글)}."""
    rows = re.findall(r'<details class="formsec form-more"(?: id="([\w-]+)")?( open)?>\s*<summary>(.*?)</summary>', form, re.S)
    return {name: (bool(opened), re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", line))).strip()) for name, opened, line in rows}


def _full_opp(db, world):
    """모든 칸이 찬 영업기회."""
    c = world["customer"]
    o = _opp(db, world, amount=35 * EOK // 10, expected_close=date(2027, 3, 31), next_step="수정 견적", next_step_due=date(2027, 1, 20), memo="첫 만남", business_types="build",
             owner_user_id=world["hana"].id, won_approved_on=date(2027, 2, 1), won_amount=3 * EOK, won_approval_ref="품의 1", joint_win=True, joint_with="협력사")
    need, person, bm = CustomerNeed(customer_id=c.id, content="그늘막", opportunity_id=o.id), Contact(customer_id=c.id, name="홍길동"), BM(name="햇빛 사업")
    db.add_all([need, person, bm])
    db.flush()
    o.solutions, o.contacts, o.bm_id = [world["solution"]], [person], bm.id
    db.commit()
    return o


OPP = ("name", "customer_id", "bm_id", "memo", "business_types", "amount", "expected_close", "owner_user_id", "next_step", "next_step_due", "won_approved_on", "won_amount", "won_approval_ref", "joint_win", "joint_with", "stage")


def test_editing_an_opportunity_shows_five_boxes_and_says_the_rest(world, db):
    o = _full_opp(db, world)
    form = _form(world["me"].get(f"/opportunities/{o.id}/edit").text)
    assert _shown(form) == ["amount", "expected_close", "next_step", "next_step_due", "owner_user_id"]
    folds = _folds(form)
    assert list(folds) == ["basic", "links", "win"] and not any(opened for opened, _ in folds.values())
    assert folds["basic"][1].startswith("기본 정보 채운 칸 5개: 이름 ") and f"고객 {world['customer'].name}" in folds["basic"][1]
    assert folds["links"][1] == "이어진 것 채운 칸 3개: 고객 니즈 1건 · 솔루션 1개 · 담당자 1명"
    assert "채운 칸 4개: 결재일 2월 1일 · 금액 3억 원" in folds["win"][1]
    assert "저장하면 영업기회 화면으로 돌아가요." in form and 'class="primary">저장</button>' in form


def test_saving_with_everything_folded_keeps_every_value(world, db):
    """접힌 칸도 그대로 전송된다: 연 그대로 저장하거나 보이는 칸 하나만 고쳐도 나머지 값과 이어진 것이 남는다."""
    o = _full_opp(db, world)
    me, url = world["me"], f"/opportunities/{o.id}"
    before = {k: getattr(o, k) for k in OPP}
    links = lambda: ([s.id for s in o.solutions], [p.id for p in o.contacts], sorted(n.id for n in db.query(CustomerNeed).filter_by(opportunity_id=o.id)))
    kept = links()
    assert all(kept)
    for change in ({}, {"next_step": "계약서 보내기"}):
        data = {**_fields(me.get(f"{url}/edit").text, url), **change}
        assert me.post(url, data=data, follow_redirects=False).status_code == 303
        db.expire_all()
        assert {k: getattr(o, k) for k in OPP} == {**before, **change} and links() == kept


@pytest.mark.parametrize("name, typed, fold", [("name", "", "basic"), ("won_amount", "많이", "win"), ("won_approved_on", "언젠가", "win"), ("amount", "많이", None)])
def test_an_error_in_a_folded_group_opens_only_that_group(world, db, name, typed, fold):
    o = _full_opp(db, world)
    me, url = world["me"], f"/opportunities/{o.id}"
    r = me.post(url, data={**_fields(me.get(f"{url}/edit").text, url), name: typed})
    folds = _folds(_form(r.text))
    assert r.status_code == 400 and f'id="e-{name}"' in r.text and [k for k, (opened, _) in folds.items() if opened] == ([fold] if fold else [])
    assert ("고칠 칸 1곳" in r.text) == bool(fold)


def test_when_someone_else_saved_first_nothing_stays_folded(world, db):
    """남이 먼저 고쳤으면 값을 견줘야 하므로 모두 펴서 보인다."""
    o = _full_opp(db, world)
    me, url = world["me"], f"/opportunities/{o.id}"
    data = _fields(me.get(f"{url}/edit").text, url)
    o.memo = "다른 사람이 고침"
    db.commit()
    r = me.post(url, data=data)
    assert r.status_code == 409 and all(opened for opened, _ in _folds(_form(r.text)).values())


def test_a_need_to_attach_is_seen_already_ticked(world, db):
    o = _opp(db, world)
    n = CustomerNeed(customer_id=o.customer_id, content="충전기 자리")
    db.add(n)
    db.commit()
    folds = _folds(_form(world["me"].get(f"/opportunities/{o.id}/edit?need_id={n.id}").text))
    assert folds["links"][0] and not folds["basic"][0] and not folds["win"][0]


# ---- 수주·실패로 바꾸기 ----

def test_winning_keeps_what_counts_in_sight(world, db):
    """꼭 적는 것은 까닭 하나, 실적에 걸리는 결재일, 금액, 공동 수주는 접지 않는다. 프로젝트는 글로 말한다."""
    o = _opp(db, world, amount=35 * EOK // 10)
    me, url = world["me"], f"/opportunities/{o.id}"
    form = _form(me.get(f"{url}/close?to=won").text)
    assert _shown(form) == ["reason", "won_approved_on", "won_amount", "joint_win", "joint_with"] and form.count('<span class="req">') == 1  # 함께한 곳은 체크했을 때만 보인다 (CSS)
    assert _known(form) == {"make_project": "수주한 뒤의 일을 적을 프로젝트도 만들어요"}
    assert "비워 두면 올해 실적에 아직 들어가지 않아요." in form
    assert form.index('name="make_project"') > form.index('name="joint_win"') and form.index('class="after-save"') < form.index('class="primary"') and ">그만두기</a>" in form
    lost = _form(me.get(f"{url}/close?to=lost").text)
    assert _shown(lost) == ["reason", "note"] and "danger-fill" in lost
    r = me.post(f"{url}/close", data={**_fields(me.get(f"{url}/close?to=won").text, f"{url}/close"), "reason": "", "won_approved_on": "2020-12-30"})
    assert r.status_code == 400 and 'value="2020-12-30"' in r.text  # 적은 날은 남는다. 어느 해 실적인지는 저장한 뒤의 알림이 말한다 (test_win_record)


def test_leaving_the_date_blank_keeps_the_amount_as_a_guess(world, db):
    o = _opp(db, world, amount=35 * EOK // 10)
    me, url = world["me"], f"/opportunities/{o.id}/close"
    me.post(url, data={**_fields(me.get(f"{url}?to=won").text, url), "reason": "other"})
    db.refresh(o)
    assert (o.stage, o.won_amount, o.amount) == ("won", None, 35 * EOK // 10) and o.project_id


def test_switching_the_project_off_is_seen_again(world, db):
    o = _opp(db, world)
    me, url = world["me"], f"/opportunities/{o.id}/close"
    f = _fields(me.get(f"{url}?to=won").text, url)
    f.pop("make_project")
    r = me.post(url, data={**f, "reason": ""})
    assert r.status_code == 400 and "make_project" not in _known(_form(r.text)) and not re.search(r'name="make_project"[^>]*checked', r.text)
    me.post(url, data={**f, "reason": "other"})
    db.refresh(o)
    assert o.stage == "won" and o.project_id is None


def test_winning_without_opening_anything_keeps_what_was_known(world, db):
    o = _opp(db, world, amount=35 * EOK // 10, won_approved_on=date(2027, 1, 5), won_amount=3 * EOK, joint_win=True, joint_with="협력사")
    me, url = world["me"], f"/opportunities/{o.id}/close"
    page = me.get(f"{url}?to=won").text
    assert re.search(r'name="joint_win"[^>]*checked', page) and 'value="협력사"' in page
    assert me.post(url, data={**_fields(page, url), "reason": "other"}, follow_redirects=False).status_code == 303
    db.refresh(o)
    assert (o.stage, o.won_amount, o.won_approved_on, o.joint_win, o.joint_with) == ("won", 3 * EOK, date(2027, 1, 5), True, "협력사")


def test_a_wrong_amount_while_winning_becomes_a_box(world, db):
    o = _opp(db, world)
    me, url = world["me"], f"/opportunities/{o.id}/close"
    r = me.post(url, data={**_fields(me.get(f"{url}?to=won").text, url), "reason": "other", "won_amount": "많이"})
    assert r.status_code == 400 and 'id="e-won_amount"' in r.text and "won_amount" not in _known(_form(r.text)) and 'value="많이"' in r.text


# ---- 계약 ----

CONTRACT = ("name", "customer_id", "partner_id", "kind", "our_role", "status", "start_on", "end_on", "amount", "currency", "vat_included", "unit_price", "auto_renew", "notice_days", "termination_note",
            "owner_user_id", "reviewers", "waiting_to", "waiting_what", "waiting_since", "storage_note", "memo", "parent_id", "signed_on", "payment_terms", "special_notes")


def _full_contract(db, world, **kw):
    pj, pt = Project(name="공사", customer_id=world["customer"].id, created_by_id=world["hana"].id), Partner(name="가나에너지")
    o = _opp(db, world)
    db.add_all([pj, pt])
    db.flush()
    c = Contract(**{**dict(name="공급 계약", customer_id=o.customer_id, kind="", our_role="", status="signed", start_on=date(2027, 1, 5), end_on=date(2027, 12, 31), amount=3 * EOK, currency="KRW", vat_included=False,
                           auto_renew=True, notice_days=90, termination_note="90일", owner_user_id=world["hana"].id, reviewers="검토자", waiting_to="상대방", waiting_what="수정안", waiting_since=date(2027, 1, 7),
                           storage_note="금고", memo="메모", signed_on=date(2027, 1, 4), payment_terms="선급금 30%", special_notes="- 하자보수\n- 보증", created_by_id=world["hana"].id), **kw})
    c.opportunities, c.projects, c.extra_parties = [o], [pj], [{"id": 1, "kind": "partner", "ref": pt.id, "name": pt.name, "role": "보증인"}]
    db.add(c)
    db.commit()
    return c


def test_writing_a_contract_asks_its_name_and_party(world):
    page = world["me"].get("/contracts/new").text
    form = _form(page)
    assert _shown(form) == ["name", "party", "new_customer"][:len(_shown(form))] and {"name", "party"} <= set(_shown(form))
    assert set(_known(form)) == {"status", "owner_user_id"} and not any(opened for opened, _ in _folds(form).values())
    assert list(_folds(form)) == ["terms", "notes", "kind", "waiting", "links", "memo"]
    assert 'class="primary">계약 기록 만들기</button>' in form and "빈 값은 계약 화면에서 이어서 채워요." in form


def test_a_contract_from_an_opportunity_says_what_is_filled(world, db):
    o = _opp(db, world, amount=35 * EOK // 10)
    form = _form(world["me"].get(f"/contracts/new?opportunity_id={o.id}").text)
    folds = _folds(form)
    assert _shown(form) == ["name"] and _known(form)["party"].endswith(world["customer"].name)
    assert folds["terms"][1] == "기간·금액·조건 채운 칸 1개: 금액 3억 5천만 원" and folds["links"][1] == "이어진 것 채운 칸 1개: 영업기회 1건"


def test_editing_a_contract_opens_the_terms_and_keeps_every_value(world, db):
    c = _full_contract(db, world)
    me, url = world["me"], f"/contracts/{c.id}"
    before, links = {k: getattr(c, k) for k in CONTRACT}, ([o.id for o in c.opportunities], [p.id for p in c.projects], [(p["kind"], p["ref"], p["role"]) for p in c.extra_parties])
    page = me.get(f"{url}/edit").text
    folds = _folds(_form(page))
    assert [k for k, (opened, _) in folds.items() if opened] == ["terms"] and folds["notes"][1] == "특이사항 채운 칸 1개: 2줄" and "추가 당사자 1곳" in folds["links"][1]
    assert me.post(url, data=_fields(page, url), follow_redirects=False).status_code == 303
    db.expire_all()
    assert {k: getattr(c, k) for k in CONTRACT} == before
    assert ([o.id for o in c.opportunities], [p.id for p in c.projects], [(p["kind"], p["ref"], p["role"]) for p in c.extra_parties]) == links


def test_values_the_editor_cannot_pick_are_not_wiped(world, db):
    """고를 것에 없는 값(사용 중지된 담당, 볼 수 없는 원 계약)은 다른 칸만 고쳐 저장해도 남고, 볼 수 없는 것은 이름도 나오지 않는다."""
    gone, other = User(username="gone", name="그만둔 이", password_hash="x", role="user", is_active=False), Team(name="다른 팀")
    db.add_all([gone, other])
    db.flush()
    base = Contract(name="남의 원 계약", customer_id=world["customer"].id, team_id=other.id, created_by_id=gone.id)
    db.add(base)
    db.flush()
    c = _full_contract(db, world, owner_user_id=gone.id, parent_id=base.id, team_id=world["hana"].team_id)
    me, url = world["me"], f"/contracts/{c.id}"
    page = me.get(f"{url}/edit").text
    assert _known(_form(page))["owner_user_id"] == "그만둔 이 (사용 중지)" and "남의 원 계약" not in page
    me.post(url, data={**_fields(page, url), "memo": "고침"})
    db.expire_all()
    assert (c.memo, c.owner_user_id, c.parent_id) == ("고침", gone.id, base.id)


def test_the_parent_contract_must_be_one_the_editor_can_pick(world, db):
    """원 계약은 목록에서 고를 수 있던 것만 받는다. 고를 수 없는 번호는 없는 번호와 같은 답이다."""
    other = Team(name="다른 팀")
    db.add(other)
    db.flush()
    mine = Contract(name="우리 원 계약", customer_id=world["customer"].id, team_id=world["hana"].team_id, created_by_id=world["hana"].id)
    base = Contract(name="남의 원 계약", customer_id=world["customer"].id, team_id=other.id)
    db.add_all([mine, base])
    db.commit()
    me, party = world["me"], f"customer:{world['customer'].id}"
    c = _full_contract(db, world, team_id=world["hana"].team_id)
    url = f"/contracts/{c.id}"
    new, edit = _fields(me.get("/contracts/new").text, "/contracts"), _fields(me.get(f"{url}/edit").text, url)
    for to, data in (("/contracts", {**new, "name": "변경 계약", "party": party}), (url, edit)):
        said = [re.findall(r'id="e-parent_id">([^<]+)<', r.text) for r in (me.post(to, data={**data, "parent_id": str(n)}) for n in (base.id, 99999)) if r.status_code == 400]
        assert len(said) == 2 and said[0] == said[1] != [], to
    assert "남의 원 계약" not in me.post(url, data={**edit, "parent_id": str(base.id)}).text
    db.expire_all()
    assert c.parent_id is None and db.query(Contract).filter_by(name="변경 계약").count() == 0
    assert me.post(url, data={**edit, "parent_id": str(mine.id)}, follow_redirects=False).status_code == 303
    db.expire_all()
    assert c.parent_id == mine.id


@pytest.mark.parametrize("name, typed, fold", [("signed_on", "언젠가", "terms"), ("notice_days", "많이", "terms"), ("waiting_since", "어제쯤", "waiting"), ("name", "", None)])
def test_an_error_in_a_contract_group_opens_it(world, name, typed, fold):
    me = world["me"]
    page = me.get(f"/contracts/new?customer_id={world['customer'].id}").text
    r = me.post("/contracts", data={**_fields(page, "/contracts"), "name": "공급", name: typed})
    assert r.status_code == 400 and f'id="e-{name}"' in r.text and [k for k, (opened, _) in _folds(_form(r.text)).items() if opened] == ([fold] if fold else [])


def test_uploading_a_contract_is_one_box(world):
    assert "AI가 켜지면 읽을 수 있어요. 지금은 직접 적어요." in world["me"].get("/contracts/upload").text  # AI가 꺼져 있으면 되는 일을 말한다


def test_uploading_a_contract_says_what_happens_next(world, worker_on):
    form = _form(world["me"].get("/contracts/upload").text)
    assert _shown(form) == ["file"] and "AI가 금액과 기간을 읽어 채워요. 확인하고 저장해요." in form and ">계약서 없이 직접 적기</a>" in form and ">그만두기</a>" in form


@pytest.mark.parametrize("kind, said", [("opportunity", "영업기회를 만들었어요."), ("customer", "고객을 만들었어요. 이어서 할 일은 아래에 있어요."),
                                        ("initiative", "과제를 만들었어요. 업무 보고에도 함께 실려요.")])
def test_making_something_says_what_was_made_and_what_is_next(kind, said):
    assert notices.lookup(f"created.{kind}") == notices.Notice("ok", said)
    assert notices.lookup("created.nothing") is None and notices.lookup("created").text == "만들었어요."


def test_the_page_after_making_shows_it_with_the_next_step(world):
    me = world["me"]
    r = me.post("/opportunities", data={**_fields(me.get("/opportunities/new").text, "/opportunities"), "name": "옥상 태양광", "customer_id": str(world["customer"].id)}, follow_redirects=True)
    assert "영업기회를 만들었어요." in r.text and 'id="next-step"' in r.text
