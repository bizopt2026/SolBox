"""명함 수신함 가져오기 (app/card_inbox.py)·등록 대기 MCP 도구 (app/mcp_cards.py)·설정·스케줄러."""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from sqlalchemy import func, select

from app import card_inbox, mcp_server, scheduler
from app.card_inbox import PullError
from app.config import load_settings
from app.mcp_cards import CardTools, split_phones
from app.mcp_tools import SolboxTools, WRITE_OFF
from app.models import AppSetting, Contact, Customer, PendingCard, User
from tests.conftest import make_user

URL = "https://card-inbox.example.workers.dev"
TOKEN = "ipc_" + "A" * 43
NOW = datetime(2026, 12, 15, 10, 0)


def raw_card(n: int, **over) -> dict:
    card = {"id": f"c_abcdefgh{n:04d}", "name": "이도령", "company": "가평군청", "title": "기획예산과 주무관",
            "phones": ["010-2222-3333", "031-580-0000"], "emails": ["Lee@Korea.kr"],
            "uploader": {"id": "u_x", "display": "김영업"}, "uploaded_at": "2026-12-15T00:30:00.000Z"}
    card.update(over)
    return card


class FakeInbox:
    """수신함 흉내: GET /pc/pull 은 cards, POST /pc/ack 는 지운 id. 부른 순서를 남긴다."""

    def __init__(self, cards: list[dict], fail: str = ""):
        self.cards = list(cards)
        self.fail = fail
        self.calls: list[tuple[str, str, dict | None]] = []

    def __call__(self, method, url, token, body):
        assert token == TOKEN
        self.calls.append((method, url, body))
        if self.fail == method:
            raise PullError("수신함에 닿지 못했어요 (URLError)")
        if method == "GET":
            return {"cards": self.cards}
        ids = body["ids"]
        gone = [c["id"] for c in self.cards if c["id"] in ids]
        self.cards = [c for c in self.cards if c["id"] not in ids]
        return {"deleted": gone}


@pytest.fixture
def kim(db):
    return make_user(db, "kim", name="김영업")


@pytest.fixture
def inbox_on(app):
    app.state.settings.card_inbox_url = URL
    card_inbox.reset_for_tests()
    yield app
    card_inbox.reset_for_tests()


# ---------- 토큰·받은 값 ----------


def test_token_from_blob_reads_utf16_and_utf8_only_when_shaped():
    assert card_inbox.token_from_blob(TOKEN.encode("utf-16-le")) == TOKEN
    assert card_inbox.token_from_blob(TOKEN.encode("utf-8")) == TOKEN
    assert card_inbox.token_from_blob(b"") is None
    assert card_inbox.token_from_blob("ia_notpc_token_xxxxxxxxxxxxxxxxx".encode("utf-16-le")) is None
    assert card_inbox.token_from_blob(("ipc_" + "A" * 30 + " ; rm").encode("utf-8")) is None


def test_read_token_off_windows_is_none(monkeypatch):
    monkeypatch.setattr(card_inbox.sys, "platform", "linux")
    assert card_inbox.read_token() is None


def test_clean_card_keeps_five_fields_and_rejects_bad_shapes():
    c = card_inbox.clean_card(raw_card(1, name=" 이 도령\x00 ", emails=["A@B.KR", 7, "c@d.kr", "x@y.kr"], extra="버림"))
    assert c["name"] == "이 도령" and c["emails"] == ["a@b.kr", "c@d.kr"] and c["uploader"] == "김영업"
    assert c["uploaded_at"] is not None and "extra" not in c
    assert card_inbox.clean_card(raw_card(1, id="c_../../x")) is None
    assert card_inbox.clean_card(raw_card(1, id=5)) is None
    assert card_inbox.clean_card(raw_card(1, name="")) is None
    assert card_inbox.clean_card(raw_card(1, phones=[], emails=[])) is None
    assert card_inbox.clean_card("문자열") is None
    long = card_inbox.clean_card(raw_card(1, company="가" * 999, phones=["1" * 99] * 9, uploader="옛 모양"))
    assert len(long["company"]) == 200 and len(long["phones"]) == 3 and len(long["phones"][0]) == 40 and long["uploader"] == "옛 모양"


def test_check_url():
    assert card_inbox.check_url(URL + "/") == URL
    assert card_inbox.check_url("http://127.0.0.1:8787") == "http://127.0.0.1:8787"
    for bad in ("http://card-inbox.example.workers.dev", "ftp://x", "https://u:p@x.dev", "https://x.dev/?a=1", "", "card-inbox"):
        with pytest.raises(PullError):
            card_inbox.check_url(bad)


# ---------- 가져오기 ----------


def test_pull_inserts_then_acks_and_never_twice(app, db):
    fake = FakeInbox([raw_card(1), raw_card(2, name="박영희", company="한빛테크", phones=["02-555-1234"], emails=[])])
    assert card_inbox.pull_once(db, URL, TOKEN, fake, NOW) == {"pulled": 2, "added": 2, "acked": 2}
    assert [m for m, _u, _b in fake.calls] == ["GET", "POST"]
    assert fake.calls[0][1] == URL + "/pc/pull?limit=20" and fake.calls[1][2] == {"ids": ["c_abcdefgh0001", "c_abcdefgh0002"]}
    rows = db.scalars(select(PendingCard).order_by(PendingCard.id)).all()
    assert [(r.name, r.status, r.uploader, r.pulled_at) for r in rows] == [("이도령", "waiting", "김영업", NOW), ("박영희", "waiting", "김영업", NOW)]
    # 같은 카드가 다시 와도 (ack 가 닿지 않았던 경우) 두 번 넣지 않고 지우게 한다
    again = FakeInbox([raw_card(1)])
    assert card_inbox.pull_once(db, URL, TOKEN, again, NOW) == {"pulled": 1, "added": 0, "acked": 1}
    assert db.scalar(select(func.count()).select_from(PendingCard)) == 2


def test_pull_failures_do_not_ack(app, db):
    broken = FakeInbox([raw_card(1)], fail="GET")
    with pytest.raises(PullError):
        card_inbox.pull_once(db, URL, TOKEN, broken, NOW)
    assert [m for m, _u, _b in broken.calls] == ["GET"]
    for reply in ({"cards": "x"}, {}):
        calls = []

        def call(method, url, token, body, reply=reply, calls=calls):
            calls.append(method)
            return reply

        with pytest.raises(PullError):
            card_inbox.pull_once(db, URL, TOKEN, call, NOW)
        assert calls == ["GET"]
    bad_only = FakeInbox([raw_card(1, id="nope"), {"x": 1}])
    assert card_inbox.pull_once(db, URL, TOKEN, bad_only, NOW) == {"pulled": 2, "added": 0, "acked": 0}
    assert [m for m, _u, _b in bad_only.calls] == ["GET"]  # 모양이 틀린 카드는 지우게 하지도 않는다 (수신함에서 7일 뒤 사라진다)


def test_pull_db_error_rolls_back_and_skips_ack(app, db, monkeypatch):
    fake = FakeInbox([raw_card(1)])

    def boom():
        raise RuntimeError("disk")

    monkeypatch.setattr(db, "commit", boom)
    with pytest.raises(RuntimeError):
        card_inbox.pull_once(db, URL, TOKEN, fake, NOW)
    assert [m for m, _u, _b in fake.calls] == ["GET"]


def test_run_records_status_without_card_contents(inbox_on, db, caplog):
    caplog.set_level(logging.INFO)
    fake = FakeInbox([raw_card(1)])
    result = card_inbox.run(inbox_on, NOW, token_reader=lambda: TOKEN, call=fake)
    assert result["ok"] and (result["added"], result["acked"]) == (1, 1)
    db.expire_all()
    stored = db.get(AppSetting, card_inbox.STATUS_KEY).value
    assert stored["ok"] and stored["added"] == 1 and stored["at"] == "2026-12-15T10:00:00"
    text = json.dumps(stored, ensure_ascii=False) + caplog.text
    for secret in ("이도령", "가평군청", "2222", "korea.kr", TOKEN):
        assert secret not in text


def test_run_without_token_or_with_error_keeps_going(inbox_on, db, caplog):
    fake = FakeInbox([raw_card(1)])
    out = card_inbox.run(inbox_on, NOW, token_reader=lambda: None, call=fake)
    assert not out["ok"] and "SolBox/card-inbox" in out["error"] and fake.calls == []
    out = card_inbox.run(inbox_on, NOW, token_reader=lambda: TOKEN, call=FakeInbox([], fail="GET"))
    assert not out["ok"] and "닿지 못했어요" in out["error"]
    db.expire_all()
    assert db.get(AppSetting, card_inbox.STATUS_KEY).value["error"] == out["error"]
    assert TOKEN not in caplog.text


def test_run_skips_when_another_pull_is_running(inbox_on):
    card_inbox._LOCK.acquire()
    try:
        assert card_inbox.run(inbox_on, NOW, token_reader=lambda: TOKEN, call=FakeInbox([])) is None
    finally:
        card_inbox._LOCK.release()


def test_tidy_expires_old_waiting_and_drops_old_decided(app, db):
    old = PendingCard(inbox_id="c_old0000001", name="오래됨", company="회사", phones=["010-1111-2222"], pulled_at=NOW - timedelta(days=31))
    fresh = PendingCard(inbox_id="c_new0000001", name="새것", phones=["010-1111-3333"], pulled_at=NOW - timedelta(days=2))
    done = PendingCard(inbox_id="c_done000001", status=PendingCard.DISMISSED, decided_at=NOW - timedelta(days=91), pulled_at=NOW - timedelta(days=95))
    db.add_all([old, fresh, done])
    db.commit()
    assert card_inbox.tidy(db, NOW) == 2
    db.expire_all()
    rows = {r.inbox_id: r for r in db.scalars(select(PendingCard))}
    assert set(rows) == {"c_old0000001", "c_new0000001"}
    assert (rows["c_old0000001"].status, rows["c_old0000001"].name, rows["c_old0000001"].phones) == ("expired", "", [])
    assert rows["c_new0000001"].status == "waiting"


# ---------- 실제 HTTP (127.0.0.1) ----------


class _Handler(BaseHTTPRequestHandler):
    seen: list[dict] = []
    mode = "ok"

    def log_message(self, *a):  # noqa: ANN002
        pass

    def _reply(self):
        type(self).seen.append({"path": self.path, "auth": self.headers.get("authorization"), "method": self.command})
        if self.mode == "redirect":
            self.send_response(302)
            self.send_header("location", "http://127.0.0.1:9/steal")
            self.end_headers()
            return
        if self.mode == "big":
            body = b"[" + b"1," * 600_000 + b"1]"
        elif self.mode == "401":
            self.send_response(401)
            self.end_headers()
            return
        else:
            body = json.dumps({"cards": [raw_card(1)]} if self.command == "GET" else {"deleted": ["c_abcdefgh0001"]}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _reply


@pytest.fixture
def local_inbox():
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    _Handler.seen, _Handler.mode = [], "ok"
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()
    t.join(5)


def test_http_call_end_to_end(app, db, local_inbox):
    assert card_inbox.pull_once(db, local_inbox, TOKEN, now=NOW) == {"pulled": 1, "added": 1, "acked": 1}
    assert [(s["method"], s["path"], s["auth"]) for s in _Handler.seen] == [
        ("GET", "/pc/pull?limit=20", f"Bearer {TOKEN}"), ("POST", "/pc/ack", f"Bearer {TOKEN}")]


@pytest.mark.parametrize("mode,words", [("redirect", "302"), ("big", "너무 커요"), ("401", "토큰")])
def test_http_call_refuses_redirects_big_bodies_and_reports_401(local_inbox, mode, words):
    _Handler.mode = mode
    with pytest.raises(PullError) as e:
        card_inbox.http_call("GET", local_inbox + "/pc/pull?limit=20", TOKEN)
    assert words in str(e.value) and TOKEN not in str(e.value)
    assert all(s["path"] != "/steal" for s in _Handler.seen)


# ---------- 설정·스케줄러 ----------


def _config(tmp_path, extra: str):
    p = tmp_path / "config.toml"
    p.write_text(f'data_dir = "data"\nsecret_key = "s3cret-long-value"\n{extra}\n', encoding="utf-8")
    return p


def test_settings(tmp_path):
    s = load_settings(_config(tmp_path, ""))
    assert (s.card_inbox_url, s.card_inbox_interval_min) == ("", 10)
    s = load_settings(_config(tmp_path, f'card_inbox_url = "{URL}/"\ncard_inbox_interval_min = 5'))
    assert (s.card_inbox_url, s.card_inbox_interval_min) == (URL, 5)
    for bad in ('card_inbox_url = "http://card-inbox.example.workers.dev"', "card_inbox_url = 3",
                "card_inbox_interval_min = 0", "card_inbox_interval_min = true", "card_inbox_interval_min = 5000"):
        with pytest.raises(SystemExit):
            load_settings(_config(tmp_path, bad))


def test_scheduler_runs_on_start_then_every_interval(inbox_on, monkeypatch):
    runs = []
    def fake_run(app, now, token_reader=None, call=None):
        runs.append(now)
        card_inbox._last_try = now
        return {"ok": True}

    monkeypatch.setattr(card_inbox, "run", fake_run)
    assert "card_inbox" in scheduler.tick(inbox_on, NOW)
    assert "card_inbox" not in scheduler.tick(inbox_on, NOW + timedelta(minutes=9))
    assert "card_inbox" in scheduler.tick(inbox_on, NOW + timedelta(minutes=10))
    assert runs == [NOW, NOW + timedelta(minutes=10)]


def test_scheduler_off_without_url(app, monkeypatch):
    card_inbox.reset_for_tests()
    monkeypatch.setattr(card_inbox, "run", lambda *a, **k: pytest.fail("꺼져 있으면 부르지 않는다"))
    assert "card_inbox" not in scheduler.tick(app, NOW)
    assert card_inbox.pull_now(app) is None


# ---------- MCP 등록 대기 ----------


def _cards(app, write=False) -> CardTools:
    return CardTools(SolboxTools(app.state.session_factory, app.state.mirror, "kim", write_enabled=write))


def _waiting(db, n=1, **over) -> PendingCard:
    values = dict(inbox_id=f"c_waiting{n:05d}", name="이도령", company="가평군청", title="기획예산과 주무관",
                  phones=["031-580-0000", "010-2222-3333"], emails=["lee@korea.kr"], uploader="김영업", pulled_at=NOW)
    values.update(over)
    card = PendingCard(**values)
    db.add(card)
    db.commit()
    return card


def test_split_phones():
    assert split_phones(["031-580-0000", "010-2222-3333"]) == ("010-2222-3333", "031-580-0000")
    assert split_phones(["+82 10-1234-5678"]) == ("+82 10-1234-5678", "")
    assert split_phones(["02-555-1234"]) == ("", "02-555-1234")
    assert split_phones([]) == ("", "")


def test_list_masks_and_suggests(app, db, kim):
    assert _cards(app).list_pending_cards() == "등록 대기 중인 명함이 없어요."
    card = _waiting(db)
    out = _cards(app).list_pending_cards()
    assert f"[대기 #{card.id}] 이도령 — 가평군청" in out and "010-****-3333" in out and "l***@korea.kr" in out
    assert "2222" not in out and "lee@korea.kr" not in out
    assert "등록 구분 제안: 고객" in out and "올린 사람 김영업" in out and "SOLBOX_MCP_WRITE=1" in out


def test_list_points_to_existing_company_and_person(app, db, kim):
    kt = Customer(name="KT")
    db.add(kt)
    db.flush()
    db.add(Contact(name="홍길동", phone="010-1234-5678", customer_id=kt.id))
    db.commit()
    a = _waiting(db, 1, name="홍길동", company="케이티", phones=["010-1234-5678"], emails=[])
    b = _waiting(db, 2, name="새사람", company="KT", phones=["010-9999-8888"], emails=[])
    out = _cards(app, write=True).list_pending_cards()
    first, second = out.split(f"[대기 #{b.id}]")
    assert f"[대기 #{a.id}]" in first and "같은 사람이 있어요" in first
    assert f"company_id={kt.id}" in second and "add_contact" in second


def test_confirm_needs_write_switch(app, db, kim):
    card = _waiting(db)
    assert _cards(app).confirm_pending_card(card.id, "dismiss") == f"⚠ {WRITE_OFF}"
    db.expire_all()
    assert db.get(PendingCard, card.id).status == "waiting"


def test_confirm_new_company_registers_and_blanks_card(app, db, kim):
    card = _waiting(db)
    out = _cards(app, write=True).confirm_pending_card(card.id, "새 회사", company_kind="고객")
    assert "등록했어요" in out and f"등록 대기 #{card.id}: 처리했어요" in out
    db.expire_all()
    c = db.scalar(select(Customer).where(Customer.name == "가평군청"))
    assert [(p.name, p.title, p.phone, p.office_phone, p.email) for p in c.contacts] == [
        ("이도령", "기획예산과 주무관", "010-2222-3333", "031-580-0000", "lee@korea.kr")]
    done = db.get(PendingCard, card.id)
    assert (done.status, done.decided_by, done.name, done.phones, done.emails) == ("registered", "kim", "", [], [])
    assert "가평군청" in done.result and "/" not in done.result
    again = _cards(app, write=True).confirm_pending_card(card.id, "dismiss")
    assert again.startswith("⚠") and "이미 처리했어요" in again


def test_confirm_new_company_stops_on_near_match(app, db, kim):
    db.add(Customer(name="KT"))
    db.commit()
    card = _waiting(db, company="케이티", phones=["010-7777-6666"], emails=[])
    out = _cards(app, write=True).confirm_pending_card(card.id, "new_company", company_kind="고객")
    assert out.startswith("등록하지 않았어요") and "그대로 기다려요" in out
    db.expire_all()
    assert db.get(PendingCard, card.id).status == "waiting" and db.scalar(select(func.count()).select_from(Customer)) == 1


def test_confirm_add_contact_and_dismiss(app, db, kim):
    kt = Customer(name="KT")
    db.add(kt)
    db.commit()
    a = _waiting(db, 1, company="KT")
    b = _waiting(db, 2, name="안내원", phones=["010-5555-4444"])
    tools = _cards(app, write=True)
    assert "company_id" in tools.confirm_pending_card(a.id, "add_contact", company_kind="고객")
    out = tools.confirm_pending_card(a.id, "담당자 추가", company_kind="고객", company_id=kt.id)
    assert out.startswith("담당자를 더했어요")
    assert tools.confirm_pending_card(b.id, "넘김").startswith("등록하지 않고 넘겼어요")
    db.expire_all()
    person = db.scalar(select(Contact).where(Contact.customer_id == kt.id))
    assert (person.name, person.phone) == ("이도령", "010-2222-3333") and "명함 수신함 (김영업, 2026-12-15)" in person.note
    assert [db.get(PendingCard, x.id).status for x in (a, b)] == ["registered", "dismissed"]
    assert db.get(PendingCard, b.id).name == ""
    assert "결정 값을 알 수 없어요" in tools.confirm_pending_card(b.id, "지우기")
    assert "찾을 수 없어요" in tools.confirm_pending_card(999, "dismiss")


def test_confirm_without_kind_or_company(app, db, kim):
    tools = _cards(app, write=True)
    card = _waiting(db, company="")
    assert "company_kind" in tools.confirm_pending_card(card.id, "new_company")
    assert "회사 이름이 없어요" in tools.confirm_pending_card(card.id, "new_company", company_kind="파트너")


def test_protocol_lists_card_tools_by_switch(app, db, kim):
    from mcp import Client

    tools = SolboxTools(app.state.session_factory, app.state.mirror, "kim", write_enabled=False)

    async def names():
        async with Client(mcp_server.build_server(tools)) as client:
            return {t.name for t in (await client.list_tools()).tools}

    got = asyncio.run(names())
    assert "list_pending_cards" in got and "confirm_pending_card" not in got
    tools.write_enabled = True
    assert {"list_pending_cards", "confirm_pending_card"} <= asyncio.run(names())


def test_user_is_still_checked(app, db):
    make_user(db, "kim", name="김영업")
    db.execute(User.__table__.update().values(is_active=False))
    db.commit()
    assert "사용이 중지된 계정" in _cards(app).list_pending_cards()
