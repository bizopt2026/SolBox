"""결과 알림 (한 곳): 저장·삭제·단계 변경 같은 POST 가 끝나면 다음 화면 맨 위에 보이는 한 줄.
라우터는 `redirect(주소, 코드)` 로 돌려보내기만 하고, 화면은 `main.render` 가 `?notice=<코드>` 를 이 표에서 찾아 그린다.
- 글은 여기 표에만 있다 (한국어). 주소로 오는 것은 코드뿐이라 사용자가 쓴 글은 비치지 않고, 모르는 코드는 무시한다.
- 값이 붙는 코드는 `종류.값` (예: `stage.tapping`): 값은 온톨로지의 코드 목록에 있을 때만 이름으로 바뀐다 (없으면 무시).
- 오류 색의 알림(`error`)은 같은 표에서 `tone` 만 다르다.
- 알림은 한 번만 보인다 (스크립트 없이): 돌려보내는 주소에 짧은 시각 표시 `&nt=<초>` 를 함께 붙이고, 화면은 30초 안의 표시가 있을 때만 알림을 그린다.
  옛 주소(북마크·히스토리)를 다시 열면 일어나지 않은 일의 알림이 뜨지 않는다. 비밀이 필요 없다: 알림은 해로울 것 없는 글이고, 틀린 표시는 알림을 못 보게 할 뿐이다."""
from __future__ import annotations

import time
from datetime import date
from typing import Callable, NamedTuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi.responses import RedirectResponse

PARAM = "notice"
STAMP_PARAM = "nt"
TTL_S = 30  # 알림이 붙은 주소가 이만큼 지나면 알림을 그리지 않는다
SKEW_S = 5  # 서버 시계가 조금 어긋나도 받아 주는 폭


class Notice(NamedTuple):
    tone: str  # "ok" 성공 / "warn" 주의 / "error" 막힘
    text: str


def _year(v: str) -> bool:
    return v.isascii() and v.isdecimal() and len(v) == 4


def _ro(word: str) -> str:
    """"'(단계 이름)'으로" / "'(단계 이름)'로": 받침이 있으면 으로, 없거나 ㄹ 받침이면 로."""
    last = word[-1:] if word else ""
    if "가" <= last <= "힣":
        final = (ord(last) - 0xAC00) % 28
        return "로" if final in (0, 8) else "으로"
    return "으로"


def _activity_created(value: str, where: str = "은 홈에 보여요.") -> Notice | None:
    """활동 기록을 저장한 뒤 (모양 규칙 7-9 다의 4): 내가 맡은 할 일이 몇 건이고 어디에서 보는지(`where`: 홈에 보이지 않으면 후속 조치)와, 고른 영업기회에 이은 니즈. 값 = 내 할 일 수.니즈 수(.이은 니즈 수)."""
    parts = value.split(".")
    if len(parts) not in (2, 3) or not all(p.isascii() and p.isdecimal() and len(p) <= 4 for p in parts):
        return None
    todo = f" 할 일 {int(parts[0])}건{where}" if int(parts[0]) else ""
    joined = f" 니즈 {int(parts[2])}건은 고른 영업기회에 붙였어요." if len(parts) == 3 and int(parts[2]) else ""  # 저장한 것과 이은 것을 한 알림에서 말한다
    return Notice("ok", "기록을 저장했어요." + todo + joined)


WON_SAVED = "수주는 저장됐어요. 계약서는 나중에 올려도 돼요."  # 수주로 바꾼 뒤: 덜 끝난 것처럼 보이지 않게 저장됐다는 말을 먼저 (처음 쓰는 사람 시험 2027-01-01)
WON_SAVED_PROJECT = WON_SAVED.replace("저장됐어요. ", "저장됐어요. 프로젝트도 만들었어요. ")
NOTICES: dict[str, Notice] = {c: Notice(t, m) for c, (t, m) in {
    # 만들기·고치기·지우기
    "created": ("ok", "만들었어요."),
    "stage_kept": ("warn", "되돌리지 않았어요. 단계를 바꾼 뒤에 메모나 결재일, 금액이 바뀌었어요. 그래도 바꾸려면 단계를 직접 골라 주세요."),
    "stage_moved": ("warn", "그 사이 단계가 바뀌어 옮기지 않았어요. 지금 단계를 보고 다시 골라 주세요."),
    "thingz_disconnected": ("ok", "띵즈 연결을 끊었어요. 띵즈가 더는 메모를 보낼 수 없어요."),
    # 사업기획 (2026-11-27)
    "bm_ideas_started": ("ok", "사업 모델 안을 만들기 시작했어요. 보통 1분 안에 끝나요."),
    "bm_ideas_ai_off": ("warn", "만들었어요. AI가 꺼져 있어 초안은 만들지 않았어요. AI가 켜진 뒤 \"AI 초안 받기\"를 눌러 주세요."),
    "bm_idea_applied": ("ok", "안을 골랐어요. 내용이 맞는지 보고 필요하면 고쳐요."),
    "bm_launched": ("ok", "사업 모델로 옮겼어요. 이제 사업 모델 메뉴에서 영업에 쓰고 운영 현황을 볼 수 있어요."),
    "saved": ("ok", "저장했어요."),
    "bid_starred": ("ok", "별표를 달았어요. 별표 보기에서 모아 볼 수 있어요."),
    "bid_unstarred": ("ok", "별표를 뺐어요."),
    "bid_plan_starred": ("ok", "별표를 달았어요. 이 계획이 공고되면 홈에 알려 드려요."),
    "bid_refresh_started": ("ok", "조달청에서 공고를 받기 시작했어요. 잠시 뒤 입찰 공고 목록에서 결과를 볼 수 있어요."),
    "bid_refresh_running": ("warn", "이미 공고를 받는 중이에요."),
    "bid_cand_started": ("ok", "파트너 후보를 찾기 시작했어요. 조달청 낙찰 결과를 모으는 데 잠시 걸려요."),
    "bid_cand_running": ("warn", "이미 이 공고의 파트너 후보를 찾는 중이에요."),
    "bid_cand_quota": ("warn", "오늘 조회 한도에 가까워 내일 다시 찾아 주세요."),
    "bid_cand_no_key": ("warn", "조달청 인증키가 없어 찾을 수 없어요. 관리자가 입찰 공고 설정에서 인증키를 넣어야 해요."),
    "bid_partner_created": ("ok", "파트너로 만들었어요. 파트너 메뉴에서 연락처와 소개를 채워 주세요."),
    "bid_partner_exists": ("ok", "이미 등록된 파트너사예요. 새로 만들지 않았어요."),
    "bid_partner_gone": ("warn", "그 후보를 찾지 못했어요. 후보를 다시 찾은 뒤 만들어 주세요."),
    "deleted_text_left": ("warn", "지웠지만 자료에서 뽑아 둔 글은 파일이 잠겨 있어 아직 남아 있어요. 솔박스를 다시 시작하면 지워요."),
    "deleted_files_left": ("warn", "지웠지만 올린 원본 파일 일부가 솔박스 PC에 아직 남아 있어요. 열려 있는 파일을 닫고 솔박스를 다시 시작하면 지워요."),
    "chat_sent": ("ok", "팀 대화에 글을 남겼어요."),
    "chat_deleted": ("ok", "내 글을 지웠어요."),
    "chat_all_read": ("ok", "나를 부른 글을 모두 읽은 것으로 했어요."),
    "chat_task": ("ok", "할 일로 만들었어요. 우리 팀만 봐요."),
    "deleted": ("ok", "지웠어요. 지운 내용은 내 정보 › 내가 지운 기록에서 볼 수 있어요."),
    # SAP 계정 (2026-12-23, app/sap_account.py)
    "sap_saved": ("ok", "SAP 계정을 저장했어요. 다음 SAP 받기부터 써요."),
    "sap_saved_cleared": ("ok", "SAP 계정을 저장하고, 설정 파일에 있던 비밀번호는 비웠어요."),
    "sap_saved_file_left": ("warn", "SAP 계정은 저장했지만 설정 파일(sap-config.ini)의 비밀번호를 비우지 못했어요. 메모장으로 열어 PASSWD= 뒤를 지워 주세요."),
    "sap_file_cleared": ("ok", "설정 파일에 있던 비밀번호를 비웠어요. 저장한 SAP 계정은 그대로예요."),
    "sap_cleared": ("ok", "저장한 SAP 계정을 지웠어요. SAP 받기는 미리 로그인해 둔 SAP 창을 써요."),
    "sap_nothing_saved": ("warn", "저장된 SAP 계정이 없어요."),
    "sap_nothing_to_move": ("warn", "설정 파일에 옮길 비밀번호가 없어요."),
    "sap_bad_input": ("error", "저장하지 않았어요. SAP 아이디와 비밀번호를 40자 안으로 모두 넣어 주세요."),
    "sap_not_here": ("error", "저장하지 않았어요. 솔박스가 도는 PC에서 이 화면을 열어야 해요."),
    "sap_not_windows": ("error", "Windows PC에서 돌 때만 저장할 수 있어요."),
    "sap_store_failed": ("error", "Windows 자격 증명 관리자를 쓰지 못했어요. 솔박스를 로그온한 계정으로 다시 켠 뒤 해 보고, 안 되면 PowerShell에서 .\\scripts\\sap_account.ps1 -Save 를 실행해 주세요."),
    # 연결·자료
    "same_company": ("ok", "같은 회사로 연결했어요."),
    "needs_joined_none": ("warn", "이을 고객 니즈가 없어요. 이미 이었거나 이름이 바뀌었을 수 있어요."),
    "contacts_split": ("ok", "연락처 메모를 담당자로 나눴어요. 연락처 메모는 그대로 남아 있어요."),
    "contact_suggestion_applied": ("ok", "담당자 정보에 반영했어요."),
    "contact_suggestion_new": ("ok", "새 담당자로 만들었어요."),
    "contact_suggestion_dismissed": ("ok", "제안을 무시했어요."),
    "contact_suggestion_changed": ("warn", "그사이 담당자 정보가 바뀌어 반영하지 않았어요."),
    "contact_suggestion_done": ("warn", "이미 처리된 제안이에요."),
    "contacts_cleanup": ("ok", "연락처 메모의 확실한 줄을 담당자로 옮겼어요. 남은 줄은 회사 화면에서 나눌 수 있어요."),
    "contacts_cleanup_none": ("warn", "옮길 줄이 없어요."),
    "contacts_split_none": ("warn", "넣은 담당자가 없어요. 이름이 있고 아직 없는 줄만 넣을 수 있어요."),
    "merged": ("ok", "두 기록을 하나로 합쳤어요. 합치기 전 백업을 만들어 두었고, 사라진 이름은 아래 '다른 이름' 에 남았어요."),
    "merge_gone": ("warn", "합칠 기록 중 하나가 이미 없어요. 다른 사람이 먼저 합쳤거나 지웠을 수 있어요. 아무것도 바꾸지 않았어요."),
    "dup_dismissed": ("ok", "다른 회사로 표시했어요. 이 쌍은 더 이상 후보로 보이지 않아요 (아래 '다른 회사로 표시한 쌍' 에서 되돌릴 수 있어요)."),
    "dup_undismissed": ("ok", "다시 후보로 볼 수 있게 되돌렸어요."),
    "dup_ai_started": ("ok", "AI 확인을 시작했어요. 이름 목록만 보내며, 끝나면 후보에 'AI' 로 표시되어 나와요."),
    "files_uploaded": ("ok", "자료를 올렸어요."),
    "file_kind": ("ok", "자료 종류를 바꿨어요."),
    "file_deleted": ("ok", "자료를 지웠어요."),
    "file_deleted_locked": ("warn", "자료는 지웠지만 뽑아 둔 글은 파일이 잠겨 있어 아직 남아 있어요. 솔박스를 다시 시작하면 지워요."),
    "file_deleted_unknown": ("warn", "자료는 지웠지만 뽑아 둔 글이 일부 남아 있을 수 있어요. 솔박스 PC에서 이 자료가 있던 폴더의 '자료글'로 시작하는 파일을 확인해 주세요."),
    "linked_project": ("ok", "기존 프로젝트에 연결했어요."),
    # 본부 영업기회
    "dept_candidate_added": ("ok", "함께 제안할 솔루션을 골랐어요. 다음은 영업기회 만들기예요."),
    "dept_candidate_removed": ("ok", "솔루션을 뺐어요. \"직접 고르기\"에서 다시 고를 수 있어요."),
    "dept_customer_linked": ("ok", "고객과 이었어요."),
    "dept_ai_started": ("ok", "AI가 함께 제안할 것을 찾기 시작했어요. 보통 1분 안에 끝나고, 결과는 건마다 '함께 제안할 것'에 보여요."),
    "dept_ai_none": ("warn", "AI 추천을 받을 건이 없어요 (영업중·미검토·후보 없음·AI 초안 없음인 건이 대상이에요)."),
    "dept_suggestion_applied": ("ok", "함께 제안할 솔루션을 골랐어요. 다음은 영업기회 만들기예요."),
    "dept_point_applied": ("ok", "근거 자료를 이 건에 붙였어요. 권할 말도 함께 남겼어요."),
    "dept_suggestion_discarded": ("ok", "AI 추천을 버렸어요."),
    "dept_search_started": ("ok", "본부 건 찾기를 시작했어요. 보통 1분 안에 끝나고, 결과는 '본부 영업기회에서 찾기'에 초안으로 보여요."),
    "dept_search_hold": ("warn", "보류 솔루션은 본부 건을 찾지 않아요."),
    "dept_briefing_started": ("ok", "AI 브리핑을 만들기 시작했어요. 보통 1분 안에 끝나고, 결과는 이 카드에 보여요."),
    "dept_briefing_none": ("warn", "브리핑할 건이 없어요 (이번 가져오기에서 새로 생기거나 바뀐 영업중 건이나 솔루션이 없어요)."),
    "dept_themes_started": ("ok", "함께 제안할 테마를 찾기 시작했어요. 보통 1~2분 안에 끝나고, 결과는 이 화면에 보여요."),
    "dept_theme_drafted": ("ok", "AI 추천 초안에 담았어요. 각 건의 상세에서 확인하고 반영해 주세요."),
    "dept_theme_none": ("warn", "담을 건이 없어요 (이미 후보로 붙었거나 솔루션을 쓸 수 없게 된 건이에요)."),
    "dept_pick_drafted": ("ok", "AI 추천 초안에 담았어요. 그 건의 상세에서 확인하고 반영해 주세요."),
    "dept_suggestion_exists": ("ok", "이미 고른 솔루션이에요. AI 추천에서는 지웠어요."),
    "dept_suggestion_gone": ("warn", "그 AI 추천은 더 쓸 수 없어요 (이미 처리했거나 솔루션이 지워졌거나 보류가 되었어요)."),
    "converted": ("ok", "프로젝트를 만들었어요."),
    "won_converted": ("ok", WON_SAVED_PROJECT),
    "contract_version_added": ("ok", "계약서를 더했어요. 이어서 검토 의견을 적어 주세요."),
    "contract_reviews_saved": ("ok", "검토 의견을 저장했어요."),
    "contract_version_gone": ("warn", "그 계약서를 찾지 못했어요. 화면을 새로 고쳐 주세요."),
    "ai_bulk_none": ("warn", "반영할 제안을 골라 주세요."),
    "memo_unskipped": ("ok", "'남길 메모'로 되돌렸어요."),
    "memo_unskip_none": ("warn", "되돌린 메모가 없어요. 메모를 고른 뒤 눌러 주세요."),
    "memo_skip_none": ("warn", "옮긴 메모가 없어요. 정리 중이거나 이미 기록한 메모는 옮길 수 없어요."),
    "memo_again": ("warn", "이미 정리 중이거나 기록한 메모예요. 새로 만들지 않았어요."),
    "review_already": ("ok", "이미 확인한 회의록이에요."),
    "review_changed": ("warn", "그 사이 회의록이 바뀌었어요. 다시 읽고 확인함을 눌러 주세요."),
    "memo_now_short": ("warn", "그사이 메모가 짧아졌어요. 짧은 메모는 내용 그대로 팀이 봐요. 다시 보고 눌러 주세요."),
    "memo_see_short": ("warn", "아직 저장하지 않았어요. 짧은 메모는 내용 그대로 팀이 봐요. 다시 보고 눌러 주세요."),
    "memo_batch_none": ("warn", "활동 기록으로 남길 메모를 골라 주세요."),  # 수주 화면의 "프로젝트도 만들기" (클릭 줄이기 2026-12-21)
    # 올리기
    "intake_uploaded": ("ok", "파일을 올렸어요. 다 읽으면 AI 초안을 보여 드려요."),
    "intake_analyzing": ("ok", "정리를 시작했어요. 다른 화면에 가도 계속돼요."),
    "intake_applied": ("ok", "AI 초안을 저장했어요. 만든 기록은 아래에서 바로 열 수 있어요."),
    "intake_discarded": ("ok", "이 묶음을 버렸어요. 올린 원본 파일은 남아 있어요."),
    "intake_rechecked": ("ok", "다시 확인할 수 있게 풀었어요."),
    "cards_read": ("ok", "명함 파일을 읽었어요. AI는 쓰지 않았어요. 아래 내용을 확인한 뒤 저장해 주세요."),
    "cards_need_map": ("warn", "이름이나 회사 열을 찾지 못했어요. 어느 열인지 직접 골라 주세요."),
    "cards_remap": ("ok", "열을 다시 고를 수 있어요."),
    "already_applied": ("warn", "이미 저장된 묶음이에요."),
    "not_ready": ("error", "이 묶음은 지금 저장할 수 없는 상태예요. 화면을 새로 고쳐 상태를 확인해 주세요."),
    # 제안
    "need_created_no_field": ("ok", "니즈를 만들었어요. 분야를 적으면 맞는 솔루션을 찾아 드려요. 아래 '맞춰 볼 솔루션'에서 고를 수 있어요."),
    "need_field_set": ("ok", "분야를 적었어요."),
    "need_field_taken": ("warn", "그 사이 분야가 적혀 있어 그대로 두었어요."),
    "direction_selected": ("ok", "방향을 골랐어요."),
    "deck_built": ("ok", "PPT가 나왔어요. 내려받아 고객에게 전해요."),
    "deck_built_check": ("ok", "PPT가 나왔어요. 확인하고 보내요."),  # 확인할 곳이 남아 있을 때
    "deck_restyle": ("warn", "이 구성안은 새 양식(섹션·목차·장 모양·아이콘) 이전에 만든 것이라, 새 양식으로 구성안을 다시 만드는 중이에요. 끝나면 맨 위에서 PPT를 만들어 주세요."),
    "deck_old": ("warn", "이 PPT 파일은 고객용·내부 검토용으로 나누기 전에 만든 것이라 내려받을 수 없어요. 맨 위의 'PPT 다시 만들기'를 눌러 주세요."),
    "target_saved": ("ok", "제안 대상을 저장했어요."),
    "slide_saved": ("ok", "슬라이드를 저장했어요."),
    "slide_added": ("ok", "슬라이드를 만들었어요."),
    "slide_moved": ("ok", "슬라이드 순서를 바꿨어요."),
    "slide_deleted": ("ok", "슬라이드를 지웠어요."),
    "slide_restored": ("ok", "AI가 다시 쓰기 전의 장으로 되돌렸어요."),
    "pdf_built": ("ok", "PDF 를 만들었어요. 'PDF로 받기'를 누르세요."),
    "pdf_failed": ("error", "PDF 를 만들지 못했어요. PPT 는 그대로 쓸 수 있어요 (관리자는 logs\\app.log 에서 원인을 볼 수 있어요)."),
    "pdf_unavailable": ("warn", "이 서버 PC 에는 PDF 로 바꿀 프로그램(PowerPoint 또는 LibreOffice)이 없어요."),
    "guide_closed": ("ok", "처음 안내를 닫았어요. 쓰는 법은 도움말에서 언제든 볼 수 있어요."),  # 홈 (2027-01-01)
    "fu_mine": ("ok", "내 담당으로 받았어요."),
    "opp_from_proposal": ("ok", "영업기회를 만들고 제안과 이었어요."),
    "opp_from_linked": ("ok", "이 제안은 이미 이 영업기회와 이어져 있어요. 새로 만들지 않았어요."),
    "opp_from_group": ("warn", "여러 고객에게 하는 제안이라 바로 이을 수 없어요. 고객을 골라 영업기회를 만들어 주세요."),
    "opp_from_outside": ("ok", "영업기회를 만들었어요."),
    "opp_from_made": ("ok", "이미 여기서 만든 영업기회가 있어요. 새로 만들지 않았어요."),
    "opp_from_blocked": ("warn", "이 제안으로는 영업기회를 새로 만들 수 없어요."),
    "need_attach_gone": ("warn", "붙이지 못했어요. 그 사이 다른 곳에 이어졌거나 바뀌었어요. 아래에서 다시 골라 주세요."),
    "fu_undo_gone": ("warn", "되돌리지 않았어요. 그사이 다시 끝낸 일로 바뀌었어요. 지금 상태를 확인해 주세요."),
    "fu_done_already": ("ok", "이미 끝낸 일로 되어 있어서 바꾼 것이 없어요."),
    "fu_undo_open": ("ok", "이미 남은 일로 되어 있어서 바꾼 것이 없어요."),
    "need_attach_undo_gone": ("warn", "되돌리지 않았어요. 그 사이 풀렸거나 다른 사람이 다시 이었어요. 지금 연결을 확인해 주세요."),
    "opp_handed": ("ok", "다른 팀에 넘겼어요. 이제 그 팀의 영업기회 목록에 있어요."),
    "need_attach_undone": ("ok", "되돌렸어요. 붙이기 전으로 돌아왔어요."),
    "activity_customer": ("ok", "고객을 정했어요."),
    "slide_spot_empty": ("warn", "적은 글이 없어요. 글을 적고 저장해 주세요."),
    "slide_put_back": ("ok", "되돌렸어요."),
    "slide_undo_late": ("warn", "그사이 구성안이 바뀌어 되돌릴 수 없어요."),
    "activity_customer_gone": ("warn", "그 사이 고객이 정해졌어요. 바꾸려면 고치기에서 바꿔 주세요."),
    "record_attached": ("ok", "이 기록을 영업기회에 붙였어요."),
    "opp_next_saved": ("ok", "할 일을 적었어요."),
    "opp_next_done": ("ok", "할 일을 끝냈어요."),
    "opp_same": ("ok", "바뀐 것이 없어요. 적어 둔 그대로예요."),
    "opp_undone": ("ok", "되돌렸어요. 바꾸기 전 값으로 돌아왔어요."),
    "opp_undo_gone": ("warn", "그사이 바뀌어서 되돌릴 수 없어요. 아래 \"더 보기\"의 변경 이력을 봐 주세요."),
    "opp_win_saved": ("ok", "결재일을 적었어요. 올해 실적에 들어가요."),
    "opp_bulk_none": ("warn", "바꿀 영업기회가 없어요. 줄 앞의 칸을 고르고, 수주·실패는 건마다 까닭과 함께 바꿔 주세요."),
    "fu_bulk_done": ("ok", "고른 할 일을 끝냈어요."),
    "fu_bulk_none": ("warn", "고른 것 가운데 남은 할 일이 없어요. 줄 앞의 칸을 고른 뒤 눌러 주세요."),
    "fu_mine_all": ("ok", "할 일을 내 담당으로 받았어요."),
    "fu_unmine": ("ok", "되돌렸어요. 담당이 처음대로 돌아왔어요."),
    "fu_unmine_none": ("warn", "되돌리지 않았어요. 그사이 담당이 바뀌었거나, 끝났거나, 되돌릴 수 있는 때가 지났어요. 담당을 확인해 주세요."),
    "fu_mine_none": ("warn", "받을 할 일이 없어요. 이미 담당이 정해졌을 수 있어요."),
    "busy": ("warn", "이미 AI 작업이 진행 중이에요."),
    # AI 동료 칸 (AI 코워크 ②)
    "cowork_applied": ("ok", "AI 제안을 반영했어요."),
    "cowork_not_applicable": ("warn", "이 기록에는 반영할 수 없는 제안이에요 (대화를 옮기기 전의 제안일 수 있어요)."),
    "cowork_memo_full": ("warn", "내 메모가 4,000자를 넘게 돼 반영하지 않았어요. 공고 화면에서 내 메모를 줄인 뒤 다시 반영해 주세요."),  # bids.MEMO_MAX
    "cowork_dismissed": ("ok", "AI 제안을 무시했어요."),
    "cowork_decided": ("warn", "이미 반영했거나 무시한 제안이에요."),
    "cowork_stale": ("warn", "그 사이 이 기록이 바뀌어 반영하지 않았어요. 지금 값을 확인한 뒤 다시 반영해 주세요."),
    "cowork_pick_initiative": ("warn", "옮길 과제를 골라 주세요."),
    "cowork_web_started": ("ok", "웹 조사를 시작했어요. 끝나면 이 대화에 메모가 쌓이고 AI가 이어서 답해요."),
    "cowork_web_busy": ("warn", "앞의 웹 조사가 끝나면 다시 눌러 주세요."),
    "cowork_moved": ("ok", "대화를 과제로 옮겼어요. 처음 기록은 과제의 연결에 더했어요."),
    # 정렬 점검 (AI 코워크 ③)
    "align_started": ("ok", "정렬 점검을 시작했어요. 끝나면 이 카드가 바뀌어요."),
    "align_waiting": ("warn", "이미 이 기록의 정렬 점검이 대기·진행 중이에요."),
    "align_no_strategy": ("warn", "합의된 사업 방향이 없어 점검할 수 없어요. 사업 방향을 \"합의\"로 두세요."),
    "align_not_target": ("warn", "지금 상태에서는 정렬 점검을 하지 않아요 (보류 솔루션, 닫힌 영업기회)."),
    # 업무 보고
    "report_created": ("ok", "보고를 만들었어요. 숫자는 지금 기록으로 바로 계산한 값이에요."),
    "report_exists": ("warn", "같은 기간의 보고가 이미 있어 그 보고로 왔어요."),
    "report_checked": ("ok", "점검 결과를 저장했어요. 미완료 항목은 다음 계획 맨 앞에 넘어가 있어요."),
    "report_planned": ("ok", "계획을 저장했어요."),
    "report_planned_unlinked": ("warn", "계획을 저장했어요. 등록된 고객 하나와 정확히 맞지 않는 고객 이름은 연결하지 않았어요."),
    "report_confirmed": ("ok", "보고를 확정했어요. 이제 보고서 파일을 만들 수 있어요."),
    "report_confirmed_unlinked": ("warn", "보고를 확정했어요. 등록된 고객 하나와 정확히 맞지 않는 고객 이름은 연결하지 않았어요."),
    "report_unconfirmed": ("ok", "확정을 풀었어요. 숫자는 지금 기록으로 다시 계산해요."),
    "report_unconfirm_blocked": ("warn", "확정을 풀지 못했어요. 아래 안내를 확인해 주세요."),
    "report_file_built": ("ok", "보고서 파일을 만들었어요. 아래에서 내려받을 수 있어요."),
    "report_not_confirmed": ("warn", "계획을 확정한 보고에서만 보고서 파일을 만들고 내려받을 수 있어요."),
    "report_draft_applied": ("ok", "AI 초안을 계획 표에 옮겼어요. 지난 계획에서 넘어온 줄은 넘어온 표시 그대로예요."),
    # 리서치·관리
    "research_started": ("ok", "조사를 시작했어요. 끝나면 목록에 나타나요."),
    "research_retry": ("ok", "다시 조사를 시작했어요."),
    "research_busy": ("warn", "이미 조사가 진행 중이에요."),
    "follow_up_started": ("ok", "이어서 물었어요. 서버의 AI가 앞선 답을 바탕으로 조사하고, 끝나면 아래 '이어서 묻기'에 답이 붙어요."),
    "question_started": ("ok", "질문 리서치를 맡겼어요. AI가 웹에서 조사하고, 끝나면 이 화면에 답이 나와요."),
    "no_topics": ("warn", "사용 중인 리서치 주제가 없어요."),
    "field_created": ("ok", "분야를 더했어요."),
    "team_created": ("ok", "팀을 만들었어요."),
    "ai_applied": ("ok", "AI 제안을 반영했어요. 변경 이력에 'AI 제안' 으로 남았어요."),
    "ai_applied_changed": ("warn", "반영했어요. 분석한 뒤에 이 칸이 다른 곳에서 바뀌었으니 값을 한 번 확인해 주세요."),
    "ai_dismissed": ("ok", "제안을 무시했어요. 값은 그대로예요."),
    "ai_stale": ("warn", "이 제안은 이미 처리됐거나 새 분석으로 바뀌었어요. 아래 최신 제안을 확인해 주세요."),
    "ai_not_open": ("warn", "진행 중인 영업기회만 AI로 분석해요."),
    "ai_insight_started": ("ok", "AI 해석을 시작했어요. 끝나면 아래 'AI 해석' 에 나타나요."),
    "ai_insight_waiting": ("warn", "같은 기간·팀의 AI 해석이 이미 진행 중이에요."),
    "ai_review_started": ("ok", "AI 분석을 시작했어요. 끝나면 이 화면에 제안과 브리핑이 나타나요."),
    "ai_review_waiting": ("warn", "이 영업기회의 AI 분석이 이미 기다리고 있어요."),
    "ai_no_activity": ("warn", "연결된 활동 기록이 없어 AI가 읽을 것이 없어요. 활동 기록을 먼저 남겨 주세요."),
    "team_saved": ("ok", "팀 이름을 저장했어요."),
    "team_deleted": ("ok", "팀을 지웠어요. 그 팀 사람은 '팀 없음' 이 됐어요."),
    "field_renamed": ("ok", "분야 이름을 저장했어요."),
    "field_moved": ("ok", "분야 순서를 바꿨어요."),
    "field_on": ("ok", "분야를 다시 쓰도록 했어요."),
    "field_off": ("ok", "분야 사용을 껐어요. 이미 붙은 솔루션은 그대로이고 새로 고를 수는 없어요."),
    "field_deleted": ("ok", "분야를 지웠어요."),
    "ai_check": ("ok", "AI 점검을 시작했어요."),
    "ai_error_seen": ("ok", "확인한 오류를 닫았어요. 기록은 관리 › AI 작업에 남아 있고, 해결되지 않은 다른 오류가 있으면 이어서 보여요."),
    "keywords_started": ("ok", "AI 추천을 시작했어요. 끝나면 아래 카드에 나와요."),
    "ai_off": ("error", "AI가 꺼져 있어 시작하지 못했어요. 관리자에게 문의해 주세요. 직접 입력하고 고치는 일은 그대로 할 수 있어요."),
    "created_ai_off": ("warn", "제안을 만들었어요. 방향은 AI가 켜지면 \"방향 만들기\"를 눌러 받아요."),
    "intake_kept_ai_off": ("warn", "파일을 보관했어요. AI가 꺼져 있어 정리는 시작하지 않았어요. AI가 켜진 뒤 \"정리 시작\"을 눌러 주세요."),
    "password_changed": ("ok", "비밀번호를 바꿨어요. 다른 곳에서 로그인한 상태는 끝났어요."),
    "password_changed_key": ("ok", "비밀번호를 바꿨어요. 띵즈 연결이 끊겼으니 아래 '띵즈 연결'에서 새 열쇠를 만들어 띵즈에 넣어 주세요."),
    "weak_password": ("warn", "지금 쓰는 비밀번호가 새 규칙(8자 이상 등)에 맞지 않아요. 아래에서 새 비밀번호로 바꿔 주세요."),
    "backup_done": ("ok", "백업을 만들었어요."),
    "update_checked": ("ok", "업데이트를 확인했어요. 결과는 '시스템 업데이트' 카드에 있어요."),
    "candidate_registered": ("ok", "자료로 담았어요. '리서치 자료'에 있어요."),
    "candidate_joined": ("ok", "이 자료에 묶었어요. 나온 조사가 하나 늘었어요."),
    "candidate_unpicked": ("ok", "되돌렸어요. 담기 전으로 돌아왔어요."),
    "candidate_unpick_kept": ("warn", "되돌리지 않았어요. 그사이 누가 고쳤거나 메모나 연결이 생겼어요. 자료는 그대로 있어요."),
    "link_undo_gone": ("warn", "되돌리지 않았어요. 그사이 빠졌거나 다른 사람이 다시 골랐어요. 지금 연결을 확인해 주세요."),
    "candidate_shelf_kept": ("warn", "되돌리지 않았어요. 그사이 다른 사람이 이 자료를 고쳤어요. 지금 상태를 확인해 주세요."),
    "candidate_shelved": ("ok", "보관했어요. '보관'에서 다시 꺼낼 수 있어요."),
    "candidate_unshelved": ("ok", "보관한 자료를 다시 꺼냈어요."),
    "already_registered": ("warn", "이미 담은 자료예요."),
    "cowork_registered": ("ok", "AI 제안대로 자료로 담았어요. 이 항목의 대화도 자료를 따라가요."),
    "candidates_moved": ("ok", "리서치에서 등록했던 솔루션을 모두 리서치 자료로 옮겼어요."),
    "candidates_none": ("warn", "옮길 것이 없어요. 이미 모두 옮겼어요."),
    "candidates_undone": ("ok", "옮긴 것을 모두 솔루션으로 되돌렸어요."),
    "candidates_undo_none": ("warn", "되돌릴 것이 없어요."),
    "candidate_moved": ("ok", "리서치 자료로 옮겼어요. AI 대화와 자료, 연결은 그대로예요."),
    "candidate_move_undone": ("ok", "솔루션으로 되돌렸어요."),
    "candidate_not_moved": ("warn", "이미 바뀌었거나 옮길 수 없는 기록이에요."),
    "material_attached": ("ok", "리서치 자료를 붙였어요. AI가 이 자료를 먼저 읽어요."),
    "material_removed": ("ok", "리서치 자료를 뺐어요. 이미 만든 글은 그대로예요."),
    "material_attach_none": ("warn", "새로 붙일 자료가 없어요."),
}.items()}


def _undone_notice(label_key: str) -> Callable[[str], Notice | None]:
    """되돌린 뒤 알림: "발굴로 되돌렸어요." (6차 비평 F22: 되돌린 결과가 새 변경처럼 읽혔다)."""
    def make(value: str) -> Notice | None:
        from app import ontology

        name = ontology.CODE_LISTS[label_key].items.get(value)
        return Notice("ok", f"{name}{_ro(name)} 되돌렸어요.") if name else None
    return make


def _stage_notice(label_key: str, lead: str = "") -> Callable[[str], Notice | None]:
    def make(value: str) -> Notice | None:
        from app import ontology

        name = ontology.CODE_LISTS[label_key].items.get(value)
        if label_key == "opportunity_stage" and value == ontology.OPPORTUNITY_STAGE_WON:
            return Notice("ok", WON_SAVED)
        return Notice("ok", f"{lead + ' ' if lead else ''}{name}{_ro(name)} 바꿨어요.") if name else None
    return make


def _counts(raw: str) -> list[int] | None:
    parts = raw.split("-")
    return [int(p) for p in parts] if all(p.isascii() and p.isdecimal() and len(p) <= 3 for p in parts) else None


def _bulk_stage_notice(value: str) -> Notice | None:
    """목록에서 한꺼번에 바꾼 뒤: 몇 건을 어디로. 값은 `<단계>-<바꾼 수>-<이미 그 단계인 수>`."""
    from app import ontology

    stage, _, raw = value.partition("-")
    name, n = ontology.OPPORTUNITY_STAGES.get(stage), _counts(raw)
    if not name or n is None or len(n) != 2 or not n[0]:
        return None
    return Notice("ok", f"영업기회 {n[0]}건을 {name}{_ro(name)} 바꿨어요." + (f" {n[1]}건은 이미 그 단계였어요." if n[1] else ""))


def _bulk_stage_undone(value: str) -> Notice | None:
    """한꺼번에 바꾼 것을 되돌린 뒤: 값은 `<되돌린 수>-<그대로 둔 수>`."""
    n = _counts(value)
    if n is None or len(n) != 2:
        return None
    if not n[0]:
        return Notice("warn", "되돌릴 것이 없어요. 이미 되돌렸거나 그 사이 단계가 바뀌었어요.")
    return Notice("ok", f"영업기회 {n[0]}건을 전 단계로 되돌렸어요." + (f" {n[1]}건은 그 사이 바뀌어 그대로 뒀어요." if n[1] else ""))


_WIN_HEADS = {"won": WON_SAVED, "project": WON_SAVED_PROJECT, "date": "결재일을 적었어요.", "amount": "수주 금액을 바꿨어요.",
              "joint": "공동 수주로 표시했어요.", "alone": "공동 수주 표시를 풀었어요.", "partner": "함께한 곳을 고쳤어요."}
WIN_GUESS = " 금액은 예상 금액 그대로예요. 결재된 금액과 다르면 고쳐 주세요."


def _win_notice(value: str) -> Notice | None:
    """`<한 일>-<now|wait|해>[-guess]` (`opportunities.win_notice`): 무엇을 저장했는지, 어느 해 실적인지, 금액이 예상 금액 그대로인지."""
    head, _, rest = value.partition("-")
    when, _, guess = rest.partition("-")
    if head not in _WIN_HEADS or guess not in ("", "guess"):
        return None
    if when.isascii() and when.isdecimal() and len(when) == 4:
        say, tone = f" 결재일이 {when}년이라 올해가 아니라 {when}년 실적이에요.", "warn"
    elif when in ("now", "wait"):
        say, tone = {"now": " 올해 실적에 들어가요.", "wait": " 결재일을 적으면 실적에 들어가요."}[when], "ok"
    else:
        return None
    if head in ("alone", "partner"):
        say, tone = "", "ok"
    if guess and when == "now" and head in ("won", "project"):
        say = ""  # 확인할 것(금액)이 있으면 그것만 덧붙인다
    return Notice("warn" if guess else tone, _WIN_HEADS[head] + say + (WIN_GUESS if guess else ""))


def _stage_open_notice(value: str) -> Notice | None:
    """`<떠난 단계>.<새 단계>.<개수>` → "제안 중으로 바꿨어요." 남은 확인 항목의 수는 말하지 않는다: 상세의 "더 보기" 줄이 말한다 (2027-01-01, 7-9 다)"""
    from app import ontology

    parts = value.split(".")
    if len(parts) != 3 or not parts[2].isdecimal() or len(parts[2]) > 3:
        return None
    old, new = (ontology.OPPORTUNITY_STAGES.get(parts[0]), ontology.OPPORTUNITY_STAGES.get(parts[1]))
    if not old or not new:
        return None
    return Notice("ok", f"{new}{_ro(new)} 바꿨어요.")


def _ai_stage_open_notice(value: str) -> Notice | None:
    base = _stage_open_notice(value)
    return Notice("ok", "AI 제안대로 " + base.text) if base else None


def _dept_import_notice(value: str) -> Notice | None:
    """`dept_import.done`: 건수는 글에 넣지 않는다 (가져오기 화면의 이력과 대시보드가 가져오기 기록에서 읽어 보인다)."""
    if value == "done":
        return Notice("ok", "엑셀을 가져왔어요. AI 브리핑을 만들고 있어요.")
    if value == "done_noai":
        return Notice("ok", "엑셀을 가져왔어요. AI가 꺼져 있거나 브리핑할 바뀐 건이 없어 브리핑은 만들지 않았어요.")
    return None


def _taken_part_notice(value: str) -> Notice | None:
    """`<받은 수>.<못 받은 수>` → "할 일 2건을 받았어요. 1건은 다른 사람이 먼저 받았어요." (먼저 받은 사람 기준, 2027-01-01)"""
    parts = value.split(".")
    if len(parts) not in (2, 3) or not all(p.isascii() and p.isdecimal() and len(p) <= 4 for p in parts) or not int(parts[1]):
        return None
    took, missed = int(parts[0]), int(parts[1])
    if took:
        return Notice("warn", f"할 일 {took}건을 받았어요. {missed}건은 다른 사람이 먼저 받았어요.")
    return Notice("warn", "그 사이 다른 사람이 받았어요." if missed == 1 else f"{missed}건 모두 그 사이 다른 사람이 받았어요.")


def _mine_kept_notice(value: str) -> Notice | None:
    """`<받은 수>.<그대로 둔 수>`: 목록에서 고른 줄 가운데 화면이 본 담당과 달라져 받지 않은 줄이 있으면 몇 건인지 말한다 (2027-01-01)."""
    n = _numbers(value, 2)
    if not n or not n[1]:
        return None
    left = "그 사이 담당이 바뀌어 그대로 두었어요. 지금 담당을 확인해 주세요."
    return Notice("warn", f"할 일 {n[0]}건을 받았어요. {n[1]}건은 {left}" if n[0] else left if n[1] == 1 else f"{n[1]}건 모두 {left}")


def _unmine_part_notice(value: str) -> Notice | None:
    """`<되돌린 수>.<그대로 둔 수>`: 여러 건을 되돌릴 때 못 되돌린 줄이 있으면 몇 건인지 말한다 (2027-01-01)."""
    n = _numbers(value, 2)
    return Notice("warn", f"할 일 {n[0]}건은 처음 담당으로 되돌렸어요. {n[1]}건은 그사이 바뀌었거나 끝나서 그대로 두었어요.") if n and all(n) else None


def _bulk_notice(value: str) -> Notice | None:
    """`<반영 수>.<건너뛴 수>` → "고른 제안 3건을 반영했어요. 1건은 그 사이 바뀌었거나 이미 처리돼 건너뛰었어요." (AI 제안함 "고른 n건 반영", 클릭 줄이기 2026-12-21)"""
    parts = value.split(".")
    if len(parts) not in (2, 3) or not all(p.isascii() and p.isdecimal() and len(p) <= 4 for p in parts):
        return None
    done, skipped = int(parts[0]), int(parts[1])
    text = f"고른 제안 {done}건을 반영했어요." if done else "반영한 제안이 없어요."
    if skipped:
        text += f" {skipped}건은 그 사이 바뀌었거나 이미 처리돼 건너뛰었어요."
    return Notice("warn" if skipped else "ok", text)


def _idea_held_notice(value: str) -> Notice | None:
    """`<옮기지 않은 문장 수>`: 신규 사업의 "이 초안 쓰기"가 본문을 확인하지 않은 자료를 근거로 든 문장을 메모로 옮기지 않았다."""
    if not (value.isascii() and value.isdecimal() and 0 < len(value) <= 2 and int(value)):
        return None
    return Notice("warn", f"안을 골랐어요. 본문을 확인하지 않은 자료를 근거로 든 문장 {int(value)}개는 메모로 옮기지 않았어요.")


def _numbers(value: str, count: int) -> list[int] | None:
    parts = value.split(".")
    if len(parts) != count or not all(p.isascii() and p.isdecimal() and len(p) <= 4 for p in parts):
        return None
    return [int(p) for p in parts]


def _memo_batch_notice(value: str) -> Notice | None:
    """`<바로 저장>.<AI 정리에 건 수>.<잇지 못한 고객 이름>.<AI가 꺼져 남긴 수>[.<다시 볼 짧은 메모>]` (받은 메모의 기록, 2026-12-31)."""
    n = _numbers(value, 4) or _numbers(value, 5)
    if n is None:
        return None
    saved, queued, unlinked, off, unseen = (*n, 0)[:5]
    parts = []
    if queued:
        parts.append(f"메모 {queued}건을 AI가 회의록으로 정리하고 있어요. 창을 닫아도 저장돼요.")
    if saved:
        parts.append(f"메모 {saved}건을 활동 기록으로 저장했어요.")
    if unlinked:
        parts.append(f"고객 이름 {unlinked}건은 등록된 고객이 아니라 잇지 않았어요.")
    if off:
        parts.append(f"AI가 꺼져 있어 긴 메모 {off}건은 기록하지 않았어요.")
    if unseen:
        parts.append(f"짧은 메모 {unseen}건은 아직 저장하지 않았어요. 짧은 메모는 내용 그대로 팀이 봐요. 다시 보고 눌러 주세요.")
    return Notice("warn" if unlinked or off or unseen else "ok", " ".join(parts)) if parts else None


def _memo_kept_notice(value: str) -> Notice | None:
    """`<잇지 못한 고객 이름>` → "원문만 보관"을 누른 뒤: 누가 무엇을 보는지 함께 말한다 (2027-01-01)."""
    n = _numbers(value, 1)
    if n is None:
        return None
    return Notice("warn" if n[0] else "ok", "원문만 보관했어요. 원문은 나만 볼 수 있어요. 팀에게는 제목, 고객, 날짜만 보여요." + (" 적은 고객은 등록된 고객이 아니라 잇지 않았어요." if n[0] else ""))


def _memo_skipped_notice(value: str) -> Notice | None:
    n = _numbers(value, 1)
    if not n or not n[0]:
        return None
    return Notice("ok", ("" if n[0] == 1 else f"메모 {n[0]}건을 ") + "'기록 안 함'으로 옮겼어요. 띵즈의 할 일은 그대로예요.")


def _fu_mine_notice(value: str) -> Notice | None:
    """`<건수>[.<기한 YYYYMMDD>]` → "내 담당으로 받았어요. 1월 7일까지 하면 돼요." 몇 건인지, 한 건이면 언제까지인지 말한다 (홈 비평 2026-12-04 F7)."""
    count, _, due = value.partition(".")
    if not (count.isascii() and count.isdecimal() and len(count) <= 4) or (due and not (due.isascii() and due.isdecimal() and len(due) == 8)):
        return None
    if int(count) != 1:
        return Notice("ok", f"할 일 {int(count)}건을 내 담당으로 받았어요.")
    if not due:
        return Notice("ok", "내 담당으로 받았어요. 언제 할지 적어요.")
    late = due < date.today().strftime("%Y%m%d")
    return Notice("ok", f"내 담당으로 받았어요. {int(due[4:6])}월 {int(due[6:])}일" + ("까지였어요." if late else "까지 하면 돼요."))


def _review_done_notice(value: str) -> Notice | None:
    """`<할 일>.<고객 니즈>` → "확인했어요. 할 일 2건을 저장했어요." """
    n = _numbers(value, 2)
    if n is None:
        return None
    parts = [f"{name} {k}건" for name, k in (("할 일", n[0]), ("고객 니즈", n[1])) if k]
    return Notice("ok", "확인했어요." + (f" {', '.join(parts)}을 저장했어요." if parts else ""))


def _created_notice(kind: str) -> Notice | None:
    """만들기 화면에서 만든 것(`created.<유형>`): 무엇을 만들었는지와 이어서 할 일이 어디 있는지 (입력 쉽게 2)."""
    from app import ontology
    from app.korean import josa

    if kind not in ("opportunity", "proposal", "customer", "partner", "solution", "customer_need", "project", "contract", "bm", "bm_new", "strategy", "initiative"):
        return None
    # 과제 화면에는 다음 할 일 띠가 없고, 영업기회의 다음 할 일은 상세가 그 이름으로 붙인다 (`said.py`)
    more = {"initiative": " 업무 보고에도 함께 실려요.", "proposal": " AI가 방향 세 가지를 찾고 있어요.", "opportunity": ""}.get(kind, " 이어서 할 일은 아래에 있어요.")
    name = ontology.BM_KINDS[ontology.BM_KIND_NEW] if kind == "bm_new" else ontology.TERMS["proposal_nav"] if kind == "proposal" else ontology.label(kind)
    return Notice("ok", f"{josa(name, '을/를')} 만들었어요.{more}")


PARAM_NOTICES: dict[str, Callable[[str], Notice | None]] = {
    "created": _created_notice,
    "dept_import": _dept_import_notice,
    "ai_stage_open": _ai_stage_open_notice,
    "opportunity_stage_open": _stage_open_notice,
    "ai_bulk": _bulk_notice,
    "bm_idea_held": _idea_held_notice,
    "memo_batch": _memo_batch_notice,
    "memo_kept": _memo_kept_notice,
    "memo_skipped": _memo_skipped_notice,
    "review_done": _review_done_notice,
    "stage": _stage_notice("stage"),
    "opportunity_stage": _stage_notice("opportunity_stage"),
    "fu_undone": lambda v: Notice("ok", {"open": "되돌렸어요. 다시 남은 할 일이에요.", "done": "되돌렸어요. 다시 끝낸 일이에요."}[v]) if v in ("open", "done") else None,  # 7차 F14
    "fu_mine_n": _fu_mine_notice,
    "fu_mine_part": _taken_part_notice,
    "fu_mine_kept": _mine_kept_notice,
    "fu_unmine_part": _unmine_part_notice,
    "direction_linked": lambda v: Notice("ok", f"방향을 골랐어요. 이 방향의 솔루션 {int(v)}개를 이어진 영업기회의 검토 솔루션에 더했어요.") if v.isascii() and v.isdecimal() and 0 < len(v) <= 4 and int(v) else None,
    "feasibility_counted": lambda v: Notice("ok", f"사업성 검토 완료일을 적었어요. {int(v)}년 제안 실적에 들어갔어요.") if _year(v) else None,
    "feasibility_late": lambda v: Notice("warn", f"사업성 검토 완료일을 적었어요. {int(v)}년 목표의 기한이 지난 날짜라 실적에는 들어가지 않아요.") if _year(v) else None,
    "needs_joined": lambda v: Notice("ok", f"고객 니즈 {int(v)}건을 이 고객에 이었어요. 영업기회로 묶을 수 있어요.") if v.isascii() and v.isdecimal() and 0 < len(v) <= 4 else None,
    "activity_created": lambda v: _activity_created(v),  # 활동 기록 쓰기 (입력 쉽게 3): 할 일 수.니즈 수(.영업기회에 이은 니즈 수)
    "activity_created_list": lambda v: _activity_created(v, "은 할 일 목록에 있어요."),  # 홈 첫 화면에 다 보이지 않을 때 (2027-01-01)
    "need_attached": lambda v: Notice("ok", f"니즈 {int(v)}건을 영업기회에 붙였어요.") if v.isascii() and v.isdecimal() and 0 < len(v) <= 4 else None,  # 활동 기록 상세의 "붙이기" (2027-01-01)
    "opp_win": _win_notice,
    "stage_undone": _undone_notice("stage"),
    "opportunity_stage_undone": _undone_notice("opportunity_stage"),
    "opp_bulk_stage": _bulk_stage_notice,  # 목록 "여러 개 고르기" (4차 개선)
    "opp_bulk_undone": _bulk_stage_undone,
    "bm_dev_stage": _stage_notice("bm_dev_stage"),
    "bm_dev_stage_undone": _undone_notice("bm_dev_stage"),
}


def lookup(code: str) -> Notice | None:
    """주소의 코드 하나를 알림으로: 모르거나 값이 맞지 않으면 None (그냥 무시)."""
    if not isinstance(code, str) or not code or len(code) > 60:
        return None
    if code == "superseded":
        from app import intake

        return Notice("error", intake.SAVE_SUPERSEDED)
    if "." in code:
        kind, _, value = code.partition(".")
        make = PARAM_NOTICES.get(kind)
        return make(value) if make else None
    return NOTICES.get(code)


def dismiss_url(request) -> str:
    """알림 닫기 링크: 지금 화면에서 `notice` 만 뺀 주소 (스크립트 없이 동작)."""
    rest = [(k, v) for k, v in request.query_params.multi_items() if k not in (PARAM, STAMP_PARAM, "undo_id", "prev", "saved")]
    return request.url.path + (f"?{urlencode(rest)}" if rest else "")


def fresh(stamp, now: float | None = None) -> bool:
    """`nt` 표시가 방금(30초 안) 붙은 것인가. 없거나 숫자가 아니거나 너무 오래됐으면 False."""
    if not isinstance(stamp, str) or not stamp.isascii() or not stamp.isdecimal() or len(stamp) > 12:
        return False
    age = (time.time() if now is None else now) - int(stamp)
    return -SKEW_S <= age <= TTL_S


def from_request(request) -> dict | None:
    """화면에 그릴 알림 {"tone", "text", "dismiss"} 또는 None. GET 화면에서만 쓴다. 시각 표시가 없거나 오래됐으면 그리지 않는다."""
    if not fresh(request.query_params.get(STAMP_PARAM)):
        return None
    code = request.query_params.get(PARAM, "")
    found = lookup(code)
    if found is None or not found.text:
        return None
    return {"tone": found.tone, "text": found.text, "dismiss": dismiss_url(request)}


def inline(code: str, dismiss: str) -> dict | None:
    """다시 그리는 화면(POST 응답)에 바로 보일 알림: `from_request` 와 같은 모양. 코드를 모르면 None."""
    found = lookup(code)
    return {"tone": found.tone, "text": found.text, "dismiss": dismiss} if found is not None else None


def with_notice(url: str, code: str) -> str:
    """주소에 `notice` 와 시각 표시 `nt` 를 덧붙인다 (이미 있는 질의와 `#조각` 은 그대로 둔다)."""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in (PARAM, STAMP_PARAM)]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query + [(PARAM, code), (STAMP_PARAM, str(int(time.time())))]), parts.fragment))


def refresh(url: str) -> str:
    """이미 알림이 붙은 주소의 시각 표시를 지금으로 새로 한다 (같은 제출이 다시 와서 처음 결과로 보낼 때). 알림이 없으면 그대로."""
    parts = urlsplit(url)
    code = dict(parse_qsl(parts.query, keep_blank_values=True)).get(PARAM)
    return with_notice(url, code) if code else url


def redirect(url: str, code: str) -> RedirectResponse:
    """POST 가 끝난 뒤 `url` 로 303 으로 돌려보내며 알림 코드를 붙인다."""
    return RedirectResponse(with_notice(url, code), status_code=303)
