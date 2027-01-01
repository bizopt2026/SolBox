"""다음 할 일 띠와 사업 흐름 줄의 규칙 (app/next_step.py). 이름은 모두 지어낸 것이다."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import event

from app import next_step as ns, ontology
from app.models import AIJob, Contract, Customer, Opportunity, Project, Proposal, Solution, Team, User
from app.proposals import internal_deck_path
from tests.conftest import make_user

TODAY = date(2027, 1, 4)
DIRS = [{"title": "가 방향", "solutions": []}, {"title": "나 방향", "solutions": []}]
OUTLINE = {"slides": [{"title": "표지", "kind": "cover"}], "sections": ["개요"]}


@pytest.fixture
def world(db):
    """A팀 하나·두리, B팀 세찬. 고객 하나와 솔루션 하나."""
    a, b = Team(name="A팀"), Team(name="B팀")
    db.add_all([a, b])
    db.commit()
    hana, duri, sechan = (make_user(db, n) for n in ("hana", "duri", "sechan"))
    hana.team_id, duri.team_id, sechan.team_id = a.id, a.id, b.id
    c, s = Customer(name="가나시"), Solution(name="주차장 태양광", stage="tapping")
    db.add_all([c, s])
    db.commit()
    return {"hana": hana, "duri": duri, "sechan": sechan, "customer": c, "solution": s}


def _prop(db, w, by="hana", **kw):
    p = Proposal(**{"title": "가나시 제안", "customer_id": w["customer"].id, "created_by_id": w[by].id, **kw})
    db.add(p)
    db.commit()
    return p


def _opp(db, w, by="hana", **kw):
    o = Opportunity(**{"name": "가나시 태양광", "customer_id": w["customer"].id, "owner_user_id": w[by].id, "created_by_id": w[by].id, "next_step": "견적 보내기", **kw})
    db.add(o)
    db.commit()
    return o


def _deck(settings, p, internal=True):
    folder = settings.decks_dir / str(p.id)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "deck.pptx").write_bytes(b"x")
    if internal:
        internal_deck_path(folder / "deck.pptx").write_bytes(b"x")
    p.deck_name, p.deck_built_at, p.status = "deck.pptx", datetime(2027, 1, 2), "deck"


def _p(db, settings, w, p, who="hana", **kw):
    return ns.for_proposals(db, w[who], [p], settings.decks_dir, **kw)[p.id]


def _o(db, w, o, who="hana"):
    return ns.for_opportunities(db, w[who], [o], TODAY)[o.id]


# ---- 제안 ----

def test_proposal_rows_in_order(db, settings, world):
    p = _prop(db, world)
    u = f"/proposals/{p.id}"
    s = _p(db, settings, world, p)
    assert (s.code, s.primary.label, s.primary.post, s.primary.ai, s.secondary) == ("directions", "방향 만들기", f"{u}/directions", True, None)
    p.directions = DIRS
    s = _p(db, settings, world, p)
    assert (s.code, s.primary, s.link) == ("pick", None, f"{u}#directions")  # 상세에는 큰 버튼이 없고(카드마다 고른다), 목록의 짧은 말은 그 자리를 연다
    p.selected_index = 0
    s = _p(db, settings, world, p)
    assert (s.code, s.primary.post, s.primary.ai) == ("outline", f"{u}/outline", True)
    p.outline = {**OUTLINE, "slides": [{"title": "표지", "needs_check": ["금액 확인", "기간 확인"]}]}
    s = _p(db, settings, world, p)
    assert (s.code, s.primary.label, s.primary.href, s.secondary.label, s.secondary.post) == ("check", "확인하기", f"{u}/outline?open=0#slide-0", "PPT 만들기", f"{u}/deck")
    assert "2곳" in s.text and "2곳" in s.short
    p.outline = OUTLINE
    s = _p(db, settings, world, p)
    assert (s.code, s.primary.post, s.primary.ai, s.secondary.label) == ("deck", f"{u}/deck", False, "구성안 보기")
    _deck(settings, p)
    p.outline_updated_at = datetime(2027, 1, 3)
    assert _p(db, settings, world, p).code == "deck_stale"
    p.outline_updated_at = datetime(2027, 1, 1)
    p.outline = {**OUTLINE, "slides": [{"title": "표지"}, {"title": "효과", "needs_check": ["금액 확인"]}]}  # 만든 뒤에도 확인할 곳이 남았으면 내려받기보다 먼저
    s = _p(db, settings, world, p)
    assert (s.code, s.primary.href, s.secondary.label, s.secondary.href) == ("check_deck", f"{u}/outline?open=1#slide-1", "고객용 PPT 내려받기", f"{u}/deck") and "1곳" in s.text
    p.outline = OUTLINE
    s = _p(db, settings, world, p)
    assert (s.code, s.primary.href, s.secondary.href) == ("no_opportunity", f"{u}/deck", f"/opportunities/new?proposal_id={p.id}")
    o = _opp(db, world)
    p.opportunity_id = o.id
    db.commit()
    s = _p(db, settings, world, p)
    assert (s.code, s.secondary.label, s.secondary.href) == ("done", "영업기회 보기", f"/opportunities/{o.id}")


def test_proposal_busy_waiting_old_deck_group(db, settings, world):
    p = _prop(db, world, directions=DIRS)
    job = AIJob(kind="proposal_directions", input={}, status="pending", requester_id=world["hana"].id)
    db.add(job)
    db.flush()
    p.active_job_id = job.id
    db.commit()
    s = _p(db, settings, world, p)
    assert s.code == "ai_busy" and s.primary is None and s.secondary is None and s.link == f"/proposals/{p.id}"
    assert _p(db, settings, world, p, ai_off=True).code == "ai_waiting"  # 처리기가 꺼졌으면 만들고 있다고 하지 않는다
    job.status = "failed"
    db.commit()
    assert _p(db, settings, world, p).code == "pick"
    p.selected_index, p.outline = 0, OUTLINE
    _deck(settings, p, internal=False)
    assert _p(db, settings, world, p).code == "deck_old"  # 두 파일로 나누기 전의 파일은 내려받기로 보내지 않는다
    g = _prop(db, world, target_kind="group", group_name="여러 지자체", customer_id=None, directions=DIRS, selected_index=0, outline=OUTLINE)
    _deck(settings, g)
    s = _p(db, settings, world, g)
    assert s.code == "deliver" and "영업기회" not in s.text + s.secondary.label  # 여러 고객 제안은 한 영업기회에 잇지 않는다


def test_legacy_outline_asks_before_restyle(db, settings, world):
    p = _prop(db, world, directions=DIRS, selected_index=0, outline={"slides": [{"title": "옛 장"}]})
    assert _p(db, settings, world, p).primary.confirm == ns.RESTYLE_CONFIRM
    assert _p(db, settings, world, p, ai_off=True).primary.confirm == ""  # 처리기가 꺼졌으면 구성안을 다시 만들지 않으므로 묻지 않는다


def test_proposal_linked_to_hidden_opportunity_says_nothing(db, settings, world):
    o = _opp(db, world, by="sechan", name="비밀기회")
    p = _prop(db, world, directions=DIRS, selected_index=0, outline=OUTLINE, opportunity_id=o.id)
    _deck(settings, p)
    s = _p(db, settings, world, p)
    shown = s.text + s.short + s.primary.href + s.secondary.label + s.secondary.href
    assert s.code == "deliver" and "영업기회" not in shown and "opportunit" not in shown and "비밀" not in shown
    assert not any(x.key == "opportunity" and x.items for x in ns.flow(db, world["hana"], p))
    admin = make_user(db, "boss", role="admin")
    assert ns.for_proposals(db, admin, [p], settings.decks_dir)[p.id].code == "done"


# ---- 영업기회 ----

def test_opportunity_rows_in_order(db, world):
    o = _opp(db, world, next_step="", next_step_due=None)
    u = f"/opportunities/{o.id}"
    s = _o(db, world, o)
    assert (s.code, s.primary.href) == ("no_proposal", f"/proposals/new?customer_id={o.customer_id}&opportunity_id={o.id}")
    assert (s.secondary.form, s.secondary.href) == ("next", f"{u}?do=next#next-step")
    o.next_step, o.next_step_due = "견적 보내기", TODAY - timedelta(days=3)
    s = _o(db, world, o)
    assert (s.code, s.tone, s.primary.form, s.secondary.form) == ("overdue", "warn", "done", "due") and (s.text, s.when) == ("견적 보내기", "3일 지났어요")
    o.next_step_due = TODAY
    s = _o(db, world, o)
    assert (s.code, s.primary.form, s.text) == ("mine", "done", "견적 보내기") and s.when == "다음 할 일 · 오늘까지" and s.secondary.label == "제안 만들기"  # 적어 둔 할 일이 먼저, 다음 걸음은 그 뒤
    assert s.short == "제안 만들기" and s.link == s.secondary.href  # 목록의 짧은 말은 누르면 가는 곳과 같다
    o.next_step = ""
    p = _prop(db, world, opportunity_id=o.id)
    s = _o(db, world, o)
    assert (s.code, s.primary.href) == ("proposal_open", f"/proposals/{p.id}")
    p.status, o.stage = "deck", "proposing"
    db.commit()
    s = _o(db, world, o)
    assert (s.code, s.secondary.form, s.primary.post, s.primary.fields) == ("proposal_done", "next", f"{u}/stage", (("stage", "negotiating"),))
    o.stage = "discovery"  # 제안은 끝났는데 단계가 발굴: 제안 중을 건너뛰지 않는다
    s = _o(db, world, o)
    assert (s.code, s.primary.post, s.primary.fields, s.secondary.form) == ("to_proposing", f"{u}/stage", (("stage", "proposing"),), "next")
    o.stage = "negotiating"
    s = _o(db, world, o)
    assert (s.code, s.text, s.primary.href, s.secondary.form, s.when) == ("negotiating", "결과가 나왔나요?", f"{u}/close?to=won", "next", "협상 중")
    o.expected_close = TODAY + timedelta(days=25)
    assert _o(db, world, o).when == "협상 중 · 예상 수주일까지 25일"
    o.expected_close = TODAY - timedelta(days=3)  # 예상 수주일이 지났으면 두 결과를 나란히 묻는다
    s = _o(db, world, o)
    assert (s.tone, s.when, s.primary.href, s.secondary.href) == ("warn", "예상 수주일이 3일 지났어요", f"{u}/close?to=won", f"{u}/close?to=lost")
    o.expected_close = None
    o.next_step = "가격 맞추기"
    s = _o(db, world, o)
    assert (s.code, s.primary.form, s.secondary.href) == ("mine", "done", f"{u}/close?to=won")
    for stage in ("lost", "hold"):
        o.stage = stage
        s = _o(db, world, o)
        assert s.code == "closed" and s.primary is None and s.secondary is None


def test_won_tasks_shrink_as_they_are_done(db, world):
    o = _opp(db, world, stage="won")
    s = _o(db, world, o)
    assert s.code == "won_left" and s.when == "수주를 축하해요 · 수주 마무리 0/3" and s.parts == ("품의 결재일을 적어요", "적으면 실적에 들어가요.") and s.primary.form == "win"
    assert [t.done for t in ns.won_state(db, world["hana"], o)] == [False, False, False]
    o.won_approved_on = TODAY
    assert _o(db, world, o).primary.href == f"/contracts/upload?opportunity_id={o.id}"
    c = Contract(name="가나시 계약", customer_id=o.customer_id, created_by_id=world["hana"].id)
    c.opportunities = [o]
    db.add(c)
    db.commit()
    s = _o(db, world, o)
    assert "프로젝트를 만들어" in s.text and s.primary.href == f"/opportunities/{o.id}/convert"
    pr = Project(name="가나시 사업", customer_id=o.customer_id, created_by_id=world["hana"].id)
    db.add(pr)
    db.flush()
    o.project_id = pr.id
    db.commit()
    s = _o(db, world, o)
    assert (s.code, s.primary.href) == ("won_done", f"/projects/{pr.id}")
    assert [t.done for t in ns.won_state(db, world["hana"], o)] == [True, True, True]


def test_hidden_project_and_proposal_are_not_mentioned(db, world):
    o = _opp(db, world, stage="won", won_approved_on=TODAY)
    pr = Project(name="비밀사업", customer_id=o.customer_id, created_by_id=world["sechan"].id)
    c = Contract(name="비밀계약", customer_id=o.customer_id, created_by_id=world["sechan"].id)
    c.opportunities = [o]
    db.add_all([pr, c])
    db.flush()
    o.project_id = pr.id
    db.commit()
    tasks = ns.won_state(db, world["hana"], o)
    assert [t.code for t in tasks] == ["date", "contract"] and not tasks[1].records
    steps = ns.flow(db, world["hana"], o)
    assert not [i for s in steps if s.key in ("contract", "project") for i in s.items]
    o2 = _opp(db, world, next_step="")
    _prop(db, world, by="sechan", title="비밀제안", opportunity_id=o2.id)
    assert _o(db, world, o2).code == "no_proposal"  # 볼 수 없는 제안은 없는 것과 같다
    world["boss"] = make_user(db, "boss2", role="admin")
    assert _o(db, world, o2, who="boss").code == "proposal_open"  # 둘 다 볼 수 있는 사람에게는 그 제안이 보인다


# ---- 솔루션, 계약, 프로젝트 ----

def test_solution_uses_only_my_proposals(db, world):
    s = world["solution"]
    u = f"/proposals/new?solution_id={s.id}"
    assert ns.for_solutions(db, world["hana"], [s])[s.id].primary.href == u
    p = _prop(db, world)
    p.solutions = [s]
    db.commit()
    step = ns.for_solutions(db, world["hana"], [s])[s.id]
    assert (step.code, step.primary.href, step.secondary.href) == ("proposal_open", f"/proposals/{p.id}", u)
    assert ns.for_solutions(db, world["duri"], [s])[s.id].code == "propose"  # 남이 만들던 것을 이어 하라고 하지 않는다
    p.status = "deck"
    db.commit()
    step = ns.for_solutions(db, world["hana"], [s])[s.id]
    assert (step.code, step.primary.href) == ("no_opportunity", f"/opportunities/new?proposal_id={p.id}")
    p.opportunity_id = _opp(db, world).id
    db.commit()
    assert ns.for_solutions(db, world["hana"], [s])[s.id].code == "propose"


def test_a_held_solution_does_not_ask_for_a_new_proposal(db, world):
    """보류한 솔루션: 만들던 제안만 이어 하고, 없으면 멈춘 것이라고만 말한다 (파란 버튼 없음). 단계를 되돌리면 다시 제안을 권한다."""
    s = world["solution"]
    s.stage = "hold"
    db.commit()
    step = ns.for_solutions(db, world["hana"], [s])[s.id]
    assert (step.code, step.primary, step.secondary, step.when, step.short) == ("closed", None, None, "보류", "보류")
    assert step.parts == ("지금은 멈춘 솔루션이에요", "다시 쓰려면 아래에서 준비 단계를 골라요.")
    p = _prop(db, world)
    p.solutions = [s]
    db.commit()
    step = ns.for_solutions(db, world["hana"], [s])[s.id]
    assert (step.code, step.primary.href, step.secondary) == ("proposal_open", f"/proposals/{p.id}", None)
    p.status = "deck"
    db.commit()
    step = ns.for_solutions(db, world["hana"], [s])[s.id]
    assert (step.code, step.secondary) == ("no_opportunity", None)
    s.stage = "survey"
    p.opportunity_id = _opp(db, world).id
    db.commit()
    assert ns.for_solutions(db, world["hana"], [s])[s.id].code == "propose"


def test_contract_rows(db, world):
    c = Contract(name="가나시 계약", customer_id=world["customer"].id, created_by_id=world["hana"].id)
    db.add(c)
    db.commit()

    def step():
        return ns.for_contracts(db, world["hana"], [c], TODAY)[c.id]

    assert step().code == "blanks" and step().when == "빈 값 8개"  # 체결 전에는 계약일을 빈 값으로 세지 않는다
    c.kind, c.our_role, c.start_on, c.end_on, c.amount, c.payment_terms, c.auto_renew, c.owner_user_id = (
        "supply", "supplier", date(2027, 1, 1), date(2027, 12, 31), 1000, "준공 후 30일", False, world["hana"].id)
    assert step().code == "no_version"
    c.versions = [{"id": 1, "name": "첫 안", "reviews": []}]
    assert step().code == "review"
    c.status = "waiting"
    assert step().primary.href.endswith("#version-add")
    c.status = "signed"
    assert step().code == "blanks"
    c.signed_on = date(2027, 1, 2)
    assert step().code == "watch" and "12월 1일이에요" in step().text and step().primary is None
    c.end_on = date(2027, 1, 10)
    assert step().code == "watch_past"
    c.status, c.kind = "ended", ""
    assert step().code == "closed" and step().primary is None


# ---- 흐름, 질의 수, 화면 조각 ----

def test_flow_follows_stored_links_from_every_screen(db, world):
    s, o = world["solution"], _opp(db, world, stage="won", won_approved_on=TODAY)
    p = _prop(db, world, opportunity_id=o.id)
    p.solutions = [s]
    pr = Project(name="가나시 사업", customer_id=o.customer_id, created_by_id=world["hana"].id)
    c = Contract(name="가나시 계약", customer_id=o.customer_id, created_by_id=world["hana"].id)
    c.opportunities = [o]
    db.add_all([pr, c])
    db.flush()
    o.project_id = pr.id
    db.commit()
    for obj in (s, p, o, c, pr):
        steps = ns.flow(db, world["hana"], obj)
        assert [x.key for x in steps] == [k for k, _ in ns.FLOW] and sum(x.here for x in steps) == 1 and sum(x.near for x in steps) == 3
        assert all(len(x.items) == 1 for x in steps), (obj, steps)
        assert steps[3].note == "1월 4일 확정" or date.today().year != 2027
    outsider = ns.flow(db, world["sechan"], s)
    assert [len(x.items) for x in outsider] == [1, 0, 0, 0, 0, 0]  # 다른 팀 사람에게는 건수도 보이지 않는다


def test_bulk_query_count_does_not_grow(app, db, settings, world):
    for i in range(3):
        o = _opp(db, world, name=f"기회{i}")
        job = AIJob(kind="proposal_directions", input={}, status="done", requester_id=world["hana"].id)
        db.add(job)
        db.flush()
        _prop(db, world, opportunity_id=o.id, active_job_id=job.id)

    def count(n):
        seen = []
        with app.state.session_factory() as s2:
            rows = s2.query(Opportunity).limit(n).all()
            props = s2.query(Proposal).limit(n).all()
            user = s2.get(User, world["hana"].id)
            listen = lambda *a: seen.append(a[2])  # noqa: E731
            event.listen(app.state.engine, "before_cursor_execute", listen)
            try:
                ns.for_opportunities(s2, user, rows, TODAY)
                ns.for_proposals(s2, user, props, settings.decks_dir)
            finally:
                event.remove(app.state.engine, "before_cursor_execute", listen)
        return len(seen)

    assert count(1) == count(3)


def _html(app, name, **ctx):
    return app.state.templates.env.get_template(name).render(ai_gate=lambda: ctx.pop("aig", None), **ctx)


def test_strip_markup(app, db, settings, world):
    p = _prop(db, world)
    html = _html(app, "_next_step.html", ns=_p(db, settings, world, p))
    assert html.count("primary") == 1 and f'action="/proposals/{p.id}/directions"' in html and "disabled" not in html
    blocked = {"blocked": True, "text": "AI 꺼짐", "reason": "관리자가 껐어요"}
    assert "disabled" in _html(app, "_next_step.html", ns=_p(db, settings, world, p), aig=blocked)
    p.directions = DIRS
    assert "primary" not in _html(app, "_next_step.html", ns=_p(db, settings, world, p))
    assert "ns-acts" not in _html(app, "_next_step.html", ns=_p(db, settings, world, p).without_buttons())
    o = _opp(db, world, next_step="", next_step_due=None)
    step = _o(db, world, o)
    html = _html(app, "_next_step.html", ns=step)
    assert f'href="/opportunities/{o.id}?do=next#next-step"' in html  # 폼을 넘기지 않은 화면에서는 링크
    html = _html(app, "_next_step.html", ns=step, ns_forms={"next": "<form></form>"}, ns_open="next")
    assert '<details class="ns-form" id="ns-next" open>' in html and html.count("primary") == 1
    o.next_step, o.next_step_due = "<b>굵게</b>", TODAY - timedelta(days=1)
    assert "<b>굵게" not in _html(app, "_next_step.html", ns=_o(db, world, o))
    assert _html(app, "_next_step.html", ns=None).strip() == ""


def test_flow_markup(app, db, world):
    s = world["solution"]
    for i in range(2):
        p = _prop(db, world, title=f"제안{i}")
        p.solutions = [s]
    db.commit()
    html = _html(app, "_flow.html", flow_steps=ns.flow(db, world["hana"], s))
    row = html.split('<details class="fl-all">')[0]
    assert "제안 2건" in row and row.count('aria-current="step"') == 1 and "아직 없음" in row and row.count(" far") == 3
    assert "primary" not in html


def test_rule_covers_every_stage(db, world):
    """단계나 상태가 늘면 여기서 드러난다."""
    o = _opp(db, world)
    for stage in ontology.OPPORTUNITY_STAGES:
        o.stage = stage
        assert _o(db, world, o).text
    c = Contract(name="가나시 계약", customer_id=o.customer_id)
    db.add(c)
    db.commit()
    for status in ontology.CONTRACT_STATUSES:
        c.status = status
        assert ns.for_contracts(db, world["hana"], [c], TODAY)[c.id].text


# ---- 보기 범위: 거르지 않는 세션에서도 ----

def test_flow_names_stay_within_what_the_viewer_can_see(db, world):
    """제목이 빈 제안의 이름도, 물어본 기록 자체도 보는 사람의 범위 안이다 (시험 세션은 거르지 않는다)."""
    theirs = Project(name="나팀 비공개 사업", customer_id=world["customer"].id, created_by_id=world["sechan"].id)
    db.add(theirs)
    db.commit()
    o = _opp(db, world)
    p = _prop(db, world, title="", opportunity_id=o.id, project_id=theirs.id)
    p.solutions = [world["solution"]]
    db.commit()
    for obj in (o, world["solution"]):
        shown = {x.key: x for x in ns.flow(db, world["hana"], obj)}
        assert [i.name for i in shown["proposal"].items] == ["가나시 제안"]
        assert "비공개" not in repr(shown)
    assert ns.proposal_titles(db, world["hana"], [p]) == {p.id: "가나시 제안"}
    admin = make_user(db, "boss", role="admin")
    assert "비공개" in ns.proposal_titles(db, admin, [p])[p.id]


def test_records_out_of_range_are_left_out(db, settings, world):
    c, u = world["customer"], world["sechan"]
    o = _opp(db, world)
    p = _prop(db, world, opportunity_id=o.id)
    j = Project(name="가나시 사업", customer_id=c.id, created_by_id=world["hana"].id)
    k = Contract(name="기본 계약", customer_id=c.id, created_by_id=world["hana"].id)
    db.add_all([j, k])
    db.commit()
    assert ns.for_proposals(db, u, [p], settings.decks_dir) == {} == ns.for_opportunities(db, u, [o], TODAY)
    assert ns.for_projects(db, u, [j]) == {} == ns.for_contracts(db, u, [k], TODAY)
    assert all(ns.flow(db, u, x) == [] for x in (o, p, j, k)) and ns.proposal_titles(db, u, [p]) == {}
    o.stage = "won"
    assert ns.won_state(db, u, o) == []
    assert ns.for_projects(db, world["duri"], [j])[j.id].code == "log"


def test_viewer_is_required(db, settings, world):
    o = _opp(db, world)
    for call in (lambda: ns.for_opportunities(db, None, [o], TODAY), lambda: ns.for_solutions(db, None, [world["solution"]]), lambda: ns.for_contracts(db, None, [], TODAY),
                 lambda: ns.for_projects(db, None, []), lambda: ns.for_proposals(db, None, [], settings.decks_dir), lambda: ns.flow(db, None, o), lambda: ns.won_state(db, None, o)):
        with pytest.raises(ValueError):
            call()
