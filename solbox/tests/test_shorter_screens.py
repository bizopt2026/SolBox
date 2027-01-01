"""AI 초안과 구성안 화면 줄이기 (배포 전 개선 5번, 2027-01-01): 고친 것만 보이고 나머지는 접되, AI 가 채운 값은 접힌 채로도 보인다."""
import json
import re
from html.parser import HTMLParser

import pytest

from app.ai.queue import process_next
from app.models import Activity, Customer, CustomerNeed, FollowUp, Opportunity, Project, Solution

pytestmark = pytest.mark.usefixtures("worker_on")

DRAFT = {"kind": "tapping", "date": "2026-11-10", "title": "전력비 미팅", "attendees": [], "discussion": ["전력비 부담"], "decisions": ["견적 송부"],
         "follow_ups": [{"task": "견적 송부", "owner": "김과장", "due": "2026-11-20"}, {"task": "현장 확인", "owner": "", "due": ""}],
         "demand_signals": [{"customer": "한빛병원", "content": "전력비를 줄이고 싶음"}],
         "mentions": {"solutions": ["AI 에너지 절감"], "customers": ["한빛병원"], "partners": [], "projects": []}}


class _Shown(HTMLParser):
    """접힌 details 안을 뺀 글과 칸 (summary 는 보인다)."""
    VOID = {"input", "br", "img", "meta", "link", "hr", "source", "wbr", "col"}

    def __init__(self):
        super().__init__()
        self.stack, self.text, self.fields = [], [], []

    def hidden(self):
        for n, (tag, is_open) in enumerate(self.stack):
            if tag == "details" and not is_open and not any(t == "summary" for t, _ in self.stack[n + 1:n + 2]):
                return True
        return False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("input", "select", "textarea") and not self.hidden() and a.get("type") != "hidden":
            self.fields.append((a.get("name"), a.get("value")))
        if tag not in self.VOID:
            self.stack.append((tag, "open" in a))

    def handle_endtag(self, tag):
        if any(t == tag for t, _ in self.stack):
            while self.stack.pop()[0] != tag:
                pass

    def handle_data(self, data):
        if not self.hidden() and not any(t in ("script", "style") for t, _ in self.stack):
            self.text.append(data)


def shown(html):
    p = _Shown()
    p.feed(html[html.index("<main"):])
    return re.sub(r"\s+", " ", " ".join(p.text)), p.fields


@pytest.fixture
def draft(app, user_client, db, settings, fake_claude):
    ours, other = Customer(name="한빛병원"), Customer(name="다른고객")
    db.add_all([ours, other, Solution(name="AI 에너지 절감"), *(Solution(name=f"솔루션 {n:02}") for n in range(30))])
    db.flush()
    db.add_all([Opportunity(name="우리 고객 건", customer_id=ours.id), Opportunity(name="남의 고객 건", customer_id=other.id),
                Project(name="우리 고객 일", customer_id=ours.id), Project(name="남의 고객 일", customer_id=other.id)])
    db.commit()
    fake_claude.set(mode="ok", result=json.dumps(DRAFT, ensure_ascii=False))
    url = user_client.post("/activities/draft", data={"raw_text": "한빛병원 미팅"}, follow_redirects=False).headers["location"]
    process_next(app.state.session_factory, app.state.runner, settings)
    return user_client.get(url).text


def test_draft_shows_everything_ai_filled_while_folded(draft):
    text, fields = shown(draft)
    for value in ("전력비 부담", "견적 송부", "김과장", "11월 20일", "현장 확인", "정하지 않음", "전력비를 줄이고 싶음", "한빛병원", "AI 에너지 절감", "분야 정하지 않음"):
        assert value in text, value
    names = [n for n, _ in fields]
    assert not {"fu_task", "fu_owner", "fu_due", "ds_content", "summary_md"} & set(names)  # 고치는 칸은 "고치기" 안에 있다
    assert ("title", "전력비 미팅") in fields


def test_draft_has_far_fewer_open_fields(draft):
    _, fields = shown(draft)
    every = len(re.findall(r"<(?:input(?![^>]*type=\"hidden\")|select|textarea)\b", draft[draft.index("<main"):]))
    assert len(fields) < 25 and every > 60, (len(fields), every)


def test_only_this_customers_opportunities_and_projects_are_in_view(draft):
    text, _ = shown(draft)
    assert "우리 고객 건" in text and "우리 고객 일" in text
    assert "남의 고객 건" not in text and "남의 고객 일" not in text
    assert "남의 고객 건" in draft and "솔루션 07" in draft and "솔루션 07" not in text  # "바꾸기"·"고르기" 안에는 다 있다


def test_folded_draft_saves_the_same_values(user_client, db, draft):
    from tests.conftest import _PageForm

    form = _PageForm("/activities")
    form.feed(draft)
    r = user_client.post("/activities", data=form.fields, follow_redirects=False)
    assert r.status_code == 303
    act = db.query(Activity).one()
    assert [c.name for c in act.customers] == ["한빛병원"] and [s.name for s in act.solutions] == ["AI 에너지 절감"]
    assert [o.name for o in act.opportunities] == ["우리 고객 건"] and "전력비 부담" in act.summary_md
    assert {(f.task, f.owner, not f.done) for f in db.query(FollowUp)} == {("견적 송부", "김과장", True), ("현장 확인", "", True)}
    assert [d.content for d in db.query(CustomerNeed)] == ["전력비를 줄이고 싶음"]


def test_error_page_and_other_forms_are_not_folded(user_client, db):
    db.add(Customer(name="한빛병원"))
    db.commit()
    assert "row-item" not in user_client.get("/activities/new?mode=manual").text
    r = user_client.post("/activities", data={"raw_text": "", "title": "ㄱ", "kind": "tapping", "date": "2026-11-10", "fu_task": ["견적"], "fu_owner": [""], "fu_due": [""], "fu_id": [""]})
    assert r.status_code == 400 and "row-item" not in r.text and "pick-more" not in r.text
    assert "fu_task" in [n for n, _ in shown(r.text)[1]]


def test_outline_order_is_check_then_slides_then_more(user_client, db, settings):
    from tests.conftest import outlined_proposal

    p = outlined_proposal(db, settings)
    page = user_client.get(f"/proposals/{p.id}/outline").text
    at = [page.index(s) for s in ('id="to-check"', 'class="stepbar"', 'class="slide-list"', 'id="more"', 'id="export"')]
    assert at == sorted(at)
    box = page[at[0]:at[1]]
    links = re.findall(r'href="(/proposals/\d+/outline\?open=(\d+)#slide-\2)"', box)
    assert links and all(f'data-remaining="1"' in page[page.index(f'id="slide-{i}"'):][:80] for _, i in links)
    assert re.search(r'<details[^>]*id="export"(?![^>]*open)', page)


def test_outline_box_sends_to_ppt_when_all_checked(user_client, db, settings):
    from tests.conftest import outlined_proposal

    p = outlined_proposal(db, settings)
    outline = json.loads(json.dumps(p.outline))
    for s in outline["slides"]:
        s["checked"] = list(s.get("needs_check") or [])
    p.outline = outline
    db.commit()
    page = user_client.get(f"/proposals/{p.id}/outline").text
    box = page[page.index('id="to-check"'):page.index('class="slide-list"')]
    assert "구성안을 모두 확인했어요" in box and "PPT를 만들어요<" in box and f'action="/proposals/{p.id}/deck"' in box and "?open=" not in box
