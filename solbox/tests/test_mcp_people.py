"""MCP 명함 확인·등록 도구 (app/mcp_people.py): 찾기(이름·회사·전화·이메일 정규화)·활동 기록·팀 보기 범위·등록 구분 제안·쓰기 스위치·중복 거절·로그."""
from __future__ import annotations

import asyncio
import logging
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, OperationalError

from app import mcp_people, mcp_server
from app.mcp_people import PeopleTools, classify, mask_email, mask_phone
from app.mcp_tools import WRITE_OFF, SolboxTools, redact
from app.models import Activity, Contact, Customer, Partner, Team, User
from tests.conftest import make_user

PHONE = "010-1234-5678"
EMAIL = "Hong.GD@KT.com"


def people_for(app, username="kim", write=False) -> PeopleTools:
    return PeopleTools(SolboxTools(app.state.session_factory, app.state.mirror, username, write_enabled=write))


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
    out = people_for(app).find_contact(phone="+82 10 1234 5678")
    assert out.startswith("솔박스에 등록된 사람이에요: 홍길동 (고객 KT)")
    assert "분당 사옥 옥상 태양광 3MW 리파워링 협의" in out and "2026-12-03 · 회의 · KT 에너지사업단 미팅" in out
    assert PHONE not in out and "010-****-5678" in out  # 결과의 번호는 가린다
    assert "hong.gd@kt.com" not in out and "h***@kt.com" in out


def test_find_by_email_ignores_case(app, card_world):
    out = people_for(app).find_contact(email=EMAIL)
    assert "솔박스에 등록된 사람이에요: 홍길동" in out
    assert "KT 첫 태핑" in out  # 회사의 다른 기록도 (최근 순)


def test_find_by_name_and_company_alias(app, card_world):
    out = people_for(app).find_contact(name="홍 길동", company="케이티")
    assert out.startswith("솔박스에 등록된 사람이에요: 홍길동")


def test_find_name_only_is_only_similar(app, card_world):
    out = people_for(app).find_contact(name="홍길동")
    assert "확실히 같은 사람·회사는 없고" in out and "이름이 비슷한 사람" in out


def test_find_company_without_person(app, card_world):
    out = people_for(app, write=True).find_contact(name="이몽룡", company="(주) 한빛 테크", phone="010-2222-3333")
    assert out.startswith("회사는 솔박스에 있고 이 사람은 담당자로 없어요: [파트너 #")
    assert "add_contact" in out and "등록 구분" not in out


def test_find_company_by_mail_domain(app, card_world):
    out = people_for(app).find_contact(name="성춘향", company="에너지사업단", email="chun@kt.com")
    assert "회사는 솔박스에 있고" in out and "같은 메일 도메인(kt.com)" in out


def test_find_new_company_gets_suggestion(app, card_world):
    out = people_for(app, write=True).find_contact(name="이도령", company="가평군 기획예산과")
    assert out.startswith("솔박스에 없어요")
    assert "등록 구분 제안: 고객 (지자체 이름(가평군))" in out and "register_company" in out
    out = people_for(app).find_contact(company="솔루엠")
    assert "사용자에게 물어보세요" in out and "MCP 쓰기 권한" in out


def test_find_requires_something(app, card_world):
    assert people_for(app).find_contact().startswith("⚠ 이름·회사·전화·이메일")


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
    out = people_for(app).contact_history("고객", card_world["kt"].id)
    assert "남의 팀 KT 비밀 미팅" not in out and "활동 기록 2건" in out and "홍길동(#" in out
    assert "남의 팀 KT 비밀 미팅" not in people_for(app).find_contact(phone=PHONE)
    person = people_for(app).contact_history("담당자", card_world["hong"].id)
    assert "활동 기록 1건" in person and "KT 에너지사업단 미팅" in person
    assert "찾을 수 없어요" in people_for(app).contact_history("파트너", 9999)
    assert "모르는 종류" in people_for(app).contact_history("솔루션", 1)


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


def test_list_line_masks_before_cutting(app, db, card_world):
    hanbit = card_world["hanbit"]
    hanbit.description = "시" * 48 + " 담당 010-1234-5678"  # 목록 줄의 60자 자르기 경계에 번호가 걸린다
    db.commit()
    tools = SolboxTools(app.state.session_factory, app.state.mirror, "kim")
    for out in (tools.list_records("파트너"), tools.recent_changes(30, "파트너"), tools.search("한빛")):
        line = next(x for x in out.splitlines() if "한빛테크" in x)
        assert "010-123" not in line and "1234" not in line and "010-***" in line, line


def test_non_db_error_is_generic_and_not_logged(app, db, card_world, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    people = people_for(app)

    def boom(*_a, **_k):
        raise ValueError("bad value for 김비밀 010-1212-3434 secret.value@example.com")

    monkeypatch.setattr(people, "_match", boom)
    out = people.find_contact(name="김비밀", phone="010-1212-3434")
    assert out.startswith("⚠ 솔박스가 이 요청을 처리하지 못했어요") and "ValueError" in out
    for text in (out, caplog.text):
        for value in ("김비밀", "1212", "3434", "secret.value", "bad value"):
            assert value not in text
    tools = SolboxTools(app.state.session_factory, app.state.mirror, "kim")
    monkeypatch.setattr("app.mcp_tools._detail", boom)
    out = tools.get_record("파트너", card_world["hanbit"].id)
    assert out.startswith("⚠ 솔박스가 이 요청을 처리하지 못했어요") and "1212" not in out


def test_activity_preview_masks_contact_values(app, db, kim, card_world):
    long_head = "가" * 100
    note = Activity(kind="meeting", date=date(2026, 12, 10), title="KT 후속 010-2222-3333 통화", raw_text="원문",
                    summary_md=f"- {long_head} 담당 010-4444-5555 메일 secret.person@kt.com 으로 자료", created_by_id=kim.id)
    note.customers = [card_world["kt"]]
    db.add(note)
    db.commit()
    for out in (people_for(app).contact_history("고객", card_world["kt"].id), people_for(app).find_contact(company="KT")):
        assert "KT 후속 010-****-3333 통화" in out
        for value in ("2222-3333", "4444", "secret.person", "010-4444-55"):  # 잘린 끝에 번호 일부가 남지 않는다
            assert value not in out


def test_get_record_and_search_mask_partner_contact(app, db, card_world):
    hanbit = card_world["hanbit"]
    hanbit.contact = "대표 김대표 010-8765-4321 / ceo.kim@hanbit.invalid"
    hanbit.memo = "회계 담당 02-555-9876"
    hanbit.description = "ESS 시공, 문의 sales@hanbit.invalid"
    db.commit()
    tools = SolboxTools(app.state.session_factory, app.state.mirror, "kim")
    out = tools.get_record("파트너", hanbit.id)
    assert "010-****-4321" in out and "c***@hanbit.invalid" in out and "02-****-9876" in out and "s***@hanbit.invalid" in out
    for value in ("8765", "ceo.kim", "555-9876", "sales@"):
        assert value not in out
    for out in (tools.search("한빛"), tools.list_records("파트너")):
        assert "sales@" not in out and "s***@hanbit.invalid" in out


# ---------- 쓰기 ----------

def test_writes_refused_when_switch_off(app, db, card_world):
    people = people_for(app)
    assert "쓰기 도구가 꺼져" in people.register_company("고객", "가평군")
    assert "쓰기 도구가 꺼져" in people.add_contact("고객", card_world["kt"].id, "성춘향")
    assert db.scalar(select(func.count()).select_from(Customer)) == 2


def test_register_customer_with_contact(app, db, card_world, settings):
    out = people_for(app, write=True).register_company("고객", "가평군청", industry="지자체", contact_name="이도령",
                                                    contact_title="기획예산과 주무관", phone="031-580-0000", email="lee@korea.kr")
    assert out.startswith("고객로 등록했어요: [고객 #") and "담당자 [담당자 #" in out
    db.expire_all()
    c = db.scalar(select(Customer).where(Customer.name == "가평군청"))
    kim = db.scalar(select(User).where(User.username == "kim"))
    assert (c.industry, c.origin_type, c.created_by_id) == ("지자체", "manual", kim.id)
    assert [(p.name, p.title, p.email) for p in c.contacts] == [("이도령", "기획예산과 주무관", "lee@korea.kr")]
    assert (settings.knowledge_dir / "customers").exists()  # 지식 사본을 맞춘다


def test_register_partner(app, db, card_world):
    out = people_for(app, write=True).register_company("파트너", "솔루엠", industry="ESL 제조", aliases="SOLUM")
    assert "파트너로 등록했어요" in out
    db.expire_all()
    p = db.scalar(select(Partner).where(Partner.name == "솔루엠"))
    assert (p.description, p.aliases) == ("ESL 제조", "SOLUM")


def test_register_refuses_near_matches(app, db, card_world):
    people = people_for(app, write=True)
    out = people.register_company("고객", "케이티")
    assert out.startswith("등록하지 않았어요") and "[고객 #" in out and "웹 화면" in out and "force" not in out
    out = people.register_company("고객", "한빛테크놀로지")  # 이름이 서로 포함 (파트너 쪽도 본다)
    assert out.startswith("등록하지 않았어요") and "[파트너 #" in out
    out = people.register_company("고객", "새회사", contact_name="홍길동", phone="01012345678")  # 같은 연락처의 사람
    assert out.startswith("등록하지 않았어요") and "같은 연락처의 사람" in out
    assert db.scalar(select(func.count()).select_from(Customer)) == 2
    assert people.register_company("고객", "한빛테크놀로지").startswith("등록하지 않았어요")  # 되풀이해도 늘 멈춘다
    with pytest.raises(TypeError):  # 건너뛰는 인자는 없다
        people.register_company("고객", "한빛테크놀로지", force=True)
    assert "회사 이름을 주세요" in people.register_company("고객", "  ")
    assert "담당자 이름" in people.register_company("고객", "또다른회사", phone="010-1111-2222")
    assert "모르는 종류" in people.register_company("솔루션", "또다른회사")


def test_register_checks_aliases(app, db, card_world):
    out = people_for(app, write=True).register_company("파트너", "에이치비", aliases="에이치 비")
    assert out.startswith("⚠") and "다른 이름" in out


def test_add_contact(app, db, card_world):
    people = people_for(app, write=True)
    kt_id = card_world["kt"].id
    assert "이미 이 회사의 담당자" in people.add_contact("고객", kt_id, "홍길동", phone="01012345678")
    moved = people.add_contact("고객", card_world["suwon"].id, "홍길동", email="HONG.GD@kt.com")
    assert moved.startswith("더하지 않았어요: 같은 연락처의 사람이 다른 회사에")
    out = people.add_contact("고객", kt_id, "성춘향", title="과장", phone="010-3333-4444")
    assert out.startswith("담당자를 더했어요: [담당자 #") and "[고객 #" in out
    assert "웹 화면" in moved and "force" not in moved
    with pytest.raises(TypeError):
        people.add_contact("고객", card_world["suwon"].id, "홍길동", email="hong.gd@kt.com", force=True)
    assert "찾을 수 없어요" in people.add_contact("파트너", 9999, "누구")
    assert "담당자 이름을 주세요" in people.add_contact("고객", kt_id, "")
    db.expire_all()
    assert sorted(c.name for c in db.get(Customer, kt_id).contacts) == ["성춘향", "홍길동"]


def test_no_logging_of_contact_values(app, db, card_world, caplog):
    caplog.set_level(logging.DEBUG)
    people = people_for(app, write=True)
    people.find_contact(phone=PHONE, email=EMAIL)
    people.register_company("고객", "로그시험", contact_name="김로그", phone="010-7777-8888", email="log.test@example.invalid")
    text = caplog.text.lower()
    for value in ("1234-5678", "12345678", "hong.gd", "7777", "log.test"):
        assert value not in text
    src = Path(mcp_people.__file__).read_text(encoding="utf-8")
    assert "logging" not in src and "print(" not in src


def test_no_delete_or_core_writes_in_people_tools():
    src = Path(mcp_people.__file__).read_text(encoding="utf-8")
    for word in ("db.delete", "delete(", "update(", "insert(", "execute(text", ".execute(update"):
        assert word not in src


def test_db_error_is_generic_and_not_logged(app, db, card_world, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    people = people_for(app, write=True)
    params = {"name": "김오류", "phone": "010-6666-7777", "email": "error.person@example.invalid"}

    def boom(_db, _objs):
        raise IntegrityError("INSERT INTO contacts (name, phone, email) VALUES (?, ?, ?)", params, Exception("UNIQUE constraint failed: contacts.email"))

    monkeypatch.setattr(people.tools, "_resync", boom)
    out = people.register_company("고객", "오류시험", contact_name="김오류", phone="010-6666-7777", email="error.person@example.invalid")
    assert out.startswith("⚠ 솔박스가 이 요청을 처리하지 못했어요") and "IntegrityError" in out
    for text in (out, caplog.text):
        for value in ("김오류", "6666", "error.person", "INSERT", "UNIQUE", "contacts.email"):
            assert value not in text
    assert "IntegrityError" in caplog.text  # 종류 이름만 남는다

    def locked_other(*_a, **_k):
        raise OperationalError("SELECT * FROM contacts WHERE email = ?", ("error.person@example.invalid",), Exception("no such column: x"))

    monkeypatch.setattr(people, "_match", locked_other)
    out = people.find_contact(email="error.person@example.invalid")
    assert out.startswith("⚠ 솔박스가 이 요청을 처리하지 못했어요") and "error.person" not in out and "SELECT" not in out


# ---------- 서버 ----------

def _names(server) -> set[str]:
    from mcp import Client

    async def go():
        async with Client(server) as client:
            return {t.name for t in (await client.list_tools()).tools}

    return asyncio.run(go())


def test_protocol_lists_people_tools_by_switch(app, card_world):
    tools = SolboxTools(app.state.session_factory, app.state.mirror, "kim", write_enabled=False)
    assert {"find_contact", "contact_history"} <= _names(mcp_server.build_server(tools))
    assert not {"register_company", "add_contact"} & _names(mcp_server.build_server(tools))
    tools.write_enabled = True
    assert {"register_company", "add_contact"} <= _names(mcp_server.build_server(tools))


def test_write_tools_have_no_skip_argument(app, card_world):
    from mcp import Client

    tools = SolboxTools(app.state.session_factory, app.state.mirror, "kim", write_enabled=True)

    async def go():
        async with Client(mcp_server.build_server(tools)) as client:
            return {t.name: (getattr(t, "input_schema", None) or getattr(t, "inputSchema", {})).get("properties", {}) for t in (await client.list_tools()).tools}

    props = asyncio.run(go())
    assert "force" not in props["register_company"] and "force" not in props["add_contact"]


def test_switch_off_after_start_blocks_people_writes_at_once(app, card_world):
    """관리 › 시스템에서 'MCP 쓰기 권한'을 끄면, 시작할 때 켜져 있었어도 명함 등록 도구가 바로 막힌다."""
    state = {"on": True}
    people = PeopleTools(SolboxTools(app.state.session_factory, app.state.mirror, "kim", write_enabled=True,
                                     switch=lambda: state["on"]))
    state["on"] = False
    assert people.register_company("고객", "가평군청") == f"⚠ {WRITE_OFF}"
    assert people.add_contact("고객", card_world["kt"].id, "새사람") == f"⚠ {WRITE_OFF}"
    out = people.find_contact(company="솔루엠")
    assert "MCP 쓰기 권한" in out and "register_company" not in out
