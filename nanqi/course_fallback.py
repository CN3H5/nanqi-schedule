r"""course_fallback.py —— 课表/考试导入的**兜底**解析（借鉴 myustc_desktop 的 importer.py）。

【它为什么存在】
课表导入目前有两级解析：course_jw.py 按「真实 DOM 结构」解析教务系统；
course_import.py 用通用表格猜测。但两者都认不出的页面仍然存在——教务改版、
表格结构怪异却视觉上就是课表、别的学校系统。这一层再给两条路：

  1. **几何抽取**：浏览器里先跑 controller._CAPTURE_PAYLOAD_JS，把屏幕上
     「周一～周日」列锚点、「第 N-M 节」行锚点附近带周次的文本块**连同坐标**
     带回来，这里按最近邻配对还原成课程（对任意课表版面通用）；
  2. **表格通路**：页面的 <table> 按 colspan/rowspan 展平带回，这里重建网格
     再认星期列与节次行。

两条路都试，取解析结果多的一条（courses_from_payload）。再往外还有
**粘贴文本 / ICS 文件**导入（courses_from_text / parse_ics），连浏览器都不用开。

【输出形状】与 course_jw.parse_jw_schedule 一致（name / weekday / start_section /
… / weeks），ImportService 无需区分课程来自哪一级解析。
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from .course_import import SECTION_TIMES
from .course_weeks import parse_weeks, weeks_to_spec

__all__ = ["courses_from_payload", "courses_from_text", "parse_ics", "exams_from_payload"]

DAY_WORDS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "日": 7, "天": 7}

_TEACHER_RE = re.compile(r"(?:授课教师|任课教师|教师|老师|主讲)\s*[:：]?\s*([^\s,，;；()（）]{2,20})")
_ROOM_RE = re.compile(r"(?:上课地点|教室|地点|上课教室)\s*[:：]?\s*([^\s,，;；()（）]{1,30})")
_TIME_RE = re.compile(r"第\s*(\d{1,2})\s*(?:[-~至]\s*(\d{1,2}))?\s*节")
_WEEKSPEC_RE = re.compile(
    r"(?:第)?\d{1,2}(?:\s*[-~至]\s*\d{1,2})?(?:\s*[,，]\s*\d{1,2}(?:\s*[-~至]\s*\d{1,2})?)*"
    r"(?:\s*周)?(?:\s*[（(]?\s*[单双]\s*[)）]?)?"
)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _day_from_text(text: str) -> int:
    m = re.search(r"(?:周|星期|礼拜)\s*([一二三四五六日天])", text or "")
    return DAY_WORDS.get(m.group(1), 0) if m else 0


def _weeks_from_text(text: str) -> list[int]:
    """从任意文本里挖周次，例如 `1-16周`、`第2-16周(双)`、`3-5,7周`、`2-16双`。"""
    m = re.search(
        r"((?:第)?\s*\d{1,2}(?:\s*[-~至]\s*\d{1,2})?(?:\s*[,，]\s*\d{1,2}(?:\s*[-~至]\s*\d{1,2})?)*)"
        r"\s*周\s*(?:[（(]?\s*([单双])\s*[)）]?)?",
        text or "",
    )
    if m:
        spec = m.group(1) + "周"
        if m.group(2):
            spec += m.group(2)
        return parse_weeks(spec)
    # 没带「周」字但直接缀了单/双（`2-16双`）：单双是很强的信号，也认
    m = re.search(
        r"((?:第)?\s*\d{1,2}(?:\s*[-~至]\s*\d{1,2})?(?:\s*[,，]\s*\d{1,2}(?:\s*[-~至]\s*\d{1,2})?)*)"
        r"\s*[（(]?\s*([单双])\s*[)）]?",
        text or "",
    )
    if m:
        return parse_weeks(m.group(1) + m.group(2))
    # 没带任何装饰的纯周次：只认「整行就是一个周次段」的形状（如粘贴出的 `2-5,7-18`），
    # 免得把 5107 这类号码里的数字误当周次。
    for line in re.split(r"[\n\r]+", text or ""):
        line = _clean(line)
        if re.fullmatch(
            r"(?:第)?\s*\d{1,2}(?:\s*[-~至]\s*\d{1,2})?(?:\s*[,，]\s*\d{1,2}(?:\s*[-~至]\s*\d{1,2})?)*"
            r"\s*(?:周|[（(]?\s*[单双]\s*[)）]?)?",
            line,
        ) and parse_weeks(line):
            return parse_weeks(line)
    return []


def _periods_from_text(text: str) -> tuple[int, int]:
    m = _TIME_RE.search(text or "")
    if m:
        a = int(m.group(1))
        b = int(m.group(2) or a)
        return min(a, b), max(a, b)
    return 0, 0


def _section_times(sections: tuple[int, int]) -> tuple[str, str]:
    start, end = sections
    start_time = SECTION_TIMES.get(max(1, start), ("08:00", ""))[0]
    end_time = SECTION_TIMES.get(max(1, end), ("", "09:40"))[1]
    return start_time, end_time


def parse_course_text(text: str, day: int = 0, start: int = 0, end: int = 0) -> dict | None:
    """把一格课表单元的文字（或几何抽取的一个文本块）解析成一门课。

    文本块通常是「课名 / 教师 / 周次 / 地点」混在一起的几行：周次靠正则挖，
    教师与地点靠特征词认，课名取「剥掉这些成分后剩下的第一行」。
    """
    raw = text or ""
    lines = [_clean(x) for x in re.split(r"[\n\r]+", raw) if _clean(x)]
    weeks = _weeks_from_text(raw)
    p_start, p_end = _periods_from_text(raw)
    d = day or _day_from_text(raw)
    start = start or p_start or 1
    end = end or p_end or start

    teacher = ""
    tm = _TEACHER_RE.search(raw)
    if tm:
        teacher = tm.group(1)
    room = ""
    rm = _ROOM_RE.search(raw)
    if rm:
        room = rm.group(1)

    junk = re.compile(r"周|节|教师|老师|地点|教室|学分|考核|分组|校区|备注|上课")
    name = ""
    for ln in lines:
        probe = _WEEKSPEC_RE.sub(" ", ln)
        probe = _TIME_RE.sub(" ", probe)
        probe = _TEACHER_RE.sub(" ", probe)
        probe = _ROOM_RE.sub(" ", probe)
        probe = re.sub(r"^[\s,，;；:：、\-—]+|[\s,，;；:：、\-—]+$", "", probe)
        if len(probe) < 2:
            continue
        if junk.search(probe) and len(probe) < 6:
            continue
        name = probe
        break
    if not name:
        name = _clean(_WEEKSPEC_RE.sub(" ", lines[0] if lines else raw))[:40]
    if not name:
        return None

    if not room:
        for ln in lines:
            if re.search(r"(楼|教|室|馆|中心|大厦|院|区\d|^[A-Z]?\d{3,4}$)", ln) and ln != name and len(ln) <= 20:
                room = ln
                break
    if not teacher:
        for ln in lines:
            if ln != name and re.fullmatch(r"[\u4e00-\u9fa5]{2,4}(?:[,，、][\u4e00-\u9fa5]{2,4})*", ln):
                teacher = ln
                break

    start_time, end_time = _section_times((max(1, start), max(1, end)))
    return {
        "name": name[:60],
        "weekday": d or 1,
        "start_section": max(1, start),
        "end_section": max(1, end),
        "start_time": start_time,
        "end_time": end_time,
        "first_week": weeks[0] if weeks else None,
        "last_week": weeks[-1] if weeks else None,
        "weeks": weeks,
        "weeks_text": weeks_to_spec(weeks) if weeks else "",
        "location": room,
        "teacher": teacher,
    }


# ---------------------------------------------------------------- 表格通路

def _expand_table(rows: list) -> list[list[dict]]:
    """把带 colspan/rowspan 的「行 × 格」重建为对齐网格（跨行格在后续行占位）。"""
    grid: list[list[dict]] = []
    pending: dict[tuple[int, int], dict] = {}
    for r_i, row in enumerate(rows):
        out_row: list[dict] = []
        c_i = 0
        for cell in list(row):
            while (r_i, c_i) in pending:
                out_row.append(pending.pop((r_i, c_i)))
                c_i += 1
            cs = max(1, int(cell.get("colspan", 1) or 1))
            rs = max(1, int(cell.get("rowspan", 1) or 1))
            for dr in range(rs):
                for dc in range(cs):
                    if dr == 0 and dc == 0:
                        out_row.append(cell)
                    else:
                        pending[(r_i + dr, c_i + dc)] = cell if dr == 0 else {"text": "", "colspan": 1, "rowspan": 1}
            c_i += cs
        while (r_i, c_i) in pending:
            out_row.append(pending.pop((r_i, c_i)))
            c_i += 1
        grid.append(out_row)
    return grid


def courses_from_payload(payload: dict) -> list[dict]:
    """双路兜底：先表格后几何块，两条都试，取解析结果多的一条。"""
    payload = payload or {}
    courses_t: list[dict] = []
    for table in payload.get("tables", []):
        courses_t.extend(_courses_from_table(table))
    courses_b: list[dict] = []
    for blk in payload.get("blocks", []):
        course = parse_course_text(
            blk.get("text", ""), blk.get("day", 0), blk.get("start", 0), blk.get("end", 0)
        )
        if course and course["name"]:
            courses_b.append(course)
    picked = courses_t if len(courses_t) >= len(courses_b) else courses_b
    return _dedupe(picked)


def _courses_from_table(table: dict) -> list[dict]:
    rows = table.get("rows") or []
    if len(rows) < 2:
        return []
    grid = _expand_table(rows)
    # 星期列：前 3 行里出现 ≥3 个「周X」的行算表头
    day_cols: dict[int, int] = {}
    header_rows = 0
    for r_i, row in enumerate(grid[:3]):
        found = 0
        for c_i, cell in enumerate(row):
            d = _day_from_text(cell.get("text", ""))
            if d and d not in day_cols:
                day_cols[d] = c_i
                found += 1
        if found >= 3:
            header_rows = max(header_rows, r_i + 1)
    if not day_cols:
        return []

    # 节次行：行首格子是「第 N-M 节」或纯数字
    row_periods: dict[int, tuple[int, int]] = {}
    for r_i, row in enumerate(grid):
        if not row:
            continue
        text0 = row[0].get("text", "")
        a, b = _periods_from_text(text0)
        if not (a or b):
            m = re.fullmatch(r"(\d{1,2})\s*(?:[-~至]\s*(\d{1,2}))?", _clean(text0))
            if m:
                a = int(m.group(1))
                b = int(m.group(2) or a)
        if a or b:
            row_periods[r_i] = (a or 1, b or a or 1)

    out: list[dict] = []
    for r_i, row in enumerate(grid):
        if r_i < header_rows:
            continue
        periods = row_periods.get(r_i)
        for d, c_i in day_cols.items():
            if c_i >= len(row):
                continue
            text = row[c_i].get("text", "")
            if not text or len(text) < 2:
                continue
            if _day_from_text(text) and len(text) <= 4:
                continue
            start, end = periods if periods else (0, 0)
            course = parse_course_text(text, day=d, start=start, end=end)
            if course and course["name"] and len(course["name"]) >= 2:
                out.append(course)
    return out


def _dedupe(courses: list[dict]) -> list[dict]:
    seen: set[tuple] = set()
    out: list[dict] = []
    for course in courses:
        key = (
            course["name"],
            course["weekday"],
            course["start_section"],
            course["end_section"],
            tuple(course.get("weeks") or ()),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(course)
    out.sort(key=lambda c: (c["weekday"], c["start_section"]))
    return out


# ---------------------------------------------------------------- 粘贴文本

def courses_from_text(text: str) -> list[dict]:
    """整段粘贴（例如从课表页面全选复制）时的兜底：按行解析，空行分块。

    三轮策略：先解析「含周/星期/节次特征」的行；一无所获时再试制表符分隔的
    行（Excel 里直接复制的课表就是这种形状）；仍一无所获时把每个空行分出的
    块**整块**交给 parse_course_text——「课名/教师/周次/地点各占一行」的单元格
    粘贴没有任何单行带特征，只有整块看才是一门课。
    """
    blocks = [b for b in re.split(r"\n\s*\n", text or "") if _clean(b)]
    out: list[dict] = []
    for block in blocks:
        for line in re.split(r"[\n\r]+", block):
            line = _clean(line)
            if len(line) < 4:
                continue
            if not re.search(r"(周|星期|礼拜)", line) and not _TIME_RE.search(line):
                continue
            course = parse_course_text(line)
            if course and course["name"] and len(course["name"]) >= 2:
                out.append(course)
    if not out:
        for line in re.split(r"[\n\r]+", text or ""):
            if "\t" not in line:
                continue
            parts = [_clean(p) for p in line.split("\t") if _clean(p)]
            if len(parts) >= 3:
                course = parse_course_text(" ".join(parts))
                if course:
                    out.append(course)
    if not out:
        for block in blocks:
            # 与逐行轮同一道门槛：块里得先有周/节/星期的影子（或周次段的样子），
            # 才值得整块试——不然普通句子会被当成课名
            if not (
                re.search(r"(周|星期|礼拜)", block)
                or _TIME_RE.search(block)
                or _day_from_text(block)
                or re.search(r"\d{1,2}\s*[-~至]\s*\d{1,2}", block)
            ):
                continue
            course = parse_course_text(block)
            if course and course["name"] and len(course["name"]) >= 2:
                out.append(course)
    return _dedupe(out)


# ---------------------------------------------------------------- 考试兜底

def exams_from_payload(payload: dict) -> list[dict]:
    """从抽取的表格/正文里挖考试（页面认不出「考试安排」结构时的兜底）。"""
    payload = payload or {}
    out: list[dict] = []
    for table in payload.get("tables", []):
        out.extend(_exams_from_table(table))
    if not out:
        out = _exams_from_text(payload.get("text", ""))
    seen: set[tuple] = set()
    final: list[dict] = []
    for exam in out:
        key = (exam["name"], exam["date"], exam["time"])
        if key in seen:
            continue
        seen.add(key)
        final.append(exam)
    final.sort(key=lambda e: (e["date"], e["time"]))
    return final


def _exams_from_table(table: dict) -> list[dict]:
    from .course_exam import _split_when

    rows = table.get("rows") or []
    if len(rows) < 2:
        return []
    grid = _expand_table(rows)
    header = [_clean(c.get("text", "")) for c in grid[0]]
    col: dict[str, int] = {}
    for i, h in enumerate(header):
        if "课程" in h or "考试名称" in h or "科目" in h:
            col.setdefault("name", i)
        elif "时间" in h:
            col.setdefault("time", i)
        elif "考场" in h or "地点" in h or "教室" in h:
            col.setdefault("room", i)
        elif "座位" in h:
            col.setdefault("seat", i)
        elif "考核" in h or "方式" in h:
            col.setdefault("method", i)
    if "name" not in col or "time" not in col:
        return []
    out: list[dict] = []
    for row in grid[1:]:

        def get(key: str) -> str:
            idx = col.get(key)
            return _clean(row[idx].get("text", "")) if idx is not None and idx < len(row) else ""

        name = get("name")
        when = get("time")
        if not name or not when:
            continue
        date_text, start, end = _split_when(when)
        if not date_text:
            continue
        out.append(
            {
                "name": name[:60],
                "date": date_text,
                "time": start,
                "end_time": end,
                "location": get("room")[:40],
                "seat": get("seat")[:20],
                "form": get("method")[:20],
                "source": "考试",
            }
        )
    return out


def _exams_from_text(text: str) -> list[dict]:
    from .course_exam import _split_when

    out: list[dict] = []
    for line in re.split(r"[\n\r]+", text or ""):
        line = _clean(line)
        if len(line) < 6:
            continue
        date_text, start, end = _split_when(line)
        if not date_text:
            continue
        name = re.sub(r"(?:\d{4}[-/年]|\d{1,2}\s*月).*$", "", line).strip(" -|,，")
        if not name:
            continue
        room = ""
        m = re.search(r"(?:考场|地点|教室)\s*[:：]?\s*([^\s,，;；]{2,20})", line)
        if m:
            room = m.group(1)
        out.append(
            {
                "name": name[:60],
                "date": date_text,
                "time": start,
                "end_time": end,
                "location": room,
                "seat": "",
                "form": "",
                "source": "考试",
            }
        )
    return out


# ---------------------------------------------------------------- ICS 日历

_ICS_WEEKDAYS = {"MO": 1, "TU": 2, "WE": 3, "TH": 4, "FR": 5, "SA": 6, "SU": 7}


def parse_ics(text: str) -> tuple[list[dict], list[dict]]:
    """解析 iCalendar：每周重复（FREQ=WEEKLY + BYDAY）的事件 → 课程，
    其余单次事件 → 考试日程。返回 (课程列表, 考试列表)。"""
    courses: list[dict] = []
    exams: list[dict] = []
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    # RFC 5545 折叠行还原（续行以空格/制表符开头）
    text = re.sub(r"\n[ \t]", "", text)

    for chunk in re.findall(r"BEGIN:VEVENT(.*?)END:VEVENT", text, re.S):
        props: dict[str, str] = {}
        for line in chunk.split("\n"):
            if ":" not in line:
                continue
            key, _, val = line.partition(":")
            key = key.split(";")[0].upper()
            props.setdefault(key, val.strip())
        summary = _unescape_ics(props.get("SUMMARY", "")) or "未命名日程"
        location = _unescape_ics(props.get("LOCATION", ""))
        dtstart = _ics_dt(props.get("DTSTART", ""))
        if not dtstart:
            continue
        dtend = _ics_dt(props.get("DTEND", "")) or dtstart + timedelta(hours=1)
        rrule = props.get("RRULE", "")
        byday = re.search(r"BYDAY=([A-Z,]+)", rrule)
        if byday and "FREQ=WEEKLY" in rrule.upper():
            until = _ics_dt((re.search(r"UNTIL=([0-9TZ]+)", rrule) or ["", ""])[1]) if "UNTIL" in rrule else None
            span_weeks = 16
            if until:
                span_weeks = max(1, min(30, (until.date() - dtstart.date()).days // 7 + 1))
            for code in byday.group(1).split(","):
                day = _ICS_WEEKDAYS.get(code.strip().upper())
                if not day:
                    continue
                p_start, p_end = periods_for_time(dtstart.time(), dtend.time())
                start_time, end_time = _section_times((p_start, p_end))
                weeks = list(range(1, span_weeks + 1))
                courses.append(
                    {
                        "name": summary[:60],
                        "weekday": day,
                        "start_section": p_start,
                        "end_section": p_end,
                        "start_time": start_time,
                        "end_time": end_time,
                        "first_week": weeks[0],
                        "last_week": weeks[-1],
                        "weeks": weeks,
                        "weeks_text": weeks_to_spec(weeks),
                        "location": location,
                        "teacher": "",
                    }
                )
        else:
            exams.append(
                {
                    "name": summary[:60],
                    "date": dtstart.strftime("%Y-%m-%d"),
                    "time": dtstart.strftime("%H:%M"),
                    "end_time": dtend.strftime("%H:%M") if dtend != dtstart else "",
                    "location": location,
                    "seat": "",
                    "form": "",
                    "source": "考试",
                }
            )
    return courses, exams


def periods_for_time(start_t, end_t) -> tuple[int, int]:
    """把钟点映射回节次（按科大的节次时刻表就近匹配，ICS 导入用）。"""

    def to_min(hour: int, minute: int) -> int:
        return hour * 60 + minute

    s = to_min(start_t.hour, start_t.minute)
    e = to_min(end_t.hour, end_t.minute)
    best_start, best_end = 1, 1
    for index, (a, b) in SECTION_TIMES.items():
        ha, ma = int(a[:2]), int(a[3:])
        hb, mb = int(b[:2]), int(b[3:])
        if to_min(ha, ma) <= s <= to_min(hb, mb) + 5:
            best_start = index
        if to_min(ha, ma) - 5 <= e <= to_min(hb, mb) + 10:
            best_end = index
    if best_end < best_start:
        best_end = best_start
    return best_start, best_end


def _unescape_ics(text: str) -> str:
    return (text or "").replace("\\n", " ").replace("\\,", ",").replace("\\;", ";").strip()


def _ics_dt(raw: str) -> datetime | None:
    """ICS 的 DTSTART/DTEND 值 → 本地 datetime（`20260105T140000` / 带尾缀 Z 表示 UTC）。"""
    if not raw:
        return None
    m = re.match(r"(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2})?)?(Z)?", raw.strip())
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    hh = int(m.group(4) or 8)
    mm = int(m.group(5) or 0)
    try:
        dt = datetime(y, mo, d, hh, mm)
    except ValueError:
        return None
    if m.group(7) == "Z":
        dt = dt.replace(tzinfo=timezone.utc).astimezone()
    return dt
