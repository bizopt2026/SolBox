"""옛 모양으로 온 AI 구성안의 장을 근거를 함께 보이는 모양으로 올린다 (사용자 요청 2026-12-31 "품질이 그대로인거 같은데").

AI가 새 모양 4종(`app/deck_evidence.py`)을 고를 수 있는데도 카드·로드맵·표로 쓰는 일이 있다. 그 장에 그래프, 구간, 원인과 방법의 짝이 이미 있으면 모양 이름만 바꾼다.
글·숫자·출처·확인할 점은 건드리지 않고, 한 장에 다 들어갈 때(`deck_layouts.fits`)만 바꾼다. 없는 숫자나 짝을 만들지 않는다.
AI가 전체 구성안을 만든 직후에 한 번만 부른다 (`ai/proposal_tasks._write_outline`). 사람이 고친 구성안과 한 장 다시 쓰기에는 쓰지 않는다."""
from __future__ import annotations

from app import deck as D
from app import deck_evidence as E
from app import deck_layouts as L


def _named(items: list, low: int, high: int) -> bool:
    """줄마다 `이름: 설명` 꼴이고 개수가 맞는가."""
    return low <= len(items) <= high and all(all(L._split(i)) for i in items)


def _names(slide: dict) -> set[str]:
    """원인으로 쓸 수 있는 이름들: 카드 장의 머리말, 중심과 주변 도식의 항목."""
    if slide.get("kind") == "bullets" and slide.get("variant") != "summary_flow":
        return {L._split(b)[0] for b in D._list(slide, "bullets") if L._split(b)[1]}
    if slide.get("kind") == "diagram" and slide.get("diagram_type") == "hub":
        return {n["label"] for n in D._nodes(slide)}
    return set()


def _target(slide: dict, before: list[dict]) -> str:
    """이 장에 이미 있는 내용으로 그릴 수 있는 새 모양의 이름. 없으면 빈 글."""
    kind, variant = slide.get("kind"), slide.get("variant") or ""
    chart = D._chart_plan(slide) is not None if D._list(slide, "categories") else False
    if kind == "bullets" and variant in ("", "icon_cards"):
        remains = any(D._list(slide, "remains"))
        if len(D._nodes(slide)) == 2 and not chart and _named(D._list(slide, "bullets"), 2, 4):
            return "split_causes"
        if chart and not remains and _named(D._list(slide, "bullets"), 2, 4):
            return "chart_reasons"
    elif kind == "steps" and variant in ("", "roadmap"):
        steps = E._steps(slide)
        if chart and 3 <= len(steps) <= 5 and not any(L.step_tasks(s) or L.step_output(s) for s in steps):
            return "steps_evidence"
    elif kind == "table" and variant in ("", "comparison"):
        rows = E._method_rows(slide)
        if len(D._list(slide, "columns")) == 3 and 2 <= len(rows) <= 5 and all(name and desc for _, name, desc, _ in rows):
            causes = [r[0] for r in rows]
            if len(set(causes)) == len(causes) and any(set(causes) <= _names(s) for s in before):  # 이름이 글자까지 같을 때만 원인과 방법의 짝으로 본다
                return "cause_method"
    return ""


def _fits(slide: dict) -> bool:
    """결론 문장까지 잃지 않고 한 장에 그릴 수 있는가."""
    settled, unused = D.settle_message(slide)
    return not unused and L.fits(settled)


def promote(slides: list[dict]) -> tuple[list[dict], int]:
    """장마다 새 모양으로 올릴 수 있으면 `variant` 만 바꾼다. (장들, 바꾼 장 수).
    구간(`nodes`)이 있는데 올리지 못한 카드 장은 그릴 자리가 없으므로 구간을 확인할 점에 적고 뺀다."""
    out, count = [], 0
    for i, slide in enumerate(slides):
        target = _target(slide, slides[:i])
        if target and _fits({**slide, "variant": target}):
            slide, count = {**slide, "variant": target}, count + 1
        out.append(drop_sides(slide))
    return out, count


def drop_sides(slide: dict) -> dict:
    """경계와 원인 모양이 아닌 카드 장에 남은 두 구간: 그리는 모양이 없으므로 확인할 점으로 옮긴다 (말없이 버리지 않는다)."""
    nodes = D._nodes(slide) if slide.get("kind") == "bullets" and slide.get("variant") != "split_causes" else []
    if not nodes:
        return slide
    note = "두 구간을 그릴 자리가 없어 뺐어요: " + " / ".join(", ".join(x for x in (n["label"], n["group"], n["detail"]) if x) for n in nodes)
    return {**slide, "nodes": [], "needs_check": [*(slide.get("needs_check") or []), note]}


def evidence_count(slides: list[dict]) -> int:
    """근거를 함께 보이는 모양을 쓰는 장 수 (구성안 화면이 보여 준다)."""
    return sum(1 for s in slides or [] if isinstance(s, dict) and s.get("variant") in E.VARIANTS)
