"""AI 검토가 고친 장만 적은 답을 초안과 맞춘다 (`proposal_tasks._review_outline`).

답의 꼴이 조금 달라도 장의 내용이 사라지지 않게 한다: 채울 수 있으면 초안에서 채우고, 뜻을 알 수 없으면 답을 버리고 초안을 쓴다. 기록에는 까닭과 개수만 남긴다."""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from app import checks

if TYPE_CHECKING:
    from app.ai.proposal_tasks import Outline, ReviewedOutline, ReviewedSlide

log = logging.getLogger("solbox.ai")
REFS = {"keep", "draft", "no"}
BODY = {"bullets", "left", "right", "columns", "rows", "steps", "kpis", "categories", "series", "nodes", "cover_facts"}  # 장의 내용이 되는 칸
NEEDS = {"two_column": ("left", "right"), "table": ("rows",), "steps": ("steps",), "kpi": ("kpis",), "chart": ("series",), "diagram": ("nodes", "left", "right"), "cover": (), "closing": ()}  # 하나는 있어야 하는 칸 (그 밖의 장은 글머리)
PAIRED = {"remains": "bullets", "decide": "left", "how": "left", "icons": ""}  # 본문 줄과 순서가 같은 칸
ITEM_KEYS = {"steps": "name", "kpis": "label", "nodes": "label", "series": "name"}


class _Reject(Exception):
    pass


def merge_review(draft: dict, out: ReviewedOutline) -> tuple[Outline | None, str]:
    """검토가 돌려준 장들로 구성안 전체를 맞춘다. 순서는 돌려준 순서다. 맞출 수 없으면 (None, 이유): 초안을 그대로 쓴다.

    - 초안의 장마다 그대로(`keep`)·고침(`draft`)·뺌(`removed`) 가운데 꼭 한 번 나와야 한다: 없는 번호, 겹친 번호, 빠진 번호는 어느 장을 말하는지 알 수 없다. `no` 만 단 장도 그 번호의 장을 고친 것으로 본다.
    - `keep` 에 본문 칸이 없으면 초안의 장이다 (종류나 제목을 함께 적었어도).
    - 고친 장에 안 적은 칸은 바탕 장이 하나이고 종류와 모양이 같을 때만 초안에서 채운다. 빈 값(`""`, `[]`)을 적은 칸은 일부러 비운 것이다. 그래도 본문이 비면 답을 버린다.
    - 고친 장과 합친 장에는 바탕 장들의 출처와 확인할 점을 되돌려 붙인다 (규격별 가격은 고쳤는지 `accept_review` 가 본다).
    - 번호를 하나도 쓰지 않고 장을 모두 다시 쓴 답은 전처럼 전체로 받는다. 장이 초안보다 적으면 고친 장만 적은 것인지 알 수 없어 버린다."""
    from app.ai.proposal_tasks import AISlide, Outline, SectionInfo

    base, count = draft["slides"], {"kept": 0, "changed": 0, "filled": 0, "restored": 0}
    try:
        if out.removed or any(_number(s) for s in out.slides):
            slides = _numbered(base, out, count)
        elif len(out.slides) < len(base):
            raise _Reject("번호 없이 초안보다 적은 장을 적었어요")
        else:
            slides = [AISlide(**s.model_dump()) for s in out.slides]
    except _Reject as e:
        return None, str(e)
    log.info("구성안 검토 맞추기: 그대로 %(kept)d장, 고침 %(changed)d장, 초안에서 채운 칸 %(filled)d개, 되돌려 붙인 출처·확인할 점 %(restored)d개", count)
    sections = out.sections or [SectionInfo(**x) for x in draft.get("sections") or []]
    return Outline(title=out.title.strip() or draft["title"], slides=slides, sections=sections), ""


def _number(s: ReviewedSlide) -> bool:
    return s.keep is not None or s.draft is not None or s.no is not None


def _origin(s: ReviewedSlide) -> list[int]:
    """이 장의 바탕이 된 초안의 장 번호. `no` 는 `keep`·`draft` 가 없을 때만 본다 (새 순서를 적었을 수 있다)."""
    if s.keep is not None:
        return [s.keep, *(n for n in s.draft or [] if n != s.keep)]
    return list(s.draft) if s.draft is not None else [s.no] if s.no is not None else []


def _numbered(base: list[dict], out: ReviewedOutline, count: dict) -> list:
    from app.ai.proposal_tasks import AISlide

    used = [*out.removed, *(n for s in out.slides for n in _origin(s))]
    if unknown := {n for n in used if not 1 <= n <= len(base)}:
        raise _Reject(f"초안에 없는 장 번호가 {len(unknown)}개 있어요")
    if twice := {n for n in used if used.count(n) > 1}:
        raise _Reject(f"겹친 장 번호가 {len(twice)}개 있어요")
    if missing := set(range(1, len(base) + 1)) - set(used):
        raise _Reject(f"어떻게 할지 적지 않은 장이 {len(missing)}개 있어요")
    slides = []
    for s in out.slides:
        origin = [base[n - 1] for n in _origin(s)]
        given = s.model_fields_set - REFS
        if len(origin) == 1 and (s.keep is not None and not given & BODY or not given):
            slides.append(AISlide(**origin[0]))
            count["kept"] += 1
            continue
        data = {k: v for k, v in s.model_dump().items() if k not in REFS}
        if len(origin) == 1 and _same_shape(s, origin[0]):
            count["filled"] += _fill(data, s, origin[0])
        if not _has_body(data) and not (len(origin) == 1 and not _has_body(origin[0])):
            raise _Reject("고친 장에 본문이 없어요")
        for key in ("sources", "needs_check"):
            lost = [x for o in origin for x in o.get(key) or [] if x not in data[key] and not (key == "needs_check" and checks.is_price_mixed(x))]
            data[key] = [*data[key], *dict.fromkeys(lost)]
            count["restored"] += len(set(lost))
        slides.append(AISlide(**data))
        count["changed"] += 1
    return slides


def _same_shape(s: ReviewedSlide, old: dict) -> bool:
    """종류와 모양이 초안과 같은가 (안 적었으면 같은 것이다). 도식은 도식 종류까지."""
    def same(key: str) -> bool:
        return key not in s.model_fields_set or str(getattr(s, key) or "").strip().lower() == str(old.get(key) or "").strip().lower()

    kind = str(old.get("kind") or "")
    return same("kind") and (kind in ("cover", "closing") or same("variant")) and (kind != "diagram" or same("diagram_type"))


def _has_body(slide: dict) -> bool:
    needs = NEEDS.get(str(slide.get("kind") or "").strip().lower(), ("bullets",))
    return not needs or any(slide.get(k) for k in needs)


def _heads(lines) -> list[str]:
    return [str(x or "").partition(":")[0].strip() for x in lines or []]


def _moved(old, new) -> bool:
    """줄 수나 순서가 바뀌었는가: 그러면 짝이 되는 칸을 같은 자리로 채울 수 없다."""
    a, b = _heads(old), _heads(new)
    return len(a) != len(b) or any(x != y and y in a for x, y in zip(a, b))


def _fill(data: dict, s: ReviewedSlide, old: dict) -> int:
    """안 적은 칸을 초안의 값으로 채우고 채운 칸 수를 돌려준다."""
    given, filled = s.model_fields_set, 0
    kind = str(old.get("kind") or "")
    data["kind"], data["variant"], data["diagram_type"] = kind, old.get("variant") or "", old.get("diagram_type") or ""
    for key in type(s).model_fields:
        if key in given or key in REFS or key in ("kind", "variant", "diagram_type", "sources", "needs_check") or not old.get(key):
            continue
        main = {"closing": "bullets", "diagram": "right"}.get(kind, "left") if key == "how" else "bullets" if key == "rows" and kind == "bullets" else PAIRED.get(key)
        if key == "icons":
            mains = [k for k in ("bullets", "left", "right", "rows", "steps", "kpis", "nodes") if k in given and old.get(k)]
            if any(_moved(_keys(k, old[k]), _keys(k, data[k])) for k in mains):
                continue  # 아이콘은 없으면 번호로 그려진다
        elif main and main in given and data[main] and _moved(old.get(main), data[main]):
            raise _Reject("고친 장에 짝이 되는 칸이 빠졌어요")
        data[key] = old[key]
        filled += 1
    for key, name in ITEM_KEYS.items():  # 항목 안에서 안 적은 칸 (단계의 하는 일·결과물, 수치의 설명 …): 이름이 같은 항목에서 채운다
        if key not in given:
            continue
        was = {str(x.get(name) or "").strip(): x for x in old.get(key) or []}
        for item, value in zip(getattr(s, key), data[key]):
            before = was.get(str(value.get(name) or "").strip()) or {}
            for field in type(item).model_fields.keys() - item.model_fields_set:
                if before.get(field):
                    value[field] = before[field]
                    filled += 1
    if kind == "table" and ("rows" in given) != ("columns" in given) and any(len(r) != len(data["columns"]) for r in data["rows"]):
        raise _Reject("고친 표의 열 수가 맞지 않아요")
    if any(len(x.get("values") or []) != len(data["categories"]) for x in data["series"]) and ("series" in given) != ("categories" in given):
        raise _Reject("고친 그래프의 항목 수가 맞지 않아요")
    return filled


def _keys(key: str, items) -> list:
    if key == "rows":
        return [r[0] if r else "" for r in items or []]
    return [x.get(ITEM_KEYS[key]) for x in items or []] if key in ITEM_KEYS else list(items or [])
