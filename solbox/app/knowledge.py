"""DB 항목의 Markdown 사본을 knowledge 폴더에 쓴다 (Claude CLI 가 읽는 용도)."""
from __future__ import annotations

import logging
import re
import shutil
import threading
from contextlib import nullcontext
from datetime import datetime
from pathlib import Path

from fastapi import Request
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, object_session

from app import aliases, business_types as bts, candidates, checks, file_texts, labels, need_texts, ontology, relations, solution_fields as sfields, visibility
from app.extract import DRM_HEADERS, extract_text, extract_text_limited
from app.ontology import mirror_folder, parse_rel, prop as P, rel_path  # noqa: F401  (경로 형식은 ontology 가 정의한다)
from app.db import AppSession
from app.models import (
    BM, Activity, AppSetting, Customer, CustomerNeed, DeletionLog, Opportunity, Partner, Project, Proposal, ResearchReport, Solution, SolutionFile, Strategy, Initiative, User, WorkspaceFile, activity_light,
)

log = logging.getLogger(__name__)


class RebuildStopped(Exception):
    """서버가 끝나서 사본 다시 만들기를 중간에 멈췄다 (형식 표시를 남기지 않으므로 다음 시작 때 다시 한다)."""
TEAM_LABEL = "팀"  # 팀 공유 기록의 팀 (사본 머리 줄 "- 팀: B팀", 연결 줄 "(경로, B팀)")
_UNSAFE = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')


def safe_name(name: str) -> str:
    """파일 이름에 쓸 수 없는 글자를 `_` 로 바꾸고 80자로 자른다."""
    cleaned = _UNSAFE.sub("_", name).strip(" .")[:80].strip(" .")
    return cleaned or "file"


def workspace_owner(f) -> tuple[str, int]:
    """공간 자료가 붙은 공간: ("strategy"|"initiative", 번호)."""
    return ("strategy", f.strategy_id) if f.strategy_id is not None else ("initiative", f.initiative_id)


def file_markdown(f: SolutionFile | WorkspaceFile, text: str) -> str:
    """자료 파일에서 뽑은 본문을 사본 형식으로 만든다 (공간 자료는 종류가 없어 이름만)."""
    if isinstance(f, WorkspaceFile):
        return f"# {f.original_name}\n\n{text}\n"
    return f"# {f.original_name} ({labels.FILE_KINDS.get(f.kind, f.kind)})\n\n{text}\n"


def _item(label: str, value) -> str | None:
    text = "" if value is None else str(value).strip()
    return f"- {label}: " + text.replace("\n", "\n  ") if text else None


def _inline(text) -> str:
    """웹에서 온 글을 한 줄로 만든다: 줄바꿈·탭은 공백 하나로, 링크를 깨는 대괄호는 뺀다."""
    return re.sub(r"\s+", " ", str(text or "")).replace("[", "").replace("]", "").strip()


def _quote(text: str) -> list[str]:
    """여러 줄 글을 인용문으로 만든다. 웹에서 온 글이 제목 줄로 시작할 수 없다."""
    return [f"> {line}".rstrip() for line in str(text).strip().splitlines()]


def _lines(*items: str | None) -> list[str]:
    return [i for i in items if i]


def _section(title: str, body: str) -> list[str]:
    body = (body or "").strip()
    return ["", f"## {title}", "", body] if body else []


TEXT_OWNERS = (  # 글 보관본(`자료글.md`)이 있는 대상: (유형, 모델, 자료 모델, 자료 행에서 대상을 가리키는 칸)
    ("solution", Solution, SolutionFile, "solution_id"),
    ("strategy", Strategy, WorkspaceFile, "strategy_id"),
    ("initiative", Initiative, WorkspaceFile, "initiative_id"),
)


def _uploaded_files(db: Session) -> list:
    """글을 뽑아 보관하는 자료 모두. 붙은 곳이 없는 공간 자료 행(있어서는 안 된다)은 폴더가 없어 뺀다."""
    return [f for model in (SolutionFile, WorkspaceFile) for f in db.scalars(select(model).order_by(model.id))
            if isinstance(f, SolutionFile) or f.strategy_id is not None or f.initiative_id is not None]


def _for_ai(a: Activity) -> bool:
    from app import minutes  # 순환을 피해 늦게

    return minutes.for_ai(a)


class KnowledgeMirror:
    def __init__(self, root: Path):
        self.root = Path(root)

    # ----- 경로 -----
    def _rel(self, obj) -> str:
        if isinstance(obj, Activity):
            return rel_path("activity", year=obj.date.year if obj.date else "undated", id=obj.id)
        if isinstance(obj, SolutionFile):
            return rel_path("solution_file", solution_id=obj.solution_id, id=obj.id, name=safe_name(obj.original_name))
        if isinstance(obj, WorkspaceFile):
            owner, owner_id = workspace_owner(obj)
            return rel_path("workspace_file", owner=owner, owner_id=owner_id, id=obj.id, name=safe_name(obj.original_name))
        if isinstance(obj, ResearchReport):
            day = (obj.created_at or datetime.now()).date().isoformat()
            return rel_path("research_report", day=day, tag=obj.area if obj.kind == "area" else obj.kind, id=obj.id)  # suggest / question
        try:
            return rel_path(ontology.type_of(obj), id=obj.id)
        except (TypeError, KeyError):
            raise TypeError(f"지원하지 않는 항목: {type(obj).__name__}") from None

    def rel_path(self, obj) -> str:
        return self._rel(obj)

    def path_for(self, obj) -> Path:
        return self.root / self._rel(obj)

    def _ref(self, name: str, obj) -> str:
        return f"{name} ({self._where(obj)})"

    def _team(self, obj) -> str:
        """팀 공유 기록(활동 기록·영업기회·제안 건·프로젝트 …)의 팀 이름, 팀이 정해지지 않았거나 공용 기록이면 빈 글.
        AI 가 읽는 지식은 팀 간 공유하므로 출처의 팀을 밝힌다 (사용자 결정 2026-12-11, app/visibility.py)."""
        if obj is None or not isinstance(obj, visibility.FILTERED):
            return ""
        session = object_session(obj)
        if session is None:
            return ""
        return visibility.team_name(session, obj)

    def _where(self, obj) -> str:
        """연결 줄 괄호 안: 사본 경로, 팀 공유 기록이면 뒤에 팀 ("opportunities/2.md, B팀"), 리서치 자료면 그 이름표."""
        if candidates.is_candidate(obj):
            return f"{self._rel(obj)}, {ontology.CANDIDATE_PLACES['candidate']}"
        team = self._team(obj)
        return f"{self._rel(obj)}, {team}" if team else self._rel(obj)

    def _team_line(self, obj) -> str | None:
        return _item(TEAM_LABEL, self._team(obj))

    # ----- 쓰기·지우기 -----
    def _write(self, path: Path, text: str) -> None:
        # 내용이 그대로면 쓰지 않는다 (속도 개선 2026-12-10): 활동 기록 하나를 저장하면 이어진 기록의 사본 여러 개를 다시 만드는데 대개는 그대로다.
        # Windows 에서는 파일 쓰기마다 백신 검사·동기화 프로그램이 따라붙어 읽기보다 훨씬 비싸다
        try:
            if path.read_text(encoding="utf-8") == text:
                return
        except (OSError, UnicodeDecodeError):
            pass
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def sync(self, obj) -> None:
        if isinstance(obj, Activity):
            for old in (self.root / mirror_folder("activity")).glob(f"*/{obj.id}.md"):
                old.unlink(missing_ok=True)
            if visibility.is_chat_work(obj) or not _for_ai(obj):  # 팀 대화에서 나온 일, 확인 전 회의록·"원문만" 기록은 AI 가 읽는 사본에 두지 않는다 (2026-12-31, app/minutes.py)
                return
        self._write(self.path_for(obj), self.render_text(obj))

    def render_text(self, obj) -> str:
        """사본 글 (쓰지 않고 돌려준다). AI 동료 대화가 대상의 지금 상태로 읽는다."""
        render = {
            Solution: self._solution,
            Customer: self._customer,
            Project: self._project,
            Opportunity: self._opportunity,
            BM: self._bm,
            Partner: self._partner,
            Activity: self._activity,
            ResearchReport: self._report,
            Strategy: self._strategy,
            Initiative: self._initiative,
        }.get(type(obj))
        if render is None:
            raise TypeError(f"지원하지 않는 항목: {type(obj).__name__}")
        session = object_session(obj)
        with visibility.without_chat_work(session) if session is not None else nullcontext():  # 사본과 AI 대화 글에는 우리 팀 것이라도 팀 대화에서 나온 일을 넣지 않는다
            lines = render(obj)
            if type(obj) in CONNECTED:
                lines = lines + self._connections(obj)
        return "\n".join(lines).rstrip() + "\n"

    def remove(self, obj) -> None:
        if isinstance(obj, Solution):
            shutil.rmtree(self.root / ontology.mirror_dir("solution", id=obj.id), ignore_errors=True)
        elif isinstance(obj, Activity):
            for old in (self.root / mirror_folder("activity")).glob(f"*/{obj.id}.md"):
                old.unlink(missing_ok=True)
        else:
            self.path_for(obj).unlink(missing_ok=True)
            if isinstance(obj, (Strategy, Initiative)):  # 공간 자료 사본 폴더도 함께
                shutil.rmtree(self.root / "workspaces" / ontology.type_of(obj) / str(obj.id), ignore_errors=True)

    def write_file_text(self, f: SolutionFile | WorkspaceFile, text: str) -> None:
        self._write(self.path_for(f), text)

    def remove_file_text(self, f: SolutionFile | WorkspaceFile) -> None:
        self.path_for(f).unlink(missing_ok=True)

    def keep_file_text(self, uploads_dir: Path, f: SolutionFile | WorkspaceFile, text: str) -> None:
        """올린 자료에서 뽑은 글을 보관본(솔루션·사업 방향·과제마다 하나인 md, `app/file_texts.py`)에 남기고 AI 가 읽는 사본을 쓴다 (커밋한 뒤에 부른다)."""
        file_texts.save(uploads_dir, f, text)
        self.write_file_text(f, file_markdown(f, text))

    def _copied_text(self, f: SolutionFile | WorkspaceFile) -> str | None:
        """이미 있는 사본의 본문 (보관본이 생기기 전에 올린 자료). 없거나 글이 아니면 None, 잠겨 못 읽으면 OSError."""
        try:
            raw = self.path_for(f).read_bytes()
        except FileNotFoundError:
            return None
        if any(raw.startswith(h) for h in DRM_HEADERS):
            return None
        try:
            return raw.decode("utf-8").replace("\r\n", "\n").partition("\n\n")[2].strip() or None
        except UnicodeDecodeError:
            return None

    def _save_if_alive(self, db: Session, uploads_dir: Path, f: SolutionFile | WorkspaceFile, text: str, note: str) -> None:
        """그 사이 지운 자료의 글을 되살리지 않게, 지우기와 같은 잠금 안에서 행이 아직 있는지 보고 남긴다."""
        with file_texts.LOCK, Session(db.get_bind()) as reader:
            row = reader.get(type(f), f.id)
            if row is not None:
                file_texts.save(uploads_dir, row, text, note=note)

    def keep_texts(self, db: Session, uploads_dir: Path, *, stop: threading.Event | None = None, extract_timeout_s: float | None = None) -> None:
        """보관본에 없는 자료의 글을 채운다: 이미 있는 사본에서 옮기고, 읽었다고 적혔는데 사본도 없으면 원본에서 한 번 읽는다.
        서버를 시작할 때마다, 그리고 사본을 지우기 전에 부른다. 옮기지 못하면(잠김·디스크) 예외를 올려 사본을 지우지 않게 한다."""
        for f in _uploaded_files(db):
            if stop is not None and stop.is_set():
                raise RebuildStopped
            if file_texts.load(uploads_dir, f) is not None:
                continue
            text = self._copied_text(f)
            if text is not None:
                self._save_if_alive(db, uploads_dir, f, text, "옛 사본에서 옮긴 때")
                if f.extract_status != "ok":
                    f.extract_status = "ok"
                    db.commit()
            elif f.extract_status == "ok":
                self._rebuild_file_text(db, f, uploads_dir, extract_timeout_s)

    def sweep_texts(self, db: Session, uploads_dir: Path) -> None:
        """지울 때 못 지운 글을 서버를 시작할 때 정리한다 (`file_texts.sweep`). **삭제 기록(`deletion_logs`)에 남은 자료·솔루션·사업 방향·과제의 글만** 지운다:
        DB 에 없다는 것만으로는 지우지 않는다 (DB 가 비었거나 옛 백업으로 되돌린 때 모두 사라지지 않게). 앱이 만든 md 와 사본만 지우고 올린 원본은 건드리지 않는다."""
        def logged(kind: str, ids: set[int]) -> set[int]:
            return {i for i in ids if db.scalar(select(DeletionLog.id).where(DeletionLog.target_type == kind, DeletionLog.target_id == i).limit(1)) is not None}

        def numbers(folder: Path) -> set[int]:
            return {int(p.name) for p in folder.iterdir() if p.is_dir() and p.name.isdecimal()} if folder.is_dir() else set()

        for kind, model, file_model, column in TEXT_OWNERS:
            root, copies = Path(uploads_dir) / file_texts.FOLDERS[kind], self.root / file_texts.FOLDERS[kind]  # 사본도 같은 이름의 폴더에 있다
            for number in sorted(numbers(root) | numbers(copies)):
                folder = root / str(number)
                try:
                    owner = db.get(model, number)
                    if owner is None:
                        if logged(kind, {number}):
                            file_texts.drop_all(folder)
                            shutil.rmtree(copies / str(number), ignore_errors=True)
                        continue
                    if not file_texts.made_files(folder):
                        continue
                    found = file_texts.numbers_in(folder)
                    live = {i for i in found if (f := db.get(file_model, i)) is not None and getattr(f, column) == number}
                    file_texts.sweep(folder, owner.name if kind == "solution" else owner.title, live,
                                     logged("solution_file" if file_model is SolutionFile else "workspace_file", found - live))
                except OSError:
                    log.exception("%s %s번의 자료 글을 정리하지 못했어요 (다음 시작 때 다시 해요)", ontology.label(kind), number)

    def _rebuild_file_text(self, db: Session, f: SolutionFile | WorkspaceFile, uploads_dir: Path, extract_timeout_s: float | None) -> None:
        """자료 하나의 사본을 쓴다. 보관본에 글이 있으면 원본은 열지 않는다 (나중에 DRM 이 걸려도 글과 상태가 남는다).
        글이 없을 때만 원본을 읽어 보관본까지 채운다."""
        text = file_texts.load(uploads_dir, f)
        status = "ok"
        if text is None:
            path = file_texts.folder_for(uploads_dir, f) / f.stored_name
            result = extract_text(path) if extract_timeout_s is None else extract_text_limited(path, extract_timeout_s)
            status = result.status
            if status == "ok":
                text = result.text
                self._save_if_alive(db, uploads_dir, f, text, "글 뽑은 때")
        if f.extract_status != status:
            f.extract_status = status
            db.commit()
        if text is not None:
            self.write_file_text(f, file_markdown(f, text))

    def rebuild_all(self, db: Session, uploads_dir: Path, *, stop: threading.Event | None = None,
                    extract_timeout_s: float | None = None) -> None:
        """사본 폴더를 비우고 DB 의 모든 항목과 자료 텍스트를 새로 쓴다. 자료의 글은 비우기 전에 보관본에 옮기고 거기서 다시 쓴다.

        `stop` 이 세워지면 다음 항목 앞에서 `RebuildStopped` 로 멈춘다 (서버 종료). `extract_timeout_s` 가 있으면 자료 파일 하나의
        글 읽기를 그 초까지만 기다린다 (서버 시작 뒤 뒤에서 돌 때). 자료의 읽기 상태는 파일마다 바로 커밋해 쓰기 잠금을 길게 잡지 않는다."""
        def check_stop() -> None:
            if stop is not None and stop.is_set():
                raise RebuildStopped

        self.keep_texts(db, uploads_dir, stop=stop, extract_timeout_s=extract_timeout_s)
        shutil.rmtree(self.root, ignore_errors=True)
        self.root.mkdir(parents=True, exist_ok=True)
        for model in (Solution, Customer, Project, Opportunity, BM, Partner, Activity, Strategy, Initiative):
            check_stop()
            for obj in db.scalars(select(model).order_by(model.id).execution_options(**candidates.WITH)):  # 리서치 자료의 사본도 둔다 (AI 대화가 읽는다)
                self.sync(obj)
        check_stop()
        for report in db.scalars(select(ResearchReport).where(ResearchReport.status == "done").order_by(ResearchReport.id)):
            self.sync(report)
        db.commit()
        for f in _uploaded_files(db):
            check_stop()
            self._rebuild_file_text(db, f, uploads_dir, extract_timeout_s)
        db.commit()

    # ----- 연결 구역: 화면의 "연결된 것" 과 같은 related() 에서 만든다 -----
    def _item_ref(self, item) -> str:
        """연결 항목 하나: 이름과 사본 경로. 사본이 없는 것은 이름만 (고객 니즈·후속 조치는 나온 활동 기록의 경로)."""
        o = item.obj
        try:
            if item.type in relations.MIRRORED_TYPES or item.type in ("research_report", "suggestion"):
                return f"{_inline(item.label)} ({self._where(o)})"
            if item.type in ("customer_need", "follow_up"):
                if o.activity is None:  # 직접 추가한 고객 니즈 (2026-11-27)
                    return f"{_inline(item.label)} ({ontology.NEED_SOURCE_DIRECT})"
                return f"{_inline(item.label)} ({self._where(o.activity)})"
        except TypeError:
            pass
        team = self._team(o)
        if item.type == "proposal":
            return f"{_inline(item.label)} (제안 건 {item.id}번{', ' + team if team else ''})"
        return f"{_inline(item.label)} ({team})" if team else _inline(item.label)

    def _connections(self, obj) -> list[str]:
        """"## 연결" 구역. 한 카드의 연결 구역을 만들다 실패해도 (잘못된 행 하나 때문에) 그 구역만 건너뛰고 나머지 카드는 그대로 쓴다.
        그래야 사본이 반쯤만 만들어진 채 남거나 시작할 때마다 같은 오류로 다시 멈추지 않는다 (실패는 로그에 남는다)."""
        try:
            return self._connections_section(obj)
        except Exception:  # noqa: BLE001
            log.warning("연결 구역을 만들지 못해 건너뜁니다: %s %s", type(obj).__name__, getattr(obj, "id", None), exc_info=True)
            return []

    def _connections_section(self, obj) -> list[str]:
        """"## 연결" 구역 본문. 따라가기는 별도 읽기 세션에서 한다 (커밋된 내용을 읽고, 부르는 쪽 세션의 객체 상태를 건드리지 않는다)."""
        session = object_session(obj)
        if session is None:
            return []
        with AppSession(session.get_bind()) as reader:
            found = reader.get(type(obj), obj.id)
            if found is None:  # 아직 커밋 전인 새 항목: 연결 구역은 다음에 다시 쓸 때 채워진다
                return []
            groups = relations.related(reader, found, viewer=None, exclude=(*CARD_EXCLUDE, *OWN_SECTIONS.get(type(obj), ())), limit=CARD_LIMIT)
            if not groups:
                return []
            out = ["", f"## {CONNECTIONS_HEADING}", ""]
            for g in groups:
                items = [i for i in g.items if not isinstance(i.obj, Activity) or _for_ai(i.obj)]
                if not items:
                    continue
                more = f" 외 {g.hidden}건" if g.hidden else ""
                title = f"{g.label} (건너서)" if g.derived else g.label
                out.append(f"- {title}: " + ", ".join(self._item_ref(i) for i in items) + more)
            return out if len(out) > 3 else []

    # ----- 항목별 본문 -----
    def _activity_log(self, activities: list[Activity]) -> list[str]:
        activities = [a for a in activities if _for_ai(a) and not visibility.is_chat_work(a)]  # 이미 읽어 둔 연결에 남아 있을 수 있다
        if not activities:
            return []
        # 최신순, 날짜 없는 활동은 맨 뒤
        ordered = sorted(
            activities,
            key=lambda a: (a.date is not None, a.date.toordinal() if a.date else 0, a.id),
            reverse=True,
        )
        out = ["", f"## {ontology.label('activity')}", ""]
        for a in ordered:
            when = a.date.isoformat() if a.date else "날짜 없음"
            out.append(f"- {when} {a.title or '(제목 없음)'} ({self._where(a)})")
        return out

    def _linked_activities(self, obj, column) -> list[Activity]:
        session = object_session(obj)
        if session is None:
            return []
        return list(session.scalars(select(Activity).where(column.any(id=obj.id)).options(*activity_light())))  # 목록 줄은 날짜·제목뿐: 원문은 읽지 않는다

    @staticmethod
    def _ai_line(obj) -> str | None:
        """올리기·리서치로 AI가 만든 기록에만 "- AI 생성: 예 (…)" 한 줄 (아니면 줄 없음). 이미 있는 사본은 그 기록을 다시 저장하거나 `rebuild-knowledge` 때 바뀐다."""
        return _item(ontology.AI_GENERATED_LABEL, ontology.ai_generated_note(obj))

    def _solution(self, s: Solution) -> list[str]:
        out = [f"# {s.name}", ""]
        out += _lines(
            f"- {ontology.CANDIDATE_PLACE_LABEL}: {ontology.CANDIDATE_PLACES['candidate']} ({ontology.CANDIDATE_NOTE})" if candidates.is_candidate(s) else None,
            self._ai_line(s),
            _item(P("solution", "stage"), labels.STAGES.get(s.stage, s.stage)) if not candidates.is_candidate(s) else None,
            f"- {P('solution', 'partner')}: {self._ref(s.partner.name, s.partner)}" if s.partner else None,
            _item(P("solution", "tags"), s.tags),
            _item(P("solution", "summary"), s.summary),
            _item(P("solution", "usage_direction"), s.usage_direction),
            _item(P("solution", "applicable_types"), s.applicable_types),
            _item(P("solution", "business_types"), bts.solution_text(s)),
            _item(P("solution", "field"), sfields.name_of(s)),
        )
        out += _section(P("solution", "description"), s.description)
        out += _section("담당자 메모", s.candidate_memo)  # 리서치 자료에 사람이 덧붙인 글 (AI 대화가 함께 읽는다)
        if s.files:
            out += ["", f"## {ontology.label('solution_file')}", ""]
            out += [
                f"- {labels.FILE_KINDS.get(f.kind, f.kind)}: {f.original_name} ({self._rel(f)})"
                for f in sorted(s.files, key=lambda f: f.id)
            ]
        out += self._bm_lines(s.bms) + self._opportunity_lines(s.opportunities, heading=f"{ontology.label('opportunity')} (검토 중)")
        return out + self._activity_log(list(s.activities))

    def _bm_lines(self, bms) -> list[str]:
        if not bms:
            return []
        return ["", f"## {ontology.label('bm')}", ""] + [f"- {self._ref(b.name, b)}" for b in sorted(bms, key=lambda b: b.id)]

    def _opportunity_lines(self, opps, heading: str | None = None, stage: bool = False) -> list[str]:
        if not opps:
            return []
        out = ["", f"## {heading or ontology.label('opportunity')}", ""]
        for o in sorted(opps, key=lambda o: o.id):
            out.append(f"- {self._ref(o.name, o)}" + (f" ({ontology.OPPORTUNITY_STAGES.get(o.stage, o.stage)})" if stage else ""))
        return out

    @staticmethod
    def _contact_lines(company) -> list[str]:
        """"## 담당자" 구역 (영업 D): 줄마다 이름 · 직함 · 역할 · 휴대폰 · 이메일. 담당자 자체 사본은 없다."""
        if not company.contacts:
            return []
        out = ["", f"## {ontology.label('contact')}", ""]
        for c in company.contacts:
            out.append("- " + " · ".join(x for x in (c.name, c.title, ontology.CONTACT_ROLES.get(c.role, ""), c.phone, c.email) if x))
        return out

    def _customer(self, c: Customer) -> list[str]:
        out = [f"# {c.name}", ""]
        out += _lines(self._ai_line(c), _item("다른 이름", ", ".join(aliases.of(c))), _item("업종", c.industry), _item("연락처", c.contact), _item("메모", c.memo))
        if c.partner is not None:  # 같은 회사인 파트너 (AI가 경로를 따라갈 수 있게)
            out.append(f"- {ontology.term('same_company')}: {ontology.label('partner')} {self._ref(c.partner.name, c.partner)}")
        out += self._contact_lines(c)
        if c.projects:
            out += ["", f"## {ontology.label('project')}", ""]
            out += [f"- {self._ref(b.name, b)}" for b in sorted(c.projects, key=lambda b: b.id)]
        out += self._opportunity_lines(c.opportunities, stage=True)
        out += self._need_lines(c)
        return out + self._activity_log(self._linked_activities(c, Activity.customers))

    def _need_source(self, n: CustomerNeed) -> str:
        """니즈가 나온 활동 기록의 경로, 없으면 "직접 입력" (팀 대화에서 나온 기록은 AI 가 읽지 않으므로 적지 않는다)."""
        return self._where(n.activity) if n.activity is not None and not visibility.is_chat_work(n.activity) else ontology.NEED_SOURCE_DIRECT

    def _need_lines(self, c: Customer) -> list[str]:
        session = object_session(c)
        lines = need_texts.mirror_lines(session, c.id, self._need_source, lambda o: self._ref(o.name, o)) if session is not None and c.id is not None else []
        return ["", f"## {ontology.label('customer_need')}", "", *lines] if lines else []

    def _project(self, b: Project) -> list[str]:
        out = [f"# {b.name}", ""]
        out += _lines(
            self._team_line(b),
            f"- {P('project', 'customer')}: {self._ref(b.customer.name, b.customer)}" if b.customer else None,
            _item(P("project", "period"), b.period),
            _item(P("project", "status"), b.status),
            _item(P("project", "description"), b.description),
            f"- {P('project', 'bm')}: {self._ref(b.bm.name, b.bm)}" if b.bm else None,
            _item("메모", b.memo),
        )
        session = object_session(b)
        came_from = list(session.scalars(select(Opportunity).where(Opportunity.project_id == b.id))) if session is not None else []
        out += self._opportunity_lines(came_from, heading=f"{ontology.label('opportunity')} (이 프로젝트가 된 것)")
        return out + self._activity_log(self._linked_activities(b, Activity.projects))

    def _opportunity(self, o: Opportunity) -> list[str]:
        out = [f"# {o.name}", ""]
        out += _lines(
            self._team_line(o),
            f"- {P('opportunity', 'customer')}: {self._ref(o.customer.name, o.customer)}",
            _item(P("opportunity", "contacts"), " · ".join(" ".join(x for x in (c.name, c.title, ontology.CONTACT_ROLES.get(c.role, "")) if x) for c in o.contacts)),
            _item(P("opportunity", "stage"), ontology.OPPORTUNITY_STAGES.get(o.stage, o.stage)),
            _item(P("opportunity", "business_types"), ontology.business_types_text(o.business_types)),
            f"- {P('opportunity', 'bm')}: {self._ref(o.bm.name, o.bm)}" if o.bm else None,
            f"- {P('opportunity', 'project')}: {self._ref(o.project.name, o.project)}" if o.project else None,
            *self._opportunity_progress(o),
            _item(P("opportunity", "memo"), o.memo),
        )
        session = object_session(o)
        needs = list(session.scalars(select(CustomerNeed).where(CustomerNeed.opportunity_id == o.id).order_by(CustomerNeed.activity_id, CustomerNeed.position))) \
            if session is not None else []
        if needs:
            out += ["", f"## {P('opportunity', 'needs')}", ""]
            for n in needs:
                out.append(f"- {' '.join(n.content.split())} ({self._need_source(n)})")
        out += self._won_solutions(o)
        sent, only_reviewed = self._sent_and_reviewed(o)
        for heading, rows in ((ontology.OPPORTUNITY_SENT_LABEL, sent), (ontology.OPPORTUNITY_NOT_SENT_LABEL if sent else P("opportunity", "solutions"), only_reviewed)):
            if rows:
                out += ["", f"## {heading}", "", *(f"- {self._ref(s.name, s)}" for s in sorted(rows, key=lambda s: s.id))]
        return out

    def _won_solutions(self, o: Opportunity) -> list[str]:
        """이번 수주에서 남긴 솔루션 (app/won_solutions.py). 안 적은 건은 아무것도 쓰지 않고, 미리 골라 둔 그대로면 확인하지 않았다고 함께 적는다."""
        from app import won_solutions

        session = object_session(o)
        got = won_solutions.shown(session, o) if session is not None and o.id is not None else None
        if not got or not got["state"]:
            return []
        rows = [f"- {self._ref(s.name, s)}" for s in sorted(got["rows"], key=lambda s: s.id)]
        rows += [f"- 지운 {ontology.label('solution')} {got['gone']}개"] if got["gone"] else [] if rows else ["- 없음"]
        return ["", f"## {P('opportunity', 'won_solutions')}{'' if got['sure'] else ' (' + ontology.WON_SOLUTIONS_UNSURE + ')'}", "", *rows]

    @staticmethod
    def _sent_and_reviewed(o: Opportunity) -> tuple[list[Solution], list[Solution]]:
        """(고른 방향으로 제안한 솔루션, 검토만 한 솔루션). 고른 방향이 없으면 앞은 비고 뒤는 검토 솔루션 모두다. 세는 기준은 `sent_solutions.of` 하나 (닫힌 건은 닫을 때, 진행 중인 건은 지금).
        제안은 이 영업기회를 보는 사람이면 모두 볼 수 있는 것만 쓴다: 팀이 정해지지 않은 제안과, 담당과 만든 사람이 한 팀일 때 그 팀의 제안."""
        from app import sent_solutions

        session = object_session(o)
        if session is None or o.id is None:
            return [], list(o.solutions)
        maker = session.get(User, o.created_by_id) if o.created_by_id is not None else None
        team = o.owner.team_id if o.owner is not None else None
        if maker is not None and maker.team_id != team:
            team = None
        seen = visibility.belongs(Proposal, None) if team is None else or_(visibility.belongs(Proposal, None), visibility.belongs(Proposal, team))
        at = None if o.stage in ontology.OPPORTUNITY_CLOSED_STAGES else {}
        ids = sent_solutions.of(session, {o.id: o.stage}, seen, at, lambda was: was.get("team_id") in (None, team)).get(o.id, set())
        sent = list(session.scalars(select(Solution).where(Solution.id.in_(ids), Solution.candidate_since.is_(None)))) if ids else []
        return sent, [s for s in o.solutions if s.id not in ids]

    @staticmethod
    def _opportunity_progress(o: Opportunity) -> list[str | None]:
        """진행 칸 줄 (영업 A 단계): 예상 금액·예상 수주일·담당(팀)·다음 할 일(날짜)·수주·실패 사유와 메모. 빈 칸은 쓰지 않는다."""
        from app import money

        owner = None
        if o.owner is not None:
            name = o.owner.name or o.owner.username
            owner = f"{name} ({o.owner.team.name})" if o.owner.team is not None else name
        nxt = None
        if o.next_step:
            nxt = o.next_step + (f" ({o.next_step_due.isoformat()})" if o.next_step_due else "")
        reason = ontology.close_reasons(o.stage).get(o.close_reason or "")
        return [
            _item(P("opportunity", "amount"), money.format_amount(o.amount)),
            _item(P("opportunity", "expected_close"), o.expected_close.isoformat() if o.expected_close else ""),
            _item(P("opportunity", "owner"), owner or ""),
            _item(P("opportunity", "next_step"), nxt or ""),
            _item(ontology.OPPORTUNITY_STAGES[o.stage] + " " + P("opportunity", "close_reason"), reason or "") if reason else None,
            _item(P("opportunity", "close_note"), o.close_note) if reason else None,
            _item(P("opportunity", "checks"), ", ".join(name for code, name in ontology.OPPORTUNITY_CHECK_ITEMS.items()
                                                          if code in {c.item for c in o.checks})),  # 확인 항목 (영업 B, 목록 순서)
        ]

    def _bm(self, b: BM) -> list[str]:
        out = [f"# {b.name}", ""]
        new = b.kind == ontology.BM_KIND_NEW
        out += _lines(
            _item(P("bm", "kind"), ontology.BM_KINDS.get(b.kind or ontology.BM_KIND_EXISTING, "")),  # 사업기획 (2026-11-27): 개발 중인 BM 을 운영 BM 과 가른다
            _item(P("bm", "dev_stage"), ontology.BM_DEV_STAGES.get(b.dev_stage or "", "")) if new else None,
            _item(P("bm", "dept"), b.dept) if not new else None,
            _item(P("bm", "op_status"), ontology.BM_OP_STATUSES.get(b.op_status or "", "")) if not new else None,
            _item(P("bm", "summary"), b.summary), _item(P("bm", "business_type"), ontology.BUSINESS_TYPES.get(b.business_type or "", "")),
            _item(P("bm", "target_customers"), b.target_customers),
            _item(P("bm", "revenue_model"), b.revenue_model), _item(P("bm", "memo"), b.memo),
        )
        if b.solutions:
            out += ["", f"## {P('bm', 'solutions')}", ""]
            out += [f"- {self._ref(s.name, s)}" for s in sorted(b.solutions, key=lambda s: s.id)]
        if b.projects:
            out += ["", f"## {P('bm', 'projects')}", ""]
            out += [f"- {self._ref(p.name, p)}" for p in sorted(b.projects, key=lambda p: p.id)]
        return out + self._opportunity_lines(b.opportunities, stage=True)

    def _strategy(self, s: Strategy) -> list[str]:
        period = " ~ ".join(d.isoformat() for d in (s.period_start, s.period_end) if d) if (s.period_start or s.period_end) else ""
        out = [f"# {s.title}", ""]
        out += _lines(_item(P("strategy", "status"), ontology.STRATEGY_STATUSES.get(s.status, s.status)), _item(P("strategy", "period"), period))
        for key, text in (("consensus", s.consensus), ("body", s.body), ("instructions", s.instructions)):
            if (text or "").strip():
                out += ["", f"## {P('strategy', key)}", "", text.strip()]
        if s.files:
            out += ["", f"## {P('strategy', 'files')}", ""]
            out += [f"- {self._ref(f.original_name, f)}" for f in s.files if f.extract_status == "ok"] or ["- (글을 뽑은 자료 없음)"]
        return out

    def _initiative(self, i: Initiative) -> list[str]:
        out = [f"# {i.title}", ""]
        out += _lines(
            _item(P("initiative", "kind"), ontology.INITIATIVE_KINDS.get(i.kind, i.kind)),
            _item(P("initiative", "status"), ontology.INITIATIVE_STATUSES.get(i.status, i.status)),
            _item(P("initiative", "owner"), (i.owner.name or i.owner.username) if i.owner else ""),
            _item(P("initiative", "due"), i.due.isoformat() if i.due else ""),
            _item(P("initiative", "strategy"), self._ref(i.strategy.title, i.strategy) if i.strategy else ""),
        )
        for key, text in (("description", i.description), ("progress", i.progress), ("instructions", i.instructions)):
            if (text or "").strip():
                out += ["", f"## {P('initiative', key)}", "", text.strip()]
        if i.files:
            out += ["", f"## {P('initiative', 'files')}", ""]
            out += [f"- {self._ref(f.original_name, f)}" for f in i.files if f.extract_status == "ok"] or ["- (글을 뽑은 자료 없음)"]
        return out

    def _partner(self, p: Partner) -> list[str]:
        out = [f"# {p.name}", ""]
        out += _lines(self._ai_line(p), _item("다른 이름", ", ".join(aliases.of(p))), _item("연락처", p.contact), _item("소개", p.description), _item("메모", p.memo))
        if p.customer is not None:
            out.append(f"- {ontology.term('same_company')}: {ontology.label('customer')} {self._ref(p.customer.name, p.customer)}")
        out += self._contact_lines(p)
        if p.solutions:
            out += ["", "## 솔루션", ""]
            out += [f"- {self._ref(s.name, s)}" for s in sorted(p.solutions, key=lambda s: s.id)]
        return out + self._activity_log(self._linked_activities(p, Activity.partners))

    def _activity(self, a: Activity) -> list[str]:
        out = [f"# {a.title or '(제목 없음)'}", ""]
        out += _lines(
            self._team_line(a),
            self._ai_line(a),
            _item(P("activity", "kind"), labels.ACTIVITY_KINDS.get(a.kind, a.kind)),
            _item(P("activity", "date"), a.date.isoformat() if a.date else ""),
            _item(ontology.label("solution"), ", ".join(self._ref(s.name, s) for s in a.solutions)),
            _item(ontology.label("customer"), ", ".join(self._ref(c.name, c) for c in a.customers)),
            _item(P("activity", "projects"), ", ".join(self._ref(b.name, b) for b in a.projects)),
            _item(ontology.label("partner"), ", ".join(self._ref(p.name, p) for p in a.partners)),
            _item(ontology.label("opportunity"), ", ".join(self._ref(o.name, o) for o in a.opportunities)),
            _item(P("activity", "contacts"), ", ".join(" ".join(x for x in (p.name, p.title) if x) for p in a.contacts)),
        )
        out += _section(P("activity", "summary_md"), a.summary_md)
        follow = []
        for fu in a.follow_ups:
            mark = "x" if fu.done else " "
            extra = ", ".join(
                p for p in (
                    f"담당 {fu.owner}" if fu.owner else "",
                    f"기한 {fu.due.isoformat()}" if fu.due else "",
                ) if p
            )
            follow.append(f"- [{mark}] {fu.task}" + (f" ({extra})" if extra else ""))
        out += _section(P("activity", "follow_ups"), "\n".join(follow))
        signals = []
        for n in a.needs:
            who = n.customer_name
            if n.customer is not None:  # 등록된 고객 기록과 연결된 줄
                who = f"{who} ({self._ref(n.customer.name, n.customer)})" if who else self._ref(n.customer.name, n.customer)
            line = f"- {who}: {n.content}" if who else f"- {n.content}"
            opp = object_session(a).get(Opportunity, n.opportunity_id) if n.opportunity_id is not None and object_session(a) is not None else None
            signals.append(line + (f" → {ontology.label('opportunity')} {self._ref(opp.name, opp)}" if opp is not None else ""))
        out += _section(P("activity", "demand_signals"), "\n".join(signals))
        return out + _section(P("activity", "raw_text"), a.raw_text)

    def _report(self, r: ResearchReport) -> list[str]:
        if r.kind == "question":
            return self._question_report(r)
        is_area = r.kind == "area"
        out = [f"# {r.title or ('리서치 보고서' if is_area else '발굴 방향 제안')}", ""]
        out += _lines(
            _item("분야", labels.RESEARCH_AREAS.get(r.area, r.area)) if is_area else _item("종류", "발굴 방향 제안"),
            _item("작성일", r.created_at.date().isoformat() if r.created_at else ""),
        )
        if is_area:
            out += ["", "## 동향"]
            for t in r.trends or []:
                out += ["", f"### {_inline(t.get('headline'))}"]
                if str(t.get("summary") or "").strip():
                    out += [""] + _quote(t["summary"])
                links = [
                    f"- [{_inline(s.get('title')) or _inline(s.get('url'))}]({s.get('url', '')})"
                    + ("" if s.get("opened", True) else " (검색 결과 링크, 본문 미확인)")
                    for s in t.get("sources", [])
                ]
                out += ([""] + links) if links else ["", f"- {checks.NO_LINK_NOTE}"]
        else:
            out += ["", "## 발굴 방향 제안"]
            for sug in r.suggestions or []:
                kind = labels.SUGGESTION_KINDS.get(sug.get("kind"), sug.get("kind", ""))
                out += ["", f"### [{kind}] {sug.get('title', '')}", ""]
                out += _lines(
                    _item("내용", sug.get("detail")),
                    _item(ontology.term("reason"), sug.get("reason")),
                    _item("대상 솔루션 id", ", ".join(str(i) for i in sug.get("solution_ids", []))),
                    _item(ontology.term("source"), ", ".join(sug.get("sources", []))),
                )
        return out + _section("시사점", "\n".join(f"- {_inline(i)}" for i in r.insights or []))


    def _question_report(self, r: ResearchReport) -> list[str]:
        """질문 리서치: 의뢰(주제·질문·기한)와 질문별 답(결론·출처·확인 못 한 점)."""
        req = r.request or {}
        out = [f"# {_inline(r.title) or '질문 리서치'}", ""]
        out += _lines(
            _item("종류", ontology.REPORT_KINDS["question"]),
            _item("주제", req.get("topic")),
            _item("기한", req.get("due")),
            _item("작성일", r.created_at.date().isoformat() if r.created_at else ""),
        )
        out += ["", "## 질문별 답"]
        for i, a in enumerate(r.answers or [], start=1):
            if not isinstance(a, dict):
                continue
            out += ["", f"### 질문 {i}. {_inline(a.get('question'))}"]
            if str(a.get("answer") or "").strip():
                out += [""] + _quote(a["answer"])
            links = [
                f"- [{_inline(s.get('title')) or _inline(s.get('url'))}]({s.get('url', '')})"
                + (f" ({_inline(s.get('date'))})" if s.get("date") else "")
                + ("" if s.get("opened", True) else " (검색 결과 링크, 본문 미확인)")
                for s in a.get("sources") or [] if isinstance(s, dict)
            ]
            out += ([""] + links) if links else ["", f"- {checks.NO_LINK_NOTE}"]
            unverified = [f"- {_inline(u)}" for u in a.get("unverified") or [] if str(u).strip()]
            if unverified:
                out += ["", "확인하지 못한 점:", *unverified]
        return out + _section("시사점", "\n".join(f"- {_inline(i)}" for i in r.insights or []))


CONNECTED = (Solution, Customer, Partner, Project, Opportunity, BM, Strategy, Initiative)  # "## 연결" 구역이 있는 사본
CONNECTIONS_HEADING = "연결"
CARD_LIMIT = 8  # 그룹마다 적는 항목 수 (나머지는 "외 N건")
OWN_SECTIONS = {Customer: ("R10",)}  # 자기 구역에 빠짐없이 적은 관계: "## 연결" 에 앞의 몇 건만 다시 적지 않는다
CARD_EXCLUDE = ("R3", "R19", "R21", "R22", *ontology.UNMIRRORED)  # 사본이 이미 따로 적은 것(자료), 올리기 묶음에 닿는 것(열 수 있는 사람만 보인다), 사본에 넣지 않는 관계(업무 보고)
KNOWLEDGE_FORMAT = 25  # (25: 영업기회 날짜 이름을 "결정될 날"과 "결재일"로 (2027-01-01). 24: 수주·실패의 "사유"를 "까닭"으로 (2027-01-01). 23: 화면과 같은 말로 이름표를 바꿈 — 단계, 활동 종류, 연결 이름 (직관성 개선 2027-01-01). 22: 고객 사본의 "## 고객 니즈" 구역에 니즈 전부와 상태·분야·영업기회 (2027-01-01, 전에는 "## 연결" 에 8건까지). 21: 팀 공유 기록(활동 기록·영업기회·프로젝트)의 "- 팀: …" 줄과 연결 줄의 "(경로, 팀)" — 출처의 팀을 밝힌다 (팀 보기 범위, 사용자 결정 2026-12-11). 20: BM 유형 이름을 "사업 모델"로 — 솔루션 사본의 "## 사업 모델" 등 (7차 비평 F4). 19: "## 연결" 의 BM 보는 이름을 "사업 모델"로, D14 이름 "아직 제안하지 않은 솔루션" (화면 이름 통일, 재비평 3차). 18: BM 사본의 "- 구분: 사업 모델" (옛 운영 사업), 과제·BM 사본의 "## 연결" 에 R55 과제 ↔ 신규 사업 (2026-12-02 업무 절차 재편). 17: BM 사본의 "- 구분"·"- 개발 단계"·"- 담당 부서"·"- 운영 상태" 줄 (사업기획). 16: 활동 기록 사본의 "- 참석한 담당자: …" 줄 (담당자 부담 줄이기). 15: 고객·파트너 사본의 "## 담당자" 구역, 영업기회 사본의 "- 고객 담당자: …" 줄 (영업 D). 14: 사업 방향·과제 사본과 공간 자료, 다른 사본의 "## 연결" 에 과제 (AI 코워크 ①). 13: 영업기회 사본의 "- 확인 항목: …" 줄 (영업 B). 12: 영업기회 사본의 예상 금액·예상 수주일·담당·다음 할 일·수주·실패 사유 줄 (영업 A). 11: 솔루션 분야 줄(베타 AD)과 고객·파트너의 다른 이름 줄(베타 AE)을 함께 넣은 형식. 10: 솔루션 사본의 "- 분야: …" 줄 (베타 AD). 9: 솔루션 사본의 "- 가능한 사업방식: …" 줄, 영업기회의 "- 검토 사업방식: …" 줄, BM 의 "- 대표 사업방식: …" 줄 (베타 Y). 8: AI가 만든 기록의 "- AI 생성: 예 (…)" 줄. 7: "## 연결" 구역의 관계 이름과 따라가서 얻는 묶음이 바뀜. 6: 솔루션·고객·파트너·프로젝트·영업기회·BM 사본의 "## 연결" 구역) # 사본의 폴더·제목 형식이 바뀌면 올린다 (2: 프로젝트 폴더 projects/, 통일한 용어. 3: 고객 니즈 줄에 연결된 고객 기록 경로. 4: 파트너·고객의 "같은 회사" 줄. 5: BM·영업기회 사본과 고객·프로젝트·솔루션·활동 기록의 연결 줄)
FORMAT_KEY = "knowledge_format"


def rebuild_if_stale(mirror: KnowledgeMirror, db: Session, uploads_dir: Path, *, stop: threading.Event | None = None,
                     extract_timeout_s: float | None = None) -> bool:
    """사본 형식이 바뀌었거나 옛 폴더(businesses/)가 남아 있으면 사본 전체를 한 번 다시 만든다 (사본이라 지워도 DB 는 그대로).
    다시 만든 뒤 표시를 남겨 두 번 하지 않는다. 실패해도 서버는 뜬다 (`rebuild-knowledge` 로 다시 할 수 있다).
    서버는 포트를 연 뒤 이것을 뒤에서 돌린다 (`main.start_knowledge_rebuild`): 자료 파일이 많거나 읽기가 멈춰도 접속은 된다."""
    if not needs_rebuild(mirror, db):
        try:
            mirror.keep_texts(db, uploads_dir, stop=stop, extract_timeout_s=extract_timeout_s)  # 보관본이 생기기 전에 뽑아 둔 글을 옮긴다 (2026-12-30)
            mirror.sweep_texts(db, uploads_dir)
        except RebuildStopped:
            db.rollback()
        except Exception:  # noqa: BLE001 - 다음 시작 때 다시 한다 (사본은 그대로다)
            db.rollback()
            log.exception("뽑아 둔 자료 글을 옮기거나 정리하지 못했어요")
        return False
    setting = db.get(AppSetting, FORMAT_KEY)
    try:
        log.info("지식 사본을 다시 만들어요 (형식 %s)", KNOWLEDGE_FORMAT)
        mirror.rebuild_all(db, uploads_dir, stop=stop, extract_timeout_s=extract_timeout_s)
        setting = db.get(AppSetting, FORMAT_KEY)
        value = {"version": KNOWLEDGE_FORMAT}
        if setting is None:
            db.add(AppSetting(key=FORMAT_KEY, value=value))
        else:
            setting.value = value
        db.commit()
        log.info("지식 사본을 다시 만들었어요")
        mirror.sweep_texts(db, uploads_dir)
    except RebuildStopped:
        db.rollback()
        log.info("서버가 끝나 지식 사본 다시 만들기를 멈췄어요 (다음 시작 때 다시 해요)")
        return False
    except Exception:  # noqa: BLE001
        db.rollback()
        log.exception("지식 사본을 다시 만들지 못했습니다")
        return False
    return True


def needs_rebuild(mirror: KnowledgeMirror, db: Session) -> bool:
    """사본 형식 표시가 지금 형식과 다르거나 옛 폴더가 남아 있으면 True (다시 만들기가 필요)."""
    setting = db.get(AppSetting, FORMAT_KEY)
    current = setting is not None and (setting.value or {}).get("version") == KNOWLEDGE_FORMAT
    stale_folders = [f for f in ontology.legacy_mirror_folders() if (mirror.root / f).exists()]
    return not (current and not stale_folders)


def get_mirror(request: Request) -> KnowledgeMirror:
    return request.app.state.mirror
