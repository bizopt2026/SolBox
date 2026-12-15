# 솔박스 (solbox/CLAUDE.md)

이 저장소는 앱마다 폴더를 나눠 관리한다. 솔박스는 `solbox/` 폴더이고, 아래 경로와 명령은 모두 `solbox/` 기준이다 (명령은 `solbox/` 안에서 실행).

사내 한국어 웹 앱. 솔루션 발굴(접수→태핑→수요조사→박스 등록), 고객·파트너·프로젝트·활동 기록, 고객 니즈 → 영업기회 → 제안 → 프로젝트, AI 제안서(PPT), 주간 웹 리서치, 입찰 공고, 팀 업무 보고를 한곳에서 다룬다. FastAPI + SQLAlchemy 2 + SQLite + Jinja2/HTMX. AI는 Claude CLI(`claude -p`)를 호출한다. 버전은 `pyproject.toml` 의 `version`(지금 1.0.0, 관리 › 시스템과 `/healthz` 에 보인다).

**문서 체계:** 본질·원칙 `docs/본질과-매니페스토.md`(판단이 갈리면 먼저 읽는다) → 모든 작업에 해당하는 규칙 이 파일 → 영역별 현행 규칙 `docs/rules/*.md`(목차·버전 규칙 `docs/rules/README.md`) → 변경 `docs/변경기록.md`. 아래 규칙과 영역 파일은 본질 문서의 원칙을 코드로 지키는 방법이다.

## 폴더
- `app/` 코드 (모듈 첫 줄 설명에 역할이 있다).
  - 바탕: `main.py` 앱·오류 화면, `models.py`, `db.py`, `config.py`, `migrate.py`(옛 DB 칸 추가·한 번 채우기), `cli.py`. 화면: `routers/`(대상마다 하나, 공용 `_common.py`), `templates/`(매크로 `_macros.html`, 연결 카드 `_related.html`), `static/`(`app.css` 하나·`app.js`·`htmx.min.js`, 글꼴 Pretendard Variable 은 `static/fonts/` 에 OFL 글과 함께. 바깥 주소·CDN 을 부르지 않는다), `ui.py`·`notices.py`·`search.py`·`web_perf.py`(캐시·압축).
  - 공용 규칙: `ontology.py`(단일 정의, `labels.py` 는 다시 내보내기), `relations.py` 연결 따라가기, `knowledge.py` 지식 사본, `sources.py` 출처 경로 → 이름·주소, `guards.py` 고침 표시·폼 표·고친 사람, `idmarks.py`, `visibility.py` 팀 보기 범위, `teams.py`, `security.py`, `origin.py` 유래, `impact.py`·`deletions.py` 지우기 영향·삭제 기록, `history.py`·`link_history.py` 칸·연결 이력, `checks.py` 시스템이 붙이는 확인 항목 문구, `markdown_lite.py` AI 답변 Markdown, `korean.py` 조사, `idparse.py` 주소 번호.
  - 대상별 규칙: `records.py`(활동 기록·자료 저장 공용)·`activity_rows.py`·`follow_ups.py`, `needs.py` 고객 니즈, `opportunities.py` 영업기회·BM 조건·`opportunity_ai.py`·`pipeline_stats.py`·`money.py`, `bm_plan.py` 사업 모델·신규 사업, `business_types.py`, `solution_fields.py`, `proposals.py` 제안 건, `contacts.py`·`contact_history.py`·`contact_suggestions.py` 담당자, `aliases.py`·`same_company.py`·`merge.py`·`duplicates.py`, `workspaces.py` 사업 방향·과제 공간, `alignment.py` 정렬 점검, `cowork.py`·`cowork_items.py` AI 대화, `ai_inbox.py` AI 제안함, `thingz.py` 메모함(띵즈 할 일 받기), `reports.py`·`report_periods.py`·`report_files.py` 업무 보고.
  - 올리기 `intake.py`·`extract.py`·`transcribe.py`·`cardfile.py`·`cardplan.py`. 제안서 PPT `deck.py`(뼈대)·`deck_layouts.py`(장 모양 7종)·`deck_art.py`(표지 그림)·`deck_icons.py`·`deck_gates.py`(품질 검사)·`pptx_template.py`·`pdf_export.py`·`outline_export.py`.
  - 바깥 자료·예약: `research.py`, `g2b.py` 조달청 API, `bids.py` 입찰 공고(업체 정보 `bid_corps` 30일 보관), `bid_plans.py` 발주계획(`/bid-plans`), `dept_opps.py`·`dept_opp_stats.py` 본부 영업기회 엑셀·대시보드, `dept_inbox.py` 받는 폴더(`dept_inbox_dir`) 자동 가져오기(SAP 받기는 `scripts/sap_sync.ps1`·`sap_download.vbs` Windows 작업), `scheduler.py`, `backup.py`, `update.py`, `system.py`, `certs.py`.
  - 로컬 MCP: `mcp_server.py`(stdio 서버·도구 등록)·`mcp_tools.py`(조회·쓰기 도구 몸통). 아래 "MCP (로컬 전용)".
  - `ai/`: `queue.py` 대기열, `runner.py` CLI 실행기, `tasks.py` 등록·`run_json`, `gate.py` AI 문, 처리기 `*_tasks.py`, `prompts/`, 제안서 작성 지침 `skills/*.md`·`skills.py`.
- `tests/` pytest (가짜 CLI `tests/fake_claude.py`), `scripts/` Windows 스크립트(PowerShell·VBS)와 개발용 그림 Node 스크립트(`render_*.js`), `docs/` 문서
- 운영 데이터는 `data_dir` (기본 `solbox/data`, 커밋하지 않는다, `config.toml` 로 바꿀 수 있다): `app.db`, `uploads/`, `knowledge/`, `decks/`, `reports/`, `logs/`, `research_work/`, `cowork_web_work/`, `intake_work/`, `dept_inbox/`(받는 폴더 기본값), `models/`(받아쓰기 모델, 백업하지 않음)

## 실행·테스트
- 설치 `pip install -e ".[dev]"`, 설정 `config.example.toml` → `config.toml` (저장소에 올리지 않는다)
- 실행 `python -m app`, 점검 `python -m app.cli check`, 인증서 `python -m app.cli make-cert --host <주소>`
- 테스트 `python -m pytest -q -W error -n auto` (병렬 실행 `pytest-xdist`, 약 6,700개, 4코어에서 약 10분. 병합 전에는 이 전체 명령을 돌린다. GitHub Actions 도 파이썬 3.11 로 같은 명령을 돌린다).
  - 개발 중에는 고친 영역의 시험 파일만 돌린다: `python -m pytest -q -W error -x tests/test_<영역>*.py` (`-x` 첫 실패에서 멈춤, `--lf` 지난번 실패만). 느린 시험(`@pytest.mark.slow`: 성능·시간 제한·경합, 한 개에 몇 초 이상)은 `-m "not slow"` 로 뺄 수 있다. 새 시험이 몇 초 이상 걸리면 `slow` 를 단다.
  - 시험에서는 `tests/conftest.py` 의 `_fast_password_hash` 가 argon2 를 가장 가벼운 값으로 바꾼다 (운영 코드는 그대로). 시험끼리는 `tmp_path` 로 데이터 폴더가 따로라 병렬로 돌아도 된다: 새 시험도 저장소·전역 경로에 쓰지 말고 `tmp_path`·`settings` 를 쓴다.
  - 경고도 오류다. 실제 `claude` 는 테스트에서 부르지 않는다. starlette 의 "httpx2 를 설치하라" TestClient 경고(`StarletteDeprecationWarning`)만 `tests/conftest.py` 맨 위에서 종류·문구를 지정해 넘긴다 (pyproject 의 `filterwarnings` 는 `-W error` 에 밀린다).
- 명령줄: `create-admin`, `rebuild-knowledge`, `backup`, `backup --verify <폴더>`, `make-cert`, `check`, `stt-setup`(받아쓰기 모델 받기, 인터넷 필요), `stt-test <음성 파일>`
- 받아쓰기(선택 설치) `pip install -e ".[stt]"`

## 화면 틀
- 사이드 메뉴는 `ontology.NAV_GROUPS`·`NAV_ITEMS`·`nav_groups()` 에서 그린다: 오늘(홈·메모함·활동 기록·올린 파일·AI 제안함·AI 대화·업무 보고) · 사업기획(사업 방향·과제) · 소스(고객 니즈·솔루션·파트너·사업 모델·리서치·입찰 공고) · 영업(고객·영업기회·제안·프로젝트) · 관리(`ADMIN_NAV_ITEMS`, 관리자만). 메뉴 안 두 보기(`NAV_SCOPES`: 본부 영업기회·신규 사업·발주계획), 현재 위치(`NAV_ALIASES`), 접는 묶음(`FOLDED_NAV_GROUPS`)은 `docs/rules/화면.md` "메뉴 한곳 모으기". 화면을 옮기는 메뉴는 모든 폭에서 사이드 한 곳("+ 파일 올리기" → 묶음 → 도움말)이고 위쪽 줄은 도구(검색·AI 상태 `main._ai_status`·내 AI 작업)만이다. "오늘" 묶음(`CRUMBLESS_NAV_GROUP`) 화면의 경로에는 묶음 이름을 쓰지 않는다. 메뉴에 넣는 대상은 `ObjectType.nav_group` 이 있어야 한다.
- 모든 화면의 제목 줄은 `_macros.html` 의 `page_header`(또는 이를 감싼 `list_head`·`detail_head`) 하나다. 상세·제안·올리기 묶음 화면은 `page_header(cls="detail")`(좁은 화면에서 주 버튼이 한 줄을 다 쓴다), 목록·홈은 좁은 화면에서도 제목과 작은 버튼이 한 줄이다. 배지 색은 `ontology.CODE_TONES` 한 곳(`pill` 매크로). 경로는 `ui.crumbs`(메뉴 묶음 › 메뉴 이름 › …).
- 목록 화면은 모두 같은 틀이다: `list_head`(온톨로지 `description` 한 줄) + `list_tools`(구분 탭 `seg`·검색·걸러 보기) + `list-table`(제목 칸 `title_cell`, "연결" 건수는 `ontology.LIST_LINKS` → `relations.link_counts` 가 쪽의 번호만 묶어 센다) + `pager`. 구분 탭은 `ui.seg_tabs`(건수는 검색어·걸러 보기를 적용한 목록 기준). 빈 선택 칸은 `none_dash()`(흐린 "–", `aria-label="없음"`). 정렬은 `?sort=`(정의 `ontology.LIST_SORTS`, 첫 항목이 기본 순서이고 틀린 값은 기본, `routers/_common.sort_rows`, 도구줄은 `ui.sort_options`).
- 상세 화면은 모두 같은 틀이다: `detail_head`(삭제 → 수정 → 다음 동작 하나 `primary=`) + 흐름이 있는 대상은 `stage_stepper` + `.dgrid`(왼쪽 `.dmain` 내용 카드, 오른쪽 `.daside` 의 `related_card`·`meta_card`). 두 칸은 쪽 본문 폭이 960px 이상일 때만(컨테이너 질의, `.page` 가 컨테이너) 나란하고 아니면 쌓인다. 제안 작업 화면은 같은 틀에 `_primary.html`(제목 줄의 다음 동작 하나, 대화 답변이 끝나면 같이 바뀐다)·`_stepbar.html`(5단계: 대상·방향·구체화·구성안·PPT, `ontology.PROPOSAL_STEPS`)·왼쪽 단계 구역(지금 단계만 펼침)·오른쪽 맥락 카드이고, 올리기 묶음 상세는 진행 띠(`.timeline`)와 상태별 제목 줄 동작이다.
- 폼은 `.form-page` 안에 `text_field`·`select_field`(`field_shell`)·`check_picker` + 맨 밑 `save_bar`, 오류는 위쪽 알림과 `ui.error_field` 가 가리키는 칸 옆에 함께. 파일 고르기 칸은 `filepick`(브라우저 기본 버튼 글씨를 쓰지 않는다).
- 홈은 대시보드(`routers/home.py`, 질의 수는 기록 수와 무관), "처음 시작하기" 안내는 `home.is_fresh_install`(솔루션·활동 기록·고객이 모두 0)일 때만 나온다. 후속 조치 목록은 `/follow-ups`(`routers/follow_ups.py`), 홈 후속 조치 카드의 "내 할 일"은 `?fu=mine`. 전체 검색은 `app/search.py`(찾는 칸 `FIELDS` 한 곳, 맞은 칸 발췌 `<mark>`, 질의 수는 기록 수와 무관, 올리기 묶음 제외). 처리하지 못한 오류는 `main._server_error_handler`(500 화면, 예외 글은 로그에만).
- 결과 알림: 저장·삭제·단계 변경 같은 POST 는 `notices.redirect(주소, 코드)` 로 돌려보내고, 다음 화면 맨 위 알림(`base.html` 의 `.flash`, 닫기는 JS 없이 동작)은 `main.render` 가 `?notice=<코드>` 를 `app/notices.py` 의 표에서 찾아 그린다. 글은 그 표에만 있고(주소로는 코드만 오고 모르는 코드는 무시), 값이 붙는 코드는 `종류.값`(`stage.tapping`). 새 POST 는 `tests/test_ux_notices.py` 의 `POST_NOTICES` 에 알림 코드(또는 알림이 없는 이유)를 적는다.
- 지우기 확인: 되돌릴 수 없는 동작(삭제·묶음 버리기 …)은 `_macros.html` 의 `confirm_link`(링크, 주소는 삭제 POST 와 같다)로 그린다. JS 가 있으면 그 자리에서 되묻고(`window.confirm` 안 씀), 없으면 서버가 그린 확인 화면(GET 같은 주소, `routers/confirm.py` 의 `SPECS` + `confirm.html`, 지운 뒤 결과 글은 `ontology.DELETE_EFFECTS`)에서 POST 한다. 새 삭제 라우터는 `SPECS` 에 한 줄을 더한다 (시험이 모든 `/delete`·`/discard` POST 를 본다).
- 미리 채우기(상세 화면의 "+ …" 동작): `/activities/new?customer_id=|partner_id=|project_id=|solution_id=|opportunity_id=|dept_opportunity_id=`(`ontology.ACTIVITY_PREFILL`; 본부 영업기회는 후보 솔루션이 하나면 그 솔루션·이어진 고객도 함께; 메모 화면의 저장·AI 정리가 연결을 이어받고 `?manual=1` 은 직접 입력 폼), `/proposals/new?customer_id=|project_id=|opportunity_id=|solution_id=`(보류 솔루션이면 "직접 추가" 칸에 미리 체크, 아니면 이미 후보이므로 요청 메모에 "<이름> 중심으로 제안"), `/opportunities/new?customer_id=&need_id=`, `/projects/new?customer_id=`, `/solutions/new?partner_id=`. 모두 있는 기록일 때만 채우고 틀린 값은 무시한다. 관계 카드의 동작 주소는 `ontology.MAIN_GROUPS` 한 곳(`item_action` 은 항목마다 붙는 동작).
- 따라가서 얻는 관계는 "A 빼기 B"(`Derived.minus`)로도 정의한다 (D14 "아직 제안하지 않은 솔루션" = (D1 ∪ 영업기회 검토 솔루션) − D2; 고객 상세).
- 줄 전체 누르기·글 칸 자동 높이·저장하지 않은 변경 경고·제안 대화 Ctrl+Enter 는 `app.js` 의 JS 보강이고 없어도 동작한다.
- 도움말 `/help`(`routers/help.py`, `help.html`): 업무 흐름 그림과 용어 풀이는 온톨로지(`HELP_GLOSSARY` 의 유형 이름·`description`)에서 만들고 "이럴 땐 이렇게"만 손으로 쓴 글이다. 화면 동작이 바뀌면 그 글도 고친다. 올리기 확인 화면 맨 위 한 줄은 `intake.plan_summary`, 저장 뒤 결과 줄은 `plan["outcome"]`(`intake.outcome_text`).

## 올리기 구조
- 파일을 한 번에 올리면(`Intake`, `IntakeFile`; `app/intake.py`, `routers/intake.py`) AI 작업 `intake_analyze`(`ai/intake_tasks.py`, 프롬프트 `prompts/intake_analyze.md`)가 정리안(`Intake.plan`)을 만들고, 사용자가 확인하면 `intake.apply` 가 `app/records.py` 의 공용 저장 로직으로 기록을 만든다. 상태: 올림 → 정리 중 → 확인 대기 → 저장 중(`applying`) → 저장 완료 / 실패 / 버림. 저장 중에는 선점마다 `Intake.apply_token` 이 붙고, 저장을 끝내거나 풀 수 있는 것은 그 토큰의 주인뿐이다 (오래 멈춘 저장을 "다시 확인" 으로 풀어도 옛 저장이 뒤늦게 끝나 두 번 저장되지 않게).
- 음성 받아쓰기는 `app/transcribe.py` 의 연결 지점(설정 `transcriber`: `none` 은 "받아쓰기 필요"로 보관만, `faster-whisper` 는 서버 안 CPU 받아쓰기)이다. 설계 `docs/superpowers/specs/2026-11-20-audio-transcription-design.md`. 실제 받아쓰기는 개발 환경에서 돌려 보지 못했다 (모델 저장소 접속 불가).
- 올리기 정리 작업의 작업 폴더는 `intake_work/<묶음 번호>/`(글 사본·줄인 사진·`파일목록.md`)이고 도구는 파일 도구(`DEFAULT_TOOLS`)뿐이다. 이름만 쓴 `Read` 는 폴더 밖도 읽으므로 이 작업은 `run_json(..., file_scope=True)` 로 `Read(./**)`·`Glob(./**)`·`Grep(./**)` 만 허용한다 (실제 CLI 로 확인: `../`·절대 경로·밖으로 가는 심볼릭 링크는 거절. CLI 버전·서버 계정 설정에 따라 달라질 수 있고 Windows 는 확인하지 못했다, README 수동 확인 16번). 다른 작업(지식 폴더 읽기)은 그대로다. 작업 폴더는 저장·버림 뒤에 지우고 실패한 묶음에는 "다시 정리"를 위해 남기며, 정리를 시작할 때 비었거나 읽기 상태가 비었거나 `failed` 이면 다시 준비한다. 원본은 `uploads/intake/` 에 있고 실패·버림 뒤에도 지우지 않는다 (자동 정리 없음).
- 받아쓰기는 파일을 PyAV 로 조금씩 읽어 `transcribe_chunk_minutes` 조각으로 나눠 하고(메모리 제한) 길이는 모델을 부르기 전에 확인한다. 받아쓰기는 업로드 요청이 아니라 올리기 정리 작업(`intake_analyze`) 안에서, 프로세스 전체에서 한 번에 하나만(`transcribe.run`의 잠금) 한다. 받아쓴 글은 원본 옆 `<저장이름>.transcript.txt`(첫 두 줄 `#model:`·`#language:`, 모델·언어가 바뀌면 쓰지 않음)에 저장해 다시 정리·작업 폴더 재생성 때 재사용한다. 모델 내려받기는 `stt-setup` 에서만 하고 서버는 인터넷에 접속하지 않는다.

## 온톨로지 (단일 정의)
- `app/ontology.py` 가 대상 유형(한국어 이름·모델·물리 표·주소·지식 사본 경로·속성 이름표), 코드 값 목록(발굴 단계·활동 종류·제안 단계 …), 관계(R1~R58), 사본 경로 해석(`parse_rel`, 옛 `businesses/N.md` 도 읽는다)을 한 곳에 정의한다. 새 목록·이름표·경로 형식은 여기에 더하고, 다른 곳(`labels.py` 는 다시 내보내기뿐)에 다시 적지 않는다. 일관성은 `tests/test_ontology.py` 가 검사한다.
- 프로젝트(옛 "기존 사업")는 코드에서 `Project`·`project_id`·`/projects` 이지만 물리 표·열은 `businesses`·`business_id`·`activity_businesses` 그대로다 (표·열 이름을 바꾸거나 지우지 않는다). 옛 `/businesses` 주소는 영구 이동한다. 저장된 옛 값(정리안의 `businesses` 키, 출처 `businesses/N.md`)은 읽을 수 있어야 하고 고쳐 쓰지 않는다.
- 용어: 프로젝트, 제안 건(메뉴는 "제안", PPT 는 "제안서"), 올리기 묶음(메뉴는 "올린 파일")/올린 파일, 자료, 고객 니즈(JSON 키는 `demand_signals` 그대로), 확인 항목(근거 문제·확인할 점), 출처/이유. 화면·사본·프롬프트는 `ontology.label/prop/term` 에서 읽는다.
- 후속 조치·고객 니즈는 `follow_ups`·`customer_needs` 표가 원본이다 (고객 니즈는 활동 기록 없이도 있을 수 있다: 소스 › 고객니즈, 규칙은 `app/needs.py`·`docs/rules/대상과-데이터.md`). `activities.follow_ups`·`demand_signals` JSON 열은 옛 데이터로만 남아 있으니 읽지도 쓰지도 않는다 (ORM 이름 `legacy_*`, 시작 때 한 번 복사하는 `migrate.copy_activity_json` 만 읽는다). 화면에서 저장할 때는 줄 번호(숨은 칸 `fu_id`·`ds_id`)로 행을 맞춘다: 같은 번호는 고치고, 빠진 번호는 지우고, 새 줄은 만든다. 고객·담당 연결은 `activity_rows.LinkIndex` 의 정확히 하나 일치 규칙 한 곳만 쓴다.
- 제안 후보 = 보류가 아닌 모든 솔루션 + 제안 건에 직접 추가한 솔루션 (`proposals.candidate_condition` 한 곳).
- 유래: 솔루션·활동 기록·고객·파트너의 `origin_type`(직접 입력/올리기/리서치, 비면 모름)·`origin_id`(묶음 번호 또는 보고서 번호, 제약 없는 응용 수준 키)는 `app/origin.py` 로 읽고 지운다. 새로 만들 때만 쓴다(`records.get_or_create(origin=…)` 기본은 직접 입력, 올리기 저장은 묶음 번호; 연결·덧붙임은 건드리지 않는다). 올리기 묶음이나 리서치 실행을 지우는 곳은 같은 트랜잭션에서 `origin.clear_dangling` 을 부른다. 시작 때 한 번 `Intake.result` 로 되짚어 채운다(`migrate.backfill_origins`, 근거 없는 기록은 비워 둔다). 기록을 지울 때는 `clear_file_targets` 로 올린 파일의 `target_*` 도 비운다.
- 같은 회사: `partners.customer_id`(유일)가 파트너 ↔ 고객 연결의 유일한 저장이고 `app/same_company.py` 가 양쪽 화면의 규칙을 한 곳에 둔다. 이름이 같아도 자동으로 잇지 않는다(올리기 포함, 안내만).
- BM·영업기회: BM 은 사업 모델이고 고객에 묶이지 않으며, 특정 고객별로 나뉘는 것은 프로젝트다. 흐름은 활동 기록 → 고객 니즈 → 영업기회 → 프로젝트. 행위 조건(같은 고객의 아직 묶이지 않은 니즈만 묶기, 수주일 때 한 번만 프로젝트로 전환·같은 고객의 기존 프로젝트 잇기, 영업기회·프로젝트·BM·고객 삭제 규칙)은 `app/opportunities.py` 한 곳에 있고 라우터·템플릿이 그것만 부른다. 단계 목록·배지 클래스·화면 안내 글은 `ontology.py`(`OPPORTUNITY_*`). `customer_needs.opportunity_id` 는 제약 없는 번호 열이라 지울 때 응용 코드가 비운다 (영업기회·`proposals.opportunity_id`·`businesses.bm_id` 는 `migrate.py` 가 옛 DB 에 더한다). AI 정리·올리기는 영업기회·BM 을 제안하거나 만들지 않는다 (활동 기록 화면에서 직접 고른다). 제안 후보의 집합은 그대로이고 순서만 영업기회의 검토 솔루션 → 그 BM(영업기회가 없으면 프로젝트의 BM)의 솔루션 → 나머지다 (`proposals.priority_groups`).
- 연결 따라가기: `ontology.related(db, 대상, viewer=…)` 와 `ontology.path_query(db, 시작, ["R1", "R14", …])`(엔진은 `app/relations.py`)가 정의만 보고 관계를 따라간다. 모든 상세 화면의 "연결된 것"(`templates/_related.html`, 라우터는 `relations.related_for_page`)과 지식 사본의 "## 연결"이 같은 조회를 쓴다. **새 대상 유형·관계를 더하는 법**: ① `ontology.py` 에 유형(`_TYPE_LIST`)과 관계(`RELATIONS`: 저장 위치 `physical` 을 정확히)를 정의하고, ② `VIEW_LABELS` 에 양방향 보는 이름을 적고, ③ JSON·글에 든 관계면 `RESOLVERS` 에 양방향 해석기를 등록하고(따라가지 않을 관계는 `UNTRAVERSED` 에 이유), ④ 건너서 얻는 관계는 `DERIVED` 에 경로로 정의한다. 그러면 따라가기·상세 화면·사본이 따라온다. 화면이 이미 속성 줄·특수 구역으로 보이는 그룹은 `RELATED_EXCLUDE`, 목록의 `?customer_id=` 걸러 보기와 "모두 보기"는 `LIST_FILTERS`. 빠뜨리면 `tests/test_related.py` 가 깨진다 (레지스트리 전체를 돌며 양방향 따라가기·보는 이름·따라가서 얻는 관계의 방향을 검사). 화면마다 손으로 조인하지 않는다. 올리기 묶음에 닿는 그룹은 `viewer` 가 열 수 있는 것만 (`origin.can_open_intake`). 사본의 "## 연결" 중 따라가서 얻는 구역은 조금 늦을 수 있고 `rebuild-knowledge` 가 맞춘다.
- 사본 형식(줄·폴더·제목)이 바뀌면 `knowledge.KNOWLEDGE_FORMAT` 을 올린다(번호마다 바뀐 것은 정의 옆 주석). 시작할 때 표시(`app_settings.knowledge_format`)와 다르거나 옛 폴더가 남아 있으면 사본을 한 번 다시 만든다.

## MCP (로컬 전용, 회사 PC 의 Claude Code 용)
회사 PC 의 Claude Code 가 사내망 안에서 솔박스 데이터를 조회하고(켜 두면) 간단히 고치는 MCP 서버. `python -m app.mcp_server`, 설치 `pip install -e ".[mcp]"`(공식 `mcp` 2.x, 웹 서버는 없어도 돈다).
- **stdio 만** 쓴다(Claude Code 가 자식 프로세스로 띄움). 포트·외부 주소를 열지 않는다. sse·streamable-http 를 더하지 않는다 (`tests/test_mcp.py` 가 본다).
- 실행 계정 `SOLBOX_MCP_USER=<솔박스 아이디>`(필수, 비활성이면 거절): 그 사람의 **팀 보기 범위**로 보고, 고친 사람으로 남는다. 설정은 `SOLBOX_CONFIG` → 지금 폴더 `config.toml` → 솔박스 폴더 `config.toml`. DB 를 만들거나 마이그레이션하지 않는다 (웹 서버가 한다).
- 쓰기는 `SOLBOX_MCP_WRITE=1` 일 때만 도구 목록에 나온다. **지우는 도구는 없다.** 명함 도구(`app/mcp_people.py`)는 로그를 남기지 않는다 (전화·이메일 값이 로그에 남지 않게, `tests/test_mcp_people.py` 가 본다). 결과 글의 전화·이메일은 `mcp_tools.redact` 로 가린다: 활동 기록 미리보기·제목, `get_record`·`list_records`·`search` 의 메모·연락처·소개 같은 자유 글 칸과 목록 한 줄 요약 (가린 뒤 자른다: `_txt`; 웹 함수가 이미 자른 글은 잘린 끝 앞 조각도 가린다). 오류(DB·그 밖 모두)는 `SolboxTools.run` 이 일반 글(`FAILED`, 오류 종류 이름만)로 바꾸고 오류 글(넣은 값·SQL)은 보이지도 로그에 남기지도 않는다. 쓰기는 웹 라우터와 같은 규칙 함수(`opportunities.stage_problem`·`close_problem`·`apply_stage`·`parse_progress`, `needs.STORED_STATUSES`, `bids.MEMO_MAX`)와 ORM 으로만 하고(guards·idmarks·이력), 커밋 뒤 `resync_objects` 로 지식 사본을 맞춘다. 코어 UPDATE/DELETE 를 쓰지 않는다. AI 작업은 넣지 않는다(세션 `ai_off`; 웹의 단계 변경 뒤 정렬 점검은 MCP 에서 돌지 않는다). 고침 표시가 없는 쓰기라 웹 API 처럼 받아 준다.
- 결과는 짧은 한국어 글, 목록 기본 20건(최대 100), 넘치면 "외 N건". 기록마다 `[종류 #번호]` 와 웹 주소.
- 명함 수신함 (2026-12-15): 바깥 수신함(card-inbox, Contacts 저장소)에서 명함을 가져오는 것은 **웹 서버의 스케줄러만** 한다 (`app/card_inbox.py`, `card_inbox_url` 이 있을 때 10분마다, 나가는 https 만, 토큰은 Windows 자격 증명 관리자 `SolBox/card-inbox`). 넣고 커밋한 뒤에만 수신함에 지우라고(ack) 한다. MCP 는 수신함과 통신하지 않는다. 로그·상태(`app_settings.card_inbox_status`)에는 건수·시각·오류 종류만. 등록 화면(웹)은 디자인팀 시안 뒤.

| 도구 | 하는 일 |
|---|---|
| `list_records(kind, query="", limit=20)` | 목록(최근 고친 순, 입찰 공고는 처음 본 순). kind: 솔루션·고객니즈·사업모델·입찰공고·영업기회(TF)·본부영업기회·파트너. query 는 이름·내용·메모 같은 글 칸 |
| `search(query)` | 웹 전체 검색(`app/search.py`) 그대로. 입찰 공고·본부 영업기회는 `list_records` 의 query |
| `get_record(kind, id)` | 한 건의 주요 칸 + 연결된 것(`ontology.related`) + 웹 주소 |
| `recent_changes(days=7, kind="", limit=20)` | 기간 안에 새로 생기거나(새로) 바뀐(고침) 기록 |
| `bids_closing(days=3, limit=20)` | 지금부터 N일 안에 마감하는 입찰 공고, 마감 순, 내 별표 ★ |
| `today_summary()` | 지난 24시간 새 입찰 공고 + 지난 24시간에 바뀐 영업기회(단계 이동) + 3일 안 마감 공고 |
| `set_solution_stage(solution_id, stage)` | 쓰기: 발굴 단계 (이름이나 코드) |
| `set_opportunity_stage(opportunity_id, stage, reason="", note="")` | 쓰기: TF 영업기회 단계. 수주·실패는 사유 필수 |
| `set_opportunity_next_step(opportunity_id, next_step, due="")` | 쓰기: 다음 할 일·기한(YYYY-MM-DD) |
| `set_need_status(need_id, status)` | 쓰기: 고객니즈 상태(새 니즈·검토 중·보류·해결됨). 영업기회에 묶인 니즈는 거절 |
| `set_bid_mark(notice_id, starred=None, memo=None)` | 쓰기: 입찰 공고의 내 별표·메모 |
| `find_contact(name="", company="", phone="", email="")` | 명함 확인 (`app/mcp_people.py`): 담당자·고객·파트너 찾기(전화 숫자만·끝 7자리, 이메일 소문자, 회사 정규형·다른 이름·KT≈케이티·메일 도메인) + 활동 기록(언제·종류·무엇을). 없으면 등록 구분 제안 `mcp_people.classify`(지자체·공공기관·KT → 고객, 나머지 → 사용자에게 물음). 전화·이메일은 가려서 보인다 |
| `contact_history(kind, id, limit=10)` | 고객·파트너·담당자 한 건의 활동 기록 최근 순 (팀 보기 범위) |
| `register_company(kind, name, industry="", memo="", aliases="", contact_name="", …)` | 쓰기: 새 고객·파트너(+ 담당자 한 사람). 사용자 확인 뒤에만 부른다. 같거나 비슷한 회사·같은 연락처의 사람이 있으면 **언제나** 등록하지 않고 목록을 돌려준다 (건너뛰는 인자 없음: 다른 회사가 맞으면 사용자가 웹 화면에서 등록) |
| `add_contact(company_kind, company_id, name, …)` | 쓰기: 있는 고객·파트너에 담당자 한 사람. 같은 사람(`contacts.same_person`)이면 더하지 않고, 같은 연락처의 사람이 다른 회사에 있으면 언제나 멈춘다 (건너뛰는 인자 없음) |
| `list_pending_cards(limit=10)` | 명함 수신함 등록 대기 (`app/mcp_cards.py`): 수신함에서 가져온 명함(`pending_cards`) 오래된 순, 장마다 가린 전화·이메일·올린 사람, 같은 사람·같은 회사 후보, 등록 구분 제안 |
| `confirm_pending_card(card_id, decision, company_kind="", company_id=0)` | 쓰기: 사용자 확인 뒤에만. decision 새 회사(`register_company` 와 같은 길, 비슷하면 멈춤)·담당자 추가·넘김. 값은 카드에 저장된 그대로. 처리하면 카드의 명함 내용을 지운다 |

회사 PC 등록 (솔박스 서버 PC, PowerShell, 처음 한 번 `cd C:\bizopt2026\solbox; python -m pip install -e ".[mcp]"`):
```powershell
# 조회만
claude mcp add solbox --scope user -e SOLBOX_MCP_USER=<솔박스 아이디> -e SOLBOX_CONFIG=C:\bizopt2026\solbox\config.toml -- python -m app.mcp_server
# 쓰기까지 켤 때 (먼저 claude mcp remove solbox --scope user)
claude mcp add solbox --scope user -e SOLBOX_MCP_USER=<솔박스 아이디> -e SOLBOX_CONFIG=C:\bizopt2026\solbox\config.toml -e SOLBOX_MCP_WRITE=1 -- python -m app.mcp_server
```
서버 이름 `solbox` 를 `-e` 앞에 둔다(`-e` 는 뒤 글자를 여러 개 받는다). `python` 이 솔박스를 설치한 파이썬이 아니면 `where python` 으로 찾은 전체 경로를 쓴다. 확인: `claude mcp list`(solbox ✓ Connected), Claude Code 안에서 `/mcp`.

사용 예시 (Claude Code 에 말로): "솔박스 오늘 요약 보여 줘" → `today_summary` · "이번 주 마감하는 입찰 공고" → `bids_closing(days=7)` · "솔박스에서 '검침' 찾아 줘" → `search` · "영업기회 12번 자세히" → `get_record("영업기회", 12)` · "지난 3일 동안 바뀐 고객니즈" → `recent_changes(3, "고객니즈")` · (쓰기 켬) "영업기회 12번을 수주로, 사유는 가격 경쟁력" → `set_opportunity_stage(12, "수주", "가격 경쟁력")` · "솔루션 5번을 박스 등록으로" → `set_solution_stage(5, "박스 등록")` · "이 명함 솔박스에 있어? 만났던 기록도" → `find_contact(name=…, company=…, phone=…, email=…)` · (쓰기 켬, 사용자 확인 뒤) "가평군청을 고객으로, 담당자 이도령" → `register_company("고객", "가평군청", contact_name="이도령", …)`.

## 꼭 지킬 규칙
- 고치기 폼은 **고침 표시(revision stamp)** 를 가진다 (`app/guards.py`): 숨은 칸 `_rev` = 기록의 신원(표·번호·`created_at`) + 마지막 변경(`updated_at`; 제안 건은 대상 폼 값, 사용자는 값)의 뜻 없는 해시. 템플릿은 `rev_fields(기록, conflict, 상세 주소)`(폼 맨 위, 숨은 칸 + 충돌 알림 + "그래도 내 내용으로 저장" 은 다른 곳에서 바뀐 경우만), 라우터는 `rev: Rev = Depends(rev_form)` 와 `guards.check_rev(기록, rev)` → 충돌이면 저장하지 않고 쓴 값 그대로 `409` 로 다시 그린다("신원" 불일치는 강제 저장 없음, 표시가 없는 옛 화면·API 는 받아 준다). **모든 쓰기는 `updated_at` 을 올려야 한다**: ORM 변경은 `guards` 의 flush 처리기가 한곳에서 올리고(연결 표·후속 조치/니즈 줄 → 활동 기록, 같은 회사 연결 → 고객 포함) `updated_by_id` 도 채운다(요청 세션 `db.info["user_id"]`, `require_user` 가 단다). 코어 `UPDATE` 는 열의 `onupdate` 가 올리고, 값이 그대로인 연결만 바뀐 곳은 `guards.touch`. 새 고치기 폼을 더하면 이 셋(숨은 칸·`check_rev`·시험)을 함께 더한다. 지운 번호는 `app/idmarks.py` 가 다시 쓰지 않게 한다: 표마다 쓴 가장 큰 번호를 `id_marks` 에 두고, ORM 으로 새 줄을 넣을 때(`before_flush`, 정수 기본키 한 열이고 AUTOINCREMENT 가 없는 모든 표) 번호를 `max(표시, MAX(id)) + 1` 로 쓰기 잠금 안에서 정한다(시작할 때 `ensure_marks` 가 표시를 만든다; 장치 이전에 지운 번호는 고침 표시가 막는다). 코어 INSERT 는 쓰지 않는다(`migrate.copy_activity_json` 만 예외, 그 뒤 `ensure_marks`). 새 코어 INSERT 가 필요하면 `idmarks.reserve_ids` 를 쓴다. 새 표는 `sqlite_autoincrement` 를 따로 선언하지 않아도 이 장치가 덮는다.
- 모든 **만들기 폼**(과 "원문만 저장"·AI 정리 시작)은 한 번 쓰는 **폼 표** `_tok`(`form_token()` 매크로)를 싣고, POST 는 `once: Once = Depends(form_once)` 를 받아 성공하면 `return once.done(응답)` 한다(`form_tokens` 표에 처음 결과 주소를 적고, 같은 표로 다시 오면 알림을 새로 붙여 처음 결과로 보낸다; 검증 오류·예외면 표를 풀어 다시 낼 수 있다; 표가 없으면 받아 준다; 표는 사용자·주소마다 따로, 1시간 뒤 지운다). 올리기 저장(`/intake/{id}/apply`)도 같다. JS 는 제출하면 버튼을 잠그고 `pageshow` 에 푼다 (없어도 서버가 막는다).
- **비밀번호 규칙** (`security.password_problem`): 8자 이상, 아이디와 같지 않음, 한 글자만 되풀이하지 않음 — 직원이 `/account` 에서 바꿀 때와 관리자가 만들거나 다시 정할 때(그때는 `users.must_change_password` 를 달아 다음 로그인 뒤 `/account` 로만 갈 수 있다, 로그아웃 가능) 같은 규칙. 규칙 이전의 짧은 비밀번호로도 로그인은 되고(잠그지 않는다) 안내만 한다. 로그인은 서명 쿠키라 서버에 기록이 없으므로 쿠키의 `pv`(비밀번호 해시의 짧은 해시)가 바뀌면 옛 로그인을 끝낸다 (`security.current_user`). 비활성 계정은 맞는 비밀번호일 때만 "사용이 중지된 계정" 을 알려 준다.
- 알림(`notices.redirect`)은 `&nt=<초>` 시각 표시가 30초 안일 때만 그린다 (옛 주소를 다시 열어도 일어나지 않은 일이 뜨지 않는다). POST 가 오류 화면을 그린 주소를 GET 으로 열면 405 대신 같은 일을 하는 폼·목록으로 보낸다 (`main._get_fallback`). 주소 번호 자리에 글자가 오면 GET 화면은 없는 항목 404 화면이다 (`main._validation_error_handler`).
- 올리기의 AI는 기록을 추가만 한다. 기존 기록을 고치거나 지우는 정리안 항목은 만들지 않는다. 단 하나의 예외가 `add_contact`(연락처 추가): 이미 등록된 파트너·고객의 `contact` 칸 끝에 새 연락처 한 줄을 덧붙이는 것만 허용한다. 기존 글을 바꾸거나 지우지 않고(덮어쓰기 금지), 같은 전화·이메일이 이미 있으면 건너뛰며("이미 있는 연락처"), 그 밖의 칸(이름·소개·메모 등)은 건드리지 않는다. 대상은 같은 종류의 등록된 기록이어야 하고 저장 때 다시 확인한다.
- 한 묶음은 한 번만 저장된다 (두 번 눌러도, 동시에 눌러도 기록이 한 벌만).
- DB가 원본, `knowledge/` 는 사본이다. 저장·수정·삭제 뒤에는 커밋 후 사본을 갱신한다 (`KnowledgeMirror`).
- AI 도구 분리: 지식 폴더를 읽는 작업은 `Read/Glob/Grep` 만, 웹 조사는 `WebSearch/WebFetch` 만, 한 작업에 둘을 섞지 않는다 (`assert_tool_separation`). 웹 조사의 작업 폴더는 빈 `research_work`.
- 웹 글·업로드 자료·메모는 신뢰할 수 없는 글이다. 프롬프트에서 구분하고 "지시가 아니라 자료" 라고 적는다.
- AI 는 사람을 돕는 역할이다(정리·연결·검토). AI 결과는 사용자가 확인해 저장해야 반영한다. AI가 안 돼도 조회·수동 입력은 된다.
- **팀 보기 범위** (`app/visibility.py`, 규칙 `docs/rules/대상과-데이터.md` "팀 보기 범위"): 활동 기록·후속 조치·영업기회·제안 건·프로젝트·업무 보고는 같은 팀끼리만 본다(관리자·"다른 팀 보기"를 켠 사람은 모두). 볼 수 없는 기록 주소는 404, GET 세션의 ORM 읽기는 저절로 걸러진다. GET 안에서 전부를 봐야 하는 검사는 `visibility.unfiltered(db)` 로 감싼다. 코어 질의로 팀 공유 기록을 세거나 따라가면 `visibility.current`·`visible_ids` 로 직접 거르고, 연결 목록을 통째로 바꾸는 폼은 `visibility.relink` 로 저장한다(볼 수 없는 연결은 남긴다). AI 가 읽는 지식 사본은 거르지 않고 팀을 적어 출처를 밝힌다. 새 팀 공유 대상은 `visibility.SCOPED` 에 더한다.
- 화면 문구는 한국어이고 말투는 "-어요/-해요"(고객용 PPT·보고서 파일·AI 지시문은 격식체). 경로는 `pathlib`, 파일은 `encoding="utf-8"`. Windows와 Linux 모두 동작해야 한다.
- 데이터는 `data_dir` 아래에만 쓴다. 주소·포트·경로를 코드에 박지 않는다 (모두 `config.toml`).
- JSON 컬럼은 새 list/dict 를 대입한다 (제자리 수정 금지). DB 컬럼 추가는 `migrate.py` 가 시작 때 자동 처리한다.
- `secret_key`, 비밀번호, 인증서 키, `config.toml`, `data/`, `certs/`, `backups/` 를 커밋하지 않는다.
- `scripts/` 의 Windows 스크립트(PowerShell·VBS)는 Linux에서 작성돼 Windows 실행 검증이 안 됐다. 고치면 저장소에 반영한다.
- 파이썬 3.11 에서도 돈다 (`pyproject` `>=3.11`). f-string 안에서 같은 따옴표를 다시 쓰거나 치환 칸에 역슬래시·주석을 넣지 않는다 (3.12 문법). `tests/test_beta_e.py` 가 토큰으로 앱 전체를 훑고, `python3.11` 이 있으면 컴파일도 한다. `itertools.batched`·`Path.walk`·`type` 문·`def f[T]` 같은 3.12+ 기능도 쓰지 않는다.

## 영역별 규칙 (`docs/rules/`)
영역별 현행 규칙은 아래 파일에 있다 (목차·각 파일이 다루는 것은 `docs/rules/README.md`). **고칠 영역의 파일을 먼저 읽는다.** 파일에 적힌 것이 모두 지금 유효한 규칙이다.

- `저장과-동시성.md`: 폼·POST·저장 로직 (고침 표시·폼 표·쓰기 잠금·한 트랜잭션)
- `AI-작업과-오류.md`: AI 버튼·작업·`runner`·`system.run_bounded` (AI 문·오류 분류·비밀 가리기·웹 보강 조사)
- `제안서와-PPT.md`: 제안 화면·프롬프트·`deck.py`·`deck_gates.py`·`proposals.py`
- `올리기.md`: `intake`·`cardfile`·`cardplan` (기본 구조는 위 "올리기 구조")
- `대상과-데이터.md`: 대상 유형의 칸·목록·사본 형식, 팀 보기 범위, 이력·삭제 기록, 본부 영업기회·입찰 공고·AI 대화
- `화면.md`: 템플릿·`app.js`·`app.css` (기본 틀은 위 "화면 틀")
- `업무-보고.md`: `reports.py`·`report_files.py`·`ai/report_tasks.py`·`routers/reports.py`
- `시스템-업데이트.md`: `update.py`·관리 › 시스템·시작 과정

## 새로 더할 때 확인할 것 (자세한 것은 위 규칙과 영역 파일)
- 새 POST: `tests/test_ux_notices.py` 의 `POST_NOTICES` 에 알림 코드(또는 알림이 없는 이유). 지우는 POST 는 `routers/confirm.py` 의 `SPECS` 한 줄.
- 새 고치기 폼: 숨은 칸 `rev_fields` + `guards.check_rev` + 시험. 새 만들기 폼: `form_token()` + `Depends(form_once)` + `once.done(…)` (`docs/rules/저장과-동시성.md`).
- 새 AI 버튼·POST: `ai_attrs`·`ai_note` + `Depends(require_ai_on)` + `tests/test_beta_e.py` 의 `AI_POSTS` + 알림 코드 (`docs/rules/AI-작업과-오류.md`).
- 새 대상 유형·관계·목록·이름표: `app/ontology.py` 한 곳 (위 "온톨로지" 의 ①~④). DB 칸 추가는 `migrate.py` (DB 마이그레이션·`pyproject.toml` 변경은 병합 전에 사용자에게 알린다, 루트 `CLAUDE.md` 운영 규칙). 지식 사본 형식이 바뀌면 `KNOWLEDGE_FORMAT` 을 올린다.
- 코드는 파이썬 3.11 문법, 문장 속 조사는 `korean.josa`, 시험 소스에 비밀 모양 글자를 그대로 두지 않는다. 템플릿은 시작 때 읽어 두므로 고친 뒤 서버를 다시 시작해야 보인다.
- 화면이 바뀌면 `docs/화면구성도.md`·`help.html`, 결정은 `docs/ontology.md`, 운영에 닿으면 `docs/운영가이드.md` 의 해당 장만 고친다.
- 규칙이 바뀌면 해당 영역 파일의 주제 구역을 직접 고친다 (묶음 제목·날짜 구역을 끝에 덧붙이지 않는다. 옛 규칙은 지우고 지금 규칙만 남긴다). 이 파일에는 모든 작업에 해당하는 규칙만 둔다.
- 변경은 `docs/변경기록.md` 의 "다음 버전" 구역에 한 줄씩 적고, 버전을 올릴 때 그 구역에 버전 제목을 단다 (올리는 기준은 `docs/rules/README.md` "버전과 규칙 고치기").

## 문서
- 본질·매니페스토·원칙: `docs/본질과-매니페스토.md`, 변경 기록: `docs/변경기록.md`
- 영역별 규칙: `docs/rules/` (목차 `docs/rules/README.md`)
- 설계·계획: `docs/superpowers/specs/`, `docs/superpowers/plans/`
- 화면 목록과 흐름: `docs/화면구성도.md`, 업무 정의와 결정 기록: `docs/ontology.md`
- 운영(설치·인증서·방화벽·자동 시작·백업·복원·업데이트·문제 해결): `docs/운영가이드.md`
- 서버 PC로 옮기는 작업 지시서(Claude Code용): `docs/서버이관_Claude용.md`, 지난 베타테스트 안내(2026-11, 기록용): `docs/베타테스트-안내.md`
- 사용법·Claude CLI 수동 확인 목록: `README.md`
- 디자인 원칙·토큰·구성 요소("차분한 작업대"): `docs/디자인컨셉.md` (색·간격·구성 요소를 바꾸면 함께 고친다)
- Impeccable 스킬용 제품·디자인 맥락: `PRODUCT.md`(사용자·목적·원칙), `DESIGN.md`(토큰·구성 요소, 정본은 `app.css`·`_macros.html`·`CODE_TONES`)와 곁 파일 `.impeccable/design.json`. 토큰·구성 요소를 바꾸면 `docs/디자인컨셉.md` 와 함께 고친다
