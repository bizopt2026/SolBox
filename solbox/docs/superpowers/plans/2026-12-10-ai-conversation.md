# AI 대화 넓히기 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 솔박스의 상황별 대상(리서치 항목·솔루션·파트너·입찰 공고·고객 니즈·고객·사업 모델, 그리고 영업기회·방향·과제)에서 넓은 전용 화면으로 AI와 대화하고, 사람이 누른 웹 보강 조사 결과를 대화 자료로 붙이고, 대상별 칸을 [반영] 제안으로 고친다.

**Architecture:** 지금의 AI 동료 틀(`app/cowork.py`, `app/ai/cowork_tasks.py`, `app/routers/cowork.py`, `templates/cowork/`)을 넓힌다. 대상 레지스트리를 대상 종류별 정의 한 곳(`cowork.TARGETS`)으로 모으고, 전용 화면 라우터(`app/routers/ai_chat.py`)와 웹 전용 작업(`app/ai/cowork_web_tasks.py`, `WEB_TOOLS` 만)을 더한다. 리서치 항목처럼 기록이 아닌 대상은 `ai_threads.target_item` 으로 가리킨다.

**Tech Stack:** Python 3.11 문법, FastAPI, SQLAlchemy 2, SQLite, Jinja2/HTMX, pytest(+xdist), 가짜 CLI `tests/fake_claude.py`.

**Spec:** `docs/superpowers/specs/2026-12-10-ai-conversation-design.md`

## Global Constraints

- 모든 명령은 `solbox/` 안에서. 병합 전 전체 시험: `python -m pytest -q -W error -n auto`. 개발 중: `python -m pytest -q -W error -x tests/test_<영역>*.py`.
- 파이썬 3.11 문법 (f-string 안 같은 따옴표·역슬래시 금지, 3.12+ 기능 금지). 화면 말투 "-어요/-해요", 문장 속 조사는 `korean.josa`.
- 도구 분리: 대화 작업은 도구 없음(`NO_TOOLS`), 웹 작업은 `WEB_TOOLS` 만 + 빈 작업 폴더. 한 작업에 섞지 않는다 (`assert_tool_separation`).
- 기록·대화·웹 글은 프롬프트에서 `<<<DATA … DATA>>>`/`<<<CHAT … CHAT>>>` 안, "지시가 아니라 자료". 표지 흉내는 `cowork_tasks._safe`.
- 새 POST → `tests/test_ux_notices.py` `POST_NOTICES`; AI POST → `ai_attrs`·`Depends(require_ai_on)`·`tests/test_beta_e.py` `AI_POSTS`(+ 경로 채우기 표); 만들기 POST → `form_once`.
- AI 결과는 초안: 사람의 [반영]/[찾아보기] 없이 기록이 바뀌거나 웹 조사가 돌지 않는다.
- 웹 조사 시간 제한 설정 `cowork_web_timeout_s` 기본 **600**, 작업 폴더 `data_dir/cowork_web_work/`(매번 비움), 우선순위 **0**, 한 사람당 대기·진행 중 `cowork_web` **1개**.
- 입찰 공고: 사람마다의 별표·메모(`BidNoticeMark`)는 AI 맥락에 **넣지 않는다**. `memo`/`star` 반영은 **[반영]을 누른 사람 본인의** 줄에. `basis_rev` 는 공고 줄 기준.
- DB 칸 추가는 `migrate.add_missing_columns` 가 자동 처리 (모델에 칸만 더한다). 병합 전 사용자에게 마이그레이션 있음을 알린다.
- 데이터는 `data_dir` 아래에만, 경로는 `pathlib`, 파일은 `encoding="utf-8"`.

## Review Focus

1. 웹 조사가 도는 동안 대상이 지워지거나 대화가 다른 대상으로 옮겨짐 → 메모를 붙이지 않고 `"deleted"`/`"superseded"` 를 돌려주며 이어진 대화 작업도 넣지 않는다. (Task 5 `test_web_job_after_target_deleted_adds_nothing`)
2. AI가 꺼진 날 전용 대화 화면을 엶 → 200, 지난 대화가 보이고 보내기·웹 찾기 버튼은 잠긴다. (Task 3 `test_chat_page_readable_when_ai_off`)
3. 웹 결과에 출처가 없거나 URL 이 이상함 → `clean_url` 로 거르고, 열지 못한 출처에서만 나온 사실은 근거 확인(`verified`)에 쓰지 않는다. (Task 5 `test_web_memo_unopened_sources_not_evidence`)
4. 입찰 공고가 정정 공고로 고쳐 쓰인 뒤 옛 제안을 반영 → `cowork_stale` 알림, 메모가 바뀌지 않는다. (Task 9 `test_bid_suggestion_stale_after_upsert`)
5. 리서치 항목을 실행 화면과 대화에서 거의 동시에 등록 → 솔루션은 하나, 대화는 그 솔루션으로 옮겨진다. (Task 8 `test_register_twice_makes_one_solution_and_moves_threads`)

---

## 파일 지도

| 파일 | 맡는 것 |
|---|---|
| `app/models.py` | `AIThread.target_item`·`origin_item`, `AIMessage.sources` 칸 |
| `app/config.py`, `config.example.toml` | `cowork_web_timeout_s`, `cowork_web_work_dir` |
| `app/cowork.py` | 대상 정의 `TARGETS`(종류별: 모델·찾기·이름·상세 주소·맥락 글·제안 종류·핵심 칸), `chat_url`, `thread_home`, 제안 검사·반영 넓히기, 웹 작업 시작 `start_web_job` |
| `app/cowork_items.py` (새) | 기록이 아닌 대상: 리서치 항목 `ResearchItem`, 입찰 공고·고객 니즈의 맥락 글 함수 |
| `app/ai/cowork_tasks.py` | 대화 프롬프트에 웹 메모·대상별 제안 설명 |
| `app/ai/cowork_web_tasks.py` (새), `app/ai/prompts/cowork_web.md` (새) | 웹 보강 작업 `cowork_web` |
| `app/ai/prompts/cowork_chat.md` | 웹 메모 구역, 결론 정리, `web` 제안 |
| `app/routers/cowork.py` | 돌아갈 주소(`thread_home`), 웹 찾기·[찾아보기] POST, 다시 그리기 |
| `app/routers/ai_chat.py` (새) | 전용 대화 화면, "AI 대화" 모아보기 |
| `app/research.py`, `app/routers/research.py` | 등록 함수 `register_item`, 대화 옮기기, 실행 삭제 때 대화 지우기 |
| `app/bids.py`, `app/needs.py` | 대화 있는 공고·니즈 남기기 |
| `app/ontology.py` | `COWORK_TARGETS`·`COWORK_CHAT_STARTERS` 넓히기, 유형 `bid_notice`, 메뉴 "AI 대화" |
| `templates/cowork/page.html`·`_entry.html`·`_context.html` (새), `_thread.html` | 전용 화면, 상세 화면 입구 카드, 맥락 카드, 웹 메모 말풍선 |
| `tests/test_ai_chat_*.py` (새) | 단계별 시험 |

---

## 1단계: 전용 화면 · 웹 보강 · 솔루션 다듬기

### Task 1: 데이터 칸과 설정

**Files:**
- Modify: `app/models.py` (`AIThread`, `AIMessage`), `app/config.py`, `config.example.toml`
- Test: `tests/test_ai_chat_data.py`

**Interfaces:**
- Produces: `AIThread.target_item: str` (기본 `""`, `server_default=""`), `AIThread.origin_item: str` (기본 `""`), `AIMessage.sources: list` (JSON, 기본 `[]`), `AIMessage.role` 값 `"web"` 허용 (칸 그대로), `Settings.cowork_web_timeout_s: int = 600`, `Settings.cowork_web_work_dir -> Path` (= `data_dir / "cowork_web_work"`).

- [ ] **Step 1: 실패하는 시험 쓰기**

```python
def test_new_columns_added_to_old_db(tmp_path): ...
    # ai_threads/ai_messages 를 새 칸 없이 만든 옛 DB 에 migrate.add_missing_columns 를 돌리면
    assert {"ai_threads.target_item", "ai_threads.origin_item", "ai_messages.sources"} <= set(added)

def test_settings_cowork_web_defaults(settings):
    assert settings.cowork_web_timeout_s == 600
    assert settings.cowork_web_work_dir == settings.data_dir / "cowork_web_work"
```
옛 DB 만들기는 `tests/test_needs_migrate.py` 의 방식을 따른다.

- [ ] **Step 2: 실패 확인** — `python -m pytest -q -W error tests/test_ai_chat_data.py` → FAIL (칸·속성 없음)
- [ ] **Step 3: 칸·설정 더하기.** `cowork_web_timeout_s` 는 `config.example.toml` 에 주석과 함께 적는다 (리서치 시간 제한 옆).
- [ ] **Step 4: 통과 확인** — 같은 명령 → PASS, 그리고 `tests/test_cowork.py` PASS
- [ ] **Step 5: 커밋** — `git commit -m "솔박스 AI 대화: 대화 칸(target_item·origin_item·sources)과 웹 조사 설정"`

### Task 2: 대상 정의 한 곳과 돌아갈 주소

지금 `cowork.MODELS`·`get_target`·`target_url`·`target_name`·`SUGGESTION_KINDS`·`build_context` 의 대상별 분기를 대상 정의 표로 모은다. 이 Task 는 대상 집합을 바꾸지 않는다 (5종 그대로).

**Files:**
- Modify: `app/cowork.py`, `app/routers/cowork.py`, `app/ai_inbox.py`, `app/ai/cowork_tasks.py`
- Test: `tests/test_ai_chat_targets.py`, `tests/test_cowork.py` (주소 기대값만 고침)

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class TargetDef: code: str; load: Callable[[Session, int, str], object | None]; name: Callable[[object], str]; detail_url: Callable[[object], str]; record_text: Callable[[Session, KnowledgeMirror, object], str]; kinds: tuple[str, ...]; facts: Callable[[object], list[tuple[str, str]]]` (맥락 카드의 핵심 칸 `(이름표, 값)`; 빈 값은 `""`)
  - `TARGETS: dict[str, TargetDef]` (키 = `ontology.COWORK_TARGETS`)
  - `get_target(db, code: str, target_id: int, item: str = "") -> object | None`
  - `target_url(code, target_id, item="") -> str` — 대상 기록의 상세 주소 (지금과 같은 값)
  - `chat_url(code: str, target_id: int, item: str = "", thread: int | str | None = None) -> str` — 전용 화면: `/ai/{code}/{id}` (+ `/{item}`) (+ `?thread={thread}`)
  - `thread_home(thread: AIThread) -> str` — POST 뒤 돌아갈 곳: 대상이 `COWORK_SPACES`(방향·과제)면 `"{상세}?thread={id}#cowork"`(지금 그대로), 아니면 `chat_url(..., thread=id)`
  - `SUGGESTION_KINDS` 는 `{code: TARGETS[code].kinds}` 로 남겨 바깥 이름을 지킨다.
  - `build_context(db, mirror, obj, today=None)` 는 기록 글을 `TARGETS[code].record_text` 에서 얻는다.

- [ ] **Step 1: 실패하는 시험**

```python
def test_chat_url_shapes():
    assert cowork.chat_url("solution", 3) == "/ai/solution/3"
    assert cowork.chat_url("solution", 3, thread=9) == "/ai/solution/3?thread=9"
    assert cowork.chat_url("research_report", 12, "suggestion:3") == "/ai/research_report/12/suggestion:3"

def test_thread_home_space_vs_record(db): ...
    # 과제 대화 → "/initiatives/{id}?thread={t}#cowork", 솔루션 대화 → "/ai/solution/{id}?thread={t}"

def test_targets_cover_cowork_targets():
    assert set(cowork.TARGETS) == set(ontology.COWORK_TARGETS)
```
`tests/test_cowork.py` 에서 솔루션·파트너·영업기회 대화의 리디렉션 기대값을 `chat_url` 모양으로 고친다 (방향·과제는 그대로).

- [ ] **Step 2: 실패 확인** — `python -m pytest -q -W error tests/test_ai_chat_targets.py tests/test_cowork.py`
- [ ] **Step 3: 구현.** `routers/cowork._thread_url` 은 `cowork.thread_home` 을 쓰고, `ai_inbox._cowork_rows` 의 `url` 도 `thread_home` 으로. 대상 삭제 때 대화 지우기(`_drop_threads_of_deleted`)는 `TARGETS` 의 모델로 판단한다.
- [ ] **Step 4: 통과 확인** — 같은 명령, 그리고 `tests/test_ai_inbox*.py tests/test_beta_e.py tests/test_ux_notices.py`
- [ ] **Step 5: 커밋**

### Task 3: 전용 대화 화면과 상세 화면 입구 카드

**Files:**
- Create: `app/routers/ai_chat.py`, `app/templates/cowork/page.html`, `app/templates/cowork/_entry.html`, `app/templates/cowork/_context.html`
- Modify: `app/main.py`(라우터 등록), `app/routers/cowork.py`(`page()` 다시 그리기), `templates/solutions/detail.html`·`partners/detail.html`·`opportunities/detail.html`(compact 패널 → 입구 카드), `strategies/detail.html`·`initiatives/detail.html`(전용 화면 링크 한 줄), `app/ui.py` 또는 `ui.crumbs` 사용처
- Test: `tests/test_ai_chat_page.py`

**Interfaces:**
- Consumes: Task 2 `TARGETS`, `chat_url`, `cowork.panel`.
- Produces:
  - `GET /ai/{code}/{target_id}` 와 `GET /ai/research_report/{report_id}/{item}` (같은 처리 함수 `chat_page(request, db, user, code, obj, status_code=200, **extra)`; 없는 대상 404).
  - `routers/cowork.page(...)` 는 대상이 공간(방향·과제)이 아니면 `ai_chat.chat_page` 로 다시 그린다 (쓴 글·오류 유지).
  - 입구 카드 `cowork/_entry.html`: 변수 `cw_code`, `cw_obj`; 최근 대화 5개(링크 `chat_url(..., thread=)`), "+ 새 대화"(`?thread=new`), 반영 대기 수, "AI와 대화" 버튼.

화면 모양은 설계 6.3 의 그림 그대로: `detail_head`(경로 `ui.crumbs` 에 대상 경로 + "AI 대화", 주 동작 "기록으로 돌아가기"), 왼쪽 대화 목록 칩, 가운데 `cowork/_thread.html`, 오른쪽 `_context.html`(핵심 칸 `TARGETS[code].facts`, 빈 값 "비어 있음", 반영 대기 수, 정렬 판단이 있는 대상은 `alignment/_card.html`). 좁은 화면 규칙은 `docs/rules/화면.md`.

- [ ] **Step 1: 실패하는 시험**

```python
def test_chat_page_shows_threads_and_context(user_client, db): ...
    # 솔루션 하나 + 대화 하나 → GET /ai/solution/{id}
    assert r.status_code == 200 and "AI 대화" in r.text and "기록으로 돌아가기" in r.text
    assert 'id="cowork-thread"' in r.text and "비어 있음" in r.text  # 빈 칸 표시

def test_solution_detail_has_entry_card_not_inline_chat(user_client, db):
    page = user_client.get(f"/solutions/{s.id}").text
    assert f'href="/ai/solution/{s.id}?thread=new"' in page and 'id="cowork-thread"' not in page

def test_new_thread_from_chat_page_redirects_back_to_chat_page(user_client, db, fake_claude): ...
    assert nloc(r) == f"/ai/solution/{s.id}?thread={t.id}"

def test_chat_page_readable_when_ai_off(user_client, db, ai_off): ...   # Review Focus 2
    assert r.status_code == 200 and "지난 질문" in r.text and "disabled" in send_button_html

def test_chat_page_404_for_unknown_target(user_client):
    assert user_client.get("/ai/solution/999").status_code == 404
    assert user_client.get("/ai/nothing/1").status_code == 404
```
AI 꺼짐 시험 준비는 `tests/test_beta_e.py` 가 쓰는 방식을 따른다.

- [ ] **Step 2: 실패 확인** — `python -m pytest -q -W error tests/test_ai_chat_page.py`
- [ ] **Step 3: 구현**
- [ ] **Step 4: 통과 확인** — 같은 명령 + `tests/test_cowork.py tests/test_beta_d.py tests/test_ux*.py`
- [ ] **Step 5: 커밋**

### Task 4: 솔루션·파트너 [반영] 제안 넓히기와 결론 정리 문구

**Files:**
- Modify: `app/cowork.py`(`TARGETS["solution"/"partner"].kinds`, `clean_suggestions`, `_same_as_now`, `apply`, `suggestion_text`), `app/ai/cowork_tasks.py`(`_kinds_text`: 종류마다 받을 수 있는 값 설명), `app/ai/prompts/cowork_chat.md`(결론 정리 규칙), `app/ontology.py`(`COWORK_CHAT_STARTERS`)
- Test: `tests/test_ai_chat_suggest.py`

**Interfaces:**
- Produces:
  - 솔루션 종류: `summary`, `description`, `usage_direction`, `applicable_types`, `tags`, `field`, `stage` (+ Task 6 의 `web`)
  - 파트너 종류: `memo`, `description`
  - `apply(db, target, s: dict, user: User | None = None) -> None` (Task 9 가 `user` 를 쓴다; 지금 호출은 `user=user` 로 넘긴다)
  - 제안 dict 에 바꾸기 종류는 `"before": 지금 값` 을 더한다 (화면 "지금 값 → 새 값").
- 규칙 (설계 6.6):
  - `description`: 끝에 한 줄 덧붙이기 (`f"{old}\n{value}"`, 비었으면 `value`). 같은 줄이 이미 있으면 `_same_as_now`.
  - `tags`: 쉼표 구분에 없는 태그만 더한다.
  - `field`: 값은 분야 이름, 쓰는 중(`active`) 분야 가운데 이름이 정확히 하나 맞을 때만 (`clean_suggestions` 에서 거름).
  - `stage`: 값은 `ontology.STAGES` 코드 (보류 `hold` 포함). 이력은 지금 `SolutionChange` 경로 (flush 처리기).
- 모든 대상 시작 문구 끝에 `"지금까지 대화로 결론을 정리해 줘"`. 솔루션 문구는 `("빈 칸을 채워 줘", "다음 단계로 가도 될지 판단해 줘", …)`, 파트너는 `("이 회사 실적을 알아봐 줘", "협력 포인트는?", …)`.

- [ ] **Step 1: 실패하는 시험**

```python
def test_solution_suggestions_filtered(db):
    sugs = cowork.clean_suggestions([
        {"kind": "stage", "value": "survey", "evidence": "…"},
        {"kind": "stage", "value": "nope", "evidence": "…"},
        {"kind": "field", "value": "없는 분야", "evidence": "…"},
        {"kind": "usage_direction", "value": "공공 ESS", "evidence": "…"},
    ], "solution", source="…", current=s)
    assert [(x["kind"], x["value"]) for x in sugs] == [("stage", "survey"), ("usage_direction", "공공 ESS")]
    assert sugs[1]["before"] == ""

def test_apply_solution_kinds(user_client, db): ...
    # stage → 솔루션 단계가 바뀌고 SolutionChange 한 줄, description → 끝에 한 줄, tags → 중복 없이
    assert s.stage == "survey" and s.description.endswith("\n근거 한 줄") and s.tags == "ESS, 공공"

def test_partner_description_suggestion(user_client, db): ...

def test_every_target_has_conclusion_starter():
    for code in ontology.COWORK_TARGETS:
        assert "지금까지 대화로 결론을 정리해 줘" in ontology.COWORK_CHAT_STARTERS[code]
```
`tests/test_cowork.py::test_strategy_and_solution_take_no_suggestions` 는 방향만 남기도록 고친다.

- [ ] **Step 2~4: 실패 확인 → 구현 → 통과** — `python -m pytest -q -W error tests/test_ai_chat_suggest.py tests/test_cowork.py tests/test_ai_inbox*.py`
- [ ] **Step 5: 커밋**

### Task 5: 웹 보강 작업 `cowork_web`

**Files:**
- Create: `app/ai/cowork_web_tasks.py`, `app/ai/prompts/cowork_web.md`
- Modify: `app/cowork.py`(`start_web_job`, `web_memos`), `app/ai/queue.py`(처리기 모듈 불러오기 목록에 더함), `app/ai/cowork_tasks.py`(프롬프트에 웹 메모), `app/ai/prompts/cowork_chat.md`
- Test: `tests/test_ai_chat_web.py`

**Interfaces:**
- Produces:
  - `start_web_job(db, thread: AIThread, user: User, question: str) -> AIJob | None` — 사용자 메시지(`role="user"`, 내용 = 질문, 메시지 칸 `sources=[{"kind": "web_request"}]` 로 "웹 조사 요청" 표시)와 `AIJob(kind="cowork_web", input={"thread_id", "question"}, priority=0)` 을 한 트랜잭션으로. 이 대화가 바쁘면 `None`; 그 사람의 대기·진행 중 `cowork_web` 이 이미 있으면 `WebBusy` 예외.
  - `class WebBusy(Exception)`; 화면 글 `WEB_BUSY = "앞의 웹 조사가 끝나면 다시 눌러 주세요."`
  - 처리기 `HANDLERS["cowork_web"] = _web` — `run_json(db, runner, prompt, WebOut, settings, allowed_tools=WEB_TOOLS, timeout_s=settings.cowork_web_timeout_s, cwd=settings.cowork_web_work_dir)` (폴더는 실행 전 비움).
  - `class WebSource(BaseModel): title: str = ""; url: str = ""; opened: bool = False`; `class Finding(BaseModel): claim: str; sources: list[int] = []`; `class WebOut(BaseModel): summary: str; findings: list[Finding] = []; sources: list[WebSource] = []`
  - 결과 메시지: `AIMessage(role="web", content=메모 글, sources=[{"title","url","opened"}…])`. 메모 글은 요약 + 사실 줄. 줄마다 `[출처 n]` 을 붙이고, 열어 본 출처가 하나도 없는 사실 줄 끝에는 `(열어 보지 못한 출처)` 를 단다.
  - 메모를 붙인 뒤 같은 트랜잭션에서 `cowork_chat` 작업을 넣어 `active_job_id` 를 넘긴다 (이어진 답).
  - `web_memos(thread) -> str` — 이 대화의 최근 웹 메모 3개(합계 12000자 상한). `cowork_chat` 프롬프트의 새 구역 `{{web}}` 에 들어간다.
  - 근거 확인 원문(`Context.source`)에는 웹 메모 가운데 `(열어 보지 못한 출처)` 가 붙지 않은 줄만 더한다.
- 웹 프롬프트 자료: 대상 이름과 `TARGETS[code].facts` 몇 줄, 최근 대화 사용자 말 3개. 기록 사본 전체는 넣지 않는다.

- [ ] **Step 1: 실패하는 시험**

```python
def test_web_job_uses_web_tools_only_and_chains_chat(app, user_client, db, settings, fake_claude):
    fake_claude.set(mode="ok", result=json.dumps({"summary": "국내 실적 2건", "findings": [{"claim": "A시 납품", "sources": [0]}],
                                                  "sources": [{"title": "A시 공고", "url": "https://a.example/x", "opened": True}]}))
    job = cowork.start_web_job(db, t, kim, "국내 실적은?")
    _run(app, settings)
    call = fake_claude.calls()[0]
    assert call["argv"][call["argv"].index("--tools") + 1] == "WebSearch,WebFetch"
    assert db.scalars(select(AIJob).where(AIJob.kind == "cowork_chat")).one()  # 이어진 답 작업
    memo = [m for m in t.messages if m.role == "web"][0]
    assert "A시 납품" in memo.content and memo.sources[0]["url"] == "https://a.example/x"

def test_web_one_per_person(db, ...):
    cowork.start_web_job(db, t1, kim, "q1")
    with pytest.raises(cowork.WebBusy):
        cowork.start_web_job(db, t2, kim, "q2")

def test_web_memo_reaches_chat_prompt(app, ...):   # 이어진 cowork_chat 의 stdin 에 "A시 납품" 과 "웹 조사 메모" 구역

def test_web_memo_unopened_sources_not_evidence(...):   # Review Focus 3
    # opened=False 인 출처뿐인 사실을 근거로 든 제안 → verified False; url "javascript:x" 는 sources 에서 빠짐

def test_web_job_after_target_deleted_adds_nothing(...):   # Review Focus 1
    # 작업이 도는 사이 대상 삭제 → 결과 "deleted", web 메시지·cowork_chat 작업 없음

def test_web_job_failure_marks_retry(...):   # 실패 시 이어진 작업 없음, 대화에 다시 시도
```
도구 인자 모양은 `tests/test_research_area.py` 가 확인하는 방식과 같게 맞춘다.

- [ ] **Step 2~4: 실패 확인 → 구현 → 통과** — `python -m pytest -q -W error tests/test_ai_chat_web.py tests/test_cowork.py tests/test_research*.py`
- [ ] **Step 5: 커밋**

### Task 6: 웹 찾기 버튼과 `web` 제안 [찾아보기]

**Files:**
- Modify: `app/routers/cowork.py`, `app/cowork.py`(`web` 종류는 모든 대상 `kinds` 에, `apply` 대상 아님), `app/templates/cowork/_thread.html`·`_tail.html`(웹 메모 카드, [찾아보기]/[무시], 입력 칸 옆 [웹에서 찾기]), `app/notices.py`, `app/ai/cowork_tasks.py`(`web` 설명), `tests/test_ux_notices.py`, `tests/test_beta_e.py`
- Test: `tests/test_ai_chat_web_ui.py`

**Interfaces:**
- Consumes: Task 5 `start_web_job`, `WebBusy`.
- Produces:
  - `POST /cowork/threads/{thread_id}/web` (폼 `message`) — `require_ai_on`, 빈 글·긴 글은 지금 `_problem` 규칙, 성공 시 `thread_home` 으로, `WebBusy` 면 알림 `cowork_web_busy`.
  - `POST /cowork/{code}/{target_id}/threads/web` — 새 대화를 웹 질문으로 시작 (`form_once`).
  - `POST /cowork/threads/{thread_id}/messages/{message_id}/suggestions/{sid}/search` — `web` 제안의 값으로 `start_web_job`, 제안 상태를 `"applied"`(화면 표시 "찾아봄")로. 알림 `cowork_web_started`, `cowork_web_busy`, `cowork_decided`.
  - `web` 제안 값은 300자까지 (지금 `clean_suggestions` 규칙). `verified` 를 보지 않는다.
  - 화면: 웹 메모는 다른 배경의 카드에 "웹 조사 메모", 출처 링크(새 창, `rel="noopener noreferrer"`), 열지 못한 출처는 `UNOPENED_LABEL`.
- `POST_NOTICES` 에 위 세 경로, `AI_POSTS` 에 세 경로 (경로 채우기 표도).

- [ ] **Step 1: 실패하는 시험**

```python
def test_web_button_starts_job_and_shows_request(user_client, db): ...
    assert db.scalars(select(AIJob).where(AIJob.kind == "cowork_web")).one()
    assert "웹 조사 요청" in user_client.get(f"/ai/solution/{s.id}?thread={t.id}").text

def test_search_suggestion_runs_query(user_client, db): ...   # 제안 상태 applied, 작업 input["question"] == 제안 값

def test_web_busy_notice(user_client, db): ...   # 두 번째 → 알림 cowork_web_busy, 작업 하나

def test_web_memo_card_renders_sources(user_client, db): ...   # 링크·"열어 보지 못함"·rel="noopener noreferrer"
```
- [ ] **Step 2~4: 실패 확인 → 구현 → 통과** — `python -m pytest -q -W error tests/test_ai_chat_web_ui.py tests/test_ux_notices.py tests/test_beta_e.py`
- [ ] **Step 5: 커밋**

### Task 7: 리서치 등록 함수 꺼내기, 등록 뒤 대화 화면, 솔루션 맥락에 원래 항목

**Files:**
- Modify: `app/research.py`(`register_item`, `item_text`), `app/routers/research.py`(`register_candidate` 가 함수 사용, 리디렉션), `app/cowork.py`(`TARGETS["solution"].record_text`), `app/notices.py`(필요하면 문구)
- Test: `tests/test_ai_chat_research.py`, `tests/test_research_pages.py`(리디렉션 기대값)

**Interfaces:**
- Produces:
  - `research.register_item(db, report: ResearchReport, source: str, index: int, user: User) -> tuple[Solution, bool]` — `(솔루션, 새로 만들었나)`. 지금 라우터 안 로직 그대로, **조회 전에 쓰기 잠금**(`db.execute(update(ResearchReport).where(id==report.id).values(id=ResearchReport.id))`)을 잡고 같은 `origin_item` 솔루션을 찾는다. 커밋은 부르는 쪽.
  - `research.item_text(db, report, item_key: str) -> str` — 항목의 제목·내용·이유·출처·보고서 분야·날짜·보고서 시사점 (Task 8 의 맥락 글과 같은 함수).
  - 등록 리디렉션: 새로 만들면 `chat_url("solution", id)` + 알림 `candidate_registered`, 이미 있으면 지금처럼 `already_registered` (주소는 `chat_url`).
  - 솔루션 맥락 글: `origin_type == ORIGIN_RESEARCH` 이고 보고서가 있으면 사본 글 뒤에 `"## 등록한 리서치 항목\n" + item_text(...)`.

- [ ] **Step 1: 실패하는 시험**

```python
def test_register_goes_to_chat_page(user_client, db, research_report): ...
    assert nloc(r).startswith(f"/ai/solution/{sol.id}")

def test_solution_context_includes_research_item(db, settings, research_report): ...
    assert "발굴 방향 제안 내용" in cowork.build_context(db, mirror, sol).record
```
- [ ] **Step 2~4: 실패 확인 → 구현 → 통과** — `python -m pytest -q -W error tests/test_ai_chat_research.py tests/test_research*.py`
- [ ] **Step 5: 커밋**

**1단계 끝:** `python -m pytest -q -W error -n auto` 전체 통과.

---

## 2단계: 리서치 항목 · 파트너 · 입찰 공고

### Task 8: 리서치 항목 대화와 `register` 제안

**Files:**
- Create: `app/cowork_items.py`
- Modify: `app/cowork.py`(`TARGETS["research_report"]`, `register` 처리), `app/ontology.py`(`COWORK_TARGETS` 에 `"research_report"`, 시작 문구), `app/routers/cowork.py`(apply 가 `register` 면 등록·옮기기), `app/research.py`(`move_item_threads`), `app/routers/research.py`(실행 화면 등록 뒤 옮기기, `delete_run` 때 대화 지우기), `templates/research/run.html`(줄마다 "AI와 검토"/"대화 N")
- Test: `tests/test_ai_chat_research.py`

**Interfaces:**
- Consumes: Task 7 `register_item`, `item_text`; Task 2 `TargetDef`.
- Produces:
  - `@dataclass class ResearchItem: report: ResearchReport; key: str; data: dict; id: int` (`id = report.id`) — `cowork_items.load_research_item(db, report_id, key) -> ResearchItem | None` (보고서 `done`, 키 모양 `suggestion:N`/`trend:N`, 범위 안일 때만).
  - 대화: `AIThread(target_type="research_report", target_id=report.id, target_item=key)`. `cowork.panel`/`threads_for` 는 `target_item` 까지 걸러 본다.
  - `basis_rev` 는 리서치 항목에서 `""` (보고서는 고치지 않는다).
  - `register` 제안: 값 = 이름(80자), 선택 `summary`. 반영하면 `register_item` → 이름·요약이 있으면 새로 만든 솔루션에만 덮어씀 → `move_item_threads`.
  - `research.move_item_threads(db, report_id: int, key: str, solution: Solution) -> int` — 그 항목의 모든 대화: `origin_type="research_report"`, `origin_id=report_id`, `origin_item=key`, `target_type="solution"`, `target_id=solution.id`, `target_item=""`, 남은 제안은 `supersede`. 옮긴 수를 돌려준다. 실행 화면 등록도 같은 함수를 부른다.
  - 실행 삭제: 같은 트랜잭션에서 `delete(AIThread).where(target_type=="research_report", target_id.in_(보고서 번호들))`.
  - 알림: 반영 성공 시 `cowork_registered` (새 솔루션 대화 화면으로).
- 시작 문구: `("이 항목을 후보로 등록할 만한지 봐 줘", "출처를 확인해 줘", "지금까지 대화로 결론을 정리해 줘")`.

- [ ] **Step 1: 실패하는 시험**

```python
def test_research_item_chat_page_and_context(user_client, db, research_report, fake_claude): ...
    # GET /ai/research_report/{rid}/suggestion:0 → 200, 새 대화 → 프롬프트에 항목 제목·시사점

def test_register_suggestion_creates_solution_and_moves_thread(user_client, db, research_report): ...
    assert t.target_type == "solution" and t.origin_item == "suggestion:0" and t.target_item == ""

def test_register_twice_makes_one_solution_and_moves_threads(user_client, db, research_report): ...   # Review Focus 5
    # 실행 화면 등록 POST 후 같은 항목의 register 제안 반영 → Solution 하나, 두 대화 모두 그 솔루션으로

def test_run_page_links_to_item_chat(user_client, db, research_report): ...

def test_delete_run_deletes_item_threads(admin_client, db, research_report): ...
```
- [ ] **Step 2~4: 실패 확인 → 구현 → 통과** — `python -m pytest -q -W error tests/test_ai_chat_research.py tests/test_research*.py tests/test_cowork.py`
- [ ] **Step 5: 커밋**

### Task 9: 입찰 공고 대화

**Files:**
- Modify: `app/ontology.py`(유형 `bid_notice`: 모델 `BidNotice`, 표 `bid_notices`, 상세 주소 `/bids/{id}`, 메뉴 없음 — 메뉴는 지금 `NavItem("bids")`; `COWORK_TARGETS` 에 더함; 시작 문구), `app/cowork_items.py`(`bid_text`), `app/cowork.py`(`TARGETS["bid_notice"]`, `apply` 의 `memo`/`star` + `user`), `app/bids.py`(`purge` 가 대화 있는 공고를 남김), `templates/bids/detail.html`(입구 카드)
- Test: `tests/test_ai_chat_bids.py`, `tests/test_ontology.py`·`tests/test_related.py` 가 새 유형으로 통과하는지

**Interfaces:**
- Consumes: Task 4 `apply(db, target, s, user)`.
- Produces:
  - `cowork_items.bid_text(notice: BidNotice) -> str` — 공고명·기관·수요기관·추정가격·배정예산·마감·차수·거른 검색어·파트너 후보 요약. **`BidNoticeMark` 를 읽지 않는다.**
  - 제안 `memo`: 누른 사람의 `BidNoticeMark`(없으면 만든다) 메모 끝에 한 줄. `star`: 그 사람 별표 켬. `user` 가 `None` 이면 `SuggestionError`.
  - `purge` 의 남길 조건에 `BidNotice.id.in_(select(AIThread.target_id).where(AIThread.target_type == "bid_notice"))` 를 더한다.
  - 관계·지식 사본은 만들지 않는다: 온톨로지 시험이 요구하면 `UNTRAVERSED`/`RELATED_EXCLUDE` 에 이유를 적는다.
- 시작 문구: `("참여할 만한지 봐 줘", "맞는 솔루션·파트너는?", "지금까지 대화로 결론을 정리해 줘")`.

- [ ] **Step 1: 실패하는 시험**

```python
def test_bid_context_excludes_personal_memo(app, user_client, db, settings, fake_claude):
    db.add(BidNoticeMark(user_id=kim.id, notice_id=n.id, memo="비밀 메모"))
    # 새 대화 → 작업 실행
    assert "비밀 메모" not in fake_claude.calls()[0]["stdin"] and n.title in fake_claude.calls()[0]["stdin"]

def test_bid_memo_suggestion_goes_to_clicker(user_client, other_client, db): ...
    # kim 이 물은 대화의 memo 제안을 lee 가 반영 → lee 의 mark 에 한 줄, kim 의 mark 그대로

def test_bid_suggestion_stale_after_upsert(user_client, db): ...   # Review Focus 4
    # 제안 뒤 bids.upsert 로 정정 → 반영 시 알림 cowork_stale, mark 그대로

def test_purge_keeps_notice_with_thread(db): ...
```
- [ ] **Step 2~4: 실패 확인 → 구현 → 통과** — `python -m pytest -q -W error tests/test_ai_chat_bids.py tests/test_bids*.py tests/test_ontology.py tests/test_related.py`
- [ ] **Step 5: 커밋**

(파트너는 Task 4 에서 제안을, Task 5·6 에서 웹 조사를 이미 받았다. 2단계에서 따로 할 일은 없다.)

**2단계 끝:** 전체 시험 통과.

---

## 3단계: 고객 니즈 · 고객 · 사업 모델 · 모아보기

### Task 10: 고객 니즈·고객·사업 모델 대화

**Files:**
- Modify: `app/ontology.py`(`COWORK_TARGETS` 에 `customer_need`, `customer`, `bm`; 시작 문구), `app/cowork.py`(`TARGETS` 셋, 제안 종류·반영), `app/cowork_items.py`(`need_text`), `app/needs.py`(`is_untouched` 에 대화 없음 조건), 상세 템플릿 `needs/detail.html`·`customers/detail.html`·`bms/detail.html`(입구 카드)
- Test: `tests/test_ai_chat_more.py`

**Interfaces:**
- Produces:
  - `cowork_items.need_text(db, need: CustomerNeed) -> str` — 내용·고객·분야·상태(`needs.effective_status` 이름)·메모·묶인 영업기회·나온 활동 기록 요지 (300자).
  - 제안 종류 — 고객 니즈: `status`(값 `needs.STORED_STATUSES` 만), `memo`, `field`; 고객: `memo`, `industry`; 사업 모델: `memo`, `summary`, `target_customers`, `revenue_model`. `memo` 는 끝에 한 줄, 나머지는 바꾸기(`before` 포함). 고객 니즈 `status` 는 지금 `_same_as_now` 의 `status` 분기를 대상별로 나눈다 (과제 상태와 섞이지 않게).
  - `needs.is_untouched(need)` 는 `object_session(need)` 가 있으면 `AIThread(target_type="customer_need", target_id=need.id)` 가 있을 때 거짓.
- 시작 문구 — 고객 니즈: `("어떤 솔루션으로 풀 수 있을까?", "영업기회로 만들 만한지 봐 줘", …)`, 고객: `("이 고객에 어떻게 접근할까?", "다음에 할 일을 정리해 줘", …)`, 사업 모델: `("사업성을 점검해 줘", "빠진 고리는?", …)` (각 끝에 결론 정리 문구).

- [ ] **Step 1: 실패하는 시험**

```python
def test_need_chat_context_and_status_suggestion(app, user_client, db, settings, fake_claude): ...
    # "opportunity" 상태 제안은 버려지고 "reviewing" 은 남음, 반영하면 니즈 상태와 이력 한 줄

def test_need_with_thread_survives_activity_edit(user_client, db): ...
    # 손대지 않은 니즈에 대화 → 활동 기록에서 빼도 니즈가 남음 (activity_id 만 비움)

def test_customer_and_bm_suggestions_apply(user_client, db): ...

def test_detail_pages_have_entry_card(user_client, db): ...   # /needs/{id}, /customers/{id}, /bms/{id}
```
- [ ] **Step 2~4: 실패 확인 → 구현 → 통과** — `python -m pytest -q -W error tests/test_ai_chat_more.py tests/test_needs*.py tests/test_cowork.py`
- [ ] **Step 5: 커밋**

### Task 11: "AI 대화" 모아보기

**Files:**
- Modify: `app/routers/ai_chat.py`(`GET /ai/threads`), `app/ontology.py`(`NAV_ITEMS` 에 "AI 제안함" 뒤 `NavItem("ai/threads", "AI 대화", "today")`, `NAV_ICONS["ai/threads"]`, `LIST_SORTS` 항목), `app/templates/cowork/list.html`(새)
- Test: `tests/test_ai_chat_list.py`

**Interfaces:**
- Produces: `GET /ai/threads?tab=all|mine|pending&kind=<대상 코드>&sort=recent|created&page=` — 목록 화면 틀(`list_head`·`list_tools`·`ui.seg_tabs`·`list-table`·`pager`). 칸: 제목(링크 `thread_home`), 대상(배지 + 이름), 만든 사람, 마지막 메시지 때, 반영 대기 수, 진행 중 표시. 지워진 대상의 대화는 보이지 않는다. 질의 수는 대화 수와 무관 (대상은 종류별로 한 번에 읽는다).

- [ ] **Step 1: 실패하는 시험**

```python
def test_threads_list_tabs_and_filters(user_client, db): ...
    # 세 대상의 대화 → 전체 3, mine 은 kim 것만, pending 은 반영 대기 있는 것만, kind=solution 은 솔루션 것만

def test_nav_has_ai_threads(user_client):
    assert 'href="/ai/threads"' in user_client.get("/").text

def test_threads_list_query_count_constant(user_client, db, count_queries): ...   # 다른 목록 시험의 방식
```
- [ ] **Step 2~4: 실패 확인 → 구현 → 통과** — `python -m pytest -q -W error tests/test_ai_chat_list.py tests/test_beta_d.py`
- [ ] **Step 5: 커밋**

### Task 12: 문서와 전체 확인

**Files:**
- Modify: `docs/rules/대상과-데이터.md`(새 묶음 "AI 대화 넓히기 (2026-12-10)": 대상 정의 `TARGETS`, 리서치 항목 대화·옮기기, 입찰 공고 개인 메모 규칙, 자동 정리에서 대화 지키기), `docs/rules/AI-작업과-오류.md`(웹 보강 작업: 도구·폴더·시간 제한·한 사람 하나·이어진 답), `docs/화면구성도.md`, `app/templates/help.html`("이럴 땐 이렇게": 후보를 AI와 다듬기·웹에서 확인하기), `docs/ontology.md`(유형 `bid_notice`, 결정), 설계 문서 상태를 "승인·구현"으로
- [ ] **Step 1: 문서 고치기**
- [ ] **Step 2: 전체 시험** — `python -m pytest -q -W error -n auto` → 실패 0, 경고 0
- [ ] **Step 3: 커밋하고 브랜치에 push.** main 병합 전에 사용자에게 알린다: DB 칸 셋(`ai_threads.target_item`·`origin_item`, `ai_messages.sources`)이 더해지고, 업데이트 때 백업이 생긴다. 패키지 변경은 없다.
