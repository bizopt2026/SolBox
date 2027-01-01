"""프로젝트·파트너·고객 니즈 상세의 새 모양 (2027-01-01): 솔루션을 그 자리에서 고르기, 수주한 뒤 남은 일, 고객이 말한 글 먼저, 목록에서 바로 만들기."""
from datetime import date, datetime

from app.models import Contract, CustomerNeed, Partner, Project, Solution
from tests.test_next_step_screens import _blue, _opp, _strip, _text, world  # noqa: F401


def test_pick_a_solution_on_the_partner_page(db, world):
    p = Partner(name="가나 솔루션", created_by_id=world["hana"].id)
    db.add(p)
    db.flush()
    a, b = Solution(name="지붕", partner_id=p.id, stage="tapping"), Solution(name="로봇", partner_id=p.id, stage="tapping")
    c = Solution(name="조사한 센서", partner_id=p.id, candidate_since=datetime(2027, 1, 1))
    db.add_all([a, b, c])
    db.commit()
    html = world["me"].get(f"/partners/{p.id}").text
    assert 'href="#solutions"' in _strip(html) and len(_blue(html)) == 1  # 다른 화면으로 가지 않는다
    rows = html.split('id="solutions"')[1].split("</section>")[0]
    assert all(f'href="/proposals/new?solution_id={x.id}"' in rows for x in (a, b)) and f"solution_id={c.id}" not in rows  # 리서치 자료로는 제안을 시작하지 않는다
    b.partner_id = None
    db.commit()
    html = world["me"].get(f"/partners/{p.id}").text
    assert "제안 만들기" in _strip(html) and html.count(f"/proposals/new?solution_id={a.id}") == 1  # 하나면 띠에만


def test_partner_contract_is_a_row_on_the_left(db, world):
    p = Partner(name="가나 솔루션", created_by_id=world["hana"].id)
    db.add(p)
    db.flush()
    db.add(Contract(name="공동 사업 협약", partner_id=p.id, status="reviewing", created_by_id=world["hana"].id))
    db.commit()
    html = world["me"].get(f"/partners/{p.id}").text
    left = html.split('<div class="dmain">')[1].split("<aside")[0]
    assert "공동 사업 협약" in left and html.count(">공동 사업 협약</a>") == 1 and "아직 솔루션이 없어요" in left and "활동 기록 쓰기" in html


def test_project_shows_what_is_left_after_the_win_only_to_who_sees_it(db, world):
    j = Project(name="지붕 구축", customer_id=world["customer"].id, created_by_id=world["hana"].id, memo="열쇠는 관리실에")
    db.add(j)
    db.flush()
    o = _opp(db, world, name="지붕 사업", stage="won", project_id=j.id, next_step="")
    html = world["me"].get(f"/projects/{j.id}").text
    left = html.split('<div class="dmain">')[1].split("<aside")[0]
    assert "이어서 할 것" in left and 'data-task="date"' in left and 'data-task="project"' not in left  # 프로젝트는 이 화면이다
    assert "열쇠는 관리실에" in html.split('id="more"')[1] and "열쇠는" not in left
    o.won_approved_on = date(2027, 1, 2)
    db.commit()
    other = world["other"].get(f"/projects/{j.id}")
    assert other.status_code != 200 or ("지붕 사업" not in other.text and 'id="win"' not in other.text)  # 볼 수 없는 수주의 일은 없는 것과 같다


def test_need_says_the_customers_words_first_and_folds_the_reason(db, world):
    n = CustomerNeed(customer_id=world["customer"].id, content="그늘이 없어요.\n전기도 쓰고 싶어요.")
    db.add(n)
    db.commit()
    html = world["me"].get(f"/needs/{n.id}").text
    assert "전기도 쓰고 싶어요." in html.split('class="need-say"')[1].split("</p>")[0] and len(_blue(html)) == 1
    page = world["me"].get("/needs").text
    make = f"/opportunities/new?customer_id={world['customer'].id}&amp;need_id={n.id}"
    assert f'href="{make}"' in page
    n.content, n.opportunity_id = "한 줄", _opp(db, world).id
    db.commit()
    html, page = world["me"].get(f"/needs/{n.id}").text, world["me"].get("/needs").text
    assert 'class="need-say"' not in html and "영업기회로 만듦" in html and make not in page  # 제목과 같은 글을 또 적지 않는다
