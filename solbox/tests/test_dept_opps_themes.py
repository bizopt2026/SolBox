"""사업부 영업기회 AI ④ 업셀링 테마·공백 발굴 (`dept_opp_themes`)."""
import json
import re
from datetime import datetime

from sqlalchemy import select

from app import dept_opps
from app.ai.queue import process_next
from app.models import AIJob, DeptOppSolution, DeptOppThemeRun, DeptOpportunity, ResearchTopic, Solution
from tests.conftest import nloc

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


def _answer(themes):
    return json.dumps({"themes": themes}, ensure_ascii=False)


def _theme(**kw):
    return {"name": "T", "summary": "요약", "dept_opportunity_ids": [], "solution_ids": [], "gap": False, "idea": "", "keywords": [], **kw}


def _themes_run(app, db, settings, fake_claude, themes_fn):
    """재료를 깔고 찾기를 돌린다. themes_fn(ctx) -> AI 가 낼 themes."""
    s1, s2 = _sol(db, "AI 영상분석", summary="CCTV"), _sol(db, "스마트 조명")
    a = _opp(db, "A", "관제 고도화", amount=3_000_000_000)
    b = _opp(db, "B", "조명 교체", amount=1_000_000_000)
    c = _opp(db, "C", "주차 관제", amount=2_000_000_000)
    db.commit()
    run = dept_opps.start_themes(db, None)
    fake_claude.set(mode="ok", result=_answer(themes_fn(dict(s1=s1, s2=s2, a=a, b=b, c=c))))
    assert _run(app, settings)
    db.expire_all()
    return run, s1, s2, a, b, c


def test_themes_flow(app, admin_client, db, settings, fake_claude):
    def themes(x):
        return [
            _theme(name="조명 테마", summary="조명을 바꾸는 흐름", dept_opportunity_ids=[x["b"].id], solution_ids=[x["s2"].id], gap=False,
                   count=999, amount=1),  # AI 가 낸 숫자는 무시
            _theme(name="관제 테마", summary="관제 고도화 흐름", dept_opportunity_ids=[x["a"].id, x["c"].id, 777777], solution_ids=[x["s1"].id, 888888],
                   idea="무시될 아이디어", keywords=["가"]),
            _theme(name="공백 테마", summary="우리에게 없는 영역", dept_opportunity_ids=[x["b"].id, x["c"].id], solution_ids=[], gap=True,
                   idea="주차 결제 솔루션\n자세한 설명", keywords=["주차", "결제", "a", "b", "c", "d", "e"]),
        ]
    run, s1, s2, a, b, c = _themes_run(app, db, settings, fake_claude, themes)
    sent = fake_claude.calls()[-1]
    assert "<<<DATA" in sent["stdin"] and "관제 고도화" in sent["stdin"]
    assert sent["argv"][sent["argv"].index("--tools") + 1] == ""
    run = db.get(DeptOppThemeRun, run.id)
    assert run.sent == 3 and run.dropped == 0 and len(run.themes) == 3
    page = admin_client.get(f"/dept-opportunities/themes?run={run.id}").text
    names = [m for m in re.findall(r"(관제 테마|조명 테마|공백 테마)", page)]
    assert names.index("관제 테마") < names.index("조명 테마")  # 금액 큰 순 (관제 50억 > 공백 30억 > 조명 10억)
    assert names.index("공백 테마") < names.index("조명 테마")
    assert "2건 · 50억" in page and "1건 · 10억" in page and "2건 · 30억" in page  # 코드가 센 값
    assert "999" not in page
    assert "발굴 아이디어" in page and "솔루션 접수로 보내기" in page and "리서치 키워드에 더하기" in page
    assert "/solutions/new?name=" in page and "summary=" in page and "/admin/research?name=" in page and "area=market" in page
    assert "이 건들에 AI 추천으로 담기 (2)" in page  # 관제 테마
    assert f'href="/solutions/{s1.id}"' in page and "(후보로 붙은 건 0 / 2)" in page
    assert "AI 초안" in page and "건수·금액은 솔박스가 직접 셈" in page
    # 담기
    n_gwan = next(i for i, t in enumerate(run.themes) if t["name"] == "관제 테마")
    r = admin_client.post(f"/dept-opportunities/themes/{run.id}/{n_gwan}/draft", follow_redirects=False)
    assert "notice=dept_theme_drafted" in nloc(r)
    db.expire_all()
    assert db.get(DeptOpportunity, a.id).ai_suggestions == [{"solution_id": s1.id, "reason": "관제 고도화 흐름", "confidence": "mid"}]
    assert db.get(DeptOpportunity, c.id).ai_suggestions and db.get(DeptOpportunity, a.id).candidates == []
    assert admin_client.post(f"/dept-opportunities/themes/{run.id}/9/draft").status_code == 404


def test_theme_gap_forced_when_no_solution(app, db, settings, fake_claude):
    def themes(x):
        return [_theme(name="유령", dept_opportunity_ids=[x["a"].id], solution_ids=[424242], gap=False, idea="아이디어"),
                _theme(name="보류만", dept_opportunity_ids=[x["b"].id], solution_ids=[x["s1"].id], gap=False),
                _theme(name="건 없음", dept_opportunity_ids=[999], solution_ids=[x["s1"].id]),
                "문자열", _theme(name="x" * 5, dept_opportunity_ids=["z", True])]
    run, s1, s2, a, b, c = _themes_run(app, db, settings, fake_claude, themes)
    ths = db.get(DeptOppThemeRun, run.id).themes
    assert [t["name"] for t in ths] == ["유령", "보류만"]
    assert ths[0]["gap"] is True and ths[0]["solution_ids"] == []
    assert ths[1]["gap"] is False and ths[1]["solution_ids"] == [s1.id]


def test_theme_cleaning_limits(db):
    opps = [_opp(db, f"X{i}") for i in range(3)]
    s = _sol(db, "S")
    raw = [_theme(name=f"T{i}", dept_opportunity_ids=[opps[0].id], solution_ids=[s.id, s.id], keywords=list("abcdefg")) for i in range(20)]
    out = dept_opps.clean_themes(raw, opp_ids={o.id for o in opps}, solution_ids={s.id})
    assert len(out) == 15 and out[0]["solution_ids"] == [s.id] and out[0]["keywords"] == list("abcde")
    assert dept_opps.clean_themes([_theme(name="n", dept_opportunity_ids=[99])], opp_ids={opps[0].id}, solution_ids=set()) == []


def test_theme_empty_result_fails_and_page_shows_retry(app, user_client, db, settings, fake_claude):
    _sol(db, "S")
    _opp(db, "A")
    db.commit()
    run = dept_opps.start_themes(db, None)
    fake_claude.set(mode="ok", result=_answer([]))
    assert _run(app, settings)
    db.expire_all()
    assert db.get(AIJob, run.job_id).status == "failed" and db.get(DeptOppThemeRun, run.id).themes == []
    page = user_client.get("/dept-opportunities/themes").text
    assert "테마를 찾지 못했습니다" in page and "테마 다시 찾기" in page


def test_theme_list_filter(app, user_client, db, settings, fake_claude):
    def themes(x):
        return [_theme(name="관제", dept_opportunity_ids=[x["a"].id, x["c"].id], solution_ids=[x["s1"].id])]
    run, s1, s2, a, b, c = _themes_run(app, db, settings, fake_claude, themes)
    c.status_bucket = "won"  # 수주된 건은 카드에서도 목록에서도 센다 안 함
    db.commit()
    page = user_client.get(f"/dept-opportunities/themes?run={run.id}").text
    assert "1건 · 30억" in page
    href = re.search(r'href="(/dept-opportunities/list\?[^"]*theme=[^"]*)"', page).group(1).replace("&amp;", "&")
    lst = user_client.get(href).text
    assert lst.count("<tr>") - lst.count("<thead><tr>") == 1  # 표의 줄은 정확히 한 건 (수주된 C 는 빠진다)
    assert "관제 고도화" in lst and "조명 교체" not in lst and "주차 관제" not in lst
    for bad in ("abc", f"{run.id}:7", "999:0", f"{run.id}:-1", ":"):
        t = user_client.get(f"/dept-opportunities/list?theme={bad}").text
        assert "조명 교체" in t and "관제 고도화" in t  # 틀린 값은 걸지 않는다


def test_zero_count_card_hides_draft_button_and_link(app, user_client, db, settings, fake_claude):
    def themes(x):
        return [_theme(name="없어진 건", dept_opportunity_ids=[x["b"].id], solution_ids=[x["s2"].id]),
                _theme(name="살아있는 건", dept_opportunity_ids=[x["a"].id], solution_ids=[x["s1"].id])]
    run, s1, s2, a, b, c = _themes_run(app, db, settings, fake_claude, themes)
    b.status_bucket = "won"  # 코드가 세면 이 카드는 0건
    db.commit()
    page = user_client.get(f"/dept-opportunities/themes?run={run.id}").text
    zero = page.split('aria-label="없어진 건"')[1].split("</section>")[0]
    live = page.split('aria-label="살아있는 건"')[1].split("</section>")[0]
    assert "0건" in zero and "AI 추천으로 담기" not in zero and "/dept-opportunities/list?" not in zero
    assert "AI 추천으로 담기" in live and "/dept-opportunities/list?" in live


def test_theme_cap_800_and_dropped_notice(app, user_client, db, settings, fake_claude):
    for i in range(803):
        _opp(db, f"X{i}", amount=i + 1)
    _opp(db, "NULLAMT", amount=None)
    _opp(db, "WON", status_bucket="won", amount=10**12)
    gone = _opp(db, "GONE", amount=10**12)
    gone.active = False
    db.commit()
    rows, dropped = dept_opps.theme_material(db)
    assert len(rows) == 800 and dropped == 4 and rows[0].amount == 803 and rows[-1].amount == 4
    _sol(db, "S")
    db.commit()
    run = dept_opps.start_themes(db, None)
    top = rows[0].id
    fake_claude.set(mode="ok", result=_answer([_theme(name="큰 건", dept_opportunity_ids=[top])]))
    assert _run(app, settings)
    db.expire_all()
    assert (db.get(DeptOppThemeRun, run.id).sent, db.get(DeptOppThemeRun, run.id).dropped) == (800, 4)
    assert "4건은 보내지 못했" in user_client.get(f"/dept-opportunities/themes?run={run.id}").text


def test_themes_prompt_has_topics(app, db, settings, fake_claude):
    db.add(ResearchTopic(name="해저 케이블 동향", keywords="k", area="tech"))
    _themes_run(app, db, settings, fake_claude, lambda x: [_theme(name="t", dept_opportunity_ids=[x["a"].id])])
    assert "해저 케이블 동향" in fake_claude.calls()[-1]["stdin"]


def test_themes_busy_and_start(app, user_client, db):
    _sol(db, "S")
    _opp(db, "A")
    db.commit()
    r = user_client.post("/dept-opportunities/themes", follow_redirects=False)
    assert "notice=dept_themes_started" in nloc(r)
    run = db.scalar(select(DeptOppThemeRun))
    job = db.get(AIJob, run.job_id)
    assert job.kind == "dept_opp_themes" and job.status == "pending"
    assert "찾는 중" in user_client.get("/dept-opportunities/themes").text
    r = user_client.post("/dept-opportunities/themes", follow_redirects=False)
    assert "notice=busy" in nloc(r) and db.query(DeptOppThemeRun).count() == 1


def test_superseded_run_not_written(app, db, settings, fake_claude):
    _sol(db, "S")
    a = _opp(db, "A")
    db.commit()
    run = dept_opps.start_themes(db, None)
    run.job_id = 31337
    db.commit()
    fake_claude.set(mode="ok", result=_answer([_theme(name="t", dept_opportunity_ids=[a.id])]))
    assert _run(app, settings)
    db.expire_all()
    assert db.get(DeptOppThemeRun, run.id).themes == []


def test_theme_draft_skips_existing_candidates(app, user_client, db, settings, fake_claude):
    def themes(x):
        return [_theme(name="둘", dept_opportunity_ids=[x["a"].id, x["b"].id], solution_ids=[x["s1"].id, x["s2"].id])]
    run, s1, s2, a, b, c = _themes_run(app, db, settings, fake_claude, themes)
    a.candidates.append(DeptOppSolution(solution_id=s1.id, reason="r"))
    db.commit()
    assert user_client.post(f"/dept-opportunities/themes/{run.id}/0/draft", follow_redirects=False).status_code == 303
    db.expire_all()
    assert [x["solution_id"] for x in db.get(DeptOpportunity, a.id).ai_suggestions] == [s2.id]
    assert sorted(x["solution_id"] for x in db.get(DeptOpportunity, b.id).ai_suggestions) == sorted([s1.id, s2.id])


def test_solution_new_prefill_and_research_prefill(admin_client, user_client, db):
    page = user_client.get("/solutions/new?name=주차 결제&summary=무인 정산").text
    assert 'value="주차 결제"' in page  # 이름 칸이 미리 채워진다
    assert "무인 정산" in page  # 소개 글이 미리 채워진다
    assert "아이템 접수" in page  # 발굴 단계 기본값
    long = user_client.get("/solutions/new?name=" + "가" * 500).text
    assert "가" * 101 not in long
    r = admin_client.get("/admin/research?name=주차 결제&keywords=주차, 정산&area=market").text
    assert 'value="주차 결제"' in r and 'value="주차, 정산"' in r
    assert db.query(Solution).count() == 0 and db.query(ResearchTopic).count() == 0
    r = admin_client.get("/admin/research?name=x&area=nope").text
    assert 'value="x"' in r


def test_idea_research_button_admin_only(app, user_client, admin_client, db, settings, fake_claude):
    def themes(x):
        return [_theme(name="공백", dept_opportunity_ids=[x["a"].id], gap=True, idea="아이디어")]
    run, *_ = _themes_run(app, db, settings, fake_claude, themes)
    assert "리서치 키워드에 더하기" not in user_client.get(f"/dept-opportunities/themes?run={run.id}").text
    assert "리서치 키워드에 더하기" in admin_client.get(f"/dept-opportunities/themes?run={run.id}").text


def test_past_runs_picker(app, user_client, db):
    for i in range(12):
        db.add(DeptOppThemeRun(themes=[{"name": f"옛{i}", "summary": "", "dept_opportunity_ids": [], "solution_ids": [], "gap": True, "idea": "", "keywords": []}], sent=i))
    db.commit()
    page = user_client.get("/dept-opportunities/themes").text
    assert page.count("themes?run=") == 9 and page.count('aria-current="page"') >= 1  # 보는 실행 하나는 링크가 아니다 (열 개 중)
