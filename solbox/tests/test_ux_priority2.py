"""UX 2순위 (2026-11-27): 화면마다 주 동작 하나와 정보 우선순위.

홈의 주 버튼·올리기 카드는 tests/test_home.py, 목록 머리 버튼은 tests/test_intake_pages.py 가 본다.
여기서는 ① 홈 "내 할 일" 0 칸 숨기기 ② 활동 기록 목록 "연결" 칸의 고객 이름 ③ 영업기회 목록의 진행 중 먼저·합계 한 줄
④ 상세 화면 옆 칸에서 "연결된 것" 이 AI 칸보다 위.
"""
import re
from datetime import date

from sqlalchemy import event

from app.models import Activity, Customer, Opportunity, Partner, Solution


# ① 홈 0 칸 (UX 2026-12-02 F1: 0 인 칸은 그리지 않는다. 모두 0 이면 칩 줄 자체가 없다)
def test_home_zero_work_cells_are_hidden(user_client):
    page = user_client.get("/").text
    assert 'class="work-chips"' not in page and "work-cell" not in page


# ② 활동 기록 목록의 고객 이름
def test_activity_list_link_cell_names_customers(user_client, db):
    cs = [Customer(name=n) for n in ("한빛", "가람", "다솜")]
    s = Solution(name="AI 관제")
    a = Activity(kind="meeting", date=date.today(), title="세 고객 미팅", raw_text="x", customers=cs, solutions=[s])
    b = Activity(kind="call", date=date.today(), title="연결 없는 통화", raw_text="y")
    db.add_all([a, b])
    db.commit()
    page = user_client.get("/activities").text
    row = page.split('class="row-title">세 고객 미팅</a>')[1].split("</tr>")[0]
    cell = row.split("</td>")[-3]  # 끝에서 둘째 칸이 "연결" (마지막은 일자)
    assert f'<a href="/customers/{cs[1].id}">가람</a>, <a href="/customers/{cs[2].id}">다솜</a> 외 1' in cell, "이름순 둘 + 외 n"
    assert "고객 3" not in cell and "솔루션 1" in cell
    meta = row.split('class="row-meta"')[1].split("</div>")[0]
    assert "가람, 다솜 외 1" in meta and "<a href=\"/customers" not in meta, "휴대폰 보조 줄은 글자만"
    empty = page.split('class="row-title">연결 없는 통화</a>')[1].split("</tr>")[0]
    assert 'aria-label="없음"' in empty


def test_activity_list_customer_names_take_one_query(user_client, db, app):
    def count_for(n):
        db.add_all([Activity(kind="meeting", date=date.today(), title=f"미팅{n}-{i}", raw_text="x", customers=[Customer(name=f"고객{n}-{i}")]) for i in range(n)])
        db.commit()
        seen = []
        engine = db.get_bind()

        def before(conn, cursor, statement, *a):
            seen.append(statement)

        event.listen(engine, "before_cursor_execute", before)
        try:
            assert user_client.get("/activities").status_code == 200
        finally:
            event.remove(engine, "before_cursor_execute", before)
        return len(seen)

    assert count_for(2) == count_for(6), "고객 이름은 쪽 단위 질의 하나 (줄 수와 무관)"


# ③ 영업기회 목록
def test_opportunity_list_puts_open_deals_first_and_sums_them(user_client, db):
    c = Customer(name="한빛")
    db.add(c)
    db.flush()
    won = Opportunity(name="수주 건", customer=c, stage="won", amount=900_000_000)
    hold = Opportunity(name="보류 건", customer=c, stage="hold")
    a = Opportunity(name="발굴 건", customer=c, stage="discovery", amount=300_000_000)
    b = Opportunity(name="협상 건", customer=c, stage="negotiating")
    db.add_all([won, a, b, hold])
    db.commit()
    db.add(Opportunity(name="실패 건", customer=c, stage="lost", amount=5))  # 가장 최근 수정이지만 닫힌 건
    db.commit()
    page = user_client.get("/opportunities").text
    order = [page.index(f'title="{n}">{n}</a>') for n in ("협상 건", "발굴 건", "실패 건", "보류 건", "수주 건")]
    assert order == sorted(order), "진행 중이 위, 그 안에서는 최근 수정순"
    cells = page.split('class="count-pick')[1].split("</nav>")[0].split("</a>")
    assert "전체" in cells[0] and "<b>5건</b>" in cells[0] and "진행 중 3억" in cells[0] and "금액 없는 1건 빼고" in cells[0]
    assert [re.search(r'cp-name">([^<]+)', c)[1] for c in cells[:-1]] == ["전체", "발굴", "협상", "수주"] and "9억" in cells[3]  # 0건 단계는 숨기고, 실패·보류는 조건 고르기 안
    more = page.split('class="tool-more-body"')[1].split("</details>")[0]
    assert "stage=lost" in more and "stage=hold" in more
    by_name = user_client.get("/opportunities?sort=name").text
    assert by_name.index('">보류 건</a>') < by_name.index('">협상 건</a>'), "다른 정렬은 그대로"
    won_page = user_client.get("/opportunities?stage=won").text
    assert re.search(r'aria-current="page"><span class="cp-name">수주</span>', won_page) and ">발굴 건</a>" not in won_page


# ④ 상세 옆 칸 순서
def _aside(html):
    return html.split('<aside class="daside"')[1].split("</aside>")[0]


def test_related_card_comes_before_ai_dock(user_client, db):
    c = Customer(name="한빛")
    p = Partner(name="딥비전")
    s = Solution(name="AI 관제", partner=p)
    o = Opportunity(name="한빛 관제", customer=c)
    db.add_all([c, p, s, o, Activity(kind="meeting", date=date.today(), title="미팅", raw_text="x", customers=[c], solutions=[s], opportunities=[o])])
    db.commit()
    for url in (f"/opportunities/{o.id}", f"/partners/{p.id}"):  # 영업기회와 파트너의 AI 칸은 접힌 "더 보기" 안이고, 옆 칸에는 연결된 것이 있다 (2027-01-01)
        html = user_client.get(url).text
        assert 'class="ai-dock"' in html.split('id="more"')[1].split('<aside class="daside"')[0] and ("이어진 것" if "/opportunities/" in url else "연결된 것") in _aside(html) and 'class="ai-dock"' not in _aside(html), url
    for url in (f"/solutions/{s.id}",):
        aside = _aside(user_client.get(url).text)
        assert 'class="ai-dock"' in aside, url
        rel = aside.find('class="card rel-card') if 'class="card rel-card' in aside else aside.find("연결된 것")
        assert 0 <= rel < aside.index('class="ai-dock"'), url


# ⑤ 활동 기록 상세 (UX 다듬기 2026-11-27): 제목 밑 한 줄과 겹치는 "기본 정보" 카드 없음, 다음 동작 하나
def test_activity_detail_drops_duplicate_card_and_offers_next_step(user_client, db):
    from app.models import Contact, CustomerNeed

    c = Customer(name="한빛")
    o = Opportunity(name="한빛 관제", customer=c)
    db.add_all([c, o])
    db.flush()
    a = Activity(kind="meeting", date=date.today(), title="한빛 미팅", raw_text="x", customers=[c])
    db.add(a)
    db.commit()
    page = user_client.get(f"/activities/{a.id}").text
    head = page.split('<header class="page-header')[1].split("</header>")[0]
    assert "한빛" in head and "고치기" in head and "primary" not in head, "주 버튼은 띠에만"
    assert "기본 정보" not in page

    linked = CustomerNeed(activity_id=a.id, position=0, customer_name="한빛", customer_id=c.id, content="이미 묶인 니즈", opportunity_id=o.id)
    nameless = CustomerNeed(activity_id=a.id, position=1, customer_name="모름", content="고객 없는 니즈")
    open_need = CustomerNeed(activity_id=a.id, position=2, customer_name="한빛", customer_id=c.id, content="새 니즈")
    hong = Contact(name="홍길동", title="부장", customer_id=c.id)
    db.add_all([hong, linked, nameless, open_need])
    db.flush()
    a.contacts = [hong]
    db.commit()
    page = user_client.get(f"/activities/{a.id}").text
    head = page.split('<section class="nextstep"')[1].split("</section>")[0]  # 제목 줄 밑 띠 (직관성 개선 2027-01-01)
    # UX 2026-12-02 F12: 그 고객에게 진행 중인 영업기회가 있으면 "붙이기"가 다음 동작 (2027-01-01: 한 번 눌러 저장, 새로 만들기는 띠의 보조 버튼)
    assert f'action="/activities/{a.id}/attach"' in head and ">붙이기</button>" in head
    assert f'/opportunities/new?customer_id={c.id}&amp;need_id={open_need.id}' in head and "need-new" not in page
    form = user_client.get(f"/opportunities/{o.id}/edit?need_id={open_need.id}").text
    assert re.search(rf'value="{open_need.id}"[^>]*checked', form), "수정 화면의 미리 체크는 그대로"
    key = page.split('id="h-key"')[1].split("</section>")[0]  # 고객·날짜·만난 사람은 오른쪽 핵심 정보에 한 줄씩 (새 모양 2027-01-01)
    assert f'<a href="/contacts/{hong.id}">홍길동</a>' in key and f'<a href="/customers/{c.id}">한빛</a>' in key


def test_ai_dock_summary_says_ai(user_client, db):
    """옆 칸 AI 칸의 접기 이름은 "AI" (대화 카드 제목 "AI 대화"와 겹치지 않고, 과제의 정렬만 있는 칸에도 맞게)."""
    from app.models import BM, Initiative

    p = Partner(name="딥비전")
    s = Solution(name="AI 관제", partner=p)
    o = Opportunity(name="한빛 관제", customer=Customer(name="한빛"))
    from app import ontology

    b = BM(name="새 사업", kind=ontology.BM_KIND_NEW)
    i = Initiative(title="실증")
    db.add_all([p, s, o, b, i])
    db.commit()
    urls = [f"/solutions/{s.id}", f"/partners/{p.id}", f"/opportunities/{o.id}", f"/initiatives/{i.id}", f"/bms/{b.id}"]
    for url in urls:
        html = user_client.get(url).text
        assert 'class="ai-dock"' in html, url
        summ = html.split('class="ai-dock-sum')[1].split("</summary>")[0]
        assert ">AI<" in summ or ">AI " in summ, url
        assert "AI 대화" not in summ, url
