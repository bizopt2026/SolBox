"""연결 이력 (2026-12-02): N:M 연결을 잇고 푼 기록 (app/link_history.py), 상세 화면의 접힌 "연결 이력" 카드."""
import re

from sqlalchemy import select

from app import link_history, ontology
from app.models import BM, Activity, Customer, Initiative, LinkChange, Solution, User


def _rows(db):
    db.expire_all()
    return [(r.relation, r.a_type, r.a_id, r.b_type, r.b_id, r.action) for r in db.scalars(select(LinkChange).order_by(LinkChange.id))]


def test_every_link_relation_is_tracked():
    links = {t for r in ontology.RELATIONS if r.storage == "link" for t in r.physical.split()}
    assert set(link_history.TABLE_RELATIONS) == links
    from app.models import Base

    seen = {p.secondary.name for m in Base.registry.mappers for p in m.relationships if p.secondary is not None}
    assert links <= seen, "연결 표마다 ORM 관계가 있어야 바뀜을 볼 수 있다"


def test_adds_and_removes_once_in_relation_direction(db):
    b, s, i = BM(name="b", kind="new"), Solution(name="s"), Initiative(title="i")
    db.add_all([b, s, i]); db.commit()
    i.bms = [b]; i.solutions = [s]; db.commit()
    b.initiatives = []; db.commit()  # 반대쪽에서 풀어도 관계 방향(과제 → BM)으로 한 줄
    assert _rows(db) == [("R55", "initiative", i.id, "bm", b.id, "added"), ("R42", "initiative", i.id, "solution", s.id, "added"),
                         ("R55", "initiative", i.id, "bm", b.id, "removed")]


def test_links_made_with_a_new_record_are_kept_but_deleting_a_record_is_not_a_link_change(db):
    s = Solution(name="s"); db.add(s); db.commit()
    a = Activity(kind="meeting", title="회의", raw_text="x")
    a.solutions = [s]
    db.add(a); db.commit()
    assert _rows(db) == [("R4", "activity", a.id, "solution", s.id, "added")]
    db.delete(a); db.commit()
    assert len(_rows(db)) == 1


def test_rollback_drops_pending_rows(db):
    s, c = Solution(name="s"), Customer(name="c")
    i = Initiative(title="i"); db.add_all([s, c, i]); db.commit()
    i.customers = [c]
    db.flush()
    db.rollback()
    assert _rows(db) == []


def test_detail_card_shows_who_and_deleted_names(user_client, db):
    b, b2 = BM(name="공공 패키지", kind="new"), BM(name="지울 패키지", kind="new")
    item = Initiative(title="검토"); db.add_all([b, b2, item]); db.commit()
    page = user_client.get(f"/initiatives/{item.id}/edit").text
    rev = re.search(r'name="_rev" value="([^"]+)"', page).group(1)
    user_client.post(f"/initiatives/{item.id}", data={"_rev": rev, "title": "검토", "bm_ids": [str(b.id), str(b2.id)]})
    kim = db.scalars(select(User).where(User.username == "kim")).one()
    assert {r.changed_by_id for r in db.scalars(select(LinkChange))} == {kim.id}
    b2.created_by_id = kim.id; db.commit()
    user_client.post(f"/bms/{b2.id}/delete")
    html = user_client.get(f"/initiatives/{item.id}").text
    card = html.split('id="h-link-hist"')[1].split("</section>")[0]
    assert "공공 패키지" in card and f'href="/bms/{b.id}"' in card and "(지운 BM " in card and "이음" in card and "kim" in card
    assert "연결 이력" in user_client.get(f"/bms/{b.id}").text


# ---- 합치기로 옮긴 연결 (2026-12-02) ----

def test_merge_records_moved_links_as_merge_and_marks_the_deleted_record(admin_client, db, monkeypatch):
    from app.models import Customer, DeletionLog, Initiative, Opportunity, Project

    from app import backup

    monkeypatch.setattr(backup, "run_backup", lambda settings, now=None: settings.backup_dir / "fake")
    k, a = Customer(name="케이"), Customer(name="에이")
    db.add_all([k, a]); db.flush()
    p, o = Project(name="A 프로젝트", customer_id=a.id), Opportunity(name="A 영업기회", customer_id=a.id)
    act, it = Activity(kind="meeting", title="A 회의", raw_text="x"), Initiative(title="A 과제")
    act.customers, it.customers = [a], [a]
    db.add_all([p, o, act, it]); db.commit()
    kid, aid = k.id, a.id
    db.query(LinkChange).delete(); db.commit()
    r = admin_client.post(f"/customers/{aid}/merge", data={"other": str(kid), "keep": str(kid), "confirm": "1"}, follow_redirects=False)
    assert r.status_code == 303, r.text[:500]
    db.expire_all()
    rows = db.scalars(select(LinkChange).order_by(LinkChange.id)).all()
    got = {(x.relation, x.b_id if x.b_type == "customer" else x.a_id, x.action) for x in rows}
    for rel in ("R2", "R27", "R5", "R44"):
        assert (rel, aid, "removed") in got and (rel, kid, "added") in got, rel
    assert {x.source for x in rows} == {"merge"}
    log = db.scalars(select(DeletionLog).where(DeletionLog.target_type == "customer", DeletionLog.target_id == aid)).one()
    assert log.with_parent == f"merged:customer:{kid}"
    assert "합치기" in admin_client.get(f"/customers/{kid}").text.split('id="h-link-hist"')[1].split("</section>")[0]
    assert f"/customers/{kid}" in admin_client.get("/admin/deletions").text
    assert db.info.get("change_source") is None
