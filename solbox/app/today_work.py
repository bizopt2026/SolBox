"""홈의 할 일 (직관성 개선 PR 2, 2027-01-01): "오늘 할 일" 한 목록과 "이어서 하기".

- **오늘 할 일** = ① 날짜가 지난 것 (밀린 날이 많은 것부터) → ② 오늘 것 → ③ 다음 할 일이 없거나 소식이 끊긴 영업기회 (소식이 오래 없던 것부터).
  예전의 세 묶음(후속 조치·영업기회 다음 할 일·챙길 영업기회)을 합친 것이고, 영업기회 하나는 한 줄만 나온다 (까닭 하나가 줄의 글, 나머지는 흐린 글).
- 영업기회 줄의 글과 버튼은 그 상세의 "다음 할 일" 띠와 같다: `next_step.todo_line` 이 같은 규칙에서 준다. 여기서 글을 새로 짓지 않는다.
- **곧 할 일** = 내일부터 `SOON_DAYS` 일 안의 후속 조치와 영업기회 다음 할 일. 접힌 채 아래에 둔다.
- 멈춘 까닭을 정하는 규칙은 `opportunities.stale_reasons` 한 곳이다. 여기서 새로 정하지 않는다.
- 보기(`VIEWS`): 내 할 일(기본) / 우리 팀 / 전체. 같은 날이면 내 것이 먼저다.
- 읽는 세션이 보는 사람의 범위로 거른다 (`visibility`): 볼 수 없는 기록은 줄에도 건수에도 들어가지 않는다. 확인 전 회의록의 후속 조치는
  "확인함" 때 만들어지므로 여기 나올 것이 없다.
- 질의 수는 기록 수와 무관하다: 후속 조치 한 번, 진행 중 영업기회 한 번 + 미리 읽기, 마지막 접촉, AI 제안 수 한 번, 보이는 줄의 띠."""
from __future__ import annotations

from datetime import date, timedelta
from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app import follow_ups as fu_lib, next_step, ontology, opportunities as opps, ui
from app.models import Activity, FollowUp, Opportunity, Proposal, User

SOON_DAYS = fu_lib.SOON_DAYS  # 후속 조치 목록 "14일 이내" 탭과 같은 기준
NEXT_SHOWN = 5  # 홈 맨 위 "지금 할 일" 하나 아래에 보이는 줄 (나머지는 "모두 보기")
TODAY_SHOWN, SOON_SHOWN = 1 + NEXT_SHOWN, NEXT_SHOWN
MANY_LATE = 5  # 맨 위 하나를 빼고도 이만큼 밀렸으면 아래 구역은 "밀린 일 n건"
ALL_SHOWN = 100  # "모두 보기"에서도 이만큼까지
CONTINUE_SHOWN = 20  # 접힌 줄 "만들던 것" 안의 제안
VIEWS = ("mine", "team", "all")  # 첫 번째가 기본
LATE, TODAY, UNDATED, SOON = range(4)  # 줄의 묶음 (보이는 순서)
PAST_SAYS = {"close": "예상 수주일이 지났어요", "due": "적어 둔 날짜가 지났어요"}  # 영업기회 줄에서 무엇이 지났는지
KIND_FOLLOW_UP, KIND_OPPORTUNITY = "후속 조치", ontology.label("opportunity")


class ActivityRef(NamedTuple):
    """후속 조치 줄이 가리키는 활동 기록 (화면은 번호·제목만 쓴다)."""
    id: int
    title: str


def upcoming_follow_ups(db: Session, today: date, days: int = SOON_DAYS) -> list[dict]:
    """끝나지 않은 후속 조치 중 기한이 `today + days` 이내(지난 것 포함)인 것. 기한순. 줄마다 상대 기한 글(`rel`)도 담는다.
    기한 지난 할 일은 계속 쌓이므로 필요한 칸만 읽는다 (속도 개선 2026-12-10: 활동 기록 원문까지 줄마다 읽었다)."""
    limit = today + timedelta(days=days)
    stmt = (
        select(FollowUp.id, FollowUp.position, FollowUp.task, FollowUp.owner, FollowUp.due, FollowUp.owner_user_id, Activity.id, Activity.title,
               Activity.team_id, User.team_id)
        .join(Activity, FollowUp.activity_id == Activity.id)
        .outerjoin(User, FollowUp.owner_user_id == User.id)
        .where(FollowUp.done.is_(False), FollowUp.due.is_not(None), FollowUp.due <= limit)
        .order_by(FollowUp.due, Activity.id, FollowUp.position, FollowUp.id)
    )
    return [
        {"activity": ActivityRef(aid, title or ""), "id": fid, "index": pos, "task": task, "owner": owner, "due": due, "overdue": due < today,
         "done": False, "rel": ui.relative_due(due, today), "customers": [], "owner_user_id": owner_user_id,
         "team_id": owner_team if owner_user_id is not None else activity_team}
        for fid, pos, task, owner, due, owner_user_id, aid, title, activity_team, owner_team in db.execute(stmt)
    ]


def open_opportunities(db: Session) -> list[Opportunity]:
    """진행 중 영업기회와 고객·담당·담당의 팀 (볼 수 있는 것만)."""
    return list(db.scalars(select(Opportunity).where(Opportunity.stage.in_(ontology.OPPORTUNITY_OPEN_STAGES)).order_by(Opportunity.id)
                           .options(selectinload(Opportunity.customer), selectinload(Opportunity.owner).selectinload(User.team))))


def _follow_up_row(f: dict, today: date, user: User) -> dict:
    group = LATE if f["due"] < today else TODAY if f["due"] == today else SOON
    # 담당 계정이 없는 줄은 그 활동 기록의 팀이 우리 팀이거나 팀이 없을 때 우리 팀 것으로 본다
    team = f["team_id"] == user.team_id or (f["owner_user_id"] is None and f["team_id"] is None)
    return {"type": "follow_up", "group": group, "day": f["due"], "due": f["rel"], "fu": f, "mine": f["owner_user_id"] == user.id, "team": team, "size": 0, "since": f["due"],
            "source": (f["activity"].title or "활동 기록") + "에서 정한 일"}


def _opportunity_row(o: Opportunity, detail: list[tuple[str, str, str]], touched: date | None, today: date, user: User) -> dict | None:
    """영업기회 한 건 -> 한 줄. 지금 할 것이 없으면 None. `detail` 은 `opportunities.stale_detail` 의 한 항목, `touched` 는 마지막 접촉.
    줄의 글과 버튼(`title`·`act`)은 보이는 줄만 `_say` 가 채운다."""
    codes = [c for c, _, _ in detail]
    due = o.next_step_due
    if "overdue" in codes:
        code, group, day = "overdue", LATE, due
    elif o.next_step and due == today:
        code, group, day = "step", TODAY, due
    elif "no_next" in codes and "close_past" in codes:  # 상세의 띠가 권하는 일이 먼저. 예상 수주일이 지난 것은 흐린 글로 함께 말한다
        code, group, day = "no_next", LATE, o.expected_close
    elif "close_past" in codes:
        code, group, day = "close_past", LATE, o.expected_close
    elif "no_next" in codes:  # 날짜만 남은 옛 자료는 그 날짜의 자리에 (홈 비평 2026-12-04 F1)
        code, group, day = "no_next", UNDATED if due is None or due > today else LATE if due < today else TODAY, due
    elif "quiet" in codes:
        code, group, day = "quiet", UNDATED, None
    elif o.next_step and due is not None and due <= today + timedelta(days=SOON_DAYS):
        code, group, day = "step", SOON, due
    else:
        return None
    if day is not None:
        badge = ui.relative_due(day, today)
    else:
        badge = ui.RelDue("연락 없음" if code == "quiet" else "날짜 없음", "")
    past = "" if group != LATE else "close" if day == o.expected_close and code in ("close_past", "no_next") else "due"  # 무엇이 지났는지 (모양 규칙 7-9: "6일 지남"만으로는 모른다)
    return {"type": "opportunity", "group": group, "day": day, "due": badge, "opp": o, "code": code, "title": o.next_step or "", "act": None,
            "past": past, "passed": PAST_SAYS.get(past, "") or (detail[codes.index("quiet")][2] if code == "quiet" else ""), "since": touched if group == UNDATED else day,
            "mine": o.owner_user_id == user.id,
            "team": user.team_id is not None and opps.team_id_of(o) == user.team_id, "size": o.amount or 0, "ai": 0}


def _say(db: Session, user: User, rows: list[dict], today: date) -> None:
    """보이는 영업기회 줄에 글과 버튼을 채운다. 상세의 띠와 같은 규칙이라 두 곳의 말이 어긋나지 않는다. 질의 수는 줄 수와 무관하다."""
    mine = [r for r in rows if r["type"] == "opportunity"]
    steps = next_step.for_opportunities(db, user, [r["opp"] for r in mine], today) if mine else {}
    for r in mine:
        r["title"], r["act"] = next_step.todo_line(r["opp"], steps.get(r["opp"].id), r["code"])
        r["step"] = step = steps.get(r["opp"].id)
        r["second"] = step.secondary if step is not None and r["act"] is step.primary and step.secondary is not None and not step.secondary.post else None  # 맨 위 "지금 할 일" 의 옆 글자 버튼
        r["source"] = r["opp"].name  # 줄 아래 글은 이름과 무엇이 지났는지만. 고객·금액·다른 까닭은 누르면 열리는 상세에 (모양 규칙 7-9 가)
        r["short"] = next_step.STALE_SAY[r["code"]][1] if r["code"] in next_step.STALE_SAY else r["act"].label


def build(db: Session, user: User, today: date, view: str = "mine", every_row: bool = False) -> dict:
    """홈 "오늘 할 일" 카드에 그릴 것: {"today", "soon", "today_n", "soon_n", "counts", …}. 건수는 모두 보는 사람의 범위 안이다.
    `every_row` 는 "모두 보기" (`ALL_SHOWN` 까지)."""
    from app import opportunity_ai

    if view not in VIEWS or (view == "team" and user.team_id is None):
        view = VIEWS[0]
    follow_ups, rows = upcoming_follow_ups(db, today), open_opportunities(db)
    touches = opps.last_touches(db, rows)
    detail = opps.stale_detail(db, rows, today, touches)
    every = [_follow_up_row(f, today, user) for f in follow_ups]
    every += [r for o in rows if (r := _opportunity_row(o, detail[o.id], touches.get(o.id), today, user)) is not None]
    picks = {"all": lambda r: True, "mine": lambda r: r["mine"], "team": lambda r: r["team"]}
    picked = [r for r in every if picks[view](r)]
    # 묶음 → 밀린 날이 많은 것(날짜 빠른 것) → 내 것 먼저 → 금액 큰 것 → 후속 조치 먼저
    picked.sort(key=lambda r: (r["group"], r["since"] or date.max, not r["mine"], -r["size"], r["type"] != "follow_up"))
    now_rows, soon_rows = [r for r in picked if r["group"] != SOON], [r for r in picked if r["group"] == SOON]
    today_shown, soon_shown = now_rows[:ALL_SHOWN if every_row else TODAY_SHOWN], soon_rows[:ALL_SHOWN if every_row else SOON_SHOWN]
    pending = opportunity_ai.pending_counts(db, [o.id for o in rows])
    _say(db, user, [*today_shown, *soon_shown], today)
    for r in (*today_shown, *soon_shown):
        if r["type"] == "opportunity":
            r["ai"] = pending.get(r["opp"].id, 0)
    return {
        "view": view, "today": today_shown, "soon": soon_shown, "today_n": len(now_rows), "soon_n": len(soon_rows),
        "counts": {v: sum(1 for r in every if r["group"] != SOON and picks[v](r)) for v in VIEWS},  # 탭의 수: 누르면 나오는 "오늘 할 일 n건" 과 같다
        "any": bool(every), "others_soon": view == "mine" and sum(1 for r in every if r["group"] == SOON) > len(soon_rows), "has_team": user.team_id is not None,
        "ai_n": sum(pending.values()),  # 진행 중 영업기회의 반영 대기 AI 제안 (챙길 것 칩이 다시 묻지 않게)
        "unlinked": [f for f in follow_ups if f["owner_user_id"] is None],  # 담당 계정이 없는 후속 조치: "내 할 일" 탭이 받기를 권한다
        "follow_ups_n": len(follow_ups), "late_n": sum(1 for r in now_rows if r["group"] == LATE),  # 제목 밑 한 문장 (지금 보는 목록과 같은 셈)
        "overdue_n": sum(1 for r in picked if r["type"] == "follow_up" and r["fu"]["overdue"]),
    }


def next_rows(todo: dict) -> dict:
    """홈 맨 위 하나를 뺀 다음 줄들: {"title", "count", "rows"}. 많이 밀렸으면 밀린 것만 오래된 순으로, 오늘 것이 남았으면 그다음 할 일, 없으면 곧 할 일.
    가려진 줄이 있으면 제목 옆에 건수를 말하고, 누를 곳은 "모두 보기" 하나다 (모양 규칙 7-9 나)."""
    rest, late = todo["today"][1:], todo["late_n"] - (1 if todo["today"] and todo["today"][0]["group"] == LATE else 0)
    if late >= MANY_LATE:
        return {"title": f"밀린 일 {late}건", "count": None, "rows": rest[:NEXT_SHOWN]}
    if rest:
        return {"title": "그다음 할 일", "count": _count(todo["today_n"] - 1), "rows": rest[:NEXT_SHOWN]}
    return {"title": "곧 할 일", "count": _count(todo["soon_n"]), "rows": todo["soon"][:NEXT_SHOWN]}


def home_follow_ups(db: Session, user: User, today: date) -> set[int]:
    """홈 첫 화면(맨 위 하나와 그 밑 줄)에 지금 보이는 내 후속 조치의 번호. "홈에 보여요" 라고 말해도 되는지 가릴 때 쓴다."""
    todo = build(db, user, today)
    return {r["fu"]["id"] for r in [*todo["today"][:1], *next_rows(todo)["rows"]] if r["type"] == "follow_up"}


def _count(n: int) -> str | None:
    return f"{n}건" if n > NEXT_SHOWN else None  # 다 보이면 세지 않아도 안다


def said_proposals(todo: dict) -> set[int]:
    """홈의 큰 글이나 그 밑 줄이 이미 권하는 제안의 번호 (`/proposals/{번호}` 로 가는 버튼). "만들던 것" 에 또 적지 않는다."""
    hrefs = [r["act"].href for r in [*todo["today"][:1], *next_rows(todo)["rows"]] if r.get("act") is not None]
    ids = [h.removeprefix("/proposals/").split("/")[0].split("?")[0].split("#")[0] for h in hrefs if h.startswith("/proposals/")]
    return {int(i) for i in ids if i.isascii() and i.isdecimal()}


def my_proposals(db: Session, user: User, limit: int = CONTINUE_SHOWN, skip: set[int] = frozenset()) -> list[Proposal]:
    """내가 만들던(만든 사람이 나이고 PPT 를 아직 만들지 않은) 제안, 최근 고친 순. 다른 사람이 만든 것과 `skip` 은 넣지 않는다."""
    stmt = (select(Proposal).where(Proposal.created_by_id == user.id, Proposal.status != ontology.PROPOSAL_STATUS_DECK, Proposal.id.not_in(skip))
            .options(selectinload(Proposal.customer)).order_by(Proposal.updated_at.desc(), Proposal.id.desc()).limit(limit))
    return list(db.scalars(stmt))
