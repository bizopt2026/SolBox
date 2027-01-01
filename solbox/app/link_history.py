"""연결 이력 (2026-12-02): 기록끼리의 연결을 누가 언제 잇고 풀었는지 `link_changes` 에 남긴다.
- N:M 연결: 관계 정의의 저장이 연결 표(`link`)인 것 모두. ORM 관계(secondary)의 바뀜을 본다.
- 연결 표가 줄 객체(association object)인 N:M (R56 본부 영업기회 ↔ 솔루션 `DeptOppSolution`: 이유·만든 곳 칸이 있다):
  줄이 새로 생기면 이음, 지워지면 풂 (`ASSOC_COLUMNS`). 어느 쪽 기록을 지워서 함께 사라진 줄은 남기지 않는다.
- 단일 키 칸 연결: `ontology.LINK_HISTORY_FK` 의 관계 (담당자·솔루션의 파트너·프로젝트의 고객 …). 키 칸(…_id)의 바뀜을 본다
  (관계로 바꾸든 칸으로 바꾸든 flush 때 칸 값이 바뀐다). 이 칸들은 바꾸기 전에 옛 값을 읽어 둔다 (`_keep_old_values`).
 flush 뒤(`after_flush`)에는 양쪽 번호가 정해져 있고 바뀜 기록도 아직 남아 있으므로 거기서 모으고,
`after_flush_postexec` 에서 이력 줄을 세션에 더한다 (커밋이 한 번 더 flush 해 저장한다). 양방향 관계는 같은 연결이 두 번 보이므로 한 번만 남긴다.
남기지 않는 것: 기록을 지워서 함께 사라진 연결(기록 삭제 자체가 일어난 일), 코어 SQL 로 바꾼 연결.
합치기(`app/merge.py`)는 세션 출처를 "merge" 로 달아 두 길 모두 "합치기" 줄이 된다. 연결 상대를 지워 비워진 키 칸(ON DELETE SET NULL)도 남기지 않는다.
화면은 `rows_for` (상세 화면 옆 칸의 "연결 이력")."""
from __future__ import annotations

from sqlalchemy import event, inspect as sa_inspect, or_, select
from sqlalchemy.orm import Session

from app import candidates, ontology, visibility
from app.models import Base, LinkChange, User

_PENDING = "_link_changes_pending"


def _table_relations() -> dict[str, str]:
    """연결 표 이름 -> 관계 키 (R4 …). 한 관계가 표 여럿에 걸치면 (R6) 표마다."""
    out = {}
    for r in ontology.RELATIONS:
        if r.storage == "link" and r.key not in ontology.OWN_LINK_HISTORY:
            for table in r.physical.split():
                out[table] = r.key
    return out


TABLE_RELATIONS = _table_relations()
RELATION_SOURCES = {r.key: r.source for r in ontology.RELATIONS if r.storage in ("link", "fk")}


def _fk_columns() -> dict[str, list[tuple[str, str, str]]]:
    """표 이름 -> [(키 칸, 관계 키, 상대 유형)] (단일 키 칸 연결, ontology.LINK_HISTORY_FK)."""
    out: dict[str, list[tuple[str, str, str]]] = {}
    for r in ontology.RELATIONS:
        if r.key not in ontology.LINK_HISTORY_FK:
            continue
        table, col = r.physical.split()[0].split(".")
        holder = next(t.code for t in ontology.TYPES.values() if t.table == table)
        other = next(c for c in (*r.source, *r.target) if c != holder)
        out.setdefault(table, []).append((col, r.key, other))
    return out


FK_COLUMNS = _fk_columns()


def _assoc_columns() -> dict[str, list[tuple[str, str]]]:
    """줄 객체로 매핑된 연결 표 이름 -> [(키 칸, 그 칸이 가리키는 유형)] (R56 DeptOppSolution …). secondary 로 쓰는 표는 없다."""
    by_table = {t.table: t.code for t in ontology.TYPES.values() if t.table}
    out: dict[str, list[tuple[str, str]]] = {}
    for mapper in Base.registry.mappers:
        table = mapper.local_table
        if table.name not in TABLE_RELATIONS:
            continue
        out[table.name] = [(fk.parent.name, by_table[fk.column.table.name]) for fk in table.foreign_keys if fk.column.table.name in by_table]
    return out


ASSOC_COLUMNS = _assoc_columns()


def _keep_old_values() -> None:
    """추적하는 키 칸은 바꾸기 전에 옛 값을 읽어 둔다 (active_history): 읽지 않은 채 값만 바꿔도 "풂" 줄이 빠지지 않게."""
    for mapper in Base.registry.mappers:
        for col, _rel, _other in FK_COLUMNS.get(mapper.local_table.name, ()):
            attr = getattr(mapper.class_, mapper.get_property_by_column(mapper.local_table.c[col]).key)
            event.listen(attr, "set", _noop_set, active_history=True)


def _noop_set(target, value, oldvalue, initiator):
    return value


_keep_old_values()


def _tracked_props(mapper) -> list:
    return [p for p in mapper.relationships if p.secondary is not None and p.secondary.name in TABLE_RELATIONS]


def last_change(db: Session, relation: str, a_type: str, a_ids, b_type: str, b_id: int) -> dict[int, LinkChange]:
    """`b` 하나와 `a` 여럿 사이의 연결마다 마지막 이력 줄 {a 번호: 줄}: 지금 연결을 누가 이었는지 가릴 때 쓴다."""
    ids = list(a_ids)
    if not ids:
        return {}
    rows = db.scalars(select(LinkChange).where(LinkChange.relation == relation, LinkChange.a_type == a_type, LinkChange.a_id.in_(ids), LinkChange.b_type == b_type, LinkChange.b_id == b_id)
                      .order_by(LinkChange.id))
    return {r.a_id: r for r in rows}  # 뒤의 줄이 앞의 줄을 덮는다


def _collect(session: Session) -> list[tuple]:
    seen: set[tuple] = set()
    out: list[tuple] = []
    deleted = set(map(id, session.deleted))
    gone_keys: set[tuple[str, int]] = set()
    for o in session.deleted:
        try:
            gone_keys.add((ontology.type_of(o), o.id))
        except TypeError:
            pass

    def add(rel: str, code: str, oid: int, other_code: str, other_id: int, action: str) -> None:
        key = (rel, code, oid, other_code, other_id, action) if code in RELATION_SOURCES[rel] else (rel, other_code, other_id, code, oid, action)
        if key not in seen:
            seen.add(key)
            out.append(key)

    def add_row(row, action: str) -> None:  # 줄 객체 연결 표 (R56)
        table = sa_inspect(row).mapper.local_table.name
        cols = ASSOC_COLUMNS.get(table)
        if not cols or len(cols) != 2:
            return
        (col_a, code_a), (col_b, code_b) = cols
        ida, idb = getattr(row, col_a, None), getattr(row, col_b, None)
        if ida is None or idb is None or (action == "removed" and ((code_a, ida) in gone_keys or (code_b, idb) in gone_keys)):
            return
        add(TABLE_RELATIONS[table], code_a, ida, code_b, idb, action)

    for row in session.new:
        add_row(row, "added")
    for row in session.deleted:
        add_row(row, "removed")
    for obj in session.dirty:  # 목록에서 빼서 지워지는 줄(delete-orphan)은 session.deleted 에 아직 없다: 부모 쪽 관계의 바뀜으로 본다
        if id(obj) in deleted:
            continue
        state = sa_inspect(obj)
        for prop in state.mapper.relationships:
            if prop.mapper.local_table.name in ASSOC_COLUMNS:
                for row in state.attrs[prop.key].history.deleted:
                    if row is not None and row not in session.new:
                        add_row(row, "removed")

    for obj in [*session.new, *session.dirty]:
        if id(obj) in deleted or getattr(obj, "from_team_chat", False):  # 팀 대화에서 나온 일은 연결 이력에도 남기지 않는다 (다른 팀과 관리자가 보는 화면이다)
            continue
        state = sa_inspect(obj)
        fks = FK_COLUMNS.get(state.mapper.local_table.name, ())
        props = _tracked_props(state.mapper)
        if not props and not fks:  # 연결이 없는 모델 (설정·작업 줄 …)은 유형 코드도 없을 수 있다
            continue
        code = ontology.type_of(obj)
        for col, rel, other_code in fks:
            hist = state.attrs[state.mapper.get_property_by_column(state.mapper.local_table.c[col]).key].history
            if not hist.has_changes() or obj.id is None:
                continue
            old = next((v for v in hist.deleted if v is not None), None)
            new = next((v for v in hist.added if v is not None), None)
            if old == new:
                continue
            if old is not None and (other_code, old) not in gone_keys:
                add(rel, code, obj.id, other_code, old, "removed")
            if new is not None:
                add(rel, code, obj.id, other_code, new, "added")
        for prop in props:
            hist = state.attrs[prop.key].history
            if not hist.has_changes():
                continue
            rel = TABLE_RELATIONS[prop.secondary.name]
            for action, items in (("added", hist.added), ("removed", hist.deleted)):
                for other in items:
                    if other is None or id(other) in deleted or getattr(other, "from_team_chat", False) or getattr(other, "id", None) is None or obj.id is None:
                        continue
                    add(rel, code, obj.id, ontology.type_of(other), other.id, action)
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


def _model_of(code: str):
    return Base.registry._class_registry.get(ontology.TYPES[code].model_name)


NEED_NAME_CHARS = 60  # 연결 이력 줄에 보이는 니즈 글의 길이


def _name(code: str, o) -> str:
    """연결 이력 줄의 상대 이름 (연결된 것 카드와 같은 이름: 제안 건은 보이는 제목, 활동 기록·방향·과제는 제목, 니즈는 내용)."""
    if code == "proposal":
        from app.proposals import display_title

        return display_title(o)
    if code == "customer_need":  # 니즈는 이름이 없다: 연결된 것 카드처럼 내용으로 부른다
        text = " ".join(o.content.split())
        return text if len(text) <= NEED_NAME_CHARS else text[:NEED_NAME_CHARS - 1].rstrip() + "…"
    return getattr(o, "name", None) or getattr(o, "title", None) or "(제목 없음)"


def _others(rows, code: str, oid: int) -> dict[str, set[int]]:
    """이력 줄들의 상대: 유형 -> 번호."""
    out: dict[str, set[int]] = {}
    for r in rows:
        t, i = _other(r, code, oid)
        out.setdefault(t, set()).add(i)
    return out


def _other(r: LinkChange, code: str, oid: int) -> tuple[str, int]:
    return (r.b_type, r.b_id) if (r.a_type, r.a_id) == (code, oid) else (r.a_type, r.a_id)


def opportunity_rows(db: Session, code: str, oid: int) -> list[tuple[LinkChange, int]]:
    """이 기록을 영업기회와 잇거나 뺀 이력 줄 모두: [(줄, 영업기회 번호)]."""
    rows = db.scalars(select(LinkChange).where(or_((LinkChange.a_type == code) & (LinkChange.a_id == oid) & (LinkChange.b_type == "opportunity"),
                                                   (LinkChange.b_type == code) & (LinkChange.b_id == oid) & (LinkChange.a_type == "opportunity"))))
    return [(r, _other(r, code, oid)[1]) for r in rows]


def rows_for(db: Session, obj, limit: int = ontology.LINK_HISTORY_RECENT) -> list[dict]:
    """이 기록이 낀 연결 이력 (최신이 위): [{"when", "action", "label", "other", "url", "by", "source"}].
    상대를 볼 수 없는 줄은 통째로 뺀다 (`visibility.history_hidden`). `limit` 은 뺀 뒤에 센다."""
    code = ontology.type_of(obj)
    stmt = select(LinkChange).where(or_((LinkChange.a_type == code) & (LinkChange.a_id == obj.id),
                                        (LinkChange.b_type == code) & (LinkChange.b_id == obj.id))).order_by(LinkChange.id.desc())

    def shown(batch) -> list:
        hidden = {(t, i) for t, ids in _others(batch, code, obj.id).items() if (m := _model_of(t)) is not None for i in visibility.history_hidden(db, m, ids)}
        return [r for r in batch if _other(r, code, obj.id) not in hidden]

    rows = visibility.recent_shown(db, stmt, LinkChange, limit, shown)
    if not rows:
        return []
    others = _others(rows, code, obj.id)
    names: dict[tuple[str, int], str] = {}
    for t, ids in others.items():
        model = _model_of(t)
        if model is None:
            continue
        for o in db.scalars(select(model).where(model.id.in_(ids)).execution_options(**candidates.WITH)):
            names[(t, o.id)] = _name(t, o)
    uids = {r.changed_by_id for r in rows if r.changed_by_id}
    users = {u.id: (u.name or u.username) for u in db.scalars(select(User).where(User.id.in_(uids)))} if uids else {}
    out = []
    for r in rows:
        t, i = _other(r, code, obj.id)
        name = names.get((t, i))
        label = ontology.TYPES[t].label
        out.append({"when": r.changed_at, "action": ontology.LINK_ACTIONS.get(r.action, r.action), "added": r.action == "added",
                    "label": label, "other": name or f"(지운 {label} {i})", "url": ontology.TYPES[t].url(i) if name and ontology.TYPES[t].detail_url else None,
                    "by": users.get(r.changed_by_id, ""), "source": r.source or ""})
    return out
