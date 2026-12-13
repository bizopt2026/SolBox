@AI-AGENTS.md

# Claude Code 전용 (솔박스)

코딩·작업 규칙은 위 `AI-AGENTS.md`가 원본이에요. 여기에는 Claude Code 에만 해당하는 것만 둬요. 규칙이 겹치면 `AI-AGENTS.md`가 먼저예요.

- 2026-12-13까지 이 파일에 있던 폴더·실행·테스트·화면 틀·올리기 구조·온톨로지·꼭 지킬 규칙·영역별 규칙·문서 목록은 `AI-AGENTS.md`(모듈 목록은 `ARCHITECTURE.md` 3번)로 옮겼어요. 다른 문서가 "`CLAUDE.md` 의 ○○ 구역"을 가리키면 `AI-AGENTS.md` 의 같은 이름 구역을 봐요.

## 스킬

- **화면 작업 스킬(impeccable):** 화면을 새로 짜거나 다듬을 때 impeccable 스킬은 `PRODUCT.md`(사용자·목적·원칙)와 `DESIGN.md`(토큰·구성 요소, 정본은 `app.css`·`_macros.html`·`CODE_TONES`), 곁 파일 `.impeccable/design.json` 을 읽어요. 스킬이 `DESIGN.md` 나 토큰·구성 요소를 고치면 같은 값을 `DESIGN-SYSTEM.md` 와 `docs/디자인컨셉.md` 에도 넣어요.
- **설계·계획 스킬(superpowers):** 설계·계획 문서는 `docs/superpowers/specs/`·`docs/superpowers/plans/` 에 둬요. 스킬의 작업 폴더 `.superpowers/` 는 `.gitignore` 에 있어 올라가지 않아요.

## Claude CLI 호출 메모

앱이 부르는 Claude CLI 와 이 세션의 Claude Code 는 다른 실행이에요. 앱 쪽 규칙(도구 분리, `file_scope`, 시험에서 실제 CLI 를 부르지 않기)은 `AI-AGENTS.md` 4번·7번 "올리기 구조"에 있어요.

- 앱은 `app/ai/runner.py` 의 `ClaudeRunner` 로 `<claude_cmd> -p --output-format json`(답을 흘려 보이는 곳은 `stream-json --verbose --include-partial-messages`) `--allowedTools <허용> --tools <도구> --strict-mcp-config` 를 띄우고, 프롬프트는 표준 입력으로 넘겨요. 실행 명령은 `config.toml` 의 `claude_cmd`(기본 `["claude"]`)예요.
- 허용 도구 목록(`FILE_TOOLS`·`WEB_TOOLS`)은 보안 경계예요. 도구를 더하면 경계가 넓어져요.
- 실제 CLI 동작(권한 규칙, 로그인, Windows)은 회사 PC 에서만 확인할 수 있어요. 확인 목록은 `README.md` "실제 Claude CLI 수동 확인 목록"이에요.

## 작업 지시서

- `docs/서버이관_Claude용.md` 는 서버 PC에 설치된 Claude Code 가 읽고 그대로 실행하는 작업 지시서예요.
