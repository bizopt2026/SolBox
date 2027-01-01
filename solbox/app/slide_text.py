"""구성안 한 장에서 "확인할 곳"이 가리키는 문장 찾기 (모양 규칙 7-5, 처음 쓰는 사람 시험 2027-01-01). AI 를 부르지 않고, 저장하지도 않는다.

확인 항목은 "설치 일정" 처럼 낱말일 때가 많아 무엇을 볼지 모른다. 그 낱말이 든 문장을 이 장의 글에서 찾아 보이고, 없으면 없다고 말한다.
틀린 문장을 보이는 것이 없다고 말하는 것보다 나쁘다: 낱말의 절반이 안 되게 맞으면 찾지 못한 것으로 본다."""
from __future__ import annotations

import re
from dataclasses import dataclass

from app import checks, money
from app.proposals import NO_SOURCE_NOTE, _numbers, _visible_texts

_BLANK = re.compile(r"(?:(?<![가-힣])미정|추후\s*(?:확정|결정|협의|기재|작성)|(?:작성|확인|입력)\s*(?:예정|필요)|(?<![A-Za-z])TB[DC]|[○□]{2,}|_{2,}|\?{2,})\s*[.)\]]?\s*$", re.IGNORECASE)  # 값 대신 자리만 적은 문장
QUOTE_MAX = 40  # 따옴표에 넣는 문장의 길이 (넘으면 그 낱말 앞뒤만)
WORD_MAX = 20  # "이 장에 … 이 아직 없어요" 에 넣는 말의 길이

FOUND, MISSING, GONE, WHOLE = "found", "missing", "gone", "whole"

_PREFIX = re.compile(r"^(?:%s)\s*[:,]?\s*" % "|".join(re.escape(x) for x in (*checks.EVIDENCE_PREFIXES, checks.NUMBER_UNVERIFIED, checks.EFFECT_UNVERIFIED, checks.PRICE_MIXED)))
_DROPPED = re.compile(r"(?:빠진 \w+|강조하지 않았어요): (.+)$")
_TAIL = re.compile(r"\s*(?:미정|[을를]\s*\S+할 것|(?:[을를이가은는]\s*)?(?:확인|검토)?\s*(?:[이가]\s*)?필요(?:해요|합니다|함)?|(?:[을를]\s*)?확인(?:해 주세요|하기|할 것)?|여부|[.?])\s*$")
_CLAUSE = re.compile(r"[을를은는]\s|는지|인지|한지|나요|까요|[요다]$|,")
_VERB = re.compile(r"(?:는지|인지|한지|나요|까요|[어아해예]요|세요|니다|하는|있는|없는|되는|맞는|했는|하기|하고|하여|해야|으면|다면)$")
_JOSA = re.compile(r"(?:에서는|에서|에게|으로|까지|부터|처럼|보다|마다|이나|과의|와의|[은는이가을를의에로와과도만])$")
_STOP = frozenset("확인 필요 여부 검토 자료 내용 실제 현재 해당 관련 기준 정확 최신 출처 근거 고객 제안 위해 대한 대해 통해 따라 경우 정도 가능 추가 다시 먼저 함께 모두 또는 그리고 우리 이번 부분 사항 것 수 및 본문 리서치".split())
# 이 낱말은 그 말이 없어도 그런 값이 적힌 문장이면 맞는 것으로 본다 ("설치 일정" → "3월에 설치를 시작해요")
_VALUES = (
    (("일정", "날짜", "기간", "시기", "기한"), re.compile(r"\d\s*(?:년|월|일|주|개월)|[한두세네]\s?달|넉 달|석 달")),
    (("금액", "가격", "비용", "단가", "요금", "투자비", "임대료"), re.compile(r"\d[\d,.]*\s*[천백만억]*\s*원")),
    (("수치", "숫자", "수량", "비율", "대수", "면적", "용량", "사용량"), re.compile(r"\d")),
)


@dataclass(frozen=True)
class Spot:
    """`kind`: found = `text` 문장이 이 장에 있다, missing = `text` 라는 말이 이 장에 없다, gone = 있던 숫자를 그사이 고쳐 이제 없다, whole = 장 전체 이야기라 문장을 고르지 않는다(`text` 는 장 제목).
    missing 에 `piece` 가 있으면 "설치 일정: 미정" 처럼 자리만 적힌 문장이다. `piece` 는 줄이지 않은 그 문장.
    `at` 은 화면에서 그 글이 그려지는 칸의 원글 ("이 장에서 보기" 가 가리킬 자리, 없으면 빈 글). `more` 면 같은 항목이 다른 문장도 가리킨다."""
    kind: str
    text: str = ""
    at: str = ""
    more: bool = False
    piece: str = ""


def body(text: str) -> str:
    """시스템이 붙인 앞말("근거 자료 없음: …")을 뗀 글."""
    return _PREFIX.sub("", str(text or "").strip())


def _t(value) -> str:
    return "" if value is None else str(value).strip()


def units(slide: dict) -> list[tuple[str, str]]:
    """이 장의 글을 [(문장, 화면의 그 칸 원글)] 로. 칸의 순서와 나누는 법은 `proposals/_slide_content.html` 이 그리는 것과 같다. 제목은 맨 뒤, 화면에 따로 그리지 않는 글은 자리 없이."""
    out: list[tuple[str, str]] = []

    def add(at, shown=None):
        at = "" if at is None else str(at)
        whole = _t(at if shown is None else shown)
        for piece in re.split(r"(?<=[.!?])\s+", whole) if shown is None else [whole]:
            if piece:
                out.append((piece, at))

    def each(key):
        return [v for v in slide.get(key) or [] if v is not None and not isinstance(v, (dict, list))]

    def dicts(key):
        return [v for v in slide.get(key) or [] if isinstance(v, dict)]

    add(slide.get("key_message"))
    add(slide.get("subtitle"))
    for key in ("bullets", "how", "remains", "decide", "left", "right"):
        for v in each(key):
            add(v)
    for k in dicts("kpis"):
        value = f"{_t(k.get('value'))}{_t(k.get('unit'))}"
        add(f"{k.get('value')}{k.get('unit')}", f"{_t(k.get('label'))} {value}".strip())
        add(k.get("note"))
    for x in dicts("series"):
        for c, v in zip(slide.get("categories") or [], x.get("values") or []):
            add(v, f"{_t(c)} {_t(v)}{_t(slide.get('unit'))}".strip())
    for key, first in (("nodes", "label"), ("steps", "name")):
        for n in dicts(key):
            add(n.get(first))
            if _t(n.get("detail")):
                add(n.get("detail"), f"{_t(n.get(first))}: {_t(n.get('detail'))}")
            if n.get("tasks"):
                add(", ".join(map(str, n["tasks"])))
            add(n.get("output"))
    add(slide.get("note"))
    for row in slide.get("rows") or []:
        cells = [_t(c) for c in row or []] if isinstance(row, (list, tuple)) else []
        if slide.get("kind") == "table":
            for c in row if cells else []:
                add(c, " · ".join(x for x in dict.fromkeys((cells[0], _t(c))) if x))
        elif cells:
            add(" · ".join(map(str, row)))
    add(None, slide.get("title"))
    known = {s for s, _ in out}
    return out + [(t, "") for t in map(_t, _visible_texts(slide)) if t and t not in known]


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", text).casefold()


def words(text: str) -> list[str]:
    """찾을 낱말: 조사와 물음·풀이 끝을 떼고, 어느 글에나 있는 말은 뺀다."""
    out = []
    for token in re.findall(r"[가-힣A-Za-z][가-힣A-Za-z0-9+-]*", text):
        if token in _STOP or _VERB.search(token):
            continue
        if len(token) > 2 and "가" <= token[-1] <= "힣":
            token = _JOSA.sub("", token)
        if len(token) >= 2 and token not in _STOP and token not in out:
            out.append(token)
    return out


def _value(word: str) -> re.Pattern | None:
    return next((pattern for names, pattern in _VALUES if word.endswith(names)), None)


def _score(sentence: str, wanted: list[str], numbers: set[str]) -> float:
    """얼마나 그 말인가. 값을 묻는 낱말(일정·금액 …)이 있으면 그 말이나 그런 값이 꼭 있어야 하고, 낱말의 절반은 맞아야 한다. 아니면 0."""
    flat, got, valued, asks = _squash(sentence), 0.0, False, False
    for w in wanted:
        pattern = _value(w)
        asks = asks or pattern is not None
        if _squash(w) in flat:
            got, valued = got + 1, valued or pattern is not None
        elif pattern is not None and pattern.search(sentence):
            got, valued = got + .6, True
    if numbers and numbers & _numbers([sentence]):
        return got + 3
    return got if wanted and got * 2 >= len(wanted) and (valued or not asks) else 0.0


_UNIT = r"(?:\s?(?:%|[만억천조]?\s?원|[만억조]|kWh|kW|MW|[년월일대곳면개명건배주]))?"


def number_spans(text: str, numbers) -> list[tuple[int, int]]:
    """`text` 에서 그 숫자들이 적힌 자리 (뒤의 단위까지). 확인 항목은 숫자를 하나로 바꾸어 적으므로("1억 2천만 원" → "1.2") 읽는 대로 적은 금액도 같은 값이면 찾는다.
    읽는 대로 적은 금액의 일부("1억 2천만 원" 의 "2")는 다른 수이므로 찾지 않는다."""
    wanted, said = {n for n in numbers if n}, money.spoken(text)
    found = []
    for start, end, plain in said:
        if wanted & _numbers([plain]):
            tail = re.match(r"\s?원", text[end:])
            found.append((start, end + (tail.end() if tail else 0)))
    for n in wanted:
        pattern = r"(?<![\d.,])" + ",?".join(re.escape(c) for c in n) + (r"0*" if "." in n else r"(?:\.0+)?") + r"(?!\d|[.,]\d)" + _UNIT
        found += [m.span() for m in re.finditer(pattern, text) if not any(m.start() < end and start < m.end() for start, end, _ in said)]
    return sorted(set(found))


def clip(sentence: str, wanted: list[str], numbers=()) -> str:
    """따옴표에 넣을 만큼만. 길면 찾은 낱말의 앞뒤."""
    if len(sentence) <= QUOTE_MAX:
        return sentence
    at = next(iter([s for s, _ in number_spans(sentence, numbers)] + [i for i in (sentence.find(w) for w in wanted) if i >= 0]), 0)
    start = max(0, min(at - QUOTE_MAX // 3, len(sentence) - QUOTE_MAX))
    if start:
        start = sentence.find(" ", start, at + 1) + 1 or start
    piece = sentence[start:start + QUOTE_MAX].strip()
    return ("…" if start else "") + piece + ("…" if start + QUOTE_MAX < len(sentence) else "")


def phrase(text: str, wanted: list[str]) -> str:
    """"이 장에 … 아직 없어요" 에 넣을 말: 항목이 짧은 이름이면 그대로("설치 일정"), 풀어 쓴 글이면 찾을 낱말 둘."""
    short, before = text.strip(), None
    while short != before:
        before, short = short, _TAIL.sub("", short)
    return short if 2 <= len(short) <= WORD_MAX and not _CLAUSE.search(short + " ") and wanted else " ".join(wanted[:2])[:WORD_MAX]


def find(slide: dict, text: str) -> Spot:
    """확인 항목 `text` 가 가리키는 이 장의 글."""
    text, title = str(text or "").strip(), _t(slide.get("title")) or "(제목 없음)"
    whole = Spot(WHOLE, clip(title, []))
    if text in (NO_SOURCE_NOTE, checks.NO_FIGURE_SOURCE_NOTE, checks.CHART_TO_TABLE_NOTE, checks.WEB_RESEARCH_CHECK) or text.startswith(checks.SOURCE_UNVERIFIED) or checks.is_material_unverified(text):
        return whole
    lines = units(slide)
    if (dropped := _DROPPED.search(text)) is not None:
        return Spot(MISSING, dropped[1] if len(dropped[1]) <= WORD_MAX else "뺀 내용")
    if text.startswith(checks.NUMBER_UNVERIFIED) or checks.is_price_mixed(text):
        said = checks.price_mixed_value(text) if checks.is_price_mixed(text) else text.partition(":")[2].replace(", ", " ")
        numbers = _numbers([said]) | {n.strip() for n in said.split()}
        hits = [(s, at) for s, at in lines if numbers & _numbers([s])]
        if not hits:
            return Spot(GONE)
        return Spot(FOUND, clip(hits[0][0], [], numbers), hits[0][1], more=any(at and at != hits[0][1] for _, at in hits[1:]), piece=hits[0][0])
    said = body(text)

    def there(sentence: str, at: str, wanted: list[str], numbers=()) -> Spot:
        if _BLANK.search(sentence):
            return Spot(MISSING, phrase(said, words(said)) or "이 내용", at, piece=sentence)
        return Spot(FOUND, clip(sentence, wanted, numbers), at, piece=sentence)

    exact = next(((s, at) for s, at in lines if _squash(said) and (_squash(said) in _squash(at) or _squash(said) in _squash(s))), None)
    if exact is not None and len(said) >= 2:
        return there(*exact, [said, *words(said)])
    wanted = words(said)
    numbers = {n for n in _numbers([said]) if len(n.replace(".", "")) >= 2 and not re.fullmatch(r"20\d\d", n)}
    if not wanted and not numbers:
        return whole
    scored = [(_score(s, wanted, numbers), -i, s, at) for i, (s, at) in enumerate(lines)]
    best = max(scored, default=(0.0, 0, "", ""))
    if best[0] > 0:
        return there(best[2], best[3], wanted, numbers)
    return Spot(MISSING, phrase(said, wanted)) if wanted else whole
