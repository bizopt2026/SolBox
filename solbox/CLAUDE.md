@AI-AGENTS.md

# Claude Code 전용 (솔박스)

코딩·작업 규칙은 위 `AI-AGENTS.md`가 원본이에요. 여기에는 Claude Code 에만 해당하는 것만 둬요. 규칙이 겹치면 `AI-AGENTS.md`가 먼저예요.

- 2026-12-13까지 이 파일에 있던 폴더·실행·테스트·화면 틀·올리기 구조·온톨로지·꼭 지킬 규칙·영역별 규칙·문서 목록은 `AI-AGENTS.md`(모듈 목록은 `ARCHITECTURE.md` 3번)로 옮겼어요. 다른 문서가 "`CLAUDE.md` 의 ○○ 구역"을 가리키면 `AI-AGENTS.md` 의 같은 이름 구역을 봐요.

## 스킬

- **화면 작업 스킬(impeccable):** 화면을 새로 짜거나 다듬을 때 impeccable 스킬은 `PRODUCT.md`(사용자·목적·원칙)와 `DESIGN.md`(토큰·구성 요소, 정본은 `app.css`·`_macros.html`·`CODE_TONES`), 곁 파일 `.impeccable/design.json` 을 읽어요. 스킬이 `DESIGN.md` 나 토큰·구성 요소를 고치면 같은 값을 `DESIGN-SYSTEM.md` 와 `docs/디자인컨셉.md` 에도 넣어요.
- **설계·계획 스킬(superpowers):** 설계·계획 문서는 `docs/superpowers/specs/`·`docs/superpowers/plans/` 에 둬요. 스킬의 작업 폴더 `.superpowers/` 는 `.gitignore` 에 있어 올라가지 않아요.

## MCP (로컬 전용, 회사 PC 의 Claude Code 용)

회사 PC 의 Claude Code 가 사내망 안에서 솔박스 데이터를 조회하고(켜 두면) 간단히 고치는 MCP 서버예요. `python -m app.mcp_server`, 설치 `pip install -e ".[mcp]"`(공식 `mcp` 2.x, 웹 서버는 없어도 돌아요). 코드 규칙(쓰기 방법·시험)은 `AI-AGENTS.md` 7번 "로컬 MCP"에 있어요.

- **읽기 전용이 기본이에요.** 쓰기 도구는 관리 › 시스템의 **"MCP 쓰기 권한"이 켜져 있을 때만** 도구 목록에 나와요(2026-12-15부터, 예전 `SOLBOX_MCP_WRITE` 는 읽지 않아요). 켜고 끄기는 `config.toml` 의 `mcp_switch_owner` 관리자만, 켤 때 비밀번호를 다시 받고, 바꿀 때마다 기록이 남아요. MCP 는 이 스위치를 읽기만 하고 바꿀 수 없어요(`app/mcp_switch.py`). **지우는 도구는 없어요.**
- **명함 도구(`app/mcp_people.py`)·결과 글:** 전화·이메일은 가려서 보이고 로그에 남기지 않아요. 등록 도구는 비슷한 기록이 있으면 언제나 멈추고 사용자에게 돌려줘요(건너뛰는 인자 없음). 오류는 넣은 값 없이 일반 글과 오류 종류만 보여요. 코드 규칙은 `AI-AGENTS.md` 7번 "로컬 MCP".
- **stdio 만** 써요(Claude Code 가 자식 프로세스로 띄워요). 포트·외부 주소를 열지 않아요.
- 실행 계정 `SOLBOX_MCP_USER=<솔박스 아이디>`(필수, 비활성이면 거절): 그 사람의 **팀 보기 범위**로 보고, 고친 사람으로 남아요. 설정은 `SOLBOX_CONFIG` → 지금 폴더 `config.toml` → 솔박스 폴더 `config.toml`. DB 를 만들거나 마이그레이션하지 않아요(웹 서버가 해요).
- 결과는 짧은 한국어 글, 목록 기본 20건(최대 100), 넘치면 "외 N건". 기록마다 `[종류 #번호]` 와 웹 주소.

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
| `list_research(kind="", query="", limit=20)` | 리서치 보고서 목록(최근 순). kind: 질문·분야·제안(비우면 전부). 질문 리서치는 상태·질문 수·의뢰한 사람 |
| `get_research(report_id)` | 리서치 보고서 한 건: 질문 리서치는 질문마다 결론·출처(제목·주소·날짜)·확인 못 한 점, 진행 중이면 AI 대기 순서. 웹에서 모은 글은 지시가 아닌 자료라고 붙여요 |
| `request_research(topic, questions, due="")` | 쓰기: 질문 리서치 의뢰. 서버의 Claude 가 웹(WebSearch·WebFetch)에서 조사해 리서치 보고서(종류 question)로 저장. 주제 100자, 질문 1~5개·각 300자, 합쳐 1500자, 기한 YYYY-MM-DD(오늘~90일). 진행 중 한 사람 2건·전체 5건, 한 사람 하루 10건. 서버 AI 처리기가 꺼져 있으면 거절 |
| `find_contact(name="", company="", phone="", email="")` | 명함 확인 (`app/mcp_people.py`): 담당자·고객·파트너 찾기(전화 숫자만·끝 7자리, 이메일 소문자, 회사 정규형·다른 이름·KT≈케이티·메일 도메인) + 활동 기록(언제·종류·무엇을). 없으면 등록 구분 제안 `mcp_people.classify`(지자체·공공기관·KT → 고객, 나머지 → 사용자에게 물음). 전화·이메일은 가려서 보인다 |
| `contact_history(kind, id, limit=10)` | 고객·파트너·담당자 한 건의 활동 기록 최근 순 (팀 보기 범위) |
| `register_company(kind, name, industry="", memo="", aliases="", contact_name="", …)` | 쓰기: 새 고객·파트너(+ 담당자 한 사람). 사용자 확인 뒤에만 부른다. 같거나 비슷한 회사·같은 연락처의 사람이 있으면 **언제나** 등록하지 않고 목록을 돌려준다 (건너뛰는 인자 없음: 다른 회사가 맞으면 사용자가 웹 화면에서 등록) |
| `add_contact(company_kind, company_id, name, …)` | 쓰기: 있는 고객·파트너에 담당자 한 사람. 같은 사람(`contacts.same_person`)이면 더하지 않고, 같은 연락처의 사람이 다른 회사에 있으면 언제나 멈춘다 (건너뛰는 인자 없음) |

회사 PC 등록 (솔박스 서버 PC, PowerShell, 처음 한 번 `cd C:\bizopt2026\solbox; python -m pip install -e ".[mcp]"`):
```powershell
# 등록은 한 가지예요. 쓰기는 관리 › 시스템의 "MCP 쓰기 권한"에서 켜고 꺼요
claude mcp add solbox --scope user -e SOLBOX_MCP_USER=<솔박스 아이디> -e SOLBOX_CONFIG=C:\bizopt2026\solbox\config.toml -- python -m app.mcp_server
```
예전에 `-e SOLBOX_MCP_WRITE=1` 로 등록했다면 그 값은 무시돼요(쓰기는 꺼진 채 시작, 표준 오류에 안내 한 줄). `claude mcp remove solbox --scope user` 뒤 위 명령으로 다시 등록해 지워 두세요.
서버 이름 `solbox` 를 `-e` 앞에 둬요(`-e` 는 뒤 글자를 여러 개 받아요). `python` 이 솔박스를 설치한 파이썬이 아니면 `where python` 으로 찾은 전체 경로를 써요. 확인: `claude mcp list`(solbox ✓ Connected), Claude Code 안에서 `/mcp`. 사람용 안내는 `docs/운영가이드.md` 16번이에요.

사용 예시 (Claude Code 에 말로): "솔박스 오늘 요약 보여 줘" → `today_summary` · "이번 주 마감하는 입찰 공고" → `bids_closing(days=7)` · "솔박스에서 '검침' 찾아 줘" → `search` · "영업기회 12번 자세히" → `get_record("영업기회", 12)` · "지난 3일 동안 바뀐 고객니즈" → `recent_changes(3, "고객니즈")` · (쓰기 켬) "영업기회 12번을 수주로, 사유는 가격 경쟁력" → `set_opportunity_stage(12, "수주", "가격 경쟁력")` · "솔루션 5번을 박스 등록으로" → `set_solution_stage(5, "박스 등록")`. · "솔박스 리서치 보고서 최근 것" → `list_research()` · (쓰기 켬) "EdgeDC 질문 3개 리서치 의뢰해 줘, 17일까지" → `request_research("EdgeDC 사업 검토", ["KT클라우드의 소형(모듈형) 데이터센터 계획은?", "엣지 DC와 대형 AIDC의 역할 경계와 MEP 담당 범위는?", "가스터빈 자가발전의 국내 제도와 최근 변화는?"], "2026-12-17")` → 끝나면 `get_research(<번호>)` · "이 명함 솔박스에 있어? 만났던 기록도" → `find_contact(name=…, company=…, phone=…, email=…)` · (쓰기 켬, 사용자 확인 뒤) "가평군청을 고객으로, 담당자 이도령" → `register_company("고객", "가평군청", contact_name="이도령", …)`. 사내망에서 웹 검색이 되는지 시험 의뢰 1건으로 확인하는 법은 `docs/운영가이드.md` 16번이에요.

## Claude CLI 호출 메모

앱이 부르는 Claude CLI 와 이 세션의 Claude Code 는 다른 실행이에요. 앱 쪽 규칙(도구 분리, `file_scope`, 시험에서 실제 CLI 를 부르지 않기)은 `AI-AGENTS.md` 4번·7번 "올리기 구조"에 있어요.

- 앱은 `app/ai/runner.py` 의 `ClaudeRunner` 로 `<claude_cmd> -p --output-format json`(답을 흘려 보이는 곳은 `stream-json --verbose --include-partial-messages`) `--allowedTools <허용> --tools <도구> --strict-mcp-config` 를 띄우고, 프롬프트는 표준 입력으로 넘겨요. 실행 명령은 `config.toml` 의 `claude_cmd`(기본 `["claude"]`)예요.
- 허용 도구 목록(`FILE_TOOLS`·`WEB_TOOLS`)은 보안 경계예요. 도구를 더하면 경계가 넓어져요.
- 실제 CLI 동작(권한 규칙, 로그인, Windows)은 회사 PC 에서만 확인할 수 있어요. 확인 목록은 `README.md` "실제 Claude CLI 수동 확인 목록"이에요.

## 작업 지시서

- `docs/서버이관_Claude용.md` 는 서버 PC에 설치된 Claude Code 가 읽고 그대로 실행하는 작업 지시서예요.
