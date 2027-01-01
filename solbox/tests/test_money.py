"""영업기회 예상 금액: 한국식 단위 읽기와 표시 (app/money.py)."""
import pytest

from app import money


@pytest.mark.parametrize("text, value", [
    ("3.5억", 350_000_000),
    ("3억 5천만", 350_000_000),
    ("3억5천만원", 350_000_000),
    ("5천만", 50_000_000),
    ("5,000만 원", 50_000_000),
    ("350,000,000", 350_000_000),
    ("12억", 1_200_000_000),
    ("9000", 9000),
    ("9,000원", 9000),
    ("1.23억", 123_000_000),
])
def test_parse_amount_reads_korean_units(text, value):
    assert money.parse_amount(text) == value


@pytest.mark.parametrize("text", ["", "   ", None])
def test_parse_amount_blank_is_none(text):
    assert money.parse_amount(text) is None


@pytest.mark.parametrize("text", ["0", "-3억", "삼억", "3.5.1억", "억", "1.5", "3억 abc", "0억"])
def test_parse_amount_rejects_unreadable(text):
    with pytest.raises(ValueError) as e:
        money.parse_amount(text)
    assert str(e.value) == money.AMOUNT_HELP == "금액은 3.5억, 5천만, 350000000 처럼 적어 주세요."


@pytest.mark.parametrize("value, text", [
    (1_200_000_000, "12억 원"),
    (350_000_000, "3억 5천만 원"),
    (123_450_000_000, "1,234억 5천만 원"),
    (325_000_000, "3억 2,500만 원"),
    (100_000_000, "1억 원"),
    (100_010_000, "1억 1만 원"),
    (70_000_000, "7천만 원"),
    (25_000_000, "2,500만 원"),
    (500_000, "50만 원"),
    (12_340_000_000_000, "123,400억 원"),
    (9000, "9,000원"),
    (0, "0원"),
])
def test_format_amount_reads_back_to_the_same_value(value, text):
    assert money.format_amount(value) == text
    assert value == 0 or money.parse_amount(text) == value


@pytest.mark.parametrize("value, text", [
    (123_456_789, "1억 2,346만 원"),  # 1만 원 밑은 반올림
    (12_345_678, "1,235만 원"),
    (99_996_000, "1억 원"),
    (199_999_999, "2억 원"),
    (-30_000_000, "-30,000,000원"),
    (None, ""),
])
def test_format_amount_rounds_below_ten_thousand(value, text):
    assert money.format_amount(value) == text


def test_every_ten_thousand_reads_back():
    """화면에서 본 금액을 그대로 옮겨 적어도 값이 달라지지 않는다."""
    for man in [*range(1, 12_001, 7), *range(99_990, 120_010, 1003), 12_345_678, 99_999_999]:
        assert money.parse_amount(money.format_amount(man * 10_000)) == man * 10_000


def test_chart_amount_is_short():
    assert [money.chart_amount(v) for v in (1_234_500_000, 300_000_000, 70_000_000, None)] == ["12.35억", "3억", "7천만 원", ""]


@pytest.mark.parametrize("value, text", [
    (1_200_000_000, "12억"),
    (350_000_000, "3.5억"),
    (123_456_789, "123,456,789"),
    (50_000_000, "5,000만"),
    (12_345_678, "12,345,678"),
    (9000, "9,000"),
    (None, ""),
])
def test_edit_text_round_trips(value, text):
    assert money.edit_text(value) == text
    assert money.parse_amount(text) == value


@pytest.mark.parametrize("typed, shown", [("3.5억", "3억 5천만 원"), ("350000000", "3억 5천만 원"), ("", ""), (None, ""), ("세 배", "세 배")])
def test_a_typed_amount_is_shown_the_same_way_outside_its_box(typed, shown):
    """접힌 줄과 글로 보이는 값도 같은 글이고, 읽을 수 없는 글은 적은 그대로 보인다."""
    assert money.shown_text(typed) == shown
