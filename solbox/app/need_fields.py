"""분야를 안 적은 니즈 챙기기 (2027-01-01): 니즈의 글로 맞을 만한 분야를 권하고, 분야가 비어 추천에서 빠지던 니즈를 낱말로 찾아 보인다.

- **권하기만 한다**: 저장을 막지 않고 분야를 저절로 적지 않는다. 사람이 누르면 그때 적는다 (`routers/needs.py` 의 `/needs/{번호}/field`, 비어 있을 때만).
- **AI 를 부르지 않는다**: 겹치는 낱말만 센다 (`materials.words`: 조사와 흔한 말은 뺀다). 화면이 겹친 낱말을 근거로 적으니 틀리면 바로 보인다.
- **분야의 글** = 분야 이름, 그 분야의 솔루션 이름·태그·한 줄 소개, 그 분야로 적힌 니즈. 여러 분야에 두루 나오는 낱말은 낮게 친다.
- 분야로 맞춘 추천은 `matching.py` 이고, 이 파일은 분야가 빈 쪽만 본다. 니즈·고객은 모두가 보는 기록이고, 제안했나 같은 팀 공유 사실은 `matching` 의 보기 조건을 그대로 쓴다.
- 질의 수는 기록 수와 상관없이 같다 (`tests/test_need_fields.py`)."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import matching, ontology, solution_fields as sfields
from app.materials import words
from app.models import Customer, CustomerNeed, Solution, SolutionField, User

SUGGEST = 3  # 권하는 분야 수
SHOWN = 4  # 낱말이 비슷한 니즈를 보이는 수
WHY = 3  # 근거로 적는 낱말 수
# 풀이말과 꾸밈말은 근거가 아니다 (더워요, 줄이고, 늘었다, 필요하다, 너무 많이). 형태소 분석기 없이 자주 쓰는 꼴만 가린다: 창고·보고서·화면처럼 끝이 닮은 이름은 남긴다
_PAST = "".join(chr(c) for c in range(ord("가") + 20, ord("힣") + 1, 28))  # 쌍시옷 받침이 있는 글자 (늘었다, 나왔음)
_ENDING = re.compile(r"(?<!수)요$|니다$|[" + _PAST + r"없싶]음$"
                     r"|(?:[" + _PAST + r"없같많높낮싶좋쉽렵적받늘줄크쓰하되추우키히는한된진인린운든온쓴본준친킨]|(?<!사)이|(?<!로)리)다$|(?<=.)(?:(?:[이하되리추우키치나있없싶않같])고|[이하되리추]?려고|려면|[하되으]면|면서|[아어여려겨워춰쳐져]서|니까|는데|은데|지만|도록|거나|[하되이으]며|[이하되리추]려|[하되있없이]게)$")
_STEM = re.compile(r"^(?:필요|줄[이인일여어었]|늘[리린릴려어었]|높[이인일여]|낮[추춘출춰]|바[꾸꾼꿀꿔]|아[끼낀낄껴]|만들|갖[추춘출춰]|맞[추춘출춰]|나[오온올와]|들어[가오온와간갈]|[있없많같]|막[는을아]|쓰[는고]|찾[는을아]|커[서지]|크[게고])(?:[가-힣]?$|[이기]?[는은을를에도]?$)")
_FILLER = frozenset("너무 많이 자꾸 자주 계속 매우 아주 조금 정말 빨리 여러 때문 모두 다시 이미 어떻게 이렇게 그리고 그래서 하지만 지금 요즘 것을 것이 것은 하고 하면 되면 싶고 막고".split())


_KEEP = frozenset(["수요"])  # 자료에서는 흔한 말이지만 니즈에서는 무엇을 원하는지를 말한다 ("전력 수요 예측")


def _is_name(word: str) -> bool:
    """근거로 적을 만한 낱말인가: 풀이말·꾸밈말이 아닌 것."""
    return word not in _FILLER and not _ENDING.search(word) and not _STEM.match(word)


class Text:
    """견줄 글 하나: 소문자 글과 낱말을 한 번만 뽑아 둔다 (분야의 글은 길고, 니즈 여러 건에 거듭 견준다)."""
    __slots__ = ("low", "terms")

    def __init__(self, text: str | None):
        self.low = (text or "").lower()
        self.terms = [w for w in words(text, _KEEP) if _is_name(w)]


def shared(a: Text, b: Text) -> list[str]:
    """두 글에 함께 있는 낱말. 붙여 쓴 말도 찾는다 ("냉방" 과 "냉방비"). 다른 낱말에 들어 있는 낱말은 한 번만 센다."""
    out = dict.fromkeys(w for w in a.terms if w in b.low)
    out.update(dict.fromkeys(w for w in b.terms if w in a.low))
    return [w for w in out if not any(w != x and w in x for x in out)]


@dataclass(frozen=True)
class Suggestion:
    field: SolutionField
    why: list[str]  # 겹친 낱말


class Fields:
    """분야의 글을 한 번 읽어 두고 니즈 여러 건에 견준다 (목록에서도 질의 수가 같게)."""

    def __init__(self, db: Session):
        self.rows = sfields.active_fields(db)
        solutions: dict[int, list[str]] = {}
        about: dict[int, list[str]] = {}
        for fid, name, tags, summary in db.execute(select(Solution.field_id, Solution.name, Solution.tags, Solution.summary).where(Solution.field_id.is_not(None), Solution.candidate_since.is_(None))):
            solutions.setdefault(fid, []).append(name)
            about.setdefault(fid, []).append(f"{tags or ''} {summary or ''}")
        needs: dict[int, list[str]] = {}
        for fid, content in db.execute(select(CustomerNeed.field_id, CustomerNeed.content).where(CustomerNeed.field_id.is_not(None))):
            needs.setdefault(fid, []).append(content or "")
        self._docs = {f.id: [(Text("\n".join(parts)), weight) for parts, weight in
                             (([f.name], 3.0), (solutions.get(f.id, ()), 2.0), (about.get(f.id, ()), 1.2), (needs.get(f.id, ()), 1.0))] for f in self.rows}

    def suggest(self, text: str | None) -> list[Suggestion]:
        """맞을 만한 분야, 많이 맞는 것부터. 맞는 것이 없으면 빈 목록 (억지로 권하지 않는다)."""
        found: dict[int, dict[str, float]] = {}
        asked = Text(text)
        for fid, docs in self._docs.items():
            hits: dict[str, float] = {}
            for doc, weight in docs:
                for w in shared(asked, doc):
                    hits[w] = max(hits.get(w, 0.0), weight)
            # 이름·태그에 나온 낱말, 세 글자 넘는 낱말, 낱말 둘 가운데 하나는 있어야 근거로 본다
            if any(v > 1 or len(w) >= 3 for w, v in hits.items()) or len(hits) >= 2:
                found[fid] = hits
        spread: dict[str, int] = {}
        for hits in found.values():
            for w in hits:
                spread[w] = spread.get(w, 0) + 1
        score = {fid: sum(v * math.log(1 + len(self.rows) / spread[w]) for w, v in hits.items()) for fid, hits in found.items()}
        best = sorted((f for f in self.rows if f.id in found), key=lambda f: (-score[f.id], f.sort_order, f.id))[:SUGGEST]
        return [Suggestion(f, sorted(found[f.id], key=lambda w: (-found[f.id][w], -len(w), w))[:WHY]) for f in best]


@dataclass(frozen=True)
class Similar:
    """낱말이 비슷한 니즈 한 줄."""
    id: int
    content: str
    customer_id: int
    customer: str
    why: list[str]
    action: tuple[str, str] | None = None


def _similar(db: Session, text: str, strong: str, conds, skip) -> tuple[list[tuple], int]:
    """(니즈 줄, 겹친 낱말) 많이 겹친 것부터 고객마다 하나, 그리고 모두 몇 곳인지. `strong` 의 낱말은 하나만 겹쳐도 근거로 본다."""
    rows = db.execute(select(CustomerNeed.id, CustomerNeed.content, CustomerNeed.customer_id, CustomerNeed.opportunity_id, Customer.name)
                      .join(Customer, Customer.id == CustomerNeed.customer_id).where(matching.OPEN, *conds).order_by(CustomerNeed.id.desc()))
    hits, asked = [], Text(text)
    for r in rows:
        if r.customer_id in skip:
            continue
        why = shared(asked, Text(r.content))
        if len(why) >= 2 or any(len(w) >= 3 or w in strong for w in why):
            hits.append((r, sorted(why, key=lambda w: (-len(w), w))[:WHY]))
    best: dict[int, tuple] = {}
    for r, why in sorted(hits, key=lambda h: (-len(h[1]), -sum(map(len, h[1])), -h[0].id)):
        best.setdefault(r.customer_id, (r, why))
    return list(best.values())[:SHOWN], len(best)


def for_need(db: Session, need: CustomerNeed) -> tuple[list[Similar], int]:
    """이 니즈와 낱말이 비슷한 다른 고객의 니즈. 이 니즈에 분야가 있으면 분야가 빈 것만 (분야가 있는 것은 분야로 이미 맞춘다)."""
    if need.opportunity_id is None and need.status in matching.CLOSED:
        return [], 0
    conds = [CustomerNeed.id != need.id, *([CustomerNeed.field_id.is_(None)] if need.field_id is not None else [])]
    rows, total = _similar(db, need.content, "", conds, {need.customer_id})
    return [Similar(r.id, r.content, r.customer_id, r.name, why) for r, why in rows], total


def for_solution(db: Session, user: User | None, solution: Solution) -> tuple[list[Similar], int]:
    """분야는 안 적었지만 이 솔루션과 낱말이 비슷한 니즈. 이미 제안했거나 이야기해 위 목록에 나온 고객은 뺀다."""
    if solution.stage == ontology.STAGE_HOLD:
        return [], 0
    strong = f"{solution.name} {solution.tags or ''} {solution.field.name if solution.field else ''}".lower()
    listed = {*matching._proposed_customers(db, user, solution.id), *matching._talked_customers(db, user, solution.id), *matching._reviewing(db, user, solution.id)}
    if solution.field_id is not None:
        listed |= set(db.scalars(select(CustomerNeed.customer_id).where(CustomerNeed.field_id == solution.field_id, matching.OPEN, CustomerNeed.customer_id.is_not(None))))
    rows, total = _similar(db, f"{strong} {solution.summary or ''}", strong, [CustomerNeed.field_id.is_(None)], listed)
    return [Similar(r.id, r.content, r.customer_id, r.name, why, matching._action(r.customer_id, solution.id, r, None)) for r, why in rows], total
