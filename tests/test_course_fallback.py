"""test_course_fallback.py —— 导入兜底链：双路抽取、粘贴文本、ICS、考试兜底。

course_fallback 是 course_jw / course_import 都认不出时的最后一层：
表格通路按 colspan/rowspan 重建网格，几何通路按屏幕坐标还原课表；
courses_from_text / parse_ics 支持不开浏览器直接导入。
"""


from __future__ import annotations

from datetime import date

from nanqi.course_fallback import (
    courses_from_payload,
    courses_from_text,
    exams_from_payload,
    parse_course_text,
    parse_ics,
    periods_for_time,
)
from nanqi.course_import import SECTION_TIMES


def cell(text, colspan=1, rowspan=1):
    return {"text": text, "colspan": colspan, "rowspan": rowspan, "head": False}


def week_header_table():
    """7 天 × 2 节的合成课表：表头认星期列，行首认节次。"""
    days = ["", "周一", "周二", "周三", "周四", "周五", "周六", "周日"]
    rows = [[cell(t) for t in days]]
    for label, first, second in (
        ("第1-2节", "线性代数\n张三\n1-10周\n5101", "高等数学\n李四\n1-16周(双)\n5204"),
        ("第3-4节", "大学英语\n王五\n2-9周\n5301", "数据结构\n赵六\n1-18周\n5402"),
    ):
        rows.append([cell(label), cell(first), cell(second), cell(""), cell(""), cell(""), cell(""), cell("")])
    return {"rows": rows}


def test_courses_from_payload_table_path():
    courses = courses_from_payload({"tables": [week_header_table()], "blocks": [], "text": ""})
    names = {c["name"] for c in courses}
    assert names == {"线性代数", "高等数学", "大学英语", "数据结构"}
    algebra = next(c for c in courses if c["name"] == "线性代数")
    assert algebra["weekday"] == 1
    assert algebra["start_section"] == 1 and algebra["end_section"] == 2
    assert algebra["weeks"] == list(range(1, 11))
    assert algebra["location"] == "5101"
    assert algebra["teacher"] == "张三"
    assert algebra["weeks_text"] == "1-10"
    math = next(c for c in courses if c["name"] == "高等数学")
    assert math["weekday"] == 2
    assert math["weeks"] == [w for w in range(1, 17) if w % 2 == 0]
    assert math["weeks_text"] == "2-16双"


def test_courses_from_payload_geometric_path():
    blocks = [
        {"text": "线性代数\n张三\n1-10周\n5101", "day": 1, "start": 1, "end": 2},
        {"text": "高等数学\n李四\n2-16双\n5204", "day": 3, "start": 3, "end": 4},
    ]
    courses = courses_from_payload({"tables": [], "blocks": blocks, "text": ""})
    assert len(courses) == 2
    assert courses[0]["weekday"] == 1 and courses[1]["weekday"] == 3


def test_courses_from_payload_prefers_richer_path():
    payload = {"tables": [week_header_table()], "blocks": [{"text": "线性代数\n张三\n1-10周\n5101", "day": 1, "start": 1, "end": 2}]}
    courses = courses_from_payload(payload)
    assert len(courses) == 4


def test_parse_course_text_extracts_fields():
    course = parse_course_text("基础体育\n李少松\n2-5,7-18\n5107")
    assert course["name"] == "基础体育"
    assert course["teacher"] == "李少松"
    assert course["location"] == "5107"
    assert course["weeks"] == [2, 3, 4, 5] + list(range(7, 19))
    assert course["start_time"] == SECTION_TIMES[1][0]


def test_parse_course_text_without_weeks_defaults_empty():
    course = parse_course_text("哲学导论\n周三 第6-7节")
    assert course["name"] == "哲学导论"
    assert course["weekday"] == 3
    assert course["weeks"] == []
    assert course["first_week"] is None


def test_courses_from_text_multiline_cells():
    text = "线性代数\n张三\n1-10周\n5101\n\n高等数学\n李四\n2-16双\n5204"
    courses = courses_from_text(text)
    assert {c["name"] for c in courses} == {"线性代数", "高等数学"}
    assert courses[0]["location"] == "5101"


def test_courses_from_text_tab_separated():
    text = "线性代数\t周一\t第1-2节\t1-10周\t5101\t张三"
    courses = courses_from_text(text)
    assert len(courses) == 1
    course = courses[0]
    assert "线性代数" in course["name"]
    assert course["weekday"] == 1
    assert course["weeks"] == list(range(1, 11))


def test_courses_from_text_ignores_plain_sentences():
    assert courses_from_text("今天记得去图书馆还书") == []


# ---------------------------------------------------------------- 考试兜底


def test_exams_from_payload_table_path():
    rows = [
        [cell("科目"), cell("考试时间"), cell("考场"), cell("座位")],
        [cell("力学A"), cell("2026-01-05 14:00-16:00"), cell("5107"), cell("32")],
    ]
    exams = exams_from_payload({"tables": [{"rows": rows}], "text": ""})
    assert len(exams) == 1
    exam = exams[0]
    assert exam["name"] == "力学A"
    assert exam["date"] == "2026-01-05"
    assert exam["time"] == "14:00" and exam["end_time"] == "16:00"
    assert exam["location"] == "5107" and exam["seat"] == "32"


def test_exams_from_payload_text_path_with_yearless_dates():
    text = "力学A 1月5日 下午2:00-4:00\n线性代数 1月8日 上午9:00"
    exams = exams_from_payload({"tables": [], "text": text})
    assert len(exams) == 2
    year = date.today().year
    assert exams[0]["date"] == f"{year}-01-05"
    assert exams[0]["time"] == "14:00" and exams[0]["end_time"] == "16:00"
    assert exams[1]["time"] == "09:00"


# ---------------------------------------------------------------- ICS


ICS_SAMPLE = "\n".join(
    [
        "BEGIN:VCALENDAR",
        "BEGIN:VEVENT",
        "SUMMARY:线性代数",
        "LOCATION:5101",
        "DTSTART:20260302T080000",
        "DTEND:20260302T093500",
        "RRULE:FREQ=WEEKLY;BYDAY=MO;UNTIL=20260614T000000Z",
        "END:VEVENT",
        "BEGIN:VEVENT",
        "SUMMARY:力学A考试",
        "LOCATION:5107",
        "DTSTART:20260620T140000",
        "DTEND:20260620T160000",
        "END:VEVENT",
        "END:VCALENDAR",
    ]
)


def test_parse_ics_weekly_event_becomes_course():
    courses, exams = parse_ics(ICS_SAMPLE)
    assert len(courses) == 1
    course = courses[0]
    assert course["name"] == "线性代数"
    assert course["weekday"] == 1
    assert course["start_section"] == 1 and course["end_section"] == 2
    assert course["location"] == "5101"
    # UNTIL 2026-06-14 与 DTSTART 2026-03-02 相差 15 周
    assert course["weeks"] == list(range(1, 16))
    assert course["weeks_text"] == "1-15"
    # 每周重复的事件不该混进考试；考试里只有那个单次事件
    assert [e["name"] for e in exams] == ["力学A考试"]


def test_parse_ics_single_event_becomes_exam():
    courses, exams = parse_ics(ICS_SAMPLE)
    assert len(exams) == 1
    exam = exams[0]
    assert exam["name"] == "力学A考试"
    assert exam["date"] == "2026-06-20"
    assert exam["time"] == "14:00" and exam["end_time"] == "16:00"
    assert exam["location"] == "5107"


def test_periods_for_time_maps_clock_to_sections():
    import datetime as dt

    assert periods_for_time(dt.time(8, 0), dt.time(9, 35)) == (1, 2)
    assert periods_for_time(dt.time(14, 0), dt.time(15, 35)) == (6, 7)
    # 夜里 23 点不在任何节次里：夹到最近的节次边界（起点 1）
    assert periods_for_time(dt.time(23, 0), dt.time(23, 45))[0] >= 1
