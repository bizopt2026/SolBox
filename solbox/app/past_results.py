"""지난 수주·실패의 까닭을 다음 제안에 (2027-01-01): 같은 솔루션을 검토했던 영업기회가 왜 되고 왜 안 됐는지를 AI 에게 알려 준다.

- **정해진 사유 이름만** 넘긴다 (`ontology.close_reasons`). 사유 메모는 자유 글이라 고객 이름이나 금액이 섞일 수 있어 읽지 않는다.
  고객·영업기회 이름, 금액, 날짜, 건수도 넣지 않는다. 사유는 많이 나온 순서로만 적는다.
- **그 제안을 보는 사람이 모두 볼 수 있는 영업기회만** 본다: 팀이 정해지지 않은 것과 그 제안의 팀 것 (`scope`). 시킨 사람이 관리자여도 넓어지지 않는다.
- **다시 제안하는 그 실패 건**도 본다: 이 제안이 이어진 영업기회가 실패였으면 (지금 실패이거나, 실패했다가 다시 연 것이면) 그 사유가 가장 먼저 풀 점이다.
  이 제안으로 수주한 결과는 스스로를 가리키므로 넣지 않는다.
- **실제로 낸 솔루션에만** 사유를 붙인다 (`sent_solutions.of`): 고른 방향이 있던 제안이 있으면 그 방향의 솔루션, 없으면 검토 솔루션. 버린 방향의 솔루션은 이기거나 진 적이 없다.
  수주한 건에서 사람이 수주한 솔루션을 직접 확인했으면 수주 사유는 그 솔루션에만 붙인다 (`won_solutions`). 실패한 건은 언제나 낸 솔루션이다: 수주한 것이 없다.
- 제안 방향과 대화의 지시문에만 넣고, 고객에게 가는 구성안에는 넣지 않는다. 대화나 방향을 거쳐 온 말은 `mentions` 로 고객용 파일에서 빼고, 애매한 말은 `maybe` 로 확인할 점에 적는다.
"""
from __future__ import annotations

import re
from collections import Counter

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import ontology, pipeline_stats, sent_solutions, visibility, won_solutions
from app.models import LinkChange, Opportunity, Proposal, opportunity_solutions, opportunity_won_solutions, proposal_solutions

MAX_SOLUTIONS = 12  # 지시문에 적는 솔루션 수 (후보가 많아도 길이가 정해지게)
SKIP = ("other",)  # 기타: 배울 것이 없는 사유
STAGES = ontology.OPPORTUNITY_CLOSED_STAGES
LOST = ontology.OPPORTUNITY_STAGE_LOST

# ---- 고객용 글에서 가려내기 (2027-01-01) ----
# "우리가 지난번에 왜 졌는지"를 말하는 꼴만 지운다(`mentions`). 영업 낱말과 "실패"가 한 문장에 우연히 있을 뿐이면 남기고, 애매하면 확인할 점으로 표시한다(`maybe`).
_PAST = r"(?:지난번|지난|이전|앞선|과거|직전|종전)"
_SALES = r"(?:제안|입찰|수주|공모|견적|영업(?!점|장|소|시간|일|이익|용|망))"
_WHY = r"(?:까닭|이유|원인|사유)"
_NOT = r"(?:지\s*(?:못\s?[했한]|않았|않은)|(?:을|를)?\s*못\s?[했한])"  # 하지 못했, 되지 않은, 를 못 했
_FELL = r"(?:실패(?:했|한|하였)|탈락(?:했|한|하였)|떨어[졌진]|밀[렸린]|밀려났|무산[됐된]|놓[쳤친])"
_LOST = rf"(?:{_FELL}|(?:실패|탈락)(?:의)?\s*{_WHY})"
_OURS = [re.compile(x) for x in (
    # 수주·실주는 파는 쪽의 말이다: 수주하지 못했, 수주에 실패한 원인, 수주 실패 사유, 수주 사유, 실주 사유
    rf"수주(?:{_NOT}|(?:하|되){_NOT}|(?:에|에서|를)?\s*{_LOST}|(?:의|한|했던)?\s*{_WHY})",
    rf"(?<![가-힣])실주(?:의|한|했던)?\s*{_WHY}|(?<![가-힣])실주(?:했|하였|한\s)",
    # 지난 제안은 (가격 때문에) 실패했: "실패" 바로 앞이 까닭이나 "은·는·에서"일 때만 (지난 제안 뒤에 통신이 실패했다는 말은 아니다)
    rf"{_PAST}(?:의|에|에는|에도)?\s*(?:[가-힣]+\s+){{0,2}}?{_SALES}(?:은|는|이|에서|에서는|에|의|도|건은|건이|건의|건)?\s*(?:[^\n]{{0,30}}(?:때문에|탓에|로|아|어|여|워|해|해서|서|끝내|결국|아쉽게|최종)\s*)?{_LOST}",
    rf"{_PAST}(?:의|에|에는|에도)?\s*(?:[가-힣]+\s+){{0,2}}?{_SALES}[^\n]{{0,30}}(?:경쟁(?:사|업체)(?:에|에게|한테)\s*(?:밀[렸린려]|졌|진\s|뺏|빼앗)|(?:선정|채택|낙찰|성사)되{_NOT})",
    rf"(?:{_PAST}|다른)\s*고객(?:사)?(?:\s*건(?:의|에서|은|이)?\s*(?:{_LOST}|실패|탈락)|에서\s*(?:{_FELL}))",
)]
_THEIRS = re.compile(r"귀사|귀\s?기관|고객사(?:가|의|는|에서)|발주처(?:가|의|는)")  # 고객이나 발주처의 일일 수 있다: 지우지 않고 표시한다
_UNSURE = [re.compile(x) for x in (
    rf"^\W*(?:실패|탈락)(?:의|한|했던)?\s*{_WHY}",  # 무엇의 실패인지 없는 말: 실패 사유, 실패 이유는 가격
    rf"{_SALES}[^\n]*{_LOST}|{_LOST}[^\n]*{_SALES}",
    rf"(?:제안|입찰|견적)[^\n]*(?:선정|채택|낙찰|성사)되{_NOT}|경쟁(?:사|업체)(?:에|에게|한테)\s*밀[렸린]",
    rf"(?:{_PAST}|다른)\s*고객(?:사)?의?\s*(?:실패|탈락)(?!율|률)",
)]
_SENTENCE = re.compile(r"(?<=[.!?。])\s+|[\n;]+")


def scope(p: Proposal, model=Opportunity):
    """이 제안을 보는 사람이면 누구나 볼 수 있는 영업기회(`model` 을 주면 그 기록)의 조건."""
    shared = visibility.belongs(model, None)
    return shared if p.team_id is None else or_(shared, visibility.belongs(model, p.team_id))


def _gone_scope(p: Proposal):
    """지운 제안에도 같은 조건: 지울 때 모두가 보던 것과 이 제안의 팀 것."""
    return lambda was: was.get("team_id") in (None, p.team_id)


def reasons(db: Session, p: Proposal, solution_ids) -> dict[int, dict[str, list[str]]]:
    """솔루션마다 {"won": [사유 이름 …], "lost": […]} (많이 나온 순서). 이 제안이 위한 영업기회는 실패였을 때만 넣는다."""
    ids = list(dict.fromkeys(solution_ids))
    if not ids:
        return {}
    link, part, past = opportunity_solutions.c, proposal_solutions.c, LinkChange
    seen = scope(p, Proposal)
    reviewed = select(link.opportunity_id).where(link.solution_id.in_(ids))
    # 닫은 뒤에 솔루션을 빼거나 제안을 지우고 푼 것도 그때의 답에 든다: 이력에서 이어진 적이 있는 것까지 읽고, 무엇을 냈는지는 아래에서 가린다
    was_reviewed = select(past.a_id).where(past.relation == "R28", past.b_type == "solution", past.b_id.in_(ids))
    had = select(past.a_id).where(past.relation == "R14", past.b_type == "solution", past.b_id.in_(ids))
    was_proposed = select(past.b_id).where(past.relation == "R29", past.a_type == "proposal", past.a_id.in_(had))
    proposed = select(Proposal.opportunity_id).join(part.proposal_id.table, part.proposal_id == Proposal.id).where(part.solution_id.in_(ids), Proposal.opportunity_id.is_not(None), seen)
    got = opportunity_won_solutions.c
    was_won = select(got.opportunity_id).where(got.solution_id.in_(ids))
    query = select(Opportunity.id, Opportunity.stage, Opportunity.close_reason).where(
        Opportunity.stage.in_(STAGES), scope(p), or_(*(Opportunity.id.in_(x) for x in (reviewed, proposed, was_reviewed, was_proposed, was_won))))
    if p.opportunity_id is not None:
        query = query.where(or_(Opportunity.id != p.opportunity_id, Opportunity.stage == LOST))
    closed = db.execute(query).all()
    stages = {o.id: o.stage for o in closed}
    at = sent_solutions.closed_at(db, stages)
    sent = sent_solutions.of(db, stages, seen, at, _gone_scope(p))
    talked = sent_solutions.reviewed(db, {oid: stage for oid, stage in stages.items() if oid not in sent}, at)
    sure = {oid: got for oid, (state, got) in won_solutions.recorded(db, stages, at).items() if state == won_solutions.PICKED}  # 수주한 건에만 있다
    counts: dict[tuple[int, str], Counter] = {}
    found = [(sid, o.stage, o.close_reason) for o in closed for sid in sure.get(o.id, sent.get(o.id, talked.get(o.id, ()))) if sid in ids]
    for sid, stage, code in [*found, *_reopened(db, p, ids)]:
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


def _reopened(db: Session, p: Proposal, ids: list[int]) -> list[tuple[int, str, str]]:
    """이 제안의 영업기회가 실패했다가 다시 열렸으면 (솔루션, 실패, 마지막 실패 사유). 단계를 되돌리면 사유 칸이 비워지므로 이력에서 읽는다.
    실패할 때 고른 방향이 있었으면 그 방향의 솔루션만, 없었으면 실패할 때의 검토 솔루션만 (뒤에 이은 솔루션이 실패한 것이 아니다)."""
    if p.opportunity_id is None:
        return []
    opp = db.scalar(select(Opportunity).where(Opportunity.id == p.opportunity_id, Opportunity.stage.not_in(STAGES), scope(p)))
    lost = [c for c in pipeline_stats.every_close(opp) if c.stage == LOST] if opp is not None else []
    if not lost or not (code := next((c for c, name in ontology.close_reasons(LOST).items() if name == lost[-1].reason), "")):
        return []
    again = min((c.changed_at for c in opp.stage_changes if c.changed_at > lost[-1].at), default=lost[-1].at + sent_solutions.SAME_SAVE)
    stages, at = {opp.id: LOST}, {opp.id: min(lost[-1].at, again - sent_solutions.SAME_SAVE)}  # 실패하자마자 다시 열었으면 다시 연 뒤에 이은 것이 섞이지 않게
    sent = sent_solutions.of(db, stages, scope(p, Proposal), at, _gone_scope(p)) or sent_solutions.reviewed(db, stages, at)
    return [(sid, LOST, code) for sid in ids if sid in sent.get(opp.id, ())]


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


def _sentences(text: str) -> list[str]:
    return [s for s in _SENTENCE.split(text or "") if s.strip()]


def mentions(text: str) -> bool:
    """우리의 지난 수주·실패를 말하는 글인가 (고객용 파일에서 뺀다: `deck.has_internal_mark`)."""
    return any(rx.search(s) for s in _sentences(text) if not _THEIRS.search(s) for rx in _OURS)


def maybe(text: str) -> bool:
    """지난 결과를 말하는 것일 수도 있는 글인가: 지우지 않고 그 장의 확인할 점에 적는다 (`proposals.flag_past_results`)."""
    return any(rx.search(s) for s in _sentences(text) for rx in (*_OURS, *_UNSURE))
