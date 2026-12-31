"""고객용 PPT 의 "자료:" 줄 (사용자 결정 2026-12-31: 통계·가격 장에만).

고객에게 보여도 된다고 확인되는 이름만 고른다. 하나라도 걸리면 줄에 쓰지 않고 품질 검사의 경고로 알린다: 의심스러우면 보이지 않는 쪽이다."""
from __future__ import annotations

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import candidates, deck, materials, ontology
from app.models import Activity, Contact, Customer, DeptOpportunity, Opportunity, Partner, Project, Solution

GATE = "자료 줄"
_AMOUNT = re.compile(r"\d[\d,.]*\s*(?:[천백십]?만|억|천|백만)?\s*원(?![가-힣]*(?:인|본|천|활|칙|격))")
_MONEY_UNIT = re.compile(r"\(\s*(?:단위\s*[:：]?\s*)?(?:[천백십]?만|억|천|백만)?\s*원[^()]{0,8}\)")
_INSIDE = re.compile(r"사내|내부|대외비|비공개|기밀|초안|가칭|임시|검토|미정|원가|마진|견적|단가|메모|회의|미팅|보고|시험|테스트|계약|제안서|confidential|internal|draft", re.I)  # 우리끼리 쓰는 이름으로 보이는 말
_ADDRESS = re.compile(r"[/\\@<>|]|https?:|www\.|\.[A-Za-z][A-Za-z0-9]{1,4}(?![A-Za-z0-9])|\d{5,}")  # 경로, 파일 이름, 주소, 긴 번호
_COMPANY = re.compile(r"\(주\)|㈜|주식회사|\(유\)|유한회사|\s+")


def _plain(text) -> str:
    return _COMPANY.sub("", str(text or "")).casefold()


def is_figure(slide: dict) -> bool:
    """통계 장: 그래프나 핵심 수치를 그리는 장."""
    return slide.get("kind") in ("chart", "kpi") or bool(slide.get("series") or slide.get("kpis"))


def is_price(slide: dict) -> bool:
    """가격 장: 고객에게 보이는 글에 금액(`120만 원`)이나 금액 단위(`(만 원)`)와 숫자가 있는 장."""
    from app.proposals import _visible_texts

    text = "\n".join(_visible_texts(slide))
    return bool(_AMOUNT.search(text) or (_MONEY_UNIT.search(text) and re.search(r"\d", text)))


def wants_line(slide: dict) -> bool:
    return slide.get("kind") not in ("cover", "closing", "_divider", "_agenda") and (is_figure(slide) or is_price(slide))


def _others(db: Session, p) -> set[str]:
    """줄에 나오면 안 되는 이름: 다른 고객, 파트너, 사람, 프로젝트, 영업기회, 활동 기록의 제목."""
    names = [n for i, n in db.execute(select(Customer.id, Customer.name)) if i != p.customer_id]
    for column in (Partner.name, Contact.name, Project.name, Opportunity.name, DeptOpportunity.name, Activity.title):
        names += db.scalars(select(column))
    return {t for t in map(_plain, names) if len(t) >= 2}


def _trend(info) -> bool:
    """모든 출처의 본문을 확인한 동향이고, 이름이 조사 결과 그대로인 자료인가. 발굴 제안은 우리 생각이라 자료 이름으로 쓰지 않는다."""
    found = info.found
    return bool(found is not None and found.area in ("market", "tech", "policy") and info.proven and info.sources_total and not info.sources_unopened
                and not any(isinstance(x, dict) and x.get("path") for x in found.sources) and _plain(info.name) == _plain(found.title))


def customer_labels(db: Session, p, outline: dict) -> dict[str, str]:
    """고객용 구성안(`materials.customer_deck`)의 통계·가격 장이 근거로 든 출처 가운데 고객에게 보여도 되는 것 `{경로: 이름}`.

    - 솔루션: 박스에 등록했고, 그 이름이 이 고객용 파일의 본문에 이미 보이는 것.
    - 리서치 자료: `_trend`.
    - 둘 다: 다른 고객·파트너·사람·기록의 이름, 경로·파일 이름·주소, 사내용으로 보이는 말, 본문에 없는 숫자가 든 이름은 뺀다. 한 줄에 다 들어가지 않는 이름도 뺀다."""
    from app.proposals import _visible_texts, has_contact

    slides = [s for s in outline.get("slides") or [] if isinstance(s, dict)]
    paths = {x for s in slides if wants_line(s) for x in s.get("sources") or [] if isinstance(x, str) and materials.PATH.fullmatch(x)}
    if not paths:
        return {}
    texts = [t for s in slides for t in _visible_texts(deck._scrub_customer(s))]
    shown, numbers, others = _plain("\n".join(texts)), materials._claim_numbers(texts), _others(db, p)
    rows = db.scalars(select(Solution).where(Solution.id.in_(materials.cited_ids(sorted(paths)))).execution_options(**candidates.WITH)).all()
    infos = materials.describe(db, [s for s in rows if s.candidate_since is not None])
    out = {}
    for s in rows:
        name, plain = deck._clean(s.name).strip(), _plain(s.name)
        ok = _trend(infos[s.id]) if s.id in infos else s.stage == ontology.STAGE_BOXED and plain in shown
        if (not ok or len(plain) < 2 or deck.has_internal_mark(name) or has_contact(name) or _ADDRESS.search(name) or _INSIDE.search(name) or any(o in plain for o in others)
                or materials._claim_numbers([name]) - numbers or not deck.fits_source_line(name)):
            continue
        out[materials.path_of(s.id)] = name
    return out


def hidden_count(slide: dict, labels: dict[str, str]) -> int:
    """이 장이 근거로 들었지만 줄에 쓰지 않은 출처 수."""
    return sum(1 for x in dict.fromkeys(slide.get("sources") or []) if x not in labels)
