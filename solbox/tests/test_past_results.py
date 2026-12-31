"""지난 수주·실패의 사유를 다음 제안에 (2027-01-01, app/past_results.py): 정해진 사유 이름만, 그 제안을 보는 사람이 모두 볼 수 있는 영업기회에서만,
고객에게 가는 글에는 나오지 않게."""
import pytest

from app import deck, ontology, past_results, proposals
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


def test_this_opportunity_counts_only_when_it_failed(db, settings):
    p = refining_proposal(db, settings)
    own = _closed(db, p.solutions[0], "lost", "price")
    p.opportunity_id = own.id
    db.commit()
    # 다시 제안하는 그 실패 건의 사유는 넣고 (2027-01-01 두 번째 채점), 이 제안으로 수주한 결과는 넣지 않는다
    assert past_results.reasons(db, p, [s.id for s in p.solutions]) == {p.solutions[0].id: {"lost": [LOST["price"]]}} and past_results.reasons(db, p, []) == {}
    own.stage = "won"
    db.commit()
    assert past_results.reasons(db, p, [s.id for s in p.solutions]) == {}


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


TELLS = [  # 우리의 지난 결과를 말하는 글: 고객용 파일에서 뺀다
    "지난번에는 가격 때문에 수주하지 못했습니다", "실주 사유: 가격", "수주에 실패한 원인", "이전 제안은 경쟁사에 밀렸습니다", "지난 제안은 가격 때문에 실패했습니다",
    "이전 고객에서 탈락한 까닭", "수주 사유는 기술", "다른 고객 건의 실패를 넘어", "지난 입찰 탈락 사유", "지난번 입찰에서 떨어졌습니다", "과거 제안이 채택되지 못한 점을 보완",
    "수주를 놓친 까닭은 납기", "수주 실패 이유는 일정", "앞선 공모에서 선정되지 않았습니다", "이전 제안은 가격이 높아 탈락했습니다",
]
UNSURE = [  # 애매한 글: 지우지 않고 확인할 점에 적는다
    "실패 이유는 가격", "실패 원인: 가격", "실패 사유: 가격", "실패 사유를 화면에 보여 줍니다", "다른 고객의 실패에서 배운 점", "귀사가 수주에 실패한 원인을 분석합니다",
    "제안이 채택되지 않았습니다", "입찰에 실패한 업체도 지원합니다", "지난 제안 이후 장비가 통신에 실패했습니다", "이전 제안은 현장 통신이 실패한 원인을 담았습니다",
]
ORDINARY = [  # 보통 제안의 말: 그대로 두고 표시도 하지 않는다
    "다른 고객의 통신 실패율 0.1%", "이전 영업점의 결제 실패를 줄입니다", "결제 실패 사유 안내", "이 제안은 설비 실패 위험을 줄입니다", "경쟁사 장비의 통신 실패율", "입찰 실패 시 환불",
    "지난 사업의 수주 실적 10건", "통신 실패가 줄어듭니다", "고장 원인을 가립니다", "다른 고객의 도입 사례", "지난해 같은 기간보다 20% 절감", "결제 실패 원인 분석",
    "지난 제안에서 말씀드리지 못했던 점을 더했습니다", "매실주 제조 공정", "실주행 거리 1만 km", "실주소 확인", "지난 제안 이후 통신 실패율을 낮췄습니다",
    "영업시간 중 결제 실패 원인을 찾습니다", "타일 탈락 방지 공법을 제안합니다", "이전 설비는 실패가 잦습니다. 이번 제안은 이중화합니다",
]


@pytest.mark.parametrize("text", TELLS)
def test_customer_file_drops_talk_of_past_results(text):
    slide = {"kind": "bullets", "title": "제안", "bullets": ["전력비 10% 절감", text], "icons": ["bolt", "shield"]}
    stats = {}
    out = deck._scrub_customer(slide, stats)
    assert out["bullets"] == ["전력비 10% 절감"] and stats["removed"] == 1


@pytest.mark.parametrize("text", UNSURE + ORDINARY)
def test_customer_file_keeps_ordinary_words(text):
    assert not deck.has_internal_mark(text)


@pytest.mark.parametrize("text", TELLS + UNSURE + ORDINARY)
def test_slide_is_marked_only_when_unsure(text):
    slide = {"title": "제안", "bullets": ["전력비 10% 절감", text], "needs_check": ["다른 점"]}
    once = proposals.flag_past_results({"slides": [slide]})
    want = ["다른 점"] + ([] if text in ORDINARY else [proposals.PAST_RESULT_CHECK])
    assert once["slides"][0]["needs_check"] == want and once["slides"][0]["bullets"] == slide["bullets"]
    assert proposals.flag_past_results(once) == once and slide["needs_check"] == ["다른 점"]
