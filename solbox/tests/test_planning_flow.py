"""사업기획 업무 절차 재편 (2026-12-02): 메뉴(사업기획 = 사업 방향 → 과제 → 신규 사업, 소스 › 사업 모델),
과제 ↔ 신규 사업 연결(R55), AI 기획 재료의 사업 방향·과제, 신규 사업의 방향 정렬 점검."""
import json
import re

from sqlalchemy import select

from app import alignment, bm_plan, ontology
from app.ai.queue import process_next
from app.models import BM, AIJob, Initiative, Solution, Strategy
from tests.conftest import nloc


def _run(app, settings):
    return process_next(app.state.session_factory, app.state.runner, settings)


def _tok(page):
    return re.search(r'name="_tok" value="([^"]+)"', page).group(1)


def _rev(page):
    return re.search(r'name="_rev" value="([^"]+)"', page).group(1)


def _crumbs(html):
    nav = re.search(r'<nav class="breadcrumb" aria-label="경로">(.*?)</nav>', html, re.S).group(1)
    return " › ".join(x.strip() for x in re.sub(r"<[^>]+>", "\n", nav).split("\n") if x.strip() and x.strip() != "›")


def _current(html):
    side = re.search(r'<aside class="side".*?</aside>', html, re.S).group(0)
    return re.findall(r'<a href="([^"]+)" aria-current="page"', side)


# ---- 메뉴 ----

def test_menu_groups_follow_the_planning_flow():
    groups = {g.code: [i.path for i in g.items] for g in ontology.nav_groups()}
    assert list(groups) == ["today", "sales", "source", "prep", "planning"]  # 매일 쓰는 것과 영업이 먼저, 접는 묶음이 아래 (모양 규칙 7-1, 2027-01-01)
    assert groups["planning"] == ["strategies", "initiatives", "goals"]  # 신규 사업은 사업 모델 메뉴 안의 탭 (4차 개선)
    assert groups["source"] == ["needs", "bids", "dept-opportunities", "research"] and groups["prep"] == ["solutions", "partners", "bms"]
    assert ontology.TYPES["bm"].nav == "사업 모델" and ontology.BM_KINDS["existing"] == "사업 모델"


def test_bm_pages_follow_their_kind_in_crumbs_and_side_menu(user_client, db):
    new, model = BM(name="개발 BM", kind="new", dev_stage="idea"), BM(name="운영 BM", op_status="running")
    db.add_all([new, model]); db.commit()
    page = user_client.get(f"/bms/{new.id}").text
    assert _crumbs(page) == "솔루션 준비 › 사업 모델 › 신규 사업 › 개발 BM" and _current(page) == ["/bms"]  # 신규 사업은 사업 모델 메뉴 안 (4차 개선)
    page = user_client.get(f"/bms/{model.id}").text
    assert _crumbs(page) == "솔루션 준비 › 사업 모델 › 운영 BM" and _current(page) == ["/bms"]
    assert _current(user_client.get(f"/bms/{new.id}/edit").text) == ["/bms"]
    assert _current(user_client.get("/bms/new?kind=new").text) == ["/bms"]
    assert _crumbs(user_client.get("/strategies/new").text).startswith("사업기획 › 사업 방향")
    assert _crumbs(user_client.get("/initiatives/new").text).startswith("사업기획 › 과제")


# ---- R55 과제 → 신규 사업 ----

def test_initiative_form_links_new_bms_and_keeps_already_linked_models(user_client, db):
    new, model, other = BM(name="개발 BM", kind="new"), BM(name="운영 BM"), BM(name="다른 운영 BM")
    db.add_all([new, model, other]); db.commit()
    form = user_client.get("/initiatives/new").text
    assert "개발 BM" in form and "운영 BM" not in form, "신규 사업만 새로 고른다"
    r = user_client.post("/initiatives", data={"_tok": _tok(form), "title": "신사업 검토", "bm_ids": [str(new.id)]}, follow_redirects=False)
    item = db.scalars(select(Initiative)).one()
    assert nloc(r).startswith(f"/initiatives/{item.id}") and [b.id for b in item.bms] == [new.id]
    # 사업 모델로 옮겨도 연결은 남고, 수정 폼에서도 계속 보인다
    new.kind = ontology.BM_KIND_EXISTING
    db.commit()
    edit = user_client.get(f"/initiatives/{item.id}/edit").text
    assert "개발 BM" in edit and "다른 운영 BM" not in edit
    detail = user_client.get(f"/initiatives/{item.id}").text
    assert "기획한 신규 사업" in detail and f'href="/bms/{new.id}"' in detail
    assert "기획한 과제" in user_client.get(f"/bms/{new.id}").text
    # 목록 걸러 보기·미리 채우기
    assert "신사업 검토" in user_client.get(f"/initiatives?bm_id={new.id}").text
    pre = user_client.get(f"/initiatives/new?bm_id={new.id}").text
    assert re.search(rf'name="bm_ids" value="{new.id}"[^>]*checked', pre)


def test_plan_from_initiative_links_bm_and_feeds_strategy_and_initiative_to_ai(app, user_client, db, settings, fake_claude):
    s = Strategy(title="공공 에너지 우선", status="agreed", consensus="지자체·공공기관 우선")
    sol = Solution(name="지붕 태양광", summary="공장 지붕 발전")
    db.add_all([s, sol]); db.flush()
    item = Initiative(title="공공 건물 패키지 검토", description="학교·청사 지붕을 묶어 보자", strategy_id=s.id)
    db.add(item); db.commit()
    detail = user_client.get(f"/initiatives/{item.id}").text
    assert f'/bm-lab/new?initiative_id={item.id}' in detail and "+ 신규 사업 기획" in detail
    form = user_client.get(f"/bm-lab/new?initiative_id={item.id}").text
    assert "공공 건물 패키지 검토" in form and 'name="initiative_id"' in form and "공공 에너지 우선" in form
    r = user_client.post("/bm-lab", data={"_tok": _tok(form), "name": "공공 지붕 패키지", "initiative_id": str(item.id)}, follow_redirects=False)
    b = db.scalars(select(BM).where(BM.name == "공공 지붕 패키지")).one()
    assert nloc(r).startswith(f"/bms/{b.id}") and [i.id for i in b.initiatives] == [item.id]
    assert (settings.knowledge_dir / f"initiatives/{item.id}.md").read_text(encoding="utf-8").count("공공 지붕 패키지") == 1
    fake_claude.set(mode="ok", result=json.dumps({"ideas": [{"name": "공공 지붕 투자형", "solution_ids": [sol.id], "business_type": "invest"}]}))
    assert _run(app, settings)
    sent = fake_claude.calls()[-1]["stdin"]
    assert "지자체·공공기관 우선" in sent and "학교·청사 지붕을 묶어 보자" in sent and "(사업 방향: 공공 에너지 우선)" in sent
    # 없는 과제 번호는 버린다
    form = user_client.get("/bm-lab/new?initiative_id=99999").text
    assert 'name="initiative_id"' not in form
    user_client.post("/bm-lab", data={"_tok": _tok(form), "name": "과제 없는 기획", "initiative_id": "99999"})
    assert db.scalars(select(BM).where(BM.name == "과제 없는 기획")).one().initiatives == []


def test_prompt_without_strategy_or_initiative_says_so(db):
    b = BM(name="혼자 기획", kind="new"); db.add(b); db.commit()
    v = bm_plan.prompt_values(db, b)
    assert v["strategies"] == "(합의된 사업 방향이 없습니다)" and v["initiatives"] == "(이 기획을 낸 과제가 없습니다)"


def test_deleting_either_side_only_cuts_the_link(admin_client, db):
    user_client = admin_client
    b, b2 = BM(name="지울 BM", kind="new"), BM(name="남을 BM", kind="new")
    item = Initiative(title="남을 과제")
    item.bms = [b, b2]
    db.add(item); db.commit()
    ids = (b.id, b2.id, item.id)
    assert "과제" in user_client.get(f"/bms/{b.id}/delete").text
    user_client.post(f"/bms/{ids[0]}/delete")
    db.expire_all()
    assert [x.id for x in db.get(Initiative, ids[2]).bms] == [ids[1]]
    user_client.post(f"/initiatives/{ids[2]}/delete")
    db.expire_all()
    assert db.get(BM, ids[1]) is not None and db.get(BM, ids[1]).initiatives == []


# ---- 신규 사업의 정렬 점검 ----

def test_new_bm_is_alignment_target_only_until_moved_or_dropped():
    assert alignment.is_target(BM(kind="new", dev_stage="idea"))
    assert not alignment.is_target(BM(kind="new", dev_stage="dropped"))
    assert not alignment.is_target(BM(kind="existing"))
    assert "bm" in ontology.ALIGNMENT_TARGETS and alignment.MODELS["bm"] is BM


def test_saving_new_bm_queues_check_and_card_shows(user_client, db, worker_on):
    db.add(Strategy(title="공공 우선", status="agreed", consensus="공공기관 우선")); db.commit()
    form = user_client.get("/bms/new?kind=new").text
    user_client.post("/bms", data={"_tok": _tok(form), "name": "공공 패키지", "kind": "new", "dev_stage": "idea"})
    b = db.scalars(select(BM)).one()
    jobs = db.scalars(select(AIJob).where(AIJob.kind == "alignment_check")).all()
    assert [j.input for j in jobs] == [{"target_type": "bm", "target_id": b.id}]
    page = user_client.get(f"/bms/{b.id}").text
    assert "사업 방향과 맞는지" in page and "점검 대기 중" in page
    # 개발 단계를 바꾸면 (대기 작업이 있으니) 더 넣지 않는다, 사업 모델에는 카드가 없다
    user_client.post(f"/bms/{b.id}/stage", data={"stage": "review"})
    assert len(db.scalars(select(AIJob).where(AIJob.kind == "alignment_check")).all()) == 1
    model = BM(name="운영 BM"); db.add(model); db.commit()
    assert "사업 방향과 맞는지" not in user_client.get(f"/bms/{model.id}").text
    edit = user_client.get(f"/bms/{model.id}/edit").text
    user_client.post(f"/bms/{model.id}", data={"_rev": _rev(edit), "name": "운영 BM", "summary": "", "target_customers": "", "revenue_model": "", "memo": ""})
    assert len(db.scalars(select(AIJob).where(AIJob.kind == "alignment_check")).all()) == 1, "사업 모델은 점검하지 않는다"


# ---- BM 변경 이력 (구분·개발 단계·운영 상태, 2026-12-02) ----

def _changes(db, bm_id):
    from app.models import BMChange

    db.expire_all()
    return [(c.field, c.old_value, c.new_value) for c in db.scalars(select(BMChange).where(BMChange.bm_id == bm_id).order_by(BMChange.id))]


def test_bm_history_records_stage_and_launch_with_who(user_client, db):
    form = user_client.get("/bms/new?kind=new").text
    user_client.post("/bms", data={"_tok": _tok(form), "name": "이력 BM", "kind": "new", "dev_stage": "idea"})
    b = db.scalars(select(BM).where(BM.name == "이력 BM")).one()
    assert _changes(db, b.id) == [("kind", "", "new"), ("dev_stage", "", "idea")]
    user_client.post(f"/bms/{b.id}/stage", data={"stage": "launch"})
    user_client.post(f"/bms/{b.id}/stage", data={"stage": "launch"})  # 같은 값은 남기지 않는다
    user_client.post(f"/bms/{b.id}/launch")
    assert _changes(db, b.id)[2:] == [("dev_stage", "idea", "launch"), ("kind", "new", "existing"), ("op_status", "", "running")]
    from app.models import BMChange, User

    kim = db.scalars(select(User).where(User.username == "kim")).one()
    assert {c.changed_by_id for c in db.scalars(select(BMChange))} == {kim.id}
    page = user_client.get(f"/bms/{b.id}").text
    card = page.split('id="h-hist"')[1].split("</section>")[0]
    assert "변경 이력" in page and "구분" in card and "신규 사업" in card and "사업 모델" in card and "사업화" in card and "운영 중" in card
    # 이름·메모 같은 다른 칸은 남기지 않는다
    edit = user_client.get(f"/bms/{b.id}/edit").text
    user_client.post(f"/bms/{b.id}", data={"_rev": _rev(edit), "name": "이력 BM 2", "summary": "x", "target_customers": "", "revenue_model": "", "memo": "",
                                            "op_status": "expanding"})
    assert _changes(db, b.id)[-1] == ("op_status", "running", "expanding") and len(_changes(db, b.id)) == 6


def test_bm_history_goes_with_the_bm(admin_client, db):
    from app.models import BMChange

    b = BM(name="지울 BM", kind="new", dev_stage="idea"); db.add(b); db.commit()
    bid = b.id
    assert len(_changes(db, bid)) == 2
    assert "변경 이력" in admin_client.get(f"/bms/{bid}/delete").text
    admin_client.post(f"/bms/{bid}/delete")
    db.expire_all()
    assert db.scalars(select(BMChange)).all() == []


def _plan_from(user_client, ini, name):
    tok = _tok(user_client.get(f"/bm-lab/new?initiative_id={ini.id}").text)
    r = user_client.post("/bm-lab", data={"_tok": tok, "name": name, "initiative_id": str(ini.id)}, follow_redirects=False)
    assert r.status_code == 303
    return int(r.headers["location"].split("/bms/")[1].split("?")[0])


def test_planning_from_initiative_changes_its_rev_so_stale_edit_keeps_link(user_client, db):
    """과제 수정 폼을 열어 둔 사이 과제에서 신규 사업을 만들면, 옛 폼 저장이 새 연결을 말없이 지우지 않는다 (클로즈 테스트 2026-12-02)."""
    from app.guards import rev_of
    ini = Initiative(title="과제1")
    db.add(ini)
    db.commit()
    stale = rev_of(ini)
    _plan_from(user_client, ini, "새 BM")
    db.expire_all()
    ini = db.get(Initiative, ini.id)
    assert rev_of(ini) != stale
    r = user_client.post(f"/initiatives/{ini.id}", data={"_rev": stale, "title": "과제1"}, follow_redirects=False)
    assert r.status_code == 409
    db.expire_all()
    assert [b.name for b in db.get(Initiative, ini.id).bms] == ["새 BM"]


def test_bm_write_resyncs_linked_initiative_copy(user_client, admin_client, db, settings):
    """신규 사업 이름을 바꾸거나 지우면 이어진 과제 사본의 "## 연결" 도 따라간다 (클로즈 테스트 2026-12-02)."""
    ini = Initiative(title="과제1")
    db.add(ini)
    db.commit()
    bm_id = _plan_from(user_client, ini, "고유한신규사업")
    copy = next(p for p in settings.knowledge_dir.rglob("*.md") if "과제1" in p.read_text(encoding="utf-8") and "initiative" in str(p))
    assert "고유한신규사업" in copy.read_text(encoding="utf-8")
    r = admin_client.post(f"/bms/{bm_id}/delete", follow_redirects=False)
    assert r.status_code == 303
    assert "고유한신규사업" not in copy.read_text(encoding="utf-8")
