"""PPT 화면 (2027-01-01 직관성 개선): 고객에게 보내기 전에 확인할 곳 먼저, 안내 상자 하나, 같은 버튼 한 번. 이름은 모두 지어낸 것이다."""
import re

import pytest

from app.proposals import OUTLINE_STANDARD, save_outline
from tests.conftest import outlined_proposal
from tests.test_next_step_screens import _blue, _press, _strip


def _built(client, db, settings, checks=True):
    p = outlined_proposal(db, settings)
    p.outline = {**p.outline, "made": {"standard": OUTLINE_STANDARD}, "slides": [{**s, "needs_check": ["절감률 수치"] if checks and i == 2 else []} for i, s in enumerate(p.outline["slides"])]}
    db.commit()
    assert client.post(f"/proposals/{p.id}/deck").status_code == 200
    db.refresh(p)
    return p


def _label(html):
    """본문의 하나뿐인 파란 버튼의 글."""
    assert len(_blue(html)) == 1
    return re.search(r'<(?:a|button)[^>]*class="[^"]*\bprimary"[^>]*>([^<]+)<', _strip(html)).group(1)


def _box(html):
    """오른쪽 단의 파일 구역."""
    return html.split('deck-box"', 1)[1].split("</section>", 1)[0]


def _notes(html):
    """띠 바로 밑의 꼭 읽을 안내 (단계 길보다 위). 없으면 빈 글."""
    return html.split("</header>", 1)[1].split('class="stepbar"', 1)[0].partition('class="notice deck-notes"')[2]


def test_what_is_left_to_check_comes_before_the_customer_file(user_client, db, settings):
    p = _built(user_client, db, settings)
    html = user_client.get(f"/proposals/{p.id}").text
    strip = _strip(html)
    assert "남은 1곳을 봐요<" in strip and ">확인 안 한 1곳이 들어 있어요<" in strip and len(_blue(html)) == 1 and "flow-hint" not in html
    r = _press(user_client, html, "남은 곳 보기")
    assert r.status_code == 200 and 'id="to-check"' in r.text and re.search(r'<details[^>]*id="slide-2"[^>]*open', r.text)
    assert _press(user_client, html, "고객용 PPT 내려받기").content[:2] == b"PK"  # 막지는 않는다


def test_after_checking_the_customer_file_leads(user_client, db, settings):
    p = _built(user_client, db, settings, checks=False)
    html = user_client.get(f"/proposals/{p.id}").text
    assert _blue(html) == [("a", f"/proposals/{p.id}/deck")] and "flow-hint" in html


def test_deck_box_has_no_button_the_strip_already_has(user_client, db, settings):
    p = _built(user_client, db, settings)
    html = user_client.get(f"/proposals/{p.id}").text
    assert html.count("고객용 PPT 내려받기") == 1
    box, more = _box(html), html.split('id="more"')[1]
    assert html.count('class="notice deck-notes"') == 1 and _notes(html) and "품질 검사" not in box
    assert "내부 검토용 PPT 받기" in box and "고객에게 보내지 마세요" in box and "PPT 다시 만들기</button>" in more and "PPT 다시 만들기" not in box
    page = user_client.get(f"/proposals/{p.id}/outline").text  # 구성안 화면도 맨 위 띠에 있으므로 여기에는 두지 않는다
    assert "deck-box" not in page and page.count("고객용 PPT 내려받기") == 1


BEFORE_SENDING = "확인 전 내용이 고객용에 들어 있을 수 있어요. 보내기 전에 확인해 주세요."


@pytest.mark.parametrize("checks", [True, False])
def test_both_screens_put_checking_before_sending(user_client, db, settings, checks):
    p = _built(user_client, db, settings, checks=checks)
    detail, outline = (user_client.get(f"/proposals/{p.id}{tail}").text for tail in ("", "/outline"))
    first = f"/proposals/{p.id}/outline?open=2#slide-2"
    assert _blue(detail) == [("a", first if checks else f"/proposals/{p.id}/deck")]
    if checks:  # 확인할 곳이 이미 펴져 있으므로 구성안 화면에는 그리로 가는 큰 버튼이 없다
        assert _blue(outline) == [] and _label(detail) == "남은 곳 보기" and _open_slides(outline) == [2]
    else:
        assert _blue(outline) == _blue(detail) and _label(outline) == "고객용 PPT 내려받기"
    assert outline.count("고객용 PPT 내려받기") == 1  # 확인할 곳이 남아도 내려받기는 있다
    for html in (detail, outline):
        assert _notes(html).count(BEFORE_SENDING) == (1 if checks else 0)


def test_outline_page_asks_to_check_before_making_too(user_client, db, settings):
    p = outlined_proposal(db, settings)
    page = user_client.get(f"/proposals/{p.id}/outline").text
    assert _blue(page) == [] and _open_slides(page) == [2] and _label(user_client.get(f"/proposals/{p.id}/outline?open=4").text) == "남은 곳 보기"
    p.outline = {**p.outline, "slides": [{**s, "needs_check": []} for s in p.outline["slides"]]}
    db.commit()
    page = user_client.get(f"/proposals/{p.id}/outline").text
    assert _label(page) == "PPT 만들기" and "봤어요" not in page.split('class="slide-list"')[0].split("page-header")[1].split("</header>")[-1] and "구성안 보기" not in page


def _marked(db, p, notes: dict[int, list[str]]):
    p.outline = {**p.outline, "slides": [{**s, "needs_check": notes.get(i, []), "checked": []} for i, s in enumerate(p.outline["slides"])]}
    db.commit()


def _check(client, page):
    """펴진 장의 첫 "맞아요"(비어 있으면 "비워 두고 넘어가기")를 스크립트 없이 누른다. 돌아온 화면."""
    card = re.search(r'<details class="card slide-card[^>]* open>.*?</details>', page, re.S).group(0)
    form = next(f for f in re.findall(r'<form method="post" action="([^"]+/check)"[^>]*>(.*?)</form>', card, re.S) if 'name="done" value="1"' in f[1])
    return client.post(form[0], data=dict(re.findall(r'name="(\w+)" value="([^"]*)"', form[1])))


def _open_slides(page):
    return [int(i) for i in re.findall(r'<details class="card slide-card[^>]*id="slide-(\d+)"[^>]* open>', page)]


def test_checking_opens_the_next_slide_until_the_deck_is_made(user_client, db, settings):
    """답만 누르면 다음 장이 열리고, "4곳 가운데 3곳을 봤어요"처럼 이어지다가, 다 보면 그 자리의 파란 버튼으로 PPT 를 만든다 (스크립트 없이)."""
    p = outlined_proposal(db, settings)
    _marked(db, p, {1: ["가", "나"], 3: ["다"], 5: ["라"]})
    page = user_client.get(f"/proposals/{p.id}/outline?open=3").text  # 가운데 장부터 시작해도 뒤, 그다음 앞의 남은 장으로 간다
    seen = []
    for done in range(1, 5):
        r = _check(user_client, page)
        page = r.text
        seen.append((_open_slides(page), re.search(r'class="ns-head[^"]*">([^<]*)<', page).group(1), _label(page) if _blue(page) else ""))
    assert seen == [([5], "4곳 가운데 1곳을 봤어요", ""), ([1], "4곳 가운데 2곳을 봤어요", ""), ([1], "4곳 가운데 3곳을 봤어요", ""), ([], "4곳을 모두 봤어요", "PPT 만들기")]
    assert "PPT를 만들어요<" in _strip(page) and not re.search(r"확인할 곳 \d|\d곳을 확인해요|남은 장:", page)
    r = _press(user_client, page, "PPT 만들기")
    assert r.status_code == 200 and _label(r.text) == "고객용 PPT 내려받기"


def test_leaving_midway_and_coming_back_continues(user_client, db, settings):
    p = _built(user_client, db, settings)
    _marked(db, p, {1: ["가"], 3: ["다"]})
    _check(user_client, user_client.get(f"/proposals/{p.id}/outline").text)
    html = user_client.get(f"/proposals/{p.id}").text  # 만든 뒤에 확인만 해서는 구성안이 바뀐 것이 아니다. 남은 곳을 먼저 이어서 본다
    strip = _strip(html)
    assert _label(html) == "남은 곳 보기" and "확인 안 한 1곳이 들어 있어요" in strip and "남은 1곳을 봐요<" in strip and "장이 남았어요" not in strip and "고객용 PPT 내려받기" in strip and "구성안이 바뀌었어요" not in html
    page = _check(user_client, _press(user_client, html, "남은 곳 보기").text).text
    assert _label(page) == "고객용 PPT 내려받기" and _open_slides(page) == []


def test_taking_a_check_back_stays_on_the_slide(user_client, db, settings):
    p = outlined_proposal(db, settings)
    _marked(db, p, {1: ["가"], 3: ["다"]})
    base = f"/proposals/{p.id}/outline"
    to = lambda i, **d: re.sub(r"(did=\d\.0)\.\d{20}", r"\1", user_client.post(f"{base}/slides/{i}/check", data=d, follow_redirects=False).headers["location"])  # 저장 시각은 뺀다
    assert to(1, item="0", text="가", done="1") == f"{base}?open=3&did=1.0#slide-3"  # 다 본 장은 접히므로 그 밑에 되돌리기
    assert to(1, item="0", text="가", done="0") == f"{base}?open=1#slide-1"
    assert to(3, item="0", text="다", done="1") == f"{base}?open=1&did=3.0#slide-1" and to(1, item="0", text="가", done="1") == f"{base}?did=1.0#to-check" and to(3, item="0", text="다", done="0") == f"{base}?open=3#slide-3"


def test_a_changed_outline_leaves_one_way_to_rebuild(user_client, db, settings):
    p = _built(user_client, db, settings, checks=False)
    save_outline(db, p, [{**s, "title": "바꾼 제목"} if i == 1 else s for i, s in enumerate(p.outline["slides"])])
    html = user_client.get(f"/proposals/{p.id}").text
    assert html.count(">PPT 다시 만들기</button>") == 1 and "PPT 다시 만들기" in _strip(html) and "받기" not in _box(html)
