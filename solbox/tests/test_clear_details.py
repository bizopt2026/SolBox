"""상세와 만들기 화면을 더 쉽게 (2027-01-01, 다섯째 채점의 "리서치 화면" 줄 15·18·19·20): 꼭 필요한 칸만 먼저, 할 일 하나, 같은 말을 되풀이하지 않기. 폼 이름과 저장 값은 그대로다."""
import re
from datetime import datetime
from pathlib import Path

from sqlalchemy import select

from app.models import AIJob, BM, DeptOppSolution, ResearchReport, ResearchRun, Solution
from tests.conftest import _logged_in_client, make_user, nloc
from tests.test_more_details_look import _bid, _dept, _material, _page
from tests.test_next_step_screens import _blue, _opp, _strip, _text, world  # noqa: F401

APP_JS = Path(__file__).resolve().parents[1] / "app" / "static" / "app.js"
BM_FIELDS = {"name", "summary", "target_customers", "revenue_model", "business_type", "memo"}


def _form(html, action):
    """(폼 전체, 접힌 것을 뺀 나머지)"""
    form = re.search(rf'<form method="post" action="{re.escape(action)}".*?</form>', html, re.S).group(0)
    return form, re.sub(r"<details.*?</details>", "", form, flags=re.S)


def _names(html):
    return set(re.findall(r'<(?:input|select|textarea)[^>]* name="([^"]+)"', html)) - {"_tok", "kind"}


def _fold(html, cls):
    return re.search(rf'<details class="[^"]*{cls}[^"]*"[^>]*>.*?</details>', html, re.S).group(0)


# ---- 사업 모델 만들기 ----

def test_business_model_form_asks_two_things_first(user_client, db):
    db.add(Solution(name="냉난방 진단"))
    db.commit()
    for url, button, extra in (("/bms/new", "사업 모델 만들기", {"op_status", "dept"}), ("/bms/new?kind=new", "신규 사업 만들기", {"dev_stage"})):
        form, shown = _form(_page(user_client, url), "/bms")
        assert _names(shown) == {"name", "summary"}, url
        assert _names(form) == BM_FIELDS | extra | {"solution_ids"}, url  # 접혀 있어도 모두 보낸다
        assert f">{button}</button>" in form and ">저장</button>" not in form


def test_folded_fields_are_still_saved(user_client, db):
    s = Solution(name="냉난방 진단")
    db.add(s)
    db.commit()
    r = user_client.post("/bms", data={"kind": "existing", "name": "지붕 임대", "summary": "빌려서 발전해요", "op_status": "running", "dept": "1팀", "revenue_model": "임대료",
                                       "target_customers": "학교", "business_type": "build", "solution_ids": [s.id], "memo": "메모"}, follow_redirects=False)
    bm = db.scalar(select(BM))
    assert nloc(r) == f"/bms/{bm.id}?notice=created.bm"
    assert (bm.summary, bm.op_status, bm.dept, bm.revenue_model, bm.target_customers, bm.business_type, [x.id for x in bm.solutions], bm.memo) == (
        "빌려서 발전해요", "running", "1팀", "임대료", "학교", "build", [s.id], "메모")
    edit = _page(user_client, f"/bms/{bm.id}/edit")  # 고치기는 모두 펴서 보인다
    assert 'name="revenue_model"' in _form(edit, f"/bms/{bm.id}")[1] and ">저장</button>" in edit


def test_new_business_is_called_new_business_after_making(user_client, db):
    r = user_client.post("/bms", data={"kind": "new", "name": "학교 지붕", "dev_stage": "idea"}, follow_redirects=False)
    bm = db.scalar(select(BM))
    assert nloc(r) == f"/bms/{bm.id}?notice=created.bm_new"
    page = _page(user_client, r.headers["location"])
    assert "신규 사업을 만들었어요" in page and "사업 모델을 만들었어요" not in page


def test_ai_planning_asks_two_things_and_folds_the_materials(user_client, db, worker_on):
    db.add_all([Solution(name=f"솔루션 {i}") for i in range(30)])
    db.commit()
    form, shown = _form(_page(user_client, "/bm-lab/new"), "/bm-lab")
    assert _names(shown) == {"name", "memo"} and 'type="checkbox"' not in shown and form.count('name="solution_ids"') == 30
    assert ">AI 초안 받기</button>" in shown and "<details" in form and " open" not in _fold(form, "form-more").split(">")[0]
    narrowed = _form(_page(user_client, "/bm-lab/new?name=기획&field_id="), "/bm-lab")[0]  # "분야로 좁혀 보기"를 누른 뒤에는 편 채로
    assert " open" in _fold(narrowed, "form-more").split(">")[0] and 'value="기획"' in narrowed


# ---- 사업 모델 상세 ----

def test_failed_draft_is_told_once(user_client, db, worker_on):
    bm = BM(name="학교 지붕", kind="new", dev_stage="idea")
    db.add(bm)
    db.flush()
    job = AIJob(kind="bm_ideas", input={"bm_id": bm.id}, status="failed", error_kind="timeout", finished_at=datetime.now())
    db.add(job)
    db.flush()
    bm.active_job_id = job.id
    db.commit()
    page = _page(user_client, f"/bms/{bm.id}")
    strip = _text(_strip(page))
    assert "AI 초안을 다시 받아요" in strip and len(_blue(page)) == 1
    assert page.count('role="alert"') == 1 and "다시 만들어 주세요" not in page


def test_used_business_model_has_no_delete_button_but_says_why(admin_client, db, world):  # noqa: F811
    bm = BM(name="지붕 임대", kind="existing")
    db.add(bm)
    db.commit()
    assert f'data-confirm-post="/bms/{bm.id}/delete"' in _page(admin_client, f"/bms/{bm.id}")
    _opp(db, world, bm_id=bm.id)
    page = _page(admin_client, f"/bms/{bm.id}")
    assert f'data-confirm-post="/bms/{bm.id}/delete"' not in page and "쓰는 영업기회·제안·프로젝트가 있어 지울 수 없어요." in page


def test_launched_business_can_still_ask_for_a_draft(user_client, db):
    bm = BM(name="학교 지붕", kind="new", dev_stage="dropped", revenue_model="임대료")
    db.add(bm)
    db.commit()
    assert f'action="/bms/{bm.id}/ideas"' in _page(user_client, f"/bms/{bm.id}")


# ---- 리서치 ----

def test_material_without_source_asks_for_the_source_first(user_client, db):
    me = make_user(db, "hana")
    s = _material(db, me, opened=True)
    rep = db.scalar(select(ResearchReport))
    rep.trends = [{**rep.trends[0], "sources": []}]
    db.commit()
    page = _page(user_client, f"/research/candidates/{s.id}")
    strip = _text(_strip(page))
    assert "출처부터 찾아요" in strip and "제안이나 사업 방향의 근거가 돼요" not in strip and _blue(page) == [("a", "#r-memo")] and 'id="r-memo"' in page
    s.candidate_memo = "안내서 3쪽"
    db.commit()
    strip = _text(_strip(_page(user_client, f"/research/candidates/{s.id}")))
    assert "출처를 확인한 뒤에 근거로 써요" in strip and "제안이나 사업 방향의 근거가 돼요" not in strip


def test_empty_survey_says_what_to_do_next(user_client, db):
    run = ResearchRun(trigger="schedule", status="done", finished_at=datetime.now())
    db.add(run)
    db.commit()
    page = _page(user_client, f"/research/runs/{run.id}")
    assert "궁금한 것이 있으면 질문을 맡겨 보세요." in page and 'href="/research/ask"' in page


def test_research_words_are_one(user_client):
    for url in ("/research", "/research/ask"):
        page = _page(user_client, url)
        assert "맡기기" in page and "의뢰" not in page, url


# ---- 입찰 공고 · 본부 영업기회 ----

def test_partner_candidates_keep_the_long_rule_folded(user_client, db):
    n = _bid(db)
    page = _page(user_client, f"/bids/{n.id}")
    how = _fold(page, "cand-how")
    assert "어떻게 찾나요?" in how and "1/3~3배" in how and "1/3~3배" not in page.replace(how, "")


def test_department_record_folds_the_search_once_a_solution_is_picked(user_client, db):
    d, s = _dept(db), Solution(name="냉난방 진단")
    db.add(s)
    db.flush()
    db.add(DeptOppSolution(dept_opportunity_id=d.id, solution_id=s.id))
    db.commit()
    fold = _fold(_page(user_client, f"/dept-opportunities/{d.id}"), "r-write")
    assert "다른 솔루션 더 찾기" in fold and " open" not in fold.split(">")[0]
    assert " open" in _fold(_page(user_client, f"/dept-opportunities/{d.id}?pick=1"), "r-write").split(">")[0]  # 띠의 "솔루션 바꾸기"로 오면 편다


# ---- 팀 대화 ----

def test_typed_name_counts_as_picked_and_a_miss_is_told():
    """직접 친 "@이름"은 보내기 전에 고른 것으로 바꾸고(서버는 번호만 받는다), 부르지 못한 이름은 글을 보낸 뒤에 알린다."""
    js = APP_JS.read_text(encoding="utf-8")
    send = js[js.index("var missed = callTyped(sent)"):]
    assert send.index("callTyped(sent)") < send.index('body.append("to", id)') < send.index("say(missed)")
    assert "부르지 못했어요" in js


def test_admin_without_a_team_gets_the_place_to_set_it(app, db):
    page = _logged_in_client(app, db, "boss", "admin").get("/team-chat").text
    assert '<a href="/admin/users">관리 › 사용자</a>' in page and "관리자에게" not in page
    page = _logged_in_client(app, db, "solo", "user").get("/team-chat").text
    assert "관리자에게 팀을 정해 달라고" in page and "/admin/users" not in page
