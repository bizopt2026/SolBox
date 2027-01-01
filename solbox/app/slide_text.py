"""구성안 한 장에서 "확인할 곳"이 가리키는 문장 찾기 (모양 규칙 7-5, 처음 쓰는 사람 시험 2027-01-01). AI 를 부르지 않고, 저장하지도 않는다.

확인 항목은 "설치 일정" 처럼 낱말일 때가 많아 무엇을 볼지 모른다. 그 낱말이 든 문장을 이 장의 글에서 찾아 보이고, 없으면 없다고 말한다.
틀린 문장을 보이는 것이 없다고 말하는 것보다 나쁘다: 낱말의 절반이 안 되게 맞으면 찾지 못한 것으로 본다."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache

from app import checks, money, past_proposals
from app.korean import final_consonant
from app.proposals import NO_SOURCE_NOTE, PAST_RESULT_CHECK, SECTION_MOVE_CHECK, SKILL_LEAK_CHECK, _numbers, _visible_texts

_BLANK = re.compile(r"(?:(?<![가-힣])미정|추후\s*(?:확정|결정|협의|기재|작성)|(?:작성|확인|입력)\s*(?:예정|필요)|(?<![A-Za-z])TB[DC]|[○□]{2,}|_{2,}|\?{2,})\s*[.)\]]?\s*$", re.IGNORECASE)  # 값 대신 자리만 적은 문장
QUOTE_MAX = 40  # 따옴표에 넣는 문장의 길이 (넘으면 그 낱말 앞뒤만)
NAME_WORDS = 4  # 이름의 낱말 수
WORD_MAX = 20  # "이 장에 … 이 아직 없어요" 에 넣는 말의 길이

FOUND, MISSING, GONE, WHOLE = "found", "missing", "gone", "whole"

_PREFIX = re.compile(r"^(?:%s)\s*[:,]?\s*" % "|".join(re.escape(x) for x in (*checks.EVIDENCE_PREFIXES, checks.NUMBER_UNVERIFIED, checks.EFFECT_UNVERIFIED, checks.PRICE_MIXED)))
_DROPPED = re.compile(r"(?:빠진 \w+|강조하지 않았어요): (.+)$")
_TAIL = re.compile(r"(?:\s*[.?]|(?<=[을를])\s+\S+할 것|(?:^|\s+)(?:미정|(?:(?:확인|검토)\s*(?:[이가]\s*)?)?필요(?:해요|합니다|함)?|확인(?:해 주세요|하기|할 것)?|여부))\s*$")  # 그 앞의 조사는 `_bare` 가 뗀다
_CLAUSE = re.compile(r"[을를은는]\s|는지|인지|한지|나요|까요|[요다]$|,")
_VERB = re.compile(r"(?:는지|인지|한지|나요|까요|[어아해예]요|세요|니다|하는|있는|없는|되는|맞는|했는|하기|하고|하여|해야|으면|다면)$")
_JOSA = re.compile(r"(?:에서는|에서|에게|으로|까지|부터|처럼|보다|마다|이나|과의|와의|[은는이가을를의에로와과도만])$")
_SUBJECT = re.compile(r"[은는이가을를]$")
# 끝 글자가 조사와 같은 이름씨. 받침과 맞지 않아 조사일 수 없는 것("단가", "통로", "효과", "차이")은 `_bare` 가 받침으로 가리므로 여기 적지 않는다
_NOUN = re.compile(
    r"(?:최저가|최고가|매가|추가|허가|휴가|소비자가|투자가|사업가|물가|주가|시가|대가|수가"
    r"|높이|길이|깊이|넓이|종이|놀이|어린이"
    r"|(?<!위원)(?<!협)(?<!사)(?<!국)(?<!의)(?<!학)(?<!대)(?<!교)(?<!시)(?<!명)(?<!^기)회의|협의|(?<![결조종통적])합의|논의|(?<![전주부자공방질])문의|(?<![중도핵관])심의|(?<![조안물사])건의|편의|(?<!건)강의|(?<![해연])결의|부주의|유의|사전동의|주민동의"
    r"|(?<![제정속온한강용농습])도로|(?<!위원)(?<!협)(?<!사)(?<!^기)회로|배수로|급수로|철로|선로"
    r"|온도|습도|농도|속도|밀도|강도|빈도|연도|년도|철도|척도|궤도|조도|순도|난이도|상수도|하수도|(?:만족|신뢰|선호|중요|인지|완성|숙련|활용|이용|기여|오염|집중|정확|이해|위험|투명|해상|혼잡|청결|참여)도|경기도|강원도|제주도"
    r"|(?<![연해체완])결과|(?<![구작완특정])성과|경과|통과"
    r"|불만|미만)$")
_ONE = frozenset("값돈땅집일날곳것표글힘팀끝점")  # 한 글자 이름씨: "값이" 의 "이" 는 조사다
_STOP = frozenset("확인 필요 여부 검토 자료 내용 실제 현재 해당 관련 기준 정확 최신 출처 근거 고객 제안 위해 대한 대해 통해 따라 경우 정도 가능 추가 다시 먼저 함께 모두 또는 그리고 우리 이번 부분 사항 것 수 및 본문 리서치".split())
# 이 낱말은 그 말이 없어도 그런 값이 적힌 문장이면 맞는 것으로 본다 ("설치 일정" → "3월에 설치를 시작해요")
_VALUES = (
    (("일정", "날짜", "기간", "시기", "기한"), re.compile(r"\d\s*(?:년|월|일|주|개월)|[한두세네]\s?달|넉 달|석 달")),
    (("금액", "가격", "비용", "단가", "요금", "투자비", "임대료"), re.compile(r"\d[\d,.]*\s*[천백만억]*\s*원")),
    (("수치", "숫자", "수량", "비율", "대수", "면적", "용량", "사용량"), re.compile(r"\d")),
)


# 수는 단위까지 하나로 읽는다: "3억 원", "30%", "12개월", "32면". 뒤에 붙은 조사와 말끝("원은", "%를", "개월입니다")도 그 수의 것이다
# 그 글자로 시작하는 다른 낱말("3 일정", "2 원본")은 단위가 아니다
_UNITS = (r"%p?|퍼센트|원(?![장본문인칙단료격자활래])|개월|달(?![러성])|년|월(?!세)|일(?![정반부괄])|주(?![민택차문요])|시간|분(?![기석류야])|kWh|MWh|GWh|kWp|kW|MW|GW|㎡|m²|m2|km|cm|mm|kg|톤|평(?![가균])|면(?![적담])"
          r"|대(?![상안비책응출])|곳|개(?![선발요])|명(?!세)|건(?![물설축강])|배(?![터전관선수치])|장(?![비치소애기])|층|동(?![의작])|호|회(?![의사수선])|차(?![이량])|인(?![건허원])|가지|단계|세대|가구|기(?![간준술업])|식(?![당별])")
_BIG = r"조(?![건사달정치명례직])|억(?!제)|만(?![족큼기료약성])"
_QTY = re.compile(rf"(?<![A-Za-z\d.,])(\d[\d,]*(?:\.\d+)?)(?:\s*({_BIG}))?(?:\s*({_UNITS}))?", re.IGNORECASE)
_DAY = re.compile(r"(?<!\d)(\d{1,2})\s*월\s*(\d{1,2})\s*일")
_SCALE = {"": 1, "만": 10 ** 4, "억": 10 ** 8, "조": 10 ** 12}
_SPELLED = r"(?:수|몇\s?)?[일이삼사오육칠팔구]?[십백천만억][일이삼사오육칠팔구십백천만억]*"  # 숫자 없이 적은 수: "천만", "수천만"
_SAID_NUMBER = re.compile(rf"(?<![가-힣]){_SPELLED}\s*원(?![장본문인칙단료격자활래])[가-힣]*")
_UNIT_WORD = re.compile(rf"(?:{_UNITS}|{_SPELLED})", re.IGNORECASE)
# 이름이 아니라 처지를 말하는 끝말: "단가 모름", "자료 없음", "금액 추정"
_STATE = re.compile(r"(?:없음|있음|모름|않음|안됨|못함|미정|미상|(?<![가-힣])미(?:확인|확정|결정|제출|기재|작성|포함|반영|검증|공개|입력|제공|협의|산정)|(?<![가-힣])재(?:확인|검토|산정|협의|계산|작성|조사|측정|논의|요청|견적)|요망|바람|추가|별도|최종|다시|직접|불명|불가|가능|예정|추정|예상|가정|보류|누락|제외|삭제|부족|(?:추정|예정|예상|가정|미정)임|[가-힣](?<![전관거자결포])함|(?<![가-힣])(?:전|후|중|것|수|등|안|못|뺌|됨|함|임))$")


@dataclass(frozen=True)
class Spot:
    """`kind`: found = `text` 문장이 이 장에 있다, missing = 이 장에 없다(`text` 는 그 이름. 이름을 깔끔하게 만들 수 없으면 빈 글), gone = 있던 숫자를 그사이 고쳐 이제 없다, whole = 장 전체 이야기라 문장을 고르지 않는다(`text` 는 장 제목).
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


def dropped_from(text: str) -> str:
    """"빠진 수치: …" 처럼 서버가 장에서 뺀 것의 글. 그런 항목이 아니면 빈 글."""
    m = _DROPPED.search(str(text or ""))
    return m[1] if m else ""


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
    return "".join(text.split()).casefold()


def _bare(word: str, josa: re.Pattern = _JOSA) -> str:
    """끝의 조사를 뗀 낱말. 이름씨의 끝 글자가 조사와 같으면("단가", "회의", "도로", "온도") 떼지 않는다: 받침과 맞지 않는 것은 조사가 아니고, 맞는 것은 `_NOUN` 이 가린다."""
    m = josa.search(word)
    if m is None or not m.start() or len(word) == 2 and word[0] not in _ONE:
        return word
    stem, said = word[:m.start()], m[0]
    if not "가" <= stem[-1] <= "힣":  # "ROI가": 받침을 어림하지 않는다
        return stem
    final = final_consonant(stem)
    fits = (final not in (0, 8) if said == "으로" else final in (0, 8) if said == "로" else bool(final) if said[0] in "은이을과" else not final if said[0] in "는가를와" else True)
    return stem if fits and not (len(said) == 1 and len(word) > 2 and _NOUN.search(word)) else word


def _without_numbers(text: str) -> str:
    """수를 단위와 뒤에 붙은 말까지 통째로 뺀 글: "3억 원은 추정" → "추정"."""
    return _SAID_NUMBER.sub(" ", re.sub(_QTY.pattern + r"[가-힣]*", " ", money.one_number(text), flags=re.IGNORECASE))


def quantities(text: str) -> dict[tuple[str, Decimal], str]:
    """글 속의 수 {(단위, 크기): 적힌 글}. "1억 2천만 원" 과 "1.2억원" 은 같고, 2년은 24개월이다. 단위를 적지 않았으면 단위가 빈 글이다. 날짜는 ("월일", 310), 달만 적었으면 ("월", 3)."""
    text, out = money.one_number(text), {}
    for m in _DAY.finditer(text):
        out["월일", Decimal(int(m[1]) * 100 + int(m[2]))] = m[0]
    for m in _QTY.finditer(_DAY.sub(lambda m: f"{m[1]}월", text)):
        size, unit = Decimal(m[1].replace(",", "")) * _SCALE[m[2] or ""], (m[3] or "").lower()
        unit = {"퍼센트": "%", "%p": "%", "달": "개월", "m2": "㎡", "m²": "㎡"}.get(unit, unit)
        if unit == "년":
            unit, size = ("연도", size) if size >= 1000 else ("개월", size * 12)
        out[unit, size] = m[0].strip()
    return out


def _meet(asked: dict, here: dict) -> tuple[int, bool]:
    """(같은 수가 몇 개인가, 같은 단위의 다른 수만 있는가). 한쪽이 단위를 적지 않았으면 크기만 견준다."""
    same = sum(1 for unit, size in asked if any(size == s and (unit == u or not unit or not u) for u, s in here))
    return same, not same and any(unit and unit == u for unit, _ in asked for u, _ in here)


def words(text: str) -> list[str]:
    """찾을 낱말: 조사와 물음·풀이 끝을 떼고, 어느 글에나 있는 말은 뺀다."""
    out = []
    for token in re.findall(r"[가-힣A-Za-z][가-힣A-Za-z0-9+-]*", _without_numbers(text)):
        if token in _STOP or _VERB.search(token):
            continue
        if len(token) > 2 and "가" <= token[-1] <= "힣":
            token = _bare(token)
        if len(token) >= 2 and token not in _STOP and token not in out:
            out.append(token)
    return out


def _value(word: str) -> re.Pattern | None:
    return next((pattern for names, pattern in _VALUES if word.endswith(names)), None)


_ABSENT = re.compile(r"(?:(?:자료|출처|근거|본문|원문|문서|기록)에(?:는|서|서는|도)?\s*)?(?:없|뺐|뺌|넣지\s*(?:않|못)|찾지\s*못|못\s*찾|나오지\s*않|적혀\s*있지\s*않)")
_PROOF = re.compile(r"(?:근거|출처|자료|증빙)(?:가|는|도|를)?\s*$")


def _absent(said: str) -> str:
    """"전력비 단가가 자료에 없습니다" 처럼 값이 없다거나 뺐다고 말하는 항목에서 그 값의 마지막 낱말("단가"). 그런 항목이 아니면 빈 글. "근거가 없다" 는 값이 없다는 말이 아니다."""
    m = _ABSENT.search(said)
    before = words(said[:m.start()]) if m and not _PROOF.search(said[:m.start()]) else []
    return before[-1] if before else ""


def _score(sentence: str, wanted: list[str], asked: dict, absent: str = "") -> float:
    """얼마나 그 말인가. 수가 적힌 항목은 그 수가 단위까지 같아야 한다: 같은 단위의 다른 수만 있으면 다른 말이다. 값을 묻는 낱말(일정·금액 …)이 있으면 그 말이나 그런 값이 꼭 있어야 하고, 낱말의 절반은 맞아야 한다. 아니면 0.
    수가 단위까지 적힌 항목과 값이 없다고 말하는 항목(`absent` = 그 값의 낱말)은 값의 꼴만 닮은 것을 세지 않는다: 그 낱말이 문장에 실제로 있어야 한다."""
    flat, got, valued, asks = _squash(sentence), 0.0, False, False
    for w in wanted:
        pattern = _value(w)
        asks = asks or pattern is not None
        if _squash(w) in flat:
            got, valued = got + 1, valued or pattern is not None
        elif pattern is not None and not absent and not any(u for u, _ in asked) and pattern.search(sentence):
            got, valued = got + .6, True
    if asked:
        same, other = _meet(asked, quantities(sentence))
        if same and (got or not wanted or any(u in ("원", "%", "월일") or s >= 10 for u, s in asked)):  # "1명", "2곳" 같은 작은 수는 낱말도 하나는 같아야 한다
            return got + 3 * same
        if other:
            return 0.0
    if absent and _squash(absent) not in flat:
        return 0.0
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


def _is_name(text: str) -> bool:
    """"… 이 비어 있어요" 와 고객용 글의 "…: 값" 에 넣어도 되는 이름인가. 확실할 때만 참: 수나 단위, 조사, 문장의 끝이 하나라도 있으면 아니다."""
    parts = text.split()
    return (2 <= len(text) <= WORD_MAX and len(parts) <= NAME_WORDS and re.fullmatch(r"[가-힣A-Za-z0-9 ·/&+-]+", text) is not None and not quantities(text) and not _CLAUSE.search(text)
            and not any(_VERB.search(w) or _bare(w) != w or re.fullmatch("원[은이을의도만]", w) or (len(w) == 1 or len(parts) == 1 or w[0] in "수몇십백천만억") and _UNIT_WORD.fullmatch(w) for w in parts) and not _STATE.search(parts[-1]) and bool(words(text)))


def phrase(text: str) -> str:
    """비어 있는 것의 이름: 항목에서 "확인 필요" 같은 끝말을 뗀 짧은 이름("설치 일정"). 이름으로 쓸 수 있다고 확실하지 않으면 빈 글: 화면은 원래 문장을 그대로 보인다."""
    short = text.strip()
    while (cut := _TAIL.sub("", short)) != short:
        head, _, last = cut.rpartition(" ")
        short = f"{head} {_bare(last, _SUBJECT)}".strip()
    short = short.rstrip(" :·-")
    whole = {w.strip(".,?:·-") for w in text.split()}
    whole |= {_bare(w, _SUBJECT) for w in whole}
    return short if _is_name(short) and all(w in whole for w in short.split()) else ""  # 원래 글에 온전한 낱말로 있는 것만: "미확인" 을 "미" 로 자르지 않는다


def name_gone(slide: dict, text: str) -> bool:
    """다른 기록의 이름을 가리키는 항목인데 그 이름이 이 장에 이제 없는가: 남은 곳으로 세지 않는다 (표시는 다음 저장 때 떨어진다, `past_proposals.settle_notes`)."""
    name = checks.other_record_name(text)
    return bool(name) and not any(past_proposals.named(t, name) for t in _visible_texts(slide))


def find(slide: dict, text: str, lines: list[tuple[str, str]] | None = None, others: past_proposals.Names | None = None) -> Spot:
    """확인 항목 `text` 가 가리키는 이 장의 글. `lines` 는 미리 센 `units(slide)`. `others` 를 주면 이름이 누구의 것인지까지 본다."""
    text, title = str(text or "").strip(), _t(slide.get("title")) or "(제목 없음)"
    whole = Spot(WHOLE, clip(title, []))
    if text in (NO_SOURCE_NOTE, checks.NO_FIGURE_SOURCE_NOTE, checks.CHART_TO_TABLE_NOTE, checks.WEB_RESEARCH_CHECK) or text.startswith(checks.SOURCE_UNVERIFIED) or checks.is_material_unverified(text):
        return whole
    lines = units(slide) if lines is None else lines
    if (name := checks.other_record_name(text)):
        others = others or past_proposals.Names()
        if hits := [(s, at) for s, at in lines if others.has(s, name)]:
            return Spot(FOUND, clip(hits[0][0], [name]), hits[0][1], more=any(at != hits[0][1] for _, at in hits[1:]), piece=hits[0][0])
        return whole if any(others.has(t, name) for t in _visible_texts(slide)) else Spot(GONE)  # 표의 머리처럼 문장으로 세지 않는 칸에 있을 수 있다
    if (dropped := dropped_from(text)):
        return Spot(MISSING, phrase(dropped))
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
            return Spot(MISSING, phrase(said), at, piece=sentence)
        return Spot(FOUND, clip(sentence, wanted, numbers), at, piece=sentence)

    exact = next(((s, at) for s, at in lines if _squash(said) and (_squash(said) in _squash(at) or _squash(said) in _squash(s))), None)
    if exact is not None and len(said) >= 2:
        return there(*exact, [said, *words(said)])
    wanted = words(said)
    asked = quantities(said)
    if any(u == "월일" for u, _ in asked):  # 날짜까지 적었으면 달만 같은 것은 같은 날이 아니다
        asked = {k: v for k, v in asked.items() if k[0] != "월"}
    if not wanted and not asked:
        return whole
    absent = _absent(said)
    scored = [(_score(s, wanted, asked, absent), -i, s, at) for i, (s, at) in enumerate(lines)]
    best = max(scored, default=(0.0, 0, "", ""))
    if best[0] > 0:
        return there(best[2], best[3], wanted, _numbers([said]))
    return Spot(MISSING, phrase(said))


_PLAIN = frozenset((SECTION_MOVE_CHECK, SKILL_LEAK_CHECK, PAST_RESULT_CHECK, checks.AUX_CHART_DROPPED_NOTE))  # 문장을 가리키지 않는, 서버가 남긴 항목


def _same_as(slide: dict, text: str, lines: list[tuple[str, str]]):
    """한 번에 확인해도 되는 항목끼리 같은 값: 이 장의 같은 문장 하나를 가리키거나, 비어 있는 같은 것을 가리킬 때. 여러 문장을 가리키는 항목과 장 전체 이야기는 혼자다."""
    if text in _PLAIN or checks.is_other_record(text):  # 이름은 고치는 까닭이 달라 같은 문장이어도 따로 본다
        return text
    spot = find(slide, text, lines)
    if spot.piece and not spot.more:
        return (spot.at, spot.piece)
    if spot.kind == MISSING and not spot.piece and spot.text:  # 이름을 확실히 아는 것만
        return (MISSING, spot.text)
    return text


def groups(slide: dict) -> list[list[str]]:
    """확인할 곳마다 그 항목들: 같은 문장을 두 번 확인시키지 않게 묶는다. 순서는 첫 항목의 순서."""
    notes = [t for t in slide.get("needs_check") or [] if isinstance(t, str)]
    if len(notes) < 2:
        return [[t] for t in notes]
    return [list(g) for g in _grouped(json.dumps({k: v for k, v in slide.items() if k not in ("checked", "handled", "sources")}, ensure_ascii=False, default=str))]


@lru_cache(maxsize=1024)
def _grouped(slide_json: str) -> tuple[tuple[str, ...], ...]:
    """목록과 홈은 제안마다 이 수를 여러 번 센다: 같은 장이면 다시 찾지 않는다."""
    slide, out = json.loads(slide_json), {}
    lines = units(slide)
    for t in slide["needs_check"]:
        if isinstance(t, str):
            out.setdefault(_same_as(slide, t, lines), []).append(t)
    return tuple(map(tuple, out.values()))


def together(slide: dict, text: str) -> list[str]:
    """`text` 와 함께 확인되는 항목들 (자기 포함)."""
    return next((g for g in groups(slide) if text in g), [text])
