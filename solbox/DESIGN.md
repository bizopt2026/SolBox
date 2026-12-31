---
name: 솔박스
description: 매일 여는 사내 업무 도구. 조용한 바탕, 의미에만 쓰는 색, 화면마다 주 행동 하나, 눈에 보이는 흐름, 출처와 AI 글이 드러나는 화면.
colors:
  bg: "#f3f5f9"
  surface: "#ffffff"
  sunken: "#eceff5"
  line: "#dde2ec"
  line-2: "#c9d1e0"
  ink: "#141a2b"
  ink-2: "#4a5368"
  ink-3: "#5f687c"
  brand: "#2447d6"
  brand-ink: "#ffffff"
  brand-soft: "#e7ecff"
  brand-line: "#c9d4fb"
  brand-deep: "#16308f"
  brand-wash: "#f5f6ff"
  brand-wash-line: "#dfe3fb"
  bar: "#aab3c5"
  ok: "#0f7a55"
  ok-soft: "#dcf5ea"
  ok-line: "#a8dcc5"
  warn: "#9a5b00"
  warn-soft: "#fff0d1"
  warn-line: "#f1d08a"
  bad: "#b3261e"
  bad-soft: "#fde4e1"
  bad-line: "#f0b4ae"
  bad-deep: "#8f1d17"
  violet: "#5b3fc4"
  violet-soft: "#ece7ff"
  slate: "#4a5368"
  slate-soft: "#e6e9f0"
typography:
  headline:
    fontFamily: "Pretendard Variable, Pretendard, Malgun Gothic, Apple SD Gothic Neo, sans-serif"
    fontSize: "24px"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "-0.02em"
  title:
    fontFamily: "Pretendard Variable, Pretendard, Malgun Gothic, Apple SD Gothic Neo, sans-serif"
    fontSize: "16px"
    fontWeight: 600
    lineHeight: 1.4
    letterSpacing: "0"
  card-title:
    fontFamily: "Pretendard Variable, Pretendard, Malgun Gothic, Apple SD Gothic Neo, sans-serif"
    fontSize: "15px"
    fontWeight: 600
    letterSpacing: "0"
  body:
    fontFamily: "Pretendard Variable, Pretendard, Malgun Gothic, Apple SD Gothic Neo, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.6
  note:
    fontFamily: "Pretendard Variable, Pretendard, Malgun Gothic, Apple SD Gothic Neo, sans-serif"
    fontSize: "13px"
    fontWeight: 400
  label:
    fontFamily: "Pretendard Variable, Pretendard, Malgun Gothic, Apple SD Gothic Neo, sans-serif"
    fontSize: "12px"
    fontWeight: 600
    letterSpacing: "0"
  mono:
    fontFamily: "ui-monospace, Cascadia Mono, Consolas, D2Coding, monospace"
    fontSize: "12px"
rounded:
  sm: "8px"
  md: "10px"
  pill: "999px"
spacing:
  s1: "4px"
  s2: "8px"
  s3: "12px"
  s4: "16px"
  s5: "24px"
  s6: "32px"
  card-pad: "20px"
components:
  button:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "6px 14px"
    height: "36px"
  button-hover:
    backgroundColor: "{colors.sunken}"
  button-primary:
    backgroundColor: "{colors.brand}"
    textColor: "{colors.brand-ink}"
    rounded: "{rounded.sm}"
    padding: "6px 14px"
    height: "36px"
  button-primary-hover:
    backgroundColor: "{colors.brand-deep}"
  button-danger:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.bad}"
    rounded: "{rounded.sm}"
    padding: "6px 14px"
  button-danger-hover:
    backgroundColor: "{colors.bad-soft}"
  button-danger-fill:
    backgroundColor: "{colors.bad}"
    textColor: "{colors.brand-ink}"
    rounded: "{rounded.sm}"
  button-danger-fill-hover:
    backgroundColor: "{colors.bad-deep}"
  button-ghost:
    backgroundColor: "transparent"
    textColor: "{colors.ink-2}"
    rounded: "{rounded.sm}"
    padding: "6px 14px"
  button-small:
    rounded: "{rounded.sm}"
    padding: "2px 10px"
    height: "28px"
    typography: "{typography.note}"
  upload-cta:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.brand}"
    rounded: "{rounded.md}"
    padding: "0 12px"
    height: "36px"
  upload-cta-hover:
    backgroundColor: "{colors.brand-soft}"
  input:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "6px 10px"
    height: "36px"
  card:
    backgroundColor: "{colors.surface}"
    rounded: "{rounded.md}"
    padding: "{spacing.card-pad}"
  badge:
    backgroundColor: "{colors.slate-soft}"
    textColor: "{colors.slate}"
    rounded: "{rounded.pill}"
    padding: "1px 8px"
    typography: "{typography.label}"
  badge-brand:
    backgroundColor: "{colors.brand-soft}"
    textColor: "{colors.brand-deep}"
  badge-ok:
    backgroundColor: "{colors.ok-soft}"
    textColor: "{colors.ok}"
  badge-warn:
    backgroundColor: "{colors.warn-soft}"
    textColor: "{colors.warn}"
  badge-bad:
    backgroundColor: "{colors.bad-soft}"
    textColor: "{colors.bad}"
  badge-violet:
    backgroundColor: "{colors.violet-soft}"
    textColor: "{colors.violet}"
  chip:
    backgroundColor: "{colors.sunken}"
    textColor: "{colors.ink}"
    rounded: "{rounded.pill}"
    padding: "1px 8px"
    typography: "{typography.note}"
  chip-filter:
    backgroundColor: "{colors.brand-soft}"
    textColor: "{colors.brand-deep}"
    rounded: "{rounded.pill}"
    padding: "4px 6px 4px 12px"
  work-chip:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink-2}"
    rounded: "{rounded.pill}"
    padding: "0 14px"
    height: "36px"
    typography: "{typography.note}"
  nav-item:
    textColor: "{colors.ink-2}"
    rounded: "{rounded.sm}"
    padding: "4px 10px"
  nav-item-current:
    backgroundColor: "{colors.brand-soft}"
    textColor: "{colors.brand-deep}"
  nav-badge:
    backgroundColor: "{colors.brand}"
    textColor: "{colors.brand-ink}"
    rounded: "9px"
    padding: "0 6px"
    height: "18px"
  seg-tab:
    backgroundColor: "{colors.sunken}"
    textColor: "{colors.ink-2}"
    padding: "0 12px"
    height: "30px"
    typography: "{typography.note}"
  seg-tab-current:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink}"
  stage-step:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.ink-3}"
    padding: "10px 12px"
    height: "44px"
  stage-step-current:
    backgroundColor: "{colors.surface}"
    textColor: "{colors.brand-deep}"
  stage-step-done:
    backgroundColor: "{colors.sunken}"
    textColor: "{colors.ink-2}"
  stage-step-armed:
    backgroundColor: "{colors.warn-soft}"
    textColor: "{colors.warn}"
  stage-step-hold-current:
    backgroundColor: "{colors.slate-soft}"
    textColor: "{colors.ink}"
  stage-step-lost-current:
    backgroundColor: "{colors.bad-soft}"
    textColor: "{colors.bad}"
  flash:
    backgroundColor: "{colors.ok-soft}"
    textColor: "{colors.ok}"
    rounded: "{rounded.sm}"
    padding: "10px 14px"
  flash-warn:
    backgroundColor: "{colors.warn-soft}"
    textColor: "{colors.warn}"
  flash-error:
    backgroundColor: "{colors.bad-soft}"
    textColor: "{colors.bad}"
  notice:
    backgroundColor: "{colors.warn-soft}"
    textColor: "{colors.warn}"
    rounded: "{rounded.sm}"
    padding: "10px 14px"
  error:
    backgroundColor: "{colors.bad-soft}"
    textColor: "{colors.bad}"
    rounded: "{rounded.sm}"
    padding: "10px 14px"
  confirm-inline:
    backgroundColor: "{colors.bad-soft}"
    textColor: "{colors.bad}"
    rounded: "{rounded.sm}"
    padding: "4px 6px 4px 10px"
  summary-confirm:
    backgroundColor: "{colors.brand-wash}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "12px 16px"
  job-box:
    backgroundColor: "{colors.sunken}"
    textColor: "{colors.ink-2}"
    rounded: "{rounded.sm}"
    padding: "12px 14px"
  chat-user:
    backgroundColor: "{colors.brand}"
    textColor: "{colors.brand-ink}"
    rounded: "12px"
    padding: "10px 14px"
  chat-assistant:
    backgroundColor: "{colors.sunken}"
    textColor: "{colors.ink}"
    rounded: "12px"
    padding: "10px 14px"
  chat-web:
    backgroundColor: "{colors.brand-wash}"
    textColor: "{colors.ink}"
    rounded: "12px"
    padding: "10px 14px"
  tab-add:
    backgroundColor: "{colors.brand}"
    textColor: "{colors.brand-ink}"
    rounded: "50%"
    size: "44px"
---

> 2026-12-13부터 화면 기준의 원본은 [`DESIGN-SYSTEM.md`](DESIGN-SYSTEM.md)예요. 이 파일은 디자인 도구 impeccable이 읽는 형식이라 남겨 두고, 값이 다르면 `DESIGN-SYSTEM.md`를 따라요.

# Design System: 솔박스

<!-- 정본은 코드다: 토큰·구성 요소 클래스는 app/static/app.css 의 :root 와 구역 4·5, 매크로는 app/templates/_macros.html, 배지 색은 app/ontology.py 의 CODE_TONES, 메뉴는 NAV_GROUPS·NAV_ITEMS·NAV_SCOPES, 셸과 표지 SVG 는 app/templates/base.html. 값을 바꾸면 이 파일과 곁 파일 .impeccable/design.json, 사람용 docs/디자인컨셉.md 를 함께 고친다. -->

## Overview

**Creative North Star: "차분한 작업대"**

솔박스는 사업개발 TF 가 매일 여는 업무 도구다. 화려할 필요는 없다. 열면 오늘 할 일과 지금 단계가 바로 보이고, 실수로 지울 일이 없어야 한다. 그래서 바탕은 조용한 차가운 회색이고, 글은 짙은 남먹색이고, 색은 뜻이 있을 때만 나온다. 브랜드 남색은 주 버튼, 링크, 현재 위치, 초점에만 쓴다. 의미 색(완료·주의·위험·보라·중립)은 단계와 상태에만 쓴다.

밀도는 "업무 도구다운 촘촘함"이다. 본문 14px, 카드 안쪽 20px, 목록 표 줄 위아래 8px(다른 표 10px)이다. 넓은 회사 모니터에서는 한 화면에 많이 보이고, 휴대폰에서는 기록 한 가지에 집중한다. 제목은 다른 글꼴 없이 Pretendard 의 굵기(600)와 크기로 구분한다. 장식용 그림자, 그라데이션, 애니메이션은 쓰지 않는다. 움직임은 진행 표시(AI 상태 점, 점 세 개, 정리 중 뼈대, 진행 상자의 점)와 성공 알림이 접히며 사라질 때뿐이다.

일의 흐름이 화면의 뼈대다. 준비 단계, 영업기회 단계, 제안 진행 단계는 모두 단계 막대로 보이고, 목록·상세·폼의 세 가지 틀이 모든 화면에 되풀이된다. 사용자는 새 화면에서도 어디에 무엇이 있는지 이미 안다.

정보는 정확해야 쓸모가 있다(`docs/본질과-매니페스토.md` 원칙 1·3). 그래서 화면은 정보가 어디서 왔는지와 누가 썼는지를 숨기지 않는다. 근거는 출처 칩으로 이어지고, 근거가 없거나 확인할 수 없으면 "출처 없음"·"출처 확인 불가"·"본문 미확인" 배지가, 볼 수 없는 다른 팀 기록이면 "B팀 활동 기록 · 볼 수 없음" 칩이 그 자리에 남는다. AI 가 쓴 글은 "AI 생성"·"AI 문구 · 확인해 주세요" 배지로 표시되고, 집계에 없는 숫자에는 "숫자 확인"이 붙는다.

**Key Characteristics:**
- 무채색 바탕 위에 브랜드 남색 하나, 의미 색은 "글자색 + 옅은 바탕(+ 테두리)" 한 쌍으로만 쓴다
- 화면마다 꽉 찬 남색 버튼(주 행동)은 하나다
- 목록·상세·폼의 세 가지 틀과 같은 제목 줄(`page_header`)
- 흐름은 단계 막대로, 상태는 배지로 보인다
- 출처와 확인할 점이 드러난다: 출처 칩, "출처 없음"·"출처 확인 불가"·"본문 미확인"·"볼 수 없음" 표시, 확인 항목 배지
- AI 가 쓴 글은 표시된다("AI 생성", "AI 문구 · 확인해 주세요"). AI 상태는 위쪽 줄의 점으로 늘 보이고, AI 결과는 사람이 저장해야 반영되는 초안이다
- 스크립트 없이도 동작하고 외부 글꼴·아이콘·CDN 을 부르지 않는다

## Colors

차가운 회색 바탕 위에 깊은 울트라마린 남색 하나를 쓰는, 의미 중심의 절제된 팔레트다. `:root` 에는 색 말고도 `--focus`(= `brand`)와 `--scrim`(`rgba(20,26,43,.45)`, 단축키 창 뒤 막)이 있다.

### Primary
- **작업대 남색 (Workbench Ultramarine)** (`brand`): 주 버튼, 글 속 링크, 사이드 메뉴의 현재 위치 아이콘, 단계 막대의 현재 단계 밑줄(2px), 키보드 초점 테두리. 꽉 찬 면은 화면마다 주 버튼 하나가 원칙이고, 그 밖에는 작은 표시에만 쓴다: 메뉴 옆 건수 배지(`.nav-badge`, 확인 대기·새 입찰 공고), 걸러 보기 건수 점(`.more-dot`), 제안 단계 막대·지금 제안 구역·펼친 구성안 장의 번호 원, 휴대폰 아래 탭의 ＋ 원, 내가 쓴 대화 말풍선.
- **깊은 남색 (Deep Ink Blue)** (`brand-deep`): 주 버튼에 마우스를 올렸을 때, 현재 메뉴·현재 단계의 글자, 브랜드 배지의 글자, 검색 결과 제목.
- **옅은 남색 (Ultramarine Mist)** (`brand-soft`, `brand-line`, `brand-wash`, `brand-wash-line`): 현재 메뉴 바탕, 선택 바탕, 걸러 보기 칩, j·k 로 고른 목록 줄, "+ 파일 올리기" 테두리(`brand-line`)와 올렸을 때 바탕, 여러 개 고르기로 고른 줄과 웹 조사 메모 말풍선(`brand-wash`).

### Secondary
의미 색은 장식이 아니라 상태의 이름이다. 늘 글자색 + 옅은 바탕(+ 테두리) 한 쌍으로 쓴다. 코드 값의 색은 `ontology.CODE_TONES` 에서만 온다.
- **완료 초록** (`ok`, `ok-soft`, `ok-line`): 제안 준비됨, 수주, 제안서 완료, 저장 완료, 저장 성공 알림, AI 사용 가능 점, 끝낸 후속 조치 체크, 업무 보고 숫자의 오름.
- **주의 호박** (`warn`, `warn-soft`, `warn-line`): 고객 반응 확인, 제안 중, 구성안, 확인할 점, "본문 미확인", 업무 보고 "숫자 확인", 진행 중, 안내 상자, AI 작업 중·실패 점, 새로 생긴 칩, 입찰 공고 별표, 단계 막대의 "한 번 더 누르면" 되묻기, 운영·베타 구분 표지, 검색어 강조(`mark`).
- **위험 빨강** (`bad`, `bad-soft`, `bad-line`, `bad-deep`): 오류, 삭제 버튼 글자, 되묻기 상자와 그 안의 꽉 찬 [삭제](올리면 `bad-deep`), 기한 지남, 실패 단계, 근거 문제, "출처 없음"·"출처 확인 불가", AI 사용 불가 점, 고쳐 쓰기 충돌.
- **접수 보라** (`violet`, `violet-soft`): 아이템 접수, 협상, 다듬기, 확인 대기 정리안, "AI 생성" 배지, 업무 보고 "AI 문구 · 확인해 주세요" 배지, 사용자 동그라미(아바타).
- **중립 슬레이트** (`slate`, `slate-soft`): 보류, 대상 지정, 기본 배지.

### Neutral
- **차가운 종이** (`bg`): 앱 전체 바탕.
- **흰 면** (`surface`): 카드, 표, 사이드 메뉴, 위쪽 줄, 입력칸, 보조 버튼.
- **움푹한 면** (`sunken`): 표 머리, 칩 바탕, 구분 탭 길, 마우스를 올린 메뉴·버튼, 지난 단계, 비활성 입력칸, AI 답 말풍선, 진행 상자.
- **선** (`line`, `line-2`): 카드·표 구분선은 `line`, 버튼·입력칸 테두리는 더 진한 `line-2`.
- **먹색 글** (`ink`, `ink-2`, `ink-3`): 본문·제목은 `ink`, 보조 글·메뉴는 `ink-2`, 설명·표 머리·자리표시 글은 `ink-3`(흰 바탕에서도 4.5:1 이상).
- **차트 회색** (`bar`): 홈 차트(발굴 흐름 띠·영업기회 단계)에서 강조하지 않는 막대.

### Named Rules
**The 주 행동 하나 Rule.** 꽉 찬 브랜드 남색 버튼은 화면마다 다음 동작 하나에만 쓴다. "+ 파일 올리기", 현재 단계, 현재 메뉴, 구분 탭처럼 어디서나 보이는 것은 옅은 바탕이나 밑줄로 표시한다. 휴대폰은 아래 탭의 ＋가 주 행동이라 제목 줄의 "활동 기록 쓰기"가 보조 버튼 모양이 되고, 아무것도 없는 목록은 빈 상자의 버튼이 주 동작이라 제목 줄의 같은 만들기 버튼을 숨긴다.

**The 의미에만 색 Rule.** 색은 단계·상태·동작의 뜻이 있을 때만 쓴다. 코드 값(단계·상태·종류)의 색은 `ontology.CODE_TONES` 한 곳에서 정하고, 템플릿은 `tone-*` 클래스만 쓴다(`pill` 매크로). 새 색은 `:root` 토큰을 먼저 더하고, 화면에 색 값을 바로 쓰지 않는다.

**The 한 막대만 강조 Rule.** 차트는 하나만 강조한다. 홈 영업기회 단계는 진행 중 단계 중 가장 긴 막대만 남색, 수주는 완료 색, 나머지는 `bar` 회색이다. 발굴 흐름 띠는 제안 준비됨만 완료 색이다.

## Typography

**Display Font:** 없음 (제목도 본문 글꼴의 굵기로 구분)
**Body Font:** Pretendard Variable (with Pretendard, Malgun Gothic, Apple SD Gothic Neo, sans-serif)
**Label/Mono Font:** ui-monospace (with Cascadia Mono, Consolas, D2Coding) — 경로·원문 값·볼 수 없는 출처 칩(`.chip.raw`)에만

**Character:** 한 가족의 글꼴로 단정하게 쓴다. 차례는 크기와 색이 맡고, 굵기는 600에서 멈춘다. 앱에 담은 글꼴(`app/static/fonts/`, OFL, `base.html` 이 미리 받는다)이라 사내망에서도 똑같이 보인다. 줄바꿈은 낱말(띄어쓰기) 단위(`word-break: keep-all`)이고, 띄어쓰기 없이 긴 주소·경로는 칸을 넘기 전에 끊는다.

### Hierarchy
- **Headline** (600, 24px, 1.25, -0.02em): 화면 제목(`h1`), `page_header` 한 곳. 600px 이하 22px, 로그인 카드 22px.
- **Title** (600, 16px, 1.4, 자간 0): 구역 제목(`h2`), 홈 "그 밖의 현황".
- **Card Title** (600, 15px): 카드 제목, 카드 머리 줄, 제안 단계 구역·구성안 장 제목.
- **Body** (400, 14px, 1.6): 본문, 입력칸, 표. 목록 표 제목 칸의 보조 줄은 최대 62ch.
- **Note** (400~600, 13px): 칩, 구분 탭, 작은 버튼, AI 상태, 카드 머리의 링크, 폼 칸 이름표(600, `ink-2`).
- **Label** (600, 12px, 자간 0): 표 머리, 메뉴 묶음 이름, 경로, 배지(500), 칸 도움말(400). 12px 밑으로 내리지 않는다(예외: 메뉴 옆 숫자 배지·운영 표지 11px, 정렬 표시).
- **Brand** (600, 17px): 사이드 표지 옆 "솔박스".

### Named Rules
**The 굵기 600 Rule.** 제목은 다른 글꼴 대신 600 굵기로 구분하고, 600을 넘기지 않는다.

**The 한글 자간 0 Rule.** 한글 라벨에 자간을 벌리지 않고 대문자 변환도 쓰지 않는다. 화면 제목(24px)만 살짝 좁히고(-0.02em) 구역·카드 제목은 0이다.

**The 숫자 줄맞춤 Rule.** 표 안 숫자는 고정폭 숫자(`tabular-nums`)이고 금액 칸(`.amt`)만 오른쪽 정렬이다(날짜 칸은 왼쪽).

## Layout

- **셸:** 왼쪽 사이드 메뉴(232px: 표지 → "+ 파일 올리기" → 묶음 메뉴 → 도움말 → 내 이름·로그아웃) + 위쪽 줄(60px, 검색칸·"AI 진행" 쟁반·AI 상태만, 위에 붙음) + 가운데 쪽(`.page`, 최대 1240px, 안쪽 22px 24px 48px, 컨테이너 질의의 기준). 화면을 옮기는 메뉴는 모든 폭에서 사이드 한 곳이다("왼쪽은 갈 곳, 위는 할 일").
- **메뉴 구조** (`ontology.NAV_GROUPS`·`NAV_ITEMS`): 오늘(홈·받은 함·기록·보고·AI 대화, 2026-12-21 7개 → 4개) · 사업기획(사업 방향·과제, 접힘) · 재료 모으기(고객 니즈·솔루션·파트너·사업 모델·리서치·입찰 공고·본부 영업기회, 접힘) · 영업(고객·영업기회·제안·프로젝트·계약) · 관리(사용자·시스템·AI 작업·중복 정리·삭제 기록, 관리자만, 접힘). 접힌 묶음(`FOLDED_NAV_GROUPS`)은 그 묶음 화면이면 펼치고, 아니면 펼친 상태를 브라우저가 기억한다. 메뉴 하나가 두 화면을 품으면(`NAV_SCOPES`) 그 목록 화면의 제목 위에 밑줄 탭으로 전환한다: 받은 메모 / 올린 파일(확인 대기 수 배지), 기록 / 보고, 대화 / 반영 대기, 운영 중 사업 모델 / 신규 사업, 입찰 공고 / 발주계획.
- **세 가지 틀:** 목록(제목 줄 → 도구 줄: 구분 탭·검색·"조건 고르기" 펼침·정렬 → 목록 표 → 쪽 넘기기), 상세(제목 줄: 삭제 → 수정 → 다음 동작 하나 → 단계 막대 → 두 칸: 왼쪽 내용 카드 8/12, 오른쪽 "연결된 것"·AI 칸·기록 정보 4/12; 영업기회·고객·솔루션은 오른쪽 맨 위에 팀 대화), 폼(가운데 920px 한 칸, 두 칸 격자는 760px 이상 → 맨 밑 저장 막대). 상세의 두 칸은 쪽 본문이 960px 이상일 때만 나란하다(컨테이너 질의). AI 대화 화면도 같은 기준으로 세 칸(대화 목록 13rem · 대화 · 이 기록 17rem)이 된다.
- **홈:** 제목 줄(오늘 할 일 한 문장 + "활동 기록 쓰기") → 처음 안내(닫지 않은 사람만) → 성과 한 줄(넷) → 오늘 할 일 한 목록(접힌 "곧 할 일") → 이어서 하기 → "그 밖에 챙길 것" 칩(0 이 아닌 것만) → 접힌 "그 밖의 현황"(영업기회 단계, 최근 활동, 진행 중인 제안, 리서치, 솔루션 준비 흐름). 900px 밑에서 성과 한 줄은 두 칸, 접힌 안의 두 열은 한 줄로 쌓인다.
- **간격:** 4의 배수(4·8·12·16·24·32px). 카드 사이 16px(`--gap`), 카드 안쪽 20px(1099px 이하 16px). 카드 안 요소 사이는 카드 간격과 같다.
- **반응형:**
  - 1320px 이상: 사이드 메뉴 + 위쪽 줄(AI 상태 점 + 글).
  - 1100~1319px: AI 상태를 점만 보인다(정상이 아니면 점 + 짧은 글, 긴 글은 title). 검색칸의 `/` 표시를 숨긴다. 높이 960px 이하에서는 메뉴 줄 간격을 더 줄여 접힌 관리까지 한눈에 든다.
  - 760~1099px(태블릿): 사이드 메뉴를 숨기고 위에 붙는 한 줄(높이 58px: 표지·검색·"+ 파일 올리기"·"AI 진행"·AI 상태·"메뉴" 펼침). 메뉴 전체·내 정보·도움말·로그아웃은 "메뉴" 펼침(두 칸 격자, 뒤를 흐리게 덮음) 안에 있다. 검색칸 글자는 16px.
  - 759px 이하(휴대폰): 머리 한 줄(표지·검색·AI 상태·"메뉴" 펼침, 올리기는 펼침 안)이고 위에 붙지 않는다(`--top-h: 0`). 아래 고정 탭(홈·활동·＋활동 기록 쓰기·영업기회·고객). 탭의 ＋가 주 행동이라 제목 줄의 "활동 기록 쓰기"는 보조 버튼 모양이 된다. 저장 막대는 탭 높이(`--tab-h`)만큼 올라서고, 글을 쓰는 동안은 탭을 숨긴다. 목록 제목 줄에 버튼이 셋 이상(또는 버튼 둘)이면 제목 밑으로 내려간다. 단계 막대는 칸 여백·글자를 줄인다.
  - 600px 이하: 목록 표의 보조 칸(`.col-sec`)과 머리 줄을 숨기고(머리 줄은 화면 읽기용) 제목 밑 한 줄(`row-meta`)로 모은다. 상세 제목 줄은 주 버튼이 한 줄을 다 쓰고 그 밑에 수정·삭제가 나란하다. 정의 목록은 한 칸, AI 상태는 점 + 짧은 글 알약.
  - 정렬: 1100px 이상은 도구줄의 고르기 칸 하나, 그 밑 폭에서는 "조건 고르기·정렬" 펼침(`.tool-more`, 모든 폭에 있다) 안이다.

### Named Rules
**The 세 가지 틀 Rule.** 새 화면은 목록·상세·폼 중 하나의 틀로 만든다. 제목 줄은 언제나 `page_header`(또는 `list_head`·`detail_head`) 하나다.

**The 휴대폰은 기록 Rule.** 휴대폰에서는 메모 칸이 첫 화면에 보여야 하고(메모 화면은 제목 밑 설명·칸 도움말을 숨긴다), 1099px 이하 검색칸 글자는 16px(눌러도 확대되지 않게)이다.

## Elevation & Depth

거의 평평하다. 깊이는 바탕 세 단(`bg` → `surface` → `sunken`)과 1px 선으로 나타내고, 그림자는 아주 옅은 하나만 카드·표 상자·흐름 띠에 깐다. 떠 있는 것(메뉴 펼침, 검색 추천, 단축키 창, 아래에 붙는 저장 막대, 화면 밑에 띄운 후속 조치 알림)에만 조금 더 짙은 그림자를 쓴다. "메뉴" 펼침 뒤에는 옅은 먹색 막(`rgb(15 23 42 / .28)`), 단축키 창 뒤에는 `--scrim` 이 깔린다.

### Shadow Vocabulary
- **카드 숨결** (`--shadow`: `0 1px 2px rgba(20,26,43,.06), 0 4px 14px rgba(20,26,43,.05)`): 카드, 목록 표 상자, 홈 흐름 띠, 구성안 막대.
- **떠 있는 창** (`--shadow-pop`: `0 6px 24px rgba(20,26,43,.16)`): "메뉴" 펼침, 검색 추천 상자, 단축키 창, 폼 아래에 붙는 저장 막대, 띄운 후속 조치 알림. "AI 진행" 쟁반의 목록은 비슷한 자체 그림자(`0 8px 24px rgba(15,23,42,.12)`)다.
- **올라온 칸** (`0 0 0 1px line, 0 1px 2px rgba(20,26,43,.08)`): 구분 탭의 고른 칸.

### Named Rules
**The 장식 없는 깊이 Rule.** 그림자·그라데이션·애니메이션을 장식으로 쓰지 않는다. (예외: 사이드 메뉴가 넘칠 때 위아래에 생기는 스크롤 그림자 힌트, 옆으로 미는 줄 끝의 흐림, 정리 중 뼈대의 반짝임.)

## Shapes

부드럽지만 둥글지 않은 모서리다. 버튼·입력칸·알림·메뉴 항목·되묻기 상자는 8px, 카드·표 상자·단계 막대·"+ 파일 올리기"는 10px, 구분 탭 안 칸은 6px, 대화 말풍선은 12px(말한 쪽 아래 모서리만 4px), 배지·칩·"챙길 것" 칩은 알약 모양이다. 테두리는 1px 실선이고, 비었거나 멈춘 것(빈 화면 `.empty`, 빈 요약 줄, AI 꺼짐 한 줄, 진행 중 말풍선)만 점선이다. 원은 사용자 동그라미(30px), 상태 점(8px), 후속 조치 완료 체크(20px), 번호 원, 휴대폰 탭의 ＋(44px)뿐이다. 표지는 30px 남색 정사각형(모서리 8px) 안의 흰 선 그림(열린 상자 위로 솔루션 하나가 올라온 모양, `base.html` 인라인 SVG)이고 파비콘도 같은 그림이다.

## Components

### Buttons
차분하고 분명하다. 하나만 크게 말하고 나머지는 물러선다.
- **Shape:** 모서리 8px, 높이 36px, 안쪽 6px 14px, 글 500.
- **Primary:** 남색 바탕 흰 글 600. 화면에 하나. 올리면 깊은 남색.
- **보조(기본):** 흰 바탕, `line-2` 테두리, 먹색 글. 올리면 움푹한 면.
- **Danger:** 빨간 글. 상세 제목 줄의 삭제는 테두리 없는 ghost 모양(`ghost danger`)이고 올리면 옅은 빨강 바탕. 주 버튼에서 떨어진 자리(넓은 화면은 삭제 → 수정 → 다음 동작 순서의 맨 앞, 600px 이하는 수정 옆 끝)에 둔다. 꽉 찬 빨강(`danger-fill`, 되묻기 안의 [삭제])은 확정하는 순간에만 쓴다.
- **Ghost:** 테두리·바탕 없음, `ink-2` 글. 기능 설정 입구(`setting-link`)도 이 모양이다.
- **Small:** 높이 28px, 13px 글. 목록 제목 줄·카드 머리·줄 동작에.
- **Link-like:** 버튼이지만 남색 밑줄 글(`linklike`, 알림 안 "되돌리기").
- **Hover / Focus:** 바탕·테두리 색만 0.12초에 바뀐다. 초점은 2px 남색 테두리(2px 띄움). 비활성은 반투명 0.5. AI 가 꺼진 날 AI 버튼은 누를 수 없고(`ai_attrs`) 이유는 title·연결된 안내 줄에 있다.

### Chips
- **Style:** 움푹한 면 바탕, `line` 테두리, 알약 모양, 13px. 태그·분야·출처에 쓰고, 링크면 눌러서 거른다(올리면 남색 테두리).
- **출처 칩** (`source_chip`, 대화 답은 `markdown_lite`): 앞에 흐린 종류 이름(`.chip-kind`, 세로 선으로 나눔) + 기록 이름, 누르면 그 기록으로 간다. 열 수 없는 다른 팀 기록은 링크 없는 고정폭 칩 "B팀 활동 기록 · 볼 수 없음"(`.chip.raw`, 제목은 보이지 않는다).
- **State:** 걸러 보기 중인 조건은 옅은 남색 칩 + 둥근 "×" 닫기(`.chip-x`). 새로 생긴 것은 주의 색 칩(`.chip.new`). 메모 화면의 최근 고객 칩은 36px 흰 알약이고 고르면 옅은 남색.
- **"그 밖에 챙길 것" 칩** (`.work-chip`, 홈의 이어서 하기 밑): 36px 흰 알약 + 이름 + 굵은 건수. 0 이 아닌 것만 그리고, 뜻이 있으면 `tone-bad`(기한 지남)·`tone-warn`(방향과 안 맞음)·`tone-brand`(AI 제안·나를 부른 글·새 입찰 공고·관심 발주계획) 한 쌍을 입는다.
- **성과 한 줄** (`.results-band`, 홈): 요약 띠와 같은 흰 상자 안 네 칸. 칸 전체가 링크이고 이름(12px 흐림) → 숫자(굵게) → 견줄 말(12px) → 얇은 막대(`.progress`) 순서. 목표를 다시 정하는 중이면 막대와 % 없이 "목표 재설정 중".
- **할 일 줄** (`.todo`, 홈의 오늘 할 일·이어서 하기): 왼쪽 알약 날짜 글(`.todo-due`, 지난 것은 위험 색, 오늘은 주의 색) → 할 일 링크와 흐린 한 줄(종류 · 이름) → 오른쪽 작은 버튼 하나. 버튼은 32px, 휴대폰 36px에 누르는 자리 44px.
- **다음 할 일 칸** (`.next-link`·`.next-sub`, 제안·영업기회 목록과 보드): 할 수 있는 일은 남색 링크, 기다리는 상태는 흐린 글, 날짜가 지났으면 위험 색. 사람이 적은 일이 있으면 그것이 먼저이고 규칙의 다음 단계는 밑의 작은 글이다.

### Badges
- **Style:** 알약 모양, 12px 500, 안쪽 1px 8px, `tone-*` 한 쌍(글자색 + 옅은 바탕). 단계·상태 전용이며 색은 `ontology.CODE_TONES` 에서만 온다(`pill` 매크로, 뜻은 title).
- **출처·확인 표시:** "출처 없음"(`tone-bad`: 근거 출처가 없는 방향 근거·기대 효과·구성안 장, 링크 없는 리서치 항목), "출처 확인 불가"(`tone-bad`: AI 답이 적은 지식 경로가 실제로 없을 때 그 글 뒤), "본문 미확인"(`tone-warn`: 출처는 있지만 본문을 열어 보지 못함), 확인 항목 배지(근거 문제 `tone-bad` · 확인할 점 `tone-warn`, `check_badge`).
- **AI 표시:** "AI 생성"(`tone-violet`, `ai_badge`: 올리기·리서치에서 AI 가 만든 기록), 업무 보고 "AI 문구 · 확인해 주세요"(`tone-violet`, AI 가 쓴 구역; 사람이 그 구역을 저장하면 사라지고 보고서 파일에는 넣지 않는다), "숫자 확인"(`tone-warn`, 집계에 없는 숫자를 단 문장 옆, title 에 그 숫자).
- **메뉴 건수 배지** (`.nav-badge`): 메뉴 이름 오른쪽 끝의 꽉 찬 남색 18px 알약(11px 600). 올린 파일 확인 대기 수, 새 입찰 공고 수.

### Cards / Containers
- **Corner Style:** 10px.
- **Background:** 흰 면 위 `line` 1px 테두리.
- **Shadow Strategy:** 카드 숨결 하나(Elevation 참고).
- **Internal Padding:** 20px(1099px 이하 16px). 카드 안의 표는 카드 가장자리까지 넓힌다.
- **카드 머리** (`.card-head`): 15px 제목 + 오른쪽 13px 링크(누름 높이 28px). "+ 자료 추가" 같은 머리 펼침(`card-add`)은 글 링크 모양이다.
- **확인 항목 상자** (`.checks`): 흰 바탕 + 왼쪽 4px 띠(근거 문제 빨강·확인할 점 호박·해결 회색).
- **진행 상자** (`.job-box`): 움푹한 면 + 왼쪽 4px 남색 띠 + 깜빡이는 남색 점. 제안 방향·구성안을 만드는 동안.
- **업무 보고 숫자 칸** (`.kpi`): 움푹한 면의 작은 칸 8개(760px 밑 두 칸), 24px 숫자, 차이는 오름 초록·내림 빨강. AI 초안 띠(`.draft-band`)는 남색 테두리 + 옅은 남색 바탕, 옮기지 않은 초안 표시(`.draft-pending`)는 주의 색 알약.

### Inputs / Fields
- **Style:** 흰 바탕, `line-2` 1px 테두리, 모서리 8px, 높이 36px(버튼과 같은 높이), 14px 글. 올리면 테두리가 `ink-3`. 이름표는 칸 위 13px 600 `ink-2`, 도움말은 12px `ink-3`, 필수 표시는 빨강.
- **Focus:** 2px 남색 테두리(띄우지 않음) + 테두리 색 남색. 검색칸은 초점이면 흰 바탕 + 남색 테두리 + 옅은 남색 고리.
- **Error / Disabled:** 오류는 위쪽 오류 알림과 해당 칸 옆(13px 600 빨강, 칸 테두리 빨강)에 함께, 첫 `aria-invalid` 칸으로 초점. 비활성은 움푹한 면 바탕 + 흐린 글. 체크·라디오는 16px, 남색 강조색. 파일 고르기는 `filepick` 매크로(브라우저 기본 버튼 글씨를 쓰지 않음). 글 칸은 쓰는 만큼 늘어나고(최대 60vh·520px) 그 뒤로는 칸 안에서 밀린다.
- **저장 막대:** 폼 맨 밑에 붙어 따라오는 흰 상자(10px, 떠 있는 창 그림자)이고 휴대폰에서는 아래 탭 위로 올라선다.

### Navigation
- **사이드 메뉴:** 흰 면, 묶음 이름은 12px 600 흐린 글. 항목은 16px 선 아이콘(`ontology.NAV_ICONS`) + 글(500, `ink-2`), 한 줄 28px(위아래 4px), 올리면 움푹한 면, 현재 위치는 옅은 남색 바탕 + 깊은 남색 600 글 + 남색 아이콘(`aria-current`). 접히는 묶음(사업기획·재료 모으기·관리)은 묶음 이름 줄 끝의 작은 꺾쇠(6px)로 접힘을 알린다. 메뉴만 세로로 밀리고 위아래 스크롤 그림자가 힌트가 된다. AI 가 꺼진 날 "AI 대화" 옆에 흐린 "(꺼짐)".
- **"+ 파일 올리기"** (`.cta`, 태블릿 위쪽 줄은 `.top-up`): 흰 바탕 + 옅은 남색 테두리 + 남색 600 글, 높이 36px·모서리 10px. 올리면 옅은 남색 바탕(보조 동작이라 꽉 채우지 않는다).
- **"메뉴" 펼침** (`details.m-menu`, 1099px 이하): 38px 버튼(세 줄 아이콘 + "메뉴"), 열면 옅은 남색. 안은 "+ 파일 올리기" → 두 칸 메뉴(펼친 묶음 먼저) → 내 정보·도움말·로그아웃, 항목은 40px.
- **탭 세 모양:** 범위(메뉴 안 두 화면, `scope_tabs`)는 밑줄 탭(고른 것은 먹색 600 + 2px 남색 밑줄), 보기(표·보드·분석, `.viewtog`)는 고른 것만 옅은 남색 바탕 + 깊은 남색 글, 구분(`seg`·`seg-radio`)은 움푹한 길 위의 한 줄 탭(13px, 30px)에서 고른 칸만 흰 면으로 올라온다(1px 선 + 아주 옅은 그림자, 먹색 600 글). 건수는 탭 안 흐린 숫자, 0건 탭은 흐리게. 꽉 찬 색 칸은 주 버튼 하나만이라 탭은 칠하지 않는다.
- **펼침 표시:** 모든 `<details>` 는 같은 꺾쇠 하나(7px, 2px 선, `ink-3`)다. 닫히면 오른쪽(줄 끝에 두는 펼침은 아래), 열리면 아래(위)로 돈다. ▸·▾ 글자나 브라우저 기본 삼각형을 쓰지 않는다.
- **경로:** 메뉴 묶음 › 메뉴 이름 › … 12px 흐린 글, 마디마다 한 줄 말줄임("오늘" 묶음 화면은 묶음 이름 없이, 이름 있는 마디가 둘 이상일 때만).
- **위쪽 줄 도구:** 알약 모양 검색칸(최대 460px, 움푹한 면, 입력하면 미리보기 상자), "AI 진행" 쟁반(32px 흰 알약, 진행 중 수는 남색 점, 열면 "진행 중"·"최근 끝난 작업" 두 묶음의 작업과 상태 배지 목록), AI 상태 점(도는 작업이 모두 내 것이면 글 없이 점만).
- **휴대폰 아래 탭** (`.tabbar`): 흰 면 + 위 선, 다섯 칸(20px 아이콘 + 12px 글), 현재는 깊은 남색 600, 가운데 ＋는 44px 남색 원.

### Stage Bar (signature)
일의 흐름을 보여 주는 솔박스의 대표 구성 요소. 준비 단계·영업기회 단계는 누르는 단계 막대(`stage_stepper`, `.stagebar`)이고, 제안 진행 단계는 같은 모양의 구역 앵커 막대(`_stepbar.html`, `.stepbar`)다.
- 10px 모서리 상자 안에 칸이 나란하고 1px 선으로 나뉜다(칸 높이 44px).
- **앞으로 단계:** 흰 바탕 흐린 글. **지난 단계:** 움푹한 면 + 첫 글자 완료 초록. **건너뛴 단계:** 움푹한 면 + 점선 밑줄.
- **지금 단계:** 칠하지 않고 흰 바탕 + 깊은 남색 600 글 + 아래 2px 남색 선.
- **되묻기:** 바로 옆이 아닌 단계·보류·실패는 첫 누름에 칸이 주의 색으로 바뀌며 "한 번 더 누르면 ‘…’(으)로 옮겨요"(4초 뒤 되돌아감, 스크립트가 없으면 바로 옮긴다). 옮긴 뒤 알림이 보이는 동안 막대 밑에 "되돌리기".
- **보류·실패:** 흐름 밖이라 따로 떨어진 버튼 모양(36px, 8px). 지금이 보류면 중립 옅은 바탕 + 중립 테두리, 실패면 위험 옅은 바탕.
- **제안 단계 막대:** 화면 위에 붙어 따라오고, 칸마다 22px 번호 원(지난 단계 옅은 초록, 지금 단계 꽉 찬 남색, 잠긴 단계는 움푹한 면).
- "단계 설명"은 막대 바로 밑(8px)에 접힌 흐린 글로. 좁은 화면에서는 옆으로 밀리고 더 밀 쪽 가장자리가 흐려진다.

### Alerts
- **결과 알림(`flash`):** 저장·삭제·단계 변경 뒤 다음 화면 맨 위에 한 번. 완료 초록 한 쌍(`ok-line` 테두리), 600 글, 8px. 주의(`warn`)·오류(`error`) 모양도 같다. 성공 알림만 6초 뒤 접히며 사라지고(스크립트 있을 때, 되돌리기가 든 알림은 남는다), 닫기는 스크립트 없이도 된다. 안의 "되돌리기"는 줄바꿈하지 않는다.
- **안내(`notice`):** 주의 호박 한 쌍. **오류(`.error`):** 위험 색 한 쌍. **고쳐 쓰기 충돌(`conflict`):** 위험 옅은 상자. 다른 곳에서 먼저 고친 경우 저장하지 않고 차이와 "그래도 내 내용으로 저장"을 보여 준다. **AI 작업 상태(`job-status`):** 움푹한 면 상자.
- **AI 꺼짐:** AI 가 핵심인 화면(제안 만들기·파일 올리기)만 맨 위 안내(`ai_note`), 나머지는 본문 맨 아래 흐린 점선 한 줄(`ai_off_line`, 회색 점 + "<기능> · <이유>. 나머지는 그대로 쓸 수 있어요."). 일부러 끈 날의 맨 위 안내도 노란 상자가 아니라 흐린 점선이고, 사용 불가는 주의 색이다. 관리자에게는 문장 끝 "켜는 법" 링크.
- **운영·베타 구분:** `instance_label` 이 있으면 표지 옆 주의 색 작은 표지 + 화면 맨 위 3px 주의 색 띠. 운영에는 없다.

### Inline Confirm (되묻기)
- 되돌릴 수 없는 동작(삭제·묶음 버리기 …)은 `confirm_link`(링크, 주소는 삭제 POST 와 같다). 누르면 그 자리에서 위험 옅은 상자(`.confirm-inline`, `bad-line` 테두리, 8px)로 바뀐다: 13px 600 빨간 질문 + 꽉 찬 빨강 작은 [삭제] + 작은 [취소]. 처음 초점은 [취소], Esc 로 닫는다. 상세 제목 줄의 삭제는 제목을 좁히지 않게 제목 줄 밑 따로 선 줄에 놓는다. 지우면 어떻게 되는지(`delete_impact`)가 질문 앞에 붙는다.
- 스크립트가 없으면 서버가 그린 확인 화면(`confirm.html`, 640px 카드 + 지우면 일어나는 일 목록)에서 POST 한다.
- 폼도 `data-confirm="질문"`(+ `data-ok`)이면 보내기 버튼 자리에서 같은 모양으로 되묻는다(예: 시스템 업데이트 적용). 서버가 "확인했다"를 알아야 하는 폼은 `data-confirm-field="칸 이름"` 을 달아, 확인하면 스크립트가 그 숨은 칸(값 1)을 붙여 보내고 스크립트가 없으면 칸이 없어 서버가 되묻는 줄을 그린다(업무 보고 요약 다시 쓰기의 `overwrite`).
- `window.confirm` 같은 브라우저 기본 창은 쓰지 않는다.

### Summary Confirm (요약 확인, 2026-12-21)
- 여러 건을 한 번에 저장하는 폼(받은 메모 "n건 기록", AI 제안함 "고른 제안 반영", 업무 보고 "한눈에" 확정, 수주 + 프로젝트)은 폼 안에 `summary_box` 상자("이렇게 저장할까요?" + 무엇이 몇 건 생기고·바뀌고·옮겨지는지)를 두고 `data-summary` 를 단다. 상자는 `brand-wash` 바탕, `brand-line` 1px + 왼쪽 4px 띠, 8px.
- 스크립트가 있으면 보낼 때 같은 내용을 창(`dialog.summary-dialog`, 420px, `shadow-pop`)으로 한 번 묻는다: 주 버튼 [저장(누른 버튼 글자)] + [돌아가서 고치기], Esc 는 고치기. 숫자는 체크·입력에 따라 바뀐다. 스크립트가 없으면 화면의 상자가 요약이고 바로 보낸다.
- 체크 줄을 모은 고르기 막대(`.inbox-bulk-bar`)는 목록 밑에 붙어 따라오는 흰 상자(`shadow-pop`)다.

### AI Status & AI Areas
- **AI 상태 점** (`.aistat`): 위쪽 줄 오른쪽의 8px 점 + 13px 글. 사용 가능 초록, 작업 중 호박(1.4초 깜빡임), 실패 호박, 사용 불가 빨강, 꺼짐 회색. 1100~1319px 은 점만(정상이 아니면 점 + 짧은 글), 600px 이하는 점(12px) + 짧은 글("AI 꺼짐"·"AI 불가"·"AI 작업 중"·"AI 실패")을 주의·위험 옅은 알약에 담는다. 관리자에게는 AI 작업 목록 링크다.
- **AI 칸** (`.ai-dock`, 상세 오른쪽 칸): 펼치면 판 없이 카드만 쌓이고 머리 줄은 "AI · 제안함 보기" 한 줄이다. AI 가 꺼진 날은 접혀 흰 바탕 흐린 한 줄 "AI (꺼짐)"이고 옆 칸 맨 아래로 간다.
- **AI 대화** (`/ai/threads`, 상세 옆 칸의 "AI 대화" 입구 카드): 말풍선(12px), 내 말은 오른쪽 남색 바탕 흰 글, AI 답은 왼쪽 움푹한 면, 웹 조사 메모는 `brand-wash`, 진행 중·부분 답은 점선, 실패는 위험 옅은 바탕. 입력줄은 대화 카드 맨 밑(46px)이고 기다리는 동안 잠긴다. AI 답은 작은 마크다운(`.md`)이고 그 안의 출처 경로는 출처 칩·"출처 확인 불가"로 바뀐다.
- **진행 표시:** 점 세 개(`.typing`)와 뼈대(`.skeleton`, 반짝임). 움직임 줄이기 설정이면 모두 멈춘다.

### Lists & Empty States
- **목록 표:** 머리는 12px 600 흐린 글 + 움푹한 면 바탕(정렬된 열은 먹색), 줄은 1px 선, 제목 칸은 먹색 600 링크(올리면 남색) + 흐린 보조 줄·태그. 빈 칸은 흐린 "–"(`none_dash`, 화면 읽기 "없음"). j·k 로 고른 줄은 옅은 남색 바탕 + 왼쪽 3px 남색 띠, 줄 전체 누르기는 스크립트 보강. 검색어는 옅은 호박 `mark`.
- **입찰 공고 목록** (`/bids`, `.bid-table`): 같은 목록 표에 줄 앞 별표 단추(☆/★, 테두리 없음, 누르는 높이 44px, 켜면 주의 색). 표 위에 받기 상태 한 줄("마지막 확인 …", 실패는 빨간 굵은 글). 발주계획 상세 옆 칸의 파트너 후보는 접힌 두 줄(이름·낙찰 수 / 지역·최근 낙찰) + 작은 "등록"이고 펼치면 회사 정보·최근 낙찰.
- **빈 화면(`empty`):** 점선 테두리 상자 안에 문장 하나 + 주 동작. 걸러서 비었으면 "조건 지우기". 빈 연결은 한 카드에 줄마다 이름·0건·"+ …".
- **쪽 넘기기(`pager`):** 가운데 정렬, 흰 테두리 버튼 + 고정폭 숫자 범위.

## Do's and Don'ts

### Do:
- **Do** 색은 `:root` 토큰과 `tone-*` 클래스로만 쓴다. 새 색이 필요하면 토큰부터 더한다.
- **Do** 화면마다 꽉 찬 남색 주 버튼을 하나만 둔다. 상세 제목 줄 순서는 삭제 → 수정 → 다음 동작이다.
- **Do** 의미 색은 글자색 + 옅은 바탕(+ 테두리) 한 쌍으로 쓴다.
- **Do** 흐름이 있는 대상에는 단계 막대를 쓰고, 지금 단계는 칠하지 않고 2px 남색 밑줄로 표시한다.
- **Do** 출처를 보일 때는 `source_chip`(또는 출처 조회를 넘긴 `md`)을 쓰고, 근거가 없거나 확인할 수 없으면 "출처 없음"·"출처 확인 불가"·"본문 미확인" 배지를 그 자리에 남긴다.
- **Do** AI 가 만든 기록·글에는 "AI 생성"(`ai_badge`)이나 "AI 문구 · 확인해 주세요" 표시를 단다.
- **Do** 새 화면은 목록·상세·폼 틀과 `_macros.html` 매크로(`page_header`, `list_head`, `detail_head`, `list_tools`, `title_cell`, `stage_stepper`, `text_field`, `select_field`, `save_bar`, `confirm_link`, `empty_list`, `pill`, `ai_note`, `ai_off_line`, `filepick`)로 만든다.
- **Do** 되돌릴 수 없는 동작은 `confirm_link`(폼이면 `data-confirm`)로 그 자리에서 되묻는다.
- **Do** 흐린 글도 흰 바탕에서 4.5:1 이상, 글자는 12px 이상, 누르는 곳은 24px 이상, 초점 테두리는 늘 보이게 한다.
- **Do** 스크립트 없이도 동작하게 만들고, 스크립트는 편의(끌어다 놓기, 되묻기, 알림 치우기, 자동 높이, 줄 누르기)만 더한다.
- **Do** 화면 문구는 한국어 "-어요/-해요" 말투로 쓴다.

### Don't:
- **Don't** 외부 CDN 글꼴·아이콘·스크립트를 쓰지 않는다. 아이콘은 인라인 SVG 선 그림이다.
- **Don't** 색 값을 템플릿이나 화면별 CSS 에 바로 쓰지 않는다.
- **Don't** 그림자·그라데이션·애니메이션을 장식으로 쓰지 않는다. 표지에도 광택·반짝이를 넣지 않는다.
- **Don't** 굵기 600을 넘기거나, 제목에 다른 글꼴을 들이거나, 한글 라벨 자간을 벌리지 않는다.
- **Don't** 지금 단계·"+ 파일 올리기"·현재 메뉴·구분 탭을 꽉 찬 남색으로 칠하지 않는다(꽉 찬 남색 버튼은 주 버튼 하나).
- **Don't** 출처를 알 수 없는 정보나 AI 가 쓴 글을 표시 없이 사람이 확인한 사실처럼 보이게 하지 않는다.
- **Don't** `window.confirm` 같은 브라우저 기본 창을 쓰지 않는다.
- **Don't** 화면 문구를 영어로 두지 않는다.
- **Don't** 고객용 제안서 PPT 의 색(짙은 남색 표지 + 미스트 슬레이트, 정본 `app/deck.py`)을 앱 화면에 섞지 않는다. 둘은 별개의 체계다.
