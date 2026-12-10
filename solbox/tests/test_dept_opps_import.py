"""본부 영업기회 엑셀 읽기·맞추기."""
from datetime import date, datetime, timedelta

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from app import dept_opps
from app.dept_opps import DeptImportError, TRACKED, apply_import, parse_workbook
from app.models import Activity, Customer, DeptOppSolution, DeptOpportunity, Solution

HEADERS = ["영업기회 관리코드", "영업기회 관리명", "소관부서", "영업부서명", "사업중분류명", "상태", "영업진척도", "수주(예상)금액",
           "수주금액", "예상수주일", "수주확정일", "담당자", "발주처명", "참여형태명", "비고", "최종변경일"]


def make_xlsx(path, rows, headers=HEADERS):
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for r in rows:
        ws.append(r)
    wb.save(path)
    return path


def row(code, name="건", status="영업기회", amount=1000, **kw):
    d = {"영업기회 관리코드": code, "영업기회 관리명": name, "소관부서": "NW", "영업부서명": "팀", "사업중분류명": "무선", "상태": status,
         "영업진척도": 50, "수주(예상)금액": amount, "수주금액": None, "예상수주일": date(2026, 3, 1), "수주확정일": None,
         "담당자": "홍", "발주처명": "고객", "참여형태명": "단독", "비고": "", "최종변경일": date(2026, 2, 1)}
    d.update(kw)
    return [d.get(h) for h in HEADERS]


def test_parse_basic(tmp_path):
    headers = [" 영업기회 관리명", "영업기회 관리코드　", "상태 ", "　수주(예상)금액"]
    p = make_xlsx(tmp_path / "a.xlsx", [["가", "C1", "영업기회", 5], ["나", None, "영업기회", 1], ["다", "C2", "수주완료", 2], ["라", "C1", "영업기회", 3]], headers)
    parsed = parse_workbook(p)
    assert [(r.code, r.name, r.status_raw, r.amount) for r in parsed.rows] == [("C1", "가", "영업기회", 5), ("C2", "다", "수주완료", 2)]
    assert parsed.skipped == 2


def test_parse_mixed_cells(tmp_path):
    rows = [
        row("A", **{"예상수주일": datetime(2026, 1, 15, 0, 0), "수주(예상)금액": "1,200,000", "영업진척도": "80%"}),
        row("B", **{"예상수주일": 46037, "수주(예상)금액": None, "영업진척도": None}),
        row("C", **{"예상수주일": "2026.01.15"}),
        row("D", **{"예상수주일": "2026-01-15"}),
    ]
    parsed = parse_workbook(make_xlsx(tmp_path / "m.xlsx", rows))
    a, b, c, d = parsed.rows
    assert a.expected_date == b.expected_date == c.expected_date == d.expected_date == date(2026, 1, 15)
    assert a.amount == 1200000 and b.amount is None
    assert a.progress == 80 and b.progress is None


def test_not_pipeline_file(tmp_path):
    p = make_xlsx(tmp_path / "x.xlsx", [["a", "b"]], ["이름", "값"])
    with pytest.raises(DeptImportError) as e:
        parse_workbook(p)
    assert "이 파일은 영업기회 엑셀이 아니에요" in e.value.message
    drm = tmp_path / "drm.xlsx"
    drm.write_bytes(b"SCDSA002" + b"\x00" * 100)
    with pytest.raises(DeptImportError) as e:
        parse_workbook(drm)
    assert "문서보안을 푼 뒤 올려 주세요" in e.value.message


def _parsed(tmp_path, name, rows):
    return parse_workbook(make_xlsx(tmp_path / name, rows))


def test_apply_counts(db, tmp_path):
    t0 = datetime(2026, 12, 1, 9, 0)
    p1 = _parsed(tmp_path, "1.xlsx", [row("A"), row("B"), row("C")])
    imp1 = apply_import(db, p1, filename="1.xlsx", user_id=None, now=t0)
    db.commit()
    assert (imp1.total, imp1.created, imp1.updated, imp1.removed, imp1.skipped) == (3, 3, 0, 0, 0)
    ids = {d.code: d.id for d in db.scalars(select(DeptOpportunity))}
    p2 = _parsed(tmp_path, "2.xlsx", [row("A", amount=2000), row("B"), row("D")])
    imp2 = apply_import(db, p2, filename="2.xlsx", user_id=None, now=t0 + timedelta(days=7))
    db.commit()
    assert (imp2.total, imp2.created, imp2.updated, imp2.removed) == (3, 1, 1, 1)
    by = {d.code: d for d in db.scalars(select(DeptOpportunity))}
    assert by["C"].active is False and by["A"].active and by["D"].active
    new_id = by["D"].id
    assert {"id": ids["A"], "fields": {"amount": [1000, 2000]}} in imp2.changes
    assert {"id": new_id, "new": True} in imp2.changes
    assert TRACKED == ("amount", "status_bucket", "expected_date")
    imp3 = apply_import(db, p2, filename="2.xlsx", user_id=None, now=t0 + timedelta(days=14))
    assert (imp3.created, imp3.updated, imp3.removed) == (0, 0, 0)


def test_updated_counts_only_tracked_fields(db, tmp_path):
    """"바뀜" 은 금액·상태(묶음)·예상수주일이 바뀐 건만 센다. 다른 원본 칸은 값만 맞춘다."""
    t0 = datetime(2026, 12, 1, 9, 0)
    apply_import(db, _parsed(tmp_path, "1.xlsx", [row("A"), row("B"), row("C"), row("D")]), filename="1.xlsx", user_id=None, now=t0)
    db.commit()
    rows2 = [
        row("A", **{"최종변경일": date(2026, 12, 9), "비고": "새 비고", "영업진척도": 70, "담당자": "김"}),  # 안 셈
        row("B", amount=2000),
        row("C", status="수주완료"),
        row("D", **{"예상수주일": date(2026, 6, 1)}),
    ]
    imp = apply_import(db, _parsed(tmp_path, "2.xlsx", rows2), filename="2.xlsx", user_id=None, now=t0 + timedelta(days=7))
    db.commit()
    assert imp.updated == 3 and len(imp.changes) == 3
    a = db.scalar(select(DeptOpportunity).where(DeptOpportunity.code == "A"))
    assert (a.remark, a.progress, a.owner, a.source_updated) == ("새 비고", 70, "김", date(2026, 12, 9))  # 값은 맞췄다


def test_reimport_keeps_human_fields(db, tmp_path):
    t0 = datetime(2026, 12, 1, 9, 0)
    apply_import(db, _parsed(tmp_path, "1.xlsx", [row("A", name="옛")]), filename="1.xlsx", user_id=None, now=t0)
    cust, sol = Customer(name="한빛"), Solution(name="관제")
    act = Activity(raw_text="미팅")
    db.add_all([cust, sol, act])
    db.flush()
    d = db.scalar(select(DeptOpportunity))
    d.customer_id, d.review_status, d.memo = cust.id, "candidate", "메모"
    d.ai_suggestions = [{"solution_id": sol.id}]
    d.candidates.append(DeptOppSolution(solution_id=sol.id, reason="r", source="manual"))
    d.activities.append(act)
    db.commit()
    imp = apply_import(db, _parsed(tmp_path, "2.xlsx", [row("A", name="새", status="수주완료", amount=9)]), filename="2.xlsx", user_id=None, now=t0 + timedelta(days=7))
    db.commit()
    db.refresh(d)
    assert d.name == "새" and d.status_bucket == "won" and imp.updated == 1
    assert (d.customer_id, d.review_status, d.memo) == (cust.id, "candidate", "메모")
    assert d.ai_suggestions == [{"solution_id": sol.id}]
    assert [c.solution_id for c in d.candidates] == [sol.id] and [a.id for a in d.activities] == [act.id]
    apply_import(db, _parsed(tmp_path, "3.xlsx", [row("Z")]), filename="3.xlsx", user_id=None, now=t0 + timedelta(days=14))
    db.commit()
    db.refresh(d)
    assert d.active is False
    apply_import(db, _parsed(tmp_path, "4.xlsx", [row("A"), row("Z")]), filename="4.xlsx", user_id=None, now=t0 + timedelta(days=21))
    db.commit()
    db.refresh(d)
    assert d.active is True and d.first_seen_at == t0 and d.last_seen_at == t0 + timedelta(days=21)


def test_parse_progress_percent_format_and_numeric_code(tmp_path):
    rows = [row("1001.0", **{"영업진척도": 0.8}), row("B", **{"영업진척도": 1}), row("C", **{"영업진척도": 0}), row("D", **{"영업진척도": 0.255})]
    rows[0][0] = 1001.0  # 숫자 칸으로 들어온 관리코드
    a, b, c, d = parse_workbook(make_xlsx(tmp_path / "n.xlsx", rows)).rows
    assert a.code == "1001" and a.progress == 80
    assert b.progress == 1 and c.progress == 0 and d.progress == 26  # 서식 없는 칸: 1 은 % 숫자 그대로


def test_parse_progress_percent_number_format(tmp_path):
    from openpyxl import load_workbook

    p = make_xlsx(tmp_path / "pct.xlsx", [row("A", **{"영업진척도": 1}), row("B", **{"영업진척도": 0.8}), row("C", **{"영업진척도": 0.05}), row("D", **{"영업진척도": 80})])
    wb = load_workbook(p)
    ws = wb.active
    col = HEADERS.index("영업진척도") + 1
    for r in (2, 3, 4):
        ws.cell(row=r, column=col).number_format = "0%"
    wb.save(p)
    a, b, c, d = parse_workbook(p).rows
    assert (a.progress, b.progress, c.progress, d.progress) == (100, 80, 5, 80)


def test_parse_broken_zip_and_overflow(tmp_path):
    import zipfile

    p = tmp_path / "broken.xlsx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("a.txt", "x")
    with pytest.raises(DeptImportError) as e:
        parse_workbook(p)
    assert "이 파일은 영업기회 엑셀이 아니에요" in e.value.message
    assert dept_opps._to_int(float("inf")) is None and dept_opps._to_int(float("nan")) is None
