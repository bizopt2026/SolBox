"""나온 곳 (2027-01-01, app/record_sources.py): 제안·프로젝트·사업 모델·계약이 어느 기록의 "만들기"에서 시작됐는지. 이름은 모두 지어낸 것이다."""
import json
import re

import pytest

from app import bm_plan, cowork, merge, record_sources as rs
from app.knowledge import KnowledgeMirror
from app.models import AIJob, BM, Contract, Customer, CustomerNeed, Initiative, Opportunity, Partner, Project, Proposal, Solution
from tests.test_contract_upload import ANSWER, _run, _upload
from tests.test_contract_upload import _world as _upload_world
from tests.test_team_visibility import _login, _world


def _text(html):
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _line(page):
    """화면의 "나온 곳" 줄들 (한 화면에 하나뿐이어야 한다)."""
    found = re.findall(r"<dt>나온 곳</dt>\s*<dd>(.*?)</dd>", page, re.S)
    assert len(found) == 1, found
    return found[0]


def _said(page):
    return _text(_line(page))


def _hidden(page):
    m = re.search(r'name="from_source" value="([^"]*)"', page)
    return m[1] if m else ""


@pytest.fixture
def base(db):
    c, other, p, s = Customer(name="가나시"), Customer(name="다라시"), Partner(name="협력사"), Solution(name="태양광")
    db.add_all([c, other, p, s])
    db.flush()
    o, pr = Opportunity(name="주차장 태양광", customer_id=c.id, stage="negotiating"), Project(name="주차장 구축", customer_id=c.id)
    ini, n = Initiative(title="새 사업 찾기"), CustomerNeed(customer_id=c.id, content="그늘이 필요해요")
    db.add_all([o, pr, ini, n])
    db.commit()
    return {"customer": c, "other": other, "partner": p, "solution": s, "opportunity": o, "project": pr, "initiative": ini, "need": n}


def _where(obj):
    return obj.source_type, obj.source_id


def _propose(me, db, url, **data):
    page = me.get(url).text
    r = me.post("/proposals", data={"from_source": _hidden(page), **data}, follow_redirects=False)
    assert r.status_code == 303, _text(r.text)[:300]
    return db.query(Proposal).order_by(Proposal.id.desc()).first()


# ---- 저절로 남는다 ----

@pytest.mark.parametrize("code", ["opportunity", "project", "customer", "solution"])
def test_proposal_keeps_the_record_it_was_made_from(user_client, db, base, code):
    row = base[code]
    p = _propose(user_client, db, f"/proposals/new?{code}_id={row.id}", customer_id=base["customer"].id, **({f"{code}_id": row.id} if code != "customer" else {}))
    assert _where(p) == (code, row.id)
    line = _line(user_client.get(f"/proposals/{p.id}").text)
    assert row.name in line and f'href="/{ {"opportunity": "opportunities"}.get(code, code + "s") }/{row.id}"' in line


def test_the_nearest_record_wins(user_client, db, base):
    page = user_client.get(f"/proposals/new?customer_id={base['customer'].id}&opportunity_id={base['opportunity'].id}&solution_id={base['solution'].id}").text
    assert _hidden(page) == f"opportunity:{base['opportunity'].id}"


def test_nothing_is_asked_and_plain_making_is_direct(user_client, db, base):
    page = user_client.get("/proposals/new").text
    assert "from_source" not in page and "나온 곳" not in page
    p = _propose(user_client, db, "/proposals/new", customer_id=base["customer"].id, opportunity_id=base["opportunity"].id)
    assert _where(p) == ("manual", None) and _said(user_client.get(f"/proposals/{p.id}").text) == "직접 입력"


def test_changing_the_record_in_the_form_makes_it_direct(user_client, db, base):
    """고객 화면에서 왔지만 다른 고객으로 바꿔 저장했으면 그 고객에서 나온 것이 아니다."""
    p = _propose(user_client, db, f"/proposals/new?customer_id={base['customer'].id}", customer_id=base["other"].id)
    assert _where(p) == ("manual", None)


def test_group_proposal_from_a_solution(user_client, db, base):
    url = f"/proposals/new?solution_id={base['solution'].id}"
    p = _propose(user_client, db, url, target_kind="group", group_name="전국 지자체", solution_id=base["solution"].id)
    assert _where(p) == ("solution", base["solution"].id)
    p = _propose(user_client, db, f"/proposals/new?customer_id={base['customer'].id}", target_kind="group", group_name="전국 학교", customer_id=base["customer"].id)
    assert _where(p) == ("manual", None)


def test_project_from_a_customer_and_from_a_win(user_client, db, base):
    c, o = base["customer"], base["opportunity"]
    page = user_client.get(f"/projects/new?customer_id={c.id}").text
    user_client.post("/projects", data={"name": "새 프로젝트", "customer_id": c.id, "from_source": _hidden(page)})
    made = db.query(Project).filter_by(name="새 프로젝트").one()
    assert _where(made) == ("customer", c.id) and _said(user_client.get(f"/projects/{made.id}").text) == "고객 가나시"
    user_client.post(f"/opportunities/{o.id}/close", data={"stage": "won", "reason": "other", "project_offer": "1", "make_project": "1", "project_name": "수주 프로젝트"})
    won = db.query(Project).filter_by(name="수주 프로젝트").one()
    assert _where(won) == ("opportunity", o.id) and "주차장 태양광" in _line(user_client.get(f"/projects/{won.id}").text)


def test_error_page_keeps_where_it_came_from(user_client, db, base):
    c = base["customer"]
    r = user_client.post("/projects", data={"name": "", "customer_id": c.id, "from_source": f"customer:{c.id}"})
    assert r.status_code == 400 and _hidden(r.text) == f"customer:{c.id}"
    r = user_client.post("/contracts", data={"name": "", "party": f"customer:{c.id}", "from_source": f"customer:{c.id}"})
    assert r.status_code == 400 and _hidden(r.text) == f"customer:{c.id}"
    r = user_client.post("/bm-lab", data={"name": "", "initiative_id": base["initiative"].id, "from_source": f"initiative:{base['initiative'].id}"})
    assert r.status_code == 400 and _hidden(r.text) == f"initiative:{base['initiative'].id}"


def test_business_model_from_an_initiative_or_a_need(user_client, db, base):
    ini, n = base["initiative"], base["need"]
    page = user_client.get(f"/bm-lab/new?initiative_id={ini.id}").text
    narrowed = user_client.get("/bm-lab/new", params={"name": "새 사업", "initiative_id": ini.id, "from_source": _hidden(page)}).text  # "분야로 좁혀 보기"
    user_client.post("/bm-lab", data={"name": "새 사업", "initiative_id": ini.id, "from_source": _hidden(narrowed)})
    bm = db.query(BM).filter_by(name="새 사업").one()
    assert _where(bm) == ("initiative", ini.id) and _said(user_client.get(f"/bms/{bm.id}").text) == "과제 새 사업 찾기"
    page = user_client.get(f"/bm-lab/new?need_id={n.id}").text
    user_client.post("/bm-lab", data={"name": "니즈 사업", "need_ids": [n.id], "from_source": _hidden(page)})
    assert _where(db.query(BM).filter_by(name="니즈 사업").one()) == ("customer_need", n.id)
    user_client.post("/bms", data={"name": "적은 모델"})
    plain = db.query(BM).filter_by(name="적은 모델").one()
    assert _where(plain) == ("manual", None) and _said(user_client.get(f"/bms/{plain.id}").text) == "직접 입력"


@pytest.mark.parametrize("code,links", [("opportunity", "opportunity_ids"), ("project", "project_ids"), ("customer", None), ("partner", None)])
def test_contract_keeps_the_record_it_was_made_from(user_client, db, base, code, links):
    row = base[code]
    page = user_client.get(f"/contracts/new?{code}_id={row.id}").text
    party = f"partner:{row.id}" if code == "partner" else f"customer:{base['customer'].id}"
    user_client.post("/contracts", data={"name": "물품 계약", "party": party, "status": "reviewing", "from_source": _hidden(page), **({links: row.id} if links else {})})
    k = db.query(Contract).one()
    assert _where(k) == (code, row.id) and row.name in _line(user_client.get(f"/contracts/{k.id}").text)


@pytest.mark.parametrize("linked", [True, False])
def test_uploaded_contract_says_so(app, user_client, db, settings, fake_claude, linked):
    c, o = _upload_world(db)
    _upload(user_client, o) if linked else user_client.post("/contracts/upload", files={"file": ("계약서.txt", "물품 공급 계약서".encode(), "text/plain")})
    job = db.query(AIJob).one()
    fake_claude.set(mode="ok", result=json.dumps(ANSWER, ensure_ascii=False))
    assert _run(app, settings)
    page = user_client.get(f"/contracts/draft/{job.id}").text
    user_client.post("/contracts", data={"draft_job": job.id, "name": "공급 계약", "party": f"customer:{c.id}", "status": "signed", "opportunity_ids": [o.id] if linked else [], "from_source": _hidden(page)})
    k = db.query(Contract).one()
    assert _where(k) == (("opportunity", o.id) if linked else ("upload", None))
    assert _said(user_client.get(f"/contracts/{k.id}").text) == (f"영업기회 {o.name}" if linked else "계약서 올리기")


# ---- 옛 건은 모름 ----

def test_old_records_say_unknown_and_stay_unknown(user_client, db, base):
    c, o = base["customer"], base["opportunity"]
    rows = {"proposals": Proposal(customer_id=c.id, opportunity_id=o.id), "projects": base["project"], "bms": BM(name="옛 모델"), "contracts": Contract(name="옛 계약", customer_id=c.id)}
    db.add_all(rows.values())
    db.commit()
    for path, row in rows.items():
        assert _where(row) == (None, None) and _said(user_client.get(f"/{path}/{row.id}").text) == "모름", path
    user_client.post(f"/projects/{base['project'].id}", data={"name": "고친 이름", "customer_id": c.id})
    db.expire_all()
    assert base["project"].name == "고친 이름" and _where(base["project"]) == (None, None)  # 고쳐도 추측해 채우지 않는다


# ---- 보는 사람마다 다시 확인 ----

@pytest.fixture
def teams(app, db):
    """B팀 제안에서 나온 사업 모델 (모두가 보는 기록)과, B팀 영업기회에서 나온 A팀 기록."""
    w = _world(app, db)
    b = w["B"]
    w["bm"] = BM(name="공용모델", source_type="proposal", source_id=b["proposal"].id, kind="new", dev_stage="idea", created_by_id=w["kim"].id)
    w["proj"] = Project(name="A팀새프로젝트", customer_id=w["cust"].id, created_by_id=w["kim"].id, **rs.of(b["opportunity"]))
    db.add_all([w["bm"], w["proj"]])
    db.commit()
    return w


def test_hidden_source_has_no_name_kind_or_link(app, db, teams):
    kim, park = _login(app, "kim"), _login(app, "park")
    bm = teams["bm"]
    page = kim.get(f"/bms/{bm.id}").text
    assert _line(page) == '<span class="muted">다른 팀의 기록</span>'
    for url in (f"/bms/{bm.id}", f"/bms/{bm.id}/edit", "/bms?kind=all", "/bm-lab", "/search?q=공용모델", "/search?q=B팀제안", f"/projects/{teams['proj'].id}", "/projects"):
        seen = kim.get(url).text
        assert "B팀제안<" not in seen and f"/proposals/{teams['B']['proposal'].id}\"" not in seen and "B팀기회" not in seen, url
    redrawn = kim.post(f"/bms/{bm.id}/ideas/99/apply")  # 오류로 다시 그린 화면도 같은 범위다
    assert redrawn.status_code == 400 and _line(redrawn.text) == '<span class="muted">다른 팀의 기록</span>'
    line = _line(park.get(f"/bms/{bm.id}").text)
    assert "B팀제안" in line and f'href="/proposals/{teams["B"]["proposal"].id}"' in line


def test_a_number_i_cannot_see_is_not_kept(app, db, teams):
    kim, o, c = _login(app, "kim"), teams["B"]["opportunity"], teams["cust"]
    assert _hidden(kim.get(f"/contracts/new?opportunity_id={o.id}").text) == ""
    kim.post("/contracts", data={"name": "계약", "party": f"customer:{c.id}", "status": "reviewing", "opportunity_ids": [o.id], "from_source": f"opportunity:{o.id}"})
    assert _where(db.query(Contract).one()) == ("manual", None)


@pytest.mark.parametrize("raw", ["", "opportunity", "opportunity:", "opportunity:0", "opportunity:-1", "opportunity:99999999999999999999", "user:1", "manual:1", "upload:3", "<b>:1", ":"])
def test_strange_values_are_direct(user_client, db, base, raw):
    user_client.post("/projects", data={"name": "이상한 값", "customer_id": base["customer"].id, "from_source": raw})
    assert _where(db.query(Project).filter_by(name="이상한 값").one()) == ("manual", None)


def test_nothing_of_the_source_reaches_the_ai_or_the_copies(app, db, teams, tmp_path):
    bm, m = teams["bm"], KnowledgeMirror(tmp_path / "k")
    k = Contract(name="비밀계약이름", customer_id=teams["cust"].id, **rs.of(teams["B"]["opportunity"]))
    db.add(k)
    db.flush()
    teams["proj"].source_type, teams["proj"].source_id = "proposal", teams["B"]["proposal"].id
    db.commit()
    told = [m.render_text(bm), m.render_text(teams["proj"]), json.dumps(bm_plan.prompt_values(db, bm), ensure_ascii=False, default=str),
            cowork.build_context(db, m, bm).record]
    for text in told:
        assert "나온 곳" not in text and "B팀제안" not in text and "비밀계약이름" not in text and "source_type" not in text


# ---- 지우기와 합치기 ----

def test_deleting_the_source_clears_the_number(app, user_client, db, base):
    c, o = base["customer"], base["opportunity"]
    p = Project(name="남는 프로젝트", customer_id=c.id, **rs.of(o))
    db.add(p)
    db.commit()
    before = p.updated_at, p.updated_by_id
    db.delete(o)
    db.commit()
    db.expire_all()
    assert _where(p) == ("opportunity", None) and (p.updated_at, p.updated_by_id) == before
    assert _said(user_client.get(f"/projects/{p.id}").text) == "지워진 기록"


def test_a_deleted_source_says_the_same_to_everyone(app, db, teams):
    """무엇이 지워졌는지(종류)도 말하지 않고, 보는 사람에 따라 다르지 않다. 번호가 남은 채 지워진 것(옛 코드)도 같다."""
    from tests.conftest import make_user

    make_user(db, "boss", role="admin")
    bm, proj = teams["bm"], teams["proj"]
    for number in (9999, None):
        bm.source_id, proj.source_type, proj.source_id = number, "customer", number
        db.commit()
        for who in ("boss", "kim", "park"):
            assert _line(_login(app, who).get(f"/bms/{bm.id}").text) == '<span class="muted">지워진 기록</span>'
        assert _line(_login(app, "kim").get(f"/projects/{proj.id}").text) == '<span class="muted">지워진 기록</span>'


def test_a_newer_record_with_the_old_number_is_not_the_source(app, db, base):
    """지운 번호를 새 기록이 물려받아도 (옛 코드로 지운 뒤) 엉뚱한 이름을 보이지 않는다."""
    from datetime import timedelta

    from tests.conftest import make_user

    make_user(db, "boss", role="admin")
    o = base["opportunity"]
    p = Project(name="먼저 만든 프로젝트", customer_id=base["customer"].id, **rs.of(o))
    db.add(p)
    db.commit()
    o.created_at = p.created_at + timedelta(hours=1)
    db.commit()
    assert _said(_login(app, "boss").get(f"/projects/{p.id}").text) == "지워진 기록"


def test_merging_customers_moves_the_number(db, base, settings):
    from tests.conftest import make_user

    keep, gone, admin = base["customer"], base["other"], make_user(db, "boss", role="admin")
    p = Project(name="옮길 프로젝트", customer_id=gone.id, **rs.of(gone))
    bm = BM(name="그대로", source_type="partner", source_id=gone.id)  # 번호만 같은 다른 종류는 건드리지 않는다
    db.add_all([p, bm])
    db.commit()
    was = gone.id
    merge.execute(db, "customer", keep.id, gone.id, admin, settings)
    db.expire_all()
    assert _where(p) == ("customer", keep.id) and _where(bm) == ("partner", was)


def test_the_same_name_is_not_said_twice_at_the_top(user_client, db, base):
    """고객에서 만든 프로젝트는 핵심 정보에 고객이 이미 있으므로, 나온 곳은 "기록 정보"에만 둔다. 영업기회에서 만든 것은 핵심 정보에 보인다."""
    c, o = base["customer"], base["opportunity"]
    a, b = Project(name="고객에서", customer_id=c.id, **rs.of(c)), Project(name="수주에서", customer_id=c.id, **rs.of(o))
    db.add_all([a, b])
    db.commit()
    for p, top in ((a, False), (b, True)):
        page = user_client.get(f"/projects/{p.id}").text
        _line(page)
        assert (page.index("<dt>나온 곳</dt>") < page.index('id="more"')) is top


def test_every_source_has_a_page_and_a_name(db, base):
    from app import ontology

    assert set(rs.PARAMS.values()) <= set(rs.SOURCES)
    for code, model in rs.SOURCES.items():
        assert ontology.TYPES[code].model is model and ontology.detail_url(code, 1)
    for model, code in ((Proposal, "proposal"), (Project, "project"), (BM, "bm"), (Contract, "contract")):
        assert model in rs.MODELS and ontology.prop(code, "source") == "나온 곳" == ontology.prop("opportunity", "source")
        assert all(model.__table__.c[n].nullable and model.__table__.c[n].default is None for n in ("source_type", "source_id"))


def test_the_new_columns_stay_out_of_the_change_history():
    """이력의 칸 이름은 85번 코드도 이름표를 찾는다. 새 칸은 이력에 적지 않는다."""
    from app import ontology

    lists = {n: v for n, v in vars(ontology).items() if n.endswith("TRACKED_FIELDS")}
    assert lists and all("source_type" not in v and "source_id" not in v for v in lists.values())
