"""글 이력 (2026-12-02): 자유 글 칸의 옛 글·새 글 (app/history.py stamp_text, 표 text_changes), 상세 화면의 접힌 "글 이력" 카드."""
import re

from sqlalchemy import select

from app import history, ontology
from app.models import Activity, Customer, Opportunity, Solution, TextChange, User


def _rows(db):
    db.expire_all()
    return [(r.target_type, r.target_id, r.field, r.old_value, r.new_value) for r in db.scalars(select(TextChange).order_by(TextChange.id))]


def test_fields_exist_and_have_labels():
    from app.models import Base

    reg = {m.class_.__name__: m for m in Base.registry.mappers}
    for code, fields in ontology.TEXT_HISTORY_FIELDS.items():
        cols = reg[ontology.TYPES[code].model_name].local_table.c
        for f in fields:
            assert f in cols, (code, f)
            assert history.text_label(code, f) != f, (code, f)


def test_edit_records_old_and_new_but_not_creation_or_same_text(db):
    s = Solution(name="AI 공조", summary="첫 소개"); db.add(s); db.commit()
    assert _rows(db) == []
    s = db.get(Solution, s.id)
    s.summary = "고친 소개"; db.commit()
    s.summary = " 고친 소개 "; db.commit()  # 앞뒤 공백만 다르면 남기지 않는다
    db.expire_all()
    db.get(Solution, s.id).stage = "tapping"; db.commit()  # 코드 칸은 글 이력이 아니다
    assert _rows(db) == [("solution", s.id, "summary", "첫 소개", "고친 소개")]


def test_unloaded_value_still_keeps_old_text_and_long_text_is_cut(db):
    c = Customer(name="가", memo="옛 메모"); db.add(c); db.commit()  # 커밋 뒤에는 칸이 만료된다 (읽지 않은 채 바꾼다)
    c.memo = "새 메모"; db.commit()
    assert _rows(db)[-1] == ("customer", c.id, "memo", "옛 메모", "새 메모")
    a = Activity(kind="meeting", title="회의", raw_text="짧은 글"); db.add(a); db.commit()
    a.raw_text = "가" * (ontology.TEXT_HISTORY_MAX + 50); db.commit()
    new = _rows(db)[-1][4]
    assert len(new) == ontology.TEXT_HISTORY_MAX + len("…(줄임)") and new.endswith("…(줄임)")


def test_detail_card_shows_before_after_and_who(user_client, db):
    c = Customer(name="한빛"); db.add(c); db.flush()
    o = Opportunity(name="한빛 절감", customer_id=c.id, memo="처음 메모"); db.add(o); db.commit()
    page = user_client.get(f"/opportunities/{o.id}/edit").text
    data = {k: v for k, v in re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', page)}
    data.update({"name": "한빛 절감", "customer_id": str(c.id), "memo": "고친 메모", "stage": "discovery"})
    user_client.post(f"/opportunities/{o.id}", data=data)
    kim = db.scalars(select(User).where(User.username == "kim")).one()
    row = db.scalars(select(TextChange).where(TextChange.field == "memo")).one()
    assert (row.old_value, row.new_value, row.changed_by_id) == ("처음 메모", "고친 메모", kim.id)
    card = user_client.get(f"/opportunities/{o.id}").text.split('id="h-text-hist"')[1].split("</section>")[0]
    assert "메모" in card and "처음 메모" in card and "고친 메모" in card and "kim" in card


def test_merge_text_changes_are_marked(admin_client, db, monkeypatch):
    from app import backup

    monkeypatch.setattr(backup, "run_backup", lambda settings, now=None: settings.backup_dir / "fake")
    k, a = Customer(name="케이", memo="K 메모"), Customer(name="에이", memo="A 메모")
    db.add_all([k, a]); db.commit()
    admin_client.post(f"/customers/{a.id}/merge", data={"other": str(k.id), "keep": str(k.id), "confirm": "1"})
    db.expire_all()
    rows = db.scalars(select(TextChange).where(TextChange.target_type == "customer", TextChange.target_id == k.id)).all()
    assert rows and {r.source for r in rows} == {"merge"} and any(r.field == "memo" and r.old_value == "K 메모" for r in rows)


def test_dept_opportunity_keeps_only_human_memo_not_sap_source_columns(db):
    """사업부 영업기회 (main 병합 2026-12-02): 사람이 쓰는 메모만 글 이력. 엑셀이 매주 덮어쓰는 원본 칸은 남기지 않는다."""
    from app.models import DeptOpportunity

    assert ontology.TEXT_HISTORY_FIELDS["dept_opportunity"] == ("memo",)
    d = DeptOpportunity(code="X-1", name="원본 이름", remark="원본 비고", memo="첫 메모"); db.add(d); db.commit()
    d.name, d.remark, d.client = "새 원본 이름", "새 비고", "새 발주처"; db.commit()
    d.memo = "고친 메모"; db.commit()
    assert _rows(db) == [("dept_opportunity", d.id, "memo", "첫 메모", "고친 메모")]
