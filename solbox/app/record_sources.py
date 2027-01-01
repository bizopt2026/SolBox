"""나온 곳 (2027-01-01 사용자 결정): 제안·프로젝트·사업 모델·계약이 어느 기록의 "만들기"에서 시작됐는지.

영업기회의 나온 곳(`opportunity_sources`)과 같은 칸(`source_type`·`source_id`)에 **종류와 번호만** 적는다. 이름은 적지 않고 보일 때마다 그 기록에서 읽는다:
- 비어 있음 = 모름. 이 칸이 생기기 전의 기록이며 추측해 채우지 않는다.
- `manual` = 직접 입력, `upload` = 계약서 올리기 (번호 없음).
- 그 밖 = 대상 유형 코드(`SOURCES`)와 번호. 번호가 비면 그 기록이 지워진 것이다.

사람에게 묻지 않는다: 만들기 화면의 주소(`/proposals/new?opportunity_id=12`)가 이미 어디서 왔는지 말하므로 `start` 가 숨은 칸(`FIELD`)에 담고,
저장할 때 `read` 가 그 기록이 있는지, 볼 수 있는지(`visibility.sees`), 저장하는 값에 아직 남아 있는지(사람이 다른 고객이나 영업기회로 바꾸지 않았는지) 다시 본다. 아니면 직접 입력이다.

`view` 는 보는 사람마다 다시 확인한다. 볼 수 없는 기록이면 이름도 종류도 링크도 내지 않는다 (사업 모델은 모두가 보는 기록이라 특히).
지식 사본과 AI 지시문, 목록, 검색, 내려받는 파일에는 쓰지 않는다: 상세 화면에서만 읽는다. 관계(R)로 올리지 않는 까닭도 같다."""
from __future__ import annotations

from collections.abc import Iterable, Mapping

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import candidates, ontology, ui, visibility
from app.idparse import parse_id
from app.models import BM, Contract, Customer, CustomerNeed, Initiative, Opportunity, Partner, Project, Proposal, Solution, User

MODELS = (Proposal, Project, BM, Contract)  # 나온 곳을 적는 기록 (영업기회는 `opportunity_sources`)
SOURCES: dict[str, type] = {"opportunity": Opportunity, "project": Project, "proposal": Proposal, "initiative": Initiative, "customer_need": CustomerNeed,
                            "customer": Customer, "partner": Partner, "solution": Solution}  # `source_type` 의 값 -> 모델
PARAMS = {"opportunity_id": "opportunity", "project_id": "project", "initiative_id": "initiative", "need_id": "customer_need",
          "customer_id": "customer", "partner_id": "partner", "solution_id": "solution", "material_id": "solution"}  # 만들기 주소의 이름 -> 종류. 여럿이면 앞의 것
FIELD = "from_source"  # 만들기 폼의 숨은 칸 ("opportunity:12")
MANUAL, UPLOAD = ontology.ORIGIN_MANUAL, "upload"
SAID = {None: "모름", MANUAL: ontology.ORIGINS[MANUAL], UPLOAD: "계약서 올리기"}
HIDDEN, GONE = "다른 팀의 기록", "지워진 기록"
BESIDE = ("customer", "partner")  # 상세의 핵심 정보에 늘 보이는 기록


def _born(db: Session, code: str, number: int | None):
    """그 번호의 기록이 생긴 때. 지워졌으면 None. 볼 수 없는 기록과 지워진 기록을 가리려고 때만 읽는다 (이름과 팀은 읽지 않는다)."""
    if number is None:
        return None
    model = SOURCES[code]
    with visibility.unfiltered(db):
        return db.scalar(select(model.created_at).where(model.id == number).execution_options(**candidates.WITH))


def _row(db: Session, code: str, number: int):
    model = SOURCES[code]
    stmt = select(model).where(model.id == number)
    return db.scalar(stmt.execution_options(**candidates.WITH) if model is Solution else stmt)  # 리서치 자료에서도 제안을 만든다


def start(db: Session, user: User | None, params: Mapping) -> str:
    """만들기 화면을 연 주소가 가리키는 기록을 숨은 칸의 글로. 없는 번호와 볼 수 없는 기록은 건너뛴다. 아무것도 없으면 빈 글(직접 입력)."""
    for name, code in PARAMS.items():
        number = parse_id(str(params.get(name) or "").strip())
        if number is not None and visibility.sees(db, user, _row(db, code, number)):
            return f"{code}:{number}"
    return ""


def read(db: Session, user: User | None, raw: str, kept: Mapping[str, Iterable]) -> dict:
    """저장할 때: 숨은 칸 -> `{"source_type", "source_id"}` (모델에 그대로 넘긴다). `kept` = 저장하는 값에 남은 종류별 번호."""
    code, _, rest = str(raw or "").partition(":")
    number = parse_id(rest)
    if code in SOURCES and number is not None and number in set(kept.get(code) or ()) and visibility.sees(db, user, _row(db, code, number)):
        return {"source_type": code, "source_id": number}
    return {"source_type": MANUAL, "source_id": None}


def of(obj) -> dict:
    """화면 밖에서 만드는 곳(수주를 프로젝트로 바꾸기)이 쓸 값."""
    return {"source_type": next(code for code, model in SOURCES.items() if isinstance(obj, model)), "source_id": obj.id}


def view(db: Session, user: User, obj) -> dict:
    """상세 화면의 "나온 곳": {"record", "top", "label", "name", "url"}. `record` 가 거짓이면 기록에서 나온 것이 아니다 (직접 입력·계약서 올리기·모름: `name` 만).
    `top` 은 핵심 정보에 한 줄로 둘지를 말한다: 고객과 파트너는 바로 위 줄에 이미 같은 이름이 있어 "기록 정보"로 보낸다."""
    code, number = obj.source_type, obj.source_id
    if code not in SOURCES:
        return {"record": False, "top": False, "label": "", "name": SAID.get(code, SAID[None]), "url": None}
    born = _born(db, code, number)
    # 이 기록보다 나중에 생겼으면 나온 곳일 수 없다: 지워진 번호를 새 기록이 물려받은 것 (고객·파트너는 합칠 때 남는 쪽이 더 나중일 수 있어 보지 않는다)
    if born is None or code not in BESIDE and born > obj.created_at:  # 지워졌다: 누구에게나 똑같이, 무엇이었는지는 말하지 않는다
        return {"record": True, "top": False, "label": "", "name": GONE, "url": None}
    row = _row(db, code, number)
    if not visibility.sees(db, user, row):
        return {"record": True, "top": True, "label": "", "name": HIDDEN, "url": None}
    material = candidates.is_candidate(row)
    return {"record": True, "top": code not in BESIDE, "label": ontology.CANDIDATE_PLACES["candidate"] if material else ontology.label(code), "name": _name(db, user, code, row),
            "url": candidates.url(row.id) if material else ontology.detail_url(code, row.id)}


def _name(db: Session, user: User, code: str, row) -> str:
    if code == "proposal":
        from app.next_step import proposal_titles  # 여기서 부른다: next_step 이 opportunities 를, opportunities 가 이 파일을 쓴다

        return proposal_titles(db, user, [row])[row.id]
    if code == "customer_need":
        return ui.first_line(row.content, 40)
    return (row.title if code == "initiative" else row.name) or "(이름 없음)"


def forget(session: Session) -> None:
    """기록을 지울 때 그 번호를 가리키던 나온 곳의 번호를 비운다 (화면은 누구에게나 "지워진 기록"이라고만 한다). `guards` 가 저장 직전에 부른다.
    고친 사람과 고친 때는 그대로다."""
    gone: dict[str, list[int]] = {}
    for obj in session.deleted:
        for code, model in SOURCES.items():
            if isinstance(obj, model) and obj.id is not None:
                gone.setdefault(code, []).append(obj.id)
    for code, ids in gone.items():
        _point(session, code, ids, None)


def merge(db: Session, code: str, keep_id: int, absorb_id: int) -> None:
    """고객·파트너 합치기: 사라지는 쪽을 가리키던 나온 곳을 남는 쪽으로."""
    _point(db, code, [absorb_id], keep_id)


def _point(session: Session, code: str, ids: list[int], to: int | None) -> None:
    for model in MODELS:
        table = model.__table__
        session.connection().execute(update(table).where(table.c.source_type == code, table.c.source_id.in_(ids)).values(source_id=to, updated_at=table.c.updated_at))  # 고친 때는 그대로 (열 기본값이 지금으로 바꾸지 않게)
