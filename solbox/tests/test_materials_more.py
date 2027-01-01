"""리서치 자료를 신규 사업 기획·영업기회 검토·입찰 공고·사업 모델·주간 업무 보고의 근거로 쓰기 (PR ③)."""
import json
from datetime import date, datetime

import pytest

from app import bm_plan, materials, ontology, opportunity_ai, reports
from app.ai.queue import process_next
from app.models import BM, AIThread, Activity, BidNotice, Customer, Opportunity, Report, Solution
from app.report_files import write
from tests.test_materials import OPEN, SHUT, material, survey

pytestmark = pytest.mark.usefixtures("worker_on")


def found(db, name="노후 변압기 교체 수요", source=OPEN, text="교체가 늘었다", area="market", day=datetime(2026, 12, 28, 9)):
    return material(db, name, text, report=survey(db, [{"headline": name, "summary": text, "sources": [source]}], area=area, day=day))


def work(app, settings, db):
    process_next(app.state.session_factory, app.state.runner, settings)
    db.expire_all()


def places(db, m):
    return [(u.kind, u.by, u.where) for u in materials.uses(db, [m])[m.id]]


# ---- 신규 사업 기획 ----

def plan(app, client, db, settings, fake_claude, why, *picked):
    s = Solution(name="변압기 진단", stage="boxed")
    db.add(s)
    db.commit()
    fake_claude.set(mode="ok", result=json.dumps({"ideas": [{"name": "진단 구독", "summary": "매달 진단", "solution_ids": [s.id], "business_type": "lease", "rationale": "묶어 판다", "why_now": why}]}, ensure_ascii=False))
    client.post("/bm-lab", data={"name": "변압기 구독", "material_ids": [m.id for m in picked]})
    work(app, settings, db)
    return db.query(BM).filter(BM.kind == ontology.BM_KIND_NEW).one()


def test_new_business_uses_only_picked_materials(app, user_client, db, settings, fake_claude):
    m, shut, other = found(db), found(db, "전력 요금 인상 전망", SHUT), found(db, "변압기 진단 시장 확대")
    b = plan(app, user_client, db, settings, fake_claude, [
        {"text": "교체 시기가 몰려요", "material_ids": [m.id, other.id, "x"]}, {"text": "요금이 올라요. 확인이 필요해요", "material_ids": [shut.id]},
        {"text": "근거 없는 이야기", "material_ids": [other.id]}, {"text": "번호 없음"}, "모양이 다름"], m, shut)
    prompt = fake_claude.calls()[0]["stdin"]
    assert f"번호: {m.id}" in prompt and "본문 미확인" in prompt and other.name not in prompt  # 관련이 있어도 고르지 않은 자료는 주지 않는다
    assert b.ideas[0]["why_now"] == [{"text": "교체 시기가 몰려요", "material_ids": [m.id]}, {"text": "요금이 올라요. 확인이 필요해요", "material_ids": [shut.id]}]
    page = user_client.get(f"/bms/{b.id}").text
    part = page.split('id="ai-ideas"')[1].split("</section>")[0]
    assert "지금 해야 하는 이유" in part and "근거 자료" in part and f'href="/research/candidates/{m.id}"' in part and part.count("본문 미확인") == 1
    assert places(db, m) == [("bm", "ai", "AI 초안 1")] and places(db, other) == []
    page = user_client.post(f"/bms/{b.id}/ideas/0/apply").text
    db.expire_all()
    assert "문장 1개는 메모로 옮기지 않았어요" in page and "요금이 올라요" not in b.memo
    assert "요금이 올라요" not in (settings.knowledge_dir / "bms" / f"{b.id}.md").read_text(encoding="utf-8")  # 제안 AI 가 읽는 사본에도 없다
    assert "지금 해야 하는 이유: 교체 시기가 몰려요" in b.memo and places(db, m) == [("bm", "ai", "AI 초안 1")]  # 안을 쓴 뒤에도 근거는 이어져 있다


def test_new_business_without_materials_has_no_market_story(app, user_client, db, settings, fake_claude):
    m = found(db)
    b = plan(app, user_client, db, settings, fake_claude, [{"text": "지어낸 시장 이야기", "material_ids": [m.id]}])
    assert b.ideas[0]["why_now"] == [] and m.name not in fake_claude.calls()[0]["stdin"]
    part = user_client.get(f"/bms/{b.id}").text.split('id="ai-ideas"')[1].split("</section>")[0]
    assert "지금 해야 하는 이유" not in part and "근거 자료" not in part


def test_new_business_picker_keeps_choice(user_client, db):
    m = found(db)
    page = user_client.get(f"/bm-lab/new?name=기획&material_ids={m.id}").text  # "분야로 좁혀 보기"도 같은 주소
    assert f'name="material_ids" value="{m.id}" checked' in page and "리서치 자료는 고른 것만 읽어요" in page
    bad = user_client.post("/bm-lab", data={"name": "", "material_ids": [m.id]})
    assert bad.status_code == 400 and f'value="{m.id}" checked' in bad.text


def test_old_ideas_without_why_now_still_show_and_apply(user_client, db):
    b = BM(name="기획", kind="new", dev_stage=ontology.BM_DEV_STAGE_DEFAULT, ideas=[{"name": "옛 안", "summary": "", "solution_ids": [], "need_ids": [], "rationale": "이유"}])
    db.add(b)
    db.commit()
    assert "옛 안" in user_client.get(f"/bms/{b.id}").text and bm_plan.idea_materials(b.ideas[0]) == []
    user_client.post(f"/bms/{b.id}/ideas/0/apply")
    db.expire_all()
    assert "이유" in b.memo


def test_write_tab_lists_new_businesses_only(app, user_client, db):
    m = found(db)
    new, old = BM(name="가상 신규", kind="new", dev_stage=ontology.BM_DEV_STAGE_DEFAULT), BM(name="가상 기존", kind="existing")
    db.add_all([new, old])
    db.commit()
    from app.models import User

    assert [t.title for t in materials.targets(db, db.query(User).first(), m.id, "bm")] == ["가상 신규"]
    page = user_client.get(f"/research/candidates/{m.id}?use=bm").text
    assert "신규 사업" in page and "가상 신규" in page and "가상 기존" not in page
    user_client.post(f"/materials/bm/{new.id}/add", data={"material_ids": [m.id], "back": "material"})
    assert materials.attached_ids(db, "bm", new.id) == [m.id]


# ---- 사업 모델 ----

def test_business_model_chat_reads_market_evidence(app, user_client, db, settings, fake_claude):
    m = found(db, "변압기 구독 진단 시장 확대")
    b = BM(name="변압기 진단 구독", kind="existing")
    db.add(b)
    db.commit()
    page = user_client.get(f"/bms/{b.id}").text
    assert "맞는 자료" in page and m.name in page and "붙인 자료는 AI 대화가 먼저 읽어요." in page
    fake_claude.set(mode="ok", result=f"구독료 모델을 권해요 ({materials.path_of(m.id)}).")
    user_client.post(f"/cowork/bm/{b.id}/threads", data={"message": "리서치 자료를 근거로 새 수익모델을 제안해 줘"})
    work(app, settings, db)
    assert m.name in fake_claude.calls()[0]["stdin"] and places(db, m) == [("bm", "ai", "AI 대화")] and db.query(AIThread).count() == 1


# ---- 영업기회 검토 ----

def review(app, client, db, settings, fake_claude, actions):
    c = Customer(name="가상공장", industry="변압기 제조")
    o = Opportunity(name="가상공장 설비 진단", customer=c, stage=ontology.OPPORTUNITY_OPEN_STAGES[0])
    a = Activity(title="회의", kind="meeting", date=date(2026, 12, 20), raw_text="설비가 오래됐다고 함", opportunities=[o])
    db.add_all([c, o, a])
    db.commit()
    fake_claude.set(mode="ok", result=json.dumps({"briefing": {"situation": "검토 중", "next_actions": actions}}, ensure_ascii=False))
    client.post(f"/opportunities/{o.id}/ai/review")
    work(app, settings, db)
    return o


def test_next_actions_cite_recent_materials(app, user_client, db, settings, fake_claude):
    m, far = found(db), found(db, "도서관 좌석 예약", text="좌석 관리")
    o = review(app, user_client, db, settings, fake_claude, [{"text": "교체 시기를 묻는다", "material_ids": [m.id, far.id]}, "견적을 보낸다"])
    prompt = fake_claude.calls()[0]["stdin"]
    assert f"번호: {m.id}" in prompt and far.name not in prompt and prompt.count("<<<MATERIAL\n") == 1
    b = opportunity_ai.latest_insight(db, o.id).briefing
    assert b["next_actions"] == ["교체 시기를 묻는다", "견적을 보낸다"] and b["action_materials"] == [[m.id], []]
    part = user_client.get(f"/opportunities/{o.id}").text.split('id="brief"')[1].split("</section>")[0]
    assert f'href="/research/candidates/{m.id}"' in part and "26.12.28 조사" in part
    assert places(db, m) == [("opportunity", "ai", "다음 행동 1")] and places(db, far) == []


def test_old_research_is_not_given_to_review(app, user_client, db, settings, fake_claude):
    m = found(db, day=datetime(2026, 1, 5, 9))
    review(app, user_client, db, settings, fake_claude, ["견적을 보낸다"])
    assert m.name not in fake_claude.calls()[0]["stdin"]


# ---- 입찰 공고 ----

def test_bid_notice_shows_matching_materials(user_client, db):
    m, far = found(db), found(db, "도서관 좌석 예약", text="좌석 관리")
    n = BidNotice(no="R1", ord="000", title="가상시 노후 변압기 교체 공사", keyword="변압기")
    db.add(n)
    db.commit()
    page = user_client.get(f"/bids/{n.id}").text
    near = page.split("맞는 자료")[1].split("자료 고르기")[0]
    assert m.name in near and far.name not in near
    user_client.post(f"/materials/bid_notice/{n.id}/add", data={"material_ids": [m.id]})
    assert places(db, m) == [("bid_notice", "user", "")] and "붙여 둠" in user_client.get(f"/bids/{n.id}").text


# ---- 업무 보고 ----

def report(db, unit="week", start=date(2026, 12, 28), end=date(2027, 1, 3)):
    r = Report(unit=unit, period_start=start, period_end=end)
    db.add(r)
    db.commit()
    return r


def test_weekly_report_has_one_verified_trend_line(user_client, db, tmp_path):
    m = found(db)
    found(db, "확인 못 한 동향", SHUT)
    found(db, "지난주 동향", day=datetime(2026, 12, 20, 9))
    found(db, "정책 동향", area="policy")
    r = report(db)
    page = user_client.get(f"/reports/{r.id}?step=result").text
    part = page.split("이번 주 시장 동향")[1].split("</section>")[0]
    assert m.name in part and OPEN["url"] in part and "확인 못 한 동향" not in part
    c = reports.report_content(db, r)
    assert c["trend"] == {"label": "이번 주 시장 동향", "text": m.name, "source": OPEN["title"], "url": OPEN["url"], "day": "12-28"}
    for fmt in ("html", "md", "docx", "pptx"):
        path = write(c, fmt, tmp_path, "보고")
        assert path.stat().st_size > 0
        if fmt in ("html", "md"):
            text = path.read_text(encoding="utf-8")
            assert m.name in text and OPEN["url"] in text
    assert places(db, m) == []  # 확정하기 전에는 쓴 것이 아니다


def test_trend_is_frozen_when_confirmed_and_can_be_removed(user_client, db):
    m, other = found(db), found(db, "수요반응 시장 확대", day=datetime(2026, 12, 29, 9))
    r = report(db)
    assert reports.data_of(db, r)["market_trend"]["id"] == other.id
    user_client.post(f"/materials/report/{r.id}/add", data={"material_ids": [m.id]})
    db.expire_all()
    assert reports.data_of(db, r)["market_trend"]["id"] == m.id
    reports.confirm(db, r, None)
    db.commit()
    m.name = "바뀐 이름"
    db.commit()
    assert reports.data_of(db, r)["market_trend"]["text"] == "노후 변압기 교체 수요" and places(db, m) == [("report", "ai", "이번 주 시장 동향")]
    assert user_client.post(f"/materials/report/{r.id}/remove", data={"material_id": m.id}).status_code == 409
    reports.unconfirm(db, r)
    db.commit()
    user_client.post(f"/materials/report/{r.id}/remove", data={"material_id": m.id})
    db.expire_all()
    assert reports.data_of(db, r)["market_trend"] is None and places(db, m) == []  # 뺀 뒤에는 저절로 다른 것을 넣지 않는다
    assert "보고서에 넣지 않아요" in user_client.get(f"/reports/{r.id}?step=result").text


def test_only_weekly_reports_get_the_line(user_client, db):
    found(db)
    r = report(db, "month", date(2026, 12, 1), date(2026, 12, 31))
    assert reports.data_of(db, r)["market_trend"] is None and reports.report_content(db, r)["trend"] is None
    assert "이번 주 시장 동향" not in user_client.get(f"/reports/{r.id}?step=result").text


# ---- 보안팀 확인 2026-12-31 ----

def test_numbers_of_unverified_material_are_marked_when_an_idea_is_used(app, user_client, db, settings, fake_claude):
    shut = found(db, "전력 요금 인상 전망", SHUT, "요금이 31.7퍼센트 오른다")
    b = plan(app, user_client, db, settings, fake_claude, [{"text": "요금이 31.7% 올라요", "material_ids": [shut.id]}], shut)
    b.ideas = [{**b.ideas[0], "revenue_model": "31.7% 인상분을 나눈다", "rationale": "묶어 판다"}]
    db.commit()
    user_client.post(f"/bms/{b.id}/ideas/0/apply")
    db.expire_all()
    assert b.revenue_model == f"31.7% 인상분을 나눈다 {materials.MARK}" and "31.7" not in b.memo and materials.MARK not in b.memo


def test_next_step_suggestion_with_an_unverified_number_is_marked(app, user_client, db, settings, fake_claude):
    c = Customer(name="가상공장", industry="변압기 제조")
    o = Opportunity(name="가상공장 설비 진단", customer=c, stage=ontology.OPPORTUNITY_OPEN_STAGES[0])
    db.add_all([c, o, Activity(title="회의", kind="meeting", date=date(2026, 12, 20), raw_text="요금 이야기를 하기로 함", opportunities=[o])])
    db.commit()
    found(db, "변압기 전력 요금 전망", SHUT, "요금이 31.7퍼센트 오른다")
    fake_claude.set(mode="ok", result=json.dumps({"briefing": {}, "fields": {"next_step": {"value": "31.7% 인상을 설명한다", "evidence": "요금 이야기를 하기로 함"}}}, ensure_ascii=False))
    user_client.post(f"/opportunities/{o.id}/ai/review")
    work(app, settings, db)
    assert opportunity_ai.latest_insight(db, o.id).suggestions[0]["value"] == f"31.7% 인상을 설명한다 {materials.MARK}"


def test_report_files_do_not_carry_links_or_tags_from_material_names(db, tmp_path):
    found(db, "[눌러요](https://bad.example.test) <img src=x> 동향", {**OPEN, "title": "<b>기사</b> [1]"})
    c = reports.report_content(db, report(db))
    text = write(c, "md", tmp_path, "보고").read_text(encoding="utf-8")
    line = next(x for x in text.splitlines() if "이번 주 시장 동향" in x)
    assert "](https://bad" not in line and "<img" not in line and "<b>" not in line and f"](<{OPEN['url']}>)" in line
    assert "<img" not in write(c, "html", tmp_path, "보고").read_text(encoding="utf-8")
