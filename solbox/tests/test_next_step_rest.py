"""직관성 개선 PR 4 (2027-01-01): 고객·파트너·활동 기록·올린 파일·사업 모델·사업 방향의 띠, 사업 모델에서 영업기회 만들기. 이름은 모두 지어낸 것이다."""
from datetime import date

from sqlalchemy import select

from app.models import BM, Activity, CustomerNeed, Intake, Opportunity, Partner, Solution, Strategy
from tests.test_next_step_screens import _blue, _fields, _opp, _strip, world  # noqa: F401  (world 는 고정 장치)


def _page(w, url):
    r = w["me"].get(url)
    assert r.status_code == 200, url
    return r.text


def test_customer_strip_goes_from_record_to_need_to_opportunity(world, db):
    c = world["customer"]
    url = f"/customers/{c.id}"
    page = _page(world, url)
    assert _blue(page) == [("a", f"/activities/new?customer_id={c.id}")] and "영업기회 만들기" in _strip(page)
    n = CustomerNeed(customer_id=c.id, content="전기료")
    db.add(n)
    db.commit()
    page = _page(world, url)
    assert _blue(page) == [("a", f"/opportunities/new?customer_id={c.id}&need_id={n.id}")] and f"/activities/new?customer_id={c.id}" in _strip(page)
    o = _opp(db, world)
    page = _page(world, url)
    assert _blue(page) == [("a", f"/opportunities/{o.id}")] and "1건" in _strip(page) and f"/activities/new?customer_id={c.id}" in _strip(page)
    _opp(db, world, name="둘째")
    href = _blue(_page(world, url))[0][1]
    listed = _page(world, href)
    assert "가나시 태양광" in listed and "둘째" in listed


def test_customer_strip_never_counts_what_the_viewer_cannot_see(world, db):
    _opp(db, world, by="sechan", name="비밀 사업")
    page = _page(world, f"/customers/{world['customer'].id}")
    assert "비밀 사업" not in page and "진행 중인 영업기회" not in _strip(page)
    again = world["me"].post(f"/customers/{world['customer'].id}/same-company", data={"partner_id": "9999"})  # 저장이 막혀 다시 그린 화면
    assert "진행 중인 영업기회" not in _strip(again.text)


def test_partner_strip_registers_and_shows_solutions(world, db):
    p = Partner(name="다라에너지")
    db.add(p)
    db.commit()
    page = _page(world, f"/partners/{p.id}")
    assert _blue(page) == [("a", f"/solutions/new?partner_id={p.id}")] and "제안 만들기" not in _strip(page)
    s = Solution(name="충전기", partner_id=p.id, stage="tapping")
    db.add(s)
    db.commit()
    assert _blue(_page(world, f"/partners/{p.id}")) == [("a", f"/proposals/new?solution_id={s.id}")]  # 솔루션이 있으면 제안으로 이어진다
    db.add(Solution(name="저장 장치", partner_id=p.id, stage="boxed"))
    db.commit()
    assert "partner_id" in _strip(_page(world, f"/partners/{p.id}"))
    assert "저장 장치" in _page(world, f"/solutions?view=table&partner_id={p.id}")


def test_intake_leads_to_the_solution_it_made(world, db):
    it = Intake(created_by_id=world["hana"].id, status="applied", note="소개서")
    db.add(it)
    db.commit()
    page = _page(world, f"/intake/{it.id}")
    assert _blue(page) == [("a", "/intake/new")]
    s = Solution(name="새 충전기", origin_type="intake", origin_id=it.id)
    db.add(s)
    db.commit()
    page = _page(world, f"/intake/{it.id}")
    assert _blue(page) == [("a", f"/solutions/{s.id}")] and 'href="/intake/new"' in _strip(page)
    assert "관심 있을 고객에게 먼저 물어봐요" in _strip(_page(world, f"/solutions/{s.id}"))


def test_strategy_strip(world, db):
    s = Strategy(title="태양광 먼저")
    db.add(s)
    db.commit()
    assert f'class="button primary" href="/initiatives/new?strategy_id={s.id}"' in _strip(_page(world, f"/strategies/{s.id}"))


# ---- 사업 모델에서 영업기회 만들기 ----

def _bm(db, w, **kw):
    b = BM(**{"name": "주차장 임대", "business_type": "lease", **kw})
    b.solutions = [w["solution"]]
    db.add(b)
    db.commit()
    return b


def test_bm_makes_an_opportunity_filled_and_linked(world, db):
    b = _bm(db, world)
    page = _page(world, f"/bms/{b.id}")
    assert _blue(page) == [("a", f"/opportunities/new?from_bm_id={b.id}")]
    page = _page(world, f"/opportunities/new?from_bm_id={b.id}")
    form = _fields(page, "/opportunities")
    assert (form["bm_id"], form["from_bm_id"], form["solution_ids"]) == ([str(b.id)], [str(b.id)], [str(world["solution"].id)])
    data = {**form, "name": "가나시 주차장", "customer_id": world["customer"].id}
    first = world["me"].post("/opportunities", data=data, follow_redirects=False)
    again = world["me"].post("/opportunities", data=data, follow_redirects=False)  # 두 번 눌러도 하나
    assert first.status_code == again.status_code == 303
    o = db.scalars(select(Opportunity)).one()
    assert (o.bm_id, o.business_types, [s.id for s in o.solutions]) == (b.id, "lease", [world["solution"].id])
    page = _page(world, f"/opportunities/new?from_bm_id={b.id}")  # 이미 있어도 막지 않는다: 여러 고객에게 같은 사업 모델로
    r = world["me"].post("/opportunities", data={**_fields(page, "/opportunities"), "name": "둘째 고객", "customer_id": world["customer"].id}, follow_redirects=False)
    assert r.status_code == 303 and len(db.scalars(select(Opportunity)).all()) == 2


def test_a_missing_bm_is_the_same_as_none(world, db):
    page = _page(world, "/opportunities/new?from_bm_id=9999")
    assert "from_bm_id" not in page
    form = _fields(page, "/opportunities")
    r = world["me"].post("/opportunities", data={**form, "name": "가", "customer_id": world["customer"].id, "from_bm_id": "9999"})
    assert r.status_code == 400 and db.scalars(select(Opportunity)).all() == []


def test_new_business_keeps_its_own_steps(world, db):
    b = _bm(db, world, name="새 구독", kind="new", dev_stage="idea")
    strip = _strip(_page(world, f"/bms/{b.id}"))
    assert "/opportunities/new" not in strip and 'data-next="stage"' in strip  # 영업기회가 아니라 개발 단계를 하나씩


def test_only_ready_solutions_are_offered(world, db):
    """막 접수했거나 멈춘 솔루션에는 "제안 만들기"를 권하지 않는다: 솔루션 상세와 미리보기, 파트너 상세 (2027-01-01 다섯 번째 채점). 제안에서 직접 고르는 것은 막지 않는다."""
    p = Partner(name="가상 파트너")
    db.add(p)
    db.flush()
    new, held, ready = (Solution(name=n, partner_id=p.id, stage=s) for n, s in (("가 접수", "intake"), ("나 보류", "hold"), ("다 준비", "boxed")))
    db.add(held)
    db.commit()
    page = _page(world, f"/partners/{p.id}")
    assert "모두 멈춘 솔루션이에요" in _strip(page) and _blue(page) == [("a", f"/solutions/{held.id}")] and "/proposals/new?solution_id" not in page
    db.add(new)
    db.commit()
    page = _page(world, f"/partners/{p.id}")
    assert "관심 있을 고객에게 먼저 물어봐요" in _strip(page) and _blue(page) == [("a", f"/solutions/{new.id}")] and "/proposals/new?solution_id" not in page
    for s in (new, held):
        assert "제안 만들기" not in world["me"].get(f"/solutions/{s.id}/preview").text
    page = _page(world, f"/solutions/{new.id}")
    assert _blue(page) == [("a", f"/activities/new?solution_id={new.id}")] and "관심 있을 고객에게 먼저 물어봐요" in _strip(page)
    assert "가 접수" in world["me"].get(f"/activities/new?solution_id={new.id}").text
    main = page.split("<main", 1)[1]
    assert main.count(f'href="/activities/new?solution_id={new.id}"') == 1  # 같은 버튼은 한 화면에 하나
    db.add(ready)
    db.commit()
    page = _page(world, f"/partners/{p.id}")
    assert _blue(page) == [("a", f"/proposals/new?solution_id={ready.id}")] and "&#34;다 준비&#34;로 제안해요" in _strip(page) and "솔루션 3개" in _strip(page)
    ready2 = Solution(name="라 준비", partner_id=p.id, stage="survey")
    db.add(ready2)
    db.commit()
    page = _page(world, f"/partners/{p.id}")
    part = page.split('id="solutions"', 1)[1].split("</section>", 1)[0]
    assert part.count(">제안 만들기</a>") == 2 and max(part.index("다 준비"), part.index("라 준비")) < part.index("가 접수") < part.index("나 보류")  # 제안할 수 있는 것이 위
    assert ">제안 만들기</a>" in world["me"].get(f"/solutions/{ready.id}/preview").text
