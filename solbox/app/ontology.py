"""솔박스 온톨로지의 단일 정의. 대상 유형, 코드 값 목록, 관계, 지식 사본 경로 해석을 여기 한 곳에 둔다.

다른 코드는 이 모듈을 읽기만 한다 (`labels.py` 는 호환을 위해 이름을 다시 내보낼 뿐이다). 모델 클래스는 늦게 불러오므로
`app.models` 가 이 모듈의 상수를 써도 순환 참조가 생기지 않는다.

이름 공간: 같은 코드가 여러 곳에 쓰이므로 목록마다 이름을 붙였다.
- 준비 단계 `stage` 의 "intake"(아이템 접수) 와 대상 유형 `TYPES["intake"]`(올린 파일)
- 활동 종류 `activity_kind` 의 "partner"(파트너 미팅) 와 대상 유형 `TYPES["partner"]`
- 준비 단계 "tapping" 과 활동 종류 "tapping" (화면 이름은 둘 다 "고객 반응 확인")
저장된 값은 바꾸지 않는다. 물리 표·열 이름도 그대로이고, 코드의 이름과 다르면 `ObjectType.physical` 에 적는다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import NamedTuple

# ======================================================================================
# 코드 값 목록 (각각 한 번만 정의한다)
# ======================================================================================


@dataclass(frozen=True)
class CodeList:
    key: str
    label: str  # 이 목록의 한국어 이름
    items: dict[str, str]  # 코드 -> 화면 이름
    default: str | None = None
    descriptions: dict[str, str] = field(default_factory=dict)  # 코드 -> 한 문장 뜻 (툴팁·범례·도움말이 같은 글을 쓴다. 앱이 하는 일만 적는다)


STAGES = {  # 준비 단계 (솔루션. 화면 이름은 2027-01-01 에 바꿨다. 코드 값은 그대로)
    "intake": "아이템 접수",
    "tapping": "고객 반응 확인",
    "survey": "수요조사",
    "boxed": "제안 준비됨",
    "hold": "보류",
}
# 준비 단계의 뜻: 이 앱이 단계로 무엇을 하는지만 적는다 (설계 문서 docs/superpowers/specs/2026-11-18-solution-box-design.md 의 말을 따른다)
STAGE_DESCRIPTIONS = {
    "intake": "파트너에게서 받은 아이템을 처음 적은 상태예요.",
    "tapping": "기존 고객에게 이 솔루션에 관심이 있는지 미리 알아보는 단계예요.",
    "survey": "고객들이 실제로 필요로 하는지 조사하는 단계예요.",
    "boxed": "검토를 마쳐 제안에 바로 쓸 수 있는 상태예요.",
    "hold": "지금은 진행하지 않는 상태예요. 제안 후보에는 자동으로 들어가지 않고, 제안 건에서 직접 더할 때만 후보가 돼요.",
}
STAGE_DEFAULT = "intake"
STAGE_BOXED = "boxed"
STAGE_HOLD = "hold"
STAGES_NOT_TO_OFFER = (STAGE_DEFAULT, STAGE_HOLD)  # 화면이 먼저 "제안 만들기"를 권하지 않는 단계: 막 적은 것과 멈춘 것 (2027-01-01 다섯 번째 채점). 제안에서 직접 고르는 것은 막지 않는다
STAGE_FLOW = ("intake", "tapping", "survey", "boxed")  # 순서대로 나아가는 단계 (보류는 따로)
STAGE_SHORT = {"intake": "접수", "tapping": "반응 확인", "survey": "수요조사", "boxed": "준비됨"}  # 휴대폰의 단계 길에만 쓰는 짧은 이름

ACTIVITY_KINDS = {  # 활동 종류
    "meeting": "회의",
    "partner": "파트너 미팅",
    "tapping": "고객 반응 확인",
    "survey": "수요조사",
    "other": "기타",
}
# 받은 메모로 만든 기록의 상태 (2026-12-31, app/minutes.py). 빈 값은 해당 없음 (사람이 쓴 기록, 짧은 메모, 옛 기록)
# pending: AI가 정리해 저장했고 기록한 사람이 아직 읽지 않았다 / done: 읽고 "확인함"을 눌렀다 / kept: AI 없이 원문만 보관했다 (팀에는 제목·고객·날짜만)
ACTIVITY_REVIEWS = {"pending": "확인 전", "done": "확인함", "kept": "원문만"}
REVIEW_PENDING, REVIEW_DONE, REVIEW_KEPT = "pending", "done", "kept"
REVIEW_NOT_FOR_AI = (REVIEW_PENDING, REVIEW_KEPT)  # AI가 읽는 곳(지식 사본·분석·보고 문구·대화·리서치)에 넣지 않는 상태
ACTIVITY_KIND_DEFAULT = "meeting"
ACTIVITY_KIND_OTHER = "other"

FILE_KINDS = {"intro": "소개", "spec": "스펙", "related": "관련"}  # 자료 종류
FILE_KIND_DEFAULT = "related"

PROPOSAL_STATUSES = {  # 제안 진행 단계
    "new": "대상 지정",
    "directions": "방향 검토",
    "refining": "다듬기",
    "outlined": "구성안",
    "deck": "제안서 완료",
}
PROPOSAL_STATUS_DEFAULT = "new"
PROPOSAL_TARGETS = {"customer": "특정 고객", "group": "여러 고객"}  # 제안 건의 대상 종류 (베타 W). 만든 뒤 바꾸지 않는다
PROPOSAL_TARGET_DEFAULT = "customer"
PROPOSAL_TARGET_GROUP = "group"
PROPOSAL_GROUP_NAME_MAX = 60
PROPOSAL_GROUP_BADGE = "여러 고객"  # 목록·검색 결과의 작은 배지 글
PROPOSAL_STATUS_DECK = "deck"
PROPOSAL_STEPS = {  # 제안 화면의 단계 표시줄 (진행 단계에서 매긴다)
    "target": "대상", "directions": "방향", "chat": "다듬기", "outline": "구성안", "deck": "PPT",  # 메뉴가 "제안서"라 마지막 단계는 "PPT" (2026-11-27)
}
PROPOSAL_STATUS_STEP = {"new": "directions", "directions": "directions", "refining": "chat", "outlined": "outline", "deck": "deck"}
JOB_KIND_STEP = {"proposal_directions": "directions", "proposal_chat": "chat", "proposal_outline": "outline", "proposal_slide": "outline"}

INTAKE_STATUSES = {  # 올리기 상태
    "uploaded": "올림",
    "analyzing": "정리 중",
    "ready": "확인 대기",
    "applying": "저장 중",
    "applied": "저장 완료",
    "failed": "실패",
    "discarded": "버림",
}
INTAKE_STATUS_DEFAULT = "uploaded"
# 보여 주는 모양만 다른 올림 상태: 읽을 수 있는 파일이 없고 음성이 받아쓰기를 기다리는 묶음 (실패가 아니다). 상태 코드는 늘리지 않는다 (`intake.is_archived`).
INTAKE_ARCHIVED_LABEL = "보관됨"
INTAKE_ARCHIVED_TONE = "slate"

INTAKE_FILE_KINDS = {"document": "문서", "image": "사진", "audio": "음성", "other": "기타"}  # 올린 파일 종류
INTAKE_FILE_KIND_DEFAULT = "other"

READ_STATUSES = {  # 읽기 상태
    "ok": "읽음",
    "failed": "읽지 못함",
    "unsupported": "보관만 함",
    "drm": "DRM 문서라 못 읽음",  # 회사 문서 보안으로 잠긴 파일 (app/extract.py DRM_HEADERS, 2026-12-14)
    "needs_transcript": "받아쓰기 필요",
    "pending_transcript": "받아쓰기 대기",
}

INTAKE_ITEM_KINDS = {  # 정리안 항목 종류
    "new_solution": "새 솔루션",
    "add_to_solution": "솔루션에 자료 추가",
    "add_contact": "연락처 추가",
    "activity": "활동 기록",
    "new_customer": "새 고객",
    "new_partner": "새 파트너",
    "unplaced": "정리하지 못한 파일",
}
INTAKE_ITEM_UNPLACED = "unplaced"
INTAKE_SAVEABLE_KINDS = tuple(k for k in INTAKE_ITEM_KINDS if k != INTAKE_ITEM_UNPLACED)

SLIDE_KINDS = {  # 장 종류
    "cover": "표지",
    "bullets": "글머리",
    "two_column": "2단 비교",
    "table": "표",
    "steps": "단계",
    "kpi": "핵심 수치",
    "chart": "그래프",
    "diagram": "도식",
    "closing": "마무리",
}
# 시각 자료 장 (베타 AG): 글머리가 아니라 도식·표·그래프로 그리는 장. 품질 검사가 본문 장의 절반 이상이 이 종류인지 본다
VISUAL_SLIDE_KINDS = ("two_column", "table", "steps", "kpi", "chart", "diagram")
CHART_TYPES = {"column": "세로 막대", "bar": "가로 막대", "line": "꺾은선", "doughnut": "도넛"}  # 그래프 장의 그래프 종류
CHART_TYPE_DEFAULT = "column"
DIAGRAM_TYPES = {  # 도식 장의 도식 종류
    "layers": "구성도(층)",
    "hub": "중심과 주변",
    "before_after": "도입 전후",
    "timeline": "일정",
    "matrix": "2×2 위치",
    "cycle": "순환",
}
DIAGRAM_TYPE_DEFAULT = "layers"
DIAGRAM_TYPE_DESCRIPTIONS = {
    "layers": "위에서 아래로 쌓은 층. 층마다 이름과 그 층에 든 것들 (예: 현장 센서, 게이트웨이, 플랫폼, 사용자)",
    "hub": "가운데 하나와 그 둘레의 3~6개 (예: 가운데 솔루션과 둘레의 기능·효과)",
    "before_after": "도입 전과 도입 후를 나란히 놓고 화살표로 잇는다",
    "timeline": "가로 일정표. 단계마다 이름과 기간",
    "matrix": "가로축·세로축으로 나눈 네 칸에 항목을 놓는다",
    "cycle": "3~6단계가 돌아가며 이어지는 고리",
}
DIAGRAM_MAX_NODES = {"layers": 5, "hub": 6, "timeline": 6, "matrix": 8, "cycle": 6}  # 도식 한 장에 담는 항목 수 (넘으면 구성안 정리는 앞의 것만 담고 확인할 점에 알리고, PPT 는 쪽을 나눈다)
MAX_KPIS = 4            # 핵심 수치 한 장의 수치 개수
MAX_CHART_SERIES = 4    # 그래프의 계열 수
MAX_CHART_POINTS = 24   # 그래프의 항목 수 (한 장에 다 못 그리면 PPT 가 쪽을 나눈다)
MATRIX_QUADRANTS = {"왼쪽 위": 0, "오른쪽 위": 1, "왼쪽 아래": 2, "오른쪽 아래": 3}  # 2×2 도식에서 항목의 `묶음` 칸에 쓰는 자리 이름

RESEARCH_AREAS = {"market": "시장", "tech": "기술", "policy": "정책"}  # 리서치 분야
SUGGESTION_KINDS = {"new": "새로 찾을 솔루션", "push": "기존 솔루션 밀기"}  # 리서치 제안 종류
REPORT_KINDS = {"area": "분야 동향", "suggest": "발굴 방향 제안", "question": "질문 리서치"}  # 리서치 보고서 종류 (question: 명령줄로 의뢰한 질문별 웹 조사)
RUN_TRIGGERS = {"schedule": "예약", "manual": "수동", "question": "질문 의뢰"}  # 리서치 실행을 시작한 방식 (question: 질문 리서치 의뢰 한 건, 주간 조사와 따로 돈다)
RUN_STATUSES = {"running": "진행", "done": "완료", "partial": "일부 실패", "failed": "실패"}  # 실행 상태

USER_ROLES = {"admin": "관리자", "user": "일반 사용자"}  # 사용자 역할
USER_ROLE_DEFAULT = "user"
USER_ROLE_ADMIN = "admin"

JOB_STATUSES = {"pending": "대기", "running": "진행", "done": "완료", "failed": "실패"}  # AI 작업 상태
JOB_SAY = {"pending": "차례 기다림", "running": "만드는 중", "done": "끝남"}  # 위쪽 줄 "AI 작업" 펼침의 상태 글 (모양 규칙 7-1, 2027-01-01)
AI_STATUS_SAY = {"ok": "AI 켜짐", "busy": "AI가 일하는 중", "off": "AI가 꺼져 있어요", "down": "AI를 쓸 수 없어요", "warn": "마지막 AI 작업 실패"}  # 메뉴 맨 아래의 AI 상태 한 줄
JOB_PENDING, JOB_RUNNING, JOB_DONE, JOB_FAILED = "pending", "running", "done", "failed"
JOB_ACTIVE = (JOB_PENDING, JOB_RUNNING)  # 아직 끝나지 않은 상태

JOB_KINDS = {
    "activity_structure": "활동 기록 AI 정리",
    "memo_minutes": "받은 메모 회의록 정리",
    "solution_draft": "솔루션 소개 초안",
    "proposal_directions": "제안 방향 만들기",
    "proposal_chat": "제안 채팅 답변",
    "cowork_chat": "AI 대화 답변",
    "cowork_web": "AI 대화 웹 보강 조사",
    "alignment_check": "사업 방향 정렬 점검",
    "proposal_outline": "제안서 구성안 만들기",
    "proposal_slide": "구성안 한 장 AI 다시 쓰기",
    "research_area": "리서치 분야 조사",
    "research_suggest": "리서치 발굴 방향 제안",
    "research_question": "질문 리서치 (의뢰)",
    "research_keywords": "리서치 주제·키워드 추천",
    "intake_analyze": "올린 파일 정리",
    "ai_ping": "AI 연결 확인",
    "duplicate_names": "중복 후보 AI 확인",
    "report_summary": "업무 보고 실적 요약 글",
    "report_plan": "업무 보고 계획 초안",
    "report_chat": "업무 보고 계획 대화 답변",
    "report_notes": "업무 보고 구역별 보고 문구",
    "opportunity_review": "영업기회 AI 분석 (제안·브리핑)",
    "contract_extract": "계약서 읽기 (계약 기록 자동 입력)",
    "pipeline_insight": "영업기회 분석 AI 해석",
    "bm_ideas": "신규 사업 안 만들기",
    "dept_opp_upsell": "본부 영업기회에 함께 제안할 것 찾기",
    "dept_opp_for_solution": "솔루션을 붙일 본부 영업기회 찾기",
    "dept_opp_briefing": "본부 영업기회 브리핑",
    "dept_opp_themes": "본부 영업기회에 함께 제안할 테마 찾기",
}

# 대상 이름 뒤에 붙이는 짧은 말: "다라시 가로등 교체 제안 방향 만들기" (위쪽 줄 "AI 작업", app/job_tray.py). 여기에 없는 종류는 JOB_KINDS 의 이름만 보인다
JOB_ACTS = {
    "solution_draft": "소개 초안 쓰기",
    "proposal_directions": "방향 만들기",
    "proposal_chat": "채팅 답변",
    "cowork_chat": "AI 대화 답변",
    "cowork_web": "웹 조사",
    "alignment_check": "정렬 점검",
    "proposal_outline": "구성안 만들기",
    "proposal_slide": "구성안 한 장 다시 쓰기",
    "research_area": "조사",
    "research_question": "조사",
    "intake_analyze": "파일 정리",
    "report_summary": "실적 요약 쓰기",
    "report_plan": "계획 초안 쓰기",
    "report_chat": "계획 대화 답변",
    "report_notes": "보고 문구 쓰기",
    "opportunity_review": "AI 분석",
    "bm_ideas": "안 만들기",
    "dept_opp_upsell": "함께 제안할 것 찾기",
    "dept_opp_for_solution": "붙일 본부 영업기회 찾기",
}

# 예상 시간을 적어 두지 않고 끝난 같은 작업의 실제 시간을 보이는 종류 (`app/job_progress.py`)
JOB_TIMED = ("proposal_directions", "proposal_outline", "proposal_slide")

# 구성안 만들기의 단계 (처리기가 실제로 시작할 때 `AIJob.progress` 에 적는다). 순서가 곧 진행 순서
OUTLINE_STEPS = {
    "skills": {"name": "지침", "doing": "작성 지침 고르는 중", "again": "작성 지침 다시 고르는 중", "slide": "작성 지침 고르는 중", "slide_of": "작성 지침 고르는 중"},
    "draft": {"name": "초안", "doing": "초안 쓰는 중", "again": "초안 다시 쓰는 중", "slide": "초안 {n}장째 쓰는 중", "slide_of": "초안 {total}장 중 {n}장째 쓰는 중"},
    "review": {"name": "검토", "doing": "초안 검토하는 중", "again": "초안 다시 검토하는 중", "slide": "검토본 {n}장째 쓰는 중", "slide_of": "검토본 {total}장 중 {n}장째 쓰는 중"},
}

# AI 작업 종류별 예상 시간 (대기 안내에 쓴다). `JOB_TIMED` 는 여기 없다
JOB_EXPECTED = {
    "activity_structure": "보통 20초 안에",
    "memo_minutes": "보통 1분 안에 (긴 전사록은 더 걸려요)",
    "solution_draft": "보통 30초 안에",
    "proposal_chat": "보통 1분 안에",
    "cowork_chat": "보통 1분 안에",
    "cowork_web": "보통 2~5분 (형식 오류로 한 번 더 돌면 길게 20분)",
    "alignment_check": "보통 1분 안에",
    "research_area": "분야마다 1~2분",
    "research_suggest": "보통 1분 안에",
    "research_question": "질문마다 1~3분",
    "research_keywords": "보통 1~2분 안에",
    "intake_analyze": "보통 1분 안에",
    "ai_ping": "보통 10초 안에",
    "duplicate_names": "보통 30초 안에",
    "report_summary": "보통 30초 안에",
    "report_plan": "보통 1분 안에",
    "report_chat": "보통 1분 안에",
    "report_notes": "보통 30초 안에",
    "opportunity_review": "보통 30초~1분",
    "contract_extract": "보통 1분 안팎",
    "pipeline_insight": "보통 30초 안에",
    "bm_ideas": "보통 1분 안에",
    "dept_opp_upsell": "보통 1분 안에",
    "dept_opp_for_solution": "보통 1분 안에",
    "dept_opp_briefing": "보통 1분 안에",
    "dept_opp_themes": "보통 1~2분 안에",
}

ERROR_KINDS = {
    "not_installed": "Claude CLI가 설치되어 있지 않아요. 서버에 설치되어 있는지 확인해 주세요.",
    "auth": "Claude 로그인이 필요해요. 서버에서 Claude에 다시 로그인해 주세요.",
    "limit": "Claude 사용 한도에 도달했어요. 잠시 뒤에 다시 시도해 주세요.",
    "network": "네트워크 연결에 문제가 있어요. 연결을 확인한 뒤 다시 시도해 주세요.",
    "timeout": "제한 시간 안에 작업이 끝나지 않았어요. 잠시 뒤에 다시 시도해 주세요.",
    "bad_output": "AI가 예상하지 못한 형식으로 답했어요. 다시 시도해 주세요.",
    "restart": "서버가 다시 시작되어 작업이 중단되었어요. 다시 시도해 주세요.",
    "unknown": "알 수 없는 오류가 발생했어요. 잠시 뒤에 다시 시도해 주세요.",
}
RESTART_ERROR_TEXT = "서버가 재시작되어 중단되었어요."  # 옛 중단 작업은 오류 종류 unknown 에 이 글이 적혀 있다 (행은 고쳐 쓰지 않고 화면에서 같은 안내로 읽는다)
# 저장된 글과 맞춰 보는 글: 2026-12-02 말투 통일 전에 적힌 "…중단되었습니다." 도 같은 글로 본다 (DB 의 옛 행은 고쳐 쓰지 않는다)
RESTART_ERROR_TEXTS = (RESTART_ERROR_TEXT, "서버가 재시작되어 중단되었습니다.")

# AI 작업 처리기가 꺼진 서버: 대기 중인 작업은 시작되지 않는다. 화면은 계속 다시 불러오지 않고 이 안내를 보인다.
AI_OFF_STATUS = "AI 꺼짐"
AI_OFF_NOTICE = "AI가 꺼져 있어 작업이 시작되지 않아요. 관리자에게 문의해 주세요."
# AI를 쓰는 동작 곁에 보이는 한 줄 (상단 줄의 AI 상태와 같은 값에서 정한다: main.ai_gate). 상태 코드 → (이유, 올리기에서 일어나는 일)
AI_BLOCK_REASONS = {
    "off": "AI가 꺼져 있어요 (관리자가 켤 수 있어요)",
    "down": "지난번 AI 작업이 Claude 를 쓰지 못해 실패했어요 (설치되지 않았거나 로그인이 필요해요)",
}
# 관리자에게는 "관리자가 켤 수 있어요" 대신 켜는 곳을 (6차 F17). 기능 화면에는 짧은 말 + "켜는 법" 링크만, 설정 키 안내는 관리 › 시스템에만 (6차 비평 F19)
AI_BLOCK_REASON_ADMIN_OFF_SHORT = "AI가 꺼져 있어요"
AI_BLOCK_REASON_ADMIN_OFF = "AI가 꺼져 있어요. 설정 파일(config.toml)의 ai_worker_enabled 를 true 로 바꾸고 서버를 다시 시작해 주세요"
# 사용 불가("down")에서는 버튼을 막지 않는다: 다시 시도하면 연결을 다시 확인하고, 성공하면 이 안내가 사라진다.
AI_DOWN_RETRY = "버튼은 그대로 누를 수 있어요. 다시 시도하면 연결을 다시 확인하고, 성공하면 이 안내가 사라져요."
AI_BLOCK_UPLOAD = {
    "off": "파일은 올려 두면 그대로 보관돼요. 정리는 시작되지 않아요. AI가 켜진 뒤 올린 파일에서 '정리 시작'을 눌러 주세요.",
    "down": "파일은 올리면 보관되고 정리를 바로 시도해요. 지난번 AI 작업이 실패했기 때문에 또 실패할 수 있어요. 실패하면 올린 파일에서 '다시 정리'를 눌러 주세요.",
}

# 확인 항목의 종류: 근거 문제 / 확인할 점 (저장된 값이 아니라 문구에서 가려낸다. app/checks.py)
CHECK_KINDS = {"evidence": "근거 문제", "decide": "확인할 점"}
CHECK_KIND_DESCRIPTIONS = {
    "evidence": "출처 본문을 열어 확인하지 못했거나 출처가 없는 항목이에요. 링크를 열어 직접 확인해 주세요.",
    "decide": "수치·범위처럼 사람이 정하거나 맞는지 확인해야 하는 항목이에요.",
}

OPPORTUNITY_STAGES = {  # 영업기회 단계 (순서 강제 없음: 어디서 어디로든 바꿀 수 있다)
    "discovery": "발굴",
    "proposing": "제안 중",
    "negotiating": "협상",
    "won": "수주",
    "lost": "실패",
    "hold": "보류",
}
OPPORTUNITY_STAGE_DESCRIPTIONS = {
    "discovery": "고객 니즈를 확인하며 영업기회를 찾는 단계예요.",
    "proposing": "고객에게 제안을 내고 답을 기다리는 단계예요.",
    "negotiating": "금액·범위 같은 조건을 고객과 조율하는 단계예요.",
    "won": "수주한 상태예요. 이어서 프로젝트를 만들거나 기존 프로젝트에 이을 수 있어요.",
    "lost": "수주하지 못하고 끝난 상태예요.",
    "hold": "지금은 진행하지 않고 멈춘 상태예요.",
}
OPPORTUNITY_STAGE_DEFAULT = "discovery"
OPPORTUNITY_STAGE_WON = "won"
OPPORTUNITY_FLOW = ("discovery", "proposing", "negotiating", "won")  # 단계 막대에 차례로 보이는 단계
OPPORTUNITY_SIDE_STAGES = ("lost", "hold")  # 막대 옆에 따로 보이는 단계
OPPORTUNITY_OPEN_STAGES = ("discovery", "proposing", "negotiating")  # 진행 중
OPPORTUNITY_FILTER_OPEN = "open"  # 목록 거르기: 진행 중인 단계 모두
OPPORTUNITY_STAGE_LOST = "lost"
OPPORTUNITY_CLOSED_STAGES = ("won", "lost")  # 사유를 받고 바꾸는 단계 (영업 A 단계, 둘 다 사유 필수. 보류는 사유 없음)
# 수주·실패 사유 (사용자 결정 2026-11-26: 시안 목록 확정). 저장은 코드라 운영 뒤 코드를 바꾸지 않는다. 이름만 여기서 고친다.
OPPORTUNITY_LOST_REASONS = {
    "price": "가격", "competitor": "경쟁사 선택", "no_budget": "예산 없음·취소", "delayed": "시기 연기",
    "mismatch": "요구 불일치", "no_contact": "연락 끊김", "other": "기타",
}
OPPORTUNITY_WON_REASONS = {
    "price": "가격 경쟁력", "tech": "기술·품질", "trust": "관계·신뢰", "reference": "레퍼런스",
    "business_type": "사업방식(임대·투자) 조건", "other": "기타",
}
_CLOSE_REASONS = {"won": OPPORTUNITY_WON_REASONS, "lost": OPPORTUNITY_LOST_REASONS}


def close_reasons(stage: str) -> dict[str, str]:
    """그 단계로 바꿀 때 고르는 사유 목록 (수주·실패만, 나머지는 빈 목록)."""
    return _CLOSE_REASONS.get(stage, {})


# 영업기회 진행 칸 중 바뀌면 이력(opportunity_field_changes)에 남는 칸 (메모·이름 같은 자유 글은 넣지 않는다)
OPPORTUNITY_TRACKED_FIELDS = ("amount", "expected_close", "owner_user_id", "next_step", "next_step_due", "close_reason",
                              "won_approved_on", "won_amount", "joint_win", "joint_with")  # 뒤 넷: '27 목표 수주 확정 칸 (2026-12-15, 함께한 곳은 2027-01-01)

# 수주한 솔루션 (2027-01-01, app/won_solutions.py). 이력은 제 표(`opportunity_won_solution_changes`)에 남긴다: 위 목록에 넣으면 이름표를 모르는 옛 판의 상세가 열리지 않는다.
# 미리 골라 둔 것을 손대지 않고 저장한 것은 사람이 확인한 것으로 말하지 않는다
WON_SOLUTIONS_KEPT, WON_SOLUTIONS_PICKED = "kept", "picked"
WON_SOLUTIONS_UNSURE = "미리 골라 둔 그대로이고 사람이 확인하지 않음"  # 지식 사본의 말
WON_SOLUTION_STATES = {WON_SOLUTIONS_KEPT: "미리 골라 둔 그대로", WON_SOLUTIONS_PICKED: "직접 확인"}

# ---- 연간 목표 ('27 목표, 2026-12-15 사용자 결정). 세는 법은 app/goals.py 한 곳, 화면은 사업기획 › 목표 진척 (/goals) ----
GOAL_TEAM_NAME = "사업개발팀"  # 실적을 가져가는 팀 이름 (수주 전부가 이 팀의 재계실적, 배분 칸 없음)
GOAL_METRICS = {  # 지표 코드 -> 이름 (보이는 순서 그대로)
    "discovery": "솔루션 발굴",
    "proposal": "제안사업 기획",
    "won": "수주",
    "joint": "공동 수주",
}
GOAL_METRIC_RULES = {  # 지표마다 무엇을 세는지 한 문장 (화면·도움말이 같은 글을 쓴다)
    "discovery": "솔루션이 '제안 준비됨' 단계에 들어간 날로 세요. 같은 솔루션은 한 해에 한 번만 세요.",
    "proposal": "제안 건의 사업성 검토 완료일로 세요.",
    "won": "영업기회의 결재일로 세고, 수주 금액을 더해요. 공동 수주도 금액 전부를 세요.",
    "joint": "수주로 센 영업기회 중 공동 수주로 표시한 건을 세요.",
}
GOAL_MONEY_METRICS = ("won",)  # 금액(원)으로 세는 지표. 나머지는 건수
# 해마다의 목표: 지표 -> (목표 값, 기한 "MM-DD" 또는 None = 그해 끝). 고치는 화면은 아직 없다 (값을 바꾸려면 여기를 고친다)
GOAL_TARGETS: dict[int, dict[str, tuple[int, str | None]]] = {
    2027: {"discovery": (20, None), "proposal": (8, "06-30"), "won": (4_000_000_000, None), "joint": (4, None)},
}
# 목표 값을 다시 정하는 중인 지표 (해 -> 지표 코드들). 여기 있는 지표는 화면이 목표 값 대신 '재설정 중' 을 보이고 % 와 막대를 뺀다. 실적은 그대로 센다.
# `GOAL_TARGETS` 의 값은 지우지 않는다: 새 값이 정해지면 그 값을 고치고 여기서 지표를 뺀다
GOAL_PENDING: dict[int, tuple[str, ...]] = {2027: ("won",)}
GOAL_PENDING_TEXT = "재설정 중"
OPPORTUNITY_QUIET_DAYS = 30  # 진행 중 영업기회가 이 날수 넘게 활동 기록이 없으면 "챙겨야 할 건"
CUSTOMER_QUIET_DAYS = 90  # 고객 목록 "오래 연락 없음" 기준
# 멈춘 건 사유 (보이는 순서 그대로). 화면 글은 opportunities.stale_text 가 숫자를 넣어 만든다
OPPORTUNITY_SENT_LABEL, OPPORTUNITY_NOT_SENT_LABEL = "제안한 솔루션", "검토만 한 솔루션"  # 지식 사본: 고른 방향이 있는 제안이 있을 때 검토 솔루션을 둘로 (app/sent_solutions.py)
OPPORTUNITY_STALE_REASONS = {"overdue": "다음 할 일 날짜 지남", "close_past": "결정될 날 지남", "no_next": "다음 할 일 없음", "quiet": "연락 없음"}
# 목록의 걸러 보기 칩 (`?stale=`, 모양 규칙 7-2): 주소 값 → (칩 글, 이 까닭이 하나라도 있으면 드는 건). 두 칩에 다 맞으면 앞의 것에만 센다. 오래 연락이 없는 건은 줄의 글로만 말한다
OPPORTUNITY_CARE_CHIPS = {"late": ("날짜 지남", ("overdue", "close_past")), "none": ("할 일 없음", ("no_next",))}
OPPORTUNITY_STALE_TONES = {"overdue": "bad", "close_past": "bad", "no_next": "warn", "quiet": "warn"}
# 단계별 확인 항목 (영업 B, 사용자 확정 2026-11-26). 코드는 운영 뒤 바꾸지 않는다 (이름만 고친다). 순서 그대로 보인다
OPPORTUNITY_CHECKLIST: dict[str, tuple[tuple[str, str], ...]] = {
    "discovery": (("discovery.need", "고객 니즈·문제 확인"), ("discovery.decision", "의사결정 구조(실무 담당·결재자) 파악"),
                  ("discovery.budget", "예산 범위 또는 투자 여력 파악"), ("discovery.timing", "도입 희망 시기 파악")),
    "proposing": (("proposing.site", "현장 조사·기술 검토 완료"), ("proposing.sent", "제안서 전달"),
                  ("proposing.competitor", "경쟁사·대안 파악"), ("proposing.feedback", "고객 검토 의견 받음")),
    "negotiating": (("negotiating.approver", "결재권자 승인 경로 확인"), ("negotiating.terms", "가격·조건 합의"),
                    ("negotiating.contract", "계약 형태(구축·임대·투자) 확정"), ("negotiating.schedule", "계약·착수 일정 합의")),
}
OPPORTUNITY_CHECK_ITEMS: dict[str, str] = {code: name for items in OPPORTUNITY_CHECKLIST.values() for code, name in items}


def check_label(code: str) -> str:
    """확인 항목 이름 (목록에서 빠진 옛 코드는 코드 그대로)."""
    return OPPORTUNITY_CHECK_ITEMS.get(code, code)


CONTACT_SUGGESTION_FIELDS = {"title": "직함", "phone": "휴대폰", "email": "이메일", "person": "같은 이름의 새 명함"}  # 담당자 변경 제안 칸 (④)
CONTACT_ROLES = {"decision": "의사결정자", "user": "실무자", "influencer": "영향자", "other": "기타"}  # 담당자 역할 (영업 D, 담당자마다 하나)

# 고객니즈 상태 (2026-11-27 사용자 확정, 이 순서). "영업기회로 만듦" 은 저장하지 않고 영업기회에 묶인 니즈의 보이는 상태다 (app/needs.py)
NEED_STATUSES = {"new": "새 니즈", "reviewing": "검토 중", "opportunity": "영업기회로 만듦", "hold": "보류", "resolved": "해결됨"}
NEED_STATUS_DEFAULT = "new"
NEED_SOURCE_DIRECT = "직접 입력"  # 활동 기록 없이 추가한(또는 나온 활동 기록이 지워진) 니즈의 "나온 곳"
NEED_SOURCE_HIDDEN = "다른 팀 활동 기록"  # 나온 활동 기록이 있지만 보는 사람이 볼 수 없는(팀 보기 범위 밖) 니즈의 "나온 곳"

OPPORTUNITY_WHO = (("team", "우리 팀"), ("mine", "내 건"))  # 영업기회 목록·홈의 담당 걸러 보기 (?who=)

# 사업방식 (사용자 결정 2026-11-23, 베타 Y): 정확히 세 값이고 이 순서다. 하위 유형은 두지 않는다. 솔루션=가능한 방식, BM=대표 방식(하나), 영업기회·제안 건=검토하는 방식.
# 화면 이름·한 줄 뜻·AI에 주는 설명은 모두 이 목록 하나에서 읽는다 (다른 곳에 다시 적지 않는다).
BUSINESS_TYPES = {"build": "구축형", "lease": "임대형", "invest": "투자형"}
# 한 줄 뜻: **초안이다 (사용자가 아직 확인하지 않았다).** 고치려면 여기 이 글만 고친다. 폼·도움말·배지 툴팁·AI 프롬프트가 모두 이것을 쓴다.
BUSINESS_TYPE_DESCRIPTIONS = {
    "build": "고객이 설비·시스템을 구매해 소유하는 방식",
    "lease": "고객이 소유하지 않고 이용료(렌탈·구독)를 내고 쓰는 방식",
    "invest": "당사(또는 투자자)가 투자·소유하고 절감액·전력 판매 등 수익으로 회수하는 방식 (IPP 등)",
}
# 사업기획 (2026-11-27): BM 의 구분·운영 상태·개발 단계
BM_KINDS = {"existing": "사업 모델", "new": "신규 사업"}  # 2026-12-02 업무 절차 재편: 운영 사업 → 사업 모델
BM_KIND_EXISTING, BM_KIND_NEW = "existing", "new"
BM_OP_STATUSES = {"running": "운영 중", "expanding": "확대", "shrinking": "축소", "stopped": "중단"}
BM_DEV_STAGES = {"idea": "아이디어", "review": "검토", "pilot": "파일럿", "launch": "사업화", "dropped": "중단"}
BM_DEV_STAGE_DEFAULT = "idea"
BM_DEV_STAGE_DESCRIPTIONS = {
    "idea": "AI 안이나 직접 쓴 생각을 모으는 단계예요.",
    "review": "솔루션 조합·사업방식·대상 고객을 따져 보는 단계예요.",
    "pilot": "고객 한두 곳과 시범으로 해 보는 단계예요.",
    "launch": "사업으로 굳힌 상태예요. 사업 모델로 옮겨 영업에 쓸 수 있어요.",
    "dropped": "더 진행하지 않기로 한 상태예요.",
}
BM_DEV_FLOW = ("idea", "review", "pilot", "launch")
BM_TRACKED_FIELDS = ("kind", "dev_stage", "op_status")  # 바뀌면 bm_changes 에 남는 칸 (2026-12-02): 사업화·사업 모델로 옮긴 때를 되짚는다
BM_FIELD_LABELS = {"kind": "구분", "dev_stage": "개발 단계", "op_status": "운영 상태"}
BM_FIELD_CODES = {"kind": BM_KINDS, "dev_stage": BM_DEV_STAGES, "op_status": BM_OP_STATUSES}  # 이력 값 -> 화면 이름
# 칸 이력 (2026-12-02): 대상 유형 -> 바뀌면 한 줄씩 남는 칸. 표는 bm_changes·solution_changes·customer_need_changes (app/history.py 가 읽는다).
# 사업 방향·과제(workspace_changes)·영업기회(opportunity_*_changes)는 따로 있던 이력이라 여기 넣지 않는다.
HISTORY_FIELDS = {"bm": BM_TRACKED_FIELDS, "solution": ("stage", "field_id"), "customer_need": ("status", "opportunity_id")}
HISTORY_LABELS = {"bm": BM_FIELD_LABELS, "solution": {"stage": "준비 단계", "field_id": "분야", "place": "구분"}, "customer_need": {"status": "상태", "opportunity_id": "영업기회"}}
HISTORY_CODES = {"bm": BM_FIELD_CODES, "solution": {"stage": STAGES}, "customer_need": {"status": NEED_STATUSES}}  # 이력 값(코드) -> 화면 이름
LINK_ACTIONS = {"added": "이음", "removed": "풂"}  # 연결 이력(link_changes)의 동작. 남기는 관계는 RELATIONS 중 저장이 연결 표(link)인 것 모두
LINK_HISTORY_RECENT = 15  # 상세 화면 "연결 이력" 에 보이는 줄 수
# 연결 이력에 남기는 단일 키 칸 연결 (2026-12-02): 기록끼리 이어지고 나중에 바뀔 수 있는 것. 부모-자식(자료·후속 조치·올린 파일 …),
# 작성자·유래·분야·담당 사용자는 넣지 않는다 (기록의 속성이고, 담당·방향은 칸 이력에도 남는다)
OWN_LINK_HISTORY = ("R64",)  # 제 이력 표가 있어 연결 이력에는 남기지 않는 연결 표 관계 (app/won_solutions.py)
LINK_HISTORY_FK = ("R1", "R2", "R10", "R12", "R13", "R25", "R26", "R27", "R29", "R30", "R31", "R32", "R35", "R38", "R39", "R40", "R41", "R50", "R51",
                   "R58")  # R58 본부 영업기회의 고객 (사람이 고르고 바꾼다)
# 글 이력 (2026-12-02): 고치면 옛 글·새 글이 text_changes 에 남는 자유 글 칸. 이름표는 유형 속성 이름(props). 코드 값 칸과
# 이미 칸 이력에 남는 칸(합의 내용·다음 할 일 …)은 넣지 않는다. 업무 보고는 확정 스냅숏이 따로 있어 넣지 않는다. 만들 때는 남기지 않는다 (첫 글).
TEXT_HISTORY_FIELDS = {
    "solution": ("name", "summary", "description", "usage_direction", "applicable_types", "tags"),
    "partner": ("name", "contact", "description", "memo", "aliases"),
    "customer": ("name", "industry", "contact", "memo", "aliases"),
    "contact": ("name", "title", "phone", "office_phone", "email", "note"),
    "project": ("name", "description", "period", "memo"),
    "opportunity": ("name", "memo", "close_note"),
    "bm": ("name", "summary", "target_customers", "revenue_model", "memo", "dept"),
    "activity": ("title", "raw_text", "summary_md"),
    "customer_need": ("customer_name", "content", "memo"),
    "proposal": ("title", "request_memo"),
    "strategy": ("title", "body", "instructions"),
    "initiative": ("title", "description", "instructions", "progress"),
    # 본부 영업기회는 사람이 쓰는 메모만. 원본 칸(이름·발주처·비고 …)은 SAP 엑셀이 매주 덮어써 사람 고침이 아니다:
    # 덮어쓰기 전 값은 dept_opportunity_imports.changes 에 따로 남는다 (2026-12-02 main 병합)
    "dept_opportunity": ("memo",),
}
TEXT_HISTORY_EXTRA_LABELS = {("customer_need", "customer_name"): "쓴 고객 이름"}  # 속성 이름표(props)에 없는 칸
TEXT_HISTORY_MAX = 20000  # 줄 하나에 남기는 글 길이 (넘으면 잘라 "…(줄임)")
TEXT_HISTORY_RECENT = 10  # 상세 화면 "글 이력" 에 보이는 줄 수
# 삭제 기록 (2026-12-02): 지우면 deletion_logs 에 흔적이 남는 대상 유형. 활동 기록 폼에서 줄로 바뀌는 후속 조치·보고 계획 항목,
# 묶음에 딸린 올린 파일·리서치 보고서, AI 작업은 넣지 않는다 (부모 기록의 일부).
DELETION_TRACKED = ("solution", "partner", "customer", "contact", "project", "opportunity", "bm", "activity", "customer_need", "proposal",
                    "report", "strategy", "initiative", "solution_file", "workspace_file", "solution_field", "intake", "research_run",
                    "research_topic", "user", "team", "contract")  # 본부 영업기회는 지우는 화면이 없어 넣지 않는다 (엑셀에서 빠지면 active=False)
DELETION_TEXT_MAX = 2000  # 칸 하나에 남기는 글 길이
DELETION_SECRET_WORDS = ("password", "hash", "token", "secret")  # 이 말이 든 칸은 남기지 않는다

BUSINESS_TYPE_INVEST = "invest"  # 투자형: 제안서 구성안에 투자·회수 구조 장을 넣게 하는 값
BUSINESS_TYPE_MEMO_MAX = 300  # 솔루션의 사업방식별 메모 길이 (예: "투자형은 100kW 이상만")
BUSINESS_TYPE_FILTER_PARAM = "business_type"  # 목록 `?business_type=build|lease|invest` (화이트리스트, 그 사업방식을 가진 것만)
BUSINESS_TYPE_LISTS = ("solution", "bm", "opportunity")  # 위 걸러 보기가 있는 목록

# 솔루션 분야 (베타 AD, 사용자 결정 2026-11-24): 값 목록은 코드가 아니라 데이터(표 `solution_fields`, 관리자가 고친다). 코드에는 처음 한 번 채울 값과 규칙만 둔다.
SOLUTION_FIELD_SEED = ("에너지 효율", "신재생·발전", "안전·방재", "통신·네트워크", "시설 관리", "환경")  # 표가 처음 만들어질 때 이 순서로 한 번만 채운다 (관리자가 지운 값을 다시 넣지 않는다)
SOLUTION_FIELD_NAME_MAX = 30  # 분야 이름 길이
SOLUTION_FIELD_NONE = "분야 미지정"  # 분야가 없는 솔루션의 묶음 이름
CHECK_OFF = "사용 안 함"  # 서버 점검에서 꺼 둔 선택 기능의 값 (관리 › 시스템은 중립 배지 "꺼짐"으로 보인다)
# 솔루션과 리서치 자료의 구분 (사용자 결정 2026-12-31): 같은 표(solutions)의 `candidate_since` 가 있으면 리서치 자료. 규칙은 app/candidates.py
CANDIDATE_PLACES = {"solution": "솔루션", "candidate": "리서치 자료"}
# 리서치 화면의 이름은 모두 여기서 바꾼다 (디자인팀 시안 2026-12-31)
RESEARCH_RUNS_LABEL = "조사 내용"
CANDIDATE_SHORT = "자료"  # 배지·건수에 쓰는 짧은 이름
CANDIDATE_SHELF = "보관"
CANDIDATE_AREAS = {"suggest": "발굴 제안", "market": "시장 동향", "tech": "기술 동향", "policy": "정책 동향"}  # 자료·조사 항목의 종류 (보이는 순서)
CANDIDATE_AREAS_SHORT = {"suggest": "발굴 제안", **RESEARCH_AREAS}
CANDIDATE_PLACE_LABEL = "구분"
CANDIDATE_ACTION = "자료로 담기"  # 조사 항목을 리서치 자료로 만드는 단추·AI 제안 이름 (화면 글은 여기서 바꾼다)
CANDIDATE_DONE = "자료로 담음"  # 이미 담은 항목의 표시
CANDIDATE_NOTE = "솔루션이 아니라 리서치에서 뽑은 자료"
CANDIDATE_TONE = "tone-violet"
# 리서치 자료를 쓰는 기록 (사용자 결정 2026-12-31, app/materials.py `material_uses`). 순서 = 쓰인 곳에 보이는 순서
MATERIAL_TARGETS = ("proposal", "strategy", "dept_opportunity", "opportunity", "bm", "bid_notice", "report")
MATERIAL_CHAT_AUTO = ("strategy", "bm")  # AI 대화가 붙이지 않은 자료도 관련 있으면 함께 읽는 대상. 그 밖의 대상은 사람이 붙인 자료만 읽는다
# 자료 화면의 "쓰기"에서 골라 붙이는 유형과 이름 (보이는 순서). MATERIAL_PICKS_ON 에 없는 유형은 탭이 보이지 않는다
MATERIAL_PICKS = {"proposal": "제안", "strategy": "사업 방향", "bm": "신규 사업", "dept_opportunity": "본부 영업기회"}
MATERIAL_PICKS_ON = {"proposal", "strategy", "bm", "dept_opportunity"}  # 자료를 붙일 수 있는 유형. "bm" 은 신규 사업만 보인다 (materials.targets)
MATERIAL_NEW: dict[str, str] = {"proposal": "/proposals/new?material_id={id}"}  # 유형마다 "이 자료로 새로 만들기" 주소 ({id} = 자료 번호). 그 만들기 화면이 자료를 받을 수 있는 것만 적는다
MATERIAL_HOW = {"ai": "AI가 근거로 인용", "user": "붙여 둠"}  # 쓰인 곳 한 줄의 쓰임 (`research_materials.Use.by`)
MATERIAL_STATES = {"ok": "본문 확인", "unopened": "본문 미확인", "none": "출처 없음"}  # 자료의 근거 상태 (원래 조사의 출처를 열어 봤는가)
MATERIAL_STATE_TONES = {"unopened": "tone-warn", "none": "tone-bad"}
GOAL_COUNTS_MOVED = True  # 목표 진척의 발굴: 박스 등록에 들어갔던 것을 리서치 자료로 옮겨도 이미 센 실적으로 둔다 (False 면 옮긴 것을 뺀다)
SOLUTION_FIELD_INACTIVE = "(사용 안 함)"  # 사용을 끈 분야의 표시
SOLUTION_GROUP_PARAM = "group"  # 솔루션 목록 `?group=field|stage|business_type|partner` (없음은 `none`, 값이 없으면 기억한 값)
SOLUTION_GROUP_COOKIE = "solution_group"  # 사용자가 고른 묶어 보기를 기억하는 쿠키 (DB 에 두지 않는다)
SOLUTION_GROUPS = {"field": "분야", "stage": "준비 단계", "business_type": "사업방식", "partner": "파트너"}  # 묶어 볼 기준 (이 순서로 보인다)
SOLUTION_GROUP_NONE_LABELS = {"field": SOLUTION_FIELD_NONE, "business_type": "사업방식 미지정", "partner": "파트너 없음"}
# 솔루션 목록의 보기 (사용자 결정 2026-12-31): 카드 보기(기본, 분야 카드마다 솔루션·파트너 이름을 펼친다) / 표
SOLUTION_VIEW_PARAM = "view"  # `?view=board|table` (값이 없으면 기억한 값, 그것도 없으면 첫 항목)
SOLUTION_VIEW_COOKIE = "solution_view"  # 사용자가 고른 보기를 기억하는 쿠키 (DB 에 두지 않는다)
SOLUTION_VIEWS = {"board": "카드 보기", "table": "표 보기"}  # 화면의 이름은 여기 한 곳. 처음 이름은 "한눈판"이라 코드 주석에는 그 말이 남아 있다
SOLUTION_BOARD_GROUP = "field"  # 한눈판에서 묶는 기준을 고르지 않았을 때


def clean_business_types(raw) -> list[str]:
    """사업방식 코드 목록을 다듬는다: 목록에 있는 값만, 중복 없이, 정의된 순서(구축형·임대형·투자형)로. 문자열(쉼표 구분)·목록·None 을 받는다."""
    if raw is None:
        return []
    items = raw.split(",") if isinstance(raw, str) else [x for x in raw if isinstance(x, str)]
    picked = {i.strip() for i in items}
    return [c for c in BUSINESS_TYPES if c in picked]


def business_types_text(codes) -> str:
    """사업방식 이름들을 쉼표로: `구축형, 투자형` (없으면 빈 글)."""
    return ", ".join(BUSINESS_TYPES[c] for c in clean_business_types(codes))


def business_type_guide() -> str:
    """프롬프트·도움말에 쓰는 사업방식 풀이 줄들: `- 구축형: 고객이 …`"""
    return "\n".join(f"- {name}: {BUSINESS_TYPE_DESCRIPTIONS[code]}" for code, name in BUSINESS_TYPES.items())


# 프로젝트 상태 (고르는 목록, 순서가 곧 선택 칸의 순서). 저장되는 값은 한글 글자 그대로라서 코드 = 이름이다 (옛 자유 글 "진행" 같은 값이 그대로 목록 값과 맞는다).
# 목록에 없는 옛 자유 글은 고치지 않고 남긴다: 화면에는 뒤에 PROJECT_STATUS_LEGACY_MARK 를 붙여 보이고 (`project_status_text`), 저장할 때는 지금 값 그대로만 다시 받는다.
PROJECT_STATUSES = {"준비": "준비", "진행": "진행", "완료": "완료", "중단": "중단", "유지보수": "유지보수"}
PROJECT_STATUS_LEGACY_MARK = " (이전 입력)"


def project_status_text(value: str | None) -> str:
    """프로젝트 상태를 화면에 보이는 글로: 비면 빈 글, 목록 값은 그대로, 목록에 없는 옛 글은 뒤에 " (이전 입력)"."""
    value = value or ""
    return value if not value or value in PROJECT_STATUSES else value + PROJECT_STATUS_LEGACY_MARK


ORIGINS = {"manual": "직접 입력", "intake": "올리기", "import": "파일 가져오기", "research": "리서치"}  # 기록의 유래 (비어 있으면 모름)
ORIGIN_MANUAL, ORIGIN_INTAKE, ORIGIN_RESEARCH = "manual", "intake", "research"
# 베타 AA: 명함 파일 가져오기(`/intake/cards`)로 만든 기록. 번호(`origin_id`)는 올리기 묶음 번호라서 올리기 묶음과 이어지지만, AI가 만들지 않았으므로
# "AI 생성" 표기 대상이 아니다 (`AI_GENERATED_ORIGINS` 에 넣지 않는다). 목록의 "올리기" 구분에는 함께 센다 (`_common.origin_bucket`).
ORIGIN_IMPORT = "import"
ORIGINS_SHOWN = (ORIGIN_INTAKE, ORIGIN_IMPORT, ORIGIN_RESEARCH)  # 목록 "유래" 칸에 이름을 보이는 유래
ORIGINS_OF_INTAKE = (ORIGIN_INTAKE, ORIGIN_IMPORT)  # 번호가 올린 파일 번호인 유래
ORIGIN_FILTER_PARAM = "origin"  # 목록 `?origin=intake|research|manual` (화이트리스트). 유래가 비어 있는(모름) 기록은 "직접 입력"에 센다: 올리기·리서치는 근거가 있을 때만 채우기 때문

# "AI 생성" 표기 (사용자 결정 2026-11-22): 유래가 올리기 묶음이나 리서치 보고서인 기록(= AI가 정리·제안해 만든 기록)에만 붙인다.
# 직접 입력·유래 모름은 붙이지 않는다. 유래 열이 있는 유형(솔루션·활동 기록·고객·파트너)에만 해당한다. 사람이 직접 만든 기록을 "AI 초안 받기"·"AI 정리"
# 로 채운 것은 따라가지 않으므로 표기되지 않는다 (알려진 한계). 화면·지식 사본·도움말은 이 이름과 함수 하나만 쓴다.
AI_UNCHECKED = "AI가 썼어요 · 아직 확인 안 함"  # 사람이 아직 확인하지 않은 AI 글의 맨 위 줄 (app.css `.ai-draft`: 왼쪽 점선). 문구는 여기 한 곳
AI_UNCHECKED_NUMBERS = "AI가 썼어요 · 숫자와 맞는지 보고 쓰세요"  # 영업기회 분석: 견줄 숫자가 바로 위에 있다
AI_UNCHECKED_OPP = "AI가 썼어요 · 활동 기록과 맞는지 보고 쓰세요"  # 영업기회 상세: 확인할 거리가 바로 옆에 있어 무엇을 하면 되는지를 말한다
AI_SUGGEST_ASK = "반영할지 골라 주세요"  # 영업기회 상세의 접힌 "AI 제안 n건"
AI_GENERATED_LABEL = "AI 생성"
AI_GENERATED_TONE = "violet"
AI_GENERATED_HELP = "올리기로 AI가 정리했거나 리서치 보고서에서 AI가 제안해 만든 기록이에요. 사람이 확인하기 전의 내용일 수 있어요"
AI_GENERATED_ORIGINS = (ORIGIN_INTAKE, ORIGIN_RESEARCH)


def is_ai_generated(obj) -> bool:
    """기록의 유래(`origin_type`)가 올리기 또는 리서치이면 True. 유래 열이 없는 객체·직접 입력·모름은 False."""
    return getattr(obj, "origin_type", None) in AI_GENERATED_ORIGINS


def ai_generated_note(obj) -> str | None:
    """지식 사본 한 줄의 값: `예 (올리기 묶음 #3 에서 AI가 정리)` / `예 (리서치 보고서 #5 에서 AI가 제안)`. AI 생성이 아니면 None.
    묶음·보고서 번호가 지워져 비었으면 번호를 뺀다."""
    if not is_ai_generated(obj):
        return None
    number = getattr(obj, "origin_id", None)
    tag = f" #{number}" if number is not None else ""
    if obj.origin_type == ORIGIN_INTAKE:
        return f"예 (올리기 묶음{tag} 에서 AI가 정리)"  # 지식 사본 글은 그대로 둔다 (화면 이름은 5차 개선에서 "올린 파일")
    return f"예 ({label('research_report')}{tag} 에서 AI가 제안)"


# ---- 팀 업무 보고 (2026-11-25 설계: docs/superpowers/specs/2026-11-25-team-report-design.md) ----
REPORT_UNITS = {"day": "일간", "week": "주간", "month": "월간"}  # 보고 단위 (일=하루, 주=월~일, 월=달력 월)
REPORT_UNIT_DEFAULT = "week"
REPORT_STATUSES = {"draft": "실적 확인", "planning": "계획 작성 중", "confirmed": "확정"}  # 보고 진행 상태
REPORT_STATUS_DEFAULT = "draft"
REPORT_STATUS_PLANNING = "planning"
REPORT_STATUS_CONFIRMED = "confirmed"
PLAN_RESULTS = {"done": "완료", "doing": "진행 중", "todo": "미착수", "dropped": "취소"}  # 계획 항목의 점검 결과 (빈 값 = 아직 점검 안 함)
PLAN_CARRY_RESULTS = ("doing", "todo", "")  # 다음 계획으로 넘어가는 결과 (완료·취소는 넘기지 않는다)
REPORT_STEPS = (("overview", "한눈에"), ("result", "실적"), ("check", "지난 계획 점검"), ("plan", "다음 계획"), ("files", "확정·파일"))  # 보고 화면의 단계 띠 (순서 강제 없음)
# "한눈에"(클릭 줄이기 2026-12-21, 디자인팀 시안 A안): 실적·지난 계획 점검·다음 계획 3칸을 한 화면에 두고 한 번에 저장·확정한다. 확정 전 보고의 기본 단계

# AI 코워크 ①: 사업 방향·과제 (docs/superpowers/specs/2026-11-26-ai-cowork-design.md)
STRATEGY_STATUSES = {"draft": "초안", "agreed": "합의", "closed": "종료"}  # 사업 방향 상태
STRATEGY_STATUS_DEFAULT = "draft"
STRATEGY_STATUS_AGREED = "agreed"
STRATEGY_TRACKED_FIELDS = ("status", "consensus")  # 바뀌면 workspace_changes 에 남는 칸
INITIATIVE_KINDS = {"task": "과제", "issue": "이슈"}  # 과제 종류
INITIATIVE_KIND_DEFAULT = "task"
INITIATIVE_KIND_ISSUE = "issue"
INITIATIVE_STATUSES = {"open": "열림", "doing": "진행 중", "blocked": "막힘", "done": "완료", "dropped": "취소"}  # 과제 상태
INITIATIVE_STATUS_DEFAULT = "open"
INITIATIVE_OPEN = ("open", "doing", "blocked")  # 열린 상태 (이슈의 "해결됨"은 완료)
INITIATIVE_CLOSED = ("done", "dropped")
INITIATIVE_TRACKED_FIELDS = ("status", "kind", "owner_user_id", "due", "strategy_id")
WORKSPACE_FIELD_LABELS = {"status": "상태", "consensus": "합의 내용", "kind": "종류", "owner_user_id": "담당", "due": "기한", "strategy_id": "사업 방향"}


# AI 코워크 ②: AI 동료 칸이 붙는 대상 (대상 유형 코드). 사업 방향·과제는 공간(지침·자료가 있다)
TEAM_CHAT_TARGETS = ("opportunity", "customer", "solution")  # 팀 대화가 있는 대상 (2026-12-31 사용자 결정, app/team_chat.py)
COWORK_TARGETS = ("strategy", "initiative", "solution", "partner", "opportunity", "research_report", "bid_notice", "customer_need", "customer", "bm")  # research_report 는 보고서 안의 항목 하나 (target_item)
COWORK_SPACES = ("strategy", "initiative")
COWORK_CHAT_STARTERS: dict[str, tuple[str, ...]] = {
    "strategy": ("이 방향에 맞는 과제를 3개 제안해 줘", "리서치 자료를 근거로 배경과 방향을 다듬어 줘", "합의 내용을 더 분명한 기준으로 다듬어 줘", "지금까지 대화로 결론을 정리해 줘"),
    "initiative": ("다음 할 일을 정리해 줘", "이 과제가 방향에 맞는지 점검해 줘", "지금까지 대화로 결론을 정리해 줘"),
    "solution": ("빈 칸을 채워 줘", "다음 단계로 가도 될지 판단해 줘", "이 솔루션을 팀 방향에 비춰 평가해 줘", "지금까지 대화로 결론을 정리해 줘"),
    "partner": ("이 회사 실적을 알아봐 줘", "협력 포인트는?", "이 파트너와 다음에 할 일을 정리해 줘", "지금까지 대화로 결론을 정리해 줘"),
    "opportunity": ("다음 할 일을 제안해 줘", "이 건이 팀 방향에 맞는지 봐 줘", "지금까지 대화로 결론을 정리해 줘"),
    "research_report": ("이 항목을 자료로 담을 만한지 봐 줘", "출처를 확인해 줘", "지금까지 대화로 결론을 정리해 줘"),
    "bid_notice": ("참여할 만한지 봐 줘", "맞는 솔루션·파트너는?", "지금까지 대화로 결론을 정리해 줘"),
    "customer_need": ("어떤 솔루션으로 풀 수 있을까?", "영업기회로 만들 만한지 봐 줘", "지금까지 대화로 결론을 정리해 줘"),
    "customer": ("이 고객에 어떻게 접근할까?", "다음에 할 일을 정리해 줘", "지금까지 대화로 결론을 정리해 줘"),
    "bm": ("사업성을 점검해 줘", "빠진 고리는?", "리서치 자료를 근거로 새 수익모델을 제안해 줘", "지금까지 대화로 결론을 정리해 줘"),
}
# AI 코워크 ③: 정렬 점검
ALIGNMENT_TARGETS = ("initiative", "opportunity", "solution", "bm")  # bm 은 신규 사업만 (2026-12-02, alignment.is_target)
ALIGNMENT_VERDICTS = {"aligned": "방향에 맞음", "misaligned": "사업 방향과 다름", "unclear": "판단 어려움"}
ALIGNMENT_AUTO_PRIORITY = 20  # 저장할 때 자동으로 넣는 점검: 리서치(10)보다도 뒤 (사람이 누른 작업은 0)
ALIGNMENT_KEPT = 10  # 대상마다 남기는 점검 수
COWORK_SUGGESTION_STATES = {"pending": "반영 대기", "applied": "반영함", "dismissed": "무시함", "superseded": "새 답으로 바뀜"}


def strategy_is_active(strategy, today) -> bool:
    """잣대로 쓰는 사업 방향: 합의 상태이고, 기간이 비었거나 오늘이 기간 안."""
    if strategy.status != STRATEGY_STATUS_AGREED:
        return False
    if strategy.period_start and today < strategy.period_start:
        return False
    if strategy.period_end and today > strategy.period_end:
        return False
    return True


WEEKDAYS = {0: "월", 1: "화", 2: "수", 3: "목", 4: "금", 5: "토", 6: "일"}

# ---- 본부 영업기회 (2026-12-02): SAP 상태 원문 -> 세 묶음. 모르는 값·빈 값은 영업중 ----
DEPT_OPP_BUCKETS = {"open": "영업중", "won": "수주완료", "dropped": "제외"}
DEPT_OPP_STATUS_TO_BUCKET = {"영업기회": "open", "수주전": "won", "수주완료": "won", "계약완료": "won", "수주실패": "dropped", "영업기회 Drop": "dropped"}
DEPT_OPP_REVIEW = {"unreviewed": "미검토", "candidate": "후보 있음", "skip": "해당 없음"}
DEPT_OPP_REVIEW_DEFAULT = "unreviewed"
DEPT_OPP_JOINED = "영업기회로 이어짐"  # 저장하는 값이 아니다: 이어진 영업기회를 볼 수 있는 사람의 화면에만 보인다 (`opportunity_sources.joined`)
CONFIDENCE = {"high": "높음", "mid": "보통", "low": "낮음"}  # AI 후보의 확신
DEPT_OPP_DEPT_ORDER = ("NW", "B2B", "MEP")  # 본부 (값은 엑셀 원문 그대로)
DEPT_OPP_CATEGORY_ORDER = ("무선", "유선", "미디어", "사내망", "B2B(본사)", "B2B(전국)", "ECO", "기업통화", "MEP")  # 사업분류


def dept_opp_bucket(status_raw: str | None) -> str:
    """상태 원문 -> open / won / dropped. 그 밖·빈 값은 open."""
    return DEPT_OPP_STATUS_TO_BUCKET.get((status_raw or "").strip(), "open")


def dept_opp_order_key(kind: str, value: str) -> tuple:
    """본부(kind="dept")·사업분류(kind="category") 정렬 키: 정한 순서 먼저, 모르는 값은 뒤에 가나다순."""
    order = DEPT_OPP_DEPT_ORDER if kind == "dept" else DEPT_OPP_CATEGORY_ORDER
    value = value or ""
    return (order.index(value), "") if value in order else (len(order), value)


# 계약 기록 (2026-12-21, BD팀 설계 초안 "솔박스 계약 기록 설계 초안", 온톨로지 9장 "계약 기록은 만들고 견적·정산·매출은 만들지 않는다")
CONTRACT_KINDS = {"partner": "파트너", "supply": "공급·구매", "service": "용역", "maintenance": "유지보수", "nda_mou": "비밀유지·MOU",
                  "amendment": "변경 계약", "other": "기타"}  # 계약 종류
CONTRACT_ROLES = {"si_partner": "SI파트너사", "supplier": "공급사", "contractor": "수급사", "orderer": "발주사", "other": "기타"}  # 우리 쪽 입장
CONTRACT_STATUSES = {"reviewing": "검토 중", "negotiating": "협상 중", "waiting": "회신 대기", "signed": "체결", "valid": "유효",
                     "ended": "만료·해지", "hold": "보류"}  # 계약 상태 (순서 강제 없음, 바꾸면 상태 이력)
CONTRACT_STATUS_DEFAULT = "reviewing"
CONTRACT_STATUS_GROUPS = {"open": ("reviewing", "negotiating", "waiting"), "active": ("signed", "valid"), "closed": ("ended", "hold")}  # 목록 구분 탭
CONTRACT_GRADES = {"critical": "치명", "high": "높음", "medium": "중간", "low": "낮음"}  # 검토 의견(위험 조항) 등급
CONTRACT_CURRENCY_DEFAULT = "KRW"


CODE_LISTS: dict[str, CodeList] = {c.key: c for c in (
    CodeList("stage", "준비 단계", STAGES, STAGE_DEFAULT, STAGE_DESCRIPTIONS),
    CodeList("activity_kind", "활동 종류", ACTIVITY_KINDS, ACTIVITY_KIND_DEFAULT),
    CodeList("activity_review", "회의록 확인 상태", ACTIVITY_REVIEWS),
    CodeList("file_kind", "자료 종류", FILE_KINDS, FILE_KIND_DEFAULT),
    CodeList("proposal_status", "제안 진행 단계", PROPOSAL_STATUSES, PROPOSAL_STATUS_DEFAULT),
    CodeList("proposal_step", "제안 단계 표시줄", PROPOSAL_STEPS),
    CodeList("proposal_target", "제안 대상 종류", PROPOSAL_TARGETS, PROPOSAL_TARGET_DEFAULT),
    CodeList("intake_status", "올리기 상태", INTAKE_STATUSES, INTAKE_STATUS_DEFAULT),
    CodeList("intake_file_kind", "올린 파일 종류", INTAKE_FILE_KINDS, INTAKE_FILE_KIND_DEFAULT),
    CodeList("read_status", "읽기 상태", READ_STATUSES),
    CodeList("plan_item_kind", "정리안 항목 종류", INTAKE_ITEM_KINDS),
    CodeList("slide_kind", "장 종류", SLIDE_KINDS),
    CodeList("chart_type", "그래프 종류", CHART_TYPES, CHART_TYPE_DEFAULT),
    CodeList("diagram_type", "도식 종류", DIAGRAM_TYPES, DIAGRAM_TYPE_DEFAULT, DIAGRAM_TYPE_DESCRIPTIONS),
    CodeList("research_area", "리서치 분야", RESEARCH_AREAS),
    CodeList("suggestion_kind", "리서치 제안 종류", SUGGESTION_KINDS),
    CodeList("report_kind", "리서치 보고서 종류", REPORT_KINDS),
    CodeList("run_trigger", "리서치 실행 방식", RUN_TRIGGERS),
    CodeList("run_status", "실행 상태", RUN_STATUSES, "running"),
    CodeList("user_role", "사용자 역할", USER_ROLES, USER_ROLE_DEFAULT),
    CodeList("job_status", "AI 작업 상태", JOB_STATUSES, JOB_PENDING),
    CodeList("job_kind", "AI 작업 종류", JOB_KINDS),
    CodeList("check_kind", "확인 항목 종류", CHECK_KINDS, None, CHECK_KIND_DESCRIPTIONS),
    CodeList("origin_type", "등록 경로", ORIGINS),
    CodeList("project_status", "프로젝트 상태", PROJECT_STATUSES),
    CodeList("contact_role", "담당자 역할", CONTACT_ROLES),
    CodeList("opportunity_stage", "영업기회 단계", OPPORTUNITY_STAGES, OPPORTUNITY_STAGE_DEFAULT, OPPORTUNITY_STAGE_DESCRIPTIONS),
    CodeList("business_type", "사업방식", BUSINESS_TYPES, None, BUSINESS_TYPE_DESCRIPTIONS),
    CodeList("report_unit", "보고 단위", REPORT_UNITS, REPORT_UNIT_DEFAULT),
    CodeList("report_status", "보고 진행 상태", REPORT_STATUSES, REPORT_STATUS_DEFAULT),
    CodeList("plan_result", "계획 점검 결과", PLAN_RESULTS),
    CodeList("strategy_status", "사업 방향 상태", STRATEGY_STATUSES, STRATEGY_STATUS_DEFAULT),
    CodeList("initiative_kind", "과제 종류", INITIATIVE_KINDS, INITIATIVE_KIND_DEFAULT),
    CodeList("initiative_status", "과제 상태", INITIATIVE_STATUSES, INITIATIVE_STATUS_DEFAULT),
    CodeList("alignment_verdict", "정렬 판단", ALIGNMENT_VERDICTS),
    CodeList("need_status", "고객니즈 상태", NEED_STATUSES, NEED_STATUS_DEFAULT),
    CodeList("dept_opp_bucket", "본부 영업기회 상태 구분", DEPT_OPP_BUCKETS),
    CodeList("dept_opp_review", "본부 영업기회 검토 상태", DEPT_OPP_REVIEW, DEPT_OPP_REVIEW_DEFAULT),
    CodeList("confidence", "AI 후보 확신", CONFIDENCE),
    CodeList("bm_kind", "BM 구분", BM_KINDS, BM_KIND_EXISTING),
    CodeList("bm_op_status", "BM 운영 상태", BM_OP_STATUSES),
    CodeList("bm_dev_stage", "신규 사업 개발 단계", BM_DEV_STAGES, BM_DEV_STAGE_DEFAULT, BM_DEV_STAGE_DESCRIPTIONS),
    CodeList("contract_status", "계약 상태", CONTRACT_STATUSES, CONTRACT_STATUS_DEFAULT),
    CodeList("contract_kind", "계약 종류", CONTRACT_KINDS),
    CodeList("contract_role", "계약에서 우리 쪽 입장", CONTRACT_ROLES),
    CodeList("contract_grade", "계약 검토 등급", CONTRACT_GRADES),
)}

# 배지 색: 코드 값마다 한 가지 색조 (app.css 의 `.badge.tone-*`). 모든 코드 목록의 배지가 이 표 하나를 따른다 (`pill` 매크로, `tone_class`).
# 표에 없는 값은 slate (중립). 의미: ok 완료·좋음, warn 진행 중·확인 필요, bad 실패·문제, brand 현재 흐름, violet 새로 들어옴·검토, slate 중립·보류.
TONES = ("brand", "violet", "ok", "warn", "bad", "slate")
CODE_TONES: dict[str, dict[str, str]] = {
    "stage": {"intake": "violet", "tapping": "warn", "survey": "brand", "boxed": "ok", "hold": "slate"},
    "contact_role": {"decision": "violet", "user": "brand", "influencer": "warn", "other": "slate"},
    "opportunity_stage": {"discovery": "brand", "proposing": "warn", "negotiating": "violet", "won": "ok", "lost": "bad", "hold": "slate"},
    "activity_kind": {"meeting": "slate", "partner": "violet", "tapping": "warn", "survey": "brand", "other": "slate"},
    "proposal_status": {"new": "slate", "directions": "brand", "refining": "violet", "outlined": "warn", "deck": "ok"},
    "intake_status": {"uploaded": "brand", "analyzing": "warn", "ready": "violet", "applying": "warn", "applied": "ok", "failed": "bad", "discarded": "slate"},
    "activity_review": {"pending": "warn", "done": "ok", "kept": "slate"},
    "read_status": {"ok": "ok", "failed": "bad", "unsupported": "slate", "drm": "warn", "needs_transcript": "warn", "pending_transcript": "brand"},
    "plan_item_kind": {"new_solution": "violet", "add_to_solution": "violet", "add_contact": "ok", "activity": "brand", "new_customer": "ok",
                       "new_partner": "ok", "unplaced": "slate"},
    "run_status": {"running": "warn", "done": "ok", "partial": "warn", "failed": "bad"},
    "job_status": {"pending": "slate", "running": "brand", "done": "ok", "failed": "bad"},
    "check_kind": {"evidence": "bad", "decide": "warn"},
    "user_role": {"admin": "violet", "user": "slate"},
    "file_kind": {"intro": "brand", "spec": "violet", "related": "slate"},
    "suggestion_kind": {"new": "violet", "push": "brand"},
    "intake_file_kind": {"document": "brand", "image": "violet", "audio": "warn", "other": "slate"},
    "origin_type": {"manual": "slate", "intake": "brand", "import": "brand", "research": "violet"},
    "business_type": {"build": "brand", "lease": "violet", "invest": "warn"},
    "report_status": {"draft": "slate", "planning": "warn", "confirmed": "ok"},
    "plan_result": {"done": "ok", "doing": "warn", "todo": "bad", "dropped": "slate"},
    "strategy_status": {"draft": "slate", "agreed": "ok", "closed": "slate"},
    "initiative_kind": {"task": "brand", "issue": "bad"},
    "alignment_verdict": {"aligned": "ok", "misaligned": "bad", "unclear": "warn"},
    "initiative_status": {"open": "violet", "doing": "brand", "blocked": "bad", "done": "ok", "dropped": "slate"},
    "need_status": {"new": "violet", "reviewing": "warn", "opportunity": "brand", "hold": "slate", "resolved": "ok"},
    "bm_kind": {"existing": "brand", "new": "violet"},
    "bm_op_status": {"running": "ok", "expanding": "brand", "shrinking": "warn", "stopped": "slate"},
    "bm_dev_stage": {"idea": "violet", "review": "warn", "pilot": "brand", "launch": "ok", "dropped": "slate"},
    "dept_opp_bucket": {"open": "brand", "won": "ok", "dropped": "slate"},
    "dept_opp_review": {"unreviewed": "violet", "candidate": "ok", "skip": "slate"},
    "confidence": {"high": "ok", "mid": "warn", "low": "slate"},
    "contract_status": {"reviewing": "violet", "negotiating": "warn", "waiting": "warn", "signed": "brand", "valid": "ok", "ended": "slate", "hold": "slate"},
    "contract_grade": {"critical": "bad", "high": "warn", "medium": "brand", "low": "slate"},
}


# 배지에 색이 필요한 목록: 사람이 확인하거나 손봐야 하는 상태만. 나머지(단계·종류·구분)의 주황·빨강은 뜻이 "급함"이 아니라 배지를 회색으로 둔다
# (모양 규칙 2판, 2027-01-01: 색 배지는 늦음·오류와 확인 필요 둘만). 색조 이름은 그대로라 점·차트는 달라지지 않는다.
ALERT_LISTS = frozenset({"activity_review", "read_status", "run_status", "job_status", "check_kind", "alignment_verdict", "contract_grade"})
ALERT_CODES = frozenset({("intake_status", "failed"), ("initiative_status", "blocked")})


def tone_class(list_key: str, code: str) -> str:
    """배지 CSS 클래스 (`tone-ok` …). 정해지지 않은 값은 중립. 급하지 않은 주황·빨강에는 `quiet` 를 붙여 회색 배지로."""
    tone = CODE_TONES.get(list_key, {}).get(code, "slate")
    calm = tone in ("warn", "bad") and list_key not in ALERT_LISTS and (list_key, code) not in ALERT_CODES
    return f"tone-{tone} quiet" if calm else f"tone-{tone}"


OPPORTUNITY_STAGE_CLASS = {c: tone_class("opportunity_stage", c) for c in OPPORTUNITY_STAGES}  # 단계 -> 배지 CSS 클래스

# 모델 열이 어느 코드 목록의 값을 담는지 (물리 표 이름, 열 이름). 일관성 검사가 기본값을 대조한다.
COLUMN_CODES = {
    ("solutions", "stage"): "stage",
    ("activities", "kind"): "activity_kind",
    ("solution_files", "kind"): "file_kind",
    ("proposals", "status"): "proposal_status",
    ("proposals", "target_kind"): "proposal_target",
    ("intakes", "status"): "intake_status",
    ("intake_files", "kind"): "intake_file_kind",
    ("intake_files", "read_status"): "read_status",
    ("research_topics", "area"): "research_area",
    ("research_runs", "status"): "run_status",
    ("research_runs", "trigger"): "run_trigger",
    ("research_reports", "kind"): "report_kind",
    ("research_reports", "area"): "research_area",
    ("research_reports", "status"): "job_status",
    ("solutions", "origin_type"): "origin_type",
    ("activities", "origin_type"): "origin_type",
    ("customers", "origin_type"): "origin_type",
    ("partners", "origin_type"): "origin_type",
    ("opportunities", "stage"): "opportunity_stage",
    ("businesses", "status"): "project_status",
    ("bms", "business_type"): "business_type",
    ("users", "role"): "user_role",
    ("ai_jobs", "status"): "job_status",
    ("ai_jobs", "kind"): "job_kind",
    ("reports", "unit"): "report_unit",
    ("reports", "status"): "report_status",
    ("report_plan_items", "result"): "plan_result",
    ("strategies", "status"): "strategy_status",
    ("initiatives", "kind"): "initiative_kind",
    ("initiatives", "status"): "initiative_status",
    ("alignment_notes", "verdict"): "alignment_verdict",
    ("contracts", "status"): "contract_status",
}

# ======================================================================================
# 용어: 여러 화면·지식 사본·프롬프트가 같은 낱말을 쓰도록 한 곳에 둔다
# ======================================================================================

TERMS = {
    "source": "출처",
    "reason": "이유",
    "check_item": "확인 항목",
    "evidence_problem": CHECK_KINDS["evidence"],
    "to_check": CHECK_KINDS["decide"],
    "proposal_deck": "PPT",
    "proposal_nav": "제안",  # 메뉴 이름 (2026-11-27 "제안서" → UX 2026-12-02 "제안": 대상 이름 "제안 건"과 같은 말, 완성한 PPT 파일만 "제안서")
    "intake_nav": "올린 파일",  # 메뉴 이름 (UX 2026-12-02: "올리기"(동작)와 "올린 파일"(메뉴)이 헷갈렸다)
    "intake_short": "묶음",
    "customer_need": "고객 니즈",
    "same_company": "같은 회사",
    "expected_close_ask": "결정될 날",  # 도움말이 부르는 이름. 속성 이름과 같다
    "won_approved_ask": "사내 결재가 난 날",  # 결재일을 적는 칸의 이름 (모양 규칙 7-10 나). 적은 뒤에는 어디서나 속성 이름 "결재일"
}

# ======================================================================================
# 대상 유형
# ======================================================================================

GROUPS = ("핵심", "부속", "작업", "시스템")


@dataclass(frozen=True)
class ObjectType:
    code: str
    label: str
    group: str  # 핵심 / 부속 / 작업 / 시스템
    model_name: str | None = None  # app.models 의 클래스 이름. 다른 기록 안에 들어 있는 대상은 None
    table: str | None = None  # 물리 표 이름 (코드 이름과 다를 수 있다)
    list_url: str | None = None
    detail_url: str | None = None  # "/solutions/{id}"
    mirror_path: str | None = None  # 지식 사본 경로 형식
    legacy_mirror_paths: tuple[str, ...] = ()  # 저장된 옛 경로 형식 (읽기만 한다)
    mirror_dir_format: str | None = None  # 이 대상의 사본 폴더 (프롬프트에서 폴더로 가리킬 때)
    source_kind: str | None = None  # 출처 칩에 보일 종류 이름 (없으면 label)
    parent: tuple[str, str] | None = None  # 화면 주소를 부모 대상에서 빌린다: (부모 유형, 모델의 부모 번호 속성)
    nav: str | None = None  # 메뉴 이름 (없으면 메뉴에 없음)
    nav_group: str | None = None  # 메뉴 묶음 (NAV_GROUPS 의 코드). 메뉴에 있으면 반드시 있다
    embedded_in: str | None = None  # 다른 기록 안에 들어 있다면 "표.열" 또는 설명
    props: dict[str, str] = field(default_factory=dict)  # 속성 이름 -> 화면 이름표
    physical: dict[str, str] = field(default_factory=dict)  # 물리 이름이 코드 이름과 다른 곳
    description: str = ""  # 목록 화면 제목 밑에 보이는 한 문장 (docs/ontology.md 2장의 뜻)

    @property
    def model(self):
        if self.model_name is None:
            return None
        from app import models  # 늦게 불러온다 (models 가 이 모듈의 상수를 쓴다)

        return getattr(models, self.model_name)

    @property
    def kind_label(self) -> str:
        return self.source_kind or self.label

    def url(self, obj_id) -> str | None:
        return self.detail_url.format(id=obj_id) if self.detail_url else None


_TYPE_LIST = [
    ObjectType(
        "solution", "솔루션", "핵심", "Solution", "solutions", "/solutions", "/solutions/{id}",
        "solutions/{id}/card.md", mirror_dir_format="solutions/{id}/", nav="솔루션", nav_group="prep",
        props={"name": "이름", "summary": "한 줄 소개", "description": "상세 설명", "partner": "파트너", "stage": "준비 단계",
               "usage_direction": "활용 방향", "applicable_types": "적용 가능 유형", "business_types": "가능한 사업방식", "field": "분야", "tags": "태그", "files": "자료", "origin": "등록 경로"},
        description="파트너에게서 발굴해 고객에게 제안할 수 있는 제품과 서비스",
    ),
    ObjectType(
        "partner", "파트너", "핵심", "Partner", "partners", "/partners", "/partners/{id}", "partners/{id}.md", nav="파트너", nav_group="prep",
        props={"name": "이름", "aliases": "다른 이름", "contact": "연락처 메모", "description": "소개", "memo": "메모", "solutions": "솔루션", "origin": "등록 경로", "contacts": "담당자",
               "customer": "같은 회사인 고객"},
        description="솔루션을 공급하는 회사",
    ),
    ObjectType(
        "customer", "고객", "핵심", "Customer", "customers", "/customers", "/customers/{id}", "customers/{id}.md", nav="고객", nav_group="sales",
        props={"name": "이름", "aliases": "다른 이름", "industry": "업종", "contact": "연락처 메모", "memo": "메모", "projects": "프로젝트", "origin": "등록 경로", "contacts": "담당자",
               "partner": "같은 회사인 파트너", "opportunities": "영업기회"},
        description="솔루션을 제안받는 회사",
    ),
    ObjectType(
        "project", "프로젝트", "핵심", "Project", "businesses", "/projects", "/projects/{id}", "projects/{id}.md",
        legacy_mirror_paths=("businesses/{id}.md",), nav="프로젝트", nav_group="sales",
        props={"name": "프로젝트명", "customer": "고객", "description": "설명", "period": "기간", "status": "상태", "memo": "메모",
               "bm": "사업 모델", "opportunity": "영업기회", "source": "나온 곳"},
        physical={"fk_column": "business_id", "link_table": "activity_businesses"},
        description="특정 고객과 하는(하게 된) 사업 한 건. 제안의 발판이 돼요",
    ),
    # 계약 기록 (2026-12-21): 지식 사본을 만들지 않는다 (계약 내용은 보안팀 검토 전이라 AI가 읽는 폴더에 넣지 않는다, UNMIRRORED)
    ObjectType(
        "contract", "계약 기록", "핵심", "Contract", "contracts", "/contracts", "/contracts/{id}", nav="계약", nav_group="sales",
        props={"name": "계약 이름", "party": "상대방", "customer": "상대방(고객)", "partner": "상대방(파트너)", "extra_parties": "추가 당사자",
               "kind": "계약 종류", "our_role": "우리 쪽 입장", "status": "상태", "start_on": "시작일", "end_on": "종료일", "amount": "금액",
               "currency": "통화", "vat_included": "부가세", "unit_price": "단가형", "auto_renew": "자동 갱신", "notice_days": "해지 통지 기한(일)",
               "termination_note": "갱신·해지 조건", "owner": "BD 담당", "reviewers": "법무·기술 검토자", "waiting_to": "회신 받을 곳",
               "waiting_what": "보낸 것", "waiting_since": "보낸 날", "storage_note": "보관 조건", "memo": "메모", "parent": "원 계약",
               "signed_on": "계약일", "payment_terms": "대금 지급 조건", "special_notes": "특이사항", "source_file": "계약서 파일", "orderer": "발주처",
               "versions": "받은 계약서", "requests": "요청 자료", "attachments": "첨부", "review_log": "검토 이력", "opportunities": "영업기회", "projects": "프로젝트", "source": "나온 곳"},
        description="파트너·고객과 맺는 계약 한 건을 담아요. 수주한 뒤 계약서를 올리면 기본 항목은 채우고 특이사항은 요약해요. 견적·정산은 담지 않아요",
    ),
    ObjectType(
        "opportunity", "영업기회", "핵심", "Opportunity", "opportunities", "/opportunities", "/opportunities/{id}",
        "opportunities/{id}.md", mirror_dir_format="opportunities/", nav="영업기회", nav_group="sales",
        props={"name": "이름", "customer": "고객", "stage": "단계", "bm": "사업 모델", "project": "프로젝트", "memo": "메모",
               "needs": "고객 니즈", "solutions": "검토 솔루션", "activities": "활동 기록", "proposals": "제안 건", "business_types": "검토 사업방식",
               "amount": "예상 금액", "expected_close": "결정될 날", "owner": "담당", "next_step": "다음 할 일", "next_step_due": "다음 할 일 날짜",
               "close_reason": "까닭", "close_note": "까닭 메모", "checks": "확인 항목", "contacts": "고객 담당자",
               "won_approved_on": "결재일", "won_amount": "수주 금액", "won_approval_ref": "품의 근거", "joint_win": "공동 수주", "joint_with": "함께 수주한 곳",
               "won_solutions": "수주한 솔루션",
               "source": "나온 곳"},
        description="한 고객의 니즈를 묶어 사업으로 만들어 가는 건. 수주하면 프로젝트가 돼요",
    ),
    ObjectType(
        "dept_opportunity", "본부 영업기회", "핵심", "DeptOpportunity", "dept_opportunities", "/dept-opportunities/list", "/dept-opportunities/{id}",
        nav="본부 영업기회", nav_group="source",  # 기회 찾기 묶음의 메뉴 항목(입찰 공고 다음, 입구는 대시보드 /dept-opportunities). 2026-12-21 사용자 결정: 영업기회 안 보기 → 왼쪽 메뉴(영업) → 소스. 이름은 한 곳(5차 개선: 사업부 파이프라인·파이프라인·사업부 영업기회 세 이름을 하나로)
        props={"code": "관리코드", "name": "이름", "dept": "본부", "team": "영업부서", "category": "사업분류", "status_raw": "상태", "status_bucket": "상태 구분",
               "progress": "진행률", "amount": "예상 금액", "won_amount": "수주 금액", "expected_date": "예상 수주일", "won_date": "수주일",
               "owner": "담당자", "client": "발주처", "participation": "참여 형태", "remark": "비고", "source_updated": "원본 수정일",
               "customer": "고객", "review_status": "검토 상태", "memo": "메모", "candidates": "함께 제안할 솔루션", "activities": "활동 기록"},
        description="사업부서가 진행 중인 영업기회. 우리 솔루션 가운데 함께 제안할 것을 찾아요",
    ),
    ObjectType(
        "bm", "사업 모델", "핵심", "BM", "bms", "/bms", "/bms/{id}", "bms/{id}.md", mirror_dir_format="bms/", nav="사업 모델", nav_group="prep",
        props={"name": "이름", "summary": "한 줄 설명", "target_customers": "대상 고객 유형", "revenue_model": "수익 구조", "business_type": "대표 사업방식",
               "memo": "메모", "solutions": "솔루션", "projects": "프로젝트", "opportunities": "영업기회", "proposals": "여러 고객 제안 건", "initiatives": "과제", "kind": "구분", "dept": "담당 부서", "op_status": "운영 상태", "dev_stage": "개발 단계", "ideas": "AI 안", "source": "나온 곳"},
        description="고객에 묶이지 않는 사업의 틀이에요. 운영 중 사업 모델은 이미 만들어져 영업에 쓰는 것, 신규 사업은 새로 개발하는 것이에요 (솔루션 준비 › 사업 모델의 두 탭)",
    ),
    ObjectType(
        "activity", "활동 기록", "핵심", "Activity", "activities", "/activities", "/activities/{id}",
        "activities/{year}/{id}.md", nav="활동 기록", nav_group="today",
        props={"kind": "종류", "date": "일자", "title": "제목", "raw_text": "원문", "summary_md": "정리본",
               "follow_ups": "후속 조치", "demand_signals": "고객 니즈", "solutions": "솔루션", "customers": "고객",
               "projects": "프로젝트", "partners": "파트너", "origin": "등록 경로", "opportunities": "영업기회", "contacts": "참석한 담당자"},
        description="회의, 통화, 고객 반응 확인, 수요조사 같은 한 번의 활동",
    ),
    ObjectType(
        "proposal", "제안 건", "핵심", "Proposal", "proposals", "/proposals", "/proposals/{id}", nav=TERMS["proposal_nav"], nav_group="sales",
        props={"title": "제목", "request_memo": "요청 메모", "status": "진행 단계", "customer": "고객", "project": "프로젝트",
               "opportunity": "영업기회", "directions": "제안 방향", "outline": "구성안",
               "target_kind": "대상 종류", "group_name": "대상 그룹", "group_customers": "보낼 고객", "bm": "신규 사업 (사업 모델)", "business_types": "검토 사업방식",
               "feasibility_done_on": "사업성 검토 완료일", "source": "나온 곳", "past_refs": "AI가 참고한 지난 제안"},
        description="특정 고객(과 프로젝트·영업기회) 또는 여러 고객(대상 그룹)을 대상으로 한 제안 작업 한 건",
    ),
    ObjectType(
        "report", "업무 보고", "작업", "Report", "reports", "/reports", "/reports/{id}", nav="업무 보고", nav_group="today",
        props={"unit": "단위", "period": "기간", "status": "진행 상태", "summary_md": "실적 요약", "highlights_md": "이슈·건의",
               "section_notes": "보고 문구", "plan_items": "계획 항목", "direction": "계획 방향", "messages": "계획 대화", "files": "보고서 파일"},
        description="우리 팀 기록으로 만드는 일·주·월 실적과 다음 기간 계획",
    ),
    ObjectType(
        "strategy", "사업 방향", "핵심", "Strategy", "strategies", "/strategies", "/strategies/{id}", "strategies/{id}.md",
        mirror_dir_format="strategies/", nav="사업 방향", nav_group="planning",
        props={"title": "제목", "body": "내용", "consensus": "합의 내용", "instructions": "AI 지침", "period": "기간", "status": "상태",
               "initiatives": "과제", "files": "자료"},
        description="팀이 합의한 사업개발 방향. 합의 내용이 다른 기록을 재는 잣대가 돼요",
    ),
    ObjectType(
        "initiative", "과제", "핵심", "Initiative", "initiatives", "/initiatives", "/initiatives/{id}", "initiatives/{id}.md",
        mirror_dir_format="initiatives/", nav="과제", nav_group="planning",
        props={"title": "제목", "kind": "종류", "status": "상태", "owner": "담당", "due": "기한", "strategy": "사업 방향",
               "description": "설명", "instructions": "AI 지침", "progress": "진행 메모", "solutions": "솔루션", "partners": "파트너",
               "customers": "고객", "opportunities": "영업기회", "projects": "프로젝트", "bms": "신규 사업", "files": "자료"},
        description="이슈나 개별 과제 한 건. 담당·기한·상태를 두고 솔루션·영업기회 같은 기록과 이어요",
    ),
    ObjectType(
        "contact", "담당자", "부속", "Contact", "contacts", None, "/contacts/{id}",
        props={"name": "이름", "title": "직함", "role": "역할", "phone": "휴대폰", "office_phone": "사무실 전화", "email": "이메일", "note": "메모",
               "customer": "고객", "partner": "파트너", "opportunities": "영업기회", "origin": "등록 경로", "activities": "참석한 활동 기록"},
        description="고객·파트너의 담당자 한 사람. 역할(의사결정자·실무자·영향자)을 두고 영업기회에 이어요",
    ),
    ObjectType(
        "workspace_file", "공간 자료", "부속", "WorkspaceFile", "workspace_files",
        mirror_path="workspaces/{owner}/{owner_id}/files/{id}-{name}.md", mirror_dir_format="workspaces/{owner}/{owner_id}/files/",
        props={"original_name": "파일 이름", "extract_status": "글 추출 상태", "size": "크기"},
        description="사업 방향·과제 공간에 올린 파일. 글을 뽑아 두어 AI가 읽을 수 있어요",
    ),
    ObjectType("report_item", "보고 계획 항목", "부속", "ReportPlanItem", "report_plan_items", parent=("report", "report_id"),
               props={"task": "할 일", "owner": "담당", "due": "기한", "result": "결과"}),
    ObjectType(
        "solution_file", "자료", "부속", "SolutionFile", "solution_files",
        mirror_path="solutions/{solution_id}/files/{id}-{name}.md", mirror_dir_format="solutions/{solution_id}/files/",
        parent=("solution", "solution_id"),
        props={"original_name": "파일 이름", "kind": "자료 종류", "extract_status": "글 추출 상태", "size": "크기"},
        description="솔루션에 붙여 올린 소개·스펙·관련 파일. 글을 뽑아 두어 AI가 읽을 수 있어요",
    ),
    ObjectType("solution_field", "솔루션 분야", "부속", "SolutionField", "solution_fields", "/admin/solution-fields",
               props={"name": "이름", "sort_order": "순서", "active": "사용 여부", "solutions": "솔루션"},
               description="솔루션을 묶어 보는 분야 목록 (관리자가 더하고 고치고 순서를 바꾼다)"),
    ObjectType("follow_up", "후속 조치", "부속", "FollowUp", "follow_ups", "/follow-ups",
               description="활동 기록에서 나온 할 일",
               props={"task": "할 일", "owner": "담당", "due": "기한", "done": "완료"}),
    ObjectType("customer_need", TERMS["customer_need"], "부속", "CustomerNeed", "customer_needs", "/needs", "/needs/{id}",
               nav="고객 니즈", nav_group="source",
               props={"customer": "고객", "content": "내용", "opportunity": "영업기회", "status": "상태", "field": "분야", "memo": "메모", "activity": "나온 곳"},
               description="고객이 보인 필요 한 줄. 활동 기록에서 나오거나 직접 만들고, 상태와 분야로 챙기며 영업기회로 묶어요"),
    ObjectType("direction", "제안 방향", "부속", embedded_in="proposals.directions",
               props={"title": "제목", "summary": "한 줄 소개", "solutions": "솔루션", "rationale": "근거", "effects": "기대 효과", "business_type": "사업방식"}),
    ObjectType("slide", "구성안 장", "부속", embedded_in="proposals.outline",
               props={"kind": "장 종류", "title": "제목", "key_message": "핵심 메시지", "sources": TERMS["source"]}),
    ObjectType("check_item", TERMS["check_item"], "부속", embedded_in="proposals.directions / proposals.outline / research_reports.trends",
               props={"kind": "종류", "checked": "확인함"}),
    ObjectType(
        "intake", "올린 파일", "작업", "Intake", "intakes", "/intake", "/intake/{id}", nav=None,
        props={"note": "메모", "status": "상태", "files": "올린 파일"},
        description="한 번에 올린 파일들과 그 정리 상태",
    ),
    ObjectType(
        "intake_file", "올린 파일", "작업", "IntakeFile", "intake_files",
        props={"original_name": "이름", "kind": "종류", "read_status": "읽기 상태", "size": "크기"},
    ),
    ObjectType("plan_item", "정리안 항목", "작업", embedded_in="intakes.plan", props={"kind": "종류", "reason": TERMS["reason"]}),
    ObjectType("research_topic", "리서치 주제", "작업", "ResearchTopic", "research_topics",
               props={"name": "이름", "keywords": "검색어", "area": "분야"}),
    ObjectType("research_run", "리서치 실행", "작업", "ResearchRun", "research_runs", "/research", "/research/runs/{id}", nav="리서치", nav_group="source",
               props={"status": "상태", "trigger": "실행 방식"},
               description="주간 웹 조사 한 회(또는 질문 리서치 의뢰 한 건)와 그 결과"),
    ObjectType(
        "research_report", "리서치 보고서", "작업", "ResearchReport", "research_reports",
        mirror_path="research/{day}-{tag}-{id}.md", source_kind="리서치", parent=("research_run", "run_id"),
        props={"kind": "종류", "area": "분야", "title": "제목", "trends": "동향", "insights": "시사점", "suggestions": "발굴 방향 제안",
               "request": "의뢰", "answers": "질문별 답"},
    ),
    ObjectType("suggestion", "리서치 제안", "작업", embedded_in="research_reports.suggestions",
               props={"title": "제목", "detail": "내용", "reason": TERMS["reason"], "sources": TERMS["source"], "kind": "종류",
                      "solution_ids": "대상 솔루션"}),
    ObjectType(
        "bid_notice", "입찰 공고", "작업", "BidNotice", "bid_notices", "/bids", "/bids/{id}",  # 메뉴는 NavItem("bids") (기회 찾기 묶음). AI 대화 대상 (2026-12-10)
        props={"no": "공고번호", "ord": "차수", "title": "공고명", "agency": "공고기관", "demand_agency": "수요기관", "est_price": "추정가격",
               "budget": "배정예산", "closes_at": "마감", "keyword": "걸린 검색어", "candidates": "파트너 후보"},
        description="나라장터 공고 중 조건에 맞아 하루 한 번 모은 것. 사람마다의 별표·메모는 대상 유형이 아니다",
    ),
    ObjectType("user", "사용자", "시스템", "User", "users", "/admin/users", props={"username": "아이디", "name": "이름", "role": "역할", "team": "팀"},
               description="로그인 계정"),
    ObjectType("team", "팀", "시스템", "Team", "teams", "/admin/users", props={"name": "이름", "members": "사람"},
               description="영업 담당을 묶는 팀 (관리자가 만들고 사람을 배정한다)"),
    ObjectType("ai_job", "AI 작업", "시스템", "AIJob", "ai_jobs", "/admin/jobs", props={"kind": "종류", "status": "상태"},
               description="AI 작업 대기열과 최근 결과"),
]
TYPES: dict[str, ObjectType] = {t.code: t for t in _TYPE_LIST}

# 메뉴: 묶음(NAV_GROUPS) 안의 항목. 대상 유형의 `nav`·`nav_group` 에서 만들고, 대상이 아닌 항목(홈·올리기 묶음)과 관리 항목만 여기서 적는다.
# 사이드 메뉴(base.html)는 이 정의만 그린다: 새 항목은 묶음이 없으면 안 된다 (tests/test_shell.py).
NAV_GROUPS = (("today", "오늘"), ("sales", "영업"), ("source", "기회 찾기"), ("prep", "솔루션 준비"), ("planning", "사업기획"), ("admin", "관리"))  # 펴 두는 묶음이 먼저, 접는 묶음이 그 아래 (모양 규칙 7-1, 2027-01-01). 이름은 하는 일로 짓는다: 기회를 찾는 곳과 팔 것을 준비하는 곳
NAV_GROUP_LABELS = dict(NAV_GROUPS)  # 묶음 코드 -> 이름 (화면 제목 위 경로가 읽는다)
NAV_GROUP_HINTS = {"today": "매일 여는 화면", "planning": "방향과 목표", "source": "니즈·공고·리서치", "prep": "팔 것과 함께할 곳", "sales": "고객부터 계약까지", "admin": "관리자만"}  # 묶음 이름에 올리면 나오는 한마디 (2027-01-01)
# 경로 첫 마디에 묶음 이름을 쓰지 않는 묶음 ("오늘 › 활동 기록 › 등록" 이 아니라 "활동 기록 › 등록").
# 메뉴는 모든 화면 폭에서 사이드 한 곳에 묶음 순서대로 그린다 (2026-11-30 메뉴 한곳 모으기, 관리 묶음은 접어 둔다)
NAV_FOLD_TITLE = "자료와 계획"  # 접는 묶음들 위의 이름
CRUMBLESS_NAV_GROUP = "today"
# 메뉴 항목이 아닌 화면이 어느 항목에 속하는지: 주소 앞 조각 -> 항목의 path (후속 조치 목록은 "오늘" 의 홈 구역)
NAV_ALIASES = {"follow-ups": "", "bm-lab": "bms", "bid-plans": "bids",  # 신규 사업은 사업 모델, 발주계획은 입찰 공고 메뉴 안 (4차 개선). 본부 영업기회는 2026-12-21 다시 메뉴 항목
               # 오늘 묶음 7개 → 4개 (2026-12-21 사용자 결정, 디자인팀 정리안): 올린 파일은 받은 함, 업무 보고는 기록·보고, AI 제안함(/ai/…)은 AI 대화 메뉴 안
               "intake": "memos", "team-chat": "memos", "reports": "activities", "ai": "ai/threads"}
# 메뉴 안의 보기 전환 (4차 개선 메뉴 정리): 한 메뉴 항목이 두 화면을 탭으로 품는다. 키 = 메뉴 항목 path, 값 = (이름, 주소, 이 보기의 주소 앞 조각)
NAV_SCOPES = {
    "bms": (("운영 중 사업 모델", "/bms", "bms"), ("신규 사업", "/bm-lab", "bm-lab")),
    "research": ((RESEARCH_RUNS_LABEL, "/research", "research"), (CANDIDATE_PLACES["candidate"], "/research/candidates", "research/candidates")),  # 조사한 내용과 담은 리서치 자료를 나눈다 (사용자 결정 2026-12-31)
    "bids": (("입찰 공고", "/bids", "bids"), ("발주계획", "/bid-plans", "bid-plans")),  # 2026-12-10 2단계
    # 오늘 묶음 정리 (2026-12-21): 각 처리 화면·주소는 그대로 두고 메뉴만 묶는다
    "memos": (("받은 메모", "/memos", "memos"), (TERMS["intake_nav"], "/intake", "intake"), ("팀 대화", "/team-chat", "team-chat")),  # 팀 대화 2026-12-31 (app/team_chat.py)
    "activities": (("기록", "/activities", "activities"), ("보고", "/reports", "reports")),
    "ai/threads": (("대화", "/ai/threads", "ai/threads"), ("반영 대기", "/ai/inbox", "ai/inbox")),
}


def nav_scope_here(menu: str | None, path: str) -> str | None:
    """메뉴 `menu` 가 품은 보기 가운데 지금 주소(`path`)가 그 목록 화면인 것의 앞 조각. 보기 전환 탭은 목록 화면에서만 그린다 (상세·폼 화면은 None)."""
    for _name, href, key in NAV_SCOPES.get(menu or "", ()):
        if path == href:
            return key
    return None


class NavItem(NamedTuple):
    path: str  # 주소에서 앞 조각 ("" 은 홈, 관리는 "admin/users")
    label: str
    group: str
    badge: str | None = None  # 이름 옆 배지 종류 ("ready": 확인 대기 수, "bids": 새 입찰 공고 수)

    @property
    def href(self) -> str:
        return "/" + self.path


class NavGroup(NamedTuple):
    code: str
    label: str
    items: tuple[NavItem, ...]


def _type_nav_item(code: str) -> NavItem:
    t = TYPES[code]
    return NavItem(t.list_url.strip("/"), t.nav, t.nav_group)


# 묶음 안의 차례. 오늘 = 홈·활동 기록·올리기 묶음·AI 제안함·업무 보고 (기록 → 확인 → 보고), 사업기획 = 사업 방향 → 과제 → 신규 사업 (업무 절차 순서),
# 기회 찾기 = 고객 니즈·입찰 공고·본부 영업기회·리서치, 솔루션 준비 = 솔루션·파트너·사업 모델 (한 묶음이던 것을 하는 일로 나눔, 2027-01-01), 영업 = 고객·영업기회·제안·프로젝트·계약
NAV_ITEMS = (
    NavItem("", "홈", "today"),  # 오늘 묶음. AI 제안 건수는 홈 '확인할 것' 에 보인다
    # 오늘 묶음 7개 → 4개 (2026-12-21 사용자 결정, 디자인팀 정리안): 홈 · 받은 함 · 기록·보고 · AI 대화. 묶인 화면은 메뉴 안 탭(NAV_SCOPES)
    NavItem("memos", "받은 함", "today", badge="ready"),  # 받은 메모(띵즈 업무 할 일, 2026-12-08) / 올린 파일 / 팀 대화. 배지 = 올린 파일 확인 대기 + 나를 부른 새 글
    NavItem("activities", "기록·보고", "today"),  # 기록(활동 기록) / 보고(업무 보고, 기록을 모아 쓴다)
    NavItem("ai/threads", "AI 대화", "today"),  # 이름은 "AI" → "AI 대화" (2026-12-23, 위쪽 줄 "AI 작업"·AI 상태와 겹쳐 보였다). 대화(모든 대상의 AI 대화, 2026-12-10) / 반영 대기(AI 제안함). 상세 화면의 AI 대화 입구는 그대로
    _type_nav_item("strategy"), _type_nav_item("initiative"),  # 신규 사업은 솔루션 준비 › 사업 모델의 탭 (4차 개선 메뉴 정리)
    NavItem("goals", "목표 진척", "planning"),  # 연간 목표 대비 실적 ('27 목표, 2026-12-15, app/goals.py)
    # 기회 찾기: 고객의 말(니즈)과 밖에서 들어오는 건(공고·본부 영업기회), 조사. 본부 영업기회의 입구는 대시보드, 목록 주소는 /dept-opportunities/list
    _type_nav_item("customer_need"),
    NavItem("bids", "입찰 공고", "source", badge="bids"),  # 나라장터 공고를 하루 한 번 모은다 (2026-12-10)
    NavItem("dept-opportunities", TYPES["dept_opportunity"].nav, "source"),
    _type_nav_item("research_run"),
    # 솔루션 준비: 팔 것과 함께할 곳, 그것을 엮은 사업 모델
    _type_nav_item("solution"), _type_nav_item("partner"), _type_nav_item("bm"),
    _type_nav_item("customer"), _type_nav_item("opportunity"),
    _type_nav_item("proposal"), _type_nav_item("project"), _type_nav_item("contract"),
)
ADMIN_NAV_ITEMS = tuple(NavItem(f"admin/{path}", name, "admin") for path, name in
                        (("users", "사용자"), ("system", "시스템"), ("jobs", "AI 작업"), ("duplicates", "중복 정리"), ("deletions", "삭제 기록")))
# 기능 설정은 관리 메뉴가 아니라 그 기능 화면에서 들어간다 (2026-11-27 사용자 결정): 주소·권한은 /admin/… 그대로, 현재 위치는 그 기능의 메뉴 항목
ADMIN_FEATURE_PAGES = {"admin/research": "research", "admin/solution-fields": "solutions", "admin/bids": "bids"}


# 메뉴에 마우스를 올리면 나오는 한 줄: 그 화면에서 하는 일. 키 = NavItem.path. 새 메뉴 항목은 여기에도 더한다 (tests/test_nav_side.py)
NAV_HINTS = {
    "": "오늘 할 일과 성과를 봐요", "memos": "받은 메모와 올린 파일을 확인해요", "activities": "만난 일을 적고 보고서를 만들어요", "ai/threads": "AI에게 묻고 제안을 확인해요",
    "strategies": "올해 사업 방향을 정해요", "initiatives": "방향을 이룰 과제를 챙겨요", "goals": "목표까지 얼마나 왔는지 봐요",
    "needs": "고객이 바라는 것을 모아요", "solutions": "고객에게 권할 것을 골라요", "partners": "함께할 회사를 봐요", "bms": "돈을 버는 방법을 정리해요", "research": "시장과 기술을 조사해요",
    "bids": "새로 나온 공고를 봐요", "dept-opportunities": "본부가 영업하는 건에서 더 팔 것을 찾아요",
    "customers": "고객과 만난 이력을 봐요", "opportunities": "수주할 때까지 챙겨요", "proposals": "AI와 제안서를 만들어요", "projects": "수주한 일을 이어 가요", "contracts": "계약서와 날짜를 챙겨요",
    "admin/users": "사용자와 팀을 정해요", "admin/system": "서버와 백업을 봐요", "admin/jobs": "AI가 한 일을 봐요", "admin/duplicates": "겹친 기록을 합쳐요", "admin/deletions": "지운 기록을 봐요",
}


# 메뉴 이름 오른쪽에 늘 보이는 작은 글: 서로 헷갈리는 두 화면에만 둔다 (모양 규칙 7-10 다, 2027-01-01 처음 쓰는 사람 시험). 키 = NavItem.path
NAV_SAYS = {"opportunities": "수주까지", "projects": "수주한 뒤의 일"}


# 왼쪽 메뉴 맨 아래 "도움말"이 여는 자리: 지금 메뉴에 맞는 안내 (없으면 도움말 맨 위). 키 = NavItem.path
NAV_HELP = {"": "my-work", "memos": "thingz", "activities": "memo", "ai/threads": "ai-chat", "strategies": "work", "initiatives": "work", "needs": "needs",
            "solutions": "solution-fields", "partners": "contacts", "research": "research-candidates", "bids": "bids", "dept-opportunities": "upsell",
            "customers": "contacts", "opportunities": "sales", "proposals": "proposal", "projects": "win", "contracts": "contracts"}


# 메뉴 항목마다 다른 작은 선 그림 (24×24, 외부 파일 없이 SVG 조각 그대로). 키 = NavItem.path. 새 메뉴 항목은 여기에도 더한다 (tests/test_beta_d.py 가 빠짐·겹침을 본다).
NAV_ICONS = {
    "": '<path d="M3 11l9-7 9 7"/><path d="M5 10v10h14V10"/>',
    "ai/threads": '<path d="M4 5h16v11H9l-5 4z"/><path d="M8 9h8M8 12h5"/>',
    "memos": '<path d="M4 13l3-8h10l3 8v6H4z"/><path d="M4 13h5l1 2h4l1-2h5"/>',  # 받은 함 (2026-12-21, 받은 편지함 모양)
    "bids": '<path d="M4 20h10"/><path d="M6 16l6-6"/><path d="M10 6l4-4 6 6-4 4z"/>',
    "activities": '<path d="M6 3h9l4 4v14H6z"/><path d="M9 12h7M9 16h7"/>',
    "reports": '<rect x="5" y="3" width="14" height="18" rx="1.5"/><path d="M9 8h6M9 12h6M9 16h3"/>',
    "solutions": '<path d="M12 3l8 4v10l-8 4-8-4V7z"/><path d="M4 7l8 4 8-4M12 11v10"/>',
    "partners": '<circle cx="9" cy="8" r="3"/><path d="M3 20c0-3.5 2.7-6 6-6s6 2.5 6 6"/><circle cx="17" cy="9" r="2.5"/><path d="M16 14.2c3 .2 5 2.3 5 5.8"/>',
    "research": '<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>',
    "needs": '<path d="M12 3a6 6 0 0 1 4 10.5V16H8v-2.5A6 6 0 0 1 12 3z"/><path d="M9 19h6M10 22h4"/>',
    "customers": '<path d="M5 21V5l8-2v18"/><path d="M13 9h6v12"/><path d="M8 8h2M8 12h2M8 16h2M3 21h18"/>',
    "opportunities": '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/><circle cx="12" cy="12" r="1"/>',
    "dept-opportunities": '<circle cx="12" cy="12" r="8"/><path d="M12 7v10M8.5 10.5h7M8.5 13.5h7"/>',
    "proposals": '<rect x="3" y="4" width="18" height="13" rx="1.5"/><path d="M7 14l3-3 3 2 4-5"/><path d="M8 21h8"/>',
    "projects": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "contracts": '<path d="M6 3h9l4 4v14H6z"/><path d="M15 3v4h4"/><path d="M9 12h7M9 16h4"/><path d="M14 18l1.5 1.5L18 17"/>',
    "bms": '<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 13l9 5 9-5"/>',
    "bm-lab": '<path d="M9 3h6M10 3v6l-5 9a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-9V3"/><path d="M7.5 15h9"/>',
    "strategies": '<path d="M12 21V3"/><path d="M12 4h7l-2 3 2 3h-7"/><path d="M8 21h8"/>',
    "initiatives": '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M8 12l3 3 5-6"/>',
    "goals": '<path d="M4 20h16"/><path d="M7 20v-6M12 20V9M17 20V4"/>',
    "admin/users": '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 3.6-7 8-7s8 3 8 7"/>',
    "admin/jobs": '<path d="M5 6h14M5 12h14M5 18h9"/>',
    "admin/research": '<path d="M4 7h10M18 7h2M4 17h2M10 17h10"/><circle cx="16" cy="7" r="2"/><circle cx="8" cy="17" r="2"/>',
    "admin/solution-fields": '<path d="M4 5h7v7H4zM13 5h7v7h-7zM4 14h7v5H4zM13 14h7v5h-7z"/>',
    "admin/duplicates": '<rect x="4" y="4" width="11" height="11" rx="1.5"/><path d="M9 20h9a2 2 0 0 0 2-2V9"/>',
    "admin/deletions": '<path d="M4 7h16"/><path d="M9 7V4h6v3"/><path d="M6 7l1 13h10l1-13"/><path d="M10 11v6M14 11v6"/>',
    "admin/system": '<path d="M3 12h4l2-6 4 12 2-6h6"/>',
}


def nav_icon(path: str):
    """사이드 메뉴 항목의 작은 그림 (장식이라 화면 읽기에서는 숨긴다). 안전한 SVG 조각이라 Markup 으로 돌려준다."""
    from markupsafe import Markup

    return Markup('<svg class="ni" viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
                  + NAV_ICONS.get(path, "") + "</svg>")


NAV_NO_PREFETCH = ("bids",)  # 여는 것만으로 기록이 바뀌는 메뉴 화면 (입찰 공고 목록: 그 사람의 "마지막으로 본 때"를 적는다, bids.mark_seen)


def nav_prefetch(path: str) -> bool:
    """사이드 메뉴 링크를 브라우저가 미리 받아 둬도 되는가 (base.html 의 speculationrules, 속도 개선 2026-12-10).
    미리 받기는 사람이 실제로 열지 않아도 GET 요청이 가므로, 열면 기록이 바뀌는 화면과 관리 화면은 뺀다."""
    return path not in NAV_NO_PREFETCH and not path.startswith("admin/")


def nav_groups(is_admin: bool = False) -> list[NavGroup]:
    """사이드 메뉴 묶음들. 관리 묶음은 관리자에게만."""
    out = []
    for code, label in NAV_GROUPS:
        items = ADMIN_NAV_ITEMS if code == "admin" else tuple(i for i in NAV_ITEMS if i.group == code)
        if code == "admin" and not is_admin:
            continue
        out.append(NavGroup(code, label, items))
    return out


# 접어 두는 메뉴 묶음 (그 묶음 화면에 있으면 펼침, 펼친 상태는 브라우저가 기억). 재비평 F8: 현장 영업이 매일 쓰지 않는 사업기획도 관리처럼 접는다
FOLDED_NAV_GROUPS = ("source", "prep", "planning", "admin")  # 펼쳐 두는 묶음은 매일 쓰는 오늘·영업 (4차 개선: 보이는 메뉴 19개 → 9개, 나머지는 펼치면 기억)


def nav_group_label(first: str) -> str:
    """주소 앞 조각("intake", "follow-ups" …)이 속한 메뉴 묶음의 이름 (경로의 첫 마디). `CRUMBLESS_NAV_GROUP` 은 빈 글이다 (경로에 묶음 이름을 쓰지 않는다)."""
    first = NAV_ALIASES.get(first, first)
    item = next(i for i in (*NAV_ITEMS, *ADMIN_NAV_ITEMS) if i.path == first)
    return "" if item.group == CRUMBLESS_NAV_GROUP else NAV_GROUP_LABELS[item.group]


def nav_current(path: str) -> str | None:
    """이 주소가 속한 메뉴 항목의 `path` (상세·수정 화면은 그 구역의 항목). 메뉴에 없는 화면은 None."""
    parts = path.strip("/").split("/")
    first = parts[0]
    if first == "admin":
        key = "/".join(parts[:2])
        if key in ADMIN_FEATURE_PAGES:
            return ADMIN_FEATURE_PAGES[key]
        return key if any(i.path == key for i in ADMIN_NAV_ITEMS) else None
    two = "/".join(parts[:2])
    if len(parts) > 1 and any(i.path == two for i in NAV_ITEMS):  # 두 마디 메뉴 항목 (ai/threads) 은 첫 마디 별칭(ai -> ai/inbox)보다 먼저
        return two
    first = NAV_ALIASES.get(first, first)
    return first if any(i.path == first for i in NAV_ITEMS) else None


# 옛 주소(GET) -> 새 주소. 영구 이동한다.
LEGACY_URL_PREFIXES = {"/businesses": "/projects"}


def label(code: str) -> str:
    return TYPES[code].label


def prop(code: str, name: str) -> str:
    return TYPES[code].props[name]


def code_help(key: str, code: str) -> str:
    """코드 값의 한 문장 뜻 (없으면 빈 글). 배지 툴팁·단계 범례·도움말이 이것 하나를 쓴다."""
    return CODE_LISTS[key].descriptions.get(code, "") if key in CODE_LISTS else ""


def term(key: str) -> str:
    return TERMS[key]


def model_for(code: str):
    return TYPES[code].model


def type_of(obj) -> str:
    """ORM 객체의 대상 유형 코드."""
    for t in _TYPE_LIST:
        if t.model_name == type(obj).__name__:
            return t.code
    raise TypeError(f"지원하지 않는 항목: {type(obj).__name__}")


def type_for_model(model) -> str:
    for t in _TYPE_LIST:
        if t.model_name == model.__name__:
            return t.code
    raise TypeError(model)


def detail_url(code: str, obj_id) -> str | None:
    return TYPES[code].url(obj_id)


# ---- 연결할 수 있는 대상 (활동 기록과의 N:M) ----
# 활동 기록에 붙일 수 있는 대상 유형 -> Activity 관계 이름. 화면의 순서와 같다.
ACTIVITY_LINKS = {"solution": "solutions", "customer": "customers", "project": "projects", "partner": "partners"}
def activity_link_fields() -> list[tuple[str, str, str]]:
    """활동 기록 폼의 연결 칸: (유형, 화면 이름, 폼 필드 이름). 순서는 ACTIVITY_LINKS 와 같다."""
    return [(code, TYPES[code].label, f"{code}_ids") for code in ACTIVITY_LINKS]


# 활동 기록 화면에서만 직접 고르는 연결 (AI가 언급하지 않고, 이름만으로 새로 만들지도 않는다): 유형 -> Activity 관계 이름
ACTIVITY_MANUAL_LINKS = {"opportunity": "opportunities", "dept_opportunity": "dept_opportunities"}


def activity_form_link_fields() -> list[tuple[str, str, str]]:
    """활동 기록 폼의 연결 칸 전체: ACTIVITY_LINKS 다음에 직접 고르는 연결."""
    return [(code, TYPES[code].label, f"{code}_ids") for code in (*ACTIVITY_LINKS, *ACTIVITY_MANUAL_LINKS)]


# 활동 기록 등록 화면의 `?<파라미터>=<번호>` 미리 고르기 (다른 화면의 "+ 활동 기록 쓰기"): 파라미터 -> 유형. 있는 기록일 때만 쓰고 아니면 무시한다.
ACTIVITY_PREFILL = {"customer_id": "customer", "partner_id": "partner", "project_id": "project", "solution_id": "solution", "opportunity_id": "opportunity",
                    "dept_opportunity_id": "dept_opportunity"}


# 이름만으로 새로 만들 수 있는 대상 (활동 기록 저장·올리기): 관계 이름 -> 유형
ACTIVITY_NEW_TYPES = {"solutions": "solution", "customers": "customer", "partners": "partner"}
# AI가 본문에서 언급하는 이름의 묶음 키 (Mentions) -> 유형. 옛 키 "businesses" 는 읽을 때 "projects" 로 받는다.
MENTION_KEYS = {"solutions": "solution", "customers": "customer", "projects": "project", "partners": "partner"}
MENTION_ALIASES = {"businesses": "projects"}
# 이미 등록된 파트너·고객의 연락처에 덧붙일 수 있는 대상
CONTACT_TYPES = ("partner", "customer")

# ======================================================================================
# 지식 사본 경로 <-> (유형, 번호)
# ======================================================================================

_REL_FIELDS = {
    "id": r"[0-9]{1,18}", "solution_id": r"[0-9]{1,18}", "year": r"[0-9]{4}|undated", "day": r"[0-9]{4}-[0-9]{2}-[0-9]{2}",
    "tag": r"[^/-]+", "name": r"[^/]+", "owner": r"strategy|initiative", "owner_id": r"[0-9]{1,18}",
}


def _rel_regex(fmt: str) -> re.Pattern:
    parts = re.split(r"\{(\w+)\}", fmt)
    body = "".join(re.escape(x) if i % 2 == 0 else f"(?P<{x}>{_REL_FIELDS[x]})" for i, x in enumerate(parts))
    return re.compile(body + r"\Z")


_REL_PATTERNS = [
    (t.code, _rel_regex(fmt)) for t in _TYPE_LIST for fmt in ((t.mirror_path, *t.legacy_mirror_paths) if t.mirror_path else ())
]


def rel_path(code: str, **fields) -> str:
    """대상의 지식 사본 경로 (지식 폴더 기준)."""
    fmt = TYPES[code].mirror_path
    if fmt is None:
        raise KeyError(f"{code} 는 지식 사본이 없다")
    return fmt.format(**fields)


def mirror_dir(code: str, **fields) -> str:
    """대상의 사본 폴더 경로 (끝에 `/`)."""
    return TYPES[code].mirror_dir_format.format(**fields)


def mirror_folder(code: str) -> str:
    """대상 유형 사본이 모이는 맨 위 폴더 이름."""
    return (TYPES[code].mirror_path or TYPES[code].mirror_dir_format).split("/")[0]


def legacy_mirror_folders() -> tuple[str, ...]:
    """옛 경로 형식이 쓰던 맨 위 폴더 이름 (지식 사본에서 더는 만들지 않는다). 예: businesses"""
    return tuple(dict.fromkeys(f.split("/")[0] for t in _TYPE_LIST for f in t.legacy_mirror_paths))


def parse_rel(path: str) -> tuple[str, dict[str, str]] | None:
    """사본 경로를 (대상 유형, 경로 안의 값들) 로 읽는다. 옛 형식(`businesses/3.md`)도 읽는다. 맞지 않으면 None."""
    path = str(path or "").strip().replace("\\", "/")
    for code, pattern in _REL_PATTERNS:
        m = pattern.match(path)
        if m:
            return code, m.groupdict()
    return None


# ======================================================================================
# 관계 (저장된 것만. 따라가기는 이후 단위에서 더한다)
# ======================================================================================

STORAGE_KINDS = ("fk", "link", "json", "text")


@dataclass(frozen=True)
class Relation:
    key: str
    label: str  # 한국어 동사
    source: tuple[str, ...]
    target: tuple[str, ...]
    cardinality: str  # 방향은 source -> target: 1:N, N:1, N:M
    storage: str  # fk 외래 키 / link 연결 표 / json JSON 안의 번호 / text 글(이름·경로·종류+번호)
    physical: str  # 저장 위치: "표.열" (여럿이면 공백으로 구분), 연결 표는 표 이름
    note: str = ""


def _r(key, label, source, target, cardinality, storage, physical, note=""):
    return Relation(key, label, (source,) if isinstance(source, str) else tuple(source),
                    (target,) if isinstance(target, str) else tuple(target), cardinality, storage, physical, note)


_CORE = ("solution", "partner", "customer", "project", "activity", "proposal", "opportunity", "bm", "strategy", "initiative")
RELATIONS: tuple[Relation, ...] = (
    _r("R1", "공급한다", "partner", "solution", "1:N", "fk", "solutions.partner_id", "솔루션은 파트너가 없을 수 있다"),
    _r("R2", "가진다", "customer", "project", "1:N", "fk", "businesses.customer_id", "프로젝트는 고객이 반드시 있다"),
    _r("R3", "붙는다", "solution", "solution_file", "1:N", "fk", "solution_files.solution_id"),
    _r("R4", "다룬다", "activity", "solution", "N:M", "link", "activity_solutions"),
    _r("R5", "관련된다", "activity", "customer", "N:M", "link", "activity_customers"),
    _r("R6", "관련된다", "activity", ("project", "opportunity"), "N:M", "link", "activity_businesses activity_opportunities",
       "R6': 프로젝트는 activity_businesses, 영업기회는 activity_opportunities. 영업기회는 활동 기록 화면에서 직접 고른다 (이름 언급으로 만들지 않는다)"),
    _r("R7", "관련된다", "activity", "partner", "N:M", "link", "activity_partners"),
    _r("R8", "나온다", "activity", "follow_up", "1:N", "fk", "follow_ups.activity_id", "활동 기록을 지우면 함께 지워진다. 옛 JSON 열은 읽지 않는다"),
    _r("R9", "나온다", "activity", "customer_need", "1:N", "fk", "customer_needs.activity_id",
       "선택 (직접 추가한 니즈는 비어 있다). 활동 기록을 지우거나 폼에서 줄을 빼면 손대지 않은 니즈만 지워지고 나머지는 비워진다 (app/needs.py). 옛 JSON 열은 읽지 않는다"),
    _r("R10", "의 것이다", "customer_need", "customer", "N:1", "fk", "customer_needs.customer_id customer_needs.customer_name",
       "선택. 쓴 이름 글자도 남기고, 고객을 지우면 연결만 풀린다. 이름이 등록된 고객과 정확히 하나로 맞을 때만 연결한다"),
    _r("R11", "맡는다", "follow_up", "user", "N:1", "fk", "follow_ups.owner_user_id follow_ups.owner",
       "선택. 쓴 담당 글자도 남긴다. 활성 사용자 이름과 정확히 같을 때만 연결한다"),
    _r("R12", "대상으로 한다", "proposal", "customer", "N:1", "fk", "proposals.customer_id", "특정 고객 제안은 필수, 여러 고객 제안은 비어 있다 (target_kind)"),
    _r("R13", "발판으로 한다", "proposal", "project", "N:1", "fk", "proposals.business_id", "선택. 그 고객의 프로젝트여야 한다"),
    _r("R14", "조합한다", "proposal", "solution", "N:M", "link", "proposal_solutions", "방향을 고른 뒤에만 채워진다"),
    _r("R15", "후보에 더한다", "proposal", "solution", "N:M", "json", "proposals.extra_solution_ids", "직접 추가한 후보"),
    _r("R16", "쓴다", "direction", "solution", "N:M", "json", "proposals.directions", "역할 글과 함께"),
    _r("R17", "근거로 삼는다", ("direction", "slide", "suggestion"),
       ("solution", "solution_file", "customer", "project", "partner", "activity", "research_report", "opportunity", "bm"), "N:M", "text",
       "proposals.directions proposals.outline research_reports.suggestions", "지식 사본 경로 글자. 해석은 ontology.parse_rel"),
    _r("R18", "민다", "suggestion", "solution", "N:M", "json", "research_reports.suggestions"),
    _r("R19", "등록된다", "research_report", "solution", "1:N", "fk", "solutions.origin_type solutions.origin_id solutions.origin_item",
       "origin_type='research', origin_id=보고서 번호, origin_item='suggestion:N'/'trend:N'. 보고서 번호는 조사를 지우면 비운다. 옛 등록은 채우지 못했다"),
    _r("R20", "담는다", "intake", "intake_file", "1:N", "fk", "intake_files.intake_id"),
    _r("R21", "원본이다", "intake_file", ("activity", "solution", "partner", "customer"), "N:1", "text",
       "intake_files.target_type intake_files.target_id", "종류+번호. 활동 기록·솔루션·파트너·고객 네 유형을 따라간다. 대상을 지우면 함께 비운다"),
    _r("R22", "만들어진다", "intake", ("solution", "activity", "customer", "partner"), "1:N", "fk",
       "solutions.origin_type solutions.origin_id activities.origin_type activities.origin_id "
       "customers.origin_type customers.origin_id partners.origin_type partners.origin_id",
       "origin_type='intake', origin_id=묶음 번호. 새로 만든 기록만 (연결·덧붙임은 아님). 묶음 번호는 `Intake.result` 로 한 번 되짚어 채웠다"),
    _r("R23", "낸다", "research_run", "research_report", "1:N", "fk", "research_reports.run_id"),
    _r("R24", "작성한다", "user", _CORE, "1:N", "fk", "partners.created_by_id", "삭제 권한의 기준. 모든 핵심 대상의 created_by_id"),
    _r("R25", "같은 회사다", "partner", "customer", "1:1", "fk", "partners.customer_id", "선택. 한 파트너에 고객 하나, 한 고객에 파트너 하나"),
    # 단위 4 (13장): 활동 기록 → 고객 니즈 → 영업기회 → 프로젝트. BM 은 고객에 묶이지 않는다
    _r("R26", "모인다", "customer_need", "opportunity", "N:1", "fk", "customer_needs.opportunity_id",
       "선택. 한 니즈는 영업기회 하나에만. 같은 고객의 니즈만. 외래 키 제약 없는 번호 열이라 응용 수준에서 지킨다 (영업기회를 지우면 비운다)"),
    _r("R27", "의 것이다", "opportunity", "customer", "N:1", "fk", "opportunities.customer_id", "필수"),
    _r("R28", "검토한다", "opportunity", "solution", "N:M", "link", "opportunity_solutions", "제안 후보를 정렬할 때 앞에 둔다"),
    _r("R29", "위한 것이다", "proposal", "opportunity", "N:1", "fk", "proposals.opportunity_id",
       "선택. 그 고객의 영업기회여야 한다. 영업기회를 지우면 비운다"),
    _r("R30", "이어진다", "opportunity", "project", "1:1", "fk", "opportunities.project_id",
       "선택. 수주(won)일 때 프로젝트로 전환하거나 같은 고객의 기존 프로젝트를 잇는다. 한 영업기회에 프로젝트 하나, 한 프로젝트에 영업기회 하나. 프로젝트를 지우면 비운다"),
    _r("R31", "따른다", "project", "bm", "N:1", "fk", "businesses.bm_id", "선택"),
    _r("R32", "접근한다", "opportunity", "bm", "N:1", "fk", "opportunities.bm_id", "선택"),
    _r("R33", "구성된다", "bm", "solution", "N:M", "link", "bm_solutions", "제안 후보를 정렬할 때 영업기회 다음에 둔다"),
    # 베타 W: 여러 고객 제안 (2026-11-23 결정). 대상 그룹은 이름 글(group_name)이고, 등록된 고객은 0..n 개 붙일 수 있다. 고객별 진행 상태는 두지 않는다
    _r("R34", "고객을 붙인다", "proposal", "customer", "N:M", "link", "proposal_customers",
       "여러 고객 제안에만. 선택(0..n). 예시로 읽을 고객이다. 고객을 지우면 붙임만 풀린다"),
    _r("R35", "신규 사업으로 삼는다", "proposal", "bm", "N:1", "fk", "proposals.bm_id",
       "여러 고객 제안에만. 선택이지만 화면에서 눈에 띄게 보인다. 후보 솔루션은 그 사업 모델의 솔루션이 앞선다"),
    # 베타 AD: 솔루션 분야 (2026-11-24 결정). 분야 목록은 관리자가 고치는 데이터다
    _r("R36", "묶는다", "solution_field", "solution", "1:N", "fk", "solutions.field_id",
       "선택 (비면 분야 미지정). 분야를 지울 수 있는 것은 쓰는 솔루션이 없을 때뿐이고, 사용을 끈 분야는 새로 고를 수 없지만 붙은 솔루션은 그대로 가진다"),
    # 팀 업무 보고 (2026-11-25 설계): 보고가 세운 계획 항목과 그 항목이 가리키는 고객·영업기회·프로젝트. 지식 사본에는 넣지 않는다 (UNMIRRORED)
    _r("R37", "세운다", "report", "report_item", "1:N", "fk", "report_plan_items.report_id", "보고를 지우면 함께 지워진다"),
    _r("R38", "가리킨다", "report_item", "customer", "N:1", "fk", "report_plan_items.customer_id", "선택. 고객을 지우면 연결만 비워진다 (항목 글은 남는다)"),
    _r("R39", "가리킨다", "report_item", "opportunity", "N:1", "fk", "report_plan_items.opportunity_id", "선택. 영업기회를 지우면 연결만 비워진다"),
    _r("R40", "가리킨다", "report_item", "project", "N:1", "fk", "report_plan_items.business_id", "선택. 프로젝트를 지우면 연결만 비워진다"),
    # AI 코워크 ① (2026-11-26 설계): 사업 방향·과제 공간
    _r("R41", "속한다", "initiative", "strategy", "N:1", "fk", "initiatives.strategy_id", "선택. 사업 방향을 지우면 비운다 (과제는 남는다)"),
    _r("R42", "다룬다", "initiative", "solution", "N:M", "link", "initiative_solutions"),
    _r("R43", "다룬다", "initiative", "partner", "N:M", "link", "initiative_partners"),
    _r("R44", "다룬다", "initiative", "customer", "N:M", "link", "initiative_customers"),
    _r("R45", "다룬다", "initiative", "opportunity", "N:M", "link", "initiative_opportunities"),
    _r("R46", "다룬다", "initiative", "project", "N:M", "link", "initiative_projects", "물리 열은 business_id"),
    _r("R47", "붙는다", "strategy", "workspace_file", "1:N", "fk", "workspace_files.strategy_id", "사업 방향을 지우면 함께 지워진다"),
    _r("R48", "붙는다", "initiative", "workspace_file", "1:N", "fk", "workspace_files.initiative_id", "과제를 지우면 함께 지워진다"),
    _r("R49", "맡는다", "initiative", "user", "N:1", "fk", "initiatives.owner_user_id", "선택. 만들 때 기본은 만든 사람. 사용자를 지우면 비운다"),
    _r("R50", "의 사람이다", "contact", "customer", "N:1", "fk", "contacts.customer_id", "고객·파트너 중 정확히 하나. 회사를 지우면 함께 지워진다"),
    _r("R51", "의 사람이다", "contact", "partner", "N:1", "fk", "contacts.partner_id", "고객·파트너 중 정확히 하나. 회사를 지우면 함께 지워진다"),
    _r("R52", "관여한다", "contact", "opportunity", "N:M", "link", "opportunity_contacts", "같은 고객의 담당자만"),
    _r("R53", "참석했다", "contact", "activity", "N:M", "link", "activity_contacts", "그 활동 기록의 고객·파트너 담당자만"),
    # 고객니즈 관리 (2026-11-27): 니즈도 솔루션 분야를 같이 쓴다
    _r("R54", "묶는다", "solution_field", "customer_need", "1:N", "fk", "customer_needs.field_id",
       "선택 (비면 분야 미지정). 사용 중인 분야만 새로 고른다. 니즈가 쓰는 분야는 지울 수 없다"),
    # 사업기획 업무 절차 (2026-12-02): 사업 방향 → 과제 → 신규 사업. 사업화해 사업 모델로 옮겨도 연결은 남는다 (어느 과제에서 나왔는지)
    _r("R55", "기획한다", "initiative", "bm", "N:M", "link", "initiative_bms", "어느 쪽을 지워도 연결만 풀린다"),
    # 본부 영업기회 (2026-12-02): 남의 부서 건. TF 영업기회(R26~R32)와 따로다. main 의 R55(과제 → 신규 사업)와 겹쳐 R56~R58 로 옮겼다
    _r("R56", "후보로 붙는다", "dept_opportunity", "solution", "N:M", "link", "dept_opportunity_solutions",
       "업셀링 후보 (이유 한 줄·만든 곳). 솔루션이나 본부 영업기회를 지우면 줄이 사라진다"),
    _r("R57", "관련된다", "activity", "dept_opportunity", "N:M", "link", "activity_dept_opportunities"),
    _r("R58", "의 것이다", "dept_opportunity", "customer", "N:1", "fk", "dept_opportunities.customer_id",
       "선택. 발주처명이 같아도 자동으로 잇지 않고 사람이 고른다. 고객을 지우면 비운다"),
    # 계약 기록 (2026-12-21): 주 상대방은 고객·파트너 중 하나, 영업기회·프로젝트가 계약을 가리킨다 (둘 다 여러 개). 3자 계약의 추가 당사자는 계약 안의 줄
    _r("R59", "맺는다", "contract", "customer", "N:1", "fk", "contracts.customer_id", "주 상대방이 고객일 때. 고객을 지우면 비운다"),
    _r("R60", "맺는다", "contract", "partner", "N:1", "fk", "contracts.partner_id", "주 상대방이 파트너일 때. 파트너를 지우면 비운다"),
    _r("R61", "관련된다", "opportunity", "contract", "N:M", "link", "opportunity_contracts", "기본 계약 하나를 영업기회 여러 건이 함께 가리킬 수 있다"),
    _r("R62", "맺었다", "project", "contract", "N:M", "link", "project_contracts", "물리 열은 business_id. 본계약·유지보수 계약처럼 여럿"),
    _r("R63", "바꾼다", "contract", "contract", "N:1", "fk", "contracts.parent_id", "서명 뒤 변경 계약 → 원 계약. 원 계약을 지우면 비운다"),
    _r("R64", "수주했다", "opportunity", "solution", "N:M", "link", "opportunity_won_solutions",
       "수주할 때 실제로 들어간 솔루션. 사람이 확인했는지는 opportunities.won_solutions_state (비면 안 적음)"),
)

# ======================================================================================
# 따라가기 정의 (저장된 관계의 보는 이름, 따라가지 않는 관계, 따라가서 얻는 관계, 목록 걸러 보기)
# 따라가는 엔진은 app/relations.py 이고, 여기에는 정의만 둔다. 저장된 관계(fk·link)는 위 RELATIONS 의
# 물리 위치(ORM 메타데이터)로 자동으로 따라간다. JSON·글에 든 관계만 아래 RESOLVERS 에 작은 해석기를 등록한다.
# ======================================================================================

# 다른 기록 안에 들어 있는 유형 -> 그것을 담은 기록 유형 (따라갈 때는 담은 기록을 대신 쓴다)
HOLDERS = {"suggestion": "research_report", "direction": "proposal"}

# 따라가지 않는 저장된 관계와 그 이유 (비어 있지 않아야 한다)
UNTRAVERSED = {
    "R63": "변경 계약 → 원 계약은 같은 유형끼리라 계약 상세의 속성 줄('원 계약'·'변경 계약')로만 보인다",
    "R64": "사람이 확인했는지(won_solutions_state)와 지금 수주인지를 함께 봐야 뜻이 있어 app/won_solutions.py 로만 읽는다. 영업기회 상세의 핵심 정보와 솔루션 상세의 '수주한 영업기회' 에 보인다",
    "R16": "방향은 제안 건의 JSON 안에만 있어 따라갈 대상 기록이 없다 (선택한 방향의 솔루션은 R14 로 따라간다)",
    "R17": "근거는 방향·장·제안 안의 지식 사본 경로 글자라 대상 기록이 없다. 해석은 parse_rel / sources.py",
    "R36": "분야는 관리자가 고치는 분류 목록이라 상세 화면이 없다. 솔루션 화면의 속성 줄·목록의 묶어 보기로 보이고 연결 목록에는 올리지 않는다",
    "R54": "R36 과 같다: 분야는 상세 화면이 없다. 고객니즈 화면의 속성 줄·목록의 묶어 보기로 보인다",
}
# 화면의 "연결된 것" 에는 보이지만 지식 사본의 "## 연결" 에는 적지 않는 관계와 그 이유 (knowledge.CARD_EXCLUDE 가 읽는다)
UNMIRRORED = {key: "업무 보고는 사본을 만들지 않는다 (팀 내부 보고라 AI가 읽는 지식 폴더에 넣지 않는다)" for key in ("R37", "R38", "R39", "R40")}
UNMIRRORED.update({key: "다른 부서 영업 데이터라 AI가 읽는 지식 폴더에 넣지 않는다" for key in ("R56", "R57", "R58")})
UNMIRRORED.update({key: "계약 기록은 사본을 만들지 않는다 (계약 내용은 보안팀 검토 전이라 AI가 읽는 지식 폴더에 넣지 않는다)" for key in ("R59", "R60", "R61", "R62")})
# 연결 목록에 올리지 않는 관계 (모든 대상에 붙어 소음이 된다). 따라가기(path_query)는 된다.
QUIET_RELATIONS = {"R24": "작성자는 모든 핵심 대상에 붙어 연결 목록에 올리지 않는다"}

# 유래 관계(R19·R22)의 짝 유형 -> origin_type 값
ORIGIN_PARENTS = {"intake": ORIGINS_OF_INTAKE, "research_report": (ORIGIN_RESEARCH,)}
# 올리기 묶음에 닿는 유형: 열 수 있는 사람만 보인다 (origin.can_open_intake)
INTAKE_BACKED_TYPES = ("intake", "intake_file")


def _vl(key, pairs):
    return {(key, a, b): label for (a, b), label in pairs.items()}


# (관계 키, 출발 유형, 도착 유형) -> 출발한 대상의 눈으로 본 한국어 이름
VIEW_LABELS: dict[tuple[str, str, str], str] = {}
for _key, _pairs in {
    "R1": {("partner", "solution"): "공급하는 솔루션", ("solution", "partner"): "공급 파트너"},
    "R2": {("customer", "project"): "프로젝트", ("project", "customer"): "고객"},
    "R3": {("solution", "solution_file"): "자료", ("solution_file", "solution"): "솔루션"},
    "R4": {("activity", "solution"): "이야기된 솔루션", ("solution", "activity"): "이 솔루션이 이야기된 활동 기록"},
    "R5": {("activity", "customer"): "고객", ("customer", "activity"): "활동 기록"},
    "R6": {("activity", "project"): "프로젝트", ("activity", "opportunity"): "영업기회",
           ("project", "activity"): "활동 기록", ("opportunity", "activity"): "활동 기록"},
    "R7": {("activity", "partner"): "파트너", ("partner", "activity"): "활동 기록"},
    "R8": {("activity", "follow_up"): "후속 조치", ("follow_up", "activity"): "나온 활동 기록"},
    "R9": {("activity", "customer_need"): "고객 니즈", ("customer_need", "activity"): "나온 활동 기록"},
    "R10": {("customer_need", "customer"): "고객", ("customer", "customer_need"): "고객 니즈"},
    "R11": {("follow_up", "user"): "담당 사용자", ("user", "follow_up"): "맡은 후속 조치"},
    "R12": {("proposal", "customer"): "대상 고객", ("customer", "proposal"): "제안 건"},
    "R13": {("proposal", "project"): "발판 프로젝트", ("project", "proposal"): "제안 건"},
    "R14": {("proposal", "solution"): "선택한 방향의 솔루션", ("solution", "proposal"): "이 솔루션이 들어간 제안 건"},
    "R15": {("proposal", "solution"): "후보에 더한 솔루션", ("solution", "proposal"): "후보로 더한 제안 건"},
    "R18": {("research_report", "solution"): "민 솔루션", ("solution", "research_report"): "언급한 리서치 제안"},
    "R19": {("research_report", "solution"): "등록된 솔루션", ("solution", "research_report"): "등록된 리서치 보고서"},
    "R20": {("intake", "intake_file"): "올린 파일", ("intake_file", "intake"): "올린 파일"},
    "R21": {**{("intake_file", t): "원본이 된 기록" for t in ("activity", "solution", "partner", "customer")},
            **{(t, "intake_file"): "원본 올린 파일" for t in ("activity", "solution", "partner", "customer")}},
    "R22": {**{("intake", t): "만들어진 기록" for t in ("activity", "solution", "partner", "customer")},
            **{(t, "intake"): "만들어진 올린 파일" for t in ("activity", "solution", "partner", "customer")}},
    "R23": {("research_run", "research_report"): "보고서", ("research_report", "research_run"): "조사 실행"},
    "R24": {**{("user", t): "작성한 기록" for t in _CORE}, **{(t, "user"): "작성자" for t in _CORE}},
    "R25": {("partner", "customer"): "같은 회사 고객", ("customer", "partner"): "같은 회사 파트너"},
    "R26": {("customer_need", "opportunity"): "영업기회", ("opportunity", "customer_need"): "고객 니즈"},
    "R27": {("opportunity", "customer"): "고객", ("customer", "opportunity"): "영업기회"},
    "R28": {("opportunity", "solution"): "검토한 솔루션", ("solution", "opportunity"): "이 솔루션을 검토한 영업기회"},
    "R29": {("proposal", "opportunity"): "영업기회", ("opportunity", "proposal"): "제안 건"},
    "R30": {("opportunity", "project"): "이어진 프로젝트", ("project", "opportunity"): "이 프로젝트가 된 영업기회"},
    "R31": {("project", "bm"): "사업 모델", ("bm", "project"): "따르는 프로젝트"},
    "R32": {("opportunity", "bm"): "사업 모델", ("bm", "opportunity"): "이 사업 모델로 진행하는 영업기회"},
    "R33": {("bm", "solution"): "솔루션", ("solution", "bm"): "사업 모델"},
    "R34": {("proposal", "customer"): "보낼 고객", ("customer", "proposal"): "이 고객에게 보낼 여러 고객 제안 건"},
    "R35": {("proposal", "bm"): "신규 사업 (사업 모델)", ("bm", "proposal"): "신규 사업으로 삼은 여러 고객 제안 건"},
    "R37": {("report", "report_item"): "계획 항목", ("report_item", "report"): "세운 업무 보고"},
    "R38": {("report_item", "customer"): "고객", ("customer", "report_item"): "업무 보고 계획"},
    "R39": {("report_item", "opportunity"): "영업기회", ("opportunity", "report_item"): "업무 보고 계획"},
    "R40": {("report_item", "project"): "프로젝트", ("project", "report_item"): "업무 보고 계획"},
    "R41": {("initiative", "strategy"): "사업 방향", ("strategy", "initiative"): "이 방향의 과제"},
    "R42": {("initiative", "solution"): "솔루션", ("solution", "initiative"): "과제"},
    "R43": {("initiative", "partner"): "파트너", ("partner", "initiative"): "과제"},
    "R44": {("initiative", "customer"): "고객", ("customer", "initiative"): "과제"},
    "R45": {("initiative", "opportunity"): "영업기회", ("opportunity", "initiative"): "과제"},
    "R46": {("initiative", "project"): "프로젝트", ("project", "initiative"): "과제"},
    "R47": {("strategy", "workspace_file"): "자료", ("workspace_file", "strategy"): "사업 방향"},
    "R48": {("initiative", "workspace_file"): "자료", ("workspace_file", "initiative"): "과제"},
    "R49": {("initiative", "user"): "담당 사용자", ("user", "initiative"): "맡은 과제"},
    "R55": {("initiative", "bm"): "기획한 신규 사업", ("bm", "initiative"): "기획한 과제"},
    "R50": {("contact", "customer"): "고객", ("customer", "contact"): "담당자"},
    "R51": {("contact", "partner"): "파트너", ("partner", "contact"): "담당자"},
    "R52": {("contact", "opportunity"): "영업기회", ("opportunity", "contact"): "담당자"},
    "R53": {("contact", "activity"): "참석한 활동 기록", ("activity", "contact"): "참석한 담당자"},
    "R56": {("dept_opportunity", "solution"): "함께 제안할 솔루션", ("solution", "dept_opportunity"): "함께 제안할 본부 영업기회"},
    "R57": {("activity", "dept_opportunity"): "본부 영업기회", ("dept_opportunity", "activity"): "활동 기록"},
    "R58": {("dept_opportunity", "customer"): "고객", ("customer", "dept_opportunity"): "본부 영업기회"},
    "R59": {("contract", "customer"): "상대방(고객)", ("customer", "contract"): "계약 기록"},
    "R60": {("contract", "partner"): "상대방(파트너)", ("partner", "contract"): "계약 기록"},
    "R61": {("opportunity", "contract"): "관련 계약", ("contract", "opportunity"): "영업기회"},
    "R62": {("project", "contract"): "계약", ("contract", "project"): "프로젝트"},
    "R64": {("opportunity", "solution"): "수주한 솔루션", ("solution", "opportunity"): "이 솔루션을 수주한 영업기회"},
}.items():
    VIEW_LABELS.update(_vl(_key, _pairs))


@dataclass(frozen=True)
class Step:
    """경로의 한 걸음: 저장된 관계 `rel` 을 따라간다 (reverse 면 도착 쪽에서 출발 쪽으로). `to` 는 관계의 끝이 여럿일 때 도착 유형,
    `where` 는 도착한 기록의 속성이 같아야 한다는 조건 ((속성, 값) 묶음)."""
    rel: str
    reverse: bool = False
    to: str | None = None
    where: tuple[tuple[str, object], ...] = ()


def _f(rel, to=None, where=()):
    return Step(rel, False, to, tuple(where))


def _b(rel, to=None, where=()):
    return Step(rel, True, to, tuple(where))


@dataclass(frozen=True)
class Derived:
    """따라가서 얻는 관계. 저장하지 않고 경로로만 정의한다. `paths` 는 경로 후보들(합집합), 경로의 문자열 원소는 다른 Derived 키(펼쳐 넣는다)."""
    key: str
    label: str  # 출발한 대상의 눈으로 본 이름
    source: str
    target: str
    paths: tuple[tuple, ...]
    direct_note: str = ""  # 한 걸음짜리 경로로 닿았을 때 붙일 말
    minus: tuple[str, ...] = ()  # "A 빼기 B": 경로로 닿은 것에서, 같은 출발 기록이 다른 Derived 키들로 닿는 것을 뺀다 (차집합)


DERIVED: tuple[Derived, ...] = (
    Derived("D1", "이야기된 솔루션", "customer", "solution", ((_b("R5"), _f("R4")),)),
    Derived("D2", "제안된 솔루션", "customer", "solution", ((_b("R12"), _f("R14")), (_b("R34"), _f("R14")))),  # 여러 고객 제안에 붙인 고객도 제안한 곳이다
    Derived("D3", "솔루션이 들어간 제안 건", "partner", "proposal", ((_f("R1"), _b("R14")),)),
    Derived("D4", "솔루션이 닿은 고객", "partner", "customer", ((_f("R1"), "D7"),)),
    Derived("D5", "이야기된 프로젝트", "solution", "project", ((_b("R4"), _f("R6", "project")),)),
    Derived("D5b", "활동에서 이야기된 영업기회", "solution", "opportunity", ((_b("R4"), _f("R6", "opportunity")),)),
    Derived("D6", "남은 후속 조치", "customer", "follow_up", ((_b("R5"), _f("R8", where=(("done", False),))),)),
    Derived("D7", "관심을 보인 고객", "solution", "customer",
            ((_b("R4"), _f("R5")), (_b("R14"), _f("R12")), (_b("R14"), _f("R34")), (_b("R28"), _f("R27")))),
    Derived("D8", "따르는 프로젝트의 고객", "bm", "customer", ((_b("R31"), _b("R2")),)),
    Derived("D9", "니즈가 나온 활동 기록", "opportunity", "activity", ((_b("R26"), _b("R9")),)),
    Derived("D10", "같은 회사 고객의 프로젝트", "partner", "project", ((_f("R25"), _f("R2")),)),
    Derived("D11", "같은 회사 고객의 영업기회", "partner", "opportunity", ((_f("R25"), _b("R27")),)),
    Derived("D12", "같은 회사 고객에게 한 제안 건", "partner", "proposal", ((_f("R25"), _b("R12")),)),
    Derived("D13", "같은 회사 파트너가 공급하는 솔루션", "customer", "solution", ((_b("R25"), _f("R1")),)),
    # 이 고객과 이야기했거나(활동 기록 D1) 영업기회에서 검토했지만(R27→R28) 아직 제안 건에 들어가지 않은(D2) 솔루션: 만들 제안의 후보
    Derived("D14", "아직 제안하지 않은 솔루션", "customer", "solution", (("D1",), (_b("R27"), _f("R28"))), minus=("D2",)),
    # 프로젝트 화면: 이 프로젝트가 된 영업기회의 제안 건 (제안 건이 프로젝트에 직접 이어지지 않았어도 영업기회를 통해 보인다), 이 프로젝트의 활동 기록에서 이야기된 솔루션과 그 솔루션의 파트너
    Derived("D15", "영업기회의 제안 건", "project", "proposal", ((_b("R30"), _b("R29")),)),
    Derived("D16", "이야기된 솔루션", "project", "solution", ((_b("R6"), _f("R4")),)),
    Derived("D17", "이야기된 솔루션의 파트너", "project", "partner", (("D16", _b("R1")),)),
)
DERIVED_BY_KEY = {d.key: d for d in DERIVED}

# 화면이 이미 속성 줄·특수 구역으로 보여 주어 연결 목록에서 뺄 그룹 (유형 -> 관계 키 또는 "관계 키:도착 유형")
RELATED_EXCLUDE: dict[str, tuple[str, ...]] = {
    "solution": ("R1", "R3", "R19", "R21", "R22"),
    "partner": ("R25", "R21", "R22", "R51"),
    "customer": ("R25", "R21", "R22", "R50", "R5", "D1"),  # R5 는 고객관리의 접촉 이력 카드로 보인다 (app/contact_history.py). D1(이야기된 솔루션)은 왼쪽 D14 카드·제안 건과 겹친다 (UX 2026-12-02 F8)
    "project": ("R2", "R31"),
    "opportunity": ("R27", "R30", "R32", "R52"),
    "dept_opportunity": ("R56", "R58"),  # R56 은 상세 왼쪽 후보 카드, R58 고객은 검토 카드의 속성 줄로 보인다
    "contract": ("R59", "R60"),  # 상대방은 기본 정보 카드의 속성 줄로 보인다
    "contact": ("R50", "R51"),
    "customer_need": ("R9", "R10", "R26"),  # 고객니즈 상세의 기본 정보 줄(고객·나온 곳·영업기회)로 보인다
    "bm": (),
    "activity": ("R8", "R9", "R21", "R22", "R53"),
    "proposal": ("R12", "R13", "R29", "R34", "R35"),
    "strategy": ("R47",),
    "initiative": ("R41", "R48", "R49"),
}
@dataclass(frozen=True)
class MainGroup:
    """상세 화면의 왼쪽 내용 칸으로 올라오는 연결 그룹: 그 대상이 "무엇으로 이루어졌는지"를 보이는 저장된 관계들.
    `key` 는 related() 그룹 키("R27:opportunity", 따라가서 얻는 관계는 "D6"), `action` 은 카드 머리의 "+ …" 동작 (글, 주소: `{id}` 는 이 기록 번호),
    `show_empty` 가 참이면 비어 있어도 카드를 보여 "+ …" 동작을 건넨다."""
    key: str
    action: tuple[str, str] | None = None
    show_empty: bool = False
    item_action: tuple[str, str] | None = None  # 항목마다 붙는 동작 (글, 주소): `{id}` 는 이 기록 번호, `{item}` 은 항목 번호
    aside: bool = False  # 짧은 목록이라 옆 칸에 둔다 (4차 개선: 고객 상세 왼쪽 칸이 2,000px 가까이 길었다)


# 상세 화면 왼쪽 칸의 연결 카드 (순서대로). 카드 머리 동작 이름은 "+ <대상> 만들기" (6차 F11: 제목 줄 주 버튼과 같은 말) (글을 쓰는 활동 기록만 "+ 활동 기록 쓰기", 3차 비평 만들기 동사 규칙). 여기 든 그룹은 옆 칸 "연결된 것" 에서는 빠지고, 옆 칸에는 건너서 연결된 것만 남는다. 화면마다 손으로 조인하지 않는다.
MAIN_GROUPS: dict[str, tuple[MainGroup, ...]] = {
    "customer": (  # 지금 할 것(남은 후속 조치·영업기회)이 위 (UX 2026-12-02 F8)
        MainGroup("D6"),
        MainGroup("R27:opportunity", ("+ 영업기회 만들기", "/opportunities/new?customer_id={id}"), True, aside=True),
        MainGroup("R2:project", ("+ 프로젝트 만들기", "/projects/new?customer_id={id}"), True, aside=True),
        MainGroup("R12:proposal", ("+ 제안 만들기", "/proposals/new?customer_id={id}"), True, aside=True),
        MainGroup("R34:proposal", aside=True),
        MainGroup("D14", None, False, ("제안 만들기", "/proposals/new?customer_id={id}&solution_id={item}")),
        MainGroup("R10:customer_need", ("+ 고객 니즈 만들기", "/needs/new?customer_id={id}"), True),
    ),
    "partner": (
        MainGroup("R1:solution", ("+ 솔루션 만들기", "/solutions/new?partner_id={id}"), True),
        MainGroup("R7:activity", ("+ 활동 기록 쓰기", "/activities/new?partner_id={id}"), True),
    ),
    "project": (
        MainGroup("R13:proposal", ("+ 제안 만들기", "/proposals/new?customer_id={customer_id}&project_id={id}"), True),
        MainGroup("R6:activity", ("+ 활동 기록 쓰기", "/activities/new?project_id={id}"), True),
        MainGroup("R30:opportunity"),
        MainGroup("R62:contract", ("+ 계약 기록 만들기", "/contracts/new?project_id={id}"), aside=True),
        MainGroup("D15"),
        MainGroup("D16"),
        MainGroup("D17"),
    ),
    "bm": (
        MainGroup("R33:solution"),
        MainGroup("R31:project"),
        MainGroup("R32:opportunity"),
        MainGroup("R35:proposal"),
        MainGroup("R55:initiative"),
    ),
    "opportunity": (
        MainGroup("R6:activity", ("+ 활동 기록 쓰기", "/activities/new?opportunity_id={id}"), True),
        MainGroup("R26:customer_need", ("고객 니즈 고르기", "/opportunities/{id}/edit?open=links#links"), True),
        MainGroup("R28:solution"),
        MainGroup("R29:proposal", ("+ 제안 만들기", "/proposals/new?customer_id={customer_id}&opportunity_id={id}")),
        MainGroup("R61:contract", ("+ 계약 기록 만들기", "/contracts/new?opportunity_id={id}"), aside=True),
    ),
    "solution": (
        MainGroup("R14:proposal"),
        MainGroup("R4:activity", ("+ 활동 기록 쓰기", "/activities/new?solution_id={id}"), True),
    ),
    "strategy": (
        MainGroup("R41:initiative", ("+ 과제 만들기", "/initiatives/new?strategy_id={id}"), True),
    ),
    "initiative": (
        MainGroup("R55:bm", ("+ 신규 사업 기획", "/bm-lab/new?initiative_id={id}"), True),
        MainGroup("R42:solution"),
        MainGroup("R45:opportunity"),
        MainGroup("R44:customer"),
        MainGroup("R43:partner"),
        MainGroup("R46:project"),
    ),
}

# 연결 목록의 그룹 순서 (앞에 둘 그룹. 나머지는 관계 번호 순)
GROUP_ORDER: dict[str, tuple[str, ...]] = {
    "customer": ("R2", "R27", "R12", "R34", "R5", "R10"),
    "partner": ("R1", "R7"),
    "solution": ("R14", "R4", "R28", "R33"),
    "project": ("R13", "R6"),
    "opportunity": ("R26", "R28", "R29", "R6"),
    "bm": ("R33", "R31", "R32", "R35", "R55"),
    "activity": ("R4", "R5", "R6", "R7"),
    "initiative": ("R55", "R42", "R45", "R44", "R43", "R46"),
}

# 목록 화면의 `?<파라미터>=<번호>` 걸러 보기: (목록 유형, 파라미터) -> (기준 유형, 그룹 키). 연결 목록의 "모두 보기" 도 같은 표에서 만든다.
LIST_FILTERS: dict[tuple[str, str], tuple[str, str]] = {
    ("activity", "customer_id"): ("customer", "R5"),
    ("activity", "solution_id"): ("solution", "R4"),
    ("activity", "partner_id"): ("partner", "R7"),
    ("activity", "project_id"): ("project", "R6"),
    ("activity", "opportunity_id"): ("opportunity", "R6"),
    ("activity", "dept_opportunity_id"): ("dept_opportunity", "R57"),
    ("dept_opportunity", "solution_id"): ("solution", "R56"),
    ("proposal", "customer_id"): ("customer", "R12"),
    ("proposal", "solution_id"): ("solution", "R14"),
    ("proposal", "project_id"): ("project", "R13"),
    ("proposal", "opportunity_id"): ("opportunity", "R29"),
    ("proposal", "partner_id"): ("partner", "D3"),
    ("proposal", "member_customer_id"): ("customer", "R34"),
    ("proposal", "bm_id"): ("bm", "R35"),
    ("opportunity", "customer_id"): ("customer", "R27"),
    ("opportunity", "bm_id"): ("bm", "R32"),
    ("opportunity", "solution_id"): ("solution", "R28"),
    ("project", "customer_id"): ("customer", "R2"),
    ("project", "bm_id"): ("bm", "R31"),
    ("solution", "partner_id"): ("partner", "R1"),
    ("solution", "bm_id"): ("bm", "R33"),
    ("solution", "opportunity_id"): ("opportunity", "R28"),
    ("initiative", "strategy_id"): ("strategy", "R41"),
    ("initiative", "solution_id"): ("solution", "R42"),
    ("initiative", "partner_id"): ("partner", "R43"),
    ("initiative", "customer_id"): ("customer", "R44"),
    ("initiative", "opportunity_id"): ("opportunity", "R45"),
    ("initiative", "project_id"): ("project", "R46"),
    ("initiative", "bm_id"): ("bm", "R55"),
    ("customer_need", "customer_id"): ("customer", "R10"),
    ("contract", "customer_id"): ("customer", "R59"),
    ("contract", "partner_id"): ("partner", "R60"),
    ("contract", "opportunity_id"): ("opportunity", "R61"),
    ("contract", "project_id"): ("project", "R62"),
}

# 목록의 `?sort=` 정렬: 유형 -> ((코드, 이름), …). 첫 항목이 지금의 기본 순서이고 (`?sort` 가 없거나 틀리면 이것), 나머지는 고르는 순서다.
# 코드 뜻: name 이름(제목)순, recent 최근 고친 순, date 활동 일자순, active 최근 활동순 (표의 "최근 활동" 칸) (최근 것이 위). 표에 보이는 칸이 있는 정렬은 그 칸 머리에 방향 표시가 붙는다.
LIST_SORTS: dict[str, tuple[tuple[str, str], ...]] = {
    "solution": (("name", "이름순"), ("active", "최근 활동순"), ("recent", "최근 고친 순")),
    "customer": (("name", "이름순"), ("active", "최근 활동순"), ("quiet", "마지막 접촉 오래된 순"), ("recent", "최근 고친 순")),
    "partner": (("name", "이름순"), ("active", "최근 활동순"), ("recent", "최근 고친 순")),
    "project": (("name", "이름순"), ("active", "최근 활동순"), ("recent", "최근 고친 순")),
    "bm": (("name", "이름순"), ("recent", "최근 고친 순")),
    "opportunity": (("urgent", "급한 순"), ("recent", "최근 고친 순"), ("active", "최근 활동순"), ("amount", "금액순"), ("close", "결정될 날이 가까운 순"), ("name", "이름순")),
    "proposal": (("recent", "최근 고친 순"), ("name", "이름순")),
    "activity": (("date", "일자순"), ("recent", "최근 고친 순"), ("name", "제목순")),
    "strategy": (("recent", "최근 고친 순"), ("name", "제목순")),
    "initiative": (("recent", "최근 고친 순"), ("due", "기한순"), ("name", "제목순")),
    "dept_opportunity": (("amount", "금액 큰 순"), ("expected", "예상수주일 가까운 순"), ("recent", "최근 생긴 순")),
    "customer_need": (("created", "최신순"), ("customer", "고객 이름순"), ("recent", "최근 고친 순")),
    "contract": (("recent", "최근 고친 순"), ("name", "이름순")),
    "ai_thread": (("recent", "최근 대화순"), ("created", "만든 순")),  # 유형이 아니라 주소(SORT_PATHS)로 찾는다
}
SORT_PATHS = {"/ai/threads": "ai_thread"}  # 유형 목록이 아닌데 정렬이 있는 화면: 주소 -> LIST_SORTS 키

# 걸러 보기 파라미터가 아닌 "모두 보기" 목적지: (기준 유형, 그룹 키) -> 주소 ({id} 는 기준 기록 번호). 후속 조치 목록은 고객별로 모아 본다.
MORE_LINKS: dict[tuple[str, str], str] = {
    ("customer", "D6"): "/follow-ups?customer_id={id}",
}

# 목록의 "연결" 칸: 유형 -> [(보이는 이름, 관계 키 또는 따라가서 얻는 관계 키, 도착 유형)]. 건수는 relations.link_counts 가 쪽의 번호들만 묶어서 센다.
LIST_LINKS: dict[str, tuple[tuple[str, str, str], ...]] = {
    "solution": (("고객", "D7", "customer"), ("제안", "R14", "proposal"), ("영업기회", "R28", "opportunity")),
    "customer": (("프로젝트", "R2", "project"), ("제안", "R12", "proposal"), ("여러 고객 제안", "R34", "proposal")),  # 영업기회는 "진행 중 영업기회" 칸이 따로 보인다 (6차 F27)
    "partner": (("솔루션", "R1", "solution"),),
    "bm": (("솔루션", "R33", "solution"), ("프로젝트", "R31", "project"), ("영업기회", "R32", "opportunity"), ("여러 고객 제안", "R35", "proposal")),
    "project": (("제안", "R13", "proposal"), ("활동", "R6", "activity")),
    "opportunity": (("니즈", "R26", "customer_need"), ("제안", "R29", "proposal"), ("솔루션", "R28", "solution")),
    "activity": (("고객", "R5", "customer"), ("솔루션", "R4", "solution"), ("후속 조치", "R8", "follow_up")),
    "strategy": (("과제", "R41", "initiative"), ("자료", "R47", "workspace_file")),
    "initiative": (("신규 사업", "R55", "bm"), ("솔루션", "R42", "solution"), ("영업기회", "R45", "opportunity"), ("자료", "R48", "workspace_file")),
    "contract": (("영업기회", "R61", "opportunity"), ("프로젝트", "R62", "project")),
}
# 목록의 "최근 활동" 칸이 보는 관계 (연결된 활동 기록의 가장 늦은 일자). 여기 없는 유형은 "수정일" 을 보인다.
# 영업기회는 그 니즈가 나온 활동 기록(D9)도 만난 것으로 센다 (2027-01-01, `relations._last_met`).
LIST_LATEST_ACTIVITY: dict[str, str] = {"solution": "R4", "customer": "R5", "partner": "R7", "project": "R6", "opportunity": "R6"}

# ---- JSON·글에 든 관계의 해석기 ----
# (관계 키, 출발 유형, 도착 유형) -> 함수(db, 출발 번호들) -> [(출발 번호, 도착 번호, 덧붙임|None)]. 모델은 늦게 불러온다.
RESOLVERS: dict[tuple[str, str, str], object] = {}


def _resolver(rel, src, dst):
    def deco(fn):
        RESOLVERS[(rel, src, dst)] = fn
        return fn
    return deco


def _scan(db, model, column, ids, reverse):
    """JSON 번호 목록 열을 훑어 (담은 기록 번호, 가리키는 번호) 쌍을 만든다. 거꾸로는 모든 행을 훑는다 (행이 적은 표에서만 쓴다)."""
    from sqlalchemy import select

    out = []
    for row_id, values in db.execute(select(model.id, column)):
        if not isinstance(values, list):  # 옛·깨진 값 (목록이 아닌 것)은 건너뛴다
            continue
        for v in values:
            if isinstance(v, int) and not isinstance(v, bool):
                out.append((v, row_id) if reverse else (row_id, v))
    wanted = set(ids)
    return [pair for pair in out if pair[0] in wanted]


@_resolver("R15", "proposal", "solution")
def _r15_forward(db, ids):  # proposals.extra_solution_ids (JSON, 직접 추가한 후보)
    from app.models import Proposal

    return [(a, b, None) for a, b in _scan(db, Proposal, Proposal.extra_solution_ids, ids, False)]


@_resolver("R15", "solution", "proposal")
def _r15_reverse(db, ids):
    from app.models import Proposal

    return [(a, b, None) for a, b in _scan(db, Proposal, Proposal.extra_solution_ids, ids, True)]


def _suggestion_hits(db, report_ids=None):
    from sqlalchemy import select

    from app.models import ResearchReport

    stmt = select(ResearchReport.id, ResearchReport.suggestions)
    for rid, suggestions in db.execute(stmt):
        if report_ids is not None and rid not in report_ids:
            continue
        if not isinstance(suggestions, list):
            continue
        for n, sug in enumerate(suggestions):
            if not isinstance(sug, dict):
                continue
            sids = sug.get("solution_ids")
            if not isinstance(sids, list):
                continue
            title, kind = sug.get("title"), sug.get("kind")
            for sid in sids:
                if isinstance(sid, int) and not isinstance(sid, bool):
                    yield rid, sid, {"title": title if isinstance(title, str) and title else "(제목 없음)",
                                     "kind": kind if isinstance(kind, str) else "", "n": n}


@_resolver("R18", "research_report", "solution")
def _r18_forward(db, ids):  # research_reports.suggestions[].solution_ids (JSON)
    return [(rid, sid, meta) for rid, sid, meta in _suggestion_hits(db, set(ids))]


@_resolver("R18", "solution", "research_report")
def _r18_reverse(db, ids):
    wanted = set(ids)
    return [(sid, rid, meta) for rid, sid, meta in _suggestion_hits(db) if sid in wanted]


def _r21_pairs(db, ids, target_type, reverse):
    from sqlalchemy import select

    from app.models import IntakeFile

    stmt = select(IntakeFile.id, IntakeFile.target_id).where(IntakeFile.target_type == target_type, IntakeFile.target_id.is_not(None))
    pairs = [(fid, tid) for fid, tid in db.execute(stmt)]
    wanted = set(ids)
    if reverse:
        return [(tid, fid, None) for fid, tid in pairs if tid in wanted]
    return [(fid, tid, None) for fid, tid in pairs if fid in wanted]


for _t in ("activity", "solution", "partner", "customer"):  # intake_files.target_type/target_id (글: 종류+번호)
    RESOLVERS[("R21", "intake_file", _t)] = (lambda db, ids, _t=_t: _r21_pairs(db, ids, _t, False))
    RESOLVERS[(("R21"), _t, "intake_file")] = (lambda db, ids, _t=_t: _r21_pairs(db, ids, _t, True))
# 해석기가 JSON·글 기반임을 표시한다 (화면과 문서가 "글에서 찾음" 으로 구분한다)
JSON_BACKED = {"R15", "R18", "R21"}


def related(db, obj, *, viewer=None, exclude=None, limit: int = 10):
    """`obj` 에서 연결된 것을 그룹별로: 저장된 관계(양방향) 다음에 따라가서 얻는 관계. app/relations.py 가 따라간다."""
    from app import relations

    return relations.related(db, obj, viewer=viewer, exclude=exclude, limit=limit)


def path_query(db, start, keys):
    """(앱 코드에서 부르는 곳은 없다. 문서의 확인 질문(`docs/ontology.md`)과 테스트가 이 함수로 따라가기를 검증한다.)
    `start` 에서 관계 키들(예: ["R1", "R14", "R12"], 끝 유형은 "R6:project", 따라가서 얻는 관계는 "D7")을 차례로 따라가 닿은 기록들."""
    from app import relations

    return relations.path_query(db, start, keys)


# ======================================================================================
# 규칙
# ======================================================================================


def proposal_candidate_rule_text() -> str:
    """제안 후보 규칙 설명 (화면·프롬프트가 같은 말을 쓴다)."""
    return f"{STAGES[STAGE_HOLD]} 단계를 뺀 모든 솔루션과, 제안 건에 직접 더한 솔루션"


# ---- 영업기회·BM 행위 조건 (조건 코드는 app/opportunities.py, 화면 안내 글은 여기 한 곳) ----
AI_ONLY_CHECKS = ("Claude CLI",)  # 관리 › 시스템: AI가 꺼진 날에는 "확인할 것" 에 세지 않는 점검 (8차 비평 F10)

OPPORTUNITY_RULES = {
    "bundle": "묶을 수 있는 니즈: 이 영업기회의 고객에 연결된 니즈 중 아직 다른 영업기회에 묶이지 않은 것",
    "unlinked_note": "고객에 연결되지 않은 니즈는 활동 기록에서 고객 이름을 등록된 이름으로 고치면 여기에 나와요",
    "convert": "프로젝트 만들기: 수주 단계이고 아직 프로젝트가 없을 때 한 번만. 같은 고객의 기존 프로젝트를 이을 수도 있어요",
    "delete": "지우면 묶은 니즈는 풀리고(니즈는 남아요) 제안 건의 연결은 비워져요. 프로젝트는 지워지지 않아요",
    "bm_delete": "프로젝트·영업기회가 따르거나 여러 고객 제안 건이 신규 사업으로 삼은 사업 모델은 지울 수 없어요",
}


REPORT_PLAN_LINK_EFFECT = "업무 보고 계획 항목의 연결이 비워져요 (항목 글은 남아요)."
# ---- 삭제 확인 화면의 "지우면 이렇게 돼요" (각 삭제 라우터의 규칙을 그대로 옮겨 적은 것. 확인 화면 `routers/confirm.py` 가 읽는다) ----
DELETE_KEEPS_BACKUP = ("solution", "solution_file", "strategy", "initiative", "workspace_file")  # 자료 원본·뽑아 둔 글이 백업에 남는 기간도 알리는 대상 (`backup.left_note`, 보안팀 의견 2026-12-30)
TEAM_CHAT_EFFECT = "이 기록에 팀 대화가 있으면 모든 팀 것이 함께 지워져요."  # 대화가 있든 없든 늘 같은 글 (다른 팀 대화가 있다는 것이 드러나지 않게, 보안팀 권고 2026-12-31). `app/impact.py` 가 확인 화면·목록·되묻기에 붙인다
DELETE_EFFECTS: dict[str, tuple[str, ...]] = {
    "solution": ("올린 자료 파일과 뽑아 둔 글, 지식 사본, 준비 단계 이력이 함께 지워져요.",
                 "이 솔루션이 적힌 활동 기록·사업 모델·영업기회·제안 건의 연결이 풀려요 (그 기록들은 남아요)."),
    "partner": ("이 파트너의 솔루션은 남고 파트너 칸만 비워져요.",
                "같은 회사로 이은 고객 연결이 풀려요 (고객 기록은 남아요).",
                "활동 기록과의 연결이 풀려요."),
    "customer": ("고객 니즈 줄은 남고 고객 연결만 풀려요 (적힌 고객 이름은 그대로).",
                 "여러 고객 제안 건에 붙은 것이 빠져요 (제안 건은 남아요).",
                 "같은 회사로 이은 파트너 연결이 풀려요 (파트너 기록은 남아요).",
                 REPORT_PLAN_LINK_EFFECT),
    "project": ("이어진 영업기회는 남고 프로젝트 연결만 비워져요.", "활동 기록과의 연결이 풀려요 (활동 기록은 남아요).", REPORT_PLAN_LINK_EFFECT),
    "contract": ("받은 계약서·검토 의견·요청 자료·첨부·이력이 함께 지워져요.", "영업기회·프로젝트와의 연결이 풀려요 (그 기록들은 남아요).",
                 "이 계약을 원 계약으로 가리키던 변경 계약은 남고 원 계약 칸만 비워져요."),
    "bm": ("솔루션과의 연결이 풀려요 (솔루션은 남아요).", "변경 이력(구분·개발 단계·운영 상태)이 함께 지워져요."),
    "customer_need": ("이 니즈 한 줄과 상태 이력이 지워져요. 묶여 있던 영업기회에서도 빠져요 (영업기회는 남아요).",
                      "나온 활동 기록과 고객 기록은 그대로예요."),
    "opportunity": (OPPORTUNITY_RULES["delete"] + ".", REPORT_PLAN_LINK_EFFECT),
    "activity": ("고객 니즈는 손대지 않은 줄(새 니즈·메모 없음·영업기회 없음)만 지워지고, 나머지는 나온 곳만 비워져 고객니즈 목록에 남아요.",
                 "연결된 솔루션·고객·파트너·프로젝트는 남아요.",
                 "이 기록을 만든 올린 원본 파일은 남아요."),
    "proposal": ("대화·방향·구성안과 만든 제안서 파일이 함께 지워져요.", "대상 고객(보낼 고객)·신규 사업(사업 모델)·솔루션 기록은 남아요."),
    "solution_file": ("올린 자료 파일과 뽑아 둔 글이 지워지고 지식 사본에서도 빠져요.", "솔루션 기록은 남아요."),
    "dept_suggestion": ("AI 추천 초안에서 이 항목을 빼요.", "이미 고른 솔루션은 그대로이고, AI 추천을 다시 받으면 또 나올 수 있어요."),
    "intake_discard": ("정리안은 버려지고 저장되지 않아요 (아무 기록도 만들어지지 않아요).", "올린 원본 파일은 남아요."),
    "research_run": ("이 조사의 보고서(동향·제안)가 모두 지워져요.", "담은 리서치 자료는 내용과 출처까지 그대로 남아요."),
    "solution_field": ("이 분야는 목록에서 사라져요 (쓰는 솔루션이 없을 때만 지울 수 있어요).",),
    "research_topic": ("이 주제는 체크한 모든 분야에서 다음 조사부터 빠져요. 이미 끝난 조사 결과는 남아요.",),
    "contact": ("이 담당자와 이어진 영업기회의 연결만 풀려요 (영업기회는 남아요).",),
    "team": ("이 팀 사람은 \"팀 없음\" 이 돼요 (계정은 그대로예요).", "영업기회와 담당은 그대로예요.", "이 팀의 팀 대화와 거기서 만든 후속 조치는 아무에게도 보이지 않게 돼요."),
    "outline_slide": ("이 슬라이드의 내용이 지워져요.", "이미 만든 제안서 파일은 그대로이고, 다시 만들 때 반영돼요."),
    "strategy": ("이 방향의 과제는 남고 \"사업 방향\" 칸만 비워져요.", "올린 자료 파일과 뽑아 둔 글, 대화가 함께 지워져요."),
    "initiative": ("올린 자료 파일과 뽑아 둔 글, 대화가 함께 지워져요.", "연결된 솔루션·파트너·고객·영업기회·프로젝트는 남아요."),
    "team_chat_message": ("이 글이 우리 팀 모두의 화면에서 사라져요. 되돌릴 수 없어요.",),
    "cowork_thread": ("이 대화의 메시지와 AI 제안이 함께 지워져요.", "이미 반영한 제안으로 바뀐 기록 값과 변경 이력은 그대로예요."),
    "workspace_file": ("올린 자료 파일과 뽑아 둔 글이 지워지고 지식 사본에서도 빠져요.", "사업 방향·과제 기록은 남아요."),
    "report": ("이 보고의 계획 항목·계획 대화와 만든 보고서 파일이 함께 지워져요.",
               "이 보고가 점검한 지난 계획 항목은 남고 점검한 보고 표시만 비워져요.",
               "이 보고의 계획에서 다음 보고로 넘어간 줄은 남고 \"지난 계획\" 표시만 비워져요.",
               "활동 기록·고객·영업기회 같은 팀 기록은 그대로예요."),
}


# 지우기 확인 화면의 "연결이 끊겨요" 건수: 유형 -> (끊기는 연결 [(보이는 이름, 관계 키, 도착 유형)], 함께 지워지는 줄 [(이름, 관계 키, 도착 유형)],
# 제안 건 안에 들어 있는 경우의 문장 [(관계 키, 문장 틀 "{n}")]). 건수는 relations.link_counts 로 센다 (지우는 규칙은 바꾸지 않고 알려 주기만 한다).
DELETE_IMPACT: dict[str, dict] = {
    "solution": {"cut": (("영업기회", "R28", "opportunity"), ("사업 모델", "R33", "bm"), ("활동 기록", "R4", "activity")),
                 "gone": (("자료 파일", "R3", "solution_file"),),  # 목록에서도 지우므로 함께 지워지는 파일 수를 알린다 (2026-12-23)
                 "inside": (("R14", "제안 건 {n}건의 방향에 이 솔루션이 들어 있어요."),)},
    "partner": {"cut": (("솔루션의 파트너 칸", "R1", "solution"), ("활동 기록", "R7", "activity"), ("같은 회사 고객", "R25", "customer")),
                "gone": (("담당자", "R51", "contact"),)},  # 담당자도 건수로 (베타 점검 2026-11-27: "영향이 없어요" 뒤에 "담당자가 함께 지워져요"가 나왔다)
    "customer": {"cut": (("활동 기록", "R5", "activity"), ("고객 니즈", "R10", "customer_need"), ("같은 회사 파트너", "R25", "partner"),
                         ("여러 고객 제안 건", "R34", "proposal"), ("업무 보고 계획 항목", "R38", "report_item")),
                 "gone": (("담당자", "R50", "contact"),)},
    "project": {"cut": (("영업기회", "R30", "opportunity"), ("활동 기록", "R6", "activity"), ("제안 건", "R13", "proposal"), ("사업 모델", "R31", "bm"), ("업무 보고 계획 항목", "R40", "report_item"))},
    "bm": {"cut": (("솔루션", "R33", "solution"), ("프로젝트", "R31", "project"), ("영업기회", "R32", "opportunity"), ("과제", "R55", "initiative"))},
    "opportunity": {"cut": (("고객 니즈", "R26", "customer_need"), ("제안 건", "R29", "proposal"), ("프로젝트", "R30", "project"),
                            ("활동 기록", "R6", "activity"), ("솔루션", "R28", "solution"), ("사업 모델", "R32", "bm"), ("업무 보고 계획 항목", "R39", "report_item"))},
    "activity": {"cut": (("솔루션", "R4", "solution"), ("고객", "R5", "customer"), ("파트너", "R7", "partner"), ("프로젝트", "R6", "project"), ("영업기회", "R6", "opportunity"),
                         ("고객 니즈 (손댄 줄은 남음)", "R9", "customer_need")),
                 "gone": (("후속 조치", "R8", "follow_up"),)},
    "strategy": {"cut": (("과제", "R41", "initiative"),), "gone": (("자료", "R47", "workspace_file"),)},
    "initiative": {"cut": (("솔루션", "R42", "solution"), ("파트너", "R43", "partner"), ("고객", "R44", "customer"), ("영업기회", "R45", "opportunity"),
                           ("프로젝트", "R46", "project"), ("신규 사업", "R55", "bm")), "gone": (("자료", "R48", "workspace_file"),)},
    "contract": {"cut": (("영업기회", "R61", "opportunity"), ("프로젝트", "R62", "project"))},
    "proposal": {"cut": (("고객", "R12", "customer"), ("보낼 고객", "R34", "customer"), ("프로젝트", "R13", "project"), ("영업기회", "R29", "opportunity"),
                         ("신규 사업(사업 모델)", "R35", "bm"), ("솔루션", "R14", "solution"))},
}


# 업무 보고 계획 대화의 예시 질문 (입력칸 옆 칩, 누르면 그 글을 보낸다)
REPORT_CHAT_STARTERS: tuple[str, ...] = ("우선순위 3개만 남기면?", "담당자별로 고르게 나눠 줘")

# 제안 대화 입력칸 위의 시작 질문 (아직 이 방향의 대화가 없을 때만 화면에 칩으로 나온다)
PROPOSAL_CHAT_STARTERS: tuple[str, ...] = (
    "예산을 절반으로 줄이면 어떻게 구성할까요?",
    "1단계에 꼭 넣어야 할 범위만 남겨 주세요",
    "이 고객이 가장 걱정할 점과 답변을 정리해 주세요",
    "경쟁 방식과 비교한 강점을 알려 주세요",
    "도입 일정을 단계별로 제안해 주세요",
)


# 연결을 이르는 말 (화면의 "이야기된 / 검토한 / 제안된" 이름이 같은 뜻으로 쓰이도록 도움말이 풀어 준다)
RELATION_WORDS: tuple[tuple[str, str], ...] = (
    ("이야기된", "활동 기록(미팅·통화 메모)에서 언급된 것이에요."),
    ("검토한", "영업기회에서 고객 니즈에 맞춰 검토한 것이에요."),
    ("제안된", "제안 건의 방향에 들어가 고객에게 제안되는 것이에요 (제안 건 화면에서는 \"이 방향의 솔루션\"으로 보여요)."),
)


# 도움말 화면(`/help`)의 용어 풀이: 대상 유형 코드 순서. 이름·뜻은 위 유형 정의(label·description)에서 읽는다 (여기에 다시 적지 않는다).
HELP_GLOSSARY: tuple[str, ...] = ("strategy", "initiative", "solution", "partner", "customer", "opportunity", "dept_opportunity", "project", "bm", "activity", "customer_need",
                                  "follow_up", "proposal", "intake", "solution_file")


# 구성안 슬라이드 편집 폼의 칸 이름 (충돌 안내가 어느 칸이 다른지 보일 때 쓴다: 장 종류·제목·핵심 메시지·출처는 위 속성 이름표 그대로)
SLIDE_FORM_LABELS = {
    **TYPES["slide"].props,
    "subtitle": "부제", "bullets": "글머리", "left_title": "왼쪽 제목", "left": "왼쪽 내용", "right_title": "오른쪽 제목", "right": "오른쪽 내용",
    "columns": "표의 열", "rows": "표의 줄", "steps": "단계", "needs_check": "확인할 점",
    "kpis": "핵심 수치", "chart_type": "그래프 종류", "chart_data": "그래프 값", "unit": "단위", "note": "덧붙이는 말",
    "diagram_type": "도식 종류", "nodes": "도식 항목", "center": "가운데 이름", "axis_x": "가로축", "axis_y": "세로축",
    "cover_art": "표지 그림", "cover_facts": "핵심 세 마디",
    "remains": "남는 문제", "decide": "정할 것", "how": "정하는 방법", "step_tasks": "단계별 하는 일", "step_outputs": "단계별 결과물",
    "aux_kpis": "보조 숫자 띠", "aux_chart_type": "보조 그래프 종류", "aux_chart_data": "보조 그래프 값", "aux_unit": "보조 그래프 단위", "aux_note": "보조 그래프 기준",
    "ev_chart_title": "그래프 제목", "ev_list_title": "목록 제목", "ev_list": "오른쪽 목록", "ev_sides": "두 구간", "summary_rows": "요약 항목", "best_column": "추천 열",
    "section": "섹션", "icons": "아이콘", **{f"variant_{k}": "모양" for k in ("bullets", "two_column", "table", "steps", "kpi", "diagram")},
}
# 장 모양 (제안서 스킬 3): 종류마다 기본("")과 고를 수 있는 모양. 빈 값은 지금 모양(기본)이다. 한도를 넘으면 그릴 때 기본 모양으로 돌아간다 (`deck.paginate`).
SLIDE_VARIANTS: dict[str, dict[str, str]] = {
    "bullets": {"": "번호 카드 (기본)", "icon_cards": "아이콘 카드", "summary_flow": "핵심 요약 흐름 (과제→제안→효과)",
                "chart_reasons": "숫자와 까닭 (그래프 + 까닭 카드)", "split_causes": "경계와 원인 (두 구간 + 원인 카드)"},
    "two_column": {"": "두 카드 (기본)", "risk_cards": "위험과 대응 카드"},
    "table": {"": "표 (기본)", "comparison": "비교표 (✓·✗, 둘째 열 강조)", "cause_method": "원인과 방법 짝 (원인 → 방법 → 얻는 것)"},
    "steps": {"": "단계 카드 (기본)", "roadmap": "로드맵 화살표", "steps_evidence": "단계와 근거 (단계 + 그래프 + 목록)"},
    "kpi": {"": "숫자 카드 (기본)", "hex": "육각 배지"},
    "diagram": {"": "기본", "ring": "해결 링 (중심과 주변 4개)"},
    "closing": {"dark": "짙은 마무리"},
}
SLIDE_VARIANT_HELP = {
    "icon_cards": "항목 3~5개, 한 줄에 `이름: 설명`, 아이콘 줄과 순서를 맞춰요. 항목마다 남는 문제, 카드 아래 숫자 띠나 그래프를 더할 수 있어요",
    "summary_flow": "정확히 3줄 (`과제: …`, `제안: …`, `효과: …`), 카드 안 항목은 요약 항목 칸, 아래 숫자 띠는 표지 핵심 세 마디",
    "risk_cards": "왼쪽에 위험 이름, 오른쪽에 같은 순서로 대응 (2~4쌍). 정할 것과 정하는 방법을 더할 수 있어요",
    "comparison": "열 3~4개(첫 열 항목, 둘째 열 우리 제안), 칸에 ✓·✗ 또는 짧은 값, 행 2~7개",
    "roadmap": "단계 3~5개, 아이콘 줄과 순서를 맞춰요. 단계마다 하는 일 2개와 결과물을 더할 수 있어요",
    "hex": "핵심 수치 2~4개, 아이콘 줄과 순서를 맞춰요. 배지 아래 그래프를 더할 수 있어요",
    "ring": "도식 종류가 중심과 주변(hub)이고 항목이 정확히 4개일 때",
    "chart_reasons": "까닭 2~4개를 `이름: 설명` 으로 쓰고, 왼쪽 그래프는 아래 보조 칸에 넣어요. 그래프 아래 숫자는 2개까지예요",
    "split_causes": "원인 2~4개를 `이름: 설명` 으로 쓰고 남는 문제를 짝지어요. 앞뒤를 가르는 두 구간은 아래 보조 칸에 2줄로 써요 (없어도 돼요)",
    "cause_method": "열 3개(원인, 도입 방법, 얻는 것), 줄 2~5개. 가운데 칸은 `방법 이름: 설명` 으로 쓰고 아이콘 줄과 순서를 맞춰요",
    "steps_evidence": "단계 3~5개, 아래 보조 칸에 그래프와 오른쪽 목록 2~4개를 넣어요. 아이콘은 단계 다음에 목록 순서로 써요",
}
# 근거를 함께 보이는 모양의 칸 (2026-12-31): 폼 칸 이름 -> 구성안 키. 새 키를 만들지 않고 다른 장이 쓰던 칸을 그 모양에서 다시 쓴다
EVIDENCE_VARIANTS = ("chart_reasons", "split_causes", "cause_method", "steps_evidence")
EVIDENCE_FIELDS = {"ev_chart_title": "left_title", "ev_list_title": "right_title", "ev_list": "right", "ev_sides": "nodes"}
DEFAULT_SECTIONS = ("과제", "제안", "실행", "효과", "왜 우리인가")
SUMMARY_SECTION = "핵심 요약"
# 충돌 비교에서 값을 코드 이름으로 바꿀 칸: (대상 유형, 칸) -> 코드 목록
CONFLICT_CODE_FIELDS = {("solution", "stage"): "stage", ("opportunity", "stage"): "opportunity_stage", ("activity", "kind"): "activity_kind",
                        ("customer_need", "status"): "need_status"}  # 니즈 상태: 충돌 화면에 코드("reviewing") 대신 이름 (베타 점검 2026-11-27)
