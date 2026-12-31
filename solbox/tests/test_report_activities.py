"""업무 보고의 "활동 기록 정리" 구역: 집계의 활동 한 줄 정리, 기본 문구·숫자 확인, 화면, MD·워드·PPT."""
from datetime import date

from docx import Document
from pptx import Presentation

from app import report_files, reports
from app.models import Activity, Customer, Report

W2 = (date(2026, 11, 23), date(2026, 11, 29))


def _acts(db):
    c1, c2 = Customer(name="한빛시청"), Customer(name="누리병원")
    db.add_all([c1, c2])
    db.flush()
    a1 = Activity(title="CCTV 협의", raw_text="원문", summary_md="## 요약\n- 견적 3건 요청\n- 다음 주 현장 실사\n- 셋째 줄", kind="meeting", date=date(2026, 11, 24))
    a1.customers = [c1]
    a2 = Activity(title="통화", raw_text="담당자 교체 소식\n둘째 줄", summary_md="", kind="tapping", date=date(2026, 11, 25))
    a2.customers = [c1, c2]
    a3 = Activity(title="지난 주", raw_text="x", kind="meeting", date=date(2026, 11, 20))
    db.add_all([a1, a2, a3])
    db.commit()


def _report(db, confirm=False):
    r = Report(unit="week", period_start=W2[0], period_end=W2[1], status="planning")
    db.add(r)
    db.commit()
    if confirm:
        reports.confirm(db, r, None)
        db.commit()
    return r


def test_brief_lines():
    assert reports.activity_brief("# 제목\n- 하나\n\n- 둘\n- 셋") == "하나 · 둘"
    assert reports.activity_brief("", "원문 첫 줄\n둘째") == "원문 첫 줄"
    long = reports.activity_brief("가" * 400)
    assert len(long) == reports.BRIEF_CHARS and long.endswith("…")


def test_aggregate_and_default_note(db):
    _acts(db)
    data = reports.aggregate(db, "week", *W2)
    briefs = [a["brief"] for a in data["activities"]]
    assert briefs == ["견적 3건 요청 · 다음 주 현장 실사", "담당자 교체 소식"]
    note = reports.default_notes(data, [], [])["activities"]
    assert note == ["활동 기록 2건(회의 1건 · 고객 반응 확인 1건)으로 고객 2곳을 만났습니다."]
    assert reports.default_notes({"kpis": {}}, [], [])["activities"] == ["이 기간에 남긴 활동 기록은 없습니다."]


def test_note_numbers_allow_activity_facts(db):
    _acts(db)
    data = reports.aggregate(db, "week", *W2)
    ok = {"activities": ["활동 2건으로 고객 2곳, 견적 3건 요청을 받았어요."]}
    assert reports.note_warnings(ok, data) == {}
    bad = {"activities": ["활동 9건을 했어요."]}
    assert reports.note_warnings(bad, data) == {"activities": ["9"]}


def test_old_snapshot_without_brief_still_renders(db, tmp_path):
    r = _report(db, confirm=True)
    r.snapshot = {**r.snapshot, "activities": [{"id": 1, "date": "2026-11-24", "kind": "meeting", "title": "옛 기록", "customers": []}]}
    r.section_notes = {k: v for k, v in r.section_notes.items() if k != "activities"}  # 이 구역 전에 확정한 보고
    db.commit()
    c = reports.report_content(db, r)
    assert c["activities"] == [("11-24", "회의", "옛 기록", "", "")] and c["notes"]["activities"]
    assert "옛 기록" in report_files.write(c, "md", tmp_path, "o").read_text(encoding="utf-8")


def test_files_have_activity_section(db, tmp_path):
    _acts(db)
    c = reports.report_content(db, _report(db, confirm=True))
    md = report_files.write(c, "md", tmp_path, "a").read_text(encoding="utf-8")
    sec = md.split("### 고객 접점 · 활동 기록", 1)[1].split("###", 1)[0]
    assert "고객 2곳" in sec and "| 11-24 | 회의 · CCTV 협의 — 견적 3건 요청 · 다음 주 현장 실사 | 한빛시청 |" in sec
    assert "| 11-25 | 고객 반응 확인 | 통화 | 담당자 교체 소식 | 한빛시청, 누리병원 |" in md.split("## 부록. 활동 기록 전체", 1)[1]
    doc = Document(str(report_files.write(c, "docx", tmp_path, "a")))
    table = next(t for t in doc.tables if [x.text for x in t.rows[0].cells] == ["날짜", "종류", "활동", "정리", "고객"])
    assert table.rows[2].cells[4].text == "한빛시청, 누리병원" and "담당자 교체 소식" in table.rows[2].cells[3].text
    prs = Presentation(str(report_files.write(c, "pptx", tmp_path, "a")))
    texts = [sh.text_frame.text for sh in prs.slides[2].shapes if sh.has_text_frame]
    assert any(t.startswith("고객 접점 · 활동 기록") for t in texts) and any("CCTV 협의" in t for t in texts)


def test_files_cap_many_activities(db, tmp_path):
    db.add_all([Activity(title=f"활동 {i}", raw_text="x", kind="tapping", date=date(2026, 11, 24)) for i in range(45)])
    db.commit()
    c = reports.report_content(db, _report(db, confirm=True))
    md = report_files.write(c, "md", tmp_path, "m").read_text(encoding="utf-8")
    assert f"외 {45 - reports.AREA_ROWS}건" in md and md.count("| 11-24 | 고객 반응 확인 | 활동 ") == 45  # 영역은 줄이고 부록에는 모두
    prs = Presentation(str(report_files.write(c, "pptx", tmp_path, "m")))
    assert len(prs.slides) == 4
    assert any(f"외 {45 - report_files.SLIDE_AREA_ROWS}건" in sh.text_frame.text for sh in prs.slides[2].shapes if sh.has_text_frame)


def test_screen_card(user_client, db):
    _acts(db)
    r = _report(db)
    page = user_client.get(f"/reports/{r.id}?step=result").text
    assert "활동 기록 정리" in page and "견적 3건 요청 · 다음 주 현장 실사" in page
    assert 'id="notes-activities"' in page and "만난 고객 2곳" in page
