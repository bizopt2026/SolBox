"""회사 표기 정규화 통일 (2026-12-15 검토): 고객·파트너를 이름으로 찾거나 새로 만들 때는 모두 ㈜·(주)·주식회사·공백·기호·대소문자를 무시한다.
올리기 정리안·AI 정리(언급 맞추기)·저장(`records.get_or_create`)·니즈 이름 견주기·활동 행 고객 찾기가 같은 규칙이다 (`ai.tasks.name_key`)."""
from datetime import date

import pytest

from app import intake as intake_lib
from app.activity_rows import load_index
from app.ai.intake_tasks import IntakePlanOut
from app.ai.tasks import Mentions, match_mentions, name_key, rel_key
from app.models import Customer, CustomerNeed, Partner, Solution
from app.opportunities import unlinked_same_name_needs
from app.records import get_or_create
from tests.conftest import make_user, ready_bundle

TODAY = date(2026, 11, 19)


@pytest.fixture
def kim(db):
    return make_user(db, "kim")


def _add(db, *objs):
    db.add_all(objs)
    db.commit()
    return objs


def test_name_key_ignores_company_marker_only_for_companies():
    for raw in ("㈜한빛", "(주) 한빛", "한빛 주식회사", "주식회사한빛", "( 주 )한빛"):
        assert name_key(raw, Customer) == name_key("한빛", Customer) == name_key(raw, Partner)
        assert rel_key("customers", raw) == rel_key("partners", raw) == "한빛"
    assert name_key("㈜한빛", Solution) != name_key("한빛", Solution)  # 솔루션 이름은 회사 표지를 남긴다
    assert rel_key("solutions", "(주)한빛") != "한빛"


def test_get_or_create_finds_company_written_another_way(db, kim):
    c, p = _add(db, Customer(name="한빛병원"), Partner(name="(주)솔루엠"))
    for name in ("㈜한빛병원", "주식회사 한빛병원", "한빛병원(주)"):
        assert get_or_create(db, Customer, name, kim) == (c, False)
    for name in ("솔루엠", "솔루엠 주식회사", "㈜ 솔루엠"):
        assert get_or_create(db, Partner, name, kim) == (p, False)
    assert db.query(Customer).count() == 1 and db.query(Partner).count() == 1


def test_get_or_create_uses_aliases_with_company_marker(db, kim):
    (c,) = _add(db, Customer(name="Hanbit Hospital", aliases="한빛병원"))
    assert get_or_create(db, Customer, "㈜한빛병원", kim) == (c, False)


def test_solutions_keep_company_marker(db, kim):
    (s,) = _add(db, Solution(name="한빛"))
    made, created = get_or_create(db, Solution, "㈜한빛", kim)
    assert created and made.id != s.id


def test_match_mentions_links_company_written_another_way(db):
    c, p = _add(db, Customer(name="한빛병원"), Partner(name="솔루엠"))
    out = match_mentions(db, Mentions(customers=["㈜한빛병원"], partners=["주식회사 솔루엠"]))
    assert out["customers"] == {"matched": [c.id], "new": [], "ambiguous": []}
    assert out["partners"] == {"matched": [p.id], "new": [], "ambiguous": []}


def test_intake_plan_does_not_propose_existing_company_again(app, db, settings, kim):
    c, p = _add(db, Customer(name="한빛병원", contact=""), Partner(name="솔루엠", contact=""))
    it = ready_bundle(db, settings, [("f.txt", b"x")])
    plan = intake_lib.clean_plan(db, it, IntakePlanOut(
        customers=[{"name": "㈜한빛병원", "files": [1]}], partners=[{"name": "솔루엠 주식회사", "files": [1]}],
        solutions=[{"name": "새 센서", "partner": "(주)솔루엠", "files": [1]}],
    ), TODAY, settings)
    kinds = [i["kind"] for i in plan["items"]]
    assert "new_customer" not in kinds and "new_partner" not in kinds
    sol = next(i for i in plan["items"] if i["kind"] == "new_solution")
    assert sol["partner_id"] == p.id and sol["partner_new"] == ""


def test_intake_plan_merges_same_new_company_written_twice(app, db, settings, kim):
    it = ready_bundle(db, settings, [("f.txt", b"x")])
    plan = intake_lib.clean_plan(db, it, IntakePlanOut(customers=[{"name": "㈜새고객", "files": [1]}, {"name": "새고객 주식회사", "files": [1]}]), TODAY, settings)
    assert [i["kind"] for i in plan["items"]].count("new_customer") == 1


def test_need_and_activity_row_names_ignore_company_marker(db):
    (c,) = _add(db, Customer(name="한빛병원"))
    _add(db, CustomerNeed(position=0, customer_name="㈜한빛병원", content="니즈"))
    assert [n.content for n in unlinked_same_name_needs(db, c)] == ["니즈"]
    assert load_index(db).customer_id("주식회사 한빛병원") == c.id
