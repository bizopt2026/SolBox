"""솔루션과 신규 사업의 단계 되돌리기 (2027-01-01): 영업기회와 같은 규칙. 마지막 단계 변경이 내가 한 것일 때만 보이고 실행한다. 이름은 모두 지어낸 것이다."""
import re

import pytest

from app.models import BM, BMChange, Solution, SolutionChange
from tests.conftest import nloc
from tests.test_next_step_screens import world  # noqa: F401  (고정 장치)

CASES = {  # 이름: (만들기, 주소, 칸, 이력, 이력의 번호 열, 처음, 옮긴, 또 다른 단계, 알림)
    "solution": (lambda: Solution(name="가상 솔루션", stage="intake"), "solutions", "stage", SolutionChange, "solution_id", "intake", "tapping", "survey", "stage"),
    "bm": (lambda: BM(name="가상 신규 사업", kind="new", dev_stage="idea", summary="한 줄"), "bms", "dev_stage", BMChange, "bm_id", "idea", "review", "pilot", "bm_dev_stage"),
}


class Case:
    def __init__(self, db, world, name):  # noqa: F811
        make, path, self.field, self.model, self.key, self.first, self.next, self.third, self.notice = CASES[name]
        self.db, self.me, self.other, self.obj = db, world["me"], world["other"], make()
        db.add(self.obj)
        db.commit()
        self.url = f"/{path}/{self.obj.id}"

    def move(self, who, stage, **kw):
        return who.post(f"{self.url}/stage", data={"stage": stage, **kw}, follow_redirects=False)

    def stage(self):
        self.db.expire_all()
        return getattr(self.obj, self.field)

    def rows(self):
        self.db.expire_all()
        q = self.db.query(self.model).filter(getattr(self.model, self.key) == self.obj.id, self.model.field == self.field)
        return [(r.old_value, r.new_value) for r in q.order_by(self.model.id)]

    def last(self):
        return max(r.id for r in self.db.query(self.model).filter(getattr(self.model, self.key) == self.obj.id, self.model.field == self.field))


@pytest.fixture(params=list(CASES))
def case(request, db, world):  # noqa: F811
    return Case(db, world, request.param)


def _undo(page):
    m = re.search(r'<form[^>]*class="stage-undo".*?</form>', page, re.S)
    return dict(re.findall(r'name="(\w+)" value="([^"]*)"', m.group(0))) if m else None


def test_undo_takes_back_my_last_move(case):
    before = case.rows()
    fields = _undo(case.me.get(case.move(case.me, case.next).headers["location"]).text)
    assert fields == {"stage": case.first, "undo": "1", "seen": case.next, "change": str(case.last())}
    r = case.me.post(f"{case.url}/stage", data=fields, follow_redirects=False)
    assert nloc(r) == f"{case.url}?notice={case.notice}_undone.{case.first}" and case.stage() == case.first
    assert case.rows() == before, "오간 두 줄은 남지 않는다"
    page = case.me.get(r.headers["location"]).text
    assert "되돌렸어요" in page and _undo(page) is None


def test_undo_is_shown_and_run_only_for_the_one_who_moved_it(case):
    url = case.move(case.me, case.next).headers["location"]
    assert _undo(case.me.get(url).text) and _undo(case.other.get(url).text) is None
    for change in (str(case.last()), ""):
        r = case.move(case.other, case.first, undo="1", seen=case.next, change=change)
        assert nloc(r) == f"{case.url}?notice=stage_moved" and case.stage() == case.next


@pytest.mark.parametrize("who", ["other", "me"])
def test_undo_stops_when_the_stage_moved_again_to_the_same_name(case, who):
    """화면을 연 뒤 다시 바뀌었으면, 이름이 같은 단계로 돌아와 있어도 되돌리지 않고 알린다."""
    fields = _undo(case.me.get(case.move(case.me, case.next).headers["location"]).text)
    mover = getattr(case, who)
    case.move(mover, case.third)
    case.move(mover, case.next)
    before = case.rows()
    r = case.me.post(f"{case.url}/stage", data=fields, follow_redirects=False)
    assert nloc(r) == f"{case.url}?notice=stage_moved" and case.stage() == case.next and case.rows() == before
    page = case.me.get(r.headers["location"]).text
    assert ("님이 먼저 단계를 바꿨어요. 지금 내용을 보여 드려요." in page) == (who == "other") and _undo(page) is None
    if who == "me":
        assert "그 사이 단계가 바뀌어 옮기지 않았어요" in page


def test_undo_is_gone_once_someone_else_moved_it(case):
    """옛 알림의 주소를 다시 열어도, 마지막 변경이 남의 것이면 버튼이 없다."""
    url = case.move(case.me, case.next).headers["location"]
    case.move(case.other, case.third)
    case.move(case.other, case.next)
    assert _undo(case.me.get(url).text) is None


def test_undo_does_not_offer_a_stage_it_did_not_come_from(case):
    url = case.move(case.me, case.next).headers["location"]
    assert _undo(case.me.get(url.replace(f"prev={case.first}", f"prev={case.third}")).text) is None
    assert nloc(case.move(case.me, case.third, undo="1", seen=case.next)) == f"{case.url}?notice=stage_moved" and case.stage() == case.next
