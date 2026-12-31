"""팀 업무 보고 파일 만들기: 내용 모델(`reports.report_content`) 하나에서 HTML · PPT(pptx) · 워드(docx) · MD 를 뽑는다.
확정된 보고에서만 부른다 (라우터가 확인). 파일은 `.part` 에 쓴 뒤 바꿔치기한다.
네 형식이 같은 순서를 쓴다 (2026-12-03 개편): 핵심 요약 → 1 계획 대비 실적 → 2 이번 기간에 있었던 일(영역별) → 3 이슈·요청 → 4 다음 계획 → 부록.
PPT 는 늘 4장(요약·계획 대비 실적·있었던 일·이슈와 다음 계획)이고 넘치는 줄은 "외 n건"으로 줄여 전체는 HTML·워드에 둔다."""
from __future__ import annotations

from pathlib import Path

from app.reports import TAG_LABELS

FORMATS = {
    "html": ("HTML", "어디서나 열리는 한 파일 (브라우저·메일·메신저, 인쇄하면 A4) — 기본 형식"),
    "pptx": ("PPT", "윗선 보고용 4장 (요약·계획 대비 실적·있었던 일·이슈와 다음 계획)"),
    "docx": ("워드 (docx)", "A4 문서, HTML 과 같은 구성"),
    "md": ("MD", "메신저·위키에 붙여 넣기용 글"),
}
MEDIA_TYPES = {
    "html": "text/html; charset=utf-8",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "md": "text/markdown; charset=utf-8",
}
SLIDE_HEADLINE = 5  # PPT 요약 장의 결론 줄
SLIDE_CHECK_ROWS = 8  # PPT 계획 대비 실적 표의 줄
SLIDE_AREAS, SLIDE_AREA_ROWS = 4, 4  # PPT 있었던 일 장: 영역 칸 수 · 칸마다 줄
SLIDE_ISSUES, SLIDE_PLAN_ROWS = 6, 9  # PPT 마지막 장: 이슈 카드 · 다음 계획 줄
SLIDE_CELL_CHARS = 60  # PPT 표 칸 글자 수

# 단위별 말: (이번, 지난, 다음)
WORDS = {"day": ("오늘", "지난 보고", "다음 평일"), "week": ("이번 주", "지난 주", "다음 주"), "month": ("이번 달", "지난 달", "다음 달")}


def _words(content: dict) -> tuple[str, str, str]:
    return WORDS.get(content.get("unit"), WORDS["week"])


def _cut(text: str, size: int) -> str:
    text = str(text or "")
    return text if len(text) <= size else text[:size - 1].rstrip() + "…"


def _did_text(r: dict) -> str:
    parts = list(r["did"]) + ([r["note"]] if r["note"] else []) + (["다음 계획으로 넘김"] if r["carried"] else [])
    return " / ".join(parts) or "–"


def _area_row(a: dict, row: tuple, tagging: bool) -> list[str]:
    day, main, sub, change, tag = row
    out = [day or "–", f"{main} — {sub}" if sub else main, change]
    return out + ([TAG_LABELS.get(tag, "")] if tagging and "구분" in a["head"] else [])


def _area_head(a: dict, tagging: bool) -> list[str]:
    return [h for h in a["head"] if h != "구분" or tagging]


def _check_title(c: dict) -> str:
    n = len(c["check_rows"])
    return f"{_words(c)[1]} 계획 대비 실적" + (f" (완료 {c['tally']['done']}/{n})" if n else "")


def _events_title(c: dict) -> str:
    tail = f" (모두 {c['event_total']}건" + (f" · 계획 {c['event_plan']} · 계획 외 {c['event_extra']}" if c["tagging"] else "") + ")"
    return f"{_words(c)[0]}에 있었던 일" + tail


def _plan_title(c: dict) -> str:
    return f"{_words(c)[2]} 계획 ({c['next_period']})"


# ---- HTML ----

def _html(c: dict) -> str:
    from jinja2 import Environment, FileSystemLoader, select_autoescape

    env = Environment(loader=FileSystemLoader(str(Path(__file__).parent / "templates")), autoescape=select_autoescape(["html"]),
                      trim_blocks=True, lstrip_blocks=True)
    return env.get_template("reports/_export.html").render(c=c, w=_words(c), tags=TAG_LABELS)


# ---- MD ----

def _cell(value) -> str:
    return str(value).replace("|", "\\|").replace("\r", " ").replace("\n", " ").strip()


def _md_table(head: list[str], rows: list) -> list[str]:
    if not rows:
        return []
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(_cell(v) for v in row) + " |" for row in rows]
    return out + [""]


def _md_plain(text: str) -> str:
    """웹에서 온 글을 MD 에 한 줄로 넣을 때: 링크 문법과 HTML 태그로 읽히지 않게 대괄호와 꺾쇠를 다른 글자로 바꾼다."""
    return _cell(text).translate(str.maketrans("[]<>", "()〈〉"))


def _md(c: dict) -> str:
    notes = c["notes"]
    made = "솔박스 기록 기준" + (f", {c['confirmed_at']} 확정" if c["confirmed_at"] else "")
    out = [f"# {c['title']}", "", f"- 기간: {c['period']}", f"- 다음 기간: {c['next_period']}",
           f"- 작성: {c['author']} ({made})" if c["author"] else f"- 작성: {made}", ""]
    out += ["## 핵심 요약", ""] + [f"- {s}" for s in c["headline"]] + [""]
    if t := c.get("trend"):
        out += [f"**{t['label']}**: {_md_plain(t['text'])} (출처: [{_md_plain(t['source'])}](<{t['url'].replace('<', '%3C').replace('>', '%3E')}>), {t['day']} 조사)", ""]
    out += _md_table([t[0] for t in c["top"]], [[f"{v} ({d})" if d else v for _, v, d, _ in c["top"]]])
    if c["others"]:
        out += [f"그 밖의 숫자: {c['others']}", ""]

    out += [f"## 1. {_check_title(c)}", ""] + [x for ln in notes["check"] for x in (ln, "")]
    out += _md_table(["계획", "담당", "결과", "실제로 한 일"], [(r["task"], r["owner"] or "–", r["result_label"], _did_text(r)) for r in c["check_rows"]])

    out += [f"## 2. {_events_title(c)}", ""]
    if not c["areas"]:
        out += ["이 기간에 남은 기록이 없습니다.", ""]
    for a in c["areas"]:
        out += [f"### {a['title']} ({a['summary']})", ""] + [x for ln in c["area_notes"].get(a["key"]) or [] for x in (ln, "")]
        out += _md_table(_area_head(a, c["tagging"]), [_area_row(a, r, c["tagging"]) for r in a["rows"]])
        if a["more"]:
            out += [f"외 {a['more']}건", ""]
    if c["areas"] and c["quiet"]:
        out += [f"변화 없음: {', '.join(c['quiet'])}", ""]

    out += ["## 3. 이슈·요청", ""] + [x for ln in notes["issues"] for x in (ln, "")]
    out += [f"- **{t}**: {b}" if b else f"- **{t}**" for _, t, b in c["issue_cards"]] + ([""] if c["issue_cards"] else [])

    out += [f"## 4. {_plan_title(c)}", ""] + [x for ln in notes["plan"] for x in (ln, "")]
    out += ([f"**방향**: {c['direction']}", ""] if c["direction"] else []) + _md_table(["할 일", "담당", "기한", "비고"], c["plan"])

    if c["appendix"]:
        out += ["## 부록. 활동 기록 전체", ""] + _md_table(["날짜", "종류", "활동", "정리", "고객"], c["appendix"])
        if c["appendix_more"]:
            out += [f"외 {c['appendix_more']}건은 솔박스 활동 기록에서 볼 수 있습니다.", ""]
    if c.get("legacy_undated"):
        out += [f"> 기능 도입 전 기록 {c['legacy_undated']}건은 완료·단계 변경 날짜를 몰라 숫자에서 빠졌습니다.", ""]
    return "\n".join(out).rstrip("\n") + "\n"


# ---- DOCX ----

NAVY, SOFT_GRAY, HEAD_FILL, GREEN, AMBER, RED, MUTED = "1F3A8A", "F1F5F9", "E8EDF8", "15803D", "B45309", "B3261E", "64748B"
DOC_FONT = "맑은 고딕"
DOC_WIDTHS = {"check": [5, 1.8, 1.6, 8.6], "area4": [1.5, 9, 4, 2.5], "area3": [1.6, 10.4, 5], "plan": [9, 2.2, 2, 3.8],
              "appendix": [1.5, 1.8, 4.2, 7, 2.5]}
RESULT_COLORS = {"완료": GREEN, "진행 중": AMBER, "미착수": RED, "계획": NAVY}


def _rgb(hexcolor: str):
    from docx.shared import RGBColor

    return RGBColor.from_string(hexcolor)


def _set_font(run, size: float | None = None, bold: bool | None = None, color: str | None = None) -> None:
    from docx.oxml.ns import qn

    run.font.name = DOC_FONT
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), DOC_FONT)
    if size:
        from docx.shared import Pt

        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if color:
        run.font.color.rgb = _rgb(color)


def _shade(cell, fill: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    cell._tc.get_or_add_tcPr().append(shd)


def _docx(c: dict, path: Path) -> None:
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    notes = c["notes"]
    doc = Document()
    sec = doc.sections[0]
    sec.page_width, sec.page_height = Cm(21), Cm(29.7)
    sec.left_margin = sec.right_margin = Cm(2)
    sec.top_margin = sec.bottom_margin = Cm(1.8)
    for name in ("Normal", "Heading 2", "Heading 3"):
        st = doc.styles[name]
        st.font.name = DOC_FONT
        st.element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), DOC_FONT)
        for attr in ("w:ascii", "w:hAnsi"):
            st.element.rPr.rFonts.set(qn(attr), DOC_FONT)
    doc.styles["Normal"].font.size = Pt(10)

    def heading(text: str, level: int = 2) -> None:
        p = doc.add_paragraph(style=f"Heading {level}")
        _set_font(p.add_run(text), 12.5 if level == 2 else 11, True, NAVY if level == 2 else None)
        p.paragraph_format.space_before, p.paragraph_format.space_after = Pt(10 if level == 2 else 6), Pt(4)
        p.paragraph_format.keep_with_next = True

    def line(text: str, size: float = 10, color: str | None = None, prefix: str = "") -> None:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(2)
        _set_font(p.add_run(prefix + text), size, color=color)

    def note(lines: list[str]) -> None:
        for ln in lines:
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.left_indent = Cm(0.3)
            _set_font(p.add_run("○ " + ln), 10)

    def table(head: list[str], rows: list, widths: list[float] | None = None) -> None:
        if not rows:
            return
        t = doc.add_table(rows=1, cols=len(head))
        t.style = "Table Grid"
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        flag = OxmlElement("w:tblHeader")  # 쪽이 넘어가면 머리글 줄을 되풀이한다
        flag.set(qn("w:val"), "true")
        t.rows[0]._tr.get_or_add_trPr().append(flag)
        for i, h in enumerate(head):
            cell = t.rows[0].cells[i]
            cell.text = ""
            _set_font(cell.paragraphs[0].add_run(h), 9.5, True)
            _shade(cell, HEAD_FILL)
        for row in rows:
            cells = t.add_row().cells
            for i, v in enumerate(row):
                cells[i].text = ""
                _set_font(cells[i].paragraphs[0].add_run(str(v)), 9.5, color=RESULT_COLORS.get(str(v)))
        if widths:
            t.autofit = False
            for i, w in enumerate(widths):
                t.columns[i].width = Cm(w)
                for r in t.rows:
                    r.cells[i].width = Cm(w)
        doc.add_paragraph().paragraph_format.space_after = Pt(0)

    p = doc.add_paragraph()
    _set_font(p.add_run(c["title"]), 20, True)
    line(c["period"] + (f" · 작성 {c['author']}" if c["author"] else "") + (f" · {c['confirmed_at']} 확정" if c["confirmed_at"] else ""), color=MUTED)

    box = doc.add_table(rows=1, cols=1)  # 핵심 요약 상자
    box.style = "Table Grid"
    cell = box.rows[0].cells[0]
    _shade(cell, SOFT_GRAY)
    cell.text = ""
    _set_font(cell.paragraphs[0].add_run("핵심 요약"), 10, True)
    for s in c["headline"]:
        _set_font(cell.add_paragraph().add_run("• " + s), 10)
    doc.add_paragraph()
    if t := c.get("trend"):
        line(f"{t['label']}: {t['text']} (출처: {t['source']} {t['url']}, {t['day']} 조사)", 9.5)
    table([t[0] for t in c["top"]], [[f"{v} ({d})" if d else v for _, v, d, _ in c["top"]]], [4.25] * 4)
    if c["others"]:
        line("그 밖의 숫자: " + c["others"], 9.5, MUTED)

    heading("1. " + _check_title(c))
    note(notes["check"])
    table(["계획", "담당", "결과", "실제로 한 일"], [(r["task"], r["owner"] or "–", r["result_label"], _did_text(r)) for r in c["check_rows"]], DOC_WIDTHS["check"])

    heading("2. " + _events_title(c))
    if not c["areas"]:
        line("이 기간에 남은 기록이 없습니다.", color=MUTED)
    for a in c["areas"]:
        heading(f"{a['title']} — {a['summary']}", 3)
        note(c["area_notes"].get(a["key"]) or [])
        head = _area_head(a, c["tagging"])
        table(head, [_area_row(a, r, c["tagging"]) for r in a["rows"]], DOC_WIDTHS["area4" if len(head) == 4 else "area3"])
        if a["more"]:
            line(f"외 {a['more']}건" + ("은 부록에 있습니다." if a["key"] == "contact" else "은 솔박스에서 볼 수 있습니다."), 9, MUTED)
    if c["areas"] and c["quiet"]:
        line("변화 없음: " + ", ".join(c["quiet"]), 9.5, MUTED)

    heading("3. 이슈·요청")
    note(notes["issues"])
    for tone, title, body in c["issue_cards"]:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(2)
        _set_font(p.add_run("■ " + title), 10, True, {"bad": RED, "warn": AMBER}.get(tone, NAVY))
        if body:
            _set_font(p.add_run("  " + body), 10)

    heading("4. " + _plan_title(c))
    note(notes["plan"])
    if c["direction"]:
        p = doc.add_paragraph()
        _set_font(p.add_run("방향  "), 10, True)
        _set_font(p.add_run(c["direction"]), 10)
    table(["할 일", "담당", "기한", "비고"], c["plan"], DOC_WIDTHS["plan"])

    if c["appendix"]:
        heading("부록. 활동 기록 전체")
        table(["날짜", "종류", "활동", "정리", "고객"], c["appendix"], DOC_WIDTHS["appendix"])
        if c["appendix_more"]:
            line(f"외 {c['appendix_more']}건은 솔박스 활동 기록에서 볼 수 있습니다.", 9, MUTED)
    if c.get("legacy_undated"):
        line(f"기능 도입 전 기록 {c['legacy_undated']}건은 완료·단계 변경 날짜를 몰라 숫자에서 빠졌습니다.", 9, MUTED)
    doc.save(str(path))


# ---- PPTX ----

def _pptx(c: dict, path: Path) -> None:
    from pptx.dml.color import RGBColor as P
    from pptx.enum.shapes import MSO_SHAPE
    from pptx.enum.text import PP_ALIGN
    from pptx.util import Inches, Pt

    from app.pptx_template import blank_presentation

    this, last, nxt = _words(c)
    prs = blank_presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    W = prs.slide_width
    blank = prs.slide_layouts[6]
    navy, ink, muted, soft, line = P(0x1F, 0x3A, 0x8A), P(0x1E, 0x29, 0x3B), P(0x64, 0x74, 0x8B), P(0xEE, 0xF2, 0xFA), P(0xD5, 0xDC, 0xE8)
    white, amber, green, red, violet = P(0xFF, 0xFF, 0xFF), P(0xB4, 0x53, 0x09), P(0x15, 0x80, 0x3D), P(0xB3, 0x26, 0x1E), P(0x5B, 0x3F, 0xC4)
    gray = P(0x8A, 0x93, 0xA6)
    tones = {"ok": green, "bad": red, "warn": amber, "ask": navy}
    counter = {"n": 0}

    def text(sl, x, y, w, h, s, size=16, bold=False, color=ink, align=None, gap=6):
        tb = sl.shapes.add_textbox(x, y, w, h)
        tf = tb.text_frame
        tf.word_wrap = True
        for i, ln in enumerate(s if isinstance(s, list) else [s]):
            par = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            parts = ln if isinstance(ln, tuple) else ((ln, bold, color),)
            for piece, b, col in parts:
                run = par.add_run()
                run.text = piece
                run.font.size, run.font.bold, run.font.name = Pt(size), b, DOC_FONT
                run.font.color.rgb = col
            par.space_after = Pt(gap)
            if align:
                par.alignment = align
        return tb

    def rect(sl, shape, x, y, w, h, fill, outline=None):
        r = sl.shapes.add_shape(shape, x, y, w, h)
        r.fill.solid()
        r.fill.fore_color.rgb = fill
        if outline is None:
            r.line.fill.background()
        else:
            r.line.color.rgb = outline
        return r

    def frame(title: str):
        counter["n"] += 1
        sl = prs.slides.add_slide(blank)
        rect(sl, MSO_SHAPE.RECTANGLE, 0, 0, W, Inches(0.12), navy)
        text(sl, Inches(0.6), Inches(0.35), Inches(12), Inches(0.7), title, 26, True)
        text(sl, Inches(0.6), Inches(6.95), Inches(10), Inches(0.4), f"{c['title']} · {c['period']}", 10, color=muted)
        text(sl, Inches(12.2), Inches(6.95), Inches(0.7), Inches(0.4), str(counter["n"]), 10, color=muted, align=PP_ALIGN.RIGHT)
        return sl

    def ptable(sl, head, rows, x, y, widths, size=12, colors=None):
        shp = sl.shapes.add_table(len(rows) + 1, len(head), x, y, Inches(sum(widths)), Inches(0.38) * (len(rows) + 1))
        t = shp.table
        for i, w in enumerate(widths):
            t.columns[i].width = Inches(w)
        for ri, row in enumerate([head] + list(rows)):
            for ci, v in enumerate(row):
                cell = t.cell(ri, ci)
                cell.text = str(v) or " "
                cell.margin_top = cell.margin_bottom = Inches(0.04)
                run = cell.text_frame.paragraphs[0].runs[0]
                run.font.size, run.font.name, run.font.bold = Pt(size), DOC_FONT, ri == 0
                run.font.color.rgb = white if ri == 0 else (colors or {}).get(str(v), ink)
                cell.fill.solid()
                cell.fill.fore_color.rgb = navy if ri == 0 else (soft if ri % 2 == 0 else white)

    def progress(sl, x, y, w):
        """계획 점검 결과 막대 (완료·진행 중·미착수·취소·점검 안 함)."""
        total = len(c["check_rows"])
        if not total:
            return
        left = x
        for code, fill in (("done", green), ("doing", amber), ("todo", red), ("dropped", gray), ("", line)):
            cnt = c["tally"].get(code, 0)
            if cnt:
                part = int(w * cnt / total)
                rect(sl, MSO_SHAPE.RECTANGLE, left, y, part, Inches(0.16), fill)
                left += part

    results = {"완료": green, "진행 중": amber, "미착수": red, "계획": navy, "계획 외": violet}

    # 1 요약 (표지 없이 제목 띠 + 결론 + 숫자 4개 + 계획 달성 막대)
    sl = frame(f"{c['title']} — {this} 요약")
    text(sl, Inches(0.6), Inches(1.0), Inches(12), Inches(0.4), c["period"] + (f" · 작성 {c['author']}" if c["author"] else ""), 13, color=muted)
    head = c["headline"][:SLIDE_HEADLINE] + ([f"외 {len(c['headline']) - SLIDE_HEADLINE}건은 HTML·워드 보고서에 있습니다."] if len(c["headline"]) > SLIDE_HEADLINE else [])
    box_h = min(2.3, 0.35 + 0.42 * len(head))  # 결론 줄 수만큼 (최대 6줄)
    box = rect(sl, MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.6), Inches(1.45), Inches(12.1), Inches(box_h), soft)
    box.adjustments[0] = 0.06
    text(sl, Inches(0.85), Inches(1.58), Inches(11.6), Inches(box_h - 0.15), ["■ " + _cut(s, 90) for s in head], 15, gap=4)
    y0 = 1.45 + box_h + 0.3
    for i, (label, value, sub, tone) in enumerate(c["top"]):
        x = Inches(0.6 + i * 3.05)
        card = rect(sl, MSO_SHAPE.ROUNDED_RECTANGLE, x, Inches(y0), Inches(2.9), Inches(1.75), white, line)
        card.adjustments[0] = 0.08
        text(sl, x + Inches(0.2), Inches(y0 + 0.1), Inches(2.6), Inches(0.8), value, 36, True, tones.get(tone, navy))
        text(sl, x + Inches(0.2), Inches(y0 + 0.9), Inches(2.6), Inches(0.4), label, 14, True, ink)
        text(sl, x + Inches(0.2), Inches(y0 + 1.25), Inches(2.6), Inches(0.4), sub, 11, color=muted)
    y1 = y0 + 2.05
    if c["check_rows"]:
        text(sl, Inches(0.6), Inches(y1), Inches(4), Inches(0.35), f"{last} 계획 달성 {c['tally']['done']}/{len(c['check_rows'])}", 12, True, ink)
        progress(sl, Inches(3.1), Inches(y1 + 0.1), Inches(9.6))
    if c["others"]:
        text(sl, Inches(0.6), Inches(y1 + 0.45), Inches(12), Inches(0.4), "그 밖의 숫자: " + c["others"], 11, color=muted)
    if t := c.get("trend"):
        text(sl, Inches(0.6), Inches(y1 + (0.71 if c["others"] else 0.45)), Inches(12), Inches(0.3), f"{t['label']}: {_cut(t['text'], 70)} (출처: {_cut(t['source'], 40)}, {t['day']} 조사)", 11, color=muted)

    # 2 계획 대비 실적
    sl = frame(_check_title(c))
    rows = c["check_rows"]
    if rows:
        progress(sl, Inches(0.6), Inches(1.15), Inches(12.1))
        lead = " ".join(c["notes"]["check"])
        text(sl, Inches(0.6), Inches(1.35), Inches(12), Inches(0.5), _cut(lead, 120), 12, color=muted)
        shown = rows[:SLIDE_CHECK_ROWS]
        ptable(sl, ["계획", "담당", "결과", "실제로 한 일"],
               [(_cut(r["task"], 40), r["owner"] or "–", r["result_label"], _cut(_did_text(r), 80)) for r in shown],
               Inches(0.6), Inches(1.9), [4.0, 1.3, 1.2, 5.6], colors=results)
        if len(rows) > SLIDE_CHECK_ROWS:
            text(sl, Inches(0.6), Inches(6.5), Inches(12), Inches(0.4), f"외 {len(rows) - SLIDE_CHECK_ROWS}건은 HTML·워드 보고서에 있습니다.", 11, color=muted)
    else:
        text(sl, Inches(0.6), Inches(1.6), Inches(12), Inches(0.6), f"점검할 {last} 계획이 없습니다.", 18, color=muted)

    # 3 있었던 일 (영역 네 칸)
    sl = frame(_events_title(c))
    areas = c["areas"][:SLIDE_AREAS]
    for i, a in enumerate(areas):
        x, y = Inches(0.6 + (i % 2) * 6.15), Inches(1.15 + (i // 2) * 2.75)
        rect(sl, MSO_SHAPE.RECTANGLE, x, y, Inches(5.95), Inches(2.6), white, line)
        rect(sl, MSO_SHAPE.RECTANGLE, x, y, Inches(5.95), Inches(0.42), soft)
        text(sl, x + Inches(0.12), y + Inches(0.04), Inches(5.7), Inches(0.4), ((a["title"], True, ink), ("   " + _cut(a["summary"], 56 - len(a["title"]) * 2), False, muted)), 12.5)
        lines = []
        for day, main, sub, change, tag in a["rows"][:SLIDE_AREA_ROWS]:
            parts = [(f"{day or '–'}  ", False, muted), (_cut(main, 34), True, ink), (f"  {_cut(change, 18)}" if change else "", False, muted)]
            if c["tagging"] and tag:
                parts.append((f"  [{TAG_LABELS[tag]}]", True, navy if tag == "plan" else violet))
            lines.append(tuple(parts))
        rest = a["total"] - min(a["total"], SLIDE_AREA_ROWS)
        if rest:
            lines.append(((f"외 {rest}건", False, muted),))
        text(sl, x + Inches(0.12), y + Inches(0.5), Inches(5.7), Inches(2.05), lines, 12, gap=3)
    tail = [f"{a['title']} {a['summary']}" for a in c["areas"][SLIDE_AREAS:]] + ([f"변화 없음: {', '.join(c['quiet'])}"] if c["quiet"] else [])
    if not c["areas"]:
        text(sl, Inches(0.6), Inches(1.6), Inches(12), Inches(0.6), "이 기간에 남은 기록이 없습니다.", 18, color=muted)
    elif tail:
        text(sl, Inches(0.6), Inches(6.6), Inches(12), Inches(0.35), _cut(" · ".join(tail), 150), 11, color=muted)

    # 4 이슈·요청 + 다음 계획
    sl = frame(f"이슈 · {nxt} 계획")
    text(sl, Inches(0.6), Inches(1.1), Inches(5.6), Inches(0.4), "이슈 · 요청", 16, True, navy)
    cards = c["issue_cards"][:SLIDE_ISSUES]
    for i, (tone, title, body) in enumerate(cards):
        y = Inches(1.6 + i * 0.85)
        rect(sl, MSO_SHAPE.RECTANGLE, Inches(0.6), y, Inches(0.06), Inches(0.72), tones.get(tone, muted))
        text(sl, Inches(0.78), y - Inches(0.02), Inches(5.3), Inches(0.8), [((_cut(title, 40), True, ink),), ((_cut(body, 60), False, muted),)], 12, gap=1)
    if len(c["issue_cards"]) > SLIDE_ISSUES:
        text(sl, Inches(0.6), Inches(6.55), Inches(5.6), Inches(0.35), f"외 {len(c['issue_cards']) - SLIDE_ISSUES}건", 11, color=muted)
    if not cards:
        text(sl, Inches(0.6), Inches(1.6), Inches(5.6), Inches(0.6), "기한 지난 후속 조치와 열린 이슈가 없습니다.", 14, color=muted)
    text(sl, Inches(6.75), Inches(1.1), Inches(6), Inches(0.4), _plan_title(c), 16, True, navy)
    top = Inches(1.6)
    if c["direction"]:
        text(sl, Inches(6.75), top, Inches(6), Inches(0.5), ((("방향  ", True, navy), (_cut(c["direction"], 60), True, ink))), 13)
        top = Inches(2.1)
    plan = c["plan"][:SLIDE_PLAN_ROWS]
    if plan:
        ptable(sl, ["할 일", "담당", "기한"], [(_cut(t, 34) + (" (넘어옴)" if mark else ""), o or "–", d or "–") for t, o, d, mark in plan],
               Inches(6.75), top, [3.9, 1.2, 0.95], size=11.5)
        if len(c["plan"]) > SLIDE_PLAN_ROWS:
            text(sl, Inches(6.75), Inches(6.55), Inches(6), Inches(0.35), f"외 {len(c['plan']) - SLIDE_PLAN_ROWS}건", 11, color=muted)
    else:
        text(sl, Inches(6.75), top, Inches(6), Inches(0.6), "다음 계획 항목이 없습니다.", 14, color=muted)

    prs.save(str(path))


# ---- 공통 ----

def write(content: dict, fmt: str, out_dir: Path, stem: str) -> Path:
    """`fmt`(html / pptx / docx / md) 파일을 `out_dir/<stem>.<fmt>` 로 쓴다 (.part 에 쓴 뒤 바꿔치기). 형식이 목록 밖이면 ValueError."""
    if fmt not in FORMATS:
        raise ValueError(f"알 수 없는 파일 형식: {fmt}")
    from app.deck import replace_retry

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    final = out_dir / f"{stem}.{fmt}"
    part = out_dir / f"{stem}.{fmt}.part"
    try:
        if fmt == "md":
            part.write_text(_md(content), encoding="utf-8")
        elif fmt == "html":
            part.write_text(_html(content), encoding="utf-8")
        elif fmt == "docx":
            _docx(content, part)
        else:
            _pptx(content, part)
        replace_retry(part, final)
    finally:
        part.unlink(missing_ok=True)
    return final


def listing(folder: Path, file_names: dict) -> list[dict]:
    """화면에 보일, 만들어 둔 파일: [{fmt, name, built_at(파일 수정 시각)}] (목록 순서, 파일이 없으면 뺀다)."""
    from datetime import datetime

    out = []
    for fmt in FORMATS:
        name = (file_names or {}).get(fmt)
        path = folder / name if name else None
        if path is not None and path.is_file():
            out.append({"fmt": fmt, "name": name, "built_at": datetime.fromtimestamp(path.stat().st_mtime)})
    return out
