"""솔루션 자료에서 뽑은 글의 보관본: 솔루션마다 하나인 `uploads/solutions/<솔루션 번호>/자료글.md` (사용자 결정 2026-12-30).

원본 파일은 PC 에 둔 뒤 문서 보안(DRM)이 걸려 다시 읽지 못할 수 있다. 그래서 처음 올릴 때 뽑은 글을 출처와 함께 여기에 남기고,
그 뒤로는 원본을 다시 읽지 않고 이 글을 쓴다. `knowledge/` 의 자료 사본은 이 글에서 만든다. 원본 옆(`uploads/`)에 두어
백업·복원·솔루션 삭제를 원본과 똑같이 따른다. 사람이 읽는 md 이면서 자료마다 표시 줄(`<!-- solbox:… -->`)로 나뉘어 다시 읽을 수 있다."""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path

from app.extract import DRM_HEADERS

log = logging.getLogger(__name__)

FILE_NAME = "자료글.md"
LOCK = threading.RLock()  # 읽고-고쳐-쓰기 한 번에 하나 (서버는 한 프로세스)
_START = re.compile(r"^<!-- solbox:file \d+ -->$", re.M)
_BLOCK = re.compile(r"^<!-- solbox:file (\d+) -->\n(.*?)^<!-- solbox:text -->\n(.*?)\n<!-- solbox:end \1 -->$", re.S | re.M)
_REPLACE_TRIES = 20  # Windows: 백신·백업이 파일을 잡고 있으면 바꿔 넣기가 잠깐 거절된다


class Unreadable(Exception):
    """보관본 자체를 읽을 수 없다 (DRM 이 걸렸거나 깨짐). 덮어쓰지 않고 이름을 바꿔 남긴다."""


def path_of(uploads_dir: Path, solution_id: int) -> Path:
    return Path(uploads_dir) / "solutions" / str(solution_id) / FILE_NAME


def _escape(text: str) -> str:
    """본문 속의 표시 줄 모양이 구역을 끊지 않게 한다 (`_unescape` 로 그대로 돌아온다)."""
    return re.sub(r"<!-- solbox(\\*):", r"<!-- solbox\1\\:", text)


def _unescape(text: str) -> str:
    return re.sub(r"<!-- solbox(\\*)\\:", r"<!-- solbox\1:", text)


def _read(path: Path) -> dict[int, tuple[str, str]]:
    """{자료 번호: (출처 글, 본문)}. 없으면 {}. 읽지 못하는 까닭이 잠금 같은 것이면 OSError 를 그대로 올린다."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return {}
    if any(raw.startswith(h) for h in DRM_HEADERS):
        raise Unreadable(f"DRM: {path}")
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise Unreadable(f"글이 아님: {path}") from e
    if "<!-- solbox:" not in content:
        if not content.strip():
            return {}
        raise Unreadable(f"자료 구역이 없음: {path}")
    content = content.replace("\r\n", "\n")
    blocks = {int(m[1]): (m[2], _unescape(m[3])) for m in _BLOCK.finditer(content)}
    if len(blocks) != len(_START.findall(content)):  # 표시 줄이 지워진 구역이 있다: 그대로 다시 쓰면 그 글이 사라진다
        raise Unreadable(f"자료 구역이 끊김: {path}")
    return blocks


def _write(path: Path, title: str, blocks: dict[int, tuple[str, str]]) -> None:
    if not blocks:
        path.unlink(missing_ok=True)
        return
    out = [f"# {title}: 올린 자료에서 뽑은 글", "",
           "솔박스가 자료를 처음 올릴 때 뽑아 둔 글이에요. 원본에 문서 보안(DRM)이 걸려도 AI 는 이 글을 읽어요. `<!-- solbox… -->` 줄은 지우지 마세요.", ""]
    for number in sorted(blocks):
        source, text = blocks[number]
        out += [f"<!-- solbox:file {number} -->", source.rstrip("\n"), "", "<!-- solbox:text -->", _escape(text), f"<!-- solbox:end {number} -->", ""]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(out))
            f.flush()
            os.fsync(f.fileno())
        for left in range(_REPLACE_TRIES, 0, -1):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if left == 1:
                    raise
                time.sleep(0.1)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _source(f, note: str) -> str:
    """출처 글: 어느 파일에서 언제 뽑았는지."""
    name = " ".join(f.original_name.split())
    lines = [f"## {name}", "", f"- 출처 파일: {name} (자료 {f.id}번, 보관 이름 {f.stored_name})"]
    if f.created_at is not None:
        lines.append(f"- 올린 때: {f.created_at.isoformat(' ', 'minutes')}")
    lines.append(f"- {note}: {datetime.now().isoformat(' ', 'minutes')}")
    if f.sha256:
        lines.append(f"- 글을 뽑은 파일의 SHA-256: {f.sha256}")
    return "\n".join(lines) + "\n"


def load(uploads_dir: Path, f) -> str | None:
    """자료 하나의 보관 글. 없거나 보관본이 깨졌으면 None (로그에 남긴다). 잠깐 잠긴 것 같은 OSError 는 "글이 없음" 과 다르므로 올린다."""
    path = path_of(uploads_dir, f.solution_id)
    with LOCK:
        try:
            found = _read(path).get(f.id)
        except Unreadable:
            log.exception("자료 글 보관본을 읽지 못했어요: %s", path)
            return None
    return found[1] if found else None


def save(uploads_dir: Path, f, text: str, *, note: str = "글 뽑은 때") -> None:
    """자료 하나의 글을 솔루션 md 에 넣는다 (있으면 바꾼다). 다른 자료의 글은 그대로다."""
    path = path_of(uploads_dir, f.solution_id)
    with LOCK:
        try:
            blocks = _read(path)
        except Unreadable:
            aside = path.with_name(f"자료글-못읽음-{datetime.now():%Y%m%d-%H%M%S}.md")
            log.exception("자료 글 보관본을 읽을 수 없어 %s 로 옮기고 새로 만들어요", aside.name)
            os.replace(path, aside)
            blocks = {}
        blocks[f.id] = (_source(f, note), text.replace("\r\n", "\n"))
        _write(path, f.solution.name, blocks)


def remove(uploads_dir: Path, solution_id: int, file_id: int, title: str) -> None:
    """지운 자료의 글을 뺀다. 남은 자료가 없으면 md 도 지운다."""
    path = path_of(uploads_dir, solution_id)
    with LOCK:
        try:
            blocks = _read(path)
        except Unreadable:
            log.exception("자료 글 보관본을 읽지 못해 지운 자료의 글을 빼지 못했어요: %s", path)
            return
        if blocks.pop(file_id, None) is not None:
            _write(path, title, blocks)


def retitle(uploads_dir: Path, solution) -> None:
    """솔루션 이름을 바꾼 뒤 md 의 제목을 맞춘다."""
    path = path_of(uploads_dir, solution.id)
    with LOCK:
        try:
            blocks = _read(path)
            if blocks:
                _write(path, solution.name, blocks)
        except (Unreadable, OSError):
            log.exception("자료 글 보관본의 제목을 바꾸지 못했어요: %s", path)  # 이름은 이미 저장됐다
