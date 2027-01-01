"""본부 영업기회: 주간 SAP 영업기회 엑셀을 읽고(`parse_workbook`) 저장된 건에 맞춘다(`apply_import`).

원본 칸(엑셀에 있는 칸)만 덮어쓰고, 솔박스가 더한 칸(고객·검토 상태·메모·후보·활동 기록 연결·AI 초안)은 건드리지 않는다."""
from __future__ import annotations

import re
import zipfile
from collections.abc import Collection
from dataclasses import dataclass, fields
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from sqlalchemy import Select, and_, exists, func, or_, select
from sqlalchemy.orm import Session, selectinload

from . import aliases, candidates, guards, materials, money, ontology, visibility
from .ai.tasks import normalize_name
from .models import Activity, AIJob, Customer, DeptOppSolution, DeptOppThemeRun, DeptOpportunity, DeptOpportunityImport, ResearchTopic, Solution, User, activity_dept_opportunities
from .search import like_pattern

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

MSG_XLS = "옛 엑셀(.xls) 파일이에요. 엑셀에서 .xlsx 로 저장한 뒤 올려 주세요."
MSG_DRM = "엑셀을 열 수 없어요. 문서보안(DRM)이 걸려 있으면 문서보안을 푼 뒤 올려 주세요."
MSG_NOT_PIPELINE = "이 파일은 영업기회 엑셀이 아니에요. 'SAP 영업기회' 파일(영업기회 관리코드 열이 있는 것)을 올려 주세요."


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
    missing: tuple[str, ...] = ()  # 엑셀에 없는 원본 칸 (엑셀 제목 그대로)


def _clean(v) -> str:
    return "" if v is None else str(v).replace("　", " ").strip()


def _to_int(v) -> int | None:
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        try:
            return int(round(v))
        except (OverflowError, ValueError):  # inf·nan
            return None
    s = _clean(v).replace(",", "").replace("%", "").replace("원", "").strip()
    try:
        return int(round(float(s)))
    except (ValueError, OverflowError):
        return None


def _to_progress(v, number_format: str = "") -> int | None:
    """진행률 %. 백분율 서식("%" 가 든 칸)의 숫자는 비율이라 100 을 곱한다 (1 → 100, 0.8 → 80). 서식이 없으면 0~1 사이 소수만 비율로 보고 나머지는 % 숫자 그대로."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        if "%" in (number_format or ""):
            return _to_int(v * 100)
        if isinstance(v, float) and 0 < v < 1:
            return int(round(v * 100))
    return _to_int(v)


def _to_code(v) -> str:
    """관리코드. 숫자 칸으로 온 코드(1001.0)는 소수점 없이 "1001"."""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return _clean(v)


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


def parse_workbook(path: Path, old_format_name: str = "") -> Parsed:
    try:
        wb = load_workbook(path, read_only=True, data_only=True)
    except (zipfile.BadZipFile, InvalidFileException) as e:
        if old_format_name and old_format_name.lower().endswith(".xls"):
            raise DeptImportError(MSG_XLS) from e
        raise DeptImportError(MSG_DRM) from e
    except (KeyError, OSError) as e:  # 압축은 열리지만 엑셀 모양이 아닌 파일
        raise DeptImportError(MSG_NOT_PIPELINE) from e
    it = None
    try:
        ws = wb.worksheets[0]
        it = ws.iter_rows()
        header = next(it, None)
        cols: dict[int, str] = {}
        for i, h in enumerate(header or ()):
            key = HEADER_MAP.get(_clean(h.value))
            if key and key not in cols.values():
                cols[i] = key
        if "code" not in cols.values() or "name" not in cols.values():
            raise DeptImportError(MSG_NOT_PIPELINE)
        rows: list[ParsedRow] = []
        seen: set[str] = set()
        skipped = 0
        for raw in it:
            if not any(_clean(c.value) for c in raw):
                continue  # 빈 줄은 세지 않는다
            vals: dict = {}
            for i, key in cols.items():
                cell = raw[i] if i < len(raw) else None
                v = cell.value if cell is not None else None
                if key == "code":
                    vals[key] = _to_code(v)
                elif key in TEXT_FIELDS:
                    vals[key] = _clean(v)
                elif key == "progress":
                    vals[key] = _to_progress(v, getattr(cell, "number_format", ""))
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
        return Parsed(rows=rows, skipped=skipped, missing=tuple(h for h, key in HEADER_MAP.items() if key not in cols.values()))
    except (KeyError, OSError, IndexError) as e:  # 읽는 중에 드러나는 깨진 파일 (시트가 없다 등)
        raise DeptImportError(MSG_NOT_PIPELINE) from e
    finally:
        if it is not None:
            it.close()  # 중간에 멈춘 줄 읽기가 시트 파일을 잡고 있으면 Windows 에서 파일을 옮기지 못한다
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
        tracked = {f: [_jsonable(a), _jsonable(b)] for f, (a, b) in diff.items() if f in TRACKED}
        if tracked:  # "바뀜" 은 금액·상태·예상수주일이 바뀐 건만 센다 (2026-12-10: 최종변경일·비고·진척도만 바뀐 건까지 세면 수백 건이 된다)
            updated += 1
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


# ---- 목록 걸러 보기 ----
AMT_CHOICES = {"big": "10억 이상", "mid": "1억~10억", "small": "1억 미만"}
BUCKET_CHOICES = ("open", "won", "dropped", "all")
SORT_CHOICES = tuple(c for c, _ in ontology.LIST_SORTS["dept_opportunity"])
_EOK = 100_000_000


@dataclass
class ListParams:
    """목록·대시보드 링크가 같이 쓰는 걸러 보기. 빈 글자는 "걸지 않음"이다 (bucket 만 기본 `open`)."""

    bucket: str = "open"  # open / won / dropped / all
    q: str = ""
    amt: str = ""  # big / mid / small
    review: str = ""  # ontology.DEPT_OPP_REVIEW 코드
    ai: bool = False  # AI 추천(ai_suggestions)이 있는 건
    new: bool = False  # 마지막 가져오기에서 새로 생긴 건
    dept: str = ""
    category: str = ""
    month: str = ""  # YYYY-MM / none(예상수주일 없음) / late(예상수주일이 지난 영업중)
    solution_id: int | None = None  # 이 솔루션이 후보인 건
    theme: str = ""  # <실행 번호>:<n> (AI ④ 테마 n 번의 건만, 틀린 값은 걸지 않는다)
    gone: bool = False  # 최근 엑셀에서 빠진 건만
    closing: bool = False  # 예상수주일이 오늘~3개월 안인 건 (대시보드 "3개월 안 마감")
    cand: bool = False  # 업셀링 후보 솔루션이 하나라도 붙은 건
    act: bool = False  # 활동 기록이 하나라도 연결된 건
    sort: str = SORT_CHOICES[0]

    @classmethod
    def from_query(cls, m) -> "ListParams":
        """쿼리(`request.query_params` 나 dict)에서 읽는다. 틀린 값은 걸지 않은 것으로 본다."""
        def text(key: str, limit: int = 100) -> str:
            v = m.get(key)
            return v.strip()[:limit] if isinstance(v, str) else ""

        gone = text("gone") == "1"
        bucket = text("bucket")
        if bucket not in BUCKET_CHOICES:
            bucket = "all" if gone else "open"  # 빠진 건은 상태 구분이 어느 쪽이든 모두 본다
        month = text("month")
        if not (month in ("none", "late") or (re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month) and 1900 <= int(month[:4]) <= 9998)):
            month = ""
        sid = text("solution_id")
        sort = text("sort")
        return cls(
            bucket=bucket, q=text("q", 200), amt=text("amt") if text("amt") in AMT_CHOICES else "",
            review=text("review") if text("review") in ontology.DEPT_OPP_REVIEW else "", ai=text("ai") == "1", new=text("new") == "1",
            dept=text("dept"), category=text("category"), month=month,
            solution_id=int(sid) if sid.isascii() and sid.isdecimal() and len(sid) <= 12 else None,
            theme=text("theme"), gone=gone, closing=text("closing") == "1", cand=text("cand") == "1", act=text("act") == "1", sort=sort if sort in SORT_CHOICES else SORT_CHOICES[0],
        )


def add_months(d: date, n: int) -> date:
    """`d` 에서 n 달 뒤 같은 날 (없는 날이면 그 달 마지막 날)."""
    y, m = divmod(d.year * 12 + d.month - 1 + n, 12)
    m += 1
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    return min(d.replace(year=y, month=m, day=1) + timedelta(days=d.day - 1), nxt - timedelta(days=1))


CLOSING_MONTHS = 3  # "3개월 안 마감" 범위 (목록의 `closing`)
SOON_MONTHS = 1  # 이 안이어야 "곧 마감"이라고 말한다 (석 달 뒤 건을 "곧"이라고 하지 않게)


def latest_import(db: Session) -> DeptOpportunityImport | None:
    return db.scalar(select(DeptOpportunityImport).order_by(DeptOpportunityImport.created_at.desc(), DeptOpportunityImport.id.desc()).limit(1))


def with_activity(db: Session, user: User | None) -> set[int]:
    """`user` 가 볼 수 있는 활동 기록이 이어진 본부 건 번호. 대시보드의 숫자와 목록의 `act` 가 같이 쓴다 (숫자를 누르면 같은 건수가 나오게)."""
    link = activity_dept_opportunities.c
    pairs = list(db.execute(select(link.activity_id, link.dept_opportunity_id)))
    ids = sorted({a for a, _ in pairs})
    readable: set[int] = set()
    for i in range(0, len(ids), 500):
        readable.update(db.scalars(select(Activity.id).where(Activity.id.in_(ids[i:i + 500]))))  # 화면의 세션이 거르는 것(팀 대화에서 나온 일 …)도 함께 뺀다
    seen = visibility.visible_ids(db, Activity, readable, visibility.viewer_of(user) if user is not None else None)
    return {d for a, d in pairs if a in seen}


def list_query(db: Session, params: ListParams, today: date, *, ordered: bool = True, joined: Collection[int] = (), user: User | None = None) -> Select:
    """`params` 에 맞는 본부 영업기회를 고르는 질의 (정렬 포함, 쪽 나누기는 부른 쪽).
    - `new`: 마지막 가져오기가 만든 건 = `first_seen_at` 이 그 가져오기의 `created_at` 과 같은 건 (`apply_import` 가 둘에 같은 `now` 를 쓴다).
      가져온 적이 없으면 아무것도 맞지 않는다.
    - `late`: 예상수주일이 오늘보다 앞이고 영업중인 건. `closing`: 예상수주일이 오늘부터 3달 뒤(포함)까지. `theme`: 그 실행의 그 테마 건 번호만 (`theme_ids`).
    - `joined`: 보는 사람의 영업기회로 이어진 건 (`opportunity_sources.joined`). 그 사람의 "미검토"에서는 뺀다 (저장된 검토 상태는 그대로).
    - `user`: 보는 사람. `act`(활동 기록이 있는 건)는 그 사람이 볼 수 있는 기록으로 센다 (`with_activity`)."""
    D = DeptOpportunity
    stmt = select(D)
    conds = [D.active.is_(False) if params.gone else D.active.is_(True)]
    if params.bucket != "all":
        conds.append(D.status_bucket == params.bucket)
    q = params.q.strip()
    if q:
        like = like_pattern(q)
        conds.append(or_(*(c.like(like, escape="\\") for c in (D.name, D.client, D.owner, D.team, D.remark, D.code))))
    if params.amt == "big":
        conds.append(D.amount >= 10 * _EOK)
    elif params.amt == "mid":
        conds.append(and_(D.amount >= _EOK, D.amount < 10 * _EOK))
    elif params.amt == "small":
        conds.append(D.amount < _EOK)
    if params.review:
        conds.append(D.review_status == params.review)
        if joined and params.review == ontology.DEPT_OPP_REVIEW_DEFAULT:
            conds.append(D.id.not_in(sorted(joined)))
    if params.ai:
        conds.append(live_draft_exists())
    if params.new:
        imp = latest_import(db)
        conds.append(D.first_seen_at == imp.created_at if imp is not None else D.id.is_(None))
    if params.dept:
        conds.append(D.dept == params.dept)
    if params.category:
        conds.append(D.category == params.category)
    if params.month == "none":
        conds.append(D.expected_date.is_(None))
    elif params.month == "late":
        conds += [D.expected_date < today, D.status_bucket == "open"]
    elif params.month:
        y, mo = int(params.month[:4]), int(params.month[5:])
        conds += [D.expected_date >= date(y, mo, 1), D.expected_date < (date(y + 1, 1, 1) if mo == 12 else date(y, mo + 1, 1))]
    if params.solution_id is not None:
        conds.append(exists().where(DeptOppSolution.dept_opportunity_id == D.id, DeptOppSolution.solution_id == params.solution_id))
    if params.theme and (tids := theme_ids(db, params.theme)) is not None:
        conds.append(D.id.in_(tids))
    if params.closing:
        conds += [D.expected_date >= today, D.expected_date <= add_months(today, CLOSING_MONTHS)]
    if params.cand:
        conds.append(exists().where(DeptOppSolution.dept_opportunity_id == D.id))
    if params.act:
        conds.append(D.id.in_(sorted(with_activity(db, user))))
    stmt = stmt.where(*conds)
    if not ordered:
        return stmt
    if params.sort == "expected":
        return stmt.order_by(D.expected_date.is_(None), D.expected_date, D.id)
    if params.sort == "recent":
        return stmt.order_by(D.first_seen_at.desc(), D.id.desc())
    return stmt.order_by(D.amount.is_(None), D.amount.desc(), D.id)


# ---- 사업분류로 묶어 보기 ----
GROUP_SHOWN = 50  # 묶음마다 보이는 줄 수


@dataclass
class Group:
    """사업분류 한 묶음. `dept` 는 묶음 안 건들의 본부가 하나로 같으면 그 이름, 섞여 있으면 빈 글자.
    `rows` 는 받은 순서(= 고른 정렬) 그대로 앞 50건, 나머지 수는 `more`."""

    category: str
    dept: str
    count: int
    amount: int
    candidates: int  # 후보 솔루션이 하나라도 있는 건 수
    unreviewed: int
    rows: list
    more: int


def group_rows(rows, joined: Collection[int] = ()) -> list[Group]:
    """이미 걸러 정렬된 건들을 사업분류로 묶는다 (한 번 읽은 목록을 파이썬에서 묶으므로 질의 수는 건수와 무관).
    묶음 순서는 `ontology.dept_opp_order_key("category")`, 분류가 빈 건은 맨 뒤."""
    by: dict[str, list] = {}
    for d in rows:
        by.setdefault(d.category or "", []).append(d)
    out = []
    for cat in sorted(by, key=lambda c: (c == "", ontology.dept_opp_order_key("category", c))):
        items = by[cat]
        depts = {d.dept or "" for d in items}
        out.append(Group(
            category=cat, dept=depts.pop() if len(depts) == 1 else "", count=len(items), amount=sum(d.amount or 0 for d in items),
            candidates=sum(1 for d in items if d.candidates), unreviewed=sum(1 for d in items if d.review_status == "unreviewed" and not (joined and d.id in joined)),
            rows=items[:GROUP_SHOWN], more=max(0, len(items) - GROUP_SHOWN),
        ))
    return out


# ---- 업셀링 후보·고객 안내 (상세 화면) ----
def add_candidate(db: Session, opp: DeptOpportunity, solution_id: int, reason: str, source: str = "") -> bool:
    """업셀링 후보 솔루션을 잇는다 (커밋은 부른 쪽). 이미 있으면 False(이유는 그대로). 후보가 생기면 미검토 건은 "후보 있음"으로 올린다."""
    if any(c.solution_id == solution_id for c in opp.candidates):
        return False
    opp.candidates.append(DeptOppSolution(solution_id=solution_id, reason=" ".join((reason or "").split())[:300], source=source))
    if opp.review_status == "unreviewed":
        opp.review_status = "candidate"
    guards.touch(opp)
    return True


def picked_by(db: Session, opp: DeptOpportunity, solution_id: int, user: User) -> bool:
    """지금 후보로 있는 그 솔루션을 마지막으로 고른 사람이 나인가 (연결 이력 R56): 아니면 "방금 고른 것 되돌리기"를 내거나 하지 않는다."""
    from app import link_history

    last = link_history.last_change(db, "R56", "dept_opportunity", [opp.id], "solution", solution_id).get(opp.id)
    return last is not None and last.action == "added" and last.changed_by_id == user.id and any(c.solution_id == solution_id for c in opp.candidates)


def remove_candidate(db: Session, opp: DeptOpportunity, solution_id: int) -> bool:
    """업셀링 후보를 뺀다 (커밋은 부른 쪽). 없으면 False. 검토 상태는 사람이 정한 것이라 그대로 둔다."""
    for c in list(opp.candidates):
        if c.solution_id == solution_id:
            opp.candidates.remove(c)
            guards.touch(opp)
            return True
    return False


HINT_MIN = 2  # 포함 비교에 쓰는 이름의 최소 글자 수 (정규형 기준)


def customer_hints(db: Session, opp: DeptOpportunity, limit: int = 3) -> list[Customer]:
    """발주처명과 이름·다른 이름이 같거나 서로 포함하는 고객 (공백·기호·대소문자·㈜·(주)·주식회사 무시, `normalize_name(company=True)`).
    같은 이름 먼저, 그다음 포함, 각각 이름순. 이미 이어진 고객은 뺀다. 안내만 하고 잇지 않는다."""
    key = normalize_name(opp.client or "", True)
    if len(key) < HINT_MIN:
        return []
    exact, partial = [], []
    for c in db.scalars(select(Customer).order_by(Customer.name, Customer.id)):
        if c.id == opp.customer_id:
            continue
        names = [k for k in aliases.keys_of(c, True) if len(k) >= HINT_MIN]
        if key in names:
            exact.append(c)
        elif any(k in key or key in k for k in names):
            partial.append(c)
    return (exact + partial)[:limit]


# ---- AI ① 건별 솔루션 매칭 (`dept_opp_upsell`): 초안(`ai_suggestions`) → 사람이 반영·버리기 ----
MATERIAL_MAX = 80  # 솔루션 재료 상한 (보류가 아닌 것, 넘으면 최근 고친 순)
BATCH_MAX = 30  # 목록 "미검토 건 AI 추천" 한 번의 상한
SUGGEST_MAX = 3  # 건마다 추천 수 상한
UPSELL_KIND = "dept_opp_upsell"
NO_SOLUTIONS = "추천할 솔루션이 없어요 (보류가 아닌 솔루션이 하나도 없어요)."
NO_SOLUTIONS_OR_MATERIALS = "추천할 재료가 없어요 (보류가 아닌 솔루션도, 이 건에 맞는 리서치 자료도 없어요)."
POINT_MATERIALS = 4  # 한 건을 볼 때 함께 주는 리서치 자료 수
POINT_MATERIALS_BATCH = 20  # 여러 건을 한꺼번에 볼 때 자료 수 상한 (건마다 두 건씩 고른다)
CITED_PLACE = "AI 업셀링 포인트"  # 쓰인 곳에 적는 자리


def point_materials(db: Session, rows: list[DeptOpportunity]) -> list[materials.Info]:
    """업셀링 포인트의 근거로 줄 리서치 자료 (중복 없이): 건마다 사람이 붙인 것과 맞는 것."""
    picker, each, out = materials.Picker(db), POINT_MATERIALS if len(rows) == 1 else 2, {}
    for d in rows:
        for m in materials.for_ai(db, "dept_opportunity", d.id, materials.text_of("dept_opportunity", d), each, picker=picker):
            out.setdefault(m.id, m)
    return list(out.values())[:max(POINT_MATERIALS_BATCH, each)]


def solution_material(db: Session) -> list[Solution]:
    """AI에 보낼 솔루션: 보류가 아닌 것 최대 80개, 최근 고친 순."""
    stmt = select(Solution).where(Solution.stage != ontology.STAGE_HOLD)
    return list(db.scalars(stmt.order_by(Solution.updated_at.desc(), Solution.id.desc()).limit(MATERIAL_MAX)))


def _line(text: str, limit: int) -> str:
    return " ".join((text or "").split())[:limit]


def material_text(solutions) -> str:
    """솔루션 재료 글: 줄마다 "번호 N: 이름 — 소개 / 분야 / 사업방식"."""
    lines = []
    for s in solutions:
        types = ", ".join(ontology.BUSINESS_TYPES[c] for c in s.business_type_codes if c in ontology.BUSINESS_TYPES) or "사업방식 미정"
        lines.append(f"번호 {s.id}: {_line(s.name, 80)} — {_line(s.summary, 160) or '(소개 없음)'} / {s.field.name if s.field else '분야 미지정'} / {types}")
    return "\n".join(lines)


def opportunity_text(rows) -> str:
    """본부 영업기회 재료 글: 줄마다 "번호 N: 이름 / 발주처 / 사업분류 / 소관부서 / 비고"."""
    return "\n".join(
        f"번호 {d.id}: {_line(d.name, 120) or '(이름 없음)'} / 발주처 {_line(d.client, 60) or '-'} / 사업분류 {_line(d.category, 30) or '-'}"
        f" / 소관부서 {_line(d.dept, 30) or '-'} / 비고 {_line(d.remark, 200) or '-'}"
        for d in rows
    )


def fence(text: str) -> str:
    """신뢰할 수 없는 글을 `<<<DATA … DATA>>>` 구역에 넣는다. 글 안의 울타리 표시는 깨뜨린다 (다른 AI 작업의 MEMO 방식과 같다)."""
    safe = (text or "").replace("<<<", "< < <").replace(">>>", "> > >")
    return f"<<<DATA\n{safe}\nDATA>>>"


def _as_id(v) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, str) and v.strip().isascii() and v.strip().isdecimal() and len(v.strip()) <= 12:
        return int(v.strip())
    return None


def _material_ids(raw, sent: set[int]) -> list[int]:
    return list(dict.fromkeys(i for v in (raw if isinstance(raw, list) else []) if (i := _as_id(v)) in sent))[:3]


def lead_material(item: dict) -> int | None:
    """솔루션 없이 자료만으로 낸 포인트를 가리키는 자료 번호 (첫 근거 자료). 솔루션이 있는 포인트면 None."""
    ids = item.get("material_ids")
    return ids[0] if item.get("solution_id") is None and isinstance(ids, list) and ids and isinstance(ids[0], int) else None


def clean_suggestions(db: Session, raw: list, *, opp_ids: set[int], solution_ids: set[int], material_ids: set[int] = frozenset()) -> dict[int, list[dict]]:
    """근거 자료는 보낸 번호만 `material_ids` 에 남긴다. 솔루션 번호가 비어 있어도 근거 자료가 있으면 "아직 맞는 솔루션 없음" 포인트로 받는다 (2026-12-31).
    AI 결과를 다듬는다: 보낸 영업기회·보낸 솔루션(지금도 보류가 아닌 것) 번호만, 이미 후보인 솔루션·중복은 빼고, 건마다 최대 3개.
    확신을 모르면 `low`. 보낸 건은 모두 키가 있다 (맞는 것이 없으면 빈 목록)."""
    ok = set(db.scalars(select(Solution.id).where(Solution.id.in_(solution_ids), Solution.stage != ontology.STAGE_HOLD))) if solution_ids else set()
    taken: set[tuple[int, int]] = set()
    if opp_ids:
        taken = {(a, b) for a, b in db.execute(select(DeptOppSolution.dept_opportunity_id, DeptOppSolution.solution_id).where(
            DeptOppSolution.dept_opportunity_id.in_(opp_ids)))}
    out: dict[int, list[dict]] = {i: [] for i in opp_ids}
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        oid = _as_id(item.get("dept_opportunity_id"))
        if oid not in out:
            continue
        items = out[oid]
        for sug in item.get("suggestions") or []:
            if len(items) >= SUGGEST_MAX:
                break
            if not isinstance(sug, dict):
                continue
            sid, cited = _as_id(sug.get("solution_id")), _material_ids(sug.get("material_ids"), material_ids)
            reason = _line(str(sug.get("reason") or ""), 300)
            if sug.get("solution_id") in (None, "", 0):  # 자료만으로 낸 포인트
                sid = None
                if not cited or not reason or any(lead_material(x) == cited[0] for x in items):
                    continue
            elif sid not in ok or (oid, sid) in taken or any(x["solution_id"] == sid for x in items):
                continue
            conf = sug.get("confidence")
            items.append({"solution_id": sid, "reason": reason, "confidence": conf if isinstance(conf, str) and conf in ontology.CONFIDENCE else "low",
                          **({"material_ids": cited} if cited else {})})
    return out


def set_suggestions(opp: DeptOpportunity, items: list[dict], now: datetime) -> None:
    """초안을 통째로 바꾼다 (새 list 대입) + AI가 확인한 때."""
    opp.ai_suggestions = [dict(x) for x in items]
    opp.ai_checked_at = now


def discard_suggestion(opp: DeptOpportunity, solution_id: int) -> bool:
    """초안에서 그 솔루션 항목을 뺀다 (새 list 대입). 없으면 False."""
    items = list(opp.ai_suggestions or [])
    rest = [x for x in items if x.get("solution_id") != solution_id]
    if len(rest) == len(items):
        return False
    opp.ai_suggestions = rest
    return True


def discard_point(opp: DeptOpportunity, material_id: int) -> bool:
    """초안에서 자료만으로 낸 포인트를 뺀다 (새 list 대입). 없으면 False."""
    items = list(opp.ai_suggestions or [])
    rest = [x for x in items if not (isinstance(x, dict) and lead_material(x) == material_id)]
    if len(rest) == len(items):
        return False
    opp.ai_suggestions = rest
    return True


def apply_point(db: Session, opp: DeptOpportunity, material_id: int, user) -> str:
    """자료만으로 낸 포인트를 반영한다: 근거 자료를 이 건에 붙이고 권할 말을 이유로 적는다 (커밋은 부른 쪽). 자료가 지워졌거나 보관했으면 `gone`."""
    item = next((x for x in (opp.ai_suggestions or []) if isinstance(x, dict) and lead_material(x) == material_id), None)
    if item is None:
        return GONE
    discard_point(opp, material_id)
    if material_id not in {m.id for m in materials.active(db)}:
        return GONE
    attach_evidence(db, opp, item, user)
    guards.touch(opp)
    return APPLIED


def attach_evidence(db: Session, opp: DeptOpportunity, item: dict, user) -> None:
    """반영한 포인트의 근거 자료를 이 건에 붙인다 (쓰인 곳에 남는다). 권할 말은 첫 자료의 이유로 적는다."""
    ids = [m.id for m in materials.by_ids(db, item.get("material_ids") or []) if m.candidate_shelved_at is None]
    if ids:
        materials.attach(db, "dept_opportunity", opp.id, ids[1:], user)
        materials.attach(db, "dept_opportunity", opp.id, ids[:1], user, note=item.get("reason") or "")


def record_points(db: Session, opp: DeptOpportunity) -> None:
    """지금 초안이 근거로 든 자료를 쓰인 곳에 "AI가 근거로 인용"으로 남긴다 (초안이 바뀌면 다시 센다). 커밋은 부르는 쪽."""
    ids = {i for x in opp.ai_suggestions or [] if isinstance(x, dict) for i in x.get("material_ids") or [] if isinstance(i, int)}
    materials.record_citations(db, "dept_opportunity", opp.id, {i: [CITED_PLACE] for i in ids})


APPLIED, EXISTS, GONE = "applied", "exists", "gone"  # apply_suggestion 의 결과


def apply_suggestion(db: Session, opp: DeptOpportunity, solution_id: int, user=None) -> str:
    """초안 항목을 업셀링 후보로 저장한다(`source="ai"`, 커밋은 부른 쪽). 어떤 경우든 항목은 초안에서 지운다.
    `applied`: 후보가 생겼다. `exists`: 이미 그 솔루션이 후보라 그대로 둔다. `gone`: 항목이 없거나 솔루션이 지워졌거나 보류가 되었다."""
    item = next((x for x in (opp.ai_suggestions or []) if x.get("solution_id") == solution_id), None)
    if item is None:
        return GONE
    discard_suggestion(opp, solution_id)
    sol = candidates.get_solution(db, solution_id)
    if sol is None or sol.stage == ontology.STAGE_HOLD:
        return GONE
    attach_evidence(db, opp, item, user)
    reason = materials.marked(item.get("reason") or "", materials.describe(db, materials.by_ids(db, item.get("material_ids") or [])).values())  # 근거를 확인하지 않은 말은 표시째 옮긴다
    return APPLIED if add_candidate(db, opp, solution_id, reason, source="ai") else EXISTS


def live_draft_exists():
    """초안에 지금도 쓸 수 있는 포인트가 하나라도 있다 (`shown_suggestions` 와 같은 규칙, SQL 쪽): 지워지거나 보류가 되지 않은 솔루션, 또는 솔루션 없이 쓸 수 있는 근거 자료."""
    je = func.json_each(DeptOpportunity.ai_suggestions).table_valued("value")
    t = Solution.__table__.alias("draft_target")  # 표로 읽는다: ORM 읽기 거르기(candidates)는 자료를 빼므로 조건을 여기에 다 적는다
    sid, lead = func.json_extract(je.c.value, "$.solution_id"), func.json_extract(je.c.value, "$.material_ids[0]")
    return exists().select_from(je).where(or_(
        exists().where(t.c.id == sid, t.c.stage != ontology.STAGE_HOLD, t.c.candidate_since.is_(None)),
        and_(sid.is_(None), exists().where(t.c.id == lead, t.c.candidate_since.is_not(None), t.c.candidate_shelved_at.is_(None)))))


def usable_solution_ids(db: Session) -> set[int]:
    """초안 항목으로 보일 수 있는 솔루션 번호 (보류가 아닌 것). 자료만으로 낸 포인트의 자료 번호는 음수로 함께 준다 (`live_draft_count` 가 읽는다)."""
    return set(db.scalars(select(Solution.id).where(Solution.stage != ontology.STAGE_HOLD))) | {-m.id for m in materials.active(db)}


def live_draft_count(opp: DeptOpportunity, usable: set[int]) -> int:
    return sum(1 for x in (opp.ai_suggestions or []) if isinstance(x, dict) and (x["solution_id"] if x.get("solution_id") is not None else -(lead_material(x) or 0)) in usable)


def shown_suggestions(db: Session, opp: DeptOpportunity) -> list[dict]:
    """화면에 보일 초안: 솔루션이 지워졌거나 보류가 된 항목, 근거 자료가 지워지거나 보관된 자료 포인트는 뺀다.
    항목마다 `solution`(자료만으로 낸 포인트는 None), `materials`(근거 자료 `materials.Info`), `lead`(자료 포인트의 번호)를 붙인다."""
    items = [x for x in (opp.ai_suggestions or []) if isinstance(x, dict)]
    ids = {x.get("solution_id") for x in items}
    sols = {s.id: s for s in db.scalars(select(Solution).where(Solution.id.in_(ids), Solution.stage != ontology.STAGE_HOLD))} if ids else {}
    infos = materials.describe(db, [m for m in materials.by_ids(db, [i for x in items for i in x.get("material_ids") or []]) if m.candidate_shelved_at is None])
    out = []
    for x in items:
        lead = lead_material(x)
        if x.get("solution_id") in sols or lead in infos:
            out.append({**x, "solution": sols.get(x.get("solution_id")), "materials": [infos[i] for i in x.get("material_ids") or [] if i in infos], "lead": lead})
    return out


def _active_job_ids():
    return select(AIJob.id).where(AIJob.status.in_(ontology.JOB_ACTIVE))


def job_of(db: Session, opp: DeptOpportunity) -> AIJob | None:
    """그 건에 걸린 AI 작업 (끝난 작업도 돌려준다: 실패 안내용). 없으면 None."""
    return db.get(AIJob, opp.ai_job_id) if opp.ai_job_id else None


def batch_targets(db: Session, limit: int = BATCH_MAX) -> list[DeptOpportunity]:
    """일괄 추천 대상: 영업중·엑셀에 있음·미검토·후보 없음·AI 초안 없음·AI 확인 전, 최근 생긴 순 최대 30건.
    이미 진행 중인 AI 작업이 걸린 건은 빼서 두 번 누르면 다음 건으로 넘어간다."""
    D = DeptOpportunity
    stmt = select(D).where(
        D.status_bucket == "open", D.active.is_(True), D.review_status == "unreviewed", D.ai_checked_at.is_(None),
        ~live_draft_exists(),
        ~exists().where(DeptOppSolution.dept_opportunity_id == D.id),
        or_(D.ai_job_id.is_(None), D.ai_job_id.not_in(_active_job_ids())),
    )
    return list(db.scalars(stmt.order_by(D.first_seen_at.desc(), D.id.desc()).limit(limit)))


def start_upsell(db: Session, rows: list[DeptOpportunity], user_id: int | None) -> AIJob:
    """AI 매칭 작업 하나를 넣고 대상마다 `ai_job_id` 를 같은 커밋에서 정한다 (처리기는 이 번호가 그대로인 건에만 쓴다)."""
    job = AIJob(kind=UPSELL_KIND, input={"ids": [d.id for d in rows]}, requester_id=user_id, priority=0, status="pending")
    db.add(job)
    db.flush()
    for d in rows:
        d.ai_job_id = job.id
    db.commit()
    return job


# ---- AI ② 솔루션 기준 역방향 찾기 (`dept_opp_for_solution`): 결과는 각 영업기회의 `ai_suggestions` 에 그 솔루션 항목으로 들어간다 ----
REVERSE_KIND = "dept_opp_for_solution"
REVERSE_MAX = 10  # 결과 상한
REVERSE_MATERIAL_MAX = 600  # 보내는 영업기회 상한 (금액 큰 순)
NO_DEPT_OPPS = "찾아볼 본부 영업기회가 없어요 (영업중이고 엑셀에 있는 건 중 이 솔루션이 아직 후보가 아닌 건이 하나도 없어요)."


def reverse_material(db: Session, solution_id: int) -> list[DeptOpportunity]:
    """AI에 보낼 영업기회: 영업중·엑셀에 있음·이 솔루션이 아직 후보가 아닌 건, 금액 큰 순(빈 금액은 뒤) 최대 600건."""
    D = DeptOpportunity
    stmt = select(D).where(
        D.status_bucket == "open", D.active.is_(True),
        ~exists().where(DeptOppSolution.dept_opportunity_id == D.id, DeptOppSolution.solution_id == solution_id),
    )
    return list(db.scalars(stmt.order_by(D.amount.is_(None), D.amount.desc(), D.id).limit(REVERSE_MATERIAL_MAX)))


def reverse_opportunity_text(rows) -> str:
    """영업기회 재료 글: 줄마다 "번호 N: 이름 / 발주처 / 사업분류"."""
    return "\n".join(f"번호 {d.id}: {_line(d.name, 120) or '(이름 없음)'} / 발주처 {_line(d.client, 60) or '-'} / 사업분류 {_line(d.category, 30) or '-'}" for d in rows)


def reverse_solution_text(sol: Solution) -> str:
    """솔루션 한 개의 재료 글: 이름·소개·분야·사업방식·상세 설명 앞부분."""
    types = ", ".join(ontology.BUSINESS_TYPES[c] for c in sol.business_type_codes if c in ontology.BUSINESS_TYPES) or "사업방식 미정"
    return "\n".join((
        f"이름: {_line(sol.name, 80)}", f"소개: {_line(sol.summary, 300) or '(소개 없음)'}",
        f"분야: {sol.field.name if sol.field else '분야 미지정'}", f"가능한 사업방식: {types}",
        f"상세 설명 앞부분: {_line(sol.description, 600) or '(없음)'}",
    ))


def clean_reverse(raw: list, *, opp_ids: set[int]) -> list[dict]:
    """역방향 결과를 다듬는다: 보낸 영업기회 번호만, 중복은 빼고 최대 10개. 확신을 모르면 `low`."""
    out: list[dict] = []
    seen: set[int] = set()
    for item in raw or []:
        if len(out) >= REVERSE_MAX:
            break
        if not isinstance(item, dict):
            continue
        oid = _as_id(item.get("dept_opportunity_id"))
        if oid not in opp_ids or oid in seen:
            continue
        seen.add(oid)
        conf = item.get("confidence")
        out.append({"dept_opportunity_id": oid, "reason": _line(str(item.get("reason") or ""), 300),
                    "confidence": conf if isinstance(conf, str) and conf in ontology.CONFIDENCE else "low"})
    return out


def put_suggestion(opp: DeptOpportunity, solution_id: int, reason: str, confidence: str) -> None:
    """초안에 그 솔루션 항목을 덧붙이거나(이미 있으면 바꾼다) 한다 (새 list 대입, `ai_checked_at`·`ai_job_id` 는 그대로)."""
    rest = [x for x in (opp.ai_suggestions or []) if not (isinstance(x, dict) and x.get("solution_id") == solution_id)]
    opp.ai_suggestions = [*rest, {"solution_id": solution_id, "reason": reason, "confidence": confidence}]


def reverse_job(db: Session, solution_id: int) -> AIJob | None:
    """그 솔루션의 활성(대기·실행 중) 역방향 작업. 작업 표에서 찾는다 (솔루션 표에는 칸을 두지 않는다)."""
    for job in db.scalars(select(AIJob).where(AIJob.kind == REVERSE_KIND, AIJob.status.in_(ontology.JOB_ACTIVE)).order_by(AIJob.id)):
        if (job.input or {}).get("solution_id") == solution_id:
            return job
    return None


def drafts_for_solution(db: Session, solution_id: int) -> list[tuple[DeptOpportunity, dict]]:
    """그 솔루션 항목이 초안에 든 영업기회와 그 항목 (금액 큰 순). 이미 후보가 된 건은 뺀다."""
    D = DeptOpportunity
    stmt = select(D).where(func.json_array_length(D.ai_suggestions) > 0, D.active.is_(True),
                           ~exists().where(DeptOppSolution.dept_opportunity_id == D.id, DeptOppSolution.solution_id == solution_id))
    out = []
    for d in db.scalars(stmt.order_by(D.amount.is_(None), D.amount.desc(), D.id)):
        item = next((x for x in d.ai_suggestions if isinstance(x, dict) and x.get("solution_id") == solution_id), None)
        if item is not None:
            out.append((d, item))
    return out


def start_reverse(db: Session, solution_id: int, user_id: int | None) -> AIJob:
    job = AIJob(kind=REVERSE_KIND, input={"solution_id": solution_id}, requester_id=user_id, priority=0, status="pending")
    db.add(job)
    db.commit()
    return job


# ---- AI ③ 가져오기 뒤 업셀링 브리핑 (`dept_opp_briefing`): 결과는 가져오기 기록의 `briefing` ----
BRIEFING_KIND = "dept_opp_briefing"
BRIEFING_MATERIAL_MAX = 150  # 보내는 영업기회 상한 (금액 큰 순)
BRIEFING_PICKS_MAX = 5
BRIEFING_WATCH_MAX = 3
BRIEFING_SOLUTIONS_MAX = 3  # pick 하나의 솔루션 수 상한
NO_BRIEFING_MATERIAL = "브리핑할 건이 없어요 (이번 가져오기에서 새로 생기거나 금액·상태·예상수주일이 바뀐 영업중 건이 없어요)."
BRIEFING_FIELD_NAMES = {"amount": "금액", "status_bucket": "상태", "expected_date": "예상수주일"}


def briefing_material(db: Session, imp: DeptOpportunityImport) -> list[tuple[DeptOpportunity, dict | None]]:
    """브리핑 재료: 그 가져오기의 `changes` 중 새 건(`None`)과 바뀐 칸이 있는 건(`{칸: [이전, 지금]}`)인 영업중 건, 금액 큰 순 최대 150건."""
    by_id: dict[int, dict | None] = {}
    for ch in imp.changes or []:
        if not isinstance(ch, dict) or not isinstance(ch.get("id"), int):
            continue
        if ch.get("new"):
            by_id[ch["id"]] = None
        elif isinstance(ch.get("fields"), dict) and ch["fields"]:
            by_id[ch["id"]] = ch["fields"]
    if not by_id:
        return []
    D = DeptOpportunity
    stmt = select(D).where(D.id.in_(by_id), D.status_bucket == "open", D.active.is_(True))
    rows = db.scalars(stmt.order_by(D.amount.is_(None), D.amount.desc(), D.id).limit(BRIEFING_MATERIAL_MAX).options(selectinload(D.candidates).selectinload(DeptOppSolution.solution)))
    return [(d, by_id[d.id]) for d in rows]


def _change_value(field: str, v) -> str:
    if v in (None, ""):
        return "없음"
    if field == "amount" and isinstance(v, int) and not isinstance(v, bool):
        return money.format_amount(v)
    if field == "status_bucket":
        return ontology.DEPT_OPP_BUCKETS.get(v, str(v))
    return str(v)


def briefing_text(rows) -> str:
    """영업기회 재료 글: 줄마다 "번호 N: 이름 / 발주처 / 사업분류 / 소관부서 / 금액 / 예상수주일 / 신규|바뀐 칸 / 후보 있음"."""
    lines = []
    for d, ch in rows:
        parts = [f"번호 {d.id}: {_line(d.name, 120) or '(이름 없음)'}", f"발주처 {_line(d.client, 60) or '-'}", f"사업분류 {_line(d.category, 30) or '-'}",
                 f"소관부서 {_line(d.dept, 30) or '-'}", f"금액 {money.format_amount(d.amount) or '-'}",
                 f"예상수주일 {d.expected_date.isoformat() if d.expected_date else '-'}"]
        if ch is None:
            parts.append("신규")
        else:
            parts.append("바뀜 " + ", ".join(f"{BRIEFING_FIELD_NAMES.get(f, f)}: {_change_value(f, a[0])} → {_change_value(f, a[1])}"
                                          for f, a in ch.items() if isinstance(a, (list, tuple)) and len(a) == 2))
        if d.candidates:
            parts.append("후보 있음: " + ", ".join(_line(c.solution.name, 40) for c in d.candidates))
        lines.append(" / ".join(parts))
    return "\n".join(lines)


def start_briefing(db: Session, imp: DeptOpportunityImport, user_id: int | None) -> AIJob | None:
    """브리핑 작업을 넣고 가져오기에 작업 번호를 적는다 (처리기는 이 번호가 그대로일 때만 결과를 쓴다). 이전 결과는 비운다.
    AI가 꺼져 있거나(요청 세션의 `ai_off`) 재료(바뀐 건·솔루션)가 없으면 작업 없이 None."""
    if db.info.get("ai_off") or not briefing_material(db, imp) or not solution_material(db):
        return None
    job = AIJob(kind=BRIEFING_KIND, input={"import_id": imp.id}, requester_id=user_id, priority=0, status="pending")
    db.add(job)
    db.flush()
    imp.briefing_job_id, imp.briefing, imp.briefing_error = job.id, None, ""
    db.commit()
    return job


def clean_briefing(summary, picks, watch, *, opp_ids: set[int], solution_ids: set[int]) -> dict | None:
    """AI 결과를 다듬는다: pick 은 보낸 영업기회·보낸 솔루션 번호만(솔루션이 하나도 안 남으면 pick 을 버린다), 영업기회마다 하나, 최대 5개. watch 는 글 최대 3줄.
    요약이 비면 None (쓸 수 없는 결과)."""
    text = _line(summary if isinstance(summary, str) else "", 600)
    if not text:
        return None
    out_picks: list[dict] = []
    for p in picks or []:
        if len(out_picks) >= BRIEFING_PICKS_MAX:
            break
        if not isinstance(p, dict):
            continue
        oid = _as_id(p.get("dept_opportunity_id"))
        if oid not in opp_ids or any(x["dept_opportunity_id"] == oid for x in out_picks):
            continue
        sids: list[int] = []
        for v in p.get("solution_ids") or []:
            sid = _as_id(v)
            if sid in solution_ids and sid not in sids and len(sids) < BRIEFING_SOLUTIONS_MAX:
                sids.append(sid)
        if not sids:
            continue
        conf = p.get("confidence")
        out_picks.append({"dept_opportunity_id": oid, "solution_ids": sids, "approach": _line(str(p.get("approach") or ""), 200),
                          "reason": _line(str(p.get("reason") or ""), 300), "confidence": conf if isinstance(conf, str) and conf in ontology.CONFIDENCE else "low"})
    lines = [_line(w, 200) for w in (watch or []) if isinstance(w, str)]
    return {"summary": text, "picks": out_picks, "watch": [w for w in lines if w][:BRIEFING_WATCH_MAX]}


def briefing_view(db: Session, imp: DeptOpportunityImport) -> dict | None:
    """대시보드 카드에 보일 결과: pick 마다 영업기회와 지금도 쓸 수 있는(지워지거나 보류가 되지 않은) 솔루션을 붙인다. 번호 `n` 은 저장된 pick 의 순서."""
    br = imp.briefing
    if not isinstance(br, dict):
        return None
    picks = [p for p in br.get("picks") or [] if isinstance(p, dict)]
    opps = {d.id: d for d in db.scalars(select(DeptOpportunity).where(DeptOpportunity.id.in_([p.get("dept_opportunity_id") for p in picks])))} if picks else {}
    sids = {s for p in picks for s in p.get("solution_ids") or []}
    sols = {s.id: s for s in db.scalars(select(Solution).where(Solution.id.in_(sids), Solution.stage != ontology.STAGE_HOLD))} if sids else {}
    shown = []
    for n, p in enumerate(picks):
        d = opps.get(p.get("dept_opportunity_id"))
        if d is not None:
            shown.append({**p, "n": n, "opp": d, "solutions": [sols[s] for s in p.get("solution_ids") or [] if s in sols]})
    return {"summary": br.get("summary") or "", "picks": shown, "watch": [w for w in br.get("watch") or [] if isinstance(w, str)]}


def draft_pick(db: Session, imp: DeptOpportunityImport, n: int) -> tuple[DeptOpportunity, int] | None:
    """브리핑 pick `n` 의 솔루션들을 그 건의 초안에 덧붙인다(같은 솔루션은 바꾼다, `put_suggestion`; 후보는 만들지 않는다, 커밋은 부른 쪽).
    이미 후보인 솔루션·지워졌거나 보류가 된 솔루션은 뺀다. pick 이나 건이 없으면 None, 넣은 솔루션 수가 두 번째 값."""
    picks = imp.briefing.get("picks") if isinstance(imp.briefing, dict) else None
    if not isinstance(picks, list) or not 0 <= n < len(picks) or not isinstance(picks[n], dict):
        return None
    pick = picks[n]
    d = db.get(DeptOpportunity, pick.get("dept_opportunity_id")) if isinstance(pick.get("dept_opportunity_id"), int) else None
    if d is None:
        return None
    taken = {c.solution_id for c in d.candidates}
    ids = [s for s in pick.get("solution_ids") or [] if isinstance(s, int) and s not in taken]
    ok = set(db.scalars(select(Solution.id).where(Solution.id.in_(ids), Solution.stage != ontology.STAGE_HOLD))) if ids else set()
    count = 0
    conf = pick.get("confidence")
    for sid in ids:
        if sid in ok:
            put_suggestion(d, sid, _line(str(pick.get("reason") or ""), 300), conf if isinstance(conf, str) and conf in ontology.CONFIDENCE else "low")
            count += 1
    return d, count


# ---- AI ④ 업셀링 테마·공백 발굴 (`dept_opp_themes`): 결과는 `DeptOppThemeRun.themes`, 건수·금액은 코드가 센다 ----
THEMES_KIND = "dept_opp_themes"
THEME_MATERIAL_MAX = 800  # 보내는 영업기회 상한 (금액 큰 순)
THEME_MAX = 15
THEME_KEYWORDS_MAX = 5
THEME_REPS = 3  # 카드의 대표 건 수
THEME_RUNS_SHOWN = 10
NO_THEME_MATERIAL = "테마를 찾을 건이 없어요 (영업중이고 엑셀에 있는 건이 하나도 없어요)."
NO_THEMES = "AI가 쓸 수 있는 테마를 내지 못했어요."


def _open_active():
    D = DeptOpportunity
    return (D.status_bucket == "open", D.active.is_(True))


def theme_material(db: Session) -> tuple[list[DeptOpportunity], int]:
    """AI에 보낼 영업기회: 영업중·엑셀에 있음, 금액 큰 순(빈 금액은 뒤) 최대 800건. 둘째 값은 상한 때문에 빠진 건수."""
    D = DeptOpportunity
    total = db.scalar(select(func.count()).select_from(D).where(*_open_active())) or 0
    rows = list(db.scalars(select(D).where(*_open_active()).order_by(D.amount.is_(None), D.amount.desc(), D.id).limit(THEME_MATERIAL_MAX)))
    return rows, max(0, total - len(rows))


def active_topic_names(db: Session) -> str:
    """사용 중인 리서치 주제 이름 (AI가 같은 걸 키워드로 또 내지 않게). 없으면 "(없음)"."""
    names = []
    for n in db.scalars(select(ResearchTopic.name).where(ResearchTopic.is_active.is_(True)).order_by(ResearchTopic.id)):
        n = _line(n, 60)
        if n and n not in names:
            names.append(n)
    return "\n".join(f"- {n}" for n in names[:100]) or "(없음)"


def theme_job(db: Session) -> AIJob | None:
    """활성(대기·실행 중) 테마 찾기 작업."""
    return db.scalar(select(AIJob).where(AIJob.kind == THEMES_KIND, AIJob.status.in_(ontology.JOB_ACTIVE)).order_by(AIJob.id).limit(1))


def start_themes(db: Session, user_id: int | None) -> DeptOppThemeRun:
    """테마 찾기 작업과 실행 기록을 한 커밋에 만든다 (처리기는 기록의 `job_id` 가 이 작업일 때만 결과를 쓴다)."""
    run = DeptOppThemeRun(created_by_id=user_id, themes=[])
    db.add(run)
    db.flush()
    job = AIJob(kind=THEMES_KIND, input={"run_id": run.id}, requester_id=user_id, priority=0, status="pending")
    db.add(job)
    db.flush()
    run.job_id = job.id
    db.commit()
    return run


def _id_list(v, allowed: set[int]) -> list[int]:
    out: list[int] = []
    for x in v if isinstance(v, list) else []:
        i = _as_id(x)
        if i in allowed and i not in out:
            out.append(i)
    return out


def clean_themes(raw: list, *, opp_ids: set[int], solution_ids: set[int]) -> list[dict]:
    """AI 테마를 다듬는다: 15개까지, 번호는 보낸 것만(솔루션은 지금도 쓸 수 있는 것만), 영업기회가 0개인 테마는 버린다.
    솔루션이 하나도 안 남으면 `gap` 을 True 로 맞춘다. 건수·금액은 담지 않는다 (코드가 `theme_cards` 에서 센다)."""
    out: list[dict] = []
    for t in raw or []:
        if len(out) >= THEME_MAX:
            break
        if not isinstance(t, dict):
            continue
        oids = _id_list(t.get("dept_opportunity_ids"), opp_ids)
        name = _line(str(t.get("name") or ""), 60)
        if not oids or not name:
            continue
        sids = _id_list(t.get("solution_ids"), solution_ids)
        kws = []
        for k in t.get("keywords") or []:
            k = _line(k, 40) if isinstance(k, str) else ""
            if k and k not in kws and len(kws) < THEME_KEYWORDS_MAX:
                kws.append(k)
        out.append({"name": name, "summary": _line(str(t.get("summary") or ""), 200), "dept_opportunity_ids": oids, "solution_ids": sids,
                    "gap": bool(t.get("gap")) or not sids, "idea": str(t.get("idea") or "").strip()[:400],
                    "keywords": kws})
    return out


def theme_of(db: Session, text: str) -> tuple[DeptOppThemeRun, int, dict] | None:
    """`<실행 번호>:<n>` 로 그 테마. 틀린 값·없는 실행·범위 밖이면 None."""
    m = re.fullmatch(r"(\d{1,12}):(\d{1,4})", (text or "").strip())
    if not m:
        return None
    run = db.get(DeptOppThemeRun, int(m[1]))
    n = int(m[2])
    themes = run.themes if run is not None and isinstance(run.themes, list) else []
    if run is None or n >= len(themes) or not isinstance(themes[n], dict):
        return None
    return run, n, themes[n]


def theme_ids(db: Session, text: str) -> list[int] | None:
    found = theme_of(db, text)
    if found is None:
        return None
    return [i for i in found[2].get("dept_opportunity_ids") or [] if isinstance(i, int) and not isinstance(i, bool)]


@dataclass
class ThemeCard:
    n: int  # 저장된 순서 (걸러 보기·담기 주소에 쓴다)
    name: str
    summary: str
    gap: bool
    idea: str
    keywords: list[str]
    count: int  # 지금도 영업중·엑셀에 있는 건수
    amount: int
    url: str  # 이 건들만 보는 목록
    solutions: list  # [(Solution, 후보로 붙은 건 수)] 지금도 보류가 아닌 것
    reps: list  # 대표 건 (금액 큰 순 3)
    draftable: int  # AI 추천으로 담을 수 있는 건수


def _valid_solutions(db: Session, ids) -> dict[int, Solution]:
    ids = [i for i in ids if isinstance(i, int) and not isinstance(i, bool)]
    return {s.id: s for s in db.scalars(select(Solution).where(Solution.id.in_(ids), Solution.stage != ontology.STAGE_HOLD))} if ids else {}


def theme_cards(db: Session, run: DeptOppThemeRun) -> list[ThemeCard]:
    """저장된 테마를 카드로: 건수·금액·후보 수는 지금의 DB 에서 코드가 센다. 금액 큰 순 (같으면 저장 순서)."""
    themes = [t for t in (run.themes or []) if isinstance(t, dict)] if isinstance(run.themes, list) else []
    all_opp = {i for t in themes for i in t.get("dept_opportunity_ids") or [] if isinstance(i, int)}
    D = DeptOpportunity
    opps = {d.id: d for d in db.scalars(select(D).where(D.id.in_(all_opp), *_open_active()).options(selectinload(D.candidates)))} if all_opp else {}
    sols = _valid_solutions(db, {i for t in themes for i in t.get("solution_ids") or []})
    cards = []
    for n, t in enumerate(run.themes or []):
        if not isinstance(t, dict):
            continue
        rows = sorted((opps[i] for i in dict.fromkeys(t.get("dept_opportunity_ids") or []) if i in opps), key=lambda d: (d.amount is None, -(d.amount or 0), d.id))
        tsols = [sols[i] for i in t.get("solution_ids") or [] if i in sols]
        have = {s.id: sum(1 for d in rows if any(c.solution_id == s.id for c in d.candidates)) for s in tsols}
        draftable = sum(1 for d in rows if any(s.id not in {c.solution_id for c in d.candidates} for s in tsols))
        cards.append(ThemeCard(
            n=n, name=str(t.get("name") or ""), summary=str(t.get("summary") or ""), gap=bool(t.get("gap")) or not tsols, idea=str(t.get("idea") or ""),
            keywords=[k for k in t.get("keywords") or [] if isinstance(k, str)], count=len(rows), amount=sum(d.amount or 0 for d in rows),
            url="/dept-opportunities/list?" + urlencode({"theme": f"{run.id}:{n}"}), solutions=[(s, have[s.id]) for s in tsols],
            reps=rows[:THEME_REPS], draftable=draftable,
        ))
    return sorted(cards, key=lambda c: (-c.amount, c.n))


def draft_theme(db: Session, run: DeptOppThemeRun, n: int) -> tuple[int, int] | None:
    """테마 n 의 솔루션들을 그 테마의 영업중 건 초안에 덧붙인다 (`put_suggestion`, 이유는 테마 요약·이름, 확신 mid; 이미 후보인 솔루션은 건너뛴다. 커밋은 부른 쪽).
    없는 테마면 None, 아니면 (초안이 생긴 건 수, 넣은 항목 수)."""
    themes = run.themes if isinstance(run.themes, list) else []
    if not 0 <= n < len(themes) or not isinstance(themes[n], dict):
        return None
    t = themes[n]
    D = DeptOpportunity
    ids = [i for i in t.get("dept_opportunity_ids") or [] if isinstance(i, int) and not isinstance(i, bool)]
    sols = _valid_solutions(db, t.get("solution_ids") or [])
    reason = _line(str(t.get("summary") or "") or str(t.get("name") or ""), 300)
    opps = list(db.scalars(select(D).where(D.id.in_(ids), *_open_active()).options(selectinload(D.candidates)))) if ids else []
    touched = items = 0
    for d in opps:
        taken = {c.solution_id for c in d.candidates}
        put = [sid for sid in (t.get("solution_ids") or []) if sid in sols and sid not in taken]
        for sid in dict.fromkeys(put):
            put_suggestion(d, sid, reason, "mid")
            items += 1
        touched += bool(put)
    return touched, items
