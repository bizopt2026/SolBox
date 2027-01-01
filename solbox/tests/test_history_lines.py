"""이력 표시 정리 (2027-01-01): 상세 화면의 연결 이력과 니즈의 상태·영업기회 이력이 줄을 고르고 세는 규칙."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import update

from app import history, link_history, ontology, visibility
from app.models import Activity, Contract, CustomerNeed, CustomerNeedChange, DeptOpportunity, LinkChange, Partner, Report, ReportPlanItem, Solution
from tests.conftest import make_user
from tests.test_team_visibility import _login, _world


def _by(db, user, work):
    """`user` 가 이은 것으로 남긴다."""
    db.info["user_id"] = user.id
    work()
    db.commit()
    db.info.pop("user_id")


@pytest.fixture
def five(app, db):
    """다섯 공용 화면에 두 팀이 각각 활동 기록과 영업기회를 이었다."""
    w = _world(app, db)
    w["park"].name, w["lee"].name = "박비팀", "이에이"
    s, p, n = Solution(name="공용솔루션"), Partner(name="공용파트너"), CustomerNeed(position=0, customer_id=w["cust"].id, content="공용니즈")
    d = DeptOpportunity(code="D-1", name="공용본부건")
    db.add_all([s, p, n, d])
    db.commit()
    db.query(CustomerNeed).order_by(CustomerNeed.id).first().content = "처음니즈"
    for key, who in (("B", w["park"]), ("A", w["lee"])):
        act, opp = w[key]["activity"], w[key]["opportunity"]

        def link(act=act, opp=opp):
            act.solutions, act.partners, opp.solutions = [s], [p], [s]
            act.dept_opportunities = [d]
            n.opportunity_id = opp.id

        def unlink():
            n.opportunity_id = None

        _by(db, who, link)
        if key == "B":
            _by(db, who, unlink)
    w.update(solution=s, partner=p, need=n, dept=d)
    w["urls"] = {"solution": f"/solutions/{s.id}", "need": f"/needs/{n.id}", "partner": f"/partners/{p.id}", "dept": f"/dept-opportunities/{d.id}", "customer": f"/customers/{w['cust'].id}"}
    return w


def _history(page: str) -> str:
    """화면의 이력 카드들만."""
    return "".join(part.split("</section>")[0] for part in page.split('<section class="card hist-card')[1:])


@pytest.mark.parametrize("screen", ["solution", "need", "partner", "dept", "customer"])
@pytest.mark.parametrize("who", ["kim", "choi"])  # 다른 팀 사람, 팀 없는 사람
def test_history_lines_by_screen_and_viewer(app, five, screen, who):
    page = _login(app, who).get(five["urls"][screen]).text
    cards = _history(page)
    b = five["B"]
    assert "박비팀" not in cards and "B팀" not in cards
    for t, o in (("활동 기록", b["activity"]), ("영업기회", b["opportunity"])):
        assert f"(지운 {t} {o.id})" not in page
    if who == "kim":
        assert "A팀" in cards and ("이에이" in cards or screen == "customer")


@pytest.mark.parametrize("screen", ["solution", "need", "partner", "dept", "customer"])
def test_history_lines_for_someone_who_sees_all(app, db, five, screen):
    five["kim"].view_all_teams = True
    db.commit()
    cards = _history(_login(app, "kim").get(five["urls"][screen]).text)
    assert ("박비팀" in cards or screen == "customer") and "B팀" in cards


@pytest.mark.parametrize("screen", ["solution", "need", "partner"])
def test_history_lines_of_deleted_records(app, db, five, screen):
    make_user(db, "boss", role="admin")
    ids = (five["B"]["activity"].id, five["B"]["opportunity"].id)
    for o in (five["B"]["activity"], five["B"]["opportunity"]):
        db.delete(o)
    db.commit()
    kim, boss = (_login(app, u).get(five["urls"][screen]).text for u in ("kim", "boss"))
    assert "(지운 " not in kim and "박비팀" not in _history(kim)
    assert any(f"(지운 {t} {i})" in boss for t, i in zip(("활동 기록", "영업기회"), ids))


def test_a_deleted_shared_record_still_has_its_line(app, db, five):
    old = Solution(name="지울솔루션")
    db.add(old)
    db.commit()
    opp = five["A"]["opportunity"]
    opp.solutions = [five["solution"], old]
    db.commit()
    gone = old.id
    opp.solutions = [five["solution"]]
    db.commit()
    db.delete(old)
    db.commit()
    assert f"(지운 솔루션 {gone})" in _login(app, "kim").get(f"/opportunities/{opp.id}").text


def test_history_lines_of_team_chat_work(app, db, five):
    make_user(db, "boss", role="admin")
    b = five["B"]["activity"]
    b.from_team_chat = True
    db.commit()
    boss = _login(app, "boss")
    url = five["urls"]["partner"]
    assert "박비팀" not in _history(boss.get(url).text)
    assert "박비팀" in _history(_login(app, "park").get(url).text)
    with visibility.all_chat_work(db):
        db.delete(db.get(Activity, b.id))
        db.commit()
    page = boss.get(url).text
    assert f"(지운 활동 기록 {b.id})" not in page and "박비팀" not in _history(page)


def test_history_line_count(app, db, five):
    s, need = five["solution"], five["need"]
    mine, other = five["A"]["opportunity"], five["B"]["opportunity"]
    for _ in range(40):
        for action in ("removed", "added"):
            db.add(LinkChange(relation="R28", a_type="opportunity", a_id=other.id, b_type="solution", b_id=s.id, action=action, changed_by_id=five["park"].id))
        db.add(CustomerNeedChange(need_id=need.id, field="opportunity_id", old_value="", new_value=str(other.id), changed_by_id=five["park"].id))
    db.commit()
    page = _login(app, "kim").get(five["urls"]["solution"]).text
    assert "A팀기회" in _history(page) and "A팀미팅" in _history(page)
    assert "A팀기회" in _history(_login(app, "kim").get(five["urls"]["need"]).text)
    visibility.scope_reads(db, five["kim"])
    assert len(link_history.rows_for(db, s, limit=2)) == 2
    assert all(str(other.id) not in (r["old"], r["new"]) and "B팀" not in r["old"] + r["new"] for r in history.change_rows(db, need))


def _linkable() -> dict[str, type]:
    """이력에 상대로 나올 수 있는 유형 -> 모델."""
    kept = {*link_history.TABLE_RELATIONS.values(), *(rel for cols in link_history.FK_COLUMNS.values() for _col, rel, _other in cols)}
    codes = {c for r in ontology.RELATIONS if r.key in kept for c in (*r.source, *r.target)}
    return {code: link_history._model_of(code) for code in sorted(codes)}


FILTERED_CODES = [code for code, m in _linkable().items() if m in visibility.FILTERED]  # 새 유형이 생기면 저절로 들어온다


def _one_of(db, w, code: str, side: str):
    """그 팀의 `code` 기록 하나. 두 팀 자료에 없는 유형은 여기에 만드는 법을 더한다 (없으면 시험이 멈춘다)."""
    if code == "report_item":
        report = Report(unit="week", period_start=date(2027, 1, 4), period_end=date(2027, 1, 8), team_id=w[side]["project"].team_id, created_by_id=w["park" if side == "B" else "lee"].id)
        db.add(report)
        db.flush()
        item = ReportPlanItem(report_id=report.id, task=f"{side}팀계획")
    elif code == "contract":
        item = Contract(name=f"{side}팀계약", team_id=w[side]["project"].team_id, created_by_id=w["park" if side == "B" else "lee"].id)
    else:
        return w[side][code]
    db.add(item)
    db.commit()
    return item


@pytest.mark.parametrize("code", FILTERED_CODES)
def test_every_filtered_type_follows_the_same_rule(app, db, five, code):
    """유형마다 같은 규칙: 볼 수 있는 상대의 줄만 보이고, 지운 상대의 줄은 모두 보는 사람에게만 보인다."""
    s = five["solution"]
    model = _linkable()[code]
    mine, other = _one_of(db, five, code, "A"), _one_of(db, five, code, "B")
    ids = {"A": mine.id, "B": other.id}
    db.query(LinkChange).delete()
    for i in (*ids.values(), 9999):
        db.add(LinkChange(relation="R28", a_type=code, a_id=i, b_type="solution", b_id=s.id, action="added"))
    db.commit()

    def shown(user) -> list[str]:
        db.expire_all()
        for key in (visibility.VIEWER_KEY, visibility.CHAT_KEY, visibility.CHAT_READS_KEY):
            db.info.pop(key, None)
        visibility.scope_reads(db, user)
        assert visibility.history_hidden(db, model, [*ids.values(), 9999]) == ({ids["B"], 9999} if user is five["kim"] else set())
        return [r["other"] for r in link_history.rows_for(db, s)]

    boss = make_user(db, "boss", role="admin")
    label = ontology.TYPES[code].label
    assert len(shown(five["kim"])) == 1 and f"(지운 {label} 9999)" not in shown(five["kim"])
    rows = shown(boss)
    assert len(rows) == 3 and f"(지운 {label} 9999)" in rows


@pytest.mark.parametrize("field", ["customer_id", "opportunity_id", "project_id"])
def test_report_plan_lines_on_the_linked_screens(app, db, five, field):
    make_user(db, "boss", role="admin")
    code = field.removesuffix("_id")
    target = five["cust"] if code == "customer" else five["A"][code]
    item = _one_of(db, five, "report_item", "B")
    mine = _one_of(db, five, "report_item", "A")
    for i, who in ((item, five["park"]), (mine, five["lee"])):
        _by(db, who, lambda i=i: setattr(i, field, target.id))
    url = ontology.TYPES[code].url(target.id)
    kim, boss = _login(app, "kim"), _login(app, "boss")
    assert _history(kim.get(url).text).count("보고 계획 항목") == 1 and _history(boss.get(url).text).count("보고 계획 항목") == 2
    gone = item.id
    db.delete(item)
    db.commit()
    page = kim.get(url).text
    assert _history(page).count("보고 계획 항목") == 1 and "박비팀" not in _history(page)
    assert f"(지운 보고 계획 항목 {gone})" in boss.get(url).text


def test_every_record_with_a_viewing_rule_that_can_be_linked_is_covered():
    """이력에 상대로 나올 수 있고 보기 규칙이 있는 유형은 모두 가려내는 모델이다. 여기에 없는 유형은 모두가 보는 기록이다."""
    team = {code for code, m in visibility._scoped_codes().items() if code in _linkable()}
    assert team | {"report_item"} == set(FILTERED_CODES)
    assert set(_linkable()) - set(FILTERED_CODES) == {"bm", "contact", "customer", "customer_need", "dept_opportunity", "initiative", "partner", "solution", "strategy"}


def _info(page: str) -> str:
    return page.split("<dt>고친 날</dt>")[0].rsplit("<dl", 1)[1]


def test_need_screen_follows_the_hidden_link(app, db, five):
    """볼 수 없는 영업기회에 묶이고 풀릴 때 함께 바뀐 상태 줄과 고친 사람도 그 줄을 따른다. 사람이 직접 바꾼 것은 그대로 보인다."""
    from app import needs as needs_lib

    n = CustomerNeed(position=0, customer_id=five["cust"].id, content="새 니즈", status="new")
    _by(db, five["lee"], lambda: db.add(n))
    url, other = f"/needs/{n.id}", five["B"]["opportunity"]
    kim, park = _login(app, "kim"), _login(app, "park")

    def bind():
        n.opportunity_id = other.id
        needs_lib.mark_bound(n)

    _by(db, five["park"], bind)
    assert n.status == "reviewing"
    seen, hidden = park.get(url).text, kim.get(url).text
    assert "검토 중" in _history(seen) and "B팀" in _history(seen) and "박비팀" in _info(seen)
    assert "검토 중" not in _history(hidden) and "박비팀" not in _history(hidden) and "박비팀" not in _info(hidden)
    _by(db, five["park"], lambda: setattr(n, "opportunity_id", None))  # 풀기
    seen, hidden = park.get(url).text, kim.get(url).text
    assert "박비팀" in _history(seen) and "박비팀" in _info(seen)
    assert "박비팀" not in _history(hidden) and "박비팀" not in _info(hidden)
    for r in db.query(CustomerNeedChange):  # 5분 전에 있던 일로: 이어서 하는 저장은 따로 한 저장이다
        r.changed_at -= timedelta(minutes=5)
    db.commit()
    _by(db, five["park"], lambda: setattr(n, "status", "hold" if "hold" in needs_lib.STORED_STATUSES else needs_lib.STORED_STATUSES[-1]))  # 직접 바꿈
    hidden = kim.get(url).text
    assert _history(hidden).count("박비팀") == 1 and "박비팀" in _info(hidden)


def _meta(page: str) -> str:
    return page.split('aria-label="기록 정보"')[1].split("</section>")[0]


@pytest.fixture
def saves(app, db):
    """한 니즈에 저장 셋: 이에이가 상태를 바꾸고, 박비팀이 상태와 B팀 영업기회를 함께 바꾼다. (세 번째는 시험마다)"""
    w = _world(app, db)
    w["park"].name, w["lee"].name = "박비팀", "이에이"
    n = CustomerNeed(position=0, customer_id=w["cust"].id, content="공용니즈")
    db.add(n)
    db.commit()
    db.query(CustomerNeedChange).delete()

    def save(who, minutes, **values):
        """`who` 가 `minutes` 분에 한 번 저장한 것으로 남긴다."""
        seen = {r.id for r in db.query(CustomerNeedChange)}
        _by(db, who, lambda: [setattr(n, k, v) for k, v in values.items()])
        when = datetime(2026, 12, 1, 9, minutes)
        for r in db.query(CustomerNeedChange):
            if r.id not in seen:
                r.changed_at = when
        db.execute(update(CustomerNeed).where(CustomerNeed.id == n.id).values(updated_at=when, updated_by_id=who.id))
        db.commit()
        db.expire_all()

    save(w["lee"], 1, status="resolved")
    save(w["park"], 2, status="reviewing", opportunity_id=w["B"]["opportunity"].id)
    return w | {"need": n, "save": save}


def _need_page(app, w, who):
    return _login(app, who).get(f"/needs/{w['need'].id}").text


def test_need_lines_saved_together_while_linked(app, db, saves):
    page = _need_page(app, saves, "kim")
    assert "이에이" in _history(page) and "박비팀" not in _history(page) + _meta(page) and "고친" not in _meta(page)
    saves["kim"].view_all_teams = True
    db.commit()
    page = _need_page(app, saves, "kim")
    assert _history(page).count("박비팀") >= 2 and "B팀" in _history(page) and "박비팀" in _meta(page)


def test_need_lines_saved_together_after_unlinking(app, db, saves):
    saves["save"](saves["park"], 3, status="new", opportunity_id=None)
    page = _need_page(app, saves, "kim")
    assert "이에이" in _history(page) and "박비팀" not in _history(page) + _meta(page) and "고친" not in _meta(page)
    saves["kim"].view_all_teams = True
    db.commit()
    page = _need_page(app, saves, "kim")
    assert _history(page).count("박비팀") >= 4 and "박비팀" in _meta(page)


def test_need_lines_of_another_save_stay(app, db, saves):
    """같은 사람이 따로 한 저장과, 같은 때 다른 사람이 한 저장은 그대로 보인다."""
    n = saves["need"]
    saves["save"](saves["park"], 3, opportunity_id=None)
    saves["save"](saves["park"], 4, status="new")
    page = _need_page(app, saves, "kim")
    assert _history(page).count("박비팀") == 1 and "박비팀" in _meta(page), "따로 한 상태 저장"
    saves["save"](saves["lee"], 2, status="resolved")
    db.refresh(n)
    page = _need_page(app, saves, "kim")
    assert _history(page).count("이에이") == 2 and "이에이" in _meta(page), "같은 때라도 다른 사람의 저장"


def test_need_lines_of_my_own_team_stay(app, saves):
    saves["save"](saves["park"], 3, status="new", opportunity_id=None)
    saves["save"](saves["lee"], 5, status="reviewing", opportunity_id=saves["A"]["opportunity"].id)
    page = _need_page(app, saves, "kim")
    assert "A팀" in _history(page) and _history(page).count("이에이") >= 3 and "박비팀" not in _history(page) and "이에이" in _meta(page)


def test_hidden_saves_do_not_use_up_the_line_limit(app, db, saves):
    """뺀 저장이 많아도 그 밑의 보일 줄까지 읽는다."""
    other = saves["B"]["opportunity"].id
    for i in range(3, 3 + visibility.HISTORY_BATCH // 2 + 1):
        saves["save"](saves["park"], i, **({"status": "new", "opportunity_id": None} if i % 2 else {"status": "reviewing", "opportunity_id": other}))
    page = _need_page(app, saves, "kim")
    assert "이에이" in _history(page) and "박비팀" not in _history(page)


# ---- 활동 기록의 기록 정보 ----

def _edited(page: str) -> str:
    """기록 정보에서 고친 사람과 고친 날 (없으면 빈 글)."""
    card = page.split('id="h-info"')[1].split("</section>")[0]
    return "<dt>고친" + card.split("<dt>고친", 1)[1] if "<dt>고친" in card else ""


@pytest.fixture
def record(app, db):
    """A팀의 활동 기록 하나와 니즈 하나. `save(누가, 몇 분, 바꾸기)` 는 한 번 저장한 것으로 남긴다."""
    w = _world(app, db)
    w["park"].name, w["lee"].name = "박비팀", "이에이"
    act = w["A"]["activity"]
    n = CustomerNeed(position=0, customer_id=w["cust"].id, content="공용니즈", activity_id=act.id)
    db.add(n)
    db.commit()

    def save(who, minutes, work):
        old = {r.id for r in db.query(LinkChange)}, {r.id for r in db.query(CustomerNeedChange)}
        _by(db, who, work)
        when = datetime(2026, 12, 1, 9, minutes)
        for seen, model in zip(old, (LinkChange, CustomerNeedChange)):
            for r in db.query(model):
                if r.id not in seen:
                    r.changed_at = when
        db.execute(update(Activity).where(Activity.id == act.id).values(updated_at=when, updated_by_id=who.id))
        db.commit()
        db.expire_all()

    return w | {"act": act, "need": n, "save": save, "url": f"/activities/{act.id}"}


@pytest.mark.parametrize("by_need", [False, True])  # 기록을 바로 이은 저장, 그 기록의 니즈를 묶은 저장
@pytest.mark.parametrize("undone", [False, True])
def test_activity_info_after_a_linking_save(app, db, record, by_need, undone):
    w, opp = record, record["B"]["opportunity"]
    join = (lambda: setattr(w["need"], "opportunity_id", opp.id)) if by_need else (lambda: w["act"].opportunities.append(opp))
    part = (lambda: setattr(w["need"], "opportunity_id", None)) if by_need else (lambda: w["act"].opportunities.remove(opp))
    w["save"](w["park"], 1, join)
    if undone:
        w["save"](w["park"], 2, part)
    page = _login(app, "kim").get(w["url"]).text
    assert _edited(page) == "" and "박비팀" not in page and "만든 날" in page
    w["kim"].view_all_teams = True
    db.commit()
    shown = _edited(_login(app, "kim").get(w["url"]).text)
    assert "박비팀" in shown and "고친 날" in shown


def test_activity_info_after_another_save(app, db, record):
    """잇는 저장 뒤에 따로 고친 것, 볼 수 있는 영업기회에 이은 것, 같은 때 다른 사람이 고친 것은 그대로 보인다."""
    w = record
    w["save"](w["park"], 1, lambda: w["act"].opportunities.append(w["B"]["opportunity"]))
    w["save"](w["lee"], 1, lambda: setattr(w["act"], "title", "고친 제목"))
    assert "이에이" in _edited(_login(app, "kim").get(w["url"]).text)
    w["save"](w["park"], 3, lambda: setattr(w["act"], "title", "또 고친 제목"))
    assert "박비팀" in _edited(_login(app, "kim").get(w["url"]).text)
    w["save"](w["lee"], 4, lambda: w["act"].opportunities.append(w["A"]["opportunity"]))
    assert "이에이" in _edited(_login(app, "kim").get(w["url"]).text)


def test_activity_screens_do_not_name_the_editor_elsewhere(app, db, record, settings):
    """활동 기록의 고친 사람은 기록 정보에만 나온다: 목록과 지식 사본에는 없다."""
    w = record
    w["save"](w["lee"], 1, lambda: setattr(w["act"], "title", "고친 제목"))
    w["save"](w["park"], 2, lambda: w["act"].opportunities.append(w["B"]["opportunity"]))
    kim = _login(app, "kim")
    for url in ("/activities", "/follow-ups", f"/customers/{w['cust'].id}", "/"):
        assert "박비팀" not in kim.get(url).text, url
    from app.knowledge import KnowledgeMirror

    KnowledgeMirror(settings.knowledge_dir).sync(w["act"])
    copies = "".join(p.read_text(encoding="utf-8") for p in settings.knowledge_dir.rglob("*.md"))
    assert "고친 제목" in copies and "박비팀" not in copies
