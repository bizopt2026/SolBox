"""PC·휴대폰 "앱으로 설치" (PWA): 앱 설명 파일·서비스 워커·아이콘·화면 머리 (routers/pwa.py)."""
import struct
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app
from app.routers import pwa

STATIC = Path(pwa.__file__).resolve().parent.parent / "static"


def _png_size(path: Path) -> tuple[int, int]:
    head = path.read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", head[16:24])


def test_manifest_is_public_and_installable(client):
    r = client.get("/manifest.webmanifest")  # 로그인 없이 (브라우저는 쿠키 없이 받는다)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/manifest+json")
    m = r.json()
    assert m["name"] == "솔박스" and m["start_url"] == "/" and m["scope"] == "/" and m["display"] == "standalone"
    sizes = {i["sizes"] for i in m["icons"] if i["purpose"] == "any"}
    assert {"192x192", "512x512"} <= sizes  # 크롬·엣지 설치 조건
    assert any(i["purpose"] == "maskable" for i in m["icons"])
    for icon in m["icons"]:
        got = client.get(icon["src"])
        assert got.status_code == 200 and got.headers["content-type"] == "image/png"
        w, h = _png_size(STATIC / icon["src"].removeprefix("/static/"))
        assert f"{w}x{h}" == icon["sizes"]


def test_apple_touch_icon_size():
    assert _png_size(STATIC / "icons" / "apple-touch-icon.png") == (180, 180)


def test_manifest_name_shows_instance_label(settings):
    settings.instance_label = "베타"  # 같은 PC 의 베타 서버는 다른 이름의 앱으로 설치된다
    app = create_app(settings)
    try:
        m = TestClient(app).get("/manifest.webmanifest").json()
        assert m["name"] == "솔박스 베타" and m["short_name"] == "솔박스 베타"
        page = TestClient(app).get("/login").text
        assert 'name="apple-mobile-web-app-title" content="솔박스 베타"' in page
    finally:
        app.state.engine.dispose()


def test_service_worker_served_at_root(client):
    r = client.get("/sw.js")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/javascript")
    assert r.headers["cache-control"] == "no-cache"
    body = r.text
    assert "__VERSION__" not in body and "solbox-offline-" in body
    assert "/static/offline.html" in body
    assert 'req.mode !== "navigate" || req.method !== "GET"' in body  # 화면 이동(GET)만 맡고 POST·HTMX 는 건드리지 않는다


def test_service_worker_version_follows_offline_page(tmp_path, monkeypatch):
    (tmp_path / "sw.js").write_text('var CACHE = "solbox-offline-__VERSION__";', encoding="utf-8")
    (tmp_path / "offline.html").write_text("가", encoding="utf-8")
    monkeypatch.setattr(pwa, "STATIC", tmp_path)
    first = pwa.service_worker_text()
    (tmp_path / "offline.html").write_text("나", encoding="utf-8")
    assert pwa.service_worker_text() != first


def test_offline_page_is_static_and_self_contained(client):
    r = client.get("/static/offline.html")
    assert r.status_code == 200
    text = r.text
    assert "연결할 수 없어요" in text
    assert "<link" not in text and "src=" not in text  # 서버가 없을 때 보이므로 다른 파일을 부르지 않는다


def test_head_links_on_login_page(client):
    page = client.get("/login").text
    assert '<link rel="manifest" href="/manifest.webmanifest">' in page
    assert 'rel="apple-touch-icon" href="/static/icons/apple-touch-icon.png"' in page
    assert '<meta name="theme-color"' in page


def test_app_js_registers_only_in_secure_context():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'navigator.serviceWorker.register("/sw.js")' in js
    assert "window.isSecureContext" in js
