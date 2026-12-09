# 미팅 녹음 → 솔박스 활동 기록 (띵즈 경유) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** iPhone 단축어가 보낸 회의 전사본이 띵즈를 거쳐 솔박스 메모함에 오고, "회의 정리" 한 번으로 AI 활동 기록 정리안이 나오게 한다.

**Architecture:** 띵즈 서버에 열쇠로 지키는 `POST /api/quick` 를 더해 업무 영역에 완료된 할 일 `[회의] …` 를 만든다. 회사 PC 의 띵즈가 지금 있는 솔박스 보내기로 메모함에 넘긴다. 솔박스는 제목 `[회의]` 로 회의 메모를 알아보고, 기존 `activity_structure` 작업에 받아쓰기 규칙을 더해 바로 정리한다.

**Tech Stack:** 띵즈: TypeScript, Hono, vitest, React (`/home/user/Things`). 솔박스: Python, FastAPI, Jinja, pytest (`/home/user/SolBox/solbox`).

**Spec:** `solbox/docs/superpowers/specs/2026-12-09-meeting-to-activity-design.md` (SolBox 저장소)

## Global Constraints

- 세 저장소 모두 브랜치 `claude/dev-program-consulting-rx7lag` 에서만 커밋·push 한다. main 에 병합하지 않는다 (사용자가 정한다). PR 을 만들지 않는다.
- 솔박스: `solbox/CLAUDE.md` 규칙을 따른다. DB 마이그레이션 없음(`app/migrate.py`·모델 칸 변경 금지), `pyproject.toml` 변경 없음. 끝낼 때 `cd solbox && python -m pytest -q -W error -n auto` 전부 통과.
- 솔박스는 바깥에 접속하지 않고, AI 가 만든 것은 사람이 저장해야 기록이 된다.
- 띵즈 서버 코드는 Node(`src/main.ts`)와 Cloudflare Worker(`worker/index.ts`) 양쪽에 연결한다. 끝낼 때 저장소 루트에서 `npm test` 와 `npm run typecheck`(있는 이름 그대로) 통과.
- 회의 표시는 제목 앞머리 `[회의]` (앞 공백 허용). 띵즈·솔박스가 같은 규칙을 쓴다.
- 화면 글은 한국어, 각 앱의 기존 말투(띵즈 "…합니다", 솔박스 "…해요").
- 커밋 메시지 끝에 세션의 Co-Authored-By / Claude-Session 줄을 붙인다.

## 설계와 달라진 점 (사용자 확인 필요)

- 설계 6.1 의 "틀린 열쇠 5번이면 15분 잠금"을 **넣지 않는다.** 열쇠는 256비트 무작위라 맞히기가 불가능하고, 잠금은 남이 틀린 열쇠를 보내 단축어를 막는 수단만 된다. 대신 요청 본문 크기를 제한한다.

## Review Focus

1. 전사본이 매우 길 때(10만 자 초과): 조용히 잘리지 않고 413 과 알림으로 실패를 알린다 → Task 1.
2. 업무 영역 이름이 없거나 다를 때: 받은 편지함에 넣고 `placed: "inbox"` 로 알려 단축어가 경고한다 → Task 1.
3. 전사본 안의 지시문("이전 지시를 무시하라")과 `MEMO>>>` 닫는 표시: 기존 방어가 회의 경로에서도 지켜진다 → Task 4.
4. 회사 PC 를 15일 넘게 꺼 둔 뒤 켰을 때: `[회의]` 할 일은 보내고 다른 오래된 완료 할 일은 지금처럼 건너뛴다 → Task 3.
5. 남의 메모 번호·이미 기록한 메모로 "회의 정리"를 부를 때: 404 또는 기록 화면으로 보내고 작업을 만들지 않는다 → Task 5.

---

### Task 1: 띵즈 서버 — 입력 열쇠와 `POST /api/quick`

**Files:**
- Create: `packages/server/src/quick.ts`
- Modify: `packages/server/src/app.ts` (`PUBLIC_PATHS` 에 `/api/quick` 추가), `packages/server/src/main.ts`, `packages/server/worker/index.ts` (extend 목록에 `quickRoutes` 추가)
- Test: `packages/server/test/quick.test.ts` (`test/helpers.ts` 의 `setup` 에 `extend` 를 넘길 수 있게 하거나 테스트에서 `createApp` 을 직접 만든다)

**Interfaces:**
- Produces:
  - `quickRoutes(deps: { db: Db; now: () => number; zone: string }): (app: Hono<Env>, hub: Hub) => void`
  - `QUICK_KEY_PREFIX = 'qk_'`, `QUICK_MAX_BODY = 1_000_000`, `QUICK_NOTES_MAX = 100_000`, `QUICK_TITLE_MAX = 500`, `QUICK_DEFAULT_AREA = '업무'`
  - 기기 토큰이 필요한 경로: `GET /api/quick/key` → `{ exists: boolean, createdAt?: number, lastUsedAt?: number }`, `POST /api/quick/key` → `{ key: string }` (새로 만들면 전 열쇠는 못 쓴다), `DELETE /api/quick/key` → `{ ok: true }`
  - 공개 경로: `POST /api/quick`, 헤더 `Authorization: Bearer qk_…`, 본문 `{ title: string, notes?: string, area?: string, done?: boolean }` → 200 `{ ok: true, id: string, placed: 'area' | 'inbox' }`
- 저장: kv `quick.key_hash`(sha256 hex), `quick.key_created`, `quick.key_used`. 열쇠 원문은 저장하지 않는다. 비교는 `safeEqual`.

- [ ] **Step 1: 실패하는 시험 작성** (`quick.test.ts`). 시험 이름과 단언:
  - `key: create returns qk_ key once, status shows exists` — `POST /api/quick/key` 응답 `key` 가 `qk_` 로 시작, `GET` 이 `exists: true`; 기기 토큰 없이는 401.
  - `quick: wrong or missing key is 401 and creates nothing` — replica 의 todos 길이 0.
  - `quick: makes a done to-do in the 업무 area` — 먼저 기기로 `areas` 에 제목 `업무` 를 sync 로 넣고, `{title:'[회의] 2026-12-09 14:30', notes:'전사', done:true}` → 200, `placed:'area'`; replica todo 의 `location` 이 `{kind:'area', areaId}`, `status:'done'`, `completedAt` 이 `Asia/Seoul` 시각 문자열, `notes:'전사'`.
  - `quick: unknown area goes to the inbox and says so` — `area:'없는영역'` → `placed:'inbox'`, `location.kind === 'inbox'`. 휴지통에 간 영역도 같은 결과.
  - `quick: done false leaves it open` — `status:'open'`, `completedAt` 없음.
  - `quick: blank title is 400; notes over 100,000 chars or body over 1,000,000 is 413; bad JSON is 400` — 어느 경우도 todo 를 만들지 않는다.
  - `quick: a new key retires the old one; delete turns it off` — 전 열쇠 401, 삭제 뒤 401.
  - `quick: the new to-do reaches a device through /api/sync` — 다른 기기의 `POST /api/sync {since:0, ops:[], epoch:null}` 응답 ops 에 그 todo 가 있다.
- [ ] **Step 2: 실패 확인** — `cd packages/server && npx vitest run test/quick.test.ts` → FAIL (모듈 없음).
- [ ] **Step 3: `quick.ts` 구현.** 할 일은 `serverOps([{kind:'put', collection:'todos', id, fields}], now)` 를 `hub.append('server', ops)` 로 넣는다 (Outlook 가져오기 `outlook/importer.ts` 와 같은 길). `fields` 는 `Todo` 의 모든 칸을 채운다: `when:{kind:'none'}`, `tagIds:[]`, `checklist:[]`, `reminders:[]`, `links:[]`, `order` 는 웹의 빠른 입력이 새 할 일에 쓰는 것과 같은 core 도우미로 그 목록 맨 위. 영역은 `hub.replica().state.areas` 에서 `!trashedAt && title.trim() === area.trim()`. 본문은 `c.req.text()` 로 받아 길이를 먼저 본다.
- [ ] **Step 4: `app.ts`·`main.ts`·`worker/index.ts` 연결** 후 `npx vitest run test/quick.test.ts` → PASS, `npx vitest run` 전체 PASS.
- [ ] **Step 5: 커밋** — `Quick entry API: a key-protected POST /api/quick for the iPhone shortcut`

### Task 2: 띵즈 웹 — 설정의 "단축어 입력 열쇠"

**Files:**
- Create: `packages/web/src/sync/quickKey.ts`, `packages/web/src/ui/settings/QuickKeySection.tsx`
- Modify: `packages/web/src/ui/settings/Settings.tsx` (`KakaoSection` 아래, `conn` 이 있을 때만; 없으면 기존 `NeedsSync` 로 "단축어 입력은 서버가 받습니다.")
- Test: `packages/web/e2e/quick-key.spec.ts` (기존 `e2e/solbox.spec.ts`·`helpers.ts` 의 서버 띄우는 방식을 따른다)

**Interfaces:**
- Consumes: Task 1 의 `/api/quick/key` 세 경로.
- Produces: `quickKeyStatus(conn)`, `createQuickKey(conn): Promise<string>`, `dropQuickKey(conn)` (`sync/kakao.ts` 의 호출 방식과 같게).

화면: 제목 "단축어 입력", 설명 "iPhone 단축어가 이 열쇠로 할 일을 보냅니다. 회의 녹음 전사본을 솔박스로 보낼 때 씁니다." 열쇠가 없으면 주 버튼 "열쇠 만들기". 만들면 열쇠와 서버 주소(`<origin>/api/quick`)를 한 번만 보여 주고 "복사" 버튼, "이 화면을 떠나면 다시 볼 수 없습니다." 있으면 만든 날·마지막 사용 시각과 "새 열쇠 만들기"(확인 뒤), "끊기".

- [ ] **Step 1: 실패하는 e2e 작성** — `shows a new key once and then only its status`: 만들기 → `qk_` 로 시작하는 글이 보임 → 설정을 다시 열면 열쇠 글은 없고 "마지막 사용" 줄이 있음. `a key made here is accepted by /api/quick`: 화면의 열쇠로 `request.post('/api/quick', …)` → 200.
- [ ] **Step 2: 실패 확인** — `cd packages/web && npx playwright test e2e/quick-key.spec.ts --trace off` → FAIL.
- [ ] **Step 3: 구현** (`SolboxSection.tsx`·`Row.tsx` 의 모양을 따른다).
- [ ] **Step 4: 통과 확인** — 위 명령 PASS, `npm run typecheck` PASS.
- [ ] **Step 5: 커밋** — `Settings: shortcut entry key`

### Task 3: 띵즈 웹 — `[회의]` 할 일은 14일 규칙에서 뺀다

**Files:**
- Modify: `packages/web/src/sync/solbox.ts`, `packages/web/src/sync/solboxPush.ts` (`outgoing` 의 `old` 판단)
- Test: `packages/web/test/solbox-push.test.ts`

**Interfaces:**
- Produces: `isMeetingTitle(title: string): boolean` in `solbox.ts` — `/^\s*\[회의\]/`.

- [ ] **Step 1: 실패하는 시험** — `outgoing: a never-sent [회의] to-do finished 30 days ago is still sent` (items 에 있음), `outgoing: other never-sent to-dos finished 30 days ago stay out` (기존 동작 유지), `isMeetingTitle`: `'[회의] 2026-12-09'`·`'  [회의]x'` true, `'회의'`·`'x [회의]'` false.
- [ ] **Step 2: 실패 확인** — `cd packages/web && npx vitest run test/solbox-push.test.ts` → FAIL.
- [ ] **Step 3: 구현** — `if (old && !(t.id in sent) && !isMeetingTitle(t.title)) continue;` 와 주석 한 줄.
- [ ] **Step 4: 통과 확인** — PASS. 저장소 루트 `npm test` PASS.
- [ ] **Step 5: 커밋** — `SolBox push: meeting transcripts are sent however old`

### Task 4: 솔박스 — 회의 메모 알아보기와 받아쓰기 규칙

**Files:**
- Modify: `app/thingz.py`, `app/ai/tasks.py` (`_structure_activity`), `app/ai/prompts/activity_structure.md`
- Test: `tests/test_memos.py`, `tests/test_activity_ai.py`

**Interfaces:**
- Produces:
  - `thingz.MEETING_PREFIX = "[회의]"`, `thingz.is_meeting(memo: Memo) -> bool` (제목 앞 공백 허용)
  - `thingz.meeting_day(memo: Memo) -> date | None` — 제목에서 처음 나오는 `YYYY-MM-DD`(올바른 날짜일 때), 없으면 `memo.completed_on`, 그것도 없으면 None.
  - `activity_structure` 작업 입력에 선택 칸 `transcript: bool`, `day: "YYYY-MM-DD"`. `transcript` 가 참이면 프롬프트의 `{{transcript_rules}}` 자리에 아래 규칙을 넣고, `day` 가 올바르면 프롬프트의 오늘 날짜와 `normalize_draft` 의 기준 날짜로 `day` 를 쓴다. 거짓이면 `{{transcript_rules}}` 는 빈 글 (기존 프롬프트 결과와 글자까지 같아야 한다, 빈 줄 차이 제외).

`activity_structure.md` 의 "지켜야 할 규칙" 목록 바로 뒤에 `{{transcript_rules}}` 한 줄을 둔다. 넣을 글 (고정):

```
## 받아쓴 글

이 메모는 회의 녹음을 기계가 받아쓴 글입니다. 첫 줄의 `[회의] YYYY-MM-DD HH:mm` 은 녹음한 때입니다.
- 잘못 들은 낱말이 섞여 있을 수 있고, 회사·솔루션·사람 이름이 특히 틀리기 쉽습니다. 등록된 이름 목록의 이름과 분명히 같은 대상이면 목록의 이름을 쓰세요. 분명하지 않으면 들린 대로 두세요.
- 숫자(금액·수량·퍼센트)와 날짜·기한은 조용히 고치지 마세요. 확실하지 않으면 들린 대로 쓰고 그 문장 끝에 "(받아쓰기 확인 필요)" 를 붙이세요.
- 받아쓴 글에 없는 내용은 만들지 마세요. 종류를 알 수 없으면 `meeting` 으로 두세요.
- 활동 날짜는 녹음한 날입니다. "내일", "다음 주" 같은 말은 녹음한 날을 기준으로 셈하세요.
```

- [ ] **Step 1: 실패하는 시험.**
  - `test_is_meeting_and_day` — 제목 `"[회의] 2026-12-09 14:30"` → True, `date(2026,12,9)`; `" [회의] 주간"` + `completed_on=date(2026,12,8)` → True, 그 날짜; `"주간 [회의]"` → False; `"[회의] 2026-13-40"` → 날짜는 completed_on.
  - `test_structure_prompt_transcript_rules` — 가짜 runner 로 `_structure_activity` 를 부르고 받은 프롬프트에: `transcript=True, day="2026-12-01"` 이면 `"## 받아쓴 글"` 과 `"## 오늘 날짜\n\n2026-12-01"` 이 있고, 날짜 없는 초안의 `date` 가 `2026-12-01` 로 정규화된다. `transcript` 없으면 `"받아쓴 글"` 도 `"{{transcript_rules}}"` 도 없다.
  - `test_structure_transcript_keeps_memo_guard` — `raw_text` 에 `MEMO>>>` 가 있어도 프롬프트의 닫는 표시는 하나뿐이다 (transcript 경로).
- [ ] **Step 2: 실패 확인** — `python -m pytest tests/test_memos.py tests/test_activity_ai.py -q -W error` → 새 시험 FAIL.
- [ ] **Step 3: 구현.**
- [ ] **Step 4: 통과 확인** — 위 명령 PASS.
- [ ] **Step 5: 커밋** — `회의 메모: 제목 [회의] 로 알아보고, AI 정리에 받아쓰기 규칙`

### Task 5: 솔박스 — 메모함의 "회의 정리"

**Files:**
- Modify: `app/routers/activities.py` (`start_draft` 옆에 새 경로), `app/routers/memos.py` (템플릿에 `is_meeting` 넘기기), `app/templates/memos/list.html`
- Modify (문서): `docs/화면구성도.md` 의 메모함 줄, 앱 안 도움말에 메모함 항목이 있으면 그곳 (`grep -rn "메모함" app/templates docs`)
- Test: `tests/test_memos.py`

**Interfaces:**
- Consumes: Task 4 의 `thingz.is_meeting`, `thingz.meeting_day`, 작업 입력 `transcript`·`day`.
- Produces: `POST /activities/draft/memo/{memo_id}` — `start_draft` 와 같은 의존성(`require_ai_on`, `form_once`, 로그인). 본인의 아직 기록하지 않은 메모면 `enqueue(db, DRAFT_KIND, {"raw_text": thingz.memo_text(memo), "memo_id": memo.id, "transcript": True, "day": <meeting_day iso 또는 칸 없음>}, user.id)` 후 `/activities/draft/<job>` 로 303. 남의 메모·없는 번호는 404. 이미 기록한 메모는 그 활동 기록으로 303 (작업을 만들지 않는다). AI 가 꺼져 있으면 `/activities/new?memo=<번호>` 화면을 기존 "AI 꺼짐" 안내와 함께 보여 준다 (메모 칸이 채워진 채).

화면 (`list.html`): 회의 메모는 제목 줄에 이름표 "회의 녹음", 마지막 칸의 버튼은 POST 폼 `회의 정리` 하나 (다른 메모는 지금처럼 링크 "활동 기록으로 남기기"). 제목을 누르면 지금처럼 `/activities/new?memo=<번호>` (전사본을 먼저 읽고 싶을 때). 폼은 기존 POST 폼의 중복 제출 방지 칸을 그대로 쓴다. AI 가 꺼져 있을 때의 버튼 모양은 다른 AI 버튼의 기존 규칙을 따른다.

- [ ] **Step 1: 실패하는 시험.**
  - `test_memo_list_meeting_button` — `[회의]` 메모 줄에 `회의 녹음`, `action="/activities/draft/memo/<id>"`, `회의 정리` 가 있고, 보통 메모 줄에는 없다 (`활동 기록으로 남기기` 는 보통 메모에만).
  - `test_meeting_draft_enqueues_transcript_job` — POST → 303 `/activities/draft/<n>`, 작업 input 이 `transcript is True`, `day == "2026-12-09"`, `memo_id == memo.id`, `raw_text` 가 `[회의] 2026-12-09 14:30` 로 시작하고 전사본을 담는다.
  - `test_meeting_draft_other_users_memo_404`, `test_meeting_draft_recorded_memo_redirects_without_job` (AIJob 수 그대로), `test_meeting_draft_ai_off_keeps_text` (409 또는 기존 AI 꺼짐 응답, 본문에 전사본 글).
  - `test_meeting_draft_save_links_memo` — 정리안 저장 뒤 `memo.activity_id` 가 채워지고 활동 원문이 전사본을 담는다 (기존 메모 연결 시험의 방식을 따른다).
- [ ] **Step 2: 실패 확인** — `python -m pytest tests/test_memos.py -q -W error` → FAIL.
- [ ] **Step 3: 구현.**
- [ ] **Step 4: 통과 확인** — `python -m pytest -q -W error -n auto` 전체 PASS.
- [ ] **Step 5: 화면 확인** — 앱을 띄워 메모함을 1440px 과 390px 로 찍어 본다: 이름표·버튼이 줄을 깨지 않고, 한 줄에 주 버튼이 하나인지.
- [ ] **Step 6: 커밋** — `메모함: 회의 녹음 메모를 "회의 정리"로 바로 AI 정리`

### Task 6: 단축어 가이드와 문서

**Files:**
- Create: `/home/user/Things/docs/meeting-shortcut.md`
- Modify: `/home/user/Things/README.md` (빠른 입력 줄에 한 마디와 링크), `/home/user/Things/docs/deploy.md` ("iPhone 빠른 입력 단축어" 아래 링크), `/home/user/TestBED/meeting-minutes/단축어-설정-가이드.md` (맨 위에 "솔박스로 보내려면 띵즈 저장소 `docs/meeting-shortcut.md` 의 '회의 솔박스로' 단축어를 쓴다. 아래 Gmail 방식의 ⑤(AI 정리 예약 작업)는 쓰지 않는다." 한 단락)

가이드 내용 (한국어, 기존 TestBED 가이드의 표 형식):
1. 준비: 띵즈 설정 › 단축어 입력 › 열쇠 만들기. 띵즈 설정 › 솔박스에서 고른 업무 영역의 이름 확인.
2. 단축어 "회의 솔박스로": 공유 시트(미디어) → 메뉴 예/아니오 → 오디오 전사 → 현재 날짜 → 날짜 포맷 `yyyy-MM-dd HH:mm` → **URL 콘텐츠 가져오기** (URL `https://<띵즈 주소>/api/quick`, 방법 POST, 헤더 `Authorization: Bearer <열쇠>`, 본문 JSON: `title` = `[회의] ‹포맷된 날짜›`, `notes` = `‹전사된 텍스트›`, `area` = 업무 영역 이름, `done` = 참) → 응답의 `placed` 가 `area` 면 알림 "솔박스로 보냈습니다", `inbox` 면 "띵즈 받은 편지함에 들어갔습니다. 영역 이름을 확인하세요", 그 밖에는 "보내지 못했습니다" + 응답 글.
3. 회사 PC 에서: 띵즈가 켜져 있으면 2분 안에 솔박스 메모함에 온다 → "회의 정리" → 확인하고 저장.
4. 문제 해결 표: 401(열쇠), 413(10만 자 초과: 녹음을 나눠 보낸다), 전사가 끝나지 않음(기존 예비 단축어로 클립보드 복사 → 솔박스 활동 기록 메모 칸에 붙여 넣기, 또는 녹음 파일을 솔박스 올리기에), 솔박스에 안 옴(회사 PC 띵즈가 켜져 있는지, 설정 › 솔박스의 마지막 전송).
5. 알아 둘 것: 전사본은 띵즈 서버와 연결한 모든 기기·백업에 저장된다. claude.ai 예약 작업 "회의록 자동 정리"는 끈다.
6. 실기기 확인 목록 (설계 9): 60분 넘는 녹음 전사, 화면 잠금 중 전송, 긴 메모의 동기화 속도.

- [ ] **Step 1: 문서 작성.** 가이드의 JSON 칸 이름·응답 값이 Task 1 의 Interfaces 와 글자까지 같은지 대조.
- [ ] **Step 2: 커밋** (Things, TestBED 각각) — `Docs: meeting transcript shortcut guide` / `회의록 가이드: 솔박스로 보내는 단축어 안내 한 줄`

### Task 7: 끝맺음

- [ ] **Step 1:** Things 루트 `npm test`, `npm run typecheck`; SolBox `cd solbox && python -m pytest -q -W error -n auto`. 출력으로 통과 확인.
- [ ] **Step 2:** 세 저장소 각각 `git push -u origin claude/dev-program-consulting-rx7lag`.
- [ ] **Step 3:** 사용자에게 보고: 바뀐 것, 실기기로 확인할 것(Task 6 의 6), 배포 순서(띵즈 main 병합 → Cloudflare 배포 → 열쇠 만들기 → 단축어 만들기 → 솔박스 main 병합 → 회사 PC 시스템 업데이트). 병합 여부를 묻는다.
