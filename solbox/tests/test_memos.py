"""메모함 (2026-12-08): 띵즈 업무 할 일을 연결 열쇠로 받아 그 사람의 메모로 쌓고, 골라서 활동 기록으로 남긴다."""
import json
import re
from datetime import date

import pytest
from conftest import make_user

from app import thingz
from app.ai.queue import process_next
from app.models import Activity, Memo, ThingzKey, User


def _key(db, username="kim"):
    user = db.query(User).filter_by(username=username).one()
    return thingz.new_key(db, user)


def _send(client, key, items):
    return client.post("/api/thingz/memos", content=json.dumps({"items": items}), headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})


TODO = {"id": "t1", "title": "견적서 보내기", "notes": "김과장 메일로", "area": "업무", "project": "한빛병원 제안", "status": "done",
        "completedAt": "2026-12-08T09:30:00+09:00[Asia/Seoul]", "checklist": [{"title": "단가 확인", "done": True}],
        "links": [{"url": "https://example.com/a", "title": "견적 양식"}, {"url": "javascript:alert(1)", "title": "x"}]}


# ---------- 받기 API ----------

def test_api_saves_and_updates_memos_for_the_key_owner(user_client, client, db):
    key = _key(db)
    r = _send(client, key, [TODO, {"id": "t2", "title": "회의 준비", "status": "open"}])
    assert r.status_code == 200 and r.json() == {"ok": True, "created": 2, "updated": 0, "removed": 0}
    assert r.headers["access-control-allow-origin"] == "*"
    m = db.query(Memo).filter_by(source_id="t1").one()
    assert (m.title, m.project, m.status, m.completed_on) == ("견적서 보내기", "한빛병원 제안", "done", date(2026, 12, 8))
    assert m.links == [{"url": "https://example.com/a", "title": "견적 양식"}]  # http(s) 주소만
    assert m.owner_id == db.query(User).filter_by(username="kim").one().id
    # 같은 할 일을 다시 보내면 고쳐 쓴다
    r = _send(client, key, [{**TODO, "title": "견적서 보내기 (수정)"}])
    assert r.json()["updated"] == 1 and db.query(Memo).count() == 2
    db.expire_all()
    assert db.query(Memo).filter_by(source_id="t1").one().title == "견적서 보내기 (수정)"
    assert db.get(ThingzKey, m.owner_id).last_used_at is not None


def test_removed_items_are_hidden_and_come_back(user_client, client, db):
    key = _key(db)
    _send(client, key, [TODO])
    assert _send(client, key, [{"id": "t1", "removed": True}, {"id": "never", "removed": True}]).json()["removed"] == 1
    db.expire_all()
    assert db.query(Memo).one().removed is True and db.query(Memo).count() == 1  # 없던 할 일의 지움은 만들지 않는다
    assert "견적서 보내기" not in user_client.get("/memos?box=all").text
    _send(client, key, [TODO])
    db.expire_all()
    assert db.query(Memo).one().removed is False


@pytest.mark.parametrize("auth", [None, "Bearer tz_wrong", "Basic abc", "Bearer "])
def test_api_rejects_missing_or_wrong_key(client, user_client, db, auth):
    headers = {"Authorization": auth} if auth else {}
    r = client.post("/api/thingz/memos", content=json.dumps({"items": [TODO]}), headers=headers)
    assert r.status_code == 401 and r.json()["ok"] is False and db.query(Memo).count() == 0
    assert client.get("/api/thingz/ping", headers=headers).status_code == 401


def test_inactive_user_key_and_new_key_replace_old(client, user_client, db):
    old = _key(db)
    new = _key(db)
    assert _send(client, old, [TODO]).status_code == 401  # 새로 만들면 전 열쇠는 못 쓴다
    assert client.get("/api/thingz/ping", headers={"Authorization": f"Bearer {new}"}).json() == {"ok": True, "name": "kim"}
    db.query(User).filter_by(username="kim").one().is_active = False
    db.commit()
    assert _send(client, new, [TODO]).status_code == 401


@pytest.mark.parametrize("body", ["not json", json.dumps({"items": "x"}), json.dumps({"items": [{"title": "번호 없음"}]}),
                                  json.dumps({"items": [{"id": "x"}] * 501}), json.dumps([1])])
def test_api_rejects_bad_bodies(client, user_client, db, body):
    key = _key(db)
    r = client.post("/api/thingz/memos", content=body, headers={"Authorization": f"Bearer {key}"})
    assert r.status_code == 400 and r.json()["ok"] is False and db.query(Memo).count() == 0


def test_preflight_allows_cross_origin_and_private_network(client):
    r = client.options("/api/thingz/memos", headers={"Origin": "https://things.example.workers.dev", "Access-Control-Request-Method": "POST",
                                                     "Access-Control-Request-Headers": "authorization, content-type", "Access-Control-Request-Private-Network": "true"})
    assert r.status_code == 204
    assert r.headers["access-control-allow-private-network"] == "true"
    assert "Authorization" in r.headers["access-control-allow-headers"] and "POST" in r.headers["access-control-allow-methods"]


def test_memos_belong_to_their_owner(app, client, user_client, db):
    make_user(db, "lee")
    _send(client, _key(db, "lee"), [{"id": "x", "title": "이대리 메모"}])
    _send(client, _key(db), [TODO])
    page = user_client.get("/memos?box=all").text
    assert "견적서 보내기" in page and "이대리 메모" not in page
    lee_memo = db.query(Memo).filter_by(source_id="x").one()
    page = user_client.get(f"/activities/new?memo={lee_memo.id}").text
    assert "이대리 메모" not in page and 'name="memo_id"' not in page  # 남의 메모로는 채우지 않는다


# ---------- 메모함 화면·메뉴 ----------

def test_memo_box_in_today_menu_and_tabs(user_client, client, db):
    page = user_client.get("/memos").text
    assert 'href="/memos"' in page and "메모함" in page
    assert "내 정보 › 띵즈 연결" in page  # 아직 연결하지 않았다
    key = _key(db)
    _send(client, key, [TODO, {"id": "t2", "title": "회의 준비", "status": "open"}])
    page = user_client.get("/memos").text
    assert "견적서 보내기" in page and "회의 준비" in page and "내 정보 › 띵즈 연결" not in page
    assert f'href="/activities/new?memo={db.query(Memo).filter_by(source_id="t1").one().id}"' in page
    assert "업무 › 한빛병원 제안" in page and "12월 8일" in page
    assert "견적서" in user_client.get("/memos?q=견적").text and "회의 준비" not in user_client.get("/memos?q=견적").text


def test_account_makes_shows_once_and_drops_key(user_client, db):
    page = user_client.get("/account").text
    assert "띵즈 연결" in page and "연결 열쇠 만들기" in page
    r = user_client.post("/account/thingz-key")
    key = re.search(r'data-testid="thingz-key">([^<]+)<', r.text).group(1)
    assert key.startswith("tz_") and "http://testserver" in r.text
    row = db.query(ThingzKey).one()
    assert row.key_hash != key  # 해시만 둔다
    assert key not in user_client.get("/account").text and "열쇠 새로 만들기" in user_client.get("/account").text
    r = user_client.post("/account/thingz-key/disconnect", follow_redirects=False)
    assert r.status_code == 303 and "notice=thingz_disconnected" in r.headers["location"]
    assert db.query(ThingzKey).count() == 0


# ---------- 활동 기록으로 남기기 ----------

def test_memo_prefills_activity_and_raw_save_links_it(user_client, client, db):
    _send(client, _key(db), [TODO])
    m = db.query(Memo).one()
    page = user_client.get(f"/activities/new?memo={m.id}").text
    assert f'name="memo_id" value="{m.id}"' in page and "메모함의 띵즈 메모에서 채웠어요" in page
    assert "견적서 보내기\n프로젝트: 한빛병원 제안\n완료: 2026-12-08\n\n김과장 메일로\n\n[x] 단가 확인\n\n견적 양식 https://example.com/a</textarea>" in page
    r = user_client.post("/activities/raw", data={"raw_text": thingz.memo_text(m), "memo_id": str(m.id)}, follow_redirects=False)
    a = db.query(Activity).one()
    assert r.headers["location"].startswith(f"/activities/{a.id}")
    db.expire_all()
    assert db.query(Memo).one().activity_id == a.id
    page = user_client.get("/memos").text
    assert "견적서 보내기" not in page  # 남길 메모에서 빠지고
    assert f'href="/activities/{a.id}"' in user_client.get("/memos?box=recorded").text  # 기록함에
    # 활동 기록을 지우면 다시 남길 메모로
    user_client.post(f"/activities/{a.id}/delete")
    db.expire_all()
    assert db.query(Memo).one().activity_id is None


def test_someone_elses_memo_id_is_not_linked(app, user_client, client, db):
    make_user(db, "lee")
    _send(client, _key(db, "lee"), [{"id": "x", "title": "이대리 메모"}])
    m = db.query(Memo).one()
    user_client.post("/activities/raw", data={"raw_text": "메모", "memo_id": str(m.id)})
    db.expire_all()
    assert db.query(Activity).count() == 1 and db.query(Memo).one().activity_id is None


@pytest.mark.usefixtures("worker_on")
def test_ai_draft_from_memo_links_on_save(app, user_client, client, db, settings, fake_claude):
    fake_claude.set(mode="ok", result=json.dumps({"title": "견적 송부", "kind": "call"}))
    _send(client, _key(db), [TODO])
    m = db.query(Memo).one()
    url = user_client.post("/activities/draft", data={"raw_text": thingz.memo_text(m), "memo_id": str(m.id)}, follow_redirects=False).headers["location"]
    process_next(app.state.session_factory, app.state.runner, settings)
    page = user_client.get(url).text
    assert f'name="memo_id" value="{m.id}"' in page
    r = user_client.post("/activities", data={"raw_text": "원문", "title": "견적 송부", "kind": "call", "date": "2026-12-08", "memo_id": str(m.id)}, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    assert db.query(Memo).one().activity_id == db.query(Activity).one().id


# ---------- 회의 녹음 메모 ([회의], 2026-12-09) ----------

MEETING = {"id": "m1", "title": "[회의] 2026-12-09 14:30", "notes": "한빛병원 김과장과 전력비 절감 얘기를 했다. 다음 주 금요일까지 견적을 보내기로 했다.",
           "area": "업무", "status": "done", "completedAt": "2026-12-09T14:31:00+09:00[Asia/Seoul]"}


def test_is_meeting_and_day():
    def memo(title, completed_on=None):
        return Memo(title=title, completed_on=completed_on)

    assert thingz.is_meeting(memo("[회의] 2026-12-09 14:30")) and thingz.meeting_day(memo("[회의] 2026-12-09 14:30")) == date(2026, 12, 9)
    m = memo(" [회의] 주간", date(2026, 12, 8))
    assert thingz.is_meeting(m) and thingz.meeting_day(m) == date(2026, 12, 8)
    assert not thingz.is_meeting(memo("주간 [회의]")) and not thingz.is_meeting(memo("")) and not thingz.is_meeting(memo("회의"))
    assert thingz.meeting_day(memo("[회의] 2026-13-40", date(2026, 12, 7))) == date(2026, 12, 7)  # 없는 날짜는 완료 날짜로
    assert thingz.meeting_day(memo("[회의] 주간")) is None


def _meeting(client, db):
    _send(client, _key(db), [MEETING, TODO])
    return db.query(Memo).filter_by(source_id="m1").one()


def test_memo_list_meeting_button(user_client, client, db):
    m = _meeting(client, db)
    other = db.query(Memo).filter_by(source_id="t1").one()
    page = user_client.get("/memos").text
    rows = {row_id: row for row in page.split("<tr>")[1:] for row_id in ("m1", "t1") if (MEETING["title"] if row_id == "m1" else TODO["title"]) in row}
    assert "회의 녹음" in rows["m1"] and f'action="/activities/draft/memo/{m.id}"' in rows["m1"] and "회의 정리" in rows["m1"]
    assert "활동 기록으로 남기기" not in rows["m1"] and 'name="_tok"' in rows["m1"]
    assert f'href="/activities/new?memo={m.id}"' in rows["m1"]  # 제목을 누르면 전사본을 먼저 본다
    assert "회의 녹음" not in rows["t1"] and "회의 정리" not in rows["t1"] and f'href="/activities/new?memo={other.id}"' in rows["t1"]
    assert "활동 기록으로 남기기" in rows["t1"]


@pytest.mark.usefixtures("worker_on")
def test_meeting_draft_enqueues_transcript_job_and_save_links_memo(app, user_client, client, db, settings, fake_claude):
    from app.models import AIJob

    fake_claude.set(mode="ok", result=json.dumps({"title": "한빛병원 미팅", "kind": "meeting", "date": ""}))
    m = _meeting(client, db)
    r = user_client.post(f"/activities/draft/memo/{m.id}", data={"_tok": "tok-1"}, follow_redirects=False)
    assert r.status_code == 303
    url = r.headers["location"]
    job = db.query(AIJob).one()
    assert url == f"/activities/draft/{job.id}" and job.kind == "activity_structure"
    assert job.input["transcript"] is True and job.input["day"] == "2026-12-09" and job.input["memo_id"] == m.id
    assert job.input["raw_text"].startswith("[회의] 2026-12-09 14:30") and "전력비 절감 얘기" in job.input["raw_text"]
    process_next(app.state.session_factory, app.state.runner, settings)
    assert "## 받아쓴 글" in fake_claude.calls()[0]["stdin"]
    page = user_client.get(url).text
    assert f'name="memo_id" value="{m.id}"' in page and 'value="2026-12-09"' in page  # 날짜는 녹음한 날
    r = user_client.post("/activities", data={"raw_text": job.input["raw_text"], "title": "한빛병원 미팅", "kind": "meeting", "date": "2026-12-09", "memo_id": str(m.id)}, follow_redirects=False)
    assert r.status_code == 303
    db.expire_all()
    activity = db.query(Activity).one()
    assert db.get(Memo, m.id).activity_id == activity.id and "전력비 절감 얘기" in activity.raw_text


def test_meeting_draft_other_users_memo_404(app, user_client, client, db):
    from app.models import AIJob

    make_user(db, "lee", name="이대리")
    _send(client, _key(db, "lee"), [MEETING])
    m = db.query(Memo).one()
    assert user_client.post(f"/activities/draft/memo/{m.id}", follow_redirects=False).status_code == 404
    assert user_client.post("/activities/draft/memo/999999", follow_redirects=False).status_code == 404
    assert db.query(AIJob).count() == 0


def test_meeting_draft_recorded_memo_redirects_without_job(app, user_client, client, db):
    from app.models import AIJob

    m = _meeting(client, db)
    user_client.post("/activities/raw", data={"raw_text": thingz.memo_text(m), "memo_id": str(m.id)})
    db.expire_all()
    activity_id = db.get(Memo, m.id).activity_id
    assert activity_id is not None
    r = user_client.post(f"/activities/draft/memo/{m.id}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/activities/{activity_id}"
    assert db.query(AIJob).count() == 0


def test_meeting_draft_removed_memo_404(app, user_client, client, db):
    from app.models import AIJob

    key = _key(db)
    _send(client, key, [MEETING])
    m = db.query(Memo).one()
    _send(client, key, [{"id": "m1", "removed": True}])
    assert user_client.post(f"/activities/draft/memo/{m.id}", follow_redirects=False).status_code == 404
    assert db.query(AIJob).count() == 0


def test_meeting_draft_ai_off_keeps_text(app, user_client, client, db, monkeypatch):
    from app.ai import gate
    from app.models import AIJob

    m = _meeting(client, db)
    monkeypatch.setattr(gate, "ai_is_off", lambda request: True)
    r = user_client.post(f"/activities/draft/memo/{m.id}", data={"_tok": "tok-1"}, follow_redirects=False)  # 화면의 폼은 늘 표를 보낸다
    assert r.status_code == 409
    assert "전력비 절감 얘기" in r.text and f'name="memo_id" value="{m.id}"' in r.text  # 전사본이 채워진 메모 화면
    assert db.query(AIJob).count() == 0


@pytest.mark.usefixtures("worker_on")
def test_ai_draft_from_the_memo_page_of_a_meeting_memo_uses_transcript_rules(app, user_client, client, db, settings, fake_claude):
    """제목을 눌러 전사본을 읽은 뒤(휴대폰은 이 길뿐이다) "AI로 정리"를 눌러도 받아쓰기 규칙으로 정리한다. 보통 메모는 그대로."""
    from app.models import AIJob

    fake_claude.set(mode="ok", result=json.dumps({"title": "x", "kind": "meeting"}))
    m = _meeting(client, db)
    other = db.query(Memo).filter_by(source_id="t1").one()
    user_client.post("/activities/draft", data={"raw_text": thingz.memo_text(m) + "\n(손으로 덧붙인 줄)", "memo_id": str(m.id)}, follow_redirects=False)
    user_client.post("/activities/draft", data={"raw_text": thingz.memo_text(other), "memo_id": str(other.id)}, follow_redirects=False)
    meeting_job, plain_job = db.query(AIJob).order_by(AIJob.id).all()
    assert meeting_job.input["transcript"] is True and meeting_job.input["day"] == "2026-12-09" and "(손으로 덧붙인 줄)" in meeting_job.input["raw_text"]
    assert "transcript" not in plain_job.input and "day" not in plain_job.input
