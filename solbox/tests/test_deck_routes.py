import re
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from pptx import Presentation

from app.config import Settings
from app.knowledge import safe_name
from app.main import create_app
from app.models import AIJob, Proposal
from app.proposals import deck_is_stale, display_title
from tests.conftest import _logged_in_client, outlined_proposal, nloc

STALE = "구성안이 바뀌었어요. 다시 만들어 주세요."
FAILED = "PPT 파일을 만들지 못했어요."


def _files(settings, p):
    folder = settings.decks_dir / str(p.id)
    return sorted(folder.iterdir()) if folder.exists() else []


def test_build_and_download(user_client, db, settings):
    p = outlined_proposal(db, settings)
    r = user_client.post(f"/proposals/{p.id}/deck", follow_redirects=False)
    assert r.status_code == 303 and nloc(r) == f"/proposals/{p.id}?notice=deck_built_check#deck"
    db.refresh(p)
    assert p.status == "deck" and (settings.decks_dir / str(p.id) / p.deck_name).exists()
    assert p.deck_built_at is not None
    d = user_client.get(f"/proposals/{p.id}/deck")
    assert d.content[:2] == b"PK"
    assert d.headers["content-type"] == "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    assert d.headers["content-disposition"] == (
        f'attachment; filename="proposal-{p.id}-customer.pptx"; filename*=UTF-8\'\'' + quote(safe_name(display_title(p)) + "_고객용.pptx"))


def test_build_back_to_outline(user_client, db, settings):
    p = outlined_proposal(db, settings)
    r = user_client.post(f"/proposals/{p.id}/deck", data={"back": "outline"}, follow_redirects=False)
    assert nloc(r) == f"/proposals/{p.id}/outline?notice=deck_built_check#deck"


def test_rebuild_replaces_old_file(user_client, db, settings):
    p = outlined_proposal(db, settings)
    user_client.post(f"/proposals/{p.id}/deck")
    db.refresh(p)
    first = p.deck_name
    user_client.post(f"/proposals/{p.id}/deck")  # 같은 초 안에 다시 만들어도 이름이 겹치지 않는다
    db.refresh(p)
    assert p.deck_name != first
    files = _files(settings, p)
    assert [f.name for f in files] == sorted([p.deck_name, p.deck_name.replace(".pptx", "-internal.pptx")])  # 고객용 + 내부 검토용 한 쌍만


def test_stale_after_outline_edit(user_client, db, settings):
    p = outlined_proposal(db, settings)
    user_client.post(f"/proposals/{p.id}/deck")
    fresh = user_client.get(f"/proposals/{p.id}").text
    assert "PPT 내려받기" in fresh and STALE not in fresh
    user_client.post(f"/proposals/{p.id}/outline/slides/1", data={"kind": "bullets", "title": "바뀜", "bullets": "x"})
    page = user_client.get(f"/proposals/{p.id}").text
    assert STALE in page and "PPT 내려받기" not in page
    db.refresh(p)
    assert deck_is_stale(p)
    assert ">남겨 두고 PPT 다시 만들기<" in user_client.get(f"/proposals/{p.id}/outline").text
    assert user_client.get(f"/proposals/{p.id}/deck").content[:2] == b"PK"  # 직접 요청하면 낡은 파일도 내려간다
    user_client.post(f"/proposals/{p.id}/deck")
    again = user_client.get(f"/proposals/{p.id}").text
    assert "PPT 내려받기" in again and STALE not in again
    db.refresh(p)
    assert not deck_is_stale(p)


def test_build_failure_keeps_previous(user_client, db, settings, monkeypatch):
    p = outlined_proposal(db, settings)
    user_client.post(f"/proposals/{p.id}/deck")
    db.refresh(p)
    name, built = p.deck_name, p.deck_built_at

    def boom(*args, **kwargs):
        Path(args[1]).write_bytes(b"half")
        raise RuntimeError("boom")

    monkeypatch.setattr("app.routers.proposals.build_deck", boom)
    r = user_client.post(f"/proposals/{p.id}/deck")
    assert r.status_code == 400 and FAILED in r.text
    db.refresh(p)
    assert p.deck_name == name and p.deck_built_at == built and p.status == "deck"
    assert [f.name for f in _files(settings, p)] == sorted([name, name.replace(".pptx", "-internal.pptx")])


def test_no_outline_rejected_and_missing_file_404(user_client, db, settings):
    p = outlined_proposal(db, settings)
    p.outline = None
    p.status = "refining"
    db.commit()
    assert user_client.post(f"/proposals/{p.id}/deck").status_code == 400
    assert user_client.get(f"/proposals/{p.id}/deck").status_code == 404
    assert "PPT 만들기" not in user_client.get(f"/proposals/{p.id}").text
    assert user_client.post("/proposals/999/deck").status_code == 404


def test_deck_refused_while_ai_busy(user_client, db, settings):
    p = outlined_proposal(db, settings)
    job = AIJob(kind="proposal_chat", input={}, status="running")
    db.add(job)
    db.flush()
    p.active_job_id = job.id
    db.commit()
    r = user_client.post(f"/proposals/{p.id}/deck")
    assert r.status_code == 400 and "AI 작업이 끝난 뒤 &#39;PPT 만들기&#39;를 눌러 주세요." in r.text
    assert _files(settings, p) == []


def test_needs_check_notice(user_client, db, settings):
    p = outlined_proposal(db, settings)
    warn = "확인 전 내용이 고객용에 들어 있을 수 있어요. 보내기 전에 확인해 주세요."
    for page in (user_client.get(f"/proposals/{p.id}").text, user_client.get(f"/proposals/{p.id}/outline").text):
        assert "남은 1곳을 봐요<" in page and warn in page.split('id="to-check"' if 'id="to-check"' in page else 'id="primary-action"')[1].split('class="stepbar"')[0]  # 띠 바로 밑
    slides = [dict(s, needs_check=[]) for s in p.outline["slides"]]
    p.outline = {**p.outline, "slides": slides}
    db.commit()
    done = user_client.get(f"/proposals/{p.id}").text
    assert "확인할 곳" not in done and "곳 남음" not in done and warn not in done


def test_works_without_ai(tmp_path, db, settings):
    p = outlined_proposal(db, settings)
    off = Settings(
        data_dir=settings.data_dir, secret_key="test", ai_worker_enabled=False,
        claude_cmd=[str(tmp_path / "no-such-claude")],
    )
    app2 = create_app(off)
    try:
        s2 = app2.state.session_factory()
        try:
            c = _logged_in_client(app2, s2, "lee", "user")
        finally:
            s2.close()
        assert c.post(f"/proposals/{p.id}/deck", follow_redirects=False).status_code == 303
        assert c.get(f"/proposals/{p.id}/deck").content[:2] == b"PK"
    finally:
        app2.state.engine.dispose()


def test_built_deck_contains_edit(user_client, db, settings):
    p = outlined_proposal(db, settings)
    user_client.post(f"/proposals/{p.id}/outline/slides/1", data={"kind": "bullets", "title": "고친 제목", "bullets": "고친 줄"})
    user_client.post(f"/proposals/{p.id}/deck")
    db.refresh(p)
    prs = Presentation(settings.decks_dir / str(p.id) / p.deck_name)
    text = " ".join(sh.text_frame.text for sl in prs.slides for sh in sl.shapes if sh.has_text_frame)
    assert "고친 제목" in text and "한빛병원" in text


def test_delete_proposal_removes_deck_folder(admin_client, db, settings):
    p = outlined_proposal(db, settings)
    pid = p.id
    admin_client.post(f"/proposals/{pid}/deck")
    assert _files(settings, p)
    admin_client.post(f"/proposals/{pid}/delete")
    assert not (settings.decks_dir / str(pid)).exists()


def test_home_lists_open_proposals(user_client, db, settings):
    p = outlined_proposal(db, settings)
    done = Proposal(customer_id=p.customer_id, title="끝난 제안 건", status="deck")
    db.add(done)
    db.commit()
    page = user_client.get("/").text
    assert "진행 중인 제안" in page  # 화면 이름은 "제안" (6차 비평 F6)
    assert f'href="/proposals/{p.id}"' in page and "구성안" in page and "한빛병원" in page
    assert f'href="/proposals/{done.id}"' not in page


def test_home_open_proposals_limited_to_five(user_client, db, settings):
    p = outlined_proposal(db, settings)
    for i in range(6):
        db.add(Proposal(customer_id=p.customer_id, title=f"추가 {i}", status="new", updated_at=datetime.now() + timedelta(minutes=i + 1)))
    db.commit()
    page = user_client.get("/").text
    assert len(re.findall(r'href="/proposals/\d+"', page)) == 5 and "추가 5" in page and f'href="/proposals/{p.id}"' not in page
