"""AI 대화 넓히기 Task 6: [웹에서 찾기] 버튼과 `web` 제안의 [찾아보기] 화면."""
import re

import pytest
from sqlalchemy import select

from app import cowork, notices
from app.models import AIJob, AIMessage, AIThread, Partner, Solution
from tests.conftest import make_user, nloc


def _thread(db, target="solution"):
    if target == "solution":
        obj = Solution(name="스마트 배전반", stage="tapping")
    else:
        obj = Partner(name="한빛전력")
    db.add(obj)
    db.commit()
    t = AIThread(target_type=target, target_id=obj.id, title="실적")
    db.add(t)
    db.commit()
    return obj, t


def _web_jobs(db):
    db.expire_all()
    return list(db.scalars(select(AIJob).where(AIJob.kind == "cowork_web").order_by(AIJob.id)))


def _tok(client, url):
    m = re.search(r'name="_tok" value="([^"]+)"', client.get(url).text)
    return m.group(1) if m else ""


def test_web_button_starts_job_and_shows_request(user_client, db):
    s, t = _thread(db)
    r = user_client.post(f"/cowork/threads/{t.id}/web", data={"message": "국내 납품 실적은?"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == cowork.thread_home(t)
    job = _web_jobs(db)[0]
    assert job.input["question"] == "국내 납품 실적은?"
    page = user_client.get(f"/ai/solution/{s.id}?thread={t.id}").text
    assert "웹 조사 요청" in page and "국내 납품 실적은?" in page


def test_web_button_validates_text(user_client, db):
    s, t = _thread(db)
    r = user_client.post(f"/cowork/threads/{t.id}/web", data={"message": "  "})
    assert r.status_code == 400 and cowork.EMPTY_MESSAGE in r.text
    r = user_client.post(f"/cowork/threads/{t.id}/web", data={"message": "가" * (cowork.MAX_MESSAGE + 1)})
    assert r.status_code == 400 and cowork.TOO_LONG in r.text
    assert _web_jobs(db) == []


def test_web_button_new_thread(user_client, db):
    s, _ = _thread(db)
    tok = _tok(user_client, f"/ai/solution/{s.id}?thread=new")
    r = user_client.post(f"/cowork/solution/{s.id}/threads/web", data={"message": "경쟁 제품은?", "_tok": tok}, follow_redirects=False)
    assert r.status_code == 303
    t = db.scalars(select(AIThread).where(AIThread.title.like("경쟁%"))).one()
    assert r.headers["location"] == cowork.thread_home(t)
    assert _web_jobs(db)[0].input == {"thread_id": t.id, "question": "경쟁 제품은?"}


def test_web_busy_notice(user_client, db):
    s, t = _thread(db)
    other = AIThread(target_type="solution", target_id=s.id, title="둘째")
    db.add(other)
    db.commit()
    user_client.post(f"/cowork/threads/{t.id}/web", data={"message": "첫 질문"})
    r = user_client.post(f"/cowork/threads/{other.id}/web", data={"message": "둘째 질문"}, follow_redirects=False)
    assert r.status_code == 409 and cowork.WEB_BUSY in r.text and "둘째 질문" in r.text  # 쓴 글을 남기고 다시 그린다
    assert len(_web_jobs(db)) == 1
    assert db.scalars(select(AIMessage).where(AIMessage.thread_id == other.id)).all() == []  # 되돌렸다


def test_new_web_thread_busy_keeps_text(user_client, db):
    s, t = _thread(db)
    user_client.post(f"/cowork/threads/{t.id}/web", data={"message": "첫 질문"})
    before = len(db.scalars(select(AIThread)).all())
    tok = _tok(user_client, f"/ai/solution/{s.id}?thread=new")
    r = user_client.post(f"/cowork/solution/{s.id}/threads/web", data={"message": "새 대화 질문", "_tok": tok}, follow_redirects=False)
    assert r.status_code == 409 and cowork.WEB_BUSY in r.text and "새 대화 질문" in r.text
    db.expire_all()
    assert len(db.scalars(select(AIThread)).all()) == before and len(_web_jobs(db)) == 1


def _web_suggestion(db, t, value="한빛전력 국내 실적"):
    m = AIMessage(thread_id=t.id, role="assistant", content="답", suggestions=cowork.clean_suggestions([{"kind": "web", "value": value}], t.target_type, ""))
    db.add(m)
    db.commit()
    return m


def test_web_kind_allowed_for_every_target_and_not_applied(db):
    for code, tdef in cowork.TARGETS.items():
        assert "web" in tdef.kinds
    out = cowork.clean_suggestions([{"kind": "web", "value": "x" * 400}], "strategy", "")
    assert len(out) == 1 and len(out[0]["value"]) == 300 and out[0]["verified"] is False
    obj, _ = _thread(db)
    with pytest.raises(cowork.SuggestionError):
        cowork.apply(db, obj, out[0])
    assert cowork.suggestion_text(out[0]).endswith("x" * 300)


def test_search_suggestion_runs_query(user_client, db):
    s, t = _thread(db)
    m = _web_suggestion(db, t)
    r = user_client.post(f"/cowork/threads/{t.id}/messages/{m.id}/suggestions/1/search", follow_redirects=False)
    assert r.status_code == 303 and "notice=cowork_web_started" in r.headers["location"]
    job = _web_jobs(db)[0]
    assert job.input["question"] == "한빛전력 국내 실적"
    db.refresh(m)
    assert m.suggestions[0]["state"] == "applied"
    page = user_client.get(f"/ai/solution/{s.id}?thread={t.id}").text
    assert "웹 조사 요청" in page
    again = user_client.post(f"/cowork/threads/{t.id}/messages/{m.id}/suggestions/1/search", follow_redirects=False)
    assert "notice=cowork_decided" in again.headers["location"] and len(_web_jobs(db)) == 1


def test_search_suggestion_busy_stays_pending(user_client, db):
    s, t = _thread(db)
    m = _web_suggestion(db, t)
    other = AIThread(target_type="solution", target_id=s.id, title="둘째")
    db.add(other)
    db.commit()
    user_client.post(f"/cowork/threads/{other.id}/web", data={"message": "앞 질문"})
    r = user_client.post(f"/cowork/threads/{t.id}/messages/{m.id}/suggestions/1/search", follow_redirects=False)
    assert "notice=cowork_web_busy" in r.headers["location"]
    db.refresh(m)
    assert m.suggestions[0]["state"] == "pending" and len(_web_jobs(db)) == 1
    user_client.post(f"/cowork/threads/{t.id}/messages", data={"message": "그냥 질문"})  # 이 대화가 바쁘면
    r = user_client.post(f"/cowork/threads/{t.id}/messages/{m.id}/suggestions/1/search", follow_redirects=False)
    assert "notice=busy" in r.headers["location"]
    db.refresh(m)
    assert m.suggestions[0]["state"] == "pending"


def test_search_refuses_non_web_suggestion(user_client, db):
    s, t = _thread(db)
    m = AIMessage(thread_id=t.id, role="assistant", content="답", suggestions=cowork.clean_suggestions([{"kind": "summary", "value": "새 요약"}], "solution", ""))
    db.add(m)
    db.commit()
    r = user_client.post(f"/cowork/threads/{t.id}/messages/{m.id}/suggestions/1/search", follow_redirects=False)
    assert "notice=cowork_not_applicable" in r.headers["location"] and _web_jobs(db) == []


def test_apply_route_never_applies_web(user_client, db):
    s, t = _thread(db)
    m = _web_suggestion(db, t)
    r = user_client.post(f"/cowork/threads/{t.id}/messages/{m.id}/suggestions/1/apply", follow_redirects=False)
    assert "notice=cowork_not_applicable" in r.headers["location"]
    db.refresh(m)
    assert m.suggestions[0]["state"] == "pending"


def test_web_suggestion_buttons(user_client, db):
    s, t = _thread(db)
    m = _web_suggestion(db, t)
    page = user_client.get(f"/ai/solution/{s.id}?thread={t.id}").text
    assert "찾아보기" in page and f"suggestions/1/search" in page and f"suggestions/1/apply" not in page
    assert "웹에서 찾기" in page and f'formaction="/cowork/threads/{t.id}/web"' in page
    user_client.post(f"/cowork/threads/{t.id}/messages/{m.id}/suggestions/1/search")
    assert "찾아봄" in user_client.get(f"/ai/solution/{s.id}?thread={t.id}").text


def test_new_thread_button_formaction(user_client, db):
    s, _ = _thread(db)
    page = user_client.get(f"/ai/solution/{s.id}?thread=new").text
    assert f'formaction="/cowork/solution/{s.id}/threads/web"' in page


def test_web_memo_card_renders_sources(user_client, db):
    s, t = _thread(db)
    db.add(AIMessage(thread_id=t.id, role="web", content="- A시 납품 2건", sources=[
        {"title": "A시 공고", "url": "https://a.example/x", "opened": True},
        {"title": "B 블로그", "url": "https://b.example/y", "opened": False}]))
    db.commit()
    page = user_client.get(f"/ai/solution/{s.id}?thread={t.id}").text
    assert "웹 조사 메모" in page and "A시 납품 2건" in page and "web-memo" in page
    assert 'href="https://a.example/x"' in page and 'rel="noopener noreferrer"' in page and 'target="_blank"' in page
    from app.research import UNOPENED_LABEL
    assert UNOPENED_LABEL in page


def test_web_memo_does_not_link_unsafe_url(user_client, db):
    s, t = _thread(db)
    db.add(AIMessage(thread_id=t.id, role="web", content="메모", sources=[{"title": "나쁜", "url": "javascript:alert(1)", "opened": True}]))
    db.commit()
    page = user_client.get(f"/ai/solution/{s.id}?thread={t.id}").text
    assert 'href="javascript:' not in page


def test_chat_prompt_explains_web_kind():
    from app.ai import cowork_tasks
    text = cowork_tasks._kinds_text("solution")
    assert "`web`" in text and "검색" in text


def test_inbox_web_row_has_search_button(user_client, db):
    s, t = _thread(db)
    m = _web_suggestion(db, t)
    page = user_client.get("/ai/inbox").text
    assert f"/cowork/threads/{t.id}/messages/{m.id}/suggestions/1/search" in page and "찾아보기" in page
    assert f"suggestions/1/apply" not in page
    r = user_client.post(f"/cowork/threads/{t.id}/messages/{m.id}/suggestions/1/search", data={"back": "/ai/inbox"}, follow_redirects=False)
    assert r.headers["location"].startswith("/ai/inbox") and "cowork_web_started" in r.headers["location"]


def test_one_web_suggestion_per_answer():
    out = cowork.clean_suggestions([{"kind": "web", "value": "하나"}, {"kind": "web", "value": "둘"}, {"kind": "memo", "value": "메모 한 줄"}], "partner", "")
    assert [x["value"] for x in out if x["kind"] == "web"] == ["하나"] and len(out) == 2


def test_apply_web_refused_before_stale_check(user_client, db):
    s, t = _thread(db)
    m = _web_suggestion(db, t)
    r = user_client.post(f"/cowork/threads/{t.id}/messages/{m.id}/suggestions/1/apply", data={"_rev": "old"}, follow_redirects=False)
    assert "notice=cowork_not_applicable" in r.headers["location"]


def _running(db, job_id):
    from datetime import datetime

    job = db.get(AIJob, job_id)
    job.status, job.started_at = "running", datetime.now()
    db.commit()
    return job


def test_tail_says_searching_web_while_web_job_runs(user_client, db):
    s, t = _thread(db)
    user_client.post(f"/cowork/threads/{t.id}/web", data={"message": "국내 실적은?"})
    _running(db, _web_jobs(db)[0].id)
    frag = user_client.get(f"/cowork/threads/{t.id}/live?kind=cowork_web").text
    assert "웹에서 찾는 중…" in frag and "답변을 쓰는 중…" not in frag
    assert f'hx-get="/cowork/threads/{t.id}/live?kind=cowork_web"' in frag


def test_live_rerenders_whole_thread_when_job_kind_changes(user_client, db):
    """웹 조사가 끝나 이어진 답 작업으로 넘어가면 대화 전체를 다시 그려 웹 조사 메모를 바로 보인다."""
    s, t = _thread(db)
    from datetime import datetime

    chat = AIJob(kind="cowork_chat", input={"thread_id": t.id}, status="running", started_at=datetime.now())
    db.add(chat)
    db.flush()
    db.add_all([AIMessage(thread_id=t.id, role="user", content="국내 실적은?", sources=[{"kind": "web_request"}]),
                AIMessage(thread_id=t.id, role="web", content="요약: A시 납품 메모", sources=[])])
    t.active_job_id = chat.id
    db.commit()
    r = user_client.get(f"/cowork/threads/{t.id}/live?kind=cowork_web")
    assert r.headers.get("HX-Retarget") == "#cowork-thread" and "A시 납품 메모" in r.text
    assert f'live?kind=cowork_chat' in r.text  # 다시 그린 대화의 끝 조각은 계속 스스로 부른다
    r = user_client.get(f"/cowork/threads/{t.id}/live?kind=cowork_chat")
    assert r.headers.get("HX-Retarget") is None
