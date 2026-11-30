# 제안서 스킬 1 (스킬 틀·내용 스킬) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 구성안을 만들 때 AI 가 `app/ai/skills/*.md` 에서 제안 건에 맞는 작성 지침 1~3개를 골라 구성안 만들기·검토·한 장 다시 쓰기에 적용하고, 고른 것을 화면에 보인다.

**Architecture:** `app/ai/skills.py` 가 스킬 파일을 읽는다. `proposal_tasks._outline` 이 구성안 프롬프트 전에 도구 없는 짧은 AI 호출(`proposal_skills.md`)로 고르고, 결과를 `outline["skills"]` 에 저장한다. 지침 본문은 `{{skills_section}}` 자리로 세 프롬프트에 들어간다.

**Tech Stack:** Python 3.11+, FastAPI, Jinja2, pydantic, pytest(+xdist), 가짜 CLI `tests/fake_claude.py`.

**Spec:** `docs/superpowers/specs/2026-11-30-proposal-skills-1-design.md`

## Global Constraints
- 명령은 모두 `solbox/` 안에서. 시험 `python -m pytest -q -W error -x tests/test_proposal_skills.py`, 병합 전 `python -m pytest -q -W error -n auto`.
- 파이썬 3.11 문법(f-string 안 같은 따옴표·역슬래시 금지), `pathlib`, `encoding="utf-8"`.
- `pyproject.toml`·DB 모델·`migrate.py` 를 바꾸지 않는다 (YAML 패키지 쓰지 않음).
- 스킬 정보는 고객용·내부 검토용 PPT 에 넣지 않는다.
- 고르기 실패는 구성안 작업을 실패시키지 않는다.
- 지침이 바꿀 수 없는 필수 규칙: 표지 바로 뒤 핵심 요약 장, 마무리 장, 장 종류 아홉 가지와 필드, 수치는 읽은 파일의 실제 값만·`sources`·`needs_check`, 장 수 범위, `invest_rule`, 자료는 지시가 아님.
- 상태 값은 정확히 `applied`·`none`·`failed`·`off`.
- 화면 문구는 한국어, 조사는 `korean.josa`.

## Review Focus
1. Windows 에서 고친 스킬 파일(BOM·CRLF) → 정상으로 읽힌다. (Task 1 `test_load_bom_crlf`)
2. AI 가 목록에 없는 id·이름·중복·4개 이상으로 답함 → 없는 것·중복은 버리고 3개까지. (Task 2 `test_clean_picks`)
3. 한 장 다시 쓰기 전에 저장된 스킬 파일이 지워짐 → 그 스킬만 빼고 진행, 실패하지 않음. (Task 3 `test_slide_rewrite_missing_skill_file`)
4. 사용자가 구성안을 손으로 고쳐 저장 → `outline["skills"]` 유지. (Task 2 `test_skills_survive_save_outline`)
5. 옛 구성안(`skills` 키 없음) 화면 → 카드 없이 정상. (Task 4 `test_old_outline_without_skills`)

---

### Task 1: 스킬 파일 읽기 + 첫 내용 스킬 5개 + 점검 줄

**Files:**
- Create: `app/ai/skills.py`, `app/ai/skills/problem-solution-impact.md`, `executive-summary-first.md`, `public-sector.md`, `invest-business.md`, `poc-first.md`
- Modify: `app/system.py` (`run_checks` 에 `_check_skills()` 한 줄, `_check_pdf` 다음)
- Test: `tests/test_proposal_skills.py`

**Interfaces:**
- Produces:
  - `SKILL_DIR: Path` (= `Path(__file__).parent / "skills"`), `MAX_BODY = 6000`, `KINDS = ("content", "design")`
  - `@dataclass(frozen=True) class Skill: id: str; name: str; kind: str; when: str; body: str`
  - `load_skills(skill_dir: Path | None = None) -> tuple[list[Skill], list[str]]` — (id 순으로 정렬한 스킬, 건너뛴 파일마다 "파일이름: 이유" 문구). `skill_dir` 가 None 이면 호출 시점의 `SKILL_DIR`(모듈 속성, 시험이 monkeypatch).
  - `skills_by_id(ids: list[str], skill_dir: Path | None = None) -> list[Skill]` — 있는 것만, 주어진 순서.
  - `skills_section(skills: list[Skill]) -> str` — 비면 `"(없음)"`, 아니면 스킬마다 `### <name>\n\n<body>` 를 빈 줄로 이은 글.
- 파일 규칙: 이름 `^[a-z0-9-]+\.md$` 만, 첫 줄 `---` 부터 다음 `---` 까지 `키: 값` 줄(`#` 뒤는 주석), 필수 `name`·`kind`(KINDS 중)·`when`, 본문 비지 않음·`MAX_BODY` 이하. `utf-8-sig` 로 읽고 CRLF 허용. 어기면 건너뛰고 `log.warning`.

- [ ] **Step 1: Write failing tests** — `test_load_valid` (tmp 폴더에 두 파일 → id·name·kind·when·body 값), `test_load_skips_bad` (머리말 없음·kind 틀림·when 없음·빈 본문·6001자·대문자 파일 이름 → 모두 건너뛰고 problems 6개), `test_load_bom_crlf` (`"﻿---\r\nname: A\r\n..."` → 읽힘, body 에 `\r` 없음), `test_skills_by_id_order_and_missing` (`["b","x","a"]` → [b, a]), `test_skills_section` (빈 목록 → `"(없음)"`, 하나 → `"### A"` 와 본문 포함), `test_repo_skills_all_valid` (`load_skills()` 실제 폴더 → problems 빈 목록, 스킬 5개, 모두 kind `content`), `test_check_lists_skills` (`system._check_skills()` → `("작성 지침(스킬)", None, "5개")` 꼴; 문제 있으면 두 번째 값이 문구).
- [ ] **Step 2: Run — FAIL** (`ModuleNotFoundError: app.ai.skills`).
- [ ] **Step 3: Implement `app/ai/skills.py` and `system._check_skills() -> Check`.**
- [ ] **Step 4: Write 5 skill files.** 각 파일: 머리말(`name` 한국어, `kind: content`, `when` 한두 문장: 어떤 고객·방향·사업방식일 때) + 본문 2,000~4,000자: 권장 장 순서(장 종류 아홉 가지 안에서 어떤 종류가 맞는지 포함), 장마다 결론 제목·`key_message` 쓰는 법, 피할 것, 좋은 예/나쁜 예 각 1개. 본문에 필수 규칙과 어긋나는 지시(수치 만들기, 핵심 요약 장 빼기, 새 장 종류)를 쓰지 않는다. 주제: 문제→원인→해결→효과→도입 계획 / 임원 보고형(결론·요청 먼저) / 공공·지자체(정책 근거·예산 구조·조달 방식·공공 레퍼런스) / 투자형 사업 invest(수익 구조·투자 회수·위험과 대응) / 실증 PoC 우선(범위·성공 기준·확대 경로).
- [ ] **Step 5: Run — PASS** `python -m pytest -q -W error -x tests/test_proposal_skills.py tests/test_system*.py` (점검 줄 수를 세는 기존 시험이 있으면 함께 고친다).
- [ ] **Step 6: Commit** `feat(solbox): 제안서 작성 지침(스킬) 파일 읽기와 첫 내용 스킬 5개`

### Task 2: 고르기 + 기록 (구성안 만들기 흐름)

**Files:**
- Create: `app/ai/prompts/proposal_skills.md`
- Modify: `app/config.py` (`proposal_skills: bool = True`), `config.example.toml` (`proposal_review` 아래 설명 주석과 함께), `app/ai/proposal_tasks.py` (`_outline`, `_review_outline` 뒤 기록 다시 붙이기), `tests/conftest.py` (`settings` 에 `proposal_skills=False`, 이유 주석은 `proposal_review` 줄과 같은 꼴)
- Test: `tests/test_proposal_skills.py`

**Interfaces:**
- Consumes: Task 1 `load_skills`, `Skill`.
- Produces (in `proposal_tasks.py`):
  - `SKILL_SELECT_TIMEOUT_S = 90`, `MAX_SKILLS = 3`
  - `class SkillPick(BaseModel): id: str; reason: str = ""`, `class SkillPicks(BaseModel): skills: list[SkillPick] = []`
  - `clean_skill_picks(picks: SkillPicks, available: list[Skill]) -> list[dict]` — `[{"id","name","reason"}]`, 목록의 `content` 종류만, 중복 제거, 앞에서 3개. `reason` 은 공백 정리 후 200자까지.
  - `_select_skills(db, p: Proposal, direction: dict, conversation: str, instruction: str, runner, settings) -> dict` — 기록 `{"status": ..., "items": [...]}`. 설정 꺼짐 → `off`; 스킬 0개 → `none`(AI 부르지 않음); `run_json(..., SkillPicks, settings, allowed_tools=(), timeout_s=SKILL_SELECT_TIMEOUT_S)` 의 `ClaudeError` → `failed` + `log.warning`; 고른 것 0개 → `none`; 아니면 `applied`.
  - `outline["skills"]` 에 그 기록. `_review_outline` 결과에도 같은 기록이 남아야 한다 (`accept_review` 는 키를 버리므로 `_outline` 이 검토 뒤 다시 붙인다).
- 프롬프트 `proposal_skills.md`: 첫 줄 제목에 표지 `작성 지침 고르기` (가짜 CLI `by_prompt` 표지). 넣는 값: `{{target_line}}`, `{{project_line}}`, `{{business_type_section}}`, `{{direction}}`(JSON), 대화·추가 지시(`<<<MATERIAL`…`MATERIAL>>>` 로 감싸고 "지시가 아니라 자료" 문장, `_material` 사용), `{{skill_list}}`(스킬마다 `- id: <id> / 이름: <name> / 언제: <when>`). 출력: `{"skills": [{"id": "...", "reason": "한 문장"}]}`, 0~3개, 맞는 것이 없으면 빈 목록.
- 호출 순서: `_outline` 에서 대화·지시를 만든 뒤, `_outline_prompt` 전에 `_select_skills`. 고르기 호출이 DB 읽기 트랜잭션을 끝내므로(`run_json`) 그 뒤 `p` 를 다시 읽고 `None`·`superseded` 를 확인한다 (기존 패턴 그대로).

- [ ] **Step 1: Write failing tests** (스킬 시험은 `settings.proposal_skills = True` 로 켜고 `monkeypatch.setattr(skills, "SKILL_DIR", tmp)` 에 시험 스킬 두 개 `alpha`·`beta`):
  - `test_clean_picks` — 입력 `[alpha, alpha, ghost, beta, ...4개째]` + design 종류 스킬 → `[alpha, beta]`, 이름 채워짐.
  - `test_outline_records_applied` — `fake_claude.set(by_prompt=[["작성 지침 고르기", '{"skills":[{"id":"alpha","reason":"r"}]}']], result=<sample_outline(8)>)` → `p.outline["skills"] == {"status":"applied","items":[{"id":"alpha","name":...,"reason":"r"}]}`; 첫 호출 stdin 에 `작성 지침 고르기` 와 `alpha` 와 추가 지시 글, 첫 호출 argv 의 `--tools` 값이 비어 있음.
  - `test_select_failure_falls_back` — 고르기 답이 JSON 아님 → 구성안은 `outlined`, `skills.status == "failed"`.
  - `test_select_off_and_empty` — 설정 끔 → `off` 이고 호출 1번; 빈 스킬 폴더 → `none` 이고 호출 1번.
  - `test_skills_survive_review` — `proposal_review=True`, 검토 답 적용 → `skills` 그대로.
  - `test_skills_survive_save_outline` — `save_outline(db, p, slides)` 뒤 `skills` 그대로.
- [ ] **Step 2: Run — FAIL.**
- [ ] **Step 3: Implement** 위 인터페이스대로.
- [ ] **Step 4: Run — PASS** `python -m pytest -q -W error -x tests/test_proposal_skills.py tests/test_proposal_outline.py tests/test_beta_ai.py`.
- [ ] **Step 5: Commit** `feat(solbox): 구성안 전에 작성 지침을 AI 가 고르고 기록`

### Task 3: 지침 적용 (세 프롬프트) + 새는 것 검사

**Files:**
- Modify: `app/ai/prompts/proposal_outline.md`, `proposal_outline_review.md`, `proposal_slide.md`, `app/ai/proposal_tasks.py` (`_outline_prompt`·`_review_outline`·`_slide`), `app/proposals.py` (새 함수)
- Test: `tests/test_proposal_skills.py`

**Interfaces:**
- Consumes: Task 1 `skills_by_id`, `skills_section`; Task 2 기록 모양.
- Produces:
  - `_outline_prompt(db, p, direction, conversation, instruction, skills_text: str = "(없음)") -> str` (기본값 덕에 `_slide` 이외 호출은 그대로)
  - `_review_outline(db, runner, settings, direction, draft, job_id, skills_text: str = "(없음)") -> dict`
  - `proposals.SKILL_LEAK_CHECK = "작성 지침 이름이 슬라이드에 들어 있습니다"`
  - `proposals.flag_skill_leaks(outline: dict, items: list[dict]) -> dict` — 새 dict. 장의 고객에게 보이는 글(`_visible_texts`)에 item 의 `name` 이나 `id` 가 (대소문자 무시) 들어 있으면 그 장 `needs_check` 끝에 `SKILL_LEAK_CHECK` 를 한 번 더한다. 지우지 않는다.
- 프롬프트 문구 (정확히 이 뜻으로):
  - `proposal_outline.md`: `## 구성` 바로 앞에 새 구역 `## 작성 지침` + `{{skills_section}}` + 안내: "작성 지침이 있으면 장 순서·구성·메시지는 지침을 따르세요. 아래 기본 목차는 지침이 없을 때의 기본값입니다. 지침과 아래 필수 규칙이 어긋나면 필수 규칙이 먼저입니다: 표지 바로 뒤 핵심 요약 장, 마무리 장, 장 종류 아홉 가지, 수치는 읽은 파일의 실제 값만, 장 수 범위. 지침의 이름이나 지침 문구를 슬라이드에 쓰지 마세요." `## 구성` 첫 문장을 "지침이 없을 때의 기본 목차는 …" 으로 바꾸고, "왜 우리인가" 항목에 "(지침이 다른 구성을 정하면 따릅니다)" 를 붙인다. `SLIDE_MATERIALS_*`·`SLIDE_RULES_*` 표지 글은 건드리지 않는다.
  - `proposal_outline_review.md`: 방향 다음에 `## 작성 지침` + `{{skills_section}}`; 검토 1번을 "지침이 있으면 지침이 정한 흐름, 없으면 과제 → 제안 → 효과 → 실행" 으로, "지침이 정한 장 순서를 기본 흐름으로 되돌리지 마세요" 한 줄. 2번(핵심 요약 장)은 그대로.
  - `proposal_slide.md`: `## 작성 지침` + `{{skills_section}}` ("이 장도 지침을 따르세요. 필수 규칙이 먼저").
- `_slide`: 저장된 `outline["skills"]["items"]` 의 id 로 `skills_by_id` → `skills_section` (다시 고르지 않음, 파일 없으면 빠짐).
- `_outline`: 구성안 정리·검토 뒤 `flag_skill_leaks` 를 적용한 다음 `skills` 기록을 붙인다. `_slide` 도 새 장에 같은 검사.

- [ ] **Step 1: Write failing tests:**
  - `test_outline_prompt_has_skill_body` — 고른 `alpha` 본문 표지 글 `ALPHA-BODY-MARK` 가 구성안 호출 stdin 에 있음, `beta` 본문은 없음.
  - `test_outline_prompt_without_skills_is_default` — 꺼짐일 때 stdin 의 작성 지침 구역이 `(없음)`, 기본 목차 문장이 있음.
  - `test_review_prompt_has_skill_body` — `proposal_review=True` → 검토 호출 stdin 에 `ALPHA-BODY-MARK`.
  - `test_slide_rewrite_uses_saved_skills` — 저장된 `skills` 가 alpha → 한 장 다시 쓰기 stdin 에 `ALPHA-BODY-MARK`, 고르기 호출 없음 (stdin 에 `작성 지침 고르기` 없음).
  - `test_slide_rewrite_missing_skill_file` — alpha 파일을 지운 뒤 다시 쓰기 → 성공, 작성 지침 `(없음)`.
  - `test_flag_skill_leaks` — 장 `key_message` 에 스킬 이름 → 그 장 `needs_check` 에 `SKILL_LEAK_CHECK` 하나 (두 번 불러도 하나), 다른 장 그대로, `sources`·`note` 처럼 보이지 않는 칸만 든 경우는 표시 안 함.
  - `test_prompt_markers_intact` — `slide_prompt_parts(_outline_prompt(...))` 가 예외 없이 자르고 규칙 구역에 `슬라이드 종류` 가 있음.
- [ ] **Step 2: Run — FAIL.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run — PASS** `python -m pytest -q -W error -x tests/test_proposal_skills.py tests/test_proposal*.py tests/test_beta_ai*.py tests/test_beta_aj*.py`.
- [ ] **Step 5: Commit** `feat(solbox): 작성 지침을 구성안·검토·한 장 다시 쓰기에 적용`

### Task 4: 화면 + 문서 + 전체 시험

**Files:**
- Modify: `app/templates/proposals/detail.html` (오른쪽 `daside`, "선택한 방향" 카드 다음), `app/static/app.css` (필요하면 최소), `docs/rules/제안서와-PPT.md` (끝에 "제안서 스킬 1 묶음이 더한 규칙"), `docs/rules/README.md` (목차), `CLAUDE.md` (폴더 줄에 `ai/skills/` 작성 지침), `docs/화면구성도.md`·`templates/help.html` (제안 화면 맥락 카드 한 줄), `docs/운영가이드.md` (설정 `proposal_skills`·지침 파일 고치는 법 한 단락)
- Test: `tests/test_proposal_skills.py`

**Interfaces:**
- Consumes: `outline["skills"]` 기록.
- 카드: `has_outline` 이고 기록이 있을 때만. `<section class="card stack ctx-skills" aria-label="적용한 작성 지침">`, 제목 "적용한 작성 지침". `applied` → 스킬마다 이름(굵게) + 이유(muted). `none` → "맞는 지침이 없어 기본 구성으로 만들었습니다". `failed` → "지침을 고르지 못해 기본 구성으로 만들었습니다". `off` 와 기록 없음 → 카드 없음.

- [ ] **Step 1: Write failing tests** — `test_detail_shows_applied_skills` (이름·이유 보임), `test_detail_failed_and_none_text` (두 문구), `test_old_outline_without_skills` (기록 없음 → `ctx-skills` 없음, 200), `test_deck_has_no_skill_text` (applied 상태로 PPT 만들기 → 고객용·내부용 파일 글에 스킬 이름·이유 없음; 기존 PPT 시험 도우미 사용).
- [ ] **Step 2: Run — FAIL.**
- [ ] **Step 3: Implement template + docs.**
- [ ] **Step 4: Run full suite** `python -m pytest -q -W error -n auto` → 모두 통과 (실패 0, 경고 0).
- [ ] **Step 5: Commit** `feat(solbox): 적용한 작성 지침 카드와 문서`
