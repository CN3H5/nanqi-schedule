"""test_validate_perf.py —— 校验层「规范形状快路径」的等价性与性能护栏。

背景：每次用户操作都会走 `Store.change()` → `persist()` → `check_state_for_write()`
→ `validate_state()`，而后者会对**全部**任务重跑一遍 `clean_task`。800 条计划时
光是重建 dict + 走 `strptime` 就是十几毫秒，可输入本来就是上一次的输出。

`tasks.py` 因此加了一条快路径：`clean_task(item, item)` 在 item 已经是规范形状时
直接返回 item 本身。这个文件守两件事：

  1. **等价**——快路径命中的结果必须与完整路径逐键（含键序）相同；任何一点不规范
     都必须退回完整路径，报错文案与顺序不变。
  2. **性能**——规范状态的整体校验要比「老备份形状」的完整路径快一个量级。

性能断言只用**相对比值**加一个宽松上限：CI 机器的绝对毫秒数不可靠，但「快路径比
完整路径快 3 倍以上」在任何机器上都成立。
"""

from __future__ import annotations

import copy
import json
import time

import pytest

from nanqi.core.state import check_state_for_write, initial_state, validate_state
from nanqi.core.tasks import _is_canonical, clean_task
from nanqi.core.clock import DATE_RE, parse_calendar_date
from nanqi.core.tasks import _valid_date_text

BASE = {
    "id": "task-0001",
    "title": "阶段复盘",
    "date": "2026-11-30",
    "time": "10:00",
    "duration": 60,
    "reminder": 10,
    "category": "work",
    "priority": "normal",
    "notes": "",
    "done": False,
    "createdAt": 1790000000000,
    "updatedAt": 1790000000000,
    "notifiedAt": None,
    "snoozeUntil": None,
}
ALLOWED = frozenset({"work", "study", "life"})

# `clean_task` 的构造顺序，也就是规范形状的键序（快路径要求逐键一致）。
ORDER = (
    "id", "title", "date", "time", "duration", "reminder", "category", "priority",
    "notes", "done", "createdAt", "updatedAt", "kind", "tags", "attachments",
    "notifiedAt", "snoozeUntil", "deliveryState", "seriesId", "seriesIndex",
)


def canonical(**patch) -> dict:
    """一条已经过 clean_task 规范的形状（键序与 clean_task 的构造顺序一致）。

    必须显式按 ORDER 重排：`{**BASE, "kind": ...}` 会把 kind 放到最后，
    那样的键序不是规范形状（原实现重建时会把它排到 updatedAt 之后）。
    """
    values = dict(BASE)
    values.update(patch)
    return {key: values[key] for key in ORDER if key in values}


def legacy_shape(**patch) -> dict:
    """老备份的形状：没有 notifiedAt / snoozeUntil，必须走完整路径。"""
    task = canonical(**patch)
    return {key: value for key, value in task.items()
            if key not in ("notifiedAt", "snoozeUntil")}


def make_state(count: int) -> dict:
    state = initial_state()
    tasks = []
    for index in range(count):
        tasks.append(
            {
                "id": f"task-{index:05d}",
                "title": f"压测计划 {index}",
                "date": f"2026-{(index % 12) + 1:02d}-{(index % 28) + 1:02d}",
                "time": f"{index % 24:02d}:00",
                "duration": 30,
                "reminder": -1,
                "category": ["work", "study", "life"][index % 3],
                "priority": "normal",
                "notes": "备注" * 3,
                "done": False,
                "createdAt": 1700000000000 + index,
                "updatedAt": 1700000000000 + index,
            }
        )
    state["tasks"] = tasks
    return state


# --------------------------------------------------------------------------- 日期快速校验


def test_fast_date_check_matches_parse_calendar_date_everywhere():
    """快路径用整数比较代替 strptime，必须与 parse_calendar_date 逐值等价。"""
    candidates = []
    for year in (0, 1, 4, 100, 400, 1900, 2000, 2024, 2026, 2100, 9999):
        for month in range(0, 14):
            for day in range(0, 33):
                candidates.append(f"{year:04d}-{month:02d}-{day:02d}")
    candidates += [
        "", "2026-1-01", "2026-01-1", "2026-01-01 ", " 2026-01-01", "2026/01/01",
        "2026-01-01T00:00", "２０２６-０１-０１", "abcd-ef-gh", "0000-00-00",
        "2024-02-29", "2023-02-29", "2000-02-29", "1900-02-29",
        "2026-04-31", "2026-12-31", "2026-13-01", "-001-01-01",
    ]
    for text in candidates:
        assert _valid_date_text(text) is (parse_calendar_date(text) is not None), text
    # 非字符串输入一律不合法（原实现 `not isinstance(raw_date, str)` 就先拦下）
    for value in (None, 20260101, 1.5, True, [], {}):
        assert _valid_date_text(value) is False


# --------------------------------------------------------------------------- 快路径命中


def test_canonical_task_is_returned_as_is():
    task = canonical()
    assert clean_task(task, task, categories=ALLOWED) is task
    # 同一份数据被校验多次也不应该被改动
    before = json.dumps(task, ensure_ascii=False)
    for _ in range(3):
        clean_task(task, task, categories=ALLOWED)
    assert json.dumps(task, ensure_ascii=False) == before


def test_canonical_state_output_matches_the_full_path():
    """快路径的结果必须与「强制走完整路径」得到的结果逐键（含键序）相同。"""
    task = canonical(
        kind="review",
        tags=["期中", "数学"],
        attachments=[{"name": "笔记.pdf", "path": "D:/a/b.pdf"}],
        notifiedAt=1790000060000,
        snoozeUntil=1790000120000,
        deliveryState={"schedule": "2026-11-30|10:00|10|60", "stages": ["soon", "early"]},
        seriesId="series-a",
        seriesIndex=0,
    )
    fast = validate_state({"version": 1, "tasks": [task]})["tasks"][0]
    assert fast is task  # 命中快路径：没有重建 dict

    # existing 换成另一个对象（内容相同）就会走完整路径，这就是「重构前」的行为参照。
    slow = clean_task(dict(task), task, categories=ALLOWED)
    slow["updatedAt"] = task["updatedAt"]  # validate_state 会用输入值覆盖，这里还原
    assert json.dumps(slow, ensure_ascii=False) == json.dumps(fast, ensure_ascii=False)


@pytest.mark.parametrize(
    ("patch", "message"),
    [
        ({"title": ""}, "请填写 1–160 字的计划名称"),
        ({"title": "很" * 161}, "请填写 1–160 字的计划名称"),
        ({"date": "2026-02-30"}, "请选择有效日期"),
        ({"date": "2026/11/30"}, "请选择有效日期"),
        ({"time": "24:00"}, "请选择有效时间"),
        ({"duration": True}, "时长须为 15–1440 分钟"),
        ({"duration": 5}, "时长须为 15–1440 分钟"),
        ({"reminder": 2}, "提醒时间不正确"),
        ({"category": "nope"}, "请选择有效分类"),
        ({"kind": "milestone"}, "计划类型不正确"),
        ({"tags": ["很" * 21]}, "单个标签最多 20 字"),
        ({"tags": [f"t{i}" for i in range(11)]}, "标签最多 10 个"),
        ({"tags": "期中"}, "标签格式不正确"),
        ({"attachments": [{"name": "a", "path": " "}]}, "附件路径不正确"),
        ({"seriesId": "series-a"}, "重复计划分组信息无效"),
        ({"seriesIndex": 0}, "重复计划分组信息无效"),
        ({"seriesId": "series-a", "seriesIndex": -1}, "重复计划分组信息无效"),
        ({"seriesId": "series-a", "seriesIndex": "0"}, "重复计划分组信息无效"),
    ],
)
def test_invalid_values_still_report_the_original_error(patch, message):
    """快路径绝不抢答：非法输入必须落到完整路径，报错文案与重构前逐字相同。"""
    task = canonical(**patch)
    with pytest.raises(ValueError) as caught:
        clean_task(task, task, categories=ALLOWED)
    assert str(caught.value) == message


@pytest.mark.parametrize(
    ("patch", "field", "expected"),
    [
        ({"priority": "urgent"}, "priority", "normal"),      # 非法优先级退回 normal
        ({"done": 1}, "done", True),                          # bool() 一次
        ({"notes": 123}, "notes", "123"),                     # str() 一次
        ({"notes": "备" * 6000}, "notes", "备" * 5000),        # 按 UTF-16 码元截断
        ({"createdAt": 1790000000000.0}, "createdAt", 1790000000000),  # int() 一次
        ({"notifiedAt": 0}, "notifiedAt", None),              # `0 or None`
        ({"snoozeUntil": False}, "snoozeUntil", None),
        ({"tags": ["期中", "期中"]}, "tags", ["期中"]),         # 去重
        ({"tags": [" 期中 "]}, "tags", ["期中"]),               # strip
        ({"attachments": [{"path": "D:/a/笔记.pdf"}]}, "attachments",
         [{"name": "笔记.pdf", "path": "D:/a/笔记.pdf"}]),      # 补 basename
    ],
)
def test_repairable_values_are_rebuilt_not_returned(patch, field, expected):
    """需要「修复」的输入不能原样返回，否则修复逻辑就被绕过了。"""
    task = canonical(**patch)
    assert clean_task(task, task, categories=ALLOWED) is not task
    cleaned = clean_task(task, task, categories=ALLOWED)
    assert cleaned[field] == expected


@pytest.mark.parametrize(
    "patch",
    [
        {"createdAt": 0},                     # `int(x) if x > 0 else 0`：0 落在 else 分支，值不变
        {"updatedAt": 1790000000000.0},       # 浮点在这里也只做等值覆盖，不需要重建
        {"notifiedAt": 1790000060000},
        {"done": True},
        {"kind": "schedule"},
        {"tags": ["期中"]},
        {"attachments": [{"name": "a.pdf", "path": "D:/a.pdf"}]},
        {"seriesId": "series-a", "seriesIndex": 3},
    ],
)
def test_values_that_survive_normalisation_keep_the_fast_path(patch):
    task = canonical(**patch)
    assert clean_task(task, task, categories=ALLOWED) is task


def test_extra_or_missing_keys_disable_the_fast_path():
    extra = canonical()
    extra["surprise"] = 1  # 原实现会丢弃未知键，直接返回就会带出去
    assert clean_task(extra, extra, categories=ALLOWED) is not extra

    reordered = {key: BASE[key] for key in reversed(list(BASE))}
    # 键序不同 ⇒ 重建结果的键序会变，所以不能原样返回
    assert clean_task(reordered, reordered, categories=ALLOWED) is not reordered

    missing = canonical()
    del missing["snoozeUntil"]
    assert clean_task(missing, missing, categories=ALLOWED) is not missing


def test_null_kind_is_rebuilt_without_the_key():
    """`kind: null` 不是规范形状：原实现只在 kind 非 null 时才写出这个键。"""
    task = canonical(kind=None)
    cleaned = clean_task(task, task, categories=ALLOWED)
    assert cleaned is not task
    assert "kind" not in cleaned


def test_editing_another_record_never_takes_the_fast_path():
    """existing 不是 source 时要继承 id/createdAt/notifiedAt，不能原样返回。"""
    existing = canonical()
    draft = {**canonical(notes="改个备注"), "id": "another-id"}
    cleaned = clean_task(draft, existing, categories=ALLOWED)
    assert cleaned is not draft
    assert cleaned["id"] == "task-0001"          # id 来自旧记录
    assert cleaned["createdAt"] == BASE["createdAt"]
    assert cleaned["notes"] == "改个备注"


def test_category_ids_can_be_passed_already_expanded():
    """传 frozenset（已展开）与传分类字典列表的结果必须一致。"""
    categories = [
        {"id": "work", "name": "工作", "color": "#6b9b87", "bg": "#e9f3ed", "ink": "#355e4b"},
        {"id": "study", "name": "学习", "color": "#a195b9", "bg": "#f1edf7", "ink": "#6b5784"},
    ]
    task = canonical(category="study")
    assert _is_canonical(task, frozenset({"work", "study"}))
    assert clean_task(task, task, categories=categories) is task
    assert not _is_canonical(canonical(category="life"), frozenset({"work", "study"}))


# --------------------------------------------------------------------------- 性能护栏


def _best_ms(fn, repeat: int = 9) -> float:
    """取多轮里的**最好**成绩：受机器负载影响最小，适合做微基准的回归护栏。"""
    best = float("inf")
    for _ in range(repeat):
        start = time.perf_counter()
        fn()
        best = min(best, (time.perf_counter() - start) * 1000)
    return best


def test_canonical_state_validation_is_far_cheaper_than_the_full_path():
    canonical_state = validate_state(make_state(800))
    legacy_state = make_state(800)  # 缺 notifiedAt/snoozeUntil ⇒ 每条都走完整路径

    fast = _best_ms(lambda: validate_state(canonical_state))
    slow = _best_ms(lambda: validate_state(legacy_state))
    # 机器快慢不影响结论：实测两者约差 3 倍，这里取 2 倍阈值留出抖动余量。
    # 如果哪天快路径被打断（比如有人加了新的键或改了判定），这条会立刻变红。
    assert fast * 2 < slow, f"快路径 {fast:.2f} ms vs 完整路径 {slow:.2f} ms"
    # 宽松的绝对上限（实测约 2.2 ms；这里只防「某次改动把快路径彻底打断」）。
    assert fast < 6.0, f"规范状态校验耗时 {fast:.2f} ms"


def test_check_state_for_write_stays_cheap_on_a_canonical_state():
    state = validate_state(make_state(800))
    # 注意：bench_core 的计时 lambda 里还带一次 copy.deepcopy(state)（本机约 6.5 ms），
    # 那部分不属于校验层，所以这里单测校验本身。
    elapsed = _best_ms(lambda: check_state_for_write(state))
    assert elapsed < 6.0, f"check_state_for_write 校验耗时 {elapsed:.2f} ms"
    # 校验不得改动传入的状态
    before = json.dumps(state, ensure_ascii=False)
    check_state_for_write(state)
    assert json.dumps(state, ensure_ascii=False) == before
