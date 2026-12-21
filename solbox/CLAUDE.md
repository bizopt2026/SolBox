@AI-AGENTS.md

# Claude Code 전용 (솔박스)

코딩·작업 규칙은 위 `AI-AGENTS.md`가 원본이에요. 여기에는 Claude Code 에만 해당하는 것만 둬요. 규칙이 겹치면 `AI-AGENTS.md`가 먼저예요.

- 2026-12-13까지 이 파일에 있던 폴더·실행·테스트·화면 틀·올리기 구조·온톨로지·꼭 지킬 규칙·영역별 규칙·문서 목록은 `AI-AGENTS.md`(모듈 목록은 `ARCHITECTURE.md` 3번)로 옮겼어요. 다른 문서가 "`CLAUDE.md` 의 ○○ 구역"을 가리키면 `AI-AGENTS.md` 의 같은 이름 구역을 봐요.

## 스킬

- **화면 작업 스킬(impeccable):** 화면을 새로 짜거나 다듬을 때 impeccable 스킬은 `PRODUCT.md`(사용자·목적·원칙)와 `DESIGN.md`(토큰·구성 요소, 정본은 `app.css`·`_macros.html`·`CODE_TONES`), 곁 파일 `.impeccable/design.json` 을 읽어요. 스킬이 `DESIGN.md` 나 토큰·구성 요소를 고치면 같은 값을 `DESIGN-SYSTEM.md` 와 `docs/디자인컨셉.md` 에도 넣어요.
- **설계·계획 스킬(superpowers):** 설계·계획 문서는 `docs/superpowers/specs/`·`docs/superpowers/plans/` 에 둬요. 스킬의 작업 폴더 `.superpowers/` 는 `.gitignore` 에 있어 올라가지 않아요.

## 솔박스 명령줄 (회사 PC 의 Claude Code 용, MCP 는 2026-12-16 없앰)

솔박스 MCP 서버(`python -m app.mcp_server`)는 2026-12-16 없앴어요(사용자 결정: 회사망에서 휴대폰 연결이 안 되고 PC 에서만 쓰므로 웹 화면과 명령줄로 충분). 조회·고치기·등록은 솔박스 웹 화면에서 하고, MCP 에만 있던 두 기능은 명령줄로 옮겼어요. 회사 PC 의 Claude Code 는 아래 명령을 Bash/PowerShell 로 부르면 돼요(솔박스 폴더 `C:\Apps\SolBox\solbox` 에서, 설정은 `SOLBOX_CONFIG` 또는 그 폴더의 `config.toml`).

```powershell
# 명함 확인 (읽기만): 담당자·고객·파트너 + 활동 기록. 전화·이메일은 가려서 보여요
python -m app.cli contact-find --user <솔박스 아이디> --name 홍길동 --company KT --phone 010-1234-5678 --email hong@kt.com
python -m app.cli contact-history --user <솔박스 아이디> 고객 12
# 질문 리서치 의뢰: 서버의 AI 가 웹에서 질문별로 조사해 리서치 화면에 저장 (서버가 켜져 있어야 해요)
python -m app.cli research-ask --user <솔박스 아이디> --topic "EdgeDC 사업 검토" --question "KT클라우드의 모듈형 DC 계획은?" --question "가스터빈 자가발전 제도는?" --due 2026-12-18
# 명함 수신함 등록 대기 (켰을 때): 목록(가림·후보·등록 구분 제안·웹 주소) → 사용자가 웹에서 등록 → 처리 표시
python -m app.cli card-pending --user <솔박스 아이디>
python -m app.cli card-done --user <솔박스 아이디> 3 등록함   # 또는 넘김
```

- `--user` 의 **팀 보기 범위**로 보이고(웹과 같음), 의뢰는 그 사람 이름으로 남아요. 없는 아이디·사용 중지 계정은 거절해요.
- 명함 확인 (`app/card_lookup.py`): 전화 숫자만·끝 7자리, 이메일 소문자, 회사 정규형·다른 이름·KT≈케이티·메일 도메인으로 찾아요. 없으면 등록 구분 제안(`card_lookup.classify`: 지자체·공공기관·KT → 고객, 나머지 → 사용자에게 물어봄). **등록은 하지 않아요:** 사용자가 확인한 뒤 웹 화면에서 등록해요.
- 질문 리서치 (`research.start_question`, `via="cli"`; 웹 화면 `/research/ask` 는 `via="web"`, 2026-12-21부터 로그인한 누구나): 주제 100자, 질문 1~5개·각 300자, 합쳐 1500자, 기한 YYYY-MM-DD(오늘~90일). 진행 중 한 사람 2건·전체 5건, 한 사람 하루 10건. `ai_worker_enabled` 가 꺼져 있으면 거절해요. 결과는 웹 리서치 화면에서 봐요.
- 명함 수신함 (`app/card_inbox.py`, 기본 꺼짐): 바깥 수신함(card-inbox, Contacts 저장소)에서 명함을 가져오는 것은 **웹 서버의 스케줄러만** 해요 (`card_inbox_url` 이 있을 때 10분마다, 나가는 https 만, 토큰은 Windows 자격 증명 관리자 `SolBox/card-inbox`). 넣고 커밋한 뒤에만 수신함에 지우라고(ack) 해요. 로그·상태(`app_settings.card_inbox_status`)에는 건수·시각·오류 종류만. 등록 대기 (`app/card_pending.py`): `card-pending` 은 읽기만, **등록은 사용자가 확인한 뒤 웹 화면에서** 하고 `card-done` 으로 '등록함'(그 사람이 솔박스에 있어야 받음)·'넘김' 을 표시해요. 처리하면 명함 내용을 지워요.
- 사내망에서 웹 검색이 되는지 시험 의뢰 1건으로 확인하는 법은 `docs/운영가이드.md` 16번이에요.

## Claude CLI 호출 메모

앱이 부르는 Claude CLI 와 이 세션의 Claude Code 는 다른 실행이에요. 앱 쪽 규칙(도구 분리, `file_scope`, 시험에서 실제 CLI 를 부르지 않기)은 `AI-AGENTS.md` 4번·7번 "올리기 구조"에 있어요.

- 앱은 `app/ai/runner.py` 의 `ClaudeRunner` 로 `<claude_cmd> -p --output-format json`(답을 흘려 보이는 곳은 `stream-json --verbose --include-partial-messages`) `--allowedTools <허용> --tools <도구> --strict-mcp-config` 를 띄우고, 프롬프트는 표준 입력으로 넘겨요. 실행 명령은 `config.toml` 의 `claude_cmd`(기본 `["claude"]`)예요.
- 허용 도구 목록(`FILE_TOOLS`·`WEB_TOOLS`)은 보안 경계예요. 도구를 더하면 경계가 넓어져요.
- 실제 CLI 동작(권한 규칙, 로그인, Windows)은 회사 PC 에서만 확인할 수 있어요. 확인 목록은 `README.md` "실제 Claude CLI 수동 확인 목록"이에요.

## 작업 지시서

- `docs/서버이관_Claude용.md` 는 서버 PC에 설치된 Claude Code 가 읽고 그대로 실행하는 작업 지시서예요.
