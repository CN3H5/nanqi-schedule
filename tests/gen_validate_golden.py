"""gen_validate_golden.py —— 生成 validate_state 的行为黄金语料（开发时一次性使用）。

重构 `nanqi/core/state.py` / `tasks.py` 前先跑本脚本，把当前实现的「输入 → 输出或报错文案」
固化成 tests/fixtures/validate_golden.json，再由 test_validate_golden.py 回放对照。

    python tests\\gen_validate_golden.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from nanqi.core.state import initial_state, validate_state  # noqa: E402

# 固定时钟：clean_task/normalize_habit 会给缺失的 createdAt 填 now_ms()，
# 不钉住的话每次生成的语料都不同，回放对照就没有意义了。
FIXED_NOW = 1790000000000

import nanqi.core.tasks as _tasks  # noqa: E402
import nanqi.habits as _habits  # noqa: E402

_tasks.now_ms = lambda: FIXED_NOW
_habits.now_ms = lambda: FIXED_NOW

FIXTURE = ROOT / "tests" / "fixtures" / "validate_golden.json"


def _task(**overrides) -> dict:
    base = {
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
    }
    base.update(overrides)
    return base


def _state(**overrides) -> dict:
    state = initial_state()
    state.update(overrides)
    return state


CASES: dict[str, object] = {
    "初始状态": _state(),
    "单个计划": _state(tasks=[_task()]),
    "带标签与附件": _state(
        tasks=[
            _task(
                tags=["复习", "数学", "复习"],
                attachments=[{"name": "笔记.pdf", "path": "D:/a/b.pdf"}, {"path": "D:\\c\\d.txt"}],
                kind="plan",
            )
        ]
    ),
    "三种类型": _state(
        tasks=[
            _task(id="t-1", kind="schedule"),
            _task(id="t-2", kind="plan"),
            _task(id="t-3", kind="review"),
        ]
    ),
    "优先级与已完成": _state(
        tasks=[
            _task(id="t-1", priority="high", done=True),
            _task(id="t-2", priority="low"),
            _task(id="t-3", priority="urgent"),
        ]
    ),
    "提醒状态保留": _state(
        tasks=[_task(notifiedAt=1790000000000, snoozeUntil=1790000060000, deliveryState={"schedule": "2026-11-30|10:00|10|60", "stages": ["soon", "early", "soon"]})]
    ),
    "跨天时长": _state(tasks=[_task(time="23:30", duration=1440)]),
    "自定义分类": _state(
        categories=[
            {"id": "work", "name": "工作", "color": "#111111", "bg": "#eeeeee", "ink": "#222222"},
            {"id": "custom-1", "name": "健身 / 身体", "color": "#333333", "bg": "#fafafa", "ink": "#444444"},
        ],
        tasks=[_task(id="t-1", category="custom-1")],
    ),
    "重复分组": _state(
        tasks=[
            _task(id="t-1", seriesId="series-a", seriesIndex=0),
            _task(id="t-2", seriesId="series-a", seriesIndex=1),
        ]
    ),
    "习惯与番茄": _state(
        habits=[{"id": "h1", "name": "背单词", "weekdays": [1, 2, 3, 4, 5], "records": {"2026-11-29": True}, "archived": False}],
        pomodoro={"config": {"duration": 30}, "days": {"2026-11-29": 3}, "tasks": {"2026-11-29": {"task-0001": 2}}, "active": None},
    ),
    "主题与设置": _state(
        settings={
            "sound": False,
            "popup": False,
            "theme": "glass",
            "widget": {"enabled": True, "bounds": {"x": -12, "y": 44, "width": 410, "height": 650}},
            "reminderRotation": {"index": 5, "date": "2026-11-29"},
            "weather": {"enabled": True, "lat": 31.82, "lon": 117.22},
        }
    ),
    "历史裁剪": _state(
        history=[{"id": f"h-{i}", "taskId": "t-1", "at": 1790000000000 + i, "dismissed": i % 2 == 0} for i in range(400)]
    ),
    "历史含脏条目": _state(history=[{"id": "h1"}, {"id": 2, "taskId": "t", "at": 1}, {"id": "h2", "taskId": "t", "at": "x"}]),
    "浮点时间戳": _state(tasks=[_task(createdAt=1790000000000.0, updatedAt=1.5e12)]),
    "缺省可选字段": _state(tasks=[{"id": "t-9", "title": "最简", "date": "2026-01-01", "time": "08:00", "duration": 15, "reminder": -1, "category": "life"}]),
    "空备注与超长备注": _state(tasks=[_task(id="t-1"), _task(id="t-2", notes="备" * 6000)]),
    # ── 非法输入：必须报出与旧实现完全相同的文案 ──
    "非字典": [],
    "版本不对": {"version": 2, "tasks": []},
    "版本是布尔": {"version": True, "tasks": []},
    "任务不是列表": {"version": 1, "tasks": {}},
    "标题为空": _state(tasks=[_task(title="   ")]),
    "标题超长": _state(tasks=[_task(title="题" * 200)]),
    "日期非法": _state(tasks=[_task(date="2026-02-30")]),
    "日期格式错": _state(tasks=[_task(date="2026/02/01")]),
    "时间非法": _state(tasks=[_task(time="25:00")]),
    "时长越界": _state(tasks=[_task(duration=10)]),
    "时长非整数": _state(tasks=[_task(duration="60")]),
    "提醒值非法": _state(tasks=[_task(reminder=7)]),
    "分类不存在": _state(tasks=[_task(category="nope")]),
    "重复 ID": _state(tasks=[_task(id="same"), _task(id="same")]),
    "ID 含非法字符": _state(tasks=[_task(id="有中文")]),
    "标签超量": _state(tasks=[_task(tags=[f"t{i}" for i in range(15)])]),
    "标签超长": _state(tasks=[_task(tags=["标" * 30])]),
    "主题非法": _state(settings={"theme": "neon"}),
    "番茄计划脏日期": _state(pomodoro={"days": {}, "tasks": {"2026/01/01": {}}}),
    "番茄计划脏计数": _state(pomodoro={"days": {}, "tasks": {"2026-01-01": {"t-1": -1}}}),
    "分类超量": _state(categories=[{"id": f"c{i}", "name": f"分类{i}", "color": "#000000", "bg": "#ffffff", "ink": "#000000"} for i in range(25)]),
    "提醒状态非法": _state(tasks=[_task(notifiedAt=-5)]),
}


def main() -> None:
    records = []
    for name, payload in CASES.items():
        try:
            records.append({"name": name, "input": payload, "output": validate_state(json.loads(json.dumps(payload)))})
        except ValueError as error:
            records.append({"name": name, "input": payload, "error": str(error)})
    FIXTURE.parent.mkdir(parents=True, exist_ok=True)
    FIXTURE.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"写入 {FIXTURE}（{len(records)} 条）")
    for record in records:
        status = "ERROR " + record["error"] if "error" in record else "OK"
        print(f"  {record['name']:<16} {status}")


if __name__ == "__main__":
    main()
