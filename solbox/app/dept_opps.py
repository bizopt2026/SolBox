"""사업부 영업기회: 주간 SAP 영업기회 엑셀을 읽고(`parse_workbook`) 저장된 건에 맞춘다(`apply_import`).

원본 칸(엑셀에 있는 칸)만 덮어쓰고, 솔박스가 더한 칸(고객·검토 상태·메모·후보·활동 기록 연결·AI 초안)은 건드리지 않는다."""
from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, fields
from datetime import date, datetime, timedelta
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import ontology
from .models import DeptOpportunity, DeptOpportunityImport

TRACKED = ("amount", "status_bucket", "expected_date")  # 바뀐 건 목록(changes)에 남기는 칸

HEADER_MAP = {
    "영업기회 관리코드": "code", "영업기회 관리명": "name", "소관부서": "dept", "영업부서명": "team", "사업중분류명": "category",
    "상태": "status_raw", "영업진척도": "progress", "수주(예상)금액": "amount", "수주금액": "won_amount", "예상수주일": "expected_date",
    "수주확정일": "won_date", "담당자": "owner", "발주처명": "client", "참여형태명": "participation", "비고": "remark", "최종변경일": "source_updated",
}
TEXT_FIELDS = ("code", "name", "dept", "team", "category", "status_raw", "owner", "client", "participation", "remark")
INT_FIELDS = ("progress", "amount", "won_amount")
DATE_FIELDS = ("expected_date", "won_date", "source_updated")
SOURCE_FIELDS = tuple(f for f in HEADER_MAP.values() if f != "code") + ("status_bucket",)  # 엑셀이 덮어쓰는 칸

MSG_DRM = "엑셀을 열 수 없습니다. 문서보안(DRM)이 걸려 있으면 문서보안을 푼 뒤 올려 주세요."
MSG_NOT_PIPELINE = "이 파일은 영업기회 엑셀이 아닙니다. 'SAP 영업기회' 파일(영업기회 관리코드 열이 있는 것)을 올려 주세요."


class DeptImportError(ValueError):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass
class ParsedRow:
    code: str
    name: str = ""
    dept: str = ""
    team: str = ""
    category: str = ""
    status_raw: str = ""
    progress: int | None = None
    amount: int | None = None
    won_amount: int | None = None
    expected_date: date | None = None
    won_date: date | None = None
    owner: str = ""
    client: str = ""
    participation: str = ""
    remark: str = ""
    source_updated: date | None = None


@dataclass
class Parsed:
    rows: list[ParsedRow]
    skipped: int = 0


def _clean(v) -> str:
    return "" if v is None else str(v).replace("　", " ").strip()


def _to_int(v) -> int | None:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(round(v))
    s = _clean(v).replace(",", "").replace("%", "").replace("원", "").strip()
    try:
        return int(round(float(s)))
    except ValueError:
        return None


def _to_date(v) -> date | None:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    if isinstance(v, (int, float)):  # 엑셀 직렬수 (1899-12-30 기준)
        try:
            return (datetime(1899, 12, 30) + timedelta(days=float(v))).date()
        except (OverflowError, ValueError):
            return None
    s = _clean(v)
    m = re.fullmatch(r"(\d{4})\s*[-./]\s*(\d{1,2})\s*[-./]\s*(\d{1,2})(?:[ T].*)?", s)
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return None


def parse_workbook(path: Path) -> Parsed:
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except (zipfile.BadZipFile, InvalidFileException) as e:
        raise DeptImportError(MSG_DRM) from e
    try:
        ws = wb.worksheets[0]
        it = ws.iter_rows(values_only=True)
        header = next(it, None)
        cols: dict[int, str] = {}
        for i, h in enumerate(header or ()):
            key = HEADER_MAP.get(_clean(h))
            if key and key not in cols.values():
                cols[i] = key
        if "code" not in cols.values() or "name" not in cols.values():
            raise DeptImportError(MSG_NOT_PIPELINE)
        rows: list[ParsedRow] = []
        seen: set[str] = set()
        skipped = 0
        for raw in it:
            if not any(_clean(c) for c in raw):
                continue  # 빈 줄은 세지 않는다
            vals: dict = {}
            for i, key in cols.items():
                v = raw[i] if i < len(raw) else None
                if key in TEXT_FIELDS:
                    vals[key] = _clean(v)
                elif key in INT_FIELDS:
                    vals[key] = _to_int(v)
                else:
                    vals[key] = _to_date(v)
            code = vals.get("code", "")
            if not code or code in seen:
                skipped += 1
                continue
            seen.add(code)
            rows.append(ParsedRow(**vals))
        return Parsed(rows=rows, skipped=skipped)
    finally:
        wb.close()


def apply_import(db: Session, parsed: Parsed, *, filename: str, user_id: int | None, now: datetime | None = None) -> DeptOpportunityImport:
    """읽은 줄을 저장된 건에 맞춘다 (커밋은 부른 쪽). 코드로 한 번에 읽어 dict 로 맞춘다."""
    now = now or datetime.now()
    existing = {d.code: d for d in db.scalars(select(DeptOpportunity))}
    created = updated = removed = 0
    changes: list[dict] = []
    present: set[str] = set()
    for r in parsed.rows:
        present.add(r.code)
        vals = {f.name: getattr(r, f.name) for f in fields(ParsedRow) if f.name != "code"}
        vals["status_bucket"] = ontology.dept_opp_bucket(r.status_raw)
        d = existing.get(r.code)
        if d is None:
            d = DeptOpportunity(code=r.code, active=True, first_seen_at=now, last_seen_at=now, **vals)
            db.add(d)
            db.flush()
            created += 1
            changes.append({"id": d.id, "new": True})
            continue
        diff = {f: [getattr(d, f), vals[f]] for f in SOURCE_FIELDS if getattr(d, f) != vals[f]}
        for f in diff:
            setattr(d, f, vals[f])
        d.active = True
        d.last_seen_at = now
        if diff:
            updated += 1
            tracked = {f: [_jsonable(a), _jsonable(b)] for f, (a, b) in diff.items() if f in TRACKED}
            if tracked:
                changes.append({"id": d.id, "fields": tracked})
    for code, d in existing.items():
        if code not in present and d.active:
            d.active = False
            removed += 1
    imp = DeptOpportunityImport(
        created_by_id=user_id, filename=filename, total=len(parsed.rows), created=created, updated=updated,
        removed=removed, skipped=parsed.skipped, changes=changes, created_at=now,
    )
    db.add(imp)
    db.flush()
    return imp


def _jsonable(v):
    return v.isoformat() if isinstance(v, date) else v
