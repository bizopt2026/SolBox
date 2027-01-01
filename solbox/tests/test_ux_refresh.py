"""UX 개선 (2026-11-26): 홈 "내 할 일", AI 제안함, 관리 메뉴 접기, 목록 걸러 보기, 빈 요약 띠 등."""
import re
from datetime import date, timedelta

from sqlalchemy import select

from app import cowork, guards
from app.models import AIMessage, AIThread, Customer, Initiative, Opportunity, OpportunityInsight, User
from tests.conftest import nloc


def _kim(db):
    return db.scalars(select(User).where(User.username == "kim")).one()


def test_home_work_strip_counts(user_client, db):
    kim = _kim(db)
    db.add_all([Initiative(title="내 과제", owner_user_id=kim.id, due=date.today() - timedelta(days=1)), Initiative(title="남의 과제"), Customer(name="첫 고객")])
    db.commit()
    page = user_client.get("/").text
    strip = page.split('aria-label="그 밖에 챙길 것"')[1].split("</nav>")[0]
    cell = strip.split('data-work="initiative"')[1].split("</a>")[0]
    assert "<b>1</b>" in cell and "기한 지남 1" in cell
    assert 'href="/initiatives?who=mine"' in strip
    assert 'data-work="ai"' not in strip, "0 인 칸은 그리지 않는다 (UX 2026-12-02)"


def _world(db):
    c = Customer(name="한빛")
    o = Opportunity(name="한빛 ESS", customer=c)
    item = Initiative(title="실증 추진")
    db.add_all([c, o, item])
    db.commit()
    db.add(OpportunityInsight(opportunity_id=o.id, briefing={}, basis={}, suggestions=[
        {"id": 1, "kind": "field", "field": "next_step", "item": None, "value": "견적 보내기", "due": None, "evidence": "e", "activity_id": None,
         "verified": True, "state": "pending", "decided_by": None, "decided_at": None}]))
    t = AIThread(target_type="initiative", target_id=item.id, title="대화")
    db.add(t)
    db.flush()
    m = AIMessage(thread_id=t.id, role="assistant", content="a",
                  suggestions=cowork.clean_suggestions([{"kind": "status", "value": "doing", "evidence": ""}], "initiative", "", "", guards.rev_of(item), item))
    db.add(m)
    db.commit()
    return o, item, t, m


def test_inbox_lists_both_sources_and_returns_after_decisions(user_client, db):
    o, item, t, m = _world(db)
    page = user_client.get("/ai/inbox").text
    assert "다음 할 일: 견적 보내기" in page and "상태: 진행 중" in page and "실증 추진" in page and "한빛 ESS" in page
    home = user_client.get("/").text
    assert "<b>2</b>" in home.split('data-work="ai"')[1].split("</a>")[0]
    r = user_client.post(f"/cowork/threads/{t.id}/messages/{m.id}/suggestions/1/apply", data={"back": "/ai/inbox"}, follow_redirects=False)
    assert nloc(r).startswith("/ai/inbox") and "cowork_applied" in nloc(r)
    ins = db.scalars(select(OpportunityInsight)).one()
    r = user_client.post(f"/opportunities/{o.id}/ai/{ins.id}/1/dismiss", data={"back": "/ai/inbox"}, follow_redirects=False)
    assert nloc(r).startswith("/ai/inbox")
    r = user_client.post(f"/opportunities/{o.id}/ai/{ins.id}/1/dismiss", data={"back": "https://evil.example/"}, follow_redirects=False)
    assert nloc(r).startswith(f"/opportunities/{o.id}")
    assert "반영을 기다리는 AI 제안이 없어요" in user_client.get("/ai/inbox").text


def test_admin_menu_folded_unless_on_admin_page(admin_client):
    home = admin_client.get("/").text
    fold = home.split('data-group="admin"')[1].split("</nav>")[0]  # 사업기획도 접힌다 (재비평 F8)
    assert "<details " in fold and " open" not in fold.split(">")[0] and "/admin/users" in fold
    users = admin_client.get("/admin/users").text
    assert "<details open>" in users.split('data-group="admin"')[1].split("</nav>")[0]


def test_opportunity_list_filters_live_in_one_disclosure(user_client, db):
    c = Customer(name="한빛")
    db.add_all([c, Opportunity(name="건", customer=c)])  # 빈 목록에는 도구줄이 없다 (6차 F14)
    db.commit()
    html = user_client.get("/opportunities").text
    more = html.split('<details class="tool-more"')[1].split("</details>")[0]
    assert "사업 방향과 다름" in more and "정렬" in more and "방향 밖" not in html
    # 자주 쓰는 것(내 담당·날짜 지남·할 일 없음)만 밖에, 나머지는 접은 칸 안에 (디자인팀 기준 5장, 2027-01-01)
    chips = html.split('class="tool-chips"')[1].split("</div>")[0]
    assert "내 담당" in chips and "할 일 없음" in chips and "할 일 없음" not in more
    opened = lambda url: "open" in user_client.get(url).text.split('<details class="tool-more"')[1].split(">")[0]  # noqa: E731
    assert opened("/opportunities?align=off") and opened("/opportunities?moved=week") and not opened("/opportunities")
    assert not opened("/opportunities?stale=1") and 'aria-current' in user_client.get("/opportunities?stale=1").text.split('class="tool-chips"')[1].split("</div>")[0]  # 밖에 있는 것은 그 자리에서 켜진 것이 보인다


def test_empty_progress_band_is_not_drawn(user_client, db):
    c = Customer(name="한빛")
    o = Opportunity(name="빈 건", customer=c)
    db.add_all([c, o])
    db.commit()
    page = user_client.get(f"/opportunities/{o.id}").text
    assert 'class="sumband-empty' not in page and 'class="sumband"' not in page  # 빈 칸 넷도, 비었다는 줄도 없다. 할 일은 띠가 말한다 (2027-01-01)
    o.amount = 100000000
    db.commit()
    page = user_client.get(f"/opportunities/{o.id}").text
    assert 'class="sumband"' not in page and "1억" in page.split('class="card key-info"')[1].split("</section>")[0]  # 값은 핵심 정보가 보인다 (새 모양 2027-01-01)


def test_job_tray_lists_my_recent_jobs_with_links(user_client, db):
    from app.models import AIJob

    kim = _kim(db)
    c = Customer(name="한빛")
    o = Opportunity(name="한빛 ESS", customer=c)
    db.add_all([c, o])
    db.commit()
    db.add_all([AIJob(kind="alignment_check", status="pending", requester_id=kim.id, input={"target_type": "opportunity", "target_id": o.id}),
                AIJob(kind="report_summary", status="done", requester_id=None, input={"report_id": 1})])
    db.commit()
    html = user_client.get("/").text
    tray = html.split('class="jobtray"')[1].split("</details>")[0]
    assert "사업 방향 정렬 점검" in tray and f'href="/opportunities/{o.id}?from=tray"' in tray and "진행 중 1개" in tray
    assert "업무 보고" not in tray  # 남이 시작한 작업은 없다


def test_ai_dock_groups_alignment_and_cowork(user_client, db):
    c = Customer(name="한빛")
    o = Opportunity(name="한빛 ESS", customer=c)
    db.add_all([c, o])
    db.commit()
    dock = user_client.get(f"/opportunities/{o.id}").text.split('class="ai-dock"')[1].split('class="card related')[0]
    assert 'id="alignment"' in dock and 'id="cowork"' in dock and 'href="/ai/inbox"' in dock


def test_search_quick_actions_and_ctrl_k(user_client):
    page = user_client.get("/search?q=과제").text
    quick = page.split('aria-label="바로 만들기"')[1].split("</nav>")[0]
    assert 'href="/initiatives/new"' in quick
    none = user_client.get("/search?q=zzzz").text  # 찾은 것이 없으면 그 이름으로 새로 만들기만 (UX 2026-12-02 F18)
    acts = none.split('aria-label="바로 만들기"')[1].split("</nav>")[0]
    assert "‘zzzz’ 새 고객" in acts and "활동 기록 쓰기" not in acts
    js = user_client.get("/static/app.js").text
    assert 'e.key === "k"' in js and "Control+K" in user_client.get("/").text


def test_mobile_tabbar_and_new_button_labels(user_client):
    html = user_client.get("/initiatives").text
    bar = html.split('class="tabbar"')[1].split("</nav>")[0]
    assert 'href="/activities/new"' in bar and 'href="/initiatives"' not in bar and 'href="/customers"' in bar  # 과제 → 고객 (UX 2026-12-02 F14)
    assert ">+ 과제 만들기</a>" in html and ">+ 영업기회 만들기</a>" in user_client.get("/opportunities").text
    css = user_client.get("/static/app.css").text
    assert ".tabbar { display: none; }" in css and "@media (max-width: 759px)" in css


def test_long_detail_pages_get_jump_nav_and_compact_empty_cards(user_client, db):
    c = Customer(name="빈 고객")
    db.add(c)
    db.commit()
    html = user_client.get(f"/customers/{c.id}").text
    # UX 2026-12-02 F8: 빈 카드는 한 장("아직 없는 것")에 줄마다 이름·0건·"+ …", 바로 가기는 내용 있는 카드가 넷 이상일 때만
    assert 'class="jumpnav"' not in html and 'id="rel-R27-opportunity"' in html
    empty = html.split('class="card empty-rels"')[1].split("</section>")[0]
    side_empty = html.split('<aside class="daside"', 1)[1].split('class="card empty-rels"')[1].split("</section>")[0]
    assert "+ 영업기회 만들기" in side_empty and "main-rel" not in html  # 영업기회는 옆 칸의 빈 카드 묶음 (4차 개선)
