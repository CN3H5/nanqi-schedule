r"""bridge.py —— 暴露给页面的那个 Python 对象（在 JS 里就是 `window.nanqi` 的后端）。

【结构】
真正的处理函数按领域拆在同目录的几个 mixin 里：

    tasks.py      计划增删改、批量操作
    reminders.py  稍后提醒 / 完成 / 忽略 / 测试提醒
    settings.py   应用设置、便签设置、备份导入导出
    system.py     窗口与进程级操作

本文件负责 `QObject` 构造、请求分派和界面信号。各领域接口定义在对应的 mixin 中。

【调用协议】
`invoke(name, argsJson)` 保留完整返回。页面支持 `invokeCached(name, argsJson, nonce)`
时，同一次调用已通过 `stateReady` 发送的快照可以用序号返回。两个入口使用同一套分派。

  * 接口清单集中在分派逻辑一处，便于和 preload.cjs 核对有没有漏移植；
  * 返回值与异常走同一条 JSON 路径，不会被 Qt 的类型转换吃掉；
  * 异常一定被捕获——**PySide6 的 Slot 抛异常时 JS 的回调永远不会被调用**
    （前端会静默卡在 await），所以这里的 try/except 是必需的，不是可选的。
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal, Slot

from .envelope import envelope, reject
from .ai import AiHandlers
from .categories import CategoryHandlers
from .habits import HabitHandlers
from .pomodoro import PomodoroHandlers
from .reminders import ReminderHandlers
from .settings import SettingsHandlers
from .system import SystemHandlers
from .tasks import TaskHandlers

__all__ = ["Bridge", "ALLOWED_CALLS"]

#: 前端允许调用的接口清单。与各 mixin 的 `_handle_<名字>` 一一对应——
#: 这个对应关系由 tests/test_ipc_dispatch.py 双向校验，改名/漏注册会在测试里暴露。
ALLOWED_CALLS = frozenset({
    "get", "save-task", "begin-task-action", "preview-task-action", "apply-task-action",
    "move-task", "edit-task",
    "pick-attachments", "open-attachment", "save-category", "delete-category",
    "habit-save", "habit-remove", "habit-check",
    "pomodoro-config", "pomodoro-start", "pomodoro-cancel", "pomodoro-complete",
    "reminder-action", "test-reminder", "next-reminder-message", "settings", "widget-settings",
    "export", "import", "export-ics", "import-ics", "export-csv", "import-csv", "paste-import", "open-data", "show-main", "open-widget", "close-widget", "close-reminder",
    "open-browser", "import-from", "import-text", "clear-login-data", "open-mail",
    "open-clock", "shift-courses", "set-drag-regions", "quit",
    "ai-status", "ai-download", "ai-parse", "ai-remove",
})

_STATE_READY_SIGNATURE = "2stateReady(QString,QString,QString)"
_STATE_CHANGED_SIGNATURE = "2stateChanged(QString)"


@dataclass
class _Request:
    nonce: str
    snapshot: dict | None = None
    serial: str = ""


class Bridge(
    TaskHandlers,
    CategoryHandlers,
    HabitHandlers,
    PomodoroHandlers,
    AiHandlers,
    ReminderHandlers,
    SettingsHandlers,
    SystemHandlers,
    QObject,
):
    """暴露给页面的对象（JS 里对应 `window.nanqi` 的后端）。"""

    # 广播：完整快照（JSON 字符串）
    stateChanged = Signal(str)
    stateReady = Signal(str, str, str)
    # 广播：需要提示给用户的错误
    appError = Signal(str)

    def __init__(self, store, host, parent=None) -> None:
        super().__init__(parent)
        self.store = store
        self.host = host
        self._request: _Request | None = None
        self._serial = 0

    # ------------------------------------------------------------------ 入口

    @Slot(str, str, result=str)
    def invoke(self, name: str, arguments_json: str) -> str:
        return self._invoke(name, arguments_json, None)

    @Slot(str, str, str, result=str)
    def invokeCached(self, name: str, arguments_json: str, nonce: str) -> str:
        return self._invoke(name, arguments_json, _Request(nonce) if nonce else None)

    def _invoke(self, name: str, arguments_json: str, request: _Request | None) -> str:
        try:
            arguments = json.loads(arguments_json) if arguments_json else []
        except Exception as error:  # noqa: BLE001
            return envelope(reject(f"参数格式不正确：{error}"))
        if not isinstance(arguments, list):
            arguments = [arguments]
        previous = self._request
        self._request = request
        try:
            response = self._dispatch(name, arguments)
            if request is not None and request.snapshot is not None and response.get("ok"):
                value = response["value"]
                if value is request.snapshot:
                    return envelope({"ok": True, "stateSerial": request.serial})
                if isinstance(value, dict) and len(value) == 1 and value.get("snapshot") is request.snapshot:
                    return envelope({"ok": True, "stateSerial": request.serial, "nestedSnapshot": True})
            return envelope(response)
        except Exception as error:  # noqa: BLE001 - Slot 里抛异常会静默卡住前端
            return envelope(reject(str(error) or error.__class__.__name__))
        finally:
            self._request = previous

    def _dispatch(self, name: str, args: list) -> dict:
        if name not in ALLOWED_CALLS:
            return reject("不支持的调用：" + name)
        handler = getattr(self, f"_handle_{name.replace('-', '_')}", None)
        if handler is None:
            return reject("不支持的调用：" + name)
        return handler(*args)

    # ------------------------------------------------------------------ 供窗口层调用

    def emit_error(self, message: str) -> None:
        """把错误推给所有窗口（对应 main.cjs 里的 `app-error`）。"""
        self.appError.emit(str(message))

    def emit_state(self, payload: str) -> None:
        if self.receivers(_STATE_READY_SIGNATURE):
            self._serial += 1
            serial = str(self._serial)
            nonce = ""
            request = self._request
            snapshot = getattr(self.store, "_broadcast_snapshot", None)
            if request is not None and snapshot is not None:
                request.snapshot = snapshot
                request.serial = serial
                nonce = request.nonce
            self.stateReady.emit(serial, nonce, payload)
        if self.receivers(_STATE_CHANGED_SIGNATURE):
            self.stateChanged.emit(payload)
