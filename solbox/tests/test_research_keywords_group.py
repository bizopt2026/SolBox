"""리서치 키워드 추천 (2026-12-15 검토, 재현됨): 최근 제안에 고객 없는 다수 고객 제안이 있으면 프롬프트를 만들다 오류가 나 추천이 매번 실패했다.
이제 다수 고객 제안은 대상 그룹 이름으로 적는다 (`proposals.target_name`)."""
import json

from app import ontology
from app.models import AIJob, Customer, Proposal
from tests.conftest import make_research_world
from tests.test_beta_v import kw_result, run_job


def test_keywords_work_with_group_proposal(app, admin_client, db, settings, fake_claude):
    make_research_world(db, settings)
    c = Customer(name="한빛병원")
    db.add(c)
    db.commit()
    db.add_all([
        Proposal(title="그룹 제안", target_kind=ontology.PROPOSAL_TARGET_GROUP, group_name="수도권 공공병원", customer_id=None),
        Proposal(title="한 고객 제안", customer_id=c.id),
    ])
    db.commit()
    fake_claude.set(mode="ok", result=kw_result())
    admin_client.post("/admin/research/keywords")
    assert run_job(app, settings)
    db.expire_all()
    job = db.query(AIJob).filter_by(kind="research_keywords").one()
    assert job.status == "done", job.error
    assert json.loads(job.result)["suggestions"]
    prompt = fake_claude.calls()[-1]["stdin"]
    assert "대상 그룹: 수도권 공공병원" in prompt and "고객: 한빛병원" in prompt
