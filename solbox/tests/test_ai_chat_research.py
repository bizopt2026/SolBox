"""AI 대화 넓히기 Task 7: 리서치 등록 함수·등록 뒤 대화 화면·솔루션 맥락의 원래 항목."""
from sqlalchemy import select

from app import cowork, research
from app.knowledge import KnowledgeMirror
from app.models import ResearchReport, Solution
from tests.conftest import finished_run, make_user, nloc


def _suggest(run):
    return next(r for r in run.reports if r.kind == "suggest")


def _post(client, run, report, source="suggestion", index=0):
    return client.post(f"/research/runs/{run.id}/candidate", data={"source": source, "report_id": report.id, "index": index}, follow_redirects=False)


def test_register_goes_to_chat_page(user_client, db, settings):
    run = finished_run(db, settings)
    r = _post(user_client, run, _suggest(run))
    sol = db.query(Solution).filter_by(name="수요반응(DR) 솔루션 발굴").one()
    assert nloc(r) == f"/ai/solution/{sol.id}?notice=candidate_registered"
    again = _post(user_client, run, _suggest(run))
    assert nloc(again) == f"/ai/solution/{sol.id}?notice=already_registered"
    assert db.query(Solution).filter_by(name=sol.name).count() == 1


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
    sol = db.query(Solution).filter_by(name="수요반응(DR) 솔루션 발굴").one()
    ctx = cowork.build_context(db, KnowledgeMirror(settings.knowledge_dir), sol)
    assert "## 등록한 리서치 항목" in ctx.record and "DR 사업자 탐색" in ctx.record
    plain = Solution(name="직접 만든 것")
    db.add(plain); db.commit()
    assert "등록한 리서치 항목" not in cowork.build_context(db, KnowledgeMirror(settings.knowledge_dir), plain).record


def test_context_card_shows_origin_link(user_client, db, settings):
    run = finished_run(db, settings)
    _post(user_client, run, _suggest(run))
    sol = db.query(Solution).filter_by(name="수요반응(DR) 솔루션 발굴").one()
    page = user_client.get(f"/ai/solution/{sol.id}").text
    day = run.started_at.date().isoformat()
    assert f"리서치 {day} 보고서" in page and f'href="/research/runs/{run.id}"' in page
    plain = Solution(name="직접 만든 것")
    db.add(plain); db.commit()
    assert "보고서" not in user_client.get(f"/ai/solution/{plain.id}").text.split('aria-labelledby="h-cw-context"')[1]
