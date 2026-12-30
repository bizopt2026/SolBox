"""올린 자료에서 뽑은 글의 보관본: 솔루션·사업 방향·과제마다 하나인 `자료글.md`. 원본과 같은 폴더(`uploads/solutions/<번호>/`,
`uploads/workspaces/<strategy|initiative>/<번호>/`)에 둔다 (사용자 결정 2026-12-30).

원본 파일은 PC 에 둔 뒤 문서 보안(DRM)이 걸려 다시 읽지 못할 수 있다. 그래서 처음 올릴 때 뽑은 글을 출처와 함께 여기에 남기고,
그 뒤로는 원본을 다시 읽지 않고 이 글을 쓴다. `knowledge/` 의 자료 사본은 이 글에서 만든다. 원본 옆(`uploads/`)에 두어
백업·복원·솔루션 삭제를 원본과 똑같이 따른다. 사람이 읽는 md 이면서 자료마다 표시 줄(`<!-- solbox:… -->`)로 나뉘어 다시 읽을 수 있다.

표시 줄이 깨져도 출처 줄의 자료 번호와 글자 수가 맞으면 그 자료의 글로 되찾는다. 그래도 누구 것인지 모르는 글은 지우지 않고
`자료글-못읽음-<시각>.md` 에 따로 남긴다. 지운 자료의 글은 지울 때 빼고, 그때 못 뺀 것은 서버를 시작할 때 `sweep` 이 정리한다."""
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
ASIDE_GLOB = "자료글-못읽음-*.md"
FOLDERS = {"solution": "solutions", "strategy": "workspaces/strategy", "initiative": "workspaces/initiative"}  # 자료가 붙는 대상 → `uploads/` 아래 폴더
LOCK = threading.RLock()  # 읽고-고쳐-쓰기 한 번에 하나 (서버는 한 프로세스)
_MARK = re.compile(r"^<!-- solbox:(?:(file|end) (\d+)|text) -->$", re.M)
_TITLE = re.compile(r"\A(?:# .*: 올린 자료에서 뽑은 글\n)?\n*(?:솔박스가 자료를 처음 올릴 때 뽑아 둔 글이에요\..*(?:\n|\Z))?")
_HEAD = re.compile(r"^## .*\n\n- 출처 파일: .* \(자료 (\d+)번, 보관 이름 .*\)\n(?:- .*\n)*?- 글자 수: (\d+)\n", re.M)
_COUNT = re.compile(r"^- 글자 수: \d+\n?", re.M)
_BROKEN = r"[^\n]{0,40}solbox[^\n]{0,40}"  # 깨진 표시 줄
_AFTER_HEAD = (re.compile(r"\n?" + _BROKEN + r"\n"), re.compile(r"\n?"))
_AFTER_TEXT = re.compile(r"\Z|\n(?=\n|\Z)|\n" + _BROKEN + r"(?=\n|\Z)")
_BARE_MARK = re.compile(r"^\W*solbox\W*(?:file|text|end)?[\W\d]*$", re.M)
_TRIES = 20  # Windows: 백신·백업이 파일을 잡고 있으면 읽기·바꿔 넣기·지우기가 잠깐 거절된다

Blocks = dict[int, tuple[str, str]]  # {자료 번호: (출처 글, 본문)}


class Unreadable(Exception):
    """보관본 자체를 읽을 수 없다 (DRM 이 걸렸거나 글이 아님). 덮어쓰지 않고 이름을 바꿔 남긴다."""


def folder_of(uploads_dir: Path, kind: str, number: int) -> Path:
    """올린 원본과 글 보관본이 함께 있는 폴더. `kind` 는 `FOLDERS` 의 솔루션·사업 방향·과제."""
    return Path(uploads_dir) / FOLDERS[kind] / str(number)


def folder_for(uploads_dir: Path, f) -> Path:
    """자료 행(`SolutionFile`·`WorkspaceFile`)의 폴더."""
    for kind in FOLDERS:
        if (number := getattr(f, f"{kind}_id", None)) is not None:
            return folder_of(uploads_dir, kind, number)
    raise ValueError(f"붙은 곳이 없는 자료: {type(f).__name__} {f.id}")


def _title_of(f) -> str:
    return f.solution.name if getattr(f, "solution_id", None) is not None else f.owner.title


def made_files(folder: Path) -> list[Path]:
    """이 폴더에서 앱이 만든 글 파일들 (올린 원본은 들지 않는다)."""
    return [p for p in (folder / FILE_NAME, folder / (FILE_NAME + ".tmp"), *sorted(folder.glob(ASIDE_GLOB))) if p.is_file()]


def _patient(work):
    for left in range(_TRIES, 0, -1):
        try:
            return work()
        except PermissionError:
            if left == 1:
                raise
            time.sleep(0.1)


def _escape(text: str) -> str:
    """본문 속의 표시 줄 모양이 구역을 끊지 않게 한다 (`_unescape` 로 그대로 돌아온다)."""
    return re.sub(r"<!-- solbox(\\*):", r"<!-- solbox\1\\:", text)


def _unescape(text: str) -> str:
    return re.sub(r"<!-- solbox(\\*)\\:", r"<!-- solbox\1:", text)


def _recover(gap: str, blocks: Blocks) -> str:
    """표시 줄이 깨진 곳에서 출처 줄(자료 번호·글자 수)이 본문 길이와 꼭 맞는 글을 `blocks` 에 되찾고, 나머지 글을 돌려준다."""
    kept, pos, at = [], 0, 0
    while m := _HEAD.search(gap, at):
        at = m.end()
        number, count = int(m[1]), int(m[2])
        if number in blocks:
            continue
        for before in _AFTER_HEAD:
            start = before.match(gap, m.end())
            if start is None or start.end() + count > len(gap):
                continue
            end = _AFTER_TEXT.match(gap, start.end() + count)
            if end is not None:
                blocks[number] = (m[0], _unescape(gap[start.end():start.end() + count]))
                kept.append(gap[pos:m.start()])
                pos = at = end.end()
                break
    kept.append(gap[pos:])
    return "\n".join(kept)


def _parse(content: str) -> tuple[Blocks, str]:
    """(자료마다의 글, 누구 것인지 모르는 나머지 글)."""
    blocks: Blocks = {}
    marks, gaps, pos, i = list(_MARK.finditer(content)), [], _TITLE.match(content).end(), 0
    while i + 2 < len(marks):
        a, b, c = marks[i:i + 3]
        if a[1] == "file" and b[1] is None and c[1] == "end" and a[2] == c[2] and int(a[2]) not in blocks:
            blocks[int(a[2])] = (content[a.end() + 1:b.start()], _unescape(content[b.end() + 1:c.start() - 1]))
            gaps.append(content[pos:a.start()])
            pos = c.end()
            i += 3
        else:
            i += 1
    gaps.append(content[pos:])
    rest = "\n".join(_recover(g, blocks) for g in gaps)
    return blocks, "" if not _BARE_MARK.sub("", rest).strip() else rest.strip("\n") + "\n"


def _content(path: Path) -> str:
    """md 의 글. 없으면 빈 글, 글로 읽을 수 없으면 Unreadable, 잠겨 있으면 OSError."""
    try:
        raw = _patient(path.read_bytes)
    except FileNotFoundError:
        return ""
    if any(raw.startswith(h) for h in DRM_HEADERS):
        raise Unreadable(f"DRM: {path}")
    try:
        return raw.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError as e:
        raise Unreadable(f"글이 아님: {path}") from e


def _read(path: Path) -> tuple[Blocks, str]:
    return _parse(_content(path))


def _render(title: str, blocks: Blocks) -> str:
    out = [f"# {title}: 올린 자료에서 뽑은 글", "",
           "솔박스가 자료를 처음 올릴 때 뽑아 둔 글이에요. 원본에 문서 보안(DRM)이 걸려도 AI 는 이 글을 읽어요. `<!-- solbox… -->` 줄은 지우지 마세요.", ""]
    for number in sorted(blocks):
        source, text = blocks[number]
        text = _escape(text)
        source = _COUNT.sub("", source).rstrip("\n") + f"\n- 글자 수: {len(text)}"  # 표시 줄이 깨졌을 때 글의 끝을 아는 데 쓴다
        out += [f"<!-- solbox:file {number} -->", source, "", "<!-- solbox:text -->", text, f"<!-- solbox:end {number} -->", ""]
    return "\n".join(out)


def _unlink(path: Path) -> None:
    _patient(lambda: path.unlink(missing_ok=True))


def _put(path: Path, content: str) -> None:
    """임시 파일에 다 쓴 뒤 바꿔 넣는다 (쓰다 멈춰도 옛 글이 남는다)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(FILE_NAME + ".tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        _patient(lambda: os.replace(tmp, path))
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _write(path: Path, title: str, blocks: Blocks) -> None:
    if blocks:
        _put(path, _render(title, blocks))
    else:
        _unlink(path)


def _aside_name(path: Path) -> Path:
    stamp, n = f"{datetime.now():%Y%m%d-%H%M%S}", 1
    aside = path.with_name(f"자료글-못읽음-{stamp}.md")
    while aside.exists():
        n += 1
        aside = path.with_name(f"자료글-못읽음-{stamp}-{n}.md")
    return aside


def _set_aside(path: Path, rest: str) -> None:
    aside = _aside_name(path)
    log.warning("자료 글 보관본의 표시 줄이 깨져 어느 자료 것인지 모르는 글을 따로 남겨요: %s", aside)
    _put(aside, rest)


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
    """자료 하나의 보관 글. 없거나 보관본을 글로 읽을 수 없으면 None (로그에 남긴다). 잠깐 잠긴 것 같은 OSError 는 "글이 없음" 과 다르므로 올린다."""
    path = folder_for(uploads_dir, f) / FILE_NAME
    with LOCK:
        try:
            found = _read(path)[0].get(f.id)
        except Unreadable:
            log.exception("자료 글 보관본을 읽지 못했어요: %s", path)
            return None
    return found[1] if found else None


def save(uploads_dir: Path, f, text: str, *, note: str = "글 뽑은 때") -> None:
    """자료 하나의 글을 그 대상의 md 에 넣는다 (있으면 바꾼다). 다른 자료의 글은 그대로다."""
    path = folder_for(uploads_dir, f) / FILE_NAME
    with LOCK:
        try:
            blocks, rest = _read(path)
        except Unreadable:
            aside = _aside_name(path)
            log.exception("자료 글 보관본을 읽을 수 없어 %s 로 옮기고 새로 만들어요", aside.name)
            _patient(lambda: os.replace(path, aside))
            blocks, rest = {}, ""
        blocks.pop(f.id, None)
        if rest:
            _set_aside(path, rest)
        blocks[f.id] = (_source(f, note), text.replace("\r\n", "\n"))
        _write(path, _title_of(f), blocks)


def remove(folder: Path, file_id: int, title: str) -> str:
    """지운 자료의 글을 뺀다. 남은 자료가 없으면 md 도 지운다. 돌려주는 값: `""`(다 지웠다), `"locked"`(파일이 잠겨 아직 남았다: 다음 시작 때
    `sweep` 이 지운다), `"unknown"`(누구 것인지 모르는 글이 남아 있어 그 안에 있을 수 있다)."""
    main = folder / FILE_NAME
    found = set()
    with LOCK:
        for path in [main, *sorted(folder.glob(ASIDE_GLOB))]:
            try:
                blocks, rest = _read(path)
                gone = blocks.pop(file_id, None) is not None
                if path == main:
                    if rest:
                        _set_aside(main, rest)
                    if gone or rest:
                        _write(main, title, blocks)
                elif gone:
                    _put_aside(path, title, blocks, rest)
                if rest:
                    found.add("unknown")
            except Unreadable:
                log.exception("자료 글 보관본을 읽지 못해 지운 자료의 글이 남았는지 확인하지 못했어요: %s", path)
                found.add("unknown")
            except OSError:
                log.exception("자료 글 보관본이 잠겨 지운 자료의 글을 빼지 못했어요 (다음 시작 때 지워요): %s", path)
                found.add("locked")
    return "locked" if "locked" in found else "unknown" if found else ""


def _put_aside(path: Path, title: str, blocks: Blocks, rest: str) -> None:
    if blocks:
        _put(path, _render(title, blocks) + "\n" + rest)
    elif rest:
        _put(path, rest)
    else:
        _unlink(path)


def numbers_in(folder: Path) -> set[int]:
    """앱이 만든 글 파일들에 적힌 자료 번호."""
    out: set[int] = set()
    with LOCK:
        for path in made_files(folder):
            try:
                out |= set(_read(path)[0])
            except Unreadable:
                continue
    return out


def sweep(folder: Path, title: str, live: set[int], deleted: set[int]) -> None:
    """서버를 시작할 때 솔루션·사업 방향·과제 하나의 글 파일을 정리한다: 지운 자료(`deleted`)의 글을 빼고, "못읽음" 파일에 섞인 살아 있는 자료(`live`)의 글은
    보관본으로 되돌린다. 어느 쪽도 아닌 번호와 누구 것인지 모르는 글은 그대로 둔다. 올린 원본은 건드리지 않는다."""
    main = folder / FILE_NAME
    with LOCK:
        _unlink(folder / (FILE_NAME + ".tmp"))  # 쓰다 멈춘 임시 파일
        try:
            content = _content(main)
            blocks, rest = _parse(content)
        except Unreadable:
            log.exception("자료 글 보관본을 읽지 못해 정리하지 못했어요: %s", main)
            return
        asides = sorted(folder.glob(ASIDE_GLOB))
        blocks = {n: b for n, b in blocks.items() if n not in deleted}
        later = []
        for path in asides:
            try:
                old, unknown = _read(path)
            except Unreadable:
                log.warning("읽을 수 없는 자료 글 파일이 남아 있어요: %s", path)
                continue
            left = {n: b for n, b in old.items() if n not in deleted}
            for n in [n for n in left if n in live]:
                if blocks.setdefault(n, left[n])[1] == left[n][1]:
                    del left[n]
            if left != old:
                later.append((path, left, unknown))
            if left or unknown:
                log.warning("어느 자료 것인지 모르는 글이 남아 있어요. 필요 없으면 직접 지워 주세요: %s", path)
        if rest:
            _set_aside(main, rest)
        if (_render(title, blocks) if blocks else "") != content:
            _write(main, title, blocks)
        for path, left, unknown in later:  # 되돌린 글을 보관본에 쓴 다음에 지운다
            _put_aside(path, title, left, unknown)


def drop_all(folder: Path) -> bool:
    """지운 솔루션·사업 방향·과제의 글 파일을 모두 지운다 (올린 원본은 건드리지 않는다). 하나라도 남으면 False."""
    with LOCK:
        for path in made_files(folder):
            try:
                _unlink(path)
            except OSError:
                log.exception("함께 지운 자료의 글을 지우지 못했어요 (다음 시작 때 다시 해요): %s", path)
        return not made_files(folder)


def retitle(folder: Path, title: str) -> None:
    """솔루션·사업 방향·과제의 이름을 바꾼 뒤 md 의 제목을 맞춘다."""
    path = folder / FILE_NAME
    with LOCK:
        try:
            blocks, rest = _read(path)
            if blocks and not rest:
                _write(path, title, blocks)
        except (Unreadable, OSError):
            log.exception("자료 글 보관본의 제목을 바꾸지 못했어요: %s", path)  # 이름은 이미 저장됐다
