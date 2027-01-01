"""목록의 거르는 줄 (2027-01-01): 단추 이름 "조건 고르기", 글자가 꺾이지 않는 규칙, 영업기회 찾기 칸의 안내 글과 실제로 찾는 범위."""
import re
from pathlib import Path

from app.models import Customer, Opportunity

APP = Path(__file__).resolve().parents[1] / "app"


def _seen(path):
    """템플릿에서 화면에 나가는 글만 (주석을 뺀다)."""
    return re.sub(r"\{#.*?#\}", "", path.read_text(encoding="utf-8"), flags=re.S)


def test_screens_do_not_say_the_word_read_as_color():
    left = [p.relative_to(APP).as_posix() for p in (APP / "templates").rglob("*.html") if re.search("걸러 보기|걸러보기|거르기", _seen(p))]
    assert left == []


def test_filter_button_name_and_reading_names(user_client, db):
    c = Customer(name="한빛물류")
    db.add_all([c, Opportunity(name="지붕 태양광", customer=c, stage="proposing")])
    db.commit()
    for url in ("/opportunities", "/opportunities?view=board"):
        page = user_client.get(url).text
        assert re.search(r"<summary>(조건 고르기<|[^<]*조건<)", page), url  # 목록은 정렬과 조건이 버튼 하나 (모양 규칙 7-9 가)
    page = user_client.get("/opportunities?stale=1&ai=1").text
    assert page.count('<span class="sr-only">(조건 끄기)</span>') == 2 and '<details class="tool-more" data-active="1" open>' in page


def test_opportunity_search_box_says_what_it_searches(user_client, db):
    """안내 글 "이름, 고객으로 찾기" 와 실제가 같다: 영업기회 이름과 고객 이름으로 찾아지고, 적지 않은 다음 할 일로는 찾아지지 않는다."""
    a, b = Customer(name="한빛물류"), Customer(name="다온병원")
    db.add_all([Opportunity(name="지붕 태양광", customer=a, stage="proposing", next_step="현장 방문"), Opportunity(name="냉난방 교체", customer=b, stage="proposing")])
    db.commit()
    for view in ("", "&view=board"):
        find = lambda q: user_client.get(f"/opportunities?q={q}{view}").text  # noqa: E731, B023
        page = find("태양광")
        assert 'placeholder="이름, 고객으로 찾기"' in page and "지붕 태양광" in page and "냉난방 교체" not in page
        page = find("다온")
        assert "냉난방 교체" in page and "지붕 태양광" not in page
        assert "지붕 태양광" not in find("현장")


def test_filter_row_text_never_breaks():
    css = (APP / "static" / "app.css").read_text(encoding="utf-8")
    assert ".tool-chips .chip, .tool-extra > .chip, .tool-more > summary, .tools .sort-label, .tools .sortbar a { white-space: nowrap; }" in css
    assert ".tools > .tool-chips, .tools > .sort-select { flex: 0 0 auto; max-width: 100%; }" in css and ".tools > .tool-more:not([open]) { flex-shrink: 0; }" in css
    assert "@media (min-width: 601px) { .tools > .tool-chips { flex-wrap: nowrap; } }" in css  # 넓은 화면에서는 칩 둘이 나란히
    assert re.search(r"\n\.tools \{ display: flex; flex-wrap: wrap;", css)
