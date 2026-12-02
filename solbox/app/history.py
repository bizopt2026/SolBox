"""칸 이력 (2026-12-02): BM 의 구분·개발 단계·운영 상태, 솔루션의 발굴 단계, 고객 니즈의 상태·묶인 영업기회.

남기기는 `guards` 의 flush 처리기가 `stamp` 로 한 곳에서 한다 (화면 저장·단계 버튼·올리기·AI 반영 어디서 바뀌어도 남는다).
칸 목록·이름표·코드 이름은 `ontology.HISTORY_*`. 상세 화면 카드(`_workspace_changes.html`)는 `change_rows` 를 읽는다."""
from __future__ import annotations

from sqlalchemy import inspect as sa_inspect, select
from sqlalchemy.orm import Session

from app import ontology
from app.models import BM, BMChange, CustomerNeed, CustomerNeedChange, Opportunity, Solution, SolutionChange, User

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
