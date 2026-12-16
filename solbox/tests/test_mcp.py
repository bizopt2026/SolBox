"""로컬 전용 MCP 서버 (app/mcp_tools.py·app/mcp_server.py): 조회 도구·팀 보기 범위·쓰기 스위치·쓰기 규칙 재사용·MCP 프로토콜."""
from __future__ import annotations

import asyncio
import inspect
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select, update

from app import mcp_server, mcp_tools
from app.mcp_tools import SolboxTools
from app.models import (
    BM,
    BidNotice,
    BidNoticeMark,
    Customer,
    CustomerNeed,
    DeptOpportunity,
    Opportunity,
    OpportunityStageChange,
    Partner,
    Solution,
    SolutionChange,
    Team,
    User,
)
from tests.conftest import make_user

READ_TOOLS = {"list_records", "search", "get_record", "recent_changes", "bids_closing", "today_summary", "list_research", "get_research",
              "find_contact", "contact_history"}
WRITE_TOOLS = {"set_solution_stage", "set_opportunity_stage", "set_opportunity_next_step", "set_need_status", "set_bid_mark", "request_research",
               "register_company", "add_contact"}  # 명함 확인·등록 도구: app/mcp_people.py


def tools_for(app, username="kim", write=False) -> SolboxTools:
    return SolboxTools(app.state.session_factory, app.state.mirror, username, write_enabled=write)


@pytest.fixture
def kim(db):
    return make_user(db, "kim", name="김영업")


@pytest.fixture
def world(db, kim):
    """종류마다 한두 건."""
    now = datetime.now()
    partner = Partner(name="한빛테크", description="태양광 모니터링 전문")
    customer = Customer(name="대한전력")
    db.add_all([partner, customer])
    db.flush()
    sol = Solution(name="스마트 계량기", summary="원격 검침", partner_id=partner.id, stage="intake")
    need = CustomerNeed(content="변전소 원격 감시가 필요해요", customer_id=customer.id, customer_name="대한전력")
    bm = BM(name="에너지 임대 사업", summary="설비 임대형")
    opp = Opportunity(name="대한전력 검침 고도화", customer_id=customer.id, owner_user_id=kim.id, created_by_id=kim.id)
    dept = DeptOpportunity(code="SO-001", name="본부 배전 자동화", dept="에너지본부", client="한국가스")
    soon = BidNotice(no="R26BK001", title="원격 검침 시스템 구축", agency="조달청", closes_at=now + timedelta(days=1), first_seen_at=now)
    later = BidNotice(no="R26BK002", title="태양광 유지보수", agency="서울시", closes_at=now + timedelta(days=10),
                      first_seen_at=now - timedelta(days=5))
    db.add_all([sol, need, bm, opp, dept, soon, later])
    db.commit()
    return {"partner": partner, "customer": customer, "solution": sol, "need": need, "bm": bm, "opportunity": opp,
            "dept": dept, "soon": soon, "later": later}


# ---------- 조회 ----------

@pytest.mark.parametrize("kind,expect", [
    ("솔루션", "[솔루션 #"), ("고객니즈", "[고객 니즈 #"), ("사업모델", "[사업 모델 #"), ("입찰공고", "[입찰 공고 #"),
    ("영업기회", "[영업기회 #"), ("본부영업기회", "[본부 영업기회 #"), ("파트너", "[파트너 #"), ("solution", "[솔루션 #"),
])
def test_list_each_kind(app, world, kind, expect):
    out = tools_for(app).list_records(kind)
    assert expect in out


def test_list_line_is_short_and_readable(app, world):
    out = tools_for(app).list_records("솔루션")
    assert out.splitlines()[0].startswith("솔루션 1건")
    assert "스마트 계량기 — 아이템 접수 · 한빛테크 · 원격 검침" in out


def test_list_default_limit_20_and_rest_count(app, db, kim):
    db.add_all([Solution(name=f"솔루션 {i:02d}") for i in range(25)])
    db.commit()
    tools = tools_for(app)
    out = tools.list_records("솔루션")
    assert sum(1 for x in out.splitlines() if x.startswith("[솔루션 #")) == 20
    assert "전체 25건" in out and "외 5건" in out
    assert sum(1 for x in tools.list_records("솔루션", limit=500).splitlines() if x.startswith("[")) == 25  # 최대 100 으로 자른다
    assert sum(1 for x in tools.list_records("솔루션", limit=3).splitlines() if x.startswith("[")) == 3


def test_list_query_filters_and_escapes(app, world):
    tools = tools_for(app)
    assert "원격 검침 시스템 구축" in tools.list_records("입찰 공고", query="검침")
    assert "태양광 유지보수" not in tools.list_records("입찰 공고", query="검침")
    assert "대한전력 검침 고도화" in tools.list_records("영업기회", query="대한전력")  # 고객 이름으로도
    assert "맞는 기록이 없어요" in tools.list_records("파트너", query="100%")  # % 는 글자 그대로


def test_unknown_kind_is_explained(app, world):
    out = tools_for(app).list_records("고양이")
    assert out.startswith("⚠ 모르는 종류") and "솔루션·고객니즈" in out


def test_get_record_detail_and_related(app, world):
    out = tools_for(app).get_record("솔루션", world["solution"].id)
    assert "- 발굴 단계: 아이템 접수" in out and "- 파트너: 한빛테크" in out
    assert f"- 웹 주소: /solutions/{world['solution'].id}" in out
    assert "연결된 것:" in out and "한빛테크" in out.split("연결된 것:")[1]
    bid = tools_for(app).get_record("입찰공고", world["soon"].id)
    assert "공고번호: R26BK001-000" in bid and "D-1" in bid


def test_get_record_missing(app, world):
    assert "찾을 수 없어요" in tools_for(app).get_record("솔루션", 9999)
    assert "찾을 수 없어요" in tools_for(app).get_record("솔루션", "abc")


def test_search_uses_web_search(app, world):
    out = tools_for(app).search("계량기")
    assert "솔루션 1건" in out and "스마트 계량기" in out and "/solutions/" in out
    assert "넣어 주세요" in tools_for(app).search(" ")


def test_recent_changes_window(app, db, world):
    old = datetime.now() - timedelta(days=30)
    db.execute(update(Partner).values(updated_at=old, created_at=old))
    db.execute(update(Solution).values(created_at=old))
    db.commit()
    tools = tools_for(app)
    out = tools.recent_changes(days=7)
    assert "[파트너 #" not in out  # 30일 전 것은 빠진다
    assert "고침 [솔루션 #" in out  # 오래전에 만들고 최근 고친 것
    assert "새로 [영업기회 #" in out
    assert "한빛테크" in tools.recent_changes(days=60, kind="파트너")
    only = tools.recent_changes(days=7, kind="입찰공고")
    assert "[입찰 공고 #" in only and "[솔루션 #" not in only


def test_bids_closing(app, world, db, kim):
    db.add(BidNotice(no="R26BK003", title="지난 공고", closes_at=datetime.now() - timedelta(hours=1)))
    db.add(BidNoticeMark(user_id=kim.id, notice_id=world["soon"].id, starred=True))
    db.commit()
    out = tools_for(app).bids_closing()
    assert "★ [입찰 공고 #" in out and "원격 검침 시스템 구축" in out
    assert "태양광 유지보수" not in out and "지난 공고" not in out
    assert "태양광 유지보수" in tools_for(app).bids_closing(days=14)


def test_today_summary(app, db, world):
    opp = db.get(Opportunity, world["opportunity"].id)
    opp.stage = "proposing"
    db.commit()
    out = tools_for(app).today_summary()
    new_part = out.split("■ 새 입찰 공고")[1].split("■")[0]
    assert "원격 검침 시스템 구축" in new_part and "태양광 유지보수" not in new_part  # 5일 전에 본 공고는 새 공고가 아니다
    opp_part = out.split("■ 바뀐 영업기회")[1].split("■")[0]
    assert "대한전력 검침 고도화" in opp_part and "[단계 발굴 → 제안 중]" in opp_part
    closing = out.split("일 안에 마감하는 입찰 공고")[1]
    assert "원격 검침 시스템 구축" in closing


# ---------- 팀 보기 범위 ----------

@pytest.fixture
def other_team_opp(db, world):
    a, b = Team(name="에너지팀"), Team(name="통신팀")
    db.add_all([a, b])
    db.flush()
    lee = make_user(db, "lee")
    lee.team_id = a.id
    kim = db.scalar(select(User).where(User.username == "kim"))
    kim.team_id = b.id
    opp = Opportunity(name="남의 팀 비밀 건", customer_id=world["customer"].id, owner_user_id=lee.id, created_by_id=lee.id)
    db.add(opp)
    db.commit()
    return opp


def test_team_scope_hides_other_team(app, db, other_team_opp):
    tools = tools_for(app, write=True)
    assert "남의 팀 비밀 건" not in tools.list_records("영업기회")
    summary = tools.today_summary()
    assert "남의 팀 비밀 건" not in summary and "■ 바뀐 영업기회 1건" in summary  # 건수에도 범위가 걸린다
    assert "남의 팀 비밀 건" not in tools.recent_changes()
    assert "남의 팀 비밀 건" not in tools.search("비밀")
    assert "찾을 수 없어요" in tools.get_record("영업기회", other_team_opp.id)
    assert "찾을 수 없어요" in tools.set_opportunity_stage(other_team_opp.id, "보류")
    db.expire_all()
    assert db.get(Opportunity, other_team_opp.id).stage == "discovery"
    # 관리자는 모두 본다 (웹과 같다)
    make_user(db, "boss", role="admin")
    assert "남의 팀 비밀 건" in tools_for(app, "boss").list_records("영업기회")


# ---------- 실행 계정 ----------

def test_user_required_and_active(app, db, world):
    assert "실행 계정이 없어요" in tools_for(app, "").list_records("솔루션")
    assert "없는 아이디" in tools_for(app, "ghost").list_records("솔루션")
    kim = db.scalar(select(User).where(User.username == "kim"))
    kim.is_active = False
    db.commit()
    assert "사용이 중지된 계정" in tools_for(app).list_records("솔루션")


# ---------- 쓰기 스위치 ----------

def test_writes_refused_when_switch_off(app, db, world):
    tools = tools_for(app, write=False)
    for out in (tools.set_solution_stage(world["solution"].id, "boxed"),
                tools.set_opportunity_stage(world["opportunity"].id, "hold"),
                tools.set_opportunity_next_step(world["opportunity"].id, "전화"),
                tools.set_need_status(world["need"].id, "hold"),
                tools.set_bid_mark(world["soon"].id, starred=True)):
        assert out.startswith("⚠ 쓰기 도구가 꺼져 있어요") and "MCP 쓰기 권한" in out
    db.expire_all()
    assert db.get(Solution, world["solution"].id).stage == "intake"
    assert db.scalar(select(BidNoticeMark)) is None


@pytest.mark.parametrize("env,noted", [({}, False), ({"SOLBOX_MCP_WRITE": "0"}, True), ({"SOLBOX_MCP_WRITE": "1"}, True)])
def test_old_write_env_is_only_a_note(env, noted):
    """예전 환경 변수는 쓰기를 켜지 않는다 (2026-12-15: 스위치는 관리 › 시스템 화면). 남아 있으면 안내만."""
    assert (mcp_server.old_env_note(env) is not None) is noted
    assert not hasattr(mcp_server, "write_enabled")


# ---------- 쓰기 ----------

def test_set_solution_stage_goes_through_guards_and_mirror(app, db, world, kim):
    sid = world["solution"].id
    out = tools_for(app, write=True).set_solution_stage(sid, "박스 등록")
    assert "'아이템 접수' → '박스 등록'" in out
    db.expire_all()
    sol = db.get(Solution, sid)
    assert sol.stage == "boxed" and sol.updated_by_id == kim.id  # guards 가 고친 사람을 채운다
    change = db.scalar(select(SolutionChange).where(SolutionChange.solution_id == sid).order_by(SolutionChange.id.desc()))
    assert (change.old_value, change.new_value, change.changed_by_id) == ("intake", "boxed", kim.id)  # 웹과 같은 이력
    assert "박스 등록" in app.state.mirror.path_for(sol).read_text(encoding="utf-8")  # 지식 사본도 맞춘다
    assert "이미 '박스 등록'" in tools_for(app, write=True).set_solution_stage(sid, "boxed")
    assert "모르는 발굴 단계" in tools_for(app, write=True).set_solution_stage(sid, "완료")


def test_set_opportunity_stage_reason_rules(app, db, world, kim):
    oid = world["opportunity"].id
    tools = tools_for(app, write=True)
    out = tools.set_opportunity_stage(oid, "수주")
    assert out.startswith("⚠ 사유를 골라 주세요.") and "가격 경쟁력" in out
    assert "모르는 수주 사유" in tools.set_opportunity_stage(oid, "won", reason="운")
    db.expire_all()
    assert db.get(Opportunity, oid).stage == "discovery"
    out = tools.set_opportunity_stage(oid, "수주", reason="가격 경쟁력", note="단가 우위")
    assert "'발굴' → '수주'" in out and "사유: 가격 경쟁력" in out
    db.expire_all()
    opp = db.get(Opportunity, oid)
    assert (opp.stage, opp.close_reason, opp.close_note, opp.updated_by_id) == ("won", "price", "단가 우위", kim.id)
    moves = db.scalars(select(OpportunityStageChange).where(OpportunityStageChange.opportunity_id == oid)).all()
    assert [(m.from_stage, m.to_stage) for m in moves][-1] == ("discovery", "won")
    tools.set_opportunity_stage(oid, "보류")  # 다른 단계로 가면 사유를 비운다 (apply_stage 규칙)
    db.expire_all()
    assert (db.get(Opportunity, oid).stage, db.get(Opportunity, oid).close_reason) == ("hold", "")


def test_set_opportunity_next_step(app, db, world):
    oid = world["opportunity"].id
    tools = tools_for(app, write=True)
    assert "⚠" in tools.set_opportunity_next_step(oid, "", "2026-12-20")  # 기한만은 안 된다 (parse_progress)
    assert "⚠" in tools.set_opportunity_next_step(oid, "견적 보내기", "12월 20일")
    out = tools.set_opportunity_next_step(oid, "  견적   보내기 ", "2026-12-20")
    assert "'견적 보내기' (기한 2026-12-20)" in out
    db.expire_all()
    opp = db.get(Opportunity, oid)
    assert (opp.next_step, opp.next_step_due) == ("견적 보내기", date(2026, 12, 20))
    assert "비움" in tools.set_opportunity_next_step(oid, "")


def test_set_need_status(app, db, world):
    nid = world["need"].id
    tools = tools_for(app, write=True)
    assert "'새 니즈' → '보류'" in tools.set_need_status(nid, "보류")
    assert "모르는 고객니즈 상태" in tools.set_need_status(nid, "영업기회로")  # 사람이 고르는 넷만
    db.expire_all()
    need = db.get(CustomerNeed, nid)
    assert need.status == "hold"
    need.opportunity_id = world["opportunity"].id
    db.commit()
    assert "영업기회에 묶인" in tools.set_need_status(nid, "해결됨")


def test_set_bid_mark_is_personal(app, db, world, kim):
    bid = world["soon"].id
    tools = tools_for(app, write=True)
    assert "하나는 주세요" in tools.set_bid_mark(bid)
    assert "별표 달았어요" in tools.set_bid_mark(bid, starred=True)
    assert "메모를 저장했어요" in tools.set_bid_mark(bid, memo=" 컨소시엄 검토 ")
    assert "자까지" in tools.set_bid_mark(bid, memo="가" * 5000)
    db.expire_all()
    mark = db.scalar(select(BidNoticeMark))
    assert (mark.user_id, mark.starred, mark.memo) == (kim.id, True, "컨소시엄 검토")
    assert "★" in tools.get_record("입찰공고", bid)


def test_no_delete_tool_and_no_core_writes():
    names = {n for n, _ in inspect.getmembers(SolboxTools, inspect.isfunction)}
    assert not any("delete" in n or "remove" in n for n in names)
    src = Path(mcp_tools.__file__).read_text(encoding="utf-8")
    for word in ("db.delete", "delete(", "update(", "insert(", "execute(text", ".execute(update"):
        assert word not in src  # ORM 변경만 (guards·idmarks 를 거친다)


# ---------- 서버 ----------

def test_server_source_is_stdio_only():
    src = Path(mcp_server.__file__).read_text(encoding="utf-8")
    assert 'run("stdio")' in src
    for word in ("streamable", "sse", "host=", "port="):
        assert word not in src


def _call(server, coro_fn):
    from mcp import Client

    async def go():
        async with Client(server) as client:
            return await coro_fn(client)

    return asyncio.run(go())


def _text(result) -> str:
    return "\n".join(c.text for c in result.content)


def test_protocol_lists_tools_by_switch(app, world):
    read = _call(mcp_server.build_server(tools_for(app)), lambda c: c.list_tools())
    assert {t.name for t in read.tools} == READ_TOOLS
    assert all(t.annotations.read_only_hint for t in read.tools)
    full = _call(mcp_server.build_server(tools_for(app, write=True)), lambda c: c.list_tools())
    assert {t.name for t in full.tools} == READ_TOOLS | WRITE_TOOLS
    assert not any(t.annotations.destructive_hint for t in full.tools)


def test_protocol_call_returns_text(app, world):
    server = mcp_server.build_server(tools_for(app))
    res = _call(server, lambda c: c.call_tool("list_records", {"kind": "솔루션"}))
    assert "스마트 계량기" in _text(res)
    res = _call(server, lambda c: c.call_tool("get_record", {"kind": "파트너", "id": world["partner"].id}))
    assert "태양광 모니터링 전문" in _text(res)


def _config(tmp_path, settings) -> Path:
    cfg = tmp_path / "mcp-config.toml"
    cfg.write_text(f'data_dir = "{settings.data_dir.as_posix()}"\nsecret_key = "test"\n', encoding="utf-8")
    return cfg


def test_make_tools_checks(app, db, world, tmp_path, settings):
    cfg = _config(tmp_path, settings)
    with pytest.raises(SystemExit, match="실행 계정이 없어요"):
        mcp_server.make_tools({"SOLBOX_CONFIG": str(cfg)})
    with pytest.raises(SystemExit, match="없는 아이디"):
        mcp_server.make_tools({"SOLBOX_CONFIG": str(cfg), "SOLBOX_MCP_USER": "ghost"})
    tools = mcp_server.make_tools({"SOLBOX_CONFIG": str(cfg), "SOLBOX_MCP_USER": "kim"})
    try:
        assert not tools.write_enabled and "스마트 계량기" in tools.list_records("솔루션")
    finally:
        tools.close()
    empty = tmp_path / "empty.toml"
    empty.write_text(f'data_dir = "{(tmp_path / "nothing").as_posix()}"\nsecret_key = "test"\n', encoding="utf-8")
    with pytest.raises(SystemExit, match="DB 가 없어요"):
        mcp_server.make_tools({"SOLBOX_CONFIG": str(empty), "SOLBOX_MCP_USER": "kim"})
    assert not (tmp_path / "nothing").exists()  # DB 를 만들지 않는다


@pytest.mark.slow
def test_stdio_subprocess(app, db, world, tmp_path, settings):
    """실제로 띄우는 길: Claude Code 처럼 자식 프로세스로 띄워 표준 입출력으로만 말한다."""
    from mcp import Client, StdioServerParameters

    env = {**os.environ, "SOLBOX_CONFIG": str(_config(tmp_path, settings)), "SOLBOX_MCP_USER": "kim"}
    env["SOLBOX_MCP_WRITE"] = "1"  # 예전 환경 변수가 남아 있어도 쓰기 도구는 나오지 않는다 (스위치는 관리 › 시스템, 2026-12-15)
    params = StdioServerParameters(command=sys.executable, args=["-m", "app.mcp_server"], env=env,
                                   cwd=str(tmp_path))  # 다른 폴더에서 띄워도 솔박스 코드를 찾는다 (설치한 패키지)

    async def go():
        async with Client(params, read_timeout_seconds=60) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            summary = _text(await client.call_tool("today_summary", {}))
            return names, summary

    names, summary = asyncio.run(go())
    assert names == READ_TOOLS
    assert "원격 검침 시스템 구축" in summary
