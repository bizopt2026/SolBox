# AI-AGENTS — 솔박스

> **언어 표준:** 새 앱·새 기능은 회사 표준 언어([`ARCHITECTURE.md`](ARCHITECTURE.md) 첫 줄)로만 만들어요. 다른 언어·프레임워크는 실장님 확인 뒤에 써요. 솔박스에 붙는 기능은 지금처럼 Python 이에요.

AI 코딩 에이전트(Claude Code 등)가 이 저장소에서 솔박스를 고칠 때 따르는 원본 규칙이에요. 저장소에 앱이 솔박스 하나라서 이 파일이 저장소 전체의 원본이고, 루트 `CLAUDE.md`와 `solbox/CLAUDE.md`가 모두 이 파일을 불러와요. 규칙이 겹치면 `AI-AGENTS.md`가 `CLAUDE.md`보다 먼저예요.

- 이 저장소에서 솔박스는 `solbox/` 폴더예요. 아래 경로와 명령은 모두 `solbox/` 기준이고, 명령은 `solbox/` 안에서 실행해요.
- **문서 체계:** 본질·원칙 [`docs/본질과-매니페스토.md`](docs/본질과-매니페스토.md)(판단이 갈리면 먼저 읽어요) → 모든 작업에 해당하는 규칙 이 파일 → 영역별 현행 규칙 [`docs/rules/*.md`](docs/rules/README.md)(목차·버전 규칙 `docs/rules/README.md`) → 변경 [`docs/변경기록.md`](docs/변경기록.md). 아래 규칙과 영역 파일은 본질 문서의 원칙을 코드로 지키는 방법이에요.
- 다른 문서가 `CLAUDE.md` 의 "꼭 지킬 규칙"·"화면 틀"·"올리기 구조"·"온톨로지"·"BM·영업기회"·"영역별 규칙"을 가리키면, 2026-12-13부터는 이 파일의 같은 이름 구역을 뜻해요(그 구역들을 `solbox/CLAUDE.md`에서 이 파일로 옮겼어요).

## 1. 프로젝트 개요

- 솔박스는 사내 한국어 웹 앱이에요. 솔루션 발굴(접수→태핑→수요조사→제안 준비됨), 고객·파트너·프로젝트·활동 기록, 고객 니즈 → 영업기회 → 제안 → 프로젝트, AI 제안서(PPT), 주간 웹 리서치, 입찰 공고, 팀 업무 보고를 한곳에서 다뤄요.
- FastAPI + SQLAlchemy 2 + SQLite + Jinja2/HTMX 예요. AI 는 Claude CLI(`claude -p`)를 불러요.
- 버전은 `pyproject.toml` 의 `version`(지금 1.0.0)이고, 관리 › 시스템과 `/healthz` 에 보여요.
- 회사 PC 한 대가 저장소 `main` 을 pull 만 해서 운영해요(sparse-checkout: `solbox/` + 루트 파일). 그래서 `main` 이 곧 운영 배포예요(6번).

## 2. 관련 문서

| 문서 | 내용 |
| --- | --- |
| [`PRODUCT-REQUIREMENTS.md`](PRODUCT-REQUIREMENTS.md) | 목적, 사용자와 필요, 기능 요구사항(FR 번호), 품질 조건 |
| [`DESIGN-SYSTEM.md`](DESIGN-SYSTEM.md) | 색 변수, 글꼴, 간격, UI 부품, 화면 규칙 (화면 값의 원본) |
| [`ARCHITECTURE.md`](ARCHITECTURE.md) | 파일과 모듈, 기술, 구성요소 연결, 저장 데이터, 바깥과 닿는 곳 |
| [`CLAUDE.md`](CLAUDE.md) | Claude Code 에만 해당하는 것 (스킬, 솔박스 명령줄(명함 확인·질문 리서치), Claude CLI 호출 메모) |
| [`docs/본질과-매니페스토.md`](docs/본질과-매니페스토.md) | 본질·매니페스토·원칙 (판단이 갈리면 먼저) |
| [`docs/rules/`](docs/rules/README.md) | 영역별 현행 규칙 (목차 `docs/rules/README.md`) |
| [`docs/변경기록.md`](docs/변경기록.md) | 변경 기록 |
| [`docs/화면구성도.md`](docs/화면구성도.md) | 화면 목록과 흐름 |
| [`docs/ontology.md`](docs/ontology.md) | 업무 정의와 결정 기록 |
| [`docs/디자인컨셉.md`](docs/디자인컨셉.md) | 디자인 원칙·토큰·구성 요소("차분한 작업대"). 색·간격·구성 요소를 바꾸면 함께 고쳐요 |
| [`docs/운영가이드.md`](docs/운영가이드.md) | 운영(설치·인증서·방화벽·자동 시작·백업·복원·업데이트·문제 해결) |
| `docs/superpowers/specs/`, `docs/superpowers/plans/` | 설계·계획 |
| [`docs/서버이관_Claude용.md`](docs/서버이관_Claude용.md) | 서버 PC로 옮기는 작업 지시서(Claude Code용) |
| [`docs/베타테스트-안내.md`](docs/베타테스트-안내.md) | 지난 베타테스트 안내(2026-11, 기록용) |
| [`README.md`](README.md) | 사용법·Claude CLI 수동 확인 목록 |
| [`PRODUCT.md`](PRODUCT.md), [`DESIGN.md`](DESIGN.md), `.impeccable/design.json` | 디자인 도구 impeccable 이 읽는 제품·디자인 맥락(`PRODUCT.md` 사용자·목적·원칙, `DESIGN.md` 토큰·구성 요소, 정본은 `app.css`·`_macros.html`·`CODE_TONES`). 지우거나 이름을 바꾸지 않아요 |

요구사항·디자인·구조 내용은 이 파일에 옮겨 적지 않고 위 문서를 봐요.

## 3. 명령

모두 `solbox/` 안에서 실행해요.

| 할 일 | 명령 |
| --- | --- |
| 빌드 | 없음 (파이썬 패키지를 `pip install -e` 로 설치해서 그대로 돌려요) |
| 설치 | `pip install -e ".[dev]"` |
| 받아쓰기 설치 (선택) | `pip install -e ".[stt]"` |
| 명령줄 | `python -m app.cli <명령>` (관리 명령, 명함 확인 `contact-find`·질문 리서치 의뢰 `research-ask`·명함 수신함 등록 대기 `card-pending`·`card-done`, 7번 "명령줄") |
| 설정 | `config.example.toml` → `config.toml` (저장소에 올리지 않아요) |
| 실행 | `python -m app` (운영은 `scripts/run_server.ps1`, 끄기·켜기는 6번 9) |
| 점검 | `python -m app.cli check` |
| 인증서 | `python -m app.cli make-cert --host <주소>` |
| 전체 시험 (병합 전) | `python -m pytest -q -W error -n auto` |
| 고친 영역만 시험 (개발 중) | `python -m pytest -q -W error -x tests/test_<영역>*.py` (`-x` 첫 실패에서 멈춤, `--lf` 지난번 실패만) |
| 느린 시험 빼기 (개발 중) | 위 명령에 `-m "not slow"` |
| 명령줄 | `create-admin`, `rebuild-knowledge`, `backup`, `backup --verify <폴더>`, `make-cert`, `check`, `stt-setup`(받아쓰기 모델 받기, 인터넷 필요), `stt-test <음성 파일>` (`python -m app.cli <명령>`) |

- **회사 PC(Windows)에서는 `python` 대신 `.venv\Scripts\python.exe` 로 실행해요** (예: `.venv\Scripts\python.exe -m app.cli check`). 그냥 `python` 은 Windows 스토어의 빈 바로가기라 솔박스가 돌지 않아요.
- 전체 시험은 병렬 실행(`pytest-xdist`)이고 약 6,700개, 4코어에서 약 10분이에요. 병합 전에는 이 전체 명령을 돌려요.
- GitHub Actions(`.github/workflows/solbox-tests.yml`)도 파이썬 3.11 로 같은 명령을 돌려요. `solbox/**` 나 그 워크플로 파일이 바뀐 push·PR 에서만 돌아요. 그래서 `solbox/` 안의 문서만 바꿔도 돌고, 루트 파일(`CLAUDE.md`·`README.md`)만 바꾸면 돌지 않아요.
- 느린 시험(`@pytest.mark.slow`: 성능·시간 제한·경합, 한 개에 몇 초 이상)은 개발 중에 뺄 수 있어요. 새 시험이 몇 초 이상 걸리면 `slow` 를 달아요.
- 시험에서는 `tests/conftest.py` 의 `_fast_password_hash` 가 argon2 를 가장 가벼운 값으로 바꿔요(운영 코드는 그대로). 시험끼리는 `tmp_path` 로 데이터 폴더가 따로라 병렬로 돌아도 돼요. 새 시험도 저장소·전역 경로에 쓰지 말고 `tmp_path`·`settings` 를 써요.
- 시험 파일의 `TODAY = date.today()` 는 전체 시험이 자정(클라우드는 한국 오전 9시)을 넘기면 `tests/new_day.py` 가 새 날로 다시 정해요. 화면의 날짜를 견줄 때는 글을 적어 두지 말고 `ui.short_date(날짜, TODAY)` 로 만들어요.
- Actions 의 `scripts-windows` 작업은 PowerShell 스크립트(`run_server.ps1`·`server_control.ps1` 등)를 회사 PC 와 같은 Windows PowerShell 5.1 로 `tests/windows/scripts_smoke.ps1` 에서 돌려 봐요. 스크립트를 고치면 이 시험도 맞춰요.
- 경고도 오류예요. 실제 `claude` 는 시험에서 부르지 않아요(가짜 CLI `tests/fake_claude.py`). starlette 의 "httpx2 를 설치하라" TestClient 경고(`StarletteDeprecationWarning`)만 `tests/conftest.py` 맨 위에서 종류·문구를 지정해 넘겨요(pyproject 의 `filterwarnings` 는 `-W error` 에 밀려요).

## 4. 코딩 기준

### 꼭 지킬 규칙

- 고치기 폼은 **고침 표시(revision stamp)** 를 가져요 (`app/guards.py`): 숨은 칸 `_rev` = 기록의 신원(표·번호·`created_at`) + 마지막 변경(`updated_at`; 제안 건은 대상 폼 값, 사용자는 값)의 뜻 없는 해시예요. 템플릿은 `rev_fields(기록, conflict, 상세 주소)`(폼 맨 위, 숨은 칸 + 충돌 알림 + "그래도 내 내용으로 저장" 은 다른 곳에서 바뀐 경우만), 라우터는 `rev: Rev = Depends(rev_form)` 와 `guards.check_rev(기록, rev)` → 충돌이면 저장하지 않고 쓴 값 그대로 `409` 로 다시 그려요("신원" 불일치는 강제 저장 없음, 표시가 없는 옛 화면·API 는 받아 줘요). **모든 쓰기는 `updated_at` 을 올려야 해요**: ORM 변경은 `guards` 의 flush 처리기가 한곳에서 올리고(연결 표·후속 조치/니즈 줄 → 활동 기록, 같은 회사 연결 → 고객 포함) `updated_by_id` 도 채워요(요청 세션 `db.info["user_id"]`, `require_user` 가 달아요). 코어 `UPDATE` 는 열의 `onupdate` 가 올리고, 값이 그대로인 연결만 바뀐 곳은 `guards.touch` 를 써요. 새 고치기 폼을 더하면 이 셋(숨은 칸·`check_rev`·시험)을 함께 더해요. 지운 번호는 `app/idmarks.py` 가 다시 쓰지 않게 해요: 표마다 쓴 가장 큰 번호를 `id_marks` 에 두고, ORM 으로 새 줄을 넣을 때(`before_flush`, 정수 기본키 한 열이고 AUTOINCREMENT 가 없는 모든 표) 번호를 `max(표시, MAX(id)) + 1` 로 쓰기 잠금 안에서 정해요(시작할 때 `ensure_marks` 가 표시를 만들어요; 장치 이전에 지운 번호는 고침 표시가 막아요). 코어 INSERT 는 쓰지 않아요(`migrate.copy_activity_json` 만 예외, 그 뒤 `ensure_marks`). 새 코어 INSERT 가 필요하면 `idmarks.reserve_ids` 를 써요. 새 표는 `sqlite_autoincrement` 를 따로 선언하지 않아도 이 장치가 덮어요.
- 단계 버튼처럼 칸 하나를 바로 바꾸는 폼은 화면이 본 값을 숨은 칸 `seen` 으로 보내고 `guards.stage_moved` 로 봐요. 다음 할 일 띠를 쓰는 화면은 `ns_stage` 를 정해요. 연결을 푸는 되돌리기는 이력에서 내가 마지막으로 이은 것인지 확인해요 (`link_history.last_change`).
- 모든 **만들기 폼**(과 "정리하지 않고 저장"·AI 정리 시작)은 한 번 쓰는 **폼 표** `_tok`(`form_token()` 매크로)를 싣고, POST 는 `once: Once = Depends(form_once)` 를 받아 성공하면 `return once.done(응답)` 해요(`form_tokens` 표에 처음 결과 주소를 적고, 같은 표로 다시 오면 알림을 새로 붙여 처음 결과로 보내요; 검증 오류·예외면 표를 풀어 다시 낼 수 있어요; 표가 없으면 받아 줘요; 표는 사용자·주소마다 따로, 1시간 뒤 지워요). 올리기 저장(`/intake/{id}/apply`)도 같아요. JS 는 제출하면 버튼을 잠그고 `pageshow` 에 풀어요(없어도 서버가 막아요).
- **비밀번호 규칙** (`security.password_problem`): 8자 이상, 아이디와 같지 않음, 한 글자만 되풀이하지 않음 — 직원이 `/account` 에서 바꿀 때와 관리자가 만들거나 다시 정할 때(그때는 `users.must_change_password` 를 달아 다음 로그인 뒤 `/account` 로만 갈 수 있어요, 로그아웃 가능) 같은 규칙이에요. 규칙 이전의 짧은 비밀번호로도 로그인은 되고(잠그지 않아요) 안내만 해요. 로그인은 서명 쿠키라 서버에 기록이 없으므로 쿠키의 `pv`(비밀번호 해시의 짧은 해시)가 바뀌면 옛 로그인을 끝내요(`security.current_user`). 비활성 계정은 맞는 비밀번호일 때만 "사용이 중지된 계정" 을 알려 줘요. 비밀번호를 쓰는 곳은 `thingz.forget_key` 도 같은 저장에서 불러요. 새 주소는 `require_user` 를 써요: `current_user` 만 쓰거나 로그인 없이 열면 `tests/test_key_rules.py` 의 목록에 까닭과 함께 적어요.
- 알림(`notices.redirect`)은 `&nt=<초>` 시각 표시가 30초 안일 때만 그려요(옛 주소를 다시 열어도 일어나지 않은 일이 뜨지 않아요). POST 가 오류 화면을 그린 주소를 GET 으로 열면 405 대신 같은 일을 하는 폼·목록으로 보내요(`main._get_fallback`). 주소 번호 자리에 글자가 오면 GET 화면은 없는 항목 404 화면이에요(`main._validation_error_handler`).
- 운영 경고 줄(관리자 홈·관리 화면)은 `app/ops_warnings.py` 한 곳에서 만들어요(백업 36시간·일일 작업 실패·남은 원본·입찰 공고 24시간). 새 자동 작업을 더하면 실패가 이 줄에 보이게 같이 더해요. 결과 알림과 달리 닫기 없이 원인이 풀리면 사라져요.
- 올리기의 AI는 기록을 추가만 해요. 기존 기록을 고치거나 지우는 정리안 항목은 만들지 않아요. 단 하나의 예외가 `add_contact`(연락처 추가)예요: 이미 등록된 파트너·고객의 `contact` 칸 끝에 새 연락처 한 줄을 덧붙이는 것만 허용해요. 기존 글을 바꾸거나 지우지 않고(덮어쓰기 금지), 같은 전화·이메일이 이미 있으면 건너뛰며("이미 있는 연락처"), 그 밖의 칸(이름·소개·메모 등)은 건드리지 않아요. 대상은 같은 종류의 등록된 기록이어야 하고 저장 때 다시 확인해요.
- 한 묶음은 한 번만 저장돼요(두 번 눌러도, 동시에 눌러도 기록이 한 벌만).
- 고객·파트너를 이름으로 찾거나 새로 만들 때는 `ai.tasks.name_key(이름, 모델)`(언급 종류로는 `rel_key`)로 견줘요: ㈜·(주)·주식회사·공백·기호·대소문자를 무시해요. `normalize_name(이름)` 만 쓰면 "㈜한빛"이 새 고객이 돼요.
- 메모의 고객 이름을 잇는 화면·저장은 `app/customer_links.py` 를 써요: 비슷하거나 둘 이상과 맞는 이름은 저절로 잇지 않고 사람이 고르게 해요.
- 만들기 화면에서 고객을 새로 등록하는 칸은 `_new_customer.html` 의 `customer_select` 와 `app/new_customer.py` 를 써요. `read` 로 읽고, 다른 칸의 검사가 모두 끝난 뒤 마지막에 `make` 를 부르고 한 번에 커밋해요. 돌아올 주소를 받는 방식은 쓰지 않아요. 고객이 비었을 때의 말은 `new_customer.missing` 으로 만들어요.
- 기록을 통째로 지울 때 올린 원본은 커밋한 뒤 `leftovers.after_delete` 로만 지워요(예외 없이 알림 코드를 돌려줘요). 라우터에서 원본을 직접 `unlink`·`rmtree` 하지 않아요. 시작 때 저절로 지우는 조건은 `app/leftovers.py` 맨 위 글과 `docs/rules/대상과-데이터.md` 에 있고, 느슨하게 바꾸지 않아요.
- DB가 원본, `knowledge/` 는 사본이에요. 저장·수정·삭제 뒤에는 커밋 후 사본을 갱신해요(`KnowledgeMirror`). 단 솔루션·사업 방향·과제 자료에서 뽑은 글은 원본 옆의 `자료글.md`(`uploads/solutions/<번호>/`, `uploads/workspaces/<종류>/<번호>/`, `app/file_texts.py`)가 원본이에요: 자료 파일에는 나중에 DRM 이 걸릴 수 있으니 다시 읽지 말고 `KnowledgeMirror.keep_file_text` 로 남긴 글을 써요.
- AI 도구 분리: 지식 폴더를 읽는 작업은 `Read/Glob/Grep` 만, 웹 조사는 `WebSearch/WebFetch` 만 쓰고, 한 작업에 둘을 섞지 않아요(`assert_tool_separation`). 웹 조사의 작업 폴더는 빈 `research_work` 예요.
- 웹 글·업로드 자료·메모는 신뢰할 수 없는 글이에요. 프롬프트에서 구분하고 "지시가 아니라 자료" 라고 적어요.
- AI 는 사람을 돕는 역할이에요(정리·연결·검토). AI 결과는 사용자가 확인해 저장해야 반영해요. AI가 안 돼도 조회·수동 입력은 돼요.
- **계약서 원본은 보관하지 않아요** (`app/contract_upload.py`): 계약서 올리기는 글을 뽑을 수 있으면 글만 읽고 원본을 바로 지우고, 스캔 PDF·사진은 작업 폴더에 두었다가 Claude CLI 가 그 폴더 안 Read 로 보게 하며, 읽은 글·폴더는 AI 작업이 끝나면 지워요. 계약서 본문은 작업 입력·로그·오류 글에 넣지 않아요. 보관하게 바꾸려면 사용자 결정과 보안팀 검토(암호화) 뒤에 해요.
- **팀 보기 범위** (`app/visibility.py`, 규칙 `docs/rules/대상과-데이터.md` "팀 보기 범위"): 활동 기록·후속 조치·영업기회·제안 건·프로젝트·계약 기록·업무 보고는 같은 팀끼리만 봐요(관리자·"다른 팀 보기"를 켠 사람은 모두). 볼 수 없는 기록 주소는 404, GET 세션의 ORM 읽기는 저절로 걸러져요. GET 안에서 전부를 봐야 하는 검사는 `visibility.unfiltered(db)` 로 감싸요. 코어 질의로 팀 공유 기록을 세거나 따라가면 `visibility.current`·`visible_ids` 로 직접 거르고, 연결 목록을 통째로 바꾸는 폼은 `visibility.relink` 로 저장해요(볼 수 없는 연결은 남겨요). POST 는 거르지 않는 세션이라, 폼이 보낸 번호 하나를 잇는 칸은 `visibility.sees`, 목록의 일괄 처리는 `visibility.visible_rows` 로 걸러요(다른 팀 기록을 번호로 바꾸지 못하게). `render` 를 부르는 함수에는 `@redraws`(`app/redraw.py`)를 달아요: POST 가 다시 그리는 화면도 GET 과 같은 범위로 그려요(GET 전용 주소의 함수는 안 달아도 돼요). AI 가 읽는 지식 사본은 거르지 않고 팀을 적어 출처를 밝혀요. 새 팀 공유 대상은 `visibility.SCOPED` 에 더해요. 상대를 번호로 적는 이력은 `visibility.history_hidden` 으로 가린 뒤에 줄을 세요.
- **팀 대화** (`app/team_chat.py`, 규칙 `docs/rules/대상과-데이터.md` "팀 대화"): 관리자도 자기 팀 것만 봐요. 그래서 `SCOPED` 가 아니라 `visibility.chat_visible` 을 따로 거치고 `unfiltered` 로도 풀리지 않아요. 팀 대화 표(`TeamChat*`)는 `team_chat.py`·`visibility.py` 밖에서 읽지 않아요: 예약 작업·AI 작업 세션은 거르지 않으므로 다른 팀 글이 새요(`tests/test_team_chat.py` 가 봐요). 대화 글을 지식 사본·검색·로그·삭제 기록에 넣지 않아요.
- **팀 대화에서 나온 일** (`activities.from_team_chat` 표시가 있는 활동 기록과 그 후속 조치): 모든 세션의 읽기에서 기본으로 빠지고, 사람이 달린 요청에서만 자기 팀 것이 보여요(`visibility._scope_chat_work`). AI·예약 작업은 저절로 읽지 못해요. 요청 안에서 AI 가 읽을 글이나 밖으로 나가는 글을 만들 때는 `visibility.without_chat_work` 로 감싸고, 이미 읽어 둔 연결은 `is_chat_work` 로 걸러요. 전부를 옮겨야 하는 합치기만 `all_chat_work` 를 써요. `activities`·`follow_ups` 를 코어 질의로 셀 때는 이 조건이 걸리지 않으니 `loadable_ids` 로 걸러요. 이 조건 안의 질의는 모델이 아니라 표(`Activity.__table__`)로 써요: 모델로 쓰면 안쪽에도 조건이 걸려 숨길 것을 찾지 못해요.
- **소속 팀 바꾸기**: `users.team_id` 는 ORM 으로만 바꿔요. `teams.record_changes` 가 flush 때 바꾼 사람·대상·때·앞뒤 팀을 `user_team_changes` 에 남기는데, 코어 `update(User)` 는 빠져요.
- 화면 문구는 한국어이고 말투는 "-어요/-해요"예요(고객용 PPT·보고서 파일·AI 지시문은 격식체). 경로는 `pathlib`, 파일은 `encoding="utf-8"`. Windows와 Linux 모두 동작해야 해요.
- 데이터는 `data_dir` 아래에만 써요. 주소·포트·경로를 코드에 박지 않아요(모두 `config.toml`).
- JSON 컬럼은 새 list/dict 를 대입해요(제자리 수정 금지). DB 컬럼 추가는 `migrate.py` 가 시작 때 자동 처리해요.
- 바깥 시스템의 비밀번호·토큰(SAP 계정, 명함 수신함)은 `app/wincred.py` 로 그 PC 의 Windows 자격 증명 관리자에만 둬요. DB·설정 파일·로그·명령줄·환경 변수에 넣지 않고, 화면에는 저장 여부만 보여요. 비밀값을 다른 프로그램에 넘길 때는 프로그램과 스크립트를 코드에 고정하고 부르는 쪽이 고르게 하지 않아요(`sap_credential.ps1` 의 `RunSapDownload`). 비밀번호를 받는 화면은 `sap_account.on_this_pc` 처럼 솔박스가 도는 PC 에서 온 요청만 받아요.
- SAP 받기(`scripts/sap_sync.ps1`)는 파이프라인 엑셀이 없거나 폴더를 읽지 못해도 SAP 로그인으로 넘어가지 않아요. 두 앱이 틀린 비밀번호로 잇달아 로그인하면 계정이 잠길 수 있어요. 직접 받기는 `NoPipelineHere` 가 참일 때만이에요.
- `secret_key`, 비밀번호, 인증서 키, `config.toml`, `data/`, `certs/`, `backups/` 를 커밋하지 않아요.
- `scripts/` 의 Windows 스크립트(PowerShell·VBS)는 Linux에서 작성돼 Windows 실행 검증이 안 됐어요. 고치면 저장소에 반영해요.
- 파이썬 3.11 에서도 돌아요(`pyproject` `>=3.11`). f-string 안에서 같은 따옴표를 다시 쓰거나 치환 칸에 역슬래시·주석을 넣지 않아요(3.12 문법). `tests/test_beta_e.py` 가 토큰으로 앱 전체를 훑고, `python3.11` 이 있으면 컴파일도 해요. `itertools.batched`·`Path.walk`·`type` 문·`def f[T]` 같은 3.12+ 기능도 쓰지 않아요.
- **시험용 주소:** 보안 시험에는 실제 외부 도메인 대신 `localhost`·`example.test`·`*.invalid`만 써요(실제 접속 금지).

### 새로 더할 때 확인할 것

자세한 것은 위 규칙과 영역 파일에 있어요.

- 새 POST: `tests/test_ux_notices.py` 의 `POST_NOTICES` 에 알림 코드(또는 알림이 없는 이유)를 적어요. 지우는 POST 는 `routers/confirm.py` 의 `SPECS` 한 줄.
- 다시 그리는 새 POST: 화면 함수에 `@redraws` + `tests/test_redraw.py` 의 `PRESSED`·`_by_hand` 한 줄 (`docs/rules/대상과-데이터.md` "팀 보기 범위").
- 새 고치기 폼: 숨은 칸 `rev_fields` + `guards.check_rev` + 시험. 새 만들기 폼: `form_token()` + `Depends(form_once)` + `once.done(…)` (`docs/rules/저장과-동시성.md`).
- 새 AI 버튼·POST: `ai_attrs`·`ai_note` + `Depends(require_ai_on)` + `tests/test_beta_e.py` 의 `AI_POSTS` + 알림 코드 (`docs/rules/AI-작업과-오류.md`). 기록을 대상으로 하는 새 작업 종류는 `ai/failures.py` 의 `RECORDS` 에도 한 줄.
- 새 대상 유형·관계·목록·이름표: `app/ontology.py` 한 곳(7번 "온톨로지" 의 ①~④). DB 칸 추가는 `migrate.py` (DB 마이그레이션·`pyproject.toml` 변경은 병합 전에 사용자에게 알려요, 6번). 지식 사본 형식이 바뀌면 `KNOWLEDGE_FORMAT` 을 올려요.
- 코드는 파이썬 3.11 문법, 문장 속 조사는 `korean.josa` 를 써요. 시험 소스에 비밀 모양 글자를 그대로 두지 않아요. 템플릿은 시작 때 읽어 두므로 고친 뒤 서버를 다시 시작해야 보여요.
- 화면이 바뀌면 `docs/화면구성도.md`·`help.html`, 결정은 `docs/ontology.md`, 운영에 닿으면 `docs/운영가이드.md` 의 해당 장만 고쳐요. 화면 값(색·글꼴·크기·간격·부품)이 바뀌면 `DESIGN-SYSTEM.md` 와 함께 `docs/디자인컨셉.md`·`DESIGN.md`(곁 파일 `.impeccable/design.json`)도 같이 고쳐요(6번 3).
- 규칙이 바뀌면 해당 영역 파일의 주제 구역을 직접 고쳐요(묶음 제목·날짜 구역을 끝에 덧붙이지 않아요. 옛 규칙은 지우고 지금 규칙만 남겨요). 이 파일에는 모든 작업에 해당하는 규칙만 둬요.
- 변경은 `docs/변경기록.md` 의 "다음 버전" 구역에 한 줄씩 적고, 버전을 올릴 때 그 구역에 버전 제목을 달아요(올리는 기준은 `docs/rules/README.md` "버전과 규칙 고치기").

### 영역별 규칙 (`docs/rules/`)

영역별 현행 규칙은 아래 파일에 있어요(목차·각 파일이 다루는 것은 [`docs/rules/README.md`](docs/rules/README.md)). **고칠 영역의 파일을 먼저 읽어요.** 파일에 적힌 것이 모두 지금 유효한 규칙이에요.

- [`저장과-동시성.md`](docs/rules/저장과-동시성.md): 폼·POST·저장 로직 (고침 표시·폼 표·쓰기 잠금·한 트랜잭션)
- [`AI-작업과-오류.md`](docs/rules/AI-작업과-오류.md): AI 버튼·작업·`runner`·`system.run_bounded` (AI 문·오류 분류·비밀 가리기·웹 보강 조사)
- [`제안서와-PPT.md`](docs/rules/제안서와-PPT.md): 제안 화면·프롬프트·`deck.py`·`deck_gates.py`·`proposals.py`
- [`올리기.md`](docs/rules/올리기.md): `intake`·`cardfile`·`cardplan` (기본 구조는 7번 "올리기 구조")
- [`대상과-데이터.md`](docs/rules/대상과-데이터.md): 대상 유형의 칸·목록·사본 형식, 팀 보기 범위, 이력·삭제 기록, 본부 영업기회·입찰 공고·AI 대화
- [`화면.md`](docs/rules/화면.md): 템플릿·`app.js`·`app.css` (기본 틀은 7번 "화면 틀", 값은 `DESIGN-SYSTEM.md`)
- [`업무-보고.md`](docs/rules/업무-보고.md): `reports.py`·`report_files.py`·`ai/report_tasks.py`·`routers/reports.py`
- [`시스템-업데이트.md`](docs/rules/시스템-업데이트.md): `update.py`·관리 › 시스템·시작 과정

## 5. 폴더 구조

```
(저장소 맨 위)
  CLAUDE.md, README.md      저장소 안내와 운영 규칙 (회사 PC 도 받는 루트 파일)
  .github/workflows/        solbox-tests.yml (시험), cleanup-merged-branches.yml (병합한 claude/* 브랜치 지우기)
solbox/
  app/                      코드 (모듈 첫 줄 설명에 역할이 있어요. 모듈별 역할은 ARCHITECTURE.md 3번)
    routers/                화면 (대상마다 하나, 공용 _common.py)
    templates/              화면 틀 (매크로 _macros.html, 연결 카드 _related.html)
    static/                 app.css 하나·app.js·htmx.min.js, 글꼴 static/fonts/ (바깥 주소·CDN 을 부르지 않아요)
    ai/                     AI 대기열·CLI 실행기·작업 처리기·prompts/·skills/
  tests/                    pytest (가짜 CLI tests/fake_claude.py)
  scripts/                  Windows 스크립트(PowerShell·VBS)와 개발용 그림 Node 스크립트(render_*.js)
  docs/                     문서 (2번 표)
  *.md                      문서 4종, CLAUDE.md, PRODUCT.md·DESIGN.md, README.md
  config.example.toml       설정 예시 (config.toml 은 올리지 않아요)
  pyproject.toml            패키지·버전
```

- 운영 데이터는 `data_dir`(기본 `solbox/data`, 커밋하지 않아요, `config.toml` 로 바꿀 수 있어요)에 있어요. 폴더 목록은 [`ARCHITECTURE.md`](ARCHITECTURE.md) 5번이에요.

## 6. 작업 원칙

1. **PR 로만 반영:** `claude/*` 작업 브랜치에서 고치고 PR 을 만들어요. `main` 에 바로 커밋하지 않아요. 병합한 `claude/*` 브랜치는 워크플로(`cleanup-merged-branches.yml`)가 지우니, 세션에서 `git push origin --delete` 를 하지 않아요(루트 `CLAUDE.md` 운영 규칙).
2. **main 병합은 사용자 확인 뒤:** PR 은 사용자가 확인한 뒤 병합해요(2026-12-13 사용자 결정). `main` 은 회사 PC 솔박스의 운영 배포 브랜치라서, 병합하는 순간 회사 PC 의 관리 › 시스템 "시스템 업데이트"에 새 버전으로 떠요(`app/update.py` 가 `origin/main` 과 견줘요). **문서만 바꾼 커밋도 새 커밋 수에 들어가 업데이트로 보여요.**
3. **화면이 바뀌면 같은 PR 에서 `DESIGN-SYSTEM.md`도:** 색·글꼴·부품·화면 순서가 바뀌는 PR 은 같은 PR 에서 `DESIGN-SYSTEM.md`를 고치고 '바뀐 기록'에 한 줄 남겨요. 기능이 바뀌면 `PRODUCT-REQUIREMENTS.md`, 구조가 바뀌면 `ARCHITECTURE.md`도 같이 고쳐요. 공통 기준과 다른 값은 `DESIGN-SYSTEM.md` 7번에 이유를 적고 디자인팀 확인을 받아요.
4. **지우지 않기:** 파일·데이터·기존 문서를 지우지 않아요. 기존 문서(`PRODUCT.md`·`DESIGN.md`·`docs/`)는 새 문서와 연결만 해요. DB 표·열은 이름을 바꾸거나 지우지 않아요(7번 "온톨로지").
5. **시험 통과 뒤 병합:** `solbox/` 를 건드렸으면 병합 전에 `cd solbox && python -m pytest -q -W error -n auto`(경고도 오류, 병렬 실행, `slow` 시험까지 전부)를 통과시켜요. PR 의 GitHub Actions(`solbox-tests.yml`) 결과도 확인해요.
6. **마이그레이션·패키지 변경은 병합 전에 알림:** DB 마이그레이션(`migrate.py`, 모델 컬럼 추가·변경)이나 `pyproject.toml` 변경(버전 올리기 포함)이 든 PR 은 병합 전에 사용자에게 먼저 알려요. 회사 PC 업데이트는 매번 백업하고, `pyproject.toml` 이 바뀌면 `pip install -e` 를 돌리고, 다시 시작한 서버가 DB 를 바꿀 때는 `app.db.before-migrate-<시각>` 복사본을 만들어요.
7. **`solbox/` 밖에 기대지 않기:** 회사 PC 는 sparse-checkout(cone 모드)으로 `solbox/` 와 루트 파일(`CLAUDE.md`·`README.md`·`.gitignore`)만 받아요. 그래서 솔박스가 `solbox/` 밖 파일에 기대게 만들지 않아요.
8. **공개 저장소:** 저장소가 공개예요. 코드·문서·시험에 회사 이름·실제 고객·내부 주소(IP, 사내 서버 주소)·SAP 접속 정보·비밀값을 새로 넣지 않아요. 녹음 파일, `sap-config.ini`, 로고·배경 그림 파일도 올리지 않아요(`.gitignore`, `config.example.toml`).
9. **서버는 일반 권한으로만 띄우고, 끄기·켜기는 `scripts/server_control.ps1` 로:** `run_server.ps1` 은 관리자 권한이면 시작을 거부해요(관리자 권한으로 띄운 서버는 일반 프로그램이 끄지 못해요. UAC 를 끈 PC 는 알리고 그대로 시작). 예외: 작업 스케줄러가 로그온 없이 띄운 반복(`install_autostart.ps1 -AtStartup`, 세션 0)은 `-RunLevel Limited` 여도 Windows 가 관리자 권한을 줄 수 있어 알리고 그대로 시작해요(2026-12-17 회사 PC `LastTaskResult 2`). 그래서 서버(python)는 `SOLBOX_STOP_FILE`(멈춤 신호 `data\run\stop`)을 1초마다 보고 스스로 끝나요(`update.start_stop_watch`): 끄기를 강제 종료(taskkill)에만 기대게 바꾸지 말아요. PID 파일(`data\run\run_server.pid`)은 첫 줄 PID, 둘째 줄 폴더예요. `server_control.ps1` 은 폴더가 다르거나 명령줄이 이 폴더의 `run_server.ps1` 이 아니면 그 PID 를 이 폴더의 반복으로 보지 않아요(폴더를 옮길 때 복사된 옛 파일). 끄기·켜기·다시 시작·상태는 보통 PowerShell 에서 `powershell -ExecutionPolicy Bypass -File .\scripts\server_control.ps1 -Action Start|Stop|Restart|Status` 로 하고, 켜기는 포트가 열릴 때까지 최대 180초(`-WaitSeconds`) 기다려요(업데이트 뒤 첫 시작은 DB 확인·이관으로 오래 걸릴 수 있어요). 작업 지시서·안내에 `Start-ScheduledTask`/`Stop-ScheduledTask` 를 새로 쓰지 말고 이 스크립트를 가리켜요. 사람용 안내는 `docs/운영가이드.md` 6번 "서버를 일반 권한으로 다시 띄우기"예요.

## 7. 솔박스 구조 규칙

### 화면 틀

화면 값(색·글꼴·크기·부품 모양)은 [`DESIGN-SYSTEM.md`](DESIGN-SYSTEM.md), 화면 목록은 [`docs/화면구성도.md`](docs/화면구성도.md)에 있어요. 여기는 코드에서 지킬 틀이에요.

- 사이드 메뉴는 `ontology.NAV_GROUPS`·`NAV_ITEMS`·`nav_groups()` 에서 그려요: 오늘(홈·받은 함·기록·보고·AI 대화) · 영업(고객·영업기회·제안·프로젝트·계약) · 기회 찾기(고객 니즈·입찰 공고·본부 영업기회·리서치) · 솔루션 준비(솔루션·파트너·사업 모델) · 사업기획(사업 방향·과제·목표 진척) · 관리(`ADMIN_NAV_ITEMS`, 관리자만). 메뉴 안 보기 탭(`NAV_SCOPES`: 받은 메모/올린 파일/팀 대화·기록/보고·대화/반영 대기·신규 사업·발주계획), 현재 위치(`NAV_ALIASES`), 접는 묶음(`FOLDED_NAV_GROUPS`)은 `docs/rules/화면.md` "메뉴 한곳 모으기"에 있어요. 화면을 옮기는 메뉴는 모든 폭에서 사이드 한 곳("+ 파일 올리기" → 묶음 → 도움말)이고 위쪽 줄은 도구(검색·AI 상태 `main._ai_status`·"AI 진행" `main._my_jobs`)만이에요. 왼쪽 숫자는 내가 확인할 것, 위쪽 숫자는 지금 AI 가 하는 내 작업만 세고 같은 일을 두 곳에 띄우지 않아요(2026-12-23). "오늘" 묶음(`CRUMBLESS_NAV_GROUP`) 화면의 경로에는 묶음 이름을 쓰지 않아요. 메뉴에 넣는 대상은 `ObjectType.nav_group` 이 있어야 해요.
- AI 초안처럼 채워진 폼을 접을 때는 `activities/_draft_parts.html`(`link_picker`·`fold_row`)을 써요. AI가 채운 값은 접힌 채로도 글로 보여야 하고, 칸은 폼 안에 그대로 둬요. 오류로 다시 그린 폼은 접지 않아요. 사람 대신 미리 고른 것은 골라 두었다고 화면에 말해요(`picked_note`).
- 모든 화면의 제목 줄은 `_macros.html` 의 `page_header`(또는 이를 감싼 `list_head`·`detail_head`) 하나예요. 상세·제안·올리기 묶음 화면은 `page_header(cls="detail")`(좁은 화면에서 주 버튼이 한 줄을 다 써요), 목록·홈은 좁은 화면에서도 제목과 작은 버튼이 한 줄이에요. 배지 색은 `ontology.CODE_TONES` 한 곳(`pill` 매크로)이에요. 경로는 `ui.crumbs`(메뉴 묶음 › 메뉴 이름 › …).
- **다음 할 일과 사업 흐름** (2027-01-01): "지금 이 기록에서 무엇을 할까"는 `app/next_step.py` 한 곳에서만 정해요. 화면은 `for_*(db, user, 기록들, …).get(번호)` 로 받아 `{% include "_next_step.html" %}`(변수 `ns`)로 그리고, 흐름 줄은 `flow(db, user, 기록)` → `{% include "_flow.html" %}`(변수 `flow_steps`)예요. 템플릿에서 상태를 다시 판단하지 않아요. 목록은 한 쪽의 기록을 한 번에 넘겨요(질의 수가 건수와 무관). `user` 는 로그인한 사용자를 꼭 넘겨요(None 이면 오류). 볼 수 없는 기록은 이 파일이 다시 걸러요: 물어본 기록도 볼 수 없으면 사전에 없으니(`flow` 는 빈 목록) 없을 때는 그리지 않아요. 제안의 이름은 `display_title` 대신 `proposal_titles` 로 받아요. 이어진 자리가 볼 수 없는 기록이면 버튼도 문장도 그 사실을 말하지 않아요(`HIDDEN`). 규칙을 바꾸면 `tests/test_next_step.py` 를 같이 고쳐요. PPT 상자(`_deck.html`)의 확인 안 된 자료 안내, 고객용에서 뺀 장, 고객용 제목, "고객에게 보내지 마세요"는 줄여도 지우지 않아요. 영업기회는 사람이 적은 할 일이 먼저이고, 단계는 한 칸씩만 권해요. 수주 금액과 계약 금액이 다르다는 말은 `amount_say` 하나를 써요(견주기는 `lineage.amount_notes`, `user` 를 꼭 넘겨요. `sure` 가 아니면 확인할 일이라 고칠 목록에 넣지 않아요). 수주 확정 칸을 받는 작은 폼은 `opps.parse_win_date`·`parse_win_amount` 로 읽고 저장한 뒤의 알림은 `opps.win_notice` 로 정해요. 띠에 있는 버튼은 본문 카드에서 빼요(`_without_strip_actions`). 때를 말할 것이 있으면 `NextStep.when` 에 넣고 문장(`text`)에는 할 일만 써요. 띠는 문장의 첫 마디를 큰 글로, 나머지를 그 밑 작은 글로 그려요(`NextStep.parts`). 그래서 할 일을 첫 문장에 짧게 써요. AI가 쓴 글을 보이는 곳에는 `.ai-draft`·`ai_line()`("AI가 썼어요 · 아직 확인 안 함")과 `.unsourced`·`.no-src`(근거를 찾지 못한 말)를 함께 두고, 접힌 곳으로 옮겨도 빼지 않아요(`tests/test_opp_look.py`). 띠가 있는 화면의 본문 버튼은 회색이에요(파란 버튼 하나: `tests/test_next_step_screens.py` 가 세요).
- **상세의 파란 버튼** (2027-01-01): 새 상세 화면은 `detail_head(primary=…)` 대신 `next_step.py` 에 함수를 더하고 `ns` 를 넘겨 `_next_step.html` 을 넣어요. 다른 기록을 세는 함수는 꼭 `_seen` 이나 `_by_ids` 로 걸러요. 띠의 글이 두 문장이면 `Say("할 일.", "까닭.")` 으로 따로 넘겨요: 이은 글을 나중에 나누면 이름에 든 글자에서 잘려요. 큰 글 끝의 마침표는 `NextStep.parts` 가 빼요.
- **상세의 틀** (2027-01-01): 새 상세는 `.detail-look` 안에 `_look.html` 의 `key_info`·`more`·`delete_line` 을 써요. 공고와 본부 건의 할 일, 그리고 상세에서만 더 자세히 말하는 할 일은 `next_step_sources.py` 에 두고, 목록·홈이 쓰는 `next_step.for_*` 의 값은 바꾸지 않아요. 띠와 같은 곳으로 가는 카드의 링크는 `without_strip_links` 로 빼요. "본문 미확인"·"출처 없음"·"AI가 썼어요 · 아직 확인 안 함"은 접힌 곳으로 옮겨도 빼지 않아요 (`tests/test_more_details_look.py`).
- **바로 고치기** (2027-01-01): 영업기회 상세의 연필은 수정 화면과 같은 `POST /opportunities/{번호}` 에 저장된 값을 모두(`_stored_form`) 함께 보내요. 수정 폼에 칸을 더하면 `_key_info.html` 의 `quick_fields` 에도 더해요: 빠뜨리면 바로 고칠 때 그 값이 지워져요(시험 `tests/test_opp_quick_edit.py`). 저장한 뒤 고친 사람이 볼 수 없게 되면(`visibility.sees`) 저장하지 않고 수정 화면에서 한 번 물어요(`confirm_hand`). 여러 줄 칸은 `opps.same_lines` 로 줄바꿈 모양을 맞춰요.
- **상자와 AI 표시** (새 모양, 2027-01-01): `.card` 는 상자가 아니라 구역이에요. 입력 묶음·고르는 카드처럼 상자가 필요하면 `card boxed` 로 적고, 그 안에 상자를 또 넣지 않아요. 사람이 확인하지 않은 AI 글을 그리는 칸에는 `ai-draft` 와 `ai_line()` 을, 근거 없는 문장에는 `unsourced()` 를 꼭 써요. `tests/test_new_look.py` 가 봐요.
- **상세의 조각** (새 모양, 2027-01-01): 고객·파트너·솔루션 같은 상세를 고칠 때 왼쪽 줄 구역은 `_look_rows.html` 의 `rows_of`, 오른쪽은 `_look_people.html`·`_look_linked.html` 을 써요. 빈 것은 "없음"이라 적지 않고 만드는 링크만 둬요. 띠와 같은 버튼은 `relations.without_strip_actions` 로 빼요.
- **화면 값은 토큰으로** (2027-01-01): `app.css` 의 색·글자 크기·굵기·간격·모서리·그림자는 맨 위 `:root` 의 이름으로 적어요. 같은 값의 토큰이 있는데 숫자를 적으면 `tests/test_css_tokens.py` 가 알려요. 값을 보는 시험은 `tests/css_tokens.py` 의 `resolved()`·`expand()` 로 풀어서 보고, 모양을 그대로 두는 정리는 `python -m tests.css_tokens 옛.css 새.css` 로 견줘요.
- **만들기 화면** (2027-01-01): 꼭 필요한 칸만 위에 두고, 이미 아는 값(고객·담당·날짜)은 `known(이름, 값, 칸 이름, error)` 로 글로 보이고, 나머지는 `{% set rest %}…{% endset %}` 로 모아 `later(이름들, rest, filled, first, error, edit=…)` 에 넘겨요. `later` 가 접힌 줄 "나중에 채워도 돼요"를 그려요. `first` 는 접히지 않고 보이는 칸의 이름이고, 오류가 그 밖의 칸이면 펴서 "고칠 칸 1곳"과 함께 보내요. 접혀 있어도 칸은 화면에 있어 값이 그대로 전송돼요. 새 칸을 더하면 `filled` 에도 더해요(빠뜨리면 채워진 값이 보이지 않아요). 짧은 고치기 화면(`edit`)은 접지 않아요. 긴 고치기와 계약은 `<div class="folds">` 안에 `fold(묶음 이름, 칸 이름들, 안의 칸, filled, fields, error, open=…, id=…)` 을 여럿 둬요. `fields` 에는 그 묶음의 칸 이름을 모두 적어요(오류가 나면 그 묶음을 펴요). 고를 것에 없는 값(사용 중지된 담당, 볼 수 없는 원 계약)이 저장 때 지워지지 않는지 시험해요. 접히는 칸에는 브라우저 `required` 를 쓰지 않아요. 저장 줄은 `save_bar(돌아갈 곳, "무엇 만들기", after="저장 뒤 일어날 일")`. 칸에서 부르는 쉬운 이름이 속성 이름과 다르면 `ontology.TERMS` 에 두어요(`expected_close_ask`). 화면에서만 꼭 묻는 칸은 `submitted_fields` 로 칸이 왔는지 보고 되물어요(제안의 영업기회. 칸 없이 부르는 다른 프로그램은 막지 않아요).
- **화면의 말과 저장 값** (2027-01-01): "준비 단계", "제안 준비됨", "고객 반응 확인", "등록 경로", "보낼 고객", "사업 방향과 다름", "받은 계약서"는 `ontology.py` 의 이름표예요. 저장 값과 코드 이름(`stage`·`box`·`tapping`·`origin`·`group_customers`·`misaligned`·`versions`)은 옛것 그대로이니 바꾸지 마세요. 목표 화면만 "제안 준비됨(박스 등록)"으로 같이 적어요.
- **다른 기록에서 영업기회 만들기** (2027-01-01): `/opportunities/new?proposal_id=` 처럼 출처에서 채우고 잇는 일은 `app/opportunity_sources.py` 한 곳이에요. 새 출처는 함수 하나를 더해 `SOURCES` 에 올리고 `create` 에 같은 이름의 폼 칸을 더해요. 볼 수 없는 기록은 없는 기록과 똑같이 다루고, 이미 이어진 연결은 덮어쓰지 않아요. 모두가 보는 기록(입찰 공고·본부 영업기회)은 `_outside` 를 쓰고 `OUTSIDE` 에 올려요: 다른 팀이 이미 만들었다는 것이 보이지 않게 해 줘요.
- **제안·프로젝트·사업 모델·계약의 나온 곳** (2027-01-01): `app/record_sources.py` 한 곳이에요. 새 만들기 길을 더하면 주소에 실린 번호의 이름을 `PARAMS` 에 올리고, 폼에 숨은 칸 `from_source` 를, 저장에 `read(…)` 를 써요. 화면에는 `view(…)` 가 준 것만 넘겨요: `source_id` 로 이름을 직접 찾지 말고, 목록·검색·지식 사본·AI 지시문에 넣지 마세요.
- **되돌리기 약속** (2027-01-01): 배포 전 개선은 85번 코드로 돌아가도 DB 가 그대로 열려야 해요. 칸과 표는 더하기만 하고, 새 칸은 비어도 되거나 DB 기본값을 두고, 이미 있는 코드 목록에 새 값을 더하지 않아요 (`tests/test_rollback_85.py`).
- 목록 화면은 모두 같은 틀이에요: `list_head`(온톨로지 `description` 한 줄) + `list_tools`(구분 탭 `seg`·검색·걸러 보기) + `list-table`(제목 칸 `title_cell`, "연결" 건수는 `ontology.LIST_LINKS` → `relations.link_counts` 가 쪽의 번호만 묶어 세요) + `pager`. 구분 탭은 `ui.seg_tabs`(건수는 검색어·걸러 보기를 적용한 목록 기준). 빈 선택 칸은 `none_dash()`(흐린 "–", `aria-label="없음"`). 정렬은 `?sort=`(정의 `ontology.LIST_SORTS`, 첫 항목이 기본 순서이고 틀린 값은 기본, `routers/_common.sort_rows`, 도구줄은 `ui.sort_options`).
- 상세 화면은 모두 같은 틀이에요: `detail_head`(삭제 → 수정 → 다음 동작 하나 `primary=`. 띠가 있는 솔루션·제안·영업기회는 `primary` 를 넘기지 않아요) + 흐름이 있는 대상은 `stage_stepper` + `.dgrid`(왼쪽 `.dmain` 내용 카드, 오른쪽 `.daside` 의 `related_card`·`meta_card`). 두 칸은 쪽 본문 폭이 960px 이상일 때만(컨테이너 질의, `.page` 가 컨테이너) 나란하고 아니면 쌓여요. 제안 작업 화면은 같은 틀에 `_primary.html`(제목 줄의 다음 동작 하나, 대화 답변이 끝나면 같이 바뀌어요)·`_stepbar.html`(5단계: 대상·방향·다듬기·구성안·PPT, `ontology.PROPOSAL_STEPS`)·왼쪽 단계 구역(지금 단계만 펼침)·오른쪽 맥락 카드이고, 올리기 묶음 상세는 진행 띠(`.timeline`)와 상태별 제목 줄 동작이에요.
- 폼은 `.form-page` 안에 `text_field`·`select_field`(`field_shell`)·`check_picker` + 맨 밑 `save_bar` 이고, 오류는 위쪽 알림과 `ui.error_field` 가 가리키는 칸 옆에 함께 보여요. 파일 고르기 칸은 `filepick`(브라우저 기본 버튼 글씨를 쓰지 않아요).
- 홈은 대시보드(`routers/home.py`, 질의 수는 기록 수와 무관)이고, 첫날 화면은 `home.is_fresh_install`(솔루션·활동 기록·고객이 모두 0)일 때만 나와요. 자료가 있으면 닫지 않은 사람에게 "처음 안내"(`users.guide_closed_at`)가 나와요. 맨 위 "지금 할 일" 하나는 `home.do_now`, 할 일 목록과 만들던 것은 `app/today_work.py` 한 곳에서 만들고, 수주 숫자는 `goals.progress` 를 그대로 써요(홈에서 새로 세지 않아요). 목록·홈의 "다음 할 일"은 `next_step` 결과를 `.get(번호)` 로 받아 없으면 비우고, 제안 이름은 `_common.proposal_title_of` 로 써요. 후속 조치 목록은 `/follow-ups`(`routers/follow_ups.py`), 홈은 내 할 일만 보이고 "모두 보기"는 `/?rows=all`, 전체는 `/?opp=all`. 홈의 영업기회 줄에 쓸 글을 새로 짓지 말고 `next_step.todo_line` 을 써요(상세의 띠와 같은 말). 전체 검색은 `app/search.py`(찾는 칸 `FIELDS` 한 곳, 맞은 칸 발췌 `<mark>`, 질의 수는 기록 수와 무관, 올리기 묶음 제외). 처리하지 못한 오류는 `main._server_error_handler`(500 화면, 예외 글은 로그에만).
- 결과 알림: 저장·삭제·단계 변경 같은 POST 는 `notices.redirect(주소, 코드)` 로 돌려보내고, 다음 화면 맨 위 알림(`base.html` 의 `.flash`, 닫기는 JS 없이 동작)은 `main.render` 가 `?notice=<코드>` 를 `app/notices.py` 의 표에서 찾아 그려요. 글은 그 표에만 있고(주소로는 코드만 오고 모르는 코드는 무시), 값이 붙는 코드는 `종류.값`(`stage.tapping`)이에요. 새 POST 는 `tests/test_ux_notices.py` 의 `POST_NOTICES` 에 알림 코드(또는 알림이 없는 이유)를 적어요.
- 지우기 확인: 되돌릴 수 없는 동작(삭제·묶음 버리기 …)은 `_macros.html` 의 `confirm_link`(링크, 주소는 삭제 POST 와 같아요)로 그려요. JS 가 있으면 그 자리에서 되묻고(`window.confirm` 안 씀), 없으면 서버가 그린 확인 화면(GET 같은 주소, `routers/confirm.py` 의 `SPECS` + `confirm.html`, 지운 뒤 결과 글은 `ontology.DELETE_EFFECTS`)에서 POST 해요. 새 삭제 라우터는 `SPECS` 에 한 줄을 더해요(시험이 모든 `/delete`·`/discard` POST 를 봐요).
- 미리 채우기(상세 화면의 "+ …" 동작): `/activities/new?customer_id=|partner_id=|project_id=|solution_id=|opportunity_id=|dept_opportunity_id=`(`ontology.ACTIVITY_PREFILL`; 본부 영업기회는 후보 솔루션이 하나면 그 솔루션·이어진 고객도 함께; 메모 화면의 저장·AI 정리가 연결을 이어받고 `?manual=1` 은 직접 입력 폼), `/proposals/new?customer_id=|project_id=|opportunity_id=|solution_id=`(보류 솔루션이면 "직접 추가" 칸에 미리 체크, 아니면 이미 후보이므로 요청 메모에 "<이름> 중심으로 제안"), `/opportunities/new?customer_id=&need_id=`, `/projects/new?customer_id=`, `/solutions/new?partner_id=`. 모두 있는 기록일 때만 채우고 틀린 값은 무시해요. 관계 카드의 동작 주소는 `ontology.MAIN_GROUPS` 한 곳이에요(`item_action` 은 항목마다 붙는 동작).
- 따라가서 얻는 관계는 "A 빼기 B"(`Derived.minus`)로도 정의해요(D14 "아직 제안하지 않은 솔루션" = (D1 ∪ 영업기회 검토 솔루션) − D2; 고객 상세).
- 줄 전체 누르기·글 칸 자동 높이·저장하지 않은 변경 경고·제안 대화 Ctrl+Enter 는 `app.js` 의 JS 보강이고 없어도 동작해요.
- 도움말 `/help`(`routers/help.py`, `help.html`): 일이 이어지는 차례와 말 뜻은 온톨로지(`HELP_GLOSSARY` 의 유형 이름·`description`)에서 만들고 "화면마다 도움말"만 손으로 쓴 글이에요. 화면 동작이 바뀌면 그 글도 고쳐요. 올리기 확인 화면 맨 위 한 줄은 `intake.plan_summary`, 저장 뒤 결과 줄은 `plan["outcome"]`(`intake.outcome_text`)이에요.

### 올리기 구조

- 파일을 한 번에 올리면(`Intake`, `IntakeFile`; `app/intake.py`, `routers/intake.py`) AI 작업 `intake_analyze`(`ai/intake_tasks.py`, 프롬프트 `prompts/intake_analyze.md`)가 정리안(`Intake.plan`)을 만들고, 사용자가 확인하면 `intake.apply` 가 `app/records.py` 의 공용 저장 로직으로 기록을 만들어요. 상태: 올림 → 정리 중 → 확인 대기 → 저장 중(`applying`) → 저장 완료 / 실패 / 버림. 저장 중에는 선점마다 `Intake.apply_token` 이 붙고, 저장을 끝내거나 풀 수 있는 것은 그 토큰의 주인뿐이에요(오래 멈춘 저장을 "다시 확인" 으로 풀어도 옛 저장이 뒤늦게 끝나 두 번 저장되지 않게).
- 음성 받아쓰기는 `app/transcribe.py` 의 연결 지점(설정 `transcriber`: `none` 은 "받아쓰기 필요"로 보관만, `faster-whisper` 는 서버 안 CPU 받아쓰기)이에요. 설계 `docs/superpowers/specs/2026-11-20-audio-transcription-design.md`. 실제 받아쓰기는 개발 환경에서 돌려 보지 못했어요(모델 저장소 접속 불가).
- 올리기 정리 작업의 작업 폴더는 `intake_work/<묶음 번호>/`(글 사본·줄인 사진·`파일목록.md`)이고 도구는 파일 도구(`DEFAULT_TOOLS`)뿐이에요. 이름만 쓴 `Read` 는 폴더 밖도 읽으므로 이 작업은 `run_json(..., file_scope=True)` 로 `Read(./**)`·`Glob(./**)`·`Grep(./**)` 만 허용해요(실제 CLI 로 확인: `../`·절대 경로·밖으로 가는 심볼릭 링크는 거절. CLI 버전·서버 계정 설정에 따라 달라질 수 있고 Windows 는 확인하지 못했어요, README 수동 확인 16번). 다른 작업(지식 폴더 읽기)은 그대로예요. 작업 폴더는 저장·버림 뒤에 지우고 실패한 묶음에는 "다시 정리"를 위해 남기며, 정리를 시작할 때 비었거나 읽기 상태가 비었거나 `failed` 이면 다시 준비해요. 원본은 `uploads/intake/` 에 있고 실패·버림 뒤에도 지우지 않아요(자동 정리 없음).
- 받아쓰기는 파일을 PyAV 로 조금씩 읽어 `transcribe_chunk_minutes` 조각으로 나눠 하고(메모리 제한) 길이는 모델을 부르기 전에 확인해요. 받아쓰기는 업로드 요청이 아니라 올리기 정리 작업(`intake_analyze`) 안에서, 프로세스 전체에서 한 번에 하나만(`transcribe.run`의 잠금) 해요. 받아쓴 글은 원본 옆 `<저장이름>.transcript.txt`(첫 두 줄 `#model:`·`#language:`, 모델·언어가 바뀌면 쓰지 않음)에 저장해 다시 정리·작업 폴더 재생성 때 재사용해요. 모델 내려받기는 `stt-setup` 에서만 하고 서버는 인터넷에 접속하지 않아요.

### 온톨로지 (단일 정의)

- `app/ontology.py` 가 대상 유형(한국어 이름·모델·물리 표·주소·지식 사본 경로·속성 이름표), 코드 값 목록(준비 단계·활동 종류·제안 단계 …), 관계(R1~R64), 사본 경로 해석(`parse_rel`, 옛 `businesses/N.md` 도 읽어요)을 한 곳에 정의해요. 새 목록·이름표·경로 형식은 여기에 더하고, 다른 곳(`labels.py` 는 다시 내보내기뿐)에 다시 적지 않아요. 일관성은 `tests/test_ontology.py` 가 검사해요.
- 프로젝트(옛 "기존 사업")는 코드에서 `Project`·`project_id`·`/projects` 이지만 물리 표·열은 `businesses`·`business_id`·`activity_businesses` 그대로예요(표·열 이름을 바꾸거나 지우지 않아요). 옛 `/businesses` 주소는 영구 이동해요. 저장된 옛 값(정리안의 `businesses` 키, 출처 `businesses/N.md`)은 읽을 수 있어야 하고 고쳐 쓰지 않아요.
- 용어: 프로젝트, 제안 건(메뉴는 "제안", PPT 는 "제안서"), 올리기 묶음(메뉴는 "올린 파일")/올린 파일, 자료, 고객 니즈(JSON 키는 `demand_signals` 그대로), 확인 항목(근거 문제·확인할 점), 출처/이유. 화면·사본·프롬프트는 `ontology.label/prop/term` 에서 읽어요.
- 후속 조치·고객 니즈는 `follow_ups`·`customer_needs` 표가 원본이에요(고객 니즈는 활동 기록 없이도 있을 수 있어요: 기회 찾기 › 고객니즈, 규칙은 `app/needs.py`·`docs/rules/대상과-데이터.md`). `activities.follow_ups`·`demand_signals` JSON 열은 옛 데이터로만 남아 있으니 읽지도 쓰지도 않아요(ORM 이름 `legacy_*`, 시작 때 한 번 복사하는 `migrate.copy_activity_json` 만 읽어요). 화면에서 저장할 때는 줄 번호(숨은 칸 `fu_id`·`ds_id`)로 행을 맞춰요: 같은 번호는 고치고, 빠진 번호는 지우고, 새 줄은 만들어요. 고객·담당 연결은 `activity_rows.LinkIndex` 의 정확히 하나 일치 규칙 한 곳만 써요.
- 연간 목표('27 목표, 2026-12-15 사용자 결정): 세는 법은 `app/goals.py` 한 곳이고 화면 `/goals` 는 그것만 읽어요. 수주 확정 = 수주 품의 결재(`opportunities.won_approved_on`), 배분 칸은 두지 않아요(공동 수주도 금액 전부). 목표 값·팀 이름은 `ontology.GOAL_*` 에만 적어요. 목표 값을 다시 정하는 중인 지표는 값을 지우지 말고 `GOAL_PENDING` 에 넣어요: 화면은 `Metric.pending` 을 보고 목표 값·%·막대를 빼요(목표를 보이는 새 화면·글도 똑같이). 세는 규칙을 바꾸면 `docs/rules/대상과-데이터.md` "연간 목표"와 `tests/test_goals.py` 를 같이 고쳐요.
- 제안 후보 = 보류가 아닌 모든 솔루션 + 제안 건에 직접 추가한 솔루션 (`proposals.candidate_condition` 한 곳).
- **리서치 자료** (2026-12-31 사용자 결정): `solutions` 표의 `candidate_since` 가 있으면 솔루션이 아니에요. `select(Solution)`·개수 세기·하위 조회는 `app/candidates.py` 가 자동으로 리서치 자료를 빼니 화면마다 조건을 적지 않아요. 리서치 자료까지 읽어야 하는 곳(이미 이어진 기록·지식 사본·원본 정리·합치기·이력)은 `.execution_options(**candidates.WITH)` 나 `with candidates.included(db):` 를 쓰고, 이름 옆에 `candidate_badge()` 를 붙여요. 주소는 `candidates.url`. 새로 잇는 폼의 고르기는 `candidates.choices(db, 이미 고른 번호)`(빼먹으면 저장할 때 연결이 조용히 끊겨요), 번호로 솔루션만 받을 때는 `candidates.get_solution`(`db.get` 은 리서치 자료도 줘요). 앱의 세션은 `db.AppSession` 이에요: 맨 `Session.get` 은 리서치 자료를 못 찾아요. 규칙은 `docs/rules/대상과-데이터.md` "리서치 자료", 시험 `tests/test_candidates.py`.
- **리서치 자료 쓰기** (2026-12-31 사용자 결정): 고르기·붙이기·인용 기록·쓰인 곳·근거 상태는 `app/materials.py` 만 써요. AI 재료는 `for_ai`(몇 건만) → `prompt_block`(울타리)로 넣고, AI 는 사본 경로 `solutions/<번호>/card.md`(JSON 번호를 받는 작업은 `numbered=True`)로 인용해요. 결과를 저장할 때 `record_citations` 로 쓰인 곳을 남겨요. 고객에게 가는 글을 만드는 프롬프트에는 `customer_safe`·`customer_direction`·`customer_messages` 를 거친 것만 주고, 구성안의 장은 `flag_ai_slides`(AI가 쓴 장)·`flag_slides` 를 거치고, 장을 고치면 `recheck` 로 확인함을 풀며 고객용 파일은 `customer_deck`, 그 파일의 이름과 제목은 `customer_title` 로 만들어요(`display_title` 은 솔박스 화면과 내부 검토용에만). 프롬프트의 한 구역만 쓸 때는 완성된 글을 자르지 말고 `load_prompt(part=…)` 로 값을 넣기 전의 틀에서 잘라요(자료의 글이 지시문 자리로 가지 않게). 사람이 고른 것만 써야 하는 작업(제안, 신규 사업 기획)은 `attached_for_ai` 를 써요. 새로 쓰는 곳을 더하면 `ontology.MATERIAL_TARGETS` 와 `materials.text_of` 에 적어요.
- **지난 제안 참고** (2027-01-01): 지난 제안을 읽는 곳은 `app/past_proposals.py` 하나예요. 지식 사본을 만들지 말고, 다른 고객의 제안에서는 사람이나 AI 가 쓴 글을 넘기지 말고, 구성안 지시문에는 장 종류와 순서만 넣으세요. 새 칸을 넘기게 되면 `tests/test_past_proposals.py` 의 표시 글 시험에 그 칸을 더하세요.
- **화면에서 온 번호**: 글로 온 번호는 `idparse.parse_id`, `list[int]` 로 온 번호들은 조회하기 전에 `idparse.real_ids` 를 거쳐요. `str.isdigit()` 뒤의 `int()` 는 "²"와 5,000자리 수에서, 범위를 넘는 정수는 SQLite 조회에서 500 이 나요. 주소의 번호 칸은 숫자만 받아요: 주소 검사(`visibility.attach`)와 화면이 `idparse.path_number` 한 규칙으로 읽으니, 번호 칸은 `int` 로 적고 직접 읽을 때도 이 함수를 써요. 새 주소는 `tests/test_big_numbers.py` 가 저절로 함께 봐요.
- **리서치 화면** (2026-12-31): 조사 항목을 읽을 때는 `research_view.entries`, 자료의 나온 조사는 `research_materials.seen` 을 써요(보고서 JSON 을 화면에서 직접 읽지 않아요). 조사를 지우는 코드는 먼저 `research_materials.keep_items` 를 불러요: 빼먹으면 담은 자료의 내용과 출처가 사라져요. 고르는 칸과 AI 재료는 `research_materials.usable()` 로 보관한 자료를 빼요. "쓸 곳 고르기"의 탭은 `ontology.MATERIAL_PICKS_ON`, "새로 만들기"는 `MATERIAL_NEW` 에 적힌 것만 보여요: 받는 화면이 생긴 PR 에서 한 줄 더해요. 시험 `tests/test_research_screen.py`.
- 여러 고객(그룹) 제안 건은 고객이 없어요(`customer_id` 가 비어요). 대상 이름은 `proposals.target_name`, 그룹 여부는 `proposals.is_group` 으로 읽고 `p.customer.name` 을 바로 쓰지 않아요.
- 등록 경로: 솔루션·활동 기록·고객·파트너의 `origin_type`(직접 입력/올리기/리서치, 비면 모름)·`origin_id`(묶음 번호 또는 보고서 번호, 제약 없는 응용 수준 키)는 `app/origin.py` 로 읽고 지워요. 새로 만들 때만 써요(`records.get_or_create(origin=…)` 기본은 직접 입력, 올리기 저장은 묶음 번호; 연결·덧붙임은 건드리지 않아요). 올리기 묶음이나 리서치 실행을 지우는 곳은 같은 트랜잭션에서 `origin.clear_dangling` 을 불러요. 시작 때 한 번 `Intake.result` 로 되짚어 채워요(`migrate.backfill_origins`, 근거 없는 기록은 비워 둬요). 기록을 지울 때는 `clear_file_targets` 로 올린 파일의 `target_*` 도 비워요.
- 같은 회사: `partners.customer_id`(유일)가 파트너 ↔ 고객 연결의 유일한 저장이고 `app/same_company.py` 가 양쪽 화면의 규칙을 한 곳에 둬요. 이름이 같아도 자동으로 잇지 않아요(올리기 포함, 안내만).
- 니즈와 솔루션을 맞춰 보는 화면·규칙은 `app/matching.py` 를 써요: 기준은 분야 하나이고 화면에 "분야로 맞췄다"고 적어요. 팀 공유 기록에서 온 사실은 질의마다 보기 조건을 걸어요.
- 분야가 빈 니즈는 `app/need_fields.py` 가 봐요. 분야를 저절로 적지 말고 권하기만 하고, 권한 까닭(겹친 낱말)을 화면에 같이 적어요. 분야의 글은 `Fields` 로 한 번만 읽어 여러 니즈에 써요.
- BM·영업기회: BM 은 사업 모델이고 고객에 묶이지 않으며, 특정 고객별로 나뉘는 것은 프로젝트예요. 흐름은 활동 기록 → 고객 니즈 → 영업기회 → 프로젝트예요. 행위 조건(같은 고객의 아직 묶이지 않은 니즈만 묶기, 수주일 때 한 번만 프로젝트로 전환·같은 고객의 기존 프로젝트 잇기, 영업기회·프로젝트·BM·고객 삭제 규칙)은 `app/opportunities.py` 한 곳에 있고 라우터·템플릿이 그것만 불러요. 단계 목록·배지 클래스·화면 안내 글은 `ontology.py`(`OPPORTUNITY_*`). `customer_needs.opportunity_id` 는 제약 없는 번호 열이라 지울 때 응용 코드가 비워요(영업기회·`proposals.opportunity_id`·`businesses.bm_id` 는 `migrate.py` 가 옛 DB 에 더해요). AI 정리·올리기는 영업기회·BM 을 제안하거나 만들지 않아요(활동 기록 화면에서 직접 골라요). 제안 후보의 집합은 그대로이고 순서만 영업기회의 검토 솔루션 → 그 BM(영업기회가 없으면 프로젝트의 BM)의 솔루션 → 나머지예요(`proposals.priority_groups`).
- 수주가 어디서 왔는지는 `app/lineage.py` 로 읽어요: 저장된 연결만 따라가고 이름이나 고객이 같다고 잇지 않아요. 수주나 실패를 솔루션별로 셀 때는 영업기회의 솔루션(R28)을 바로 세지 말고 `app/sent_solutions.py` 의 `of` 를 먼저 써요(검토 솔루션에는 바꾸기 전 방향의 것도 남아 있어요). 수주한 건은 그보다 먼저 `app/won_solutions.py` 의 `recorded` 를 봐요: `Opportunity.won_solutions` 를 바로 읽으면 앞 수주의 값이 섞일 수 있어요. 85번 판으로 돌아갈 수 있어야 하므로 `ontology.OPPORTUNITY_TRACKED_FIELDS` 에 새 칸을 넣지 않아요(옛 판이 이름표를 몰라요). 무엇을 기준으로 셌는지 화면에 밝혀요.
- 제안에서 고른 솔루션을 영업기회에 잇는 규칙은 `opportunities.add_proposal_solutions` 한 곳이에요. 더하기만 하고, 닫힌 영업기회와 볼 수 없는 영업기회는 건드리지 않아요.
- 연결 따라가기: `ontology.related(db, 대상, viewer=…)` 와 `ontology.path_query(db, 시작, ["R1", "R14", …])`(엔진은 `app/relations.py`)가 정의만 보고 관계를 따라가요. 모든 상세 화면의 "연결된 것"(`templates/_related.html`, 라우터는 `relations.related_for_page`)과 지식 사본의 "## 연결"이 같은 조회를 써요. **새 대상 유형·관계를 더하는 법**: ① `ontology.py` 에 유형(`_TYPE_LIST`)과 관계(`RELATIONS`: 저장 위치 `physical` 을 정확히)를 정의하고, ② `VIEW_LABELS` 에 양방향 보는 이름을 적고, ③ JSON·글에 든 관계면 `RESOLVERS` 에 양방향 해석기를 등록하고(따라가지 않을 관계는 `UNTRAVERSED` 에 이유), ④ 건너서 얻는 관계는 `DERIVED` 에 경로로 정의해요. 그러면 따라가기·상세 화면·사본이 따라와요. 화면이 이미 속성 줄·특수 구역으로 보이는 그룹은 `RELATED_EXCLUDE`, 목록의 `?customer_id=` 걸러 보기와 "모두 보기"는 `LIST_FILTERS` 예요. 빠뜨리면 `tests/test_related.py` 가 깨져요(레지스트리 전체를 돌며 양방향 따라가기·보는 이름·따라가서 얻는 관계의 방향을 검사). 화면마다 손으로 조인하지 않아요. 올리기 묶음에 닿는 그룹은 `viewer` 가 열 수 있는 것만 보여요(`origin.can_open_intake`). 사본의 "## 연결" 중 따라가서 얻는 구역은 조금 늦을 수 있고 `rebuild-knowledge` 가 맞춰요.
- 사본 형식(줄·폴더·제목)이 바뀌면 `knowledge.KNOWLEDGE_FORMAT` 을 올려요(번호마다 바뀐 것은 정의 옆 주석). 시작할 때 표시(`app_settings.knowledge_format`)와 다르거나 옛 폴더가 남아 있으면 사본을 한 번 다시 만들어요.

### 명령줄 (회사 PC 의 Claude Code 용)

솔박스 MCP 서버는 2026-12-16 없앴어요(사용자 결정). 다시 만들려면 먼저 사용자에게 알려요. 회사 PC 의 Claude Code 가 솔박스를 써야 하면 웹 화면이나 `python -m app.cli` 명령을 써요. 명령 목록·예시는 [`CLAUDE.md`](CLAUDE.md) "솔박스 명령줄"에 있고, 명령을 더하거나 바꾸면 그 글도 같은 PR 에서 고쳐요.

- **명함 확인(`contact-find`·`contact-history`, `app/card_lookup.py`)은 읽기만 해요.** 고객·파트너·담당자 등록은 사람이 웹 화면에서 해요. 등록 구분 제안 `card_lookup.classify`: 지자체·공공기관·KT 는 고객, 나머지는 사용자에게 물어요.
- **명함 수신함 등록 대기(`card-pending`·`card-done`, `app/card_pending.py`):** 등록은 명령줄에서 하지 않고 사람이 웹 화면에서 해요. `card-done` 의 '등록함' 은 솔박스에 그 사람(같은 전화·이메일, 또는 같은 회사의 같은 이름)이 있을 때만 받아요. 처리하면 카드의 명함 내용을 바로 지워요. 가져오기(`app/card_inbox.py`)는 웹 서버의 스케줄러만 하고, 명령줄은 수신함과 통신하지 않아요. 두 모듈 모두 명함 내용·토큰을 로그에 남기지 않아요.
- **`contact-find`·`contact-history`·`card-pending` 은 `--user <솔박스 아이디>` 가 꼭 있어야 해요** (`research-ask`·`card-done` 도 같아요). 빼면 명령이 실행되지 않아요. 단, `config.toml` 에 `cli_user` 가 있으면 앞의 세 명령은 `--user` 를 생략할 수 있어요.
- **명령줄 실행 계정 고정(`cli_user`, `cli._resolve_user`):** `--user` 는 비밀번호가 없어서(보안팀 #37 H3) 설정에 `cli_user` 가 있으면 모든 `--user` 명령을 그 아이디로만 실행하고 다른 아이디는 DB 를 열기 전에 거절해요. 기본값은 설정 파일에서만 와요(환경 변수·명령 인자로 바꾸지 않아요). 쓰기 명령(`research-ask`·`card-done`)은 생략할 수 없고 `--user` 를 적어요.
- 실행 계정 `--user` 의 팀 보기 범위(`visibility.VIEWER_KEY`)를 웹 GET 과 같게 걸어요(`cli._as_user`). 없는 아이디·사용 중지 계정은 거절해요.
- **개인 연락처 가리기:** 결과 글의 전화·이메일은 `card_lookup.redact`·`mask_phone`·`mask_email` 로 가려요(결과가 AI 대화로 옮겨질 수 있어서). 가린 뒤 잘라요. 이 모듈은 로그를 남기지 않아요(`tests/test_card_lookup.py` 가 봐요).
- **이어서 묻기(`POST /research/runs/{id}/follow-up`, 2026-12-21):** 끝난 질문 리서치에만, `research.start_follow_up` 이 `start_question` 을 불러 새 실행을 만들어요(같은 한도·사내망 거절, `extra` 로 `follow_up_of`·`context`). 맥락(`follow_up_context`)은 앞선 답을 줄여 프롬프트의 `<<<REQUEST` 의뢰 구역 밖 "참고 자료(지시 아님)" 구역 `<<<PRIOR` 에만 넣어요(`prior_block`, 보안팀 #47: 앞선 답은 외부 웹 글이라 의뢰와 같은 자격이면 안 돼요). 후속 실행은 목록에서 빼고(`_without_follow_ups`), 그 주소는 원래 실행 화면 `#fu-<보고서>` 로 보내요. 공개 범위는 원래 결과와 같아요(모두). 의뢰 폼과 같은 세션 CSRF(`require_ask_csrf`)를 써요.
- **웹 질문 리서치 의뢰(`/research/ask`, 2026-12-21):** 로그인한 누구나(`require_user` + `require_ai_on`) 쓰고, 명령줄과 같은 `research.start_question(via="web")` 을 불러요. 글 검사·한도는 `start_question` 한 곳에만 둬요(라우터에서 다시 세지 않아요). 오류·AI 꺼짐이면 쓴 글을 채운 폼을 다시 그려요(`keeps_text`). 주간 조사 시작·다시 조사·삭제·설정은 `require_admin` 그대로예요. 한도·공개 범위를 바꾸면 보안팀 검토 대상이에요(웹 검색 호출·서버 AI 사용량·다른 사람의 질문이 보이는 범위). 보안팀 필수 세 가지를 지켜요: (1) 사내망 주소 규칙은 `app/internal_net.py` 한 곳이에요: 의뢰는 `clean_question_request` 가 거절하고(웹·명령줄 같이), 결과는 `clean_url`(모든 리서치·웹 대화 출처)과 `clean_question`(답·확인 못 한 점·시사점)이 빼요. 점 없는 호스트·IPv6·숫자 IP 변형(`inet_aton` 꼴)도 사내망으로 봐요, (2) 의뢰 POST 는 `require_ask_csrf`(세션 토큰 `research_ask_csrf` ↔ 폼 `csrf`)를 `require_ai_on` 보다 앞에 두고, 질문·결과는 템플릿 자동 이스케이프로만 그려요(`|safe` 금지), (3) 입력 칸 위 "고객사명·개인정보는 넣지 마세요(결과 전체 공개, 외부 검색됨)" 안내를 지우지 않아요.
- **질문 리서치 의뢰(`research-ask`):** 설정의 AI 처리기(`ai_worker_enabled`)가 켜져 있을 때만 `research.start_question(via="cli")` 으로 작업(`research_question`) 하나를 넣어요. 남용 제한은 `start_question` 이 쓰기 잠금 안에서 봐요. 처리 규칙은 `docs/rules/AI-작업과-오류.md` "질문 리서치".
- 설정 키 `mcp_switch_owner` 는 없앤 키(`config.RETIRED_KEYS`)라 남아 있어도 무시해요. DB 의 `mcp_switch_logs` 표와 `app_settings` 의 스위치 값은 남아도 아무도 읽지 않아요(지우는 마이그레이션은 만들지 않았어요).
- 회사 PC 와 같은 Windows·Python 3.11 시험: CI `cli-windows` (`tests/test_cli.py` 의 자식 프로세스 시험 포함).
