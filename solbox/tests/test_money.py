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


@pytest.mark.parametrize("text, plain", [
    ("1억 2천만 원", "1.2억 원"), ("7천만 원", "7000만 원"), ("1,234억 5천만 원", "1234.5억 원"), ("3억 4,567만 원", "3.4567억 원"), ("1억2천만원", "1.2억원"), ("2억 5천 정도", "2.5억 정도"),
    ("1조 2천억 원", "1.2조 원"), ("2백만 원", "200만 원"), ("1천 2백만 원", "1200만 원"), ("3만 5천 원", "35000 원"), ("7천 원", "7000 원"), ("10억 원", "10억 원"),
    # 이미 숫자 하나인 것과 금액이 아닌 것은 그대로
    ("1.2억", "1.2억"), ("3,500만 원", "3,500만 원"), ("350,000,000원", "350,000,000원"), ("12,000만 원", "12,000만 원"), ("2027년 3월 2일 10:00", "2027년 3월 2일 10:00"), ("차 120대, 3곳", "차 120대, 3곳"),
    ("", ""), ("만 원", "만 원"), ("억 소리", "억 소리"),
    ("설치비 1억 2천만 원~1억 5천만 원", "설치비 1.2억 원~1.5억 원"), ("첫 줄 3\n2천만 원", "첫 줄 3\n2000만 원"),
])
def test_a_spoken_amount_becomes_one_number(text, plain):
    """숫자 검사는 "1억 2천만 원" 과 "1.2억" 을 같은 값으로 본다. 두 번 바꿔도 같다."""
    assert money.one_number(text) == plain and money.one_number(plain) == plain


def test_every_shown_amount_reads_as_one_number():
    import re

    for value in (1_234_500_000_00, 70_000_000, 120_000_000, 25_000_000, 9_000, 3_456_780_000, 100_000_000, 999_990_000):
        plain = money.one_number(money.format_amount(value))
        assert len(re.findall(r"\d+(?:[.,]\d+)*", plain)) == 1 and money.parse_amount(plain) == money.parse_amount(money.format_amount(value)), plain


@pytest.mark.parametrize("piece", ["1천", "1천 1", "1억1천", "1조 1억 ", "1천2백3십4천", "1,", "1 "])
def test_a_long_repeated_text_is_read_at_once(piece):
    import time

    start = time.perf_counter()
    money.one_number(piece * 4000)
    assert time.perf_counter() - start < 1  # 길이만큼만 걸린다 (보통 0.1초 안)


@pytest.mark.parametrize("space", ["\u00a0", "\u202f", "\u2009"])
def test_spaces_are_read_as_one_kind(space, tmp_path):
    """빈칸의 종류가 달라도 금액은 같은 수로 읽고, 고객 글과 근거 글 어느 쪽에 있어도 서로 맞는다."""
    from app.proposals import unverified_numbers
    spoken = f"1억{space}2천만{space}원"
    assert money.one_number(spoken) == "1.2억 원"
    (tmp_path / "customers").mkdir()
    source = tmp_path / "customers" / "1.md"
    for said, kept in ((spoken, "1억 2천만 원"), ("1억 2천만 원", spoken), (spoken, spoken)):
        source.write_text(f"장비 가격은 {kept}이에요", encoding="utf-8")
        assert unverified_numbers([f"사업비 {said}"], tmp_path, ["customers/1.md"]) == []
    source.write_text(f"장비 가격은 1억{space}3천만{space}원이에요", encoding="utf-8")
    assert unverified_numbers([f"사업비 {spoken}"], tmp_path, ["customers/1.md"]) == ["1.2"]
