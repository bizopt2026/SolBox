"""리서치 자료 (사용자 결정 2026-12-31, app/candidates.py): 솔루션과 나누기, 옮기기·되돌리기, 연결·자료·대화가 남는지, 집계에서 빠지는지."""
import re
import sqlite3
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import joinedload, lazyload, selectinload, subqueryload

from app import candidates, dept_opp_stats, dept_opps, goals, ontology, relations, solution_fields
from app.knowledge import KnowledgeMirror
from app.models import (
    BM, Activity, AIMessage, AIThread, Customer, DeptOpportunity, DeptOpportunityImport, DeptOppSolution, Initiative, Opportunity, Partner, Proposal,
    ResearchReport, Solution, SolutionChange, SolutionField, SolutionFile, User,
)
from app.proposals import candidate_solutions, keywords_by_customer
from tests.test_research_pages import finished_run

LABEL = ontology.CANDIDATE_PLACES["candidate"]
TARGETS = ontology.GOAL_TARGETS[2027]


def make(db, name="가상 조사 솔루션", *, stage="intake", origin="research", **kw):
    s = Solution(name=name, stage=stage, origin_type=origin, origin_id=kw.pop("origin_id", 999 if origin == "research" else None), **kw)
    db.add(s)
    db.commit()
    return s


def linked_world(db):
    """리서치에서 등록했고 여러 기록에 이어진 솔루션 하나, 아무 데도 이어지지 않은 것 하나, 직접 만든 솔루션 하나."""
    partner, customer = Partner(name="가상파트너"), Customer(name="가상고객")
    field = SolutionField(name="가상분야", sort_order=99, active=True)
    db.add_all([partner, customer, field])
    db.commit()
    used = make(db, "이어진 조사품", stage="boxed", partner_id=partner.id, field_id=field.id, summary="요약", description="본문")
    free = make(db, "홀로 조사품", stage="hold")
    plain = make(db, "직접 만든 것", origin="manual", partner_id=partner.id, field_id=field.id)
    opp = Opportunity(name="가상영업", customer_id=customer.id, solutions=[used, plain])
    act = Activity(title="가상회의", date=date.today(), raw_text="메모", solutions=[used], customers=[customer])
    bm = BM(name="가상모델", solutions=[used])
    ini = Initiative(title="가상과제", solutions=[used])
    prop = Proposal(title="가상제안", customer_id=customer.id, solutions=[used], extra_solution_ids=[used.id],
                    directions=[{"title": "방향", "solutions": [{"solution_id": used.id, "name": used.name, "role": "핵심"}]}], selected_index=0)
    dept = DeptOpportunity(code="GA-1", name="가상본부건", status_bucket="open", active=True, amount=100)
    db.add_all([opp, act, bm, ini, prop, dept])
    db.commit()
    dept.candidates.append(DeptOppSolution(solution_id=used.id, reason="이유"))
    thread = AIThread(target_type="solution", target_id=used.id, title="가상대화")
    f = SolutionFile(solution_id=used.id, original_name="가상자료.txt", stored_name="1.txt", kind="related", size=1)
    db.add_all([thread, f])
    db.commit()
    db.add(AIMessage(thread_id=thread.id, role="user", content="안녕"))
    db.commit()
    return {"used": used, "free": free, "plain": plain, "opp": opp, "act": act, "bm": bm, "ini": ini, "prop": prop, "dept": dept, "thread": thread,
            "file": f, "partner": partner, "customer": customer, "field": field}


LINK_TABLES = ("activity_solutions", "proposal_solutions", "bm_solutions", "opportunity_solutions", "initiative_solutions", "dept_opportunity_solutions",
               "solution_files", "ai_threads", "ai_messages", "solution_business_types", "proposals")


def snapshot(settings):
    """옮기기 앞뒤로 같아야 하는 것: 연결 표·자료·대화·제안 건의 모든 줄, 솔루션 표는 구분 칸을 뺀 모든 칸."""
    con = sqlite3.connect(settings.db_path)
    try:
        out = {t: sorted(map(repr, con.execute(f"SELECT * FROM {t}"))) for t in LINK_TABLES}
        cols = [r[1] for r in con.execute("PRAGMA table_info(solutions)") if r[1] != "candidate_since"]
        out["solutions"] = con.execute(f"SELECT {', '.join(cols)} FROM solutions ORDER BY id").fetchall()
        return out
    finally:
        con.close()


def names(db):
    return set(db.scalars(select(Solution.name)))


# ---- 거르기 ----

def test_every_read_skips_candidates_unless_asked(app, db):
    a, b = make(db, "리서치 자료", candidate_since=datetime.now()), make(db, "솔루션", origin="manual")
    aid = a.id
    assert names(db) == {"솔루션"} and db.query(Solution).count() == 1
    assert {s.name for s in db.scalars(select(Solution).execution_options(**candidates.WITH))} == {"리서치 자료", "솔루션"}
    with candidates.included(db):
        assert names(db) == {"리서치 자료", "솔루션"}
    assert names(db) == {"솔루션"}
    db.expunge_all()
    assert db.get(Solution, aid).name == "리서치 자료" and candidates.get_solution(db, aid) is None and candidates.get_solution(db, b.id).name == "솔루션"
    assert candidates.get_solution(db, None) is None


def test_registering_from_research_goes_to_the_candidate_list_only(user_client, db, settings):
    run = finished_run(db, settings)
    sug = db.query(ResearchReport).filter_by(run_id=run.id, kind="suggest").one()
    r = user_client.post(f"/research/runs/{run.id}/candidate", data={"source": "suggestion", "report_id": sug.id, "index": 0}, follow_redirects=False)
    s = db.scalars(select(Solution).where(Solution.candidate_since.is_not(None)).execution_options(**candidates.WITH)).one()
    assert s.candidate_since is not None and f"/research/runs/{run.id}?item={sug.id}-suggestion-0" in r.headers["location"]
    assert s.name not in user_client.get("/solutions").text and s.name not in user_client.get("/solutions?view=table").text
    page = user_client.get("/research/candidates").text
    assert s.name in page
    assert f"/research/runs/{run.id}?item={sug.id}-suggestion-0" in user_client.get(f"/research/candidates/{s.id}/preview").text
    run_page = user_client.get(f"/research/runs/{run.id}").text
    assert "자료로 담았어요" in run_page and f"/research/candidates/{s.id}" in run_page
    again = user_client.post(f"/research/runs/{run.id}/candidate", data={"source": "suggestion", "report_id": sug.id, "index": 0}, follow_redirects=False)
    assert "already_registered" in again.headers["location"]
    chat = user_client.get(f"/ai/solution/{s.id}").text
    assert f'href="/research/candidates/{s.id}"' in chat and "정렬" not in re.sub(r"<title>.*?</title>", "", chat).split("chat-aside")[1].split("</aside>")[0]


def test_pages_of_a_candidate_live_under_research(user_client, db, settings):
    s = make(db, "리서치 자료 상세", candidate_since=datetime.now(), summary="한 줄")
    r = user_client.get(f"/solutions/{s.id}?x=1", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/research/candidates/{s.id}?x=1"
    page = user_client.get(f"/research/candidates/{s.id}").text
    assert "리서치 자료 상세" in page and LABEL in page and "준비 단계" not in page and "본부 건 찾기" not in page and "제안 만들기" not in page.replace("이 자료로 새 제안 만들기", "")  # 솔루션으로 제안을 만드는 단추는 없고, 근거로 쓰는 단추만 있다
    form = user_client.get(f"/solutions/{s.id}/edit").text
    assert 'name="stage"' not in form and "리서치" in form
    assert user_client.post(f"/solutions/{s.id}/stage", data={"stage": "boxed"}).status_code == 400
    assert user_client.post(f"/solutions/{s.id}", data={"name": "고친 이름", "stage": "boxed"}).status_code == 200
    db.expire_all()
    s = db.get(Solution, s.id)
    assert (s.name, s.stage) == ("고친 이름", "intake") and s.candidate_since is not None
    plain = make(db, "솔루션", origin="manual")
    assert user_client.get(f"/research/candidates/{plain.id}", follow_redirects=False).headers["location"] == f"/solutions/{plain.id}"
    assert user_client.get("/research/candidates/99999").status_code == 404


def test_deleting_a_candidate_returns_to_the_candidate_list(admin_client, db, settings):
    s = make(db, "지울 리서치 자료", candidate_since=datetime.now())
    assert LABEL in admin_client.get(f"/solutions/{s.id}/delete").text
    r = admin_client.post(f"/solutions/{s.id}/delete", follow_redirects=False)
    assert r.headers["location"].startswith("/research/candidates?") and "지울 리서치 자료" not in admin_client.get("/research/candidates").text


# ---- 옮기기 ----

def goal_this_year(monkeypatch):
    monkeypatch.setattr(ontology, "GOAL_TARGETS", {date.today().year: TARGETS})


def test_preview_counts_and_changes_nothing(admin_client, db, settings, monkeypatch):
    w = linked_world(db)
    before = snapshot(settings)
    monkeypatch.setattr(ontology, "GOAL_TARGETS", {})
    assert candidates.preview(db).boxed == 0  # 목표가 없는 해에 박스에 들어간 것은 실적이 아니다
    goal_this_year(monkeypatch)
    p = candidates.preview(db)
    assert (p.total, p.linked, p.boxed) == (2, 1, 1)
    assert dict(p.by_link) == {"제안 건": 1, "제안 건에 직접 추가": 1, "영업기회": 1, "활동 기록": 1, "사업 모델": 1, "과제": 1, "본부 영업기회": 1}
    page = admin_client.get("/research/candidates/move").text
    assert "옮길 것 2건" in page and "이어진 조사품" in page and "직접 만든 것" not in page
    assert snapshot(settings) == before and w["used"].candidate_since is None
    assert "2건" in admin_client.get("/research/candidates").text


def test_moving_keeps_every_link_file_and_chat_and_undo_restores(admin_client, db, settings):
    w = linked_world(db)
    before = snapshot(settings)
    r = admin_client.post("/research/candidates/move", follow_redirects=False)
    assert "candidates_moved" in r.headers["location"]
    assert snapshot(settings) == before  # 연결·자료·대화·제안 건과 솔루션의 다른 칸(고친 때 포함)은 한 줄도 바뀌지 않는다
    db.expire_all()
    assert names(db) == {"직접 만든 것"}
    state = candidates.move_state(db)
    assert state["moved"] == sorted([w["used"].id, w["free"].id])
    copy = sqlite3.connect(state["backup"])  # 옮기기 전 복사본
    assert copy.execute("SELECT count(*) FROM solutions WHERE candidate_since IS NOT NULL").fetchone() == (0,)
    copy.close()
    rows = db.scalars(select(SolutionChange).where(SolutionChange.field == "place")).all()
    assert {(x.solution_id, x.old_value, x.new_value) for x in rows} == {(i, "솔루션", LABEL) for i in state["moved"]}

    backups = list(settings.db_path.parent.glob("*.before-migrate-*"))
    again = admin_client.post("/research/candidates/move", follow_redirects=False)  # 다시 눌러도 아무것도 하지 않는다
    assert "candidates_none" in again.headers["location"] and list(settings.db_path.parent.glob("*.before-migrate-*")) == backups
    db.expire_all()
    assert candidates.move_state(db) == state and len(db.scalars(select(SolutionChange).where(SolutionChange.field == "place")).all()) == 2

    new = make(db, "뒤에 등록한 리서치 자료", candidate_since=datetime.now())
    listed = admin_client.get("/research/candidates").text
    assert "솔루션에서 2건을 옮겨 왔어요" in listed and "/research/candidates/move#move-undo" in listed
    assert "모두 되돌리기" in admin_client.get("/research/candidates/move").text
    undo = admin_client.post("/research/candidates/move/undo", follow_redirects=False)
    assert "candidates_undone" in undo.headers["location"]
    db.expire_all()
    assert names(db) == {"직접 만든 것", "이어진 조사품", "홀로 조사품"} and db.get(Solution, new.id).candidate_since is not None
    after = snapshot(settings)
    after["solutions"] = [x for x in after["solutions"] if x[0] != new.id]
    assert after == before
    assert "candidates_undo_none" in admin_client.post("/research/candidates/move/undo", follow_redirects=False).headers["location"]
    admin_client.post("/research/candidates/move")  # 되돌린 뒤 다시 옮길 수 있다
    db.expire_all()
    assert names(db) == {"직접 만든 것"}


def test_undoing_the_move_leaves_one_a_colleague_already_put_back(admin_client, db):
    """모두 되돌리기는 지금도 자료인 것만 되돌린다: 그사이 동료가 하나를 먼저 되돌려 고친 것은 그대로다."""
    linked_world(db)
    admin_client.post("/research/candidates/move")
    db.expire_all()
    first, *rest = candidates.listing(db)
    assert candidates.undo_one(db, first.id, None)
    first.name = "동료가 고친 이름"
    db.commit()
    was = first.updated_at
    admin_client.post("/research/candidates/move/undo")
    db.expire_all()
    assert first.name == "동료가 고친 이름" and first.updated_at == was
    assert all(s.candidate_since is None for s in rest) and not candidates.undoable(db)


def test_a_failure_while_moving_changes_nothing(app, db, settings, monkeypatch):
    linked_world(db)
    before = snapshot(settings)
    monkeypatch.setattr(candidates, "_remember", lambda *a: (_ for _ in ()).throw(RuntimeError("멈춤")))
    with pytest.raises(RuntimeError):
        candidates.move_all(db, None, settings.db_path)
    db.rollback()
    assert snapshot(settings) == before and names(db) == {"이어진 조사품", "홀로 조사품", "직접 만든 것"} and candidates.move_state(db) is None
    assert db.scalars(select(SolutionChange).where(SolutionChange.field == "place")).all() == []


def test_only_admins_move_all(user_client, db):
    make(db)
    for path in ("/research/candidates/move", "/research/candidates/move/undo"):
        assert user_client.post(path).status_code == 403
    assert user_client.get("/research/candidates/move").status_code == 403
    assert "옮기기</a>" not in user_client.get("/research/candidates").text
    assert names(db) == {"가상 조사 솔루션"}


def test_command_line_undo(app, db, settings, tmp_path, monkeypatch, capsys):
    from app import cli

    w = linked_world(db)
    candidates.move_all(db, None, settings.db_path)
    monkeypatch.setattr(cli, "load_settings", lambda *a, **k: settings)
    cli.main(["candidates-undo"])
    assert "2건" in capsys.readouterr().out
    db.expire_all()
    assert db.get(Solution, w["used"].id).candidate_since is None


def test_starting_the_server_moves_nothing(app, db, settings):
    from fastapi.testclient import TestClient

    from app.main import create_app

    make(db, "그대로 둘 것")
    again = create_app(settings)
    try:
        with TestClient(again):
            pass
    finally:
        again.state.engine.dispose()
    db.expire_all()
    assert names(db) == {"그대로 둘 것"} and candidates.move_state(db) is None


# ---- 옮긴 뒤에도 이어진 화면 ----

RELATIONS_TO_SOLUTION = sorted(
    ((m.class_, r.key) for m in Solution.registry.mappers for r in m.relationships if r.mapper.class_ is Solution), key=lambda x: (x[0].__name__, x[1]))


@pytest.mark.parametrize("loader", [lazyload, selectinload, joinedload, subqueryload], ids=lambda f: f.__name__)
@pytest.mark.parametrize("model, key", RELATIONS_TO_SOLUTION, ids=lambda x: getattr(x, "__name__", x))
def test_following_a_link_always_reads_moved_ones(app, db, settings, loader, model, key):
    """솔루션으로 가는 모든 관계를 모든 읽는 방법으로: 옮긴 뒤에도 옮기기 전과 같은 것이 나온다 (None 이 되면 화면이 멈춘다)."""
    linked_world(db)

    def read():
        db.expunge_all()
        rows = db.scalars(select(model).options(loader(getattr(model, key))).order_by(*model.__mapper__.primary_key)).unique().all()
        got = [getattr(r, key) for r in rows if model is not SolutionChange or r.field != "place"]  # 옮긴 이력 줄은 새로 생긴다
        return [sorted(s.id for s in x) if isinstance(x, list) else x and x.id for x in got]

    before = read()
    candidates.move_all(db, None, settings.db_path)
    assert read() == before


def test_every_page_opens_the_same_after_moving(admin_client, db, settings):
    """화면마다 옮기기 앞뒤로 열어 본다: 주소에 값이 없는 모든 GET 화면과, 이어진 기록의 상세·고치기·지우기·AI 대화·보기 바꾸기."""
    w = linked_world(db)
    codes = {"opportunities": w["opp"], "activities": w["act"], "bms": w["bm"], "initiatives": w["ini"], "dept-opportunities": w["dept"],
             "proposals": w["prop"], "partners": w["partner"], "customers": w["customer"], "solutions": w["used"]}
    urls = sorted(p for p, v in admin_client.app.openapi()["paths"].items() if "get" in v and "{" not in p)
    urls += [f"/{c}/{o.id}{tail}" for c, o in codes.items() for tail in ("", "/edit", "/delete")]
    urls += [f"/ai/{c}/{o.id}" for c, o in (("solution", w["used"]), ("opportunity", w["opp"]), ("bm", w["bm"]), ("partner", w["partner"]), ("customer", w["customer"]))]
    urls += ["/dept-opportunities/list?view=group", "/dept-opportunities/list?solution=1", "/solutions?view=table", "/solutions?view=board", "/search?q=조사품",
             f"/solutions/{w['used'].id}/preview", f"/solutions/{w['used'].id}/dept-search"]
    before = {u: admin_client.get(u).status_code for u in urls}
    assert before["/dept-opportunities/list"] == 200 and sum(c == 200 for c in before.values()) > 60
    candidates.move_all(db, None, settings.db_path)
    after = {u: admin_client.get(u).status_code for u in urls}
    assert {u: (before[u], c) for u, c in after.items() if c != before[u]} == {}
    for u in ("/dept-opportunities/list", "/dept-opportunities/list?view=group"):
        assert "이어진 조사품" in admin_client.get(u).text


def test_briefing_and_customer_notes_name_moved_ones(app, db, settings):
    w = linked_world(db)
    candidates.move_all(db, None, settings.db_path)
    dept_id, customer_id = w["dept"].id, w["customer"].id
    db.expunge_all()
    rows = dept_opps.briefing_material(db, DeptOpportunityImport(changes=[{"id": dept_id, "new": True}]))
    assert [[c.solution.name for c in d.candidates] for d, _ in rows] == [["이어진 조사품"]] and "후보 있음" in dept_opps.briefing_text(rows)
    assert "이어진 조사품" in str(keywords_by_customer(db, [customer_id]))


def test_linked_pages_keep_showing_moved_ones_with_a_label(admin_client, db, settings):
    w = linked_world(db)
    candidates.move_all(db, None, settings.db_path)
    for url in (f"/opportunities/{w['opp'].id}", f"/activities/{w['act'].id}", f"/bms/{w['bm'].id}", f"/initiatives/{w['ini'].id}",
                f"/dept-opportunities/{w['dept'].id}", f"/proposals/{w['prop'].id}", f"/partners/{w['partner'].id}"):
        page = admin_client.get(url)
        assert page.status_code == 200 and "이어진 조사품" in page.text and LABEL in page.text, url
    detail = admin_client.get(f"/research/candidates/{w['used'].id}").text
    for name in ("가상영업", "가상회의", "가상모델", "가상과제", "가상제안", "가상본부건", "가상자료.txt"):
        assert name in detail, name


def test_saving_linked_forms_does_not_cut_moved_ones(admin_client, db, settings):
    w = linked_world(db)
    candidates.move_all(db, None, settings.db_path)
    used = w["used"].id
    for url in (f"/opportunities/{w['opp'].id}/edit", f"/bms/{w['bm'].id}/edit", f"/initiatives/{w['ini'].id}/edit", f"/activities/{w['act'].id}/edit"):
        html = admin_client.get(url).text
        boxes = re.findall(r'<input type="checkbox" name="solution_ids" value="(\d+)"([^>]*)>', html)
        assert (str(used), " checked") in boxes and str(w["free"].id) not in [v for v, _ in boxes], url
    admin_client.post(f"/bms/{w['bm'].id}", data={"name": "가상모델", "solution_ids": [used], "kind": "existing"})
    admin_client.post(f"/opportunities/{w['opp'].id}", data={"name": "가상영업", "customer_id": w["customer"].id, "solution_ids": [used, w["plain"].id]})
    db.expire_all()
    assert [s.id for s in db.get(BM, w["bm"].id).solutions] == [used]
    assert {s.id for s in db.get(Opportunity, w["opp"].id).solutions} == {used, w["plain"].id}
    # 제안 건의 대상 고치기: 폼에 없는 리서치 자료도 직접 추가 목록에서 빠지지 않는다
    assert used in {s.id for s in candidate_solutions(db, db.get(Proposal, w["prop"].id))}
    assert w["free"].id not in {s.id for s in candidate_solutions(db, db.get(Proposal, w["prop"].id))}


def test_new_links_to_candidates_are_refused(admin_client, db, settings):
    s = make(db, "잇지 않을 것", candidate_since=datetime.now())
    d = DeptOpportunity(code="GA-2", name="본부건", status_bucket="open", active=True)
    db.add(d)
    db.commit()
    assert not re.search(r"<option[^>]*>[^<]*잇지 않을 것", admin_client.get(f"/dept-opportunities/{d.id}").text)  # 업셀링 후보 솔루션으로는 못 고른다 (근거 자료 고르기에는 있다)
    assert admin_client.post(f"/dept-opportunities/{d.id}/candidates", data={"solution_id": s.id}).status_code == 400
    assert "잇지 않을 것" not in admin_client.get(f"/activities/new?solution_id={s.id}").text
    page = admin_client.get(f"/proposals/new?solution_id={s.id}").text
    assert f'name="solution_ids" value="{s.id}"' not in page and f'name="material_ids" value="{s.id}"' in page  # 솔루션이 아니라 참고할 자료로만 고른다
    ini = Initiative(title="과제")
    t = AIThread(target_type="solution", target_id=s.id, title="대화")
    db.add_all([ini, t])
    db.commit()
    assert admin_client.post(f"/cowork/threads/{t.id}/move", data={"initiative_id": ini.id}).status_code == 400


# ---- 집계 ----

def test_counts_leave_candidates_out(admin_client, db, settings):
    from app.routers.home import stage_flow

    w = linked_world(db)
    today = date.today()
    lo, hi = datetime.combine(today, datetime.min.time()), datetime.combine(today + timedelta(days=1), datetime.min.time())
    count = lambda: (stage_flow(db, today)["total"], relations.link_counts(db, "partner", [w["partner"].id], "R1", "solution").get(w["partner"].id, 0),
                     solution_fields.usage_counts(db)[w["field"].id], relations.link_counts(db, "opportunity", [w["opp"].id], "R28", "solution")[w["opp"].id])
    assert count() == (3, 2, 2, 2)
    candidates.move_all(db, None, settings.db_path)
    assert count() == (1, 1, 1, 1)
    problem = solution_fields.delete_problem(db, w["field"])
    assert "솔루션 1건" in problem and f"{LABEL} 1건" in problem  # 리서치 자료가 쓰는 분야도 지우지 않는다
    bars = dept_opp_stats.dashboard(db, today)
    assert any(LABEL in b.name for b in bars.solution_bars) if hasattr(bars, "solution_bars") else LABEL in admin_client.get("/dept-opportunities").text


def test_goal_keeps_what_was_already_counted(app, db, settings, monkeypatch):
    w = linked_world(db)
    year = date.today().year
    goal_this_year(monkeypatch)
    done = lambda: next(m for m in goals.progress(db, year, date.today())["metrics"] if m.code == "discovery").done
    assert done() == 1
    candidates.move_all(db, None, settings.db_path)
    assert done() == 1
    monkeypatch.setattr(ontology, "GOAL_COUNTS_MOVED", False)
    assert done() == 0
    assert w["used"].id


# ---- 검색·사본 ----

def test_search_shows_candidates_with_a_label(admin_client, db):
    make(db, "찾을 리서치 자료", candidate_since=datetime.now())
    make(db, "찾을 솔루션", origin="manual")
    from app.search import search

    groups = {g["code"]: g for g in search(db, "찾을")["groups"]}
    assert [r["label"] for r in groups["solution"]["rows"]] == ["찾을 솔루션"]
    assert [r["url"].startswith("/research/candidates/") for r in groups["candidate"]["rows"]] == [True]
    page = admin_client.get("/search?q=찾을").text
    assert LABEL in page and "리서치 자료</a>" in page and LABEL in admin_client.get("/search/suggest?q=찾을").text


def test_mirror_marks_candidates(app, db, settings):
    w = linked_world(db)
    candidates.move_all(db, None, settings.db_path)
    mirror = KnowledgeMirror(settings.knowledge_dir)
    mirror.rebuild_all(db, settings.uploads_dir)
    text = mirror.path_for(w["used"]).read_text(encoding="utf-8")
    assert f"- 구분: {LABEL}" in text and "준비 단계" not in text and "가상영업" in text
    assert f", {LABEL})" in mirror.path_for(w["opp"]).read_text(encoding="utf-8")
    assert "구분:" not in mirror.path_for(w["plain"]).read_text(encoding="utf-8")


def test_leftover_sweep_never_touches_files_of_candidates(app, db, settings):
    from app import leftovers

    s = make(db, "원본 있는 리서치 자료", candidate_since=datetime.now())
    folder = settings.uploads_dir / "solutions" / str(s.id)
    folder.mkdir(parents=True)
    f = SolutionFile(solution_id=s.id, original_name="a.txt", stored_name="1.txt", kind="related", size=1)
    db.add(f)
    db.commit()
    (folder / "1.txt").write_text("원본", encoding="utf-8")
    leftovers._look(db, settings.uploads_dir, None)
    KnowledgeMirror(settings.knowledge_dir).sweep_texts(db, settings.uploads_dir)
    assert (folder / "1.txt").read_text(encoding="utf-8") == "원본"


# ---- 손으로 옮기기 ----

def me(db, username="kim"):
    return db.scalars(select(User).where(User.username == username)).one().id


def test_old_registrations_are_suggested_and_moved_by_hand(user_client, db):
    old = make(db, "옛 등록", origin=None, description="내용\n\n리서치(2026-11-19)에서 등록", stage="tapping", created_by_id=me(db))
    make(db, "그냥 옛것", origin=None, description="리서치(2026-11-19)에서 등록 했다고 들음", created_by_id=me(db))
    page = user_client.get("/research/candidates").text
    assert "옛 등록" in page and "그냥 옛것" not in page and f'action="/research/candidates/{old.id}/move"' in page
    assert "리서치 자료로 옮기기" in user_client.get(f"/solutions/{old.id}").text
    assert user_client.post(f"/research/candidates/{old.id}/move").status_code == 200
    assert "솔루션으로 되돌리기" in user_client.get(f"/research/candidates/{old.id}").text  # 나중에 다시 열어도 보인다
    assert "candidate_not_moved" in user_client.post(f"/research/candidates/{old.id}/move", follow_redirects=False).headers["location"]
    db.expire_all()
    assert candidates.is_candidate(db.get(Solution, old.id)) and candidates.undoable(db) == [old.id]
    user_client.post(f"/research/candidates/{old.id}/undo")
    db.expire_all()
    back = db.get(Solution, old.id)
    assert back.candidate_since is None and back.stage == "tapping" and candidates.undoable(db) == []


def test_only_the_creator_or_an_admin_moves_one(user_client, admin_client, db):
    """한 건 옮기기·되돌리기는 만든 사람과 관리자만 (보안팀 의견, 2026-12-31). 만든 사람을 모르는 것은 관리자만."""
    others = [make(db, "남의 것", origin=None, description="리서치(2026-11-19)에서 등록", created_by_id=me(db, "admin")),
              make(db, "주인 모름", origin=None, description="리서치(2026-11-19)에서 등록")]
    page = user_client.get("/research/candidates").text
    for s in others:
        assert s.name in page and f"/research/candidates/{s.id}/move" not in page
        assert "리서치 자료로 옮기기" not in user_client.get(f"/solutions/{s.id}").text
        assert user_client.post(f"/research/candidates/{s.id}/move").status_code == 403
        assert admin_client.post(f"/research/candidates/{s.id}/move").status_code == 200
        assert "솔루션으로 되돌리기" not in user_client.get(f"/research/candidates/{s.id}").text
        assert user_client.post(f"/research/candidates/{s.id}/undo").status_code == 403
        assert "솔루션으로 되돌리기" in admin_client.get(f"/research/candidates/{s.id}").text
        assert admin_client.post(f"/research/candidates/{s.id}/undo").status_code == 200
    db.expire_all()
    assert names(db) == {"남의 것", "주인 모름"}


def test_hand_move_refuses_records_that_did_not_come_from_research(user_client, db):
    s = make(db, "직접 입력", origin="manual", created_by_id=me(db))
    assert "리서치 자료로 옮기기" not in user_client.get(f"/solutions/{s.id}").text
    assert "candidate_not_moved" in user_client.post(f"/research/candidates/{s.id}/move", follow_redirects=False).headers["location"]
    fresh = make(db, "새로 등록한 리서치 자료", candidate_since=datetime.now(), created_by_id=me(db))  # 조사에서 바로 등록한 것은 솔루션으로 가는 길이 없다
    assert "솔루션으로 되돌리기" not in user_client.get(f"/research/candidates/{fresh.id}").text
    assert "candidate_not_moved" in user_client.post(f"/research/candidates/{fresh.id}/undo", follow_redirects=False).headers["location"]
    db.expire_all()
    assert names(db) == {"직접 입력"}
