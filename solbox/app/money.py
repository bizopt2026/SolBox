"""영업기회 예상 금액: 한국식 단위("3.5억", "5천만", "350,000,000") 읽기와 표시. 저장은 원 단위 정수."""
from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal

AMOUNT_HELP = "금액은 3.5억, 5천만, 350000000 처럼 적어 주세요."

_UNITS = {"억": 100_000_000, "천만": 10_000_000, "백만": 1_000_000, "만": 10_000, "천": 1_000, "": 1}
_PART = re.compile(r"(\d+(?:\.\d+)?)(억|천만|백만|만|천)?")
_EOK, _MAN = 100_000_000, 10_000


AMOUNT_MAX = Decimal(10) ** 16  # 1경 원. 이보다 큰 예상 금액은 입력 실수로 본다 (SQLite 정수 한도 약 922경 안)
AMOUNT_TOO_BIG = "금액이 너무 커요. 1경 원보다 작게 적어 주세요 (예: 3억, 5000만)."


def parse_amount(text: str | None) -> int | None:
    """빈 글이면 None. 읽을 수 없거나 0 이하이거나 원 밑 자리가 남으면 ValueError(AMOUNT_HELP)."""
    raw = re.sub(r"[\s,]", "", text or "")
    if raw.endswith("원"):
        raw = raw[:-1]
    if not raw:
        return None
    total, pos = Decimal(0), 0
    for m in _PART.finditer(raw):
        if m.start() != pos:
            break
        total += Decimal(m.group(1)) * _UNITS[m.group(2) or ""]
        pos = m.end()
    if pos != len(raw) or total <= 0 or total != total.to_integral_value():
        raise ValueError(AMOUNT_HELP)
    if total > AMOUNT_MAX:
        raise ValueError(AMOUNT_TOO_BIG)  # DB 정수 칸(64비트)에 들어가지 않으면 저장할 때 500 이 났다 (베타 점검 2026-11-27)
    return int(total)


def _eok_text(value: int) -> str:
    n = (Decimal(value) / _EOK).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{n.normalize():f}억"


def format_amount(value: int | None) -> str:
    """표시: 소리 내어 읽는 대로 "1,234억 5천만 원", "7천만 원", "2,500만 원". 1만 원 밑 자리는 반올림하고, 1만 원보다 작으면 "9,000원". None 이면 빈 글.

    화면, AI 에게 보내는 글, 지식 사본이 같이 쓴다. 만 원 단위로 떨어지는 금액은 이 글을 parse_amount 로 다시 읽으면 같은 값이다."""
    if value is None:
        return ""
    man = int((Decimal(value) / _MAN).quantize(Decimal(1), rounding=ROUND_HALF_UP)) if value >= _MAN else 0
    if not man:
        return f"{value:,}원"
    eok, rest = divmod(man, _EOK // _MAN)
    small = "" if not rest else f"{rest // 1000}천만" if rest % 1000 == 0 else f"{rest:,}만"
    return " ".join(x for x in (f"{eok:,}억" if eok else "", small, "원") if x)


def chart_amount(value: int | None) -> str:
    """그래프 막대 위처럼 자리가 좁은 곳의 짧은 글: "12.35억"(소수 둘째 자리까지). 눈금("5억")과 같은 단위. 정확한 금액은 풍선말과 표에 format_amount 로 있다."""
    return _eok_text(value) if value and value >= _EOK else format_amount(value)


def edit_text(value: int | None) -> str:
    """폼에 다시 채울 글. 다시 읽으면 같은 값이 되도록, 단위로 딱 떨어지지 않으면 원 단위 숫자로 쓴다."""
    if value is None:
        return ""
    if value >= _EOK and value % 1_000_000 == 0:
        return _eok_text(value)
    if _MAN <= value < _EOK and value % _MAN == 0:
        return f"{value // _MAN:,}만"
    return f"{value:,}"


def shown_text(text: str | None) -> str:
    """칸에 적은 금액 글을 화면의 금액 글로 ("3.5억" → "3억 5천만 원"). 읽을 수 없으면 적은 그대로 (고치라는 말은 칸의 오류가 한다)."""
    try:
        return format_amount(parse_amount(text))
    except ValueError:
        return text or ""


_COEF = r"(?=\d)(?:\d{1,4}[ \t]*[천백십][ \t]*){0,3}(?:\d[\d,]*(?:\.\d+)?)?"  # 단위 앞의 수: "3,500", "1.2", "5천", "1천 2백"
_SPOKEN = re.compile(rf"(?<![\d.,])(?:({_COEF})[ \t]*조)?[ \t]*(?:({_COEF})[ \t]*억(?:[ \t]*(\d)[ \t]*천(?![ \t]*(?:[만원명개건대곳]|\d)))?)?[ \t]*(?:({_COEF})[ \t]*만)?(?:[ \t]*({_COEF})(?=[ \t]*원))?")
_SPACES = str.maketrans(dict.fromkeys("\u00a0\u202f\u2009", " "))  # PDF 에서 온 글의 줄바꿈 없는 빈칸들: 보통 빈칸으로 읽는다 (글자 수는 그대로라 자리도 같다)
_TENS = {"천": 1000, "백": 100, "십": 10}


def _coef(text: str) -> Decimal:
    total, rest = Decimal(0), re.sub(r"[ \t,]", "", text)
    for n, unit in re.findall(r"(\d+)([천백십])", rest):
        total += int(n) * _TENS[unit]
    tail = re.sub(r"\d+[천백십]", "", rest)
    return total + Decimal(tail) if tail else total


def _plain(m: re.Match) -> str | None:
    """찾은 금액을 숫자 하나로. 이미 숫자 하나면 None."""
    jo, eok, cheon, man, won = m.groups()
    parts = [(x, u) for x, u in ((jo, 10 ** 12), (eok, _EOK), (f"{cheon}000" if cheon else None, _MAN), (man, _MAN), (won, 1)) if x]
    if not parts or (len(parts) == 1 and not re.search("[천백십]", parts[0][0])):
        return None
    total = sum(_coef(x) * u for x, u in parts)
    unit, name = next((u, n) for u, n in ((10 ** 12, "조"), (_EOK, "억"), (_MAN, "만"), (1, "")) if any(u == p for _x, p in parts))
    if unit == _MAN and won:
        unit, name = 1, ""
    return f"{(total / unit).normalize():f}{name}"


def spoken(text: str) -> list[tuple[int, int, str]]:
    """글 속의 읽는 대로 적은 금액마다 (시작, 끝, 숫자 하나로 바꾼 글). 앞뒤 빈칸은 빼고. 화면이 그 금액의 자리를 찾을 때도 쓴다."""
    out = []
    for m in _SPOKEN.finditer((text or "").translate(_SPACES)):
        if m[0].strip(" \t") and (plain := _plain(m)) is not None:
            start = m.start() + len(m[0]) - len(m[0].lstrip(" \t"))
            out.append((start, m.start() + len(m[0].rstrip(" \t")), plain))
    return out


def one_number(text: str) -> str:
    """글 속의 읽는 대로 적은 금액을 숫자 하나로: "1억 2천만 원" → "1.2억 원", "7천만 원" → "7000만 원", "3만 5천 원" → "35000 원". 가장 큰 단위로 적는다. 빈칸은 한 모양으로 바꾼다.
    이미 숫자 하나인 것("1.2억", "3,500만 원")은 그대로 둔다. 숫자를 견주는 검사는 먼저 이것을 거친다: 거치지 않으면 "1"과 "2"로 따로 읽혀 확인하지 않은 금액이 지나간다."""
    text, out, at = (text or "").translate(_SPACES), [], 0
    for start, end, plain in spoken(text):
        out += [text[at:start], plain]
        at = end
    return "".join([*out, text[at:]])
