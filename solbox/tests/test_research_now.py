"""리서치 목록 맨 위의 "이번에 볼 조사" 하나 (모양 규칙 7-9 라, 2027-01-01): 가장 최근에 나왔고 내가 아직 열지 않은 것."""
import re
from datetime import datetime, timedelta

from app import research_view
from app.models import ResearchReport, ResearchRun
from app.research import FOLLOW_UP_KEY
from tests.conftest import make_user
from tests.test_team_visibility import _login


def _run(db, title, days=0, status="done", report="done", **kw):
    when = datetime.now() - timedelta(days=days)
    run = ResearchRun(trigger="manual", status=status, started_at=when, finished_at=None if status == "running" else when, **kw)
    db.add(run)
    db.flush()
    db.add(ResearchReport(run_id=run.id, kind="area", area="market", title="시장", status=report, insights=[title] if report == "done" else [], trends=[{"headline": "동향", "summary": "글"}]))
    db.commit()
    return run


def _now(client, url="/research"):
    page = client.get(url).text
    found = re.search(r'<section class="nextstep r-now".*?</section>', page, re.S)
    return " ".join(re.sub(r"<[^>]+>", " ", found.group(0)).split()) if found else ""


def test_newest_result_is_on_top_until_i_open_it(app, db):
    make_user(db, "kim")
    make_user(db, "lee")
    _run(db, "지난주 소식", days=7)
    new = _run(db, "주차장 태양광이 의무가 됐어요", days=1)
    kim, lee = _login(app, "kim"), _login(app, "lee")
    page = kim.get("/research").text
    assert _now(kim).startswith("어제 나왔어요 주차장 태양광이 의무가 됐어요 정기 조사 · 시장 1") and _now(kim).endswith("읽기")
    assert f'class="button primary" href="/research/runs/{new.id}"' in page and page.count('class="button primary"') == 1, "파란 버튼은 하나"
    assert kim.get(f"/research/runs/{new.id}").status_code == 200
    assert _now(kim) == "", "열고 나면 없어지고, 그 앞의 조사를 대신 올리지 않는다"
    assert "주차장 태양광이 의무가 됐어요" in kim.get("/research").text and 'class="button primary" href="/research/ask"' in kim.get("/research").text
    assert "주차장" in _now(lee), "읽음은 사람마다"


def test_opening_an_older_one_keeps_the_newest(app, db):
    make_user(db, "kim")
    old = _run(db, "지난주 소식", days=7)
    _run(db, "새 소식")
    kim = _login(app, "kim")
    kim.get(f"/research/runs/{old.id}")
    assert _now(kim).startswith("오늘 나왔어요 새 소식")


def test_a_later_result_comes_back_on_top(app, db):
    make_user(db, "kim")
    first = _run(db, "먼저 나온 소식", days=3)
    kim = _login(app, "kim")
    assert _now(kim).startswith("3일 전에 나왔어요")
    kim.get(f"/research/runs/{first.id}")
    _run(db, "나중에 나온 소식")
    assert "나중에 나온 소식" in _now(kim)
    kim.get(f"/research/runs/{first.id}")
    assert "나중에 나온 소식" in _now(kim), "옛 조사를 다시 열어도 그대로"


def test_nothing_to_read_draws_nothing(user_client, db):
    assert _now(user_client) == ""
    _run(db, "도는 중", status="running", report="pending")
    _run(db, "실패", status="failed", report="failed")
    assert _now(user_client) == ""
    _run(db, "오래된 소식", days=research_view.FRESH_DAYS + 1)
    assert _now(user_client) == ""
    _run(db, "두 주 된 소식", days=research_view.FRESH_DAYS)
    assert "두 주 된 소식" in _now(user_client)


def test_searching_shows_only_the_list(user_client, db):
    _run(db, "새 소식")
    for url in ("/research?q=새", "/research?kind=weekly", "/research?page=2"):
        assert _now(user_client, url) == "", url


def test_shared_computer_and_broken_marks(app, db):
    """같은 브라우저를 다른 사람이 쓰거나 표시가 깨졌으면 안 읽은 것으로 본다. 표시는 리서치 주소로만 간다."""
    kim, lee = make_user(db, "kim"), make_user(db, "lee")
    run = _run(db, "<b>새 소식</b>")
    client = _login(app, "kim")
    sent = client.get(f"/research/runs/{run.id}").headers["set-cookie"]
    assert f"research_read={kim.id}:" in sent and "Path=/research" in sent and "HttpOnly" in sent and "samesite=lax" in sent.lower()
    assert _now(client) == "" and "<b>새 소식</b>" not in client.get("/research").text
    for mark in (f"{lee.id}:{datetime.now().isoformat()}", f"{kim.id}:내일", "x", f"{kim.id}:2026-01-01T00:00:00+09:00"):
        client.cookies.clear()
        client = _login(app, "kim")
        assert "새 소식" in _now_with(client, mark), mark


def _now_with(client, mark):
    page = client.get("/research", headers={"cookie": "; ".join([*(f"{k}={v}" for k, v in client.cookies.items()), f"research_read={mark}"]).encode()}).text
    return page if 'id="research-now"' in page else ""


def test_it_needs_a_login(client, db):
    assert client.get("/research", follow_redirects=False).status_code in (302, 303)


def test_a_follow_up_is_not_lifted_by_itself(app, db):
    """이어서 물은 것은 원래 조사 화면에 붙으므로 따로 올리지 않는다."""
    kim = make_user(db, "kim")
    root = ResearchRun(trigger="question", status="done", requester_id=kim.id, started_at=datetime.now() - timedelta(days=2), finished_at=datetime.now() - timedelta(days=2))
    db.add(root)
    db.flush()
    first = ResearchReport(run_id=root.id, kind="question", area="", title="전력 요금", status="done", request={"topic": "전력 요금", "questions": ["얼마인가"]}, answers=[])
    db.add(first)
    db.flush()
    more = ResearchRun(trigger="question", status="done", requester_id=kim.id, started_at=datetime.now(), finished_at=datetime.now())
    db.add(more)
    db.flush()
    db.add(ResearchReport(run_id=more.id, kind="question", area="", title="이어서", status="done", request={"topic": "이어서 물은 것", "questions": ["더"], FOLLOW_UP_KEY: first.id}, answers=[]))
    db.commit()
    client = _login(app, "kim")
    assert _now(client).startswith("2일 전에 나왔어요 전력 요금")
