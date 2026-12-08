r"""test_clock_model.py —— 桌面时钟（v1.1.0）的纯逻辑与状态校验用例。

时钟窗口是原生 Qt 绘制（窗口行为依赖真窗口，不在 pytest 范围），但它的三个
数据口径——今日待办数、今日专注分钟、昼夜判定——与偏好归一化都是纯函数，
直接在这里测；窗口只是调用方。
"""

from __future__ import annotations

from datetime import date

import pytest

from nanqi.clock_model import (
    CLOCK_THEMES,
    DEFAULT_CLOCK_PREFS,
    app_day_night,
    focus_minutes_today,
    normalize_clock_prefs,
    resolve_day_night,
    today_pending_count,
)
from nanqi.core import initial_state, validate_state
from nanqi.pomodoro import DEFAULT_POMODORO_CONFIG

TODAY = "2026-12-04"


def task(**patch):
    base = {"id": "t1", "title": "写报告", "category": "work", "done": False, "date": TODAY}
    base.update(patch)
    return base


# ------------------------------------------------------------------ normalize_clock_prefs

def test_normalize_clock_prefs_defaults_on_garbage():
    for raw in (None, 42, "night", [], {"theme": "midnight", "bounds": "top-left"}):
        assert normalize_clock_prefs(raw) == {"theme": "auto", "bounds": None}


def test_normalize_clock_prefs_keeps_valid_theme():
    for theme in CLOCK_THEMES:
        assert normalize_clock_prefs({"theme": theme})["theme"] == theme


def test_normalize_clock_prefs_normalizes_bounds():
    prefs = normalize_clock_prefs({"bounds": {"x": 12.4, "y": -8.6, "width": 300.0, "height": 400}})
    assert prefs["bounds"] == {"x": 12, "y": -9, "width": 300, "height": 400}


@pytest.mark.parametrize(
    "bounds",
    [
        None,
        "top-left",
        {},
        {"x": 10, "y": 10, "width": 300},  # 缺 height
        {"x": float("nan"), "y": 0, "width": 300, "height": 400},
        {"x": float("inf"), "y": 0, "width": 300, "height": 400},
        {"x": True, "y": 0, "width": 300, "height": 400},  # bool 不是数字
        {"x": 10, "y": 10, "width": "300", "height": 400},  # 数字字符串不接受
        {"x": 99999, "y": 0, "width": 300, "height": 400},  # 越界坐标丢弃
    ],
)
def test_normalize_clock_prefs_rejects_bad_bounds(bounds):
    assert normalize_clock_prefs({"bounds": bounds})["bounds"] is None


def test_normalize_clock_prefs_does_not_mutate_input():
    raw = {"theme": "night", "bounds": {"x": 1.5, "y": 2.5, "width": 300, "height": 400}}
    normalize_clock_prefs(raw)
    assert raw == {"theme": "night", "bounds": {"x": 1.5, "y": 2.5, "width": 300, "height": 400}}


# ------------------------------------------------------------------ today_pending_count

def test_today_pending_counts_open_items_due_today_or_earlier():
    tasks = [
        task(id="a"),                          # 今天 → 计
        task(id="b", date="2026-12-01"),       # 逾期 → 仍算今天的活
        task(id="c", date="2026-12-05"),       # 未来 → 不算
        task(id="d", done=True),               # 已完成 → 不算
        task(id="e", category="course"),       # 课程 → 不算
        task(id="f", date=None),               # 无日期 → 不算
        task(id="g", date=20261204),           # 非字符串日期 → 不算
        "不是字典",
    ]
    assert today_pending_count(tasks, TODAY) == 2


def test_today_pending_count_empty():
    assert today_pending_count([], TODAY) == 0


# ------------------------------------------------------------------ focus_minutes_today

def test_focus_minutes_counts_completed_sessions_times_duration():
    state = {"pomodoro": {"config": {"duration": 25}, "days": {TODAY: 3}, "active": None}}
    assert focus_minutes_today(state, 0, TODAY) == 75


def test_focus_minutes_falls_back_to_default_duration():
    state = {"pomodoro": {"config": {"duration": "bad"}, "days": {TODAY: 2}, "active": None}}
    assert focus_minutes_today(state, 0, TODAY) == 2 * DEFAULT_POMODORO_CONFIG["duration"]


def test_focus_minutes_ignores_bad_counts():
    state = {"pomodoro": {"config": {"duration": 25}, "days": {TODAY: -1}, "active": None}}
    assert focus_minutes_today(state, 0, TODAY) == 0


def test_focus_minutes_adds_running_work_session():
    # 锚定 startedAt：进行中 6.5 分钟算 6 分钟（向下取整）。
    state = {"pomodoro": {"config": {"duration": 25}, "days": {}, "active": {"kind": "work", "startedAt": 0}}}
    assert focus_minutes_today(state, 6 * 60000 + 500, TODAY) == 6


def test_focus_minutes_ignores_running_rest_session():
    state = {"pomodoro": {"config": {"duration": 25}, "days": {TODAY: 1}, "active": {"kind": "short", "startedAt": 0}}}
    assert focus_minutes_today(state, 10 * 60000, TODAY) == 25


@pytest.mark.parametrize("started_at", [-1, 10 * 60000, "bad", None])
def test_focus_minutes_ignores_invalid_started_at(started_at):
    state = {"pomodoro": {"config": {"duration": 25}, "days": {}, "active": {"kind": "work", "startedAt": started_at}}}
    assert focus_minutes_today(state, 9 * 60000, TODAY) == 0


def test_focus_minutes_empty_state():
    assert focus_minutes_today({}, 0, TODAY) == 0


# ------------------------------------------------------------------ 昼夜判定

def test_app_day_night_maps_app_themes():
    assert app_day_night("light", True) == "day"
    assert app_day_night("dark", False) == "night"
    assert app_day_night("glass", False) == "night"  # glass 底色偏亮但按深色系处理
    assert app_day_night("system", True) == "night"
    assert app_day_night("system", False) == "day"


def test_resolve_day_night_prefers_explicit_clock_theme():
    assert resolve_day_night("day", "dark", True) == "day"
    assert resolve_day_night("night", "light", False) == "night"


def test_resolve_day_night_auto_follows_app_theme():
    assert resolve_day_night("auto", "light", True) == "day"
    assert resolve_day_night("auto", "dark", False) == "night"
    assert resolve_day_night("auto", "system", True) == "night"


def test_default_clock_prefs_shape():
    assert DEFAULT_CLOCK_PREFS == {"theme": "auto", "bounds": None}


# ------------------------------------------------------------------ validate_state

def test_initial_state_has_clock_defaults():
    assert initial_state()["settings"]["clock"] == {"theme": "auto", "bounds": None}


def test_validate_state_keeps_valid_clock_prefs():
    raw = {"version": 1, "tasks": [], "settings": {"clock": {"theme": "night", "bounds": {"x": 8, "y": 9, "width": 300, "height": 400}}}}
    assert validate_state(raw)["settings"]["clock"] == {
        "theme": "night",
        "bounds": {"x": 8, "y": 9, "width": 300, "height": 400},
    }


def test_validate_state_normalizes_bad_clock_prefs():
    raw = {"version": 1, "tasks": [], "settings": {"clock": {"theme": "midnight", "bounds": {"x": 1e9, "y": 0, "width": 300, "height": 400}}}}
    clock = validate_state(raw)["settings"]["clock"]
    assert clock == {"theme": "auto", "bounds": None}


def test_validate_state_clock_survives_roundtrip():
    raw = {"version": 1, "tasks": [], "settings": {"clock": {"theme": "day", "bounds": {"x": 8, "y": 9, "width": 300, "height": 400}}}}
    serialized = validate_state(raw)
    restored = validate_state({"version": 1, "tasks": [], "settings": {"clock": serialized["settings"]["clock"]}})
    assert restored["settings"]["clock"] == serialized["settings"]["clock"]
