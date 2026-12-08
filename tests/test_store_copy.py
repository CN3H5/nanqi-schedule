"""test_store_copy.py —— `Store.change()` 结构化浅拷贝与备份硬链接的护栏。

这里钉住两条与用户数据安全直接相关的不变量：

1. **换入的副本必须覆盖所有会被就地修改的容器**。mutator 先改任务、习惯、番茄、
   设置、历史，再抛异常时，`store.state` 与磁盘都必须一个字节不变；
2. **`.bak` 仍然是「本次写入之前」的完整内容**，无论它由硬链接还是回退复制产生。
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest

from nanqi.core import clean_task, initial_state, validate_state
from nanqi.core.categories import clean_category
from nanqi.habits import clean_habit
from nanqi.jsjson import dumps
from nanqi.state_copy import copy_state
from nanqi.store import Store


class _Login:
    def get_open_at_login(self) -> bool:
        return False


class _Mail:
    def public(self):
        return None


def _store(data_dir: Path) -> Store:
    return Store(data_dir=str(data_dir), packaged=False, login=_Login(), mail=_Mail())


def _rich_state() -> dict:
    """一份覆盖全部可变容器的状态：任务 / 习惯 / 番茄 / 设置 / 历史。"""
    state = initial_state()
    state["categories"].append(clean_category({"id": "course", "name": "课程"}))
    categories = [c["id"] for c in state["categories"]]
    task = clean_task(
        {
            "title": "结构化拷贝",
            "date": "2030-01-01",
            "time": "09:00",
            "duration": 60,
            "reminder": 30,
            "category": "work",
            "priority": "normal",
            "notes": "备注",
            "kind": "schedule",
            "tags": ["a", "b"],
            "attachments": [{"name": "note.txt", "path": "C:/tmp/note.txt"}],
        },
        categories=categories,
    )
    # deliveryState 的 schedule 必须与当前排期签名一致，否则校验会把它丢掉。
    task["deliveryState"] = {
        "schedule": f"{task['date']}|{task['time']}|{task['reminder']}|{task['duration']}",
        "stages": ["early"],
    }
    state["tasks"] = [task]
    state["habits"] = [
        clean_habit({"name": "背单词", "weekdays": [1, 2], "records": {"2026-01-01": True}})
    ]
    state["pomodoro"]["days"] = {"2026-01-01": 2}
    state["pomodoro"]["active"] = {"kind": "work", "startedAt": 1, "taskId": None}
    state["settings"]["widget"]["bounds"] = {"x": 10, "y": 20, "width": 360, "height": 420}
    state["history"] = [
        {"id": "h1", "taskId": task["id"], "at": 1, "dismissed": False}
    ]
    return validate_state(state)


def test_copy_state_covers_every_mutable_container():
    state = _rich_state()
    copied = copy_state(state)

    assert copied == state
    assert copied is not state
    # 列表与其中的 dict 必须换新；否则 mutator 就地 append 会改到旧状态。
    assert copied["tasks"] is not state["tasks"]
    assert copied["tasks"][0] is not state["tasks"][0]
    assert copied["tasks"][0]["tags"] is not state["tasks"][0]["tags"]
    assert copied["tasks"][0]["attachments"] is not state["tasks"][0]["attachments"]
    assert copied["tasks"][0]["attachments"][0] is not state["tasks"][0]["attachments"][0]
    assert copied["tasks"][0]["deliveryState"] is not state["tasks"][0]["deliveryState"]
    assert copied["tasks"][0]["deliveryState"]["stages"] is not state["tasks"][0]["deliveryState"]["stages"]
    assert copied["habits"][0] is not state["habits"][0]
    assert copied["habits"][0]["weekdays"] is not state["habits"][0]["weekdays"]
    assert copied["habits"][0]["records"] is not state["habits"][0]["records"]
    assert copied["pomodoro"] is not state["pomodoro"]
    assert copied["pomodoro"]["days"] is not state["pomodoro"]["days"]
    assert copied["pomodoro"]["active"] is not state["pomodoro"]["active"]
    assert copied["settings"] is not state["settings"]
    assert copied["settings"]["widget"] is not state["settings"]["widget"]
    assert copied["settings"]["widget"]["bounds"] is not state["settings"]["widget"]["bounds"]
    assert copied["settings"]["reminderRotation"] is not state["settings"]["reminderRotation"]
    assert copied["settings"]["reminderRotation"]["seen"] is not state["settings"]["reminderRotation"]["seen"]
    assert copied["history"] is not state["history"]
    assert copied["history"][0] is not state["history"][0]
    # 键序也必须原样保留：落盘的 plans.json 依赖插入顺序。
    assert dumps(copied, indent=2) == dumps(state, indent=2)


def test_failed_mutator_leaves_state_and_disk_untouched(tmp_path):
    store = _store(tmp_path)
    store.persist(_rich_state())
    before = copy.deepcopy(store.state)
    disk = tmp_path.joinpath("plans.json").read_bytes()
    backup = tmp_path.joinpath("plans.json.bak")
    backup_before = backup.read_bytes() if backup.exists() else None

    def mutate(next_state: dict) -> None:
        task = next_state["tasks"][0]
        task["done"] = True
        task["tags"].append("mutated")
        task["attachments"].append({"name": "x", "path": "C:/tmp/x"})
        task["deliveryState"]["stages"].append("soon")
        next_state["habits"][0]["records"]["2026-01-02"] = True
        next_state["pomodoro"]["days"]["2026-01-02"] = 9
        next_state["settings"]["widget"]["category"] = "study"
        next_state["history"][0]["dismissed"] = True
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        store.change(mutate)

    # 深拷贝语义：不仅内容相等，连容器引用也一个都没被换掉。
    assert store.state == before
    assert tmp_path.joinpath("plans.json").read_bytes() == disk
    if backup_before is not None:
        assert backup.read_bytes() == backup_before


def test_successful_mutation_does_not_touch_old_state_objects(tmp_path):
    store = _store(tmp_path)
    store.persist(_rich_state())
    old = store.state
    old_task = old["tasks"][0]
    old_tags = old_task["tags"]
    old_stages = old_task["deliveryState"]["stages"]
    old_records = old["habits"][0]["records"]
    old_days = old["pomodoro"]["days"]
    old_widget = old["settings"]["widget"]
    old_history = old["history"][0]

    def mutate(next_state: dict) -> None:
        task = next_state["tasks"][0]
        task["done"] = True
        task["tags"].append("done")
        task["deliveryState"]["stages"].append("soon")
        next_state["habits"][0]["records"]["2026-01-02"] = True
        next_state["pomodoro"]["days"]["2026-01-02"] = 1
        next_state["settings"]["widget"]["category"] = "study"
        next_state["history"][0]["dismissed"] = True

    store.change(mutate)

    # 旧对象仍是写入前的内容（说明 mutator 改的是副本，不是共享引用）。
    assert old_task["done"] is False
    assert old_tags == ["a", "b"]
    assert old_stages == ["early"]
    assert old_records == {"2026-01-01": True}
    assert old_days == {"2026-01-01": 2}
    assert old_widget["category"] == "all"
    assert old_history["dismissed"] is False

    # 新状态确实生效。
    assert store.state["tasks"][0]["done"] is True
    assert store.state["tasks"][0] is not old_task
    assert store.state["settings"]["widget"]["category"] == "study"


def test_backup_uses_hardlink_and_keeps_previous_bytes(tmp_path, monkeypatch):
    import nanqi.store as store_module

    calls: list[tuple[str, str]] = []
    real_link = os.link

    def spy_link(src, dst, *args, **kwargs):
        calls.append((str(src), str(dst)))
        return real_link(src, dst, *args, **kwargs)

    monkeypatch.setattr(store_module.os, "link", spy_link)
    store = _store(tmp_path)
    store.change(lambda s: s["tasks"].append(clean_task({
        "title": "第一版", "date": "2030-01-01", "time": "09:00",
        "duration": 60, "reminder": 30, "category": "work",
    })))
    first = tmp_path.joinpath("plans.json").read_bytes()
    store.change(lambda s: s["tasks"][0].update(title="第二版"))

    assert calls, "第二次落盘应该为 .bak 建立硬链接"
    assert tmp_path.joinpath("plans.json.bak").read_bytes() == first
    assert json.loads(tmp_path.joinpath("plans.json").read_text(encoding="utf-8"))["tasks"][0]["title"] == "第二版"


def test_backup_falls_back_to_copy_when_link_is_unavailable(tmp_path, monkeypatch):
    import nanqi.store as store_module

    def no_link(*args, **kwargs):
        raise OSError("hardlink not supported")

    monkeypatch.setattr(store_module.os, "link", no_link)
    store = _store(tmp_path)
    store.change(lambda s: s["tasks"].append(clean_task({
        "title": "第一版", "date": "2030-01-01", "time": "09:00",
        "duration": 60, "reminder": 30, "category": "work",
    })))
    first = tmp_path.joinpath("plans.json").read_bytes()
    store.change(lambda s: s["tasks"][0].update(title="第二版"))

    # 回退路径也必须留下「写入前」的完整内容。
    assert tmp_path.joinpath("plans.json.bak").read_bytes() == first
    assert json.loads(tmp_path.joinpath("plans.json").read_text(encoding="utf-8"))["tasks"][0]["title"] == "第二版"


def test_persisted_bytes_match_jsjson_without_newline_translation(tmp_path):
    store = _store(tmp_path)
    store.change(lambda s: s["tasks"].append(clean_task({
        "title": "字节一致", "date": "2030-01-01", "time": "09:00",
        "duration": 60, "reminder": 30, "category": "work",
    })))
    raw = tmp_path.joinpath("plans.json").read_bytes()
    assert raw == dumps(store.state, indent=2).encode("utf-8")
    assert b"\r\n" not in raw


def test_change_broadcasts_exactly_once_with_full_snapshot(tmp_path):
    store = _store(tmp_path)
    payloads: list[str] = []
    store.stateChanged.connect(payloads.append)

    store.change(lambda s: s["tasks"].append(clean_task({
        "title": "广播", "date": "2030-01-01", "time": "09:00",
        "duration": 60, "reminder": 30, "category": "work",
    })))

    assert len(payloads) == 1
    assert json.loads(payloads[0]) == json.loads(json.dumps(store.snapshot(), ensure_ascii=False))
