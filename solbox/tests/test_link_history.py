"""연결 이력 (2026-12-02): N:M 연결을 잇고 푼 기록 (app/link_history.py), 상세 화면의 접힌 "연결 이력" 카드."""
import re

from sqlalchemy import select

from app import link_history, ontology
from app.models import BM, Activity, Customer, CustomerNeed, Initiative, LinkChange, Solution, User


def _rows(db):
    db.expire_all()
    return [(r.relation, r.a_type, r.a_id, r.b_type, r.b_id, r.action) for r in db.scalars(select(LinkChange).order_by(LinkChange.id))]


def test_every_link_relation_is_tracked():
    links = {t for r in ontology.RELATIONS if r.storage == "link" for t in r.physical.split()}
    own = {t for r in ontology.RELATIONS if r.key in ontology.OWN_LINK_HISTORY for t in r.physical.split()}
    assert own == {"opportunity_won_solutions"}, "제 이력 표가 있는 관계만 뺀다 (수주한 솔루션: tests/test_won_solutions.py 가 그 이력을 본다)"
    assert set(link_history.TABLE_RELATIONS) == links - own
    from app.models import Base

    seen = {p.secondary.name for m in Base.registry.mappers for p in m.relationships if p.secondary is not None}
    assoc = {t for t, cols in link_history.ASSOC_COLUMNS.items() if len(cols) == 2}  # 줄 객체로 매핑된 연결 표 (R56 본부 영업기회 후보)
    assert links <= seen | assoc, "연결 표마다 ORM 관계(또는 줄 객체)가 있어야 바뀜을 볼 수 있다"
    assert assoc == {"dept_opportunity_solutions"}
    for table in assoc:  # 줄 객체의 두 키 칸이 가리키는 유형 = 그 관계의 양쪽 유형
        rel = next(r for r in ontology.RELATIONS if r.key == link_history.TABLE_RELATIONS[table])
        assert {code for _col, code in link_history.ASSOC_COLUMNS[table]} == {*rel.source, *rel.target}, table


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
    assert "공공 패키지" in card and f'href="/bms/{b.id}"' in card and "(지운 사업 모델 " in card and "이음" in card and "kim" in card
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


# ---- 단일 키 칸 연결 (2026-12-02) ----

def test_fk_relations_are_tracked_and_defined():
    keys = {r.key: r for r in ontology.RELATIONS}
    assert all(keys[k].storage == "fk" for k in ontology.LINK_HISTORY_FK)
    assert {rel for cols in link_history.FK_COLUMNS.values() for _c, rel, _o in cols} == set(ontology.LINK_HISTORY_FK)


def test_fk_change_by_column_or_relationship_records_remove_and_add(db):
    from app.models import Contact, Partner, Project, Strategy

    c1, c2 = Customer(name="가"), Customer(name="나")
    db.add_all([c1, c2]); db.flush()
    pr = Project(name="프로젝트", customer_id=c1.id)
    db.add(pr); db.commit()
    assert ("R2", "customer", c1.id, "project", pr.id, "added") in _rows(db)
    pr.customer = c2; db.commit()
    pr.customer_id = c1.id; db.commit()
    assert _rows(db)[-4:] == [("R2", "customer", c1.id, "project", pr.id, "removed"), ("R2", "customer", c2.id, "project", pr.id, "added"),
                              ("R2", "customer", c2.id, "project", pr.id, "removed"), ("R2", "customer", c1.id, "project", pr.id, "added")]
    p = Partner(name="파트너"); s = Strategy(title="방향"); i = Initiative(title="과제")
    db.add_all([p, s, i]); db.commit()
    person = Contact(name="홍", customer_id=c1.id); db.add(person); db.commit()
    person.customer_id, person.partner_id = None, p.id
    i.strategy = s
    db.commit()
    tail = _rows(db)[-3:]
    assert ("R50", "contact", person.id, "customer", c1.id, "removed") in tail and ("R51", "contact", person.id, "partner", p.id, "added") in tail
    assert ("R41", "initiative", i.id, "strategy", s.id, "added") in tail


def test_fk_cleared_because_the_other_record_is_deleted_is_not_a_link_change(admin_client, db):
    from app.models import Opportunity, Strategy

    c = Customer(name="가"); db.add(c); db.flush()
    o = Opportunity(name="기회", customer_id=c.id); s = Strategy(title="방향")
    db.add_all([o, s]); db.flush()
    i = Initiative(title="과제", strategy_id=s.id); db.add(i); db.commit()
    before = len(_rows(db))
    admin_client.post(f"/strategies/{s.id}/delete")
    assert len(_rows(db)) == before, "방향을 지워 비워진 과제의 방향 칸은 연결 이력이 아니다 (삭제 기록에 남는다)"


def test_fk_link_shows_on_both_detail_pages(user_client, db):
    from app.models import Project

    c1, c2 = Customer(name="첫 고객"), Customer(name="둘째 고객")
    db.add_all([c1, c2]); db.flush()
    pr = Project(name="옮길 프로젝트", customer_id=c1.id); db.add(pr); db.commit()
    pr.customer = c2; db.commit()
    card = user_client.get(f"/customers/{c1.id}").text.split('id="h-link-hist"')[1].split("</section>")[0]
    assert "옮길 프로젝트" in card and "풂" in card
    card = user_client.get(f"/projects/{pr.id}").text.split('id="h-link-hist"')[1].split("</section>")[0]
    assert "첫 고객" in card and "둘째 고객" in card


# ---- 본부 영업기회 (main 병합 2026-12-02): 후보 줄(R56, 줄 객체)·활동 기록(R57)·고객(R58) ----

def test_dept_opportunity_candidate_activity_and_customer_links_are_recorded(db):
    from app.models import DeptOppSolution, DeptOpportunity

    s, c, c2 = Solution(name="s"), Customer(name="c"), Customer(name="c2")
    d = DeptOpportunity(code="X-1", name="d")
    a = Activity(kind="meeting", title="회의", raw_text="x")
    db.add_all([s, c, c2, d, a]); db.commit()
    d.candidates.append(DeptOppSolution(solution_id=s.id, reason="이유", source="manual"))
    a.dept_opportunities = [d]
    d.customer_id = c.id
    db.commit()
    d.customer = c2
    d.candidates.clear()
    db.commit()
    rows = _rows(db)
    assert sorted(rows[:3]) == sorted([("R56", "dept_opportunity", d.id, "solution", s.id, "added"), ("R58", "dept_opportunity", d.id, "customer", c.id, "added"),
                                       ("R57", "activity", a.id, "dept_opportunity", d.id, "added")])
    assert sorted(rows[3:]) == sorted([("R56", "dept_opportunity", d.id, "solution", s.id, "removed"),
                                       ("R58", "dept_opportunity", d.id, "customer", c.id, "removed"), ("R58", "dept_opportunity", d.id, "customer", c2.id, "added")])
    d.candidates.append(DeptOppSolution(solution_id=s.id, reason="", source="ai")); db.commit()
    assert len(s.dept_candidates) == 1 and len(d.candidates) == 1  # 줄을 세션에 읽어 둔다 (ORM cascade 로 지워지는 길)
    db.delete(s); db.commit()  # 솔루션을 지워 함께 사라진 후보 줄은 연결 이력이 아니다
    assert len(_rows(db)) == 7
    s2 = Solution(name="s2"); db.add(s2); db.commit()
    d.candidates.append(DeptOppSolution(solution_id=s2.id, reason="", source="manual")); db.commit()
    assert len(_rows(db)) == 8
    assert len(d.candidates) == 1 and len(s2.dept_candidates) == 1
    db.delete(d); db.commit()  # 본부 영업기회를 지워 함께 사라진 후보 줄(읽어 둔 것)도 연결 이력이 아니다
    assert len(_rows(db)) == 8


def test_solution_detail_link_history_shows_dept_candidate_added(user_client, db):
    from app import dept_opps
    from app.models import DeptOpportunity

    s, d = Solution(name="공조 솔루션"), DeptOpportunity(code="X-9", name="사업부 공조 건")
    db.add_all([s, d]); db.commit()
    assert dept_opps.add_candidate(db, d, s.id, "이유", "manual")
    db.commit()
    assert _rows(db) == [("R56", "dept_opportunity", d.id, "solution", s.id, "added")]
    card = user_client.get(f"/solutions/{s.id}").text.split('id="h-link-hist"')[1].split("</section>")[0]
    assert "본부 영업기회" in card and "사업부 공조 건" in card and f'href="/dept-opportunities/{d.id}"' in card and "이음" in card


def test_need_is_called_by_its_words(user_client, db):
    """고객 니즈는 이름이 없어 글로 부른다 (길면 줄인다, 2027-01-01)."""
    c, n = Customer(name="한빛병원"), CustomerNeed(position=0, content="냉방\n전기료 줄이기 " + "가" * 100)
    db.add_all([c, n]); db.commit()
    n.customer_id = c.id; db.commit()
    other = link_history.rows_for(db, c)[0]["other"]
    assert other.startswith("냉방 전기료 줄이기 가") and other.endswith("…") and len(other) == link_history.NEED_NAME_CHARS
    assert "냉방 전기료 줄이기" in user_client.get(f"/customers/{c.id}").text.split("연결 이력")[1]
