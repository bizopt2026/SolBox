"""MCP 의 명함 수신함 '등록 대기' 도구 (2026-12-15): 수신함에서 가져온 명함(`pending_cards`, app/card_inbox.py)을 보고,
사람이 확인한 뒤에만 등록한다.

- `list_pending_cards` (조회): 기다리는 명함마다 이름·회사·직함·가린 전화·가린 이메일·올린 사람·날짜, 솔박스의 같거나 비슷한 기록,
  등록 구분 제안(지자체·공공기관·KT → 고객, 나머지 → 사용자에게 물어봄)을 보인다.
- `confirm_pending_card` (쓰기, `SOLBOX_MCP_WRITE=1` 일 때만): 사용자가 확인한 결정 하나를 한다.
  new_company → `register_company` 와 같은 길(비슷한 기록이 있으면 등록하지 않고 멈춘다), add_contact → 기존 회사에 담당자,
  dismiss → 등록하지 않고 넘김. 등록에 성공하거나 넘겼을 때만 카드를 '처리' 로 두고 명함 내용을 지운다.
- 값은 카드에 저장된 그대로 쓴다 (Claude 가 전화·이메일을 다시 주지 않는다: 결과에 가린 값만 보이므로).
- 이 모듈은 로그를 남기지 않는다. MCP 는 수신함과 통신하지 않는다 (가져오기는 웹 서버의 스케줄러만 한다).
"""
from __future__ import annotations

import re
from datetime import datetime

from sqlalchemy import inspect, select

from app import ontology
from app.mcp_people import FIND_LIMIT, PeopleTools, _company_code, _person_line, _ref, _strong, _url, classify_text
from app.mcp_tools import SolboxTools, ToolProblem, clamp, mask_email, mask_phone
from app.models import PendingCard

LIST_LIMIT = 10
DECISIONS = {
    "new_company": ("새 회사", "새회사", "new_company", "register", "register_company"),
    "add_contact": ("담당자 추가", "담당자추가", "add_contact", "contact"),
    "dismiss": ("넘김", "넘기기", "등록 안 함", "등록안함", "dismiss", "skip"),
}
NO_TABLE = "등록 대기 표가 아직 없어요: 솔박스 웹 서버를 새 버전으로 한 번 다시 시작해 주세요."
MOBILE = re.compile(r"^(?:\+?82-?|0)1[016789]")


def _pick(raw: str, choices: dict[str, tuple[str, ...]], what: str) -> str:
    key = (raw or "").strip().lower()
    for code, names in choices.items():
        if key in {n.lower() for n in names}:
            return code
    raise ToolProblem(f"{what} 값을 알 수 없어요: {raw!r}. 고를 수 있는 값: " + ", ".join(f"{n[0]}({c})" for c, n in choices.items()))


def split_phones(phones: list[str]) -> tuple[str, str]:
    """(휴대폰, 사무실 전화): 010·011·016~019 로 시작하는 첫 번호가 휴대폰, 나머지 첫 번호가 사무실."""
    mobile = next((p for p in phones if MOBILE.match(re.sub(r"[\s().]", "", p))), "")
    office = next((p for p in phones if p != mobile), "")
    return mobile, office


def card_line(card: PendingCard) -> str:
    when = (card.uploaded_at or card.pulled_at)
    extra = " · ".join(x for x in (card.title, *(mask_phone(p) for p in card.phones), *(mask_email(e) for e in card.emails)) if x)
    return (f"[대기 #{card.id}] {card.name} — {card.company or '회사 없음'}" + (f" · {extra}" if extra else "")
            + f" (올린 사람 {card.uploader or '?'}, {when:%m-%d %H:%M})")


class CardTools:
    def __init__(self, tools: SolboxTools):
        self.tools = tools
        self.people = PeopleTools(tools)

    # ---- 조회 ----

    def list_pending_cards(self, limit: int = LIST_LIMIT) -> str:
        return self.tools.run(lambda: self._list(limit))

    def _list(self, limit) -> str:
        n = clamp(limit, 1, 30, LIST_LIMIT)
        with self.tools._session() as (db, _user, _viewer):
            if not inspect(db.get_bind()).has_table(PendingCard.__tablename__):
                return NO_TABLE  # 옛 웹 서버가 만든 DB (표는 웹 서버 시작 때 만든다)
            waiting = list(db.scalars(select(PendingCard).where(PendingCard.status == PendingCard.WAITING).order_by(PendingCard.pulled_at, PendingCard.id)))
            if not waiting:
                return "등록 대기 중인 명함이 없어요."
            out = [f"등록 대기 명함 {len(waiting)}장" + (f" (오래된 순 {n}장)" if len(waiting) > n else "") + ". "
                   "사용자에게 보여 주고, 장마다 등록 방법을 확인받은 뒤 confirm_pending_card 를 부르세요 (확인 없이 부르지 않아요)."]
            for card in waiting[:n]:
                out.append("\n" + card_line(card))
                phone, office = split_phones(card.phones)
                email = card.emails[0] if card.emails else ""
                same, similar, companies = self.people._match(db, card.name, card.company, " ".join((phone, office)), email)
                strong = [(o, s) for o, s in companies if _strong(s)]
                if same:
                    out.append("- 솔박스에 같은 사람이 있어요 → 보통 넘김(dismiss):")
                    out += [f"  · {_person_line(c)}" for c in same[:FIND_LIMIT]]
                elif strong:
                    o = strong[0][0]
                    out.append(f"- 회사가 솔박스에 있어요 → 담당자 추가(add_contact, company_kind={ontology.label(_company_code(o))}, company_id={o.id}) 후보:")
                    out += [f"  · {_ref(_company_code(c), c)} — {', '.join(s)} ({_url(_company_code(c), c.id)})" for c, s in strong[:FIND_LIMIT]]
                else:
                    if companies or similar:
                        out.append("- 비슷한 기록이 있어요 (같은지 사용자에게 확인):")
                        out += [f"  · {_ref(_company_code(c), c)} — {', '.join(s)}" for c, s in companies[:FIND_LIMIT]]
                        out += [f"  · {_person_line(c)}" for c in similar[:FIND_LIMIT]]
                    else:
                        out.append("- 솔박스에 없어요 (사람·회사 모두).")
                    if card.company:
                        out.append("- " + classify_text(card.company, email) + " → 새 회사(new_company)")
            if not self.tools.write_enabled:
                out.append("\n등록하려면 쓰기를 켠 MCP(SOLBOX_MCP_WRITE=1)가 필요해요.")
            return "\n".join(out)

    # ---- 쓰기 (SOLBOX_MCP_WRITE=1, 사용자가 확인한 뒤에만) ----

    def confirm_pending_card(self, card_id: int, decision: str, company_kind: str = "", company_id: int = 0) -> str:
        return self.tools._writing(lambda: self._confirm(card_id, decision, company_kind, company_id))

    def _load_waiting(self, db, card_id) -> PendingCard:
        if not inspect(db.get_bind()).has_table(PendingCard.__tablename__):
            raise ToolProblem(NO_TABLE)
        rid = clamp(card_id, 0, 2**62, 0)
        card = db.get(PendingCard, rid) if rid else None
        if card is None:
            raise ToolProblem(f"등록 대기 #{card_id}: 찾을 수 없어요.")
        if card.status != PendingCard.WAITING:
            raise ToolProblem(f"등록 대기 #{card_id}: 이미 처리했어요 ({card.result or card.status}).")
        return card

    def _confirm(self, card_id, decision, company_kind, company_id) -> str:
        code = _pick(decision, DECISIONS, "결정")
        with self.tools._session() as (db, _user, _viewer):
            card = self._load_waiting(db, card_id)
            values = dict(name=card.name, company=card.company, title=card.title, phones=list(card.phones),
                          emails=list(card.emails), uploader=card.uploader, uploaded=card.uploaded_at or card.pulled_at)
        phone, office = split_phones(values["phones"])
        email = values["emails"][0] if values["emails"] else ""
        if code == "new_company":
            if not company_kind:
                raise ToolProblem("새 회사는 company_kind(고객·파트너)를 주세요. 사용자에게 확인한 구분이에요.")
            if not values["company"]:
                raise ToolProblem("이 명함에는 회사 이름이 없어요. 넘김(dismiss)하거나 웹 화면에서 등록해 주세요.")
            done = self.people._register(company_kind, values["company"], "", "", "", values["name"], values["title"], phone, office, email)
            ok = not done.startswith("등록하지 않았어요")
            status = PendingCard.REGISTERED
        elif code == "add_contact":
            if not company_kind or not company_id:
                raise ToolProblem("담당자 추가는 company_kind(고객·파트너)와 company_id([# 번호])를 주세요.")
            note = f"명함 수신함 ({values['uploader'] or '?'}, {values['uploaded'].date().isoformat()})"
            done = self.people._add_contact(company_kind, company_id, values["name"], values["title"], phone, office, email, note)
            ok = done.startswith("담당자를 더했어요")
            status = PendingCard.REGISTERED
        else:
            done, ok, status = "등록하지 않고 넘겼어요.", True, PendingCard.DISMISSED
        if not ok:
            return done + f"\n등록 대기 #{card_id} 는 그대로 기다려요 (사용자가 다시 정하거나 넘김(dismiss))."
        result = re.sub(r"\s*\(/[^)]*\)", "", done.splitlines()[0])  # 주소 괄호는 빼고 한 줄만
        with self.tools._session(write=True) as (db, user, _viewer):
            card = self._load_waiting(db, card_id)
            card.decide(status, user.username, result, datetime.now())
            db.commit()
        return f"{done}\n등록 대기 #{card_id}: 처리했어요 (명함 내용은 대기 목록에서 지웠어요)."


# ---------- MCP 등록 ----------


def add_tools(server, tools: SolboxTools, ro) -> None:
    """`mcp_server.build_server` 가 부른다: 조회 하나, 쓰기가 켜졌으면 처리 하나."""
    from mcp.types import ToolAnnotations

    from app.mcp_people import ADD

    cards = CardTools(tools)

    def list_pending_cards(limit: int = LIST_LIMIT) -> str:
        return cards.list_pending_cards(limit)

    server.add_tool(list_pending_cards, annotations=ro, structured_output=False, description=(
        "명함 수신함에서 가져와 등록을 기다리는 명함 목록 (오래된 순). 장마다 이름·회사·직함·가린 전화·이메일·올린 사람, "
        "솔박스의 같은 사람·같은 회사·비슷한 기록, 등록 구분 제안(지자체·공공기관·KT → 고객, 나머지 → 사용자에게 물어봄)을 준다. "
        f"limit 기본 {LIST_LIMIT}, 최대 30."))
    if not tools.write_enabled:
        return

    def confirm_pending_card(card_id: int, decision: str, company_kind: str = "", company_id: int = 0) -> str:
        return cards.confirm_pending_card(card_id, decision, company_kind, company_id)

    server.add_tool(confirm_pending_card, annotations=ToolAnnotations(**ADD), structured_output=False, description=(
        "등록 대기 명함 한 장을 처리한다. 사용자가 그 명함의 처리 방법을 확인한 뒤에만 부른다. card_id: [대기 # 번호]. "
        "decision: 새 회사(new_company, company_kind 고객·파트너 필요) / 담당자 추가(add_contact, company_kind 와 company_id 필요) / "
        "넘김(dismiss, 등록하지 않음). 이름·전화·이메일은 명함에 저장된 값을 그대로 쓴다. 새 회사는 register_company 와 같이 "
        "같거나 비슷한 기록이 있으면 등록하지 않고 멈춘다 (건너뛰는 인자는 없다). 등록하거나 넘기면 대기 목록에서 명함 내용을 지운다."))
