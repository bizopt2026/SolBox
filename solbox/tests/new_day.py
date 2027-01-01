"""시험을 돌리는 사이 날짜가 바뀌어도 맞게 (2027-01-01). 시험 파일은 `TODAY = date.today()` 를 불러올 때 한 번 정하는데, 앱은 화면을 그릴 때마다 오늘을 읽는다.
전체 시험이 자정(클라우드는 UTC, 한국 오전 9시)을 넘기면 둘이 하루 어긋나 앱과 상관없이 떨어졌다. 날이 바뀌었으면 시험 하나를 시작하기 전에 그런 값을 다시 정한다."""
from __future__ import annotations

import ast
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).parent
_day = date.today()


def _reads_today(node: ast.AST, fresh: set[str]) -> bool:
    return any(isinstance(n, ast.Attribute) and n.attr == "today" or isinstance(n, ast.Name) and n.id in fresh for n in ast.walk(node))


def refresh(modules) -> None:
    """`date.today()` 로 정한 모듈 값과 그 값으로 만든 값을 위에서부터 다시 정하고, 다른 시험 파일이 가져다 쓴 같은 값도 바꾼다."""
    modules, swapped = list(modules), {}
    for m in modules:
        fresh: set[str] = set()
        for node in ast.parse(Path(m.__file__).read_text(encoding="utf-8")).body:
            if not (isinstance(node, ast.Assign) and not isinstance(node.value, ast.Lambda) and _reads_today(node.value, fresh)):
                continue
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
            old = {n: getattr(m, n, None) for n in names}
            exec(compile(ast.Module([node], []), m.__file__, "exec"), m.__dict__)  # noqa: S102  우리 시험 파일의 한 줄
            fresh.update(names)
            swapped.update({id(v): (v, getattr(m, n)) for n, v in old.items() if v is not None})
    for m in modules:
        for name, value in list(vars(m).items()):
            if id(value) in swapped and swapped[id(value)][0] is value:
                setattr(m, name, swapped[id(value)][1])


def check() -> None:
    global _day
    if date.today() == _day:
        return
    _day = date.today()
    refresh(m for m in list(sys.modules.values()) if (f := getattr(m, "__file__", None)) and Path(f).parent == HERE and Path(f).name.startswith("test_"))
