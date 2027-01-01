"""입찰 공고·본부 영업기회에서 영업기회 만들기 (2027-01-01, app/opportunity_sources.py): 값을 채우고 나온 곳을 적는다.
두 번 눌러도 하나이고, 볼 수 없는 팀의 영업기회는 알리지도 막지도 않는다."""
import re
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select

from app import bids, ontology, opportunity_sources, ui
from app.models import Activity, BidNotice, Customer, DeptOpportunity, DeptOpportunityImport, DeptOppSolution, LinkChange, Opportunity, Project, Solution, User
from tests.conftest import make_user, nloc
from tests.test_next_step_forms import _filled, _more
from tests.test_next_step_screens import _fields
from tests.test_team_visibility import _login, _team

SOON = date.today() + timedelta(days=60)


@pytest.fixture
def world(app, db):
    a, b = _team(db, "A팀"), _team(db, "B팀")
    kim, lee, park = (make_user(db, n) for n in ("kim", "lee", "park"))
    kim.team_id, lee.team_id, park.team_id = a.id, a.id, b.id
    cust, other = Customer(name="(주)가나 공사"), Customer(name="다른 고객")
    sol, material = Solution(name="조명 제어"), Solution(name="조사 자료", candidate_since=datetime.now())
    bid = BidNotice(no="N1", ord="001", title="청사 조명 교체 공사", agency="조달청", demand_agency="가나공사", est_price=350_000_000, closes_at=datetime(2027, 3, 2, 10, 0))
    dept = DeptOpportunity(code="D1", name="물류센터 구축", dept="본부", client="다른고객", amount=1_200_000_000, expected_date=SOON, remark="우리끼리 비고",
                           candidates=[DeptOppSolution(solution=sol), DeptOppSolution(solution=material)])
    db.add_all([cust, other, sol, material, bid, dept])
    db.commit()
    return {"cust": cust, "other": other, "sol": sol, "bid": bid, "dept": dept, **{n: _login(app, n) for n in ("kim", "lee", "park")}}


def _new(w, kind: str) -> str:
    return f"/opportunities/new?{kind}_id={w[{'bid_notice': 'bid', 'dept_opportunity': 'dept'}[kind]].id}"


def _all(db) -> list[Opportunity]:
    db.expire_all()
    return list(db.scalars(select(Opportunity).order_by(Opportunity.id)))


def test_bid_fills_the_form_and_is_remembered(db, world):
    kim, bid = world["kim"], world["bid"]
    assert f'href="{_new(world, "bid_notice")}"' in kim.get(f"/bids/{bid.id}").text
    page = kim.get(_new(world, "bid_notice")).text
    f = _fields(page, "/opportunities")
    assert (f["name"], f["customer_id"], f["bid_notice_id"]) == (["청사 조명 교체 공사"], [str(world["cust"].id)], [str(bid.id)])
    assert f["amount"] == ["3.5억"] and "N1-001" in f["memo"][0] and "가나공사" in f["memo"][0] and "2027년 3월 2일 10:00" in f["memo"][0]
    r = kim.post("/opportunities", data=f, follow_redirects=False)
    [o] = _all(db)
    assert nloc(r) == f"/opportunities/{o.id}?notice=opp_from_outside"
    assert (o.source_type, o.source_id, o.stage, o.amount) == ("bid_notice", bid.id, "discovery", 350_000_000)
    assert f'href="/bids/{bid.id}"' in kim.get(f"/opportunities/{o.id}").text and "나온 곳" in kim.get(f"/opportunities/{o.id}").text
    page = kim.get(f"/bids/{bid.id}").text
    assert f'href="/opportunities/{o.id}"' in page and "영업기회 만들기" not in page


def test_dept_opportunity_fills_the_form(db, world):
    kim, d = world["kim"], world["dept"]
    assert f'href="{_new(world, "dept_opportunity")}"' in kim.get(f"/dept-opportunities/{d.id}").text
    f = _fields(kim.get(_new(world, "dept_opportunity")).text, "/opportunities")
    assert f["name"] == ["물류센터 구축"] and f["customer_id"] == [str(world["other"].id)] and f["expected_close"] == [SOON.isoformat()]
    assert f["solution_ids"] == [str(world["sol"].id)]  # 리서치 자료는 솔루션이 아니라 옮기지 않는다
    assert f["memo"] == [""]
    kim.post("/opportunities", data=f, follow_redirects=False)
    [o] = _all(db)
    assert (o.source_type, o.source_id, o.amount, o.expected_close) == ("dept_opportunity", d.id, 1_200_000_000, SOON)
    assert f'href="/opportunities/{o.id}"' in kim.get(f"/dept-opportunities/{d.id}").text
    d.expected_date = date(2020, 1, 1)
    db.commit()
    assert _fields(world["park"].get(_new(world, "dept_opportunity")).text, "/opportunities")["expected_close"] == [""]  # 지난 날짜는 옮기지 않는다


def _dept_screens(client, d) -> dict[str, str]:
    """본부 건이 나오는 화면들의 본문 (메뉴의 팀 이름은 빼고, 가져온 때처럼 사람과 상관없는 것은 그대로)."""
    urls = {"dash": "/dept-opportunities", "todo": "/dept-opportunities/list?review=unreviewed", "list": "/dept-opportunities/list", "group": "/dept-opportunities/list?view=group",
            "detail": f"/dept-opportunities/{d.id}", "edit": f"/dept-opportunities/{d.id}/edit"}
    out = {}
    for key, url in urls.items():
        page = client.get(url).text
        out[key] = page[page.index("<main"):]
    return out


@pytest.mark.parametrize("customer", ["known", "new"])
def test_dept_opportunity_marks_fit_the_viewer(db, world, customer):
    """본부 건 표시 맞춤 (2027-01-01): 만든 사람과 같은 팀, 관리자에게는 "영업기회로 이어짐", 다른 사람의 화면은 만들기 전과 글자 하나까지 같다."""
    kim, lee, park, d = world["kim"], world["lee"], world["park"], world["dept"]
    now = datetime.now()
    d.first_seen_at, d.expected_date = now, date.today() + timedelta(days=30)
    db.add(DeptOpportunityImport(created_at=now, filename="a.xlsx", total=2, created=2, updated=0, removed=0, skipped=0))
    db.add(DeptOpportunity(code="D2", name="남은 건", dept="본부", client="다른고객", amount=1_500_000_000, expected_date=d.expected_date, first_seen_at=now))
    if customer == "new":
        d.client = "처음 보는 공사"
    make_user(db, "boss", role="admin")
    db.commit()
    boss = _login(kim.app, "boss")
    urls = [f"/customers/{world['other'].id}", f"/customers/{world['cust'].id}"]
    before, mine = _dept_screens(park, d), _dept_screens(kim, d)
    cust_before = [(p := park.get(u).text)[p.index("<main"):] for u in urls]
    assert "물류센터 구축" in mine["dash"] and "미검토</small><strong>2건" in mine["dash"] and ontology.DEPT_OPP_JOINED not in "".join(mine.values())
    links = select(LinkChange.id).where((LinkChange.a_type == "dept_opportunity") | (LinkChange.b_type == "dept_opportunity"))
    links_before = db.scalars(links).all()
    kept = (d.review_status, d.customer_id, d.updated_at)
    kim.post("/opportunities", data=_fields(kim.get(_new(world, "dept_opportunity")).text, "/opportunities"), follow_redirects=False)
    [o] = _all(db)
    assert (d.review_status, d.customer_id, d.updated_at) == kept == ("unreviewed", None, kept[2])
    assert db.scalars(links).all() == links_before
    after = _dept_screens(park, d)
    same = list(after) if customer == "known" else ["dash", "todo", "list", "group"]  # 새 고객은 모두가 보는 기록이라 고객을 고르는 칸에는 나온다
    assert {k: after[k] for k in same} == {k: before[k] for k in same}
    assert not any(t in "".join(after.values()) for t in (ontology.DEPT_OPP_JOINED, f"/opportunities/{o.id}"))
    if customer == "known":
        assert "물류센터" not in "".join(cust_before) and all("물류센터" not in _dept_part(park.get(u).text) for u in urls)
    for c in (kim, lee, boss):
        now_ = _dept_screens(c, d)
        assert "물류센터 구축" not in now_["dash"] and "남은 건" in now_["dash"] and "미검토</small><strong>1건" in now_["dash"]
        assert "물류센터 구축" not in now_["todo"] and "남은 건" in now_["todo"]
        assert "물류센터 구축" in now_["list"] and ontology.DEPT_OPP_JOINED in now_["list"] and "미검토 1" in now_["group"]
        box = now_["detail"][now_["detail"].index('id="h-mine"'):]
        assert ontology.DEPT_OPP_JOINED in box[:box.index("</section>")] and "미검토" not in box[:box.index("</section>")] and f"/opportunities/{o.id}" in box


def test_dept_activity_counts_fit_the_viewer(app, db, world):
    """본부 건 건수 기준 정리 (2027-01-01): "활동 기록 있음" 숫자와 누르면 나오는 목록, 상태 탭의 건수가 보는 사람의 기록으로 서로 같다."""
    kim, lee, park, d = world["kim"], world["lee"], world["park"], world["dept"]
    won = DeptOpportunity(code="D3", name="끝난 건", dept="본부", status_bucket="won")  # 상태 탭이 둘 이상일 때 건수가 보인다
    db.add(won)
    make_user(db, "solo")
    make_user(db, "boss", role="admin")
    db.commit()
    solo, boss = _login(app, "solo"), _login(app, "boss")

    def screens(c) -> dict[str, str]:
        acts = {k: (p := c.get(f"/dept-opportunities/list?act=1{q}").text)[p.index("<main"):] for k, q in (("act", ""), ("all", "&bucket=all"), ("grouped", "&view=group"))}
        return {**_dept_screens(c, d), **acts}

    def count(c) -> tuple[int, int, int]:
        s = screens(c)
        tile = int(re.search(r'act=1"[^>]*>.*?<strong>(\d+)건', s["dash"], re.S)[1])
        tab = re.sub(r"<[^>]+>", " ", re.search(r'<nav class="seg" aria-label="상태">(.*?)</nav>', s["act"], re.S)[1]) if 'aria-label="상태"' in s["act"] else ""
        return tile, s["act"].count("물류센터 구축</a>"), int((re.search(r"영업중\s+(\d+)", tab) or [0, 0])[1])

    before = {n: screens(c) for n, c in (("park", park), ("solo", solo))}
    assert count(kim) == (0, 0, 0)
    kim_id = db.scalar(select(User.id).where(User.username == "kim"))
    act = Activity(title="현장 미팅", raw_text="메모", date=date.today(), created_by_id=kim_id)
    act.dept_opportunities += [d, won]
    db.add(act)
    db.commit()
    assert {n: screens(c) for n, c in (("park", park), ("solo", solo))} == before
    assert count(kim) == count(lee) == count(boss) == (1, 1, 1)


def _dept_part(page: str) -> str:
    """고객 화면에서 본부 영업기회를 가리키는 줄만."""
    return " ".join(line for line in page.splitlines() if "dept-opportunities/" in line)


def test_dept_opportunity_keeps_what_people_decided(db, world):
    kim, d = world["kim"], world["dept"]
    d.review_status, d.customer_id = "skip", world["cust"].id
    db.commit()
    f = {**_fields(kim.get(_new(world, "dept_opportunity")).text, "/opportunities"), "customer_id": str(world["other"].id)}
    kim.post("/opportunities", data=f, follow_redirects=False)
    db.expire_all()
    assert (d.review_status, d.customer_id) == ("skip", world["cust"].id) and _all(db)[0].customer_id == world["other"].id
    page = kim.get(f"/dept-opportunities/{d.id}").text
    assert ontology.DEPT_OPP_JOINED in page and "해당 없음" in page  # 사람이 고른 상태는 함께 보인다


def test_started_elsewhere_still_shows_two_boxes_and_one_line(db, world):
    """공고나 본부 건에서 와도 고객과 이름만 묻고, 채운 값은 접힌 줄에 한 줄로. 처음 보는 기관은 고르기 칸에 이름까지 보이고 이름 칸은 접힌다."""
    world["bid"].demand_agency = world["bid"].agency = "새솔군청"
    db.commit()
    line = {}
    for kind in ("bid_notice", "dept_opportunity"):
        page = world["kim"].get(_new(world, kind)).text
        is_open, inside = _more(page)
        top = page.split('id="more"')[0].split("</header>")[-1]
        shown = re.sub(r"<details(?![^>]*\bopen)[^>]*>.*?</details>", "", top[top.index('<form method="post" action="/opportunities"'):], flags=re.S)
        boxes = [n for n in re.findall(r'<(?:input(?![^>]*type="hidden")|select|textarea)[^>]*\bname="(\w+)"', shown)]
        assert not is_open and boxes == (["customer_id", "name"] if kind == "bid_notice" else ["name"])  # 이미 등록된 고객이면 글로 보인다
        assert 'placeholder="예: 가나시 공영주차장 태양광"' in top
        line[kind] = _filled(page)
        if kind == "bid_notice":
            assert ">새 고객으로 만들기: 새솔군청</option>" in top and "새 고객 이름 고치기" in top and _fields(page, "/opportunities")["new_customer"] == ["새솔군청"]
    assert line == {"bid_notice": "금액 3억 5천만 원 · 메모", "dept_opportunity": f"금액 12억 원 · {ontology.TERMS['expected_close_short']} {ui.short_date(SOON, date.today())} · 솔루션 1개"}


def test_dept_opportunity_memo_fill(db, settings, world):
    """본부 건에서 만든 영업기회의 메모 채우기 맞춤: 지식 사본 전부와 AI 지시문에 원본 칸의 글이 없다."""
    from app import cowork, opportunity_ai
    from app.ai import proposal_tasks, report_tasks
    from app.knowledge import KnowledgeMirror
    from app.models import Activity, Proposal, Report

    kim, d = world["kim"], world["dept"]
    marks = {k: f"표시{k}" for k in ("code", "dept", "team", "category", "status_raw", "owner", "client", "participation", "remark", "memo")}
    for k, v in marks.items():
        setattr(d, k, v)
    d.customer_id = world["cust"].id
    db.commit()
    kim.post("/opportunities", data=_fields(kim.get(_new(world, "dept_opportunity")).text, "/opportunities"), follow_redirects=False)
    [o] = _all(db)
    assert o.source_id == d.id and o.customer_id == world["cust"].id and o.memo == ""
    kim.post("/proposals", data={"customer_id": str(o.customer_id), "opportunity_id": str(o.id), "solution_ids": str(world["sol"].id)}, follow_redirects=False)
    kim.post("/activities", data={"title": "만남", "kind": "tapping", "date": date.today().isoformat(), "raw_text": "이야기", "customer_ids": str(o.customer_id),
                                  "opportunity_ids": str(o.id), "dept_opportunity_ids": str(d.id)}, follow_redirects=False)
    db.expire_all()
    p, act = db.scalars(select(Proposal)).one(), db.scalars(select(Activity)).one()
    assert p.opportunity_id == o.id and act.dept_opportunities == [d]
    p.directions, p.selected_index = [{"title": "방향", "summary": "", "reason": ""}], 0
    report = Report(unit="week", team_id=db.scalar(select(User.team_id).where(User.username == "kim")), period_start=date.today() - timedelta(days=3), period_end=date.today() + timedelta(days=3), status="planning")
    db.add(report)
    db.commit()
    mirror = KnowledgeMirror(settings.knowledge_dir)
    mirror.rebuild_all(db, settings.uploads_dir)
    read = {str(f.relative_to(settings.knowledge_dir)): f.read_text(encoding="utf-8") for f in settings.knowledge_dir.rglob("*") if f.is_file()}
    assert any("물류센터 구축" in x for x in read.values())
    read["분석"] = opportunity_ai.build_prompt(db, o, date.today())[0]
    read["방향"] = proposal_tasks.directions_prompt(db, p)
    read["구성안"] = "\n".join(str(v) for v in proposal_tasks._outline_values(db, p, p.directions[0]).values())
    read["보고"] = report_tasks._material_text(db, report)
    for obj in (o, o.customer, world["sol"], act):
        if cowork.target_code(obj) in cowork.TARGETS:
            read[f"대화 {type(obj).__name__}"] = str(cowork.build_context(db, mirror, db.merge(obj)))
        read[f"점검 {type(obj).__name__}"] = mirror.render_text(db.merge(obj))
    assert "물류센터 구축" in read["분석"] and "물류센터 구축" in read["대화 Opportunity"] and "물류센터 구축" in read["보고"]
    assert {(k, m) for k, text in read.items() for m in marks.values() if m in text} == set()


@pytest.mark.parametrize("kind", ["bid_notice", "dept_opportunity"])
def test_pressed_twice_or_by_two_in_a_team_makes_one(db, world, kind):
    kim, lee, url = world["kim"], world["lee"], _new(world, kind)
    first, second, mate = (_fields(c.get(url).text, "/opportunities") for c in (kim, kim, lee))
    a = kim.post("/opportunities", data=first, follow_redirects=False)
    again = kim.post("/opportunities", data=first, follow_redirects=False)
    [o] = _all(db)
    assert nloc(again) == nloc(a)
    for who, data in ((kim, second), (lee, mate)):
        assert nloc(who.post("/opportunities", data=data, follow_redirects=False)) == f"/opportunities/{o.id}?notice=opp_from_made"
    assert nloc(lee.get(url, follow_redirects=False)) == f"/opportunities/{o.id}?notice=opp_from_made" and len(_all(db)) == 1


def test_made_in_between_is_noticed_before_saving(app, db, world, monkeypatch):
    from app.routers import opportunities as router

    kim, bid = world["kim"], world["bid"]
    f = _fields(kim.get(_new(world, "bid_notice")).text, "/opportunities")
    lee_id = db.scalar(select(Opportunity.id)) or None
    assert lee_id is None

    def meanwhile(*a, **kw):
        with app.state.session_factory() as s:
            s.add(Opportunity(name="먼저 만든 건", customer_id=world["cust"].id, source_type="bid_notice", source_id=bid.id))
            s.commit()

    monkeypatch.setattr(router, "duplicate_warning", meanwhile)
    r = kim.post("/opportunities", data=f, follow_redirects=False)
    [o] = _all(db)
    assert o.name == "먼저 만든 건" and nloc(r) == f"/opportunities/{o.id}?notice=opp_from_made"


def test_other_team_is_neither_told_nor_stopped(db, world):
    kim, park, url = world["kim"], world["park"], _new(world, "bid_notice")
    f = _fields(kim.get(url).text, "/opportunities")
    kim.post("/opportunities", data={**f, "name": "비공개 건"}, follow_redirects=False)
    [theirs] = _all(db)
    for page in (park.get(f"/bids/{world['bid'].id}").text, park.get(url).text):
        assert "비공개" not in page and f"/opportunities/{theirs.id}" not in page
    r = park.post("/opportunities", data=_fields(park.get(url).text, "/opportunities"), follow_redirects=False)
    rows = _all(db)
    assert len(rows) == 2 and nloc(r) == f"/opportunities/{rows[1].id}?notice=opp_from_outside" and rows[1].source_id == world["bid"].id


@pytest.mark.parametrize("kind", ["bid_notice", "dept_opportunity"])
def test_same_name_stays_in_scope(db, world, kind):
    """채워 준 이름을 바꾸지 않고 그대로 저장해도 자기 보기 범위 안에서만 견준다."""
    kim, lee, park, url = world["kim"], world["lee"], world["park"], _new(world, kind)
    kim.post("/opportunities", data=_fields(kim.get(url).text, "/opportunities"), follow_redirects=False)
    [first] = _all(db)
    r = park.post("/opportunities", data=_fields(park.get(url).text, "/opportunities"), follow_redirects=False)
    rows = _all(db)
    assert r.status_code == 303 and nloc(r) == f"/opportunities/{rows[1].id}?notice=opp_from_outside"
    assert [o.name for o in rows] == [first.name] * 2 and rows[1].source_id == first.source_id
    same = lee.post("/opportunities", data={"name": first.name, "customer_id": str(first.customer_id)}, follow_redirects=False)
    assert same.status_code == 200 and f"/opportunities/{first.id}" in same.text and f"/opportunities/{rows[1].id}" not in same.text  # 같은 팀 것은 전처럼 묻는다


def test_same_name_on_edit_and_projects_stays_in_scope(db, world):
    kim, cust = world["kim"], str(world["cust"].id)
    park_id, lee_id = (db.scalar(select(User.id).where(User.username == n)) for n in ("park", "lee"))
    db.add_all([*(Opportunity(name=n, customer_id=world["cust"].id, owner_user_id=park_id, created_by_id=park_id) for n in ("겹치는 하나", "겹치는 둘")),
                *(Project(name=n, customer_id=world["cust"].id, created_by_id=park_id, team_id=db.get(User, park_id).team_id) for n in ("겹치는 하나", "겹치는 둘")),
                Opportunity(name="우리 이름", customer_id=world["cust"].id, owner_user_id=lee_id, created_by_id=lee_id),
                Project(name="우리 이름", customer_id=world["cust"].id, created_by_id=lee_id, team_id=db.get(User, lee_id).team_id)])
    db.commit()
    for path, model in (("/opportunities", Opportunity), ("/projects", Project)):
        assert kim.post(path, data={"name": f"처음 {path}", "customer_id": cust}, follow_redirects=False).status_code == 303
        made = db.scalar(select(model.id).where(model.name == f"처음 {path}"))
        data = _fields(kim.get(f"{path}/{made}/edit").text, f"{path}/{made}")
        asked = kim.post(f"{path}/{made}", data={**data, "name": "우리 이름"}, follow_redirects=False)
        assert asked.status_code == 200 and "우리 이름" in asked.text and "겹치는" not in asked.text, path  # 볼 수 있는 것은 전처럼 묻는다
        assert kim.post(f"{path}/{made}", data={**data, "name": "겹치는 하나"}, follow_redirects=False).status_code == 303, path
        assert kim.post(path, data={"name": "겹치는 둘", "customer_id": cust}, follow_redirects=False).status_code == 303, path
        db.expire_all()
        assert db.get(model, made).name == "겹치는 하나", path


def test_missing_number_makes_nothing_linked(db, world):
    kim = world["kim"]
    assert 'name="bid_notice_id"' not in kim.get("/opportunities/new?bid_notice_id=9999").text
    r = kim.post("/opportunities", data={"name": "건", "customer_id": str(world["cust"].id), "bid_notice_id": "9999"}, follow_redirects=False)
    assert r.status_code == 400 and opportunity_sources.GONE in r.text and _all(db) == []


def test_customer_is_chosen_by_a_person_when_unsure(db, world):
    """이름이 비슷한 고객만 있으면 고객 칸을 비워 두어 사람이 고르게 하고(고르지 않으면 저장하지 않는다), 고른 뒤에도 공고의 값으로 채운다."""
    kim, bid = world["kim"], world["bid"]
    bid.demand_agency = "다른 고객 지사"
    db.commit()
    page = kim.get(_new(world, "bid_notice")).text
    f = _fields(page, "/opportunities")
    assert f["customer_id"] == [""] and f["bid_notice_id"] == [str(bid.id)] and f["name"] == ["청사 조명 교체 공사"]
    assert kim.post("/opportunities", data=f, follow_redirects=False).status_code == 400 and _all(db) == []
    f = _fields(kim.get(f"{_new(world, 'bid_notice')}&customer_id={world['other'].id}").text, "/opportunities")
    assert f["customer_id"] == [str(world["other"].id)] and f["name"] == ["청사 조명 교체 공사"]


def test_bid_with_an_opportunity_is_kept_and_a_gone_one_is_said(db, world):
    kim, bid = world["kim"], world["bid"]
    db.add(Opportunity(name="건", customer_id=world["cust"].id, source_type="bid_notice", source_id=bid.id))
    db.add(BidNotice(no="N2", title="오래된 공고", closes_at=datetime(2026, 1, 1)))
    bid.closes_at = datetime(2026, 1, 1)
    db.commit()
    assert bids.purge(db, datetime(2027, 1, 1)) == 1
    db.commit()
    assert [n.no for n in db.scalars(select(BidNotice))] == ["N1"]
    db.delete(db.get(BidNotice, bid.id))
    db.commit()
    [o] = _all(db)
    page = kim.get(f"/opportunities/{o.id}")
    assert page.status_code == 200 and "지워진 기록" in page.text


def test_one_big_button_on_bid_and_dept_pages(db, world):
    """상세의 파란 버튼은 하나: 영업기회 만들기, 볼 수 있는 것이 이미 나왔으면 그리로 (2027-01-01)."""
    from tests.test_next_step_screens import _blue

    for kind, url in (("bid_notice", f"/bids/{world['bid'].id}"), ("dept_opportunity", f"/dept-opportunities/{world['dept'].id}")):
        assert _blue(world["kim"].get(url).text) == [("a", _new(world, kind))], url
        world["kim"].post("/opportunities", data=_fields(world["kim"].get(_new(world, kind)).text, "/opportunities"))
        made = _all(db)[-1]
        assert _blue(world["lee"].get(url).text) == [("a", f"/opportunities/{made.id}")], url
        assert _blue(world["park"].get(url).text) == [("a", _new(world, kind))], url  # 다른 팀에는 있다고 알리지 않는다
