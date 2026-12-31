"""관리 › 시스템 "최근 AI 오류" 줄 (app/ai/failures.py): 같은 작업이 나중에 성공하면 사라지고, 해결되지 않은 실패는 남는다 (2026-12-30)."""
from __future__ import annotations

import json
from datetime import datetime

import pytest

from app import labels
from app.ai import queue  # noqa: F401  (처리기 등록)
from app.ai.failures import RECORDS, SEEN_KEY, latest_unresolved
from app.ai.queue import process_next
from app.models import AIJob, AppSetting, Intake, Opportunity, Proposal, ResearchReport, ResearchRun
from app.research import start_question
from tests.conftest import make_proposal_world, make_user

LINK = '<a href="#row-ai-error">최근 AI 오류</a>'  # 맨 위 "확인할 것" 띠의 줄: 해결되지 않은 실패가 있을 때만
ANSWER = json.dumps({"title": "결과", "answers": [{"no": 1, "answer": "답이에요.", "sources": []}]}, ensure_ascii=False)


def _job(db, kind, status, **inp):
    job = AIJob(kind=kind, input=inp, status=status, error_kind="timeout" if status == "failed" else "", finished_at=datetime.now())
    db.add(job)
    db.commit()
    return job


def _reports(db, *areas, kind="question"):
    """보고서만 여럿 (작업은 시험이 넣는다)."""
    run = ResearchRun(trigger="question" if kind == "question" else "manual", status="done")
    db.add(run)
    db.flush()
    rows = [ResearchReport(run_id=run.id, kind=kind, area=a, status="done") for a in areas]
    db.add_all(rows)
    db.commit()
    return rows


def _shown(db):
    db.expire_all()
    job = latest_unresolved(db, skip=("ai_ping",))
    return job.id if job is not None else None


# ---------- 화면: 실패만 / 같은 작업 성공 / 다른 작업 성공 / 성공 뒤 다시 실패 / 다시 시도로 성공 ----------

def test_only_failure_is_shown(admin_client, db):
    a, = _reports(db, "")
    _job(db, "research_question", "failed", report_id=a.id)
    page = admin_client.get("/admin/system").text
    assert LINK in page and "질문 리서치 (의뢰)" in page
    assert "같은 작업이 다시 성공하거나" in page and "이 줄에서 사라져요." in page


def test_later_success_of_the_same_work_clears_it_but_keeps_the_record(admin_client, db):
    a, = _reports(db, "")
    bad = _job(db, "research_question", "failed", report_id=a.id)
    _job(db, "research_question", "done", report_id=a.id)
    page = admin_client.get("/admin/system").text
    assert LINK not in page and "같은 작업이 다시 성공하거나" not in page
    db.expire_all()
    assert db.get(AIJob, bad.id).status == "failed", "실패 기록은 지우거나 바꾸지 않는다"
    assert "질문 리서치 (의뢰)" in admin_client.get("/admin/jobs?status=failed").text.split("<tbody>")[1]


def test_success_of_other_work_does_not_hide_it(admin_client, db):
    a, b = _reports(db, "", "")
    bad = _job(db, "research_question", "failed", report_id=a.id)
    _job(db, "research_question", "done", report_id=b.id)  # 같은 종류, 다른 의뢰
    _job(db, "activity_structure", "done", raw_text="메모")  # 다른 종류
    assert _shown(db) == bad.id
    assert LINK in admin_client.get("/admin/system").text


def test_failure_after_success_is_shown_again(admin_client, db):
    a, = _reports(db, "")
    _job(db, "research_question", "failed", report_id=a.id)
    _job(db, "research_question", "done", report_id=a.id)
    assert _shown(db) is None
    again = _job(db, "research_question", "failed", report_id=a.id)
    assert _shown(db) == again.id
    assert LINK in admin_client.get("/admin/system").text


def test_retry_button_success_clears_it(app, admin_client, db, settings, fake_claude):
    """실제 길: 의뢰 → 실패 → 화면의 "다시 시도" → 대기 중에는 그대로 → 성공하면 사라진다."""
    kim = make_user(db, "kim", name="김영업")
    fake_claude.set(mode="error", stderr="Please run /login", exit_code=1)
    rid = start_question(db, kim.id, "주제", ["질문"]).id
    process_next(app.state.session_factory, app.state.runner, settings)
    assert LINK in admin_client.get("/admin/system").text
    db.expire_all()
    old = db.get(ResearchReport, rid).job_id
    assert admin_client.post(f"/research/reports/{rid}/retry", follow_redirects=False).status_code == 303
    assert _shown(db) == old, "다시 시도가 끝나기 전에는 아직 해결이 아니다"
    fake_claude.set(mode="ok", result=ANSWER)
    process_next(app.state.session_factory, app.state.runner, settings)
    db.expire_all()
    report = db.get(ResearchReport, rid)
    assert report.status == "done" and report.job_id != old
    assert _shown(db) is None
    assert LINK not in admin_client.get("/admin/system").text
    assert db.get(AIJob, old).status == "failed"


def test_generic_retry_success_clears_it(app, admin_client, db, settings, fake_claude):
    """`/jobs/{번호}/retry` 는 입력을 그대로 옮긴 새 작업을 만든다: 그것이 성공해도 사라진다."""
    p, _, _, s1, *_ = make_proposal_world(db, settings)
    bad = _job(db, "solution_draft", "failed", solution_id=s1.id)
    new = admin_client.post(f"/jobs/{bad.id}/retry").json()["job_id"]
    assert _shown(db) == bad.id
    db.get(AIJob, new).status = "done"
    db.commit()
    assert _shown(db) is None


# ---------- "확인함" (2026-12-31) ----------

def _press(client, job, **kw):
    return client.post(f"/admin/system/ai-error/{job.id}/seen", follow_redirects=False, **kw)


def test_seen_button_closes_only_that_failure_and_keeps_the_record(admin_client, db):
    a, b = _reports(db, "", "")
    older = _job(db, "research_question", "failed", report_id=a.id)
    newer = _job(db, "research_question", "failed", report_id=b.id)
    page = admin_client.get("/admin/system").text
    assert f'action="/admin/system/ai-error/{newer.id}/seen"' in page and "확인함</button>" in page
    r = _press(admin_client, newer)
    assert r.status_code == 303 and "notice=ai_error_seen" in r.headers["location"]
    page = admin_client.get("/admin/system").text  # 더 오래된 미해결 실패가 이어서 보이고, 같은 버튼으로 닫는다
    assert LINK in page and f"/ai-error/{older.id}/seen" in page and f"/ai-error/{newer.id}/seen" not in page
    _press(admin_client, older)
    page = admin_client.get("/admin/system").text
    assert LINK not in page and "/ai-error/" not in page
    db.expire_all()
    assert [db.get(AIJob, j.id).status for j in (older, newer)] == ["failed", "failed"]
    assert admin_client.get("/admin/jobs?status=failed").text.split("<tbody>")[1].count("질문 리서치 (의뢰)") >= 2


def test_seen_failure_comes_back_when_the_same_work_fails_again(admin_client, db):
    a, = _reports(db, "")
    first = _job(db, "research_question", "failed", report_id=a.id)
    _press(admin_client, first)
    _press(admin_client, first)  # 두 번 눌러도 같다
    assert _shown(db) is None
    assert db.get(AppSetting, SEEN_KEY).value == [first.id]
    again = _job(db, "research_question", "failed", report_id=a.id)
    assert _shown(db) == again.id
    assert LINK in admin_client.get("/admin/system").text


def test_seen_does_not_bring_back_an_earlier_failure_of_the_same_work(admin_client, db):
    a, = _reports(db, "")
    _job(db, "research_question", "failed", report_id=a.id)
    last = _job(db, "research_question", "failed", report_id=a.id)
    _press(admin_client, last)
    assert _shown(db) is None


def test_seen_needs_an_admin_and_a_failed_job(admin_client, user_client, db):
    a, = _reports(db, "")
    done, bad = _job(db, "research_question", "done", report_id=a.id), _job(db, "research_question", "failed", report_id=a.id)
    assert _press(user_client, bad).status_code == 403
    assert _press(admin_client, done).status_code == 404
    assert admin_client.post("/admin/system/ai-error/9999/seen").status_code == 404
    assert _shown(db) == bad.id and db.get(AppSetting, SEEN_KEY) is None


# ---------- 그 작업의 화면으로 가는 링크 (2026-12-31) ----------

def test_link_opens_the_research_run(admin_client, db):
    a, = _reports(db, "")
    _job(db, "research_question", "failed", report_id=a.id)
    assert f'<a class="button small" href="/research/runs/{a.run_id}">해당 화면 열기</a>' in admin_client.get("/admin/system").text


def test_link_is_left_out_for_someone_elses_draft(admin_client, db):
    """활동 기록 초안은 요청한 사람만 열 수 있다: 관리자가 요청한 것이 아니면 열리지 않는 링크를 두지 않는다."""
    _job(db, "activity_structure", "failed", raw_text="메모")
    page = admin_client.get("/admin/system").text
    assert LINK in page and "해당 화면 열기" not in page and "확인함</button>" in page


# ---------- 여러 실패, 같은 작업의 기준 ----------

def test_older_unresolved_failure_comes_back_when_the_newest_is_resolved(db):
    a, b = _reports(db, "", "")
    older = _job(db, "research_question", "failed", report_id=a.id)
    newer = _job(db, "research_question", "failed", report_id=b.id)
    assert _shown(db) == newer.id
    _job(db, "research_question", "done", report_id=b.id)
    assert _shown(db) == older.id


def test_same_record_other_kind_is_other_work(db, settings):
    p, *_ = make_proposal_world(db, settings)
    bad = _job(db, "proposal_outline", "failed", proposal_id=p.id)
    _job(db, "proposal_chat", "done", proposal_id=p.id)
    assert _shown(db) == bad.id
    _job(db, "proposal_outline", "done", proposal_id=p.id, instruction="짧게")  # 지시가 달라도 같은 제안 건의 같은 작업
    assert _shown(db) is None


def _slides(p, n):
    p.outline = {"title": "제안서", "slides": [{"kind": "bullets", "title": f"{i}장"} for i in range(n)]}


def test_slide_rewrite_is_matched_by_slide_number(admin_client, db, settings):
    p, *_ = make_proposal_world(db, settings)
    _slides(p, 8)
    db.commit()
    bad = _job(db, "proposal_slide", "failed", proposal_id=p.id, index=3, instruction="", base={})
    _job(db, "proposal_slide", "done", proposal_id=p.id, index=5, instruction="", base={})  # 같은 제안 건의 다른 장
    assert _shown(db) == bad.id
    assert LINK in admin_client.get("/admin/system").text
    _job(db, "proposal_slide", "done", proposal_id=p.id, index=3, instruction="더 짧게", base={"title": "x"})  # 지시·원본이 달라도 같은 장
    assert _shown(db) is None
    assert LINK not in admin_client.get("/admin/system").text


def test_same_slide_number_of_another_proposal_is_other_work(db, settings):
    p, c, *_ = make_proposal_world(db, settings)
    other = Proposal(customer_id=c.id)
    db.add(other)
    _slides(p, 8)
    db.commit()
    bad = _job(db, "proposal_slide", "failed", proposal_id=p.id, index=3)
    _job(db, "proposal_slide", "done", proposal_id=other.id, index=3)
    assert _shown(db) == bad.id


def test_slide_job_without_a_number_is_not_hidden(db, settings):
    """장 번호가 없는 옛 줄: 어느 장인지 모르므로 다른 장의 성공으로 지우지 않고, 그 줄의 성공이 다른 장의 실패를 지우지도 않는다."""
    p, *_ = make_proposal_world(db, settings)
    _slides(p, 8)
    db.commit()
    third = _job(db, "proposal_slide", "failed", proposal_id=p.id, index=3)
    _job(db, "proposal_slide", "done", proposal_id=p.id)
    assert _shown(db) == third.id
    unknown = _job(db, "proposal_slide", "failed", proposal_id=p.id)
    _job(db, "proposal_slide", "done", proposal_id=p.id, index=3)
    assert _shown(db) == unknown.id
    db.delete(p)  # 제안 건이 지워지면 장 번호를 몰라도 다시 할 수 없다
    db.commit()
    assert _shown(db) is None


@pytest.mark.parametrize("kind", ["proposal_directions", "proposal_chat", "proposal_outline"])
def test_proposal_work_without_slides_is_not_hidden_by_a_slide(db, settings, kind):
    """장이 없는 제안서 작업은 지금처럼 제안 건으로 견준다. 구성안이 아직 없어도 실패가 보이고, 한 장 다시 쓰기의 성공이 지우지 않는다."""
    p, *_ = make_proposal_world(db, settings)
    bad = _job(db, kind, "failed", proposal_id=p.id)
    _job(db, "proposal_slide", "done", proposal_id=p.id, index=3)
    assert p.outline is None and _shown(db) == bad.id
    _job(db, kind, "done", proposal_id=p.id)
    assert _shown(db) is None


def test_slide_that_no_longer_exists_is_not_shown(db, settings):
    p, *_ = make_proposal_world(db, settings)
    _slides(p, 4)
    db.commit()
    bad = _job(db, "proposal_slide", "failed", proposal_id=p.id, index=3)
    assert _shown(db) == bad.id  # 마지막 장
    _slides(p, 3)
    db.commit()
    assert _shown(db) is None


def test_weekly_area_is_matched_by_area_not_by_report(db):
    """주간 조사는 매주 새 보고서다: 이번 주 같은 분야가 성공하면 지난주 실패는 해결, 다른 분야의 성공은 아니다."""
    last_tech, = _reports(db, "tech", kind="area")
    tech, policy = _reports(db, "tech", "policy", kind="area")
    bad = _job(db, "research_area", "failed", report_id=last_tech.id)
    _job(db, "research_area", "done", report_id=policy.id)
    assert _shown(db) == bad.id
    _job(db, "research_area", "done", report_id=tech.id)
    assert _shown(db) is None


@pytest.mark.parametrize("kind,first,second", [
    ("activity_structure", {"raw_text": "메모 하나"}, {"raw_text": "메모 둘"}),
    ("research_keywords", {}, {}),
    ("research_suggest", {"report_id": 1}, {"report_id": 2}),
    ("dept_opp_themes", {"run_id": 1}, {"run_id": 2}),
])
def test_work_without_a_record_is_matched_by_kind(db, kind, first, second):
    bad = _job(db, kind, "failed", **first)
    assert _shown(db) == bad.id
    _job(db, kind, "done", **second)
    assert _shown(db) is None


def test_failure_that_can_no_longer_be_redone_is_not_shown(db, settings):
    p, *_ = make_proposal_world(db, settings)
    a, = _reports(db, "")
    intake = Intake(status="failed")
    db.add(intake)
    db.commit()
    first = _job(db, "proposal_outline", "failed", proposal_id=p.id)
    second = _job(db, "research_question", "failed", report_id=a.id)
    third = _job(db, "intake_analyze", "failed", intake_id=intake.id)
    assert _shown(db) == third.id
    intake.status = "discarded"
    db.commit()
    assert _shown(db) == second.id
    db.delete(a)
    db.commit()
    assert _shown(db) == first.id
    db.delete(p)
    db.commit()
    assert _shown(db) is None


def test_alignment_check_is_matched_by_type_and_number(db, settings):
    _, c, *_ = make_proposal_world(db, settings)
    opp = Opportunity(name="기회", customer_id=c.id)
    db.add(opp)
    db.commit()
    bad = _job(db, "alignment_check", "failed", target_type="opportunity", target_id=opp.id)
    _job(db, "alignment_check", "done", target_type="solution", target_id=opp.id)  # 번호만 같은 다른 대상
    assert _shown(db) == bad.id
    opp.stage = "lost"  # 끝난 영업기회는 점검하지 않는다
    db.commit()
    assert _shown(db) is None


def test_unknown_target_and_ping(db):
    bad = _job(db, "research_area", "failed")  # 대상을 알 수 없는 옛 줄은 숨기지 않는다
    assert _shown(db) == bad.id
    _job(db, "ai_ping", "failed")  # 연결 확인은 아래 "AI 연결 확인" 카드가 보인다
    assert _shown(db) == bad.id


def test_records_name_known_kinds():
    assert set(RECORDS) <= set(labels.JOB_KINDS)
