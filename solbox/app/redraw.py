"""POST 가 화면을 다시 그릴 때 GET 과 같은 보기 범위로 그린다 (2027-01-01).

보기 범위는 GET 세션에 달린다 (`visibility.py`). POST 가 오류·충돌로 그리는 화면도 같은 범위가 되게, 화면을 그리는 함수마다 `@redraws` 를 단다:

- GET 이면 그대로 부른다 (세션에 이미 보기 범위가 있다).
- 그 밖이면 저장하지 않은 변경을 되돌리고, **새 세션**에 GET 과 같은 보기 범위를 단 뒤, 받은 인자의 기록을 그 세션에서 다시 읽어 부른다.
  읽어 둔 연결은 옛 세션에 남고 화면에는 오지 않는다. 사용자가 쓴 글은 글 그대로 넘어온다 (부르는 쪽이 먼저 만들어 둔다).
- 다시 읽었을 때 볼 수 없거나 지워진 기록이면: 인자로 바로 받은 것은 404 (GET 과 같다), 목록 안의 것은 빠진다.

되돌리기는 이 요청이 아직 커밋하지 않은 것만 없앤다. 폼 표(`guards.Once`)·AI 작업·이력처럼 따로 커밋한 것은 그대로다.
새 화면에서 잊지 않게 `main.render` 가 `check` 를 부른다: 시험에서는 바로 실패하고(`STRICT`), 운영에서는 기록을 남기고 그 세션에라도 보기 범위를 단다.
"""
from __future__ import annotations

import copy
import dataclasses
import functools
import logging
from collections.abc import Callable, Iterable
from itertools import chain
from types import SimpleNamespace

from fastapi import HTTPException, Request
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

from app import visibility
from app.models import Base, User

log = logging.getLogger(__name__)

STRICT = False  # 시험은 켠다 (tests/conftest.py)
READS = ("GET", "HEAD")
PLAIN = ("error.html", "auth/login.html")  # 기록을 그리지 않는 화면
KEPT_INFO = ("user_id", "ai_off")  # 새 세션에 옮길 요청의 표시
DEPTH = 6  # 인자 안의 목록·사전을 따라가는 깊이


def redraws(fn: Callable) -> Callable:
    """화면을 그리는 함수에 단다. 인자에 `Request` 가 있어야 한다 (DB 세션은 없으면 요청의 것)."""

    @functools.wraps(fn)
    def page(*args, **kwargs):
        request = _find(Request, args, kwargs)
        if request.method in READS or active(request) or getattr(request.state, "user", None) is None:
            return fn(*args, **kwargs)
        return _again(fn, request, _find(Session, args, kwargs) or request.state.scope_db, args, kwargs)

    page.redraws = True
    return page


def active(request: Request) -> bool:
    return getattr(request.state, "redraw", None) is not None


def _find(kind: type, args: tuple, kwargs: dict):
    return next((a for a in chain(args, kwargs.values()) if isinstance(a, kind)), None)


def _again(fn: Callable, request: Request, db: Session, args: tuple, kwargs: dict):
    user = request.state.user
    user_id = sa_inspect(user).identity[0]
    db.rollback()
    with request.app.state.session_factory() as fresh:
        fresh.info.update({k: db.info[k] for k in KEPT_INFO if k in db.info})
        me = fresh.get(User, user_id)
        if me is None:
            raise HTTPException(status_code=404, detail=visibility.NOT_FOUND)
        visibility.scope_reads(fresh, me)
        swap = _Swap(db, fresh)
        request.state.user, request.state.redraw = me, fresh
        try:
            return fn(*(swap.top(a) for a in args), **{k: swap.top(v) for k, v in kwargs.items()})
        finally:
            request.state.user, request.state.redraw = user, None


class _Gone:
    """다시 읽을 수 없는 기록의 자리."""


class _Swap:
    """옛 세션의 기록을 새 세션에서 다시 읽은 것으로 바꾼다. 목록·사전·묶음 안까지 보고, 저장한 적 없는 기록은 그대로 둔다."""

    def __init__(self, old: Session, new: Session):
        self.old, self.new = old, new

    def top(self, value):
        out = self.deep(value, 0)
        if out is _Gone:
            raise HTTPException(status_code=404, detail=visibility.NOT_FOUND)
        return out

    def deep(self, value, depth: int):
        if value is self.old:
            return self.new
        if isinstance(value, Base):
            state = sa_inspect(value)
            if state.identity is None or state.session is self.new:
                return value
            pk = state.identity
            found = self.new.get(type(value), pk[0] if len(pk) == 1 else pk)
            return _Gone if found is None else found
        if depth >= DEPTH or isinstance(value, (str, bytes, int, float, type(None))):
            return value
        return self.inside(value, depth + 1)

    def inside(self, value, depth: int):
        if isinstance(value, dict):
            return self.rebuilt(value, value.values(), lambda items: dict(zip(value, items)), depth)
        if isinstance(value, tuple) and hasattr(value, "_fields"):
            return self.rebuilt(value, value, type(value)._make, depth)
        if type(value) in (list, tuple, set, frozenset):
            new = [self.deep(v, depth) for v in value]
            return value if all(a is b for a, b in zip(new, value)) else type(value)(v for v in new if v is not _Gone)
        if (names := _names(value)) is not None:
            return self.rebuilt(value, [getattr(value, n) for n in names], lambda items: _with(value, names, items), depth)
        return value

    def rebuilt(self, value, items, build, depth: int):
        """안에 바뀐 것이 있을 때만 새로 만든다. 다시 읽을 수 없는 기록의 자리는 비운다."""
        old = list(items)
        new = [None if (v := self.deep(x, depth)) is _Gone else v for x in old]
        return value if all(a is b for a, b in zip(new, old)) else build(new)


def _names(value) -> list[str] | None:
    """안을 볼 수 있는 묶음(데이터 클래스·SimpleNamespace)의 칸 이름."""
    if isinstance(value, SimpleNamespace) or (dataclasses.is_dataclass(value) and not isinstance(value, type)):
        return list(vars(value)) if hasattr(value, "__dict__") else [f.name for f in dataclasses.fields(value)]
    return None


def _with(value, names: Iterable[str], items: Iterable):
    out = copy.copy(value)
    for name, item in zip(names, items):
        object.__setattr__(out, name, item)
    return out


# ---- 빠뜨린 화면 알아내기 ----

def check(request: Request, template: str, ctx: dict) -> None:
    """`main.render` 가 그리기 전에 부른다: POST 가 `redraws` 없이 화면을 그리는가."""
    user = getattr(request.state, "user", None)
    if request.method in READS or template in PLAIN or user is None:
        return
    fresh = getattr(request.state, "redraw", None)
    if fresh is None:
        if STRICT:
            raise AssertionError(f"{template}: POST 가 @redraws 없이 화면을 그려요 (app/redraw.py)")
        log.error("보기 범위를 맞추지 않고 다시 그린 화면: %s %s", request.method, template)
        db = getattr(request.state, "scope_db", None)
        if db is not None:
            visibility.scope_reads(db, user)
    elif STRICT and (left := stale(ctx, fresh)):
        raise AssertionError(f"{template}: 옛 세션의 기록이 화면에 넘어가요: {sorted(set(left))} (app/redraw.py)")


def stale(ctx, fresh: Session, depth: int = 0, at: str = "") -> list[str]:
    """화면에 넘기는 값 가운데 새 세션이 아닌 다른 세션의 기록이 있는 자리."""
    if isinstance(ctx, Base):
        session = sa_inspect(ctx).session
        return [f"{at}={type(ctx).__name__}"] if session is not None and session is not fresh else []
    if depth > DEPTH or isinstance(ctx, (str, bytes, int, float, type(None))):
        return []
    if isinstance(ctx, dict):
        pairs = ctx.items()
    elif isinstance(ctx, (list, tuple, set, frozenset)):
        pairs = enumerate(ctx)
    elif (names := _names(ctx)) is not None:
        pairs = [(n, getattr(ctx, n)) for n in names]
    else:
        return []
    return [x for k, v in list(pairs) for x in stale(v, fresh, depth + 1, f"{at}.{k}" if at else str(k))]
