"""연결 이력 (2026-12-02): N:M 연결(관계 정의의 저장이 연결 표 `link` 인 것 모두)을 누가 언제 잇고 풀었는지 `link_changes` 에 남긴다.

ORM 관계(secondary)의 바뀜만 본다. flush 뒤(`after_flush`)에는 양쪽 번호가 정해져 있고 바뀜 기록도 아직 남아 있으므로 거기서 모으고,
`after_flush_postexec` 에서 이력 줄을 세션에 더한다 (커밋이 한 번 더 flush 해 저장한다). 양방향 관계는 같은 연결이 두 번 보이므로 한 번만 남긴다.
남기지 않는 것: 기록을 지워서 함께 사라진 연결(기록 삭제 자체가 일어난 일), 코어 SQL 로 바꾼 연결.
합치기(`app/merge.py`)는 출처를 "merge" 로 달고, N:M 은 위 길로, 한쪽 키 칸(fk) 연결(담당자·솔루션·프로젝트 …)은 `note` 로 직접 남긴다.
화면은 `rows_for` (상세 화면 옆 칸의 "연결 이력")."""
from __future__ import annotations

from sqlalchemy import event, inspect as sa_inspect, or_, select
from sqlalchemy.orm import Session

from app import ontology
from app.models import Base, LinkChange, User

_PENDING = "_link_changes_pending"


def _table_relations() -> dict[str, str]:
    """연결 표 이름 -> 관계 키 (R4 …). 한 관계가 표 여럿에 걸치면 (R6) 표마다."""
    out = {}
    for r in ontology.RELATIONS:
        if r.storage == "link":
            for table in r.physical.split():
                out[table] = r.key
    return out


TABLE_RELATIONS = _table_relations()
RELATION_SOURCES = {r.key: r.source for r in ontology.RELATIONS if r.storage == "link"}


def _tracked_props(mapper) -> list:
    return [p for p in mapper.relationships if p.secondary is not None and p.secondary.name in TABLE_RELATIONS]


def _collect(session: Session) -> list[tuple]:
    seen: set[tuple] = set()
    out: list[tuple] = []
    deleted = set(map(id, session.deleted))
    for obj in [*session.new, *session.dirty]:
        if id(obj) in deleted:
            continue
        state = sa_inspect(obj)
        props = _tracked_props(state.mapper)
        if not props:  # 연결 표가 없는 모델 (설정·작업 줄 …)은 유형 코드도 없을 수 있다
            continue
        code = ontology.type_of(obj)
        for prop in props:
            hist = state.attrs[prop.key].history
            if not hist.has_changes():
                continue
            rel = TABLE_RELATIONS[prop.secondary.name]
            for action, items in (("added", hist.added), ("removed", hist.deleted)):
                for other in items:
                    if other is None or id(other) in deleted or getattr(other, "id", None) is None or obj.id is None:
                        continue
                    other_code = ontology.type_of(other)
                    if code in RELATION_SOURCES[rel]:
                        key = (rel, code, obj.id, other_code, other.id, action)
                    else:
                        key = (rel, other_code, other.id, code, obj.id, action)
                    if key not in seen:
                        seen.add(key)
                        out.append(key)
    return out


@event.listens_for(Session, "after_flush")
def _gather(session: Session, _ctx) -> None:
    found = _collect(session)
    if found:
        session.info.setdefault(_PENDING, []).extend(found)


@event.listens_for(Session, "after_flush_postexec")
def _write(session: Session, _ctx) -> None:
    pending = session.info.pop(_PENDING, None)
    if not pending:
        return
    from datetime import datetime

    now, uid, source = datetime.now(), session.info.get("user_id"), session.info.get("change_source", "")
    for rel, a_type, a_id, b_type, b_id, action in pending:
        session.add(LinkChange(relation=rel, a_type=a_type, a_id=a_id, b_type=b_type, b_id=b_id, action=action,
                               changed_at=now, changed_by_id=uid, source=source))


@event.listens_for(Session, "after_rollback")
def _drop(session: Session) -> None:
    session.info.pop(_PENDING, None)


def note(session: Session, rel: str, x, y, action: str) -> None:
    """키 칸(fk) 연결처럼 ORM 관계 바뀜으로 잡히지 않는 연결 한 줄을 바로 남긴다 (합치기). 양쪽 모두 번호가 있어야 한다.
    방향은 관계 정의의 출발 유형 쪽이 a."""
    from datetime import datetime

    sources = next(r.source for r in ontology.RELATIONS if r.key == rel)
    x_code, y_code = ontology.type_of(x), ontology.type_of(y)
    a, a_code, b, b_code = (x, x_code, y, y_code) if x_code in sources else (y, y_code, x, x_code)
    session.add(LinkChange(relation=rel, a_type=a_code, a_id=a.id, b_type=b_code, b_id=b.id, action=action, changed_at=datetime.now(),
                           changed_by_id=session.info.get("user_id"), source=session.info.get("change_source", "")))


def _model_of(code: str):
    return Base.registry._class_registry.get(ontology.TYPES[code].model_name)


def _name(code: str, o) -> str:
    """연결 이력 줄의 상대 이름 (연결된 것 카드와 같은 이름: 제안 건은 보이는 제목, 활동 기록·방향·과제는 제목)."""
    if code == "proposal":
        from app.proposals import display_title

        return display_title(o)
    return getattr(o, "name", None) or getattr(o, "title", None) or "(제목 없음)"


def rows_for(db: Session, obj, limit: int = ontology.LINK_HISTORY_RECENT) -> list[dict]:
    """이 기록이 낀 연결 이력 (최신이 위): [{"when", "action", "label", "other", "url", "by", "source"}]."""
    code = ontology.type_of(obj)
    rows = db.scalars(select(LinkChange).where(or_((LinkChange.a_type == code) & (LinkChange.a_id == obj.id),
                                                   (LinkChange.b_type == code) & (LinkChange.b_id == obj.id)))
                      .order_by(LinkChange.id.desc()).limit(limit)).all()
    if not rows:
        return []
    others: dict[str, set[int]] = {}
    for r in rows:
        t, i = (r.b_type, r.b_id) if (r.a_type, r.a_id) == (code, obj.id) else (r.a_type, r.a_id)
        others.setdefault(t, set()).add(i)
    names: dict[tuple[str, int], str] = {}
    for t, ids in others.items():
        model = _model_of(t)
        if model is None:
            continue
        for o in db.scalars(select(model).where(model.id.in_(ids))):
            names[(t, o.id)] = _name(t, o)
    uids = {r.changed_by_id for r in rows if r.changed_by_id}
    users = {u.id: (u.name or u.username) for u in db.scalars(select(User).where(User.id.in_(uids)))} if uids else {}
    out = []
    for r in rows:
        mine_a = (r.a_type, r.a_id) == (code, obj.id)
        t, i = (r.b_type, r.b_id) if mine_a else (r.a_type, r.a_id)
        name = names.get((t, i))
        label = ontology.TYPES[t].label
        out.append({"when": r.changed_at, "action": ontology.LINK_ACTIONS.get(r.action, r.action), "added": r.action == "added",
                    "label": label, "other": name or f"(지운 {label} {i})", "url": ontology.TYPES[t].url(i) if name and ontology.TYPES[t].detail_url else None,
                    "by": users.get(r.changed_by_id, ""), "source": r.source or ""})
    return out
