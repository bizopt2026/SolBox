"""번호 자리에 아주 큰 수·이상한 글자가 와도 500 이 나지 않는다 (보안팀 확인 2026-12-31).
모든 주소의 경로·주소 값·폼 칸 가운데 번호를 받는 자리에 하나씩 넣어 본다. 새 주소가 생기면 저절로 함께 본다."""
import re

import pytest

from app.models import CandidateItem, Customer, Opportunity, Solution
from tests.conftest import make_proposal_world, outlined_proposal, route_table
from tests.test_materials import OPEN, material, survey

NUMBER = re.compile(r"id|index|item|choice|page|count|open|run|pick|after|thread|year|month|team|undo|customer|partner|solution|by$|^n$")
SKIP = ("/logout",)


@pytest.fixture
def world(db, settings):
    report = survey(db, [{"headline": "가상", "summary": "글", "sources": [OPEN]}])
    m = material(db, "가상 자료", report=report)
    make_proposal_world(db, settings)
    outlined_proposal(db, settings)
    db.commit()
    return report, m


def _inputs(app):
    """{(방법, 경로): [번호를 받는 주소 값·폼 칸]}"""
    out = {}
    routes = [x for r in app.routes for x in (getattr(getattr(r, "original_router", None), "routes", None) or [r]) if hasattr(x, "dependant")]
    for x in routes:
        found, stack = [], [x.dependant]
        while stack:
            d = stack.pop()
            found += [("body", p.name) for p in d.body_params] + [("query", p.name) for p in d.query_params]
            stack += d.dependencies
        for method in x.methods - {"HEAD"}:
            out[(method, x.path)] = [(where, name) for where, name in found if NUMBER.search(name)]
    return out


@pytest.mark.parametrize("bad", ["9" * 25, "-" + "9" * 25, "9" * 5000, "²"])
def test_no_number_input_ends_in_a_server_error(app, admin_client, world, bad):
    report, m = world
    good = {"target_type": "proposal", "solution_id": m.id, "run_id": report.run_id, "report_id": report.id}
    form = {"report_id": report.id, "index": "0", "source": "trend", "material_id": m.id, "ids": "1", "action": "mine", "stage": "contact", "choice": ""}
    failed, tried = [], 0
    inputs = _inputs(app)
    assert {(method, path) for path, methods in route_table(app) for method in methods - {"HEAD"}} >= set(inputs)
    for (method, path), fields in inputs.items():
        if path in SKIP:
            continue
        for where, name in [("path", n) for n in re.findall(r"{(\w+)", path)] + fields:
            url = re.sub(r"{(\w+)(?::\w+)?}", lambda x: bad if (where, name) == ("path", x[1]) else str(good.get(x[1], 1)), path)
            data = {**form, name: f"{bad}-trend-0" if name == "item" else bad} if where == "body" else form
            tried += 1
            try:
                status = admin_client.request(method, url, params={name: bad} if where == "query" else None, data=data if method == "POST" else None, follow_redirects=False).status_code
            except Exception as e:  # noqa: BLE001  (시험용 클라이언트는 500 대신 원래 오류를 올린다)
                status = f"{type(e).__name__}: {str(e)[:60]}"
            if not isinstance(status, int) or status == 500:
                failed.append((method, path, name, status))
    assert tried > 300 and failed == []


@pytest.mark.parametrize("bad", ["9" * 25, "9" * 5000, "²"])
def test_picking_and_undoing_a_material_with_a_bad_number(app, user_client, db, world, bad):
    """담기(묶을 자료 번호)와 되돌리기(보고서 번호): 없는 번호로 답하고 아무것도 바뀌지 않는다."""
    report, m = world
    page = f"/research/runs/{report.run_id}/candidate"
    before = db.query(CandidateItem).count()
    assert user_client.post(page, data={"source": "trend", "report_id": report.id, "index": "0", "choice": bad}).status_code in (400, 404)
    assert user_client.post(f"{page}/undo", data={"material_id": m.id, "item": f"{bad}-trend-0"}).status_code == 404
    db.expire_all()
    assert db.query(CandidateItem).count() == before and db.get(Solution, m.id) is not None


def test_bulk_actions_skip_the_bad_number_and_do_the_rest(app, admin_client, db):
    c = Customer(name="가상 고객")
    db.add(c)
    db.flush()
    opp = Opportunity(name="가상 기회", customer_id=c.id, stage="discovery")
    db.add(opp)
    db.commit()
    r = admin_client.post("/opportunities/bulk-stage", data={"ids": ["9" * 25, str(opp.id)], "stage": "proposing"}, follow_redirects=False)
    db.expire_all()
    assert r.status_code == 303 and opp.stage == "proposing"
