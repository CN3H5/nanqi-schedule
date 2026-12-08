"""test_ipc_dispatch.py —— IPC 白名单与处理器的双向同步 + open-clock 链路。

`Bridge._dispatch` 用 `getattr(self, "_handle_" + name)` 找处理函数：
白名单多出没有处理器的名字 → 运行时才报「不支持的调用」；处理器没进白名单
→ 前端调用被拒。两个方向都靠这组测试拦下，新增接口不用改分派代码。
"""

from __future__ import annotations

from nanqi.ipc.bridge import ALLOWED_CALLS, Bridge
from nanqi.ipc.system import SystemHandlers


def _handler_names(cls) -> set[str]:
    return {name[8:].replace("_", "-") for name in dir(cls) if name.startswith("_handle_")}


def test_whitelist_matches_all_handlers():
    assert _handler_names(Bridge) == set(ALLOWED_CALLS), (
        "白名单与处理器不一致：多出的 = " + str(sorted(set(ALLOWED_CALLS) - _handler_names(Bridge)))
        + "；缺失的 = " + str(sorted(_handler_names(Bridge) - set(ALLOWED_CALLS)))
    )


def test_open_clock_dispatched_through_system_handlers():
    class Host:
        def __init__(self) -> None:
            self.opened = 0

        def open_clock(self) -> None:
            self.opened += 1

    host = Host()
    handlers = SystemHandlers()
    handlers.host = host
    assert handlers._handle_open_clock() == {"ok": True, "value": None}
    assert host.opened == 1


def test_open_clock_in_whitelist():
    assert "open-clock" in ALLOWED_CALLS
