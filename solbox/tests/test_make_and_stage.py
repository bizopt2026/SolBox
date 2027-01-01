"""다섯 번째 채점에서 나온 고침 (2027-01-01, 모양 규칙 7-10): 단계 바꾸기, 고객이 없을 때의 말, 솔루션이 없을 때의 제안 만들기."""
import re

import pytest

from app.models import Activity, BM, Customer, CustomerNeed, Opportunity, Project, Proposal, Solution
from tests.conftest import make_user
from tests.css_tokens import resolved


def _path(html: str) -> tuple[str, str, str]:
    """(단계 이름들, 다음 칸 버튼, 다른 단계로 바꾸기)."""
    block = html.split('class="stage-path"')[1].split('class="dgrid')[0]
    near, other = block.split("</ol>")[1].split('class="stage-other"')
    return block.split("</ol>")[0], near, other.split("</form>")[0]


def _opp(db, stage="discovery", **kw):
    c = Customer(name="가나시")
    db.add(c)
    db.flush()
    o = Opportunity(name="가나시 주차장", customer_id=c.id, stage=stage, **kw)
    db.add(o)
    db.commit()
    return o


def _labels(block: str) -> list[str]:
    return re.findall(r'<(?:button|a)[^>]*class="button"[^>]*>([^<]+)<', block)


# ---- 단계 바꾸기 ----

@pytest.mark.parametrize("stage,after,others", [
    ("discovery", "제안 중으로 바꾸기", ["협상으로 바꾸기", "수주로 바꾸기", "실패로 바꾸기", "보류로 바꾸기"]),
    ("proposing", "협상으로 바꾸기", ["발굴로 바꾸기", "수주로 바꾸기", "실패로 바꾸기", "보류로 바꾸기"]),
])
def test_only_the_next_step_has_a_button_under_the_path(user_client, db, stage, after, others):
    o = _opp(db, stage)
    line, near, other = _path(user_client.get(f"/opportunities/{o.id}").text)
    assert "<button" not in line and "<a " not in line and _labels(near) == [after] and _labels(other) == others
    assert f'action="/opportunities/{o.id}/stage"' in near and f'name="seen" value="{stage}"' in near and "data-confirm-step" not in near


def test_won_opens_the_screen_to_fill_in(user_client, db):
    o = _opp(db, "negotiating", next_step="견적 보내기")
    html = user_client.get(f"/opportunities/{o.id}").text
    _line, near, other = _path(html)
    assert f'<a class="button" href="/opportunities/{o.id}/close?to=won"' in near + html.split('class="nextstep')[1].split("</section>")[0].replace("button primary", "button")
    assert f'href="/opportunities/{o.id}/close?to=lost"' in other and 'value="lost"' not in other


def test_the_path_does_not_repeat_the_blue_button(user_client, db):
    o = _opp(db)
    db.add_all([Solution(name="태양광"), Proposal(customer_id=o.customer_id, opportunity_id=o.id, status="deck")])
    db.commit()
    html = user_client.get(f"/opportunities/{o.id}").text
    strip = html.split('class="nextstep')[1].split("</section>")[0]
    _line, near, other = _path(html)
    assert ("제안 중으로 바꾸기" in strip) != ("제안 중으로 바꾸기" in near) and "제안 중으로 바꾸기" not in other
    assert html.count(">제안 중으로 바꾸기<") == 1


def test_solution_and_new_business_change_the_same_way(user_client, db):
    s, b = Solution(name="태양광", stage="tapping"), BM(name="구독", kind="new", dev_stage="review", summary="달마다")
    db.add_all([s, b])
    db.commit()
    for url, side in ((f"/solutions/{s.id}", "hold"), (f"/bms/{b.id}", "dropped")):
        line, near, other = _path(user_client.get(url).text)
        assert "<button" not in line and len(_labels(near)) <= 1 and f'value="{side}" data-confirm-step' in other, url


def test_on_a_phone_the_buttons_take_one_line_under_the_path():
    css = resolved()
    phone = css.split(".so-panel > form {")[1].split("@media (max-width: 759px) {")[1].split("\n}")[0]
    assert ".detail-look .stage-path { display: flex; flex-wrap: wrap;" in phone and ".stage-next { margin: 0; }" in phone and ".so-panel { position: static;" in phone


# ---- 고객이 한 곳도 없을 때 ----

@pytest.mark.parametrize("url,data", [
    ("/opportunities", {"name": "주차장 태양광"}), ("/projects", {"name": "구축"}), ("/needs", {"content": "그늘이 필요해요"}), ("/proposals", {}),
])
def test_no_customer_asks_for_a_name_not_a_choice(user_client, db, url, data):
    db.add(Solution(name="태양광"))
    db.commit()
    r = user_client.post(url, data={**data, "customer_id": "", "new_customer": ""})
    assert r.status_code == 400 and "새 고객 이름을 적어 주세요." in r.text and "고객을 선택해" not in r.text and "고객을 골라 주세요." not in r.text
    assert 'id="e-new_customer"' in r.text and db.query(Customer).count() == 0
    db.add(Customer(name="가나시"))
    db.commit()
    r = user_client.post(url, data={**data, "customer_id": "", "new_customer": ""})
    assert r.status_code == 400 and ("고객을 선택해 주세요." in r.text or "고객을 골라 주세요." in r.text)


def test_no_customer_on_an_activity(user_client, db):
    a = Activity(raw_text="주차장 이야기", title="미팅")
    a.needs = [CustomerNeed(position=0, content="그늘")]
    db.add(a)
    db.commit()
    r = user_client.post(f"/activities/{a.id}/customer", data={"customer_id": "", "new_customer": ""})
    assert r.status_code == 400 and "새 고객 이름을 적어 주세요." in r.text


def test_the_choice_is_folded_while_a_new_name_is_typed(user_client, db):
    db.add_all([Customer(name="가나시"), Solution(name="태양광")])
    db.commit()
    for url in ("/opportunities/new", "/projects/new", "/needs/new", "/proposals/new"):
        box = user_client.get(url).text.split("data-new-customer")[0].rsplit("<div", 1)[1]
        assert "one-way" in box, url
    assert '.new-cust.one-way:has(> .add-fold[open] input[name="new_customer"]:not(:placeholder-shown)) > .fld { display: none; }' in resolved()
    r = user_client.post("/needs", data={"content": "그늘", "customer_id": "", "new_customer": "가나시청"})  # 비슷한 고객을 골라야 할 때는 접지 않는다
    assert r.status_code == 400 and "one-way" not in r.text.split("data-new-customer")[0].rsplit("<div", 1)[1]


# ---- 솔루션이 없을 때의 제안 만들기 ----

def test_a_proposal_waits_for_the_first_solution(user_client, db):
    c = Customer(name="가나시")
    db.add(c)
    db.commit()
    page = user_client.get(f"/proposals/new?customer_id={c.id}").text
    assert '<a class="button primary" href="/solutions/new" data-keep-go>솔루션 먼저 만들기</a>' in page and ">제안 만들기</button>" not in page and page.count("button primary") == 1
    for data in ({"customer_id": str(c.id), "request_memo": "가격은 빼고"}, {"target_kind": "group", "group_name": "전국 지자체", "request_memo": "가격은 빼고"}):
        r = user_client.post("/proposals", data=data)
        assert r.status_code == 400 and "솔루션을 먼저 만들어 주세요." in r.text and "가격은 빼고" in r.text and db.query(Proposal).count() == 0
    db.add(Solution(name="연구 자료", candidate_since=c.created_at))  # 리서치 자료는 솔루션이 아니다
    db.commit()
    assert user_client.post("/proposals", data={"customer_id": str(c.id)}).status_code == 400
    db.add(Solution(name="태양광"))
    db.commit()
    page = user_client.get(f"/proposals/new?customer_id={c.id}").text
    assert ">제안 만들기</button>" in page and "data-keep-go" not in page and 'data-keep-form="proposal"' in page  # 돌아온 화면이 적던 것을 되살린다
    assert user_client.post("/proposals", data={"customer_id": str(c.id)}, follow_redirects=False).status_code == 303


def test_check_card_says_only_what_happens(user_client, db):
    o = _opp(db)
    page = user_client.get(f"/opportunities/{o.id}").text
    assert "다음 단계로 바꿀 수 있어요." in page and "남은 항목 수" not in page


def test_typed_text_kept_in_the_window_is_cleared_on_the_way_out(app, user_client):
    """창에 기억해 둔 글은 로그아웃할 때와 로그인 화면에서 지운다. 글을 다른 저장소(브라우저를 닫아도 남는 곳)에 두는 화면은 없다."""
    from pathlib import Path

    from fastapi.testclient import TestClient

    js = (Path(__file__).resolve().parent.parent / "app" / "static" / "app.js").read_text(encoding="utf-8")
    assert "function forgetTyped() { try { sessionStorage.clear(); }" in js
    assert """querySelectorAll('form[action="/logout"]').forEach(function (f) { f.addEventListener("submit", forgetTyped); })""" in js
    assert """if (document.querySelector('form[action="/login"]')) forgetTyped();""" in js
    assert js.count("localStorage.setItem(") == 1 and 'localStorage.setItem(key, box.open ? "1" : "0")' in js  # 접고 편 것만
    assert 'action="/logout"' in user_client.get("/").text
    login = TestClient(app).get("/login").text
    assert 'action="/login"' in login and "/static/app.js" in login
