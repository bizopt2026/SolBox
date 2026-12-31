"""출처 경로(지식 폴더 기준)를 사람이 읽는 이름과 화면 주소로 바꾼다."""
from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app import candidates, labels, ontology
from app import ui as _ui
from app.models import Activity, ResearchReport, Solution, SolutionFile


def _plain(path: str) -> dict:
    return {"label": path, "url": None, "kind": ""}


RESTRICTED = "볼 수 없음"
OTHER_TEAM = "다른 팀"


def _restricted(db: Session, model, obj_id: int, kind_label: str) -> dict | None:
    """보는 사람이 열 수 없는 팀 공유 기록이면 어느 팀 자료인지 알리는 이름표 ("B팀 활동 기록 · 볼 수 없음", 링크 없음).
    정말 없는 기록이면 None. 지식 사본은 팀 간 공유하므로 AI 가 다른 팀 기록을 출처로 적을 수 있다 (2026-12-11 사용자 결정: 출처는 명확히).
    거르지 않고 칸만 읽는다 (`visibility.unfiltered`): 기록 자체를 읽어 세션에 올려 두면 같은 요청의 다른 읽기가 거르지 않은 기록을 받는다."""
    from sqlalchemy import select

    from app import visibility
    from app.models import Opportunity, Team, User

    if model not in visibility.SCOPED:
        return None
    with visibility.unfiltered(db):
        if model is Opportunity:  # 영업기회의 팀은 담당의 지금 팀 (visibility.belongs 와 같은 규칙)
            row = db.execute(select(Opportunity.id, User.team_id).outerjoin(User, User.id == Opportunity.owner_user_id)
                             .where(Opportunity.id == obj_id)).first()
        elif hasattr(model, "team_id"):
            row = db.execute(select(model.id, model.team_id).where(model.id == obj_id)).first()
        else:
            return None
        if row is None:
            return None
        team = db.scalar(select(Team.name).where(Team.id == row[1])) if row[1] is not None else None
    return {"label": f"{team or OTHER_TEAM} {kind_label} · {RESTRICTED}", "url": None, "kind": "", "restricted": True}


def _describe(db: Session, path: str, fmt=None) -> dict:
    """`fmt` 가 있으면 날짜 글을 화면 모양으로 (제안서 파일의 출처 글은 fmt 없이 ISO 그대로)."""
    day_text = fmt or (lambda d: d.isoformat())
    parsed = ontology.parse_rel(path)  # 옛 형식(businesses/3.md)도 읽는다
    if parsed is None:
        return _plain(path)
    code, v = parsed
    t = ontology.TYPES[code]
    if code == "activity":
        a = db.get(Activity, int(v["id"]))
        if a is None:
            return _restricted(db, Activity, int(v["id"]), t.kind_label) or _plain(path)
        title = a.title or "(제목 없음)"
        return {"label": f"{title} ({day_text(a.date)})" if a.date else title, "url": t.url(a.id), "kind": t.kind_label}
    if code == "solution_file":
        f = db.get(SolutionFile, int(v["id"]))
        sol = db.get(Solution, f.solution_id) if f is not None and str(f.solution_id) == v["solution_id"] else None
        if f is None or sol is None:
            return _plain(path)
        return {"label": f"{f.original_name} ({sol.name})", "url": candidates.url(sol.id) if candidates.is_candidate(sol) else ontology.detail_url("solution", sol.id),
                "kind": t.kind_label}
    if code == "research_report":
        r = db.get(ResearchReport, int(v["id"]))
        if r is None or (v["tag"] in ("suggest", "question") if r.kind == "area" else v["tag"] != r.kind):
            return _plain(path)
        name = labels.RESEARCH_AREAS.get(r.area, r.area) if r.kind == "area" else ontology.REPORT_KINDS.get(r.kind, r.kind)
        try:
            day = day_text(date.fromisoformat(v["day"]))
        except ValueError:
            day = v["day"]
        anchor = r.area if r.kind == "area" and r.area else "answers" if r.kind == "question" else "suggestions"  # 같은 조사의 보고서마다 그 보고서 자리(분야 탭·발굴 방향 제안·질문별 답)로 간다
        return {"label": f"{t.kind_label} {day} {name}", "url": f"{ontology.detail_url('research_run', r.run_id)}#{anchor}", "kind": t.kind_label}
    obj = db.get(t.model, int(v["id"]))  # solution / customer / project / partner / opportunity / bm
    if obj is None:
        return _restricted(db, t.model, int(v["id"]), t.kind_label) or _plain(path)
    if candidates.is_candidate(obj):  # 리서치 자료: 자료 하나로 잇고 (거기서 원래 조사로 간다) 근거 상태를 함께 보인다
        from app import materials

        m = materials.info(db, obj)
        return {"label": f"{m.name} · {m.day_text if fmt else m.day.isoformat() + ' 조사'}", "url": m.url, "kind": ontology.CANDIDATE_PLACES["candidate"], "flag": m.flag, "tone": m.tone}
    return {"label": obj.name, "url": t.url(obj.id), "kind": t.kind_label}


def describe_source(db: Session, path: str, fmt=None) -> dict:
    """`{"label", "url", "kind"}`. 알아볼 수 없거나 없는 항목이면 경로 그대로(`url` 은 None). 보는 사람이 열 수 없는 다른 팀 기록이면
    어느 팀 자료인지 알리는 이름표와 `"restricted": True`(`url` 은 None). 예외를 던지지 않는다."""
    path = path if isinstance(path, str) else str(path)
    try:
        return _describe(db, path, fmt)
    except Exception:  # noqa: BLE001  화면 표시용이라 어떤 이유로도 페이지를 깨지 않는다
        return _plain(path)


class SourceLookup:
    """한 요청 안에서 같은 경로를 한 번만 조회한다. 템플릿에는 `src(path)` 로 쓴다."""

    def __init__(self, db: Session, ui: bool = False):
        """`ui` 가 참이면 화면용 날짜 모양 ("11월 14일"), 아니면 ISO (제안서 파일 등)."""
        self.db = db
        self._fmt = (lambda d: _ui.short_date(d, date.today())) if ui else None
        self._cache: dict[str, dict] = {}

    def __call__(self, path: str) -> dict:
        key = path if isinstance(path, str) else str(path)
        if key not in self._cache:
            self._cache[key] = describe_source(self.db, key, self._fmt) if self._fmt else describe_source(self.db, key)
        return self._cache[key]

    def labels(self, paths) -> dict[str, str]:
        return {p: self(p)["label"] for p in paths}
