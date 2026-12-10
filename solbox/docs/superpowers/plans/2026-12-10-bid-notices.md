# 나라장터 입찰 공고 알림 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 솔박스가 하루 한 번 나라장터 공고를 받아 "소스 › 입찰 공고"에 쌓고, 별표·메모와 낙찰 업체 기반 파트너 후보 찾기·파트너사 등록을 제공한다.

**Architecture:** 조달청 API 호출은 `app/g2b.py`(순수 HTTP·파싱, 여는 함수를 바꿔 끼움), 저장·조건·새 공고 규칙은 `app/bids.py`, 화면은 `app/routers/bids.py`. 스케줄러에 일일 작업과 분리된 `bids` 단계를 더하고, 후보 찾기는 배경 스레드. 온톨로지 대상 유형이 아닌 메뉴 항목(`NavItem`)만 더한다.

**Tech Stack:** FastAPI, SQLAlchemy 2, SQLite, Jinja2, 표준 `urllib` (새 패키지 없음), pytest.

**Spec:** `docs/superpowers/specs/2026-12-10-bid-notices-design.md`

## Global Constraints

- `solbox/CLAUDE.md` 규칙 전부. 명령은 `solbox/` 안에서. 파이썬 3.11 문법.
- 새 패키지 없음 (`pyproject.toml` 그대로). HTTP 는 `urllib.request`, 시간 제한 20초.
- 시험은 네트워크에 나가지 않는다. 조달청 응답은 `tests/fixtures/g2b/*.json` 견본.
- 인증키는 `app_settings` 에만. 화면에는 끝 4자만, 로그·오류 글의 주소는 `serviceKey=***`.
- 기본 조건: 검색어 `전기, 통신`, 최소 10억 원, 종류 공사·용역·물품 모두.
- 후보 찾기: 지난 12개월, 낙찰 금액이 추정가격의 1/3~3배, 한 번에 호출 최대 40, 하루 합계 800 넘으면 막음.
- 보관: 마감 90일 지난 공고 삭제(별표·메모 있는 것은 남김).
- 메뉴: 소스 묶음, 항목 이름 "입찰 공고", 주소 `/bids`.
- 화면 말투 "-어요/-해요". 새 POST 는 `POST_NOTICES`, 만들기 폼은 `form_token`·`form_once`, 고치기 폼은 `rev_fields`·`check_rev`.
- 병합 전 `python -m pytest -q -W error -n auto` 전체 통과. DB 새 표가 있으므로 병합 전에 사용자에게 알린다.

## Review Focus

1. 조달청이 HTTP 200 에 `resultCode` 오류(`30`, `22`, `12`)를 주거나, `items` 가 빈 문자열·한 건이면 dict 로 온다 → 실패는 실패 글로, 0·1건도 바르게 읽음. (Task 1 시험)
2. 정정 공고(같은 번호 새 차수)와 이미 본 공고 → "새"로 다시 세지 않고 별표·메모 유지. (Task 2 시험)
3. 인증키가 틀린 날 → 한 시간마다 다시 하지 않고, 키를 바꾸면 다시 시도. 일일 백업은 다시 돌지 않음. (Task 3 시험)
4. 후보 찾기를 두 번 연달아 누름 / 호출 한도 도달 → 한 작업만 돌고, 일부 결과는 "최근 n개월까지만" 표시. (Task 5 시험)
5. 같은 업체를 두 번 "파트너사로 등록" / 이미 같은 이름(별칭 포함) 파트너사 있음 → 하나만, 기존 것으로 링크. (Task 5 시험)

---

### Task 1: 조달청 API 클라이언트

**Files:**
- Create: `app/g2b.py`, `tests/fixtures/g2b/bids_ok.json`, `tests/fixtures/g2b/bids_one.json`, `tests/fixtures/g2b/bids_empty.json`, `tests/fixtures/g2b/error_30.json`, `tests/fixtures/g2b/awards_ok.json`
- Test: `tests/test_g2b.py`

**Interfaces:**
- Produces:
  - `KINDS = {"cnstwk": "공사", "servc": "용역", "thng": "물품"}`
  - `class G2BError(Exception)`: `.code: str`, `.message: str`(사람이 읽는 한국어), `.permanent: bool`(키 문제 `30`·`31`·`32`·서비스 미신청 `20` 은 True)
  - `Opener = Callable[[str, float], bytes]` (url, timeout → 본문). 기본 `urlopen_bytes`.
  - `@dataclass Notice`: `no, ord, kind, title, agency, demand_agency, est_price: int|None, budget: int|None, posted_at: datetime|None, closes_at: datetime|None, opens_at: datetime|None, url, raw: dict`
  - `@dataclass Award`: `bid_no, title, winner, biz_no, amount: int|None, decided_on: date|None`
  - `list_notices(key, kind, keyword, begin: datetime, end: datetime, min_price: int, opener=urlopen_bytes, counter=None) -> list[Notice]` — 모든 쪽을 넘겨 받는다. `counter(n)` 는 호출 한 번마다 불린다.
  - `list_awards(key, kind, keyword, begin, end, opener=urlopen_bytes, counter=None, max_calls: int|None=None) -> tuple[list[Award], bool]` — (결과, 한도로 멈췄는지).
  - `mask(url: str) -> str`

- [ ] **Step 1:** 견본 JSON 을 쓴다. 칸 이름은 문서 기억(`bidNtceNo, bidNtceOrd, bidNtceNm, ntceInsttNm, dminsttNm, presmptPrce, asignBdgtAmt, bidNtceDt, bidClseDt, opengDt, bidNtceDtlUrl`; 낙찰 `bidNtceNo, bidNtceNm, bidwinnrNm, bidwinnrBizno, sucsfbidAmt, fnlSucsfDate`), 봉투 `{"response":{"header":{"resultCode":"00","resultMsg":"NORMAL SERVICE."},"body":{"items":[...],"totalCount":N,"numOfRows":100,"pageNo":1}}}`. 오류 견본은 `{"response":{"header":{"resultCode":"30","resultMsg":"SERVICE_KEY_IS_NOT_REGISTERED_ERROR."}}}`. 파일 맨 위가 아니라 `tests/fixtures/g2b/README.md` 한 줄에 "실제 응답으로 확인 전 견본"이라고 적는다.
- [ ] **Step 2: 실패하는 시험** (`tests/test_g2b.py`)
  - `test_list_notices_reads_pages_and_fields`: 가짜 opener 가 `totalCount=150` 으로 두 쪽을 주면 150건, 첫 건의 `est_price == 3_250_000_000`, `closes_at == datetime(2026,12,19,10,0)`, 요청 주소에 `bidNtceNm=%EC%A0%84%EA%B8%B0`·`presmptPrceBgn=1000000000`·`inqryDiv=1`·`type=json` 이 있고 경로가 `getBidPblancListInfoCnstwkPPSSrch`.
  - `test_one_item_as_dict_and_empty_string_items`: `items` 가 dict 한 건 → 1건, `""` → 0건.
  - `test_result_code_error_is_raised_with_korean_message`: 견본 `error_30` → `G2BError(code="30", permanent=True)`, `message` 에 "인증키".
  - `test_quota_error_is_not_permanent`: `resultCode="22"` → `permanent is False`, `message` 에 "한도".
  - `test_http_error_and_timeout_become_g2berror`: opener 가 `urllib.error.URLError`/`TimeoutError` → `G2BError(code="net")`, 메시지 "조달청에 연결하지 못했어요".
  - `test_mask_hides_service_key`: `mask("https://x/a?serviceKey=abc%2Fdef&b=1") == "https://x/a?serviceKey=***&b=1"`; `G2BError` 글에 키가 없다.
  - `test_list_awards_stops_at_max_calls`: 열두 달을 한 달씩 부르고 `max_calls=3` → 호출 3번, 둘째 값 True.
  - `test_counter_called_per_request`.
- [ ] **Step 3:** `python -m pytest -q -W error tests/test_g2b.py` → 실패(모듈 없음).
- [ ] **Step 4:** `app/g2b.py` 구현. 공고 주소 `https://apis.data.go.kr/1230000/ad/BidPublicInfoService/getBidPblancListInfo{Kind}PPSSrch`, 낙찰 `https://apis.data.go.kr/1230000/as/ScsbidInfoService/getScsbidListSttus{Kind}PPSSrch` (Kind 는 `Cnstwk/Servc/Thng`). `numOfRows=100`. 낙찰은 기간을 최근 달부터 한 달씩 거꾸로 나눠 부르고, 응답 줄은 공고명에 `keyword` 가 들어간 것만 남긴다(API 가 검색을 무시해도 맞게). 날짜 글은 `"%Y-%m-%d %H:%M:%S"`·`"%Y-%m-%d %H:%M"`·`"%Y%m%d%H%M"` 을 받는다. 금액 글의 쉼표·소수점을 처리한다.
- [ ] **Step 5:** 시험 통과 확인.
- [ ] **Step 6:** 커밋 `입찰 공고: 조달청 API 클라이언트`.

### Task 2: 저장·조건·새 공고 규칙

**Files:**
- Create: `app/bids.py`
- Modify: `app/models.py` (새 표 3개)
- Test: `tests/test_bids.py`

**Interfaces:**
- Consumes: Task 1 `Notice`, `list_notices`, `G2BError`, `KINDS`.
- Produces:
  - 모델 `BidNotice`(`bid_notices`): `id, no (unique), ord, kind, title, agency, demand_agency, est_price, budget, posted_at, closes_at, opens_at, url, keyword, corrected: bool, first_seen_at, updated_at, raw: JSON, candidates: JSON|None, candidates_at, candidates_partial: bool`
  - 모델 `BidNoticeMark`(`bid_notice_marks`, PK `(user_id, notice_id)`, 둘 다 FK `ondelete=CASCADE`): `starred: bool, memo: Text, created_at, updated_at`
  - 모델 `BidSeen`(`bid_seen`, PK `user_id`): `seen_at`
  - `@dataclass BidConfig: key: str, keywords: list[str], min_eok: int, kinds: list[str]`; `get_config(db) -> BidConfig`(없으면 기본값, key ""), `save_config(db, cfg) -> None` (AppSetting 키 `bids_config`)
  - `upsert(db, notices: list[Notice], now: datetime) -> tuple[int, int]` (새로, 정정)
  - `refresh(db, now: datetime, opener=g2b.urlopen_bytes) -> RefreshResult(new: int, corrected: int)` — 조건의 종류×검색어마다 `list_notices`, 기간은 `last_success` ~ now (처음 7일, 최대 7일). 성공하면 `bids_last_success` 를 now 로. 실패면 `G2BError` 를 그대로 올린다.
  - `new_count(db, user) -> int`, `mark_seen(db, user, now)`
  - `purge(db, now) -> int`
  - `count_calls(db, n: int, today: date) -> int` (AppSetting `bids_calls` = `{"date", "n"}`, 날짜가 바뀌면 0부터), `calls_today(db, today) -> int`
  - 상태 키(AppSetting): `bids_last_success`, `bids_last_attempt`, `bids_last_error` (`{"at", "message", "permanent", "key_tail"}`)

- [ ] **Step 1: 실패하는 시험**
  - `test_config_defaults`: `get_config` → `keywords == ["전기", "통신"]`, `min_eok == 10`, `kinds == ["cnstwk", "servc", "thng"]`, `key == ""`.
  - `test_upsert_counts_new_once`: 같은 공고 두 번 → 처음 `(1,0)`, 다음 `(0,0)`, 표에 1줄.
  - `test_correction_updates_and_keeps_marks`: 별표·메모가 있는 공고에 `ord` 가 큰 판이 오면 `(0,1)`, 제목·금액 갱신, `corrected` True, 표시 그대로, `first_seen_at` 그대로. `ord` 가 같거나 작은 판은 무시.
  - `test_price_rule_budget_fallback`: 추정가격이 없고 배정예산이 9억이면 저장하지 않는다; 둘 다 없으면 저장한다; 추정가격 10억 정확히는 저장한다.
  - `test_keyword_must_be_in_title`: 응답에 검색어가 없는 공고명이 섞여도 저장하지 않는다(API 검색이 느슨할 때).
  - `test_refresh_window`: 처음엔 `begin == now - 7일`; `bids_last_success` 가 2일 전이면 그때부터; 30일 전이면 7일 전부터. 가짜 opener 로 주소의 `inqryBgnDt` 확인.
  - `test_refresh_error_keeps_last_success`: opener 가 오류 견본 → `G2BError`, `bids_last_success` 그대로.
  - `test_new_count_per_user`: 공고 3개, A 가 `mark_seen` 후 공고 1개 더 → A 는 1, B 는 4.
  - `test_purge_keeps_marked`: 마감 91일 전 공고 두 개 중 별표 있는 것만 남는다; 89일 전은 남는다.
  - `test_calls_reset_daily`.
- [ ] **Step 2:** 실행 → 실패.
- [ ] **Step 3:** 모델·`app/bids.py` 구현. 새 표는 `create_all` 이 만들므로 `migrate.py` 변경 없음(시험 `test_new_tables_created_on_old_db`: 새 표 없는 DB 로 앱을 시작하면 표가 생긴다).
- [ ] **Step 4:** `python -m pytest -q -W error tests/test_bids.py tests/test_g2b.py tests/test_migrate*.py` 통과.
- [ ] **Step 5:** 커밋 `입찰 공고: 저장·조건·새 공고 규칙`.

### Task 3: 스케줄러 단계

**Files:**
- Modify: `app/scheduler.py`
- Test: `tests/test_scheduler.py` (시험 추가)

**Interfaces:**
- Consumes: `bids.refresh`, `bids.purge`, `bids.get_config`, 상태 키.
- Produces: `scheduler._run_bids(app, now) -> bool`; `tick` 의 단계 목록 `("research", "daily", "bids")`; `bids.refresh_now(app, who) -> bool` (관리자 "지금 확인": 배경 스레드, 이미 돌고 있으면 False).

- [ ] **Step 1: 실패하는 시험**
  - `test_bids_runs_once_a_day_after_2am`: 키가 있으면 01:59 → `[]`, 02:00 → `["bids"]`, 같은 날 02:30 → `[]`.
  - `test_bids_without_key_is_skipped_silently`: `tick` 이 `bids` 를 내지 않고 오류 상태도 남기지 않는다.
  - `test_bids_failure_retries_after_an_hour_without_rerunning_daily`: `DAILY_JOBS` 에 세는 가짜 작업, 공고 조회 실패 → 1시간 안은 다시 안 함, 1시간 뒤 다시 함; 가짜 일일 작업은 하루 한 번만.
  - `test_permanent_error_waits_for_new_key`: 오류 `30` 뒤 다음 날에도 다시 안 함; `save_config` 로 키를 바꾸면 다음 점검에 다시 함(`bids_last_error.key_tail` 과 비교).
  - `test_bids_run_purges_old`.
- [ ] **Step 2:** 실행 → 실패.
- [ ] **Step 3:** 구현. 열기 함수는 `app.state` 에서 바꿔 끼울 수 있게(`app.state.g2b_opener`, 없으면 기본). 실패 로그는 `mask` 를 거친 글만.
- [ ] **Step 4:** `python -m pytest -q -W error tests/test_scheduler.py tests/test_bids.py` 통과.
- [ ] **Step 5:** 커밋 `입찰 공고: 하루 한 번 받기 (일일 작업과 따로 재시도)`.

### Task 4: 목록·상세·별표·메모 화면

**Files:**
- Create: `app/routers/bids.py`, `app/templates/bids/list.html`, `app/templates/bids/detail.html`
- Modify: `app/main.py`(라우터 등록, 메뉴 숫자 함수), `app/ontology.py`(`NAV_ITEMS` 의 소스 묶음 `solution` 앞… 정확히는 `research_run` 뒤에 `NavItem("bids", "입찰 공고", "source", badge="bids")`, 아이콘 `NAV_ICONS["bids"]`), `app/templates/base.html`(`item.badge == "bids"` 숫자, `aria-label="새 입찰 공고 N건"`), `app/routers/home.py`·`app/templates/home.html`(새 공고가 있을 때만 "새 입찰 공고 N건 →" 한 줄, 링크 `/bids`), `tests/test_ux_notices.py`(`POST_NOTICES`)
- Test: `tests/test_bids_pages.py`

**Interfaces:**
- Consumes: Task 2 모델·`new_count`·`mark_seen`·`get_config`·상태 키.
- Produces: `GET /bids?view=all|starred&past=1&page=`, `GET /bids/{id}`, `POST /bids/{id}/star` (토글, 알림 `bid_starred`/`bid_unstarred`, `next` 로 돌아감), `POST /bids/{id}/memo` (고치기 폼: `rev_fields(mark)`, 알림 `saved`).

- [ ] **Step 1: 실패하는 시험**
  - `test_list_shows_open_notices_newest_first`: 마감 지난 공고는 기본 숨김, `past=1` 이면 보임; 게시일 최신 먼저; 줄에 "32.5억", "공사", 나라장터 링크(`target="_blank" rel="noopener"`).
  - `test_new_label_and_seen`: 처음 열면 "새" 표시가 붙고, 다시 열면 없다; 홈에 "새 입찰 공고 2건", 목록을 연 뒤 홈에서 사라진다.
  - `test_star_is_per_user`: A 가 별표 → A 의 `view=starred` 에 1, B 는 0.
  - `test_memo_saves_and_conflict`: 메모 저장 → 상세에 보임; 옛 `_rev` 로 저장하면 409 와 충돌 알림.
  - `test_status_line`: 성공 → "마지막 확인"과 시각; 오류 상태 → "마지막 확인 실패: 조달청 인증키…"; 키 없음 → "관리자가 인증키를 넣어야 해요" (관리자에게는 설정 링크).
  - `test_nav_badge_and_icon`: 소스 묶음에 "입찰 공고", 새 공고 수 배지. (`tests/test_beta_d.py` 의 아이콘 시험도 통과)
  - `test_bid_pages_need_login`.
- [ ] **Step 2:** 실행 → 실패.
- [ ] **Step 3:** 구현. 목록은 `list_head`·`list_tools`(구분 탭 `seg`: 전체/별표, 칩: 마감 지난 것도)·`list-table`·`pager` 틀을 따른다. 상세는 `detail_head`·`.dgrid`(왼쪽: 정보·메모, 오른쪽: 파트너 후보 카드 — Task 5 가 채움, 지금은 "후보 찾기" 자리만). 목록 설명 한 줄: "나라장터 공고 중 조건에 맞는 것을 하루 한 번 모아요. 별표와 메모는 나만 봐요." 금액은 억 단위 소수 한 자리.
- [ ] **Step 4:** `python -m pytest -q -W error tests/test_bids_pages.py tests/test_ux_notices.py tests/test_beta_d.py tests/test_shell.py tests/test_ontology.py` 통과.
- [ ] **Step 5:** 화면을 넓은 폭·좁은 폭으로 찍어 본다 (Playwright, 기존 화면과 같은 틀인지).
- [ ] **Step 6:** 커밋 `입찰 공고: 목록·상세·별표·메모`.

### Task 5: 파트너 후보 찾기와 파트너사 등록

**Files:**
- Modify: `app/bids.py`, `app/routers/bids.py`, `app/templates/bids/detail.html`, `tests/test_ux_notices.py`
- Test: `tests/test_bids_candidates.py`

**Interfaces:**
- Consumes: Task 1 `list_awards`, Task 2 `count_calls`·`calls_today`, `app/aliases.py`(이름·별칭 일치), `records`/`Partner`.
- Produces:
  - `bids.candidates_for(notice, awards: list[Award]) -> list[dict]` — 금액 띠(추정가격 없으면 배정예산, 둘 다 없으면 띠 없음) 안의 낙찰만, 업체(사업자번호, 없으면 이름)별 `{"name", "biz_no", "wins", "last_title", "last_date", "last_amount"}`, 낙찰 수 많은 순 → 최근 순, 최대 30줄.
  - `bids.start_candidates(app, notice_id) -> str` — `"started" | "running" | "quota" | "no_key"`. 배경 스레드, 공고마다 하나만(모듈 수준 잠금 집합).
  - `POST /bids/{id}/candidates` (알림 `bid_cand_started`, `bid_cand_running`, `bid_cand_quota`, `bid_cand_no_key`), `GET /bids/{id}/candidates/status` (HTMX 조각, 기존 진행 조각 방식).
  - `POST /bids/{id}/partner` (만들기 폼: `_tok`, 칸 `biz_no`; 알림 `bid_partner_created` 또는 `bid_partner_exists`, 돌아갈 곳은 공고 상세).
- 한도: `MAX_CALLS_PER_SEARCH = 40`, `DAILY_CALL_LIMIT = 800`, `LOOKBACK_MONTHS = 12`, `PRICE_BAND = (1/3, 3)`.

- [ ] **Step 1: 실패하는 시험**
  - `test_candidates_grouped_and_banded`: 추정가격 30억 공고, 낙찰 5억·12억·50억·95억 → 12억·50억만, 같은 사업자번호 두 건이 `wins == 2`.
  - `test_start_twice_runs_once`: 첫 호출 `"started"`, 끝나기 전 둘째 `"running"`.
  - `test_partial_when_call_cap_hit`: 가짜 opener 로 40번에 멈추면 `candidates_partial` True, 화면에 "최근 3개월까지만 찾았어요"(그때 찾은 달 수).
  - `test_quota_blocks_search`: `calls_today` 가 800 이면 `"quota"`, 화면 알림 "오늘 조회 한도에 가까워 내일 다시 찾아 주세요".
  - `test_register_partner_once`: 같은 후보를 두 번(같은 `_tok`·새 `_tok` 둘 다) 등록 → 파트너사 1개; 메모에 "나라장터 낙찰 2건", 사업자번호, 공고명, 날짜.
  - `test_register_matches_existing_alias`: 별칭이 업체명인 파트너사가 있으면 새로 만들지 않고 `bid_partner_exists`, 상세의 후보 줄에 "이미 등록됨" 링크.
  - `test_candidates_survive_reload`: 찾은 결과가 저장되어 다시 열면 바로 보이고 "다시 찾기" 버튼.
- [ ] **Step 2:** 실행 → 실패.
- [ ] **Step 3:** 구현. 스레드는 자기 세션(`app.state.session_factory`)을 쓰고 모든 예외를 잡아 공고의 상태 칸에 사람이 읽는 글로 남긴다. 낙찰 호출의 검색어는 공고의 `keyword`, 종류는 공고의 `kind`.
- [ ] **Step 4:** `python -m pytest -q -W error tests/test_bids_candidates.py tests/test_bids_pages.py tests/test_ux_notices.py tests/test_partners*.py` 통과.
- [ ] **Step 5:** 커밋 `입찰 공고: 파트너 후보 찾기와 파트너사 등록`.

### Task 6: 관리 설정·지금 확인·문서

**Files:**
- Create: `app/templates/admin/bids.html`
- Modify: `app/routers/admin.py` 또는 `app/routers/bids.py`(`GET /admin/bids`, `POST /admin/bids`, `POST /admin/bids/refresh`), `app/ontology.py`(`ADMIN_FEATURE_PAGES["admin/bids"] = "bids"` — 관리 메뉴가 아니라 입찰 공고 화면에서 들어간다), `app/templates/bids/list.html`(관리자에게 "설정" 링크), `tests/test_ux_notices.py`, `docs/운영가이드.md`, `docs/화면구성도.md`, `app/templates/help.html`, `docs/rules/대상과-데이터.md`(입찰 공고 묶음 한 단락), `solbox/CLAUDE.md` 의 폴더 줄(`g2b.py`·`bids.py` 한 줄)
- Test: `tests/test_bids_admin.py`

**Interfaces:**
- Consumes: `get_config`/`save_config`, `scheduler.refresh_now`… (Task 3 `bids.refresh_now`).
- Produces: 설정 폼 칸 `key`(비우면 그대로 둠, `clear_key=1` 이면 지움), `keywords`(쉼표), `min_eok`(1~100000 정수), `kinds`(체크). 알림 `saved`, `bid_refresh_started`, `bid_refresh_running`.

- [ ] **Step 1: 실패하는 시험**
  - `test_admin_only`: 일반 사용자 403.
  - `test_key_shown_masked_and_kept_when_blank`: 키 저장 뒤 화면에 끝 4자만 있고 전체 키는 없다; 키 칸을 비우고 저장하면 그대로.
  - `test_validation`: 검색어가 비면 400 과 "검색어를 하나 이상 넣어 주세요"; 금액이 숫자가 아니면 400; 종류가 하나도 없으면 400.
  - `test_refresh_now_starts_once`.
  - `test_key_never_in_logs`: 오류 경로에서 `caplog` 에 키 글자가 없다.
- [ ] **Step 2:** 실행 → 실패.
- [ ] **Step 3:** 구현과 문서. 운영가이드에는: 공공데이터포털 두 서비스 활용 신청 → 키 넣기 → "지금 확인" → "마지막 확인 실패" 글 읽는 법(키 틀림·한도·연결 실패), 회사 프록시 때문에 연결 실패면 `HTTPS_PROXY` 환경 변수로 서버를 시작하는 법.
- [ ] **Step 4:** 전체 시험 `python -m pytest -q -W error -n auto` 통과.
- [ ] **Step 5:** 커밋 `입찰 공고: 관리 설정과 문서`.

### 끝난 뒤

- 새 검토자 한 명이 브랜치 전체를 본다(보안: 키 노출·외부 호출 시간 제한·스레드 예외).
- 사용자에게: 새 표 3개(DB 변경), 인증키 신청·넣는 법, 실제 응답 칸 이름은 키를 넣은 뒤 "지금 확인"으로 맞춰야 한다는 점.
