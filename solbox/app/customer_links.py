"""미팅 메모에 나온 고객 이름을 등록된 고객과 잇는 규칙 (배포 전 개선 2027-01-01).

- 이름이 같은 고객이 정확히 하나면 잇는다. 처음 보는 이름, 비슷한 이름, 같은 이름이 둘 이상이면 AI 초안 맨 위에서 묻는다 (`draft_asks`).
- 묻는 이름이 하나뿐이고 비슷한 고객도 파트너도 없을 때만 "새 고객으로 등록"을 미리 골라 둔다. 그래도 사람이 저장을 눌러야 생긴다.
- 고객 화면은 고객이 비어 있고 쓴 이름이 같은 니즈를 한 번에 잇는다 (`same_name_needs`). 이미 다른 고객에 이어진 니즈는 손대지 않고, 이름이 같은 고객이 또 있으면 한 번에 잇지 않는다.

이름 견주기는 `ai.tasks.name_key`(㈜·공백·기호·대소문자 무시, 다른 이름 포함) 한 곳을 쓴다. 고객·파트너·고객 니즈는 모두가 보는 기록이라 (`app/visibility.py`) 팀으로 거르지 않는다.
커밋하지 않는다 (호출자가 커밋한다)."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app import activity_rows, aliases, opportunities
from app.ai.tasks import name_key
from app.duplicates import hangul_forms
from app.guards import lock_failure
from app.idparse import parse_id
from app.models import Customer, CustomerNeed, Partner, User

MIN_INSIDE = 3  # 등록된 이름이 이보다 짧으면 (AI, KT) 포함 비교에 쓰지 않는다: `match_mentions` 와 같은 기준
MAX_ASKS = 10  # 한 화면에서 묻는 이름 수 (나머지는 "연결"에서 고른다)
PICK_NEW = "new"
NAME_FIELD, PICK_FIELD, AUTO_FIELD = "cust_name_", "cust_pick_", "cust_auto_"  # 폼 칸 이름 (뒤에 순번). auto "1" = 새 고객을 사람이 아니라 화면이 미리 골랐다
SAME_NAMES = "이름이 같은 고객이 여럿이라 새로 만들지 않았어요. 맨 위에서 고객을 골라 주세요: {name}"
GONE = "고른 고객이 그사이 없어졌어요. 맨 위에서 다시 골라 주세요: {name}"


@dataclass(frozen=True)
class Ask:
    """고객 이름 하나를 어떻게 할지 묻는 줄. `pick`: "" 고르지 않음 / "new" 새로 등록 / 고객 번호 글."""

    name: str
    choices: tuple[tuple[int, str], ...] = ()  # 이름이 같거나 비슷한 고객 (번호, 보일 이름)
    same: bool = False  # choices 가 비슷한 것이 아니라 같은 이름이다
    partner: str = ""  # 이 이름으로 등록된 파트너
    pick: str = ""
    needs: int = 0  # 이 이름으로 적힌 니즈 수


@dataclass
class Book:
    """등록된 고객의 이름과 다른 이름 (한 번만 읽는다)."""

    names: dict[int, str]
    notes: dict[int, str]  # 이름이 같은 고객을 가려 볼 덧붙임 (업종, 없으면 등록한 날)
    keys: list[tuple[int, str]]
    forms: list[tuple[int, set[str]]]
    partners: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls, db: Session) -> Book:
        book = cls({}, {}, [], [])
        for cid, name, other, industry, made in db.execute(select(Customer.id, Customer.name, Customer.aliases, Customer.industry, Customer.created_at).order_by(Customer.id)):
            book.names[cid] = name
            book.notes[cid] = (industry or "").strip() or (f"{made.year}년 {made.month}월 {made.day}일 등록" if made else "")
            for n in (name or "", *aliases.parse(other)):
                if key := name_key(n, Customer):
                    book.keys.append((cid, key))
                    book.forms.append((cid, hangul_forms(n)))
        for name, other in db.execute(select(Partner.name, Partner.aliases).order_by(Partner.id)):
            for n in (name or "", *aliases.parse(other)):
                if key := name_key(n, Partner):
                    book.partners.setdefault(key, name)
        return book

    def exact(self, name: str) -> list[int]:
        key = name_key(name, Customer)
        return list(dict.fromkeys(i for i, k in self.keys if k == key)) if key else []

    def similar(self, name: str) -> list[int]:
        """한쪽 이름이 다른 쪽에 들어 있거나("한빛" · "한빛병원") 영문 약자와 한글 표기가 같은("KT" · "케이티") 고객."""
        key, forms = name_key(name, Customer), hangul_forms(name)
        if len(key) < 2:
            return []
        inside = [i for i, k in self.keys if len(k) >= MIN_INSIDE and (key in k or k in key)]
        return list(dict.fromkeys([*inside, *(i for i, f in self.forms if f & forms)]))

    def ask(self, name: str, pick: str = "", needs: int = 0) -> Ask:
        same = self.exact(name)
        found = same or self.similar(name)
        shown = tuple((i, " · ".join(x for x in (self.names[i], self.notes[i] if same else "") if x)) for i in found)
        return Ask(name=name, choices=shown, same=bool(same), partner=self.partners.get(name_key(name, Partner), ""), pick=pick, needs=needs)


def draft_asks(db: Session, mentioned: Iterable[str], need_names: Iterable[str], chosen: Iterable[int] = ()) -> tuple[list[int], list[Ask]]:
    """AI 초안의 고객 이름들 → (바로 이을 고객 번호, 물을 이름). `chosen` 은 화면에서 미리 고른 고객 (있으면 새 고객을 미리 고르지 않는다)."""
    book = Book.load(db)
    counts: dict[str, int] = {}
    need_names = [n.strip() for n in need_names]
    for n in need_names:
        counts[name_key(n, Customer)] = counts.get(name_key(n, Customer), 0) + 1
    linked: list[int] = []
    asks: list[Ask] = []
    seen: set[str] = set()
    known = bool(list(chosen))  # 이미 아는 고객이 하나라도 있으면 새 고객을 미리 고르지 않는다
    for name, in_needs in (*((m.strip(), False) for m in mentioned), *((n, True) for n in need_names)):
        key = name_key(name, Customer)
        if not key or key in seen:
            continue
        seen.add(key)
        ask = book.ask(name, needs=counts.get(key, 0))
        if ask.same and len(ask.choices) == 1:
            known = True
            if not in_needs:  # 니즈에만 나온 고객은 그 니즈가 스스로 이어지고, 이 기록의 고객으로는 고르지 않는다
                linked.append(ask.choices[0][0])
        else:
            asks.append(ask)
    if len(asks) == 1 and not known:
        ask = asks[0]
        if not ask.choices and not ask.partner and len(name_key(ask.name, Customer)) >= 2:  # 빈칸으로 적힌 니즈도 이 고객의 것으로 채운다
            asks = [Ask(name=ask.name, pick=PICK_NEW, needs=ask.needs + counts.get("", 0))]
    return linked, asks[:MAX_ASKS]


def answers(form: Mapping) -> list[tuple[str, str]]:
    """폼에서 온 답 [(이름, 고른 값)]. 새 고객이 미리 골라져 있었는데 고객 줄에서 있는 고객을 골랐으면 새로 만들지 않고, 하나만 골랐으면 그 이름을 그 고객으로 본다.
    스크립트가 하는 일(app.js data-ask-line)과 같다. 표시가 없는 옛 화면에서는 누가 골랐는지 몰라 만들지도 잇지도 않는다."""
    out = []
    linked = list(dict.fromkeys(n for x in (form.getlist("customer_ids") if hasattr(form, "getlist") else ()) if isinstance(x, str) and (n := parse_id(x)) is not None))
    for i in range(MAX_ASKS):
        name, pick = form.get(f"{NAME_FIELD}{i}"), form.get(f"{PICK_FIELD}{i}")
        if isinstance(name, str) and name.strip():
            pick, auto = pick.strip() if isinstance(pick, str) else "", form.get(f"{AUTO_FIELD}{i}")
            if pick == PICK_NEW and linked and auto != "":
                pick = str(linked[0]) if auto == "1" and len(linked) == 1 else ""
            out.append((name.strip()[:200], pick))
    return out


def asks_again(db: Session, given: Iterable[tuple[str, str]]) -> list[Ask]:
    """오류로 다시 그릴 때: 물었던 이름과 고른 값을 그대로."""
    given = list(given)
    book = Book.load(db) if given else None
    return [book.ask(name, pick) for name, pick in given]


@dataclass(frozen=True)
class Resolved:
    customers: list[Customer]
    by_key: dict[str, Customer]  # 이름의 정규형 → 고른 고객 (이 이름으로 적힌 니즈가 그 고객에 이어진다)
    error: str = ""


def resolve(db: Session, user: User, given: Iterable[tuple[str, str]]) -> Resolved:
    """답대로 고객을 찾거나 만든다. 새로 등록할 때는 쓰기 잠금을 먼저 잡고 다시 견주어, 두 화면에서 함께 눌러도 고객이 하나만 생긴다."""
    from app.records import get_or_create

    given = [(n, p) for n, p in given if p]
    if any(p == PICK_NEW for _, p in given):
        try:
            db.execute(update(Customer).where(Customer.id == 0).values(name=Customer.name, updated_at=Customer.updated_at).execution_options(synchronize_session=False))
        except OperationalError as e:
            db.rollback()
            raise lock_failure(e) from None
    out = Resolved([], {})
    for name, pick in given:
        if pick == PICK_NEW:
            if len(Book.load(db).exact(name)) > 1:
                return Resolved([], {}, SAME_NAMES.format(name=name))
            customer, _ = get_or_create(db, Customer, name, user)
        else:
            cid = parse_id(pick)
            customer = db.get(Customer, cid) if cid is not None else None
        if customer is None:
            return Resolved([], {}, GONE.format(name=name))
        if customer not in out.customers:
            out.customers.append(customer)
        out.by_key[name_key(name, Customer)] = customer
    return out


# ---- 고객 화면: 이름이 같은 니즈 잇기 ----

def same_name_needs(db: Session, customer: Customer) -> tuple[list[CustomerNeed], bool]:
    """고객이 비어 있고 쓴 이름이 이 고객과 같은 니즈, 그리고 이름이 같은 고객이 또 있어 한 번에 이을 수 없는지."""
    found = opportunities.unlinked_same_name_needs(db, customer)
    if not found:
        return [], False
    index = activity_rows.load_index(db)
    sure = [n for n in found if index.customer_id(n.customer_name) == customer.id]
    return (sure, False) if sure else (found, True)


def link_same_name(db: Session, customer: Customer, ids: Iterable) -> list[CustomerNeed]:
    """화면에서 본 니즈 `ids` 중 지금도 고객이 비어 있고 이름이 같은 것만 잇는다. 이은 니즈를 돌려준다."""
    try:
        db.execute(update(Customer).where(Customer.id == customer.id).values(name=Customer.name, updated_at=Customer.updated_at).execution_options(synchronize_session=False))
    except OperationalError as e:
        db.rollback()
        raise lock_failure(e) from None
    wanted = {n for i in ids if (n := parse_id(i)) is not None}
    needs, several = same_name_needs(db, customer)
    picked = [] if several else [n for n in needs if n.id in wanted]
    for need in picked:
        need.customer_id, need.customer_name = customer.id, customer.name  # 활동 기록 폼이 같은 이름을 보여 다음 저장 때 풀리지 않게 (고객 니즈 수정과 같다)
    return picked
