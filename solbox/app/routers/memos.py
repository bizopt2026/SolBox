"""받은 메모(메모함): 띵즈 업무 할 일을 받아 두는 곳과, 띵즈가 부르는 받기 API.

- 화면 `/memos`: 내 메모만. "남길 메모 / 기록함 / 기록 안 함 / 전체". 받은 메모는 회의 전사록이라 `기록`을 누르면 AI가 회의록으로 정리해
  활동 기록으로 저장한다 (사용자 결정 2026-12-31). 규칙은 모두 `app/minutes.py`, 처음 값(고객·날짜)은 `app/memo_batch.py`.
- `POST /memos/record`(기록·원문만 보관), `/memos/skip`·`/memos/unskip`(기록 안 함·되돌리기): 줄 단추는 `only`(그 메모 하나), 아래 막대는 `pick`(고른 것).
- `GET /memos/busy`: 정리 중인 줄만 2초마다 다시 읽는다. `GET /memos/customer`: 적은 고객 이름이 등록된 고객인지 (다른 이름까지).
- 내 정보의 "띵즈 연결": 연결 열쇠 만들기(한 번만 보여 준다)·끊기.
- API `/api/thingz/*`: 로그인 쿠키가 아니라 `Authorization: Bearer <열쇠>` 로만 받는다. 띵즈 앱(다른 주소)이 회사 PC 브라우저에서
  부르므로 CORS 를 열고 사내망 접근 사전 요청(`Access-Control-Request-Private-Network`)에도 답한다. 쿠키를 쓰지 않으니 출처는 `*`.
"""
from __future__ import annotations

import json
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from app import activity_rows, memo_batch, minutes, notices, thingz
from app.ai import gate
from app.db import get_db
from app.idparse import parse_id
from app.knowledge import KnowledgeMirror, get_mirror
from app.main import render
from app.models import Activity, Customer, Memo, ThingzKey, User
from app import ontology
from app.routers._common import paginate
from app.security import require_user
from app import ui

router = APIRouter()
api = APIRouter(prefix="/api/thingz")

BOXES = (("todo", "남길 메모"), ("recorded", "기록함"), ("skipped", "기록 안 함"), ("all", "전체"))
BOX_OF = {minutes.SKIPPED: "skipped", minutes.TODO: "todo", minutes.BUSY: "todo", minutes.FAILED: "todo"}  # 나머지 상태는 기록함
FIRST = {minutes.FAILED: 0, minutes.BUSY: 1, minutes.REVIEW: 2}  # 탭 맨 위로 오는 묶음의 순서 (나머지는 받은 때 최신순)
GROUPS = {minutes.FAILED: "다시 볼 것", minutes.BUSY: "정리 중", minutes.REVIEW: "확인 전"}


class Row:
    """화면의 메모 한 줄."""

    def __init__(self, memo: Memo, activity: Activity | None, job, draft: memo_batch.Draft | None = None):
        self.memo, self.activity, self.job, self.draft = memo, activity, job, draft
        self.state = minutes.state_of(memo, job, activity)
        self.title = minutes.shown_title(memo) if activity is None else minutes.clean_title(activity.title) if self.state in (minutes.KEPT, minutes.SHORT) else activity.title or "(제목 없음)"
        self.long = minutes.needs_ai(memo)
        self.day = activity.date if activity is not None else draft.day if draft is not None else memo_batch.guess_day(memo)
        self.customers = [c.name for c in activity.customers] if activity is not None else []
        self.new_names = len([n for n in minutes.new_names(activity) if n["rel"] == "customers"]) if self.state == minutes.REVIEW else 0
        self.failure = minutes.failure_text(job) if self.state == minutes.FAILED else ""
        if self.state == minutes.BUSY:  # 정리 중에는 누른 때의 값을 글로만 보인다
            inp = job.input or {}
            self.customers = [inp["customer"]] if inp.get("customer") else []
            self.day = memo_batch.parse_day(str(inp.get("day") or "")) or self.day

    @property
    def mark(self) -> str:
        """다시 읽을 때 바뀌었는지 견주는 짧은 표시."""
        return f"{self.memo.id}{self.job.status[0]}" if self.state == minutes.BUSY else f"{self.memo.id}x"


def _rows(db: Session, memos: list[Memo], with_drafts: bool = True) -> list[Row]:
    ids = {m.activity_id for m in memos if m.activity_id is not None}
    acts = {a.id: a for a in db.scalars(select(Activity).where(Activity.id.in_(ids)).options(selectinload(Activity.customers)))} if ids else {}
    jobs = minutes.jobs_of(db, memos)
    drafts = memo_batch.drafts(db, memos) if with_drafts else {}
    return [Row(m, acts.get(m.activity_id), jobs.get(m.record_job_id), drafts.get(m.id)) for m in memos]


def _find(stmt, q: str):
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return stmt.where(or_(Memo.title.like(like, escape="\\"), Memo.notes.like(like, escape="\\"), Memo.project.like(like, escape="\\")))


@router.get("/memos")
def memo_list(request: Request, box: str = "todo", q: str = "", page: str = "1", user: User = Depends(require_user), db: Session = Depends(get_db)):
    stmt, q = minutes.visible_memos(user), q.strip()
    if q:
        stmt = _find(stmt, q)
    memos = list(db.scalars(stmt.order_by(Memo.received_at.desc(), Memo.id.desc())))
    review = {i for i in db.scalars(select(Activity.id).where(Activity.review_state == ontology.REVIEW_PENDING, Activity.created_by_id == user.id))}
    jobs = minutes.jobs_of(db, memos)

    def state(m: Memo) -> str:  # 모든 메모의 상태 (줄을 그리는 이 쪽 말고는 활동 기록을 읽지 않는다)
        if m.activity_id is not None:
            return minutes.REVIEW if m.activity_id in review else minutes.RECORDED
        return minutes.state_of(m, jobs.get(m.record_job_id))

    states = {m.id: state(m) for m in memos}
    where = {i: BOX_OF.get(s, "recorded") for i, s in states.items()}
    counts = {code: sum(1 for b in where.values() if b == code) for code, _ in BOXES[:3]} | {"all": len(memos)}
    if box not in dict(BOXES):
        box = "todo"
    shown = sorted((m for m in memos if box == "all" or where[m.id] == box), key=lambda m: FIRST.get(states[m.id], 9))  # 안정 정렬: 묶음 안은 최신순 그대로
    pg = paginate(shown, page)
    if (parse_id(page) or 0) > pg.pages:  # 기록해서 마지막 쪽이 없어졌으면 처음이 아니라 지금의 마지막 쪽
        pg = paginate(shown, pg.pages)
    waiting = sum(1 for s in states.values() if s == minutes.REVIEW)
    tabs = [t._replace(keep=t.code in ("todo", "skipped"), badge=waiting if t.code == "recorded" else 0) for t in ui.seg_tabs(request, "box", list(BOXES), counts, box, len(memos), with_all=False)]
    rows = _rows(db, list(pg.items))
    typing = any(r.state in (minutes.TODO, minutes.FAILED) for r in rows)
    names = list(db.scalars(select(Customer.name).order_by(Customer.name).limit(memo_batch.CUSTOMER_LIST_MAX))) if typing else []
    undo = [i for i in (request.query_params.get("undo_id") or "").split(",") if parse_id(i) is not None][:memo_batch.MAX_BATCH]
    key = db.get(ThingzKey, user.id)
    first = next((m.id for m in memos if states[m.id] == minutes.REVIEW), None)
    do = None if q or box == "skipped" or (box == "recorded" and not waiting) else _do_now(box, waiting, first, counts["todo"], key is not None, gate.ai_is_off(request))
    return render(request, "memos/list.html", pg=pg, rows=rows, q=q, box=box, tabs=tabs, connected=key is not None, last_seen=key.last_used_at if key is not None else None, do=do, counts_any=bool(memos),
                  groups=GROUPS, group_counts={s: sum(1 for i, x in states.items() if x == s and (box == "all" or where[i] == box)) for s in GROUPS},
                  undo=undo, customer_names=names, waiting=waiting, todo_count=counts["todo"], **_row_ctx())


PRIVATE = "긴 메모의 원문은 나만 봐요. 짧은 메모는 내용 그대로 팀이 봐요."


def _do_now(box: str, waiting: int, first: int | None, todo: int, connected: bool, ai_off: bool) -> dict:
    """화면의 큰 글 (모양 규칙 7-7 라): {"text", "notes", "act": (글, 주소) | None, "second"}. 확인할 회의록 → 남길 메모 → 띵즈 연결 → 없음."""
    def say(text: str, *notes: str, act=None, second=None) -> dict:
        return {"text": text, "notes": notes, "act": act, "second": second}

    if waiting:
        return say(f"회의록 {waiting}건을 확인해요", "읽고 맞으면 팀이 함께 쓰기 시작해요. 전사록 원문은 나만 봐요.", act=("확인하기", ("" if box == "recorded" else "/memos?box=recorded") + f"#memo-{first}"))
    if todo:
        return say("남길 메모를 골라요", "지금은 AI가 꺼져 있어 짧은 메모만 기록할 수 있어요." if ai_off else "고르면 AI가 회의록으로 정리해요.", PRIVATE)
    if not connected:
        return say("띵즈와 이어요", "이으면 띵즈의 업무 할 일이 여기에 저절로 모여요.", "연결 열쇠를 만들어 띵즈 설정의 솔박스에 넣으면 돼요.", act=("띵즈 연결하기", "/account#thingz"), second=("활동 기록 쓰기", "/activities/new"))
    return say("새로 온 메모가 없어요", "띵즈에서 메모를 보내면 여기에 와요.")


def _row_ctx() -> dict:
    return dict(place=thingz.place, status_labels=thingz.STATUS_LABELS, kinds=ontology.ACTIVITY_KINDS, uncertain=minutes.UNCERTAIN)


@router.get("/memos/busy")
def busy_rows(request: Request, at: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)):
    """정리 중인 줄의 지금 모습. `at` = "12p,13r" (메모 번호 + 화면이 아는 작업 상태). 바뀐 줄만 돌려주고, 남은 것이 있으면 다시 묻는다."""
    known = {n: mark for mark in at.split(",")[:200] if (n := parse_id(mark[:-1])) is not None}
    memos = list(db.scalars(minutes.visible_memos(user).where(Memo.id.in_(known)).order_by(Memo.received_at.desc(), Memo.id.desc()))) if known else []
    rows = _rows(db, memos)
    busy = [r for r in rows if r.state == minutes.BUSY]
    return render(request, "memos/_busy.html", rows=rows, changed=[r for r in rows if r.mark != known.get(r.memo.id)], busy=busy,
                  saved=sum(1 for r in rows if r.activity is not None), **_row_ctx())


@router.get("/memos/customer")
def check_customer(name: str = "", user: User = Depends(require_user), db: Session = Depends(get_db)) -> JSONResponse:
    """적은 이름이 등록된 고객 하나를 가리키나 (다른 이름·회사 표지까지 보는 저장과 같은 규칙). 막지 않고 알리기만 한다."""
    name = name.strip()[:200]
    return JSONResponse({"known": not name or activity_rows.load_index(db).customer_id(name) is not None})


def _back(form, code: str, **extra) -> Response:
    """하던 자리로: 같은 탭·찾는 말·쪽."""
    keep = {k: str(form.get(k) or "") for k in ("box", "q", "page")}
    if keep["box"] not in dict(BOXES):
        keep["box"] = ""
    query = {k: v for k, v in (keep | extra).items() if v and (k, v) not in (("box", "todo"), ("page", "1"))}
    return notices.redirect("/memos" + (f"?{urlencode(query)}" if query else ""), code)


def _picked(form) -> list[str]:
    """줄 단추(`only`, 원문만 보관은 `keep`)면 그 메모 하나, 아니면 고른 것(`pick`)."""
    only = str(form.get("only") or form.get("keep") or "")
    return [only] if only else [str(x) for x in form.getlist("pick")]


@router.post("/memos/record")
async def record_memos(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db), mirror: KnowledgeMirror = Depends(get_mirror)):
    """`기록`: 긴 메모(전사록)는 메모마다 AI 정리에 걸고, 짧은 메모는 바로 저장한다. `keep=<번호>` 는 그 메모의 `원문만 보관`(AI에 보내지 않음).
    줄마다 `customer_<번호>`·`kind_<번호>`·`date_<번호>`, 그 줄을 긴 메모로 보였는지 짧은 메모로 보였는지 `saw_<번호>`(안내와 저장이 어긋나지 않게: `minutes.press`). 같은 메모를 두 번 보내도 한 건이다 (`minutes.press`: 메모의 상태로 가린다)."""
    from app.records import sync_all
    from app.routers.activities import review_linked

    form = await request.form()
    ids = _picked(form)
    values = {n: {k: str(form.get(f"{k}_{n}") or "") for k in ("customer", "kind", "date", "saw")} for i in ids if (n := parse_id(i)) is not None}
    done = minutes.press(db, user, ids, values, ai_off=gate.ai_is_off(request), keep_only=bool(form.get("keep")))
    for a in done.saved:
        db.refresh(a)
        sync_all(mirror, a)
        if minutes.for_ai(a):
            review_linked(db, a, user, request)
    if done.unseen and not (done.saved or done.queued or done.off):
        return _back(form, "memo_now_short" if all(v["saw"] for v in values.values()) else "memo_see_short")
    if not (done.saved or done.queued or done.off):
        return _back(form, "memo_again" if done.again else "memo_batch_none")
    if form.get("keep") and done.saved:
        return _back(form, f"memo_kept.{done.unlinked}")
    return _back(form, f"memo_batch.{len(done.saved)}.{done.queued}.{done.unlinked}.{done.off}" + (f".{done.unseen}" if done.unseen else ""))


@router.post("/memos/skip")
async def skip_memos(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """`기록 안 함`: 묻지 않고 옮기고 되돌리기를 보인다. 정리 중이거나 기록한 메모는 옮기지 않는다."""
    form = await request.form()
    moved = minutes.skip(db, user, _picked(form))
    if not moved:
        return _back(form, "memo_skip_none")
    return _back(form, f"memo_skipped.{len(moved)}", undo_id=",".join(map(str, moved)))


@router.post("/memos/unskip")
async def unskip_memos(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    form = await request.form()
    return _back(form, "memo_unskipped" if minutes.unskip(db, user, _picked(form)) else "memo_unskip_none")


# ---------- 내 정보 › 띵즈 연결 ----------

@router.post("/account/thingz-key")
def make_key(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    """새 연결 열쇠 (전 열쇠는 바로 못 쓴다). 열쇠는 이 응답에만 보인다 (다시 보여 줄 수 없다)."""
    from app.routers.account import _page

    key = thingz.new_key(db, user)
    return _page(request, user, new_key=key)


@router.post("/account/thingz-key/disconnect")
def delete_key(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    thingz.drop_key(db, user)
    return notices.redirect("/account", "thingz_disconnected")


# ---------- 띵즈가 부르는 API ----------

def _cors(resp: Response) -> Response:
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    resp.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
    resp.headers["Access-Control-Allow-Private-Network"] = "true"  # 인터넷 주소의 띵즈가 사내망의 솔박스를 부르는 사전 요청 (Chrome)
    resp.headers["Access-Control-Max-Age"] = "600"
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _json(status: int, **body) -> Response:
    return _cors(JSONResponse(body, status_code=status))


@api.options("/memos")
@api.options("/ping")
def preflight() -> Response:
    return _cors(Response(status_code=204))


def _who(request: Request, db: Session) -> User | None:
    return thingz.user_for_key(db, request.headers.get("authorization"))


@api.get("/ping")
def ping(request: Request, db: Session = Depends(get_db)) -> Response:
    """띵즈 설정의 "연결 확인": 열쇠가 맞으면 누구의 메모함인지."""
    user = _who(request, db)
    if user is None:
        return _json(401, ok=False, error="연결 열쇠가 맞지 않아요. 솔박스 내 정보에서 새 열쇠를 만들어 넣어 주세요.")
    db.commit()
    return _json(200, ok=True, name=user.name or user.username)


@api.post("/memos")
async def receive(request: Request, db: Session = Depends(get_db)) -> Response:
    """띵즈 업무 할 일 묶음 `{"items": [...]}` 을 열쇠 주인의 메모로 (같은 할 일은 고쳐 쓴다)."""
    user = _who(request, db)
    if user is None:
        return _json(401, ok=False, error="연결 열쇠가 맞지 않아요. 솔박스 내 정보에서 새 열쇠를 만들어 넣어 주세요.")
    body = await request.body()
    if len(body) > thingz.MAX_BODY_BYTES:
        return _json(413, ok=False, error="한 번에 보낸 내용이 너무 커요.")
    try:
        data = json.loads(body.decode("utf-8"))
        result = thingz.save_items(db, user, data.get("items") if isinstance(data, dict) else None)
    except (ValueError, UnicodeDecodeError) as e:  # json.JSONDecodeError·thingz.BadItems 포함
        db.rollback()
        return _json(400, ok=False, error=str(e) if isinstance(e, thingz.BadItems) else "보낸 내용을 읽지 못했어요.")
    return _json(200, ok=True, **result)
