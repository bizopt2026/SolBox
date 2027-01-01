"""솔루션 한눈판의 이름 규칙과 배치 (사용자 결정 2026-12-31, 화면 `solutions/board.html`).

- 파트너사는 회사 표지("(주)"·"㈜"·"주식회사")를 빼고 보이고, 순서도 그 보이는 이름으로 견준다 (`partner_label` 한 곳). 저장된 이름은 바꾸지 않는다.
- 순서: 파트너사명 가나다순 → 같은 파트너사면 솔루션명 순 → 번호. 파트너사가 없으면 맨 아래. 첫 글자는 한글 → 영문 → 숫자·기호.
  표 보기의 이름순(DB 의 글자 순서: 숫자·영문이 한글보다 앞)과 다르므로 이 화면에서만 쓴다.
- 파트너로 묶으면 묶음끼리 그 순서이고 ("파트너 없음"은 맨 뒤) 묶음 안은 솔루션명 순이다. 그 밖의 묶음 차례는 `solution_fields.build_groups` 그대로.
"""
from __future__ import annotations

import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import solution_fields as sfields
from app.models import Partner, Solution

COLUMNS = 3  # 넓은 화면의 카드 세로줄 수 (태블릿은 app.js 가 둘로 다시 나누고, 휴대폰은 한 줄)
CARD_BASE, ROW = 68, 34  # 묶음 높이 어림: 머리·여백 + 솔루션 한 줄 (app.css `.ov-look .ov-item`)
_COMPANY_MARKER = re.compile(r"[(（]\s*주\s*[)）]|㈜|주식회사")
PARTNER_COLUMNS = tuple(  # 찾기에서 파트너 이름·다른 이름으로도 솔루션을 찾는다
    select(col).where(Partner.id == Solution.partner_id).correlate(Solution).scalar_subquery() for col in (Partner.name, Partner.aliases))


def partner_label(partner: Partner | None) -> str:
    """화면에 보이고 순서를 견주는 파트너사 이름. 표지를 빼면 남는 글자가 없으면 원래 이름, 파트너가 없으면 빈 글."""
    if partner is None:
        return ""
    return " ".join(_COMPANY_MARKER.sub(" ", partner.name).split()) or partner.name


def order_key(text: str) -> tuple[int, str]:
    """가나다 비교 값: 첫 글자가 한글이면 0, 그 밖의 글자(영문 등)면 1, 숫자·기호면 2. 대소문자·전각은 구분하지 않는다."""
    folded = unicodedata.normalize("NFKC", text).casefold().strip()
    first = folded[:1]
    return (0 if "가" <= first <= "힣" or "ㄱ" <= first <= "ㅣ" or "\u1100" <= first <= "\u11ff" else 1 if first.isalpha() else 2), folded


def _by_name(s: Solution):
    return order_key(s.name), s.id


def _by_partner(s: Solution):
    return s.partner is None, order_key(partner_label(s.partner)), *_by_name(s)


def groups(db: Session, kind: str, solutions: list[Solution]) -> list[sfields.Group]:
    """한눈판의 카드들: `build_groups` 의 묶음에 이 화면의 순서를 입힌다."""
    out = sfields.build_groups(db, kind, sorted(solutions, key=_by_name if kind == "partner" else _by_partner))
    if kind == "partner":
        out = sorted((g._replace(label=partner_label(g.items[0].partner) or g.label) for g in out),
                     key=lambda g: (g.muted, order_key(g.label), g.items[0].partner_id or 0))
    return out


def card_order(db: Session, field_id: int | None) -> list[int]:
    """분야 카드 하나의 솔루션 번호를 이 화면의 순서대로 (끌어서 옮긴 줄이 들어갈 자리를 화면이 찾는다)."""
    rows = db.scalars(select(Solution).where(Solution.field_id == field_id if field_id else Solution.field_id.is_(None)).options(selectinload(Solution.partner)))
    return [s.id for s in sorted(rows, key=_by_partner)]


def spread(cards: list[sfields.Group], columns: int = COLUMNS) -> list[list[tuple[int, sfields.Group]]]:
    """카드를 차례대로 가장 짧은 세로줄에 놓는다. 줄마다 [(차례, 묶음)] — 차례는 좁은 화면에서 한 줄로 이을 때 쓴다."""
    out: list[list[tuple[int, sfields.Group]]] = [[] for _ in range(columns)]
    heights = [0] * columns
    for n, g in enumerate(cards):
        at = heights.index(min(heights))
        out[at].append((n, g))
        heights[at] += CARD_BASE + ROW * len(g.items)
    return out
