"""test_habits.py —— 习惯打卡（v0.4.0）的数据模型、状态校验与 IPC 用例。"""

from __future__ import annotations

import json

import pytest

from nanqi.core import validate_state
from nanqi.habits import MAX_HABITS, clean_habit, normalize_habits


def habit(**patch):
    base = dict(name="背单词", weekdays=[1, 3, 5])
    base.update(patch)
    return base


# ------------------------------------------------------------------ clean_habit

def test_clean_habit_trims_name_and_sorts_weekdays():
    cleaned = clean_habit(habit(name="  背单词  ", weekdays=[5, 1, 3, 1]))
    assert cleaned["name"] == "背单词"
    assert cleaned["weekdays"] == [1, 3, 5]
    assert cleaned["records"] == {}
    assert cleaned["archived"] is False
    assert cleaned["createdAt"] > 0
    assert cleaned["id"]


def test_clean_habit_records_keep_only_true_dates():
    cleaned = clean_habit(habit(records={"2026-01-02": True, "2026-01-03": False, "2026-01-04": "yes"}))
    assert cleaned["records"] == {"2026-01-02": True}


def test_clean_habit_rejects_bad_name_and_weekdays():
    with pytest.raises(ValueError, match="习惯名称"):
        clean_habit(habit(name="   "))
    with pytest.raises(ValueError, match="习惯名称"):
        clean_habit(habit(name="字" * 41))
    with pytest.raises(ValueError, match="重复日"):
        clean_habit(habit(weekdays=[]))
    with pytest.raises(ValueError, match="重复日"):
        clean_habit(habit(weekdays=[8]))
    with pytest.raises(ValueError, match="重复日"):
        clean_habit(habit(weekdays=[True]))


def test_clean_habit_rejects_invalid_record_dates():
    with pytest.raises(ValueError, match="无效日期"):
        clean_habit(habit(records={"2026-1-2": True}))
    with pytest.raises(ValueError, match="格式不正确"):
        clean_habit(habit(records="2026-01-02"))


def test_clean_habit_edit_inherits_id_created_and_falls_back():
    first = clean_habit(habit(records={"2026-01-02": True}))
    edited = clean_habit({"name": "跑步", "weekdays": [2], "archived": True}, existing=first)
    assert edited["id"] == first["id"]
    assert edited["createdAt"] == first["createdAt"]
    # 没带 records / 没带 weekdays 之外的字段时沿用旧值
    assert edited["records"] == {"2026-01-02": True}
    assert edited["archived"] is True
    # 显式改 records
    retouched = clean_habit({"name": "跑步", "weekdays": [2], "records": {"2026-02-02": True}}, existing=first)
    assert retouched["records"] == {"2026-02-02": True}


# ------------------------------------------------------------------ normalize_habits

def test_normalize_habits_none_and_limit():
    assert normalize_habits(None) == []
    with pytest.raises(ValueError, match="最多"):
        normalize_habits([habit(id=f"h{i}") for i in range(MAX_HABITS + 1)])
    one = normalize_habits([habit(id="h0")])
    assert len(one) == 1
    a = habit(id="aaa")
    b = habit(id="bbb")
    b["id"] = "aaa"
    with pytest.raises(ValueError, match="重复"):
        normalize_habits([a, b])


def test_normalize_habits_missing_id_is_rejected():
    broken = habit(id="abc")
    broken.pop("id")
    with pytest.raises(ValueError, match="ID"):
        normalize_habits([broken])


# ------------------------------------------------------------------ validate_state

def test_validate_state_keeps_habits_and_theme():
    raw = {
        "version": 1,
        "tasks": [],
        "categories": None,
        "habits": [habit(id="h1", records={"2026-01-02": True})],
        "settings": {"theme": "dark"},
        "history": [],
    }
    state = validate_state(raw)
    assert state["habits"][0]["name"] == "背单词"
    assert state["habits"][0]["records"] == {"2026-01-02": True}
    assert state["settings"]["theme"] == "dark"


def test_validate_state_defaults_for_legacy_backup():
    state = validate_state({"version": 1, "tasks": [], "settings": {}})
    assert state["habits"] == []
    assert state["settings"]["theme"] == "system"
    with pytest.raises(ValueError):
        validate_state({"version": 1, "tasks": [], "habits": "nope"})
    with pytest.raises(ValueError):
        validate_state({"version": 1, "tasks": [], "settings": {"theme": "neon"}})


def test_validate_state_accepts_glass_theme():
    """v0.6.0 第四主题：液态玻璃合法；写进备份要原样保留。"""
    state = validate_state({"version": 1, "tasks": [], "settings": {"theme": "glass"}})
    assert state["settings"]["theme"] == "glass"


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


def test_habit_save_create_edit_and_persist(tmp_path):
    bridge, store = bridge_with(tmp_path)
    snap = invoke_ok(bridge, "habit-save", [habit(records={"2026-01-02": True})])
    assert snap["habits"][0]["name"] == "背单词"
    saved_id = snap["habits"][0]["id"]
    assert store.state["habits"][0]["id"] == saved_id
    assert json.loads(store.data_file.read_text(encoding="utf-8"))["habits"][0]["name"] == "背单词"

    edited_snap = invoke_ok(bridge, "habit-save", [{"id": saved_id, "name": "晨跑", "weekdays": [1, 2, 3, 4, 5, 6, 7]}])
    edited = edited_snap["habits"][0]
    assert edited["createdAt"] == snap["habits"][0]["createdAt"]
    assert edited["records"] == {"2026-01-02": True}
    assert [h["name"] for h in store.state["habits"]] == ["晨跑"]


def test_habit_save_boundaries(tmp_path):
    bridge, _ = bridge_with(tmp_path)
    invoke_err(bridge, "habit-save", ["nope"], "格式")
    invoke_err(bridge, "habit-save", [habit(id="missing")], "不存在")
    invoke_err(bridge, "habit-save", [habit(weekdays=None)], "重复日")
    for i in range(MAX_HABITS):
        invoke_ok(bridge, "habit-save", [habit(name=f"习惯{i}")])
    invoke_err(bridge, "habit-save", [habit(name="再来一个")], "最多")


def test_habit_check_and_remove(tmp_path):
    bridge, store = bridge_with(tmp_path)
    snap = invoke_ok(bridge, "habit-save", [habit()])
    habit_id = snap["habits"][0]["id"]
    invoke_ok(bridge, "habit-check", [habit_id, "2026-01-02", True])
    assert store.state["habits"][0]["records"] == {"2026-01-02": True}
    # 重复打卡幂等；取消打卡删除记录
    invoke_ok(bridge, "habit-check", [habit_id, "2026-01-02", True])
    invoke_ok(bridge, "habit-check", [habit_id, "2026-01-02", False])
    assert store.state["habits"][0]["records"] == {}
    invoke_err(bridge, "habit-check", [habit_id, "2099-01-01", True], "未来")
    invoke_err(bridge, "habit-check", [habit_id, "2026-02-30", True], "无效")
    invoke_err(bridge, "habit-check", ["missing", "2026-01-02", True], "不存在")
    invoke_err(bridge, "habit-remove", ["missing"], "不存在")
    invoke_ok(bridge, "habit-remove", [habit_id])
    assert store.state["habits"] == []


def test_failed_habit_write_rolls_back(tmp_path):
    bridge, store = bridge_with(tmp_path)
    snap = invoke_ok(bridge, "habit-save", [habit()])
    habit_id = snap["habits"][0]["id"]
    import copy as _copy

    before = _copy.deepcopy(store.state)
    from pathlib import Path as _Path

    disk = _Path(store.data_file).read_bytes()
    invoke_err(bridge, "habit-check", [habit_id, "2099-01-01", True], "未来")
    assert store.state == before
    assert _Path(store.data_file).read_bytes() == disk


def test_settings_theme_roundtrip(tmp_path):
    bridge, store = bridge_with(tmp_path)
    invoke_ok(bridge, "settings", [{"theme": "dark"}])
    assert store.state["settings"]["theme"] == "dark"
    invoke_err(bridge, "settings", [{"theme": "neon"}], "主题")
    assert store.state["settings"]["theme"] == "dark"
