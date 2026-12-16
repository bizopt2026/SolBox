"""명함 확인 (app/card_lookup.py, 명령줄 contact-find·contact-history): 찾기(이름·회사·전화·이메일 정규화)·활동 기록·팀 보기 범위·
등록 구분 제안·가려 보이기. 2026-12-16 MCP 서버를 없애며 tests/test_mcp_people.py 에서 옮겨 왔다."""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select

from app import card_lookup, cli
from app.card_lookup import LookupProblem, classify, mask_email, mask_phone, redact
from app.models import Activity, Contact, Customer, Partner, Team, User
from tests.conftest import make_user

PHONE = "010-1234-5678"
EMAIL = "Hong.GD@KT.com"


def find(app, username="kim", **kw) -> str:
    with cli._as_user(app.state.session_factory, username) as (db, _user):
        return card_lookup.find_contact(db, **kw)


def history(app, kind, rid, username="kim", limit=card_lookup.HISTORY_LIMIT) -> str:
    with cli._as_user(app.state.session_factory, username) as (db, _user):
        return card_lookup.contact_history(db, kind, rid, limit)


@pytest.fixture
def kim(db):
    return make_user(db, "kim", name="김영업")


@pytest.fixture
def card_world(db, kim):
    kt = Customer(name="KT", aliases="케이티", industry="통신")
    suwon = Customer(name="수원시청")
    hanbit = Partner(name="㈜한빛테크", contact="대표 02-555-1234")
    db.add_all([kt, suwon, hanbit])
    db.flush()
    hong = Contact(name="홍길동", title="에너지사업단 부장", phone=PHONE, email="hong.gd@kt.com", customer_id=kt.id)
    park = Contact(name="박영희", title="대리", phone="010-9999-0000", partner_id=hanbit.id)
    db.add_all([hong, park])
    db.flush()
    meet = Activity(kind="meeting", date=date(2026, 12, 3), title="KT 에너지사업단 미팅", raw_text="원문",
                    summary_md="## 요약\n- 분당 사옥 옥상 태양광 3MW 리파워링 협의", created_by_id=kim.id)
    meet.customers = [kt]
    meet.contacts = [hong]
    older = Activity(kind="tapping", date=date(2026, 11, 20), title="KT 첫 태핑", raw_text="ESS 관심 확인", created_by_id=kim.id)
    older.customers = [kt]
    db.add_all([meet, older])
    db.commit()
    return {"kt": kt, "suwon": suwon, "hanbit": hanbit, "hong": hong, "park": park, "meet": meet, "older": older}


# ---------- 등록 구분 제안 ----------

@pytest.mark.parametrize("company,email,expect", [
    ("수원시청", "", "customer"),
    ("수원시 기후에너지과", "", "customer"),
    ("가평군", "", "customer"),
    ("경기도 에너지산업과", "", "customer"),
    ("서울특별시", "", "customer"),
    ("강남구청 도시재생과", "", "customer"),
    ("분당동 행정복지센터", "", "customer"),
    ("한국전력공사", "", "customer"),
    ("한국에너지공단", "", "customer"),
    ("조달청", "", "customer"),
    ("산업통상자원부", "", "customer"),
    ("국립환경과학원", "", "customer"),
    ("한국에너지기술연구원", "", "customer"),
    ("한전", "", "customer"),
    ("KT", "", "customer"),
    ("(주)케이티", "", "customer"),
    ("KT 에너지사업단", "", "customer"),
    ("KT엔지니어링", "", "customer"),
    ("kt ds", "", "customer"),
    ("어느 사업단", "someone@korea.kr", "customer"),
    ("에너지 담당", "a@energy.go.kr", "customer"),
    ("에너지사업단", "a@kt.com", "customer"),
    ("KT&G", "", "ask"),
    ("케이티앤지", "", "ask"),
    ("KTB투자증권", "", "ask"),
    ("한빛테크", "", "ask"),
    ("삼성전자 영업부", "", "ask"),
    ("대도", "", "ask"),
    ("솔루엠", "x@gmail.com", "ask"),
])
def test_classify(company, email, expect):
    kind, why = classify(company, email)
    assert kind == expect, (company, why)


# ---------- 찾기 ----------

def test_find_by_phone_digits_only(app, card_world):
    out = find(app, phone="+82 10 1234 5678")
    assert out.startswith("솔박스에 등록된 사람이에요: 홍길동 (고객 KT)")
    assert "분당 사옥 옥상 태양광 3MW 리파워링 협의" in out and "2026-12-03 · 회의 · KT 에너지사업단 미팅" in out
    assert PHONE not in out and "010-****-5678" in out  # 결과의 번호는 가린다
    assert "hong.gd@kt.com" not in out and "h***@kt.com" in out


def test_find_by_email_ignores_case(app, card_world):
    out = find(app, email=EMAIL)
    assert "솔박스에 등록된 사람이에요: 홍길동" in out
    assert "KT 첫 태핑" in out  # 회사의 다른 기록도 (최근 순)


def test_find_by_name_and_company_alias(app, card_world):
    out = find(app, name="홍 길동", company="케이티")
    assert out.startswith("솔박스에 등록된 사람이에요: 홍길동")


def test_find_name_only_is_only_similar(app, card_world):
    out = find(app, name="홍길동")
    assert "확실히 같은 사람·회사는 없고" in out and "이름이 비슷한 사람" in out


def test_find_company_without_person(app, card_world):
    out = find(app, name="이몽룡", company="(주) 한빛 테크", phone="010-2222-3333")
    assert out.startswith("회사는 솔박스에 있고 이 사람은 담당자로 없어요: [파트너 #")
    assert "웹" in out and "등록 구분" not in out


def test_find_company_by_mail_domain(app, card_world):
    out = find(app, name="성춘향", company="에너지사업단", email="chun@kt.com")
    assert "회사는 솔박스에 있고" in out and "같은 메일 도메인(kt.com)" in out


def test_find_new_company_gets_suggestion(app, card_world):
    out = find(app, name="이도령", company="가평군 기획예산과")
    assert out.startswith("솔박스에 없어요")
    assert "등록 구분 제안: 고객 (지자체 이름(가평군))" in out and "웹 화면" in out
    out = find(app, company="솔루엠")
    assert "사용자에게 물어보세요" in out
    for text in (out, find(app, name="홍길동")):
        assert "MCP" not in text and "add_contact" not in text and "register_company" not in text


def test_find_requires_something(app, card_world):
    with pytest.raises(LookupProblem, match="이름·회사·전화·이메일"):
        find(app)


def test_history_and_team_scope(app, db, card_world):
    a, b = Team(name="에너지팀"), Team(name="통신팀")
    db.add_all([a, b])
    db.flush()
    lee = make_user(db, "lee")
    lee.team_id = a.id
    kim = db.scalar(select(User).where(User.username == "kim"))
    kim.team_id = b.id
    secret = Activity(kind="meeting", date=date(2026, 12, 10), title="남의 팀 KT 비밀 미팅", raw_text="비밀", created_by_id=lee.id, team_id=a.id)
    secret.customers = [db.get(Customer, card_world["kt"].id)]
    db.add(secret)
    db.commit()
    out = history(app, "고객", card_world["kt"].id)
    assert "남의 팀 KT 비밀 미팅" not in out and "활동 기록 2건" in out and "홍길동(#" in out
    assert "남의 팀 KT 비밀 미팅" not in find(app, phone=PHONE)
    assert "남의 팀 KT 비밀 미팅" in history(app, "고객", card_world["kt"].id, username="lee")
    person = history(app, "담당자", card_world["hong"].id)
    assert "활동 기록 1건" in person and "KT 에너지사업단 미팅" in person
    with pytest.raises(LookupProblem, match="찾을 수 없어요"):
        history(app, "파트너", 9999)
    with pytest.raises(LookupProblem, match="모르는 종류"):
        history(app, "솔루션", 1)


def test_history_more_hint_uses_cli(app, db, kim, card_world):
    for day in range(1, 8):
        extra = Activity(kind="other", date=date(2026, 10, day), title=f"통화 {day}", raw_text="통화", created_by_id=kim.id)
        extra.contacts = [card_world["hong"]]
        db.add(extra)
    db.commit()
    out = find(app, phone=PHONE)
    assert f"python -m app.cli contact-history --user <아이디> 담당자 {card_world['hong'].id}" in out
    assert "활동 기록 8건 중 3건" in history(app, "담당자", card_world["hong"].id, limit=3)


def test_masks():
    assert mask_phone("010-1234-5678") == "010-****-5678" and mask_phone("") == "" and mask_phone("123") == "****"
    assert mask_email("Hong@KT.com") == "H***@kt.com" and mask_email("없음") == ""
    assert mask_phone("02-555-1234") == "02-****-1234" and mask_phone("+82 10 1234 5678") == "010-****-5678"


def test_redact_free_text():
    out = redact("홍길동 부장 010-1234-5678, 사무실 02-555-1234, hong.gd@kt.com 로 연락 / 01099990000")
    assert out == "홍길동 부장 010-****-5678, 사무실 02-****-1234, h***@kt.com 로 연락 / 010-****-0000"
    assert redact(out) == out and redact(None) == "" and redact("2026-12-14 회의, 3MW") == "2026-12-14 회의, 3MW"


def test_redact_masks_fragment_left_at_cut():
    assert redact("담당 010-1234-56…") == "담당 ****…" and redact("메일 hong.gd@kt…") == "메일 ****…"
    assert redact("3MW 리파워링 12…") == "3MW 리파워링 12…"  # 숫자 4개 미만은 그대로


def test_activity_preview_masks_contact_values(app, db, kim, card_world):
    long_head = "가" * 100
    note = Activity(kind="meeting", date=date(2026, 12, 10), title="KT 후속 010-2222-3333 통화", raw_text="원문",
                    summary_md=f"- {long_head} 담당 010-4444-5555 메일 secret.person@kt.com 으로 자료", created_by_id=kim.id)
    note.customers = [card_world["kt"]]
    db.add(note)
    db.commit()
    for out in (history(app, "고객", card_world["kt"].id), find(app, company="KT")):
        assert "KT 후속 010-****-3333 통화" in out
        for value in ("2222-3333", "4444", "secret.person", "010-4444-55"):  # 잘린 끝에 번호 일부가 남지 않는다
            assert value not in out


def test_lookup_writes_nothing(app, db, card_world):
    before = [db.query(m).count() for m in (Customer, Partner, Contact, Activity)]
    find(app, name="새사람", company="새회사", phone="010-7777-8888", email="new@new.invalid")
    db.expire_all()
    assert [db.query(m).count() for m in (Customer, Partner, Contact, Activity)] == before
