r"""habits.py —— 习惯打卡的数据模型（v0.4.0 新增）。

【数据形状】
习惯不进 `tasks`，而是单独存在 `state["habits"]` 里，与任务互不干扰：

    {
      "id": "…uuid…",
      "name": "背单词",
      "weekdays": [1, 2, 3, 4, 5],      # 1=周一 … 7=周日，哪些天要打卡
      "records": {"2026-11-28": true},  # 只存打卡过的日子（键=日期，值恒为 true）
      "archived": false,                # 归档后不再出现在今天视图，但记录保留
      "createdAt": 1735…,
    }

连续天数、本周回顾这些**计算**放在前端 `habit-model.js`（纯函数、可被 node 测），
这里只负责存储形状的校验——和任务里 cleanTask / 编辑器 autoFields 的分工一致。

【为什么只存 true】
未打卡就是「records 里没有这个日期」，不需要显式存 false；这样补打卡 / 取消打卡
都只是增删一个键，备份文件也不会被大量 false 撑大。
"""

from __future__ import annotations

import re
import uuid

from .core.clock import DATE_RE, parse_calendar_date
from .core.numbers import is_finite_number, is_integer_number, js_len, now_ms

__all__ = ["MAX_HABITS", "MAX_NAME_LEN", "MAX_RECORDS", "clean_habit", "normalize_habits"]

MAX_HABITS = 20
MAX_NAME_LEN = 40
# 打卡记录最多保留 10 年：防止一次恶意/损坏的备份把 plans.json 撑到不可读。
MAX_RECORDS = 3650

_ID_RE = re.compile(r"[a-zA-Z0-9_-]{1,80}")


def normalize_weekdays(raw) -> list[int]:
    """重复星期：1=周一 … 7=周日；必须非空，去重后升序返回。"""
    if not isinstance(raw, list) or not raw:
        raise ValueError("请至少选择一个重复日")
    days: list[int] = []
    for day in raw:
        if isinstance(day, bool) or not is_integer_number(day) or not 1 <= int(day) <= 7:
            raise ValueError("重复日无效")
        if int(day) not in days:
            days.append(int(day))
    return sorted(days)


def normalize_records(raw) -> dict[str, bool]:
    """打卡记录：日期键必须合法，值只有 true 才保留（false / 其它值一律丢弃）。"""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("打卡记录格式不正确")
    records: dict[str, bool] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not DATE_RE.match(key) or parse_calendar_date(key) is None:
            raise ValueError("打卡记录包含无效日期")
        if value is True:
            records[key] = True
    if len(records) > MAX_RECORDS:
        raise ValueError(f"打卡记录最多保留 {MAX_RECORDS} 天")
    return records


def clean_habit(source, existing: dict | None = None) -> dict:
    """校验并规范化一个习惯；`existing` 不为空表示编辑（继承 id / createdAt）。

    编辑时没给 `records` / `archived` 就沿用旧值——前端保存设置表单时不必
    把整条记录带上，打卡接口也不必传全量字段。
    """
    if not isinstance(source, dict):
        raise ValueError("习惯格式不正确")
    name = str(source.get("name") or "").strip()
    if not name or js_len(name) > MAX_NAME_LEN:
        raise ValueError(f"请填写 1–{MAX_NAME_LEN} 字的习惯名称")
    weekdays = normalize_weekdays(source.get("weekdays"))
    if existing:
        habit_id = existing.get("id") or str(uuid.uuid4())
        created_at = existing.get("createdAt")
        created_at = int(created_at) if is_finite_number(created_at) and created_at > 0 else now_ms()
        records = normalize_records(source["records"]) if "records" in source else dict(existing.get("records") or {})
        archived = bool(source["archived"]) if "archived" in source else bool(existing.get("archived"))
    else:
        # 前端新建时不带 id（生成一个）；备份里已带 id 的必须原样保留，
        # 否则每次启动都会把同一份 plans.json 改写成新的 id。
        habit_id = str(source.get("id") or "") or str(uuid.uuid4())
        created_at = now_ms()
        records = normalize_records(source.get("records"))
        archived = bool(source.get("archived"))
    if not _ID_RE.fullmatch(habit_id):
        raise ValueError("习惯 ID 无效")
    return {
        "id": habit_id,
        "name": name,
        "weekdays": weekdays,
        "records": records,
        "archived": archived,
        "createdAt": created_at,
    }


def normalize_habits(raw) -> list[dict]:
    """整份备份里的 habits 列表；ID 缺失 / 重复都直接报错（备份校验宁严勿松）。"""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("习惯数据格式不正确")
    if len(raw) > MAX_HABITS:
        raise ValueError(f"习惯最多 {MAX_HABITS} 个")
    habits: list[dict] = []
    seen: set[str] = set()
    for item in raw:
        # 备份校验宁严勿松：没有合法 id 的条目直接报错，而不是悄悄生成新 id。
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("id"), str)
            or not _ID_RE.fullmatch(item["id"])
        ):
            raise ValueError("习惯 ID 无效")
        cleaned = clean_habit(item)
        if cleaned["id"] in seen:
            raise ValueError("习惯 ID 重复")
        seen.add(cleaned["id"])
        habits.append(cleaned)
    return habits
