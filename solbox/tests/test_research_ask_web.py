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
    assert 'href="/research/ask"' in page and "질문 리서치 맡기기" in page
    assert 'href="/admin/research"' not in page  # 설정은 여전히 관리자만


def test_ask_page_opens_for_plain_user(user_client):
    r = user_client.get("/research/ask")
    assert r.status_code == 200 and 'action="/research/ask"' in r.text and 'name="questions"' in r.text
    assert r.text.count("모두가 볼 수 있어요") == 1  # 결과가 모두에게 보인다는 안내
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
    "KT클라우드의 모듈형 DC 계획은?", "8.8.8.8 은 누구의 DNS 인가?", "172.32.0.1 대역", "버전 1.2.3 출시일", "https://news.example.test 공지",
    "localhosting 업체", "2026.12.21 발표",
])
def test_public_text_not_internal(text):
    assert internal_address(text) is None


def test_internal_domains_from_settings():
    assert internal_address("https://wiki.intra.example.test/x 정리", ["intra.example.test"]) is not None
    assert internal_address("intra.example.test 소개", [".INTRA.example.test"]) is not None
    assert internal_address("myintra.example.test", ["intra.example.test"]) is None  # 다른 도메인
    with pytest.raises(QuestionProblem, match="사내망 주소"):
        clean_question_request("주제", ["사내 위키 wiki.intra.example.test 요약"], "", internal_domains=["intra.example.test"])
    with pytest.raises(QuestionProblem, match="사내망 주소"):
        clean_question_request("10.0.0.5 서버", ["질문"], "")  # 주제도 본다


def test_web_ask_refuses_internal_address_and_keeps_text(app, user_client, db):
    r = user_client.post("/research/ask", data=_form(user_client, questions="http://192.168.10.20/erp 매출 화면 요약"))
    assert r.status_code == 400 and "사내망 주소" in r.text and "192.168.10.20/erp" in r.text
    app.state.settings.research_internal_domains = ["intra.example.test"]
    r = user_client.post("/research/ask", data=_form(user_client, questions="wiki.intra.example.test 정리"))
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


# ---------- 보안팀 2차 (2026-12-21): 점 없는 호스트·IPv6·숫자 IP 변형·결과 출처 ----------

@pytest.mark.parametrize("text", [
    "http://sapprd:8000/sap/bc 화면", "http://intranet/ 공지", "https://groupware/mail", "//erp/login", "sapprd:8000 접속",
    "http://user@sapprd/x", "http://[::1]:8443/", "[fe80::1] 장비", "fd12:3456:789a::1 서버", "::1 로 접속", "http://[::ffff:10.0.0.1]/",
    "::ffff:192.168.0.1", "fec0::1", "http://2130706433/", "2130706433", "http://0x7f000001/", "0x7f000001", "http://0177.0.0.1/",
    "0177.0.0.1", "http://127.1/", "127.1 에서", "127.0.1 주소", "http://10.1/", "http://0xa.0x1.0x2.0x3/", "http://3232235777:80/",
    "http://LOCALHOST./", "http://0/", "http://[::]/", "ff02::1",
])
def test_internal_variants_found(text):
    assert internal_address(text) is not None, text


@pytest.mark.parametrize("text", [
    "https://news.example.test:443/news", "https://example.test:8443/a", "news.example.test:443", "회의는 10:30 시작", "12:30:45 기록", "비율 3:2",
    "10.5% 성장", "1.0 버전", "2026.12.21 발표", "C++ :: 연산자", "가격 1230:45", "http://8.8.8.8/", "http://[2001:4860:4860::8888]/",
    "매출 20261221원", "8.8.4.4 DNS", "Q1:2026 실적",
])
def test_public_variants_not_internal(text):
    assert internal_address(text) is None, text


def test_loose_ipv4_reads_like_inet_aton():
    from app.internal_net import loose_ipv4

    assert str(loose_ipv4("127.1")) == "127.0.0.1"
    assert str(loose_ipv4("2130706433")) == "127.0.0.1"
    assert str(loose_ipv4("0x7f000001")) == "127.0.0.1"
    assert str(loose_ipv4("0177.0.0.1")) == "127.0.0.1"
    assert str(loose_ipv4("10.1.2")) == "10.1.0.2"
    assert loose_ipv4("256.1.1.1") is None and loose_ipv4("1.2.3.4.5") is None and loose_ipv4("4294967296") is None and loose_ipv4("08.1") is None


def test_web_ask_refuses_dotless_v6_and_numeric_variants(user_client, db):
    for q in ("http://sapprd:8000/ 매출", "http://[::1]/", "http://2130706433/", "http://0x7f000001/", "http://127.1/"):
        r = user_client.post("/research/ask", data=_form(user_client, questions=q))
        assert r.status_code == 400 and "사내망 주소" in r.text, q
    assert db.query(ResearchRun).count() == 0


def test_clean_url_drops_internal_hosts():
    from app.research import clean_url

    for url in ("http://sapprd:8000/x", "http://10.0.0.1/", "http://[::1]/", "http://2130706433/", "http://127.1/", "http://wiki.corp/a"):
        assert clean_url(url) is None, url
    assert clean_url("https://news.example.test/news") == "https://news.example.test/news"


def test_question_results_drop_internal_sources_and_hide_answers():
    from app.ai.research_tasks import QuestionOut
    from app.research import INTERNAL_HIDDEN_NOTE, clean_question

    out = QuestionOut.model_validate({
        "title": "검토",
        "answers": [
            {"no": 1, "answer": "공개 기사 내용이에요.", "unverified": ["사내 위키 http://intranet/x 는 못 열었어요", "공식 기준 없음"],
             "sources": [{"title": "기사", "url": "https://news.example.test/a", "opened": True},
                         {"title": "사내", "url": "http://sapprd:8000/sap", "opened": True},
                         {"title": "도메인", "url": "https://wiki.intra.example.test/p", "opened": True},
                         {"title": "http://10.0.0.5 사본", "url": "https://news.example.test/b", "opened": True}]},
            {"no": 2, "answer": "자세한 건 http://192.168.0.10/erp 에서 봐요.", "sources": [{"title": "기사", "url": "https://news.example.test/c", "opened": True}]},
        ],
        "insights": ["공개 시사점", "http://[fd00::1]/ 참고"],
    })
    cleaned = clean_question(out, {"questions": ["질문 하나", "질문 둘"]}, ["intra.example.test"])
    first, second = cleaned["answers"]
    assert [s["url"] for s in first["sources"]] == ["https://news.example.test/a"]
    assert first["unverified"] == ["공식 기준 없음"]
    assert second["answer"] == "" and second["unverified"][0] == INTERNAL_HIDDEN_NOTE
    assert cleaned["insights"] == ["공개 시사점"]
