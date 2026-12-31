"""AI 대화 넓히기 Task 7·8: 리서치 등록 함수·등록 뒤 대화 화면·솔루션 맥락의 원래 항목, 리서치 항목 대화와 `register` 제안."""
import json
import re

from sqlalchemy import func, select

from app import candidates
from app import ai_inbox, cowork, research
from app.ai.queue import process_next
from app.knowledge import KnowledgeMirror
from app.models import AIMessage, AIThread, ResearchReport, Solution
from tests.conftest import finished_run, make_user, nloc


def _suggest(run):
    return next(r for r in run.reports if r.kind == "suggest")


def _post(client, run, report, source="suggestion", index=0):
    return client.post(f"/research/runs/{run.id}/candidate", data={"source": source, "report_id": report.id, "index": index}, follow_redirects=False)


def test_register_stays_on_the_run(user_client, db, settings):
    run = finished_run(db, settings)
    r = _post(user_client, run, _suggest(run))
    sol = db.query(Solution).execution_options(**candidates.WITH).filter_by(name="수요반응(DR) 솔루션 발굴").one()
    assert nloc(r) == f"/research/runs/{run.id}?item={_suggest(run).id}-suggestion-0&undo_id={sol.id}&notice=candidate_registered"
    again = _post(user_client, run, _suggest(run))
    assert nloc(again) == f"/research/runs/{run.id}?item={_suggest(run).id}-suggestion-0&notice=already_registered"
    assert db.query(Solution).execution_options(**candidates.WITH).filter_by(name=sol.name).count() == 1


def test_register_item_returns_created_flag(db, settings):
    run = finished_run(db, settings)
    admin = make_user(db, "reg")
    report = _suggest(run)
    first, made = research.register_item(db, report, "suggestion", 0, admin)
    db.commit()
    second, made_again = research.register_item(db, report, "suggestion", 0, admin)
    assert made and not made_again and first.id == second.id
    assert first.origin_item == "suggestion:0" and first.origin_id == report.id


def test_item_text(db, settings):
    run = finished_run(db, settings)
    text = research.item_text(db, _suggest(run), "suggestion:0")
    assert "수요반응(DR) 솔루션 발굴" in text and "DR 사업자 탐색" in text and "전기요금 정책 변화" in text
    assert "발굴 방향 제안" in text and run.started_at.date().isoformat() in text
    tech = next(r for r in run.reports if r.area == "tech")
    trend = research.item_text(db, tech, "trend:0")
    assert "AI 공조 제어 확산" in trend and "병원 적용 증가" in trend and "https://example.com/a" in trend and "설비 운영 고객에 제안 기회" in trend
    assert research.item_text(db, tech, "trend:99") == "" and research.item_text(db, tech, "bad") == ""


def test_solution_context_includes_research_item(user_client, db, settings):
    run = finished_run(db, settings)
    _post(user_client, run, _suggest(run))
    sol = db.query(Solution).execution_options(**candidates.WITH).filter_by(name="수요반응(DR) 솔루션 발굴").one()
    ctx = cowork.build_context(db, KnowledgeMirror(settings.knowledge_dir), sol)
    assert "## 등록한 리서치 항목" in ctx.record and "DR 사업자 탐색" in ctx.record
    plain = Solution(name="직접 만든 것")
    db.add(plain); db.commit()
    assert "등록한 리서치 항목" not in cowork.build_context(db, KnowledgeMirror(settings.knowledge_dir), plain).record


def test_context_card_shows_origin_link(user_client, db, settings):
    run = finished_run(db, settings)
    _post(user_client, run, _suggest(run))
    sol = db.query(Solution).execution_options(**candidates.WITH).filter_by(name="수요반응(DR) 솔루션 발굴").one()
    page = user_client.get(f"/ai/solution/{sol.id}").text
    day = run.started_at.date().isoformat()
    assert f"리서치 {day} 보고서" in page and f'href="/research/runs/{run.id}"' in page
    plain = Solution(name="직접 만든 것")
    db.add(plain); db.commit()
    assert "보고서" not in user_client.get(f"/ai/solution/{plain.id}").text.split('aria-labelledby="h-cw-context"')[1]


# ---- Task 8: 리서치 항목 대화와 `register` 제안 ----

def _item_url(report, key="suggestion:0"):
    return f"/ai/research_report/{report.id}/{key}"


def _tok(client, url):
    m = re.search(r'name="_tok" value="([^"]+)"', client.get(url).text)
    return m.group(1) if m else ""


def _item_thread(db, report, key="suggestion:0", title="t", raw=None):
    t = AIThread(target_type="research_report", target_id=report.id, target_item=key, title=title)
    db.add(t)
    db.flush()
    m = None
    if raw is not None:
        target = cowork.get_target(db, "research_report", report.id, key)
        m = AIMessage(thread_id=t.id, role="assistant", content="a", suggestions=cowork.clean_suggestions(raw, "research_report", "", current=target))
        db.add(m)
    db.commit()
    return t, m


def _apply(client, t, m, sid=1):
    return client.post(f"/cowork/threads/{t.id}/messages/{m.id}/suggestions/{sid}/apply", follow_redirects=False)


def test_unicode_digit_keys_are_not_items(user_client, db, settings):
    run = finished_run(db, settings)
    rep = _suggest(run)
    for bad in ("suggestion:00", "suggestion:01", "suggestion:①", "suggestion:²", "suggestion:٣", "suggestion:-1", "suggestion:", "trend:0", "suggestion:9", "bad"):
        assert research.item_text(db, rep, bad) == "", bad
        assert user_client.get(_item_url(rep, bad)).status_code == 404, bad
    assert user_client.get(f"/ai/research_report/{rep.id}/suggestion:①").status_code == 404
    assert cowork.get_target(db, "research_report", rep.id, "suggestion:00") is None
    assert user_client.get(_item_url(rep, "suggestion:0")).status_code == 200


def test_research_item_chat_page_and_context(app, user_client, db, settings, fake_claude):
    run = finished_run(db, settings)
    rep = _suggest(run)
    page = user_client.get(_item_url(rep))
    assert page.status_code == 200
    html = page.text
    assert "수요반응(DR) 솔루션 발굴" in html and "이 항목을 자료로 담을 만한지 봐 줘" in html and "출처를 확인해 줘" in html
    assert f'href="/research/runs/{run.id}"' in html  # 기록으로 돌아가기 = 그 조사 화면
    assert 'name="item" value="suggestion:0"' in html
    sug = [{"kind": "register", "value": "DR 수요반응 플랫폼", "summary": "전기요금 변화에 맞춘 DR", "evidence": "DR 사업자 탐색"}]
    fake_claude.set(mode="stream", chunks=["등록할 만해요.", "\n<<<SUGGEST\n", json.dumps(sug, ensure_ascii=False), "\nSUGGEST>>>"])
    r = user_client.post(f"/cowork/research_report/{rep.id}/threads", data={"message": "등록할 만해?", "item": "suggestion:0", "_tok": _tok(user_client, _item_url(rep))},
                         follow_redirects=False)
    assert r.status_code == 303
    t = db.scalars(select(AIThread)).one()
    assert (t.target_type, t.target_id, t.target_item) == ("research_report", rep.id, "suggestion:0")
    assert nloc(r) == f"{_item_url(rep)}?thread={t.id}"
    process_next(app.state.session_factory, app.state.runner, settings)
    stdin = fake_claude.calls()[0]["stdin"]
    assert "수요반응(DR) 솔루션 발굴" in stdin and "DR 사업자 탐색" in stdin and "전기요금 정책 변화" in stdin and "`register`" in stdin
    db.expire_all()
    t = db.get(AIThread, t.id)
    s = t.messages[1].suggestions[0]
    assert (s["kind"], s["value"], s["summary"], s["basis_rev"], s["verified"]) == ("register", "DR 수요반응 플랫폼", "전기요금 변화에 맞춘 DR", "", True)
    shown = user_client.get(f"{_item_url(rep)}?thread={t.id}").text
    assert "자료로 담기: DR 수요반응 플랫폼" in shown and 'name="_rev"' not in shown
    assert "등록할 만해?" not in user_client.get(_item_url(rep, "suggestion:1")).text  # 항목마다 대화가 따로
    rows = [x for x in ai_inbox.pending(db) if x["source"] == "cowork"]
    assert rows[0]["url"] == f"{_item_url(rep)}?thread={t.id}" and rows[0]["title"] == "수요반응(DR) 솔루션 발굴"
    assert user_client.get("/ai/inbox").status_code == 200


def test_trend_item_context_has_insights(db, settings):
    run = finished_run(db, settings)
    tech = next(r for r in run.reports if r.area == "tech")
    item = cowork.get_target(db, "research_report", tech.id, "trend:0")
    assert item is not None and item.id == tech.id and item.key == "trend:0"
    ctx = cowork.build_context(db, KnowledgeMirror(settings.knowledge_dir), item)
    assert "AI 공조 제어 확산" in ctx.record and "설비 운영 고객에 제안 기회" in ctx.record
    facts = dict(cowork.TARGETS["research_report"].facts(item))
    assert facts["종류"] == "동향" and facts["출처 수"] == "1개"
    push = cowork.get_target(db, "research_report", _suggest(run).id, "suggestion:1")
    assert "이 제안이 가리키는 등록된 솔루션: AI 공조 최적제어" in cowork.build_context(db, KnowledgeMirror(settings.knowledge_dir), push).record  # 대상 솔루션 이름


def test_register_suggestion_creates_solution_and_moves_thread(user_client, db, settings):
    run = finished_run(db, settings)
    rep = _suggest(run)
    t, m = _item_thread(db, rep, raw=[{"kind": "register", "value": "DR 수요반응 플랫폼", "summary": "DR 한 줄 요약"}])
    other, _ = _item_thread(db, rep, title="둘째 대화")
    r = _apply(user_client, t, m)
    sol = db.scalars(select(Solution).where(Solution.origin_id == rep.id).execution_options(**candidates.WITH)).one()
    assert (sol.name, sol.summary, sol.origin_item) == ("DR 수요반응 플랫폼", "DR 한 줄 요약", "suggestion:0")
    assert nloc(r) == f"/ai/solution/{sol.id}?thread={t.id}&notice=cowork_registered"
    db.expire_all()
    for th in (db.get(AIThread, t.id), db.get(AIThread, other.id)):
        assert th.target_type == "solution" and th.target_id == sol.id and th.target_item == ""
        assert (th.origin_type, th.origin_id, th.origin_item) == ("research_report", rep.id, "suggestion:0")
    assert db.get(AIMessage, m.id).suggestions[0]["state"] == "applied"
    page = user_client.get(nloc(r)).text
    assert "자료로 담았어요" in page or "자료로 담기" in page


def test_register_twice_makes_one_solution_and_moves_threads(user_client, db, settings):
    run = finished_run(db, settings)
    rep = _suggest(run)
    first, m1 = _item_thread(db, rep, title="첫 대화", raw=[{"kind": "register", "value": "AI가 지은 이름"}])
    _post(user_client, run, rep)  # 실행 화면에서 먼저 등록
    sol = db.scalars(select(Solution).where(Solution.origin_id == rep.id).execution_options(**candidates.WITH)).one()
    db.expire_all()
    first = db.get(AIThread, first.id)
    assert (first.target_type, first.target_id, first.origin_item) == ("solution", sol.id, "suggestion:0")
    assert db.get(AIMessage, m1.id).suggestions[0]["state"] == "superseded"  # 옛 대상에 맞춘 제안은 닫는다
    late, m2 = _item_thread(db, rep, title="늦은 대화", raw=[{"kind": "register", "value": "다른 이름", "summary": "다른 요약"}])
    r = _apply(user_client, late, m2)
    assert nloc(r) == f"/ai/solution/{sol.id}?thread={late.id}&notice=already_registered"
    assert db.scalar(select(func.count()).select_from(Solution).where(Solution.origin_id == rep.id).execution_options(**candidates.WITH)) == 1
    db.expire_all()
    sol = db.get(Solution, sol.id)
    assert sol.name == "수요반응(DR) 솔루션 발굴" and sol.summary != "다른 요약"  # 이미 있는 솔루션은 덮어쓰지 않는다
    assert {(x.target_type, x.target_id) for x in db.scalars(select(AIThread))} == {("solution", sol.id)}
    assert db.get(AIMessage, m2.id).suggestions[0]["state"] == "applied"
    stale = _apply(user_client, first, m1)
    assert "notice=cowork_decided" in nloc(stale)


def test_register_suggestion_value_rules(db, settings):
    run = finished_run(db, settings)
    rep = _suggest(run)
    item = cowork.get_target(db, "research_report", rep.id, "suggestion:0")
    out = cowork.clean_suggestions([{"kind": "register", "value": "가" * 120, "summary": "나" * 400}, {"kind": "summary", "value": "x"}],
                                   "research_report", "", current=item)
    assert [x["kind"] for x in out] == ["register"] and len(out[0]["value"]) == 80 and len(out[0]["summary"]) == 300
    assert cowork.suggestion_text(out[0]) == "자료로 담기: " + "가" * 80
    plain = cowork.clean_suggestions([{"kind": "register", "value": "이름만"}], "research_report", "", current=item)
    assert plain[0]["summary"] == ""
    assert "summary" not in cowork.clean_suggestions([{"kind": "memo", "value": "m", "summary": "s"}], "partner", "")[0]


def test_run_page_links_to_item_chat(user_client, db, settings):
    run = finished_run(db, settings)
    rep = _suggest(run)
    tech = next(r for r in run.reports if r.area == "tech")
    _item_thread(db, tech, key="trend:1", title="a")
    _item_thread(db, tech, key="trend:1", title="b")

    def read(report, key):
        return user_client.get(f"/research/runs/{run.id}/read?item={report.id}-{key}").text

    assert f'href="{_item_url(rep)}">AI와 검토</a>' in read(rep, "suggestion-0")
    assert f'href="{_item_url(tech, "trend:1")}">AI 대화 2</a>' in read(tech, "trend-1")
    assert f'href="{_item_url(tech, "trend:0")}">AI와 검토</a>' in read(tech, "trend-0")
    _post(user_client, run, rep)
    sol = db.scalars(select(Solution).where(Solution.origin_id == rep.id).execution_options(**candidates.WITH)).one()
    page = read(rep, "suggestion-0")
    assert f'href="/research/candidates/{sol.id}"' in page and f'href="{_item_url(rep)}"' not in page  # 담은 항목은 자료로 간다


def test_delete_run_deletes_item_threads(admin_client, db, settings):
    run = finished_run(db, settings)
    rep = _suggest(run)
    _item_thread(db, rep, key="suggestion:1")
    keep = Solution(name="다른 솔루션")
    db.add(keep)
    db.commit()
    db.add(AIThread(target_type="solution", target_id=keep.id, title="남는 대화"))
    db.commit()
    r = admin_client.post(f"/research/runs/{run.id}/delete", follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    assert [(x.target_type, x.title) for x in db.scalars(select(AIThread))] == [("solution", "남는 대화")]


def test_push_suggestion_is_not_registered(user_client, db, settings):
    run = finished_run(db, settings)
    rep = _suggest(run)
    push = cowork.get_target(db, "research_report", rep.id, "suggestion:1")  # kind "push": 기존 솔루션을 밀자는 제안
    assert user_client.get(_item_url(rep, "suggestion:1")).status_code == 200  # 대화는 된다
    raw = [{"kind": "register", "value": "등록 안 됨"}, {"kind": "web", "value": "병원 공조 사례"}]
    assert [x["kind"] for x in cowork.clean_suggestions(raw, "research_report", "", current=push)] == ["web"]
    t = AIThread(target_type="research_report", target_id=rep.id, target_item="suggestion:1", title="t")
    db.add(t)
    db.flush()
    m = AIMessage(thread_id=t.id, role="assistant", content="a", suggestions=[{"id": 1, "kind": "register", "value": "억지 등록", "summary": "",
                  "due": None, "evidence": "", "verified": False, "from_chat": False, "basis_rev": "", "state": "pending", "decided_by": None, "decided_at": None}])
    db.add(m)
    db.commit()
    assert "notice=cowork_not_applicable" in nloc(_apply(user_client, t, m))
    assert _post(user_client, run, rep, index=1).status_code == 400
    assert db.scalar(select(func.count()).select_from(Solution).where(Solution.origin_id == rep.id).execution_options(**candidates.WITH)) == 0


def test_register_one_per_answer(db, settings):
    run = finished_run(db, settings)
    item = cowork.get_target(db, "research_report", _suggest(run).id, "suggestion:0")
    raw = [{"kind": "register", "value": "첫 이름"}, {"kind": "register", "value": "둘째 이름"}]
    assert [x["value"] for x in cowork.clean_suggestions(raw, "research_report", "", current=item)] == ["첫 이름"]


def test_register_from_chat_marks_ai_source(user_client, db, settings):
    """대화에서 등록한 솔루션은 다른 AI 반영처럼 이력에 "AI 제안" 표시가 붙는다 (실행 화면 등록은 사람)."""
    from app.models import SolutionChange

    run = finished_run(db, settings)
    rep = _suggest(run)
    t, m = _item_thread(db, rep, raw=[{"kind": "register", "value": "DR 수요반응 플랫폼"}])
    _apply(user_client, t, m)
    sol = db.scalars(select(Solution).where(Solution.origin_id == rep.id).execution_options(**candidates.WITH)).one()
    rows = db.scalars(select(SolutionChange).where(SolutionChange.solution_id == sol.id)).all()
    assert rows and {r.source for r in rows} == {"ai"}
    assert "AI 제안" in user_client.get(f"/solutions/{sol.id}").text
    tech = next(r for r in run.reports if r.kind == "area" and r.area == "tech")
    _post(user_client, run, tech, "trend", 0)  # 실행 화면 등록
    other = db.scalars(select(Solution).where(Solution.origin_id == tech.id, Solution.origin_item == "trend:0").execution_options(**candidates.WITH)).one()
    assert {r.source for r in db.scalars(select(SolutionChange).where(SolutionChange.solution_id == other.id))} == {""}
