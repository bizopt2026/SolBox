# 솔박스 온톨로지 (1.0.0 현행)

솔박스가 다루는 대상 유형·속성·관계·행위의 지금 유효한 정의다. **정의의 기준은 코드이고, 이 문서와 코드가 다르면 코드가 맞다**: 유형·관계·코드 값·메뉴는 `app/ontology.py`(`_TYPE_LIST`, `RELATIONS`, `DERIVED`, `VIEW_LABELS`, `CODE_LISTS`, `NAV_*` …), 따라가는 엔진은 `app/relations.py`, 팀 보기 범위는 `app/visibility.py` 에 있고, 일관성은 `tests/test_ontology.py`·`tests/test_related.py` 가 검사한다. 2~5장의 표는 `app/ontology.py` 에서 뽑아 만든 것이다. 정의가 바뀌면 해당 구역을 직접 고친다 (날짜·묶음별 결정 장을 끝에 덧붙이지 않는다). 결정이 내려진 날과 까닭은 맨 끝 "결정 기록"에 한두 줄씩 남긴다. 본질·원칙은 `docs/본질과-매니페스토.md`, 영역별 규칙은 `docs/rules/*.md`.

## 1. 솔박스가 다루는 것

솔박스는 사업개발 TF 주변의 정보와 자원을 한곳에 모으고, AI 로 정리해, 사람에게 정확하고 가치 있는 정보를 건네는 사내 작업대다 (`docs/본질과-매니페스토.md` 1장). 온톨로지는 그 정보가 **무엇이고(유형), 무엇을 가지며(속성), 어떻게 이어지고(관계), 무엇을 할 수 있는지(행위)** 를 `app/ontology.py` 한 곳에 정의해, 화면·지식 사본·AI 프롬프트가 같은 정의를 읽게 하는 것이다. 화면마다 손으로 잇지 않는다.

| 모으는 것 (본질 문서의 네 갈래) | 대상 유형 |
|---|---|
| 사람이 만든 것 | 활동 기록, 후속 조치, 고객 니즈, 영업기회, 제안 건, 프로젝트, 업무 보고 (+ 보고 계획 항목), 사업 방향, 과제 |
| 받아 둔 것 | 올리기 묶음·올린 파일(문서·사진·음성·명함 파일), 솔루션 자료, 공간 자료 |
| 바깥에서 오는 것 | 리서치 실행·보고서·제안, 입찰 공고, 본부 영업기회(SAP 엑셀) |
| 팀이 가진 자원 | 솔루션(아이템 접수 → 고객 반응 확인 → 수요조사 → 제안 준비됨), 파트너, 고객, 담당자, 사업 모델, 솔루션 분야 |

두 흐름이 중심이다.

```
영업:     활동 기록 ──나온다──▶ 고객 니즈 ──모인다──▶ 영업기회 ──이어진다(수주)──▶ 프로젝트
             │                     │                  │   └──위한 것이다◀── 제안 건 ──조합한다──▶ 솔루션
             └──관련된다──▶ 고객 ◀──┴──────────────────┘                                    ▲
                                                       사업 모델 ──구성된다────────────────────┘
사업기획: 사업 방향 ◀──속한다── 과제 ──기획한다──▶ 신규 사업(사업 모델, 구분 new) ──사업화──▶ 사업 모델(구분 existing)
바깥:     본부 영업기회 ──후보로 붙는다──▶ 솔루션 (업셀링),  리서치 제안 ──민다──▶ 솔루션,  리서치 제안·동향 ──등록된다──▶ 리서치 자료
```

- AI 는 정리·연결·검토로 돕고, 기록은 사람이 확인해 저장하거나 [반영]할 때만 바뀐다. 관계도 같다: AI 가 영업기회·사업 모델·본부 영업기회 연결을 스스로 만들지 않는다.
- DB 가 원본이고 `knowledge/` 의 마크다운 지식 사본은 AI 가 읽는 사본이다 (8장).

## 2. 대상 유형

`ontology.TYPES` 의 34개 유형을 구분(`GROUPS`)별로 적는다. **핵심**은 사업의 실제 대상, **부속**은 핵심 대상에 딸린 것, **작업**은 일을 처리하며 생기는 것, **시스템**은 계정·팀·AI 대기열이다. "모델 / 물리 표" 가 괄호인 유형은 다른 기록의 JSON 안에 들어 있다 (`embedded_in`). 메뉴가 "–" 인 유형도 다른 메뉴 안에서 열린다 (아래 이름 주의).

### 2.1 핵심

| 코드 | 이름 | 뜻 | 모델 / 물리 표 | 주소 (목록 · 상세) | 지식 사본 | 메뉴 |
|---|---|---|---|---|---|---|
| `solution` | 솔루션 | 파트너에게서 발굴해 고객에게 제안할 수 있는 제품과 서비스 | `Solution` / `solutions` | `/solutions` · `/solutions/{id}` | `solutions/{id}/card.md` | 소스 › 솔루션 |
| `partner` | 파트너 | 솔루션을 공급하는 회사 | `Partner` / `partners` | `/partners` · `/partners/{id}` | `partners/{id}.md` | 소스 › 파트너 |
| `customer` | 고객 | 솔루션을 제안받는 회사 | `Customer` / `customers` | `/customers` · `/customers/{id}` | `customers/{id}.md` | 영업 › 고객 |
| `project` | 프로젝트 | 특정 고객과 하는(하게 된) 사업 한 건. 제안의 발판이 돼요 | `Project` / `businesses` | `/projects` · `/projects/{id}` | `projects/{id}.md` | 영업 › 프로젝트 |
| `opportunity` | 영업기회 | 한 고객의 니즈를 묶어 사업으로 만들어 가는 건. 수주하면 프로젝트가 돼요 | `Opportunity` / `opportunities` | `/opportunities` · `/opportunities/{id}` | `opportunities/{id}.md` | 영업 › 영업기회 |
| `dept_opportunity` | 본부 영업기회 | 사업부서가 진행 중인 영업기회. 우리 솔루션 가운데 함께 제안할 것을 찾아요 | `DeptOpportunity` / `dept_opportunities` | `/dept-opportunities/list` · `/dept-opportunities/{id}` | 없음 | 소스 › 본부 영업기회 |
| `bm` | 사업 모델 | 고객에 묶이지 않는 사업의 틀이에요. 운영 중 사업 모델은 이미 만들어져 영업에 쓰는 것, 신규 사업은 새로 개발하는 것이에요 (소스 › 사업 모델의 두 탭) | `BM` / `bms` | `/bms` · `/bms/{id}` | `bms/{id}.md` | 소스 › 사업 모델 |
| `activity` | 활동 기록 | 회의, 통화, 태핑, 수요조사 등 한 번의 활동 | `Activity` / `activities` | `/activities` · `/activities/{id}` | `activities/{year}/{id}.md` | 오늘 › 활동 기록 |
| `proposal` | 제안 건 | 특정 고객(과 프로젝트·영업기회) 또는 여러 고객(대상 그룹)을 대상으로 한 제안 작업 한 건 | `Proposal` / `proposals` | `/proposals` · `/proposals/{id}` | 없음 | 영업 › 제안 |
| `contract` | 계약 기록 | 파트너·고객과 맺는 계약 한 건을 담아요. 수주한 뒤 계약서를 올리면 기본 항목은 채우고 특이사항은 요약해요. 견적·정산은 담지 않아요 | `Contract` / `contracts` | `/contracts` · `/contracts/{id}` | 없음 | 영업 › 계약 |
| `strategy` | 사업 방향 | 팀이 합의한 사업개발 방향. 합의 내용이 다른 기록을 재는 잣대가 돼요 | `Strategy` / `strategies` | `/strategies` · `/strategies/{id}` | `strategies/{id}.md` | 사업기획 › 사업 방향 |
| `initiative` | 과제 | 이슈나 개별 과제 한 건. 담당·기한·상태를 두고 솔루션·영업기회 같은 기록과 이어요 | `Initiative` / `initiatives` | `/initiatives` · `/initiatives/{id}` | `initiatives/{id}.md` | 사업기획 › 과제 |

### 2.2 부속

| 코드 | 이름 | 뜻 | 모델 / 물리 표 | 주소 (목록 · 상세) | 지식 사본 | 메뉴 |
|---|---|---|---|---|---|---|
| `contact` | 담당자 | 고객·파트너의 담당자 한 사람. 역할(의사결정자·실무자·영향자)을 두고 영업기회에 이어요 | `Contact` / `contacts` | `/contacts/{id}` | 없음 | – |
| `workspace_file` | 공간 자료 | 사업 방향·과제 공간에 올린 파일. 글을 뽑아 두어 AI가 읽을 수 있어요 | `WorkspaceFile` / `workspace_files` | – | `workspaces/{owner}/{owner_id}/files/{id}-{name}.md` | – |
| `report_item` | 보고 계획 항목 | 업무 보고가 세운 다음 계획 한 줄. 다음 보고가 점검한다 | `ReportPlanItem` / `report_plan_items` | – | 없음 | – |
| `solution_file` | 자료 | 솔루션에 붙여 올린 소개·스펙·관련 파일. 글을 뽑아 두어 AI가 읽을 수 있어요 | `SolutionFile` / `solution_files` | – | `solutions/{solution_id}/files/{id}-{name}.md` | – |
| `solution_field` | 솔루션 분야 | 솔루션을 묶어 보는 분야 목록 (관리자가 더하고 고치고 순서를 바꾼다) | `SolutionField` / `solution_fields` | `/admin/solution-fields` | 없음 | – |
| `follow_up` | 후속 조치 | 활동 기록에서 나온 할 일 | `FollowUp` / `follow_ups` | `/follow-ups` | 없음 | – |
| `customer_need` | 고객 니즈 | 고객이 보인 필요 한 줄. 활동 기록에서 나오거나 직접 추가하고, 상태와 분야로 챙기며 영업기회로 묶어요 | `CustomerNeed` / `customer_needs` | `/needs` · `/needs/{id}` | 없음 | 소스 › 고객 니즈 |
| `direction` | 제안 방향 | 제안 건에 AI 가 낸 솔루션 조합안 (최대 3개). 방향마다 전제하는 사업방식(`business_type`) | (`proposals.directions` 안) | – | 없음 | – |
| `slide` | 구성안 장 | 제안서 구성안의 한 장 | (`proposals.outline` 안) | – | 없음 | – |
| `check_item` | 확인 항목 | 방향·장·동향에 붙은 "확인할 것" (근거 문제 / 확인할 점) | (`proposals.directions / proposals.outline / research_reports.trends` 안) | – | 없음 | – |

### 2.3 작업

| 코드 | 이름 | 뜻 | 모델 / 물리 표 | 주소 (목록 · 상세) | 지식 사본 | 메뉴 |
|---|---|---|---|---|---|---|
| `report` | 업무 보고 | 우리 팀 기록으로 만드는 일·주·월 실적과 다음 기간 계획 | `Report` / `reports` | `/reports` · `/reports/{id}` | 없음 | 오늘 › 업무 보고 |
| `intake` | 올린 파일 | 한 번에 올린 파일들과 그 정리 상태 | `Intake` / `intakes` | `/intake` · `/intake/{id}` | 없음 | – |
| `intake_file` | 올린 파일 | 올리기 묶음 안의 파일 하나 | `IntakeFile` / `intake_files` | – | 없음 | – |
| `plan_item` | 정리안 항목 | 올리기 묶음에 AI(명함 파일은 파서)가 낸 저장 단위 | (`intakes.plan` 안) | – | 없음 | – |
| `research_topic` | 리서치 주제 | 주간 조사의 조사 항목 | `ResearchTopic` / `research_topics` | – | 없음 | – |
| `research_run` | 리서치 실행 | 주간 웹 조사 한 회(또는 질문 리서치 의뢰 한 건)와 그 결과 | `ResearchRun` / `research_runs` | `/research` · `/research/runs/{id}` | 없음 | 소스 › 리서치 |
| `research_report` | 리서치 보고서 | 분야별 동향 보고서, 발굴 방향 제안, 또는 질문 리서치 (`trends`·`insights`·`suggestions`·`request`·`answers` JSON) | `ResearchReport` / `research_reports` | – | `research/{day}-{tag}-{id}.md` | – |
| `suggestion` | 리서치 제안 | 리서치 보고서 안의 발굴 방향 제안 한 줄 | (`research_reports.suggestions` 안) | – | 없음 | – |
| `bid_notice` | 입찰 공고 | 나라장터 공고 중 조건에 맞아 하루 한 번 모은 것. 사람마다의 별표·메모는 대상 유형이 아니다 | `BidNotice` / `bid_notices` | `/bids` · `/bids/{id}` | 없음 | – |

### 2.4 시스템

| 코드 | 이름 | 뜻 | 모델 / 물리 표 | 주소 (목록 · 상세) | 지식 사본 | 메뉴 |
|---|---|---|---|---|---|---|
| `user` | 사용자 | 로그인 계정 | `User` / `users` | `/admin/users` | 없음 | – |
| `team` | 팀 | 영업 담당을 묶는 팀 (관리자가 만들고 사람을 배정한다) | `Team` / `teams` | `/admin/users` | 없음 | – |
| `ai_job` | AI 작업 | AI 작업 대기열과 최근 결과 | `AIJob` / `ai_jobs` | `/admin/jobs` | 없음 | – |

### 2.5 이름 주의

- **사업 모델** 의 유형 코드는 `bm`(모델 `BM`, 표 `bms`)이다. 구분 `kind` 가 `existing`(화면 "사업 모델", 소스 › 사업 모델의 첫 탭) / `new`("신규 사업", 같은 메뉴의 둘째 탭 `/bm-lab`)로 나눈다. 코드·옛 글의 "BM" 은 이 유형이다.
- **프로젝트**(옛 "기존 사업")는 코드 이름이 `Project`·`project_id`·`/projects` 이지만 물리 표·열은 `businesses`·`business_id`·`activity_businesses` 그대로다 (`physical`). 옛 주소 `/businesses` 는 옮기고(`LEGACY_URL_PREFIXES`), 옛 사본 경로 `businesses/N.md` 도 읽는다.
- **올리기 묶음**(`intake`)과 **올린 파일**(`intake_file`)은 화면 이름이 둘 다 "올린 파일"이다 (메뉴 이름 `TERMS["intake_nav"]`, 짧게 "묶음"). 이 문서는 묶음과 파일을 가리려고 "올리기 묶음"이라 쓴다.
- **제안 건**은 대상 이름, 메뉴는 "제안"(`TERMS["proposal_nav"]`), 완성한 PPT 파일만 "제안서"다.
- **영업기회**(`opportunity`, TF 가 직접 영업하는 건)와 **본부 영업기회**(`dept_opportunity`, 사업부서가 SAP 로 받는 남의 건)는 다른 유형이다. 본부 영업기회는 소스 묶음의 메뉴 항목 "본부 영업기회"다 (입찰 공고 다음, 2026-12-21. 2026-12-03~12-21 에는 영업기회 메뉴 안의 보기였다).
- **입찰 공고**(`bid_notice`)는 유형이지만 메뉴는 유형이 아닌 `NavItem("bids")`(소스 › 입찰 공고)이고, 같은 메뉴 안에 발주계획 보기(`/bid-plans`)가 있다. AI 대화 대상과 경로·상세 주소를 위해서만 유형이다: 관계·지식 사본·전체 검색·고침 이력이 없다.
- **겹치는 코드 값**: 준비 단계 `intake`(아이템 접수)와 유형 `intake`, 활동 종류 `partner`(파트너 미팅)와 유형 `partner`, `tapping`(단계 "고객 반응 확인" / 활동 종류 "고객 반응 확인")은 저장된 값을 그대로 두고 정의의 이름 공간(코드 목록)으로 가린다.
- **리서치 항목**은 유형이 아니다: 리서치 보고서 안 JSON 한 줄(`suggestion:N`·`trend:N`)이고, AI 대화는 `ai_threads.target_item` 으로 가리킨다.
- 이름표는 `ontology.label/prop/term` 한 곳에서 읽는다 (화면·사본·프롬프트). 다른 곳에 다시 적지 않는다.

### 2.6 유형이 아닌 기록

관계(R)로 따라가지 않고 그 기능의 코드가 직접 다루는 표다. 연결이 있으면 적었다.

| 기록 | 모델 / 표 | 무엇 | 누구 것 · 연결 |
|---|---|---|---|
| 메모함 | `Memo` / `memos`, `ThingzKey` | 띵즈 업무 할 일 한 줄 (같은 `source_id` 는 고쳐 쓴다). 기록하면 활동 기록이 된다 (긴 메모는 AI가 회의록으로 정리해 저장) | 개인. `activity_id`(활동 기록을 지우면 비어 "남길 메모"로), `record_job_id`(정리하는 작업), `skipped_at`(기록 안 함), `returned_at`(활동 기록을 지워 돌아온 때: 띵즈에서 지웠어도 보임) |
| 전사록 원문 | `ActivityTranscript` / `activity_transcripts` | 받은 메모에서 만든 활동 기록의 원문. **기록한 사람만** 읽는다 (관리자도 못 본다). 읽는 곳은 `minutes.transcript_for` 하나 | 활동 기록과 1:1 (활동 기록을 지우면 함께 지워진다) |
| AI 대화 | `AIThread`·`AIMessage` / `ai_threads`·`ai_messages` | 기록 하나에 붙는 AI 대화와 메시지(역할 `user`·`assistant`·`web`, 웹 출처 `sources`, AI 제안 `suggestions`) | 대상 = `target_type`·`target_id`(·`target_item`), 대상은 `COWORK_TARGETS` 열 가지. 대상 기록을 볼 수 있거나 내가 시작한 것만 보인다 |
| 팀 대화 | `TeamChat`·`TeamChatMessage`·`TeamChatMention`·`TeamChatRead` / `team_chats`·`team_chat_messages`·`team_chat_mentions`·`team_chat_reads` | 기록 하나와 팀 하나에 붙는 팀 사람끼리의 글, 부름, 읽은 곳 | 대상 = `target_type`·`target_id`, `TEAM_CHAT_TARGETS` 세 가지. 관리자도 자기 팀 것만 보인다 (`visibility.chat_visible`) |
| 소속 팀을 바꾼 기록 | `UserTeamChange` / `user_team_changes` | 누가 누구의 소속 팀을 언제 어디서 어디로 바꿨나 (팀 대화를 볼 수 있는 사람이 바뀌므로) | 관리 › 사용자에서만 본다. 이름을 글로 남겨 사람·팀을 지워도 읽힌다 |
| 정렬 점검 | `AlignmentNote` / `alignment_notes` | 기록이 합의된 사업 방향과 맞는지 AI 가 근거와 함께 판단한 것 (`verdict`: `alignment_verdict`) | 대상 = `ALIGNMENT_TARGETS`(과제·영업기회·솔루션·신규 사업), `strategy_id`(제약 없는 번호), 대상마다 `ALIGNMENT_KEPT`개 |
| 영업기회 AI 분석·확인 항목 | `OpportunityInsight`·`OpportunityCheck` | 브리핑과 제안 목록(영업기회마다 20개), 확인한 항목 한 줄 (`OPPORTUNITY_CHECKLIST`) | 영업기회에 딸림 |
| 담당자 변경 제안 | `ContactSuggestion` | 명함·올리기에서 온 같은 사람의 바뀐 정보 (`CONTACT_SUGGESTION_FIELDS`) | 담당자에 딸림 |
| 사업방식 | `SolutionBusinessType` / `solution_business_types` | 솔루션의 가능한 사업방식과 방식별 메모 | 솔루션에 딸린 코드 값 속성 (관계 아님) |
| 제안·보고 대화 | `ProposalMessage`·`ReportMessage` | 제안 건의 다듬기 대화, 업무 보고의 계획 대화 | 제안 건·업무 보고에 딸림 |
| 입찰 공고 곁 기록 | `BidPlan`·`BidPlanMark`·`BidNoticeMark`·`BidCorp`·`BidSeen` | 발주계획, 사람마다의 별표·메모, 조달업체 정보(30일 보관), 마지막으로 본 때 | 별표·메모는 개인이고 AI 가 읽지 않는다 |
| 본부 영업기회 가져오기 | `DeptOpportunityImport`·`DeptOppThemeRun` | 가져오기 이력(덮어쓰기 전 값 `changes`), 업셀링 테마 결과 | |
| 명함 수신함 등록 대기 | `PendingCard` (`pending_cards`) | 바깥 명함 수신함에서 가져와 사람 확인을 기다리는 명함 (`app/card_inbox.py`). 처리하면 내용을 지우고 결과 한 줄만, 30일 지나면 만료, 90일 뒤 줄 삭제 | AI 가 읽지 않는다 (확인 전 받은 글) |
| 이력 | `opportunity_stage_changes`·`opportunity_field_changes`·`opportunity_won_solution_changes`·`bm_changes`·`solution_changes`·`customer_need_changes`·`workspace_changes`·`link_changes`·`text_changes`·`deletion_logs` | 칸·연결·글 이력과 삭제 기록 (6.3) | |
| 그 밖 | `DuplicateDismissal`·`AppSetting`·`FormToken`·`IdMark` | "다른 회사임" 쌍, 설정, 폼 표, 지운 번호 표시 | 시스템 |

## 3. 속성

### 3.1 속성 이름표

`ObjectType.props` 의 화면 이름표다 (지식 사본·충돌 안내도 이 이름을 쓴다). 모든 핵심 대상에는 작성자(`created_by_id`)·고친 사람(`updated_by_id`)과 생성·수정 시각(`created_at`·`updated_at`)이 붙는다.

| 유형 | 속성 (화면 이름 `코드 속성`) |
|---|---|
| 솔루션 (`solution`) | 이름 `name`, 한 줄 소개 `summary`, 상세 설명 `description`, 파트너 `partner`, 준비 단계 `stage`, 활용 방향 `usage_direction`, 적용 가능 유형 `applicable_types`, 가능한 사업방식 `business_types`, 분야 `field`, 태그 `tags`, 자료 `files`, 등록 경로 `origin` |
| 파트너 (`partner`) | 이름 `name`, 다른 이름 `aliases`, 연락처 메모 `contact`, 소개 `description`, 메모 `memo`, 솔루션 `solutions`, 등록 경로 `origin`, 담당자 `contacts`, 같은 회사인 고객 `customer` |
| 고객 (`customer`) | 이름 `name`, 다른 이름 `aliases`, 업종 `industry`, 연락처 메모 `contact`, 메모 `memo`, 프로젝트 `projects`, 등록 경로 `origin`, 담당자 `contacts`, 같은 회사인 파트너 `partner`, 영업기회 `opportunities` |
| 프로젝트 (`project`) | 프로젝트명 `name`, 고객 `customer`, 설명 `description`, 기간 `period`, 상태 `status`, 메모 `memo`, 사업 모델 `bm`, 영업기회 `opportunity`, 나온 곳 `source` |
| 영업기회 (`opportunity`) | 이름 `name`, 고객 `customer`, 단계 `stage`, 사업 모델 `bm`, 프로젝트 `project`, 메모 `memo`, 고객 니즈 `needs`, 검토 솔루션 `solutions`, 수주한 솔루션 `won_solutions`, 활동 기록 `activities`, 제안 건 `proposals`, 검토 사업방식 `business_types`, 예상 금액 `amount`, 결정될 날 `expected_close`, 담당 `owner`, 다음 할 일 `next_step`, 다음 할 일 날짜 `next_step_due`, 까닭 `close_reason`, 까닭 메모 `close_note`, 결재일 `won_approved_on`, 수주 금액 `won_amount`, 품의 근거 `won_approval_ref`, 공동 수주 `joint_win`, 함께 수주한 곳 `joint_with`, 확인 항목 `checks`, 고객 담당자 `contacts`, 나온 곳 `source`(입찰 공고나 본부 영업기회에서 만들었을 때만: 유형 코드와 번호) |
| 본부 영업기회 (`dept_opportunity`) | 관리코드 `code`, 이름 `name`, 본부 `dept`, 영업부서 `team`, 사업분류 `category`, 상태 `status_raw`, 상태 구분 `status_bucket`, 진행률 `progress`, 예상 금액 `amount`, 수주 금액 `won_amount`, 예상 수주일 `expected_date`, 수주일 `won_date`, 담당자 `owner`, 발주처 `client`, 참여 형태 `participation`, 비고 `remark`, 원본 수정일 `source_updated`, 고객 `customer`, 검토 상태 `review_status`, 메모 `memo`, 업셀링 후보 솔루션 `candidates`, 활동 기록 `activities` |
| 사업 모델 (`bm`) | 이름 `name`, 한 줄 설명 `summary`, 대상 고객 유형 `target_customers`, 수익 구조 `revenue_model`, 대표 사업방식 `business_type`, 메모 `memo`, 솔루션 `solutions`, 프로젝트 `projects`, 영업기회 `opportunities`, 여러 고객 제안 건 `proposals`, 과제 `initiatives`, 구분 `kind`, 담당 부서 `dept`, 운영 상태 `op_status`, 개발 단계 `dev_stage`, AI 안 `ideas`, 나온 곳 `source` |
| 활동 기록 (`activity`) | 종류 `kind`, 일자 `date`, 제목 `title`, 원문 `raw_text`, 정리본 `summary_md`, 후속 조치 `follow_ups`, 고객 니즈 `demand_signals`, 솔루션 `solutions`, 고객 `customers`, 프로젝트 `projects`, 파트너 `partners`, 등록 경로 `origin`, 영업기회 `opportunities`, 참석한 담당자 `contacts` |
| 제안 건 (`proposal`) | 제목 `title`, 요청 메모 `request_memo`, 진행 단계 `status`, 고객 `customer`, 프로젝트 `project`, 영업기회 `opportunity`, 제안 방향 `directions`, 구성안 `outline`, 대상 종류 `target_kind`, 대상 그룹 `group_name`, 보낼 고객 `group_customers`, 신규 사업 (사업 모델) `bm`, 검토 사업방식 `business_types`, 나온 곳 `source`, AI가 참고한 지난 제안 `past_refs` |
| 업무 보고 (`report`) | 단위 `unit`, 기간 `period`, 진행 상태 `status`, 실적 요약 `summary_md`, 이슈·건의 `highlights_md`, 보고 문구 `section_notes`, 계획 항목 `plan_items`, 계획 방향 `direction`, 계획 대화 `messages`, 보고서 파일 `files` |
| 사업 방향 (`strategy`) | 제목 `title`, 내용 `body`, 합의 내용 `consensus`, AI 지침 `instructions`, 기간 `period`, 상태 `status`, 과제 `initiatives`, 자료 `files` |
| 과제 (`initiative`) | 제목 `title`, 종류 `kind`, 상태 `status`, 담당 `owner`, 기한 `due`, 사업 방향 `strategy`, 설명 `description`, AI 지침 `instructions`, 진행 메모 `progress`, 솔루션 `solutions`, 파트너 `partners`, 고객 `customers`, 영업기회 `opportunities`, 프로젝트 `projects`, 신규 사업 `bms`, 자료 `files` |
| 담당자 (`contact`) | 이름 `name`, 직함 `title`, 역할 `role`, 휴대폰 `phone`, 사무실 전화 `office_phone`, 이메일 `email`, 메모 `note`, 고객 `customer`, 파트너 `partner`, 영업기회 `opportunities`, 등록 경로 `origin`, 참석한 활동 기록 `activities` |
| 공간 자료 (`workspace_file`) | 파일 이름 `original_name`, 글 추출 상태 `extract_status`, 크기 `size` |
| 보고 계획 항목 (`report_item`) | 할 일 `task`, 담당 `owner`, 기한 `due`, 결과 `result` |
| 자료 (`solution_file`) | 파일 이름 `original_name`, 자료 종류 `kind`, 글 추출 상태 `extract_status`, 크기 `size` |
| 솔루션 분야 (`solution_field`) | 이름 `name`, 순서 `sort_order`, 사용 여부 `active`, 솔루션 `solutions` |
| 후속 조치 (`follow_up`) | 할 일 `task`, 담당 `owner`, 기한 `due`, 완료 `done` |
| 고객 니즈 (`customer_need`) | 고객 `customer`, 내용 `content`, 영업기회 `opportunity`, 상태 `status`, 분야 `field`, 메모 `memo`, 나온 곳 `activity` |
| 제안 방향 (`direction`) | 제목 `title`, 한 줄 소개 `summary`, 솔루션 `solutions`, 근거 `rationale`, 기대 효과 `effects`, 사업방식 `business_type` |
| 구성안 장 (`slide`) | 장 종류 `kind`, 제목 `title`, 핵심 메시지 `key_message`, 출처 `sources` |
| 확인 항목 (`check_item`) | 종류 `kind`, 확인함 `checked` |
| 올린 파일 (`intake`) | 메모 `note`, 상태 `status`, 올린 파일 `files` |
| 올린 파일 (`intake_file`) | 이름 `original_name`, 종류 `kind`, 읽기 상태 `read_status`, 크기 `size` |
| 정리안 항목 (`plan_item`) | 종류 `kind`, 이유 `reason` |
| 리서치 주제 (`research_topic`) | 이름 `name`, 검색어 `keywords`, 분야 `area` |
| 리서치 실행 (`research_run`) | 상태 `status`, 실행 방식 `trigger` |
| 리서치 보고서 (`research_report`) | 종류 `kind`, 분야 `area`, 제목 `title`, 동향 `trends`, 시사점 `insights`, 발굴 방향 제안 `suggestions`, 의뢰 `request`, 질문별 답 `answers` |
| 리서치 제안 (`suggestion`) | 제목 `title`, 내용 `detail`, 이유 `reason`, 출처 `sources`, 종류 `kind`, 대상 솔루션 `solution_ids` |
| 입찰 공고 (`bid_notice`) | 공고번호 `no`, 차수 `ord`, 공고명 `title`, 공고기관 `agency`, 수요기관 `demand_agency`, 추정가격 `est_price`, 배정예산 `budget`, 마감 `closes_at`, 걸린 검색어 `keyword`, 파트너 후보 `candidates` |
| 사용자 (`user`) | 아이디 `username`, 이름 `name`, 역할 `role`, 팀 `team` |
| 팀 (`team`) | 이름 `name`, 사람 `members` |
| AI 작업 (`ai_job`) | 종류 `kind`, 상태 `status` |

### 3.2 유형별 규칙

필수는 ●, 선택은 ○.

- **솔루션**: 이름 ●, 준비 단계 ●(`stage`, 순서 강제 없음), 파트너 ○(R1), 적용 가능 유형 ○(자유 글, 사업방식과 별개), 태그 ○(쉼표 글). 분야 ○(`field_id`, 하나만, 비면 "분야 미지정"; 사용을 끈 분야는 새로 고를 수 없지만 붙은 솔루션은 가진다). 가능한 사업방식 ○(`solution_business_types`, 0..3개, 방식마다 메모 300자까지 `BUSINESS_TYPE_MEMO_MAX`, 고르지 않은 방식의 메모는 저장하지 않는다). 등록 경로 `origin_type`·`origin_id`·`origin_item`.
- **솔루션 분야**: 이름 ●(30자까지 `SOLUTION_FIELD_NAME_MAX`, 유일), 순서 ●, 사용 여부 ●. 값 목록은 코드가 아니라 관리자가 고치는 데이터이고, 처음 값(`SOLUTION_FIELD_SEED`)은 표가 처음 생길 때 한 번만 채운다.
- **파트너·고객**: 이름 ●. 다른 이름 ○(`aliases`, 한 줄에 하나, `app/aliases.py` 가 이름과 같은 정규형으로 견준다). 연락처 메모 ○(`contact`, 옛 "연락처", 올리기의 "연락처 추가"가 줄을 덧붙인다). 고객은 업종 ○. 같은 회사 연결은 R25 하나. 등록 경로 `origin_type`·`origin_id`.
- **담당자**: 이름 ●, 고객·파트너 중 정확히 하나(R50·R51), 역할 ○(`contact_role`, 사람마다 하나, 영업기회마다 다른 역할은 없다). 같은 사람 판단은 `app/contacts.py`: 같은 회사 안에서 휴대폰 숫자나 이메일(소문자)이 같으면, 둘 다 없으면 이름(공백 무시)이 같으면 같은 사람.
- **프로젝트**: 이름 ●, 고객 ●(R2), 상태 ○(`PROJECT_STATUSES`, 목록 밖 옛 글은 바꾸지 않고 화면에만 " (이전 입력)", 사본에는 글 그대로), 사업 모델 ○(R31), 기간 ○(글), 팀 `team_id`(만들 때).
- **영업기회**: 이름 ●, 고객 ●(R27), 단계 ●(`opportunity_stage`, 기본 발굴, 순서 강제 없음), 검토 사업방식 ○(`business_types`, 0..3개를 정의 순서로 쉼표로 이은 코드). 진행 칸 ○: 예상 금액 `amount`(원 정수, `app/money.py`), 결정될 날, 담당 `owner_user_id`(팀은 담당의 지금 팀), 다음 할 일·날짜, 수주·실패 사유 `close_reason`(둘 다 필수, 보류는 없음)·까닭 메모. 확인 항목은 단계별 12개 고정(`OPPORTUNITY_CHECKLIST`).
- **본부 영업기회**: 원본 칸(관리코드 `code`·이름·본부·영업부서·사업분류·상태·진행률·금액·날짜·담당자·발주처·참여 형태·비고·원본 수정일)은 엑셀이 덮어쓰고, 사람 칸(고객 R58·검토 상태 `review_status`(`dept_opp_review`)·메모·후보 R56·활동 기록 R57)은 보존한다. 파일에서 빠진 건은 `active=False`. 상태 구분은 원문 상태에서 계산한다(`DEPT_OPP_STATUS_TO_BUCKET`).
- **계약 기록**: 이름 ●, 주 상대방 ●(고객 R59 또는 파트너 R60 중 하나, 폼 값 `customer:N`·`partner:N`), 종류 ○(`contract_kind`), 우리 쪽 입장 ○(`contract_role`), 상태 ●(`contract_status`, 기본 검토 중, 순서 강제 없음, 바꾸면 `status_log` 에 한 줄), 기간·금액(원 정수)·통화·부가세·단가형·자동 갱신·해지 통지 기한(일)·갱신·해지 조건 ○, BD 담당·검토자·회신 대기(받을 곳·보낸 것·보낸 날)·보관 조건·메모 ○, 원 계약 ○(R63, 변경 계약일 때), 계약일·대금 지급 조건·특이사항(기본 항목 밖 조항의 요약)·계약서 파일 이름 ○(계약서 올리기, 2026-12-21). 추가 당사자(3자 계약, `extra_parties`)·계약서 버전(`versions`, 판마다 받은 날·조 수·별첨·검토 의견 줄: 조항·요약·등급 `contract_grade`·요청)·요청 자료·첨부(주소나 보관 위치 글, 파일은 올리지 않는다)·검토 이력은 JSON 줄. 팀 `team_id`(만들 때 만든 사람의 팀). 지식 사본은 만들지 않는다. 나온 곳(`source_type`·`source_id`)은 저절로 남는다 (`app/record_sources.py`).
- **사업 모델**: 이름 ●, 구분 ●(`bm_kind`), 대표 사업방식 ○(하나), 사업 모델(`existing`)은 담당 부서·운영 상태(`bm_op_status`), 신규 사업(`new`)은 개발 단계(`bm_dev_stage`)·AI 기획 입력·AI 안(`ideas`, 초안). 사업화한 신규 사업은 사업 모델로 옮긴다 (`app/bm_plan.py`). 등록 경로 열은 없다.
- **활동 기록**: 종류 ●(`activity_kind`), 원문 ●(받은 메모에서 만든 회의록은 비어 있고 원문은 `activity_transcripts` 에), 확인 상태 `review_state`(`activity_review`: 확인 전·확인함·원문만), 일자·제목·정리본 ○, 팀 `team_id`(만들 때 만든 사람의 팀), 등록 경로. 후속 조치·고객 니즈는 별도 표가 원본이고 옛 JSON 열(`legacy_*`)은 읽지도 쓰지도 않는다. 화면 저장은 숨은 줄 번호(`fu_id`·`ds_id`)로 행을 맞춘다.
- **후속 조치**: 할 일 ●, 담당 ○(글 + R11), 기한 ○, 완료 ●와 완료 시각 `done_at`(보고 집계용, 옛 기록은 비어 있다). 활동 기록 안 순서는 `position`.
- **고객 니즈**: 내용 ●, 상태 ●(`need_status`, 기본 새 니즈, 영업기회에 묶이면 "영업기회로 만듦"), 고객 ○(쓴 이름 `customer_name` + R10), 분야 ○(R54), 나온 활동 기록 ○(R9), 영업기회 ○(R26), 메모 ○. 나온 활동 기록을 볼 수 없으면 나온 곳은 "다른 팀 활동 기록"(`NEED_SOURCE_HIDDEN`), 활동 기록이 없으면 "직접 입력"(`NEED_SOURCE_DIRECT`).
- **제안 건**: 대상 종류 ●(`proposal_target`, 기본 특정 고객, 만든 뒤 바꾸지 않는다), 대상 그룹 이름(여러 고객만 ●, 60자까지 `PROPOSAL_GROUP_NAME_MAX`), 보낼 고객(R34)·신규 사업(R35)은 여러 고객만, 고객(R12)·프로젝트(R13)·영업기회(R29)는 특정 고객만. 검토 사업방식 ○(0..3개), 진행 단계 ●(`proposal_status`; 화면 단계 표시줄은 `PROPOSAL_STATUS_STEP` 으로 `proposal_step` 에 맞춘다), 선택한 방향 `selected_index`, 제안서 파일 `deck_name`·`deck_built_at`, 품질 검사 결과 `deck_quality`, 팀 `team_id`. 여러 고객 제안은 고객 이름이 쓰이던 모든 곳에 그룹 이름을 쓴다 (`proposals.target_name`).
- **제안 방향**(JSON): 최대 3개, 솔루션(R16, 역할 글), 근거, 기대 효과, 전제하는 사업방식 하나(없을 수 있다).
- **구성안 장**(JSON): 장 종류 `slide_kind` 아홉 가지, 제목(마침표 없음), 핵심 메시지, 출처(R17), 확인할 점, 모양(`SLIDE_VARIANTS`)·섹션. 표지는 첫 장 고정, 최대 16장. 시각 자료 장(`VISUAL_SLIDE_KINDS`: `two_column`·`table`·`steps`·`kpi`·`chart`·`diagram`)이 본문의 절반 이상이어야 품질 검사가 경고하지 않는다 (시각 자료가 먼저). 종류별 칸:

  | 코드 | 이름 | 채우는 칸 |
  |---|---|---|
  | `cover` | 표지 | `title`, `subtitle` |
  | `bullets` | 글머리 | `bullets` |
  | `two_column` | 2단 비교 | `left_title`, `left`, `right_title`, `right` |
  | `table` | 표 | `columns`, `rows` |
  | `steps` | 단계 | `steps` (`name`, `detail`) |
  | `kpi` | 핵심 수치 | `kpis` 2~4개(`MAX_KPIS`) (`value`, `unit`, `label`, `note`), `note` |
  | `chart` | 그래프 | `chart_type`, `categories`, `series` (`name`, `values` 숫자, 4계열·24항목까지), `unit`, `note` |
  | `diagram` | 도식 | `diagram_type`, `nodes` (`label`, `detail`, `group`), 종류에 따라 `center`·`axis_x`·`axis_y`·`left`/`right`, `note` |
  | `closing` | 마무리 | `bullets` |

  그래프 종류(`chart_type`)는 세로 막대(기본)·가로 막대·꺾은선·도넛(계열 하나·4조각까지, 아니면 가로 막대로 그린다). 도식 종류(`diagram_type`)는 구성도(층, 기본)·중심과 주변·도입 전후·일정·2×2 위치·순환이고 한 장의 항목 수는 `DIAGRAM_MAX_NODES`(층 5, 2×2 8, 나머지 6). 핵심 수치·그래프의 값은 읽은 자료에 있는 것만 쓰고 `sources` 가 없으면 "근거 자료 없음" 확인 항목이 붙는다.
- **확인 항목**(JSON): 종류 `check_kind`(근거 문제 / 확인할 점), 확인함 `checked`.
- **업무 보고**: 팀 `team_id`(만들 때 고른다), 단위 ●(`report_unit`), 기간 ●(팀·단위·기간마다 하나), 진행 상태 ●(`report_status`), 실적 요약·이슈·건의, 구역별 보고 문구 `section_notes`(AI 가 쓴 구역 표시 `_source` 를 같은 JSON 안에 둔다), 확정 스냅숏, 파일. 보고 계획 항목: 할 일·담당·기한·결과(`plan_result`, 빈 값 = 아직 점검 안 함), 고객·영업기회·프로젝트 ○(R38~R40).
- **사업 방향**: 제목 ●, 상태 ●(`strategy_status`), 합의 내용 `consensus`(다른 기록을 재는 잣대, 정렬 점검이 읽는다), AI 지침, 기간. **과제**: 제목 ●, 종류 ●(`initiative_kind`: 과제 / 이슈), 상태 ●(`initiative_status`), 담당 ○(R49), 기한 ○, 사업 방향 ○(R41), 설명·AI 지침·진행 메모.
- **올리기 묶음**: 메모 ○, 상태 ●(`intake_status`), 출처 `source`(명함 파일은 `cards`), 정리안 `plan`, 저장 결과 `result`, 저장 표 `apply_token`. **올린 파일**: 이름 ●, 종류 ●(`intake_file_kind`), 읽기 상태 ●(`read_status`), 대상 `target_type`·`target_id`(R21).
- **입찰 공고**: 공고번호·차수·공고명·공고기관·수요기관·추정가격·배정예산·마감·걸린 검색어·파트너 후보. 바깥 조달청 자료라 고치지 않는다.
- **사용자**: 아이디·이름·역할(`user_role`)·팀(`team_id`, 하나 또는 없음, 관리자가 정한다)·다른 팀 보기(`view_all_teams`)·비밀번호 바꾸기 요구(`must_change_password`). **팀**: 이름(유일)·순서.
- **등록 경로**(`origin_type`, 코드 목록 `origin_type`): 직접 입력 `manual` / 올리기 `intake` / 파일 가져오기 `import`(명함 파일) / 리서치 `research`, 비면 모름. 솔루션·활동 기록·고객·파트너에 있고 새로 만들 때만 쓴다 (`app/origin.py`).

### 3.3 코드 값 목록

`ontology.CODE_LISTS` 의 41개 목록이다. 표의 칸이 어느 목록을 쓰는지는 `COLUMN_CODES`, 배지 색은 `CODE_TONES` 한 곳이다. 운영 뒤에는 코드를 바꾸지 않고 이름만 고친다. 사업방식 세 가지의 한 줄 뜻은 `BUSINESS_TYPE_DESCRIPTIONS` 에 사용자가 확정한 글이다.

| 코드 목록 | 이름 | 값 (코드 순서대로 화면 이름) |
|---|---|---|
| `stage` | 준비 단계 | 아이템 접수 / 고객 반응 확인 / 수요조사 / 제안 준비됨 / 보류 |
| `activity_kind` | 활동 종류 | 회의 / 파트너 미팅 / 고객 반응 확인 / 수요조사 / 기타 |
| `file_kind` | 자료 종류 | 소개 / 스펙 / 관련 |
| `proposal_status` | 제안 진행 단계 | 대상 지정 / 방향 검토 / 다듬기 / 구성안 / 제안서 완료 |
| `proposal_step` | 제안 단계 표시줄 | 대상 / 방향 / 다듬기 / 구성안 / PPT |
| `proposal_target` | 제안 대상 종류 | 특정 고객 / 여러 고객 |
| `intake_status` | 올리기 상태 | 올림 / 정리 중 / 확인 대기 / 저장 중 / 저장 완료 / 실패 / 버림 |
| `intake_file_kind` | 올린 파일 종류 | 문서 / 사진 / 음성 / 기타 |
| `read_status` | 읽기 상태 | 읽음 / 읽지 못함 / 보관만 함 / 받아쓰기 필요 / 받아쓰기 대기 / DRM 문서라 못 읽음 |
| `plan_item_kind` | 정리안 항목 종류 | 새 솔루션 / 솔루션에 자료 추가 / 연락처 추가 / 활동 기록 / 새 고객 / 새 파트너 / 정리하지 못한 파일 |
| `slide_kind` | 장 종류 | 표지 / 글머리 / 2단 비교 / 표 / 단계 / 핵심 수치 / 그래프 / 도식 / 마무리 |
| `chart_type` | 그래프 종류 | 세로 막대 / 가로 막대 / 꺾은선 / 도넛 |
| `diagram_type` | 도식 종류 | 구성도(층) / 중심과 주변 / 도입 전후 / 일정 / 2×2 위치 / 순환 |
| `research_area` | 리서치 분야 | 시장 / 기술 / 정책 |
| `suggestion_kind` | 리서치 제안 종류 | 새로 찾을 솔루션 / 기존 솔루션 밀기 |
| `report_kind` | 리서치 보고서 종류 | 분야 동향 / 발굴 방향 제안 / 질문 리서치 |
| `run_trigger` | 리서치 실행 방식 | 예약 / 수동 / 질문 의뢰 |
| `run_status` | 실행 상태 | 진행 / 완료 / 일부 실패 / 실패 |
| `user_role` | 사용자 역할 | 관리자 / 일반 사용자 |
| `job_status` | AI 작업 상태 | 대기 / 진행 / 완료 / 실패 |
| `job_kind` | AI 작업 종류 | 26가지 (`ontology.JOB_KINDS`) |
| `check_kind` | 확인 항목 종류 | 근거 문제 / 확인할 점 |
| `origin_type` | 기록의 등록 경로 | 직접 입력 / 올리기 / 파일 가져오기 / 리서치 |
| `project_status` | 프로젝트 상태 | 준비 / 진행 / 완료 / 중단 / 유지보수 |
| `contact_role` | 담당자 역할 | 의사결정자 / 실무자 / 영향자 / 기타 |
| `opportunity_stage` | 영업기회 단계 | 발굴 / 제안 중 / 협상 / 수주 / 실패 / 보류 |
| `business_type` | 사업방식 | 구축형 / 임대형 / 투자형 |
| `report_unit` | 보고 단위 | 일간 / 주간 / 월간 |
| `report_status` | 보고 진행 상태 | 실적 확인 / 계획 작성 중 / 확정 |
| `plan_result` | 계획 점검 결과 | 완료 / 진행 중 / 미착수 / 취소 |
| `strategy_status` | 사업 방향 상태 | 초안 / 합의 / 종료 |
| `initiative_kind` | 과제 종류 | 과제 / 이슈 |
| `initiative_status` | 과제 상태 | 열림 / 진행 중 / 막힘 / 완료 / 취소 |
| `alignment_verdict` | 정렬 판단 | 방향에 맞음 / 사업 방향과 다름 / 판단 어려움 |
| `need_status` | 고객니즈 상태 | 새 니즈 / 검토 중 / 영업기회로 만듦 / 보류 / 해결됨 |
| `dept_opp_bucket` | 본부 영업기회 상태 구분 | 영업중 / 수주완료 / 제외 |
| `dept_opp_review` | 본부 영업기회 검토 상태 | 미검토 / 후보 있음 / 해당 없음 |
| `confidence` | AI 후보 확신 | 높음 / 보통 / 낮음 |
| `bm_kind` | BM 구분 | 사업 모델 / 신규 사업 |
| `bm_op_status` | BM 운영 상태 | 운영 중 / 확대 / 축소 / 중단 |
| `bm_dev_stage` | 신규 사업 개발 단계 | 아이디어 / 검토 / 파일럿 / 사업화 / 중단 |

## 4. 관계

`ontology.RELATIONS` 의 64개 관계다 (R1~R64, 키는 코드와 같다). 방향은 출발 → 도착, 수도 그 방향으로 읽는다. 저장: **키** = 외래 키 칸, **연결 표** = N:M 표, **JSON** = JSON 안의 번호, **글** = 경로·종류+번호 글자. 비고의 "사본에 적지 않는다"는 `UNMIRRORED`, "따라가지 않는다"는 `UNTRAVERSED` 다.

| # | 출발 | 관계 | 도착 | 수 | 저장 | 물리 위치 | 비고 |
|---|---|---|---|---|---|---|---|
| R1 | 파트너 | 공급한다 | 솔루션 | 1:N | 키 | `solutions.partner_id` | 솔루션은 파트너가 없을 수 있다. 파트너를 지우면 칸만 비운다 |
| R2 | 고객 | 가진다 | 프로젝트 | 1:N | 키 | `businesses.customer_id` | 프로젝트는 고객이 반드시 있다 |
| R3 | 솔루션 | 붙는다 | 자료 | 1:N | 키 | `solution_files.solution_id` | 솔루션을 지우면 함께 지워진다 |
| R4 | 활동 기록 | 다룬다 | 솔루션 | N:M | 연결 표 | `activity_solutions` |  |
| R5 | 활동 기록 | 관련된다 | 고객 | N:M | 연결 표 | `activity_customers` | 고객 상세에서는 접촉 이력 카드로 보인다 (`RELATED_EXCLUDE`) |
| R6 | 활동 기록 | 관련된다 | 프로젝트·영업기회 | N:M | 연결 표 | `activity_businesses` `activity_opportunities` | 프로젝트는 `activity_businesses`, 영업기회는 `activity_opportunities`. 영업기회는 사람이 고른다 (AI 정리·올리기는 만들지 않는다) |
| R7 | 활동 기록 | 관련된다 | 파트너 | N:M | 연결 표 | `activity_partners` |  |
| R8 | 활동 기록 | 나온다 | 후속 조치 | 1:N | 키 | `follow_ups.activity_id` | 활동 기록을 지우면 함께 지워진다 |
| R9 | 활동 기록 | 나온다 | 고객 니즈 | 1:N | 키 | `customer_needs.activity_id` | 선택 (직접 추가한 니즈는 비어 있다). 활동 기록을 지우거나 줄을 빼면 손대지 않은 니즈(새 니즈·메모 없음·영업기회 없음)만 지우고 나머지는 나온 곳만 비운다 (`app/needs.py`) |
| R10 | 고객 니즈 | 의 것이다 | 고객 | N:1 | 키 | `customer_needs.customer_id` `customer_needs.customer_name` | 쓴 고객 이름 글자도 남긴다. 등록된 고객과 정규화한 이름이 정확히 하나로 맞을 때만 잇는다. 고객 연결이 바뀌면 묶인 영업기회에서 풀린다. 고객을 지우면 연결만 풀린다 |
| R11 | 후속 조치 | 맡는다 | 사용자 | N:1 | 키 | `follow_ups.owner_user_id` `follow_ups.owner` | 쓴 담당 글자도 남긴다. 활성 사용자 이름과 정확히 같을 때만 잇는다 |
| R12 | 제안 건 | 대상으로 한다 | 고객 | N:1 | 키 | `proposals.customer_id` | 특정 고객 제안은 필수, 여러 고객 제안은 비어 있다 (`target_kind`) |
| R13 | 제안 건 | 발판으로 한다 | 프로젝트 | N:1 | 키 | `proposals.business_id` | 선택. 그 고객의 프로젝트여야 한다 |
| R14 | 제안 건 | 조합한다 | 솔루션 | N:M | 연결 표 | `proposal_solutions` | 방향을 고른 뒤에만 채워진다. 그때 이어진 영업기회의 검토 솔루션(R28)에도 더한다 |
| R15 | 제안 건 | 후보에 더한다 | 솔루션 | N:M | JSON | `proposals.extra_solution_ids` | 직접 추가한 후보. 보류 솔루션을 후보로 넣을 때 쓴다 (보류가 아닌 솔루션은 이미 후보). 해석기로 따라간다 |
| R16 | 제안 방향 | 쓴다 | 솔루션 | N:M | JSON | `proposals.directions` | 역할 글과 함께. 따라가지 않는다 |
| R17 | 제안 방향·구성안 장·리서치 제안 | 근거로 삼는다 | 솔루션·자료·고객·프로젝트·파트너·활동 기록·리서치 보고서·영업기회·사업 모델 | N:M | 글 | `proposals.directions` `proposals.outline` `research_reports.suggestions` | 지식 사본 경로 글자. 해석 `ontology.parse_rel`(옛 `businesses/N.md` 도 읽는다), 표시 `sources.describe_source`, 존재 확인 `proposals.check_sources`. 따라가지 않는다 |
| R18 | 리서치 제안 | 민다 | 솔루션 | N:M | JSON | `research_reports.suggestions` | 해석기로 따라간다. 솔루션을 지워도 낡은 번호가 남는다 |
| R19 | 리서치 보고서 | 등록된다 | 솔루션 | 1:N | 키 | `solutions.origin_type` `solutions.origin_id` `solutions.origin_item` | `origin_type='research'`, `origin_id` = 보고서 번호, `origin_item` = `suggestion:N`/`trend:N`. 제약 없는 번호라 조사를 지우면 응용 코드가 비운다. 같은 항목은 두 번 등록되지 않는다. 등록한 것은 솔루션 표에 있지만 `candidate_since` 가 있어 솔루션이 아니라 **리서치 자료**이다 (2026-12-31) |
| R20 | 올리기 묶음 | 담는다 | 올린 파일 | 1:N | 키 | `intake_files.intake_id` |  |
| R21 | 올린 파일 | 원본이다 | 활동 기록·솔루션·파트너·고객 | N:1 | 글 | `intake_files.target_type` `intake_files.target_id` | 종류+번호. 네 유형 모두 해석기로 따라간다. 대상을 지우면 비운다 (`clear_file_targets`) |
| R22 | 올리기 묶음 | 만들어진다 | 솔루션·활동 기록·고객·파트너 | 1:N | 키 | `solutions.origin_type` `solutions.origin_id` `activities.origin_type` `activities.origin_id` `customers.origin_type` `customers.origin_id` `partners.origin_type` `partners.origin_id` | `origin_type` 이 `intake`·`import`(`ORIGINS_OF_INTAKE`), `origin_id` = 묶음 번호. 새로 만든 기록만 (연결·덧붙임 제외). 묶음 쪽 그룹은 열 수 있는 사람만 보인다 |
| R23 | 리서치 실행 | 낸다 | 리서치 보고서 | 1:N | 키 | `research_reports.run_id` |  |
| R24 | 사용자 | 작성한다 | 핵심 대상 모두 | 1:N | 키 | 각 표의 `created_by_id` | 모든 핵심 대상의 `created_by_id`. 삭제 권한의 기준. 연결 목록에 올리지 않는다 (`QUIET_RELATIONS`) |
| R25 | 파트너 | 같은 회사다 | 고객 | 1:1 | 키 | `partners.customer_id` | 선택, 유일 색인. 이름이 같아도 자동으로 잇지 않고 안내만 (`app/same_company.py`). 어느 쪽을 지워도 연결만 풀린다 |
| R26 | 고객 니즈 | 모인다 | 영업기회 | N:1 | 키 | `customer_needs.opportunity_id` | 선택. 한 니즈는 영업기회 하나에만, 같은 고객의 니즈만 (묶은 니즈가 있으면 영업기회의 고객을 못 바꾼다). 제약 없는 번호 열이라 영업기회를 지우면 응용 코드가 비운다 |
| R27 | 영업기회 | 의 것이다 | 고객 | N:1 | 키 | `opportunities.customer_id` | 필수 |
| R28 | 영업기회 | 검토한다 | 솔루션 | N:M | 연결 표 | `opportunity_solutions` | 제안 후보 정렬에서 맨 앞 |
| R29 | 제안 건 | 위한 것이다 | 영업기회 | N:1 | 키 | `proposals.opportunity_id` | 선택. 그 고객의 영업기회여야 한다. 영업기회를 지우면 비운다 |
| R30 | 영업기회 | 이어진다 | 프로젝트 | 1:1 | 키 | `opportunities.project_id` | 선택, 유일 색인. 수주일 때 한 번만 새 프로젝트로 전환하거나 같은 고객의 기존 프로젝트를 잇는다. 프로젝트를 지우면 비운다 |
| R31 | 프로젝트 | 따른다 | 사업 모델 | N:1 | 키 | `businesses.bm_id` | 선택. 따르는 프로젝트가 있으면 사업 모델을 지울 수 없다 |
| R32 | 영업기회 | 접근한다 | 사업 모델 | N:1 | 키 | `opportunities.bm_id` | 선택. 따르는 영업기회가 있으면 사업 모델을 지울 수 없다 |
| R33 | 사업 모델 | 구성된다 | 솔루션 | N:M | 연결 표 | `bm_solutions` | 제안 후보 정렬에서 영업기회 다음 |
| R34 | 제안 건 | 고객을 붙인다 | 고객 | N:M | 연결 표 | `proposal_customers` | 여러 고객 제안에만, 0..n. AI 가 예시로 읽는 고객. 고객별 진행 상태는 없다. 고객을 지우면 붙임만 풀린다 |
| R35 | 제안 건 | 신규 사업으로 삼는다 | 사업 모델 | N:1 | 키 | `proposals.bm_id` | 여러 고객 제안에만, 선택. 후보 솔루션은 그 사업 모델의 것이 앞선다. 이 사업 모델은 지울 수 없다 |
| R36 | 솔루션 분야 | 묶는다 | 솔루션 | 1:N | 키 | `solutions.field_id` | 선택 (비면 "분야 미지정"). 쓰는 솔루션이 없을 때만 분야를 지운다. 따라가지 않는다 |
| R37 | 업무 보고 | 세운다 | 보고 계획 항목 | 1:N | 키 | `report_plan_items.report_id` | 보고를 지우면 함께 지워진다. 사본에 적지 않는다 |
| R38 | 보고 계획 항목 | 가리킨다 | 고객 | N:1 | 키 | `report_plan_items.customer_id` | 선택. 고객을 지우면 연결만 비운다 (항목 글은 남는다). 고객 합치기는 남는 쪽으로 옮긴다. 사본에 적지 않는다 |
| R39 | 보고 계획 항목 | 가리킨다 | 영업기회 | N:1 | 키 | `report_plan_items.opportunity_id` | 선택. 지우면 연결만 비운다. 사본에 적지 않는다 |
| R40 | 보고 계획 항목 | 가리킨다 | 프로젝트 | N:1 | 키 | `report_plan_items.business_id` | 선택. 지우면 연결만 비운다. 사본에 적지 않는다 |
| R41 | 과제 | 속한다 | 사업 방향 | N:1 | 키 | `initiatives.strategy_id` | 선택. 사업 방향을 지우면 비운다 (과제는 남는다) |
| R42 | 과제 | 다룬다 | 솔루션 | N:M | 연결 표 | `initiative_solutions` | 어느 쪽을 지워도 연결만 풀린다 (R42~R46 같음). 고객·파트너 합치기가 옮긴다 |
| R43 | 과제 | 다룬다 | 파트너 | N:M | 연결 표 | `initiative_partners` |  |
| R44 | 과제 | 다룬다 | 고객 | N:M | 연결 표 | `initiative_customers` |  |
| R45 | 과제 | 다룬다 | 영업기회 | N:M | 연결 표 | `initiative_opportunities` |  |
| R46 | 과제 | 다룬다 | 프로젝트 | N:M | 연결 표 | `initiative_projects` | 물리 열은 `business_id` |
| R47 | 사업 방향 | 붙는다 | 공간 자료 | 1:N | 키 | `workspace_files.strategy_id` | 사업 방향을 지우면 함께 지워진다 |
| R48 | 과제 | 붙는다 | 공간 자료 | 1:N | 키 | `workspace_files.initiative_id` | 과제를 지우면 함께 지워진다 |
| R49 | 과제 | 맡는다 | 사용자 | N:1 | 키 | `initiatives.owner_user_id` | 선택. 만들 때 기본은 만든 사람. 사용자를 지우면 비운다 |
| R50 | 담당자 | 의 사람이다 | 고객 | N:1 | 키 | `contacts.customer_id` | 고객·파트너 칸 중 정확히 하나. 회사를 지우면 함께 지워진다. 합치기는 남는 쪽으로 옮긴다 |
| R51 | 담당자 | 의 사람이다 | 파트너 | N:1 | 키 | `contacts.partner_id` | R50 과 같다 |
| R52 | 담당자 | 관여한다 | 영업기회 | N:M | 연결 표 | `opportunity_contacts` | 같은 고객의 담당자만 (응용 규칙). 고객을 바꾸면 다른 고객의 담당자 연결은 풀린다 |
| R53 | 담당자 | 참석했다 | 활동 기록 | N:M | 연결 표 | `activity_contacts` | 그 활동 기록의 고객·파트너 담당자만. 활동 기록 저장이 이름이 정확히 하나 맞는 담당자를 미리 체크한다 (우리 직원 이름 제외) |
| R54 | 솔루션 분야 | 묶는다 | 고객 니즈 | 1:N | 키 | `customer_needs.field_id` | 선택. 사용 중인 분야만 새로 고른다. 니즈가 쓰는 분야는 지울 수 없다. 따라가지 않는다 |
| R55 | 과제 | 기획한다 | 사업 모델 | N:M | 연결 표 | `initiative_bms` | 과제 폼은 신규 사업만 새로 고른다. 사업 모델로 옮겨도 연결은 남는다. 어느 쪽을 지워도 연결만 풀린다 |
| R56 | 본부 영업기회 | 후보로 붙는다 | 솔루션 | N:M | 연결 표 | `dept_opportunity_solutions` | 업셀링 후보. 이유 한 줄 `reason`, 만든 곳 `source`(빈 글 = 사람, `ai` = AI 추천 반영). 후보를 이으면 검토 상태가 "후보 있음". 사본에 적지 않는다 |
| R57 | 활동 기록 | 관련된다 | 본부 영업기회 | N:M | 연결 표 | `activity_dept_opportunities` | 사람이 고른다 (AI 정리·올리기는 만들지 않는다). 사본에 적지 않는다 |
| R58 | 본부 영업기회 | 의 것이다 | 고객 | N:1 | 키 | `dept_opportunities.customer_id` | 선택. 발주처가 비슷한 고객을 안내만 하고 사람이 고른다. 고객을 지우면 비운다. 사본에 적지 않는다 |
| R59 | 계약 기록 | 맺는다 | 고객 | N:1 | 키 | `contracts.customer_id` | 주 상대방이 고객일 때. 고객을 지우면 비운다. 사본에 적지 않는다 |
| R60 | 계약 기록 | 맺는다 | 파트너 | N:1 | 키 | `contracts.partner_id` | 주 상대방이 파트너일 때. 파트너를 지우면 비운다. 사본에 적지 않는다 |
| R61 | 영업기회 | 관련된다 | 계약 기록 | N:M | 연결 표 | `opportunity_contracts` | 기본 계약 하나를 영업기회 여러 건이 함께 가리킬 수 있다. 사본에 적지 않는다 |
| R62 | 프로젝트 | 맺었다 | 계약 기록 | N:M | 연결 표 | `project_contracts` | 물리 열은 `business_id`. 사본에 적지 않는다 |
| R63 | 계약 기록 | 바꾼다 | 계약 기록 | N:1 | 키 | `contracts.parent_id` | 변경 계약 → 원 계약. 원 계약을 지우면 비운다. 따라가지 않는다 |
| R64 | 영업기회 | 수주했다 | 솔루션 | N:M | 연결 표 | `opportunity_won_solutions` | 수주할 때 실제로 들어간 솔루션. 사람이 확인했는지는 `opportunities.won_solutions_state` (비면 안 적음). 따라가지 않는다 |

**관계 표에 없는 저장된 연결**: 리서치 자료가 쓰인 곳은 `material_uses`(자료, 대상 유형, 대상 번호, 붙인 때 `attached_at`, AI 가 근거로 든 때 `cited_at`, 뺀 때 `excluded_at`)에 있다. 대상 유형이 여럿(`ontology.MATERIAL_TARGETS`)이라 관계 번호를 두지 않고 `app/materials.py` 가 읽고 쓴다.

수주에서 거꾸로 묻는 질문은 `app/lineage.py`·`app/pipeline_stats.py` 가 답한다 (시험 `tests/test_lineage.py`):

| 조합 질문 | 따라가는 연결 | 화면 |
|---|---|---|
| 이 수주는 어느 활동에서 시작됐나? | 영업기회 ←R26— 니즈 ←R9— 활동 기록 ∪ 영업기회 ←R6— 활동 기록, 가장 이른 것 | 영업기회 상세 "이 수주의 출발점", 분석 |
| 이 리서치 자료가 수주로 이어졌나? | 자료 → (`material_uses` ∪ R14 ∪ R28) → 제안 건 —R29→ 영업기회 ∪ 영업기회, 수주만 | 리서치 자료의 "쓰인 곳" 아래 |
| 함께 수주된 솔루션 조합은? | 수주한 영업기회 —R64→ 솔루션, 둘씩 (`won_solutions.recorded`). 안 적은 건은 수주한 영업기회 ←R29— 고른 방향이 있는 제안 건 하나 —R14→ 솔루션, 둘씩 (`sent_solutions.of`). 고른 방향이 없으면 —R28→ 솔루션 ∪ 마지막 제안 건의 솔루션 | 분석 "함께 수주된 솔루션 조합", 니즈 상세 "함께 수주된 조합" |
| 이 수주는 어느 공고·본부 건에서 왔나? | 영업기회의 `source_type`·`source_id` | 영업기회 상세 "이 수주의 출발점", 분석 |
| 이 제안·프로젝트·사업 모델·계약은 무엇에서 시작됐나? | 그 기록의 `source_type`·`source_id` (`app/record_sources.py`) | 상세의 "나온 곳" |

### 4.1 따라가기 규칙

- 키·연결 표 관계는 물리 위치(`physical`)와 ORM 메타데이터로 엔진(`app/relations.py`)이 저절로 따라간다. JSON·글 관계만 `ontology.RESOLVERS` 에 양방향 해석기를 둔다: R15·R18·R21 (`JSON_BACKED`).
- **따라가지 않는 관계** (`UNTRAVERSED`, 이유는 비어 있지 않아야 한다):
  - R16: 방향은 제안 건의 JSON 안에만 있어 따라갈 대상 기록이 없다 (선택한 방향의 솔루션은 R14 로 따라간다)
  - R17: 근거는 방향·장·제안 안의 지식 사본 경로 글자라 대상 기록이 없다. 해석은 parse_rel / sources.py
  - R36: 분야는 관리자가 고치는 분류 목록이라 상세 화면이 없다. 솔루션 화면의 속성 줄·목록의 묶어 보기로 보이고 연결 목록에는 올리지 않는다
  - R54: R36 과 같다: 분야는 상세 화면이 없다. 고객니즈 화면의 속성 줄·목록의 묶어 보기로 보인다
  - R63: 변경 계약 → 원 계약은 같은 유형끼리라 계약 상세의 속성 줄('원 계약'·'변경 계약')로만 보인다
  - R64: 사람이 확인했는지(`won_solutions_state`)와 지금 수주인지를 함께 봐야 뜻이 있어 `app/won_solutions.py` 로만 읽는다. 영업기회 상세의 핵심 정보와 솔루션 상세의 '수주한 영업기회' 에 보인다
- **연결 목록에서 빼는 관계**: R24 작성자 (`QUIET_RELATIONS`, `path_query` 로는 따라간다). 상세 화면이 속성 줄·특수 구역으로 이미 보이는 그룹은 `RELATED_EXCLUDE`, 왼쪽 내용 칸으로 올라오는 카드와 "+ …" 동작은 `MAIN_GROUPS`, 그룹 순서는 `GROUP_ORDER`. 상세 화면은 바로 이어진 카드에 나온 기록을 따라가서 얻는 카드에서 뺀다(`related(once=True)`: 수주로 생긴 프로젝트의 제안). 지식 사본은 그대로 모두 적는다 (2027-01-01).
- **지식 사본의 "## 연결" 에 적지 않는 관계** (`UNMIRRORED`): R37~R40(업무 보고는 팀 내부 보고), R56~R58(다른 부서 영업 데이터), R59~R62(계약 기록은 보안팀 검토 전이라 사본을 만들지 않는다). 사본 카드는 R3·R19·R21·R22 도 따로 적거나 빼고 적는다 (`knowledge.CARD_EXCLUDE`).
- **화면 동작**: 상세 화면의 "연결된 것"(`templates/_related.html`, `relations.related_for_page`)과 사본의 "## 연결" 이 같은 조회 `ontology.related(db, 대상, viewer=…)` 를 쓴다 (보는 이름 `VIEW_LABELS`, 그룹마다 10개와 전체 건수, "모두 보기" 주소). 목록 걸러 보기 `?customer_id=` 등은 `LIST_FILTERS`(어느 관계 그룹과 뜻이 같은지, 틀린 번호는 빈 목록), 목록의 "연결" 칸은 `LIST_LINKS`(쪽의 번호만 묶어 센다), "최근 활동" 칸은 `LIST_LATEST_ACTIVITY`. 올리기 묶음에 닿는 그룹은 열 수 있는 사람만 (`origin.can_open_intake`), 팀 공유 기록은 볼 수 있는 것만 센다 (8장).
- **새 유형·관계를 더하는 법**: ① `_TYPE_LIST`·`RELATIONS`(`physical` 을 정확히) ② `VIEW_LABELS` 양방향 ③ JSON·글이면 `RESOLVERS`, 따라가지 않으면 `UNTRAVERSED` 에 이유 ④ 건너서 얻는 관계는 `DERIVED`. 빠뜨리면 `tests/test_related.py` 가 깨진다. 이 문서의 4·5장 표도 고친다.

## 5. 따라가서 얻는 관계

저장하지 않고 저장된 관계의 경로로만 정의한다 (`ontology.DERIVED`, 18개). `←R5—` 는 관계를 거꾸로, `—R4→` 는 앞으로 따라간다. 경로의 다른 D 키는 그 관계를 펼쳐 넣는다.

| 키 | 이름 (출발한 대상의 눈) | 출발 → 도착 | 경로 (여럿이면 합집합) |
|---|---|---|---|
| D1 | 이야기된 솔루션 | 고객 → 솔루션 | 고객 ←R5— 활동 기록 —R4→ 솔루션 |
| D2 | 제안된 솔루션 | 고객 → 솔루션 | 고객 ←R12— 제안 건 —R14→ 솔루션 ∪ 고객 ←R34— 여러 고객 제안 —R14→ 솔루션 |
| D3 | 솔루션이 들어간 제안 건 | 파트너 → 제안 건 | 파트너 —R1→ 솔루션 ←R14— 제안 건 |
| D4 | 솔루션이 닿은 고객 | 파트너 → 고객 | 파트너 —R1→ 솔루션 → D7 → 고객 |
| D5 | 이야기된 프로젝트 | 솔루션 → 프로젝트 | 솔루션 ←R4— 활동 기록 —R6→ 프로젝트 |
| D5b | 활동에서 이야기된 영업기회 | 솔루션 → 영업기회 | 솔루션 ←R4— 활동 기록 —R6→ 영업기회 |
| D6 | 남은 후속 조치 | 고객 → 후속 조치 | 고객 ←R5— 활동 기록 —R8→ 후속 조치 (완료하지 않은 것) |
| D7 | 관심을 보인 고객 | 솔루션 → 고객 | 솔루션 ←R4— 활동 기록 —R5→ 고객 ∪ 솔루션 ←R14— 제안 건 —R12·R34→ 고객 ∪ 솔루션 ←R28— 영업기회 —R27→ 고객 |
| D8 | 따르는 프로젝트의 고객 | 사업 모델 → 고객 | 사업 모델 ←R31— 프로젝트 ←R2— 고객 |
| D9 | 니즈가 나온 활동 기록 | 영업기회 → 활동 기록 | 영업기회 ←R26— 고객 니즈 ←R9— 활동 기록 |
| D10 | 같은 회사 고객의 프로젝트 | 파트너 → 프로젝트 | 파트너 —R25→ 고객 —R2→ 프로젝트 |
| D11 | 같은 회사 고객의 영업기회 | 파트너 → 영업기회 | 파트너 —R25→ 고객 ←R27— 영업기회 |
| D12 | 같은 회사 고객에게 한 제안 건 | 파트너 → 제안 건 | 파트너 —R25→ 고객 ←R12— 제안 건 |
| D13 | 같은 회사 파트너가 공급하는 솔루션 | 고객 → 솔루션 | 고객 ←R25— 파트너 —R1→ 솔루션 |
| D14 | 아직 제안하지 않은 솔루션 | 고객 → 솔루션 | (고객 → D1 → 솔루션 ∪ 고객 ←R27— 영업기회 —R28→ 솔루션) **빼기** D2 |
| D15 | 영업기회의 제안 건 | 프로젝트 → 제안 건 | 프로젝트 ←R30— 영업기회 ←R29— 제안 건 |
| D16 | 이야기된 솔루션 | 프로젝트 → 솔루션 | 프로젝트 ←R6— 활동 기록 —R4→ 솔루션 |
| D17 | 이야기된 솔루션의 파트너 | 프로젝트 → 파트너 | 프로젝트 → D16 → 솔루션 ←R1— 파트너 |

- **빼기**: `Derived.minus` 에 뺄 D 키를 적으면 엔진(`relations._derived_ids`·`_reach`)이 출발 기록마다 차집합을 구한다. D14 가 고객 상세 왼쪽 칸의 "아직 제안하지 않은 솔루션" 카드이고 솔루션마다 "제안 만들기"가 붙는다.
- 고객의 고객 니즈는 저장된 R10 의 반대 방향이라 따로 정의하지 않았다. 솔루션을 언급한 리서치 제안도 R18 의 반대 방향이다.
- 경로의 방향·유형이 저장된 관계와 맞는지 `tests/test_related.py` 가 검사한다. `ontology.path_query(db, 시작, ["R1", "R14", "R12"])` 는 관계 키를 차례로 따라간다 (`"R6:project"` 로 도착 유형을 정하고 `"D7"` 도 쓴다). 앱 코드는 부르지 않고 아래 확인 질문과 시험이 쓴다.

### 5.1 확인 질문

여러 관계를 건너야 답하는 질문이다. `tests/relfix.py` 의 작은 세계로 확인했고 같은 질문이 `tests/test_related.py` 에 자동 시험으로 있다 (질문 2 는 `tests/test_ux_features.py` 가 화면까지 본다).

| 질문 | 경로 | 답 (작은 세계) |
|---|---|---|
| 1. 이 파트너의 솔루션이 들어간 제안 건과 그 고객은? | `path_query(파트너, ["R1","R14","R12"])`, D3 | 그린에너지테크 → "한빛 에너지 절감 제안" → 한빛병원 |
| 2. 이 고객에게 이야기된 솔루션 중 아직 제안하지 않은 것은? | D14 = (D1 ∪ 영업기회 검토 솔루션) − D2 | 한빛병원 → 스마트 조명 제어 |
| 3. 이 솔루션에 관심을 보인 고객들의 남은 후속 조치는? | `path_query(솔루션, ["D7","D6"])` | 설비 예지보전 센서 → 대성물류센터 "계약 검토"·"현장 방문 일정", 미래제조 "설비 목록 요청" |
| 4. 이 프로젝트에서 논의된 솔루션을 공급하는 파트너는? | `path_query(프로젝트, ["R6","R4","R1"])`, D17 | 한빛병원 설비 유지보수 → 그린에너지테크 |
| 5. 올리기로 만든 활동 기록의 니즈 중 영업기회가 된 것은? | `path_query(묶음, ["R22:activity","R9"])` + R26 | 미래제조 "설비 고장 예측" → 영업기회 "미래제조 예지보전" |

소스를 조합하는 질문 가운데 분야로 맞추는 것은 따라가기 엔진이 아니라 `app/matching.py` 가 답한다 (분야 R36·R54 는 상세 화면이 없는 분류라 따라가지 않고, 같은 분야의 기록이 수백 건일 수 있어 정해진 수의 질의로 센다). 시험은 `tests/test_matching.py`.

| 조합 질문 | 답하는 곳 | 화면 |
|---|---|---|
| 이 니즈에 맞는 솔루션과 근거는? | `for_need` (니즈 —R54→ 분야 ←R36— 솔루션) | 니즈 상세 "맞춰 볼 솔루션" |
| 이 니즈에 권할 솔루션 묶음과 근거는? | `won_combos` (이 분야의 솔루션이 든, 함께 수주된 조합과 그 수주 건수) | 니즈 상세 "함께 수주된 조합" |
| 같은 니즈를 가진 다른 고객은? | `for_need().others` (니즈 —R54→ 분야 ←R54— 니즈 —R10→ 고객) | 니즈 상세, 같은 카드 |
| 이 솔루션을 아직 제안하지 않은 고객은? | `for_solution` ((같은 분야의 열린 니즈의 고객 ∪ 이야기한 고객 ∪ 영업기회에서 검토한 고객) − 제안한 고객(R14→R12, R14→R34)) | 솔루션 상세 "제안해 볼 고객" |
| 니즈는 있는데 솔루션이 없는 곳은? | `gaps` | 고객 니즈 목록 위, 분야로 묶은 목록 |
| 분야를 안 적은 니즈 가운데 맞을 만한 것은? | `need_fields.for_solution`·`for_need` (겹치는 낱말, 연결을 만들지 않음) | 솔루션·니즈 상세의 같은 카드 |

## 6. 행위

조건은 코드가 실제로 강제하는 것만 적는다. "누구나"는 그 기록을 볼 수 있는 로그인 사용자 모두이고, 삭제는 작성자·관리자(`security.can_delete`)다. 삭제 확인 화면의 "지우면 이렇게 돼요"는 `ontology.DELETE_EFFECTS`, 끊기는 연결 건수는 `DELETE_IMPACT`.

### 6.1 대상별

| 대상 | 행위 | 조건 (지금 코드) | 누가 |
|---|---|---|---|
| 솔루션 | 등록·수정 | 이름 필수, 단계는 목록 안, 파트너는 등록된 것. 사업방식은 목록 값만(틀리면 400), 메모 300자까지. 분야는 사용 중인 분야나 이미 가진 분야만(틀리면 400). 칸이 폼에 왔는지는 숨은 칸(`business_types_present`·`field_present`)으로 알고 없으면 그대로 둔다 | 누구나 |
| 솔루션 | 준비 단계 변경 | 목록 안이면 어디로든 (순서 강제 없음) | 누구나 |
| 솔루션 | AI 초안 받기 | 초안은 폼에 미리 채울 뿐 저장은 사람이 한다. 사업방식·분야는 제안만 (이미 있는 값은 지우거나 바꾸지 않는다) | 누구나 |
| 솔루션 | 분야만 바꾸기 | 카드 보기의 끌어 놓기·미리보기. 사용 중인 분야나 비움만. 고침 표시가 다르면 저장하지 않는다(409, 강제 저장 없음) | 누구나 |
| 솔루션 | 삭제 | 막는 조건 없음. 자료·사본·단계 이력이 함께 지워지고 연결은 풀린다 | 작성자·관리자 |
| 솔루션 목록 | 묶어 보기 | `?group=field/stage/business_type/partner`(없음 `none`, `SOLUTION_GROUPS`). 걸러진 목록 전부를 쪽 없이 묶는다. 고른 기준은 쿠키 `solution_group` | 누구나 |
| 솔루션 목록 | 보기 전환 | `?view=board/table`(`SOLUTION_VIEWS`, 기본 카드 보기). 카드 보기는 묶는 기준의 기본이 분야이고 카드 안은 파트너사명 가나다순이다. 고른 보기는 쿠키 `solution_view` | 누구나 |
| 솔루션 분야 | 더하기·이름 고치기·순서·사용 끄기/켜기·지우기 | 이름은 비거나 30자 초과·같은 이름(공백·대소문자 무시)이면 400. 지우기는 쓰는 솔루션·니즈가 없을 때만. 이름을 고치거나 끄면 쓰는 솔루션의 사본을 다시 쓴다 | 관리자 |
| 자료 | 올리기 / 종류 변경 / 삭제 | 크기 제한 | 누구나 / 누구나 / 작성자·관리자 |
| 고객 | 삭제 | 프로젝트·제안 건·영업기회가 있으면 불가. 니즈는 연결만 풀리고 같은 회사 연결도 풀린다 | 작성자·관리자 |
| 파트너 | 삭제 | 막는 조건 없음. 솔루션의 파트너 칸이 비워진다. 담당자는 함께 지워진다 | 작성자·관리자 |
| 고객·파트너 | 합치기 | 미리 보기 → 확인 → 백업 먼저(실패하면 중단) → 한 트랜잭션으로 연결 이동·글 덧붙임·삭제. 사라지는 이름은 남는 쪽의 다른 이름이 된다. 같은 회사 연결이 양쪽에 다르게 있으면 막는다. 등록 경로·작성자는 옮기지 않는다 | 관리자 |
| 고객·파트너 | 중복 후보 보기·"다른 회사임" | 기계 신호 + 선택한 AI 확인 (AI 에는 회사 이름과 다른 이름만 보낸다) | 관리자 |
| 담당자 | 등록·수정·삭제 | 고객·파트너 중 하나. 연락처 메모 "담당자로 나누기"는 코드 파서가 후보를 보이고 사람이 저장한다 (AI 미사용). 연락처 메모 일괄 정리는 관리자 | 누구나 / 작성자·관리자 |
| 프로젝트 | 등록·수정 | 고객 필수. 상태는 비었거나 목록 값(틀리면 폼 오류), 고치는 기록의 목록 밖 옛 글은 그대로 다시 받는다. 영업기회와 이어진 프로젝트는 고객을 바꿀 수 없다 | 누구나 |
| 프로젝트 | 삭제 | 막는 조건 없음. 이어진 영업기회의 `project_id`, 제안 건의 프로젝트가 비워진다 | 작성자·관리자 |
| 영업기회 | 등록·수정 | 이름·고객 필수. 같은 고객의 아직 묶이지 않은 니즈만 묶는다. 묶은 니즈·이어진 프로젝트·제안 건이 있으면 고객을 바꿀 수 없다. 검토 사업방식 0..3개(틀리면 400). 진행 칸은 숨은 칸 `progress=1` 이 있을 때만 | 누구나 |
| 영업기회 | 단계 변경 | 어디로든. 수주·실패는 사유 화면(`/close`)을 거친다. 확인 항목을 다 채우지 않아도 넘어가고 남은 개수만 알린다 | 누구나 |
| 영업기회 | 프로젝트로 전환 | 수주이고 `project_id` 가 비었을 때 한 번만 (`UPDATE … WHERE project_id IS NULL` 이 하나만 성공). 새 프로젝트(사업 모델을 이어받음, 상태는 빈 값)를 만들거나 같은 고객의 다른 영업기회와 이어지지 않은 기존 프로젝트를 잇는다 | 누구나 |
| 영업기회 | AI 분석 [반영] | 활동 기록을 저장하면 연결된 진행 중 영업기회마다 `opportunity_review` 가 대기열에 들어간다. 제안은 사람이 [반영]해야 바뀌고 이력에 "AI 제안"과 근거가 남는다. 닫힌 건은 반영하지 않는다 | 누구나 |
| 영업기회 | 삭제 | 묶은 니즈는 풀리고(남는다) 제안 건 연결은 비워진다. 프로젝트는 남는다 | 작성자·관리자 |
| 본부 영업기회 | 가져오기 | SAP 엑셀을 관리코드로 맞춰 원본 칸만 덮어쓰고 사람 칸은 둔다. 화면 가져오기는 관리자, 받는 폴더 자동 가져오기는 `app/dept_inbox.py`. 지우는 화면은 없다 | 관리자 |
| 본부 영업기회 | 고객 잇기·검토 상태·메모·후보 추가/빼기·AI 추천 반영 | AI 추천은 근거와 확신을 붙인 초안이고 [반영]해야 후보(`source="ai"`)가 된다. 건수·금액은 코드가 센다 | 누구나 |
| 사업 모델 | 등록·수정·삭제 | 이름 필수. 대표 사업방식은 비었거나 목록 값 하나. 따르는 프로젝트·영업기회가 있거나 여러 고객 제안 건이 신규 사업으로 삼았으면 지울 수 없다 (`opportunities.bm_delete_problem`) | 누구나 / 작성자·관리자 |
| 신규 사업 | AI 안 만들기 → 사업화 | `bm_ideas` 는 초안. 사업화하면 사업 모델로 옮긴다 (R55 연결은 남는다) | 누구나 |
| 활동 기록 | AI 정리 → 저장 | 원문 필수. 초안은 저장 전까지 반영 안 됨. 저장이 참석한 담당자를 잇는다(R53) | 누구나 |
| 활동 기록 | 삭제 | 후속 조치는 함께 지워지고, 손대지 않은 니즈만 지워진다 | 작성자·관리자 |
| 고객 니즈 | 줄 저장·직접 추가 | 고객 글이 바뀌어 연결 고객이 달라지면 묶인 영업기회에서 풀린다 | 누구나 |
| 후속 조치 | 완료 표시 / 되돌리기 | 완료 시각 `done_at` 을 적는다. 되돌리기는 화면이 본 완료 시각이 그대로일 때만 | 누구나 |
| 제안 건 | 만들기 | 특정 고객: 고객 필수, 프로젝트·영업기회는 그 고객의 것. 여러 고객: 그룹 이름 필수, 보낼 고객 0..n, 사업 모델 선택 (고객·프로젝트·영업기회 칸은 무시). 검토 사업방식 기본값은 영업기회의 것 → 사업 모델의 대표 사업방식 → 빈 값 | 누구나 |
| 제안 건 | 대상 수정 | 종류는 바꾸지 않는다. 검토 사업방식을 바꿔도 이미 만든 방향·구성안은 지우지 않는다 | 누구나 |
| 제안 건 | 방향 만들기 | 진행 중 AI 작업 없음, 후보 1개 이상. 후보 = 보류가 아닌 모든 솔루션 + 직접 추가한 솔루션(`proposals.candidate_condition`). 집합은 그대로이고 순서만 영업기회 검토 솔루션 → 사업 모델의 솔루션 → 나머지, 각 묶음 안에서 검토 사업방식을 지원하는 것이 먼저 (`proposals.priority_groups`). 프롬프트에는 200개까지 | 누구나 |
| 제안 건 | 방향 선택 | 방향의 솔루션이 아직 있어야 한다. 다른 방향을 고르면 구성안·제안서·대화를 비운다 | 누구나 |
| 제안 건 | 다듬기 대화 / 구성안 만들기 | 방향을 고른 뒤 | 누구나 |
| 구성안 장 | 수정·추가·삭제·이동 | 표지 첫 장 고정, 최대 16장. 고치면 "제안서 완료" → "구성안" | 누구나 |
| 확인 항목 | 확인함 / 되돌리기 | | 누구나 |
| 제안 건 | 제안서 만들기 | 구성안 있음. 확인 항목이 남아도, 품질 검사 경고가 있어도 막지 않고 알린다 | 누구나 |
| 업무 보고 | 만들기·점검·계획·확정·풀기 | 팀·단위·기간마다 하나. 확정은 집계를 스냅숏으로 굳힌다. 다음 보고가 이미 점검했으면 확정을 풀 수 없다 (`docs/rules/업무-보고.md`) | 누구나 / 삭제는 작성자·관리자 |
| 사업 방향·과제 | 등록·수정·삭제 | 과제는 사업 방향(R41)·담당(R49)·연결(R42~R46, R55)을 고른다. 과제 폼의 연결 칸은 `visibility.relink` 로 저장한다 | 누구나 / 작성자·관리자 |
| AI 대화 | 묻기 · [반영] · [웹에서 찾기] | 대상은 `COWORK_TARGETS`. 제안은 [반영]해야 기록이 바뀐다. 웹 조사는 사람이 눌러야 돈다 | 누구나 |
| 팀 대화 | 글 쓰기 · @부르기 · 내 글 지우기 · 후속 조치로 만들기 · 활동 기록으로 남기기 | 대상은 `TEAM_CHAT_TARGETS`. 4,000자까지. 소속 팀이 있어야 쓴다. 글 하나로 후속 조치와 활동 기록을 각각 한 번 | 같은 팀 (그 기록을 볼 수 있는 사람) |
| 정렬 점검 | 점검 | 저장하면 자동으로(낮은 우선순위) 또는 사람이 눌러 돈다. 판단은 참고다 | 누구나 |
| 올리기 묶음 | 올리기 → 정리 → 저장 / 버리기 | 한 번만 저장. AI 는 추가만 (예외: 연락처 추가). 사람 이름이 있는 연락처는 담당자 기록으로 | 올린 사람·관리자 |
| 올리기 묶음 (명함 파일) | 올리기 → (열 지정) → 저장 / 버리기 | `.vcf`·`.csv`·`.xlsx` 하나, 2,000장까지. AI 를 쓰지 않고 파서가 정리안을 만든다 (`Intake.source = "cards"`). 등록 경로는 `import` 라 "AI 생성"이 붙지 않는다 | 올린 사람·관리자 |
| 메모함 | 기록 / 원문만 보관 / 기록 안 함 | 본인 메모만. 기록하면 `activity_id` 가 생긴다. 정리 중(`record_job_id`)에는 다시 누르거나 치울 수 없다 | 본인 |
| 활동 기록 | 확인함 | `review_state` 가 `pending`(확인 전)인 회의록. 고른 후속 조치·니즈·새 이름을 그때 만들고 `done` 으로. `kept`(원문만)는 확인이 없다 | 기록한 본인 |
| 입찰 공고 | 별표·메모 | 사람마다 따로 (AI 가 읽지 않는다). 조건 설정·지금 받기는 관리자 | 누구나 / 관리자 |
| 입찰 공고·본부 영업기회 | 영업기회 만들기 | 값을 채운 만들기 화면을 연다. 저장하면 영업기회에 나온 곳을 적는다. 볼 수 있는 영업기회가 이미 거기서 나왔으면 그리로 간다 (2027-01-01) | 누구나 |
| 리서치 | 지금 조사 / 주제 관리 / 일정 / AI 주제 추천 | 한 번에 한 실행. 주제는 분야 체크 상자마다 하나씩 만든다 (이름 중복 규칙 없음). 추천은 저장하지 않는다 | 관리자 |
| 리서치 제안·동향 | 자료로 담기 | 리서치 자료로 만든다 (R19, `solutions.candidate_since`). 솔루션으로 올리는 행위는 없다 | 누구나 |
| 리서치 자료 | 옛 등록 옮기기 / 모두 되돌리기 | 등록 경로가 리서치인 솔루션을 리서치 자료로. 건수를 보고 누른다. 등록 경로를 모르는 옛 등록은 하나씩 옮기고 되돌린다(만든 사람·관리자) | 관리자 |
| 리서치 자료 | 붙이기 / 빼기 | 제안·사업 방향·신규 사업·사업 모델·본부 영업기회·입찰 공고·주간 업무 보고에 근거로 붙인다 (`material_uses`, 유형은 `ontology.MATERIAL_TARGETS`). 빼면 AI 가 그 기록에서 저절로 다시 고르지 않는다. AI 가 인용한 것은 저절로 쓰인 곳에 남는다 | 누구나 |
| 팀 | 만들기·이름·지우기 | 지우면 그 팀으로 적힌 기록의 팀을 비운다 (`visibility.clear_team`) | 관리자 |

### 6.2 AI 가 만든 것의 표시와 정확성 장치

- **AI 생성 표시**: 등록 경로가 올리기(`intake`) 또는 리서치인 기록(솔루션·활동 기록·고객·파트너)은 화면 배지와 사본 줄 `- AI 생성: 예 (…)` 로 표시한다 (`ontology.is_ai_generated`·`AI_GENERATED_LABEL`). 새 칸은 없다. 사람이 만든 기록을 AI 초안·AI 정리로 채운 것은 표시되지 않는다 (알려진 한계).
- **확인 항목**: 근거 문제 / 확인할 점. 구성안·방향의 숫자가 출처 자료 글에 없으면 확인할 점으로 올리고, 숫자가 든 기대 효과에 "출처 없음", 웹 리서치 사본을 근거로 쓴 장에 "웹 조사 자료: 원문 확인", 출처 없는 리서치 발굴 제안에 "근거 자료 없음", 제안 대화의 없는 경로에 "출처 확인 불가"를 붙인다.
- **업무 보고 AI 문구**: AI 가 쓴 구역에 "AI 문구 · 확인해 주세요" 표지와 파일 만들기 전 안내 (보고서 파일에는 넣지 않는다). 사람이 고친 구역은 다시 쓰기가 덮지 않는다. 문구·요약 글의 숫자가 집계에 없으면 "숫자 확인" 경고.
- **다른 팀 출처**: 볼 수 없는 다른 팀 기록 출처는 "B팀 활동 기록 · 볼 수 없음"처럼 표시한다. 프롬프트는 AI 생성 기록·다른 팀 기록을 확인되지 않은 자료로 다루게 한다.
- 고객용 PPT 에서 내부 경로·작성자 메모를 걸러 내는 것은 안전망이고, 보내기 전에 사람이 처음부터 끝까지 읽는다 (`docs/rules/제안서와-PPT.md`).

### 6.3 변경 이력

| 대상 | 남는 칸 | 표 |
|---|---|---|
| 사업 방향 | 상태·합의 내용 (`STRATEGY_TRACKED_FIELDS`) | `workspace_changes` |
| 과제 | 상태·종류·담당·기한·사업 방향 (`INITIATIVE_TRACKED_FIELDS`) | `workspace_changes` |
| 영업기회 | 단계 / 금액·결정될 날·담당·다음 할 일·기한·사유·수주 결재일·확정 금액·공동 수주·함께한 곳·확인 항목 (`OPPORTUNITY_TRACKED_FIELDS`) / 수주한 솔루션 | `opportunity_stage_changes`·`opportunity_field_changes`·`opportunity_won_solution_changes` |
| 사업 모델 | 구분·개발 단계·운영 상태 (`BM_TRACKED_FIELDS`) | `bm_changes` |
| 솔루션 | 준비 단계·분야(그때의 이름) | `solution_changes` |
| 고객 니즈 | 상태·묶인 영업기회 | `customer_need_changes` |

사업 모델·솔루션·고객 니즈는 `ontology.HISTORY_FIELDS` 와 `app/history.py` 한 곳이 남기고 읽는다. 연결 표 관계 모두와 단일 키 연결(`LINK_HISTORY_FK`)은 `link_changes` 에 잇고 푼 기록이 남는다 (`app/link_history.py`). 자유 글 칸은 `text_changes` (`TEXT_HISTORY_FIELDS`), 지운 기록은 `deletion_logs` (`DELETION_TRACKED`, 관리 › 삭제 기록). 본부 영업기회는 메모만 글 이력에 남기고 원본 칸의 옛 값은 가져오기 이력에 있다.

## 7. 코드 대응

| 무엇 | 어디 |
|---|---|
| 유형·속성 이름표·주소·사본 경로·메뉴 | `ontology._TYPE_LIST`·`TYPES`, `NAV_GROUPS`·`NAV_ITEMS`·`NAV_SCOPES`·`NAV_ALIASES`·`nav_groups()` (메뉴에 넣는 유형은 `nav_group` 이 있어야 한다) |
| 코드 값·배지 색 | `CODE_LISTS`·`COLUMN_CODES`·`CODE_TONES` (`labels.py` 는 다시 내보내기만) |
| 관계·보는 이름·해석기 | `RELATIONS`·`VIEW_LABELS`·`RESOLVERS`·`UNTRAVERSED`·`UNMIRRORED`·`QUIET_RELATIONS` |
| 따라가서 얻는 관계 | `DERIVED` (`Derived.paths`·`minus`) |
| 화면 배치 | `RELATED_EXCLUDE`·`MAIN_GROUPS`·`GROUP_ORDER`·`LIST_FILTERS`·`LIST_LINKS`·`LIST_SORTS`·`MORE_LINKS`·`ACTIVITY_PREFILL` |
| 사본 경로 해석 | `rel_path`·`parse_rel`·`mirror_dir` (옛 `businesses/N.md` 도 읽는다) |
| 따라가는 엔진 | `app/relations.py` (`related`, `path_query`, `link_counts`, `related_for_page`) |
| 행위 조건 | 영업기회·사업 모델·프로젝트 `app/opportunities.py`(안내 글 `OPPORTUNITY_RULES`), 니즈 `app/needs.py`, 같은 회사 `app/same_company.py`, 등록 경로 `app/origin.py`, 담당자 `app/contacts.py`, 분야 `app/solution_fields.py`, 합치기 `app/merge.py`, 본부 영업기회 `app/dept_opps.py`, 팀 보기 `app/visibility.py`, 지우기 영향 `DELETE_EFFECTS`·`DELETE_IMPACT` |
| 검사 | `tests/test_ontology.py`(정의가 모델·표·주소·코드와 맞는지, 목록 중복 정의가 없는지), `tests/test_related.py`(양방향 따라가기·보는 이름·경로 방향·확인 질문) |

- **하지 않은 것 (의도)**: 물리 표·열 이름 바꾸기, 방향 JSON 의 솔루션 번호를 표로 옮기기, 따라가서 얻는 관계 저장, 이름 중복 확인(직접 등록 화면은 확인하지 않는다).
- **새 기술은 쓰지 않는다**: 유형 34개·관계 64개·따라가서 얻는 관계 18개이고 걸음마다 SQLite IN 질의 하나라 기록 수가 늘어도 질의 수는 늘지 않는다 (시험이 본다). 그래프 DB 는 도입하지 않았다.

## 8. 팀 보기 범위와 지식 사본

규칙은 `app/visibility.py` 한 곳, 자세한 것은 `docs/rules/대상과-데이터.md` "팀 보기 범위".

| 범위 | 유형 | 기록의 팀 |
|---|---|---|
| **팀 공유** (`visibility.SCOPED`) | 활동 기록·후속 조치·영업기회·제안 건·프로젝트·업무 보고·계약 기록 | 활동 기록·제안 건·프로젝트·계약 기록은 만들 때 만든 사람의 팀(`team_id`), 업무 보고는 만들 때 고른 팀, 영업기회는 담당의 지금 팀, 후속 조치는 활동 기록의 팀 |
| **공용** | 고객·파트너·담당자·솔루션·고객 니즈·사업 모델·리서치·입찰 공고·본부 영업기회·사업 방향·과제 | 거르지 않는다 (같은 고객이 팀마다 생기지 않게) |
| **개인** | 메모함·올리기 묶음·입찰 공고 별표와 메모 | 그 화면이 본인 것만 다룬다 |

- 기준: "누가 무엇을 했나"를 적은 업무 기록은 팀 공유, "무엇이 있나"를 적은 참조 자료는 공용.
- **누가 보나**: 관리자와 "다른 팀 보기"(`users.view_all_teams`)를 켠 사람은 모두. 그 밖에는 팀이 정해지지 않은 기록 + 내 팀 기록 + 내가 만든(영업기회는 담당인, 후속 조치는 담당이 나인) 기록. 딸린 기록(AI 대화·영업기회 분석, 보고 계획 항목)은 대상 기록을 따른다.
- **팀 대화만 다르다** (사용자 결정 2026-12-31): 관리자와 "다른 팀 보기"를 켠 사람도 자기 팀 대화만 보고, 팀이 빈 대화는 아무도 못 본다. 대화에서 만든 활동 기록(`activities.from_team_chat`)과 그 후속 조치도 같다 (`visibility.chat_work_visible`, 모든 세션에서 기본으로 뺀다).
- **거르는 곳**: 팀 공유 기록 주소는 볼 수 없으면 GET·POST 모두 404, GET 세션의 ORM 읽기는 저절로 걸러진다. 코어 질의(연결 따라가기 걸음 `relations.Edge.pairs` 등)는 `visibility.current`·`visible_ids` 로 직접 거른다. 그래서 "연결된 것"의 건수·목록 "연결" 건수·따라가서 얻는 관계가 다른 팀 기록을 세거나 거치지 않는다. 연결 목록을 통째로 바꾸는 폼은 `visibility.relink`(볼 수 없는 연결은 남긴다). POST·AI 작업·예약 작업은 거르지 않는다.
- **관계·유형은 바뀌지 않는다**: 팀 보기 범위는 보는 사람 조건이지 관계가 아니다. R1~R64 과 따라가서 얻는 관계는 그대로이고 보는 사람마다 결과만 걸러진다.
- **지식 사본은 팀 간 공유한다** (사용자 결정 2026-12-11). AI 가 읽는 `knowledge/` 사본은 거르지 않는 회사 공용 자산이고, 대신 팀 공유 기록 사본 머리에 `- 팀: B팀` 줄, 연결 줄과 "## 연결" 줄 괄호에 `(opportunities/2.md, B팀)` 처럼 팀을 적어 출처를 밝힌다 (`knowledge.KnowledgeMirror._where`, `visibility.team_name`, 사본 형식 21). 그래서 AI 답과 초안에는 다른 팀 기록 내용이 들어갈 수 있다.
- **지난 제안의 참고** (`app/past_proposals.py`, 2027-01-01): 제안 건은 사본을 만들지 않고, 제안 방향·대화·구성안 작업이 도는 때 그 제안을 보는 사람이 모두 볼 수 있는 제안(`past_results.scope`)에서만 고른다. 다른 고객의 제안은 장 종류와 순서·솔루션 번호·사업방식·수주나 실패만, 같은 고객의 제안은 고른 방향의 제목과 한 줄 소개까지, 구성안에는 장 종류와 순서만 넘긴다. 참고한 것은 번호로 `proposals.past_refs` 에 남는다(관계가 아니라 기록). 설정 `proposal_past` 로 끈다.
- **사본이 있는 유형**: `mirror_path` 가 있는 유형(2장 표)만 사본이 있다. 제안 건·업무 보고·본부 영업기회·입찰 공고·담당자(회사 사본의 "## 담당자" 구역)·고객 니즈(고객 사본 안)는 자기 사본이 없다. 올리기 묶음은 열 수 있는 사람이 정해져 있어 적지 않는다.
- **"## 연결" 갱신**: 솔루션·고객·파트너·프로젝트·영업기회·사업 모델·사업 방향·과제 카드는 맨 아래 "## 연결" 에 저장된 관계와 건너서 연결된 것을 그룹마다 8개까지 경로와 함께 적는다. 관계가 바뀌면 `resync_related` 가 한 걸음 닿는 사본을 다시 쓰고, 따라가서 얻는 구역은 그 카드가 다시 쓰일 때와 `rebuild-knowledge` 때 맞춰진다. 사본 형식이 바뀌면 `knowledge.KNOWLEDGE_FORMAT` 을 올린다.

## 9. 확장 여지와 열린 것

지금도 열려 있는 것만 적는다. 고치면 지운다.

- **JSON 안의 번호**: 방향의 솔루션(R16)은 따라가지 않고, R15·R18 은 해석기가 읽을 뿐 정리하지 않는다. 솔루션을 지워도 낡은 번호가 남는다.
- **근거 경로 글자**(R17)는 따라가지 않는다. 솔루션 자료 ↔ 올린 파일의 연결 키는 없다 (파일을 복사한다).
- **태그·적용 가능 유형**은 쉼표·자유 글이라 글자 검색만 된다. 독립 대상으로 묶어 보기는 하지 않았다.
- **이름 중복**: 직접 등록 화면은 이름 중복을 확인하지 않는다 (같은 회사는 다른 이름·중복 정리·합치기로 사람이 정리한다). 리서치 주제에도 중복 규칙이 없다.
- **입찰 공고·발주계획은 잇지 못한다**: 관계·지식 사본이 없어 다른 기록과 이어지지 않고, AI 는 그 공고의 대화 밖에서 읽지 못한다.
- **지난 제안은 사본이 없다**: 다음 제안을 만드는 AI 는 작업 때 DB 에서 고른 것만 지시문으로 받는다(8장). 다른 AI 작업(영업기회 정리, AI 대화)은 지난 제안을 읽지 못한다.
- **AI 초안으로 채운 칸의 출처**: 솔루션 소개 초안·신규 사업 안·메모 정리를 그대로 저장하면 사람이 쓴 글과 구분되지 않는다 (AI 생성 표시는 등록 경로 기준이다).
- **조직 대상 없음**: 같은 회사는 파트너 ↔ 고객 한 쌍(R25)뿐이다.
- **프로젝트 상태의 옛 자유 글**은 화면에 "(이전 입력)" 으로만 보이고 한꺼번에 옮기지 않는다 (사람이 정해야 한다).
- **날짜 없는 옛 기록**: 수주·후속 조치 완료 날짜는 기록을 시작한 뒤의 것만 있다 (보고 집계의 `legacy_undated`).
- **계약 기록은 만든다**: 유형 `contract`·관계 R59~R63 (2026-12-21). 수주한 뒤 계약서를 올리면 기본 항목만 정해 자동으로 채우고 특이사항은 요약해 남긴다(발주처마다 양식이 달라 칸을 늘리지 않는다). 계약서 원본 파일은 보관하지 않고(글만 읽고 지운다), 계약 내용의 지식 사본도 보안팀 검토 전이라 없다. 첨부는 주소나 보관 위치 글로만 적는다.
- **만들지 않는 것**: 견적·정산·매출 같은 거래 대상, 영업기회 예상 금액 외의 투자·수익 숫자 칸, 기존 솔루션 전체에 AI 로 분야 매기기, 고객별 여러 고객 제안 진행 상태.

## 결정 기록

결정이 내려진 날 순서다. 나중에 뒤집힌 결정은 "→ 이후 … 로 바뀜" 으로 적는다. 지금의 정의는 위 본문이 기준이고, 결정 원문은 git 기록과 `docs/superpowers/specs/` 에 있다.

**작업 전 상태 (2026-11-20 기록, 옛 2장)**: 온톨로지 작업 전에는 같은 개념이 다른 이름으로 쓰였고(기존 사업/사업, 제안/제안 건/제안서, 올리기/묶음/올린 파일, 수요 단서, 정리본/정리, 확인 필요/근거 문제/정할 값 …), 수요 단서·후속 조치·방향의 솔루션·추가 후보·리서치 제안의 솔루션·올린 파일의 대상·기록의 유래가 JSON·글 속에만 있었고, 발굴 단계·활동 종류·장 종류·유형 표 같은 목록이 3~6곳에 다시 정의되어 있었으며, 파트너 → 제안 건, 고객 → 이야기된 솔루션, 기록 → 유래 같은 조회를 화면에서 건너갈 수 없었다. 단위 1~5 에서 이름을 `ontology.label/prop/term` 한 곳으로, 목록을 `ontology.py` 로 모으고, 후속 조치·고객 니즈를 표로, 유래를 열로, 건너가는 조회를 `related()` 로 풀었다. 남은 것은 9장에 있다.

| 날짜 | 결정 |
|---|---|
| 2026-11-20 | Q1 후속 조치를 표로 나눈다. Q2 수요 단서를 표로 나누고 고객에 잇는다 ("고객 니즈"). Q4 대상은 "제안 건", PPT 는 "제안서". Q5 겹치는 코드 값(`intake`·`partner`·`tapping`)은 저장값을 두고 정의에서만 가린다. Q6 발굴 단계 순서 규칙 없음. Q8 기록의 유래를 남긴다. Q9 후속 조치 담당은 글을 두고 사용자 이름과 같을 때만 잇는다. Q10 확인 항목이 남아도 제안서는 경고만. Q11 파트너 = 고객은 "같은 회사" 관계(R25)로 잇는다 |
| 2026-11-20 | Q3 "기존 사업"은 **프로젝트**로, 고객에 묶이지 않는 **BM**(사업 모델)을 새로 둔다. 흐름 활동 기록 → 고객 니즈 → 영업기회 → 프로젝트 (단위 4). 관계는 R25 를 단위 3 이 먼저 써서 R26~R33 으로 밀었다. QA BM 은 솔루션 여럿으로 구성(N:M), 프로젝트·영업기회는 BM 하나를 따른다. QB 영업기회 단계 발굴 → 제안 중 → 협상 → 수주 / 실패 / 보류. QC 니즈는 영업기회 하나에, 영업기회는 프로젝트 하나로(1:1), 활동 기록도 영업기회에 잇는다. QD 기존 사업 데이터는 그대로 프로젝트. QE 제안 건에 영업기회(선택)를 더하고 후보 순서는 영업기회 → BM → 나머지 |
| 2026-11-20 | Q7 제안 후보는 보류를 뺀 모든 솔루션 + 직접 추가한 솔루션 (질문 당시는 박스 등록만) |
| 2026-11-22 | 베타 P: 프로젝트 상태를 목록(준비·진행·완료·중단·유지보수)으로, 옛 글은 바꾸지 않고 "(이전 입력)". 남이 만든 고객·활동 기록도 누구나 고친다. "내 할 일"은 이름이 정확히 같을 때만 |
| 2026-11-22 | PPT 슬라이드 배치 개편은 회사 표준 템플릿이 생길 때까지 미룬다 → 이후 2026-11-24 템플릿 없이 paperlogy-ppt 디자인 시스템으로 바뀜 |
| 2026-11-22 | 베타 Q: 작성자 메모 안전망의 내부 낱말 규칙을 뺀다 (고객 글이 잘못 옮겨졌다). 고객용 PPT 는 사람이 끝까지 읽는다. 사본의 프로젝트 상태에는 "(이전 입력)" 표지를 붙이지 않는다 |
| 2026-11-22 | 베타 R: 유래가 올리기·리서치인 기록에 "AI 생성" 표시 (새 칸 없음) |
| 2026-11-23 | 베타 V: 리서치 주제는 분야 체크 상자마다 하나씩, AI 주제·키워드 추천은 관리자만·저장하지 않는다 |
| 2026-11-23 | 베타 W: 제안 건 대상 종류 특정 고객 / **여러 고객**(그룹 이름, 붙인 고객 R34, 신규 사업 BM R35). 하나의 공통 제안서, 고객별 진행 없음, 종류는 바꾸지 않는다. `proposals.customer_id` NOT NULL 을 풀려고 표 다시 만들기를 사용자가 승인했다 |
| 2026-11-23 | 베타 Y: 사업방식은 정확히 구축형·임대형·투자형. 솔루션 = 가능한 사업방식(방식별 메모), BM = 대표 사업방식, 영업기회·제안 건 = 검토 사업방식. 프로젝트에는 두지 않는다. 금액·수익률 칸은 두지 않고 AI 도 숫자를 지어내지 않는다. 한 줄 뜻은 사용자가 확정했다. 관계가 아니라 코드 값 속성이다 |
| 2026-11-24 | 베타 AA: 명함은 사진 붙여넣기와 명함 앱 파일(.vcf·.csv·.xlsx) 가져오기. 파일은 AI 없이 파서가 읽고 유래 `import` 는 "AI 생성"이 아니다. 담당자(인물) 유형은 더하지 않는다 → 이후 2026-11-26 영업 D 에서 담당자 유형 `contact` 를 둠 |
| 2026-11-24 | 베타 AD: **솔루션 분야**는 하나만 고르는 선택 칸, 값 목록은 관리자가 고치는 데이터(`solution_fields`, R36). 처음 값은 한 번만 채우고 기존 솔루션은 분야 미지정으로 시작. AI 는 제안만. 솔루션 목록 묶어 보기 |
| 2026-11-24 | 베타 AE: 같은 회사 중복은 파트너·고객 모두 "다른 이름"(`aliases`)과 관리자 합치기로. AI 에는 회사 이름만 보낸다. 남을 기록은 관리자가 고른다 |
| 2026-11-24 | 베타 AF: 제안서 PPT 는 **paperlogy-ppt** 디자인 시스템의 강의·마케팅 모드를 `app/deck.py` 가 그린다. humanize-korean·pptx-quality-gates 는 환경에 없어 쓰지 못했다. 품질 검사(`deck_quality`)는 막지 않고 알린다. 대상·관계는 그대로 |
| 2026-11-24 | 베타 AG: **시각 자료가 먼저인 제안서**. 장 종류에 핵심 수치·그래프·도식을 더해 아홉 가지(그래프 종류·도식 종류 코드 목록), 본문 절반 이상을 시각 자료로. 장 제목 마침표를 쓰지 않는다. 로고가 든 배경 그림은 쓰지 않는다 (기본 그림 없음). 값은 읽은 자료에 있는 것만 |
| 2026-11-25 | 팀 업무 보고: 유형 업무 보고·보고 계획 항목(`report_item`), R37~R40, 사본에 넣지 않는다(`UNMIRRORED`). 수주·후속 조치 완료는 지금부터 날짜를 적는다 (`opportunity_stage_changes`, `follow_ups.done_at`) |
| 2026-11-26 | 영업 A: 팀(`team`)은 사람에게 있고 영업기회의 팀은 담당의 팀. 영업기회 진행 칸(금액·예상 수주일·담당·다음 할 일·사유)과 필드 이력. 수주·실패 사유 필수. 당시 "모두 보고 모두 고친다" → 이후 2026-12-11 팀 보기 범위로 바뀜 |
| 2026-11-26 | 영업 B: 활동 기록 저장 뒤 영업기회 AI 자동 분석(제안·브리핑, [반영]해야 바뀜), 단계별 확인 항목 12개 고정. 영업 C: 파이프라인 보드·분석 화면, 숫자는 `app/pipeline_stats.py`, AI 해석은 코드가 센 숫자만 |
| 2026-11-26 | 영업 D: 유형 **담당자**(`contact`, R50~R52), 역할 하나, 옛 연락처 글은 "연락처 메모". AI 분석에는 이름·직함·역할만 보낸다 |
| 2026-11-26 | AI 코워크 ①: 유형 **사업 방향**·**과제**·공간 자료, R41~R49. 이후 정렬 점검(③)과 AI 대화가 이 공간에 붙었다 |
| 2026-11-27 | 담당자 부담 줄이기: 활동 기록 저장이 참석한 담당자를 잇는다(R53), 명함·올리기는 담당자를 직접 고치지 않고 제안으로. 역할 AI 추정·필수 입력은 없다 |
| 2026-11-27 | 고객 니즈 관리: 니즈는 활동 기록 없이도 있다(R9 선택), 상태·분야(R54)·메모, 메뉴 소스 › 고객 니즈. 메뉴 재편(발굴 → 소스, 사업기획 묶음) |
| 2026-12-02 | 칸 이력·연결 이력·글 이력·삭제 기록 (6.3) |
| 2026-12-02 | 사업기획 업무 절차: 사업 방향 → 과제 → 신규 사업, R55. BM 구분 `existing` 의 이름 "운영 사업" → 이후 "사업 모델"로 바뀜 (유형 이름도 "사업 모델") |
| 2026-12-02 | **본부 영업기회**(`dept_opportunity`, R56~R58): TF 영업기회와 분리해 업셀링 후보를 찾는 재료로만 쓴다. 사본을 만들지 않는다. 원본은 SAP, 솔박스는 연결·메모·검토 상태만. AI 는 초안. 고객 자동 연결 없음. 메뉴는 소스 › 파이프라인 → 이후 2026-12-03 영업 › 영업기회 안의 "본부 영업기회" 보기로 바뀜 → 2026-12-21 왼쪽 메뉴 항목으로 되돌리고 소스 › 본부 영업기회로 옮김(사용자 결정) |
| 2026-12-08 | 메모함: 띵즈 업무 할 일을 받아 본인만 보고 골라서 활동 기록으로 남긴다 (유형 아님) |
| 2026-12-10 | AI 대화 넓히기: 유형 **입찰 공고**(`bid_notice`, 관계·사본 없음). AI 대화 대상 열 가지(`COWORK_TARGETS`), 리서치 항목은 유형이 아니라 `target_item`. 메뉴 "AI 대화"(옛 "AI 동료"). 입찰 공고는 소스 묶음, 발주계획 보기 |
| 2026-12-11 | 1.0.0: 규칙·문서를 현행본으로 정리했다 (이 문서 포함) |
| 2026-12-15 | '27 목표: 영업기회 속성 수주 품의 결재일·수주 확정 금액·품의 근거·공동 수주·함께 수주한 곳, 제안 건 속성 사업성 검토 완료일. 수주 확정 = 품의 결재, 배분 없음 (사용자 결정). 유형·관계는 바뀌지 않는다 |
| 2026-12-11 | **팀 보기 범위**: 팀 공유 / 공용 / 개인으로 나누고 고객 니즈는 공용, 다른 팀 보기는 관리자가 사람마다 켠다. 업무 보고는 팀 단위. 관계·유형은 바뀌지 않는다. AI 가 읽는 지식 사본은 팀 간 공유하고 팀을 적어 출처를 밝힌다 (사용자 결정, 사본 형식 21) |
| 2026-12-11 | 정확성 장치·업무 보고 AI 문구 표시 (6.2) |
| 2026-12-16 | **계약 기록**: "계약·견적·매출은 만들지 않는다"를 바꿔 계약 기록은 만들고 견적·정산·매출은 만들지 않는다 (사용자 결정 2026-12-15 "계약도 관리해", 2026-12-16 "9장 바꿔"). 유형·관계·칸은 설계가 끝나면 2~6장에 더한다 → 이후 2026-12-21 유형·관계를 더함 |
| 2026-12-21 | **계약 기록** 유형(`contract`)·관계 R59~R63: BD팀 설계 초안의 추천을 따른다. 검토 의견은 계약서 판마다(최신 판 먼저), 3자 계약은 주 상대방 하나 + 추가 당사자 줄, 수주한 영업기회는 "고객 계약 기록을 만들까요?"를 묻고 채운 초안을 연다(저절로 만들지 않음). 팀 공유. 지식 사본·계약서 파일 올리기는 만들지 않는다 (보안팀 검토 전). 견적·정산은 그대로 만들지 않는다 |
| 2026-12-21 | **계약서 올리기**: 계약 기록은 수주한 영업기회에서 계약서를 올려 만드는 것을 기본으로 한다. 기본 항목(계약 이름·발주처·계약일·기간·금액·부가세·대금 지급 조건)만 정해 AI 가 채우고, 그 밖은 특이사항 요약 한 칸에 남긴다. 사람이 확인해 저장한다. 원본 파일은 보관하지 않는다 (사용자 2026-12-21 "발주처 마다 계약서가 서로 상이하니까, 기본적인 항목만 유지해서 자동 입력토록 하고, 특이사항은 요약하여 남겨줘", 원본 보관은 12/17 "나중에 생각하자") |
| 2026-12-31 | **솔루션 한눈판**: 솔루션이 많아져 목록의 기본을 분야 카드로 바꾼다. 줄마다 파트너사 이름을 함께 보이고, 카드 안은 솔루션 이름이 아니라 파트너사명 가나다순으로 세운다. 표는 "표 보기"로 남긴다. 새 열·새 관계는 없다 (사용자 결정 2026-12-31) |
| 2026-12-31 | **리서치 화면**: 자료 하나가 여러 조사에서 나올 수 있어 묶은 항목을 `candidate_items` 로 적는다(대상 유형이 아니라 자료의 딸린 줄). 자동으로 묶지 않고 묻는다. 안 쓸 자료는 지우지 않고 보관한다. 조사를 지워도 자료의 내용은 남긴다 (사용자 결정 2026-12-31) |
| 2027-01-01 | 여러 고객 제안에 붙인 고객도 제안한 고객으로 본다(D2·D7, 따라서 D14 "아직 제안하지 않은 솔루션"에서 빠진다). 영업기회의 니즈가 나온 활동 기록(D9)도 접촉이다. 고객 사본에 고객 니즈를 빠짐없이 적는다(사본 형식 22) |
| 2026-12-31 | 받은 메모는 회의 전사록: 기록하면 AI가 회의록으로 보관하고, 원문은 기록한 사람만 본다 (유형 아님, `activity_transcripts`) |
| 2027-01-01 | 영업기회 속성 **나온 곳**: 입찰 공고·본부 영업기회에서 영업기회를 만들면 유형 코드와 번호를 적는다. 관계(R)로 올리지 않는다: 두 유형은 관계·사본이 없거나 남의 건이라 연결 건수와 AI 지식 사본에 섞지 않는다. 만드는 것은 사람이고 자동으로 만들지 않는다 |
| 2027-01-01 | **수주한 솔루션**(R64, 영업기회 → 솔루션): 검토한 솔루션(R28)과 제안한 솔루션(R14)만으로는 실제로 팔린 조합을 알 수 없어 따로 남긴다 (사용자 결정). 사람이 확인했는지를 함께 적고, 확인하지 않은 것은 그렇게 말한다. 옛 기록은 짐작해 채우지 않는다. 확인 여부와 지금 수주인지를 함께 봐야 해서 따라가지 않는 관계로 둔다. 제 이력 표가 있어 연결 이력에는 남기지 않는다 |
| 2027-01-01 | 제안 건·프로젝트·사업 모델·계약에도 속성 **나온 곳**: 다른 기록의 "만들기"에서 시작했으면 유형 코드와 번호, 직접 만들었으면 `manual`, 계약서를 올려 만들었으면 `upload` 를 적는다. 사람에게 묻지 않고, 전에 만든 기록은 비워 두고 "모름"으로 보인다. 관계(R)로 올리지 않고 지식 사본과 AI 지시문에도 넣지 않는다: 출발한 기록은 보는 사람마다 볼 수 있는지가 다르다 |
