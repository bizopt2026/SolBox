"""제안서 작성 지침(스킬) 파일 읽기 (제안서 스킬 1).

`app/ai/skills/<id>.md` 하나가 지침 하나다. 맨 위 머리말(앞뒤 `---`)에 `name`·`kind`·`when` 을 `키: 값` 줄로 적고, 그 아래가 본문이다.
코드와 함께 배포되는 앱 자원이라 `data_dir` 가 아니다. 머리말은 간단한 줄만 읽는다 (YAML 패키지를 쓰지 않는다).
잘못된 파일은 건너뛰고 경고를 남긴다: 지침 하나가 틀려도 제안서 만들기는 멈추지 않는다.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

SKILL_DIR = Path(__file__).parent / "skills"
MAX_BODY = 6000
KINDS = ("content", "design")
_NAME_RE = re.compile(r"^[a-z0-9-]+\.md$")
_REQUIRED = ("name", "kind", "when")


@dataclass(frozen=True)
class Skill:
    id: str
    name: str
    kind: str
    when: str
    body: str
    sections: tuple[str, ...] = ()  # 이 지침이 정한 덱 섹션 (머리말 `sections: A|B|C`, 제안서 스킬 3). 비면 기본 섹션


def _parse(path: Path) -> Skill:
    """파일 하나를 읽는다. 규칙을 어기면 `ValueError(이유)`."""
    text = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        raise ValueError("머리말(---)이 없습니다")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise ValueError("머리말이 닫히지 않았습니다") from None
    head: dict[str, str] = {}
    for line in lines[1:end]:
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise ValueError(f"머리말 줄을 읽을 수 없습니다: {line[:40]}")
        head[key.strip()] = value.strip()
    missing = [k for k in _REQUIRED if not head.get(k)]
    if missing:
        raise ValueError("머리말에 없는 값: " + ", ".join(missing))
    if head["kind"] not in KINDS:
        raise ValueError(f"kind 는 {'/'.join(KINDS)} 중 하나여야 합니다")
    body = "\n".join(lines[end + 1:]).strip()
    if not body:
        raise ValueError("본문이 비었습니다")
    if len(body) > MAX_BODY:
        raise ValueError(f"본문이 {MAX_BODY}자를 넘습니다")
    sections = tuple(x.strip() for x in head.get("sections", "").split("|") if x.strip())
    return Skill(id=path.stem, name=head["name"], kind=head["kind"], when=head["when"], body=body, sections=sections)


def load_skills(skill_dir: Path | None = None) -> tuple[list[Skill], list[str]]:
    """(id 순 지침 목록, 건너뛴 파일마다 "파일이름: 이유"). 폴더가 없으면 둘 다 빈 목록."""
    folder = SKILL_DIR if skill_dir is None else skill_dir
    if not folder.is_dir():
        return [], []
    found: list[Skill] = []
    problems: list[str] = []
    for path in sorted(folder.glob("*.md")):
        try:
            if not _NAME_RE.match(path.name):
                raise ValueError("파일 이름은 영문 소문자·숫자·- 만 씁니다")
            found.append(_parse(path))
        except (ValueError, OSError, UnicodeDecodeError) as e:
            problems.append(f"{path.name}: {e}")
            log.warning("작성 지침 파일을 건너뜁니다: %s: %s", path.name, e)
    return found, problems


def skills_by_id(ids: list[str], skill_dir: Path | None = None) -> list[Skill]:
    """주어진 id 순서대로, 지금 있는 지침만."""
    by_id = {s.id: s for s in load_skills(skill_dir)[0]}
    return [by_id[i] for i in ids if i in by_id]


def skills_section(found: list[Skill]) -> str:
    """프롬프트의 작성 지침 구역 글. 없으면 "(없음)"."""
    if not found:
        return "(없음)"
    return "\n\n".join(f"### {s.name}\n\n{s.body}" for s in found)
