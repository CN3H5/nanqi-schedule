"""test_course_weeks.py —— 周次解析与压缩（course_weeks，借鉴 myustc_desktop）。

覆盖：带装饰的写法（第…周、全角括号）、单双周、多段、越界夹取、
压缩回最短写法、与 course_jw.expand_weeks 的并集行为。
"""

from __future__ import annotations

from nanqi.course_jw import expand_weeks
from nanqi.course_weeks import MAX_WEEK, DEFAULT_WEEKS, parse_weeks, weeks_to_spec


def test_parse_simple_and_decorated():
    assert parse_weeks("1-16") == list(range(1, 17))
    assert parse_weeks("3") == [3]
    assert parse_weeks("1-8,10-16") == list(range(1, 9)) + list(range(10, 17))
    assert parse_weeks("2-5,7-18") == [2, 3, 4, 5] + list(range(7, 19))


def test_parse_parity():
    assert parse_weeks("1-15单") == [w for w in range(1, 16) if w % 2 == 1]
    assert parse_weeks("第2-16周(双)") == [w for w in range(2, 17) if w % 2 == 0]
    assert parse_weeks("第2-16周（双）") == parse_weeks("第2-16周(双)")
    assert parse_weeks("第3-5周") == [3, 4, 5]


def test_parse_empty_and_unknown():
    assert parse_weeks("") == []
    assert parse_weeks(None) == []
    assert parse_weeks("这学期每周都上") == []
    assert parse_weeks("", default=DEFAULT_WEEKS) == DEFAULT_WEEKS


def test_parse_clamps_to_max_week():
    assert parse_weeks("50-60") == []
    assert parse_weeks("39-45") == [39, 40]
    assert MAX_WEEK == 40


def test_weeks_to_spec_compression():
    assert weeks_to_spec(list(range(1, 16, 2))) == "1-15单"
    assert weeks_to_spec(list(range(2, 17, 2))) == "2-16双"
    assert weeks_to_spec([2, 3, 4, 5] + list(range(7, 19))) == "2-5,7-18"
    assert weeks_to_spec([3]) == "3"
    assert weeks_to_spec([]) == ""


def test_weeks_to_spec_round_trip():
    spec = weeks_to_spec(parse_weeks("1-8,10-16"))
    assert spec == "1-8,10-16"
    assert parse_weeks(spec) == parse_weeks("1-8,10-16")


def test_expand_weeks_uses_new_parser_first():
    weeks, source = expand_weeks("第2-16周(双)")
    assert weeks == [w for w in range(2, 17) if w % 2 == 0]
    assert source == "第2-16周(双)"


def test_expand_weeks_legacy_fallback():
    # 长破折号只有旧解析认得（新解析的区间分隔符是 - ~ ～）
    assert expand_weeks("1—16")[0] == list(range(1, 17))
    assert expand_weeks("2-5,7-18")[0] == [2, 3, 4, 5] + list(range(7, 19))


def test_expand_weeks_unknown_returns_empty():
    assert expand_weeks("") == ([], "")
    assert expand_weeks("没有写周次") == ([], "没有写周次")
