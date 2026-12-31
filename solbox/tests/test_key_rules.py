"""열쇠 규칙 정리 (2027-01-01): 띵즈 연결 열쇠와 비밀번호, 주소마다의 로그인 확인."""
import re

import pytest
from fastapi.testclient import TestClient

from app import security, thingz
from app.models import ThingzKey, User
from tests.conftest import make_user

REV = re.compile(r'name="_rev" value="([^"]+)"')
WARN = "띵즈 연결이 끊겨요."


def _login(app, name, password):
    c = TestClient(app)
    assert c.post("/login", data={"username": name, "password": password}, follow_redirects=False).status_code == 303
    return c


def _ping(client, key):
    return client.get("/api/thingz/ping", headers={"Authorization": f"Bearer {key}"}).status_code


@pytest.fixture
def lee(db):
    return make_user(db, "lee", password="leepass123")


def _set_by_admin(admin_client, user, password):
    row = admin_client.get("/admin/users").text.split(f'action="/admin/users/{user.id}"')[1]
    r = admin_client.post(f"/admin/users/{user.id}", data={"name": user.name, "role": user.role, "is_active": "on", "password": password, "_rev": REV.search(row).group(1)}, follow_redirects=False)
    assert r.status_code == 303


def _change(c, old, new):
    return c.post("/account/password", data={"current_password": old, "new_password": new, "confirm_password": new}, follow_redirects=False)


def test_key_rule_own_password_change(app, client, db, lee):
    key = thingz.new_key(db, lee)
    c = _login(app, "lee", "leepass123")
    assert _ping(client, key) == 200 and WARN in c.get("/account").text
    assert _change(c, "틀린비번1234", "newpass456").status_code == 400 and _ping(client, key) == 200  # 바뀌지 않았으면 그대로
    r = _change(c, "leepass123", "newpass456")
    assert "notice=password_changed_key" in r.headers["location"]
    assert _ping(client, key) == 401 and db.query(ThingzKey).count() == 0
    page = c.get(r.headers["location"]).text
    assert "새 열쇠를 만들어" in page and "연결 열쇠 만들기" in page and WARN not in page


def test_no_key_no_message(app, lee):
    c = _login(app, "lee", "leepass123")
    assert WARN not in c.get("/account").text
    assert _change(c, "leepass123", "newpass456").headers["location"].split("notice=")[1].split("&")[0] == "password_changed"


def test_key_rule_password_set_by_admin(app, client, admin_client, db, lee):
    key = thingz.new_key(db, lee)
    _set_by_admin(admin_client, lee, "temp12345")
    assert _ping(client, key) == 401 and db.query(ThingzKey).count() == 0
    c = _login(app, "lee", "temp12345")
    assert _change(c, "temp12345", "mine12345").status_code == 303
    assert _ping(client, key) == 401
    assert c.post("/account/thingz-key").status_code == 200 and db.query(ThingzKey).count() == 1


def test_key_rule_first_password_change(app, client, db, lee):
    key = thingz.new_key(db, lee)
    lee.must_change_password = True
    db.commit()
    assert _ping(client, key) == 401
    assert client.post("/api/thingz/memos", headers={"Authorization": f"Bearer {key}"}, json={"items": []}).status_code == 401
    c = _login(app, "lee", "leepass123")
    assert _change(c, "leepass123", "mine12345").status_code == 303
    assert _ping(client, key) == 401


def test_key_rule_admin_own_password(admin_client, client, db):
    me = db.query(User).filter_by(username="admin").one()
    key = thingz.new_key(db, me)
    _set_by_admin(admin_client, me, "adminnew99")
    assert _ping(client, key) == 401 and admin_client.get("/admin/users").status_code == 200


def test_key_stays_on_other_edits(admin_client, client, db, lee):
    key = thingz.new_key(db, lee)
    _set_by_admin(admin_client, lee, "")
    assert _ping(client, key) == 200


def test_first_password_change_page(app, db, lee):
    lee.must_change_password = True
    db.commit()
    c = _login(app, "lee", "leepass123")
    page = c.get("/account").text
    assert "비밀번호 바꾸기" in page and "띵즈 연결" not in page and 'action="/account/contact"' not in page and "/account/deletions" not in page
    for url, data in (("/account/thingz-key", {}), ("/account/thingz-key/disconnect", {}), ("/account/contact", {"contact": "02-000-0000"})):
        r = c.post(url, data=data, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/account", url
    db.expire_all()
    assert db.query(ThingzKey).count() == 0 and not lee.contact
    wrong = _change(c, "틀림", "newpass456")
    assert wrong.status_code == 400 and "띵즈 연결" not in wrong.text


# 로그인이나 새 비밀번호 없이 열리는 주소는 여기 적힌 것뿐이다. 새로 더하면 까닭과 함께 적는다.
BEFORE_CHANGE = {("GET", "/account"), ("POST", "/account/password")}
WITHOUT_LOGIN = {
    ("GET", "/login"), ("POST", "/login"), ("POST", "/logout"), ("GET", "/ca.crt"), ("GET", "/healthz"), ("GET", "/manifest.webmanifest"), ("GET", "/sw.js"),
    ("OPTIONS", "/api/thingz/ping"), ("OPTIONS", "/api/thingz/memos"), ("GET", "/api/thingz/ping"), ("POST", "/api/thingz/memos"),  # 열쇠로 받는다
    ("GET", "/businesses"), ("GET", "/businesses/{rest:path}"), ("POST", "/businesses"), ("POST", "/businesses/{rest:path}"),  # 새 주소로 보내기만 한다
}


def _routes(owner, prefix=""):
    for r in owner.routes:
        if hasattr(r, "dependant"):
            yield r
        inner = getattr(r, "original_router", None) or getattr(r, "router", None)
        if inner is not None:
            yield from _routes(inner)


def _calls(dependant) -> set:
    out = set()
    for d in dependant.dependencies:
        out |= {d.call} | _calls(d)
    return out


def test_address_lists(app):
    before, free, seen = set(), set(), 0
    for r in _routes(app):
        seen += 1
        calls = _calls(r.dependant)
        if security.require_user in calls:
            continue
        (before if security.current_user in calls else free).update((m, r.path) for m in r.methods if m != "HEAD")
    assert seen > 300
    assert before == BEFORE_CHANGE and free == WITHOUT_LOGIN


@pytest.mark.parametrize("url", ["/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"])
def test_schema_pages_are_off(admin_client, url):
    assert admin_client.get(url).status_code == 404
