r"""state.py —— 整份数据的校验与初始状态（`validateState` / 初始 `state`）。

【校验哲学：宁可报错，也不「尽量修复」】
导入备份时，任何一处不合法都直接抛错，由调用方把原文件留一份恢复副本。
理由：悄悄丢掉几项计划、或者把非法字段替换成默认值，用户会在几周后才发现
「我的计划怎么少了」；而报错至少会让他知道文件有问题、原文件还在。

【上限】
计划总数 10000、历史（提醒事件）保留最近 300 条。这两个数字与上游一致，
界面上的「最多 10000 项」提示也来自这里。

【写入路径的开销】
勾选、保存、拖拽都会走 `Store.change()` → `persist()` → `check_state_for_write()`，
每次操作都会校验整份状态。任务校验与 `clean_task` 共用规范形状判定和规范化逻辑。
分类 ID 只展开一次，重复计划分组的跨任务校验只扫描包含分组字段的任务。
"""

from __future__ import annotations

import re

from ..habits import normalize_habits, MAX_HABITS
from ..pomodoro import normalize_pomodoro
from ..reminder_copy import normalize_rotation
from ..task_series import validate_series_tasks
from ..weather import normalize_settings as normalize_weather
from ..clock_model import normalize_clock_prefs
from ..widget_model import normalize_prefs
from .categories import normalize_categories, MAX_CATEGORIES, CATEGORY_ID_RE
from .numbers import is_finite_number
from .tasks import _is_canonical, _normalize_task

__all__ = ["MAX_TASKS", "MAX_HISTORY", "THEMES", "validate_state", "initial_state"]

MAX_TASKS = 10000
MAX_HISTORY = 300

# 界面主题：跟随系统 / 浅色 / 深色（v0.4.0）/ 液态玻璃（v0.6.0）。其它值一律报错（宁严勿松）。
THEMES = ("system", "light", "dark", "glass")

_ID_RE = re.compile(r"[a-zA-Z0-9_-]{1,80}")
_INVALID_BACKUP = "不是有效的南七日程备份（最多 10000 项）"


DEFAULT_SYNC_MINUTES = 360
MAX_SYNC_MINUTES = (2**31 - 1) // 60_000  # QTimer 的间隔以有符号 32 位毫秒表示。


def valid_sync_minutes(value) -> bool:
    return type(value) is int and 1 <= value <= MAX_SYNC_MINUTES


def validate_state(raw) -> dict:
    """校验并规范化整份备份，等价于 `validateState(raw)`。"""
    if not isinstance(raw, dict):
        raise ValueError(_INVALID_BACKUP)
    version = raw.get("version")
    if isinstance(version, bool) or version != 1:
        raise ValueError(_INVALID_BACKUP)
    raw_tasks = raw.get("tasks")
    if not isinstance(raw_tasks, list) or len(raw_tasks) > MAX_TASKS:
        raise ValueError(_INVALID_BACKUP)
    if isinstance(raw.get("categories"), list) and len(raw["categories"]) > MAX_CATEGORIES:
        raise ValueError("分类最多 20 个")

    seen: set[str] = set()
    tasks: list[dict] = []
    series_tasks: list[dict] = []
    # 自定义分类先于任务校验：任务上的 category 必须指向一个存在的分类。
    # 老备份没有 `categories` 键，normalize_categories 会回退到默认三分类。
    categories = normalize_categories(raw.get("categories"))
    category_ids = [c["id"] for c in categories]
    # 展开成集合只做一次：clean_task 收到 frozenset 就知道「已经展开过」，
    # 不会再为每条计划把 20 个分类重扫一遍（800 条计划时那是 1.6 万次无谓迭代）。
    allowed_category_ids = frozenset(category_ids)
    for item in raw_tasks:
        if not isinstance(item, dict):
            raise ValueError("备份包含无效或重复的计划 ID")
        task_id = item.get("id")
        if not isinstance(task_id, str) or not _ID_RE.fullmatch(task_id) or task_id in seen:
            raise ValueError("备份包含无效或重复的计划 ID")
        seen.add(task_id)
        # 直接复用 clean_task 的规范形状判定。只有需要规范化时才构造新的记录。
        if _is_canonical(item, allowed_category_ids):
            cleaned = item
        else:
            cleaned = _normalize_task(item, item, allowed_category_ids)
            # 走完整路径时才需要这两处「补救」：覆盖回原始 updatedAt（规范化会把
            # 非法值换成 now_ms()，备份里合法的浮点时间戳要原样保留），以及核对
            # 提醒状态。快路径返回的是 item 本身，这两件事按它的判定必然成立。
            if "updatedAt" in item and is_finite_number(item["updatedAt"]) and item["updatedAt"] >= 0:
                cleaned["updatedAt"] = item["updatedAt"]
            for key in ("notifiedAt", "snoozeUntil"):
                value = item.get(key)
                if value is not None and (not is_finite_number(value) or value < 0):
                    raise ValueError("备份中的提醒状态无效")
        tasks.append(cleaned)
        if "seriesId" in cleaned or "seriesIndex" in cleaned:
            series_tasks.append(cleaned)
    validate_series_tasks(series_tasks)

    settings = raw.get("settings") or {}
    if not isinstance(settings, dict):
        settings = {}
    # 主题是 v0.4.0 才有的键：缺失按「跟随系统」，写了但不合法就报错（备份宁严勿松）。
    minutes = settings.get("courseSyncMinutes")
    theme = settings.get("theme")
    if theme is not None and theme not in THEMES:
        raise ValueError("主题设置无效")
    history = raw.get("history")
    if not isinstance(history, list):
        history = []
    kept: list[dict] = []
    for entry in history:
        if (
            isinstance(entry, dict)
            and isinstance(entry.get("id"), str)
            and isinstance(entry.get("taskId"), str)
            and is_finite_number(entry.get("at"))
        ):
            kept.append(entry)

    return {
        "version": 1,
        "tasks": tasks,
        "categories": categories,
        "habits": normalize_habits(raw.get("habits")),
        # 番茄专注（v0.5.0）：配置、每日计数、进行中的会话都在顶层这个键里。
        "pomodoro": normalize_pomodoro(raw.get("pomodoro")),
        "settings": {
            "sound": settings.get("sound") is not False,
            "popup": settings.get("popup") is not False,
            **({"courseSyncMinutes": minutes} if valid_sync_minutes(minutes) else {}),
            "theme": theme or "system",
            "widget": normalize_prefs(settings.get("widget"), categories=category_ids),
            # 桌面时钟（v1.1.0）：原生绘制的独立小窗，偏好与便签同批归一化。
            "clock": normalize_clock_prefs(settings.get("clock")),
            "reminderRotation": normalize_rotation(settings.get("reminderRotation")),
            # 天气提醒：属于**联网**功能，因此同样按 opt-in 处理，
            # 老备份没有这个键时是关闭的。默认坐标合肥。
            "weather": normalize_weather(settings.get("weather")),
        },
        "history": kept[-MAX_HISTORY:],
    }


def initial_state() -> dict:
    """全新安装时的空状态，等价于 main.cjs 里的初始 `state`。"""
    return {
        "version": 1,
        "tasks": [],
        "categories": normalize_categories(None),
        "habits": [],
        "pomodoro": normalize_pomodoro(None),
        "settings": {
            "sound": True,
            "popup": True,
            "theme": "system",
            "widget": normalize_prefs(None),
            "clock": normalize_clock_prefs(None),
            "reminderRotation": normalize_rotation(None),
            "weather": normalize_weather(None),
        },
        "history": [],
    }


def check_state_for_write(state: dict) -> None:
    """Validate a candidate without using the normalizer's rewritten timestamps."""
    categories = state.get("categories")
    if not isinstance(categories, list) or not 1 <= len(categories) <= MAX_CATEGORIES:
        raise ValueError("分类须为 1–20 个")
    ids = [c.get("id") for c in categories if isinstance(c, dict)]
    if len(ids) != len(categories) or any(not isinstance(i, str) or not CATEGORY_ID_RE.fullmatch(i) for i in ids) or len(set(ids)) != len(ids):
        raise ValueError("分类 ID 无效或重复")
    validate_state(state)
