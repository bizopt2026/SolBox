"""본부 영업기회 (데이터·온톨로지): 상태 버킷, 모델 연결·삭제 규칙, 사내 TF 영업기회와 섞이지 않음."""
from datetime import date

import pytest
from sqlalchemy import delete, select

from app import ontology, pipeline_stats as ps
from app.models import Customer, DeptOppSolution, DeptOpportunity, Solution


@pytest.mark.parametrize("raw, bucket", [
    ("영업기회", "open"), ("수주전", "won"), ("수주완료", "won"), ("계약완료", "won"),
    ("수주실패", "dropped"), ("영업기회 Drop", "dropped"), ("", "open"), ("이상한값", "open"),
])
def test_bucket_rules(raw, bucket):
    assert ontology.dept_opp_bucket(raw) == bucket
    assert ontology.dept_opp_bucket(None) == "open"


def test_names_and_order():
    assert ontology.DEPT_OPP_BUCKETS == {"open": "영업중", "won": "수주완료", "dropped": "제외"}
    assert ontology.DEPT_OPP_REVIEW == {"unreviewed": "미검토", "candidate": "후보 있음", "skip": "해당 없음"}
    assert ontology.CONFIDENCE == {"high": "높음", "mid": "보통", "low": "낮음"}
    assert ontology.DEPT_OPP_DEPT_ORDER == ("NW", "B2B", "MEP")
    assert ontology.DEPT_OPP_CATEGORY_ORDER[0] == "무선" and ontology.DEPT_OPP_CATEGORY_ORDER[-1] == "MEP"
    depts = sorted(["MEP", "ZZ", "B2B", "AA", "NW"], key=lambda v: ontology.dept_opp_order_key("dept", v))
    assert depts == ["NW", "B2B", "MEP", "AA", "ZZ"]
    cats = sorted(["MEP", "나", "무선", "가", "B2B(본사)"], key=lambda v: ontology.dept_opp_order_key("category", v))
    assert cats == ["무선", "B2B(본사)", "MEP", "가", "나"]


def test_ontology_registration():
    t = ontology.TYPES["dept_opportunity"]
    assert (t.label, t.table, t.list_url, t.detail_url, t.nav_group, t.mirror_path) == (
        "본부 영업기회", "dept_opportunities", "/dept-opportunities/list", "/dept-opportunities/{id}", "source", None)
    assert t.nav == "본부 영업기회"  # 5차: 메뉴·대상 이름 하나로
    # 2026-12-21 사용자 결정: 왼쪽 메뉴 항목("왼쪽 메뉴로 되돌려"), 소스 묶음("소스로 옮겨줘"). 12/3 의 영업기회 안 보기 탭은 없앰
    item = next(i for i in ontology.NAV_ITEMS if i.path == "dept-opportunities")
    assert (item.label, item.group, item.href) == ("본부 영업기회", "source", "/dept-opportunities")
    assert "opportunities" not in ontology.NAV_SCOPES and "dept-opportunities" not in ontology.NAV_ALIASES
    for url in ("/dept-opportunities", "/dept-opportunities/list", "/dept-opportunities/themes", "/dept-opportunities/import", "/dept-opportunities/7", "/dept-opportunities/7/edit"):
        assert ontology.nav_current(url) == "dept-opportunities", url
    assert ontology.nav_current("/opportunities") == "opportunities" and ontology.nav_group_label("dept-opportunities") == "재료 모으기"
    assert "dept-opportunities" in ontology.NAV_ICONS
    for k in ("dept_opp_upsell", "dept_opp_for_solution", "dept_opp_briefing", "dept_opp_themes"):
        assert k in ontology.JOB_KINDS and k in ontology.JOB_EXPECTED
    assert {"R56", "R57", "R58"} <= set(ontology.UNMIRRORED)


def _dept(db, code, status="영업기회", **kw):
    d = DeptOpportunity(code=code, name=f"건 {code}", status_raw=status, status_bucket=ontology.dept_opp_bucket(status), **kw)
    db.add(d)
    db.flush()
    return d


def test_models_roundtrip(db):
    cust = Customer(name="한빛")
    sol = Solution(name="관제")
    db.add_all([cust, sol])
    db.flush()
    d = _dept(db, "A1", customer_id=cust.id, source_updated=date(2026, 12, 1))
    d.candidates.append(DeptOppSolution(solution_id=sol.id, reason="관제", source="ai"))
    db.commit()
    assert d.active is True and d.review_status == "unreviewed" and d.ai_suggestions == [] and d.first_seen_at
    assert [c.reason for c in sol.dept_candidates] == ["관제"]
    assert d.customer.name == "한빛"

    db.delete(sol)
    db.commit()
    db.expire_all()
    d = db.get(DeptOpportunity, d.id)
    assert d is not None and d.candidates == []
    assert db.scalars(select(DeptOppSolution)).all() == []

    db.delete(db.get(Customer, cust.id))
    db.commit()
    db.expire_all()
    assert db.get(DeptOpportunity, d.id).customer_id is None


def test_activity_link(db):
    from app.models import Activity

    d = _dept(db, "A2")
    a = Activity(title="회의", raw_text="x", date=date(2026, 12, 1))
    a.dept_opportunities.append(d)
    db.add(a)
    db.commit()
    assert d.activities == [a]


def test_tf_pipeline_untouched(db, admin_client):
    before_stats = ps.compute(db, ps.PERIOD_DEFAULT, None, date(2026, 12, 2))
    before_list = admin_client.get("/opportunities").text
    _dept(db, "T1")
    _dept(db, "T2", "영업기회 Drop")
    _dept(db, "T3", "수주완료", won_amount=1000, won_date=date(2026, 12, 1))
    db.commit()
    assert ps.compute(db, ps.PERIOD_DEFAULT, None, date(2026, 12, 2)) == before_stats
    assert admin_client.get("/opportunities").text == before_list
