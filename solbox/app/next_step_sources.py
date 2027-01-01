"""입찰 공고·본부 영업기회·사업 모델·사업 방향·리서치 자료 상세의 "지금 할 일" (새 모양 2027-01-01, 디자인팀 모양 규칙 7-8).

`app/next_step.py` 의 `NextStep` 을 그대로 쓰고 화면도 `_next_step.html` 하나다. 여기에는 그 파일에 없는 두 유형(공고·본부 건)의 규칙과, 이미 있는 셋의 띠를
상세에서 더 자세히 말하는 규칙(남은 과제, 쓰는 곳, 본문 미확인)을 둔다. 목록·홈이 쓰는 `next_step.for_*` 의 값은 바꾸지 않는다.

- 위에서부터 처음 맞는 줄 하나. None 이면 띠를 그리지 않고 제목이 가장 큰 글씨다 (마감한 공고, 본부가 끝낸 건, 이미 쓰는 자료).
- 큰 버튼은 하나. 줄마다 고르는 화면(AI 추천, 신규 사업의 안)은 큰 버튼이 없다.
- 부르는 쪽이 넘기는 영업기회(`opps`)는 보는 사람이 볼 수 있는 것만이다 (`opportunity_sources.made_from`). 과제와 영업기회를 여기서 읽을 때는 `visibility.visible_rows` 로 거른다.
여기 함수는 읽기만 한다."""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import date, datetime

from sqlalchemy.orm import Session

from app import ontology, relations, ui, visibility
from app.korean import josa
from app.models import BM, BidNotice, DeptOpportunity, Initiative, Opportunity, Solution, Strategy, User
from app.money import format_amount
from app.next_step import Action, NextStep, Say

BID_SOON_DAYS = 3  # 마감이 이만큼 남으면 오늘 정하라고 말한다


def _made(url: str, opps: Sequence[Opportunity], when: str, second: Action | None = None) -> NextStep:
    opp = opps[-1]
    return NextStep("made", Say("영업기회에서 이어 가요.", f"“{opp.name}”"), "영업기회 보기", url, Action("영업기회 보기", f"/opportunities/{opp.id}"), second, when=when)


def bid_left(n: BidNotice, now: datetime) -> str:
    """마감까지 남은 날: "8일 남음", 오늘이면 "오늘 18:00 마감". 마감이 없거나 지났으면 빈 글."""
    if n.closes_at is None or n.closes_at <= now:
        return ""
    days = (n.closes_at.date() - now.date()).days
    return f"{days}일 남음" if days else f"오늘 {n.closes_at:%H:%M} 마감"


def for_bid(n: BidNotice, opps: Sequence[Opportunity], now: datetime) -> NextStep | None:
    url, left = f"/bids/{n.id}", bid_left(n, now)
    source = Action("나라장터에서 보기", n.url) if n.url else None
    if opps:
        day = f"{ui.short_date(n.closes_at, now.date())}에 마감" if n.closes_at else ""
        return _made(url, opps, " · ".join(x for x in (day, left) if x) or "영업기회를 만들었어요", source)
    if n.closes_at is not None and not left:
        return None
    soon = n.closes_at is not None and (n.closes_at.date() - now.date()).days <= BID_SOON_DAYS
    return NextStep("soon" if soon else "look", Say("참여할지 오늘 정해요." if soon else "참여할 만한지 봐요.", "참여하면 영업기회로 만들어요."), "영업기회 만들기", url,
                    Action("영업기회 만들기", f"/opportunities/new?bid_notice_id={n.id}"), source, when=left or "마감일을 공고에서 확인해 주세요", hue="check" if soon or not left else "")


def dept_closed(d: DeptOpportunity) -> bool:
    """본부가 끝냈거나(수주·제외) 우리가 "해당 없음"으로 둔 건, 최근 엑셀에서 빠진 건: 먼저 권할 일이 없다 (영업기회 만들기는 "이어진 것"에 남는다)."""
    return d.status_bucket != "open" or d.review_status == "skip" or not d.active


def for_dept(d: DeptOpportunity, opps: Sequence[Opportunity], suggestions: int, running: bool, ai_off: bool, today: date) -> NextStep | None:
    url = f"/dept-opportunities/{d.id}"
    now = " · ".join(x for x in (f"본부 {ontology.DEPT_OPP_BUCKETS.get(d.status_bucket, '')}", format_amount(d.amount)) if x)
    pick = Action("직접 고르기", f"{url}?pick=1", form="pick")  # 띠 안에서 펴는 폼
    if opps:
        return _made(url, opps, f"만든 때 · {ui.short_date(opps[-1].created_at, today)}")
    if dept_closed(d):
        return None
    if d.candidates:
        name, more = d.candidates[0].solution.name, len(d.candidates) - 1
        what = f"“{name}” 외 {more}개를" if more else f"“{name}”{josa(name, '을/를')[len(name):]}"
        return NextStep("make", Say("영업기회로 만들어요.", f"{what} 함께 제안해요."), "영업기회 만들기", url,
                        Action("영업기회 만들기", f"/opportunities/new?dept_opportunity_id={d.id}"), Action("솔루션 바꾸기", f"{url}?pick=1#candidates"), when=now)
    if running:
        return NextStep("finding", Say("AI가 함께 제안할 것을 찾고 있어요.", "다른 화면에 가도 계속돼요."), "AI가 찾는 중", url, when="AI가 일하는 중")
    if suggestions:
        return NextStep("choose", Say("함께 제안할 솔루션을 골라요.", "고르면 영업기회로 만들 수 있어요."), "솔루션 고르기", url, when=f"AI 추천 {suggestions}개")
    if ai_off:
        return NextStep("find", Say("함께 제안할 것을 골라요.", "고르면 영업기회로 만들 수 있어요."), "솔루션 고르기", url, pick, when=now)
    again = d.ai_checked_at is not None
    return NextStep("find", Say("함께 제안할 것을 찾아요.", "AI가 지난번에는 못 찾았어요. 직접 골라도 돼요." if again else "AI가 공사 내용을 읽고 찾아요."), "AI에게 추천받기", url,
                    Action("AI에게 추천받기", url, post=f"{url}/ai", ai=True), pick, when=now)


def without_strip_links(related: dict, ns: NextStep | None) -> dict:
    """띠와 같은 일을 하는 카드의 링크는 빼고(`relations.without_strip_actions`), "모두 보기"는 가려진 것이 있을 때만 둔다."""
    related = relations.without_strip_actions(related, ns)
    return {**related, "main": [replace(c, group=replace(c.group, more_url=None)) if c.group and not c.group.hidden else c for c in related["main"]]}


def _open_tasks(db: Session, user: User, rows: Iterable[Initiative]) -> list[Initiative]:
    """볼 수 있는 열린 과제. 기한이 가까운 것부터, 기한이 없는 것은 뒤로."""
    mine = [i for i in visibility.visible_rows(db, user, list(rows)) if i.status in ontology.INITIATIVE_OPEN]
    return sorted(mine, key=lambda i: (i.due is None, i.due or date.max, i.id))


def _task(url: str, tasks: list[Initiative], second: Action | None, today: date) -> NextStep:
    first, count = tasks[0], f"남은 과제 {len(tasks)}건"
    late = first.due is not None and first.due < today
    when = f"기한이 {(today - first.due).days}일 지났어요 · {count}" if late else f"{count} · {'오늘' if first.due == today else ui.short_date(first.due, today)}까지" if first.due else count
    return NextStep("tasks", Say(first.title, f"담당 {first.owner.name or first.owner.username}" if first.owner else ""), "과제 보기", url, Action("과제 보기", f"/initiatives/{first.id}"), second,
                    tone="warn" if late else "", when=when)


def for_bm(db: Session, user: User, bm: BM, ns: NextStep | None, today: date, failed: bool = False) -> NextStep | None:
    """사업 모델·신규 사업 상세. `ns` = `next_step.for_bms` 의 값 (볼 수 없으면 None 그대로), `failed` = 마지막 AI 초안을 만들지 못했나."""
    if ns is None:
        return None
    url = f"/bms/{bm.id}"
    if bm.kind == ontology.BM_KIND_EXISTING:
        used = [(name, key, n) for name, key, n in (("영업기회", "R32-opportunity", len(visibility.visible_rows(db, user, list(bm.opportunities)))),
                                                    ("프로젝트", "R31-project", len(visibility.visible_rows(db, user, list(bm.projects))))) if n]
        if not used:
            return replace(ns, text=Say("이 모델로 제안할 고객을 찾아요.", "찾으면 영업기회로 만들어요."), when="아직 쓴 곳이 없어요")
        name, key, n = used[0]
        return replace(ns, text=Say("이 모델로 또 제안해요.", "제안할 고객이 있으면 영업기회로 만들어요."), when=f"{name} {n}건에서 쓰는 중", secondary=Action("쓰는 곳 보기", f"{url}#rel-{key}"))
    if ns.code == "choose":  # 초안마다 "이 초안 쓰기" 가 있어 큰 버튼은 두지 않는다. 버튼 글에 "안"(案)만 쓰면 "안 쓰기"(쓰지 않음)로 읽힌다
        return replace(ns, text=Say("마음에 드는 초안을 골라요.", "고르면 이 화면에 옮겨지고, 그다음에 고칠 수 있어요."), when=f"AI가 초안 {len(bm.ideas)}개를 만들었어요", primary=None, secondary=ns.secondary)
    if ns.code == "ideas":
        what = "무엇을 묶어 어떻게 팔지 AI가 써 봐요."
        return replace(ns, text=Say("AI 초안을 다시 받아요." if failed else "AI 초안을 받아요.", what), when="AI 초안을 만들지 못했어요" if failed else "아직 적은 것이 없어요", hue="check" if failed else "")
    if ns.code == "stage" and (tasks := _open_tasks(db, user, bm.initiatives)):
        return _task(url, tasks, ns.primary, today)
    return ns


def for_strategy(db: Session, user: User, s: Strategy, ns: NextStep | None, today: date) -> NextStep | None:
    if ns is None:
        return None
    url = f"/strategies/{s.id}"
    add = Action("과제 만들기", f"/initiatives/new?strategy_id={s.id}")
    if tasks := _open_tasks(db, user, s.initiatives):
        return _task(url, tasks, add, today)
    return replace(ns, text=Say("할 일을 과제로 나눠요.", "담당과 기한을 정하면 업무 보고에도 실려요."), when="과제 없음" if not s.initiatives else "남은 과제 없음", primary=add)


def for_material(s: Solution, ns: NextStep | None, state: str, used: int, source: str) -> NextStep | None:
    """리서치 자료 상세. `state` = `materials.Info.state`, `used` = 쓰인 곳 수, `source` = 눌러도 되는 첫 원래 글의 주소 (없으면 빈 글).
    이미 쓰는 자료는 띠를 그리지 않는다: 원래 글을 확인했다고 적는 칸이 없어, 확인하라는 말이 끝나지 않는 할 일로 남기 때문이다 (이름 옆 "본문 미확인" 표시는 늘 보인다)."""
    if ns is None or s.candidate_shelved_at is not None:
        return ns
    if used:
        return None
    if state == "unopened" and source:
        return replace(ns, code="open", text=Say("원래 글을 열어 확인해요.", "맞는 내용이면 쓸 곳에 붙여요."), when="본문을 못 읽었어요", hue="check", primary=Action("원래 글 열기", source), secondary=ns.primary)
    if state == "none" and not s.candidate_memo:  # 출처가 없는 자료를 근거로 쓰라고 권하지 않는다. 찾은 출처를 메모에 적으면 아래의 보통 말로 바뀐다
        return replace(ns, code="source", text=Say("출처부터 찾아요.", "출처가 없어 그대로 근거로 쓸 수 없어요. 찾으면 메모에 적어 둬요."), when="출처가 없어요", hue="check",
                       primary=Action("메모에 출처 적기", f"/research/candidates/{s.id}#r-memo"), secondary=ns.primary)
    return replace(ns, text=Say("이 자료를 쓸 곳에 붙여요.", "출처를 확인한 뒤에 근거로 써요." if state == "none" else "제안이나 사업 방향의 근거가 돼요."), when="아직 안 씀")
