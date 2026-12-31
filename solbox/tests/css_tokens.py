"""app.css 의 토큰을 값으로 풀어 보는 도구 (2027-01-01).

- 시험: `resolved()` 로 "이 칸의 높이는 44px" 같은 뜻을 토큰 이름과 상관없이 본다.
- 모양을 그대로 두는 정리의 확인: `python -m tests.css_tokens 옛.css 새.css` 가 규칙 하나하나를 값으로 풀어 견주고, 다른 줄을 적는다 (같으면 아무 줄도 없고 0 으로 끝난다)."""
from __future__ import annotations

import re
import sys
from pathlib import Path

APP_CSS = Path(__file__).parent.parent / "app/static/app.css"
_ROOT = re.compile(r":root \{(.*?)\n\}", re.S)
_VAR = re.compile(r"var\((--[\w-]+)(?:,\s*[^()]*)?\)")


def bare(css: str) -> str:
    """주석을 뺀 글."""
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def tokens(css: str) -> dict[str, str]:
    """맨 위 `:root` 의 토큰 {이름: 적힌 값}."""
    return {k: v.strip() for k, v in re.findall(r"(--[\w-]+):\s*([^;]+);", _ROOT.search(bare(css)).group(1))}


def body(css: str) -> str:
    """토큰 구역(맨 위 `:root`)을 뺀 규칙들."""
    text = bare(css)
    m = _ROOT.search(text)
    return text[:m.start()] + text[m.end():]


def resolved(css: str | None = None) -> str:
    """토큰을 값으로 바꾼 규칙들. 화면 폭이나 자리에 따라 값이 바뀌는 변수(`--top-h` 등)는 이름 그대로 둔다."""
    css = APP_CSS.read_text(encoding="utf-8") if css is None else css
    return expand(body(css), css)


def expand(text: str, css: str | None = None) -> str:
    """app.css 의 한 조각에서 토큰을 값으로 바꾼다."""
    css = APP_CSS.read_text(encoding="utf-8") if css is None else css
    names, local = tokens(css), set(re.findall(r"(--[\w-]+):", body(css)))
    for _ in range(6):  # 토큰이 토큰을 가리킬 수 있다 (--gap → --s4)
        text = _VAR.sub(lambda m: names[m[1]] if m[1] in names and m[1] not in local else m[0], text)
    return text


def rules(css: str) -> list[str]:
    """값으로 푼 규칙을 한 줄에 하나씩 (빈칸을 고른다)."""
    return [" ".join(x.split()) for x in re.split(r"(?<=[{};])", resolved(css)) if x.strip()]


def differences(old: str, new: str) -> list[str]:
    a, b = rules(old), rules(new)
    out = [f"{i}: {x}  →  {y}" for i, (x, y) in enumerate(zip(a, b)) if x != y]
    if len(a) != len(b):
        out.append(f"규칙 조각 수가 다르다: {len(a)} → {len(b)}")
    before, after = tokens(old), tokens(new)
    out += [f"토큰 {k}: {v} → {after.get(k)}" for k, v in before.items() if after.get(k) != v]
    return out


if __name__ == "__main__":
    found = differences(*(Path(p).read_text(encoding="utf-8") for p in sys.argv[1:3]))
    print("\n".join(found[:200]))
    sys.exit(1 if found else 0)
