"""고객용 PPT 의 "자료:" 줄 (사용자 결정 2026-12-31: 통계·가격 장에만).

고객에게 보여도 된다고 확인되는 이름만 고른다. 하나라도 걸리면 줄에 쓰지 않고 품질 검사의 경고로 알린다: 의심스러우면 보이지 않는 쪽이다."""
from __future__ import annotations

import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import deck, materials, ontology
from app.models import Activity, Contact, Customer, DeptOpportunity, Opportunity, Partner, Project, Solution

GATE = "자료 줄"
_PART = r"(?=$|[^가-힣]|(?:을|를|이|은|는|의|에|으로|로|과|와|도|만|까지|부터|씩|짜리|정도|이상|이하|미만|초과|보다|대(?!한)|선|가량|내외|입니다|이며|이고))"  # 금액의 "원" 뒤에 올 수 있는 말 (원화·원스톱·원료·원인은 아니다)
_COUNTED = r"명|곳|대|건|개|가구|세대|톤|평|년|회|부|주|시간|[kMG]?Wh?|㎡|km|화소|픽셀"
_AMOUNT = re.compile(
    rf"[₩$€¥]\s*\d|(?<![제\d.,])\d[\d,.]*\s*(?:[천백십]?만|억|천|백|십)?\s*원{_PART}"
    rf"|(?<![제\d.,])\d[\d,.]*\s*(?:억|[천백십]?만)(?!\s*(?:{_COUNTED}|원|[천백십\d]))")  # "120만" 처럼 단위 없이 적은 금액. "120만 명"은 통계다
_MONEY_UNIT = re.compile(r"\(\s*(?:단위\s*[:：]?\s*)?(?:[천백십]?만|억|천|백만)?\s*원[^()]{0,8}\)")
# 글로 적은 통계: 비율과 배수, 10 이상의 수량. 연도·날짜·기간(3개월)·차례(2단계)·세는 말(3가지)·규격(100kW)은 아니다
_RATE = re.compile(r"\d\s*(?:%p?|퍼센트|배(?![가-힣]*(?:관|선|치|포|송|수|전)))")
_QUANTITY = re.compile(r"(?<![제\d.,])(\d[\d,.]*)\s*([천백십]?만|억|천|백)?\s*(?:명|곳|개소|개사|대(?!\s*(?:과제|핵심|전략|원칙|중점|분야))|건|가구|세대|톤|[kMG]Wh|개(?!월|년|소|사))(?![A-Za-z])")
_STAT_UNIT = re.compile(r"\(\s*(?:단위\s*[:：]?\s*)?(?:%|(?:천|만)?\s*(?:명|곳|개소|개사|대|건|개|가구|세대|톤)|[kMG]Wh)\s*\)")
_INSIDE = re.compile(r"사내|내부|대외비|비공개|기밀|초안|가칭|임시|검토|미정|원가|마진|견적|단가|메모|회의|미팅|보고|시험|테스트|계약|제안서|영업용|할인|리베이트|협의|PoC|confidential|internal|draft", re.I)  # 우리끼리 쓰는 이름으로 보이는 말
_ADDRESS = re.compile(r"[/\\@<>|]|https?:|www\.|\.[A-Za-z][A-Za-z0-9]{1,4}(?![A-Za-z0-9])|\d{5,}")  # 경로, 파일 이름, 주소, 긴 번호
_COMPANY = re.compile(r"\(주\)|㈜|주식회사|\(유\)|유한회사|\s+")


def _plain(text) -> str:
    return _COMPANY.sub("", str(text or "")).casefold()


def _text(slide: dict) -> str:
    from app.proposals import _visible_texts

    return unicodedata.normalize("NFKC", "\n".join(_visible_texts(slide)))


def is_stat(slide: dict) -> bool:
    """통계 장: 그래프나 핵심 수치를 그리는 장, 또는 표와 글에 비율이나 10 이상의 수량(`37%`, `250곳`)이 있는 장."""
    if slide.get("kind") in ("chart", "kpi") or slide.get("series") or slide.get("kpis"):
        return True
    text = _text(slide)
    return bool(_RATE.search(text) or any(m[2] or float(m[1].replace(",", "").rstrip(".") or 0) >= 10 for m in _QUANTITY.finditer(text) if m[1].count(".") < 2)
                or _STAT_UNIT.search(text) and re.search(r"\d", text))


def is_price(slide: dict) -> bool:
    """가격 장: 고객에게 보이는 글에 금액(`120만 원`, `₩120,000`)이나 금액 단위(`(만 원)`)와 숫자가 있는 장."""
    text = _text(slide)
    return bool(_AMOUNT.search(text) or _MONEY_UNIT.search(text) and re.search(r"\d", text))


def wants_line(slide: dict) -> bool:
    return slide.get("kind") not in ("cover", "closing", "_divider", "_agenda") and (is_stat(slide) or is_price(slide))


def _others(db: Session, p) -> set[str]:
    """줄에 나오면 안 되는 이름: 다른 고객, 파트너, 사람, 프로젝트, 영업기회, 활동 기록의 제목."""
    names = [n for i, n in db.execute(select(Customer.id, Customer.name)) if i != p.customer_id]
    for column in (Partner.name, Contact.name, Project.name, Opportunity.name, DeptOpportunity.name, Activity.title):
        names += db.scalars(select(column))
    return {t for t in map(_plain, names) if len(t) >= 2}


def customer_labels(db: Session, p, outline: dict) -> dict[str, str]:
    """고객용 구성안(`materials.customer_deck`)의 통계·가격 장이 근거로 든 출처 가운데 고객에게 보여도 되는 것 `{경로: 이름}`.

    박스에 등록했고 그 이름이 이 고객용 파일의 본문에 이미 보이는 솔루션만이다. 리서치 자료는 쓰지 않는다: 이름이 원문의 제목이 아니라 AI 가 쓴 한 줄이다.
    다른 고객·파트너·사람·기록의 이름, 경로·파일 이름·주소, 사내용으로 보이는 말, 본문에 없는 숫자가 든 이름과 한 줄에 들어가지 않는 이름은 뺀다."""
    from app.proposals import _visible_texts, has_contact

    slides = [s for s in outline.get("slides") or [] if isinstance(s, dict)]
    paths = {x for s in slides if wants_line(s) for x in s.get("sources") or [] if isinstance(x, str) and materials.PATH.fullmatch(x)}
    if not paths:
        return {}
    texts = [t for s in slides for t in _visible_texts(deck._scrub_customer(s))]
    shown, numbers, others = _plain("\n".join(texts)), materials._claim_numbers(texts), _others(db, p)
    out = {}
    for s in db.scalars(select(Solution).where(Solution.id.in_(materials.cited_ids(sorted(paths))), Solution.candidate_since.is_(None), Solution.stage == ontology.STAGE_BOXED)):
        name, plain = deck._clean(s.name).strip(), _plain(s.name)
        if (len(plain) < 2 or plain not in shown or deck.has_internal_mark(name) or has_contact(name) or _ADDRESS.search(name) or _INSIDE.search(name)
                or any(o in plain for o in others) or materials._claim_numbers([name]) - numbers or not deck.fits_source_line(name)):
            continue
        out[materials.path_of(s.id)] = name
    return out


def hidden_count(slide: dict, labels: dict[str, str]) -> int:
    """이 장이 근거로 들었지만 이름을 쓸 수 없는 출처 수. 하나라도 있으면 줄을 쓰지 않는다: 일부만 적으면 그것만 근거인 것처럼 읽힌다."""
    return sum(1 for x in dict.fromkeys(slide.get("sources") or []) if x not in labels)
