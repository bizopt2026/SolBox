"""다듬기(2026-12-08): 영업기회 상세의 다음 동작(주 버튼)."""
from app.models import Customer, Opportunity, Proposal


def _primary(page):
    """다음 할 일 띠의 파란 버튼 (쪽에서 처음 나오는 꽉 찬 버튼)."""
    return page.split('class="button primary"', 1)[1].split("</a>", 1)[0].split("</button>", 1)[0]


def test_opportunity_primary_continues_unfinished_proposal(db, user_client):
    cust = Customer(name="한빛공사")
    opp = Opportunity(name="한빛 PoC", customer=cust, next_step="")
    db.add_all([cust, opp])
    db.commit()
    assert "제안 만들기" in _primary(user_client.get(f"/opportunities/{opp.id}").text)  # 제안 건이 없으면 새로 만들기

    db.add(Proposal(title="끝난 제안", customer=cust, opportunity=opp, status="deck"))
    db.commit()
    page = user_client.get(f"/opportunities/{opp.id}").text  # 제안서를 끝낸 건만 있으면 또 만들라고 하지 않고 다음 단계로 (직관성 개선 2027-01-01)
    assert "제안 중으로 바꾸기" in _primary(page) and "+ 제안 만들기" in page

    open_ = Proposal(title="진행 중 제안", customer=cust, opportunity=opp, status="directions")
    db.add(open_)
    db.commit()
    prim = _primary(user_client.get(f"/opportunities/{opp.id}").text)
    assert f'href="/proposals/{open_.id}"' in prim and "제안 이어 하기" in prim
    opp.next_step = "견적 보내기"  # 적어 둔 할 일이 있으면 그것이 먼저이고, 만들던 제안은 옆 버튼에 남는다 (2027-01-01)
    db.commit()
    page = user_client.get(f"/opportunities/{opp.id}").text
    assert "끝내고 다음 할 일 적기" in _primary(page) and f'<a class="button" href="/proposals/{open_.id}">제안 이어 하기</a>' in page
