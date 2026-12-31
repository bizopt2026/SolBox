"""업무 보고 한 장 구성 (2026-12-03 개편): 핵심 숫자·계획 대비 실적·영역별 있었던 일·계획/계획 외 구분·이슈 카드, HTML·PPT·워드·MD."""
import re
from datetime import date, datetime

from docx import Document
from pptx import Presentation
from sqlalchemy import select

from app import report_files, reports
from app.models import (
    Activity, Customer, CustomerNeed, FollowUp, Initiative, Opportunity, OpportunityStageChange, Partner, Report, ReportPlanItem, Solution,
)

W1 = (date(2026, 11, 16), date(2026, 11, 22))
W2 = (date(2026, 11, 23), date(2026, 11, 29))


def at(day: int, hour: int = 10) -> datetime:
    return datetime(2026, 11, day, hour)


def world(db, *, link_plan=True, confirm=True):
    """지난 주 확정 보고(계획 4건) + 이번 주 기록: 활동 3·영업기회 2(수주 1)·니즈 1·솔루션 1·파트너 1·후속 조치(완료 1, 기한 지남 1)·이슈 1."""
    big, side, fresh = Customer(name="대한물류"), Customer(name="그린리테일"), Customer(name="새고객<b>", created_at=at(24))
    db.add_all([big, side, fresh])
    db.flush()
    won = Opportunity(name="스마트 창고 관제", customer_id=big.id, stage="negotiating")
    other = Opportunity(name="매장 동선 분석", customer_id=side.id, stage="discovery")
    db.add_all([won, other])
    db.commit()
    for ch in db.scalars(select(OpportunityStageChange)):
        ch.changed_at = at(10)  # 만든 기록은 지난 기간으로 돌린다
    won.created_at = other.created_at = at(10)
    db.commit()
    won.stage = "won"
    db.commit()
    db.scalars(select(OpportunityStageChange).where(OpportunityStageChange.to_stage == "won")).one().changed_at = at(25, 15)
    other.stage = "proposing"
    db.commit()
    db.scalars(select(OpportunityStageChange).where(OpportunityStageChange.to_stage == "proposing")).one().changed_at = at(27)

    a1 = Activity(title="계약 조건 협의", raw_text="x", summary_md="- 3년 계약 합의\n- 12월 착수", kind="meeting", date=date(2026, 11, 25))
    a1.customers, a1.opportunities = [big], [won]
    a2 = Activity(title="매장 분석 관심 확인", raw_text="1월 재접촉", kind="tapping", date=date(2026, 11, 23))
    a2.customers = [side]
    a3 = Activity(title="파트너 소개", raw_text="외관 검사", kind="partner", date=date(2026, 11, 27))
    db.add_all([a1, a2, a3])
    db.flush()
    db.add_all([
        CustomerNeed(activity_id=a2.id, customer_id=side.id, content="매장 동선 분석\n둘째 줄", created_at=at(23, 11)),
        Solution(name="AI 외관 검사", created_at=at(27, 11)),
        Partner(name="비전AI랩", created_at=at(27, 12)),
        FollowUp(activity_id=a1.id, task="보안 점검표 회신", owner="김", done=True, done_at=at(26)),
        FollowUp(activity_id=a2.id, task="소개 자료 발송", owner="정", due=date(2026, 11, 26)),
        Initiative(title="견적 단가 기준표", kind="issue", status="open", created_at=at(27)),
    ])
    db.commit()

    prev = Report(unit="week", period_start=W1[0], period_end=W1[1], status="confirmed")
    db.add(prev)
    db.commit()
    db.add_all([
        ReportPlanItem(report_id=prev.id, position=0, task="대한물류 계약 협의", owner="김", result="done", customer_id=big.id if link_plan else None,
                       opportunity_id=won.id if link_plan else None),
        ReportPlanItem(report_id=prev.id, position=1, task="견적 회신", owner="이", result="doing", result_note="단가 검토 지연"),
        ReportPlanItem(report_id=prev.id, position=2, task="공모 검토", owner="박", result="todo"),
        ReportPlanItem(report_id=prev.id, position=3, task="재방문", owner="정", result="dropped", result_note="1월로 연기"),
    ])
    r = Report(unit="week", period_start=W2[0], period_end=W2[1], status="planning", highlights_md="- 단가 기준표 결정 요청", direction="착수 준비")
    db.add(r)
    db.commit()
    reports.sync_carry(db, r)
    r.plan_items.append(ReportPlanItem(report_id=r.id, position=9, task="착수 회의", owner="김", due=date(2026, 12, 2)))
    db.commit()
    if confirm:
        reports.confirm(db, r, None)
        db.commit()
    return r


def content(db, **kw):
    return reports.report_content(db, world(db, **kw))


def test_top_numbers_and_others(db):
    c = content(db)
    assert [t[0] for t in c["top"]] == ["지난 계획 완료", "활동 기록", "영업기회 진전", "기한 지난 후속 조치"]
    assert c["top"][0][1:] == ("1/4", "25%", "")
    assert c["top"][2][1] == "2" and c["top"][2][3] == "ok" and "수주 1" in c["top"][2][2]
    assert c["top"][3][1] == "1" and c["top"][3][3] == "bad"
    assert "새 고객 니즈 1" in c["others"] and "새 파트너 1" in c["others"] and "제안" not in c["others"]  # 0 인 숫자는 빼고 보인다


def test_check_rows_show_what_was_done(db):
    c = content(db)
    first = c["check_rows"][0]
    assert first["result_label"] == "완료" and first["did"][0].startswith("11-25 영업기회 스마트 창고 관제: 협상 → 수주")
    assert any("계약 조건 협의" in d for d in first["did"])
    assert c["check_rows"][1]["carried"] and not c["check_rows"][3]["carried"]
    assert c["tally"] == {"done": 1, "doing": 1, "todo": 1, "dropped": 1, "": 0}


def test_areas_tags_and_days(db):
    c = content(db)
    keys = [a["key"] for a in c["areas"]]
    assert keys == ["sales", "contact", "sourcing", "planning", "followups"] and c["quiet"] == []
    assert c["tagging"] and c["event_total"] == 11 and c["event_extra"] == 4
    sales = c["areas"][0]["rows"]
    assert [(r[1], r[4]) for r in sales] == [("스마트 창고 관제", "plan"), ("매장 동선 분석", "extra")]
    contact = {r[1]: r[4] for r in c["areas"][1]["rows"]}
    assert contact == {"고객 반응 확인 · 매장 분석 관심 확인": "extra", "회의 · 계약 조건 협의": "plan", "파트너 미팅 · 파트너 소개": ""}
    sourcing = {r[1]: (r[3], r[4]) for r in c["areas"][2]["rows"]}
    assert sourcing["매장 동선 분석"] == ("고객 니즈", "extra") and sourcing["AI 외관 검사"] == ("새 솔루션", "")
    assert sourcing["새고객<b>"] == ("새 고객", "extra")
    assert c["event_plan"] == 2 and c["event_total"] == sum(a["total"] for a in c["areas"])
    assert [d[0] for d in c["days"]] == ["월 11-23", "화 11-24", "수 11-25", "목 11-26", "금 11-27"]
    assert sum(d[1] for d in c["days"]) == sum(a["total"] for a in c["areas"] if a["key"] != "planning")  # 과제 줄은 날짜가 없다


def test_no_tags_without_plan_links(db):
    c = content(db, link_plan=False)
    assert not c["tagging"] and all(r[4] == "" for a in c["areas"] for r in a["rows"])
    assert c["check_rows"][0]["did"] == []


def test_old_snapshot_without_links(db):
    r = world(db)
    snap = dict(r.snapshot)
    snap.pop("links")
    snap.pop("found")
    r.snapshot = snap
    db.commit()
    c = reports.report_content(db, r)
    assert not c["tagging"] and c["check_rows"][0]["did"] == []
    assert "sourcing" not in [a["key"] for a in c["areas"]]  # 옛 스냅숏에는 새로 생긴 목록이 없다 (숫자는 그 밖의 숫자 줄에 남는다)
    assert "새 고객 니즈 1" in c["others"]


def test_issue_cards(db):
    c = content(db)
    tones = [(t, title) for t, title, _ in c["issue_cards"]]
    assert tones[0] == ("bad", "기한 지남 · 소개 자료 발송")
    assert ("warn", "열린 이슈 · 견적 단가 기준표") in tones and ("ask", "건의") in tones


def test_headline_falls_back_to_notes(db):
    r = world(db)
    assert reports.report_content(db, r)["headline"][0].startswith("활동 기록 3건")
    r.summary_md = "- 수주 확정\n- 계획 25%"
    db.commit()
    assert reports.report_content(db, r)["headline"] == ["수주 확정", "계획 25%"]


def test_html_file(db, tmp_path):
    c = content(db)
    path = report_files.write(c, "html", tmp_path, "보고")
    html = path.read_text(encoding="utf-8")
    assert path.suffix == ".html" and html.startswith("<!DOCTYPE html>")
    assert "새고객&lt;b&gt;" in html and "새고객<b>" not in html  # 기록의 글은 글로만 들어간다
    for head in ("지난 주 계획 대비 실적", "이번 주에 있었던 일", "이슈 · 요청", "다음 주 계획", "부록: 활동 기록 전체"):
        assert head in html
    assert not re.search(r"""(src|href)=["']?https?:""", html)  # 바깥 주소를 부르지 않는다
    assert 'class="pill plan"' in html and 'class="pill extra"' in html


def test_pptx_always_four_slides(db, tmp_path):
    prs = Presentation(str(report_files.write(content(db), "pptx", tmp_path, "p")))
    assert len(prs.slides) == 4
    titles = [sl.shapes[1].text_frame.text for sl in prs.slides]
    assert titles == ["주간 업무 보고 — 이번 주 요약", "지난 주 계획 대비 실적 (완료 1/4)", "이번 주에 있었던 일 (모두 11건 · 계획 2 · 계획 외 4)", "이슈 · 다음 주 계획"]


def test_pptx_four_slides_when_empty(db, tmp_path):
    r = Report(unit="week", period_start=W2[0], period_end=W2[1], status="planning")
    db.add(r)
    db.commit()
    reports.confirm(db, r, None)
    db.commit()
    c = reports.report_content(db, r)
    assert c["areas"] == [] and c["check_rows"] == []
    prs = Presentation(str(report_files.write(c, "pptx", tmp_path, "e")))
    assert len(prs.slides) == 4
    html = report_files.write(c, "html", tmp_path, "e").read_text(encoding="utf-8")
    assert "점검할 지난 주 계획이 없습니다." in html and "남은 기록이 없습니다." in html


def test_docx_and_md_same_order(db, tmp_path):
    c = content(db)
    doc = Document(str(report_files.write(c, "docx", tmp_path, "d")))
    heads = [p.text for p in doc.paragraphs if p.style.name == "Heading 2"]
    assert heads == ["1. 지난 주 계획 대비 실적 (완료 1/4)", "2. 이번 주에 있었던 일 (모두 11건 · 계획 2 · 계획 외 4)", "3. 이슈·요청",
                     f"4. 다음 주 계획 ({c['next_period']})", "부록. 활동 기록 전체"]
    md = report_files.write(c, "md", tmp_path, "m").read_text(encoding="utf-8")
    assert [ln for ln in md.splitlines() if ln.startswith("## ")] == ["## 핵심 요약"] + ["## " + h for h in heads[:4]] + ["## 부록. 활동 기록 전체"]
    assert "### 영업 · 영업기회와 제안" in md
