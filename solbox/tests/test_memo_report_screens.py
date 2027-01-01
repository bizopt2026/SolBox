"""받은 메모와 업무 보고를 더 직관적으로 (2027-01-01): 화면마다 큰 버튼 하나, 빈 화면마다 다음 할 일, 저장하지 않고 넘어가는 버튼 없음, "줄 더하기"가 표에서도 움직임."""
import re
from datetime import date
from pathlib import Path

import pytest

from app.models import Memo, Report, ReportPlanItem, Team, User
from tests.conftest import make_user, nloc
from tests.test_memos import TODO, _key, _send
from tests.test_report_routes import W1, W2, _form_rev, _prev_with_items, _report
from tests.test_team_visibility import _login

APP = Path(__file__).resolve().parents[1] / "app"


def primaries(html: str) -> list[str]:
    """본문에서 눈에 띄는(파란) 버튼의 글. 숨긴 막대(고른 메모)와 접힌 구역은 뺀다."""
    main = html.split("<main", 1)[1].split("</main>")[0]
    main = re.sub(r'<form[^>]*id="memo-bulk".*?</form>', "", main, flags=re.S)
    main = re.sub(r"<details(?![^>]* open).*?</details>", "", main, flags=re.S)
    return [re.sub(r"<[^>]+>|\s+", " ", t).strip() for t in re.findall(r'<(?:a|button)[^>]*class="[^"]*\bprimary\b[^"]*"[^>]*>(.*?)</(?:a|button)>', main, re.S)]


# ---- 받은 메모 ----

def test_empty_memo_screen_has_one_next_step(user_client, client, db):
    html = user_client.get("/memos").text
    assert primaries(html) == ["띵즈 연결하기"] and 'href="/account#thingz"' in html and html.count("띵즈와 이어요") == 1
    _key(db)
    html = user_client.get("/memos").text
    assert primaries(html) == [] and "새로 온 메모가 없어요" in html
    assert primaries(user_client.get("/memos?box=recorded").text) == []


def test_other_boxes_point_to_memos_left(user_client, client, db):
    _send(client, _key(db), [TODO])
    for box in ("recorded", "skipped"):
        assert primaries(user_client.get(f"/memos?box={box}").text) == ["남길 메모 1건 보기"]
    assert "조건 지우기" in user_client.get("/memos?q=없는말").text


def _waiting(db, owner="kim"):
    from app import ontology
    from app.models import Activity

    who = db.query(User).filter_by(username=owner).one()
    a = Activity(raw_text="", title="가상 회의", created_by_id=who.id, review_state=ontology.REVIEW_PENDING)
    db.add(a)
    db.flush()
    db.add(Memo(owner_id=who.id, source="thingz", source_id=f"w-{owner}", title="회의", notes="", checklist=[], links=[], activity_id=a.id))
    db.commit()


def test_waiting_minutes_are_the_next_step(user_client, client, db):
    _waiting(db)
    html = user_client.get("/memos").text
    assert primaries(html) == ["확인하기"] and "회의록 1건을 확인해요" in html and re.search(r'href="/memos\?box=recorded#memo-\d+" id="memo-waiting"', html)
    _send(client, _key(db), [TODO])
    html = user_client.get("/memos").text
    assert 'id="memo-waiting"' in html and "회의록 1건을 확인해요" in html
    assert re.search(r'href="#memo-\d+" id="memo-waiting"', user_client.get("/memos?box=recorded").text)  # 기록함에서는 그 줄로 바로


def test_waiting_count_is_only_mine(app, user_client, db):
    make_user(db, "lee")
    _waiting(db, "lee")
    assert "건을 확인해요" not in user_client.get("/memos").text
    assert "회의록 1건을 확인해요" in _login(app, "lee").get("/memos").text


# ---- 업무 보고: 화면마다 큰 버튼 하나 ----

def test_each_report_step_has_one_main_button(user_client, db):
    _prev_with_items(db, 2)
    r = user_client.post("/reports", data={"unit": "week", "day": "2026-11-24"}, follow_redirects=False)
    rid = int(re.search(r"/reports/(\d+)", r.headers["location"]).group(1))
    want = {"overview": "빈 곳 채우기", "result": "지난 계획 점검으로 →", "check": "저장하고 다음 계획으로", "plan": "저장하고 계획 확정", "files": "빈 곳 채우기"}
    for step, label in want.items():
        html = user_client.get(f"/reports/{rid}?step={step}").text
        assert primaries(html) == [label], step
    assert "저장하고 확정" in user_client.get(f"/reports/{rid}").text  # 빈 곳이 있어도 확정할 수 있다 (보통 버튼)


def test_draft_is_the_main_button_until_it_is_used(user_client, db):
    rep = _report(db, W2, plan_draft={"direction": "", "items": [{"task": "새 일", "owner": "", "due": None, "customer": "", "note": "", "carried_from": None}]})
    html = user_client.get(f"/reports/{rep.id}?step=plan").text
    assert primaries(html) == ["이 초안 쓰기"] and "계획 확정은 표대로만 해요" in html


def test_first_report_has_no_check_to_save(user_client, db):
    rep = _report(db, W2)
    assert primaries(user_client.get(f"/reports/{rep.id}?step=check").text) == ["다음 계획으로 →"]


def test_check_saves_and_moves_on(user_client, db):
    _, (a, b) = _prev_with_items(db, 2)
    rep = _report(db, W2)
    data = {"_rev": _form_rev(user_client.get(f"/reports/{rep.id}?step=check").text, f"/reports/{rep.id}/check"), "go": "plan",
            "item_id": [str(a.id), str(b.id)], f"result_{a.id}": "done", f"result_{b.id}": "doing"}
    r = user_client.post(f"/reports/{rep.id}/check", data=data, follow_redirects=False)
    assert nloc(r) == f"/reports/{rep.id}?step=plan&notice=report_checked"
    db.expire_all()
    assert a.result == "done" and [i.carried_from_id for i in db.get(Report, rep.id).plan_items] == [b.id]


def test_plan_saves_and_confirms_together(user_client, db):
    rep = _report(db, W2)
    html = user_client.get(f"/reports/{rep.id}?step=plan").text
    data = {"_rev": _form_rev(html, f"/reports/{rep.id}/plan"), "pi_id": ["", ""], "pi_task": ["가상 할 일", "뺄 일"], "pi_owner": ["", ""], "pi_due": ["", ""],
            "pi_note": ["", ""], "pi_customer": ["", ""], "pi_drop": ["1"], "act": "confirm"}
    r = user_client.post(f"/reports/{rep.id}/plan", data=data, follow_redirects=False)
    assert nloc(r) == f"/reports/{rep.id}?step=files&notice=report_confirmed"
    db.expire_all()
    rep = db.get(Report, rep.id)
    assert rep.status == "confirmed" and rep.snapshot and [i.task for i in rep.plan_items] == ["가상 할 일"] and rep.section_notes["plan"]
    assert user_client.post(f"/reports/{rep.id}/plan", data=data).status_code == 409


def test_stale_plan_is_not_confirmed(user_client, db):
    rep = _report(db, W2)
    r = user_client.post(f"/reports/{rep.id}/plan", data={"_rev": "old", "pi_id": [""], "pi_task": ["쓴 일"], "act": "confirm"})
    assert r.status_code == 409 and 'value="쓴 일"' in r.text
    db.expire_all()
    assert db.get(Report, rep.id).status == "draft"


def test_enter_in_the_plan_only_saves(user_client, db):
    """칸에서 Enter 를 누르면 폼의 첫 제출 단추가 눌린다: 확정이 아니라 저장이어야 한다."""
    rep = _report(db, W2)
    html = user_client.get(f"/reports/{rep.id}?step=plan").text
    form = html.split(f'action="/reports/{rep.id}/plan"')[1].split("</form>")[0]
    first = re.search(r'<button type="submit"[^>]*>', form).group(0)
    assert 'value="confirm"' not in first and 'aria-hidden="true"' in first and 'tabindex="-1"' in first


def test_files_come_first_after_confirm(user_client, db):
    rep = _report(db, W2)
    user_client.post(f"/reports/{rep.id}/confirm")
    html = user_client.get(f"/reports/{rep.id}").text
    assert primaries(html) == [] and "AI가 보고 문구를 다듬고 있어요" in html, "다듬는 동안에는 파란 버튼을 두지 않는다"
    form = html.split('id="report-build"')[1].split("</form>")[0]
    assert '<button type="submit" class="button ghost">지금 만들기</button>' in form and "확정 풀고 고치기" in html
    db.expire_all()
    db.get(Report, rep.id).active_job.status = "done"
    db.commit()
    html = user_client.get(f"/reports/{rep.id}").text
    assert primaries(html) == ["파일 만들기"] and "지금 만들기" not in html and html.index('id="report-do"') < html.index('id="confirm"') < html.index('id="report-notes"')
    r = user_client.post(f"/reports/{rep.id}/files", data={"fmt": "md"})
    assert primaries(r.text) == ["보고서 내려받기"]


# ---- 만들기·목록 ----

def test_new_report_shows_the_period_right_away(user_client, db):
    html = user_client.get("/reports/new?unit=week&day=2026-11-24").text
    assert 'id="period-box"' in html and 'hx-select="#period-box"' in html and 'hx-params="unit,day,team"' in html
    assert 'formaction="/reports/new"' in html  # 스크립트가 없어도 볼 수 있다
    assert "이미 있는 보고" not in html
    _report(db, W2)
    box = user_client.get("/reports/new?unit=week&day=2026-11-24").text.split('id="period-box"')[1].split("</div>")[0]
    assert "이미 있는 보고" in box


def test_list_offers_to_continue_my_teams_report(app, db):
    a, b = Team(name="가상 1팀"), Team(name="가상 2팀")
    db.add_all([a, b])
    db.flush()
    make_user(db, "me").team_id = a.id
    make_user(db, "you").team_id = b.id
    db.commit()
    mine, theirs = _report(db, W1, team_id=a.id), _report(db, W2, team_id=b.id)
    me = _login(app, "me")
    line = lambda c: (re.search(r'id="report-resume".*?</p>', c.get("/reports").text, re.S) or [""])[0]  # noqa: E731
    assert f'href="/reports/{mine.id}"' in line(me) and f'/reports/{theirs.id}"' not in line(me)
    mine.status = "confirmed"
    db.commit()
    assert line(me) == ""


# ---- 줄 더하기 ----

@pytest.mark.parametrize("step,box", [("plan", "plan-rows"), ("overview", "ov-plan-rows")])
def test_add_row_button_has_rows_to_copy(user_client, db, step, box):
    """전에는 표의 줄에 `.gridrow` 가 없어 단추를 눌러도 줄이 늘지 않았다: 스크립트가 표·목록의 자식을 줄로 본다."""
    rep = _report(db, W2)
    db.add(ReportPlanItem(report_id=rep.id, task="있던 일", due=date(2026, 12, 1)))
    db.commit()
    html = user_client.get(f"/reports/{rep.id}?step={step}").text
    assert f'data-add-row="{box}"' in html and f'id="{box}"' in html
    js = (APP / "static" / "app.js").read_text(encoding="utf-8")
    assert "if (!rows.length) rows = box.children;" in js
