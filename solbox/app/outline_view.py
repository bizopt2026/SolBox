"""구성안·제안 화면이 서버에서 만드는 작은 글 (새 모양 2027-01-01). AI 를 부르지 않고, 저장하지도 않는다.

- `strip`: 맨 위 "지금 할 일"(`next_step`)을 이 두 화면에 맞춘다. 세는 말은 "곳" 하나: 위 작은 글은 "5곳 가운데 2곳을 봤어요".
- `Guide`: 확인할 곳마다 모양 하나 (모양 규칙 7-10 가). 문장이 있으면 맞춰 보는 것(맞아요 / 고치기 / 이 문장 빼기), 그 말이 이 장에 없으면 비어 있는 것(적기 / 비워 두고 넘어가기). 권하는 자료는 그 말이 정말 든 것만 (`slide_match`), **보는 사람이 열 수 있는 것만**.
- `Marker`: 확인하지 않은 근거 없는 말을 장의 글에서도 표시한다 (물음표 동그라미, 물결 밑줄, "근거 없음").
- `Done`: 방금 누른 것 한 줄과 "되돌리기" (주소의 `did`)."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

from markupsafe import Markup, escape
from sqlalchemy.orm import Session

from app import checks, past_proposals, slide_edit, slide_match, slide_text
from app.korean import josa
from app.models import Proposal, User
from app.next_step import Action, NextStep, Say
from app.proposals import PAST_RESULT_CHECK, SECTION_MOVE_CHECK, SKILL_LEAK_CHECK, check_progress, handled, outline_is_legacy, outline_is_old, slide_check_state
from app.slide_text import Spot

NAME_MAX = 20  # 한 줄에 넣는 근거 이름의 길이 (넘으면 …)
REBUILD_ASK = "구성안을 다시 만들까요? 직접 고친 내용과 확인 표시는 없어져요."


# ---- 맨 위 지금 할 일 ----

def is_old_form(outline: dict | None) -> bool:
    """예전 양식으로 만든 구성안인가. 확인하기보다 다시 만들기를 먼저 권한다 (다시 만들면 확인 표시가 없어지므로)."""
    return outline_is_legacy(outline) or outline_is_old(outline)


def seen_text(outline: dict | None) -> str:
    """몇 곳을 봤는지 한 줄: "5곳 가운데 2곳을 봤어요", 다 봤으면 "5곳을 모두 봤어요 · 비워 둔 곳 1 · 고치거나 뺀 곳 2"."""
    n, slides = check_progress(outline), [s for s in (outline or {}).get("slides") or [] if isinstance(s, dict)]
    if n["left"] or not n["total"]:
        return f"{n['total']}곳 가운데 {n['done']}곳을 봤어요" if n["total"] else ""
    counts = (("비워 둔 곳", sum(len(left_blank(s)) for s in slides)), ("고치거나 뺀 곳", sum(handled(s) for s in slides)))
    return " · ".join([f"{n['total']}곳을 모두 봤어요", *(f"{name} {k}" for name, k in counts if k)])


LOOK_SAY = "맞는지 보고, 빈 곳은 적거나 비워 둬요."
CUT_HINT = "모르면 빼 두세요. 뺀 바로 뒤에는 되돌릴 수 있어요"


def how_to(line: Line | None) -> str:
    """지금 펴진 첫 확인할 곳에서 누를 것: 그 줄에 있는 버튼의 이름만 말한다."""
    if line is None:
        return '맞으면 "맞아요", 다르면 "고치기"를 눌러요.'
    if line.do:
        return line.do
    if line.shape == GONE:
        return '"넘어가기"를 눌러요.'
    if line.shape == BLANK:
        return f'알면 "{line.label}", 모르면 "비워 두고 넘어가기"를 눌러요.'
    return f"""맞으면 "맞아요", 다르면 "고치기"{'나 "이 문장 빼기"' if line.cut else ''}를 눌러요."""


def strip(ns: NextStep | None, p: Proposal, ai_off: bool = False, here: bool = False, say: str = "") -> NextStep | None:
    """제안 상세와 구성안 화면의 띠. 홈과 목록이 쓰는 할 일은 그대로이고, 이 두 화면에서만 작은 글과 버튼을 맞춘다. `here`: 확인할 곳이 이 화면에 이미 펴져 있다 (같은 곳으로 가는 큰 버튼을 두지 않는다). `say`: 그때 무엇을 누를지 (`how_to`)."""
    if ns is None:
        return None
    left = check_progress(p.outline)
    if ns.code not in ("check", "check_deck"):
        if not left["total"] or ns.code not in ("deck", "deliver", "no_opportunity", "done"):
            return ns
        blank = next((i for i, s in enumerate(p.outline["slides"]) if left_blank(s)), None)
        see = Action("비워 둔 곳 보기", f"/proposals/{p.id}/outline?open={blank}#slide-{blank}") if blank is not None and ns.code == "deck" else ns.secondary
        return replace(ns, when=seen_text(p.outline), secondary=see)
    if ns.code == "check" and is_old_form(p.outline) and not ai_off:
        again = Action("구성안 다시 만들기", f"/proposals/{p.id}#outline", post=f"/proposals/{p.id}/outline", ai=True, confirm=REBUILD_ASK)
        return replace(ns, text=Say("구성안을 다시 만들어요.", "예전 양식이라 새 모양과 그래프가 들어가지 않아요. 직접 고친 내용과 확인 표시는 없어져요."),
                       when="예전에 만든 구성안이에요", note="", primary=again, secondary=ns.primary)
    look = None if here else replace(ns.primary, label="남은 곳 보기")
    todo = Say(f"남은 {left['left']}곳을 봐요.", say if here and say else LOOK_SAY)
    if ns.code == "check_deck":  # PPT 는 이미 나왔다: 내려받기를 막지 않는다
        return replace(ns, text=todo, when=f"확인 안 한 {left['left']}곳이 들어 있어요", hue="check", note="", primary=look)
    build = ns.secondary and replace(ns.secondary, label=f"남겨 두고 {ns.secondary.label}", confirm=ns.secondary.confirm or f"확인 안 한 {left['left']}곳이 PPT에 들어가요. 그래도 만들까요?")  # 막지 않고 누른 그때 묻는다
    return replace(ns, text=todo, when=seen_text(p.outline), note="", primary=look, secondary=build)


def rebuilds_outline(ns: NextStep | None) -> bool:
    """띠의 큰 버튼이 이미 "구성안 다시 만들기" 인가 (같은 버튼을 또 두지 않게)."""
    return ns is not None and ns.primary is not None and ns.primary.post.endswith("/outline")


def open_count(slide: dict) -> int:
    """한 장에 남은 확인할 곳."""
    state = slide_check_state(slide)
    return state["evidence"] + state["decide"]


# ---- 확인할 곳 하나의 모양 (모양 규칙 7-10 가: 버튼이 곧 답) ----

MATCH, BLANK, WHOLE, GONE = "match", "blank", "whole", "gone"
ANSWERED = {MATCH: "맞다고 확인했어요", BLANK: "비워 뒀어요", WHOLE: "맞다고 확인했어요", GONE: "확인했어요"}
FILL_IT = "이 문장을 채워 주세요"
CAN_BE_BLANK = "아직 모르면 비워 두어도 PPT를 만들 수 있어요"
LEFT_BLANK_AS_IS = '지금은 "{}"로 적혀 있고, 비워 두면 그대로 나가요'
OTHER_SAY = '"{}" 이름이 있어 고객용 PPT에서 이 글이 빠져요. 이름을 빼고 다시 적어요'
OTHER_DO = '"고치기"를 눌러 이름을 빼고 다시 적어요.'
OURS_SAY = "이 제안이나 우리 회사의 이름이라 고객용 PPT에서 빠지지 않아요"
GONE_SAY = "글을 고쳐서 이 말은 이제 이 장에 없어요"
ASK_WHOLE = "아는 내용이 아니면 글을 고치세요"
_ASKS = re.compile(r"(?:여부|\?|나요|까요|는지)\s*[.?]?\s*$")
# 서버가 남긴 항목 가운데 자료와 맞춰 볼 것이 없는 것
_PLAIN = {
    SECTION_MOVE_CHECK: "앞뒤 장과 이야기가 이어지는지 보세요",
    SKILL_LEAK_CHECK: "지침 이름이면 글을 고쳐 지우세요",
    PAST_RESULT_CHECK: "그런 글이면 고치세요",
    checks.AUX_CHART_DROPPED_NOTE: "꼭 필요하면 글을 고쳐 넣으세요",
}


@dataclass(frozen=True)
class Line:
    """확인할 곳 하나: `head`(굵은 글) 아래 `name`(자료 이름, 링크) + `how`. `warn` 이면 아래 글이 주황.
    `what` 은 비어 있는 것의 이름, `label` 은 그것을 적는 버튼의 말. `edit` 은 그 자리에서 여는 칸에 넣어 둘 글 (None 이면 그 장의 글 고치기 전체로). `cut` 이면 "이 문장 빼기" 를 둔다."""
    shape: str
    head: str
    how: str = ""
    name: str = ""
    url: str = ""
    warn: bool = False
    what: str = ""
    label: str = ""
    edit: str | None = None
    cut: bool = False
    spot: Spot = Spot(slide_text.WHOLE)
    do: str = ""  # 무엇을 누를지가 보통과 다를 때

    @property
    def text(self) -> str:
        return f"{self.name}{self.how}"

    @property
    def done(self) -> str:
        return ANSWERED[self.shape]


def _short(name: str) -> str:
    return name if len(name) <= NAME_MAX else name[:NAME_MAX].rstrip() + "…"


def not_found(cut: bool) -> str:
    return f"어디서 나온 말인지 못 찾았어요. 아는 내용이 아니면 {'고치거나 빼세요' if cut else '고치세요'}"


class Guide:
    """한 화면에서 쓰는 확인할 곳들. 자료의 글은 필요할 때 한 번만 읽는다 (`slide_match.Records`)."""

    def __init__(self, db: Session, user: User | None, p: Proposal, src, knowledge_dir=None):
        self.src, self.records = src, slide_match.Records(db, user, p, knowledge_dir)
        self._db, self._p, self._others = db, p, None

    def _find(self, slide: dict, text: str) -> Spot:
        if not checks.is_other_record(text):
            return slide_text.find(slide, text)
        if self._others is None:
            self._others = past_proposals.names(self._db, self._p)
        return slide_text.find(slide, text, others=self._others)

    def line(self, text: str, slide: dict, sources: list[str]) -> Line:
        if text in _PLAIN:
            return Line(WHOLE, text, _PLAIN[text])
        spot = self._find(slide, text)
        if spot.kind == slide_text.GONE:
            return Line(GONE, text, OURS_SAY if checks.is_other_record(text) else GONE_SAY, spot=spot)
        place = slide_edit.find(slide, spot.at, spot.piece) if spot.piece else None
        edit, cut = (place[1], slide_edit.can_cut(slide, *place)) if place is not None else (None, False)
        if spot.kind == slide_text.MISSING:
            return self._blank(text, spot, edit, cut)
        if checks.is_other_record(text):
            say = OTHER_SAY.format(checks.other_record_name(text))
            return Line(MATCH, f'"{spot.text}"', say, warn=True, edit=edit, cut=cut, spot=spot, do=OTHER_DO) if spot.piece else Line(WHOLE, say, warn=True, spot=spot, do=OTHER_DO)
        if spot.kind == slide_text.WHOLE:
            named = self._named(text, sources)
            return Line(WHOLE, text, "의 원문을 열어 이 장의 내용과 같은지 보세요", *named, spot=spot) if named else Line(WHOLE, text, ASK_WHOLE, warn=True, spot=spot)
        asked = [n.strip() for n in text.partition(":")[2].split(",")] if text.startswith(checks.NUMBER_UNVERIFIED) else ()
        claim = slide_match.claim(spot.piece, asked)
        found = self.records.where(claim, self._open(sources))
        head = f'"{spot.text}"'
        if found is None:
            return Line(MATCH, head, not_found(cut), warn=True, edit=edit, cut=cut, spot=spot)
        return Line(MATCH, head, f"에 같은 {josa(claim.what, '이/가')} 있어요. 열어서 맞는지 보세요", _short(found[0]), found[1], edit=edit, cut=cut, spot=spot)

    def _blank(self, text: str, spot: Spot, edit: str | None, cut: bool) -> Line:
        said, how = slide_text.body(text), CAN_BE_BLANK
        if asks(text):  # 묻는 말: 답이 비어 있다
            what, head, label = said, f'"{said}"의 답이 비어 있어요', "답 적기"
        elif spot.text:
            what, label, head = spot.text, f"{spot.text} 적기", f"{josa(spot.text, '이/가')} {'빠졌어요' if slide_text.dropped_from(text) else '비어 있어요'}"
        elif slide_text.dropped_from(text):
            what = slide_text.dropped_from(text)
            head, label = f"빠진 것: {what}", "빠진 것 적기"
        else:  # 이름을 깔끔하게 만들 수 없다: 원래 문장을 그대로 보인다
            what, head, label, how = said, f'"{said}"', "이 문장 채우기", f"{FILL_IT}. {CAN_BE_BLANK}"
        return Line(BLANK, head, LEFT_BLANK_AS_IS.format(slide_text.clip(spot.piece, [])) if spot.piece else how, what=what, label=label, edit=edit or "", cut=cut, spot=spot)

    def _open(self, sources: list[str]) -> list[tuple[str, str, str]]:
        """이 장의 출처 가운데 보는 사람이 열 수 있는 것 [(이름, 주소, 경로)]."""
        seen = [(d["label"], d["url"], path) for d, path in ((self.src(path), path) for path in sources) if d.get("url") and not d.get("restricted")]
        return [(re.split(r" \(| · ", label)[0].strip() or label, url, path) for label, url, path in seen]  # 괄호와 날짜는 뺀 이름. 자세한 것은 링크와 출처 줄이 말한다

    def _named(self, text: str, sources: list[str]) -> tuple[str, str] | None:
        """장 전체를 볼 때: 그 글에 이름이 적힌 자료, 없으면 이 장의 하나뿐인 자료. 근거가 없거나 적힌 출처를 찾지 못한 항목이면 다른 자료를 대지 않는다."""
        if text.startswith(checks.NO_EVIDENCE) or checks.is_source_unverified(text):
            return None
        seen = self._open(sources)
        named = next((x for x in sorted(seen, key=lambda x: -len(x[0])) if len(x[0]) > 1 and x[0] in text), None) or (seen[0] if len(seen) == len(sources) == 1 else None)
        return (_short(named[0]), named[1]) if named is not None else None


def asks(text: str) -> bool:
    """답을 적어야 하는 물음인가."""
    return bool(_ASKS.search(slide_text.body(text)))


def still_there(slide: dict, text: str, typed: str = "", others=None) -> bool:
    """문장 하나를 고치거나 뺀 뒤에도 이 항목이 가리키는 다른 문장이 남았는가: 출처에 없는 숫자가 여러 곳에 적힌 때. 방금 적은 글은 세지 않는다.
    다른 기록의 이름은 방금 적은 글에 있어도 남은 것이다."""
    if checks.is_other_record(text):
        return slide_text.find(slide, text, others=others).kind != slide_text.GONE
    if not (text.startswith(checks.NUMBER_UNVERIFIED) or checks.is_price_mixed(text)):
        return False
    spot = slide_text.find(slide, text)
    return spot.kind == slide_text.FOUND and not (typed and spot.piece in typed)


def left_blank(slide: dict) -> list[str]:
    """한 장에서 비워 두고 넘어간 항목: 확인했는데 그 말이 이 장에 없는 것. 따로 저장하지 않고 지금 글로 안다."""
    checked = set(slide.get("checked") or [])
    return [g[0] for g in slide_text.groups(slide) if g[0] in checked and g[0] not in _PLAIN and slide_text.find(slide, g[0]).kind == slide_text.MISSING]


# ---- 근거 없는 말 표시 ----

def unsupported(text: str) -> bool:
    """근거를 찾지 못한 말인가: 근거 문제와, 출처에서 확인되지 않은 숫자·효과·가격."""
    return checks.check_kind(text) == "evidence" or str(text or "").startswith((checks.NUMBER_UNVERIFIED, checks.EFFECT_UNVERIFIED, checks.PRICE_MIXED))


def _wanted(text: str) -> tuple[str, set[str]]:
    """표시할 것: (그대로 찾을 글, 그 글이 없을 때 찾을 숫자들)."""
    if text.startswith(checks.NUMBER_UNVERIFIED):
        return "", {n.strip() for n in text.partition(":")[2].split(",") if n.strip()}
    if checks.is_price_mixed(text):  # 금액을 숫자 하나로 바꾸어 적은 글이다: 그대로 없으면 그 숫자를 찾는다
        value = checks.price_mixed_value(text)
        return value, set(re.findall(r"\d+(?:\.\d+)?", value.replace(",", "")))
    return slide_text.body(text), set()


class Marker:
    """한 장의 글을 그릴 때 쓴다: 확인하지 않은 근거 없는 말이 그 글에 있으면 표시한다. 나머지 글은 그대로 (HTML 은 막는다)."""

    def __init__(self, open_checks: list[str], spots: dict[str, str] | None = None):
        """`spots` 는 {칸의 원글: 자리 이름}: 그 글이 처음 그려지는 곳에 "이 장에서 보기" 가 가리킬 자리를 만든다."""
        self._spots = dict(spots or {})
        self._wanted = [_wanted(text) for text in open_checks if unsupported(text)]

    def __call__(self, text) -> Markup:
        text = "" if text is None else str(text)
        anchor = self._spots.pop(text, None)
        return Markup('<span class="at" id="%s">%s</span>') % (anchor, self._marked(text)) if anchor else self._marked(text)

    def drew(self, anchor: str) -> bool:
        """그 자리가 화면에 그려졌나. 장의 모양 때문에 그리지 않는 칸의 글이면 "이 장에서 보기" 를 두지 않는다."""
        return anchor not in self._spots.values()

    def _marked(self, text: str) -> Markup:
        spans: list[tuple[int, int]] = []
        for said, numbers in self._wanted:
            exact = [m.span() for m in re.finditer(re.escape(said), text)] if len(said) > 1 else []
            spans += exact or slide_text.number_spans(text, numbers)
        out, at = Markup(""), 0
        for start, end in sorted(spans, key=lambda x: (x[0], -x[1])):
            if start < at:  # 이미 표시한 글 안
                continue
            out += escape(text[at:start]) + Markup('<span class="unsourced">%s</span> <b class="no-src">근거 없음</b>') % text[start:end]
            at = end
        return out + escape(text[at:])


def noted(text: str, line: Line | None) -> str:
    """굵은 글 밑에 작게 남길 원래 항목의 글 (없으면 빈 글). 문장을 보일 때는 사람이 답할 것이 적힌 글이거나 한 항목이 여러 문장을 가리킬 때: 시스템이 붙인 말은 "근거 없음" 표시가 대신한다.
    비어 있는 것은 이름이 확실하지 않으면 굵은 글이 이미 원래 글이다. 서버가 뺀 것이면 왜 뺐는지 적힌 원래 글을 보인다."""
    if line is None:
        return ""
    if line.shape == MATCH:
        return text if line.spot.text != text and not checks.is_other_record(text) and (line.spot.more or not unsupported(text) or checks.is_price_mixed(text)) else ""
    if line.shape == BLANK and not asks(text):
        said = slide_text.body(text)
        return f'원래 글: "{said}"' if line.what != said and slide_text.dropped_from(text) else ""
    return ""


def notes(texts: list[str], line: Line | None) -> list[str]:
    """한 줄 밑에 작게 남길 글들. 여러 항목을 한 줄로 묶었으면 그 글을 모두 보인다: 보지 않은 항목이 함께 확인되지 않게."""
    if len(texts) < 2:
        return [n for t in texts if (n := noted(t, line))]
    shown = (line.spot.text, line.what) if line is not None else ()
    return [t for t in dict.fromkeys(texts) if t not in shown]


# ---- 방금 한 일 한 줄 ----

@dataclass(frozen=True)
class Done:
    """`index` 장 아래에 보이는 한 줄. `action` 이 있으면 "되돌리기" 폼을 함께 둔다 (`fields` 는 숨은 값, `check` 는 확인을 되돌리는 폼인가)."""
    index: int
    text: str
    action: str = ""
    fields: tuple[tuple[str, str], ...] = ()
    check: bool = False


ACTS = {"fix": "고쳤어요", "cut": "뺐어요", "add": "적었어요"}


UNDO_LATE = "그사이 구성안이 바뀌어 되돌릴 수 없어요"


def stamp(p: Proposal) -> str:
    """저장 시각을 주소에 넣는 꼴."""
    return p.outline_updated_at.strftime("%Y%m%d%H%M%S%f") if p.outline_updated_at is not None else ""


def done(p: Proposal, did: str) -> Done | None:
    """주소의 `did` 를 지금 값으로 확인해 한 줄로 만든다: `2.0.<저장 시각>` = 2번 장의 첫 확인할 곳까지 다 봄, `2.cut.…`·`2.fix.…`·`2.add.…` = 문장 하나를 빼고 고치고 적음, `3.up.…`·`3.down.…` = 옮겨 온 장.
    그 뒤에 누가 또 저장했으면(저장 시각이 다르면) 되돌리기를 두지 않고 그렇다고 말한다: 장의 차례나 글이 달라져 엉뚱한 것을 되돌린다. 받는 쪽도 폼의 `at` 으로 다시 본다.
    남은 곳이 있는 장에서 맞다고 누른 것은 그 줄에 "되돌리기" 가 있으므로 여기 오지 않는다. 지금 값과 맞지 않으면 None."""
    raw, _, rest = did.partition(".")
    what, _, at = rest.partition(".")
    slides, now = (p.outline or {}).get("slides") or [], stamp(p)
    if not (raw.isascii() and raw.isdigit() and len(raw) <= 3) or int(raw) >= len(slides) or not (at.isascii() and at.isdigit()) or len(at) != len(now) or at > now:
        return None
    if what not in ("up", "down", *ACTS) and not (what.isascii() and what.isdigit() and len(what) <= 3):
        return None
    i, base = int(raw), f"/proposals/{p.id}/outline/slides/{int(raw)}"
    if at != now:
        return Done(i, UNDO_LATE)
    seen = (("undo", "1"), ("at", p.outline_updated_at.isoformat()))
    if what in ("up", "down"):
        return Done(i, f"{i + 1}번째로 옮겼어요", f"{base}/move", (("dir", "down" if what == "up" else "up"), *seen)) if i else None
    seen_all = slide_check_state(slides[i])["level"] == "clear"
    say = f"{i + 1}장을 다 봤어요"
    if what in ACTS:
        undo = p.outline.get("slide_undo") or {}
        if undo.get("index") != i or undo.get("act") != what:
            return None
        return Done(i, ACTS[what] + (f". {say}" if seen_all else ""), f"{base}/undo", seen, True)
    notes = [t for t in slides[i].get("needs_check") or [] if isinstance(t, str)]
    if not notes or not seen_all or int(what) >= len(notes):
        return None
    return Done(i, say, f"{base}/check", (("item", what), ("text", notes[int(what)]), ("done", "0"), *seen), True)
