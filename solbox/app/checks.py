"""시스템이 붙이는 확인 항목 문구. 문구는 데이터 안에 저장되므로 옛 문구도 계속 알아본다. 문구를 만드는 코드와 종류를 가르는 `check_kind` 가 같은 상수를 쓴다."""
from __future__ import annotations

NO_EVIDENCE = "근거 자료 없음"
SOURCE_UNVERIFIED = "출처 확인 불가"
NO_LINK = "출처 링크 없음"
UNOPENED = "본문을 열어 확인하지 못함"
UNKNOWN_SOLUTION = "후보에 없는 솔루션"

# 이 문구로 시작하면 근거 문제, 그 밖은 사용자가 정하거나 확인할 값이다.
EVIDENCE_PREFIXES = (NO_EVIDENCE, SOURCE_UNVERIFIED, NO_LINK, UNOPENED, UNKNOWN_SOLUTION)

NO_EVIDENCE_NOTE = f"{NO_EVIDENCE}: 내용 확인 필요"  # 출처 없는 장
NO_FIGURE_SOURCE_NOTE = f"{NO_EVIDENCE}: 핵심 수치·그래프의 값이 읽은 자료에 있는 값인지 확인 필요"  # 출처 없는 핵심 수치·그래프 장 (베타 AG)
CHART_TO_TABLE_NOTE = "그래프 값이 숫자가 아니거나 항목 수와 맞지 않아 표로 바꿨어요. 값을 확인해 주세요"
UNKNOWN_SOLUTION_NOTE = f"{UNKNOWN_SOLUTION}이 언급됨"
NO_LINK_NOTE = f"{NO_LINK}, 확인 필요"  # 링크 없는 동향
# 출처는 있지만 고객에게 보이는 글의 숫자가 그 출처 파일 글에 없을 때 (확인할 점: 단위를 바꿔 쓴 같은 값일 수도 있다)
NUMBER_UNVERIFIED = "출처 자료에서 확인되지 않은 숫자"
EFFECT_UNVERIFIED = "출처 자료에서 확인되지 않은 기대 효과"
WEB_RESEARCH_CHECK = "웹 조사 자료: 원문 확인"  # 출처에 웹 리서치 사본이 있는 장 (웹 숫자가 고객용 장에 그대로 들어가지 않게)


def source_unverified(path: str) -> str:
    return f"{SOURCE_UNVERIFIED}: {path}"


def no_evidence(text: str = "") -> str:
    return f"{NO_EVIDENCE}: {text}" if text else NO_EVIDENCE


def number_unverified(numbers) -> str:
    return f"{NUMBER_UNVERIFIED}: {', '.join(numbers)}"


def effect_unverified(text: str) -> str:
    return f"{EFFECT_UNVERIFIED}: {text}"


def is_unopened(text: str) -> bool:
    """"본문을 열어 확인하지 못함" 항목인가 (근거 문제 중 출처는 있으나 서버가 본문을 열어 보지 못한 경우: 노란 "본문 미확인"으로 보인다)."""
    return str(text or "").lstrip().startswith(UNOPENED)


def check_kind(text: str) -> str:
    """"evidence"(근거 문제) 또는 "decide"(확인할 점). 이름표는 ontology.CHECK_KINDS."""
    return "evidence" if str(text or "").lstrip().startswith(EVIDENCE_PREFIXES) else "decide"
