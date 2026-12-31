"""입력과 만들기 화면 쉽게 (2027-01-01, 디자인 규칙 7-4): 꼭 필요한 칸만 먼저 묻고, 아는 값은 글로 보이고, 나머지는 접힌 줄 하나에. 이름은 모두 지어낸 것이다."""
import html as html_lib
import re

import pytest
from sqlalchemy import select

from app.models import Contact, Customer, CustomerNeed, Initiative, Opportunity, Partner, Project, Solution
from tests.test_next_step_screens import _fields, _opp, world  # noqa: F401  (world 는 고정 장치)

SHOWN = {  # 화면: (처음 보이는 칸, 글로 보이는 칸, 큰 버튼)
    "/opportunities/new": (["customer_id", "name"], ["owner_user_id"], "영업기회 만들기"),
    "/customers/new": (["name"], [], "고객 만들기"),
    "/partners/new": (["name"], [], "파트너 만들기"),
    "/solutions/new": (["name", "summary"], ["stage"], "솔루션 만들기"),
    "/needs/new": (["content", "customer_id"], ["status"], "고객 니즈 만들기"),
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
def test_only_what_is_needed_is_asked_first(world, url):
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
    assert _known(_form(me.get(f"/proposals/new?customer_id={c.id}&solution_id={world['solution'].id}").text)) == {"customer_id": c.name, "solution_id": world["solution"].name}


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
    for topic, questions in (("", "\n주차장 태양광 지원 사업은?\n둘째 질문"), ("내 주제", "질문 하나"), ("", "가" * 300), ("", "")):
        me.post("/research/ask", data={**f, "topic": topic, "questions": questions})
    assert asked == ["주차장 태양광 지원 사업은?", "내 주제", "가" * 100, ""]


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
