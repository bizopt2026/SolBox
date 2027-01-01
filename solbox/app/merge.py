"""같은 회사 기록 합치기 (베타 AE, 2026-11-24): 고객 둘 또는 파트너 둘을 하나로. 관리자만 한다.

흐름: `preview` (아무것도 바꾸지 않는다: 무엇이 옮겨지고 어떤 글이 붙는지, 막히는 까닭) → `execute` (백업을 먼저 만들고, 한 트랜잭션에서 모두 옮기고
없어지는 기록을 지운다). `execute` 는 커밋하지 않는다: 라우터가 사라지는 기록의 사본을 지우고 커밋한 뒤 남는 쪽과 이어진 사본을 다시 쓴다.

옮기는 연결 (온톨로지 관계 번호):
- 파트너: 솔루션의 파트너 칸 R1, 활동 기록 R7(겹치면 하나로), 같은 회사 고객 R25, 올린 파일의 대상 표시 R21.
- 고객: 프로젝트 R2, 영업기회 R27, 제안 건의 고객 R12, 여러 고객 제안에 붙인 고객 R34(겹치면 하나로), 활동 기록 R5(겹치면 하나로),
  고객 니즈 R10, 같은 회사 파트너 R25, 올린 파일의 대상 표시 R21.
- 팀 대화: 팀마다 한 대화로 모은다 (`team_chat.merge_targets`). 건수에는 넣지 않는다: 합치는 관리자도 다른 팀 대화가 있는지 볼 수 없고, 건수는 메모에 남는다.
- 옮기지 않고 없어지는 것: 사라지는 기록의 유래(R22, 한 기록에 유래 하나)와 만든 사람(R24). 이름과 다른 이름은 남는 기록의 다른 이름이 된다.
- 같은 회사 연결이 양쪽에 모두 다른 기록으로 있으면 어느 쪽을 버릴지 짐작하지 않고 막는다.
- 제안 건 방향·구성안 안의 사본 경로 글(R17)과 아직 확인하지 않은 올리기 정리안의 번호는 고치지 않는다 (기록을 지울 때와 같다: 저장할 때 다시 확인한다)."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app import aliases, backup, candidates, record_sources, same_company, team_chat
from app.models import (
    Contact,
    Activity, Contract, Customer, CustomerNeed, DuplicateDismissal, DeptOpportunity, IntakeFile, Opportunity, Partner, Project, Proposal, ReportPlanItem, Solution, User, AIThread,
    activity_customers, activity_partners, proposal_customers, initiative_customers, initiative_partners, Initiative,
)

log = logging.getLogger("app.merge")

KINDS = {"partner": Partner, "customer": Customer}
PLURAL = {"partner": "partners", "customer": "customers"}
KIND_LABEL = {"partner": "파트너", "customer": "고객"}
NOT_FOUND = "합칠 기록 중 하나가 이미 없어요. 합쳐졌거나 지워졌는지 목록에서 확인해 주세요."
BACKUP_FAILED = "백업을 만들지 못해 합치지 않았어요 (아무것도 바꾸지 않았어요): "
TEXT_FIELDS = {"partner": ("contact", "description", "memo"), "customer": ("contact", "memo")}
FIELD_LABEL = {"contact": "연락처", "description": "소개", "memo": "메모", "industry": "업종"}


class MergeStopped(Exception):
    """합칠 수 없다 (문구는 화면에 그대로 보인다)."""


@dataclass
class Preview:
    kind: str
    keep: object
    absorb: object
    counts: list[tuple[str, str, int, str]] = field(default_factory=list)  # (보이는 이름, 관계 번호, 건수, 보태는 글)
    texts: list[tuple[str, str]] = field(default_factory=list)  # (칸 이름, 붙는 글 요약)
    new_aliases: list[str] = field(default_factory=list)
    conflict: str = ""
    total_keep: int = 0
    total_absorb: int = 0


def model_of(kind: str):
    return KINDS[kind]


def _no_chat_work(table):
    """팀 대화에서 나온 활동 기록은 건수에서 뺀다: 합치는 관리자에게 다른 팀 대화가 있다는 것이 드러나지 않게 (옮기기는 모두 옮긴다)."""
    t = Activity.__table__  # 모델로 쓰면 읽기 거르기가 안쪽에도 걸려 뺄 것을 찾지 못한다
    return table.c.activity_id.not_in(select(t.c.id).where(t.c.from_team_chat.is_(True)))


def _link_specs(kind: str) -> list[tuple[str, str, object, tuple]]:
    """옮겨지는 연결 전부: (보이는 이름, 관계 번호, 기록 번호가 든 열, 더 거를 조건). 건수는 이 열을 기록 번호로 묶어 센다."""
    files = ("올린 파일의 대상 표시", "R21", IntakeFile.target_id, (IntakeFile.target_type == kind,))
    if kind == "partner":
        return [
            ("솔루션 (파트너 칸)", "R1", Solution.partner_id, ()),
            ("활동 기록", "R7", activity_partners.c.partner_id, (_no_chat_work(activity_partners),)),
            ("같은 회사 고객", "R25", Partner.id, (Partner.customer_id.is_not(None),)),
            ("과제", "R43", initiative_partners.c.partner_id, ()),
            ("담당자", "R51", Contact.partner_id, ()),
            ("계약 기록", "R60", Contract.partner_id, ()),
            files,
        ]
    return [
        ("프로젝트", "R2", Project.customer_id, ()),
        ("영업기회", "R27", Opportunity.customer_id, ()),
        ("본부 영업기회", "R58", DeptOpportunity.customer_id, ()),
        ("제안 건", "R12", Proposal.customer_id, ()),
        ("여러 고객 제안의 보낼 고객", "R34", proposal_customers.c.customer_id, ()),
        ("활동 기록", "R5", activity_customers.c.customer_id, (_no_chat_work(activity_customers),)),
        ("고객 니즈", "R10", CustomerNeed.customer_id, ()),
        ("같은 회사 파트너", "R25", Partner.customer_id, ()),
        ("업무 보고 계획 항목", "R38", ReportPlanItem.customer_id, ()),
        ("과제", "R44", initiative_customers.c.customer_id, ()),
        ("담당자", "R50", Contact.customer_id, ()),
        ("계약 기록", "R59", Contract.customer_id, ()),
        files,
    ]


def _activities_of(db: Session, cond) -> list[Activity]:
    """옮길 활동 기록 모두: 다른 팀의 팀 대화에서 나온 일도 연결을 잃지 않게 함께 옮긴다 (화면에는 보이지 않는다)."""
    from app import visibility

    with visibility.all_chat_work(db):
        return list(db.scalars(select(Activity).where(cond)))


ID_CHUNK = 500  # SQLite 한 질의의 자리 표시 수 한도(옛 판 999) 안에서 번호를 나눠 묻는다


def link_counts_many(db: Session, kind: str, ids) -> dict[int, list[tuple[str, str, int]]]:
    """여러 기록의 (이름, 관계 번호, 건수) 목록을 한꺼번에: 관계마다 질의 하나(번호를 묶어 센다), 기록 수와 상관없다.
    중복 정리 화면이 후보 쌍마다 따로 세느라 화면 한 번에 질의가 수만 번이었다 (속도 개선 2026-12-10)."""
    ids = sorted({int(i) for i in ids})
    specs = _link_specs(kind)
    counts: list[dict[int, int]] = [{} for _ in specs]
    for start in range(0, len(ids), ID_CHUNK):
        chunk = ids[start:start + ID_CHUNK]
        for k, (_label, _rel, col, where) in enumerate(specs):
            for i, n in db.execute(select(col, func.count()).where(col.in_(chunk), *where).group_by(col).execution_options(**candidates.WITH)):
                counts[k][i] = n
    return {i: [(label, rel, counts[k].get(i, 0)) for k, (label, rel, _c, _w) in enumerate(specs)] for i in ids}


def link_counts(db: Session, kind: str, obj) -> list[tuple[str, str, int]]:
    """기록 하나에 이어진 것의 (이름, 관계 번호, 건수) 목록 (옮겨지는 연결 전부)."""
    return link_counts_many(db, kind, [obj.id])[obj.id]


def total_links(db: Session, kind: str, obj) -> int:
    return sum(c for _l, _r, c in link_counts(db, kind, obj))


def total_links_many(db: Session, kind: str, ids) -> dict[int, int]:
    """여러 기록의 연결 건수 합 {번호: 합}."""
    return {i: sum(c for _l, _r, c in rows) for i, rows in link_counts_many(db, kind, ids).items()}


def default_keep(db: Session, kind: str, a, b):
    """연결이 더 많은 쪽을 남긴다. 같으면 번호가 작은(먼저 만든) 쪽."""
    ta, tb = total_links(db, kind, a), total_links(db, kind, b)
    if ta != tb:
        return a if ta > tb else b
    return a if a.id < b.id else b


def _overlap(db: Session, kind: str, keep, absorb) -> dict[str, int]:
    """겹쳐서 하나로 합쳐질 연결 건수."""
    out = {}
    if kind == "partner":
        for rel, t, col, key in (("R7", activity_partners, activity_partners.c.partner_id, "activity_id"),
                                 ("R43", initiative_partners, initiative_partners.c.partner_id, "initiative_id")):
            out[rel] = db.scalar(select(func.count()).select_from(t).where(
                col == absorb.id, t.c[key].in_(select(t.c[key]).where(col == keep.id)), *((_no_chat_work(t),) if key == "activity_id" else ()))) or 0
    else:
        for rel, t, col, key in (("R5", activity_customers, activity_customers.c.customer_id, "activity_id"),
                                 ("R34", proposal_customers, proposal_customers.c.customer_id, "proposal_id"),
                                 ("R44", initiative_customers, initiative_customers.c.customer_id, "initiative_id")):
            out[rel] = db.scalar(select(func.count()).select_from(t).where(
                col == absorb.id, t.c[key].in_(select(t.c[key]).where(col == keep.id)), *((_no_chat_work(t),) if key == "activity_id" else ()))) or 0
    return out


def conflict_of(db: Session, kind: str, keep, absorb) -> str:
    """같은 회사 연결이 막는 까닭 (없으면 빈 글)."""
    if kind == "partner":
        a, b = keep.customer_id, absorb.customer_id
        if a is not None and b is not None and a != b:
            ca, cb = db.get(Customer, a), db.get(Customer, b)
            return (f"두 파트너가 서로 다른 고객과 '같은 회사' 로 이어져 있어요: '{keep.name}' ↔ 고객 '{ca.name if ca else a}', "
                    f"'{absorb.name}' ↔ 고객 '{cb.name if cb else b}'. 어느 쪽을 남길지 짐작하지 않아요. "
                    "먼저 두 고객이 같은 회사라면 고객끼리 합치거나, 파트너 고치기 화면에서 한쪽 연결을 풀어 주세요.")
    else:
        pk, pa = same_company.partner_of(db, keep), same_company.partner_of(db, absorb)
        if pk is not None and pa is not None:
            return (f"두 고객이 서로 다른 파트너와 '같은 회사' 로 이어져 있어요: '{keep.name}' ↔ 파트너 '{pk.name}', "
                    f"'{absorb.name}' ↔ 파트너 '{pa.name}'. 어느 쪽을 남길지 짐작하지 않아요. "
                    "먼저 두 파트너가 같은 회사라면 파트너끼리 합치거나, 고객 고치기 화면에서 한쪽 연결을 풀어 주세요.")
    return ""


def _stamp(absorb, today: date) -> str:
    return f"--- {absorb.name}에서 옮김 ({today.isoformat()}) ---"


def merged_text(keep_text: str, absorb_text: str, absorb, today: date) -> str:
    """남는 쪽 글 뒤에 구분선과 사라지는 쪽 글을 붙인다. 남는 쪽이 비었으면 그대로 옮기고, 글이 같으면 붙이지 않는다."""
    k, a = (keep_text or "").strip(), (absorb_text or "").strip()
    if not a or a == k:
        return keep_text or ""
    return a if not k else f"{k}\n\n{_stamp(absorb, today)}\n{a}"


def planned_texts(kind: str, keep, absorb, today: date) -> list[tuple[str, str]]:
    """(칸, 붙는 글 요약). 업종은 남는 쪽이 비었을 때만 옮기고, 둘 다 있고 다르면 메모 끝 옮김 글에 한 줄로 적는다."""
    out = []
    for f in TEXT_FIELDS[kind]:
        a = (getattr(absorb, f) or "").strip()
        if a and a != (getattr(keep, f) or "").strip():
            out.append((FIELD_LABEL[f], a))
    if kind == "customer":
        ai, ki = (absorb.industry or "").strip(), (keep.industry or "").strip()
        if ai and not ki:
            out.append(("업종", ai + " (남는 고객의 업종이 비어 있어 옮겨요)"))
        elif ai and ai != ki:
            out.append(("업종", f"{ai} (남는 고객의 업종 '{ki}' 이 이미 있어 메모에 한 줄로 남겨요)"))
    return out


def planned_aliases(keep, absorb) -> list[str]:
    """남는 기록의 다른 이름에 새로 들어갈 이름들: 사라지는 이름 + 그 다른 이름 (이미 있거나 남는 이름과 같으면 뺀다)."""
    probe = type("P", (), {"name": keep.name, "aliases": keep.aliases or ""})()
    added = []
    for n in (absorb.name, *aliases.of(absorb)):
        if aliases.add_alias(probe, n):
            added.append(" ".join(n.split()))
    return added


def preview(db: Session, kind: str, keep, absorb, today: date | None = None) -> Preview:
    today = today or date.today()
    pv = Preview(kind=kind, keep=keep, absorb=absorb)
    over = _overlap(db, kind, keep, absorb)
    for (label, rel, n), (_l, _r, k) in zip(link_counts(db, kind, absorb), link_counts(db, kind, keep)):
        note = f"그중 {over[rel]}건은 이미 남는 쪽에도 있어 하나로 합쳐져요" if over.get(rel) else ""
        pv.counts.append((label, rel, n, note))
        pv.total_absorb += n
        pv.total_keep += k
    pv.texts = planned_texts(kind, keep, absorb, today)
    pv.new_aliases = planned_aliases(keep, absorb)
    pv.conflict = conflict_of(db, kind, keep, absorb)
    return pv


def _moved_summary(counts: list[tuple[str, str, int, str]]) -> str:
    return ", ".join(f"{label} {n}" for label, _rel, n, _note in counts if n) or "옮긴 연결 없음"


def audit_line(user: User, keep, absorb, summary: str, now: datetime) -> str:
    who = (user.name or user.username).strip()
    stamp = now.strftime("%Y-%m-%d %H:%M")
    return (f"[합치기 {stamp}] {who}: '{absorb.name}'(번호 {absorb.id}) 를 '{keep.name}'(번호 {keep.id}) 에 합침 · 옮긴 것: {summary}")


def take_backup(settings) -> str:
    """합치기 전 백업. 같은 초에 이미 백업이 있으면(`FileExistsError`) 그것으로 갈음한다. 실패하면 `MergeStopped`."""
    try:
        return str(backup.run_backup(settings))
    except FileExistsError as e:
        return str(e)
    except Exception as e:  # noqa: BLE001  (어떤 실패든 합치지 않는다)
        log.exception("합치기 전 백업 실패")
        raise MergeStopped(BACKUP_FAILED + str(e)) from e


def execute(db: Session, kind: str, keep_id: int, absorb_id: int, user: User, settings, now: datetime | None = None) -> dict:
    """백업 → 한 트랜잭션으로 합치기 → 커밋. `{"keep", "absorbed_name", "counts", "backup", "summary"}`.
    그 사이 한쪽이 없어졌으면 `LookupError`, 합칠 수 없으면 `MergeStopped` (둘 다 아무것도 바꾸지 않았다)."""
    model = KINDS[kind]
    if keep_id == absorb_id:
        raise MergeStopped("같은 기록끼리는 합칠 수 없어요.")
    now = now or datetime.now()
    today = now.date()
    first_keep, first_absorb = db.get(model, keep_id), db.get(model, absorb_id)
    if first_keep is None or first_absorb is None:
        raise LookupError(NOT_FOUND)
    if problem := conflict_of(db, kind, first_keep, first_absorb):  # 막힐 일이면 백업도 만들지 않는다 (잠금 안에서 다시 본다)
        raise MergeStopped(problem)
    backup_path = take_backup(settings)
    db.rollback()
    # 쓰기 잠금을 먼저 잡은 뒤 읽는다: 그 사이 다른 쪽이 지우거나 고쳤어도 잠금 뒤의 값으로 합친다
    db.execute(update(model).where(model.id.in_([keep_id, absorb_id])).values(id=model.id))
    keep, absorb = db.get(model, keep_id), db.get(model, absorb_id)
    if keep is None or absorb is None:
        db.rollback()
        raise LookupError(NOT_FOUND)
    db.refresh(keep)
    db.refresh(absorb)
    if problem := conflict_of(db, kind, keep, absorb):
        db.rollback()
        raise MergeStopped(problem)
    pv = preview(db, kind, keep, absorb, today)
    summary = _moved_summary(pv.counts)
    absorbed_name, absorbed_id = absorb.name, absorb.id
    db.info["change_source"], db.info["merge_into"] = "merge", f"{kind}:{keep.id}"  # 이력·연결 이력·삭제 기록에 "합치기" 로 (2026-12-02)
    try:
        _move(db, kind, keep, absorb)
        _merge_texts(kind, keep, absorb, today)
        for n in (absorb.name, *aliases.of(absorb)):
            aliases.add_alias(keep, n)
        line = audit_line(user, keep, absorb, summary, now)
        keep.memo = f"{keep.memo.rstrip()}\n\n{line}" if (keep.memo or "").strip() else line
        db.execute(delete(DuplicateDismissal).where(
            DuplicateDismissal.kind == kind, (DuplicateDismissal.low_id == absorb_id) | (DuplicateDismissal.high_id == absorb_id)))
        db.flush()
        db.delete(absorb)
        db.flush()
    except Exception:
        db.rollback()
        raise
    finally:
        db.info.pop("change_source", None)
        db.info.pop("merge_into", None)
    return {"keep": keep, "absorbed": absorb, "absorbed_id": absorbed_id, "absorbed_name": absorbed_name, "counts": pv.counts,
            "backup": backup_path, "summary": summary, "audit": line}


def log_done(user: User, kind: str, result: dict) -> None:
    keep = result["keep"]
    log.info("합치기 완료: %s '%s'(번호 %s) ← '%s'(번호 %s) · 사용자 %s · 옮긴 것: %s · 백업 %s", KIND_LABEL[kind], keep.name, keep.id,
             result["absorbed_name"], result["absorbed_id"], user.username, result["summary"], result["backup"])


def _merge_texts(kind: str, keep, absorb, today: date) -> None:
    for f in TEXT_FIELDS[kind]:
        setattr(keep, f, merged_text(getattr(keep, f), getattr(absorb, f), absorb, today))
    if kind == "customer":
        ai, ki = (absorb.industry or "").strip(), (keep.industry or "").strip()
        if ai and not ki:
            keep.industry = ai
        elif ai and ai != ki:  # 남는 쪽 업종은 그대로 두고, 사라지는 쪽 업종은 잃지 않게 메모에 적는다
            keep.memo = merged_text(keep.memo, f"업종: {ai}", absorb, today)


def _move_contracts(db: Session, kind: str, keep, absorb) -> None:
    """계약 기록의 주 상대방(R59·R60)과 3자 계약의 추가 당사자 줄(`kind`·`ref`·`name`)을 남는 기록으로 옮긴다."""
    col = Contract.partner_id if kind == "partner" else Contract.customer_id
    for c in list(db.scalars(select(Contract).where(col == absorb.id))):
        setattr(c, "partner_id" if kind == "partner" else "customer_id", keep.id)
    hit = lambda r: r.get("kind") == kind and r.get("ref") == absorb.id  # noqa: E731
    for c in list(db.scalars(select(Contract).where(Contract.extra_parties.is_not(None)))):
        rows = list(c.extra_parties or [])
        if any(hit(r) for r in rows):
            c.extra_parties = [{**r, "ref": keep.id, "name": keep.name} if hit(r) else dict(r) for r in rows]  # JSON 칸은 새 list 를 대입한다


def _move(db: Session, kind: str, keep, absorb) -> None:
    """모든 연결을 남는 기록으로 옮긴다 (관계를 거쳐 바꿔 양쪽 컬렉션과 고침 표시가 맞게). 겹치는 연결 줄은 하나로.
    옮긴 연결은 연결 이력 처리기(app/link_history.py)가 "합치기" 출처로 "사라진 쪽 풂 + 남는 쪽 이음" 을 남긴다 (2026-12-02)."""
    _move_contracts(db, kind, keep, absorb)
    for person in list(absorb.contacts):  # 담당자 (영업 D): 회사 칸만 남는 쪽으로
        if kind == "partner":
            person.partner = keep
        else:
            person.customer = keep
    if kind == "partner":
        for s in list(absorb.solutions):
            s.partner = keep
        for a in _activities_of(db, Activity.partners.any(id=absorb.id)):
            rest = [p for p in a.partners if p.id != absorb.id]
            a.partners = rest if keep in rest else [*rest, keep]
        for it in list(db.scalars(select(Initiative).where(Initiative.partners.any(id=absorb.id)))):
            rest = [p for p in it.partners if p.id != absorb.id]
            it.partners = rest if keep in rest else [*rest, keep]
        if absorb.customer_id is not None and keep.customer_id is None:
            moved = absorb.customer_id
            absorb.customer_id = None
            db.flush()  # 유일 색인: 먼저 풀고 나서 잇는다
            keep.customer_id = moved
        elif absorb.customer_id is not None:
            absorb.customer_id = None  # 같은 고객과의 연결 (둘이 같은 고객일 수는 없으나 방어)
    else:
        for p in list(absorb.projects):
            p.customer = keep
        for o in list(absorb.opportunities):
            o.customer = keep
        for d in list(db.scalars(select(DeptOpportunity).where(DeptOpportunity.customer_id == absorb.id))):
            d.customer = keep  # 본부 영업기회의 고객 연결 (R58)
        for p in list(absorb.proposals):
            p.customer = keep
        for p in list(absorb.group_proposals):
            rest = [c for c in p.group_customers if c.id != absorb.id]
            p.group_customers = rest if keep in rest else [*rest, keep]
        for a in _activities_of(db, Activity.customers.any(id=absorb.id)):
            rest = [c for c in a.customers if c.id != absorb.id]
            a.customers = rest if keep in rest else [*rest, keep]
        for need in list(db.scalars(select(CustomerNeed).where(CustomerNeed.customer_id == absorb.id))):
            need.customer = keep  # 쓴 이름(`customer_name`)은 그대로, 묶인 영업기회도 그대로 (영업기회도 같이 옮겨 같은 고객이다)
        for item in list(db.scalars(select(ReportPlanItem).where(ReportPlanItem.customer_id == absorb.id))):
            item.customer = keep  # 업무 보고 계획 항목의 고객 연결 (항목 글은 그대로)
        for it in list(db.scalars(select(Initiative).where(Initiative.customers.any(id=absorb.id)))):
            rest = [c for c in it.customers if c.id != absorb.id]
            it.customers = rest if keep in rest else [*rest, keep]
        partner = same_company.partner_of(db, absorb)
        if partner is not None:
            partner.customer = keep
    db.execute(update(IntakeFile).where(IntakeFile.target_type == kind, IntakeFile.target_id == absorb.id).values(target_id=keep.id))
    db.execute(update(AIThread).where(AIThread.target_type == kind, AIThread.target_id == absorb.id).values(target_id=keep.id))  # AI 동료 대화도 남는 쪽으로
    record_sources.merge(db, kind, keep.id, absorb.id)
    if kind in team_chat.TARGETS:
        team_chat.merge_targets(db, kind, keep.id, absorb.id)
    db.flush()
