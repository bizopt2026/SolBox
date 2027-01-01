"""AI 대화 넓히기 Task 9: 입찰 공고 대화. 사람마다의 별표·메모(`BidNoticeMark`)는 AI 맥락에 넣지 않고,
`memo`/`star` 제안은 [반영]을 누른 사람 본인의 줄에 쓴다. 고침 표시(`basis_rev`)는 공고 줄 기준."""
import json
import re
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app import bids, cowork, g2b, guards, ontology
from app.ai.queue import process_next
from app.knowledge import KnowledgeMirror
from app.models import AIMessage, AIThread, BidNotice, BidNoticeMark, User
from tests.conftest import _logged_in_client, make_user, nloc


def _notice(no="B1", ord="000", title="○○시 스마트 조명 전기공사", now=None, closes=None, est=3_250_000_000):
    now = now or datetime.now()
    return g2b.Notice(no=no, ord=ord, kind="cnstwk", title=title, agency="○○시", demand_agency="○○시 도로과", est_price=est, budget=None,
                      posted_at=now - timedelta(days=1), closes_at=closes or now + timedelta(days=5), opens_at=None,
                      url=f"https://www.g2b.go.kr/n/{no}", raw={})


def add(db, no="B1", **kw):
    first_seen = kw.pop("first_seen", None) or datetime.now() - timedelta(minutes=5)
    bids.upsert(db, [_notice(no, **kw)], first_seen)
    db.commit()
    return db.scalar(select(BidNotice).where(BidNotice.no == no))


def _chat_url(n):
    return f"/ai/bid_notice/{n.id}"


def _tok(client, url):
    m = re.search(r'name="_tok" value="([^"]+)"', client.get(url).text)
    return m.group(1) if m else ""


def _thread(db, n, raw, asker=None):
    t = AIThread(target_type="bid_notice", target_id=n.id, title="t")
    db.add(t)
    db.flush()
    m = AIMessage(thread_id=t.id, role="assistant", content="a", user_id=asker,
                  suggestions=cowork.clean_suggestions(raw, "bid_notice", "", basis_rev=cowork.basis_rev(n), current=n))
    db.add(m)
    db.commit()
    return t, m


def _apply(client, t, m, sid=1):
    return client.post(f"/cowork/threads/{t.id}/messages/{m.id}/suggestions/{sid}/apply", follow_redirects=False)


def _user(db, name):
    return db.scalar(select(User).where(User.username == name))


def _mark(db, user, n):
    db.expire_all()
    return db.scalar(select(BidNoticeMark).where(BidNoticeMark.user_id == user.id, BidNoticeMark.notice_id == n.id))


def test_bid_notice_is_a_cowork_target(db):
    n = add(db)
    assert "bid_notice" in ontology.COWORK_TARGETS and ontology.TYPES["bid_notice"].model is BidNotice
    assert ontology.type_of(n) == "bid_notice" and cowork.target_code(n) == "bid_notice"
    t = cowork.TARGETS["bid_notice"]
    assert t.kinds == ("memo", "star", cowork.WEB_KIND)
    assert cowork.get_target(db, "bid_notice", n.id) is n and t.name(n) == n.title and t.detail_url(n) == f"/bids/{n.id}"
    facts = dict(t.facts(n))
    assert facts["공고명"] == n.title and facts["기관"] == "○○시" and facts["추정가격"] == "32억 5천만 원" and facts["차수"] == "000"
    assert facts["마감"].startswith(n.closes_at.date().isoformat())
    assert ontology.COWORK_CHAT_STARTERS["bid_notice"] == ("참여할 만한지 봐 줘", "맞는 솔루션·파트너는?", "지금까지 대화로 결론을 정리해 줘")
    assert cowork.basis_rev(n) == guards.kept_rev(n) != ""


def test_bid_text_has_notice_fields_and_candidates(db):
    n = add(db)
    n.budget = 3_500_000_000
    n.candidates = [{"name": "가나전기", "biz_no": "1234567890", "wins": 3, "last_title": "△△ 조명 공사", "last_date": "2026-10-01", "last_amount": 3_000_000_000}]
    db.commit()
    text = cowork.cowork_items.bid_text(n)
    for part in (n.title, "○○시", "○○시 도로과", "32억 5천만 원", "35억 원", n.closes_at.date().isoformat(), "000", "전기", "가나전기", "3건"):
        assert part in text, part


def test_bid_context_excludes_personal_memo(app, user_client, db, settings, fake_claude):
    n = add(db, title="○○시 스마트 조명 전기공사")
    kim = _user(db, "kim")
    db.add(BidNoticeMark(user_id=kim.id, notice_id=n.id, starred=True, memo="비밀 메모"))
    db.commit()
    page = user_client.get(_chat_url(n))
    assert page.status_code == 200
    assert "참여할 만한지 봐 줘" in page.text and f'href="/bids/{n.id}"' in page.text
    fake_claude.set(mode="stream", chunks=["참여해 볼 만해요."])
    r = user_client.post(f"/cowork/bid_notice/{n.id}/threads", data={"message": "참여할 만해?", "_tok": _tok(user_client, _chat_url(n))},
                         follow_redirects=False)
    t = db.scalars(select(AIThread)).one()
    assert nloc(r) == f"{_chat_url(n)}?thread={t.id}"
    process_next(app.state.session_factory, app.state.runner, settings)
    stdin = fake_claude.calls()[0]["stdin"]
    assert "비밀 메모" not in stdin and n.title in stdin and "`star`" in stdin
    ctx = cowork.build_context(db, KnowledgeMirror(settings.knowledge_dir), n)
    assert "비밀 메모" not in ctx.record and "비밀 메모" not in ctx.source


def test_bids_detail_has_entry_card(user_client, db):
    n = add(db)
    t = AIThread(target_type="bid_notice", target_id=n.id, title="참여 판단")
    db.add(t)
    db.commit()
    page = user_client.get(f"/bids/{n.id}").text
    assert 'id="cowork"' in page and f'href="/ai/bid_notice/{n.id}?thread={t.id}"' in page and "참여 판단" in page
    assert "bids" in ontology.NAV_NO_PREFETCH


def test_bid_memo_suggestion_goes_to_clicker(app, user_client, db):
    n = add(db)
    kim = _user(db, "kim")
    db.add(BidNoticeMark(user_id=kim.id, notice_id=n.id, starred=False, memo="김의 메모"))
    db.commit()
    t, m = _thread(db, n, [{"kind": "memo", "value": "가나전기와 공동도급 검토", "evidence": ""},
                           {"kind": "star", "value": "참여 검토 대상", "evidence": ""}], asker=kim.id)
    lee_client = _logged_in_client(app, db, "lee", "user")
    lee = _user(db, "lee")
    r = _apply(lee_client, t, m, 1)
    assert "notice=cowork_applied" in nloc(r)
    assert _mark(db, lee, n).memo == "가나전기와 공동도급 검토" and not _mark(db, lee, n).starred
    assert _mark(db, kim, n).memo == "김의 메모"
    r = _apply(lee_client, t, m, 2)
    assert "notice=cowork_applied" in nloc(r)
    assert _mark(db, lee, n).starred and not _mark(db, kim, n).starred
    states = [s["state"] for s in db.get(AIMessage, m.id).suggestions]
    assert states == ["applied", "applied"]


def test_bid_memo_appends_line_and_star_already_on(user_client, db):
    n = add(db)
    kim = _user(db, "kim")
    db.add(BidNoticeMark(user_id=kim.id, notice_id=n.id, starred=True, memo="첫 줄"))
    db.commit()
    t, m = _thread(db, n, [{"kind": "memo", "value": "둘째 줄"}, {"kind": "star", "value": "참여 검토"}])
    assert [s["kind"] for s in m.suggestions] == ["memo", "star"]  # 사람마다의 값이라 정리 때 "지금 값과 같음"으로 버리지 않는다
    assert "notice=cowork_applied" in nloc(_apply(user_client, t, m, 1))
    assert "notice=cowork_applied" in nloc(_apply(user_client, t, m, 2))
    mark = _mark(db, kim, n)
    assert mark.memo == "첫 줄\n둘째 줄" and mark.starred


def test_bid_apply_needs_user(db):
    n = add(db)
    with pytest.raises(cowork.SuggestionError):
        cowork.apply(db, n, {"kind": "memo", "value": "한 줄"}, user=None)
    with pytest.raises(cowork.SuggestionError):
        cowork.apply(db, n, {"kind": "star", "value": "x"}, user=None)


def test_bid_suggestion_stale_after_upsert(user_client, db):
    n = add(db)
    t, m = _thread(db, n, [{"kind": "memo", "value": "가나전기와 공동도급 검토"}])
    before = m.suggestions[0]["basis_rev"]
    assert before
    bids.upsert(db, [_notice("B1", ord="001", title="○○시 스마트 조명 전기공사 (정정)")], datetime.now())
    db.commit()
    db.expire_all()
    assert guards.rev_of(db.get(BidNotice, n.id)) != before
    r = _apply(user_client, t, m)
    assert "notice=cowork_stale" in nloc(r)
    assert _mark(db, _user(db, "kim"), n) is None
    assert db.get(AIMessage, m.id).suggestions[0]["state"] == "pending"


def test_bid_apply_with_chat_page_rev(user_client, db):
    n = add(db)
    t, m = _thread(db, n, [{"kind": "memo", "value": "한 줄"}])
    page = user_client.get(f"{_chat_url(n)}?thread={t.id}").text
    rev = re.search(r'name="_rev" value="([^"]+)"', page).group(1)
    r = user_client.post(f"/cowork/threads/{t.id}/messages/{m.id}/suggestions/1/apply", data={"_rev": rev}, follow_redirects=False)
    assert "notice=cowork_applied" in nloc(r)
    assert _mark(db, _user(db, "kim"), n).memo == "한 줄"


def test_purge_keeps_notice_with_thread(db):
    now = datetime.now()
    old = now - timedelta(days=bids.KEEP_DAYS + 10)
    talked = add(db, "OLD1", now=old, closes=old, first_seen=old)
    plain = add(db, "OLD2", now=old, closes=old, first_seen=old)
    db.add(AIThread(target_type="bid_notice", target_id=talked.id, title="t"))
    db.add(AIThread(target_type="solution", target_id=plain.id, title="다른 대상의 같은 번호"))
    db.commit()
    assert bids.purge(db, now) == 1
    db.commit()
    db.expire_all()
    assert db.get(BidNotice, talked.id) is not None and db.get(BidNotice, plain.id) is None


def test_bid_memo_full_says_why(user_client, db):
    """덧붙이면 내 메모가 상한을 넘을 때는 반영하지 않고 이유를 알린다 (상한은 메모 폼과 한 곳: bids.MEMO_MAX)."""
    from app import notices
    from app.routers import bids as bids_router

    assert bids_router.MEMO_MAX == bids.MEMO_MAX and f"{bids.MEMO_MAX:,}자" in notices.lookup("cowork_memo_full").text
    n = add(db)
    kim = _user(db, "kim")
    db.add(BidNoticeMark(user_id=kim.id, notice_id=n.id, starred=False, memo="가" * (bids.MEMO_MAX - 3)))
    db.commit()
    t, m = _thread(db, n, [{"kind": "memo", "value": "넘치는 한 줄"}])
    assert "notice=cowork_memo_full" in nloc(_apply(user_client, t, m))
    assert _mark(db, kim, n).memo == "가" * (bids.MEMO_MAX - 3)
    assert db.get(AIMessage, m.id).suggestions[0]["state"] == "pending"
