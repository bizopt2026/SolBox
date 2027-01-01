"""구성안의 문장이 실제로 나온 자료 찾기 (모양 규칙 7-10 가, 2027-01-01). AI 를 부르지 않는다.

견줄 자료는 그 문장의 금액·숫자·날짜·낱말이 정말 든 것만 권한다: 엉뚱한 자료를 권하면 열어 본 사람이 답을 찾지 못하고 그냥 넘어간다. 찾지 못하면 없다고 말한다.
보는 사람이 열 수 있는 기록의, 그 화면에 보이는 글만 읽는다. 지식 사본은 팀이 함께 쓰므로 올린 파일과 조사 보고서(누구나 여는 글)만 사본으로 읽는다."""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from sqlalchemy.orm import Session

from app import contact_history, candidates, minutes, money, ontology, opportunities, slide_text, visibility
from app.models import Activity, Customer, Proposal, User
from app.proposals import _NOT_CLAIM, SOURCE_READ_MAX, _numbers, _source_file

RECENT = 10  # 살펴보는 그 고객의 최근 활동 기록 수
_DATE = re.compile(r"(?<!\d)(\d{1,2})\s*월(?:\s*(\d{1,2})\s*일)?")
_ISO = re.compile(r"(?<!\d)\d{4}[-.](\d{1,2})[-.](\d{1,2})(?!\d)")
_SIZE = re.compile(r"(?<![\d.,])(\d[\d,]*(?:\.\d+)?)\s*(조|억|천만|백만|만)?\s*(원(?![가-힣]*장))?")
_UNITS = {"": 1, "만": 10 ** 4, "백만": 10 ** 6, "천만": 10 ** 7, "억": 10 ** 8, "조": 10 ** 12}
_TEXTS = ("name", "title", "summary", "description", "usage_direction", "industry", "memo", "target_customers", "revenue_model", "period", "body", "consensus", "progress", "remark", "candidate_memo")
_MONEYS = ("amount", "won_amount", "est_price", "budget")
_FILES = ("solution_file", "workspace_file", "research_report")


@dataclass(frozen=True)
class Claim:
    """문장에서 견줄 것: 숫자, 날짜, 낱말."""
    numbers: frozenset[Decimal]
    small: frozenset[Decimal]  # 10 이하의 수: 혼자로는 견주지 않지만, 낱말로 찾을 때 같아야 한다
    dates: frozenset[str]
    words: tuple[str, ...]
    what: str  # "금액" / "숫자" / "날짜" / "내용"


def _dates(text: str) -> set[str]:
    return {f"{int(m)}-{int(d) if d else ''}" for m, d in _DATE.findall(text)}


def _sizes(text: str) -> list[tuple[str, Decimal, bool]]:
    """글 속의 수 [(적힌 수, 단위까지 셈한 크기, 단위나 "원"이 붙었나)]. 읽는 대로 적은 금액은 하나로 읽는다: "1억 2천만 원" = "1.2억" = "12,000만". 날짜와 연도는 뺀다."""
    out = []
    for m in _SIZE.finditer(_NOT_CLAIM.sub(" ", money.one_number(text))):
        raw = next(iter(_numbers([m[1]])), "")
        if raw:
            out.append((raw, Decimal(raw) * _UNITS[m[2] or ""], bool(m[2] or m[3])))
    return out


def claim(sentence: str, only=()) -> Claim:
    """`only` 는 확인 항목이 짚은 숫자들 (있으면 그것만 본다)."""
    sizes = _sizes(sentence)
    named = [x for x in sizes if x[0] in only]
    picked = named or [x for x in sizes if x[2] or x[1] > 10 and not 1900 <= x[1] <= 2100]
    numbers, dates = frozenset(x[1] for x in picked), frozenset(_dates(sentence))
    is_money = any(m[3] and Decimal(next(iter(_numbers([m[1]])), "0")) * _UNITS[m[2] or ""] in numbers for m in _SIZE.finditer(money.one_number(sentence)))
    words = slide_text.words(re.sub(r"\d[\d,.]*\s*[가-힣A-Za-z%]*", " ", sentence))  # 숫자에 붙은 단위는 낱말이 아니다
    return Claim(numbers, frozenset(x[1] for x in sizes) - numbers, dates, tuple(words), "금액" if is_money else "숫자" if numbers else "날짜" if dates else "내용")


def holds(text: str, c: Claim) -> bool:
    """그 글에 이 문장의 숫자나 말이 정말 있는가."""
    lines = [line for line in text.splitlines() if line.strip()]
    flat = [slide_text._squash(line) for line in lines]
    hits = [sum(1 for w in c.words if slide_text._squash(w) in f) for f in flat]
    if c.numbers:
        found = set()
        near = False
        for line, n in zip(lines, hits):
            here = c.numbers & {x[1] for x in _sizes(line)} if any(ch.isdigit() for ch in line) else set()
            found |= here
            near = near or any(n or x >= 1000 for x in here)  # 짧은 수는 같은 줄에 같은 낱말도 있어야 한다
        return near and found == c.numbers
    if c.dates:
        for line, n in zip(lines, hits):
            days = _dates(_ISO.sub(r"\1월 \2일", line))
            if n and c.dates <= days | {f"{d.split('-')[0]}-" for d in days}:  # "3월" 은 "3월 10일" 에도 있는 것으로 본다
                return True
        return False
    need = max(2, -(-len(c.words) * 3 // 5))  # 낱말의 60%, 적어도 둘
    return len(c.words) >= 2 and any(n >= need and (not c.small or c.small <= {x[1] for x in _sizes(line)}) for line, n in zip(lines, hits))


class Records:
    """한 화면에서 살펴보는 자료들. 글은 필요할 때 한 번만 읽는다."""

    def __init__(self, db: Session, user: User | None, p: Proposal, knowledge_dir: Path | None):
        self.db, self.user, self.p, self.root = db, user, p, knowledge_dir
        self._texts: dict[str, str] = {}
        self._more: list[tuple[str, str, object]] | None = None

    def where(self, c: Claim, named: list[tuple[str, str, str]]) -> tuple[str, str] | None:
        """(자료 이름, 주소). `named` 는 이 장의 출처 [(이름, 주소, 사본 경로)]: 먼저 보고, 없으면 이 고객의 최근 활동 기록, 제안의 솔루션, 이어진 영업기회를 본다."""
        for name, url, path in named:
            if holds(self._text(path, lambda path=path: self._by_path(path)), c):
                return name, url
        return next(((name, url) for name, url, obj in self._others() if holds(self._text(url, lambda obj=obj: self._shown(obj)), c)), None)

    def _text(self, key: str, read) -> str:
        if key not in self._texts:
            self._texts[key] = read()
        return self._texts[key]

    def _others(self) -> list[tuple[str, str, object]]:
        if self._more is None:
            customer = self.db.get(Customer, self.p.customer_id) if self.p.customer_id is not None else None
            acts = [r.activity for r in contact_history.history(self.db, customer, limit=RECENT)[0]] if customer is not None else []
            opp = opportunities.proposal_opportunity(self.db, self.user, self.p)
            self._more = [*((a.title or "활동 기록", f"/activities/{a.id}", a) for a in acts), *((s.name, f"/solutions/{s.id}", s) for s in self.p.solutions if not candidates.is_candidate(s)),
                          *([(opp.name, f"/opportunities/{opp.id}", opp)] if opp is not None else [])]
        return self._more

    def _by_path(self, path: str) -> str:
        parsed = ontology.parse_rel(path)
        if parsed is None:
            return ""
        code, v = parsed
        if code in _FILES:
            file = _source_file(Path(self.root).resolve(), path) if self.root is not None else None
            try:
                return file.read_text(encoding="utf-8", errors="replace")[:SOURCE_READ_MAX] if file is not None else ""
            except OSError:
                return ""
        model = ontology.TYPES[code].model
        obj = self.db.get(model, int(v["id"])) if model is not None and "id" in v else None
        return self._shown(obj) if obj is not None and (model not in visibility.SCOPED or visibility.sees(self.db, self.user, obj)) else ""

    def _shown(self, obj) -> str:
        """그 기록의 화면에 보이는 글."""
        if isinstance(obj, Activity):
            if obj.review_state == "pending":  # 아직 사람이 확인하지 않은 정리안
                return ""
            raw = "" if minutes.has_transcript(self.db, obj) else obj.raw_text  # 따로 둔 전사록은 올린 사람만 본다
            return "\n".join(x for x in (obj.title, obj.summary_md, raw) if x)
        out = [v for v in (getattr(obj, name, None) for name in _TEXTS) if isinstance(v, str) and v]
        out += [f"금액 {money.format_amount(v)}" for v in (getattr(obj, name, None) for name in _MONEYS) if isinstance(v, int) and v]
        if (day := getattr(obj, "expected_close", None)) is not None:
            out.append(f"{ontology.prop('opportunity', 'expected_close')} {day.month}월 {day.day}일")
        return "\n".join(out)
