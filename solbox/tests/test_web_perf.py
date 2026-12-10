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
    assert '<a href="/customers" data-prefetch>' in page
    assert '<a href="/bids" data-prefetch' not in page and '<a href="/admin/users" data-prefetch' not in page
    assert '<a href="/activities" aria-current="page">' in page  # 지금 화면은 미리 받지 않는다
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
