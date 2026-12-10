"""기록이 아닌 대화 대상 (AI 대화 넓히기 2026-12-10): 리서치 보고서 안의 제안·동향 한 줄.

대화는 `AIThread(target_type="research_report", target_id=보고서 번호, target_item="suggestion:3")` 이다. 보고서는 고치지 않으므로
고침 표시가 없고(`basis_rev` 는 ""), 받을 수 있는 제안은 솔루션 후보 등록(`register`)과 웹 질문뿐이다."""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from app import ontology
from app.labels import RESEARCH_AREAS
from app.models import ResearchReport, Solution

SOURCE_LABELS = {"suggestion": "제안", "trend": "동향"}


@dataclass
class ResearchItem:
    report: ResearchReport
    key: str  # "suggestion:3" / "trend:1"
    data: dict  # 보고서 JSON 의 그 줄
    id: int  # = report.id (대화의 target_id)

    @property
    def source(self) -> str:
        return self.key.partition(":")[0]

    @property
    def index(self) -> int:
        return int(self.key.partition(":")[2])

    @property
    def name(self) -> str:
        from app.research import humanize_ids

        raw = self.data.get("title" if self.source == "suggestion" else "headline") or ""
        db = object_session(self.report)
        return (humanize_ids(db, raw) if db is not None else raw).strip() or "(제목 없음)"


def load_research_item(db: Session, report_id: int, key: str) -> ResearchItem | None:
    """끝난 보고서의 `suggestion:N`/`trend:N` 항목. 보고서가 없거나 끝나지 않았거나 키가 틀렸거나 범위 밖이면 None."""
    from app import research

    if not key:
        return None
    report = db.get(ResearchReport, report_id)
    if not research.item_key_ok(report, key):
        return None
    source, item = research._item(report, key)
    return ResearchItem(report=report, key=key, data=item, id=report.id)


def registered_solution(db: Session, item: ResearchItem) -> Solution | None:
    """이 항목에서 등록한 솔루션 (같은 항목이 둘이면 먼저 등록한 것)."""
    return db.scalar(select(Solution).where(Solution.origin_type == ontology.ORIGIN_RESEARCH, Solution.origin_id == item.report.id,
                                            Solution.origin_item == item.key).order_by(Solution.id))


def area_label(report: ResearchReport) -> str:
    return "발굴 방향 제안" if report.kind == "suggest" else RESEARCH_AREAS.get(report.area, report.area or "")


def detail_url(item: ResearchItem) -> str:
    return f"/research/runs/{item.report.run_id}"


def record_text(db: Session, mirror, item: ResearchItem) -> str:
    """AI가 읽는 항목 글: 제목·내용·이유·출처·보고서 분야·날짜·시사점, 그리고 제안이 가리키는 솔루션·이미 등록한 솔루션."""
    from app import research

    text = research.item_text(db, item.report, item.key)
    extra = []
    ids = [i for i in item.data.get("solution_ids") or [] if isinstance(i, int)]
    names = [s.name for s in (db.get(Solution, i) for i in ids) if s is not None]
    if names:
        extra.append("이 제안이 가리키는 등록된 솔루션: " + ", ".join(names))
    reg = registered_solution(db, item)
    if reg is not None:
        extra.append(f"이 항목은 이미 솔루션 후보로 등록됐어요: {reg.name}")
    return text + ("\n\n" + "\n".join(extra) if extra else "")


def facts(item: ResearchItem) -> list[tuple[str, str]]:
    report = item.report
    db = object_session(report)
    reg = registered_solution(db, item) if db is not None else None
    sources = [s for s in item.data.get("sources") or [] if s]
    return [("종류", SOURCE_LABELS.get(item.source, item.source)),
            ("분야", area_label(report)),
            ("보고서 날짜", report.run.started_at.date().isoformat() if report.run and report.run.started_at else ""),
            ("출처 수", f"{len(sources)}개"),
            ("등록 여부", f"등록됨: {reg.name}" if reg is not None else "아직 등록하지 않았어요")]
