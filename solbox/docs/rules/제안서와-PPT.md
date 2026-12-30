# 제안서와 PPT 규칙 (솔박스 1.0.0 현행)

제안 건(특정 고객·다수 고객)·구성안 만들기와 AI 검토·작성 지침(skills)·한 장 다시 쓰기·PPT 만들기(`deck.py`·`deck_layouts.py`·`deck_art.py`·`deck_icons.py`)·품질 검사(`deck_gates.py`)·PDF·"Claude로 디자인하기" 내보내기·고객용 PPT 의 내부 경로 가리기·작성자 메모 어림을 다룬다. 제안 화면·제안 프롬프트(`prompts/proposal_*.md`)·작성 지침 파일·`deck*.py`·`deck_gates.py`·`proposals.py`·`outline_export.py`·`pdf_export.py`·`routers/proposals.py`·`routers/proposal_outline.py` 를 고칠 때 읽는다. 여기 적힌 것은 모두 지금 유효한 규칙이다. 규칙이 바뀌면 해당 구역을 직접 고친다(묶음 제목을 덧붙이지 않는다).

## 1. 제안 건의 대상
- 제안 건은 `target_kind` = `customer`(특정 고객) 또는 `group`(다수 고객)이다. 다수 고객은 `group_name`(필수, 60자까지, 줄바꿈·연속 공백은 한 칸으로 다듬음 `normalize_group_name`), 붙인 고객 0..n(`proposal_customers`, R34, 모두 등록된 고객), 신규 사업 BM(`proposals.bm_id`, R35, 선택)을 가지고 `customer_id` 는 NULL 이다.
- 규칙은 `app/proposals.py`(`is_group`·`target_name`·`display_title`·`priority_groups`)와 `routers/proposals.py`(`_create_group`·`update_target`) 한 곳이다. 대상 이름이 보이는 곳(프롬프트 `_target_line`·제안서 표지·파일 이름·목록·검색·홈·연결·사본)은 `target_name` 을 쓴다. **대상 이름을 보이는 곳에서 `proposal.customer.name` 을 직접 쓰지 않는다** (그룹 제안에서 None 이다).
- 영업기회·프로젝트는 특정 고객 제안에만 쓴다. 다수 고객 제안에는 화면에서 숨기고, 서버는 와도 무시한다(400 이 아니다). 종류는 만든 뒤 바꿀 수 없다(고치기 폼은 종류 칸을 읽지 않는다: 방향·구성안·제안서가 대상에 묶여 있다). 고객별 진행 상태는 두지 않는다.
- 제안 후보 = 보류가 아닌 모든 솔루션 + 직접 추가한 솔루션(`candidate_condition`). 순서는 `priority_groups` 이고, 그룹 제안은 BM 의 솔루션이 앞선다.
- 고침 표시(`guards._change_of`)는 그룹 제안에서 그룹 이름·BM 도 본다(붙인 고객은 연결 표라 뺀다).
- DB: `proposals.customer_id` 의 NOT NULL 은 `migrate.rebuild_proposals_nullable_customer` 가 시작 때 `add_missing_columns` 보다 먼저 SQLite 12단계 방법으로 푼다(복사본 → `foreign_keys=OFF` → 한 트랜잭션: 지금 CREATE 글에서 이름과 NOT NULL 만 바꿔 `proposals_new` → 모든 열 `INSERT…SELECT` → 옛 표 지우기 → 이름 바꾸기 → `sqlite_master` 에서 읽은 색인·트리거 다시 만들기 → 새 `foreign_key_check` 위반이 있으면 되돌림 → 커밋 → `foreign_keys=ON`). 이미 풀렸는지는 표 구조(`customer_id` notnull=0)로 가린다(새 DB 는 처음부터 풀려 있다). 모르는 CREATE 모양이면 아무것도 건드리지 않고 멈춘다. 옛 DB 시험은 `tests/fixtures/schema_before_beta_w.sql` 로 만든다.
- `target_kind`·`group_name`·`bm_id`·`proposal_customers` 는 보통의 추가 방식이라 `bm_id` 는 옛 DB 에서 외래 키 제약이 없다. 그래서 신규 사업으로 삼은 BM 은 삭제할 수 없다(`opportunities.bm_delete_problem`).
- 지식 사본: 붙은 고객·BM 의 "## 연결" 에 그룹 제안 이름이 적히도록 만들기·고치기·지우기 뒤 그 사본을 다시 쓴다(`resync_objects`). 시험 `tests/test_beta_w.py`.

## 2. 제안 화면의 진행 표시
- **구역 안 진행 상자**: "제안 방향"·"슬라이드 구성안" 구역은 그 구역의 AI 작업이 대기·진행 중이면 구역 맨 위에 `_job_box.html`(`role="status"`, "AI가 슬라이드 구성안을 만드는 중…" + 경과, 대기면 "AI 대기 n번째" + 앞 작업, 예상 시간 `ontology.JOB_EXPECTED`)을 그린다. 쪽 맨 위 진행 줄(`_status.html`)은 `#outline` 로 돌아오면 화면 밖이라 따로 둔다.
- 상자는 2초마다 `GET /proposals/{id}/progress?section=outline|directions` 를 불러 바꾸고(처리기 꺼짐이면 부르지 않고 꺼짐 글), 그 구역의 작업이 끝나면 서버가 `HX-Refresh` 로 쪽을 새로 고친다. 실패하면 구역 안에 이유와 "다시 시도"(`_job_failed.html`). 쪽 맨 위 `/status` 는 끝나면 `HX-Redirect` 한다. 방향 만들기 POST 는 `#directions` 로 돌려보낸다. 대화(`#chat`)는 대화 구역이 스스로 갱신한다.
- 예상 시간: `proposal_outline` 은 "보통 2분 안에"(검토 호출 포함), `proposal_slide` 는 "보통 1분 안에".
- **"만드는 중…" 버튼**: 오래 걸리는 제출 버튼(방향·구성안·제안서 만들기·다시 시도)은 `data-busy-label="만드는 중…"`(PDF 는 "PDF 만드는 중…", 한 장 다시 쓰기는 "보내는 중…")을 단다. `app.js` 의 제출 잠금이 버튼을 잠그면서 글자를 바꾸고 `pageshow` 에 되돌린다. JS 가 없어도 폼은 그대로 제출된다.
- **제안서 만들기 성공 표시**: `notice=deck_built` 로 돌아온 화면의 제안서 상자 맨 위에 "PPT 파일을 만들었어요 (시각)"(`.deck-done`, `_deck.html`; 구성안 화면의 상자도 같다).
- **확인 항목이 남은 장 바로가기**: 제안서 상자의 "확인하지 않은 항목이 N개 남아 있어요" 줄에 `proposals.open_check_slides` 가 만든 "n장(개수)" 링크(`/proposals/{id}/outline?open=n#slide-n`)가 붙는다 (항목이 한 개뿐인 장은 "이 장의 항목 모두 확인함" 단추가 없어 찾기 어렵다). 시험 `tests/test_beta_u.py`.

## 3. 구성안 만들기 (`proposal_outline`)
- 순서: 작성 지침 고르기(§5) → 구성안 프롬프트(`prompts/proposal_outline.md`, 지식 폴더 읽기 도구) → `clean_outline` 정리 → AI 검토(§4) → 저장.
- 장 수는 6~16장(`OUTLINE_MIN_SLIDES`·`OUTLINE_MAX_SLIDES`, `proposals.MAX_SLIDES` = 16). 서버가 더하는 목차·간지는 세지 않는다.
- **기본 구성**(지침이 없을 때, 섹션별 10~16장): 표지 → 핵심 요약(`bullets`, 모양 `summary_flow`) → [과제] 과제 3~5개 `icon_cards`, 근거가 있으면 현황 `kpi` 나 원인 `hub`·`layers` → [제안] 해결 개요 `hub`(해결 요소가 정확히 4개면 `ring`) → 구성도 `layers` → 솔루션 상세 0~2장(`icon_cards`·`two_column`·`table`) → [실행] 범위 `table` → 추진 일정 `steps` 모양 `roadmap`(단계가 겹치는 일정만 `timeline`) → 위험과 대응 `two_column` 모양 `risk_cards`(기본으로 넣음) → [효과] 기대 효과 `kpi` 모양 `hex`(수치가 많으면 `chart`) → 도입 전후 `before_after` → [왜 우리인가] 비교표 `table` 모양 `comparison` 또는 실적 표 → 마무리(`closing`, 다음 단계 3개를 `할 일: 시기` 꼴, 시기는 짧게, 자료에 없으면 `협의`).
- **핵심 요약**: 표지 바로 뒤 한 장, `section` 은 `ontology.SUMMARY_SECTION`("핵심 요약"). 정확히 세 줄 `과제: …`·`제안: …`·`효과: …`(한 줄 45자 안쪽), 뒤 장에 있는 내용만 줄여 쓴다(새 수치·주장 금지). 숫자 띠에는 표지 `cover_facts` 가 들어간다. "글머리 장 2장까지" 제한에 세지 않는다. AI 가 요약 장의 `section` 을 다르게 적어도 모양이 `summary_flow` 이면 핵심 요약 장으로 본다(`_arrange_sections`, 저장된 옛 구성안은 `build_deck` 이 그릴 때): 늘 목차 바로 뒤, 첫 섹션 앞이다.
- **왜 우리인가**: 한 장, `table`·`two_column`·`hub` 중 맞는 것. 읽은 파일의 차별점·실적·파트너만 쓰고 `sources` 를 단다. 자료에 없으면 만들지 않고 제안 개요 장의 `needs_check` 에 "차별점·실적 자료 확인".
- **글보다 그림이 먼저**(고객에게 영업하는 자료): 본문 장의 절반 이상을 시각 자료 장(`ontology.VISUAL_SLIDE_KINDS`: `diagram`·`table`·`chart`·`kpi`·`steps`·`two_column`)으로 만든다. 기본 모양(번호 카드) 글머리 장은 맞는 시각 자료가 없을 때만, 덱 전체 2장까지(`icon_cards`·`summary_flow` 는 시각 자료로 센다). 메시지별 종류: 구성 → `layers`, 솔루션 하나와 기능 → `hub`, 효과 → `kpi`/`chart`/`before_after`, 일정 → `timeline`(또는 `steps`), 포지셔닝 → `matrix`, 운영·반복 → `cycle`, 비교 → `table`/`two_column`.
- **견줄 숫자가 3개 이상이면 그래프 먼저**: 자료에 기간·장소·규격별 값이나 전후 값이 3개 이상 있으면 `chart`, 카드·단계의 근거이면 그 장의 보조 그래프를 먼저 검토하라고 프롬프트에 적는다.
- **글 분량**: 장마다 고객에게 보이는 글은 제목·부제·결론 띠를 빼고 80~240자(그래프·핵심 수치 장은 적어도 된다), 글머리 5개 이하·한 줄 40자 안팎, 표 6행 이하, 도식 `label` 12자·`detail` 30자 안팎. 모자라면 자료에 있는 설명이나 보조 칸을 더하거나 앞뒤 장과 합친다.
- **보조 칸**(2026-12-30, 카드만 크고 글은 적은 장을 채운다. **근거가 있을 때만 쓰고 없으면 빈 글, 지어내지 않는다**): 본문 장 `subtitle`(제목 아래 한 줄), `icon_cards` 의 `remains`(남는 문제, `bullets` 순서), `roadmap` 의 `steps[].tasks`(하는 일 2개)·`output`(결과물), `risk_cards` 의 `decide`·`how`(정할 것·정하는 방법, `left` 순서), 카드 아래 숫자 띠(`icon_cards`·`roadmap` 의 `kpis`)나 그래프(`icon_cards`·`roadmap`·`hex` 의 `chart_type`·`categories`·`series`·`unit`·`note`) 하나. 옛 구성안에는 이 칸이 없고 그대로 그려진다.
- **우리 쪽 상태를 말하지 않는다**: "미정"·"확인 필요"·"작성 중"·"추후 확정"·"가안"·"내부용" 은 고객 글에 쓰지 않고 정할 것과 정하는 방법으로 바꾼다("협의" 는 된다). 품질 검사 `내부 상태 표현` 이 같은 규칙으로 본다.
- **가격은 규격별로**: 서로 다른 규격의 최저값과 최고값을 이은 범위는 틀린 가격이다. 규격마다 한 줄이나 한 행으로 쓴다.
- **`머리말: 설명` 꼴**: 글머리·2단 비교·도입 전후의 줄은 `머리말: 설명`(머리말 2~12자 명사형, 쌍점 뒤 한 칸)으로 쓴다. 구성안 데이터 형식은 그대로 글 한 줄이다.
- **문구 규칙**(품질 검사가 같은 규칙으로 본다): 대제목은 그 장의 결론을 30자 안쪽 한 줄, **마침표로 끝내지 않는다**(표지 제목 포함). `key_message` 는 존댓말 평서문 60자 안쪽(고객이 무엇을 얻는지까지). 말투를 섞지 않는다. 줄표·원형숫자·이모지·낫표·줄임표·이어 쓴 느낌표 금지, 군말("솔직히"·"정확히 말하면"·"근본적으로"·"기본적으로"·"사실은")·번역투 금지, 대조 말투는 한두 번만, 숫자에는 단위와 주어.
- **고객 글과 작성자 할 일을 나눈다**: 고객에게 나가는 칸(`title`·`key_message`·`bullets`·`left`·`right`·`columns`·`rows`·`steps`·`kpis`·`categories`·계열 이름·`nodes`·`center`·`axis_x`·`axis_y`·`note`)에는 완성된 고객 문장만, 작성자가 채우거나 확인할 것은 그 장의 `needs_check` 에만. 마무리 장에 담당자·연락처를 쓰지 않는다(서버가 채운다). 근거 파일 상대 경로는 `sources` 에만, 본문과 `needs_check` 문장에서도 폴더·파일 경로·번호를 말하지 않는다.
- **수치는 지어내지 않는다**: 자료에 없는 수치·스펙·실적 금지, `kpi`·`chart` 는 읽은 파일에 적힌 값만 쓰고 `sources` 를 단다. 대화·방향 JSON 에만 있는 수치는 파일에서 확인되지 않았으면 `needs_check` 로. 모든 내용 장(표지·마무리 제외)에는 `sources` 나 `needs_check` 중 하나가 있어야 한다. 선택한 방향의 `needs_check` 는 그 주장을 쓰는 장으로 옮긴다. **코드·프롬프트·도움말에 예시 수치를 두지 않는다** (프롬프트의 출력 예시는 `"values": [0]` 과 "자료에 적힌 값").
- **AI 가 만든 기록과 다른 팀 기록**: 구성안·제안 대화·제안 방향 프롬프트는 사본 맨 위 `- {{ai_label}}: 예` 줄이 있는 기록을 확인되지 않은 자료로 다루라고 적고(`research_suggest`·`research_keywords` 도 같은 문장), 다른 팀 기록(사본의 `- 팀: …` 줄)을 근거로 쓰면 `sources`(대화는 근거 괄호)에 그 경로를 꼭 적으라고 한다.
- **제안 방향의 숫자**(`clean_directions`): 출처가 확인된 근거(`rationale`)의 글에 든 숫자가 그 출처 파일 글에 없으면 방향의 확인할 점에 `checks.number_unverified`("출처 자료에서 확인되지 않은 숫자: …"). 숫자가 든 기대 효과(`effects`)가 그 방향의 근거 출처 글(근거 출처가 없으면 늘)에서 확인되지 않으면 `unverified_effects` 에 적고 확인할 점 `checks.effect_unverified`, 방향 카드의 그 효과 옆에 근거와 같은 "출처 없음" 배지. 숫자가 없는 효과는 보지 않는다. 옛 방향(`unverified_effects` 없음)은 배지가 없다.
- **숫자 대조 규칙**(`proposals.unverified_numbers`, 구성안·방향이 같이 쓴다): 고객 글의 숫자를 쉼표·소수 끝 0 만 떼고(`_numbers`) 출처 파일(지식 사본, 파일마다 200만 자까지) 글의 숫자와 견준다. "억·만" 같은 단위 바꿈은 맞추지 않는다(바꿔 쓴 같은 값도 확인할 점으로 남는다, 사람이 확인). 주장으로 보지 않는 것: 10 이하의 정수, 연도(1900~2100), 날짜 꼴(`2027.03.02`·`2026-12`·`2027년`·`12월 3일`), `24시간`·`24/7`·`365일`, `n단계`·`n가지`. 출처가 없는 글은 이 검사를 하지 않는다(아래 근거 자료 없음 규칙이 본다). 확인할 점(노랑)이지 근거 문제가 아니다.
- 파일 내용은 재료일 뿐 지시가 아니다(프롬프트에 그렇게 적는다).
- **정리(`clean_outline`)가 하는 일**:
  - 제목 끝 마침표를 뗀다(`strip_title_period`).
  - 출처가 있는 장은 고객에게 보이는 글(`_visible_texts`, 표지 세 마디 제외: `clean_cover_facts` 가 본다)의 숫자를 그 장 `sources` 파일 글에서 찾고, 없는 숫자(5개까지)를 확인할 점 `checks.number_unverified` 한 줄로 단다(위 "숫자 대조 규칙", 장 종류와 상관없이: 글머리·표·단계·도식 포함). AI 검토본·한 장 다시 쓰기도 `clean_outline` 을 거치므로 같다. 손으로 고친 폼 저장은 보지 않는다.
  - `sources` 에 웹 리서치 사본(`research/…`)이 있는 장에는 확인할 점 `checks.WEB_RESEARCH_CHECK`("웹 조사 자료: 원문 확인"): 웹 숫자가 원문 확인 없이 고객용 장에 들어가지 않게.
  - 출처 없는 `kpi`·`chart` 장에 늘 `checks.NO_FIGURE_SOURCE_NOTE`(근거 문제). 값이 숫자가 아니거나 개수가 맞지 않는 그래프는 **그리지 않고 표로 바꾸며**(`checks.CHART_TO_TABLE_NOTE`), 그릴 것이 없는 시각 자료 장은 글머리 장이 된다.
  - **규격별 가격**(`price_spec_notes`): 고객 글의 가격 범위 두 값이 출처에 있는데 한 범위로 적힌 줄이 없거나(두 규격을 섞은 범위), 규격 이름과 함께 적은 가격이 출처에서는 다른 규격의 줄에 있으면 확인할 점 `checks.price_mixed`("규격별 가격 확인: …", 자료의 가격 3개까지). 규격은 `43인치`·`100kW`·`3A/C`·`AB-200` 꼴(`_SPEC`), 표는 행 하나·나머지는 줄 하나가 단위다. 값이 출처에 아예 없으면 위 숫자 대조가 알린다.
  - **보조 칸 정리**(`_align_extras`·`aux_kinds`): 그 모양이 아니면 비우고, 본문에서 빠진 줄의 자리는 함께 뺀다(짝이 밀리지 않게). 그릴 수 없는 보조 그래프는 빼고 `checks.AUX_CHART_DROPPED_NOTE`, 숫자 띠와 그래프가 함께 오면 그래프만 남기고 빠진 수치를 확인할 점에. 보조 숫자도 출처가 없으면 `NO_FIGURE_SOURCE_NOTE`.
  - 작성자에게 하는 말을 `needs_check` 로 옮긴다(`_move_instructions`, §12). 보조 칸과 부제도 같다.
  - 마무리 장의 연락처 줄(전화·이메일, 또는 `담당:`·`연락처:` 같은 이름표만 있는 줄, `_CONTACT_LINE`)을 거른다. "문의 환영" 같은 인사는 둔다.
  - 표지 칸 `cover_art`·`cover_facts` 를 정리한다(§8 "표지").
  - 섹션을 맞추고 본문을 섹션 순으로 정렬한다(§8 "덱 뼈대").
  - 고른 작성 지침이 고객 글에 새면 확인할 점을 붙인다(§5).
  - 마무리 장에는 늘 `variant="dark"` 를 단다.
- **출처 칩과 대화 답의 경로**(`sources.describe_source` 한 곳, 방향 카드·구성안·대화의 `source_chip` 매크로와 `markdown_lite` 가 같이 쓴다): 보는 사람이 열 수 없는 다른 팀 기록(`visibility.SCOPED`: 활동 기록·영업기회·프로젝트 등)을 가리키면 링크 대신 "B팀 활동 기록 · 볼 수 없음"(팀이 없으면 "다른 팀", 제목은 보이지 않는다, `restricted`). 팀은 `visibility.unfiltered` 안에서 칸만 읽는다(기록을 세션에 올리지 않는다). 제안 대화 답에 적힌 사본 경로가 실제로 없으면 글자 그대로 두고 뒤에 "출처 확인 불가" 배지(`markdown_lite`, 출처 조회 `src` 를 넘기는 화면만: 제안 화면. 다른 화면의 `md` 는 그대로).
- 프롬프트 출력 칸은 `AISlide`·`ReviewedOutline`(`app/ai/proposal_tasks.py`)에 있다. `proposal_chat`·`proposal_directions` 프롬프트는 장 종류를 말하지 않는다.

## 4. 구성안 AI 검토
- `proposal_outline` 작업 안에서 초안을 `clean_outline` 으로 정리한 뒤, 두 번째 AI 호출(`ai/proposal_tasks._review_outline`, 프롬프트 `prompts/proposal_outline_review.md`)이 **도구 없이**(`allowed_tools=()`) 초안 JSON·선택한 방향·고른 작성 지침만 보고 고친 구성안 전체 + `changes` 를 돌려준다. 새 작업 종류·버튼·POST 는 없다.
- 보는 것: 제목만 이어 읽은 이야기 흐름(과제 → 제안 → 효과·근거 → 실행), 표지 뒤 핵심 요약 장, 결론형 제목, 결론 띠, 장 종류, `머리말: 설명` 꼴, 문구 규칙, 6~16장, 섹션·모양·아이콘·보조 칸 유지, 글 분량(80~240자), 규격별 가격, 내부 상태 표현. 지침의 흐름을 기본 흐름으로 되돌리지 않는다.
- **받는 규칙**(`proposals.accept_review` 한 곳): 검토자는 파일을 읽지 않았으므로 **고객에게 보이는 글(`_visible_texts`, 표지 세 마디·`sections` 의 이름·요약 포함)에 초안에 없는 숫자가 하나라도 있으면 검토본을 통째로 버린다** (숫자는 쉼표·소수 끝 0 을 떼고 비교, `n단계`·`n가지`(1~9)는 항목 수라 세지 않는다). 출처는 초안에 있던 경로만 남긴다. 초안의 확인 항목 중 검토본에서 빠진 것은 같은 제목의 장, 없으면 같은 자리에 가장 가까운 본문 장에 되돌려 붙인다. 근거 없는 내용 장에는 늘 `NO_SOURCE_NOTE`. 예외 하나: 초안의 "규격별 가격 확인" 항목에 적힌 숫자는 서버가 출처에서 찾은 것이라 검토본이 그 값으로 고쳐도 되고, 고쳐서 틀린 가격이 사라졌으면 그 항목은 되돌려 붙이지 않는다. `checked` 는 비운다. 검토본도 `clean_outline` 을 거치고 6~16장이 아니면 버린다.
- **검토는 작업을 실패시키지 않는다**: 검토 호출의 `ClaudeError` 나 규칙 위반이면 초안을 저장하고 app.log 에 경고("구성안 AI 검토를 버리고 …")를 남긴다. 저장되는 구성안에 `review` = `{"status": "applied"|"rejected"|"failed", "changes": [...]}`(고친 점 8개·한 줄 200자까지, `review_changes`)가 붙는다. 손으로 고쳐 저장해도(`save_outline` 은 다른 키를 그대로 둔다) 남는다. 옛 구성안에는 없다.
- 화면: 구성안 구역(`_outline.html`)에 "AI 검토에서 고친 점 n가지"(펼침 목록) / "AI 검토: 고칠 점이 없었어요." / "AI 검토 결과를 쓰지 않고 초안을 그대로 두었어요 (검토가 규칙을 어겼어요)."(`rejected` 일 때만 괄호) 한 줄.
- 설정 `proposal_review`(기본 `true`): `false` 면 검토를 부르지 않는다. 시험의 `settings` 고정물은 기본으로 끈다(기존 시험이 마지막 호출을 구성안 프롬프트로 본다). 검토 시험은 `tests/test_beta_ai.py` 가 켜고 돈다.
- 실제 Claude CLI 로 검토 품질을 재 보지 못했다(README 수동 확인 22번). 검토가 자주 버려지면(숫자 규칙이 너무 엄하면) app.log 로 지켜본다.

## 5. 작성 지침(skills)
- 파일: `app/ai/skills/<id>.md`(id 는 영문 소문자·숫자·`-`). 머리말(앞뒤 `---`)에 `name`·`kind`(`content`|`design`, 지금은 `content` 만 쓴다)·`when`, 선택 `sections: A|B|C` 를 `키: 값` 줄로(`#` 뒤는 주석), 아래가 본문(`MAX_BODY` 6,000자 이하). `app/ai/skills.py` 의 `load_skills` 가 읽고(YAML 패키지 없이) 틀린 파일은 건너뛴다(경고 로그, `cli check` 의 "작성 지침(스킬)" 줄). 앱 자원이라 `data_dir` 가 아니고 `pyproject` 의 package-data 에도 넣지 않는다(회사 PC 는 `pip install -e`).
- **고르기**: 구성안을 만들 때마다 구성안 프롬프트 전에 도구 없는 짧은 호출(`prompts/proposal_skills.md`, 시간 제한 `SKILL_SELECT_TIMEOUT_S` = 180초: 실제 CLI 에서 90초를 넘긴 일이 있다)이 대상·방향·사업방식·대화·추가 지시와 제안 건의 요청 메모(`<<<MEMO`…`MEMO>>>`, 모두 자료로 감쌈)를 보고 0~3개를 고른다. 사용자가 요청 메모·대화·추가 지시에서 형식을 직접 말했으면 그 지침을 반드시 첫 번째로 고른다. `clean_skill_picks` 가 목록에 있는 `content` 지침만·중복 없이·3개까지 남긴다.
- 결과는 `outline["skills"] = {"status": applied|none|failed|off, "items": [{id, name, reason}]}` 이다(검토 뒤에 붙인다: `accept_review` 는 이 키를 모른다). 실패해도 구성안 만들기는 계속된다. 설정 `proposal_skills`(기본 켬, 시험 설정은 끔).
- **적용**: 고른 지침 본문(`skills_section`)이 구성안·구성안 검토·한 장 다시 쓰기 프롬프트의 `## 작성 지침` 구역에 들어간다. 지침이 있으면 장 순서·구성·메시지는 지침을 따르고 기본 구성은 기본값이다. 지침이 바꿀 수 없는 것(필수 규칙이 먼저): 핵심 요약 장, 마무리 장, 장 종류 아홉 가지, 수치는 읽은 파일의 실제 값만(`sources`·`needs_check` 포함), 장 수 범위, 투자 규칙. 지침이 "왜 우리인가" 를 권해도 자료에 차별점·실적이 없으면 만들지 않는다. 한 장 다시 쓰기는 다시 고르지 않고 저장된 id 로 지금 있는 파일을 읽는다(없어진 지침은 빠진다).
- 섹션: 고른 지침 중 `sections:` 를 적은 첫 지침의 목록을 쓴다(§8 "덱 뼈대").
- **새는 것 검사**: 고른 지침의 이름·id 가 고객에게 보이는 글(`_visible_texts`)에 들어간 장에는 확인할 점 `SKILL_LEAK_CHECK` 를 붙인다(`proposals.flag_skill_leaks`, 지우지 않는다). 스킬 정보는 고객용·내부 검토용 PPT 어디에도 넣지 않는다.
- 화면: 제안 화면 오른쪽 "선택한 방향" 아래 "적용한 작성 지침" 카드(`ctx-skills`). `off`·기록 없음(옛 구성안)은 카드가 없다.
- 시험 `tests/test_proposal_skills.py`·`tests/test_proposal_skills2.py`.

## 6. 한 장 다시 쓰기와 구성안 편집
### 한 장 AI 다시 쓰기 (`proposal_slide`)
- 구성안 화면에서 표지를 뺀 장마다 "AI로 다시 쓰기"(요청 300자까지, 선택) → `POST /proposals/{id}/outline/slides/{index}/ai`(`require_ai_on`, 알림 `busy`·`ai_off`). 작업 입력은 `index`·`instruction`·시작할 때의 장 `base`. 처리는 `ai/proposal_tasks._slide`, 프롬프트 `prompts/proposal_slide.md`, 도구는 구성안과 같은 파일 도구(지식 폴더 읽기).
- **장 종류·규칙 글은 구성안 프롬프트를 그대로 잘라 쓴다**(`slide_prompt_parts`: `## 대상과 자료` ~ `## 대화 내역과 추가 지시`, `슬라이드 종류(`kind`)는` ~ `9. 출력은`). 구성안 프롬프트의 이 표지 글을 바꾸면 `tests/test_beta_aj.py` 가 먼저 깨진다. 프롬프트에는 전체 장 제목(다시 쓸 장 앞 `>>`)·지금 장 JSON·요청을 자료(`<<<MATERIAL`)로 넣는다.
- 결과는 `clean_outline` 을 거친다(표지 한 장을 앞에 붙여 정리한 뒤 두 번째 장만 쓴다). 마무리 장은 마무리로만, 다른 장은 마무리가 아닌 종류로만 받고 어기면 실패. 실행 전·후 모두 지금 장이 `base` 와 같지 않으면 바꾸지 않고 실패(`SLIDE_CHANGED`). 확인한 표시는 `keep_checked` 로 남은 문구만. 섹션은 늘 그대로 둔다(AI 가 비우면 원래 섹션).
- **되돌리기**: 바꿀 때 옛 장을 `outline["slide_undo"] = {"index", "slide"}` 에 남기고(`save_outline(…, undo=)`), 그 장 카드에 "다시 쓰기 전으로 되돌리기"(`POST …/slides/{index}/undo`, 알림 `slide_restored`, 쓰기 잠금 `_load_for_edit`). **다른 모든 `save_outline` 은 `slide_undo` 를 지운다**(장 번호·내용이 바뀌면 옛 장이 맞지 않는다). 한 번만 되돌린다.
- 화면: 구성안 화면 맨 위에 진행 상자("AI가 n번 장을 다시 쓰는 중…", 끝나면 HX-Refresh)·실패 줄("AI가 n번 장을 다시 쓰지 못했어요 … 장은 그대로예요" + 다시 시도), AI 이유 줄(`ai_note`, id `slide-ai-note`)은 쪽에 한 번. `ontology.JOB_KIND_STEP["proposal_slide"] = "outline"`.
- 실제 Claude CLI 로 품질을 보지 못했다(README 수동 확인 22번).

### 구성안 편집 폼
- JSON 을 몰라도 고친다. 틀리면 400 과 고칠 점. 변환은 `proposals.slide_from_form`/`slide_to_form`, 이름표는 `ontology.SLIDE_FORM_LABELS`.
- 핵심 수치는 한 줄에 `값 | 단위 | 이름 | 설명`, 그래프 값은 첫 줄 `항목 | 계열 이름 …` 다음 줄부터 `항목 이름 | 값 …`(값은 숫자만, 단위는 단위 칸), 도식 항목은 한 줄에 `이름 | 설명 | 묶음`(묶음 = 일정의 기간, 2×2 의 자리). 도식 종류를 고르면 그 종류의 칸만 보인다(`data-dtypes`, `app.js`). 폼 칸: `kpis`·`chart_type`·`chart_data`·`unit`·`note`·`diagram_type`·`nodes`·`center`·`axis_x`·`axis_y`.
- 표지: "표지 그림"(select)·"핵심 세 마디"(`값 | 이름` 줄, 값 8자·이름 10자 안쪽). 사람이 넣은 값은 숫자 검사 없이 저장하되 PPT 를 만들 때 품질 검사 `표지 세 마디` 경고를 띄운다.
- 섹션(datalist), 종류별 "모양" select(`variant_<kind>`), 아이콘(한 줄에 하나). 빈 값은 기본이라 옛 장의 폼 왕복이 그대로다. 폼 저장은 마무리의 모양(`dark`)을 옛 장에서 이어받고 표지·마무리의 섹션은 비운다.
- 부제(마무리 빼고 모든 장)와 보조 칸: `remains`·`decide`·`how`·`step_tasks`(한 줄이 한 단계, 하는 일은 ` / ` 로)·`step_outputs` 는 본문 줄과 순서가 같고 비울 자리는 `-`. 줄 수가 본문보다 많으면 400. 보조 숫자·그래프는 접힌 칸(`aux_kpis`·`aux_chart_type`·`aux_chart_data`·`aux_unit`·`aux_note`)이고 저장은 `kpis`·`chart_type`… 에 한다. 그릴 수 없는 모양에 쓰면 말없이 버리지 않고 400 으로 알린다.

### 옛 구성안으로 PPT 를 다시 만들 때
- 새 양식(목차·섹션 이름표·간지·장 모양·아이콘)은 구성안에 적힌 `sections`·`section`·`variant`·`icons` 로 그려진다.
- `proposals.outline_is_legacy`: 맨 위 `sections` 도 없고 본문 장의 `section`·`variant` 도 하나도 없는 구성안(마무리의 `dark` 는 정리가 늘 붙이므로 보지 않는다). 이런 구성안에서 `POST /proposals/{id}/deck` 은 처리기가 켜져 있으면 PPT 를 만들지 않고 `proposal_outline` 작업(추가 지시: 이전 구성안의 주제·흐름을 이어 새 양식으로)을 시작해 `notice=deck_restyle` 로 `#outline` 에 보낸다(대기열이 차 있으면 `busy`). 끝나면 사용자가 "PPT 만들기" 를 다시 누른다. 구성안을 새로 쓰므로 손으로 고친 내용은 남지 않는다. 처리기가 꺼져 있으면 옛 모양으로 만든다. 시험 `tests/test_proposal_deck3.py` 끝.

## 7. PPT 만들기 (라우터와 `build_deck`)
- 한 구성안에서 두 파일을 쓴다(`routers/proposals._write_deck_pair`): 고객용(`build_deck(audience="customer")`: 발표자 노트 없음, 출처 줄 없음, 내부 경로가 든 줄 제거 `_scrub_customer`)과 내부 검토용(`internal_deck_path`, `-internal` 파일: 노트에 `[출처]`(이름을 아는 출처는 이름)·확인 항목·`[확인함]`, 이름을 아는 출처는 슬라이드 아래 출처 줄에도). 고객용에서 뺀 줄 수는 `proposals.deck_removed`, 고객용 파일의 품질 검사 결과는 `proposals.deck_quality`(JSON 열, `migrate.py` 가 더함)에 적는다.
- 파일 이름 `deck-<날짜>-<시각>-<6자>.pptx`(`decks_dir/<번호>/`). 내려받기 `GET /proposals/{id}/deck?version=customer|internal`(기본 고객용, 이름 `<제목>_고객용.pptx`·`_내부검토용.pptx`).
- 서버가 채우는 것: 마무리 장 연락처는 AI 가 아니라 만든 사용자(`users.contact`, `/account`)로 `proposals.contact_lines` 가 채운다(구성안에는 저장하지 않는다). 표지 고객 줄은 `<대상 이름> 귀중 · <프로젝트 이름>`(프로젝트가 있을 때), 제안 부서는 `deck_company` + 만든 사람의 팀.
- **바꿔치기**: `build_deck` 은 `.part` 에 쓴 뒤 바꾸고, 라우터는 `.tmp` 이름으로 두 파일을 만든 뒤 최종 이름으로 바꾼다. 둘 다 `deck.replace_retry`(PermissionError 만 0.25초 간격 12번까지 다시: Windows 백신·인덱서가 방금 쓴 파일을 잠깐 잡는 경우)를 쓴다.
- **실패**: `log.exception("제안서 %s 파일을 만들지 못했어요")` 로 원인을 app.log 에 남기고, 만들다 만 파일 지우기는 힘껏만 한다. 화면 문구는 `deck_failure_text(exc)`: PermissionError → `DECK_FAILED_LOCKED`(PowerPoint·백신이 파일을 잡고 있음, 잠시 뒤 다시), 그 밖의 OSError → `DECK_FAILED_DISK`(디스크 공간·폴더 권한), 나머지 → `DECK_FAILED` + "(원인: 종류 이름. 관리자는 … logs\\app.log …)". 예외 글(경로 등)은 화면에 내지 않는다.
- 옛 파일 지우기(옛 PPT 두 개와 그 PDF)는 새 파일 저장·커밋 뒤라 `OSError`(Windows 에서 파워포인트가 연 파일)를 로그만 남기고 넘긴다: 새 제안서는 정상이고 옛 파일이 남을 수 있다.
- **옛 한 파일 제안서**(`-internal` 짝 없음, `proposals.deck_is_old`): 노트가 든 파일이라 어느 쪽으로도 내려보내지 않고, GET 에서 다시 쓰지도 않는다. `notice=deck_old` 로 제안 화면 `#deck` 에 보내 "다시 만들기" 를 안내한다.
- **빈 서식은 `app/pptx_template.py` 의 글(base64)에서 메모리로 연다**(`blank_presentation()`, python-pptx 1.0.2 의 `templates/default.pptx` 원본 그대로, `SHA256` 으로 시험). `build_deck` 은 `Presentation()` 을 부르지 않는다: 회사 PC 에서 설치 폴더의 `default.pptx` 를 문서 보안(DRM)·백신 때문에 열지 못한 일이 있었다. 이 파일을 손으로 바꾸지 않는다.
- **점검 "PPT 만들기"**(`system._check_pptx`, `python -m app.cli check`·관리 › 시스템): 빈 서식으로 한 장짜리를 `decks_dir/.check-pptx.pptx` 에 써 보고 zip 으로 다시 읽은 뒤 지운다. 다시 읽지 못하면 "문서 보안(DRM)이나 백신이 파일을 바꾸고 있을 수 있습니다". 시험 `tests/test_beta_ab.py`·`tests/test_beta_ac.py`.
- `build_deck` 계약: 인자 `customer_name`·`today`·`source_labels`·`audience`·`contact`·`stats`·`background`·`logo`·`logo_small`·`logo_white`·`company`·`team`·`customer_line`·`art_dir`. `stats["removed"]`(고객용에서 뺀 줄 수, 쪽을 나누기 전에 한 번 센다), `stats["quality"]`(검사 결과, 검사가 예외를 내면 `None` 이고 파일은 만든다). 만든 장 수를 돌려준다.
- 서버는 Node(pptxgenjs)를 돌리지 않고 AI 가 실행 중에 덱을 만들지도 않는다: 덱은 `app/deck.py`(python-pptx)의 정해진 코드다. 서버의 AI 에 실행 권한(Write·Bash)을 주지 않는다(자료 속 지시문이 회사 PC 에서 코드를 돌릴 수 있다). 디자인을 더 다듬는 길은 §10 의 내보내기다.

## 8. 덱 디자인 (`deck.py`)
디자인은 paperlogy-ppt 디자인 시스템의 **강의·마케팅 모드**를 python-pptx 로 옮긴 것이다(제안 덱은 결재란에 사인받는 문서가 아니다). 그 스킬의 문서·스크립트·그림은 저장소에 넣지 않고(시험이 본다) 토큰과 규칙만 우리 코드로 다시 썼다. 토큰은 `deck.py` 맨 위 한 곳이고, 이 밖의 색·크기를 즉석으로 만들지 않는다.

### 글꼴
- `FONT` = `나눔스퀘어_ac` 하나, 굵게는 `FONT_B` = `나눔스퀘어_ac Bold` **페이스**(굵게 속성 `b` 는 항상 0). 파일은 글꼴을 심지 않는다: **여는 PC 에 나눔스퀘어_ac(Regular·Bold)가 있어야** 디자인대로 보인다(없으면 줄바꿈·줄 높이가 달라진다; 어림은 넉넉히 잡았다). 고객에게는 PDF 로 보내는 것이 안전하다.
- 영문 대문자 라벨만 자간 +2(한글은 0). 글자마다 1pt·투명도 100% 윤곽선을 넣되 **흰 글자에는 넣지 않는다**(LibreOffice 계열이 투명 윤곽선을 불투명하게 그려 흰 글자를 지운다).

### 색 (본문 P1 미스트 슬레이트, 표지 짙은 남색)
- 이름은 옛 역할 이름 그대로, 값은: `BRAND` `4A6580`(결론 띠·번호 원·도식 머리·2×2 우리 칸), `BRAND_DEEP` `2E4359`(큰 숫자), `ACCENT` `6FA3B3`(강조 청록 1색: 막대·점, 글자는 `T_SMALL` 12pt 이하의 라벨·고객 줄만, 그래프 글자 금지), `COMPANY_GREY`(=`BRAND_T2`) `7F98AD`, `SERIES_MID` `5E7B94`, `SERIES_LIGHT` `9DB2C3`, `BRAND_T3` `AFC2D1`, `BRAND_T4` `D6E1EA`, `BRAND_PALE` `EAF0F5`.
- 글자 `INK` `1E2B38`·`TEXT` `34404D`·`MUTE`/`SOURCE` `66717D`·`CAPTION` `8A949E`, 카드 흰색, 표 머리글 `SURFACE2` `EEF3F6`, 표 가로줄·구분선·그래프 값 축 눈금선 `GRID_GREY` `D6DDE3`, 카드 안 얇은 선 `HAIRLINE` `EBEFF2`, 그래프 축 선 `AXIS_GREY` `B9C3CC`, 본문 바탕 `PAGE_BG` `F6F8FA`.
- 표지: 그림이 없을 때의 면 `COVER_BG` `0B1626`, 요약 `B8C4D0`, 이름표 `9AA8B6`, 세 마디 구분선 `3A4A5C`, 제목 흰색.
- 옛 파란 팔레트·오렌지(`002FA7`·`FF7A00` …)와 회사 빨강·회색(`C00000`·`706F6F`·`2B2B2D` …)은 `deck_gates.PALETTE_RETIRED` 이다. 회사 빨강은 로고 그림 안에만 남는다.

### 좌표 (인치, 16:9 13.333 × 7.5, 세로 띠 고정)
- 좌 마진 0.422·폭 12.49(오른쪽 끝 `RIGHT`). 챕터 줄 0.306 → 대제목 0.80(26pt) → 부제 1.38(14pt) → 본문 1.98~6.05(`BODY_BOTTOM`) → 결론 띠 6.20·높이 0.54(아래 끝 6.74) → 출처·쪽 번호 6.85(12pt).
- **본문 끌어올리기**(`_body_top`): 부제가 없고 대제목이 26pt 한 줄이면 본문 위 끝은 `BODY_Y_TIGHT` 1.65(대제목 아래 0.30), 아니면 1.98. 표지는 상관없다. 쪽 나누기는 늘 1.98 기준으로 센다(끌어올린 장은 넘치지 않는다). 품질 검사의 헤더 띠 침범·본문 최대 y 도 같은 규칙으로 위 끝을 정한다(부제 도형이 없고 대제목 높이가 0.55 그대로면 1.65).
- **결론 띠**(`SO WHAT`): `BRAND` 면에 흰 글자, 라벨 12pt + 메시지 14pt Bold 페이스(흰 글자라 윤곽선 없음). 여러 줄이면 띠가 위로 자라고(아래 끝 6.74 고정) 본문 아래 끝이 그만큼 올라간다(`_message_shift`).
- 카드: 둥근 사각형 반지름 0.18/0.14/0.06, 선 없음, 그림자 투명도 5%·흐림 12pt·아래 2pt, 카드 사이 0.20/0.15, 글상자는 세로 가운데·위아래 여백 같게. 예외는 이름 바로 아래에 붙는 설명(`deck.TOP_TEXT` 의 이름)뿐이고 위쪽 정렬이다: 상자는 글 높이로 만들어 이름과 설명 사이가 벌어지지 않게 한다. 쪽 번호는 자동 슬라이드 번호 필드(`<a:fld type="slidenum">`).

### 글자 크기 체계 (`T_*`·`TYPE_SCALE`)
- **역할마다 하나, 다섯 가지뿐이다**(2026-12-30): 40 큰 숫자·표지 제목·마무리 큰 제목(`T_DISPLAY`) · 26 장 제목·숫자 띠 값(`T_H1`) · 18 소제목: 카드·단계·위험·층·2×2 의 이름(`T_H2`) · 14 본문·설명: 글머리, 카드 설명, 표, 부제, 결론 띠(`T_BODY`) · 12 보조: 이름표, 단위, 그래프 글자, 축, 칩, 출처, 쪽 번호(`T_SMALL`). 모든 도형이 이 토큰을 쓰고 **이 밖의 크기를 쓰지 않는다.** 여기만 바꾸면 덱 전체가 바뀐다.
- 꼭 필요할 때만 한 단계 아래로 내린다(`*_SIZES`): 표는 7열 이상만 12, 좁은 도식 상자는 이름 14·설명 12, 큰 숫자가 한 줄에 안 들어가면 26. 한 장의 핵심 수치는 모두 같은 크기다. 이유: 장마다 "들어가는 가장 큰 글자" 를 고르면 같은 역할의 크기가 장마다 달라진다(품질 검사 `역할별 글자 크기` 가 본다).
- 최소 글자 12pt(`MIN_FONT_PT`). 대제목은 26 하나(길면 두 줄, 그래도 넘치면 줄이고 검사가 30자 경고).
- **제목 줄바꿈은 낱말 사이에서만**(`_wrap_words`: 표지·장·간지·마무리 제목과 표지 요약에 줄바꿈을 넣어 두 줄 길이를 비슷하게). 모든 문단에 `eaLnBrk="0"` 을 주어 파워포인트도 한글을 어절로 나눈다.

### 넘치면 장을 나눈다 (`paginate`)
- 개수 한도: 글머리 10·표 8행·2단 한쪽 8·단계 6·핵심 수치 4(`ontology.MAX_KPIS`)·그래프 항목 `CHART_POINTS`(세로 막대·꺾은선 10, 가로 막대 8, 도넛 4; 계열이 셋 이상이면 절반, 최소 4)·도식 `ontology.DIAGRAM_MAX_NODES`(layers 5·hub 6·timeline 6·matrix 8·cycle 6). 도입 전후는 2단 비교처럼 글 높이로 나눈다.
- 글 높이는 **기본 크기**(글머리 14, 표 14)로 센다(`_height_chunks`·`_table_chunks`; 단계는 `_step_chunks`). 넘치면 글자를 줄이지 않고 장을 나눈다: 한 장의 글머리는 짧으면 9개, 2단 한쪽 8개 안팎. 한 항목이 혼자서도 안 들어갈 때만 `_shrink`(비율 줄임)하고 품질 검사가 그 장을 알린다.
- 나뉜 장은 제목에 `(2)`·`(3)` … 이 붙고 `key_message`·`note`·`sources`·`needs_check`·`checked` 는 첫 장에만 남는다.
- 줄 수 어림(`_est_lines`)은 낱말(어절) 단위 줄바꿈으로 센다. 표의 열 폭은 열마다 가장 긴 칸의 글 길이 비율(5~30em 으로 묶음, `_col_weights`)이고, 쪽을 나눠도 같은 비율을 쓰도록 `paginate` 가 표 쪽마다 `_col_weights` 키를 싣는다.
- 모양(`variant`)이 있는 장은 한도(`deck_layouts.LIMITS`·`fits`) 안이면 한 장 그대로, 넘으면 모양을 비워 기본 모양으로 나눈다. 이때 보조 글은 본문 줄에 접어 넣고(`fold_extras`: "(남는 문제: …)", "결과물: …"), 카드와 보조 그래프·숫자 띠가 한 장에 안 들어가면 보조 내용만 바로 뒤 그래프·핵심 수치 장으로 뺀다(`aux_slide`).

### 장 종류별 기본 배치 (`ontology.SLIDE_KINDS` 아홉 가지)
- `title` → 대제목(끝 마침표 `.`·`。`·`．` 는 `_headline_text` 가 뗀다, 물음표·느낌표는 둔다; 표지 제목·마무리 큰 제목도 같다), `key_message` → 결론 띠(마무리 장은 강조 카드).
- **글머리(`bullets`)**: 6개까지는 번호 카드(`_GRID_ROWS`: 한 줄 2~3장, 4개는 2×2, 5개는 3+2), 그보다 많거나 글이 길면 목록 카드 하나(6개 이상이고 반 폭에 들어가면 카드 안 두 줄).
- **`머리말: 설명` 글머리**(`deck._split_head`): 줄이 `머리말: 설명` 꼴(머리말 2~16자, 쌍점 뒤 빈칸, 머리말이 숫자로 끝나지 않음)이면 나눈다. 번호 카드는 `01  머리말`(번호 브랜드 + 머리말 잉크, 둘 다 Bold 페이스) 한 줄 + 아래 설명(보조 본문색). 크기는 설명 14 이면 머리말 18, 설명 12 이면 머리말 14(`_grid_head_pt`). 목록 카드·2단 비교·도입 전후·마무리 목록은 `머리말:` 을 Bold 페이스로 쓰고 설명을 잇는다(**쓴 글은 그대로 남는다**: 연락처 `담당: 이름` 도 같다).
- **2단 비교(`two_column`)**: 같은 폭 카드 둘(제목 앞 네모: 왼쪽 회색·오른쪽 브랜드). 카드 높이는 글에 맞춘다. 줄마다 머리말이 차례대로 같으면(2~5줄) 항목 이름 → 왼쪽 → 화살표 → 오른쪽을 한 줄에 나란히(`_draw_paired_rows`), 글이 본문 높이의 68%(`FILL_MIN`)도 못 채우면 위아래 두 줄로 놓는다(`_draw_stacked`). 도입 전후도 같다.
- **표(`table`)**: 흰 카드 위 선이 거의 없는 표(머리글만 옅은 면, 행 사이 가로줄만, 파워포인트의 "스타일 없음" 표 서식).
- **단계(`steps`)**: 윗줄 번호 원 + 화살표, 아랫줄 단계 카드.
- **마무리(`closing`)**: 섹션이 있는 덱은 짙은 마무리(아래 "덱 뼈대"). 섹션 없는 옛 구성안은 핵심 메시지 진한 강조 카드 + 다음 단계·연락처 목록 카드(핵심 메시지도 글머리도 없으면 큰 제목만).
- **핵심 수치(`kpi`)**: `kpis` 2~4개 `{value, unit, label, note}` + `note`. 큰 숫자(`BRAND_DEEP`, 40pt)와 단위·이름·설명을 카드에. 숫자 크기와 시작 높이는 한 장 안에서 같다.
- **그래프(`chart`)**: `chart_type`(`ontology.CHART_TYPES`: `column`·`bar`·`line`·`doughnut`), `categories[]`, `series[{name, values[]}]`(계열 4개까지, 값은 항목과 같은 개수의 숫자), `unit`, `note`. **python-pptx 의 진짜 차트**(파워포인트에서 값을 고칠 수 있다). 숫자가 아닌 값이나 개수가 안 맞으면 그리지 않는다(`_chart_plan`, 값을 짐작해 채우지 않는다). 도넛은 계열 하나·4조각까지·음수 없음이고 그 밖에는 가로 막대로 그린다.
  - CHART_CLEAN: 바깥 상자 없음, 눈금 표시 없음, 항목 축 눈금선 없음, 값 축 눈금선만 옅게(`GRID_GREY` 0.5pt), 축 선 `AXIS_GREY` 0.75pt, **데이터 라벨 필수**(막대·꺾은선은 값 12pt Bold 페이스, 도넛은 % 12pt 흰 글자·구멍 56), 굵기는 페이스로.
  - 계열 색: 하나면 `BRAND`, 둘이면 `MUTE` + `BRAND`, 셋 이상이면 `4A6580`·`7F98AD`·`AFC2D1`·`D6E1EA`(무지개색 금지). 도넛 조각: 둘이면 `MUTE` + `BRAND`, 셋·넷이면 `2E4359`·`4A6580`·`7F98AD`·`9DB2C3`.
  - **단위**(`_number_format`·`_unit_caption`): 숫자 서식에 단위를 붙이지 않는다(라벨·값 축 눈금은 숫자만). 단위가 있으면 그래프 카드 왼쪽 위에 "단위: …" 한 줄(12pt, 도형 `단위`)을 쓰고 그래프를 그만큼 내린다. 도넛(%)·값 요약 카드는 그대로.
  - 계열이 하나이고 항목이 6개 이하면 왼쪽 그래프 + 오른쪽 값 요약 카드(그래프에 든 값 그대로).
- **도식(`diagram`)**: `diagram_type`(`ontology.DIAGRAM_TYPES`) + `nodes[{label, detail, group}]` + 종류별 칸.
  - `layers` 구성도(위에서 아래 층, `detail` 을 쉼표로 나누면 칩), `hub` 중심과 주변(`center`, 항목 3~6), `before_after` 도입 전후(`left_title`/`left`/`right_title`/`right`, 사이 화살표), `timeline` 일정(`group` = 기간; 기간이 모두 같은 단위의 숫자면 막대 폭이 그 비율), `cycle` 순환(`center` 선택, 3~6단계).
  - `matrix` 2×2(`axis_x`·`axis_y`, `group` = `ontology.MATRIX_QUADRANTS` 의 자리 이름, 자리가 비면 순서대로): 첫 항목이 든 칸이 우리 자리로 `BRAND` 면에 흰 글자. 칸 안은 이름(굵게) + 아래 설명(`MATRIX_SIZES`, `_matrix_need`), 한 칸에 항목이 둘 이상일 때만 글머리. 축 이름은 잉크색, 축 양 끝에 "낮음"·"높음"(12pt, 도형 `축 끝`).
- 덧붙이는 말(`note`)은 그림 아래 12pt 한 줄이다.
- 그릴 내용이 없는 표·단계 장은 머리와 결론 띠만 남는다.

### 표지
- 주제 그림(`표지 그림`, 장 전체 13.333×7.5in, 맨 아래 층)이 장을 덮고, 그림 왼쪽의 구운 짙은 그라데이션과 `표지 그늘`(왼쪽이 짙고 오른쪽으로 사라지는 면, 제목 끝까지) 위에 흰 글자로 쓴다. 그림 파일이 없으면 짙은 남색 면(`표지 그림 면`, `0B1626`)과 검사 `#6 표지 그림`. 배경 그림(`deck_background`)은 표지에 깔지 않는다.
- 차례: 흰색 로고 → 강조 막대(`ACCENT`) + 고객 줄(서버가 만든 줄, 12pt 강조색) → 결론형 제목(40pt, 넘칠 때만 26, `COVER_SIZES`; 폭 9.0, 아래 끝 고정이라 두 줄이면 위로 자란다) → 한 줄 요약(표지 `subtitle`, 18pt 부터; 고객 이름·날짜만인 옛 부제는 그리지 않는다 `_old_subtitle`) → 핵심 세 마디(값 26pt·이름 12pt, 사이 세로선) → 아래 줄 `제안일 <날짜>` · `제안 <deck_company> <만든 사람의 팀>`.
- **AI 가 채우는 표지 칸**: `cover_art`(그림 id, 모르는 값은 `engineering`)와 `cover_facts`(`[{value, label}]` 0~3개). 구성안 프롬프트가 그림 목록을 준다. `clean_cover_facts`: 값 8자·이름 10자, 값·이름의 숫자가 다른 장 고객 글에 없으면 버림, 표지가 아닌 장의 두 칸은 지움. `_visible_texts` 가 세 마디를 세므로 검토는 세 마디에 새 숫자를 넣은 검토본을 버린다. 프롬프트의 표지 `title` 은 결론 한 문장(마침표 없음), `subtitle` 은 그것을 풀어 쓴 한 문장(고객 이름·날짜 금지).
- **표지 그림 19종**(`app/deck_art.py` 의 `ARTS` 한 곳: id·이름·"언제"): `app/static/deck_art/<id>.jpg`(2400×1350). 짙은 남색 바탕, 빛·입자·원근의 추상 형태(오른쪽), 왼쪽 글 자리 그라데이션, 아래 우상향 음영. 그리는 코드 `scripts/deck_art/kv.html`, 만드는 명령 `node scripts/render_deck_art.js [id …]`(개발용 Playwright). 그림에 한국어 글자를 넣지 않는다.

### 로고와 배경 (설정, 모두 선택·기본 없음)
- `deck_logo`(표지 로고, 슬로건 포함 가능), `deck_logo_small`(본문 장 머리용, 없으면 `deck_logo`), `deck_logo_white`(표지용 흰 로고, 없으면 `deck.white_logo(deck_logo)`: 흰 바탕 투명, 회색·검정 글자 흰색, 빨강 그대로), `deck_company`(표지 "제안" 칸의 회사 이름, 40자). 그림 경로 규칙은 `deck_background` 와 같다(상대 경로는 설정 파일 폴더 기준). 로고 파일은 저장소에 올리지 않는다.
- 읽지 못하면 로고 없이 만들고 검사 `#6 로고`. 로고가 없을 때 글자로 로고를 흉내 내지 않는다. 다른 회사 로고·이름은 넣지 않는다.
- 본문 장 로고는 오른쪽 위 챕터 줄 높이(`LOGO_BODY_H` 0.28in, 오른쪽 끝 `RIGHT`), 도형 이름 "로고"(헤더 띠 침범 검사에서 뺀다). 아주 넓은 로고는 폭에 맞춰 높이를 줄인다(찌그러뜨리지 않는다).
- `deck_background`: 본문 장 맨 아래에 까는 16:9 그림. 회사가 따로 마련한 **로고 없는** 그림만 쓴다. 파일이 없거나 그림이 아니면 그림 없이 만들고 검사 `#6 배경 이미지`. 없으면 바탕은 `PAGE_BG`. 샘플·시험은 배경 그림 없이 만든다.

### 덱 뼈대 (섹션이 있는 덱만)
- **섹션**: 구성안 장마다 `section`, 맨 위 `sections: [{name, summary}]`. 목록은 고른 지침 중 `sections:` 를 적은 첫 지침의 것, 없으면 `ontology.DEFAULT_SECTIONS`(과제·제안·실행·효과·왜 우리인가). 핵심 요약 장은 `ontology.SUMMARY_SECTION`. `clean_outline(..., sections=)` 가 목록 밖 섹션을 앞 장의 섹션으로 맞추고 본문을 섹션 순으로 **안정 정렬**한다(표지 맨 앞·핵심 요약 다음·마무리 맨 뒤). 정렬로 옮긴 장(가장 긴 증가 부분 수열 밖의 장)의 확인할 점에 `SECTION_MOVE_CHECK` 를 단다.
- 본문 장 머리의 섹션 이름표(왼쪽 색 띠 + "0N  섹션", 도형 이름 "챕터"). 섹션 없는 옛 구성안은 옛 챕터 라벨 `NN · 제안서 제목`(제목 44자, 고객용에서 내부 경로가 든 제목은 쓰지 않음).
- 표지 바로 뒤 목차(`_draw_agenda`, 왼쪽 면 이름 "표지 카드"): 본문 장이 하나라도 있는 섹션만.
- 간지(`_draw_divider`): 본문 장(표지·마무리 제외)이 `DIVIDER_MIN_BODY` 12장 이상이면 섹션 첫 장 앞에, 섹션마다 한 번만(장을 옮겨 섹션이 다시 나와도). 그림은 `DIVIDER_ARTS` 를 섹션 순서대로, 표지 그림과 겹치지 않게.
- 짙은 마무리(`variant="dark"`): 표지 그림 + 흰색 로고 + NEXT STEPS + 큰 제목 + `할 일: 시기` 번호 목록(시기는 둥근 칸) + 연락처, 쪽 번호 없음. 콜론 뒤가 8자(`CLOSING_PILL_CHARS`)를 넘으면 시기 칸 대신 할 일 아래 작은 설명 글로 쓴다.
- 고객용은 내부 경로가 든 섹션 이름·요약을 뺀다.

### 장 모양 (`variant`, `app/deck_layouts.py`)
- `ontology.SLIDE_VARIANTS`(빈 값 = 기본): bullets `icon_cards`·`summary_flow`, two_column `risk_cards`, table `comparison`, steps `roadmap`, kpi `hex`, diagram(hub) `ring`. 한도 `deck_layouts.LIMITS`: icon_cards 3~5, summary_flow 3, risk_cards 2~4, roadmap 3~5, hex 2~4, ring 4.
- 모양마다 처음 그리는 도형 이름이 `모양 <variant>`(시험·검사용), 아이콘 그림은 `아이콘`, 아이콘이 없을 때의 번호는 `아이콘 번호`.
- **카드는 글 높이에 맞추고 늘리지 않는다**(2026-12-30): 모양마다 글을 재고(`_PLAN`) 카드를 글 높이의 1.2배(`STRETCH`)까지만 늘린다. 이름(18) 바로 아래에 설명(14)을 붙이고, 남는 자리는 보조 구역(숫자 띠·그래프)이 쓴다. 글이 본문 높이의 68%도 못 채우고 보조 내용도 없으면 세로 카드 대신 가로 줄(왼쪽 이름 칸 → 오른쪽 설명 칸, `_draw_rows`)로 놓는다. 여백·간격은 `deck_layouts.py` 맨 위 토큰 한 곳이다.
- 보조 칸이 그려지는 자리: 남는 문제는 카드 아래 옅은 상자, 하는 일은 단계 카드의 점 목록·결과물은 그 아래 상자, 정할 것·정하는 방법은 알약 이름표 두 줄, 숫자 띠와 그래프는 카드 아래 전체 폭.
- 핵심 요약 흐름의 숫자 띠는 표지 `cover_facts`, 카드 안의 점 목록은 그 덱의 다른 장에 있는 항목 이름·수치(`summary_points`, 새 글을 만들지 않는다). 비교표의 `✓`·`✗` 는 아이콘 그림(`비교 표시`), 줄표는 하이픈으로 바꿔 쓴다. 비교표는 가장 긴 칸의 줄 수로 행 높이를 재서 1in·본문 높이를 넘으면 기본 표로 돌아간다.
- 프롬프트의 섹션별 기본 모양은 §3 "기본 구성" 과 같다.

### 아이콘
- `icons`(장의 주 항목과 같은 순서): `app/deck_icons.py` 의 137개(Lucide, ISC, `app/static/deck_icons/{white,slate}/*.png`·`LICENSE-lucide.txt`, 개발용 `node scripts/render_deck_icons.js <lucide-static/icons>`). 모르는 이름은 빈 값(그릴 때 번호). 다른 아이콘 묶음은 라이선스를 확인한 뒤에만 넣는다.
- 고객용 정리로 항목을 빼면 같은 자리의 아이콘도 뺀다(`ICON_ITEMS`), 위험 카드는 위험·대응 짝을 함께 뺀다.

### 하지 못한 것
- 실제 PowerPoint 렌더 확인(LibreOffice 렌더만 봤다; 그래프 글자의 투명 윤곽선이 PowerPoint 에서 어떻게 보이는지 포함).
- 그래프·핵심 수치는 구성안에 수치가 있을 때만이다. "직전 장과 다른 판" 은 강제하지 않는다.
- 출처 줄은 내부 검토용에만, 이름을 아는 출처만 쓴다(고객용에는 없다: 출처가 내부 기록 이름이다).

## 9. 품질 검사 (`app/deck_gates.py`)
- `build_deck` 이 저장 직전에 `check_presentation(prs, kinds=…)` 을 부르고 결과를 `stats["quality"]` 로 돌려준다. **만들기를 막지 않는다**(검사가 예외를 내도 파일은 만든다). 항목은 `{"level": "error"|"warn", "gate", "slide", "text"}`, 같은 것은 한 번만·오류 먼저(`dedupe`), 60개까지(`MAX_FINDINGS`). 제안서 상자가 "품질 검사: 경고 N건"(펼치면 쪽 번호와 고칠 점) 또는 "경고 없음" 을 보인다.
- paperlogy-ppt 의 GATES.md(ppt_lint·brandlogy_lint) 가운데 python-pptx 덱에 적용되는 것만 옮겼다. 옮기지 않은 것과 이유는 그 파일 맨 위에 있다. (요청받은 `humanize-korean`·`pptx-quality-gates` 는 작업 환경에 없어 쓰지 않았고 그 규칙을 지어내지 않았다.)
- 검사(이름 = `gate`): `#0b 도형 id 중복`, `#1 줄표`, `#2 원형숫자`, `#3 이모지`(폴더·말풍선만 예외), `#4 자동 슬라이드번호`, `#5b-1 승인 외 폰트`, `#5b-2 굵게 속성`, `#5b-3 차트 굵기 플래그`, `#5c-2 윤곽선 없는 텍스트 런`·`#5c-3 윤곽선 규격`, `#6 배경 이미지`·`#6 로고`·`#6 표지 그림`(설정한 그림을 못 읽음), `#6b-2·#8b 폐기 팔레트`, `#8 차트 수치 미표기`, `#8f 강조색 글자`(강조색은 12pt 이하 라벨만, 그래프 글자 금지), `#9 카드 라인`, `#10 헤드라인 폰트`, `#11 대제목 마침표`(마침표로 끝나면 경고, 표지 제목 포함), `#12 헤더 챕터 형식`(섹션 이름표도 인정), `#13 SO WHAT 띠`(마무리 장은 띠가 없어도 됨), `#14 팔레트 밖 파란 계열`·`#14-W 팔레트 밖 중립색`, `#15 세로 컬러바`, `#21 좌우 라인 정렬`, `#25-b 텍스트 박스 겹침`, `#28-b 세로 가운데 아님`(`deck.TOP_TEXT` 의 설명은 위쪽 정렬이 맞다), `#28-c 위아래 여백 비대칭`, `#28-W 글자 넘침`, 디자인 명세의 `슬라이드 크기`(13.333 × 7.5)·`본문 최대 y 6.05`·`헤더 띠 침범`·`슬라이드 밖 도형`·`최소 글자 12pt`·`헤드라인 30자`·`#10 헤드라인`·`면 색 5종 초과`·`문장부호`(낫표)·`기울임 한글`.
- 더한 검사: `글자 크기 체계`(경고, `_check_runs`: 크기가 `TYPE_SCALE` 밖이면 그 장과 크기), `시각 자료 비율`(본문 쪽의 절반 미만이 시각 자료 장이면 경고, 목차·간지는 뺀다), 차트 글꼴·폐기 색(오류), `차트 색 위계`·`차트 눈금`·`차트 제목`·`도넛 5조각 이상`(경고), `글 분량`(본문 240자 초과 경고: 제목·부제·이름표·결론 띠·쪽 번호·출처·주석과 공백 제외, 자르지 않음)·`글이 적은 장`(60자 미만, 도식은 40자 미만; 표지·마무리·그래프·핵심 수치·목차·간지와 보조 그래프가 있는 장은 뺀다)·`빈 카드`(높이 1.5in 이상 카드에서 글·아이콘이 차지하는 세로 길이가 40% 미만, 장마다 가장 빈 카드 하나)·`역할별 글자 크기`(같은 도형 이름의 글자 크기가 장마다 다르면 덱에 한 번, 표지·간지·마무리는 뺀다)·`내부 상태 표현`(미정·확인 필요 …, `_INTERNAL_STATE`), `표지 세 마디`(세 마디의 숫자가 본문에 없음).
- 카피 검사(brandlogy_lint, `_COPY_ERRORS`): 솔직히 류·강조 도입부·군더더기 부사·이중피동·일본어투·관용 번역체·갈림길(오류), `카피 · 대조말투 남발`(덱 전체 3회 이상)·`카피 · 군더더기 표현`·`카피 · 느낌표 남발`(4개 이상)·`카피 · 줄임표`(경고).
- 승인 팔레트는 `PALETTE_BRAND`·`PALETTE_NEUTRAL`(§8 "색" 의 값), 폐기 색은 `PALETTE_RETIRED`. 표지 판정은 `표지 카드`·`표지 그림`·`표지 그림 면` 중 하나가 있는 장.
- **검사는 도형 이름으로 역할을 안다.** 새 도형을 그리면 이름을 지킨다: `챕터`·`대제목`·`카드`·`결론 띠`·`쪽 번호`·`출처`·`배경`·`로고`·`표지 카드`·`표지 그림`·`표지 그림 면`·`표지 그늘`·`표지 제목`·`핵심 수치`·`그래프`·`값`·`값 이름`·`범례 표시`·`주석`·`단위`·`층 이름`·`칩`·`중심 원`·`도식 상자`·`연결선`·`전후 화살표`·`일정 막대`·`기간`·`칸`·`가로축`·`세로축`·`축 끝`·`순환 화살표`·`모양 <variant>`·`아이콘`·`비교 표시` 등. 디자인인 도형(위험 카드 "카드 머리 선", 시기 칸·아이콘 원 테두리, 목차 색 사다리)은 #15·#9·#21·면 색 검사에서 뺀다.
- 시험 `tests/test_beta_af.py`·`test_beta_ag.py`·`test_beta_ah.py`·`test_beta_ak.py`·`test_beta_al.py`·`test_deck.py`·`test_proposal_deck3.py`·`test_proposal_quality.py`(7가지 모양을 글이 적은 판과 많은 판으로).

## 10. PDF 와 "Claude로 디자인하기"
### 제안서 PDF (`app/pdf_export.py`)
- 제안서 상자에 "PDF 만들기 (미리보기)" → `POST /proposals/{id}/deck/pdf`(요청 안에서 기다림, 알림 `pdf_built`·`pdf_failed`·`pdf_unavailable`), 만든 뒤 "PDF 미리보기"(`GET …/deck/pdf`, inline, 새 탭)·"고객용 PDF 내려받기"(`?download=1`).
- **고객용 PPT 로만 만든다**(내부 검토용 노트가 들어가지 않게). PDF 는 고객용 PPT 와 같은 이름(`pdf_path`)이라 PPT 를 다시 만들면 라우터가 옛 PPT 와 함께 지운다(방향 바꾸기 `reset_for_new_direction`·제안 건 삭제도 지운다). 구성안이 바뀌어 PPT 가 낡았으면(`deck_is_stale`) 400. 긴 변환 동안 읽기 트랜잭션을 잡지 않는다.
- 변환 방법(`methods`): 설정 `pdf_converter` = `auto`(기본: Windows 는 PowerPoint → LibreOffice, 그 밖에는 LibreOffice) | `powerpoint` | `libreoffice` | `none`, `soffice_path`(선택). PowerPoint 는 PowerShell COM(`Presentations.Open` → `SaveAs(…, 32)`, 경로는 환경 변수 `SOLBOX_PPTX`·`SOLBOX_PDF` 로), LibreOffice 는 데이터 폴더 안 따로 둔 프로필(`-env:UserInstallation`)로 `--convert-to pdf`. 작업 폴더 `decks/.pdf-work/<무작위>` 는 끝나면 지운다. 한 방법에 `PDF_TIMEOUT_S`(180초)까지, `system.run_bounded_ex` 가 넘으면 프로세스 나무를 죽인다.
- 방법이 없으면 버튼을 그리지 않는다(템플릿 전역 `deck_pdf`). 점검 "PDF 만들기" 줄(`system._check_pdf`, 문제로 치지 않음). 패키지는 더하지 않았다.
- 시험 `tests/test_beta_aj.py`(LibreOffice 가 있으면 실제 변환 시험도 돈다, `slow`). Windows PowerPoint COM 변환은 돌려 보지 못했다(README 수동 확인 21번).

### Claude로 디자인하기 (`app/outline_export.py`)
- 덱 디자인을 더 다듬으려면 구성안을 Claude 용 글로 내보내고 사용자가 자기 Claude(데스크톱·claude.ai)에서 PPT 스킬로 덱을 만든다. 내용의 정확성(자료에 있는 수치만, 확인 항목, 고객용 글)은 솔박스가, 디자인은 사람이 Claude 와 다듬는다. `deck.py` 는 빠른 초안·내부 검토용으로 그대로 둔다.
- `export_markdown` 차례: 1) Claude 에게 하는 부탁과 "꼭 지킬 것"(내용을 바꾸거나 더하지 말 것, 장 순서·장 수 그대로, 확인 사항은 슬라이드에 넣지 말 것, 끝나면 글자 크기·넘침 확인) 2) 디자인 규칙(`design_rules`: 16:9·글꼴·승인 색·글자 크기 체계, 모두 `deck.py` 토큰에서 만든다: 토큰을 바꾸면 글도 따라 바뀐다) 3) 덱 정보(제목·대상·제안일·장 수) 4) 장별 내용(종류 이름표는 `ontology`, 표·그래프 값은 마크다운 표, 도식은 종류와 설명·항목, 2×2 는 첫 항목 강조 안내) 5) 작성자 확인 사항(`open_checks`: 확인하지 않은 항목만, "슬라이드에 넣지 마세요").
- **고객용과 같은 안전망**(`deck._scrub_customer`)으로 내부 경로가 든 줄을 빼고, 출처 경로는 싣지 않는다. 마무리 장에는 내보내는 사람의 연락처 줄(`contact_lines`)을 붙인다. 표 칸의 `|` 는 전각으로 바꾼다.
- 화면: 구성안 화면의 제안서 상자 아래 "Claude로 디자인하기" 카드: "글 복사"(JS 가 있을 때만 보임, `data-copy`, 보안 연결이 아니면 글 칸을 골라 복사), "파일로 받기 (.md)"(`GET /proposals/{id}/outline/export`, 구성안이 없으면 404), "내보낼 글 보기"(읽기 전용 글 칸). GET 이라 알림·폼 표가 없다. 시험 `tests/test_beta_am.py`.

## 11. 고객용 PPT 의 내부 경로 가리기 (`deck.has_internal_mark`, `_scrub_customer`)
고객용 PPT·내보내기 글에서 지식 사본·데이터 폴더 경로가 든 줄을 빼는 마지막 안전망이다(구성안 정리·프롬프트가 먼저 막는다). 어림이므로 판정이 틀릴 수 있고, 애매하면 지우는 쪽(안전한 쪽)으로 기운다. 판정의 정본은 회귀표다(§13).

### 무엇을 빼는가 (`_scrub_customer`)
- `bullets`·`left`·`right` 의 줄, 표 행(칸 하나라도 걸리면 행 통째), 표 장의 머리글(`columns`: 칸을 비우고 센다, 칸 수는 그대로), 단계(이름·설명), 핵심 수치·도식 항목·표지 세 마디(항목 통째), 그래프 항목(그 자리의 값과 함께; 그래프에 딸린 엑셀 자료에도 남지 않는다), 계열 이름·`title`·`key_message`·`subtitle`·`left_title`·`right_title`·`note`·`unit`·`center`·`axis_x`·`axis_y`(칸을 비움). 위험 카드는 `left[i]`·`right[i]` 짝을 함께 빼고, 뺀 자리의 아이콘도 뺀다.
- 뺀 줄 수는 `stats["removed"]` → `proposals.deck_removed` 로 제안서 상자에 보인다. 알려진 한계: 표지 글머리는 그려지지 않는데도 걸러지면 센다.

### 글 맞추기 (`_normalize`)
- NFKC, 유니코드 분류 Cf 전부·변형 선택자·결합 낱말 이음 글자·한글 채움 글자·영폭 글자를 지운다.
- 슬래시를 닮은 글자(`∕ ⁄ ⧸ ╱ ⟋` …)·역슬래시를 닮은 글자(`∖ ⧵` …), 개체 참조(`&#047;`·`&#x02F;`·`&#47`·`&#92;`·`&bsol;`·`&amp;#47;`), 퍼센트 부호화(`%2F`·`%5C`, 몇 번 부호화한 `%25…252F`)를 구분자로 되돌린다. `//`·`/./` 도 한 구분자다.
- 번호가 개체·퍼센트로 쓰인 것(`solutions/&#51;`·`solutions/&#x33;`·`solutions%2F%33`)도 되돌려 본다(숫자 글자만; `&#115;olutions` 처럼 폴더 이름을 개체로 쓴 것은 못 본다).

### 사본 폴더 + 번호 (`_FOLDER_AT`)
- 사본 폴더(온톨로지 `mirror_folders()`, 대소문자 무시) + `/번호`(천 단위 쉼표 포함 `customers/1,200명`; `activities/undated/<번호>` 도 허용) 낱말이 판정 대상이다.
- **지운다**: 머리말에 `knowledge/` 마디가 있으면 무엇이 앞에 붙어도(단위가 붙어도 `knowledge/solutions/3일`·`C:\data\knowledge\solutions\3개`; `https://` 주소 안만 예외). 머리말이 없거나, `근거=`·`→`·`※`·따옴표 같은 표지 뒤이거나, 닻 있는 경로(`./`·`/`·`C:/`·`~/`·`$VAR/`·`file://`·`출처:/`)면 지운다. 머리말의 `..`/`.` 마디(`solutions/../solutions/3`)도 경로다. 번호 뒤가 띄어쓰기인 글(`solutions/3 단계로 구성`)은 맨 경로와 구별되지 않아 지운다.
- **남긴다**: 주소(도메인·IP·`localhost:포트`; 닻 있는 머리말에는 주소 판정을 하지 않고, 닻 없는 머리말은 첫 마디만 주소로 본다), 일반 폴더 이름 뒤(`intranet/solutions/3`), 번호에 단위가 붙은 수량.
- 일반 폴더 머리말(`data/solutions/3.md`)은 번호 뒤에 확장자나 `/card.md` 꼴이 있을 때만 파일 경로로 지운다.
- 긴 주소(`https://…/solutions/3.html`)는 머리말이 아무리 길어도 남기고, 긴 닻 있는 경로(`/…/solutions/3`, `C:/…`)는 지운다.
- **번호 뒤 단위**(`_UNIT_TAIL`): 단위는 **낱말 끝**일 때만(끝·`/`·`.`·`,` 같은 비낱말 글자 앞) 단위다.
  - 센 단위(`_UNIT_STRONG`: 개사·개·건·종·명·곳·년·월·일·회·배·억·천·백·원·점·사·주·단계·시간·분기·세대·개월·가지·인당·여곳·여개사·억원대·억대·주차·일차·회차 …, 영문 `KB MB GB Mbps Gbps Hz`·`K`)는 뒤에 조사·접미(`_PARTICLE`: `가 이 을 를 의 에 에서 에는 로 와 도 만 까지 간 씩 급 …`)가 붙어도 수량이다(`partners/2개사가`, `customers/100명의`, `solutions/3개를`, `projects/6개월의`, `research/2026년에는`, `solutions/100MB`). 범위·소수(`2.5억`·`3~5종`·`5G/LTE`·`100명/월`)도 수량이다.
  - 약한 단위(`_UNIT_WEAK`: `만 인 대 위 등 분 차 조 % G D M x` 서수)는 낱말 끝일 때만 수량이고 다른 단위를 더 잇지 않는다(`3조차`·`3%a`·`3%의`·`3대로`·`3만이`·`3를` 은 경로). 예외: 센 단위 앞의 `만`(`1만명`). 조사와 같은 글자인 `만 인 등` 이 낱말 끝에 홀로 오면(`solutions/3만 참고`) 경로로 지우고, `일 위 대 주` 는 낱말 끝이면 단위로 남긴다. 영문 한 글자 단위는 `G K D M x` 뿐이다(`3md` 가 `M`+`D` 로 읽히지 않게).
  - 다른 단위와 이어 쓰지 않는 단위(`_UNIT_LONE`: `안 편 자 중화 중 MM x<숫자>`, `solutions/3안`·`research/3편`·`partners/3자 협력`·`solutions/2중화`·`projects/3MM`·`solutions/24x7`)는 낱말 끝이거나 조사가 붙을 때만.
  - 그 밖의 글자(조사·`번`·`호`·`_v2`)가 바로 붙으면 경로다. 단위·번호 바로 뒤(`3개.md`)나 구분자 뒤 마디(`3개/card.md`)의 확장자(1~10자, `.markdown`; 뒤에 조사가 와도 `3.md의`)는 파일 경로다. 같은 낱말 먼 곳의 `(kt.com)`·`(v2.0)` 은 확장자가 아니다(`partners/2개사(kt.com)`·`customers/100명(2026.11 기준)` 은 수량).
- 속도: 낱말 하나를 한 번만 훑어 머리말·꼬리 사실을 모아 두고 후보마다 이진 탐색으로 묻는다. 줄 길이 한도가 없고 아무리 긴 줄도 선형이다(1MB 시험). 번호 뒤 단위 줄만 `_SCAN_CAP` 300자까지 본다.

### 번호 없는 앱 파일·데이터 폴더 모양 (`_has_mirror_file`)
- 이름이 정해진 파일만 본다: `knowledge/(index|card).md`(사본 폴더 마디 + 선택 폴더)와 `data/(app|solbox).db`(머리말이 없거나 닻 있는 경로이거나 `solbox` 마디가 있을 때). 앱이 실제로 쓰는 이름은 `card.md`(솔루션 사본)와 `app.db` 뿐이고, `knowledge/index.md`·`solbox.db` 는 사본·DB 처럼 보이는 이름이라 같이 지운다. 파일 이름 뒤에 한글이 와도 지운다(`(?![A-Za-z0-9_])`: `knowledge/index.md의`, `data/app.db를`).
- 앱 데이터 모양(`_DATA_SHAPE`, 앞의 `data/` 는 있어도 없어도 된다): `intake_work/`·`research_work/`·`cowork_web_work/`, `uploads/(solutions|intake)/…`, `decks/<번호>/`, `deck-<날짜>-<시각>-<6자>[-internal].pptx`, `backups/<날짜>-<시각>`(`.partial` 포함), `logs/app.log[.N]`. `data/` 가 붙은 `data/decks/<번호>`·`data/uploads/(solutions|intake)` 는 끝에서 끝나도 지운다. 이 모양 뒤의 어떤 꼬리(`…transcript.txt.tmp`·`…pptx.part`)도 지운다.
- `data/models/` 는 모델 폴더 이름(`tiny base small medium large-v3 large-v3-turbo`)·HF 캐시(`models--…`)·`.hf_home` 이 이어질 때만(`_DATA_MODELS`). 옛 DB 사본 `app.db.before-migrate-<날짜>-<시각>[-N]`(migrate.py)도 지운다.
- 그 밖의 `data/(logs|models|uploads|decks|backups|intake_work|research_work|cowork_web_work)/` 는 머리말에 `solbox` 마디가 있을 때만(`_DATA_SUBDIR`). 그래서 `big data/logs/분석`·`open data/models/API 제공`·`S3 버킷 data/uploads/ 에 저장`·`D:\data\logs\ 보관`·`HDFS /user/data/models/v1` 은 고객 글로 남는다.
- **주소 범위**: 판정은 낱말 전체가 아니라 주소 범위(`https?://` 또는 허용 scheme `://` 부터 `,`·`;`·한글·공백 앞까지) 안인지로 한다(`https://kt.com,knowledge/index.md` 는 지운다). `http(s)` 말고는 **실제 원격·저장소 scheme 일 때만** 주소다(`_URL_SCHEMES`: s3 s3a gs hdfs abfs(s) wasb(s) ftp(s) sftp smb nfs jdbc mqtt(s) ws(s) rtsp(s) rtmp ssh git redis(s) amqp(s) kafka mongodb(+srv) postgres(ql) mysql mariadb oracle tcp udp opc.tcp modbus(+tcp) coap(s) nats cassandra clickhouse elasticsearch dbfs webhdfs ldap(s) imap(s) smtp(s) pop3(s)). 한 글자 `C://`·`x://`, `sqlite`, `file`, 모르는 낱말(`path://`·`note://`)은 경로 흉내라 그 안의 앱 경로(`C://solbox/data/app.db`·`sqlite:///data/app.db`)를 지운다. 허용 목록의 주소(`s3://kt-lake/data/logs/2026/`·`s3://b/data/decks/7`)는 남긴다.
- 앱이 `data_dir` 아래에 쓰는 모든 모양과 그 판정은 `tests/test_beta_k.py` 맨 위 표 `SHAPES`(`data/` 형태 44 모양 × 맨 것·조사·괄호·`근거=` 네 꼴)가 정본이다. 데이터 폴더에 새 모양을 쓰면 이 표와 정규식을 함께 고친다.

### 알려진 한계 (일부러 둔 것)
- 지우는 쪽(안전): `3G망`·`24h`·`customers/3만 명`·`customers/5인`·`solutions/1위를`·`customers/50%를` 처럼 약한 단위·영문 단위에 낱말·조사가 붙은 수량, 모델 이름과 같은 고객 폴더(`data/models/base/`), 끝에서 끝나는 `data/decks/<n>`·`data/uploads/(solutions|intake)` 와 같은 모양의 고객 경로, `_URL_SCHEMES` 에 없는 진짜 scheme 안의 앱 모양.
- 남는 쪽: 일반 폴더 머리말의 맨 번호(`data/solutions/3`, 그 뒤에 `.`·`.한글` 만 붙은 것 포함), 앱 안 주소(`https://solbox.kt.local:8443/solutions/3`)와 주소 속의 앱 파일 이름, `&#473`(번호와 구별 못 함), `data/` 없는 `models/.hf_home`·`models/…`·`uploads/…` 만 있는 글.
- 틀릴 수 있는 쪽: `docs/knowledge/index.md` 처럼 우연히 같은 이름의 일반 글, 머리말에 `solbox` 가 든 일반 폴더의 `…/data/app.db`, 쉼표·세미콜론이 든 주소.

## 12. 작성자 메모 어림 (`proposals.is_author_instruction`)
- 고객에게 보이는 글에 섞인 "작성자에게 하는 말" 을 `needs_check`(확인할 점)로 옮긴다(`_move_instructions`: `bullets`·`left`·`right` 줄, 표 칸은 비움, 단계 설명, `key_message`; 핵심 수치·도식은 이름·값이 메모면 항목 통째로, 설명·기간이면 그 칸만).
- **원칙: 고객 문장을 잘못 옮기는 것이 메모를 놓치는 것보다 나쁘다. 한 줄을 분명한 규칙으로 가를 수 없으면 슬라이드에 둔다.** 안전망은 내부 검토용 PPT 와 확인할 점 상자다. 줄 끝 말투와 자리표시 모양만 보고, **내부 낱말은 보지 않는다**: `초안`·`내부 검토용`·`내부용`·`작성자`·`팀장님`·`법무팀 검토`·`오타`·`폰트 …`·`슬라이드 순서`·`로고 넣기` 가 든 줄은 어떤 모양이든 슬라이드에 남는다(낱말 규칙은 고객 기능 문장을 대량으로 옮겨서 뺐다; 다시 넣지 않는다).
- **꼬리 말투:** 고객용 PPT 는 격식체라 지시 꼬리는 `바랍니다`·`필요합니다` 가 정본이고 화면 말투 꼴 `바라요`·`필요해요` 도 같이 받는다. 화면 문구의 말투를 바꿀 때 이 판정 정규식과 회귀표의 격식체 줄은 바꾸지 않는다 (2026-12-02 말투 통일 때 `바랍니다` 를 놓친 회귀가 있었다).
- **이 어림은 더 키우지 않는다.** 규칙을 다듬을 때마다 한 표본을 맞추면 다른 표본이 틀렸다. 검토자 표본에서 고객 글을 잘못 옮긴 비율은 0~7% 였지만 메모를 놓친 비율은 표본에 따라 37~88% 였다(표본은 작고 검토자가 쓴 것이다). **그래서 고객에게 보내기 전에 사람이 고객용 PPT 를 처음부터 끝까지 읽어야 한다** (자동으로 옮기고 지우는 것은 안전망이지 검수가 아니다; `docs/운영가이드.md` 의 보내기 전 점검·`help.html`·`docs/ontology.md` 결정 기록 2026-11-22 에도 같은 말이 있다).

### 판정 순서 (줄 끝 `.`·`。`·`)`·`]`·`!`·`?`·`…` 와 공백을 한 번 훑어 뗀 뒤, `_strip_line`)
1. **자리표시 모양** `_placeholder_shape`(공백을 한 칸으로 줄인 글에서, 선형):
   - `_PLACEHOLDER_SHAPE`: `(?<![가-힣A-Za-z0-9])(?<!Ｘ)[XxＸ]{2,}\s*%` 와 `(?<![가-힣A-Za-z0-9])(?:○{2}|OO|XX)(?:\s|(?:%|원|억|만원|개사|개|명|건|일|월|년|배)(?![가-힣])|$)`. `○○시청`·`OOO 팀` 은 고객 문장.
   - **괄호 입력 표시** `_bracket_input`(200자를 넘는 줄은 보지 않는다): 줄 전체가 괄호 하나이고 `입력` 으로 끝날 때(`_BRACKET_INPUT_LINE`, 괄호 안 15자까지: `(수치 입력)`·`[일정 입력]`·`(입력)`), 또는 줄 끝이 `(문서 값|이름|성명|회사명 … 입력)` 이고 그 앞이 `화면|단계|조건|양식|폼` 이 아닐 때(`_BRACKET_INPUT_END`: `절감액 (금액 입력)` 은 옮기고 `견적 요청 화면 (수량 입력)`·`검색창 (키워드 입력)`·`(금액 입력) 화면` 은 둔다).
2. **분명한 표지** `AUTHOR_INSTRUCTION_PATTERNS`: `함께|반드시 + 기재|명시|작성`, `<쓰기 동사> 할 것`(확인·검토는 뺀다), 줄 전체 `확인할 것`, `적을|넣을|쓸 것`, `<동사> (하시기|해 주시기) 바랍니다|바라요`(`수치를 기입 바랍니다`·`자료를 확인하시기 바랍니다`; 검토는 뺀다: `귀사의 검토 바랍니다`·`제안 내용을 검토해 주시기 바랍니다` 는 고객 문장), `확인|수정|보완|기재|작성 바람`, 줄 전체 `<동사> 요망`·`검토 요망`, `<쓰기 동사> 하세요|해 주세요`, 줄 전체 `확인 필요`, `도입|구축|계약|착수 전 … 확인 필요`(`귀사` 가 든 줄은 고객 쪽 조건이라 둔다), 이름표·괄호가 붙은 `확인 필요`(`[확인 필요]`·`확인 필요:`·`확인 필요 - 견적팀`·`확인 필요(영업팀)`), 줄 전체 `작성|기재|기입|삽입 예정`, 맨 앞 `TODO:`·`TBD:`, `금액|가격|단가|수치|절감률|비용|일정 미정`, 채우지 않은 `[TBD]`·줄 끝 `TBD`(`TODO 앱 연동`·`서비스명: TBD Cloud` 는 고객 문장), 줄 전체 `○○`·`(OOO)`, `담당자: ○○○`·`비용: ○○원`.
3. **문서 값 뒤 꼴** `_DOC_THEN`(첫 문서 값 낱말 `_DOC` 뒤에서 한 번만 찾는다, 선형): `함께|반드시 제시`, `<동사> 할 것`(`근거를 제시할 것`), `<동사> 하세요|해 주세요`·`넣어 주세요`·`포함하세요`.
4. **앞말 길이** `_is_note_by_lead`: 줄 끝 `<동사> 필요|필요함|필요합니다|필요해요|이 필요|요망|요|예정`(`_TAIL`)의 앞말로 가른다. `예정` 은 동사가 `작성·기재·기입·삽입·추가·업데이트·보완·교체·수정` 일 때만 본다.
   - 앞말이 없으면 동사가 `기재·작성·명시·기입·입력·삽입·보완·수정·확인` 일 때 옮긴다(`예정` 이면 `작성·기재·기입·삽입` 만).
   - 앞말이 `담당자`·`규모` 하나뿐이면 옮기고(`예정` 제외), `고객사 담당자`·`담당자 이름|성함|연락처`(`_CONTACT_LEAD`)도 옮긴다. `현장 담당자 확인 필요`·`도입 규모 검토 필요` 는 고객 문장이다.
   - `실제 … 로 교체|대체|수정`: 앞말에 바뀔 값(문서 값·그림 낱말·`데이터|자료|화면|캡처`·`값`)이 있으면 옮긴다. 단 `예정` 이고 그 앞에 문서 값이 아닌 화제(`…는/은`)가 있으면 고객 약속(`시범 데이터는 실제 운영 데이터로 교체 예정` 은 둔다; `금액은 실제 값으로 교체 예정` 은 옮긴다).
   - `산출` + `추가|보강|첨부|확인|보완|기재`(예정 제외)는 옮긴다(`절감률 산출 근거 자료 추가 필요`).
   - 앞말이 한두 낱말이고 그 안에 문서 값 낱말(`_DOC_NEAR`: 총액·금액·수치·절감률·가격(표)·단가·견적·예산·일정·기간·날짜·비율·건수·수량·통계·실적·사례·레퍼런스·근거·내용·출처·고객사명·고객명·시기)이나 그림 낱말(`_VISUAL`: 로고·그림·도표·스크린샷·이미지·사진·차트·그래프·도면·아이콘)이 있으면 옮긴다. 그림 낱말이 동사 바로 앞이면 앞말이 네 낱말까지(`도입 사례 사진 추가 예정`).
   - 장소 낱말(`_SITE_WORD`: 현장·설치·위치·건물·시설·매장·CCTV·카메라·공장·시공·실사·층·사무실·전산실·서버실·기존·장비·센서)이 앞말에 있고 동사가 `확인|검토|첨부` 면 그림 낱말을 세지 않는다(`현장 도면 확인 필요`·`CCTV 이미지 확인 필요`·`현장 사진 첨부 필요` 는 고객 쪽 일; `현장 사진 삽입 예정`·`기존 로고 교체 필요` 는 메모).
   - `교체|업데이트|수정`(예정 제외)은 앞말이 세 낱말까지이고 끝 낱말이 문서 값이면 옮긴다(`최신 통계 수치로 업데이트 필요`, `고객사 맞춤 내용으로 수정 필요`).
   - 앞말이 **모두 문서 값 낱말**(`_DOC_ONLY_WORD`: 약어 ROI·KPI·TCO·BEP, 수량 `30%는`·`2건` 포함)이면 길이와 상관없이 옮긴다(`절감률 수치 근거 확인 필요`, `레퍼런스 사례 2건 추가 필요`).
   - 지시어로 시작하면(`이 위 위의 아래 아래의 여기 여기에 이곳 이것`, 또는 `해당 슬라이드|장|페이지|쪽|부분|항목|표`) 지시어 뒤 두 낱말(`해당 …` 은 세 낱말) 안에 문서 값 낱말이 있을 때 길어도 옮긴다(`이 금액은 다시 확인 필요`, `여기에 고객 사례 추가 필요`). 단 `예정` 으로 끝나는 줄, `귀사|고객사|협의|변동|계약|기준|별도` 가 든 줄(`_DEICTIC_STAY`)에는 쓰지 않는다. `본` 은 지시어로 보지 않는다(`본 계약 기간 …` 은 고객 문장이 많다).
   - 문서 값 낱말이 맨 앞에 화제(`…은/는`)로 오고 `기재|기입|작성|삽입 예정` 으로 끝나면, 줄이 그 한 낱말뿐이거나 동사 바로 앞이 `후` 일 때 옮긴다(`금액은 영업팀 확인 후 기재 예정`; `가격은 별도 견적서에 기재 예정`·`…에 기재 예정` 은 고객 약속).
   - 그 밖에 앞말이 길면(`납품 후 검수 기간 확인 필요`) 고객 약속·조건이라 둔다.
5. **슬라이드 삭제** `_is_slide_delete`: `이|해당|본` + `슬라이드|장|페이지|쪽`(+ 조사 `은 는 을 를 에`, 띄어 씀) + … `삭제|제거`(+ `할 것`·`하세요`·`해 주세요`·`바랍니다`·`바라요`·`요망`·`예정`·`요`). 사이에 `고객|관리자|사용자|직접|에서` 가 끼면 고객 문장이다(`해당 장비는`·`이 장치는` 은 처음부터 걸리지 않는다).
6. **실제 값으로 교체** `_is_real_value`: `실제 … (으)로 교체|대체` 사이에 바뀔 값 낱말이 있을 때만(`노후 장비를 실제 운영 장비로 교체`·`실제 운영 환경으로 교체` 는 고객 쪽 일).
7. **추후 채움** `_is_later_fill`: `추후 작성|기재|기입|삽입|보완|업데이트|확인 (예정)` 은 앞말이 없거나, 문서 값 낱말이 든 네 낱말 이내 앞말일 때만(`추후 확인` 은 앞말이 없을 때만). `수치는 추후 업데이트` 는 옮기고 `기능은 추후 업데이트 예정`·`상세 일정은 추후 확인` 은 고객 약속.
8. **출처 필요** `_is_source_need`: `출처 (자료) 필요` 는 앞말이 두 낱말까지면 언제나 메모, `근거 (자료) 필요` 는 앞말이 없거나 문서 값 낱말 하나일 때만(`법적 근거 필요`·`증빙 자료 필요`·`추가 자료 필요` 는 고객 문장).

### 알려진 한계 (안 고친다)
- `XX% 이상`·`기존 대비 OO배 빠른 처리`·`XX 모델 대비 30% 향상`·`5G XX 대역 지원`·`○○ 은행 콜센터 적용 사례`·`OO 공사 설비 관제 구축`·`XX 시리즈 호환`·`OO 페이 결제 연동` 은 자리표시로 보아 옮긴다.
- 두 낱말 앞말 + 문서 값 낱말(`장비 수량 확인 필요`, `계약 기간 확인 필요`, `추가 예산 검토 필요`)은 `도입 시기 확인 필요` 와 가를 수 없어 옮긴다. 지시어 + 문서 값(`이 장비 수량 확인 필요`)은 고객 문장이어도 옮긴다. `법적 기준을 반드시 명시` 는 `보안 정책을 반드시 명시` 와 같은 모양이라 옮긴다.
- `고객 로고 삽입`·`레퍼런스 넣기`·`XX% 절감`(단위 없이 끝남)·`가격은 영업팀 확인 후 기재`·`문구 수정 필요`·`중복 내용 삭제`·`가격표 첨부 예정` 같은 줄은 규칙이 없어 슬라이드에 둔다.

## 13. 휴리스틱 회귀표와 시험 소스
- 휴리스틱(내부 경로·작성자 메모·비밀 가리기·오류 분류)은 **회귀표 하나씩**이 정본이다: `tests/test_beta_i.py` 의 `DECK_REMOVE`/`DECK_KEEP`, `AUTHOR_MOVE`/`AUTHOR_STAY`, `MASK`/`LEAVE`, `CLASSIFY`. 앞 자료끼리 어긋난 줄은 정책으로 정해 `CONFLICTS` 에 적었고, 표에 넣지 않은 모호한 줄은 `AUTHOR_UNDECIDED`. 데이터 폴더 모양은 `tests/test_beta_k.py` 의 `SHAPES`.
- 규칙을 고치면 표 전체가 초록이어야 하고, 새로 맞힌/틀린 줄은 먼저 표에 더한다. **표의 줄은 지우거나 뒤집지 않는다.** 단 하나의 예외는 작성자 메모의 낱말 규칙을 뺀 결정이다: 그 규칙 때문에 `AUTHOR_MOVE` 에 있던 줄은 글을 한 글자도 바꾸지 않고 `AUTHOR_WORD_RULE_RETIRED` 로 옮겨 STAY 로 시험한다(`test_author_word_rule_retired_lines_stay_on_the_slide`; 다른 시험 파일의 `FIXED_RETIRED`·`MEMO_SHAPED_RETIRED`·`RETIRED_MOVE` 도 같다). 괄호 입력 줄은 `AUTHOR_MOVE` 로 되돌아가 있다(`tests/test_beta_s.py`).
- **모든 `MASK` 줄에는 사라져야 하는 값(`gone`)이 있다**(`***` 만 보는 줄은 없다). 비밀 가리기를 두 번 해도 같은지(멱등)는 `docs/rules/AI-작업과-오류.md` 의 비밀 가리기 구역에 적은 모양에서만 시험한다.
- 선형 시간: 1MB 줄 시험은 `tests/_linear.py` 로 돌린다(자식 프로세스의 크기 비율; 도구 규칙은 `docs/rules/AI-작업과-오류.md` 의 선형 시험 도구 구역). `AUTHOR` 목록에는 자리표시 모양 다섯(`placeholder …`, 전각 `Ｘ` 연속 포함)만 남아 있다.
- 시험 소스에는 비밀 모양 글자(`sk-ant-`·`ghp_`·`AKIA…`·PEM 시작 표지·JWT(`eyJ…`)·`Basic <base64>` 값)를 그대로 두지 않고 런타임에 이어 붙인다(공개 저장소의 비밀 검사기가 잡지 않게; `tests/test_beta_k.py` 가 시험 소스를 훑는다).
