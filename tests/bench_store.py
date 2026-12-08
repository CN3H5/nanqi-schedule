"""bench_store.py —— 端到端测 Store.change()：用户每点一下的真实 Python 开销。

`bench_core.py` 是把各环节拆开单独计时的（而且 persist 那一行用的是它自己的 copyfile，
不是 Store 的真实实现），这个脚本直接打真实代码路径：

    python tests/bench_store.py --tasks 800
"""

from __future__ import annotations

import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TEMP_DATA_DIR = tempfile.mkdtemp(prefix="nanqi-bench-store-")
os.environ.setdefault("NANQI_DATA_DIR", _TEMP_DATA_DIR)

TASKS = 800
for index, argument in enumerate(sys.argv):
    if argument == "--tasks" and index + 1 < len(sys.argv):
        TASKS = max(0, int(sys.argv[index + 1]))

from PySide6.QtCore import QCoreApplication  # noqa: E402

from nanqi.core.state import initial_state  # noqa: E402
from nanqi.store import Store  # noqa: E402

app = QCoreApplication([])
store = Store(data_dir=_TEMP_DATA_DIR, packaged=False)

base = initial_state()
for i in range(TASKS):
    base["tasks"].append(
        {
            "id": f"task-{i:05d}",
            "title": f"压测计划 {i}",
            "date": f"2026-{(i % 12) + 1:02d}-{(i % 28) + 1:02d}",
            "time": f"{(i % 24):02d}:00",
            "duration": 30,
            "reminder": -1,
            "category": ["work", "study", "life"][i % 3],
            "priority": "normal",
            "notes": "备注",
            "done": False,
            "createdAt": 1700000000000 + i,
            "updatedAt": 1700000000000 + i,
        }
    )
store.persist(base)
print(f"任务数 {len(store.state['tasks'])}   plans.json {store.data_file.stat().st_size / 1024:.0f} KB", flush=True)


def toggle(index: int) -> None:
    def mutate(next_state: dict) -> None:
        next_state["tasks"][index]["done"] = not next_state["tasks"][index]["done"]

    store.change(mutate)


# 有监听者（真实窗口一定有）——把广播的序列化也算进去，但不做网络/通道传输
received = {"count": 0, "bytes": 0}


def on_state(payload: str) -> None:
    received["count"] += 1
    received["bytes"] += len(payload)


store.stateChanged.connect(on_state)

for _ in range(5):
    toggle(0)

samples = []
for i in range(20):
    start = time.perf_counter()
    toggle(i)
    samples.append((time.perf_counter() - start) * 1000)

samples.sort()
print(f"  Store.change() 中位 {statistics.median(samples):6.2f} ms   "
      f"最小 {samples[0]:6.2f}   最大 {samples[-1]:6.2f}   广播 {received['count']} 次 "
      f"平均 {received['bytes'] / max(1, received['count']) / 1024:.0f} KB/次", flush=True)
