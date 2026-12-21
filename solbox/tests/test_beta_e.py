"""베타 E 묶음: 3.11 에서도 돌아야 하는 문법, AI 문, 문구 걸러내기 등의 회귀 시험."""
from __future__ import annotations

import io
import shutil
import subprocess
import sys
import tokenize
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"


def _py_files():
    return sorted(p for p in APP.rglob("*.py") if "__pycache__" not in p.parts)


def fstring_problems(source: str) -> list[str]:
    """3.12 에서만 되는 f-string 쓰기(같은 따옴표 겹쓰기·치환 칸의 역슬래시·주석)를 찾는다.

    3.12 이상에서는 f-string 이 FSTRING_START/MIDDLE/END 토큰으로 나뉘므로 그것으로 센다.
    3.11 이하에서는 컴파일 자체가 같은 문법을 거절하므로 이 검사는 건너뛴다.
    """
    if sys.version_info < (3, 12):
        return []
    out: list[str] = []
    stack: list[dict] = []  # 열린 f-string: {"q": 따옴표, "depth": 치환 칸 깊이}
    for tok in tokenize.generate_tokens(io.StringIO(source).readline):
        t = tok.type
        if t == tokenize.FSTRING_START:
            q = tok.string[-1]
            if len(tok.string) >= 4 and tok.string[-3:] in ('"""', "'''"):
                q = tok.string[-3:]
            if stack and stack[-1]["depth"] > 0 and stack[-1]["q"] == q:
                out.append(f"{tok.start[0]}: 같은 따옴표 {q} 를 치환 칸 안에서 다시 씀")
            stack.append({"q": q, "depth": 0})
        elif t == tokenize.FSTRING_END:
            stack.pop()
        elif stack:
            top = stack[-1]
            if t == tokenize.OP and tok.string == "{":
                top["depth"] += 1
            elif t == tokenize.OP and tok.string == "}":
                top["depth"] = max(0, top["depth"] - 1)
            if top["depth"] > 0:
                if t == tokenize.COMMENT:
                    out.append(f"{tok.start[0]}: 치환 칸 안의 주석")
                if t == tokenize.STRING:
                    body = tok.string.lstrip("rbuRBU")
                    if body[:1] == top["q"][:1] and not (top["q"] == '"""' and body[:3] != '"""'):
                        out.append(f"{tok.start[0]}: 같은 따옴표 {top['q']} 문자열을 치환 칸 안에서 씀")
                    if "\\" in tok.string:
                        out.append(f"{tok.start[0]}: 치환 칸 안 문자열의 역슬래시")
    return out


def test_scanner_catches_nested_same_quotes():
    if sys.version_info < (3, 12):
        pytest.skip("3.12 이상에서만 토큰으로 검사한다 (3.11 은 컴파일이 거절)")
    bad = 'x = f"a {f("b")} c"\n'
    assert fstring_problems(bad)
    assert not fstring_problems("y = f\"a {f('b')} c\"\n")
    assert fstring_problems('z = f"{\'\\n\'.join(a)}"\n')


def test_no_py312_fstring_syntax_in_app():
    problems = []
    for p in _py_files():
        for msg in fstring_problems(p.read_text(encoding="utf-8")):
            problems.append(f"{p.relative_to(ROOT)}:{msg}")
    assert not problems, "\n".join(problems)


def test_app_compiles_on_py311_when_available():
    exe = shutil.which("python3.11")
    if exe is None:
        pytest.skip("python3.11 이 없다")
    r = subprocess.run([exe, "-m", "compileall", "-q", str(APP), str(ROOT / "tests")],
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr


def test_no_newer_stdlib_features():
    import re
    pat = re.compile(r"itertools\.batched|\bPath\([^)]*\)\.walk\(|\.walk\(top|copy\.replace\(|"
                     r"from typing import[^\n]*\boverride\b|^type \w+ *=|^\s*def \w+\[|^\s*class \w+\[", re.M)
    hits = []
    for p in _py_files():
        for m in pat.finditer(p.read_text(encoding="utf-8")):
            hits.append(f"{p.relative_to(ROOT)}: {m.group(0)}")
    assert not hits, hits


# ---- 공통 보조 ----

import inspect
import re
from datetime import datetime, timedelta

from app.models import AIJob, Intake, Proposal
from tests.conftest import make_proposal_world, outlined_proposal, refining_proposal


def _fail(db, kind="not_installed", when=None):
    db.add(AIJob(kind="intake_analyze", input={}, status="failed", error_kind=kind, finished_at=when or datetime.now()))
    db.commit()


# ---- E2 사용 불가는 막지 않고, 성공하면 저절로 풀린다 ----

def test_down_keeps_buttons_enabled_and_success_clears_the_note(app, admin_client, db, worker_on):
    _fail(db)
    page = admin_client.get("/activities/new").text
    assert 'data-ai-down="1"' in page and "AI 사용 불가" in page
    assert "다시 시도하면 연결을 다시 확인" in page and 'href="/admin/system"' in page and "AI 연결 확인" in page
    assert "disabled" not in re.search(r'<button[^>]*formaction="/activities/draft"[^>]*>', page).group(0)
    p = refining_proposal(db, app.state.settings)
    page = admin_client.get(f"/proposals/{p.id}").text
    assert 'data-ai-down="1"' in page and not re.search(r'<button[^>]*disabled[^>]*>(보내기|구성안 만들기|방향 다시 만들기)', page)
    assert "누를 수 없어요" not in page
    db.add(AIJob(kind="intake_analyze", input={}, status="done", finished_at=datetime.now() + timedelta(seconds=5)))
    db.commit()
    page = admin_client.get("/activities/new").text
    assert "data-ai-down" not in page and "AI 사용 불가" not in page


def test_down_note_for_plain_user_tells_to_ask_admin(app, user_client, db, worker_on):
    _fail(db, "auth")
    page = user_client.get("/activities/new").text
    assert "관리자에게 알려 주세요" in page and 'href="/admin/system"' not in page


def test_no_note_tells_to_press_a_disabled_button(app, admin_client, db, worker_on):
    from app import ontology
    for text in (*ontology.AI_BLOCK_REASONS.values(), *ontology.AI_BLOCK_UPLOAD.values(), ontology.AI_DOWN_RETRY):
        assert "누를 수 없" not in text
    assert "누르세요" not in ontology.AI_BLOCK_UPLOAD["down"]


# ---- E4 템플릿이 가져오는 이름은 모두 매크로다 ----

def test_every_template_import_names_a_macro():
    tdir = APP / "templates"
    pat = re.compile(r'\{%-?\s*from\s+"([^"]+)"\s+import\s+([^%]*?)\s*-?%\}')
    bad = []
    for f in sorted(tdir.rglob("*.html")):
        for m in pat.finditer(f.read_text(encoding="utf-8")):
            src = (tdir / m.group(1))
            text = src.read_text(encoding="utf-8")
            for part in re.sub(r"\s+with(out)?\s+context$", "", m.group(2)).split(","):  # `import x with context` (Jinja 의 맥락 넘기기)
                name = part.strip().split(" as ")[0].strip()
                if not name:
                    continue
                if not re.search(r"\{%-?\s*macro\s+" + re.escape(name) + r"\s*\(", text) and not re.search(r"\{%-?\s*set\s+" + re.escape(name) + r"\b", text):
                    bad.append(f"{f.relative_to(tdir)}: {name} (from {m.group(1)})")
    assert not bad, bad


def test_full_proposal_page_shows_stalled_notice_when_off(app, admin_client, db, settings):
    p = refining_proposal(db, settings)
    job = AIJob(kind="proposal_outline", input={"proposal_id": p.id}, status="pending")
    db.add(job)
    db.flush()
    p.active_job_id = job.id
    db.commit()
    page = admin_client.get(f"/proposals/{p.id}").text  # 처리기 꺼짐(시험 서버 기본)
    assert "AI가 꺼져 있어 작업이 시작되지 않아요" in page


# ---- E5 서버가 AI 시작을 모두 거절한다 (꺼짐) ----

# AI 작업을 새로 만드는 POST 라우트 (require_ai_on 을 다는 곳). 새 것이 생기면 여기와 알림 표를 함께 고친다.
AI_POSTS = {
    "/research/ask", "/research/runs/{run_id}/follow-up",
    "/opportunities/{opportunity_id}/ai/review", "/opportunities/analysis/ai", "/solutions/{solution_id}/draft", "/activities/draft", "/activities/draft/memo/{memo_id}", "/activities/draft/{job_id}/retry", "/admin/system/ai-check",
    "/cowork/{code}/{target_id}/threads", "/cowork/threads/{thread_id}/messages", "/cowork/threads/{thread_id}/retry", "/alignment/{code}/{target_id}/check",
    "/cowork/{code}/{target_id}/threads/web", "/cowork/threads/{thread_id}/web", "/cowork/threads/{thread_id}/messages/{message_id}/suggestions/{sid}/search",
    "/jobs/{job_id}/retry", "/proposals/{proposal_id}/directions", "/proposals/{proposal_id}/chat",
    "/proposals/{proposal_id}/chat/retry", "/proposals/{proposal_id}/outline", "/research/run",
    "/research/reports/{report_id}/retry", "/intake/{intake_id}/analyze", "/admin/research/keywords", "/admin/duplicates/ai/{kind}",
    "/reports/{report_id}/ai/summary", "/reports/{report_id}/ai/plan", "/reports/{report_id}/chat", "/reports/{report_id}/chat/retry",
    "/reports/{report_id}/ai/notes", "/proposals/{proposal_id}/outline/slides/{index}/ai",
    "/bms/{bm_id}/ideas",  # 사업기획 (2026-11-27): 신규 사업 AI 안 다시 만들기
    "/dept-opportunities/{dept_id}/ai", "/dept-opportunities/ai-batch",  # 본부 영업기회 AI 추천 (한 건·미검토 일괄)
    "/solutions/{solution_id}/dept-search",  # 솔루션 기준 본부 건 찾기
    "/dept-opportunities/imports/{imp_id}/briefing",  # 가져오기 뒤 업셀링 브리핑 만들기·다시 만들기
    "/dept-opportunities/themes",  # 업셀링 테마·공백 발굴 (다시 찾기)
    "/contracts/upload",  # 계약서 올리기 (2026-12-21): 계약서 읽기 작업
}
# 처리기가 꺼져 있으면 일은 하되 작업을 넣지 않는 라우트 (알림으로 알린다)
AI_KEEPS = {"/intake", "/proposals", "/reports/{report_id}/confirm", "/reports/{report_id}/quick", "/bm-lab", "/proposals/{proposal_id}/deck"}  # /deck: 옛 형식 구성안이면 구성안을 새 양식으로 다시 만들고, 꺼져 있으면 옛 모양 PPT 를 그대로 만든다  # /bm-lab: 꺼져 있으면 신규 사업만 등록  # 업무 보고 확정(한눈에 quick 포함): 꺼져 있으면 AI 보고 문구를 넣지 않고 기본 문장 그대로
JOB_MAKERS = ("enqueue(", "start_job(", "start_analysis(", "start_run(", "AIJob(", "_start(")


def _post_routes(app):
    """포함된 라우터(`_IncludedRouter`)를 풀어 모든 POST 라우트 (경로에 접두어가 이미 붙어 있다)."""
    out = []
    for r in app.routes:
        inner = getattr(r, "original_router", None)
        for x in (inner.routes if inner is not None else [r]):
            if "POST" in (getattr(x, "methods", None) or ()):
                out.append(x)
    return out


def _has_gate(route) -> bool:
    from app.ai.gate import require_ai_on
    return any(d.dependency is require_ai_on for d in route.dependencies)


def test_ai_posts_are_exactly_the_gated_routes(app):
    gated = {r.path for r in _post_routes(app) if _has_gate(r)}
    assert gated == AI_POSTS


# 영업 B: 활동 기록 저장(만들기·고치기·원문만 저장)은 저장 뒤 `opportunity_ai.request_review` 를 거쳐 영업기회 분석(`opportunity_review`)만 자동으로 넣는다 (AI 꺼짐이면 넣지 않는다).
# AI 코워크 ③: 과제·영업기회·솔루션 저장 뒤 `alignment.request` 가 정렬 점검을 자동으로 넣는다 (라우트 본문에는 작업 만들기 낱말이 없다).
# 그 길은 `review_linked` 한 곳이고 라우트 본문에는 작업 만들기 낱말이 없다: 아래 시험이 그대로 지킨다. 자동 요청 자체의 시험은 tests/test_sales_b_request.py.
def test_no_other_post_route_makes_ai_jobs(app):
    for r in _post_routes(app):
        if r.path in AI_POSTS or r.path in AI_KEEPS:
            continue
        src = inspect.getsource(r.endpoint)
        assert not any(k in src for k in JOB_MAKERS), r.path


@pytest.mark.ai_gate
def test_every_ai_post_refuses_when_off(app, admin_client, db, settings):
    assert not settings.ai_worker_enabled
    sol = refining_proposal(db, settings)  # 제안 건 1 (고객·솔루션 포함)
    from datetime import date

    from app.models import Report

    rep = Report(unit="week", period_start=date(2026, 11, 23), period_end=date(2026, 11, 29), status="planning")
    db.add(rep)
    from app.models import AIThread, Initiative

    ini = Initiative(title="과제")
    db.add(ini)
    db.flush()
    th = AIThread(target_type="initiative", target_id=ini.id, title="t")
    db.add(th)
    db.commit()
    paths = {
        "/cowork/{code}/{target_id}/threads": f"/cowork/initiative/{ini.id}/threads", "/cowork/threads/{thread_id}/messages": f"/cowork/threads/{th.id}/messages",
        "/cowork/threads/{thread_id}/retry": f"/cowork/threads/{th.id}/retry", "/alignment/{code}/{target_id}/check": f"/alignment/initiative/{ini.id}/check",
        "/cowork/{code}/{target_id}/threads/web": f"/cowork/initiative/{ini.id}/threads/web", "/cowork/threads/{thread_id}/web": f"/cowork/threads/{th.id}/web",
        "/cowork/threads/{thread_id}/messages/{message_id}/suggestions/{sid}/search": f"/cowork/threads/{th.id}/messages/1/suggestions/1/search",
        "/solutions/{solution_id}/draft": "/solutions/1/draft", "/activities/draft": "/activities/draft",
        "/activities/draft/{job_id}/retry": "/activities/draft/1/retry", "/admin/system/ai-check": "/admin/system/ai-check",
        "/activities/draft/memo/{memo_id}": "/activities/draft/memo/1",  # 없는 메모: 보통의 돌려보내기 (메모가 있으면 전사본을 채운 화면, test_memos)
        "/jobs/{job_id}/retry": "/jobs/1/retry", "/proposals/{proposal_id}/directions": f"/proposals/{sol.id}/directions",
        "/proposals/{proposal_id}/chat": f"/proposals/{sol.id}/chat", "/proposals/{proposal_id}/chat/retry": f"/proposals/{sol.id}/chat/retry",
        "/proposals/{proposal_id}/outline": f"/proposals/{sol.id}/outline", "/research/run": "/research/run",
        "/research/reports/{report_id}/retry": "/research/reports/1/retry", "/intake/{intake_id}/analyze": "/intake/1/analyze",
        "/admin/research/keywords": "/admin/research/keywords", "/admin/duplicates/ai/{kind}": "/admin/duplicates/ai/partner",
        "/reports/{report_id}/ai/summary": f"/reports/{rep.id}/ai/summary", "/reports/{report_id}/ai/plan": f"/reports/{rep.id}/ai/plan",
        "/reports/{report_id}/chat": f"/reports/{rep.id}/chat", "/reports/{report_id}/chat/retry": f"/reports/{rep.id}/chat/retry",
        "/reports/{report_id}/ai/notes": f"/reports/{rep.id}/ai/notes", "/opportunities/{opportunity_id}/ai/review": "/opportunities/1/ai/review", "/opportunities/analysis/ai": "/opportunities/analysis/ai",
        "/proposals/{proposal_id}/outline/slides/{index}/ai": f"/proposals/{sol.id}/outline/slides/1/ai",
        "/bms/{bm_id}/ideas": "/bms/1/ideas",
        "/dept-opportunities/{dept_id}/ai": "/dept-opportunities/1/ai", "/dept-opportunities/ai-batch": "/dept-opportunities/ai-batch",
        "/solutions/{solution_id}/dept-search": "/solutions/1/dept-search",
        "/dept-opportunities/imports/{imp_id}/briefing": "/dept-opportunities/imports/1/briefing",
        "/dept-opportunities/themes": "/dept-opportunities/themes",
        "/research/ask": "/research/ask", "/research/runs/{run_id}/follow-up": "/research/runs/1/follow-up",
        "/contracts/upload": "/contracts/upload",
    }
    assert set(paths) == AI_POSTS
    before = db.query(AIJob).count()
    for route, url in paths.items():
        if route == "/research/ask":  # 질문 리서치 의뢰: CSRF 토큰(세션)을 먼저 맞춘 뒤 AI 꺼짐을 보고, 쓴 글을 채운 같은 폼을 돌려준다 (2026-12-21)
            import re

            tok = re.search(r'name="csrf" value="([^"]+)"', admin_client.get("/research/ask").text).group(1)
            r = admin_client.post(url, data={"csrf": tok, "topic": "주제", "questions": "질문"}, follow_redirects=False)
            assert r.status_code == 409 and "AI가 꺼져 있어" in r.text, (route, r.status_code)
            continue
        if route == "/research/runs/{run_id}/follow-up":  # 이어서 묻기: CSRF 를 맞춘 뒤 AI 꺼짐 (쓴 글이 없으면 보통의 돌려보내기)
            import re

            tok = re.search(r'name="csrf" value="([^"]+)"', admin_client.get("/research/ask").text).group(1)
            r = admin_client.post(url, data={"csrf": tok}, headers={"referer": "http://testserver/proposals/1"}, follow_redirects=False)
            assert r.status_code == 303 and r.headers["location"].startswith("/proposals/1?notice=ai_off&nt="), (route, r.status_code)
            continue
        r = admin_client.post(url, data={"message": "x", "raw_text": "메모"}, headers={"referer": "http://testserver/proposals/1"}, follow_redirects=False)
        if route in ("/activities/draft", "/proposals/{proposal_id}/chat", "/reports/{report_id}/chat", "/cowork/{code}/{target_id}/threads", "/cowork/threads/{thread_id}/messages", "/cowork/{code}/{target_id}/threads/web", "/cowork/threads/{thread_id}/web"):  # 베타 F: 쓴 글이 있는 라우트는 글을 채운 같은 폼을 돌려준다 (test_beta_f)
            assert r.status_code == 409 and "AI가 꺼져 있어" in r.text, (route, r.status_code)
            continue
        assert r.status_code == 303, (route, r.status_code)
        assert r.headers["location"].startswith("/proposals/1?notice=ai_off&nt="), (route, r.headers["location"])
    db.expire_all()
    assert db.query(AIJob).count() == before  # 끝나지 않는 대기 줄이 생기지 않았다


@pytest.mark.ai_gate
def test_refusal_goes_back_to_same_screen_and_htmx_gets_header(app, admin_client, db, settings):
    r = admin_client.post("/jobs/1/retry", headers={"referer": "http://testserver/admin/jobs?status=failed", "HX-Request": "true"}, follow_redirects=False)
    assert r.status_code == 204 and r.headers["HX-Redirect"].startswith("/admin/jobs?status=failed&notice=ai_off&nt=")
    r = admin_client.post("/jobs/1/retry", headers={"referer": "http://evil.example/x"}, follow_redirects=False)
    assert r.headers["location"].startswith("/?notice=ai_off")
    page = admin_client.get(r.headers["location"]).text
    assert "AI가 꺼져 있어 시작하지 못했어요" in page


@pytest.mark.ai_gate
def test_flush_hook_refuses_new_jobs_in_request_sessions(app, db):
    from app.ai.gate import AIOff
    db.info["ai_off"] = True
    db.add(AIJob(kind="ai_ping", input={}, status="pending"))
    with pytest.raises(AIOff):
        db.flush()
    db.rollback()
    db.info["ai_off"] = False
    db.add(AIJob(kind="ai_ping", input={}, status="pending"))
    db.flush()
    db.rollback()


@pytest.mark.ai_gate
def test_upload_while_off_keeps_files_and_creates_no_job(app, user_client, db):
    r = user_client.post("/intake", data={"note": ""}, files=[("files", ("a.txt", "회의 메모".encode(), "text/plain"))], follow_redirects=False)
    assert r.status_code == 303 and "notice=intake_kept_ai_off" in r.headers["location"]
    it = db.query(Intake).one()
    assert it.status == "uploaded" and it.job_id is None and len(it.files) == 1
    assert db.query(AIJob).count() == 0
    page = user_client.get(r.headers["location"]).text
    assert "정리는 시작하지 않았어요" in page and "정리 시작" in page


@pytest.mark.ai_gate
def test_proposal_create_while_off_registers_without_job(app, admin_client, db, settings):
    p, c, *_ = make_proposal_world(db, settings)
    n = db.query(Proposal).count()
    r = admin_client.post("/proposals", data={"customer_id": str(c.id)}, follow_redirects=False)
    assert r.status_code == 303 and "notice=created_ai_off" in r.headers["location"]
    db.expire_all()
    assert db.query(Proposal).count() == n + 1 and db.query(AIJob).count() == 0


@pytest.mark.ai_gate
def test_off_disables_every_ai_control_on_screens(app, admin_client, db, settings):
    p = outlined_proposal(db, settings)
    failed = AIJob(kind="proposal_outline", input={"proposal_id": p.id}, status="failed", error_kind="timeout", finished_at=datetime.now())
    db.add(failed)
    db.flush()
    p.active_job_id = failed.id
    db.commit()
    page = admin_client.get(f"/proposals/{p.id}").text
    # AI를 시작하는 폼 안의 모든 제출 버튼이 막혀 있다 (제안서 만들기 deck 은 AI가 아니다)
    for form in re.findall(r'<form[^>]*action="/proposals/\d+/(?:directions|chat|chat/retry|outline)"[^>]*>.*?</form>', page, re.S):
        for btn in re.findall(r"<button[^>]*>", form):
            assert "disabled" in btn, btn
    assert "data-starter=" in page and not re.search(r'<button[^>]*data-starter="[^"]*"(?![^>]*disabled)[^>]*>', page)


def test_chat_ctrl_enter_handler_respects_disabled_submit():
    js = (APP / "static" / "app.js").read_text(encoding="utf-8")
    i = js.index('t.id !== "chat-message"')
    block = js[i:i + 700]
    assert "send.disabled" in block


# ---- E3 로그인 문제 분류는 오류 출력에서, 낱말 경계로만 ----

from app.ai.runner import ClaudeError, ClaudeRunner, classify_error


@pytest.mark.parametrize("text", [
    "Please run /login to authenticate", "OAuth error", "token has expired", "Invalid API key · Please login",
    "Error: 401 Unauthorized", "Not logged in · Please run /login", "authentication failed", "OAuth token has expired",
])
def test_auth_true_positives(text):
    assert classify_error(text) == "auth"


@pytest.mark.parametrize("text", [
    "SSO login 화면은 사내망에서만 열려요", "the certificate has expired last week",
    "build 4010 finished", "The sessions expired by design", "blog login page", "https://x.invalid/login-help",
])
def test_auth_negatives(text):
    assert classify_error(text) != "auth"


def test_auth_ignores_normal_answers_in_stdout(settings, fake_claude):
    # 종료 코드 0 인데 JSON 이 아닌 정상 글: 답변 속 "SSO login" 은 로그인 문제가 아니다
    fake_claude.set(mode="garbage", garbage="SSO login 과 certificate has expired 에 대한 설명이에요", exit_code=0)
    with pytest.raises(ClaudeError) as e:
        ClaudeRunner(settings.claude_cmd, settings.knowledge_dir).run("x")
    assert e.value.kind == "unknown"
    # 같은 글이 표준 오류로 나오면 (진짜 CLI 오류 출력) 분류 대상이다
    fake_claude.set(mode="error", stderr="Please run /login", exit_code=1)
    with pytest.raises(ClaudeError) as e:
        ClaudeRunner(settings.claude_cmd, settings.knowledge_dir).run("x")
    assert e.value.kind == "auth"


def test_auth_ignores_non_error_result_text(settings, fake_claude):
    fake_claude.set(mode="stream", chunks=["가"], result="SSO login guide: token has expired example", result_is_error=False, exit_code=1)
    with pytest.raises(ClaudeError) as e:
        ClaudeRunner(settings.claude_cmd, settings.knowledge_dir).run_stream("x", on_text=lambda t: None)
    assert e.value.kind != "auth"


# ---- E6 고객용 PPT 의 사본 경로: 머리말이 붙어도 거른다 ----

from app.deck import has_internal_mark


@pytest.mark.parametrize("text", [
    "knowledge/solutions/3/card.md 참고", "./solutions/3.md", "C:/solbox/data/knowledge/customers/4.md", "solutions\\3.md",
    "../solutions/3.md", "data\\knowledge\\solutions\\3\\card.md", "/srv/solbox/data/knowledge/customers/4.md", '"solutions/3.md"',
    "solutions/3.md", "customers/12", "자세한 건 solutions/3/card.md 참고", "(projects/5)", "출처: solutions/7/files/3-사양서.md",
])
def test_prefixed_internal_paths_are_caught(text):
    assert has_internal_mark(text)


@pytest.mark.parametrize("text", [
    "https://x.invalid/solutions/3", "자세한 소개: https://acme.invalid/solutions/ai-vision", "B2B customers/partners 모두 지원", "README.md 참고",
    "research/개발 조직과 협업", "연 2/3 수준", "www.acme.invalid/customers/12", "x.invalid/solutions/3", "a-solutions/3.md",
    "https://x.invalid/solutions/3.md", "http://localhost:8443/customers/12", "notes.md 파일",
])
def test_urls_and_ordinary_lines_survive(text):
    assert not has_internal_mark(text)


# ---- E7 작성자 말투: 동사 + 지시 표지가 붙을 때만 ----

from app.proposals import is_author_instruction

AUTHOR_LINES = [  # 옮긴다 (이전 묶음의 목록 + 새 목록)
    "총액과 견적 유효기간을 함께 제시", "담당자 이름을 함께 기재", "보안 정책을 반드시 명시", "연락처를 추가할 것", "수치를 입력해 주세요",
    "금액 확인 필요", "도입 전 네트워크 환경 확인 필요", "절감률 보완 필요", "세부 일정 수정 필요", "자료를 확인하시기 바라요", "검토 요망",
    "[TBD] 비용", "○○", "(○○)", "OOO", "담당자: ○○○", "비용: ○○원", "수치를 기재해 주세요.", "담당자 이름을 기재해 주세요", "일정을 작성할 것",
    "담당자 이름을 기재해 주세요.", "수치를 기입 바라요", "근거 자료를 삽입할 것",
]
CUSTOMER_LINES = [  # 고객에게 보이는 줄로 둔다
    "많은 관심 바라요", "긍정적인 검토 부탁드리며 연락 바라요.", "설치·교육 함께 포함", "보안 인증은 반드시 필요한 항목으로 기본 포함",
    "매월 보고서로 성과를 확인할 것", "24시간 장애 대응 요망", "AI가 회의록 초안을 작성", "부족한 현장 인력을 보완", "고객 데이터를 입력",
    "월간 운영 보고서를 제시", "기존 시스템의 한계를 보완", "계약서에 책임 범위를 명시", "○○시청 도입 사례", "구축 후 3개월간 개선 방안을 제시.",
    "단계별 로드맵 제시", "현장 사진을 삽입", "견적을 제시해요", "지금 바로 문의해 주세요", "반드시 지켜야 할 3가지 약속",
    "도입 효과를 확인할 수 있어요", "총액은 1억원이며 견적 유효기간은 30일이에요", "문의 주세요", "제안서 작성 일정", "필요한 자원을 확인해요",
    "월 4천만원 수준의 운영비", "단계별 로드맵 제시", "도입 효과를 확인할 수 있어요",
]


@pytest.mark.parametrize("line", AUTHOR_LINES)
def test_e7_author_lines_move(line):
    assert is_author_instruction(line), line


@pytest.mark.parametrize("line", CUSTOMER_LINES)
def test_e7_customer_lines_stay(line):
    assert not is_author_instruction(line), line


# ---- E8 잠금 시간 초과는 충돌이 아니다 ----

import sqlite3

from sqlalchemy import event as sa_event
from sqlalchemy.exc import OperationalError

from app import guards
from app.models import Customer


class _Orig(Exception):
    def __init__(self, code=None):
        super().__init__("database is locked")
        if code is not None:
            self.sqlite_errorcode = code


def test_lock_failure_maps_snapshot_to_stale_and_timeout_to_busy():
    assert isinstance(guards.lock_failure(OperationalError("s", {}, _Orig(517))), guards.StaleWrite)
    busy = guards.lock_failure(OperationalError("s", {}, _Orig(5)))
    assert isinstance(busy, guards.WriteBusy) and busy.status_code == 503 and "잠시 후 다시 시도" in busy.detail
    assert isinstance(guards.lock_failure(OperationalError("s", {}, _Orig())), guards.WriteBusy)


def _hold_write_lock(app):
    """다른 연결이 쓰기 잠금을 쥔다 (이 앱의 연결은 대기 50ms 로 줄인다)."""
    engine = app.state.engine
    sa_event.listen(engine, "connect", lambda c, r: c.execute("PRAGMA busy_timeout=50"))
    engine.dispose()
    raw = sqlite3.connect(str(app.state.settings.db_path), timeout=0, isolation_level=None)
    raw.execute("BEGIN IMMEDIATE")
    return raw


def test_lock_timeout_gives_try_again_screen_not_conflict(app, user_client, db):
    c = Customer(name="한빛병원")
    db.add(c)
    db.commit()
    cid = c.id
    page = user_client.get(f"/customers/{cid}/edit").text
    stamp = re.search(r'name="_rev" value="([^"]+)"', page).group(1)
    raw = _hold_write_lock(app)
    try:
        r = user_client.post(f"/customers/{cid}", data={"name": "바뀐 이름", "_rev": stamp}, follow_redirects=False)
    finally:
        raw.execute("ROLLBACK")
        raw.close()
    assert r.status_code == 503 and "잠시 후 다시 시도" in r.text and "다른 곳에서 이 기록이 바뀌었어요" not in r.text
    assert "저장하지 않았" in r.text and "data-history-back" in r.text
    db.expire_all()
    assert db.get(Customer, cid).name == "한빛병원"
    ok = user_client.post(f"/customers/{cid}", data={"name": "바뀐 이름", "_rev": stamp}, follow_redirects=False)  # 풀린 뒤 같은 내용으로 다시 저장된다
    assert ok.status_code == 303


def test_stale_write_page_says_not_saved_and_offers_back(user_client, db, monkeypatch):
    c = Customer(name="한빛병원")
    db.add(c)
    db.commit()
    stamp = re.search(r'name="_rev" value="([^"]+)"', user_client.get(f"/customers/{c.id}/edit").text).group(1)

    def stale(session):
        raise guards.StaleWrite()

    monkeypatch.setattr(guards, "_verify_checks", stale)
    r = user_client.post(f"/customers/{c.id}", data={"name": "바뀐 이름", "_rev": stamp}, follow_redirects=False)
    assert r.status_code == 409 and "저장하지 않았어요" in r.text
    assert "data-history-back" in r.text and "쓰던 내용이 그대로 남아 있어요" in r.text


def test_idmarks_lock_timeout_is_try_again(app, user_client, db):
    raw = _hold_write_lock(app)
    try:
        r = user_client.post("/customers", data={"name": "새 고객"}, follow_redirects=False)
    finally:
        raw.execute("ROLLBACK")
        raw.close()
    assert r.status_code == 503 and "잠시 후 다시 시도" in r.text
    db.expire_all()
    assert db.query(Customer).count() == 0


# ---- E10 같은 이름 경고의 "회사" 표시는 대상 종류에서 ----

def test_duplicate_warning_company_flag_comes_from_the_type(app, db, monkeypatch):
    from app.models import Partner, Solution
    from app.routers._common import duplicate_warning
    db.add_all([Customer(name="한빛 병원"), Partner(name="한빛 파트너"), Solution(name="한빛 솔루션")])
    db.commit()
    assert duplicate_warning(db, Customer, "한빛병원")["company"] is True
    assert duplicate_warning(db, Partner, "한빛파트너")["company"] is True
    assert duplicate_warning(db, Solution, "한빛솔루션")["company"] is False
    macro = (APP / "templates" / "_macros.html").read_text(encoding="utf-8")
    assert '("고객", "파트너")' not in macro and "duplicate.company" in macro


def test_duplicate_note_shows_company_suffix_hint_only_for_companies(user_client, db):
    db.add(Customer(name="한빛 병원"))
    db.commit()
    page = user_client.post("/customers", data={"name": "한빛병원"}).text
    assert "㈜/(주)/주식회사" in page


# ---- E9 예약 조사 안내는 상태마다 사실이다 ----

def test_admin_runs_note_is_true_for_each_state(app, admin_client, db, worker_on):
    page = admin_client.get("/admin/research").text
    assert "data-ai-blocked" not in page and "data-ai-down" not in page
    _fail(db)
    page = admin_client.get("/admin/research").text
    assert 'data-ai-down="1"' in page and "정해진 시각에 그대로 시작" in page and "예약 조사도 처리기가 꺼져" not in page
    assert not re.search(r'class="primary" disabled[^>]*>지금 조사', page)
    app.state.settings.ai_worker_enabled = False
    page = admin_client.get("/admin/research").text
    assert 'data-ai-blocked="off"' in page and "예약 조사도 처리기가 꺼져 있는 동안에는 시작하지 않아요" in page
    assert re.search(r'class="primary" disabled[^>]*>지금 조사', page)


@pytest.mark.ai_gate
def test_scheduler_makes_no_research_run_while_worker_is_off(app, db):
    from app.models import ResearchRun
    from app.scheduler import _run_research
    app.state.settings.ai_worker_enabled = False
    assert _run_research(app, datetime.now()) is False
    assert db.query(ResearchRun).count() == 0 and db.query(AIJob).count() == 0
