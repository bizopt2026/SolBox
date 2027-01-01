"""본부 영업기회 대시보드: 숫자·먼저 볼 건·링크 일관성."""
import re
from datetime import date, datetime, timedelta
from urllib.parse import parse_qsl, urlsplit

import pytest
from sqlalchemy import event, select

from app import dept_opp_stats, notices
from app.dept_opps import ListParams, list_query
from app.models import Activity, DeptOppSolution, DeptOpportunity, DeptOpportunityImport, Solution

TODAY = date(2026, 12, 2)
T0 = datetime(2026, 12, 1, 9, 0)
EOK = 100_000_000


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    monkeypatch.setattr("app.routers.dept_opportunities._today", lambda: TODAY)


def _add(db, code, **kw):
    kw.setdefault("first_seen_at", T0)
    d = DeptOpportunity(code=code, name=f"건 {code}", last_seen_at=T0, **kw)
    db.add(d)
    db.flush()
    return d


def _seed(db):
    """영업중 7건 + 제외돼야 하는 2건 (수주완료·엑셀에서 빠진 건)."""
    s1, s2, s3, s4 = (Solution(name=n, stage=st) for n, st in (("관제", "box"), ("보안", "box"), ("안 붙은", "box"), ("보류됨", "hold")))
    db.add_all([s1, s2, s3, s4])
    db.add(DeptOpportunityImport(created_at=T0, filename="a.xlsx", total=9, created=6, updated=2, removed=1, skipped=3))
    a = _add(db, "A", dept="NW", category="무선", amount=20 * EOK, expected_date=TODAY + timedelta(days=30))
    b = _add(db, "B", dept="NW", category="무선", amount=5 * EOK, expected_date=date(2027, 1, 15), review_status="candidate")
    c = _add(db, "C", dept="B2B", category="B2B(본사)", amount=12 * EOK, expected_date=TODAY + timedelta(days=89), ai_suggestions=[{"solution_id": s1.id}])
    _add(db, "D", dept="B2B", category="B2B(본사)", amount=11 * EOK, expected_date=TODAY + timedelta(days=92))
    _add(db, "E", dept="MEP", category="MEP", amount=9 * EOK, expected_date=TODAY + timedelta(days=10))
    f = _add(db, "F", dept="NW", category="유선", amount=3 * EOK, review_status="skip")
    i = _add(db, "I", dept="NW", category="무선", amount=1 * EOK, expected_date=date(2026, 11, 1), first_seen_at=T0 - timedelta(days=7))
    _add(db, "G", dept="NW", category="무선", amount=50 * EOK, status_bucket="won", expected_date=TODAY + timedelta(days=5))
    _add(db, "H", dept="NW", category="무선", amount=40 * EOK, active=False, expected_date=TODAY + timedelta(days=5))
    db.add_all([
        DeptOppSolution(dept_opportunity_id=b.id, solution_id=s1.id), DeptOppSolution(dept_opportunity_id=b.id, solution_id=s2.id),
        DeptOppSolution(dept_opportunity_id=f.id, solution_id=s1.id),
    ])
    act = Activity(title="미팅", raw_text="메모", date=TODAY)
    act.dept_opportunities.append(i)
    db.add(act)
    db.commit()
    return a, c


def test_tiles_and_matrix_numbers(db):
    _seed(db)
    d = dept_opp_stats.dashboard(db, TODAY)
    t = d.tiles
    assert (t.open.count, t.open.amount) == (7, 61 * EOK)
    assert (t.new.count, t.new.amount) == (6, 60 * EOK)
    assert (t.unreviewed.count, t.unreviewed.amount, t.ai_waiting.count) == (5, 53 * EOK, 1)
    assert (t.candidate.count, t.candidate.amount, t.candidate_solutions) == (2, 8 * EOK, 2)
    assert t.with_activity.count == 1
    m = d.matrix
    assert m.categories == ["무선", "유선", "B2B(본사)", "MEP"] and m.depts == ["NW", "B2B", "MEP"]
    c = m.cells[("무선", "NW")]
    assert (c.count, c.amount, c.candidates) == (3, 26 * EOK, 1)
    assert (m.cells[("유선", "NW")].count, m.cells[("유선", "NW")].candidates) == (1, 1)
    assert (m.cells[("B2B(본사)", "B2B")].count, m.cells[("B2B(본사)", "B2B")].amount) == (2, 23 * EOK)
    assert m.row_totals["무선"].count == 3 and m.col_totals["NW"].count == 4 and m.total.count == 7
    assert [(b.name, b.count, b.amount) for b in d.by_solution] == [("관제", 2, 8 * EOK), ("보안", 1, 5 * EOK)]
    assert d.by_solution[0].pct == 100 and d.by_solution[1].pct == round(5 * 100 / 8)
    assert d.unattached_solutions == 1  # 보류된 솔루션은 세지 않는다
    assert [(x.key, x.count, x.amount) for x in d.months] == [
        ("2026-12", 1, 9 * EOK), ("2027-01", 2, 25 * EOK), ("2027-02", 0, 0), ("2027-03", 2, 23 * EOK), ("2027-04", 0, 0), ("2027-05", 0, 0)]
    assert (d.no_date.count, d.no_date.amount) == (1, 3 * EOK) and (d.late.count, d.late.amount) == (1, 1 * EOK)
    assert (d.new_big.total.count, [p.name for p in d.new_big.picks]) == (6, ["건 A", "건 C", "건 D"])
    assert (d.ai_waiting.total.count, [p.name for p in d.ai_waiting.picks]) == (1, ["건 C"])


def test_closing_window(db):
    a, c = _seed(db)
    d = dept_opp_stats.dashboard(db, TODAY)
    # A(30일 뒤 20억)·C(89일 뒤 12억)만: D 는 92일 뒤, E 는 9억, B 는 후보 있음
    assert [p.name for p in d.closing_big.picks] == ["건 A", "건 C"]
    assert (d.closing_big.total.count, d.closing_big.total.amount) == (2, 32 * EOK)
    assert d.closing_big.picks[0].url == f"/dept-opportunities/{a.id}"


def _total(client, url):
    r = client.get(url)
    assert r.status_code == 200, url
    found = re.search(r'<span class="count">(?:검색 결과 )?(\d+)건', r.text) or re.search(r'aria-current="page">[^<]* <b>(\d+)</b>', r.text)  # 조건이 없으면 건수는 고른 상태 칩에
    return int(found.group(1))


def test_links_filter_consistent(user_client, db):
    _seed(db)
    d = dept_opp_stats.dashboard(db, TODAY)
    t = d.tiles
    items = [t.open, t.new, t.unreviewed, t.ai_waiting, t.candidate, t.with_activity, d.closing_big.total, d.new_big.total, d.ai_waiting.total,
             d.no_date, d.late, d.matrix.total, *d.matrix.cells.values(), *d.matrix.row_totals.values(), *d.matrix.col_totals.values()]
    items += [*d.by_solution, *d.months]
    checked = 0
    for it in items:
        url = getattr(it, "url", None)
        if url is None:
            continue
        n = it.count
        assert _total(user_client, url) == n, url
        params = ListParams.from_query(dict(parse_qsl(urlsplit(url).query)))
        assert len(db.scalars(list_query(db, params, TODAY)).all()) == n, url
        checked += 1
    assert checked >= 25
    # 대시보드 화면에 있는 목록 주소는 모두 위에서 확인한 주소다
    page = user_client.get("/dept-opportunities").text
    known = {getattr(i, "url", None) for i in items}
    hrefs = {h.replace("&amp;", "&") for h in re.findall(r'href="(/dept-opportunities/list[^"]*)"', page)}
    assert hrefs and hrefs <= known | {"/dept-opportunities/list"}, hrefs - known


def test_dashboard_page(user_client, admin_client, db):
    _seed(db)
    r = user_client.get("/dept-opportunities")
    assert r.status_code == 200
    for text in ("영업중", "먼저 볼 건", "솔루션마다 함께 제안할 건", "아직 어느 건에도 후보로 붙지 않은 솔루션 1개", "사업분류", "예상수주일 없음", "지난 날짜", "새 6", "dept-briefing"):
        assert text in r.text, text
    assert 'href="/dept-opportunities/import"' not in r.text and 'href="/dept-opportunities/import"' in admin_client.get("/dept-opportunities").text
    assert "엑셀을 가져왔어요." in user_client.get(notices.with_notice("/dept-opportunities", "dept_import.done")).text
    assert user_client.get("/dept-opportunities?imp=999").status_code == 200 and user_client.get("/dept-opportunities?imp=x").status_code == 200


def test_what_to_look_at_comes_first(user_client, db):
    _seed(db)
    page = user_client.get("/dept-opportunities").text
    at = [page.index(x) for x in ('id="dept-first"', "dept-tiles", 'id="dept-sol"', 'id="dept-briefing"', 'id="dept-matrix"')]
    assert at == sorted(at) and page.count('id="dept-first"') == 1 and "먼저 볼 건이 없어요" not in page


def test_first_list_is_short_unreviewed_and_says_why(user_client, admin_client, db):
    """첫 화면은 먼저 볼 건 하나 (2027-01-01): 검토한 건은 빼고, 한 건은 한 번만, 까닭은 모두, 파란 버튼은 첫 줄 하나."""
    a, c = _seed(db)
    d = dept_opp_stats.dashboard(db, TODAY)
    assert [(f.pick.name, f.why) for f in d.first] == [
        ("건 A", ["곧 마감", "새로 온 건"]), ("건 C", ["3개월 안 마감", "새로 온 건", "AI 추천 있음"]), ("건 D", ["새로 온 건"]), ("건 E", ["새로 온 건"])]
    page = admin_client.get("/dept-opportunities").text
    main = page[page.index('<main id="main"'):]
    assert re.findall(r'class="button small primary" href="([^"]+)"', main) == [f"/dept-opportunities/{a.id}"] and 'class="button primary"' not in main
    top = main[main.index('id="dept-first"'):main.index("</section>")]
    assert "곧 마감 · 새로 온 건" in top and top.count("곧 마감") == 1 and "3개월 안 마감 · 새로 온 건" in top and "3개월 안에 마감하는 큰 건" in top and "이번에 새로 온 건 6건" in top and "검토 안 한 건 5건 모두 보기" in top
    for i in range(9):
        _add(db, f"Z{i}", amount=EOK, expected_date=TODAY + timedelta(days=9))
    db.commit()
    assert len(dept_opp_stats.dashboard(db, TODAY).first) == dept_opp_stats.FIRST_SHOWN


def test_numbers_and_briefing_are_folded(user_client, db):
    _seed(db)
    page = user_client.get("/dept-opportunities").text
    folds = dict(re.findall(r'<details class="formsec more-fold dept-fold" id="(\w+)"([^>]*)>', page))
    assert set(folds) == {"briefing", "numbers", "matrix"} and all(" open" not in x for x in folds.values())
    assert page.index('id="numbers"') < page.index("dept-tiles") and "바뀜 2 · 빠짐 1 · 건너뜀 3" in page[page.index('id="numbers"'):]
    imp = db.scalar(select(DeptOpportunityImport))
    assert ' id="briefing" open>' in user_client.get(f"/dept-opportunities?imp={imp.id}").text  # 브리핑을 보러 온 주소


def test_nothing_to_look_at_is_one_line(user_client, db):
    _seed(db)
    for d in db.scalars(select(DeptOpportunity)):  # 모두 살펴봤고 새로 온 것도 아니다
        d.review_status, d.first_seen_at, d.ai_suggestions = "skip", datetime(2020, 1, 1), []
    db.commit()
    page = user_client.get("/dept-opportunities").text
    assert "지금 먼저 볼 건이 없어요." in page and page.count("해당하는 건이 없어요.") == 0 and '<ul class="dept-first">' not in page


def test_new_list_filters(user_client, db):
    _seed(db)
    assert _total(user_client, "/dept-opportunities/list?cand=1") == 2
    assert _total(user_client, "/dept-opportunities/list?act=1") == 1
    assert _total(user_client, "/dept-opportunities/list?closing=1") == 4  # A·C·E + B(후보 있음도 3개월 안)
    assert _total(user_client, "/dept-opportunities/list?closing=1&review=unreviewed&amt=big") == 2


def test_dashboard_query_count_constant(user_client, db, app):
    _seed(db)

    def count():
        n = []
        hook = lambda *a: n.append(1)  # noqa: E731
        event.listen(app.state.engine, "before_cursor_execute", hook)
        try:
            assert user_client.get("/dept-opportunities").status_code == 200
        finally:
            event.remove(app.state.engine, "before_cursor_execute", hook)
        return len(n)

    few = count()
    sol = db.query(Solution).first()
    for k in range(150):
        d = _add(db, f"K{k}", dept="NW" if k % 2 else "B2B", category=f"분류{k % 7}", amount=k * EOK // 10, expected_date=TODAY + timedelta(days=k * 3), ai_suggestions=[{"solution_id": sol.id}] if k % 3 else [])
        if k % 4 == 0:
            db.add(DeptOppSolution(dept_opportunity_id=d.id, solution_id=sol.id))
    db.commit()
    assert count() == few


def test_empty_state(user_client, admin_client):
    r = user_client.get("/dept-opportunities")
    assert r.status_code == 200 and "아직 가져온 본부 영업기회가 없어요" in r.text and 'href="/dept-opportunities/import"' not in r.text
    assert 'href="/dept-opportunities/import"' in admin_client.get("/dept-opportunities").text
