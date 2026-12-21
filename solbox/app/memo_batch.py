"""메모함 여러 건 기록 (클릭 줄이기 2026-12-21, 디자인팀 시안 메모함 A안 "체크 → 초안 → 확인").

남길 메모마다 활동 기록 초안(고객·종류·날짜)을 채워 보여 주고, 고른 메모를 한 번에 활동 기록으로 남긴다.
초안은 AI 가 아니라 규칙으로 채운다 (AI 가 꺼진 날에도 되고, 저장 전에 사람이 확인한다):
- 고객: 메모의 제목·프로젝트·내용에 등록된 고객 이름(다른 이름 포함, 회사 표지 무시)이 나오고 그것이 **정확히 한 고객**을 가리킬 때만.
  여럿이거나 없으면 비워 두고 "고객 고르기" 로 보인다. 처음 체크는 고객을 찾은 메모만 (확신 높은 것).
- 종류: 회의 녹음 메모(`[회의]`)나 "회의·미팅" 이 든 메모는 회의, 그 밖의 활동 종류는 그 이름(태핑·수요조사·파트너)이 든 메모, 나머지는 기타 (`KIND_WORDS`).
- 날짜: 회의 메모는 녹음한 날(`thingz.meeting_day`), 아니면 띵즈의 완료 날짜, 그것도 없으면 받은 날.
저장은 메모 하나에 활동 기록 하나이고 메모 화면의 "저장"(`routers/activities.save_raw`)과 같은 모양이다 (원문 = `thingz.memo_text`, 정리본은 비움).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import activity_rows, ontology, thingz
from app.ai.tasks import normalize_name
from app.models import Activity, Customer, Memo, User

MAX_BATCH = 50  # 한 번에 남기는 메모 수
CUSTOMER_LIST_MAX = 1000  # 고객 칸 고르기 목록 (메모 화면 MEMO_CUSTOMER_LIMIT 와 같은 값)
MIN_KEY = 2  # 이 글자 수보다 짧은 고객 이름은 글 속에서 찾지 않는다 (한 글자 이름이 아무 데나 맞지 않게)
# 활동 종류를 고르는 낱말 (앞에서부터 본다). 종류 이름은 ontology.ACTIVITY_KINDS 에서 읽는다 (이름표를 다시 적지 않는다)
KIND_WORDS = (("tapping", ("태핑",)), ("survey", (ontology.ACTIVITY_KINDS["survey"],)),
              ("partner", (ontology.ACTIVITY_KINDS["partner"], ontology.ACTIVITY_KINDS["partner"].replace(" ", ""))), ("meeting", ("회의", "미팅")))


@dataclass
class Draft:
    memo: Memo
    customer_id: int | None
    customer_name: str
    kind: str
    day: date

    @property
    def confident(self) -> bool:
        return self.customer_id is not None


def guess_customer(index: activity_rows.LinkIndex, text: str) -> int | None:
    """글 속에 이름이 나오는 고객이 정확히 하나면 그 번호. 긴 이름 안에 든 짧은 이름("한빛" ⊂ "한빛테크")은 긴 쪽만 본다."""
    folded = normalize_name(text or "", True)
    if not folded:
        return None
    hits = [k for k in index.customers if len(k) >= MIN_KEY and k in folded]
    longest = [k for k in hits if not any(k != o and k in o for o in hits)]
    ids = {cid for k in longest for cid in index.customers[k]}
    return next(iter(ids)) if len(ids) == 1 else None


def guess_kind(memo: Memo) -> str:
    if thingz.is_meeting(memo):
        return "meeting"
    text = f"{memo.title or ''} {memo.notes or ''}"
    for code, words in KIND_WORDS:
        if any(w in text for w in words):
            return code
    return ontology.ACTIVITY_KIND_OTHER


def guess_day(memo: Memo) -> date:
    if thingz.is_meeting(memo):
        day = thingz.meeting_day(memo)
        if day:
            return day
    if memo.completed_on:
        return memo.completed_on
    return memo.received_at.date() if memo.received_at else date.today()


def drafts(db: Session, memos: list[Memo], index: activity_rows.LinkIndex | None = None) -> dict[int, Draft]:
    """남길 메모(활동 기록이 아직 없는 것)마다 초안. 고객 이름은 한 질의로 읽는다."""
    todo = [m for m in memos if m.activity_id is None and not m.removed]
    if not todo:
        return {}
    index = index or activity_rows.load_index(db)
    ids = {m.id: guess_customer(index, f"{m.title or ''}\n{m.project or ''}\n{m.notes or ''}") for m in todo}
    names = {cid: name for cid, name in db.execute(select(Customer.id, Customer.name).where(Customer.id.in_({i for i in ids.values() if i is not None})))} if any(ids.values()) else {}
    return {m.id: Draft(m, ids[m.id], names.get(ids[m.id], ""), guess_kind(m), guess_day(m)) for m in todo}


def parse_day(text: str) -> date | None:
    try:
        return date.fromisoformat((text or "").strip()) if (text or "").strip() else None
    except ValueError:
        return None


def record(db: Session, user: User, picks: list[tuple[Memo, str, str, str]], index: activity_rows.LinkIndex) -> list[Activity]:
    """(메모, 고객 이름, 종류, 날짜 글) 마다 활동 기록을 만든다 (커밋은 호출자). 고객 이름은 정확히 한 고객과 맞을 때만 잇고,
    종류·날짜가 틀리면 규칙 초안 값을 쓴다. 이미 기록한 메모·지운 메모·남의 메모는 건너뛴다 (호출자가 고른다)."""
    from app.records import auto_link_contacts, first_line, spread_contacts

    made = []
    for memo, customer_name, kind, day_text in picks:
        text = thingz.memo_text(memo)
        activity = Activity(
            kind=kind if kind in ontology.ACTIVITY_KINDS else guess_kind(memo), date=parse_day(day_text) or guess_day(memo),
            title=first_line(memo.title or text), raw_text=text, summary_md="", created_by_id=user.id, origin_type=ontology.ORIGIN_MANUAL,
        )
        db.add(activity)
        cid = index.customer_id(customer_name) if customer_name.strip() else None
        if cid is not None:
            customer = db.get(Customer, cid)
            if customer is not None:
                activity.customers.append(customer)
        auto_link_contacts(db, activity)
        spread_contacts(activity)
        made.append((memo, activity))
    db.flush()
    for memo, activity in made:
        memo.activity_id = activity.id
    return [a for _, a in made]
