"""본부 영업기회 AI ③ 가져오기 뒤 자동 브리핑 (`dept_opp_briefing`)."""
import json
import re
from datetime import datetime

import pytest
from sqlalchemy import select

from app import dept_opps
from app.ai.queue import process_next
from app.models import AIJob, DeptOppSolution, DeptOpportunity, DeptOpportunityImport, Solution
from tests.conftest import nloc
from tests.test_dept_opps_import import make_xlsx, row
from tests.test_dept_opps_pages import _upload

T0 = datetime(2026, 12, 1, 9, 0)


def _run(app, settings):
    return process_next(app.state.session_factory, app.state.runner, settings)


def _opp(db, code, name="건", **kw):
    kw.setdefault("amount", 1_000_000_000)
    kw.setdefault("status_bucket", "open")
    d = DeptOpportunity(code=code, name=name, first_seen_at=T0, last_seen_at=T0, client="○○공사", dept="B2B", category="B2B(본사)", **kw)
    db.add(d)
    db.flush()
    return d


def _sol(db, name, stage="boxed", summary=""):
    s = Solution(name=name, stage=stage, summary=summary)
    db.add(s)
    db.flush()
    return s


def _imp(db, changes):
    imp = DeptOpportunityImport(filename="a.xlsx", changes=changes, created_at=T0)
    db.add(imp)
    db.flush()
    return imp


def _answer(**kw):
    return json.dumps(kw, ensure_ascii=False)


def test_import_enqueues_briefing(app, admin_client, db, tmp_path):
    _sol(db, "AI 영상분석")
    db.commit()
    r = _upload(admin_client, make_xlsx(tmp_path / "a.xlsx", [row("A", amount=5), row("B", amount=7)]))
    assert nloc(r).startswith("/dept-opportunities?notice=dept_import.done&") or "notice=dept_import.done" in nloc(r)
    assert "done_noai" not in nloc(r)
    jobs = list(db.scalars(select(AIJob).where(AIJob.kind == "dept_opp_briefing")))
    imp = db.scalar(select(DeptOpportunityImport))
    assert len(jobs) == 1 and jobs[0].input["import_id"] == imp.id
    db.refresh(imp)
    assert imp.briefing_job_id == jobs[0].id


def test_import_without_solutions_or_material_no_job(app, admin_client, db, tmp_path):
    r = _upload(admin_client, make_xlsx(tmp_path / "a.xlsx", [row("A")]))  # 솔루션이 하나도 없다
    assert "dept_import.done_noai" in nloc(r)
    assert db.query(AIJob).count() == 0


@pytest.mark.ai_gate
def test_import_ai_off_no_job(app, admin_client, db, tmp_path, settings):
    assert not settings.ai_worker_enabled
    _sol(db, "AI 영상분석")
    db.commit()
    r = _upload(admin_client, make_xlsx(tmp_path / "a.xlsx", [row("A")]))
    assert r.status_code == 303 and "dept_import.done_noai" in nloc(r)
    assert db.query(AIJob).count() == 0 and db.query(DeptOpportunityImport).count() == 1
    page = admin_client.get("/dept-opportunities").text
    assert "AI" in page and 'action="/dept-opportunities/imports/' in page  # 만들기 버튼 (꺼짐 안내와 함께)


def test_briefing_material_changes_only(db):
    a = _opp(db, "A", "바뀐 건", amount=2_000_000_000)
    b = _opp(db, "B", "새 건", amount=500_000_000)
    c = _opp(db, "C", "그대로", amount=9_000_000_000)
    e = _opp(db, "E", "수주된 건", status_bucket="won")
    sol = _sol(db, "솔루션")
    a.candidates.append(DeptOppSolution(solution_id=sol.id, reason="r"))
    imp = _imp(db, [
        {"id": a.id, "fields": {"amount": [1_000_000_000, 2_000_000_000], "expected_date": ["2026-12-01", "2027-03-01"]}},
        {"id": b.id, "new": True}, {"id": e.id, "new": True}, {"id": 99999, "new": True},
    ])
    db.commit()
    rows = dept_opps.briefing_material(db, imp)
    assert [(d.id, ch) for d, ch in rows] == [(a.id, {"amount": [1_000_000_000, 2_000_000_000], "expected_date": ["2026-12-01", "2027-03-01"]}), (b.id, None)]
    assert c.id not in {d.id for d, _ in rows}
    text = dept_opps.briefing_text(rows)
    assert "금액: 10억 원 → 20억 원" in text and "예상수주일: 2026-12-01 → 2027-03-01" in text
    assert f"번호 {b.id}" in text and "신규" in text and "후보 있음" in text and "솔루션" in text


def test_briefing_material_cap_and_order(db):
    ids = [_opp(db, f"X{i}", amount=i + 1).id for i in range(155)]
    imp = _imp(db, [{"id": i, "new": True} for i in ids])
    db.commit()
    rows = dept_opps.briefing_material(db, imp)
    assert len(rows) == 150 and rows[0][0].amount == 155 and rows[-1][0].amount == 6


def _flow(app, db, settings, fake_claude):
    s1, s2 = _sol(db, "AI 영상분석", summary="CCTV"), _sol(db, "스마트 조명")
    hold = _sol(db, "보류", stage="hold")
    a, b = _opp(db, "A", "스마트 관제 고도화", amount=3_000_000_000), _opp(db, "B", "조명 교체")
    imp = _imp(db, [{"id": a.id, "new": True}, {"id": b.id, "new": True}])
    db.commit()
    job = dept_opps.start_briefing(db, imp, None)
    assert job is not None
    fake_claude.set(mode="ok", result=_answer(
        summary="신규 두 건이 들어왔어요.",
        picks=[
            {"dept_opportunity_id": a.id, "solution_ids": [s1.id, hold.id, 99999], "approach": "관제 영상 분석", "reason": "관제 고도화", "confidence": "high"},
            {"dept_opportunity_id": 424242, "solution_ids": [s1.id], "approach": "x", "reason": "x", "confidence": "high"},
            {"dept_opportunity_id": b.id, "solution_ids": [hold.id], "approach": "x", "reason": "x", "confidence": "mid"},
            {"dept_opportunity_id": b.id, "solution_ids": [str(s2.id)], "approach": "조명 교체 때 제어 추가", "reason": "조명", "confidence": "weird"},
        ],
        watch=["a", "b", "c", "d", ""],
    ))
    assert _run(app, settings)
    return imp, a, b, s1, s2, job, hold


def test_briefing_render_and_draft(app, user_client, db, settings, fake_claude):
    imp, a, b, s1, s2, job, hold = _flow(app, db, settings, fake_claude)
    sent = fake_claude.calls()[-1]
    assert sent["argv"][sent["argv"].index("--tools") + 1] == ""
    assert "<<<DATA" in sent["stdin"] and "스마트 관제 고도화" in sent["stdin"] and "보류" not in sent["stdin"].split("솔루션")[-1]
    db.expire_all()
    imp = db.get(DeptOpportunityImport, imp.id)
    br = imp.briefing
    assert br["summary"] == "신규 두 건이 들어왔어요." and br["watch"] == ["a", "b", "c"]
    assert br["picks"] == [
        {"dept_opportunity_id": a.id, "solution_ids": [s1.id], "approach": "관제 영상 분석", "reason": "관제 고도화", "confidence": "high"},
        {"dept_opportunity_id": b.id, "solution_ids": [s2.id], "approach": "조명 교체 때 제어 추가", "reason": "조명", "confidence": "low"},
    ]
    page = user_client.get("/dept-opportunities").text
    assert "신규 두 건이 들어왔어요." in page and "관제 영상 분석" in page and "관제 고도화" in page and "AI 영상분석" in page
    assert f'href="/dept-opportunities/{a.id}"' in page and "높음" in page
    assert f'action="/dept-opportunities/imports/{imp.id}/picks/0/draft"' in page and "AI 추천으로 담기" in page
    r = user_client.post(f"/dept-opportunities/imports/{imp.id}/picks/0/draft", follow_redirects=False)
    assert nloc(r).startswith(f"/dept-opportunities?imp={imp.id}&notice=dept_pick_drafted") or ("notice=dept_pick_drafted" in nloc(r) and f"imp={imp.id}" in nloc(r))
    db.expire_all()
    d = db.get(DeptOpportunity, a.id)
    assert d.ai_suggestions == [{"solution_id": s1.id, "reason": "관제 고도화", "confidence": "high"}]
    assert d.candidates == []  # 후보 표는 그대로
    user_client.post(f"/dept-opportunities/imports/{imp.id}/picks/0/draft")  # 다시 눌러도 하나만
    db.expire_all()
    assert len(db.get(DeptOpportunity, a.id).ai_suggestions) == 1
    assert user_client.post(f"/dept-opportunities/imports/{imp.id}/picks/9/draft").status_code == 404


def test_briefing_bad_output_and_failure_card(app, user_client, db, settings, fake_claude):
    _sol(db, "S")
    a = _opp(db, "A")
    imp = _imp(db, [{"id": a.id, "new": True}])
    db.commit()
    job = dept_opps.start_briefing(db, imp, None)
    fake_claude.set(mode="ok", result=_answer(summary="  ", picks=[], watch=[]))
    assert _run(app, settings)
    db.expire_all()
    assert db.get(AIJob, job.id).status == "failed" and db.get(DeptOpportunityImport, imp.id).briefing is None
    page = user_client.get("/dept-opportunities").text
    assert "브리핑을 만들지 못했어요" in page and "다시 만들기" in page
    r = user_client.post(f"/dept-opportunities/imports/{imp.id}/briefing", follow_redirects=False)
    assert "notice=dept_briefing_started" in nloc(r)
    db.expire_all()
    new = db.get(DeptOpportunityImport, imp.id).briefing_job_id
    assert new != job.id
    assert "브리핑을 만드는 중" in user_client.get("/dept-opportunities").text
    assert "notice=busy" in nloc(user_client.post(f"/dept-opportunities/imports/{imp.id}/briefing", follow_redirects=False))


def test_superseded_job_does_not_write(app, db, settings, fake_claude):
    _sol(db, "S")
    a = _opp(db, "A")
    imp = _imp(db, [{"id": a.id, "new": True}])
    db.commit()
    dept_opps.start_briefing(db, imp, None)
    imp.briefing_job_id = 12345  # 그 사이 다시 만들기가 걸렸다
    db.commit()
    fake_claude.set(mode="ok", result=_answer(summary="옛 결과", picks=[], watch=[]))
    assert _run(app, settings)
    db.expire_all()
    assert db.get(DeptOpportunityImport, imp.id).briefing is None


def test_new_import_shows_new_briefing(app, user_client, db):
    old = _imp(db, [])
    old.briefing = {"summary": "옛 브리핑 요약", "picks": [], "watch": []}
    old.created_at = datetime(2026, 11, 24, 9, 0)
    new = _imp(db, [])
    new.briefing = {"summary": "새 브리핑 요약", "picks": [], "watch": ["눈여겨볼 흐름"]}
    new.created_at = datetime(2026, 12, 1, 9, 0)
    _opp(db, "A")
    db.commit()
    page = user_client.get("/dept-opportunities").text
    assert "새 브리핑 요약" in page and "옛 브리핑 요약" not in page and "눈여겨볼 흐름" in page
    page = user_client.get(f"/dept-opportunities?imp={old.id}").text
    assert "옛 브리핑 요약" in page and "새 브리핑 요약" not in page
    assert "새 브리핑 요약" in user_client.get("/dept-opportunities?imp=9999").text  # 없는 번호는 마지막 가져오기
    assert "새 브리핑 요약" in user_client.get("/dept-opportunities?imp=abc").text
