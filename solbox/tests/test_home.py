import re
from datetime import date, datetime, timedelta

from app.labels import ERROR_KINDS
from app.models import AIJob, Activity, Customer, Solution
from app.routers.home import upcoming_follow_ups
from tests.conftest import fu_rows


def test_upcoming_follow_ups_window(db):
    today = date(2026, 11, 18)
    a = Activity(raw_text="x", title="회의", date=today, follow_ups=fu_rows(
        ("지난 일", "", "2026-11-10", False), ("곧", "김", "2026-11-25", False), ("먼 일", "", "2026-12-20", False),
        ("끝난 일", "", "2026-11-19", True), ("기한 없음", "", "", False)))
    db.add(a); db.commit()
    items = upcoming_follow_ups(db, today)
    assert [(i["task"], i["overdue"], i["index"]) for i in items] == [("지난 일", True, 0), ("곧", False, 1)]
    assert items[1]["due"] == date(2026, 11, 25) and items[1]["owner"] == "김" and items[1]["activity"].id == a.id
    assert items[1]["id"] == a.follow_ups[1].id


def test_home_shows_stage_counts_and_recent(user_client, db):
    db.add_all([Solution(name="가", stage="boxed"), Solution(name="나", stage="boxed"), Solution(name="다", stage="hold")])
    db.add(Activity(raw_text="x", title="지난주 회의록", date=date(2026, 11, 10)))
    db.commit()
    page = user_client.get("/").text
    assert "지난주 회의록" in page
    assert 'href="/solutions?stage=boxed"' in page and 'href="/solutions?stage=intake"' in page
    for code, name in (("boxed", "제안 준비됨"), ("intake", "아이템 접수"), ("hold", "보류")):
        assert name in page
    cell = lambda code: re.search(rf'<a[^>]*href="/solutions\?stage={code}"[^>]*>.*?</a>', page, re.S).group(0)
    assert "<b>2</b>" in cell("boxed") and "<b>0</b>" in cell("intake") and "<b>1</b>" in cell("hold")  # 흐름 띠의 칸(보류는 띠 옆 링크)


def test_home_recent_activities_limited_to_eight_newest(user_client, db):
    for i in range(12):
        db.add(Activity(raw_text="x", title=f"기록{i:02d}", date=date(2026, 1, 1) + timedelta(days=i)))
    db.commit()
    page = user_client.get("/").text
    assert "기록11" in page and "기록04" in page and "기록03" not in page  # 여덟 건만, 나머지는 "모두 보기"


def test_home_follow_up_has_toggle_and_overdue_mark(user_client, db):
    a = Activity(raw_text="x", title="회의", date=date.today(), follow_ups=fu_rows(
        ("견적 보내기", "박과장", (date.today() - timedelta(days=2)).isoformat(), False)))
    db.add(a); db.commit()
    page = user_client.get("/?opp=all").text
    assert "견적 보내기" in page and "담당 박과장" in page and "2일 지남" in page and 'class="todo-due late"' in page  # 상대 기한(나쁜 색)
    assert f'action="/follow-ups/{a.follow_ups[0].id}/toggle"' in page


def test_home_shows_ai_problem_banner(user_client, db):
    db.add(AIJob(kind="x", status="failed", error_kind="auth", input={}, finished_at=datetime.now())); db.commit()
    assert ERROR_KINDS["auth"] in user_client.get("/").text


def test_home_no_banner_when_latest_job_ok_or_other_error(user_client, db):
    now = datetime.now()
    db.add(AIJob(kind="x", status="failed", error_kind="auth", input={}, finished_at=now - timedelta(hours=1)))
    db.add(AIJob(kind="x", status="done", input={}, finished_at=now))
    db.commit()
    assert ERROR_KINDS["auth"] not in user_client.get("/").text
    db.add(AIJob(kind="x", status="failed", error_kind="bad_output", input={}, finished_at=now + timedelta(hours=1)))
    db.commit()
    assert ERROR_KINDS["bad_output"] not in user_client.get("/").text


def test_home_requires_login(client):
    r = client.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_admin_menu_links(admin_client, user_client):
    page = admin_client.get("/").text
    assert 'href="/admin/jobs"' in page and 'href="/admin/users"' in page
    assert 'href="/admin/jobs"' not in user_client.get("/").text


def test_home_latest_research(user_client, db, settings):
    from app.models import ResearchRun
    from app.routers.home import latest_research
    from tests.conftest import finished_run

    assert latest_research(db) is None
    db.add(Customer(name="첫 고객")); db.commit()  # 막 설치한 서버의 시작 카드가 아닌 홈
    assert 'id="h-res"' not in user_client.get("/").text  # 빈 카드도 안내 글도 두지 않는다 (2027-01-01)
    db.add(ResearchRun(trigger="manual", status="running")); db.commit()
    assert latest_research(db) is None  # 진행 중인 실행은 건너뛴다
    run = finished_run(db, settings)
    data = latest_research(db)
    assert data["run"].id == run.id
    assert data["insights"] == ["설비 운영 고객에 제안 기회"]
    assert [s["title"] for s in data["suggestions"]] == ["수요반응(DR) 솔루션 발굴", "AI 공조를 병원 고객에 우선 제안"]
    page = user_client.get("/").text
    assert "최신 리서치" in page and "설비 운영 고객에 제안 기회" in page and "수요반응(DR) 솔루션 발굴" in page
    assert f'href="/research/runs/{run.id}"' in page


def test_latest_research_caps(db, settings):
    from app.models import ResearchReport, ResearchRun
    from app.routers.home import latest_research

    run = ResearchRun(trigger="manual", status="done", finished_at=datetime.now())
    db.add(run); db.flush()
    db.add(ResearchReport(run_id=run.id, kind="area", area="tech", status="done", insights=[f"시사점{i}" for i in range(4)]))
    db.add(ResearchReport(run_id=run.id, kind="area", area="market", status="done", insights=[f"시장{i}" for i in range(4)]))
    db.add(ResearchReport(run_id=run.id, kind="suggest", status="done", suggestions=[
        {"kind": "new", "title": f"제안{i}", "detail": "", "reason": "", "solution_ids": [], "sources": []} for i in range(5)]))
    db.commit()
    data = latest_research(db)
    assert len(data["insights"]) == 5 and len(data["suggestions"]) == 3


def test_home_section_order_and_trimmed_research(user_client, db):
    from app.models import ResearchReport, ResearchRun

    run = ResearchRun(trigger="manual", status="done", finished_at=datetime.now())
    db.add_all([run, Customer(name="첫 고객")]); db.flush()
    db.add(ResearchReport(run_id=run.id, kind="area", area="tech", status="done", insights=[f"시사점{i}" for i in range(4)]))
    db.add(ResearchReport(run_id=run.id, kind="suggest", status="done", suggestions=[
        {"kind": "new", "title": f"제안{i}", "detail": "", "reason": "", "solution_ids": [], "sources": []} for i in range(5)]))
    db.commit()
    page = user_client.get("/").text
    # UX 개선(2026-11-26): 맨 위 "내 할 일" 띠 → 두 열(왼쪽: 후속 조치·최근 활동, 오른쪽: 올리기·영업기회·제안 건) → 최신 리서치 → 맨 아래 발굴 흐름
    # 올리기 카드(h-up)는 확인 대기·정리 중 묶음이 있을 때만 (UX 2순위 2026-11-27): test_home_upload_card_only_when_bundles_wait
    # UX 2026-12-02 (오늘 할 일 중심): 후속 조치·챙길 영업기회가 위, 나머지(최근 활동·영업기회 단계·제안 건·리서치·발굴 흐름)는 "그 밖의 현황" 접힘 안
    # 재비평 F2: 영업기회 단계(파이프라인)는 접지 않고 위쪽 옆 칸
    # 직관성 개선 2027-01-01: 성과 한 줄 → 오늘 할 일(챙길 영업기회 카드 h-stale 을 합침) → 이어서 하기(있을 때만) → 접힌 그 밖의 현황(영업기회 단계가 맨 위)
    # 새 모양 2027-01-01: 지금 할 일 하나 → 그다음 할 일(있을 때만) | 올해 수주·진행 중 → 접힌 그 밖의 현황
    assert 'id="h-stale"' not in page and 'id="h-cont"' not in page and 'id="h-fu"' not in page
    heads = [page.index(h) for h in ('id="do-now"', 'id="h-won"', 'id="h-open"', 'class="home-more"', 'id="h-opp"', 'id="h-act"', 'id="h-prop"', 'id="h-res"', 'id="h-flow"')]
    assert heads == sorted(heads)
    assert "시사점1" in page and "시사점2" not in page
    assert "제안1" in page and "제안2" not in page


def test_home_follow_up_row_has_check_button_and_no_bullets(user_client, db):
    a = Activity(raw_text="x", title="회의", date=date.today(), follow_ups=fu_rows(
        ("자료 보내기", "김", (date.today() + timedelta(days=1)).isoformat(), False)))
    db.add(a); db.commit()
    page = user_client.get("/?opp=all").text
    assert f'action="/follow-ups/{a.follow_ups[0].id}/toggle"' in page
    assert 'aria-label="끝냈어요: 자료 보내기"' in page
    assert 'class="fu-list todo-list"' in page and 'class="followups"' not in page


def _bundle(db, user, status, note=""):
    from app.models import Intake
    it = Intake(note=note, status=status, created_by_id=user.id)
    db.add(it); db.commit()
    return it


def test_home_upload_card_only_when_bundles_wait(user_client, db):
    """UX 2순위(2026-11-27): 할 일이 없는 홈의 주 버튼은 "활동 기록 쓰기", 올리기는 보조 버튼 하나.
    올린 파일은 확인 대기·정리 중 묶음이 있을 때만 "만들던 것"에 보인다 (예전 올리기 카드 h-up 을 합침, 2027-01-01)."""
    from sqlalchemy import select

    from app.models import User

    db.add(Customer(name="첫 고객"))  # 막 설치한 서버의 시작 카드가 아닌 홈
    db.scalars(select(User).where(User.username == "kim")).one().guide_closed_at = datetime.now()  # 처음 안내도 닫은 사람
    db.commit()
    page = user_client.get("/").text
    assert 'action="/intake"' not in page and 'id="h-cont"' not in page
    head = page.split('id="do-now"')[1].split("</section>")[0]
    assert "/intake/new" not in head, "올리기는 위쪽 줄·사이드 줄·메뉴 펼침에 있다 (2026-11-27 메뉴 개편)"
    assert 'class="button primary" href="/activities/new" aria-keyshortcuts="w" title="단축키 w">활동 기록 쓰기</a>' in head and head.count("primary") == 1
    kim = db.scalars(select(User).where(User.username == "kim")).one()
    one = _bundle(db, kim, "ready", note="한빛 자료")
    card = user_client.get("/").text.split('id="h-cont"')[1].split("</section>")[0]
    assert "AI 초안" in card and "한빛 자료" in card and card.count(f'href="/intake/{one.id}"') == 2 and ">확인하기</a>" in card
    _bundle(db, kim, "ready")
    card = user_client.get("/").text.split('id="h-cont"')[1].split("</section>")[0]
    assert "올린 파일 2건" in card and 'href="/intake"' in card


def test_intake_summary_counts_only_own_bundles(db):
    from app.routers.home import intake_summary
    from tests.conftest import make_user
    kim, lee = make_user(db, "kim2"), make_user(db, "lee2")
    mine = [_bundle(db, kim, "ready", f"내것{i}") for i in range(7)]
    _bundle(db, kim, "analyzing"); _bundle(db, kim, "applied"); _bundle(db, kim, "failed")
    _bundle(db, lee, "ready", "남의것"); _bundle(db, lee, "analyzing")
    s = intake_summary(db, kim)
    assert s["ready_count"] == 7 and s["analyzing_count"] == 1
    assert [i.id for i in s["ready"]] == [i.id for i in reversed(mine)][:5]
    admin = make_user(db, "boss", role="admin")
    # 관리자도 내 묶음만 센다 (남의 묶음은 올리기 목록에서 본다)
    _bundle(db, admin, "ready", "관리자 것")
    a = intake_summary(db, admin)
    assert a["ready_count"] == 1 and a["analyzing_count"] == 0
    assert [i.note for i in a["ready"]] == ["관리자 것"]


def test_home_shows_pending_confirmation_links(user_client, db):
    from app.models import User
    kim = db.query(User).filter_by(username="kim").one()
    from tests.conftest import make_user
    other = make_user(db, "park")
    _bundle(db, kim, "analyzing")
    _bundle(db, other, "ready", "남의 묶음")
    db.add(Customer(name="첫 고객")); db.commit()  # 막 설치한 서버의 시작 카드가 아닌 홈
    page = user_client.get("/").text
    assert "올린 파일 1건" in page and "AI가 정리하고 있어요" in page and "남의 묶음" not in page
    mine = _bundle(db, kim, "ready", "내 묶음")
    page = user_client.get("/").text  # 확인할 것이 생기면 그것부터
    assert f'href="/intake/{mine.id}"' in page and "내 묶음" in page
    assert "남의 묶음" not in page


def test_home_hides_counts_when_nothing_pending(user_client):
    page = user_client.get("/").text
    assert "AI 초안" not in page and "정리하고 있어요" not in page


def test_admin_home_lists_only_own_bundles(admin_client, db):
    from tests.conftest import make_user
    _bundle(db, make_user(db, "park"), "ready", "남의 묶음")
    page = admin_client.get("/").text
    assert "AI 초안" not in page and "남의 묶음" not in page


# UX 2026-12-02: 홈 "오늘 할 일" 중심 — 기한 지남은 카드 머리, 담당 빈 줄은 한 번에 내 할 일로, 영업기회 막대는 금액 기준
def test_home_overdue_badge_and_bulk_take(user_client, db):
    a = Activity(raw_text="x", title="회의", date=date.today(), follow_ups=fu_rows(
        ("자료 보내기", "", (date.today() - timedelta(days=1)).isoformat(), False),
        ("견적 보내기", "", (date.today() + timedelta(days=1)).isoformat(), False),
        ("현장 방문", "박과장", (date.today() + timedelta(days=2)).isoformat(), False)))
    db.add(a); db.commit()
    assert "건 모두 받기</button>" not in user_client.get("/?opp=all").text  # 한 번에 받기는 "내 할 일" 탭에서만 (2027-01-01)
    assert "기한이 지난 일 1건" in user_client.get("/?opp=all").text  # 모두 보기의 제목 밑 한 줄
    assert '<a href="/?rows=all">모두 보기 · 담당 없음 2</a>' in user_client.get("/").text  # 홈에서는 한 줄로 알리고
    page = user_client.get("/?rows=all").text  # 받기는 모두 보기의 "내 할 일"에서 (모양 규칙 4장 나, 2027-01-01)
    bulk = [f for f in page.split('action="/follow-ups/bulk"')[1:] if "건 모두 받기" in f.split("</form>")[0]][0].split("</form>")[0]  # 5차 F6: 담당 빈 줄·내 이름 줄을 한 띠로
    rows = page.split('aria-labelledby="h-take"')[1].split("</section>")[0]
    assert "2건" in bulk and bulk.count('name="ids"') == 2 and "자료 보내기" in rows and "견적 보내기" in rows and "현장 방문" not in rows
    ids = [fu.id for fu in a.follow_ups]
    r = user_client.post("/follow-ups/mine-all", data={"ids": ids}, headers={"referer": "http://testserver/"}, follow_redirects=False)
    assert r.status_code == 303 and "notice=fu_mine_n." in r.headers["location"] and r.headers["location"].startswith("/")
    db.expire_all()
    owners = {fu.task: (fu.owner, fu.owner_user_id is not None) for fu in a.follow_ups}
    assert owners["현장 방문"] == ("박과장", False), "담당 글이 있는 줄은 건드리지 않는다"
    assert owners["자료 보내기"][1] and owners["견적 보내기"][1]
    r = user_client.post("/follow-ups/mine-all", data={"ids": ids}, follow_redirects=False)
    assert "notice=fu_mine_none" in r.headers["location"]


def test_home_opportunity_bars_follow_amount(user_client, db):
    from app.models import Customer, Opportunity

    c = Customer(name="한빛")
    db.add_all([Opportunity(name="큰 건", customer=c, stage="discovery", amount=300_000_000),
                Opportunity(name="작은 건", customer=c, stage="proposing", amount=100_000_000)])
    db.commit()
    page = user_client.get("/").text
    assert 'width: 100%' in page.split('data-stage="discovery"')[1].split("</a>")[0]
    assert 'width: 33%' in page.split('data-stage="proposing"')[1].split("</a>")[0]
    assert "막대는 금액이에요" in page
