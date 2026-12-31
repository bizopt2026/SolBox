"""제안 AI 작업(방향·구성안·한 장 다시 쓰기)의 진행 표시와 단계별 걸린 시간 (사용자 요청 2026-12-31).

- 단계는 처리기가 그 단계를 실제로 시작할 때 `AIJob.progress` 에 적는다 (`StepProgress`). 시간으로 짐작하지 않는다.
- 쓰고 있는 장 번호는 AI 가 흘려보내는 글에서 시작된 장을 센 값이다 (`SlideCounter`).
- 비율과 "최근 n번은 …" 은 끝난 같은 작업의 실제 시간으로만 셈한다. 기록이 없으면 숫자를 보이지 않는다.
- 여기 적는 것은 단계 이름·장 번호·걸린 초뿐이다. 제안 내용과 고객 이름은 적지 않는다."""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime
from statistics import median

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import ontology
from app.models import AIJob

log = logging.getLogger(__name__)

HISTORY = 5       # 지난 시간을 셈하는 최근 작업 수
MAX_PERCENT = 95  # 끝나기 전에는 여기까지만

_SLIDES_RE = re.compile(r'"slides"\s*:\s*\[')


class SlideCounter:
    """흘러오는 구성안 JSON 에서 지금까지 쓰기 시작한 장의 수. 누적 글을 받아 새로 온 부분만 본다."""

    def __init__(self) -> None:
        self.count = 0
        self._at: int | None = None  # 다음에 볼 자리. None = 아직 `"slides": [` 앞
        self._depth = 0
        self._in_text = self._escaped = self._ended = False

    def feed(self, text: str) -> int:
        if self._at is None:
            found = _SLIDES_RE.search(text)
            if found is None:
                return 0
            self._at = found.end()
        for ch in text[self._at:]:
            if self._ended:
                break
            if self._in_text:
                if self._escaped:
                    self._escaped = False
                elif ch == "\\":
                    self._escaped = True
                elif ch == '"':
                    self._in_text = False
            elif ch == '"':
                self._in_text = True
            elif ch == "{":
                self.count += self._depth == 0
                self._depth += 1
            elif ch == "}":
                self._depth -= 1
            elif ch == "]" and self._depth == 0:
                self._ended = True
        self._at = len(text)
        return self.count


class StepProgress:
    """처리기가 쓰는 기록기. 바뀔 때마다 짧은 별도 세션으로 바로 저장하고, 저장에 실패해도 작업은 계속된다."""

    def __init__(self, bind, job_id: int | None, plan: list[str], skipped: dict[str, str] | None = None) -> None:
        self.bind, self.job_id = bind, job_id
        self.data: dict = {"plan": list(plan), "at": "", "since": "", "slide": 0, "total": 0, "again": False, "seconds": {}}
        if skipped:
            self.data["skipped"] = dict(skipped)
        self._started: float | None = None
        self._counter = SlideCounter()

    def start(self, step: str, total: int = 0) -> None:
        """`step` 을 시작했다. 앞 단계의 걸린 시간을 적는다. `total` 은 이미 아는 전체 장 수(검토), 모르면 0."""
        self._close()
        self._started, self._counter = time.monotonic(), SlideCounter()
        self.data.update(at=step, since=datetime.now().isoformat(timespec="seconds"), slide=0, total=total, again=False)
        self._save()

    def on_text(self, text: str) -> None:
        n = self._counter.feed(text)
        if not self.data["again"] and n > self.data["slide"]:
            self.data["slide"] = n
            self._save()

    def on_retry(self) -> None:
        """형식 오류로 같은 단계를 다시 부른다. 장 번호는 처음부터 다시 세게 되므로 보이지 않는다."""
        self._counter = SlideCounter()
        self.data.update(again=True, slide=0)
        self._save()

    def finish(self) -> None:
        self._close()
        self._save()

    def _close(self) -> None:
        if self._started is not None:
            self.data["seconds"] = {**self.data["seconds"], self.data["at"]: round(time.monotonic() - self._started, 1)}
            self._started = None

    def _save(self) -> None:
        if self.job_id is None:
            return
        try:
            with Session(self.bind) as other:
                other.execute(update(AIJob).where(AIJob.id == self.job_id).values(progress=dict(self.data)))
                other.commit()
        except Exception:  # noqa: BLE001 - 진행 표시를 못 써도 작업은 실패하지 않는다
            log.warning("진행 기록 실패 (작업 %s)", self.job_id, exc_info=True)


def duration_text(seconds: float) -> str:
    """"35초", "2분 10초"."""
    minutes, rest = divmod(max(0, round(seconds)), 60)
    return f"{minutes}분 {rest}초" if minutes and rest else f"{minutes}분" if minutes else f"{rest}초"


def _past(db: Session, job: AIJob) -> list[AIJob]:
    """이 작업이 시작되기 전에 잘 끝난 같은 종류의 최근 작업들. 시작 전으로 고정해 진행 중에 기준이 바뀌지 않는다."""
    rows = select(AIJob).where(AIJob.kind == job.kind, AIJob.status == ontology.JOB_DONE, AIJob.result == "ok",
                               AIJob.started_at.is_not(None), AIJob.finished_at.is_not(None), AIJob.id != job.id)
    if job.started_at is not None:
        rows = rows.where(AIJob.finished_at <= job.started_at)
    return list(db.scalars(rows.order_by(AIJob.finished_at.desc(), AIJob.id.desc()).limit(HISTORY)))


def _took(job: AIJob) -> float:
    return max(0.0, (job.finished_at - job.started_at).total_seconds())


def past_text(jobs: list[AIJob]) -> str:
    """"최근 5번은 2분 10초~6분 걸렸어요". 기록이 없으면 빈 글."""
    if not jobs:
        return ""
    times = [_took(j) for j in jobs]
    low, high = duration_text(min(times)), duration_text(max(times))
    if len(times) == 1:
        return f"지난번에는 {high} 걸렸어요"
    return f"최근 {len(times)}번은 {low if low == high else f'{low}~{high}'} 걸렸어요"


def _step_medians(jobs: list[AIJob], plan: list[str]) -> dict[str, float] | None:
    """계획한 단계마다 지난 시간의 가운데 값. 하나라도 기록이 없는 단계가 있으면 None."""
    out = {}
    for step in plan:
        times = [s[step] for j in jobs if isinstance(s := (j.progress or {}).get("seconds"), dict) and isinstance(s.get(step), (int, float))]
        if not times:
            return None
        out[step] = max(1.0, median(times))
    return out


def percent(job: AIJob, past: list[AIJob], now: datetime) -> int | None:
    """어림 비율. 단계 기록이 있으면 지금 단계의 구간 안에서만 움직이고(다음 단계는 실제로 넘어가야 시작한다), 없으면 전체 시간으로 셈한다.
    전체 시간은 최근 것 중 가장 긴 것을 쓴다: 짧게 잡으면 95% 에 오래 멈춰 있다."""
    if not past or job.started_at is None:
        return None
    data = job.progress or {}
    plan, at = list(data.get("plan") or []), data.get("at")
    if plan and at in plan and (medians := _step_medians(past, plan)):
        done = sum(medians[s] for s in plan[:plan.index(at)])
        try:
            spent = (now - datetime.fromisoformat(data.get("since") or "")).total_seconds()
        except ValueError:
            spent = 0
        share = (done + min(max(spent, 0), medians[at])) / sum(medians.values())
    else:
        share = (now - job.started_at).total_seconds() / max(1.0, max(_took(j) for j in past))
    return max(0, min(MAX_PERCENT, int(share * 100)))


def step_text(data: dict | None) -> str:
    """"3단계 중 2단계 · 초안 7장째 쓰는 중". 단계 기록이 없으면 빈 글."""
    data = data or {}
    plan, at = list(data.get("plan") or []), data.get("at")
    names = ontology.OUTLINE_STEPS.get(at)
    if names is None or at not in plan:
        return ""
    slide, total = data.get("slide") or 0, data.get("total") or 0
    if data.get("again"):
        doing = names["again"]
    elif slide and total >= slide:
        doing = names["slide_of"].format(n=slide, total=total)
    elif slide:
        doing = names["slide"].format(n=slide)
    else:
        doing = names["doing"]
    return (f"{len(plan)}단계 중 {plan.index(at) + 1}단계 · " if len(plan) > 1 else "") + doing


def view(db: Session | None, job: AIJob | None, now: datetime | None = None) -> dict:
    """진행 상자에 보일 것: {"step": 단계 글, "percent": 어림 비율 또는 None, "past": 지난 시간 글}."""
    if db is None or job is None or job.kind not in ontology.JOB_TIMED:
        return {"step": "", "percent": None, "past": ""}
    past = _past(db, job)
    running = job.status == ontology.JOB_RUNNING
    return {"step": step_text(job.progress) if running else "", "percent": percent(job, past, now or datetime.now()) if running else None,
            "past": past_text(past)}


def times_text(job: AIJob) -> str:
    """관리 › AI 작업의 단계별 시간: "지침 12초 · 초안 2분 40초 · 검토 1분 50초". 기록이 없으면 빈 글."""
    data = job.progress or {}
    seconds, skipped = data.get("seconds") or {}, data.get("skipped") or {}
    parts = []
    for step, names in ontology.OUTLINE_STEPS.items():
        if isinstance(seconds.get(step), (int, float)):
            parts.append(f"{names['name']} {duration_text(seconds[step])}")
        elif skipped.get(step):
            parts.append(f"{names['name']} {skipped[step]}")
    return " · ".join(parts)
