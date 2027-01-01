"""만들기 화면에서 처음 보는 고객을 그 자리에서 등록 (직관성 개선 2027-01-01): 영업기회 · 제안 · 니즈 · 프로젝트 · 계약 만들기.

고객 고르기 칸 밑 "+ 고객 만들기"에 이름만 적고 저장하면 고객과 그 기록이 함께 생긴다. 다른 화면으로 가지 않으므로 적던 칸이 그대로 남고, 돌아올 주소도 받지 않는다.

- 만들기 라우터는 `read` 로 고른 값과 적은 이름을 읽고(아무것도 만들지 않는다), 다른 칸의 검사가 모두 끝난 뒤 마지막에 `Draft.make` 를 부르고 한 번에 커밋한다.
  하나라도 실패하면 되돌려 고객도 기록도 남지 않는다.
- 이름이나 다른 이름이 같은 고객이 있으면 만들지 않고 그 고객을 골라 두고 묻는다. 비슷한 이름의 고객이나 같은 이름의 파트너가 있으면 보여 주고 사람이 고르게 한다.
- 이름 견주기와 만들기(쓰기 잠금, 두 화면에서 함께 눌러도 하나)는 메모의 새 고객과 같은 부품이다 (`customer_links.Book`·`resolve`).
- 화면은 `templates/_new_customer.html` 의 `customer_select` 하나. 커밋하지 않는다 (호출자가 커밋한다)."""
from __future__ import annotations

from dataclasses import dataclass

from fastapi import Form
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import customer_links, korean
from app.ai.tasks import name_key
from app.customer_links import PICK_NEW, Ask
from app.models import Customer, User
from app.ui import FieldError

NAME_MAX = 200
NAME_MISSING = FieldError("새 고객 이름을 적어 주세요.", "new_customer")
BOTH = "고객을 골라 두고 새 고객 이름도 적었어요. 하나만 남겨 주세요."
REGISTERED = "이미 등록된 고객이라 새로 만들지 않고 골라 두었어요. 맞으면 아래 \"{button}\"{josa} 눌러 주세요: {name}"
SEVERAL = "이름이 같은 고객이 여럿이에요. 맞는 고객을 골라 주세요: {name}"
SIMILAR = "비슷한 고객이 있어요. 같은 곳이면 고르고, 아니면 \"새 고객으로 만들기\"를 골라 주세요: {name}"
PARTNER = "파트너로 등록된 이름이에요. 고객이기도 하면 \"새 고객으로 만들기\"를 골라 주세요: {name}"


@dataclass(frozen=True)
class Draft:
    """고객 칸의 지금 모습. `pick`: 고르기 칸의 값 / `name`: 적은 새 고객 이름 / `ask`: 그 이름과 같거나 비슷한 고객 / `wanted`: 저장할 때 만든다."""

    pick: str = ""
    name: str = ""
    ask: Ask | None = None
    wanted: bool = False
    error: FieldError | None = None
    prefix: str = ""  # 고르기 값의 앞붙임 (계약의 상대방 칸은 "customer:")

    @property
    def new_value(self) -> str:
        return f"{self.prefix}{PICK_NEW}"

    @property
    def similar(self) -> list[tuple[str, str]]:
        """먼저 권할 고객 [(고르기 값, 이름)]."""
        return [(f"{self.prefix}{i}", n) for i, n in self.ask.choices] if self.ask else []

    def make(self, db: Session, user: User, field: str = "customer_id") -> tuple[Customer | None, FieldError | None]:
        """고객을 만든다 (그 사이 같은 이름이 생겼으면 그 고객). 고객 한 줄을 넣기만 하고 커밋하지 않는다."""
        done = customer_links.resolve(db, user, [(self.name, PICK_NEW)])
        return (None, FieldError(done.error, field)) if done.error else (done.customers[0], None)


def offer(db: Session, name: str, prefix: str = "", choose: bool = True) -> Draft:
    """이름을 미리 채운 고객 칸 (입찰 공고의 기관, 본부 건의 발주처). 비슷한 고객도 같은 이름의 파트너도 없을 때만 "새 고객으로 만들기"를 골라 둔다.
    `choose=False`: 골라 두지 않는다 (AI가 계약서에서 읽은 이름은 사람이 보고 고른다)."""
    name = (name or "").strip()[:NAME_MAX]
    if not name_key(name, Customer):
        return Draft(prefix=prefix)
    ask = customer_links.Book.load(db).ask(name)
    return Draft(f"{prefix}{PICK_NEW}" if choose and not ask.choices and not ask.partner else "", name, ask, prefix=prefix)


def read(db: Session, pick: str, name: str, seen: str, field: str = "customer_id", prefix: str = "", button: str = "저장") -> Draft:
    """폼에서 온 고객 칸. `seen`: 비슷한 고객을 이미 보여 준 이름 (숨은 칸). `button`: 그 화면의 저장 버튼 이름 (안내가 없는 버튼을 말하지 않게). 만들지는 않는다."""
    pick, name, seen, new = (pick or "").strip(), (name or "").strip()[:NAME_MAX], (seen or "").strip()[:NAME_MAX], f"{prefix}{PICK_NEW}"
    if not name:
        return Draft(pick, error=NAME_MISSING if pick == new else None, prefix=prefix)
    ask = customer_links.Book.load(db).ask(name)
    if pick not in ("", new):  # 있는 고객을 골랐다. 화면이 채워 둔 이름은 그대로 와도 고른 고객을 따른다
        return Draft(pick, name, ask, error=FieldError(BOTH, field) if name != seen else None, prefix=prefix)
    if not name_key(name, Customer):  # "㈜" 처럼 이름이 없는 글
        return Draft(new, name, error=NAME_MISSING, prefix=prefix)
    if ask.same:
        one = len(ask.choices) == 1
        text = REGISTERED if one else SEVERAL
        return Draft(f"{prefix}{ask.choices[0][0]}" if one else "", "" if one else name, ask,
                     error=FieldError(text.format(name=ask.choices[0][1] if one else name, button=button, josa=korean.josa(button, "을/를")[len(button):]), field), prefix=prefix)
    if (ask.choices or ask.partner) and not (pick == new and name == seen):
        return Draft("", name, ask, error=FieldError((SIMILAR if ask.choices else PARTNER).format(name=", ".join(n for _i, n in ask.choices[:3]) or ask.partner), field), prefix=prefix)
    if not pick and name == seen:  # "새 고객으로 만들기"를 골라 둔 것을 사람이 풀었다: 고객을 고르지 않은 것이다
        return Draft("", name, ask, prefix=prefix)
    return Draft(new, name, ask, wanted=True, prefix=prefix)


def missing(db: Session, error: FieldError) -> FieldError:
    """고객을 정하지 않고 저장했을 때의 오류: 고를 고객이 한 곳도 없으면 고르라고 하지 않고 이름을 적으라고 한다."""
    return NAME_MISSING if db.scalar(select(Customer.id).limit(1)) is None else error


@dataclass(frozen=True)
class Typed:
    name: str
    seen: str


def typed(new_customer: str = Form(""), new_customer_seen: str = Form("")) -> Typed:
    """만들기 라우터의 의존성: "+ 고객 만들기"의 두 칸."""
    return Typed(new_customer, new_customer_seen)
