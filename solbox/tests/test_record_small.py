"""활동 기록과 받은 메모의 작은 고침 (여섯 번째 채점 2027-01-01): 있는 고객을 고르면 새 고객은 만들지 않고, 원문만 보관한 뒤에는 누가 보는지 말하고, 고객 이름으로 활동 기록을 찾는다."""
from datetime import date

import pytest

from app import customer_links, notices
from app.models import Activity, Customer
from tests.test_new_customer_from_memo import _draft, _fields, draft_page  # noqa: F401 (픽스처)


@pytest.fixture
def known(db):
    rows = [Customer(name="한빛제조"), Customer(name="대성물산")]
    db.add_all(rows)
    db.commit()
    return rows


def _save(client, fields, **more):
    return client.post("/activities", data={**fields, **more}, follow_redirects=False)


def test_picking_a_known_customer_makes_no_new_one(user_client, db, draft_page, known):  # noqa: F811
    """스크립트 없이 고객 줄에서만 골라도: 새 고객은 생기지 않고, 그 이름의 니즈도 고른 고객에 이어진다."""
    page = draft_page(_draft())
    fields = _fields(page)
    assert fields["cust_pick_0"] == ["new"] and fields["cust_auto_0"] == ["1"]
    assert _save(user_client, fields, customer_ids=[str(known[0].id)]).status_code == 303
    a = db.query(Activity).one()
    assert db.query(Customer).count() == 2 and a.customers == [known[0]]
    assert [n.customer_id for n in a.needs] == [known[0].id] * 2


def test_picking_two_known_customers_makes_no_new_one_either(user_client, db, draft_page, known):  # noqa: F811
    _save(user_client, _fields(draft_page(_draft())), customer_ids=[str(c.id) for c in known])
    a = db.query(Activity).one()
    assert db.query(Customer).count() == 2 and {c.id for c in a.customers} == {c.id for c in known}
    assert all(n.customer_id is None for n in a.needs)  # 누구의 니즈인지 알 수 없어 잇지 않는다


def test_a_new_customer_the_person_chose_is_still_made_beside_a_known_one(user_client, db, draft_page, known):  # noqa: F811
    """이미 아는 고객이 있는 초안에서 새 고객을 직접 고르면 둘 다 남는다 (전과 같다)."""
    fields = _fields(draft_page(_draft(("한빛제조", "새솔제조"))))
    assert fields["customer_ids"] == [str(known[0].id)] and fields["cust_pick_0"] == [""] and fields["cust_auto_0"] == [""]
    _save(user_client, fields, cust_pick_0="new")
    assert {c.name for c in db.query(Activity).one().customers} == {"한빛제조", "새솔제조"}


def test_answers_reads_the_same_rule_as_the_screen():
    from starlette.datastructures import FormData

    def ask(pick, auto, *ids):
        return customer_links.answers(FormData([("cust_name_0", "새솔"), ("cust_pick_0", pick), *([("cust_auto_0", auto)] if auto is not None else []), *(("customer_ids", i) for i in ids)]))[0][1]
    assert [ask("new", "1"), ask("new", "1", "7"), ask("new", "1", "7", "8"), ask("new", "", "7"), ask("new", None, "7"), ask("7", "1", "7"), ask("", "1", "7")] == ["new", "7", "", "new", "", "7", ""]


def test_list_finds_by_customer_name(user_client, db, known):
    db.add_all([Activity(kind="meeting", date=date(2026, 12, 1), title="첫 만남", raw_text="이야기", customers=[known[0]]),
                Activity(kind="meeting", date=date(2026, 12, 2), title="두 번째", raw_text="다른 이야기", customers=[known[1]])])
    db.commit()
    page = user_client.get("/activities", params={"q": "한빛"}).text
    assert "첫 만남" in page and "두 번째" not in page and "고객으로 찾기" in page
    assert "첫 만남" not in user_client.get("/activities", params={"q": "%"}).text


def test_contacts_line_says_it_can_stay_empty(draft_page):  # noqa: F811
    page = draft_page(_draft())
    assert "비워 두어도 돼요" in page.split("참석한 담당자", 1)[1][:200]


def test_kept_original_says_who_can_see_it():
    assert "나만 볼 수 있어요" in notices._memo_kept_notice("0").text and notices._memo_kept_notice("0").tone == "ok"
    assert "잇지 않았어요" in notices._memo_kept_notice("1").text and notices._memo_kept_notice("x") is None
