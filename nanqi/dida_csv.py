r"""dida_csv.py —— 与滴答清单（TickTick）互通：CSV 导出与导入。

【为什么别名表这么宽】滴答清单没有公开稳定的 CSV 列名：中文版导出用中文
表头（清单/标题/日期…），国际版用英文（listName/title/startDate…），不同
版本还改过字段名。这里不赌任何一份具体模板，而是把两边的常见叫法都认下来，
认不出的列直接忽略——宁可少带一个字段，也不要整份文件被一个新列名卡死。

【映射约定】
  * 优先级：滴答 5=高 3=中 1=低 0=无 → 本应用 high / normal / low；
  * 日期：滴答导出常见 `YYYY-MM-DD HH:MM`（也兼容 / 分隔与 ISO T）；
  * 重复规则列不导入（本应用的任务是展开后的独立事项，把重复规则塞回来
    反而会产生双份日程），每行按单次导入；
  * 提醒时间列是绝对时刻，减去开始时刻换算成提前量再吸附到档位；
  * 无标题或无日期的行跳过（计数后写进确认框），不让一行坏数据中断导入。
"""

from __future__ import annotations

import csv
import io
import re

from .core.tasks import ALLOWED_REMINDERS

__all__ = ["export_csv", "parse_rows"]

# 列名别名（全部按小写比较；中文列名原样）。找不到的一律忽略。
_ALIASES = {
    "title": ("title", "标题", "主题", "任务名称", "taskname"),
    "listName": ("listname", "清单", "清单名称", "项目名称"),
    "content": ("content", "内容", "备注", "描述", "notes"),
    "startDate": ("startdate", "开始日期", "日期", "date", "taskdate", "任务日期"),
    "dueDate": ("duedate", "截止日期"),
    "isAllDay": ("isallday", "全天", "是否全天"),
    "priority": ("priority", "优先级"),
    "tags": ("tags", "标签"),
    "status": ("status", "状态", "是否完成", "completed"),
    "remindTime": ("remindtime", "提醒时间", "提醒"),
}

_WHEN_RE = re.compile(r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?(?:[ T](\d{1,2}):(\d{2}))?")
_PRIORITY_WORDS = {"高": 5, "中": 3, "低": 1, "无": 0, "高优先级": 5, "中优先级": 3, "低优先级": 1, "无优先级": 0}
_DONE_WORDS = {"completed", "2", "true", "1", "是", "已完成", "完成", "yes", "y"}
_TRUTHY = {"true", "1", "yes", "y", "是"}


# ------------------------------------------------------------------ 导出


def export_csv(tasks, categories) -> str:
    """导出成滴答清单可读的 CSV（带 BOM，Excel 打开中文不乱码）。"""
    names = {str(entry.get("id") or ""): str(entry.get("name") or "") for entry in categories if isinstance(entry, dict)}
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(["listName", "title", "content", "startDate", "dueDate", "isAllDay", "priority", "tags", "status"])
    for task in tasks:
        date_text = str(task.get("date") or "")
        time_text = str(task.get("time") or "")
        when = f"{date_text} {time_text}" if re.match(r"^\d{4}-\d{2}-\d{2}$", date_text) and time_text else ""
        priority = {"high": "5", "low": "1"}.get(str(task.get("priority")), "0")
        tags = ",".join(str(tag) for tag in (task.get("tags") or []) if str(tag))
        writer.writerow([
            names.get(str(task.get("category") or ""), ""),
            str(task.get("title") or ""),
            str(task.get("notes") or ""),
            when,
            when,
            "FALSE",
            priority,
            tags,
            "completed" if task.get("done") else "incomplete",
        ])
    return "\ufeff" + buffer.getvalue()


# ------------------------------------------------------------------ 导入


def parse_rows(text: str, *, categories=None) -> tuple[list[dict], int]:
    """解析 CSV 文本 → (任务草稿列表, 跳过的行数)。草稿形状与 ics.parse_events 一致。"""
    reader = csv.reader(io.StringIO(str(text), newline=""))
    rows = [row for row in reader if row]
    if not rows:
        return [], 0
    columns = _map_columns(rows[0])
    if "title" not in columns or ("startDate" not in columns and "dueDate" not in columns):
        return [], 0  # 连标题/日期列都认不出：不是滴答清单的 CSV

    entries = [entry for entry in (categories or []) if isinstance(entry, dict)]
    drafts: list[dict] = []
    skipped = 0
    for row in rows[1:]:
        cells = {key: row[index] if index < len(row) else "" for key, index in columns.items()}
        draft = _row_to_draft(cells, entries)
        if draft is None:
            skipped += 1
        else:
            drafts.append(draft)
    return drafts, skipped


def _map_columns(header: list[str]) -> dict[str, int]:
    columns: dict[str, int] = {}
    for index, cell in enumerate(header):
        name = str(cell).strip().lstrip("\ufeff").lower()
        for key, aliases in _ALIASES.items():
            if name in aliases and key not in columns:
                columns[key] = index
                break
    return columns


def _row_to_draft(cells: dict[str, str], entries: list[dict]) -> dict | None:
    title = (cells.get("title") or "").strip()
    if not title:
        return None
    when_text = (cells.get("startDate") or "").strip() or (cells.get("dueDate") or "").strip()
    match = _WHEN_RE.search(when_text)
    if not match:
        return None  # 没有日期的行导入不了（本应用的任务必须有日期）
    year, month, day, hour, minute = match.groups()
    all_day = (cells.get("isAllDay") or "").strip().lower() in _TRUTHY
    time_text = f"{int(hour):02d}:{minute}" if hour and not all_day else "09:00"

    category = None
    list_name = (cells.get("listName") or "").strip()
    if list_name:
        category = next(
            (
                str(entry["id"])
                for entry in entries
                if str(entry.get("id") or "").lower() == list_name.lower()
                or str(entry.get("name") or "") == list_name
            ),
            None,
        )

    notes = (cells.get("content") or "").strip()[:5000]
    reminder = _reminder_from(cells.get("remindTime") or "", f"{year}-{int(month):02d}-{int(day):02d} {time_text}")

    draft = {
        "title": title[:160],
        "date": f"{year}-{int(month):02d}-{int(day):02d}",
        "time": time_text,
        "duration": 60,
        "reminder": reminder,
        "priority": _priority_from(cells.get("priority") or ""),
        "notes": notes,
        "done": (cells.get("status") or "").strip().lower() in _DONE_WORDS,
    }
    if category:
        draft["category"] = category
    tags = [tag.strip().lstrip("#") for tag in re.split(r"[,，、;；]", cells.get("tags") or "") if tag.strip()]
    if tags:
        draft["tags"] = tags[:10]
    return draft


def _priority_from(value: str) -> str:
    text = str(value or "").strip()
    if text in _PRIORITY_WORDS:
        level = _PRIORITY_WORDS[text]
    else:
        try:
            level = int(text)
        except ValueError:
            return "normal"
    if level == 5:
        return "high"
    if level == 1:
        return "low"
    return "normal"  # 3（中）与 0（无）都落回普通


def _reminder_from(value: str, start: str) -> int:
    """提醒时刻 − 开始时刻 = 提前量，吸附到允许档位；没有或晚于开始 → 不提醒。"""
    when = _WHEN_RE.search(str(value or ""))
    anchor = _WHEN_RE.search(start)
    if not when or not anchor:
        return -1
    a_year, a_month, a_day, a_hour, a_minute = (int(g or 0) for g in anchor.groups())
    w_year, w_month, w_day, w_hour, w_minute = (int(g or 0) for g in when.groups())
    if (w_year, w_month, w_day) != (a_year, a_month, a_day):
        return -1  # 跨天的提醒没有意义
    offset = (a_hour * 60 + a_minute) - (w_hour * 60 + w_minute)
    if offset <= 0:
        return -1
    return min(ALLOWED_REMINDERS[1:], key=lambda level: (abs(level - offset), level))
