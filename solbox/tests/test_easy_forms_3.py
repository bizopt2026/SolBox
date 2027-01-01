"""입력과 만들기 화면 쉽게 3 (2027-01-01, 디자인 규칙 7-4): 활동 기록 쓰기·칸마다 적기·AI 정리 확인, 파일 올리기, 정리안 확인. 이름은 모두 지어낸 것이다."""
import html as html_lib
import json
import re

import pytest

from app import notices
from app.ai.queue import process_next
from app.models import Activity, Contact, Intake, Project
from tests.conftest import _PageForm, form_from_page, ready_intake
from tests.test_beta_t import _post as _paste
from tests.test_easy_forms import _known, _shown
from tests.test_easy_forms_2 import _folds, _form
from tests.test_next_step_screens import _opp, world  # noqa: F401  (world 는 고정 장치)

DRAFT = {"kind": "meeting", "date": "2027-01-02", "title": "주차장 회의", "attendees": ["홍길동"], "discussion": ["태양광을 올리고 싶어 해요"], "decisions": [],
         "follow_ups": [{"task": "견적 보내기", "owner": "김하나", "due": "2027-01-08"}], "demand_signals": [{"customer": "", "content": "그늘막이 필요해요"}]}


def _text(html):
    return re.sub(r"\s+", " ", html_lib.unescape(re.sub(r"<[^>]+>", " ", html)))


@pytest.fixture
def draft(app, db, world, settings, fake_claude, worker_on):
    c = world["customer"]
    db.add_all([Contact(customer_id=c.id, name="홍길동"), Project(name="시범 사업", customer_id=c.id)])
    o = _opp(db, world)
    fake_claude.set(mode="ok", result=json.dumps({**DRAFT, "mentions": {"customers": [c.name], "solutions": [], "partners": [], "projects": []}}, ensure_ascii=False))
    url = world["me"].post("/activities/draft", data={"raw_text": "주차장 회의 메모"}, follow_redirects=False).headers["location"]
    process_next(app.state.session_factory, app.state.runner, settings)
    return world["me"].get(url).text, o


# ---- 활동 기록 쓰기 ----

def test_writing_asks_for_one_thing(world, worker_on):
    page = world["me"].get("/activities/new").text
    form = _form(page)
    assert _shown(form) == ["raw_text"] and form.count('<span class="req">') == 1
    assert _known(form) == {"customer_id": "목록에 없으면 비워 두세요. AI가 메모에서 찾아요"}
    assert form.count('class="primary"') == 1 and ">AI로 정리하기</button>" in form and '<button type="submit" class="linklike">정리하지 않고 저장</button>' in form
    assert "AI가 요약과 할 일을 뽑아 보여 드려요. 저장은 다음 화면에서 해요." in form


def test_writing_asks_for_the_customer_when_ai_is_off(world):
    form = _form(world["me"].get("/activities/new").text)
    assert _shown(form) == ["raw_text", "customer_id"] and re.search(r'class="primary">정리하지 않고 저장</button>', form)
    assert "찾아요" not in form and "글 그대로 저장하고 기록 화면이 열려요." in form


def test_a_known_customer_is_said_and_sent(world, db):
    c = world["customer"]
    page = world["me"].get(f"/activities/new?customer_id={c.id}").text
    assert _known(_form(page)) == {"customer_id": c.name}
    form = _PageForm("/activities/raw")
    form.feed(page)
    world["me"].post("/activities/raw", data={**form.fields, "raw_text": "만났어요"})
    assert [x.id for x in db.query(Activity).one().customers] == [c.id]


def test_writing_by_hand_asks_for_the_memo_and_folds_the_rest(world, db):
    me = world["me"]
    form = _form(me.get("/activities/new?manual=1").text)
    assert _shown(form) == ["raw_text"] and set(_known(form)) == {"kind", "date", "customer_ids"}
    assert _folds(form)["more"] == (False, "나중에 채워도 돼요 제목 · 이어질 것 · 정리한 내용 · 할 일 · 고객 니즈")
    r = me.post("/activities", data={"raw_text": "", "title": "회의", "kind": "meeting", "date": "2027-01-02", "fu_task": ["견적"], "fu_owner": [""], "fu_due": [""], "fu_id": [""]})
    assert r.status_code == 400 and "어떤 이야기를 했는지 적어 주세요" in r.text
    again = _form(r.text)
    assert _folds(again)["more"][0] and 'value="견적"' in again and 'value="회의"' in again  # 쓴 것은 펴서 돌려준다


# ---- AI 정리 확인 ----

def test_the_draft_is_read_not_filled_in(draft):
    page, o = draft
    form = _form(page)
    assert _shown(form) == [], "묻는 칸이 없다"
    band = page.split('id="next-step"', 1)[1].split("</section>", 1)[0]
    assert "읽고 맞으면 저장해요" in band and 'class="primary"' in band and page[page.index("<main"):].count('class="primary"') == 1
    text = _text(re.sub(r"<fieldset.*?</fieldset>", "", form, flags=re.S))
    for value in ("주차장 회의", "1월 2일", "태양광을 올리고 싶어 해요", "견적 보내기", "김하나", "그늘막이 필요해요", o.name, "이 고객의 프로젝트: 시범 사업", "홍길동"):
        assert value in text, value
    assert "AI가 썼어요 · 아직 확인 안 함" in page


def test_saving_the_draft_as_it_is_keeps_all_and_says_what_was_kept(draft, db, world):
    page, o = draft
    form = _PageForm("/activities")
    form.feed(page)
    r = world["me"].post("/activities", data=form.fields, follow_redirects=False)
    assert "activity_created.0.1.1" in r.headers["location"]
    a = db.query(Activity).one()
    assert (a.title, str(a.date), [f.task for f in a.follow_ups], [n.content for n in a.needs]) == ("주차장 회의", "2027-01-02", ["견적 보내기"], ["그늘막이 필요해요"])
    assert [x.id for x in a.opportunities] == [o.id] and [p.name for p in a.contacts] == ["홍길동"]


def test_saved_notice_counts_only_what_there_is():
    assert notices.lookup("activity_created.2.0").text == "기록을 저장했어요. 할 일 2건은 홈에 보여요."
    assert notices.lookup("activity_created.0.0").text == "기록을 저장했어요."
    assert notices.lookup("activity_created.x.1") is None and notices.lookup("activity_created.1") is None


# ---- 파일 올리기 ----

def test_upload_asks_for_files_and_folds_the_rest(world, worker_on):
    form = _form(world["me"].get("/intake/new").text)
    assert _shown(form) == ["files"]
    assert _folds(form)["more"] == (False, "파일 말고 더 적을 것이 있으면 글 붙여넣기 · 목록에서 알아볼 이름")
    assert 'class="primary">올리고 정리하기</button>' in form and "확인하고 저장해야 만들어요." in form


def test_upload_says_it_only_keeps_files_when_ai_is_off(world):
    form = _form(world["me"].get("/intake/new").text)
    assert 'class="primary">올려 두기</button>' in form and "올리고 정리하기" not in form


def test_text_only_upload_still_works_and_errors_reopen_the_fold(world, db):
    me = world["me"]
    r = _paste(me, "가" * 200_001, title="회의 메모")
    assert r.status_code == 400 and _folds(_form(r.text))["more"][0] and 'value="회의 메모"' in r.text
    assert me.post("/intake", data={"pasted_text": "회의에서 나눈 말", "note": "회의 묶음"}, follow_redirects=False).status_code == 303
    assert db.query(Intake).one().note == "회의 묶음"


# ---- 정리안 확인 ----

def test_plan_shows_rows_and_boxes_only_what_is_being_edited(world, db, settings):
    it, _, _ = ready_intake(db, settings, "hana")
    page = world["me"].get(f"/intake/{it.id}").text
    rows = re.findall(r'<section class="plan-item".*?</section>', page, re.S)
    assert len(rows) == 3 and all("boxed" not in r.split('<details class="plan-edit"')[0] and 'class="card plan-edit-body boxed"' in r for r in rows)
    assert all('name="skip_' in r and "이 항목 제외" in r for r in rows)
    assert "AI가 썼어요 · 아직 확인 안 함" in page and 'class="plan-form ai-draft"' in page
    side = page.split('<aside class="daside"', 1)[1].split("</aside>", 1)[0]
    assert "올린 파일 3" in side and side.count("/download") == 3 and ">이 묶음 버리기</a>" in side and ">파일 더 올리기</a>" in side


def test_long_parts_of_a_record_open_one_by_one(world, db, settings):
    it, _, _ = ready_intake(db, settings, "hana")
    page = world["me"].get(f"/intake/{it.id}").text
    act = next(r for r in re.findall(r'<section class="plan-item".*?</section>', page, re.S) if 'id="item-act1"' in r)
    assert re.findall(r'<details class="plan-part"( open)?>\s*<summary>([^<]+)</summary>', act) == [("", "정리한 내용"), ("", "원문"), ("", "고객 니즈 0"), ("", "이어질 것 2")]
    assert world["me"].post(f"/intake/{it.id}/apply", data=form_from_page(world["me"], it), follow_redirects=False).status_code == 303
    a = db.query(Activity).one()
    assert a.title == "한빛병원 통화" and a.summary_md and a.raw_text and [c.name for c in a.customers] == ["한빛병원"]  # 접힌 채로도 모두 저장된다


def test_an_empty_plan_says_what_to_do_next(world, db, settings):
    from tests.conftest import ready_bundle

    it = ready_bundle(db, settings, [("빈.txt", b"x")], "hana")
    band = world["me"].get(f"/intake/{it.id}").text.split('id="next-step"', 1)[1].split("</section>", 1)[0]
    assert "정리할 내용을 찾지 못했어요" in band and 'href="/intake/new">파일 더 올리기</a>' in band and "저장하기" not in band
