"""test_schedule_extract.py —— 双语日程抽取规则层（nanqi/schedule_extract.py）。

不联网、不起模型：模型只负责逐字搬运语块与语义分类，date/time/reminder/title
全部由规则从原文确定性地算出——这里逐条钉死这些规则，含用户实测暴露的
「下周五下午三点开班会，提前十分钟提醒我」案例。
"""

from datetime import date

from nanqi.schedule_extract import (
    SCHEMA,
    _cn_number,
    _reminder_value,
    day_value,
    messages,
    resolve,
)

MONDAY = date(2026, 12, 7)  # 2026-12-07 周一


def resolve_line(text, raw=None, categories=None):
    return resolve(raw or {}, text, today=MONDAY, categories=categories)


# ------------------------------------------------------------------ 用户原句


def test_user_sentence_extracts_everything():
    r = resolve_line("下周五下午三点开班会，提前十分钟提醒我")
    assert r["date"] == "2026-12-18"  # 周一说的「下周五」
    assert r["time"] == "15:00"
    assert r["reminder"] == 10
    assert r["title"] == "开班会"  # 日期/时刻/提醒短语全部剥干净


# ------------------------------------------------------------------ 日期规则


def test_weekday_offsets():
    assert day_value("本周三", MONDAY) == date(2026, 12, 9)
    assert day_value("下周五", MONDAY) == date(2026, 12, 18)
    assert day_value("下下周三", MONDAY) == date(2026, 12, 23)
    assert day_value("周五", MONDAY) == date(2026, 12, 11)  # 裸周X = 本周


def test_repeating_and_past_weekday_are_not_dates():
    # 「每周三」是重复表达、「上周三」在过去——都不该被当成日期吃掉
    r = resolve_line("每周三下午三点组会")
    assert r["date"] is None and r["time"] == "15:00"
    assert resolve_line("上周三开过会")["date"] is None


def test_absolute_and_english_dates():
    assert resolve_line("2026-12-25 聚餐")["date"] == "2026-12-25"
    assert day_value("2026年12月25日", MONDAY) == date(2026, 12, 25)
    assert day_value("next friday", MONDAY) == date(2026, 12, 18)


# ------------------------------------------------------------------ 提醒档位


def test_reminder_values():
    assert _reminder_value("提前十分钟提醒我") == 10
    assert _reminder_value("提前半小时出门") == 30
    assert _reminder_value("提前一刻钟跑操") == 15
    assert _reminder_value("提前两小时到高铁站") == 60  # 120 → 最近档 60
    assert _reminder_value("提前两天缴学费") == 1440  # 2880 → 1440
    assert _reminder_value("提前45分钟集合") == 30  # 与 30/60 等距，取小
    assert _reminder_value("准时提醒抢票") == 0
    assert _reminder_value("到时提醒我开会") == 0
    assert _reminder_value("这条不提醒") == -1
    assert _reminder_value("明天交作业") is None


def test_cn_number():
    assert _cn_number("十") == 10
    assert _cn_number("十二") == 12
    assert _cn_number("二十三") == 23
    assert _cn_number("一百") == 100
    assert _cn_number("两") == 2
    assert _cn_number("半") == 0.5
    assert _cn_number("45") == 45


# ------------------------------------------------------------------ 时刻与标题


def test_clock_conversions():
    assert resolve_line("晚上7点半自习")["time"] == "19:30"
    assert resolve_line("明天下午两点在三教开会")["time"] == "14:00"


def test_meeting_title_rewrites_place():
    r = resolve_line("明天下午两点在三教开会")
    assert r["title"] == "三教 · 会议"


def test_english_sentence():
    r = resolve_line("meeting with advisor tomorrow at 2pm")
    assert r["date"] == "2026-12-08"
    assert r["time"] == "14:00"
    assert r["timeQuestion"] == "What time does it start?"


def test_zone_warning():
    assert resolve_line("北京时间明早8点跑步")["zoneWarning"] != ""
    assert resolve_line("明早8点跑步")["zoneWarning"] == ""


# ------------------------------------------------------------------ 语义字段收敛


def test_semantic_fields_are_validated():
    raw = {"kind": "meeting", "priority": "urgent",
           "tags": ["#考试", "#复习", "#考试", "x" * 15, "extra"],
           "category": "nope"}
    r = resolve_line("明天交作业", raw=raw, categories=["work", "study"])
    assert r["kind"] is None and r["priority"] is None  # 枚举外的值一律丢弃
    # 先截前 4 个再去重：「#考试」重复、「extra」排在截断窗外
    assert r["tags"] == ["考试", "复习", "x" * 10]
    assert r["category"] is None  # 不在候选里一律丢弃
    assert resolve_line("明天交作业", raw=raw)["category"] == "nope"  # 未提供候选则放行


def test_messages_hint_includes_candidates():
    system = messages("x", ["work"])[0]["content"]
    assert '"work"' in system and "category must be" in system
    assert "category must be" not in messages("x")[0]["content"]


def test_schema_requires_all_fields():
    assert set(SCHEMA["required"]) == {
        "event", "place", "date_text", "time_text",
        "kind", "priority", "tags", "category", "reminder",
    }
