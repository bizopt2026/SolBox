"""웹 리서치: 주제와 실행 주기 설정."""
from __future__ import annotations

import logging
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.labels import ERROR_KINDS, RESEARCH_AREAS
from app.models import AIJob, AppSetting, ResearchReport, ResearchRun, ResearchTopic, Solution, User
from app.idparse import parse_id
from app import candidates, checks, internal_net, ontology
from app.proposals import check_sources
from app.sources import describe_source

if TYPE_CHECKING:
    from app.ai.research_tasks import AreaOut, KeywordsOut, QuestionOut, SuggestOut

log = logging.getLogger(__name__)

SCHEDULE_KEY = "research_schedule"
LAST_SLOT_KEY = "research_last_slot"  # 예약으로 시작한 가장 최근 예정 시각 (ISO)


@dataclass
class Schedule:
    enabled: bool = True
    weekday: int = 0
    hour: int = 6
    minute: int = 0


def _int_in(value, low: int, high: int, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        return default
    return value


def get_schedule(db: Session) -> Schedule:
    default = Schedule()
    row = db.get(AppSetting, SCHEDULE_KEY)
    raw = row.value if row is not None and isinstance(row.value, dict) else {}
    enabled = raw.get("enabled", default.enabled)
    return Schedule(
        enabled=enabled if isinstance(enabled, bool) else default.enabled,
        weekday=_int_in(raw.get("weekday"), 0, 6, default.weekday),
        hour=_int_in(raw.get("hour"), 0, 23, default.hour),
        minute=_int_in(raw.get("minute"), 0, 59, default.minute),
    )


def set_schedule(db: Session, s: Schedule) -> None:
    value = asdict(s)
    row = db.get(AppSetting, SCHEDULE_KEY)
    if row is None:
        db.add(AppSetting(key=SCHEDULE_KEY, value=value))
    else:
        row.value = value
    db.commit()


def active_topics(db: Session) -> dict[str, list[ResearchTopic]]:
    """분야별 사용 중인 주제 (주제가 없는 분야는 키가 없다)."""
    topics = db.query(ResearchTopic).filter_by(is_active=True).order_by(ResearchTopic.id).all()
    result: dict[str, list[ResearchTopic]] = {}
    for area in RESEARCH_AREAS:
        items = [t for t in topics if t.area == area]
        if items:
            result[area] = items
    return result


def topic_key(name: str, keywords: str) -> tuple[str, str]:
    """설정 화면에서 한 줄로 묶는 주제의 열쇠: 이름(앞뒤 공백·대소문자 무시)과 키워드가 같으면 같은 주제다.
    저장은 분야마다 한 줄(`research_topics.area`)이고, 화면은 같은 열쇠의 줄을 묶어 분야 체크 상자로 보인다."""
    return " ".join(name.split()).casefold(), " ".join(keywords.split())


@dataclass
class TopicGroup:
    """같은 이름·키워드의 주제 줄 묶음 (분야마다 한 줄). `rep` 은 가장 먼저 만든 줄 (주소의 번호)."""
    rep: ResearchTopic
    rows: list[ResearchTopic]

    @property
    def areas(self) -> list[str]:
        have = {t.area for t in self.rows}
        return [code for code in RESEARCH_AREAS if code in have]

    @property
    def is_active(self) -> bool:
        return any(t.is_active for t in self.rows)


def topic_groups(topics: list[ResearchTopic]) -> list[TopicGroup]:
    """주제 줄을 같은 이름·키워드끼리 묶는다 (먼저 만든 순서)."""
    groups: dict[tuple[str, str], TopicGroup] = {}
    for t in sorted(topics, key=lambda t: t.id):
        g = groups.get(topic_key(t.name, t.keywords))
        if g is None:
            groups[topic_key(t.name, t.keywords)] = TopicGroup(t, [t])
        else:
            g.rows.append(t)
    return list(groups.values())


def group_of(db: Session, topic: ResearchTopic) -> list[ResearchTopic]:
    """`topic` 과 같은 이름·키워드의 주제 줄 전부 (자기 포함, 번호 순)."""
    key = topic_key(topic.name, topic.keywords)
    return [t for t in db.query(ResearchTopic).order_by(ResearchTopic.id).all() if topic_key(t.name, t.keywords) == key]


def save_topic_group(db: Session, rows: list[ResearchTopic], name: str, keywords: str, areas: list[str], is_active: bool,
                     user_id: int | None = None) -> None:
    """한 주제 묶음을 고른 분야대로 맞춘다 (커밋은 부르는 쪽): 고른 분야마다 한 줄(없으면 만들고, 같은 분야에 둘 이상이면 하나만 남긴다),
    고르지 않은 분야의 줄은 지운다. 이름·키워드·사용은 남는 줄 모두에 같게 쓴다."""
    keep: dict[str, ResearchTopic] = {}
    for t in rows:
        if t.area in areas and t.area not in keep:
            keep[t.area] = t
        else:
            db.delete(t)
    for code in areas:
        t = keep.get(code)
        if t is None:
            db.add(ResearchTopic(name=name, keywords=keywords, area=code, is_active=is_active, created_by_id=user_id))
        else:
            t.name, t.keywords, t.is_active = name, keywords, is_active


URL_MAX = 2000
MAX_TRENDS, MAX_INSIGHTS, MAX_SUGGESTIONS = 10, 7, 7
NO_SOURCE_NOTE = checks.NO_LINK_NOTE
UNOPENED_NOTE = checks.UNOPENED
UNOPENED_LABEL = "검색 결과 링크 (본문 미확인)"
NO_TOPICS_MESSAGE = "사용 중인 리서치 주제가 없어요."


_INVISIBLE = {*range(0x200B, 0x2010), *range(0x202A, 0x202F), *range(0x2066, 0x206A), 0xFEFF}


_QUERY_IN_PATH = re.compile(r"&[A-Za-z0-9_.\-]+=")


def clean_url(url: str) -> str | None:
    """http(s) 주소만 돌려준다. 공백·제어문자가 있거나 호스트가 없거나 너무 길거나 사내망 주소(`internal_net.internal_host`)면 None."""
    url = (url or "").strip()
    if not url.startswith(("http://", "https://")) or len(url) > URL_MAX:
        return None
    if any(ch.isspace() or ord(ch) < 32 or 127 <= ord(ch) <= 159 or ord(ch) in _INVISIBLE for ch in url):
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if not host or parts.username is not None or parts.password is not None:
        return None
    if internal_net.internal_host(host):  # 사내망 주소는 출처·링크로 남기지 않는다 (보안팀 2026-12-21: 결과가 모두에게 보인다)
        return None
    # "…/market&gsessionid=abc" 처럼 '?' 없이 '&이름=값' 이 경로에 붙은 주소는 첫 '&' 를 '?' 로 바로잡는다 (쿼리 값은 그대로 둔다)
    if not parts.query and (m := _QUERY_IN_PATH.search(parts.path)):
        parts = parts._replace(path=parts.path[:m.start()], query=parts.path[m.start() + 1:])
        return urlunsplit(parts)
    return url


def clean_area(out: AreaOut) -> dict:
    """AI가 만든 분야 보고서를 저장할 모양으로 다듬는다 (링크 걸러내기, 개수 제한)."""
    trends = []
    for t in out.trends:
        headline = t.headline.strip()
        if not headline:
            continue
        by_url: dict[str, dict] = {}
        for s in t.sources:
            url = clean_url(s.url)
            if url is None:
                continue
            if url in by_url:
                by_url[url]["opened"] = by_url[url]["opened"] or bool(s.opened)
                continue
            by_url[url] = {"title": s.title.strip(), "url": url, "opened": bool(s.opened)}
        sources = list(by_url.values())
        if not sources:
            needs_check = [NO_SOURCE_NOTE]
        elif not any(s["opened"] for s in sources):
            needs_check = [UNOPENED_NOTE]
        else:
            needs_check = []
        trends.append({"headline": headline, "summary": t.summary.strip(), "sources": sources, "needs_check": needs_check})
    insights = [i.strip() for i in out.insights if i.strip()]
    return {"title": out.title.strip(), "trends": trends[:MAX_TRENDS], "insights": insights[:MAX_INSIGHTS]}


def clean_suggestions(db: Session, out: SuggestOut, knowledge_dir: Path) -> dict:
    """AI가 만든 발굴 방향 제안을 저장할 모양으로 다듬는다 (없는 솔루션·출처 걸러내기, 개수 제한)."""
    wanted = {i for s in out.suggestions for i in s.solution_ids}
    existing = {i for (i,) in db.query(Solution.id).filter(Solution.id.in_(wanted)).all()} if wanted else set()
    suggestions = []
    for s in out.suggestions:
        title = s.title.strip()
        if not title:
            continue
        if len(title) < 2 or any(len(x.strip()) == 1 for x in (s.detail, s.reason)):  # 'd'·'r' 처럼 한 글자만 채워 온 제안은 뜻이 없어 버린다 (베타 D18)
            continue
        ids = list(dict.fromkeys(i for i in s.solution_ids if i in existing))
        kind = s.kind if s.kind in ("new", "push") else "new"
        if kind == "push" and not ids:
            kind = "new"
        sources, _missing = check_sources(knowledge_dir, s.sources)
        suggestions.append({"kind": kind, "title": title, "detail": s.detail.strip(), "reason": s.reason.strip(),
                            "solution_ids": ids, "sources": list(dict.fromkeys(sources))})
    insights = [i.strip() for i in out.insights if i.strip()]
    return {"suggestions": suggestions[:MAX_SUGGESTIONS], "insights": insights[:MAX_INSIGHTS]}


TOPIC_NAME_MAX, TOPIC_KEYWORDS_MAX = 100, 500  # 주제 이름·키워드 글자 수 (주제 추가 화면과 같은 한도)
KEYWORD_SUGGESTIONS_PER_AREA = 4
KEYWORDS_JOB_KIND = "research_keywords"


def clean_keyword_suggestions(out: "KeywordsOut", knowledge_dir: Path) -> list[dict]:
    """AI가 추천한 주제·키워드를 저장할 모양으로 다듬는다: 분야가 틀렸거나 이름이 비었거나 100자를 넘는 것은 버리고,
    키워드는 중복·빈 것을 빼고 이어 붙여 500자 안에서 자르며, 출처는 지식 폴더 안에 실제로 있는 상대 경로만 남긴다. 분야마다 최대 4개."""
    counts: dict[str, int] = {}
    cleaned: list[dict] = []
    for s in out.suggestions:
        area, name = s.area.strip(), " ".join(s.name.split())
        if area not in RESEARCH_AREAS or len(name) < 2 or len(name) > TOPIC_NAME_MAX:
            continue
        if counts.get(area, 0) >= KEYWORD_SUGGESTIONS_PER_AREA:
            continue
        keywords: list[str] = []
        for k in dict.fromkeys(x.strip() for x in s.keywords if x.strip()):
            if len(", ".join(keywords + [k])) > TOPIC_KEYWORDS_MAX:
                break
            keywords.append(k)
        sources, _missing = check_sources(knowledge_dir, s.sources)
        counts[area] = counts.get(area, 0) + 1
        cleaned.append({"area": area, "name": name, "keywords": keywords, "reason": s.reason.strip(),
                        "sources": list(dict.fromkeys(sources))})
    order = list(RESEARCH_AREAS)
    return sorted(cleaned, key=lambda c: order.index(c["area"]))


def start_run(db: Session, trigger: str, requester_id: int | None, slot: datetime | None = None) -> ResearchRun | None:
    """조사 실행을 시작한다. 이미 진행 중이면 None. 동시에 와도 하나만 만들어진다."""
    areas = {area: [t.id for t in items] for area, items in active_topics(db).items()}
    if not areas:
        raise ValueError(NO_TOPICS_MESSAGE)
    db.rollback()  # 읽기 트랜잭션을 끝낸다. 첫 문장이 쓰기여야 SQLite 쓰기 잠금을 먼저 잡는다.
    run = ResearchRun(trigger=trigger, slot=slot, requester_id=requester_id, status="running")
    db.add(run)
    db.flush()  # 쓰기 잠금: 다른 요청은 우리가 끝낼 때까지 기다린다.
    other = running_weekly(db).filter(ResearchRun.id != run.id).first()
    if other is not None:
        db.rollback()
        return None
    if slot is not None and db.query(ResearchRun.id).filter(ResearchRun.slot == slot, ResearchRun.id != run.id).first() is not None:
        db.rollback()  # 같은 예정 시각을 이미 누가 맡았다.
        return None
    if slot is not None:  # 실행을 지워도 이 예정 시각은 다시 돌지 않는다
        marker = db.get(AppSetting, LAST_SLOT_KEY)
        if marker is None:
            db.add(AppSetting(key=LAST_SLOT_KEY, value=slot.isoformat()))
        elif marker.value < slot.isoformat():
            marker.value = slot.isoformat()
    for area in areas:
        report = ResearchReport(run_id=run.id, kind="area", area=area, status="pending")
        db.add(report)
        db.flush()
        job = AIJob(kind="research_area", input={"report_id": report.id}, requester_id=requester_id,
                    priority=10, status="pending")
        db.add(job)
        db.flush()
        report.job_id = job.id
    db.commit()
    return run


def running_weekly(db: Session):
    """진행 중인 주간(예약·수동) 조사 실행의 번호 질의. 질문 리서치 의뢰(`QUESTION_TRIGGER`)는 주간 조사와 따로 돌아 서로 막지 않는다."""
    return db.query(ResearchRun.id).filter(ResearchRun.status == "running", ResearchRun.trigger != QUESTION_TRIGGER)


def sync_failed_reports(db: Session, run_id: int) -> None:
    """작업이 실패한 보고서(분야·제안)를 failed 로 맞추고 안내문을 채운다."""
    reports = db.query(ResearchReport).filter_by(run_id=run_id, status="pending").all()
    for r in reports:
        job = db.get(AIJob, r.job_id) if r.job_id else None
        if job is None or job.status != "failed":
            continue
        r.status = "failed"
        r.error = job.error if job.error_kind == "bad_output" and job.error else ERROR_KINDS.get(job.shown_error_kind, ERROR_KINDS["unknown"])
    db.commit()


def advance_run(db: Session, run_id: int, *, worker_on: bool = True) -> None:
    """분야 보고서가 모두 끝나면 제안 작업을 한 번만 만들고, 제안까지 끝나면 실행을 마감한다.

    이미 마감된 실행에는 아무것도 하지 않는다. 마감된 실행에서 분야를 다시 시도해도 제안은 다시 만들지 않는다.
    `worker_on` 이 거짓(AI 처리기 꺼짐, 시작 때 복구)이면 제안 작업을 만들지 않는다: 돌지 않는 대기 줄만 생기므로. 실행은 진행 중으로 두고
    처리기를 켠 서버가 시작될 때 이어서 만든다 (`recover_runs`)."""
    db.rollback()
    run = db.get(ResearchRun, run_id)
    if run is None or run.status != "running":
        return
    sync_failed_reports(db, run_id)
    db.refresh(run)
    if run.trigger == QUESTION_TRIGGER:  # 질문 리서치: 보고서 하나가 끝나면 실행도 끝난다 (분야·제안 단계가 없다)
        question = next((r for r in run.reports if r.kind == QUESTION_KIND), None)
        if question is None:
            _close_run(db, run_id, "failed")
        elif question.status in ("done", "failed"):
            _close_run(db, run_id, question.status)
        return
    areas = [r for r in run.reports if r.kind == "area"]
    if not areas or any(r.status not in ("done", "failed") for r in areas):
        return
    done = sum(r.status == "done" for r in areas)
    suggest = next((r for r in run.reports if r.kind == "suggest"), None)
    if suggest is None:
        if done == 0:
            _close_run(db, run_id, "failed")
            return
        if not worker_on:
            return
        suggest = _start_suggest(db, run)
    if suggest is None or suggest.status not in ("done", "failed"):
        return
    _close_run(db, run_id, "done" if done == len(areas) and suggest.status == "done" else "partial")


def _start_suggest(db: Session, run: ResearchRun) -> ResearchReport | None:
    """제안 보고서와 작업을 만든다. 동시에 불러도 하나만 남는다 (먼저 flush 한 쪽이 쓰기 잠금을 잡는다)."""
    run_id, requester_id = run.id, run.requester_id
    db.rollback()
    report = ResearchReport(run_id=run_id, kind="suggest", status="pending")
    db.add(report)
    db.flush()
    first = db.query(ResearchReport.id).filter_by(run_id=run_id, kind="suggest").order_by(ResearchReport.id).first()
    if first is None or first[0] != report.id:
        db.rollback()
        return db.query(ResearchReport).filter_by(run_id=run_id, kind="suggest").first()
    job = AIJob(kind="research_suggest", input={"report_id": report.id}, requester_id=requester_id, priority=10, status="pending")
    db.add(job)
    db.flush()
    report.job_id = job.id
    db.commit()
    return report


def recover_runs(db: Session, *, worker_on: bool = True) -> int:
    """시작할 때 진행 중으로 남은 실행을 마저 진행시킨다 (재시작으로 끊긴 작업이 있어도 실행이 멈춰 있지 않게).
    처리기가 꺼진 서버(`worker_on=False`)는 분야 마감까지만 맞추고 제안 작업은 만들지 않는다 (끝나지 않는 대기 줄이 생기지 않게).
    그 실행은 진행 중으로 남아 화면이 "AI 처리기가 꺼져 있어 멈춰 있다"고 알리고, 처리기를 켜고 다시 시작하면 이어진다."""
    ids = [i for (i,) in db.query(ResearchRun.id).filter_by(status="running").all()]
    for run_id in ids:
        try:
            advance_run(db, run_id, worker_on=worker_on)
        except Exception:  # noqa: BLE001
            db.rollback()
            log.exception("조사 실행 %s 복구 실패", run_id)
    return len(ids)


def _close_run(db: Session, run_id: int, status: str) -> None:
    """조건부 UPDATE 라 두 작업이 동시에 마감하려 해도 한 번만 반영된다."""
    db.execute(update(ResearchRun).where(ResearchRun.id == run_id, ResearchRun.status == "running")
               .values(status=status, finished_at=datetime.now()))
    db.commit()


_ID_REF = re.compile(r"(\s*)(\(\s*)?(?<![A-Za-z0-9_])id\s*[:：]?\s*(\d{1,9})(?!\d)(\s*\))?", re.IGNORECASE)
_LEADING_NOTE = re.compile(r"^\s*[\(\[][^)\]]*[\)\]]\s*")
_TAIL_CHARS = 40


def _names_it(before: str, name: str) -> bool:
    """번호 바로 앞 글이 이미 그 솔루션 이름(또는 이름의 일부)을 말하고 있으면 True."""
    from app.ai.tasks import normalize_name  # 순환 참조를 피해 늦게 불러온다

    full = normalize_name(name)
    core = normalize_name(_LEADING_NOTE.sub("", name)) or full
    tail = normalize_name(before[-_TAIL_CHARS:])
    if not tail or not core:
        return False
    if tail.endswith(core) or tail.endswith(full):
        return True
    words = before.rstrip().split()
    for count in (2, 1):  # 이름을 줄여 쓴 경우: 앞 글의 마지막 한두 단어가 이름 안에 들어 있다
        last = normalize_name("".join(words[-count:]))
        if len(last) >= 3 and last in full:
            return True
    return False


def humanize_ids(db: Session, text: str) -> str:
    """화면에 낼 글에서 `id 3`, `(id 3)`, `ID: 3` 꼴의 솔루션 번호를 그 솔루션 이름으로 바꾼다. 없는 번호는 그대로 둔다.

    번호 바로 앞에서 이미 그 솔루션 이름을 말하고 있으면 이름이 겹치지 않게 번호만 지운다."""
    text = str(text or "")
    if not text:
        return text
    cache: dict[int, str | None] = {}

    def name_of(m: re.Match) -> str:
        sid = int(m.group(3))
        if sid not in cache:
            solution = db.get(Solution, sid)
            cache[sid] = solution.name if solution is not None else None
        name = cache[sid]
        if name is None:
            return m.group(0)
        space, opening, closing = m.group(1), m.group(2) or "", m.group(4) or ""
        if bool(opening) == bool(closing) and _names_it(m.string[: m.start()], name):
            return ""
        return f"{space}{opening.strip() and '('}{name}{closing.strip() and ')'}"

    return _ID_REF.sub(name_of, text)


REGISTER_NAME_MAX = 80


def is_index(raw: str) -> bool:
    """항목 번호 글: ASCII 숫자만, 앞에 0 을 붙이지 않은 모양만 (`str.isdigit` 은 "²"·"①" 도 받아 `int()` 가 오류를 내고,
    "00" 은 0 번 항목의 다른 이름이 되어 대화가 두 키로 갈라진다)."""
    return parse_id(raw) is not None and raw == str(parse_id(raw))


def can_register(item: dict) -> bool:
    """자료로 담을 수 있는 줄인가: 기존 솔루션을 밀자는 제안(`push`)은 등록하지 않는다 (실행 화면도 등록 단추를 내지 않는다)."""
    return item.get("kind") != "push"


def item_key_ok(report: ResearchReport, item_key: str) -> bool:
    """대화 대상이 되는 항목 키인가: 끝난 보고서, `suggestion:N`/`trend:N` 모양, 범위 안."""
    return report is not None and report.status == "done" and _item(report, item_key) is not None


def _item(report: ResearchReport, item_key: str) -> tuple[str, dict] | None:
    """`suggestion:3` / `trend:1` 형태의 항목 키로 보고서 안의 줄. 없거나 잘못됐으면 None."""
    source, _, raw = (item_key or "").partition(":")
    items = report.suggestions if source == "suggestion" else report.trends if source == "trend" else None
    if items is None or not is_index(raw) or int(raw) >= len(items or []):
        return None
    item = items[int(raw)]
    return (source, item) if isinstance(item, dict) else None


def _item_lines(db: Session, source: str, item: dict) -> tuple[str, str, list[str]]:
    """(이름, 요약, 본문 줄들): 등록한 솔루션의 설명과 AI 맥락 글이 같이 쓴다."""
    lines: list[str] = []
    if source == "suggestion":
        name, summary = humanize_ids(db, item.get("title", "")), humanize_ids(db, item.get("reason", ""))
        lines += [x for x in (humanize_ids(db, item.get("detail", "")), f"근거: {summary}" if summary else "") if x]
        lines += [f"- {describe_source(db, p)['label']}" for p in item.get("sources") or [] if isinstance(p, str)]
    else:
        name, summary = humanize_ids(db, item.get("headline", "")), humanize_ids(db, item.get("summary", ""))
        lines += [x for x in (summary,) if x]
        for s in item.get("sources") or []:
            url = clean_url(s.get("url", ""))
            if url:
                note = "" if s.get("opened", True) else f" ({UNOPENED_LABEL})"
                lines.append(f"- {s.get('title') or url}: {url}{note}")
    return name, summary, lines


def register_item(db: Session, report: ResearchReport, source: str, index: int, user: User) -> tuple[Solution, bool]:
    """보고서의 제안·동향 하나를 리서치 자료로 등록한다. `(기록, 새로 만들었나)`. 솔루션 목록이 아니라 리서치 › 리서치 자료에 쌓인다 (`app/candidates.py`).

    `source`·`index` 는 부르는 쪽이 이미 검사했다고 본다. 같은 항목을 두 번 만들지 않도록 조회 전에 쓰기 잠금을 잡는다
    (보고서 줄에 값을 바꾸지 않는 UPDATE). 커밋과 지식 사본 갱신은 부르는 쪽."""
    db.execute(update(ResearchReport).where(ResearchReport.id == report.id).values(id=ResearchReport.id))
    item_key = f"{source}:{index}"
    already = db.scalar(select(Solution).where(Solution.origin_type == ontology.ORIGIN_RESEARCH, Solution.origin_id == report.id,
                                               Solution.origin_item == item_key).order_by(Solution.id).execution_options(**candidates.WITH))
    if already is not None:  # 같은 제안·동향을 두 번 등록하지 않는다 (지워졌으면 다시 등록할 수 있다)
        return already, False
    items = report.suggestions if source == "suggestion" else report.trends
    name, summary, lines = _item_lines(db, source, items[index])
    day = report.run.started_at.date().isoformat()
    lines += ["", f"리서치({day})에서 등록"]
    solution = Solution(name=(name.strip() or ontology.CANDIDATE_PLACES["candidate"])[:REGISTER_NAME_MAX], summary=summary.strip(),
                        description="\n".join(lines), stage=ontology.STAGE_DEFAULT, created_by_id=user.id,
                        origin_type=ontology.ORIGIN_RESEARCH, origin_id=report.id, origin_item=item_key, candidate_since=datetime.now())
    db.add(solution)
    db.flush()
    return solution, True


def move_item_threads(db: Session, report_id: int, key: str, solution: Solution) -> int:
    """리서치 항목 하나의 모든 대화를 등록한 솔루션으로 옮긴다 (커밋하지 않는다). 처음 대상은 `origin_*` 에 남기고,
    옛 대상(리서치 항목)에 맞춘 반영 대기 제안은 닫는다. 옮긴 대화 수."""
    from app import cowork
    from app.models import AIThread

    threads = list(db.scalars(select(AIThread).where(AIThread.target_type == "research_report", AIThread.target_id == report_id,
                                                     AIThread.target_item == key)))
    now = datetime.now()
    for t in threads:
        cowork.supersede(db, t)
        t.origin_type, t.origin_id, t.origin_item = "research_report", report_id, key
        t.target_type, t.target_id, t.target_item = "solution", solution.id, ""
        t.updated_at = now
    return len(threads)


def item_thread_counts(db: Session, report_ids: list[int]) -> dict[str, int]:
    """보고서들의 항목별 대화 수 `{"<보고서 번호>:<항목 키>": 수}` (질의 하나: 실행 화면의 "대화 N")."""
    from sqlalchemy import func

    from app.models import AIThread

    if not report_ids:
        return {}
    rows = db.execute(select(AIThread.target_id, AIThread.target_item, func.count()).where(
        AIThread.target_type == "research_report", AIThread.target_id.in_(report_ids)).group_by(AIThread.target_id, AIThread.target_item))
    return {f"{rid}:{key}": n for rid, key, n in rows}


def item_text(db: Session, report: ResearchReport, item_key: str) -> str:
    """보고서 항목 하나를 AI가 읽는 글로: 제목·내용·이유·출처·보고서 분야·날짜·보고서 시사점. 없는 항목은 빈 글."""
    found = _item(report, item_key)
    if found is None:
        return ""
    source, item = found
    name, summary, lines = _item_lines(db, source, item)
    area = "발굴 방향 제안" if report.kind == "suggest" else RESEARCH_AREAS.get(report.area, report.area)
    out = [f"제목: {name}", f"종류: {'발굴 방향 제안' if source == 'suggestion' else '동향'}",
           f"보고서: {report.title or area} ({area}, {report.run.started_at.date().isoformat()})"]
    if lines:
        out += ["", *lines]
    insights = [humanize_ids(db, i) for i in report.insights or [] if i]
    if insights:
        out += ["", "보고서 시사점:", *[f"- {i}" for i in insights]]
    return "\n".join(out)


# ---------- 질문 리서치 (웹 화면 `/research/ask` 나 명령줄 `python -m app.cli research-ask` 로 의뢰한 질문별 웹 조사) ----------
# 주간 분야 조사와 같은 실행·보고서 표를 쓰고, 실행 하나에 `kind="question"` 보고서 하나다. 작업은 AI 대기열(`research_question`)로 서버의
# 처리기가 웹 도구(WebSearch·WebFetch)만으로 조사하고, 결과는 보고서·지식 사본(`research/<날짜>-question-<번호>.md`)·리서치 화면에 남는다.

QUESTION_TRIGGER = "question"  # ResearchRun.trigger
QUESTION_KIND = "question"  # ResearchReport.kind
QUESTION_JOB_KIND = "research_question"
QUESTION_VIA_MCP = "mcp"  # 2026-12-16 없앤 MCP 서버로 의뢰한 옛 기록의 값 (기록에만 남는다)
QUESTION_VIA_CLI = "cli"
QUESTION_VIA_WEB = "web"  # 웹 리서치 화면의 "질문 리서치 의뢰" (2026-12-21, 관리자가 아니어도 의뢰)
QUESTION_TOPIC_MAX = 100  # 주제 글자 수
QUESTION_MAX_COUNT = 5  # 한 의뢰의 질문 수
QUESTION_TEXT_MAX = 300  # 질문 하나의 글자 수
QUESTION_TOTAL_MAX = 1500  # 주제 + 질문 전체 글자 수
QUESTION_OPEN_PER_USER = 2  # 한 사람이 동시에 기다리는(진행 중) 의뢰 수
QUESTION_OPEN_TOTAL = 5  # 솔박스 전체에서 동시에 진행 중인 의뢰 수
QUESTION_DAILY_PER_USER = 10  # 한 사람이 하루(자정부터)에 넣을 수 있는 의뢰 수
QUESTION_DUE_MAX_DAYS = 90  # 기한은 오늘부터 이 날수 안
MAX_ANSWER_SOURCES = 8  # 질문마다 남기는 출처 수
MAX_UNVERIFIED = 5  # 질문마다 남기는 "확인 못 한 점" 수
SOURCE_DATE_MAX = 30
NO_ANSWER_NOTE = "이 질문의 답을 찾지 못했어요."
_DUE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
# 사내망 주소 (보안팀 2026-12-21): 질문은 웹 검색어로 나가고 결과는 모두에게 보이므로, 회사 망 안의 주소를 적은 의뢰는 받지 않는다 (`app/internal_net.py`)
INTERNAL_ADDRESS = "사내망 주소(사설 IP·localhost·사내 도메인)는 질문에 넣을 수 없어요. 질문은 외부 웹 검색어로 나가고 결과는 모두에게 보여요."
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


class QuestionProblem(ValueError):
    """의뢰를 받지 않는 이유 (사람에게 그대로 보여 준다)."""


def _plain(text) -> str:
    """제어 문자·보이지 않는 문자를 빼고 공백을 한 칸으로."""
    text = _CONTROL.sub(" ", str(text or ""))
    text = "".join(ch for ch in text if ord(ch) not in _INVISIBLE)
    return " ".join(text.split())


def internal_address(text: str, internal_domains=()) -> str | None:
    """글 속의 사내망 주소 하나 (없으면 None). 규칙은 `app/internal_net.py` (사설·IPv6·숫자 IP 변형·점 없는 호스트·사내 이름·설정 도메인)."""
    return internal_net.find_internal(text, internal_domains)


def clean_question_request(topic, questions, due, today: date | None = None, internal_domains=()) -> dict:
    """의뢰 글을 검사해 저장할 모양 `{"topic", "questions", "due"}` 으로. 받지 않으면 `QuestionProblem`.
    사내망 주소가 들어 있으면 받지 않는다 (`internal_address`)."""
    today = today or date.today()
    name = _plain(topic)
    if len(name) < 2:
        raise QuestionProblem("주제(topic)를 2글자 이상 적어 주세요.")
    if len(name) > QUESTION_TOPIC_MAX:
        raise QuestionProblem(f"주제는 {QUESTION_TOPIC_MAX}자까지예요.")
    if isinstance(questions, str):
        questions = questions.splitlines()
    if not isinstance(questions, (list, tuple)):
        raise QuestionProblem("질문(questions)은 글 목록으로 주세요.")
    items = list(dict.fromkeys(q for q in (_plain(x) for x in questions) if q))
    if not items:
        raise QuestionProblem("질문을 하나 이상 적어 주세요.")
    if len(items) > QUESTION_MAX_COUNT:
        raise QuestionProblem(f"질문은 한 번에 {QUESTION_MAX_COUNT}개까지예요. 나눠서 의뢰해 주세요.")
    if any(len(q) < 2 for q in items):
        raise QuestionProblem("질문은 2글자 이상 적어 주세요.")
    if any(len(q) > QUESTION_TEXT_MAX for q in items):
        raise QuestionProblem(f"질문 하나는 {QUESTION_TEXT_MAX}자까지예요.")
    if len(name) + sum(len(q) for q in items) > QUESTION_TOTAL_MAX:
        raise QuestionProblem(f"주제와 질문을 합쳐 {QUESTION_TOTAL_MAX}자까지예요.")
    if any(internal_address(text, internal_domains) for text in (name, *items)):
        raise QuestionProblem(INTERNAL_ADDRESS)
    raw_due = (due or "").strip() if isinstance(due, str) else ""
    if due not in (None, "") and not isinstance(due, str):
        raise QuestionProblem("기한(due)은 YYYY-MM-DD 글로 주세요.")
    due_text = ""
    if raw_due:
        if not _DUE.fullmatch(raw_due):
            raise QuestionProblem(f"기한은 YYYY-MM-DD 형식으로 주세요 (받은 값: {raw_due[:20]!r}).")
        try:
            day = date.fromisoformat(raw_due)
        except ValueError:
            raise QuestionProblem(f"없는 날짜예요: {raw_due}") from None
        if day < today:
            raise QuestionProblem(f"기한이 지났어요: {raw_due} (오늘 {today.isoformat()}).")
        if day > today + timedelta(days=QUESTION_DUE_MAX_DAYS):
            raise QuestionProblem(f"기한은 오늘부터 {QUESTION_DUE_MAX_DAYS}일 안으로 주세요.")
        due_text = day.isoformat()
    return {"topic": name, "questions": items, "due": due_text}


FOLLOW_UP_KEY = "follow_up_of"  # 후속 질문(이어서 묻기, 2026-12-21)의 의뢰 칸: 원래 질문 리서치 보고서 번호
FOLLOW_UP_CONTEXT_MAX = 12  # 후속 조사에 넘기는 앞선 질문·답 수 (최근 것부터)
FOLLOW_UP_ANSWER_MAX = 400  # 앞선 답 하나에서 넘기는 글자 수
FOLLOW_UP_DONE_ONLY = "원래 조사가 끝난 뒤에 이어서 물을 수 있어요."


def root_report_id(report: ResearchReport | None) -> int | None:
    """후속 질문 보고서면 원래 보고서 번호, 아니면 None."""
    value = (report.request or {}).get(FOLLOW_UP_KEY) if report is not None and isinstance(report.request, dict) else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def follow_ups(db: Session, root_id: int) -> list[ResearchReport]:
    """원래 질문 리서치 보고서에 이어 붙은 후속 질문 보고서들 (의뢰한 순서)."""
    stmt = (select(ResearchReport).where(ResearchReport.kind == QUESTION_KIND,
                                         func.json_extract(ResearchReport.request, f"$.{FOLLOW_UP_KEY}") == root_id)
            .order_by(ResearchReport.id))
    return list(db.scalars(stmt))


def follow_up_context(db: Session, root: ResearchReport) -> list[dict]:
    """후속 조사에 넘길 앞선 질문·답 (원래 보고서와 끝난 후속 보고서, 최근 `FOLLOW_UP_CONTEXT_MAX` 개). 답은 줄여서."""
    pairs: list[dict] = []
    for rep in [root, *follow_ups(db, root.id)]:
        if rep.status != "done":
            continue
        for a in rep.answers or []:
            if isinstance(a, dict) and a.get("question"):
                pairs.append({"question": str(a["question"])[:QUESTION_TEXT_MAX], "answer": str(a.get("answer") or "")[:FOLLOW_UP_ANSWER_MAX]})
    return pairs[-FOLLOW_UP_CONTEXT_MAX:]


def start_follow_up(db: Session, user_id: int, root: ResearchReport, questions, via: str, now: datetime | None = None,
                    internal_domains=()) -> ResearchReport:
    """끝난 질문 리서치에 이어서 묻는다: 원래 주제·앞선 답을 맥락으로 넘긴 새 질문 리서치 하나 (`start_question` 과 같은 검사·한도·사내망 거절).
    결과는 원래 실행 화면에 이어 붙어 보인다 (공개 범위도 원래 결과와 같다: 모두)."""
    if root.kind != QUESTION_KIND or root_report_id(root) is not None:
        raise QuestionProblem("질문 리서치 결과에만 이어서 물을 수 있어요.")
    if root.status != "done":
        raise QuestionProblem(FOLLOW_UP_DONE_ONLY)
    topic = (root.request or {}).get("topic") or root.title or "질문 리서치"
    context = follow_up_context(db, root)
    return start_question(db, user_id, topic, questions, "", via=via, now=now, internal_domains=internal_domains,
                          extra={FOLLOW_UP_KEY: root.id, "context": context})


def start_question(db: Session, user_id: int, topic, questions, due="", via: str = QUESTION_VIA_CLI,
                   now: datetime | None = None, internal_domains=(), extra: dict | None = None) -> ResearchReport:
    """질문 리서치 의뢰를 받아 실행·보고서·AI 작업을 한 트랜잭션으로 만든다. 남용 제한(진행 중 수·하루 수)은 쓰기 잠금 안에서 센다.
    받지 않으면 `QuestionProblem` (아무것도 남기지 않는다). 작업은 서버의 AI 처리기가 집는다."""
    now = now or datetime.now()
    request = clean_question_request(topic, questions, due, now.date(), internal_domains)
    db.rollback()  # 첫 문장이 쓰기여야 SQLite 쓰기 잠금을 먼저 잡는다 (동시에 와도 한도를 넘지 않게)
    run = ResearchRun(trigger=QUESTION_TRIGGER, requester_id=user_id, status="running", started_at=now)
    db.add(run)
    db.flush()
    open_runs = db.query(ResearchRun).filter(ResearchRun.trigger == QUESTION_TRIGGER, ResearchRun.status == "running")
    if open_runs.count() > QUESTION_OPEN_TOTAL:
        db.rollback()
        raise QuestionProblem(f"진행 중인 질문 리서치가 이미 {QUESTION_OPEN_TOTAL}건이에요. 끝난 뒤 다시 의뢰해 주세요.")
    if open_runs.filter(ResearchRun.requester_id == user_id).count() > QUESTION_OPEN_PER_USER:
        db.rollback()
        raise QuestionProblem(f"내 질문 리서치가 이미 {QUESTION_OPEN_PER_USER}건 진행 중이에요. 끝난 뒤 다시 의뢰해 주세요.")
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today_runs = db.query(ResearchRun).filter(ResearchRun.trigger == QUESTION_TRIGGER, ResearchRun.requester_id == user_id,
                                              ResearchRun.started_at >= midnight)
    if today_runs.count() > QUESTION_DAILY_PER_USER:
        db.rollback()
        raise QuestionProblem(f"질문 리서치는 한 사람이 하루 {QUESTION_DAILY_PER_USER}건까지 의뢰할 수 있어요.")
    report = ResearchReport(run_id=run.id, kind=QUESTION_KIND, status="pending", title=request["topic"],
                            request={**request, "via": via, **(extra or {})}, created_at=now)
    db.add(report)
    db.flush()
    job = AIJob(kind=QUESTION_JOB_KIND, input={"report_id": report.id}, requester_id=user_id, priority=10, status="pending")
    db.add(job)
    db.flush()
    report.job_id = job.id
    db.commit()
    return report


def _source_date(raw) -> str:
    return _plain(raw)[:SOURCE_DATE_MAX]


INTERNAL_HIDDEN_NOTE = "답에 사내망 주소가 들어 있어 숨겼어요."


def clean_question(out: "QuestionOut", request: dict, internal_domains=()) -> dict:
    """AI가 만든 질문별 답을 저장할 모양으로: 의뢰한 질문 순서대로 한 줄씩 (번호 `no` 로 맞추고, 번호가 없으면 순서로),
    출처는 안전한 http(s) 주소만·중복 없이·최대 8개, 확인 못 한 점은 최대 5개. 답이 없는 질문은 빈 답과 "답을 찾지 못했어요".
    결과는 모두에게 보이므로 (보안팀 2026-12-21) 사내망 주소인 출처와 사내망 주소가 든 출처 제목·확인 못 한 점·시사점은 빼고,
    사내망 주소가 든 답은 숨긴다 (`internal_net`, 설정 `research_internal_domains` 포함)."""
    domains = list(internal_domains)

    def inside(text) -> bool:
        return internal_address(str(text or ""), domains) is not None
    asked = [q for q in request.get("questions") or [] if isinstance(q, str)]
    by_no: dict[int, object] = {}
    for a in out.answers:
        if 1 <= a.no <= len(asked):
            by_no.setdefault(a.no, a)
    unnumbered = [a for a in out.answers if not 1 <= a.no <= len(asked)]
    answers = []
    for i, question in enumerate(asked, start=1):
        a = by_no.get(i)
        if a is None and unnumbered:
            a = unnumbered.pop(0)
        text = (a.answer if a is not None else "").strip()
        hidden = bool(text) and inside(text)
        if hidden:
            text = ""
        by_url: dict[str, dict] = {}
        for s in (a.sources if a is not None else []):
            url = clean_url(s.url)
            if url is None or internal_net.internal_host(urlsplit(url).hostname or "", domains) or inside(s.title):
                continue
            if url in by_url:
                by_url[url]["opened"] = by_url[url]["opened"] or bool(s.opened)
                by_url[url]["date"] = by_url[url]["date"] or _source_date(s.date)
                continue
            by_url[url] = {"title": s.title.strip(), "url": url, "date": _source_date(s.date), "opened": bool(s.opened)}
        sources = list(by_url.values())[:MAX_ANSWER_SOURCES]
        unverified = list(dict.fromkeys(u.strip() for u in (a.unverified if a is not None else []) if u.strip() and not inside(u)))[:MAX_UNVERIFIED]
        if not text:
            unverified = [INTERNAL_HIDDEN_NOTE if hidden else NO_ANSWER_NOTE, *unverified][:MAX_UNVERIFIED]
        if not text:
            needs_check = []
        elif not sources:
            needs_check = [NO_SOURCE_NOTE]
        elif not any(s["opened"] for s in sources):
            needs_check = [UNOPENED_NOTE]
        else:
            needs_check = []
        answers.append({"question": question, "answer": text, "sources": sources, "unverified": unverified, "needs_check": needs_check})
    insights = [i.strip() for i in out.insights if i.strip() and not inside(i)]
    title = out.title.strip()
    return {"title": "" if inside(title) else title, "answers": answers, "insights": insights[:MAX_INSIGHTS]}
