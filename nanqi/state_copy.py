"""state_copy.py —— `Store.change()` 用的结构化浅拷贝。

【为什么不用 `copy.deepcopy`】
每次勾选、保存、拖拽都会走 `change()`，而 `deepcopy` 800 项计划约 8 ms。
它的开销主要来自 memo 表、`__reduce_ex__` 与逐对象分派，并不是「复制数据」本身；
真正被改动的通常只有一条计划。

这里按**已知的数据形状**展开复制：
  * 外层 dict 复制一份，新增 / 删除顶层键不会影响旧状态；
  * `tasks` 列表与其中每个 task 的 dict 都复制（计划是热路径，逐键处理成本可控）；
  * 计划里只有 `tags`、`attachments`、`deliveryState.stages` 是可变的嵌套容器；
  * 其余顶层键（categories / habits / pomodoro / settings / history 以及未来新增的
    容器）体量都很小，直接递归复制整个 JSON 结构——既简单，也不会漏掉嵌套字段。

【安全前提（为什么这样就够了）】
`self.state` 只来自 `validate_state()` 的输出（加载、恢复、导入都走它），键集合与
类型是固定的；项目里所有 mutator 都只做「改任务字段 / 换列表元素 / 改 settings 子键」
这类操作（逐一核对过 `nanqi/ipc/*.py`、`import_service.py`、`reminder_service.py`、
`controller.py` 与 `selftest.py`）。因此：

  * mutator 拿到的每个可变容器都不是旧状态里的那一个；
  * mutator 或校验抛异常时，`self.state` 一个字节都不会变。

将来若给计划新增 dict/list 字段，请一并加进 `_copy_task()`。
"""

from __future__ import annotations

__all__ = ["copy_state"]


def copy_state(state: dict) -> dict:
    """复制一份可安全交给 mutator 的状态（容器全新，标量/字符串共享）。"""
    copied = dict(state)

    tasks = state.get("tasks")
    if type(tasks) is list:
        copied["tasks"] = [_copy_task(task) if type(task) is dict else task for task in tasks]

    # 其余顶层键的体量都很小；递归复制能天然覆盖任意深度的嵌套容器，
    # 也就不会因为将来新增一个 settings 子对象而漏拷。
    for key, value in state.items():
        if key == "tasks":
            continue
        kind = type(value)
        if kind is dict or kind is list:
            copied[key] = _copy_plain(value)
    return copied


def _copy_task(task: dict) -> dict:
    """复制一条计划：dict 外层 + 三个可选的可变容器字段。"""
    copied = dict(task)

    tags = copied.get("tags")
    if type(tags) is list:
        copied["tags"] = list(tags)

    attachments = copied.get("attachments")
    if type(attachments) is list:
        copied["attachments"] = [
            dict(item) if type(item) is dict else item for item in attachments
        ]

    delivery = copied.get("deliveryState")
    if type(delivery) is dict:
        # schedule 是字符串、stages 是列表；只复制这两层，不再递归。
        inner = dict(delivery)
        stages = inner.get("stages")
        if type(stages) is list:
            inner["stages"] = list(stages)
        copied["deliveryState"] = inner

    return copied


def _copy_plain(value):
    """复制任意 JSON 形状的容器（dict/list），标量与不可变对象原样返回。"""
    kind = type(value)
    if kind is dict:
        return {key: _copy_plain(item) for key, item in value.items()}
    if kind is list:
        return [_copy_plain(item) for item in value]
    return value
