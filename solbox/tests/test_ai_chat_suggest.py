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
    assert cowork.suggestion_text(sug[0], "solution") == "한 줄 소개: 옛 요약 → 새 요약"
    assert cowork.suggestion_text(sug[1]) == "단계: 아이템 접수 → 보류"


def test_every_target_has_conclusion_starter():
    for code in ontology.COWORK_TARGETS:
        assert "지금까지 대화로 결론을 정리해 줘" in ontology.COWORK_CHAT_STARTERS[code]
    assert ontology.COWORK_CHAT_STARTERS["solution"][:2] == ("빈 칸을 채워 줘", "다음 단계로 가도 될지 판단해 줘")
    assert ontology.COWORK_CHAT_STARTERS["partner"][:2] == ("이 회사 실적을 알아봐 줘", "협력 포인트는?")


def test_over_limit_replace_suggestion_dropped_append_kept(db):
    """칸을 통째로 바꾸는 제안은 상한을 넘으면 버린다 (잘린 글로 바꾸지 않는다). 덧붙이는 한 줄은 잘라서 싣는다."""
    s = _solution(db)
    long = "가" * (cowork.VALUE_MAX + 1)
    sugs = cowork.clean_suggestions([
        {"kind": "summary", "value": long, "evidence": ""},
        {"kind": "usage_direction", "value": "가" * cowork.VALUE_MAX, "evidence": ""},
        {"kind": "description", "value": long, "evidence": ""},
    ], "solution", source="", current=s)
    assert [(x["kind"], len(x["value"])) for x in sugs] == [("usage_direction", cowork.VALUE_MAX), ("description", cowork.VALUE_MAX)]
    p = Partner(name="그린에너지")
    db.add(p)
    db.commit()
    assert [x["kind"] for x in cowork.clean_suggestions([{"kind": "memo", "value": long, "evidence": ""}], "partner", "", current=p)] == ["memo"]


def test_same_as_now_description_ignores_spacing(db):
    """설명 한 줄이 이미 있는지는 앞뒤 빈칸·줄바꿈 종류와 상관없이 본다."""
    s = _solution(db, description="첫 줄\r\n  공공 ESS 실증  \r\n")
    sugs = cowork.clean_suggestions([{"kind": "description", "value": "공공 ESS 실증", "evidence": ""}], "solution", "", current=s)
    assert sugs == []
    p = Partner(name="그린에너지", description="  소개 한 줄 \r\n")
    db.add(p)
    db.commit()
    assert cowork.clean_suggestions([{"kind": "description", "value": "소개 한 줄", "evidence": ""}], "partner", "", current=p) == []


def test_suggestion_labels_per_target():
    """이름표는 대상마다: 입찰 공고의 메모·별표는 "내 …", 한 줄 요약 칸은 온톨로지 속성 이름."""
    assert cowork.suggestion_text({"kind": "memo", "value": "참여 검토"}, "bid_notice") == "내 메모 한 줄: 참여 검토"
    assert cowork.suggestion_text({"kind": "star", "value": "검토할 만해요"}, "bid_notice") == "내 별표: 검토할 만해요"
    assert cowork.suggestion_text({"kind": "memo", "value": "x"}, "partner") == "메모 한 줄: x"
    assert cowork.suggestion_text({"kind": "summary", "value": "새", "before": "옛"}, "bm") == f"{ontology.prop('bm', 'summary')}: 옛 → 새"
    from app.ai import cowork_tasks
    assert f"`summary`({ontology.prop('bm', 'summary')})" in cowork_tasks._kinds_text("bm")
    assert "`memo`(내 메모 한 줄)" in cowork_tasks._kinds_text("bid_notice")


def test_prompt_tells_replace_kinds_the_length_limit():
    """통째로 바꾸는 종류는 프롬프트에 글자 수 상한(cowork.VALUE_MAX)이 적힌다: 넘는 제안은 정리 때 버려지므로 AI가 알아야 한다."""
    from app.ai import cowork_tasks

    limit = f"{cowork.VALUE_MAX}자 이내"
    bm = cowork_tasks._kinds_text("bm")
    for k in ("summary", "target_customers", "revenue_model"):
        line = next(x for x in bm.splitlines() if x.strip().startswith(f"- `{k}`"))
        assert limit in line
    sol = cowork_tasks._kinds_text("solution")
    for k in ("summary", "usage_direction", "applicable_types"):
        assert limit in next(x for x in sol.splitlines() if x.strip().startswith(f"- `{k}`"))
    for k in ("description", "tags", "field", "stage"):  # 덧붙이는 종류·코드 값에는 붙이지 않는다
        assert limit not in next(x for x in sol.splitlines() if x.strip().startswith(f"- `{k}`"))
    assert limit in next(x for x in cowork_tasks._kinds_text("customer").splitlines() if "`industry`" in x)


def test_partner_description_label_uses_ontology_name(db):
    assert cowork.suggestion_text({"kind": "description", "value": "ESS 시공"}, "partner") == f"{ontology.prop('partner', 'description')} 한 줄: ESS 시공"
    assert cowork.suggestion_text({"kind": "description", "value": "x"}, "solution") == "설명 한 줄: x"
