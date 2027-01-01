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
AUX_CHART_DROPPED_NOTE = "보조 그래프의 값이 숫자가 아니거나 항목 수와 맞지 않아 뺐어요. 값을 확인해 주세요"
UNKNOWN_SOLUTION_NOTE = f"{UNKNOWN_SOLUTION}이 언급됨"
NO_LINK_NOTE = f"{NO_LINK}, 확인 필요"  # 링크 없는 동향
# 출처는 있지만 고객에게 보이는 글의 숫자가 그 출처 파일 글에 없을 때 (확인할 점: 단위를 바꿔 쓴 같은 값일 수도 있다)
NUMBER_UNVERIFIED = "출처 자료에서 확인되지 않은 숫자"
EFFECT_UNVERIFIED = "출처 자료에서 확인되지 않은 기대 효과"
PRICE_MIXED = "규격별 가격 확인"  # 두 규격의 가격을 섞은 범위, 다른 규격의 가격 (`proposals.price_spec_notes`)
OTHER_RECORD = "다른 기록의 이름"  # 참고한 지난 제안에서 왔을 수 있는 이름 (`past_proposals.Names`)
PAST_NUMBER = "지난 제안의 숫자"
WEB_RESEARCH_CHECK = "웹 조사 자료: 원문 확인"  # 출처에 웹 리서치 사본이 있는 장 (웹 숫자가 고객용 장에 그대로 들어가지 않게)


def material_unverified(name: str, linked: bool) -> str:
    """본문을 확인하지 않은 리서치 자료를 근거로 쓴 방향·장의 확인 항목 (app/materials.py). `linked` 는 출처 링크가 있는가."""
    return f"{UNOPENED if linked else NO_LINK}: 리서치 자료 '{name}'"


def is_material_unverified(text: str) -> bool:
    """`material_unverified` 문구인가. 확인함으로 표시하기 전에는 그 장을 고객용 제안서에 넣지 않는다 (`materials.customer_outline`)."""
    return str(text or "").startswith((f"{UNOPENED}: 리서치 자료 '", f"{NO_LINK}: 리서치 자료 '"))


def source_unverified(path: str) -> str:
    return f"{SOURCE_UNVERIFIED}: {path}"


def is_source_unverified(text: str) -> bool:
    """`source_unverified` 문구인가 (적힌 출처를 찾지 못한 경우)."""
    return str(text or "").startswith(SOURCE_UNVERIFIED)


def no_evidence(text: str = "") -> str:
    return f"{NO_EVIDENCE}: {text}" if text else NO_EVIDENCE


def number_unverified(numbers) -> str:
    return f"{NUMBER_UNVERIFIED}: {', '.join(numbers)}"


def price_mixed(value: str, right: list[str]) -> str:
    """자료에 한 규격의 값으로 없는 가격. `right` 는 자료에 적힌 가격."""
    return f"{PRICE_MIXED}: '{value}' 는 자료에 한 규격의 가격으로 없어요. 규격마다 나눠 적으세요" + (f" (자료의 가격: {', '.join(right)})" if right else "")


def is_price_mixed(text: str) -> bool:
    return str(text or "").startswith(PRICE_MIXED)


def price_mixed_value(text: str) -> str:
    """`price_mixed` 문구가 가리키는 가격."""
    return str(text or "").partition("'")[2].partition("'")[0]


def other_record(name: str) -> str:
    return f"{OTHER_RECORD}: {name}"


def is_other_record(text: str) -> bool:
    return str(text or "").startswith(f"{OTHER_RECORD}: ")


def other_record_name(text: str) -> str:
    """`other_record` 문구가 가리키는 이름. 그런 문구가 아니면 빈 글."""
    return str(text).removeprefix(f"{OTHER_RECORD}: ").strip() if is_other_record(text) else ""


def past_number(numbers) -> str:
    return f"{PAST_NUMBER}: {', '.join(numbers)}. 지금도 맞는지 확인해 주세요"


def effect_unverified(text: str) -> str:
    return f"{EFFECT_UNVERIFIED}: {text}"


def is_unopened(text: str) -> bool:
    """"본문을 열어 확인하지 못함" 항목인가 (근거 문제 중 출처는 있으나 서버가 본문을 열어 보지 못한 경우: 노란 "본문 미확인"으로 보인다)."""
    return str(text or "").lstrip().startswith(UNOPENED)


def check_kind(text: str) -> str:
    """"evidence"(근거 문제) 또는 "decide"(확인할 점). 이름표는 ontology.CHECK_KINDS."""
    return "evidence" if str(text or "").lstrip().startswith(EVIDENCE_PREFIXES) else "decide"
