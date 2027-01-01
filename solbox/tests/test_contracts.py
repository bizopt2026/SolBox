"""계약 기록 (2026-12-21, BD팀 설계 초안): 만들기·고치기·충돌, 상태 이력, 판마다 검토 의견과 검토 이력, 요청 자료·첨부 줄 맞추기,
대기 일수·알림 날짜, 영업기회에서 미리 채우기, 팀 보기 범위, 연결, 지우기."""
import re
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app import contracts as ct, guards, ontology
from app.models import Contract, Customer, Opportunity, Partner, Project, Team, User
from tests.conftest import make_user, nloc


def _kim(db):
    return db.scalars(select(User).where(User.username == "kim")).one()


def _world(db):
    c = Customer(name="가나전자")
    p = Partner(name="한빛테크")
    o = Opportunity(name="가나 ESL 도입", customer=c, stage="won", amount=350_000_000)
    pr = Project(name="가나 ESL 구축", customer=c)
    db.add_all([c, p, o, pr])
    db.commit()
    return c, p, o, pr


def _create(client, party, **kw):
    data = {"name": kw.pop("name", "한빛 파트너 계약"), "party": party, "status": "reviewing", **kw}
    return client.post("/contracts", data=data, follow_redirects=False)


def test_create_with_partner_and_links(user_client, db):
    c, p, o, pr = _world(db)
    r = _create(user_client, f"partner:{p.id}", kind="partner", our_role="si_partner", opportunity_ids=[str(o.id)], project_ids=[str(pr.id)],
                amount="3.5억", vat_included="no", notice_days="90", end_on="2027-12-31", start_on="2027-01-01",
                xp_party=[f"customer:{c.id}", ""], xp_role=["최종 고객", ""])
    contract = db.scalars(select(Contract)).one()
    assert nloc(r) == f"/contracts/{contract.id}?notice=created.contract"
    assert contract.partner_id == p.id and contract.customer_id is None and contract.amount == 350_000_000 and contract.vat_included is False
    assert [x.id for x in contract.opportunities] == [o.id] and [x.id for x in contract.projects] == [pr.id]
    assert contract.extra_parties == [{"id": 1, "kind": "customer", "ref": c.id, "name": "가나전자", "role": "최종 고객"}]
    assert [s["to"] for s in contract.status_log] == ["reviewing"]
    page = user_client.get(f"/contracts/{contract.id}").text
    assert "한빛테크" in page and "가나전자" in page and "최종 고객" in page and "3억 5천만 원 · 부가세 별도" in page
    assert "해지 통지 기한" in page and "2027년" in page or "2027" in page
    opp_page = user_client.get(f"/opportunities/{o.id}").text
    assert f"/contracts/{contract.id}" in opp_page  # 영업기회 화면의 연결에 보인다


def test_create_needs_name_and_party_and_valid_values(user_client, db):
    c, p, o, pr = _world(db)
    assert _create(user_client, "", name="x").status_code == 400
    assert _create(user_client, f"customer:{c.id}", name="").status_code == 400
    assert _create(user_client, "customer:99999").status_code == 400
    assert _create(user_client, f"customer:{c.id}", kind="nope").status_code == 400
    assert _create(user_client, f"customer:{c.id}", start_on="2027-02-01", end_on="2027-01-01").status_code == 400
    assert _create(user_client, f"customer:{c.id}", notice_days="-3").status_code == 400
    assert _create(user_client, f"customer:{c.id}", amount="많이").status_code == 400
    assert db.scalar(select(Contract.id)) is None


def test_edit_records_status_history_and_conflict(user_client, db):
    c, p, o, pr = _world(db)
    _create(user_client, f"customer:{c.id}")
    contract = db.scalars(select(Contract)).one()
    page = user_client.get(f"/contracts/{contract.id}/edit").text
    rev = page.split('name="_rev" value="')[1].split('"')[0]
    r = user_client.post(f"/contracts/{contract.id}", data={"_rev": rev, "name": "가나 공급 계약", "party": f"customer:{c.id}", "status": "signed"},
                         follow_redirects=False)
    assert nloc(r) == f"/contracts/{contract.id}?notice=saved"
    db.refresh(contract)
    assert contract.name == "가나 공급 계약" and [s["to"] for s in contract.status_log] == ["reviewing", "signed"]
    r = user_client.post(f"/contracts/{contract.id}", data={"_rev": rev, "name": "늦은 쪽", "party": f"customer:{c.id}", "status": "valid"})
    assert r.status_code == 409 and 'value="늦은 쪽"' in r.text
    db.refresh(contract)
    assert contract.name == "가나 공급 계약"


def test_versions_reviews_and_review_log(user_client, db):
    c, p, o, pr = _world(db)
    _create(user_client, f"partner:{p.id}")
    contract = db.scalars(select(Contract)).one()
    r = user_client.post(f"/contracts/{contract.id}/versions", data={"v_name": "26.10.22안", "v_received_on": "2026-10-22", "v_clauses": "38"}, follow_redirects=False)
    assert "contract_version_added" in nloc(r)
    user_client.post(f"/contracts/{contract.id}/versions", data={"v_name": "26.12.20안", "v_received_on": "2026-12-20"})
    db.refresh(contract)
    first = next(v for v in contract.versions if v["name"] == "26.10.22안")
    assert first["clauses"] == 38 and [v["name"] for v in ct.versions(contract)] == ["26.12.20안", "26.10.22안"]
    r = user_client.post(f"/contracts/{contract.id}/versions/{first['id']}/reviews", data={
        "rv_id": ["", "", ""], "rv_clause": ["33.4조", "28조", ""], "rv_summary": ["90일 임의해지", "경쟁사 협력 금지", ""],
        "rv_grade": ["critical", "high", ""], "rv_ask": ["상호 해지로", "", ""]}, follow_redirects=False)
    assert "contract_reviews_saved" in nloc(r)
    db.refresh(contract)
    first = next(v for v in contract.versions if v["name"] == "26.10.22안")
    assert [x["clause"] for x in first["reviews"]] == ["33.4조", "28조"]
    assert contract.review_log[-1]["summary"] == "위험 조항 2개: 치명 1, 높음 1" and contract.review_log[-1]["version_name"] == "26.10.22안"
    keep = first["reviews"][1]["id"]
    user_client.post(f"/contracts/{contract.id}/versions/{first['id']}/reviews", data={"rv_id": [str(keep)], "rv_clause": ["28조"], "rv_summary": ["범위 좁힘"],
                                                                                         "rv_grade": ["medium"], "rv_ask": [""]})
    db.refresh(contract)
    first = next(v for v in contract.versions if v["name"] == "26.10.22안")
    assert first["reviews"] == [{"id": keep, "clause": "28조", "summary": "범위 좁힘", "grade": "medium", "ask": ""}]
    assert len(contract.review_log) == 2
    other = next(v for v in contract.versions if v["name"] == "26.12.20안")
    assert other["reviews"] == []  # 다른 판의 의견은 따로
    assert "contract_version_gone" in nloc(user_client.post(f"/contracts/{contract.id}/versions/999/reviews", data={}, follow_redirects=False))


def test_requests_and_attachments_rows(user_client, db):
    c, p, o, pr = _world(db)
    _create(user_client, f"partner:{p.id}")
    contract = db.scalars(select(Contract)).one()
    user_client.post(f"/contracts/{contract.id}/requests", data={"rq_id": ["", ""], "rq_item": ["별첨 1~5", "평가표 기준"], "rq_received": ["1"]})
    db.refresh(contract)
    assert contract.requests == [{"id": 1, "item": "별첨 1~5", "received": False}, {"id": 2, "item": "평가표 기준", "received": True}]
    user_client.post(f"/contracts/{contract.id}/requests", data={"rq_id": ["2", ""], "rq_item": ["평가표 기준", ""], "rq_received": ["0"]})
    db.refresh(contract)
    assert contract.requests == [{"id": 2, "item": "평가표 기준", "received": True}]
    user_client.post(f"/contracts/{contract.id}/attachments", data={"at_id": ["", ""], "at_label": ["계약서", "검토 문서"],
                                                                    "at_url": ["https://docs.example.test/a", "javascript:alert(1)"], "at_note": ["", ""]})
    db.refresh(contract)
    assert contract.attachments[0]["url"] == "https://docs.example.test/a"
    assert contract.attachments[1]["url"] == "" and "javascript" in contract.attachments[1]["note"]
    page = user_client.get(f"/contracts/{contract.id}").text
    assert 'href="javascript' not in page


def test_waiting_days_and_alerts():
    c = Contract(name="x", status="waiting", waiting_since=date(2026, 12, 14), end_on=date(2027, 3, 31), notice_days=90)
    assert ct.waiting_days(c, date(2026, 12, 21)) == 7
    alerts = ct.alerts(c, date(2027, 1, 15))
    assert [(a.day, a.past) for a in alerts] == [(date(2026, 12, 31), True), (date(2027, 3, 1), False)]
    assert ct.alerts(Contract(name="y"), date(2027, 1, 1)) == []


def test_prefill_from_won_opportunity_and_offer(user_client, db):
    c, p, o, pr = _world(db)
    o.project_id = pr.id
    db.commit()
    page = user_client.get(f"/opportunities/{o.id}").text
    assert f"/contracts/upload?opportunity_id={o.id}" in page and f"/contracts/new?opportunity_id={o.id}" in page and "계약서 올리기" in page
    form = user_client.get(f"/contracts/new?opportunity_id={o.id}").text
    assert 'value="가나 ESL 도입 계약"' in form and f'value="customer:{c.id}" selected' in form and 'value="3.5억"' in form
    assert f'name="opportunity_ids" value="{o.id}" checked' in form and f'name="project_ids" value="{pr.id}" checked' in form
    bad = user_client.get("/contracts/new?opportunity_id=abc&project_id=99999").text
    assert 'value="가나 ESL 도입 계약"' not in bad
    _create(user_client, f"customer:{c.id}", opportunity_ids=[str(o.id)])
    assert "계약서 올리기" not in user_client.get(f"/opportunities/{o.id}").text


def test_other_team_contract_is_hidden(app, user_client, db):
    c, p, o, pr = _world(db)
    t1, t2 = Team(name="가팀"), Team(name="나팀")
    db.add_all([t1, t2])
    db.commit()
    lee = make_user(db, "lee")
    lee.team_id = t2.id
    kim = _kim(db)
    kim.team_id = t1.id
    db.commit()
    contract = Contract(name="나팀 계약", customer_id=c.id, status="reviewing", created_by_id=lee.id, team_id=t2.id)
    db.add(contract)
    db.commit()
    assert user_client.get(f"/contracts/{contract.id}").status_code == 404
    assert "나팀 계약" not in user_client.get("/contracts").text


def test_delete_keeps_change_contracts_and_links(user_client, db):
    c, p, o, pr = _world(db)
    _create(user_client, f"customer:{c.id}", name="원 계약", opportunity_ids=[str(o.id)])
    parent = db.scalars(select(Contract)).one()
    _create(user_client, f"customer:{c.id}", name="변경 계약", parent_id=str(parent.id))
    child = db.scalars(select(Contract).where(Contract.name == "변경 계약")).one()
    assert child.parent_id == parent.id
    parent_id, child_id, opp_id = parent.id, child.id, o.id
    r = user_client.post(f"/contracts/{parent_id}/delete", follow_redirects=False)
    assert nloc(r) == "/contracts?notice=deleted"
    db.expire_all()
    assert db.get(Contract, parent_id) is None and db.get(Contract, child_id).parent_id is None and db.get(Opportunity, opp_id) is not None


def test_list_tabs_search_and_filter(user_client, db):
    c, p, o, pr = _world(db)
    _create(user_client, f"customer:{c.id}", name="가나 공급", opportunity_ids=[str(o.id)])
    _create(user_client, f"partner:{p.id}", name="한빛 파트너", status="valid")
    page = user_client.get("/contracts").text
    assert "가나 공급" in page and "한빛 파트너" in page
    assert "한빛 파트너" not in user_client.get("/contracts?tab=open").text
    assert "가나 공급" not in user_client.get("/contracts?q=한빛").text
    filtered = user_client.get(f"/contracts?opportunity_id={o.id}").text
    assert "가나 공급" in filtered and "한빛 파트너" not in filtered


def test_merge_moves_contract_parties(db):
    from app import merge

    keep, absorb, other = Partner(name="한빛테크"), Partner(name="한빛테크 주식회사"), Customer(name="다라시청")
    db.add_all([keep, absorb, other])
    db.commit()
    main = Contract(name="주 계약", partner_id=absorb.id)
    three = Contract(name="3자 계약", customer_id=other.id, extra_parties=[{"id": 1, "kind": "partner", "ref": absorb.id, "name": absorb.name, "role": "공급"}])
    db.add_all([main, three])
    db.commit()
    assert ("계약 기록", "R60", 1) in merge.link_counts(db, "partner", absorb)
    merge._move_contracts(db, "partner", keep, absorb)
    db.commit()
    assert main.partner_id == keep.id
    assert three.extra_parties == [{"id": 1, "kind": "partner", "ref": keep.id, "name": "한빛테크", "role": "공급"}]


# ---- 상세의 작은 폼 넷: 두 사람이 차례로 저장 (2027-01-01) ----

def _detail_forms(page: str) -> dict[str, str]:
    """상세 화면의 폼들: {보내는 주소: 폼 안의 글}."""
    return dict(re.findall(r'<form method="post" action="(/contracts/\d+/[^"]+)"[^>]*>(.*?)</form>', page, re.S))


def _rev_in(form: str) -> str:
    return re.search(r'name="_rev" value="([^"]*)"', form).group(1)


def _row(**cells) -> dict:
    return {k: [*v, ""] for k, v in cells.items()}


SMALL_FORMS = [
    # (주소 끝, 먼저 저장한 사람의 칸, 나중 사람의 칸, 저장된 글을 읽는 함수, 먼저 쓴 글, 나중에 쓴 글)
    ("versions", {"v_name": "먼저 적은 판"}, {"v_name": "나중에 적은 판", "v_clauses": "12"},
     lambda c: [v["name"] for v in c.versions if v["name"] != "첫 판"], "먼저 적은 판", "나중에 적은 판"),
    ("versions/1/reviews", _row(rv_id=[""], rv_clause=["3조"], rv_summary=["먼저 적은 의견"], rv_grade=["high"], rv_ask=[""]),
     _row(rv_id=[""], rv_clause=["5조"], rv_summary=["나중에 적은 의견"], rv_grade=["low"], rv_ask=[""]),
     lambda c: [r["summary"] for r in c.versions[0]["reviews"]], "먼저 적은 의견", "나중에 적은 의견"),
    ("requests", {"rq_id": ["", ""], "rq_item": ["먼저 적은 자료", ""], "rq_received": ["0"]}, {"rq_id": ["", ""], "rq_item": ["나중에 적은 자료", ""]},
     lambda c: [r["item"] for r in c.requests or []], "먼저 적은 자료", "나중에 적은 자료"),
    ("attachments", _row(at_id=[""], at_label=["먼저 적은 첨부"], at_url=[""], at_note=[""]), _row(at_id=[""], at_label=["나중에 적은 첨부"], at_url=[""], at_note=[""]),
     lambda c: [r["label"] for r in c.attachments or []], "먼저 적은 첨부", "나중에 적은 첨부"),
]


def _contract_with_version(client, db) -> Contract:
    c, p, o, pr = _world(db)
    _create(client, f"partner:{p.id}")
    contract = db.scalars(select(Contract)).one()
    client.post(f"/contracts/{contract.id}/versions", data={"v_name": "첫 판"})
    db.refresh(contract)
    return contract


def test_detail_small_forms_carry_the_stamp_and_no_warning(user_client, db):
    contract = _contract_with_version(user_client, db)
    page = user_client.get(f"/contracts/{contract.id}").text
    forms = _detail_forms(page)
    assert set(forms) == {f"/contracts/{contract.id}/{tail}" for tail, *_ in SMALL_FORMS}
    assert {_rev_in(f) for f in forms.values()} == {guards.rev_of(contract)}
    assert "저장하지 않았어요" not in page and "data-conflict" not in page


@pytest.mark.parametrize("tail,first,second,stored,first_text,second_text", SMALL_FORMS, ids=[f[0].replace("/", "-") for f in SMALL_FORMS])
def test_two_people_save_in_turn(user_client, db, tail, first, second, stored, first_text, second_text):
    """두 사람이 같은 화면을 열어 두고 차례로 저장: 먼저 저장한 내용이 남고, 나중 사람은 쓴 내용 그대로 알림을 받는다."""
    contract = _contract_with_version(user_client, db)
    url = f"/contracts/{contract.id}/{tail}"
    opened = _rev_in(_detail_forms(user_client.get(f"/contracts/{contract.id}").text)[url])  # 두 사람이 같은 때 연 화면
    assert user_client.post(url, data={"_rev": opened, **first}, follow_redirects=False).status_code == 303
    late = user_client.post(url, data={"_rev": opened, **second}, follow_redirects=False)
    assert late.status_code == 409
    db.refresh(contract)
    assert stored(contract) == [first_text]
    forms = _detail_forms(late.text)
    assert late.text.count("저장하지 않았어요") == 1 and "저장하지 않았어요" in forms[url]  # 그 폼에만 알린다
    assert _rev_in(forms[url]) == opened and f'value="{second_text}"' in forms[url]  # 쓴 내용이 칸에 남아 있다
    if tail != "versions":  # 줄 목록: 저장돼 있는 줄도 보인다 (버전 추가는 덮어쓸 것이 없다)
        assert first_text in forms[url].split('class="conflict-diff"')[1].split("</div>")[0]
    # 다른 폼은 지금 저장된 표시를 그대로 가진다
    assert {_rev_in(f) for u, f in forms.items() if u != url} == {guards.rev_of(contract)}
    # "그래도 내 내용으로 저장": 화면에 남은 내 내용이 저장된다
    assert user_client.post(url, data={"_rev": opened, "_force": "1", **second}, follow_redirects=False).status_code == 303
    db.refresh(contract)
    assert second_text in stored(contract)


def test_conflict_keeps_row_numbers_and_received_mark(user_client, db):
    """충돌로 다시 그린 요청 자료: 있던 줄의 번호와 "받음" 표시도 쓴 그대로다 (강제 저장이 새 줄로 바꾸지 않는다)."""
    contract = _contract_with_version(user_client, db)
    url = f"/contracts/{contract.id}/requests"
    user_client.post(url, data={"rq_id": ["", ""], "rq_item": ["별첨", "평가표"]})
    opened = _rev_in(_detail_forms(user_client.get(f"/contracts/{contract.id}").text)[url])
    user_client.post(url, data={"_rev": opened, "rq_id": ["1", "2"], "rq_item": ["별첨", "평가표 고침"]})
    late = user_client.post(url, data={"_rev": opened, "rq_id": ["1", "2", ""], "rq_item": ["", "평가표", "일정표"], "rq_received": ["1"]})
    form = _detail_forms(late.text)[url]
    assert late.status_code == 409 and re.findall(r'name="rq_id" value="(\d*)"', form) == ["2", "", ""]
    assert re.findall(r'name="rq_received" value="(\d)"( checked)?', form) == [("0", " checked"), ("1", ""), ("2", "")]


def test_templates_do_not_pass_a_macro_as_the_conflict():
    """Jinja 매크로는 늘 글자를 돌려준다: 충돌 칸에 매크로를 넘기면 충돌이 없어도 참이 되고 고침 표시가 빈다."""
    root = Path(__file__).resolve().parents[1] / "app" / "templates"
    macros = {m for f in root.rglob("*.html") for m in re.findall(r"{%-?\s*macro\s+(\w+)\(", f.read_text(encoding="utf-8"))}
    bad = [(f.name, call) for f in root.rglob("*.html") for call in re.findall(r"rev_fields\((?!obj)(.*?)\)\s*}}", f.read_text(encoding="utf-8"))
           if set(re.findall(r"(\w+)\(", call)) & macros]
    assert bad == []
