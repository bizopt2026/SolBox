"""다섯 번째 채점의 작은 것 (2027-01-01): 고객 니즈, 계약, 영업기회 상세, 고객 상세에서 화면이 서로 다르게 말하거나 누른 뒤 헤매던 곳."""
import re
from datetime import date

from app import needs, next_step, ontology
from app.models import Activity, Contract, Customer, CustomerNeed, Opportunity, Proposal, Solution, User
from tests.test_easy_forms import _form


def _strip(html: str) -> str:
    return html.split('class="nextstep')[1].split("</section>")[0]


def _text(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _customer(db, name="가나시"):
    c = Customer(name=name)
    db.add(c)
    db.flush()
    return c


# ---- 고객 니즈 ----

def test_a_bound_need_says_one_status(user_client, db):
    c = _customer(db)
    o = Opportunity(name="주차장", customer_id=c.id, stage="discovery")
    db.add(o)
    db.flush()
    n, free = CustomerNeed(customer_id=c.id, content="그늘이 필요해요", status="reviewing", opportunity_id=o.id), CustomerNeed(customer_id=c.id, content="전기료", status="reviewing")
    db.add_all([n, free])
    db.commit()
    page = user_client.get(f"/needs/{n.id}").text
    assert "영업기회로 만듦" in _strip(page) and "검토 중" not in _text(page.split('id="more"')[0])
    assert "검토 중" in _strip(user_client.get(f"/needs/{free.id}").text)
    assert db.get(CustomerNeed, n.id).status == "reviewing"  # 저장한 값은 그대로다


def test_where_a_need_came_from_says_the_year_when_it_is_not_this_year(db):
    last, now = Activity(raw_text="가", title="지난 미팅", date=date(date.today().year - 1, 12, 31)), Activity(raw_text="나", title="올해 미팅", date=date.today())
    last.needs, now.needs = [CustomerNeed(position=0, content="그늘")], [CustomerNeed(position=0, content="전기료")]
    db.add_all([last, now])
    db.commit()
    assert needs.source_label(last.needs[0]) == f"{(date.today().year - 1) % 100:02d}.12.31 지난 미팅"
    assert needs.source_label(now.needs[0]) == f"{date.today().month}월 {date.today().day}일 올해 미팅"


def test_similar_needs_say_how_many_are_shown(user_client, db):
    mine = CustomerNeed(customer_id=_customer(db).id, content="주차장 태양광 그늘막 설치")
    db.add(mine)
    for i in range(5):
        db.add(CustomerNeed(customer_id=_customer(db, f"다라시 {i}").id, content="주차장 태양광 그늘막 설치"))
    db.commit()
    box = user_client.get(f"/needs/{mine.id}").text.split('id="similar-needs"')[1].split("</div>\n")[0]
    assert "5곳 중 4곳" in box


# ---- 계약 ----

def _deal(db, amount, won):
    c = _customer(db)
    o = Opportunity(name="주차장", customer_id=c.id, stage="won", won_amount=won, won_approved_on=date.today())
    k = Contract(name="주차장 계약", customer_id=c.id, status="signed", amount=amount)
    k.opportunities = [o]
    db.add_all([o, k])
    db.commit()
    return o, k


def test_different_amounts_are_shown_side_by_side(user_client, db):
    o, k = _deal(db, 320_000_000, 300_000_000)
    for url in (f"/contracts/{k.id}", f"/opportunities/{o.id}"):
        say = _text(user_client.get(url).text)
        assert "수주 금액과 계약 금액이 달라요" in say and "수주 3억 원, 계약 3억 2천만 원" in say, url


def test_fill_the_blanks_opens_where_the_blanks_are(user_client, db):
    c = _customer(db)
    me = db.query(User).first()
    full = dict(name="계약", customer_id=c.id, status="signed", amount=1_000_000, signed_on=date(2026, 1, 1), start_on=date(2026, 1, 1), end_on=date(2027, 12, 31), payment_terms="30일", auto_renew=False, owner_user_id=me.id)
    k, j = Contract(**full, our_role="supplier"), Contract(**{**full, "owner_user_id": None}, kind=next(iter(ontology.CONTRACT_KINDS)), our_role="supplier")
    db.add_all([k, j])
    db.commit()
    for one, field in ((k, "kind"), (j, "owner_user_id")):
        href = re.search(r'href="(/contracts/\d+/edit\?fill=1#f-\w+)"', _strip(user_client.get(f"/contracts/{one.id}").text)).group(1)
        assert href.endswith(f"#f-{field}")
        before = user_client.get(href.split("#")[0]).text.split(f'id="f-{field}"')[0]
        assert before.rfind("<details") < before.rfind("</details>") or " open" in before[before.rfind("<details"):].split(">")[0], field  # 빈 칸이 접혀 있지 않다
        assert f'id="f-{field}"' in user_client.get(f"/contracts/{one.id}/edit").text


def test_every_blank_has_a_field_to_go_to(user_client, db):
    c = _customer(db)
    k = Contract(name="빈 계약", customer_id=c.id, status="signed")
    db.add(k)
    db.commit()
    page = user_client.get(f"/contracts/{k.id}/edit?fill=1").text
    blanks = next_step.contract_blanks(k)
    assert len(blanks) == 9 and all(f'id="f-{next_step.BLANK_FIELDS.get(b, b)}"' in page for b in blanks)


# ---- 영업기회 상세 ----

def test_choosing_needs_opens_the_needs_field(user_client, db):
    c = _customer(db)
    o = Opportunity(name="주차장", customer_id=c.id, stage="discovery")
    db.add_all([o, CustomerNeed(customer_id=c.id, content="그늘이 필요해요")])
    db.commit()
    assert f'href="/opportunities/{o.id}/edit?open=links#links"' in user_client.get(f"/opportunities/{o.id}").text
    assert re.search(r'<details class="formsec form-more" id="links" open>', user_client.get(f"/opportunities/{o.id}/edit?open=links").text)
    assert not re.search(r'id="links" open>', user_client.get(f"/opportunities/{o.id}/edit").text)


def test_done_form_does_not_say_it_is_already_done(user_client, db):
    o = Opportunity(name="주차장", customer_id=_customer(db).id, stage="negotiating", next_step="견적 보내기")
    db.add(o)
    db.commit()
    page = _text(user_client.get(f"/opportunities/{o.id}?do=done").text)
    assert "끝낼 일: 견적 보내기" in page and "방금 끝낸" not in page
    rev = re.search(r'name="_rev" value="([^"]+)"', user_client.get(f"/opportunities/{o.id}?do=done").text).group(1)
    after = user_client.post(f"/opportunities/{o.id}/next-step", data={"which": "done", "was": "견적 보내기", "next_step": "", "next_step_due": "", "_rev": rev}).text
    assert "결과가 나왔나요?" in _text(_strip(after)) and "다음에 할 일을 적어요" not in _text(after)  # 알림과 큰 글씨가 같은 일을 말한다


# ---- 고객 상세 ----

def test_make_a_proposal_is_in_one_place(user_client, db):
    c = _customer(db)
    db.commit()
    link = f'/proposals/new?customer_id={c.id}'
    page = user_client.get(f"/customers/{c.id}").text
    assert page.count("제안 만들기</a>") == 1 and f'href="{link}"' in page  # 이야기한 솔루션이 없으면 이어진 것에서
    s = Solution(name="태양광")
    a = Activity(raw_text="태양광 이야기", date=date.today())
    a.customers, a.solutions = [c], [s]
    db.add_all([s, a])
    db.commit()
    page = user_client.get(f"/customers/{c.id}").text
    assert page.count("제안 만들기</a>") == 1 and f"{link}&amp;solution_id={s.id}" in page and f'href="{link}"' not in page


# ---- 같은 것은 같은 말로 ----

def test_one_word_for_one_thing(user_client, db):
    c = _customer(db)
    o = Opportunity(name="주차장", customer_id=c.id, stage="lost", close_reason="price")
    s = Solution(name="태양광")
    db.add_all([o, s])
    db.flush()
    db.add(Proposal(customer_id=c.id, opportunity_id=o.id))
    db.commit()
    assert ontology.label("proposal") == ontology.TERMS["proposal_nav"] == "제안" and ontology.PROPOSAL_STATUSES["new"] == "대상"
    for url in (f"/customers/{c.id}", f"/opportunities/{o.id}", f"/solutions/{s.id}", "/proposals", f"/opportunities/{o.id}/close?to=won", "/opportunities/analysis"):
        page = _text(user_client.get(url).text)
        for old in ("제안 건", "대상 지정", "연결된 것", "아직 입력하지 않은 항목", "사유"):
            assert old not in page, (url, old)
