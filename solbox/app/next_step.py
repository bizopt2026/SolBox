"""다음 할 일 띠와 사업 흐름 줄의 규칙 (직관성 개선 2027-01-01, 디자인팀 기준). 상세·목록·홈이 모두 이 파일만 부른다.

- **다음 할 일**: 기록의 지금 상태에서 할 일 하나 (`NextStep`: 문장, 파란 버튼 하나, 보조 버튼 최대 하나). 표의 줄을 위에서부터 보고 처음 맞는 하나를 준다.
  여러 건을 한 번에 구한다: `for_proposals`·`for_opportunities`·`for_solutions`·`for_contracts`·`for_projects`·`for_needs`·`for_customers`·`for_partners`·`for_bms`·`for_materials`·`for_strategies` 가 `{번호: NextStep}` 을 준다 (질의 수는 건수와 무관).
  목록·홈은 `short`(짧은 말)와 `link`(눌러도 아무것도 바뀌지 않는 주소)를, 상세는 `_next_step.html` 이 `text`·`primary`·`secondary` 를 쓴다.
- **사람이 적어 둔 할 일이 먼저다**: 진행 중인 영업기회에 `next_step` 이 있으면 그것을 말하고, 단계를 보고 정한 일(`_flow_action`)은 보조 버튼과 작은 글(`note`)로 둔다. 목록은 적어 둔 일을 따로 보이므로 `short`·`link` 는 단계의 일을 가리킨다.
- **띠의 글**: 위 작은 글 `when`(때나 상태), 화면에서 가장 큰 글(`text` 의 첫 문장: 할 일만 짧게), 밑 한 줄(나머지: 까닭). `parts` 가 나눈다. 홈처럼 한 줄로 말하는 곳은 `text` 를 그대로 쓴다.
- **수주 마무리**: `win_tasks` (품의 결재일 → 계약서 → 금액 맞추기 → 프로젝트). 띠와 상세의 마무리 카드, 그 수주의 프로젝트 화면이 같은 목록을 쓴다. "금액 맞추기" 는 수주 확정 금액이 계약 금액과 다를 때만 있다 (`lineage.amount_notes`).
- **사업 흐름**: `flow` (솔루션 · 제안 · 영업기회 · 수주 · 계약 · 프로젝트). 저장된 연결만 따라간다. 활동 기록을 거쳐 이어진 것은 넣지 않는다.

팀 보기 범위 (`app/visibility.py`): `user` 는 로그인한 사용자다. None 이면 오류를 낸다 (None 은 "모두 봄" 이라 빠뜨리면 거르지 않게 된다). 부르는 쪽이 무엇을 읽어 왔든 여기서 `visibility.visible_rows` 로 한 번 더 거른다. 그래서 거르지 않는 세션(POST 가 다시 그린 화면)에서도
볼 수 없는 기록의 이름·건수·주소가 나오지 않는다. 물어본 기록 자체도 볼 수 없으면 결과 사전에 없다: 부르는 쪽은 `[번호]` 대신 `.get(번호)` 로 받고 없으면 그리지 않는다
(`flow` 는 빈 목록). 볼 수 없는 기록에 이어진 자리(제안의 영업기회, 영업기회의 프로젝트)는 버튼도 문장도 그 사실을 말하지 않는다 (`HIDDEN`).
이 앱에는 "보기만 하는" 권한이 없다: 볼 수 있으면 고칠 수 있다. 그런 권한이 생기면 `NextStep.without_buttons` 로 버튼을 뺀다.

여기 함수는 읽기만 한다. 화면 글은 해요체다."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, defer, selectinload

from app import contracts as contracts_lib, lineage, ontology, visibility
from app.korean import josa
from app.models import (
    AIJob, BM, Contract, Customer, CustomerNeed, Intake, Opportunity, Partner, Project, Proposal, Solution, Strategy, User, opportunity_contracts, opportunity_solutions, project_contracts, proposal_solutions,
)
from app.money import format_amount
from app.proposals import deck_is_old, deck_is_stale, display_title, is_group, outline_is_legacy, target_name, open_check_slides, check_progress


CONTACT_QUIET_DAYS = 30  # 고객 상세의 띠: 이보다 오래 연락이 없으면 며칠째인지 느낌표와 함께 말한다 (목록의 "오래 연락 없음" 거르기는 `ontology.CUSTOMER_QUIET_DAYS`)


@dataclass(frozen=True)
class Action:
    """버튼 하나. `post` 가 비면 링크(`href`), 있으면 그 주소로 보내는 버튼(숨은 칸 `fields`)이고 `href` 는 그 일을 하는 화면이다."""

    label: str
    href: str
    post: str = ""
    fields: tuple[tuple[str, str], ...] = ()
    ai: bool = False  # AI 를 쓰는 버튼 (AI 가 꺼졌으면 누를 수 없다: `ai_attrs`)
    confirm: str = ""  # 누르기 전에 되묻는 글
    form: str = ""  # 띠 안에서 펴는 작은 폼의 이름 ("next": 다음 할 일과 날짜). 폼을 넘기지 않은 화면에서는 링크다


class Say(str):
    """띠의 글을 할 일(큰 글)과 까닭(그 밑 한 줄)으로 따로 받은 것. 한 줄로 쓰는 곳에서는 둘을 이은 보통 글과 같다.
    기록 이름이 글에 들어갈 수 있으므로 이은 글을 다시 나누지 않는다: 두 문장이면 `Say("계약서를 올려요.", "AI가 기본 항목을 채워요.")` 로 쓴다."""

    do: str
    why: str

    def __new__(cls, do: str, why: str = "") -> "Say":
        out = super().__new__(cls, f"{do} {why}" if why else do)
        out.do, out.why = do, why
        return out


@dataclass(frozen=True)
class NextStep:
    code: str  # 맞은 줄의 이름 (시험·목록의 걸러 보기용. 화면에 보이지 않는다)
    text: str  # 띠의 글. 할 일과 까닭 두 문장이면 `Say(할 일, 까닭)`
    short: str  # 목록·홈의 짧은 말
    url: str  # 이 기록의 상세 주소
    primary: Action | None = None
    secondary: Action | None = None
    tone: str = ""  # "warn" = 날짜가 지나 먼저 챙길 것
    note: str = ""  # 문장 밑 작은 글 (보조 버튼을 언제 누르는지)
    when: str = ""  # 문장 위 작은 글: 언제까지인지, 며칠 지났는지, 지금 상태 (비면 "다음 할 일")
    hue: str = ""  # "check" = 그 작은 글이 주황 (늦지는 않았지만 확인이 필요하다)
    go: Action | None = None  # 목록의 짧은 말이 파란 버튼과 다른 일이면 그 일 (비면 파란 버튼)
    task: int | None = None  # 띠가 말하는 후속 조치의 번호 (활동 기록). 아래 목록이 같은 버튼을 또 그리지 않게

    @property
    def parts(self) -> tuple[str, str]:
        """띠에 그릴 (큰 글, 작은 글): `Say` 로 따로 받은 할 일과 까닭. 보통 글이면 모두 큰 글이다. 큰 글 끝의 마침표는 빼고, 사람이 쓴 할 일은 그대로 둔다."""
        do, why = (self.text.do, self.text.why) if isinstance(self.text, Say) else (self.text, "")
        return (do if self.code in ("mine", "overdue", "tasks") else do.removesuffix(".")), why

    @property
    def plain(self) -> "NextStep":
        """작은 글(`note`)을 뺀 띠: 같은 말을 바로 옆에서 하는 화면(구성안의 붙어 있는 막대)이 쓴다."""
        return replace(self, note="")

    @property
    def link(self) -> str:
        """목록·홈의 줄이 여는 주소. 보내는 버튼은 여기서 바로 누르지 않고 그 화면으로 간다."""
        action = self.go or self.primary
        return action.href if action is not None else self.url

    def without_buttons(self) -> NextStep:
        return replace(self, primary=None, secondary=None, go=None)


@dataclass(frozen=True)
class WinTask:
    code: str  # date / contract / amount / project
    label: str
    done: bool
    action: Action
    records: tuple = ()  # 끝난 줄이 가리키는 기록 (계약·프로젝트). 금액 맞추기는 견준 계약
    say: str = ""  # 띠가 이 일 하나를 권할 때의 문장
    detail: str = ""  # 카드의 그 줄에만 보이는 자세한 말 (두 금액)
    check: bool = False  # 고칠 일이 아니라 확인할 일: 마무리를 막지 않는다 (`done` 과 함께 쓴다)


@dataclass(frozen=True)
class FlowItem:
    name: str
    url: str


@dataclass(frozen=True)
class FlowStep:
    key: str
    label: str
    here: bool = False  # 지금 보는 화면
    near: bool = False  # 좁은 화면에서도 보이는 칸 (지금 화면과 앞뒤 하나)
    items: tuple[FlowItem, ...] = ()
    note: str = ""  # 이름 대신 보일 글 (수주한 날)


HIDDEN = object()  # 이어진 기록이 있지만 이 사람이 볼 수 없다
FLOW = (("solution", "솔루션"), ("proposal", "제안"), ("opportunity", "영업기회"), ("won", "수주"), ("contract", "계약"), ("project", "프로젝트"))
FLOW_HERE = {Solution: "solution", Proposal: "proposal", Opportunity: "opportunity", Contract: "contract", Project: "project"}
RESTYLE_CONFIRM = "이 구성안은 옛 양식이라 구성안부터 다시 만들어요. 직접 고친 내용과 확인 표시는 없어져요. 계속할까요?"
_CHUNK = 500


# ---- 읽기 ----

def _chunks(ids: Iterable[int]):
    ordered = sorted({i for i in ids if i is not None})
    for i in range(0, len(ordered), _CHUNK):
        yield ordered[i:i + _CHUNK]


def _seen(db: Session, user: User, rows) -> list:
    """볼 수 있는 기록만, 번호순으로 한 번씩."""
    if user is None:
        raise ValueError("다음 할 일은 로그인한 사용자를 알아야 구할 수 있어요 (보기 범위)")
    rows = sorted({r.id: r for r in rows}.values(), key=lambda r: r.id)
    return visibility.visible_rows(db, user, rows)


def _by_ids(db: Session, user: User, model, ids, *options) -> dict[int, object]:
    rows = [r for chunk in _chunks(ids) for r in db.scalars(select(model).where(model.id.in_(chunk)).options(*options))]
    return {r.id: r for r in _seen(db, user, rows)}


_LIGHT = (defer(Proposal.outline), defer(Proposal.directions), selectinload(Proposal.customer), selectinload(Proposal.project))  # 큰 JSON 칸은 읽지 않는다


# ---- 제안 ----

def proposal_titles(db: Session, user: User, proposals: Iterable[Proposal]) -> dict[int, str]:
    """제안의 이름. 제목이 빈 제안은 프로젝트 이름으로 짓는데(`plain_title`), 그 프로젝트를 볼 수 없는 사람에게는 대상 이름만 쓴다.
    대상 고객은 모두가 보는 기록이고 그룹 이름은 제안 자신의 칸이라 거를 것이 없다."""
    proposals = _seen(db, user, proposals)
    seen = _by_ids(db, user, Project, [p.project_id for p in proposals if not p.title])
    return {p.id: display_title(p) if p.title or p.project_id is None or p.project_id in seen else f"{target_name(p)} 제안" for p in proposals}


def _proposal(p: Proposal, opportunity, job_status: str | None, decks_dir: Path, ai_off: bool) -> NextStep:
    url = f"/proposals/{p.id}"

    def step(code, text, short, primary=None, secondary=None, when="", hue="", go=None):
        return NextStep(code, text, short, url, primary, secondary, when=when, hue=hue, go=go)

    if job_status in ontology.JOB_ACTIVE:
        if ai_off and job_status == ontology.JOB_PENDING:  # 작업 처리기가 꺼져 시작되지 않는다
            return step("ai_waiting", Say("AI가 켜지기를 기다려요.", "켜지면 이어서 만들어요."), "AI를 기다리는 중", when="AI가 꺼져 있어요")
        return step("ai_busy", Say("AI가 만들고 있어요.", "다른 화면에 가도 계속돼요."), "AI가 만드는 중", when="AI가 일하는 중")
    directions = p.directions or []
    picked = p.selected_index is not None and 0 <= p.selected_index < len(directions)
    has_outline = bool(p.outline and p.outline.get("slides"))
    outline = Action("구성안 보기", f"{url}/outline")
    if not has_outline:
        if picked:
            return step("outline", Say("더할 내용을 말로 적어요.", "다 됐으면 구성안을 만들어요."), "구성안 만들기", Action("구성안 만들기", f"{url}#outline", post=f"{url}/outline", ai=True), when="방향을 골랐어요")
        if directions:
            return step("pick", "마음에 드는 방향 하나를 골라요.", "방향 고르기", when=f"AI가 {len(directions)}가지를 만들었어요", go=Action("방향 고르기", f"{url}#directions"))  # 큰 버튼 없음: 바로 밑 방향 카드마다 고르는 버튼이 있다. 목록에서는 `go` 로 그 자리에 간다
        return step("directions", Say("제안 방향 3가지를 받아요.", "AI가 만들어 줘요."), "방향 만들기", Action("방향 만들기", f"{url}#directions", post=f"{url}/directions", ai=True), when="대상을 정했어요")
    confirm = RESTYLE_CONFIRM if outline_is_legacy(p.outline) and not ai_off else ""
    checks, first = check_progress(p.outline), next(iter(open_check_slides(p.outline)), None)
    left, stale, old = checks["left"], bool(p.deck_name) and deck_is_stale(p), bool(p.deck_name) and deck_is_old(p, decks_dir)
    build = Action("PPT 다시 만들기" if p.deck_name else "PPT 만들기", f"{url}#deck", post=f"{url}/deck", confirm=confirm)
    download = Action("고객용 PPT 내려받기", f"{url}/deck")
    if left:  # 확인하다 만 곳부터 이어서 본다. 확인하다 글을 고칠 수 있으므로 다시 만들기보다 먼저다. 만들기와 내려받기는 막지 않는다 (보조 버튼)
        ready = bool(p.deck_name) and not stale and not old
        text = Say(f"보내기 전에 {left}곳을 확인해요.", "확인하지 않은 말이 PPT에 들어 있어요.") if ready else Say(f"확인할 곳 {left}곳을 봐요.", f"다 보면 PPT를 {'다시 ' if p.deck_name else ''}만들어요. 지금 만들면 확인하지 않은 말이 들어갈 수 있어요.")
        when = "PPT가 나왔어요" if ready else f"{len(p.outline['slides'])}장 가운데 {len(open_check_slides(p.outline))}장이 남았어요"
        check = Action("이어서 확인하기" if checks["done"] else "확인하기", f"{url}/outline?open={first['index']}#slide-{first['index']}")  # 확인할 첫 장이 펴진 구성안
        return NextStep("check_deck" if ready else "check", text, f"확인할 곳 {left}곳", url, check, download if ready else build, note=checks["text"] if checks["done"] else "", when=when, hue="" if ready else "check")
    seen_all = "구성안을 모두 확인했어요" if checks["total"] else "구성안이 준비됐어요"
    if not p.deck_name:
        return step("deck", Say("PPT를 만들어요.", "고객용과 내부 검토용이 함께 나와요."), "PPT 만들기", build, outline, when=seen_all)
    if stale:
        return step("deck_stale", Say("PPT를 다시 만들어요.", "지금 파일은 바뀌기 전 내용이에요."), "PPT 다시 만들기", build, outline, when="구성안이 바뀌었어요", hue="check")
    if old:  # 고객용·내부 검토용으로 나누기 전의 파일은 내려받을 수 없다
        return step("deck_old", Say("PPT를 다시 만들어요.", "예전 파일은 내려받을 수 없어요."), "PPT 다시 만들기", build, outline, when="예전에 만든 파일이에요", hue="check")
    if is_group(p):  # 여러 고객 제안은 한 고객의 영업기회에 잇지 않는다
        return step("deliver", Say("고객에게 전할 PPT가 나왔어요.", "전한 뒤에는 고객 반응을 활동 기록에 적어요."), "고객에게 전하기", download, Action("활동 기록 쓰기", "/activities/new"), when=seen_all)
    if opportunity is HIDDEN:
        return step("deliver", Say("고객에게 전할 PPT가 나왔어요.", "전한 뒤에는 고객 반응을 활동 기록에 적어요."), "고객에게 전하기", download, Action("활동 기록 쓰기", f"/activities/new?customer_id={p.customer_id}"), when=seen_all)
    if opportunity is None:
        return step("no_opportunity", Say("고객에게 전할 PPT가 나왔어요.", "전한 뒤에는 영업기회로 관리해요."), "영업기회 만들기", download, Action("영업기회 만들기", f"/opportunities/new?proposal_id={p.id}"), when=seen_all)
    return step("done", Say("고객에게 전할 PPT가 나왔어요.", "전한 뒤에는 고객 반응을 영업기회에 적어요."), "고객 반응 적기", download, Action("영업기회 보기", f"/opportunities/{opportunity.id}"), when=seen_all,
                go=Action("고객 반응 적기", f"/opportunities/{opportunity.id}#rel-R6-activity"))  # 목록에서는 반응을 적는 자리로


def for_proposals(db: Session, user: User, proposals: Iterable[Proposal], decks_dir: Path, ai_off: bool = False) -> dict[int, NextStep]:
    """`ai_off`: AI 작업 처리기가 꺼진 서버인가 (화면의 `ai_off` 값)."""
    proposals = _seen(db, user, proposals)
    seen = _by_ids(db, user, Opportunity, [p.opportunity_id for p in proposals])
    jobs = {i: status for chunk in _chunks(p.active_job_id for p in proposals) for i, status in db.execute(select(AIJob.id, AIJob.status).where(AIJob.id.in_(chunk)))}
    return {p.id: _proposal(p, None if p.opportunity_id is None else seen.get(p.opportunity_id, HIDDEN), jobs.get(p.active_job_id), decks_dir, ai_off) for p in proposals}


# ---- 영업기회 ----

FROM_PROJECT = "프로젝트에 이어 둔 계약이에요. 이 수주에도 이으면 금액을 견줘 드려요."
NOT_COMPARED = "이 계약은 수주 금액과 견줄 수 없어요. 금액이 맞는지 직접 확인해 주세요."


def win_tasks(opp: Opportunity, contracts: list[Contract], project, amount: "lineage.AmountNote | None" = None, project_contracts: Iterable[Contract] = (), blind: bool = False) -> list[WinTask]:
    """수주한 뒤 마무리할 일, 하는 순서대로. `project` 는 Project·None·HIDDEN (볼 수 없는 프로젝트에 이어졌으면 그 줄을 넣지 않는다).
    `amount`: 계약과 다른 금액. 결재일도 금액도 비었으면 결재일 폼에서 함께 적으므로 따로 넣지 않는다. 다르다고 말할 수 없으면(`AmountNote.sure`) 확인할 일로만 넣는다.
    `project_contracts`: 이 수주에는 잇지 않고 프로젝트에만 이은 계약 (이어진 계약이 없을 때만 쓴다: 이미 있는 계약서를 다시 올리라고 하지 않는다). `blind`: 계약이 있지만 금액을 견줄 수 없다."""
    url = f"/opportunities/{opp.id}"
    kept = tuple(contracts) or tuple(project_contracts)
    win = f"{url}?do=win#next-step"
    out = [
        WinTask("date", "결재일 적기", opp.won_approved_on is not None, Action("결재일 적기", win, form="win"), say=Say("결재일을 적어요.", "적으면 실적에 들어가요.")),
        WinTask("contract", "계약서 올리기", bool(kept), Action("계약서 올리기", f"/contracts/upload?opportunity_id={opp.id}"), kept, say=Say("계약서를 올려요.", "AI가 기본 항목을 채워요."),
                detail=NOT_COMPARED if blind else FROM_PROJECT if kept and not contracts else ""),
    ]
    if amount is not None and (opp.won_approved_on is not None or amount.won is not None):
        out.append(WinTask("amount", "금액 맞추기" if amount.sure else "금액 확인하기", not amount.sure, Action(amount_label(amount.won), f"{url}?do=amount#next-step", form="amount"), amount.contracts, say=amount_say(amount), detail=amount.text, check=not amount.sure))
    if project is not HIDDEN:
        out.append(WinTask("project", "프로젝트 만들기", project is not None, Action("프로젝트 만들기", f"{url}/convert"), (project,) if project is not None else (), say="이제 프로젝트를 만들어 이어 가요."))
    return out


def amount_say(note: "lineage.AmountNote") -> str:
    """수주 확정 금액과 계약 금액이 다르다는 말. 영업기회·계약·프로젝트·목표 화면이 같은 글을 쓴다."""
    if note.won is None:
        return Say("수주 금액이 비어 있어요.", "계약 금액을 보고 적어요.")
    if not note.sure:
        return note.text
    return Say(f"수주 금액과 {'계약 금액이' if len(note.contracts) == 1 else f'계약 {len(note.contracts)}건의 합계가'} 달라요.", f"{note.pair}. 맞는 금액으로 고쳐요.")


def amount_label(won: int | None) -> str:
    """확정 금액 한 칸을 펴는 버튼과 그 폼의 이름."""
    return "금액 적기" if won is None else "금액 고치기"


def _win_when(first: WinTask, done: int, total: int) -> str:
    """수주 마무리 띠의 위 작은 글 (영업기회와 그 프로젝트 화면이 같이 쓴다)."""
    return f"{'수주를 축하해요' if first.code == 'date' else '수주는 저장됐어요'} · 이어서 할 것"


def _stage_action(o: Opportunity, label: str, code: str) -> Action:
    url = f"/opportunities/{o.id}"
    if code in ontology.OPPORTUNITY_CLOSED_STAGES:  # 수주·실패는 사유 화면을 거친다
        return Action(label, f"{url}/close?to={code}")
    return Action(label, url, post=f"{url}/stage", fields=(("stage", code),))


def _flow_action(o: Opportunity, proposals: list[Proposal]) -> tuple[str, str, str, Action]:
    """단계와 제안을 보고 정한 일: (이름, 문장, 짧은 말, 버튼). 단계는 한 칸씩만 권한다."""
    making = [p for p in proposals if p.status != ontology.PROPOSAL_STATUS_DECK]
    if making:
        return "proposal_open", "만들던 제안을 이어서 써요.", "제안 이어 하기", Action("제안 이어 하기", f"/proposals/{making[-1].id}")
    if o.stage == "negotiating":
        return "negotiating", "결과가 나왔나요?", "결과 적기", _stage_action(o, "수주로 바꾸기", "won")
    if not proposals:
        return "no_proposal", "고객에게 보일 제안을 만들어요.", "제안 만들기", Action("제안 만들기", f"/proposals/new?customer_id={o.customer_id}&opportunity_id={o.id}")
    if o.stage == "discovery":
        return "to_proposing", "제안서를 고객에게 전했나요?", "제안 중으로 바꾸기", _stage_action(o, "제안 중으로 바꾸기", "proposing")
    return "proposal_done", WHEN["proposal_done"], "협상으로 바꾸기", _stage_action(o, "협상으로 바꾸기", "negotiating")


WHEN = {  # 보조 버튼이 단계를 바꾸는 일이면 언제 누르는지 작은 글로 알린다
    "to_proposing": "제안서를 고객에게 전했으면 제안 중으로 바꿔요.", "proposal_done": "조건을 맞추기 시작했으면 협상으로 바꿔요.", "negotiating": "결과가 나왔으면 수주로 바꿔요."}
FINISH_AND_NEXT = "끝내고 다음 할 일 적기"  # 누르면 다음 할 일 칸이 펴진다. 바로 끝나는 활동 기록의 할 일은 "끝냈어요" (같은 이름이면 무엇이 일어날지 모른다, 2027-01-01)
TASK_SHOWN = 40  # 띠에 보이는 할 일의 글자 수


def _opportunity(o: Opportunity, proposals: list[Proposal], tasks: list[WinTask], project, today: date) -> NextStep:
    from app import ui

    url = f"/opportunities/{o.id}"

    def step(code, text, short, primary=None, secondary=None, tone="", **more):
        return NextStep(code, text, short, url, primary, secondary, tone, **more)

    if o.stage == ontology.OPPORTUNITY_STAGE_WON:
        left = [t for t in tasks if not t.done]
        if left:
            first, see = left[0], None
            if first.code == "amount":  # 계약이 여럿이면 그 목록이 있는 마무리 카드로
                see = Action("계약 보기", f"/contracts/{first.records[0].id}") if len(first.records) == 1 else Action("계약 모두 보기", f"{url}#win")
            return step("won_left", first.say, first.label, first.action, see, when=_win_when(first, len(tasks) - len(left), len(tasks)))
        note = next((t.say for t in tasks if t.check), "")
        if project is HIDDEN:
            return step("won_done", "마무리가 끝났어요.", "마무리 끝남", note=note)
        return step("won_done", Say("마무리가 끝났어요.", "프로젝트에서 이어 가요."), "마무리 끝남", Action("프로젝트 보기", f"/projects/{project.id}"), note=note)
    if o.stage not in ontology.OPPORTUNITY_OPEN_STAGES:
        return step("closed", Say("지금은 멈춘 건이에요.", "다시 하려면 아래에서 단계를 골라요."), "진행하지 않음")
    write = Action("할 일 적기", f"{url}?do=next#next-step", form="next")
    finished = Action(FINISH_AND_NEXT, f"{url}?do=done#next-step", form="done")
    code, text, short, action = _flow_action(o, proposals)
    if o.next_step:
        task = ui.first_line(o.next_step, TASK_SHOWN) or o.next_step
        if o.next_step_due is not None and o.next_step_due < today:
            days = (today - o.next_step_due).days
            return step("overdue", task, f"{days}일 지남", finished, Action("날짜 바꾸기", f"{url}?do=due#next-step", form="due"), "warn", when=f"{days}일 지났어요")
        by = "" if o.next_step_due is None else "오늘까지" if o.next_step_due == today else f"{ui.short_date(o.next_step_due, today)}까지"
        return step("mine", task, short, finished, action, note=WHEN.get(code, ""), when=" · ".join(filter(None, ("다음 할 일", by))), go=action)
    if code != "negotiating":
        return step(code, text, short, action, write, when=ontology.OPPORTUNITY_STAGES[o.stage])
    left = (o.expected_close - today).days if o.expected_close is not None else None
    note = "수주로 바꾸면 계약서와 프로젝트를 이어서 준비해요."
    if left is not None and left < 0:  # 예상 수주일이 지났으면 두 결과를 나란히 묻는다
        return step(code, text, short, action, _stage_action(o, "실패로 바꾸기", "lost"), "warn", note=note, when=f"결정될 날이 {-left}일 지났어요")
    when = "협상 중" if left is None else "협상 중 · 오늘이 결정될 날이에요" if left == 0 else f"협상 중 · 결정될 날까지 {left}일"
    return step(code, text, short, action, write, note=note, when=when)


def _proposals_of(db: Session, user: User, opportunity_ids) -> dict[int, list[Proposal]]:
    rows = [p for chunk in _chunks(opportunity_ids) for p in db.scalars(select(Proposal).where(Proposal.opportunity_id.in_(chunk)).options(*_LIGHT))]
    out: dict[int, list[Proposal]] = {}
    for p in _seen(db, user, rows):
        out.setdefault(p.opportunity_id, []).append(p)
    return out


def _contracts_of(db: Session, user: User, opportunity_ids) -> dict[int, list[Contract]]:
    cols = opportunity_contracts.c
    pairs = [tuple(r) for chunk in _chunks(opportunity_ids) for r in db.execute(select(cols.opportunity_id, cols.contract_id).where(cols.opportunity_id.in_(chunk)))]
    seen = _by_ids(db, user, Contract, [c for _, c in pairs])
    out: dict[int, list[Contract]] = {}
    for oid, cid in sorted(pairs):
        if cid in seen:
            out.setdefault(oid, []).append(seen[cid])
    return out


def won_state(db: Session, user: User, opp: Opportunity) -> list[WinTask]:
    """영업기회 상세의 수주 마무리 카드 (띠와 같은 목록). 볼 수 없는 영업기회면 빈 목록."""
    if not _seen(db, user, [opp]):
        return []
    return _win_tasks_of(db, user, [opp], _by_ids(db, user, Project, [opp.project_id])).get(opp.id, [])


def _win_tasks_of(db: Session, user: User, won: list[Opportunity], projects: dict) -> dict[int, list[WinTask]]:
    """수주한 (볼 수 있는) 영업기회들의 마무리 목록. 질의 수는 건수와 무관하다."""
    contracts, (amounts, blind) = _contracts_of(db, user, [o.id for o in won]), lineage.compare(db, user, won)
    theirs = _project_contracts_of(db, user, won, projects)
    return {o.id: win_tasks(o, contracts.get(o.id, []), _project_of(o, projects), amounts.get(o.id), theirs.get(o.id, ()), o.id in blind) for o in won}


def _project_contracts_of(db: Session, user: User, won: list[Opportunity], projects: dict) -> dict[int, list[Contract]]:
    """{영업기회 번호: 그 프로젝트에만 이은 같은 고객의 계약}. 어느 영업기회에든 이은 계약은 뺀다 (다른 수주의 계약일 수 있다). 볼 수 있는 프로젝트와 계약만."""
    here = {o.project_id for o in won if o.project_id in projects}
    if not here:
        return {}
    cols = project_contracts.c
    pairs = [tuple(r) for chunk in _chunks(here) for r in db.execute(select(cols.business_id, cols.contract_id).where(
        cols.business_id.in_(chunk), cols.contract_id.not_in(select(opportunity_contracts.c.contract_id))))]
    seen = _by_ids(db, user, Contract, [c for _, c in pairs])
    return {o.id: [seen[c] for p, c in sorted(pairs) if p == o.project_id and c in seen and seen[c].customer_id == o.customer_id] for o in won if o.project_id in here}


def _project_of(o: Opportunity, seen: dict):
    return None if o.project_id is None else seen.get(o.project_id, HIDDEN)


def for_opportunities(db: Session, user: User, opportunities: Iterable[Opportunity], today: date) -> dict[int, NextStep]:
    opportunities = _seen(db, user, opportunities)
    won = [o for o in opportunities if o.stage == ontology.OPPORTUNITY_STAGE_WON]
    proposals = _proposals_of(db, user, [o.id for o in opportunities if o.stage in ontology.OPPORTUNITY_OPEN_STAGES])
    projects = _by_ids(db, user, Project, [o.project_id for o in won])
    tasks = _win_tasks_of(db, user, won, projects)
    return {o.id: _opportunity(o, proposals.get(o.id, []), tasks.get(o.id, []), _project_of(o, projects), today) for o in opportunities}


STALE_SAY = {  # 띠가 말하지 않는 두 까닭. 홈 "오늘 할 일" 의 줄만 쓴다: (글, 버튼에 보일 짧은 이름)
    "close_past": ("결정될 날을 다시 정해 주세요", "날짜 고치기"), "quiet": ("고객 소식을 확인하고 기록해 주세요", "기록 쓰기")}


def todo_line(o: Opportunity, step: NextStep | None, code: str) -> tuple[str, Action]:
    """홈 "오늘 할 일" 한 줄의 글과 버튼. `step` 은 그 영업기회 상세의 띠가 쓰는 것(`for_opportunities`)이라 홈과 상세가 같은 말을 한다.
    `code` 는 이 줄이 나온 까닭 (`today_work`). 적어 둔 할 일은 날짜 배지가 따로 있으므로 할 일 글만 쓴다."""
    from app.opportunities import STALE_FIX

    if code in STALE_SAY or step is None or step.primary is None:
        label, href = STALE_FIX[code if code in STALE_FIX else "overdue"]
        return STALE_SAY.get(code, (o.next_step or label,))[0], Action(label, href.format(id=o.id))
    return o.next_step or step.text, step.primary


# ---- 솔루션 ----

def _solution(s: Solution, mine: list[Proposal]) -> NextStep:
    """`mine`: 이 사람이 만든, 이 솔루션이 든 제안 (번호순). 남이 만들던 제안을 "이어서 완성해요" 라고 하지 않는다.
    보류했거나 막 접수한 솔루션은 새 제안을 권하지 않는다(`ontology.STAGES_NOT_TO_OFFER`): 만들던 것만 이어서 하고, 없으면 보류는 멈춘 것이라고 말하고 접수는 고객 반응부터 묻게 한다."""
    url = f"/solutions/{s.id}"
    held = s.stage == ontology.STAGE_HOLD
    new = None if s.stage in ontology.STAGES_NOT_TO_OFFER else Action("새 제안 만들기", f"/proposals/new?solution_id={s.id}")
    making = [p for p in mine if p.status != ontology.PROPOSAL_STATUS_DECK]
    if making:
        return NextStep("proposal_open", "만들던 제안을 이어서 써요.", "제안 이어 하기", url, Action("제안 이어 하기", f"/proposals/{making[-1].id}"), new, when=f"만들던 제안 {len(making)}건")
    ready = [p for p in mine if p.opportunity_id is None and not is_group(p)]
    if ready:
        return NextStep("no_opportunity", Say("영업기회로 만들어요.", "만들어 두면 진행을 관리할 수 있어요."), "영업기회 만들기", url, Action("영업기회 만들기", f"/opportunities/new?proposal_id={ready[-1].id}"), new, when=ontology.PROPOSAL_STATUSES[ontology.PROPOSAL_STATUS_DECK])
    if held:
        return NextStep("closed", Say("지금은 멈춘 솔루션이에요.", "다시 쓰려면 아래에서 준비 단계를 골라요."), ontology.STAGES[s.stage], url, when=ontology.STAGES[s.stage])
    if new is None:
        return NextStep("ask", Say("관심 있을 고객에게 먼저 물어봐요.", "들은 이야기를 적고, 아래에서 준비 단계를 올려요."), "고객 반응 묻기", url, Action("활동 기록 쓰기", f"/activities/new?solution_id={s.id}"), when=ontology.STAGES[s.stage])
    return NextStep("propose", Say("필요한 고객에게 제안해요.", "고객을 고르면 AI가 제안 방향을 만들어요."), "제안 만들기", url, replace(new, label="제안 만들기"), when=ontology.STAGES.get(s.stage, ""))


def for_solutions(db: Session, user: User, solutions: Iterable[Solution]) -> dict[int, NextStep]:
    solutions = _seen(db, user, solutions)
    mine: dict[int, list[Proposal]] = {}
    for chunk in _chunks(s.id for s in solutions):
        stmt = (select(proposal_solutions.c.solution_id, Proposal).join(Proposal, Proposal.id == proposal_solutions.c.proposal_id)
                .where(proposal_solutions.c.solution_id.in_(chunk), Proposal.created_by_id == user.id).options(*_LIGHT).order_by(Proposal.id))
        for sid, p in db.execute(stmt):  # 내가 만든 제안은 늘 내가 볼 수 있다 (`visibility.visible`)
            mine.setdefault(sid, []).append(p)
    return {s.id: _solution(s, mine.get(s.id, [])) for s in solutions}


# ---- 계약, 프로젝트 ----

BLANK_FIELDS = {"owner": "owner_user_id"}  # 빈 값의 이름과 고치기 폼의 칸 이름이 다른 것


def contract_blanks(c: Contract) -> list[str]:
    """계약 상세가 "확인 필요" 로 보이는 칸의 이름. 계약일은 체결한 뒤에만 빈 값으로 본다."""
    signed = c.status in ontology.CONTRACT_STATUS_GROUPS["active"]
    checks = [("kind", c.kind), ("our_role", c.our_role), ("signed_on", c.signed_on or not signed), ("start_on", c.start_on), ("end_on", c.end_on),
              ("amount", contracts_lib.amount_text(c)), ("payment_terms", c.payment_terms), ("auto_renew", c.auto_renew is not None), ("owner", c.owner_user_id)]
    return [name for name, value in checks if not value]


def _contract(c: Contract, today: date, amount: "tuple[int, lineage.AmountNote] | None" = None) -> NextStep:
    from app import ui

    url = f"/contracts/{c.id}"
    if c.status in ontology.CONTRACT_STATUS_GROUPS["closed"]:
        return NextStep("closed", f"지금은 '{ontology.CONTRACT_STATUSES[c.status]}' 상태인 계약이에요.", ontology.CONTRACT_STATUSES[c.status], url)
    if amount is not None:
        oid, note = amount
        fix = Action("수주 " + amount_label(note.won), f"/opportunities/{oid}?do=amount#next-step")
        return NextStep("amount", amount_say(note), "금액 맞추기", url, *((fix,) if note.won is None else (Action("계약 금액 고치기", f"{url}/edit"), fix)), when="금액 확인", hue="check")
    if blanks := contract_blanks(c):
        return NextStep("blanks", "계약서를 보고 빈 값을 채워요.", f"빈 값 {len(blanks)}개", url, Action("빈 값 채우기", f"{url}/edit?fill=1#f-{BLANK_FIELDS.get(blanks[0], blanks[0])}"), when=f"빈 값 {len(blanks)}개", hue="check")
    if c.status == "waiting":
        days = (today - c.waiting_since).days if c.waiting_since else 0
        who = c.waiting_to.strip() or getattr(c.customer or c.partner, "name", "")
        return NextStep("waiting", Say((f'"{who}"의' if who else "상대의") + " 회신을 받아요.", "받으면 새 계약서를 올려요."), "회신 기다리는 중", url, Action("새 계약서 올리기", f"{url}?do=version#version-add"), when=f"{days}일째 기다려요" if days > 0 else "회신 대기", hue="check" if days > 7 else "")
    if c.status in ontology.CONTRACT_STATUS_GROUPS["open"]:
        if not c.versions:
            return NextStep("no_version", Say("받은 계약서를 더해요.", "더하면 검토 의견을 적을 수 있어요."), "계약서 더하기", url, Action("받은 계약서 더하기", f"{url}?do=version#version-add"), when="계약서가 없어요")
        return NextStep("review", Say("검토 의견을 적어요.", "합의되면 상태를 체결로 바꿔요."), "검토 의견 적기", url, Action("검토 의견 적기", f"{url}?do=review#versions"), when=ontology.CONTRACT_STATUSES[c.status])
    days = contracts_lib.alerts(c, today)
    ahead = [a for a in days if not a.past]
    if ahead:
        return NextStep("watch", f"지켜볼 날짜는 {ui.short_date(ahead[0].day, today)}이에요 ({ahead[0].label}).", ui.short_date(ahead[0].day, today), url)
    return NextStep("watch_past", Say("지켜볼 날짜가 모두 지났어요.", "연장하거나 끝낼지 확인해요."), "연장 확인", url, tone="warn")


def for_contracts(db: Session, user: User, rows: Iterable[Contract], today: date) -> dict[int, NextStep]:
    rows = _seen(db, user, rows)
    link = opportunity_contracts.c
    linked = {i for chunk in _chunks(c.id for c in rows) for i in db.scalars(select(link.opportunity_id).where(link.contract_id.in_(chunk)))}
    won = [o for o in _by_ids(db, user, Opportunity, linked).values() if o.stage == ontology.OPPORTUNITY_STAGE_WON]
    differ = {c.id: (oid, note) for oid, note in lineage.amount_notes(db, user, won).items() if note.sure for c in note.contracts}
    return {c.id: _contract(c, today, differ.get(c.id)) for c in rows}


def for_needs(db: Session, user: User, rows: Iterable[CustomerNeed]) -> dict[int, NextStep]:
    """고객 니즈: 영업기회에 묶였으면 그 건으로, 아니면 만들기로. 볼 수 없는 건에 묶였으면 이름도 버튼도 내지 않는다."""
    from app.needs import effective_status

    rows = _seen(db, user, rows)
    ids = {n.opportunity_id for n in rows if n.opportunity_id is not None}
    seen = _by_ids(db, user, Opportunity, ids)
    out = {}
    for n in rows:
        url, state = f"/needs/{n.id}", ontology.NEED_STATUSES.get(effective_status(n), "")  # 상태 칸과 같은 말: 묶인 니즈는 "영업기회로 만듦"
        if n.opportunity_id is not None:
            opp = seen.get(n.opportunity_id)
            if opp is not None:
                out[n.id] = NextStep("opportunity", Say("영업기회에서 이어 가요.", "이 니즈로 만든 영업기회가 있어요."), "영업기회 보기", url, Action("영업기회 보기", f"/opportunities/{opp.id}"), when=state)
        elif n.customer_id is not None:
            out[n.id] = NextStep("make", Say("영업기회로 만들어요.", "만들어 두면 진행을 관리할 수 있어요."), "영업기회 만들기", url, Action("영업기회 만들기", f"/opportunities/new?customer_id={n.customer_id}&need_id={n.id}"), when=state)
        else:
            out[n.id] = NextStep("customer", Say("어느 고객인지 골라요.", "그래야 영업기회로 만들 수 있어요."), "고객 고르기", url, Action("고객 고르기", f"{url}/edit"), when=state)
    return out


def last_contacts(db: Session, user: User, ids: list[int]) -> dict[int, date]:
    """고객마다 마지막으로 만난 날: 볼 수 있는 활동 기록만 센다 (팀 대화에서 나온 일은 만난 기록이 아니다)."""
    from app.models import Activity

    acts = [a for chunk in _chunks(ids) for a in db.scalars(select(Activity).join(Activity.customers).where(Customer.id.in_(chunk), Activity.date.is_not(None), Activity.from_team_chat.is_not(True))
                                                            .options(defer(Activity.raw_text), defer(Activity.summary_md), selectinload(Activity.customers)).distinct())]
    out: dict[int, date] = {}
    for a in _seen(db, user, acts):
        for c in a.customers:
            out[c.id] = max(a.date, out.get(c.id, a.date))
    return out


def for_customers(db: Session, user: User, rows: Iterable[Customer], today: date) -> dict[int, NextStep]:
    """고객: 진행 중 영업기회 → 묶지 않은 니즈 → 활동 기록. 영업기회와 니즈, 만난 날은 볼 수 있는 것만 센다."""
    from app.money import format_amount

    rows = _seen(db, user, rows)
    ids = [c.id for c in rows]
    opps, needs = {}, {}
    for chunk in _chunks(ids):
        for o in _seen(db, user, db.scalars(select(Opportunity).where(Opportunity.customer_id.in_(chunk), Opportunity.stage.in_(ontology.OPPORTUNITY_OPEN_STAGES)))):
            opps.setdefault(o.customer_id, []).append(o)
        for n in _seen(db, user, db.scalars(select(CustomerNeed).where(CustomerNeed.customer_id.in_(chunk), CustomerNeed.opportunity_id.is_(None)))):
            needs.setdefault(n.customer_id, []).append(n)
    met = last_contacts(db, user, [i for i in ids if i not in opps and i not in needs])
    out = {}
    for c in rows:
        url, log = f"/customers/{c.id}", Action("활동 기록 쓰기", f"/activities/new?customer_id={c.id}")
        mine, want = opps.get(c.id, []), needs.get(c.id, [])
        if mine:
            href = f"/opportunities/{mine[0].id}" if len(mine) == 1 else f"/opportunities?customer_id={c.id}&stage={ontology.OPPORTUNITY_FILTER_OPEN}"
            when, say = " · ".join(filter(None, (f"진행 중 {len(mine)}건", format_amount(sum(o.amount or 0 for o in mine) or None)))), "진행 중인 영업기회를 이어 가요."
            if len(mine) == 1:
                one = mine[0]
                when, say = " · ".join(filter(None, ("진행 중 1건", ontology.OPPORTUNITY_STAGES[one.stage], format_amount(one.amount)))), f'"{one.name}"{josa(one.name, "을/를")[len(one.name):]} 이어 가요.'
            out[c.id] = NextStep("opportunity", say, "영업기회 보기", url, Action("영업기회 보기", href), log, when=when)
        elif want:
            out[c.id] = NextStep("make", Say("니즈를 영업기회로 만들어요.", "만들어 두면 진행을 관리할 수 있어요."), "영업기회 만들기", url,
                                 Action("영업기회 만들기", f"/opportunities/new?customer_id={c.id}" + "".join(f"&need_id={n.id}" for n in want)), log, when=f"니즈 {len(want)}건")
        else:
            days = (today - met[c.id]).days if c.id in met else -1
            quiet = days > CONTACT_QUIET_DAYS
            when = f"{days}일째 연락 없음" if quiet else "" if days < 0 else "오늘 만났어요" if days == 0 else f"마지막 접촉 {days}일 전"
            out[c.id] = NextStep("log", Say("연락해 보고 이야기를 적어요." if quiet else "만난 이야기를 적어요.", "AI가 니즈와 할 일을 뽑아 드려요."), "활동 기록 쓰기", url, log, Action("영업기회 만들기", f"/opportunities/new?customer_id={c.id}"), when=when, hue="check" if quiet else "")
    return out


def for_partners(db: Session, user: User, rows: Iterable[Partner]) -> dict[int, NextStep]:
    out = {}
    for p in _seen(db, user, rows):
        url, have, add = f"/partners/{p.id}", [s for s in p.solutions if s.candidate_since is None], Action("+ 솔루션 만들기", f"/solutions/new?partner_id={p.id}")
        ready = [s for s in have if s.stage not in ontology.STAGES_NOT_TO_OFFER]
        if not have:
            out[p.id] = NextStep("solution", Say("솔루션을 등록해요.", "그래야 제안에 쓸 수 있어요."), "솔루션 등록", url, add, when="솔루션 0개")
        elif not ready:  # 모두 막 접수했거나 멈춘 것: 제안을 권하지 않는다
            fresh = [s for s in have if s.stage != ontology.STAGE_HOLD]
            look = Action("솔루션 보기", f"/solutions/{(fresh or have)[0].id}" if len(fresh or have) == 1 else f"{url}#solutions")
            say = Say("관심 있을 고객에게 먼저 물어봐요.", "솔루션의 준비 단계를 올리면 제안할 수 있어요.") if fresh else Say("지금은 모두 멈춘 솔루션이에요.", "다시 쓰려면 솔루션을 열어 준비 단계를 골라요.")
            out[p.id] = NextStep("prepare", say, "솔루션 보기", url, look, add, when=f"솔루션 {len(have)}개")
        elif len(ready) == 1:
            say = "이 솔루션으로 제안해요." if len(have) == 1 else Say(f'"{ready[0].name}"{josa(ready[0].name, "으로/로")[len(ready[0].name):]} 제안해요.', "")
            out[p.id] = NextStep("propose", say, "제안 만들기", url, Action("제안 만들기", f"/proposals/new?solution_id={ready[0].id}"), add, when=f"솔루션 {len(have)}개")
        else:
            out[p.id] = NextStep("pick", "제안할 솔루션을 골라요.", "솔루션 고르기", url, Action("솔루션 고르기", f"{url}#solutions"), add, when=f"솔루션 {len(have)}개")
    return out


NEW_BM_STEPS = {  # 신규 사업의 지금 단계 -> (문장, 넘길 단계). 단계를 고르지 않은 옛 기록은 첫 단계로 본다
    "idea": (Say("내용을 적었어요.", "솔루션 조합과 대상 고객을 따져 볼 차례면 검토로 넘겨요."), "review"),
    "review": ("시범으로 해 볼 고객이 정해지면 파일럿으로 넘겨요.", "pilot"),
    "pilot": ("시범이 잘됐으면 사업화로 넘겨요.", "launch"),
}


def _new_bm(b: BM, making: bool, ai_off: bool) -> NextStep:
    """신규 사업 하나: AI 초안이나 직접 적은 내용을 채우고, 단계를 하나씩 넘기고, 사업화되면 사업 모델로 옮긴다."""
    url = f"/bms/{b.id}"
    if b.dev_stage == "launch":
        return NextStep("launch", Say("사업화했어요.", "사업 모델로 옮기면 영업이 제안에 쓸 수 있어요."), "사업 모델로 옮기기", url, Action("사업 모델로 옮기기", url, post=f"{url}/launch"))
    if b.dev_stage == "dropped":
        return NextStep("dropped", Say("더 진행하지 않기로 한 사업이에요.", "다시 하려면 아래 단계를 골라요."), "중단", url)
    if making:
        return NextStep("making", Say("AI가 초안을 만들고 있어요.", "다른 화면에 가도 계속돼요."), "AI가 만드는 중", url)
    write = Action("직접 적기", f"{url}/edit")
    if not (b.summary or b.target_customers or b.revenue_model or b.solutions):
        if b.ideas:
            return NextStep("choose", "AI 초안에서 마음에 드는 안 하나를 골라요.", "초안 고르기", url, Action("초안 보기", f"{url}#ai-ideas"), write)
        if ai_off:
            return NextStep("write", "어떤 사업인지 한 줄 설명과 대상 고객부터 적어요.", "직접 적기", url, write)
        return NextStep("ideas", "솔루션을 어떻게 묶어 팔지 AI 초안을 받아요.", "AI 초안 받기", url, Action("AI 초안 받기", url, post=f"{url}/ideas", ai=True), write)
    text, to = NEW_BM_STEPS.get(b.dev_stage or "", NEW_BM_STEPS["idea"])
    name = ontology.BM_DEV_STAGES[to]
    label = f"{josa(name, '으로/로')} 넘기기"
    return NextStep("stage", text, label, url, Action(label, url, post=f"{url}/stage", fields=(("stage", to),)))


def for_bms(db: Session, user: User, rows: Iterable[BM], ai_off: bool = False) -> dict[int, NextStep]:
    """운영 중인 사업 모델은 영업기회로, 신규 사업은 개발 단계를 하나씩 (`_new_bm`)."""
    seen = _seen(db, user, rows)
    jobs = {b.active_job_id for b in seen if b.active_job_id}
    busy = set(db.scalars(select(AIJob.id).where(AIJob.id.in_(jobs), AIJob.status.in_(ontology.JOB_ACTIVE)))) if jobs else set()
    return {b.id: NextStep("opportunity", "이 사업 모델로 제안할 고객을 찾아 영업기회를 만들어요.", "영업기회 만들기", f"/bms/{b.id}", Action("영업기회 만들기", f"/opportunities/new?from_bm_id={b.id}"))
            if b.kind == ontology.BM_KIND_EXISTING else _new_bm(b, b.active_job_id in busy, ai_off) for b in seen}


def for_materials(db: Session, user: User, rows: Iterable[Solution], used: dict[int, int]) -> dict[int, NextStep]:
    """리서치 자료: 쓸 곳에 붙인다. `used` = {번호: 쓰인 곳 수} (`research_materials.uses` 가 센 것)."""
    out = {}
    for s in _seen(db, user, rows):
        url, n = f"/research/candidates/{s.id}", used.get(s.id, 0)
        if s.candidate_shelved_at is not None:
            out[s.id] = NextStep("shelved", Say("보관한 자료예요.", "다시 쓰려면 꺼내요."), "다시 꺼내기", url, Action("다시 꺼내기", url, post=f"{url}/shelf"))
        else:
            out[s.id] = NextStep("use", Say(f"{n}곳에 쓰고 있어요.", "더 붙일 곳이 있으면 골라요.") if n else "이 자료를 근거로 쓸 제안이나 사업 방향을 골라 붙여요.", "쓸 곳 고르기", url,
                                 Action("쓸 곳 고르기", f"{url}?use=proposal", form="use"))
    return out


def for_strategies(db: Session, user: User, rows: Iterable[Strategy]) -> dict[int, NextStep]:
    return {s.id: NextStep("initiative", "이 방향으로 할 일을 과제로 만들어요.", "과제 만들기", f"/strategies/{s.id}", Action("+ 과제 만들기", f"/initiatives/new?strategy_id={s.id}"))
            for s in _seen(db, user, rows)}


def _mine(f, me: User | None) -> bool:
    """이 후속 조치가 내 것인가: 계정이 이어졌으면 그 계정, 아니면 담당 글이 내 이름인가. 누가 보는지 모르면 모두 내 것으로 본다."""
    from app.activity_rows import owner_matches_name

    if me is None or f.owner_user_id == me.id:
        return True
    return f.owner_user_id is None and owner_matches_name(f.owner, (me.name or me.username or "").strip())


def for_activity(activity, choices: list[Opportunity], linked: Iterable[Opportunity], mine_to_review: bool = False, today: date | None = None, me: User | None = None, writer: str = "") -> NextStep | None:
    """활동 기록 하나 (볼 수 있는 기록만 넘긴다). 위에서부터 처음 맞는 줄. `choices` = 이 기록을 붙일 수 있는 영업기회(`activity_attach.choices`),
    `linked` = 이 기록이나 그 니즈가 이미 이어진 영업기회. 둘 다 볼 수 있는 것만. 남은 할 일은 내 것 중 기한이 빠른 것 하나를 "끝냈어요" 버튼과 함께 말하고, 그동안 할 수 있는 다른 일은 보조 버튼에 둔다.
    내 것이 없으면 담당이 없는 일을 "내 담당으로 받기" 와 함께 말한다 (받으면 "끝냈어요" 로 바뀐다. 홈의 받기와 같은 길이라 그 사이 남이 받은 줄은 건드리지 않는다).
    남의 할 일(`me` 가 아닌 사람이 담당)은 내가 할 일이 더 없을 때만 누구 것인지와 함께 보이고, 버튼은 보통 버튼이며 누르면 한 번 묻는다.
    `writer` = 기록한 사람의 이름 (확인 전 회의록을 남이 열었을 때 누가 확인할 차례인지)."""
    from app import ui
    from app.activity_attach import no_customer, waiting

    url, needs, today = f"/activities/{activity.id}", waiting(activity), today or date.today()
    who = Action("고객 고르기", f"{url}?do=customer#next-step", form="customer")
    if mine_to_review:  # 파란 버튼은 본문의 "확인함" 하나
        return NextStep("review", Say("AI가 정리했어요.", "읽고 맞으면 아래 \"확인함\"을 눌러요."), "확인하기", url)
    if activity.review_state == "pending":  # 남이 확인할 차례: 누구를 기다리는지 말하고 버튼은 두지 않는다
        return NextStep("waiting", Say(f"{writer}님이 확인할 차례예요." if writer else "기록한 사람이 확인할 차례예요.", "확인하면 할 일과 고객 니즈가 나와요."), "확인 기다리는 중", url)
    if needs:
        n, make = len(needs), f"/opportunities/new?customer_id={needs[0].customer_id}" + "".join(f"&need_id={x.id}" for x in needs)
        if not choices:
            return NextStep("make", Say(f"니즈가 {n}건 나왔어요.", "영업기회로 만들어요."), "영업기회 만들기", url, Action("영업기회 만들기", make))
        new = Action("새 영업기회 만들기", make)
        if len(choices) == 1:
            return NextStep("attach", f"니즈 {n}건을 \"{choices[0].name}\"에 붙여요.", "영업기회에 붙이기", url, _attach(url, choices[0]), new)
        return NextStep("attach_pick", f"니즈 {n}건을 어느 영업기회에 붙일까요?", "영업기회에 붙이기", url, Action("붙이기", f"{url}#next-step", form="attach"), new)
    if any(x.customer_id is None for x in activity.needs):
        return NextStep("customer", "어느 고객의 이야기인지 골라요.", "고객 고르기", url, who)
    def by_day(first) -> tuple[str, str, bool]:
        late = first.due is not None and first.due < today
        when = "" if first.due is None else f"{(today - first.due).days}일 지났어요" if late else f"{ui.relative_due(first.due, today).text}까지"  # 아래 할 일 목록의 배지와 같은 말: 오늘·내일·1월 4일
        return ui.first_line(first.task, TASK_SHOWN) or first.task, when, late

    def finish(f, confirm: str = "") -> Action:
        return Action("끝냈어요", url, post=f"/follow-ups/{f.id}/toggle", fields=(("done", "1"),), confirm=confirm)

    open_ = sorted((f for f in activity.follow_ups if not f.done), key=lambda f: (f.due is None, f.due or date.max, f.id))
    mine = [f for f in open_ if _mine(f, me)]
    free = [f for f in open_ if f not in mine and f.owner_user_id is None and not (f.owner or "").strip()]
    theirs = [f for f in open_ if f not in mine and f not in free]
    if left := mine + free:
        first = left[0]
        task, by, late = by_day(first)
        also = who if no_customer(activity) else None
        if also is None and choices:
            also = replace(_attach(url, choices[0]), label="영업기회에 붙이기") if len(choices) == 1 else Action("영업기회에 붙이기", f"{url}#next-step", form="attach")
        note, tone = f"할 일이 {len(left)}건 남았어요." if len(left) > 1 else "", "warn" if late else ""
        if not mine:  # 아무도 맡지 않은 일: 끝내기보다 누가 할지가 먼저다
            take = Action("내 담당으로 받기", url, post="/follow-ups/bulk", fields=(("ids", str(first.id)), ("action", "mine"), ("unowned", "1")))
            return NextStep("tasks", task, "내 담당으로 받기", url, take, also, tone, note=note, when=" · ".join(filter(None, ("담당 없음", by))), task=first.id)
        return NextStep("tasks", task, "할 일 끝내기", url, finish(first), also, tone, note=note, when=by if late else " · ".join(filter(None, ("남은 할 일", by))), task=first.id)
    if no_customer(activity):
        return NextStep("customer", "어느 고객의 이야기인지 골라요.", "고객 고르기", url, who, note="고객 이야기가 아니면 그대로 두어도 돼요.")
    if theirs and not choices:
        task, by, _late = by_day(theirs[0])
        name = (theirs[0].owner or "").strip() or "다른 사람"
        return NextStep("tasks", task, "할 일 보기", url, None, finish(theirs[0], f"{name} 담당의 할 일이에요. 끝낸 것으로 표시할까요?"),
                        when=" · ".join(filter(None, (f"{name} 담당", by))), note=f"다른 할 일이 {len(theirs) - 1}건 더 있어요." if len(theirs) > 1 else "", task=theirs[0].id)
    if to := next(iter(linked), None):
        return NextStep("linked", "니즈가 영업기회에 이어졌어요." if activity.needs else "이 기록은 영업기회에 이어져 있어요.", "영업기회 보기", url, Action("영업기회 보기", f"/opportunities/{to.id}"))
    if len(choices) == 1:
        return NextStep("attach", Say(f"이 기록을 \"{choices[0].name}\"에 붙여요.", "영업기회에서 함께 보여요."), "영업기회에 붙이기", url, _attach(url, choices[0]))
    if choices:
        return NextStep("attach_pick", "이 기록을 어느 영업기회에 붙일까요?", "영업기회에 붙이기", url, Action("붙이기", f"{url}#next-step", form="attach"))
    return NextStep("done", Say("기록을 저장했어요.", "더 할 일은 없어요."), "기록함", url)


def _attach(url: str, to: Opportunity) -> Action:
    return Action("붙이기", url, post=f"{url}/attach", fields=(("opportunity_id", str(to.id)),))


def for_intake(db: Session, intake: Intake, archived: bool, can_transcribe: bool) -> NextStep | None:
    """올린 파일 묶음 하나 (주인에게만 보이는 화면). 저장한 뒤에는 새로 생긴 솔루션이나 저장한 기록으로 이어 주고, 뺀 것이 있으면 건수로 말한다 (2027-01-01)."""
    from app import intake as intake_lib

    url = f"/intake/{intake.id}"
    analyze, more = f"{url}/analyze", Action("+ 더 올리기", "/intake/new")
    if archived:
        if can_transcribe:
            return NextStep("transcribe", Say("이제 음성을 글로 바꿀 수 있어요.", "다시 정리해요."), "다시 정리", url, Action("다시 정리", url, post=analyze, ai=True))
        return NextStep("archived", Say("음성은 보관해 두었어요.", "글로 풀어서 올리면 정리해 드려요."), "글자로 풀어 올리기", url, Action("글자로 풀어 올리기", "/intake/new"))
    if intake.status == "uploaded":
        if intake.source == "cards":
            return NextStep("columns", "어느 열이 이름과 회사인지 골라요.", "열 고르기", url, Action("열 고르기", f"{url}#cards-map"))
        return NextStep("start", "올린 파일을 읽고 AI 초안을 만들어요.", "정리 시작", url, Action("정리 시작", url, post=analyze, ai=True))
    if intake.status == "failed" and (said := intake_lib.unreadable_advice(intake)):  # 읽을 수 없는 형식뿐이면 다시 정리해도 같다: 바꿔서 올리게 한다
        return NextStep("unreadable", Say("파일을 바꿔서 다시 올려요.", said), "다시 올리기", url, Action("다시 올리기", "/intake/new"), tone="warn")
    if intake.status == "failed":
        return NextStep("failed", Say("정리하지 못했어요.", "까닭을 보고 다시 해요."), "다시 정리", url, Action("다시 정리", f"{url}#retry"), tone="warn")
    if intake.status == "ready":
        return NextStep("ready", Say("AI 초안이 준비됐어요.", "확인하고 저장하면 등록돼요."), "AI 초안 확인", url, Action("AI 초안 확인", f"{url}#plan-cards"))
    if intake.status == "applied":
        left = intake_lib.left_out(intake)
        made = list(db.scalars(select(Solution).where(Solution.origin_type == ontology.ORIGIN_INTAKE, Solution.origin_id == intake.id, Solution.candidate_since.is_(None)).order_by(Solution.id)))
        if made:
            say = Say(f"솔루션 {len(made)}개를 등록했어요.", "하나를 열어 내용을 확인해요.") if len(made) > 1 else Say("솔루션을 등록했어요.", "열어서 내용을 확인해요.")
            return NextStep("made", say, "솔루션 보기", url, Action("등록한 솔루션 보기", f"/solutions/{made[0].id}"), more, note=left)
        saved = [e for e in intake.result or [] if e.get("id") is not None and e.get("type") in ontology.TYPES and ontology.TYPES[e["type"]].detail_url]
        if not saved:
            return NextStep("none", Say("저장한 기록이 없어요.", "파일은 그대로 있어요."), "더 올리기", url, more, note=left)
        count = intake_lib.saved_count(intake)
        say = "모두 저장했어요." if count is None else f"{count[0]}건을 저장했어요." if count[0] == count[1] else f"{count[1]}건 가운데 {count[0]}건을 저장했어요."
        if len(saved) == 1:
            return NextStep("done", Say(say, "열어서 이어 가요."), "기록 보기", url, Action("저장한 기록 보기", ontology.detail_url(saved[0]["type"], saved[0]["id"])), more, note=left)
        return NextStep("done", Say(say, "열어서 이어 가요."), "기록 보기", url, Action("저장한 기록 보기", f"{url}#saved"), more, note=left)
    if intake.status == "discarded":
        return NextStep("discarded", Say("버린 묶음이에요.", "파일은 그대로 있어요."), "버림", url, more)
    return None


PROJECT_OVER = {"완료": Say("끝난 프로젝트예요.", "더 할 일은 없어요."), "중단": Say("멈춘 프로젝트예요.", "다시 하려면 \"고치기\"에서 상태를 바꿔요.")}


def for_projects(db: Session, user: User, rows: Iterable[Project]) -> dict[int, NextStep]:
    """프로젝트: 이 프로젝트로 바꾼 수주의 마무리(결재일·계약서·금액)가 남았으면 그 일부터, 아니면 활동 기록.
    수주로 바꾸면 바로 이 화면이 열리므로 여기서 안내가 끊기지 않게 한다. 볼 수 없는 영업기회는 없는 것과 같다. 프로젝트에 이은 계약도 계약서로 본다."""
    rows = _seen(db, user, rows)
    ids = [p.id for p in rows]
    won = _seen(db, user, [o for chunk in _chunks(ids) for o in db.scalars(select(Opportunity).where(Opportunity.project_id.in_(chunk), Opportunity.stage == ontology.OPPORTUNITY_STAGE_WON))])
    tasks = _win_tasks_of(db, user, won, {p.id: p for p in rows})
    link = project_contracts.c
    pairs = [tuple(r) for chunk in _chunks(ids) for r in db.execute(select(link.business_id, link.contract_id).where(link.business_id.in_(chunk)))]
    seen = _by_ids(db, user, Contract, [c for _, c in pairs])
    signed = {pid for pid, cid in pairs if cid in seen}
    left: dict[int, tuple[WinTask, str]] = {}
    for o in won:
        rest = [t for t in tasks[o.id] if not t.done and not (t.code == "contract" and o.project_id in signed)]
        if rest:
            left.setdefault(o.project_id, (rest[0], _win_when(rest[0], len(tasks[o.id]) - len(rest), len(tasks[o.id]))))
    out = {}
    for p in rows:
        url, log = f"/projects/{p.id}", Action("활동 기록 쓰기", f"/activities/new?project_id={p.id}")
        if p.id in left:
            t, when = left[p.id]
            out[p.id] = NextStep("won_left", t.say, t.label, url, replace(t.action, form=""), log, when=when)
        elif p.status in PROJECT_OVER:  # 끝났거나 멈춘 것에 일을 더 시키지 않는다 (여섯 번째 채점 2027-01-01). 더 적을 것이 있으면 아래 활동 기록에서 쓴다
            out[p.id] = NextStep("closed", PROJECT_OVER[p.status], p.status, url, when=" · ".join(filter(None, (p.status, p.period))))
        else:
            out[p.id] = NextStep("log", "진행한 일을 적어요.", "활동 기록 쓰기", url, log, Action("제안 만들기", f"/proposals/new?customer_id={p.customer_id}&project_id={p.id}"), when=" · ".join(filter(None, (ontology.PROJECT_STATUSES.get(p.status or "", ""), p.period))))
    return out


# ---- 사업 흐름 ----

def _linked_ids(db: Session, table, src: str, dst: str, ids) -> set[int]:
    return {i for chunk in _chunks(ids) for i in db.scalars(select(table.c[dst]).where(table.c[src].in_(chunk)))}


def flow(db: Session, user: User, obj) -> list[FlowStep]:
    """`obj`(솔루션·제안·영업기회·계약·프로젝트)에서 저장된 연결로 닿는 기록을 단계마다 모은다. 볼 수 있는 기록만 거쳐 간다."""
    if not _seen(db, user, [obj]):
        return []
    here = FLOW_HERE[type(obj)]
    found: dict[str, dict[int, object]] = {key: {} for key in ("solution", "proposal", "opportunity", "contract", "project")}
    found[here][obj.id] = obj

    def add(key, rows):
        found[key].update({r.id: r for r in _seen(db, user, rows) if r.id not in found[key]})

    def find(key, ids):
        model = {"solution": Solution, "proposal": Proposal, "opportunity": Opportunity, "contract": Contract, "project": Project}[key]
        options = _LIGHT if model is Proposal else ()
        add(key, [r for chunk in _chunks(ids) for r in db.scalars(select(model).where(model.id.in_(chunk)).options(*options))])  # 리서치 자료는 솔루션이 아니라 빠진다 (`candidates`)

    # 먼저 영업기회와 제안을 찾는다: 나머지는 그 둘에서 이어진다
    if here == "solution":
        find("proposal", _linked_ids(db, proposal_solutions, "solution_id", "proposal_id", [obj.id]))
        find("opportunity", _linked_ids(db, opportunity_solutions, "solution_id", "opportunity_id", [obj.id]) | {p.opportunity_id for p in found["proposal"].values()})
    elif here == "proposal":
        find("opportunity", {obj.opportunity_id})
    elif here == "project":
        find("opportunity", db.scalars(select(Opportunity.id).where(Opportunity.project_id == obj.id)))
        find("proposal", db.scalars(select(Proposal.id).where(Proposal.project_id == obj.id)))
    elif here == "contract":
        find("opportunity", _linked_ids(db, opportunity_contracts, "contract_id", "opportunity_id", [obj.id]))
        find("project", _linked_ids(db, project_contracts, "contract_id", "business_id", [obj.id]))
    opps = found["opportunity"]
    if here not in ("proposal", "solution"):  # 제안·솔루션 화면에서 같은 영업기회의 다른 제안까지 넓히지 않는다
        for chunk in _chunks(opps):
            find("proposal", db.scalars(select(Proposal.id).where(Proposal.opportunity_id.in_(chunk))))
    if here != "project":
        find("project", {o.project_id for o in opps.values()} | ({obj.project_id} if here == "proposal" else set()))
    if here != "contract":
        find("contract", _linked_ids(db, opportunity_contracts, "opportunity_id", "contract_id", opps)
             | (_linked_ids(db, project_contracts, "business_id", "contract_id", [obj.id]) if here == "project" else set()))
    if here != "solution":  # 제안 화면은 그 제안의 솔루션만
        find("solution", _linked_ids(db, proposal_solutions, "proposal_id", "solution_id", found["proposal"])
             | (_linked_ids(db, opportunity_solutions, "opportunity_id", "solution_id", opps) if here != "proposal" else set()))
    return _flow_steps(found, here, proposal_titles(db, user, found["proposal"].values()))


def _flow_steps(found: dict, here: str, titles: dict[int, str]) -> list[FlowStep]:
    from app import ui

    today = date.today()
    at = [key for key, _ in FLOW].index(here)
    steps = []
    for n, (key, label) in enumerate(FLOW):
        note = ""
        if key == "won":
            rows = [o for o in found["opportunity"].values() if o.stage == ontology.OPPORTUNITY_STAGE_WON]
            if len(rows) == 1:
                note = f"{ui.short_date(rows[0].won_approved_on, today)} 확정" if rows[0].won_approved_on else "결재일 적기 전"
            items = tuple(FlowItem(o.name, f"/opportunities/{o.id}#win") for o in rows)
        else:
            items = tuple(FlowItem(titles[r.id] if key == "proposal" else r.name, ontology.detail_url(key, r.id)) for r in sorted(found[key].values(), key=lambda r: r.id))
        steps.append(FlowStep(key, label, key == here, abs(n - at) <= 1 or (at == 0 and n == 2) or (at == len(FLOW) - 1 and n == at - 2), items, note))
    return steps
