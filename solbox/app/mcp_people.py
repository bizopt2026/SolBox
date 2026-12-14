"""MCP 의 사람·회사 도구 (명함 확인용): 명함의 이름·회사·전화·이메일로 솔박스의 고객·파트너·담당자를 찾고 활동 기록(언제·무엇을)을 읽는다.
쓰기 스위치(`SOLBOX_MCP_WRITE=1`)가 켜졌을 때만 새 고객·파트너·담당자를 더한다 (사용자가 확인한 뒤에만 부르는 도구).

- 도구 몸통은 `SolboxTools`(app/mcp_tools.py)의 세션·팀 보기 범위·쓰기 스위치·사본 맞추기를 그대로 쓴다 (`PeopleTools(tools)`).
- 같은 사람 판단은 `contacts.same_person`·`contacts.digits`(전화는 숫자만, +82 → 0), 이메일은 소문자. 같은 회사 판단은
  `normalize_name(company=True)`·다른 이름·`duplicates.hangul_forms`(KT ≈ 케이티)·포함(3자 이상)·이메일 도메인(무료 메일 제외).
- 등록 구분 제안 `classify`: 지자체·공공기관·KT 이면 "고객", 나머지는 "사용자에게 물어봄" (사용자 지시 2026-12-14). 제안일 뿐이고 등록은 확인 뒤에만.
- 개인 연락처: 결과에는 휴대폰·이메일을 가려서(010-****-1234, h***@kt.com) 보인다. 이 모듈은 로그를 남기지 않는다 (값이 로그에 남지 않게).
- 지우는 도구·고치는 도구는 없다. 새 기록만 ORM 으로 더하고(guards 가 고친 사람·이력을 남긴다) 커밋 뒤 지식 사본을 맞춘다.
"""
from __future__ import annotations

import re
import unicodedata

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app import aliases as alias_lib
from app import contacts as ct
from app import ontology
from app.ai.tasks import normalize_name
from app.duplicates import FREE_MAIL_DOMAINS, MIN_INSIDE, hangul_forms
from app.mcp_tools import MAX_LIMIT, SolboxTools, ToolProblem, clamp
from app.models import Activity, Contact, Customer, Partner

FIND_LIMIT = 5  # 찾기 결과의 사람·회사 건수
HISTORY_PER_TARGET = 5  # 찾기 결과에 붙이는 활동 기록 건수 (대상마다)
HISTORY_LIMIT = 10  # contact_history 기본 건수
MIN_PHONE_DIGITS = 7  # 전화 끝자리 비교에 쓰는 최소 숫자 수
SUMMARY_CHARS = 120

COMPANY_KINDS = {"customer": ("고객", "customer", "customers"), "partner": ("파트너", "파트너사", "partner", "partners")}
HISTORY_KINDS = {**COMPANY_KINDS, "contact": ("담당자", "사람", "contact", "contacts")}
MODELS = {"customer": Customer, "partner": Partner, "contact": Contact}

# ---------- 등록 구분 제안 (지자체·기관·KT → 고객) ----------

SUGGEST_CUSTOMER = "customer"
SUGGEST_ASK = "ask"
ASK_REASON = "지자체·공공기관·KT 가 아니어서 고객인지 파트너인지 사용자에게 물어봐야 해요"

PROVINCES = {
    "서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주",
    "서울특별시", "부산광역시", "대구광역시", "인천광역시", "광주광역시", "대전광역시", "울산광역시", "세종특별자치시", "경기도", "강원도",
    "강원특별자치도", "충청북도", "충청남도", "전라북도", "전북특별자치도", "전라남도", "경상북도", "경상남도", "제주도", "제주특별자치도",
}
LOCAL_GOV_ENDS = ("시청", "군청", "구청", "도청", "시의회", "군의회", "구의회", "도의회", "행정복지센터", "주민센터", "읍사무소", "면사무소")
METRO_RE = re.compile(r"^[가-힣]{1,6}(?:특별자치시|특별자치도|특별시|광역시)$")
CITY_RE = re.compile(r"^[가-힣]{1,4}(?:시|군|구)$")  # 수원시·가평군·강남구 (뒤에 부서 낱말이 오거나 이름 전체일 때만)
OFFICE_ENDS = ("과", "국", "실", "팀", "센터", "사업소", "담당관", "본부", "사업단", "관리단", "보건소", "도서관")
INSTITUTION_ENDS = ("공사", "공단", "진흥원", "평가원", "개발원", "정보원", "인증원", "관리원", "위원회", "교육청", "교육지원청",
                    "경찰서", "소방서", "소방본부", "우체국", "법원", "검찰청", "보건소")
INSTITUTION_PREFIXES = ("국립", "공립", "시립", "도립", "군립", "구립")
GOVERNMENT_OFFICES = {  # 중앙 행정기관 (이름이 '부·청·처' 로 끝나도 회사 부서와 헷갈리지 않게 목록으로 본다)
    "기획재정부", "교육부", "과학기술정보통신부", "외교부", "통일부", "법무부", "국방부", "행정안전부", "국가보훈부", "문화체육관광부",
    "농림축산식품부", "산업통상자원부", "보건복지부", "환경부", "기후에너지환경부", "고용노동부", "여성가족부", "국토교통부", "해양수산부",
    "중소벤처기업부", "인사혁신처", "법제처", "식품의약품안전처", "국세청", "관세청", "조달청", "통계청", "재외동포청", "검찰청", "병무청",
    "방위사업청", "경찰청", "소방청", "국가유산청", "문화재청", "농촌진흥청", "산림청", "특허청", "질병관리청", "기상청", "행정중심복합도시건설청",
    "새만금개발청", "해양경찰청", "우주항공청",
}
PUBLIC_COMPANIES = {  # 이름에 '공사·공단' 이 없는 공기업 (정규형)
    "한국전력", "한전", "kepco", "한국수력원자력", "한수원", "한국남동발전", "한국중부발전", "한국서부발전", "한국남부발전", "한국동서발전",
    "lh", "코레일", "한국전력기술", "한전kdn", "한전kps",
}
WEAK_SIGNAL = "이름이 서로 포함"  # 이 신호 하나만 맞으면 "비슷한 회사" (같은 회사로 보지 않는다)
KT_HANGUL_NOT = ("앤지",)  # 케이티앤지(KT&G) 는 KT 그룹이 아니다
KT_LATIN_GROUP = ("ds", "cs", "is", "sat", "mos", "cloud", "alpha", "estate", "engineering", "skylife", "mmobile", "telecop", "service", "commerce")
PUBLIC_MAIL = ("go.kr", "korea.kr")
KT_MAIL = ("kt.com",)


def _tokens(text: str) -> list[str]:
    folded = unicodedata.normalize("NFKC", text or "")
    folded = re.sub(r"\(\s*주\s*\)|주식회사|\(\s*재\s*\)|\(\s*사\s*\)|재단법인|사단법인", " ", folded)
    return [t for t in re.split(r"[\s,·/()\[\]\-]+", folded) if t]


def _domain(email: str) -> str:
    found = ct.EMAIL_RE.findall(email or "")
    return found[0].rsplit("@", 1)[1].lower() if found else ""


def _ends(domain: str, roots: tuple[str, ...]) -> bool:
    return any(domain == r or domain.endswith("." + r) for r in roots)


def _is_kt(name: str) -> bool:
    key = normalize_name(name or "", True)
    for head in ("kt", "케이티"):
        if key.startswith(head):
            rest = key[len(head):]
            if not rest:
                return True
            if "가" <= rest[0] <= "힣":
                return not rest.startswith(KT_HANGUL_NOT)
            return rest.startswith(KT_LATIN_GROUP)  # ktb·ktx·ktng(KT&G) 는 아니다
    return False


def _local_gov(tokens: list[str]) -> str:
    for t in tokens:
        if t.endswith(LOCAL_GOV_ENDS) or METRO_RE.match(t) or (t in PROVINCES and t.endswith(("도", "시"))):
            return t
    if tokens and CITY_RE.match(tokens[0]):
        if len(tokens) == 1 or tokens[1].endswith(OFFICE_ENDS):
            return tokens[0]
    if len(tokens) >= 2 and tokens[0] in PROVINCES and (CITY_RE.match(tokens[1]) or tokens[1].endswith(OFFICE_ENDS)):
        return f"{tokens[0]} {tokens[1]}"
    return ""


def _institution(tokens: list[str], name: str) -> str:
    key = normalize_name(name or "", True)
    if key in PUBLIC_COMPANIES or any(normalize_name(t, True) in PUBLIC_COMPANIES for t in tokens):
        return name.strip()
    for t in tokens:
        if t in GOVERNMENT_OFFICES or t.endswith(INSTITUTION_ENDS) or t.startswith(INSTITUTION_PREFIXES):
            return t
        if t.startswith("한국") and t.endswith("연구원"):
            return t
    return ""


def classify(company: str, email: str = "") -> tuple[str, str]:
    """등록 구분 제안 (SUGGEST_CUSTOMER 또는 SUGGEST_ASK, 이유). 지자체·공공기관·KT(이름이 KT·케이티로 시작하는 KT 그룹 포함)는 고객.
    제안일 뿐이다: 등록은 사용자가 확인한 뒤에만 한다."""
    tokens = _tokens(company)
    domain = _domain(email)
    if hit := _local_gov(tokens):
        return SUGGEST_CUSTOMER, f"지자체 이름({hit})"
    if hit := _institution(tokens, company or ""):
        return SUGGEST_CUSTOMER, f"공공기관 이름({hit})"
    if _is_kt(company or ""):
        return SUGGEST_CUSTOMER, "KT 이름"
    if domain and _ends(domain, PUBLIC_MAIL):
        return SUGGEST_CUSTOMER, f"공공기관 메일 주소({domain})"
    if domain and _ends(domain, KT_MAIL):
        return SUGGEST_CUSTOMER, f"KT 메일 주소({domain})"
    return SUGGEST_ASK, ASK_REASON


def classify_text(company: str, email: str = "") -> str:
    kind, why = classify(company, email)
    return f"등록 구분 제안: 고객 ({why})" if kind == SUGGEST_CUSTOMER else f"등록 구분: 사용자에게 물어보세요 ({why})"


# ---------- 가려 보이기 ----------

def mask_phone(text: str) -> str:
    d = ct.digits(text)
    if not d:
        return ""
    return f"{d[:3]}-****-{d[-4:]}" if len(d) >= 8 else "****"


def mask_email(text: str) -> str:
    found = ct.EMAIL_RE.findall(text or "")
    if not found:
        return ""
    local, domain = found[0].rsplit("@", 1)
    return f"{local[:1]}***@{domain.lower()}"


# ---------- 견주기 ----------

def _phones(text: str) -> set[str]:
    found = {ct.digits(p) for p in ct.PHONE_RE.findall(text or "")}
    if not found and ct.digits(text):
        found = {ct.digits(text)}
    return {d for d in found if d}


def _emails(text: str) -> set[str]:
    return {e.lower() for e in ct.EMAIL_RE.findall(text or "")}


def _phone_hit(query: set[str], stored: set[str]) -> bool:
    for q in query:
        for s in stored:
            if q == s or (len(q) >= MIN_PHONE_DIGITS and len(s) >= MIN_PHONE_DIGITS and (s.endswith(q) or q.endswith(s))):
                return True
    return False


def _company_signals(obj, name: str, domain: str, contact_domains: set[str]) -> list[str]:
    """회사 하나와 찾는 회사 이름·메일 도메인이 맞은 신호들 (없으면 빈 목록)."""
    out = []
    key = normalize_name(name or "", True)
    keys = alias_lib.keys_of(obj, True)
    if key and key in keys:
        out.append("이름 같음")
    elif key:
        mine = hangul_forms(name)
        theirs = set().union(*(hangul_forms(n) for n in (obj.name or "", *alias_lib.of(obj))))
        if mine & theirs:
            out.append("영문 약자 ↔ 한글 표기")
        elif len(key) >= MIN_INSIDE and any(len(k) >= MIN_INSIDE and (key in k or k in key) for k in keys):
            out.append(WEAK_SIGNAL)
    if domain and domain not in FREE_MAIL_DOMAINS:
        if domain in {d for d in (_domain(e) for e in _emails(obj.contact or "")) if d} or domain in contact_domains:
            out.append(f"같은 메일 도메인({domain})")
    return out


def _strong(signals: list[str]) -> bool:
    """같은 회사로 볼 만한가: 이름 포함 하나만 맞은 것이 아니면."""
    return bool(signals) and signals != [WEAK_SIGNAL]


def _company_code(obj) -> str:
    return "customer" if isinstance(obj, Customer) else "partner"


def _ref(code: str, obj) -> str:
    return f"[{ontology.label(code)} #{obj.id}] {getattr(obj, 'name', '')}"


def _url(code: str, obj_id: int) -> str:
    return ontology.detail_url(code, obj_id) or ""


def _kind(raw: str, kinds: dict[str, tuple[str, ...]]) -> str:
    key = (raw or "").strip().lower().replace(" ", "")
    for code, names in kinds.items():
        if key == code or key in (n.replace(" ", "") for n in names):
            return code
    raise ToolProblem(f"모르는 종류예요: {raw!r}. 쓸 수 있는 종류: " + "·".join(n[0] for n in kinds.values()))


def _person_line(c: Contact) -> str:
    company = c.company
    where = f"{ontology.label(_company_code(company))} {company.name}" if company is not None else "회사 없음"
    extra = " · ".join(x for x in (c.title, mask_phone(c.phone), mask_phone(c.office_phone), mask_email(c.email)) if x)
    return f"{_ref('contact', c)} — {where}" + (f" · {extra}" if extra else "") + f" ({_url('contact', c.id)})"


def _first_line(text: str) -> str:
    """정리본·원문의 첫 내용 줄 (제목 줄 `#` 은 내용 줄이 없을 때만)."""
    lines = (text or "").splitlines()
    for raw in [x for x in lines if not x.lstrip().startswith("#")] + lines:
        line = re.sub(r"^\s*(?:[#>*•-]+|\d+[.)])\s*", "", raw).strip()
        if line:
            return line if len(line) <= SUMMARY_CHARS else line[: SUMMARY_CHARS - 1] + "…"
    return ""


def activity_line(a: Activity) -> str:
    """언제 · 종류 · 제목 — 무엇을(정리본 첫 줄, 없으면 원문 첫 줄)."""
    when = a.date.isoformat() if a.date else "날짜 없음"
    what = _first_line(a.summary_md) or _first_line(a.raw_text)
    head = " · ".join(x for x in (when, ontology.ACTIVITY_KINDS.get(a.kind, a.kind), (a.title or "").strip()) if x)
    return f"- {head}" + (f" — {what}" if what and what != (a.title or "").strip() else "") + f" ({_url('activity', a.id)})"


def _activities(db: Session, cond, limit: int) -> tuple[list[Activity], int]:
    """읽기 세션의 팀 보기 범위가 걸린다 (볼 수 없는 팀 기록은 세지도 보이지도 않는다)."""
    rows = list(db.scalars(select(Activity).where(cond).order_by(Activity.date.is_(None), Activity.date.desc(), Activity.id.desc()).limit(limit + 1)))
    if len(rows) <= limit:
        return rows, len(rows)
    return rows[:limit], db.scalar(select(func.count()).select_from(Activity).where(cond)) or 0


def _company_cond(obj):
    return Activity.customers.any(id=obj.id) if isinstance(obj, Customer) else Activity.partners.any(id=obj.id)


# ---------- 도구 ----------

class PeopleTools:
    """명함 확인·등록 도구. `SolboxTools` 의 세션·쓰기 스위치를 빌려 쓴다."""

    def __init__(self, tools: SolboxTools):
        self.tools = tools

    @property
    def write_enabled(self) -> bool:
        return self.tools.write_enabled

    # ---- 찾기 ----

    def _match(self, db: Session, name: str, company: str, phone: str, email: str):
        """(같은 사람, 비슷한 사람, 회사 [(회사, 신호)]). 같은 사람: 전화나 이메일이 같거나, 이름과 회사가 같다."""
        q_phones, q_emails = _phones(phone), _emails(email)
        q_name = re.sub(r"\s+", "", name or "").lower()
        domain = _domain(email)
        people = list(db.scalars(select(Contact).options(selectinload(Contact.customer), selectinload(Contact.partner)).order_by(Contact.id)))
        domains_of: dict[tuple[str, int], set[str]] = {}
        for c in people:
            if c.company is not None:
                key = (c.company_type, c.company.id)
                domains_of[key] = domains_of.get(key, set()) | {d for d in (_domain(e) for e in _emails(c.email)) if d}
        companies: list[tuple[object, list[str]]] = []
        if company.strip() or domain:
            for model in (Customer, Partner):
                for obj in db.scalars(select(model).order_by(model.id)):
                    signals = _company_signals(obj, company, domain, domains_of.get((_company_code(obj), obj.id), set()))
                    if signals:
                        companies.append((obj, signals))
            companies.sort(key=lambda x: (x[1][0] != "이름 같음", x[1] == [WEAK_SIGNAL], -len(x[1])))
        strong_company = {(_company_code(o), o.id) for o, s in companies if _strong(s)}
        same, similar = [], []
        for c in people:
            stored_phones = _phones(c.phone) | _phones(c.office_phone)
            by_contact = (q_phones and _phone_hit(q_phones, stored_phones)) or (q_emails and q_emails & _emails(c.email))
            key = re.sub(r"\s+", "", c.name or "").lower()
            company_key = (c.company_type, c.company.id) if c.company is not None else None
            if by_contact or (q_name and key == q_name and company_key in strong_company):
                same.append(c)
            elif q_name and (key == q_name or (len(q_name) >= 2 and q_name in key)):
                similar.append(c)
        return same, similar, companies

    def find_contact(self, name: str = "", company: str = "", phone: str = "", email: str = "") -> str:
        return self.tools.run(lambda: self._find(name, company, phone, email))

    def _find(self, name: str, company: str, phone: str, email: str) -> str:
        if not any((x or "").strip() for x in (name, company, phone, email)):
            raise ToolProblem("이름·회사·전화·이메일 중 하나는 주세요.")
        with self.tools._session() as (db, _user, _viewer):
            same, similar, companies = self._match(db, name or "", company or "", phone or "", email or "")
            out: list[str] = []
            exact_companies = [(o, s) for o, s in companies if _strong(s)]
            if same:
                c = same[0]
                out.append(f"솔박스에 등록된 사람이에요: {c.name} ({ontology.label(c.company_type)} {c.company.name if c.company else ''})")
            elif exact_companies:
                o = exact_companies[0][0]
                out.append(f"회사는 솔박스에 있고 이 사람은 담당자로 없어요: {_ref(_company_code(o), o)}"
                           + (" → 사용자가 확인하면 add_contact 로 담당자를 더할 수 있어요." if self.write_enabled else ""))
            elif companies or similar:
                out.append("확실히 같은 사람·회사는 없고 비슷한 기록이 있어요. 같은지 사용자에게 확인해 주세요.")
            else:
                out.append("솔박스에 없어요 (사람·회사 모두).")
            if not same and not exact_companies and (company or "").strip():
                out.append(classify_text(company, email)
                           + (". 등록은 사용자가 확인한 뒤 register_company 로." if self.write_enabled else ". 등록하려면 쓰기를 켠 MCP 가 필요해요."))
            if same:
                out.append("\n같은 사람 (전화·이메일, 또는 이름과 회사가 같음):")
                out += [f"- {_person_line(c)}" for c in same[:FIND_LIMIT]]
            if similar:
                out.append("\n이름이 비슷한 사람 (같은 사람인지 확인 필요):")
                out += [f"- {_person_line(c)}" for c in similar[:FIND_LIMIT]]
            if companies:
                out.append("\n회사:")
                out += [f"- {_ref(_company_code(o), o)} — {', '.join(s)} ({_url(_company_code(o), o.id)})" for o, s in companies[:FIND_LIMIT]]
            targets = [("contact", c) for c in same[:2]] + [(_company_code(o), o) for o, _s in exact_companies[:2]]
            seen: set[int] = set()
            for code, obj in targets:
                cond = Activity.contacts.any(id=obj.id) if code == "contact" else _company_cond(obj)
                rows, total = _activities(db, cond, HISTORY_PER_TARGET)
                rows = [a for a in rows if a.id not in seen]
                seen |= {a.id for a in rows}
                out.append(f"\n{_ref(code, obj)} 활동 기록 {total}건" + (" (최근 순)" if total else ""))
                out += [activity_line(a) for a in rows] or ["- 없음 (만난 기록이 아직 없어요)"]
                if total > HISTORY_PER_TARGET:
                    out.append(f"  … 더 보려면 contact_history(\"{ontology.label(code)}\", {obj.id})")
            return "\n".join(out)

    def contact_history(self, kind: str, record_id: int, limit: int = HISTORY_LIMIT) -> str:
        return self.tools.run(lambda: self._history(kind, record_id, limit))

    def _history(self, kind: str, record_id, limit) -> str:
        code = _kind(kind, HISTORY_KINDS)
        n = clamp(limit, 1, MAX_LIMIT, HISTORY_LIMIT)
        rid = clamp(record_id, 0, 2**62, 0)
        with self.tools._session() as (db, _user, _viewer):
            obj = db.get(MODELS[code], rid) if rid else None
            if obj is None:
                raise ToolProblem(f"{ontology.label(code)} #{record_id}: 찾을 수 없어요.")
            if code == "contact":
                cond = Activity.contacts.any(id=obj.id)
                head = _person_line(obj)
            else:
                cond = _company_cond(obj)
                head = f"{_ref(code, obj)} ({_url(code, obj.id)})"
                if obj.contacts:
                    head += "\n담당자: " + ", ".join(f"{c.name}(#{c.id})" + (f" {c.title}" if c.title else "") for c in obj.contacts[:10])
            rows, total = _activities(db, cond, n)
            out = [head, f"활동 기록 {total}건" + (f" 중 {len(rows)}건" if total > len(rows) else "") + " (최근 순, 볼 수 있는 팀 기록만)"]
            out += [activity_line(a) for a in rows] or ["- 없음"]
            return "\n".join(out)

    # ---- 쓰기 (SOLBOX_MCP_WRITE=1, 사용자가 확인한 뒤에만) ----

    def register_company(self, kind: str, name: str, industry: str = "", memo: str = "", aliases: str = "",
                         contact_name: str = "", contact_title: str = "", phone: str = "", office_phone: str = "", email: str = "",
                         force: bool = False) -> str:
        return self.tools._writing(lambda: self._register(kind, name, industry, memo, aliases, contact_name, contact_title,
                                                          phone, office_phone, email, force))

    def _register(self, kind, name, industry, memo, aliases, contact_name, contact_title, phone, office_phone, email, force) -> str:
        code = _kind(kind, COMPANY_KINDS)
        model = MODELS[code]
        name = " ".join((name or "").split())
        if not name:
            raise ToolProblem("회사 이름을 주세요.")
        person = ct.clean(dict(name=contact_name, title=contact_title, phone=phone, office_phone=office_phone, email=email))
        if not person["name"] and any(person[f] for f in ("title", "phone", "office_phone", "email")):
            raise ToolProblem("담당자 칸을 주려면 담당자 이름(contact_name)도 주세요.")
        with self.tools._session(write=True) as (db, user, _viewer):
            cleaned, alias_error = alias_lib.validate(db, model, name, aliases or "")
            if alias_error:
                raise ToolProblem(alias_error)
            if not force:
                same, _similar, companies = self._match(db, person["name"], name, " ".join((person["phone"], person["office_phone"])), person["email"])
                if companies or same:
                    out = ["등록하지 않았어요: 솔박스에 같거나 비슷한 기록이 있어요. 사용자에게 보여 주고 확인해 주세요."]
                    out += [f"- {_ref(_company_code(o), o)} — {', '.join(s)} ({_url(_company_code(o), o.id)})" for o, s in companies[:FIND_LIMIT]]
                    out += [f"- 같은 연락처의 사람: {_person_line(c)}" for c in same[:FIND_LIMIT]]
                    out.append("같은 회사면 add_contact 로 그 회사에 담당자를 더하고, 다른 회사라고 사용자가 확인하면 force=true 로 다시 부르세요.")
                    return "\n".join(out)
            values = dict(name=name, aliases=cleaned, memo=(memo or "").strip(), created_by_id=user.id, origin_type=ontology.ORIGIN_MANUAL)
            if code == "customer":
                obj = Customer(industry=(industry or "").strip(), **values)
            else:
                obj = Partner(description=(industry or "").strip(), **values)
            db.add(obj)
            db.flush()
            added = None
            if person["name"]:
                added = Contact(**person, created_by_id=user.id, origin_type=ontology.ORIGIN_MANUAL)
                setattr(added, code, obj)
                db.add(added)
            db.commit()
            db.refresh(obj)
            self.tools._resync(db, [obj])
            out = f"{ontology.label(code)}로 등록했어요: {_ref(code, obj)} ({_url(code, obj.id)})"
            if added is not None:
                out += f", 담당자 {_ref('contact', added)}"
            return out + "."

    def add_contact(self, company_kind: str, company_id: int, name: str, title: str = "", phone: str = "", office_phone: str = "",
                    email: str = "", note: str = "", force: bool = False) -> str:
        return self.tools._writing(lambda: self._add_contact(company_kind, company_id, name, title, phone, office_phone, email, note, force))

    def _add_contact(self, company_kind, company_id, name, title, phone, office_phone, email, note, force) -> str:
        code = _kind(company_kind, COMPANY_KINDS)
        values = ct.clean(dict(name=name, title=title, phone=phone, office_phone=office_phone, email=email, note=note))
        if not values["name"]:
            raise ToolProblem("담당자 이름을 주세요.")
        rid = clamp(company_id, 0, 2**62, 0)
        with self.tools._session(write=True) as (db, user, _viewer):
            company = db.get(MODELS[code], rid) if rid else None
            if company is None:
                raise ToolProblem(f"{ontology.label(code)} #{company_id}: 찾을 수 없어요.")
            if (same := ct.same_person(company.contacts, values["name"], " ".join((values["phone"], values["office_phone"])), values["email"])) is not None:
                return f"더하지 않았어요: 이미 이 회사의 담당자예요. {_person_line(same)}"
            if not force:
                q_phones, q_emails = _phones(values["phone"]) | _phones(values["office_phone"]), _emails(values["email"])
                elsewhere = [c for c in db.scalars(select(Contact).where(or_(Contact.customer_id.is_not(None), Contact.partner_id.is_not(None))))
                             if c.company is not company and ((q_phones and _phone_hit(q_phones, _phones(c.phone) | _phones(c.office_phone)))
                                                              or (q_emails and q_emails & _emails(c.email)))]
                if elsewhere:
                    return "\n".join(["더하지 않았어요: 같은 연락처의 사람이 다른 회사에 있어요 (회사를 옮겼을 수 있어요). 사용자에게 확인해 주세요.",
                                      *(f"- {_person_line(c)}" for c in elsewhere[:FIND_LIMIT]),
                                      "그래도 이 회사에 새로 더하라고 하면 force=true 로 다시 부르세요."])
            person = Contact(**values, created_by_id=user.id, origin_type=ontology.ORIGIN_MANUAL)
            setattr(person, code, company)
            db.add(person)
            db.commit()
            db.refresh(company)
            self.tools._resync(db, [company])
            return f"담당자를 더했어요: {_ref('contact', person)} → {_ref(code, company)} ({_url('contact', person.id)})."


# ---------- MCP 등록 ----------

ADD = {"read_only_hint": False, "destructive_hint": False, "idempotent_hint": False, "open_world_hint": False}  # 부를 때마다 새 기록 (같은 것은 거절)


def add_tools(server, tools: SolboxTools, ro) -> None:
    """`mcp_server.build_server` 가 부른다: 조회 도구 둘, 쓰기가 켜졌으면 등록 도구 둘."""
    from mcp.types import ToolAnnotations

    people = PeopleTools(tools)

    def find_contact(name: str = "", company: str = "", phone: str = "", email: str = "") -> str:
        return people.find_contact(name, company, phone, email)

    def contact_history(kind: str, id: int, limit: int = HISTORY_LIMIT) -> str:  # noqa: A002  (도구 인자 이름)
        return people.contact_history(kind, id, limit)

    server.add_tool(find_contact, annotations=ro, structured_output=False, description=(
        "명함 확인: 이름·회사(소속)·전화·이메일 중 아는 것으로 솔박스의 담당자·고객·파트너를 찾는다. 전화는 숫자만 견주고(+82 → 0, 끝자리 7자리 이상), "
        "이메일은 대소문자 무시, 회사는 ㈜·공백·영문 약자(KT ≈ 케이티)·메일 도메인까지 본다. 등록됐으면 활동 기록(언제·종류·무엇을)을 최근 순으로 붙이고, "
        "없으면 등록 구분 제안(지자체·공공기관·KT → 고객, 나머지 → 사용자에게 물어봄)을 준다. 결과의 전화·이메일은 가려서 보인다."))
    server.add_tool(contact_history, annotations=ro, structured_output=False, description=(
        f"고객·파트너·담당자 한 건의 활동 기록(언제·종류·제목·무엇을) 최근 순. kind: 고객·파트너·담당자, id: [# 번호]. limit 기본 {HISTORY_LIMIT}."))
    if not tools.write_enabled:
        return
    add = ToolAnnotations(**ADD)

    def register_company(kind: str, name: str, industry: str = "", memo: str = "", aliases: str = "", contact_name: str = "",
                         contact_title: str = "", phone: str = "", office_phone: str = "", email: str = "", force: bool = False) -> str:
        return people.register_company(kind, name, industry, memo, aliases, contact_name, contact_title, phone, office_phone, email, force)

    def add_contact(company_kind: str, company_id: int, name: str, title: str = "", phone: str = "", office_phone: str = "",
                    email: str = "", note: str = "", force: bool = False) -> str:
        return people.add_contact(company_kind, company_id, name, title, phone, office_phone, email, note, force)

    server.add_tool(register_company, annotations=add, structured_output=False, description=(
        "새 고객이나 파트너를 등록한다 (명함의 담당자 한 사람을 함께 더할 수 있다). 사용자가 등록 내용과 고객/파트너 구분을 확인한 뒤에만 부른다. "
        "kind: 고객·파트너, name: 회사 이름, industry: 고객은 업종·파트너는 소개, aliases: 다른 이름(한 줄에 하나), "
        "contact_name·contact_title·phone(휴대폰)·office_phone·email: 담당자. 먼저 같거나 비슷한 회사·같은 연락처의 사람을 찾고, 있으면 등록하지 않고 "
        "그 목록을 돌려준다. 다른 회사라고 사용자가 확인했을 때만 force=true. 지우거나 고치는 도구는 없다."))
    server.add_tool(add_contact, annotations=add, structured_output=False, description=(
        "이미 있는 고객·파트너에 담당자 한 사람을 더한다. 사용자가 확인한 뒤에만 부른다. company_kind: 고객·파트너, company_id: [# 번호]. "
        "같은 회사에 같은 사람(휴대폰·이메일, 둘 다 없으면 이름)이 있으면 더하지 않는다. 같은 연락처의 사람이 다른 회사에 있으면 알리고 멈추며, "
        "사용자가 확인했을 때만 force=true."))
