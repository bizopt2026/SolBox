"""UX 개선 1·2: 결과 알림(한 곳의 코드 표)과 삭제 확인 단계."""
import re
import time

import pytest

from app import notices, ontology
from app.models import Activity, Customer, Intake, Opportunity, Partner, Project, Proposal, ResearchRun, ResearchTopic, Solution, SolutionFile
from tests.conftest import make_user, route_table, nloc


def nloc_s(url: str) -> str:
    return re.sub(r"&nt=\d+", "", url)


# ---- 알림 코드 표 ----

def test_known_codes_have_korean_text_and_tone():
    assert notices.lookup("saved").text == "저장했어요."
    assert notices.lookup("deleted").text.startswith("지웠어요.")
    for code, n in notices.NOTICES.items():
        assert n.tone in ("ok", "warn", "error") and n.text, code


def test_valued_codes_use_the_ontology_labels():
    assert notices.lookup("stage.tapping").text == "고객 반응 확인으로 바꿨어요."
    assert notices.lookup("stage.boxed").text == "제안 준비됨으로 바꿨어요."
    assert notices.lookup("opportunity_stage.won").text == "수주는 저장됐어요. 계약서는 나중에 올려도 돼요."
    assert notices.lookup("opportunity_stage.negotiating").text == "협상으로 바꿨어요."


@pytest.mark.parametrize("bad", ["", "nope", "stage.", "stage.nope", "unknown.x", "stage.tapping.x", "x" * 100, "<script>", "stage.<b>"])
def test_unknown_or_malformed_codes_are_ignored(bad):
    assert notices.lookup(bad) is None


def test_with_notice_keeps_query_and_fragment():
    assert nloc_s(notices.with_notice("/a?x=1#h", "saved")) == "/a?x=1&notice=saved#h"
    assert nloc_s(notices.with_notice("/a?notice=old&nt=1", "saved")) == "/a?notice=saved"
    assert nloc_s(notices.redirect("/a", "saved").headers["location"]) == "/a?notice=saved"


def test_page_shows_notice_with_dismiss_link_and_ignores_garbage(user_client, db):
    c = Customer(name="한빛병원")
    db.add(c)
    db.commit()
    page = user_client.get(notices.with_notice(f"/customers/{c.id}", "saved")).text
    assert 'class="flash ok"' in page and "저장했어요." in page
    assert re.search(r'<a class="flash-x" href="/customers/%d" aria-label="알림 닫기">' % c.id, page)
    for bad in ("nope", "%3Cscript%3Ealert(1)%3C/script%3E", "stage.%3Cb%3E"):
        html = user_client.get(f"/customers/{c.id}?notice={bad}&nt={int(time.time())}").text
        assert 'class="flash' not in html and "<script>alert(1)" not in html


def test_dismiss_link_keeps_other_query(user_client):
    page = user_client.get(notices.with_notice("/customers?q=가", "saved")).text
    assert re.search(r'class="flash-x" href="/customers\?q=%EA%B0%80"', page)


def test_error_tone_notice_is_an_alert(user_client, db):
    from app.models import User

    it = Intake(note="n", status="applied", created_by_id=db.query(User).filter_by(username="kim").one().id)
    db.add(it)
    db.commit()
    page = user_client.get(notices.with_notice(f"/intake/{it.id}", "not_ready")).text
    assert 'class="flash error"' in page and 'role="alert"' in page and "지금 저장할 수 없는 상태" in page  # 실패처럼 읽히는 "이미 저장했거나…" 문구는 더 쓰지 않는다


def test_post_error_pages_do_not_show_a_notice(user_client):
    r = user_client.post("/customers?notice=saved", data={"name": ""})
    assert r.status_code == 400 and 'class="flash' not in r.text


# ---- 세 가지 이상 대상에서 저장 뒤 알림 ----

def _follow(client, r):
    assert r.status_code == 303
    return client.get(r.headers["location"]).text


def test_create_update_delete_show_notices(user_client, db):
    r = user_client.post("/customers", data={"name": "신규 고객"}, follow_redirects=False)
    assert "notice=created" in nloc(r)
    assert "고객을 만들었어요." in _follow(user_client, r)
    cid = db.query(Customer).one().id
    r = user_client.post(f"/customers/{cid}", data={"name": "신규 고객 2"}, follow_redirects=False)
    assert "저장했어요." in _follow(user_client, r)
    r = user_client.post(f"/customers/{cid}/delete", follow_redirects=False)
    assert nloc(r) == "/customers?notice=deleted"
    assert "지웠어요." in _follow(user_client, r)


def test_stage_change_notices_for_solution_and_opportunity(user_client, db):
    c = Customer(name="고객")
    s = Solution(name="솔루션")
    db.add_all([c, s])
    db.flush()
    o = Opportunity(name="기회", customer_id=c.id)
    db.add(o)
    db.commit()
    r = user_client.post(f"/solutions/{s.id}/stage", data={"stage": "tapping"}, follow_redirects=False)
    assert "고객 반응 확인으로 바꿨어요." in _follow(user_client, r)
    r = user_client.post(f"/opportunities/{o.id}/close", data={"stage": "won", "reason": "other"}, follow_redirects=False)
    assert "수주를 축하해요! 수주는 저장됐어요." in _follow(user_client, r)


def test_every_post_route_is_triaged_in_the_notice_table(app):
    """모든 POST 라우터가 알림 표에 올라 있다 (새 POST 가 생기면 여기서 알림 코드나 "알림 없음" 이유를 정해야 한다)."""
    posts = sorted({p for p, m in route_table(app) if "POST" in m})
    assert len(posts) > 60
    untriaged = [p for p in posts if p not in POST_NOTICES and re.sub(r"\{[^}]+\}", "{}", p) not in {re.sub(r"\{[^}]+\}", "{}", k) for k in POST_NOTICES}]
    assert untriaged == []


def test_post_notice_codes_exist_in_the_table():
    for path, code in POST_NOTICES.items():
        if code is None or code.startswith("("):
            continue
        for c in (c.strip() for c in code.split(",")):
            if not c.startswith("("):
                assert notices.lookup(c.replace("{stage}", "tapping")) is not None, (path, c)


# 라우트 -> 알림 코드 (None 또는 괄호 글은 알림이 없는 이유). 보고서의 표와 같다.
POST_NOTICES = {
    "/home/guide/close": "guide_closed",
    "/team-chat/{code}/{target_id}": "chat_sent, (스크립트가 보내면 글 목록 조각)", "/team-chat/{code}/{target_id}/read": "(읽은 곳만 적음: 204)", "/team-chat/messages/{message_id}/delete": "chat_deleted, (스크립트가 보내면 204)",
    "/team-chat/read-all": "chat_all_read", "/team-chat/messages/{message_id}/task": "chat_task, (스크립트가 보내면 글 목록 조각)",
    "/login": "(로그인: 홈으로)", "/logout": "(로그인 화면으로)", "/account/password": "password_changed", "/account/contact": "saved", "/bids/{notice_id}/star": "bid_starred, bid_unstarred", "/bid-plans/{plan_id}/star": "bid_plan_starred, bid_unstarred", "/bids/{notice_id}/memo": "saved", "/admin/bids": "saved", "/admin/bids/refresh": "bid_refresh_started, bid_refresh_running, bid_cand_no_key", "/bids/{notice_id}/candidates": "bid_cand_started, bid_cand_running, bid_cand_quota, bid_cand_no_key", "/bids/{notice_id}/partner": "bid_partner_created, bid_partner_exists, bid_partner_gone", "/account/thingz-key": "(새 연결 열쇠를 한 번 보여 주는 내 정보 화면)", "/account/thingz-key/disconnect": "thingz_disconnected", "/memos/record": "memo_batch.1.2.0.0, memo_batch_none, memo_again", "/memos/skip": "memo_skipped.2, memo_skip_none", "/memos/unskip": "memo_unskipped, memo_unskip_none", "/activities/{activity_id}/attach": "need_attached.2, record_attached, need_attach_gone", "/activities/{activity_id}/attach/undo": "need_attach_undone, need_attach_undo_gone", "/activities/{activity_id}/review": "review_done.2.1, review_already, review_changed", "/ai/inbox/apply": "ai_bulk.2.1, ai_bulk_none", "/api/thingz/memos": "(띵즈가 부르는 API: JSON 응답)", "/follow-ups/{follow_up_id}/mine": "fu_mine, fu_mine_n.1, fu_mine_none, fu_mine_part.0.1, fu_mine_kept.0.1", "/follow-ups/mine-all": "fu_mine_n.2, fu_mine_none", "/follow-ups/bulk": "fu_bulk_done, fu_mine_n.2, fu_mine_kept.1.2, fu_unmine, fu_unmine_part.1.2, fu_unmine_none, fu_mine_none, fu_bulk_none", "/opportunities/bulk-stage": "opp_bulk_stage.discovery, opp_bulk_none",
    "/solutions": "created", "/solutions/{solution_id}/draft": "ai_off, (AI 초안 작업 진행 화면)", "/solutions/{solution_id}/stage": "stage.{stage}, stage_moved", "/solutions/{solution_id}/field": "(한눈판의 스크립트가 알림을 그린다: JSON)",
    "/solutions/{solution_id}": "saved", "/solutions/{solution_id}/delete": "deleted, deleted_text_left, deleted_files_left",
    "/solutions/{solution_id}/files": "files_uploaded", "/files/{file_id}/kind": "file_kind", "/files/{file_id}/delete": "file_deleted",
    "/partners/{record_id}/merge": "merged, merge_gone", "/customers/{record_id}/merge": "merged, merge_gone",
    "/admin/duplicates/ai/{kind}": "ai_off, dup_ai_started", "/admin/duplicates/dismiss": "dup_dismissed", "/admin/duplicates/undismiss": "dup_undismissed",
    "/contacts/suggestions/{sid}/apply": "contact_suggestion_applied, contact_suggestion_changed, contact_suggestion_done",
    "/contacts/suggestions/{sid}/new": "contact_suggestion_new, contact_suggestion_done",
    "/contacts/suggestions/{sid}/dismiss": "contact_suggestion_dismissed, contact_suggestion_done",
    "/contacts/suggestions/apply-all": "contact_suggestion_applied",
    "/admin/contacts-cleanup": "contacts_cleanup, contacts_cleanup_none",
    "/contacts": "created", "/contacts/{contact_id}": "saved", "/contacts/{contact_id}/delete": "deleted",
    "/customers/{company_id}/contacts/split": "contacts_split, contacts_split_none", "/partners/{company_id}/contacts/split": "contacts_split, contacts_split_none",
    "/dept-opportunities/import": "dept_import.done, dept_import.done_noai, (파일이 틀리면 가져오기 화면에 오류)",
    "/dept-opportunities/{dept_id}/points/{material_id}/apply": "dept_point_applied, dept_suggestion_gone", "/dept-opportunities/{dept_id}/points/{material_id}/discard": "dept_suggestion_discarded",
    "/dept-opportunities/{dept_id}/edit": "saved", "/dept-opportunities/{dept_id}/candidates": "dept_candidate_added, (솔루션이 틀리면 상세 화면에 오류)",
    "/dept-opportunities/{dept_id}/candidates/{solution_id}/remove": "dept_candidate_removed, link_undo_gone",
    "/dept-opportunities/{dept_id}/customer": "dept_customer_linked, saved, (고객이 틀리면 상세 화면에 오류)",
    "/dept-opportunities/{dept_id}/ai": "dept_ai_started, busy, ai_off", "/dept-opportunities/ai-batch": "dept_ai_started, dept_ai_none, ai_off",
    "/dept-opportunities/imports/{imp_id}/briefing": "dept_briefing_started, dept_briefing_none, busy, ai_off",
    "/dept-opportunities/imports/{imp_id}/picks/{n}/draft": "dept_pick_drafted, dept_suggestion_gone",
    "/dept-opportunities/themes": "dept_themes_started, busy, ai_off",
    "/dept-opportunities/themes/{run_id}/{n}/draft": "dept_theme_drafted, dept_theme_none",
    "/solutions/{solution_id}/dept-search": "dept_search_started, dept_search_hold, busy, ai_off",
    "/dept-opportunities/{dept_id}/suggestions/{solution_id}/apply": "dept_suggestion_applied, dept_suggestion_exists, dept_suggestion_gone",
    "/dept-opportunities/{dept_id}/suggestions/{solution_id}/discard": "dept_suggestion_discarded",
    "/partners": "created", "/partners/{partner_id}": "saved", "/partners/{partner_id}/same-company": "same_company", "/partners/{partner_id}/delete": "deleted",
    "/customers": "created", "/customers/{customer_id}": "saved", "/customers/{customer_id}/same-company": "same_company", "/customers/{customer_id}/link-needs": "needs_joined.2, needs_joined_none", "/customers/{customer_id}/delete": "deleted",
    "/projects": "created", "/projects/{project_id}": "saved", "/projects/{project_id}/delete": "deleted",
    "/contracts": "created", "/contracts/{contract_id}": "saved", "/contracts/{contract_id}/delete": "deleted",
    "/contracts/{contract_id}/versions": "contract_version_added",
    "/contracts/{contract_id}/versions/{version_id}/reviews": "contract_reviews_saved",
    "/contracts/{contract_id}/requests": "saved", "/contracts/{contract_id}/attachments": "saved",
    "/contracts/upload": "ai_off, (계약서 읽기 진행 화면)",
    "/businesses": "(옛 주소: 307 로 /projects 에 넘김)", "/businesses/{rest:path}": "(옛 주소: 307 로 /projects 에 넘김)",
    "/bms": "created", "/bms/{bm_id}": "saved", "/bms/{bm_id}/delete": "deleted",
    "/needs": "created, need_created_no_field", "/needs/{need_id}": "saved", "/needs/{need_id}/field": "need_field_set, need_field_taken", "/needs/{need_id}/delete": "deleted",
    "/bm-lab": "bm_ideas_started, bm_ideas_ai_off", "/bms/{bm_id}/ideas": "bm_ideas_started, busy, ai_off",
    "/bms/{bm_id}/ideas/{index}/apply": "bm_idea_applied, bm_idea_held.1, (안 번호가 틀리면 상세 화면에 오류)", "/bms/{bm_id}/stage": "bm_dev_stage.review, stage_moved",
    "/bms/{bm_id}/launch": "bm_launched, (사업화 단계가 아니면 상세 화면에 오류)",
    "/cowork/{code}/{target_id}/threads": "(새 대화로: 진행 표시가 알림을 대신한다)", "/cowork/threads/{thread_id}/messages": "(대화로: 진행 표시가 알림을 대신한다)",
    "/cowork/{code}/{target_id}/threads/web": "(새 대화로: 진행 표시가 알림을 대신한다, 앞의 웹 조사가 있으면 쓴 글을 남기고 대화 칸에 오류)",
    "/cowork/threads/{thread_id}/web": "(대화로: 진행 표시가 알림을 대신한다, 앞의 웹 조사가 있으면 쓴 글을 남기고 대화 칸에 오류)",
    "/cowork/threads/{thread_id}/messages/{message_id}/suggestions/{sid}/search": "cowork_web_started, cowork_web_busy, cowork_decided, cowork_not_applicable, busy",
    "/cowork/threads/{thread_id}/retry": "busy, cowork_web_busy, (대화로: 진행 표시가 알림을 대신한다)",
    "/cowork/threads/{thread_id}/messages/{message_id}/suggestions/{sid}/apply": "cowork_applied, cowork_registered, already_registered, cowork_stale, cowork_decided, cowork_not_applicable, cowork_memo_full",
    "/cowork/threads/{thread_id}/messages/{message_id}/suggestions/{sid}/dismiss": "cowork_dismissed, cowork_decided",
    "/cowork/threads/{thread_id}/move": "cowork_moved, cowork_pick_initiative", "/cowork/threads/{thread_id}/delete": "deleted",
    "/alignment/{code}/{target_id}/check": "align_started, align_waiting, align_no_strategy, align_not_target",
    "/strategies": "created", "/strategies/{strategy_id}": "saved", "/strategies/{strategy_id}/delete": "deleted, deleted_text_left, deleted_files_left",
    "/initiatives": "created", "/initiatives/{item_id}": "saved", "/initiatives/{item_id}/status": "saved", "/initiatives/{item_id}/delete": "deleted, deleted_text_left, deleted_files_left",
    "/strategies/{strategy_id}/files": "files_uploaded", "/initiatives/{initiative_id}/files": "files_uploaded", "/workspace-files/{file_id}/delete": "file_deleted",
    "/opportunities": "created, opp_from_proposal, opp_from_linked, opp_from_group, opp_from_blocked", "/opportunities/{opportunity_id}/next-step": "opp_next_saved", "/opportunities/{opportunity_id}/won-solutions": "opp_won_solutions, opp_same, opp_undone, opp_undo_gone", "/opportunities/{opportunity_id}/win-date": "opp_win_saved, opp_win.date-2026-guess, opp_win.amount-now, opp_win.amount-wait, opp_win.joint-now, opp_win.alone-now", "/opportunities/{opportunity_id}": "saved", "/opportunities/{opportunity_id}/stage": "opportunity_stage.won, opportunity_stage_open.discovery.proposing.3, stage_moved", "/opportunities/{opportunity_id}/close": "opportunity_stage.won, won_converted, opp_win.won-2026, opp_win.project-now-guess", "/opportunities/{opportunity_id}/ai/review": "ai_review_started, ai_review_waiting, ai_no_activity, ai_not_open, ai_off", "/opportunities/{opportunity_id}/ai/{insight_id}/{sid}/{what}": "ai_applied, ai_applied_changed, ai_dismissed, ai_stale, ai_stage_open.discovery.proposing.2", "/opportunities/analysis/ai": "ai_insight_started, ai_insight_waiting, ai_off", "/opportunities/{opportunity_id}/checks": "(알림 없음: 확인 항목 카드 자리로 돌아가거나 HTMX 로 카드만 바뀐다)",
    "/opportunities/{opportunity_id}/convert": "converted, linked_project", "/opportunities/{opportunity_id}/delete": "deleted",
    "/activities": "created", "/activities/raw": "created", "/activities/draft": "ai_off, (AI 초안 진행 화면)", "/activities/draft/{job_id}/retry": "ai_off, (AI 초안 진행 화면)",
    "/activities/{activity_id}/customer": "activity_customer, activity_customer_gone", "/activities/{activity_id}": "saved", "/activities/{activity_id}/delete": "deleted",
    "/activities/{activity_id}/followups/{index}/toggle": "(되돌리기가 있는 기존 안내 fu_toggled), fu_done_already", "/follow-ups/{follow_up_id}/toggle": "(되돌리기가 있는 기존 안내 fu_toggled), fu_undone, fu_done_already",
    "/intake": "intake_uploaded, intake_kept_ai_off", "/intake/{intake_id}/analyze": "intake_analyzing, ai_off", "/intake/{intake_id}/apply": "intake_applied, superseded, not_ready",
    "/intake/{intake_id}/discard": "intake_discarded", "/intake/{intake_id}/recheck": "intake_rechecked",
    "/intake/cards": "cards_read, cards_need_map", "/intake/{intake_id}/cards-map": "cards_read, not_ready", "/intake/{intake_id}/cards-remap": "cards_remap",
    "/jobs/{job_id}/retry": "ai_off, (JSON 응답: 화면이 새 작업 번호로 이어 감)",
    "/materials/{target_type}/{target_id}/add": "material_attached, material_attach_none", "/materials/{target_type}/{target_id}/remove": "material_removed, material_attach_none",
    "/research/runs/{run_id}/candidate": "candidate_registered, already_registered, candidate_joined", "/research/runs/{run_id}/candidate/undo": "candidate_unpicked, candidate_unpick_kept",
    "/research/candidates/{solution_id}/shelf": "candidate_shelved, candidate_unshelved, candidate_shelf_kept", "/research/candidates/{solution_id}/memo": "saved", "/research/candidates/move": "candidates_moved, candidates_none", "/research/candidates/move/undo": "candidates_undone, candidates_undo_none", "/research/candidates/{solution_id}/move": "candidate_moved, candidate_not_moved", "/research/candidates/{solution_id}/undo": "candidate_move_undone, candidate_not_moved", "/research/runs/{run_id}/delete": "deleted",
    "/research/run": "research_started, research_busy, no_topics, ai_off", "/research/ask": "question_started, ai_off", "/research/runs/{run_id}/follow-up": "follow_up_started, ai_off", "/research/reports/{report_id}/retry": "research_retry, research_busy, ai_off",
    "/admin/solution-fields": "field_created", "/admin/solution-fields/{field_id}": "field_renamed", "/admin/solution-fields/{field_id}/move": "field_moved",
    "/admin/solution-fields/{field_id}/active": "field_on, field_off", "/admin/solution-fields/{field_id}/delete": "field_deleted",
    "/admin/users": "created", "/admin/users/{user_id}": "saved",
    "/admin/teams": "team_created", "/admin/teams/{team_id}": "team_saved", "/admin/teams/{team_id}/delete": "team_deleted", "/admin/research/topics": "created", "/admin/research/topics/{topic_id}": "saved",
    "/admin/research/topics/{topic_id}/delete": "deleted", "/admin/research/schedule": "saved", "/admin/research/keywords": "keywords_started, ai_off", "/admin/system/ai-check": "ai_check, ai_off", "/admin/system/ai-error/{job_id}/seen": "ai_error_seen", "/admin/system/backup": "backup_done",
    "/admin/system/sap": "sap_saved, sap_saved_cleared, sap_saved_file_left, sap_bad_input, sap_not_here, sap_not_windows, sap_store_failed",
    "/admin/system/sap/move": "sap_saved_cleared, sap_file_cleared, sap_nothing_to_move", "/admin/system/sap/clear": "sap_cleared, sap_nothing_saved",
    "/admin/system/update/check": "update_checked", "/admin/system/update/apply": "(진행 화면 /admin/system/update/progress 으로 이동)",
    "/proposals": "created, created_ai_off", "/proposals/{proposal_id}/directions": "busy, ai_off, (작업이 시작되면 진행 표시)", "/proposals/{proposal_id}/select": "direction_selected, direction_linked.2, busy",
    "/proposals/{proposal_id}/chat": "ai_off, (대화창에 내 글이 바로 보임)", "/proposals/{proposal_id}/chat/retry": "ai_off, (대화창에 진행이 보임)",
    "/proposals/{proposal_id}/outline": "busy, ai_off, (작업이 시작되면 진행 표시)", "/proposals/{proposal_id}/deck": "deck_built, deck_built_check, deck_restyle", "/proposals/{proposal_id}/target": "target_saved",
    "/proposals/{proposal_id}/delete": "deleted",
    "/proposals/{proposal_id}/outline/slides/{index}": "slide_saved", "/proposals/{proposal_id}/outline/slides/{index}/check": "(칸 하나만 바뀌는 확인 표시: 알림 없음)",
    "/proposals/{proposal_id}/outline/slides/{index}/spot": "slide_spot_empty, (그 장의 한 줄: 고쳤어요·뺐어요·적었어요와 되돌리기)", "/proposals/{proposal_id}/outline/slides/{index}/delete": "slide_deleted",
    "/proposals/{proposal_id}/outline/slides/{index}/move": "slide_moved", "/proposals/{proposal_id}/outline/slides": "slide_added",
    "/proposals/{proposal_id}/outline/slides/{index}/ai": "busy, ai_off, (작업이 시작되면 진행 상자)", "/proposals/{proposal_id}/outline/slides/{index}/undo": "slide_restored, slide_put_back, slide_undo_late",
    "/proposals/{proposal_id}/deck/pdf": "pdf_built, pdf_failed, pdf_unavailable",
    "/reports": "report_created, report_exists", "/reports/{report_id}/summary": "saved", "/reports/{report_id}/notes": "saved",
    "/reports/{report_id}/check": "report_checked", "/reports/{report_id}/plan": "report_planned, report_planned_unlinked, report_confirmed, report_confirmed_unlinked",
    "/reports/{report_id}/quick": "report_planned, report_planned_unlinked, report_confirmed, report_confirmed_unlinked", "/reports/{report_id}/confirm": "report_confirmed", "/reports/{report_id}/unconfirm": "report_unconfirmed, report_unconfirm_blocked",
    "/reports/{report_id}/files": "report_file_built, report_not_confirmed", "/reports/{report_id}/delete": "deleted",
    "/reports/{report_id}/ai/summary": "busy, ai_off, (작업이 시작되면 진행 상자; 요약 글이 있는데 확인하지 않았으면 되묻는 줄을 그린 실적 단계)", "/reports/{report_id}/ai/plan": "busy, ai_off, (작업이 시작되면 진행 상자)",
    "/reports/{report_id}/ai/notes": "busy, ai_off, (작업이 시작되면 진행 상자)", "/reports/{report_id}/chat": "ai_off, (대화창에 내 글이 바로 보임)",
    "/reports/{report_id}/chat/retry": "busy, ai_off, (대화창에 진행이 보임)", "/reports/{report_id}/plan/apply-draft": "report_draft_applied, report_planned_unlinked",
}
