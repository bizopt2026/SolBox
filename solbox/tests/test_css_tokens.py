"""화면 값은 맨 위 토큰으로만 (2027-01-01): 색·글자·간격을 한 곳에서 바꾸면 모든 화면이 함께 바뀌게."""
import re

import pytest

from tests.css_tokens import APP_CSS, body, differences, resolved, tokens

CSS = APP_CSS.read_text(encoding="utf-8")
KINDS = {  # 칸: 그 칸에 쓰는 토큰 이름의 꼴
    r"(?:margin|padding|gap|row-gap|column-gap)(?:-\w+)*": r"--s\d+", r"font-size": r"--fs-\w+", r"font-weight": r"--fw-\w+",
    r"border(?:-\w+)*-radius": r"--r(?:-\w+)?",
}


def _declared(prop):
    """(칸, 값) 가운데 셈(calc·max)이 아닌 것."""
    for name, value in re.findall(rf"(?<![\w-])({prop}): ([^;{{}}]+)", body(CSS)):
        if "(" not in re.sub(r"var\(--[\w-]+\)", "", value):
            yield name, value.strip()


@pytest.mark.parametrize("prop, family", KINDS.items())
def test_a_value_with_a_token_is_written_as_the_token(prop, family):
    have = {v for k, v in tokens(CSS).items() if re.fullmatch(family, k)}
    raw = sorted({f"{name}: {value}" for name, value in _declared(prop) for word in value.split() if word in have})
    assert raw == [], "같은 값의 토큰이 app.css 맨 위에 있어요"


def test_colours_live_only_at_the_top():
    left = re.findall(r"#[0-9a-fA-F]{3,8}\b|(?:rgb|hsl)a?\([^)]*\)", body(CSS))
    assert set(left) <= {"#000"}  # 가로로 밀리는 줄의 가림(mask)은 색이 아니라 "보임"이다


def test_every_token_used_is_defined():
    text = body(CSS)
    known = set(tokens(CSS)) | set(re.findall(r"(--[\w-]+):", text))
    used = set(re.findall(r"var\((--[\w-]+)", CSS))
    assert used <= known, used - known
    assert not re.search(r"var\(--(?:s\d+|fs-(?!do\b)|fw-|r\)|r-|shadow)", resolved())  # 값으로 끝까지 풀린다 (폭마다 값이 다른 --fs-do 는 이름으로 남는다)


def test_reports_file_uses_the_same_colours():
    """업무 보고 파일은 혼자 열려야 해서 색을 따로 갖고 있다: 값은 앱과 같아야 한다."""
    root = re.search(r":root\{(.*?)\}", (APP_CSS.parent.parent / "templates/reports/_export.html").read_text(encoding="utf-8"), re.S).group(1)
    ours, app = dict(re.findall(r"--([\w-]+):(#[0-9a-f]+)", root)), tokens(CSS)
    names = {"paper": "surface", "ink2": "ink-2", "ink3": "ink-3"}
    full = lambda v: "#" + "".join(c * 2 for c in v[1:]) if len(v) == 4 else v
    assert ours and {k: full(v) for k, v in ours.items()} == {k: app[f"--{names.get(k, k)}"] for k in ours}


def test_the_comparison_sees_a_changed_value_and_ignores_a_renamed_one():
    old = ":root {\n  --s1: 4px;\n}\n.a { gap: 4px; margin: 0 8px; }"
    assert differences(old, ":root {\n  --s1: 4px; --s2: 8px;\n}\n.a { gap: var(--s1); margin: 0 var(--s2); }") == []
    assert differences(old, ":root {\n  --s1: 5px;\n}\n.a { gap: var(--s1); margin: 0 8px; }")
    assert differences(old, ":root {\n  --s1: 4px;\n}\n.a { gap: 4px; margin: 0 9px; }")
