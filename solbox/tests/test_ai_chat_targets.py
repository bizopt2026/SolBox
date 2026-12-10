"""AI 대화 넓히기 Task 2: 대상 정의 한 곳(`cowork.TARGETS`)과 돌아갈 주소(`chat_url`·`thread_home`)."""
from sqlalchemy import select

from app import cowork, ontology
from app.knowledge import KnowledgeMirror
from app.models import AIJob, AIMessage, AIThread, Customer, Initiative, Opportunity, Partner, Solution, Strategy


def test_chat_url_shapes():
    assert cowork.chat_url("solution", 3) == "/ai/solution/3"
    assert cowork.chat_url("solution", 3, thread=9) == "/ai/solution/3?thread=9"
    assert cowork.chat_url("solution", 3, thread="new") == "/ai/solution/3?thread=new"
    assert cowork.chat_url("research_report", 12, "suggestion:3") == "/ai/research_report/12/suggestion:3"
    assert cowork.chat_url("research_report", 12, "suggestion:3", thread=4) == "/ai/research_report/12/suggestion:3?thread=4"


def test_targets_cover_cowork_targets():
    assert set(cowork.TARGETS) == set(ontology.COWORK_TARGETS)
    for code, t in cowork.TARGETS.items():
        assert t.code == code
        assert cowork.SUGGESTION_KINDS[code] == t.kinds


def test_thread_home_space_vs_record(db):
    item = Initiative(title="실증 추진")
    sol = Solution(name="공조 제어")
    db.add_all([item, sol])
    db.commit()
    a = AIThread(target_type="initiative", target_id=item.id, title="a")
    b = AIThread(target_type="solution", target_id=sol.id, title="b")
    db.add_all([a, b])
    db.commit()
    assert cowork.thread_home(a) == f"/initiatives/{item.id}?thread={a.id}#cowork"
    assert cowork.thread_home(b) == f"/ai/solution/{sol.id}?thread={b.id}"


def test_get_target_and_urls(db):
    c = Customer(name="한빛병원")
    o = Opportunity(name="한빛 ESS", customer=c)
    p = Partner(name="그린에너지")
    db.add_all([c, o, p])
    db.commit()
    assert cowork.get_target(db, "opportunity", o.id) is o
    assert cowork.get_target(db, "partner", p.id) is p
    assert cowork.get_target(db, "partner", p.id, "suggestion:1") is None  # 항목이 없는 대상에 항목을 붙이면 없는 것
    assert cowork.get_target(db, "nothing", 1) is None and cowork.get_target(db, "partner", 999) is None
    assert cowork.target_url("opportunity", o.id) == f"/opportunities/{o.id}"
    assert cowork.TARGETS["opportunity"].detail_url(o) == f"/opportunities/{o.id}"
    assert cowork.TARGETS["partner"].name(p) == "그린에너지"


def test_facts_mark_empty_values(db):
    sol = Solution(name="공조 제어", stage="tapping", summary="")
    db.add(sol)
    db.commit()
    facts = dict(cowork.TARGETS["solution"].facts(sol))
    assert facts[ontology.prop("solution", "stage")] == ontology.STAGES["tapping"]
    assert facts[ontology.prop("solution", "summary")] == ""
    for code in ontology.COWORK_TARGETS:
        assert 3 <= len(cowork.TARGETS[code].facts(_blank(db, code))) <= 6


def _blank(db, code):
    if code == "research_report":
        from datetime import datetime

        from app.models import ResearchReport, ResearchRun

        run = ResearchRun(trigger="manual", status="done", finished_at=datetime.now())
        db.add(run)
        db.flush()
        rep = ResearchReport(run_id=run.id, kind="area", area="tech", status="done", trends=[{"headline": "h", "summary": "", "sources": []}])
        db.add(rep)
        db.commit()
        return cowork.get_target(db, code, rep.id, "trend:0")
    if code == "bid_notice":
        from app.models import BidNotice

        n = BidNotice(no="T1", title="공고")
        db.add(n)
        db.commit()
        return n
    from app.models import BM, CustomerNeed

    obj = {"strategy": lambda: Strategy(title="s"), "initiative": lambda: Initiative(title="i"), "solution": lambda: Solution(name="x"),
           "partner": lambda: Partner(name="p"), "opportunity": lambda: Opportunity(name="o", customer=Customer(name="c")),
           "customer_need": lambda: CustomerNeed(content="n"), "customer": lambda: Customer(name="c"), "bm": lambda: BM(name="b")}[code]()
    db.add(obj)
    db.commit()
    return obj


def test_build_context_reads_record_text_from_target(db, settings, monkeypatch):
    sol = Solution(name="공조 제어", summary="빌딩 공조를 줄인다")
    db.add(sol)
    db.commit()
    mirror = KnowledgeMirror(settings.knowledge_dir)
    monkeypatch.setitem(cowork.TARGETS, "solution", cowork.TargetDef(**{**cowork.TARGETS["solution"].__dict__, "record_text": lambda d, m, o: "맞춘 기록 글"}))
    assert cowork.build_context(db, mirror, sol).record == "맞춘 기록 글"


def test_inbox_row_links_to_chat_page(user_client, db):
    p = Partner(name="그린에너지")
    db.add(p)
    db.commit()
    t = AIThread(target_type="partner", target_id=p.id, title="t")
    db.add(t)
    db.flush()
    db.add(AIMessage(thread_id=t.id, role="assistant", content="a",
                     suggestions=cowork.clean_suggestions([{"kind": "memo", "value": "연락 자주", "evidence": ""}], "partner", "")))
    db.commit()
    from app import ai_inbox

    rows = [r for r in ai_inbox.pending(db) if r["source"] == "cowork"]
    assert rows[0]["url"] == f"/ai/partner/{p.id}?thread={t.id}"


def test_job_link_goes_to_thread_home(app, db):
    from app.main import job_link

    sol = Solution(name="공조 제어")
    db.add(sol)
    db.commit()
    t = AIThread(target_type="solution", target_id=sol.id, title="t")
    db.add(t)
    db.commit()
    job = AIJob(kind="cowork_chat", input={"thread_id": t.id}, status="done")
    assert job_link(app.state.session_factory, job) == f"/ai/solution/{sol.id}?thread={t.id}"


def test_deleting_partner_drops_its_threads(db):
    p = Partner(name="그린에너지")
    db.add(p)
    db.commit()
    db.add(AIThread(target_type="partner", target_id=p.id, title="t"))
    db.commit()
    db.delete(p)
    db.commit()
    assert db.scalars(select(AIThread)).all() == []
