"""jsjson.py —— 与 JavaScript `JSON.stringify` 行为一致的序列化。

【为什么要自己写一个】
南七日程原来的数据文件由 Electron 用 `JSON.stringify(state, null, 2)` 写出，
重复计划的确认令牌用 `JSON.stringify({...})` 做 SHA-256。Python 自带的
`json.dumps` 有三处不一样：

  1. 浮点数：JS 把 `1.0` 写成 `1`，Python 写成 `1.0`；
  2. 默认 `ensure_ascii=True` 会把中文转成 `\\uXXXX`；
  3. 分隔符与空容器的写法在缩进模式下需要逐字对齐。

本项目要让 Python 版和 Electron 版**共用同一个 `plans.json`**（互相可读、
可回退、可迁移），所以这里按 ECMAScript 的规则实现一个最小序列化器：
数字、字符串转义、`true/false/null`、以及 `stringify(value, null, 2)` 的
缩进格式全部对齐。字典保持插入顺序，因此键顺序与 JS 对象一致。

【为什么要缓存「记录片段」】
`Store.persist()` 每次保存都要把整份状态重新序列化（800 项约 300 KB、
耗时十几毫秒），可两次保存之间通常只有一两项计划真的变了。于是给这种
「记录型字典」（带字符串 `id` 的那种）按 `id` 缓存已经缩进好的文本片段：
命中时只做几次 C 层比较，省掉上百次 `js_string` / `js_number` 调用。

缓存必须按**内容**判定，不能认对象身份：`persist` 拿到的是 `deepcopy` 出来的
新对象，每次保存地址都不同，按 `id()` 做键永远不会命中。因此命中条件是

  * 键顺序一致 —— `tuple(当前)` 与缓存时记下的键序列相等（JSON 输出对键序敏感，
    字典 `==` 本身不敏感，所以键序要单独比一次）；
  * 值类型一致 —— `True == 1`、`10**21 == 1e21` 在 Python 里都成立，但文本是
    `true` / `1`、`1000…` / `1e+21`，所以类型也要比一次；
  * 内容相等 —— `当前 == 快照`，快照是一份**独立**的拷贝（见 `_snapshot`）。

片段里带着缩进前缀，同一段内容在不同层级的缩进不同，所以缓存键必须带上
`(indent, depth)`。缓存按线程隔离（`threading.local`）：邮件 / LLM 的工作线程
也会用到 `dumps`，各用各的字典就完全不需要加锁。
"""

from __future__ import annotations

import math
import threading
from collections import OrderedDict
from copy import deepcopy
from json.encoder import encode_basestring
from typing import Any

__all__ = ["dumps", "js_number", "js_string"]

# 片段缓存要容纳 10000 项计划、提醒历史和其他记录。容量小于计划数时，
# 按文件顺序写入会逐个淘汰下一条要读取的片段，使连续保存几乎没有命中。
_CACHE_LIMIT = 12000
# 只含这些类型的记录，浅拷贝快照就能完整代表它的内容（值都不可变）；
# 含列表/字典的记录必须用 deepcopy，否则「就地往 tags 里塞一个」查不出来。
_ATOMIC_TYPES = frozenset({str, int, float, bool, type(None)})
_cache_local = threading.local()


def js_string(value: str) -> str:
    """转义 JSON 字符串；CPython 的编码器保留非 ASCII 字符。"""
    return encode_basestring(value)


def js_number(value: Any) -> str:
    """按 ECMAScript 的 Number::toString 规则输出数字。

    JS 只区分「整数」和「浮点」两种 IEEE-754 表示，`1.0` 打印为 `1`。
    NaN 与 Infinity 在 JSON.stringify 中会变成 `null`。
    """
    if isinstance(value, bool):  # bool 是 int 的子类，必须先拦下
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if not math.isfinite(value):
        return "null"
    if value == int(value) and abs(value) < 1e21:
        return str(int(value))
    text = repr(float(value))
    if "e" in text or "E" in text:
        # JS 用 e+21 这样的形式；Python 的 repr 已经足够接近，去掉多余的 0
        mantissa, _, exponent = text.partition("e")
        sign = "+" if not exponent.startswith("-") else "-"
        return f"{mantissa}e{sign}{int(exponent)}"
    return text


def _key_text(key: Any) -> str:
    """对象键的文本形式：JS 会把非字符串键转成字符串再序列化。"""
    return js_string(key if type(key) is str else str(key))


def _fragment_cache() -> OrderedDict:
    """当前线程的片段缓存；工作线程各有一份，因此不需要锁。"""
    cache = getattr(_cache_local, "fragments", None)
    if cache is None:
        cache = OrderedDict()
        _cache_local.fragments = cache
    return cache


def _snapshot(value: dict, value_types: tuple) -> dict | None:
    """给一个记录字典拍一份不影响原对象的快照，用于日后的相等判断。

    快照必须独立于原对象：`persist` 落盘后 `state` 就是刚序列化的那个对象，
    之后再就地改字段是很自然的写法，如果快照和它共享嵌套容器，比较就会
    「看起来没变」而返回过期文本。全标量的记录浅拷贝即可（值不可变，
    浅拷贝等价于内容快照）；含容器的才值得付 deepcopy 的代价。
    """
    try:
        if _ATOMIC_TYPES.issuperset(value_types):
            return dict(value)
        return deepcopy(value)
    except Exception:  # deepcopy 处理不了的对象：宁可不算缓存，也不能算错
        return None


def _remember(cache: OrderedDict, key: tuple, value: dict, value_types: tuple, text: str) -> None:
    """把一条记录片段记进缓存，超出上限时淘汰最久未使用的一条。

    除了内容快照，还记下键序列与每个值的类型：`==` 在 Python 里跨类型成立
    （`True == 1`、`10**21 == 1e21`），可它们的 JSON 文本并不一样
    （`true` / `1`、`1000…` / `1e+21`），只比内容会给出错的片段。
    """
    snapshot = _snapshot(value, value_types)
    if snapshot is None:
        return
    cache[key] = (tuple(value), value_types, snapshot, text)
    cache.move_to_end(key)
    if len(cache) > _CACHE_LIMIT:
        cache.popitem(last=False)


def _dump_dict(value: dict, indent: str | None, depth: int, cache: OrderedDict) -> str:
    """字典的完整文本（含内层缩进，不含所在行的前缀缩进）。"""
    if indent is None:
        inner = ",".join(
            [
                f"{_key_text(key)}:{_serialize(item, None, depth + 1, cache)}"
                for key, item in value.items()
            ]
        )
        return "{" + inner + "}"
    pad = indent * (depth + 1)
    inner = ",\n".join(
        [
            f"{pad}{_key_text(key)}: {_serialize(item, indent, depth + 1, cache)}"
            for key, item in value.items()
        ]
    )
    return "{\n" + inner + "\n" + indent * depth + "}"


def _serialize(value: Any, indent: str | None, depth: int, cache: OrderedDict) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return js_string(value)
    if isinstance(value, (int, float)):
        return js_number(value)
    if isinstance(value, dict):
        if not value:
            return "{}"
        record_id = value.get("id")
        if isinstance(record_id, str):
            key = (indent, depth, record_id)
            cached = cache.get(key)
            if cached is not None:
                ordered_keys, value_types, snapshot, text = cached
                # 键序（`==` 不区分键序）、值类型（`==` 跨类型成立）、内容，三者
                # 都对得上才敢复用；这就是缓存判定的全部成本——三次 C 层比较。
                if (
                    tuple(value) == ordered_keys
                    and value == snapshot
                    and tuple(map(type, value.values())) == value_types
                ):
                    cache.move_to_end(key)
                    return text
            text = _dump_dict(value, indent, depth, cache)
            _remember(cache, key, value, tuple(map(type, value.values())), text)
            return text
        return _dump_dict(value, indent, depth, cache)
    if isinstance(value, (list, tuple)):
        if not value:
            return "[]"
        if indent is None:
            inner = ",".join([_serialize(item, None, depth + 1, cache) for item in value])
            return "[" + inner + "]"
        pad = indent * (depth + 1)
        inner = (",\n" + pad).join(
            [_serialize(item, indent, depth + 1, cache) for item in value]
        )
        return "[\n" + pad + inner + "\n" + indent * depth + "]"
    raise TypeError(f"无法按 JSON.stringify 语义序列化：{type(value)!r}")


def dumps(value: Any, indent: int | None = None) -> str:
    """等价于 `JSON.stringify(value)`（indent 为 None）或 `JSON.stringify(value, null, indent)`。"""
    cache = _fragment_cache()
    if indent is None:
        return _serialize(value, None, 0, cache)
    if not isinstance(indent, int) or isinstance(indent, bool) or indent < 0:
        raise ValueError("indent 必须是非负整数")
    return _serialize(value, " " * indent, 0, cache)
