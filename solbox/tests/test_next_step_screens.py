"""직관성 개선 PR 1 (2027-01-01): 솔루션·제안·영업기회 상세의 띠와 흐름 줄, 제안에서 영업기회 만들기, 수주 마무리. 이름은 모두 지어낸 것이다."""
import re
from datetime import date, datetime, timedelta
from html import unescape
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import goals
from app.guards import rev_of
from app.models import Contract, Customer, LinkChange, Opportunity, Project, Proposal, Solution, Team, User
from app.proposals import internal_deck_path
from tests.conftest import _PageForm, make_user, nloc, outlined_proposal

DIRS = [{"title": "가 방향", "summary": "", "effects": [], "needs_check": [], "rationale": [], "solutions": []}]


def _login(app, name):
    c = TestClient(app)
    assert c.post("/login", data={"username": name, "password": "pw1234"}, follow_redirects=False).status_code == 303
    return c


@pytest.fixture
def world(app, db):
    """A팀 하나(로그인), B팀 세찬(로그인). 고객 하나와 솔루션 하나."""
    a, b = Team(name="A팀"), Team(name="B팀")
    db.add_all([a, b])
    db.commit()
    hana, sechan = make_user(db, "hana"), make_user(db, "sechan")
    hana.team_id, sechan.team_id = a.id, b.id
    c, s = Customer(name="가나시"), Solution(name="주차장 태양광", stage="tapping")
    db.add_all([c, s])
    db.commit()
    return {"hana": hana, "sechan": sechan, "customer": c, "solution": s, "me": _login(app, "hana"), "other": _login(app, "sechan")}


def _finished(db, settings, w, by="hana", **kw):
    """PPT 까지 끝난 특정 고객 제안."""
    p = Proposal(**{"title": "가나시 주차장 태양광 제안", "customer_id": w["customer"].id, "created_by_id": w[by].id, "business_types": "invest", "directions": DIRS,
                    "selected_index": 0, "outline": {"title": "t", "slides": [{"kind": "cover", "title": "표지"}]}, "status": "deck", **kw})
    if kw.get("target_kind") != "group":
        p.solutions = [w["solution"]]
    db.add(p)
    db.commit()
    folder = settings.decks_dir / str(p.id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "deck.pptx").write_bytes(b"x")
    internal_deck_path(folder / "deck.pptx").write_bytes(b"x")
    p.deck_name, p.deck_built_at, p.outline_updated_at = "deck.pptx", datetime(2027, 1, 2), datetime(2027, 1, 1)
    db.commit()
    return p


def _opp(db, w, by="hana", **kw):
    o = Opportunity(**{"name": "가나시 태양광", "customer_id": w["customer"].id, "owner_user_id": w[by].id, "created_by_id": w[by].id, "next_step": "견적 보내기", **kw})
    db.add(o)
    db.commit()
    return o


def _fields(html, action):
    form = _PageForm(action)
    form.feed(html)
    assert form.fields, action
    return form.fields


def _strip(html):
    m = re.search(r'<section class="nextstep.*?</section>', html, re.S)
    return m.group(0) if m else ""


def _text(html):
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", html)).split())


class _Blue(HTMLParser):
    """화면을 열었을 때 바로 보이는 파란 버튼 (접힌 <details> 안은 빼고, 그 제목은 넣는다)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.closed, self.summary, self.found, self.stack = 0, 0, [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "details":
            self.stack.append("open" not in a)
            self.closed += self.stack[-1]
        elif tag == "summary":
            self.summary += 1
        if "primary" in (a.get("class") or "").split() and "hidden" not in a:
            inner = self.closed - (1 if self.summary and self.stack and self.stack[-1] else 0)
            opened = tag == "summary" and self.stack and not self.stack[-1]  # 편 폼의 제목은 숨긴다 (.ns-form[open] > summary)
            if inner == 0 and not opened:
                self.found.append((tag, a.get("href") or a.get("id") or ""))

    def handle_endtag(self, tag):
        if tag == "details":
            self.closed -= self.stack.pop()
        elif tag == "summary":
            self.summary -= 1


def _blue(html):
    p = _Blue()
    p.feed(re.search(r"<main.*?</main>", html, re.S).group(0))
    return p.found


# ---- 제안에서 영업기회 만들기 ----

def test_new_opportunity_is_filled_from_the_proposal_and_linked(db, settings, world):
    p = _finished(db, settings, world)
    before = rev_of(p)
    me = world["me"]
    html = me.get(f"/opportunities/new?proposal_id={p.id}").text
    f = _fields(html, "/opportunities")
    assert f["name"] == ["가나시 주차장 태양광"] and f["customer_id"] == [str(world["customer"].id)] and f["proposal_id"] == [str(p.id)]
    assert f["solution_ids"] == [str(world["solution"].id)] and f["business_types"] == ["invest"]
    assert "2단계 중" not in html and f'href="/proposals/{p.id}"' in html
    r = me.post("/opportunities", data=f, follow_redirects=False)
    o = db.scalars(select(Opportunity)).one()
    db.refresh(p)
    assert r.status_code == 303 and nloc(r) == f"/opportunities/{o.id}?notice=opp_from_proposal"
    assert p.opportunity_id == o.id and o.stage == "proposing" and [s.id for s in o.solutions] == [world["solution"].id] and o.business_type_codes == ["invest"]
    assert rev_of(p) != before  # 열어 둔 "대상 수정" 화면이 이 연결을 모르고 비우지 못한다
    assert [(x.relation, x.action) for x in db.scalars(select(LinkChange)) if x.relation == "R29"] == [("R29", "added")]
    page = me.get(f"/proposals/{p.id}").text
    assert f'href="/opportunities/{o.id}"' in _strip(page) and "영업기회 보기" in _strip(page) and "영업기회 만들기" not in _strip(page)


def test_only_one_opportunity_even_when_pressed_twice(db, settings, world):
    p = _finished(db, settings, world)
    me, url = world["me"], f"/opportunities/new?proposal_id={p.id}"
    first, second = (_fields(me.get(url).text, "/opportunities") for _ in range(2))  # 두 화면
    a = me.post("/opportunities", data=first, follow_redirects=False)
    again = me.post("/opportunities", data=first, follow_redirects=False)  # 같은 화면에서 두 번
    late = me.post("/opportunities", data=second, follow_redirects=False)
    o = db.scalars(select(Opportunity)).one()
    assert nloc(again) == nloc(a) and nloc(late) == f"/opportunities/{o.id}?notice=opp_from_linked"
    assert nloc(me.get(url, follow_redirects=False)) == f"/opportunities/{o.id}?notice=opp_from_linked"


def test_link_made_in_between_is_not_overwritten(app, db, settings, world, monkeypatch):
    from app.routers import opportunities as router

    p, theirs = _finished(db, settings, world), _opp(db, world, name="먼저 이은 건")
    f = _fields(world["me"].get(f"/opportunities/new?proposal_id={p.id}").text, "/opportunities")

    def meanwhile(*a, **kw):
        with app.state.session_factory() as s:
            s.get(Proposal, p.id).opportunity_id = theirs.id
            s.commit()

    monkeypatch.setattr(router, "duplicate_warning", meanwhile)
    r = world["me"].post("/opportunities", data=f, follow_redirects=False)
    db.refresh(p)
    assert p.opportunity_id == theirs.id and db.query(Opportunity).count() == 1 and nloc(r) == f"/opportunities/{theirs.id}?notice=opp_from_linked"


def test_proposal_out_of_range_reads_like_a_missing_one(db, settings, world):
    p = _finished(db, settings, world, title="비공개 태양광 제안")
    other = world["other"]
    pages = [re.sub(r'name="_tok" value="[^"]+"', "", other.get(f"/opportunities/new?proposal_id={n}").text).replace(f"proposal_id={n}", "") for n in (p.id, 9999)]
    assert pages[0] == pages[1] and "비공개" not in pages[0]
    data = {"name": "내 건", "customer_id": str(world["customer"].id)}
    texts = []
    for n in (p.id, 9999):
        r = other.post("/opportunities", data={**data, "proposal_id": str(n)}, follow_redirects=False)
        assert r.status_code == 400 and "비공개" not in r.text and 'name="proposal_id"' not in r.text
        texts.append(_text(re.search(r"<main.*?</main>", r.text, re.S).group(0)))
    db.refresh(p)
    assert texts[0] == texts[1] and p.opportunity_id is None and db.query(Opportunity).count() == 0


def test_existing_link_out_of_range_is_kept_and_not_mentioned(db, settings, world):
    theirs = _opp(db, world, by="sechan", name="비공개 건")
    p = _finished(db, settings, world, opportunity_id=theirs.id)
    me = world["me"]
    for r in (me.get(f"/opportunities/new?proposal_id={p.id}", follow_redirects=False),
              me.post("/opportunities", data={"name": "내 건", "customer_id": str(world["customer"].id), "proposal_id": str(p.id)}, follow_redirects=False)):
        assert nloc(r) == f"/proposals/{p.id}?notice=opp_from_blocked"
        page = me.get(r.headers["location"]).text
        assert "비공개" not in page and "이어져" not in _text(re.search(r'class="flash.*?</', page, re.S).group(0)) and f"/opportunities/{theirs.id}" not in page
    db.refresh(p)
    assert p.opportunity_id == theirs.id and db.query(Opportunity).count() == 1


def test_group_proposal_does_not_become_an_opportunity(db, settings, world):
    p = _finished(db, settings, world, target_kind="group", group_name="전국 지자체", customer_id=None)
    me = world["me"]
    assert nloc(me.get(f"/opportunities/new?proposal_id={p.id}", follow_redirects=False)) == f"/proposals/{p.id}?notice=opp_from_group"
    r = me.post("/opportunities", data={"name": "x", "customer_id": str(world["customer"].id), "proposal_id": str(p.id)}, follow_redirects=False)
    assert nloc(r) == f"/proposals/{p.id}?notice=opp_from_group" and db.query(Opportunity).count() == 0
    assert "영업기회 만들기" not in _strip(me.get(f"/proposals/{p.id}").text)


def test_form_keeps_the_proposal_through_errors(db, settings, world):
    p, c2 = _finished(db, settings, world), Customer(name="다라시")
    db.add(c2)
    _opp(db, world, name="가나시 주차장 태양광")
    me = world["me"]
    f = _fields(me.get(f"/opportunities/new?proposal_id={p.id}").text, "/opportunities")
    r = me.post("/opportunities", data={**f, "customer_id": str(c2.id)})
    assert r.status_code == 400 and "제안의 고객과 같아야" in r.text and _fields(r.text, "/opportunities")["proposal_id"] == [str(p.id)]
    r = me.post("/opportunities", data={**f, "name": ""})
    assert r.status_code == 400 and _fields(r.text, "/opportunities")["proposal_id"] == [str(p.id)]
    r = me.post("/opportunities", data=f)  # 같은 이름이 이미 있다
    f2 = _fields(r.text, "/opportunities")
    assert f2["proposal_id"] == [str(p.id)] and db.query(Opportunity).count() == 1
    assert me.post("/opportunities", data={**f2, "confirm_dup": "1"}, follow_redirects=False).status_code == 303
    db.refresh(p)
    assert p.opportunity.name == "가나시 주차장 태양광"


def test_untitled_proposal_is_named_within_the_viewers_range(db, settings, world):
    """보기 범위 맞춤: 제목이 빈 제안의 이름은 폼을 열 때도, 저장이 막혀 다시 그릴 때도 보는 사람의 범위 안이다."""
    theirs = Project(name="비공개 사업", customer_id=world["customer"].id, created_by_id=world["sechan"].id)
    db.add(theirs)
    db.commit()
    p = _finished(db, settings, world, title="", project_id=theirs.id)
    me = world["me"]
    f = _fields(me.get(f"/opportunities/new?proposal_id={p.id}").text, "/opportunities")
    r = me.post("/opportunities", data={**f, "name": ""})
    assert f["name"] == ["가나시"] and r.status_code == 400 and "비공개" not in r.text and "가나시 제안" in r.text
    assert "비공개" not in me.get(f"/proposals/{p.id}").text
    r = me.post("/opportunities", data=f, follow_redirects=False)
    db.refresh(p)
    assert r.status_code == 303 and p.opportunity.name == "가나시"


def test_research_material_of_the_proposal_is_not_picked_as_a_solution(db, settings, world):
    p, r = _finished(db, settings, world), Solution(name="조사 자료", candidate_since=datetime(2026, 12, 31))
    db.add(r)
    p.solutions = [world["solution"], r]
    db.commit()
    f = _fields(world["me"].get(f"/opportunities/new?proposal_id={p.id}").text, "/opportunities")
    assert f["solution_ids"] == [str(world["solution"].id)]


# ---- 띠 안의 작은 폼 ----

def test_next_step_is_written_in_the_strip(db, world):
    o = _opp(db, world, next_step="")
    me, url = world["me"], f"/opportunities/{o.id}"
    html = me.get(url).text
    assert "할 일 적기" in _strip(html) and 'id="ns-next" open' not in html
    html = me.get(f"{url}?do=next").text
    assert 'id="ns-next" open' in html and len(_blue(html)) == 1
    f = _fields(html, f"{url}/next-step")
    r = me.post(f"{url}/next-step", data={**f, "next_step": "", "next_step_due": "2027-03-02"})
    assert r.status_code == 400 and "다음에 할 일을 적어" in r.text and 'value="2027-03-02"' in r.text and 'id="ns-next" open' in r.text
    r = me.post(f"{url}/next-step", data={**f, "next_step": " 현장  방문 ", "next_step_due": "2099-03-02"}, follow_redirects=False)
    db.refresh(o)
    assert re.sub(r"saved=\d+&", "", nloc(r)) == f"{url}?notice=opp_next_saved" and (o.next_step, o.next_step_due) == ("현장 방문", date(2099, 3, 2)) and o.amount is None
    r = me.post(f"{url}/next-step", data={**f, "next_step": "늦은 저장"})  # 그 사이 바뀌었다
    db.refresh(o)
    assert r.status_code == 409 and "늦은 저장" in r.text and o.next_step == "현장 방문"
    html = me.get(f"{url}?do=due").text  # 날짜 바꾸기: 할 일은 그대로
    assert 'id="ns-due" open' in html and len(_blue(html)) == 1
    due = re.search(r'<details class="ns-form" id="ns-due".*?</details>', html, re.S).group(0)
    f = _fields(due, f"{url}/next-step")
    assert f["next_step"] == ["현장 방문"] and f["which"] == ["due"]
    assert f["next_step_due"] == ["2099-03-02"]  # 화면의 칸에 이름과 지금 날짜가 있다
    assert me.post(f"{url}/next-step", data=f, follow_redirects=False).status_code == 303
    db.refresh(o)
    assert o.next_step_due == date(2099, 3, 2)  # 그대로 보내면 그대로다
    f = _fields(re.search(r'<details class="ns-form" id="ns-due".*?</details>', me.get(f"{url}?do=due").text, re.S).group(0), f"{url}/next-step")
    for blank in ({**f, "next_step_due": ""}, {k: v for k, v in f.items() if k != "next_step_due"}):  # 날짜가 비면 지우지 않고 다시 묻는다
        r = me.post(f"{url}/next-step", data=blank)
        db.refresh(o)
        assert r.status_code == 400 and "새 날짜를 적어 주세요" in r.text and 'id="ns-due" open' in r.text and o.next_step_due == date(2099, 3, 2)
    me.post(f"{url}/next-step", data={**f, "next_step_due": "2099-04-01"})
    db.refresh(o)
    assert (o.next_step, o.next_step_due) == ("현장 방문", date(2099, 4, 1))
    html = me.get(f"{url}?do=done").text  # 끝냈어요: 두 칸이 비어 펴지고, 비운 채 저장하면 날짜도 함께 비운다
    done = re.search(r'<details class="ns-form" id="ns-done" open.*?</details>', html, re.S).group(0)
    f = _fields(done, f"{url}/next-step")
    assert "방금 끝낸 일: 현장 방문" in done and (f["next_step"], f["next_step_due"], f["which"]) == ([""], [""], ["done"])
    r = me.post(f"{url}/next-step", data={**f, "next_step_due": "2099-05-01"}, follow_redirects=False)
    db.refresh(o)
    assert re.sub(r"saved=\d+&", "", nloc(r)) == f"{url}?notice=opp_next_done" and (o.next_step, o.next_step_due) == ("", None)
    assert world["other"].post(f"{url}/next-step", data={"next_step": "남의 것"}).status_code == 404


def test_win_date_in_the_strip_moves_the_goal(db, world, monkeypatch):
    monkeypatch.setattr("app.routers.home.today", lambda: date(2027, 6, 1))  # 알림은 올해 실적인지 말한다: 실제 날짜가 흘러도 같은 결과
    o = _opp(db, world, stage="won", won_approval_ref="품의 7", joint_win=True, joint_with="협력사", amount=100_000_000)
    me, url = world["me"], f"/opportunities/{o.id}"
    won = lambda: next(m for m in goals.progress(db, 2027, date(2027, 6, 1))["metrics"] if m.code == "won")  # noqa: E731
    assert won().done == 0
    f = _fields(me.get(f"{url}?do=win").text, f"{url}/win-date")
    assert me.post(f"{url}/win-date", data={**f, "won_approved_on": ""}).status_code == 400
    r = me.post(f"{url}/win-date", data={**f, "won_approved_on": "2027-02-10", "won_amount": "3.5억"}, follow_redirects=False)
    db.refresh(o)
    assert re.sub(r"saved=\d+&", "", nloc(r)) == f"{url}?notice=opp_win_saved" and (o.won_approved_on, o.won_amount) == (date(2027, 2, 10), 350_000_000)
    assert (o.won_approval_ref, o.joint_win, o.joint_with) == ("품의 7", True, "협력사")
    db.expire_all()
    assert won().done == 350_000_000
    assert world["other"].post(f"{url}/win-date", data={"won_approved_on": "2027-02-11"}).status_code == 404
    open_ = _opp(db, world, name="진행 중")
    assert me.post(f"/opportunities/{open_.id}/win-date", data={"won_approved_on": "2027-02-11"}).status_code == 400
    db.refresh(open_)
    assert open_.won_approved_on is None


# ---- 수주 마무리 카드, 작은 글 ----

def test_win_card_collects_the_three_leftovers(db, world):
    o = _opp(db, world, stage="won")
    me, url = world["me"], f"/opportunities/{o.id}"
    card = lambda: re.search(r'<section class="card win-card".*?</section>', me.get(url).text, re.S).group(0)  # noqa: E731
    html = card()
    assert html.count('class="todo"') == 3 and "primary" not in html and "이어서 할 것" in html and "끝남" not in html
    assert re.findall(r'<b><a href="([^"]+)"', html) == [f"{url}?do=win#next-step", f"/contracts/upload?opportunity_id={o.id}", f"{url}/convert"]
    o.won_approved_on = date(2027, 2, 10)
    j, c = Project(name="가나시 사업", customer_id=o.customer_id, created_by_id=world["hana"].id), Contract(name="가나시 계약", customer_id=o.customer_id, created_by_id=world["hana"].id)
    c.opportunities = [o]
    db.add_all([j, c])
    db.flush()
    o.project_id = j.id
    db.commit()
    html = card()
    assert html.count('class="done"') == 3 and "모두 끝났어요" in html and "가나시 계약" in html and "0원으로" in html
    assert _blue(me.get(url).text) == [] and f'href="/projects/{j.id}"' in html  # 끝난 건에는 띠가 없고, 프로젝트는 카드의 링크로 간다
    assert "win-card" not in me.get(f"/opportunities/{_opp(db, world, name='진행').id}").text


def test_records_out_of_range_never_show_even_when_a_post_redraws_the_page(db, world):
    """저장이 막혀 같은 화면을 다시 그릴 때도 띠·흐름 줄·마무리 카드에 볼 수 없는 기록의 이름이 없다."""
    o = _opp(db, world, stage="won")
    j, c = (M(name="비공개", customer_id=o.customer_id, created_by_id=world["sechan"].id) for M in (Project, Contract))
    c.opportunities = [o]
    db.add_all([j, c])
    db.flush()
    o.project_id = j.id
    db.add(Proposal(title="비공개", customer_id=o.customer_id, created_by_id=world["sechan"].id, opportunity_id=o.id))
    db.commit()
    url = f"/opportunities/{o.id}"
    for r in (world["me"].get(url), world["me"].post(f"{url}/win-date", data={"won_approved_on": "틀림"})):
        parts = [_strip(r.text), *(re.search(p, r.text, re.S).group(0) for p in (r'<nav class="bizflow".*?</nav>', r'<section class="card win-card".*?</section>'))]
        assert not any("비공개" in x or "프로젝트 만들기" in x or f"/projects/{j.id}" in x for x in parts)


def test_only_reasons_missing_from_the_sentence_are_added_small(db, world):
    today = date.today()
    o = _opp(db, world, next_step="견적", next_step_due=today - timedelta(days=3), expected_close=today - timedelta(days=9))
    html = world["me"].get(f"/opportunities/{o.id}").text
    strip = _strip(html)
    assert "3일 지났어요" in strip and "결정될 날 지남" in strip and "다음 할 일 3일 지남" not in html and "stale-alert" not in html


def test_feasibility_line_opens_the_date_field(db, settings, world):
    p = _finished(db, settings, world)
    me = world["me"]
    html = me.get(f"/proposals/{p.id}").text
    assert "사업성 검토를 마쳤나요?" in html
    assert re.search(r'<details class="edit-target" open>', me.get(f"/proposals/{p.id}?do=date").text)
    p.request_memo, memo = "줄이\n둘인 메모", "줄이\n둘인 메모"
    db.commit()
    box = re.search(r'<details class="flow-hint".*?</details>', me.get(f"/proposals/{p.id}").text, re.S).group(0)
    sent = {n: unescape(v) for n, v in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', box)}
    assert me.post(f"/proposals/{p.id}/target", data={**sent, "feasibility_done_on": "2027-01-02"}).status_code == 200
    db.refresh(p)
    assert p.feasibility_done_on == date(2027, 1, 2) and p.request_memo.replace("\r\n", "\n") == memo  # 날짜만 바뀌고 다른 칸은 그대로
    assert "사업성 검토를 마쳤나요?" not in me.get(f"/proposals/{p.id}").text


# ---- 파란 버튼 하나 ----

def test_one_blue_button_on_every_detail_state(db, settings, world):
    me, w, today = world["me"], world, date.today()
    s = w["solution"]
    seen = {}

    def check(label, url, n=1, strip=False):
        html = me.get(url).text
        found = _blue(html)
        assert len(found) == n, (label, found)
        order = [html.index('class="page-header detail"'), html.index('class="nextstep') if n or strip else html.index('class="stage-path"'), html.index('class="bizflow"' if "/proposals/" in url else 'class="card linked"')]
        assert order == sorted(order) and bool(_strip(html)) == bool(n or strip), label  # 할 일이 없는 건(실패·보류)에는 띠가 없다 (새 모양 2027-01-01)
        seen[label] = _text(_strip(html))

    check("솔루션", f"/solutions/{s.id}")
    p = _finished(db, settings, w)
    check("솔루션 제안 있음", f"/solutions/{s.id}")
    check("제안 완성", f"/proposals/{p.id}")
    p.deck_name = ""
    db.commit()
    check("PPT 없음", f"/proposals/{p.id}")
    p.outline = {"title": "t", "slides": [{"kind": "cover", "title": "표지", "needs_check": ["금액"]}]}
    db.commit()
    check("확인할 항목", f"/proposals/{p.id}")
    p.outline, p.status = None, "refining"
    db.commit()
    check("방향 고름", f"/proposals/{p.id}")
    p.selected_index, p.status = None, "directions"
    db.commit()
    check("방향 고르기", f"/proposals/{p.id}", 0, strip=True)  # 띠는 말만 하고, 고르는 버튼은 방향 카드마다 있다
    p.directions, p.status = [], "new"
    db.commit()
    check("방향 없음", f"/proposals/{p.id}")
    o = _opp(db, w)
    for label, kw, n in (("제안 없음", {}, 1), ("할 일 없음", {"next_step": ""}, 1), ("날짜 지남", {"next_step": "x", "next_step_due": today - timedelta(days=2)}, 1),
                         ("협상", {"stage": "negotiating", "next_step_due": None}, 1), ("보류", {"stage": "hold"}, 0), ("실패", {"stage": "lost"}, 0), ("수주", {"stage": "won"}, 1)):
        for k, v in kw.items():
            setattr(o, k, v)
        db.commit()
        check(label, f"/opportunities/{o.id}", n)
    assert seen.pop("보류") == seen["실패"] == "" and len(set(seen.values())) == len(seen)  # 실패·보류만 같은 문장이다


def test_chat_end_swaps_the_whole_strip(app, db, settings, worker_on):
    make_user(db, "kim")
    p = outlined_proposal(db, settings)
    html = _login(app, "kim").get(f"/proposals/{p.id}/chat/live").text
    m = re.search(r'<section class="nextstep[^>]*>', html).group(0)
    assert 'id="primary-action"' in m and 'hx-swap-oob="true"' in m and "구성안을 다시 만들어요<" in html and "확인하기" in html  # 예전 양식: 다시 만들기를 먼저


# ---- 스크립트 없이 처음부터 끝까지 ----

def _press(client, html, label):
    """띠의 버튼 하나를 누른다: 링크는 열고, 폼은 숨은 칸 그대로 보낸다. 띠에 그 버튼이 없으면 실패."""
    strip = _strip(html)
    for m in re.finditer(r'<a class="button[^"]*" href="([^"]+)"[^>]*>([^<]+)</a>', strip):
        if m.group(2) == label:
            return client.get(unescape(m.group(1)))
    for m in re.finditer(r'<form method="post" action="([^"]+)"[^>]*>(.*?)</form>', strip, re.S):
        if f">{label}</button>" in m.group(2):
            return client.post(m.group(1), data=dict(re.findall(r'type="hidden" name="([^"]+)" value="([^"]*)"', m.group(2))))
    raise AssertionError((label, _text(strip)))


def test_whole_way_with_strip_buttons_only(db, settings, world):
    """솔루션에서 시작해 메뉴도 스크립트도 없이 프로젝트까지. AI 답만 시험이 대신 넣는다."""
    me, w = world["me"], world
    r = _press(me, me.get(f"/solutions/{w['solution'].id}").text, "제안 만들기")
    r = me.post("/proposals", data={**_fields(r.text, "/proposals"), "customer_id": str(w["customer"].id)})
    p = db.scalars(select(Proposal)).one()
    assert "AI가 제안 방향" in _strip(r.text) or "AI" in _strip(r.text)
    p.active_job_id = None
    p.directions = [{**DIRS[0], "solutions": [{"solution_id": w["solution"].id, "name": w["solution"].name, "role": ""}]}, {**DIRS[0], "title": "나 방향"}]
    p.status = "directions"
    db.commit()
    html = me.get(f"/proposals/{p.id}").text
    assert "마음에 드는 방향 하나를 골라요" in _strip(html) and html.count("이 방향 고르기") == 2
    choose = re.search(r'<form[^>]*action="(/proposals/\d+/select[^"]*)"[^>]*>(.*?)</form>', html, re.S)
    r = me.post(choose.group(1), data=dict(re.findall(r'name="([^"]+)" value="([^"]*)"', choose.group(2))))
    assert "구성안 만들기" in _strip(r.text)
    db.expire_all()
    p.outline, p.status, p.outline_updated_at = {"title": "가나시 주차장 태양광 제안", "slides": [{"kind": "cover", "title": "표지"}, {"kind": "content", "title": "내용", "bullets": ["가"]}]}, "outlined", datetime.now()
    p.title = "가나시 주차장 태양광 제안"
    db.commit()
    r = _press(me, me.get(f"/proposals/{p.id}").text, "PPT 만들기")
    assert "고객에게 전할 PPT가 나왔어요<" in _strip(r.text)
    assert _press(me, r.text, "고객용 PPT 내려받기").status_code == 200
    r = _press(me, r.text, "영업기회 만들기")
    r = me.post("/opportunities", data=_fields(r.text, "/opportunities"))
    o = db.scalars(select(Opportunity)).one()
    url = f"/opportunities/{o.id}"
    r = me.post(f"{url}/next-step", data={**_fields(r.text, f"{url}/next-step"), "next_step": "제안서 전하기"})
    assert '<p class="ns-text">제안서 전하기</p>' in _strip(r.text)
    r = _press(me, r.text, "협상으로 바꾸기")
    r = _press(me, r.text, "수주로 바꾸기")
    f = {k: v for k, v in _fields(r.text, f"{url}/close").items() if k != "make_project"}
    r = me.post(f"{url}/close", data={**f, "reason": "other"})
    assert "수주를 축하해요" in _strip(r.text) and "이어서 할 것" in r.text
    r = me.post(f"{url}/win-date", data={**_fields(r.text, f"{url}/win-date"), "won_approved_on": "2027-02-10", "won_amount": "3억"})
    assert _press(me, r.text, "계약서 올리기").status_code == 200
    db.refresh(o)
    c = Contract(name="가나시 계약", customer_id=o.customer_id, created_by_id=w["hana"].id)
    c.opportunities = [o]
    db.add(c)
    db.commit()
    r = _press(me, me.get(url).text, "프로젝트 만들기")
    r = me.post(f"{url}/convert", data=_fields(r.text, f"{url}/convert"))
    j = db.scalars(select(Project)).one()
    assert r.url.path == f"/projects/{j.id}"
    html = me.get(url).text
    assert _strip(html) == "" and "모두 끝났어요" in html
    flow = re.search(r'<nav class="bizflow".*?</nav>', html, re.S).group(0)
    assert me.get(unescape(re.search(r'href="(/projects/[^"]+)"', flow).group(1))).status_code == 200
    flow = _text(flow)
    assert "아직 없음" not in flow and "주차장 태양광" in flow and "가나시 계약" in flow


def test_held_solution_page_has_no_new_proposal_button(world, db):
    """보류한 솔루션 화면: 새 제안을 권하는 띠가 없고 멈췄다는 말은 한 번만, 준비 단계를 고르는 자리는 그대로다. 만들던 제안이 있으면 그 띠는 나온다."""
    s = world["solution"]
    url = f"/solutions/{s.id}"
    assert f'href="/proposals/new?solution_id={s.id}"' in _strip(world["me"].get(url).text)
    s.stage = "hold"
    db.commit()
    html = world["me"].get(url).text
    assert _strip(html) == "" and html.count("잠시 멈췄어요") == 1 and "멈춘 솔루션" not in html
    assert f'action="{url}/stage"' in html
    p = Proposal(title="가나시 제안", customer_id=world["customer"].id, created_by_id=world["hana"].id, solutions=[s])
    db.add(p)
    db.commit()
    strip = _strip(world["me"].get(url).text)
    assert f'href="/proposals/{p.id}"' in strip and "/proposals/new" not in strip
