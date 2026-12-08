r"""pomodoro.py —— 番茄专注的状态模型（v0.5.0 新增，借鉴 our-task 的 TomatoSet）。

【存什么】
状态里新增一个顶层键 `pomodoro`（不放进 settings——它自带三块数据，塞进
settings 会让「重建 settings 字典」的逻辑越来越宽）：

    {
      "config": {时长/休息/长休间隔/自动开始/每日目标},
      "days":   {"2026-11-28": 3, ...}   每天完成的专注个数
      "active": None | {"kind": "work"|"short"|"long",
                        "startedAt": 毫秒,
                        "taskId": str | None}
    }

【计时为什么不放后端】
计时器是纯前端概念：界面上每秒刷新的时钟只读 `startedAt + config` 算剩余，
后端只负责「什么时候开始 / 结束 / 放弃」三个事件——所以界面刷新、甚至
重新打开应用都不会丢会话（锚定的是时间戳，不是倒计时数字）。

【校验哲学】与 habits.py 一致：备份里的坏数据直接抛错，不静默修复。
"""

from __future__ import annotations

from .core.clock import parse_calendar_date
from .core.numbers import is_finite_number, is_integer_number

__all__ = [
    "POMODORO_KINDS",
    "DEFAULT_POMODORO_CONFIG",
    "MAX_POMODORO_DAYS",
    "MAX_POMODORO_TASKS",
    "clean_pomodoro_config",
    "normalize_pomodoro_days",
    "normalize_pomodoro_task_days",
    "clean_pomodoro_active",
    "normalize_pomodoro",
    "log_work_session",
    "log_task_session",
]

POMODORO_KINDS = ("work", "short", "long")

# 时长单位都是分钟；每日目标 0 表示不设目标（只记录，不谈进度）。
DEFAULT_POMODORO_CONFIG = {
    "duration": 25,
    "shortRest": 5,
    "longRest": 15,
    "longRestInterval": 4,
    "autoStart": False,
    "dailyGoal": 0,
}

# 每天一条计数；3650 条（约十年）封顶，超过按坏数据报错。
MAX_POMODORO_DAYS = 3650

# per-task 当日计数里一天最多挂多少项计划（防备份注入撑爆）。
MAX_POMODORO_TASKS = 500

# (键, 下限, 上限)——duration 等五项整数配置共用一张表。
_LIMITS = {
    "duration": (1, 180),
    "shortRest": (1, 60),
    "longRest": (1, 120),
    "longRestInterval": (2, 10),
    "dailyGoal": (0, 50),
}

_LABELS = {
    "duration": "番茄时长",
    "shortRest": "短休息时长",
    "longRest": "长休息时长",
    "longRestInterval": "长休息间隔",
    "dailyGoal": "每日目标",
}


def clean_pomodoro_config(raw, existing=None) -> dict:
    """校验番茄配置；`raw` 可以只带要改的键，其余沿用 `existing`（或默认值）。"""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("番茄设置格式不正确")
    base = dict(existing) if isinstance(existing, dict) else dict(DEFAULT_POMODORO_CONFIG)
    merged = {**DEFAULT_POMODORO_CONFIG, **base}
    for key, (low, high) in _LIMITS.items():
        if key in raw:
            value = raw[key]
            if not is_integer_number(value) or not low <= value <= high:
                raise ValueError(f"{_LABELS[key]}须为 {low}–{high} 的整数（分钟）")
            merged[key] = value
    if "autoStart" in raw:
        if not isinstance(raw["autoStart"], bool):
            raise ValueError("自动开始须为开关值")
        merged["autoStart"] = raw["autoStart"]
    return merged


def normalize_pomodoro_days(raw) -> dict:
    """`days`：日期键 → 非负整数计数。坏键、坏值、超上限都报错。"""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("番茄记录格式不正确")
    if len(raw) > MAX_POMODORO_DAYS:
        raise ValueError("番茄记录超出上限")
    days: dict[str, int] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or parse_calendar_date(key) is None:
            raise ValueError("番茄记录包含无效日期")
        if not is_integer_number(value) or value < 0:
            raise ValueError("番茄记录包含无效计数")
        days[key] = value
    return days


def normalize_pomodoro_task_days(raw) -> dict:
    """`tasks`：日期键 → {计划 id → 当日完成的专注个数}。

    「今日专注 N 个」行内徽章的数据来源。老备份没有这个键，回空字典。
    """
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("番茄计划记录格式不正确")
    if len(raw) > MAX_POMODORO_DAYS:
        raise ValueError("番茄记录超出上限")
    days: dict[str, dict[str, int]] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or parse_calendar_date(key) is None:
            raise ValueError("番茄记录包含无效日期")
        if not isinstance(value, dict) or len(value) > MAX_POMODORO_TASKS:
            raise ValueError("番茄计划记录包含无效条目")
        inner: dict[str, int] = {}
        for task_id, count in value.items():
            if not isinstance(task_id, str) or not task_id:
                raise ValueError("番茄计划记录包含无效计划")
            if not is_integer_number(count) or count < 0:
                raise ValueError("番茄计划记录包含无效计数")
            inner[task_id] = count
        days[key] = inner
    return days


def clean_pomodoro_active(raw) -> dict | None:
    """进行中的会话：kind 必须合法、startedAt 必须是毫秒时间戳。"""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("番茄会话格式不正确")
    kind = raw.get("kind")
    if kind not in POMODORO_KINDS:
        raise ValueError("番茄会话类型无效")
    started_at = raw.get("startedAt")
    if not is_finite_number(started_at) or started_at < 0:
        raise ValueError("番茄会话开始时间无效")
    task_id = raw.get("taskId")
    if task_id is not None and (not isinstance(task_id, str) or not task_id):
        raise ValueError("番茄会话关联的计划无效")
    return {"kind": kind, "startedAt": int(started_at), "taskId": task_id}


def normalize_pomodoro(raw) -> dict:
    """整份 `pomodoro` 键的规范化：老备份没有这个键时回默认值。"""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("番茄设置格式不正确")
    return {
        "config": clean_pomodoro_config(raw.get("config")),
        "days": normalize_pomodoro_days(raw.get("days")),
        "tasks": normalize_pomodoro_task_days(raw.get("tasks")),
        "active": clean_pomodoro_active(raw.get("active")),
    }


def log_work_session(next_state: dict, day_key: str) -> None:
    """完成一个专注：把今天的计数 +1（就地修改传入的状态）。"""
    days = next_state.setdefault("pomodoro", {}).setdefault("days", {})
    days[day_key] = days.get(day_key, 0) + 1


def log_task_session(next_state: dict, day_key: str, task_id: str) -> None:
    """完成一个绑定计划的专注：该计划今日计数 +1（行内徽章显示用）。"""
    tasks = next_state.setdefault("pomodoro", {}).setdefault("tasks", {})
    day = tasks.setdefault(day_key, {})
    day[task_id] = day.get(task_id, 0) + 1
