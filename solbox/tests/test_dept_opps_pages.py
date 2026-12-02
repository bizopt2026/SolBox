"""사업부 영업기회 가져오기 화면·목록."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import event, func, select

from app import dept_opps
from app.dept_opps import ListParams, list_query
from app.models import DeptOppSolution, DeptOpportunity, DeptOpportunityImport, Solution
from tests.test_dept_opps_import import make_xlsx, row

T0 = datetime(2026, 12, 1, 9, 0)


def _upload(client, path, name="영업기회.xlsx", tok="t1"):
    with open(path, "rb") as f:
        return client.post("/dept-opportunities/import", files={"file": (name, f, "application/octet-stream")}, data={"_tok": tok}, follow_redirects=False)


def _add(db, code, name="건", **kw):
    d = DeptOpportunity(code=code, name=name, first_seen_at=T0, last_seen_at=T0, **kw)
    db.add(d)
    db.flush()
    return d


def _names(client, qs=""):
    r = client.get("/dept-opportunities/list" + qs)
    assert r.status_code == 200
    return r.text


def test_import_admin_only(user_client, admin_client, db, tmp_path):
    p = make_xlsx(tmp_path / "a.xlsx", [row("A"), row("B", status="수주완료"), row("C")])
    assert _upload(user_client, p).status_code == 403
    assert user_client.get("/dept-opportunities/import").status_code == 403
    assert db.scalar(select(func.count()).select_from(DeptOpportunity)) == 0
    r = _upload(admin_client, p)
    assert r.status_code == 303 and r.headers["location"].startswith("/dept-opportunities?notice=dept_import.done")
    imp = db.scalar(select(DeptOpportunityImport))
    assert (imp.created, imp.total, imp.filename) == (3, 3, "영업기회.xlsx")
    saved = list((admin_client.app.state.settings.uploads_dir / "dept_opportunities").iterdir())
    assert [f.name for f in saved] == [f"{imp.id}_영업기회.xlsx"]
    page = admin_client.get("/dept-opportunities/import").text
    assert "영업기회.xlsx" in page and "새 3" in page
    assert "가져오기" in admin_client.get("/dept-opportunities/list").text
    assert 'href="/dept-opportunities/import"' not in _names(user_client)


def test_import_bad_file_shows_error(admin_client, db, tmp_path):
    bad = make_xlsx(tmp_path / "x.xlsx", [["a", "b"]], ["이름", "값"])
    r = _upload(admin_client, bad)
    assert r.status_code == 400 and "이 파일은 영업기회 엑셀이 아닙니다" in r.text and 'type="file"' in r.text
    assert db.scalar(select(func.count()).select_from(DeptOpportunityImport)) == 0
    up = admin_client.app.state.settings.uploads_dir / "dept_opportunities"
    assert not up.exists() or not list(up.iterdir())


def test_import_notice_text(admin_client, tmp_path):
    p = make_xlsx(tmp_path / "a.xlsx", [row("A")])
    r = admin_client.get(_upload(admin_client, p).headers["location"])
    assert "엑셀을 가져왔습니다." in r.text


def test_list_default_open_amount_desc(user_client, db):
    _add(db, "A", "작은건", amount=100, status_bucket="open")
    _add(db, "B", "큰건", amount=900, status_bucket="open")
    _add(db, "C", "수주건", amount=5000, status_bucket="won")
    _add(db, "D", "빠진건", amount=7000, status_bucket="open", active=False)
    _add(db, "E", "금액없음", amount=None, status_bucket="open")
    db.commit()
    t = _names(user_client)
    assert t.index("큰건") < t.index("작은건") < t.index("금액없음")
    assert "수주건" not in t and "빠진건" not in t
    assert "수주건" in _names(user_client, "?bucket=won") and "수주건" in _names(user_client, "?bucket=all")


def test_list_filters(db):
    sol = Solution(name="관제")
    db.add(sol)
    t = date(2026, 12, 2)
    a = _add(db, "A", "알파", client="한빛병원", owner="홍길동", team="영업1팀", remark="특이", amount=2_000_000_000, dept="NW", category="무선",
             expected_date=date(2027, 1, 10), review_status="candidate", ai_suggestions=[{"solution_id": 1}])
    b = _add(db, "B", "베타", amount=500_000_000, dept="B2B", category="유선", expected_date=date(2026, 11, 1), review_status="skip")
    c = _add(db, "C", "감마", amount=50_000_000, dept="NW", category="유선", expected_date=None)
    g = _add(db, "G", "빠짐", active=False, status_bucket="won")
    w = _add(db, "W", "수주건", status_bucket="won", amount=1, expected_date=date(2026, 11, 1))
    db.add(DeptOppSolution(dept_opportunity_id=c.id, solution_id=sol.id, reason="r", source="manual"))
    db.commit()

    def f(**kw):
        return {d.code for d in db.scalars(list_query(db, ListParams.from_query(kw), today=t))}

    assert f() == {"A", "B", "C"}
    assert f(bucket="all") == {"A", "B", "C", "W"}
    assert f(amt="big") == {"A"} and f(amt="mid") == {"B"} and f(amt="small") == {"C"}
    assert f(review="candidate") == {"A"} and f(review="skip") == {"B"} and f(review="unreviewed") == {"C"}
    assert f(ai="1") == {"A"}
    for q in ("알파", "한빛", "홍길동", "영업1팀", "특이"):
        assert f(q=q) == {"A"}, q
    assert f(q="%") == set()
    assert f(dept="NW") == {"A", "C"} and f(category="유선") == {"B", "C"} and f(dept="NW", category="유선") == {"C"}
    assert f(month="2027-01") == {"A"} and f(month="none") == {"C"} and f(month="late") == {"B"}
    assert f(solution_id=str(sol.id)) == {"C"}
    assert f(gone="1") == {"G"}
    assert f(theme="1:2") == f()  # 테마 걸러 보기는 뒤 과제
    assert f(bucket="zzz", amt="x", review="y", month="bad", solution_id="abc", sort="no") == {"A", "B", "C"}
    assert [d.code for d in db.scalars(list_query(db, ListParams.from_query({"sort": "expected"}), today=t))] == ["B", "A", "C"]
    assert [d.code for d in db.scalars(list_query(db, ListParams.from_query({}), today=t))] == ["A", "B", "C"]


def test_list_new_filter_and_badge(admin_client, db, tmp_path):
    p1 = make_xlsx(tmp_path / "1.xlsx", [row("A", name="옛건")])
    dept_opps.apply_import(db, dept_opps.parse_workbook(p1), filename="1.xlsx", user_id=None, now=T0)
    p2 = make_xlsx(tmp_path / "2.xlsx", [row("A", name="옛건"), row("B", name="새건")])
    dept_opps.apply_import(db, dept_opps.parse_workbook(p2), filename="2.xlsx", user_id=None, now=T0 + timedelta(days=7))
    db.commit()
    t = _names(admin_client, "?new=1")
    assert "새건" in t and "옛건" not in t
    rows = _names(admin_client).split("<tbody>")[1].split("<tr>")
    new_row = next(r for r in rows if "새건" in r)
    old_row = next(r for r in rows if "옛건" in r)
    assert ">신규<" in new_row and ">신규<" not in old_row


def test_list_upsell_column(user_client, db):
    sol = Solution(name="관제")
    sol2 = Solution(name="조명")
    db.add_all([sol, sol2])
    a = _add(db, "A", "후보건", amount=5)
    b = _add(db, "B", "AI건", amount=4, ai_suggestions=[{"solution_id": 1}, {"solution_id": 2}])
    c = _add(db, "C", "미검토건", amount=3)
    d = _add(db, "D", "제외건", amount=2, review_status="skip")
    db.flush()
    db.add_all([DeptOppSolution(dept_opportunity_id=a.id, solution_id=sol.id, source="manual"), DeptOppSolution(dept_opportunity_id=a.id, solution_id=sol2.id, source="manual")])
    db.commit()
    t = _names(user_client)
    assert "관제 외 1" in t and "AI 추천 2" in t and "미검토" in t and "해당 없음" in t


def test_list_query_count_constant(user_client, db, app):
    sol = Solution(name="관제")
    db.add(sol)
    db.flush()

    def fill(n, start):
        for i in range(start, start + n):
            d = _add(db, f"K{i}", f"건 {i}", amount=i, ai_suggestions=[{"solution_id": 1}] if i % 2 else [])
            if i % 3 == 0:
                db.add(DeptOppSolution(dept_opportunity_id=d.id, solution_id=sol.id, source="manual"))
        db.commit()

    def count():
        n = []

        def hook(conn, cursor, statement, params, context, many):
            n.append(statement)

        event.listen(app.state.engine, "before_cursor_execute", hook)
        try:
            assert user_client.get("/dept-opportunities/list").status_code == 200
        finally:
            event.remove(app.state.engine, "before_cursor_execute", hook)
        return len(n)

    fill(10, 0)
    few = count()
    fill(190, 10)
    assert count() == few


def test_list_pagination_and_redirect(user_client, db):
    for i in range(60):
        _add(db, f"P{i}", f"건 {i:02d}", amount=1000 - i)
    db.commit()
    t = _names(user_client)
    assert "건 00" in t and "건 59" not in t and "다음" in t
    assert "건 59" in _names(user_client, "?page=2")
    r = user_client.get("/dept-opportunities", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/dept-opportunities/list"
    assert user_client.get("/dept-opportunities/9999").status_code == 404
    d = db.scalar(select(DeptOpportunity))
    assert user_client.get(f"/dept-opportunities/{d.id}").status_code == 200
