"""영업기회 상세의 새 모양 (2027-01-01): 지금 할 일의 큰 글과 버튼, 단계 길, 핵심 정보와 이어진 것, AI 글의 표시, "더 보기" 하나."""
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from app import opportunities as opps, opportunity_ai as oai, ui
from app.models import Activity, OpportunityStageChange, Proposal
from tests.test_next_step_screens import _blue, _opp, _strip, _text, world  # noqa: F401

T = date(2027, 1, 4)
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def this_day(monkeypatch):
    monkeypatch.setattr("app.routers.home.today", lambda: T)


def _page(w, o, q=""):
    r = w["me"].get(f"/opportunities/{o.id}{q}")
    assert r.status_code == 200
    return r.text


def _more(html):
    return html.split('id="more"', 1)[1]


def _insight(db, o, verified=False):
    a = Activity(kind="meeting", date=T, title="회의", raw_text="견적을 냈다")
    a.opportunities = [o]
    db.add(a)
    db.commit()
    sug = [{"id": 1, "kind": "check", "field": None, "item": "negotiating.terms", "value": None, "due": None, "evidence": "다른 말", "activity_id": a.id, "verified": verified, "state": "pending"},
           {"id": 2, "kind": "field", "field": "amount", "item": None, "value": 300_000_000, "due": None, "evidence": "견적을 냈다", "activity_id": a.id, "verified": verified, "state": "pending"}]
    ins = oai.save_insight(db, o, None, {"situation": "견적을 기다려요.", "risks": ["늦어질 수 있어요"], "next_actions": [], "outlook": ""}, sug, {})
    db.commit()
    return ins


# ---- 지금 할 일 ----

@pytest.mark.parametrize("kw,deck,when,big,labels", [
    ({"next_step": "견적 보내기", "next_step_due": T - timedelta(days=3)}, "deck", "3일 지났어요", "견적 보내기", ["끝내고 다음 할 일 적기", "날짜 바꾸기"]),
    ({"next_step": "견적 보내기", "next_step_due": T + timedelta(days=4)}, "deck", "다음 할 일 · 1월 8일까지", "견적 보내기", ["끝내고 다음 할 일 적기", "수주로 바꾸기"]),
    ({"next_step": "견적 보내기"}, "deck", "다음 할 일", "견적 보내기", ["끝내고 다음 할 일 적기", "수주로 바꾸기"]),
    ({"stage": "proposing"}, "outlined", "제안 중", "만들던 제안을 이어서 써요", ["제안 이어 하기", "할 일 적기"]),
    ({"expected_close": T + timedelta(days=25)}, "deck", "협상 중 · 결정될 날까지 25일", "결과가 나왔나요?", ["수주로 바꾸기", "할 일 적기"]),
    ({"expected_close": T - timedelta(days=3)}, "deck", "결정될 날이 3일 지났어요", "결과가 나왔나요?", ["수주로 바꾸기", "실패로 바꾸기"]),
    ({"stage": "discovery"}, None, "발굴", "고객에게 보일 제안을 만들어요", ["제안 만들기", "할 일 적기"]),
])
def test_the_big_words_and_buttons_of_each_state(db, world, kw, deck, when, big, labels):
    o = _opp(db, world, **{"next_step": "", "stage": "negotiating", **kw})
    if deck:
        db.add(Proposal(title="제안", customer_id=o.customer_id, opportunity_id=o.id, status=deck, created_by_id=o.owner_user_id))
        db.commit()
    html = _page(world, o)
    strip = _strip(html)
    head, text = (re.search(rf'<p class="{c}">(.*?)</p>', strip, re.S).group(1) for c in ("ns-head", "ns-text"))
    assert (_text(head), text) == (when, big)
    assert ('class="nextstep warn"' in strip) == ("지났어요" in when)  # 늦음은 느낌표(app.css `.nextstep.warn .ns-head`)와 글자로 말한다
    assert re.findall(r'class="button(?: primary)?"[^>]*>([^<]+)</(?:summary|a|button)>', strip.split('class="ns-acts"')[1])[0] == labels[0]
    assert labels[1] in strip and len(_blue(html)) == 1


@pytest.mark.parametrize("stage", ["lost", "hold"])
def test_a_stopped_one_has_no_strip_but_can_start_again(db, world, stage):
    o = _opp(db, world, stage=stage, next_step="", close_reason="price" if stage == "lost" else "")
    html = _page(world, o)
    assert _strip(html) == "" and _blue(html) == []
    line = re.search(r'<p class="stage-side-now">.*?</p>', html).group(0)
    assert _text(line) == {"lost": f"실패했어요 · 까닭: {opps.close_reason_label(o)} 다시 하려면 \"다른 단계로 바꾸기\"를 누르세요", "hold": "잠시 멈췄어요 다시 하려면 \"다른 단계로 바꾸기\"를 누르세요"}[stage]
    assert html.index("</header>") < html.index(line) < html.index('class="stage-path"')
    other = html.split('class="stage-other"')[1].split("</form>")[0]
    assert re.findall(r'name="stage" value="(\w+)"', other) == ["discovery", "proposing", "negotiating", *(["hold"] if stage == "lost" else [])] and "/close?to=won" in other  # 네 단계 모두 고를 수 있다
    assert 'class="stage-next"' not in html and "data-confirm-step" not in other.split('value="hold"')[0]  # 다음 칸이 없다. 다시 하는 것은 되묻지 않는다


# ---- 단계 길 ----

def test_the_path_says_done_now_and_when(db, world):
    o = _opp(db, world, stage="negotiating")
    for ch in list(o.stage_changes):
        db.delete(ch)
    db.add_all([OpportunityStageChange(opportunity_id=o.id, from_stage="", to_stage="discovery", changed_at=datetime(2026, 12, 2)),
                OpportunityStageChange(opportunity_id=o.id, from_stage="discovery", to_stage="negotiating", changed_at=datetime(2026, 12, 30))])
    db.commit()
    html = _page(world, o)
    path = html.split('class="stage-path"')[1].split("</ol>")[0]
    steps = re.findall(r'<li class="step([^"]*)"([^>]*)>(.*?)</li>', path, re.S)
    assert [c.strip() for c, _, _ in steps] == ["done", "skipped", "current", ""]
    assert ["✓" in t for _, _, t in steps] == [True, False, False, False]
    assert "26.12.2" in steps[0][2] and "건너뜀" in steps[1][2] and "26.12.30부터" in steps[2][2] and "step-note" not in steps[3][2]
    assert 'aria-current="step"' in steps[2][1] and "<button" not in path and "<a " not in path  # 단계 이름은 누르지 못하는 글 (7-10 다)
    assert html.split('class="stage-other"')[1].split("</form>")[0].count('name="seen" value="negotiating"') == 1 and "현재 단계: <strong>협상" in path  # 다른 화면에서 먼저 바뀌었으면 알리는 확인은 그대로
    assert "실패" not in path and "보류" not in path


def test_other_stages_and_delete_live_in_the_only_more(db, world):
    o = _opp(db, world)
    html = _page(world, o)
    assert html.count('id="more"') == 1 and "더 보기" not in html.split('class="page-header detail"')[1].split("</header>")[0]
    more = _more(html)
    side = html.split('class="stage-other"')[1].split("</section>")[0].split('class="dgrid"')[0]
    assert f'/opportunities/{o.id}/close?to=lost"' in side and 'value="hold"' in side and "data-confirm-step" in side and 'name="seen"' in side and "단계 설명" in side
    assert "다른 단계로" not in more and more.index("변경 이력") < more.index("기록 정보") < more.index(f"/opportunities/{o.id}/delete")
    assert "/delete" not in world["other"].get(f"/opportunities/{o.id}").text


def test_dates_of_another_year_are_short():
    assert ui.short_date(date(2026, 12, 30), T) == "26.12.30" and ui.short_date(date(2026, 3, 2), T) == "26.3.2" and ui.short_date(None, T) == ""


# ---- 핵심 정보, 이어진 것 ----

def test_the_three_key_values_show_even_when_empty(db, world):
    o = _opp(db, world, amount=None, expected_close=None, owner_user_id=None)
    info = _page(world, o).split('class="card key-info"')[1].split("</section>")[0]
    for name in ("amount", "expected_close", "owner_user_id"):
        row = info.split(f'data-row="{name}"')[1].split("</div>")[0]
        assert "안 적음" in row and f'href="/opportunities/{o.id}/edit#f-{name}"' in row
        assert f'id="f-{name}"' in world["me"].get(f"/opportunities/{o.id}/edit").text
    o.expected_close = T + timedelta(days=25)
    db.commit()
    assert "25일 뒤" in _page(world, o)


def test_contract_and_project_rows_wait_for_the_win(db, world):
    o = _opp(db, world)
    linked = lambda: _page(world, o).split('class="card linked"')[1].split("</section>")[0]  # noqa: E731
    assert 'data-link="contract"' not in linked() and 'data-link="project"' not in linked() and linked().count("아직 없음") == 2  # 수주한 뒤의 일은 그때 보인다
    o.stage = "won"
    db.commit()
    assert 'data-link="contract"' in linked() and 'data-link="project"' in linked() and linked().count("아직 없음") == 4


def _key(html):
    return dict(re.findall(r'data-row="(\w+)"><dt>.*?</dt><dd>(.*?)</dd>', html.split('class="card key-info"')[1].split("</section>")[0], re.S))


def test_a_won_one_shows_only_what_was_settled(db, world):
    """수주한 뒤에는 예상 값을 수주 금액이나 수주일로 보이지 않는다: 비었으면 비었다고 말하고 적는 칸으로 잇는다."""
    o = _opp(db, world, stage="won", amount=230_000_000, expected_close=T + timedelta(days=9))
    html = _page(world, o)
    row = _key(html)
    assert "amount" not in row and "expected_close" not in row and "예상 금액" not in html.split('class="card key-info"')[1].split("</section>")[0]
    assert all(_text(row[k]) == "안 적음 적기" and f'href="/opportunities/{o.id}/edit#win"' in row[k] for k in ("won_amount", "won_approved_on"))
    o.won_amount, o.won_approved_on = 250_000_000, T - timedelta(days=1)
    db.commit()
    row = _key(_page(world, o))
    assert (row["won_amount"], row["won_approved_on"]) == ("2억 5천만 원", "1월 3일")


def test_the_last_dot_is_ticked_when_the_wrap_up_is_done(db, world, monkeypatch):
    from types import SimpleNamespace

    o = _opp(db, world, stage="won")
    path = lambda: _page(world, o).split('class="stage-path"')[1].split("</form>")[0]  # noqa: E731
    assert "finished" not in path() and path().count("✓") + path().count("–<") == 3
    monkeypatch.setattr("app.next_step.won_state", lambda *a: [SimpleNamespace(code="contract", done=True, check=False, records=(), action=None, label="")])
    assert "current finished" in path() and path().count("✓") + path().count("–<") == 4


def test_other_contacts_are_only_the_ones_outside_this_opportunity(db, world):
    o = _opp(db, world)
    mine, other = (Activity(kind="call", date=T, title=t, raw_text="x", created_by_id=o.owner_user_id) for t in ("이 건의 통화", "다른 통화"))
    mine.customers, mine.opportunities = [o.customer], [o]
    db.add(mine)
    db.commit()
    assert "최근 접촉" not in _page(world, o)
    other.customers = [o.customer]
    db.add(other)
    db.commit()
    card = _more(_page(world, o)).split('id="contact-history"')[1].split("</section>")[0]
    assert "다른 통화" in card and "이 건의 통화" not in card


# ---- AI 글의 표시: 접혀 있어도 빠지지 않는다 ----

def test_unread_ai_words_are_marked_wherever_they_are(db, world):
    o = _opp(db, world, stage="negotiating")
    _insight(db, o)
    mark = "AI가 썼어요 · 활동 기록과 맞는지 보고 쓰세요"
    html = _page(world, o)
    assert mark in html.split('id="more"')[0] and mark not in _more(html)
    assert "<summary>AI 제안 2건 · 반영할지 골라 주세요</summary>" in html and html.count("ai-draft") == 2  # 점선은 요약 글과 제안 둘 다
    o.stage = "won"  # 끝난 건의 AI 글은 "더 보기" 안으로 간다
    db.commit()
    html = _page(world, o)
    assert mark not in html.split('id="more"')[0]
    box = _more(html).split('class="ai-draft"')[1].split("</section>")[0]
    assert mark in box and box.index(mark) < box.index("견적을 기다려요.") < box.index("늦어질 수 있어요")


@pytest.mark.parametrize("verified", [False, True])
def test_words_without_a_source_say_so(db, world, verified):
    o = _opp(db, world, stage="negotiating")
    _insight(db, o, verified)
    band = _page(world, o).split('id="ai-band"')[1].split("</section>")[0]
    sugs = band.split("</details>")[0]
    assert sugs.count('<a href="/activities/') == 2 and sugs.count("“") == 2  # 제안마다 근거가 된 글과 그 활동 기록 링크
    assert band.count("원문에서 근거를 찾지 못했어요") == (0 if verified else 2) == band.count('class="unsourced"') == band.count("no-src")


def test_the_big_words_end_without_a_period_and_are_never_cut_by_a_name(db, world):
    from app.next_step import NextStep, Say

    def parts(code, text):
        return NextStep(code, text, "", "/").parts
    both = Say("계약서를 올려요.", "AI가 기본 항목을 채워요.")
    assert parts("won_left", both) == ("계약서를 올려요", "AI가 기본 항목을 채워요.") and both == "계약서를 올려요. AI가 기본 항목을 채워요."  # 한 줄로 쓰는 곳은 이은 글 그대로
    assert parts("proposal", "고객에게 보일 제안을 만들어요.") == ("고객에게 보일 제안을 만들어요", "")
    assert parts("negotiating", "결과가 나왔나요?") == ("결과가 나왔나요?", "")
    assert parts("mine", "견적을 보내요. 전화도 해요.") == ("견적을 보내요. 전화도 해요.", "")  # 사람이 쓴 할 일은 그대로


def test_a_name_with_a_sentence_in_it_stays_in_one_piece(db, world):
    o = _opp(db, world, name="좋아요. 가자", next_step="")
    a = Activity(kind="meeting", date=T, title="회의", raw_text="견적을 냈다", created_by_id=o.owner_user_id)
    a.customers = [o.customer]
    db.add(a)
    db.commit()
    strip = _strip(world["me"].get(f"/activities/{a.id}").text)
    assert '<p class="ns-text">이 기록을 &#34;좋아요. 가자&#34;에 붙여요</p>' in strip and '<p class="ns-note">영업기회에서 함께 보여요.</p>' in strip


def test_the_line_runs_through_the_middle_of_the_dots():
    """테두리를 폭 안에 넣어야 동그라미가 19px 이고, 8px 아래에서 시작하는 3px 선이 그 가운데를 지난다 (제안의 단계 길은 22px 와 10px)."""
    css = (ROOT / "app/static/app.css").read_text(encoding="utf-8")
    dot = re.search(r"\.stagebar \.steps \.step::before \{([^}]*)\}", css).group(1)
    line = re.search(r"\.stagebar \.steps \.step::after \{([^}]*)\}", css).group(1)
    assert "box-sizing: border-box" in dot
    size, top, thick = (float(re.search(rf"(?<![-\w]){k}: ([\d.]+)px", v).group(1)) for k, v in (("width", dot), ("top", line), ("height", line)))
    assert abs(top + thick / 2 - size / 2) <= 0.5


def test_failed_analysis_is_one_line_and_opens_nothing(db, world):
    from app.models import AIJob

    o = _opp(db, world, next_step="견적 보내기")
    db.add(AIJob(kind=oai.REVIEW_KIND, input={"opportunity_id": o.id}, status="failed", error_kind="auth", error="x", finished_at=datetime.now()))
    db.commit()
    html = _page(world, o)
    brief = html.split('id="brief"', 1)[1].split("</section>", 1)[0]
    assert brief.count('role="alert"') == 1 and "AI가 분석하지 못했어요." in brief and ">다시 하기</button>" in brief
    assert "아직 분석이 없어요" not in brief and 'id="more" open' not in html


def test_skipped_stage_is_grey_and_says_so(db, world):
    o = _opp(db, world, stage="negotiating")
    db.add(OpportunityStageChange(opportunity_id=o.id, from_stage="discovery", to_stage="negotiating"))
    db.commit()
    path = _page(world, o).split('class="stage-path', 1)[1].split("</ol>", 1)[0]
    assert "건너뜀" in path and "–" in path
    css = (ROOT / "app/static/app.css").read_text(encoding="utf-8")
    assert ".stage-path .step.skipped > .sp-dot { color: var(--ink-3); }" in css
    assert ".detail-look .stage-path .step.skipped .step-note { display: block; }" in css  # 휴대폰에서도 말한다


def test_finished_work_keeps_its_name_when_someone_else_saved_first(db, world):
    from tests.test_next_step_screens import _fields

    o = _opp(db, world, next_step="견적 보내기")
    me, url = world["me"], f"/opportunities/{o.id}"
    form = re.search(r'<details class="ns-form" id="ns-done".*?</details>', me.get(f"{url}?do=done").text, re.S).group(0)
    f = _fields(form, f"{url}/next-step")
    assert f["was"] == ["견적 보내기"]
    other = _fields(re.search(r'<details class="ns-form" id="ns-due".*?</details>', me.get(f"{url}?do=due").text, re.S).group(0), f"{url}/next-step")
    assert me.post(f"{url}/next-step", data={**other, "next_step": "현장 방문", "next_step_due": "2099-03-02"}, follow_redirects=False).status_code == 303
    r = me.post(f"{url}/next-step", data={**f, "next_step": "계약서 보내기"})
    db.refresh(o)
    was = re.search(r'<p class="ns-hint ns-was">.*?</p>', r.text, re.S).group(0)
    assert r.status_code == 409 and o.next_step == "현장 방문"
    assert "끝낼 일: 견적 보내기" in was and "그 사이 할 일이 바뀌었어요:</b> 현장 방문" in was


def test_what_was_taken_off_the_screen_is_still_one_fold_away(db, world):
    """규칙 7-9: 고객 줄, 사업방식, 안 적은 칸, 제안 만들기, 확인 항목의 셈은 핵심 정보에서 빼되 갈 곳은 남긴다."""
    o = _opp(db, world, next_step="견적 보내기", business_types="lease")
    html = _page(world, o)
    key, more = html.split('class="card key-info"')[1].split("</section>")[0], _more(html)
    assert "사업방식" not in key and "아직 안 적은 것: " not in key and f'href="/customers/{o.customer_id}"' not in key
    assert f'href="/customers/{o.customer_id}"' in html.split('class="breadcrumb"')[1].split("</nav>")[0]  # 고객은 경로에서 간다
    assert 'data-row="business_types"' in more and "아직 안 적은 것: " in more
    assert html.count(f'href="/proposals/new?customer_id={o.customer_id}&amp;opportunity_id={o.id}"') == 1  # 지우지 않고 한 곳에만
    summary = _text(more.split("</summary>")[0])
    assert "확인 항목" in summary and "0/" not in summary and "지우기" in summary
