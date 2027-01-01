"""받은 메모 → 회의록 (2026-12-31): 기록·정리 중·확인 전·확인함·기록 안 함과, 전사록 원문은 기록한 본인만 보는 것."""
import json
import re
import threading
from datetime import date

import pytest
from sqlalchemy import select

from app import minutes, thingz
from app.ai.queue import fail_stale_running, process_next
from app.knowledge import KnowledgeMirror
from app.models import (
    AIJob, Activity, ActivityTranscript, Customer, CustomerNeed, DeletionLog, FollowUp, Memo, Opportunity, Partner, Project, Team, TextChange, User,
)
from tests.conftest import _logged_in_client, make_user, nloc

SECRET = "비밀낱말사과나무"  # 전사록에만 있고 회의록에는 없는 낱말
TALK = f"{SECRET} 이라고 했고 전력비를 줄이는 이야기를 오래 나누었다. " * 6
DRAFT = {
    "kind": "partner", "date": "2020-01-01", "title": "전력비 절감 회의", "attendees": [{"name": "홍길동", "title": "과장", "company": "가나시청", "internal": False}],
    "discussion": ["전력비 절감 방안", "요금은 300만 원 (받아쓰기 확인 필요)"], "decisions": ["견적을 다시 받는다"],
    "follow_ups": [{"task": "견적 보내기", "owner": "kim", "due": "2027-01-08"}, {"task": "현장 방문", "owner": "", "due": ""}],
    "demand_signals": [{"customer": "가나시청", "content": "전기요금을 낮추고 싶다", "field": ""}],
    "mentions": {"solutions": [], "customers": ["가나시청"], "projects": [], "partners": []},
}


@pytest.fixture(autouse=True)
def _on(worker_on):
    pass


def _memo(db, sid="a", title="[회의] 2026-12-30 10:58", notes=TALK, owner="kim", **kw):
    who = db.scalar(select(User).where(User.username == owner))
    m = Memo(owner_id=who.id, source="thingz", source_id=sid, title=title, notes=notes, checklist=[], links=[], **kw)
    db.add(m)
    db.commit()
    return m


def _saw(*memos):
    """화면의 줄이 함께 보내는 값: 긴 메모로 보였는지 짧은 메모로 보였는지."""
    return {f"saw_{m.id}": "long" if minutes.needs_ai(m) else "short" for m in memos}


def _record(client, m, **data):
    return client.post("/memos/record", data={"only": str(m.id), **_saw(m), **data}, follow_redirects=False)


def _work(app, settings):
    n = 0
    while process_next(app.state.session_factory, app.state.runner, settings):
        n += 1
    return n


@pytest.fixture
def made(app, user_client, db, settings, fake_claude):
    """kim 이 기록해 AI가 저장한 "확인 전" 회의록. (메모, 활동 기록)"""
    db.add(Customer(name="가나시청"))
    db.commit()
    fake_claude.set(mode="ok", result=json.dumps(DRAFT))
    m = _memo(db)
    assert nloc(_record(user_client, m)) == "/memos?notice=memo_batch.0.1.0.0"
    assert _work(app, settings) == 1
    db.expire_all()
    return m, db.get(Activity, m.activity_id)


def _team_world(app, db):
    """kim 과 같은 팀(lee)·다른 팀(park)·관리자(admin) 의 로그인."""
    a, b = Team(name="가팀"), Team(name="나팀")
    db.add_all([a, b])
    db.commit()
    clients = {n: _logged_in_client(app, db, n, "admin" if n == "boss" else "user") for n in ("lee", "park", "boss")}
    for name, team in (("kim", a), ("lee", a), ("park", b), ("boss", b)):
        db.scalar(select(User).where(User.username == name)).team_id = team.id
    db.commit()
    return clients


# ---------- 기록 → 회의록 ----------

def test_long_memo_becomes_minutes_without_a_human_save(app, made, user_client, db, fake_claude):
    m, a = made
    assert a.title == "전력비 절감 회의" and a.review_state == "pending" and a.raw_text == ""
    assert a.kind == "meeting" and a.date == date(2026, 12, 30)  # 줄의 종류·날짜가 AI가 짐작한 값보다 먼저다
    assert "## 참석자" in a.summary_md and "## 논의 내용" in a.summary_md and "## 결정 사항" in a.summary_md
    assert [c.name for c in a.customers] == ["가나시청"]
    row = db.get(ActivityTranscript, a.id)
    assert row.text == thingz.memo_text(m) and row.owner_id == a.created_by_id == m.owner_id  # 글자 그대로
    assert "## 받아쓴 글" in fake_claude.calls()[0]["stdin"] and m.record_job_id is None
    job = db.scalar(select(AIJob))
    assert job.status == "done" and job.input == {"memo_id": m.id} and SECRET not in job.result  # 끝난 작업에는 원문이 남지 않는다


def test_original_survives_things_resend_and_delete(made, db):
    m, a = made
    text = db.get(ActivityTranscript, a.id).text
    kim = db.get(User, m.owner_id)
    thingz.save_items(db, kim, [{"id": "a", "title": "바뀐 제목", "notes": "바뀐 글"}])
    assert db.get(ActivityTranscript, a.id).text == text
    thingz.save_items(db, kim, [{"id": "a", "removed": True}])
    db.expire_all()
    assert db.get(ActivityTranscript, a.id).text == text and db.get(Activity, a.id).summary_md


@pytest.mark.parametrize("n,ai", [(99, False), (100, True)])
def test_short_memo_boundary(app, user_client, db, n, ai):
    m = _memo(db, title="아주 긴 제목은 세지 않는다 " * 10, notes="가 " * n)
    _record(user_client, m)
    db.expire_all()
    assert (db.scalar(select(AIJob)) is not None) is ai and (m.activity_id is None) is ai
    if not ai:
        a = db.get(Activity, m.activity_id)
        assert a.raw_text == thingz.memo_text(m) and a.review_state == "" and db.get(ActivityTranscript, a.id) is None  # 전사록이 아니라 지금처럼 팀이 본다
        assert "짧은 메모" in user_client.get("/memos?box=recorded").text


def test_checklist_counts_toward_the_length():
    assert minutes.needs_ai(Memo(title="x", notes="가" * 60, checklist=[{"title": "나" * 40}]))
    assert not minutes.needs_ai(Memo(title="x", notes="가" * 60, checklist=[{"title": "나" * 39 + "  "}]))


def test_two_presses_make_one_record(app, user_client, db, settings, fake_claude):
    fake_claude.set(mode="ok", result=json.dumps(DRAFT))
    m = _memo(db)
    first, second = _record(user_client, m), _record(user_client, m)
    assert "memo_batch.0.1.0.0" in nloc(first) and "memo_again" in nloc(second)
    assert len(db.scalars(select(AIJob)).all()) == 1
    _work(app, settings)
    assert "memo_again" in nloc(_record(user_client, m))
    assert len(db.scalars(select(Activity)).all()) == 1


@pytest.mark.parametrize("notes", [TALK, "짧은 글"])
def test_two_windows_at_once_make_one_record(app, user_client, db, notes):
    """두 창에서 동시에 눌러도 한 건 (쓰기 잠금 안에서 메모의 상태를 다시 본다)."""
    m = _memo(db, notes=notes)
    kim_id, results, gate = m.owner_id, [], threading.Barrier(4)

    def go():
        with app.state.session_factory() as s:
            user = s.get(User, kim_id)
            gate.wait()
            done = minutes.press(s, user, [m.id], {m.id: {"saw": "long" if notes == TALK else "short"}}, ai_off=False)
            results.append((len(done.saved) + done.queued, done.again))

    threads = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == [(0, 1), (0, 1), (0, 1), (1, 0)]
    assert len(db.scalars(select(AIJob)).all()) + len(db.scalars(select(Activity)).all()) == 1


def test_one_of_many_fails_and_the_rest_are_saved(app, user_client, db, settings, fake_claude, monkeypatch):
    fake_claude.set(mode="ok", result=json.dumps(DRAFT))
    ms = [_memo(db, sid=str(i), title=f"[회의] 2026-12-30 1{i}:00") for i in range(3)]
    user_client.post("/memos/record", data={"pick": [str(m.id) for m in ms], **_saw(*ms)})
    real = minutes.save_minutes

    def save(session, job_input, draft):
        if job_input["memo_id"] == ms[1].id:
            raise RuntimeError("시험용 실패")
        return real(session, job_input, draft)

    monkeypatch.setattr(minutes, "save_minutes", save)
    assert _work(app, settings) == 3
    db.expire_all()
    assert [m.activity_id is not None for m in ms] == [True, False, True]
    page = user_client.get("/memos").text
    assert "다시 볼 것 <b>1</b>" in page and "다시 시도" in page and "알 수 없는 오류가 발생했어요" in page


def test_restart_during_processing_then_retry(app, user_client, db, settings, fake_claude):
    """정리하는 동안 서버가 다시 켜지면 실패 줄이 되고, 다시 시도하면 새 작업으로 한 건만 저장된다."""
    fake_claude.set(mode="ok", result=json.dumps(DRAFT))
    m = _memo(db)
    _record(user_client, m)
    job = db.scalar(select(AIJob))
    job.status = "running"
    db.commit()
    assert "AI가 정리하고 있어요" in user_client.get("/memos").text
    assert fail_stale_running(db) == 1  # 서버 시작 때 하는 일
    page = user_client.get("/memos").text
    assert "서버가 다시 시작되어 작업이 중단되었어요" in page and "다시 시도" in page
    assert "memo_batch.0.1.0.0" in nloc(_record(user_client, m))
    db.expire_all()
    old, new = db.scalars(select(AIJob).order_by(AIJob.id)).all()
    assert m.record_job_id == new.id and old.input == {"memo_id": m.id}  # 버린 작업의 원문은 비운다
    _work(app, settings)
    db.expire_all()
    assert m.activity_id is not None and len(db.scalars(select(Activity)).all()) == 1


def test_waiting_job_survives_a_restart(app, user_client, db, settings, fake_claude):
    fake_claude.set(mode="ok", result=json.dumps(DRAFT))
    m = _memo(db)
    _record(user_client, m)
    assert fail_stale_running(db) == 0
    assert _work(app, settings) == 1
    db.expire_all()
    assert m.activity_id is not None


def test_late_result_of_an_abandoned_job_saves_nothing(app, user_client, db, settings, fake_claude):
    """다시 눌러 새 작업이 생긴 뒤 옛 작업이 끝나도 두 건이 되지 않고, AI도 부르지 않는다."""
    fake_claude.set(mode="ok", result=json.dumps(DRAFT))
    m = _memo(db)
    _record(user_client, m)
    stale = db.scalar(select(AIJob))
    payload = {**stale.input, "_job_id": stale.id}
    m.record_job_id = stale.id + 100  # 그 사이 새 작업
    db.commit()
    _work(app, settings)
    assert fake_claude.calls() == []
    from app.ai.tasks import ActivityDraft

    with app.state.session_factory() as s:
        assert minutes.save_minutes(s, payload, ActivityDraft.model_validate(DRAFT)) is None
    assert db.scalars(select(Activity)).all() == []


def test_things_edit_and_delete_during_processing(app, user_client, db, settings, fake_claude):
    fake_claude.set(mode="ok", result=json.dumps(DRAFT))
    m = _memo(db)
    before = thingz.memo_text(m)
    _record(user_client, m)
    kim = db.get(User, m.owner_id)
    thingz.save_items(db, kim, [{"id": "a", "title": "바뀜", "notes": "바뀐 글"}])
    thingz.save_items(db, kim, [{"id": "a", "removed": True}])
    assert "정리 중" in user_client.get("/memos").text  # 띵즈에서 지워도 정리 중인 줄은 보인다
    _work(app, settings)
    db.expire_all()
    assert db.get(ActivityTranscript, m.activity_id).text == before
    assert "확인하기" in user_client.get("/memos?box=recorded").text


def test_save_error_never_carries_the_transcript(app, user_client, db, settings, fake_claude, monkeypatch, caplog):
    """SQL 오류 글에는 넣던 값이 실린다: 작업의 오류 글과 로그에 전사록이 남지 않는다."""
    from sqlalchemy.exc import IntegrityError

    fake_claude.set(mode="ok", result=json.dumps(DRAFT))
    m = _memo(db)
    _record(user_client, m)

    def boom(*args):
        raise IntegrityError("INSERT …", {"text": TALK}, Exception(TALK))

    monkeypatch.setattr(minutes, "_save_minutes", boom)
    _work(app, settings)
    db.expire_all()
    job = db.scalar(select(AIJob))
    assert job.status == "failed" and job.error == minutes.SAVE_FAILED and SECRET not in caplog.text


def test_row_customer_wins_and_unknown_name_waits_for_the_human(app, user_client, db, settings, fake_claude):
    db.add_all([Customer(name="가나시청"), Customer(name="다라테크")])
    db.commit()
    fake_claude.set(mode="ok", result=json.dumps({**DRAFT, "mentions": {"customers": ["가나시청", "새로운회사"], "partners": ["모르는파트너"]}}))
    a, b = _memo(db, sid="a"), _memo(db, sid="b")
    _record(user_client, a, **{f"customer_{a.id}": "다라테크", f"date_{a.id}": "2026-12-01", f"kind_{a.id}": "tapping"})
    _record(user_client, b, **{f"customer_{b.id}": "없는회사"})
    _work(app, settings)
    db.expire_all()
    ra, rb = db.get(Activity, a.activity_id), db.get(Activity, b.activity_id)
    assert [c.name for c in ra.customers] == ["다라테크"] and ra.date == date(2026, 12, 1) and ra.kind == "tapping"
    assert [n["name"] for n in minutes.new_names(ra)] == ["모르는파트너"]
    assert rb.customers == [] and [n["name"] for n in minutes.new_names(rb)] == ["없는회사", "새로운회사", "모르는파트너"]
    assert len(db.scalars(select(Customer)).all()) == 2 and db.scalars(select(Partner)).all() == []  # 저절로 생기지 않는다


def test_project_of_another_team_is_not_linked(app, user_client, db, settings, fake_claude):
    _team_world(app, db)
    other = db.scalar(select(User).where(User.username == "park"))
    c = Customer(name="가나시청")
    db.add(c)
    db.flush()
    db.add(Project(name="남의 팀 프로젝트", customer_id=c.id, team_id=other.team_id, created_by_id=other.id))
    db.commit()
    fake_claude.set(mode="ok", result=json.dumps({**DRAFT, "mentions": {"projects": ["남의 팀 프로젝트"]}}))
    m = _memo(db)
    _record(user_client, m)
    _work(app, settings)
    db.expire_all()
    assert db.get(Activity, m.activity_id).projects == []


# ---------- AI 꺼짐, 원문만 보관 ----------

@pytest.mark.ai_gate
def test_ai_off_keeps_long_memos_and_saves_short_ones(app, user_client, db):
    app.state.settings.ai_worker_enabled = False
    long, short = _memo(db, sid="a"), _memo(db, sid="b", notes="짧은 글")
    page = user_client.get("/memos").text
    assert f'name="only" value="{long.id}" data-summary-skip disabled' in page and f'name="only" value="{short.id}" data-summary-skip>기록' in page
    assert "긴 메모 기록" in page and "지금 기록할 수 없어요" in page
    r = user_client.post("/memos/record", data={"pick": [str(long.id), str(short.id)], **_saw(long, short)}, follow_redirects=False)
    assert nloc(r) == "/memos?notice=memo_batch.1.0.0.1"
    db.expire_all()
    assert long.activity_id is None and long.record_job_id is None and short.activity_id is not None and db.scalars(select(AIJob)).all() == []
    user_client.post("/memos/record", data={"keep": str(long.id)})
    db.expire_all()
    assert long.activity_id is not None


@pytest.mark.parametrize("notes", [TALK, f"{SECRET} 짧은 글"])
def test_keep_original_only_never_reaches_ai_or_team(app, user_client, db, settings, fake_claude, notes):
    """언제든 고를 수 있는 `원문만 보관`: AI에 보내지 않고 원문은 본인만. 다른 AI 작업의 재료에도 들어가지 않는다."""
    c = Customer(name="가나시청")
    db.add(c)
    db.commit()
    others = _team_world(app, db)
    m = _memo(db, notes=notes)
    assert f'name="keep" value="{m.id}"' in user_client.get("/memos").text
    r = user_client.post("/memos/record", data={"keep": str(m.id), f"customer_{m.id}": "가나시청"}, follow_redirects=False)
    assert nloc(r) == "/memos?notice=memo_kept.0" and "원문은 나만 볼 수 있어요" in user_client.get(r.headers["location"]).text
    db.expire_all()
    a = db.get(Activity, m.activity_id)
    assert a.review_state == "kept" and a.raw_text == a.summary_md == "" and [x.id for x in a.customers] == [c.id]
    assert db.scalars(select(AIJob)).all() == []
    assert SECRET in user_client.get(f"/activities/{a.id}").text
    for name in ("lee", "boss"):
        page = others[name].get(f"/activities/{a.id}").text
        assert SECRET not in page and "원문만" in page and "정리한 회의록이 없는 기록이에요" in page and "전사록 원문" not in page
    assert SECRET not in _all_ai_material(app, db, settings, a, c)
    mirror = KnowledgeMirror(settings.knowledge_dir)
    assert not mirror.path_for(a).exists() and a.title not in mirror.path_for(c).read_text(encoding="utf-8")
    # 기록한 뒤에는 본인도 옛 화면·주소에서 AI 정리로 보낼 수 없다
    r = user_client.get(f"/activities/new?memo={m.id}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/activities/{a.id}"
    r = user_client.post("/activities/draft", data={"raw_text": notes, "memo_id": str(m.id)}, follow_redirects=False)
    assert r.headers["location"] == f"/activities/{a.id}" and db.scalars(select(AIJob)).all() == [] and fake_claude.calls() == []


def _all_ai_material(app, db, settings, a, customer) -> str:
    """이 기록이 닿을 수 있는 AI 재료를 모두 만들어 한 글로 (지식 사본 전체, 영업기회 분석, 업무 보고 문구, 대상별 대화, 카드 조회)."""
    from app import card_lookup, cowork_items, opportunity_ai, reports
    from app.ai import report_tasks
    from app.models import Report

    opp = Opportunity(name="가나 절감", customer_id=customer.id, stage="discovery")
    need = CustomerNeed(content="낮은 요금", customer_name="가나시청", customer_id=customer.id, activity_id=a.id)
    db.add_all([opp, need])
    a.opportunities.append(opp)
    rep = Report(unit="week", period_start=date(2026, 12, 28), period_end=date(2027, 1, 3), status="draft", team_id=a.team_id)
    db.add(rep)
    db.commit()
    KnowledgeMirror(settings.knowledge_dir).rebuild_all(db, settings.uploads_dir)
    parts = [p.read_text(encoding="utf-8") for p in settings.knowledge_dir.rglob("*.md")]
    parts += [opportunity_ai.build_prompt(db, opp, date(2026, 12, 31))[0], cowork_items.need_text(db, need), card_lookup.activity_line(a),
              json.dumps(report_tasks.material(db, rep), ensure_ascii=False, default=str), json.dumps(reports.data_of(db, rep), ensure_ascii=False, default=str)]
    return "\n".join(parts)


# ---------- 원문은 기록한 본인만 ----------

def test_transcript_is_only_on_the_recorders_screens(app, made, user_client, db, settings):
    m, a = made
    others = _team_world(app, db)
    db.get(User, m.owner_id)
    a.team_id = db.scalar(select(User.team_id).where(User.username == "kim"))
    db.commit()
    db.scalar(select(User).where(User.username == "boss")).view_all_teams = True
    db.commit()
    mine = user_client.get(f"/activities/{a.id}").text
    assert SECRET in mine and "전사록 원문 보기" in mine and "원문은 나만 봐요" in mine
    paths = [f"/activities/{a.id}", f"/activities/{a.id}/edit", f"/activities/{a.id}/review", f"/search?q={SECRET}", f"/activities?q={SECRET}", "/activities", "/", "/memos?box=all",
             f"/search/preview?q={SECRET}"]
    for name in ("lee", "boss"):
        assert others[name].get(f"/activities/{a.id}").status_code == 200
        for path in paths:
            page = others[name].get(path).text
            assert SECRET not in page.replace(f'value="{SECRET}"', "").replace(f"q={SECRET}", "").replace(f"“{SECRET}”", "").replace(f"'{SECRET}'", "") or f"/activities/{a.id}" not in page, (name, path)
            assert "이야기를 오래 나누었다" not in page, (name, path)
        page = others[name].get(f"/activities/{a.id}").text
        assert "전사록 원문" not in page and "AI가 정리했고 아직 확인 전이에요" in page and "견적 보내기" not in page  # 확인 전 할 일도 본인에게만
        assert "이야기를 오래" not in others[name].get(f"/activities/{a.id}/edit").text
    assert others["park"].get(f"/activities/{a.id}").status_code == 404  # 다른 팀에는 회의록도 보이지 않는다
    for name, client in (("kim", user_client), *others.items()):  # 원문에만 있는 낱말로는 아무도 활동 기록을 찾지 못한다 (본인은 받은 메모에서 찾는다)
        assert "전력비 절감 회의" not in client.get(f"/activities?q={SECRET}").text, name
        assert "전력비 절감 회의" not in client.get(f"/search?q={SECRET}").text, name
    assert "전력비 절감 회의" in user_client.get(f"/memos?box=recorded&q={SECRET}").text


def test_admin_pages_do_not_show_the_transcript(app, user_client, db, settings, fake_claude):
    boss = _logged_in_client(app, db, "boss", "admin")
    fake_claude.set(mode="is_error", result="Invalid API key")
    m = _memo(db)
    _record(user_client, m)
    for path in ("/admin/jobs", "/admin/system"):
        assert SECRET not in boss.get(path).text
    _work(app, settings)
    job = db.scalar(select(AIJob))
    db.refresh(job)
    assert job.status == "failed"
    page = boss.get("/admin/system").text
    assert SECRET not in page and SECRET not in boss.get("/admin/jobs").text and "/memos#memo" not in page  # 남의 메모로 가는 링크를 두지 않는다
    assert boss.get(f"/jobs/{job.id}/status").status_code == 200 and SECRET not in boss.get(f"/jobs/{job.id}/status").text
    assert boss.post(f"/jobs/{job.id}/retry").status_code == 400  # 다시 시도는 본인이 받은 메모에서


def test_no_ai_material_or_export_has_the_transcript(app, made, user_client, db, settings):
    m, a = made
    c = db.scalar(select(Customer))
    before = _all_ai_material(app, db, settings, a, c)
    assert SECRET not in before and "전력비 절감 방안" not in before  # 확인 전에는 회의록 글도 AI가 읽는 곳에 없다
    assert not KnowledgeMirror(settings.knowledge_dir).path_for(a).exists()
    rev = _rev(user_client, a)
    user_client.post(f"/activities/{a.id}/review", data={"_rev": rev})
    db.expire_all()
    copy = KnowledgeMirror(settings.knowledge_dir).path_for(a).read_text(encoding="utf-8")
    assert "전력비 절감 방안" in copy and SECRET not in copy and "## 원문" not in copy
    from app.models import Report

    rep = db.scalar(select(Report))
    for path in (f"/reports/{rep.id}", f"/reports/{rep.id}?step=files", f"/reports/{rep.id}/view", f"/reports/{rep.id}/export.html"):
        assert SECRET not in user_client.get(path).text


def test_someone_elses_edit_keeps_the_original_and_the_mark(app, made, db):
    m, a = made
    text = db.get(ActivityTranscript, a.id).text
    boss = _logged_in_client(app, db, "boss", "admin")
    form = boss.get(f"/activities/{a.id}/edit").text
    assert 'name="raw_text"' not in form and "견적 보내기" not in form and "전사록" not in form
    r = boss.post(f"/activities/{a.id}", data={"title": "고친 제목", "summary_md": "고친 정리", "date": "2026-12-30", "kind": "meeting", "raw_text": "끼워 넣은 글"}, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    a = db.get(Activity, a.id)
    assert (a.title, a.raw_text, a.review_state) == ("고친 제목", "", "pending") and db.get(ActivityTranscript, a.id).text == text
    assert minutes.draft_of(a).follow_ups  # AI가 찾은 할 일은 본인이 확인할 때까지 남는다
    changes = " ".join(t.old_value + t.new_value for t in db.scalars(select(TextChange)))
    assert SECRET not in changes


def test_conflict_page_does_not_show_the_transcript(app, made, db):
    m, a = made
    boss = _logged_in_client(app, db, "boss", "admin")
    rev = boss.get(f"/activities/{a.id}/edit").text.split('name="_rev" value="')[1].split('"')[0]
    a.title = "그 사이 바뀜"
    db.commit()
    r = boss.post(f"/activities/{a.id}", data={"_rev": rev, "title": "내 제목", "summary_md": "x"})
    assert r.status_code == 409 and SECRET not in r.text


def test_delete_returns_the_memo_and_drops_the_original(app, made, user_client, db):
    m, a = made
    aid = a.id
    user_client.post(f"/activities/{aid}/delete")
    db.expire_all()
    assert m.activity_id is None and m.record_job_id is None and db.get(ActivityTranscript, aid) is None
    log = db.scalar(select(DeletionLog).where(DeletionLog.target_type == "activity"))
    assert SECRET not in json.dumps(log.snapshot, ensure_ascii=False, default=str)
    assert "남길 메모" in user_client.get("/memos").text and f'name="only" value="{m.id}"' in user_client.get("/memos").text


def test_old_records_from_memos_stay_as_they_are(app, user_client, db):
    """이 변경 전에 메모로 만든 기록: 원문이 `raw_text` 에 있고 지금처럼 팀이 본다."""
    kim = db.scalar(select(User).where(User.username == "kim"))
    a = Activity(kind="meeting", date=date(2026, 12, 1), title="옛 회의", raw_text=TALK, created_by_id=kim.id)
    db.add(a)
    db.commit()
    _memo(db, activity_id=a.id)
    boss = _logged_in_client(app, db, "boss", "admin")
    assert SECRET in boss.get(f"/activities/{a.id}").text and "옛 회의" in boss.get(f"/activities?q={SECRET}").text
    assert 'name="raw_text"' in boss.get(f"/activities/{a.id}/edit").text


# ---------- 확인 전 → 확인함 ----------

def _rev(client, a):
    return client.get(f"/activities/{a.id}/review").text.split('name="_rev" value="')[1].split('"')[0]


def test_nothing_spreads_before_confirm(app, made, user_client, db, settings):
    from app import reports

    m, a = made
    assert db.scalars(select(FollowUp)).all() == [] and db.scalars(select(CustomerNeed)).all() == []
    for path in ("/", "/follow-ups"):
        assert "견적 보내기" not in user_client.get(path).text
    data = reports.aggregate(db, "week", date(2026, 12, 28), date(2027, 1, 3), a.team_id)
    assert [x["title"] for x in data["activities"]] == ["전력비 절감 회의"] and data["activities"][0]["brief"] == ""  # 세되 글은 싣지 않는다
    assert "확인 전" in user_client.get("/activities").text and "확인 전" in user_client.get("/").text
    assert "확인 전" in user_client.get(f"/customers/{a.customers[0].id}").text
    part = user_client.get(f"/activities/{a.id}/review").text
    assert "견적 보내기" in part and "전기요금을 낮추고 싶다" in part and '<span class="memo-unsure">(받아쓰기 확인 필요)</span>' in part


def test_confirm_saves_only_what_is_ticked(app, made, user_client, db, settings):
    m, a = made
    r = user_client.post(f"/activities/{a.id}/review", data={"_rev": _rev(user_client, a), "fu": ["0"], "need": ["0"], "new_people": ["홍길동|과장", "끼워넣은사람|"], "back": "memos"},
                         follow_redirects=False)
    assert nloc(r) == "/memos?box=recorded&notice=review_done.1.1"
    db.expire_all()
    a = db.get(Activity, a.id)
    kim = db.scalar(select(User).where(User.username == "kim"))
    assert a.review_state == "done" and a.review_draft is None and a.reviewed_at is not None
    assert [(f.task, f.owner_user_id, f.due) for f in a.follow_ups] == [("견적 보내기", kim.id, date(2027, 1, 8))]
    assert [(n.content, n.customer_id) for n in a.needs] == [("전기요금을 낮추고 싶다", a.customers[0].id)] and [p.name for p in a.contacts] == ["홍길동"]
    assert KnowledgeMirror(settings.knowledge_dir).path_for(a).exists()
    assert "확인하기" not in user_client.get("/memos?box=recorded").text
    again = user_client.post(f"/activities/{a.id}/review", data={"fu": ["0", "1"]}, follow_redirects=False)  # 두 번째 누름
    assert "review_already" in nloc(again)
    db.expire_all()
    assert len(db.scalars(select(FollowUp)).all()) == 1


def test_confirm_at_once_from_two_windows_saves_once(app, made, db):
    from starlette.datastructures import FormData

    m, a = made
    aid, results, gate = a.id, [], threading.Barrier(2)

    def go():
        with app.state.session_factory() as s:
            act, user = s.get(Activity, aid), s.get(User, m.owner_id)
            assert act.review_draft
            gate.wait()
            results.append(minutes.confirm(s, user, act, FormData([("fu", "0"), ("fu", "1")])))

    ts = [threading.Thread(target=go) for _ in range(2)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(results, key=str) == [(2, 0), None]
    assert len(db.scalars(select(FollowUp)).all()) == 2


def test_new_customer_only_when_chosen(app, user_client, db, settings, fake_claude):
    db.add(Customer(name="다라테크"))
    db.commit()
    fake_claude.set(mode="ok", result=json.dumps({**DRAFT, "mentions": {"customers": ["새로운회사"]}}))
    ms = [_memo(db, sid=str(i)) for i in range(3)]
    for m in ms:
        _record(user_client, m)
    _work(app, settings)
    db.expire_all()
    old = db.scalar(select(Customer))
    assert "새 고객 이름" in user_client.get("/memos?box=recorded").text
    for m, choice in zip(ms, ("", "new", str(old.id))):
        a = db.get(Activity, m.activity_id)
        user_client.post(f"/activities/{a.id}/review", data={"_rev": _rev(user_client, a), "name_customers_0": choice})
    db.expire_all()
    assert [[c.name for c in db.get(Activity, m.activity_id).customers] for m in ms] == [[], ["새로운회사"], ["다라테크"]]
    assert len(db.scalars(select(Customer)).all()) == 2


def test_only_the_recorder_confirms(app, made, db):
    m, a = made
    boss = _logged_in_client(app, db, "boss", "admin")
    assert boss.post(f"/activities/{a.id}/review", data={"fu": ["0"]}, follow_redirects=False).status_code == 403
    db.expire_all()
    assert db.get(Activity, a.id).review_state == "pending" and db.scalars(select(FollowUp)).all() == []


def test_confirm_after_someone_changed_it_asks_to_read_again(app, made, user_client, db):
    m, a = made
    rev = _rev(user_client, a)
    a.summary_md = "그 사이 고친 글"
    db.commit()
    r = user_client.post(f"/activities/{a.id}/review", data={"_rev": rev, "fu": ["0"]}, follow_redirects=False)
    assert nloc(r) == f"/activities/{a.id}?notice=review_changed" and db.scalars(select(FollowUp)).all() == []


def test_recorder_editing_counts_as_confirmed(app, made, user_client, db):
    m, a = made
    form = user_client.get(f"/activities/{a.id}/edit").text
    assert "견적 보내기" in form and "현장 방문" in form and 'name="raw_text"' not in form and "전사록 원문은 나만 보게 따로 두었어요" in form
    user_client.post(f"/activities/{a.id}", data={"title": "고침", "summary_md": "정리", "date": "2026-12-30", "kind": "meeting", "fu_id": [""], "fu_task": ["견적 보내기"], "fu_owner": [""], "fu_due": [""]})
    db.expire_all()
    a = db.get(Activity, a.id)
    assert a.review_state == "done" and [f.task for f in a.follow_ups] == ["견적 보내기"] and db.get(ActivityTranscript, a.id) is not None


# ---------- 기록 안 함 ----------

def test_skip_survives_resend_and_can_be_undone(app, user_client, db):
    m = _memo(db)
    r = user_client.post("/memos/skip", data={"only": str(m.id), "q": "회의", "page": "1", "box": "todo"}, follow_redirects=False)
    assert nloc(r) == f"/memos?q=%ED%9A%8C%EC%9D%98&undo_id={m.id}&notice=memo_skipped.1"
    page = user_client.get(r.headers["location"]).text
    assert "'기록 안 함'으로 옮겼어요" in page.replace("&#39;", "'") and 'action="/memos/unskip"' in page and "data-flash-undo" in page
    thingz.save_items(db, db.get(User, m.owner_id), [{"id": "a", "title": m.title, "notes": "다시 보냄"}])
    db.expire_all()
    assert m.skipped_at is not None and m.removed is False and m.title not in user_client.get("/memos").text
    assert "되돌리기" in user_client.get("/memos?box=skipped").text
    user_client.post("/memos/unskip", data={"pick": [str(m.id)]})
    db.expire_all()
    assert m.skipped_at is None and f'value="{m.id}"' in user_client.get("/memos").text


def test_undoing_several_brings_back_only_mine_that_are_still_skipped(app, user_client, db):
    """여러 개를 옮겼다가 되돌리면 모두 옮기기 전(빈 값)으로 돌아온다. 아무것도 고르지 않았거나 남의 메모면 바꾸지 않고 말한다."""
    one, two = _memo(db), _memo(db, sid="b", title="[회의] 가상 메모 둘")
    user_client.post("/memos/skip", data={"pick": [str(one.id), str(two.id)]})
    db.expire_all()
    assert one.skipped_at is not None and two.skipped_at is not None
    for data in ({}, {"pick": ["999999"]}):
        r = user_client.post("/memos/unskip", data=data, follow_redirects=False)
        assert nloc(r).endswith("notice=memo_unskip_none")
    db.expire_all()
    assert one.skipped_at is not None and two.skipped_at is not None
    user_client.post("/memos/unskip", data={"pick": [str(one.id), str(two.id)]})
    db.expire_all()
    assert one.skipped_at is None and two.skipped_at is None


def test_skip_is_refused_while_processing_and_after_recording(app, user_client, db, settings, fake_claude):
    fake_claude.set(mode="ok", result=json.dumps(DRAFT))
    m = _memo(db)
    _record(user_client, m)
    assert 'formaction="/memos/skip" name="only"' not in user_client.get("/memos").text
    assert "memo_skip_none" in nloc(user_client.post("/memos/skip", data={"only": str(m.id)}, follow_redirects=False))
    _work(app, settings)
    assert "memo_skip_none" in nloc(user_client.post("/memos/skip", data={"only": str(m.id)}, follow_redirects=False))
    db.expire_all()
    assert m.skipped_at is None and m.activity_id is not None


def test_skipping_a_failed_memo_forgets_the_job_text(app, user_client, db, settings, fake_claude):
    fake_claude.set(mode="is_error", result="x")
    m = _memo(db)
    _record(user_client, m)
    _work(app, settings)
    user_client.post("/memos/skip", data={"only": str(m.id)})
    db.expire_all()
    assert m.skipped_at is not None and m.record_job_id is None and db.scalar(select(AIJob)).input == {"memo_id": m.id}


def test_nobody_touches_someone_elses_memo(app, user_client, db):
    make_user(db, "lee")
    m = _memo(db, owner="lee")
    boss = _logged_in_client(app, db, "boss", "admin")
    for client in (user_client, boss):
        for path in ("record", "skip", "unskip"):
            client.post(f"/memos/{path}", data={"only": str(m.id)})
        client.post("/memos/record", data={"keep": str(m.id)})
        assert SECRET not in client.get(f"/memos/busy?at={m.id}p").text and SECRET not in client.get("/memos?box=all").text
    db.expire_all()
    assert (m.activity_id, m.record_job_id, m.skipped_at) == (None, None, None) and db.scalars(select(Activity)).all() == []


# ---------- 화면 ----------

def test_busy_part_changes_only_finished_rows(app, user_client, db, settings, fake_claude):
    fake_claude.set(mode="ok", result=json.dumps(DRAFT))
    a, b = _memo(db, sid="a"), _memo(db, sid="b", title="그대로 둔 메모")
    _record(user_client, a)
    page = user_client.get("/memos").text
    assert f'hx-get="/memos/busy?at={a.id}p"' in page and "차례를 기다려요" in page and "정리 중 <b>1</b>" in page
    same = user_client.get(f"/memos/busy?at={a.id}p").text
    assert "memo-row" not in same and 'hx-trigger="load delay:2s"' in same
    _work(app, settings)
    done = user_client.get(f"/memos/busy?at={a.id}p").text
    assert "회의록 1건을 저장했어요" in done and "확인하기" in done and 'hx-swap-oob="true"' in done and "hx-get=\"/memos/busy" not in done and "그대로 둔 메모" not in done


def test_tabs_groups_and_badge(app, made, user_client, db):
    page = user_client.get("/memos").text
    assert "기록 안 함" in page and 'aria-label="확인 전 1건"' in page and "회의록 1건을 확인해요" in page
    page = user_client.get("/memos?box=recorded").text
    assert "확인 전 <b>1</b>" in page and f'hx-get="/activities/{made[1].id}/review"' in page
    assert "기록하지 않기로 한 메모가 없어요" in user_client.get("/memos?box=skipped").text


@pytest.mark.parametrize("title,shown", [("[회의] 2026-12-30 10:58", "회의 녹음 10:58"), ("[회의] 2026-12-30", "회의 녹음"), ("[회의] 2026-12-30 14:00 주간", "14:00 주간"),
                                         ("[회의] 주간 회의", "주간 회의"), ("견적 보내기", "견적 보내기"), ("", "(제목 없음)")])
def test_shown_title(title, shown):
    assert minutes.shown_title(Memo(title=title)) == shown


def test_customer_check_uses_aliases(user_client, db):
    db.add(Customer(name="가나시청", aliases="가나시"))
    db.commit()
    for name, known in (("가나시청", True), ("가나시", True), ("모르는곳", False), ("", True)):
        assert user_client.get("/memos/customer", params={"name": name}).json() == {"known": known}


def test_after_the_last_page_is_emptied_stay_on_the_new_last_page(user_client, db):
    ms = [_memo(db, sid=str(i), title=f"메모 {i}", notes="짧음") for i in range(51)]
    assert ms and "2 / 2" in user_client.get("/memos?page=2").text
    oldest = min(ms, key=lambda m: (m.received_at, m.id))
    r = user_client.post("/memos/skip", data={"only": str(oldest.id), "box": "todo", "page": "2"}, follow_redirects=False)
    assert "page=2" in r.headers["location"] and "메모 50" in user_client.get(r.headers["location"]).text


# ---------- 정리하는 AI 의 도구와 재료, 지운 뒤 되살리기 (2026-12-31 보안팀 확인) ----------

@pytest.mark.parametrize("path", ["memo", "draft"])
def test_structuring_runs_without_tools_and_still_gets_the_names(app, user_client, db, settings, fake_claude, path):
    """글만 읽는 정리라 파일 도구를 주지 않는다. 이름 맞추기에 쓰는 등록된 이름은 입력에 그대로 들어간다."""
    from app.models import Solution

    db.add_all([Customer(name="가나시청"), Solution(name="예시솔루션"), Partner(name="예시파트너")])
    db.commit()
    fake_claude.set(mode="ok", result=json.dumps(DRAFT))
    if path == "memo":
        _record(user_client, _memo(db))
    else:
        user_client.post("/activities/draft", data={"raw_text": TALK})
    assert _work(app, settings) == 1
    sent = fake_claude.calls()[0]
    assert sent["argv"][sent["argv"].index("--tools") + 1] == ""
    assert not {"Read", "Glob", "Grep"} & set(" ".join(sent["argv"]).replace(",", " ").split())
    assert all(f"- {n}" in sent["stdin"] for n in ("가나시청", "예시솔루션", "예시파트너"))


def test_other_teams_project_names_are_not_given_to_the_structuring(app, user_client, db, settings, fake_claude):
    _team_world(app, db)
    c = Customer(name="가나시청")
    db.add(c)
    db.flush()
    team = {n: db.scalar(select(User).where(User.username == n)) for n in ("kim", "park")}
    db.add_all([Project(name="우리팀사업", customer_id=c.id, created_by_id=team["kim"].id, team_id=team["kim"].team_id),
                Project(name="다른팀사업", customer_id=c.id, created_by_id=team["park"].id, team_id=team["park"].team_id)])
    db.commit()
    fake_claude.set(mode="ok", result=json.dumps(DRAFT))
    _record(user_client, _memo(db))
    _work(app, settings)
    text = fake_claude.calls()[0]["stdin"]
    assert "- 우리팀사업" in text and "다른팀사업" not in text


@pytest.mark.parametrize("notes", [TALK, "짧은 글"])
def test_deleting_the_record_brings_back_a_memo_removed_in_things(app, user_client, db, settings, fake_claude, notes):
    """기록한 뒤 띵즈에서 할 일을 지웠어도, 활동 기록을 (관리자가) 지우면 메모가 남길 메모로 돌아온다. 띵즈가 지움을 다시 보내도 그대로다."""
    fake_claude.set(mode="ok", result=json.dumps(DRAFT))
    m = _memo(db, notes=notes)
    _record(user_client, m)
    _work(app, settings)
    kim = db.scalar(select(User).where(User.username == "kim"))
    gone = [{"id": m.source_id, "removed": True}]
    thingz.save_items(db, kim, gone)
    db.expire_all()
    boss = _logged_in_client(app, db, "boss", "admin")
    assert boss.post(f"/activities/{m.activity_id}/delete", follow_redirects=False).status_code == 303
    db.expire_all()
    here = f'name="only" value="{m.id}"'
    assert m.activity_id is None and here in user_client.get("/memos").text and here not in boss.get("/memos").text
    thingz.save_items(db, kim, gone)
    db.expire_all()
    assert here in user_client.get("/memos").text and m.notes == notes
    user_client.post("/memos/skip", data={"only": str(m.id)})
    assert here not in user_client.get("/memos").text and here in user_client.get("/memos?box=skipped").text


def test_memo_removed_in_things_can_be_undone_after_skipping_a_failure(app, user_client, db, settings, fake_claude):
    """정리에 실패한 메모를 띵즈에서 지운 뒤 '기록 안 함'을 눌러도 '기록 안 함'에 남아 되돌릴 수 있다."""
    fake_claude.set(mode="error", stderr="Please run /login", exit_code=1)
    m = _memo(db)
    _record(user_client, m)
    _work(app, settings)
    thingz.save_items(db, db.scalar(select(User).where(User.username == "kim")), [{"id": m.source_id, "removed": True}])
    user_client.post("/memos/skip", data={"only": str(m.id)})
    here = f'name="only" value="{m.id}"'
    assert here in user_client.get("/memos?box=skipped").text
    user_client.post("/memos/unskip", data={"only": str(m.id)})
    assert here in user_client.get("/memos").text


# ---------- 디자인팀·보안팀 의견 (2026-12-31, 받은 메모 다듬기) ----------

@pytest.mark.parametrize("who", ["lee", "boss"])
def test_someone_else_cannot_add_rows_before_the_recorder_confirms(app, made, user_client, db, who):
    """확인은 기록한 본인만: 남이(관리자도) 고쳐 저장해도 "확인 전"이고, 폼에 끼워 보낸 후속 조치·니즈도 생기지 않는다."""
    _, a = made
    other = _team_world(app, db)[who]
    if who == "boss":  # 관리자도 같은 팀으로: 볼 수 있어도 확인은 못 한다
        db.scalar(select(User).where(User.username == "boss")).team_id = a.team_id
        db.commit()
    form = other.get(f"/activities/{a.id}/edit").text
    assert 'name="fu_task"' not in form and 'name="ds_content"' not in form and "기록한 사람이 회의록을 확인할 때" in form
    sent = {"title": "고친 제목", "summary_md": "고친 정리", "date": "2026-12-30", "kind": "meeting", "fu_id": "", "fu_task": "남이 넣은 일", "fu_owner": "", "fu_due": "",
            "ds_id": "", "ds_customer": "가나시청", "ds_content": "남이 넣은 니즈"}
    assert other.post(f"/activities/{a.id}", data=sent, follow_redirects=False).status_code == 303
    db.expire_all()
    a = db.get(Activity, a.id)
    assert (a.title, a.review_state) == ("고친 제목", "pending") and minutes.draft_of(a).follow_ups
    assert db.scalars(select(FollowUp)).all() == [] and db.scalars(select(CustomerNeed)).all() == []
    assert "남이 넣은 일" not in user_client.get("/").text and "아직 확인 전이에요" in other.get(f"/activities/{a.id}").text
    assert 'name="fu_task"' in user_client.get(f"/activities/{a.id}/edit").text  # 본인은 고치면서 확인한다
    user_client.post(f"/activities/{a.id}", data=sent)
    db.expire_all()
    assert db.get(Activity, a.id).review_state == "done" and [f.task for f in db.scalars(select(FollowUp))] == ["남이 넣은 일"]
    assert 'name="fu_task"' in other.get(f"/activities/{a.id}/edit").text  # 확인한 뒤에는 지금처럼 함께 고친다


@pytest.mark.parametrize("choice, saved", [("", None), ("new", "라마공단"), ("old", "다라구청")])
def test_need_is_saved_only_with_a_customer(app, user_client, db, settings, fake_claude, choice, saved):
    """이을 고객이 없으면('잇지 않음') 니즈 체크가 막히고, 서버로 끼워 보내도 저장하지 않는다. 새로 등록하거나 있는 고객을 고르면 그 고객으로 저장한다."""
    c = Customer(name="다라구청")
    db.add(c)
    db.commit()
    fake_claude.set(mode="ok", result=json.dumps({**DRAFT, "demand_signals": [{"customer": "라마공단", "content": "전기요금을 낮추고 싶다", "field": ""}], "mentions": {}}))
    m = _memo(db)
    _record(user_client, m)
    _work(app, settings)
    db.expire_all()
    a = db.get(Activity, m.activity_id)
    part = user_client.get(f"/activities/{a.id}/review").text
    assert 'name="need" value="0" checked disabled data-need-of="name_customers_0"' in part and "고객을 이으면 저장돼요" in part
    assert 'name="name_customers_0" data-need-customer' in part  # 니즈에만 나온 이름도 고를 수 있다
    user_client.post(f"/activities/{a.id}/review", data={"_rev": _rev(user_client, a), "need": ["0"], "name_customers_0": str(c.id) if choice == "old" else choice})
    db.expire_all()
    needs = db.scalars(select(CustomerNeed)).all()
    assert [(n.customer_name, db.get(Customer, n.customer_id).name) for n in needs] == ([(saved, saved)] if saved else [])
    assert db.get(Activity, a.id).review_state == "done"


def test_need_with_the_only_linked_customer_is_open(made, user_client, db):
    part = user_client.get(f"/activities/{made[1].id}/review").text
    assert 'name="need" value="0" checked>' in part and "고객을 이으면 저장돼요" not in part


def test_todo_owner_is_shown_and_saved_by_name(made, user_client, db):
    _, a = made
    db.scalar(select(User).where(User.username == "kim")).name = "김예시"
    db.commit()
    assert "<small>김예시 · 2027-01-08</small>" in user_client.get(f"/activities/{a.id}/review").text
    user_client.post(f"/activities/{a.id}/review", data={"_rev": _rev(user_client, a), "fu": ["0"]})
    db.expire_all()
    f = db.scalar(select(FollowUp))
    assert f.owner == "김예시" and db.get(User, f.owner_user_id).username == "kim"


def test_kept_title_is_cleaned_on_screen_only(app, user_client, db):
    m = _memo(db, title="[회의] 2026-12-28 내부 의논")
    user_client.post("/memos/record", data={"keep": str(m.id)})
    db.expire_all()
    a = db.get(Activity, m.activity_id)
    assert a.title == "[회의] 2026-12-28 내부 의논"
    for path in ("/memos?box=recorded", "/activities", f"/activities/{a.id}"):
        page = user_client.get(path).text.split("raw-text")[0]  # 상세의 원문은 글자 그대로다
        assert "내부 의논" in page and "[회의]" not in page, path
    assert "원문만 · <span data-memo-who>고객 없음" in user_client.get("/memos?box=recorded").text  # 휴대폰 둘째 줄


@pytest.mark.ai_gate
def test_ai_off_bar_counts_only_what_can_be_recorded(app, user_client, db):
    _memo(db)
    bar = lambda: user_client.get("/memos").text.split('id="memo-bulk"')[1]
    assert 'data-need-checked="pick"><span><span data-count-checked="pick">0</span>건 기록</span>' in bar()
    app.state.settings.ai_worker_enabled = False
    assert 'data-need-checked="pick" data-count-only="short"><span><span data-count-checked="pick" data-count-only="short">0</span>건 기록</span>' in bar()


def test_the_memo_note_matches_who_can_read_it(app, user_client, db, settings, fake_claude):
    short, long = _memo(db, "s", title="짧은 것", notes="내일 오전에 다시 통화"), _memo(db, "l", notes="가나다 이야기를 길게 나눴어요. " * 20)
    page = user_client.get("/memos").text
    assert "긴 메모의 원문은 나만 봐요. 짧은 메모는 내용 그대로 팀이 봐요." in page
    button = {m.id: re.search(rf'<button type="submit" class="memo-go"[^>]*name="only" value="{m.id}"[^>]*>', page)[0] for m in (short, long)}
    assert 'data-summary-one="short"' in button[short.id] and "data-summary-skip" not in button[short.id]  # 한 건도 여러 건과 같은 물음
    assert "data-summary-skip" in button[long.id] and "data-summary-one" not in button[long.id]
    assert "짧은 메모라 내용 그대로 저장해요. 내용도 팀이 함께 봐요" in page
    _record(user_client, short)
    user_client.post("/memos/record", data={"keep": str(long.id)})
    db.expire_all()
    lee = _team_world(app, db)["lee"]
    assert "내일 오전에 다시 통화" in lee.get(f"/activities/{short.activity_id}").text
    assert "길게 나눴어요" not in lee.get(f"/activities/{long.activity_id}").text and "길게 나눴어요" in user_client.get(f"/activities/{long.activity_id}").text


# ---------- 안내와 저장 맞춤: 본 대로만 저장한다 ----------

LONGER = "가나다 이야기를 길게 나눴어요. " * 20


def _shown(page, m) -> str:
    return re.search(rf'<input type="hidden" name="saw_{m.id}" value="(\w+)" form="memo-bulk">', page)[1]


def test_rows_send_how_they_were_shown(user_client, db):
    long, short = _memo(db, "l", notes=LONGER), _memo(db, "s", notes="다시 통화")
    page = user_client.get("/memos").text
    assert (_shown(page, long), _shown(page, short)) == ("long", "short")


@pytest.mark.parametrize("how", ["only", "pick"])
def test_a_memo_that_became_short_is_shown_again_not_saved(user_client, db, how):
    m = _memo(db, notes=LONGER)
    saw = _shown(user_client.get("/memos").text, m)
    m.notes = "짧게 고친 글"
    db.commit()
    r = user_client.post("/memos/record", data={how: str(m.id), f"saw_{m.id}": saw}, follow_redirects=False)
    assert nloc(r) == "/memos?notice=memo_now_short"
    db.expire_all()
    assert m.activity_id is None and m.record_job_id is None and db.scalar(select(Activity)) is None and db.scalar(select(AIJob)) is None
    page = user_client.get(r.headers["location"]).text
    assert "그사이 메모가 짧아졌어요. 짧은 메모는 내용 그대로 팀이 봐요. 다시 보고 눌러 주세요." in page
    _record(user_client, m, **{f"saw_{m.id}": _shown(page, m)})  # 다시 보고 누르면 저장한다
    db.expire_all()
    assert db.get(Activity, m.activity_id).raw_text == thingz.memo_text(m)


@pytest.mark.parametrize("saw", [None, "", "x", "SHORT"])
def test_an_old_screen_without_the_value_does_not_share_a_short_memo(user_client, db, saw):
    m = _memo(db, notes="다시 통화")
    r = user_client.post("/memos/record", data={"only": str(m.id), **({} if saw is None else {f"saw_{m.id}": saw})}, follow_redirects=False)
    db.expire_all()
    assert "notice=memo_" in nloc(r) and m.activity_id is None and db.scalar(select(Activity)) is None
    assert "다시 보고 눌러 주세요." in user_client.get(r.headers["location"]).text


def test_an_old_screen_still_keeps_long_memos_and_private_ones(app, user_client, db, settings, fake_claude):
    long, short = _memo(db, "l", notes=LONGER), _memo(db, "s", notes="다시 통화")
    assert nloc(user_client.post("/memos/record", data={"only": str(long.id)}, follow_redirects=False)) == "/memos?notice=memo_batch.0.1.0.0"
    user_client.post("/memos/record", data={"keep": str(short.id)})
    db.expire_all()
    a = db.get(Activity, short.activity_id)
    assert long.record_job_id is not None and a.raw_text == "" and a.review_state == "kept" and db.get(ActivityTranscript, a.id).text == thingz.memo_text(short)


def test_the_rest_of_a_batch_is_saved_and_the_changed_one_is_told(user_client, db):
    long, changed, short = _memo(db, "l", notes=LONGER), _memo(db, "c", notes=LONGER), _memo(db, "s", notes="다시 통화")
    page = user_client.get("/memos").text
    changed.notes = "짧게 고친 글"
    db.commit()
    r = user_client.post("/memos/record", data={"pick": [str(m.id) for m in (long, changed, short)], **{f"saw_{m.id}": _shown(page, m) for m in (long, changed, short)}}, follow_redirects=False)
    assert nloc(r) == "/memos?notice=memo_batch.1.1.0.0.1"
    db.expire_all()
    assert changed.activity_id is None and short.activity_id and long.record_job_id
    assert "짧은 메모 1건은 아직 저장하지 않았어요." in user_client.get(r.headers["location"]).text
