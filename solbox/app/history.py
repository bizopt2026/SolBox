"""칸 이력 (2026-12-02): BM 의 구분·개발 단계·운영 상태, 솔루션의 발굴 단계·분야, 고객 니즈의 상태·묶인 영업기회.

남기기는 `guards` 의 flush 처리기가 `stamp` 로 한 곳에서 한다 (화면 저장·단계 버튼·올리기·AI 반영 어디서 바뀌어도 남는다).
칸 목록·이름표·코드 이름은 `ontology.HISTORY_*`. 상세 화면 카드(`_workspace_changes.html`)는 `change_rows` 를 읽는다."""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import inspect as sa_inspect, select
from sqlalchemy.orm import Session

from app import ontology, visibility
from app.models import Activity, BM, Base, BMChange, CustomerNeed, CustomerNeedChange, Opportunity, Solution, SolutionChange, SolutionField, TextChange, User

RECENT = 12  # 카드에 보이는 줄 수

# 대상 모델 -> (유형 코드, 이력 모델, 이력 모델에서 대상을 가리키는 관계 이름, 번호 열)
TARGETS = {
    BM: ("bm", BMChange, "bm", "bm_id"),
    Solution: ("solution", SolutionChange, "solution", "solution_id"),
    CustomerNeed: ("customer_need", CustomerNeedChange, "need", "need_id"),
}
# 만들 때 flush 전에 채워 두는 기본값 (이력에 처음 값이 남도록)
_DEFAULTS = {"bm": {"kind": ontology.BM_KIND_EXISTING}, "solution": {"stage": ontology.STAGE_DEFAULT}, "customer_need": {"status": "new"}}


def _field_name(session: Session, field_id) -> str:
    """분야 이력은 번호가 아니라 그때의 이름을 적는다: 나중에 분야 이름이 바뀌거나 지워져도 줄이 그대로 읽힌다."""
    with session.no_autoflush:
        found = session.get(SolutionField, field_id) if field_id else None
    return found.name if found is not None else ontology.SOLUTION_FIELD_NONE


def _text(value) -> str:
    from app.guards import history_text

    return history_text(value)


def stamp(session: Session, obj, uid, now) -> None:
    """추적 칸이 바뀌었으면 한 칸에 한 줄씩 남긴다. 만들 때는 값이 있는 칸만. 글로 바꿔 같으면 남기지 않는다."""
    code, change_model, rel, _col = TARGETS[type(obj)]
    new_row = obj in session.new
    if new_row:
        for field_name, value in _DEFAULTS[code].items():
            if getattr(obj, field_name) is None:
                setattr(obj, field_name, value)
    state = sa_inspect(obj)
    source = session.info.get("change_source", "")
    for field_name in ontology.HISTORY_FIELDS[code]:
        if field_name == "field_id":  # 솔루션 분야 (2026-12-31): 만들 때는 남기지 않는다 (처음 값은 바꾼 것이 아니다)
            hist = state.attrs.field_id.history
            if new_row or not hist.has_changes():
                continue
            old, new = _field_name(session, hist.deleted[0] if hist.deleted else None), _field_name(session, obj.field_id)
        elif new_row:
            old, new = "", _text(getattr(obj, field_name))
        else:
            hist = state.attrs[field_name].history
            if not hist.has_changes():
                continue
            old = _text(hist.deleted[0]) if hist.deleted else ""
            new = _text(hist.added[0]) if hist.added else ""
        if old != new:
            session.add(change_model(**{rel: obj}, field=field_name, old_value=old, new_value=new, changed_at=now, changed_by_id=uid, source=source))


def _value(db: Session, code: str, field: str, value: str, opps: dict) -> str:
    if not value:
        return ""
    if field == "opportunity_id" and value.isdigit():
        return opps.get(int(value)) or f"(지운 영업기회 {value})"
    return ontology.HISTORY_CODES.get(code, {}).get(field, {}).get(value, value)


SAME_SAVE = timedelta(seconds=1)  # 한 번의 저장이 나눠 써질 수 있어 같은 사람이 이 안에 남긴 줄은 한 저장으로 본다


def _linked(r) -> set[int]:
    return {int(v) for v in (r.old_value, r.new_value) if v.isdigit()} if r.field == "opportunity_id" else set()


def _hidden_link_saves(db: Session, activity: Activity) -> list[tuple]:
    """활동 기록을 볼 수 없는 영업기회에 잇거나 뺀 저장들: 이 기록의 연결 이력과 이 기록의 니즈 이력 (니즈가 바뀌면 활동 기록의 고친 표시도 오른다: `guards`)."""
    from app import link_history

    rows = link_history.opportunity_rows(db, "activity", activity.id)
    hidden = visibility.history_hidden(db, Opportunity, {i for _r, i in rows})
    return [(r.changed_at, r.changed_by_id) for r, i in rows if i in hidden] + [s for n in activity.needs for s in _hidden_saves(db, n)]


def _hidden_saves(db: Session, obj) -> list[tuple]:
    """볼 수 없는 영업기회로 묶거나 뺀 저장들: [(바꾼 때, 바꾼 사람)]. 영업기회 칸이 없는 유형은 빈 목록."""
    if isinstance(obj, Activity):
        return _hidden_link_saves(db, obj)
    code, change_model, _rel, col = TARGETS[type(obj)]
    if "opportunity_id" not in ontology.HISTORY_FIELDS[code]:
        return []
    rows = db.scalars(select(change_model).where(getattr(change_model, col) == obj.id, change_model.field == "opportunity_id")).all()
    hidden = visibility.history_hidden(db, Opportunity, {i for r in rows for i in _linked(r)})
    return [(r.changed_at, r.changed_by_id) for r in rows if _linked(r) & hidden]


def _in_saves(saves, when, by) -> bool:
    return any(by == who and abs(when - at) <= SAME_SAVE for at, who in saves)


def last_save_hidden(db: Session, obj) -> bool:
    """마지막 고침이 이력에서 뺀 저장인가: 그러면 기록 정보의 "고친 사람"과 "고친 날"을 비운다 (`ui.stamp_info`)."""
    return obj.updated_at is not None and _in_saves(_hidden_saves(db, obj), obj.updated_at, obj.updated_by_id)


def change_rows(db: Session, obj, limit: int = RECENT) -> list[dict]:
    """최근 칸 이력 (최신이 위): [{"when", "field", "old", "new", "by", "source", "evidence"}].
    볼 수 없는 영업기회로 묶거나 뺀 저장은 함께 바뀐 줄까지 통째로 뺀다 (`visibility.history_hidden`). `limit` 은 뺀 뒤에 센다."""
    code, change_model, _rel, col = TARGETS[type(obj)]
    saves = _hidden_saves(db, obj)

    def shown(batch) -> list:
        return [r for r in batch if not _in_saves(saves, r.changed_at, r.changed_by_id)]

    rows = visibility.recent_shown(db, select(change_model).where(getattr(change_model, col) == obj.id).order_by(change_model.id.desc()), change_model, limit, shown)
    if not rows:
        return []
    uids = {r.changed_by_id for r in rows if r.changed_by_id}
    users = {u.id: (u.name or u.username) for u in db.scalars(select(User).where(User.id.in_(uids)))} if uids else {}
    oids = {i for r in rows for i in _linked(r)}
    opps = {o.id: o.name for o in db.scalars(select(Opportunity).where(Opportunity.id.in_(oids)))} if oids else {}
    labels = ontology.HISTORY_LABELS[code]
    return [{"when": r.changed_at, "field": labels.get(r.field, r.field), "old": _value(db, code, r.field, r.old_value, opps),
             "new": _value(db, code, r.field, r.new_value, opps), "by": users.get(r.changed_by_id, ""), "source": r.source or "", "evidence": ""}
            for r in rows]


# ---- 글 이력 (2026-12-02): 자유 글 칸의 옛 글·새 글 (ontology.TEXT_HISTORY_FIELDS, 표 text_changes) ----

_TEXT_MODELS = {ontology.TYPES[c].model_name: c for c in ontology.TEXT_HISTORY_FIELDS}


def _cut(text: str) -> str:
    return text if len(text) <= ontology.TEXT_HISTORY_MAX else text[:ontology.TEXT_HISTORY_MAX] + "…(줄임)"


def stamp_text(session: Session, uid, now) -> None:
    """고친 기록(만든 것·지우는 것은 빼고)의 글 칸이 바뀌었으면 칸마다 한 줄. 앞뒤 공백만 다르면 남기지 않는다."""
    source = session.info.get("change_source", "")
    deleted = set(map(id, session.deleted))
    for obj in list(session.dirty):
        code = _TEXT_MODELS.get(type(obj).__name__)
        if code is None or id(obj) in deleted or obj.id is None:
            continue
        state = sa_inspect(obj)
        for field_name in ontology.TEXT_HISTORY_FIELDS[code]:
            hist = state.attrs[field_name].history
            if not hist.has_changes():
                continue
            old = _text(hist.deleted[0]) if hist.deleted else ""
            new = _text(hist.added[0]) if hist.added else ""
            if old.strip() == new.strip():
                continue
            session.add(TextChange(target_type=code, target_id=obj.id, field=field_name, old_value=_cut(old), new_value=_cut(new),
                                   changed_at=now, changed_by_id=uid, source=source))


def differs(rows) -> bool:
    """이 이력 줄들(칸 이력이나 글 이력, 한 기록의 것)을 거친 뒤 값이 처음과 다른 칸이 있나. 고쳤다가 도로 돌려놓은 칸은 바뀐 것으로 보지 않는다. 길어서 줄인 글은 견줄 수 없으므로 바뀐 것으로 본다."""
    first, last = {}, {}
    for ch in sorted(rows, key=lambda ch: (ch.changed_at, ch.id)):
        first.setdefault(ch.field, ch.old_value or "")
        last[ch.field] = ch.new_value or ""
    return any(first[f] != last[f] or first[f].endswith("…(줄임)") for f in last)


def text_label(code: str, field: str) -> str:
    return ontology.TEXT_HISTORY_EXTRA_LABELS.get((code, field)) or ontology.TYPES[code].props.get(field, field)


def text_rows(db: Session, obj, limit: int = ontology.TEXT_HISTORY_RECENT) -> list[dict]:
    """이 기록의 글 이력 (최신이 위): [{"when", "field", "old", "new", "by", "source"}]. 글 이력이 없는 유형은 빈 목록."""
    code = _TEXT_MODELS.get(type(obj).__name__)
    if code is None or obj.id is None:
        return []
    rows = db.scalars(select(TextChange).where(TextChange.target_type == code, TextChange.target_id == obj.id)
                      .order_by(TextChange.id.desc()).limit(limit)).all()
    uids = {r.changed_by_id for r in rows if r.changed_by_id}
    users = {u.id: (u.name or u.username) for u in db.scalars(select(User).where(User.id.in_(uids)))} if uids else {}
    return [{"when": r.changed_at, "field": text_label(code, r.field), "old": r.old_value, "new": r.new_value,
             "by": users.get(r.changed_by_id, ""), "source": r.source or ""} for r in rows]


def _noop_set(target, value, oldvalue, initiator):
    return value


def _keep_old_values() -> None:
    """칸 이력·글 이력 칸은 바꾸기 전에 옛 값을 읽어 둔다 (active_history): 읽지 않은 채 값만 바꿔도 옛 글을 잃지 않게."""
    from sqlalchemy import event

    for mapper in Base.registry.mappers:
        code = _TEXT_MODELS.get(mapper.class_.__name__)
        if code is None:
            continue
        for field_name in ontology.TEXT_HISTORY_FIELDS[code]:
            event.listen(getattr(mapper.class_, field_name), "set", _noop_set, active_history=True)
    event.listen(Solution.field_id, "set", _noop_set, active_history=True)


_keep_old_values()



# ---- 되돌리기 (6차 F5): 방금 한 단계·분야 변경을 "또 하나의 변경"이 아니라 취소로 ----
# 이력의 왕복 두 줄만 지운다. 고친 때·고친 사람(`updated_at`·`updated_by_id`)은 되돌린 때와 사람 그대로 둔다:
# 고침 표시(`guards.rev_of`)가 고친 때로 만들어지므로 옛 값으로 돌리면 안 된다 (2026-12-31).

UNDO_WINDOW_MINUTES = 10  # 이 안의 같은 사람의 왕복만 지운다 (알림 옆 "되돌리기"는 바로 누르는 것)


def _drop_pair(db: Session, rows, old_of, new_of, user_id) -> bool:
    """rows = 최신 두 줄. 마지막 줄이 바로 앞 줄을 정확히 거꾸로 했고 둘 다 같은 사람이 짧은 시간 안에 했으면 둘 다 지운다."""
    if len(rows) < 2:
        return False
    last, before = rows
    if (old_of(last), new_of(last)) != (new_of(before), old_of(before)) or not old_of(before):
        return False
    if last.changed_by_id != user_id or before.changed_by_id != user_id:
        return False
    if last.changed_at - before.changed_at > timedelta(minutes=UNDO_WINDOW_MINUTES):
        return False
    db.delete(last)
    db.delete(before)
    return True


def _field_round_trip(db: Session, obj, field: str, user_id) -> bool:
    return _drop_pair(db, _last_changes(db, obj, field, 2), lambda r: r.old_value, lambda r: r.new_value, user_id)


def cancel_field_round_trip(db: Session, solution: Solution, user_id) -> bool:
    """한눈판의 되돌리기로 분야가 돌아왔으면 그 왕복 두 줄을 지운다 (단계와 같은 규칙). 커밋은 부르는 쪽."""
    return _field_round_trip(db, solution, "field_id", user_id)


STAGE_FIELDS = {BM: "dev_stage", Solution: "stage"}  # 단계 버튼과 되돌리기가 바꾸는 칸 (영업기회는 단계 이력 표가 따로다: `opportunities.undo_from`)


def _last_changes(db: Session, obj, field: str, limit: int) -> list:
    """이 기록의 칸 하나가 바뀐 이력, 최신부터."""
    _, model, _, key = TARGETS[type(obj)]
    return list(db.scalars(select(model).where(getattr(model, key) == obj.id, model.field == field).order_by(model.id.desc()).limit(limit)))


def last_stage_change(db: Session, obj):
    return next(iter(_last_changes(db, obj, STAGE_FIELDS[type(obj)], 1)), None)


def undo_from(db: Session, obj, prev: str, user_id) -> int | None:
    """솔루션과 신규 사업의 단계 되돌리기를 낼 수 있으면 그 이력 번호, 아니면 None (영업기회와 같은 규칙):
    마지막 단계 변경이 내가 `prev` 에서 지금 단계로 옮긴 것일 때만. 화면은 이 번호를 `change` 로 보낸다."""
    last, now = last_stage_change(db, obj), getattr(obj, STAGE_FIELDS[type(obj)])
    return last.id if last is not None and user_id is not None and (last.old_value, last.new_value, last.changed_by_id) == (prev, now, user_id) else None


def undo_moved(db: Session, obj, stage: str, undo: str, change: str, user_id) -> bool:
    """누른 되돌리기가 이제 맞지 않나: 내가 본 그 단계 변경이 마지막이 아니거나 내가 한 것이 아니면 참이고, 부르는 쪽은 바꾸지 않고 `stage_moved` 로 알린다."""
    if not undo or getattr(obj, STAGE_FIELDS[type(obj)]) == stage:
        return False
    mine = undo_from(db, obj, stage, user_id)
    if mine is not None and change in ("", str(mine)):
        return False
    db.rollback()
    return True


def cancel_stage_round_trip(db: Session, obj, user_id) -> bool:
    """되돌리기로 단계가 처음 값으로 돌아왔으면 그 왕복 두 줄을 이력에서 지운다 (솔루션 준비 단계·신규 사업 단계·영업기회 단계).
    영업기회는 "이번 주 움직임"(`opportunities.week_moves`)이 이 표를 세므로 왕복이 +1 −1 로 남지 않는다. 커밋은 부르는 쪽."""
    from app.models import OpportunityStageChange

    if isinstance(obj, Opportunity):
        rows = db.scalars(select(OpportunityStageChange).where(OpportunityStageChange.opportunity_id == obj.id)
                          .order_by(OpportunityStageChange.id.desc()).limit(2)).all()
        return _drop_pair(db, rows, lambda r: r.from_stage, lambda r: r.to_stage, user_id)
    if type(obj) in STAGE_FIELDS:
        return _field_round_trip(db, obj, STAGE_FIELDS[type(obj)], user_id)
    return False
