"""지식 사본이 없는 대화 대상의 글 (AI 대화 넓히기 2026-12-10): 리서치 보고서 안의 제안·동향 한 줄, 입찰 공고(`bid_text`), 고객 니즈(`need_text`).

대화는 `AIThread(target_type="research_report", target_id=보고서 번호, target_item="suggestion:3")` 이다. 보고서는 고치지 않으므로
고침 표시가 없고(`basis_rev` 는 ""), 받을 수 있는 제안은 자료로 담기(`register`)과 웹 질문뿐이다."""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from app import candidates, ontology
from app.labels import RESEARCH_AREAS
from app.models import BidNotice, CustomerNeed, Opportunity, ResearchReport, Solution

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
    return research_item_of(db.get(ResearchReport, report_id), key)


def research_item_of(report: ResearchReport | None, key: str) -> ResearchItem | None:
    """이미 읽은 보고서 안의 항목 (AI 대화 목록이 보고서를 한 번에 읽고 쓴다). 키가 틀렸거나 범위 밖이면 None."""
    from app import research

    if not key or not research.item_key_ok(report, key):
        return None
    source, item = research._item(report, key)
    return ResearchItem(report=report, key=key, data=item, id=report.id)


def registered_solution(db: Session, item: ResearchItem) -> Solution | None:
    """이 항목에서 등록한 솔루션 (같은 항목이 둘이면 먼저 등록한 것)."""
    return db.scalar(select(Solution).where(Solution.origin_type == ontology.ORIGIN_RESEARCH, Solution.origin_id == item.report.id,
                                            Solution.origin_item == item.key).order_by(Solution.id).execution_options(**candidates.WITH))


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
        extra.append(f"이 항목은 이미 리서치 자료로 담겼어요: {reg.name}")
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


def web_facts(item: ResearchItem) -> list[tuple[str, str]]:
    """웹 조사 질의에 싣는 칸: 항목 요지 (이미 웹에서 모은 공개 글)."""
    from app.research import humanize_ids

    raw = item.data.get("summary" if item.source == "trend" else "detail") or ""
    db = object_session(item.report)
    return [("요지", (humanize_ids(db, raw) if db is not None else raw).strip())]


# ---- 입찰 공고 (AI 대화 넓히기 2026-12-10 Task 9) ----

def _when(value) -> str:
    return value.strftime("%Y-%m-%d %H:%M") if value else ""


def bid_text(notice: BidNotice) -> str:
    """AI가 읽는 입찰 공고 글: 공고명·기관·수요기관·추정가격·배정예산·마감·차수·거른 검색어·파트너 후보 요약.
    사람마다의 별표·메모(`BidNoticeMark`)는 읽지 않는다 (나만 보는 글이라 팀 공개 대화의 맥락에 넣지 않는다)."""
    from app import bids, g2b

    lines = [f"# {notice.title or '(공고명 없음)'}",
             f"- 공고번호: {notice.no}-{notice.ord} (차수 {notice.ord}{', 정정됨' if notice.corrected else ''})",
             f"- 종류: {g2b.KINDS.get(notice.kind, notice.kind or '')}",
             f"- 공고기관: {notice.agency or '(없음)'}",
             f"- 수요기관: {notice.demand_agency or '(없음)'}",
             f"- 추정가격: {bids.eok(notice.est_price) or '(없음)'} (부가세 제외)",
             f"- 배정예산: {bids.eok(notice.budget) or '(없음)'}",
             f"- 게시: {_when(notice.posted_at) or '(없음)'}",
             f"- 마감: {_when(notice.closes_at) or '(없음)'}",
             f"- 걸린 검색어: {notice.keyword or '(없음)'}"]
    if notice.opens_at:
        lines.append(f"- 개찰: {_when(notice.opens_at)}")
    reg = bids.bid_region(notice)
    if reg["sidos"]:
        lines.append(f"- 발주 지역: {'·'.join(reg['sidos'])} ({reg['source']} {reg['basis']})")
    if reg["limit_text"]:
        lines.append(f"- 지역 제한: {reg['limit_text']}")
    if reg["doc_ref"]:
        lines.append("- 지역 조건: 공고서에 있음 (나라장터 칸만으로는 알 수 없어 공고서 확인 필요)")
    rows = [c for c in notice.candidates or [] if isinstance(c, dict)]
    if rows:
        lines.append("\n## 파트너 후보 (비슷한 금액대 조달청 낙찰 업체, 발주 지역 업체 먼저)")
        tier_text = {bids.TIER_IN: "지역 내", bids.TIER_NEAR: "인접 지역", bids.TIER_OUT: "지역 제한 밖"} if reg["sidos"] else {bids.TIER_OUT: "지역 제한 밖"}
        for c in rows[:10]:
            last = f", 최근 {c.get('last_date') or ''} {c.get('last_title') or ''}".rstrip() if c.get("last_title") else ""
            where = ", ".join(x for x in (c.get("sido") or "", tier_text.get(c.get("tier"), "")) if x)
            lines.append(f"- {c.get('name') or '(이름 없음)'}{f' ({where})' if where else ''}: 낙찰 {c.get('wins') or 0}건{last}")
    else:
        lines.append("\n## 파트너 후보\n(아직 찾지 않았어요)")
    return "\n".join(lines)


def bid_record_text(db: Session, mirror, notice: BidNotice) -> str:
    return bid_text(notice)


def bid_facts(notice: BidNotice) -> list[tuple[str, str]]:
    from app import bids

    return [("공고명", notice.title or ""), ("기관", notice.agency or ""), ("추정가격", bids.eok(notice.est_price)),
            ("마감", _when(notice.closes_at)), ("차수", notice.ord or "")]


def bid_web_facts(notice: BidNotice) -> list[tuple[str, str]]:
    """웹 조사 질의에 싣는 칸: 공고명·기관 (나라장터 공개 정보)."""
    return [("공고명", notice.title or ""), ("기관", notice.agency or "")]


# ---- 고객 니즈 (AI 대화 넓히기 2026-12-10 Task 10): 지식 사본이 없어 전용 글을 만든다 ----

NEED_SOURCE_CAP = 300  # 나온 활동 기록 요지 글자 수


def _np(key: str) -> str:
    return ontology.prop("customer_need", key)


def need_name(need: CustomerNeed) -> str:
    from app import ui

    return ui.first_line(need.content, 60) or "(내용 없음)"


def _need_status_name(need: CustomerNeed) -> str:
    from app import needs

    code = needs.effective_status(need)
    return ontology.NEED_STATUSES.get(code, code)


def _need_opportunity(db: Session, need: CustomerNeed) -> Opportunity | None:
    return db.get(Opportunity, need.opportunity_id) if need.opportunity_id is not None else None


def _need_customer(need: CustomerNeed) -> str:
    if need.customer is not None:
        return need.customer.name
    return f"{need.customer_name} (등록된 고객과 연결되지 않음)" if need.customer_name else ""


def need_text(db: Session, need: CustomerNeed) -> str:
    """AI가 읽는 고객 니즈 글: 내용·고객·분야·상태(`needs.effective_status` 이름)·메모·묶인 영업기회·나온 활동 기록 요지(300자)."""
    from app import minutes, needs, visibility

    opp = _need_opportunity(db, need)

    def team(obj) -> str:  # 팀 공유 기록의 팀: AI 가 읽는 지식은 팀 간 공유하고 출처의 팀을 밝힌다 (사용자 결정 2026-12-11)
        name = visibility.team_name(db, obj) if obj is not None else ""
        return f" ({name})" if name else ""

    lines = [f"# {ontology.label('customer_need')}: {need_name(need)}",
             f"- {_np('content')}: {' '.join((need.content or '').split()) or '(없음)'}",
             f"- {_np('customer')}: {_need_customer(need) or '(없음)'}",
             f"- {_np('field')}: {need.field.name if need.field else '(없음)'}",
             f"- {_np('status')}: {_need_status_name(need)}",
             f"- {_np('memo')}: {(need.memo or '').strip() or '(없음)'}",
             f"- {_np('opportunity')}: {opp.name + team(opp) if opp is not None else '(묶이지 않음)'}",
             f"- {_np('activity')}: {needs.source_label(need)}{team(need.activity)}"]
    a = need.activity
    if a is not None and minutes.for_ai(a) and not visibility.is_chat_work(a):  # 팀 대화에서 나온 일의 글은 AI 에게 보이지 않는다
        gist = " ".join((a.summary_md or a.raw_text or "").split())
        if gist:
            cut = gist[:NEED_SOURCE_CAP] + ("…" if len(gist) > NEED_SOURCE_CAP else "")
            lines.append(f"\n## 나온 활동 기록 요지\n{cut}")
    return "\n".join(lines)


def need_record_text(db: Session, mirror, need: CustomerNeed) -> str:
    return need_text(db, need)


def need_facts(need: CustomerNeed) -> list[tuple[str, str]]:
    from app import needs

    db = object_session(need)
    opp = _need_opportunity(db, need) if db is not None else None
    return [(_np("customer"), _need_customer(need)), (_np("status"), _need_status_name(need)), (_np("field"), need.field.name if need.field else ""),
            (_np("opportunity"), opp.name if opp is not None else ""), (_np("activity"), needs.source_label(need))]


def need_web_facts(need: CustomerNeed) -> list[tuple[str, str]]:
    """웹 조사 질의에 싣는 칸: 니즈 내용·분야 (고객 이름·메모·영업기회는 넣지 않는다)."""
    return [(_np("content"), (need.content or "").strip()), (_np("field"), need.field.name if need.field else "")]
