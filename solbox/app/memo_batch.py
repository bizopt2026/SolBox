"""받은 메모의 초안 값 (클릭 줄이기 2026-12-21, 2026-12-31 회의록 정리로 바뀜): 메모마다 고객·종류·날짜의 처음 값을 규칙으로 채운다.

AI가 아니라 규칙이라 AI가 꺼진 날에도 된다. 기록하기(저장·AI 정리)는 `app/minutes.py` 가 한다.
- 고객: 메모의 제목·프로젝트·내용에 등록된 고객 이름(다른 이름 포함, 회사 표지 무시)이 나오고 그것이 **정확히 한 고객**을 가리킬 때만.
  여럿이거나 없으면 비워 둔다 (전사록은 AI가 찾고, 확인할 때 고른다).
- 종류: 전사록은 회의. 짧은 메모만 낱말로 짐작한다 (`guess_kind`, 고르는 곳은 `minutes.default_kind`).
- 날짜: 회의 메모는 녹음한 날(`thingz.meeting_day`), 아니면 띵즈의 완료 날짜, 그것도 없으면 받은 날.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import activity_rows, ontology, thingz
from app.ai.tasks import normalize_name
from app.models import Customer, Memo

MAX_BATCH = 50  # 한 번에 남기는 메모 수
CUSTOMER_LIST_MAX = 1000  # 고객 칸 고르기 목록 (메모 화면 MEMO_CUSTOMER_LIMIT 와 같은 값)
MIN_KEY = 2  # 이 글자 수보다 짧은 고객 이름은 글 속에서 찾지 않는다 (한 글자 이름이 아무 데나 맞지 않게)
# 활동 종류를 고르는 낱말 (앞에서부터 본다). 종류 이름은 ontology.ACTIVITY_KINDS 에서 읽는다 (이름표를 다시 적지 않는다)
KIND_WORDS = (("tapping", ("태핑", "반응 확인")), ("survey", (ontology.ACTIVITY_KINDS["survey"],)),
              ("partner", (ontology.ACTIVITY_KINDS["partner"], ontology.ACTIVITY_KINDS["partner"].replace(" ", ""))), ("meeting", ("회의", "미팅")))


@dataclass
class Draft:
    memo: Memo
    customer_id: int | None
    customer_name: str
    kind: str
    day: date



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
    from app import minutes  # 순환을 피해 늦게

    index = index or activity_rows.load_index(db)
    ids = {m.id: guess_customer(index, f"{m.title or ''}\n{m.project or ''}\n{m.notes or ''}") for m in todo}
    names = {cid: name for cid, name in db.execute(select(Customer.id, Customer.name).where(Customer.id.in_({i for i in ids.values() if i is not None})))} if any(ids.values()) else {}
    return {m.id: Draft(m, ids[m.id], names.get(ids[m.id], ""), minutes.default_kind(m), guess_day(m)) for m in todo}


def parse_day(text: str) -> date | None:
    try:
        return date.fromisoformat((text or "").strip()) if (text or "").strip() else None
    except ValueError:
        return None
