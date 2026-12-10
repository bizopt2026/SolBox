"""AI 대화 넓히기 4: 솔루션·파트너 [반영] 제안과 결론 정리 문구."""
from sqlalchemy import select

from app import cowork, ontology
from app.models import AIMessage, AIThread, Partner, Solution, SolutionChange, SolutionField


def _solution(db, **kw):
    s = Solution(name="ESS 솔루션", **kw)
    db.add(s)
    db.commit()
    return s


def _apply(user_client, db, target_type, target, raw, source=""):
    t = AIThread(target_type=target_type, target_id=target.id, title="t")
    db.add(t)
    db.flush()
    m = AIMessage(thread_id=t.id, role="assistant", content="a", suggestions=cowork.clean_suggestions(raw, target_type, source, current=target))
    db.add(m)
    db.commit()
    r = user_client.post(f"/cowork/threads/{t.id}/messages/{m.id}/suggestions/1/apply", follow_redirects=False)
    assert "cowork_applied" in r.headers["location"]
    db.expire_all()
    return m


def test_solution_suggestions_filtered(db):
    s = _solution(db)
    db.add(SolutionField(name="에너지", active=True))
    db.add(SolutionField(name="옛 분야", active=False))
    db.commit()
    sugs = cowork.clean_suggestions([
        {"kind": "stage", "value": "survey", "evidence": "…"},
        {"kind": "stage", "value": "nope", "evidence": "…"},
        {"kind": "field", "value": "없는 분야", "evidence": "…"},
        {"kind": "field", "value": "옛 분야", "evidence": "…"},
        {"kind": "usage_direction", "value": "공공 ESS", "evidence": "…"},
    ], "solution", source="…", current=s)
    assert [(x["kind"], x["value"]) for x in sugs] == [("stage", "survey"), ("usage_direction", "공공 ESS")]
    assert sugs[1]["before"] == ""
    assert sugs[0]["before"] == "아이템 접수"
    ok = cowork.clean_suggestions([{"kind": "field", "value": "에너지"}], "solution", "", current=s)
    assert ok and ok[0]["before"] == ""


def test_same_as_now_dropped(db):
    s = _solution(db, summary="같은 요약", description="첫 줄\n둘째 줄", tags="ESS, 공공", stage="survey")
    raw = [{"kind": "summary", "value": "같은 요약"}, {"kind": "description", "value": "둘째 줄"}, {"kind": "tags", "value": "공공"},
           {"kind": "stage", "value": "survey"}]
    assert cowork.clean_suggestions(raw, "solution", "", current=s) == []


def test_apply_solution_kinds(user_client, db):
    f = SolutionField(name="에너지", active=True)
    db.add(f)
    s = _solution(db, description="기존 설명", tags="ESS")
    db.commit()
    _apply(user_client, db, "solution", s, [{"kind": "stage", "value": "survey"}])
    s = db.get(Solution, s.id)
    assert s.stage == "survey"
    assert db.scalars(select(SolutionChange).where(SolutionChange.solution_id == s.id, SolutionChange.field == "stage")).first() is not None
    _apply(user_client, db, "solution", s, [{"kind": "description", "value": "근거 한 줄"}])
    assert db.get(Solution, s.id).description == "기존 설명\n근거 한 줄"
    _apply(user_client, db, "solution", s, [{"kind": "tags", "value": "ESS, 공공"}])
    assert db.get(Solution, s.id).tags == "ESS, 공공"
    _apply(user_client, db, "solution", s, [{"kind": "field", "value": "에너지"}])
    assert db.get(Solution, s.id).field_id == f.id
    _apply(user_client, db, "solution", s, [{"kind": "summary", "value": "새 요약"}])
    assert db.get(Solution, s.id).summary == "새 요약"


def test_empty_description_gets_value_only(user_client, db):
    s = _solution(db)
    _apply(user_client, db, "solution", s, [{"kind": "description", "value": "첫 줄"}])
    assert db.get(Solution, s.id).description == "첫 줄"


def test_partner_description_suggestion(user_client, db):
    p = Partner(name="한빛전력", description="소개")
    db.add(p)
    db.commit()
    _apply(user_client, db, "partner", p, [{"kind": "description", "value": "ESS 시공 실적 보유"}])
    assert db.get(Partner, p.id).description == "소개\nESS 시공 실적 보유"
    assert [k for k in cowork.TARGETS["partner"].kinds] == ["memo", "description", "web"]


def test_suggestion_text_shows_before_to_after(db):
    s = _solution(db, summary="옛 요약")
    sug = cowork.clean_suggestions([{"kind": "summary", "value": "새 요약"}, {"kind": "stage", "value": "hold"}], "solution", "", current=s)
    assert cowork.suggestion_text(sug[0]) == "한 줄 요약: 옛 요약 → 새 요약"
    assert cowork.suggestion_text(sug[1]) == "단계: 아이템 접수 → 보류"


def test_every_target_has_conclusion_starter():
    for code in ontology.COWORK_TARGETS:
        assert "지금까지 대화로 결론을 정리해 줘" in ontology.COWORK_CHAT_STARTERS[code]
    assert ontology.COWORK_CHAT_STARTERS["solution"][:2] == ("빈 칸을 채워 줘", "다음 단계로 가도 될지 판단해 줘")
    assert ontology.COWORK_CHAT_STARTERS["partner"][:2] == ("이 회사 실적을 알아봐 줘", "협력 포인트는?")
