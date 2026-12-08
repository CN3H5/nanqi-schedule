"""test_ics.py —— 日历互通（nanqi/ics.py）的导出/解析/往返测试。

不碰 Qt、不弹对话框：只测纯函数层。
  * export_ics —— 每条任务一个 VEVENT、CRLF 行尾、超长行按 RFC 5545 折行；
  * parse_events —— 别家应用导出的文件（TZID/LOCATION/VALARM/RRULE）都能读懂，
    表达不了的字段按「只丢精度不丢事件」降级；
  * 往返一致性 —— 本应用导出的文件再导入回来，日程字段必须逐项相等。
"""

from __future__ import annotations

from datetime import datetime, timezone

from nanqi.ics import build_tasks, export_ics, parse_events

CATS = [{"id": "work", "name": "工作"}, {"id": "life", "name": "生活"}]
WORK_IDS = ["work", "life"]

RICH_TASK = {
    "id": "t-1",
    "title": "组会汇报：期中, 数据; 进展",
    "date": "2026-12-10",
    "time": "15:00",
    "duration": 90,
    "reminder": 10,
    "category": "work",
    "priority": "high",
    "notes": "东区教学楼\n带上笔记与投影",
    "done": False,
    "kind": "review",
    "tags": ["期末", "project"],
}


def roundtrip(tasks):
    text = export_ics(tasks)
    events = parse_events(text, categories=CATS)
    return events, build_tasks(events, WORK_IDS)


# ------------------------------------------------------------------ 往返一致性


def test_roundtrip_preserves_all_fields():
    events, created = roundtrip([RICH_TASK])
    assert len(events) == len(created) == 1
    task = created[0]
    assert task["title"] == "组会汇报：期中, 数据; 进展"
    assert task["date"] == "2026-12-10" and task["time"] == "15:00"
    assert task["duration"] == 90
    assert task["reminder"] == 10
    assert task["priority"] == "high"
    assert task["kind"] == "review"
    assert task["tags"] == ["期末", "project"]
    assert task["category"] == "work"
    assert task["notes"] == "东区教学楼\n带上笔记与投影"
    assert task["done"] is False
    # 导入的是新事项：新 id、不继承原 id
    assert task["id"] != "t-1"


def test_roundtrip_done_and_reminder_variants():
    base = {k: v for k, v in RICH_TASK.items() if k not in ("reminder", "priority", "done", "kind", "tags")}
    cases = [
        ({**base, "done": True, "reminder": 0}, {"done": True, "reminder": 0}),
        ({**base, "reminder": -1, "priority": "normal"}, {"reminder": -1, "priority": "normal"}),
        ({**base, "reminder": 1440, "priority": "low"}, {"reminder": 1440, "priority": "low"}),
    ]
    for task, expected in cases:
        events, created = roundtrip([task])
        imported = created[0]
        for key, value in expected.items():
            assert imported[key] == value, f"{key} 往返不一致"
    # 不提醒的任务导出后不应有 VALARM
    text = export_ics([{**base, "reminder": -1}])
    assert "VALARM" not in text


def test_roundtrip_uses_standard_fields_for_interop():
    """导出的文件里必须是别的应用也认识的标准写法（VALARM/PRIORITY）。"""
    text = export_ics([RICH_TASK])
    assert text.startswith("BEGIN:VCALENDAR")
    assert text.endswith("END:VCALENDAR\r\n")
    assert "TRIGGER:-PT10M" in text
    assert "PRIORITY:1" in text
    assert "STATUS:CONFIRMED" in text
    assert "CATEGORIES:work" in text
    assert "X-NANQI-KIND:review" in text


# ------------------------------------------------------------------ 导出细节


def test_export_folds_long_lines_and_keeps_crlf():
    long_title = "很长的标题" * 30  # 180 字节，必然超 75
    text = export_ics([{**RICH_TASK, "title": long_title}])
    for line in text.split("\r\n"):
        assert len(line.encode("utf-8")) <= 75 or line == ""
    # 折行以空格开头，解析（unfolding）后标题逐字还原
    events = parse_events(text)
    assert events[0]["title"] == long_title


def test_export_skips_invalid_task_but_keeps_others():
    good = dict(RICH_TASK, id="ok")
    bad = {**RICH_TASK, "id": "bad", "date": "not-a-date"}
    text = export_ics([bad, good])
    assert text.count("BEGIN:VEVENT") == 1
    assert "UID:ok@nanqi-schedule" in text


# ------------------------------------------------------------------ 外部文件解析


def test_parse_external_google_style_event():
    text = "\r\n".join([
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Google Inc//Google Calendar 70.9054//EN",
        "BEGIN:VEVENT",
        "DTSTART;TZID=Asia/Shanghai:20261210T090000",
        "DTEND;TZID=Asia/Shanghai:20261210T103000",
        "RRULE:FREQ=WEEKLY;BYDAY=TH;UNTIL=20270101T000000Z",
        "DTSTAMP:20261201T000000Z",
        "UID:abc@google.com",
        "DESCRIPTION:带教材和笔记本",
        "LOCATION:三教 301",
        "STATUS:CONFIRMED",
        "SUMMARY:线性代数讨论班",
        "BEGIN:VALARM",
        "ACTION:DISPLAY",
        "DESCRIPTION:This is an event reminder",
        "TRIGGER:-PT30M",
        "END:VALARM",
        "END:VEVENT",
        "END:VCALENDAR",
    ]) + "\r\n"
    events = parse_events(text, categories=CATS)
    assert len(events) == 1
    event = events[0]
    assert event["title"] == "线性代数讨论班"
    assert event["date"] == "2026-12-10" and event["time"] == "09:00"
    assert event["duration"] == 90
    assert event["reminder"] == 30
    assert event["notes"] == "地点：三教 301\n带教材和笔记本"
    assert event["repeat"] == {"frequency": "weekly", "until": "2027-01-01"}


def test_parse_rrule_variants():
    def single(rrule):
        text = (
            "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\n"
            "DTSTART:20261210T090000\r\nSUMMARY:重复\r\n"
            + rrule + "\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        return parse_events(text)[0]

    assert single("RRULE:FREQ=DAILY;UNTIL=20261220")["repeat"] == {
        "frequency": "daily", "until": "2026-12-20"}
    assert single("RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;UNTIL=20261218")["repeat"] == {
        "frequency": "weekdays", "until": "2026-12-18"}
    assert single("RRULE:FREQ=DAILY;COUNT=5")["repeat"] == {
        "frequency": "daily", "until": "2026-12-14"}  # 起点 + 4 天，共 5 次
    no_until = single("RRULE:FREQ=DAILY")
    assert no_until["repeat"]["until"] == "2027-01-09"  # 没写结束就默认 30 天
    # 表达不了的：每月重复、每周多天——退回单次并写一句说明
    monthly = single("RRULE:FREQ=MONTHLY;BYMONTHDAY=1")
    assert "repeat" not in monthly
    assert monthly["notes"].endswith("仅导入第一次发生")
    multi = single("RRULE:FREQ=WEEKLY;BYDAY=MO,WE")
    assert "repeat" not in multi


def test_parse_valarm_snapping_and_skips():
    def reminder_of(trigger):
        text = (
            "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\n"
            "DTSTART:20261210T090000\r\nSUMMARY:提醒\r\n"
            "BEGIN:VALARM\r\nACTION:DISPLAY\r\n" + trigger + "\r\nEND:VALARM\r\n"
            "END:VEVENT\r\nEND:VCALENDAR\r\n"
        )
        return parse_events(text)[0]["reminder"]

    assert reminder_of("TRIGGER:-PT45M") == 30  # 与 30/60 等距，取小档
    assert reminder_of("TRIGGER:-PT90M") == 60
    assert reminder_of("TRIGGER:-PT20M") == 15
    assert reminder_of("TRIGGER:PT0S") == 0
    assert reminder_of("TRIGGER:PT5M") == -1  # 事件之后才提醒：本应用表达不了
    assert reminder_of("TRIGGER:-PT2H") == 60  # 小时单位换算成分钟档


def test_parse_skips_cancelled_and_undated():
    text = "\r\n".join([
        "BEGIN:VCALENDAR",
        "BEGIN:VEVENT",
        "DTSTART:20261210T090000",
        "STATUS:CANCELLED",
        "SUMMARY:已取消",
        "END:VEVENT",
        "BEGIN:VEVENT",
        "SUMMARY:没有开始时间",
        "END:VEVENT",
        "BEGIN:VEVENT",
        "DTSTART:20261211T100000",
        "SUMMARY:正常事件",
        "END:VEVENT",
        "END:VCALENDAR",
    ]) + "\r\n"
    events = parse_events(text)
    assert [event["title"] for event in events] == ["正常事件"]


def test_parse_date_only_event_defaults_to_morning():
    text = (
        "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\n"
        "DTSTART;VALUE=DATE:20261215\r\nDTEND;VALUE=DATE:20261216\r\n"
        "SUMMARY:全天事件\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    event = parse_events(text)[0]
    assert event["date"] == "2026-12-15"
    assert event["time"] == "09:00"  # 本应用没有全天任务，落到上午 9 点
    assert event["duration"] == 60


def test_parse_categories_and_tags():
    text = (
        "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\n"
        "DTSTART:20261210T090000\r\n"
        "CATEGORIES:生活,散步,长词超出十二个字的限制不算标签了\r\n"
        "SUMMARY:分类与标签\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    event = parse_events(text, categories=CATS)[0]
    assert event["category"] == "life"  # 按名称「生活」匹配到分类
    assert event["tags"] == ["散步"]  # 对不上的短词归标签，长词丢弃


# ------------------------------------------------------------------ build_tasks


def test_build_tasks_expands_weekly_series():
    text = (
        "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\n"
        "DTSTART:20261210T090000\r\n"
        "RRULE:FREQ=WEEKLY;UNTIL=20261231\r\n"
        "SUMMARY:每周组会\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    created = build_tasks(parse_events(text), WORK_IDS)
    assert [task["date"] for task in created] == [
        "2026-12-10", "2026-12-17", "2026-12-24", "2026-12-31"]
    assert len({task["seriesId"] for task in created}) == 1
    assert [task["seriesIndex"] for task in created] == [0, 1, 2, 3]
    assert created[0]["title"] == "每周组会"


def test_build_tasks_falls_back_to_first_category():
    text = (
        "BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\n"
        "DTSTART:20261210T090000\r\nSUMMARY:外来事件\r\n"
        "END:VEVENT\r\nEND:VCALENDAR\r\n"
    )
    created = build_tasks(parse_events(text), WORK_IDS)
    assert created[0]["category"] == "work"
    # 没有分类可用时退回默认三分类
    created = build_tasks(parse_events(text), [])
    assert created[0]["category"] == "life"


def test_export_stamp_is_utc():
    text = export_ics([RICH_TASK], now=datetime(2026, 12, 7, 12, 0, 0, tzinfo=timezone.utc))
    assert "DTSTAMP:20261207T120000Z" in text
