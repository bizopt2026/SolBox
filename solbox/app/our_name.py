"""우리 회사 이름의 표기 (2027-01-01): 설정 하나(`deck_company`)에서 영문과 한글 표기를 함께 만든다. 고객용 글에서 다른 기록의 이름을 가릴 때 우리 이름은 남기려고 쓴다 (`past_proposals.names`).

- 낱말마다: 회사 이름에 흔한 낱말은 영어와 한글 표기(`_WORDS`), 영문 머리글자는 그대로와 읽는 소리(`_LETTERS`). 한글로 적은 이름에서도 거꾸로 만든다. 모르는 낱말은 적힌 그대로 둔다.
- **이름 전체만** 만든다. 앞 낱말만 따로 내지 않는다: 그 낱말이 이름인 다른 고객을 가리지 못하게 된다.
- 띄어쓰기와 대소문자는 찾는 쪽이 가리지 않는다.
- 저절로 만들지 못하는 표기는 설정 `deck_company_aliases` 에 적는다 (보통은 필요 없다).
"""
from __future__ import annotations

import re
import unicodedata
from itertools import product

COMPANY = "kt engineering"  # 설정이 비어 있을 때 우리 이름으로 보는 것 (표지에는 쓰지 않는다)
MAX = 64
_LETTERS = {"a": ("에이",), "b": ("비",), "c": ("씨", "시"), "d": ("디",), "e": ("이",), "f": ("에프",), "g": ("지",), "h": ("에이치",), "i": ("아이",), "j": ("제이",), "k": ("케이",), "l": ("엘",), "m": ("엠",),
            "n": ("엔",), "o": ("오",), "p": ("피",), "q": ("큐",), "r": ("알",), "s": ("에스",), "t": ("티",), "u": ("유",), "v": ("브이",), "w": ("더블유",), "x": ("엑스",), "y": ("와이",), "z": ("제트", "지")}
_WORDS = {
    "engineering": ("엔지니어링",), "energy": ("에너지",), "electric": ("일렉트릭",), "electronics": ("일렉트로닉스",), "power": ("파워",), "system": ("시스템",), "systems": ("시스템즈", "시스템스"), "solution": ("솔루션",),
    "solutions": ("솔루션즈", "솔루션스"), "tech": ("테크",), "technology": ("테크놀로지",), "technologies": ("테크놀로지스",), "telecom": ("텔레콤",), "network": ("네트워크",), "networks": ("네트웍스", "네트워크스"),
    "service": ("서비스",), "services": ("서비스", "서비시스"), "industry": ("인더스트리",), "industries": ("인더스트리즈", "인더스트리스"), "construction": ("컨스트럭션",), "holdings": ("홀딩스",), "group": ("그룹",), "korea": ("코리아",),
    "global": ("글로벌",), "international": ("인터내셔널", "인터내셔날"), "partners": ("파트너스",), "lab": ("랩",), "labs": ("랩스",), "data": ("데이터",), "digital": ("디지털",), "media": ("미디어",), "soft": ("소프트",),
    "software": ("소프트웨어",), "design": ("디자인",), "security": ("시큐리티",), "mobile": ("모바일",), "bio": ("바이오",), "chemical": ("케미칼", "케미컬"), "logistics": ("로지스틱스",), "company": ("컴퍼니",), "smart": ("스마트",),
    "green": ("그린",), "city": ("시티",), "cloud": ("클라우드",), "works": ("웍스",), "consulting": ("컨설팅",), "innovation": ("이노베이션",), "robotics": ("로보틱스",), "motors": ("모터스",), "materials": ("머티리얼즈", "머티리얼스"),
}
_FORM = re.compile(r"\(주\)|주식회사|\(유\)|유한회사|[,.]?\s*\b(?:co|inc|ltd|corp|llc)\b\.?", re.I)  # 회사의 꼴은 이름이 아니다
_KOREAN = sorted(((ko, en) for en, kos in _WORDS.items() for ko in kos), key=lambda x: -len(x[0]))
_SOUNDS = sorted(((ko, en) for en, kos in _LETTERS.items() for ko in kos), key=lambda x: -len(x[0]))


def _latin(token: str) -> tuple[str, ...]:
    low = token.lower()
    if low in _WORDS:
        return (token, *_WORDS[low])
    if len(low) <= 4 and (token.isupper() or not re.search(r"[aeiou]", low)):  # 머리글자
        return (token, *map("".join, product(*(_LETTERS[c] for c in low))))
    return (token,)


def _hangul(token: str) -> tuple[str, ...]:
    """한글로 적은 낱말과 그 영문. 머리글자를 읽은 소리와 아는 낱말로 남김없이 나뉠 때만 영문을 낸다."""
    def split(rest: str) -> list[str] | None:
        if not rest:
            return []
        for ko, en in (*_KOREAN, *_SOUNDS):
            if rest.startswith(ko) and (tail := split(rest[len(ko):])) is not None:
                return [en, *tail]
        return None

    parts = split(token) if len(token) >= 2 else None
    if not parts or len(parts) == 1 and len(parts[0]) == 1:
        return (token,)
    return (token, *(x for x in map("".join, product(*((en, *_LETTERS.get(en, _WORDS.get(en, ()))) for en in parts))) if x != token))


def spellings(name: str, aliases=()) -> list[str]:
    """`name` 을 적는 법들 (적힌 그대로가 처음). 비어 있으면 `COMPANY`."""
    text = " ".join(_FORM.sub(" ", unicodedata.normalize("NFKC", str(name or ""))).split()) or COMPANY
    tokens = re.findall(r"[A-Za-z]+|[가-힣]+|[^A-Za-z가-힣\s]+", text)
    made = [" ".join(x) for _n, x in zip(range(MAX), product(*(_latin(t) if t.isascii() and t.isalpha() else _hangul(t) if re.fullmatch(r"[가-힣]+", t) else (t,) for t in tokens)))]
    return list(dict.fromkeys([text, *made, *(a for a in (str(x).strip() for x in aliases) if a)]))
