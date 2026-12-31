"""주소의 번호 검사(`visibility._check_numbers`)와 팀 대화·받은 메모의 보기 범위가 함께 지켜지는지 (2026-12-31)."""
from urllib.parse import quote

import pytest
from sqlalchemy import func, select

from app.knowledge import KnowledgeMirror
from app.models import Activity, FollowUp, TeamChatMention, TeamChatMessage, TeamChatRead
from tests.conftest import make_user
from tests.test_team_chat import _say, world  # noqa: F401  (world 는 fixture)
from tests.test_team_chat_work import TASK, _all, _last, _make, _made
from tests.test_team_visibility import _login

FORMS = ["{}", "0{}", "+{}", "-{}", "{}.0", "{}.", " {}", "{} ", "{}_0", "²", "１", "abc", "9" * 25, "9" * 5000]


def _requests(client, obj, mid, form):
    """팀 대화의 모든 주소를 `form` 으로 적은 번호로 불러 [(주소, 답)]."""
    t, m = quote(form.format(obj.id)), quote(form.format(mid))
    data = {"text": "몰래 쓴 글", "team": "1", "task": "몰래 만든 일", "last": "99", "owner_id": "1"}
    out = [(u, client.get(u, follow_redirects=False)) for u in (f"/team-chat/opportunity/{t}", f"/team-chat/opportunity/{t}/list", f"/team-chat/messages/{m}/task")]
    return out + [(u, client.post(u, data=data, follow_redirects=False))
                  for u in (f"/team-chat/opportunity/{t}", f"/team-chat/opportunity/{t}/read", f"/team-chat/messages/{m}/task", f"/team-chat/messages/{m}/delete")]


@pytest.mark.parametrize("form", FORMS)
def test_other_team_chat_stays_closed_however_the_number_is_written(app, db, world, form):
    w = world
    head = make_user(db, "bhead", role="admin")
    head.team_id = w["b"].id
    db.commit()
    opp = w["A"]["opportunity"]
    _say(_login(app, "kim"), "opportunity", opp, "@lee 우리 팀 글", w["a"], to=str(w["lee"].id))
    mid = _last(db)
    for name in ("park", "bhead", "choi"):  # 다른 팀, 다른 팀 관리자, 팀 없는 사람
        c = _login(app, name)
        for url, r in _requests(c, opp, mid, form):
            assert "우리 팀 글" not in r.text, (name, url)
            if "/messages/" in url or name == "park":
                assert r.status_code in (404, 422), (name, url, r.status_code)
    db.expire_all()
    assert list(db.scalars(select(TeamChatMessage.body).where(TeamChatMessage.id == mid))) == ["@lee 우리 팀 글"]
    assert db.get(TeamChatMessage, mid).follow_up_id is None and _all(db, FollowUp) and not [f for f in _all(db, FollowUp) if f.task == "몰래 만든 일"]
    assert db.scalar(select(TeamChatMention.read_at)) is None


@pytest.mark.parametrize("form", [f for f in FORMS if f not in ("{}", "0{}")])
def test_own_team_gets_404_for_a_number_that_is_not_digits(app, db, world, form):
    w = world
    kim, opp = _login(app, "kim"), w["A"]["opportunity"]
    _say(kim, "opportunity", opp, "우리 팀 글", w["a"])
    for url, r in _requests(kim, opp, _last(db), form):
        assert r.status_code in (404, 422), (url, r.status_code)
    db.expire_all()
    assert db.scalar(select(func.count(TeamChatMessage.id))) == 1 and db.scalar(select(func.count()).select_from(TeamChatRead)) == 0


def test_chat_work_and_unread_minutes_both_stay_out_of_ai_copies(app, db, world, settings):
    """팀 대화에서 나온 일과 확인 전 회의록은 서로 다른 조건으로 빠진다: 한쪽을 풀어도 다른 쪽은 남고, 확인한 회의록은 들어간다."""
    w = world
    _made(app, db, w, code="customer", obj=w["cust"])
    waiting = Activity(kind="other", title="확인전회의록", raw_text="", summary_md="확인전요지", team_id=w["a"].id, created_by_id=w["kim"].id, review_state="pending", customers=[w["cust"]])
    done = Activity(kind="other", title="확인한회의록", raw_text="", summary_md="확인한요지", team_id=w["a"].id, created_by_id=w["kim"].id, review_state="done", customers=[w["cust"]])
    db.add_all([waiting, done])
    db.commit()

    def texts():
        with app.state.session_factory() as s:
            KnowledgeMirror(settings.knowledge_dir).rebuild_all(s, settings.uploads_dir)
        return "\n".join(p.read_text(encoding="utf-8") for p in settings.knowledge_dir.rglob("*.md"))

    first = texts()
    assert "확인한요지" in first and "확인전요지" not in first and "확인전회의록" not in first and TASK not in first
    db.get(Activity, waiting.id).review_state = "done"
    db.commit()
    assert "확인전요지" in texts() and TASK not in texts()
    db.expire_all()
    work = next(a for a in _all(db, Activity) if a.from_team_chat)
    assert _login(app, "park").get(f"/activities/{work.id}").status_code == 404
    assert _login(app, "kim").get(f"/activities/{work.id}").status_code == 200


def test_making_work_from_a_message_still_needs_a_plain_number(app, db, world):
    w = world
    kim, opp = _login(app, "kim"), w["A"]["opportunity"]
    _say(kim, "opportunity", opp, "우리 팀 글", w["a"])
    mid = _last(db)
    assert _make(kim, f"+{mid}", owner=w["kim"]).status_code == 404
    assert _make(kim, mid, owner=w["kim"]).status_code == 303
