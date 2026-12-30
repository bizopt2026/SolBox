"""사업 방향·과제 자료의 글 보관본 `uploads/workspaces/<종류>/<번호>/자료글.md` (사용자 결정 2026-12-30 "둘 다 고쳐"): 솔루션 자료(`test_file_texts.py`)와
같은 규칙인지. md 형식과 되찾기 자체는 그 파일이 시험한다. 파일은 모두 가짜다."""
from __future__ import annotations

import shutil

import pytest

from app import file_texts, knowledge
from app.backup import run_backup
from app.knowledge import KnowledgeMirror, rebuild_if_stale
from app.models import AppSetting, DeletionLog, Initiative, Solution, Strategy, User, WorkspaceFile

LOCKED = b"SCDSA004" + b"\x00\x01" * 40
MODELS = {"strategy": Strategy, "initiative": Initiative}
URLS = {"strategy": "/strategies", "initiative": "/initiatives"}


@pytest.fixture(params=["strategy", "initiative"], ids=["사업 방향", "과제"])
def space(request, user_client, db, settings):
    return Space(request.param, user_client, db, settings)


class Space:
    def __init__(self, kind, client, db, settings):
        self.kind, self.client, self.db, self.settings = kind, client, db, settings
        kim = db.query(User).filter_by(username="kim").one()
        self.obj = MODELS[kind](title="가상 공간", created_by_id=kim.id)
        db.add(self.obj)
        db.commit()
        self.id = self.obj.id
        self.url = f"{URLS[kind]}/{self.id}"
        self.folder = settings.uploads_dir / "workspaces" / kind / str(self.id)
        self.md = self.folder / "자료글.md"

    def upload(self, *files):
        return self.client.post(f"{self.url}/files", files=[("files", (n, d, "text/plain")) for n, d in files])

    def row(self, name) -> WorkspaceFile:
        self.db.expire_all()
        return self.db.query(WorkspaceFile).filter_by(original_name=name).one()

    def original(self, name):
        return self.folder / self.row(name).stored_name

    def copy(self, name):
        return KnowledgeMirror(self.settings.knowledge_dir).path_for(self.row(name))

    def kept(self, name):
        return file_texts.load(self.settings.uploads_dir, self.row(name))

    def start(self, app):
        """서버를 다시 시작했을 때 뒤에서 도는 일."""
        self.db.expire_all()
        return rebuild_if_stale(app.state.mirror, self.db, self.settings.uploads_dir)


def test_upload_keeps_text_with_its_source(space):
    space.upload(("회의록.txt", "첫 글".encode()), ("검토.txt", "둘째 글".encode()))
    text = space.md.read_text(encoding="utf-8")
    f = space.row("회의록.txt")
    assert text.startswith("# 가상 공간: ") and "첫 글" in text and "둘째 글" in text
    assert f"- 출처 파일: 회의록.txt (자료 {f.id}번, 보관 이름 {f.stored_name})" in text and f.sha256 in text


def test_locked_original_keeps_text_status_and_download(space, app):
    space.upload(("회의록.txt", "처음 뽑은 글".encode()))
    space.original("회의록.txt").write_bytes(LOCKED)
    app.state.mirror.rebuild_all(space.db, space.settings.uploads_dir)
    f = space.row("회의록.txt")
    assert f.extract_status == "ok" and "처음 뽑은 글" in space.copy("회의록.txt").read_text(encoding="utf-8")
    page = space.client.get(space.url).text
    assert "텍스트 추출됨" in page and "글을 읽지 못함" not in page
    assert space.client.get(f"/workspace-files/{f.id}/download").content == LOCKED


@pytest.mark.parametrize("stale", [False, True], ids=["형식 그대로", "형식이 바뀐 업데이트"])
def test_first_start_after_update_moves_existing_copies(space, app, stale):
    space.upload(("옛 자료.txt", "옛날에 뽑은 글".encode()))
    space.md.unlink()  # 보관본이 없던 때 올린 자료
    space.original("옛 자료.txt").write_bytes(LOCKED)
    space.db.merge(AppSetting(key=knowledge.FORMAT_KEY, value={"version": 1 if stale else knowledge.KNOWLEDGE_FORMAT}))
    space.db.commit()
    assert space.start(app) is stale
    assert space.kept("옛 자료.txt") == "옛날에 뽑은 글" and space.row("옛 자료.txt").extract_status == "ok"
    assert "옛날에 뽑은 글" in space.copy("옛 자료.txt").read_text(encoding="utf-8")


def test_copies_are_not_wiped_when_moving_text_fails(space, app, monkeypatch):
    space.upload(("옛 자료.txt", "옛 글".encode()))
    space.md.unlink()
    space.original("옛 자료.txt").write_bytes(LOCKED)
    space.db.query(AppSetting).filter_by(key=knowledge.FORMAT_KEY).delete()
    space.db.commit()

    def full(*a, **kw):
        raise OSError("디스크 가득")

    with monkeypatch.context() as m:
        m.setattr(file_texts, "_write", full)
        assert space.start(app) is False
    assert space.row("옛 자료.txt").extract_status == "ok" and "옛 글" in space.copy("옛 자료.txt").read_text(encoding="utf-8")
    assert space.start(app) is True and space.kept("옛 자료.txt") == "옛 글"


@pytest.mark.parametrize("status", ["failed", "drm"])
def test_same_file_again_fills_the_missing_text(space, status):
    data = "잃었던 글".encode()
    space.upload(("회의록.txt", data))
    space.original("회의록.txt").write_bytes(LOCKED)
    space.md.unlink()
    space.copy("회의록.txt").unlink()
    space.row("회의록.txt").extract_status = status
    space.db.commit()
    r = space.upload(("회의록.txt", data))
    assert "글이 없던 자료에 글을 채웠어요: 회의록.txt" in r.text and "이미 같은 내용" not in r.text
    assert space.row("회의록.txt").extract_status == "ok" and space.kept("회의록.txt") == "잃었던 글"
    assert "잃었던 글" in space.copy("회의록.txt").read_text(encoding="utf-8")
    assert space.original("회의록.txt").read_bytes() == LOCKED
    assert "회의록.txt" in space.settings.knowledge_dir.joinpath(f"{'strategies' if space.kind == 'strategy' else 'initiatives'}/{space.id}.md").read_text(encoding="utf-8")


def test_same_file_with_text_or_still_locked_stays_a_duplicate(space):
    space.upload(("글.txt", b"text"), ("잠긴.txt", LOCKED))
    assert "이미 같은 내용의 자료가 있어 건너뛴 파일: 글.txt, 잠긴.txt" in space.upload(("글.txt", b"text"), ("잠긴.txt", LOCKED)).text
    assert space.row("잠긴.txt").extract_status == "drm" and space.kept("잠긴.txt") is None


def test_rename_updates_title(space):
    space.upload(("회의록.txt", "글".encode()))
    data = {"title": "새 이름", "status": space.obj.status, "kind": getattr(space.obj, "kind", "")}
    assert space.client.post(space.url, data=data, follow_redirects=False).status_code == 303
    assert space.md.read_text(encoding="utf-8").startswith("# 새 이름: ") and space.kept("회의록.txt") == "글"


# ---------- 지우기 ----------

def test_deleting_a_file_and_the_space_removes_text(space):
    space.upload(("하나.txt", "하나 글".encode()), ("둘.txt", "둘 글".encode()))
    assert "자료를 삭제했어요." in space.client.post(f"/workspace-files/{space.row('하나.txt').id}/delete").text
    text = space.md.read_text(encoding="utf-8")
    assert "하나" not in text and "둘 글" in text
    assert "삭제했어요." in space.client.post(f"{space.url}/delete").text
    assert not list(space.folder.glob("*"))


def test_deleting_with_broken_marks_leaves_nothing_after_the_next_upload(space):
    space.upload(("비밀.txt", "지울 글".encode()), ("남김.txt", "남길 글".encode()))
    f = space.row("비밀.txt")
    space.md.write_text(space.md.read_text(encoding="utf-8").replace(f"<!-- solbox:end {f.id} -->\n", ""), encoding="utf-8")
    assert "자료를 삭제했어요." in space.client.post(f"/workspace-files/{f.id}/delete").text
    space.upload(("새것.txt", "새 글".encode()))
    everything = "".join(p.read_text(encoding="utf-8") for p in space.folder.glob("*.md"))
    assert "지울 글" not in everything and "남길 글" in everything and "새 글" in everything


def test_text_of_unknown_owner_is_kept_and_told(space, app):
    space.upload(("비밀.txt", "지울 글".encode()), ("남김.txt", "남길 글".encode()))
    f = space.row("비밀.txt")
    broken = space.md.read_text(encoding="utf-8").replace(f"<!-- solbox:end {f.id} -->\n", "").replace("지울 글", "사람이 고친 글")
    space.md.write_text(broken, encoding="utf-8")
    assert "뽑아 둔 글이 일부 남아 있을 수 있어요" in space.client.post(f"/workspace-files/{f.id}/delete").text
    space.start(app)
    aside, = space.folder.glob("자료글-못읽음-*.md")
    assert "사람이 고친 글" in aside.read_text(encoding="utf-8") and space.kept("남김.txt") == "남길 글"


def _locked(m):
    def busy(*a, **kw):
        raise PermissionError("다른 프로그램이 씀")

    m.setattr(file_texts, "_TRIES", 1)
    m.setattr(file_texts.os, "replace", busy)
    m.setattr(file_texts, "_unlink", busy)


@pytest.mark.parametrize("alone", [True, False], ids=["마지막 자료", "다른 자료도 있음"])
def test_locked_at_file_delete_is_told_and_cleaned_at_next_start(space, app, monkeypatch, alone):
    space.upload(("비밀.txt", "지울 글".encode()), *([] if alone else [("남김.txt", "남길 글".encode())]))
    with monkeypatch.context() as m:
        _locked(m)
        r = space.client.post(f"/workspace-files/{space.row('비밀.txt').id}/delete")
    assert r.status_code == 200 and "솔박스를 다시 시작하면 지워요" in r.text and "지울 글" in space.md.read_text(encoding="utf-8")
    space.start(app)
    if alone:
        assert not space.md.exists()
    else:
        assert "지울 글" not in space.md.read_text(encoding="utf-8") and space.kept("남김.txt") == "남길 글"


def test_locked_at_space_delete_is_told_and_cleaned_at_next_start(space, app, monkeypatch):
    space.upload(("비밀.txt", "지울 글".encode()))
    with monkeypatch.context() as m:
        _locked(m)
        r = space.client.post(f"{space.url}/delete")
    assert "솔박스를 다시 시작하면 지워요" in r.text and space.md.exists()
    stranger = space.folder / "남의 파일.txt"
    stranger.write_text("원본", encoding="utf-8")
    space.start(app)
    assert not space.md.exists() and stranger.exists()  # 정리는 앱이 만든 글만 지운다


def test_same_numbers_in_other_places_are_not_mixed_up(user_client, db, settings, app):
    """솔루션·사업 방향·과제의 번호가 같아도 지운 쪽의 글만 정리한다."""
    a, b = Space("strategy", user_client, db, settings), Space("initiative", user_client, db, settings)
    s = Solution(name="가상 솔루션", created_by_id=1)
    db.add(s)
    db.commit()
    assert a.id == b.id == s.id
    a.upload(("방향.txt", "방향 글".encode()))
    b.upload(("과제.txt", "과제 글".encode()))
    user_client.post(f"/solutions/{s.id}/files", files=[("files", ("소개.txt", "소개 글".encode(), "text/plain"))])
    old = a.md.read_bytes()
    user_client.post(f"{a.url}/delete")
    a.folder.mkdir()  # 다 지우면 폴더도 없어진다
    a.md.write_bytes(old)  # 지울 때 못 지운 모습
    b.start(app)
    assert not a.md.exists() and b.kept("과제.txt") == "과제 글"
    assert "소개 글" in (settings.uploads_dir / "solutions" / str(s.id) / "자료글.md").read_text(encoding="utf-8")


def test_nothing_is_swept_when_the_db_looks_empty_or_older(space, tmp_path):
    from app.db import Base, make_engine, make_session_factory

    space.upload(("회의록.txt", "지키는 글".encode()))
    engine = make_engine(tmp_path / "empty.db")
    Base.metadata.create_all(engine)
    try:
        with make_session_factory(engine)() as empty:
            KnowledgeMirror(space.settings.knowledge_dir).sweep_texts(empty, space.settings.uploads_dir)
            empty.add(MODELS[space.kind](id=space.id, title="되돌린 공간"))  # 공간은 있고 자료 행만 없는 옛 백업
            empty.commit()
            KnowledgeMirror(space.settings.knowledge_dir).sweep_texts(empty, space.settings.uploads_dir)
            assert empty.query(DeletionLog).count() == 0
    finally:
        engine.dispose()
    assert space.kept("회의록.txt") == "지키는 글" and space.original("회의록.txt").exists()


def test_nothing_is_swept_when_the_db_cannot_be_read(space, app, monkeypatch):
    from sqlalchemy.exc import OperationalError

    space.upload(("회의록.txt", "지키는 글".encode()))
    before, real = space.md.read_bytes(), space.db.get

    def broken(model, *a, **kw):
        if model is MODELS[space.kind]:
            raise OperationalError("select", {}, Exception("disk I/O error"))
        return real(model, *a, **kw)

    with monkeypatch.context() as m:
        m.setattr(space.db, "get", broken)
        assert space.start(app) is False
    assert space.md.read_bytes() == before


def test_backup_and_restore_keep_the_text(space, app):
    space.upload(("회의록.txt", "백업할 글".encode()))
    space.original("회의록.txt").write_bytes(LOCKED)
    saved = run_backup(space.settings)
    shutil.rmtree(space.settings.knowledge_dir)
    shutil.rmtree(space.settings.uploads_dir)
    shutil.copytree(saved / "uploads", space.settings.uploads_dir)
    app.state.mirror.rebuild_all(space.db, space.settings.uploads_dir)
    assert space.row("회의록.txt").extract_status == "ok" and "백업할 글" in space.copy("회의록.txt").read_text(encoding="utf-8")


def test_delete_screens_tell_how_long_backups_keep_it(space, app):
    app.state.settings.backup_keep_days = 30
    space.upload(("회의록.txt", "글".encode()))
    note = "이미 만든 백업에는 최대 30일 동안 남을 수 있고, 마지막 백업에는 더 오래 남을 수 있어요."
    for url in (f"/workspace-files/{space.row('회의록.txt').id}/delete", f"{space.url}/delete"):
        assert space.client.get(url).text.count(note) == 1, url
    assert space.client.get(space.url).text.count(note) == 2  # 공간 삭제와 자료 삭제의 되묻기
