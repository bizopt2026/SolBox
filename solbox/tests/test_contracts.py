"""계약 기록 (2026-12-21, BD팀 설계 초안): 만들기·고치기·충돌, 상태 이력, 판마다 검토 의견과 검토 이력, 요청 자료·첨부 줄 맞추기,
대기 일수·알림 날짜, 영업기회에서 미리 채우기, 팀 보기 범위, 연결, 지우기."""
from datetime import date, timedelta

from sqlalchemy import select

from app import contracts as ct, ontology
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
    assert nloc(r) == f"/contracts/{contract.id}?notice=created"
    assert contract.partner_id == p.id and contract.customer_id is None and contract.amount == 350_000_000 and contract.vat_included is False
    assert [x.id for x in contract.opportunities] == [o.id] and [x.id for x in contract.projects] == [pr.id]
    assert contract.extra_parties == [{"id": 1, "kind": "customer", "ref": c.id, "name": "가나전자", "role": "최종 고객"}]
    assert [s["to"] for s in contract.status_log] == ["reviewing"]
    page = user_client.get(f"/contracts/{contract.id}").text
    assert "한빛테크" in page and "가나전자" in page and "최종 고객" in page and "3.5억 · 부가세 별도" in page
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
