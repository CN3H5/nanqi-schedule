r"""clock_model.py —— 桌面时钟的纯逻辑（v1.1.0 新增）。

【为什么独立成模块】
时钟窗口是**原生 Qt 绘制**（不是 WebEngine 页面），但它要用到的三个数据口径——
「今日待办有几项」「今天专注了多少分钟」「现在是昼还是夜」——都值得先写成
不依赖 Qt 的纯函数：测试可以直接跑，窗口里只是调用。

【口径】
  * 待办：非课程、未完成、日期 <= 今天。与主界面四象限「紧急」的判定一致
    （renderer.js 的 `!t.done&&!isCourseBlock(t)&&t.date<=today()`）——
    逾期未办的事今天仍要做，所以一并计入；
  * 专注分钟：已完成个数 × 配置时长（近似——提前完成的会话会被高估，
    与主界面统计卡的口径相同），加上进行中会话已专注的分钟（锚定
    startedAt，精确）。休息会话不算专注分钟；
  * 昼夜：时钟自己的偏好（auto/day/night）优先，auto 才跟随应用主题；
    应用主题里 system 用系统明暗判定，glass 的底色偏亮但按「深色系」处理。

【导入纪律】本模块被 core.state 顶层引用，而 core.numbers / pomodoro 又挂在
core 包下——顶层导入它们会在「先 import clock_model」时形成循环。参照
widget_model.py 的先例保持顶层零依赖，需要的常量与判定在函数内惰性导入
（运行期 core 早已装配完毕，只是 sys.modules 查表）。

【偏好归一化哲学】与 widget_model.py 一致：clock 偏好是**界面偏好**而不是
用户数据，任何非法输入都退化成默认值，绝不抛错，也绝不改动入参。
"""

from __future__ import annotations

__all__ = [
    "CLOCK_THEMES",
    "DEFAULT_CLOCK_PREFS",
    "CLOCK_SIZE",
    "normalize_clock_prefs",
    "today_pending_count",
    "focus_minutes_today",
    "app_day_night",
    "resolve_day_night",
]

# auto = 跟随应用主题；day / night = 手动固定。
CLOCK_THEMES = ("auto", "day", "night")

DEFAULT_CLOCK_PREFS = {
    "theme": "auto",
    "bounds": None,
}

# 固定尺寸（逻辑像素）：时钟不允许缩放，bounds 里只用到位置。
CLOCK_SIZE = (300, 400)

_BOUNDS_LIMIT = 50000


def _normalize_bounds(raw) -> dict | None:
    """位置边界：越界或不合法的记录一律丢弃（同 widget_model 的取舍）。"""
    from .core.numbers import is_finite_number

    if not isinstance(raw, dict):
        return None
    if not all(is_finite_number(raw.get(key)) for key in ("x", "y", "width", "height")):
        return None
    if abs(raw["x"]) >= _BOUNDS_LIMIT or abs(raw["y"]) >= _BOUNDS_LIMIT:
        return None
    return {key: int(round(raw[key])) for key in ("x", "y", "width", "height")}


def normalize_clock_prefs(raw) -> dict:
    """把任意输入归一化成一份可用的时钟偏好（对非法值一律回退默认）。"""
    prefs = raw if isinstance(raw, dict) else {}
    return {
        "theme": prefs.get("theme") if prefs.get("theme") in CLOCK_THEMES else "auto",
        "bounds": _normalize_bounds(prefs.get("bounds")),
    }


def today_pending_count(tasks, today_key: str) -> int:
    """今日待办数：非课程、未完成、日期 <= 今天（逾期未办也算今天的活）。"""
    count = 0
    for task in tasks:
        if not isinstance(task, dict):
            continue
        if task.get("category") == "course":
            continue
        if task.get("done"):
            continue
        date = task.get("date")
        if isinstance(date, str) and date <= today_key:
            count += 1
    return count


def focus_minutes_today(state: dict, now_ms: int, today_key: str) -> int:
    """今日专注分钟（近似口径 + 进行中会话的精确分钟）。"""
    from .core.numbers import is_finite_number, is_integer_number
    from .pomodoro import DEFAULT_POMODORO_CONFIG

    pomodoro = state.get("pomodoro") or {}
    if not isinstance(pomodoro, dict):
        return 0
    config = pomodoro.get("config")
    duration = config.get("duration") if isinstance(config, dict) else None
    if not is_integer_number(duration) or duration <= 0:
        duration = DEFAULT_POMODORO_CONFIG["duration"]
    days = pomodoro.get("days")
    count = days.get(today_key) if isinstance(days, dict) else None
    if not is_integer_number(count) or count < 0:
        count = 0
    minutes = count * duration
    active = pomodoro.get("active")
    if isinstance(active, dict) and active.get("kind") == "work":
        started_at = active.get("startedAt")
        if is_finite_number(started_at) and 0 <= started_at <= now_ms:
            minutes += int((now_ms - started_at) // 60000)
    return minutes


def app_day_night(app_theme: str, system_dark: bool) -> str:
    """应用主题（settings.theme）→ 昼/夜；system 跟随系统明暗，glass 归入夜。"""
    if app_theme == "light":
        return "day"
    if app_theme in ("dark", "glass"):
        return "night"
    return "night" if system_dark else "day"


def resolve_day_night(clock_theme: str, app_theme: str, system_dark: bool) -> str:
    """时钟最终显示昼还是夜：clock 偏好优先（auto 才跟随应用主题）。"""
    if clock_theme == "day":
        return "day"
    if clock_theme == "night":
        return "night"
    return app_day_night(app_theme, system_dark)
