"""지우기 전에 알려 주는 영향: "영업기회 2건, BM 1건, 활동 기록 3건과의 연결이 끊겨요. 제안 건 1건의 방향에 이 솔루션이 들어 있어요."

건수는 관계 엔진(`relations.link_counts`)으로 세고, 무엇을 셀지는 `ontology.DELETE_IMPACT` 한 곳이다. 지우는 규칙은 바꾸지 않는다 (알려 주기만 한다)."""
from __future__ import annotations

from sqlalchemy.orm import Session, object_session

from app import candidates, ontology, relations


def type_code(obj) -> str | None:
    return next((t.code for t in ontology.TYPES.values() if t.model_name == type(obj).__name__), None)


def counts_many(db: Session, code: str, ids) -> dict[int, dict[str, list[tuple[str, int]]]]:
    """번호마다 {"cut": [(이름, 건수)], "gone": [...], "inside": [(문장, 건수)]} (0건은 뺀다). 질의 수는 번호 수와 무관하다 (목록의 줄마다 쓴다)."""
    spec = ontology.DELETE_IMPACT.get(code, {})
    out: dict[int, dict[str, list]] = {i: {"cut": [], "gone": [], "inside": []} for i in ids}
    wanted = [(kind, label, key, to) for kind in ("cut", "gone") for label, key, to in spec.get(kind, ())]
    wanted += [("inside", template, key, "proposal") for key, template in spec.get("inside", ())]
    for kind, text, key, to in wanted:
        with candidates.included(db):  # 지울 때 끊기는 연결은 리서치 자료도 센다
            counts = relations.link_counts(db, code, list(out), key, to)
        for i, n in counts.items():
            out[i][kind].append((text, n))
    if code == "solution":  # 따라가지 않는 관계라 따로 센다 (볼 수 있는 영업기회만)
        from app import won_solutions

        for i, n in won_solutions.deal_counts(db, list(out)).items():
            out[i]["inside"].append(("영업기회 {n}건의 수주한 솔루션에서 빠져요.", n))
    return out


def _lines(code: str, c: dict[str, list[tuple[str, int]]]) -> list[str]:
    lines = []
    if c["cut"]:
        lines.append(", ".join(f"{label} {n}건" for label, n in c["cut"]) + "과의 연결이 끊겨요.")
    if c["gone"]:
        lines.append(", ".join(f"{label} {n}건" for label, n in c["gone"]) + "이 함께 지워져요.")
    lines += [template.format(n=n) for template, n in c["inside"]]
    lines = lines or ["연결된 다른 기록이 없어 다른 기록에는 영향이 없어요."]
    return [*lines, ontology.TEAM_CHAT_EFFECT] if code in ontology.TEAM_CHAT_TARGETS else lines  # 팀 대화는 세지 않고 늘 같은 글로 알린다


def sentences(db: Session, code: str, obj) -> list[str]:
    """영향 문장들 (없으면 연결된 기록이 없다는 한 줄)."""
    return _lines(code, counts_many(db, code, [obj.id])[obj.id])


def texts_many(db: Session, code: str, ids) -> dict[int, str]:
    """목록의 줄마다 붙는 되묻기 글: {번호: 영향 글}."""
    return {i: " ".join(_lines(code, c)) for i, c in counts_many(db, code, ids).items()}


def text_for(obj) -> str:
    """상세 화면의 삭제 버튼(스크립트가 있을 때 그 자리에서 묻는 글)에 붙이는 한 덩어리 글. 세션이 없는 객체면 빈 글."""
    db = object_session(obj)
    code = type_code(obj)
    if db is None or code is None or code not in ontology.DELETE_IMPACT:
        return ""
    return " ".join(sentences(db, code, obj))
