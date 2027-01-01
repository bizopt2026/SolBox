"""리서치 화면 (디자인팀 시안 2026-12-31): 담기·묶기·되돌리기, 보관, 메모, 쓰기, 조사를 지운 뒤에도 남는 자료, 자료 한눈판."""
import re
from datetime import datetime, timedelta

import pytest

from app import candidates, materials, notices, ontology, research_materials as rm, research_view as view
from app.models import AIThread, CandidateItem, Customer, DeptOpportunity, Proposal, ResearchReport, ResearchRun, Solution, Strategy
from conftest import finished_run, make_user, nloc

HX = {"HX-Request": "true"}
PANEL = {"HX-Request": "true", "X-In-Panel": "1"}


def _trend(headline, url="https://a.example.test/1", opened=True, summary="요약"):
    return {"headline": headline, "summary": summary, "sources": [{"title": "글", "url": url, "opened": opened}] if url else [],
            "needs_check": [] if opened and url else ["본문을 열어 확인하지 못함"]}


def _run(db, *trends, days=0, area="tech", trigger="schedule", status="done", insights=()):
    at = datetime.now() - timedelta(days=days)
    run = ResearchRun(trigger=trigger, status=status, started_at=at, finished_at=at)
    db.add(run)
    db.flush()
    rep = ResearchReport(run_id=run.id, kind="area", area=area, status="done", trends=list(trends), insights=list(insights))
    db.add(rep)
    db.commit()
    return run, rep


def _pick(client, run, rep, index=0, headers=None, **data):
    return client.post(f"/research/runs/{run.id}/candidate", data={"source": "trend", "report_id": rep.id, "index": index, **data}, headers=headers or {}, follow_redirects=False)


def _all(db):
    db.expire_all()
    return candidates.listing(db)


def _material(client, db, headline="작은 설비 원격 점검", **kw):
    run, rep = _run(db, _trend(headline), **kw)
    _pick(client, run, rep)
    return run, rep, next(s for s in _all(db) if s.name == headline)


# ---- 조사 내용 ----

def test_headline_is_the_first_insight_then_the_date(db):
    run, _ = _run(db, _trend("가"), insights=["빌려 쓰는 계약이 늘어요."])
    plain, _ = _run(db, _trend("나"))
    assert view.headline(db, run) == "빌려 쓰는 계약이 늘어요"  # 제목이라 마침표를 뗀다
    assert "정기 조사" in view.headline(db, plain)


def test_list_groups_by_month_and_counts_materials(user_client, db):
    run, rep, _s = _material(user_client, db)
    page = user_client.get("/research").text
    assert f"<h2>{run.started_at.month}월</h2>" in page or f"{run.started_at.month}월</h2>" in page
    assert "자료 1</span>" in page and 'aria-current="page"' in page


def test_read_fragment_has_no_layout_and_checks_the_item(user_client, db):
    run, rep = _run(db, _trend("첫 항목"), _trend("둘째 항목", opened=False))
    part = user_client.get(f"/research/runs/{run.id}/read?item={rep.id}-trend-1").text
    assert "<html" not in part and "둘째 항목" in part and "본문 미확인" in part and "2 / 2" in part
    assert user_client.get(f"/research/runs/{run.id}/read?item=x").status_code == 404
    assert user_client.get("/research/runs/999/read?item=1-trend-0").status_code == 404


def test_every_item_unopened_is_said_once(user_client, db):
    run, _rep = _run(db, _trend("가", opened=False), _trend("나", opened=False))
    page = user_client.get(f"/research/runs/{run.id}").text
    assert "모두 출처 본문을 열어 확인하지 못했어요" in page and 'data-code="unopened"' not in page


# ---- 담기, 묶기, 되돌리기 ----

def test_pick_with_htmx_swaps_the_reader_and_offers_undo(user_client, db):
    run, rep = _run(db, _trend("작은 설비 원격 점검"))
    part = _pick(user_client, run, rep, headers=HX).text
    s = _all(db)[0]
    assert "자료로 담았어요" in part and f'id="mark-{rep.id}-trend-0" hx-swap-oob="true"' in part and "이 조사의 자료 1건" in part
    assert f'action="/research/runs/{run.id}/candidate/undo"' in part and f'value="{s.id}"' in part
    back = user_client.post(f"/research/runs/{run.id}/candidate/undo", data={"material_id": s.id, "item": f"{rep.id}-trend-0"}, headers=HX).text
    assert "되돌렸어요" in back and ">자료로 담기</button>" in back and _all(db) == []


def test_undo_keeps_a_material_someone_wrote_on(user_client, db):
    run, rep, s = _material(user_client, db)
    user_client.post(f"/research/candidates/{s.id}/memo", data={"memo": "물어볼 것", "was": ""})
    r = user_client.post(f"/research/runs/{run.id}/candidate/undo", data={"material_id": s.id, "item": f"{rep.id}-trend-0"}, follow_redirects=False)
    assert "candidate_unpick_kept" in nloc(r) and len(_all(db)) == 1


def test_undo_keeps_a_material_already_used(user_client, db):
    run, rep, s = _material(user_client, db)
    st = Strategy(title="방향")
    db.add(st)
    db.commit()
    user_client.post(f"/materials/strategy/{st.id}/add", data={"material_ids": s.id})
    r = user_client.post(f"/research/runs/{run.id}/candidate/undo", data={"material_id": s.id, "item": f"{rep.id}-trend-0"}, follow_redirects=False)
    assert "candidate_unpick_kept" in nloc(r) and len(_all(db)) == 1


def test_undo_gives_the_chat_back_to_the_item(user_client, db):
    run, rep = _run(db, _trend("작은 설비 원격 점검"))
    db.add(AIThread(target_type="research_report", target_id=rep.id, target_item="trend:0", title="대화"))
    db.commit()
    _pick(user_client, run, rep)
    s = _all(db)[0]
    assert db.query(AIThread).one().target_type == "solution"
    user_client.post(f"/research/runs/{run.id}/candidate/undo", data={"material_id": s.id, "item": f"{rep.id}-trend-0"})
    db.expire_all()
    t = db.query(AIThread).one()
    assert (t.target_type, t.target_id, t.target_item) == ("research_report", rep.id, "trend:0")


def test_similar_material_is_asked_then_joined(user_client, db):
    _run1, _rep1, s = _material(user_client, db, days=7)
    run, rep = _run(db, _trend("작은 설비 원격 점검 서비스", url="https://b.example.test/2", summary="새로 나온 내용"))
    part = _pick(user_client, run, rep, headers=HX).text
    assert "비슷한 자료가 이미 있어요." in part and s.name in part and len(_all(db)) == 1  # 묻기만 하고 만들지 않는다
    r = _pick(user_client, run, rep)  # 스크립트가 없으면 물음이 있는 화면으로
    assert r.headers["location"].endswith("&ask=1") and "비슷한 자료가 이미 있어요." in user_client.get(r.headers["location"]).text
    assert "candidate_joined" in nloc(_pick(user_client, run, rep, choice=s.id))
    assert len(_all(db)) == 1 and db.query(CandidateItem).count() == 1
    found = rm.seen(db, [db.get(Solution, s.id)])[s.id]
    assert [f.title for f in found] == ["작은 설비 원격 점검 서비스", "작은 설비 원격 점검"]  # 최근 조사부터
    assert "2번 나옴" in user_client.get("/research/candidates").text
    user_client.post(f"/research/runs/{run.id}/candidate/undo", data={"material_id": s.id, "item": f"{rep.id}-trend-0"})
    assert db.query(CandidateItem).count() == 0 and len(_all(db)) == 1  # 묶은 것만 푼다


def test_similar_material_can_be_picked_apart(user_client, db):
    _material(user_client, db, days=7)
    run, rep = _run(db, _trend("작은 설비 원격 점검 서비스"))
    _pick(user_client, run, rep, choice="new")
    assert len(_all(db)) == 2


def test_different_material_is_not_asked(user_client, db):
    _material(user_client, db, days=7)
    run, rep = _run(db, _trend("주차장 조명 교체", url="https://c.example.test/3"))
    assert "candidate_registered" in nloc(_pick(user_client, run, rep))


def test_joining_a_shelved_material_takes_it_out_and_undo_puts_it_back(user_client, db):
    _r, _p, s = _material(user_client, db, days=7)
    user_client.post(f"/research/candidates/{s.id}/shelf", data={"on": "1"})
    run, rep = _run(db, _trend("작은 설비 원격 점검 서비스"))
    part = _pick(user_client, run, rep, headers=HX).text
    assert "다시 꺼내서 묶기" in part
    part = _pick(user_client, run, rep, headers=HX, choice=s.id).text
    assert 'name="shelf" value="1"' in part and _all(db)[0].candidate_shelved_at is None
    user_client.post(f"/research/runs/{run.id}/candidate/undo", data={"material_id": s.id, "item": f"{rep.id}-trend-0", "shelf": "1"})
    assert _all(db)[0].candidate_shelved_at is not None


def test_cannot_join_to_a_solution(user_client, db):
    box = Solution(name="상자")
    db.add(box)
    db.commit()
    run, rep = _run(db, _trend("작은 설비 원격 점검"))
    assert _pick(user_client, run, rep, choice=box.id).status_code == 404 and db.query(CandidateItem).count() == 0


# ---- 조사를 지워도 자료는 남는다 ----

def test_deleting_a_run_keeps_the_material_with_its_text(user_client, admin_client, db):
    run, rep, s = _material(user_client, db)
    assert admin_client.post(f"/research/runs/{run.id}/delete", follow_redirects=False).status_code == 303
    s = _all(db)[0]
    found = rm.seen(db, [s])[s.id]
    assert [(f.title, f.body, f.run_id) for f in found] == [("작은 설비 원격 점검", "요약", None)]
    part = user_client.get(f"/research/candidates/{s.id}/preview").text
    assert "삭제된 조사" in part and "요약" in part and "https://a.example.test/1" in part
    assert materials.info(db, s).state == "ok"  # 근거 상태도 그대로
    assert "작은 설비 원격 점검" in user_client.get("/research/candidates?group=run").text


def test_deleting_the_material_deletes_joined_rows(user_client, db):
    _r, _p, s = _material(user_client, db, days=7)
    run, rep = _run(db, _trend("작은 설비 원격 점검 서비스"))
    _pick(user_client, run, rep, choice=s.id)
    assert user_client.post(f"/solutions/{s.id}/delete", follow_redirects=False).status_code == 303
    assert db.query(CandidateItem).count() == 0


# ---- 보관과 메모 ----

def test_shelf_hides_from_the_board_and_comes_back(user_client, db):
    _r, _p, s = _material(user_client, db)
    r = user_client.post(f"/research/candidates/{s.id}/shelf", data={"on": "1"}, headers={"referer": "http://testserver/research/candidates?group=run"}, follow_redirects=False)
    assert nloc(r) == f"/research/candidates?group=run&undo_id={s.id}&notice=candidate_shelved"  # 보던 한눈판으로
    assert "담은 자료가 모두 보관에 있어요." in user_client.get("/research/candidates").text
    assert s.name in user_client.get("/research/candidates?show=shelf").text
    preview = user_client.get(f"/research/candidates/{s.id}/preview").text
    assert "다시 꺼내기" in preview and "data-use" not in preview  # 보관한 자료는 쓰지 않는다
    assert user_client.get(f"/research/candidates/{s.id}/use").status_code == 404
    user_client.post(f"/research/candidates/{s.id}/shelf")
    assert _all(db)[0].candidate_shelved_at is None


def _undo_form(page):
    form = re.search(r'<form[^>]*class="inline-form stage-undo".*?</form>', page, re.S)
    return dict(re.findall(r'name="(\w+)" value="([^"]*)"', form.group(0))) if form else None


def test_shelf_undo_takes_back_only_my_own_press(app, user_client, db):
    """되돌리기는 내가 보관한 것만 꺼낸다: 동료가 먼저 보관해 둔 것에는 나오지 않고, 그사이 다시 보관했으면 그대로 둔다."""
    from fastapi.testclient import TestClient

    _r, _p, s = _material(user_client, db)
    url, board = f"/research/candidates/{s.id}/shelf", {"referer": "http://testserver/research/candidates"}
    mine = user_client.post(url, data={"on": "1"}, headers=board, follow_redirects=False)
    form = _undo_form(user_client.get(mine.headers["location"]).text)
    assert list(form) == ["undo", "seen"]
    make_user(db, "other")
    other = TestClient(app)
    other.post("/login", data={"username": "other", "password": "pw1234"})
    late = other.post(url, data={"on": "1"}, headers=board, follow_redirects=False)  # 이미 보관한 것을 다시 누름
    assert "undo_id" not in late.headers["location"] and _undo_form(other.get(late.headers["location"]).text) is None
    other.post(url)
    other.post(url, data={"on": "1"})  # 꺼냈다가 다시 보관
    again = _all(db)[0].candidate_shelved_at
    r = user_client.post(url, data=form, headers=board, follow_redirects=False)
    assert nloc(r) == "/research/candidates?notice=candidate_shelf_kept" and _all(db)[0].candidate_shelved_at == again
    now = {"undo": "1", "seen": again.isoformat()}
    r = user_client.post(url, data=now, headers=board, follow_redirects=False)  # 때가 맞아도 마지막으로 고친 사람이 내가 아니다
    assert nloc(r) == "/research/candidates?notice=candidate_shelf_kept" and _all(db)[0].candidate_shelved_at == again
    r = other.post(url, data={"undo": "1"}, headers=board, follow_redirects=False)  # 보관한 때가 비었다
    assert nloc(r) == "/research/candidates?notice=candidate_shelf_kept" and _all(db)[0].candidate_shelved_at == again
    r = other.post(url, data=now, headers=board, follow_redirects=False)
    assert nloc(r) == "/research/candidates?notice=candidate_unshelved" and _all(db)[0].candidate_shelved_at is None


def test_memo_does_not_lose_what_someone_else_wrote(user_client, db, settings):
    _r, _p, s = _material(user_client, db)
    user_client.post(f"/research/candidates/{s.id}/memo", data={"memo": "먼저 쓴 글", "was": ""})
    user_client.post(f"/research/candidates/{s.id}/memo", data={"memo": "나중에 쓴 글", "was": ""})  # 먼저 쓴 글을 못 본 채 저장
    assert _all(db)[0].candidate_memo == "먼저 쓴 글\n나중에 쓴 글"
    assert "## 담당자 메모\n\n먼저 쓴 글" in (settings.knowledge_dir / "solutions" / str(s.id) / "card.md").read_text(encoding="utf-8")  # AI 대화가 읽는 사본에도
    user_client.post(f"/research/candidates/{s.id}/memo", data={"memo": "", "was": "먼저 쓴 글\n나중에 쓴 글"})
    assert _all(db)[0].candidate_memo == ""


def test_shelf_and_memo_only_for_materials(user_client, db):
    box = Solution(name="상자")
    db.add(box)
    db.commit()
    for path in ("shelf", "memo"):
        assert user_client.post(f"/research/candidates/{box.id}/{path}", data={"on": "1", "memo": "x"}).status_code == 404
    assert user_client.get(f"/research/candidates/{box.id}/preview").status_code == 404


# ---- 자료 한눈판 ----

def test_board_tabs_split_by_use(user_client, db):
    _r, _p, a = _material(user_client, db, "작은 설비 원격 점검")
    _material(user_client, db, "주차장 조명 교체", area="market")
    st = Strategy(title="2027년 방향")
    db.add(st)
    db.commit()
    user_client.post(f"/materials/strategy/{st.id}/add", data={"material_ids": a.id})
    page = user_client.get("/research/candidates").text
    assert "1곳에 씀" in page and page.index("시장 동향</span>") < page.index("기술 동향</span>")
    used, unused = (user_client.get(f"/research/candidates?show={x}").text for x in ("used", "unused"))
    assert "작은 설비 원격 점검" in used and "주차장 조명 교체" not in used and "주차장 조명 교체" in unused and "작은 설비 원격 점검" not in unused
    assert "작은 설비 원격 점검" in user_client.get("/research/candidates?q=2027년 방향").text  # 쓰인 곳 이름으로도 찾는다


def test_board_of_one_run_and_empty_board(user_client, db):
    assert "아직 담은 자료가 없어요." in user_client.get("/research/candidates").text
    run, _p, _a = _material(user_client, db, "작은 설비 원격 점검")
    _material(user_client, db, "주차장 조명 교체", days=3)
    page = user_client.get(f"/research/candidates?run={run.id}").text
    assert "작은 설비 원격 점검" in page and "주차장 조명 교체" not in page and "조사에서 나온 것만" in page


def test_run_and_board_show_the_same_flag(user_client, db, settings):
    """발굴 제안의 근거 상태도 두 화면이 같은 기준 하나를 쓴다 (materials.describe)."""
    run = finished_run(db, settings)
    tech = next(r for r in run.reports if r.area == "tech")
    sug = next(r for r in run.reports if r.kind == "suggest")
    tech.trends = [_trend("확인한 것"), _trend("못 본 것", url="https://b.example.test/2", opened=False)]
    from app.knowledge import KnowledgeMirror

    sug.suggestions = [{**sug.suggestions[0], "sources": [KnowledgeMirror(settings.knowledge_dir).rel_path(tech)]}]
    db.commit()
    assert "근거 2개 중 1개 본문 미확인" in user_client.get(f"/research/runs/{run.id}/read?item={sug.id}-suggestion-0").text  # 배지는 없어도 숨기지 않는다
    user_client.post(f"/research/runs/{run.id}/candidate", data={"source": "suggestion", "report_id": sug.id, "index": 0})
    for r, i in ((tech, 0), (tech, 1)):
        _pick(user_client, run, r, i)
    s = next(x for x in _all(db) if x.origin_item == "suggestion:0")
    assert "근거 2개 중 1개 본문 미확인" in user_client.get(f"/research/candidates/{s.id}/preview").text
    state = {i.name: i.state for i in materials.describe(db, _all(db)).values()}
    page = user_client.get(f"/research/runs/{run.id}").text
    for name, code in state.items():
        row = re.search(rf'<a class="r-i[^>]*><span title="{re.escape(name)}">.*?</a>', page, re.S).group(0)
        assert ('data-code="unopened"' in row) == (code == "unopened"), name
    assert state[s.name] == "ok" and set(state.values()) == {"ok", "unopened"}
    tech.trends = [_trend("못 본 것 하나", opened=False), _trend("못 본 것", opened=False)]
    db.commit()
    db.expire_all()
    assert 'data-code="unopened"' in user_client.get(f"/research/candidates/{s.id}/preview").text  # 모두 미확인이면 배지


# ---- 쓰기 ----

def _targets(db):
    c = Customer(name="예시고객")
    db.add(c)
    db.flush()
    rows = {"proposal": Proposal(title="예시 제안", customer_id=c.id), "strategy": Strategy(title="예시 방향"), "dept_opportunity": DeptOpportunity(code="D1", name="예시 공사")}
    db.add_all(rows.values())
    db.commit()
    return {k: v.id for k, v in rows.items()}


@pytest.mark.parametrize("kind", ["proposal", "strategy", "dept_opportunity"])
def test_use_panel_attaches_without_leaving_the_board(user_client, db, kind):
    ids = _targets(db)
    _r, _p, s = _material(user_client, db)
    part = user_client.get(f"/research/candidates/{s.id}/use?kind={kind}", headers=PANEL).text
    assert f'hx-post="/materials/{kind}/{ids[kind]}/add"' in part and "<html" not in part
    done = user_client.post(f"/materials/{kind}/{ids[kind]}/add", data={"material_ids": s.id, "back": "material"}, headers={**PANEL, "X-Used": f"{kind}:{ids[kind]}"}).text
    assert "<html" not in done and "붙어 있어요" in done and "쓰인 곳 1" in done and f'id="r-u-{s.id}" hx-swap-oob="true">1곳에 씀' in done
    assert f'hx-post="/materials/{kind}/{ids[kind]}/remove"' in done  # 되돌리기
    undone = user_client.post(f"/materials/{kind}/{ids[kind]}/remove", data={"material_id": s.id, "back": "material"}, headers={**PANEL, "X-Used": f"{kind}:{ids[kind]}"}).text
    assert "아직 쓰인 곳이 없어요." in undone and "/remove" not in undone


def test_use_works_without_script_on_the_detail_page(user_client, db):
    ids = _targets(db)
    _r, _p, s = _material(user_client, db)
    page = user_client.get(f"/research/candidates/{s.id}").text
    assert f'href="/research/candidates/{s.id}?use=proposal"' in page and '<details class="ns-form" id="ns-use">' in page
    page = user_client.get(f"/research/candidates/{s.id}?use=strategy").text
    assert '<details class="ns-form" id="ns-use" open>' in page and f'action="/materials/strategy/{ids["strategy"]}/add"' in page and "hx-post=\"/materials" not in page


def test_use_tabs_wait_for_the_screens_that_take_materials(user_client, db, monkeypatch):
    """눌러도 아무 일이 없는 탭과 단추는 두지 않는다. 그 화면이 자료를 받게 되면 ontology 한 줄로 켠다."""
    _targets(db)
    _r, _p, s = _material(user_client, db)
    monkeypatch.setattr(ontology, "MATERIAL_PICKS_ON", {"proposal", "strategy", "dept_opportunity"})
    monkeypatch.setattr(ontology, "MATERIAL_NEW", {})
    part = user_client.get(f"/research/candidates/{s.id}/use").text
    assert "신규 사업" not in part and "새 제안 만들기" not in part
    monkeypatch.setattr(ontology, "MATERIAL_PICKS_ON", {*ontology.MATERIAL_PICKS})
    monkeypatch.setattr(ontology, "MATERIAL_NEW", {"proposal": "/proposals/new?material_id={id}"})
    part = user_client.get(f"/research/candidates/{s.id}/use").text
    assert "신규 사업" in part and f'href="/proposals/new?material_id={s.id}"' in part
    assert [k for k in re.findall(r"\?use=(\w+)", part)] == list(ontology.MATERIAL_PICKS)


def test_use_search_appears_only_when_there_are_more(user_client, db):
    _targets(db)
    _r, _p, s = _material(user_client, db)
    assert "이름으로 찾기" not in user_client.get(f"/research/candidates/{s.id}/use?kind=strategy").text
    db.add_all([Strategy(title=f"방향 {i}") for i in range(6)])
    db.commit()
    part = user_client.get(f"/research/candidates/{s.id}/use?kind=strategy").text
    assert "이름으로 찾기" in part and part.count("<li>") == 5
    part = user_client.get(f"/research/candidates/{s.id}/use?kind=strategy&uq=예시").text
    assert part.count("<li>") == 1 and "이름으로 찾기" in part


def test_uses_of_another_team_hide_the_name(app, db, user_client):
    from app.models import Team

    team = Team(name="다른 팀")
    db.add(team)
    db.flush()
    _r, _p, s = _material(user_client, db)
    c = Customer(name="예시고객")
    db.add(c)
    db.flush()
    p = Proposal(title="다른 팀 제안", customer_id=c.id, team_id=team.id)
    db.add(p)
    db.commit()
    mine = Team(name="우리 팀")
    db.add(mine)
    db.flush()
    from app.models import User

    db.query(User).filter_by(username="kim").one().team_id = mine.id
    materials.attach(db, "proposal", p.id, [s.id], None)
    db.commit()
    part = user_client.get(f"/research/candidates/{s.id}/preview").text
    assert "다른 팀 기록" in part and "다른 팀 제안" not in part


def test_text_from_the_web_is_escaped(user_client, db):
    run, rep = _run(db, {"headline": "<script>x</script>", "summary": "<b>굵게</b>", "needs_check": [], "sources": [{"title": "<i>t</i>", "url": "javascript:alert(1)"}]})
    _pick(user_client, run, rep)
    s = _all(db)[0]
    for url in (f"/research/runs/{run.id}/read?item={rep.id}-trend-0", "/research/candidates", f"/research/candidates/{s.id}/preview", f"/research/candidates/{s.id}"):
        page = user_client.get(url).text
        assert "<script>x" not in page and "<b>굵게" not in page and "<i>t</i>" not in page and 'href="javascript' not in page, url


def test_pages_need_login(client, db):
    run, rep = _run(db, _trend("가"))
    for url in (f"/research/runs/{run.id}/read?item={rep.id}-trend-0", "/research/candidates/1/preview", "/research/candidates/1/use"):
        assert client.get(url, follow_redirects=False).status_code in (303, 401)


def test_notices_exist():
    for code in ("candidate_joined", "candidate_unpicked", "candidate_unpick_kept", "candidate_shelved", "candidate_unshelved"):
        assert notices.lookup(code) is not None


def test_board_query_count_does_not_grow(user_client, db, app):
    from sqlalchemy import event

    def count(url):
        n = []
        hook = lambda *a: n.append(1)  # noqa: E731
        event.listen(app.state.engine, "before_cursor_execute", hook)
        try:
            assert user_client.get(url).status_code == 200
        finally:
            event.remove(app.state.engine, "before_cursor_execute", hook)
        return len(n)

    _material(user_client, db, "첫 자료")
    count("/research/candidates")
    few = count("/research/candidates")
    run, rep = _run(db, *[_trend(f"{w} 이야기", url=f"https://d.example.test/{i}") for i, w in enumerate("가나다라마바사아자차")])
    for i in range(10):
        _pick(user_client, run, rep, i, choice="new")
    assert count("/research/candidates") <= few + 2
