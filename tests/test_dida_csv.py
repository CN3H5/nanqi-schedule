"""test_dida_csv.py —— 滴答清单 CSV 互通（nanqi/dida_csv.py）的导出/导入测试。

只测纯函数层，不碰 Qt：
  * export_csv —— BOM + 英文表头 + CRLF，Excel 与滴答清单都能直接读；
  * parse_rows —— 中英表头都认（别名表）、认不出的列忽略、坏行跳过计数；
  * 提醒换算 —— 绝对提醒时刻 − 开始时刻 = 提前量，吸附到允许档位。
CSV 模板没有时长/提醒列，这两项走 ICS 互通（有 VALARM），CSV 往返允许丢失。
"""

from __future__ import annotations

from nanqi.dida_csv import export_csv, parse_rows
from nanqi.ics import build_tasks

CATS = [{"id": "work", "name": "工作"}, {"id": "life", "name": "生活"}]
WORK_IDS = ["work", "life"]

TASKS = [
    {
        "id": "t-1",
        "title": "组会汇报, 含逗号",
        "date": "2026-12-10",
        "time": "15:00",
        "duration": 90,
        "reminder": 10,
        "category": "work",
        "priority": "high",
        "notes": "东区教学楼\n带上笔记与投影",
        "done": False,
        "tags": ["期末", "project"],
    },
    {
        "id": "t-2",
        "title": "晚上跑步",
        "date": "2026-12-11",
        "time": "20:30",
        "duration": 45,
        "reminder": -1,
        "category": "life",
        "priority": "low",
        "notes": "",
        "done": True,
        "tags": [],
    },
    {
        "id": "t-3",
        "title": "普通事项",
        "date": "2026-12-12",
        "time": "09:00",
        "duration": 30,
        "reminder": 5,
        "category": "life",
        "priority": "normal",
        "notes": "",
        "done": False,
    },
]


# ------------------------------------------------------------------ 导出形状


def test_export_bom_headers_and_crlf():
    text = export_csv(TASKS, CATS)
    assert text.startswith("\ufeff")
    assert text.split("\r\n")[0] == "\ufefflistName,title,content,startDate,dueDate,isAllDay,priority,tags,status"
    # 含逗号的标题被 csv 模块加引号；完成态写出 completed。
    assert '"组会汇报, 含逗号"' in text
    assert "2026-12-10 15:00,2026-12-10 15:00,FALSE,5," in text
    assert ",completed" in text


# ------------------------------------------------------------------ 往返一致性


def test_roundtrip_preserves_core_fields():
    text = export_csv(TASKS, CATS)
    drafts, skipped = parse_rows(text, categories=CATS)
    assert skipped == 0 and len(drafts) == 3
    created = build_tasks(drafts, WORK_IDS)
    first = created[0]
    assert first["title"] == "组会汇报, 含逗号"
    assert first["date"] == "2026-12-10" and first["time"] == "15:00"
    assert first["priority"] == "high"
    assert first["tags"] == ["期末", "project"]
    assert first["category"] == "work"
    assert first["notes"] == "东区教学楼\n带上笔记与投影"
    assert first["done"] is False
    assert first["id"] != "t-1"
    second = created[1]
    assert second["title"] == "晚上跑步"
    assert second["priority"] == "low" and second["done"] is True
    assert second["category"] == "life"
    # CSV 模板没有时长与提醒列：统一 60 分钟、不提醒（保提醒走 ICS 互通）。
    assert all(task["duration"] == 60 for task in created)
    assert all(task["reminder"] == -1 for task in created)


# ------------------------------------------------------------------ 导入：中英表头


def test_import_chinese_headers():
    text = (
        "清单,标题,日期,优先级,标签,备注,提醒时间,状态\n"
        "工作,写周报,2026-12-10 15:00,高,#工作周报,带上数据,2026-12-10 14:45,已完成\n"
        "生活,买菜,2026-12-11 10:00,中,,过年前,2026-12-11 09:50,未完成\n"
    )
    drafts, skipped = parse_rows(text, categories=CATS)
    assert skipped == 0 and len(drafts) == 2
    assert drafts[0]["title"] == "写周报"
    assert drafts[0]["date"] == "2026-12-10" and drafts[0]["time"] == "15:00"
    assert drafts[0]["priority"] == "high"
    assert drafts[0]["tags"] == ["工作周报"]
    assert drafts[0]["notes"] == "带上数据"
    assert drafts[0]["reminder"] == 15  # 14:45 提醒 15:00 开始 → 提前 15 分钟
    assert drafts[0]["done"] is True
    assert drafts[0]["category"] == "work"  # 清单名「工作」按名称匹配
    assert drafts[1]["priority"] == "normal"  # 中 → 普通
    assert drafts[1]["reminder"] == 10


def test_import_english_headers_all_day_and_duedate_fallback():
    text = (
        "listName,title,startDate,dueDate,isAllDay,priority,tags,content,status\n"
        "work,Standup,2026-12-14 09:30,,FALSE,5,work#daily,Daily sync,completed\n"
        ",Gym,,2026-12-15 19:00,TRUE,1,,,\n"
        "life,Review,2026-12-16 14:00,,FALSE,3,,,incomplete\n"
    )
    drafts, skipped = parse_rows(text, categories=CATS)
    assert skipped == 0 and len(drafts) == 3
    assert drafts[0]["priority"] == "high" and drafts[0]["done"] is True
    assert drafts[0]["category"] == "work"  # 清单名直接用英文 id 也能匹配
    assert drafts[0]["notes"] == "Daily sync"
    assert drafts[1]["date"] == "2026-12-15" and drafts[1]["time"] == "09:00"  # 全天 → 09:00
    assert drafts[1]["priority"] == "low"
    assert "category" not in drafts[1]  # listName 空着：入库时由 build_tasks 落到第一分类
    assert drafts[2]["priority"] == "normal"  # 3（中）→ 普通


def test_import_tolerates_bom_and_unknown_columns():
    text = (
        "\ufeff清单名称,任务名称,开始日期,优先级,重复规则,版本号\n"
        "工作,带 BOM 的行,2026-12-10 08:30,低,每天,1.0\n"
    )
    drafts, skipped = parse_rows(text, categories=CATS)
    assert skipped == 0 and len(drafts) == 1
    assert drafts[0]["title"] == "带 BOM 的行"
    assert drafts[0]["priority"] == "low"
    assert drafts[0]["category"] == "work"


def test_unrecognized_or_empty_file_returns_empty():
    assert parse_rows("") == ([], 0)
    assert parse_rows("只有一列\n数据\n") == ([], 0)  # 没有标题列
    assert parse_rows("标题\n没有日期列\n") == ([], 0)  # 有标题没日期列


# ------------------------------------------------------------------ 坏行与提醒换算


def test_import_skips_rows_without_title_or_date():
    text = (
        "标题,日期\n"
        ",2026-12-10 09:00\n"  # 没标题
        "有标题没日期,\n"
        "日期不是数字,下周三\n"
        "正常事项,2026-12-11 08:00\n"
    )
    drafts, skipped = parse_rows(text)
    assert [draft["title"] for draft in drafts] == ["正常事项"]
    assert skipped == 3


def test_reminder_offset_snapping():
    text = (
        "标题,日期,提醒时间\n"
        "提前45分钟,2026-12-10 15:00,2026-12-10 14:15\n"  # 45 → 30/60 平局取小
        "提前90分钟,2026-12-10 15:00,2026-12-10 13:30\n"  # 90 → 60
        "提前2分钟,2026-12-10 15:00,2026-12-10 14:58\n"  # 2 → 0
        "提醒晚于开始,2026-12-10 15:00,2026-12-10 15:30\n"  # → 不提醒
        "跨天提醒,2026-12-10 15:00,2026-12-09 15:00\n"  # → 不提醒
        "没有提醒,2026-12-10 15:00,\n"  # → 不提醒
    )
    drafts, _ = parse_rows(text)
    assert [draft["reminder"] for draft in drafts] == [30, 60, 0, -1, -1, -1]
