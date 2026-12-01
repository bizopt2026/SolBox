# 제안서 스킬 3 (덱 재구성) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** 섹션·목차·간지, 장 모양(variant) 7종, 아이콘, 글 분량 규칙으로 제안서 덱을 재구성한다 (설계 `docs/superpowers/specs/2026-12-02-proposal-deck-3-design.md`, 샘플 20장).

**Architecture:** 구성안 장에 `section`·`variant`·`icons`(주 항목과 같은 순서의 아이콘 이름 목록) 칸, 구성안 맨 위에 `sections: [{name, summary}]`. `clean_outline` 이 정리하고 섹션 순으로 안정 정렬한다. `deck.py` 는 섹션 이름표 머리·목차·간지(본문 12장 이상)·짙은 마무리를 그리고, 새 모양 그리기는 `app/deck_layouts.py` 에 둔다(모양 한도를 넘으면 기본 모양). 아이콘은 Lucide(ISC) PNG 를 `app/static/deck_icons/{white,slate}/` 에 담는다.

**Spec:** `docs/superpowers/specs/2026-12-02-proposal-deck-3-design.md`

## Global Constraints
- 장 종류 9가지 그대로. 옛 구성안(새 칸 없음)은 지금처럼 그린다 (`variant` 비면 기본 모양, `section` 비면 이름표 없이 지금 챕터 라벨).
- 모양 값 (첫 값이 기본): bullets `grid|icon_cards|summary_flow`, two_column `cards|risk_cards`, table `plain|comparison`, steps `steps|roadmap`, kpi `cards|hex`, diagram(hub) `hub|ring`, closing `dark`.
- 모양 한도 (넘으면 기본 모양): icon_cards 3~5개, summary_flow 정확히 3줄, risk_cards 2~4쌍, comparison 열 3~4·행 2~7, roadmap 3~5단계, hex 2~4개, ring 정확히 4개.
- 기본 섹션 `과제|제안|실행|효과|왜 우리인가`. 지침 머리말 `sections: A|B|C` 가 있으면 그것. 핵심 요약 장 섹션은 "핵심 요약"(목차 제외).
- 간지: 본문 장(표지·목차·간지·마무리 제외) 12장 이상일 때만, 섹션마다 한 장, 그림은 섹션 순서대로 `deck_art` 에서 돌려 쓴다.
- 글 분량: 장 본문 150자 안쪽 (품질 검사 `글 분량` 경고).
- 표·카드는 본문 영역 폭·높이를 채운다.
- 숫자·출처 규칙, 고객용 경로 지우기는 새 칸에도 적용.
- `pyproject.toml`·DB 변경 없음. 파이썬 3.11.

## Review Focus
1. 옛 구성안·옛 저장 장(칸 없음)의 PPT·편집 폼 → 지금과 같음. (T2·T4 `test_old_outline_unchanged`)
2. AI 가 모르는 모양·아이콘·섹션 → 기본 모양·아이콘 없음·앞 장 섹션. (T2 `test_clean_section_variant_icons`)
3. 모양 한도 초과(아이콘 카드 7개 등) → 기본 모양으로 쪽 나눔. (T5 `test_variant_overflow_falls_back`)
4. 편집 폼 저장이 아이콘·모양·섹션을 잃지 않음. (T2 `test_form_round_trip_new_fields`)
5. 본문 12장 미만/이상에서 간지 유무, 목차 항목 = 섹션 순서. (T4 `test_agenda_and_dividers`)

---
### Task 1: 아이콘 자산
Files: `app/deck_icons.py`(ICONS: 이름→뜻, `icon_path(name, tone)`, `clean_icon`, `prompt_lines`), `app/static/deck_icons/{white,slate}/<name>.png`(128px), `app/static/deck_icons/LICENSE-lucide.txt`, `scripts/render_deck_icons.js`. Test `tests/test_proposal_deck3.py::test_icon_registry_and_files`.
### Task 2: 구성안 칸·정리·폼·지침 섹션
`AISlide.section/variant/icons`, `Outline.sections`, `skills.Skill.sections`, `proposals.clean_outline`(정규화·안정 정렬·섹션 요약), `slide_from_form/slide_to_form`(variant select·section·icons 줄), 템플릿 `_slide_form.html`, 라우터 FIELDS, `ontology.SLIDE_FORM_LABELS`, `ontology.SLIDE_VARIANTS`. 지침 5종 `sections:` 머리말.
### Task 3: 프롬프트
`proposal_outline.md`: 섹션 목록(`{{sections}}`), 장마다 `section`, 모양 안내, 아이콘 목록(`{{icon_list}}`), 150자, 핵심 요약 `summary_flow`, 위험과 대응 기본 포함, 마무리 다음 단계. 검토 프롬프트: 칸 유지. 한 장 다시 쓰기: 칸 유지.
### Task 4: 덱 뼈대
`deck.py`: 섹션 이름표 머리, 목차 장, 간지, 짙은 마무리(`dark`), 쪽 번호 체계. `build_deck` 이 페이지 목록에 목차·간지를 끼운다. 품질 검사가 새 장을 표지처럼 건너뛰게.
### Task 5: 새 모양 7종
`app/deck_layouts.py` + `deck._draw_body` 분기 + `paginate` 한도.
### Task 6: 검사·문서·검증·병합
`deck_gates` 글 분량 경고, 규칙·운영·도움말 문서, 전체 시험, 실제 Claude 시범, 최종 검토, main 병합.
