"""버튼 위계: 수정은 보조 모양의 링크, 삭제는 위험 모양, 저장·만들기는 주 동작."""
import re

from app.models import Solution


def test_detail_head_orders_delete_edit_then_primary_in_title_row(user_client, db):
    s = Solution(name="AI 에너지 절감", created_by_id=1)
    db.add(s)
    db.commit()
    html = user_client.get(f"/solutions/{s.id}").text
    head = re.search(r'<header class="page-header detail">(.*?)</header>', html, re.S).group(1)
    assert "<h1>AI 에너지 절감</h1>" in head and "badge" not in head.split("<h1>")[1].split("</h1>")[0]  # 단계는 단계 막대가 보여 준다 (재비평 F10)
    # 제목 줄에는 고치기만, 지우기는 "더 보기" 의 맨 끝 (새 모양 2027-01-01)
    assert f'class="button ghost" href="/solutions/{s.id}/edit">고치기' in head and "danger" not in head
    assert f'data-confirm-post="/solutions/{s.id}/delete"' in html.split('id="more"')[1]
    assert "primary" not in head and html.index("</header>", html.index('class="page-header detail"')) < html.index('class="button primary"')  # 다음 동작은 제목 줄 밑의 띠에 (직관성 개선 2027-01-01)


def test_forms_have_one_primary_button(user_client):
    html = user_client.get("/customers/new").text
    assert html.count('class="primary"') == 1
    assert 'class="primary">고객 만들기' in html


def test_run_now_is_primary_on_research_settings(admin_client, worker_on):
    assert 'class="primary">지금 조사' in admin_client.get("/admin/research").text


def test_each_form_has_exactly_one_primary(user_client, db):
    from app.models import Customer
    s = Solution(name="S", created_by_id=1)
    db.add_all([s, Customer(name="C")])
    db.commit()
    for url in ("/customers/new", f"/solutions/{s.id}/edit", "/activities/new", "/proposals/new"):
        html = user_client.get(url).text
        card = re.search(r'<form[^>]*class="(?:card stack|form-page)(?: [^"]*)?".*?</form>', html, re.S).group(0)
        assert card.count('class="primary"') + card.count(' primary"') == 1, url
    from fastapi.testclient import TestClient
    login = TestClient(user_client.app).get("/login").text
    assert login.count('class="primary"') == 1


def test_chat_section_leaves_the_primary_to_the_strip(user_client, db, settings, worker_on):
    from tests.conftest import refining_proposal
    p = refining_proposal(db, settings)
    page = lambda: user_client.get(f"/proposals/{p.id}").text  # noqa: E731
    strip = lambda: re.search(r'<section class="nextstep.*?</section>', page(), re.S).group(0)  # noqa: E731
    chat = lambda: re.search(r'<details class="card section" id="chat".*?</details>', user_client.get(f"/proposals/{p.id}").text, re.S).group(0)
    before = chat()
    assert "primary" not in before and "구성안 만들기" not in before and strip().count("button primary") == 1 and "구성안 만들기</button>" in strip()
    p.outline = {"title": "t", "slides": [{"kind": "cover", "title": "표지"}]}
    db.commit()
    after = chat()
    assert "primary" not in after and ">보내기</button>" in after and strip().count("button primary") == 1
