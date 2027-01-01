"""제안서 PPT 품질 검사 (베타 AF). `deck.build_deck` 이 파일을 쓰기 직전에 부른다.

paperlogy-ppt 의 검사 규칙(GATES.md 의 ppt_lint · brandlogy_lint) 가운데, 구성안으로 python-pptx 가 만든 덱에 적용되는 것만 옮겼다.
**만들기를 막지 않는다**: 결과(목록)만 돌려주고, 화면이 제안서 상자에 "품질 검사: 경고 N건" 으로 보인다.
원래 규칙에서 ERROR 인 것은 `level="error"`, WARN 인 것은 `"warn"` 이다. 각 항목의 `gate` 는 GATES.md 의 번호·이름이다.

옮기지 않은 것: 빌드 스크립트(build.js)를 읽는 검사(#4·#5·#6·#16·#22 …), 삽입 그림 검사(#18·#23 …: 구성안에 그림이 없다),
카드 안 여백 실측 4형제(#19·#24·#26·#27: 카드와 글을 한 덩어리로 가운데 놓으므로 좌표로는 재지 않는다).

베타 AG: 그래프 검사(#8 차트 수치 미표기, #5b-3 차트 굵기, 차트 글꼴·색, CHART_CLEAN 의 눈금·눈금선, 도넛 5조각)와 "시각 자료 비율"(본문 장의 절반 이상이 도식·표·그래프·핵심 수치 장인지, #17 시각화 0 의 뜻)을 더했다.
대제목 검사(#11)는 뒤집혔다: 사용자 결정(2026-11-24)으로 장 제목은 마침표로 끝내지 않는다.
"""

from __future__ import annotations

import re

from pptx.util import Inches

from app import deck, ontology

_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_C = "http://schemas.openxmlformats.org/drawingml/2006/chart"
_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
_NS = {"a": _A, "p": _P}
_EMU = 914400

MAX_FINDINGS = 60        # 저장·표시하는 항목 수 한도
HEADLINE_MAX_CHARS = 30  # 대제목은 30자 안쪽 (DESIGN-SYSTEM §3)

# 승인 팔레트 (GATES §7, 제안서 스킬 2 개정 2026-12-02: 본문 P1 미스트 슬레이트 + 표지 남색 글자색)
PALETTE_BRAND = {"5A7690", "52708A", "3B536C", "4A6580", "2E4359", "6FA3B3", "7F98AD", "5E7B94", "9DB2C3", "AFC2D1", "D6E1EA", "D9E4ED", "EAF0F5", "9FCBD8", "5A7088"}
PALETTE_NEUTRAL = {
    "FFFFFF", "000000", "1E2B38", "34404D", "66717D", "8A949E", "EEF3F6", "D6DDE3", "EBEFF2", "B9C3CC", "F6F8FA",
    "0B1626", "B8C4D0", "9AA8B6", "3A4A5C", "142438", "2A3E55", "EEF0F2",
}
PALETTE = PALETTE_BRAND | PALETTE_NEUTRAL
ACCENT_HEX = "6FA3B3"
# 폐기 색 (GATES §7-4: #6b-2 코랄·차콜·웜그레이, #8b 옛 블루, 제안서 스킬 2 의 옛 파란 팔레트·오렌지, 옛 회사 회색·빨강 팔레트)
PALETTE_RETIRED = {
    "D97757", "292524", "6B6862", "F4F2EE", "8A8378", "DAD6CE", "E7E2DE", "F4EEE8", "D9A38D", "A8A29E", "8B857D", "C8BEB4",
    "4F6EF1", "0014D3", "7E94F5", "A8B7F8", "DDE3FB", "F8F9FF", "1C6DD0", "0B2E4F", "5B9BD5", "A9C9E8", "DBE9F6", "F1F6FB",
    "002FA7", "001C64", "4D6DC1", "99ACDB", "D9E0F2", "EAEEF8", "FF7A00",
    "2B2B2D", "1D1D1F", "C00000", "706F6F", "A7A6A6", "D9D9DA", "EEEEEF", "4F4F52",
}
FACES = {deck.FONT, deck.FONT_B}

_DASH = re.compile("[—–]")
_CIRCLED = re.compile("[①-⑳⓪❶-❿㉑-㉟]")
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️‍]")
_EMOJI_OK = {"\U0001F4C1", "\U0001F4AC"}  # 폴더·말풍선만 기능 아이콘으로 예외 (#3)
_QUOTES = re.compile("[「」『』]")
# brandlogy_lint ERROR (GATES §5-1)
_COPY_ERRORS = (
    ("솔직히 류", re.compile("솔직(?:히|하게|한|함)"), "'솔직히' 같은 말은 빼고 할 말부터 써요"),
    ("강조 도입부", re.compile("(?:정직|정확)(?:하게|히)\\s*(?:말|짚|얘기|보면)"), "'정확히 말하면' 같은 말은 빼고 할 말부터 써요"),
    ("군더더기 부사", re.compile("근본적으로|기본적으로"), "'근본적으로', '기본적으로'는 지워요"),
    ("이중피동", re.compile("되어지|되어진|되어질|되어집|되어졌|되여지"), "'되어지다'는 '되다'로 써요"),
    ("일본어투", re.compile("에 다름 아니|지 않으면 안 (?:되|된|됩|됐)"), "번역한 말처럼 들려요. '~해야 합니다'처럼 써요"),
    ("관용 번역체", re.compile("아무리 강조해도 지나치"), "번역한 말처럼 들려요. 왜 중요한지를 바로 써요"),
    ("갈림길", re.compile("갈림길"), "'갈림길' 대신 무엇을 고르는지 써요"),
)
# brandlogy_lint WARN (GATES §5-2). 덱 전체 글을 한 덩어리로 본다
_CONTRAST = re.compile("지 않습니다|이 아닙니다|가 아닙니다|지 않아요|는 게 아니라|것이 아니라|이 아니라|가 아니라")
_FILLER = re.compile("사실은|사실 |어떻게 보면|말하자면|다시 말해|결국 말이죠")
_ELLIPSIS = re.compile("…|\\.\\.\\.")


def _finding(level: str, gate: str, slide: int | None, text: str) -> dict:
    return {"level": level, "gate": gate, "slide": slide, "text": text}


def _quote(text: str, limit: int = 24) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _is_blue(hex6: str) -> bool:
    """파란 계열 판정 (GATES §7-3): B > R+16 이고 B > G+8."""
    r, g, b = int(hex6[0:2], 16), int(hex6[2:4], 16), int(hex6[4:6], 16)
    return b > r + 16 and b > g + 8


class _Shape:
    """도형 하나의 좌표(인치)와 글. 그룹은 쓰지 않으므로 맨 위 도형만 본다."""

    def __init__(self, el):
        self.el = el
        self.tag = el.tag.split("}")[1]
        c = el.find(".//p:cNvPr", _NS)
        self.name = c.get("name", "") if c is not None else ""
        self.id = c.get("id", "") if c is not None else ""
        off = el.find(".//a:off", _NS) if self.tag != "graphicFrame" else el.find("p:xfrm/a:off", _NS)
        ext = el.find(".//a:ext", _NS) if self.tag != "graphicFrame" else el.find("p:xfrm/a:ext", _NS)
        self.x = int(off.get("x")) / _EMU if off is not None else 0.0
        self.y = int(off.get("y")) / _EMU if off is not None else 0.0
        self.w = int(ext.get("cx")) / _EMU if ext is not None else 0.0
        self.h = int(ext.get("cy")) / _EMU if ext is not None else 0.0
        if self.tag == "graphicFrame":  # 표는 행 높이의 합이 실제 높이다
            rows = el.findall(".//a:tr", _NS)
            if rows:
                self.h = sum(int(r.get("h", "0")) for r in rows) / _EMU
        self.body = el.find("p:txBody", _NS)
        self.text = "".join(t.text or "" for t in self.body.iter(f"{{{_A}}}t")) if self.body is not None else ""
        self.is_field = self.body is not None and self.body.find(".//a:fld", _NS) is not None
        self.geom = (el.find(".//a:prstGeom", _NS).get("prst") if el.find(".//a:prstGeom", _NS) is not None else "")
        self.is_textbox = el.find("p:nvSpPr/p:cNvSpPr[@txBox='1']", _NS) is not None

    @property
    def right(self) -> float:
        return self.x + self.w

    @property
    def bottom(self) -> float:
        return self.y + self.h


def _text_need(shape: _Shape) -> float:
    """글상자 안 글의 높이 어림(인치): 문단마다 가장 큰 글자 크기와 줄 간격으로 줄 수를 센다 (#28-W 의 잉크 높이 어림)."""
    body_pr = shape.body.find("a:bodyPr", _NS)
    inset_x = sum(int(body_pr.get(k, "91440")) for k in ("lIns", "rIns")) / _EMU if body_pr is not None else 0.2
    inset_y = sum(int(body_pr.get(k, "45720")) for k in ("tIns", "bIns")) / _EMU if body_pr is not None else 0.1
    fit = body_pr.find("a:normAutofit", _NS) if body_pr is not None else None
    scale = int(fit.get("fontScale", "100000")) / 100000 if fit is not None else 1.0
    wrap = body_pr is None or body_pr.get("wrap") != "none"
    total = 0.0
    for p in shape.body.findall("a:p", _NS):
        sizes = [int(r.get("sz")) / 100 for r in p.iter(f"{{{_A}}}rPr") if r.get("sz")]
        if not sizes:
            continue
        pt = max(sizes) * scale
        ppr = p.find("a:pPr", _NS)
        indent = int(ppr.get("marL", "0")) / _EMU if ppr is not None else 0.0
        pct = p.find("a:pPr/a:lnSpc/a:spcPct", _NS)
        ls = int(pct.get("val")) / 100000 if pct is not None else 1.0
        after = p.find("a:pPr/a:spcAft/a:spcPts", _NS)
        before = p.find("a:pPr/a:spcBef/a:spcPts", _NS)
        text = "".join((n.text or "") if n.tag.endswith("}t") else "\n" for n in p.iter() if n.tag.endswith("}t") or n.tag.endswith("}br"))
        lines = deck._est_lines(text, pt, shape.w - inset_x - indent) if wrap else 1 + text.count("\n")
        if len(set(sizes)) > 1:  # 큰 숫자 + 작은 단위처럼 크기가 섞인 한 줄: 글자마다 제 크기로 폭을 잰다
            width = sum(deck.value_em("".join(t.text or "" for t in r.iter(f"{{{_A}}}t"))) * int(r.find("a:rPr", _NS).get("sz")) / 100 for r in p.findall("a:r", _NS)
                        if r.find("a:rPr", _NS) is not None and r.find("a:rPr", _NS).get("sz")) * scale / 72
            lines = min(lines, max(1, -int(-width // max(shape.w - inset_x - indent, 0.3))))
        # 실제 줄 높이는 글꼴 기본(약 1.1em)에 가깝다: 넉넉한 어림(1.25)이 아니라 1.1 로 재서, 넘친 것이 분명할 때만 알린다
        total += lines * pt * 1.1 * ls / 72
        total += sum(int(x.get("val")) / 100 / 72 * scale for x in (after, before) if x is not None)
    return total + inset_y


def _check_copy(slide_no: int | None, text: str, out: list[dict]):
    """글자 규칙: 줄표·원형숫자·이모지 (#1 #2 #3), 한글 낫표(DESIGN-SYSTEM §3), brandlogy_lint ERROR."""
    if not text.strip():
        return
    if _DASH.search(text):
        out.append(_finding("error", "#1 줄표", slide_no, f"긴 줄(— –)이 있어요. 쉼표나 물결(~)로 바꿔요: “{_quote(text)}”"))
    if _CIRCLED.search(text):
        out.append(_finding("error", "#2 원형숫자", slide_no, f"동그라미 숫자(①②)가 있어요. 1, 2, 3으로 써요: “{_quote(text)}”"))
    if any(ch not in _EMOJI_OK for ch in _EMOJI.findall(text)):
        out.append(_finding("error", "#3 이모지", slide_no, f"그림 글자(이모지)가 있어요. 지워요: “{_quote(text)}”"))
    if _QUOTES.search(text):
        out.append(_finding("warn", "문장부호", slide_no, f"꺾은 따옴표(「」『』)가 있어요. 보통 따옴표로 바꿔요: “{_quote(text)}”"))
    for name, pattern, advice in _COPY_ERRORS:
        if pattern.search(text):
            out.append(_finding("error", f"카피 · {name}", slide_no, f"{advice}: “{_quote(text)}”"))
    if "!!" in text:
        out.append(_finding("warn", "카피 · 느낌표 남발", slide_no, f"느낌표가 두 번 이어져요. 하나만 써요: “{_quote(text)}”"))
    if _ELLIPSIS.search(text) and not text.rstrip().endswith("…") or text.count("…") > 1:
        out.append(_finding("warn", "카피 · 줄임표", slide_no, f"문장이 점(…)으로 끊겼어요. 끝까지 써요: “{_quote(text)}”"))


def _check_runs(slide_no: int, root, out: list[dict]):
    """글꼴·굵게·윤곽선·글자 크기·글자색 (#5b-1, #5b-2, #5c-2, #5c-3, #8f, 최소 글자 12pt, 글자 크기 체계)."""
    faces, bold, italic, no_outline, bad_outline, small, orange = set(), 0, 0, 0, 0, set(), 0
    off_scale: set[float] = set()
    for rpr in root.iter(f"{{{_A}}}rPr"):
        for tag in ("latin", "ea", "cs"):
            face = rpr.find(f"a:{tag}", _NS)
            if face is not None and face.get("typeface") not in FACES:
                faces.add(face.get("typeface"))
        if rpr.find("a:latin", _NS) is None:
            faces.add("(글꼴 지정 없음)")
        bold += rpr.get("b") == "1"
        italic += rpr.get("i") == "1"
        if rpr.get("sz") and int(rpr.get("sz")) < deck.MIN_FONT_PT * 100:
            small.add(int(rpr.get("sz")) / 100)
        if rpr.get("sz") and int(rpr.get("sz")) / 100 not in deck.TYPE_SCALE:
            off_scale.add(int(rpr.get("sz")) / 100)
        color = rpr.find("a:solidFill/a:srgbClr", _NS)
        white = color is not None and color.get("val", "").upper() == "FFFFFF"
        ln = rpr.find("a:ln", _NS)
        if ln is None or rpr[0] is not ln:
            no_outline += not white  # 흰 글자는 윤곽선을 넣지 않는다 (deck._style_run 의 이유)
        else:
            alpha = ln.find("a:solidFill/a:srgbClr/a:alpha", _NS)
            bad_outline += ln.get("w") != "12700" or alpha is None or alpha.get("val") != "0"
        big = not rpr.get("sz") or int(rpr.get("sz")) > deck.T_SMALL * 100
        orange += big and color is not None and color.get("val", "").upper() == ACCENT_HEX  # 강조색 글자는 보조 크기 이하만
    if faces:
        out.append(_finding("error", "#5b-1 승인 외 폰트", slide_no, "회사 글꼴(나눔스퀘어)이 아닌 글자가 있어요: " + ", ".join(sorted(faces))))
    if bold:
        out.append(_finding("error", "#5b-2 굵게 속성", slide_no, f"굵은 글자 {bold}곳이 다른 굵은 글자와 달라 보일 수 있어요"))
    if italic:
        out.append(_finding("error", "기울임 한글", slide_no, f"기울어진 글자가 {italic}곳 있어요. 바로 세워요"))
    if no_outline:
        out.append(_finding("error", "#5c-2 윤곽선 없는 텍스트 런", slide_no, f"글자 {no_outline}곳이 다른 글자보다 가늘어 보일 수 있어요"))
    if bad_outline:
        out.append(_finding("error", "#5c-3 윤곽선 규격", slide_no, f"글자 {bad_outline}곳이 다른 글자와 굵기가 달라 보일 수 있어요"))
    if small:
        out.append(_finding("error", f"최소 글자 {deck.MIN_FONT_PT}pt", slide_no, f"글자가 작아서({min(small):g}pt) 읽기 어려워요. {deck.MIN_FONT_PT}pt보다 크게 써요"))
    if off_scale:  # 베타 AL: 글자 크기는 역할별 고정 체계(`deck.TYPE_SCALE`) 안에서만 쓴다
        out.append(_finding("warn", "글자 크기 체계", slide_no, "다른 장에 없는 글자 크기가 있어요: "
                            + ", ".join(f"{x:g}pt" for x in sorted(off_scale))))
    if orange:
        out.append(_finding("error", "#8f 강조색 글자", slide_no, f"큰 글자 {orange}곳이 강조색이에요. 강조색은 작은 글자에만 써요"))


def _check_colors(slide_no: int, root, out: list[dict]):
    """승인 팔레트만 (#14, #14-W, #6b-2, #8b)."""
    used = {c.get("val", "").upper() for c in root.iter(f"{{{_A}}}srgbClr")}
    retired = sorted(used & PALETTE_RETIRED)
    blue = sorted(c for c in used - PALETTE - PALETTE_RETIRED if len(c) == 6 and _is_blue(c))
    other = sorted(c for c in used - PALETTE - PALETTE_RETIRED if len(c) == 6 and not _is_blue(c))
    if retired:
        out.append(_finding("error", "#6b-2·#8b 폐기 팔레트", slide_no, "이제 쓰지 않는 옛 색이 있어요: " + ", ".join(retired)))
    if blue:
        out.append(_finding("error", "#14 팔레트 밖 파란 계열", slide_no, "제안서 색이 아닌 파란색이 있어요: " + ", ".join(blue)))
    if other:
        out.append(_finding("warn", "#14-W 팔레트 밖 중립색", slide_no, "제안서 색이 아닌 색이 있어요: " + ", ".join(other)))


DESIGNED_LINES = {"다음 단계 시기", "아이콘 원"}  # 테두리가 디자인인 도형 (짙은 마무리의 시기 칸, 흰 원 + 테두리 아이콘): #9 에서 뺀다
DESIGNED_FILLS = {"로드맵 막대", "단계 띠", "경계 띠"}  # 단계 순서대로 진해지는 색이 디자인인 도형: 면 색 개수에서 뺀다


def _check_layout(slide_no: int, shapes: list[_Shape], is_cover: bool, out: list[dict], free_bottom: bool = True):
    slide_w, slide_h, tol = deck.SLIDE_W, deck.SLIDE_H, 0.01
    ids = [s.id for s in shapes]
    if len(ids) != len(set(ids)):
        out.append(_finding("error", "#0b 도형 id 중복", slide_no, "파일을 열 때 \"복구할까요?\"라고 물을 수 있어요. 물으면 복구를 눌러요"))
    outside = [s for s in shapes if s.x < -tol or s.y < -tol or s.right > slide_w + tol or s.bottom > slide_h + tol]
    if outside:
        out.append(_finding("error", "슬라이드 밖 도형", slide_no, f"화면 밖으로 나간 것이 {len(outside)}개 있어요 ({outside[0].name})"))
    band = next((s for s in shapes if s.name == "결론 띠"), None)
    if not is_cover:
        # 본문 콘텐츠 최대 y 6.05 (DESIGN-SYSTEM §4 RESERVED Y BANDS, §6 콘텐츠 max y). 결론 띠가 위로 자랐으면 띠 위 0.15 까지, 띠가 없는 장은 6.59 까지
        limit = min(deck.BODY_BOTTOM, band.y - deck.BAND_GAP) if band is not None else (deck.BODY_BOTTOM_FREE if free_bottom else deck.BODY_BOTTOM)
        # 본문 위 끝: 부제가 없고 대제목이 한 줄(높이 그대로)이면 빈 부제 자리까지 본문이 올라온다 (`deck._body_top`)
        title = next((s for s in shapes if s.name == "대제목"), None)
        tight = not any(s.name == "부제" for s in shapes) and (title is None or title.bottom <= deck.HEAD_Y + deck.HEAD_H + tol)
        top = deck.BODY_Y_TIGHT if tight else deck.BODY_Y
        low = [s for s in shapes if s is not band and s.name != "배경" and s.y < deck.BAND_Y and s.bottom > limit + tol and s.y >= top - tol]
        if low:
            out.append(_finding("error", "본문 최대 y", slide_no, f"내용이 아래로 넘쳤어요 ({low[0].name}). 글을 줄여요"))
        high = [s for s in shapes if s.name not in ("배경", "챕터", "대제목", "부제", "로고") and s.y < top - tol and s.bottom > deck.CHAPTER_Y]
        if high and any(s.name == "대제목" for s in shapes if s.y < 1.0):
            out.append(_finding("error", "헤더 띠 침범", slide_no, f"내용이 제목 자리까지 올라왔어요 ({high[0].name})"))
        if band is not None and (abs(band.x - deck.MARGIN) > 0.01 or abs(band.w - deck.CONTENT_W) > 0.01 or abs(band.bottom - (deck.BAND_Y + deck.BAND_H)) > 0.01):
            out.append(_finding("warn", "#13 결론 띠 자리", slide_no, "맨 아래 결론 문장의 자리나 크기가 다른 장과 달라요"))
    # 텍스트 박스끼리 겹침 (#25-b): 가로 겹침이 좁은 쪽 폭의 25% 초과이고 세로 겹침이 0.05in 초과
    boxes = [s for s in shapes if s.is_textbox and s.text.strip()]
    for i, a in enumerate(boxes):
        for b in boxes[i + 1:]:
            over_x = min(a.right, b.right) - max(a.x, b.x)
            over_y = min(a.bottom, b.bottom) - max(a.y, b.y)
            if over_x > 0.25 * min(a.w, b.w) and over_y > 0.05:
                out.append(_finding("error", "#25-b 텍스트 박스 겹침", slide_no, f"글 두 곳이 겹쳐 보여요: {a.name}, {b.name}"))
    for s in shapes:
        if s.body is None or not s.text.strip():
            continue
        body_pr = s.body.find("a:bodyPr", _NS)
        if not s.is_field and (body_pr is None or body_pr.get("anchor") not in (("ctr", "t") if s.name in deck.TOP_TEXT else ("ctr",))):
            out.append(_finding("error", "#28-b 세로 가운데 아님", slide_no, f"글이 칸 가운데에 있지 않아요: {s.name}"))
        if body_pr is not None and body_pr.get("tIns", "45720") != body_pr.get("bIns", "45720"):
            out.append(_finding("error", "#28-c 위아래 여백 비대칭", slide_no, f"글 위와 아래의 빈 곳이 달라요: {s.name}"))
        fit = body_pr.find("a:normAutofit", _NS) if body_pr is not None else None
        if fit is not None and int(fit.get("fontScale", "100000")) < 100000:  # 가장 작은 글자로도 안 들어가 비율로 줄인 글
            pct = int(fit.get("fontScale")) // 1000
            out.append(_finding("warn", "#28-W 글자 넘침", slide_no, f"글이 길어 글자를 {pct}%로 줄였어요. 글을 줄이거나 둘로 나눠요: “{_quote(s.text)}”"))
            continue
        need = _text_need(s)
        if need > s.h + 0.06:  # #28-W 글자가 박스 세로 넘침 (잉크 높이가 박스 높이 + 0.06in 초과)
            out.append(_finding("warn", "#28-W 글자 넘침", slide_no, f"글이 칸보다 길어요. 글을 줄이거나 장을 나눠요: “{_quote(s.text)}”"))
    for s in shapes:
        if s.tag == "graphicFrame":
            for tc_pr in s.el.iter(f"{{{_A}}}tcPr"):
                if tc_pr.get("anchor") != "ctr":
                    out.append(_finding("error", "#28-b 세로 가운데 아님", slide_no, "표의 글이 칸 가운데에 있지 않아요"))
                    break
    # 카드 라인 (#9): 카드는 선 없이 그림자만
    lined = [s for s in shapes if s.tag == "sp" and s.name not in DESIGNED_LINES and s.el.find("p:spPr/a:ln/a:solidFill", _NS) is not None]
    if lined:
        out.append(_finding("warn", "#9 카드 라인", slide_no, f"테두리가 있는 칸이 {len(lined)}개 있어요. 다른 칸처럼 테두리를 빼요"))
    # 세로 컬러바 (#15): 폭 0.15 미만, 높이 1 이상인 면 도형
    bars = [s for s in shapes if s.tag == "sp" and s.w < 0.15 and s.h >= 1]
    if bars:
        out.append(_finding("warn", "#15 세로 컬러바", slide_no, "칸 옆에 세로 색 줄이 있어요. 다른 장에는 없는 모양이에요"))
    # 좌우 라인 정렬 (#21): 큰 카드의 좌우 끝은 공통 마진(0.422 / 12.912)에 맞춘다
    agenda = any(s.name == "목차" for s in shapes)  # 목차는 왼쪽 짙은 면 + 번호 타일로 그린 장 (시안 2번)
    cards = [s for s in shapes if s.tag == "sp" and s.geom == "roundRect" and s.w >= 2.5 and s.name != "할 일 상자"]  # 마무리의 할 일은 왼쪽 글 칸에만 놓는다
    short_rows = [s for s in shapes if s.name == "줄 설명 칸"]  # 글이 짧은 가로 줄은 칸 너비를 글에 맞춰 줄인다
    if cards and not agenda and not short_rows and (abs(min(s.x for s in cards) - deck.MARGIN) > 0.05 or abs(max(s.right for s in cards) - deck.RIGHT) > 0.05):
        out.append(_finding("warn", "#21 좌우 라인 정렬", slide_no, "칸의 왼쪽이나 오른쪽 끝이 다른 장과 맞지 않아요"))
    fills = {c.get("val") for s in shapes if s.tag == "sp" and s.name not in DESIGNED_FILLS for c in s.el.findall("p:spPr/a:solidFill/a:srgbClr", _NS)}
    if len(fills) > 5 and not agenda:
        out.append(_finding("warn", "면 색 5종 초과", slide_no, f"한 장에 색이 {len(fills)}가지예요. 5가지까지만 써요"))


def _check_header(slide_no: int, shapes: list[_Shape], root, out: list[dict], band_optional: bool = False):
    """헤더 3요소와 쪽 번호 (#4 자동 슬라이드번호, #10 헤드라인 폰트, #11 대제목 마침표, #12 챕터 형식, #13 결론 띠)."""
    if root.find(f".//{{{_A}}}fld[@type='slidenum']") is None:
        out.append(_finding("error", "#4 자동 슬라이드번호", slide_no, "장을 옮기면 쪽 번호가 틀릴 수 있어요. 직접 고쳐요"))
    head = next((s for s in shapes if s.name == "대제목"), None)
    chapter = next((s for s in shapes if s.name == "챕터" and s.text.strip()), None)  # 섹션 이름표는 색 띠(글 없음) + 글 상자 (제안서 스킬 3)
    if chapter is not None and not re.match(r"(\d{2}(\s*·|\s{2}\S|$)|핵심 요약$)", chapter.text):
        out.append(_finding("warn", "#12 헤더 챕터 형식", slide_no, "왼쪽 위 작은 제목의 모양이 다른 장과 달라요"))
    if head is None or not head.text.strip():
        out.append(_finding("warn", "#10 헤드라인", slide_no, "제목이 없어요. 구성안에서 적어요"))
        return
    title = head.text.strip()
    if abs(head.y - deck.HEAD_Y) < 0.01:  # 표지 없는 마무리 장의 큰 제목은 헤더 자리가 아니다
        sizes = {int(r.get("sz")) / 100 for r in head.el.iter(f"{{{_A}}}rPr") if r.get("sz")}
        fit = head.el.find(f".//{{{_A}}}normAutofit")
        if sizes != {deck.HEAD_PT} or fit is not None:
            out.append(_finding("warn", "#10 헤드라인 폰트", slide_no, f"제목이 길어 글자가 작아졌어요. 제목을 줄여요: “{_quote(title)}”"))
        if len(title.rstrip(".?!")) > HEADLINE_MAX_CHARS:
            out.append(_finding("warn", "헤드라인 30자", slide_no, f"제목이 {len(title.rstrip('.?!'))}자예요. 30자 안으로 줄여요: “{_quote(title)}”"))
    if title[-1] in ".。．":  # 사용자 결정 2026-11-24: 장 제목은 마침표로 끝내지 않는다 (만들 때 떼지만, 손으로 고친 파일까지 본다)
        out.append(_finding("warn", "#11 대제목 마침표", slide_no, f"제목 끝의 마침표를 지워요: “{_quote(title)}”"))
    if not band_optional and not any(s.name in ("결론 띠", "강조 카드") for s in shapes) and any(s.name not in ("배경", "챕터", "대제목", "부제", "쪽 번호", "출처", "강조 막대") for s in shapes):
        out.append(_finding("warn", "#13 결론 띠", slide_no, "결론이 없어요. 구성안의 핵심 메시지에 한 문장을 적어요"))


def _check_charts(slide_no: int, slide, out: list[dict]):
    """그래프 (#8 차트 수치 미표기, #5b-3 차트 굵기 플래그, 차트 글꼴·색, DESIGN-SYSTEM §7 CHART_CLEAN, 도넛 5조각 이상)."""
    for shape in slide.shapes:
        if not getattr(shape, "has_chart", False):
            continue
        root = shape.chart._chartSpace
        shown = [d for d in root.iter(f"{{{_C}}}dLbls")
                 if any(d.find(f"{{{_C}}}{tag}") is not None and d.find(f"{{{_C}}}{tag}").get("val") == "1" for tag in ("showVal", "showPercent"))]
        if not shown:
            out.append(_finding("error", "#8 차트 수치 미표기", slide_no, "그래프에 숫자가 안 보여요. PowerPoint에서 값 표시를 켜요"))
        if any(r.get("b") == "1" for r in root.iter(f"{{{_A}}}defRPr")) or any(r.get("b") == "1" for r in root.iter(f"{{{_A}}}rPr")):
            out.append(_finding("error", "#5b-3 차트 굵기 플래그", slide_no, "그래프의 굵은 글자가 달라 보일 수 있어요"))
        faces = {f.get("typeface") for tag in ("latin", "ea", "cs") for f in root.iter(f"{{{_A}}}{tag}")} - FACES
        if faces:
            out.append(_finding("error", "#5b-1 승인 외 폰트", slide_no, "그래프에 회사 글꼴(나눔스퀘어)이 아닌 글자가 있어요: " + ", ".join(sorted(str(f) for f in faces))))
        used = {c.get("val", "").upper() for c in root.iter(f"{{{_A}}}srgbClr")}
        if used & PALETTE_RETIRED:
            out.append(_finding("error", "#6b-2·#8b 폐기 팔레트", slide_no, "그래프에 이제 쓰지 않는 옛 색이 있어요: " + ", ".join(sorted(used & PALETTE_RETIRED))))
        if used - PALETTE - PALETTE_RETIRED:
            out.append(_finding("warn", "차트 색 위계", slide_no, "그래프에 제안서 색이 아닌 색이 있어요: " + ", ".join(sorted(used - PALETTE - PALETTE_RETIRED))))
        if ACCENT_HEX in used and any(c.get("val", "").upper() == ACCENT_HEX for r in root.iter(f"{{{_A}}}defRPr") for c in r.iter(f"{{{_A}}}srgbClr")):
            out.append(_finding("error", "#8f 강조색 글자", slide_no, "그래프 글자가 강조색이에요. 강조색은 막대나 선에만 써요"))
        cat_grid = any(ax.find(f"{{{_C}}}majorGridlines") is not None for ax in root.iter(f"{{{_C}}}catAx"))
        ticks = [t.get("val") for name in ("majorTickMark", "minorTickMark") for t in root.iter(f"{{{_C}}}{name}")]
        if cat_grid or any(t != "none" for t in ticks):
            out.append(_finding("warn", "차트 눈금", slide_no, "그래프에 없어도 되는 눈금이 있어요"))
        title = root.find(f"{{{_C}}}chart/{{{_C}}}title")
        if title is not None:
            out.append(_finding("warn", "차트 제목", slide_no, "그래프 안에 제목이 또 있어요. 장의 제목 하나면 돼요"))
        for ring in list(root.iter(f"{{{_C}}}doughnutChart")) + list(root.iter(f"{{{_C}}}pieChart")):
            points = max((len(ser.findall(f"{{{_C}}}val//{{{_C}}}pt")) for ser in ring.findall(f"{{{_C}}}ser")), default=0)
            if points > deck.DOUGHNUT_MAX:
                out.append(_finding("warn", "도넛 5조각 이상", slide_no, f"둥근 그래프가 {points}조각이라 읽기 어려워요. 막대그래프로 바꿔요"))


def _check_visual_ratio(kinds: list | None, out: list[dict]):
    """시각 자료 비율 (#17 시각화 0 의 뜻. 사용자 요청 2026-11-24: 고객 제안 자료는 글보다 도식·표·그래프가 먼저다)."""
    body = [k for k in kinds or [] if k not in ("cover", "closing") and not str(k).startswith("_")]  # 목차·간지(서버가 만든 장)는 세지 않는다
    visual = [k for k in body if k in ontology.VISUAL_SLIDE_KINDS]
    if body and len(visual) * 2 < len(body):
        out.append(_finding("warn", "시각 자료 비율", None,
                            f"본문 {len(body)}장 가운데 도식·표·그래프·핵심 수치 장이 {len(visual)}장입니다. 글머리 장을 도식·표·그래프로 바꿔 절반 이상을 시각 자료로 채우세요"))


TEXT_AMOUNT_MIN, TEXT_AMOUNT_MIN_DIAGRAM, TEXT_AMOUNT_MAX = 60, 40, 240  # 장마다 고객에게 보이는 본문 글자 수 (제목·부제·이름표·결론 띠·쪽 번호·출처 제외, 공백 제외)
_TEXT_AMOUNT_SKIP = {"대제목", "부제", "챕터", "결론 띠", "쪽 번호", "출처", "주석"}
_FEW_TEXT_OK = ("cover", "closing", "chart", "kpi")  # 글이 적어도 되는 장: 그림이나 큰 숫자가 내용이다. 목차·간지(`_…`)도 뺀다


def _check_text_amount(slide_no: int, shapes: list, kind: str, out: list[dict]):
    """글 분량: 본문 글이 60자(도식은 40자)보다 적거나 240자보다 많으면 경고. 자르지 않는다. 그래프가 있는 장과 숫자 장은 적은 쪽을 보지 않는다."""
    count, chart = 0, False
    for sh in shapes:
        chart = chart or sh.el.find(f".//{{{_C}}}chart") is not None
        if sh.name in _TEXT_AMOUNT_SKIP:
            continue
        count += sum(len("".join((t.text or "").split())) for t in sh.el.iter(f"{{{_A}}}t"))
    if count > TEXT_AMOUNT_MAX:
        out.append(_finding("warn", "글 분량", slide_no, f"글이 {count}자라 많아요. {TEXT_AMOUNT_MAX}자 안으로 줄이거나 다음 장으로 나눠요"))
    elif 0 < count < (TEXT_AMOUNT_MIN_DIAGRAM if kind == "diagram" else TEXT_AMOUNT_MIN) and not chart and kind not in _FEW_TEXT_OK and not kind.startswith("_"):
        out.append(_finding("warn", "글이 적은 장", slide_no, f"글이 {count}자뿐이라 비어 보여요. 앞뒤 장과 합치거나, 자료에 있는 숫자를 더해요"))


CARD_FILL_MIN, CARD_FILL_FROM = 0.4, 1.5  # 높이 1.5in 이상 카드에서 글·아이콘이 차지하는 세로 비율의 하한
_CARD_NAMES = re.compile("(?:카드|설명 칸|상자)$")  # 이름만 드는 칸(줄 이름 칸)은 비어 보여도 된다
_FILL_SKIP = ("cover", "closing", "chart", "kpi", "diagram")  # 그림·큰 숫자가 카드를 채우는 장


def _check_card_fill(slide_no: int, shapes: list[_Shape], out: list[dict]):
    """빈 카드: 카드 높이에 견줘 글·아이콘·그림이 차지하는 세로 길이가 짧으면 경고 (카드만 커지고 글은 그대로인 장).
    표·그래프가 든 카드는 보지 않는다. 장마다 가장 빈 카드 하나만 알린다."""
    cards = [s for s in shapes if s.tag == "sp" and s.geom in ("roundRect", "rect") and _CARD_NAMES.search(s.name) and s.h >= CARD_FILL_FROM]
    worst: tuple[float, _Shape] | None = None
    for card in cards:
        inside = [s for s in shapes if s is not card and s.name != "배경" and card.x - 0.01 <= s.x + s.w / 2 <= card.right + 0.01 and card.y - 0.01 <= s.y + s.h / 2 <= card.bottom + 0.01
                  and s.w * s.h <= card.w * card.h]
        if any(s.tag == "graphicFrame" for s in inside):
            continue
        spans = []
        for s in [card, *inside]:
            if s.body is not None and s.text.strip():
                need = min(_text_need(s), s.h)
                body_pr = s.body.find("a:bodyPr", _NS)
                top = s.y if body_pr is not None and body_pr.get("anchor") == "t" else s.y + (s.h - need) / 2
                spans.append((top, top + need))
            elif s is not card and (s.tag == "pic" or s.name in ("아이콘 원", "육각 배지", "번호 원")):
                spans.append((s.y, s.bottom))
        if not spans:
            continue
        filled, end = 0.0, card.y
        for a, b in sorted(spans):
            filled += max(0.0, b - max(a, end))
            end = max(end, b)
        ratio = filled / card.h
        if ratio < CARD_FILL_MIN and (worst is None or ratio < worst[0]):
            worst = (ratio, card)
    if worst is not None:
        out.append(_finding("warn", "빈 카드", slide_no, f"칸이 많이 비었어요 ({worst[1].name}). 설명을 더하거나 다른 칸과 합쳐요"))


_ROLE_SIZE_SKIP = {"쪽 번호"}


def _role_sizes(shapes: list[_Shape]) -> dict[str, float]:
    """이 장의 글상자 이름(역할)마다 가장 큰 글자 크기."""
    sizes: dict[str, float] = {}
    for s in shapes:
        if s.body is None or not s.text.strip() or not s.name or s.name in _ROLE_SIZE_SKIP:
            continue
        found = [int(r.get("sz")) / 100 for r in s.el.iter(f"{{{_A}}}rPr") if r.get("sz")]
        if found:
            sizes[s.name] = max(sizes.get(s.name, 0.0), max(found))
    return sizes


def _check_role_sizes(pages: list[dict[str, float]], out: list[dict]):
    """같은 역할(글상자 이름)의 글자 크기가 장마다 다르면 덱 전체에 한 번 경고. 어느 장이 다수와 다른지 적는다."""
    by_role: dict[str, dict[float, list[int]]] = {}
    for no, sizes in enumerate(pages, start=1):
        for role, size in sizes.items():
            by_role.setdefault(role, {}).setdefault(size, []).append(no)
    for role, groups in by_role.items():
        if len(groups) < 2:
            continue
        main = max(groups, key=lambda k: (len(groups[k]), k))
        odd = ", ".join(f"{size:g}pt {'·'.join(map(str, nos))}쪽" for size, nos in sorted(groups.items()) if size != main)
        out.append(_finding("warn", "역할별 글자 크기", None, f"'{role}' 글자 크기가 장마다 달라요 (대부분 {main:g}pt, {odd}). 그 장의 글을 줄이면 같아져요"))


# 우리 쪽 상태를 말하는 표현: 고객에게 나가는 글에는 정할 것과 정하는 방법으로 바꿔 쓴다. "협의" 는 고객과 함께 정한다는 말이라 뺀다
_INTERNAL_STATE = re.compile(
    r"(?<![가-힣])미정(?![산밀비렬착제])|미확정|미확인|추후\s*(?:확정|결정|기재|작성|보완|확인)|(?:작성|검토|확인)\s*중(?=$|[\s.,)입이])|"
    r"(?:확인|검증|보완|내부\s*(?:검토|협의|확인))\s*필요|내부용|내부\s*(?:검토|보고|공유)용|대외비|(?<![가-힣])가안(?![가-힣])|(?<![A-Za-z])TB[DC](?![A-Za-z])")


CAN_ENDING_MAX = 2  # "~할 수 있습니다" 로 끝나는 문장: 덱 전체에서 이만큼까지
_CAN_ENDING = re.compile(r"[가-힣]\s*수\s*(?:있습니다|있어요|있다)(?=$|[\s.,!?)”\"'])")


def _check_can_ending(pages: list[str], out: list[dict]):
    """"~할 수 있습니다" 의 되풀이: 결론이 흐려지고 읽는 맛이 같아진다. 몇 쪽에 있는지 한 번만 알린다."""
    found = [(no, len(_CAN_ENDING.findall(text))) for no, text in enumerate(pages, start=1)]
    total = sum(n for _, n in found)
    if total > CAN_ENDING_MAX:
        where = ", ".join(str(no) for no, n in found if n)
        out.append(_finding("warn", "같은 끝맺음", None, f"'~할 수 있습니다'가 {total}번 나와요 ({where}쪽). {CAN_ENDING_MAX}번까지만 쓰고, 나머지는 '~합니다'로 바꿔요"))


def _check_internal_words(slide_no: int, text: str, out: list[dict]):
    m = _INTERNAL_STATE.search(text)
    if m:
        out.append(_finding("warn", "내부 상태 표현", slide_no, f"'{m.group().strip()}'은 우리끼리 쓰는 말이에요. 무엇을 어떻게 정할지로 바꿔요: “{_quote(text)}”"))


CUT_GATES = {"number": ("확인하지 않은 숫자", "본문을 확인하지 않은 자료의 숫자가 든"), "contact": ("연락처", "전화번호나 이메일이 든"),
             "other": ("다른 기록의 이름", "다른 기록의 이름이 든")}  # 고객용에서 뺀 까닭 (`materials.customer_outline`)


def check_presentation(prs, *, kinds: list | None = None, background_missing: bool = False, logo_missing: bool = False, art_missing: bool = False,
                       cover_numbers_missing: list | None = None, bands: list | None = None, unused_messages: dict[int, str] | None = None,
                       hidden_sources: dict[int, int] | None = None, person_lines: list[int] | None = None,
                       cut: dict[int, list[str]] | None = None, left_out: dict[str, list[int]] | None = None) -> list[dict]:
    """만든 프레젠테이션(python-pptx 객체)을 검사해 결과 목록을 돌려준다. `kinds` 는 쪽마다의 장 종류(마무리 장은 결론 띠가 없어도 된다). 항목: `{"level": "error"|"warn", "gate", "slide"(쪽 번호 또는 None), "text"}`."""
    out: list[dict] = []
    if background_missing:
        out.append(_finding("warn", "#6 배경 이미지", None, "배경 그림을 찾지 못해 그림 없이 만들었어요. 관리자에게 알려요"))
    if logo_missing:
        out.append(_finding("warn", "#6 로고", None, "로고 파일을 찾지 못해 로고 없이 만들었어요. 관리자에게 알려요"))
    if art_missing:
        out.append(_finding("warn", "#6 표지 그림", None, "표지 그림을 찾지 못해 그림 없이 만들었어요"))
    if cover_numbers_missing:
        out.append(_finding("warn", "표지 세 마디", 1, "표지의 숫자가 본문에는 없어요. 맞는지 확인해요: " + ", ".join(cover_numbers_missing)))
    if (prs.slide_width, prs.slide_height) != (Inches(13.333), Inches(7.5)):
        out.append(_finding("error", "슬라이드 크기", None, "화면 비율이 가로로 긴 모양(16:9)이 아니에요"))
    for no, message in (unused_messages or {}).items():
        out.append(_finding("warn", "쓰지 않은 결론 문장", no, f"이 장에는 결론 자리가 없어 핵심 메시지를 넣지 않았어요. 필요하면 제목으로 옮겨요: “{_quote(message)}”"))
    for no in person_lines or []:
        out.append(_finding("warn", "담당 이름", no, "\"담당: 이름\" 처럼 이름이 적혀 있어요. 고객에게 보여도 되는 이름인지 확인해요"))
    for no, count in (hidden_sources or {}).items():
        out.append(_finding("warn", "자료 줄", no, f"출처 {count}개를 고객에게 보여도 되는지 몰라 \"자료:\" 줄을 뺐어요. 필요하면 PowerPoint에서 직접 적어요"))
    for no, why in (cut or {}).items():
        for gate, what in (CUT_GATES[w] for w in why):
            out.append(_finding("warn", gate, no, f"고객용 파일에서 {what} 글을 뺐어요. 이 장의 제목과 빈 칸을 확인해요"))
    for why, numbers in (left_out or {}).items():
        gate, what = CUT_GATES[why]
        out.append(_finding("warn", gate, None, f"{what} 글을 빼면 남는 것이 없어 구성안 {', '.join(map(str, numbers))}장은 고객용 파일에서 뺐어요"))
    all_text, role_pages, page_texts = [], [], []
    for slide_no, slide in enumerate(prs.slides, start=1):
        root = slide._element
        tree = root.find("p:cSld/p:spTree", _NS)
        shapes = [_Shape(el) for el in tree if el.tag.split("}")[1] in ("sp", "pic", "graphicFrame", "cxnSp")]
        is_cover = any(s.name in ("표지 카드", "표지 그림", "표지 그림 면") for s in shapes)
        page_texts.append("\n".join("".join(t.text or "" for t in p.iter(f"{{{_A}}}t")) for p in root.iter(f"{{{_A}}}p")))
        for p in root.iter(f"{{{_A}}}p"):
            if p.find("a:fld", _NS) is not None:
                continue
            text = "".join(t.text or "" for t in p.iter(f"{{{_A}}}t"))
            _check_copy(slide_no, text, out)
            _check_internal_words(slide_no, text, out)
            all_text.append(text)
        _check_runs(slide_no, root, out)
        _check_colors(slide_no, root, out)
        kind_now = kinds[slide_no - 1] if kinds and slide_no <= len(kinds) else ""
        _check_layout(slide_no, shapes, is_cover, out, free_bottom=kind_now != "closing")
        _check_charts(slide_no, slide, out)
        cover_like = is_cover or (bool(kinds) and slide_no <= len(kinds) and kinds[slide_no - 1] in ("closing", "_divider"))
        role_pages.append({} if cover_like else _role_sizes(shapes))  # 표지·간지·마무리의 큰 제목은 다른 역할이다
        if is_cover:
            cover_title = next((s.text.split("\n")[0].strip() for s in shapes if s.name == "표지 제목"), "")
            first = next((p for s in shapes if s.name == "표지 제목" for p in s.body.findall("a:p", _NS)), None)
            cover_title = "".join(t.text or "" for t in first.iter(f"{{{_A}}}t")).strip() if first is not None else cover_title
            if cover_title[-1:] in (".", "。", "．"):
                out.append(_finding("warn", "#11 대제목 마침표", slide_no, f"표지 제목 끝의 마침표를 지워요: “{_quote(cover_title)}”"))
        if not is_cover:
            kind = str(kinds[slide_no - 1] or "") if kinds and slide_no <= len(kinds) else ""
            _check_header(slide_no, shapes, root, out, band_optional=kind == "closing" or bool(bands) and slide_no <= len(bands) and not bands[slide_no - 1])
            _check_text_amount(slide_no, shapes, kind, out)
            if kind not in _FILL_SKIP and not kind.startswith("_"):
                _check_card_fill(slide_no, shapes, out)
    _check_visual_ratio(kinds, out)
    _check_role_sizes(role_pages, out)
    _check_can_ending(page_texts, out)
    whole = "\n".join(all_text)
    contrast = len(_CONTRAST.findall(whole))
    if contrast >= 3:
        out.append(_finding("warn", "카피 · 대조말투 남발", None, f"'~이 아니라', '~지 않습니다' 같은 말이 {contrast}번 나와요. 한두 번만 써요"))
    if _FILLER.search(whole):
        out.append(_finding("warn", "카피 · 군더더기 표현", None, f"'{_FILLER.search(whole).group().strip()}' 같은 말은 없어도 돼요. 지워요"))
    if whole.count("!") >= 4:
        out.append(_finding("warn", "카피 · 느낌표 남발", None, f"느낌표가 {whole.count('!')}개예요. 줄여요"))
    return dedupe(out)[:MAX_FINDINGS]


def dedupe(findings: list[dict]) -> list[dict]:
    """같은 (쪽, 검사, 글)은 한 번만. 오류를 앞에, 그다음 쪽 번호 순."""
    seen, result = set(), []
    for f in findings:
        key = (f["slide"], f["gate"], f["text"])
        if key not in seen:
            seen.add(key)
            result.append(f)
    return sorted(result, key=lambda f: (f["level"] != "error", f["slide"] or 0))


# 화면은 까닭을 쉬운 말 몇 가지로 모아 장마다 한 줄로 보인다 (모양 규칙 7-9 라, 2027-01-01). 여기 없는 검사(문구·숫자·빠진 내용)는 무엇을 고칠지가 저마다 달라 그 글을 그대로 보인다
_TOO_LONG = "글이 많아서 넘쳐요. 줄이면 맞아요"
_TOO_EMPTY = "빈 곳이 많아요. 글을 더하거나 앞뒤 장과 합쳐요"
_TOO_SMALL = "글자가 작아졌어요. 글을 줄이면 커져요"
_OUT_OF_SHAPE = "모양이 조금 어긋났어요. PPT에서 살짝 옮겨 주세요"
_ODD_LETTERS = "글자나 색이 다른 장과 조금 달라요. 그대로 써도 돼요"
PLAIN = {
    _TOO_LONG: ("#28-W 글자 넘침", "본문 최대 y", "글 분량", "헤더 띠 침범", "#10 헤드라인 폰트"),
    _TOO_EMPTY: ("글이 적은 장", "빈 카드"),
    _TOO_SMALL: (f"최소 글자 {deck.MIN_FONT_PT}pt", "역할별 글자 크기", "글자 크기 체계"),
    _OUT_OF_SHAPE: ("슬라이드 밖 도형", "#13 결론 띠 자리", "#25-b 텍스트 박스 겹침", "#28-b 세로 가운데 아님", "#28-c 위아래 여백 비대칭", "#9 카드 라인", "#15 세로 컬러바",
                    "#21 좌우 라인 정렬", "#12 헤더 챕터 형식", "차트 눈금", "차트 제목"),
    _ODD_LETTERS: ("#5b-1 승인 외 폰트", "#5b-2 굵게 속성", "#5b-3 차트 굵기 플래그", "#5c-2 윤곽선 없는 텍스트 런", "#5c-3 윤곽선 규격", "#8f 강조색 글자", "#6b-2·#8b 폐기 팔레트",
                   "#14 팔레트 밖 파란 계열", "#14-W 팔레트 밖 중립색", "차트 색 위계", "면 색 5종 초과"),
}
_PLAIN_OF = {gate: text for text, gates in PLAIN.items() for gate in gates}


def by_slide(findings) -> list[dict]:
    """화면의 "모양을 손볼 장": 장마다 한 줄 `{"slide": 쪽 번호 또는 None(제안서 전체), "texts": 까닭들}`, 쪽 번호 순 (전체는 맨 뒤). 목록이 아니면 빈 목록."""
    rows: dict[int | None, list[str]] = {}
    for f in findings if isinstance(findings, list) else []:
        if isinstance(f, dict) and (text := _PLAIN_OF.get(f.get("gate"), f.get("text") or "")):
            texts = rows.setdefault(f.get("slide"), [])
            if text not in texts:
                texts.append(text)
    for texts in rows.values():  # 한 장에서 넘친다는 말과 비었다는 말을 함께 하지 않는다: 글을 줄이는 것이 먼저다
        if _TOO_LONG in texts and _TOO_EMPTY in texts:
            texts.remove(_TOO_EMPTY)
    return [{"slide": n, "texts": rows[n]} for n in sorted(rows, key=lambda n: (n is None, n or 0))]


def counts(findings) -> dict:
    """화면용 집계: 전체·오류·경고 수. 목록이 아니면(옛 제안 건, 검사 실패) 모두 0."""
    items = [f for f in findings if isinstance(f, dict)] if isinstance(findings, list) else []
    errors = sum(1 for f in items if f.get("level") == "error")
    return {"total": len(items), "errors": errors, "warns": len(items) - errors}
