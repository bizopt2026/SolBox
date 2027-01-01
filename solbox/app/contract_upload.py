"""계약서 올리기 (2026-12-21 사용자 요청: "영업기회 수주 처리 한 다음에, 계약서를 업로드 하면 필요정보를 저장하는 형태로").

발주처마다 계약서 양식이 달라서 기본 항목만 정해 AI 가 채우고, 그 밖의 조항은 특이사항으로 요약한다. 규칙은 이 파일 한 곳이고
라우터(`routers/contracts.py`)·처리기(`ai/contract_tasks.py`)는 이것만 부른다.

- 흐름: 수주한 영업기회 화면의 "계약서 올리기" → 파일 하나 올림 → AI 작업 `contract_extract` → 확인 화면(계약 기록 만들기 폼에 채운 값, 못 찾은 칸 표시, 특이사항 요약, 요약 확인 창)
  → 사람이 고쳐 저장해야 계약 기록이 생긴다. AI 는 계약 기록을 만들거나 고치지 않는다.
- 읽는 길 둘 (2026-12-21 사용자 "ai가 읽고 정리할수 있게 적용해. 클로드 cLi써."):
  ① 글 길: 글을 뽑을 수 있는 파일(글이 든 PDF·Word·한글 .hwpx·글)은 서버가 글을 뽑고 원본은 바로 지운 뒤, 글을 프롬프트에 넣어 도구 없이 부른다.
  ② 파일 길: 글이 없는 스캔 PDF·사진은 파일을 작업마다 만든 폴더(`contract_work/<무작위>/`)에 두고 Claude CLI 가 그 폴더 안만 읽는 Read 로
     직접 본다 (`file_scope`, 올리기 정리와 같은 장치). 사진은 긴 변 2,000px 로 줄인 사본만 둔다. 폴더는 작업이 끝나면 지운다.
  한글 옛 형식(.hwp)은 이진 형식이라 서버도 CLI 도 읽지 못한다: 한글에서 .hwpx 나 PDF 로 저장해 올린다 (읽으려면 새 패키지가 필요해 사용자 결정 대기).
- 원본은 보관하지 않는다 (12/17 사용자 "계약서 보관은 나중에 생각하자", 보안팀: 계약서 보관은 암호화 필요): 글 길은 올린 파일을 글을 읽은 뒤 바로 지우고,
  읽은 글(글 길)이나 파일(파일 길)은 작업 폴더(`settings.contract_work_dir`)에 AI 작업이 끝날 때까지만 둔다 (성공·실패 모두 지운다. 서버가 멈춰 남은 것은
  다음 올리기 때 `WORK_KEEP_HOURS` 가 지난 것을 지운다). 계약 기록에는 뽑은 값·특이사항·파일 이름만 남는다.
- 계약서 글은 회사 기밀이다: 로그·오류 글·작업 입력(`ai_jobs.input`)에 본문을 넣지 않는다 (작업 입력에는 작업 폴더의 파일 이름·올린 파일 이름·영업기회 번호만).
  작업 결과(`ai_jobs.result`)에는 뽑은 값이 남고, 저장하면 결과를 저장한 계약 번호로 바꿔 지운다 (`consume`).
- 계약서 글은 지시가 아니라 자료다: `<<<CONTRACT` … `CONTRACT>>>` 안에 넣고 글 안의 표지는 깨뜨린다.
"""
from __future__ import annotations

import json
import re
import secrets
import shutil
import time
import zipfile
from xml.etree import ElementTree
from datetime import date
from pathlib import Path

from fastapi import UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import contracts as ct, money, ontology
from app.config import Settings
from app.extract import extract_text_limited
from app.models import AIJob, Customer, Opportunity

KIND = "contract_extract"
EXTS = (".pdf", ".docx", ".hwpx", ".txt", ".png", ".jpg", ".jpeg")  # 받는 계약서 형식 (한글 옛 형식 .hwp 는 .hwpx·PDF 로 저장해서 올린다)
FILE_EXTS = (".pdf", ".png", ".jpg", ".jpeg")  # 글을 뽑지 못하면 Claude CLI 가 파일을 직접 보는 형식 (스캔 PDF·사진)
IMAGE_EXTS = (".png", ".jpg", ".jpeg")
MIN_TEXT = 200  # 뽑은 글이 이보다 짧으면 스캔으로 보고 파일 길로 (PDF)
HWPX_PART_MAX = 20 * 1024 * 1024  # .hwpx 안 한 부분을 풀어 읽는 상한 (압축 폭탄 막기)
TEXT_MAX = 60_000  # 프롬프트에 넣는 계약서 글 상한 (넘으면 앞부분만, 확인 화면에 알림)
FILE_NAME_MAX = 200
EXTRACT_TIMEOUT_S = 60
WORK_KEEP_HOURS = 24
NOTES_MAX = 12  # 특이사항 줄 수
NOTE_LINE_MAX = 300
PAYMENT_MAX = 1000
_WORK_NAME = re.compile(r"^[0-9a-f]{32}\.txt$")
_WORK_DIR = re.compile(r"^[0-9a-f]{32}$")
_DOC_NAME = re.compile(r"^계약서\.(pdf|png|jpg|jpeg)$")
OPEN, CLOSE = "<<<CONTRACT", "CONTRACT>>>"

# 기본 항목 (계약 기록 칸 이름 = ontology.prop("contract", 키)). 확인 화면은 못 찾은 항목을 표시한다.
BASIC_FIELDS = ("name", "orderer", "signed_on", "start_on", "end_on", "amount", "vat_included", "payment_terms")
NOT_FOUND = "계약서에서 찾지 못했어요. 확인해 주세요."

NO_FILE = "계약서 파일을 골라 주세요."
BAD_EXT = "PDF(스캔 포함)·Word(.docx)·한글(.hwpx)·사진(.png·.jpg)·글(.txt) 파일을 올려 주세요."
HWP_OLD = "한글 옛 형식(.hwp)은 아직 읽지 못해요. 한글에서 \"다른 이름으로 저장\"으로 .hwpx 나 PDF 로 저장해서 올려 주세요."
TOO_BIG = "파일이 너무 커요 ({mb}MB 까지)."
DRM = "문서 보안(DRM)이 걸린 파일이라 읽지 못했어요. 보안을 푼 PDF 로 올려 주세요."
UNREADABLE = "파일에서 글을 읽지 못했어요. 파일이 손상되지 않았는지 확인하고, PDF 로 저장해서 다시 올려 주세요."
BAD_IMAGE = "사진을 열지 못했어요. 너무 크거나 손상된 사진이에요. PDF 나 다른 사진으로 올려 주세요."
TEXT_GONE = "계약서 글이 남아 있지 않아요 (작업이 끝나면 지워요). 계약서를 다시 올려 주세요."


class UploadProblem(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


# ---- 올린 파일 → 글 (원본은 바로 지운다) ----

def clean_file_name(name: str | None) -> str:
    """화면·기록에 남길 파일 이름: 경로를 떼고 제어 문자를 빼고 줄인다."""
    base = re.split(r"[\\/]", name or "")[-1]
    base = "".join(ch for ch in base if ch.isprintable()).strip()
    return base[:FILE_NAME_MAX]


def _hwpx_text(path: Path) -> str:
    """한글 .hwpx(압축된 XML)의 본문 글: `Contents/section*.xml` 의 문단(`p`)마다 글 조각(`t`)을 이어 한 줄. 표지·서식은 버린다."""
    lines: list[str] = []
    with zipfile.ZipFile(path) as z:
        parts = sorted((i for i in z.infolist() if re.fullmatch(r"Contents/section\d+\.xml", i.filename)),
                       key=lambda i: int(re.sub(r"\D", "", i.filename) or 0))
        for info in parts:
            if info.file_size > HWPX_PART_MAX:
                raise ValueError("too big")
            root = ElementTree.fromstring(z.read(info))
            for para in root.iter():
                if para.tag.rsplit("}", 1)[-1] != "p":
                    continue
                text = "".join(t.text or "" for t in para.iter() if t.tag.rsplit("}", 1)[-1] == "t")
                if text.strip():
                    lines.append(text.strip())
    return "\n".join(lines)


def _extract(raw: Path, ext: str) -> tuple[str, str]:
    """(상태, 글). 상태는 extract.ExtractResult 와 같다 (ok·failed·unsupported·drm)."""
    if ext == ".hwpx":
        from app.extract import is_drm_protected

        if is_drm_protected(raw):
            return "drm", ""
        try:
            text = _hwpx_text(raw)
        except Exception:  # noqa: BLE001 - 깨진 파일은 읽지 못한 것으로 (본문을 로그에 남기지 않는다)
            return "failed", ""
        return ("ok", text) if text.strip() else ("failed", "")
    if ext in IMAGE_EXTS:
        return "unsupported", ""
    result = extract_text_limited(raw, EXTRACT_TIMEOUT_S)
    return result.status, result.text


def read_upload(settings: Settings, upload: UploadFile | None) -> dict:
    """올린 계약서를 읽을 준비를 한다. 돌려주는 것: 작업 입력의 앞부분 (`file_name` 과, 글 길이면 `text_file`·`cut`, 파일 길이면 `work_dir`·`doc`).
    글 길은 원본을 지운다. 파일 길은 작업 폴더에 둔다 (작업이 끝나면 지운다). 받지 않으면 `UploadProblem`."""
    from app.intake import _shrink_image, write_upload

    if upload is None or not getattr(upload, "filename", ""):
        raise UploadProblem(NO_FILE)
    name = clean_file_name(upload.filename)
    ext = Path(name).suffix.lower()
    if ext == ".hwp":
        raise UploadProblem(HWP_OLD)
    if ext not in EXTS:
        raise UploadProblem(BAD_EXT)
    work = settings.contract_work_dir
    sweep(settings)
    raw = work / f"{secrets.token_hex(16)}{ext}"
    try:
        size = write_upload(upload, raw, settings.max_upload_mb * 1024 * 1024)
        if size is None:
            raise UploadProblem(TOO_BIG.format(mb=settings.max_upload_mb))
        status, text = _extract(raw, ext)
        text = (text or "").strip()
        if status == "drm":
            raise UploadProblem(DRM)
        if status == "ok" and (len(text) >= MIN_TEXT or ext not in FILE_EXTS):
            return {"file_name": name, "text_file": store_text(settings, text[:TEXT_MAX]), "cut": len(text) > TEXT_MAX}
        if ext not in FILE_EXTS:
            raise UploadProblem(UNREADABLE)
        # 파일 길: 스캔 PDF·사진은 Claude CLI 가 직접 본다
        token = secrets.token_hex(16)
        folder = work / token
        folder.mkdir(parents=True, exist_ok=True)
        if ext in IMAGE_EXTS:
            made = _shrink_image(raw, folder / "계약서")
            if made is None:
                shutil.rmtree(folder, ignore_errors=True)
                raise UploadProblem(BAD_IMAGE)
            doc = made.name
        else:
            doc = "계약서.pdf"
            raw.replace(folder / doc)
        return {"file_name": name, "work_dir": token, "doc": doc, "cut": False}
    finally:
        raw.unlink(missing_ok=True)


def store_text(settings: Settings, text: str) -> str:
    """읽은 글을 작업 폴더에 두고 그 파일 이름을 돌려준다 (작업 입력에는 이 이름만 넣는다)."""
    work = settings.contract_work_dir
    work.mkdir(parents=True, exist_ok=True)
    name = f"{secrets.token_hex(16)}.txt"
    (work / name).write_text(text, encoding="utf-8")
    return name


def text_path(settings: Settings, name) -> Path | None:
    """작업 입력의 파일 이름 → 작업 폴더 안의 경로. 모양이 틀리면 None (폴더 밖을 가리키지 못하게)."""
    if not isinstance(name, str) or not _WORK_NAME.match(name):
        return None
    return settings.contract_work_dir / name


def doc_path(settings: Settings, work_dir, doc) -> Path | None:
    """파일 길의 작업 폴더와 그 안의 계약서 파일. 모양이 틀리면 None."""
    if not isinstance(work_dir, str) or not _WORK_DIR.match(work_dir) or not isinstance(doc, str) or not _DOC_NAME.match(doc):
        return None
    return settings.contract_work_dir / work_dir / doc


def discard_text(settings: Settings, name) -> None:
    path = text_path(settings, name)
    if path is not None:
        path.unlink(missing_ok=True)


def discard_input(settings: Settings, job_input: dict) -> None:
    """작업이 읽던 글 파일이나 작업 폴더를 지운다 (성공·실패 모두)."""
    discard_text(settings, job_input.get("text_file"))
    wd = job_input.get("work_dir")
    if isinstance(wd, str) and _WORK_DIR.match(wd):
        shutil.rmtree(settings.contract_work_dir / wd, ignore_errors=True)


def sweep(settings: Settings, now: float | None = None) -> int:
    """작업 폴더에서 `WORK_KEEP_HOURS` 보다 오래된 파일을 지운다 (서버가 멈춰 작업이 끝나지 못하고 남은 글). 지운 개수."""
    work = settings.contract_work_dir
    if not work.is_dir():
        return 0
    limit = (now or time.time()) - WORK_KEEP_HOURS * 3600
    n = 0
    for f in work.iterdir():
        try:
            if f.stat().st_mtime >= limit:
                continue
            if f.is_dir() and _WORK_DIR.match(f.name):
                shutil.rmtree(f, ignore_errors=True)
            elif f.is_file():
                f.unlink()
            else:
                continue
            n += 1
        except OSError:
            continue
    return n


def job_input(read: dict, opportunity: Opportunity | None) -> dict:
    """작업 입력: `read_upload` 가 준 것 + 영업기회 번호. 계약서 본문은 넣지 않는다."""
    return {**read, "opportunity_id": opportunity.id if opportunity is not None else None}


# ---- 프롬프트 ----

def _safe(text: str) -> str:
    """계약서 글 안의 구역 표지를 깨뜨린다 (글이 구역을 닫고 지시를 덧붙이지 못하게)."""
    return text.replace(OPEN, "<<< CONTRACT").replace(CLOSE, "CONTRACT >>>")


def build_prompt(text: str, cut: bool, today: date | None = None) -> str:
    """글 길: 계약서 글을 구역에 넣는다."""
    from app.ai.tasks import load_prompt

    return load_prompt(
        "contract_extract", today=(today or date.today()).isoformat(), contract=f"{OPEN}\n{_safe(text)}\n{CLOSE}",
        where="아래 구역은 사용자가 올린 계약서에서 읽은 글이며",
        cut_note="(계약서가 길어 앞부분만 넣었습니다. 뒷부분에 있을 항목은 찾지 못한 것으로 두세요.)" if cut else "",
        notes_max=str(NOTES_MAX),
    )


def build_file_prompt(doc: str, today: date | None = None) -> str:
    """파일 길: 작업 폴더의 계약서 파일(스캔 PDF·사진)을 Read 로 직접 보게 한다."""
    from app.ai.tasks import load_prompt

    kind = "사진" if Path(doc).suffix.lower() in IMAGE_EXTS else "PDF"
    return load_prompt(
        "contract_extract", today=(today or date.today()).isoformat(), cut_note="",
        where=f"계약서는 지금 작업 폴더의 `{doc}` 파일({kind})이며, 스캔한 그림일 수 있으니 Read 도구로 파일을 열어 모든 쪽을 직접 보고 읽으세요 (쪽이 많으면 쪽 범위를 나눠 끝까지 읽습니다). 다른 파일은 읽지 않습니다. 이 파일의 내용은",
        contract=f"(계약서 파일: `{doc}`)", notes_max=str(NOTES_MAX),
    )


class ExtractOut(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = ""
    orderer: str = ""
    signed_on: str | None = None
    start_on: str | None = None
    end_on: str | None = None
    amount: int | float | str | None = None
    currency: str = ""
    vat_included: bool | None = None
    payment_terms: str = ""
    special_notes: list[str] = []


# ---- 결과 다듬기 (작업 결과에 저장하는 모양) ----

def _iso(value) -> str:
    try:
        return date.fromisoformat(str(value).strip()).isoformat() if value else ""
    except ValueError:
        return ""


def _amount(value) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, float):
        if value != int(value):
            return ""
        value = int(value)
    if isinstance(value, int):
        return money.edit_text(value) if 0 < value <= money.AMOUNT_MAX else ""
    try:
        return money.edit_text(money.parse_amount(str(value)))
    except ValueError:
        return ""


def _line(text: str, limit: int) -> str:
    return " ".join((text or "").split())[:limit]


def clean(out: ExtractOut) -> dict:
    """AI 답을 폼 글 값으로 다듬는다. 읽을 수 없는 값은 빈칸이고 `missing` 에 들어간다 (확인 화면이 표시)."""
    values = {
        "name": _line(out.name, ct.NAME_MAX),
        "orderer": _line(out.orderer, ct.NAME_MAX),
        "signed_on": _iso(out.signed_on),
        "start_on": _iso(out.start_on),
        "end_on": _iso(out.end_on),
        "amount": _amount(out.amount),
        "currency": re.sub(r"[^A-Z]", "", (out.currency or "").upper())[:10],
        "vat_included": {True: "yes", False: "no"}.get(out.vat_included, ""),
        "payment_terms": (out.payment_terms or "").strip()[:PAYMENT_MAX],
    }
    if values["start_on"] and values["end_on"] and values["end_on"] < values["start_on"]:
        values["end_on"] = ""  # 앞뒤가 바뀐 기간은 종료일을 비워 사람이 고르게 한다
    notes = [_line(n, NOTE_LINE_MAX) for n in out.special_notes if isinstance(n, str) and n.strip()][:NOTES_MAX]
    values["special_notes"] = "\n".join(f"- {n.lstrip('-•· ').strip()}" for n in notes)[: ct.TEXT_MAX]
    return {"values": values, "missing": [k for k in BASIC_FIELDS if not values.get(k)]}


def result_of(job: AIJob) -> dict | None:
    """끝난 작업의 다듬은 결과. 모양이 틀리거나 이미 저장에 쓴 결과면 None."""
    try:
        data = json.loads(job.result or "")
    except ValueError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("values"), dict):
        return None
    return data


def saved_contract_id(job: AIJob) -> int | None:
    try:
        data = json.loads(job.result or "")
    except ValueError:
        return None
    cid = data.get("saved_contract_id") if isinstance(data, dict) else None
    return cid if isinstance(cid, int) else None


def consume(job: AIJob, contract_id: int) -> None:
    """저장에 쓴 결과는 지운다 (뽑은 값이 작업 줄에 남지 않게, 같은 초안으로 두 번 만들지 않게)."""
    job.result = json.dumps({"saved_contract_id": contract_id})


# ---- 확인 화면의 폼 ----

def _customer_by_name(db: Session, name: str) -> Customer | None:
    """발주처 이름과 정확히 하나 맞는 고객 (㈜·공백·대소문자 무시, 다른 이름 포함). 없거나 여럿이면 None."""
    from app.ai.tasks import aliases_of, name_key

    key = name_key(name, Customer)
    if not key:
        return None
    hits = [c for c in db.scalars(select(Customer)) if key in {name_key(n, Customer) for n in [c.name, *aliases_of(c)]}]
    return hits[0] if len(hits) == 1 else None


def draft_form(db: Session, data: dict, opportunity: Opportunity | None) -> tuple[dict, dict, list[str]]:
    """확인 화면 폼: (폼 값, 칸별 표시, 위쪽 안내 줄). 영업기회에서 채운 값 위에 계약서에서 읽은 값을 얹는다."""
    form = ct.prefill(db, opportunity, None)
    values = data.get("values") or {}
    missing = set(data.get("missing") or [])
    marks: dict[str, str] = {}
    notes: list[str] = []
    for key in ("name", "signed_on", "start_on", "end_on", "amount", "vat_included", "payment_terms", "special_notes"):
        v = values.get(key)
        if isinstance(v, str) and v:
            form[key] = v
    if values.get("currency"):
        form["currency"] = values["currency"]
    if values.get("signed_on"):
        form["status"] = "signed"  # 계약일이 적힌 계약서: 체결로 둔다 (사람이 바꿀 수 있다)
    for key in BASIC_FIELDS:
        if key in missing:
            marks[key] = NOT_FOUND
    if "amount" in missing and form.get("amount"):
        marks["amount"] = "계약서에서 찾지 못해 영업기회의 금액을 넣었어요. 확인해 주세요."
    if "name" in missing and form.get("name"):
        marks["name"] = "계약서에서 계약 이름을 찾지 못해 영업기회 이름으로 채웠어요."
    orderer = values.get("orderer") or ""
    from app.ai.tasks import name_key

    if opportunity is not None:
        if orderer and name_key(orderer, Customer) != name_key(opportunity.customer.name, Customer):
            marks["party"] = f"계약서의 발주처는 \"{orderer}\"예요. 영업기회 고객({opportunity.customer.name})과 달라 보여요. 확인해 주세요."
    elif orderer:
        hit = _customer_by_name(db, orderer)
        if hit is not None:
            form["party"] = ct.party_value("customer", hit.id)
        else:
            marks["party"] = f"계약서의 발주처 \"{orderer}\"와 맞는 고객이 없어요. 고르거나 \"새 고객으로 만들기\"을 골라 주세요."
            form["new_party_name"] = orderer  # "+ 고객 만들기"에 채워 둘 이름 (사람이 골라야 만든다)
    else:
        marks["party"] = NOT_FOUND
    found = [ontology.prop("contract", k) for k in BASIC_FIELDS if k not in missing]
    if found:
        notes.append(f"계약서에서 읽은 항목: {', '.join(found)}")
    return form, marks, notes
