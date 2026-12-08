"""Ground bilingual schedule fields in the original sentence.

规则层负责「确定性」的部分（日期/时刻/提醒的换算），模型只做「搬运 + 语义分类」
（逐字抄 event/place/date_text/time_text，选 kind/priority/tags/category/reminder）。
小模型算不准日期，所以 date/time 一律由这里的规则从原文算出。
"""
import calendar
import json
import re
from datetime import date, timedelta

FIELDS = ("event", "place", "date_text", "time_text")
SCHEMA = {
    "type": "object",
    "properties": {
        "event": {"type": "string"},
        "place": {"type": "string"},
        "date_text": {"type": "string"},
        "time_text": {"type": "string"},
        "kind": {"type": "string", "enum": ["", "schedule", "plan", "review"]},
        "priority": {"type": "string", "enum": ["", "normal", "high"]},
        "tags": {"type": "array", "items": {"type": "string"}, "maxItems": 4},
        "category": {"type": "string"},
        "reminder": {"type": ["integer", "null"], "enum": [-1, 0, 5, 10, 15, 30, 60, 1440, None]},
    },
    "required": list(FIELDS) + ["kind", "priority", "tags", "category", "reminder"],
    "additionalProperties": False,
}


def messages(text, categories=None):
    category_hint = ""
    if categories:
        category_hint = (" category must be one of these candidate ids or empty: "
                         + json.dumps(list(categories), ensure_ascii=False) + ".")
    return [{"role": "system", "content": (
        "Extract one schedule. Copy the event (including people and topic), place, date_text "
        "and time_text verbatim in the original language. Use empty strings for missing fields. "
        "Also classify: kind is schedule (attending or happening somewhere), plan (a to-do) or "
        "review (study / exam preparation); priority is high only when the sentence stresses "
        "importance or urgency, otherwise normal; tags are 0-4 short topic words from the "
        "sentence; reminder is minutes before start, pick the nearest of -1 (no reminder), "
        "0 (on time), 5, 10, 15, 30, 60, 1440, use -1 only for 不提醒, 0 for 准时提醒, and null "
        "when the sentence does not mention reminders." + category_hint +
        " Never infer a clock time from evening or morning. Return JSON only.")},
        {"role": "user", "content": text}]


DAY = re.compile(
    r"\b(day after tomorrow|tomorrow|tonight|today)\b"
    r"|\bnext\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b"
    r"|大后天|后天|明天|明晚|明早|今天|今晚|今早"
    r"|(?<![每上])(?:下下|下|本|这)\s*个?\s*(?:周|星期|礼拜)[一二三四五六日天]"
    r"|(?<![每上])(?:周|星期|礼拜)[一二三四五六日天]"
    r"|\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}日?",
    re.I,
)
PERIOD = r"凌晨|早上|早晨|上午|中午|下午|傍晚|晚上"
CLOCK = re.compile(rf"(?P<period>{PERIOD})?\s*(?P<h>\d{{1,2}}|[零一二两三四五六七八九十]+)\s*(?:点(?:钟)?|时)(?P<m>半|[零一二两三四五六七八九十\d]+分)?"
                   r"|\b(?P<word>noon|midnight)\b"
                   r"|(?<![\w:])(?P<h24>\d{1,2}):(?P<m24>\d{2})\s*(?P<suffix>[ap]\.?m\.?)?"
                   r"|\b(?P<h12>\d{1,2})\s*(?P<ampm>[ap]\.?m\.?)\b"
                   r"|\bat\s+(?P<bare>\d{1,2})\b", re.I)
ZONE = re.compile(r"北京时间|洛杉矶时间|纽约时间|当地时间|[\u4e00-\u9fff]+时区|\b(?:UTC|GMT|PST|PDT|EST|EDT|CET|[A-Z][a-z]+(?: [A-Z][a-z]+)* (?:local )?time)\b")

_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_WEEKDAY = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
_REMINDER_ALLOWED = (-1, 0, 5, 10, 15, 30, 60, 1440)
_REMINDER_RE = re.compile(
    r"不提醒|(?:准时|到时|开始时)提醒"
    r"|提前\s*(半|[零一二两三四五六七八九十百\d]{1,5})\s*(天|个小时|小时|钟头|刻钟|分钟|分)?(?:提醒)?"
)
_REMINDER_PHRASE = re.compile(
    r"不提醒(?:我|一下)?"
    r"|(?:准时|到时|开始时)提醒(?:我|一下)?"
    r"|提前[零一二两三四五六七八九十百\d]+(?:个?小时|钟头|分钟|分|天|刻钟)?(?:的)?(?:提醒(?:我|一下)?)?"
)


def number(value):
    if value.isdecimal():
        return int(value)
    if "十" in value:
        left, right = value.split("十", 1)
        return (number(left) if left else 1) * 10 + (number(right) if right else 0)
    return "零一二三四五六七八九".find(value.replace("两", "二")) if len(value) == 1 else -1


def _cn_number(value):
    if value == "半":
        return 0.5
    if value.isdecimal():
        return int(value)
    total = current = 0
    for ch in value:
        if ch == "十":
            total += (current or 1) * 10
            current = 0
        elif ch == "百":
            total += (current or 1) * 100
            current = 0
        elif ch in _CN_DIGITS:
            current = _CN_DIGITS[ch]
    return total + current


def _reminder_value(line):
    """提醒短语 → 编辑器取值（-1 不提醒 / 0 准时 / N 提前分钟）；没提到返回 None。"""
    m = _REMINDER_RE.search(line)
    if not m:
        return None
    if m.group(1):
        n = _cn_number(m.group(1))
        unit = m.group(2) or "分钟"
        minutes = {"天": n * 1440, "个小时": n * 60, "小时": n * 60,
                   "钟头": n * 60, "刻钟": n * 15}.get(unit, n)
        return min(_REMINDER_ALLOWED, key=lambda value: abs(value - minutes))
    if m.group(0) == "不提醒":
        return -1
    return 0


def clock(match, text):
    if not match:
        return None
    if match["word"]:
        return "12:00" if match["word"].lower() == "noon" else "00:00"
    hour = number(next(match[k] for k in ("h", "h24", "h12", "bare") if match[k]))
    minute = match["m"] or match["m24"] or "0"
    minute = 30 if minute == "半" else number(minute.rstrip("分"))
    suffix = (match["suffix"] or match["ampm"] or "").lower()
    if suffix and not 1 <= hour <= 12:
        return None
    if suffix:
        hour = hour % 12 + (12 if suffix.startswith("p") else 0)
    elif hour < 12 and (match["period"] in ("下午", "傍晚", "晚上") or
                         re.search(r"明晚|今晚|tonight|evening|afternoon|at night", text, re.I)):
        hour += 12
    elif match["period"] == "中午" and hour < 11:
        hour += 12
    return f"{hour:02}:{minute:02}" if 0 <= hour < 24 and 0 <= minute < 60 else None


def day_value(token, today):
    offsets = {"大后天": 3, "后天": 2, "day after tomorrow": 2, "明天": 1, "明晚": 1,
               "明早": 1, "tomorrow": 1, "今天": 0, "今晚": 0, "今早": 0, "tonight": 0, "today": 0}
    if token.lower() in offsets:
        return today + timedelta(days=offsets[token.lower()])
    m = re.search(r"(下下|下|本|这)?\s*个?\s*(?:周|星期|礼拜)([一二三四五六日天])", token)
    if m:
        delta = (_CN_WEEKDAY[m.group(2)] - today.weekday()) % 7
        if m.group(1) == "下":
            delta += 7
        elif m.group(1) == "下下":
            delta += 14
        return today + timedelta(days=delta)
    parts = re.findall(r"\d+", token)
    if len(parts) == 3:
        try:
            return date(*map(int, parts))
        except ValueError:
            return None
    for i, name in enumerate(calendar.day_name):
        if re.search(r"\b" + name + r"\b", token, re.I):
            delta = (i - today.weekday()) % 7 or 7
            if re.search(r"\bnext\b", token, re.I):
                delta += 7
            return today + timedelta(days=delta)
    return None


def resolve(raw, source, today=None, categories=None):
    today = today or date.today()
    line, _, notes = source.strip().partition("\n")
    spans = {k: v.strip() for k, v in raw.items() if k in FIELDS and isinstance(v, str)
             and v.strip() and v.strip() in line}
    day = DAY.search(line)
    token = day[0] if day else spans.get("date_text", "")
    when = day_value(token, today)
    # Search the source as well because small models sometimes omit temporal modifiers.
    start = CLOCK.search(line)
    at = clock(start, line)
    title = line
    for m in sorted([m for m in (day, start) if m], key=lambda m: m.start(), reverse=True):
        title = title[:m.start()] + " " + title[m.end():]
    if not day and when:
        title = title.replace(token, " ", 1)
    title = _REMINDER_PHRASE.sub(" ", title)
    title = re.sub(r"\b(?:in the |this )?(?:morning|evening|afternoon)\b|\bat\s*(?=[.,!?]|$)|(?:凌晨|早上|上午|下午|晚上|傍晚)", " ", title, flags=re.I)
    title = re.sub(r"\s+", " ", title).strip(" ,.!?，。！？")
    title = re.sub(r"^(?:我(?:在|要|将)?\s*|要去(?=.+开会))", "", title).strip()
    zh_meeting = re.fullmatch(r"(?:要去|去|在)?(.+?)开会", title)
    en_meeting = re.fullmatch(r"(?:I have a |a |attend a |have a )?meeting in (.+?)", title, re.I)
    if zh_meeting:
        title = zh_meeting[1].strip() + " · 会议"
    elif en_meeting:
        title = en_meeting[1].strip() + " · Meeting"
    elif not (day or start) and spans.get("event"):
        title = spans["event"]
        place = spans.get("place")
        if place and place not in title:
            title = place + " · " + title
    kind = raw.get("kind") if raw.get("kind") in ("schedule", "plan", "review") else None
    priority = raw.get("priority") if raw.get("priority") in ("normal", "high") else None
    tags = []
    for tag in (raw.get("tags") or [])[:4]:
        tag = str(tag or "").strip().lstrip("#")[:10]
        if tag and tag not in tags:
            tags.append(tag)
    category = str(raw.get("category") or "").strip()
    if categories is not None and category not in categories:
        category = None
    english = not re.search(r"[\u4e00-\u9fff]", line)
    question = "What time does it start?" if english else "几点开始？"
    if re.search(r"tomorrow evening", line, re.I):
        question = "What time tomorrow evening?"
    elif "明晚" in line or "明天晚上" in line:
        question = "明晚几点开始？"
    return {"title": title or spans.get("event") or line, "notes": notes, "time": at,
            "date": when.isoformat() if when else None, "reminder": _reminder_value(line),
            "kind": kind, "priority": priority, "tags": tags, "category": category,
            "timeQuestion": question,
            "dateQuestion": "Which date?" if english else "安排在哪一天？",
            "zoneWarning": ("Please confirm the time in your device’s time zone." if english else
                            "请核对换算后的设备本地时间。") if ZONE.search(line) else ""}
