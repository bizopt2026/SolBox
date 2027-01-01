"""누른 뒤의 알림을 그 기록의 값으로 말하기 (2027-01-01, 모양 규칙 7-9 다): 무엇이 됐는지 → 다음 할 일 → 되돌리기.
주소에는 지금처럼 알림 코드와 이번 저장의 이력 번호(`saved`)만 싣고(`notices.py`), 이름·날짜·금액은 상세 화면이 읽은 기록과 그 변경 이력에서 꺼낸다: 주소에 사용자가 쓴 글이 비치지 않는다.
되돌리기도 새 주소를 쓰지 않는다: 같은 저장 주소에 `undo=<이력 줄 번호>` 만 보내고, 서버가 그 이력의 옛 값으로 돌린다 (그 뒤 누가 바꿨으면 돌리지 않는다)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import history, money, notices, ontology, opportunities as opps
from app.korean import josa
from app.models import Opportunity, OpportunityFieldChange, OpportunityStageChange, User
from app.ui import first_line, short_date

NEXT_FIELDS = ("next_step", "next_step_due")
WIN_FIELDS = ("won_approved_on", "won_amount", "joint_win", "joint_with")
SAVED = "saved"  # 상세 주소의 질의: 이번 저장이 남긴 마지막 칸 이력 번호
JUST_NOW = timedelta(seconds=90)  # 알림이 말하는 저장 (알림 주소는 30초만 산다). 더 옛 저장을 방금 한 일로 말하지 않는다
TASK_SHOWN = 40  # 알림에 보이는 할 일의 글자 수
_DATES = ("next_step_due", "won_approved_on")


def _text(opp: Opportunity, field: str) -> str:
    """이력(`opportunity_field_changes`)과 같은 글로 쓴 지금 값."""
    value = getattr(opp, field)
    return "" if value is None else value.isoformat() if hasattr(value, "isoformat") else str(value)


def _value(field: str, raw: str):
    """이력의 글 → 저장할 값."""
    if field in _DATES:
        return date.fromisoformat(raw) if raw else None
    if field == "won_amount":
        return int(raw) if raw else None
    return raw == "True" if field == "joint_win" else raw


def last_save(opp: Opportunity, user: User, fields: tuple[str, ...]) -> list[OpportunityFieldChange]:
    """이 칸들을 마지막으로 바꾼 저장의 이력 줄들. 내가 사람 손으로 바꾼 것이고 지금 값이 그대로일 때만 (아니면 빈 목록: 되돌릴 수 없다)."""
    rows = [ch for ch in opp.field_changes if ch.field in fields]
    if not rows:
        return []
    last = max(rows, key=lambda ch: (ch.changed_at, ch.id))
    batch = [ch for ch in rows if ch.changed_at == last.changed_at]
    mine = last.changed_by_id == user.id and all(ch.source != "ai" and ch.new_value == _text(opp, ch.field) for ch in batch)
    return batch if mine else []


def newest(db: Session, opp: Opportunity) -> int:
    """지금까지의 마지막 칸 이력 번호 (저장하기 전에 적어 두고, 저장한 뒤 이보다 큰 것이 이번 저장의 이력이다)."""
    return db.scalar(select(func.max(OpportunityFieldChange.id)).where(OpportunityFieldChange.opportunity_id == opp.id)) or 0


def saved_url(db: Session, opp: Opportunity, user: User, before: int) -> str:
    """저장한 뒤 돌아갈 상세 주소. 이번 저장이 이력을 남겼으면 그 번호를 `saved` 로 싣는다: 알림은 이 번호의 저장만 말하고 되돌린다.
    바뀐 것이 없는 저장은 번호가 없다 (앞 저장을 이번 저장처럼 되돌리지 않게)."""
    mine = db.scalar(select(func.max(OpportunityFieldChange.id)).where(
        OpportunityFieldChange.opportunity_id == opp.id, OpportunityFieldChange.id > before, OpportunityFieldChange.changed_by_id == user.id,
        OpportunityFieldChange.field.in_(NEXT_FIELDS + WIN_FIELDS)))
    return f"/opportunities/{opp.id}" + (f"?{SAVED}={mine}" if mine else "")


def _this_save(opp: Opportunity, user: User, fields: tuple[str, ...], key: str) -> list[OpportunityFieldChange]:
    """주소의 번호(`key`)가 가리키는 저장의 이력 줄들. 번호를 그대로 믿지 않는다: 내가 방금 한 저장이고 아직 마지막일 때만."""
    batch = last_save(opp, user, fields)
    return batch if batch and undo_key(batch) == key and datetime.now() - batch[0].changed_at < JUST_NOW else []


def undo_key(batch: list[OpportunityFieldChange]) -> str:
    return str(max(ch.id for ch in batch)) if batch else ""


def undo(opp: Opportunity, user: User, fields: tuple[str, ...], key: str) -> bool:
    """`key` 가 가리키는 저장이 아직 마지막이면 그 칸들을 옛 값으로 돌린다. 커밋은 부르는 쪽. 이력에는 되돌린 줄이 남는다."""
    batch = last_save(opp, user, fields)
    if not batch or undo_key(batch) != key:
        return False
    put_back(opp, batch)
    return True


def put_back(opp: Opportunity, batch: list[OpportunityFieldChange]) -> None:
    for ch in batch:
        setattr(opp, ch.field, _value(ch.field, ch.old_value))
    if not opp.joint_win:  # 표시가 없으면 함께한 곳도 없다 (폼과 같은 규칙)
        opp.joint_with = ""


def saved_with_win(db: Session, opp: Opportunity, user: User) -> list[OpportunityFieldChange]:
    """방금 내가 수주로 바꾸면서 함께 적은 결재일·금액·공동 수주의 이력 줄들. 그 뒤 값이 달라졌으면 빈 목록 (그때는 단계도 되돌리지 않는다: `stage_kept`).
    수주를 되돌릴 때 이것도 전으로 돌린다: 남겨 두면 다음에 수주로 바꿀 때 지난번 금액이 확정 금액처럼 채워진다.
    실패로 바꾸면서 결재일을 비운 것도 같다: 되돌리면 비운 결재일이 돌아온다."""
    last = db.scalar(select(OpportunityStageChange).where(OpportunityStageChange.opportunity_id == opp.id).order_by(OpportunityStageChange.id.desc()).limit(1))
    if last is None or last.to_stage not in (ontology.OPPORTUNITY_STAGE_WON, ontology.OPPORTUNITY_STAGE_LOST) or last.changed_by_id != user.id:
        return []
    batch = [ch for ch in opp.field_changes if ch.field in WIN_FIELDS and ch.changed_at == last.changed_at]
    mine = all(ch.changed_by_id == user.id and ch.source != "ai" and ch.new_value == _text(opp, ch.field) for ch in batch)
    return batch if mine and not opps.edited_since_stage(db, opp) else []


def stage_kept(db: Session, opp: Opportunity, user: User) -> bool:
    """단계만 되돌아가고 함께 적은 값이 남거나, 그 뒤에 고친 글이 지워지는 되돌리기인가. 그러면 되돌리지 않고 알린다 (버튼도 내지 않는다)."""
    if opps.edited_since_stage(db, opp):
        return True
    last = db.scalar(select(OpportunityStageChange).where(OpportunityStageChange.opportunity_id == opp.id).order_by(OpportunityStageChange.id.desc()).limit(1))
    together = last is not None and last.to_stage in ontology.OPPORTUNITY_CLOSED_STAGES and any(ch.field in WIN_FIELDS and ch.changed_at == last.changed_at for ch in opp.field_changes)
    return together and not saved_with_win(db, opp, user)


def ask_undo_win(db: Session, opp: Opportunity, user: User, back_to: str, made: bool) -> str:
    """수주를 되돌리기 전의 물음 (모양 규칙 7-9 다의 9): 어디로 돌아가는지, 함께 적은 것과 함께 만든 프로젝트가 어떻게 되는지.
    전 값이 없던 칸은 지워지고, 있던 칸은 그 값으로 돌아간다고 나눠 말한다."""
    old = {ch.field: ch.old_value for ch in saved_with_win(db, opp, user)}
    names = [(field, name) for field, name in (("won_approved_on", "결재일"), ("won_amount", "금액"), ("joint_win", "공동 수주 표시"), ("joint_with", "함께한 곳")) if field in old]
    back = [name for field, name in names if _value(field, old[field])]
    gone = [name for field, name in names if not _value(field, old[field]) and not (field == "joint_with" and old.get("joint_win") == "False")]  # 표시가 지워지면 함께한 곳도 함께 지워진다
    parts = [f"{josa(ontology.OPPORTUNITY_STAGES[back_to], '으로/로')} 되돌릴까요?"]
    if gone:
        parts.append(f"방금 적은 {josa(', '.join(gone), '은/는')} " + ("지워지고" if back else "지워져요."))
    if back:
        parts.append(f"{josa(', '.join(back), '은/는')} 적기 전 값으로 돌아가요.")
    if made:
        parts.append("함께 만든 프로젝트는 남아요.")
    return " ".join(parts)


def ask_undo(db: Session, opp: Opportunity, user: User, back_to: str, made: bool = False) -> str:
    """단계를 되돌리기 전에 물을 글. 지워지는 것이 없는 단계는 묻지 않는다(빈 글)."""
    if opp.stage == ontology.OPPORTUNITY_STAGE_WON:
        return ask_undo_win(db, opp, user, back_to, made)
    return ask_undo_loss(db, opp, user, back_to) if opp.stage == ontology.OPPORTUNITY_STAGE_LOST else ""


def ask_undo_loss(db: Session, opp: Opportunity, user: User, back_to: str) -> str:
    """실패를 되돌리기 전의 물음: 방금 적은 까닭과 메모가 어떻게 되는지, 함께 비운 결재일이 돌아오는지."""
    wrote = josa("까닭과 메모" if opp.close_note else "까닭", "은/는")
    parts = [f"{josa(ontology.OPPORTUNITY_STAGES[back_to], '으로/로')} 되돌릴까요?",
             f"방금 적은 {wrote} " + ("적기 전 값으로 돌아가요." if opps.needs_reason(back_to) else "지워져요.")]
    if any(ch.field == "won_approved_on" and ch.old_value for ch in saved_with_win(db, opp, user)):
        parts.append("비운 결재일은 돌아와요.")
    return " ".join(parts)


def _next(opp: Opportunity, ns) -> str:
    """다음 할 일 한 문장: 화면의 지금 할 일과 같은 말. 없으면 빈 글."""
    if opp.next_step:
        task = first_line(opp.next_step, TASK_SHOWN)
        return f" 다음은 \"{task}\"이에요." if josa(task, "이/가").endswith("이") else f" 다음은 \"{task}\"예요."
    if opp.stage == "negotiating":
        return f" 결과가 나오면 {josa(ontology.OPPORTUNITY_STAGES[ontology.OPPORTUNITY_STAGE_WON], '으로/로')} 바꿔요."
    label = ns.primary.label if ns is not None and ns.primary is not None else ""
    return f" 다음은 {label}예요." if label.endswith("기") else ""


def _after_win(left) -> str:
    """수주로 바꾼 뒤의 둘째 말: 실적에 걸리는 결재일이 비었으면 그것부터, 계약서는 서두르지 않아도 된다고."""
    if left is None:
        return ""
    return " 계약서는 나중에 올려도 돼요." if left.code == "contract" else f" 다음은 {left.label}예요." if left.label.endswith("기") else ""


def _amount_waits(opp: Opportunity, left) -> str:
    """결재일을 비워 채워 둔 예상 금액을 저장하지 않았으면 그렇다고 (`opportunities.parse_win_date`)."""
    return " 수주 금액은 아직 비어 있고, 결재일을 적을 때 함께 저장해요." if left is not None and left.code == "date" and opp.won_amount is None and opp.amount is not None else ""


def _other_year(opp: Opportunity, today: date) -> str:
    """올해가 아닌 해에 결재한 수주면 어느 해 실적인지."""
    year = opp.won_approved_on.year if opp.won_approved_on else today.year
    return f" {year}년 실적이에요." if year != today.year else ""


def _win(opp: Opportunity) -> str:
    """결재일을 적은 뒤: 어느 해 실적에 얼마가 들어갔는지."""
    year = opp.won_approved_on.year
    if opp.won_amount is None:
        return f"결재일을 적었어요. 수주 금액을 적으면 {year}년 수주에 들어가요."
    return f"결재일을 적었어요. {year}년 수주에 {josa(money.format_amount(opp.won_amount), '이/가')} 들어갔어요."


def _moved_first(db: Session, user: User, last) -> str:
    """누른 것보다 먼저 단계를 바꾼 사람이 있으면 그 말, 내가 바꾼 것이면 빈 글 (표의 글 그대로)."""
    who = db.get(User, last.changed_by_id) if last is not None and last.changed_by_id and last.changed_by_id != user.id else None
    return f"{who.name or who.username} 님이 먼저 단계를 바꿨어요. 지금 내용을 보여 드려요." if who is not None else ""


def for_stage(request, db: Session, user: User, obj, names) -> dict:
    """솔루션과 신규 사업 상세의 단계 알림: {"flash", "stage_undo"} 가운데 있는 것만. 되돌리기는 내가 한 마지막 단계 변경일 때만 (`history.undo_from`)."""
    flash = notices.from_request(request) if request.method == "GET" else None
    if flash is None:
        return {}
    text = _moved_first(db, user, history.last_stage_change(db, obj)) if request.query_params.get(notices.PARAM, "") == "stage_moved" else ""
    back_to = request.query_params.get("prev", "")
    change = history.undo_from(db, obj, back_to, user.id) if back_to in names else None
    return {**({"flash": {**flash, "text": text}} if text else {}), **({"stage_undo": {"stage": back_to, "change": change}} if change is not None else {})}


def for_opportunity(request, db: Session, user: User, opp: Opportunity, ns, win_tasks: list, today: date) -> dict:
    """상세 화면의 알림을 이 영업기회의 값으로 다시 쓴다: {"flash", "undo"}. 알림이 없거나 더 말할 것이 없으면 빈 dict (표의 글 그대로).
    `said_undo` = {"action", "key"}: 되돌리기 폼이 보낼 주소와 값. `stage_undo` = {"stage", "change"}: 단계 되돌리기가 갈 단계와 그 단계 변경의 이력 번호."""
    flash = notices.from_request(request) if request.method == "GET" else None
    if flash is None:
        return {}
    code = request.query_params.get(notices.PARAM, "")
    kind, _, value = code.partition(".")
    text, tone, undoing = "", flash["tone"], None
    key = request.query_params.get(SAVED, "")
    if kind in ("opp_next_saved", "opp_next_done"):
        batch = _this_save(opp, user, NEXT_FIELDS, key)
        old = {ch.field: ch.old_value for ch in batch}
        if kind == "opp_next_done" and old.get("next_step"):
            quoted = f"\"{first_line(old['next_step'], TASK_SHOWN)}\""
            text = f"{josa(quoted, '을/를')} 끝냈어요." + (_next(opp, ns) or " 다음에 할 일을 적어요.")
        elif kind == "opp_next_saved" and batch and "next_step" not in old and opp.next_step_due:
            text = f"날짜를 {josa(short_date(opp.next_step_due, today), '으로/로')} 바꿨어요."
        elif kind == "opp_next_saved" and opp.next_step_due and opp.owner_user_id == user.id:
            text = f"할 일을 적었어요. {short_date(opp.next_step_due, today)}에 홈 맨 위에 보여요."
        undoing = ("next-step", batch)
    elif code in ("created.opportunity", "opp_from_proposal", "opp_from_outside"):
        text = flash["text"] + _next(opp, ns)
    elif (kind == "opportunity_stage" and value == ontology.OPPORTUNITY_STAGE_WON) or code == "won_converted" or kind == "opp_win" and value.partition("-")[0] in ("won", "project"):
        left = next((t for t in win_tasks if not t.done), None)
        made = code == "won_converted" or value.startswith("project")
        text = "수주를 축하해요!" + (" 프로젝트도 만들었어요." if made else "") + " 수주는 저장됐어요." + _other_year(opp, today) + _after_win(left) + _amount_waits(opp, left) + (notices.WIN_GUESS if value.endswith("-guess") else "")
    elif kind in ("opportunity_stage", "opportunity_stage_open") and opp.stage in ontology.OPPORTUNITY_OPEN_STAGES:
        text = flash["text"] + _next(opp, ns)
    elif kind in ("opp_win_saved", "opp_win"):
        batch = _this_save(opp, user, WIN_FIELDS, key)
        changed = {ch.field for ch in batch}
        tail = notices.WIN_GUESS if value.endswith("-guess") else ""
        if "won_approved_on" in changed and opp.won_approved_on:
            text = _win(opp) + tail
        elif "won_amount" in changed and opp.won_amount is not None:
            text = f"수주 금액을 {josa(money.format_amount(opp.won_amount), '으로/로')} 바꿨어요." + tail
        undoing = ("win-date", batch)
    elif code == "opp_undo_gone":  # 누가 그사이 고쳤는지
        last = max((ch for ch in opp.field_changes if ch.field in NEXT_FIELDS + WIN_FIELDS), key=lambda ch: (ch.changed_at, ch.id), default=None)
        who = db.get(User, last.changed_by_id) if last is not None and last.changed_by_id and last.changed_by_id != user.id else None
        text = f"그사이 {who.name or who.username} 님이 고쳐서 되돌릴 수 없어요. 아래 \"더 보기\"의 변경 이력을 봐 주세요." if who is not None else ""
    elif code == "stage_moved":
        last = max(opp.stage_changes, key=lambda ch: (ch.changed_at, ch.id), default=None)
        text = _moved_first(db, user, last)
    out: dict = {"flash": {**flash, "tone": tone, "text": text}} if text else {}
    back_to = request.query_params.get("prev", "")
    change = opps.undo_from(db, opp, back_to, user.id) if back_to in ontology.OPPORTUNITY_STAGES and back_to != opp.stage and not stage_kept(db, opp, user) else None
    if change is not None:
        out["stage_undo"] = {"stage": back_to, "change": change}
    if change is not None and (ask := ask_undo(db, opp, user, back_to, made=code == "won_converted" or value.startswith("project"))):
        out["undo_ask"] = ask
    if undoing and undoing[1]:
        out["said_undo"] = {"action": f"/opportunities/{opp.id}/{undoing[0]}", "key": undo_key(undoing[1])}
    return out
