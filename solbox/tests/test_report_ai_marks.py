"""업무 보고에서 "AI 는 돕고, 결정은 사람이 한다": AI 가 쓴 구역 문구 표시, 다시 쓰기가 사람 문구를 지킴,
실적 요약 글을 AI 로 바꿀 때 되묻기, 실적 요약 글의 숫자 확인."""
import json
import re
from datetime import date

from app import reports
from app.ai.queue import process_next
from app.models import AIJob, Report

W2 = (date(2026, 11, 23), date(2026, 11, 29))
REV = re.compile(r'name="_rev" value="([^"]+)"')
TOK = re.compile(r'name="_tok" value="([^"]+)"')
AI_MARK = "AI 문구 · 확인해 주세요"

AI_NOTES = {"kpi": ["AI 요약 숫자 문장이에요."], "activities": ["AI 활동 문장이에요."], "opps": ["AI 영업기회 문장이에요."],
            "proposals": ["AI 제안 문장이에요."], "check": ["AI 점검 문장이에요."], "plan": ["AI 계획 문장이에요."], "issues": ["AI 이슈 문장이에요."]}


def _run(app, settings):
    return process_next(app.state.session_factory, app.state.runner, settings)


def _report(db, status="draft", **kw):
    r = Report(unit="week", period_start=W2[0], period_end=W2[1], status=status, **kw)
    db.add(r)
    db.commit()
    return r


def _confirmed_with_ai_notes(app, user_client, db, settings, fake_claude):
    """사람이 계획 문구만 쓴 보고를 확정하고, 자동 보고 문구 작업을 돌린다."""
    rep = _report(db, status="planning", section_notes={"plan": ["내가 쓴 계획 문구"]})
    tok = TOK.search(user_client.get(f"/reports/{rep.id}?step=files").text).group(1)
    fake_claude.set(result=json.dumps(AI_NOTES, ensure_ascii=False))
    user_client.post(f"/reports/{rep.id}/confirm", data={"_tok": tok}, follow_redirects=False)
    _run(app, settings)
    db.expire_all()
    return db.get(Report, rep.id)


# ---- 1. AI 가 쓴 구역 표시 ----

def test_auto_notes_are_marked_until_a_person_saves(app, user_client, db, settings, fake_claude):
    rep = _confirmed_with_ai_notes(app, user_client, db, settings, fake_claude)
    assert reports.notes_of(rep)["kpi"] == AI_NOTES["kpi"]
    assert reports.ai_note_keys(rep) == ["kpi", "activities", "opps", "proposals", "check", "issues"]  # 사람이 쓴 계획 문구는 AI 문구가 아니다
    files = user_client.get(f"/reports/{rep.id}?step=files").text
    assert AI_MARK in files
    assert "AI가 쓴 문구가 6구역 있어요. 파일을 만들기 전에 확인해 주세요" in files
    result = user_client.get(f"/reports/{rep.id}?step=result").text
    assert AI_MARK in result  # 구역 카드 아래 "보고 문구"에도

    # 사람이 그 구역을 확인해 저장하면 (글을 바꾸지 않아도) 표시가 지워진다
    rev = REV.search(result).group(1)
    r = user_client.post(f"/reports/{rep.id}/notes", data={"_rev": rev, "step": "result", "sn_kpi": "AI 요약 숫자 문장이에요."}, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    rep = db.get(Report, rep.id)
    assert reports.ai_note_keys(rep) == ["activities", "opps", "proposals", "check", "issues"]
    assert reports.notes_of(rep)["kpi"] == AI_NOTES["kpi"]
    assert "AI가 쓴 문구가 5구역 있어요" in user_client.get(f"/reports/{rep.id}?step=files").text


def test_report_file_has_no_ai_mark(app, user_client, db, settings, fake_claude):
    """보고서 파일은 사람이 확인한 뒤 내보내는 문서라 표시를 넣지 않는다 (화면만 알린다)."""
    rep = _confirmed_with_ai_notes(app, user_client, db, settings, fake_claude)
    r = user_client.post(f"/reports/{rep.id}/files", data={"fmt": "md"}, follow_redirects=False)
    assert r.status_code == 303
    text = user_client.get(f"/reports/{rep.id}/files/md").content.decode("utf-8")
    assert "AI 요약 숫자 문장이에요." in text and "AI 문구" not in text and "_source" not in text


def test_confirm_keeps_marks_and_notes_of_ignores_them(db):
    rep = _report(db, status="planning", section_notes={"kpi": ["AI 문장"], "_source": {"kpi": "ai", "nope": "ai", "plan": "ai"}})
    assert reports.notes_of(rep) == {"kpi": ["AI 문장"]}
    assert reports.ai_note_keys(rep) == ["kpi"]  # 모르는 구역·문구가 없는 구역의 표시는 보지 않는다
    reports.confirm(db, rep, None)
    db.commit()
    assert reports.ai_note_keys(rep) == ["kpi"]
    assert set(reports.notes_of(rep)) == set(reports.NOTE_KEYS)


# ---- 2. 다시 쓰기는 사람이 고친 구역을 덮지 않는다 ----

def test_rewrite_keeps_sections_a_person_wrote(app, user_client, db, settings, fake_claude):
    rep = _report(db, status="planning")
    defaults = reports.default_notes(reports.data_of(db, rep), [], [])
    rep.section_notes = {"kpi": ["내가 고친 요약"], "check": defaults["check"], "opps": ["AI 옛 문장"], "_source": {"opps": "ai"}}
    db.commit()
    page = user_client.get(f"/reports/{rep.id}?step=files").text
    assert "직접 고친 구역은 그대로 둬요" in page
    fake_claude.set(result=json.dumps(AI_NOTES, ensure_ascii=False))
    r = user_client.post(f"/reports/{rep.id}/ai/notes", follow_redirects=False)
    assert r.status_code == 303
    _run(app, settings)
    db.expire_all()
    rep = db.get(Report, rep.id)
    notes = reports.notes_of(rep)
    assert notes["kpi"] == ["내가 고친 요약"]  # 사람이 고친 구역
    assert notes["check"] == AI_NOTES["check"]  # 기본 문장 그대로였던 구역
    assert notes["opps"] == AI_NOTES["opps"]  # AI 문구였던 구역
    assert notes["plan"] == AI_NOTES["plan"]  # 비어 있던 구역
    assert "kpi" not in reports.ai_note_keys(rep) and {"check", "opps", "plan"} <= set(reports.ai_note_keys(rep))


def test_rewrite_does_not_cover_text_saved_while_ai_wrote(app, user_client, db, settings, fake_claude, monkeypatch):
    rep = _report(db, status="planning", section_notes={"opps": ["AI 옛 문장"], "_source": {"opps": "ai"}})
    user_client.post(f"/reports/{rep.id}/ai/notes")
    from app.ai.runner import ClaudeRunner

    def run(self, prompt, **kw):
        with app.state.session_factory() as other:  # AI가 쓰는 동안 사람이 그 구역을 고쳐 저장했다 (표시가 지워진다)
            o = other.get(Report, rep.id)
            o.section_notes = {"opps": ["사람이 고친 문장"]}
            other.commit()
        return json.dumps(AI_NOTES, ensure_ascii=False)

    monkeypatch.setattr(ClaudeRunner, "run", run)
    _run(app, settings)
    db.expire_all()
    assert reports.notes_of(db.get(Report, rep.id))["opps"] == ["사람이 고친 문장"]


# ---- 3. 실적 요약 글을 AI 로 바꿀 때 되묻기 ----

def test_summary_rewrite_asks_first_when_text_exists(user_client, db):
    rep = _report(db, summary_md="사람이 쓴 요약")
    page = user_client.get(f"/reports/{rep.id}?step=result").text
    assert re.search(r'action="/reports/%d/ai/summary"[^>]*data-confirm="[^"]+"[^>]*data-confirm-field="overwrite"' % rep.id, page)
    r = user_client.post(f"/reports/{rep.id}/ai/summary", follow_redirects=False)  # 스크립트 없이: 서버가 되묻는다
    assert r.status_code == 200 and db.query(AIJob).count() == 0
    assert "지금 요약 글을 AI가 새로 쓴 글로 바꿔요" in r.text and 'name="overwrite" value="1"' in r.text
    r = user_client.post(f"/reports/{rep.id}/ai/summary", data={"overwrite": "1"}, follow_redirects=False)
    assert r.status_code == 303 and db.query(AIJob).count() == 1


def test_summary_first_write_needs_no_question(user_client, db):
    rep = _report(db)
    page = user_client.get(f"/reports/{rep.id}?step=result").text
    assert not re.search(r'action="/reports/%d/ai/summary"[^>]*data-confirm=' % rep.id, page)
    r = user_client.post(f"/reports/{rep.id}/ai/summary", follow_redirects=False)
    assert r.status_code == 303 and db.query(AIJob).count() == 1


def test_summary_rewrite_on_confirmed_report_also_asks(user_client, db):
    """확정 뒤에도 요약 글은 사람이 고칠 수 있는 글이라 AI 다시 쓰기도 막지 않는다 (계획·점검만 잠긴다). 되묻기는 같다."""
    rep = _report(db, status="confirmed", summary_md="확정 때 요약", file_names={"md": "x.md"})
    r = user_client.post(f"/reports/{rep.id}/ai/summary", follow_redirects=False)
    assert r.status_code == 200 and db.query(AIJob).count() == 0
    assert "이미 만든 보고서 파일" in r.text
    assert user_client.post(f"/reports/{rep.id}/ai/summary", data={"overwrite": "1"}, follow_redirects=False).status_code == 303


# ---- 4. 실적 요약 글의 숫자 확인 ----

def test_summary_number_check():
    data = {"kpis": {"activities": 14, "activities_prev": 11, "won": 1}, "opportunities": [], "proposals": []}
    summary = "1. 활동 기록 14건, 수주 1건이에요.\n- 고객 9곳을 만났어요 (12-04 기준).\n\n**지난 기간 대비 +3**"
    assert reports.summary_warnings(summary, data) == [("- 고객 9곳을 만났어요 (12-04 기준).", ["9"])]  # 목록 번호·날짜는 보지 않는다
    assert reports.summary_warnings("이슈 2건이 밀렸어요.", data, issues_text="견적 2건 보류") == []  # 이슈·건의 글의 숫자는 된다
    assert reports.summary_warnings("", data) == []


def test_summary_number_check_on_screen(user_client, db):
    rep = _report(db, summary_md="- 활동 기록 77건이에요.")
    page = user_client.get(f"/reports/{rep.id}?step=result").text
    assert 'data-code="summary-number-check"' in page and "77" in page
    rep.summary_md = "- 활동 기록 0건이에요."
    db.commit()
    assert 'data-code="summary-number-check"' not in user_client.get(f"/reports/{rep.id}?step=result").text
