"""솔루션 자료에서 뽑은 글의 보관본 `uploads/solutions/<번호>/자료글.md` (사용자 결정 2026-12-30): 원본에 나중에 DRM 이 걸려도
처음 뽑은 글·"텍스트 추출됨"·내려받기가 그대로인지. 파일은 모두 가짜다 (DRM 은 머리글만 흉내 낸다)."""
from __future__ import annotations

import shutil

import pytest

from app import extract, file_texts, knowledge
from app.backup import run_backup, verify
from app.extract import ExtractResult
from app.knowledge import KnowledgeMirror, rebuild_if_stale
from app.models import AppSetting, DeletionLog, IntakeFile, Solution, SolutionFile
from tests.conftest import form_from_page, ready_bundle

LOCKED = b"SCDSA004" + b"\x00\x01" * 40


def _solution(db, name="가상 솔루션"):
    s = Solution(name=name)
    db.add(s)
    db.commit()
    return s


def _upload(client, s, *files, **kw):
    return client.post(f"/solutions/{s.id}/files", files=[("files", (n, d, "text/plain")) for n, d in files], **kw)


def _original(settings, f):
    return settings.uploads_dir / "solutions" / str(f.solution_id) / f.stored_name


def _md(settings, s):
    return file_texts.folder_of(settings.uploads_dir, "solution", s.id) / "자료글.md"


def _copy(settings, f):
    return KnowledgeMirror(settings.knowledge_dir).path_for(f)


def _row(db, name):
    db.expire_all()
    return db.query(SolutionFile).filter_by(original_name=name).one()


def test_upload_keeps_text_and_source_in_one_md_per_solution(user_client, db, settings):
    s, other = _solution(db), _solution(db, "다른 솔루션")
    _upload(user_client, s, ("소개.txt", "첫 자료 글".encode()), ("규격.txt", b"220V"))
    _upload(user_client, other, ("별도.txt", "남의 글".encode()))
    text = _md(settings, s).read_text(encoding="utf-8")
    f = _row(db, "소개.txt")
    assert text.startswith("# 가상 솔루션: ")
    assert "첫 자료 글" in text and "220V" in text and "남의 글" not in text
    assert f"- 출처 파일: 소개.txt (자료 {f.id}번, 보관 이름 {f.stored_name})" in text
    assert f"- 올린 때: {f.created_at.isoformat(' ', 'minutes')}\n" in text and "- 글 뽑은 때: " in text and f.sha256 in text
    assert [p.name for p in _md(settings, s).parent.glob("*.md")] == ["자료글.md"]


def test_locked_original_keeps_text_status_and_downloads_as_it_is(user_client, db, settings, app):
    s = _solution(db)
    _upload(user_client, s, ("소개.txt", "처음 뽑은 글".encode()))
    f = _row(db, "소개.txt")
    _original(settings, f).write_bytes(LOCKED)
    app.state.mirror.rebuild_all(db, settings.uploads_dir)  # rebuild-knowledge·형식이 바뀐 업데이트
    f = _row(db, "소개.txt")
    assert f.extract_status == "ok"
    assert "처음 뽑은 글" in _copy(settings, f).read_text(encoding="utf-8")
    page = user_client.get(f"/solutions/{s.id}").text
    assert "텍스트 추출됨" in page and "글을 읽지 못함" not in page and "텍스트 추출 실패" not in page
    assert user_client.get(f"/files/{f.id}/download").content == LOCKED


def test_rebuild_does_not_open_an_original_whose_text_is_kept(user_client, db, settings, app, monkeypatch):
    s = _solution(db)
    _upload(user_client, s, ("소개.txt", b"kept"))
    monkeypatch.setattr(knowledge, "extract_text", lambda p: pytest.fail("원본을 다시 읽었다"))
    app.state.mirror.rebuild_all(db, settings.uploads_dir)
    _original(settings, _row(db, "소개.txt")).unlink()  # 원본이 없어도 글은 남는다
    app.state.mirror.rebuild_all(db, settings.uploads_dir)
    assert _row(db, "소개.txt").extract_status == "ok"


def test_change_kind_on_locked_original_updates_the_copy_from_kept_text(user_client, db, settings):
    s = _solution(db)
    _upload(user_client, s, ("소개.txt", b"kept text"))
    f = _row(db, "소개.txt")
    _original(settings, f).write_bytes(LOCKED)
    user_client.post(f"/files/{f.id}/kind", data={"kind": "spec"})
    f = _row(db, "소개.txt")
    text = _copy(settings, f).read_text(encoding="utf-8")
    assert f.extract_status == "ok" and text.startswith("# 소개.txt (스펙)") and "kept text" in text


# ---------- 업데이트 전에 올린 자료 ----------

def _before_update(client, db, settings, s, name, data, lock=True):
    """보관본이 없던 때의 모습: 사본과 원본만 있고 원본은 그 뒤 잠겼다."""
    _upload(client, s, (name, data))
    f = _row(db, name)
    _md(settings, s).unlink(missing_ok=True)
    if lock:
        _original(settings, f).write_bytes(LOCKED)
    return f


@pytest.mark.parametrize("stale", [False, True], ids=["형식 그대로", "형식이 바뀐 업데이트"])
def test_first_start_after_update_moves_existing_copies(user_client, db, settings, app, stale):
    s = _solution(db)
    f = _before_update(user_client, db, settings, s, "옛 자료.txt", "옛날에 뽑은 글\n\n둘째 문단".encode())
    db.merge(AppSetting(key=knowledge.FORMAT_KEY, value={"version": 1 if stale else knowledge.KNOWLEDGE_FORMAT}))
    db.commit()
    assert rebuild_if_stale(app.state.mirror, db, settings.uploads_dir) is stale
    f = _row(db, "옛 자료.txt")
    assert file_texts.load(settings.uploads_dir, f) == "옛날에 뽑은 글\n\n둘째 문단"
    assert "- 옛 사본에서 옮긴 때: " in _md(settings, s).read_text(encoding="utf-8")
    assert f.extract_status == "ok" and "옛날에 뽑은 글" in _copy(settings, f).read_text(encoding="utf-8")


def test_copies_are_not_wiped_when_moving_text_fails(user_client, db, settings, app, monkeypatch):
    s = _solution(db)
    _before_update(user_client, db, settings, s, "옛 자료.txt", "옛 글".encode())
    db.query(AppSetting).filter_by(key=knowledge.FORMAT_KEY).delete()
    db.commit()

    def full(*a, **kw):
        raise OSError("디스크 가득")

    monkeypatch.setattr(file_texts, "_write", full)
    assert rebuild_if_stale(app.state.mirror, db, settings.uploads_dir) is False
    f = _row(db, "옛 자료.txt")
    assert f.extract_status == "ok" and "옛 글" in _copy(settings, f).read_text(encoding="utf-8")
    monkeypatch.undo()
    assert rebuild_if_stale(app.state.mirror, db, settings.uploads_dir) is True  # 다음 시작 때 이어서 한다
    assert file_texts.load(settings.uploads_dir, _row(db, "옛 자료.txt")) == "옛 글"


def test_briefly_locked_md_does_not_turn_into_drm(user_client, db, settings, app, monkeypatch):
    s = _solution(db)
    _upload(user_client, s, ("소개.txt", b"kept"))
    f = _row(db, "소개.txt")
    _original(settings, f).write_bytes(LOCKED)
    db.merge(AppSetting(key=knowledge.FORMAT_KEY, value={"version": 1}))
    db.commit()

    def busy(path):
        raise PermissionError("다른 프로그램이 씀")

    monkeypatch.setattr(file_texts, "_read", busy)
    assert rebuild_if_stale(app.state.mirror, db, settings.uploads_dir) is False
    f = _row(db, "소개.txt")
    assert f.extract_status == "ok" and _copy(settings, f).is_file()


def test_moving_does_not_bring_back_a_deleted_file(user_client, db, settings, app):
    s = _solution(db)
    _upload(user_client, s, ("소개.txt", b"gone"))
    f = _row(db, "소개.txt")
    with app.state.session_factory() as late:  # 뒤 스레드가 이미 목록을 읽어 둔 사이 지웠다
        held = late.get(SolutionFile, f.id)
        user_client.post(f"/files/{f.id}/delete")
        app.state.mirror._save_if_alive(late, settings.uploads_dir, held, "gone", "글 뽑은 때")
    assert not _md(settings, s).exists()


# ---------- 다시 올리기 ----------

@pytest.mark.parametrize("status", ["failed", "drm"])
def test_same_file_again_fills_the_missing_text(user_client, db, settings, status):
    s = _solution(db)
    data = "잃었던 글".encode()
    _upload(user_client, s, ("소개.txt", data))
    f = _row(db, "소개.txt")
    _original(settings, f).write_bytes(LOCKED)
    _md(settings, s).unlink()
    _copy(settings, f).unlink()
    f.extract_status = status
    db.commit()
    r = _upload(user_client, s, ("소개.txt", data))
    assert "글이 없던 자료에 글을 채웠어요: 소개.txt" in r.text and "이미 같은 내용" not in r.text
    f = _row(db, "소개.txt")  # 새 자료를 만들지 않는다
    assert f.extract_status == "ok" and file_texts.load(settings.uploads_dir, f) == "잃었던 글"
    assert "잃었던 글" in _copy(settings, f).read_text(encoding="utf-8")
    assert _original(settings, f).read_bytes() == LOCKED
    assert sorted(p.name for p in _md(settings, s).parent.iterdir()) == sorted([f.stored_name, "자료글.md"])


def test_same_file_that_still_cannot_be_read_stays_a_duplicate(user_client, db, settings):
    s = _solution(db)
    _upload(user_client, s, ("잠긴.txt", LOCKED))
    r = _upload(user_client, s, ("잠긴.txt", LOCKED))
    assert "이미 같은 내용의 자료가 있어" in r.text
    assert _row(db, "잠긴.txt").extract_status == "drm" and not _md(settings, s).exists()


def test_unlocked_file_with_other_bytes_becomes_a_new_file(user_client, db, settings):
    s = _solution(db)
    _upload(user_client, s, ("소개.txt", LOCKED))
    _upload(user_client, s, ("소개.txt", "푼 글".encode()))
    db.expire_all()
    old, new = db.query(SolutionFile).order_by(SolutionFile.id).all()
    assert (old.extract_status, new.extract_status) == ("drm", "ok")
    assert file_texts.load(settings.uploads_dir, new) == "푼 글" and file_texts.load(settings.uploads_dir, old) is None


# ---------- 지우기·이름·백업 ----------

def test_deleting_files_and_solution_removes_the_text(admin_client, db, settings):
    s = _solution(db)
    _upload(admin_client, s, ("하나.txt", "하나 글".encode()), ("둘.txt", "둘 글".encode()))
    admin_client.post(f"/files/{_row(db, '하나.txt').id}/delete")
    text = _md(settings, s).read_text(encoding="utf-8")
    assert "하나" not in text and "둘 글" in text
    admin_client.post(f"/files/{_row(db, '둘.txt').id}/delete")
    assert not _md(settings, s).exists()
    _upload(admin_client, s, ("셋.txt", "셋 글".encode()))
    folder = _md(settings, s).parent
    admin_client.post(f"/solutions/{s.id}/delete")
    assert not folder.exists()


def test_renaming_the_solution_updates_the_title(user_client, db, settings):
    s = _solution(db)
    _upload(user_client, s, ("소개.txt", "글".encode()))
    r = user_client.post(f"/solutions/{s.id}", data={"name": "새 이름", "stage": "intake"}, follow_redirects=False)
    assert r.status_code == 303
    text = _md(settings, s).read_text(encoding="utf-8")
    assert text.startswith("# 새 이름: ") and "\n글\n" in text


def test_backup_has_the_text_and_restore_brings_it_back(user_client, db, settings, app):
    s = _solution(db)
    _upload(user_client, s, ("소개.txt", "백업할 글".encode()))
    _original(settings, _row(db, "소개.txt")).write_bytes(LOCKED)
    saved = run_backup(settings)
    assert verify(saved) == []
    assert "백업할 글" in (saved / "uploads" / "solutions" / str(s.id) / "자료글.md").read_text(encoding="utf-8")
    shutil.rmtree(settings.knowledge_dir)  # 운영가이드의 복원: uploads 를 되돌리고 사본을 다시 만든다
    shutil.rmtree(settings.uploads_dir)
    shutil.copytree(saved / "uploads", settings.uploads_dir)
    app.state.mirror.rebuild_all(db, settings.uploads_dir)
    f = _row(db, "소개.txt")
    assert f.extract_status == "ok" and "백업할 글" in _copy(settings, f).read_text(encoding="utf-8")


# ---------- 올리기 묶음 ----------

def test_intake_uses_the_first_text_when_the_original_got_locked_meanwhile(user_client, db, settings):
    from app import intake as intake_lib

    it = ready_bundle(db, settings, [("소개서.txt", "정리할 때 뽑은 글".encode())],
                      solutions=[{"name": "새 솔루션", "summary": "요약", "files": [1], "reason": "소개서"}])
    src = intake_lib.stored_path(settings, db.query(IntakeFile).one())
    src.write_bytes(LOCKED)
    r = user_client.post(f"/intake/{it.id}/apply", data=form_from_page(user_client, it), follow_redirects=False)
    assert r.status_code == 303
    f = _row(db, "소개서.txt")
    assert f.extract_status == "ok" and file_texts.load(settings.uploads_dir, f) == "정리할 때 뽑은 글"
    assert _original(settings, f).read_bytes() == LOCKED


def test_intake_reanalysis_keeps_the_first_text(user_client, db, settings):
    from app import intake as intake_lib

    it = ready_bundle(db, settings, [("소개서.txt", "처음 글".encode())])
    row = db.query(IntakeFile).one()
    intake_lib.stored_path(settings, row).write_bytes(LOCKED)
    intake_lib.prepare_workdir(settings, it)
    copy = intake_lib.work_dir(settings, it) / intake_lib.doc_copy_name(1, row)
    assert row.read_status == "ok" and "처음 글" in copy.read_text(encoding="utf-8")


# ---------- md 형식 ----------

class _F:
    def __init__(self, number, name="a.txt"):
        self.id, self.original_name, self.stored_name = number, name, f"{number}.txt"
        self.solution_id, self.sha256, self.created_at = 1, None, None
        self.solution = type("S", (), {"name": "솔루션", "id": 1})()


@pytest.mark.parametrize("text", [
    "보통 글", "# 제목\n\n- 줄\n\n", "<!-- solbox:end 1 -->\n<!-- solbox:file 2 -->", "<!-- solbox\\:end 1 -->", "a\rb\x0bc", " 앞뒤 빈칸 ",
])
def test_text_comes_back_exactly(tmp_path, text):
    file_texts.save(tmp_path, _F(1), text)
    file_texts.save(tmp_path, _F(2, "이름\n<!-- solbox:text -->.txt"), "둘째")
    assert file_texts.load(tmp_path, _F(1)) == text and file_texts.load(tmp_path, _F(2)) == "둘째"
    file_texts.save(tmp_path, _F(1), "바꾼 글")
    file_texts.remove(file_texts.folder_of(tmp_path, "solution", 1), 2, "솔루션")
    assert file_texts.load(tmp_path, _F(1)) == "바꾼 글" and file_texts.load(tmp_path, _F(2)) is None
    assert not list(tmp_path.rglob("*.tmp"))


@pytest.mark.parametrize("broken", [LOCKED, b"\xff\xfe\x00bad", "사람이 새로 쓴 글\n".encode()], ids=["DRM", "깨짐", "다른 글"])
def test_unreadable_md_is_set_aside_not_overwritten(tmp_path, broken):
    file_texts.save(tmp_path, _F(1), "첫 글")
    path = file_texts.folder_of(tmp_path, "solution", 1) / "자료글.md"
    path.write_bytes(broken)
    assert file_texts.load(tmp_path, _F(1)) is None
    file_texts.save(tmp_path, _F(2), "둘째")
    assert file_texts.load(tmp_path, _F(2)) == "둘째"
    aside = list(path.parent.glob("자료글-못읽음-*.md"))
    assert len(aside) == 1 and aside[0].read_bytes() == broken


def test_lone_surrogates_from_a_pdf_do_not_break_saving(tmp_path, monkeypatch):
    monkeypatch.setitem(extract._READERS, ".pdf", lambda p: "앞 \ud835 뒤")
    path = tmp_path / "a.pdf"
    path.write_bytes(b"%PDF-1.4")
    assert extract.extract_text(path) == ExtractResult("ok", "앞 ? 뒤")


# ---------- 표시 줄이 깨졌을 때 (보안팀 의견 2026-12-30) ----------

def _drop_line(path, line):
    text = path.read_text(encoding="utf-8")
    assert text.count(line + "\n") == 1
    path.write_text(text.replace(line + "\n", ""), encoding="utf-8")


MARKS = ["<!-- solbox:file {n} -->", "<!-- solbox:text -->", "<!-- solbox:end {n} -->"]


@pytest.mark.parametrize("which", [0, 1, 2], ids=["시작", "본문", "끝"])
@pytest.mark.parametrize("how", ["지움", "고침"])
@pytest.mark.parametrize("n", [1, 2, 3])
def test_broken_mark_still_finds_every_text(tmp_path, which, how, n):
    texts = {1: "첫 글\n\n둘째 문단", 2: "가운데\n- 목록", 3: "끝 글"}
    for i, t in texts.items():
        file_texts.save(tmp_path, _F(i), t)
    path = file_texts.folder_of(tmp_path, "solution", 1) / "자료글.md"
    content = path.read_text(encoding="utf-8")
    at = content.index(f"<!-- solbox:file {n} -->")
    mark = MARKS[which].format(n=n) + "\n"
    head, tail = content[:at], content[at:]
    path.write_text(head + tail.replace(mark, "" if how == "지움" else mark.replace(" -->", " --"), 1), encoding="utf-8")
    assert {i: file_texts.load(tmp_path, _F(i)) for i in texts} == texts
    assert file_texts.remove(path.parent, n, "솔루션") == ""  # 그 자료의 글만 빠지고 남는 글이 없다
    left = "".join(p.read_text(encoding="utf-8") for p in file_texts.made_files(path.parent))
    assert texts.pop(n) not in left and all(t in left for t in texts.values())


def test_deleting_with_broken_marks_leaves_nothing_even_after_the_next_upload(user_client, db, settings):
    s = _solution(db)
    _upload(user_client, s, ("비밀.txt", "지울 글".encode()), ("남김.txt", "남길 글".encode()))
    f = _row(db, "비밀.txt")
    _drop_line(_md(settings, s), f"<!-- solbox:end {f.id} -->")
    r = user_client.post(f"/files/{f.id}/delete")
    assert "자료를 삭제했어요." in r.text
    _upload(user_client, s, ("새것.txt", "새 글".encode()))
    folder = _md(settings, s).parent
    everything = "".join(p.read_text(encoding="utf-8") for p in folder.glob("*.md"))
    assert "지울 글" not in everything and "남길 글" in everything and "새 글" in everything
    assert not list(folder.glob("자료글-못읽음-*"))


def test_text_of_unknown_owner_is_kept_and_told_on_screen(user_client, db, settings, app):
    s = _solution(db)
    _upload(user_client, s, ("비밀.txt", "지울 글".encode()), ("남김.txt", "남길 글".encode()))
    f = _row(db, "비밀.txt")
    md = _md(settings, s)
    _drop_line(md, f"<!-- solbox:end {f.id} -->")
    md.write_text(md.read_text(encoding="utf-8").replace("지울 글", "지울 글을 사람이 고침"), encoding="utf-8")  # 글자 수도 맞지 않는다
    r = user_client.post(f"/files/{f.id}/delete")
    assert "뽑아 둔 글이 일부 남아 있을 수 있어요" in r.text and "자료를 삭제했어요." not in r.text
    aside, = md.parent.glob("자료글-못읽음-*.md")
    assert "지울 글을 사람이 고침" in aside.read_text(encoding="utf-8") and "남길 글" not in aside.read_text(encoding="utf-8")
    assert "사람이 고침" not in md.read_text(encoding="utf-8") and "남길 글" in md.read_text(encoding="utf-8")
    before = aside.read_bytes()
    rebuild_if_stale(app.state.mirror, db, settings.uploads_dir)
    assert aside.read_bytes() == before  # 누구 것인지 모르는 글은 저절로 지우지 않는다


# ---------- 잠겨서 못 지운 글과 시작할 때 정리 ----------

def _locked(monkeypatch):
    def busy(*a, **kw):
        raise PermissionError("다른 프로그램이 씀")

    monkeypatch.setattr(file_texts, "_TRIES", 1)
    monkeypatch.setattr(file_texts.os, "replace", busy)
    monkeypatch.setattr(file_texts, "_unlink", busy)


@pytest.mark.parametrize("alone", [True, False], ids=["마지막 자료", "다른 자료도 있음"])
def test_locked_at_delete_is_told_and_cleaned_at_next_start(user_client, db, settings, app, monkeypatch, alone):
    s = _solution(db)
    _upload(user_client, s, ("비밀.txt", "지울 글".encode()), *([] if alone else [("남김.txt", "남길 글".encode())]))
    f = _row(db, "비밀.txt")
    with monkeypatch.context() as m:
        _locked(m)
        r = user_client.post(f"/files/{f.id}/delete")
    assert r.status_code == 200 and "솔박스를 다시 시작하면 지워요" in r.text
    assert "지울 글" in _md(settings, s).read_text(encoding="utf-8")
    db.expire_all()
    rebuild_if_stale(app.state.mirror, db, settings.uploads_dir)
    if alone:
        assert not _md(settings, s).exists()
    else:
        text = _md(settings, s).read_text(encoding="utf-8")
        assert "지울 글" not in text and "남길 글" in text


def test_solution_delete_with_locked_text_is_told_and_cleaned(admin_client, db, settings, app, monkeypatch):
    s = _solution(db)
    _upload(admin_client, s, ("비밀.txt", "지울 글".encode()))
    md, sid = _md(settings, s), s.id
    with monkeypatch.context() as m:
        _locked(m)
        r = admin_client.post(f"/solutions/{sid}/delete")
    assert "솔박스를 다시 시작하면 지워요" in r.text and md.exists()
    original = md.parent / "1.txt"
    original.write_bytes(b"x")  # 원본은 `leftovers` 가 맡는다 (`test_leftovers.py`)
    db.expire_all()
    rebuild_if_stale(app.state.mirror, db, settings.uploads_dir)
    assert not md.exists() and original.exists()  # 정리는 앱이 만든 글만 지운다
    assert db.query(DeletionLog).filter_by(target_type="solution", target_id=sid).count() == 1


def test_sweep_returns_live_text_from_an_aside_file_before_removing_it(user_client, db, settings, app):
    s = _solution(db)
    _upload(user_client, s, ("비밀.txt", "지울 글".encode()), ("남김.txt", "남길 글".encode()))
    gone, kept = _row(db, "비밀.txt"), _row(db, "남김.txt")
    md = _md(settings, s)
    old = md.read_bytes()
    user_client.post(f"/files/{gone.id}/delete")
    aside = md.with_name("자료글-못읽음-20261230-110000.md")
    aside.write_bytes(old)  # DRM 이 풀려 다시 읽히는 옛 보관본
    md.unlink()  # 보관본을 잃고 못읽음 파일에만 남았다
    KnowledgeMirror(settings.knowledge_dir).sweep_texts(db, settings.uploads_dir)
    assert file_texts.load(settings.uploads_dir, kept) == "남길 글" and not aside.exists()


def test_sweep_drops_deleted_text_mixed_in_an_aside_file(user_client, db, settings, app):
    s = _solution(db)
    _upload(user_client, s, ("비밀.txt", "지울 글".encode()), ("남김.txt", "남길 글".encode()))
    md, f = _md(settings, s), _row(db, "비밀.txt")
    old = md.read_text(encoding="utf-8")
    user_client.post(f"/files/{f.id}/delete")
    aside = md.with_name("자료글-못읽음-20261230-110000.md")
    aside.write_text(old + "\n누구 것인지 모르는 줄\n", encoding="utf-8")
    KnowledgeMirror(settings.knowledge_dir).sweep_texts(db, settings.uploads_dir)
    assert aside.read_text(encoding="utf-8").strip() == "누구 것인지 모르는 줄"
    assert file_texts.load(settings.uploads_dir, _row(db, "남김.txt")) == "남길 글"


def test_nothing_is_swept_when_the_db_looks_empty_or_older(user_client, db, settings, app, tmp_path):
    """DB 가 새로 만들어졌거나 옛 백업이면 자료 행이 없어 보인다: 삭제 기록이 없는 글은 하나도 지우지 않는다."""
    from app.db import Base, make_engine, make_session_factory

    s = _solution(db)
    _upload(user_client, s, ("소개.txt", "지키는 글".encode()))
    before = {p: p.read_bytes() for p in settings.uploads_dir.rglob("*") if p.is_file()}
    engine = make_engine(tmp_path / "empty.db")
    Base.metadata.create_all(engine)
    try:
        with make_session_factory(engine)() as empty:
            KnowledgeMirror(settings.knowledge_dir).sweep_texts(empty, settings.uploads_dir)
            empty.add(Solution(id=s.id, name="되돌린 솔루션"))  # 솔루션은 있고 자료 행만 없는 옛 백업
            empty.commit()
            KnowledgeMirror(settings.knowledge_dir).sweep_texts(empty, settings.uploads_dir)
    finally:
        engine.dispose()
    md = _md(settings, s)
    assert "지키는 글" in md.read_text(encoding="utf-8")
    assert {p: p.read_bytes() for p in settings.uploads_dir.rglob("*") if p.is_file() and p != md} == {p: b for p, b in before.items() if p != md}


def test_nothing_is_swept_when_the_db_cannot_be_read(user_client, db, settings, app, monkeypatch):
    from sqlalchemy.exc import OperationalError

    s = _solution(db)
    _upload(user_client, s, ("소개.txt", "지키는 글".encode()))
    before = _md(settings, s).read_bytes()

    real = db.get

    def broken(model, *a, **kw):
        if model is Solution:
            raise OperationalError("select", {}, Exception("disk I/O error"))
        return real(model, *a, **kw)

    monkeypatch.setattr(db, "get", broken)
    assert rebuild_if_stale(app.state.mirror, db, settings.uploads_dir) is False
    assert _md(settings, s).read_bytes() == before


def test_delete_screens_tell_how_long_backups_keep_it(user_client, db, settings, app):
    app.state.settings.backup_keep_days = 30
    s = Solution(name="가상", created_by_id=1)
    db.add(s)
    db.commit()
    _upload(user_client, s, ("소개.txt", "글".encode()))
    f = _row(db, "소개.txt")
    note = "이미 만든 백업에는 최대 30일 동안 남을 수 있고, 마지막 백업에는 더 오래 남을 수 있어요."
    for url in (f"/files/{f.id}/delete", f"/solutions/{s.id}/delete", "/solutions?view=table"):  # 스크립트 없는 확인 화면, 목록의 되묻기
        assert user_client.get(url).text.count(note) == 1, url
    assert user_client.get(f"/solutions/{s.id}").text.count(note) == 2  # 솔루션 삭제와 자료 삭제의 되묻기
