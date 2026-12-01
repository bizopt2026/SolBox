"""제안서 장 모양 7종 (제안서 스킬 3): 아이콘 카드·핵심 요약 흐름·위험과 대응 카드·비교표·로드맵 화살표·육각 배지·해결 링.

`deck._draw_body` 가 장에 `variant` 가 있고 `fits` 가 참이면 여기서 그린다. 한도를 넘는 장은 `deck.paginate` 가 `variant` 를 비워
기본 모양으로 그린다. 모든 모양은 본문 영역(머리 아래 ~ 결론 띠 위)의 폭과 높이를 채운다 (사용자 지적 2026-12-02).
도형 이름: 모양마다 맨 처음 그리는 도형 하나가 `모양 <variant>` (시험·검사용), 아이콘 그림은 `아이콘`, 아이콘이 없을 때의 번호는 `아이콘 번호`.
"""
from __future__ import annotations

from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

from app import deck as D
from app import deck_icons

LIMITS = {
    "icon_cards": (3, 5), "summary_flow": (3, 3), "risk_cards": (2, 4), "roadmap": (3, 5), "hex": (2, 4), "ring": (4, 4),
}


def _items(slide: dict) -> list:
    v = slide.get("variant")
    if v in ("icon_cards", "summary_flow"):
        return D._list(slide, "bullets")
    if v == "risk_cards":
        return D._list(slide, "left")
    if v == "roadmap":
        return [s for s in D._list(slide, "steps") if isinstance(s, dict)]
    if v == "hex":
        return [k for k in D._list(slide, "kpis") if isinstance(k, dict)]
    if v == "ring":
        return [n for n in D._list(slide, "nodes") if isinstance(n, dict)]
    return []


def fits(slide: dict) -> bool:
    """이 장을 그 모양으로 그릴 수 있는가 (항목 수 한도, 종류 조건)."""
    v, kind = slide.get("variant") or "", slide.get("kind")
    if not v or v not in D.ontology.SLIDE_VARIANTS.get(kind, {}) or kind == "closing":
        return False
    if v == "comparison":
        cols, rows = D._list(slide, "columns"), D._list(slide, "rows")
        if not (3 <= len(cols) <= 4 and 2 <= len(rows) <= 7):
            return False
        avail = D.BODY_BOTTOM - D._body_top(slide) - COMPARISON_HEAD_H  # 결론 띠가 자라면 조금 더 좁지만 어림으로 충분하다
        return _comparison_row_need(slide) <= min(COMPARISON_ROW_MAX, avail / len(rows))
    if v == "ring" and slide.get("diagram_type") != "hub":
        return False
    if v == "risk_cards" and len(D._list(slide, "right")) < len(D._list(slide, "left")):
        return False
    lo, hi = LIMITS[v]
    return lo <= len(_items(slide)) <= hi


COMPARISON_HEAD_H = 0.5   # 비교표 머리 행 높이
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


def _icon_circle(slide, x, y, d, icon: str, index: int, *, fill=None, tone="white", outline=None):
    """아이콘 원: 채운 원(또는 흰 원 + 테두리) 안에 아이콘 그림. 아이콘이 없으면 번호 글."""
    circle = D._rect(slide, x, y, d, d, fill if fill is not None else D.BRAND, shape=MSO_SHAPE.OVAL, name="아이콘 원")
    if outline is not None:
        circle.line.color.rgb = outline
        circle.line.width = Pt(1.5)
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


def _icons(slide: dict) -> list[str]:
    return list(slide.get("icons") or [])


def _icon(slide: dict, i: int) -> str:
    icons = _icons(slide)
    return icons[i] if i < len(icons) else ""


def _area(slide, data):
    top = D._body_top(data)
    bottom = D._body_bottom(slide, data)
    return top, bottom


def _marker(slide, variant: str, x, y, w, h):
    """모양 표시용 투명한 바탕 도형 (맨 처음): 검사·시험이 모양을 알아보게 한다."""
    shp = D._rect(slide, x, y, w, h, D.PAGE_BG, name=f"모양 {variant}")
    shp.fill.background()
    return shp


def _draw_icon_cards(slide, data, top, bottom):
    items = D._list(data, "bullets")
    n = len(items)
    gap = D.GAP_X
    w = (D.CONTENT_W - gap * (n - 1)) / n
    h = bottom - top
    _marker(slide, "icon_cards", D.MARGIN, top, D.CONTENT_W, h)
    for i, item in enumerate(items):
        name, desc = _split(item)
        x = D.MARGIN + i * (w + gap)
        D._card(slide, x, top, w, h, name="아이콘 카드")
        D._rect(slide, x + 0.25, top, w - 0.5, 0.05, D.BRAND, name="카드 머리 선")
        d = 0.8
        cy = top + h * 0.16
        _icon_circle(slide, x + (w - d) / 2, cy, d, _icon(data, i), i, fill=[D.BRAND, D.ACCENT, D.COMPANY_GREY, D.BRAND_DEEP, D.SERIES_MID][i % 5])
        D._fit_box(slide, x + 0.2, cy + d + 0.25, w - 0.4, 0.42, name, (D.T_H2, D.T_BODY), name="카드 이름", bold=True)._element  # noqa: B018
        if desc:
            box = D._fit_box(slide, x + 0.2, cy + d + 0.72, w - 0.4, h - (cy - top) - d - 0.9, desc, (D.T_SMALL, D.T_CAPTION), name="카드 설명", color=D.MUTE, ls=1.3)
            box.text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
        for sh in list(slide.shapes)[-3:]:
            if sh.name == "카드 이름":
                sh.text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER


def _draw_summary_flow(slide, data, top, bottom):
    items = D._list(data, "bullets")
    facts = data.get("_facts") or []
    strip_h = 0.95 if facts else 0.0
    card_h = (bottom - top) - (strip_h + 0.25 if facts else 0)
    arrow_w = 0.45
    w = (D.CONTENT_W - 2 * arrow_w) / 3
    _marker(slide, "summary_flow", D.MARGIN, top, D.CONTENT_W, bottom - top)
    defaults = ["search-check", "lightbulb", "trending-up"]
    for i, item in enumerate(items):
        label, text = _split(item)
        x = D.MARGIN + i * (w + arrow_w)
        D._card(slide, x, top, w, card_h, name="요약 카드")
        _icon_circle(slide, x + 0.35, top + 0.35, 0.7, _icon(data, i) or defaults[i], i, fill=[D.BRAND, D.ACCENT, D.COMPANY_GREY][i])
        D._fit_box(slide, x + 0.35, top + 1.2, w - 0.7, 0.32, label, (D.T_SMALL,), name="요약 이름", bold=True, color=D.BRAND)
        D._fit_box(slide, x + 0.35, top + 1.55, w - 0.7, card_h - 1.75, text, (D.T_H2, D.T_BODY, D.T_SMALL), name="요약 글", ls=1.3)
        if i < 2:
            D._line(slide, x + w + 0.08, top + card_h / 2, x + w + arrow_w - 0.08, top + card_h / 2, D.BRAND_T3, 1.5, arrow=True, name="흐름 화살표")
    if facts:
        y = top + card_h + 0.25
        D._card(slide, D.MARGIN, y, D.CONTENT_W, strip_h, fill=D.BRAND_DEEP, name="숫자 띠")
        cw = D.CONTENT_W / len(facts)
        for k, (value, label) in enumerate(facts):
            x = D.MARGIN + k * cw
            if k:
                D._line(slide, x, y + 0.18, x, y + strip_h - 0.18, D.COVER_RULE, 0.75, name="구분선")
            D._fit_box(slide, x + 0.35, y + 0.1, cw - 0.5, 0.48, value, (D.T_H1, D.T_H2), name="숫자 띠 값", bold=True, color=D.WHITE)
            if label:
                D._fit_box(slide, x + 0.35, y + 0.6, cw - 0.5, 0.26, label, (D.T_CAPTION,), name="숫자 띠 이름", color=D.COVER_SUB)


def _draw_risk_cards(slide, data, top, bottom):
    risks, answers = D._list(data, "left"), D._list(data, "right")
    n = len(risks)
    rows = 1 if n <= 2 else 2
    cols = 2
    gx, gy = D.GAP_X, 0.2
    w = (D.CONTENT_W - gx) / cols
    h = ((bottom - top) - gy * (rows - 1)) / rows
    _marker(slide, "risk_cards", D.MARGIN, top, D.CONTENT_W, bottom - top)
    for i, risk in enumerate(risks):
        r, c = divmod(i, cols)
        x, y = D.MARGIN + c * (w + gx), top + r * (h + gy)
        D._card(slide, x, y, w, h, name="위험 카드")
        D._rect(slide, x, y + 0.15, 0.06, h - 0.3, D.ACCENT, name="카드 머리 선")
        d = 0.75
        _icon_circle(slide, x + 0.4, y + (h - d) / 2, d, _icon(data, i), i, fill=[D.BRAND, D.ACCENT, D.COMPANY_GREY, D.BRAND_DEEP][i % 4])
        tx = x + 0.4 + d + 0.3
        D._fit_box(slide, tx, y + h / 2 - 0.5, w - (tx - x) - 0.3, 0.42, D._clean(risk), (D.T_H2, D.T_BODY), name="위험 이름", bold=True)
        D._fit_box(slide, tx, y + h / 2 - 0.02, w - (tx - x) - 0.3, 0.6, D._clean(answers[i]) if i < len(answers) else "", (D.T_BODY, D.T_SMALL), name="위험 대응", color=D.MUTE, ls=1.25)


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
    for r in range(n_r):
        for c in range(n_c):
            cell = table.cell(r, c)
            text = cols[c] if r == 0 else (rows[r - 1][c] if c < len(rows[r - 1]) else "")
            ours = c == 1
            cell.fill.solid()
            cell.fill.fore_color.rgb = (D.BRAND if ours else D.SURFACE2) if r == 0 else (D.BRAND_PALE if ours else D.WHITE)
            cell.margin_left = cell.margin_right = Inches(0.15)
            D._cell_border(cell, bottom=0 < r < n_r - 1)
            tf = cell.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.alignment = PP_ALIGN.LEFT if c == 0 else PP_ALIGN.CENTER
            from pptx.enum.text import MSO_ANCHOR

            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            if r > 0 and c > 0 and text.strip() in _MARK:
                marks.append((r, c, _MARK[text.strip()]))
                continue
            color = D.WHITE if (r == 0 and ours) else (D.MUTE if r == 0 else (D.BRAND_DEEP if ours else (D.INK if c == 0 else D.TEXT)))
            D._write(p, text, D.T_SMALL if r == 0 else D.T_BODY, bold=(r == 0) or c == 0 or ours, color=color)
    for r, c, kind in marks:
        x = D.MARGIN + sum(widths[:c])
        y = top + head_h + (r - 1) * row_h
        s = 0.26 if kind == "check" else 0.2
        path = deck_icons.icon_path(kind, "slate")
        if path is not None:
            pic = slide.shapes.add_picture(str(path), Inches(x + (widths[c] - s) / 2), Inches(y + (row_h - s) / 2), Inches(s), Inches(s))
            pic.name = "비교 표시"


def _draw_roadmap(slide, data, top, bottom):
    steps = _items(data)
    n = len(steps)
    tip = 0.4
    seg = (D.CONTENT_W - tip) / n
    _marker(slide, "roadmap", D.MARGIN, top, D.CONTENT_W, bottom - top)
    area = bottom - top
    icon_d = 0.72
    icon_y = top + area * 0.08
    bar_y = icon_y + icon_d + 0.3
    bar_h = 0.46
    colors = [D.BRAND_T3, D.COMPANY_GREY, D.SERIES_MID, D.BRAND, D.BRAND_DEEP][-n:]
    for i, st in enumerate(steps):
        x = D.MARGIN + i * seg
        _icon_circle(slide, x + (seg - icon_d) / 2, icon_y, icon_d, _icon(data, i), i, fill=D.BRAND_PALE, tone="slate")
        last = i == n - 1
        shp = D._rect(slide, x, bar_y, seg + (tip if last else 0), bar_h, colors[i], shape=MSO_SHAPE.PENTAGON if last else MSO_SHAPE.RECTANGLE, name="로드맵 막대")
        tf = D._frame(shp.text_frame)
        tf.paragraphs[0].alignment = PP_ALIGN.CENTER
        D._write(tf.paragraphs[0], f"PHASE {i + 1}", D.T_CAPTION, bold=True, color=D.WHITE, spacing=2)
        D._fit_box(slide, x + 0.15, bar_y + bar_h + 0.3, seg - 0.3, 0.42, st.get("name"), (D.T_H2, D.T_BODY), name="로드맵 이름", bold=True)
        if D._clean(st.get("detail")).strip():
            D._fit_box(slide, x + 0.15, bar_y + bar_h + 0.75, seg - 0.3, bottom - (bar_y + bar_h + 0.8), st.get("detail"), (D.T_SMALL, D.T_CAPTION), name="로드맵 설명", color=D.MUTE, ls=1.3)


def _draw_hex(slide, data, top, bottom):
    kpis = _items(data)
    n = len(kpis)
    w = D.CONTENT_W / n
    _marker(slide, "hex", D.MARGIN, top, D.CONTENT_W, bottom - top)
    area = bottom - top
    hw, hh = 1.15, 1.3
    hy = top + area * 0.06
    fills = [D.BRAND, D.ACCENT, D.COMPANY_GREY, D.BRAND_DEEP]
    for i, k in enumerate(kpis):
        cx = D.MARGIN + i * w + w / 2
        shp = slide.shapes.add_shape(MSO_SHAPE.HEXAGON, Inches(cx - hh / 2), Inches(hy + (hh - hw) / 2), Inches(hh), Inches(hw))
        shp.rotation = 90
        shp.name = "육각 배지"
        D._plain(shp)
        shp.fill.solid()
        shp.fill.fore_color.rgb = fills[i % 4]
        s = 0.5
        path = deck_icons.icon_path(deck_icons.clean_icon(_icon(data, i)), "white")
        if path is not None:
            pic = slide.shapes.add_picture(str(path), Inches(cx - s / 2), Inches(hy + (hh - s) / 2), Inches(s), Inches(s))
            pic.name = "아이콘"
        else:
            box = D._textbox(slide, cx - 0.4, hy + hh / 2 - 0.3, 0.8, 0.6, name="아이콘 번호")
            tf = D._frame(box.text_frame)
            tf.paragraphs[0].alignment = PP_ALIGN.CENTER
            D._write(tf.paragraphs[0], str(i + 1), D.T_H2, bold=True, color=D.WHITE)
        vy = hy + hh + 0.25
        box = D._textbox(slide, cx - w / 2 + 0.15, vy, w - 0.3, 0.72, name="배지 값")  # T_DISPLAY 한 줄 높이
        p = box.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        D._write(p, D._clean(k.get("value")), D.T_DISPLAY if len(D._clean(k.get("value"))) <= 5 else D.T_H1, bold=True, color=D.BRAND_DEEP)
        unit = D._clean(k.get("unit")).strip()
        if unit:
            D._write(p, " " + unit, D.T_H2, bold=True, color=D.BRAND_DEEP)
        lb = D._fit_box(slide, cx - w / 2 + 0.15, vy + 0.78, w - 0.3, 0.36, k.get("label"), (D.T_H2, D.T_BODY), name="배지 이름", bold=True)
        lb.text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
        if D._clean(k.get("note")).strip():
            nb = D._fit_box(slide, cx - w / 2 + 0.15, vy + 1.16, w - 0.3, max(0.3, bottom - (vy + 1.2)), k.get("note"), (D.T_SMALL, D.T_CAPTION), name="배지 설명", color=D.MUTE)
            nb.text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER


def _draw_ring(slide, data, top, bottom):
    nodes = _items(data)
    _marker(slide, "ring", D.MARGIN, top, D.CONTENT_W, bottom - top)
    area = bottom - top
    d = min(area - 0.1, 3.4)
    cx, cy = D.SLIDE_W / 2, top + area / 2
    fills = [D.BRAND, D.ACCENT, D.COMPANY_GREY, D.BRAND_DEEP]
    for i in range(4):  # 4등분 링 (위 오른쪽부터 시계 방향)
        arc = slide.shapes.add_shape(MSO_SHAPE.BLOCK_ARC, Inches(cx - d / 2), Inches(cy - d / 2), Inches(d), Inches(d))
        arc.name = "해결 링"
        D._plain(arc)
        arc.fill.solid()
        arc.fill.fore_color.rgb = fills[i]
        start = (270 + i * 90 + 1.5) % 360  # 3시 방향 0°, 시계 방향. python-pptx 는 각도를 60000/100000 으로 바꿔 받는다 (각도 × 0.6)
        arc.adjustments[0] = start * 0.6
        arc.adjustments[1] = ((start + 87) % 360) * 0.6
        arc.adjustments[2] = 0.22
    hole = d * 0.56
    D._rect(slide, cx - hole / 2, cy - hole / 2, hole, hole, D.WHITE, shape=D.MSO_SHAPE.OVAL, name="링 가운데")
    D._fit_box(slide, cx - hole / 2 + 0.1, cy - 0.3, hole - 0.2, 0.6, data.get("center"), (D.T_H2, D.T_BODY), name="링 이름", bold=True).text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
    card_w = (D.CONTENT_W - d) / 2 - 0.5
    card_h = min(1.15, area / 2 - 0.15)
    spots = [(D.RIGHT - card_w, top), (D.RIGHT - card_w, bottom - card_h), (D.MARGIN, bottom - card_h), (D.MARGIN, top)]  # 링 조각 순서(오른쪽 위→오른쪽 아래→왼쪽 아래→왼쪽 위)
    for i, node in enumerate(nodes):
        x, y = spots[i]
        D._card(slide, x, y, card_w, card_h, name="링 칸")
        dd = 0.62
        _icon_circle(slide, x + 0.3, y + (card_h - dd) / 2, dd, _icon(data, i), i, fill=fills[i])
        tx = x + 0.3 + dd + 0.25
        D._fit_box(slide, tx, y + card_h / 2 - 0.42, card_w - (tx - x) - 0.2, 0.38, node.get("label"), (D.T_H2, D.T_BODY), name="링 칸 이름", bold=True)
        if D._clean(node.get("detail")).strip():
            D._fit_box(slide, tx, y + card_h / 2 - 0.02, card_w - (tx - x) - 0.2, 0.42, node.get("detail"), (D.T_SMALL, D.T_CAPTION), name="링 칸 설명", color=D.MUTE)


_DRAW = {"icon_cards": _draw_icon_cards, "summary_flow": _draw_summary_flow, "risk_cards": _draw_risk_cards, "comparison": _draw_comparison,
         "roadmap": _draw_roadmap, "hex": _draw_hex, "ring": _draw_ring}


def draw(slide, data: dict, number: int, deck_title: str) -> bool:
    """모양으로 그릴 수 있으면 그리고 True. 아니면 아무것도 그리지 않고 False (기본 모양으로 그린다)."""
    if not fits(data):
        return False
    D._header(slide, data, number, deck_title)
    top, bottom = _area(slide, data)
    _DRAW[data["variant"]](slide, data, top, bottom)
    return True
