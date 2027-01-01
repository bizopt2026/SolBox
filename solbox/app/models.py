"""DB 모델."""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey, Index, Integer, String, Table, Text, UniqueConstraint, func, text
from sqlalchemy.orm import Mapped, declared_attr, mapped_column, relationship

from app import ontology
from app.db import Base


class Stamped:
    """작성자와 생성·수정 시각."""

    @declared_attr
    def created_by_id(cls) -> Mapped[int | None]:
        return mapped_column(Integer, ForeignKey("users.id"), nullable=True)

    @declared_attr
    def updated_by_id(cls) -> Mapped[int | None]:
        """마지막으로 고친 사람. 고칠 때마다 `app/guards.py` 의 flush 처리기가 채운다 (옛 행은 비어 있다)."""
        return mapped_column(Integer, ForeignKey("users.id"), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), default=datetime.now, onupdate=datetime.now
    )


class Origin:
    """기록의 유래: 직접 입력 / 올리기 묶음 / 리서치 보고서. 비어 있으면 모른다. `origin_id` 는 짝 표 번호이고 응용 수준에서만 지킨다."""

    origin_type: Mapped[str | None] = mapped_column(String, nullable=True)  # manual / intake / import / research (ontology.ORIGINS)
    origin_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # intake 번호 또는 research_reports 번호


def _link_table(name: str, other: str, other_table: str) -> Table:
    return Table(
        name,
        Base.metadata,
        Column("activity_id", ForeignKey("activities.id", ondelete="CASCADE"), primary_key=True),
        Column(f"{other}_id", ForeignKey(f"{other_table}.id", ondelete="CASCADE"), primary_key=True),
    )


activity_solutions = _link_table("activity_solutions", "solution", "solutions")
activity_customers = _link_table("activity_customers", "customer", "customers")
activity_projects = _link_table("activity_businesses", "business", "businesses")  # 물리 표 이름은 그대로 (프로젝트 = 옛 사업)
activity_partners = _link_table("activity_partners", "partner", "partners")
activity_opportunities = _link_table("activity_opportunities", "opportunity", "opportunities")
activity_dept_opportunities = _link_table("activity_dept_opportunities", "dept_opportunity", "dept_opportunities")  # R57

bm_solutions = Table(
    "bm_solutions",
    Base.metadata,
    Column("bm_id", ForeignKey("bms.id", ondelete="CASCADE"), primary_key=True),
    Column("solution_id", ForeignKey("solutions.id", ondelete="CASCADE"), primary_key=True),
)
opportunity_solutions = Table(
    "opportunity_solutions",
    Base.metadata,
    Column("opportunity_id", ForeignKey("opportunities.id", ondelete="CASCADE"), primary_key=True),
    Column("solution_id", ForeignKey("solutions.id", ondelete="CASCADE"), primary_key=True),
)

# 수주할 때 실제로 들어간 솔루션 (2027-01-01, R64). 검토한 솔루션(R28)과 따로 둔다: 읽고 쓰는 법은 app/won_solutions.py
opportunity_won_solutions = Table(
    "opportunity_won_solutions",
    Base.metadata,
    Column("opportunity_id", ForeignKey("opportunities.id", ondelete="CASCADE"), primary_key=True),
    Column("solution_id", ForeignKey("solutions.id", ondelete="CASCADE"), primary_key=True),
)

# 영업기회에 이어진 담당자 (영업 D, R52). 같은 고객의 담당자만 잇는다 (응용 규칙: app/contacts.py)
opportunity_contacts = Table(
    "opportunity_contacts",
    Base.metadata,
    Column("opportunity_id", ForeignKey("opportunities.id", ondelete="CASCADE"), primary_key=True),
    Column("contact_id", ForeignKey("contacts.id", ondelete="CASCADE"), primary_key=True),
)

# 활동 기록에 참석한 담당자 (담당자 관리 부담 줄이기 2026-11-27, R53)
activity_contacts = Table(
    "activity_contacts",
    Base.metadata,
    Column("activity_id", ForeignKey("activities.id", ondelete="CASCADE"), primary_key=True),
    Column("contact_id", ForeignKey("contacts.id", ondelete="CASCADE"), primary_key=True),
)

proposal_solutions = Table(
    "proposal_solutions",
    Base.metadata,
    Column("proposal_id", ForeignKey("proposals.id", ondelete="CASCADE"), primary_key=True),
    Column("solution_id", ForeignKey("solutions.id", ondelete="CASCADE"), primary_key=True),
)

# 여러 고객 제안 (베타 W): 제안 건에 붙인 등록된 고객들 (0..n). 진행 상태는 고객별로 따로 두지 않는다.
proposal_customers = Table(
    "proposal_customers",
    Base.metadata,
    Column("proposal_id", ForeignKey("proposals.id", ondelete="CASCADE"), primary_key=True),
    Column("customer_id", ForeignKey("customers.id", ondelete="CASCADE"), primary_key=True),
)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String, unique=True)
    name: Mapped[str] = mapped_column(String, default="")
    password_hash: Mapped[str] = mapped_column(String, default="")
    role: Mapped[str] = mapped_column(String, default=ontology.USER_ROLE_DEFAULT)  # admin / user
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)
    contact: Mapped[str | None] = mapped_column(String, nullable=True)  # 제안서 마무리 장에 쓰는 연락처 (본인이 계정 화면에서 적는다)
    must_change_password: Mapped[bool | None] = mapped_column(Boolean, nullable=True)  # 관리자가 정해 준 비밀번호: 다음 로그인 뒤 바꿔야 쓸 수 있다
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, active_history=True)  # 소속 팀 (바뀌면 `user_team_changes` 에 남는다. 하나 또는 없음, 관리자가 정한다). 옛 DB 는 migrate 가 칸을 더한다
    view_all_teams: Mapped[bool | None] = mapped_column(Boolean, nullable=True)  # 다른 팀 기록 보기 (관리자가 켠다, 팀 보기 범위: app/visibility.py). 관리자는 늘 전부 본다
    guide_closed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # 홈 "처음 안내"를 닫은 때 (사람마다). 비면 아직 보인다. 옛 DB 는 migrate 가 칸을 더하고, 옛 코드는 이 칸을 모른 채 그대로 돈다

    team: Mapped[Team | None] = relationship(back_populates="members", foreign_keys=[team_id])


class UserTeamChange(Base):
    """소속 팀을 바꾼 기록 한 줄 (보안팀 권고 2026-12-31): 팀이 바뀌면 새 팀의 팀 대화를 볼 수 있으므로 누가 누구의 팀을 언제 어디서 어디로 바꿨는지 남긴다.
    `teams.record_changes` 가 flush 때 남긴다 (관리 화면·팀 지우기·명령줄 모두). 사람이나 팀을 지워도 읽을 수 있게 이름을 글로 적는다."""

    __tablename__ = "user_team_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    user_name: Mapped[str] = mapped_column(String, default="")
    old_team: Mapped[str] = mapped_column(String, default="")  # 팀 이름, 빈 글 = 팀 없음
    new_team: Mapped[str] = mapped_column(String, default="")
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    changed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    changed_by_name: Mapped[str] = mapped_column(String, default="")  # 빈 글 = 로그인하지 않은 길 (명령줄)
    by_self: Mapped[bool] = mapped_column(Boolean, default=False)  # 본인이 자기 팀을 바꿨다
    source: Mapped[str] = mapped_column(String, default="")  # 빈 글 = 사용자 관리, "team_delete" = 팀을 지워서


class Team(Base):
    """영업 담당을 묶는 팀 (영업 A 단계). 사람에게 팀이 있고, 영업기회의 팀은 담당의 팀에서 읽는다.
    Stamped 를 쓰지 않는다: 작성자 열(users 를 가리킴)이 있으면 users.team_id 와 외래 키가 서로를 가리켜 표 순서를 정할 수 없다."""

    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now, onupdate=datetime.now)

    members: Mapped[list[User]] = relationship(back_populates="team", foreign_keys="User.team_id", passive_deletes=True)


class FormToken(Base):
    """한 번만 쓰는 폼 표 (app/guards.py): 같은 표로 다시 제출되면 처음 만든 것의 주소로 보낸다 (연타·동시 제출이 기록을 둘 만들지 않게).
    표는 사용자마다 따로다. 오래된 표는 지운다 (매일 작업·처음 쓸 때)."""

    __tablename__ = "form_tokens"

    user_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    token: Mapped[str] = mapped_column(String, primary_key=True)
    result_url: Mapped[str | None] = mapped_column(String, nullable=True)  # 처음 제출이 만든 것의 주소 (끝나기 전에는 비어 있다)
    body_hash: Mapped[str | None] = mapped_column(String, nullable=True)  # 제출한 폼 내용의 해시(표 칸 제외): 같은 표로 내용을 바꿔 다시 내면 새 제출로 본다 (옛 줄은 비어 있고 같은 내용으로 본다)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class DuplicateDismissal(Base):
    """"다른 회사임" 으로 표시한 쌍 (베타 AE, 관리 › 중복 정리). 종류(partner/customer) + 작은 번호 + 큰 번호가 기본키다.
    두 기록 중 하나를 지우거나 합치면 그 쌍의 줄도 지운다 (남은 줄은 화면이 건너뛴다)."""

    __tablename__ = "duplicate_dismissals"

    kind: Mapped[str] = mapped_column(String, primary_key=True)
    low_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    high_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    dismissed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)


class IdMark(Base):
    """표마다 지금까지 쓴 가장 큰 번호 (app/idmarks.py). SQLite 는 AUTOINCREMENT 없이 만든 표에서 지운 번호를 다시 쓰므로, 새 줄의 번호를 이 표시보다 크게 직접 정한다."""

    __tablename__ = "id_marks"

    table_name: Mapped[str] = mapped_column(String, primary_key=True)
    last_id: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class Partner(Stamped, Origin, Base):
    __tablename__ = "partners"
    __table_args__ = (Index("ux_partners_customer_id", "customer_id", unique=True),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    contact: Mapped[str] = mapped_column(String, default="")
    description: Mapped[str] = mapped_column(String, default="")
    memo: Mapped[str] = mapped_column(String, default="")
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id", ondelete="SET NULL"), nullable=True)  # 같은 회사인 고객 (1:1)
    aliases: Mapped[str] = mapped_column(String, default="", server_default="")  # 다른 이름 (한 줄에 하나, 베타 AE: app/aliases.py). 옛 DB 는 migrate 가 칸을 더한다

    solutions: Mapped[list[Solution]] = relationship(back_populates="partner")
    customer: Mapped[Customer | None] = relationship(back_populates="partner")
    contacts: Mapped[list[Contact]] = relationship(back_populates="partner", passive_deletes=True, order_by="Contact.id")


class Customer(Stamped, Origin, Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    industry: Mapped[str] = mapped_column(String, default="")
    contact: Mapped[str] = mapped_column(String, default="")
    memo: Mapped[str] = mapped_column(String, default="")
    aliases: Mapped[str] = mapped_column(String, default="", server_default="")  # 다른 이름 (한 줄에 하나, 베타 AE: app/aliases.py). 옛 DB 는 migrate 가 칸을 더한다

    projects: Mapped[list[Project]] = relationship(back_populates="customer")
    proposals: Mapped[list[Proposal]] = relationship(back_populates="customer")
    group_proposals: Mapped[list[Proposal]] = relationship(secondary=proposal_customers, back_populates="group_customers")  # 붙은 여러 고객 제안 건
    opportunities: Mapped[list[Opportunity]] = relationship(back_populates="customer")
    partner: Mapped[Partner | None] = relationship(back_populates="customer", uselist=False)
    contacts: Mapped[list[Contact]] = relationship(back_populates="customer", passive_deletes=True, order_by="Contact.id")


class Contact(Stamped, Origin, Base):
    """고객·파트너의 담당자 한 사람 (영업 D). 회사 칸(customer_id / partner_id)은 정확히 하나만 찬다 (응용 규칙: app/contacts.py).
    역할은 담당자마다 하나 (ontology.CONTACT_ROLES, 빈 값 가능). 회사를 지우면 함께 지워진다."""

    __tablename__ = "contacts"

    id: Mapped[int] = mapped_column(primary_key=True)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id", ondelete="CASCADE"), nullable=True, index=True)
    partner_id: Mapped[int | None] = mapped_column(ForeignKey("partners.id", ondelete="CASCADE"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String)
    title: Mapped[str] = mapped_column(String, default="", server_default="")  # 직함 (부서 포함 한 줄)
    role: Mapped[str] = mapped_column(String, default="", server_default="")
    phone: Mapped[str] = mapped_column(String, default="", server_default="")  # 휴대폰
    office_phone: Mapped[str] = mapped_column(String, default="", server_default="")
    email: Mapped[str] = mapped_column(String, default="", server_default="")
    note: Mapped[str] = mapped_column(Text, default="", server_default="")

    customer: Mapped[Customer | None] = relationship(back_populates="contacts")
    partner: Mapped[Partner | None] = relationship(back_populates="contacts")
    opportunities: Mapped[list[Opportunity]] = relationship(secondary=opportunity_contacts, back_populates="contacts")
    activities: Mapped[list[Activity]] = relationship(secondary=activity_contacts, back_populates="contacts")
    suggestions: Mapped[list[ContactSuggestion]] = relationship(
        back_populates="contact", cascade="all, delete-orphan", passive_deletes=True, order_by="ContactSuggestion.id")

    @property
    def company(self):
        return self.customer if self.customer_id is not None else self.partner

    @property
    def company_type(self) -> str:
        return "customer" if self.customer_id is not None else "partner"


class ContactSuggestion(Base):
    """명함·올리기에서 같은 사람의 바뀐 정보 제안 (④). 열린(`pending`) 제안은 (담당자, 칸, 새 값)마다 하나 (응용 규칙: app/contact_suggestions.py).
    field `person` 은 이름만 같고 번호·이메일이 모두 다른 새 명함: `payload` 에 들어온 값 전체."""

    __tablename__ = "contact_suggestions"

    id: Mapped[int] = mapped_column(primary_key=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id", ondelete="CASCADE"), index=True)
    field: Mapped[str] = mapped_column(String)  # ontology.CONTACT_SUGGESTION_FIELDS
    old_value: Mapped[str] = mapped_column(Text, default="", server_default="")
    new_value: Mapped[str] = mapped_column(Text, default="", server_default="")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    source_type: Mapped[str] = mapped_column(String, default="", server_default="")
    source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    state: Mapped[str] = mapped_column(String, default="pending", server_default="pending", index=True)  # pending / applied / dismissed / changed
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decided_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)

    contact: Mapped[Contact] = relationship(back_populates="suggestions")


class Project(Stamped, Base):
    """프로젝트 (옛 "기존 사업"). 물리 표·열 이름은 businesses / business_id 그대로 둔다."""

    __tablename__ = "businesses"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    description: Mapped[str] = mapped_column(String, default="")
    period: Mapped[str] = mapped_column(String, default="")
    status: Mapped[str] = mapped_column(String, default="")
    memo: Mapped[str] = mapped_column(String, default="")
    bm_id: Mapped[int | None] = mapped_column(ForeignKey("bms.id"), nullable=True)  # 프로젝트가 따르는 BM (옛 DB 에는 migrate 가 제약 없이 더한다)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True)  # 팀 공유 기록의 팀 (만들 때 만든 사람의 팀, guards 가 채운다. 비면 모두가 본다: app/visibility.py)
    source_type: Mapped[str | None] = mapped_column(String, nullable=True)  # 나온 곳의 종류 (비면 모름, app/record_sources.py)
    source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 그 기록의 번호 (직접 입력이거나 지워졌으면 비어 있다)

    customer: Mapped[Customer] = relationship(back_populates="projects")
    bm: Mapped[BM | None] = relationship(back_populates="projects")
    proposals: Mapped[list[Proposal]] = relationship(back_populates="project")
    contracts: Mapped[list[Contract]] = relationship(secondary="project_contracts", back_populates="projects")  # 고객과 맺은 계약 (R62, 2026-12-21)


class BM(Stamped, Base):
    """BM (사업 모델). 고객에 묶이지 않는다. 특정 고객별로 나뉘는 것은 프로젝트다."""

    __tablename__ = "bms"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    summary: Mapped[str] = mapped_column(String, default="")  # 한 줄 설명
    target_customers: Mapped[str] = mapped_column(Text, default="")  # 대상 고객 유형
    revenue_model: Mapped[str] = mapped_column(Text, default="")  # 수익 구조
    memo: Mapped[str] = mapped_column(Text, default="")
    business_type: Mapped[str | None] = mapped_column(String, nullable=True)  # 대표 사업방식 (선택, 코드 하나: ontology.BUSINESS_TYPES). 베타 Y
    # 사업기획 (2026-11-27): 운영 사업(사업부서가 운영 중) / 신규 사업(개발 중). 옛 BM 은 기존. 설계 docs/superpowers/specs/2026-11-27-planning-bm-design.md
    kind: Mapped[str] = mapped_column(String, default="existing", server_default="existing", active_history=True)  # 이력 칸 (bm_changes)
    dept: Mapped[str] = mapped_column(String, default="", server_default="")  # 담당 부서 (사업 모델)
    op_status: Mapped[str | None] = mapped_column(String, nullable=True, active_history=True)  # 운영 상태 (사업 모델, ontology.BM_OP_STATUSES)
    dev_stage: Mapped[str | None] = mapped_column(String, nullable=True, active_history=True)  # 개발 단계 (신규 사업, ontology.BM_DEV_STAGES)
    plan_input: Mapped[dict] = mapped_column(JSON, default=dict)  # AI 기획 입력 (분야·니즈·솔루션·사업방식·요청 메모)
    ideas: Mapped[list] = mapped_column(JSON, default=list)  # AI 안 목록 (app/bm_plan.py 가 다듬어 넣는다)
    active_job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 진행 중인 AI 안 만들기 작업 (끝나면 비운다)
    source_type: Mapped[str | None] = mapped_column(String, nullable=True)  # 나온 곳의 종류 (비면 모름, app/record_sources.py)
    source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 그 기록의 번호 (직접 입력이거나 지워졌으면 비어 있다)

    @property
    def pick_label(self) -> str:
        """BM 고르기 목록의 이름: 신규 사업은 구분과 개발 단계를 붙인다 (운영 BM 과 헷갈리지 않게)."""
        if self.kind == ontology.BM_KIND_NEW:
            stage = ontology.BM_DEV_STAGES.get(self.dev_stage or "", "")
            return f"{self.name} ({ontology.BM_KINDS['new']}{' · ' + stage if stage else ''})"
        return self.name

    solutions: Mapped[list[Solution]] = relationship(secondary=bm_solutions, back_populates="bms")
    projects: Mapped[list[Project]] = relationship(back_populates="bm")
    opportunities: Mapped[list[Opportunity]] = relationship(back_populates="bm")
    proposals: Mapped[list[Proposal]] = relationship(back_populates="bm")  # 신규 사업으로 삼은 여러 고객 제안 건
    initiatives: Mapped[list[Initiative]] = relationship(secondary="initiative_bms", back_populates="bms", order_by="Initiative.id")  # R55
    changes: Mapped[list[BMChange]] = relationship(
        back_populates="bm", cascade="all, delete-orphan", passive_deletes=True, order_by="BMChange.id")


class BMChange(Base):
    """BM 의 구분·개발 단계·운영 상태(ontology.BM_TRACKED_FIELDS)가 바뀐 기록 한 줄 (2026-12-02). guards 가 flush 때 남긴다.
    값은 코드 그대로(빈 글 = 없음). 신규 사업 → 사업 모델로 옮긴 때는 kind 줄로 남는다. BM 을 지우면 함께 지워진다."""

    __tablename__ = "bm_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    bm_id: Mapped[int] = mapped_column(ForeignKey("bms.id", ondelete="CASCADE"), index=True)
    field: Mapped[str] = mapped_column(String)
    old_value: Mapped[str] = mapped_column(Text, default="")
    new_value: Mapped[str] = mapped_column(Text, default="")
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    changed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    source: Mapped[str] = mapped_column(String, default="", server_default="")  # 빈 글 = 사람 (다른 이력 표와 같은 칸)

    bm: Mapped[BM] = relationship(back_populates="changes")


class Opportunity(Stamped, Base):
    """영업기회: 한 고객의 니즈들을 묶어 사업으로 만들어 가는 건. 수주하면 프로젝트가 된다."""

    __tablename__ = "opportunities"
    __table_args__ = (Index("ux_opportunities_project_id", "project_id", unique=True),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"))
    stage: Mapped[str] = mapped_column(String, default=ontology.OPPORTUNITY_STAGE_DEFAULT, active_history=True)  # 순서 강제 없음 (ontology.OPPORTUNITY_STAGES)
    bm_id: Mapped[int | None] = mapped_column(ForeignKey("bms.id", ondelete="SET NULL"), nullable=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("businesses.id", ondelete="SET NULL"), nullable=True)  # 이어진 프로젝트
    memo: Mapped[str] = mapped_column(Text, default="")
    business_types: Mapped[str] = mapped_column(String, default="")  # 검토 사업방식 (0..3, 쉼표로 이은 코드, 정의된 순서: ontology.clean_business_types). 베타 Y
    # 영업 A 단계: 진행 칸 (모두 선택). 바뀔 때마다 guards 가 opportunity_field_changes 에 남긴다 (ontology.OPPORTUNITY_TRACKED_FIELDS)
    amount: Mapped[int | None] = mapped_column(Integer, nullable=True, active_history=True)  # 예상 금액 (원, app/money.py)
    expected_close: Mapped[date | None] = mapped_column(Date, nullable=True, active_history=True)  # 예상 수주일
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, active_history=True)  # 담당 (만들 때 기본은 만든 사람)
    next_step: Mapped[str] = mapped_column(String, default="", server_default="", active_history=True)  # 다음 할 일
    next_step_due: Mapped[date | None] = mapped_column(Date, nullable=True, active_history=True)
    close_reason: Mapped[str] = mapped_column(String, default="", server_default="", active_history=True)  # 수주·실패 사유 코드 (ontology.close_reasons)
    close_note: Mapped[str] = mapped_column(Text, default="", server_default="")
    # '27 목표 (2026-12-15): 수주 확정 = 수주 품의 결재. 집계는 app/goals.py 한 곳. 배분 칸은 두지 않는다 (수주 전부가 재계실적)
    won_approved_on: Mapped[date | None] = mapped_column(Date, nullable=True, active_history=True)  # 수주 품의 결재일 (이 날이 든 해에 센다)
    won_amount: Mapped[int | None] = mapped_column(Integer, nullable=True, active_history=True)  # 수주 확정 금액 (원, 결재된 품의의 금액)
    won_approval_ref: Mapped[str] = mapped_column(String, default="", server_default="")  # 품의 근거 (문서 이름·번호 메모)
    joint_win: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", active_history=True)  # 공동 수주 표시
    joint_with: Mapped[str] = mapped_column(String, default="", server_default="", active_history=True)  # 함께 수주한 곳 (부서·영업채널 이름)
    # 수주한 솔루션(`won_solutions`)을 남겼는가 (2027-01-01, ontology.WON_SOLUTION_STATES). 비어 있으면 안 적은 것이다 (옛 기록은 짐작해 채우지 않는다)
    won_solutions_state: Mapped[str | None] = mapped_column(String, nullable=True, active_history=True)
    won_solutions_saved = False  # 이번에 저장하는 중인가 (칸이 아니다: `won_solutions.save` 가 켜고 guards 가 이력을 남긴 뒤 끈다)
    # 이 영업기회가 나온 바깥 정보 (2027-01-01, app/opportunity_sources.py): 유형 코드 "bid_notice"·"dept_opportunity" 와 그 번호. 직접 만들었거나 옛 기록이면 비어 있다
    source_type: Mapped[str | None] = mapped_column(String, nullable=True)
    source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 응용 수준 키 (유형이 둘이라 제약이 없다)

    @property
    def business_type_codes(self) -> list[str]:
        return ontology.clean_business_types(self.business_types)

    customer: Mapped[Customer] = relationship(back_populates="opportunities")
    bm: Mapped[BM | None] = relationship(back_populates="opportunities")
    project: Mapped[Project | None] = relationship()
    solutions: Mapped[list[Solution]] = relationship(secondary=opportunity_solutions, back_populates="opportunities")
    won_solutions: Mapped[list[Solution]] = relationship(secondary=opportunity_won_solutions)  # 수주한 솔루션 (R64). `won_solutions_state` 와 함께 읽는다
    activities: Mapped[list[Activity]] = relationship(secondary=activity_opportunities, back_populates="opportunities")
    proposals: Mapped[list[Proposal]] = relationship(back_populates="opportunity")
    contracts: Mapped[list[Contract]] = relationship(secondary="opportunity_contracts", back_populates="opportunities")  # 관련 계약 (R61, 2026-12-21)
    stage_changes: Mapped[list[OpportunityStageChange]] = relationship(
        back_populates="opportunity", cascade="all, delete-orphan", passive_deletes=True, order_by="OpportunityStageChange.changed_at",
    )
    owner: Mapped[User | None] = relationship(foreign_keys=[owner_user_id])
    contacts: Mapped[list[Contact]] = relationship(secondary=opportunity_contacts, back_populates="opportunities", order_by="Contact.id")
    field_changes: Mapped[list[OpportunityFieldChange]] = relationship(
        back_populates="opportunity", cascade="all, delete-orphan", passive_deletes=True, order_by="OpportunityFieldChange.id",
    )
    checks: Mapped[list[OpportunityCheck]] = relationship(back_populates="opportunity", cascade="all, delete-orphan", passive_deletes=True)
    insights: Mapped[list[OpportunityInsight]] = relationship(
        back_populates="opportunity", cascade="all, delete-orphan", passive_deletes=True, order_by="OpportunityInsight.id",
    )


class DeptOpportunity(Stamped, Base):
    """본부 영업기회: 사업부서가 SAP 로 관리하는 남의 건 (주간 엑셀로 맞춘다). TF 영업기회(`Opportunity`)와 섞지 않는다.
    솔박스가 더하는 것은 업셀링 후보 솔루션·활동 기록 연결·메모·검토 상태뿐이다."""

    __tablename__ = "dept_opportunities"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String, unique=True)  # 영업기회 관리코드 (맞추는 열쇠)
    name: Mapped[str] = mapped_column(String, default="")
    dept: Mapped[str] = mapped_column(String, default="", index=True)  # 소관부서 (본부)
    team: Mapped[str] = mapped_column(String, default="")  # 영업부서명
    category: Mapped[str] = mapped_column(String, default="", index=True)  # 사업분류
    status_raw: Mapped[str] = mapped_column(String, default="")  # 상태 원문
    status_bucket: Mapped[str] = mapped_column(String, default="open", index=True)  # open / won / dropped (ontology.dept_opp_bucket)
    progress: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 진행률 %
    amount: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 예상 금액 (원)
    won_amount: Mapped[int | None] = mapped_column(Integer, nullable=True)
    expected_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    won_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    owner: Mapped[str] = mapped_column(String, default="")  # 담당자 이름 글
    client: Mapped[str] = mapped_column(String, default="")  # 발주처명 글
    participation: Mapped[str] = mapped_column(String, default="")
    remark: Mapped[str] = mapped_column(Text, default="")
    source_updated: Mapped[date | None] = mapped_column(Date, nullable=True)  # 엑셀의 최종 수정일
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)  # 최근 엑셀에 있는 건
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id", ondelete="SET NULL"), nullable=True, index=True)  # R58
    review_status: Mapped[str] = mapped_column(String, default="unreviewed")  # ontology.DEPT_OPP_REVIEW
    memo: Mapped[str] = mapped_column(Text, default="")
    ai_suggestions: Mapped[list] = mapped_column(JSON, default=list)  # AI 매칭 초안 (사람이 골라 저장하기 전까지)
    ai_job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    ai_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    customer: Mapped[Customer | None] = relationship()
    candidates: Mapped[list[DeptOppSolution]] = relationship(
        back_populates="dept_opportunity", cascade="all, delete-orphan", passive_deletes=True, order_by="DeptOppSolution.created_at",
    )
    activities: Mapped[list[Activity]] = relationship(secondary=activity_dept_opportunities, back_populates="dept_opportunities")


class DeptOppSolution(Base):
    """업셀링 후보 (R56): 본부 영업기회에 붙일 우리 솔루션과 이유 한 줄. source 는 ai / manual 같은 만든 곳 글."""

    __tablename__ = "dept_opportunity_solutions"

    dept_opportunity_id: Mapped[int] = mapped_column(ForeignKey("dept_opportunities.id", ondelete="CASCADE"), primary_key=True)
    solution_id: Mapped[int] = mapped_column(ForeignKey("solutions.id", ondelete="CASCADE"), primary_key=True)
    reason: Mapped[str] = mapped_column(String, default="")
    source: Mapped[str] = mapped_column(String, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)

    dept_opportunity: Mapped[DeptOpportunity] = relationship(back_populates="candidates")
    solution: Mapped[Solution] = relationship(back_populates="dept_candidates")


class DeptOpportunityImport(Base):
    """주간 엑셀 올리기 한 번의 결과 (건수·바뀐 건 목록·자동 브리핑)."""

    __tablename__ = "dept_opportunity_imports"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    filename: Mapped[str] = mapped_column(String, default="")
    total: Mapped[int] = mapped_column(Integer, default=0)
    created: Mapped[int] = mapped_column(Integer, default=0)
    updated: Mapped[int] = mapped_column(Integer, default=0)
    removed: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    changes: Mapped[list] = mapped_column(JSON, default=list)
    briefing: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    briefing_job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    briefing_error: Mapped[str] = mapped_column(String, default="")


class DeptOppThemeRun(Base):
    """업셀링 테마·공백 발굴 AI 실행 한 번."""

    __tablename__ = "dept_opp_theme_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sent: Mapped[int] = mapped_column(Integer, default=0)
    dropped: Mapped[int] = mapped_column(Integer, default=0)
    themes: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str] = mapped_column(String, default="")


class OpportunityStageChange(Base):
    """영업기회 단계가 바뀐 기록 한 줄 (만들 때는 from_stage 가 빈 글자). guards._stamp_changes 가 남긴다. 팀 업무 보고가 기간별로 센다."""

    __tablename__ = "opportunity_stage_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("opportunities.id", ondelete="CASCADE"), index=True)
    from_stage: Mapped[str] = mapped_column(String, default="")
    to_stage: Mapped[str] = mapped_column(String)
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    changed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    source: Mapped[str] = mapped_column(String, default="", server_default="")  # "ai" = AI 단계 제안을 반영 (영업 B). 옛 DB 는 migrate 가 칸을 더한다
    evidence: Mapped[str] = mapped_column(Text, default="", server_default="")

    opportunity: Mapped[Opportunity] = relationship(back_populates="stage_changes")


class OpportunityFieldChange(Base):
    """영업기회 진행 칸이 바뀐 기록 한 줄 (영업 A 단계, Salesforce 필드 이력). guards._stamp_report_dates 가 남긴다.
    값은 저장값을 글로: 날짜 ISO, 정수 글, 없음은 빈 글. source 는 빈 글 = 사람, "ai" = AI 제안을 반영 (B 단계)."""

    __tablename__ = "opportunity_field_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("opportunities.id", ondelete="CASCADE"), index=True)
    field: Mapped[str] = mapped_column(String)
    old_value: Mapped[str] = mapped_column(Text, default="")
    new_value: Mapped[str] = mapped_column(Text, default="")
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    changed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    source: Mapped[str] = mapped_column(String, default="", server_default="")
    evidence: Mapped[str] = mapped_column(Text, default="", server_default="")  # AI 제안을 반영한 줄의 근거 문장 (영업 B). 옛 DB 는 migrate 가 칸을 더한다

    opportunity: Mapped[Opportunity] = relationship(back_populates="field_changes")


class OpportunityWonSolutionChange(Base):
    """수주한 솔루션(R64)을 남기거나 고친 저장 한 번 (2027-01-01). guards 가 단계 이력과 같은 때로 남긴다.
    값은 "남긴 방식:솔루션 번호들"(예: picked:3,7), 안 적은 것은 빈 글 (`won_solutions.parse`). 이름은 넣지 않는다."""

    __tablename__ = "opportunity_won_solution_changes"
    field = "won_solutions"  # `history.differs` 가 묶는 이름 (칸이 아니다)

    id: Mapped[int] = mapped_column(primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("opportunities.id", ondelete="CASCADE"), index=True)
    old_value: Mapped[str] = mapped_column(Text, default="", server_default="")
    new_value: Mapped[str] = mapped_column(Text, default="", server_default="")
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    changed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class OpportunityCheck(Base):
    """영업기회의 확인한 항목 한 줄 (영업 B, 항목 목록은 ontology.OPPORTUNITY_CHECKLIST). 체크를 풀면 줄을 지운다.
    줄이 생기거나 지워지면 guards 가 필드 이력(field="check")을 남긴다."""

    __tablename__ = "opportunity_checks"
    __table_args__ = (UniqueConstraint("opportunity_id", "item", name="ux_opportunity_checks_item"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("opportunities.id", ondelete="CASCADE"), index=True)
    item: Mapped[str] = mapped_column(String)
    checked_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    checked_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    source: Mapped[str] = mapped_column(String, default="", server_default="")  # 빈 글 = 사람, "ai" = AI 제안 반영
    evidence: Mapped[str] = mapped_column(Text, default="", server_default="")

    opportunity: Mapped[Opportunity] = relationship(back_populates="checks")
    checked_by: Mapped[User | None] = relationship()


class OpportunityInsight(Base):
    """AI 분석 한 번의 결과 (영업 B): 브리핑과 제안 목록. 화면은 영업기회마다 최신 줄만 쓴다. JSON 칸은 새 값을 대입한다."""

    __tablename__ = "opportunity_insights"

    id: Mapped[int] = mapped_column(primary_key=True)
    opportunity_id: Mapped[int] = mapped_column(ForeignKey("opportunities.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    briefing: Mapped[dict] = mapped_column(JSON, default=dict)
    suggestions: Mapped[list] = mapped_column(JSON, default=list)
    basis: Mapped[dict] = mapped_column(JSON, default=dict)

    opportunity: Mapped[Opportunity] = relationship(back_populates="insights")


class Solution(Stamped, Origin, Base):
    __tablename__ = "solutions"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    summary: Mapped[str] = mapped_column(String, default="")
    description: Mapped[str] = mapped_column(String, default="")
    partner_id: Mapped[int | None] = mapped_column(ForeignKey("partners.id"), nullable=True)
    stage: Mapped[str] = mapped_column(String, default=ontology.STAGE_DEFAULT, active_history=True)
    usage_direction: Mapped[str] = mapped_column(String, default="")
    applicable_types: Mapped[str] = mapped_column(String, default="")
    tags: Mapped[str] = mapped_column(String, default="")  # 쉼표 구분
    origin_item: Mapped[str | None] = mapped_column(String, nullable=True)  # 리서치에서 등록했다면 보고서 안의 위치 ("suggestion:3", "trend:1")
    field_id: Mapped[int | None] = mapped_column(ForeignKey("solution_fields.id"), nullable=True)  # 솔루션 분야 (선택, 비면 "분야 미지정"). 베타 AD
    candidate_since: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # 리서치 자료가 된 때 (있으면 솔루션이 아니라 리서치 자료, app/candidates.py)
    candidate_shelved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # 리서치 자료를 보관한 때 (비면 쓰는 자료, app/research_materials.py)
    candidate_memo: Mapped[str] = mapped_column(Text, default="", server_default="")  # 리서치 자료에 사람이 덧붙인 메모

    partner: Mapped[Partner | None] = relationship(back_populates="solutions")
    field: Mapped[SolutionField | None] = relationship(back_populates="solutions")
    business_types: Mapped[list[SolutionBusinessType]] = relationship(  # 가능한 사업방식 (0..3) 과 방식별 메모. 베타 Y
        back_populates="solution", cascade="all, delete-orphan", passive_deletes=True,
    )

    @property
    def business_type_rows(self) -> list[SolutionBusinessType]:
        """가능한 사업방식 줄들, 정의된 순서(구축형·임대형·투자형)로."""
        order = list(ontology.BUSINESS_TYPES)
        return sorted((r for r in self.business_types if r.business_type in order), key=lambda r: order.index(r.business_type))

    @property
    def business_type_codes(self) -> list[str]:
        return [r.business_type for r in self.business_type_rows]
    files: Mapped[list[SolutionFile]] = relationship(
        back_populates="solution", cascade="all, delete-orphan"
    )
    changes: Mapped[list[SolutionChange]] = relationship(  # 발굴 단계 이력 (2026-12-02)
        back_populates="solution", cascade="all, delete-orphan", passive_deletes=True, order_by="SolutionChange.id")
    activities: Mapped[list[Activity]] = relationship(
        secondary=activity_solutions, back_populates="solutions"
    )
    proposals: Mapped[list[Proposal]] = relationship(
        secondary=proposal_solutions, back_populates="solutions"
    )
    bms: Mapped[list[BM]] = relationship(secondary=bm_solutions, back_populates="solutions")
    opportunities: Mapped[list[Opportunity]] = relationship(secondary=opportunity_solutions, back_populates="solutions")
    dept_candidates: Mapped[list[DeptOppSolution]] = relationship(
        back_populates="solution", cascade="all, delete-orphan", passive_deletes=True,
    )  # 이 솔루션을 업셀링 후보로 붙인 본부 영업기회 줄 (R56)


class CandidateItem(Base):
    """리서치 자료가 나온 조사 항목 (표 `candidate_items`, 2026-12-31): 같은 자료에 묶은 다른 조사의 항목, 그리고 조사를 지우기 전에 떠 둔 원래 항목.
    자료를 처음 만든 항목은 `solutions.origin_*` 에 있고 여기 적지 않는다. `report_id` 는 제약 없는 번호이고 조사를 지우면 비운다 (글은 `data` 에 남는다)."""

    __tablename__ = "candidate_items"
    __table_args__ = (UniqueConstraint("report_id", "item_key", name="ux_candidate_items_item"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    solution_id: Mapped[int] = mapped_column(ForeignKey("solutions.id", ondelete="CASCADE"), index=True)
    report_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    item_key: Mapped[str] = mapped_column(String, default="")  # "suggestion:3" / "trend:1"
    area: Mapped[str] = mapped_column(String, default="")  # suggest / market / tech / policy
    day: Mapped[date | None] = mapped_column(Date, nullable=True)  # 조사한 날
    data: Mapped[dict] = mapped_column(JSON, default=dict)  # 그때의 항목 글 {"title", "body", "reason", "sources", "flag"}
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)
    created_by_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class SolutionField(Base):
    """솔루션 분야: 관리자가 고치는 목록 (표 `solution_fields`, 베타 AD). 값이 코드 목록이 아니라 데이터다.
    `active` 가 거짓이면 새로 고를 수 없지만 이미 붙은 솔루션은 그대로 가진다. 쓰는 솔루션이 없을 때만 지울 수 있다."""

    __tablename__ = "solution_fields"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    solutions: Mapped[list[Solution]] = relationship(back_populates="field")


class SolutionBusinessType(Base):
    """솔루션이 지원하는 사업방식 한 줄 (연결 표 `solution_business_types`, 기본키는 두 열). 방식마다 짧은 메모를 붙일 수 있다 (예: "투자형은 100kW 이상만").
    솔루션을 지우면 함께 지워진다. 이 줄이 바뀌면 솔루션의 고친 표시(`updated_at`)도 오른다 (`app/guards.py`)."""

    __tablename__ = "solution_business_types"

    solution_id: Mapped[int] = mapped_column(ForeignKey("solutions.id", ondelete="CASCADE"), primary_key=True)
    business_type: Mapped[str] = mapped_column(String, primary_key=True)  # ontology.BUSINESS_TYPES 의 코드
    memo: Mapped[str] = mapped_column(String, default="")

    solution: Mapped[Solution] = relationship(back_populates="business_types")


class SolutionFile(Stamped, Base):
    __tablename__ = "solution_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    solution_id: Mapped[int] = mapped_column(ForeignKey("solutions.id"))
    original_name: Mapped[str] = mapped_column(String, default="")
    stored_name: Mapped[str] = mapped_column(String, default="")
    kind: Mapped[str] = mapped_column(String, default=ontology.FILE_KIND_DEFAULT)
    extract_status: Mapped[str] = mapped_column(String, default="")  # ok / failed / unsupported / drm
    size: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str | None] = mapped_column(String, nullable=True)  # 파일 내용의 해시 (새로 올린 것만 채운다. 옛 파일은 비교할 때 한 번 채운다)

    solution: Mapped[Solution] = relationship(back_populates="files")


class Activity(Stamped, Origin, Base):
    __tablename__ = "activities"
    __table_args__ = (Index("ix_activities_team_chat", "id", sqlite_where=text("from_team_chat IS 1")),)  # 팀 대화에서 나온 일만 (읽을 때마다 빼는 번호, app/visibility.py)

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String, default=ontology.ACTIVITY_KIND_DEFAULT)
    date: Mapped[date | None] = mapped_column(Date, nullable=True)
    title: Mapped[str] = mapped_column(String, default="")
    raw_text: Mapped[str] = mapped_column(Text)
    summary_md: Mapped[str] = mapped_column(Text, default="")
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True)  # 팀 공유 기록의 팀 (만들 때 만든 사람의 팀, guards 가 채운다. 비면 모두가 본다: app/visibility.py)
    from_team_chat: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")  # 팀 대화의 후속 조치를 모아 두는 기록 (그 팀 사람만 보고 AI 는 읽지 않는다: app/visibility.py. 대화가 지워져도 남아야 해서 활동 기록 쪽에 둔다)
    # 받은 메모를 AI 가 회의록으로 정리해 저장한 기록 (2026-12-31, app/minutes.py): "" 해당 없음 / pending 확인 전 / done 확인함 / kept 원문만 (ontology.ACTIVITY_REVIEWS)
    review_state: Mapped[str] = mapped_column(String, default="", server_default="")
    review_draft: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True, deferred=True)  # 확인 전에만: AI 정리안(후속 조치·니즈·새 이름). "확인함"에서 고른 것만 저장하고 비운다
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # 옛 JSON 열 (물리 열 이름 follow_ups / demand_signals 그대로). 단위 2 이후 읽지도 쓰지도 않는다: 복사 이관(migrate.copy_activity_json)만 읽는다.
    # 후속 조치·고객 니즈는 follow_ups / customer_needs 표(아래 `follow_ups`·`needs` 관계)에 있다.
    # 읽지 않는 열이라 ORM 은 처음부터 불러오지 않는다 (deferred): 목록·홈이 활동 기록을 읽을 때마다 JSON 을 풀던 시간을 던다 (속도 개선 2026-12-10)
    legacy_follow_ups: Mapped[list] = mapped_column("follow_ups", JSON, default=list, deferred=True, deferred_group="legacy")
    legacy_demand_signals: Mapped[list] = mapped_column("demand_signals", JSON, default=list, deferred=True, deferred_group="legacy")

    follow_ups: Mapped[list[FollowUp]] = relationship(
        back_populates="activity", cascade="all, delete-orphan", passive_deletes=True,
        order_by="(FollowUp.position, FollowUp.id)",
    )
    # 니즈는 활동 기록에서 빠지거나 활동 기록이 지워져도 남을 수 있다 (손대지 않은 줄만 지운다: app/needs.py). DB 는 SET NULL
    needs: Mapped[list[CustomerNeed]] = relationship(
        back_populates="activity", cascade="save-update, merge", passive_deletes=True,
        order_by="(CustomerNeed.position, CustomerNeed.id)",
    )
    solutions: Mapped[list[Solution]] = relationship(
        secondary=activity_solutions, back_populates="activities"
    )
    customers: Mapped[list[Customer]] = relationship(secondary=activity_customers)
    projects: Mapped[list[Project]] = relationship(secondary=activity_projects)
    partners: Mapped[list[Partner]] = relationship(secondary=activity_partners)
    opportunities: Mapped[list[Opportunity]] = relationship(secondary=activity_opportunities, back_populates="activities")
    dept_opportunities: Mapped[list[DeptOpportunity]] = relationship(secondary=activity_dept_opportunities, back_populates="activities")
    contacts: Mapped[list[Contact]] = relationship(secondary=activity_contacts, back_populates="activities", order_by="Contact.id")


def activity_light():
    """활동 기록을 목록·카드로 많이 읽을 때 원문·정리본(긴 글)은 빼고 읽는 질의 옵션 (속도 개선 2026-12-10).
    빼 둔 칸도 열면 그때 읽히므로(세션이 열려 있는 동안) 동작은 같다. 여러 줄의 정리본이 필요하면 `load_summaries` 로 한 번에 채운다."""
    from sqlalchemy.orm import defer

    return (defer(Activity.raw_text), defer(Activity.summary_md))


def load_summaries(db, activities) -> None:
    """`activity_light` 로 읽은 활동 기록들의 정리본(`summary_md`)을 질의 한 번으로 채운다 (목록 한 쪽의 요약 줄)."""
    from sqlalchemy import inspect as sa_inspect, select
    from sqlalchemy.orm.attributes import set_committed_value

    todo = {a.id: a for a in activities if "summary_md" in sa_inspect(a).unloaded}
    if todo:
        for aid, text in db.execute(select(Activity.id, Activity.summary_md).where(Activity.id.in_(list(todo)))):
            set_committed_value(todo[aid], "summary_md", text)


class ActivityTranscript(Base):
    """받은 메모로 만든 활동 기록의 원문(전사록). 기록한 사람만 읽는다 (사용자 결정 2026-12-31): 관리자·"다른 팀 기록 보기"도 못 본다.
    `activities.raw_text` 와 따로 두어 검색·내보내기·지식 사본·글 이력·AI 가 읽는 곳에 원문이 섞이지 않게 한다. 읽는 곳은 `app.minutes.transcript_for` 하나.
    이 줄이 있는 기록만 해당한다: 이 표가 생기기 전의 활동 기록은 원문이 `raw_text` 에 그대로 있다."""

    __tablename__ = "activity_transcripts"

    activity_id: Mapped[int] = mapped_column(ForeignKey("activities.id", ondelete="CASCADE"), primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)


class FollowUp(Base):
    """활동 기록에서 나온 할 일 한 줄. 활동 기록을 지우면 함께 지워진다."""

    __tablename__ = "follow_ups"

    id: Mapped[int] = mapped_column(primary_key=True)
    activity_id: Mapped[int] = mapped_column(ForeignKey("activities.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)  # 활동 기록 안의 순서
    task: Mapped[str] = mapped_column(Text)
    owner: Mapped[str] = mapped_column(String, default="")  # 담당 (쓴 그대로)
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    due: Mapped[date | None] = mapped_column(Date, nullable=True)
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    done_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # 완료로 바뀐 때 (guards._stamp_changes 가 채운다). 팀 업무 보고가 기간별로 센다
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), default=datetime.now, onupdate=datetime.now
    )

    activity: Mapped[Activity] = relationship(back_populates="follow_ups")
    owner_user: Mapped[User | None] = relationship()


class CustomerNeed(Stamped, Base):
    """고객의 필요 한 줄 (옛 "수요 단서"). 활동 기록에서 나오거나 고객니즈 화면에서 직접 추가한다 (2026-11-27).
    활동 기록을 지우거나 활동 기록 폼에서 줄을 빼도 손댄 니즈는 남는다 (`app/needs.py`)."""

    __tablename__ = "customer_needs"

    id: Mapped[int] = mapped_column(primary_key=True)
    activity_id: Mapped[int | None] = mapped_column(ForeignKey("activities.id", ondelete="SET NULL"), nullable=True, index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    customer_name: Mapped[str] = mapped_column(String, default="")  # 고객 (쓴 그대로)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id", ondelete="SET NULL"), nullable=True, index=True)
    content: Mapped[str] = mapped_column(Text)
    # 이 니즈가 묶인 영업기회 (R26). 단위 2 에서 만든 외래 키 제약 없는 번호 열을 그대로 쓴다 (SQLite 는 열에 제약을 나중에 붙일 수 없다):
    # 한 니즈는 영업기회 하나에만, 같은 고객의 니즈만 묶는 규칙과 영업기회를 지울 때 비우는 일은 app/opportunities.py 가 지킨다
    opportunity_id: Mapped[int | None] = mapped_column(Integer, nullable=True, active_history=True)
    # 저장하는 상태 (ontology.NEED_STATUSES 중 사람이 고르는 넷). 보이는 상태는 영업기회에 묶였으면 "영업기회로 만듦" (needs.effective_status)
    status: Mapped[str] = mapped_column(String, default="new", server_default="new", active_history=True)
    field_id: Mapped[int | None] = mapped_column(ForeignKey("solution_fields.id", ondelete="SET NULL"), nullable=True, index=True)  # 분야 (솔루션 분야를 같이 쓴다)
    memo: Mapped[str] = mapped_column(Text, default="", server_default="")

    activity: Mapped[Activity | None] = relationship(back_populates="needs")
    field: Mapped[SolutionField | None] = relationship()
    customer: Mapped[Customer | None] = relationship()
    changes: Mapped[list[CustomerNeedChange]] = relationship(  # 상태·영업기회 이력 (2026-12-02)
        back_populates="need", cascade="all, delete-orphan", passive_deletes=True, order_by="CustomerNeedChange.id")


class _FieldChange:
    """칸 이력 한 줄의 공통 칸 (BM·솔루션·고객 니즈 이력, 2026-12-02). 값은 코드 그대로 글로 (빈 글 = 없음). guards 가 flush 때 남긴다."""

    id: Mapped[int] = mapped_column(primary_key=True)
    field: Mapped[str] = mapped_column(String)
    old_value: Mapped[str] = mapped_column(Text, default="")
    new_value: Mapped[str] = mapped_column(Text, default="")
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    changed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    source: Mapped[str] = mapped_column(String, default="", server_default="")  # 빈 글 = 사람, "ai" = AI 제안을 반영, "merge" = 합치기


class TextChange(Base):
    """자유 글 칸을 고친 기록 한 줄 (2026-12-02, ontology.TEXT_HISTORY_FIELDS). `app/history.py` 의 `stamp_text` 가 flush 때 남긴다.
    옛 글과 새 글을 함께 (길면 잘라서). 대상 번호는 제약 없는 응용 수준 키라 기록을 지워도 남는다 (삭제 기록과 함께 본다)."""

    __tablename__ = "text_changes"
    __table_args__ = (Index("ix_text_changes_target", "target_type", "target_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    target_type: Mapped[str] = mapped_column(String)
    target_id: Mapped[int] = mapped_column(Integer)
    field: Mapped[str] = mapped_column(String)
    old_value: Mapped[str] = mapped_column(Text, default="")
    new_value: Mapped[str] = mapped_column(Text, default="")
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    changed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    source: Mapped[str] = mapped_column(String, default="", server_default="")  # 빈 글 = 사람, "ai" = AI 제안을 반영, "merge" = 합치기


class DeletionLog(Base):
    """기록을 지운 흔적 한 줄 (2026-12-02). `app/deletions.py` 가 flush 전에 남긴다 (지운 대상 유형은 ontology.DELETION_TRACKED).
    지운 때의 이름과 칸 값(긴 글은 잘라서, 비밀 칸은 빼고)을 남긴다. 되살리기는 하지 않는다 (참고·감사용, 관리 › 삭제 기록)."""

    __tablename__ = "deletion_logs"
    __table_args__ = (Index("ix_deletion_logs_target", "target_type", "target_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    target_type: Mapped[str] = mapped_column(String)
    target_id: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String, default="")
    snapshot: Mapped[dict] = mapped_column(JSON, default=dict)
    deleted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    deleted_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    with_parent: Mapped[str] = mapped_column(String, default="", server_default="")  # 다른 기록을 지울 때 함께 지워졌으면 그 기록 ("solution:3"), 합치기로 사라졌으면 "merged:customer:5"


class LinkChange(Base):
    """N:M 연결을 잇거나 푼 기록 한 줄 (2026-12-02). `app/link_history.py` 가 flush 뒤에 남긴다.
    a 쪽은 관계 정의(ontology.RELATIONS)의 출발 유형, b 쪽은 도착 유형. 대상 번호는 제약 없는 응용 수준 키라 기록을 지워도 남는다
    (지운 기록은 화면에서 "(지운 …)"으로 보인다)."""

    __tablename__ = "link_changes"
    __table_args__ = (Index("ix_link_changes_a", "a_type", "a_id"), Index("ix_link_changes_b", "b_type", "b_id"))

    id: Mapped[int] = mapped_column(primary_key=True)
    relation: Mapped[str] = mapped_column(String)  # R4·R55 …
    a_type: Mapped[str] = mapped_column(String)
    a_id: Mapped[int] = mapped_column(Integer)
    b_type: Mapped[str] = mapped_column(String)
    b_id: Mapped[int] = mapped_column(Integer)
    action: Mapped[str] = mapped_column(String)  # added / removed (ontology.LINK_ACTIONS)
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    changed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    source: Mapped[str] = mapped_column(String, default="", server_default="")  # 빈 글 = 사람, "ai" = AI 제안을 반영


class SolutionChange(_FieldChange, Base):
    """솔루션 발굴 단계(ontology.HISTORY_FIELDS["solution"])가 바뀐 기록. 솔루션을 지우면 함께 지워진다."""

    __tablename__ = "solution_changes"
    solution_id: Mapped[int] = mapped_column(ForeignKey("solutions.id", ondelete="CASCADE"), index=True)
    solution: Mapped[Solution] = relationship(back_populates="changes")


class CustomerNeedChange(_FieldChange, Base):
    """고객 니즈의 상태·묶인 영업기회(ontology.HISTORY_FIELDS["customer_need"])가 바뀐 기록. 니즈를 지우면 함께 지워진다."""

    __tablename__ = "customer_need_changes"
    need_id: Mapped[int] = mapped_column(ForeignKey("customer_needs.id", ondelete="CASCADE"), index=True)
    need: Mapped[CustomerNeed] = relationship(back_populates="changes")


class AIJob(Base):
    __tablename__ = "ai_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String, default="")
    status: Mapped[str] = mapped_column(String, default=ontology.JOB_PENDING)
    priority: Mapped[int] = mapped_column(Integer, default=0)
    requester_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    input: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[str] = mapped_column(Text, default="")
    error_kind: Mapped[str] = mapped_column(String, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    progress: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # 구성안 만들기의 단계·장 번호·단계별 걸린 초 (`app/job_progress.py`). 제안 내용은 적지 않는다
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)  # 상단 줄 AI 상태가 "마지막으로 끝난 작업" 을 이 열로 찾는다

    @property
    def shown_error_kind(self) -> str:
        """화면에 보일 오류 종류: 서버 재시작으로 중단된 작업은 (옛 행이 `unknown` 으로 남아 있어도) `restart`."""
        if self.error_kind == "unknown" and self.error in ontology.RESTART_ERROR_TEXTS:
            return "restart"
        return self.error_kind


class Intake(Stamped, Base):
    """올리기 묶음: 한 번에 올린 파일들과 그 정리 상태."""

    __tablename__ = "intakes"

    id: Mapped[int] = mapped_column(primary_key=True)
    note: Mapped[str] = mapped_column(String, default="")
    status: Mapped[str] = mapped_column(String, default=ontology.INTAKE_STATUS_DEFAULT)  # uploaded / analyzing / ready / applying(저장 중) / applied / failed / discarded
    plan: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    result: Mapped[list] = mapped_column(JSON, default=list)  # 저장으로 만들어진 기록 [{"type", "id", "label"}]
    job_id: Mapped[int | None] = mapped_column(ForeignKey("ai_jobs.id"), nullable=True)
    error: Mapped[str] = mapped_column(Text, default="")
    applied_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    apply_token: Mapped[str | None] = mapped_column(String, nullable=True)  # 저장 중(applying)인 선점의 정체. 그 선점만 저장을 끝내거나 풀 수 있다
    source: Mapped[str] = mapped_column(String, default="", server_default="")  # "" = 파일을 올려 AI가 정리 / "cards" = 명함 파일 가져오기(파서가 정리안을 만들고 AI를 쓰지 않는다, 베타 AA)

    files: Mapped[list["IntakeFile"]] = relationship(
        back_populates="intake", cascade="all, delete-orphan", order_by="IntakeFile.id"
    )
    job: Mapped[AIJob | None] = relationship()


class IntakeFile(Base):
    __tablename__ = "intake_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    intake_id: Mapped[int] = mapped_column(ForeignKey("intakes.id"))
    original_name: Mapped[str] = mapped_column(String, default="")
    stored_name: Mapped[str] = mapped_column(String, default="")
    kind: Mapped[str] = mapped_column(String, default=ontology.INTAKE_FILE_KIND_DEFAULT)  # document / image / audio / other
    read_status: Mapped[str] = mapped_column(String, default="")  # ok / failed / unsupported / drm / needs_transcript / pending_transcript
    read_error: Mapped[str | None] = mapped_column(String, nullable=True)  # 읽지 못한 이유 (받아쓰기 실패 등, 화면에 보이는 한국어)
    progress: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 받아쓰기 진행 0~100
    size: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str | None] = mapped_column(String, nullable=True)  # 파일 내용의 해시 (새로 올린 것만 채운다. 옛 파일은 비교할 때 한 번 채운다)
    target_type: Mapped[str] = mapped_column(String, default="")
    target_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)

    intake: Mapped[Intake] = relationship(back_populates="files")


class Proposal(Stamped, Base):
    __tablename__ = "proposals"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String, default="")
    # 특정 고객 제안(target_kind='customer')은 고객이 필수이고, 여러 고객 제안(target_kind='group')은 고객이 비고 group_name 이 필수다 (응용 수준 규칙: app/proposals.py).
    # 옛 DB 의 NOT NULL 은 app/migrate.py 의 표 다시 만들기로 풀었다.
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id"), nullable=True)
    project_id: Mapped[int | None] = mapped_column("business_id", ForeignKey("businesses.id"), nullable=True)
    opportunity_id: Mapped[int | None] = mapped_column(ForeignKey("opportunities.id", ondelete="SET NULL"), nullable=True)  # 제안 건이 위한 영업기회
    request_memo: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String, default=ontology.PROPOSAL_STATUS_DEFAULT)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True)  # 팀 공유 기록의 팀 (만들 때 만든 사람의 팀, guards 가 채운다. 비면 모두가 본다: app/visibility.py)
    extra_solution_ids: Mapped[list] = mapped_column(JSON, default=list)
    directions: Mapped[list] = mapped_column(JSON, default=list)
    selected_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    outline: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    outline_updated_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    deck_name: Mapped[str] = mapped_column(String, default="")
    deck_built_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    deck_removed: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 마지막으로 만든 고객용 파일에서 뺀 줄 수 (사본 경로가 든 줄). 옛 제안 건은 비어 있다
    deck_quality: Mapped[list | None] = mapped_column(JSON, nullable=True)  # 마지막으로 만든 고객용 파일의 품질 검사 결과 (`deck_gates`). 옛 제안 건·검사 실패는 비어 있다
    active_job_id: Mapped[int | None] = mapped_column(ForeignKey("ai_jobs.id"), nullable=True)
    chat_from_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 이 번호 이하의 대화는 현재 방향의 것이 아니다
    target_kind: Mapped[str] = mapped_column(String, default=ontology.PROPOSAL_TARGET_DEFAULT)  # customer(특정 고객) / group(여러 고객). 만든 뒤 바꾸지 않는다
    group_name: Mapped[str] = mapped_column(String, default="")  # 여러 고객 제안의 대상 그룹 이름 (예: 전국 지자체)
    bm_id: Mapped[int | None] = mapped_column(ForeignKey("bms.id", ondelete="SET NULL"), nullable=True)  # 여러 고객 제안의 신규 사업 (BM)
    business_types: Mapped[str] = mapped_column(String, default="")  # 검토 사업방식 (0..3, 쉼표로 이은 코드). 만들 때 영업기회·BM 에서 가져오고 바꿀 수 있다. 베타 Y
    past_refs: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # AI 가 참고한 지난 제안과, 글에서 가려낼 이름의 기록 (번호만: app/past_proposals.py). 옛 제안 건은 비어 있다
    feasibility_done_on: Mapped[date | None] = mapped_column(Date, nullable=True)  # 사업성 검토 완료일 ('27 목표 제안사업 기획 건수, app/goals.py)
    source_type: Mapped[str | None] = mapped_column(String, nullable=True)  # 나온 곳의 종류 (비면 모름, app/record_sources.py)
    source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 그 기록의 번호 (직접 입력이거나 지워졌으면 비어 있다)

    @property
    def business_type_codes(self) -> list[str]:
        return ontology.clean_business_types(self.business_types)

    customer: Mapped[Customer | None] = relationship(back_populates="proposals")
    group_customers: Mapped[list[Customer]] = relationship(secondary=proposal_customers, back_populates="group_proposals", order_by="Customer.name")
    bm: Mapped[BM | None] = relationship(back_populates="proposals")
    project: Mapped[Project | None] = relationship(back_populates="proposals")
    opportunity: Mapped[Opportunity | None] = relationship(back_populates="proposals")
    solutions: Mapped[list[Solution]] = relationship(
        secondary=proposal_solutions, back_populates="proposals"
    )
    messages: Mapped[list[ProposalMessage]] = relationship(
        back_populates="proposal", cascade="all, delete-orphan", order_by="ProposalMessage.id"
    )
    active_job: Mapped[AIJob | None] = relationship(foreign_keys=[active_job_id])


class ProposalMessage(Base):
    __tablename__ = "proposal_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    proposal_id: Mapped[int] = mapped_column(ForeignKey("proposals.id"))
    role: Mapped[str] = mapped_column(String)  # user / assistant
    content: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)

    proposal: Mapped[Proposal] = relationship(back_populates="messages")


class Report(Stamped, Base):
    """팀 업무 보고 한 건: 한 팀·한 단위(일·주·월)·한 기간의 실적과 다음 기간 계획. 같은 팀·같은 단위·같은 시작일의 보고는 하나만 (팀이 빈 보고도 하나만).
    2026-12-11 팀 단위 보고: 옛 DB 의 (단위, 시작일) 유일 제약은 migrate.rebuild_reports_team 이 표를 다시 만들어 이 색인으로 바꾼다."""

    __tablename__ = "reports"
    id: Mapped[int] = mapped_column(primary_key=True)
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), nullable=True)  # 이 보고의 팀 (만들 때 정한다). 비면 팀이 정해지지 않은 보고
    unit: Mapped[str] = mapped_column(String, default=ontology.REPORT_UNIT_DEFAULT)  # day / week / month (ontology.REPORT_UNITS)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String, default=ontology.REPORT_STATUS_DEFAULT)  # draft / planning / confirmed (ontology.REPORT_STATUSES)
    summary_md: Mapped[str] = mapped_column(Text, default="")  # 실적 요약 글
    highlights_md: Mapped[str] = mapped_column(Text, default="")  # 이슈·건의
    section_notes: Mapped[dict] = mapped_column(JSON, default=dict)  # 구역별 보고 문구 {kpi, opps, proposals, check, plan, issues: [문장]}
    snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # 확정 때의 집계 결과 (확정 전에는 비어 있고 열 때마다 새로 센다)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    active_job_id: Mapped[int | None] = mapped_column(ForeignKey("ai_jobs.id"), nullable=True)
    chat_from_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 이 번호 이하의 대화는 지금 계획의 것이 아니다
    file_names: Mapped[dict] = mapped_column(JSON, default=dict)  # 형식 -> 마지막으로 만든 파일 이름
    files_built_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    plan_draft: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # AI가 낸 계획 초안 (사용자가 "이 초안 쓰기"를 눌러야 항목에 반영)
    direction: Mapped[str] = mapped_column(Text, default="")  # 계획 방향 한 줄

    messages: Mapped[list[ReportMessage]] = relationship(
        back_populates="report", cascade="all, delete-orphan", passive_deletes=True, order_by="ReportMessage.id"
    )
    plan_items: Mapped[list[ReportPlanItem]] = relationship(
        back_populates="report", cascade="all, delete-orphan", passive_deletes=True,
        foreign_keys="ReportPlanItem.report_id", order_by="(ReportPlanItem.position, ReportPlanItem.id)",
    )
    active_job: Mapped[AIJob | None] = relationship(foreign_keys=[active_job_id])


# 같은 팀·단위·시작일의 보고는 하나 (팀이 빈 보고끼리도 하나: SQLite 의 유일 색인은 NULL 을 서로 다르게 보므로 0 으로 바꿔 비교한다)
Index("ux_reports_team_unit_period", func.coalesce(Report.team_id, 0), Report.unit, Report.period_start, unique=True)


class ReportMessage(Base):
    """업무 보고의 계획 대화 한 줄 (제안 대화와 같은 모양)."""

    __tablename__ = "report_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String)  # user / assistant
    content: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)

    report: Mapped[Report] = relationship(back_populates="messages")


class ReportPlanItem(Base):
    """업무 보고가 세운 계획 항목 한 줄. 다음 보고가 점검한다 (result·checked_in_report_id).
    고객·영업기회·프로젝트를 지우면 연결만 비워진다 (항목 글은 남는다). 한 항목은 한 번만 다음 계획으로 넘어간다 (carried_from_id 유일)."""

    __tablename__ = "report_plan_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("reports.id", ondelete="CASCADE"), index=True)  # 이 계획을 세운 보고
    position: Mapped[int] = mapped_column(Integer, default=0)
    task: Mapped[str] = mapped_column(Text)
    owner: Mapped[str] = mapped_column(String, default="")  # 담당 (쓴 그대로)
    due: Mapped[date | None] = mapped_column(Date, nullable=True)
    note: Mapped[str] = mapped_column(String, default="")
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id", ondelete="SET NULL"), nullable=True)
    opportunity_id: Mapped[int | None] = mapped_column(ForeignKey("opportunities.id", ondelete="SET NULL"), nullable=True)
    project_id: Mapped[int | None] = mapped_column("business_id", ForeignKey("businesses.id", ondelete="SET NULL"), nullable=True)
    result: Mapped[str] = mapped_column(String, default="")  # 점검 결과 (ontology.PLAN_RESULTS, 빈 값 = 아직 점검 안 함)
    result_note: Mapped[str] = mapped_column(String, default="")
    checked_in_report_id: Mapped[int | None] = mapped_column(ForeignKey("reports.id", ondelete="SET NULL"), nullable=True)  # 점검한 보고
    carried_from_id: Mapped[int | None] = mapped_column(ForeignKey("report_plan_items.id", ondelete="SET NULL"), nullable=True, unique=True)  # 넘어온 원래 항목
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), default=datetime.now, onupdate=datetime.now
    )

    report: Mapped[Report] = relationship(back_populates="plan_items", foreign_keys=[report_id])
    customer: Mapped[Customer | None] = relationship()
    opportunity: Mapped[Opportunity | None] = relationship()
    project: Mapped[Project | None] = relationship()


class ResearchTopic(Stamped, Base):
    __tablename__ = "research_topics"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    keywords: Mapped[str] = mapped_column(String, default="")
    area: Mapped[str] = mapped_column(String)  # market / tech / policy
    is_active: Mapped[bool] = mapped_column(default=True)


class ResearchRun(Base):
    __tablename__ = "research_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    slot: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # 예약 실행이 맡은 예정 시각
    trigger: Mapped[str] = mapped_column(String)  # schedule / manual / question(질문 리서치 의뢰)
    status: Mapped[str] = mapped_column(String, default=ontology.JOB_RUNNING)  # running / done / partial / failed
    requester_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    reports: Mapped[list[ResearchReport]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="ResearchReport.id"
    )


class ResearchReport(Base):
    __tablename__ = "research_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("research_runs.id"))
    kind: Mapped[str] = mapped_column(String)  # area / suggest / question
    area: Mapped[str] = mapped_column(String, default="")
    title: Mapped[str] = mapped_column(String, default="")
    trends: Mapped[list] = mapped_column(JSON, default=list)
    insights: Mapped[list] = mapped_column(JSON, default=list)
    suggestions: Mapped[list] = mapped_column(JSON, default=list)
    request: Mapped[dict] = mapped_column(JSON, default=dict)  # 질문 리서치(kind="question")의 의뢰 {"topic", "questions", "due", "via"}
    answers: Mapped[list] = mapped_column(JSON, default=list)  # 질문 리서치의 질문별 답 [{"question", "answer", "sources", "unverified", "needs_check"}]
    job_id: Mapped[int | None] = mapped_column(ForeignKey("ai_jobs.id"), nullable=True)
    status: Mapped[str] = mapped_column(String, default=ontology.JOB_PENDING)  # pending / done / failed
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)

    run: Mapped[ResearchRun] = relationship(back_populates="reports")


class MaterialUse(Base):
    """리서치 자료가 쓰인 곳 한 줄: 자료 하나와 쓰는 기록 하나 (2026-12-31, `app/materials.py`). 사람이 붙인 것과 AI 가 근거로 인용한 것을 한 줄에 함께 적는다.
    대상 번호는 유형이 여럿이라 제약 없는 응용 수준 키다: 대상을 지우면 `materials` 의 flush 처리기가 이 줄도 지운다."""

    __tablename__ = "material_uses"
    __table_args__ = (UniqueConstraint("solution_id", "target_type", "target_id", name="uq_material_uses"), Index("ix_material_uses_target", "target_type", "target_id"))

    id: Mapped[int] = mapped_column(primary_key=True)
    solution_id: Mapped[int] = mapped_column(ForeignKey("solutions.id", ondelete="CASCADE"), index=True)  # 리서치 자료 (solutions.candidate_since 가 있는 줄)
    target_type: Mapped[str] = mapped_column(String)  # ontology.MATERIAL_TARGETS
    target_id: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(Text, default="", server_default="")  # 붙인 이유 (본부 영업기회에 반영한 업셀링 포인트의 글)
    attached_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # 사람이 붙인 때
    attached_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    cited_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # AI 가 근거로 인용한 때
    cited_places: Mapped[list] = mapped_column(JSON, default=list)  # 인용한 자리 ["방향 1", "구성안 3쪽"]. 새 list 를 대입한다
    excluded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # 사람이 이 기록에서 뺀 때 (AI 가 저절로 다시 고르지 않는다)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[dict | None] = mapped_column(JSON, nullable=True)


# ======================================================================================
# AI 코워크 ①: 사업 방향·과제 공간 (설계 docs/superpowers/specs/2026-11-26-ai-cowork-design.md)
# ======================================================================================

def _initiative_link(name: str, col: str, target: str) -> Table:
    return Table(
        name, Base.metadata,
        Column("initiative_id", ForeignKey("initiatives.id", ondelete="CASCADE"), primary_key=True),
        Column(col, ForeignKey(f"{target}.id", ondelete="CASCADE"), primary_key=True),
    )


initiative_solutions = _initiative_link("initiative_solutions", "solution_id", "solutions")
initiative_partners = _initiative_link("initiative_partners", "partner_id", "partners")
initiative_customers = _initiative_link("initiative_customers", "customer_id", "customers")
initiative_opportunities = _initiative_link("initiative_opportunities", "opportunity_id", "opportunities")
initiative_projects = _initiative_link("initiative_projects", "business_id", "businesses")  # 프로젝트의 물리 표·열 이름 그대로
initiative_bms = _initiative_link("initiative_bms", "bm_id", "bms")  # 과제가 기획한 신규 사업 (R55, 2026-12-02 사업기획 업무 절차)


class Strategy(Stamped, Base):
    """사업 방향: 팀이 합의한 사업개발 방향. 합의 내용(consensus)이 다른 기록을 재는 잣대가 된다 (합의 상태이고 기간 안일 때만)."""

    __tablename__ = "strategies"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String)
    body: Mapped[str] = mapped_column(Text, default="")  # 배경·목표
    consensus: Mapped[str] = mapped_column(Text, default="", active_history=True)  # 합의 내용 (바뀌면 이력)
    instructions: Mapped[str] = mapped_column(Text, default="")  # 이 공간 대화에서 AI가 지킬 것
    period_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    period_end: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String, default=ontology.STRATEGY_STATUS_DEFAULT, active_history=True)  # ontology.STRATEGY_STATUSES

    initiatives: Mapped[list[Initiative]] = relationship(back_populates="strategy", order_by="Initiative.id")
    files: Mapped[list[WorkspaceFile]] = relationship(
        back_populates="strategy", cascade="all, delete-orphan", passive_deletes=True, order_by="WorkspaceFile.id")
    changes: Mapped[list[WorkspaceChange]] = relationship(
        back_populates="strategy", cascade="all, delete-orphan", passive_deletes=True, order_by="WorkspaceChange.id")


class Initiative(Stamped, Base):
    """과제: 이슈 또는 개별 과제 한 건 (종류 칸). 담당·기한·상태·속한 방향을 갖고 다른 기록과 잇는다."""

    __tablename__ = "initiatives"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String)
    kind: Mapped[str] = mapped_column(String, default=ontology.INITIATIVE_KIND_DEFAULT, active_history=True)  # ontology.INITIATIVE_KINDS
    status: Mapped[str] = mapped_column(String, default=ontology.INITIATIVE_STATUS_DEFAULT, active_history=True)  # ontology.INITIATIVE_STATUSES
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, active_history=True)
    due: Mapped[date | None] = mapped_column(Date, nullable=True, active_history=True)
    strategy_id: Mapped[int | None] = mapped_column(ForeignKey("strategies.id", ondelete="SET NULL"), nullable=True, active_history=True)
    description: Mapped[str] = mapped_column(Text, default="")
    instructions: Mapped[str] = mapped_column(Text, default="")
    progress: Mapped[str] = mapped_column(Text, default="")  # 진행 메모 (보고서에 실린다)

    strategy: Mapped[Strategy | None] = relationship(back_populates="initiatives")
    owner: Mapped[User | None] = relationship(foreign_keys=[owner_user_id])
    solutions: Mapped[list[Solution]] = relationship(secondary=initiative_solutions, order_by="Solution.name")
    partners: Mapped[list[Partner]] = relationship(secondary=initiative_partners, order_by="Partner.name")
    customers: Mapped[list[Customer]] = relationship(secondary=initiative_customers, order_by="Customer.name")
    opportunities: Mapped[list[Opportunity]] = relationship(secondary=initiative_opportunities, order_by="Opportunity.name")
    projects: Mapped[list[Project]] = relationship(secondary=initiative_projects, order_by="Project.name")
    bms: Mapped[list[BM]] = relationship(secondary=initiative_bms, back_populates="initiatives", order_by="BM.name")
    files: Mapped[list[WorkspaceFile]] = relationship(
        back_populates="initiative", cascade="all, delete-orphan", passive_deletes=True, order_by="WorkspaceFile.id")
    changes: Mapped[list[WorkspaceChange]] = relationship(
        back_populates="initiative", cascade="all, delete-orphan", passive_deletes=True, order_by="WorkspaceChange.id")


class WorkspaceFile(Stamped, Base):
    """사업 방향·과제 공간에 올린 자료 파일. strategy_id 와 initiative_id 중 정확히 하나가 채워진다 (응용 수준)."""

    __tablename__ = "workspace_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    strategy_id: Mapped[int | None] = mapped_column(ForeignKey("strategies.id", ondelete="CASCADE"), nullable=True, index=True)
    initiative_id: Mapped[int | None] = mapped_column(ForeignKey("initiatives.id", ondelete="CASCADE"), nullable=True, index=True)
    original_name: Mapped[str] = mapped_column(String, default="")
    stored_name: Mapped[str] = mapped_column(String, default="")
    extract_status: Mapped[str] = mapped_column(String, default="")  # ok / failed / unsupported / drm
    size: Mapped[int] = mapped_column(Integer, default=0)
    sha256: Mapped[str | None] = mapped_column(String, nullable=True)

    strategy: Mapped[Strategy | None] = relationship(back_populates="files")
    initiative: Mapped[Initiative | None] = relationship(back_populates="files")

    @property
    def owner(self):
        return self.strategy if self.strategy_id is not None else self.initiative


class WorkspaceChange(Base):
    """사업 방향·과제의 칸이 바뀐 기록 한 줄 (ontology.STRATEGY_TRACKED_FIELDS·INITIATIVE_TRACKED_FIELDS). guards 가 남긴다. 보고서가 기간을 센다."""

    __tablename__ = "workspace_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    strategy_id: Mapped[int | None] = mapped_column(ForeignKey("strategies.id", ondelete="CASCADE"), nullable=True, index=True)
    initiative_id: Mapped[int | None] = mapped_column(ForeignKey("initiatives.id", ondelete="CASCADE"), nullable=True, index=True)
    field: Mapped[str] = mapped_column(String)
    old_value: Mapped[str] = mapped_column(Text, default="")
    new_value: Mapped[str] = mapped_column(Text, default="")
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    changed_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    source: Mapped[str] = mapped_column(String, default="", server_default="")  # 빈 글 = 사람, "ai" = AI 동료 제안을 반영 (AI 코워크 ②)
    evidence: Mapped[str] = mapped_column(Text, default="", server_default="")  # AI 제안을 반영한 줄의 근거 문장

    strategy: Mapped[Strategy | None] = relationship(back_populates="changes")
    initiative: Mapped[Initiative | None] = relationship(back_populates="changes")


# ======================================================================================
# AI 코워크 ②: AI 동료 칸의 대화 (팀 전체 공개). 대상은 종류+번호 (ontology.COWORK_TARGETS), 대상을 지우면 cowork 가 함께 지운다
# ======================================================================================

class AIThread(Stamped, Base):
    __tablename__ = "ai_threads"
    __table_args__ = (Index("ix_ai_threads_target", "target_type", "target_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    target_type: Mapped[str] = mapped_column(String)  # strategy / initiative / solution / partner / opportunity
    target_id: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String, default="")
    origin_type: Mapped[str] = mapped_column(String, default="")  # 과제로 옮긴 대화의 처음 대상 (보이기만 한다)
    origin_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_item: Mapped[str] = mapped_column(String, default="", server_default="")  # 대화가 가리키는 대상 안의 항목 (예: 입찰 공고 번호). 비면 대상 전체
    origin_item: Mapped[str] = mapped_column(String, default="", server_default="")  # 옮긴 대화의 처음 항목 (보이기만 한다)
    active_job_id: Mapped[int | None] = mapped_column(ForeignKey("ai_jobs.id"), nullable=True)

    messages: Mapped[list[AIMessage]] = relationship(
        back_populates="thread", cascade="all, delete-orphan", passive_deletes=True, order_by="AIMessage.id")
    active_job: Mapped[AIJob | None] = relationship(foreign_keys=[active_job_id])
    creator: Mapped[User | None] = relationship(primaryjoin="User.id == AIThread.created_by_id", foreign_keys="AIThread.created_by_id", viewonly=True)


class AIMessage(Base):
    __tablename__ = "ai_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    thread_id: Mapped[int] = mapped_column(ForeignKey("ai_threads.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String)  # user / assistant / web (웹 조사 결과)
    content: Mapped[str] = mapped_column(Text, default="")
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)  # 쓴 사람 (AI 답은 물은 사람)
    sources: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")  # 웹 조사 출처 목록. 새 list 를 대입한다. 옛 DB 는 migrate 가 칸을 더한다
    suggestions: Mapped[list] = mapped_column(JSON, default=list)  # AI 답의 제안 (cowork.clean_suggestions 모양). 새 list 를 대입한다
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)

    thread: Mapped[AIThread] = relationship(back_populates="messages")
    user: Mapped[User | None] = relationship(foreign_keys=[user_id])


class TeamChat(Base):
    """팀 대화: 기록 하나와 팀 하나에 하나 (2026-12-31 사용자 결정). 누가 보나는 `visibility.chat_visible` 한 곳이다: 관리자도 자기 팀 것만 본다.
    팀을 지우면 `team_id` 가 비고, 팀이 빈 대화는 아무에게도 보이지 않는다 (다른 기록은 팀이 비면 모두가 보는 것과 반대다)."""

    __tablename__ = "team_chats"
    __table_args__ = (UniqueConstraint("target_type", "target_id", "team_id", name="uq_team_chats"), Index("ix_team_chats_team_last", "team_id", "last_message_at"))

    id: Mapped[int] = mapped_column(primary_key=True)
    target_type: Mapped[str] = mapped_column(String)  # ontology.TEAM_CHAT_TARGETS
    target_id: Mapped[int] = mapped_column(Integer)  # 응용 수준 키: 기록을 지우면 app/team_chat.py 가 대화도 지운다
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), nullable=True)
    activity_id: Mapped[int | None] = mapped_column(ForeignKey("activities.id", ondelete="SET NULL"), nullable=True)  # 후속 조치를 모아 둔 활동 기록 (`team_chat.make_task` 가 처음 만들 때 채운다)
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)


class TeamChatMessage(Base):
    __tablename__ = "team_chat_messages"
    __table_args__ = (CheckConstraint("length(body) BETWEEN 1 AND 4000", name="ck_team_chat_messages_body"), Index("ix_team_chat_messages_chat", "chat_id", "created_at", "id"))

    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int] = mapped_column(ForeignKey("team_chats.id", ondelete="CASCADE"))
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    body: Mapped[str] = mapped_column(Text)  # 글자 그대로. 화면도 글자 그대로 그린다
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)
    follow_up_id: Mapped[int | None] = mapped_column(ForeignKey("follow_ups.id", ondelete="SET NULL"), nullable=True, unique=True)  # 이 글로 만든 후속 조치
    activity_id: Mapped[int | None] = mapped_column(ForeignKey("activities.id", ondelete="SET NULL"), nullable=True, unique=True)  # 이 글로 남긴 활동 기록

    author: Mapped[User | None] = relationship(foreign_keys=[author_id])


class TeamChatMention(Base):
    """글에서 부른 사람. 이름이 아니라 사용자 번호로 남긴다 (이름이 같거나 바뀌어도 맞게)."""

    __tablename__ = "team_chat_mentions"
    __table_args__ = (Index("ix_team_chat_mentions_unread", "user_id", "read_at"),)

    message_id: Mapped[int] = mapped_column(ForeignKey("team_chat_messages.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class TeamChatRead(Base):
    """어디까지 읽었나: 대화와 사람마다 한 줄."""

    __tablename__ = "team_chat_reads"

    chat_id: Mapped[int] = mapped_column(ForeignKey("team_chats.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    last_message_id: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class AlignmentNote(Base):
    """정렬 점검 한 번 (AI 코워크 ③): 기록 하나가 합의된 사업 방향과 맞는지 AI가 근거와 함께 판단한 것. 대상마다 최신 줄만 화면에 쓴다."""

    __tablename__ = "alignment_notes"
    __table_args__ = (Index("ix_alignment_notes_target", "target_type", "target_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    target_type: Mapped[str] = mapped_column(String)  # initiative / opportunity / solution / bm (ontology.ALIGNMENT_TARGETS)
    target_id: Mapped[int] = mapped_column(Integer)
    verdict: Mapped[str] = mapped_column(String, default="")  # ontology.ALIGNMENT_VERDICTS
    strategy_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 가장 가까운 사업 방향 (제약 없는 번호: 방향을 지우면 alignment 의 flush 처리기가 비운다)
    reason: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[str] = mapped_column(Text, default="")
    verified: Mapped[bool] = mapped_column(Boolean, default=False)  # 근거를 기록 글에서 찾았는지
    basis: Mapped[str] = mapped_column(String, default="")  # 읽은 사업 방향들의 합의 내용 해시 (바뀌면 다시 점검 필요)
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)


class ThingzKey(Base):
    """띵즈 연결 열쇠 (메모함, 2026-12-08): 사람마다 하나. 띵즈 앱이 `Authorization: Bearer <열쇠>` 로 업무 할 일을 보낸다.
    열쇠 자체는 만들 때 한 번만 보여 주고 해시만 둔다 (app/thingz.py)."""

    __tablename__ = "thingz_keys"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, autoincrement=False)
    key_hash: Mapped[str] = mapped_column(String, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Memo(Base):
    """메모함의 메모 한 줄 (2026-12-08): 띵즈 업무 영역의 할 일 하나. 띵즈가 보낼 때마다 같은 할 일(source_id)을 고쳐 쓴다.
    본인만 본다. 활동 기록으로 남기면 activity_id 가 생긴다 (활동 기록을 지우면 다시 비어 "남길 메모"로 돌아간다)."""

    __tablename__ = "memos"
    __table_args__ = (UniqueConstraint("owner_id", "source", "source_id", name="uq_memos_source"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    source: Mapped[str] = mapped_column(String, default="thingz")
    source_id: Mapped[str] = mapped_column(String)
    title: Mapped[str] = mapped_column(String, default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    checklist: Mapped[list] = mapped_column(JSON, default=list)  # [{"title", "done"}]. 새 list 를 대입한다
    links: Mapped[list] = mapped_column(JSON, default=list)  # [{"url", "title"}]
    area: Mapped[str] = mapped_column(String, default="")
    project: Mapped[str] = mapped_column(String, default="")
    status: Mapped[str] = mapped_column(String, default="open")  # open / done / canceled (띵즈의 상태)
    completed_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    removed: Mapped[bool] = mapped_column(Boolean, default=False)  # 띵즈에서 지웠거나 업무 영역 밖으로 옮겼다: 목록에서 숨긴다
    activity_id: Mapped[int | None] = mapped_column(ForeignKey("activities.id", ondelete="SET NULL"), nullable=True)
    skipped_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # "기록 안 함"을 누른 때 (띵즈가 다시 보내도 그대로다. `removed` 와 다르다)
    returned_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # 활동 기록을 지워 돌아온 때(또는 띵즈에서 지운 뒤 "기록 안 함"으로 옮긴 때): 띵즈에서 지웠어도 보인다 (minutes.visible_memos)
    record_job_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 회의록으로 정리하는 작업 (`ai_jobs`). 끝나 저장되면 비운다. 실패면 남아 "다시 시도"를 보인다
    received_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)  # 마지막으로 띵즈에서 받은 때
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), default=datetime.now)

    activity: Mapped[Activity | None] = relationship()


# ======================================================================================
# 입찰 공고 (2026-12-10, 설계 docs/superpowers/specs/2026-12-10-bid-notices-design.md): 온톨로지 대상이 아니다 (검색·사본·관계 없음)
# ======================================================================================

class BidNotice(Base):
    """조달청 입찰 공고 한 건. 정정 공고(새 차수)는 같은 줄을 고쳐 쓴다 (`app/bids.py` 의 `upsert`)."""

    __tablename__ = "bid_notices"

    id: Mapped[int] = mapped_column(primary_key=True)
    no: Mapped[str] = mapped_column(String, unique=True)  # 공고번호
    ord: Mapped[str] = mapped_column(String, default="000")  # 차수
    kind: Mapped[str] = mapped_column(String, default="")  # g2b.KINDS 의 키
    title: Mapped[str] = mapped_column(String, default="")
    agency: Mapped[str] = mapped_column(String, default="")
    demand_agency: Mapped[str] = mapped_column(String, default="")
    est_price: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 추정가격 (원, 부가세 제외)
    budget: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 배정예산 (원)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closes_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)
    opens_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    url: Mapped[str] = mapped_column(String, default="")
    keyword: Mapped[str] = mapped_column(String, default="")  # 이 공고를 걸러 낸 검색어
    corrected: Mapped[bool] = mapped_column(Boolean, default=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)
    candidates: Mapped[list | None] = mapped_column(JSON, nullable=True)  # 파트너 후보 (업체별 묶음). 새 list 를 대입한다
    candidates_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    candidates_partial: Mapped[bool] = mapped_column(Boolean, default=False)  # 호출 한도로 12개월을 다 보지 못했다
    candidates_months: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 실제로 본 개월 수 (partial 일 때 안내)
    candidates_error: Mapped[str] = mapped_column(String, default="")  # 마지막 찾기가 실패한 이유 (사람이 읽는 글, 성공하면 비운다)
    corp_note: Mapped[str] = mapped_column(String, default="", server_default="")  # 후보의 업체 정보(사용자정보서비스)를 다 못 붙인 이유 (사람이 읽는 글)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # 개찰 결과 (낙찰 업체·금액·낙찰률·참가 수, `bids.fetch_results`). 새 dict 를 대입한다
    result_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # 결과를 붙인 때


class BidNoticeMark(Base):
    """사람마다의 별표·메모 (공고에 붙는다, 정정돼도 이어진다)."""

    __tablename__ = "bid_notice_marks"
    __table_args__ = (UniqueConstraint("user_id", "notice_id", name="uq_bid_notice_marks"),)

    id: Mapped[int] = mapped_column(primary_key=True)  # 고침 표시(`guards.rev_of`)가 번호 한 칸을 쓴다
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    notice_id: Mapped[int] = mapped_column(ForeignKey("bid_notices.id", ondelete="CASCADE"), index=True)
    starred: Mapped[bool] = mapped_column(Boolean, default=False)
    memo: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, onupdate=datetime.now)


class BidCorp(Base):
    """조달업체 정보 보관 (사용자정보서비스, 사업자번호마다 한 줄). 파트너 후보에 붙이고 `bids.CORP_KEEP_DAYS` 가 지나면 다시 받는다."""

    __tablename__ = "bid_corps"

    biz_no: Mapped[str] = mapped_column(String, primary_key=True)
    info: Mapped[dict] = mapped_column(JSON, default=dict)  # g2b.Corp 를 dict 로. 새 dict 를 대입한다
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class BidSeen(Base):
    """그 사람이 입찰 공고 목록을 마지막으로 연 때 ("새 공고" 의 기준)와 발주계획 목록을 마지막으로 연 때."""

    __tablename__ = "bid_seen"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, autoincrement=False)
    seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    plans_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # 홈 "관심 발주계획 공고" 의 기준 (2026-12-10 2단계)


class BidPlan(Base):
    """조달청 발주계획 한 건 (2026-12-10 2단계, `app/bid_plans.py`). 발주계획통합번호로 한 줄, 바뀌면 고쳐 쓴다."""

    __tablename__ = "bid_plans"

    id: Mapped[int] = mapped_column(primary_key=True)
    no: Mapped[str] = mapped_column(String, unique=True)  # 발주계획통합번호
    kind: Mapped[str] = mapped_column(String, default="")  # g2b.KINDS 의 키
    title: Mapped[str] = mapped_column(String, default="")  # 사업명
    agency: Mapped[str] = mapped_column(String, default="")  # 발주기관
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 발주년도
    month: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 발주월
    amount: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 합계발주금액 (원)
    method: Mapped[str] = mapped_column(String, default="")  # 계약방법
    dept: Mapped[str] = mapped_column(String, default="")
    officer: Mapped[str] = mapped_column(String, default="")
    tel: Mapped[str] = mapped_column(String, default="")
    notice_nos: Mapped[list] = mapped_column(JSON, default=list)  # 이어진 입찰 공고번호들. 새 list 를 대입한다
    posted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # 게시일시
    changed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # 변경일시
    keyword: Mapped[str] = mapped_column(String, default="")
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    noticed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)  # 공고번호가 처음 붙은 것을 솔박스가 본 때
    raw: Mapped[dict] = mapped_column(JSON, default=dict)


class BidPlanMark(Base):
    """사람마다의 발주계획 별표 (`updated_at` 이 별표를 단 때: 그 뒤 공고되면 홈에 알린다)."""

    __tablename__ = "bid_plan_marks"
    __table_args__ = (UniqueConstraint("user_id", "plan_id", name="uq_bid_plan_marks"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("bid_plans.id", ondelete="CASCADE"), index=True)
    starred: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, onupdate=datetime.now)


class PendingCard(Base):
    """명함 수신함에서 가져와 사람의 확인을 기다리는 명함 (2026-12-15, app/card_inbox.py).

    등록은 사람이 확인한 뒤에만 한다 (명령줄 `card-pending`·`card-done` 로 보고 웹 화면에서 등록). 처리하면(등록·넘김) 명함 내용(이름·전화·이메일 등)을 바로 비우고
    결과 한 줄(등록한 기록의 번호·이름, 넘김이면 그 말뿐)만 남긴다. 30일 넘게 처리하지 않으면 내용을 비우고 '만료', 처리·만료 90일 뒤 줄을 지운다.
    phones·emails 는 JSON 목록이라 바꿀 때 새 list 를 대입한다.
    """

    __tablename__ = "pending_cards"

    WAITING, REGISTERED, DISMISSED, EXPIRED = "waiting", "registered", "dismissed", "expired"

    id: Mapped[int] = mapped_column(primary_key=True)
    inbox_id: Mapped[str] = mapped_column(String, unique=True)  # 수신함의 카드 id (c_…): 같은 카드를 두 번 넣지 않는다
    name: Mapped[str] = mapped_column(String, default="")
    company: Mapped[str] = mapped_column(String, default="")
    title: Mapped[str] = mapped_column(String, default="")
    phones: Mapped[list] = mapped_column(JSON, default=list)
    emails: Mapped[list] = mapped_column(JSON, default=list)
    uploader: Mapped[str] = mapped_column(String, default="")  # 수신함에 올린 직원의 표시 이름
    uploaded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    pulled_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    status: Mapped[str] = mapped_column(String, default=WAITING, index=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decided_by: Mapped[str] = mapped_column(String, default="")  # 확인한 솔박스 사용자 이름
    result: Mapped[str] = mapped_column(String, default="")  # 처리 결과 한 줄 (전화·이메일 없음)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, onupdate=datetime.now)

    def _blank(self) -> None:
        self.name = self.company = self.title = ""
        self.phones = []
        self.emails = []

    def decide(self, status: str, who: str, result: str, now: datetime) -> None:
        self.status, self.decided_by, self.result, self.decided_at = status, who, result[:200], now
        self._blank()

    def expire(self, now: datetime) -> None:
        self.decide(self.EXPIRED, "", "30일 동안 처리하지 않아 내용을 지웠어요", now)


# ---- 계약 기록 (2026-12-21, BD팀 설계 초안·온톨로지 9장 "계약 기록은 만들고 견적·정산·매출은 만들지 않는다") ----
# 영업기회·프로젝트가 계약을 가리킨다 (둘 다 여러 개). 규칙은 app/contracts.py
opportunity_contracts = Table(
    "opportunity_contracts",
    Base.metadata,
    Column("opportunity_id", ForeignKey("opportunities.id", ondelete="CASCADE"), primary_key=True),
    Column("contract_id", ForeignKey("contracts.id", ondelete="CASCADE"), primary_key=True),
)
project_contracts = Table(
    "project_contracts",
    Base.metadata,
    Column("business_id", ForeignKey("businesses.id", ondelete="CASCADE"), primary_key=True),  # 프로젝트의 물리 열 이름 규칙(business_id) 그대로
    Column("contract_id", ForeignKey("contracts.id", ondelete="CASCADE"), primary_key=True),
)


class Contract(Stamped, Base):
    """계약 기록: 파트너·고객과 맺는 계약 한 건을 검토부터 만료까지. 주 상대방은 고객 또는 파트너 한 곳, 3자 계약의 다른 당사자는 `extra_parties` 줄.
    판·검토 의견·요청 자료·첨부·이력은 이 기록 안의 JSON 줄 목록이다 (고칠 때는 새 목록을 대입한다). 팀 공유 기록 (app/visibility.py)."""

    __tablename__ = "contracts"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String)
    customer_id: Mapped[int | None] = mapped_column(ForeignKey("customers.id", ondelete="SET NULL"), nullable=True, index=True)  # 주 상대방 (고객, R59)
    partner_id: Mapped[int | None] = mapped_column(ForeignKey("partners.id", ondelete="SET NULL"), nullable=True, index=True)  # 주 상대방 (파트너, R60)
    kind: Mapped[str] = mapped_column(String, default="", server_default="")  # ontology.CONTRACT_KINDS (빈 값 = 모름)
    our_role: Mapped[str] = mapped_column(String, default="", server_default="")  # ontology.CONTRACT_ROLES
    status: Mapped[str] = mapped_column(String, default=ontology.CONTRACT_STATUS_DEFAULT)  # ontology.CONTRACT_STATUSES
    start_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    end_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    amount: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 총액 (원 단위 정수, 통화는 currency)
    currency: Mapped[str] = mapped_column(String, default=ontology.CONTRACT_CURRENCY_DEFAULT, server_default=ontology.CONTRACT_CURRENCY_DEFAULT)
    vat_included: Mapped[bool | None] = mapped_column(Boolean, nullable=True)  # None = 확인 필요
    unit_price: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")  # 단가형 (총액 없음)
    auto_renew: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    notice_days: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 해지 통지 기한 (종료일 며칠 전)
    termination_note: Mapped[str] = mapped_column(Text, default="", server_default="")  # 임의해지 가능한 쪽 등 갱신·해지 조건
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)  # BD 담당
    reviewers: Mapped[str] = mapped_column(String, default="", server_default="")  # 법무·기술 검토자 (글)
    waiting_to: Mapped[str] = mapped_column(String, default="", server_default="")  # 회신 대기: 누구에게
    waiting_what: Mapped[str] = mapped_column(Text, default="", server_default="")  # 무엇을 보냈는지
    waiting_since: Mapped[date | None] = mapped_column(Date, nullable=True)  # 보낸 날 (대기 일수는 화면이 센다)
    storage_note: Mapped[str] = mapped_column(Text, default="", server_default="")  # 보관 조건 (보안팀 검토 대상, 자리만)
    memo: Mapped[str] = mapped_column(Text, default="", server_default="")
    signed_on: Mapped[date | None] = mapped_column(Date, nullable=True)  # 계약일 (계약서에 적힌 날, 2026-12-21 계약서 올리기)
    payment_terms: Mapped[str] = mapped_column(Text, default="", server_default="")  # 대금 지급 조건 (선급금·기성·준공 등 글)
    special_notes: Mapped[str] = mapped_column(Text, default="", server_default="")  # 특이사항 요약 (기본 항목 밖의 조항, 계약서 올리기의 AI 요약을 사람이 고쳐 저장)
    source_file: Mapped[str] = mapped_column(String, default="", server_default="")  # 정보를 뽑은 계약서 파일 이름 (원본은 보관하지 않는다)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("contracts.id", ondelete="SET NULL"), nullable=True)  # 원 계약 (서명 뒤 변경 계약, R63)
    extra_parties: Mapped[list] = mapped_column(JSON, default=list)  # [{id, kind: customer|partner, ref, name, role}]
    versions: Mapped[list] = mapped_column(JSON, default=list)  # 계약서 판 [{id, name, received_on, clauses, annex_received, reviews: [{id, clause, summary, grade, ask}]}]
    requests: Mapped[list] = mapped_column(JSON, default=list)  # 요청 자료 [{id, item, received}]
    attachments: Mapped[list] = mapped_column(JSON, default=list)  # 첨부 [{id, label, url, note}] (파일은 두지 않는다)
    review_log: Mapped[list] = mapped_column(JSON, default=list)  # 검토 이력 (검토 의견 저장 때 저절로) [{at, by, version, version_name, summary}]
    status_log: Mapped[list] = mapped_column(JSON, default=list)  # 상태 이력 [{at, by, from, to}]
    team_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), nullable=True, index=True)  # 팀 공유 기록의 팀 (만든 사람의 팀, guards 가 채운다)
    source_type: Mapped[str | None] = mapped_column(String, nullable=True)  # 나온 곳의 종류 (비면 모름, app/record_sources.py)
    source_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 그 기록의 번호 (직접 입력이거나 지워졌으면 비어 있다)

    customer: Mapped[Customer | None] = relationship()
    partner: Mapped[Partner | None] = relationship()
    parent: Mapped[Contract | None] = relationship(remote_side="Contract.id")
    opportunities: Mapped[list[Opportunity]] = relationship(secondary=opportunity_contracts, back_populates="contracts")
    projects: Mapped[list[Project]] = relationship(secondary=project_contracts, back_populates="contracts")
