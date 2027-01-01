"""실제로 낸 솔루션만 수주 기록으로 세기 (2027-01-01, app/sent_solutions.py): 조합과 지난 사유가 같은 기준을 쓰고, 화면의 버튼으로 해 본 그대로 맞는지."""
from datetime import datetime, timedelta

import pytest

from app import past_results, pipeline_stats as ps, sent_solutions, visibility
from app.models import Customer, DeletionLog, LinkChange, Opportunity, OpportunityStageChange, Proposal, Solution, User
from tests.conftest import make_user
from tests.test_ai_chat_list import _count
from tests.test_lineage import _win
from tests.test_team_visibility import _team


@pytest.fixture
def w(app, db):
    """영업기회 하나와 솔루션 넷. 가 = 냉방 + 조명, 나 = 출입 + 주차."""
    c = Customer(name="가상병원")
    s = [Solution(name=n, stage="boxed") for n in ("가1 냉방", "가2 조명", "나1 출입", "나2 주차")]
    db.add_all([c, *s])
    db.flush()
    o = Opportunity(name="병동 개선", customer_id=c.id, stage="proposing", amount=100_000_000)
    db.add(o)
    db.commit()
    return type("W", (), dict(c=c, s=s, o=o, a=s[:2], b=s[2:]))


def _directions(w):
    return [{"title": t, "solutions": [{"solution_id": s.id, "name": s.name} for s in group]} for t, group in (("가", w.a), ("나", w.b))]


def _proposal(db, w, opp=None, **kw):
    p = Proposal(title="가상 제안", customer_id=w.c.id, opportunity_id=(opp or w.o).id, directions=_directions(w), status="directions", **kw)
    db.add(p)
    db.commit()
    return p


def _pick(client, db, p, i):
    assert client.post(f"/proposals/{p.id}/select", data={"index": str(i)}, follow_redirects=False).status_code == 303
    db.expire_all()


def _close(client, db, w, stage, reason):
    assert client.post(f"/opportunities/{w.o.id}/close", data={"stage": stage, "to": stage, "reason": reason, "close_reason": reason}, follow_redirects=False).status_code == 303
    db.expire_all()
    assert w.o.stage == stage


def _combos(db, *opps, user=None):
    return [tuple(s.name for s in c.solutions) for c in ps.combos(db, list(opps), user)["rows"]]


def _next(db, w):
    """다른 고객에게 새로 하는 제안: 네 솔루션의 지난 사유를 묻는다."""
    p = Proposal(title="다음 제안", customer_id=w.c.id)
    db.add(p)
    db.commit()
    return {k: v for k, v in past_results.reasons(db, p, [s.id for s in w.s]).items()}


def _reason(w, group, stage, name):
    return {s.id: {stage: [name]} for s in group}


# ---- 방향을 바꾼 경우 ----

def test_changing_the_direction_counts_only_the_final_one(user_client, db, w):
    p = _proposal(db, w)
    _pick(user_client, db, p, 0)
    _pick(user_client, db, p, 1)
    assert {s.id for s in w.o.solutions} == {s.id for s in w.s}  # 검토한 기록은 그대로 남는다
    _close(user_client, db, w, "won", "tech")
    assert _combos(db, w.o) == [("나1 출입", "나2 주차")]
    assert set(_next(db, w)) == {s.id for s in w.b}
    html = user_client.get("/opportunities/analysis").text
    assert "나1 출입</a> + <a" in html and "가1 냉방" not in html


def test_the_reason_follows_the_direction_of_that_time(user_client, db, w):
    p = _proposal(db, w)
    _pick(user_client, db, p, 0)
    _close(user_client, db, w, "lost", "price")
    _pick(user_client, db, p, 1)  # 실패한 뒤에 방향을 바꿔 다시 한다: 진 것은 여전히 가
    assert _next(db, w) == _reason(w, w.a, "lost", "가격")
    assert past_results.reasons(db, p, [s.id for s in w.s]) == _reason(w, w.a, "lost", "가격")
    user_client.post(f"/opportunities/{w.o.id}/stage", data={"stage": "proposing"})
    db.expire_all()
    assert past_results.reasons(db, p, [s.id for s in w.s]) == _reason(w, w.a, "lost", "가격")
    _close(user_client, db, w, "won", "tech")
    assert _combos(db, w.o) == [("나1 출입", "나2 주차")]
    assert set(_next(db, w)) == {s.id for s in w.b}


# ---- 제안이 둘인 경우 ----

@pytest.mark.parametrize("kept", [0, 1])
def test_a_dropped_proposal_is_not_counted(user_client, db, w, kept):
    both = [_proposal(db, w), _proposal(db, w)]
    for i, p in enumerate(both):
        _pick(user_client, db, p, i)
    both[kept].status = "deck"  # 끝까지 만든 제안이 낸 제안이다 (먼저 만든 것이어도)
    db.commit()
    _close(user_client, db, w, "won", "tech")
    group = (w.a, w.b)[kept]
    assert _combos(db, w.o) == [tuple(s.name for s in group)] and set(_next(db, w)) == {s.id for s in group}


def test_when_both_went_equally_far_the_later_one_counts(user_client, db, w):
    for i in (0, 1):
        _pick(user_client, db, _proposal(db, w), i)
    _close(user_client, db, w, "won", "tech")
    assert _combos(db, w.o) == [("나1 출입", "나2 주차")]


def test_a_deleted_proposal_leaves_nothing_behind(user_client, db, w):
    first = _proposal(db, w)
    _pick(user_client, db, first, 0)
    db.delete(first)
    db.commit()
    _pick(user_client, db, _proposal(db, w), 1)
    _close(user_client, db, w, "won", "tech")
    assert _combos(db, w.o) == [("나1 출입", "나2 주차")]


def test_proposing_a_lost_deal_again_does_not_take_its_reason(user_client, db, w):
    w.o.solutions = [w.a[0]]
    db.commit()
    _close(user_client, db, w, "lost", "price")
    again = _proposal(db, w)
    _pick(user_client, db, again, 1)
    assert _next(db, w) == _reason(w, w.a[:1], "lost", "가격")
    assert past_results.reasons(db, again, [s.id for s in w.s]) == _reason(w, w.a[:1], "lost", "가격")


def test_a_win_recorded_before_its_proposal_still_counts(user_client, db, w):
    _close(user_client, db, w, "won", "tech")
    _pick(user_client, db, _proposal(db, w), 1)
    assert _combos(db, w.o) == [("나1 출입", "나2 주차")]


# ---- 고른 방향이 없는 옛 기록: 지금까지와 같다 ----

def test_without_a_chosen_direction_nothing_changes(db, w):
    o = _win(db, "옛 수주", w.c, [w.a[0]], close_reason="tech")
    old = _proposal(db, w, o)  # 고른 표시 없이 솔루션만 든 옛 제안
    old.solutions = [w.a[0], w.b[0]]
    _proposal(db, w, o)  # 방향을 고르지 않은 제안
    db.commit()
    assert sent_solutions.of(db, {o.id: "won"}, visibility.visible(Proposal, None)) == {}
    assert _combos(db, o) == [("가1 냉방", "나1 출입")]  # 검토 솔루션과 마지막 제안
    assert set(_next(db, w)) == {w.a[0].id}  # 사유는 검토 솔루션
    plain = _win(db, "제안 없는 수주", w.c, w.a)
    assert _combos(db, plain) == [("가1 냉방", "가2 조명")]


def test_records_without_history_use_what_is_saved(user_client, db, w):
    """연결 이력을 남기기 전의 기록: 지금 고른 방향으로 센다."""
    p = _proposal(db, w)
    _pick(user_client, db, p, 0)
    _pick(user_client, db, p, 1)
    _close(user_client, db, w, "won", "tech")
    db.query(LinkChange).delete()
    db.commit()
    assert _combos(db, w.o) == [("나1 출입", "나2 주차")]
    w.o.stage_changes.clear()
    db.commit()
    assert _combos(db, w.o) == [("나1 출입", "나2 주차")]


# ---- 보기 범위와 질의 수 ----

def test_only_proposals_the_reader_can_see_decide(app, db, w):
    kim, park = make_user(db, "kim"), make_user(db, "park")
    kim.team_id, park.team_id = _team(db, "A팀").id, _team(db, "B팀").id
    o = _win(db, "함께 보는 수주", w.c, w.a, close_reason="tech")
    p = _proposal(db, w, o, team_id=park.team_id, created_by_id=park.id)
    p.selected_index, p.solutions = 1, list(w.b)
    p.created_at = datetime.now() - timedelta(days=30)
    db.commit()
    assert _combos(db, o, user=park) == [("나1 출입", "나2 주차")]
    assert _combos(db, o, user=kim) == [("가1 냉방", "가2 조명")]  # 볼 수 없는 제안이 있다는 것이 드러나지 않는다
    assert set(_next(db, w)) == {s.id for s in w.a}  # 모두가 보는 제안의 재료에도 쓰지 않는다


def test_query_count_does_not_grow(app, db, w):
    def add(n):
        for i in range(n):
            o = _win(db, f"수주 {i}", w.c, w.a, close_reason="tech")
            p = _proposal(db, w, o)
            p.selected_index, p.solutions = 1, list(w.b)
        db.commit()

    asked = Proposal(title="다음", customer_id=w.c.id)
    db.add(asked)

    def measure():
        won = list(db.query(Opportunity).filter_by(stage="won"))
        ids = [s.id for s in w.s]
        return _count(app, lambda: ps.combos(db, won)), _count(app, lambda: past_results.reasons(db, asked, ids))

    add(2)
    few = measure()
    add(30)
    assert measure() == few


# ---- 방향을 고른 뒤 사람이 고친 것 ----

def _age(db):
    """지금까지의 이력을 한 시간 앞으로: 시험은 사람이 나눠 한 일을 한순간에 하므로, 한 번의 저장과 가려지게."""
    for model in (LinkChange, OpportunityStageChange):
        for c in db.query(model):
            c.changed_at -= timedelta(hours=1)
    for p in db.query(Proposal):
        p.created_at -= timedelta(hours=1)
    for d in db.query(DeletionLog):
        d.deleted_at -= timedelta(hours=1)
    db.commit()


def _set_solutions(db, w, solutions):
    _age(db)
    w.o.solutions = solutions
    db.commit()


def _sent(db, w, stage="won"):
    return sent_solutions.of(db, {w.o.id: stage}, visibility.visible(Proposal, None), gone_seen=lambda was: True).get(w.o.id)


def _ids(*solutions):
    return {s.id for s in solutions}


def test_what_people_add_or_drop_after_the_pick_counts(user_client, db, w):
    """방향에서 하나를 빼고 다른 하나를 얹어 냈다: 그대로 센다."""
    _pick(user_client, db, _proposal(db, w), 0)
    _set_solutions(db, w, [w.a[0], w.b[1]])
    _close(user_client, db, w, "won", "tech")
    assert _sent(db, w) == _ids(w.a[0], w.b[1]) and _combos(db, w.o) == [("가1 냉방", "나2 주차")]
    assert set(_next(db, w)) == _ids(w.a[0], w.b[1])


def test_dropping_and_putting_back_is_the_same_as_never_dropping(user_client, db, w):
    _pick(user_client, db, _proposal(db, w), 0)
    _set_solutions(db, w, [w.a[0]])
    _set_solutions(db, w, list(w.a))
    _close(user_client, db, w, "won", "tech")
    assert _sent(db, w) == _ids(*w.a)


def test_solutions_talked_about_before_the_pick_are_not_sent(user_client, db, w):
    _set_solutions(db, w, [w.b[0]])
    _pick(user_client, db, _proposal(db, w), 0)
    _close(user_client, db, w, "won", "tech")
    assert _sent(db, w) == _ids(*w.a)


@pytest.mark.parametrize("dropped", [False, True])
def test_another_proposals_direction_is_not_an_edit_by_people(user_client, db, w, dropped):
    """끝까지 간 제안을 먼저 고르고 다른 제안의 방향을 나중에 골랐다: 함께 더해진 솔루션은 사람이 얹은 것이 아니다. 그 제안을 지웠어도 같다."""
    kept, other = _proposal(db, w), _proposal(db, w)
    _pick(user_client, db, kept, 0)
    kept.status = "deck"
    db.commit()
    _pick(user_client, db, other, 1)
    if dropped:
        db.delete(other)
        db.commit()
    assert _ids(*w.b) <= {s.id for s in w.o.solutions}
    _close(user_client, db, w, "won", "tech")
    assert _sent(db, w) == _ids(*w.a)


# ---- 닫은 뒤의 일은 답을 바꾸지 않는다 ----

def _unlink(db, w, p):
    p.opportunity_id = None
    db.commit()


def _move(db, w, p):
    other = Opportunity(name="다른 건", customer_id=w.c.id, stage="proposing")
    db.add(other)
    db.flush()
    p.opportunity_id = other.id
    db.commit()


def _delete(db, w, p):
    db.delete(p)
    db.commit()


def _move_then_delete(db, w, p):
    _move(db, w, p)
    _delete(db, w, p)


def _strip(db, w, p):
    _set_solutions(db, w, [])


def _add(db, w, p):
    _set_solutions(db, w, list(w.s))


@pytest.mark.parametrize("after", [_unlink, _move, _delete, _move_then_delete, _strip, _add])
@pytest.mark.parametrize("stage, reason", [("won", "tech"), ("lost", "price")])
def test_nothing_after_the_close_changes_the_answer(user_client, db, w, after, stage, reason):
    p = _proposal(db, w)
    _pick(user_client, db, p, 0)
    _set_solutions(db, w, [w.a[0], w.b[1]])
    _close(user_client, db, w, stage, reason)
    told = _next(db, w)
    assert _sent(db, w, stage) == _ids(w.a[0], w.b[1]) and set(told) == _ids(w.a[0], w.b[1])
    after(db, w, p)
    db.expire_all()
    assert _sent(db, w, stage) == _ids(w.a[0], w.b[1]) and _next(db, w) == told
    if stage == "won":
        assert _combos(db, w.o) == [("가1 냉방", "나2 주차")]


def test_without_a_direction_the_reviewed_ones_of_that_time_count(user_client, db, w):
    _set_solutions(db, w, list(w.a))
    _close(user_client, db, w, "lost", "price")
    told = _next(db, w)
    assert set(told) == _ids(*w.a)
    for later in (list(w.s), [], [w.b[0]]):
        _set_solutions(db, w, later)
        assert _next(db, w) == told


def test_a_win_written_before_its_solutions_uses_what_was_added_later(user_client, db, w):
    _close(user_client, db, w, "won", "tech")
    _set_solutions(db, w, list(w.a))
    assert _combos(db, w.o) == [("가1 냉방", "가2 조명")]


def test_a_proposal_deleted_before_the_close_was_not_sent(user_client, db, w):
    _set_solutions(db, w, [w.b[0]])
    p = _proposal(db, w)
    _pick(user_client, db, p, 0)
    _delete(db, w, p)
    _close(user_client, db, w, "lost", "price")
    assert _sent(db, w, "lost") is None
    assert set(_next(db, w)) == _ids(*w.a, w.b[0])  # 고른 방향이 없던 때와 같다: 닫을 때의 검토 솔루션


def test_a_new_proposal_on_a_reused_number_has_no_old_history(user_client, db, w):
    """마지막 제안을 지우면 그 번호를 새 제안이 다시 쓸 수 있다: 앞 제안의 이력이 섞이지 않는다."""
    old = _proposal(db, w)
    number = old.id
    _pick(user_client, db, old, 0)
    _delete(db, w, old)
    _age(db)
    new = _proposal(db, w, id=number)
    _pick(user_client, db, new, 1)
    _close(user_client, db, w, "won", "tech")
    _delete(db, w, new)
    assert _sent(db, w) == _ids(*w.b)


def test_a_deleted_proposal_of_another_team_stays_unseen(user_client, db, w):
    kim, park = make_user(db, "kim2"), make_user(db, "park")
    kim.team_id, park.team_id = _team(db, "A팀").id, _team(db, "B팀").id
    db.commit()
    w.o.solutions = list(w.a)
    p = _proposal(db, w, team_id=park.team_id, created_by_id=park.id)
    db.commit()
    p.selected_index, p.solutions = 1, list(w.b)
    db.commit()
    _close(user_client, db, w, "won", "tech")
    _age(db)
    before = {u.username: _combos(db, w.o, user=u) for u in (kim, park)}
    _delete(db, w, p)
    assert before == {u.username: _combos(db, w.o, user=u) for u in (kim, park)} and before == {"kim2": [("가1 냉방", "가2 조명")], "park": [("나1 출입", "나2 주차")]}


# ---- AI 가 읽는 지식 사본 ----

def _me(db):
    return db.query(User).filter_by(username="kim").one().id


def _copy(settings, w):
    text = (settings.knowledge_dir / "opportunities" / f"{w.o.id}.md").read_text(encoding="utf-8")
    parts = {s.split("\n")[0]: s for s in text.split("\n## ")[1:]}
    return {k: [s.name for s in w.s if s.name in v] for k, v in parts.items() if "솔루션" in k}


def test_the_knowledge_copy_tells_sent_from_only_reviewed(user_client, db, settings, w):
    w.o.solutions = [w.b[1]]
    db.commit()
    p = _proposal(db, w, created_by_id=_me(db))
    _pick(user_client, db, p, 0)
    assert _copy(settings, w) == {"제안한 솔루션": ["가1 냉방", "가2 조명"], "검토만 한 솔루션": ["나2 주차"]}
    _pick(user_client, db, p, 1)
    assert _copy(settings, w) == {"제안한 솔루션": ["나1 출입", "나2 주차"], "검토만 한 솔루션": ["가1 냉방", "가2 조명"]}
    _pick(user_client, db, p, 0)  # 검토 솔루션에 더할 것이 없어도 다시 쓴다
    assert _copy(settings, w)["제안한 솔루션"] == ["가1 냉방", "가2 조명"]
    _close(user_client, db, w, "lost", "price")
    _age(db)
    _pick(user_client, db, p, 1)
    assert _copy(settings, w)["제안한 솔루션"] == ["가1 냉방", "가2 조명"]  # 닫은 뒤의 일은 답을 바꾸지 않는다
    assert user_client.post(f"/proposals/{p.id}/delete", follow_redirects=False).status_code == 303
    assert _copy(settings, w)["제안한 솔루션"] == ["가1 냉방", "가2 조명"]


def test_the_copy_follows_an_unlinked_or_deleted_proposal(user_client, db, settings, w):
    p = _proposal(db, w, created_by_id=_me(db))
    _pick(user_client, db, p, 0)
    every = ["가1 냉방", "가2 조명"]
    assert _copy(settings, w) == {"제안한 솔루션": every}
    assert user_client.post(f"/proposals/{p.id}/target", data={"opportunity_id": ""}, follow_redirects=False).status_code == 303
    assert _copy(settings, w) == {"검토 솔루션": every}  # 고른 방향이 있는 제안이 없으면 그전 그대로
    assert user_client.post(f"/proposals/{p.id}/target", data={"opportunity_id": str(w.o.id)}, follow_redirects=False).status_code == 303
    assert _copy(settings, w) == {"제안한 솔루션": every}
    assert user_client.post(f"/proposals/{p.id}/delete", follow_redirects=False).status_code == 303
    assert _copy(settings, w) == {"검토 솔루션": every}


def test_the_copy_uses_only_proposals_every_reader_can_see(app, user_client, db, settings, w):
    """영업기회는 모두가 보지만 제안은 B팀만 본다: 사본은 제안이 있다는 것을 말하지 않는다. 담당이 B팀이면 B팀 제안을 쓴다."""
    from app.knowledge import KnowledgeMirror

    park = make_user(db, "park")
    park.team_id = _team(db, "B팀").id
    w.o.solutions = list(w.s)
    p = _proposal(db, w, team_id=park.team_id, created_by_id=park.id)
    _age(db)
    p.selected_index, p.solutions = 1, list(w.b)
    db.commit()
    mirror = KnowledgeMirror(settings.knowledge_dir)
    mirror.sync(w.o)
    assert list(_copy(settings, w)) == ["검토 솔루션"]
    w.o.owner_user_id = w.o.created_by_id = park.id
    db.commit()
    db.expire_all()
    mirror.sync(w.o)
    assert _copy(settings, w) == {"제안한 솔루션": ["나1 출입", "나2 주차"], "검토만 한 솔루션": ["가1 냉방", "가2 조명"]}
