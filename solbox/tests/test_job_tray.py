"""위쪽 줄 "AI 작업"의 줄: 무엇에 한 일인지와 "다시 하기" (app/job_tray.py, 2027-01-01)."""
import re

import pytest

from app import job_tray, ontology
from app.models import AIJob, AIThread, Intake, Opportunity, ResearchReport, ResearchRun, Solution
from tests.test_nav_alerts import _job
from tests.test_team_visibility import _login, _world


def _tray(client, url="/help"):
    m = re.search(r'<details class="jobtray">.*?</details>', client.get(url).text, re.S)
    return m.group(0) if m else ""


def _lines(tray):
    return [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", li)).strip() for li in re.findall(r"<li>.*?</li>", tray, re.S)]


@pytest.fixture
def world(app, db):
    return _world(app, db)


def test_lines_say_what_the_work_was_about(app, db, world):
    w, kim = world, world["kim"]
    _job(db, "proposal_directions", "done", kim, proposal_id=w["A"]["proposal"].id)
    _job(db, "opportunity_review", "running", kim, opportunity_id=w["A"]["opportunity"].id)
    _job(db, "research_keywords", "done", kim)
    db.commit()
    first, *rest = _lines(_tray(_login(app, "kim")))
    assert first == "A팀기회 AI 분석 만드는 중"
    assert rest[0].startswith("리서치 주제·키워드 추천 끝남 · ") and rest[1].startswith("A팀제안 방향 만들기 끝남 · ")


def test_a_record_i_cannot_see_has_no_name_and_no_link(app, db, world):
    """내가 맡긴 작업이라도 지금 볼 수 없는 기록의 이름은 어디에도 없다. 대화는 그 대화가 다루는 기록까지 본다."""
    w, kim, other = world, world["kim"], world["B"]
    other["proposal"].title, other["opportunity"].name = "비밀제안", "비밀기회"
    thread = AIThread(target_type="opportunity", target_id=other["opportunity"].id, title="비밀대화", created_by_id=kim.id)
    intake = Intake(note="비밀파일", status="failed", created_by_id=w["park"].id)
    db.add_all([thread, intake])
    db.flush()
    other["proposal"].active_job_id = _job(db, "proposal_directions", "failed", kim, proposal_id=other["proposal"].id).id
    _job(db, "opportunity_review", "done", kim, opportunity_id=other["opportunity"].id)
    _job(db, "alignment_check", "done", kim, target_type="opportunity", target_id=other["opportunity"].id)
    _job(db, "cowork_chat", "done", kim, thread_id=thread.id)
    intake.job_id = _job(db, "intake_analyze", "failed", kim, intake_id=intake.id).id
    db.commit()
    tray = _tray(_login(app, "kim"))
    assert len(_lines(tray)) == 5 and "비밀" not in tray
    assert "제안 방향 만들기 실패" in _lines(tray) and "다시 하기" not in tray
    assert f'/proposals/{other["proposal"].id}' not in tray and f'/opportunities/{other["opportunity"].id}' not in tray and "/intake/" not in tray.split("</summary>")[1]
    # 같은 작업을 볼 수 있는 사람(관리자)이 맡겼다면 이름과 다시 하기가 있다
    for j in db.query(AIJob):
        j.requester_id = w["park"].id
    db.commit()
    tray = _tray(_login(app, "park"))
    assert "비밀제안 방향 만들기" in tray and "비밀기회 AI 분석" in tray and "비밀기회 정렬 점검" in tray and "비밀파일 파일 정리" in tray


def test_a_deleted_record_leaves_only_the_kind(app, db, world):
    _job(db, "solution_draft", "done", world["kim"], solution_id=999)
    db.commit()
    tray = _tray(_login(app, "kim"))
    assert _lines(tray)[0].startswith("솔루션 소개 초안 끝남") and "/solutions/999" not in tray


def test_failed_work_can_be_done_again_right_there(app, db, world):
    w, kim = world, world["kim"]
    app.state.settings.ai_worker_enabled = True
    p = w["A"]["proposal"]
    old = _job(db, "proposal_directions", "failed", kim, proposal_id=p.id)
    p.active_job_id = _job(db, "proposal_directions", "failed", kim, proposal_id=p.id).id
    db.commit()
    client = _login(app, "kim")
    tray = _tray(client)
    assert tray.count("다시 하기</button>") == 1, "옛 실패에는 없다"
    assert f'<form method="post" action="/proposals/{p.id}/directions">' in tray and 'aria-label="다시 하기: A팀제안 방향 만들기"' in tray
    assert client.post(f"/proposals/{p.id}/directions", follow_redirects=False).status_code == 303
    db.expire_all()
    assert p.active_job_id > old.id + 1 and db.get(AIJob, p.active_job_id).status == "pending"
    assert "다시 하기" not in _tray(client)  # 다시 시작했으면 쉰다


def test_old_failure_rests_once_the_same_work_was_asked_again(app, db, world, admin_client):
    """솔루션 소개 초안과 활동 기록 정리: 같은 일을 다시 맡겼으면 옛 실패 줄에는 "다시 하기"가 없다. 다른 솔루션이나 다른 메모의 실패는 그대로 다시 할 수 있다."""
    kim = world["kim"]
    app.state.settings.ai_worker_enabled = True
    one, two = Solution(name="가상 솔루션"), Solution(name="둘째 솔루션")
    db.add_all([one, two])
    db.flush()
    first = _job(db, "solution_draft", "failed", kim, solution_id=one.id)
    memo = _job(db, "activity_structure", "failed", kim, raw_text="가상 메모")
    db.commit()
    client = _login(app, "kim")
    posts = lambda: re.findall(r'<form method="post" action="([^"]+)">', _tray(client))  # noqa: E731
    assert sorted(posts()) == [f"/activities/draft/{memo.id}/retry", f"/solutions/{one.id}/draft"]
    other = _job(db, "solution_draft", "failed", kim, solution_id=two.id)
    _job(db, "activity_structure", "failed", kim, raw_text="다른 메모")
    db.commit()
    assert f"/solutions/{one.id}/draft" in posts() and f"/activities/draft/{memo.id}/retry" in posts() and len(posts()) == 4
    _job(db, "solution_draft", "done", kim, solution_id=one.id)
    again = _job(db, "activity_structure", "failed", kim, raw_text="가상 메모")
    db.commit()
    assert f"/solutions/{one.id}/draft" not in posts() and f"/solutions/{two.id}/draft" in posts()
    assert f"/activities/draft/{memo.id}/retry" not in posts() and f"/activities/draft/{again.id}/retry" in posts()
    page = admin_client.get("/admin/jobs").text
    assert f"/solutions/{one.id}/draft" not in page and f"/solutions/{two.id}/draft" in page and first.id < other.id


def test_again_keeps_the_instruction_and_rests_while_ai_is_off(app, db, world):
    w, kim = world, world["kim"]
    p = w["A"]["proposal"]
    p.active_job_id = _job(db, "proposal_outline", "failed", kim, proposal_id=p.id, instruction="세 장으로 <b>").id
    db.commit()
    client = _login(app, "kim")
    app.state.settings.ai_worker_enabled = False
    assert "다시 하기" not in _tray(client) and "실패 · 확인하기" in _tray(client)
    app.state.settings.ai_worker_enabled = True
    assert '<input type="hidden" name="instruction" value="세 장으로 &lt;b&gt;">' in _tray(client)


def test_research_again_is_only_for_admins(db, world, admin_client):
    from app.models import User

    run = ResearchRun(trigger="manual")
    db.add(run)
    db.flush()
    rr = ResearchReport(run_id=run.id, kind="question", title="축전지 시장", status="failed")
    db.add(rr)
    db.flush()
    job = _job(db, "research_question", "failed", world["kim"], report_id=rr.id)
    rr.job_id = job.id
    db.commit()
    current = job_tray.current_jobs(db, [job])
    assert job_tray.again(world["kim"], job, current) is None
    assert job_tray.again(db.query(User).filter_by(role="admin").one(), job, current)["post"] == f"/research/reports/{rr.id}/retry"


def test_every_kind_with_a_name_has_a_short_word_and_a_known_kind():
    assert set(ontology.JOB_ACTS) <= set(ontology.JOB_KINDS)
    assert job_tray.text(AIJob(kind="proposal_directions", input={}), "가" * 60) == "가" * 40 + "… 방향 만들기"
    assert job_tray.text(AIJob(kind="ai_ping", input={}), None) == "AI 연결 확인"


def test_names_take_the_same_number_of_queries(app, db, world):
    """쪽마다 그리는 줄이라 질의 수는 작업 수가 아니라 대상 종류 수를 따른다."""
    from sqlalchemy import event

    from app import visibility

    cust = world["cust"]
    opps = [Opportunity(name=f"건{i}", customer_id=cust.id) for i in range(6)]
    db.add_all(opps)
    db.flush()
    jobs = [_job(db, "opportunity_review", "done", world["kim"], opportunity_id=o.id) for o in opps]
    db.commit()
    seen = []
    with app.state.session_factory() as s:
        visibility.scope_reads(s, world["kim"])
        rows = [s.get(AIJob, j.id) for j in jobs]
        event.listen(s.get_bind(), "before_cursor_execute", lambda *a: seen.append(a[2]))
        assert len(job_tray.names(s, world["kim"], rows)) == 6
    assert len(seen) <= 2, seen
