"""화면 전달 속도 (2026-12-10 속도 개선): 정적 파일 캐시 헤더·글 응답 압축·메뉴 미리 받기·서비스 워커 navigation preload."""
import gzip

from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.responses import Response
from starlette.routing import Route

from app import ontology
from app.web_perf import GZipText, static_cache_control


def test_static_cache_control_rules():
    assert "immutable" in static_cache_control("app.css", b"v=abc123")
    assert static_cache_control("app.css", b"v=0") == "no-cache"  # 해시를 못 구한 파일은 오래 두지 않는다
    assert static_cache_control("app.css", b"") == "no-cache"
    assert static_cache_control("offline.html", b"") == "no-cache"
    assert "max-age=2592000" in static_cache_control("fonts/PretendardVariable.woff2", b"")
    assert "max-age=2592000" in static_cache_control("icons/icon-192.png", b"")


def test_static_files_send_cache_headers(client):
    page = client.get("/login").text
    css = page.split('href="/static/app.css?v=')[1].split('"')[0]
    r = client.get(f"/static/app.css?v={css}")
    assert r.status_code == 200 and "immutable" in r.headers["cache-control"]
    js = client.get("/static/app.js")
    assert js.headers["cache-control"] == "no-cache"
    font = client.get("/static/fonts/PretendardVariable.woff2")
    assert font.status_code == 200 and "max-age=2592000" in font.headers["cache-control"]
    again = client.get(f"/static/app.css?v={css}", headers={"if-none-match": r.headers["etag"]})  # 압축한 응답의 약한 ETag 로 물어도 304
    assert again.status_code == 304


def test_html_and_css_are_gzipped(user_client):
    r = user_client.get("/", headers={"accept-encoding": "gzip"})
    assert r.headers.get("content-encoding") == "gzip" and "accept-encoding" in r.headers.get("vary", "").lower()
    assert int(r.headers["content-length"]) < len(r.content)  # httpx 가 풀어 준 본문보다 보낸 크기가 작다
    assert "솔박스" in r.text
    plain = user_client.get("/", headers={"accept-encoding": "identity"})
    assert "content-encoding" not in plain.headers and "솔박스" in plain.text


def _mini_app(body: bytes, media_type: str, status: int = 200):
    async def endpoint(request):
        return Response(body, media_type=media_type, status_code=status)

    return TestClient(GZipText(Starlette(routes=[Route("/", endpoint)])))


def test_gzip_only_text_kinds_and_big_enough():
    big = b"x" * 5000
    r = _mini_app(big, "text/html").get("/", headers={"accept-encoding": "gzip"})
    assert r.headers["content-encoding"] == "gzip" and r.content == big
    for media in ("application/octet-stream", "application/pdf", "text/plain", "application/vnd.openxmlformats-officedocument.presentationml.presentation"):
        r = _mini_app(big, media).get("/", headers={"accept-encoding": "gzip"})
        assert "content-encoding" not in r.headers and r.content == big, media  # 내려받기 파일은 그대로
    small = _mini_app(b"<p>hi</p>", "text/html").get("/", headers={"accept-encoding": "gzip"})
    assert "content-encoding" not in small.headers
    ranged = _mini_app(big, "text/html").get("/", headers={"accept-encoding": "gzip", "range": "bytes=0-10"})
    assert "content-encoding" not in ranged.headers


def test_gzip_body_is_valid_gzip():
    import asyncio

    big = ("<p>솔박스</p>" * 500).encode()
    sent = []

    async def inner(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/html; charset=utf-8"), (b"content-length", str(len(big)).encode())]})
        await send({"type": "http.response.body", "body": big[:100], "more_body": True})
        await send({"type": "http.response.body", "body": big[100:], "more_body": False})

    async def send(m):
        sent.append(m)

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    scope = {"type": "http", "method": "GET", "headers": [(b"accept-encoding", b"gzip, br")]}
    asyncio.run(GZipText(inner)(scope, receive, send))
    headers = dict(sent[0]["headers"])
    assert headers[b"content-encoding"] == b"gzip" and int(headers[b"content-length"]) == len(sent[1]["body"])
    assert gzip.decompress(sent[1]["body"]) == big


def test_nav_prefetch_skips_pages_that_record_a_visit():
    assert ontology.nav_prefetch("customers") and ontology.nav_prefetch("activities") and ontology.nav_prefetch("")
    assert not ontology.nav_prefetch("bids")  # 목록을 열면 "마지막으로 본 때"를 적는다
    assert not ontology.nav_prefetch("admin/users")


def test_menu_links_carry_prefetch_mark(admin_client):
    page = admin_client.get("/activities").text
    assert '<script type="speculationrules">' in page
    assert '<a href="/customers" data-prefetch ' in page
    assert '<a href="/bids" data-prefetch' not in page and '<a href="/admin/users" data-prefetch' not in page
    assert '<a href="/activities" aria-current="page" title=' in page  # 지금 화면은 미리 받지 않는다
    assert 'rel="preload" href="/static/fonts/PretendardVariable.woff2" as="font"' in page


def test_login_page_has_no_prefetch_rules(client):
    assert "speculationrules" not in client.get("/login").text


def test_service_worker_uses_navigation_preload(client):
    js = client.get("/sw.js").text
    assert "navigationPreload.enable()" in js and "e.preloadResponse" in js


def test_activity_legacy_json_columns_are_not_loaded_by_default(db):
    from sqlalchemy import inspect as sa_inspect

    from app.models import Activity

    props = sa_inspect(Activity).column_attrs
    assert props["legacy_follow_ups"].deferred and props["legacy_demand_signals"].deferred
    assert not props["raw_text"].deferred


def test_merge_link_counts_many_matches_one_by_one(db):
    """중복 정리 화면의 묶어 세기(link_counts_many)가 한 건씩 센 값과 같다 (속도 개선 2026-12-10)."""
    from datetime import date

    from app import merge
    from app.models import Activity, Contact, Customer, CustomerNeed, Opportunity, Partner, Project, Solution

    c1, c2, c3 = (Customer(name=n) for n in ("가", "나", "다"))
    p1, p2 = Partner(name="파1"), Partner(name="파2")
    db.add_all([c1, c2, c3, p1, p2])
    db.commit()
    p1.customer_id = c1.id
    db.add_all([Project(name="프", customer_id=c1.id), Project(name="프2", customer_id=c1.id), Opportunity(name="기", customer_id=c2.id),
                Solution(name="솔", partner_id=p1.id), Contact(name="담", customer_id=c2.id), Contact(name="담2", partner_id=p2.id),
                CustomerNeed(content="니즈", customer_id=c1.id)])
    a = Activity(title="t", raw_text="r", date=date.today())
    a.customers = [c1, c2]
    a.partners = [p1]
    db.add(a)
    db.commit()
    for kind, objs in (("customer", [c1, c2, c3]), ("partner", [p1, p2])):
        many = merge.link_counts_many(db, kind, [o.id for o in objs])
        for o in objs:
            assert many[o.id] == merge.link_counts(db, kind, o)
    assert merge.total_links_many(db, "customer", [c1.id, c2.id, c3.id]) == {c1.id: 5, c2.id: 3, c3.id: 0}  # 프로젝트 2·니즈 1·활동 1·같은 회사 파트너 1
    assert merge.total_links_many(db, "partner", [p1.id, p2.id]) == {p1.id: 3, p2.id: 1}
    assert merge.total_links_many(db, "partner", []) == {}


def test_duplicates_page_queries_do_not_grow_with_pairs(admin_client, app, db):
    """후보 쌍이 늘어도 중복 정리 화면의 질의 수는 그대로다 (전에는 쌍마다 연결 건수를 따로 세어 수만 번이었다)."""
    from sqlalchemy import event

    from app.models import Partner

    def queries() -> int:
        n = [0]

        def count(*_a):
            n[0] += 1

        event.listen(app.state.engine, "before_cursor_execute", count)
        try:
            assert admin_client.get("/admin/duplicates?kind=partner").status_code == 200
        finally:
            event.remove(app.state.engine, "before_cursor_execute", count)
        return n[0]

    db.add_all([Partner(name="HS홀딩스"), Partner(name="에이치에스홀딩스")])
    db.commit()
    few = queries()
    db.add_all([Partner(name=f"{name}{i}") for i in range(30) for name in ("KT솔루션", "케이티솔루션")])
    db.commit()
    from app import duplicates

    assert len(duplicates.candidates(db, "partner")[0]) >= 20  # 쌍이 실제로 늘었다
    assert queries() <= few + 2


def _count_queries(app, fn):
    from sqlalchemy import event

    n = [0]

    def count(*_a):
        n[0] += 1

    event.listen(app.state.engine, "before_cursor_execute", count)
    try:
        fn()
    finally:
        event.remove(app.state.engine, "before_cursor_execute", count)
    return n[0]


def test_activity_list_reads_raw_text_only_never_and_summary_once(user_client, app, db):
    """활동 기록 목록은 원문을 읽지 않고, 정리본은 이 쪽 것만 한 번에 읽는다 (속도 개선 2026-12-10)."""
    from datetime import date, timedelta

    from app.models import Activity

    db.add_all([Activity(title=f"회의{i}", raw_text="원문비밀글" * 50, summary_md=f"요약줄{i}", date=date(2026, 1, 1) + timedelta(days=i)) for i in range(60)])
    db.commit()
    seen = []
    from sqlalchemy import event

    grab = lambda _c, _cur, stmt, *_a: seen.append(stmt)  # noqa: E731
    event.listen(app.state.engine, "before_cursor_execute", grab)
    try:
        page = user_client.get("/activities").text
    finally:
        event.remove(app.state.engine, "before_cursor_execute", grab)
    assert "요약줄59" in page and "요약줄10" in page and "요약줄9<" not in page  # 첫 쪽(50건)의 요약 줄이 보인다
    assert not any("activities.raw_text" in s for s in seen)


def test_saving_customer_rewrites_mirrors_without_query_per_activity(user_client, app, db):
    """고객을 저장하면 연결된 활동 기록 사본을 다시 쓰지만, 질의 수는 활동 기록 수에 따라 늘지 않는다."""
    from datetime import date

    from app.guards import rev_of
    from app.models import Activity, Customer, Solution

    c = Customer(name="한빛")
    s = Solution(name="솔")
    db.add_all([c, s])
    db.commit()

    def add(n):
        for i in range(n):
            a = Activity(title=f"t{i}", raw_text="r", date=date(2026, 1, 1))
            a.customers = [c]
            a.solutions = [s]
            db.add(a)
        db.commit()

    def save(name):
        db.refresh(c)
        r = user_client.post(f"/customers/{c.id}", data={"_rev": rev_of(c), "name": name, "industry": "", "aliases": "", "contact": "", "memo": ""}, follow_redirects=False)
        assert r.status_code == 303

    add(2)
    few = _count_queries(app, lambda: save("한빛1"))
    add(20)
    many = _count_queries(app, lambda: save("한빛2"))
    assert many <= few + 10
    mirror = app.state.mirror
    a = db.query(Activity).filter_by(title="t19").one()
    assert "한빛2" in mirror.path_for(a).read_text(encoding="utf-8")  # 사본은 새 이름으로 다시 쓰였다


def test_related_reuses_same_step_queries_and_gives_same_groups(app, db):
    """연결 따라가기 한 번 안에서는 같은 걸음의 질의를 되풀이하지 않고, 결과는 되풀이할 때와 같다 (속도 개선 2026-12-10)."""
    from datetime import date

    from app import relations
    from app.models import Activity, Customer, FollowUp, Project, Solution

    c = Customer(name="한빛")
    sols = [Solution(name=f"솔{i}") for i in range(3)]
    db.add_all([c, *sols])
    db.commit()
    db.add(Project(name="프", customer_id=c.id))
    for i in range(4):
        a = Activity(title=f"t{i}", raw_text="r", date=date(2026, 1, 1 + i))
        a.customers = [c]
        a.solutions = sols[: i % 3 + 1]
        a.follow_ups = [FollowUp(position=0, task="할 일")]
        db.add(a)
    db.commit()

    seen = []
    from sqlalchemy import event

    grab = lambda _c, _cur, stmt, params, *_a: seen.append((stmt, str(params)))  # noqa: E731
    event.listen(app.state.engine, "before_cursor_execute", grab)
    try:
        memo = relations.related(db, c)
    finally:
        event.remove(app.state.engine, "before_cursor_execute", grab)
    from collections import Counter
    dup = [k for k, v in Counter(seen).items() if v > 1]
    assert not dup, dup  # 같은 질의(같은 번호들)를 두 번 하지 않는다

    token = relations._PAIRS_MEMO.set(None)  # 기억 없이 (되풀이해 묻는) 옛 방식과 견준다
    try:
        plain = relations._related(db, c, viewer=None, exclude=None, limit=10, fmt=relations._iso)
    finally:
        relations._PAIRS_MEMO.reset(token)
    shape = lambda groups: [(g.key, g.total, [(i.type, i.id, i.via) for i in g.items]) for g in groups]  # noqa: E731
    assert shape(memo) == shape(plain) and any(g.derived for g in memo)
    assert relations._PAIRS_MEMO.get() is None  # 끝나면 기억을 비운다


def test_mirror_skips_rewriting_unchanged_files(app, db):
    """사본 내용이 그대로면 파일을 다시 쓰지 않는다 (Windows 에서 쓰기는 백신·동기화가 따라붙어 비싸다)."""
    import os

    from app.models import Customer

    c = Customer(name="그대로")
    db.add(c)
    db.commit()
    mirror = app.state.mirror
    mirror.sync(c)
    path = mirror.path_for(c)
    os.utime(path, (1_000_000, 1_000_000))
    mirror.sync(c)
    assert path.stat().st_mtime == 1_000_000  # 그대로라 쓰지 않았다
    c.memo = "바뀜"
    db.commit()
    mirror.sync(c)
    assert path.stat().st_mtime != 1_000_000 and "바뀜" in path.read_text(encoding="utf-8")
