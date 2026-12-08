r"""course_weeks.py —— 周次的解析与压缩（借鉴 myustc_desktop 的 weeks.py）。

【它补了什么】
course_jw.expand_weeks 原本只认「干净的」写法（`2-5,7-18`、`1-16单`）；
但课表页面里周次经常带装饰：`第2-16周(双)`、`第3-5周`、全角括号。这里提供
一套更宽容的解析（`parse_weeks`），以及它的反向操作（`weeks_to_spec`）：
把周次集合压回最短的等价写法，例如 `[1,3,5,...,15]` → `1-15单`。

【与 expand_weeks 的分工】
expand_weeks 先走本模块，认不出再退回自己的逐段解析（两套支持的写法取并集）；
`weeks_to_spec` 则用于兜底导入——页面没给周次原文时，用解析出的集合生成
一份规范文本写进日程备注。
"""

from __future__ import annotations

import re

__all__ = ["MAX_WEEK", "DEFAULT_WEEKS", "parse_weeks", "weeks_to_spec", "expand"]

#: 周次的合法上限。超过视为页面噪声（例如把日期「2026」误认成周次），直接丢弃。
MAX_WEEK = 40
#: 没写周次时的默认学期长度（18 周整学期，与 ImportService 的缺省一致）。
DEFAULT_WEEKS = list(range(1, 19))

_SINGLE_RE = re.compile(r"单周?|\(单\)|（单）")
_DOUBLE_RE = re.compile(r"双周?|\(双\)|（双）")
_RANGE_RE = re.compile(r"(\d+)\s*[-~～]\s*(\d+)")


def parse_weeks(spec, default: list[int] | None = None) -> list[int]:
    """把周次写法展开成列表：`1-16` / `1-15单` / `第3-5周` / `1-8,10-16` / `3`。

    `default` 是「整个 spec 都认不出」时的返回值；不传则返回空列表。
    （expand_weeks 的调用方靠空列表区分「没写周次」，myustc 的调用方
    需要默认整学期——两种语义都靠这个参数满足。）
    """
    if not spec:
        return list(default) if default is not None else []
    text = str(spec)
    parity = 0
    if _SINGLE_RE.search(text):
        parity = 1
    elif _DOUBLE_RE.search(text):
        parity = 2
    text = re.sub(r"第|周|\(|\)|（|）|\s", "", text)
    text = text.replace("单", "").replace("双", "").replace("，", ",")
    weeks: set[int] = set()
    for chunk in text.split(","):
        if not chunk:
            continue
        m = _RANGE_RE.fullmatch(chunk)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a > b:
                a, b = b, a
            weeks.update(range(a, b + 1))
            continue
        if chunk.isdigit():
            weeks.add(int(chunk))
    if not weeks:
        return list(default) if default is not None else []
    weeks = {w for w in weeks if 1 <= w <= MAX_WEEK}
    if parity == 1:
        weeks = {w for w in weeks if w % 2 == 1}
    elif parity == 2:
        weeks = {w for w in weeks if w % 2 == 0}
    return sorted(weeks)


def weeks_to_spec(weeks) -> str:
    """把周次集合压成最短写法：等差同奇偶 → `N-M单/双`，连续段 → `N-M`，否则逗号分段。"""
    ws = sorted({int(w) for w in weeks or [] if int(w) >= 1})
    if not ws:
        return ""
    if (
        len(ws) > 2
        and all(w % 2 == ws[0] % 2 for w in ws)
        and ws == list(range(ws[0], ws[-1] + 1, 2))
    ):
        return f"{ws[0]}-{ws[-1]}" + ("单" if ws[0] % 2 == 1 else "双")
    parts: list[str] = []
    start = prev = ws[0]
    for w in ws[1:]:
        if w == prev + 1:
            prev = w
            continue
        parts.append(str(start) if start == prev else f"{start}-{prev}")
        start = prev = w
    parts.append(str(start) if start == prev else f"{start}-{prev}")
    return ",".join(parts)


def expand(spec: str, max_week: int = 18) -> list[int]:
    """把任意周次写法展开成 1..max_week 内的集合（判断「本周有没有课」用）。"""
    weeks = set(parse_weeks(spec, default=DEFAULT_WEEKS))
    if not weeks:
        return list(range(1, max_week + 1))
    return sorted(w for w in weeks if 1 <= w <= max_week)
