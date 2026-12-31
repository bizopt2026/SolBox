"""지난 수주·실패의 까닭을 다음 제안에 (2027-01-01): 같은 솔루션을 검토했던 영업기회가 왜 되고 왜 안 됐는지를 AI 에게 알려 준다.

- **정해진 사유 이름만** 넘긴다 (`ontology.close_reasons`). 사유 메모는 자유 글이라 고객 이름이나 금액이 섞일 수 있어 읽지 않는다.
  고객·영업기회 이름, 금액, 날짜, 건수도 넣지 않는다. 사유는 많이 나온 순서로만 적는다.
- **그 제안을 보는 사람이 모두 볼 수 있는 영업기회만** 본다: 팀이 정해지지 않은 것과 그 제안의 팀 것 (`scope`). 시킨 사람이 관리자여도 넓어지지 않는다.
- 제안 방향과 대화의 지시문에만 넣고, 고객에게 가는 구성안에는 넣지 않는다. 대화나 방향을 거쳐 온 말은 `mentions` 로 고객용 파일에서 뺀다.
"""
from __future__ import annotations

import re
from collections import Counter

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import ontology, visibility
from app.models import Opportunity, Proposal, opportunity_solutions

MAX_SOLUTIONS = 12  # 지시문에 적는 솔루션 수 (후보가 많아도 길이가 정해지게)
SKIP = ("other",)  # 기타: 배울 것이 없는 사유
STAGES = ontology.OPPORTUNITY_CLOSED_STAGES

_LOST = r"(?:실패|탈락)"
_MENTION = re.compile(rf"(?:지난|이전|앞선|과거|다른)\s*(?:고객|제안|영업|건)[^.\n]{{0,20}}{_LOST}|(?:수주|{_LOST})(?:의|한|했던)?\s*(?:까닭|사유)")


def scope(p: Proposal):
    """이 제안을 보는 사람이면 누구나 볼 수 있는 영업기회의 조건."""
    shared = visibility.belongs(Opportunity, None)
    return shared if p.team_id is None else or_(shared, visibility.belongs(Opportunity, p.team_id))


def reasons(db: Session, p: Proposal, solution_ids) -> dict[int, dict[str, list[str]]]:
    """솔루션마다 {"won": [사유 이름 …], "lost": […]} (많이 나온 순서). 이 제안이 위한 영업기회는 뺀다."""
    ids = list(dict.fromkeys(solution_ids))
    if not ids:
        return {}
    query = (
        select(opportunity_solutions.c.solution_id, Opportunity.stage, Opportunity.close_reason)
        .join(Opportunity, Opportunity.id == opportunity_solutions.c.opportunity_id)
        .where(opportunity_solutions.c.solution_id.in_(ids), Opportunity.stage.in_(STAGES), scope(p))
    )
    if p.opportunity_id is not None:
        query = query.where(Opportunity.id != p.opportunity_id)
    counts: dict[tuple[int, str], Counter] = {}
    for sid, stage, code in db.execute(query):
        if code in ontology.close_reasons(stage) and code not in SKIP:
            counts.setdefault((sid, stage), Counter())[code] += 1
    out: dict[int, dict[str, list[str]]] = {}
    for sid in ids:
        found = {}
        for stage in STAGES:
            names, seen = ontology.close_reasons(stage), counts.get((sid, stage), Counter())
            if seen:
                found[stage] = [names[c] for c in sorted(seen, key=lambda c: (-seen[c], list(names).index(c)))]
        if found:
            out[sid] = found
    return out


def prompt_section(db: Session, p: Proposal, solutions) -> str:
    """지시문의 "지난 결과" 구역. `solutions` 는 (번호, 이름) 의 차례. 적을 것이 없으면 빈 글이라 지시문이 길어지지 않는다."""
    names = dict(solutions)
    found = reasons(db, p, names)
    if not found:
        return ""
    lines = [
        "- id {}: {} · {}".format(sid, names[sid], " · ".join(f"{ontology.OPPORTUNITY_STAGES[stage]} 사유 {', '.join(words)}" for stage, words in by.items()))
        for sid, by in list(found.items())[:MAX_SOLUTIONS]
    ]
    return "\n".join([
        "## 같은 솔루션의 지난 결과", "",
        "우리가 이 솔루션을 냈을 때 고른 사유입니다(많이 나온 순서). 수주 사유는 살리고, 실패 사유는 이번에 미리 풀어 둘 점으로 삼으세요.",
        "우리끼리 보는 참고입니다. 지난 수주나 실패가 있었다는 말은 답의 어떤 글에도 쓰지 말고, 대신 이번에 확인할 점이나 갖출 조건으로 바꿔 적으세요.", "",
        *lines, "", ""])


def mentions(text: str) -> bool:
    """우리의 지난 수주·실패 이야기인가 (고객용 파일에서 뺀다: `deck.has_internal_mark`)."""
    return _MENTION.search(text) is not None
