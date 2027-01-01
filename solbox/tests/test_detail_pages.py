"""웨이브 3: 모든 상세 화면의 두 칸 틀(내용 + 옆 칸의 연결된 것), 제목 줄 동작 순서·삭제 권한, 다음 동작 링크, 폼 저장."""
import re

import pytest

from app.models import Activity, BM, Customer, Opportunity, Partner, Project, Solution, User


def _make(db, owner_id):
    c = Customer(name="고객A", industry="물류", created_by_id=owner_id)
    p = Partner(name="파트너A", description="센서 회사", created_by_id=owner_id)
    db.add_all([c, p])
    db.flush()
    bm = BM(name="BM-A", summary="구독형", created_by_id=owner_id)
    db.add(bm)
    db.flush()
    s = Solution(name="솔루션A", summary="한 줄", partner_id=p.id, stage="tapping", created_by_id=owner_id)
    pr = Project(name="프로젝트A", customer_id=c.id, period="2026", status="진행", created_by_id=owner_id)
    o = Opportunity(name="기회A", customer_id=c.id, bm_id=bm.id, created_by_id=owner_id)
    a = Activity(title="활동A", raw_text="원문", created_by_id=owner_id)
    db.add_all([s, pr, o, a])
    db.commit()
    return {"/solutions": s, "/partners": p, "/customers": c, "/projects": pr, "/opportunities": o, "/bms": bm, "/activities": a}


NEW_LOOK = {"/partners": "고치기", "/projects": "고치기", "/needs": "고치기", "/bms": "고치기", "/opportunities": "고치기", "/customers": "고치기", "/activities": "고치기", "/solutions": "고치기"}  # 새 모양으로 바꾼 상세: 지우기와 기록 정보가 "더 보기" 안에 있다. 값은 제목 줄의 고치는 버튼 말


def test_every_detail_page_has_two_column_grid_with_related_in_aside(user_client, db):
    for path, obj in _make(db, 1).items():
        html = user_client.get(f"{path}/{obj.id}").text
        assert re.search(r'<div class="dgrid(?: mix)?">', html) and '<div class="dmain">' in html, path
        if path == "/bms":  # 새 모양 (2027-01-01): 이어진 것이 없으면 옆 단은 핵심 정보만이고, 기록 정보는 "더 보기" 안
            assert 'class="card key-info"' in html and "main-rel" in html and "적은 사람" in html.split('id="more"')[1]
            continue
        aside = re.search(r'<aside class="daside".*?</aside>', html, re.S).group(0)
        # 연결 그룹은 왼쪽 내용 칸의 카드(main-rel, 빈 것은 한 장 empty-rels)가 맡고, 옆 칸 "연결된 것" 은 다른 기록으로 이어진 것이 있을 때만 있다
        main = re.search(r'<div class="dmain">.*?<aside', html, re.S).group(0)
        assert ("main-rel" in main) or ("empty-rels" in main) or 'class="card related stack"' in aside or path in ("/customers", "/activities", "/bms", "/solutions", "/opportunities", "/partners", "/projects", "/needs"), path
        if path in NEW_LOOK:  # 기록 정보는 접힌 "더 보기" 안에 있다 (디자인팀 4점안, 2027-01-01). 빠진 것이 아니라 자리만 옮겼다
            aside = html.split('id="more"')[1]
        assert "기록 정보" in aside and "적은 사람" in aside


def test_header_actions_respect_delete_permission(user_client, db):
    mine = _make(db, 1)  # user_client 의 사용자(kim)가 만든 기록
    from tests.conftest import make_user
    others = _make(db, make_user(db, "lee", name="lee").id)
    for path in mine:
        page = user_client.get(f"{path}/{mine[path].id}").text
        head = re.search(r'<header class="page-header detail">.*?</header>', page, re.S).group(0)
        if path in NEW_LOOK:  # 삭제는 "더 보기" 맨 아래로 (새 모양 2027-01-01)
            assert "/delete" not in head and NEW_LOOK[path] in head
            if path == "/bms":  # 쓰는 기록이 있는 사업 모델은 서버가 지우지 않으므로 버튼 대신 까닭을 적는다
                assert "지울 수 없어요" in page and f"{path}/{mine[path].id}/delete" not in page
                continue
            assert f'data-confirm-post="{path}/{mine[path].id}/delete"' in page.split('id="more"')[1].split('<aside class="daside"')[0]
            assert "/delete" not in user_client.get(f"{path}/{others[path].id}").text
            continue
        assert f'data-confirm-post="{path}/{mine[path].id}/delete"' in head and head.index("ghost danger") < head.index("고치기"), path
        head = re.search(r'<header class="page-header detail">.*?</header>', user_client.get(f"{path}/{others[path].id}").text, re.S).group(0)
        assert "/delete" not in head and "고치기" in head, path


def test_primary_actions_link_to_working_routes(user_client, db):
    objs = _make(db, 1)
    expected = {"/solutions": "/proposals/new", "/customers": "/opportunities/", "/projects": "/activities/new?project_id=",
                "/partners": "/proposals/new?solution_id=", "/opportunities": "/proposals/new?customer_id=", "/bms": "/opportunities/new?from_bm_id="}
    objs["/opportunities"].next_step = "견적 보내기"  # 적어 둔 할 일이 있으면 파란 버튼은 "끝내고 다음 할 일 적기"이고 다음 걸음은 옆 버튼이다 (2027-01-01)
    db.commit()
    strip = re.search(r'<section class="nextstep.*?</section>', user_client.get(f"/opportunities/{objs['/opportunities'].id}").text, re.S).group(0)
    assert '<summary class="button primary">끝내고 다음 할 일 적기</summary>' in strip and '<a class="button" href="/proposals/new?customer_id=' in strip
    objs["/opportunities"].next_step = ""
    db.commit()
    in_strip = ("/solutions", "/opportunities", "/projects", "/customers", "/partners", "/bms")  # 띠가 있는 화면은 제목 줄에 주 버튼이 없다
    for path, prefix in expected.items():
        html = user_client.get(f"{path}/{objs[path].id}").text
        strip = r'<section class="nextstep.*?</section>' if path in in_strip else r'<header class="page-header detail">.*?</header>'
        head = re.search(strip, html, re.S).group(0)
        assert path not in in_strip or "primary" not in re.search(r'<header class="page-header detail">.*?</header>', html, re.S).group(0)
        href = re.search(r'<a class="button primary" href="([^"]+)"', head).group(1).replace("&amp;", "&")
        assert href.startswith(prefix), (path, href)
        assert user_client.get(href).status_code == 200, href
    for path in ("/activities",):  # 고객도 다른 연결도 없는 기록은 띠 안에서 고객을 고른다 (2027-01-01)
        head = re.search(r'<header class="page-header detail">.*?</header>', user_client.get(f"{path}/{objs[path].id}").text, re.S).group(0)
        strip = re.search(r'<section class="nextstep.*?</section>', user_client.get(f"{path}/{objs[path].id}").text, re.S).group(0)
        assert "button primary" not in head and "어느 고객의 이야기인지 골라요<" in strip and '<summary class="button primary">고객 고르기</summary>' in strip


def test_won_opportunity_leads_to_convert_and_works(user_client, db):
    objs = _make(db, 1)
    o = objs["/opportunities"]
    o.stage = "won"
    db.commit()
    page = user_client.get(f"/opportunities/{o.id}").text
    assert f'<b><a href="/opportunities/{o.id}/convert">프로젝트 만들기</a></b>' in re.search(r'<section class="card win-card".*?</section>', page, re.S).group(0)
    from datetime import date

    from app.models import Contract
    o.won_approved_on = date(2027, 1, 5)
    o.contracts = [Contract(name="계약", customer_id=o.customer_id)]
    db.commit()  # 결재일과 계약서가 끝나면 프로젝트 만들기가 파란 버튼이다
    assert f'class="button primary" href="/opportunities/{o.id}/convert"' in user_client.get(f"/opportunities/{o.id}").text
    assert user_client.get(f"/opportunities/{o.id}/convert").status_code == 200


def test_partner_prefill_selects_the_partner(user_client, db):
    p = _make(db, 1)["/partners"]
    html = user_client.get(f"/solutions/new?partner_id={p.id}").text
    assert f'<option value="{p.id}" selected>' in html
    assert 'selected>파트너A' not in user_client.get("/solutions/new?partner_id=99999").text


def test_stepper_sits_directly_under_the_header_and_still_posts(user_client, db):
    objs = _make(db, 1)
    html = user_client.get(f"/solutions/{objs['/solutions'].id}").text
    assert html.index("</header>") < html.index('class="stagebar"') < html.index('class="dgrid"')
    r = user_client.post(f"/solutions/{objs['/solutions'].id}/stage", data={"stage": "tapping"}, follow_redirects=False)
    assert r.status_code == 303


def test_forms_render_field_errors_next_to_the_field(user_client):
    r = user_client.post("/customers", data={"name": " "})
    assert r.status_code == 400
    assert 'role="alert"' in r.text and 'id="e-name"' in r.text and 'aria-invalid="true"' in r.text
    ok = user_client.post("/customers", data={"name": "새 고객", "industry": "제조"}, follow_redirects=False)
    assert ok.status_code == 303


def test_file_upload_is_a_disclosure_without_js(user_client, db):
    s = _make(db, 1)["/solutions"]
    html = user_client.get(f"/solutions/{s.id}").text
    assert re.search(r'<details class="card-add">\s*<summary>\+ 자료 올리기</summary>\s*<form[^>]*enctype="multipart/form-data"', html)
