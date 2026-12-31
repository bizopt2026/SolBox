"""근거를 함께 보이는 장 모양 4종 (사용자 요청 2026-12-31 "샘플 본거랑 차이가 많은거 같은데", 디자인팀 네 모양 개발 기준).

- `chart_reasons` 숫자와 까닭: 왼쪽 그래프 카드(제목·설명·숫자 둘) + 오른쪽 까닭 카드 2~4장
- `split_causes` 경계와 원인: 앞뒤를 가르는 띠 카드 + 원인 카드 2~4장(남는 문제)
- `cause_method` 원인과 방법 짝: 한 줄에 원인 → 도입 방법 → 얻는 것, 2~5줄
- `steps_evidence` 단계와 근거: 단계 카드 3~5장 + 그래프 + 기능 목록 2~4개

`deck_layouts` 가 표(`_PLAN`·`_DRAW`)에 올려 부른다. 자리와 크기는 기준 문서대로 포인트(pt)로 적고 그릴 때 인치로 바꾼다.
글자 크기를 줄이거나 글을 자르지 않는다. 글이 칸에 들지 않거나 개수가 맞지 않으면 `plan` 이 None 이고, `split_off` 가 같은 내용을 지금 있던 모양의 장들로 나눈다.
구성안에 새 칸을 만들지 않는다: 그래프 제목은 `left_title`, 앞뒤 경계는 `nodes`(이름 = 띠 글, 묶음 = 머리말, 설명), 기능 목록은 `right_title`·`right` 를 쓴다."""
from __future__ import annotations

from pptx.enum.chart import XL_CHART_TYPE, XL_LABEL_POSITION, XL_LEGEND_POSITION, XL_TICK_MARK
from pptx.chart.data import CategoryChartData
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

from app import deck as D
from app import deck_layouts as L

VARIANTS = D.ontology.EVIDENCE_VARIANTS
X0, W0 = D.MARGIN * 72, 899.3      # 본문 왼쪽 끝과 폭 (pt)
R_CARD, R_SOFT, R_STEP = 7.2, 6.0, 6.1
STACK_COLORS = {2: (D.BRAND, D.GRID_GREY), 3: (D.BRAND, D.SERIES_LIGHT, D.GRID_GREY)}


# ---------------------------------------------------------------- 도우미 (pt)

def _p(v: float) -> float:
    return v / 72


def _h(text, pt: float, w: float, ls: float = 1.0) -> float:
    """글 높이 (pt)."""
    return D._text_h(text, pt, _p(w), ls) * 72


def _one(text, pt: float, w: float) -> bool:
    return D._est_lines(text, pt, _p(w)) <= 1


def _text(slide, x, y, w, h, text, pt, *, name, bold=False, color=D.TEXT, align=None, ls=1.0):
    if D._clean(text).strip():
        D._fit_box(slide, _p(x), _p(y), _p(w), _p(h), text, (pt,), name=name, bold=bold, color=color, align=align, ls=ls)


def _card(slide, x, y, w, h, *, soft=False, fill=None, name="카드"):
    return D._card(slide, _p(x), _p(y), _p(w), _p(h), fill=fill if fill is not None else (D.BRAND_PALE if soft else D.WHITE), radius=_p(R_SOFT if soft else R_STEP if fill is not None else R_CARD),
                   shadow=not soft and fill is None, name=name)


def _icon(slide, x, y, d, icon, index, *, white=False):
    if white:
        L._icon_circle(slide, _p(x), _p(y), _p(d), icon, index, fill=D.WHITE, tone="slate")
    else:
        L._icon_circle(slide, _p(x), _p(y), _p(d), icon, index)


def _rule(slide, x1, y1, x2, y2, color=D.GRID_GREY):
    D._line(slide, _p(x1), _p(y1), _p(x2), _p(y2), color, 1.0)


def _arrow(slide, x, cy, w, h):
    D._rect(slide, _p(x), _p(cy - h / 2), _p(w), _p(h), D.COMPANY_GREY, shape=MSO_SHAPE.CHEVRON, name="흐름 화살표")


def _pairs(items: list) -> list[tuple[str, str]]:
    return [L._split(i) for i in items]


def _chart(data: dict):
    return D._chart_plan(data) if D._list(data, "categories") else None


def _facts(data: dict) -> list[dict]:
    """그래프 아래 숫자. 바로 위 그래프에 이미 적힌 값(단위까지 같은 것)은 되풀이하지 않는다 (디자인팀 2026-12-31)."""
    chart, unit = _chart(data), D._clean(data.get("unit")).strip()
    shown = {float(v) for _, values in chart[2] for v in values} if chart else set()
    return [k for k in D._kpis(data) if not (k["unit"] == unit and _number(k["value"]) in shown)]


def _number(text: str) -> float | None:
    try:
        return float(text.replace(",", ""))
    except ValueError:
        return None


def _caption(data: dict) -> str:
    """그래프 설명 한 줄: 기준과 단위."""
    note, unit = D._clean(data.get("note")).strip(), D._clean(data.get("unit")).strip()
    return f"{note} ({unit})" if note and unit and unit not in note else note or (f"단위: {unit}" if unit else "")


def _desc_h(text, w: float) -> float:
    return _h(text, D.T_BODY, w, L.DESC_LS)


# ---------------------------------------------------------------- 그래프

def is_share(categories: list, series: list) -> bool:
    """항목마다 계열의 합이 100 인 비율 자료인가 (반올림 차이 ±0.5). 그러면 100% 누적 막대로 그린다."""
    return 2 <= len(series) <= 3 and 2 <= len(categories) <= 4 and all(min(v) >= 0 for _, v in series) and all(abs(sum(v[i] for _, v in series) - 100) <= 0.5 for i in range(len(categories)))


def _stacked(slide, categories: list, series: list, x, y, w, h):
    """가로 100% 누적 막대: 앞 계열이 진하다. 폭이 6% 보다 좁은 조각에는 숫자를 쓰지 않는다."""
    fmt = D._number_format(series)  # 하나라도 소수면 모두 소수로 (44.0 과 92.3)
    cd = CategoryChartData(number_format=fmt)
    cd.categories = list(reversed(categories))
    for name, values in series:
        cd.add_series(name or "값", list(reversed(values)))
    frame = slide.shapes.add_chart(XL_CHART_TYPE.BAR_STACKED_100, Inches(_p(x)), Inches(_p(y)), Inches(_p(w)), Inches(_p(h)), cd)
    frame.name = "그래프"
    chart = frame.chart
    chart.has_title = False
    D._chart_font(chart.font, D.T_SMALL, D.FONT, D.TEXT)
    chart.has_legend = True
    chart.legend.position, chart.legend.include_in_layout = XL_LEGEND_POSITION.TOP, False
    D._chart_font(chart.legend.font, D.T_SMALL, D.FONT, D.TEXT)
    plot = chart.plots[0]
    plot.gap_width, plot.overlap = 45, 100
    plot.has_data_labels = True
    labels = plot.data_labels
    labels.number_format, labels.number_format_is_linked, labels.show_value, labels.position = fmt, False, True, XL_LABEL_POSITION.CENTER
    D._chart_font(labels.font, D.T_BODY, D.FONT_B, D.INK)
    for i, item in enumerate(plot.series):
        color = STACK_COLORS[len(series)][i]
        item.format.fill.solid()
        item.format.fill.fore_color.rgb = color
        values = list(reversed(series[i][1]))
        own = item.data_labels
        own.number_format, own.number_format_is_linked, own.show_value, own.position = fmt, False, True, XL_LABEL_POSITION.CENTER
        D._chart_font(own.font, D.T_BODY, D.FONT_B, D.WHITE if color == D.BRAND else D.INK)
        for k, value in enumerate(values):
            if value < 6:  # 좁은 조각의 숫자만 지운다
                spot = item.points[k].data_label._get_or_add_dLbl()
                for old in list(spot)[1:]:
                    spot.remove(old)
                spot.append(spot.makeelement(f"{{{D._C}}}delete", {"val": "1"}))
    _hide_axes(chart)
    D._chart_clean(chart)
    return frame


def _hide_axes(chart):
    cat, val = chart.category_axis, chart.value_axis
    cat.has_major_gridlines = False
    cat.major_tick_mark = cat.minor_tick_mark = XL_TICK_MARK.NONE
    cat.format.line.color.rgb = D.AXIS_GREY
    cat.format.line.width = Pt(0.75)
    D._chart_font(cat.tick_labels.font, D.T_BODY, D.FONT, D.INK)
    val.has_major_gridlines = False
    val.major_tick_mark = val.minor_tick_mark = XL_TICK_MARK.NONE
    val.visible = False
    val.minimum_scale = 0


def _bars(slide, data: dict, x, y, w, h):
    """값 막대: 계열이 둘이면 옅은 색 → 진한 색. 꺾은선·도넛은 원래 그래프 그대로."""
    ctype, categories, series = _chart(data)
    frame = D._native_chart(slide, ctype, categories, series, "", _p(x), _p(y), _p(w), _p(h), compact=True)
    chart = frame.chart
    if ctype in ("column", "bar"):
        plot = chart.plots[0]
        plot.gap_width = 70
        if len(series) == 2:
            plot.overlap = -5
            for item, color in zip(plot.series, (D.SERIES_LIGHT, D.BRAND)):
                item.format.fill.fore_color.rgb = color
        D._chart_font(plot.data_labels.font, D.T_BODY, D.FONT_B, D.INK)
        D._chart_font(chart.category_axis.tick_labels.font, D.T_BODY, D.FONT, D.INK)
        if chart.has_legend:
            chart.legend.position = XL_LEGEND_POSITION.TOP
        D._chart_clean(chart)
    return frame


def _any_chart(slide, data: dict, x, y, w, h):
    _, categories, series = _chart(data)
    return _stacked(slide, categories, series, x, y, w, h) if is_share(categories, series) else _bars(slide, data, x, y, w, h)


# ---------------------------------------------------------------- A. 숫자와 까닭

A_LEFT, A_GAP, A_RIGHT_X, A_RIGHT_W = 439.2, 10.8, 484.0, 445.7
A_TEXT_X, A_TEXT_W = 574.0, 340.0


def _fact_text(k: dict) -> tuple[str, str]:
    value = f"{k['value']}{k['unit']}" if len(k["unit"]) <= 1 else f"{k['value']} {k['unit']}".strip()
    return value, k["label"] or k["note"]


def _plan_reasons(data: dict, room: float):
    room *= 72
    items = _pairs(D._list(data, "bullets"))
    n, facts, chart = len(items), _facts(data), _chart(data)
    if not 2 <= n <= 4 or len(facts) > 2:
        return None
    if chart is None and not facts:  # 숫자가 하나도 없으면 까닭 카드만 가로로
        need = _causes_need(items, [""] * n, (W0 - 14.4 * (n - 1)) / n, stacked=False)
        return "cards" if need is not None and need <= room else None
    if chart is not None and len(chart[1]) > 6:
        return None
    if not _one(data.get("left_title") or "", D.T_H2, 396) or not _one(_caption(data), D.T_SMALL, 396):
        return None
    if chart is not None and any(not _one(v, D.T_H2, 194) or not _one(t, D.T_SMALL, 198) for v, t in map(_fact_text, facts)):
        return None
    if chart is None and any(not _one(_fact_text(k)[0], D.T_DISPLAY, 396) or _desc_h(_fact_text(k)[1], 396) > 46 for k in facts):
        return None
    h = (room - A_GAP * (n - 1)) / n
    if any(not _one(name, D.T_H2, A_TEXT_W) or 25.9 + (2.2 + _desc_h(desc, A_TEXT_W) if desc else 0) > h - 8 for name, desc in items):
        return None
    return "split"


def _draw_reasons(slide, data, top, bottom):
    L._marker(slide, "chart_reasons", D.MARGIN, top, D.CONTENT_W, bottom - top)
    y, H = top * 72, (bottom - top) * 72
    items = _pairs(D._list(data, "bullets"))
    n = len(items)
    if _plan_reasons(data, bottom - top) == "cards":
        need = _causes_need(items, [""] * n, (W0 - 14.4 * (n - 1)) / n, stacked=False)
        _cause_cards(slide, data, items, [""] * n, y, min(H, need * 1.15), name="까닭")
        return
    _card(slide, X0, y, A_LEFT, H, name="그래프 카드")
    facts = [_fact_text(k) for k in _facts(data)]
    title, caption = D._clean(data.get("left_title")).strip(), _caption(data)
    cy = y + 12.9
    if title:
        _text(slide, 52, cy, 396, 25.9, title, D.T_H2, name="그래프 제목", bold=True, color=D.INK)
        cy += 27.4
    if caption:
        _text(slide, 52, cy, 396, 21.6, caption, D.T_SMALL, name="그래프 설명", color=D.MUTE)
        cy += 24.5
    if _chart(data) is None:
        each = (y + H - 14 - cy) / len(facts)
        for i, (value, text) in enumerate(facts):
            fy = cy + i * each + max(0, (each - 51 - _desc_h(text, 396)) / 2)
            if i:
                _rule(slide, 52, cy + i * each, 448, cy + i * each)
            _text(slide, 52, fy, 396, 51, value, D.T_DISPLAY, name="큰 숫자", bold=True, color=D.BRAND)
            _text(slide, 52, fy + 51, 396, _desc_h(text, 396), text, D.T_BODY, name="큰 숫자 설명", ls=L.DESC_LS)
    else:
        end = y + H - (69.8 if facts else 5)
        _any_chart(slide, data, 44.8, cy, 410.4, end - 7.2 - cy)
        if facts:
            _rule(slide, 52, end, 448, end)
            for i, (value, text) in enumerate(facts):
                fx, fw = (52, 396) if len(facts) == 1 else (52 + 205.2 * i, 194.4)
                _text(slide, fx, end + 7.2, fw, 30.2, value, D.T_H2, name="그래프 숫자", bold=True, color=D.BRAND_DEEP)
                _text(slide, fx, end + 37.4, max(fw, 198), 21.6, text, D.T_SMALL, name="그래프 숫자 설명", color=D.MUTE)
    h = (H - A_GAP * (n - 1)) / n
    d = 36 if n == 4 else 50.4
    for i, (name, desc) in enumerate(items):
        ry = y + i * (h + A_GAP)
        _card(slide, A_RIGHT_X, ry, A_RIGHT_W, h, name="까닭 카드")
        _icon(slide, 504.1 + (50.4 - d) / 2, ry + (h - d) / 2, d, L._icon(data, i), i)
        dh = _desc_h(desc, A_TEXT_W)
        ty = ry + (h - 25.9 - (2.2 + dh if desc else 0)) / 2
        _text(slide, A_TEXT_X, ty, A_TEXT_W, 25.9, name, D.T_H2, name="까닭 이름", bold=True, color=D.INK)
        _text(slide, A_TEXT_X, ty + 28.1, A_TEXT_W, dh, desc, D.T_BODY, name="까닭 설명", ls=L.DESC_LS)


# ---------------------------------------------------------------- B. 경계와 원인

B_BAND_H, B_GAP = 102.0, 16.4
B_FRONT, B_BACK = 482.0, 374.1


def _causes_need(items, remains, w: float, *, stacked: bool) -> float | None:
    """원인 카드 하나에 필요한 높이 (pt). 이름이 한 줄에 안 들어가면 None."""
    if any(not _one(name, D.T_H2, w - 66) for name, _ in items) or any(r and not _one(r, D.T_BODY, w - 46) for r in remains):
        return None
    desc = max(_desc_h(d, w - 32) for _, d in items)
    if stacked:
        return 54 + (6 + desc if desc else 0) + (6 + 54 if any(remains) else 0) + 14
    return 17.4 + 40.3 + (17.3 + desc if desc else 0) + (14 + 56 if any(remains) else 0) + 16


def _cause_cards(slide, data, items, remains, y, h, *, name="원인", x=X0, w=None, first=0, stacked=False):
    n = len(items)
    w = (W0 - 14.4 * (n - 1)) / n if w is None else w
    for i, (label, desc) in enumerate(items):
        cx = x + i * (w + 14.4)
        _card(slide, cx, y, w, h, name=f"{name} 카드")
        head = 10 if stacked else 17.4
        _icon(slide, cx + 18, y + head, 40.3, L._icon(data, first + i), first + i)
        _text(slide, cx + 65.4, y + head, w - 66, 40.3, label, D.T_H2, name=f"{name} 이름", bold=True, color=D.INK)
        _text(slide, cx + 18, y + (54 if stacked else 75), w - 32, _desc_h(desc, w - 32), desc, D.T_BODY, name=f"{name} 설명", ls=L.DESC_LS)
        if any(remains):
            bh = 54 if stacked else 56
            by = y + h - (14 if stacked else 16) - bh
            _card(slide, cx + 14.4, by, w - 28.8, bh, soft=True, name="보조 상자")
            _text(slide, cx + 23, by + 6, w - 43.2, 17.3, "남는 문제", D.T_SMALL, name="이름표", color=D.MUTE)
            _text(slide, cx + 23, by + 26, w - 46, 23, remains[i], D.T_BODY, name="남는 문제", bold=True, color=D.BRAND_DEEP)


def _sides(data: dict) -> list[dict]:
    return D._nodes(data)


def _plan_causes(data: dict, room: float):
    room *= 72
    items = _pairs(D._list(data, "bullets"))
    n, sides = len(items), _sides(data)
    remains = L.aligned(data, "remains", n)
    if not 2 <= n <= 4 or len(sides) not in (0, 2) or (any(remains) and not all(remains)):
        return None
    if sides:
        for node, w in zip(sides, (B_FRONT, B_BACK)):
            if not _one(node["label"], D.T_BODY, w - 24) or not _one(f"{node['group']}   {node['detail']}", D.T_BODY, w):
                return None
        room -= B_BAND_H + B_GAP
    if not sides and n == 4:
        need = _causes_need(items, remains, (W0 - 14.4) / 2, stacked=True)
        limit = (room - 14.4) / 2
        return ("grid", limit if any(remains) else min(limit, need * 1.1)) if need is not None and need <= limit else None
    need = _causes_need(items, remains, (W0 - 14.4 * (n - 1)) / n, stacked=False)
    if need is None or need > room + 0.5:
        return None
    return "row", min(room, 212.0) if any(remains) else min(room, need * 1.15)


def _draw_causes(slide, data, top, bottom):
    L._marker(slide, "split_causes", D.MARGIN, top, D.CONTENT_W, bottom - top)
    y, items, sides = top * 72, _pairs(D._list(data, "bullets")), _sides(data)
    remains = L.aligned(data, "remains", len(items))
    mode, h = _plan_causes(data, bottom - top)
    if sides:
        _card(slide, X0, y, W0, B_BAND_H, name="경계 카드")
        for i, (node, x, w) in enumerate(zip(sides, (52.0, 534.0), (B_FRONT, B_BACK))):
            band = D._rect(slide, _p(x), _p(y + 15.9), _p(w), _p(28.8), D.BRAND if i else D.MUTE, shape=MSO_SHAPE.PENTAGON if i else MSO_SHAPE.RECTANGLE, name="경계 띠")
            D._shape_text(band, node["label"], (D.T_BODY,), color=D.WHITE, bold=True, pad=0.1)
            box = D._textbox(slide, _p(x), _p(y + 55.4), _p(w), _p(32.4), name="경계 설명")
            par = box.text_frame.paragraphs[0]
            par.alignment = PP_ALIGN.CENTER
            if node["group"]:
                D._write(par, node["group"] + ("   " if node["detail"] else ""), D.T_BODY, bold=True, color=D.BRAND if i else D.INK)
            if node["detail"]:
                D._write(par, node["detail"], D.T_BODY, color=D.TEXT)
        y += B_BAND_H + B_GAP
    if mode == "grid":
        for r in range(2):
            _cause_cards(slide, data, items[2 * r:2 * r + 2], remains[2 * r:2 * r + 2], y + r * (h + 14.4), h, w=(W0 - 14.4) / 2, first=2 * r, stacked=True)
        return
    _cause_cards(slide, data, items, remains, y, h)


# ---------------------------------------------------------------- C. 원인과 방법 짝

C_ROW_H = {2: 110.0, 3: 95.0, 4: 67.0, 5: 53.0}


def _method_rows(data: dict) -> list[tuple[str, str, str, str]]:
    out = []
    for row in D._list(data, "rows"):
        cells = [D._clean(c).strip() for c in row] + ["", "", ""]
        name, desc = L._split(cells[1])
        out.append((cells[0], name, desc, cells[2]))
    return out


def _method_height(data: dict, room: float) -> float:
    n = len(_method_rows(data))
    return min(C_ROW_H.get(n, 53.0), (room - 25.4 - 10 * (n - 1)) / n)


def _plan_methods(data: dict, room: float):
    room *= 72
    rows, columns = _method_rows(data), [D._clean(c).strip() for c in D._list(data, "columns")]
    if not 2 <= len(rows) <= 5 or not 2 <= len(columns) <= 3 or any(len(r) != len(columns) for r in D._list(data, "rows")):
        return None
    if any(not cause or not name for cause, name, _, _ in rows):  # 짝지을 원인이나 방법이 없는 줄이 있으면 이 모양이 아니다
        return None
    h, gains = _method_height(data, room), any(r[3] for r in rows)
    desc_w = 364.0 if gains else 570.0
    for cause, name, desc, gain in rows:
        if not _one(cause, D.T_H2, 194.4) or not _one(name, D.T_H2, 360) or 25.9 + _desc_h(desc, desc_w) > h - 4 or _h(gain, D.T_BODY, 194, L.DESC_LS) > h - 4:
            return None
    return h if h >= 45 else None


def _draw_methods(slide, data, top, bottom):
    L._marker(slide, "cause_method", D.MARGIN, top, D.CONTENT_W, bottom - top)
    y0, rows = top * 72, _method_rows(data)
    h = _plan_methods(data, bottom - top)
    gains = any(r[3] for r in rows)
    heads = [D._clean(c).strip() for c in D._list(data, "columns")]
    for x, w, text in zip((48.4, 289.6, 724.0), (216, 396, 202), heads if gains else heads[:2]):
        _text(slide, x, y0, w, 21.6, text, D.T_BODY, name="열 머리", bold=True, color=D.MUTE)
    for i, (cause, name, desc, gain) in enumerate(rows):
        y = y0 + 25.4 + i * (h + 10)
        _card(slide, X0, y, 216, h, soft=True, name="원인 칸")
        _text(slide, 48.4, y, 194.4, h, cause, D.T_H2, name="짝 원인", bold=True, color=D.BRAND_DEEP)
        _arrow(slide, 251.4, y + h / 2, 14.4, 18.7)
        _card(slide, 271.6, y, 658.1, h, name="방법 칸")
        d = 41.8 if h >= 60 else 36
        _icon(slide, 287.4 + (41.8 - d) / 2, y + (h - d) / 2, d, L._icon(data, i), i)
        w = 364.0 if gains else 570.0
        dh = _desc_h(desc, w)
        gap = 2.1 if h >= 60 else 0
        ty = y + (h - 25.9 - (gap + dh if desc else 0)) / 2
        _text(slide, 343.6, ty, 360, 25.9, name, D.T_H2, name="방법 이름", bold=True, color=D.INK)
        _text(slide, 343.6, ty + 25.9 + gap, w, dh, desc, D.T_BODY, name="방법 설명", ls=L.DESC_LS)
        if gain:
            _rule(slide, 714, y + h / 2 - 18.7, 714, y + h / 2 + 18.7)
            _text(slide, 727, y, 200, h, gain, D.T_BODY, name="얻는 것", bold=True, color=D.BRAND, ls=L.DESC_LS)


# ---------------------------------------------------------------- D. 단계와 근거

D_STEP_H, D_GAP = 78.0, 16.4
D_LEFT_W, D_RIGHT_X, D_RIGHT_W = 475.2, 520.0, 409.7


def _steps(data: dict) -> list[dict]:
    return [s for s in D._list(data, "steps") if isinstance(s, dict)]


def _list_pitch(n: int, room: float) -> float:
    return min({2: 80.0, 3: 60.0, 4: 46.0}[n], room / n)


def _plan_steps(data: dict, room: float):
    room *= 72
    steps, items, chart = _steps(data), _pairs(D._list(data, "right")), _chart(data)
    n = len(steps)
    if not 3 <= n <= 5 or (chart is None and not items) or (items and not 2 <= len(items) <= 4) or any(L.step_tasks(s) or L.step_output(s) for s in steps):
        return None
    w = (W0 - 10.8 * (n - 1)) / n
    tw = w - 57
    details = [D._clean(s.get("detail")).strip() for s in steps]
    if any(not _one(D._clean(s.get("name")).strip(), D.T_H2, tw) for s in steps) or any(not _one(d, D.T_SMALL, tw + 3) for d in details) or (any(details) and not all(details)):
        return None
    low = room - D_STEP_H - D_GAP
    if low < 170 or (chart is not None and len(chart[1]) > (5 if items else 7)):
        return None
    if chart is not None and (not _one(data.get("left_title") or "", D.T_H2, 432) or not _one(_caption(data), D.T_SMALL, 432)):
        return None
    if items:
        wide = chart is None
        text_w = 330.0 if wide else 330.4
        rows = (len(items) + 1) // 2 if wide else len(items)
        head = 50.0 if D._clean(data.get("right_title")).strip() else 16.0
        pitch = (low - head - 8) / rows
        if not _one(data.get("right_title") or "", D.T_H2, 366) or any(not _one(a, D.T_BODY, text_w) or 21.6 + _desc_h(b, text_w) > pitch - 0.5 for a, b in items):
            return None
    return "ok"


def _draw_steps(slide, data, top, bottom):
    L._marker(slide, "steps_evidence", D.MARGIN, top, D.CONTENT_W, bottom - top)
    y, steps = top * 72, _steps(data)
    n = len(steps)
    w = (W0 - 10.8 * (n - 1)) / n
    colors = L._step_colors(n)
    for i, st in enumerate(steps):
        x = X0 + i * (w + 10.8)
        _card(slide, x, y, w, D_STEP_H, fill=colors[i], name="단계 띠")
        tx = x + 53
        _icon(slide, x + 9, y + 21.4, 36, L._icon(data, i), i, white=True)
        detail = D._clean(st.get("detail")).strip()
        _text(slide, tx, y + (12.4 if detail else 26), w - (tx - x) - 3, 25.9, D._clean(st.get("name")).strip(), D.T_H2, name="단계 이름", bold=True, color=D.WHITE)
        _text(slide, tx, y + 41.4, w - (tx - x) - 1, 21.6, detail, D.T_SMALL, name="단계 설명", color=D.WHITE)
        if i < n - 1:
            _arrow(slide, x + w + 1.4, y + D_STEP_H / 2, 7.9, 13)
    ly, lh = y + D_STEP_H + D_GAP, bottom * 72 - y - D_STEP_H - D_GAP
    items, chart = _pairs(D._list(data, "right")), _chart(data)
    if chart is not None:
        cw = D_LEFT_W if items else W0
        _card(slide, X0, ly, cw, lh, name="그래프 카드")
        cy, title, caption = ly + 13, D._clean(data.get("left_title")).strip(), _caption(data)
        if title:
            _text(slide, 52, cy, cw - 43, 25.9, title, D.T_H2, name="그래프 제목", bold=True, color=D.INK)
            cy += 26.5
        if caption:
            _text(slide, 52, cy, cw - 43, 18, caption, D.T_SMALL, name="그래프 설명", color=D.MUTE)
            cy += 19
        _any_chart(slide, data, 44.8, cy, cw - 28.8, ly + lh - 8 - cy)
    if not items:
        return
    wide = chart is None
    rx, rw = (X0, W0) if wide else (D_RIGHT_X, D_RIGHT_W)
    _card(slide, rx, ly, rw, lh, name="기능 카드")
    title = D._clean(data.get("right_title")).strip()
    _text(slide, rx + 21.6, ly + 13, rw - 43, 25.9, title, D.T_H2, name="기능 제목", bold=True, color=D.INK)
    head = 50.0 if title else 16.0
    rows = (len(items) + 1) // 2 if wide else len(items)
    pitch = min(80.0 if rows == 2 else 60.0 if rows == 3 else 120.0 if rows == 1 else 46.0, (lh - head - 8) / rows)
    d = 38.9 if rows <= 3 else 32
    for i, (name, desc) in enumerate(items):
        col, row = (i % 2, i // 2) if wide else (0, i)
        ix = rx + 21.6 + col * 450
        iy = ly + head + row * pitch
        tx = ix + 54
        _icon(slide, ix + (38.9 - d) / 2, iy + (min(pitch, 52) - d) / 2 - 2, d, L._icon(data, n + i), i)
        _text(slide, tx, iy, 330, 21.6, name, D.T_BODY, name="기능 이름", bold=True, color=D.INK)
        _text(slide, tx, iy + 22, 330, _desc_h(desc, 330), desc, D.T_BODY, name="기능 설명", ls=L.DESC_LS)
        if row < rows - 1 and rows <= 3:
            _rule(slide, tx, iy + pitch - 8, tx + 312, iy + pitch - 8, D.HAIRLINE)


# ---------------------------------------------------------------- 표와 나누기

PLAN = {"chart_reasons": _plan_reasons, "split_causes": _plan_causes, "cause_method": _plan_methods, "steps_evidence": _plan_steps}
DRAW = {"chart_reasons": _draw_reasons, "split_causes": _draw_causes, "cause_method": _draw_methods, "steps_evidence": _draw_steps}
_NO_CHART = {"categories": [], "series": [], "unit": "", "note": "", "chart_type": ""}
_REST = {"sources": [], "needs_check": [], "checked": [], "key_message": "", "subtitle": ""}


def _split_rows(slide: dict) -> list[dict]:
    """줄이 6개 이상인 원인과 방법 짝: 같은 모양으로 나눠 그린다. 나눠도 들어가지 않으면 빈 목록 (표로 그린다)."""
    rows = D._list(slide, "rows")
    if len(rows) <= 5:
        return []
    count = -(-len(rows) // 5)
    size, more = divmod(len(rows), count)
    out, at = [], 0
    for i in range(count):
        end = at + size + (i < more)
        part = {**slide, "rows": rows[at:end], "icons": list(slide.get("icons") or [])[at:end]}
        if i:
            part.update(_REST, title=f"{slide.get('title') or ''} ({i + 1})".strip())
        out.append(part)
        at = end
    return out if all(L.fits(p) for p in out) else []


def split_off(slide: dict) -> list[dict]:
    """이 모양으로 그리지 못하는 장을 지금 있던 모양의 장들로 나눈다. 적힌 글과 숫자는 모두 남는다. 해당 없으면 빈 목록 (`cause_method` 는 보통 표가 된다)."""
    v = slide.get("variant")
    if v == "cause_method":
        return _split_rows(slide)
    if v not in ("chart_reasons", "split_causes", "steps_evidence"):
        return []
    out, extra = {**slide, "left_title": "", "right_title": ""}, []
    if v != "split_causes" and _chart(slide) is not None:
        extra.append({**{k: slide.get(k) for k in ("section", "chart_type", "categories", "series", "unit", "note")}, **_REST, "kind": "chart", "title": f"{slide.get('title') or ''} (2)".strip(),
                      "subtitle": slide.get("left_title") or "", "key_message": slide.get("key_message") or ""})
        out.update(_NO_CHART, key_message="")
    if v == "chart_reasons":
        facts = [_fact_text(k) for k in _facts(slide)]
        out.update(variant="icon_cards", kpis=[], bullets=[*D._list(slide, "bullets"), *(f"{a}: {b}" if b else a for a, b in facts)])
    elif v == "split_causes":
        sides = [f"{s['label']}: " + ", ".join(x for x in (s["group"], s["detail"]) if x) for s in _sides(slide)]
        bullets = D._list(slide, "bullets")
        remains = L.aligned(slide, "remains", len(bullets))
        out.update(variant="icon_cards", nodes=[], bullets=[*sides, *bullets], remains=[*[""] * len(sides), *remains] if any(remains) else [], icons=[*[""] * len(sides), *(slide.get("icons") or [])])
    else:
        items = D._list(slide, "right")
        out.update(variant="roadmap", right=[])
        if items:
            extra.insert(0, {**_REST, "kind": "bullets", "section": slide.get("section"), "title": slide.get("right_title") or f"{slide.get('title') or ''} (2)".strip(), "bullets": items})
    return [out, *extra]
