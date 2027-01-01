"""입력과 만들기 화면 쉽게 (2027-01-01, 디자인 규칙 7-4): 꼭 필요한 칸만 먼저 묻고, 아는 값은 글로 보이고, 나머지는 접힌 줄 하나에. 이름은 모두 지어낸 것이다."""
import html as html_lib
import re

import pytest
from sqlalchemy import select

from app.models import Contact, Customer, CustomerNeed, Initiative, Opportunity, Partner, Project, Solution
from tests.test_next_step_screens import _fields, _opp, world  # noqa: F401  (world 는 고정 장치)
from tests.test_new_look import APP_CSS

SHOWN = {  # 화면: (처음 보이는 칸, 글로 보이는 칸, 큰 버튼)
    "/opportunities/new": (["customer_id", "name"], ["owner_user_id"], "영업기회 만들기"),
    "/customers/new": (["name"], [], "고객 만들기"),
    "/partners/new": (["name"], [], "파트너 만들기"),
    "/solutions/new": (["name", "summary"], ["stage"], "솔루션 만들기"),
    "/needs/new": (["content", "customer_id"], [], "고객 니즈 만들기"),
    "/projects/new": (["name", "customer_id"], [], "프로젝트 만들기"),
    "/initiatives/new": (["title"], ["owner_user_id", "status"], "과제 만들기"),
    "/proposals/new": (["customer_id"], ["solution_id"], "제안 만들기"),
    "/research/ask": (["questions"], [], "질문 맡기기"),
    "/reports/new": (["unit"], ["day"], "업무 보고 만들기"),
}
BOX = r'<(?:input(?![^>]*type="hidden")|select|textarea)[^>]*\bname="(\w+)"'


def _form(page):
    return re.search(r'<form method="post"[^>]*class="form-page ask[^"]*".*?</form>', page, re.S).group(0)


def _shown(form):
    """접힌 곳과 감춘 줄을 뺀, 처음 보이는 칸의 이름 (같은 이름은 한 번)."""
    form = re.sub(r"<noscript>.*?</noscript>", "", form, flags=re.S)
    form = re.sub(r'<div class="[^"]*"[^>]*\bhidden>.*?</select>', "", form, flags=re.S)
    while True:
        cut = re.sub(r"<details(?![^>]*\bopen)[^>]*>(?:(?!<details).)*?</details>", "", form, flags=re.S)
        if cut == form:
            return list(dict.fromkeys(re.findall(BOX, form)))
        form = cut


def _known(form):
    """글로 보이는 줄: {칸 이름: 보이는 글}."""
    rows = re.findall(r'<details class="known" data-known>\s*<summary>.*?<span class="known-v">(.*?)</span>.*?</summary>(.*?)</details>', form, re.S)
    return {re.search(BOX, body).group(1): html_lib.unescape(text) for text, body in rows}


@pytest.mark.parametrize("url", sorted(SHOWN))
def test_only_what_is_needed_is_asked_first(world, worker_on, url):
    boxes, known, button = SHOWN[url]
    form = _form(world["me"].get(url).text)
    assert _shown(form) == boxes and sorted(_known(form)) == sorted(known)
    assert form.count('class="primary"') == 1 and f'class="primary">{button}</button>' in form and ">그만두기</a>" in form
    assert form.index('class="after-save"') < form.index('class="primary"')  # 저장 뒤 일어날 일을 버튼 바로 위에서
    assert ("나중에 채워도 돼요" in form) == (url != "/reports/new")
    if url != "/reports/new":
        assert '<span class="req">꼭 적기</span>' in form
    if not {"customer_id", "content"} & set(boxes):  # 고르는 칸과 여러 줄 칸은 서버가 묻는다
        assert "*" not in re.sub(r"<[^>]+>", "", form)


def test_what_is_known_is_said_not_asked(world, db):
    """열고 온 고객과 담당(나)은 글로 보이고, 칸은 그 줄 안에 있어 그대로 저장된다."""
    me, c = world["me"], world["customer"]
    form = _form(me.get(f"/opportunities/new?customer_id={c.id}").text)
    assert _shown(form) == ["name"] and _known(form) == {"customer_id": c.name, "owner_user_id": f"{world['hana'].name or world['hana'].username} (나)"}
    r = me.post("/opportunities", data={**_fields(form, "/opportunities"), "name": "주차장 그늘막"}, follow_redirects=False)
    o = db.scalars(select(Opportunity)).one()
    assert r.status_code == 303 and (o.customer_id, o.owner_user_id) == (c.id, world["hana"].id)
    assert _known(_form(me.get(f"/projects/new?customer_id={c.id}").text)) == {"customer_id": c.name}
    assert _known(_form(me.get(f"/needs/new?customer_id={c.id}").text))["customer_id"] == c.name
    assert _known(_form(me.get(f"/proposals/new?customer_id={c.id}&solution_id={world['solution'].id}").text)) == {"customer_id": c.name, "solution_id": world["solution"].name, "opportunity_id": "주차장 그늘막"}  # 진행 중인 영업기회가 하나면 미리 골라 둔다


def test_folded_values_are_sent_as_they_are(world, db):
    """접힌 칸에 적은 값은 접혀 있어도 저장된다."""
    me, p = world["me"], Partner(name="가나에너지")
    db.add(p)
    db.commit()
    f = _fields(me.get("/customers/new").text, "/customers")
    me.post("/customers", data={**f, "name": "새솔시", "industry": "공공", "memo": "첫 통화", "partner_id": str(p.id)})
    c = db.scalars(select(Customer).where(Customer.name == "새솔시")).one()
    assert (c.industry, c.memo, c.partner.id) == ("공공", "첫 통화", p.id)
    f = _fields(me.get(f"/solutions/new?partner_id={p.id}").text, "/solutions")
    me.post("/solutions", data={**f, "name": "그늘막", "tags": "주차장"})
    s = db.scalars(select(Solution).where(Solution.name == "그늘막")).one()
    assert (s.partner_id, s.tags, s.stage)[:2] == (p.id, "주차장") and s.stage


def test_edit_screens_show_every_box_and_keep_every_value(world, db):
    """고치기 화면은 접지 않는다. 연 그대로 저장하면 아무 값도 지워지지 않는다."""
    me, c = world["me"], world["customer"]
    pj = Project(name="공사", customer_id=c.id, period="3월까지", description="설명", memo="메모", status="진행")
    n = CustomerNeed(customer_id=c.id, content="그늘막", memo="급함")
    pt = Partner(name="가나에너지", description="소개", memo="메모", contact="02-000-0000")
    db.add_all([pj, n, pt])
    c.industry, c.memo = "공공", "메모"
    db.commit()
    for url, row, names in ((f"/customers/{c.id}", c, ("name", "industry", "memo", "contact")), (f"/projects/{pj.id}", pj, ("name", "period", "description", "memo", "status", "customer_id")),
                            (f"/needs/{n.id}", n, ("content", "memo", "customer_id", "status")), (f"/partners/{pt.id}", pt, ("name", "description", "memo", "contact"))):
        page = me.get(f"{url}/edit").text
        assert 'id="more"' not in page and "data-known" not in page, url
        before = {k: getattr(row, k) for k in names}
        assert me.post(url, data=_fields(page, url), follow_redirects=False).status_code == 303, url
        db.refresh(row)
        assert {k: getattr(row, k) for k in names} == before, url


def test_an_error_in_a_folded_box_opens_it_and_says_so(world):
    me = world["me"]
    f = _fields(me.get("/initiatives/new").text, "/initiatives")
    r = me.post("/initiatives", data={**f, "title": "표준 제안서", "due": "언젠가"})
    assert r.status_code == 400 and '<details class="formsec form-more" id="more" open>' in r.text and "고칠 칸 1곳" in r.text and 'id="e-due"' in r.text
    r = me.post("/initiatives", data={**f, "title": "", "due": "2027-05-01"})  # 보이는 칸의 오류면 접힌 채로 채운 칸을 말한다
    assert r.status_code == 400 and 'id="more" open' not in r.text and "채운 칸 1개: 기한 2027-05-01" in r.text and "고칠 칸" not in r.text
    r = me.post("/initiatives", data={**f, "title": "가", "owner_user_id": "999999"})  # 글로 보이던 줄에서 나도 칸이 보인다
    assert r.status_code == 400 and 'id="e-owner_user_id"' in r.text and "owner_user_id" not in _known(_form(r.text))


def test_first_question_becomes_the_topic(world, worker_on, monkeypatch):
    """주제를 비우면 첫 질문이 주제다. 적은 주제는 그대로 쓴다."""
    from app.routers import research

    asked = []

    def start(db, uid, topic, questions, due, **kw):
        asked.append(topic)
        raise research.QuestionProblem("질문은 2글자 이상 적어 주세요.")

    monkeypatch.setattr(research, "start_question", start)
    me = world["me"]
    f = _fields(me.get("/research/ask").text, "/research/ask")
    for topic, questions in (("", "\n주차장 태양광 지원 사업은?\n둘째 질문"), ("내 주제", "질문 하나"), ("", "가" * 300)):
        me.post("/research/ask", data={**f, "topic": topic, "questions": questions})
    assert asked == ["주차장 태양광 지원 사업은?", "내 주제", "가" * 100]


def test_a_blank_topic_comes_back_blank_when_the_question_is_refused(world, worker_on):
    me = world["me"]
    f = _fields(me.get("/research/ask").text, "/research/ask")
    r = me.post("/research/ask", data={**f, "topic": "", "questions": "주차장 태양광 지원 사업은?", "due": "언젠가"})
    assert r.status_code == 400 and _fields(r.text, "/research/ask")["topic"] == [""] and "주차장 태양광 지원 사업은?" in r.text and 'id="e-due"' in r.text


@pytest.mark.parametrize("topic, questions", [("", ""), ("", " \n "), ("내 주제", ""), ("", "가")])
def test_an_empty_question_is_asked_for_by_name(world, worker_on, topic, questions):
    me = world["me"]
    r = me.post("/research/ask", data={**_fields(me.get("/research/ask").text, "/research/ask"), "topic": topic, "questions": questions})
    assert r.status_code == 400 and f'id="e-questions">{"질문은 2글자 이상" if questions == "가" else "질문을"} 적어 주세요.' in r.text and "topic)" not in r.text
    assert _fields(r.text, "/research/ask")["topic"] == [topic]


def test_contact_and_need_boxes_stay_after_loading(world, db):
    """니즈와 담당자를 불러온 뒤에는 접힌 줄이 펴져 있고, 적은 이름은 그대로다."""
    c = world["customer"]
    db.add(Contact(customer_id=c.id, name="홍길동"))
    db.commit()
    me = world["me"]
    f = _fields(me.get(f"/opportunities/new?customer_id={c.id}").text, "/opportunities")
    r = me.post("/opportunities", data={**f, "name": "그늘막", "reload": "1"})
    assert 'id="more" open' in r.text and "홍길동" in r.text and 'value="그늘막"' in r.text


def test_forms_are_one_column_without_a_floating_bar():
    from tests.test_new_look import _rule

    assert "max-width: 640px" in _rule(".form-page.ask") and "minmax(0, 1fr)" in _rule(".ask .fgrid, .ask .fgrid.three")
    bar = _rule(".form-page > .savebar.go")
    assert "position: static" in bar and "border: 0" in bar
    assert _rule(".known[open] > summary").strip() == "display: none;"


def test_an_error_is_said_once_even_without_script(world):
    """칸 옆에 적힌 오류는 맨 위에서 눈에 보이지 않게 하고(화면 읽기에는 남는다), 그 칸의 도움말도 뺀다. 어느 칸인지 모르는 오류는 맨 위에 남는다."""
    css = APP_CSS.read_text(encoding="utf-8")
    assert '.page:has(.form-page .field-err) > p.error[role="alert"] { position: absolute; width: 1px; height: 1px;' in css and 'classList.add("sr-only"); // 칸 옆' not in (APP_CSS.parent / "app.js").read_text(encoding="utf-8")
    me = world["me"]
    f = _fields(me.get("/opportunities/new").text, "/opportunities")
    page = me.post("/opportunities", data={**f, "name": "그늘막", "customer_id": str(world["customer"].id), "amount": "많이"}).text
    assert '<p class="error" role="alert">' in page.split("<form method=\"post\"")[0] and 'id="e-amount"' in page and 'id="h-amount"' not in page
    page = me.post("/reports", data={**_fields(me.get("/reports/new").text, "/reports"), "unit": "해마다"}).text
    assert "보고 단위를 골라 주세요." in page and "field-err" not in page


def test_an_opportunity_from_a_need_says_where_it_came_from(world, db):
    c, me = world["customer"], world["me"]
    needs = [CustomerNeed(customer_id=c.id, content=t) for t in ("주차장에 그늘막이 필요해요", "충전기 자리")]
    db.add_all(needs)
    db.commit()
    a, b = needs
    page = me.get(f"/opportunities/new?customer_id={c.id}&need_id={a.id}").text
    assert f'<p class="from-note">고객 니즈 <a href="/needs/{a.id}">주차장에 그늘막이 필요해요</a>에서 이어서 만들어요.</p>' in page
    assert "외 1건에서 이어서" in me.get(f"/opportunities/new?customer_id={c.id}&need_id={a.id}&need_id={b.id}").text
    assert "from-note" not in me.get(f"/opportunities/new?customer_id={c.id}").text


def test_when_ai_is_off_the_forms_say_what_still_works(world):
    me = world["me"]
    page = me.get("/research/ask").text
    assert re.search(r'class="primary" disabled[^>]*aria-describedby="ai-note-ask"[^>]*>질문 맡기기<', page) and "AI가 켜지면 맡길 수 있어요." in page and 'id="ai-note-ask"' in page
    assert page.count("모두가 볼 수 있어요") == 1 and page.count("고객사명·개인정보는 넣지 마세요") == 1
    page = me.get("/proposals/new").text
    assert page[page.index("<main"):].count("AI가 켜지면") == 1  # AI가 꺼졌다는 말은 한 번만 (모양 규칙 7-9 가)
    assert 'class="primary">제안 만들기' in page


def test_when_ai_is_on_a_question_can_be_sent(world, worker_on):
    page = world["me"].get("/research/ask").text
    assert 'class="primary">질문 맡기기' in page and "AI가 켜지면" not in page
    assert "만들면 이어서 AI에게 방향 세 가지를 받아요." in world["me"].get("/proposals/new").text


def test_report_period_is_read_in_words(world):
    page = world["me"].get("/reports/new?unit=week&day=2027-01-01").text
    crumb = re.search(r'class="breadcrumb".*?</nav>', page, re.S).group(0)
    assert re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", crumb.split(">", 1)[1])).split() == ["기록·보고", "›", "만들기"]
    assert "12월 28일(월)~1월 3일(일)" in page and "1월 4일(월)~1월 10일(일)" in page
    assert "1월 1일(금) ·" in world["me"].get("/reports/new?unit=day&day=2027-01-01").text


@pytest.mark.parametrize("url", sorted(SHOWN))
def test_create_screens_have_no_line_under_the_title(world, url):
    sub = re.search(r'<p class="ph-sub">(.*?)</p>', world["me"].get(url).text, re.S)
    assert (sub is None) == (url != "/research/ask")


@pytest.mark.parametrize("url, action", [("/opportunities/new", "/opportunities"), ("/needs/new", "/needs"), ("/projects/new", "/projects"), ("/proposals/new", "/proposals")])
def test_with_no_customer_yet_the_name_is_asked_directly(user_client, db, url, action):
    """고를 고객이 하나도 없으면 고르기 칸 대신 새 고객 이름을 바로 묻고, 적으면 고객과 기록이 함께 생긴다."""
    db.add(Solution(name="그늘막"))  # 제안은 솔루션이 하나라도 있어야 만든다 (2027-01-01)
    db.commit()
    page = user_client.get(url).text
    form = _form(page)
    assert "new_customer" in _shown(form) and "customer_id" not in _shown(form) and "새 고객 이름을 적어 주세요" in form and "+ 고객 만들기" not in form
    f = {**_fields(page, action), "name": "그늘막", "content": "그늘막이 필요해요"}
    r = user_client.post(action, data={**f, "new_customer": ""})
    assert r.status_code == 400 and re.search(r'id="f-new_customer"[^>]*aria-describedby="(e-\w+)">\s*<p class="field-err" id="\1">', r.text) and db.scalars(select(Customer)).all() == []
    assert user_client.post(action, data={**f, "new_customer": "새솔시"}, follow_redirects=False).status_code == 303
    assert [c.name for c in db.scalars(select(Customer))] == ["새솔시"]


def test_with_a_solution_a_proposal_does_not_ask_for_one(world):
    page = world["me"].get("/proposals/new").text
    assert "first-do" not in page  # 솔루션이 있으면 말하지 않는다


def test_a_need_says_when_solutions_can_be_matched(world, db):
    """분야가 없으면 솔루션을 맞춰 볼 수 없으므로 약속하지 않는다."""
    page = world["me"].get("/needs/new").text
    assert "분야를 고르면 맞는 솔루션도 보여 드려요." in page and "<h1>고객 니즈 만들기</h1>" in page and "추가" not in _form(page)
    f = _fields(page, "/needs")
    world["me"].post("/needs", data={**f, "content": "그늘막", "customer_id": str(world["customer"].id), "status": "hold"})
    n = db.scalars(select(CustomerNeed).where(CustomerNeed.content == "그늘막")).one()
    assert n.status == "hold"
    r = world["me"].post("/needs", data={**f, "content": "", "status": "hold"})
    assert "채운 칸 1개: 상태 보류" in r.text
