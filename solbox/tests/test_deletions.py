"""삭제 기록 (2026-12-02): 지운 기록의 이름·칸 값·사람 (app/deletions.py), 관리 › 삭제 기록 화면."""
from sqlalchemy import select

from app.models import Activity, DeletionLog, FollowUp, Solution, SolutionFile, User


def _logs(db):
    db.expire_all()
    return db.scalars(select(DeletionLog).order_by(DeletionLog.id)).all()


def test_deleting_from_screen_leaves_name_snapshot_and_who(admin_client, db):
    s = Solution(name="AI 공조", summary="건물 공조 최적화")
    db.add(s); db.commit()
    sid = s.id
    admin_client.post(f"/solutions/{sid}/delete")
    (log,) = _logs(db)
    admin = db.scalars(select(User).where(User.role == "admin")).first()
    assert (log.target_type, log.target_id, log.name, log.deleted_by_id) == ("solution", sid, "AI 공조", admin.id)
    assert log.snapshot["summary"] == "건물 공조 최적화" and log.snapshot["stage"] == "intake"
    page = admin_client.get("/admin/deletions").text
    assert "AI 공조" in page and "건물 공조 최적화" in page and f"{sid}번" in page


def test_children_deleted_with_parent_are_marked_and_untracked_rows_skipped(db):
    s = Solution(name="부모"); db.add(s); db.flush()
    f = SolutionFile(solution_id=s.id, original_name="소개서.pdf", stored_name="x.pdf")
    a = Activity(kind="meeting", title="회의", raw_text="x")
    a.follow_ups = [FollowUp(task="견적")]
    db.add_all([f, a]); db.commit()
    db.delete(s); db.delete(a); db.commit()
    logs = {(l.target_type, l.name): l for l in _logs(db)}
    assert logs[("solution_file", "소개서.pdf")].with_parent == f"solution:{s.id}"
    assert ("solution", "부모") in logs and ("activity", "회의") in logs
    assert not any(t == "follow_up" for t, _ in logs), "후속 조치 줄은 남기지 않는다"


def test_secret_columns_are_not_kept_and_long_text_is_cut(db):
    from app import deletions, ontology

    u = User(username="lee", name="이", password_hash="x" * 10, role="user")
    db.add(u); db.commit()
    snap = deletions.snapshot(u)
    assert "password_hash" not in snap and snap["username"] == "lee"
    a = Activity(kind="meeting", title="긴 글", raw_text="가" * 5000)
    assert len(deletions.snapshot(a)["raw_text"]) == ontology.DELETION_TEXT_MAX + 1


def test_page_is_admin_only_and_filters(admin_client, user_client, db):
    db.add_all([DeletionLog(target_type="solution", target_id=1, name="가 솔루션", snapshot={}),
                DeletionLog(target_type="customer", target_id=2, name="나 고객", snapshot={})]); db.commit()
    assert user_client.get("/admin/deletions").status_code == 403
    page = admin_client.get("/admin/deletions?type=customer").text
    assert "나 고객" in page and "가 솔루션" not in page
    page = admin_client.get("/admin/deletions?q=솔루션").text
    assert "가 솔루션" in page and "나 고객" not in page
