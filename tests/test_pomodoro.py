"""test_pomodoro.py —— 番茄专注（v0.5.0）的数据模型、状态校验与 IPC 用例。"""

from __future__ import annotations

import copy
import json
from datetime import date, datetime, timedelta

import pytest

from nanqi.core import validate_state
from nanqi.pomodoro import (
    DEFAULT_POMODORO_CONFIG,
    MAX_POMODORO_DAYS,
    MAX_POMODORO_TASKS,
    clean_pomodoro_active,
    clean_pomodoro_config,
    log_task_session,
    log_work_session,
    normalize_pomodoro,
    normalize_pomodoro_days,
    normalize_pomodoro_task_days,
)


def today_key() -> str:
    return datetime.now().strftime("%Y-%m-%d")


# ------------------------------------------------------------------ config

def test_clean_pomodoro_config_defaults_and_partial_update():
    assert clean_pomodoro_config(None) == DEFAULT_POMODORO_CONFIG
    merged = clean_pomodoro_config({"duration": 50, "autoStart": True}, existing={"duration": 25, "shortRest": 10})
    assert merged["duration"] == 50
    assert merged["shortRest"] == 10
    assert merged["autoStart"] is True
    assert merged["longRest"] == DEFAULT_POMODORO_CONFIG["longRest"]


@pytest.mark.parametrize(
    "patch,match",
    [
        ({"duration": 0}, "番茄时长"),
        ({"duration": 181}, "番茄时长"),
        ({"shortRest": 61}, "短休息"),
        ({"longRest": 121}, "长休息"),
        ({"longRestInterval": 1}, "长休息间隔"),
        ({"dailyGoal": 51}, "每日目标"),
        ({"duration": "25"}, "番茄时长"),
        ({"duration": True}, "番茄时长"),
        ({"autoStart": "yes"}, "开关"),
    ],
)
def test_clean_pomodoro_config_rejects_bad_values(patch, match):
    with pytest.raises(ValueError, match=match):
        clean_pomodoro_config(patch)


def test_clean_pomodoro_config_rejects_non_dict():
    with pytest.raises(ValueError, match="格式"):
        clean_pomodoro_config("25")


# ------------------------------------------------------------------ days / active

def test_normalize_pomodoro_days():
    assert normalize_pomodoro_days(None) == {}
    assert normalize_pomodoro_days({"2026-01-02": 3, "2026-01-03": 0}) == {"2026-01-02": 3, "2026-01-03": 0}
    with pytest.raises(ValueError, match="无效日期"):
        normalize_pomodoro_days({"2026-1-2": 1})
    with pytest.raises(ValueError, match="无效计数"):
        normalize_pomodoro_days({"2026-01-02": -1})
    with pytest.raises(ValueError, match="无效计数"):
        normalize_pomodoro_days({"2026-01-02": True})
    with pytest.raises(ValueError, match="格式"):
        normalize_pomodoro_days([1, 2])
    full = {f"2026-01-{d:02d}": 1 for d in range(1, 29)}
    assert len(normalize_pomodoro_days(full)) == 28
    # 用逐日递增的真实合法日期构造超上限
    big: dict[str, int] = {}
    day = date(1999, 1, 1)
    for _ in range(MAX_POMODORO_DAYS + 1):
        big[day.isoformat()] = 1
        day = day + timedelta(days=1)
    with pytest.raises(ValueError, match="上限"):
        normalize_pomodoro_days(big)


def test_clean_pomodoro_active():
    assert clean_pomodoro_active(None) is None
    active = clean_pomodoro_active({"kind": "work", "startedAt": 1000.0, "taskId": "t1"})
    assert active == {"kind": "work", "startedAt": 1000, "taskId": "t1"}
    assert clean_pomodoro_active({"kind": "long", "startedAt": 5})["taskId"] is None
    for bad, match in [
        ({"kind": "pause", "startedAt": 1}, "类型无效"),
        ({"kind": "work", "startedAt": -1}, "开始时间"),
        ({"kind": "work", "startedAt": "1"}, "开始时间"),
        ({"kind": "work", "startedAt": 1, "taskId": ""}, "关联的计划"),
        ("work", "格式"),
    ]:
        with pytest.raises(ValueError, match=match):
            clean_pomodoro_active(bad)


def test_log_work_session_increments():
    state: dict = {"pomodoro": {"days": {today_key(): 2}}}
    log_work_session(state, today_key())
    assert state["pomodoro"]["days"][today_key()] == 3
    log_work_session(state, "2026-01-02")
    assert state["pomodoro"]["days"]["2026-01-02"] == 1


def test_log_task_session_increments_per_task():
    state: dict = {"pomodoro": {}}
    log_task_session(state, today_key(), "t-1")
    log_task_session(state, today_key(), "t-1")
    log_task_session(state, today_key(), "t-2")
    days = state["pomodoro"]["tasks"][today_key()]
    assert days["t-1"] == 2 and days["t-2"] == 1


def test_normalize_pomodoro_task_days_roundtrip_and_guards():
    assert normalize_pomodoro_task_days(None) == {}
    merged = normalize_pomodoro_task_days({"2026-01-02": {"t-1": 2, "t-2": 0}})
    assert merged == {"2026-01-02": {"t-1": 2, "t-2": 0}}
    for bad, match in [
        ("x", "格式不正确"),
        ({20260102: {"t-1": 1}}, "无效日期"),
        ({"2026-01-02": []}, "无效条目"),
        ({"2026-01-02": {"": 1}}, "无效计划"),
        ({"2026-01-02": {"t-1": -1}}, "无效计数"),
        ({"2026-01-02": {str(i): 1 for i in range(MAX_POMODORO_TASKS + 1)}}, "无效条目"),
    ]:
        with pytest.raises(ValueError, match=match):
            normalize_pomodoro_task_days(bad)


# ------------------------------------------------------------------ normalize / validate_state

def test_normalize_pomodoro_full_shape():
    merged = normalize_pomodoro({
        "config": {"duration": 30},
        "days": {"2026-01-02": 2},
        "active": {"kind": "short", "startedAt": 99},
    })
    assert merged["config"]["duration"] == 30
    assert merged["config"]["dailyGoal"] == 0
    assert merged["days"] == {"2026-01-02": 2}
    assert merged["active"]["kind"] == "short"
    assert merged["tasks"] == {}
    assert normalize_pomodoro(None) == {
        "config": DEFAULT_POMODORO_CONFIG,
        "days": {},
        "tasks": {},
        "active": None,
    }
    with pytest.raises(ValueError, match="番茄"):
        normalize_pomodoro("x")


def test_validate_state_keeps_pomodoro_and_defaults():
    raw = {
        "version": 1,
        "tasks": [],
        "pomodoro": {"days": {"2026-01-02": 4}, "active": {"kind": "work", "startedAt": 10}},
        "settings": {},
    }
    state = validate_state(raw)
    assert state["pomodoro"]["days"] == {"2026-01-02": 4}
    assert state["pomodoro"]["active"]["kind"] == "work"
    assert state["pomodoro"]["config"]["duration"] == 25

    legacy = validate_state({"version": 1, "tasks": [], "settings": {}})
    assert legacy["pomodoro"] == {
        "config": DEFAULT_POMODORO_CONFIG,
        "days": {},
        "tasks": {},
        "active": None,
    }

    with pytest.raises(ValueError):
        validate_state({"version": 1, "tasks": [], "pomodoro": {"days": {"bad": 1}}})


# ------------------------------------------------------------------ IPC

def bridge_with(tmp_path):
    from nanqi.bridge import Bridge
    from nanqi.store import Store

    store = Store(data_dir=str(tmp_path), packaged=False)
    return Bridge(store, object()), store


def invoke_ok(bridge, name, args):
    response = json.loads(bridge.invoke(name, json.dumps(args)))
    assert response["ok"] is True, response
    return response["value"]


def invoke_err(bridge, name, args, match):
    response = json.loads(bridge.invoke(name, json.dumps(args)))
    assert response["ok"] is False, response
    assert match in response["error"]


def test_pomodoro_config_ipc_roundtrip(tmp_path):
    bridge, store = bridge_with(tmp_path)
    snap = invoke_ok(bridge, "pomodoro-config", [{"duration": 45, "dailyGoal": 8, "autoStart": True}])
    config = snap["pomodoro"]["config"]
    assert config["duration"] == 45
    assert config["dailyGoal"] == 8
    assert config["autoStart"] is True
    assert json.loads(store.data_file.read_text(encoding="utf-8"))["pomodoro"]["config"]["duration"] == 45
    invoke_err(bridge, "pomodoro-config", [{"duration": 999}], "番茄时长")
    # 失败后配置原样
    assert store.state["pomodoro"]["config"]["duration"] == 45


def test_pomodoro_start_complete_cycle(tmp_path):
    bridge, store = bridge_with(tmp_path)
    task = invoke_ok(bridge, "save-task", [{"title": "写报告", "date": today_key(), "time": "09:00", "duration": 60, "reminder": -1, "priority": "normal", "category": "work"}, 1])
    task_id = task["tasks"][0]["id"]

    snap = invoke_ok(bridge, "pomodoro-start", ["work", task_id])
    active = snap["pomodoro"]["active"]
    assert active["kind"] == "work"
    assert active["taskId"] == task_id
    assert active["startedAt"] > 0

    # 已有进行中的会话时不能再开新的
    invoke_err(bridge, "pomodoro-start", ["short"], "进行中")
    # 关联不存在的计划被拒绝
    invoke_err(bridge, "pomodoro-start", ["work", "missing"], "不存在")

    snap = invoke_ok(bridge, "pomodoro-complete", [])
    assert snap["pomodoro"]["active"] is None
    assert snap["pomodoro"]["days"][today_key()] == 1
    assert store.state["pomodoro"]["days"][today_key()] == 1

    # 没有会话时完成/放弃都报错
    invoke_err(bridge, "pomodoro-complete", [], "没有进行中")
    invoke_err(bridge, "pomodoro-cancel", [], "没有进行中")

    # 休息完成不计数
    invoke_ok(bridge, "pomodoro-start", ["short"])
    snap = invoke_ok(bridge, "pomodoro-complete", [])
    assert snap["pomodoro"]["days"][today_key()] == 1


def test_pomodoro_cancel_and_start_validation(tmp_path):
    bridge, _ = bridge_with(tmp_path)
    invoke_err(bridge, "pomodoro-start", ["pause"], "类型无效")
    invoke_ok(bridge, "pomodoro-start", ["work"])
    snap = invoke_ok(bridge, "pomodoro-cancel", [])
    assert snap["pomodoro"]["active"] is None
    assert snap["pomodoro"]["days"] == {}


def test_failed_pomodoro_write_rolls_back(tmp_path):
    bridge, store = bridge_with(tmp_path)
    invoke_ok(bridge, "pomodoro-start", ["work"])
    before = copy.deepcopy(store.state)
    disk_before = store.data_file.read_bytes()

    invoke_err(bridge, "pomodoro-start", ["work", "missing-task"], "不存在")

    assert store.state == before
    assert store.data_file.read_bytes() == disk_before
