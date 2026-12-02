"""칸 이력 (2026-12-02): BM 의 구분·개발 단계·운영 상태, 솔루션의 발굴 단계, 고객 니즈의 상태·묶인 영업기회.

남기기는 `guards` 의 flush 처리기가 `stamp` 로 한 곳에서 한다 (화면 저장·단계 버튼·올리기·AI 반영 어디서 바뀌어도 남는다).
칸 목록·이름표·코드 이름은 `ontology.HISTORY_*`. 상세 화면 카드(`_workspace_changes.html`)는 `change_rows` 를 읽는다."""
from __future__ import annotations

from sqlalchemy import inspect as sa_inspect, select
from sqlalchemy.orm import Session

from app import ontology
from app.models import BM, Base, BMChange, CustomerNeed, CustomerNeedChange, Opportunity, Solution, SolutionChange, TextChange, User

RECENT = 12  # 카드에 보이는 줄 수

# 대상 모델 -> (유형 코드, 이력 모델, 이력 모델에서 대상을 가리키는 관계 이름, 번호 열)
TARGETS = {
    BM: ("bm", BMChange, "bm", "bm_id"),
    Solution: ("solution", SolutionChange, "solution", "solution_id"),
    CustomerNeed: ("customer_need", CustomerNeedChange, "need", "need_id"),
}
# 만들 때 flush 전에 채워 두는 기본값 (이력에 처음 값이 남도록)
_DEFAULTS = {"bm": {"kind": ontology.BM_KIND_EXISTING}, "solution": {"stage": ontology.STAGE_DEFAULT}, "customer_need": {"status": "new"}}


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
        if new_row:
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


def change_rows(db: Session, obj, limit: int = RECENT) -> list[dict]:
    """최근 칸 이력 (최신이 위): [{"when", "field", "old", "new", "by", "source", "evidence"}]."""
    code, change_model, _rel, col = TARGETS[type(obj)]
    rows = db.scalars(select(change_model).where(getattr(change_model, col) == obj.id).order_by(change_model.id.desc()).limit(limit)).all()
    if not rows:
        return []
    uids = {r.changed_by_id for r in rows if r.changed_by_id}
    users = {u.id: (u.name or u.username) for u in db.scalars(select(User).where(User.id.in_(uids)))} if uids else {}
    oids = {int(v) for r in rows if r.field == "opportunity_id" for v in (r.old_value, r.new_value) if v.isdigit()}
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


_keep_old_values()

