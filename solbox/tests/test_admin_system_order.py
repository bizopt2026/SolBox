"""관리 › 시스템 순서 정리 (2026-12-10): 상태 → 할 일 카드 → 서버 점검(정상 줄은 접음)."""
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"


def test_system_page_order(admin_client):
    page = admin_client.get("/admin/system").text
    marks = ['aria-label="점검 목록"', 'id="backup-card"', 'id="update"', 'id="ai-note"', 'id="checks"']
    pos = [page.index(m) for m in marks]
    assert pos == sorted(pos)


def test_status_card_has_four_rows_only(admin_client):
    page = admin_client.get("/admin/system").text
    card = page.split('aria-label="점검 목록"')[1].split("</section>")[0]
    assert card.count('class="check-row"') == 4
    assert "데이터 크기" not in card and "버전" not in card
    backup = page.split('id="backup-card"')[1].split("</section>")[0]
    assert "데이터 크기" in backup


def test_server_checks_fold_normal_rows(admin_client):
    page = admin_client.get("/admin/system").text
    card = page.split('id="checks"')[1].split("</section>")[0]
    shown, folded = card.split('<details class="check-fine">')
    assert "정상·꺼짐 항목" in folded and "tone-ok" in folded
    assert "tone-ok" not in shown  # 펼친 쪽에는 문제·참고 줄만
    assert 'id="transcriber"' in card  # 다른 화면의 #transcriber 링크가 닿는다 (접혀 있으면 app.js 가 펼친다)
    js = (APP / "static" / "app.js").read_text(encoding="utf-8")
    assert 'closest("details:not([open])")' in js and "hashchange" in js
