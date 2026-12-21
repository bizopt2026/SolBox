"""웹 화면의 질문 리서치 의뢰 (2026-12-21, app/routers/research.py 의 `/research/ask`): 일반 사용자도 리서치를 직접 의뢰한다.
의뢰는 명령줄 `research-ask` 와 같은 `research.start_question` 을 부른다 (글 검사·남용 제한은 tests/test_research_question.py)."""
from __future__ import annotations

import re

import pytest

from app import research
from app.models import AIJob, ResearchReport, ResearchRun, User
from app.research import QuestionProblem, clean_question_request, internal_address


def _csrf(client) -> str:
    page = client.get("/research/ask").text
    return re.search(r'name="csrf" value="([^"]+)"', page).group(1)


def _form(client=None, **kw):
    data = {"topic": "EdgeDC 사업 검토", "questions": "KT클라우드의 모듈형 DC 계획은?\n가스터빈 자가발전 제도는?", "due": "", **kw}
    if client is not None and "csrf" not in kw:
        data["csrf"] = _csrf(client)
    return data


def test_list_shows_ask_button_to_plain_user(user_client):
    page = user_client.get("/research").text
    assert 'href="/research/ask"' in page and "질문 리서치 의뢰" in page
    assert 'href="/admin/research"' not in page  # 설정은 여전히 관리자만


def test_ask_page_opens_for_plain_user(user_client):
    r = user_client.get("/research/ask")
    assert r.status_code == 200 and 'action="/research/ask"' in r.text and 'name="questions"' in r.text
    assert "리서치 목록에서 볼 수 있어요" in r.text  # 결과가 모두에게 보인다는 안내
    assert "고객사명·개인정보는 넣지 마세요" in r.text and "결과 전체 공개, 외부 검색됨" in r.text  # 보안팀 안내 문구 (2026-12-21)


def test_plain_user_can_ask_question_research(user_client, db):
    r = user_client.post("/research/ask", data=_form(user_client), follow_redirects=False)
    assert r.status_code == 303
    run = db.query(ResearchRun).one()
    assert r.headers["location"].startswith(f"/research/runs/{run.id}") and "question_started" in r.headers["location"]
    kim = db.query(User).filter_by(username="kim").one()
    assert run.trigger == research.QUESTION_TRIGGER and run.requester_id == kim.id
    report = db.query(ResearchReport).one()
    assert report.request["via"] == research.QUESTION_VIA_WEB
    assert report.request["questions"] == ["KT클라우드의 모듈형 DC 계획은?", "가스터빈 자가발전 제도는?"]
    job = db.get(AIJob, report.job_id)
    assert job.kind == research.QUESTION_JOB_KIND and job.requester_id == kim.id
    page = user_client.get(r.headers["location"]).text
    assert "질문 리서치를 의뢰했어요" in page


def test_bad_request_keeps_text_and_saves_nothing(user_client, db):
    r = user_client.post("/research/ask", data=_form(user_client, questions="\n".join(f"질문 {i}" for i in range(6))))
    assert r.status_code == 400 and "5개까지" in r.text and "질문 5" in r.text and "EdgeDC 사업 검토" in r.text
    assert db.query(ResearchRun).count() == 0 and db.query(AIJob).count() == 0


def test_limits_apply_to_web_requests(user_client, db, monkeypatch):
    monkeypatch.setattr(research, "QUESTION_OPEN_PER_USER", 1)
    assert user_client.post("/research/ask", data=_form(user_client), follow_redirects=False).status_code == 303
    r = user_client.post("/research/ask", data=_form(user_client, topic="다른 주제"))
    assert r.status_code == 400 and "진행 중" in r.text
    assert db.query(ResearchRun).count() == 1


def test_ask_needs_login(client, db):
    r = client.post("/research/ask", data=_form(csrf="x" * 32), follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    assert db.query(ResearchRun).count() == 0


def test_weekly_run_and_retry_stay_admin_only(user_client):
    assert user_client.post("/research/run", follow_redirects=False).status_code == 403
    assert user_client.post("/research/reports/1/retry", follow_redirects=False).status_code == 403


@pytest.mark.ai_gate
def test_ask_refused_when_ai_off_keeps_text(app, user_client, db):
    app.state.settings.ai_worker_enabled = False
    r = user_client.post("/research/ask", data=_form(user_client))
    assert r.status_code == 409 and "EdgeDC 사업 검토" in r.text and "가스터빈 자가발전 제도는?" in r.text
    assert db.query(ResearchRun).count() == 0 and db.query(AIJob).count() == 0


# ---------- 보안팀 필수 (2026-12-21) ----------

def test_ask_refuses_missing_or_wrong_csrf(user_client, db):
    _csrf(user_client)  # 세션에 토큰은 있다
    assert user_client.post("/research/ask", data=_form(), follow_redirects=False).status_code == 403
    assert user_client.post("/research/ask", data=_form(csrf="wrong" * 8), follow_redirects=False).status_code == 403
    assert db.query(ResearchRun).count() == 0 and db.query(AIJob).count() == 0


def test_csrf_token_is_per_session(app, user_client, db):
    from tests.conftest import _logged_in_client

    other = _logged_in_client(app, db, "lee", "user")
    token = _csrf(user_client)
    _csrf(other)
    assert other.post("/research/ask", data=_form(csrf=token), follow_redirects=False).status_code == 403
    assert db.query(ResearchRun).count() == 0


@pytest.mark.parametrize("text", [
    "http://10.1.2.3/wiki 의 내용은?", "192.168.0.15 서버 설정은?", "172.20.1.1 에 무엇이 있나?", "172.31.255.255",
    "http://127.0.0.1:8443/research", "localhost:8443 화면", "http://wiki.intranet/page", "erp.corp 사용법", "nas.local 백업",
    "169.254.1.1",
])
def test_internal_address_found(text):
    assert internal_address(text) is not None


@pytest.mark.parametrize("text", [
    "KT클라우드의 모듈형 DC 계획은?", "8.8.8.8 은 누구의 DNS 인가?", "172.32.0.1 대역", "버전 1.2.3 출시일", "https://www.kt.com 공지",
    "localhosting 업체", "2026.12.21 발표",
])
def test_public_text_not_internal(text):
    assert internal_address(text) is None


def test_internal_domains_from_settings():
    assert internal_address("https://wiki.intra.example.co.kr/x 정리", ["intra.example.co.kr"]) == "intra.example.co.kr"
    assert internal_address("intra.example.co.kr 소개", [".INTRA.example.co.kr"]) == "intra.example.co.kr"
    assert internal_address("myintra.example.co.kr", ["intra.example.co.kr"]) is None  # 다른 도메인
    with pytest.raises(QuestionProblem, match="사내망 주소"):
        clean_question_request("주제", ["사내 위키 wiki.intra.example.co.kr 요약"], "", internal_domains=["intra.example.co.kr"])
    with pytest.raises(QuestionProblem, match="사내망 주소"):
        clean_question_request("10.0.0.5 서버", ["질문"], "")  # 주제도 본다


def test_web_ask_refuses_internal_address_and_keeps_text(app, user_client, db):
    r = user_client.post("/research/ask", data=_form(user_client, questions="http://192.168.10.20/erp 매출 화면 요약"))
    assert r.status_code == 400 and "사내망 주소" in r.text and "192.168.10.20/erp" in r.text
    app.state.settings.research_internal_domains = ["intra.example.co.kr"]
    r = user_client.post("/research/ask", data=_form(user_client, questions="wiki.intra.example.co.kr 정리"))
    assert r.status_code == 400 and "사내망 주소" in r.text
    assert db.query(ResearchRun).count() == 0 and db.query(AIJob).count() == 0


def test_question_text_is_escaped(user_client, db):
    evil = '<script>alert("x")</script> 질문'
    r = user_client.post("/research/ask", data=_form(user_client, topic='<b onmouseover="x">주제</b>', questions=evil), follow_redirects=False)
    assert r.status_code == 303
    run = user_client.get(r.headers["location"]).text
    assert "<script>alert" not in run and "&lt;script&gt;" in run
    assert "<b onmouseover" not in run and "&lt;b onmouseover" in run
    listing = user_client.get("/research").text
    assert "<b onmouseover" not in listing and "&lt;b onmouseover" in listing
    # 오류로 다시 그린 폼도 쓴 글을 이스케이프한다
    r = user_client.post("/research/ask", data=_form(user_client, questions=evil + "\n" + "\n".join(f"질문 {i}" for i in range(5))))
    assert r.status_code == 400 and "<script>alert" not in r.text and "&lt;script&gt;" in r.text
