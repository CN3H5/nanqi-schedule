"""test_jsjson_oracle.py —— 用「参考实现 + 随机样本」钉死序列化输出。

【为什么需要它】
`nanqi/jsjson.py` 是落盘格式的唯一出口，任何性能改写都必须保证输出**逐字节不变**。
单元测试只覆盖了几个固定形状，改写者很容易在「任务片段缓存」「增量拼接」这类
优化里踩到缩进、键序、空容器的边角。这里放一份最朴素、明显正确的参考实现，
再用随机嵌套结构对拍：

    for 每个随机样本: dumps(x) == reference(x)

参考实现故意写得慢而直白（逐字符、无缓存），它就是「旧行为」的化身。
"""

from __future__ import annotations

import math
import random

import pytest

from nanqi.jsjson import dumps

_ESCAPES = {
    '"': '\\"',
    "\\": "\\\\",
    "\b": "\\b",
    "\f": "\\f",
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
}


def _ref_string(value: str) -> str:
    out = ['"']
    for char in value:
        mapped = _ESCAPES.get(char)
        if mapped is not None:
            out.append(mapped)
        elif ord(char) < 0x20:
            out.append("\\u%04x" % ord(char))
        else:
            out.append(char)
    out.append('"')
    return "".join(out)


def _ref_number(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if not math.isfinite(value):
        return "null"
    if value == int(value) and abs(value) < 1e21:
        return str(int(value))
    text = repr(float(value))
    if "e" in text or "E" in text:
        mantissa, _, exponent = text.partition("e")
        return f"{mantissa}e{'+' if not exponent.startswith('-') else '-'}{int(exponent)}"
    return text


def _ref(value, indent, depth=0) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return _ref_string(value)
    if isinstance(value, (int, float)):
        return _ref_number(value)
    if isinstance(value, dict):
        if not value:
            return "{}"
        if indent is None:
            return "{" + ",".join(f"{_ref_string(str(k))}:{_ref(v, None, depth + 1)}" for k, v in value.items()) + "}"
        pad = indent * (depth + 1)
        body = ",\n".join(f"{pad}{_ref_string(str(k))}: {_ref(v, indent, depth + 1)}" for k, v in value.items())
        return "{\n" + body + "\n" + indent * depth + "}"
    if isinstance(value, (list, tuple)):
        if not value:
            return "[]"
        if indent is None:
            return "[" + ",".join(_ref(v, None, depth + 1) for v in value) + "]"
        pad = indent * (depth + 1)
        body = ",\n".join(f"{pad}{_ref(v, indent, depth + 1)}" for v in value)
        return "[\n" + body + "\n" + indent * depth + "]"
    raise TypeError(f"无法按 JSON.stringify 语义序列化：{type(value)!r}")


_ATOMS = [
    None,
    True,
    False,
    0,
    1,
    -7,
    1.0,
    1.5,
    -0.0,
    1e21,
    1234567890123,
    "",
    "abc",
    'say "hi"',
    "back\\slash",
    "line\nbreak\ttab",
    "\x00\x01\x1f",
    "南七日程",
    "完成 ✓ emoji 🍊",
    "a" * 60,
]
_KEYS = ["id", "title", "date", "time", "duration", "done", "备注", "k"]


def _random_value(rng: random.Random, depth: int = 0):
    if depth >= 4 or rng.random() < 0.45:
        return rng.choice(_ATOMS)
    if rng.random() < 0.5:
        return [_random_value(rng, depth + 1) for _ in range(rng.randrange(0, 5))]
    return {
        rng.choice(_KEYS) + (str(rng.randrange(10)) if rng.random() < 0.3 else ""): _random_value(rng, depth + 1)
        for _ in range(rng.randrange(0, 5))
    }


@pytest.mark.parametrize("seed", range(30))
def test_random_structures_match_reference(seed: int) -> None:
    rng = random.Random(seed)
    for _ in range(15):
        value = _random_value(rng)
        assert dumps(value) == _ref(value, None), f"紧凑模式不一致：{value!r}"
        assert dumps(value, indent=2) == _ref(value, "  "), f"缩进模式不一致：{value!r}"


def test_task_list_shaped_like_plans_json_matches_reference() -> None:
    """贴近真实数据形状：一份带 200 个任务的 plans.json 片段。"""
    rng = random.Random(20261129)
    tasks = []
    for index in range(200):
        tasks.append(
            {
                "id": f"0f3d1c6e-1f5a-4a1e-9a3f-{index:012d}",
                "title": rng.choice(["阶段复盘", "线性代数 第3章", '带"引号"的标题', "emoji 🍊"]),
                "date": f"2026-{(index % 12) + 1:02d}-{(index % 28) + 1:02d}",
                "time": f"{index % 24:02d}:{(index * 7) % 60:02d}",
                "duration": 30,
                "reminder": -1,
                "category": ["work", "study", "life"][index % 3],
                "priority": "normal",
                "notes": "备注" * (index % 3),
                "done": index % 4 == 0,
                "createdAt": 1700000000000 + index,
                "updatedAt": 1700000000000 + index,
            }
        )
    value = {"version": 1, "tasks": tasks, "settings": {"sound": True}, "history": []}
    assert dumps(value, indent=2) == _ref(value, "  ")
    assert dumps(value) == _ref(value, None)
