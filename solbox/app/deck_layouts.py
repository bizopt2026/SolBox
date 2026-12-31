"""제안서 장 모양 7종: 아이콘 카드·핵심 요약 흐름·위험과 대응 카드·비교표·로드맵 화살표·육각 배지·해결 링.

`deck._draw_body` 가 장에 `variant` 가 있고 `fits` 가 참이면 여기서 그린다. 한도를 넘거나 글이 들어가지 않는 장은 `deck.paginate` 가 `variant` 를 비워
기본 모양으로 그린다 (보조 내용은 `fold_extras` 가 본문 줄에 접어 넣어 글이 사라지지 않는다).

배치 원칙 (사용자 요청 2026-12-30: "큰 카드에 짧은 글만 떠 있다"):
- 글자 크기는 역할마다 하나다 (`deck.T_*`): 이름 18, 설명 14, 이름표 12, 큰 숫자 40.
- 설명은 글 높이만큼의 상자에 위쪽 정렬로 이름 바로 아래에 붙인다. 이름이 두 줄이면 설명이 그만큼 내려간다 (높이는 모두 `_text_h` 로 재서 쌓는다).
- 카드 높이는 글에 맞춘다. 남는 자리는 보조 구역(숫자 띠·그래프)이 쓰고, 보조 내용이 없고 글이 적으면 카드 대신 **가로 줄**(이름 칸 → 설명 칸)로 바꿔 채운다.
도형 이름: 모양마다 맨 처음 그리는 도형 하나가 `모양 <variant>` (시험·검사용), 아이콘 그림은 `아이콘`, 아이콘이 없을 때의 번호는 `아이콘 번호`.
"""
from __future__ import annotations

from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

from app import deck as D
from app import deck_icons

LIMITS = {
    "icon_cards": (3, 5), "summary_flow": (3, 3), "risk_cards": (2, 4), "roadmap": (3, 5), "hex": (2, 4), "ring": (4, 4),
    "chart_reasons": (2, 4), "split_causes": (2, 4), "cause_method": (2, 5), "steps_evidence": (3, 5),
}

# --- 간격 (인치): 모양 7종이 같이 쓴다. 다듬을 때는 여기만 고친다 ---
PAD = 0.25            # 카드 안 좌우 여백
PAD_V = 0.22          # 카드 안 위아래 여백
NAME_GAP = 0.04       # 이름과 설명 사이
BLOCK_GAP = 0.16      # 카드 안 덩어리 사이, 카드와 보조 구역 사이
LABEL_H = 0.26        # 이름표(12pt) 한 줄
DESC_LS = D.BODY_LS   # 설명 줄 간격
ICON_D = 0.6          # 카드 머리의 아이콘 원
FILL_MIN = D.FILL_MIN       # 카드 글이 쓸 자리의 이 비율보다 적게 차면 가로 줄 배치로 바꾼다
STRETCH = 1.12        # 카드를 글 높이보다 이만큼까지만 늘린다
ROW_MIN = 0.86        # 가로 줄 하나의 가장 낮은 높이 (아이콘 원 0.6 + 위아래 0.13). 글이 더 많으면 글 높이에 맞춘다
CARD_FILL_ROOM = D.BODY_BOTTOM - D.BODY_Y  # 카드가 "글로 찼는지" 를 재는 자리 (결론 띠가 없어 더 넓은 장도 같은 기준)
STRIP_H = 1.1         # 숫자 띠 높이
SUMMARY_STRIP_H = 1.278  # 핵심 요약 장의 숫자 띠 (92pt)
AUX_CHART_MIN = 1.7   # 카드 아래 그래프의 최소 높이


def _items(slide: dict) -> list:
    v = slide.get("variant")
    if v in ("icon_cards", "summary_flow", "chart_reasons", "split_causes"):
        return D._list(slide, "bullets")
    if v == "cause_method":
        return D._list(slide, "rows")
    if v == "risk_cards":
        return D._list(slide, "left")
    if v in ("roadmap", "steps_evidence"):
        return [s for s in D._list(slide, "steps") if isinstance(s, dict)]
    if v == "hex":
        return [k for k in D._list(slide, "kpis") if isinstance(k, dict)]
    if v == "ring":
        return [n for n in D._list(slide, "nodes") if isinstance(n, dict)]
    return []


def aligned(slide: dict, key: str, count: int) -> list[str]:
    """항목과 같은 순서의 보조 글 목록 (`remains`·`decide`·`how`). 모자란 자리는 빈 글. 옛 구성안에는 이 키가 없다."""
    values = [D._clean(v).strip() for v in D._list(slide, key)]
    return (values + [""] * count)[:count]


def step_tasks(step: dict) -> list[str]:
    return [t for t in (D._clean(x).strip() for x in D._list(step, "tasks")) if t]


def step_output(step: dict) -> str:
    return D._clean(step.get("output")).strip()


def fits(slide: dict) -> bool:
    """이 장을 그 모양으로 그릴 수 있는가 (항목 수 한도, 종류 조건, 글이 자리에 들어가는지)."""
    v, kind = slide.get("variant") or "", slide.get("kind")
    if not v or v not in D.ontology.SLIDE_VARIANTS.get(kind, {}) or kind == "closing":
        return False
    room = D.BODY_BOTTOM - D._body_top(slide) - D._message_shift(slide)
    if v == "comparison":
        cols, rows = D._list(slide, "columns"), D._list(slide, "rows")
        if not (3 <= len(cols) <= 4 and 2 <= len(rows) <= 7) or D.best_column(slide) > 1:  # 둘째 열이 아닌 열을 권하는 표는 기본 표로 그린다
            return False
        return _comparison_row_need(slide) <= min(COMPARISON_ROW_MAX, (room - COMPARISON_HEAD_H) / len(rows))
    if v == "ring" and slide.get("diagram_type") != "hub":
        return False
    if v == "risk_cards" and len(D._list(slide, "right")) < len(D._list(slide, "left")):
        return False
    lo, hi = LIMITS[v]
    if not lo <= len(_items(slide)) <= hi:
        return False
    return _PLAN[v](slide, room) is not None


def fold_extras(slide: dict) -> dict:
    """모양으로 그리지 못하는 장: 보조 내용을 본문 줄에 접어 넣는다 (기본 모양에는 보조 칸 자리가 없다). 보조 그래프·숫자는 `deck.paginate` 가 따로 한 장으로 뺀다."""
    out = dict(slide)
    v, kind = slide.get("variant") or "", slide.get("kind")
    if kind == "bullets" and any(D._list(slide, "remains")):
        items = D._list(slide, "bullets")
        out["bullets"] = [f"{b} (남는 문제: {r})" if r else b for b, r in zip(items, aligned(slide, "remains", len(items)))]
    if kind == "steps":
        steps = []
        for st in D._list(slide, "steps"):
            if isinstance(st, dict) and (step_tasks(st) or step_output(st)):
                lines = [D._clean(st.get("detail")).strip(), *(f"- {t}" for t in step_tasks(st)), f"결과물: {step_output(st)}" if step_output(st) else ""]
                st = {"name": st.get("name"), "detail": "\n".join(x for x in lines if x)}
            steps.append(st)
        out["steps"] = steps
    if kind == "two_column" and v == "risk_cards" and (any(D._list(slide, "decide")) or any(D._list(slide, "how"))):
        right = D._list(slide, "right")
        rows = zip(right, aligned(slide, "decide", len(right)), aligned(slide, "how", len(right)))
        out["right"] = [" / ".join(x for x in (a, f"정할 것: {b}" if b else "", f"정하는 방법: {c}" if c else "") if x) for a, b, c in rows]
    for key in ("remains", "decide", "how"):
        out[key] = []
    return out


COMPARISON_HEAD_H = 0.55   # 비교표 머리 행 높이
COMPARISON_ROW_MAX = 1.0  # 비교표 행 높이 상한 (본문을 채우되 이보다 늘리지 않는다)


def _comparison_widths(n_c: int) -> list[float]:
    first_w = min(3.2, D.CONTENT_W * 0.3)
    return [first_w] + [(D.CONTENT_W - first_w) / (n_c - 1)] * (n_c - 1)


def _comparison_row_need(slide: dict) -> float:
    """비교표 본문 행 하나에 필요한 높이 (가장 긴 칸 기준, 칸 여백 0.15 양쪽)."""
    widths = _comparison_widths(len(D._list(slide, "columns")))
    lines = max((D._est_lines(c, D.T_BODY, w - 0.3) for r in D._list(slide, "rows") for c, w in zip(r, widths)), default=1)
    return lines * D._line_h(D.T_BODY, 1.0) + 0.2


def _split(item: str) -> tuple[str, str]:
    head, sep, rest = D._clean(item).partition(":")
    return (head.strip(), rest.strip()) if sep else (D._clean(item).strip(), "")


def _name_h(text, w: float) -> float:
    return max(D._text_h(text, D.T_H2, w), D._line_h(D.T_H2, 1.0))


def _desc_h(text, w: float) -> float:
    return D._text_h(text, D.T_BODY, w, DESC_LS)


def _icon_circle(slide, x, y, d, icon: str, index: int, *, fill=None, tone="white", outline=None):
    """아이콘 원: 채운 원(또는 흰 원 + 테두리) 안에 아이콘 그림. 아이콘이 없으면 번호 글."""
    circle = D._rect(slide, x, y, d, d, fill if fill is not None else D.BRAND, shape=MSO_SHAPE.OVAL, name="아이콘 원")
    if outline is not None:
        circle.line.color.rgb = outline
        circle.line.width = Pt(1.5)
    _icon_mark(slide, x, y, d, icon, index, tone=tone)


def _icon_mark(slide, x, y, d, icon: str, index: int, *, tone="white"):
    """지름 d 자리 한가운데의 아이콘 그림. 아이콘이 없으면 번호 글."""
    path = deck_icons.icon_path(deck_icons.clean_icon(icon), tone)
    if path is not None:
        s = d * 0.52
        pic = slide.shapes.add_picture(str(path), Inches(x + (d - s) / 2), Inches(y + (d - s) / 2), Inches(s), Inches(s))
        pic.name = "아이콘"
    else:
        box = D._textbox(slide, x, y, d, d, name="아이콘 번호")
        tf = D._frame(box.text_frame)
        tf.paragraphs[0].alignment = PP_ALIGN.CENTER
        D._write(tf.paragraphs[0], str(index + 1), D.T_H2, bold=True, color=D.WHITE if tone == "white" else D.BRAND)


def _icon(slide: dict, i: int) -> str:
    icons = list(slide.get("icons") or [])
    return icons[i] if i < len(icons) else ""


def whole_icons(data: dict) -> list[str]:
    """아이콘 줄을 묶음마다 맞춘다: 나란한 항목 가운데 하나라도 아이콘이 없으면 그 묶음은 모두 번호로 그린다 (아이콘 사이에 번호가 하나 섞이면 오류처럼 보인다)."""
    counts = [len(_items(data))]
    if data.get("variant") == "steps_evidence":
        counts.append(len(D._list(data, "right")))
    icons = [str(v or "") for v in data.get("icons") or []]
    if data.get("variant") == "summary_flow":  # 칸마다 정해진 아이콘이 대신한다
        return icons
    out, at = [], 0
    for n in counts:
        group = (icons[at:at + n] + [""] * n)[:n]
        out += group if all(deck_icons.icon_path(deck_icons.clean_icon(v), "white") for v in group) else [""] * n
        at += n
    return out


def _area(slide, data):
    top = D._body_top(data)
    bottom = D._body_bottom(slide, data)
    return top, bottom


def _marker(slide, variant: str, x, y, w, h):
    """모양 표시용 투명한 바탕 도형 (맨 처음): 검사·시험이 모양을 알아보게 한다."""
    shp = D._rect(slide, x, y, w, h, D.PAGE_BG, name=f"모양 {variant}")
    shp.fill.background()
    return shp


def _name(slide, x, y, w, text, *, name, align=None, color=D.INK, h=None):
    """소제목(18). 상자 높이는 글 줄 수만큼이고, 그 아래 끝 y 를 돌려준다."""
    height = h if h is not None else _name_h(text, w)
    D._fit_box(slide, x, y, w, height, text, (D.T_H2,), name=name, bold=True, color=color, align=align)
    return y + height


def _desc(slide, x, y, w, text, *, name, align=None, color=D.TEXT, bold=False):
    """설명(14, 위쪽 정렬). 상자 높이는 글 줄 수만큼이고, 그 아래 끝 y 를 돌려준다. 빈 글이면 그리지 않는다."""
    height = _desc_h(text, w)
    if height:
        D._fit_box(slide, x, y, w, height, text, (D.T_BODY,), name=name, color=color, ls=DESC_LS, align=align, bold=bold)
    return y + height


def _label(slide, x, y, w, text, *, name="이름표", color=D.MUTE):
    D._fit_box(slide, x, y, w, LABEL_H, text, (D.T_SMALL,), name=name, color=color)
    return y + LABEL_H


def _bullets(slide, x, y, w, items: list[str], *, name: str):
    """짧은 줄 목록(14, 위쪽 정렬). 아래 끝 y 를 돌려준다."""
    height = _bullets_h(items, w)
    if not items:
        return y
    box = D._textbox(slide, x, y, w, height, name=name)
    box.text_frame.vertical_anchor = MSO_ANCHOR.TOP
    for i, item in enumerate(items):
        p = box.text_frame.paragraphs[0] if i == 0 else box.text_frame.add_paragraph()
        p.line_spacing = DESC_LS
        D._write(p, item, D.T_BODY, color=D.TEXT)
        D._bullet(p, D.T_BODY)
    return y + height


def _bullets_h(items: list[str], w: float) -> float:
    return sum(_desc_h(t, w - D._indent_in(D.T_BODY)) for t in items)


# ---------------------------------------------------------------- 보조 구역: 숫자 띠 · 그래프

AUX_VARIANTS = ("icon_cards", "roadmap", "hex")


def aux_kind(slide: dict) -> str:
    """이 장이 카드 아래에 그릴 보조 내용: "chart"(항목·계열이 든 그래프)·"facts"(숫자 띠)·""(없음). 옛 구성안에는 없다."""
    if slide.get("variant") not in AUX_VARIANTS:
        return ""
    if D._chart_plan(slide) is not None:
        return "chart"
    return "facts" if slide.get("kind") != "kpi" and D._kpis(slide) else ""


def without_aux(slide: dict) -> dict:
    """보조 그래프·숫자 띠를 뺀 장 (카드만)."""
    out = {**slide, "categories": [], "series": [], "unit": "", "note": slide.get("note") if slide.get("kind") == "kpi" else ""}
    if aux_kind(slide) == "chart":  # 결론 문장은 근거인 그래프와 함께 다음 장으로 간다 (`aux_slide`)
        out["key_message"] = ""
    return out if slide.get("kind") == "kpi" else {**out, "kpis": []}


def aux_slide(slide: dict) -> dict | None:
    """보조 내용만 담은 그래프·핵심 수치 장. 보조 내용이 없으면 None. 출처·확인 항목은 앞 장에 남는다."""
    kind = aux_kind(slide)
    if not kind:
        return None
    base = {"title": f"{slide.get('title') or ''} (2)".strip(), "section": slide.get("section") or "", "key_message": slide.get("key_message") or "" if kind == "chart" else "", "unit": slide.get("unit") or "", "note": slide.get("note") or ""}
    if kind == "chart":
        return {**base, "kind": "chart", "chart_type": slide.get("chart_type"), "categories": D._list(slide, "categories"), "series": D._list(slide, "series")}
    return {**base, "kind": "kpi", "kpis": D._list(slide, "kpis")}


def _strip(slide, facts: list[tuple[str, str]], y: float, h: float = STRIP_H):
    """숫자 띠: 진한 띠 하나에 값(26)과 이름(14). 값의 크기는 칸마다 다르지 않다."""
    D._card(slide, D.MARGIN, y, D.CONTENT_W, h, fill=D.BRAND_DEEP, name="숫자 띠")
    cw = D.CONTENT_W / len(facts)
    size = D.T_H1 if all(D.value_em(v) * D.T_H1 / 72 <= cw - 0.5 for v, _ in facts) else D.T_H2
    vy = y + (h - 0.46 - 0.03 - 0.29) / 2
    for k, (value, label) in enumerate(facts):
        x = D.MARGIN + k * cw
        if k:
            D._line(slide, x, y + 0.2, x, y + h - 0.2, D.STRIP_RULE, 1.0, name="구분선")
        box = D._textbox(slide, x + 0.3, vy, cw - 0.4, 0.46, name="숫자 띠 값")
        D._write(box.text_frame.paragraphs[0], value, size, bold=True, color=D.WHITE)
        if label:
            D._fit_box(slide, x + 0.3, vy + 0.49, cw - 0.4, 0.29, label, (D.T_BODY, D.T_SMALL), name="숫자 띠 이름", bold=True, color=D.WHITE)


def _aux_facts(data: dict) -> list[tuple[str, str]]:
    return [(f"{k['value']}{k['unit']}" if len(k["unit"]) <= 1 else f"{k['value']} {k['unit']}".strip(), k["label"]) for k in D._kpis(data)[:D.MAX_KPIS]]


def _aux_chart(slide, data: dict, y: float, bottom: float):
    """카드 아래 그래프: 계열이 하나면 왼쪽에 이름·단위, 오른쪽에 그래프. 둘 이상이면 단위 한 줄 아래 풀폭 그래프(범례 포함)."""
    ctype, categories, series = D._chart_plan(data)
    limit = D.CHART_POINTS[ctype]
    categories, series = categories[:limit], [(n, v[:limit]) for n, v in series]
    unit, note = D._clean(data.get("unit")).strip(), D._clean(data.get("note")).strip()
    h = bottom - y
    D._card(slide, D.MARGIN, y, D.CONTENT_W, h, name="그래프 카드")
    x, w = D.MARGIN + 0.2, D.CONTENT_W - 0.4
    caption = " · ".join(v for v in (f"단위: {unit}" if unit else "", note) if v)
    if len(series) == 1:
        side = 2.6
        name = series[0][0]
        need = (_name_h(name, side) if name else 0) + (D._text_h(caption, D.T_SMALL, side, DESC_LS) if caption else 0)
        cy = y + max(0.1, (h - need) / 2)
        if name:
            cy = _name(slide, x + 0.1, cy, side, name, name="그래프 이름")
        if caption:
            D._fit_box(slide, x + 0.1, cy, side, D._text_h(caption, D.T_SMALL, side, DESC_LS), caption, (D.T_SMALL,), name="단위", color=D.MUTE, ls=DESC_LS)
        if name or caption:
            D._line(slide, x + side + 0.25, y + 0.25, x + side + 0.25, bottom - 0.25, D.GRID_GREY, 0.75)
            x, w = x + side + 0.4, w - side - 0.4
        D._native_chart(slide, ctype, categories, series, unit, x, y + 0.1, w, h - 0.2, compact=True)
        return
    cap = 0.0
    if caption:
        D._fit_box(slide, x + 0.1, y + 0.1, w - 0.2, LABEL_H, caption, (D.T_SMALL,), name="단위", color=D.MUTE)
        cap = LABEL_H
    D._native_chart(slide, ctype, categories, series, unit, x, y + 0.1 + cap, w, h - 0.2 - cap, compact=True)


def _draw_aux(slide, data: dict, y: float, bottom: float):
    if aux_kind(data) == "chart":
        _aux_chart(slide, data, y, bottom)
    else:
        _strip(slide, _aux_facts(data), min(y, bottom - STRIP_H))


def _card_room(slide: dict, room: float) -> float:
    """보조 구역을 뺀, 카드가 쓸 수 있는 가장 큰 높이."""
    kind = aux_kind(slide)
    return room - (AUX_CHART_MIN + BLOCK_GAP if kind == "chart" else STRIP_H + BLOCK_GAP if kind == "facts" else 0.0)


# ---------------------------------------------------------------- 가로 줄 배치 (글이 적을 때)

ROW_NAME_W, ROW_GAP, ROW_ARROW_W = 3.5, 0.15, 0.35  # 이름 칸의 가장 넓은 폭, 줄 사이, 이름 칸과 설명 칸 사이
ROW_NAME_MIN, ROW_DESC_MIN = 2.55, 5.2                # 글이 짧을 때 줄어드는 하한


def _line_w(text, pt: float) -> float:
    """글을 한 줄로 썼을 때의 폭 (인치, 조금 넉넉하게)."""
    return max((D.value_em(line) for line in D._clean(text).split("\n")), default=0.0) * pt / 72 * 1.06 + 0.1


def _row_cells(rows: list[dict]) -> tuple[float, float]:
    """(이름 칸 폭, 설명 칸 폭): 글이 한 줄로 짧으면 칸을 글에 맞춰 줄인다. 보조 내용이 있거나 설명이 길면 본문 폭을 다 쓴다."""
    name_w = min(ROW_NAME_W, max(ROW_NAME_MIN, 1.2 + max(_line_w(r["name"], D.T_H2) for r in rows)))
    full = D.CONTENT_W - name_w - ROW_ARROW_W
    if any(t for r in rows for _, t in r["extras"]):
        return name_w, full
    return name_w, min(full, max(ROW_DESC_MIN, 0.6 + max(_line_w(r["desc"], D.T_BODY) for r in rows)))


def _rows_need(rows: list[dict]) -> float:
    """줄 하나에 필요한 높이 (줄마다 같은 높이를 쓴다)."""
    desc_w = _row_widths(rows)[0]
    extra_w = _row_widths(rows)[1]
    name_w = _row_cells(rows)[0]
    return max(max(_name_h(r["name"], name_w - 1.2), _desc_h(r["desc"], desc_w), _extras_h(r["extras"], extra_w)) for r in rows) + 2 * 0.14


def _row_widths(rows: list[dict]) -> tuple[float, float]:
    """(설명 폭, 보조 칸 폭). 보조 내용이 있는 줄이 하나라도 있으면 설명 칸을 반으로 나눈다."""
    inner = _row_cells(rows)[1] - 2 * 0.3
    if not any(t for r in rows for _, t in r["extras"]):
        return inner, 0.0
    if not any(r["desc"] for r in rows):
        return 0.0, inner
    return inner * 0.48 - 0.2, inner * 0.52 - 0.2


PILL_W, PILL_H, EXTRA_GAP = 1.15, 0.3, 0.04
RISK_PAD_V, RISK_GAP = 0.12, 0.15  # 2×2 위험 카드: 안쪽 위아래 여백, 위아래 카드 사이


def _extras_h(extras: list[tuple[str, str]], w: float) -> float:
    shown = [t for _, t in extras if t]
    return sum(max(PILL_H, _desc_h(t, w - PILL_W - 0.15)) for t in shown) + EXTRA_GAP * max(len(shown) - 1, 0) if shown else 0.0


def _draw_extras(slide, x, y, w, extras: list[tuple[str, str]]):
    """이름표(둥근 칸, 12) + 글(14) 줄들. 아래 끝 y 를 돌려준다."""
    for label, text in [e for e in extras if e[1]]:
        h = max(PILL_H, _desc_h(text, w - PILL_W - 0.15))
        pill = D._card(slide, x, y, PILL_W, PILL_H, fill=D.BRAND_PALE, radius=PILL_H / 2, shadow=False, name="보조 이름표")
        D._shape_text(pill, label, (D.T_SMALL,), color=D.BRAND_DEEP, pad=0.05)
        D._fit_box(slide, x + PILL_W + 0.15, y, w - PILL_W - 0.15, h, text, (D.T_BODY,), name="보조 글", color=D.TEXT, ls=DESC_LS)
        y += h + EXTRA_GAP
    return y


def _rows_height(rows: list[dict], room: float) -> float | None:
    """가로 줄 하나의 높이. 들어가지 않으면 None."""
    n = len(rows)
    limit = (room - ROW_GAP * (n - 1)) / n
    need = _rows_need(rows)
    return None if need > limit + 0.005 else min(limit, max(need, ROW_MIN))


def _draw_rows(slide, rows: list[dict], top: float, room: float, *, names: tuple[str, str], arrow_tiles: bool = False):
    """가로 줄: 왼쪽 이름 칸(아이콘 + 이름) → 오른쪽 칸(설명, 보조 내용). `arrow_tiles` 면 이름 칸을 진해지는 색의 화살표로 (단계)."""
    h = _rows_height(rows, room)
    desc_w, extra_w = _row_widths(rows)
    name_w, cell_w = _row_cells(rows)
    n = len(rows)
    colors = _step_colors(n) if arrow_tiles else []
    for i, r in enumerate(rows):
        y = top + i * (h + ROW_GAP)
        if arrow_tiles:
            D._rect(slide, D.MARGIN, y, name_w + 0.2, h, colors[i], shape=MSO_SHAPE.PENTAGON, name="로드맵 막대").adjustments[0] = min(0.5, 0.22 / h)
            _icon_mark(slide, D.MARGIN + 0.15, y + (h - ICON_D) / 2, ICON_D, r["icon"], i)
        else:
            D._card(slide, D.MARGIN, y, name_w, h, fill=D.BRAND_PALE, radius=D.RADIUS_SMALL, shadow=False, name="줄 이름 칸")
            _icon_circle(slide, D.MARGIN + 0.25, y + (h - ICON_D) / 2, ICON_D, r["icon"], i)
            D._rect(slide, D.MARGIN + name_w + 0.09, y + h / 2 - 0.13, 0.2, 0.26, D.COMPANY_GREY, shape=MSO_SHAPE.CHEVRON, name="흐름 화살표")
        nx = D.MARGIN + (0.85 if arrow_tiles else 1.05)
        nh = _name_h(r["name"], name_w - 1.2)
        _name(slide, nx, y + (h - nh) / 2, name_w - 1.2, r["name"], name=names[0], color=D.WHITE if arrow_tiles else D.INK, h=nh)
        cx = D.MARGIN + name_w + ROW_ARROW_W
        D._card(slide, cx, y, cell_w, h, radius=D.RADIUS_SMALL, name="줄 설명 칸")
        x = cx + 0.3
        if r["desc"]:
            _desc(slide, x, y + (h - _desc_h(r["desc"], desc_w)) / 2, desc_w, r["desc"], name=names[1])
            x += desc_w + 0.2
            if extra_w and any(t for _, t in r["extras"]):
                D._line(slide, x, y + 0.18, x, y + h - 0.18, D.GRID_GREY, 0.75)
                x += 0.2
        elif desc_w:
            x += desc_w + 0.4
        if extra_w:
            _draw_extras(slide, x, y + (h - _extras_h(r["extras"], extra_w)) / 2, extra_w, r["extras"])
    return top + n * h + (n - 1) * ROW_GAP


# ---------------------------------------------------------------- 아이콘 카드

def _icon_card_rows(data: dict) -> list[dict]:
    items = D._list(data, "bullets")
    return [{"icon": _icon(data, i), "name": _split(b)[0], "desc": _split(b)[1], "extras": [("남는 문제", r)]}
            for i, (b, r) in enumerate(zip(items, aligned(data, "remains", len(items))))]


def _card_geometry(rows: list[dict]) -> dict:
    """세로 카드의 높이 재기: 아이콘 옆 이름(좁으면 아이콘 아래 이름) → 설명 → 남는 문제 상자."""
    n = len(rows)
    w = (D.CONTENT_W - D.GAP_X * (n - 1)) / n
    text_w = w - 2 * PAD
    beside_w = text_w - ICON_D - 0.15
    beside = all(D._est_lines(r["name"], D.T_H2, beside_w) <= 1 for r in rows)
    name_h = max(_name_h(r["name"], beside_w if beside else text_w) for r in rows)
    head_h = max(ICON_D, name_h) if beside else ICON_D + 0.1 + name_h
    desc_h = max(_desc_h(r["desc"], text_w) for r in rows)
    extra_h = max(D._text_h(r["extras"][0][1], D.T_BODY, text_w - 0.1, DESC_LS) for r in rows)
    box_h = LABEL_H + extra_h + 0.16 if extra_h else 0.0
    need = 2 * PAD_V + head_h + (0.1 + desc_h if desc_h else 0) + (BLOCK_GAP + box_h if box_h else 0)
    return {"w": w, "beside": beside, "name_h": name_h, "head_h": head_h, "desc_h": desc_h, "box_h": box_h, "need": need}


def _plan_icon_cards(data: dict, room: float):
    """("cards", 카드 높이) 또는 ("rows", 줄 자리 높이). 어느 쪽도 안 들어가면 None."""
    rows = _icon_card_rows(data)
    geo = _card_geometry(rows)
    space = _card_room(data, room)
    chart = aux_kind(data) == "chart"
    if geo["need"] <= space + 0.005 and (chart or geo["need"] >= min(space, CARD_FILL_ROOM) * FILL_MIN):  # 그래프는 남는 자리를 다 쓴다
        return "cards", geo["need"] if chart else min(space, geo["need"] * STRETCH)
    if _rows_height(rows, space) is not None:
        return "rows", space
    return ("cards", min(space, geo["need"] * STRETCH)) if geo["need"] <= space + 0.005 else None


def _draw_icon_cards(slide, data, top, bottom):
    rows = _icon_card_rows(data)
    _marker(slide, "icon_cards", D.MARGIN, top, D.CONTENT_W, bottom - top)
    mode, h = _plan_icon_cards(data, bottom - top) or ("cards", bottom - top)
    if mode == "rows":
        end = _draw_rows(slide, rows, top, h, names=("카드 이름", "카드 설명"))
        if aux_kind(data):
            _draw_aux(slide, data, end + BLOCK_GAP, bottom)
        return
    geo = _card_geometry(rows)
    w = geo["w"]
    slack = max(0.0, h - geo["need"])
    pad_v = PAD_V + slack * 0.25
    for i, r in enumerate(rows):
        x = D.MARGIN + i * (w + D.GAP_X)
        D._card(slide, x, top, w, h, name="아이콘 카드")
        y = top + pad_v
        _icon_circle(slide, x + PAD, y, ICON_D, r["icon"], i)
        if geo["beside"]:
            _name(slide, x + PAD + ICON_D + 0.15, y, w - 2 * PAD - ICON_D - 0.15, r["name"], name="카드 이름", h=geo["head_h"])
        else:
            _name(slide, x + PAD, y + ICON_D + 0.1, w - 2 * PAD, r["name"], name="카드 이름")
        y += geo["head_h"] + 0.1
        if not geo["beside"]:  # 이름이 한 줄인 카드도 설명은 바로 아래에 붙인다
            y -= geo["name_h"] - _name_h(r["name"], w - 2 * PAD)
        _desc(slide, x + PAD, y, w - 2 * PAD, r["desc"], name="카드 설명")
        remain = r["extras"][0][1]
        if remain:
            by = top + h - pad_v - geo["box_h"]
            D._card(slide, x + PAD - 0.1, by, w - 2 * PAD + 0.2, geo["box_h"], fill=D.BRAND_PALE, radius=D.RADIUS_SMALL, shadow=False, name="보조 상자")
            _label(slide, x + PAD + 0.05, by + 0.08, w - 2 * PAD - 0.1, r["extras"][0][0])
            D._fit_box(slide, x + PAD + 0.05, by + 0.08 + LABEL_H, w - 2 * PAD - 0.1, _desc_h(remain, w - 2 * PAD - 0.1), remain, (D.T_BODY,), name="보조 글", color=D.INK, ls=DESC_LS)
    if aux_kind(data):
        _draw_aux(slide, data, top + h + BLOCK_GAP, bottom)


# ---------------------------------------------------------------- 핵심 요약 흐름

_SUMMARY_ICONS = ("search-check", "lightbulb", "trending-up")
_FLOW_W = 0.35


def _summary_parts(data: dict, room: float) -> dict:
    """요약 카드 재기: 아이콘 옆 작은 이름표(과제·제안·효과) → 그 아래 소제목(18pt) → 얇은 선 → 항목.
    소제목은 한 줄이 기본이고 두 줄까지 18pt 로 쓴다. 셋 중 하나라도 더 길면(옛 구성안의 긴 문장) 셋 다 본문 크기로 쓴다."""
    items = [_split(b) for b in D._list(data, "bullets")]
    w = (D.CONTENT_W - 2 * _FLOW_W) / 3
    text_w = w - 2 * 0.3
    space = room - (SUMMARY_STRIP_H + BLOCK_GAP if data.get("_facts") else 0.0)
    big = all(D._est_lines(t, D.T_H2, text_w) <= 2 for _, t in items)
    text_h = max(_name_h(t, text_w) if big else _desc_h(t, text_w) for _, t in items)
    head = 2 * PAD_V + ICON_D + SUMMARY_GAP
    points = [[D._clean(p).strip() for p in v if D._clean(p).strip()] for v in (list(data.get("_points") or []) + [[], [], []])[:3]]
    if sum(1 for p in points if p) < 2:  # 둘 이상에 항목이 있을 때만 (한 칸만 길면 어긋나 보인다)
        points = [[], [], []]
    while any(points) and head + text_h + 2 * SUMMARY_GAP + max(_bullets_h(p, text_w) for p in points) > space:  # 들어가는 만큼만
        points = [p[:max(len(q) for q in points) - 1] for p in points]
    points_h = max((_bullets_h(p, text_w) for p in points), default=0.0)
    return {"items": items, "w": w, "space": space, "big": big, "text_h": text_h, "points": points, "need": head + text_h + (2 * SUMMARY_GAP + points_h if points_h else 0.0),
            "has_points": any(points)}


SUMMARY_GAP = 0.13  # 요약 카드: 아이콘·소제목·선·항목 사이


def _summary_rows(data: dict) -> list[dict]:
    return [{"icon": _icon(data, i) or _SUMMARY_ICONS[i], "name": _split(b)[0], "desc": _split(b)[1], "extras": []} for i, b in enumerate(D._list(data, "bullets"))]


def _plan_summary(data: dict, room: float):
    geo = _summary_parts(data, room)
    if geo["need"] <= geo["space"] + 0.005:
        return "cards", min(geo["space"], geo["need"] * 1.08)
    return ("rows", geo["space"]) if _rows_height(_summary_rows(data), geo["space"]) is not None else None


def _draw_summary_flow(slide, data, top, bottom):
    _marker(slide, "summary_flow", D.MARGIN, top, D.CONTENT_W, bottom - top)
    geo = _summary_parts(data, bottom - top)
    w, text_h = geo["w"], geo["text_h"]
    mode, h = _plan_summary(data, bottom - top) or ("cards", geo["space"])
    if mode == "cards":
        room = bottom - top - (SUMMARY_STRIP_H + BLOCK_GAP if data.get("_facts") else 0.0)
        if geo["has_points"]:  # 카드를 띠 위까지 늘린다 (아래가 비지 않게). 글보다 한참 크게는 늘리지 않는다
            h = min(room, max(h, min(3.17, geo["need"] * 1.35)))
        top += max(0.0, room - h) / 2 if not geo["has_points"] else 0.0  # 항목이 없으면 낮은 카드와 띠를 본문 가운데에
    end = top + h
    if mode == "rows":
        end = _draw_rows(slide, _summary_rows(data), top, h, names=("요약 이름", "요약 글"))
    else:
        for i, (label, text) in enumerate(geo["items"]):
            x = D.MARGIN + i * (w + _FLOW_W)
            D._card(slide, x, top, w, h, name="요약 카드")
            y = top + PAD_V
            _icon_circle(slide, x + 0.3, y, ICON_D, _icon(data, i) or _SUMMARY_ICONS[i], i)
            D._fit_box(slide, x + 0.3 + ICON_D + 0.12, y, w - 0.6 - ICON_D - 0.12, ICON_D, label, (D.T_SMALL,), name="요약 이름표", bold=True, color=D.BRAND)
            y += ICON_D + SUMMARY_GAP
            if geo["big"]:
                _name(slide, x + 0.3, y, w - 0.6, text, name="요약 소제목", h=text_h)
            else:
                _desc(slide, x + 0.3, y, w - 0.6, text, name="요약 글", color=D.INK)
            if geo["points"][i]:
                y += text_h + SUMMARY_GAP
                D._line(slide, x + 0.3, y, x + w - 0.3, y, D.GRID_GREY, 0.75)
                _bullets(slide, x + 0.3, y + SUMMARY_GAP, w - 0.6, geo["points"][i], name="요약 항목")
            if i < 2:
                D._rect(slide, x + w + _FLOW_W / 2 - 0.1, top + h / 2 - 0.13, 0.2, 0.26, D.COMPANY_GREY, shape=MSO_SHAPE.CHEVRON, name="흐름 화살표")
    if data.get("_facts"):
        _strip(slide, data["_facts"], min(end + BLOCK_GAP, bottom - SUMMARY_STRIP_H), SUMMARY_STRIP_H)


# ---------------------------------------------------------------- 위험과 대응

def _risk_rows(data: dict) -> list[dict]:
    left, right = D._list(data, "left"), D._list(data, "right")
    n = len(left)
    return [{"icon": _icon(data, i), "name": D._clean(left[i]).strip(), "desc": D._clean(right[i]).strip() if i < len(right) else "", "extras": [("정할 것", d), ("정하는 방법", h)]}
            for i, (d, h) in enumerate(zip(aligned(data, "decide", n), aligned(data, "how", n)))]


_ASK_W, _ASK_H = 1.2, 0.34  # 위험 카드의 이름표 폭·높이


def _risk_both(rows: list[dict]) -> bool:
    """모든 위험에 정할 것과 정하는 방법이 다 있는가. 그러면 같은 뜻의 대응 문장은 되풀이하지 않는다."""
    return all(t for r in rows for _, t in r["extras"])


def hidden_answers(data: dict) -> list[str]:
    """화면에서 뺀 대응 문장들 (`이름: 대응`). 카드가 정할 것과 정하는 방법만 보일 때만 있다."""
    if not fits(data) or _plan_risk(data, D.BODY_BOTTOM - D._body_top(data) - D._message_shift(data))[0] != "asks":
        return []
    return [f"{r['name']}: {r['desc']}" for r in _risk_rows(data) if r["desc"]]


def _ask_heights(r: dict, w: float) -> list[float]:
    return [max(_ASK_H, D._text_h(t, D.T_BODY, w - 0.32 - _ASK_W - 0.2 - PAD, 1.1)) for _, t in r["extras"]]


def _ask_need(r: dict, w: float) -> float:
    return 0.25 + 0.6 + 0.22 + sum(_ask_heights(r, w)) + 0.16 + 0.22


def _risk_need(r: dict, w: float) -> float:
    text_w = w - 0.3 - ICON_D - 0.2 - PAD
    top = max(ICON_D, _name_h(r["name"], text_w) + (NAME_GAP + _desc_h(r["desc"], text_w) if r["desc"] else 0))
    extra = _extras_h(r["extras"], w - 0.3 - PAD)
    return 2 * RISK_PAD_V + top + (0.06 + extra if extra else 0)


def _plan_risk(data: dict, room: float):
    """보조 내용이 있는 위험 넷은 2×2 카드, 그 밖은 가로 줄. 안 들어가면 None."""
    rows = _risk_rows(data)
    w = (D.CONTENT_W - D.GAP_X) / 2
    card_h = (room - RISK_GAP) / 2
    if _risk_both(rows) and len(rows) in (3, 4) and max(_ask_need(r, w) for r in rows) <= card_h + 0.005 and all(D._est_lines(r["name"], D.T_H2, w - 1.4) <= 1 for r in rows):
        return "asks", min(card_h, max(2.2, *(_ask_need(r, w) for r in rows)))
    grid_ok = max(_risk_need(r, w) for r in rows) <= card_h + 0.005
    if len(rows) == 4 and grid_ok and any(t for r in rows for _, t in r["extras"]):
        return "grid", card_h
    if _rows_height(rows, room) is not None:
        return "rows", room
    return ("grid", card_h) if len(rows) > 2 and grid_ok else None


def _draw_risk_cards(slide, data, top, bottom):
    rows = _risk_rows(data)
    _marker(slide, "risk_cards", D.MARGIN, top, D.CONTENT_W, bottom - top)
    mode, h = _plan_risk(data, bottom - top) or ("rows", bottom - top)
    if mode == "rows":
        _draw_rows(slide, rows, top, h, names=("위험 이름", "위험 대응"))
        return
    w = (D.CONTENT_W - D.GAP_X) / 2
    text_w = w - 0.3 - ICON_D - 0.2 - PAD
    for i, r in enumerate(rows):
        x, y = D.MARGIN + (i % 2) * (w + D.GAP_X), top + (i // 2) * (h + RISK_GAP)
        D._card(slide, x, y, w, h, name="위험 카드")
        if mode == "asks":
            spare = (h - _ask_need(r, w)) / 3
            _icon_circle(slide, x + 0.32, y + 0.25 + spare * 0.5, ICON_D, r["icon"], i)
            _name(slide, x + 1.12, y + 0.25 + spare * 0.5, w - 1.4, r["name"], name="위험 이름", h=ICON_D)
            ay = y + 0.25 + ICON_D + 0.22 + spare
            for k, ((label, text), ah) in enumerate(zip(r["extras"], _ask_heights(r, w))):
                pill = D._card(slide, x + 0.32, ay + (ah - _ASK_H) / 2, _ASK_W, _ASK_H, fill=D.BRAND if k else D.BRAND_PALE, radius=_ASK_H / 2, shadow=False, name="물음 이름표")
                D._shape_text(pill, label, (D.T_SMALL,), color=D.WHITE if k else D.BRAND_DEEP, pad=0.05)
                D._fit_box(slide, x + 0.32 + _ASK_W + 0.2, ay, w - 0.32 - _ASK_W - 0.2 - PAD, ah, text, (D.T_BODY,), name="보조 글", bold=bool(k), color=D.INK if k else D.TEXT, ls=DESC_LS)
                ay += ah + 0.16 + spare * 0.5
            continue
        slack = max(0.0, h - _risk_need(r, w))
        ty = y + RISK_PAD_V + slack * 0.35
        _icon_circle(slide, x + 0.3, ty, ICON_D, r["icon"], i)
        end = _name(slide, x + 0.3 + ICON_D + 0.2, ty, text_w, r["name"], name="위험 이름")
        end = _desc(slide, x + 0.3 + ICON_D + 0.2, end + NAME_GAP, text_w, r["desc"], name="위험 대응") if r["desc"] else end
        _draw_extras(slide, x + 0.3, max(ty + ICON_D, end) + 0.06 + slack * 0.3, w - 0.3 - PAD, r["extras"])


_MARK = {"✓": "check", "✔": "check", "O": "check", "o": "check", "○": "check", "✗": "x", "✕": "x", "X": "x", "x": "x"}


def _draw_comparison(slide, data, top, bottom):
    cols = [D._clean(c) for c in D._list(data, "columns")]
    rows = [[D._clean(c).replace("–", "-").replace("—", "-") for c in r] for r in D._list(data, "rows")]  # 줄표 대신 하이픈 (문구 규칙 #1)
    n_c, n_r = len(cols), len(rows) + 1
    _marker(slide, "comparison", D.MARGIN, top, D.CONTENT_W, bottom - top)
    height = min(bottom - top, COMPARISON_HEAD_H + COMPARISON_ROW_MAX * len(rows))  # 본문 높이를 채우되 행 높이는 1in 까지 (넘치는 글은 fits 가 막는다)
    shape = slide.shapes.add_table(n_r, n_c, Inches(D.MARGIN), Inches(top), Inches(D.CONTENT_W), Inches(height))
    shape.name = "비교표"
    table = shape.table
    widths = _comparison_widths(n_c)
    for c, w in enumerate(widths):
        table.columns[c].width = Inches(w)
    head_h = COMPARISON_HEAD_H
    row_h = (height - head_h) / len(rows)
    table.rows[0].height = Inches(head_h)
    for r in range(1, n_r):
        table.rows[r].height = Inches(row_h)
    tbl_pr = shape._element.graphic.graphicData.tbl.tblPr
    tbl_pr.set("firstRow", "0")
    tbl_pr.set("bandRow", "0")
    marks = []
    head_pt = D.T_H2 if all(D._est_lines(c, D.T_H2, w - 0.3) <= 1 for c, w in zip(cols, widths)) else D.T_BODY
    for r in range(n_r):
        for c in range(n_c):
            cell = table.cell(r, c)
            text = cols[c] if r == 0 else (rows[r - 1][c] if c < len(rows[r - 1]) else "")
            ours = c == 1
            cell.fill.solid()
            cell.fill.fore_color.rgb = (D.BRAND_DEEP if ours else D.MUTE if c == 0 else D.STEP_RAMP[0]) if r == 0 else (D.BRAND_PALE if ours else D.WHITE)
            cell.margin_left = cell.margin_right = Inches(0.15)
            D._cell_border(cell, bottom=0 < r < n_r - 1)
            tf = cell.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT if c == 0 else PP_ALIGN.CENTER
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            if r > 0 and c > 0 and text.strip() in _MARK:
                marks.append((r, c, _MARK[text.strip()]))
                continue
            color = D.WHITE if r == 0 else D.BRAND_DEEP if ours else D.INK if c == 0 else D.TEXT
            D._write(p, text, head_pt if r == 0 else D.T_BODY, bold=(r == 0) or c == 0 or ours, color=color)
    for r, c, kind in marks:
        x = D.MARGIN + sum(widths[:c])
        y = top + head_h + (r - 1) * row_h
        s = 0.26 if kind == "check" else 0.2
        path = deck_icons.icon_path(kind, "slate")
        if path is not None:
            pic = slide.shapes.add_picture(str(path), Inches(x + (widths[c] - s) / 2), Inches(y + (row_h - s) / 2), Inches(s), Inches(s))
            pic.name = "비교 표시"


# ---------------------------------------------------------------- 로드맵

def _step_colors(n: int) -> list:
    """단계 색: 뒤로 갈수록 진하게 (순서를 뜻하는 자리에만 쓴다)."""
    ramp = D.STEP_RAMP
    return {3: [ramp[0], ramp[2], ramp[4]], 4: [ramp[0], ramp[2], ramp[3], ramp[4]], 5: list(ramp)}.get(n, [D.BRAND] * n)


def _step_rows(data: dict) -> list[dict]:
    return [{"icon": _icon(data, i), "name": D._clean(st.get("name")).strip(), "desc": D._clean(st.get("detail")).strip(),
             "extras": [("하는 일", ", ".join(step_tasks(st))), ("결과물", step_output(st))]} for i, st in enumerate(_items(data))]


ROAD_H = 4.27  # 로드맵: 띠와 카드를 합친 높이의 기준 (본문 142.6~450pt)


def _road_geometry(data: dict) -> dict:
    steps = _items(data)
    n = len(steps)
    gap = 0.14
    w = (D.CONTENT_W - gap * (n - 1)) / n
    text_w = w - 2 * 0.2
    name_w = w - 0.62 - 0.3
    inside = not aux_kind(data)  # 카드 아래 그래프·숫자 띠가 없으면 띠에는 번호와 이름만, 아이콘은 카드 안에
    if inside:
        name_w = w - 0.2 - 0.25
    bar_h = max(0.62, max(_name_h(f"{i + 1}   {D._clean(st.get('name')).strip()}" if inside else st.get("name"), name_w) for i, st in enumerate(steps)) + 0.14)
    detail_h = max(_desc_h(D._clean(st.get("detail")).strip(), text_w) for st in steps)
    tasks_h = max(_bullets_h(step_tasks(st), text_w) for st in steps)
    out_h = max(_desc_h(step_output(st), text_w - 0.1) for st in steps)
    box_h = LABEL_H + out_h + 0.16 if out_h else 0.0
    parts = [v for v in (detail_h, LABEL_H + tasks_h if tasks_h else 0.0, box_h) if v]
    card = 2 * 0.2 + sum(parts) + BLOCK_GAP * max(len(parts) - 1, 0) if parts else 0.0
    if inside and card:
        card += ICON_D + BLOCK_GAP + 0.06
    return {"inside": inside, "w": w, "gap": gap, "name_w": name_w, "bar_h": bar_h, "detail_h": detail_h, "tasks_h": tasks_h, "box_h": box_h, "card": card,
            "need": bar_h + (0.14 + card if card else 0.0)}


def _plan_roadmap(data: dict, room: float):
    geo = _road_geometry(data)
    space = _card_room(data, room)
    chart = aux_kind(data) == "chart"
    if geo["need"] <= space + 0.005 and (chart or geo["need"] >= min(space, CARD_FILL_ROOM) * FILL_MIN):
        return "cards", geo["need"] if chart else min(space, max(geo["need"] * STRETCH, min(ROAD_H, geo["need"] * 1.3) if geo["inside"] else 0.0))
    if _rows_height(_step_rows(data), space) is not None:
        return "rows", space
    return ("cards", min(space, geo["need"] * STRETCH)) if geo["need"] <= space + 0.005 else None


def _draw_roadmap(slide, data, top, bottom):
    _marker(slide, "roadmap", D.MARGIN, top, D.CONTENT_W, bottom - top)
    mode, h = _plan_roadmap(data, bottom - top) or ("cards", bottom - top)
    if mode == "rows":
        h = _draw_rows(slide, _step_rows(data), top, h, names=("로드맵 이름", "로드맵 설명"), arrow_tiles=True) - top
    else:
        geo = _road_geometry(data)
        w, colors = geo["w"], _step_colors(len(_items(data)))
        for i, st in enumerate(_items(data)):
            x = D.MARGIN + i * (w + geo["gap"])
            last = i == len(colors) - 1
            bar = D._rect(slide, x, top, w + (0 if last else 0.06), geo["bar_h"], colors[i], shape=MSO_SHAPE.PENTAGON, name="로드맵 막대")
            bar.adjustments[0] = min(0.5, 0.18 / geo["bar_h"])
            name = D._clean(st.get("name")).strip()
            if geo["inside"]:
                _name(slide, x + 0.2, top + 0.05, geo["name_w"], f"{i + 1}   {name}", name="로드맵 이름", color=D.WHITE, h=geo["bar_h"] - 0.1)
            else:
                _icon_mark(slide, x + 0.06, top + (geo["bar_h"] - ICON_D) / 2, ICON_D, _icon(data, i), i)
                _name(slide, x + 0.62, top + 0.05, geo["name_w"], name, name="로드맵 이름", color=D.WHITE, h=geo["bar_h"] - 0.1)
            if not geo["card"]:
                continue
            cy, ch = top + geo["bar_h"] + 0.14, h - geo["bar_h"] - 0.14
            slack = max(0.0, ch - geo["card"])
            D._card(slide, x, cy, w, ch, radius=D.RADIUS_SMALL, name="로드맵 카드")
            y = cy + 0.2 + slack * 0.2
            tx, tw = x + 0.2, w - 0.4
            if geo["inside"]:
                _icon_circle(slide, x + 0.2, y + 0.03, ICON_D, _icon(data, i), i, fill=D.BRAND_PALE, tone="slate")
                y += ICON_D + BLOCK_GAP + 0.06 + slack * 0.15
            detail = D._clean(st.get("detail")).strip()
            if detail:
                _desc(slide, tx, y, tw, detail, name="로드맵 설명")
            if geo["detail_h"]:
                y += geo["detail_h"] + BLOCK_GAP
            if step_tasks(st):
                _label(slide, tx, y, tw, "하는 일")
                _bullets(slide, tx, y + LABEL_H, tw, step_tasks(st), name="로드맵 할 일")
            if step_output(st):
                by = cy + ch - 0.15 - slack * 0.2 - geo["box_h"]
                D._card(slide, tx - 0.05, by, tw + 0.1, geo["box_h"], fill=D.BRAND_PALE, radius=D.RADIUS_SMALL, shadow=False, name="보조 상자")
                _label(slide, tx + 0.05, by + 0.08, tw - 0.1, "결과물")
                D._fit_box(slide, tx + 0.05, by + 0.08 + LABEL_H, tw - 0.1, _desc_h(step_output(st), tw - 0.1), step_output(st), (D.T_BODY,), name="보조 글", bold=True, color=D.BRAND_DEEP, ls=DESC_LS)
    if aux_kind(data):
        _draw_aux(slide, data, top + h + BLOCK_GAP, bottom)


# ---------------------------------------------------------------- 육각 배지

def _hex_geometry(data: dict) -> dict:
    kpis = D._kpis(data)
    n = len(kpis)
    w = (D.CONTENT_W - D.GAP_X * (n - 1)) / n
    text_w = w - 2 * 0.2
    pt = next((p for p in D.KPI_SIZES if all((D.value_em(k["value"]) * p + (D.value_em(k["unit"]) + 0.3 if k["unit"] else 0) * D.T_H2) / 72 <= text_w for k in kpis)), D.KPI_SIZES[-1])
    label_w = text_w - (0.6 if aux_kind(data) else 0)
    return {"w": w, "text_w": text_w, "pt": pt, "value_h": D._line_h(pt, 1.0), "label_w": label_w,
            "label_h": max(0.52 if aux_kind(data) else 0.0, *(_name_h(k["label"], label_w) for k in kpis)), "note_h": max(_desc_h(k["note"], text_w) for k in kpis),
            "fits": all((D.value_em(k["value"]) * pt + (D.value_em(k["unit"]) + 0.3 if k["unit"] else 0) * D.T_H2) / 72 <= text_w for k in kpis)}


HEX_D = 1.2


def _record_need(kpis: list[dict], w: float) -> float | None:
    """실적 카드(값 40 → 이름 14 → 기준 12, 오른쪽 위 아이콘)의 높이. 값이 아이콘 자리까지 가면 None."""
    if any((D.value_em(k["value"]) * D.T_DISPLAY + (D.value_em(k["unit"]) + 0.15 if k["unit"] else 0) * D.T_H2) / 72 > w - 0.25 - 0.65 for k in kpis):
        return None
    tw = w - 0.4
    return 0.18 + 0.68 + 0.03 + max(D._text_h(k["label"], D.T_BODY, tw) for k in kpis) + 0.03 + max(D._text_h(k["note"], D.T_SMALL, tw) for k in kpis) + 0.16


def _plan_hex(data: dict, room: float):
    """("tall", 카드 높이): 배지가 위에 크게, ("compact", 카드 높이): 보조 그래프가 있을 때 낮은 카드. 값이 폭을 넘거나 안 들어가면 None."""
    if len(D._kpis(data)) != len(_items(data)):  # 값이 빈 항목이 있으면 자리(아이콘)가 밀린다
        return None
    geo = _hex_geometry(data)
    if not geo["fits"]:
        return None
    text = geo["value_h"] + geo["label_h"] + (NAME_GAP + geo["note_h"] if geo["note_h"] else 0)
    space = _card_room(data, room)
    if aux_kind(data):
        need = _record_need(D._kpis(data), geo["w"])
        return ("compact", max(need, 1.667)) if need is not None and max(need, 1.667) <= space + 0.005 else None
    need = 2 * PAD_V + HEX_D + 0.12 + text
    return ("tall", min(space, need * STRETCH)) if need <= space + 0.005 else None


def _hexagon(slide, cx: float, cy: float, d: float, fill, icon: str, index: int):
    hh, hw = d, d * 0.885
    shp = slide.shapes.add_shape(MSO_SHAPE.HEXAGON, Inches(cx - hh / 2), Inches(cy - hw / 2), Inches(hh), Inches(hw))
    shp.rotation = 90
    shp.name = "육각 배지"
    D._plain(shp)
    shp.fill.solid()
    shp.fill.fore_color.rgb = fill
    shp.line.fill.background()
    _icon_mark(slide, cx - d * 0.4, cy - d * 0.4, d * 0.8, icon, index)


def _draw_hex(slide, data, top, bottom):
    kpis = D._kpis(data)
    _marker(slide, "hex", D.MARGIN, top, D.CONTENT_W, bottom - top)
    mode, h = _plan_hex(data, bottom - top) or ("tall", bottom - top)
    geo = _hex_geometry(data)
    w, text_w = geo["w"], geo["text_w"]
    for i, k in enumerate(kpis):
        x = D.MARGIN + i * (w + D.GAP_X)
        D._card(slide, x, top, w, h, name="배지 카드")
        tall = mode == "tall"
        if not tall:
            _record(slide, k, x, top, w, h, _icon(data, i), i)
            continue
        align = PP_ALIGN.CENTER if tall else PP_ALIGN.LEFT
        text = geo["value_h"] + geo["label_h"] + (NAME_GAP + geo["note_h"] if geo["note_h"] else 0)
        y = top + (h - text - (HEX_D + 0.12 if tall else 0)) / 2
        if tall:
            _hexagon(slide, x + w / 2, y + HEX_D / 2, HEX_D, D.BRAND, _icon(data, i), i)
            y += HEX_D + 0.12
        box = D._textbox(slide, x + 0.2, y, text_w, geo["value_h"], name="배지 값")
        p = box.text_frame.paragraphs[0]
        p.alignment = align
        D._write(p, k["value"], geo["pt"], bold=True, color=D.BRAND_DEEP)
        if k["unit"]:
            D._write(p, " " + k["unit"], D.T_H2, bold=True, color=D.BRAND_DEEP)
        y += geo["value_h"]
        lx = x + 0.2
        end = _name(slide, lx, y, geo["label_w"], k["label"], name="배지 이름", align=align, h=geo["label_h"] if not tall else None)
        _desc(slide, x + 0.2, end + NAME_GAP, text_w, k["note"], name="배지 설명", align=align)
    if aux_kind(data):
        _record_chart(slide, data, top + h + BLOCK_GAP + 0.07, bottom)


def _record(slide, k: dict, x: float, y: float, w: float, h: float, icon: str, index: int):
    """실적 카드 하나: 값과 단위를 붙여 쓰고, 아이콘은 오른쪽 위 작은 원에."""
    box = D._textbox(slide, x + 0.25, y + 0.18, w - 0.25 - 0.65, 0.68, name="배지 값")
    p = box.text_frame.paragraphs[0]
    D._write(p, k["value"], D.T_DISPLAY, bold=True, color=D.BRAND_DEEP)
    if k["unit"]:
        D._write(p, k["unit"], D.T_H2, bold=True, color=D.BRAND_DEEP)
    _icon_circle(slide, x + w - 0.68, y + 0.21, 0.48, icon, index)
    tw = w - 0.4
    ly = y + 0.89
    lh = D._text_h(k["label"], D.T_BODY, tw)
    D._fit_box(slide, x + 0.25, ly, tw, lh, k["label"], (D.T_BODY,), name="실적 이름", bold=True)
    if k["note"]:
        D._fit_box(slide, x + 0.25, ly + lh + 0.03, tw, D._text_h(k["note"], D.T_SMALL, tw), k["note"], (D.T_SMALL,), name="실적 기준", color=D.MUTE)


SUM_UNITS = ("명", "곳", "건", "대", "개", "개소", "개사", "세대", "호", "기")  # 더해도 뜻이 있는 단위: 그래프 옆에 합계를 보인다


def _record_chart(slide, data: dict, y: float, bottom: float):
    """실적 카드 아래 그래프: 왼쪽에 이름·합계·기준, 오른쪽에 그래프. 합계는 계열이 하나이고 더해도 뜻이 있는 단위일 때만 적힌 값을 더해 보인다."""
    ctype, categories, series = D._chart_plan(data)
    unit = D._clean(data.get("unit")).strip()
    if len(series) != 1 or unit not in SUM_UNITS or ctype not in ("column", "bar") or len(categories) > D.CHART_POINTS[ctype] or not (series[0][0] or D._clean(data.get("left_title")).strip()):
        _aux_chart(slide, data, y, bottom)
        return
    name, values = D._clean(data.get("left_title")).strip() or series[0][0], series[0][1]  # 그래프 제목이 있으면 그것, 없으면 계열 이름
    h, side = bottom - y, 2.7
    D._card(slide, D.MARGIN, y, D.CONTENT_W, h, name="그래프 카드")
    x, note = D.MARGIN + 0.3, D._clean(data.get("note")).strip()
    if D._est_lines(note, D.T_BODY, side) > 3:
        note = ""
    note_h = D._text_h(note, D.T_BODY, side, 1.15) if note else 0.0
    name_h = max(0.36, D._text_h(name, D.T_H2, side))
    if name_h + 0.66 + note_h > h - 0.24:
        note, note_h = "", 0.0
    cy = y + max(0.12, (h - name_h - 0.66 - note_h) / 2)
    _name(slide, x, cy, side, name, name="그래프 이름", h=name_h)
    cy += name_h - 0.36
    box = D._textbox(slide, x, cy + 0.38, side, 0.64, name="그래프 합계")
    D._write(box.text_frame.paragraphs[0], D._number_text(sum(values)), D.T_DISPLAY, bold=True, color=D.BRAND)
    D._write(box.text_frame.paragraphs[0], unit, D.T_DISPLAY, bold=True, color=D.BRAND)
    if note:
        D._fit_box(slide, x, cy + 1.04, side, note_h, note, (D.T_BODY,), name="그래프 기준", color=D.TEXT, ls=1.15)
    D._line(slide, x + side + 0.2, y + 0.28, x + side + 0.2, bottom - 0.28, D.GRID_GREY, 1.0)
    frame = D._native_chart(slide, ctype, categories, series, unit, x + side + 0.35, y + 0.14, D.RIGHT - x - side - 0.55, h - 0.28, compact=True)
    plot = frame.chart.plots[0]
    plot.gap_width = 55
    plot.data_labels.number_format = D._number_format(series) + f'"{unit}"'
    D._chart_font(plot.data_labels.font, D.T_BODY, D.FONT_B, D.INK)
    D._chart_clean(frame.chart)


# ---------------------------------------------------------------- 해결 링

def _ring_geometry(data: dict, room: float) -> dict:
    d = min(room - 0.1, 3.5)
    card_w = (D.CONTENT_W - d) / 2 - 0.3
    text_w = card_w - 0.25 - ICON_D - 0.2 - 0.2
    need = max(_name_h(n.get("label"), text_w) + (NAME_GAP + _desc_h(D._clean(n.get("detail")).strip(), text_w) if D._clean(n.get("detail")).strip() else 0) for n in _items(data)) + 2 * 0.18
    return {"d": d, "card_w": card_w, "text_w": text_w, "need": need}


def _plan_ring(data: dict, room: float):
    geo = _ring_geometry(data, room)
    return ("ring", max(geo["need"], 1.1)) if geo["need"] <= room / 2 - 0.08 else None


def _draw_ring(slide, data, top, bottom):
    nodes = _items(data)
    _marker(slide, "ring", D.MARGIN, top, D.CONTENT_W, bottom - top)
    area = bottom - top
    geo = _ring_geometry(data, area)
    d, card_w, text_w = geo["d"], geo["card_w"], geo["text_w"]
    card_h = (_plan_ring(data, area) or ("ring", area / 2 - 0.1))[1]
    cx, cy = D.SLIDE_W / 2, top + area / 2
    for i in range(4):  # 4등분 링 (위 오른쪽부터 시계 방향)
        arc = slide.shapes.add_shape(MSO_SHAPE.BLOCK_ARC, Inches(cx - d / 2), Inches(cy - d / 2), Inches(d), Inches(d))
        arc.name = "해결 링"
        D._plain(arc)
        arc.fill.solid()
        arc.fill.fore_color.rgb = D.BRAND
        start = (270 + i * 90 + 1.5) % 360  # 3시 방향 0°, 시계 방향. python-pptx 는 각도를 60000/100000 으로 바꿔 받는다 (각도 × 0.6)
        arc.adjustments[0] = start * 0.6
        arc.adjustments[1] = ((start + 87) % 360) * 0.6
        arc.adjustments[2] = 0.22
    hole = d * 0.56
    D._rect(slide, cx - hole / 2, cy - hole / 2, hole, hole, D.WHITE, shape=MSO_SHAPE.OVAL, name="링 가운데")
    D._fit_box(slide, cx - hole / 2 + 0.2, cy - 0.5, hole - 0.4, 1.0, data.get("center"), (D.T_H2, D.T_BODY), name="링 이름", bold=True, align=PP_ALIGN.CENTER, wrap=True)
    up = max(top, cy - area / 4 - card_h / 2)      # 위아래 카드는 링의 위·아래 조각 높이에 맞춘다
    down = min(bottom - card_h, cy + area / 4 - card_h / 2)
    spots = [(D.RIGHT - card_w, up), (D.RIGHT - card_w, down), (D.MARGIN, down), (D.MARGIN, up)]  # 링 조각 순서(오른쪽 위→오른쪽 아래→왼쪽 아래→왼쪽 위)
    for i, node in enumerate(nodes):
        x, y = spots[i]
        detail = D._clean(node.get("detail")).strip()
        D._card(slide, x, y, card_w, card_h, name="링 칸")
        _icon_circle(slide, x + 0.25, y + (card_h - ICON_D) / 2, ICON_D, _icon(data, i), i)
        tx = x + 0.25 + ICON_D + 0.2
        text = _name_h(node.get("label"), text_w) + (NAME_GAP + _desc_h(detail, text_w) if detail else 0)
        end = _name(slide, tx, y + (card_h - text) / 2, text_w, node.get("label"), name="링 칸 이름")
        _desc(slide, tx, end + NAME_GAP, text_w, detail, name="링 칸 설명")


_PLAN = {"icon_cards": _plan_icon_cards, "summary_flow": _plan_summary, "risk_cards": _plan_risk, "roadmap": _plan_roadmap, "hex": _plan_hex, "ring": _plan_ring}

_DRAW = {"icon_cards": _draw_icon_cards, "summary_flow": _draw_summary_flow, "risk_cards": _draw_risk_cards, "comparison": _draw_comparison,
         "roadmap": _draw_roadmap, "hex": _draw_hex, "ring": _draw_ring}


def _evidence():
    from app import deck_evidence  # 순환 참조를 피해 늦게 불러온다

    return deck_evidence


for _v in ("chart_reasons", "split_causes", "cause_method", "steps_evidence"):  # 근거를 함께 보이는 모양은 `deck_evidence` 가 그린다
    _PLAN[_v] = lambda data, room, v=_v: _evidence().PLAN[v](data, room)
    _DRAW[_v] = lambda slide, data, top, bottom, v=_v: _evidence().DRAW[v](slide, data, top, bottom)


def draw(slide, data: dict, number: int, deck_title: str) -> bool:
    """모양으로 그릴 수 있으면 그리고 True. 아니면 아무것도 그리지 않고 False (기본 모양으로 그린다)."""
    if not fits(data):
        return False
    data = {**data, "icons": whole_icons(data)}
    D._header(slide, data, number, deck_title)
    top, bottom = _area(slide, data)
    _DRAW[data["variant"]](slide, data, top, bottom)
    return True
