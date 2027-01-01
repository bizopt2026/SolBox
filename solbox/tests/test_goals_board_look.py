"""영업기회 분석과 보드의 새 모양 (모양 규칙 7-6, 2027-01-01): 지금과 지난 기간, 먼저 볼 건, 첫 줄 문장, 휴대폰의 한 단계씩. 이름은 모두 지어낸 것이다."""
import re
from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app import ontology, pipeline_stats as ps, ui
from app.models import Customer, Opportunity, Team, User

TODAY = date.today()


def _me(db):
    return db.scalar(select(User).where(User.username == "kim"))


def _add(db, *rows, **kw):
    c = Customer(name="한빛물류")
    db.add(c)
    db.flush()
    made = [Opportunity(**({"customer_id": c.id, "stage": "proposing", "owner_user_id": _me(db).id} | kw | r)) for r in rows]
    db.add_all(made)
    db.commit()
    return made


# ---- 첫 줄 문장 ----

def _stats(months=(), won=0, stages=(), won_why=(), lost_why=()):
    return {"months": [{"label": n, "won_amount": v} for n, v in months], "tiles": {"won": won},
            "stages": [{"stage": c, "name": ontology.OPPORTUNITY_STAGES[c], "avg": a, "n": n} for c, a, n in stages], "reasons": {"won": list(won_why), "lost": list(lost_why)}}


def _now(*months):
    return {"months": [{"label": n, "amount": v, "n": k} for n, v, k in months]}


def test_first_line_names_the_one_biggest_value():
    got = ps.readings(_stats([("5월", 180_000_000), ("6월", 300_000_000)], 3, [("discovery", 21.0, 5), ("proposing", 33.6, 4)], [("관계·신뢰", 3), ("가격", 1)], [("예산 없음", 2), ("가격", 1)]),
                      _now(("1월", 100_000_000, 1), ("3월", 400_000_000, 2)))
    assert got["won"] == {"at": 1, "say": "6월이 3억 원으로 가장 많아요."} and got["close"] == {"at": 1, "say": "3월이 4억 원으로 가장 많아요."}
    assert got["stage"] == {"at": "proposing", "say": "제안 중에 가장 오래 머물러요. 평균 34일이에요."}
    assert got["reason"] == {"at": 0, "say": "이긴 까닭은 관계·신뢰가, 진 까닭은 예산 없음이 가장 많아요."}


@pytest.mark.parametrize("stats, now", [
    (_stats([("5월", 1), ("6월", 2)], 2, [("discovery", 9.0, 2), ("proposing", 20.0, 2)], [("가격", 2)], [("가격", 1)]), _now(("1월", 5, 1), ("2월", 9, 1))),  # 셋보다 적다
    (_stats([("5월", 7), ("6월", 7)], 4, [("discovery", 20.2, 5), ("proposing", 19.8, 5)], [("가격", 2), ("품질", 2)], [("까닭 없음", 5), ("가격", 1)]), _now(("1월", 9, 2), ("2월", 9, 2))),  # 가장 큰 값이 둘, 까닭을 모름
    (_stats([("5월", 0)], 5), _now(("1월", 0, 5))),  # 금액이 없다
])
def test_few_or_tied_values_say_nothing(stats, now):
    assert all(r == {"at": None, "say": ""} for r in ps.readings(stats, now).values())


# ---- 분석 ----

def test_first_to_look_at_mixes_late_and_quiet_once_each(user_client, db):
    _add(db, {"name": "늦은 건", "next_step": "견적 보내기", "next_step_due": TODAY - timedelta(days=3)}, {"name": "더 늦은 건", "next_step": "전화", "next_step_due": TODAY - timedelta(days=9)},
         {"name": "괜찮은 건", "next_step": "방문", "next_step_due": TODAY + timedelta(days=3)})
    quiet, both = _add(db, {"name": "조용한 건", "next_step": "방문", "next_step_due": TODAY + timedelta(days=3)}, {"name": "늦고 조용한 건", "next_step": "회신", "next_step_due": TODAY - timedelta(days=1)})
    for o in (quiet, both):
        o.created_at = o.created_at - timedelta(days=40)
    db.commit()
    page = user_client.get("/opportunities/analysis").text
    rows = re.findall(r"<li><b class=\"([\w-]+)\">(.*?)</b><span><a [^>]*>(.*?)</a><small>(.*?)</small>", page)
    assert rows == [("late-text", "9일 지남", "더 늦은 건", "전화"), ("late-text", "3일 지남", "늦은 건", "견적 보내기"), ("late-text", "1일 지남", "늦고 조용한 건", "회신"), ("warn-text", "40일째", "조용한 건", "연락이 없어요")]
    assert 'class="button primary"' not in page.split('id="main"')[1]  # 보는 화면이라 큰 파란 버튼이 없다


def test_numbers_open_the_same_count_or_are_plain_text(admin_client, user_client, db):
    """위 숫자를 누르면 그 단계의 표. 표에서 그 팀만 볼 수 없으면 (다른 팀을 골랐으면) 글로만 보인다."""
    a, b = Team(name="영업1팀"), Team(name="영업2팀")
    db.add_all([a, b])
    db.flush()
    admin = db.scalar(select(User).where(User.role == "admin"))
    admin.team_id, _me(db).team_id = a.id, b.id
    db.commit()
    _add(db, {"name": "우리 건", "owner_user_id": admin.id}, {"name": "다른 팀 건"}, {"name": "다른 팀 둘째"})

    def cells(q):
        part = admin_client.get("/opportunities/analysis" + q).text.split('class="count-pick"')[1].split("</div>")[0]
        return re.findall(r'<(a|span)(?: href="([^"]+)")? class="cp-cell[^"]*"><span class="cp-name">(.*?)</span> <b>(\d+)건', part)

    for q, n in (("", 3), (f"?team={a.id}", 1)):
        tag, href, name, count = cells(q)[2]
        assert (tag, name, int(count)) == ("a", "제안 중", n)
        assert f'aria-current="page"><span class="cp-name">제안 중</span> <b>{n}건</b>' in admin_client.get(href.replace("&amp;", "&")).text
    assert [c[0] for c in cells(f"?team={b.id}")] == ["span"] * 4 and cells(f"?team={b.id}")[0][3] == "2"


def test_empty_analysis_says_one_line_and_points_to_the_next_act(user_client):
    main = user_client.get("/opportunities/analysis").text.split('id="main"')[1]
    assert "진행 중인 영업기회가 없어요." in main and 'href="/opportunities/new">영업기회 만들기</a>' in main and "이 기간에 닫힌" in main
    assert "stat-tiles" not in main and "<svg" not in main and "pipeline-ai" not in main


def test_month_chart_has_a_narrow_twin_with_fewer_names():
    months = [{"label": f"26년 {i}월", "won": 1, "lost": 0, "won_amount": i * 30_000_000} for i in range(1, 13)]
    wide, narrow = ps.month_chart(months), ps.month_chart(months, width=340, height=230)
    assert [b["label"] for b in wide["bars"]] == [f"{i}월" for i in range(1, 13)] and [b["label"] for b in narrow["bars"]].count("") == 6
    assert narrow["bars"][-1]["label"] == "12월" and wide["bars"][4]["value"] == "1.5" and wide["bars"][4]["title"].startswith("26년 5월 수주 1억 5천만 원 ·")
    assert ps.month_chart(months[:3])["bars"][0]["value"] == "3천만 원"  # 달이 적으면 단위까지


# ---- 보드 ----

def _card(page, o):
    return re.search(rf'<article class="kcard"[^>]*data-id="{o.id}".*?</article>', page, re.S).group(0)


def test_card_holds_five_things_and_says_trouble_in_words(user_client, db):
    late, quiet, past = _add(db, {"name": "늦은 건", "next_step": "견적 보내기", "next_step_due": TODAY - timedelta(days=2), "amount": 300_000_000}, {"name": "조용한 건"}, {"name": "날짜 지난 건", "next_step": "방문", "expected_close": TODAY - timedelta(days=4)})
    quiet.created_at = quiet.created_at - timedelta(days=32)
    db.commit()
    page = user_client.get("/opportunities?view=board").text
    card = _card(page, late)
    assert "견적 보내기" in card and '<span class="num due overdue">2일 지남</span>' in card and "한빛물류" in card and "<b class=\"num\">3억 원</b>" in card and "badge" not in card and "kcard-tell" not in card
    assert '<span class="warn-text">32일째 연락 없음</span>' in _card(page, quiet) and f'href="/opportunities/{quiet.id}?do=next#next-step"' in _card(page, quiet)
    assert "결정될 날 지남" in _card(page, past)  # "챙겨야 할 건"에 드는 까닭은 카드에도 적는다


def test_phone_opens_one_stage_and_stays_where_the_card_was(user_client, db):
    o, _ = _add(db, {"name": "옮길 건", "stage": "proposing"}, {"name": "협상 건", "stage": "negotiating"})
    opened = lambda url: re.findall(r'name="board-stage" value="(\w+)" checked', user_client.get(url).text)  # noqa: E731
    assert opened("/opportunities?view=board") == ["proposing"]  # 카드가 있는 첫 단계
    r = user_client.post(f"/opportunities/{o.id}/stage", data={"stage": "negotiating", "back": "board", "qs": "", "seen": "proposing"}, follow_redirects=False)
    assert opened(r.headers["location"]) == ["proposing"]  # 방금 옮긴 카드가 있던 단계
    o.stage = "hold"
    db.commit()
    assert opened(f"/opportunities?view=board&undo_id={o.id}&prev=hold") == ["negotiating"]


def test_board_without_cards_shows_the_way(user_client, db):
    page = user_client.get("/opportunities?view=board").text
    assert "data-board" not in page and "아직 영업기회가 없어요" in page and 'href="/opportunities/new"' in page
    _add(db, {"name": "가 건"})
    page = user_client.get("/opportunities?view=board&q=없는말").text
    assert "조건에 맞는 항목이 없어요." in page and 'href="/opportunities?view=board">조건 지우기' in page
    assert ">급한 순<" not in user_client.get("/opportunities?view=board").text  # 보드는 순서가 정해져 있어 고를 정렬이 없다


def test_analysis_tables_name_their_cells_and_ai_says_what_to_check(user_client, db):
    """휴대폰에서 접히는 숫자 표는 칸마다 이름을 들고 있고, AI 해석은 어느 기간의 숫자인지 화면의 날짜 모양으로 적는다."""
    import json

    from app.ai import pipeline_tasks
    from app.models import AIJob

    o, = _add(db, {"name": "이긴 건", "stage": "won"})
    db.add(AIJob(kind=pipeline_tasks.JOB_KIND, status="done", input={"period": "90d", "team": ""}, result=json.dumps({"summary": "요약", "start": "2026-01-05", "end": "2026-04-04"})))
    db.commit()
    page = user_client.get("/opportunities/analysis?period=90d").text
    draft = page.split('class="ai-draft"', 1)[1].split("</section>", 1)[0]
    assert "AI가 썼어요 · 숫자와 맞는지 보고 쓰세요" in draft and "2026-01-05" not in draft and f"{ui.short_date(date(2026, 1, 5), TODAY)} ~ {ui.short_date(date(2026, 4, 4), TODAY)} 숫자만 썼어요" in draft
    for table in re.findall(r'<table class="list-table[^"]*label-table".*?</table>', page, re.S):
        assert all("data-l=" in td for td in re.findall(r'<td class="num"[^>]*>', table))


def test_the_analysis_says_which_won_amounts_are_still_guesses(user_client, db):
    """수주 금액을 적은 건은 그 금액으로, 비어 있는 건은 예상 금액으로 더하고 몇 건인지 숫자 칸·그림·표가 말한다."""
    a, b = _add(db, {"name": "적은 건", "stage": "won", "amount": 900_000_000}, {"name": "빈 건", "stage": "won", "amount": 200_000_000})
    a.won_amount = 300_000_000
    db.commit()
    page = user_client.get("/opportunities/analysis?period=90d").text
    tile = page.split('class="stat-tiles past-tiles"')[1].split("</div>")[0]
    assert "5억 원 · 1건은 예상 금액" in tile and 'id="won-guess"' in page and "아직 적지 않은 1건은 예상 금액으로 더했어요" in page
    assert '<small class="muted">1건은 예상 금액</small>' in page.split("표로 보기")[1].split("</table>")[0]
    b.won_amount = 250_000_000
    db.commit()
    page = user_client.get("/opportunities/analysis?period=90d").text
    assert "5억 5천만 원" in page and "건은 예상 금액" not in page
