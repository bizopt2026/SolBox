"""지난 수주·실패의 사유를 다음 제안에 (2027-01-01, app/past_results.py): 정해진 사유 이름만, 그 제안을 보는 사람이 모두 볼 수 있는 영업기회에서만,
고객에게 가는 글에는 나오지 않게."""
import pytest

from app import deck, ontology, past_results
from app.ai.proposal_tasks import _outline_values, directions_prompt
from app.models import Customer, Opportunity, Solution
from tests.conftest import make_user, refining_proposal
from tests.test_team_visibility import _team

LOST, WON = ontology.OPPORTUNITY_LOST_REASONS, ontology.OPPORTUNITY_WON_REASONS


def _closed(db, sol, stage, reason, owner=None, **kw):
    c = Customer(name="비밀고객")
    db.add(c)
    db.flush()
    o = Opportunity(name="비밀건", customer_id=c.id, stage=stage, close_reason=reason, close_note="비밀고객은 3억5천을 원함 010-0000-0000", amount=350_000_000,
                    owner_user_id=owner.id if owner else None, solutions=[sol], **kw)
    db.add(o)
    db.commit()
    return o


def test_only_fixed_reason_names_reach_the_prompt(db, settings):
    p = refining_proposal(db, settings)
    s1, s2 = p.solutions
    before = len(directions_prompt(db, p))
    assert past_results.prompt_section(db, p, [(s1.id, s1.name)]) == ""
    for reason in ("no_budget", "price", "price", "other"):
        _closed(db, s1, "lost", reason)
    _closed(db, s1, "won", "tech")
    _closed(db, s2, "lost", "")  # 옛 기록: 사유가 없다
    _closed(db, s2, "lost", "아무 글")  # 목록에 없는 값은 버린다
    _closed(db, s2, "proposing", "price")
    prompt = directions_prompt(db, p)
    section = past_results.prompt_section(db, p, [(s.id, s.name) for s in (s1, s2)])
    assert section in prompt and len(prompt) - before == len(section)
    lines = [x for x in section.split("\n") if x.startswith("- ")]
    assert lines == [f"- id {s1.id}: {s1.name} · 수주 사유 {WON['tech']} · 실패 사유 {LOST['price']}, {LOST['no_budget']}"]
    for word in ("비밀", "3억", "350", "010", "아무 글", LOST["other"]):
        assert word not in section
    assert "쓰지 말고" in section


def test_this_opportunity_and_unknown_solutions_are_left_out(db, settings):
    p = refining_proposal(db, settings)
    own = _closed(db, p.solutions[0], "lost", "price")
    p.opportunity_id = own.id
    db.commit()
    assert past_results.reasons(db, p, [s.id for s in p.solutions]) == {} == past_results.reasons(db, p, [])


def test_only_what_every_reader_of_the_proposal_may_see(db, settings):
    a, b = _team(db, "A팀"), _team(db, "B팀")
    lee, park, boss, choi = (make_user(db, n, role="admin" if n == "boss" else "user") for n in ("lee", "park", "boss", "choi"))
    lee.team_id, park.team_id = a.id, b.id
    p = refining_proposal(db, settings)
    s = p.solutions[0]
    p.team_id, p.created_by_id = a.id, boss.id
    db.commit()
    _closed(db, s, "lost", "price", lee)
    _closed(db, s, "lost", "delayed", park)
    _closed(db, s, "won", "trust", choi)  # 팀 없는 사람의 건은 모두가 본다
    seen = past_results.reasons(db, p, [s.id])
    assert seen == {s.id: {"won": [WON["trust"]], "lost": [LOST["price"]]}}  # 관리자가 만든 제안이어도 B팀 것은 없다
    p.team_id = None  # 모두가 보는 제안: 모두가 보는 건만
    db.commit()
    assert past_results.reasons(db, p, [s.id]) == {s.id: {"won": [WON["trust"]]}}


def test_length_is_bounded(db, settings):
    p = refining_proposal(db, settings)
    sols = [Solution(name=f"솔루션 {i}") for i in range(40)]
    db.add_all(sols)
    db.commit()
    for s in sols:
        for stage, names in (("won", WON), ("lost", LOST)):
            for code in names:
                db.add(Opportunity(name="건", customer_id=p.customer_id, stage=stage, close_reason=code, solutions=[s]))
    db.commit()
    section = past_results.prompt_section(db, p, [(s.id, s.name) for s in sols])
    assert sum(x.startswith("- ") for x in section.split("\n")) == past_results.MAX_SOLUTIONS and len(section) < 2500


def test_outline_never_gets_past_results(db, settings):
    p = refining_proposal(db, settings)
    _closed(db, p.solutions[0], "lost", "competitor")
    assert LOST["competitor"] in directions_prompt(db, p)
    assert LOST["competitor"] not in "\n".join(str(v) for v in _outline_values(db, p, p.directions[0]).values())


@pytest.mark.parametrize("text", ["지난 제안은 가격 때문에 실패했습니다", "이전 고객에서 탈락한 까닭", "실패 사유: 가격", "수주 사유는 기술", "다른 고객 건의 실패를 넘어"])
def test_customer_file_drops_talk_of_past_results(text):
    slide = {"kind": "bullets", "title": "제안", "bullets": ["전력비 10% 절감", text], "icons": ["bolt", "shield"]}
    stats = {}
    out = deck._scrub_customer(slide, stats)
    assert out["bullets"] == ["전력비 10% 절감"] and stats["removed"] == 1


@pytest.mark.parametrize("text", ["지난 사업의 수주 실적 10건", "통신 실패가 줄어듭니다", "고장 원인을 가립니다", "다른 고객의 도입 사례", "지난해 같은 기간보다 20% 절감", "결제 실패 원인 분석"])
def test_customer_file_keeps_ordinary_words(text):
    assert not deck.has_internal_mark(text)
