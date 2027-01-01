"""다시 그린 화면의 보기 범위 맞춤 (2027-01-01): POST 가 그리는 화면도 GET 과 같은 보기 범위로 그린다 (app/redraw.py).

두 가지로 지킨다. ① 코드에서 화면을 그리는 함수를 모두 찾아 `@redraws` 가 있는지 본다. ② 두 팀의 기록을 이어 둔 자료에서 화면마다
저장 폼을 모두 눌러 보고(오래된 표시·빈 칸·긴 글·AI 꺼짐), 다시 그린 화면에 다른 팀 기록이 없는지 본다. 화면을 다시 그리는 POST 의
목록도 코드에서 찾아 `PRESSED`·`_by_hand` 와 견준다: 새 화면이 생기면 실패하고, 어느 방식으로 다시 그려지는지 한 줄 적으면 된다."""
import ast
import inspect
import io
import re
import sqlite3
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import UploadFile

import app.routers
from app import intake as intake_lib, redraw, team_chat
from app.ai import gate
from app.guards import rev_of
from app.models import (
    BM, Activity, AIThread, BidNotice, Contact, Contract, Customer, CustomerNeed, DeptOpportunity, DeptOppSolution, FollowUp, Initiative, Intake,
    Opportunity, Partner, Project, Proposal, Report, ReportPlanItem, ResearchReport, ResearchRun, Solution, SolutionField, Strategy,
)
from tests.conftest import make_user, ready_bundle, sample_outline
from tests.test_team_visibility import _login, _team

HIDDEN = "옆팀것"  # 다른 팀 기록의 이름·글에 모두 넣는 표시
ROUTERS = Path(app.routers.__file__).parent


# ---- 코드에서 찾기 ----

class _Code:
    """`app/routers` 의 함수들: 이름을 부르면 그 함수로 따라간다."""

    def __init__(self):
        self.funcs, self.names, self.lines = {}, {}, {}
        for p in sorted(ROUTERS.glob("*.py")):
            mod, tree = f"app.routers.{p.stem}", ast.parse(p.read_text(encoding="utf-8"))
            self.names[mod] = {a.asname or a.name: (n.module, a.name) for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
            for n in ast.walk(tree):
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    self.funcs[(mod, n.name)] = n
                    self.lines[(mod, min([n.lineno, *(d.lineno for d in n.decorator_list)]))] = n

    @staticmethod
    def marked(node) -> bool:
        return any(isinstance(d, ast.Name) and d.id == "redraws" for d in node.decorator_list)

    def target(self, mod: str, node):
        if isinstance(node, ast.Name):
            return (mod, node.id) if (mod, node.id) in self.funcs else self.names[mod].get(node.id)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):  # `ai_chat.chat_page`
            home, name = self.names[mod].get(node.value.id, ("", ""))
            return (f"{home}.{name}", node.attr)
        return None

    def draws(self, key, seen=None) -> set:
        """이 함수가 부르는 `@redraws` 화면들."""
        seen = set() if seen is None else seen
        if key in seen or key not in self.funcs:
            return set()
        seen.add(key)
        return {key} if self.marked(self.funcs[key]) else self.inside(key[0], self.funcs[key], seen)

    def inside(self, mod: str, node, seen: set) -> set:
        return {x for n in ast.walk(node) if (t := self.target(mod, n)) for x in self.draws(t, seen)}

    def draws_at(self, endpoint) -> set:
        """주소의 함수가 다시 그리는 화면들 (함수 안에서 만든 주소 함수도 찾게 줄 번호로 본다)."""
        fn = inspect.unwrap(endpoint)
        node = self.lines.get((fn.__module__, fn.__code__.co_firstlineno))
        return set() if node is None else self.inside(fn.__module__, node, set())


def _routes(application):
    for r in application.routes:
        inner = getattr(r, "original_router", None)
        for x in (inner.routes if inner is not None else [r]):
            if getattr(x, "methods", None) and getattr(x, "endpoint", None):
                yield x


def _key(endpoint) -> tuple[str, str]:
    return endpoint.__module__, endpoint.__name__


def _short(key) -> str:
    return f"{key[0].rpartition('.')[2]}.{key[1]}"


def test_every_page_drawn_by_a_post_is_marked(app):
    """`render` 를 부르는 함수는 `@redraws` 가 있거나, GET 만 받는 주소의 함수다."""
    code = _Code()
    reads = {_key(r.endpoint) for r in _routes(app) if r.methods <= {"GET", "HEAD"}}
    posts = {_key(r.endpoint) for r in _routes(app) if not r.methods <= {"GET", "HEAD"}}
    bare = set()
    for key, node in code.funcs.items():
        if code.marked(node):
            continue
        calls = [n for n in ast.walk(node) if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", "")) in ("render", "TemplateResponse")]
        inner = [n for n in ast.walk(node) if n is not node and isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        calls = [c for c in calls if not any(c in ast.walk(i) for i in inner)]
        if calls and (key in posts or key not in reads):
            bare.add(_short(key))
    # 로그인 화면은 기록을 그리지 않고, 지우기 확인 화면(confirm.py)은 GET 주소에만 단다
    assert bare == {"auth.login", "confirm.page"}, "화면을 그리는 함수에 @redraws 를 달아 주세요 (app/redraw.py)"


# ---- 두 팀의 자료 ----

def _team_records(db, common, owner, tag: str) -> SimpleNamespace:
    """한 팀의 기록 한 벌. 공용 기록(고객·파트너·솔루션 …)에 모두 이어 둔다."""
    c = common
    by = {"created_by_id": owner.id}
    proj = Project(name=f"{tag}프로젝트", customer=c.cust, bm=c.bm, description=f"{tag}설명", **by)
    opp = Opportunity(name=f"{tag}기회", customer=c.cust, bm=c.bm, solutions=[c.sol], contacts=[c.person], owner_user_id=owner.id, next_step=f"{tag}할일", **by)
    db.add_all([proj, opp])
    db.flush()
    prop = Proposal(title=f"{tag}제안", customer=c.cust, opportunity=opp, project=proj, solutions=[c.sol], bm=c.bm, status="outlined", outline=c.outline,
                    outline_updated_at=datetime.now(), directions=[{"title": f"{tag}방향", "summary": "", "reason": ""}], selected_index=0, **by)
    contract = Contract(name=f"{tag}계약", customer=c.cust, partner=c.partner, opportunities=[opp], projects=[proj],
                        versions=[{"id": 1, "name": "1판", "received_on": "2026-12-01", "clauses": 1, "annex_received": False,
                                   "reviews": [{"id": 1, "clause": "1조", "summary": f"{tag}의견", "grade": "", "ask": ""}]}], **by)
    act = Activity(raw_text=f"{tag}원문", title=f"{tag}미팅", date=date(2026, 12, 1), customers=[c.cust], partners=[c.partner], solutions=[c.sol], projects=[proj],
                   opportunities=[opp], dept_opportunities=[c.dept], contacts=[c.person], follow_ups=[FollowUp(position=0, task=f"{tag}후속")], **by)
    report = Report(unit="week", period_start=date(2026, 11, 30), period_end=date(2026, 12, 6), status="planning", team_id=owner.team_id, summary_md=f"{tag}요약",
                    plan_items=[ReportPlanItem(position=0, task=f"{tag}계획", customer=c.cust, opportunity=opp, project=proj)], **by)
    thread = AIThread(target_type="opportunity", target_id=0, title=f"{tag}대화", **by)
    db.add_all([prop, contract, act, report])
    db.flush()
    thread.target_id = opp.id
    need = CustomerNeed(position=0, customer=c.cust, content=f"니즈 {owner.id}", activity=act, opportunity_id=opp.id, **by)
    db.add_all([thread, need])
    c.task.opportunities.append(opp)
    c.task.projects.append(proj)
    db.commit()
    return SimpleNamespace(project=proj, opportunity=opp, proposal=prop, contract=contract, activity=act, report=report, need=need)


@pytest.fixture
def world(app, db, settings):
    """A팀 kim(보는 사람)·lee, B팀 park. 공용 기록마다 두 팀의 기록이 모두 이어져 있다."""
    from app.ai.proposal_tasks import Outline
    from app.proposals import clean_outline

    a, b = _team(db, "A팀"), _team(db, "B팀")
    kim, lee, park = (make_user(db, n) for n in ("kim", "lee", "park"))
    kim.team_id, lee.team_id, park.team_id = a.id, a.id, b.id
    field = SolutionField(name="공용분야")
    cust = Customer(name="공용고객")
    partner = Partner(name="공용파트너", customer=cust)
    sol = Solution(name="공용솔루션", partner=partner, field=field)
    bm = BM(name="공용모델", solutions=[sol], kind="new", dev_stage="idea", ideas=[{"name": "안 하나", "summary": "", "solution_ids": [], "need_ids": [], "business_type": ""}])
    dept = DeptOpportunity(code="D1", name="공용본부건", client="공용고객", customer=cust, candidates=[DeptOppSolution(solution=sol, reason="함께")])
    task = Initiative(title="공용과제", solutions=[sol], partners=[partner], customers=[cust], bms=[bm], strategy=Strategy(title="공용방향", consensus="합의"))
    person = Contact(name="공용담당", customer=cust)
    notice = BidNotice(no="N1", title="공용공고")
    run = ResearchRun(trigger="manual", status="done", finished_at=datetime.now(), reports=[ResearchReport(
        kind="suggest", status="done", title="공용조사", suggestions=[{"kind": "new", "title": "공용제안", "detail": "", "reason": "", "solution_ids": [], "sources": []}])])
    intake = Intake(status="failed", error="읽지 못했어요")
    db.add_all([field, cust, partner, sol, bm, dept, task, person, notice, run, intake, Partner(name="다른파트너"), Customer(name="다른고객")])
    for x in (cust, partner, sol, bm, dept, task, person, intake):  # kim 이 지울 수 있는 기록 (만든 사람)
        x.created_by_id = kim.id
    db.commit()
    outline = clean_outline(Outline.model_validate(sample_outline(6)), settings.knowledge_dir)
    common = SimpleNamespace(cust=cust, partner=partner, sol=sol, bm=bm, dept=dept, task=task, person=person, outline=outline)
    ours, theirs = _team_records(db, common, lee, "우리팀"), _team_records(db, common, park, HIDDEN)
    ours.contract.parent = theirs.contract  # 우리 기록에 곧바로 이어진 다른 팀 기록
    ours.proposal.opportunity = theirs.opportunity
    ours.proposal.project = theirs.project
    ours.proposal.title = ""  # 이름이 비면 프로젝트 이름으로 짓는다 (proposals.display_title)
    ours.opportunity.project = theirs.project
    ours.activity.opportunities.append(theirs.opportunity)
    ours.activity.projects.append(theirs.project)
    ours.contract.opportunities.append(theirs.opportunity)
    ours.contract.projects.append(theirs.project)
    lead = Opportunity(name="우리팀새기회", customer=cust, owner_user_id=kim.id, created_by_id=kim.id)  # 아직 프로젝트가 없는 기회
    won = Opportunity(name="우리팀수주", customer=cust, owner_user_id=kim.id, created_by_id=kim.id, stage="won", solutions=[sol], contacts=[person],
                      project=Project(name=f"{HIDDEN}둘째프로젝트", customer=cust, created_by_id=park.id))
    talk = AIThread(target_type="opportunity", target_id=ours.opportunity.id, title="우리팀대화", created_by_id=kim.id)
    before = Report(unit="week", period_start=date(2026, 11, 23), period_end=date(2026, 11, 29), status="confirmed", team_id=a.id, created_by_id=lee.id,
                    plan_items=[ReportPlanItem(position=0, task="우리팀지난계획", customer=cust, opportunity=theirs.opportunity, project=theirs.project)])
    asked = ResearchRun(trigger="question", status="done", requester_id=kim.id, finished_at=datetime.now(), reports=[ResearchReport(
        kind="question", status="done", title="공용질문", request={"topic": "공용질문", "questions": ["무엇"], "due": "", "via": "web"},
        answers=[{"question": "무엇", "answer": "답", "sources": [], "unverified": False, "needs_check": []}])])
    material = Solution(name="공용자료", candidate_since=datetime.now(), created_by_id=kim.id)
    loose = Activity(kind="other", title="우리팀통화", raw_text="통화", created_by_id=kim.id, team_id=a.id)  # 고객이 없는 기록
    db.add_all([lead, won, talk, before, asked, material, loose])
    db.commit()
    ours.report.plan_draft = {"direction": "", "items": [{"task": "새 일", "owner": "", "due": None, "customer": "", "note": "", "carried_from": None}]}
    db.commit()
    line = team_chat.send(db, kim, "customer", cust.id, "대화 글", a.id)
    cards, _ = intake_lib.create_intake(db, settings, kim, "", [UploadFile(io.BytesIO("가,나\n다,라".encode()), filename="명함.csv")])
    cards.source = "cards"
    ready = ready_bundle(db, settings, [("소개.txt", "글".encode())], "kim", activities=[{"draft": {"kind": "tapping", "title": "통화", "mentions": {"customers": ["공용고객"]}},
                                                                                       "raw_from": 1, "files": [1], "reason": "통화"}])
    db.commit()
    ids = {
        "/customers": cust.id, "/partners": partner.id, "/solutions": sol.id, "/bms": bm.id, "/dept-opportunities": dept.id, "/initiatives": task.id,
        "/strategies": task.strategy_id, "/contacts": person.id, "/bids": notice.id, "/research/runs": run.id, "/intake": intake.id, "/needs": ours.need.id,
        "/projects": ours.project.id, "/opportunities": ours.opportunity.id, "/proposals": ours.proposal.id, "/contracts": ours.contract.id,
        "/activities": ours.activity.id, "/reports": ours.report.id,
    }
    return SimpleNamespace(kim=kim, park=park, a=a, b=b, ids=ids, ours=ours, theirs=theirs, common=common, run=run, lead=lead, won=won, before=before, asked=asked, material=material, line=line, cards=cards,
                           ready=ready, loose=loose)


# ---- 화면마다 폼을 눌러 보기 ----

class _Forms(HTMLParser):
    """화면의 POST 폼 전부: [(주소, [(칸, 종류, 값)], 조각만 받는 폼인가)]."""

    def __init__(self, html: str):
        super().__init__()
        self.forms, self.fields, self.area, self.pick = [], None, None, None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.fields = [] if (a.get("method") or "").lower() == "post" else None
            if self.fields is not None:
                self.forms.append((a.get("action") or "", self.fields, "hx-post" in a))
        name = a.get("name")
        if self.fields is None:
            return
        if a.get("formaction") and a.get("formmethod") != "get":  # 같은 칸을 다른 주소로 보내는 단추
            self.forms.append((a["formaction"], self.fields, False))
        if tag in ("input", "button") and name:
            kind = a.get("type", "text" if tag == "input" else "submit")
            if kind not in ("checkbox", "radio") or "checked" in a:
                self.fields.append((name, kind, a.get("value") or ""))
        elif tag == "textarea" and name:
            self.area = len(self.fields)
            self.fields.append((name, "textarea", ""))
        elif tag == "select" and name:
            self.pick = (name, [])
        elif tag == "option" and self.pick:
            self.pick[1].append(("selected" in a, a.get("value", "")))

    def handle_data(self, d):
        if self.area is not None:
            name, kind, value = self.fields[self.area]
            self.fields[self.area] = (name, kind, value + d)

    def handle_endtag(self, tag):
        if tag == "form":
            self.fields = None
        elif tag == "textarea":
            self.area = None
        elif tag == "select" and self.pick and self.fields is not None:
            name, options = self.pick
            chosen = [v for on, v in options if on] or [v for _, v in options[:1]]
            self.fields.extend((name, "select", v) for v in chosen)
            self.pick = None


TYPED = "내가적던글"
TEXTS = ("text", "textarea", "date", "number", "search", "email", "tel", "url", "password")


def _stale(name, kind, value):  # 그 사이 다른 곳에서 바뀐 기록
    return value.partition(".")[0] + ".zzz" if name == "_rev" and value else f"{TYPED}{name}" if kind in ("text", "textarea") and not value else value


def _blank(name, kind, value):  # 꼭 필요한 칸이 빔
    return "" if kind in TEXTS else value


def _long(name, kind, value):  # 정해진 길이보다 긴 글
    return TYPED * 3000 if kind in ("text", "textarea") else value


def _typed(name, kind, value):  # 빈 칸만 채워서 (AI 가 꺼져 있어 쓴 글을 남기고 다시 그리는 때)
    return value or TYPED if kind in ("text", "textarea") else value


WAYS = {"stale": _stale, "blank": _blank, "long": _long, "ai_off": _typed}


def _pages(application, ids: dict[str, int]) -> list[str]:
    """볼 수 있는 GET 화면 전부 (번호 칸이 하나면 자료의 번호를 넣는다)."""
    out = []
    for r in _routes(application):
        if "GET" not in r.methods or any(x in r.path for x in ("download", "openapi", "docs", "status", "progress", "/live", "/api/")):
            continue
        head, brace, tail = r.path.partition("/{")
        if not brace:
            out.append(r.path)
        elif head in ids and "{" not in tail:
            out.append(f"{head}/{ids[head]}{tail.partition('}')[2]}")
    return sorted(set(out))


def _more_pages(w) -> list[str]:
    """물음표 뒤가 있어야 폼이 보이는 화면."""
    i = w.ids
    out = ["/activities/new?manual=1", f"/contacts/new?customer_id={i['/customers']}", f"/opportunities/new?customer_id={i['/customers']}",
           f"/opportunities/{w.lead.id}/convert", f"/opportunities/{w.lead.id}/close?stage=won", f"/opportunities/{w.lead.id}", f"/opportunities/{w.won.id}"]
    out += [f"/research/runs/{w.asked.id}"]
    out += [f"/reports/{i['/reports']}?step={s}" for s in ("result", "check", "plan", "files")]
    out += [f"/ai/{code}/{obj_id}" for code, obj_id in (("opportunity", i["/opportunities"]), ("customer", i["/customers"]), ("solution", i["/solutions"]))]
    return out


@pytest.fixture
def desk(app, world, monkeypatch):
    """kim 의 자리: 폼을 보내면 다시 그린 화면인지 함께 알려 주고, 보낼 때마다 자료를 처음으로 돌린다."""
    drawn = []
    real = redraw._again
    monkeypatch.setattr(redraw, "_again", lambda fn, request, *rest: drawn.append(_short(_key(request.scope["endpoint"]))) or real(fn, request, *rest))
    kim, keep = _login(app, "kim"), sqlite3.connect(":memory:")

    def copy(back: bool):
        raw = app.state.engine.raw_connection()
        try:
            keep.backup(raw.driver_connection) if back else raw.driver_connection.backup(keep)
        finally:
            raw.close()

    copy(False)

    def send(url, times=1, **kw):
        drawn.clear()
        for _ in range(times):
            r = kim.post(url, follow_redirects=False, **kw)
        copy(True)
        return r, (drawn[-1] if drawn else None)

    yield SimpleNamespace(get=lambda url: kim.get(url, follow_redirects=False), send=send, keep=lambda: copy(False))
    keep.close()


def _press(app, world, desk, way: str) -> dict[str, tuple]:
    """화면마다 저장 폼을 한 방식으로 모두 눌러 본다. 다시 그린 것: {POST 함수: (화면 주소, 보낸 값, 응답)}."""
    code = _Code()
    posts = [(r.path_regex, _short(_key(r.endpoint))) for r in _routes(app) if "POST" in r.methods and code.draws_at(r.endpoint)]
    out, done = {}, set()
    for page in [*_pages(app, world.ids), *_more_pages(world)]:
        got = desk.get(page)
        if "text/html" not in got.headers.get("content-type", ""):
            continue
        assert got.status_code < 500 and HIDDEN not in got.text, page
        for action, fields, part in _Forms(got.text).forms:
            what = (action, tuple((n, k) for n, k, _ in fields))
            if what in done or not any(rx.match(action) for rx, _ in posts):
                continue
            done.add(what)
            data = {}
            for name, kind, value in fields:
                if kind != "file":
                    data.setdefault(name, []).append(WAYS[way](name, kind, value))
            files = [(n, ("a.txt", b"", "text/plain")) for n, k, _ in fields if k == "file"]
            r, who = desk.send(action, data=data, files=files or None, headers={"HX-Request": "true"} if part else {})
            assert r.status_code < 500, (page, action, r.text[:500])
            assert HIDDEN not in r.text, (page, action)
            if who:
                out.setdefault(who, []).append((page, data, r))
    return out


# 화면을 다시 그리는 POST 마다 그것을 일으키는 방식 하나. 새 화면이 생기면 여기나 `_by_hand` 에 적는다 (관리자만 쓰는 화면은 모두 보는 사람이라 뺀다)
PRESSED = {
    "stale": """activities.update bms.update contacts.update contracts.update customers.update dept_opportunities.update initiatives.change_status
        initiatives.update needs.update opportunities.save_next_step opportunities.update partners.update projects.update proposal_outline.save_slide proposals.update_target
        reports.save_check reports.save_notes reports.save_plan reports.save_quick reports.save_summary solutions.update strategies.update""",
    "blank": """account.change_password activities.create activities.save_raw activities.start_draft bm_lab.create bms.create contacts.create contracts.add_version
        contracts.create contracts.upload cowork.new_thread cowork.new_web_thread cowork.send cowork.web_search customers.create dept_opportunities.add_candidate
        initiatives.create intake.cards_create intake.create memos.make_key needs.create opportunities.create opportunities.save_next_step opportunities.toggle_check partners.create
        projects.create proposals.chat proposals.create reports.ai_summary reports.chat reports.create research.ask research.follow_up research.register_candidate
        solutions.create strategies.create team_chat.send""",
    "long": "account.save_contact bids.bid_memo intake.analyze",
    "ai_off": "activities.start_draft",
}


def _own_old(obj) -> str:
    return rev_of(obj).partition(".")[0] + ".zzz"  # 이 기록의 오래된 표시


def _by_hand(w) -> dict[str, tuple]:
    """폼을 누르는 것만으로는 다시 그려지지 않는 것: {POST 함수: (주소, 보낼 것, 답)}."""
    i, c = w.ids, w.ours.contract
    twice = {"times": 2, "files": [("files", ("a.txt", "같은 글".encode(), "text/plain"))]}
    old = {"data": {"_rev": _own_old(c)}}
    return {
        "activities.pick_customer": (f"/activities/{w.loose.id}/customer", {"data": {"customer_id": "999"}}, 400),
        "bms.apply_idea": (f"/bms/{i['/bms']}/ideas/9/apply", {}, 400),
        "bms.delete": (f"/bms/{i['/bms']}/delete", {}, 400),
        "bms.launch": (f"/bms/{i['/bms']}/launch", {"times": 2}, 400),
        "contracts.save_at": (f"/contracts/{c.id}/attachments", old, 409),
        "contracts.save_reviews": (f"/contracts/{c.id}/versions/1/reviews", old, 409),
        "contracts.save_rq": (f"/contracts/{c.id}/requests", old, 409),
        "customers.delete": (f"/customers/{i['/customers']}/delete", {}, 400),
        "customers.link_same_company": (f"/customers/{i['/customers']}/same-company", {"data": {"partner_id": "999"}}, 400),
        "dept_opportunities.link_customer": (f"/dept-opportunities/{i['/dept-opportunities']}/customer", {"data": {"customer_id": "999"}}, 400),
        "files.upload_files": (f"/solutions/{i['/solutions']}/files", twice, 200),
        "intake.apply": (f"/intake/{w.ready.id}/apply", {"data": {"skip_act1": "on"}}, 400),
        "intake.cards_map": (f"/intake/{w.cards.id}/cards-map", {"data": {"header_row": "99"}}, 400),
        "opportunities.close": (f"/opportunities/{w.lead.id}/close", {"data": {"stage": "won"}}, 400),
        "opportunities.save_won_solutions": (f"/opportunities/{w.won.id}/won-solutions", {"data": {"_rev": _own_old(w.won), "won_pick": "1"}}, 409),
        "opportunities.save_win_date": (f"/opportunities/{w.won.id}/win-date", {"data": {"_rev": _own_old(w.won), "won_approved_on": "2027-01-05"}}, 409),
        "opportunities.convert": (f"/opportunities/{w.lead.id}/convert", {}, 400),
        "partners.link_same_company": (f"/partners/{i['/partners']}/same-company", {"data": {"customer_id": "999"}}, 400),
        "proposal_outline.answer_spot": (f"/proposals/{i['/proposals']}/outline/slides/0/spot", {"data": {"act": "fix", "value": TYPED, "rev": "old.old"}}, 409),
        "proposals.build": (f"/proposals/{i['/proposals']}/deck", {}, 400),
        "proposals.make_outline": (f"/proposals/{i['/proposals']}/outline", {"data": {"instruction": TYPED}, "ai_off": True}, 409),
        "reports.apply_draft": (f"/reports/{i['/reports']}/plan/apply-draft", {"data": {"_rev": _own_old(w.ours.report)}}, 409),
        "reports.build_file": (f"/reports/{w.before.id}/files", {"data": {"fmt": "x"}}, 400),
        "research.undo_candidate": (f"/research/runs/{w.run.id}/candidate/undo", {"data": {"material_id": w.material.id, "item": f"{w.run.reports[0].id}-suggestion-0"}, "headers": {"HX-Request": "true"}}, 200),
        "team_chat.make_task": (f"/team-chat/messages/{w.line.id}/task", {"data": {"task": ""}}, 400),
        "workspace_files.upload_initiative_files": (f"/initiatives/{i['/initiatives']}/files", twice, 200),
        "workspace_files.upload_strategy_files": (f"/strategies/{i['/strategies']}/files", twice, 200),
    }


@pytest.mark.parametrize("way", WAYS)
def test_every_form_redraws_in_scope(app, world, desk, monkeypatch, way):
    if way == "ai_off":
        monkeypatch.setattr(gate, "ai_is_off", lambda request: True)
    got = _press(app, world, desk, way)
    assert set(PRESSED[way].split()) <= set(got)
    if way == "stale":  # 적던 글과 볼 수 있는 연결은 그대로 남는다
        for who in ("customers.update", "partners.update", "projects.update", "strategies.update"):
            assert all(TYPED in r.text for _, _, r in got[who]), who
        assert any("우리팀" in r.text for _, _, r in got["reports.save_summary"])


def test_pages_redrawn_by_hand_stay_in_scope(app, world, desk, monkeypatch):
    monkeypatch.setattr("app.routers.proposals._write_deck_pair", lambda *a, **k: 1 / 0)
    for who, (url, kw, status) in _by_hand(world).items():
        with monkeypatch.context() as m:
            if kw.pop("ai_off", False):
                m.setattr(gate, "ai_is_off", lambda request: True)
            r, drawn = desk.send(url, **kw)
        assert (drawn, r.status_code) == (who, status), (who, url, drawn, r.status_code, r.headers.get("location"), r.text[-300:])
        assert HIDDEN not in r.text, who


def _cards(html: str) -> dict[str, list[str]]:
    """상세 화면의 "연결된 것" 카드, 속성 칸, 연결 이력 카드."""
    return {name: re.findall(rx, html, re.S) for name, rx in {
        "related": r'<section class="card related.*?</section>', "props": r'<dl class="(?:props|ki)">.*?</dl>', "history": r'<h2 id="h-link-hist">.*?</details>'}.items()}


def test_cards_of_a_redrawn_detail_page_are_those_of_the_page_itself(app, db, world, desk):
    """상세 화면을 다시 그려도 연결된 것·속성·연결 이력이 처음 연 화면과 글자까지 같다."""
    i, opp, won, act = world.ids, world.ours.opportunity, world.won, world.ours.activity
    act.opportunities.append(won)
    world.theirs.activity.opportunities.append(won)
    world.ours.proposal.opportunity = won
    db.commit()
    desk.keep()
    redrawn = [
        (f"/opportunities/{opp.id}", "/next-step", {"next_step": "", "next_step_due": ""}, 400),
        (f"/opportunities/{opp.id}", "/next-step", {"_rev": _own_old(opp), "next_step": TYPED}, 409),
        (f"/opportunities/{won.id}", "/win-date", {"won_approved_on": ""}, 400),
        (f"/opportunities/{won.id}", "/win-date", {"_rev": _own_old(won), "won_approved_on": "2027-01-05"}, 409),
        (f"/opportunities/{opp.id}", "/win-date", {"won_approved_on": "2027-01-05"}, 400),
        *((f"/{kind}/{i['/' + kind]}", "/delete", {}, 400) for kind in ("customers", "bms")),
        (f"/dept-opportunities/{i['/dept-opportunities']}", "/customer", {"customer_id": "999"}, 400),
        (f"/partners/{i['/partners']}", "/same-company", {"customer_id": "999"}, 400),
        (f"/contracts/{i['/contracts']}", "/requests", {"_rev": _own_old(world.ours.contract)}, 409),
    ]
    seen = {"related": 0, "props": 0, "history": 0}
    for page, tail, data, status in redrawn:
        r, drawn = desk.send(page + tail, data=data)
        assert (r.status_code, bool(drawn)) == (status, True), (page, tail, r.status_code, r.headers.get("location"))
        first, again = _cards(desk.get(page).text), _cards(r.text)
        assert again == first, (page, tail)
        assert HIDDEN not in r.text
        for name, found in again.items():
            seen[name] += bool(found)
    assert seen["related"] >= 8 and seen["props"] >= 7 and seen["history"] >= 5, seen


def test_every_post_that_redraws_is_listed(app, world):
    code = _Code()
    found = {_short(_key(r.endpoint)): r for r in _routes(app) if "POST" in r.methods and code.draws_at(r.endpoint)}
    admin = {k for k, r in found.items() if "require_admin" in inspect.getsource(inspect.unwrap(r.endpoint))}
    listed = [k for names in PRESSED.values() for k in names.split()] + list(_by_hand(world))
    assert set(found) - admin == set(listed), "다시 그리는 POST 를 PRESSED 나 _by_hand 에 적어 주세요"


def test_other_people_who_see_everything_still_do(app, db, world, admin_client):
    r = admin_client.post(f"/customers/{world.ids['/customers']}/delete", follow_redirects=False)
    assert r.status_code == 400 and HIDDEN in r.text and "우리팀" in r.text


def test_record_that_went_out_of_sight_is_not_found(app, db, world, monkeypatch):
    """저장하는 사이 그 기록이 다른 팀으로 옮겨지거나 지워졌으면 GET 과 같은 404 다 (오류 화면이 아니다)."""
    from app import guards

    kim, c = _login(app, "kim"), world.ours.contract
    url, data, real = f"/contracts/{c.id}", {"_rev": _own_old(c), "name": TYPED}, guards.check_rev

    def then(change):
        def check(obj, rev, **kw):
            found = real(obj, rev, **kw)
            with app.state.session_factory() as other:
                change(other, other.get(type(obj), obj.id))
                other.commit()
            return found
        monkeypatch.setattr(guards, "check_rev", check)

    then(lambda s, x: setattr(x, "team_id", world.b.id))
    r = kim.post(url, data=data, follow_redirects=False)
    assert r.status_code == 404 and TYPED not in r.text
    monkeypatch.setattr(guards, "check_rev", real)
    db.expire_all()
    db.get(Contract, c.id).team_id = world.a.id
    db.commit()
    then(lambda s, x: s.delete(x))
    assert kim.post(url, data=data, follow_redirects=False).status_code == 404


def test_what_was_saved_on_purpose_survives_a_redraw(app, db, world):
    """다시 그리기 전의 되돌리기는 저장하지 않은 것만 없앤다: 앞에서 저장한 파일은 남고, 막힌 폼의 표는 풀려 다시 낼 수 있다."""
    kim, i = _login(app, "kim"), world.ids
    files = [("files", ("a.txt", "하나".encode(), "text/plain")), ("files", ("b.txt", "하나".encode(), "text/plain"))]
    r = kim.post(f"/solutions/{i['/solutions']}/files", files=files, follow_redirects=False)
    assert r.status_code == 200 and "b.txt" in r.text  # 같은 내용이라 건너뛴 파일을 알린다
    db.expire_all()
    assert [f.original_name for f in db.get(Solution, i["/solutions"]).files] == ["a.txt"]
    tok = next(v for a, fs, _ in _Forms(kim.get("/customers/new").text).forms if a == "/customers" for n, _, v in fs if n == "_tok")
    assert kim.post("/customers", data={"_tok": tok, "name": ""}, follow_redirects=False).status_code == 400
    assert kim.post("/customers", data={"_tok": tok, "name": "새고객"}, follow_redirects=False).status_code == 303
    assert db.query(Customer).filter_by(name="새고객").count() == 1


def test_same_name_notice_stays_in_scope(app, db, world):
    kim = _login(app, "kim")
    for url, model, name in (("/opportunities", Opportunity, f"{HIDDEN}기회"), ("/projects", Project, f"{HIDDEN}프로젝트")):
        n = db.query(model).count()
        r = kim.post(url, data={"name": name, "customer_id": str(world.ids["/customers"])}, follow_redirects=False)
        assert r.status_code == 303 and db.query(model).count() == n + 1, url  # 볼 수 없는 기록과 이름이 같다고 묻지 않는다


def test_memo_page_stays_in_scope(app, db, world):
    kim = _login(app, "kim")
    r = kim.post("/activities/raw", data={"raw_text": "", "opportunity_id": str(world.theirs.opportunity.id)}, follow_redirects=False)
    assert r.status_code == 400 and HIDDEN not in r.text
