# ARCHITECTURE — 솔박스

> **회사 표준 (2026-12-17):** 새 앱은 TypeScript(화면 React+Vite, 서버 Hono, 회사 PC 는 Node+SQLite, 인터넷은 Cloudflare Workers+D1)로 만들어요. 예외로 Python 은 솔박스·TestBED 에 붙는 기능과 SAP·엑셀·PDF 처리 도구에만 써요. 아티팩트 소품은 HTML 한 파일도 돼요. 기존 앱은 그대로 둬요. **이 앱(솔박스)은 Python(FastAPI)이에요.**

기준 날짜: 2026-12-13 · 기준 판: 1.0.0 (`pyproject.toml`), 커밋 `e6a9749`

솔박스는 회사 PC 한 대(Windows)에서 도는 파이썬 웹 서버(FastAPI)예요. 직원은 사내망에서 브라우저로 접속하고, 데이터는 그 PC 의 SQLite 파일과 `data_dir` 폴더에 있어요. AI 는 같은 PC 에 설치한 Claude CLI 를 불러서 써요. 회사 PC 는 저장소 `main` 을 pull 만 해서 새 판을 받아요.

- 무엇을 하는 앱인지는 [`PRODUCT-REQUIREMENTS.md`](PRODUCT-REQUIREMENTS.md), 화면 값은 [`DESIGN-SYSTEM.md`](DESIGN-SYSTEM.md), 작업 규칙은 [`AI-AGENTS.md`](AI-AGENTS.md)에 있어요.
- 업무 대상과 관계(R1~R64)의 정의·결정 기록은 [`docs/ontology.md`](docs/ontology.md), 설치·업데이트·백업 순서는 [`docs/운영가이드.md`](docs/운영가이드.md), 업데이트 규칙은 [`docs/rules/시스템-업데이트.md`](docs/rules/시스템-업데이트.md)에 있어요.

## 1. 한눈에 보기

```mermaid
flowchart LR
  subgraph cloud["클라우드 세션 · GitHub"]
    branch["claude/* 브랜치"]
    pr["PR + GitHub Actions<br/>solbox-tests.yml"]
    main["main<br/>(운영 배포)"]
  end
  subgraph pc["회사 PC (Windows, 사내망)"]
    srv["솔박스 서버<br/>FastAPI · uvicorn<br/>run_server.ps1"]
    db[("data_dir/app.db<br/>SQLite")]
    files["data_dir<br/>uploads · decks · reports"]
    kn["data_dir/knowledge/<br/>Markdown 사본"]
    cli["Claude CLI<br/>claude -p"]
    sap["SAP 받기 작업<br/>sap_sync.ps1"]
    inbox["받는 폴더<br/>dept_inbox"]
  end
  users["직원 브라우저<br/>회사 PC · 휴대폰"]
  g2b["조달청 나라장터<br/>OpenAPI"]
  anth["Claude (Anthropic)"]
  thingz["띵즈 앱<br/>(회사 PC 브라우저)"]
  cc["Claude Code<br/>(회사 PC)"]

  branch --> pr -- "사용자 확인 뒤 병합" --> main
  main -- "시스템 업데이트: git pull" --> srv
  users -- "HTTPS" --> srv
  srv <--> db
  srv --> files
  srv -- "저장 뒤 사본 갱신" --> kn
  srv -- "AI 작업 (프롬프트는 표준 입력)" --> cli
  cli -- "Read/Glob/Grep" --> kn
  cli <--> anth
  srv -- "입찰 공고·발주계획 (하루 한 번)" --> g2b
  sap --> inbox -- "1분마다 확인" --> srv
  thingz -- "/api/thingz (열쇠)" --> srv
  cc -- "python -m app.cli<br/>(명함 확인 읽기·질문 리서치 의뢰)" --> db
```

## 2. 기술

| 부분 | 쓰는 것 |
| --- | --- |
| 서버 | Python 3.11 이상, FastAPI, uvicorn (`python -m app`, 운영은 `scripts/run_server.ps1` 이 띄우고 끝나면 다시 띄움) |
| 데이터 | SQLAlchemy 2 + SQLite (`data_dir/app.db`), 칸 추가는 `migrate.py` 가 시작 때 |
| 화면 | Jinja2 템플릿 + HTMX, CSS 한 파일(`app.css`), JS(`app.js`)는 편의만. 스크립트 없이도 모든 기능이 동작 |
| 글꼴 | Pretendard Variable (앱에 담음, `app/static/fonts/`, SIL OFL 1.1). 바깥 CDN 없음 |
| AI | Claude CLI (`claude -p`), 앱 안 대기열과 작업자(`ai/queue.py`, 동시 처리 `ai_concurrency`) |
| 문서 파일 | pypdf, python-pptx, python-docx, openpyxl, Pillow (읽기·제안서 PPT 만들기), PDF 바꾸기는 PowerPoint 또는 LibreOffice (`pdf_converter`) |
| 받아쓰기 (선택) | faster-whisper + PyAV (`pip install -e ".[stt]"`, 서버 안 CPU) |
| 로그인 | 서명 쿠키(itsdangerous), 비밀번호 해시 argon2(pwdlib) |
| 앱으로 설치 | PWA (`/manifest.webmanifest`, `/sw.js`, `static/offline.html`) |
| 시험 | pytest + pytest-xdist (가짜 CLI `tests/fake_claude.py`), GitHub Actions 파이썬 3.11 |
| 배포 | `main` 병합 → 회사 PC 관리 › 시스템 "시스템 업데이트" (백업 → `git pull --ff-only` → pyproject 가 바뀌면 `pip install -e` → 다시 시작) |

## 3. 파일과 구성요소

모듈마다 첫 줄 설명에 역할이 있어요. 아래는 `solbox/` 기준 경로예요.

| 경로 | 하는 일 |
| --- | --- |
| `app/main.py`, `models.py`, `db.py`, `config.py`, `migrate.py`, `cli.py` | 바탕: 앱·오류 화면, 모델, DB 연결, 설정, 옛 DB 칸 추가·한 번 채우기, 명령줄 |
| `app/routers/` | 화면 (대상마다 하나, 공용 `_common.py`) |
| `app/templates/` | 화면 틀 (매크로 `_macros.html`, 연결 카드 `_related.html`, 셸 `base.html`) |
| `app/static/` | `app.css` 하나·`app.js`·`htmx.min.js`, 글꼴 Pretendard Variable 은 `static/fonts/` 에 OFL 글과 함께. 바깥 주소·CDN 을 부르지 않아요 |
| `app/ui.py`, `notices.py`, `said.py`, `search.py`, `web_perf.py` | 화면 도우미, 결과 알림 표, 영업기회 알림을 그 기록의 값으로 쓰기와 되돌리기, 전체 검색, 캐시·압축 |
| `app/ontology.py` (`labels.py` 는 다시 내보내기) | 대상 유형·코드 값·관계 R1~R64 의 단일 정의 |
| `app/relations.py`, `knowledge.py`, `sources.py` | 연결 따라가기, 지식 사본, 출처 경로 → 이름·주소 |
| `app/file_texts.py` | 솔루션·사업 방향·과제 자료에서 뽑은 글의 보관본(대상마다 하나인 `자료글.md`) 읽기·쓰기·빼기 |
| `app/leftovers.py` | 통째로 지운 솔루션·사업 방향·과제의 올린 원본 지우기: 지울 때(`after_delete`, 파일마다 따로)와 시작할 때(`clean_at_start`, 삭제 기록과 꼭 맞는 것만). 남은 것은 `AppSetting` `leftover_originals` → 운영 경고 줄 |
| `app/guards.py`, `idmarks.py` | 고침 표시·폼 표·고친 사람, 지운 번호 다시 쓰지 않기 |
| `app/visibility.py`, `teams.py`, `security.py` | 팀 보기 범위(GET 읽기 거르기, POST 의 번호 칸 `sees`·일괄 처리 `visible_rows`, 이력 줄 `history_hidden`), 팀, 로그인·비밀번호 |
| `app/redraw.py` | POST 가 다시 그리는 화면을 GET 과 같은 보기 범위로 그림(`@redraws`), 빠뜨린 화면 알아내기(`check`, `main.render` 가 부름) |
| `app/origin.py`, `impact.py`, `deletions.py`, `history.py`, `link_history.py` | 등록 경로, 지우기 영향·삭제 기록, 칸·연결 이력 |
| `app/checks.py`, `markdown_lite.py`, `korean.py`, `idparse.py` | 시스템이 붙이는 확인 항목 문구, AI 답변 Markdown, 조사, 주소 번호 |
| `app/records.py`, `activity_rows.py`, `follow_ups.py` | 활동 기록·자료 저장 공용, 후속 조치 |
| `app/customer_links.py` | 메모에 나온 고객 이름 잇기: 초안에서 물을 이름(`draft_asks`), 답대로 찾거나 만들기(`resolve`, 쓰기 잠금 안에서 다시 견줌), 고객 화면의 이름이 같은 니즈(`same_name_needs`·`link_same_name`) |
| `app/needs.py` | 고객 니즈 |
| `app/need_texts.py` | AI 가 읽는 고객 니즈: 고객 사본의 줄(빠짐없이), 제안 지시문의 구역(한도 안에서) |
| `app/opportunities.py`, `opportunity_ai.py`, `pipeline_stats.py`, `money.py` | 영업기회·BM 조건, 영업기회 AI, 통계, 금액 |
| `app/bm_plan.py`, `business_types.py`, `solution_fields.py` | 사업 모델·신규 사업, 사업방식, 솔루션 분야 |
| `app/matching.py` | 니즈와 솔루션 맞춰 보기: 니즈에 권할 솔루션(`for_need`), 솔루션을 제안해 볼 고객(`for_solution`), 솔루션이 없는 분야(`gaps`). 기준은 분야, 저장하지 않음 |
| `app/need_fields.py` | 분야를 안 적은 니즈: 맞을 것 같은 분야 권하기(`Fields.suggest`), 낱말이 비슷한 니즈(`for_need`, `for_solution`). AI 를 부르지 않고 겹친 낱말만 세며, 권한 분야는 사람이 눌러야 적힘 |
| `app/solution_board.py` | 솔루션 카드 보기: 카드 묶기, 파트너사명 순서, 회사 꼴 떼기, 열에 고루 나누기 |
| `app/candidates.py` | 리서치 자료: 솔루션 조회에서 자동으로 빼기(`do_orm_execute`), 함께 읽기(`WITH`·`included`), 목록, 미리 세기·한꺼번에 옮기기·되돌리기 |
| `app/materials.py`, `routers/materials.py` | 리서치 자료 쓰기: 관련 자료 고르기(AI 호출 없음), 붙이기·빼기, AI 인용 기록, 쓰인 곳, 근거 상태, 고객용 제안서에서 확인하지 않은 자료 빼기, 프롬프트 울타리 |
| `app/sent_solutions.py` | 끝난 영업기회에서 실제로 낸 솔루션(닫을 때 고른 방향의 것과 그 뒤 사람이 더하고 뺀 것). 조합(`pipeline_stats.combos`), 지난 사유(`past_results.py`), 지식 사본(`knowledge.py`)이 함께 쓰는 기준 |
| `app/won_solutions.py` | 수주한 솔루션(R64): 이번 수주에서 남긴 것만 읽기, 미리 고르기, 저장, 되돌리기, 변경 이력 글 |
| `app/past_results.py` | 같은 솔루션의 지난 수주·실패 사유(정해진 이름만)를 제안 지시문에, 고객용 파일에서는 뺌 |
| `app/past_proposals.py` | 지난 제안의 방향과 장 순서를 작업 때 DB 에서 골라 제안 지시문에, 참고한 번호 기록(`proposals.past_refs`), 결과에서 다른 기록의 이름 거르기 |
| `app/our_name.py` | 우리 회사 이름의 영문과 한글 표기 (`deck_company` 하나에서). 이름을 거를 때 우리 이름을 남기는 데 씀 |
| `app/research_materials.py` | 리서치 자료의 나온 조사(`seen`), 비슷한 자료 찾기와 묶기, 보관, 담기 되돌리기, 조사를 지우기 전에 항목 글 떠 두기(`keep_items`) |
| `app/research_view.py` | 리서치 화면이 쓰는 모양: 조사 제목(핵심 한 줄), 목차 항목, 자료를 종류·조사로 묶기 |
| `app/today_work.py`, `routers/home.py` | 홈: 할 일 목록(후속 조치·영업기회를 한 목록으로)과 만들던 제안은 `today_work`(그다음 다섯 줄은 `next_rows`), 맨 위 "지금 할 일" 하나는 `home.do_now`, 올해 수주는 `goals.progress` 그대로, 다음 할 일과 영업기회 줄의 말은 `next_step`(`todo_line`, `NextStep.when`·`parts`). 질의 수는 기록 수와 무관 |
| `app/proposals.py` | 제안 건 |
| `app/new_customer.py` | 만들기 화면 다섯 곳의 고객 칸에서 새 고객을 함께 등록: 읽기(`read`), 이름 채우기(`offer`), 만들기(`Draft.make`, `customer_links.resolve` 를 씀). 비었을 때의 말(`missing`). 화면은 `_new_customer.html` |
| `app/opportunity_sources.py` | 다른 기록에서 영업기회 만들기: 출처(제안, 사업 모델, 입찰 공고, 본부 영업기회)를 찾아 폼의 처음 값·막힌 까닭·저장할 때 잇는 법을 줌. 만들기 화면과 저장이 함께 씀 |
| `app/record_sources.py` | 제안·프로젝트·사업 모델·계약의 "나온 곳": 만들기 화면이 나를 값(`start`), 저장할 때 확인(`read`), 보는 사람이 볼 수 있을 때만 이름과 링크(`view`), 지우기·합치기 때 번호 정리(`forget`·`merge`) |
| `app/activity_attach.py` | 활동 기록과 그 니즈를 영업기회에 한 번에 붙이고 되돌리기. 고를 수 있는 영업기회를 화면과 저장이 같은 함수로 찾음 |
| `app/next_step.py` | 다음 할 일 띠와 사업 흐름 줄의 규칙 한 곳: 제안·영업기회·솔루션·계약·프로젝트·고객 니즈·고객·파트너·사업 모델(신규 사업 포함)·리서치 자료·사업 방향·활동 기록·올린 파일의 다음 할 일(`for_*`, 여러 건을 한 번에), 수주 마무리(`win_tasks`·`won_state`, 계약과 다른 금액은 `lineage.amount_notes` 로 견줌), 저장된 연결만 따라가는 흐름(`flow`). 읽기만 하고, 볼 수 없는 기록은 이름·건수·주소를 내지 않음 |
| `app/next_step_sources.py` | 입찰 공고·본부 영업기회의 지금 할 일(`for_bid`·`for_dept`)과, 사업 모델·사업 방향·리서치 자료 상세가 띠를 더 자세히 말하는 규칙(`for_bm`·`for_strategy`·`for_material`: `next_step.for_*` 의 값을 받아 바꿈). `NextStep` 과 `_next_step.html` 을 그대로 씀. 과제와 영업기회는 `visibility.visible_rows` 로 거른 것만 셈. 읽기만 함 |
| `app/outline_view.py` | 제안·구성안 화면이 서버에서 만드는 글: 띠를 두 화면에 맞추기(`strip`), 확인할 곳의 모양 셋(`Guide`: 맞춰 보는 것·비어 있는 것·끝난 것), 몇 곳을 봤는지(`seen_text`), 근거 없는 말 표시(`Marker`), 방금 한 일과 되돌리기(`done`). AI 를 부르지 않고 저장하지 않음 |
| `app/slide_text.py` | 구성안 한 장에서 확인 항목이 가리키는 문장과 그 자리 찾기(`find`), 없으면 없다고 말하기. AI 를 부르지 않음 |
| `app/slide_match.py` | 그 문장의 금액·숫자·날짜·낱말이 실제로 든 자료 찾기(`Records.where`). 보는 사람이 열 수 있는 기록의, 화면에 보이는 글만 읽음. AI 를 부르지 않음 |
| `app/slide_edit.py` | 한 장에서 문장 하나만 고치기·빼기·적기(`fix`·`cut`·`add`)와 뺄 수 있는 자리인지(`can_cut`). 새 장을 돌려줄 뿐 저장하지 않음 |
| `app/goals.py`, `routers/goals.py` | 연간 목표 진척('27 목표): 세는 법 한 곳(발굴·제안·수주·공동 수주)과 읽기 전용 화면 `/goals`, 0건인 지표의 할 일(`asks`), 맨 위 띠(`band`), 막대의 검은 줄(`mark`). 목표 값은 `ontology.GOAL_TARGETS` |
| `app/lineage.py` | 수주의 출발점: 이긴 영업기회가 온 활동·니즈·조사·솔루션·제안(`origins`), 리서치 자료가 이어진 수주(`material_wins`), 계약과 다른 수주 금액(`amount_notes`). 저장된 연결만 따라가고 저장하지 않음 |
| `app/contacts.py`, `contact_history.py`, `contact_suggestions.py` | 담당자 |
| `app/aliases.py`, `same_company.py`, `merge.py`, `duplicates.py` | 다른 이름, 같은 회사, 합치기, 중복 정리 (고객·파트너 이름 비교 키는 `ai/tasks.py` 의 `name_key`·`rel_key`: 회사 표지 무시) |
| `app/workspaces.py`, `alignment.py` | 사업 방향·과제 공간, 정렬 점검 |
| `app/cowork.py`, `cowork_items.py`, `ai_inbox.py` | AI 대화, AI 제안함 (종류별 묶음·고른 제안 한 번에 반영은 `routers/ai_inbox.py`) |
| `app/team_chat.py`, `routers/team_chat.py`, `templates/team_chat/` | 팀 대화(기록 옆 대화): 기록 하나와 팀 하나에 하나, 쓰기 잠금 안에서 저장, 내 글 지우기, 읽은 곳, @부르기(사용자 번호로 저장), 후속 조치로 만들기·활동 기록으로 남기기, 합치기·지우기 처리. 볼 수 있는 조건은 `visibility.chat_visible`(관리자도 자기 팀 것만) |
| `app/thingz.py` | 메모함 (띵즈 할 일 받기) |
| `app/minutes.py`, `ai/minutes_tasks.py` | 받은 메모 → 회의록: 기록 누르기(`press`), 작업이 끝나면 저장(`save_minutes`, 메모마다 작업 하나 `memo_minutes`), 확인함(`confirm`), 기록 안 함, 원문을 읽는 단 한 곳(`transcript_for`), AI 재료에서 뺄 기록(`for_ai`) |
| `app/contracts.py`, `routers/contracts.py` | 계약 기록: 상대방(고객·파트너 하나)·폼 검사·상태 이력·계약서 버전과 판마다 검토 의견·요청 자료·첨부(주소 글)·회신 대기 일수·알림 날짜(해지 통지 기한·만료 30일 전)·수주 영업기회에서 채운 초안 (2026-12-21) |
| `app/contract_upload.py`, `ai/contract_tasks.py`, `prompts/contract_extract.md` | 계약서 올리기: 글을 뽑을 수 있는 파일(PDF·Word·한글 .hwpx·글)은 글을 읽고 원본은 바로 지움(글 길, 도구 없음), 스캔 PDF·사진은 작업마다 만든 폴더에 두고 Claude CLI 가 그 폴더 안 Read 로 직접 봄(파일 길, `file_scope`), 작업 폴더 `contract_work/` 는 AI 작업이 끝나면 지움, AI 작업 `contract_extract` 가 기본 항목·특이사항을 뽑고, 확인 화면(`/contracts/draft/{작업}`)에서 사람이 고쳐 저장 (2026-12-21) |
| `app/memo_batch.py` | 받은 메모의 처음 값(고객·종류·날짜)을 규칙으로 짐작 (AI가 꺼져도 됨) |
| `app/reports.py`, `report_periods.py`, `report_files.py` | 업무 보고 |
| `app/intake.py`, `extract.py`, `transcribe.py`, `cardfile.py`, `cardplan.py` | 올리기 (묶음, 글 뽑기, 받아쓰기, 명함 파일) |
| `app/deck.py`, `deck_layouts.py`, `deck_evidence.py`, `deck_promote.py`(AI가 옛 모양으로 쓴 장을 새 모양으로 올리기), `deck_art.py`, `deck_icons.py`, `deck_gates.py`, `pptx_template.py`, `pdf_export.py`, `outline_export.py`, `customer_text.py`(고객용 글 거르기), `deck_sources.py`(고객용 "자료:" 줄에 쓸 이름) | 제안서 PPT: 뼈대, 장 모양 7종과 근거를 함께 보이는 모양 4종(`deck_evidence.py`), 표지 그림, 아이콘, 품질 검사, 틀, PDF, 구성안 내보내기 |
| `app/ai/review_merge.py` | 구성안 AI 검토가 고친 장만 적은 답을 초안과 맞추기 |
| `app/job_progress.py` | 제안 AI 작업의 진행 표시: 단계 기록, 흘러오는 글에서 장 세기, 지난 시간으로 어림 비율 |
| `app/job_tray.py` | 위쪽 줄 "AI 작업"의 줄: 작업이 다루는 기록의 이름(보기 범위를 단 세션으로만), 실패한 작업을 다시 하는 주소(관리 › AI 작업과 함께 씀) |
| `app/internal_net.py` | 사내망 주소 찾기(사설·IPv6·숫자 IP 변형·점 없는 호스트·사내 이름·설정 도메인): 질문 리서치 의뢰 거절, 리서치 출처·답 걸러내기 (보안팀 2026-12-21) |
| `app/research.py` | 주간 웹 리서치, 질문 리서치 의뢰(`start_question`: 웹 `/research/ask` `via="web"`, 명령줄 `research-ask` `via="cli"`), 이어서 묻기(`start_follow_up`: 원래 보고서 번호 `follow_up_of`·앞선 질문과 답 `context` 를 의뢰에 담은 새 질문 리서치) |
| `app/g2b.py`, `bids.py`, `bid_plans.py`, `regions.py` | 조달청 API, 입찰 공고(업체 정보 `bid_corps` 30일 보관, 파트너 후보의 발주 지역 우선 정렬 `bids.bid_region`·`rank_by_region`, 공고서 첨부 링크 `bids.doc_files` — 서버는 받지 않고 브라우저가 나라장터 주소를 바로 엶), 발주계획(`/bid-plans`), 시·도 이름 읽기와 이웃 시·도(`regions.py`, DB 를 모름) |
| `app/dept_opps.py`, `dept_opp_stats.py`, `dept_inbox.py` | 본부 영업기회 엑셀·대시보드, 받는 폴더(`dept_inbox_dir`) 자동 가져오기 |
| `app/scheduler.py`, `backup.py`, `update.py`, `system.py`, `certs.py` | 앱 안 스케줄러, 백업, 시스템 업데이트, 시스템 점검·명령 실행, HTTPS 인증서 |
| `app/startup_checks.py` | 서버를 띄우기 전 로그·DB 파일을 이 계정이 쓸 수 있는지 보고, 못 쓰면 이유를 남기고 끝내기 |
| `app/card_inbox.py`, `app/card_pending.py` | 명함 수신함(기본 꺼짐): 스케줄러가 바깥 수신함에서 명함을 가져와(나가는 https 만, 토큰은 Windows 자격 증명 관리자 `SolBox/card-inbox`) 등록 대기 `pending_cards` 에 넣고 커밋한 뒤에만 수신함에서 지움. 명령줄 `card-pending`(읽기, 가림)·`card-done`(웹에서 등록한 뒤 처리 표시) |
| `app/card_lookup.py` | 명령줄(`app/cli.py`)의 명함 확인 읽기(`contact-find`·`contact-history`: 찾기·활동 기록·등록 구분 제안·전화/이메일 가리기). 규칙은 [`AI-AGENTS.md`](AI-AGENTS.md) 7번 "명령줄" (로컬 MCP 는 2026-12-16 없앰) |
| `app/ai/` | `queue.py` 대기열, `failures.py` 해결되지 않은 실패 찾기(관리 › 시스템 "최근 AI 오류"), `runner.py` CLI 실행기, `tasks.py` 등록·`run_json`, `gate.py` AI 문, 처리기 `*_tasks.py`, `prompts/`, 제안서 작성 지침 `skills/*.md`·`skills.py` |
| `tests/` | pytest (가짜 CLI `tests/fake_claude.py`), Windows PowerShell 스크립트 시험 `tests/windows/scripts_smoke.ps1` |
| `app/sap_account.py`, `app/wincred.py` | SAP 계정 저장: 이 PC 의 Windows 자격 증명 관리자(`SolBox/sap`)에 저장·바꾸기·지우기, 솔박스가 도는 PC 에서 온 요청만(`on_this_pc`), 옛 `sap-config.ini` 의 비밀번호 비우기, 받기 작업이 다른 PC·Windows 계정으로 돌았으면 알리기(`dept_inbox.read_sync_account`). `wincred.py` 는 명함 수신함 토큰도 읽음 |
| `scripts/` | Windows 스크립트(PowerShell·VBS: `run_server.ps1`(관리자 권한이면 시작 거부, 로그온 없는 부팅 작업은 예외), `server_control.ps1`(끄기·켜기·다시 시작·상태, 켜기 최대 180초 대기), `install_autostart.ps1`, `open_firewall.ps1`, `install_sap_sync.ps1`, SAP 받기 `sap_sync.ps1`·`sap_download.vbs`, SAP 계정 `sap_credential.ps1`(함수)·`sap_account.ps1`(다른 PC 에서 저장))와 개발용 그림 Node 스크립트(`render_*.js`) |
| `docs/` | 문서 ([`AI-AGENTS.md`](AI-AGENTS.md) 2번 표) |
| 저장소 `.github/workflows/` | `solbox-tests.yml`(`solbox/**` 가 바뀐 push·PR 에서 전체 시험, `scripts-windows` 작업은 Windows PowerShell 5.1 로 스크립트 시험), `cleanup-merged-branches.yml`(main 에 push 될 때 다 들어간 `claude/*` 브랜치 지우기) |

## 4. 구성요소 연결

1. **요청:** 브라우저 → uvicorn → `routers/` 가 로그인(`security.current_user`)과 팀 보기 범위(`visibility`)를 거쳐 `templates/` 로 그려요. 화면 틀은 `_macros.html` 의 매크로 하나로 모여요(`AI-AGENTS.md` 7번 "화면 틀").
2. **쓰기:** POST 는 고침 표시(`guards.check_rev`)·폼 표(`form_once`)를 거쳐 한 트랜잭션으로 저장하고, 커밋 뒤 `knowledge/` 사본을 갱신하고, `notices.redirect` 로 다음 화면에 결과 알림을 보내요.
3. **연결 따라가기:** 상세 화면의 "연결된 것"과 사본의 "## 연결"은 `ontology` 의 관계 정의를 `relations.py` 가 따라가 만들어요.
4. **AI 작업:** 화면이 작업을 `ai_jobs` 에 넣으면 작업자가 `ai/runner.py` 로 Claude CLI 를 띄워요. 지식 폴더를 읽는 작업은 파일 도구만, 웹 조사는 웹 도구만 써요. 결과는 초안·제안으로 저장되고 사람이 확인해야 기록이 돼요. AI 가 꺼져도 조회·직접 입력은 돼요.
5. **올리기:** 파일 묶음 → `intake_analyze` 작업이 정리안을 만들고(음성은 이 작업 안에서 받아쓰기) → 사람이 확인하면 `intake.apply` 가 한 번만 저장해요.
6. **정해진 때 도는 일:** 앱 안 스케줄러가 1분마다 주간 리서치, 일일 작업(백업, 폼 표 정리), 조달청 입찰 공고·발주계획(하루 한 번), 받는 폴더 확인(본부 영업기회 엑셀)을 봐요. 일일 작업이 실패하면 `daily_last_error` 를 적고, `app/ops_warnings.py` 가 그것과 백업 나이·입찰 공고 마지막 성공을 읽어 관리자의 홈·관리 화면에 운영 경고 줄을 보여요.
7. **본부 영업기회:** 서버 밖 Windows 작업(`scripts/sap_sync.ps1`, 매주 목요일 14:30)이 영업기회 파이프라인 앱이 오늘 받은 엑셀을 받는 폴더로 복사하면 `dept_inbox.py` 가 가장 새 파일을 가져와요. 이때 SAP 에 로그인하지 않고, 오늘 파일이 없어도 직접 받기로 넘어가지 않아요. 그 앱이 없는 PC 에서만 자격 증명 관리자에 저장한 SAP 계정으로 직접 받아요(표준 입력으로만 전달, 받는 쪽은 System32 의 `cscript.exe` 와 `sap_download.vbs` 로 고정). `dept_inbox.py` 는 앞과 같은 엑셀은 건너뛰고, 건이 많이 사라지거나 쓰던 열이 빠진 엑셀은 막아요(`why_not`).
8. **띵즈 메모:** 회사 PC 브라우저에서 켠 띵즈 앱이 사람마다의 연결 열쇠로 `/api/thingz/*` 에 할 일을 보내면 그 사람의 메모함에 쌓여요. 솔박스는 바깥에 접속하지 않아요.
9. **업데이트:** 관리자가 관리 › 시스템에서 확인하면 `update.py` 가 `git fetch` 로 `origin/main` 과 견줘 새 커밋을 보여 줘요. 적용하면 백업 → `git pull --ff-only` → (pyproject 가 바뀌었으면) `pip install -e` → 다시 시작이에요. 실패하면 이전 커밋으로 되돌리고 다시 시작하지 않아요. 다시 시작한 서버는 DB 를 바꿔야 하면 `app.db.before-migrate-<시각>` 복사본을 먼저 만들어요.
10. **회사 PC 의 Claude Code:** 솔박스 MCP 서버는 2026-12-16 없앴어요. Claude Code 는 웹 화면을 쓰거나 `python -m app.cli` 명령을 불러요. `contact-find`·`contact-history` 는 `--user` 의 팀 보기 범위로 DB 를 읽기만 하고(전화·이메일 가림), `research-ask` 는 AI 작업(`research_question`) 하나를 큐에 넣어요. 서버의 처리기가 웹 도구만으로 조사해 리서치 보고서(`research_reports.kind="question"`, `request`·`answers` 칸)로 저장해요.
11. **서버 시작·끄기:** `run_server.ps1`(일반 권한, 관리자면 거부; 로그온 없이 부팅 때 도는 작업은 Windows 가 관리자 권한을 줄 수 있어 알리고 시작)이 `startup_checks` 를 거쳐 서버를 띄우고 죽으면 다시 띄워요. 멈춤 신호(`data\run\stop`)를 보면 다시 띄우지 않고, 서버(python)도 같은 신호를 보고 스스로 끝나요(`update.start_stop_watch`, 강제로 끝낼 권한이 없을 때를 위해). `server_control.ps1` 이 이 신호를 남기거나 지우고 자동 시작 작업을 켜요. PID 파일 둘째 줄의 폴더로 옮길 때 복사된 옛 파일을 가려내고, 상태 보기는 다른 폴더(옛 폴더·베타)의 반복도 알려요.
12. **개발:** 클라우드 세션의 `claude/*` 브랜치 → PR(시험) → 사용자 확인 뒤 `main` 병합 → 회사 PC 업데이트.

## 5. 저장 데이터

모든 데이터는 `data_dir`(기본 `solbox/data`, `config.toml` 로 바꿈, 커밋하지 않음) 아래에 있어요.

| 위치 | 내용 |
| --- | --- |
| `app.db` | SQLite DB (원본). 모델 표 70개: 사용자·팀(`users`, `teams`, `user_team_changes`), 대상(`solutions`, `partners`, `customers`, `contacts`, `businesses`(프로젝트), `bms`, `opportunities`, `customer_needs`, `follow_ups`, `activities`, `activity_transcripts`(받은 메모의 전사록 원문, 기록한 본인만), `proposals`, `reports`, `strategies`, `initiatives`, `memos`, `contracts`(계약 기록, 판·검토 의견·요청 자료·첨부·이력은 JSON 칸) …), 계약 연결 표(`opportunity_contracts`, `project_contracts`), 본부 영업기회(`dept_*`), 입찰(`bid_*`), AI(`ai_jobs`, `ai_threads`, `ai_messages`, `intakes`, `research_*`), 리서치 자료(`candidate_items`, `material_uses`), 팀 대화(`team_chats`, `team_chat_messages`, `team_chat_mentions`, `team_chat_reads`), 이력·삭제(`*_changes`, `deletion_logs`), 장치(`form_tokens`, `id_marks`, `app_settings`). 정의는 `app/models.py`. 명함 수신함 등록 대기 `pending_cards`(2026-12-16, 처리하면 명함 내용을 지우고 결과 한 줄만, 30일 지나면 내용 삭제·90일 뒤 줄 삭제) |
| `uploads/` | 올린 원본 파일 (`uploads/intake/`, `uploads/dept_opportunities/` …). 실패·버림 뒤에도 지우지 않아요 |
| `uploads/solutions/<번호>/자료글.md`, `uploads/workspaces/<strategy\|initiative>/<번호>/자료글.md` | 그 솔루션·사업 방향·과제의 자료에서 처음 올릴 때 뽑은 글과 출처 (`app/file_texts.py`). 원본에 나중에 DRM 이 걸려도 이 글을 써요. 평문이고, 원본과 함께 백업되고 자료나 그 대상을 지우면 함께 지워져요(못 지운 것은 다음 시작 때 삭제 기록을 보고 정리). `자료글-못읽음-<시각>.md` 는 어느 자료 것인지 모르는 글이에요 |
| `knowledge/` | DB 와 `자료글.md` 의 Markdown 사본 (AI 가 읽는 용도, 형식 번호 `KNOWLEDGE_FORMAT`). `rebuild-knowledge` 로 다시 만들 수 있어요 |
| `decks/` | 만든 제안서 PPT (고객용·내부 검토용) |
| `reports/` | 업무 보고 파일 |
| `logs/` | 로그 |
| `research_work/`, `cowork_web_work/`, `intake_work/`, `contract_work/` | AI 작업 폴더 (웹 조사는 빈 폴더, 올리기 정리는 묶음마다, 계약서 올리기는 읽은 글을 작업이 끝날 때까지만 두고 24시간 넘은 것은 다음 올리기 때 지움. 백업하지 않음) |
| `dept_inbox/` | 본부 영업기회 엑셀 받는 폴더 기본값 (`dept_inbox_dir`) |
| `models/` | 받아쓰기 모델 (백업하지 않음) |
| `backup_dir` (기본 `data_dir` 옆 `backups`) | 매일·업데이트마다 백업: `app.db`(SQLite 온라인 백업) + `uploads/` + `decks/` + `reports/`, `backup_keep_days`(기본 14일) 보관 |
| `app.db` 의 '27 목표 칸 (2026-12-15) | 영업기회 결재일·확정 금액·품의 근거·공동 수주·함께 수주한 곳, 제안 건 사업성 검토 완료일 (`opportunities`·`proposals`, 시작 때 `migrate` 가 더함) |
| `opportunities.source_type`·`source_id` (2027-01-01) | 영업기회가 나온 입찰 공고나 본부 영업기회 (유형 코드와 번호, 제약 없음). 비어도 되는 칸이고 시작 때 `migrate` 가 더해요. 85번 코드로도 열려요 |
| `proposals`·`projects`·`bms`·`contracts` 의 `source_type`·`source_id` (2027-01-01) | 그 기록이 시작된 곳 (유형 코드와 번호, 또는 `manual`·`upload`, 제약 없음). 비어도 되는 칸이고 시작 때 `migrate` 가 더해요. 전에 만든 기록은 비어 있어요. 85번 코드로도 열리고 저장돼요 |
| `solutions.candidate_since` (2026-12-31) | 비면 솔루션, 날짜가 있으면 리서치 자료(그때부터). 표를 나누지 않아 번호·연결·자료·대화가 그대로예요. 시작 때 `migrate.add_missing_columns` 가 더하고 값은 건드리지 않아요. 한꺼번에 옮긴 기록(번호들·시각·복사본 위치)은 `app_settings` 의 `candidates_moved` |
| `material_uses` (2026-12-31) | 리서치 자료 하나와 쓰는 기록 하나가 한 줄 (`target_type`·`target_id`, 제약 없는 번호). `attached_at` 사람이 붙임, `cited_at`·`cited_places` AI 가 인용한 때와 자리, `excluded_at` 사람이 뺌, `note` 붙인 이유. 자료를 지우면 함께, 대상을 지우면 `materials` 의 flush 처리기가 지워요. 옛 버전은 읽지 않아요. |
| `solutions.candidate_shelved_at`·`candidate_memo` (2026-12-31) | 리서치 자료를 보관한 때(비면 쓰는 자료)와 사람이 덧붙인 메모. 시작 때 `migrate.add_missing_columns` 가 더해요 |
| `candidate_items` (2026-12-31) | 자료가 나온 조사 항목 한 줄씩: 같은 자료에 묶은 항목, 그리고 조사를 지우기 전에 떠 둔 원래 항목의 글(`data`). 처음 만든 항목은 `solutions.origin_*` 에 있어요. 자료를 지우면 함께 지워지고, 조사를 지우면 `report_id` 만 비어요. 새 표라 시작 때 만들어져요 |
| `config.toml` (`solbox/`) | 설정 (`secret_key`, 주소·포트, 인증서, `claude_cmd` …). 저장소에 올리지 않아요 |

## 6. 바깥과 닿는 곳

| 곳 | 쓰는 때 | 필요한 것 |
| --- | --- | --- |
| 직원 브라우저 | 매일 | 사내망에서 회사 PC 로 HTTPS (자체 서명 인증서 가능) |
| Claude CLI → Claude | AI 작업 | 회사 PC 에 설치하고 서버를 돌리는 Windows 계정으로 로그인 |
| 조달청 나라장터 OpenAPI | 입찰 공고·발주계획 하루 한 번 | 관리자가 넣은 인증키, 회사 PC 의 인터넷 접속 |
| GitHub (`origin/main`) | 시스템 업데이트 | 회사 PC 의 git 과 인터넷 접속 |
| SAP | 본부 영업기회 엑셀 (서버 밖 Windows 작업) | 회사 PC 의 SAP GUI·사내망 (설정 `sap-config.ini` 는 올리지 않아요) |
| 받아쓰기 모델 저장소 | `stt-setup` 때 한 번 | 인터넷. 서버 자체는 인터넷에 접속하지 않아요 |
| 회사 PC 의 Claude Code | 선택, 명함 확인·질문 리서치 의뢰(조사는 서버의 Claude CLI 가 웹으로) | `python -m app.cli` 명령 (MCP 등록 없음, 2026-12-16 MCP 없앰) |
| 명함 수신함 (card-inbox, Cloudflare Worker) | 선택, 기본 꺼짐. `card_inbox_url` 이 있으면 10분마다 | 회사 PC 에서 나가는 https, 자격 증명 관리자의 토큰. 반출 승인·회사 계정·사내망 허용은 켜기 전에 정함 |
| 띵즈 앱 | 메모함 | 회사 PC 브라우저에서 켠 띵즈 앱 (솔박스가 바깥에 접속하지 않음) |

- 화면은 바깥 주소(CDN·글꼴·아이콘·스크립트)를 부르지 않아요.
- 개발과 시험은 클라우드 세션에서 회사 망 없이 돼요(실제 Claude 대신 가짜 CLI). 실제 Claude CLI 동작, Windows 스크립트, SAP 받기, 받아쓰기, 시스템 업데이트는 회사 PC 가 있어야 확인돼요(`README.md` 수동 확인 목록).

## 7. 바뀐 기록

| 날짜 | 바뀐 것 | PR |
| --- | --- | --- |
| 2027-01-01 | `next_step_sources.py`, 틀 `_look.html`(상세들이 함께 쓰는 핵심 정보·더 보기·지우기)과 `research/_material_places.html`. 신규 사업의 단계 길은 `_look_stage.html`, 입찰 공고의 이어진 것은 `_look_linked.html`. 화면 안내용 주소 값 `?prev=`(사업 모델 단계)·`?undo_id=`(본부 건 솔루션)는 되돌리기 버튼만 그림. DB·주소 변경 없음 | 나머지 상세 새 모양 PR |
| 2027-01-01 | 3번 `slide_match.py`·`slide_edit.py`, 주소 `/proposals/{번호}/outline/slides/{장}/spot`(문장 하나 고치기·빼기·적기), 구성안 JSON 의 장에 `handled`(고치거나 뺀 곳의 수)와 `slide_undo` 에 `act`. `…/check-all` 은 없앰. DB 변경 없음 | 구성안 확인 쉽게 PR |
| 2027-01-01 | 3번 `outline_view.py`·`slide_text.py`. 구성안 화면 주소의 `did`(방금 한 일)와 `edit`(글 고치기를 편 채로). `proposals/` 틀에 `_slide_pic`·`_slide_content`·`_deck_notes`·`_deck_more`·`_regen`·`_linked` 더함, `_job_failed` 없앰. DB 변경 없음 | 구성안과 PPT 새 모양 PR |
| 2027-01-01 | `activities.prefill_from(…, user)` 가 시작한 기록의 고객까지 채움(볼 수 있는 기록에서만), `today_work.home_follow_ups`, 알림 코드 `activity_created_list`. DB·주소 변경 없음 | 활동 기록 잇기와 글 맞춤 PR |
| 2027-01-01 | `_meeting_todo.html`(회의에서 정한 할 일 줄, 후속 조치 목록과 활동 상세가 같이 씀), `follow_ups.VIEWS`·`GROUPS`·`with_who`, 주소 `/follow-ups?view=`(옛 주소는 뜻 그대로), `memos._do_now`·`reports._do_now`. DB 변경 없음 | 기록 화면 넷 새 모양 PR |
| 2027-01-01 | `goals.FIX`·`mark`, `pipeline_stats.readings`(그림의 첫 줄)·`current_pipeline` 의 `first`, `month_chart(width=)`. DB 변경 없음 | 목표·분석·보드 PR |
| 2027-01-01 | `app/said.py`(알림 글과 되돌리기. `/next-step`·`/win-date` 가 `undo` 를 더 받음), `today_work.said_proposals`·`PAST_SAYS`, 상세가 넘기는 `write_href`(맨 윗줄 "+ 활동 기록"이 그 기록을 채워 열림). DB·주소·권한 변경 없음 | 덜기와 같은 말 PR |
| 2027-01-01 | 메뉴 묶음 `source` 를 `source`(기회 찾기)·`prep`(솔루션 준비)로 나눔, `activity_attach.bind_needs`, `goals.asked_year`·`proposal_counts`, `deck_gates.by_slide`, `/opportunities/{번호}?do=joint`. DB·주소·권한 변경 없음 | 화면 글과 동작 PR |
| 2027-01-01 | `goals.FIX`·`mark`, `pipeline_stats.readings`(그림의 첫 줄)·`current_pipeline` 의 `first`, `month_chart(width=)`. DB 변경 없음 | 목표·분석·보드 PR |
| 2027-01-01 | 상세가 같이 쓰는 조각: `_look_rows.html`(`rows_of`), `_look_linked.html`, `_look_people.html`. 고객은 `customers/_met.html`·`_key_info.html`. `next_step.for_customers(…, today)`·`last_contacts`, `relations.without_strip_actions`. DB·주소 변경 없음 | 고객 상세 새 모양 PR |
| 2027-01-01 | `POST /opportunities/{번호}` 의 `quick`(선택: 바로 고친 칸 이름, 저장 뒤 `?did=` 로 그 줄에 돌아감), `opps.QUICK_FIELDS`·`stored_text`·`quick_undo`, 라우터의 `_stored_form`(수정 화면과 같은 폼 값), `confirm_hand`(다른 팀으로 넘길 때의 확인), 알림 `opp_handed.<번호>`(이름은 `notices.from_request` 가 찾음), `opps.same_lines`. 새 주소·DB 변경 없음 | 핵심 정보에서 바로 고치기 PR |
| 2027-01-01 | 영업기회 상세의 틀을 나눔: `opportunities/_stage_path.html`·`_key_info.html`·`_linked.html`·`_acts.html`. `NextStep.when`(때 자리)·`parts`(큰 글과 작은 글), `opps.stage_dates`. 영업기회 단계의 다음 일이 "할 일 적기"보다 먼저(`no_next` 이름 없앰). DB·주소 변경 없음 | 영업기회 상세 새 모양 PR |
| 2027-01-01 | `goals.asks`·`band`, 홈 `?rows=all`, `today_work.build(every_row=)`. DB 변경 없음 | 목표 진척·홈 PR |
| 2027-01-01 | 3번 `activity_attach.py`, 주소 `POST /activities/{번호}/attach`·`/attach/undo`, `/opportunities/new` 의 `need_id` 를 여러 번 받음. DB 변경 없음 | 큰 버튼 하나로 PR |
| 2027-01-01 | `next_step.py` 의 영업기회 차례(적은 할 일 먼저, 단계는 한 칸씩)와 금액 맞추기, 프로젝트의 수주 마무리. `POST /opportunities/{번호}/next-step` 의 `which`(`done` 이면 비운 채 저장), `?do=done`·`?do=due`, `/close` 가 영업기회 상세로 돌아옴, `goals.progress(…, user=)`. DB 변경 없음 | 영업기회 상세·수주로 바꾸기 PR |
| 2027-01-01 | `POST /opportunities/{번호}/win-date` 의 `which`(`amount` 면 금액만)와 `joint`·`joint_win`·`joint_with`, `/close` 도 같은 세 칸을 받음. `?do=amount`. `lineage.AmountNote` 가 계약 여럿과 `sure` 를 가짐, 알림 `opp_win.…`. DB 변경 없음 | 수주 실적 PR |
| 2027-01-01 | `next_step.py` 의 제안 차례에 `check_deck`(만든 뒤에도 확인할 곳이 남았을 때). `_deck.html` 정리. DB 변경 없음 | PPT 화면 PR |
| 2027-01-01 | 고객·파트너·사업 모델·사업 방향·활동 기록·올린 파일 상세도 `next_step.py` 를 씀. 영업기회 출처에 사업 모델(`from_bm_id`) 더함. DB 변경 없음 | 나머지 화면 PR |
| 2027-01-01 | 계약·프로젝트·고객 니즈 상세도 `next_step.py` 를 씀(`for_needs` 더함). `POST /opportunities` 의 `reload`(저장하지 않고 다시 그림), `/close` 의 `won_approved_on`·`won_amount`(선택), `POST /proposals` 의 `solution_id`(요청 메모로 저장), `/contracts/{번호}?do=version\|review`. 지식 사본 형식 22(이름표만 바뀜). DB 변경 없음 | 만들기·계약·말 PR |
| 2027-01-01 | 솔루션·제안·영업기회 상세가 `next_step.py` 를 씀. 3번 `opportunity_sources.py`, 주소 `/opportunities/new?proposal_id=`, `POST /opportunities/{번호}/next-step`·`/win-date`. `proposals/_primary.html` 없앰(띠가 대신함). DB 변경 없음 | 상세 화면 띠 PR |
| 2027-01-01 | 3번 `opportunity_sources.py` 에 입찰 공고·본부 영업기회, 주소 `/opportunities/new?bid_notice_id=`·`?dept_opportunity_id=`, 5번 칸 `opportunities.source_type`·`source_id` | 공고·본부 건에서 영업기회 만들기 PR |
| 2027-01-01 | 3번 `next_step.py`(다음 할 일·사업 흐름 규칙), 틀 `_next_step.html`·`_flow.html`. 아직 부르는 화면 없음. DB 변경 없음 | 다음 할 일 공통 부품 PR |
| 2027-01-01 | 주소 `POST /activities/{번호}/customer`(띠의 "고객 고르기"), `activity_attach.py` 에 고객 정하기와 초안의 영업기회 미리 고르기. DB 변경 없음 | 활동 상세·AI 초안 4점 PR |
| 2027-01-01 | `app/today_work.py`(홈의 오늘 할 일·이어서 하기), `POST /home/guide/close`, 새 칸 `users.guide_closed_at`(비어도 되는 칸, 시작 때 `migrate` 가 옛 DB 에 더함) | 홈·목록 직관성 PR |
| 2026-12-31 | 받은 메모 → 회의록: 3번 `minutes.py`·`ai/minutes_tasks.py`, 5번 표 `activity_transcripts` 와 새 칸 `memos.skipped_at`·`record_job_id`·`returned_at`, `activities.review_state`·`review_draft`·`reviewed_at` (시작 때 `migrate` 가 옛 DB 에 더함) | 받은 메모 PR |
| 2027-01-01 | `routers/reports.py` 의 확정이 `_confirm` 한 곳으로 (계획 확정·한눈에·다음 계획이 함께 씀). DB 변경 없음 | 받은 메모·업무 보고 화면 PR |
| 2027-01-01 | 3번 `new_customer.py`. DB 변경 없음 | 새 고객 그 자리 등록 PR |
| 2027-01-01 | 3번 `customer_links.py`. DB 변경 없음 | 새 고객 잇기 PR |
| 2026-12-30 | 구성안 장에 보조 칸(`remains`·`decide`·`how`·`steps[].tasks`·`output`, 카드 장의 `kpis`·그래프 칸)을 더함. JSON 칸이라 DB 변경 없음, 옛 구성안은 칸 없이 그대로 그림 | 제안서 PPT 품질 PR |
| 2026-12-31 | AI 작업에 `progress`(JSON, 비어 있을 수 있음) 칸을 더함: 구성안 만들기의 단계·장 번호·단계별 걸린 초. 시작 때 `migrate.add_missing_columns` 가 더하고 옛 행은 비어 있음. 구성안 JSON 에 `made`(만든 기준·지침 고르기 지문)를 더함 | 구성안 진행 표시 PR |
| 2026-12-30 | 3번 `leftovers.py`: 통째로 지울 때 남는 원본 정리, 시작 때 `rebuild_if_stale` 다음에 한 번. DB 변경 없음 | 남은 원본 정리 PR |
| 2026-12-31 | 팀 대화 ①: 3번 `team_chat.py`·`routers/team_chat.py`, 5번 새 표 네 개(시작 때 `create_all` 이 만듦)와 새 칸 `activities.from_team_chat`(시작 때 `migrate` 가 옛 DB 에 더함, 팀 대화의 후속 조치를 모을 기록의 표시로 아직 쓰지 않음) | 팀 대화 ① PR |
| 2026-12-31 | 팀 대화 ②·③: `visibility.py` 가 팀 대화에서 나온 활동 기록·후속 조치를 모든 읽기에서 기본으로 뺌(AI·예약 작업·명령줄 포함), 색인 `ix_activities_team_chat`(시작 때 옛 DB 에도 더함), 소속 팀을 바꾼 기록 새 표 `user_team_changes`(시작 때 `create_all` 이 만듦) | 팀 대화 ②③ PR |
| 2027-01-01 | 3번 `redraw.py`: 다시 그리는 화면의 보기 범위. DB 변경 없음 | 다시 그린 화면 PR |
| 2026-12-31 | 받은 함 › 팀 대화: `team_chat.inbox`·`inbox_counts`·`called_count`, `GET /team-chat`, `POST /team-chat/read-all`. 메뉴·홈 숫자는 `called_count` 하나(`main._chat_called_count`). DB 변화 없음 | 팀 대화 받은 함 PR |
| 2026-12-31 | 3번 `ai/failures.py`: "확인함"을 누른 실패 번호를 `app_settings.ai_failures_seen` 에 둠. DB 칸 변경 없음 | 최근 AI 오류 확인함 PR |
| 2026-12-30 | 3번 `ai/failures.py`: "최근 AI 오류"를 해결되지 않은 실패로. DB 변경 없음 | 최근 AI 오류 PR |
| 2026-12-31 | 리서치 자료: 3번 `candidates.py`, 5번 새 칸 `solutions.candidate_since`(시작 때 `migrate` 가 더함, 되돌린 옛 버전에서는 읽지 않아 다시 솔루션으로 보임), 화면 `/research/candidates…`, 명령줄 `candidates-undo` | 리서치 자료 PR |
| 2026-12-31 | 리서치 자료 쓰기: 3번 `materials.py`, 5번 새 표 `material_uses`(시작 때 만들어짐), 주소 `POST /materials/{유형}/{번호}/add·remove`, `/dept-opportunities/{번호}/points/{자료}/apply·discard`. 제안·본부 영업기회·AI 대화 프롬프트에 자료 구역 | 리서치 자료 쓰기 PR |
| 2027-01-01 | 3번 `past_results.py`. DB 변경 없음 | 지난 결과 PR |
| 2027-01-01 | 3번 `past_proposals.py`, 5번 새 칸 `proposals.past_refs`(JSON, 비어 있을 수 있음, 시작 때 `migrate` 가 더함. 옛 코드는 읽지 않음), 설정 `proposal_past`. 옛 자료 변환 없음 | 지난 제안 참고 PR |
| 2026-12-31 | 리서치 자료 쓰기 2: 새 표·주소 없음. `BM.ideas[].why_now`, `opportunity_insights.briefing.action_materials`, `reports.snapshot.market_trend` 칸(JSON 안, 옛 값에는 없음), `bm_ideas`·`opportunity_review` 프롬프트의 자료 구역 | 리서치 자료 쓰기 2 PR |
| 2026-12-31 | 리서치 화면: 3번 `research_materials.py`·`research_view.py`, 5번 새 표 `candidate_items`(표 `material_uses` 의 틀도 함께)와 새 칸 둘(시작 때 저절로), 주소 `/research/runs/{번호}/read`, `…/candidate/undo`, `/research/candidates/{번호}/preview·use·shelf·memo` | 리서치 화면 PR |
| 2027-01-01 | 3번 `need_texts.py`: 사본 형식 22(시작 때 한 번 다시 만듦). DB 변경 없음 | AI 재료 PR |
| 2026-12-31 | 분야 변경 이력: `history.py` 가 `solution_changes` 에 분야 이름을 남김. DB 변경 없음 | 분야 변경 이력 PR |
| 2026-12-31 | 한눈판에서 분야 옮기기: `POST /solutions/{번호}/field`(JSON 답), 3번 `solution_board.card_order`. DB 변경 없음 | 끌어서 분야 옮기기 PR |
| 2026-12-31 | 솔루션 한눈판: 3번 `solution_board.py`, 미리보기 조각 `GET /solutions/{번호}/preview`, 보기 쿠키 `solution_view`. DB 변경 없음 | 솔루션 한눈판 PR |
| 2026-12-21 | 계약 기록: 3번 `contracts.py`·`routers/contracts.py`, 5번 새 표 `contracts`·`opportunity_contracts`·`project_contracts`(시작 때 `create_all` 이 만듦, 옛 표는 그대로) | 이 PR |
| 2026-12-21 | 계약서 올리기: 3번 `contract_upload.py`·`ai/contract_tasks.py`, 5번 `contract_work/`, `contracts` 표에 칸 4개(`signed_on`·`payment_terms`·`special_notes`·`source_file`, 시작 때 `migrate.add_missing_columns` 가 더함) | 계약서 올리기 PR |
| 2027-01-01 | 화면 조각 `activities/_draft_parts.html`(AI 초안 접기)·`proposals/_to_check.html`(확인할 장). 새 모듈·주소·DB 변경 없음 | 화면 줄이기 PR |
| 2027-01-01 | `_macros.html` 의 `fold`(긴 화면의 접힌 묶음), `routers/contracts.py` 가 사용 중지된 담당을 고를 것에 남기고 볼 수 없는 원 계약을 저장 때 지키도록 고침. 새 경로·DB 변경 없음 | 입력 쉽게 2 PR |
| 2027-01-01 | `_macros.html` 의 `known`(아는 값 줄)·`later`(나중에 채워도 돼요)와 `save_bar(after=…)`, `_new_customer.html` 의 `customer_row`. 질문 리서치 웹 폼은 주제가 비면 첫 질문을 주제로 넘긴다. 새 모듈·DB 변경 없음 | 입력 쉽게 1 PR |
| 2027-01-01 | `_macros.html` 의 `more_summary`. `/proposals` POST 가 `reload=1`(스크립트가 없을 때 고른 고객의 영업기회 불러오기)을 받음. 새 모듈·DB 변경 없음 | 만들기 화면 4점 PR |
| 2026-12-21 | 클릭 줄이기: 3번 `memo_batch.py`, `ai_inbox.py` 묶음·고른 제안, `routers/cowork.apply_one`. DB 변경 없음 | 이 PR |
| 2026-12-21 | 3번 `research.py`: 이어서 묻기(`start_follow_up`, `follow_ups`, 의뢰 `request.follow_up_of`·`context`, `POST /research/runs/{id}/follow-up`). DB 변경 없음(JSON 칸) | 이 PR |
| 2026-12-21 | 3번 `research.py`: 웹 화면 질문 리서치 의뢰(`routers/research.py` `/research/ask`, 로그인 사용자, `via="web"`, 세션 CSRF 토큰), 사내망 주소 거절(`internal_net.py`, 설정 `research_internal_domains`), `clean_url`·`clean_question` 이 사내망 출처·답을 뺌 | #46 |
| 2026-12-23 | SAP 계정을 Windows 자격 증명 관리자에: 3번 `sap_account.py`·`wincred.py`·`sap_credential.ps1`·`sap_account.ps1`, 4번 7 | SAP 계정 PR |
| 2026-12-31 | SAP 받기가 영업기회 파이프라인이 받은 엑셀을 같이 씀: 4번 7, `sap_sync.ps1`·`dept_inbox.py` | SAP 받기 같이 쓰기 PR |
| 2026-12-16 | 명함 수신함 가져오기(#27 을 MCP 없이 다시): 3번 `card_inbox.py`·`card_pending.py`, 5번 `pending_cards`, 6번 명함 수신함 | #39 |
| 2027-01-01 | 3번 `lineage.py`, `pipeline_stats.wins`·`combos`. DB 변경 없음 | 수주 출발점 PR |
| 2026-12-16 | 로컬 MCP 없앰(`mcp_*.py`, `mcp_switch_logs` 모델, 관리 화면 스위치): 1번 그림, 3번 모듈(`card_lookup.py`), 4번 10, 5번 표, 6번 | #37 |
| 2026-12-15 | 3번 모듈에 `app/mcp_people.py`(명함 확인·등록 MCP 도구) | #24 |
| 2026-12-15 | 3번 `research.py`, 4번 10, 6번 MCP 에 질문 리서치 의뢰 | #22 |
| 2026-12-15 | 3번 `goals.py`·`routers/goals.py`, 5번 새 칸 `opportunities.won_approved_on`·`won_amount`·`won_approval_ref`·`joint_win`·`joint_with`, `proposals.feasibility_done_on` (시작 때 `migrate` 가 옛 DB 에 더함) | #31 |
| 2026-12-15 | 3번 `regions.py`(파트너 후보 발주 지역 우선) | #25 |
| 2026-12-16 | 3번 `bids.doc_files`(공고서 확인하기 단추) | #34 |
| 2026-12-17 | 3번 스크립트·4번 11: 부팅 때 시작 작업(세션 0)의 관리자 권한 허용, 서버의 멈춤 신호 보기, PID 파일 폴더 줄 (솔박스 폴더 이동 중 회사 PC 문제) | 이 PR |
| 2027-01-01 | 3번 `need_fields.py`. DB 변경 없음 | 분야를 안 적은 니즈 챙기기 PR |
| 2027-01-01 | `guards.stage_moved`(옛 화면의 단계 버튼), `link_history.last_change`(마지막으로 이은 사람). DB 변경 없음 | 옛 화면에서 누른 버튼 PR |
| 2026-12-15 | MCP 쓰기 스위치를 환경 변수에서 관리 › 시스템 화면으로(`mcp_switch.py`, `mcp_switch_logs` 표): 1번 그림, 3번 모듈, 4번 10, 5번 표, 6번 MCP | #26 |
| 2026-12-15 | main 병합(#20 로컬 MCP, #23 일반 권한 서버·`server_control.ps1`) 반영: 1번 그림, 3번 모듈·스크립트, 4번 10·11, 6번 MCP | #21 |
| 2027-01-01 | 3번 `matching.py`. DB 변경 없음 | 니즈·솔루션 맞추기 PR |
| 2027-01-01 | `opportunities.add_proposal_solutions`, `matching.won_combos`, `opportunity_sources.origins_of`. `/opportunities/new` 가 `solution_id` 를 여러 개 받음. DB 변경 없음 | 제안 솔루션 잇기 PR |
| 2027-01-01 | "AI 작업"의 줄에 대상 이름과 "다시 하기": `app/job_tray.py`, `ontology.JOB_ACTS`. `admin._retry_target` 을 이리로 옮김. DB 변경 없음 | AI 작업 이름 PR |
| 2027-01-01 | 틀 새 모양: `_ai_status.html`(메뉴 맨 아래 두 자리)과 `_top_status.html`("AI 작업")로 나누고 `GET /ui/top-status` 가 함께 바꿈. `ontology.NAV_FOLD_TITLE`·`NAV_HELP`·`AI_STATUS_SAY`·`JOB_SAY`, `search.marked`. DB 변경 없음 | 틀과 메뉴 모양 PR |
| 2027-01-01 | 홈 새 모양: `_donow.html`, `home.do_now`, `today_work.next_rows`. `/?rows=all` 이 할 일 모두 보기 화면. DB·주소 변경 없음 | 홈 모양 PR |
| 2027-01-01 | `dept_opps.with_activity`, `activity_attach.hold`, `check-all` 의 `seen` 칸. DB 변경 없음 | 건수 기준 정리 PR |
| 2027-01-01 | `dept_opp_stats.first`, `opportunity_sources.joined`(보는 사람의 영업기회로 이어진 본부 건), `main._team_name`(메뉴의 팀 이름). DB 변경 없음 | 본부 영업기회·메뉴·도움말 PR |
| 2027-01-01 | 3번 `sent_solutions.py`. DB 변경 없음 | 실제로 낸 솔루션만 세기 PR |
| 2027-01-01 | `sent_solutions.reviewed`, `pipeline_stats.last_result`·`every_close`, `opportunities.just_left`, `knowledge._sent_and_reviewed`. DB 변경 없음 | 자료를 세는 법 맞춤 PR |
| 2026-12-13 | 처음 작성 (1.0.0, 커밋 `e6a9749` 기준, `solbox/CLAUDE.md` "폴더"·`README.md`·`docs/rules/시스템-업데이트.md` 이어받음) | 이 문서를 만든 PR |
| 2027-01-01 | `opportunities.stage_cells`·`urgent_key`, 정렬 `urgent`. DB 변경 없음 | 영업기회 목록 새 모양 PR |
| 2027-01-01 | `proposals.check_progress`(확인할 곳을 세는 한 곳)·`next_open_slide`(다음 확인할 장). 구성안 화면도 `next_step.for_proposals` 의 띠를 쓴다. `outline_check_summary`·`check_summary_text` 는 없앰. 새 주소·DB 변경 없음 | 구성안과 PPT 4점 PR |
| 2027-01-01 | `relations.without_strip_actions` 가 값이 더 붙은 같은 주소(니즈를 담은 만들기)도 뺌. DB 변경 없음 | 영업기회·고객 상세 덜기 PR |
| 2027-01-01 | 상세의 단계 길 조각 `_look_stage.html`(솔루션), `solutions/_key_info.html`·`_dept_ai.html`, `contracts/_key_info.html`. DB 변경 없음 | 솔루션·계약 상세 새 모양 PR |
| 2027-01-01 | `projects/`·`partners/`·`needs/` 의 `_key_info.html`, 프로젝트 상세가 `next_step.won_state` 를 같이 씀, 파트너 띠의 주소 `#solutions`. DB 변경 없음 | 프로젝트·파트너·니즈 상세 새 모양 PR |
| 2027-01-01 | 제안 만들기 `POST /proposals` 의 `opportunity_id` 가 `new`("새로 시작하는 제안이에요")도 받음. 칸이 비어 오고 진행 중인 건이 둘 이상이면 되묻고, 칸이 없으면 전과 같음. 새 모듈·DB 변경 없음 | 처음 쓰는 사람 네 줄 PR |
| 2027-01-01 | `said.saved_with_win`·`ask_undo_win`: 수주로 바꾼 뒤 되돌리기의 물음과 함께 적은 값. 주소는 단계 버튼의 되돌리기와 같음. DB 변경 없음 | 수주 되돌리기 PR |
| 2027-01-01 | `said.saved_url`·`newest`: `/next-step`·`/win-date` 가 이번 저장의 이력 번호를 `?saved=` 로 넘기고 알림은 그 저장만 되돌림. 칸 이력에 `joint_with` 를 더함(표 구조는 그대로) | 이번 저장만 되돌리기 PR |
| 2027-01-01 | AI가 읽는 사본의 이름표 "사유"를 "까닭"으로(`KNOWLEDGE_FORMAT` 24, 사본을 한 번 다시 만듦). 수주로 바꾸는 화면의 금액 감추기 스크립트를 뺌. DB 변경 없음 | 수주로 바꾸기 말 맞춤 PR |
| 2027-01-01 | `lineage.compare`(견줄 수 없는 계약도 함께), `pipeline_stats.counted_solutions`·`added_after_win`, `sent_solutions.added_since`, `guards.GoneWrite` 와 `main._gone_handler`. AI가 읽는 사본의 날짜 이름 바꿈(`KNOWLEDGE_FORMAT` 25). DB 변경 없음 | 수주 뒤 안내 PR |
| 2027-01-01 | 상세의 단계 길을 `_look_stage.html` `stage_path` 하나로 모으고 `opportunities/_stage_path.html` 을 지움. `new_customer.missing`, `proposals.SOLUTION_FIRST`, `app.js` 의 `data-keep-form`(적던 값을 그 창에만 기억). 주소·폼 이름·DB 변경 없음 | 다섯 번째 채점 고침 (단계·만들기) PR |
| 2027-01-01 | `history.undo_from`·`undo_moved`, `said.for_stage`: 솔루션과 신규 사업의 단계 되돌리기가 있던 이력 표(`solution_changes`·`bm_changes`)로 마지막 변경을 봄. `/bms/{id}/stage` 가 `undo`·`change` 를 더 받음. DB 변경 없음 | 단계 되돌리기 조건 맞춤 PR |
| 2027-01-01 | `follow_ups.done_mark`·`toggled_id`·`back_to_page`: 후속 조치 되돌리기가 끝낸 때를 견줌. DB 변경 없음 | 후속 조치 되돌리기 조건 PR |
| 2027-01-01 | `follow_ups.take`·`give_back`·`taken_undo`: 받기 전의 담당을 서버 메모리에만 기억해 되돌림(다시 켜면 잊고, 그때는 되돌리지 않고 알림). 주소와 폼에는 줄 번호만. 받기는 모두 `take` 하나가 읽은 담당이 그대로인 줄만 바꾸고, 받은 줄만 기억. DB 변경 없음 | 담당 되돌리기 PR |
| 2027-01-01 | `follow_ups.owner_mark`·`is_free`·`as_seen`: 받기가 화면이 본 담당과 견줌. 할 일 체크는 `done`·`undo` 를 늘 보냄. DB 변경 없음 | 화면이 본 값 맞춤 PR |
| 2027-01-01 | `history.differs`(이력 줄을 거친 뒤 값이 처음과 다른가), `opportunities._with_undo`(떠난 단계를 주소에 싣는 곳 하나), `follow_ups` 의 기억에 받은 때를 더함. DB 변경 없음 | 되돌리기 조건 손질 PR |
| 2027-01-01 | `guards.hold`: 되돌리기가 쓰기 잠금을 먼저 잡고 다시 읽은 뒤 판단함(보는 것과 지우는 것 사이에 다른 저장이 끼지 못함). 지워진 기록에 잇는 저장도 "지운 기록" 안내(`guards.is_gone_error`). DB 변경 없음 | 되돌리기와 저장이 겹칠 때 PR |
| 2027-01-01 | `said.stage_kept`·`opportunities.edited_since_stage`(단계만 되돌아가거나 그 뒤에 쓴 글이 지워지는 되돌리기를 멈춤), `research_materials.still_mine`·`joined`. DB 변경 없음 | 나머지 되돌리기 맞춤 PR |
| 2027-01-01 | `next_step.PROJECT_OVER`, `lineage.AmountNote.pair`, `/opportunities/{id}/edit?open=links`, `_form_fields.html` 의 `editing`(고치기도 `link_picker`), `app.js` 의 체크 목록 찾기가 접힌 목록까지 찾음. DB·폼 이름 변경 없음 | 여섯 번째 채점 작은 고침 PR |
| 2027-01-01 | 3번 `won_solutions.py`, `GET·POST /opportunities/{번호}/won-solutions`, `/close` 의 `won_pick`·`won_first`·`won_solution_ids`. 표 `opportunity_won_solutions`·`opportunity_won_solution_changes` 와 빈 값 허용 칸 `opportunities.won_solutions_state` 를 더함 | 수주한 솔루션 PR |
| 2027-01-01 | 3번 `record_sources.py`, 5번 네 표의 `source_type`·`source_id`(비어도 되는 칸), 만들기 폼의 숨은 칸 `from_source`. 주소는 그대로 | 제안·프로젝트·사업 모델·계약의 나온 곳 PR |
| 2027-01-01 | `won_solutions.wins_of`: 솔루션 상세가 이번 수주에서 이 솔루션을 남긴 영업기회를 볼 수 있는 것만 보임. DB 변경 없음 | 200번 글 고침 PR |
