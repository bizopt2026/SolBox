"""입찰 공고·본부 영업기회·사업 모델·사업 방향·리서치 자료 상세의 새 모양 (2027-01-01, 모양 규칙 7-8): 지금 할 일의 큰 글과 버튼, 핵심 정보, "더 보기" 하나, 되돌리기, 보기 범위. 팀 대화의 빈 화면."""
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app import next_step, next_step_sources as src, research
from app.models import BM, BidNotice, DeptOppSolution, DeptOpportunity, Initiative, ResearchReport, ResearchRun, Solution, Strategy
from tests.conftest import make_user
from tests.test_next_step_screens import _blue, _login, _opp, _strip, _text, world  # noqa: F401

NOW = datetime(2027, 1, 4, 10, 0)
T = NOW.date()
KEEP_AI = "AI가 썼어요 · 아직 확인 안 함"


def _say(ns):
    """(위 작은 글, 큰 글, 버튼들)"""
    return ns.when, ns.parts[0], [a.label for a in (ns.primary, ns.secondary) if a is not None]


def _page(client, url):
    r = client.get(url)
    assert r.status_code == 200, url
    return r.text


def _bid(db, **kw):
    now = datetime.now()
    n = BidNotice(**{"no": "R26BK00001", "kind": "servc", "title": "가나시 주차장 진단", "agency": "가나시", "est_price": 230_000_000, "budget": 250_000_000, "posted_at": now - timedelta(days=3),
                     "closes_at": now + timedelta(days=8), "opens_at": now + timedelta(days=9), "url": "https://www.g2b.go.kr/x", "raw": {"bidMethdNm": "전자입찰", "prtcptLmtRgnNm": "경기도"}, **kw})
    db.add(n)
    db.commit()
    return n


def _dept(db, **kw):
    d = DeptOpportunity(**{"code": "S-1", "name": "가나시 체육관 개보수", "client": "가나시", "dept": "B2B", "team": "1팀", "status_raw": "영업기회", "status_bucket": "open", "amount": 1_600_000_000, **kw})
    db.add(d)
    db.commit()
    return d


def _material(db, user, opened):
    run = ResearchRun(trigger="schedule", status="done", finished_at=datetime.now())
    db.add(run)
    db.flush()
    rep = ResearchReport(run_id=run.id, kind="area", area="policy", status="done", insights=[],
                         trends=[{"headline": "주차장 발전 의무", "summary": "봄부터 적용돼요.", "needs_check": [], "sources": [{"title": "안내", "url": "https://news.example.test/1", "opened": opened}]}])
    db.add(rep)
    db.flush()
    s, _ = research.register_item(db, rep, "trend", 0, user)
    db.commit()
    return s


# ---- 입찰 공고 ----

@pytest.mark.parametrize("closes,when,big", [
    (NOW + timedelta(days=8), "8일 남음", "참여할 만한지 봐요"),
    (NOW + timedelta(days=3), "3일 남음", "참여할지 오늘 정해요"),
    (NOW.replace(hour=18), "오늘 18:00 마감", "참여할지 오늘 정해요"),
    (None, "마감일을 공고에서 확인해 주세요", "참여할 만한지 봐요"),
])
def test_a_bid_says_how_long_is_left(closes, when, big):
    n = BidNotice(id=5, title="공고", closes_at=closes, url="https://www.g2b.go.kr/x")
    assert _say(src.for_bid(n, [], NOW)) == (when, big, ["영업기회 만들기", "나라장터에서 보기"])


def test_a_closed_bid_recommends_nothing():
    assert src.for_bid(BidNotice(id=5, title="공고", closes_at=NOW - timedelta(minutes=1)), [], NOW) is None


def test_bid_page(db, world):
    n = _bid(db)
    html = _page(world["me"], f"/bids/{n.id}")
    assert _blue(html) == [("a", f"/opportunities/new?bid_notice_id={n.id}")]
    assert 'target="_blank" rel="noopener noreferrer"' in _strip(html), "나라장터는 새 탭"
    key = _text(re.search(r'<section class="card key-info".*?</section>', html, re.S).group(0))
    assert "추정가격 2억 3천만 원 부가세 제외" in key and "전자입찰" in key and "배정예산" not in key and "지역 제한" not in key
    more = _text(html.split('id="more"', 1)[1])
    assert "공고번호" in more and "배정예산 2억 5천만 원" in more and "230,000,000원" in more


def test_late_bid_can_still_become_an_opportunity(db, world):
    n = _bid(db, closes_at=datetime.now() - timedelta(days=2))
    html = _page(world["me"], f"/bids/{n.id}")
    assert _strip(html) == "" and "에 마감했어요" in html and _blue(html) == [] and f'<a class="lk-add" href="/opportunities/new?bid_notice_id={n.id}">' in html


def test_star_is_before_the_name_and_works_without_a_script(db, world):
    n = _bid(db)
    html = _page(world["me"], f"/bids/{n.id}")
    h1 = re.search(r"<h1.*?</h1>", html, re.S).group(0)
    assert 'form="star-form"' in h1 and 'aria-pressed="false"' in h1 and 'aria-label="별표 달기"' in h1
    assert world["me"].post(f"/bids/{n.id}/star", data={"next": f"/bids/{n.id}"}, follow_redirects=False).status_code == 303
    assert 'aria-pressed="true"' in re.search(r"<h1.*?</h1>", _page(world["me"], f"/bids/{n.id}"), re.S).group(0)


def test_corrected_bid_says_so_under_the_name_and_the_title_is_escaped(db, world):
    n = _bid(db, corrected=True, title="<b>공고</b> 가")
    html = _page(world["me"], f"/bids/{n.id}")
    assert "정정됨 · " in html and "<b>공고</b>" not in html


@pytest.mark.parametrize("kind", ["bid", "dept"])
def test_an_opportunity_of_another_team_is_not_mentioned(db, world, kind):
    row, source, url, make = (_bid(db), "bid_notice", "/bids/", "bid_notice_id") if kind == "bid" else (_dept(db), "dept_opportunity", "/dept-opportunities/", "dept_opportunity_id")
    if kind == "dept":
        row.candidates.append(DeptOppSolution(solution_id=world["solution"].id, source="manual"))
    o = _opp(db, world, by="sechan", name="비공개 건", source_type=source, source_id=row.id)
    mine, theirs = _page(world["me"], f"{url}{row.id}"), _page(world["other"], f"{url}{row.id}")
    assert "비공개 건" not in mine and f"/opportunities/{o.id}" not in mine and _blue(mine) == [("a", f"/opportunities/new?{make}={row.id}")]
    assert "영업기회에서 이어 가요" in _text(_strip(theirs)) and _blue(theirs) == [("a", f"/opportunities/{o.id}")]


# ---- 본부 영업기회 ----

def test_dept_steps_from_finding_to_making():
    d = DeptOpportunity(id=7, code="S", name="건", status_bucket="open", review_status="", active=True, amount=1_600_000_000)
    say = lambda n=0, running=False, off=False: _say(src.for_dept(d, [], n, running, off, T))  # noqa: E731
    assert say() == ("본부 영업중 · 16억 원", "함께 제안할 것을 찾아요", ["AI에게 추천받기", "직접 고르기"])
    assert say(off=True) == ("본부 영업중 · 16억 원", "함께 제안할 것을 골라요", ["직접 고르기"]), "AI 가 꺼져 있으면 AI 를 권하지 않는다"
    assert say(running=True) == ("AI가 일하는 중", "AI가 함께 제안할 것을 찾고 있어요", [])
    assert say(2) == ("AI 추천 2개", "함께 제안할 솔루션을 골라요", []), "줄마다 고르는 화면에는 큰 버튼이 없다"
    d.candidates.append(DeptOppSolution(solution=Solution(name="주차장 태양광")))
    ns = src.for_dept(d, [], 2, False, False, T)
    assert _say(ns)[1:] == ("영업기회로 만들어요", ["영업기회 만들기", "솔루션 바꾸기"]) and ns.parts[1] == "“주차장 태양광”을 함께 제안해요."


def test_picking_by_hand_opens_inside_the_strip(db, world):
    d = _dept(db)
    html = _page(world["me"], f"/dept-opportunities/{d.id}")
    assert html.count(">직접 고르기<") == 1 and '<details class="ns-form" id="ns-pick">' in _strip(html) and 'name="solution_id"' in _strip(html) and 'id="h-cand"' not in html
    bad = world["me"].post(f"/dept-opportunities/{d.id}/candidates", data={"solution_id": "", "reason": "적던 까닭"})
    assert bad.status_code == 400 and '<details class="ns-form" id="ns-pick" open>' in bad.text and "적던 까닭" in bad.text
    assert 'id="ns-pick" open' in _page(world["me"], f"/dept-opportunities/{d.id}?pick=1")


@pytest.mark.parametrize("kw,say", [({"status_bucket": "won"}, "본부가 수주했어요"), ({"status_bucket": "excluded"}, "본부가 제외했어요"), ({"active": False}, "본부 엑셀에서 빠진 건이에요"),
                                    ({"review_status": "skip"}, "함께 제안할 것이 없다고 표시했어요")])
def test_dept_rows_that_ended_recommend_nothing_but_keep_the_way(db, world, kw, say):
    d = _dept(db, **kw)
    html = _page(world["me"], f"/dept-opportunities/{d.id}")
    assert _strip(html) == "" and say in _text(html) and _blue(html) == []
    assert f'<a class="lk-add" href="/opportunities/new?dept_opportunity_id={d.id}">' in html


def test_picking_by_hand_can_be_undone_once(db, world):
    d, s, me = _dept(db), world["solution"], world["me"]
    r = me.post(f"/dept-opportunities/{d.id}/candidates", data={"solution_id": str(s.id), "reason": ""}, follow_redirects=False)
    html = _page(me, r.headers["location"])
    form = re.search(r'<form[^>]*class="stage-undo".*?</form>', html, re.S).group(0)
    assert "되돌리기" in form and "data-flash-undo" in form and "다음은 영업기회 만들기예요" in html
    again = me.post(f"/dept-opportunities/{d.id}/candidates", data={"solution_id": str(s.id), "reason": ""}, follow_redirects=False)
    assert "undo_id" not in again.headers["location"], "이미 있던 것을 다시 골랐으면 되돌릴 것이 없다"
    assert 'class="stage-undo"' not in _page(me, f"/dept-opportunities/{d.id}?undo_id={s.id}"), "알림이 없으면(옛 주소) 되돌리기도 없다"
    me.post(re.search(r'action="([^"]+)"', form).group(1))
    db.expire_all()
    assert d.candidates == []


def test_ai_suggestions_keep_their_marks(db, world):
    d = _dept(db, ai_suggestions=[{"solution_id": world["solution"].id, "reason": "주차면이 넓어요.", "confidence": "high", "material_ids": []}], ai_checked_at=datetime.now())
    html = _page(world["me"], f"/dept-opportunities/{d.id}")
    assert KEEP_AI in html and "출처 없음" in html and "unsourced" in html and ">이걸로</button>" in html and ">버리기<" in html
    assert _blue(html) == []


# ---- 사업 모델·신규 사업·사업 방향 ----

def test_open_task_with_the_nearest_date_comes_first(db, world):
    s = Strategy(title="공공부터", status="agreed", consensus="공공에 집중")
    db.add(s)
    db.commit()
    assert _say(src.for_strategy(db, world["hana"], s, next_step.for_strategies(db, world["hana"], [s]).get(s.id), T)) == ("과제 없음", "할 일을 과제로 나눠요", ["과제 만들기"])
    db.add_all([Initiative(title="나중 일", strategy_id=s.id), Initiative(title="먼저 일", strategy_id=s.id, due=T + timedelta(days=4), owner_user_id=world["hana"].id),
                Initiative(title="끝난 일", strategy_id=s.id, due=T - timedelta(days=9), status="done")])
    db.commit()
    db.expire_all()
    ns = src.for_strategy(db, world["hana"], s, next_step.for_strategies(db, world["hana"], [s]).get(s.id), T)
    assert _say(ns) == ("남은 과제 2건 · 1월 8일까지", "먼저 일", ["과제 보기", "과제 만들기"]) and ns.parts[1] == "담당 hana"
    late = src.for_strategy(db, world["hana"], s, ns, T + timedelta(days=6))
    assert late.tone == "warn" and late.when == "기한이 2일 지났어요 · 남은 과제 2건"


def test_the_task_button_is_not_repeated_in_the_card(db, world):
    s = Strategy(title="공공부터", status="draft")
    db.add(s)
    db.commit()
    html = _page(world["me"], f"/strategies/{s.id}")
    assert html.count(f'href="/initiatives/new?strategy_id={s.id}"') == 1


def test_new_business_choosing_has_no_big_button_and_keeps_the_ai_mark(db, world):
    idea = {"name": "임대형", "summary": "지붕을 빌려요", "solution_ids": [], "business_type": "", "target_customers": "학교", "revenue_model": "임대료", "need_ids": [], "rationale": "", "why_now": [], "used": False}
    b = BM(name="학교 지붕", kind="new", dev_stage="idea", ideas=[idea, {**idea, "name": "소유형"}])
    db.add(b)
    db.commit()
    html = _page(world["me"], f"/bms/{b.id}")
    assert "마음에 드는 초안을 골라요" in _text(_strip(html)) and _blue(html) == [] and html.count(">이 초안 쓰기</button>") == 2 and KEEP_AI in html


def test_new_business_stage_can_be_undone(db, world):
    b = BM(name="충전 구독", kind="new", dev_stage="idea", summary="달마다 받아요")
    db.add(b)
    db.commit()
    r = world["me"].post(f"/bms/{b.id}/stage", data={"stage": "review", "seen": "idea"}, follow_redirects=False)
    assert "prev=idea" in r.headers["location"]
    form = re.search(r'<form[^>]*class="stage-undo".*?</form>', _page(world["me"], r.headers["location"]), re.S).group(0)
    data = dict(re.findall(r'name="(\w+)" value="([^"]*)"', form))
    world["me"].post(f"/bms/{b.id}/stage", data=data)
    db.expire_all()
    assert b.dev_stage == "idea"


def test_business_model_counts_only_what_i_can_see(db, world):
    b = BM(name="성과배분형", kind="existing", summary="나눠 받아요")
    db.add(b)
    db.commit()
    _opp(db, world, by="sechan", name="비공개 건", bm_id=b.id)
    mine, theirs = _page(world["me"], f"/bms/{b.id}"), _page(world["other"], f"/bms/{b.id}")
    assert "아직 쓴 곳이 없어요" in _strip(mine) and "비공개 건" not in mine and "진행 중 영업기회" not in mine
    assert "영업기회 1건에서 쓰는 중" in _text(_strip(theirs))


# ---- 리서치 자료 ----

def test_unread_material_asks_to_open_the_source_first(db, world):
    s = _material(db, world["hana"], opened=False)
    html = _page(world["me"], f"/research/candidates/{s.id}")
    assert "원래 글을 열어 확인해요" in _text(_strip(html)) and _blue(html) == [("a", "https://news.example.test/1")] and "쓸 곳 고르기" in _strip(html)
    assert "본문 미확인" in _text(re.search(r"<h1.*?</h1>", html, re.S).group(0) + html.split("</h1>", 1)[1][:400])
    read = _material(db, world["hana"], opened=True)
    assert "이 자료를 쓸 곳에 붙여요" in _text(_strip(_page(world["me"], f"/research/candidates/{read.id}")))


def test_material_source_that_is_not_a_web_address_gets_no_button(db, world):
    s = _material(db, world["hana"], opened=False)
    rep = db.scalar(select(ResearchReport))
    rep.trends = [{**rep.trends[0], "sources": [{"title": "안내", "url": "javascript:alert(1)", "opened": False}]}]
    db.commit()
    html = _page(world["me"], f"/research/candidates/{s.id}")
    assert 'href="javascript:' not in html and "원래 글 열기" not in _strip(html)


# ---- 모두 ----

def test_each_detail_has_one_more_fold_and_plain_words(db, world):
    st, bm = Strategy(title="방향", status="draft"), BM(name="모델", kind="existing")
    db.add_all([st, bm])
    db.commit()
    for url in (f"/bids/{_bid(db).id}", f"/dept-opportunities/{_dept(db).id}", f"/strategies/{st.id}", f"/bms/{bm.id}", f"/research/candidates/{_material(db, world['hana'], True).id}"):
        html = _page(world["me"], url)
        assert html.count('id="more"') == 1 and html.count('id="h-key"') == 1 and "detail-look" in html, url
        rest = re.sub(r'<section class="card cowork".*?</section>', "", html, flags=re.S)  # AI 대화의 "보내기"는 app.css 가 보통 버튼으로 그린다
        assert len(_blue(rest)) <= 1, url
        ids = re.findall(r'\sid="([^"]+)"', html)
        assert len(ids) == len(set(ids)), (url, [i for i in ids if ids.count(i) > 1])


# ---- 팀 대화의 빈 화면 ----

def test_team_chat_empty_screens_say_what_to_do(app, db, world):
    html = _page(world["me"], "/team-chat")
    assert "아직 온 글이 없어요" in html and '<a class="button" href="/opportunities">영업기회 보기</a>' in html and "모두 읽음" not in html
    make_user(db, "noteam")
    alone = _page(_login(app, "noteam"), "/team-chat")
    main = re.search(r"<main.*?</main>", alone, re.S).group(0)
    assert main.count("소속 팀이 정해지면 팀 대화를 쓸 수 있어요") == 1 and "관리자에게 팀을 정해 달라고 해 주세요" in main and "<textarea" not in main and "영업기회 보기" not in main


# ---- 도움말 ----

def test_help_starts_with_a_question_and_hides_the_rest(app, db, world):
    html = _page(world["me"], "/help")
    main = re.search(r"<main.*?</main>", html, re.S).group(0)
    assert main.index("무엇이 궁금한가요?") < main.index('id="help-find"') < main.index("자주 묻는 다섯 가지") and _blue(html) == []
    assert re.findall(r'<details class="help-sec"><summary><h2 id="[^"]+">([^<]+)<', main) == ["일이 이어지는 차례", "말 뜻", "화면마다 도움말"]
    names = json.loads(re.search(r"data-names='([^']+)'", main).group(1))
    assert names["opportunities"] == ["sales", "영업기회"] and all(f'id="{at}"' in main for at, _name in names.values())
    assert "찾는 말이 없어요. 다른 말로 찾아 보세요." in main and "업셀링 후보 솔루션" not in main


def test_reading_these_pages_changes_nothing(db, world):
    d = _dept(db)
    before = (d.updated_at if hasattr(d, "updated_at") else None, len(db.scalars(select(DeptOppSolution)).all()))
    _page(world["me"], f"/dept-opportunities/{d.id}?undo_id=1&pick=1")
    db.expire_all()
    assert (d.updated_at if hasattr(d, "updated_at") else None, len(db.scalars(select(DeptOppSolution)).all())) == before


def test_linked_rows_do_not_show_template_line_breaks():
    """"이어진 것" 줄은 여러 상세가 같이 쓴다. 공통 `dd` 가 줄바꿈을 살려서, 틀의 줄바꿈이 빈 줄로 보이면 안 된다."""
    css = (Path(__file__).resolve().parent.parent / "app/static/app.css").read_text(encoding="utf-8")
    assert "\ndd { margin: 0; white-space: pre-wrap; }" in css and ".linked .ki-row > dd { white-space: normal; }" in css


def test_new_business_stage_path_keeps_stop_in_more(user_client, db):
    """신규 사업의 단계 길: 네 단계만 줄에 있고, "중단"은 "다른 단계로 바꾸기"에서 같은 주소로 보낸다."""
    b = BM(name="충전 구독", kind="new", dev_stage="review", summary="달마다 이용료")
    db.add(b)
    db.commit()
    html = _page(user_client, f"/bms/{b.id}")
    path, more = html[html.index('class="stage-path"'):html.index('class="dgrid')], html[html.index('id="more"'):]
    line, other = path.split("</ol>")[0], path.split('class="stage-other"')[1]
    assert line.count('<li class="step') == 4 and "중단" not in line and "<button" not in line
    assert f'action="/bms/{b.id}/stage"' in other and 'value="dropped"' in other and "다른 단계로" not in more
    r = user_client.post(f"/bms/{b.id}/stage", data={"stage": "dropped", "seen": "review"}, follow_redirects=False)
    db.refresh(b)
    assert r.status_code == 303 and b.dev_stage == "dropped"
