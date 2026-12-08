"""test_jsjson_cache.py —— 记录片段缓存的命中与失效。

【为什么单独测】
片段缓存是纯优化，可它一旦「命中」就会直接把缓存里的文本写进 plans.json：
一次错误命中的代价是数据文件内容出错，比慢十几毫秒严重得多。所以这里逐条钉住
两个方向：

  * 必须命中的场景（每次传入新深拷贝，真实 `Store.persist()` 就是这样）；
  * 必须失效的场景（就地改字段、改嵌套列表、换键序、换值类型、换缩进层级）。

对拍对象是「清空缓存后重新算一遍」的结果，也就是改造前的慢路径。
"""

from __future__ import annotations

import copy
import json
import random
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from nanqi import jsjson
from nanqi.jsjson import dumps


def cold(value, indent=None) -> str:
    """清空当前线程的片段缓存后重新序列化（等价于改造前的实现）。"""
    jsjson._fragment_cache().clear()
    return dumps(value, indent=indent)


@pytest.fixture(autouse=True)
def _clean_cache():
    """每个用例都从空缓存开始，免得断言受其它用例留下的片段影响。"""
    jsjson._fragment_cache().clear()
    yield
    jsjson._fragment_cache().clear()


def _task(index: int) -> dict:
    return {
        "id": f"task-{index:05d}",
        "title": f"压测计划 {index}",
        "date": "2026-09-28",
        "duration": 30,
        "done": False,
        "tags": ["复习", "第3章"],
        "notes": "",
    }


def _state(count: int = 40) -> dict:
    return {"version": 1, "tasks": [_task(i) for i in range(count)], "history": []}


def _cache_size() -> int:
    return len(jsjson._cache_local.fragments)


def test_new_deep_copies_hit_the_cache_and_keep_output_identical() -> None:
    """真实写盘路径：`persist()` 每次传进来的是新对象，靠内容判定必须命中。"""
    state = _state()
    expected = cold(state, indent=2)
    assert dumps(state, indent=2) == expected
    warmed = _cache_size()
    assert warmed >= 40  # 每条计划都该有一条片段

    for _ in range(3):
        fresh = copy.deepcopy(state)
        assert dumps(fresh, indent=2) == expected
        # 命中就不会新增条目；条数涨了说明内容比较没生效，等于白缓存。
        assert _cache_size() == warmed


def test_nested_in_place_mutation_invalidates_the_fragment() -> None:
    """就地往 tags 里塞一项：浅拷贝快照查不出来，deepcopy 快照才能查到。"""
    state = _state(3)
    first = dumps(state, indent=2)
    state["tasks"][1]["tags"].append("新增标签")
    assert dumps(state, indent=2) == cold(state, indent=2)
    assert dumps(state, indent=2) != first


def test_scalar_in_place_mutation_invalidates_the_fragment() -> None:
    state = _state(3)
    dumps(state, indent=2)
    state["tasks"][0]["title"] = "改过的标题"
    state["tasks"][0]["duration"] = 45
    assert dumps(state, indent=2) == cold(state, indent=2)


def test_key_order_change_invalidates_the_fragment() -> None:
    """字典 `==` 不区分键序，片段缓存必须自己比一次键序。"""
    first = {"id": "same-id", "a": 1, "b": 2}
    assert dumps(first, indent=2) == cold(first, indent=2)
    reordered = {"id": "same-id", "b": 2, "a": 1}
    assert reordered == first  # 内容相同，顺序不同
    assert dumps(reordered, indent=2) == cold(reordered, indent=2)
    assert dumps(reordered, indent=2) != dumps(first, indent=2)


def test_value_type_change_invalidates_the_fragment() -> None:
    """`True == 1`、`10**21 == 1e21`，但它们的 JSON 文本并不一样。"""
    cases = [
        (0, False, '"v": 0', '"v": false'),
        (1, True, '"v": 1', '"v": true'),
        (10**21, 1e21, '"v": 1000000000000000000000', '"v": 1e+21'),
    ]
    for number, other, number_text, other_text in cases:
        record = {"id": "typed", "v": number}
        cached = dumps(record, indent=2)
        assert number_text in cached
        swapped = {"id": "typed", "v": other}
        assert swapped == record  # 内容相等、类型不同
        text = dumps(swapped, indent=2)
        assert text == cold(swapped, indent=2)
        assert other_text in text


def test_fragments_are_kept_per_depth_and_per_indent() -> None:
    """片段自带缩进，深浅不同的同一份记录不能互相串。"""
    record = _task(7)
    value = {"outer": [{"deeper": [record]}]}
    for indent in (None, 0, 1, 2, 4):
        text = dumps(value, indent=indent)
        assert text == cold(value, indent=indent)
        # 再算一遍（这次会命中缓存），结果必须一样
        assert dumps(value, indent=indent) == text


def test_compact_mode_is_cached_too() -> None:
    state = _state(20)
    expected = cold(state)
    assert dumps(state) == expected
    warmed = _cache_size()
    for _ in range(2):
        assert dumps(copy.deepcopy(state)) == expected
        assert _cache_size() == warmed


def test_cache_size_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jsjson, "_CACHE_LIMIT", 16)
    expected = {index: cold(_task(index), indent=2) for index in range(64)}
    for index, text in expected.items():
        assert dumps(_task(index), indent=2) == text
        assert _cache_size() <= 16


def test_saving_maximum_task_count_reuses_unchanged_fragments(monkeypatch: pytest.MonkeyPatch) -> None:
    from nanqi.core.state import MAX_TASKS

    state = _state(MAX_TASKS)
    dumps(state, indent=2)
    writes = []
    original = jsjson._dump_dict

    def count_task_write(record, indent, depth, cache):
        if record.get("id", "").startswith("task-"):
            writes.append(record["id"])
        return original(record, indent, depth, cache)

    monkeypatch.setattr(jsjson, "_dump_dict", count_task_write)
    changed = state["tasks"][MAX_TASKS // 2]
    changed["done"] = True
    assert json.loads(dumps(state, indent=2)) == state
    assert writes == [changed["id"]]


def test_replaced_tasks_do_not_evict_frequently_saved_fragments(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(jsjson, "_CACHE_LIMIT", 5)
    state = _state(4)
    stable = state["tasks"][:3]
    dumps(state, indent=2)
    writes = []
    original = jsjson._dump_dict

    def count_task_write(record, indent, depth, cache):
        if "id" in record:
            writes.append(record["id"])
        return original(record, indent, depth, cache)

    monkeypatch.setattr(jsjson, "_dump_dict", count_task_write)
    replacements = [_task(index) for index in range(4, 10)]
    for replacement in replacements:
        state["tasks"] = [*stable, replacement]
        assert json.loads(dumps(state, indent=2)) == state
    assert writes == [task["id"] for task in replacements]


def test_unserializable_value_does_not_poison_the_cache() -> None:
    bad = {"id": "poison", "v": object()}
    with pytest.raises(TypeError):
        dumps(bad, indent=2)
    assert _cache_size() == 0
    good = {"id": "poison", "v": 1}
    assert dumps(good, indent=2) == cold(good, indent=2)


def test_threads_keep_separate_caches_and_stay_correct() -> None:
    """工作线程各用各的缓存：同一个 id、不同内容、并发序列化不能互相污染。"""
    results: list[str] = []
    sizes: list[int] = []
    errors: list[BaseException] = []
    barrier = threading.Barrier(2)

    def worker(title: str) -> None:
        try:
            record = {"id": "shared-id", "title": title, "done": False}
            expected = dumps(copy.deepcopy(record), indent=2)  # 先灌满本线程的缓存
            barrier.wait()
            for _ in range(50):
                assert dumps(copy.deepcopy(record), indent=2) == expected
            results.append(dumps(record, indent=2))
            sizes.append(_cache_size())
        except BaseException as error:  # noqa: BLE001 - 线程里的异常要带回主线程
            errors.append(error)

    threads = [threading.Thread(target=worker, args=(title,)) for title in ("甲", "乙")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not errors
    assert sorted(results) == sorted(
        ['{\n  "id": "shared-id",\n  "title": "甲",\n  "done": false\n}',
         '{\n  "id": "shared-id",\n  "title": "乙",\n  "done": false\n}']
    )
    # 两条线程各只攒下自己的一条片段；主线程一条也没有。
    assert sizes == [1, 1]
    assert _cache_size() == 0


def test_cached_output_still_round_trips_through_json() -> None:
    """缓存命中后的文本必须仍是合法 JSON，且读回来等于原对象。"""
    state = _state(5)
    dumps(state, indent=2)
    fresh = copy.deepcopy(state)
    assert json.loads(dumps(fresh, indent=2)) == fresh


def test_random_mutation_sequences_never_reuse_a_stale_fragment() -> None:
    """随机就地改动后，缓存路径必须与「清空缓存重算」逐字一致。

    这是最贴近真实编辑的一段：同一个 dict 对象在多次保存之间被反复就地改
    （改标量、往列表里塞、删键、加键、换键序、把 0 换成 False），只要有一次
    命中错了，就会把上一条计划的内容写进 plans.json。
    """
    rng = random.Random(20261129)
    keys = ["id", "title", "done", "tags", "count", "note"]
    state = {
        "version": 1,
        "tasks": [
            {
                "id": f"task-{index:03d}",
                "title": f"计划 {index}",
                "done": False,
                "tags": ["a"],
                "count": index,
                "note": "",
            }
            for index in range(6)
        ],
        "settings": {"sound": True},
    }
    dumps(state, indent=2)  # 先让缓存灌满

    # 参照值在另一个线程里算：线程各有缓存，`cold` 清的是那条线程的缓存，
    # 主线程的片段才会跨迭代留住——不然每次断言都把缓存清空，等于没测缓存。
    with ThreadPoolExecutor(max_workers=1) as pool:

        def reference(value, indent=None) -> str:
            return pool.submit(cold, value, indent).result()

        for _ in range(200):
            task = rng.choice(state["tasks"])
            action = rng.randrange(8)
            if action == 0:
                task["title"] = f"改标题 {rng.randrange(5)}"
            elif action == 1:
                task.setdefault("tags", []).append(str(rng.randrange(9)))
            elif action == 2:
                task["done"] = not task["done"]
            elif action == 3:
                task["count"] = rng.choice([0, 1, True, False, 1.0, 10**21, 1e21, None])
            elif action == 4:
                task.pop(rng.choice(keys), None)
                task.setdefault("id", f"task-{rng.randrange(6):03d}")
            elif action == 5:
                if "note" not in task:
                    task["note"] = "补一个字段"
            elif action == 6:
                # 换键序：内容不变，顺序变了
                items = list(task.items())
                rng.shuffle(items)
                task.clear()
                task.update(items)
            else:
                state["tasks"].append(dict(task, id=f"task-{rng.randrange(1000):03d}"))

            assert dumps(state, indent=2) == reference(state, 2)
            assert dumps(state) == reference(state)

