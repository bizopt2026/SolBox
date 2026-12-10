"""입찰 공고 설정 (관리자, 2026-12-10): 인증키(가려 보임)·검색어·최소 금액·종류, "지금 확인"."""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

from app import bids

FIX = Path(__file__).parent / "fixtures" / "g2b"
KEY = "Abc123SecretKeyValue+/xyZ9"  # 시험용 가짜 값


def form(**over):
    data = {"key": "", "keywords": "전기, 통신", "min_eok": "10", "kinds": ["cnstwk", "servc", "thng"]}
    data.update(over)
    return data


def test_admin_only(user_client):
    assert user_client.get("/admin/bids").status_code == 403
    assert user_client.post("/admin/bids", data=form()).status_code == 403
    assert user_client.post("/admin/bids/refresh").status_code == 403


def test_settings_page_defaults(admin_client):
    html = admin_client.get("/admin/bids").text
    assert 'value="전기, 통신"' in html and 'value="10"' in html
    assert "아직 넣지 않았어요" in html


def test_key_shown_masked_and_kept_when_blank(admin_client, db):
    r = admin_client.post("/admin/bids", data=form(key=KEY), follow_redirects=False)
    assert r.status_code == 303 and "notice=saved" in r.headers["location"]
    html = admin_client.get("/admin/bids").text
    assert KEY not in html and KEY[:6] not in html and "xyZ9" in html
    admin_client.post("/admin/bids", data=form(key="", keywords="소방, 전기", min_eok="5", kinds=["cnstwk"]))
    db.expire_all()
    cfg = bids.get_config(db)
    assert cfg.key == KEY and cfg.keywords == ["소방", "전기"] and cfg.min_eok == 5 and cfg.kinds == ["cnstwk"]
    admin_client.post("/admin/bids", data=form(clear_key="1"))
    db.expire_all()
    assert bids.get_config(db).key == ""


def test_validation(admin_client, db):
    r = admin_client.post("/admin/bids", data=form(keywords=" , "))
    assert r.status_code == 400 and "검색어를 하나 이상 넣어 주세요" in r.text
    r = admin_client.post("/admin/bids", data=form(min_eok="열억"))
    assert r.status_code == 400 and "최소 금액" in r.text
    r = admin_client.post("/admin/bids", data=form(min_eok="0"))
    assert r.status_code == 400
    r = admin_client.post("/admin/bids", data={"keywords": "전기", "min_eok": "10"})
    assert r.status_code == 400 and "종류" in r.text
    r = admin_client.post("/admin/bids", data=form(key=KEY, keywords=""))
    assert r.status_code == 400 and KEY not in r.text  # 다시 그린 폼에도 키를 싣지 않는다
    db.expire_all()
    assert bids.get_config(db).key == ""


class Opener:
    def __init__(self, name, gate=None):
        self.body, self.gate = (FIX / name).read_bytes(), gate

    def __call__(self, url, timeout):
        if self.gate:
            self.gate.wait(5)
        return self.body


def test_refresh_now_starts_once(app, admin_client, db):
    cfg = bids.get_config(db)
    cfg.key = KEY
    bids.save_config(db, cfg)
    db.commit()
    gate = threading.Event()
    app.state.g2b_opener = Opener("bids_ok.json", gate)
    r = admin_client.post("/admin/bids/refresh", follow_redirects=False)
    assert "notice=bid_refresh_started" in r.headers["location"]
    r = admin_client.post("/admin/bids/refresh", follow_redirects=False)
    assert "notice=bid_refresh_running" in r.headers["location"]
    gate.set()
    app.state.bids_thread.join(10)
    db.expire_all()
    assert bids.last_success(db) is not None


def test_refresh_without_key(admin_client):
    r = admin_client.post("/admin/bids/refresh", follow_redirects=False)
    assert "notice=bid_cand_no_key" in r.headers["location"]


def test_key_never_in_logs(app, admin_client, db, caplog):
    cfg = bids.get_config(db)
    cfg.key = KEY
    bids.save_config(db, cfg)
    db.commit()

    def boom(url, timeout):
        raise OSError(f"proxy refused {url}")  # 주소(키 포함)를 오류 글에 싣는 연결 오류

    app.state.g2b_opener = boom
    with caplog.at_level(logging.DEBUG):
        admin_client.post("/admin/bids/refresh")
        app.state.bids_thread.join(10)
    db.expire_all()
    err = bids.last_error(db)
    assert err and "연결하지 못했어요" in err["message"]
    from urllib.parse import quote

    for secret in (KEY, quote(KEY, safe=""), KEY[:10]):
        assert secret not in caplog.text
        assert secret not in json.dumps(err, ensure_ascii=False)
    assert KEY not in admin_client.get("/bids").text and KEY not in admin_client.get("/admin/bids").text
