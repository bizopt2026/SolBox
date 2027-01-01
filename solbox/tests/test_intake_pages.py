"""올리기로 들어가는 길: 홈 올리기 카드, 목록 버튼, 직접 입력 안내, 끌어다 놓기 스크립트."""
import re
from pathlib import Path

import pytest

APP_JS = Path(__file__).resolve().parent.parent / "app" / "static" / "app.js"


@pytest.mark.parametrize("url,manual", [("/solutions", "/solutions/new"), ("/activities", "/activities/new")])
def test_list_primary_is_upload_and_manual_stays(user_client, url, manual):
    """솔루션·활동 기록 목록 모두 "+ 새 …" 가 주 버튼이다 (UX 2순위·사용자 요청 2026-11-27). 올리기는 위쪽 줄에 있어 제목 옆에 두지 않는다 (2027-01-01)."""
    head = re.search(r'<header class="page-header">.*?</header>', user_client.get(url).text, re.S).group(0)
    assert "/intake/new" not in head and (f'class="button primary" href="{manual}" aria-label="솔루션 만들기"' in head or f'class="button primary" href="{manual}" aria-label="활동 기록 쓰기"' in head)
    assert head.count("primary") == 1
    assert user_client.get(manual).status_code == 200


@pytest.mark.parametrize("url,first,then", [("/solutions", "/intake/new", "/solutions/new"), ("/activities", "/activities/new", "/intake/new")])
def test_empty_list_suggests_the_first_way_in(user_client, url, first, then):
    """솔루션은 소개서를 올리는 것이 먼저, 활동 기록은 회의 메모를 적는 것이 먼저다 (회의 메모의 자리는 한 곳, 2027-01-01)."""
    empty = re.search(r'<div class="empty">.*?</div>', user_client.get(url).text, re.S).group(0)
    assert f'href="{first}"' in empty and f'href="{then}"' in empty
    assert empty.index(first) < empty.index(then) and empty.count("primary") == 1


def test_searching_empty_list_has_no_upload_prompt(user_client):
    page = user_client.get("/solutions?q=없는이름").text
    assert "조건에 맞는 항목이 없어요." in page and 'class="empty"' not in page


def test_activity_new_points_to_upload(user_client):
    page = user_client.get("/activities/new").text
    assert "녹취록·사진·자료 올리기" in page
    assert page.index('href="/intake/new"') < page.index('action="/activities/raw"')
    card = re.search(r'<form[^>]*class="(?:card stack|form-page)[^"]*".*?</form>', page, re.S).group(0)
    assert card.count('class="primary"') == 1 and 'name="raw_text"' in card  # 메모 붙여 넣기 흐름 그대로


def test_intake_new_has_examples_and_plain_file_input(user_client):
    page = user_client.get("/intake/new").text
    for line in ("제품 소개서·스펙", "미팅 녹취록·현장 사진", "명함·회사 소개", "새 솔루션", "활동 기록", "새 고객", "새 파트너"):
        assert line in page  # 시안의 세 줄 목록: 올리는 것 → 정리되는 항목 종류(배지)
    form = re.search(r'<form[^>]*action="/intake".*?</form>', page, re.S).group(0)
    tag = re.search(r'<input[^>]*type="file"[^>]*>', form).group(0)
    assert "multiple" in tag and 'name="files"' in tag and "hidden" not in tag  # 스크립트 없이도 고를 수 있다
    assert 'enctype="multipart/form-data"' in form and form.count("primary") == 1


def test_dropzone_limits_are_exposed_to_script(user_client, settings):
    page = user_client.get("/intake/new").text
    zone = re.search(r'<div[^>]*data-dropzone[^>]*>', page).group(0)
    assert 'data-max-files="20"' in zone and f'data-max-mb="{settings.max_upload_mb}"' in zone
    assert 'data-dropzone' not in user_client.get("/").text  # 홈의 올리기 칸은 없앴다 (UX 개선 2026-11-26)


def test_script_handles_drop_and_warns():
    js = APP_JS.read_text(encoding="utf-8")
    assert "DataTransfer" in js and "dataTransfer" in js and '"drop"' in js
    assert "개 선택" in js and "합계" in js and "최대" in js  # 개수·합계·초과 안내
    assert "<script" not in js
