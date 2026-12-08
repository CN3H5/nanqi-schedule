"""test_validate_golden.py —— 回放 validate_state 的行为黄金语料。

`tests/fixtures/validate_golden.json` 由 `tests/gen_validate_golden.py` 在重构**之前**
用旧实现生成，记录了每份输入经 `validate_state` 处理后的**完整输出**或**报错文案**。

任何对校验层（`nanqi/core/state.py`、`nanqi/core/tasks.py`）的性能改写都必须让这里
逐条通过：输出的键、键序、每个字段的值，以及非法输入抛出的那句中文，一个字都不许变。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import nanqi.core.tasks as _tasks
import nanqi.habits as _habits
from nanqi.core.state import validate_state

# 与 gen_validate_golden.py 相同的固定时钟：调用方缺 createdAt 时补 now_ms()，
# 不钉住就会每次跑出不一样的时间戳。
FIXED_NOW = 1790000000000
_tasks.now_ms = lambda: FIXED_NOW
_habits.now_ms = lambda: FIXED_NOW

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "validate_golden.json"
CASES = json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_matches_recorded_behaviour(case: dict) -> None:
    payload = json.loads(json.dumps(case["input"]))
    if "error" in case:
        with pytest.raises(ValueError) as caught:
            validate_state(payload)
        assert str(caught.value) == case["error"]
        return
    result = validate_state(payload)
    # 逐键比对（dict 顺序也在比较范围内，等于钉住了输出结构）
    assert json.dumps(result, ensure_ascii=False, sort_keys=False) == json.dumps(
        case["output"], ensure_ascii=False, sort_keys=False
    )
