"""bench_core.py —— 纯 Python 数据层微基准（不需要 Qt、不开窗口）。

量化 Store.change() 一次写入的各个环节，用于重构前后对比：

    python tests/bench_core.py --tasks 800
"""

from __future__ import annotations

import copy
import io
import json
import os
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nanqi.core.state import check_state_for_write, initial_state, validate_state  # noqa: E402
from nanqi.jsjson import dumps as jsdumps  # noqa: E402

TASKS = 800
for index, argument in enumerate(sys.argv):
    if argument == "--tasks" and index + 1 < len(sys.argv):
        TASKS = max(0, int(sys.argv[index + 1]))


def make_raw(count: int) -> dict:
    state = initial_state()
    tasks = []
    for i in range(count):
        day = f"2026-{(i % 12) + 1:02d}-{(i % 28) + 1:02d}"
        tasks.append(
            {
                "id": f"task-{i:05d}",
                "title": f"压测计划 {i}",
                "date": day,
                "time": f"{(i % 24):02d}:00",
                "duration": 30,
                "category": ["work", "study", "life"][i % 3],
                "reminder": -1,
                "priority": "normal",
                "notes": "备注" * 3,
                "done": False,
                "createdAt": 1700000000000 + i,
                "updatedAt": 1700000000000 + i,
            }
        )
    state["tasks"] = tasks
    return state


def timeit(fn, repeat=7) -> float:
    samples = []
    for _ in range(repeat):
        start = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - start) * 1000)
    return statistics.median(samples)


raw = make_raw(TASKS)
state = validate_state(copy.deepcopy(raw))

work = tempfile.mkdtemp(prefix="nanqi-bench-core-")
data_file = Path(work) / "plans.json"
payload = jsdumps(state, indent=2)
data_file.write_text(payload, encoding="utf-8")

print(f"任务数：{len(state['tasks'])}   plans.json 体积：{len(payload) / 1024:.0f} KB")
print()

ops = [
    ("deepcopy(state)", lambda: copy.deepcopy(state)),
    ("validate_state()", lambda: validate_state(copy.deepcopy(raw))),
    ("check_state_for_write()", lambda: check_state_for_write(copy.deepcopy(state))),
    ("jsjson.dumps(indent=2)", lambda: jsdumps(state, indent=2)),
    ("json.dumps(快照)", lambda: json.dumps({**state, "appVersion": "0.7.0"}, ensure_ascii=False, separators=(",", ":"))),
]


def persist_cycle() -> None:
    handle = io.open(str(data_file) + ".tmp", "w", encoding="utf-8", newline="")
    handle.write(jsdumps(state, indent=2))
    handle.close()
    shutil.copyfile(data_file, str(data_file) + ".bak")
    os.replace(str(data_file) + ".tmp", data_file)


ops.append(("persist 落盘（写+备份+改名）", persist_cycle))

results = {}
for label, fn in ops:
    ms = timeit(fn)
    results[label] = ms
    print(f"  {label:<34} {ms:8.2f} ms")

print()
print(f"→ 单次 change() 的 Python 侧合计约 {sum(results.values()):.1f} ms")

shutil.rmtree(work, ignore_errors=True)
