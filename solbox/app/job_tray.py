"""위쪽 줄 "AI 작업" 펼침의 줄: 무엇에 한 일인지(대상 이름)와, 실패한 작업을 그 자리에서 다시 하는 주소 (2027-01-01).

- 이름은 그 사람이 볼 수 있는 기록만 적는다. 내가 맡긴 작업이라도 그 뒤 다른 팀 기록이 됐으면 이름도 링크도 없다: 읽기를 보기 범위로 거른 세션(`visibility.scope_reads`)으로만 찾는다.
- 다시 하는 주소는 각 화면의 "다시 시도"와 같은 것이다. 새 규칙을 만들지 않고, 지금 그 대상의 현재 작업일 때만 준다. 관리 › AI 작업도 여기 것을 쓴다."""
from __future__ import annotations

import json
from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import ontology, origin
from app.models import AIJob, AIThread, Intake, Proposal, ResearchReport, User

RESEARCH_KINDS = ("research_area", "research_suggest", "research_question")
NAME_MAX = 40  # 한 줄의 이름 길이. 넘으면 줄인다 (누르면 그 기록이 열린다)
_KEYS = (("proposal_id", "proposal"), ("report_id", "report"), ("intake_id", "intake"), ("opportunity_id", "opportunity"), ("solution_id", "solution"), ("bm_id", "bm"))
_OTHER = {"intake": Intake, "thread": AIThread, "research_report": ResearchReport}  # 메뉴의 대상 유형이 아니거나 이름을 따로 읽는 것


def target(job: AIJob) -> tuple[str, int] | None:
    """작업이 다루는 기록 (유형 코드, 번호). 하나로 정할 수 없으면 None."""
    inp = job.input or {}
    if job.kind.startswith("research_"):  # 리서치 작업의 report_id 는 리서치 보고서 번호다 (업무 보고가 아니다)
        return ("research_report", inp["report_id"]) if isinstance(inp.get("report_id"), int) else None
    for key, code in _KEYS:
        if isinstance(inp.get(key), int):
            return code, inp[key]
    if inp.get("target_type") in ontology.TYPES and isinstance(inp.get("target_id"), int):
        return inp["target_type"], inp["target_id"]
    if isinstance(inp.get("thread_id"), int):
        return "thread", inp["thread_id"]
    ids = inp.get("ids")
    if job.kind == "dept_opp_upsell" and isinstance(ids, list) and len(ids) == 1 and isinstance(ids[0], int):
        return "dept_opportunity", ids[0]
    return None


def _read(db: Session, wanted: set[tuple[str, int]]) -> dict[tuple[str, int], object]:
    """유형마다 질의 하나. 볼 수 없거나 지워진 기록은 없다."""
    by_code: dict[str, set[int]] = defaultdict(set)
    for code, i in wanted:
        by_code[code].add(i)
    out = {}
    for code, ids in by_code.items():
        model = _OTHER.get(code) or ontology.TYPES[code].model
        out.update({(code, o.id): o for o in db.scalars(select(model).where(model.id.in_(ids)))})
    return out


def _name(code: str, obj) -> str:
    from app import materials

    if code == "intake":
        return (obj.note or "").strip()
    if code == "research_report":
        return (obj.title or obj.area or "").strip()
    return materials.title_of(code, obj)


def names(db: Session, user: User, jobs: list[AIJob]) -> dict[int, str | None]:
    """작업 번호 -> 대상 이름. 이름을 지을 수 없는 대상은 "", 볼 수 없거나 지워진 대상은 None, 대상이 없는 작업은 열쇠가 없다. `db` 는 보기 범위를 단 세션이다."""
    wanted = {j.id: t for j in jobs if (t := target(j)) is not None}
    found = _read(db, set(wanted.values()))
    threads = {t: (o.target_type, o.target_id) for t, o in found.items() if t[0] == "thread" and o.target_type in ontology.TYPES}  # 대화는 그 대화가 다루는 기록의 이름으로
    found |= _read(db, {t for t in threads.values()} - set(found))
    out: dict[int, str | None] = {}
    for job_id, t in wanted.items():
        obj = found.get(t)
        if obj is None or (t[0] == "intake" and not origin.can_open_intake(user, obj)):
            out[job_id] = None
        elif t[0] == "thread":
            about = found.get(threads.get(t))
            out[job_id] = _name(threads[t][0], about) if about is not None else ""
        else:
            out[job_id] = _name(t[0], obj)
    return out


def text(job: AIJob, name: str | None) -> str:
    """줄의 글: "다라시 가로등 교체 제안 방향 만들기". 이름을 모르면 작업 이름만."""
    act = ontology.JOB_ACTS.get(job.kind)
    if name and len(name) > NAME_MAX:
        name = name[:NAME_MAX].rstrip() + "…"
    return f"{name} {act}" if name and act else ontology.JOB_KINDS.get(job.kind, "AI 작업")


# ---- 다시 하기 ----

def current_jobs(db: Session, jobs: list[AIJob]) -> dict[str, dict[int, int | None]]:
    """대상마다 지금의 작업 번호(와 `redone`: 같은 일을 다시 맡긴 옛 실패): 옛 실패를 다시 돌리지 않게 견준다. 보기 범위를 단 세션이면 볼 수 없는 제안은 없다."""
    ids = lambda key: {i for j in jobs if isinstance(i := (j.input or {}).get(key), int)}  # noqa: E731
    pairs = lambda a, b, key: {i: n for i, n in db.execute(select(a, b).where(a.in_(ids(key))))} if ids(key) else {}  # noqa: E731
    return {"proposal": pairs(Proposal.id, Proposal.active_job_id, "proposal_id"), "intake": pairs(Intake.id, Intake.job_id, "intake_id"),
            "report": pairs(ResearchReport.id, ResearchReport.job_id, "report_id"), "redone": _redone(db, jobs)}


def _same(job) -> tuple | None:
    """지금의 작업을 기록이 적어 두지 않는 종류의 "같은 일": 솔루션 소개 초안은 그 솔루션, 활동 기록 정리는 같은 사람이 맡긴 같은 메모."""
    inp = job.input or {}
    if job.kind == "solution_draft":
        return job.kind, inp.get("solution_id")
    if job.kind == "activity_structure":
        return job.kind, job.requester_id, json.dumps(inp, sort_keys=True, ensure_ascii=False)
    return None


def _redone(db: Session, jobs: list[AIJob]) -> dict[int, int]:
    """실패한 작업 번호 -> 그 뒤에 같은 일을 다시 맡긴 작업 번호 (끝났든 도는 중이든). 질의는 많아야 둘."""
    old = [j for j in jobs if j.status == ontology.JOB_FAILED and _same(j) is not None]
    out: dict[int, int] = {}
    for kind in sorted({j.kind for j in old}):
        mine = [j for j in old if j.kind == kind]
        stmt = select(AIJob.id, AIJob.kind, AIJob.requester_id, AIJob.input).where(AIJob.kind == kind, AIJob.id > min(j.id for j in mine))
        if kind == "activity_structure":
            stmt = stmt.where(AIJob.requester_id.in_({j.requester_id for j in mine}))
        last = {_same(row): row.id for row in db.execute(stmt.order_by(AIJob.id))}
        out.update({j.id: last[_same(j)] for j in mine if last.get(_same(j), 0) > j.id})
    return out


def again(user: User, job: AIJob, current: dict[str, dict[int, int | None]]) -> dict | None:
    """실패한 작업을 다시 하는 기존 POST {"post", "fields"}. 지금 그 대상의 현재 작업이 아니거나 이 사람이 할 수 없으면 None."""
    inp = job.input or {}
    pid, iid, rid = inp.get("proposal_id"), inp.get("intake_id"), inp.get("report_id")
    url, fields = None, ()
    if job.id in current["redone"]:  # 옛 실패: 같은 일을 이미 다시 맡겼다
        return None
    if job.kind == "activity_structure":  # 활동 기록 초안은 요청한 본인만 (메모 내용이 든 작업이라 남의 것은 열지 않는다)
        url = f"/activities/draft/{job.id}/retry" if job.requester_id == user.id else None
    elif job.kind == "solution_draft" and isinstance(inp.get("solution_id"), int):
        url = f"/solutions/{inp['solution_id']}/draft"
    elif job.kind in ("proposal_directions", "proposal_chat", "proposal_outline") and current["proposal"].get(pid) == job.id:
        url = f"/proposals/{pid}/" + {"proposal_directions": "directions", "proposal_chat": "chat/retry", "proposal_outline": "outline"}[job.kind]
        if job.kind == "proposal_outline" and inp.get("instruction"):  # 적어 둔 지시를 잃지 않는다
            fields = (("instruction", inp["instruction"]),)
    elif job.kind in RESEARCH_KINDS and user.role == "admin" and current["report"].get(rid) == job.id:
        url = f"/research/reports/{rid}/retry"
    elif job.kind == "intake_analyze" and current["intake"].get(iid) == job.id:
        url = f"/intake/{iid}/analyze"
    elif job.kind == "ai_ping" and user.role == "admin":
        url = "/admin/system/ai-check"
    return {"post": url, "fields": fields} if url else None
