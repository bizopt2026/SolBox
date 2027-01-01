"""구성안 한 장에서 문장 하나만 고치기, 빼기, 적기 (모양 규칙 7-10 가, 2027-01-01). 저장하지 않는다: 새 장 dict 를 돌려주고, 저장과 되돌리기는 `proposals.save_outline` 이 한다.

자리(`path`)는 장 dict 안의 길이다: ("key_message",), ("bullets", 1), ("steps", 0, "detail"). 그 자리를 하나로 짚을 수 없는 글(핵심 수치, 그래프 값, 묶어 보이는 줄)은 None: 글 고치기 전체로 보낸다.
빼기는 빼도 모양이 남는 자리만 한다. 표, 카드 한 장, 도식과 단계, 좌우가 짝인 줄은 하나를 빼면 빈 칸이 생기거나 짝이 밀리므로 고치기만 한다."""
from __future__ import annotations

import copy

VALUE_MAX = 500  # 한 번에 적는 글의 길이
BULLETS_MAX = 6  # 글머리가 이보다 많으면 적은 글을 부제로
_LISTS = ("bullets", "how", "remains", "decide", "left", "right")
_BLANK_OK = ("how", "remains", "decide")  # 다른 줄과 같은 순서라 비울 수 있는 칸 (폼에서는 "-")
_ROWS = (("kpis", ("note",)), ("nodes", ("label", "detail")), ("steps", ("detail", "output")))


def _places(slide: dict):
    """(자리, 그 글). 순서는 `slide_text.units` 와 같다."""
    for key in ("key_message", "subtitle"):
        yield (key,), slide.get(key)
    for key in _LISTS:
        for i, v in enumerate(slide.get(key) or []):
            yield (key, i), v
    for key, names in _ROWS:
        for i, row in enumerate(slide.get(key) or []):
            if isinstance(row, dict):
                yield from (((key, i, name), row.get(name)) for name in names)
    yield ("note",), slide.get("note")
    if slide.get("kind") == "table":
        for r, row in enumerate(slide.get("rows") or []):
            if isinstance(row, (list, tuple)):
                yield from (((("rows", r, c), v)) for c, v in enumerate(row))
    yield ("title",), slide.get("title")


def _at(slide: dict, path: tuple) -> str:
    value = slide
    for step in path:
        value = value[step]
    return str(value)


def find(slide: dict, at: str, piece: str) -> tuple[tuple, str] | None:
    """(자리, 고칠 글). `at` 은 화면의 칸 원글, `piece` 는 그 안의 한 문장 (`slide_text.Spot`). 묶어 보인 글("준비: 땅을 살펴요")이면 칸의 글 전체."""
    for path, value in _places(slide):
        if isinstance(value, str) and value.strip() and (value == at or (not at and path == ("title",) and value.strip() == piece)):
            return path, piece if piece in value else value.strip()
    return None


def _put(slide: dict, path: tuple, value: str) -> dict:
    out = copy.deepcopy(slide)
    box = out
    for step in path[:-1]:
        box = box[step]
    box[path[-1]] = value
    return out


def clean(value: str, path: tuple | None = None) -> str:
    """한 줄로. 표와 도식의 칸은 폼이 `|` 로 나누어 적으므로 그 글자를 바꾼다."""
    text = " ".join(str(value or "").split())
    return text.replace("|", "/") if path and path[0] in ("rows", "nodes", "kpis") else text


def fix(slide: dict, path: tuple, piece: str, value: str) -> dict:
    """그 문장을 `value` 로 바꾼 장."""
    return _put(slide, path, _at(slide, path).replace(piece, clean(value, path), 1))


def _alone(slide: dict, path: tuple, piece: str) -> bool:
    """그 칸에 이 문장뿐인가."""
    return not _at(slide, path).replace(piece, "", 1).strip()


def can_cut(slide: dict, path: tuple, piece: str) -> bool:
    if path[0] in ("title", "rows"):
        return False
    if not _alone(slide, path, piece):  # 한 칸에 문장이 여럿이면 그 하나만 뺀다
        return True
    if path[0] == "bullets":
        return len(slide["bullets"]) > 1
    if path[0] in ("left", "right"):  # 위험과 대응, 도입 전후는 좌우가 한 짝이다
        return slide.get("kind") == "two_column" and not slide.get("variant") and not slide.get("decide") and not slide.get("how") and len(slide[path[0]]) > 1
    return path[0] in ("key_message", "subtitle", "note", *_BLANK_OK) or path[-1] in ("note", "output")


def cut(slide: dict, path: tuple, piece: str) -> dict:
    """그 문장을 뺀 장. 글머리를 통째로 빼면 같은 순서의 아이콘과 보조 글도 함께 뺀다."""
    if not _alone(slide, path, piece):
        return _put(slide, path, " ".join(_at(slide, path).replace(piece, " ", 1).split()))
    if path[0] not in ("bullets", "left", "right"):
        return _put(slide, path, "")
    out, i = copy.deepcopy(slide), path[1]
    del out[path[0]][i]
    for key in ("icons", "how", "remains", "rows") if path[0] == "bullets" else ():
        if isinstance(out.get(key), list) and i < len(out[key]):
            del out[key][i]
    return out


def add(slide: dict, name: str, value: str) -> dict:
    """비어 있던 것을 적어 넣은 장. 값만 적었으면 이름을 앞에 붙인다("설치 일정: 3월 10일"). 그 종류가 그리는 칸에 넣는다: 글머리, 그림 아래 한 줄, 나머지는 제목 아래 부제."""
    text, kind = clean(value), slide.get("kind")
    if name and len(text) <= 20 and name not in text:
        text = f"{name}: {text}"
    if kind in ("bullets", "closing") and len(slide.get("bullets") or []) < BULLETS_MAX:
        return {**copy.deepcopy(slide), "bullets": [*(slide.get("bullets") or []), text]}
    key = "note" if kind in ("kpi", "chart", "diagram") else "key_message" if kind == "closing" else "subtitle"
    return {**copy.deepcopy(slide), key: " · ".join(x for x in (str(slide.get(key) or "").strip(), text) if x)}
