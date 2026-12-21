"""리서치 결과 화면의 "이어서 묻기" (2026-12-21, `POST /research/runs/{id}/follow-up`): 끝난 질문 리서치에 후속 질문을 붙이면
앞선 질문·답을 맥락으로 넘긴 새 질문 리서치가 돌고, 답은 원래 실행 화면에 이어 붙는다. 의뢰와 같은 한도·사내망 거절·CSRF·이스케이프."""
from __future__ import annotations

import json
import re

import pytest

from app import research
from app.ai.queue import process_next
from app.models import AIJob, ResearchReport, ResearchRun, User
from app.research import FOLLOW_UP_KEY, QuestionProblem, follow_ups, start_follow_up, start_question
from tests.conftest import make_user

FIRST = {"title": "EdgeDC", "answers": [{"no": 1, "answer": "KT클라우드가 모듈형 DC 를 발표했어요.",
                                        "sources": [{"title": "기사", "url": "https://news.example.test/kt", "opened": True}]}], "insights": []}
SECOND = {"title": "후속", "answers": [{"no": 1, "answer": "첫 모듈은 2027년에 들어선다고 해요.",
                                       "sources": [{"title": "발표", "url": "https://news.example.test/plan", "opened": True}]}], "insights": ["일정 확인"]}


def _drain(app, settings):
    while process_next(app.state.session_factory, app.state.runner, settings):
        pass


def _csrf(client, run_id) -> str:
    page = client.get(f"/research/runs/{run_id}").text
    return re.search(r'name="csrf" value="([^"]+)"', page).group(1)


@pytest.fixture
def done_root(app, db, user_client, settings, fake_claude):
    """kim(user_client) 이 의뢰해 끝난 질문 리서치."""
    kim = db.query(User).filter_by(username="kim").one()
    fake_claude.set(mode="ok", result=json.dumps(FIRST, ensure_ascii=False))
    report = start_question(db, kim.id, "EdgeDC 사업 검토", ["KT클라우드의 모듈형 DC 계획은?"])
    _drain(app, settings)
    db.expire_all()
    return db.get(ResearchReport, report.id)


def test_follow_up_form_shows_on_done_question_run(user_client, done_root):
    page = user_client.get(f"/research/runs/{done_root.run_id}").text
    assert 'id="follow-up"' in page and f'action="/research/runs/{done_root.run_id}/follow-up"' in page
    assert "고객사명·개인정보는 넣지 마세요" in page and "솔박스 사용자 모두가 봐요" in page


def test_follow_up_runs_with_context_and_appends_to_root(app, db, user_client, done_root, settings, fake_claude):
    run_id = done_root.run_id
    r = user_client.post(f"/research/runs/{run_id}/follow-up", data={"csrf": _csrf(user_client, run_id), "questions": "첫 모듈은 언제 들어서나?"},
                         follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith(f"/research/runs/{run_id}?notice=follow_up_started")
    fu = follow_ups(db, done_root.id)
    assert len(fu) == 1
    req = fu[0].request
    assert req[FOLLOW_UP_KEY] == done_root.id and req["topic"] == "EdgeDC 사업 검토" and req["via"] == research.QUESTION_VIA_WEB
    assert req["context"] == [{"question": "KT클라우드의 모듈형 DC 계획은?", "answer": "KT클라우드가 모듈형 DC 를 발표했어요."}]
    assert fu[0].run_id != run_id and db.get(AIJob, fu[0].job_id).kind == research.QUESTION_JOB_KIND
    fake_claude.set(mode="ok", result=json.dumps(SECOND, ensure_ascii=False))
    _drain(app, settings)
    stdin = fake_claude.calls()[-1]["stdin"]
    assert "앞선 조사" in stdin and "앞선 답: KT클라우드가 모듈형 DC 를 발표했어요." in stdin and "이번 후속 질문:\n1. 첫 모듈은 언제 들어서나?" in stdin
    page = user_client.get(f"/research/runs/{run_id}").text
    assert "KT클라우드가 모듈형" in page and "첫 모듈은 2027년에 들어선다고 해요." in page and f'id="fu-{fu[0].id}"' in page
    listing = user_client.get("/research").text
    assert listing.count("질문 리서치 · EdgeDC 사업 검토") == 1  # 후속은 목록에 따로 나오지 않는다
    r = user_client.get(f"/research/runs/{fu[0].run_id}", follow_redirects=False)  # 후속 실행 주소는 원래 화면의 그 자리로
    assert r.status_code == 303 and r.headers["location"] == f"/research/runs/{run_id}#fu-{fu[0].id}"


def test_second_follow_up_gets_earlier_follow_up_as_context(app, db, done_root, settings, fake_claude):
    kim = db.query(User).filter_by(username="kim").one()
    start_follow_up(db, kim.id, done_root, ["첫 모듈은 언제?"], research.QUESTION_VIA_WEB)
    fake_claude.set(mode="ok", result=json.dumps(SECOND, ensure_ascii=False))
    _drain(app, settings)
    db.expire_all()
    report = start_follow_up(db, kim.id, db.get(ResearchReport, done_root.id), ["용량은?"], research.QUESTION_VIA_WEB)
    assert [c["question"] for c in report.request["context"]] == ["KT클라우드의 모듈형 DC 계획은?", "첫 모듈은 언제?"]


def test_follow_up_counts_in_limits(db, user_client, done_root, monkeypatch):
    monkeypatch.setattr(research, "QUESTION_OPEN_PER_USER", 1)
    run_id = done_root.run_id
    ok = user_client.post(f"/research/runs/{run_id}/follow-up", data={"csrf": _csrf(user_client, run_id), "questions": "하나"}, follow_redirects=False)
    assert ok.status_code == 303
    r = user_client.post(f"/research/runs/{run_id}/follow-up", data={"csrf": _csrf(user_client, run_id), "questions": "둘"})
    assert r.status_code == 400 and "진행 중" in r.text and "둘" in r.text
    assert len(follow_ups(db, done_root.id)) == 1


def test_follow_up_refuses_internal_address_bad_csrf_and_unfinished_root(app, db, user_client, done_root):
    run_id = done_root.run_id
    r = user_client.post(f"/research/runs/{run_id}/follow-up", data={"csrf": _csrf(user_client, run_id), "questions": "http://sapprd:8000/ 매출 비교"})
    assert r.status_code == 400 and "사내망 주소" in r.text
    assert user_client.post(f"/research/runs/{run_id}/follow-up", data={"csrf": "wrong" * 8, "questions": "질문"}, follow_redirects=False).status_code == 403
    assert follow_ups(db, done_root.id) == []
    kim = db.query(User).filter_by(username="kim").one()
    pending = start_question(db, kim.id, "다른 주제", ["질문"])
    with pytest.raises(QuestionProblem, match="끝난 뒤"):
        start_follow_up(db, kim.id, pending, ["후속"], research.QUESTION_VIA_WEB)


def test_follow_up_only_on_question_runs(app, db, user_client):
    from tests.conftest import make_topics
    from app.research import start_run

    make_topics(db)
    weekly = start_run(db, "manual", None)
    tok = _csrf(user_client, weekly.id) if 'name="csrf"' in user_client.get(f"/research/runs/{weekly.id}").text else "x" * 32
    r = user_client.post(f"/research/runs/{weekly.id}/follow-up", data={"csrf": tok, "questions": "질문"}, follow_redirects=False)
    assert r.status_code in (403, 404)
    assert 'id="follow-up"' not in user_client.get(f"/research/runs/{weekly.id}").text


def test_follow_up_text_is_escaped(app, db, user_client, done_root, settings, fake_claude):
    run_id = done_root.run_id
    evil = '<script>alert("x")</script> 후속'
    r = user_client.post(f"/research/runs/{run_id}/follow-up", data={"csrf": _csrf(user_client, run_id), "questions": evil}, follow_redirects=False)
    assert r.status_code == 303
    page = user_client.get(f"/research/runs/{run_id}").text
    assert "<script>alert" not in page and "&lt;script&gt;" in page


def test_follow_up_needs_login(app, client, done_root):
    r = client.post(f"/research/runs/{done_root.run_id}/follow-up", data={"csrf": "x" * 32, "questions": "q"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")


@pytest.mark.ai_gate
def test_follow_up_refused_when_ai_off_keeps_text(app, db, user_client, done_root):
    run_id = done_root.run_id
    tok = _csrf(user_client, run_id)
    app.state.settings.ai_worker_enabled = False
    r = user_client.post(f"/research/runs/{run_id}/follow-up", data={"csrf": tok, "questions": "꺼졌을 때 쓴 질문"})
    assert r.status_code == 409 and "꺼졌을 때 쓴 질문" in r.text and "AI가 꺼져 있어" in r.text
    assert follow_ups(db, done_root.id) == []


def test_other_users_see_follow_ups(app, db, user_client, done_root):
    from tests.conftest import _logged_in_client

    run_id = done_root.run_id
    user_client.post(f"/research/runs/{run_id}/follow-up", data={"csrf": _csrf(user_client, run_id), "questions": "공개 후속"}, follow_redirects=False)
    lee = _logged_in_client(app, db, "lee", "user")
    assert "공개 후속" in lee.get(f"/research/runs/{run_id}").text  # 원래 결과와 같은 공개 범위 (모두)
