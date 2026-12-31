"""AI 대기 안내: 종류별 예상 시간과 서버가 계산한 경과 시간."""
from datetime import datetime, timedelta

import pytest

from app import labels, ontology
from app.ai.queue import enqueue
from app.models import User

pytestmark = pytest.mark.usefixtures("worker_on")  # 처리기가 켜진 서버의 대기·진행 화면을 본다


def _job(db, kind="solution_draft", **kw):
    kim = db.query(User).filter_by(username="kim").one()
    j = enqueue(db, kind, {}, kim.id)
    for k, v in kw.items():
        setattr(j, k, v)
    db.commit()
    return j


def test_expected_texts_cover_every_job_kind():
    assert labels.JOB_EXPECTED["activity_structure"] == "보통 20초 안에"
    assert labels.JOB_EXPECTED["solution_draft"] == "보통 30초 안에"
    assert labels.JOB_EXPECTED["research_area"] == "분야마다 1~2분"
    assert labels.JOB_EXPECTED["ai_ping"] == "보통 10초 안에"
    assert set(labels.JOB_EXPECTED) | set(ontology.JOB_TIMED) == set(labels.JOB_KINDS)
    assert not set(labels.JOB_EXPECTED) & set(ontology.JOB_TIMED)  # 제안 작업은 끝난 작업의 실제 시간을 보인다 (`app/job_progress.py`)


@pytest.mark.parametrize("seconds, text", [(0, "0초"), (35, "35초"), (59, "59초"), (60, "1분"), (95, "1분 35초"), (-5, "0초")])
def test_elapsed_text(seconds, text):
    now = datetime(2026, 11, 18, 12, 0, 0)
    assert labels.elapsed_text(now - timedelta(seconds=seconds), now) == text + " 경과"


def test_wait_detail_combines_expected_and_elapsed():
    now = datetime(2026, 11, 18, 12, 0, 0)
    class J:  # noqa: D401
        kind = "activity_structure"; started_at = now - timedelta(seconds=35)
    assert labels.wait_detail(J, now) == "(보통 20초 안에 끝나요 · 35초 경과)"
    J.kind = "research_area"
    assert labels.wait_detail(J, now) == "(분야마다 1~2분 · 35초 경과)"
    J.kind = "nope"
    assert labels.wait_detail(J, now) == "(35초 경과)"
    J.started_at = None
    assert labels.wait_detail(J, now) == ""


def test_job_status_fragment_shows_expected_and_elapsed(user_client, db, monkeypatch):
    now = datetime(2026, 11, 18, 12, 0, 0)

    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    monkeypatch.setattr(labels, "datetime", FrozenDatetime)
    j = _job(db, "solution_draft", status="running", started_at=now - timedelta(seconds=35))
    html = user_client.get(f"/jobs/{j.id}/status").text
    assert "AI가 작성 중이에요… (보통 30초 안에 끝나요 · 35초 경과)" in html


def test_pending_job_explains_the_queue(user_client, db):
    """앞에 아무 작업이 없으면 "곧 시작해요" (베타 사전 점검 2026-11-27: 앞이 비었는데 "앞 작업이 끝나면"이라고 했다). 앞이 있으면 test_generic_wait_text…"""
    j = _job(db)
    assert "AI 대기 1번째 (곧 시작해요)" in user_client.get(f"/jobs/{j.id}/status").text


def test_research_status_keeps_going_note_and_queue_hint(admin_client, user_client, db):
    from app.models import ResearchRun
    from tests.conftest import make_topics

    make_topics(db)
    admin_client.post("/research/run")
    run = db.query(ResearchRun).one()
    html = user_client.get(f"/research/runs/{run.id}/status").text
    assert "다른 화면으로 가도 조사는 계속 진행돼요." in html
    assert "AI 대기 1번째" in html and "앞 작업이 끝나면 시작해요" in html
