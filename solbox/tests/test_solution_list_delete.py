"""솔루션 목록 각 줄의 "삭제" (2026-12-23 사용자 "솔루션 메뉴에 등록된 내용 중에, '삭제' 기능도 추가해")."""
import re

from sqlalchemy import event, select

from app.models import Activity, Solution, SolutionFile, User


def _me(db):
    return db.scalars(select(User).where(User.username == "kim")).one()


def _solution(db, name, owner=None, files=0, activities=0, **kw):
    s = Solution(name=name, created_by_id=owner.id if owner else None, stage=kw.pop("stage", "intake"), **kw)
    db.add(s)
    db.flush()
    db.add_all([SolutionFile(solution_id=s.id, original_name=f"자료{n}.pdf", stored_name=f"{n}.pdf") for n in range(files)])
    for n in range(activities):
        a = Activity(title=f"{name} 회의 {n}", raw_text="x")
        a.solutions = [s]
        db.add(a)
    db.commit()
    return s


def _asks(page):
    """{삭제 주소: 되묻는 글}"""
    return {u: a for u, a in re.findall(r'data-confirm-post="(/solutions/\d+/delete)" data-ask="([^"]*)"', page)}


def test_delete_shows_only_on_rows_i_may_delete(user_client, admin_client, db):
    mine, other = _solution(db, "내 솔루션", _me(db)), _solution(db, "남의 솔루션")
    assert list(_asks(user_client.get("/solutions?view=table").text)) == [f"/solutions/{mine.id}/delete"]
    assert set(_asks(admin_client.get("/solutions?view=table").text)) == {f"/solutions/{mine.id}/delete", f"/solutions/{other.id}/delete"}
    assert user_client.post(f"/solutions/{other.id}/delete").status_code == 403, "권한은 그대로 서버가 막는다"


def test_no_delete_column_when_nothing_can_be_deleted(user_client, db):
    _solution(db, "남의 솔루션")
    assert 'class="c-act"' not in user_client.get("/solutions?view=table").text


def test_question_names_the_solution_and_what_goes_with_it(user_client, db):
    s = _solution(db, "조명 <제어>", _me(db), files=2, activities=3)
    page = user_client.get("/solutions?view=table").text
    ask = _asks(page)[f"/solutions/{s.id}/delete"]
    assert ask == "‘조명 &lt;제어&gt;’ · 활동 기록 3건과의 연결이 끊겨요. 자료 파일 2건이 함께 지워져요. 이 기록에 팀 대화가 있으면 모든 팀 것이 함께 지워져요. 이미 만든 백업에는 최대 14일 동안 남을 수 있고, 마지막 백업에는 더 오래 남을 수 있어요. 정말 삭제할까요?"
    assert 'aria-label="조명 &lt;제어&gt; 삭제"' in page
    assert "자료 파일 2건이 함께 지워져요" in user_client.get(f"/solutions/{s.id}/delete").text, "스크립트가 없는 확인 화면도 같은 글"


def test_delete_from_the_list_keeps_the_list_conditions(user_client, db):
    a, b = _solution(db, "가", _me(db)), _solution(db, "나", _me(db))
    base = str(user_client.base_url).rstrip("/")
    r = user_client.post(f"/solutions/{a.id}/delete", headers={"referer": f"{base}/solutions?stage=intake&sort=name&notice=saved&nt=1"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/solutions?stage=intake&sort=name&notice=deleted&nt=")
    for ref in ("https://example.test/solutions?stage=intake", f"{base}/solutions/{b.id}"):  # 바깥 주소·상세 화면이면 처음 목록
        s = _solution(db, "다", _me(db))
        r = user_client.post(f"/solutions/{s.id}/delete", headers={"referer": ref}, follow_redirects=False)
        assert r.headers["location"].startswith("/solutions?notice=deleted")
    db.expire_all()
    assert [s.name for s in db.scalars(select(Solution))] == ["나"]


def test_grouped_list_has_delete_too(user_client, db):
    s = _solution(db, "묶음", _me(db))
    assert f"/solutions/{s.id}/delete" in _asks(user_client.get("/solutions?view=table&group=stage").text)


def test_queries_do_not_grow_with_rows(app, user_client, db):
    def count():
        seen = []

        def grab(*a):
            seen.append(a[2])
        event.listen(app.state.engine, "before_cursor_execute", grab)
        try:
            assert user_client.get("/solutions?view=table").status_code == 200
        finally:
            event.remove(app.state.engine, "before_cursor_execute", grab)
        return len(seen)

    me = _me(db)
    for n in range(2):
        _solution(db, f"적음{n}", me, files=1, activities=1)
    few = count()
    for n in range(30):
        _solution(db, f"많음{n}", me, files=1, activities=1)
    assert count() <= few + 1
