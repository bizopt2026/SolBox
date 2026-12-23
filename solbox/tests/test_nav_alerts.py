"""왼쪽 숫자 = 내가 확인할 것, 위쪽 숫자 = 지금 AI 가 하는 것 (2026-12-23 사용자 "동일 내용으로 알림이 옴 … 정리해줘").

끝난 올린 파일 정리는 위쪽 "AI 진행" 에 되풀이하지 않고 받은 함에만 보인다. 실패한 정리와 다른 작업의 결과로 가는 길은 위쪽에 남는다."""
import re
from datetime import datetime

import pytest
from sqlalchemy import select

from app import ontology
from app.models import AIJob, Intake, User


def _kim(db):
    return db.scalars(select(User).where(User.username == "kim")).one()


def _job(db, kind, status, user, **inp):
    done = status in ("done", "failed")
    j = AIJob(kind=kind, status=status, requester_id=user.id, input=inp, finished_at=datetime.now() if done else None)
    db.add(j)
    db.flush()
    return j


def _intake(db, user, status, job_status):
    """정리 작업이 이어진 묶음 하나."""
    it = Intake(status=status, created_by_id=user.id)
    db.add(it)
    db.flush()
    it.job_id = _job(db, "intake_analyze", job_status, user, intake_id=it.id).id
    db.commit()
    return it


def _tray(client):
    m = re.search(r'<details class="jobtray">.*?</details>', client.get("/").text, re.S)
    return m.group(0) if m else ""


def _badge(client):
    side = client.get("/").text.split('<aside class="side"', 1)[1].split("</aside>", 1)[0]
    m = re.search(r'받은 함 <span class="nav-badge"[^>]*>(\d+)</span>', side)
    return int(m.group(1)) if m else 0


def _aistat(client):
    return re.search(r'<(?:a|span) class="(aistat[^"]*)" ?[^>]*>', client.get("/").text).group(1)


def test_finished_file_cleanup_is_only_in_the_inbox(user_client, db):
    kim = _kim(db)
    _intake(db, kim, "ready", "done")
    _intake(db, kim, "applied", "done")
    assert _tray(user_client) == "", "끝난 정리뿐이면 위쪽에 아무것도 없다"
    assert _badge(user_client) == 1, "확인할 것만 받은 함 숫자로"


def test_running_file_cleanup_is_on_top_and_not_in_the_inbox_badge(user_client, db):
    it = _intake(db, _kim(db), "analyzing", "running")
    tray = _tray(user_client)
    assert "AI 진행" in tray and "진행 중 1개" in tray and f'href="/intake/{it.id}?from=tray"' in tray
    assert _badge(user_client) == 0


@pytest.mark.parametrize("job_status", ["failed", "done"])  # 음성을 받아쓰지 못하면 작업은 done, 묶음만 failed
def test_failed_file_cleanup_stays_on_top(user_client, db, job_status):
    it = _intake(db, _kim(db), "failed", job_status)
    tray = _tray(user_client)
    assert f'href="/intake/{it.id}?from=tray"' in tray and "실패" in tray and "완료" not in tray and "진행 중" not in tray


def test_old_failure_leaves_after_the_file_is_cleaned_again(user_client, db):
    kim = _kim(db)
    it = _intake(db, kim, "failed", "failed")
    it.job_id = _job(db, "intake_analyze", "done", kim, intake_id=it.id).id
    it.status = "ready"
    db.commit()
    assert _tray(user_client) == "" and _badge(user_client) == 1


def test_other_finished_jobs_keep_their_way_to_the_result(user_client, db):
    kim = _kim(db)
    for _ in range(_tray_limit()):  # 끝난 정리가 자리를 차지하지 않는다
        _intake(db, kim, "ready", "done")
    _job(db, "research_question", "running", kim)
    _job(db, "solution_draft", "done", kim, solution_id=3)
    for _ in range(3):
        _intake(db, kim, "ready", "done")
    tray = _tray(user_client)
    assert "올린 파일 정리" not in tray and 'href="/solutions/3?from=tray"' in tray and 'href="/research?from=tray"' in tray
    assert tray.index("진행 중</li>") < tray.index("/research") < tray.index("최근 끝난 작업") < tray.index("/solutions/3")


def _tray_limit():
    from app.main import TRAY_LIMIT
    return TRAY_LIMIT


def test_running_jobs_are_counted_before_newer_finished_ones(user_client, db):
    kim = _kim(db)
    _job(db, "research_question", "running", kim)
    for n in range(_tray_limit() + 1):
        _job(db, "solution_draft", "done", kim, solution_id=n + 1)
    db.commit()
    assert "진행 중 1개" in _tray(user_client)


def test_ai_status_does_not_repeat_my_own_running_count(app, user_client, db):
    app.state.settings.ai_worker_enabled = True
    kim = _kim(db)
    _job(db, "research_question", "running", kim)
    db.commit()
    assert _aistat(user_client) == "aistat busy quiet", "도는 작업이 모두 내 것이면 점만"
    db.add(AIJob(kind="solution_draft", status="pending", input={}))  # 남의 작업이 줄을 서면 글을 보인다
    db.commit()
    assert _aistat(user_client) == "aistat busy"


def test_menu_name_is_different_from_the_top_tray():
    item = next(i for i in ontology.NAV_ITEMS if i.path == "ai/threads")
    assert item.label == "AI 대화" and [n for n, _h, _k in ontology.NAV_SCOPES["ai/threads"]] == ["대화", "반영 대기"]
