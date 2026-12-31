"""리서치 자료 (사용자 결정 2026-12-31): 리서치에서 "자료로 담기"(전 이름 "후보로 등록")한 것은 솔루션이 아니라 리서치 메뉴에서 관리하는 리서치 자료다. 규칙은 이 파일 한 곳이다.
(코드 이름은 candidate, 화면 이름은 `ontology.CANDIDATE_PLACES["candidate"]`)

- **어떻게 가르나**: `solutions.candidate_since`(리서치 자료가 된 때)가 있으면 리서치 자료, 비어 있으면 솔루션이다. 같은 표의 같은 줄이라 번호·AI 대화·자료·이력·연결이
  옮겨도 그대로고, 옛 버전으로 돌아가면 그냥 솔루션으로 보인다 (잃는 것이 없다).
- **어떻게 거르나**: 모든 세션의 ORM 읽기(`select(Solution …)`: 목록·건수·고르기·AI 재료·집계)에서 리서치 자료를 저절로 뺀다 (`_skip_candidates`,
  팀 보기 범위 `visibility._scope_reads` 와 같은 방식). 그래서 새 화면이 리서치 자료를 잊어도 솔루션에 섞이지 않는다.
  - 리서치 자료까지 읽어야 하는 곳은 질의에 `.execution_options(**WITH)` 를 달거나 `with included(db):` 로 감싼다 (사본·원본 정리·리서치 화면·AI 대화 목록·이미 이어진 것).
  - 번호로 여는 읽기(`db.get`, `AppSession.get`)와 연결을 따라 읽는 것(`opportunity.solutions`, 지연 읽기·`selectinload` 모두)은 거르지 않는다:
    상세·대화·자료가 솔루션과 같은 코드를 쓰고, 이미 이어진 리서치 자료는 그 화면에 그대로 보여야 한다. 화면·사본은 이름 곁에 "리서치 자료"를 붙인다.
  - 폼이나 AI 가 보낸 번호로 리서치 자료를 **새로** 잇지 않게 하는 곳은 `get_solution`(리서치 자료면 None)으로 읽는다. 고르기 폼은 `choices`(솔루션 + 이미 고른 리서치 자료)를 쓰고
    저장은 `records.pick` 이 리서치 자료 번호도 받아 이미 이은 것을 끊지 않는다.
  - 건수(`relations.link_counts`: 목록의 "솔루션 3")에서는 뺀다. 상세 화면의 "연결된 것"에는 이름표를 붙여 보인다.
- **솔루션으로 올리는 길은 없다** (사용자 결정 2026-12-31). 옮긴 것을 되돌리는 것(`undo_move`, 방금 손으로 옮긴 것의 "되돌리기")만 있다.
- **옛 등록 옮기기** (`preview` → `move_all`, 관리자가 건수를 보고 누른다): 유래가 리서치인 솔루션을 단계·연결과 상관없이 모두 옮긴다. DB 를 먼저 복사하고
  한 트랜잭션으로 옮기며, 옮긴 번호를 `app_settings` 에 남겨 한꺼번에 되돌릴 수 있다 (리서치 › 옮기기 화면, `python -m app.cli candidates-undo`).
  다시 눌러도 옮길 것이 없으면 아무것도 하지 않는다. 유래가 비어 있는 옛 등록은 `suspects` 로 알려 사람이 하나씩 옮긴다 (`move_one`)."""
from __future__ import annotations

import logging
import re
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import event, func, or_, select, update
from sqlalchemy.orm import Session, with_loader_criteria

from app import ontology
from app.models import AppSetting, Solution, SolutionChange

log = logging.getLogger(__name__)

WITH_KEY = "with_candidates"
WITH = {WITH_KEY: True}  # `select(Solution).execution_options(**WITH)`: 리서치 자료까지 읽는다
INCLUDED_KEY = "candidates_included"  # 세션 info: 잠시 리서치 자료까지 읽는다 (`included`)
MOVED_KEY = "candidates_moved"  # app_settings: 옮긴 번호와 때 (되돌리기에 쓴다)
HISTORY_FIELD = "place"  # `solution_changes.field`: 솔루션 ↔ 리서치 자료
CHUNK = 500

# 옮기기 전에 알려 줄 연결: (이름, 관계, 도착 유형). 관계의 물리 위치는 온톨로지가 정본이다
LINKS = (
    ("제안 건", "R14", "proposal"), ("제안 건에 직접 추가", "R15", "proposal"), ("영업기회", "R28", "opportunity"), ("활동 기록", "R4", "activity"),
    ("사업 모델", "R33", "bm"), ("과제", "R42", "initiative"), ("본부 영업기회", "R56", "dept_opportunity"),
)
_REGISTERED_LINE = re.compile(r"(?m)^리서치\(\d{4}-\d{2}-\d{2}\)에서 등록\s*$")  # `research.register_item` 이 설명 끝에 적는 줄


# ---- 거르기 ----

_ONLY_SOLUTIONS = with_loader_criteria(Solution, Solution.candidate_since.is_(None), include_aliases=True, propagate_to_loaders=False)


@event.listens_for(Session, "do_orm_execute")
def _skip_candidates(state) -> None:
    if not state.is_select or state.is_column_load:
        return
    if state.is_relationship_load:
        # 함께 읽기(`selectinload`)는 바깥 질의의 조건을 물려받는다 (`propagate_to_loaders` 는 지연 읽기만 막는다): 떼지 않으면 옮긴 것이 이어진 기록에서
        # None·빈 목록이 되어 화면이 멈춘다 (보안팀 재현 2026-12-31). 이어진 것은 늘 그대로 읽는다
        if _ONLY_SOLUTIONS in state.statement._with_options:
            state.statement = state.statement._generate()
            state.statement._with_options = tuple(o for o in state.statement._with_options if o is not _ONLY_SOLUTIONS)
        return
    if state.session.info.get(INCLUDED_KEY) or state.execution_options.get(WITH_KEY):
        return
    state.statement = state.statement.options(_ONLY_SOLUTIONS)


@contextmanager
def included(db: Session):
    """이 안에서는 리서치 자료까지 읽는다 (사본 만들기·이관·지우기 전 영향처럼 전부를 봐야 하는 곳)."""
    before = db.info.get(INCLUDED_KEY)
    db.info[INCLUDED_KEY] = True
    try:
        yield db
    finally:
        if before is None:
            db.info.pop(INCLUDED_KEY, None)
        else:
            db.info[INCLUDED_KEY] = before


def url(solution_id: int) -> str:
    return f"/research/candidates/{solution_id}"


def is_candidate(obj) -> bool:
    return isinstance(obj, Solution) and obj.candidate_since is not None


def name_with_place(s: Solution) -> str:
    """글로 이름을 늘어놓는 곳(사본·사실 칸)의 이름: 리서치 자료면 "이름 (리서치 자료)"."""
    return f"{s.name} ({ontology.CANDIDATE_PLACES['candidate']})" if is_candidate(s) else s.name


def choices(db: Session, keep=()) -> list[Solution]:
    """고르기 칸의 목록: 솔루션 전부 + 이미 고른(`keep` 번호) 리서치 자료, 이름순."""
    ids = [i for i in (keep or ()) if isinstance(i, int)]
    cond = Solution.candidate_since.is_(None)
    return list(db.scalars(select(Solution).where(or_(cond, Solution.id.in_(ids)) if ids else cond).order_by(Solution.name, Solution.id).execution_options(**WITH)))


def get_solution(db: Session, number) -> Solution | None:
    """번호로 읽되 리서치 자료는 없는 것으로 본다: 폼·AI 가 보낸 번호로 새로 이을 때 쓴다."""
    found = db.get(Solution, number) if number is not None else None
    return None if found is None or is_candidate(found) else found


def candidate_ids(db: Session, ids) -> set[int]:
    """`ids` 중 리서치 자료인 번호 (코어 질의의 결과를 거를 때)."""
    ids, out = sorted(set(ids)), set()
    for i in range(0, len(ids), CHUNK):
        out.update(db.scalars(select(Solution.id).where(Solution.id.in_(ids[i:i + CHUNK]), Solution.candidate_since.is_not(None)).execution_options(**WITH)))
    return out


def listing(db: Session, *options) -> list[Solution]:
    """리서치 자료 전부, 최근에 등록한 것이 위."""
    return list(db.scalars(select(Solution).where(Solution.candidate_since.is_not(None)).options(*options)
                           .order_by(Solution.candidate_since.desc(), Solution.id.desc()).execution_options(**WITH)))


# ---- 옮기기 ----

def links_of(db: Session, ids) -> dict[int, list[tuple[str, int]]]:
    """이어진 기록 {번호: [("영업기회", 2), …]} (이어진 것이 없는 번호는 빠진다). 다른 팀의 기록도 센다 (팀 보기 범위를 잠시 푼다)."""
    from app import relations, visibility

    ids, out = sorted(set(ids)), {}
    with visibility.unfiltered(db), included(db):
        for label, key, to in LINKS:
            for start in range(0, len(ids), CHUNK):
                for i, n in relations.link_counts(db, "solution", ids[start:start + CHUNK], key, to).items():
                    out.setdefault(i, []).append((label, n))
    return out


def boxed_ids(db: Session, ids) -> set[int]:
    """`ids` 중 목표가 있는 해에 '박스 등록'에 들어간 번호 (목표 진척의 발굴 실적에 든 것, `goals._discovery`. 목표가 없는 해에 들어간 것은 실적이 아니다)."""
    ids, out = sorted(set(ids)), set()
    for i in range(0, len(ids), CHUNK):
        out.update(sid for sid, at in db.execute(select(SolutionChange.solution_id, SolutionChange.changed_at).where(
            SolutionChange.solution_id.in_(ids[i:i + CHUNK]), SolutionChange.field == "stage", SolutionChange.new_value == ontology.STAGE_BOXED))
            if "discovery" in ontology.GOAL_TARGETS.get(at.year, {}))
    return out


def _waiting(db: Session) -> list[Solution]:
    return list(db.scalars(select(Solution).where(Solution.origin_type == ontology.ORIGIN_RESEARCH).order_by(Solution.name, Solution.id)))


def waiting_count(db: Session) -> int:
    """아직 솔루션에 있는 리서치 유래 기록 수."""
    return db.scalar(select(func.count()).select_from(Solution).where(Solution.origin_type == ontology.ORIGIN_RESEARCH)) or 0


@dataclass
class Preview:
    """옮기기 전에 보여 주는 것. 아무것도 바꾸지 않는다."""
    rows: list[dict]  # {"solution", "links": [(이름, 건수)], "boxed": 발굴 실적에 든 것}
    linked: int
    boxed: int
    by_link: list[tuple[str, int]]  # 연결 종류마다 이어진 리서치 자료 수

    @property
    def total(self) -> int:
        return len(self.rows)


def preview(db: Session) -> Preview:
    found = _waiting(db)
    links, boxed = links_of(db, [s.id for s in found]), boxed_ids(db, [s.id for s in found])
    rows = [{"solution": s, "links": links.get(s.id, []), "boxed": s.id in boxed} for s in found]
    by_link = [(label, n) for label, _k, _t in LINKS if (n := sum(1 for r in rows if any(x == label for x, _n in r["links"])))]
    return Preview(rows, sum(1 for r in rows if r["links"]), len(boxed), by_link)


def _note(db: Session, solution_id: int, to_candidate: bool, user_id: int | None) -> None:
    a, b = ontology.CANDIDATE_PLACES["solution"], ontology.CANDIDATE_PLACES["candidate"]
    old, new = (a, b) if to_candidate else (b, a)
    db.add(SolutionChange(solution_id=solution_id, field=HISTORY_FIELD, old_value=old, new_value=new, changed_at=datetime.now(), changed_by_id=user_id))


def _set(db: Session, solution_id: int, since) -> bool:
    """구분만 바꾼다. 고친 때·고친 사람은 그대로 (열려 있는 고치기 폼이 충돌하지 않게). 이미 그 구분이면 바꾸지 않고 False."""
    now_is = Solution.candidate_since.is_(None) if since is not None else Solution.candidate_since.is_not(None)
    done = db.execute(update(Solution).where(Solution.id == solution_id, now_is).values(candidate_since=since, updated_at=Solution.updated_at)
                      .execution_options(synchronize_session=False)).rowcount
    return bool(done)


def _lock(db: Session) -> None:
    """SQLite 쓰기 잠금을 먼저 잡는다: 그 뒤에 읽은 것은 커밋할 때까지 남이 바꾸지 못한다."""
    db.rollback()
    db.execute(update(Solution).where(Solution.id == -1).values(candidate_since=None, updated_at=Solution.updated_at).execution_options(synchronize_session=False))


def _remember(db: Session, ids: list[int], backup: str) -> None:
    row = db.get(AppSetting, MOVED_KEY)
    before = row.value if row is not None and isinstance(row.value, dict) else {}
    moved = sorted({*(before.get("moved") or []), *ids})
    value = {"moved": moved, "at": datetime.now().isoformat(timespec="seconds"), "backup": backup or before.get("backup", ""), "undone_at": ""}
    if row is None:
        db.add(AppSetting(key=MOVED_KEY, value=value))
    else:
        row.value = value


def move_all(db: Session, user_id: int | None, db_path: Path) -> list[int]:
    """유래가 리서치인 솔루션을 모두 리서치 자료로 옮기고 커밋한다. 옮긴 번호 (없으면 빈 목록, 아무것도 하지 않는다).
    옮길 것이 있을 때만 먼저 DB 를 복사하고, 옮기기·이력·표시는 한 트랜잭션이라 중간에 멈추면 모두 취소된다. 두 번 눌러도 한 번만 옮긴다."""
    from app.migrate import copy_db

    if not waiting_count(db):
        return []
    copy = copy_db(db_path)
    _lock(db)
    ids = []
    for s in _waiting(db):
        if _set(db, s.id, s.created_at or datetime.now()):  # 리서치 자료가 된 때는 등록한 때로: 언제 뽑은 것인지 그대로 보인다
            _note(db, s.id, True, user_id)
            ids.append(s.id)
    if not ids:
        db.rollback()
        return []
    _remember(db, ids, str(copy))
    db.commit()
    db.expire_all()
    log.info("리서치 자료로 옮김: %d건, 복사본: %s", len(ids), copy)
    return ids


def move_one(db: Session, solution_id: int, user_id: int | None) -> bool:
    """솔루션 하나를 손으로 옮긴다 (유래가 빈 옛 등록). 옮겼으면 True. 커밋은 부르는 쪽."""
    _lock(db)
    if not _set(db, solution_id, datetime.now()):
        return False
    _note(db, solution_id, True, user_id)
    _remember(db, [solution_id], "")
    return True


def undo_one(db: Session, solution_id: int, user_id: int | None) -> bool:
    """손으로 옮긴 것 하나를 솔루션으로 되돌린다: 옮긴 기록에 있는 것만 (리서치에서 새로 등록한 리서치 자료는 솔루션이 된 적이 없다). 커밋은 부르는 쪽."""
    _lock(db)
    state = move_state(db) or {}
    if solution_id not in (state.get("moved") or []) or not _set(db, solution_id, None):
        return False
    _note(db, solution_id, False, user_id)
    db.get(AppSetting, MOVED_KEY).value = {**state, "moved": [i for i in state["moved"] if i != solution_id]}
    return True


def can_undo_one(db: Session, solution: Solution) -> bool:
    """이 리서치 자료에 "솔루션으로 되돌리기"를 보일 수 있나: 유래가 빈 옛 등록을 손으로 옮긴 것 (누가 누를 수 있는지는 라우터·화면이 `can_delete` 로 본다)."""
    return solution.origin_type is None and is_candidate(solution) and solution.id in ((move_state(db) or {}).get("moved") or [])


def suspects(db: Session) -> list[Solution]:
    """유래가 비어 있지만 설명 끝에 "리서치(날짜)에서 등록" 줄이 남아 있는 솔루션 (유래 칸이 생기기 전의 등록)."""
    return [s for s in db.scalars(select(Solution).where(Solution.origin_type.is_(None), Solution.description.like("%에서 등록%")).order_by(Solution.name, Solution.id))
            if _REGISTERED_LINE.search(s.description or "")]


def move_state(db: Session) -> dict | None:
    """옮긴 기록 (`{"moved", "at", "backup", "undone_at"}`). 옮긴 적이 없으면 None."""
    row = db.get(AppSetting, MOVED_KEY)
    return row.value if row is not None and isinstance(row.value, dict) else None


def undoable(db: Session) -> list[int]:
    """되돌릴 수 있는 번호: 옮겨서 지금도 리서치 자료인 것 (그 사이 지운 것은 빼고)."""
    state = move_state(db)
    return sorted(candidate_ids(db, state.get("moved") or [])) if state else []


def undo_move(db: Session, user_id: int | None) -> list[int]:
    """옮긴 것을 한꺼번에 솔루션으로 되돌리고 커밋한다 (리서치에서 새로 등록한 리서치 자료는 그대로). 되돌린 번호. 다시 눌러도 할 것이 없으면 빈 목록."""
    _lock(db)
    ids = [i for i in undoable(db) if _set(db, i, None)]
    if not ids:
        db.rollback()
        return []
    for i in ids:
        _note(db, i, False, user_id)
    db.get(AppSetting, MOVED_KEY).value = {**move_state(db), "moved": [], "undone_at": datetime.now().isoformat(timespec="seconds")}
    db.commit()
    db.expire_all()
    log.info("리서치 자료를 솔루션으로 되돌림: %d건", len(ids))
    return ids
