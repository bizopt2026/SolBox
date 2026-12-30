"""통째로 지운 솔루션·사업 방향·과제의 원본이 남지 않는지 (보안팀 재현 2026-12-30, `app/leftovers.py`): 원본 하나가 열려 있어도 나머지는 지우고,
남은 것은 화면에 알리고, 다음 시작 때 지운다. 시작 때 지우기는 되돌릴 수 없으므로 살아 있는 기록의 원본과 확실하지 않은 것은 남긴다. 파일은 모두 가짜다."""
from __future__ import annotations

import os
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text as sql

from app import file_texts, leftovers, ops_warnings
from app.knowledge import KnowledgeMirror
from app.models import AppSetting, Customer, DeletionLog, Initiative, Opportunity, Solution, SolutionFile, Strategy, User, WorkspaceFile

SPOTS = {  # 유형: (모델, 주소, 올리는 주소의 글자, 자료 모델, 자료가 대상을 가리키는 칸)
    "solution": (Solution, "/solutions", SolutionFile, "solution_id"),
    "strategy": (Strategy, "/strategies", WorkspaceFile, "strategy_id"),
    "initiative": (Initiative, "/initiatives", WorkspaceFile, "initiative_id"),
}
THREE = (("하나.txt", b"one"), ("둘.pdf", b"two"), ("셋.hwp", b"three"))


@pytest.fixture(params=list(SPOTS), ids=["솔루션", "사업 방향", "과제"])
def spot(request, user_client, db, settings, app):
    return Spot(request.param, user_client, db, settings, app)


class Spot:
    def __init__(self, kind, client, db, settings, app):
        self.kind, self.client, self.db, self.settings, self.app = kind, client, db, settings, app
        self.model, base, self.file_model, self.column = SPOTS[kind]
        kim = db.query(User).filter_by(username="kim").one()
        obj = self.model(created_by_id=kim.id, **{"name" if kind == "solution" else "title": "가상 대상"})
        db.add(obj)
        db.commit()
        self.id = obj.id
        self.url = f"{base}/{self.id}"
        self.folder = settings.uploads_dir / file_texts.FOLDERS[kind] / str(self.id)

    def upload(self, *files):
        """올린 원본들의 경로."""
        r = self.client.post(f"{self.url}/files", files=[("files", (n, d, "application/octet-stream")) for n, d in files])
        assert r.status_code == 200
        self.db.expire_all()
        rows = self.db.query(self.file_model).filter_by(**{self.column: self.id}).order_by(self.file_model.id).all()
        return [self.folder / f.stored_name for f in rows][-len(files):]

    def delete(self):
        r = self.client.post(f"{self.url}/delete")
        assert r.status_code == 200
        self.db.expire_all()
        assert self.db.get(self.model, self.id) is None and self.db.query(self.file_model).count() == 0
        return r.text

    def start(self):
        self.db.expire_all()
        leftovers.clean_at_start(self.db, self.settings.uploads_dir)

    def told(self):
        """관리자에게 보이는 운영 경고 글."""
        self.settings.scheduler_enabled = True
        self.db.expire_all()
        return " ".join(w.text for w in ops_warnings.collect(self.db, self.settings, datetime.now()) if w.code.startswith("leftover"))


def busy(m, *paths):
    """다른 프로그램이 열어 둔 파일: Windows 처럼 지우기만 거절된다."""
    names, real = {p.name for p in paths}, os.unlink

    def unlink(path, *a, **kw):
        if os.path.basename(os.fspath(path)) in names:
            raise PermissionError(13, "다른 프로그램이 씀", str(path))
        return real(path, *a, **kw)

    m.setattr(os, "unlink", unlink)
    m.setattr(leftovers, "TRIES", 2)
    m.setattr(leftovers, "WAIT_S", 0)


# ---------- 지울 때 ----------

@pytest.mark.parametrize("which", [0, 1, 2], ids=["첫째", "가운데", "마지막"])
def test_one_open_original_does_not_stop_the_rest(spot, monkeypatch, which):
    paths = spot.upload(*THREE)
    with monkeypatch.context() as m:
        busy(m, paths[which])
        page = spot.delete()
    assert [p.exists() for p in paths] == [i == which for i in range(3)]
    assert "원본 파일" in page and "아직 남아 있어요" in page and "삭제했어요. 지운 내용은" not in page
    assert not (spot.folder / "자료글.md").exists()
    spot.start()
    assert not spot.folder.exists() and spot.told() == ""


def test_nothing_left_says_deleted_and_removes_the_folder(spot):
    spot.upload(*THREE)
    assert "삭제했어요. 지운 내용은" in spot.delete() and not spot.folder.exists()


def test_linked_copies_are_refreshed_even_when_an_original_is_open(spot, monkeypatch):
    path, = spot.upload(("하나.txt", b"one"))
    root = spot.settings.knowledge_dir
    db = spot.db
    if spot.kind == "strategy":
        other = Initiative(title="딸린 과제", created_by_id=1, strategy_id=spot.id)
    else:
        customer = Customer(name="가상 고객", created_by_id=1)
        db.add(customer)
        db.flush()
        other = Opportunity(name="딸린 기회", customer_id=customer.id, created_by_id=1)
        if spot.kind == "solution":
            other.solutions.append(db.get(Solution, spot.id))
        else:
            this = db.get(Initiative, spot.id)
            this.opportunities.append(other)
    db.add(other)
    db.commit()
    mirror = KnowledgeMirror(root)
    mirror.sync(other)
    copy = mirror.path_for(other)
    assert "가상 대상" in copy.read_text(encoding="utf-8")
    with monkeypatch.context() as m:
        busy(m, path)
        spot.delete()
    assert path.exists() and "가상 대상" not in copy.read_text(encoding="utf-8")


def test_unexpected_error_after_commit_is_told_not_raised(spot, monkeypatch):
    spot.upload(("하나.txt", b"one"))

    def boom(*a, **kw):
        raise RuntimeError("예상 못 한 오류")

    with monkeypatch.context() as m:
        m.setattr(leftovers, "_remove", boom)
        assert "아직 남아 있어요" in spot.delete()


# ---------- 시작할 때 ----------

def leave_one(spot, monkeypatch, *files):
    """원본이 열린 채 통째로 지워 남은 원본."""
    path, = spot.upload(*(files or (("하나.txt", b"one"),)))
    with monkeypatch.context() as m:
        busy(m, path)
        spot.delete()
    assert path.exists()
    return path


def test_still_open_at_start_is_kept_told_and_cleaned_later(spot, monkeypatch):
    path = leave_one(spot, monkeypatch)
    with monkeypatch.context() as m:
        busy(m, path)
        spot.start()
    assert path.exists() and "원본 파일 1개" in spot.told() and "열려 있어" in spot.told()
    spot.start()
    assert not path.exists() and spot.told() == ""


def test_many_leftovers_are_told_as_one_line(spot):
    folder = spot.settings.uploads_dir / "solutions" / "900"
    folder.mkdir(parents=True)
    for n in range(leftovers.KEPT + 5):
        (folder / f"{n}.txt").write_bytes(b"x")
    spot.start()
    assert len(spot.db.get(AppSetting, leftovers.KEY).value["unclear"]) == leftovers.KEPT and "여러 개(100개 이상)" in spot.told()


def test_warning_goes_away_when_a_person_removes_the_file(spot, monkeypatch):
    path = leave_one(spot, monkeypatch)
    with monkeypatch.context() as m:
        busy(m, path)
        spot.start()
    path.unlink()
    assert spot.told() == ""


def test_live_originals_are_never_touched(spot, monkeypatch):
    paths = spot.upload(*THREE)
    before = [p.read_bytes() for p in paths]
    spot.start()
    assert [p.read_bytes() for p in paths] == before and spot.told() == ""


def _log(spot, kind=None, number=None, **snapshot):
    spot.db.add(DeletionLog(target_type=kind or spot.kind, target_id=number or spot.id, name="옛 기록", snapshot=snapshot,
                            deleted_at=datetime.now() + timedelta(minutes=1)))
    spot.db.commit()


def file_type(spot):
    return "solution_file" if spot.kind == "solution" else "workspace_file"


def test_number_used_again_or_restored_live_record_wins_over_old_log(spot):
    """삭제 기록이 있는데 같은 번호의 기록이 살아 있다 (번호가 다시 쓰였거나 백업에서 되돌림): 하나도 지우지 않고, 주인 모르는 파일만 알린다."""
    path, = spot.upload(("하나.txt", b"one"))
    file_id = int(path.stem)
    _log(spot, id=spot.id)
    _log(spot, file_type(spot), file_id, **{"id": file_id, "stored_name": path.name, spot.column: spot.id})
    old = spot.folder / "900.txt"
    old.write_bytes(b"old")
    _log(spot, file_type(spot), 900, **{"id": 900, "stored_name": "900.txt", spot.column: spot.id})
    spot.start()
    assert path.read_bytes() == b"one" and old.exists()
    assert "1개" in spot.told() and "확실하지 않아" in spot.told()


def test_live_file_row_without_its_owner_keeps_the_original(spot, monkeypatch):
    """대상은 지웠는데 자료 줄이 살아 있다 (엇갈린 복원)."""
    path = leave_one(spot, monkeypatch)
    spot.db.execute(sql("PRAGMA foreign_keys=OFF"))
    spot.db.execute(sql(f"INSERT INTO {spot.file_model.__tablename__} (id, {spot.column}, original_name, stored_name, extract_status, size"
                        + (", kind" if spot.kind == "solution" else "") + ") VALUES (:i, :o, '하나.txt', :s, 'ok', 3" + (", 'related'" if spot.kind == "solution" else "") + ")"),
                    {"i": int(path.stem), "o": spot.id, "s": path.name})
    spot.db.commit()
    spot.start()
    assert path.exists()


def test_file_number_used_again_elsewhere_keeps_the_original(spot, monkeypatch):
    """지운 자료의 번호를 살아 있는 다른 자료가 쓴다 (번호 표시가 생기기 전의 재사용·엇갈린 복원)."""
    path = leave_one(spot, monkeypatch)
    other = spot.model(created_by_id=1, **{"name" if spot.kind == "solution" else "title": "다른 대상"})
    spot.db.add(other)
    spot.db.flush()
    spot.db.add(spot.file_model(id=int(path.stem), original_name="다른 자료.txt", stored_name=path.name, created_by_id=1, **{spot.column: other.id}))
    spot.db.commit()
    spot.start()
    assert path.exists() and "확실하지 않아" in spot.told()


def test_file_used_by_another_live_record_is_kept(spot, monkeypatch):
    """두 기록이 같은 파일을 가리킨다: 하나가 살아 있으면 남긴다."""
    path = leave_one(spot, monkeypatch)
    other = Solution(name="다른 솔루션", created_by_id=1)
    spot.db.add(other)
    spot.db.flush()
    way = os.path.relpath(path, spot.settings.uploads_dir / "solutions" / str(other.id))
    spot.db.add(SolutionFile(solution_id=other.id, original_name="같은 파일.txt", stored_name=way, created_by_id=1))
    spot.db.commit()
    spot.start()
    assert path.exists() and "확실하지 않아" in spot.told()


def test_file_shared_with_another_record_survives_whole_delete(user_client, db, settings, app):
    a, b = Spot("strategy", user_client, db, settings, app), Spot("initiative", user_client, db, settings, app)
    path, = a.upload(("같이.txt", b"shared"))
    db.add(WorkspaceFile(initiative_id=b.id, original_name="같이.txt", stored_name=os.path.relpath(path, b.folder), created_by_id=1))
    db.commit()
    r = user_client.post(f"{a.url}/delete")
    assert path.read_bytes() == b"shared" and "아직 남아 있어요" in r.text


def test_originals_put_back_after_the_delete_are_kept_and_told(spot, monkeypatch):
    """백업의 uploads 를 되돌려 지운 자료의 원본이 다시 생겼다: 지운 때보다 뒤에 생긴 파일은 일부러 되돌린 것일 수 있다."""
    path = leave_one(spot, monkeypatch)
    for log in spot.db.query(DeletionLog):
        log.deleted_at -= timedelta(days=1)
    spot.db.commit()
    spot.start()
    assert path.exists() and "확실하지 않아" in spot.told() and path.name in spot.told()


@pytest.mark.parametrize("gone", ["대상 기록", "자료 기록", "모두"])
def test_missing_deletion_log_keeps_the_original(spot, monkeypatch, gone):
    path = leave_one(spot, monkeypatch)
    q = spot.db.query(DeletionLog)
    if gone != "모두":
        q = q.filter_by(target_type=spot.kind if gone == "대상 기록" else file_type(spot))
    q.delete()
    spot.db.commit()
    spot.start()
    assert path.exists() and "확실하지 않아" in spot.told()


@pytest.mark.parametrize("change", [{"stored_name": "다른.txt"}, {"owner": 999}, None], ids=["보관 이름 다름", "다른 대상의 자료", "칸 값 없음"])
def test_deletion_log_that_does_not_match_keeps_the_original(spot, monkeypatch, change):
    path = leave_one(spot, monkeypatch)
    log = spot.db.query(DeletionLog).filter_by(target_type=file_type(spot)).one()
    log.snapshot = {} if change is None else {**log.snapshot, **{(spot.column if k == "owner" else k): v for k, v in change.items()}}
    spot.db.commit()
    spot.start()
    assert path.exists()


def test_empty_or_unreadable_db_deletes_nothing(spot, monkeypatch, tmp_path):
    from app.db import Base, make_engine, make_session_factory

    live = Spot(spot.kind, spot.client, spot.db, spot.settings, spot.app).upload(("산 것.txt", b"live"))[0]
    dead = spot.upload(("하나.txt", b"one"))[0]
    with monkeypatch.context() as m:
        busy(m, dead)
        spot.client.post(f"{spot.url}/delete")
    empty = make_engine(tmp_path / "empty.db")
    Base.metadata.create_all(empty)
    bare = make_engine(tmp_path / "bare.db")  # 표도 없다
    (tmp_path / "broken.db").write_bytes(b"not a database" * 100)
    broken = make_engine(tmp_path / "broken.db")
    try:
        for engine in (empty, bare, broken):
            with make_session_factory(engine)() as other:
                leftovers.clean_at_start(other, spot.settings.uploads_dir)  # 예외도 올리지 않는다
            assert live.exists() and dead.exists()
        with make_session_factory(empty)() as other:
            assert len(other.get(AppSetting, leftovers.KEY).value["unclear"]) == 2
    finally:
        for engine in (empty, bare, broken):
            engine.dispose()


def test_unknown_things_in_a_deleted_folder_are_kept(spot, monkeypatch):
    path = leave_one(spot, monkeypatch)
    stranger, sub = spot.folder / "남의 파일.txt", spot.folder / "하위"
    stranger.write_text("원본", encoding="utf-8")
    sub.mkdir()
    (sub / path.name).write_bytes(b"x")
    spot.start()
    assert not path.exists() and stranger.exists() and (sub / path.name).exists() and "2개" in spot.told()


# ---------- 업로드 폴더 밖 ----------

def test_linked_folder_is_not_followed(spot, monkeypatch, tmp_path):
    path = leave_one(spot, monkeypatch)
    outside = tmp_path / "밖"
    os.replace(spot.folder, outside)
    spot.folder.symlink_to(outside, target_is_directory=True)
    spot.start()
    assert (outside / path.name).exists() and spot.folder.is_symlink()


def test_linked_parent_folder_is_not_followed(spot, monkeypatch, tmp_path):
    path = leave_one(spot, monkeypatch)
    outside, parent = tmp_path / "밖", spot.folder.parent
    os.replace(parent, outside)
    parent.symlink_to(outside, target_is_directory=True)
    spot.start()
    assert (outside / str(spot.id) / path.name).exists()


def test_linked_file_is_not_touched(spot, monkeypatch, tmp_path):
    path = leave_one(spot, monkeypatch)
    outside = tmp_path / "밖.txt"
    os.replace(path, outside)
    path.symlink_to(outside)
    for log in spot.db.query(DeletionLog):
        log.deleted_at += timedelta(days=1)  # 때가 아니라 링크라서 남기는지 본다
    spot.db.commit()
    spot.start()
    assert outside.read_bytes() == b"one" and path.is_symlink()


def test_whole_delete_does_not_follow_links_or_leave_the_folder(spot, tmp_path):
    linked, escaping = spot.upload(("하나.txt", b"one"), ("둘.txt", b"two"))
    outside, target = tmp_path / "밖.txt", spot.settings.uploads_dir / "지키는 것.txt"
    os.replace(linked, outside)
    linked.symlink_to(outside)
    target.write_bytes(b"keep")
    row = spot.db.get(spot.file_model, int(escaping.stem))
    row.stored_name = os.path.relpath(target, spot.folder)
    spot.db.commit()
    assert "아직 남아 있어요" in spot.delete()
    assert outside.read_bytes() == b"one" and linked.is_symlink() and target.read_bytes() == b"keep"


def test_whole_delete_does_not_follow_a_linked_folder(spot, tmp_path):
    path, = spot.upload(("하나.txt", b"one"))
    outside = tmp_path / "밖"
    os.replace(spot.folder, outside)
    spot.folder.symlink_to(outside, target_is_directory=True)
    spot.delete()
    assert (outside / path.name).exists()


def test_server_start_cleans_leftovers(settings, app, spot, monkeypatch):
    from fastapi.testclient import TestClient

    path = leave_one(spot, monkeypatch)
    spot.db.commit()
    with TestClient(app):
        thread = getattr(app.state, "knowledge_rebuild_thread", None)
        if thread is not None:
            thread.join(10)
    assert not path.exists()
