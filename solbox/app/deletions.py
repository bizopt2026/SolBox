"""삭제 기록 (2026-12-02): 기록을 지우면 무엇을 누가 언제 지웠는지 `deletion_logs` 에 남긴다. 화면은 관리 › 삭제 기록 (`/admin/deletions`).

ORM 으로 지운 것만 본다 (`guards` 의 flush 처리기가 `record` 를 부른다). 다른 기록을 지울 때 ORM 이 함께 지운 것(솔루션의 자료 …)은
`with_parent` 에 그 기록을 적는다. DB 의 ON DELETE CASCADE 로만 사라지는 줄(이력·연결 표)은 남지 않는다. 되살리기는 하지 않는다."""
from __future__ import annotations

import json
from datetime import date, datetime

from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

from app import ontology
from app.models import DeletionLog


def record_name(code: str, obj) -> str:
    """기록의 보이는 이름 (연결된 것·연결 이력과 같은 이름)."""
    if code == "proposal":
        from app.proposals import display_title

        return display_title(obj)
    if code == "customer_need":
        return " ".join((obj.content or "").split())[:120]
    if code == "user":
        return obj.name or obj.username
    if code in ("solution_file", "workspace_file"):
        return obj.original_name or ""
    if code == "intake":
        return f"올리기 묶음 {obj.id}번"
    if code == "research_run":
        return f"리서치 실행 {obj.id}번"
    if code == "report":
        return f"업무 보고 {obj.id}번"
    return getattr(obj, "name", None) or getattr(obj, "title", None) or ""


def _value(v):
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, (dict, list)):
        text = json.dumps(v, ensure_ascii=False)
        return v if len(text) <= ontology.DELETION_TEXT_MAX else text[:ontology.DELETION_TEXT_MAX] + "…"
    text = str(v)
    return text if len(text) <= ontology.DELETION_TEXT_MAX else text[:ontology.DELETION_TEXT_MAX] + "…"


def snapshot(obj) -> dict:
    """칸 값 (비밀 칸은 빼고 긴 글은 자른다)."""
    out = {}
    for attr in sa_inspect(obj).mapper.column_attrs:
        if any(w in attr.key.lower() for w in ontology.DELETION_SECRET_WORDS):
            continue
        out[attr.key] = _value(getattr(obj, attr.key, None))
    return out


def _code_of_class(cls) -> str | None:
    return next((t.code for t in ontology.TYPES.values() if t.model_name == cls.__name__), None)


def _code(obj) -> str | None:
    try:
        code = ontology.type_of(obj)
    except TypeError:
        return None
    return code if code in ontology.DELETION_TRACKED else None


def record(session: Session, uid, now) -> None:
    """이번 flush 에서 지우는 기록마다 한 줄. 같이 지워지는 기록 중 하나가 다른 것의 부모이면 `with_parent` 를 단다."""
    gone = [(o, c) for o in list(session.deleted) if (c := _code(o)) is not None and getattr(o, "id", None) is not None]
    if not gone:
        return
    keys = {f"{c}:{o.id}" for o, c in gone}
    merged = session.info.get("merge_into")  # 합치기로 사라지는 기록: "customer:5" (app/merge.py 가 단다)
    for obj, code in gone:
        parent = ""
        for rel in sa_inspect(obj).mapper.relationships:  # 부모 쪽 키 칸(…_id)으로 본다: 관계를 읽어 두지 않았어도 된다
            if rel.direction.name != "MANYTOONE" or len(rel.local_columns) != 1:
                continue
            target = _code_of_class(rel.mapper.class_)
            col = next(iter(rel.local_columns))
            prop = sa_inspect(obj).mapper.get_property_by_column(col)
            fk = getattr(obj, prop.key, None)
            if target and fk is not None and f"{target}:{fk}" in keys:
                parent = f"{target}:{fk}"
                break
        if merged and merged.split(":")[0] == code and not parent:
            parent = f"merged:{merged}"
        session.add(DeletionLog(target_type=code, target_id=obj.id, name=record_name(code, obj)[:300], snapshot={} if getattr(obj, "from_team_chat", False) else snapshot(obj),  # 팀 대화에서 나온 일의 글은 관리자가 보는 삭제 기록에 남기지 않는다
                               
                                deleted_at=now, deleted_by_id=uid, with_parent=parent))
