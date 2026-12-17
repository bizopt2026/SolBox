"""명함 수신함 '등록 대기' (명령줄 `python -m app.cli card-pending`·`card-done`): 수신함에서 가져온 명함(`pending_cards`,
app/card_inbox.py)을 보고, 사람이 웹 화면에서 등록하거나 넘긴 뒤 처리 표시를 한다.

- 2026-12-16 MCP 서버를 없애며 MCP 의 `list_pending_cards`·`confirm_pending_card` 를 다시 만들었다 (PR #27 의 MCP 판 대신).
  등록(새 고객·파트너·담당자)은 명령줄에서 하지 않는다: 사람이 솔박스 웹 화면에서 한다 (명함 확인 `card_lookup` 과 같은 원칙).
- `card-pending` (읽기): 기다리는 명함마다 이름·회사·직함·가린 전화·가린 이메일·올린 사람·날짜, 솔박스의 같거나 비슷한 기록,
  등록 구분 제안(지자체·공공기관·KT → 고객, 나머지 → 사용자에게 물어봄), 등록할 웹 화면 주소를 보인다.
- `card-done` (쓰기): '등록함' 은 솔박스에 그 사람(같은 전화·이메일, 또는 같은 회사의 같은 이름)이 있을 때만 받는다.
  '넘김' 은 등록하지 않고 끝낸다. 처리하면 카드의 명함 내용을 바로 지우고 결과 한 줄(등록된 담당자 번호·이름)만 남긴다.
- 이 모듈은 로그를 남기지 않는다. 명령줄은 수신함과 통신하지 않는다 (가져오기는 웹 서버의 스케줄러만 한다).
"""
from __future__ import annotations

import re
from datetime import datetime

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from app import card_lookup as cl
from app.models import PendingCard

LIST_LIMIT = 10
LIST_MAX = 30
OUTCOMES = {
    "registered": ("등록함", "등록", "registered", "done"),
    "dismissed": ("넘김", "넘기기", "등록 안 함", "등록안함", "dismissed", "dismiss", "skip"),
}
NO_TABLE = "등록 대기 표가 아직 없어요: 솔박스 웹 서버를 새 버전으로 한 번 다시 시작해 주세요."
MOBILE = re.compile(r"^(?:\+?82-?|0)1[016789]")
NEW_URL = {"customer": "/customers/new", "partner": "/partners/new"}


class PendingProblem(Exception):
    """처리하지 못하는 이유 (사람에게 그대로 보여 준다)."""


def split_phones(phones: list[str]) -> tuple[str, str]:
    """(휴대폰, 사무실 전화): 010·011·016~019 로 시작하는 첫 번호가 휴대폰, 나머지 첫 번호가 사무실."""
    mobile = next((p for p in phones if MOBILE.match(re.sub(r"[\s().]", "", p))), "")
    office = next((p for p in phones if p != mobile), "")
    return mobile, office


def card_line(card: PendingCard) -> str:
    when = card.uploaded_at or card.pulled_at
    extra = " · ".join(x for x in (card.title, *(cl.mask_phone(p) for p in card.phones), *(cl.mask_email(e) for e in card.emails)) if x)
    return (f"[대기 #{card.id}] {card.name} — {card.company or '회사 없음'}" + (f" · {extra}" if extra else "")
            + f" (올린 사람 {card.uploader or '?'}, {when:%m-%d %H:%M})")


def _has_table(db: Session) -> bool:
    return inspect(db.get_bind()).has_table(PendingCard.__tablename__)


def _match(db: Session, card: PendingCard):
    email = card.emails[0] if card.emails else ""
    return cl._match(db, card.name, card.company, ", ".join(card.phones), " ".join(card.emails)), email


def list_pending(db: Session, limit: int = LIST_LIMIT) -> str:
    if not _has_table(db):
        return NO_TABLE  # 옛 웹 서버가 만든 DB (표는 웹 서버 시작 때 만든다)
    n = max(1, min(int(limit or LIST_LIMIT), LIST_MAX))
    waiting = list(db.scalars(select(PendingCard).where(PendingCard.status == PendingCard.WAITING)
                              .order_by(PendingCard.pulled_at, PendingCard.id)))
    if not waiting:
        return "등록 대기 중인 명함이 없어요."
    out = [f"등록 대기 명함 {len(waiting)}장" + (f" (오래된 순 {n}장)" if len(waiting) > n else "") + ". "
           "사용자에게 보여 주고, 장마다 등록 방법을 확인받은 뒤 사용자가 웹 화면에서 등록하거나 넘겨요. "
           "끝나면 card-done 으로 처리 표시를 해요."]
    for card in waiting[:n]:
        out.append("\n" + card_line(card))
        (same, similar, companies), email = _match(db, card)
        strong = [(o, s) for o, s in companies if cl._strong(s)]
        if same:
            out.append("- 솔박스에 같은 사람이 있어요 → 보통 넘김:")
            out += [f"  · {cl._person_line(c)}" for c in same[:cl.FIND_LIMIT]]
        elif strong:
            out.append("- 회사가 솔박스에 있어요 → 그 회사 화면에서 담당자 추가:")
            out += [f"  · {cl._ref(cl._company_code(c), c)} — {', '.join(s)} "
                    f"(/contacts/new?{cl._company_code(c)}_id={c.id})" for c, s in strong[:cl.FIND_LIMIT]]
        else:
            if companies or similar:
                out.append("- 비슷한 기록이 있어요 (같은지 사용자에게 확인):")
                out += [f"  · {cl._ref(cl._company_code(c), c)} — {', '.join(s)} ({cl._url(cl._company_code(c), c.id)})"
                        for c, s in companies[:cl.FIND_LIMIT]]
                out += [f"  · {cl._person_line(c)}" for c in similar[:cl.FIND_LIMIT]]
            else:
                out.append("- 솔박스에 없어요 (사람·회사 모두).")
            if card.company:
                code, _reason = cl.classify(card.company, email)
                where = NEW_URL["customer"] if code == cl.SUGGEST_CUSTOMER else "고객 " + NEW_URL["customer"] + " 또는 파트너 " + NEW_URL["partner"]
                out.append(f"- {cl.classify_text(card.company, email)} → 새 회사 등록 ({where})")
    return "\n".join(out)


def _pick(raw: str) -> str:
    key = (raw or "").strip().lower()
    for code, names in OUTCOMES.items():
        if key in {n.lower() for n in names}:
            return code
    raise PendingProblem(f"처리 값을 알 수 없어요: {raw!r}. 고를 수 있는 값: 등록함, 넘김")


def mark_done(db: Session, who: str, card_id: int, outcome: str, now: datetime | None = None) -> str:
    """처리 표시. '등록함' 은 솔박스에 그 사람이 있어야 받는다. 처리하면 명함 내용을 지운다."""
    code = _pick(outcome)
    if not _has_table(db):
        raise PendingProblem(NO_TABLE)
    card = db.get(PendingCard, card_id) if card_id and card_id > 0 else None
    if card is None:
        raise PendingProblem(f"등록 대기 #{card_id}: 찾을 수 없어요.")
    if card.status != PendingCard.WAITING:
        raise PendingProblem(f"등록 대기 #{card_id}: 이미 처리했어요 ({card.result or card.status}).")
    if code == "registered":
        (same, _similar, _companies), _email = _match(db, card)
        if not same:
            raise PendingProblem(f"등록 대기 #{card_id}: 솔박스에서 이 사람을 찾지 못했어요. 웹 화면에서 먼저 등록한 뒤 다시 해 주세요 "
                                 "(등록하지 않을 거면 '넘김').")
        person = same[0]
        result = f"등록됨: [담당자 #{person.id}] {person.name}"
        status = PendingCard.REGISTERED
    else:
        result, status = "등록하지 않고 넘겼어요", PendingCard.DISMISSED
    card.decide(status, who, result, now or datetime.now())
    db.commit()
    return f"등록 대기 #{card_id}: 처리했어요 ({result}). 대기 목록에서 명함 내용을 지웠어요."
