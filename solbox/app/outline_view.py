"""구성안·제안 화면이 서버에서 만드는 작은 글 (새 모양 2027-01-01). AI 를 부르지 않고, 저장하지도 않는다.

- `strip`: 맨 위 "지금 할 일"(`next_step`)을 이 두 화면에 맞춘다. 세는 말은 "곳" 하나: 위 작은 글은 "3/8 확인함".
- `Guide`: 확인할 곳마다 그 말이 든 이 장의 문장과 "무엇을 무엇과 맞춰 보세요" 한 줄 (문장은 `slide_text.find`). 근거 이름은 **보는 사람이 열 수 있는 것만** 쓰고, 없으면 정해 둔 글을 쓴다.
- `Marker`: 확인하지 않은 근거 없는 말을 장의 글에서도 표시한다 (물음표 동그라미, 물결 밑줄, "근거 없음").
- `Done`: 방금 누른 것 한 줄과 "되돌리기" (주소의 `did`)."""
from __future__ import annotations

import re
from dataclasses import dataclass, replace

from markupsafe import Markup, escape
from sqlalchemy.orm import Session

from app import candidates, checks, contact_history, opportunities, slide_text
from app.korean import josa
from app.models import Customer, Proposal, User
from app.next_step import Action, NextStep, Say
from app.proposals import PAST_RESULT_CHECK, SECTION_MOVE_CHECK, SKILL_LEAK_CHECK, check_progress, outline_is_legacy, outline_is_old, slide_check_state
from app.slide_text import Spot

NAME_MAX = 20  # 한 줄에 넣는 근거 이름의 길이 (넘으면 …)
REBUILD_ASK = "구성안을 다시 만들까요? 직접 고친 내용과 확인 표시는 없어져요."


# ---- 맨 위 지금 할 일 ----

def is_old_form(outline: dict | None) -> bool:
    """예전 양식으로 만든 구성안인가. 확인하기보다 다시 만들기를 먼저 권한다 (다시 만들면 확인 표시가 없어지므로)."""
    return outline_is_legacy(outline) or outline_is_old(outline)


def strip(ns: NextStep | None, p: Proposal, ai_off: bool = False) -> NextStep | None:
    """제안 상세와 구성안 화면의 띠. 홈과 목록이 쓰는 할 일은 그대로이고, 이 두 화면에서만 작은 글과 버튼을 맞춘다."""
    if ns is None:
        return None
    if ns.code == "pick":  # 방향마다 "이 방향 고르기" 가 있다: 큰 버튼을 또 두지 않는다
        return replace(ns, primary=None)
    if ns.code != "check":
        return ns
    if is_old_form(p.outline) and not ai_off:
        again = Action("구성안 다시 만들기", f"/proposals/{p.id}#outline", post=f"/proposals/{p.id}/outline", ai=True, confirm=REBUILD_ASK)
        return replace(ns, text=Say("구성안을 다시 만들어요.", "예전 양식이라 새 모양과 그래프가 들어가지 않아요. 직접 고친 내용과 확인 표시는 없어져요."),
                       when="예전에 만든 구성안이에요", note="", primary=again, secondary=ns.primary)
    left = check_progress(p.outline)
    build = ns.secondary and replace(ns.secondary, confirm=ns.secondary.confirm or f"확인 안 한 {left['left']}곳이 PPT에 들어가요. 그래도 만들까요?")  # 막지 않고 누른 그때 묻는다
    return replace(ns, text=Say(ns.parts[0] + ".", f"다 보면 PPT를 {'다시 ' if p.deck_name else ''}만들어요."), when=left["text"], note="", secondary=build)


def rebuilds_outline(ns: NextStep | None) -> bool:
    """띠의 큰 버튼이 이미 "구성안 다시 만들기" 인가 (같은 버튼을 또 두지 않게)."""
    return ns is not None and ns.primary is not None and ns.primary.post.endswith("/outline")


def open_count(slide: dict) -> int:
    """한 장에 남은 확인할 곳."""
    state = slide_check_state(slide)
    return state["evidence"] + state["decide"]


# ---- 무엇을 보고 맞다고 할지 ----

_MONEY = re.compile(r"\d[\d,.]*\s*[천백만억]*\s*(?:원|억)|금액|가격|예산|비용|단가|요금")
_FIGURE = re.compile(r"\d[\d,.]*\s*[천백만억]*\s*(?:%|kW|kWh|MW|대|곳|면|개|명|건|배)|수치|숫자|비율|\w률|수량")
_DATE = re.compile(r"\d\s*(?:년|월|일|주)|까지|날짜|일정|기간|시기")
_RULE = re.compile(r"(?<!방)법|조례|지원|의무|규정|제도")
_CASE = re.compile(r"사례|도입|설치한")
_ASKS = re.compile(r"(?:여부|확인|\?|나요|까요)\s*[.?]?\s*$")
LOOK_FOR = (("money", _MONEY, "금액"), ("figure", _FIGURE, "숫자"), ("date", _DATE, "날짜"), ("rule", _RULE, "제도 이름과 해당 여부"), ("case", _CASE, "사례의 이름과 결과"))
SAME = ("same", "같은 내용")
NOT_FOUND = "근거를 못 찾았어요. 아는 사람에게 물어보고, 모르면 이 글을 빼세요"
ASK_CUSTOMER = "고객에게 물어 답을 확인해 보세요"
GONE = "이 글은 이제 이 장에 없어요. 그대로 체크하면 돼요"
IF_NEEDED = "꼭 필요하면 글을 고쳐 넣고, 아니면 체크해요"
FIX_LINE, FIX_TEXT = "이 말 고치기", "글 고치기"
# 서버가 남긴 항목 가운데 자료와 맞춰 볼 것이 없는 것
_PLAIN = {
    SECTION_MOVE_CHECK: ("앞뒤 장과 이야기가 이어지는지 보고 맞으면 체크해요", ""),
    SKILL_LEAK_CHECK: ("지침 이름이면 지우고, 고객에게 할 말이면 체크해요", FIX_TEXT),
    PAST_RESULT_CHECK: ("그런 글이면 고치고, 아니면 체크해요", FIX_TEXT),
    checks.AUX_CHART_DROPPED_NOTE: (IF_NEEDED, FIX_TEXT),
}


@dataclass(frozen=True)
class Line:
    """한 줄: `before` + 근거 이름(링크) + `after`. `fix` 는 함께 두는 고치기 버튼의 말. `spot` 은 이 항목이 가리키는 이 장의 글 (`slide_text.find`)."""
    after: str
    name: str = ""
    url: str = ""
    before: str = ""
    fix: str = ""
    spot: Spot = Spot(slide_text.WHOLE)

    @property
    def text(self) -> str:
        return f"{self.before}{self.name}{self.after}"

    @property
    def sentence(self) -> str:
        """체크 옆에 보일 문장 (찾았을 때만)."""
        return self.spot.text if self.spot.kind == slide_text.FOUND else ""


def _short(name: str) -> str:
    return name if len(name) <= NAME_MAX else name[:NAME_MAX].rstrip() + "…"


def _with(word: str, pair: str) -> str:
    """`word` 뒤에 붙일 조사만. 줄임표와 마침표는 떼고 앞 글자로 고른다."""
    bare = word.rstrip("… .!?") or word
    return josa(bare, pair)[len(bare):]


def look_for(text: str, sentence: str = "") -> tuple[str, str]:
    """(종류, 맞출 것). 이 장의 문장에 든 글자로 고르고, 문장으로 모르면 항목의 글로 고른다."""
    for said in (sentence, slide_text.body(text)):
        found = next(((code, word) for code, pattern, word in LOOK_FOR if said and pattern.search(said)), None)
        if found is not None:
            return found
    return ("figure", "숫자") if text.strip().startswith(checks.NUMBER_UNVERIFIED) else SAME


class Guide:
    """한 화면에서 쓰는 한 줄 만들기. 기본 근거(영업기회, 솔루션, 고객 활동 기록)는 필요할 때 한 번만 읽는다."""

    def __init__(self, db: Session, user: User | None, p: Proposal, src):
        self.db, self.user, self.p, self.src = db, user, p, src
        self._known: dict[str, object] = {}

    def line(self, text: str, slide: dict, sources: list[str]) -> Line:
        if text in _PLAIN:
            return Line(_PLAIN[text][0], fix=_PLAIN[text][1])
        spot = slide_text.find(slide, text)
        if spot.kind == slide_text.GONE:
            return Line(GONE, spot=spot)
        if spot.kind == slide_text.MISSING and "빠진 " in text or "강조하지 않았어요" in text:
            return Line(IF_NEEDED, before=f"이 장에 {josa(spot.text, '이/가')} 없어요. ", fix=FIX_TEXT, spot=spot)
        code, want = look_for(text, spot.text if spot.kind == slide_text.FOUND else "")
        found, asks = self._named(text, sources), bool(_ASKS.search(slide_text.body(text)))
        if spot.kind == slide_text.MISSING:
            before, found = f"이 장에 {spot.text}{_with(spot.text, '이/가')} 아직 없어요. ", found or (None if asks else self._default(code))
            return Line("에서 찾아 적어요", *found, before, FIX_TEXT, spot) if found else Line("고객에게 물어 적어요" if asks else "아는 사람에게 물어 적어요", before=before, fix=FIX_TEXT, spot=spot)
        if asks:  # 묻는 말: 답을 알면 된다. 이 장의 자료가 없으면 고객에게 묻는다
            return Line(f"{_with(found[0], '을/를')} 보고 답을 확인해 보세요", *found, spot=spot) if found else Line(ASK_CUSTOMER, spot=spot)
        if checks.is_source_unverified(text):  # 적힌 출처가 없는 자료다: 다른 자료와 맞춰 보라고 하지 않는다
            return Line(NOT_FOUND, fix=FIX_LINE, spot=spot)
        if found is None and (compare := self._compare(code)) is not None:
            return replace(compare, spot=spot)
        found = found or self._default(code)
        if found is None:
            return Line(NOT_FOUND, fix=FIX_LINE, spot=spot)
        return Line(f"의 {josa(want, '와/과')} 맞춰 보세요", *found, f'이 장의 "{spot.text}"{_with(spot.text, "을/를")} ', spot=spot)

    def _named(self, text: str, sources: list[str]) -> tuple[str, str] | None:
        """그 글에 이름이 적힌 자료, 없으면 이 장의 하나뿐인 자료. 보는 사람이 열 수 없는 자료는 없는 것으로 본다."""
        seen = [(d["label"], d["url"]) for d in (self.src(path) for path in sources) if d.get("url") and not d.get("restricted")]
        seen = [(re.split(r" \(| · ", label)[0].strip() or label, url) for label, url in seen]  # 괄호와 날짜는 뺀 이름. 자세한 것은 링크와 출처 줄이 말한다
        named = next((x for x in sorted(seen, key=lambda x: -len(x[0])) if len(x[0]) > 1 and x[0] in text), None) or (seen[0] if len(seen) == len(sources) == 1 else None)
        return (_short(named[0]), named[1]) if named is not None else None

    def _once(self, key: str, read):
        if key not in self._known:
            self._known[key] = read()
        return self._known[key]

    def _compare(self, code: str) -> Line | None:
        """금액과 날짜는 영업기회에 적힌 값과 견준다 (볼 수 있는 영업기회에 그 값이 있을 때)."""
        if code not in ("money", "date"):
            return None
        opp = self._once("opp", lambda: opportunities.proposal_opportunity(self.db, self.user, self.p))
        if opp is None or not (opp.amount if code == "money" else opp.expected_close):
            return None
        return Line(f"의 {'예상 금액' if code == 'money' else '예상 수주일'}과 견줘 봐요. 다르면 고쳐요", "영업기회", f"/opportunities/{opp.id}")

    def _default(self, code: str) -> tuple[str, str] | None:
        if code == "case":
            solution = next((s for s in self.p.solutions if not candidates.is_candidate(s)), None)
            return (_short(f"{solution.name} 자료"), f"/solutions/{solution.id}") if solution is not None else None
        return self._once("activity", self._latest_activity) if code == SAME[0] else None

    def _latest_activity(self) -> tuple[str, str] | None:
        customer = self.db.get(Customer, self.p.customer_id) if self.p.customer_id is not None else None
        rows = contact_history.history(self.db, customer, limit=1)[0] if customer is not None else []
        return (_short(rows[0].activity.title or "가장 최근 활동 기록"), f"/activities/{rows[0].activity.id}") if rows else None


# ---- 근거 없는 말 표시 ----

def unsupported(text: str) -> bool:
    """근거를 찾지 못한 말인가: 근거 문제와, 출처에서 확인되지 않은 숫자·효과·가격."""
    return checks.check_kind(text) == "evidence" or str(text or "").startswith((checks.NUMBER_UNVERIFIED, checks.EFFECT_UNVERIFIED, checks.PRICE_MIXED))


def _patterns(text: str) -> list[str]:
    if text.startswith(checks.NUMBER_UNVERIFIED):  # 숫자는 쉼표를 떼고 적혀 있다: 글에서는 쉼표와 뒤의 단위까지 함께 찾는다
        numbers = [n.strip() for n in text.partition(":")[2].split(",") if n.strip()]
        return [r"(?<![\d.,])" + ",?".join(re.escape(c) for c in n) + r"(?![\d]|[.,]\d)(?:\s?(?:%|[만억천]?\s?원|kWh|kW|MW|[년월일대곳면개명건배주]))?" for n in numbers]
    body = checks.price_mixed_value(text) if checks.is_price_mixed(text) else slide_text.body(text)
    return [re.escape(body)] if len(body) > 1 else []


class Marker:
    """한 장의 글을 그릴 때 쓴다: 확인하지 않은 근거 없는 말이 그 글에 있으면 표시한다. 나머지 글은 그대로 (HTML 은 막는다)."""

    def __init__(self, open_checks: list[str], spots: dict[str, str] | None = None):
        """`spots` 는 {칸의 원글: 자리 이름}: 그 글이 처음 그려지는 곳에 "글 보기" 가 가리킬 자리를 만든다."""
        self._spots = dict(spots or {})
        found = [x for text in open_checks if unsupported(text) for x in _patterns(text)]
        self._find = re.compile("|".join(found)) if found else None

    def __call__(self, text) -> Markup:
        text = "" if text is None else str(text)
        anchor = self._spots.pop(text, None)
        return Markup('<span class="at" id="%s">%s</span>') % (anchor, self._marked(text)) if anchor else self._marked(text)

    def drew(self, anchor: str) -> bool:
        """그 자리가 화면에 그려졌나. 장의 모양 때문에 그리지 않는 칸의 글이면 "글 보기" 를 두지 않는다."""
        return anchor not in self._spots.values()

    def _marked(self, text: str) -> Markup:
        if self._find is None:
            return escape(text)
        out, at = Markup(""), 0
        for m in self._find.finditer(text):
            if m.end() == m.start():
                continue
            out += escape(text[at:m.start()]) + Markup('<span class="unsourced">%s</span> <b class="no-src">근거 없음</b>') % m.group()
            at = m.end()
        return out + escape(text[at:])


def noted(text: str, line: Line | None) -> bool:
    """문장을 체크 옆에 보일 때 원래 항목의 글도 작게 남길까: 사람이 답할 것이 적힌 글이거나, 한 항목이 여러 문장을 가리킬 때. 시스템이 붙인 말은 "근거 없음" 표시가 대신한다."""
    return line is not None and bool(line.sentence) and line.sentence != text and (line.spot.more or not unsupported(text) or checks.is_price_mixed(text))


# ---- 방금 한 일 한 줄 ----

@dataclass(frozen=True)
class Done:
    """`index` 장 아래에 보이는 한 줄. `action` 이 있으면 "되돌리기" 폼을 함께 둔다 (`fields` 는 숨은 값, `check` 는 확인을 되돌리는 폼인가)."""
    index: int
    text: str
    action: str = ""
    fields: tuple[tuple[str, str], ...] = ()
    check: bool = False


def done(p: Proposal, did: str) -> Done | None:
    """주소의 `did` (`2.0` = 2번 장의 첫 확인할 곳까지 다 봄, `2.all`·`2.rest` = 한 번에 모두, `3.up`·`3.down` = 옮겨 온 장)를 지금 값으로 확인해 한 줄로 만든다.
    남은 곳이 있는 장은 그 줄에 "확인했어요 · 되돌리기" 가 있으므로 여기 오지 않는다. 지금 값과 맞지 않으면 None."""
    raw, _, what = did.partition(".")
    slides = (p.outline or {}).get("slides") or []
    if not (raw.isascii() and raw.isdigit() and len(raw) <= 3) or int(raw) >= len(slides):
        return None
    i, base = int(raw), f"/proposals/{p.id}/outline/slides/{int(raw)}"
    if what in ("up", "down"):
        return Done(i, f"{i + 1}번째로 옮겼어요", f"{base}/move", (("dir", "down" if what == "up" else "up"),)) if i else None
    notes = [t for t in slides[i].get("needs_check") or [] if isinstance(t, str)]
    checked = slides[i].get("checked") or []
    if not notes or any(t not in checked for t in notes):
        return None
    say = f"{i + 1}장을 다 확인했어요"
    if what == "rest":  # 전에 확인해 둔 것이 있던 장: 모두 지우는 되돌리기는 두지 않는다
        return Done(i, say)
    if what == "all":
        return Done(i, say, f"{base}/check-all", (("done", "0"),), True)
    if not (what.isascii() and what.isdigit() and len(what) <= 3) or int(what) >= len(notes):
        return None
    return Done(i, say, f"{base}/check", (("item", what), ("text", notes[int(what)]), ("done", "0")), True)
