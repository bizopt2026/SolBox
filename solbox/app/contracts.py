"""계약 기록 (2026-12-21, BD팀 설계 초안 "솔박스 계약 기록 설계 초안"·온톨로지 9장 "계약 기록은 만들고 견적·정산·매출은 만들지 않는다").

계약 한 건을 검토부터 만료까지 담는다. 규칙은 이 파일 한 곳이고 라우터(`routers/contracts.py`)·화면은 이것만 부른다.
- 상대방: 주 상대방 한 곳(고객 또는 파트너, `customer_id`·`partner_id` 중 하나)과 3자 계약의 추가 당사자(`extra_parties` 줄, 역할 표시).
  3자 계약을 상대방별 기록으로 쪼개지 않는다 (같은 계약이 두 번 세어진다, 설계안 추천).
- 연결: 영업기회·프로젝트가 계약을 가리킨다 (둘 다 여러 개, 연결 표 `opportunity_contracts`·`project_contracts`). 서명 뒤 변경 계약은 새 기록으로 만들어
  원 계약(`parent_id`)을 가리키고, 서명 전 판이 바뀌면 "계약서 판" 에 한 줄 더한다.
- 계약서 판(`versions` 줄)마다 검토 의견(조항·요약·등급·우리 요구)을 따로 두고 화면은 최신 판을 먼저 보인다 (설계안 추천: 회신이 오면 판끼리 대조한다).
  검토 의견을 저장하면 검토 이력(`review_log`)에 날짜·검토자·한 줄 요약(등급별 건수)이 저절로 쌓인다 (손으로 고치지 않는다).
- 상태를 바꾸면 상태 이력(`status_log`)에 날짜·누가·전후가 남는다.
- 회신 대기: 누구에게 무엇을 언제 보냈는지만 적으면 대기 일수는 화면이 센다. 알림 날짜(해지 통지 기한, 만료 30일 전)는 기간·조건에서 계산해 보이기만 한다
  (띵즈로 보내기는 아직 없다).
- 첨부는 링크·글 줄만 둔다 (파일을 솔박스에 둘지는 보안팀 검토 뒤 정한다). "보관 조건" 칸은 자리만 둔다 (보안팀 검토 대상).
- 견적·정산은 만들지 않는다. 수주 때 계약을 저절로 만들지 않는다. 수주한 영업기회 화면에서 "계약서 올리기"로 계약서를 올리면
  AI 가 기본 항목(계약 이름·발주처·계약일·기간·금액·부가세·대금 지급 조건)을 채우고 그 밖의 조항은 특이사항으로 요약한 확인 화면을 연다
  (규칙은 `app/contract_upload.py`). 사람이 고쳐 저장해야 만들어진다. 계약서 없이 "직접 입력"도 된다.
- 줄 목록(판·검토 의견·요청 자료·첨부·추가 당사자·이력)은 계약 기록의 JSON 칸이다: 따로 찾아 따라갈 대상이 아니고, 고칠 때는 새 목록을 대입한다.
  줄마다 번호(`id`)가 있어 화면에서 고친 줄을 번호로 맞춘다 (같은 번호는 고치고, 빠진 번호는 지우고, 새 줄은 만든다).
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import money, ontology, visibility
from app.idparse import parse_id
from app.models import Contract, Customer, Opportunity, Partner, Project, User
from app.ui import FieldError

NAME_MAX = 200
TEXT_MAX = 4000
ROWS_MAX = 200  # 한 목록의 줄 수 상한
EXPIRY_ALERT_DAYS = 30  # 만료 며칠 전에 알릴지 (설계안 "만료 30일 전")
WAITING_LONG_DAYS = 7  # 회신을 이만큼 넘게 기다리면 확인할 때 (상세의 다음 할 일과 같은 날수)
NOTICE_DAYS_MAX = 3650

NAME_REQUIRED = FieldError("계약 이름을 적어 주세요.", "name")
PARTY_REQUIRED = FieldError("상대방(고객 또는 파트너)을 골라 주세요.", "party")
BAD_KIND = FieldError("계약 종류를 목록에서 골라 주세요.", "kind")
BAD_ROLE = FieldError("우리 쪽 입장을 목록에서 골라 주세요.", "our_role")
BAD_STATUS = FieldError("상태를 목록에서 골라 주세요.", "status")
BAD_DATE = "날짜를 YYYY-MM-DD 로 넣어 주세요."
BAD_PERIOD = FieldError("종료일이 시작일보다 앞서요.", "end_on")
BAD_NOTICE = FieldError(f"해지 통지 기한은 0~{NOTICE_DAYS_MAX}일로 적어 주세요.", "notice_days")
BAD_PARENT = FieldError("원 계약을 목록에서 골라 주세요 (자기 자신은 고를 수 없어요).", "parent_id")


# ---- 상대방 고르기 값: "customer:12" / "partner:3" ----

def party_value(kind: str, obj_id: int | None) -> str:
    return f"{kind}:{obj_id}" if obj_id else ""


def parse_party(db: Session, raw: str) -> tuple[str, int] | None:
    kind, _, rest = (raw or "").partition(":")
    pid = parse_id(rest)
    model = {"customer": Customer, "partner": Partner}.get(kind)
    if model is None or pid is None or db.get(model, pid) is None:
        return None
    return kind, pid


def party_choices(db: Session) -> list[tuple[str, str]]:
    """상대방 고르기 항목: 고객 → 파트너 이름순 (`(값, 글)`)."""
    out = [("", "골라 주세요")]
    out += [(party_value("customer", i), f"고객 · {n}") for i, n in db.execute(select(Customer.id, Customer.name).order_by(Customer.name, Customer.id))]
    out += [(party_value("partner", i), f"파트너 · {n}") for i, n in db.execute(select(Partner.id, Partner.name).order_by(Partner.name, Partner.id))]
    return out


def counterparty(c: Contract):
    return c.customer or c.partner


def party_name(db: Session, kind: str, pid) -> str:
    model = {"customer": Customer, "partner": Partner}.get(kind)
    obj = db.get(model, pid) if model is not None and isinstance(pid, int) else None
    return obj.name if obj is not None else ""


# ---- 글·날짜 ----

def _day(text: str) -> date | None:
    text = (text or "").strip()
    if not text:
        return None
    return date.fromisoformat(text)


def _text(v, limit: int = TEXT_MAX) -> str:
    return (v or "").strip()[:limit]


def _bool3(v: str) -> bool | None:
    return {"yes": True, "no": False}.get((v or "").strip())


def bool3_value(v: bool | None) -> str:
    return "" if v is None else ("yes" if v else "no")


# ---- 기본 칸 폼 ----

FORM_FIELDS = ("name", "party", "kind", "our_role", "status", "start_on", "end_on", "amount", "currency", "vat_included", "unit_price",
               "auto_renew", "notice_days", "termination_note", "owner_user_id", "reviewers", "waiting_to", "waiting_what", "waiting_since",
               "storage_note", "memo", "parent_id", "signed_on", "payment_terms", "special_notes")


def form_of(c: Contract | None) -> dict:
    """화면 폼에 채울 글 값."""
    if c is None:
        return {f: "" for f in FORM_FIELDS} | {"status": ontology.CONTRACT_STATUS_DEFAULT, "currency": ontology.CONTRACT_CURRENCY_DEFAULT,
                                              "opportunity_ids": [], "project_ids": [], "parties": []}
    return {
        "name": c.name, "party": party_value("customer", c.customer_id) or party_value("partner", c.partner_id), "kind": c.kind, "our_role": c.our_role,
        "status": c.status, "start_on": c.start_on.isoformat() if c.start_on else "", "end_on": c.end_on.isoformat() if c.end_on else "",
        "amount": money.edit_text(c.amount), "currency": c.currency or ontology.CONTRACT_CURRENCY_DEFAULT, "vat_included": bool3_value(c.vat_included),
        "unit_price": "1" if c.unit_price else "", "auto_renew": bool3_value(c.auto_renew), "notice_days": "" if c.notice_days is None else str(c.notice_days),
        "termination_note": c.termination_note, "owner_user_id": str(c.owner_user_id or ""), "reviewers": c.reviewers,
        "waiting_to": c.waiting_to, "waiting_what": c.waiting_what, "waiting_since": c.waiting_since.isoformat() if c.waiting_since else "",
        "storage_note": c.storage_note, "memo": c.memo, "parent_id": str(c.parent_id or ""),
        "signed_on": c.signed_on.isoformat() if c.signed_on else "", "payment_terms": c.payment_terms or "", "special_notes": c.special_notes or "",
        "opportunity_ids": [o.id for o in c.opportunities], "project_ids": [p.id for p in c.projects],
        "parties": [dict(p) for p in c.extra_parties or []],
    }


def parse_form(db: Session, raw: dict, current: Contract | None = None, new_party: bool = False, user: User | None = None) -> tuple[dict, FieldError | str | None]:
    """폼 글 → 저장할 값과 오류. 값은 글 그대로도 돌려줘 오류 화면이 쓴 값을 다시 채운다 (`raw` 에 덧붙인다)."""
    v: dict = {}
    name = _text(raw.get("name"), NAME_MAX)
    if not name:
        return v, NAME_REQUIRED
    v["name"] = name
    party = ("customer", None) if new_party else parse_party(db, raw.get("party", ""))  # new_party: 상대방 고객을 저장할 때 함께 만든다 (번호는 부르는 쪽이 채운다)
    if party is None:
        return v, PARTY_REQUIRED
    v["customer_id"], v["partner_id"] = (party[1], None) if party[0] == "customer" else (None, party[1])
    kind = (raw.get("kind") or "").strip()
    if kind and kind not in ontology.CONTRACT_KINDS:
        return v, BAD_KIND
    v["kind"] = kind
    role = (raw.get("our_role") or "").strip()
    if role and role not in ontology.CONTRACT_ROLES:
        return v, BAD_ROLE
    v["our_role"] = role
    status = (raw.get("status") or ontology.CONTRACT_STATUS_DEFAULT).strip()
    if status not in ontology.CONTRACT_STATUSES:
        return v, BAD_STATUS
    v["status"] = status
    for key in ("start_on", "end_on", "waiting_since", "signed_on"):
        try:
            v[key] = _day(raw.get(key, ""))
        except ValueError:
            return v, FieldError(BAD_DATE, key)
    if v["start_on"] and v["end_on"] and v["end_on"] < v["start_on"]:
        return v, BAD_PERIOD
    try:
        v["amount"] = money.parse_amount(raw.get("amount", ""))
    except ValueError as e:
        return v, FieldError(str(e), "amount")
    v["currency"] = _text(raw.get("currency"), 10).upper() or ontology.CONTRACT_CURRENCY_DEFAULT
    v["vat_included"] = _bool3(raw.get("vat_included", ""))
    v["unit_price"] = bool(raw.get("unit_price"))
    v["auto_renew"] = _bool3(raw.get("auto_renew", ""))
    nd = (raw.get("notice_days") or "").strip()
    if nd:
        if not nd.isascii() or not nd.isdigit() or int(nd) > NOTICE_DAYS_MAX:
            return v, BAD_NOTICE
        v["notice_days"] = int(nd)
    else:
        v["notice_days"] = None
    for key in ("termination_note", "reviewers", "waiting_to", "waiting_what", "storage_note", "memo", "payment_terms", "special_notes"):
        v[key] = _text(raw.get(key))
    owner = parse_id(raw.get("owner_user_id", ""))
    v["owner_user_id"] = owner if owner is not None and db.get(User, owner) is not None else None
    parent = (raw.get("parent_id") or "").strip()
    if parent:
        pid = parse_id(parent)
        if pid is None or db.get(Contract, pid) is None or (current is not None and pid == current.id):
            return v, BAD_PARENT
        if user is not None and pid != (current.parent_id if current is not None else None) and not visibility.sees(db, user, db.get(Contract, pid)):
            return v, BAD_PARENT  # 목록에서 고를 수 있던 계약만 잇는다 (전에 이어져 있던 것을 그대로 저장하는 것은 된다)
        v["parent_id"] = pid
    else:
        v["parent_id"] = None
    return v, None


def parse_parties(db: Session, kinds: list[str], roles: list[str]) -> list[dict]:
    """추가 당사자 줄: (상대방 값, 역할). 고를 수 없는 값·빈 줄은 뺀다. 이름은 화면이 지금 이름으로 다시 읽는다 (적어 두는 것은 고칠 때 비교용)."""
    out = []
    for raw, role in zip(kinds, roles):
        party = parse_party(db, raw)
        if party is None:
            continue
        out.append({"id": len(out) + 1, "kind": party[0], "ref": party[1], "name": party_name(db, *party), "role": _text(role, 100)})
    return out[:ROWS_MAX]


def apply_values(c: Contract, values: dict, user: User | None) -> bool:
    """값을 기록에 넣는다. 상태가 바뀌면 상태 이력에 한 줄 (만들 때는 처음 상태 한 줄). 상태가 바뀌었는지 돌려준다."""
    old = c.status if c.id is not None else None
    for k, val in values.items():
        setattr(c, k, val)
    changed = old != c.status
    if changed:
        log = list(c.status_log or [])
        log.append({"at": datetime.now().isoformat(timespec="seconds"), "by": user.id if user else None, "from": old or "", "to": c.status})
        c.status_log = log[-ROWS_MAX:]
    return changed


# ---- 줄 목록 (JSON): 번호로 맞추기 ----

def _next_id(rows: list[dict]) -> int:
    return max((r.get("id", 0) for r in rows if isinstance(r.get("id"), int)), default=0) + 1


def match_rows(old: list[dict], ids: list[str], new_rows: list[dict]) -> list[dict]:
    """화면의 줄(`new_rows`, 같은 순서의 번호 `ids`)로 목록을 다시 만든다: 같은 번호는 그 줄을 고치고, 새 줄(번호 없음·모르는 번호)은 새 번호,
    빠진 번호는 지운다. 내용이 빈 줄(`None`)은 건너뛴다."""
    by_id = {r.get("id"): r for r in old if isinstance(r, dict)}
    out: list[dict] = []
    nxt = _next_id(old)
    for raw_id, row in zip(ids, new_rows):
        if row is None:
            continue
        rid = parse_id(raw_id)
        if rid is not None and rid in by_id:
            out.append({**by_id.pop(rid), **row, "id": rid})
        else:
            out.append({**row, "id": nxt})
            nxt += 1
    return out[:ROWS_MAX]


def versions(c: Contract) -> list[dict]:
    """계약서 판, 최신 판이 먼저 (받은 날 늦은 순, 같으면 나중에 더한 순)."""
    rows = [v for v in c.versions or [] if isinstance(v, dict)]
    return sorted(rows, key=lambda v: (v.get("received_on") or "", v.get("id", 0)), reverse=True)


def add_version(c: Contract, name: str, received_on: date | None, clauses: int | None, annex_received: bool) -> dict:
    rows = list(c.versions or [])
    row = {"id": _next_id(rows), "name": _text(name, NAME_MAX), "received_on": received_on.isoformat() if received_on else "",
           "clauses": clauses, "annex_received": bool(annex_received), "reviews": []}
    rows.append(row)
    c.versions = rows[-ROWS_MAX:]
    return row


def review_summary(reviews: list[dict]) -> str:
    """검토 의견 한 줄 요약: "위험 조항 5개: 치명 1, 높음 2, 중간 2" (등급 순서는 ontology.CONTRACT_GRADES)."""
    counts = Counter(r.get("grade") for r in reviews)
    parts = [f"{label} {counts[code]}" for code, label in ontology.CONTRACT_GRADES.items() if counts.get(code)]
    return f"위험 조항 {len(reviews)}개" + (f": {', '.join(parts)}" if parts else "") if reviews else "검토 의견 없음"


def save_reviews(c: Contract, version_id: int, ids: list[str], rows: list[dict | None], user: User | None) -> bool:
    """한 판의 검토 의견을 바꾸고 검토 이력에 한 줄을 더한다. 그 판이 없으면 False."""
    vs = [dict(v) for v in c.versions or []]
    target = next((v for v in vs if v.get("id") == version_id), None)
    if target is None:
        return False
    target["reviews"] = match_rows(target.get("reviews") or [], ids, rows)
    c.versions = vs
    log = list(c.review_log or [])
    log.append({"at": datetime.now().isoformat(timespec="seconds"), "by": user.id if user else None, "version": version_id,
                "version_name": target.get("name", ""), "summary": review_summary(target["reviews"])})
    c.review_log = log[-ROWS_MAX:]
    return True


def review_row(clause: str, summary: str, grade: str, ask: str) -> dict | None:
    clause, summary, ask = _text(clause, 100), _text(summary), _text(ask)
    if not (clause or summary or ask):
        return None
    return {"clause": clause, "summary": summary, "grade": grade if grade in ontology.CONTRACT_GRADES else "", "ask": ask}


def request_row(item: str, received: bool) -> dict | None:
    item = _text(item, 500)
    return {"item": item, "received": bool(received)} if item else None


def attachment_row(label: str, url: str, note: str) -> dict | None:
    label, url, note = _text(label, 200), _text(url, 2000), _text(note, 500)
    if url and not url.lower().startswith(("http://", "https://")):  # 링크는 웹 주소만 (스크립트 주소는 받지 않는다). 사내 문서함 위치는 글로 적는다
        note, url = (f"{url} {note}".strip())[:500], ""
    return {"label": label, "url": url, "note": note} if (label or url or note) else None


def rows_line(rows: list[dict]) -> str:
    """요청 자료·첨부·검토 의견 줄들을 한 줄 글로 (충돌 알림에서 저장된 줄과 쓴 줄을 견주고 보일 때)."""
    out = []
    for r in rows:
        words = [r.get("item"), "(받음)" if r.get("received") else "", r.get("clause"), r.get("summary"), ontology.CONTRACT_GRADES.get(r.get("grade")), r.get("ask"),
                 r.get("label"), r.get("url"), r.get("note")]
        out.append(" ".join(str(w) for w in words if w))
    return ", ".join(out)


# ---- 보기: 대기 일수·알림 날짜 ----

def waiting_days(c: Contract, today: date | None = None) -> int | None:
    if not c.waiting_since:
        return None
    return max(0, ((today or date.today()) - c.waiting_since).days)


@dataclass
class Alert:
    label: str
    day: date
    past: bool


def alerts(c: Contract, today: date | None = None) -> list[Alert]:
    """알림 날짜 (보이기만): 해지 통지 기한(종료일 − 통지 기한 일수), 만료 30일 전. 종료일이 없으면 없다."""
    today = today or date.today()
    out = []
    if c.end_on:
        if c.notice_days:
            d = c.end_on - timedelta(days=c.notice_days)
            out.append(Alert(f"해지 통지 기한 (종료 {c.notice_days}일 전)", d, d < today))
        d = c.end_on - timedelta(days=EXPIRY_ALERT_DAYS)
        out.append(Alert(f"만료 {EXPIRY_ALERT_DAYS}일 전", d, d < today))
    return sorted(out, key=lambda a: a.day)


class StatusNote(NamedTuple):
    """목록의 상태 밑 작은 글: "9일째 기다림", "25일 뒤 끝남". warn = 확인할 때가 됨, ending = 종료일이 가까움."""
    text: str = ""
    warn: bool = False
    ending: bool = False


def status_note(c: Contract, today: date | None = None) -> StatusNote:
    today = today or date.today()
    if c.status == "waiting" and (days := waiting_days(c, today)):
        return StatusNote(f"{days}일째 기다림", days > WAITING_LONG_DAYS)
    if c.status in ("signed", "valid") and c.end_on and 0 <= (left := (c.end_on - today).days) <= EXPIRY_ALERT_DAYS:
        return StatusNote("오늘 끝남" if left == 0 else f"{left}일 뒤 끝남", True, True)
    return StatusNote()


def amount_text(c: Contract) -> str:
    if c.unit_price and c.amount is None:
        return "단가형 (총액 없음)"
    if c.amount is None:
        return ""
    text = money.format_amount(c.amount) if (c.currency or "KRW") == "KRW" else f"{c.amount:,} {c.currency}"
    vat = {True: "부가세 포함", False: "부가세 별도"}.get(c.vat_included)
    return text + (f" · {vat}" if vat else "") + (" · 단가형" if c.unit_price else "")


# ---- 미리 채우기 (수주한 영업기회·프로젝트에서) ----

def prefill(db: Session, opportunity: Opportunity | None, project: Project | None) -> dict:
    """새 계약 폼을 영업기회·프로젝트에서 채운다: 상대방 = 그 고객, 연결 = 그 영업기회(와 이어진 프로젝트)·프로젝트, 금액 = 수주 확정 금액(없으면 예상 금액),
    이름 = 영업기회(프로젝트) 이름 + " 계약". 상태는 처음 값(검토 중)."""
    form = form_of(None)
    src = opportunity or project
    if src is None:
        return form
    form["name"] = f"{src.name} 계약"
    form["party"] = party_value("customer", src.customer_id)
    if opportunity is not None:
        form["opportunity_ids"] = [opportunity.id]
        amount = opportunity.won_amount or opportunity.amount
        form["amount"] = money.edit_text(amount)
        if opportunity.project_id:
            form["project_ids"] = [opportunity.project_id]
    if project is not None and project.id not in form["project_ids"]:
        form["project_ids"] = [*form["project_ids"], project.id]
    return form


def contracts_of_opportunity(opp: Opportunity) -> list[Contract]:
    return sorted(opp.contracts, key=lambda c: c.id)


def iso_day(value) -> date | None:
    """JSON 줄에 문자열로 둔 날짜("2027-01-05")를 날짜로. 틀린 값은 None (화면은 "확인 필요")."""
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None
