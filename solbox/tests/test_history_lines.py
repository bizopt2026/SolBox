"""이력 표시 정리 (2027-01-01): 상세 화면의 연결 이력과 니즈의 상태·영업기회 이력이 줄을 고르고 세는 규칙."""
import pytest

from app import history, link_history, ontology, visibility
from app.models import Activity, CustomerNeed, CustomerNeedChange, DeptOpportunity, LinkChange, Partner, Solution
from tests.conftest import make_user
from tests.test_team_visibility import _login, _world


def _by(db, user, work):
    """`user` 가 이은 것으로 남긴다."""
    db.info["user_id"] = user.id
    work()
    db.commit()
    db.info.pop("user_id")


@pytest.fixture
def five(app, db):
    """다섯 공용 화면에 두 팀이 각각 활동 기록과 영업기회를 이었다."""
    w = _world(app, db)
    w["park"].name, w["lee"].name = "박비팀", "이에이"
    s, p, n = Solution(name="공용솔루션"), Partner(name="공용파트너"), CustomerNeed(position=0, customer_id=w["cust"].id, content="공용니즈")
    d = DeptOpportunity(code="D-1", name="공용본부건")
    db.add_all([s, p, n, d])
    db.commit()
    db.query(CustomerNeed).order_by(CustomerNeed.id).first().content = "처음니즈"
    for key, who in (("B", w["park"]), ("A", w["lee"])):
        act, opp = w[key]["activity"], w[key]["opportunity"]

        def link(act=act, opp=opp):
            act.solutions, act.partners, opp.solutions = [s], [p], [s]
            act.dept_opportunities = [d]
            n.opportunity_id = opp.id

        def unlink():
            n.opportunity_id = None

        _by(db, who, link)
        if key == "B":
            _by(db, who, unlink)
    w.update(solution=s, partner=p, need=n, dept=d)
    w["urls"] = {"solution": f"/solutions/{s.id}", "need": f"/needs/{n.id}", "partner": f"/partners/{p.id}", "dept": f"/dept-opportunities/{d.id}", "customer": f"/customers/{w['cust'].id}"}
    return w


def _history(page: str) -> str:
    """화면의 이력 카드들만."""
    return "".join(part.split("</section>")[0] for part in page.split('<section class="card hist-card')[1:])


@pytest.mark.parametrize("screen", ["solution", "need", "partner", "dept", "customer"])
@pytest.mark.parametrize("who", ["kim", "choi"])  # 다른 팀 사람, 팀 없는 사람
def test_history_lines_by_screen_and_viewer(app, five, screen, who):
    page = _login(app, who).get(five["urls"][screen]).text
    cards = _history(page)
    b = five["B"]
    assert "박비팀" not in cards and "B팀" not in cards
    for t, o in (("활동 기록", b["activity"]), ("영업기회", b["opportunity"])):
        assert f"(지운 {t} {o.id})" not in page
    if who == "kim":
        assert "A팀" in cards and ("이에이" in cards or screen == "customer")


@pytest.mark.parametrize("screen", ["solution", "need", "partner", "dept", "customer"])
def test_history_lines_for_someone_who_sees_all(app, db, five, screen):
    five["kim"].view_all_teams = True
    db.commit()
    cards = _history(_login(app, "kim").get(five["urls"][screen]).text)
    assert ("박비팀" in cards or screen == "customer") and "B팀" in cards


@pytest.mark.parametrize("screen", ["solution", "need", "partner"])
def test_history_lines_of_deleted_records(app, db, five, screen):
    make_user(db, "boss", role="admin")
    ids = (five["B"]["activity"].id, five["B"]["opportunity"].id)
    for o in (five["B"]["activity"], five["B"]["opportunity"]):
        db.delete(o)
    db.commit()
    kim, boss = (_login(app, u).get(five["urls"][screen]).text for u in ("kim", "boss"))
    assert "(지운 " not in kim and "박비팀" not in _history(kim)
    assert any(f"(지운 {t} {i})" in boss for t, i in zip(("활동 기록", "영업기회"), ids))


def test_a_deleted_shared_record_still_has_its_line(app, db, five):
    old = Solution(name="지울솔루션")
    db.add(old)
    db.commit()
    opp = five["A"]["opportunity"]
    opp.solutions = [five["solution"], old]
    db.commit()
    gone = old.id
    opp.solutions = [five["solution"]]
    db.commit()
    db.delete(old)
    db.commit()
    assert f"(지운 솔루션 {gone})" in _login(app, "kim").get(f"/opportunities/{opp.id}").text


def test_history_lines_of_team_chat_work(app, db, five):
    make_user(db, "boss", role="admin")
    b = five["B"]["activity"]
    b.from_team_chat = True
    db.commit()
    boss = _login(app, "boss")
    url = five["urls"]["partner"]
    assert "박비팀" not in _history(boss.get(url).text)
    assert "박비팀" in _history(_login(app, "park").get(url).text)
    with visibility.all_chat_work(db):
        db.delete(db.get(Activity, b.id))
        db.commit()
    page = boss.get(url).text
    assert f"(지운 활동 기록 {b.id})" not in page and "박비팀" not in _history(page)


def test_history_line_count(app, db, five):
    s, need = five["solution"], five["need"]
    mine, other = five["A"]["opportunity"], five["B"]["opportunity"]
    for _ in range(40):
        for action in ("removed", "added"):
            db.add(LinkChange(relation="R28", a_type="opportunity", a_id=other.id, b_type="solution", b_id=s.id, action=action, changed_by_id=five["park"].id))
        db.add(CustomerNeedChange(need_id=need.id, field="opportunity_id", old_value="", new_value=str(other.id), changed_by_id=five["park"].id))
    db.commit()
    page = _login(app, "kim").get(five["urls"]["solution"]).text
    assert "A팀기회" in _history(page) and "A팀미팅" in _history(page)
    assert "A팀기회" in _history(_login(app, "kim").get(five["urls"]["need"]).text)
    visibility.scope_reads(db, five["kim"])
    assert len(link_history.rows_for(db, s, limit=2)) == 2
    assert all(str(other.id) not in (r["old"], r["new"]) and "B팀" not in r["old"] + r["new"] for r in history.change_rows(db, need))


def test_every_team_record_that_can_be_linked_is_covered():
    """이력에 상대로 나올 수 있는 팀 공유 기록은 모두 가려내는 모델이다."""
    codes = {c for r in ontology.RELATIONS if r.key in link_history.RELATION_SOURCES for c in (*r.source, *r.target)}
    team = {code: m for code, m in visibility._scoped_codes().items() if code in codes}
    assert {"activity", "opportunity", "proposal", "project"} <= set(team) and all(m in visibility.SCOPED for m in team.values())
