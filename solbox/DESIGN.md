---
name: 솔박스
description: 매일 여는 사내 업무 도구. 조용한 바탕, 의미에만 쓰는 색, 화면마다 주 행동 하나, 눈에 보이는 흐름.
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
    padding: "1px 9px"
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
  nav-item:
    textColor: "{colors.ink-2}"
    rounded: "{rounded.sm}"
    padding: "5px 10px"
  nav-item-current:
    backgroundColor: "{colors.brand-soft}"
    textColor: "{colors.brand-deep}"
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
  flash:
    backgroundColor: "{colors.ok-soft}"
    textColor: "{colors.ok}"
    rounded: "{rounded.sm}"
    padding: "10px 14px"
  notice:
    backgroundColor: "{colors.warn-soft}"
    textColor: "{colors.warn}"
    rounded: "{rounded.sm}"
    padding: "10px 14px"
---

# Design System: 솔박스

<!-- 정본은 코드다: 토큰은 app/static/app.css 의 :root, 구성 요소는 app/templates/_macros.html, 단계·상태 색은 app/ontology.py 의 CODE_TONES. 값을 바꾸면 이 파일과 docs/디자인컨셉.md 를 함께 고친다. -->

## Overview

**Creative North Star: "차분한 작업대"**

솔박스는 사업개발 TF 가 매일 여는 업무 도구다. 화려할 필요는 없다. 열면 오늘 할 일과 지금 단계가 바로 보이고, 실수로 지울 일이 없어야 한다. 그래서 바탕은 조용한 차가운 회색이고, 글은 짙은 남먹색이고, 색은 뜻이 있을 때만 나온다. 브랜드 남색은 주 버튼, 링크, 현재 위치, 초점에만 쓴다. 의미 색(완료·주의·위험·보라·중립)은 단계와 상태에만 쓴다.

밀도는 "업무 도구다운 촘촘함"이다. 본문 14px, 카드 안쪽 20px, 목록 표 줄 사이 9~10px 이다. 넓은 회사 모니터에서는 한 화면에 많이 보이고, 휴대폰에서는 기록 한 가지에 집중한다. 제목은 다른 글꼴 없이 Pretendard 의 굵기(600)와 크기로 구분한다. 장식용 그림자, 그라데이션, 애니메이션은 쓰지 않는다. 움직임은 진행 표시와 성공 알림이 사라질 때뿐이다.

일의 흐름이 화면의 뼈대다. 발굴 단계, 영업기회 단계, 제안 진행 단계는 모두 같은 단계 막대로 보이고, 목록·상세·폼의 세 가지 틀이 모든 화면에 되풀이된다. 사용자는 새 화면에서도 어디에 무엇이 있는지 이미 안다.

**Key Characteristics:**
- 무채색 바탕 위에 브랜드 남색 하나, 의미 색은 "글자색 + 옅은 바탕(+ 테두리)" 한 쌍으로만 쓴다
- 화면마다 꽉 찬 남색 버튼(주 행동)은 하나다
- 목록·상세·폼의 세 가지 틀과 같은 제목 줄(`page_header`)
- 흐름은 단계 막대로, 상태는 배지로 보인다
- AI 상태는 위쪽 줄의 점으로 늘 보이고, AI 결과는 초안으로 다룬다
- 스크립트 없이도 동작하고 외부 글꼴·아이콘·CDN 을 부르지 않는다

## Colors

차가운 회색 바탕 위에 깊은 울트라마린 남색 하나를 쓰는, 의미 중심의 절제된 팔레트다.

### Primary
- **작업대 남색 (Workbench Ultramarine)** (`brand`): 주 버튼, 글 속 링크, 사이드 메뉴의 현재 위치 아이콘, 단계 막대의 현재 단계 밑줄(2px), 키보드 초점 테두리, 메뉴 옆 건수 배지. 꽉 찬 면으로는 화면마다 주 버튼 하나에만 쓴다.
- **깊은 남색 (Deep Ink Blue)** (`brand-deep`): 주 버튼에 마우스를 올렸을 때, 현재 메뉴·현재 단계의 글자, 브랜드 배지의 글자, 검색 결과 제목.
- **옅은 남색 (Ultramarine Mist)** (`brand-soft`, `brand-line`, `brand-wash`, `brand-wash-line`): 현재 메뉴 바탕, 선택 바탕, "+ 올리기" 테두리와 올렸을 때 바탕, 걸러 보기 칩.

### Secondary
의미 색은 장식이 아니라 상태의 이름이다. 늘 글자색 + 옅은 바탕(+ 테두리) 한 쌍으로 쓴다.
- **완료 초록** (`ok`, `ok-soft`, `ok-line`): 박스 등록, 수주, 제안서 완료, 저장 성공 알림, AI 사용 가능 점.
- **주의 호박** (`warn`, `warn-soft`, `warn-line`): 사전 태핑, 제안 중, 구성안, 확인 필요, 진행 중, 안내 상자, AI 작업 중 점, 새로 생긴 칩.
- **위험 빨강** (`bad`, `bad-soft`, `bad-line`, `bad-deep`): 오류, 삭제 버튼 글자, 기한 지남, 실패 단계, AI 사용 불가 점.
- **접수 보라** (`violet`, `violet-soft`): 아이템 접수, 협상, 구체화, 정리안, 사용자 동그라미(아바타).
- **중립 슬레이트** (`slate`, `slate-soft`): 보류, 대상 지정, 기본 배지.

### Neutral
- **차가운 종이** (`bg`): 앱 전체 바탕.
- **흰 면** (`surface`): 카드, 표, 사이드 메뉴, 위쪽 줄, 입력칸, 보조 버튼.
- **움푹한 면** (`sunken`): 표 머리, 칩 바탕, 마우스를 올린 메뉴·버튼, 지난 단계, 비활성 입력칸.
- **선** (`line`, `line-2`): 카드·표 구분선은 `line`, 버튼·입력칸 테두리는 더 진한 `line-2`.
- **먹색 글** (`ink`, `ink-2`, `ink-3`): 본문·제목은 `ink`, 보조 글·메뉴는 `ink-2`, 설명·표 머리·자리표시 글은 `ink-3`(흰 바탕에서도 4.5:1 이상).
- **차트 회색** (`bar`): 홈 차트에서 강조하지 않는 막대.

### Named Rules
**The 주 행동 하나 Rule.** 꽉 찬 브랜드 남색은 화면마다 다음 동작 버튼 하나에만 쓴다. "+ 올리기", 현재 단계, 현재 메뉴처럼 어디서나 보이는 것은 옅은 바탕이나 밑줄로 표시한다.

**The 의미에만 색 Rule.** 색은 단계·상태·동작의 뜻이 있을 때만 쓴다. 코드 값(단계·상태·종류)의 색은 `ontology.CODE_TONES` 한 곳에서 정하고, 템플릿은 `tone-*` 클래스만 쓴다. 새 색은 `:root` 토큰을 먼저 더하고, 화면에 색 값을 바로 쓰지 않는다.

**The 한 막대만 강조 Rule.** 차트는 하나만 강조한다. 홈 영업기회 단계는 진행 중 단계 중 가장 긴 막대만 남색, 수주는 완료 색, 나머지는 `bar` 회색이다.

## Typography

**Display Font:** 없음 (제목도 본문 글꼴의 굵기로 구분)
**Body Font:** Pretendard Variable (with Pretendard, Malgun Gothic, Apple SD Gothic Neo, sans-serif)
**Label/Mono Font:** ui-monospace (with Cascadia Mono, Consolas, D2Coding) — 경로·원문 값에만

**Character:** 한 가족의 글꼴로 단정하게 쓴다. 차례는 크기와 색이 맡고, 굵기는 600에서 멈춘다. 앱에 담은 글꼴(`app/static/fonts/`, OFL)이라 사내망에서도 똑같이 보인다.

### Hierarchy
- **Headline** (600, 24px, 1.25, -0.02em): 화면 제목(`h1`), `page_header` 한 곳.
- **Title** (600, 16px, 1.4, -0.01em): 구역 제목(`h2`).
- **Card Title** (600, 15px): 카드 제목, 카드 머리 줄.
- **Body** (400, 14px, 1.6): 본문, 입력칸, 표. 목록 표 제목 칸의 보조 줄은 최대 62ch.
- **Note** (400~500, 13px): 칩, 구분 탭, 작은 버튼, AI 상태, 카드 머리의 링크.
- **Label** (600, 12px, 자간 0): 표 머리, 메뉴 묶음 이름, 배지(500). 12px 밑으로 내리지 않는다.

### Named Rules
**The 굵기 600 Rule.** 제목은 다른 글꼴 대신 600 굵기로 구분하고, 600을 넘기지 않는다.

**The 한글 자간 0 Rule.** 한글 라벨에 자간을 벌리지 않고 대문자 변환도 쓰지 않는다. 화면 제목(24px)만 살짝 좁히고(-0.02em) 구역·카드 제목은 0이다.

**The 숫자 줄맞춤 Rule.** 표 안 숫자는 고정폭 숫자(`tabular-nums`)이고 금액 칸은 오른쪽 정렬이다.

## Layout

- **셸:** 왼쪽 사이드 메뉴(232px, "+ 올리기" → 묶음 메뉴: 오늘·사업기획·소스·영업 → 접힌 관리 → 도움말 → 내 이름) + 위쪽 줄(60px, 검색칸과 AI 상태뿐, 위에 붙음) + 가운데 쪽(최대 1240px, 안쪽 22px 24px 48px). 화면을 옮기는 메뉴는 사이드 한 곳이다.
- **세 가지 틀:** 목록(제목 줄 → 도구 줄: 구분 탭·검색·걸러 보기·정렬 → 목록 표 → 쪽 넘기기), 상세(제목 줄: 삭제 → 수정 → 다음 동작 하나 → 단계 막대 → 두 칸: 왼쪽 내용 카드, 오른쪽 "연결된 것"·기록 정보), 폼(가운데 한 칸 → 맨 밑 저장 막대). 상세의 두 칸은 쪽 본문이 960px 이상일 때만 나란하다(컨테이너 질의).
- **간격:** 4의 배수(4·8·12·16·24·32px). 카드 사이 16px, 카드 안쪽 20px(좁은 화면 16px). 카드 안 요소 사이는 카드 간격과 같다.
- **반응형:**
  - 1100px 이상: 사이드 메뉴. 1100~1319px 에서는 AI 상태를 점만 보인다(정상이 아니면 점 + 짧은 글, 긴 글은 title).
  - 760~1099px(태블릿): 사이드 메뉴를 숨기고 위에 붙는 한 줄(표지·검색·"+ 파일 올리기"·AI 상태·"메뉴" 펼침). 메뉴 전체는 "메뉴" 펼침 안에 있다.
  - 759px 밑(휴대폰): 머리 한 줄(표지·검색·AI 상태·"메뉴" 펼침, 올리기는 펼침 안), 아래 고정 탭(홈·활동·＋활동 기록 쓰기·영업기회·고객). 탭의 ＋가 주 행동이라 제목 줄의 "활동 기록 쓰기"는 보조 버튼 모양이 된다. 저장 막대는 탭 높이(`--tab-h`)만큼 올라선다. 목록 제목 줄에 버튼이 셋 이상이면 제목 밑으로 내려간다.
  - 600px 밑: 목록 표의 보조 칸을 숨기고 제목 밑 한 줄(`row-meta`)로 모은다. 상세 제목 줄의 주 버튼이 한 줄을 다 쓴다. 걸러 보기·정렬은 "걸러 보기·정렬" 펼침 안으로.

### Named Rules
**The 세 가지 틀 Rule.** 새 화면은 목록·상세·폼 중 하나의 틀로 만든다. 제목 줄은 언제나 `page_header`(또는 `list_head`·`detail_head`) 하나다.

**The 휴대폰은 기록 Rule.** 휴대폰에서는 메모 칸이 첫 화면에 보여야 하고, 검색칸 글자는 16px(눌러도 확대되지 않게)이다.

## Elevation & Depth

거의 평평하다. 깊이는 바탕 세 단(`bg` → `surface` → `sunken`)과 1px 선으로 나타내고, 그림자는 아주 옅은 하나만 카드·표 상자에 깐다. 떠 있는 것(펼침 메뉴, 검색 추천, 단축키 창, 아래에 붙는 저장 막대)에만 조금 더 짙은 그림자를 쓴다. 휴대폰 메뉴 뒤에는 반투명 먹색 막(`--scrim`)이 깔린다.

### Shadow Vocabulary
- **카드 숨결** (`box-shadow: 0 1px 2px rgba(20,26,43,.06), 0 4px 14px rgba(20,26,43,.05)`): 카드, 목록 표 상자.
- **떠 있는 창** (`box-shadow: 0 6px 24px rgba(20,26,43,.16)`): 휴대폰 메뉴 펼침, 검색 추천 상자, 단축키 창, 폼 아래에 붙는 저장 막대.

### Named Rules
**The 장식 없는 깊이 Rule.** 그림자·그라데이션·애니메이션을 장식으로 쓰지 않는다. (예외: 사이드 메뉴가 넘칠 때 위아래에 생기는 스크롤 그림자 힌트.)

## Shapes

부드럽지만 둥글지 않은 모서리다. 버튼·입력칸·알림·메뉴 항목은 8px, 카드·표 상자·단계 막대는 10px, 배지·칩은 알약 모양이다. 테두리는 1px 실선이고, 빈 화면만 점선(`.empty`)이다. 사용자 동그라미와 상태 점(8px)만 원이다. 표지는 30px 남색 정사각형(모서리 8px) 안의 흰 선 그림(열린 상자 위로 솔루션 하나가 올라온 모양)이고 파비콘도 같다.

## Components

### Buttons
차분하고 분명하다. 하나만 크게 말하고 나머지는 물러선다.
- **Shape:** 모서리 8px, 높이 36px, 안쪽 6px 14px, 글 500.
- **Primary:** 남색 바탕 흰 글 600. 화면에 하나. 올리면 깊은 남색.
- **보조(기본):** 흰 바탕, `line-2` 테두리, 먹색 글. 올리면 움푹한 면.
- **Danger:** 빨간 글. 상세 제목 줄의 삭제는 테두리 없는 ghost 모양(`ghost danger`)이고 올리면 옅은 빨강 바탕. 주 버튼에서 떨어진 자리(넓은 화면은 삭제 → 수정 → 다음 동작 순서의 맨 앞, 좁은 화면은 수정 옆 끝)에 두고, 누르면 그 자리에서 "정말 삭제할까요? [삭제] [취소]" 로 되묻는다(`window.confirm` 안 씀, 스크립트가 없으면 서버 확인 화면).
- **Ghost:** 테두리·바탕 없음, `ink-2` 글.
- **Small:** 높이 28px, 13px 글. 목록 제목 줄·카드 머리에.
- **Hover / Focus:** 바탕·테두리 색만 0.12초에 바뀐다. 초점은 2px 남색 테두리(2px 띄움). 비활성은 반투명 0.5.

### Chips
- **Style:** 움푹한 면 바탕, `line` 테두리, 알약 모양, 13px. 태그·출처·분야에 쓰고, 링크면 눌러서 거른다.
- **State:** 걸러 보기 중인 조건은 옅은 남색 칩 + 둥근 "×" 닫기. 새로 생긴 것은 주의 색 칩.

### Badges
- **Style:** 알약 모양, 12px 500, `tone-*` 한 쌍(글자색 + 옅은 바탕). 단계·상태 전용이며 색은 `ontology.CODE_TONES` 에서만 온다(`pill` 매크로).

### Cards / Containers
- **Corner Style:** 10px.
- **Background:** 흰 면 위 `line` 1px 테두리.
- **Shadow Strategy:** 카드 숨결 하나(Elevation 참고).
- **Internal Padding:** 20px(좁은 화면 16px). 카드 안의 표는 카드 가장자리까지 넓힌다.

### Inputs / Fields
- **Style:** 흰 바탕, `line-2` 1px 테두리, 모서리 8px, 높이 36px(버튼과 같은 높이), 14px 글. 올리면 테두리가 `ink-3`.
- **Focus:** 2px 남색 테두리(띄우지 않음) + 테두리 색 남색.
- **Error / Disabled:** 오류는 위쪽 오류 알림과 해당 칸 옆에 함께, 첫 `aria-invalid` 칸으로 초점. 비활성은 움푹한 면 바탕 + 흐린 글. 체크·라디오는 16px, 남색 강조색. 파일 고르기는 `filepick` 매크로(브라우저 기본 버튼 글씨를 쓰지 않음).
- **저장 막대:** 폼 맨 밑에 붙어 따라오는 흰 상자(10px, 떠 있는 창 그림자)이고 휴대폰에서는 아래 탭 위로 올라선다.

### Navigation
- **사이드 메뉴:** 흰 면, 묶음 이름은 12px 600 흐린 글. 항목은 16px 선 아이콘 + 글(500, `ink-2`), 올리면 움푹한 면, 현재 위치는 옅은 남색 바탕 + 깊은 남색 600 글 + 남색 아이콘(`aria-current`). 사업기획·소스·관리는 접히고 펼친 상태를 브라우저가 기억한다. 메뉴만 세로로 밀리고 위아래 스크롤 그림자가 힌트가 된다.
- **"+ 올리기":** 흰 바탕 + 옅은 남색 테두리 + 남색 글(보조 동작이라 꽉 채우지 않는다).
- **구분 탭(`seg`):** 움푹한 면(`sunken`) 길 위의 한 줄 탭, 13px. 현재 탭은 흰 면으로 올라온 칸(1px 선 + 아주 옅은 그림자) + 먹색 글. 건수는 탭 안 흐린 숫자, 0건 탭은 흐리게. 꽉 찬 색 칸은 화면의 주 버튼 하나만이라 구분 탭은 칠하지 않는다.
- **펼침 표시:** 모든 `<details>` 는 같은 꺾쇠 하나(7px, 2px 선, `ink-3`)다. 닫히면 오른쪽(줄 끝에 두는 펼침은 아래), 열리면 아래(위)로 돈다. ▸·▾ 글자나 브라우저 기본 삼각형을 쓰지 않는다.
- **경로:** 메뉴 묶음 › 메뉴 이름 › … ("오늘" 묶음 화면은 묶음 이름 없이).
- **휴대폰:** 머리 한 줄 + "메뉴" 펼침(두 칸 메뉴) + 아래 고정 탭 다섯 개.

### Stage Bar (signature)
일의 흐름을 보여 주는 솔박스의 대표 구성 요소. 발굴 단계·영업기회 단계·제안 진행 단계에 같은 모양을 쓴다.
- 10px 모서리 상자 안에 칸이 나란하고 1px 선으로 나뉜다(칸 높이 44px).
- **앞으로 단계:** 흰 바탕 흐린 글. **지난 단계:** 움푹한 면 + 첫 글자 완료 초록. **건너뛴 단계:** 점선 밑줄.
- **지금 단계:** 칠하지 않고 흰 바탕 + 깊은 남색 600 글 + 아래 2px 남색 선.
- **보류·실패:** 흐름 밖이라 따로 떨어진 버튼 모양. 보류는 중립 옅은 바탕, 실패는 위험 옅은 바탕.
- "단계 설명"은 막대 바로 밑에 흐린 글로. 좁은 화면에서는 옆으로 밀리고 더 밀 쪽 가장자리가 흐려진다.

### Alerts
- **결과 알림(`flash`):** 저장·삭제·단계 변경 뒤 다음 화면 맨 위에 한 번. 완료 초록 한 쌍, 600 글, 8px. 성공 알림만 서서히 접히며 사라진다(스크립트 있을 때). 닫기는 스크립트 없이도 된다.
- **안내(`notice`):** 주의 호박 한 쌍. **오류(`error`):** 위험 색. **고쳐 쓰기 충돌(`conflict`):** 다른 곳에서 먼저 고친 경우, 저장하지 않고 차이를 보여 준다.

### AI Status Dot
위쪽 줄 오른쪽의 8px 점 + 13px 글. 사용 가능 초록, 작업 중 호박(천천히 깜빡임), 실패 호박, 사용 불가 빨강, 꺼짐 회색. 좁은 화면에서는 점과 테두리 색만 남는다. AI 작업 진행은 점 세 개와 뼈대(shimmer)로 보이며, 움직임 줄이기 설정이면 모두 멈춘다.

### Lists & Empty States
- **목록 표:** 머리는 12px 600 흐린 글 + 움푹한 면 바탕, 줄은 1px 선, 제목 칸은 먹색 600 링크(올리면 남색). 빈 칸은 흐린 "–"(화면 읽기 "없음").
- **빈 화면(`empty`):** 점선 테두리 상자 안에 문장 하나 + 주 동작. 걸러서 비었으면 "조건 지우기".

## Do's and Don'ts

### Do:
- **Do** 색은 `:root` 토큰과 `tone-*` 클래스로만 쓴다. 새 색이 필요하면 토큰부터 더한다.
- **Do** 화면마다 꽉 찬 남색 주 버튼을 하나만 둔다. 상세 제목 줄 순서는 삭제 → 수정 → 다음 동작이다.
- **Do** 의미 색은 글자색 + 옅은 바탕(+ 테두리) 한 쌍으로 쓴다.
- **Do** 흐름이 있는 대상에는 단계 막대를 쓰고, 지금 단계는 칠하지 않고 2px 남색 밑줄로 표시한다.
- **Do** 새 화면은 목록·상세·폼 틀과 `_macros.html` 매크로(`page_header`, `list_tools`, `title_cell`, `text_field`, `save_bar`, `confirm_link`, `empty_list`, `pill`)로 만든다.
- **Do** 되돌릴 수 없는 동작은 `confirm_link` 로 그 자리에서 되묻는다.
- **Do** 흐린 글도 흰 바탕에서 4.5:1 이상, 글자는 12px 이상, 초점 테두리는 늘 보이게 한다.
- **Do** 스크립트 없이도 동작하게 만들고, 스크립트는 편의(끌어다 놓기, 되묻기, 알림 치우기, 자동 높이)만 더한다.
- **Do** 화면 문구는 한국어 "-어요/-해요" 말투로 쓴다.

### Don't:
- **Don't** 외부 CDN 글꼴·아이콘·스크립트를 쓰지 않는다. 아이콘은 인라인 SVG 선 그림이다.
- **Don't** 색 값을 템플릿이나 화면별 CSS 에 바로 쓰지 않는다.
- **Don't** 그림자·그라데이션·애니메이션을 장식으로 쓰지 않는다. 표지에도 광택·반짝이를 넣지 않는다.
- **Don't** 굵기 600을 넘기거나, 제목에 다른 글꼴을 들이거나, 한글 라벨 자간을 벌리지 않는다.
- **Don't** 지금 단계·"+ 올리기"·현재 메뉴를 꽉 찬 남색으로 칠하지 않는다(꽉 찬 남색은 주 버튼 하나).
- **Don't** `window.confirm` 같은 브라우저 기본 창을 쓰지 않는다.
- **Don't** 화면 문구를 영어로 두지 않는다.
- **Don't** 고객용 제안서 PPT 의 색(짙은 남색 표지 + 미스트 슬레이트, 정본 `app/deck.py`)을 앱 화면에 섞지 않는다. 둘은 별개의 체계다.
