# 제안서 스킬 2 (회사 테마·표지) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 제안서 PPT 전체를 kt engineering 회사 테마(회색·빨강·로고)로 바꾸고, 표지를 "회사 + 이 제안의 내용" 을 말하는 시안 모양(로고·결론 제목·핵심 세 마디·주제별 도면 그림 19종 중 AI 선택)으로 바꾼다.

**Architecture:** `deck.py` 의 색 토큰을 회사 팔레트로 바꾸고(`deck_gates`·`outline_export` 가 따라온다), 표지 그림은 `app/static/deck_art/` 에 SVG 원본 + 미리 만든 PNG 로 담아 `app/deck_art.py` 가 목록을 정의한다. 구성안 표지 장에 `cover_art`·`cover_facts` 칸을 더해 AI 가 채우고 사람이 고친다. 로고·회사 이름은 설정(`deck_logo`·`deck_logo_small`·`deck_company`)으로 받는다.

**Tech Stack:** python-pptx, Pillow(이미 있음), Playwright(개발용 그림 만들기 스크립트만), pytest.

**Spec:** `docs/superpowers/specs/2026-12-01-proposal-skills-2-design.md`

## Global Constraints
- 명령은 `solbox/` 안에서. 영역 시험 `python -m pytest -q -W error -x tests/test_proposal_skills2.py`, 끝에 `python -m pytest -q -W error -n auto`.
- `pyproject.toml`·DB 모델·`migrate.py` 변경 없음. 로고 파일은 저장소에 올리지 않는다.
- 회사 팔레트 기준 색: 회색 `706F6F`, 빨강 `C00000`, 짙은 면 `2B2B2D`; 무채색 글자·면. 파란 계열 색은 새 덱에 나오지 않는다.
- 표지 세 마디: 0~3개, 값 8자·이름 10자 안쪽, AI 값의 숫자는 다른 장 고객 글에 있어야 한다.
- 표지 그림 id 19개 (정확히): `building-energy hvac solar ess power-grid metering-iot telecom-5g fiber datacenter ai-platform streetlight smart-city cctv-control road-its railway safety-disaster smart-factory water engineering`. 모르는 id → `engineering`.
- 로고·그림 파일이 없거나 못 읽어도 PPT 만들기는 실패하지 않는다 (품질 검사 경고).
- 로고 파일이 없으면 글자 로고를 그리지 않는다.
- 파이썬 3.11 문법, `pathlib`, `utf-8`, 화면 문구 한국어.

## Review Focus
1. 아주 긴 제목·요약·고객 이름 → 표지 칸 안에서 줄이고 넘치지 않는다. (Task 4 `test_cover_long_texts_fit`)
2. 로고 파일이 이미지가 아님/깨짐 → 로고 없이 만들고 경고. (Task 2 `test_bad_logo_file`)
3. 옛 구성안(표지에 새 칸 없음, 부제 "고객명 · 날짜") → 그림 `engineering`, 부제 숨김, 세 마디 줄 없음. (Task 4 `test_old_cover_outline`)
4. 다수 고객 제안(고객 없음, 그룹 이름) → 고객 줄에 그룹 이름. (Task 4 `test_cover_group_line`)
5. 편집 폼에서 세 마디를 `값|이름` 이 아닌 모양(이름 없음, 빈 줄, 4줄)으로 입력 → 빈 줄 무시, 이름 없으면 값만, 3줄까지. (Task 5 `test_form_cover_facts_parsing`)

---

### Task 1: 회사 팔레트

**Files:** Modify `app/deck.py:45-63`(색 토큰), `app/deck_gates.py:31-45,75-78,212-214,335-338`, `app/outline_export.py:28-29`; tests `tests/test_beta_af.py`, `test_beta_ag.py`, `test_beta_ak.py`, `test_beta_am.py`, `test_beta_ah.py` 의 팔레트 값; Create `tests/test_proposal_skills2.py`.

**Interfaces:**
- Produces: 이름은 그대로 두고 값만 바꾼다 (다른 코드가 이름으로 쓴다): `BRAND`=`2B2B2D`(짙은 면: 결론 띠·번호 원·표지 그림 면), `BRAND_DEEP`=`1D1D1F`(큰 숫자), `ACCENT`=`C00000`(빨강 강조: 막대·점·작은 라벨 글자), `BRAND_T2`=`706F6F`, `BRAND_T3`=`A7A6A6`, `BRAND_T4`=`D9D9DA`, `BRAND_PALE`=`EEEEEF`, `INK`=`1D1D1F`, `TEXT`=`3A3A3C`, `MUTE`=`6E6E73`, `CAPTION`=`8A8A8E`, `SOURCE`=`6E6E73`, `SURFACE2`=`F0F0F1`, `GRID_GREY`=`DADADC`, `HAIRLINE`=`EFEFF0`, `AXIS_GREY`=`BDBDC0`, `PAGE_BG`=`F7F7F8`. 새 상수 `COMPANY_GREY`=`706F6F`. 챕터 라벨 글자색은 `ACCENT`.
- `deck_gates`: `PALETTE_BRAND`(위 브랜드·강조 값) + `PALETTE_NEUTRAL`(무채색으로 다시 정리; 지금 코드가 쓰는 다른 중립 값 포함) = `PALETTE`. 옛 파란 팔레트 값은 `PALETTE_RETIRED` 로 옮긴다. "차트 색 위계" 문구는 "같은 회색의 명도로 가릅니다" 로. `_is_blue` 경고는 그대로(파란 색이 나오면 경고).
- `outline_export.design_rules` 색 줄: "회사 짙은 회색 #…, 회사 회색 #…, 강조 빨강 #…(작은 라벨·막대·점에만)" 꼴.
- 강조색 글자 규칙: 빨강은 `T_CAPTION`/`LABEL_PT` 크기 라벨 글자에만 허용 (`test_beta_af` 의 "강조색은 글자에 쓰지 않는다" 시험을 "강조색 글자는 라벨 크기 이하만" 으로 바꾼다).

- [ ] **Step 1:** `test_proposal_skills2.py::test_deck_uses_company_palette` — `outlined_proposal` 로 고객용 PPT 를 만들고 모든 도형 채움·선·글자 색을 모아 `deck_gates.PALETTE` 안이고, `_is_blue` 인 색이 없고, `C00000` 이 쓰였음. `test_quality_gate_has_no_palette_warning` — 같은 PPT 의 품질 검사에 "팔레트"·"차트 색" 경고 없음.
- [ ] **Step 2:** Run — FAIL (파란 색이 나온다).
- [ ] **Step 3:** 토큰·게이트·내보내기 문구를 바꾸고, 기존 팔레트 시험의 기대값을 새 팔레트로 옮긴다 (시험의 뜻은 유지).
- [ ] **Step 4:** Run `python -m pytest -q -W error -n auto tests/test_proposal_skills2.py tests/test_beta_a*.py tests/test_beta_b.py` — PASS.
- [ ] **Step 5:** Commit `feat(solbox): 제안서 PPT 를 회사 팔레트로`

### Task 2: 로고·회사 이름 설정과 본문 장 로고

**Files:** Modify `app/config.py`(설정 3개, `deck_background` 와 같은 경로 해석), `config.example.toml`, `app/deck.py`(`build_deck` 인자, 본문 장 머리 로고, 배경 규칙), `app/deck_gates.py`(경고), `app/routers/proposals.py:_write_deck_pair`; Test `tests/test_proposal_skills2.py`.

**Interfaces:**
- `Settings.deck_logo: Path | None = None`, `deck_logo_small: Path | None = None`, `deck_company: str = ""`.
- `deck.load_logo(path) -> bytes | None` (Pillow 로 열어 보고 PNG 바이트, 실패면 None + 로그).
- `build_deck(..., logo: Path | str | None = None, logo_small: Path | str | None = None, company: str = "", team: str = "", art_dir: Path | None = None)` — 기존 인자 그대로. `art_dir` 기본은 `deck_art.ART_DIR` (Task 3).
- 본문 장: 오른쪽 위(챕터 줄 높이, 오른쪽 끝 `RIGHT` 에 맞춤) 로고 높이 0.28in, `logo_small` 없으면 `logo`. 없으면 비움.
- 배경: `_background` 는 표지에 배경 그림을 깔지 않는다.
- `check_presentation(..., logo_missing: bool = False, art_missing: bool = False)` → 경고 `"#6 로고"`: "설정한 로고(deck_logo)를 읽지 못해 로고 없이 만들었습니다", `"#6 표지 그림"`: "표지 그림 파일이 없어 그림 없이 만들었습니다".
- 라우터: `logo=settings.deck_logo, logo_small=settings.deck_logo_small, company=settings.deck_company, team=(user.team.name if user.team else "")`.

- [ ] **Step 1:** 시험 — `test_config_logo_settings`(상대 경로 → 설정 파일 기준, 빈 값 → None), `test_body_logo_drawn`(tmp PNG 로고 → 본문 장마다 이름 "로고" 그림 하나, 표지 제외 확인은 Task 4), `test_logo_small_preferred`(두 파일 크기 다르게 → 본문은 small), `test_bad_logo_file`(텍스트 파일을 로고로 → 만들기 성공, 로고 그림 없음, 품질 검사에 `#6 로고`), `test_no_logo_no_text_logo`(로고 없음 → 어떤 글 상자에도 "kt" 나 회사 이름 글자 로고 없음), `test_route_passes_team_and_company`(팀 있는 사용자, `deck_company="kt engineering"` → 만든 표지 글에 "kt engineering <팀>"; Task 4 뒤에 통과하므로 Task 4 에서 확인해도 된다).
- [ ] **Step 2:** FAIL. **Step 3:** 구현. **Step 4:** `pytest tests/test_proposal_skills2.py tests/test_beta_ac.py tests/test_beta_ag.py` PASS. **Step 5:** Commit `feat(solbox): 회사 로고·회사 이름 설정과 본문 장 로고`

### Task 3: 표지 그림 19종

**Files:** Create `app/deck_art.py`, `app/static/deck_art/<id>.svg` ×19, `app/static/deck_art/<id>.png` ×19, `scripts/render_deck_art.py`; Test `tests/test_proposal_skills2.py`.

**Interfaces:**
- `ART_DIR = Path(__file__).parent / "static" / "deck_art"`, `DEFAULT_ART = "engineering"`
- `@dataclass(frozen=True) class Art: id: str; name: str; when: str`; `ARTS: tuple[Art, ...]` (19개, 스펙 목록 순서와 이름).
- `art_ids() -> list[str]`, `clean_art(value) -> str` (공백 정리·소문자, 목록에 없으면 `DEFAULT_ART`), `art_path(art_id: str, art_dir: Path | None = None) -> Path | None` (PNG 가 있으면 경로).
- `prompt_lines() -> str` — `- <id>: <name> (언제: <when>)` 줄들.
- 그림 규칙 (모두 공통, 시안 `cover.html` 오른쪽 면과 같은 화풍): viewBox `0 0 820 1080`(오른쪽 면 비율), 바탕 `#2B2B2D` + 40px 모눈(`#3A3A3D`), 주 선 흰·`#D9D9D9`(2.5px), 보조 선 `#8F8F93`, 빨강 `#C00000` 점·점선(신호·센서·흐름), 위 왼쪽 영문 라벨(18px, letter-spacing 3, `#706F6F`), 아래에 주제에 맞는 작은 도표 하나. 한국어 글자 없음. 글꼴은 `font-family="sans-serif"`.
- 스크립트: `python scripts/render_deck_art.py` 가 SVG 를 1640×2160 PNG 로 (Playwright chromium, deviceScaleFactor 2). 개발용이라 앱이 부르지 않는다.

- [ ] **Step 1:** 시험 — `test_art_registry`(19개, id 집합이 Global Constraints 와 같음, 이름·when 비지 않음), `test_art_files_exist`(각 id 의 SVG·PNG 가 있고 PNG 크기 1640×2160, SVG 에 한글 없음), `test_clean_art`(`" Solar "`→`solar`, `"없음"`→`engineering`, `None`→`engineering`), `test_prompt_lines`(19줄).
- [ ] **Step 2:** FAIL. **Step 3:** 모듈·SVG 19개(시안의 `building-energy` 부터)·스크립트를 쓰고 PNG 를 만든다. 19개를 한 장에 모은 확인용 그림을 scratchpad 에 만들어 눈으로 본다 (겹침·잘림 없음). **Step 4:** PASS. **Step 5:** Commit `feat(solbox): 제안서 표지 그림 19종`

### Task 4: 새 표지

**Files:** Modify `app/deck.py:_draw_cover`(다시 씀), `_cover_motif`(지움), `build_deck`; Test `tests/test_proposal_skills2.py`.

**Interfaces:**
- Consumes: Task 2 인자·`load_logo`, Task 3 `art_path`·`clean_art`.
- `build_deck` 의 `customer_name` 은 그대로, 새 인자 `customer_line: str = ""`(서버가 만든 고객 줄; 비면 `customer_name + " 귀중"`).
- 라우터: `customer_line = f"{target_name(p)} 귀중" + (f" · {p.project.name}" if p.project else "")`.
- 표지 배치 (인치, 16:9 13.333×7.5): 오른쪽 그림 면 x=7.63~13.333 전체 높이(그림 PNG 를 면에 꽉 채움, 없으면 `BRAND` 면), 맨 아래 빨간 띠 x=0~7.63, h=0.07. 왼쪽 여백 0.8: 로고(높이 0.52, y=0.64), 빨간 막대(0.27×0.03)+고객 줄(T_SMALL 굵게, ACCENT, y≈2.2), 제목(`T_DISPLAY`→`T_H1` 로 줄임, 굵게, INK, 두 줄 안, y≈2.55~3.9), 요약(T_H2, MUTE), 세 마디(값 T_H1 굵게 INK, 이름 T_CAPTION CAPTION, 칸 사이 회색 세로선), 아래 줄 y≈6.45 `제안일 <날짜>` · `제안 <회사> <팀>` (T_SMALL, 이름표 MUTE·값 INK 굵게).
- 부제 숨김: 부제에 `customer_name` 이 들어 있으면 그리지 않는다.
- 내부 검토용도 같은 표지.

- [ ] **Step 1:** 시험 — `test_cover_layout`(로고·그림·제목·요약·세 마디 3칸·제안일·"제안 kt engineering 에너지팀" 글 상자가 있고 모두 슬라이드 안, 그림 도형 이름 "표지 그림"), `test_cover_long_texts_fit`(제목 80자·요약 120자·고객 40자 → 각 글 상자 추정 줄 수가 칸 안, 글자 크기 ≥ T_H1), `test_old_cover_outline`(cover 에 `subtitle="한빛병원 · 2026.11"`, 새 칸 없음 → 부제 글 없음, 그림 engineering, 세 마디 없음), `test_cover_group_line`(customer_line="전국 지자체 귀중"), `test_cover_without_logo_and_team`(로고·회사·팀 없음 → "제안" 칸 없음, 로고 그림 없음), `test_cover_every_art`(19개 id 각각으로 만들기 성공), `test_cover_no_background_image`(배경 그림 설정 → 표지에는 배경 그림 없음, 본문 장에는 있음).
- [ ] **Step 2:** FAIL. **Step 3:** 구현. **Step 4:** `pytest tests/test_proposal_skills2.py tests/test_beta_a*.py tests/test_beta_b.py` PASS. **Step 5:** Commit `feat(solbox): 회사 로고·결론 제목·핵심 세 마디·주제 그림의 새 표지`

### Task 5: AI 가 채우는 표지 칸 + 편집 폼 + 검사

**Files:** Modify `app/ai/proposal_tasks.py`(`AISlide`·`CoverFact`, `_outline_prompt` 값), `app/ai/prompts/proposal_outline.md`(표지 규칙·예시), `app/ai/prompts/proposal_outline_review.md`(표지 칸 유지 한 줄), `app/proposals.py`(`clean_outline`, `_visible_texts`, `slide_from_form`), `app/templates/proposals/_slide_form.html`(표지 칸 두 개), `app/routers/proposal_outline.py`(폼 값 전달; 필요할 때만), `app/deck_gates.py`(세 마디 숫자 경고); Test `tests/test_proposal_skills2.py`.

**Interfaces:**
- `class CoverFact(BaseModel): value: str = ""; label: str = ""`; `AISlide.cover_art: str = ""`, `AISlide.cover_facts: list[CoverFact] = []`.
- `proposals.clean_cover_facts(facts: list, other_slides: list[dict]) -> list[dict]` — 공백 정리, 빈 값 버림, 값 8자·이름 10자 자르기, 값의 숫자(`_numbers`)가 `other_slides` 의 `_visible_texts` 숫자에 모두 있어야 남김, 3개까지. `clean_outline` 이 표지에 `cover_art=deck_art.clean_art(...)`·`cover_facts=clean_cover_facts(...)` 를 넣는다 (표지가 아닌 장에서는 두 칸을 지운다).
- `_visible_texts` 에 `cover_facts` 의 value·label 을 더한다 (검토의 숫자 검사·내부 경로 지우기가 따라온다).
- 프롬프트: 표지 예시를 `{"kind": "cover", "title": "결론형 제목", "subtitle": "이 제안을 한 문장으로", "cover_art": "<목록 id>", "cover_facts": [{"value": "2곳", "label": "실증 청사"}]}` 로; 표지 규칙에 그림 목록(`{{cover_art_list}}` ← `deck_art.prompt_lines()`)과 세 마디 규칙(뒤 장에 나오는 값만, 0~3개, 짧게). `subtitle_example` 값 바꿈. 한 장 다시 쓰기 표지 글(`SLIDE_*`)은 건드리지 않는다.
- 폼: 표지일 때 `cover_art` select(19개 한국어 이름), `cover_facts` textarea(`값 | 이름` 한 줄씩). `slide_from_form` 이 파싱: 빈 줄 무시, `|` 없으면 값만, 앞 3줄. 사람 값은 숫자 검사 없이 저장.
- `deck_gates`: 표지 세 마디 값의 숫자가 다른 장 글에 없으면 경고 `"표지 세 마디"`: "표지 핵심 세 마디의 숫자가 본문에 없습니다: …". `check_presentation` 에 `cover_fact_numbers_missing: list[str] = []` 인자로 받는다 (`build_deck` 이 계산).

- [ ] **Step 1:** 시험 — `test_clean_cover_facts`(본문에 "2곳" 있음/없음, 숫자 없는 값 남김, 4개→3, 긴 값 자름), `test_clean_outline_cover_fields`(모르는 그림 → engineering, 본문 장의 cover_* 지움), `test_outline_prompt_lists_art`(구성안 호출 stdin 에 19개 id), `test_review_counts_cover_facts`(검토본이 세 마디에 초안에 없는 숫자 → 검토 버림), `test_form_cover_facts_parsing`(`"2곳 | 실증 청사\n\n6월 전\nA|B\nC|D"` → 3개, 둘째는 이름 빈 값), `test_form_cover_art_saved`(select 값 저장, 화면에 선택 표시, 고침 표시 규칙으로 POST), `test_gate_cover_fact_numbers`(사람이 넣은 "99%" → 품질 검사 경고).
- [ ] **Step 2:** FAIL. **Step 3:** 구현. **Step 4:** `pytest tests/test_proposal_skills2.py tests/test_proposal*.py tests/test_beta_ai.py tests/test_beta_aj.py tests/test_outline_edit.py tests/test_beta_i.py` PASS. **Step 5:** Commit `feat(solbox): AI 가 표지 그림과 핵심 세 마디를 고르고 사람이 고친다`

### Task 6: 문서·전체 시험·시범 PPT

**Files:** Modify `docs/rules/제안서와-PPT.md`(묶음 규칙), `docs/rules/README.md`, `docs/디자인컨셉.md`(제안서 PPT 팔레트 절), `docs/운영가이드.md`(`deck_logo`·`deck_logo_small`·`deck_company`), `docs/화면구성도.md`·`templates/help.html`(표지 칸 편집), `README.md`(필요하면).

- [ ] **Step 1:** 문서 고침.
- [ ] **Step 2:** `python -m pytest -q -W error -n auto` — 실패 0.
- [ ] **Step 3:** scratchpad 의 시범 스크립트(`demo/run_demo.py`)를 회사 로고(양식에서 꺼낸 PNG)·`deck_company` 로 다시 돌려 표지와 본문을 그림으로 확인 (저장소에 넣지 않음).
- [ ] **Step 4:** Commit `docs(solbox): 회사 테마·표지 문서`
