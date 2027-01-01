"""여섯 번째 채점에서 남은 작은 것 (2027-01-01): 영업기회 만들기, 끝난 프로젝트, 고객 니즈 고르기, 계약과 수주 금액, 활동 기록 고치기. 이름은 모두 지어낸 것이다."""
import re
from datetime import date

import pytest

from app.models import Activity, Contact, Contract, Customer, CustomerNeed, Opportunity, Partner, Project, Solution


def _text(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def _strip(html: str) -> str:
    return html.split('class="nextstep')[1].split("</section>")[0]


def _customer(db, name="가나시"):
    c = Customer(name=name)
    db.add(c)
    db.flush()
    return c


# ---- 영업기회 만들기: 아는 칸 먼저, 모르는 칸은 한 번 더 접어서 ----

KNOWN = ("amount", "expected_close", "next_step", "next_step_due")
DEEP = ("bm_id", "business_types", "solution_ids", "memo")


def _folds(page):
    first, deep = page.split('id="more"')[1].split('id="deep"')
    return first, deep.split('class="savebar')[0]


def test_new_opportunity_shows_only_what_people_know(user_client, db):
    _customer(db)
    db.add(Solution(name="태양광"))
    db.commit()
    page = user_client.get("/opportunities/new").text
    first, deep = _folds(page)
    assert all(f'name="{n}"' in first and f'name="{n}"' not in deep for n in KNOWN)
    assert all(f'name="{n}"' in deep and f'name="{n}"' not in first for n in DEEP)
    assert "몰라도 돼요" in deep and not re.search(r'id="(more|deep)" open', page)
    assert "사업 모델" not in _text(first.split("</summary>")[0])  # 접힌 줄이 모르는 말로 시작하지 않는다


def test_folded_fields_are_saved_and_told(user_client, db):
    c, s = _customer(db), Solution(name="태양광")
    db.add(s)
    db.commit()
    page = user_client.get(f"/opportunities/new?customer_id={c.id}").text
    token = re.search(r'name="_form" value="([^"]+)"', page)
    data = {"name": "주차장", "customer_id": c.id, "amount": "3억", "solution_ids": [s.id], "memo": "소개받음", "progress": "1"}
    if token:
        data["_form"] = token[1]
    again = user_client.post("/opportunities", data={**data, "name": ""})
    assert again.status_code == 400
    line = _text(again.text.split('id="more"')[1].split("</summary>")[0])
    assert "금액 3억" in line and "솔루션 1개" in line and "메모" in line  # 안쪽에 채운 값도 바깥 줄이 말한다
    assert user_client.post("/opportunities", data=data, follow_redirects=False).status_code == 303
    o = db.query(Opportunity).one()
    assert o.amount == 300_000_000 and o.solutions == [s] and o.memo == "소개받음"


def test_loading_needs_or_an_error_inside_opens_both_folds(user_client, db):
    c = _customer(db)
    db.add(CustomerNeed(customer_id=c.id, content="그늘이 필요해요"))
    db.commit()
    page = user_client.post("/opportunities", data={"name": "주차장", "customer_id": c.id, "reload": "1"}).text
    assert 'id="more" open' in page and 'id="deep" open' in page and "그늘이 필요해요" in page
    page = user_client.post("/opportunities", data={"name": "주차장", "customer_id": c.id, "need_ids": ["999"]}).text
    assert 'id="more" open' in page and 'id="deep" open' in page
    page = user_client.post("/opportunities", data={"name": "주차장", "customer_id": c.id, "amount": "많이", "progress": "1"}).text
    assert 'id="more" open' in page and 'id="deep" open' not in page  # 틀린 칸이 바깥에 있으면 안쪽은 그대로


# ---- 끝났거나 멈춘 프로젝트 ----

@pytest.mark.parametrize("status,say", [("완료", "끝난 프로젝트예요"), ("중단", "멈춘 프로젝트예요")])
def test_finished_project_is_not_asked_for_more_work(user_client, db, status, say):
    p = Project(name="주차장 구축", customer_id=_customer(db).id, status=status)
    db.add(p)
    db.commit()
    page = user_client.get(f"/projects/{p.id}").text
    strip = _strip(page)
    assert say in strip and "진행한 일" not in strip and "<a class=" not in strip
    assert f"/activities/new?project_id={p.id}" in page  # 적을 것이 있으면 활동 기록에서 쓴다


@pytest.mark.parametrize("status", ["", "준비", "진행", "유지보수", "옛 상태"])
def test_running_project_still_says_what_to_do(user_client, db, status):
    p = Project(name="주차장 구축", customer_id=_customer(db).id, status=status)
    db.add(p)
    db.commit()
    assert "진행한 일을 적어요" in _strip(user_client.get(f"/projects/{p.id}").text)


def test_finished_project_still_shows_what_the_win_lacks(user_client, db):
    p = Project(name="주차장 구축", customer_id=_customer(db).id, status="완료")
    db.add(p)
    db.flush()
    db.add(Opportunity(name="주차장", customer_id=p.customer_id, stage="won", project_id=p.id))
    db.commit()
    assert 'data-next="won_left"' in user_client.get(f"/projects/{p.id}").text


# ---- 누르면 그 칸, 두 금액 나란히 ----

def test_choosing_needs_opens_the_needs_field(user_client, db):
    o = Opportunity(name="주차장", customer_id=_customer(db).id, stage="discovery")
    db.add(o)
    db.commit()
    assert f'href="/opportunities/{o.id}/edit?open=links#links"' in user_client.get(f"/opportunities/{o.id}").text
    assert 'id="links" open>' in user_client.get(f"/opportunities/{o.id}/edit?open=links").text
    assert 'id="links" open>' not in user_client.get(f"/opportunities/{o.id}/edit").text


def test_different_amounts_are_shown_side_by_side(user_client, db):
    c = _customer(db)
    o = Opportunity(name="주차장", customer_id=c.id, stage="won", won_amount=300_000_000, won_approved_on=date.today())
    k = Contract(name="주차장 계약", customer_id=c.id, status="signed", amount=320_000_000)
    k.opportunities = [o]
    db.add_all([o, k])
    db.commit()
    for url in (f"/contracts/{k.id}", f"/opportunities/{o.id}"):
        say = _text(user_client.get(url).text)
        assert "수주 금액과 계약 금액이 달라요" in say and "수주 3억 원, 계약 3억 2천만 원" in say, url


# ---- 활동 기록 고치기: 고른 것만 보이고 나머지는 찾기로 ----

def _record(db):
    c, other = _customer(db), _customer(db, "다라시")
    s = Solution(name="태양광")
    a = Activity(raw_text="주차장 이야기", title="첫 미팅", date=date.today())
    a.customers, a.solutions = [c], [s]
    db.add_all([s, a, *(Solution(name=f"다른 솔루션 {i}") for i in range(8)), *(Partner(name=f"협력사 {i}") for i in range(8))])
    db.add_all([Contact(name="김하나", customer_id=c.id), Contact(name="이두리", customer_id=c.id)])
    db.flush()
    a.contacts = [db.query(Contact).filter_by(name="김하나").one()]
    db.add(Opportunity(name="주차장", customer_id=c.id, stage="discovery"))
    db.add(Opportunity(name="지난 사업", customer_id=other.id, stage="lost"))
    db.commit()
    return a


def _seen_checks(page):
    """접히지 않은 체크 칸의 이름들."""
    out, depth = [], 0
    for m in re.finditer(r'<details\b([^>]*)>|</details>|<input type="checkbox" name="(\w+)" value="\d+"', page):
        if m[0] == "</details>":
            depth -= 1
        elif m[0].startswith("<details"):
            depth += 1
        elif depth == 0:
            out.append(m[2])
    return out


def test_editing_a_record_shows_only_what_is_linked(user_client, db):
    a = _record(db)
    page = user_client.get(f"/activities/{a.id}/edit").text
    assert _seen_checks(page.split('id="raw-memo"')[1].split('id="fu-rows"')[0]) == ["contact_ids"]  # 고른 담당자 하나
    links = _text(page.split("<h2>연결</h2>")[1].split('class="newnames"')[0])
    assert "고객 가나시" in links and "솔루션 태양광" in links and "이 고객의 진행 중인 영업기회: 가나시 · 주차장" in links
    assert "더 잇기" in links and "다른 담당자 (1명)" in links
    assert page.count('name="solution_ids"') == 9 and page.count('name="partner_ids"') == 8  # 고르는 칸은 모두 그대로 있다


def test_saving_the_folded_form_changes_no_link(user_client, db):
    a = _record(db)
    page = user_client.get(f"/activities/{a.id}/edit").text
    form = page.split('class="form-page')[1].split("</form>")[0]
    data = {}
    for tag in re.findall(r"<input[^>]*>", form):
        name, value = re.search(r'name="([^"]+)"', tag), re.search(r'value="([^"]*)"', tag)
        if name and ('type="checkbox"' not in tag or " checked" in tag):
            data.setdefault(name[1], []).append(value[1] if value else "")
    data["raw_text"], data["kind"], data["ds_field"] = a.raw_text, a.kind, [""] * len(data.get("ds_id", [""]))
    assert user_client.post(f"/activities/{a.id}", data=data, follow_redirects=False).status_code == 303
    db.expire_all()
    a = db.get(Activity, a.id)
    assert [x.name for x in a.customers] == ["가나시"] and [x.name for x in a.solutions] == ["태양광"] and [x.name for x in a.contacts] == ["김하나"] and not a.opportunities and not a.partners


def test_a_record_without_a_customer_still_asks_for_one(user_client, db):
    a = Activity(raw_text="메모", title="혼자 적은 것", date=date.today())
    db.add_all([a, Customer(name="가나시")])
    db.commit()
    links = _text(user_client.get(f"/activities/{a.id}/edit").text.split("<h2>연결</h2>")[1].split('class="newnames"')[0])
    assert links.startswith("고객 안 골랐어요")
