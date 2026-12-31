"""고객용 장의 글 거르기: 고객에게 보이면 안 되는 글(확인하지 않은 자료에만 있는 숫자, 연락처)을 장의 모든 칸에서 한 번에 뺀다 (`materials.customer_outline`).

칸마다 빼는 법이 다르지만 마지막에 고객에게 보이는 글 전체(`proposals._visible_texts`)를 다시 본다: 하나라도 남으면 그 장을 넣지 않으므로, 새 칸이 생겨 여기서 빠뜨려도 고객용에는 나오지 않는다.
빼는 법: 짝을 이루는 칸은 같은 자리에서 함께 뺀다. 그래프는 한 값만 빼면 뜻이 바뀌므로 통째로, 표의 머리글은 그 열을, 줄 이름은 그 줄을 뺀다. 제목은 섹션 이름으로 바꾼다."""
from __future__ import annotations

import copy
from collections.abc import Callable

ONE_LINE = ("key_message", "subtitle", "left_title", "right_title", "note", "unit", "center", "axis_x", "axis_y")
CLOSING_TITLE = "다음 단계"


def filtered(slide: dict, bad: Callable[[str], bool], why: str) -> dict | None:
    """`bad` 인 글을 뺀 장의 사본 (`_cut` 에 까닭 `why` 를 더한다). 뺄 것이 없으면 그대로, 남는 것이 없어 장이 되지 않으면 None."""
    from app import deck
    from app.proposals import _visible_texts, extra_main

    def hit(*texts) -> bool:
        return any(bad(str(t)) for t in texts if t is not None)

    if not hit(*_visible_texts(slide)):
        return slide
    s = copy.deepcopy(slide)
    kind, variant, diagram = s.get("kind"), s.get("variant") or "", s.get("diagram_type") if s.get("kind") == "diagram" else ""
    size = {k: len(s.get(k) or []) for k in ("bullets", "left", "right", "steps", "kpis", "nodes", "rows")}
    gone: dict[str, set[int]] = {k: set() for k in size}

    for key in ONE_LINE:
        if hit(s.get(key)):
            s[key] = ""

    # 줄 목록
    for key in ("bullets", "left", "right"):
        gone[key] = {i for i, x in enumerate(s.get(key) or []) if hit(x)}
    if size["left"] == size["right"] and (variant == "risk_cards" or diagram == "before_after" or deck._paired_rows(slide)):  # 좌우가 한 짝
        gone["left"] = gone["right"] = gone["left"] | gone["right"]
    gone["kpis"] = {i for i, k in enumerate(s.get("kpis") or []) if hit(*(k.get(f) for f in ("value", "unit", "label", "note")))}
    for i, node in enumerate(s.get("nodes") or []):
        if hit(node.get("label")):
            gone["nodes"].add(i)
        node.update({f: "" for f in ("detail", "group") if hit(node.get(f))})
    for i, step in enumerate(s.get("steps") or []):
        if hit(step.get("name")):
            gone["steps"].add(i)
        step.update({f: "" for f in ("detail", "output") if hit(step.get(f))})
        if step.get("tasks"):
            step["tasks"] = [t for t in step["tasks"] if not hit(t)]

    # 표. 요약 장의 `rows` 는 글머리와 짝이라 칸만 뺀다
    if kind == "table":
        columns = s.get("columns") or []
        lost = {i for i, c in enumerate(columns) if i and hit(c)}
        s["columns"] = [("" if hit(c) else c) for i, c in enumerate(columns) if i not in lost]
        rows = []
        for i, row in enumerate(s.get("rows") or []):
            cells = [("" if hit(c) else c) for j, c in enumerate(row) if j not in lost]
            if row and (hit(row[0]) or any(str(c).strip() for c in row[1:]) and not any(str(c).strip() for c in cells[1:])):
                gone["rows"].add(i)
            rows.append(cells)
        s["rows"] = rows
    else:
        s["columns"] = [c for c in s.get("columns") or [] if not hit(c)]
        s["rows"] = [[c for c in row if not hit(c)] for row in s.get("rows") or []]
        gone["rows"] = set(gone["bullets"]) if kind == "bullets" else set()

    # 그래프: 값 하나만 빼면 합계와 흐름의 뜻이 바뀐다
    series = [x for x in s.get("series") or [] if isinstance(x, dict)]
    if hit(*(s.get("categories") or []), *(x.get("name") for x in series), *(v for x in series for v in x.get("values") or [])):
        s.update(series=[], categories=[], chart_type="")
        if kind == "chart":
            return None

    # 짝이 되는 칸과 아이콘
    for key in ("remains", "decide", "how"):
        if values := s.get(key):
            out = gone.get(extra_main(key, slide), set())
            values = [("" if hit(v) else v) for i, v in enumerate(values) if i not in out]
            s[key] = values if any(values) else []
    if s.get("icons"):
        main = "left" if diagram == "before_after" else deck.ICON_ITEMS.get(variant, "")
        out = set(gone.get(main, set()))
        if variant == "steps_evidence":  # 단계 다음에 목록 순서로 이어진다
            out |= {size["steps"] + i for i in gone["right"]}
        s["icons"] = [ic for i, ic in enumerate(s["icons"]) if i not in out]
    for key, out in gone.items():
        if s.get(key):
            s[key] = [x for i, x in enumerate(s[key]) if i not in out]
    if kind == "bullets" and not any(s["rows"]):
        s["rows"] = []
    if s.get("cover_facts"):
        s["cover_facts"] = [f for f in s["cover_facts"] if not hit(f.get("value"), f.get("label"))]

    # 장이 되는가
    needs = {"bullets": ("bullets",), "two_column": ("left", "right"), "steps": ("steps",), "kpi": ("kpis",), "table": ("rows",),
             "diagram": ("left", "right") if diagram == "before_after" else ("nodes",)}.get(kind, ())
    if any(size[k] and not s[k] for k in needs) or kind == "table" and len(s["columns"]) < 2 or kind == "diagram" and size["nodes"] > 1 and len(s["nodes"]) < 2:
        return None
    if hit(s.get("title")):
        section = str(s.get("section") or "").strip()
        if kind not in ("cover", "closing") and (not section or hit(section)):
            return None
        s["title"] = "" if kind == "cover" else CLOSING_TITLE if kind == "closing" else section  # 표지 제목은 `customer_deck` 이 채운다
    if hit(*_visible_texts(s)):  # 위에서 다루지 않은 칸이 있다
        if kind not in ("cover", "closing"):
            return None
        s = {k: s.get(k) for k in ("kind", "variant", "cover_art", "title", "sources", "checked")}
    return {**s, "_cut": [*(slide.get("_cut") or []), why]}
