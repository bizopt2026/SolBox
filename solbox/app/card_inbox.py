"""명함 수신함 가져오기 (2026-12-15): 직원들이 휴대폰 Claude 로 올린 명함을 바깥 수신함(card-inbox, Cloudflare)에서 가져와
'등록 대기'(`pending_cards`)에 넣는다. 등록은 사람이 확인한 뒤에만 한다 (명령줄 `card-pending` 으로 보고 웹 화면에서 등록한 뒤 `card-done`).

- 연결은 회사 PC → 수신함 `https` 로 **나가는 요청만** 한다. PC 에 들어오는 포트를 열지 않는다.
- 토큰(`ipc_…`)은 `config.toml`·`.env` 가 아니라 **Windows 자격 증명 관리자**(일반 자격 증명, 주소 `SolBox/card-inbox`)에서 읽는다.
  Windows 가 아니거나 없으면 가져오지 않는다.
- 순서: `GET /pc/pull?limit=20` → 한 트랜잭션으로 `pending_cards` 에 넣고 커밋 → 넣었거나 이미 있던 id 만 `POST /pc/ack`
  (수신함에서 지운다). 중간에 실패하면 ack 하지 않아 다음에 다시 받는다 (같은 수신함 id 는 한 번만 들어간다).
- 받은 값은 신뢰하지 않는다: 모양을 확인하고 5칸(이름·회사·직함·전화·이메일)만, 길이를 잘라 넣는다.
- 기록(로그·상태)에는 건수·시각·오류 종류만 남기고 명함 내용·토큰은 남기지 않는다.
- 스케줄러(`app/scheduler.py`)가 1분마다 부르고, `card_inbox_url` 이 있을 때 `card_inbox_interval_min`(기본 10분)마다 가져온다.
  서버를 켠 뒤 첫 점검에서 한 번 가져온다. "지금 가져오기" 는 `pull_now(app)`.
"""
from __future__ import annotations

import json
import logging
import re
import ssl
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AppSetting, PendingCard

log = logging.getLogger(__name__)

CRED_TARGET = "SolBox/card-inbox"  # Windows 자격 증명 관리자의 일반 자격 증명 주소
STATUS_KEY = "card_inbox_status"  # {"at", "ok", "pulled", "added", "acked", "error"} (명함 내용 없음)
PULL_LIMIT = 20
MAX_BODY = 1_000_000  # 받는 응답 상한 (바이트)
TIMEOUT_S = 15
ID_RE = re.compile(r"^c_[a-z0-9]{8,40}$")
TOKEN_RE = re.compile(r"^ipc_[A-Za-z0-9_-]{20,200}$")
MAX_PHONES, MAX_EMAILS = 3, 2
DECIDED_KEEP = timedelta(days=90)  # 처리한 카드의 흔적(내용은 이미 지움)
WAITING_KEEP = timedelta(days=30)  # 30일 넘게 아무도 처리하지 않은 등록 대기는 내용을 지운다
_LOCK = threading.Lock()
_last_try: datetime | None = None  # 이 프로세스에서 마지막으로 가져오기를 시도한 때 (None 이면 서버를 켠 뒤 아직 안 함)


class PullError(Exception):
    """가져오기 실패 (네트워크·응답 모양·토큰). 글에는 명함 내용·토큰을 넣지 않는다."""


# ---------- 토큰 (Windows 자격 증명 관리자) ----------


def read_token() -> str | None:
    """Windows 자격 증명 관리자에서 회사 PC 토큰을 읽는다. Windows 가 아니거나 없거나 모양이 틀리면 None."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]

        class CREDENTIALW(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                ("LastWritten", FILETIME), ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR),
            ]

        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        cred = ctypes.POINTER(CREDENTIALW)()
        if not advapi.CredReadW(CRED_TARGET, 1, 0, ctypes.byref(cred)):  # 1 = CRED_TYPE_GENERIC
            return None
        try:
            blob = ctypes.string_at(cred.contents.CredentialBlob, cred.contents.CredentialBlobSize)
        finally:
            advapi.CredFree(cred)
    except (OSError, AttributeError, ValueError):
        return None
    return token_from_blob(blob)


def token_from_blob(blob: bytes) -> str | None:
    """자격 증명 관리자 화면·cmdkey 는 암호를 UTF-16LE 로 저장한다. 다른 도구가 UTF-8 로 넣었어도 읽는다."""
    for enc in ("utf-16-le", "utf-8"):
        try:
            text = blob.decode(enc).strip().strip("\x00")
        except UnicodeDecodeError:
            continue
        if TOKEN_RE.match(text):
            return text
    return None


# ---------- 받은 값 다듬기 ----------


def _text(v, limit: int) -> str:
    if not isinstance(v, str):
        return ""
    return " ".join(re.sub(r"[\x00-\x1f\x7f-\x9f  ]", " ", v).split())[:limit]


def _list(v, limit: int, item_limit: int) -> list[str]:
    if not isinstance(v, list):
        return []
    return [t for t in (_text(x, item_limit) for x in v[:limit * 3]) if t][:limit]


def clean_card(raw) -> dict | None:
    """수신함 카드 하나를 5칸으로 다듬는다. 모양이 틀리면 None (그 카드는 넣지도 ack 하지도 않는다)."""
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not ID_RE.match(raw["id"]):
        return None
    card = dict(
        inbox_id=raw["id"],
        name=_text(raw.get("name"), 100),
        company=_text(raw.get("company"), 200),
        title=_text(raw.get("title"), 200),
        phones=_list(raw.get("phones"), MAX_PHONES, 40),
        emails=[e.lower() for e in _list(raw.get("emails"), MAX_EMAILS, 200)],
        uploader=_text(up.get("display") if isinstance(up := raw.get("uploader"), dict) else up, 60),  # 수신함은 {"id", "display"}
        uploaded_at=None,
    )
    if not card["name"] or not (card["phones"] or card["emails"]):
        return None
    when = raw.get("uploaded_at")
    if isinstance(when, str):
        try:
            card["uploaded_at"] = datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone().replace(tzinfo=None)
        except ValueError:
            pass
    return card


# ---------- 수신함과 주고받기 ----------


def check_url(url: str) -> str:
    """https 만 (시험·개발은 http://127.0.0.1·localhost). 끝 / 는 뗀다."""
    u = (url or "").strip().rstrip("/")
    p = urllib.parse.urlsplit(u)
    local = p.scheme == "http" and p.hostname in ("127.0.0.1", "localhost")
    if not (p.scheme == "https" or local) or not p.hostname or p.query or p.fragment or p.username or p.password:
        raise PullError("card_inbox_url 은 https://card-inbox.<계정>.workers.dev 모양이어야 해요")
    return u


def http_call(method: str, url: str, token: str, body: dict | None = None) -> dict:
    """한 번 주고받는다. 응답은 JSON 객체여야 한다. 리다이렉트는 따라가지 않는다 (토큰을 다른 곳에 보내지 않게)."""

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):  # noqa: ANN002, ANN003
            return None

    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "authorization": f"Bearer {token}", "accept": "application/json", "user-agent": "solbox-card-inbox",
        **({"content-type": "application/json"} if data is not None else {}),
    })
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    try:
        with opener.open(req, timeout=TIMEOUT_S) as resp:
            raw = resp.read(MAX_BODY + 1)
    except urllib.error.HTTPError as e:
        e.close()  # 응답 소켓을 닫는다
        raise PullError(f"수신함이 {e.code} 으로 거절했어요" + (" (토큰을 확인해 주세요)" if e.code == 401 else "")) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise PullError(f"수신함에 닿지 못했어요 ({type(getattr(e, 'reason', e)).__name__})") from None
    if len(raw) > MAX_BODY:
        raise PullError("수신함 응답이 너무 커요")
    try:
        out = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise PullError("수신함 응답이 JSON 이 아니에요") from None
    if not isinstance(out, dict):
        raise PullError("수신함 응답 모양이 달라요")
    return out


Caller = Callable[[str, str, str, dict | None], dict]


def pull_once(db: Session, base_url: str, token: str, call: Caller = http_call, now: datetime | None = None) -> dict:
    """가져와 넣고 ack 한다. 돌려주는 값: {"pulled", "added", "acked"}. 실패하면 PullError (ack 하지 않음)."""
    now = now or datetime.now()
    base = check_url(base_url)
    got = call("GET", f"{base}/pc/pull?limit={PULL_LIMIT}", token, None)
    raw_cards = got.get("cards")
    if not isinstance(raw_cards, list):
        raise PullError("수신함 응답 모양이 달라요")
    cards = [c for c in (clean_card(r) for r in raw_cards[:PULL_LIMIT * 2]) if c]
    if not cards:
        return {"pulled": len(raw_cards), "added": 0, "acked": 0}
    ids = [c["inbox_id"] for c in cards]
    have = set(db.scalars(select(PendingCard.inbox_id).where(PendingCard.inbox_id.in_(ids))))
    added = 0
    try:
        for c in cards:
            if c["inbox_id"] in have:
                continue
            db.add(PendingCard(**c, status=PendingCard.WAITING, pulled_at=now))
            have.add(c["inbox_id"])
            added += 1
        db.commit()  # 커밋한 뒤에만 ack 한다 (넣기 전에 지우면 잃어버린다)
    except Exception:
        db.rollback()
        raise
    done = call("POST", f"{base}/pc/ack", token, {"ids": ids})
    acked = done.get("deleted")
    return {"pulled": len(raw_cards), "added": added, "acked": len(acked) if isinstance(acked, list) else 0}


def tidy(db: Session, now: datetime) -> int:
    """처리한 카드의 흔적을 90일 뒤 지우고, 30일 넘게 기다린 카드는 내용을 지우고 '만료' 로 둔다. 바꾼 수."""
    n = 0
    for card in db.scalars(select(PendingCard).where(PendingCard.status == PendingCard.WAITING, PendingCard.pulled_at < now - WAITING_KEEP)):
        card.expire(now)
        n += 1
    for card in db.scalars(select(PendingCard).where(PendingCard.status != PendingCard.WAITING, PendingCard.decided_at < now - DECIDED_KEEP)):
        db.delete(card)
        n += 1
    if n:
        db.commit()
    return n


# ---------- 상태·스케줄러 ----------


def status(db: Session) -> dict:
    row = db.get(AppSetting, STATUS_KEY)
    return row.value if row is not None and isinstance(row.value, dict) else {}


def _put_status(db: Session, value: dict) -> None:
    row = db.get(AppSetting, STATUS_KEY)
    if row is None:
        db.add(AppSetting(key=STATUS_KEY, value=value))
    else:
        row.value = dict(value)
    db.commit()


def enabled(settings) -> bool:
    return bool((getattr(settings, "card_inbox_url", "") or "").strip())


def due(settings, now: datetime) -> bool:
    if not enabled(settings):
        return False
    if _last_try is None:
        return True  # 서버를 켠 뒤 첫 점검
    return now - _last_try >= timedelta(minutes=max(1, int(getattr(settings, "card_inbox_interval_min", 10) or 10)))


def run(app, now: datetime, token_reader: Callable[[], str | None] | None = None, call: Caller = http_call) -> dict | None:
    """한 번 가져온다 (다른 가져오기가 도는 중이면 None). 결과는 상태(`STATUS_KEY`)에도 남긴다. 예외를 밖으로 내보내지 않는다."""
    global _last_try
    if not _LOCK.acquire(blocking=False):
        return None
    try:
        _last_try = now
        settings = app.state.settings
        result: dict = {"at": now.isoformat(timespec="seconds"), "ok": False, "pulled": 0, "added": 0, "acked": 0, "error": ""}
        with app.state.session_factory() as db:
            try:
                tidy(db, now)
                token = (token_reader or read_token)()
                if not token:
                    raise PullError(f"Windows 자격 증명 관리자에 '{CRED_TARGET}' 토큰이 없어요")
                result.update(pull_once(db, settings.card_inbox_url, token, call, now), ok=True)
            except PullError as e:
                result["error"] = str(e)
            except Exception as e:  # noqa: BLE001  DB 오류 등: 글(값이 들 수 있다)은 남기지 않는다
                db.rollback()
                result["error"] = f"가져오기 중 오류 ({type(e).__name__})"
            try:
                _put_status(db, result)
            except Exception:  # noqa: BLE001
                db.rollback()
        if result["ok"]:
            if result["added"] or result["acked"]:
                log.info("명함 수신함: %d장 받아 %d장 새로 넣고 %d장 지웠어요", result["pulled"], result["added"], result["acked"])
        else:
            log.warning("명함 수신함 가져오기 실패: %s", result["error"])
        return result
    finally:
        _LOCK.release()


def pull_now(app, token_reader: Callable[[], str | None] | None = None, call: Caller = http_call) -> dict | None:
    """"지금 가져오기" (화면 버튼은 디자인팀 시안 뒤). 꺼져 있으면 None."""
    if not enabled(app.state.settings):
        return None
    return run(app, datetime.now(), token_reader, call)


def reset_for_tests() -> None:
    global _last_try
    _last_try = None
