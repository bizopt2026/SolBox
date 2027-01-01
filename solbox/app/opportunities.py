"""영업기회·BM 의 행위 조건을 한 곳에 둔다. 라우터와 템플릿은 여기 함수만 부른다 (화면 안내 글은 `ontology.OPPORTUNITY_RULES`).

- 니즈 묶기: 영업기회의 고객에 연결된 니즈만, 이미 다른 영업기회에 묶이지 않은 것만 (`bundlable_needs`, `apply_needs`). 해제는 선택을 풀면 된다.
- 단계 변경: 목록 안의 값이면 어디로든 (순서 강제 없음).
- 프로젝트로 전환: 수주(won)이고 `project_id` 가 비었을 때만 한 번 (`convert_problem`). 같은 고객의 기존 프로젝트를 이을 수도 있다 (`link_problem`).
- 지우기: 영업기회는 니즈 묶음·제안 건 연결을 비우고(프로젝트는 그대로), BM 은 따르는 프로젝트·영업기회가 있으면 막는다.

여기 함수는 커밋하지 않는다 (호출자가 커밋하고, 커밋 뒤에 `dependents` 로 지식 사본을 다시 쓴다)."""
from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

from sqlalchemy import func, select, true, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import candidates, needs as needs_lib, ontology, visibility
from app.ai.tasks import aliases_of, normalize_name
from app.korean import josa
from app.models import BM, Activity, Customer, CustomerNeed, Opportunity, OpportunityFieldChange, OpportunityStageChange, Project, Proposal, TextChange, User
from app.ui import FieldError

L_OPP, L_BM, L_PROJECT, L_NEED = (ontology.label("opportunity"), ontology.label("bm"), ontology.label("project"), ontology.term("customer_need"))

NAME_REQUIRED = FieldError("이름을 적어 주세요.", "name")
CUSTOMER_REQUIRED = FieldError("고객을 선택해 주세요.", "customer_id")
BAD_STAGE = FieldError("알 수 없는 단계예요.", "stage")
BAD_BM = FieldError(f"존재하지 않는 {L_BM}입니다.", "bm_id")
NEED_NOT_BUNDLABLE = f"묶을 수 없는 {josa(L_NEED, '이/가')} 있어요. 이 고객에 연결된 {L_NEED} 중 다른 {L_OPP}에 묶이지 않은 것만 고를 수 있어요."
CHANGE_HAS_NEEDS = f"묶은 {josa(L_NEED, '이/가')} 있으면 고객을 바꿀 수 없어요. {L_NEED} 선택을 먼저 풀어 주세요."
CHANGE_HAS_LINKS = f"{josa(L_PROJECT, '이나/나')} 제안이 이어진 {josa(L_OPP, '은/는')} 고객을 바꿀 수 없어요."
NOT_WON = f"{josa(L_PROJECT, '은/는')} 수주 단계에서만 만들 수 있어요."
NO_PROJECT = f"존재하지 않는 {L_PROJECT}입니다."
PROJECT_OTHER_CUSTOMER = f"선택한 고객의 {josa(L_PROJECT, '이/가')} 아니에요."
PROJECT_TAKEN = f"이미 다른 {josa(L_OPP, '와/과')} 이어진 {L_PROJECT}입니다."
PROJECT_HAS_OPPORTUNITY = f"이 {josa(L_PROJECT, '은/는')} {josa(L_OPP, '와/과')} 이어져 있어 고객을 바꿀 수 없어요."
HAS_OPPORTUNITIES = f"{josa(L_OPP, '이/가')} 있는 고객은 지울 수 없어요. {josa(L_OPP, '을/를')} 먼저 지워 주세요."
BM_IN_USE = f"이 {josa(L_BM, '을/를')} 따르는 {josa(L_PROJECT, '이나/나')} {josa(L_OPP, '이/가')} 있어 지울 수 없어요. {L_PROJECT}·{L_OPP}의 {josa(L_BM, '을/를')} 먼저 바꾸거나 비워 주세요."
BM_IN_USE_PROPOSAL = f"이 {josa(L_BM, '을/를')} 신규 사업으로 삼은 여러 고객 제안이 있어 지울 수 없어요. 제안에서 {josa(L_BM, '을/를')} 먼저 바꾸거나 비워 주세요."
OPPORTUNITY_MISMATCH = f"선택한 고객의 {josa(L_OPP, '이/가')} 아니에요."
NO_OPPORTUNITY = f"존재하지 않는 {L_OPP}입니다."


def parse_id(raw) -> int | None:
    raw = str(raw if raw is not None else "").strip()
    return int(raw) if raw.isascii() and raw.isdecimal() and len(raw) <= 18 else None


def parse_ids(raw: Iterable) -> list[int] | None:
    """체크 상자로 온 번호들(중복 없이, 순서 유지). 숫자가 아닌 값이 있으면 None."""
    ids: list[int] = []
    for r in raw:
        n = parse_id(r)
        if n is None:
            return None
        if n not in ids:
            ids.append(n)
    return ids


# ---- 니즈 묶기 ----

# 니즈 차례: 나온 활동 기록의 날짜(없으면 니즈를 만든 날) → 활동 기록 → 활동 안의 순서
_NEED_ORDER = (func.coalesce(Activity.date, func.date(CustomerNeed.created_at)), Activity.id, CustomerNeed.position, CustomerNeed.id)


def bundlable_needs(db: Session, customer_id: int | None, opp: Opportunity | None = None) -> list[CustomerNeed]:
    """`customer_id` 고객에 연결된 니즈 중 어느 영업기회에도 묶이지 않은 것 (`opp` 가 있으면 그 영업기회에 이미 묶인 것도). 오래된 활동 기록부터."""
    if customer_id is None:
        return []
    free = CustomerNeed.opportunity_id.is_(None)
    if opp is not None and opp.id is not None:
        free = free | (CustomerNeed.opportunity_id == opp.id)
    stmt = (select(CustomerNeed).outerjoin(Activity, CustomerNeed.activity_id == Activity.id)  # 직접 추가한 니즈(활동 기록 없음)도 (2026-11-27)
            .where(CustomerNeed.customer_id == customer_id, free).order_by(*_NEED_ORDER))
    return list(db.scalars(stmt))


def needs_of(db: Session, opp: Opportunity) -> list[CustomerNeed]:
    stmt = (select(CustomerNeed).outerjoin(Activity, CustomerNeed.activity_id == Activity.id).where(CustomerNeed.opportunity_id == opp.id)
            .order_by(*_NEED_ORDER))
    return list(db.scalars(stmt))


def need_label(need: CustomerNeed, limit: int = 60) -> str:
    """체크 상자에 보일 니즈 한 줄: 내용과 출처 활동 기록."""
    content = " ".join(need.content.split())
    a = need.activity
    if a is None:
        return f"{content[:limit]}{'…' if len(content) > limit else ''} ({needs_lib.source_label(need)})"
    when = f"{a.date.isoformat()} " if a.date else ""
    return f"{content[:limit]}{'…' if len(content) > limit else ''} ({when}{a.title or '제목 없음'})"


def apply_needs(db: Session, opp: Opportunity, raw_ids: Iterable) -> str | None:
    """영업기회에 묶을 니즈를 `raw_ids` 로 맞춘다: 체크한 것은 묶고, 이 영업기회에 묶여 있던 것 중 빠진 것은 푼다.
    묶을 수 없는 니즈(다른 고객의 것, 다른 영업기회에 묶인 것, 없는 번호)가 하나라도 있으면 아무것도 바꾸지 않고 오류 문구를 돌려준다.
    `opp` 는 번호가 있어야 한다 (flush 된 뒤)."""
    wanted = parse_ids(raw_ids)
    allowed = {n.id: n for n in bundlable_needs(db, opp.customer_id, opp)}
    if wanted is None or any(i not in allowed for i in wanted):
        return NEED_NOT_BUNDLABLE
    for need in allowed.values():
        if need.id in wanted and need.opportunity_id != opp.id:
            needs_lib.mark_bound(need)  # 새 니즈 → 검토 중 (2026-11-27)
        need.opportunity_id = opp.id if need.id in wanted else None
    # 불변식: 영업기회에 묶인 니즈는 모두 영업기회와 같은 고객이다. 고객이 어긋나 남은 니즈(이 영업기회를 가리키지만 고른 집합에 없는 것)도 푼다.
    # ORM 으로 푼다: 니즈의 칸 이력(영업기회)과 고친 표시가 남게 (2026-12-02, 코어 UPDATE 는 flush 처리기를 거치지 않는다)
    for stray in db.scalars(select(CustomerNeed).where(CustomerNeed.opportunity_id == opp.id, CustomerNeed.id.not_in(wanted) if wanted else true())):
        stray.opportunity_id = None
    return None


def retarget_need_customer(need: CustomerNeed, new_customer_id: int | None) -> None:
    """니즈의 고객 연결을 `new_customer_id` 로 바꾼다. 고객이 달라지면(다른 고객이거나 연결이 없어지면) 묶여 있던 영업기회에서 푼다:
    묶인 니즈는 영업기회와 같은 고객이어야 한다는 불변식. 호출자가 커밋하고 그 영업기회의 사본을 다시 쓴다."""
    if need.customer_id != new_customer_id:
        need.opportunity_id = None
    need.customer_id = new_customer_id


def unlinked_same_name_needs(db: Session, customer: Customer | None) -> list[CustomerNeed]:
    """고객 기록에 연결되지 않았지만 쓴 이름이 이 고객과 같은 니즈 (안내만 한다. 묶을 수는 없다)."""
    if customer is None:
        return []
    keys = {normalize_name(x, True) for x in (customer.name, *aliases_of(customer))} - {""}  # 이름과 다른 이름 (베타 AE), 회사 표지 무시
    if not keys:
        return []
    return [n for n in db.scalars(select(CustomerNeed).where(CustomerNeed.customer_id.is_(None), CustomerNeed.customer_name != ""))
            if normalize_name(n.customer_name, True) in keys]


def customer_change_problem(db: Session, opp: Opportunity, new_customer_id: int) -> str | None:
    """고객을 바꿀 수 있는지: 묶은 니즈가 있으면 (폼이 어떤 니즈를 보냈든) 바꿀 수 없고, 프로젝트·제안 건이 이어져 있어도 바꿀 수 없다.
    니즈 선택을 먼저 풀어 저장한 뒤에 바꾼다. 이 잠금이 "묶인 니즈는 영업기회와 같은 고객" 불변식을 지킨다."""
    if new_customer_id == opp.customer_id:
        return None
    if needs_of(db, opp):
        return CHANGE_HAS_NEEDS
    if opp.project_id is not None or db.scalar(select(func.count()).select_from(Proposal).where(Proposal.opportunity_id == opp.id)):
        return CHANGE_HAS_LINKS
    return None


# ---- 담당자 (영업 D) ----

def contact_choices(db: Session, customer_id: int | None) -> list:
    """영업기회 폼의 담당자 고르기: 그 고객의 담당자 (이름 · 직함 · 역할)."""
    from types import SimpleNamespace

    from app.models import Contact

    if customer_id is None:
        return []
    rows = db.scalars(select(Contact).where(Contact.customer_id == customer_id).order_by(Contact.id))
    return [SimpleNamespace(id=c.id, name=" · ".join(x for x in (c.name, c.title, ontology.CONTACT_ROLES.get(c.role, "")) if x)) for c in rows]


def apply_contacts(db: Session, opp: Opportunity, contact_ids) -> None:
    """고른 담당자를 잇는다. 같은 고객의 담당자만 (다른 고객의 번호는 조용히 무시한다)."""
    from app.idparse import parse_id
    from app.models import Contact

    ids = {n for i in contact_ids if (n := parse_id(i)) is not None}
    opp.contacts = list(db.scalars(select(Contact).where(Contact.id.in_(ids), Contact.customer_id == opp.customer_id).order_by(Contact.id))) if ids else []


def drop_foreign_contacts(opp: Opportunity) -> None:
    """고객이 바뀐 영업기회에서 다른 고객의 담당자 연결을 푼다 (담당자 칸이 없는 옛 폼·API 저장)."""
    keep = [c for c in opp.contacts if c.customer_id == opp.customer_id]
    if len(keep) != len(opp.contacts):
        opp.contacts = keep


def contacts_text(opp: Opportunity) -> str:
    """"김부장(의사결정자) · 이대리(실무자)" (상세·AI 분석 프롬프트). 전화·이메일은 넣지 않는다."""
    return " · ".join(c.name + (f"({ontology.CONTACT_ROLES[c.role]})" if c.role in ontology.CONTACT_ROLES else "") for c in opp.contacts)


# ---- 단계, 전환 ----

def stage_problem(stage: str) -> str | None:
    return None if stage in ontology.OPPORTUNITY_STAGES else BAD_STAGE


def convert_problem(opp: Opportunity) -> str | None:
    """프로젝트로 전환(만들기·잇기)할 수 없는 이유. 수주 단계이고 아직 프로젝트가 없을 때만 할 수 있다."""
    if opp.project_id is not None:
        return f"이미 {josa(L_PROJECT, '이/가')} 있어요."
    if opp.stage != ontology.OPPORTUNITY_STAGE_WON:
        return NOT_WON
    return None


def can_convert(opp: Opportunity) -> bool:
    return convert_problem(opp) is None


def linkable_projects(db: Session, opp: Opportunity) -> list[Project]:
    """이을 수 있는 기존 프로젝트: 같은 고객의 것 중 다른 영업기회와 이어지지 않은 것."""
    taken = select(Opportunity.project_id).where(Opportunity.project_id.is_not(None), Opportunity.id != opp.id)
    return list(db.scalars(select(Project).where(Project.customer_id == opp.customer_id, Project.id.not_in(taken))
                           .order_by(Project.name, Project.id)))


def link_problem(db: Session, opp: Opportunity, project: Project | None) -> str | None:
    if project is None:
        return NO_PROJECT
    if project.customer_id != opp.customer_id:
        return PROJECT_OTHER_CUSTOMER
    if project.id not in {p.id for p in linkable_projects(db, opp)}:
        return PROJECT_TAKEN
    return None


def claim_project(db: Session, opp: Opportunity, project_id: int) -> bool:
    """`UPDATE … WHERE project_id IS NULL` 로 이 영업기회의 프로젝트 자리를 차지한다 (한 번만 전환하는 규칙이 동시 요청에도 지켜지게).
    차지했으면 True, 그 사이 다른 요청이 먼저 이었으면 False. 같은 프로젝트를 다른 영업기회가 먼저 이었으면 유일 색인이 `IntegrityError` 를 낸다
    (호출자가 `PROJECT_TAKEN` 으로 보여 준다)."""
    claimed = db.execute(update(Opportunity).where(Opportunity.id == opp.id, Opportunity.project_id.is_(None)).values(project_id=project_id))
    if claimed.rowcount == 1:
        # 이 영업기회의 제안 건 중 프로젝트가 아직 없고 같은 고객인 것은 이 프로젝트를 발판으로 잇는다 (이미 프로젝트가 있는 제안 건은 건드리지 않는다)
        project = db.get(Project, project_id)
        if project is not None:
            db.execute(update(Proposal).where(Proposal.opportunity_id == opp.id, Proposal.project_id.is_(None), Proposal.customer_id == project.customer_id)
                       .values(project_id=project_id))
        db.refresh(opp)
        return True
    return False


def convert_create(db: Session, opp: Opportunity, name: str, user: User) -> Project | None:
    """같은 고객의 새 프로젝트를 만들어(BM 을 물려받는다) 잇는다. 조건은 호출자가 `convert_problem` 으로 확인한다.
    그 사이 다른 요청이 먼저 이었으면 (자리를 차지하지 못하면) 만든 프로젝트를 되돌리고 None 을 돌려준다 (호출자는 `db.rollback()` 된 상태에서 있던 프로젝트로 보낸다)."""
    project = Project(name=name.strip(), customer_id=opp.customer_id, bm_id=opp.bm_id, created_by_id=user.id)
    db.add(project)
    db.flush()
    if not claim_project(db, opp, project.id):
        db.rollback()
        return None
    return project


def link_project(db: Session, opp: Opportunity, project: Project) -> str | None:
    """기존 프로젝트를 잇는다. 이미 이어졌거나(다른 요청이 먼저) 그 프로젝트가 다른 영업기회와 이어졌으면 오류 문구를 돌려주고 되돌린다."""
    try:
        if not claim_project(db, opp, project.id):
            db.rollback()
            return f"이미 {josa(L_PROJECT, '이/가')} 있어요."
    except IntegrityError:
        db.rollback()
        return PROJECT_TAKEN
    return None


# ---- 지우기 ----

def release_opportunity(db: Session, opp: Opportunity) -> None:
    """영업기회를 지우기 전 정리: 묶인 니즈와 제안 건의 연결을 비운다 (프로젝트는 지우지 않는다). 연결 표 행은 지울 때 함께 사라진다."""
    for need in db.scalars(select(CustomerNeed).where(CustomerNeed.opportunity_id == opp.id)):  # ORM: 니즈 칸 이력에 "영업기회 풀림"이 남게 (2026-12-02)
        need.opportunity_id = None
    db.execute(update(Proposal).where(Proposal.opportunity_id == opp.id).values(opportunity_id=None))


def release_project(db: Session, project: Project) -> list[Opportunity]:
    """프로젝트를 지우기 전: 그 프로젝트와 이어진 영업기회의 연결을 비운다. 사본을 다시 쓸 영업기회를 돌려준다."""
    opps = list(db.scalars(select(Opportunity).where(Opportunity.project_id == project.id)))
    for o in opps:
        o.project_id = None
    return opps


def project_customer_problem(db: Session, project: Project, new_customer_id: int) -> str | None:
    """프로젝트의 고객을 바꿀 수 있는지: 영업기회와 이어져 있으면 바꿀 수 없다 (같은 고객 규칙)."""
    if new_customer_id != project.customer_id and db.scalar(select(func.count()).select_from(Opportunity).where(Opportunity.project_id == project.id)):
        return PROJECT_HAS_OPPORTUNITY
    return None


def bm_delete_problem(db: Session, bm: BM) -> str | None:
    """BM 을 따르는 프로젝트나 영업기회가 있으면 삭제할 수 없다. 지워도 다른 것은 지우지 않는다.
    여러 고객 제안 건이 신규 사업으로 삼은 BM 도 같다 (베타 W: 그 연결은 외래 키 제약이 없는 옛 DB 도 있어, 몰래 비우지 않고 막는다)."""
    follows = db.scalar(select(func.count()).select_from(Project).where(Project.bm_id == bm.id)) \
        or db.scalar(select(func.count()).select_from(Opportunity).where(Opportunity.bm_id == bm.id))
    if follows:
        return BM_IN_USE
    from app.models import Proposal

    return BM_IN_USE_PROPOSAL if db.scalar(select(func.count()).select_from(Proposal).where(Proposal.bm_id == bm.id)) else None


# ---- 목록·집계 ----

def open_count(db: Session) -> int:
    """진행 중인 영업기회 수 (발굴·제안 중·협상)."""
    return db.scalar(select(func.count()).select_from(Opportunity).where(Opportunity.stage.in_(ontology.OPPORTUNITY_OPEN_STAGES))) or 0


def opportunities_of_customer(db: Session, customer_id: int | None) -> list[Opportunity]:
    stmt = select(Opportunity).order_by(Opportunity.updated_at.desc(), Opportunity.id.desc())
    if customer_id is not None:
        stmt = stmt.where(Opportunity.customer_id == customer_id)
    return list(db.scalars(stmt))


def opportunity_of_project(db: Session, project: Project) -> Opportunity | None:
    return db.scalar(select(Opportunity).where(Opportunity.project_id == project.id))


# ---- 지식 사본: 이 대상이 바뀌면 사본을 다시 써야 하는 다른 대상 ----

def _unique(objs: Iterable) -> list:
    seen, out = set(), []
    for o in objs:
        if o is not None and (type(o), o.id) not in seen:
            seen.add((type(o), o.id))
            out.append(o)
    return out


def dependents(db: Session, obj) -> list:
    """`obj`(영업기회·BM)의 사본이 적히거나 `obj` 를 적는 다른 대상: 고객·BM·프로젝트·솔루션·활동 기록(니즈 출처 포함)·따르는 프로젝트·영업기회·과제(R55)."""
    if isinstance(obj, Opportunity):
        need_activities = [n.activity for n in needs_of(db, obj)]
        return _unique([obj.customer, obj.bm, obj.project, *obj.solutions, *obj.activities, *need_activities])
    if isinstance(obj, BM):
        return _unique([*obj.solutions, *obj.projects, *obj.opportunities, *obj.initiatives])
    return []


# ---- 영업 A 단계: 담당 한 번 채우기 ----

OWNER_BACKFILL_KEY = "opportunity_owner_backfill"


def backfill_owners_once(engine) -> int:
    """시작할 때 한 번만: 담당이 빈 옛 영업기회의 담당을 만든 사람으로 채운다. 표시(app_settings)가 있으면 아무것도 하지 않는다
    (사용자가 나중에 비운 담당을 다시 채우지 않게). 채운 건수를 돌려준다. 필드 이력은 남기지 않는다 (시작 때 옮기기)."""
    from app.models import AppSetting

    with Session(engine) as db:
        if db.get(AppSetting, OWNER_BACKFILL_KEY) is not None:
            return 0
        n = db.execute(update(Opportunity).where(Opportunity.owner_user_id.is_(None), Opportunity.created_by_id.is_not(None))
                       .values(owner_user_id=Opportunity.created_by_id, updated_at=Opportunity.updated_at)  # 고친 시각은 그대로 (onupdate 가 올리지 않게)
                       .execution_options(synchronize_session=False)).rowcount
        db.add(AppSetting(key=OWNER_BACKFILL_KEY, value={"filled": n}))
        db.commit()
        return n


# ---- 영업 A 단계: 진행 칸 (금액·예상 수주일·담당·다음 할 일) ----

BAD_DATE = "날짜는 2026-12-20 처럼 적어 주세요."
BAD_OWNER = FieldError("담당은 사용 중인 계정 중에서 골라 주세요.", "owner_user_id")
# 날짜만 있고 할 일 글이 없으면 홈 "오늘 할 일"에서 빠지고 멈춘 사유가 모순됐다 (홈 비평 2026-12-04 F1)
STEP_TEXT_REQUIRED = FieldError("다음 할 일 날짜를 정했으면 무엇을 할지도 적어 주세요.", "next_step")
PROGRESS_FIELDS = ("amount", "expected_close", "owner_user_id", "next_step", "next_step_due")


def _parse_date(raw: str, field_name: str):
    from datetime import date

    raw = (raw or "").strip()
    if not raw:
        return None, None
    try:
        return date.fromisoformat(raw), None
    except ValueError:
        return None, FieldError(BAD_DATE, field_name)


def parse_progress(db: Session, amount: str, expected_close: str, owner_user_id: str, next_step: str, next_step_due: str,
                   current_owner_id: int | None = None) -> tuple[dict, str | None]:
    """폼의 진행 칸을 모델 값으로. 오류면 (지금까지 읽은 값, 오류 글). 담당은 사용 중인 계정만 새로 고를 수 있고,
    지금 담당(`current_owner_id`)은 사용 중지여도 그대로 둘 수 있다 (저장 때 조용히 바뀌어 이력이 생기지 않게)."""
    from app import money

    values: dict = {"next_step": " ".join((next_step or "").split())}
    try:
        values["amount"] = money.parse_amount(amount)
    except ValueError as e:
        return values, FieldError(str(e), "amount")
    for name, raw in (("expected_close", expected_close), ("next_step_due", next_step_due)):
        values[name], problem = _parse_date(raw, name)
        if problem:
            return values, problem
    if values["next_step_due"] is not None and not values["next_step"]:
        return values, STEP_TEXT_REQUIRED
    raw = (owner_user_id or "").strip()
    if not raw:
        values["owner_user_id"] = None
    else:
        uid = parse_id(raw)
        owner = db.get(User, uid) if uid is not None else None
        if owner is None or (not owner.is_active and owner.id != current_owner_id):
            return values, BAD_OWNER
        values["owner_user_id"] = owner.id
    return values, None


def progress_form(opp: Opportunity | None, default_owner_id: int | None = None) -> dict:
    """폼에 채울 진행 칸 글 (새로 만들 때는 담당만 기본값)."""
    from app import money

    if opp is None:
        return {"amount": "", "expected_close": "", "owner_user_id": default_owner_id or "", "next_step": "", "next_step_due": ""}
    return {"amount": money.edit_text(opp.amount), "expected_close": opp.expected_close.isoformat() if opp.expected_close else "",
            "owner_user_id": opp.owner_user_id or "", "next_step": opp.next_step or "",
            "next_step_due": opp.next_step_due.isoformat() if opp.next_step_due else ""}


# ---- '27 목표: 수주 확정 (품의 결재) ----
# 수주 확정 = 수주 품의 결재 (2026-12-15 결정). 목표 집계는 app/goals.py 가 이 칸만 읽는다
WIN_FIELDS = ("won_approved_on", "won_amount", "won_approval_ref", "joint_win", "joint_with")
WIN_SMALL_FIELDS = ("won_approved_on", "won_amount", "joint_win", "joint_with")  # 수주로 바꾸는 화면과 상세의 띠가 받는 칸 (품의 근거는 수정 화면에서)
WIN_DATE_REQUIRED = FieldError("수주 금액이나 품의 근거를 적었으면 결재일도 적어 주세요.", "won_approved_on")
JOINT_CHECK_REQUIRED = FieldError("함께 수주한 곳을 적었으면 공동 수주에도 체크해 주세요.", "joint_win")
WIN_REF_MAX = 200


def parse_win(won_approved_on: str, won_amount: str, won_approval_ref: str, joint_win: bool, joint_with: str, waits: bool = False, kept: int | None = None) -> tuple[dict, str | None]:
    """수주 확정 칸을 모델 값으로. 오류면 (지금까지 읽은 값, 오류 글). 결재일 없이 금액·근거만 적으면 집계에서 빠지므로 막는다.
    수주한 건(`waits`)은 금액을 먼저 적어 둘 수 있다: 결재일이 비었다고 "수주 마무리" 와 목표 진척이 알려 준다. 이미 적힌 금액(`kept`)을 그대로 두는 것도 막지 않는다."""
    from app import money

    values: dict = {"won_approval_ref": " ".join((won_approval_ref or "").split())[:WIN_REF_MAX],
                    "joint_win": bool(joint_win), "joint_with": " ".join((joint_with or "").split())[:WIN_REF_MAX]}
    values["won_approved_on"], problem = _parse_date(won_approved_on, "won_approved_on")
    if problem:
        return values, problem
    try:
        values["won_amount"] = money.parse_amount(won_amount)
    except ValueError as e:
        return values, FieldError(str(e), "won_amount")
    if values["won_approved_on"] is None and ((values["won_amount"] not in (None, kept) and not waits) or values["won_approval_ref"]):
        return values, WIN_DATE_REQUIRED
    if values["joint_with"] and not values["joint_win"]:
        return values, JOINT_CHECK_REQUIRED
    return values, None


NEXT_STEP_REQUIRED = FieldError("다음에 할 일을 적어 주세요.", "next_step")
WIN_DATE_ONLY_REQUIRED = FieldError("결재일을 적어 주세요.", "won_approved_on")


NEW_DUE_REQUIRED = FieldError("새 날짜를 적어 주세요.", "next_step_due")


def parse_next_step(next_step: str, next_step_due: str, may_clear: bool = False, need_due: bool = False) -> tuple[dict, str | None]:
    """띠의 두 칸(할 일, 날짜). 할 일은 꼭 적는다. `may_clear`("끝내고 다음 할 일 적기" 폼)면 비운 채 저장할 수 있고 날짜도 함께 비운다 (날짜만 남지 않게).
    `need_due`("날짜 바꾸기" 폼)면 날짜가 비었을 때 저장하지 않고 다시 묻는다."""
    values: dict = {"next_step": " ".join((next_step or "").split())}
    if not values["next_step"] and may_clear:
        return {"next_step": "", "next_step_due": None}, None
    if not values["next_step"]:
        return values, NEXT_STEP_REQUIRED
    if need_due and not (next_step_due or "").strip():
        return values, NEW_DUE_REQUIRED
    values["next_step_due"], problem = _parse_date(next_step_due, "next_step_due")
    return values, problem


def parse_win_date(opp: Opportunity, won_approved_on: str, won_amount: str, joint_win: bool | None = None, joint_with: str = "", closing: bool = False) -> tuple[dict, str | None]:
    """작은 폼의 수주 확정 칸(품의 결재일, 확정 금액, 공동 수주). 품의 근거는 건드리지 않고, 공동 수주는 그 칸이 있는 폼이 보냈을 때(`joint_win` 이 None 이 아님)만 바꾼다.
    결재일이 비었으면: 적힌 결재일을 지우지 않는다. 금액이 비었거나 채워 둔 예상 금액 그대로면 확정 금액으로 저장하지 않고, 고쳐 쓴 금액은 결재일 없이도 저장한다.
    바꿀 것이 하나도 없으면 결재일을 묻는다 (`closing` = 수주로 바꾸는 화면: 두 칸 모두 비워 둘 수 있다)."""
    dated, typed = bool((won_approved_on or "").strip()), (won_amount or "").strip()
    joint = bool(opp.joint_win) if joint_win is None else bool(joint_win)
    # 체크를 풀면 함께한 곳도 비운다 (그 칸은 체크했을 때만 보인다)
    partner = (opp.joint_with or "") if joint_win is None else (joint_with if joint else "")
    untouched = not dated and typed in ("", won_amount_first(opp)["text"])
    if not dated and opp.won_approved_on is not None and not (closing and untouched):
        return {}, WIN_DATE_ONLY_REQUIRED
    values, problem = parse_win(won_approved_on, "" if untouched else won_amount, (opp.won_approval_ref or "") if dated else "", joint, partner, waits=True)
    if problem:
        return values, problem
    keep = [f for f in WIN_SMALL_FIELDS if not (f == "won_approved_on" and not dated) and not (f == "won_amount" and untouched) and not (f.startswith("joint") and joint_win is None)]
    values = {f: values[f] for f in keep}
    if not dated and not closing and all(values[f] == (getattr(opp, f) or type(values[f])()) for f in values):
        return {}, WIN_DATE_ONLY_REQUIRED
    return values, None


WIN_AMOUNT_REQUIRED = FieldError("수주 금액을 적어 주세요.", "won_amount")


def parse_win_amount(won_amount: str) -> tuple[dict, str | None]:
    """띠의 "금액 고치기"·"금액 적기": 확정 금액 한 칸만."""
    from app import money

    try:
        value = money.parse_amount(won_amount)
    except ValueError as e:
        return {}, FieldError(str(e), "won_amount")
    return ({"won_amount": value}, None) if value is not None else ({}, WIN_AMOUNT_REQUIRED)


def win_notice(opp: Opportunity, before: dict, today, head: str = "", guess: bool = False) -> str:
    """수주 확정 칸을 저장한 뒤의 알림 코드 (`notices` 의 `opp_win.…`). `before` = 저장하기 전의 값, `head` = 수주로 바꾼 화면이면 "won"·"project".
    올해가 아닌 결재일은 어느 해 실적인지, 채워 둔 예상 금액을 그대로 저장했으면(`guess`) 그 사실을 함께 말한다. 더 말할 것이 없으면 짧은 코드 그대로."""
    changed = [f for f in WIN_SMALL_FIELDS if before.get(f) != getattr(opp, f)]
    year = opp.won_approved_on.year if opp.won_approved_on else None
    if head and (year is None or year == today.year or "won_approved_on" not in changed) and not guess:
        return "won_converted" if head == "project" else f"opportunity_stage.{opp.stage}"
    if not head:
        head = "date" if "won_approved_on" in changed or not changed else "amount" if "won_amount" in changed else "partner" if "joint_win" not in changed else "joint" if opp.joint_win else "alone"
        if head == "date" and year == today.year and not guess:
            return "opp_win_saved"
    return "opp_win." + "-".join([head, str(year) if year and year != today.year else "now" if year else "wait", *(["guess"] if guess else [])])


def is_guess(opp: Opportunity, won_amount: str) -> bool:
    """쓴 확정 금액이 앱이 채워 둔 예상 금액 그대로인가 (저장하기 전에 묻는다)."""
    first = won_amount_first(opp)
    return first["guess"] and (won_amount or "").strip() == first["text"]


WON_GUESS = "지금은 예상 금액이에요. 결재된 금액으로 고쳐 주세요."
WON_GUESS_WAITS = "결재일을 적으면 이 금액도 함께 저장해요."  # 결재일이 비어 있으면 채워 둔 예상 금액은 저장하지 않는다 (`parse_win_date`): 그 칸 바로 아래에서 말한다


def won_amount_first(opp: Opportunity) -> dict:
    """확정 금액 칸의 처음 글: 적어 둔 확정 금액, 없으면 예상 금액 (`guess` 면 화면이 `WON_GUESS` 로 밝힌다)."""
    from app import money

    guess = opp.won_amount is None and opp.amount is not None
    return {"text": money.edit_text(opp.amount if guess else opp.won_amount), "guess": guess}


def win_form(opp: Opportunity | None) -> dict:
    """폼에 채울 수주 확정 칸 글."""
    from app import money

    if opp is None:
        return {"won_approved_on": "", "won_amount": "", "won_approval_ref": "", "joint_win": False, "joint_with": ""}
    return {"won_approved_on": opp.won_approved_on.isoformat() if opp.won_approved_on else "", "won_amount": money.edit_text(opp.won_amount),
            "won_approval_ref": opp.won_approval_ref or "", "joint_win": bool(opp.joint_win), "joint_with": opp.joint_with or ""}


def win_missing(opp: Opportunity) -> bool:
    """수주 단계인데 품의 결재일이 없다: '27 목표 수주 실적에 잡히지 않는다 (상세에서 알린다)."""
    return opp.stage == "won" and opp.won_approved_on is None


# ---- 영업 A 단계: 수주·실패 사유 ----

REASON_REQUIRED = FieldError("까닭을 골라 주세요.", "reason")
NOT_CLOSING = "수주나 실패로 바꿀 때만 까닭을 받아요."
NOTE_MAX = 500


def needs_reason(stage: str) -> bool:
    """이 단계로 바꾸려면 사유 화면을 거쳐야 하는지 (수주·실패)."""
    return stage in ontology.OPPORTUNITY_CLOSED_STAGES


def close_problem(stage: str, reason: str) -> str | None:
    if not needs_reason(stage):
        return NOT_CLOSING
    if reason not in ontology.close_reasons(stage):
        return REASON_REQUIRED
    return None


def apply_stage(opp: Opportunity, stage: str, reason: str = "", note: str = "") -> None:
    """단계를 바꾼다. 수주·실패면 사유·메모를 함께 두고, 그 밖의 단계로 가면 사유·메모를 비운다 (이력에는 남는다)."""
    opp.stage = stage
    if needs_reason(stage):
        opp.close_reason = reason
        opp.close_note = (note or "").strip()[:NOTE_MAX]
    else:
        opp.close_reason = ""
        opp.close_note = ""


def undo_from(db: Session, opp: Opportunity, prev: str, user_id) -> int | None:
    """알림 옆 "되돌리기"를 낼 수 있으면 그 단계 변경의 이력 번호, 아니면 None: 마지막 단계 변경이 내가 `prev` 에서 지금 단계로 옮긴 것일 때만.
    화면은 이 번호를 `change` 로 보내고, 저장은 그 번호가 아직 마지막인지 다시 본다 (단계 이름이 같아도 그 사이 다시 바뀐 것이면 멈춘다)."""
    last = db.scalar(select(OpportunityStageChange).where(OpportunityStageChange.opportunity_id == opp.id).order_by(OpportunityStageChange.id.desc()).limit(1))
    return last.id if last is not None and user_id is not None and (last.from_stage, last.to_stage, last.changed_by_id) == (prev, opp.stage, user_id) else None


def edited_since_stage(db: Session, opp: Opportunity) -> bool:
    """마지막으로 단계를 바꾼 뒤에 까닭·메모나 수주 확정 칸(결재일·금액·공동 수주)의 값이 달라졌나 (고쳤다가 도로 돌려놓았으면 아니다).
    단계를 되돌리면 이 글은 지워지거나 옛 값으로 바뀌므로, 그 뒤에 누가 고쳤으면 되돌리지 않는다 (2027-01-01)."""
    from app import history

    last = db.scalar(select(OpportunityStageChange.changed_at).where(OpportunityStageChange.opportunity_id == opp.id).order_by(OpportunityStageChange.id.desc()).limit(1))
    if last is None:
        return False
    fields = db.scalars(select(OpportunityFieldChange).where(OpportunityFieldChange.opportunity_id == opp.id, OpportunityFieldChange.field.in_(("close_reason", *WIN_SMALL_FIELDS)), OpportunityFieldChange.changed_at > last)).all()
    notes = db.scalars(select(TextChange).where(TextChange.target_type == "opportunity", TextChange.target_id == opp.id, TextChange.field == "close_note", TextChange.changed_at > last)).all()
    return history.differs(fields) or history.differs(notes)


def just_left(db: Session, opp: Opportunity, stage: str, user_id, any_time: bool = False) -> tuple[str, str] | None:
    """방금 내가 `stage`(수주·실패)에서 옮긴 건이면 그때의 (사유, 메모), 아니면 None. 되돌리기가 사유 화면을 다시 거치지 않고 옛 글을 살린다.
    단계를 옮긴 그 저장에서 비워지거나 바뀐 값을 칸 이력과 글 이력의 옛 값으로 읽는다. 바뀐 줄이 없으면 그때도 지금 값이었다.
    `any_time` 은 시간을 보지 않는다 (여러 건을 한꺼번에 바꾼 것의 되돌리기: 건마다 사유를 다시 물을 수 없다)."""
    from app import history

    last = db.scalar(select(OpportunityStageChange).where(OpportunityStageChange.opportunity_id == opp.id).order_by(OpportunityStageChange.id.desc()).limit(1))
    if last is None or not needs_reason(stage) or (last.from_stage, last.to_stage) != (stage, opp.stage) or last.changed_by_id != user_id:
        return None
    if not any_time and datetime.now() - last.changed_at > timedelta(minutes=history.UNDO_WINDOW_MINUTES):
        return None
    reason = db.scalar(select(OpportunityFieldChange.old_value).where(
        OpportunityFieldChange.opportunity_id == opp.id, OpportunityFieldChange.field == "close_reason", OpportunityFieldChange.changed_at == last.changed_at))
    note = db.scalar(select(TextChange.old_value).where(
        TextChange.target_type == "opportunity", TextChange.target_id == opp.id, TextChange.field == "close_note", TextChange.changed_at == last.changed_at))
    return (opp.close_reason or "") if reason is None else reason, (opp.close_note or "") if note is None else note


# ---- 목록에서 여러 건의 단계를 한꺼번에 바꾼 것과 되돌리기 (2027-01-01) ----
# 한 번에 바꾼 건들은 이력의 바꾼 때가 같다: 그 때가 이번 묶음의 열쇠다 (칸을 더하지 않는다)

_BULK_KEY = "%Y%m%d%H%M%S%f"


def bulk_key(db: Session, rows: list[Opportunity], user_id) -> str:
    """방금 바꾼 묶음의 열쇠 (되돌리기가 보낸다)."""
    at = db.scalar(select(func.max(OpportunityStageChange.changed_at)).where(
        OpportunityStageChange.opportunity_id.in_([o.id for o in rows]), OpportunityStageChange.changed_by_id == user_id))
    return at.strftime(_BULK_KEY) if at is not None else ""


def bulk_moves(db: Session, user: User, key: str) -> list[tuple[int, str, Opportunity | None]]:
    """그 묶음에서 내가 옮긴 것들: (영업기회 번호, 떠난 단계, 지금 되돌릴 수 있으면 그 영업기회).
    그 뒤 단계가 다시 바뀌었거나 까닭·결재일·금액을 고쳤거나 이제 내가 볼 수 없는 건은 셋째가 None 이다."""
    if not (key.isascii() and key.isdecimal() and len(key) == 20):
        return []
    try:
        at = datetime.strptime(key, _BULK_KEY)
    except ValueError:
        return []
    moves = db.execute(select(OpportunityStageChange.opportunity_id, OpportunityStageChange.from_stage).where(
        OpportunityStageChange.changed_at == at, OpportunityStageChange.changed_by_id == user.id, OpportunityStageChange.from_stage != "")
        .order_by(OpportunityStageChange.id)).all()
    seen = {o.id: o for o in visibility.visible_rows(db, user, db.scalars(select(Opportunity).where(Opportunity.id.in_([i for i, _ in moves]))))} if moves else {}
    return [(i, was, seen[i] if i in seen and undo_from(db, seen[i], was, user.id) is not None and not edited_since_stage(db, seen[i]) else None) for i, was in moves]


def close_reason_label(opp: Opportunity) -> str:
    return ontology.close_reasons(opp.stage).get(opp.close_reason, "")


# ---- 제안에서 고른 솔루션 잇기 (2027-01-01) ----

def proposal_opportunity(db: Session, user: User | None, p: Proposal) -> Opportunity | None:
    """제안이 이어진 영업기회. 여러 고객 제안이거나 `user` 가 볼 수 없으면 None (부르는 화면도 그 사실을 말하지 않는다)."""
    if p.opportunity_id is None or p.target_kind == ontology.PROPOSAL_TARGET_GROUP:
        return None
    opp = db.get(Opportunity, p.opportunity_id)
    return opp if visibility.sees(db, user, opp) else None


def add_proposal_solutions(db: Session, user: User, p: Proposal) -> tuple[Opportunity | None, int]:
    """방향을 고를 때: 그 방향의 솔루션을 이어진 영업기회의 검토 솔루션(R28)에 더한다. (영업기회, 더한 수).
    있는 것은 그대로 두고 빼지 않는다. 리서치 자료는 솔루션으로 잇지 않는다. 수주·실패로 닫은 영업기회는 바꾸지 않는다:
    닫은 까닭이 그때 검토하지 않은 솔루션의 것이 되면 지난 결과(`past_results.py`)가 틀린다.
    ORM 으로 더해 연결 이력과 고친 때가 남는다. 부르는 쪽이 제안을 먼저 flush 해 쓰기 잠금을 잡고, 커밋도 한다."""
    opp = proposal_opportunity(db, user, p)
    if opp is None or opp.stage in ontology.OPPORTUNITY_CLOSED_STAGES:
        return None, 0
    db.refresh(opp, ["solutions"])
    have = {s.id for s in opp.solutions}
    new = [s for s in p.solutions if s.id not in have and not candidates.is_candidate(s)]
    opp.solutions.extend(new)
    return opp, len(new)


def proposal_solutions_view(db: Session, user: User | None, p: Proposal) -> dict | None:
    """제안 화면의 한 줄: 고른 방향의 솔루션이 이어진 영업기회에 들어 있나. {"opp", "have", "missing", "closed"}."""
    chosen = [s for s in p.solutions if not candidates.is_candidate(s)] if p.selected_index is not None else []
    opp = proposal_opportunity(db, user, p) if chosen else None
    if opp is None:
        return None
    ids = {s.id for s in opp.solutions}
    return {"opp": opp, "have": [s for s in chosen if s.id in ids], "missing": [s for s in chosen if s.id not in ids], "closed": opp.stage in ontology.OPPORTUNITY_CLOSED_STAGES}


# ---- 영업 A 단계: 멈춘 건 ----

def stale_reasons(opp, today, last_touch) -> list[str]:
    """진행 중 영업기회가 멈춘 까닭들 (ontology.OPPORTUNITY_STALE_REASONS 의 순서). 진행 중이 아니면 빈 목록.
    마지막 접촉 = 연결된 활동 기록의 가장 늦은 일자 또는 만든 날 (`last_touches`). 단계 변경은 접촉으로 치지 않는다."""
    if opp.stage not in ontology.OPPORTUNITY_OPEN_STAGES:
        return []
    found = []
    # "날짜 지남"과 "할 일 없음"은 함께 오지 않는다: 할 일 글이 없으면 날짜만 남은 것이라 "할 일 없음" 하나 (홈 비평 2026-12-04 F1)
    if opp.next_step and opp.next_step_due is not None and opp.next_step_due < today:
        found.append("overdue")
    if opp.expected_close is not None and opp.expected_close < today:
        found.append("close_past")
    if not opp.next_step:
        found.append("no_next")
    if last_touch is not None and (today - last_touch).days > ontology.OPPORTUNITY_QUIET_DAYS:
        found.append("quiet")
    return found


def care_chip(reasons) -> str:
    """멈춘 까닭들이 드는 칩의 주소 값 ("late" 날짜 지남 / "none" 할 일 없음, 어느 칩에도 안 들면 ""). 한 건은 한 칩에만 든다."""
    return next((code for code, (_, picks) in ontology.OPPORTUNITY_CARE_CHIPS.items() if any(r in picks for r in reasons)), "")


def stale_text(code: str, opp, today, last_touch) -> str:
    from app.ui import short_date

    if code == "overdue":
        return f"다음 할 일 {(today - opp.next_step_due).days}일 지남"
    if code == "close_past":
        return f"결정될 날 지남 ({short_date(opp.expected_close, today)})"
    if code == "quiet":
        return f"{(today - last_touch).days}일째 연락 없음"  # 기준일은 마지막 활동(없으면 만든 날)
    if code == "no_next" and not opp.next_step and getattr(opp, "next_step_due", None) is not None:
        return f"다음 할 일 없음 (날짜만 {short_date(opp.next_step_due, today)})"  # 옛 자료: 날짜만 저장된 건 (F1)
    return ontology.OPPORTUNITY_STALE_REASONS[code]


def activity_touches(db: Session, opps: Iterable[Opportunity]) -> dict[int, object]:
    """영업기회마다 연결된 활동 기록과 이 영업기회의 니즈가 나온 활동 기록의 가장 늦은 일자 (없으면 None). 화면의 "마지막 접촉" 은 이것만 쓴다 (만든 날은 접촉이 아니다, 8차 비평 F2)."""
    from app import relations

    opps = list(opps)
    latest = relations.latest_activity_dates(db, "opportunity", [o.id for o in opps])
    return {o.id: latest.get(o.id) for o in opps}


def last_touches(db: Session, opps: Iterable[Opportunity], activity: dict | None = None) -> dict[int, object]:
    """멈춘 사유("N일째 연락 없음")를 세는 기준일: max(연결된 활동 기록 일자, 만든 날). 질의 수는 건수와 무관하다.
    `activity` 는 이미 구한 `activity_touches` (다시 묻지 않게)."""
    opps = list(opps)
    latest = activity if activity is not None else activity_touches(db, opps)
    out = {}
    for o in opps:
        made = o.created_at.date() if o.created_at else None
        dates = [d for d in (latest.get(o.id), made) if d is not None]
        out[o.id] = max(dates) if dates else None
    return out


def stale_badges(opp, today, last_touch) -> list[tuple[str, str]]:
    """[(배지 색, 사유 글)] — 날짜가 지난 것은 위험, 나머지는 주의 (ontology.OPPORTUNITY_STALE_TONES)."""
    return [(ontology.OPPORTUNITY_STALE_TONES[c], stale_text(c, opp, today, last_touch)) for c in stale_reasons(opp, today, last_touch)]


# 멈춘 사유마다 고칠 곳 (홈 "챙길 영업기회"의 줄 끝 링크, 홈 비평 2026-12-04 F16)
STALE_FIX = {"overdue": ("끝내고 다음 할 일 적기", "/opportunities/{id}?do=done#next-step"),  # 상세의 띠에서 그 폼이 펴진다. 날짜만 미루는 "날짜 바꾸기"도 그 안에 있다
             "no_next": ("할 일 적기", "/opportunities/{id}?do=next#next-step"),
             "close_past": ("결정될 날 바꾸기", "/opportunities/{id}/edit#f-expected_close"),
             "quiet": ("활동 기록 쓰기", "/activities/new?opportunity_id={id}")}


def stale_detail(db: Session, opps: Iterable[Opportunity], today, touches: dict | None = None) -> dict[int, list[tuple[str, str, str]]]:
    """{번호: [(사유 코드, 배지 색, 사유 글)]} (멈추지 않은 건은 빈 목록). 질의 수는 건수와 무관하다. `touches` 는 이미 구한 `last_touches`."""
    opps = list(opps)
    touches = last_touches(db, opps) if touches is None else touches
    return {o.id: [(c, ontology.OPPORTUNITY_STALE_TONES[c], stale_text(c, o, today, touches[o.id]))
                   for c in stale_reasons(o, today, touches[o.id])] for o in opps}


def stale_view(db: Session, opps: Iterable[Opportunity], today) -> dict[int, list[tuple[str, str]]]:
    """{번호: [(배지 색, 사유 글)]} (멈추지 않은 건은 빈 목록)."""
    opps = list(opps)
    touches = last_touches(db, opps)
    return {o.id: stale_badges(o, today, touches[o.id]) for o in opps}


def team_id_of(opp: Opportunity) -> int | None:
    return opp.owner.team_id if opp.owner is not None else None


def who_filter(rows: list[Opportunity], user: User, who: str) -> tuple[list[Opportunity], str]:
    """담당 걸러 보기: "" 전체 / "team" 우리 팀(담당의 팀이 내 팀) / "mine" 내 담당. 팀이 없으면 "team" 은 전체로 본다."""
    if who == "mine":
        return [o for o in rows if o.owner_user_id == user.id], who
    if who == "team" and user.team_id is not None:
        return [o for o in rows if team_id_of(o) == user.team_id], who
    return rows, ""


def who_counts(rows: list[Opportunity], user: User) -> dict[str, int]:
    return {"mine": sum(1 for o in rows if o.owner_user_id == user.id),
            "team": sum(1 for o in rows if user.team_id is not None and team_id_of(o) == user.team_id)}


# ---- 영업 A 단계: 변경 이력 (단계 + 진행 칸) ----

HISTORY_SHOWN = 8
_HISTORY_LABEL = {"stage": "stage", "amount": "amount", "expected_close": "expected_close", "owner_user_id": "owner",
                  "next_step": "next_step", "next_step_due": "next_step_due", "close_reason": "close_reason", "check": "checks"}


def history_rows(db: Session, opp: Opportunity, today) -> list[dict]:
    """상세 화면 "변경 이력": 단계 이력과 진행 칸 이력을 합쳐 최신순. 한 줄 = {at, label, old, new, by}. 값은 화면 글로 (금액·날짜·담당 이름·사유 이름).
    사유 코드는 같은 저장(같은 시각)의 단계로 이름을 찾는다 (수주·실패의 같은 코드가 이름이 다르다)."""
    from app import money
    from app.ui import short_date

    stage_at = {ch.changed_at: ch.to_stage for ch in opp.stage_changes}  # 같은 저장(같은 시각)의 단계: 새 사유 이름은 새 단계로,
    stage_before = {ch.changed_at: ch.from_stage for ch in opp.stage_changes}  # 옛 사유 이름은 옛 단계로 찾는다
    ids = {ch.changed_by_id for ch in (*opp.stage_changes, *opp.field_changes)}
    ids |= {int(v) for ch in opp.field_changes if ch.field == "owner_user_id" for v in (ch.old_value, ch.new_value) if v.isdigit()}
    ids.discard(None)
    names = {u.id: (u.name or u.username) for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}

    def shown(field: str, raw: str, at, old: bool = False) -> str:
        if not raw:
            return ""
        if field in ("amount", "won_amount"):
            return money.format_amount(int(raw)) if raw.isdigit() else raw
        if field == "joint_win":
            return {"True": "예", "False": "아니요"}.get(raw, raw)
        if field in ("expected_close", "next_step_due", "won_approved_on"):
            from datetime import date

            try:
                return short_date(date.fromisoformat(raw), today)
            except ValueError:
                return raw
        if field == "owner_user_id":
            return names.get(int(raw), "(지운 계정)") if raw.isdigit() else raw
        if field == "close_reason":
            stage = (stage_before if old else stage_at).get(at, opp.stage)
            return ontology.close_reasons(stage).get(raw) or ontology.OPPORTUNITY_LOST_REASONS.get(raw) or raw
        if field == "stage":
            return ontology.OPPORTUNITY_STAGES.get(raw, raw)
        if field == "check":
            return ontology.check_label(raw)
        return raw

    rows = [{"at": ch.changed_at, "field": "stage", "old": shown("stage", ch.from_stage, ch.changed_at), "new": shown("stage", ch.to_stage, ch.changed_at),
             "by": names.get(ch.changed_by_id, ""), "source": ch.source or "", "evidence": ch.evidence or ""} for ch in opp.stage_changes if ch.from_stage]  # 만들 때 줄(옛 단계 없음)은 뺀다
    rows += [{"at": ch.changed_at, "field": ch.field, "old": shown(ch.field, ch.old_value, ch.changed_at, old=True), "new": shown(ch.field, ch.new_value, ch.changed_at),
              "by": names.get(ch.changed_by_id, ""), "source": ch.source, "evidence": ch.evidence or ""} for ch in opp.field_changes]
    for r in rows:
        r["label"] = ontology.prop("opportunity", _HISTORY_LABEL.get(r["field"], r["field"]))
        r["when"] = short_date(r["at"].date(), today) if r["at"] else ""
    rows.sort(key=lambda r: (r["at"] or 0), reverse=True)
    return rows


QUICK_FIELDS = ("amount", "expected_close", "owner_user_id")  # 상세의 핵심 정보에서 바로 고치는 칸 (2027-01-01)


def stored_text(opp: Opportunity, field: str) -> str:
    """이력(`opportunity_field_changes`)과 같은 글로 쓴 지금 값. 없으면 빈 글."""
    value = getattr(opp, field)
    return "" if value is None else value.isoformat() if hasattr(value, "isoformat") else str(value)


def same_lines(typed: str, stored: str | None) -> str:
    """여러 줄 글의 줄바꿈 모양을 맞춘다. 브라우저가 줄바꿈만 다르게 보낸 글은 저장된 글 그대로 돌려줘서, 고치지 않은 칸에 변경 이력이 남지 않게 한다."""
    plain = typed.replace("\r\n", "\n").replace("\r", "\n")
    return stored if stored is not None and stored.replace("\r\n", "\n").replace("\r", "\n").strip() == plain.strip() else plain


def quick_undo(opp: Opportunity, field: str, user: User) -> tuple[str, str] | None:
    """방금 바로 고친 칸의 "되돌리기": (칸, 폼에 넣을 옛 값). 그 칸의 마지막 이력이 내가 바꾼 것이고 지금 값과 같을 때만."""
    if field not in QUICK_FIELDS:
        return None
    last = max((ch for ch in opp.field_changes if ch.field == field), key=lambda ch: (ch.changed_at, ch.id), default=None)
    if last is None or last.changed_by_id != user.id or last.new_value != stored_text(opp, field):
        return None
    return field, last.old_value


def stage_dates(opp: Opportunity) -> dict:
    """단계마다 마지막으로 들어간 날 {단계: 날짜} (단계 길의 작은 글). 만들 때의 첫 단계는 만든 날의 이력 줄에서 나온다. 이력이 없는 옛 기록은 비어 있다."""
    return {ch.to_stage: ch.changed_at.date() for ch in sorted(opp.stage_changes, key=lambda c: (c.changed_at, c.id)) if ch.to_stage and ch.changed_at}


def skipped_stages(opp: Opportunity) -> list[str]:
    """지금 단계 앞의 흐름 단계 중 한 번도 들어간 적 없는 단계 (단계 이력 기준, 8차 비평 F1). 이력이 없는 옛 기록은 모른다 → 없음.
    확인 항목을 체크하지 않은 것은 "건너뜀" 이 아니다 (그건 "확인 0/n")."""
    if not opp.stage_changes:
        return []
    visited = {opp.stage} | {v for ch in opp.stage_changes for v in (ch.from_stage, ch.to_stage) if v}
    order = list(ontology.OPPORTUNITY_FLOW)
    if opp.stage not in order:
        return []
    return [s for s in order[:order.index(opp.stage)] if s not in visited]


def open_follow_ups(opp: Opportunity) -> list:
    """연결된 활동 기록의 아직 끝나지 않은 후속 조치 (기한 빠른 순, 기한 없는 것은 뒤)."""
    rows = [f for a in opp.activities for f in a.follow_ups if not f.done]
    return sorted(rows, key=lambda f: (f.due is None, f.due.toordinal() if f.due else 0, f.id))


def open_by_customer(db: Session, customer_ids: Iterable[int]) -> dict[int, tuple[int, int]]:
    """고객마다 진행 중 영업기회 (건수, 금액 합). 질의 하나."""
    ids = list(dict.fromkeys(customer_ids))
    if not ids:
        return {}
    rows = db.execute(select(Opportunity.customer_id, func.count(), func.coalesce(func.sum(Opportunity.amount), 0))
                      .where(Opportunity.customer_id.in_(ids), Opportunity.stage.in_(ontology.OPPORTUNITY_OPEN_STAGES))
                      .group_by(Opportunity.customer_id)).all()
    return {cid: (n, total) for cid, n, total in rows}


# ---- 영업 C 단계: 보드 ----

BOARD_QS_KEYS = ("who", "stale", "ai", "q", "business_type", "customer_id", "bm_id")  # 보드로 돌아갈 때 지키는 걸러 보기 (그 밖의 값은 버린다)
BOARD_RECENT_DAYS = 30


def board_url(qs: str) -> str:
    """보드 주소 (걸러 보기는 정해진 이름만, 쪽 번호·정렬·다른 값은 버린다)."""
    from urllib.parse import parse_qsl, urlencode

    keep = [(k, v) for k, v in parse_qsl(qs or "", keep_blank_values=False) if k in BOARD_QS_KEYS][:10]
    return "/opportunities?" + urlencode([("view", "board"), *keep])


def back_url(back: str, qs: str, opp_id: int) -> str:
    """단계를 바꾼 뒤 돌아갈 곳: `back=board` 만 보드, 그 밖에는 상세."""
    return board_url(qs) if back == "board" else f"/opportunities/{opp_id}"


WEEK_DAYS = 7  # "이번 주" 움직임: 오늘 포함 최근 7일 (5차 F21: 팀장이 주간 변화를 볼 곳이 없었다)


def week_moves(db: Session, today) -> dict[str, dict[str, int]]:
    """최근 7일의 단계 이동: {단계: {"in": 들어온 수, "out": 나간 수}}. 새로 만든 건(from_stage 빈 글)은 그 단계의 "in" 으로 센다. 질의 한 번."""
    from app.models import OpportunityStageChange as Ch

    from app import visibility

    since = datetime.combine(today - timedelta(days=WEEK_DAYS - 1), datetime.min.time())
    out: dict[str, dict[str, int]] = {}
    stmt = select(Ch.from_stage, Ch.to_stage).where(Ch.changed_at >= since)
    viewer = visibility.current(db)
    if viewer is not None:  # 단계 이력은 거르는 모델이 아니다: 보는 사람이 볼 수 있는 영업기회의 이동만 센다 (질의는 그대로 하나)
        stmt = stmt.where(Ch.opportunity_id.in_(select(Opportunity.id).where(visibility.visible(Opportunity, viewer))))
    for frm, to in db.execute(stmt).all():
        if frm == to:
            continue
        out.setdefault(to, {"in": 0, "out": 0})["in"] += 1
        if frm:
            out.setdefault(frm, {"in": 0, "out": 0})["out"] += 1
    return out


def week_moved_ids(db: Session, today) -> set[int]:
    """최근 7일에 단계가 바뀌었거나 새로 만든 영업기회 번호 (목록의 "이번 주 움직임" 걸러 보기)."""
    from app.models import OpportunityStageChange as Ch

    since = datetime.combine(today - timedelta(days=WEEK_DAYS - 1), datetime.min.time())
    return set(db.scalars(select(Ch.opportunity_id).where(Ch.changed_at >= since, Ch.from_stage != Ch.to_stage)).all())


def urgent_key(opp, today, last_touch) -> tuple:
    """목록의 "급한 순". 진행 중이 위이고, 그 안에서 챙겨야 할 건(`stale_reasons` 가 있는 건)이 모두 먼저: 할 일 날짜가 지난 건(오래된 것부터) → 예상 수주일이 지난 건 →
    할 일이 없는 건 → 연락만 없는 건(오래된 것부터). 그다음 오늘 → 앞날 → 날짜 없는 할 일. 같으면 받은 순서 그대로."""
    if opp.stage not in ontology.OPPORTUNITY_OPEN_STAGES:
        return (9, 0)
    reasons = stale_reasons(opp, today, last_touch)
    if reasons:  # 까닭은 ontology.OPPORTUNITY_STALE_REASONS 의 순서라 첫 까닭이 자리를 정한다
        since = {"overdue": opp.next_step_due, "close_past": opp.expected_close, "quiet": last_touch}.get(reasons[0])
        return (list(ontology.OPPORTUNITY_STALE_REASONS).index(reasons[0]), since.toordinal() if since else 0)
    return (5, opp.next_step_due.toordinal()) if opp.next_step_due is not None else (6, 0)


def stage_cells(tabs, rows) -> list[dict]:
    """목록 위 "건수 고르기": 전체와 단계 막대의 네 단계, 그리고 지금 고른 다른 구분. 금액은 예상 금액(수주는 확정 금액)의 합, 전체 칸은 진행 중인 건의 합이다. `rows` 는 단계로 거르기 전 목록.
    칸이 없는 단계(실패·보류)의 건은 전체 칸이 "실패·보류 2건 포함"으로 말한다 (`rest`): 칸의 합과 전체 건수가 달라 보이지 않게."""
    from app.pipeline_stats import won_amount

    def cell(tab) -> dict:
        code = tab.code or ontology.OPPORTUNITY_FILTER_OPEN  # 전체 칸의 금액은 진행 중인 건만 (끝난 건을 더하면 예상 금액이 아니다)
        mine = [o for o in rows if (o.stage in ontology.OPPORTUNITY_OPEN_STAGES if code == ontology.OPPORTUNITY_FILTER_OPEN else o.stage == code)]
        paid = [won_amount(o) if code == ontology.OPPORTUNITY_STAGE_WON else o.amount for o in mine]
        return {"tab": tab, "amount": sum(a or 0 for a in paid), "unpriced": sum(1 for a in paid if not a), "open_only": not tab.code}

    cells = [cell(t) for t in tabs if not t.code or t.active or (t.code in ontology.OPPORTUNITY_FLOW and t.count)]  # 0건 단계는 숨긴다 (모든 구분 고르기와 같은 규칙)
    apart = {c["tab"].code for c in cells}
    left = [t for t in tabs if t.count and t.code in ontology.OPPORTUNITY_STAGES and t.code not in apart]
    return [c | {"rest": "·".join(t.label for t in left) + f" {sum(t.count for t in left)}건 포함" if left and not c["tab"].code else ""} for c in cells]


def board_columns(rows, today, moves: dict | None = None) -> list[dict]:
    """진행 중 단계별 열: 카드는 다음 할 일 날짜 빠른 순(없으면 뒤) → 금액 큰 순. 열마다 건수·금액 합·금액 없는 건 수."""
    cols = []
    for stage in ontology.OPPORTUNITY_OPEN_STAGES:
        cards = sorted((o for o in rows if o.stage == stage),
                       key=lambda o: (o.next_step_due is None, o.next_step_due.toordinal() if o.next_step_due else 0, -(o.amount or 0), o.id))
        cols.append({"stage": stage, "name": ontology.OPPORTUNITY_STAGES[stage], "cards": cards, "n": len(cards),
                     "amount": sum(o.amount or 0 for o in cards), "missing": sum(1 for o in cards if not o.amount),
                     "moves": (moves or {}).get(stage, {"in": 0, "out": 0})})
    return cols


def recent_closes(rows, today, db: Session | None = None) -> list[dict]:
    """최근 30일(오늘 포함)에 수주·실패로 닫힌 건 (지금도 닫혀 있는 것, 닫은 때 최신순): {opp, stage, at, reason}.
    `db` 가 있으면 닫힌 건의 단계 이력을 한 번에 읽는다 (질의 수가 건수와 무관)."""
    from datetime import datetime, timedelta

    from app.models import OpportunityStageChange

    since = datetime.combine(today - timedelta(days=BOARD_RECENT_DAYS - 1), datetime.min.time())
    closed = [o for o in rows if o.stage in ontology.OPPORTUNITY_CLOSED_STAGES]
    if db is not None and closed:
        by_opp: dict[int, list] = {}
        for ch in db.scalars(select(OpportunityStageChange).where(
                OpportunityStageChange.opportunity_id.in_([o.id for o in closed]), OpportunityStageChange.changed_at >= since)):
            by_opp.setdefault(ch.opportunity_id, []).append(ch)
        changes_of = lambda o: by_opp.get(o.id, [])  # noqa: E731
    else:
        changes_of = lambda o: o.stage_changes  # noqa: E731
    out = []
    for o in closed:
        last = max((c for c in changes_of(o) if c.to_stage == o.stage), key=lambda c: (c.changed_at, c.id), default=None)
        if last is not None and last.changed_at >= since:
            out.append({"opp": o, "stage": o.stage, "at": last.changed_at, "reason": ontology.close_reasons(o.stage).get(o.close_reason, "")})
    return sorted(out, key=lambda r: r["at"], reverse=True)


# ---- 의사결정자 접촉 공백 (담당자 부담 줄이기 ⑤, 2026-11-27) ----

def contact_last_touches(db: Session, contact_ids) -> dict[int, date]:
    """담당자마다 참석한(R53) 활동 기록의 가장 늦은 날 (활동 날짜, 없으면 만든 날). 참석 기록이 없으면 빠진다. 질의 한 번."""
    from app.models import Activity, activity_contacts

    ids = list(contact_ids)
    if not ids:
        return {}
    out: dict[int, date] = {}
    rows = db.execute(select(activity_contacts.c.contact_id, Activity.date, Activity.created_at)
                      .join(Activity, Activity.id == activity_contacts.c.activity_id).where(activity_contacts.c.contact_id.in_(ids)))
    for cid, d, created in rows:
        day = d or created.date()
        if cid not in out or day > out[cid]:
            out[cid] = day
    return out


def decision_gaps(db: Session, opp: Opportunity, today: date) -> list[tuple]:
    """진행 중 영업기회의 의사결정자 중 마지막 접촉이 `OPPORTUNITY_QUIET_DAYS` 넘게 지난 사람 [(담당자, 날수)].
    참석 기록이 없으면 담당자를 만든 날부터 센다."""
    if opp.stage not in ontology.OPPORTUNITY_OPEN_STAGES:
        return []
    people = [c for c in opp.contacts if c.role == "decision"]
    touches = contact_last_touches(db, [c.id for c in people])
    out = []
    for c in people:
        last = touches.get(c.id) or c.created_at.date()
        days = (today - last).days
        if days > ontology.OPPORTUNITY_QUIET_DAYS:
            out.append((c, days))
    return out
