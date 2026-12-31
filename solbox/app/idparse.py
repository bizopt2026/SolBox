"""화면에서 오는 번호 문자열을 안전하게 정수로: ASCII 10진수이고 18자리 이하일 때만 (SQLite 정수 범위 안, "²" 같은 글자는 거른다)."""
from __future__ import annotations

MAX_ID_DIGITS = 18


def parse_id(raw) -> int | None:
    """번호로 읽을 수 있으면 정수, 아니면 None."""
    text = str(raw if raw is not None else "").strip()
    return int(text) if text.isascii() and text.isdecimal() and len(text) <= MAX_ID_DIGITS else None


def path_number(raw: str) -> int | None:
    """주소에 적힌 번호: ASCII 숫자만 (앞뒤 빈칸도 받지 않는다). 주소 검사와 화면이 같은 번호를 읽도록 둘 다 이 규칙을 쓴다 (`visibility.attach`)."""
    return parse_id(raw) if raw == raw.strip() else None


def real_ids(numbers) -> list[int]:
    """여러 개 고르기로 온 정수들 가운데 기록 번호가 될 수 있는 것만 (받은 순서). 범위를 넘는 수를 그대로 조회하면 OverflowError 로 500 이 된다."""
    return [n for n in numbers if 0 < n < 10**MAX_ID_DIGITS]
