"""직관성 개선 (2027-01-01): 파트너·사업 모델·리서치 자료 상세의 할 일 하나, 빈 카드 없음, "더 보기". 이름은 모두 지어낸 것이다."""
import re

import pytest

from app.ai import gate
from app.models import BM, Partner, Solution
from tests.test_next_step_screens import _blue, _opp, _strip, world  # noqa: F401  (world 는 고정 장치)
from tests.test_research_screen import _material, _targets, _trend, _run, _pick, _all


def _page(w, url):
    r = w["me"].get(url)
    assert r.status_code == 200, url
    return r.text


def _posts(page, action):
    """파란 버튼이 띠의 이 폼 하나뿐이다"""
    return _blue(page) == [("button", "")] and f'<form method="post" action="{action}"' in _strip(page)


def _split(page):
    """(처음부터 보이는 글, "더 보기" 안의 글)"""
    head, mark, rest = page.partition('id="more"')
    assert mark and '<details class="formsec more-fold" id="more" open' not in page
    fold = rest.split('<aside class="daside"')[0]
    return head + rest[len(fold):], fold


# ---- 파트너 ----

def test_partner_goes_from_solution_to_proposal(world, db):
    p = Partner(name="다라에너지")
    db.add(p)
    db.commit()
    page = _page(world, f"/partners/{p.id}")
    new = f"/solutions/new?partner_id={p.id}"
    assert _blue(page) == [("a", new)] and page.count(f'href="{new}"') == 1  # 같은 버튼을 두 번 두지 않는다
    s = Solution(name="충전기", partner_id=p.id, stage="tapping")
    db.add(s)
    db.commit()
    page = _page(world, f"/partners/{p.id}")
    assert _blue(page) == [("a", f"/proposals/new?solution_id={s.id}")] and new in _strip(page)
    assert "충전기" in _page(world, f"/proposals/new?solution_id={s.id}")
    db.add(Solution(name="저장 장치", partner_id=p.id, stage="tapping"))
    db.commit()
    page = _page(world, f"/partners/{p.id}")
    assert _blue(page) == [("a", "#solutions")]  # 여럿이면 같은 화면의 솔루션 줄로 (새 모양 2027-01-01)
    listed = page.split('id="solutions"')[1].split("</section>")[0]
    for row in p.solutions:
        assert row.name in listed and f'href="/proposals/new?solution_id={row.id}"' in listed


def test_partner_counts_only_solutions_not_research_materials(world, db):
    p = Partner(name="다라에너지")
    db.add(p)
    db.commit()
    _r, _p, m = _material(world["me"], db)
    m.partner_id = p.id
    db.commit()
    assert _blue(_page(world, f"/partners/{p.id}")) == [("a", f"/solutions/new?partner_id={p.id}")]


def test_partner_folds_what_is_seldom_read(world, db):
    p = Partner(name="다라에너지")
    db.add(p)
    db.commit()
    page = _page(world, f"/partners/{p.id}")
    top, fold = _split(page)
    assert "AI와 대화" in fold and "AI와 대화" not in top and "기록 정보" in fold
    assert "담당자" in top and 'href="/intake/new"' in top and 'class="card related stack"' not in page  # 다른 기록으로 이어진 것이 없으면 빈 카드를 두지 않는다


# ---- 사업 모델 ----

def _new(db, w, **kw):
    b = BM(**{"name": "새 구독", "kind": "new", "dev_stage": "idea", "created_by_id": w["hana"].id, **kw})
    db.add(b)
    db.commit()
    return b


IDEA = {"name": "임대형", "summary": "월 요금", "solution_ids": [], "business_type": "lease", "target_customers": "공장", "revenue_model": "월 요금", "need_ids": [], "rationale": "부담이 적다"}


def test_new_business_asks_for_a_draft_first(world, db):
    b = _new(db, world)
    page = _page(world, f"/bms/{b.id}")
    assert _posts(page, f"/bms/{b.id}/ideas") and f"/bms/{b.id}/edit" in _strip(page)
    assert page.count("AI 초안 받기</button>") == 1 and 'id="ai-ideas"' not in page
    r = world["me"].post(f"/bms/{b.id}/ideas", follow_redirects=False)
    assert r.status_code == 303
    page = _page(world, f"/bms/{b.id}")
    assert 'data-next="making"' in _strip(page) and _blue(page) == [] and 'id="ai-ideas"' in page


def test_new_business_says_write_it_yourself_when_ai_is_off(world, db, monkeypatch):
    monkeypatch.setattr(gate, "ai_is_off", lambda request: True)
    b = _new(db, world)
    page = _page(world, f"/bms/{b.id}")
    assert _blue(page) == [("a", f"/bms/{b.id}/edit")] and "AI 초안 받기" not in page
    b.ideas = [IDEA]
    db.commit()
    assert 'data-next="choose"' in _strip(_page(world, f"/bms/{b.id}"))  # 이미 받은 초안은 AI 가 꺼져 있어도 고른다


def test_new_business_with_drafts_is_chosen_line_by_line(world, db):
    b = _new(db, world, ideas=[IDEA, {**IDEA, "name": "구독형"}])
    page = _page(world, f"/bms/{b.id}")
    assert _blue(page) == [] and 'id="ai-ideas"' in page and page.count("이 초안 쓰기</button>") == 2
    assert world["me"].post(f"/bms/{b.id}/ideas/0/apply", follow_redirects=False).status_code == 303
    assert 'data-next="stage"' in _strip(_page(world, f"/bms/{b.id}"))


def test_new_business_moves_one_stage_at_a_time_then_becomes_a_model(world, db):
    b = _new(db, world, summary="지붕을 빌려 쓴다")
    for stage in ("review", "pilot", "launch"):
        page = _page(world, f"/bms/{b.id}")
        assert _posts(page, f"/bms/{b.id}/stage") and f'name="stage" value="{stage}"' in _strip(page)
        world["me"].post(f"/bms/{b.id}/stage", data={"stage": stage})
        db.expire_all()
        assert db.get(BM, b.id).dev_stage == stage
    page = _page(world, f"/bms/{b.id}")
    assert _posts(page, f"/bms/{b.id}/launch") and page.count("사업 모델로 옮기기") == 1
    world["me"].post(f"/bms/{b.id}/launch")
    assert _blue(_page(world, f"/bms/{b.id}")) == [("a", f"/opportunities/new?from_bm_id={b.id}")]


def test_dropped_business_offers_nothing_blue_and_an_old_one_without_a_stage_still_opens(world, db):
    b = _new(db, world, summary="지붕", dev_stage="dropped")
    page = _page(world, f"/bms/{b.id}")
    assert 'data-next="dropped"' in _strip(page) and _blue(page) == []
    old = _new(db, world, name="옛 기록", summary="지붕", dev_stage=None)
    assert 'name="stage" value="review"' in _strip(_page(world, f"/bms/{old.id}"))


def test_running_model_shows_its_numbers_only_when_there_are_some(world, db):
    b = BM(name="주차장 임대", business_type="lease")
    db.add(b)
    db.commit()
    page = _page(world, f"/bms/{b.id}")
    assert "진행 중 영업기회" not in page and "삭제할 수 없" not in page
    top, fold = _split(page)
    assert "변경 이력" in fold and "AI와 대화" in fold and "변경 이력" not in top
    _opp(db, world, bm_id=b.id)
    page = _page(world, f"/bms/{b.id}")
    assert "진행 중 영업기회" in page


def test_a_hidden_opportunity_never_wakes_the_numbers(world, db):
    b = BM(name="주차장 임대", business_type="lease")
    db.add(b)
    db.commit()
    _opp(db, world, by="sechan", name="비밀 사업", bm_id=b.id)
    page = _page(world, f"/bms/{b.id}")
    assert "비밀 사업" not in page and "진행 중 영업기회" not in page


# ---- 리서치 자료 ----

def test_material_shows_what_it_says_first_and_one_blue_button(world, db):
    _r, _p, s = _material(world["me"], db)
    page = _page(world, f"/research/candidates/{s.id}")
    assert _blue(page) == [("summary", "")]
    assert "쓸 곳 고르기" in _strip(page) and ">쓰기</" not in page
    top, fold = _split(page)
    assert top.index("<h3>내용</h3>") < top.index("<h3>나온 조사")
    assert "쓰인 곳" not in top.split("<h3>내용</h3>")[0]
    for name in ("등록한 글", "보관하기"):
        assert name in fold and name not in top


def test_material_opens_the_place_picker_in_the_strip(world, db):
    ids = _targets(db)
    _r, _p, s = _material(world["me"], db)
    url = f"/research/candidates/{s.id}"
    assert '<details class="ns-form" id="ns-use">' in _page(world, url)
    page = _page(world, f"{url}?use=proposal")
    assert '<details class="ns-form" id="ns-use" open>' in page
    r = world["me"].post(f"/materials/proposal/{ids['proposal']}/add", data={"material_ids": s.id, "back": "material"}, follow_redirects=False)
    assert r.status_code == 303
    page = _page(world, url)
    assert _strip(page) == "" and re.search(r"<h3>쓰인 곳.{0,40}1", page, re.S) and "쓸 곳 고르기" in page  # 쓰는 자료에는 할 일을 권하지 않는다 (새 모양 2027-01-01)


@pytest.mark.parametrize("opened,url,label", [(False, "https://a.example.test/1", "본문 미확인"), (True, "", "출처 없음")])
def test_material_keeps_the_unchecked_mark_in_sight(world, db, opened, url, label):
    run, rep = _run(db, _trend("확인 못 한 이야기", url=url, opened=opened))
    _pick(world["me"], run, rep)
    s = next(x for x in _all(db) if x.name == "확인 못 한 이야기")
    top, _fold = _split(_page(world, f"/research/candidates/{s.id}"))
    assert label in top


def test_shelved_material_is_taken_out_again(world, db):
    _r, _p, s = _material(world["me"], db)
    url = f"/research/candidates/{s.id}"
    world["me"].post(f"{url}/shelf", data={"on": "1"})
    page = _page(world, url)
    assert _posts(page, f"{url}/shelf") and "보관하기</button>" not in page
    world["me"].post(f"{url}/shelf")
    db.expire_all()
    assert db.get(Solution, s.id).candidate_shelved_at is None


def test_material_redrawn_after_an_upload_keeps_its_strip_and_the_message(world, db):
    run, rep = _run(db, _trend("확인 못 한 이야기", opened=False))
    _pick(world["me"], run, rep)
    s = next(x for x in _all(db) if x.name == "확인 못 한 이야기")
    up = {"data": {"kind": "intro"}, "files": {"files": ("소개.txt", "가나다".encode())}}
    world["me"].post(f"/solutions/{s.id}/files", **up)
    r = world["me"].post(f"/solutions/{s.id}/files", **up)  # 같은 파일을 다시 올리면 안내와 함께 다시 그린다
    top, _fold = _split(r.text)
    assert "이미 같은 내용의 자료가 있어" in top and "쓸 곳 고르기" in _strip(r.text) and "본문 미확인" in top and "소개.txt" in top
