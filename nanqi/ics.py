r"""ics.py —— 与其它日历应用互通：通用 .ics 导出与事件导入。

【为什么不复用 course_fallback.parse_ics】那是「教务课表」专用通路：把
WEEKLY+BYDAY 事件折叠成课程、其余当考试，字段是节次/周次。通用互通要保留
标题/时间/提醒/优先级/标签等日程字段，两者目标完全不同，各写各的。

【导出形态】每条任务一个 VEVENT。重复计划在保存时就已经展开成独立任务，
所以导出也照实导出成独立事件——无损、且任何日历应用都认识。本应用没有
全天任务（time 必填），导出统一用浮动本地时间（floating，不带时区），
导入方按本地时间理解，不做时区换算就不会把日期挪走。

【往返一致性】reminder/优先级/类型/标签/分类这些「日历标准之外」的字段，
能放进标准属性的就放（VALARM/PRIORITY/CATEGORIES），放不进的用 X-NANQI-*
私有属性（其它应用按规范会忽略），导入时优先读回私有属性。

【导入的克制】另一个应用导出的文件里可能出现本应用表达不了的东西：跨天
事件截到 24 小时、每月/每年重复与每周多天只导入第一次发生、提醒触发在
事件之后的忽略——都只丢精度，不丢事件本身。
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from .core.recurrence import MAX_SERIES, make_series
from .core.tasks import ALLOWED_REMINDERS, KINDS, clean_task

__all__ = ["build_tasks", "export_ics", "parse_events"]

_UTC = timezone.utc
_WEEKDAY_CODES = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
_WEEKDAYS_CODES = {"MO", "TU", "WE", "TH", "FR"}
_DEFAULT_UNTIL_DAYS = 30


# ------------------------------------------------------------------ 文本转义与折行


def escape_text(text: str) -> str:
    """RFC 5545 TEXT 转义：反斜杠、分号、逗号、换行。"""
    return (
        str(text)
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\r", "\\n")
        .replace("\n", "\\n")
    )


def unescape_text(text: str) -> str:
    out = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            nxt = text[index + 1]
            out.append("\n" if nxt in ("n", "N") else nxt)
            index += 2
        else:
            out.append(char)
            index += 1
    return "".join(out)


def _fold(line: str) -> list[str]:
    """超 75 字节的逻辑行折成 continuation 行；不在多字节字符中间切开。"""
    data = line.encode("utf-8")
    if len(data) <= 75:
        return [line]
    parts = []
    offset = 0
    first = True
    while offset < len(data):
        end = min(offset + (75 if first else 74), len(data))
        while end < len(data) and (data[end] & 0xC0) == 0x80:
            end -= 1
        parts.append(data[offset:end].decode("utf-8"))
        offset = end
        first = False
    return [parts[0]] + [" " + part for part in parts[1:]]


def _unfold(text: str) -> list[str]:
    """把折行的 continuation（空格/制表符开头）拼回逻辑行。"""
    lines: list[str] = []
    for raw in str(text).replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw:
            lines.append(raw)
    return lines


def _split_property(line: str) -> tuple[str, str]:
    """按第一个不在引号里的冒号切开「NAME;PARAM=…:value」。"""
    quoted = False
    for index, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        elif char == ":" and not quoted:
            return line[:index], line[index + 1:]
    return line, ""


# ------------------------------------------------------------------ 导出


def export_ics(tasks, *, now: datetime | None = None) -> str:
    """把任务列表导出成 .ics 文本（CRLF 行尾，可直接写盘）。"""
    stamp = (now or datetime.now(_UTC)).astimezone(_UTC).strftime("%Y%m%dT%H%M%SZ")
    logical = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//nanqi-schedule//日程互通//CN",
        "CALSCALE:GREGORIAN",
    ]
    for task in tasks:
        logical.extend(_event_lines(task, stamp))
    logical.append("END:VCALENDAR")
    physical: list[str] = []
    for line in logical:
        physical.extend(_fold(line))
    return "\r\n".join(physical) + "\r\n"


def _event_lines(task: dict, stamp: str) -> list[str]:
    date_text = str(task.get("date") or "")
    time_text = str(task.get("time") or "")
    try:
        start = datetime.strptime(date_text + " " + time_text, "%Y-%m-%d %H:%M")
    except ValueError:
        return []  # 状态里的脏数据跳过即可，别让一条坏任务挡住整个导出
    duration = task.get("duration")
    minutes = duration if isinstance(duration, int) and 15 <= duration <= 1440 else 60
    end = start + timedelta(minutes=minutes)

    lines = [
        "BEGIN:VEVENT",
        "UID:" + str(task.get("id") or "nanqi-schedule") + "@nanqi-schedule",
        "DTSTAMP:" + stamp,
        "DTSTART:" + start.strftime("%Y%m%dT%H%M%S"),
        "DTEND:" + end.strftime("%Y%m%dT%H%M%S"),
        "SUMMARY:" + escape_text(str(task.get("title") or "未命名日程")),
    ]
    notes = str(task.get("notes") or "").strip()
    if notes:
        lines.append("DESCRIPTION:" + escape_text(notes))
    category = str(task.get("category") or "")
    if category:
        lines.append("CATEGORIES:" + escape_text(category))
    tags = [str(tag) for tag in (task.get("tags") or []) if str(tag)]
    if tags:
        lines.append("X-NANQI-TAGS:" + escape_text(",".join(tags)))
    if task.get("kind") in KINDS:
        lines.append("X-NANQI-KIND:" + str(task["kind"]))
    if task.get("priority") == "high":
        lines.append("PRIORITY:1")  # RFC 5545：1 最高，9 最低，缺省视为普通
    elif task.get("priority") == "low":
        lines.append("PRIORITY:9")
    lines.append("STATUS:" + ("COMPLETED" if task.get("done") else "CONFIRMED"))
    reminder = task.get("reminder")
    if isinstance(reminder, int) and reminder >= 0:
        lines.extend([
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            "DESCRIPTION:提醒",
            "TRIGGER:" + ("PT0S" if reminder == 0 else f"-PT{reminder}M"),
            "END:VALARM",
        ])
    lines.append("END:VEVENT")
    return lines


# ------------------------------------------------------------------ 导入：解析


def parse_events(text: str, *, categories=None) -> list[dict]:
    """把 .ics 文本解析成任务草稿列表（字段形状与 clean_task 的输入对齐）。

    `categories` 是 store 里的分类列表（含 id/name），CATEGORIES 里能对上
    id 或名称的归为分类，其余当作标签；其它应用导出的自由度（时区参数、
    跨天、不认识的 RRULE）都按模块 docstring 的克制原则降级。
    """
    events: list[dict] = []
    current: dict | None = None
    in_alarm = False
    for line in _unfold(text):
        left, value = _split_property(line)
        name = left.split(";", 1)[0].strip().upper()
        component = value.strip().upper()
        if name == "BEGIN":
            if component == "VEVENT":
                current = {"props": {}, "triggers": []}
            elif component == "VALARM" and current is not None:
                in_alarm = True
        elif name == "END":
            if component == "VALARM" and in_alarm:
                in_alarm = False
            elif component == "VEVENT" and current is not None:
                event = _event_from_props(current, categories)
                if event:
                    events.append(event)
                current = None
        elif current is not None and name:
            if name == "TRIGGER" and in_alarm:
                current["triggers"].append(value.strip())
            elif not in_alarm:
                params = {}
                for chunk in left.split(";")[1:]:
                    key, _, val = chunk.partition("=")
                    params[key.strip().upper()] = val.strip().strip('"')
                current["props"].setdefault(name, []).append((params, value))
    return events


def _first(props: dict, name: str):
    item = (props.get(name) or [None])[0]
    return item[1] if item is not None else ""


def _event_from_props(current: dict, categories) -> dict | None:
    props = current["props"]
    try:
        start, start_has_time = _parse_dt(_first(props, "DTSTART"))
    except ValueError:
        return None
    if start is None:
        return None
    if _first(props, "STATUS").strip().upper() == "CANCELLED":
        return None  # 已取消的事件没有导入价值

    title = unescape_text(_first(props, "SUMMARY")).strip()[:160] or "未命名日程"

    duration = None
    end_text = _first(props, "DTEND")
    if start_has_time and end_text:
        try:
            end, end_has_time = _parse_dt(end_text)
        except ValueError:
            end = None
        if end is not None and end_has_time:
            minutes = int((end - start).total_seconds() // 60)
            if minutes >= 1:
                duration = max(15, min(minutes, 1440))  # 跨天事件截到 24 小时
    if duration is None:
        duration_text = _first(props, "DURATION")
        if duration_text:
            minutes = _parse_duration(duration_text)
            if minutes:
                duration = max(15, min(minutes, 1440))
    if duration is None:
        duration = 60

    notes = unescape_text(_first(props, "DESCRIPTION")).strip()
    location = unescape_text(_first(props, "LOCATION")).strip()
    if location:
        notes = (f"地点：{location}\n" + notes).strip("\n")

    reminder = -1
    for trigger in current["triggers"]:
        minutes = _trigger_minutes(trigger)
        if minutes is None or minutes > 0:
            continue  # 事件之后才触发的提醒本应用表达不了，看下一个
        reminder = 0 if minutes == 0 else _snap_reminder(-minutes)
        break

    category, tags = _match_categories(props, categories)

    notes = notes[:5000]
    rrule_text = _first(props, "RRULE")
    repeat, note = (1, None)
    if rrule_text:
        repeat, note = _parse_rrule(rrule_text, start)
        if note:
            notes = (notes + "\n" + note).strip("\n")[:5000]

    event = {
        "title": title,
        "date": start.date().isoformat(),
        "time": start.strftime("%H:%M") if start_has_time else "09:00",
        "duration": duration,
        "reminder": reminder,
        "priority": _priority_from_ics(_first(props, "PRIORITY")),
        "notes": notes,
        "done": _first(props, "STATUS").strip().upper() == "COMPLETED",
    }
    if category:
        event["category"] = category
    if tags:
        event["tags"] = tags[:10]
    kind = _first(props, "X-NANQI-KIND").strip().lower()
    if kind in KINDS:
        event["kind"] = kind
    if repeat != 1:
        event["repeat"] = repeat
    return event


def _parse_dt(value: str):
    """YYYYMMDD[THHMM(SS)][Z] → (本地 naive datetime, 是否带时间)。"""
    text = str(value or "").strip()
    zoned = text.upper().endswith("Z")
    if zoned:
        text = text[:-1]
    digits = re.sub(r"[^0-9]", "", text)
    if len(digits) == 8:
        return datetime.strptime(digits, "%Y%m%d"), False
    if len(digits) in (10, 12, 14):
        moment = datetime.strptime(digits.ljust(14, "0"), "%Y%m%d%H%M%S")
        if zoned:
            moment = moment.replace(tzinfo=_UTC).astimezone().replace(tzinfo=None)
        return moment, True
    raise ValueError("无法识别的日期时间：" + str(value))


def _parse_duration(value: str) -> int | None:
    match = re.match(
        r"[+-]?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?",
        str(value or "").strip().upper(),
    )
    if not match:
        return None
    weeks, days, hours, minutes, seconds = (int(g or 0) for g in match.groups())
    total = weeks * 10080 + days * 1440 + hours * 60 + minutes + (1 if seconds else 0)
    return total or None


def _trigger_minutes(value: str) -> int | None:
    """VALARM 的 TRIGGER → 相对事件开始的分钟数（提前为负）。RELATED 参数忽略。"""
    match = re.match(
        r"([+-]?)P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?",
        str(value or "").strip().upper(),
    )
    if not match:
        return None
    sign = -1 if match.group(1) == "-" else 1
    weeks, days, hours, minutes, seconds = (int(g or 0) for g in match.groups()[1:])
    total = weeks * 10080 + days * 1440 + hours * 60 + minutes + (1 if seconds else 0)
    return sign * total if total else 0


def _snap_reminder(minutes: int) -> int:
    """任意分钟数就近吸附到允许的提醒档位（等距取小）；-1 是「不提醒」，不参与吸附。"""
    return min(ALLOWED_REMINDERS[1:], key=lambda value: (abs(value - minutes), value))


def _priority_from_ics(value: str) -> str:
    try:
        priority = int(str(value or "").strip())
    except ValueError:
        return "normal"
    if 1 <= priority <= 4:
        return "high"
    if 6 <= priority <= 9:
        return "low"
    return "normal"


def _match_categories(props: dict, categories):
    """CATEGORIES 里的词：对上分类 id/名称的归分类，其余（≤12 字）当标签。"""
    tokens: list[str] = []
    for _params, value in props.get("CATEGORIES", []):
        tokens.extend(token.strip() for token in unescape_text(value).split(",") if token.strip())
    entries = [entry for entry in (categories or []) if isinstance(entry, dict)]
    category = None
    tags: list[str] = []
    for token in tokens:
        matched = next(
            (
                str(entry["id"])
                for entry in entries
                if str(entry.get("id") or "").lower() == token.lower()
                or str(entry.get("name") or "") == token
            ),
            None,
        )
        if matched and category is None:
            category = matched
        elif token.startswith("#"):
            tags.append(token.lstrip("#"))
        elif not matched and len(token) <= 12 and token not in tags:
            tags.append(token)
    for _params, value in props.get("X-NANQI-TAGS", []):
        for token in unescape_text(value).split(","):
            token = token.strip()
            if token and token not in tags:
                tags.append(token)
    return category, tags


def _parse_rrule(value: str, start: datetime):
    """RRULE → make_series 认的 repeat dict；表达不了就退回单次并给一句说明。"""
    parts = {}
    for chunk in str(value or "").strip().upper().split(";"):
        key, _, val = chunk.partition("=")
        if key and val:
            parts[key] = val
    note = "重复规则无法完整保留，仅导入第一次发生"
    if parts.get("FREQ") not in ("DAILY", "WEEKLY"):
        return 1, note
    if parts.get("INTERVAL") not in (None, "1"):
        return 1, note
    if parts.get("BYDAY"):
        days = {code for code in parts["BYDAY"].split(",") if code in _WEEKDAY_CODES}
        if not days:
            return 1, note
        if len(days) > 1 and days != _WEEKDAYS_CODES:
            return 1, note  # 每周多天（如周一+周四）表达不了

    start_day = start.date()
    frequency = "weekdays" if parts.get("BYDAY") and len(days) == 5 else (
        "weekly" if parts.get("FREQ") == "WEEKLY" else "daily"
    )
    until: str | None = None
    until_text = parts.get("UNTIL")
    if until_text:
        digits = re.sub(r"[^0-9]", "", until_text)[:8]
        try:
            until = datetime.strptime(digits, "%Y%m%d").date().isoformat()
        except ValueError:
            until = None
    if until is None and parts.get("COUNT"):
        try:
            count = max(1, int(parts["COUNT"]))
        except ValueError:
            count = 1
        step = 7 if frequency == "weekly" else 1
        until = (start_day + timedelta(days=(min(count, MAX_SERIES) - 1) * step)).isoformat()
    if until is None:
        until = (start_day + timedelta(days=_DEFAULT_UNTIL_DAYS)).isoformat()
    if until < start_day.isoformat():  # UNTIL 早于开始：退回单次
        return 1, note
    if (datetime.strptime(until, "%Y-%m-%d").date() - start_day).days + 1 > MAX_SERIES:
        until = (start_day + timedelta(days=MAX_SERIES - 1)).isoformat()
    return {"frequency": frequency, "until": until}, None


# ------------------------------------------------------------------ 导入：成任务


def build_tasks(events, category_ids) -> list[dict]:
    """把 parse_events 的草稿变成能入库的任务（重复事件在这里展开成系列）。"""
    ids = list(category_ids)
    tasks: list[dict] = []
    for event in events:
        draft = {key: value for key, value in event.items() if key != "repeat"}
        if not draft.get("category"):
            draft["category"] = ids[0] if ids else "life"
        # ids 为空（极端的空分类状态）时传 None，让 clean_task 用默认三分类兜底
        task = clean_task(draft, None, categories=ids or None)
        tasks.extend(make_series(task, event.get("repeat") or 1))
    return tasks
