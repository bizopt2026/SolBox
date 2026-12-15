"""시·도 이름 읽기와 이웃 시·도 (입찰 공고 파트너 후보의 지역 우선 정렬, 2026-12-15).

DB 를 모르고 글자만 본다. 시·도는 줄인 이름("부산", "경남")으로 다룬다.
- `sido_of(글)`: 기관 이름·주소에서 시·도 하나 ("부산광역시교육청" → "부산", "경상남도 김해시 …" → "경남", "김해시청" → "경남").
- `sidos_in(글)`: 지역 제한 칸처럼 여러 지역이 적힌 글에서 시·도 모두 (적힌 순서).
- `NEIGHBORS`: 땅이 맞닿은 시·도 (대칭).
"""
from __future__ import annotations

import re

SIDO_FULL = {"서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천", "광주광역시": "광주",
             "대전광역시": "대전", "울산광역시": "울산", "세종특별자치시": "세종", "경기도": "경기", "강원도": "강원",
             "강원특별자치도": "강원", "충청북도": "충북", "충청남도": "충남", "전라북도": "전북", "전북특별자치도": "전북",
             "전라남도": "전남", "경상북도": "경북", "경상남도": "경남", "제주특별자치도": "제주", "제주도": "제주"}
SIDO_SHORT = ("서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원", "충북", "충남", "전북", "전남",
              "경북", "경남", "제주")

# 시·도 이름 없이 시 이름만 적힌 기관 ("김해시청", "포항시 시설관리공단"). 이름이 둘 이상의 시·도에 있는 곳(경기 광주시)은 넣지 않는다
_CITY = {
    "경기": "수원 성남 고양 용인 부천 안산 안양 남양주 화성 평택 의정부 시흥 파주 김포 광명 군포 하남 오산 이천 안성 의왕 양주 구리 포천 동두천 과천 여주",
    "강원": "춘천 원주 강릉 동해 태백 속초 삼척",
    "충북": "청주 충주 제천",
    "충남": "천안 공주 보령 아산 서산 논산 계룡 당진",
    "전북": "전주 군산 익산 정읍 남원 김제",
    "전남": "목포 여수 순천 나주 광양",
    "경북": "포항 경주 김천 안동 구미 영주 영천 상주 문경 경산",
    "경남": "창원 진주 통영 사천 김해 밀양 거제 양산",
    "제주": "서귀포",
}
CITY_SIDO = {f"{c}시": s for s, names in _CITY.items() for c in names.split()}

NEIGHBORS: dict[str, tuple[str, ...]] = {
    "서울": ("경기", "인천"),
    "인천": ("서울", "경기"),
    "경기": ("서울", "인천", "강원", "충북", "충남"),
    "강원": ("경기", "충북", "경북"),
    "충북": ("경기", "강원", "경북", "충남", "대전", "세종", "전북"),
    "충남": ("경기", "충북", "대전", "세종", "전북"),
    "대전": ("세종", "충남", "충북"),
    "세종": ("대전", "충남", "충북"),
    "전북": ("충남", "충북", "경북", "경남", "전남"),
    "전남": ("광주", "전북", "경남"),
    "광주": ("전남",),
    "경북": ("대구", "강원", "충북", "전북", "경남", "울산"),
    "대구": ("경북", "경남"),
    "울산": ("부산", "경남", "경북"),
    "부산": ("울산", "경남"),
    "경남": ("부산", "울산", "대구", "경북", "전북", "전남"),
    "제주": (),
}

_FULL_RE = re.compile("|".join(sorted(map(re.escape, SIDO_FULL), key=len, reverse=True)))
_WORD_RE = re.compile(r"[가-힣A-Za-z0-9]+")


def _hits(text: str) -> list[tuple[int, str]]:
    """(글 속 위치, 시·도) 모두. 온 이름은 어디서나, 줄인 이름·시 이름은 낱말 앞에서만 ("부산울산본부" → 부산, "경기장" 은 경기로 읽힐 수 있다)."""
    text = text or ""
    out = [(m.start(), SIDO_FULL[m.group()]) for m in _FULL_RE.finditer(text)]
    taken = [range(m.start(), m.end()) for m in _FULL_RE.finditer(text)]
    for w in _WORD_RE.finditer(text):
        if any(w.start() in r for r in taken):
            continue
        word = w.group()
        short = next((s for s in SIDO_SHORT if word.startswith(s)), None)
        if short:
            out.append((w.start(), short))
            continue
        city = next((c for c in CITY_SIDO if word.startswith(c)), None)
        if city:
            out.append((w.start(), CITY_SIDO[city]))
    return sorted(out)


def sido_of(text: str) -> str:
    """글에서 처음 나오는 시·도 (없으면 빈 글자)."""
    hits = _hits(text)
    return hits[0][1] if hits else ""


def sidos_in(text: str) -> list[str]:
    """글에 나오는 시·도 모두 (겹치지 않게, 나온 순서)."""
    return list(dict.fromkeys(s for _, s in _hits(text)))


def neighbors(sido: str) -> tuple[str, ...]:
    return NEIGHBORS.get(sido, ())
