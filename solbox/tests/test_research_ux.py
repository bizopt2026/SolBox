"""리서치 상세: 목차와 읽기 칸, 내부 번호 숨기기."""
import re

from conftest import finished_run
from app.models import ResearchReport, Solution
from app.research import humanize_ids


def test_humanize_ids_replaces_known_forms(db):
    s = Solution(name="AI 공조", stage="boxed")
    db.add(s)
    db.commit()
    n = s.id
    assert humanize_ids(db, f"솔루션 (id {n})를 민다") == "솔루션 (AI 공조)를 민다"
    assert humanize_ids(db, f"id {n} 와 ID: {n}, Id:{n}") == "AI 공조 와 AI 공조, AI 공조"
    assert humanize_ids(db, "id 9999 는 없음") == "id 9999 는 없음"
    assert humanize_ids(db, f"valid {n} 그대로, id{n}0 그대로") == f"valid {n} 그대로, id{n}0 그대로"
    assert humanize_ids(db, "") == ""


def test_prompt_forbids_ids_in_body():
    from pathlib import Path
    text = (Path(__file__).parent.parent / "app/ai/prompts/research_suggest.md").read_text(encoding="utf-8")
    assert "솔루션 번호를 쓰지 말고 이름으로 쓴다" in text and "`solution_ids` 에만" in text


def test_run_page_humanizes_suggestion_text(user_client, db, settings):
    run = finished_run(db, settings)
    sug = db.query(ResearchReport).filter_by(run_id=run.id, kind="suggest").one()
    sid = db.query(Solution).first().id
    sug.suggestions = [{**sug.suggestions[1], "title": f"밀기 (id {sid})", "detail": f"id {sid} 를 민다", "reason": f"ID: {sid} 수요"}]
    db.commit()
    page = user_client.get(f"/research/runs/{run.id}").text
    assert f"id {sid}" not in page and f"ID: {sid}" not in page
    assert "밀기 (AI 공조 최적제어)" in page


def test_run_page_index_lists_every_item_and_first_is_open(user_client, db, settings):
    run = finished_run(db, settings)
    sug = db.query(ResearchReport).filter_by(run_id=run.id, kind="suggest").one()
    sug.suggestions = [{**sug.suggestions[0], "title": f"제안{i}"} for i in range(5)]
    db.commit()
    page = user_client.get(f"/research/runs/{run.id}").text
    rows = re.findall(r'<a class="r-i( on)?" href="/research/runs/\d+\?item=(\d+-\w+-\d+)" data-read=', page)
    assert [key for _on, key in rows[:5]] == [f"{sug.id}-suggestion-{i}" for i in range(5)] and len(rows) == 7
    assert [bool(on) for on, _k in rows] == [True] + [False] * 6 and "1 / 7" in page  # 처음에는 첫 항목을 읽는다
    third = user_client.get(f"/research/runs/{run.id}?item={sug.id}-suggestion-2").text  # 스크립트가 없어도 링크로 읽는다
    assert "3 / 7" in third and "<h2>제안2</h2>" in third


def test_index_row_shows_needs_check(user_client, db, settings):
    run = finished_run(db, settings)
    page = user_client.get(f"/research/runs/{run.id}").text
    row = re.search(r'<a class="r-i[^>]*><span title="출처 없는 동향">.*?</a>', page, re.S).group(0)
    assert "출처 없음" in row and re.search(r"[12]건은", page)


def test_index_groups_by_area_with_failed_area(user_client, db, settings):
    run = finished_run(db, settings)
    index = user_client.get(f"/research/runs/{run.id}").text.split('class="r-idx"')[1].split('class="r-slot"')[0]
    assert re.findall(r"<h2><span>(.*?)</span>(?:<b>(\d+)</b>)?</h2>", index) == [("발굴 제안", "2"), ("기술 동향", "2"), ("정책 동향", "")]
    assert "AI가 조사를 끝내지 못했어요." in index


def test_page_loads_shared_script(user_client, db, settings):
    page = user_client.get("/proposals/new").text
    assert re.search(r'<script src="/static/app\.js\?v=[0-9a-f]{10}" defer></script>', page)
    assert user_client.get("/static/app.js").status_code == 200


def test_insights_come_before_items(user_client, db, settings):
    run = finished_run(db, settings)
    page = user_client.get(f"/research/runs/{run.id}").text
    assert page.index("<h1>설비 운영 고객에 제안 기회") < page.index("AI 공조 제어 확산")  # 첫 시사점이 제목이다
    assert 'id="h-ins"' not in page and page.count("설비 운영 고객에 제안 기회</") <= 2  # 제목과 같은 시사점은 아래에 되풀이하지 않는다


def test_humanize_ids_drops_reference_right_after_the_name(db):
    s = Solution(name="AI 공조", stage="boxed")
    db.add(s)
    db.commit()
    assert humanize_ids(db, f"AI 공조(id {s.id})로 절감") == "AI 공조로 절감"
    assert humanize_ids(db, f"AI 공조 (id {s.id}) 로") == "AI 공조 로"


def _example(db):
    s = Solution(name="(예시) AI 공조 최적제어", stage="boxed")
    db.add(s)
    db.commit()
    return s.id


def test_humanize_ids_example_prefix_and_shortened_name(db):
    n = _example(db)
    assert humanize_ids(db, f"AI 공조 최적제어(id {n})로 절감") == "AI 공조 최적제어로 절감"
    assert humanize_ids(db, f"공조 최적제어 (id {n}) 로") == "공조 최적제어 로"
    assert humanize_ids(db, f"(예시) AI 공조 최적제어 (id {n})") == "(예시) AI 공조 최적제어"
    assert humanize_ids(db, f"그래서 센서(id {n})를 민다") == f"그래서 센서((예시) AI 공조 최적제어)를 민다"


def test_humanize_ids_unparenthesised_form(db):
    n = _example(db)
    assert humanize_ids(db, f"AI 공조 최적제어 id {n} 를 민다") == "AI 공조 최적제어 를 민다"
    assert humanize_ids(db, f"솔루션 id {n} 를 민다") == "솔루션 (예시) AI 공조 최적제어 를 민다"
    assert humanize_ids(db, f"ID: {n}") == "(예시) AI 공조 최적제어"


def test_humanize_ids_tolerates_non_strings(db):
    assert humanize_ids(db, None) == "" and humanize_ids(db, 5) == "5"


def test_run_page_humanizes_insights(user_client, db, settings):
    run = finished_run(db, settings)
    sid = db.query(Solution).first().id
    tech = db.query(ResearchReport).filter_by(run_id=run.id, area="tech").one()
    sug = db.query(ResearchReport).filter_by(run_id=run.id, kind="suggest").one()
    tech.insights, sug.insights = [f"솔루션 id {sid} 를 민다"], [f"ID: {sid} 우선"]
    db.commit()
    page = user_client.get(f"/research/runs/{run.id}").text
    assert f"id {sid}" not in page and f"ID: {sid}" not in page and "AI 공조 최적제어 우선" in page


def test_candidate_registration_hides_ids(user_client, db, settings):
    run = finished_run(db, settings)
    sid = db.query(Solution).first().id
    sug = db.query(ResearchReport).filter_by(run_id=run.id, kind="suggest").one()
    sug.suggestions = [{**sug.suggestions[0], "title": f"제안 id {sid}", "detail": f"(id {sid}) 를 본다", "reason": f"ID: {sid} 때문"}]
    db.commit()
    r = user_client.post(f"/research/runs/{run.id}/candidate", data={"source": "suggestion", "report_id": sug.id, "index": 0}, follow_redirects=False)
    assert r.status_code == 303
    new = db.query(Solution).order_by(Solution.id.desc()).first()
    text = new.name + new.summary + new.description
    assert f"id {sid}" not in text.lower() and f"id: {sid}" not in text.lower()
    assert "AI 공조 최적제어" in new.name
