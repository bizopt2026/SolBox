"""AI 대화 넓히기 Task 11: "AI 대화" 모아보기 `/ai/threads`."""
import re
from datetime import datetime, timedelta

from sqlalchemy import event

from app import cowork, ontology
from app.models import AIJob, AIMessage, AIThread, BM, Customer, Partner, ResearchReport, Solution, User
from tests.conftest import finished_run


def _thread(db, target, code, title, user=None, pending=0, at=None, item=""):
    t = AIThread(target_type=code, target_id=target.id, title=title, target_item=item, created_by_id=user.id if user else None)
    db.add(t)
    db.flush()
    sugs = cowork.clean_suggestions([{"kind": "memo", "value": f"메모{i}", "evidence": ""} for i in range(pending)], code, "") if pending else []
    db.add(AIMessage(thread_id=t.id, role="assistant", content="답", suggestions=sugs, created_at=at or datetime.now()))
    db.commit()
    return t


def _world(db):
    kim = db.query(User).filter_by(username="kim").one()
    other = User(username="lee", name="이영희", password_hash="x", role="user")
    db.add(other)
    s, p, c = Solution(name="스마트 배전반", stage="tapping"), Partner(name="그린에너지"), Customer(name="한빛물류")
    db.add_all([s, p, c])
    db.commit()
    return kim, other, s, p, c


def test_threads_list_tabs_and_filters(user_client, db):
    kim, other, s, p, c = _world(db)
    t1 = _thread(db, s, "solution", "솔루션 대화", kim)
    _thread(db, p, "partner", "파트너 대화", other, pending=2)
    _thread(db, c, "customer", "고객 대화", kim)
    page = user_client.get("/ai/threads")
    assert page.status_code == 200
    for title in ("솔루션 대화", "파트너 대화", "고객 대화"):
        assert title in page.text
    assert f'href="{cowork.thread_home(t1)}"' in page.text and "스마트 배전반" in page.text and "이영희" in page.text
    mine = user_client.get("/ai/threads?tab=mine").text
    assert "솔루션 대화" in mine and "고객 대화" in mine and "파트너 대화" not in mine
    pend = user_client.get("/ai/threads?tab=pending").text
    assert "파트너 대화" in pend and "고객 대화" not in pend and "솔루션 대화" not in pend
    kind = user_client.get("/ai/threads?kind=solution").text
    assert "솔루션 대화" in kind and "파트너 대화" not in kind
    assert "반영 대기" in page.text


def test_threads_list_running_and_sorts(user_client, db):
    kim, other, s, p, c = _world(db)
    first = _thread(db, s, "solution", "먼저 만든 대화", kim)  # 마지막 메시지는 방금
    _thread(db, p, "partner", "나중에 만든 대화", kim, at=datetime.now() - timedelta(days=3))
    job = AIJob(kind="cowork", status=ontology.JOB_RUNNING)
    db.add(job)
    db.flush()
    first.active_job_id = job.id
    db.commit()
    page = user_client.get("/ai/threads").text
    assert "답하는 중" in page and "답하는 중" not in page.split("나중에 만든 대화")[1]
    assert page.index("먼저 만든 대화") < page.index("나중에 만든 대화")  # 최근 대화순 (기본)
    created = user_client.get("/ai/threads?sort=created").text
    assert created.index("나중에 만든 대화") < created.index("먼저 만든 대화")  # 만든 순: 나중에 만든 것이 위


def test_threads_list_hides_deleted_targets_and_shows_research_items(user_client, db, settings):
    kim, other, s, p, c = _world(db)
    run = finished_run(db, settings)
    report = next(r for r in run.reports if r.kind == "suggest")
    item = _thread(db, report, "research_report", "리서치 항목 대화", kim, item="suggestion:0")
    _thread(db, report, "research_report", "없는 항목 대화", kim, item="suggestion:99")
    ghost = _thread(db, c, "customer", "사라질 대화", kim)
    db.query(Customer).filter_by(id=c.id).delete()  # 대상만 지운다 (이벤트 없는 벌크 삭제: 대화는 남는다)
    db.commit()
    assert db.get(AIThread, ghost.id) is not None
    page = user_client.get("/ai/threads").text
    assert "리서치 항목 대화" in page and "사라질 대화" not in page and "없는 항목 대화" not in page
    assert f'href="{cowork.thread_home(item)}"' in page and "수요반응" in page


def test_nav_has_ai_threads(user_client):
    home = user_client.get("/").text
    side = home.split('<aside class="side"', 1)[1].split("</aside>", 1)[0]
    assert re.search(r'<a href="/ai/threads"[^>]*><svg class="ni".*?</svg>AI 대화( <span class="nav-off">\(꺼짐\)</span>)?</a>', side, re.S)  # AI 대화 메뉴 = 대화 / 반영 대기 탭 (2026-12-21)
    assert 'href="/ai/inbox"' not in side


def test_threads_list_empty_and_bad_params(user_client):
    assert "아직 AI 대화가 없어요" in user_client.get("/ai/threads").text
    assert user_client.get("/ai/threads?tab=zzz&kind=zzz&sort=zzz&page=abc").status_code == 200


def _count(app, fn):
    n = []
    hook = lambda *a, **k: n.append(1)  # noqa: E731
    event.listen(app.state.engine, "before_cursor_execute", hook)
    try:
        fn()
    finally:
        event.remove(app.state.engine, "before_cursor_execute", hook)
    return len(n)


def test_threads_list_query_count_constant(app, user_client, db, settings):
    kim, other, s, p, c = _world(db)
    run = finished_run(db, settings)
    report = next(r for r in run.reports if r.kind == "suggest")
    _thread(db, s, "solution", "대화 0", kim, pending=0)
    user_client.get("/ai/threads")
    small = _count(app, lambda: user_client.get("/ai/threads"))
    for i in range(1, 12):
        sol, par, bm = Solution(name=f"S{i}", stage="tapping"), Partner(name=f"P{i}"), BM(name=f"B{i}")
        db.add_all([sol, par, bm])
        db.commit()
        _thread(db, sol, "solution", f"솔루션 {i}", kim if i % 2 else other)
        _thread(db, par, "partner", f"파트너 {i}", kim, pending=1)
        _thread(db, bm, "bm", f"모델 {i}", other)
        _thread(db, report, "research_report", f"항목 {i}", kim, item="suggestion:0")
    large = _count(app, lambda: user_client.get("/ai/threads"))
    assert large <= small + 4, (small, large)


def test_threads_list_kind_tabs_keep_other_kinds(user_client, db):
    kim, other, s, p, c = _world(db)
    _thread(db, s, "solution", "솔루션 대화", kim)
    _thread(db, p, "partner", "파트너 대화", kim)
    _thread(db, c, "customer", "고객 대화", kim)
    page = user_client.get("/ai/threads?kind=solution").text
    nav = page.split('aria-label="대상 종류"')[1].split("</nav>")[0]
    assert "전체<b>3</b>" in nav and "솔루션<b>1</b>" in nav and "파트너<b>1</b>" in nav and "고객<b>1</b>" in nav
    assert "파트너 대화" not in page and "솔루션 대화" in page


def test_threads_list_search_escapes_like(user_client, db):
    kim, other, s, p, c = _world(db)
    _thread(db, s, "solution", "일반 대화", kim)
    _thread(db, p, "partner", "100% 달성_계획", kim)
    for q, hit in (("%", "100% 달성_계획"), ("_", "100% 달성_계획")):
        page = user_client.get("/ai/threads", params={"q": q}).text
        assert hit in page and "일반 대화" not in page, q
    assert "일반 대화" in user_client.get("/ai/threads", params={"q": "일반"}).text
