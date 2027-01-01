"""제안 작업의 진행 표시(단계·장 번호·비율), 단계별 시간, 앞서 고른 지침 다시 쓰기, 옛 기준 구성안 안내 (사용자 요청 2026-12-31)."""
import json
from datetime import datetime, timedelta

import pytest

from app import job_progress, ontology
from app.ai import proposal_tasks, skills
from app.ai.queue import process_next
from app.job_progress import SlideCounter, StepProgress, past_text, percent, step_text, times_text
from app.models import AIJob, Customer, ProposalMessage
from app.proposals import OUTLINE_STANDARD, outline_is_old, save_outline
from tests.conftest import outlined_proposal, refining_proposal, sample_outline

REVIEW_MARK, SKILL_MARK = "제안서를 많이 다뤄 본 검토자", "# 작성 지침 고르기"
NOW = datetime(2026, 12, 31, 15, 0, 0)


# ---------------------------------------------------------------- 장 세기

def test_slide_counter_counts_started_slides_only():
    text = json.dumps({"title": "가 \"slides\" 나", "sections": [{"name": "과제"}], "slides": [
        {"kind": "cover", "title": "중괄호 { 와 \\\" 따옴표 ] }"}, {"kind": "steps", "steps": [{"name": "a", "tasks": ["x"]}, {"name": "b"}]}, {"kind": "closing"}],
        "changes": [{"x": 1}]}, ensure_ascii=False)
    c, seen = SlideCounter(), []
    for i in range(1, len(text) + 1):  # 한 글자씩 흘러와도 같다
        n = c.feed(text[:i])
        if not seen or seen[-1] != n:
            seen.append(n)
    assert seen == [0, 1, 2, 3]
    assert SlideCounter().feed("자료를 읽고 있습니다. {\"title\": ") == 0


# ---------------------------------------------------------------- 단계 글과 비율

def _data(at="draft", **kw):
    return {"plan": ["skills", "draft", "review"], "at": at, "since": (NOW - timedelta(seconds=60)).isoformat(), "slide": 0, "total": 0, "again": False, "seconds": {}, **kw}


def test_step_text():
    assert step_text(_data("skills")) == "3단계 중 1단계 · 작성 지침 고르는 중"
    assert step_text(_data()) == "3단계 중 2단계 · 초안 쓰는 중"
    assert step_text(_data(slide=7)) == "3단계 중 2단계 · 초안 7장째 쓰는 중"  # 전체 장 수는 아직 모르니 적지 않는다
    assert step_text(_data(slide=7, again=True)) == "3단계 중 2단계 · 초안 다시 쓰는 중"
    assert step_text(_data("review", slide=4, total=11)) == "3단계 중 3단계 · 검토본 11장 중 4장째 쓰는 중"
    assert step_text(_data("review", slide=12, total=11)) == "3단계 중 3단계 · 검토본 12장째 쓰는 중"
    assert step_text(_data(plan=["draft"])) == "초안 쓰는 중"
    assert step_text(None) == "" and step_text({"at": "모름", "plan": ["모름"]}) == ""


def _job(seconds, steps=None, **kw):
    return AIJob(kind="proposal_outline", status="done", result="ok", started_at=NOW - timedelta(seconds=seconds), finished_at=NOW,
                 progress={"seconds": steps} if steps else None, **kw)


def test_past_text_uses_real_times():
    assert past_text([]) == ""
    assert past_text([_job(259)]) == "지난번에는 4분 19초 걸렸어요"
    assert past_text([_job(130), _job(360)]) == "최근 2번은 2분 10초~6분 걸렸어요"
    assert past_text([_job(60), _job(60)]) == "최근 2번은 1분 걸렸어요"


def test_percent_needs_history_and_stays_below_95():
    job = AIJob(kind="proposal_outline", status="running", started_at=NOW - timedelta(seconds=60), progress=_data())
    assert percent(job, [], NOW) is None
    assert percent(job, [_job(100), _job(240)], NOW) == 25  # 단계 기록이 없으면 최근 중 가장 긴 시간으로
    assert percent(job, [_job(10)], NOW) == 95


def test_percent_by_steps_never_goes_back_and_waits_for_the_real_step():
    past = [_job(200, {"skills": 20, "draft": 100, "review": 80})]
    seen, start = [], NOW - timedelta(seconds=400)
    timeline = [("skills", 0, 50), ("draft", 50, 300), ("review", 300, 400)]  # 초안이 지난번보다 세 배 걸린다
    for step, begin, end in timeline:
        for t in range(begin, end + 1, 10):
            now = start + timedelta(seconds=t)
            job = AIJob(kind="proposal_outline", status="running", started_at=start, progress=_data(step, since=(start + timedelta(seconds=begin)).isoformat(), again=t > 200))
            seen.append((step, percent(job, past, now)))
    values = [v for _, v in seen]
    assert values == sorted(values) and values[-1] == 95
    assert max(v for s, v in seen if s == "draft") == 60  # 실제로 검토를 시작하기 전에는 초안 구간을 넘지 않는다


def test_percent_falls_back_when_a_planned_step_has_no_history():
    job = AIJob(kind="proposal_outline", status="running", started_at=NOW - timedelta(seconds=60), progress=_data())
    assert percent(job, [_job(120, {"draft": 60, "review": 60})], NOW) == 50


# ---------------------------------------------------------------- 처리기가 적는 것

def _start(client, p, instruction=""):
    assert client.post(f"/proposals/{p.id}/outline", data={"instruction": instruction}, follow_redirects=False).status_code == 303


def _finish(app, settings, db, p):
    process_next(app.state.session_factory, app.state.runner, settings)
    db.expire_all()
    return db.query(AIJob).filter_by(kind="proposal_outline").order_by(AIJob.id.desc()).first()


@pytest.fixture
def saved(monkeypatch):
    """저장된 진행 기록을 차례로 모은다."""
    log = []
    real = StepProgress._save
    monkeypatch.setattr(StepProgress, "_save", lambda self: (log.append(json.loads(json.dumps(self.data))), real(self))[1])
    return log


def _answers(fake_claude, skill="vision-first", **kw):
    draft = json.dumps(sample_outline(8), ensure_ascii=False)
    fake_claude.set(mode="ok", result=draft, by_prompt=[[REVIEW_MARK, draft], [SKILL_MARK, json.dumps({"skills": [{"id": skill, "reason": "맞아요"}]})]], **kw)


def test_outline_records_real_steps(app, user_client, db, settings, fake_claude, saved):
    settings.proposal_skills = settings.proposal_review = True
    p = refining_proposal(db, settings)
    _answers(fake_claude, skill=skills.load_skills()[0][0].id)
    _start(user_client, p)
    job = _finish(app, settings, db, p)
    assert job.status == "done" and job.result == "ok"
    steps = [s["at"] for i, s in enumerate(saved) if i == 0 or saved[i - 1]["at"] != s["at"]]
    assert steps == ["skills", "draft", "review"] and all(s["plan"] == steps for s in saved)
    assert next(s for s in saved if s["at"] == "review")["total"] == 8  # 검토는 초안의 장 수를 안다
    assert set(job.progress["seconds"]) == {"skills", "draft", "review"}
    text = json.dumps(job.progress, ensure_ascii=False)
    assert "한빛병원" not in text and "전력비" not in text  # 시간 기록에 고객 이름과 제안 내용을 넣지 않는다
    assert p.outline["made"]["standard"] == OUTLINE_STANDARD


def test_outline_streams_slide_numbers(app, user_client, db, settings, fake_claude, saved):
    settings.proposal_skills = settings.proposal_review = False
    p = refining_proposal(db, settings)
    text = json.dumps(sample_outline(8), ensure_ascii=False)
    fake_claude.set(mode="stream", chunks=[text[i:i + 40] for i in range(0, len(text), 40)])
    _start(user_client, p)
    job = _finish(app, settings, db, p)
    assert job.status == "done" and "stream-json" in fake_claude.calls()[0]["argv"]
    shown = [s["slide"] for s in saved]
    assert shown == sorted(shown) and shown[-1] == 8 and len(set(shown)) > 4
    assert len(p.outline["slides"]) == 8


def test_retry_is_shown_as_rewriting(app, user_client, db, settings, fake_claude, saved):
    settings.proposal_skills = settings.proposal_review = False
    p = refining_proposal(db, settings)
    fake_claude.set(mode="ok", result=["JSON 아님", json.dumps(sample_outline(8), ensure_ascii=False)])
    _start(user_client, p)
    assert _finish(app, settings, db, p).status == "done" and len(fake_claude.calls()) == 2
    assert [s["again"] for s in saved] == [False, True, True] and saved[-1]["slide"] == 0


def test_failed_job_keeps_step_times(app, user_client, db, settings, fake_claude):
    settings.proposal_skills = settings.proposal_review = False
    p = refining_proposal(db, settings)
    fake_claude.set(mode="ok", result="JSON 아님")
    _start(user_client, p)
    job = _finish(app, settings, db, p)
    assert job.status == "failed" and "draft" in job.progress["seconds"]


# ---------------------------------------------------------------- 화면

@pytest.fixture
def still_clock(monkeypatch):
    """화면을 그리는 동안 시계를 멈춘다: 느린 기기에서 1초가 지나도 비율이 그대로다."""
    at = datetime.now()

    class Still(datetime):
        @classmethod
        def now(cls, tz=None):
            return at

    monkeypatch.setattr(job_progress, "datetime", Still)


def _running(db, p, progress, seconds=60, **past):
    now = job_progress.datetime.now()
    for took in past.get("past", []):
        db.add(AIJob(kind="proposal_outline", status="done", result="ok", started_at=now - timedelta(seconds=9000 + took), finished_at=now - timedelta(seconds=9000)))
    job = AIJob(kind="proposal_outline", status="running", input={"proposal_id": p.id}, started_at=now - timedelta(seconds=seconds), progress=progress)
    db.add(job)
    db.flush()
    p.active_job_id = job.id
    db.commit()
    return job


def test_box_shows_step_percent_and_past(user_client, db, settings, worker_on, still_clock):
    p = refining_proposal(db, settings)
    _running(db, p, _data(slide=7), past=[120, 240])
    box = user_client.get(f"/proposals/{p.id}/progress?section=outline").text
    assert "3단계 중 2단계 · 초안 7장째 쓰는 중" in box and "약 25%" in box and 'aria-valuenow="25"' in box
    assert "최근 2번은 2분~4분 걸렸어요" in box and "보통" not in box
    top = user_client.get(f"/proposals/{p.id}/status").text
    assert "3단계 중 2단계 · 초안 7장째 쓰는 중 · 약 25%" in top


def test_box_without_history_shows_no_numbers(user_client, db, settings, worker_on):
    p = refining_proposal(db, settings)
    _running(db, p, _data())
    box = user_client.get(f"/proposals/{p.id}/progress?section=outline").text
    assert "3단계 중 2단계 · 초안 쓰는 중" in box and "%" not in box and "progressbar" not in box and "걸렸어요" not in box


def test_directions_and_slide_boxes_use_their_own_history(user_client, db, settings, worker_on, still_clock):
    p = outlined_proposal(db, settings)
    job = _running(db, p, None, past=[120])
    now = datetime.now()
    for kind, took in (("proposal_directions", 100), ("proposal_slide", 240)):
        db.add(AIJob(kind=kind, status="done", result="ok", started_at=now - timedelta(seconds=5000 + took), finished_at=now - timedelta(seconds=5000)))
    for kind, section, want in (("proposal_directions", "directions", "약 60%"), ("proposal_slide", "outline", "약 25%")):
        job.kind = kind
        db.commit()
        box = user_client.get(f"/proposals/{p.id}/progress?section={section}").text
        assert want in box and "단계 중" not in box and "지난번에는" in box


def test_later_jobs_do_not_move_the_base(db, settings, still_clock):
    p = refining_proposal(db, settings)
    job = _running(db, p, _data(), past=[240])
    before = job_progress.view(db, job)
    db.add(AIJob(kind="proposal_outline", status="done", result="ok", started_at=datetime.now(), finished_at=datetime.now()))
    db.add(AIJob(kind="proposal_outline", status="done", result="superseded", started_at=job.started_at - timedelta(seconds=5), finished_at=job.started_at))
    db.commit()
    assert job_progress.view(db, job) == before  # 진행 중에 다른 작업이 끝나도, 버려진 작업이 있어도 기준은 그대로


def test_admin_jobs_shows_step_times(admin_client, db):
    now = datetime.now()
    db.add(AIJob(kind="proposal_outline", status="done", result="ok", started_at=now - timedelta(seconds=300), finished_at=now,
                 progress=_data("review", seconds={"skills": 12.4, "draft": 160, "review": 110})))
    db.add(AIJob(kind="proposal_outline", status="done", result="ok", started_at=now, finished_at=now, progress={"seconds": {"draft": 60}, "skipped": {"skills": "앞서 고른 것"}}))
    db.commit()
    html = admin_client.get("/admin/jobs").text
    assert "지침 12초 · 초안 2분 40초 · 검토 1분 50초" in html and "지침 앞서 고른 것 · 초안 1분" in html
    assert times_text(AIJob(kind="ai_ping")) == ""


# ---------------------------------------------------------------- 앞서 고른 지침 다시 쓰기

def _skill_calls(fake_claude):
    return sum(SKILL_MARK in c["stdin"] for c in fake_claude.calls())


@pytest.fixture
def skill_world(app, user_client, db, settings, fake_claude, tmp_path, monkeypatch):
    """지침 파일 하나가 있는 폴더로 구성안을 한 번 만든 상태."""
    folder = tmp_path / "skills"
    folder.mkdir()
    (folder / "sample-one.md").write_text("---\nname: 시험 지침\nkind: content\nwhen: 늘\n---\n본문입니다.", encoding="utf-8")
    monkeypatch.setattr(skills, "SKILL_DIR", folder)
    settings.proposal_skills, settings.proposal_review = True, False
    p = refining_proposal(db, settings)
    _answers(fake_claude, skill="sample-one")

    def again(instruction=""):
        _start(user_client, p, instruction)
        job = _finish(app, settings, db, p)
        assert job.status == "done", job.error
        return job

    again()
    assert _skill_calls(fake_claude) == 1 and p.outline["skills"]["items"][0]["id"] == "sample-one"
    return p, again, folder


def test_same_request_reuses_skills(skill_world, fake_claude):
    p, again, _ = skill_world
    record = p.outline["skills"]
    job = again()
    assert _skill_calls(fake_claude) == 1 and p.outline["skills"] == record  # 다시 고르지 않았다
    assert job.progress["plan"] == ["draft"] and "앞서 고른 것" in times_text(job)
    assert "본문입니다." in fake_claude.calls()[-1]["stdin"]  # 지침 본문은 그대로 넘어간다


@pytest.mark.parametrize("what", ["instruction", "conversation", "memo", "direction", "customer", "skill_body", "skill_added"])
def test_any_changed_input_selects_again(skill_world, db, fake_claude, what):
    p, again, folder = skill_world
    if what == "conversation":
        db.add(ProposalMessage(proposal_id=p.id, role="user", content="실증부터 해 주세요"))
    elif what == "memo":
        p.request_memo = "대표 보고용"
    elif what == "direction":
        p.directions = [{**p.directions[0], "summary": "달라진 요약"}, *p.directions[1:]]
    elif what == "customer":
        other = Customer(name="새빛병원")
        db.add(other)
        db.flush()
        p.customer_id = other.id
    elif what == "skill_body":
        (folder / "sample-one.md").write_text("---\nname: 시험 지침\nkind: content\nwhen: 늘\n---\n고친 본문입니다.", encoding="utf-8")
    elif what == "skill_added":
        (folder / "sample-two.md").write_text("---\nname: 둘째\nkind: content\nwhen: 늘\n---\n본문", encoding="utf-8")
    db.commit()
    again("가격을 앞으로" if what == "instruction" else "")
    assert _skill_calls(fake_claude) == 2


def test_conversation_time_alone_does_not_matter(skill_world, db, fake_claude):
    p, again, _ = skill_world
    db.add(ProposalMessage(proposal_id=p.id, role="user", content="같은 말", created_at=datetime(2026, 1, 1)))
    db.commit()
    again()
    p.messages[-1].created_at = datetime(2026, 2, 1)
    db.commit()
    again()
    assert _skill_calls(fake_claude) == 2  # 넘기는 글로만 비교한다


def test_failed_selection_is_not_reused(app, user_client, db, settings, fake_claude):
    settings.proposal_skills, settings.proposal_review = True, False
    p = refining_proposal(db, settings)
    draft = json.dumps(sample_outline(8), ensure_ascii=False)
    fake_claude.set(mode="ok", result=draft, by_prompt=[[SKILL_MARK, "JSON 아님"]])
    _start(user_client, p)
    _finish(app, settings, db, p)
    assert p.outline["skills"]["status"] == "failed"
    calls = _skill_calls(fake_claude)
    _start(user_client, p)
    _finish(app, settings, db, p)
    assert _skill_calls(fake_claude) == calls * 2


# ---------------------------------------------------------------- 검토에 넘기는 초안: 값이 없는 칸 빼기

def test_draft_text_drops_empty_fields_only(db, settings):
    p = outlined_proposal(db, settings)
    slides = [dict(s) for s in p.outline["slides"]]
    slides[1]["remains"] = ["", "남는 문제"]
    slides[1]["series"] = [{"name": "", "values": [0, None, 3]}]
    text = proposal_tasks.draft_text({"title": "제목", "sections": [], "slides": slides})
    data = json.loads(text)
    assert data["slides"][1]["remains"] == ["", "남는 문제"] and data["slides"][1]["series"] == [{"values": [0, None, 3]}]  # 자리를 맞추는 빈 글과 0 은 남는다
    full = proposal_tasks.Outline.model_validate({"title": "제목", "slides": slides}).model_dump()
    assert proposal_tasks.Outline.model_validate(data).model_dump() == full  # 다시 읽으면 똑같다
    assert '""' not in json.dumps(data["slides"][2], ensure_ascii=False) and "[]" not in json.dumps(data["slides"][2])
    assert len(text) < len(json.dumps({"slides": slides}, ensure_ascii=False, indent=1)) * 0.6


# ---------------------------------------------------------------- 옛 기준 구성안

def _aged(outline):
    """기준 2 전에 만든 구성안: 새 칸과 표시가 없다."""
    return {**{k: v for k, v in outline.items() if k != "made"}, "sections": [{"name": "과제", "summary": ""}],
            "slides": [{k: v for k, v in s.items() if k not in ("remains", "decide", "how")} for s in outline["slides"]]}


def test_old_outline_shows_notice_and_asks_before_remaking(user_client, db, settings, worker_on):
    p = outlined_proposal(db, settings)
    page = f"/proposals/{p.id}"
    assert outline_is_old(p.outline)  # 새 칸만 있고 표시가 없으면 기준 2: 근거를 함께 보이는 모양(기준 3) 전이다
    p.outline = {**p.outline, "made": {"standard": OUTLINE_STANDARD}}
    db.commit()
    assert not outline_is_old(p.outline) and "deck-outline-old" not in user_client.get(page).text 
    p.outline = _aged(p.outline)
    db.commit()
    for url in (page, page + "/outline"):  # 확인할 곳이 남았으면 띠가 다시 만들기를 먼저 권하고, 안내에는 같은 버튼을 또 두지 않는다
        html = user_client.get(url).text
        strip = html[html.index('class="nextstep'):]
        strip = strip[:strip.index("</section>")]
        assert "구성안을 다시 만들어요<" in strip and f'action="{page}/outline"' in strip and "data-confirm=" in strip and "확인 표시는 없어져요" in strip and "deck-outline-old" not in html
    p.outline = {**p.outline, "slides": [{**x, "needs_check": []} for x in p.outline["slides"]]}
    db.commit()
    for url in (page, page + "/outline"):
        html = user_client.get(url).text
        box = html[html.index("deck-outline-old"):]
        box = box[:box.index("</form>")]
        assert "구성안을 먼저 다시 만들어야 새 품질이 들어가요" in box and f'action="{page}/outline"' in box
        assert "data-confirm=" in box and "직접 고친 내용과 확인 표시는 없어져요" in box and "구성안 다시 만들기" in box


def test_editing_does_not_turn_old_outline_new(db, settings):
    p = outlined_proposal(db, settings)
    fresh = p.outline["slides"]
    p.outline = _aged(p.outline)
    db.commit()
    save_outline(db, p, fresh)  # 고쳐 저장하면 모든 장에 새 칸이 생긴다
    assert outline_is_old(p.outline)
    assert not outline_is_old(None) and not outline_is_old({"slides": []})


def test_remade_outline_clears_notice(app, user_client, db, settings, fake_claude, worker_on):
    settings.proposal_skills = settings.proposal_review = False
    p = outlined_proposal(db, settings)
    p.outline = _aged(p.outline)
    db.commit()
    fake_claude.set(mode="ok", result=json.dumps(sample_outline(8), ensure_ascii=False))
    _start(user_client, p)
    _finish(app, settings, db, p)
    assert not outline_is_old(p.outline) and "deck-outline-old" not in user_client.get(f"/proposals/{p.id}").text


def test_steps_have_every_text():
    for names in ontology.OUTLINE_STEPS.values():
        assert set(names) == {"name", "doing", "again", "slide", "slide_of"}
