"""시험이 날을 넘겨 돌아도 시험 파일의 "오늘"이 앱의 오늘과 같다 (tests/new_day.py)."""
import importlib.util
import sys
from datetime import date, timedelta

import pytest

from tests import new_day

SOURCE = '''from datetime import date, timedelta
TODAY = date.today()
SOON = TODAY + timedelta(days=3)
FIXED = date(2026, 12, 8)
COUNT = len([])
def late(): return TODAY
'''


def _load(tmp_path, name, source):
    path = tmp_path / f"{name}.py"
    path.write_text(source, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def old(tmp_path):
    """어제 불러온 시험 파일 둘: 하나는 다른 하나의 TODAY 를 가져다 쓴다."""
    a = _load(tmp_path, "sample_day_a", SOURCE)
    yesterday = date.today() - timedelta(days=1)
    a.TODAY, a.SOON = yesterday, yesterday + timedelta(days=3)
    b = _load(tmp_path, "sample_day_b", "from sample_day_a import TODAY\n")
    yield a, b
    del sys.modules["sample_day_a"], sys.modules["sample_day_b"]


def test_values_follow_the_new_day(old):
    a, b = old
    new_day.refresh([a, b])
    assert a.TODAY == b.TODAY == a.late() == date.today() and a.SOON == date.today() + timedelta(days=3)
    assert a.FIXED == date(2026, 12, 8) and a.COUNT == 0


def test_nothing_is_read_again_on_the_same_day(monkeypatch):
    monkeypatch.setattr(new_day, "refresh", lambda modules: pytest.fail("날이 그대로다"))
    monkeypatch.setattr(new_day, "_day", date.today())
    new_day.check()


def test_every_test_file_can_be_read_again(monkeypatch):
    """지금 불러온 시험 파일을 모두 다시 정해도 멈추지 않는다."""
    monkeypatch.setattr(new_day, "_day", date.today() - timedelta(days=1))
    new_day.check()
    assert new_day._day == date.today()
