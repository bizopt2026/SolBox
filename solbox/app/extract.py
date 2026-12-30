"""업로드한 자료 파일에서 텍스트를 뽑는다 (pptx/pdf/docx/xlsx/txt)."""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path

from pptx.enum.shapes import MSO_SHAPE_TYPE


@dataclass
class ExtractResult:
    status: str  # ok / failed / unsupported / drm
    text: str


log = logging.getLogger("app.extract")

# 회사 문서 보안(DRM)으로 잠긴 파일은 원본 대신 암호화된 내용이 저장되어 있고 첫 바이트가 이 머리글이다 (2026-12-14 회사 PC: "SCDSA…").
# 이런 파일은 문서 읽기 도구에 넘기면 읽기가 멈출 수 있어(서버 시작 중 사본 다시 만들기가 멈춤) 머리글만 보고 건너뛴다.
DRM_HEADERS = (b"SCDSA",)
_HEADER_BYTES = max(len(h) for h in DRM_HEADERS)


def is_drm_protected(path: Path) -> bool:
    """첫 바이트가 DRM 머리글이면 True. 머리글만 읽는다 (읽지 못하면 False: 그다음 읽기에서 실패로 나온다)."""
    try:
        with path.open("rb") as f:
            head = f.read(_HEADER_BYTES)
    except OSError:
        return False
    return any(head.startswith(h) for h in DRM_HEADERS)


def decode_text(data: bytes) -> str:
    """UTF-8(BOM 허용) → cp949 → UTF-8 대체 문자 순으로 해석한다."""
    for encoding in ("utf-8-sig", "cp949"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _plain(path: Path) -> str:
    return decode_text(path.read_bytes())


def _pptx_shape_parts(shapes) -> list[str]:
    """도형의 텍스트와 표를 모은다. 그룹 도형은 안쪽까지 들어간다."""
    parts: list[str] = []
    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            parts += _pptx_shape_parts(shape.shapes)
            continue
        if shape.has_text_frame and shape.text_frame.text.strip():
            parts.append(shape.text_frame.text)
        if getattr(shape, "has_table", False) and shape.has_table:
            for row in shape.table.rows:
                cells = [c.text for c in row.cells if c.text.strip()]
                if cells:
                    parts.append(" | ".join(cells))
    return parts


def _pptx(path: Path) -> str:
    from pptx import Presentation

    parts: list[str] = []
    for number, slide in enumerate(Presentation(str(path)).slides, start=1):
        parts.append(f"## 슬라이드 {number}")
        parts += _pptx_shape_parts(slide.shapes)
        if slide.has_notes_slide:
            frame = slide.notes_slide.notes_text_frame
            if frame is not None and frame.text.strip():
                parts.append(f"[노트] {frame.text}")
    return "\n".join(parts)


def _docx(path: Path) -> str:
    from docx import Document

    doc = Document(str(path))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def _xlsx(path: Path) -> str:
    from openpyxl import load_workbook

    wb = load_workbook(str(path), read_only=True, data_only=True)
    try:
        parts: list[str] = []
        for ws in wb.worksheets:
            parts.append(f"## {ws.title}")
            for row in ws.iter_rows(values_only=True):
                cells = ["" if v is None else str(v) for v in row]
                while cells and not cells[-1].strip():
                    cells.pop()
                if cells:
                    parts.append(" | ".join(cells))
        return "\n".join(parts)
    finally:
        wb.close()


def _pdf(path: Path) -> str:
    from pypdf import PdfReader

    with path.open("rb") as f:
        reader = PdfReader(f)
        parts: list[str] = []
        for number, page in enumerate(reader.pages, start=1):
            parts.append(f"## {number}쪽")
            parts.append(page.extract_text() or "")
    return "\n".join(parts)


_PLAIN = {".txt", ".md", ".csv"}
_READERS = {".pptx": _pptx, ".docx": _docx, ".xlsx": _xlsx, ".pdf": _pdf}


def _has_content(text: str) -> bool:
    """`## ` 머리글을 빼고 남는 글자가 있는지."""
    return any(
        line.strip() and not line.startswith("## ") for line in text.splitlines()
    )


def extract_text(path: Path) -> ExtractResult:
    suffix = path.suffix.lower()
    if suffix in _PLAIN:
        reader, check = _plain, lambda t: bool(t.strip())
    elif suffix in _READERS:
        reader, check = _READERS[suffix], _has_content
    else:
        return ExtractResult("unsupported", "")
    if is_drm_protected(path):
        log.warning("DRM 으로 잠긴 문서라 글을 읽지 않고 건너뜀: %s", path.name)
        return ExtractResult("drm", "")
    try:
        text = reader(path)
    except Exception:
        return ExtractResult("failed", "")
    text = text.encode("utf-8", errors="replace").decode("utf-8")  # PDF 에서 나온 짝 없는 대리 문자는 파일로 쓸 수 없다
    if not check(text):
        return ExtractResult("failed", "")
    return ExtractResult("ok", text.strip())


def extract_text_limited(path: Path, timeout_s: float) -> ExtractResult:
    """`extract_text` 를 따로 도는 스레드에서 부르고 `timeout_s` 초까지만 기다린다 (넘으면 "failed", 로그에 남김).

    문서 읽기가 멈춘 파일 하나 때문에 다음 파일로 못 넘어가는 일을 막는다. 멈춘 스레드는 끝낼 수 없어 남겨 두되(daemon),
    서버 종료를 막지 않는다."""
    box: list[ExtractResult] = []

    def work() -> None:
        try:
            box.append(extract_text(path))
        except BaseException:  # noqa: BLE001 - 스레드 밖으로 올리지 않는다
            box.append(ExtractResult("failed", ""))

    t = threading.Thread(target=work, name=f"extract:{path.name}", daemon=True)
    t.start()
    t.join(timeout_s)
    if t.is_alive() or not box:
        log.warning("글 읽기가 %s초 안에 끝나지 않아 건너뜀: %s", timeout_s, path.name)
        return ExtractResult("failed", "")
    return box[0]
