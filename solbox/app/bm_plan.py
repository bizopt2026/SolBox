"""사업기획의 행위 규칙 (2026-11-27, 설계 docs/superpowers/specs/2026-11-27-planning-bm-design.md).

- 사업 모델(솔루션 준비, `kind=existing`, 옛 이름 "운영 사업"): 이미 만들어져 영업이 조합해 쓰는 BM. 운영 현황은 이미 있는 프로젝트·영업기회로만 센다 (`op_summary`).
- 신규 사업(사업기획, `kind=new`): 사업 방향 → 과제 → 신규 사업 절차의 끝. AI 안 만들기(`start_ideas` → 작업 `bm_ideas` → `clean_ideas`)와
  "이 초안 쓰기"(`apply_idea`), 사업화되면 사업 모델로 옮긴다(`launch`). 과제와의 연결(R55)·AI 재료의 사업 방향은 2026-12-02 업무 절차 재편.
AI 결과는 초안이다: 안은 `BM.ideas` 에만 두고, BM 칸은 사람이 "이 초안 쓰기"를 눌러야 바뀐다."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import materials, ontology
from app.models import BM, CustomerNeed, Opportunity, Project, Solution, SolutionField, User

MAX_NEEDS = 40
MAX_SOLUTIONS = 60
MAX_IDEAS = 3
MEMO_MAX = 2000
STRATEGY_MAX = 3000  # AI 재료에 싣는 사업 방향 합의 내용 (방향당)
INITIATIVE_MAX = 2000  # AI 재료에 싣는 과제 설명 (과제당)
NO_CANDIDATES = "안에 쓸 솔루션이 없어요. 보류가 아닌 솔루션이 있어야 해요."
TOO_FEW_IDEAS = "사업 모델 안을 만들지 못했어요. 다시 만들어 보세요."
BAD_IDEA = "없는 안이에요. 화면을 새로 고친 뒤 다시 골라 주세요."
NOT_NEW = "신규 사업에서만 할 수 있어요."
NOT_LAUNCH = "개발 단계가 사업화일 때만 사업 모델로 옮길 수 있어요."


def is_new(bm: BM) -> bool:
    return bm.kind == ontology.BM_KIND_NEW


def list_url(bm: BM) -> str:
    return "/bm-lab" if is_new(bm) else "/bms"


def _new(bm: BM | None, kind: str) -> bool:
    return (bm is not None and is_new(bm)) or (bm is None and kind == ontology.BM_KIND_NEW)


def crumbs(bm: BM | None, kind: str, *tail) -> list[tuple[str, str | None]]:
    """경로 줄: 사업기획 › 신규 사업 › … 또는 솔루션 준비 › 사업 모델 › … (같은 BM 표가 구분에 따라 두 묶음에 나뉜다)."""
    if _new(bm, kind):  # 신규 사업은 솔루션 준비 › 사업 모델 › 신규 사업 (4차 개선 메뉴 정리)
        out = [(ontology.nav_group_label("bms"), None), (ontology.TYPES["bm"].nav, "/bms"), (ontology.BM_KINDS["new"], "/bm-lab")]
    else:
        out = [(ontology.nav_group_label("bms"), None), (ontology.BM_KINDS["existing"], "/bms")]
    return out + [x for x in tail if x[0]]


def nav_item(bm: BM | None, kind: str = "") -> str:
    """사이드 메뉴에서 표시할 항목 (`/bms/{번호}` 주소는 같아도 신규 사업이면 사업기획 › 신규 사업)."""
    return "bms"  # 신규 사업도 사업 모델 메뉴 안 (4차 개선)


# ---- 변경 이력 (2026-12-02) ----

def change_rows(db: Session, bm: BM, limit: int = 12) -> list[dict]:
    """최근 칸 이력 (구분·개발 단계·운영 상태). 규칙은 `app/history.py` 한 곳."""
    from app import history

    return history.change_rows(db, bm, limit)


# ---- 사업 모델: 운영 현황 ----

def op_summary(db: Session, bm: BM) -> dict:
    """따르는 프로젝트 수, 진행 중 영업기회 수·예상 금액 합, 수주한 영업기회 수."""
    projects = db.scalar(select(func.count()).select_from(Project).where(Project.bm_id == bm.id)) or 0
    open_q = select(func.count(), func.coalesce(func.sum(Opportunity.amount), 0)).where(
        Opportunity.bm_id == bm.id, Opportunity.stage.in_(ontology.OPPORTUNITY_OPEN_STAGES))
    open_n, open_amount = db.execute(open_q).one()
    won = db.scalar(select(func.count()).select_from(Opportunity).where(Opportunity.bm_id == bm.id, Opportunity.stage == ontology.OPPORTUNITY_STAGE_WON)) or 0
    return {"projects": projects, "open": open_n, "open_amount": int(open_amount or 0), "won": won}


# ---- 신규 사업: AI 기획 재료 ----

def _ids(raw) -> list[int]:
    out = []
    for x in raw or []:
        try:
            n = int(x)
        except (TypeError, ValueError):
            continue
        if n not in out:
            out.append(n)
    return out


def clean_plan(db: Session, field_id, need_ids, solution_ids, business_types, memo: str) -> dict:
    """폼 값 → 저장할 기획 입력 (없는 번호는 버린다)."""
    fid = _ids([field_id])[0] if _ids([field_id]) else None
    if fid is not None and db.get(SolutionField, fid) is None:
        fid = None
    nids = [i for i in _ids(need_ids) if db.get(CustomerNeed, i) is not None]
    sids = [i for i in _ids(solution_ids) if db.get(Solution, i) is not None]
    bts = [c for c in ontology.BUSINESS_TYPES if c in set(business_types or [])]
    return {"field_id": fid, "need_ids": nids, "solution_ids": sids, "business_types": bts, "memo": (memo or "").strip()[:MEMO_MAX]}


def material_needs(db: Session, plan: dict) -> list[CustomerNeed]:
    """고른 니즈. 없으면 그 분야(분야가 없으면 전체)의 해결되지 않은 니즈 최근 것부터 최대 MAX_NEEDS 개."""
    if plan.get("need_ids"):
        rows = [db.get(CustomerNeed, i) for i in plan["need_ids"]]
        return [n for n in rows if n is not None][:MAX_NEEDS]
    stmt = select(CustomerNeed).where(CustomerNeed.status.not_in(("resolved",)))
    if plan.get("field_id"):
        stmt = stmt.where(CustomerNeed.field_id == plan["field_id"])
    return list(db.scalars(stmt.order_by(CustomerNeed.created_at.desc(), CustomerNeed.id.desc()).limit(MAX_NEEDS)))


def candidate_solutions(db: Session, plan: dict) -> list[Solution]:
    """고른 솔루션. 없으면 보류가 아닌 솔루션 (그 분야 것을 앞에), 최대 MAX_SOLUTIONS 개."""
    if plan.get("solution_ids"):
        rows = [db.get(Solution, i) for i in plan["solution_ids"]]
        return [s for s in rows if s is not None][:MAX_SOLUTIONS]
    rows = list(db.scalars(select(Solution).where(Solution.stage != ontology.STAGE_HOLD).order_by(Solution.name, Solution.id)))
    fid = plan.get("field_id")
    rows.sort(key=lambda s: (fid is None or s.field_id != fid,))
    return rows[:MAX_SOLUTIONS]


def safe(text: str) -> str:
    """프롬프트의 자료 울타리(<<<…>>>)를 글 안에서 닫거나 열지 못하게 한다 (다른 AI 작업의 `_safe` 와 같다)."""
    return (text or "").replace("<<<", "< < <").replace(">>>", "> > >")


def _one_line(text: str, limit: int = 200) -> str:
    return safe(" ".join((text or "").split())[:limit])


def prompt_values(db: Session, bm: BM) -> dict:
    plan = dict(bm.plan_input or {})
    field = db.get(SolutionField, plan["field_id"]) if plan.get("field_id") else None
    needs = material_needs(db, plan)
    sols = candidate_solutions(db, plan)
    need_lines = "\n".join(f"- [{n.id}] ({_one_line(n.customer_name, 40) or '고객 미상'}) {_one_line(n.content, 300)}" for n in needs) or "(없음)"
    sol_lines = "\n".join(
        f"- 번호 {s.id}: {_one_line(s.name, 80)} — {_one_line(s.summary, 160) or '(소개 없음)'}"
        f" (파트너 {_one_line(s.partner.name, 40) if s.partner else '없음'}; 가능한 사업방식 {', '.join(ontology.BUSINESS_TYPES[c] for c in s.business_type_codes) or '미정'})"
        for s in sols)
    hint = ""
    if plan.get("business_types"):
        hint = "사용자가 검토하려는 사업방식: " + ", ".join(f"`{c}`({ontology.BUSINESS_TYPES[c]})" for c in plan["business_types"]) + ". 이 방식들을 먼저 따져 보세요."
    others = [b.name for b in db.scalars(select(BM).where(BM.id != bm.id).order_by(BM.name))]
    from datetime import date

    from app import workspaces

    strategies = workspaces.active_strategies(db, date.today())
    strategy_text = "\n\n".join(f"### {_one_line(s.title, 120)}\n{safe((s.consensus or '').strip()[:STRATEGY_MAX]) or '(합의 내용 없음)'}" for s in strategies)
    ini_text = "\n\n".join(
        f"### {_one_line(i.title, 120)}" + (f" (사업 방향: {_one_line(i.strategy.title, 80)})" if i.strategy else "")
        + f"\n{safe((i.description or '').strip()[:INITIATIVE_MAX]) or '(설명 없음)'}" for i in bm.initiatives)
    return {
        "strategies": strategy_text or "(합의된 사업 방향이 없습니다)", "initiatives": ini_text or "(이 기획을 낸 과제가 없습니다)",
        "title": _one_line(bm.name, 120), "request_memo": safe(plan.get("memo") or "") or "(없음)",
        "field_line": f"이 기획의 분야: {field.name}" if field else "분야를 정하지 않았습니다.",
        "needs": need_lines, "solutions": sol_lines, "business_type_hint": hint,
        "materials": materials.prompt_block(materials.attached_for_ai(db, "bm", bm.id), numbered=True),
        "existing_bms": "\n".join(f"- {_one_line(n, 80)}" for n in others) or "(없음)",
    }


def clean_ideas(db: Session, bm: BM, raw_ideas: list) -> list[dict]:
    """AI 안을 다듬는다: 후보 밖 솔루션·없는 니즈 번호·모르는 사업방식은 버리고, 솔루션이 하나도 남지 않은 안은 뺀다."""
    plan = dict(bm.plan_input or {})
    allowed = {s.id for s in candidate_solutions(db, plan)}
    need_ok = {n.id for n in material_needs(db, plan)}
    given = {m.id for m in materials.attached_for_ai(db, "bm", bm.id)}
    out: list[dict] = []
    for item in raw_ideas or []:
        if not isinstance(item, dict):
            continue
        sids = [i for i in _ids(item.get("solution_ids")) if i in allowed]
        name = _one_line(str(item.get("name") or ""), 80)
        if not sids or not name:
            continue
        bt = str(item.get("business_type") or "")
        out.append({
            "name": name, "summary": _one_line(str(item.get("summary") or ""), 200),
            "solution_ids": sids, "business_type": bt if bt in ontology.BUSINESS_TYPES else "",
            "target_customers": str(item.get("target_customers") or "").strip()[:1000],
            "revenue_model": str(item.get("revenue_model") or "").strip()[:1000],
            "need_ids": [i for i in _ids(item.get("need_ids")) if i in need_ok],
            "rationale": str(item.get("rationale") or "").strip()[:2000],
            "why_now": _why_now(item.get("why_now"), given),
        })
        if len(out) >= MAX_IDEAS:
            break
    return out


MAX_WHY_NOW = 4


def _why_now(raw, given: set[int]) -> list[dict]:
    """"지금 해야 하는 이유" 문장과 그 근거 자료 번호: 고르지 않은 자료 번호는 버리고, 근거가 남지 않은 문장도 버린다 (출처 없는 시장 이야기를 두지 않게)."""
    out = []
    for x in raw if isinstance(raw, list) else []:
        text = _one_line(str(x.get("text") or ""), 300) if isinstance(x, dict) else ""
        ids = [i for i in _ids(x.get("material_ids") if isinstance(x.get("material_ids"), list) else []) if i in given] if isinstance(x, dict) else []
        if text and ids:
            out.append({"text": text, "material_ids": ids})
    return out[:MAX_WHY_NOW]


def idea_materials(idea: dict) -> list[int]:
    """안 하나가 근거로 쓴 자료 번호 (나온 순서). 화면의 출처 번호는 이 순서다."""
    return list(dict.fromkeys(i for x in idea.get("why_now") or [] for i in x.get("material_ids") or []))


def record_materials(db: Session, bm: BM) -> None:
    """AI 초안이 쓴 자료를 쓰인 곳에 남긴다 ("AI 초안 1"). 새 초안을 받으면 다시 센다. AI 대화의 인용은 그대로 둔다. 커밋은 부르는 쪽."""
    places: dict[int, list[str]] = {}
    for row in materials.view(db, "bm", bm.id):
        if kept := [p for p in row.places if not p.startswith(IDEA_PLACE)]:
            places[row.info.id] = kept
    for n, idea in enumerate(bm.ideas or [], 1):
        for i in idea_materials(idea):
            places.setdefault(i, []).append(f"{IDEA_PLACE} {n}")
    materials.record_citations(db, "bm", bm.id, places)


IDEA_PLACE = "AI 초안"


def start_ideas(db: Session, bm: BM, user: User):
    """AI 안 만들기 작업을 넣는다 (이전 작업의 결과는 쓰지 않게 `active_job_id` 를 바꾼다)."""
    from app.models import AIJob

    job = AIJob(kind="bm_ideas", input={"bm_id": bm.id}, requester_id=user.id, priority=0, status="pending")
    db.add(job)
    db.flush()
    bm.active_job_id = job.id  # 작업과 같은 커밋에서 정한다 (아주 빨리 끝난 작업이 "지난 작업"으로 버려지지 않게)
    db.commit()
    return job


IDEA_CHANGED = "그 사이 AI 초안이 바뀌었어요. 화면을 새로 고친 뒤 다시 골라 주세요."
IDEAS_RUNNING = "새 AI 초안을 만드는 중이에요. 끝난 뒤 다시 골라 주세요."


def idea_sig(idea: dict) -> str:
    """화면에 보인 안의 지문 (쓸 때 같은 안인지 확인한다). "쓴 안" 표시는 빼고 센다."""
    import hashlib
    import json

    body = {k: v for k, v in (idea or {}).items() if k != "used"}
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def _movable(db: Session, idea: dict) -> tuple[list, str, int]:
    """메모로 옮길 "지금 해야 하는 이유": (안이 근거로 쓴 자료들, 옮길 글, 옮기지 않은 문장 수). 메모는 지식 사본을 거쳐 제안 AI 가 읽으므로,
    본문을 확인하지 않은 자료(지워진 자료도)를 근거로 든 문장은 옮기지 않는다 (보안팀 확인 2026-12-31). 안에는 그대로 남아 화면에서 표시와 함께 보인다."""
    infos = materials.infos(db, idea_materials(idea))
    rows = idea.get("why_now") or []
    kept = [x["text"] for x in rows if all(i in infos and infos[i].proven for i in x.get("material_ids") or [])]
    return list(infos.values()), " ".join(kept), len(rows) - len(kept)


def held_reasons(db: Session, bm: BM, index: int) -> int:
    """이 안을 쓰면 옮기지 않는 문장 수 (알림에 적는다)."""
    ideas = bm.ideas or []
    return _movable(db, ideas[index])[2] if 0 <= index < len(ideas) else 0


def apply_idea(db: Session, bm: BM, index: int, sig: str | None = None) -> str | None:
    """"이 초안 쓰기": 한 줄 설명·대상 고객·수익 구조·대표 사업방식·솔루션을 그 안으로, 이름이 비었으면 이름도, 이유는 메모 끝에. 오류면 글.
    `sig` 는 화면에 보인 안의 지문: 그 사이 안이 바뀌었으면 쓰지 않는다. 새 안을 만드는 중이어도 쓰지 않는다."""
    from app.models import AIJob

    ideas = list(bm.ideas or [])
    if not is_new(bm):
        return NOT_NEW
    if not 0 <= index < len(ideas):
        return BAD_IDEA
    job = db.get(AIJob, bm.active_job_id) if bm.active_job_id else None
    if job is not None and job.status in ontology.JOB_ACTIVE:
        return IDEAS_RUNNING
    if sig is not None and sig != idea_sig(ideas[index]):
        return IDEA_CHANGED
    idea = ideas[index]
    given, why, _held = _movable(db, idea)

    def moved(key: str) -> str:
        text = idea.get(key) or ""
        return materials.marked(text, given, limit=1100) if materials.leans([text], given) else text  # 미확인 자료의 숫자를 옮겨 적은 칸에는 표시를 남긴다

    bm.name = bm.name.strip() or idea["name"]
    bm.summary = moved("summary") or bm.summary
    bm.target_customers = moved("target_customers") or bm.target_customers
    bm.revenue_model = moved("revenue_model") or bm.revenue_model
    if idea.get("business_type") in ontology.BUSINESS_TYPES:
        bm.business_type = idea["business_type"]
    bm.solutions = [s for s in (db.get(Solution, i) for i in idea.get("solution_ids", [])) if s is not None]
    if idea.get("rationale") or why:
        note = f"[AI 안 \"{idea['name']}\"의 이유] " + "\n".join(x for x in (moved("rationale"), f"지금 해야 하는 이유: {why}" if why else "") if x)
        bm.memo = f"{bm.memo.rstrip()}\n\n{note}".strip() if bm.memo else note
    bm.ideas = [{**x, "used": i == index} for i, x in enumerate(ideas)]  # 새 목록을 대입한다 (제자리 수정 금지)
    return None


def launch(bm: BM) -> str | None:
    """사업화된 신규 사업을 사업 모델(솔루션 준비)로 옮긴다 (운영 상태: 운영 중). 기획한 과제와의 연결(R55)은 남는다."""
    if not is_new(bm):
        return NOT_NEW
    if bm.dev_stage != "launch":
        return NOT_LAUNCH
    bm.kind = ontology.BM_KIND_EXISTING
    bm.op_status = bm.op_status or "running"
    return None
