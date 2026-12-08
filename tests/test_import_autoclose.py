"""test_import_autoclose.py —— 导入成功后自动关浏览器窗口的守卫逻辑。

纯逻辑：不建窗口、不开事件循环。`_schedule_browser_autoclose` 的 QTimer 部分
把 singleShot 打桩记录；`_auto_close_browser_window` 的守卫（有人在用就不关）
用假窗口直接验证。
"""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

import nanqi.controller_import as controller_import
from nanqi.controller_import import ImportFlowMixin


class FakeBtn:
    def __init__(self, visible: bool) -> None:
        self.visible = visible

    def isVisible(self) -> bool:  # noqa: N802 - 模仿 Qt API
        return self.visible


class FakeWindow:
    def __init__(self, btn_visible: bool = False) -> None:
        self.course_btn = FakeBtn(btn_visible)
        self.cleared = False
        self.import_mode = True

    def clear_and_hide(self) -> None:
        self.cleared = True

    def set_course_import_mode(self, enabled: bool, callback=None, label=None) -> None:
        self.import_mode = bool(enabled)


class Host(ImportFlowMixin):
    def __init__(self, window, busy: bool = False) -> None:
        self.browser_window = window
        self._import_busy = busy


def test_autoclose_clears_window_when_idle():
    window = FakeWindow()
    Host(window)._auto_close_browser_window()
    assert window.cleared is True


def test_autoclose_skipped_when_new_import_started():
    """浮动按钮可见 = 导入模式开着 = 用户又开始了新一轮，绝不能把窗口关掉。"""
    window = FakeWindow(btn_visible=True)
    Host(window)._auto_close_browser_window()
    assert window.cleared is False


def test_autoclose_skipped_while_busy():
    window = FakeWindow()
    Host(window, busy=True)._auto_close_browser_window()
    assert window.cleared is False


def test_autoclose_without_window_is_noop():
    host = Host(None)
    host._auto_close_browser_window()  # 不抛异常即可


def test_schedule_autoclose_disables_import_mode_first(monkeypatch):
    """排定关窗时先关导入模式：按钮可见与否是「有没有新一轮导入」的判据。"""
    fired: list[int] = []
    monkeypatch.setattr(
        controller_import.QTimer, "singleShot", staticmethod(lambda ms, fn: fired.append(ms))
    )
    window = FakeWindow()
    Host(window)._schedule_browser_autoclose(seconds=5)
    assert window.import_mode is False
    assert fired == [5200]


def test_stage_vc_runtime_copies_pyside6_dlls(tmp_path, monkeypatch):
    """llama-server 依赖新版 MSVCP140；老机器 SYSTEM32 里是旧版，必须 app-local 补一份。"""
    fake_pkg = tmp_path / "PySide6"
    fake_pkg.mkdir()
    for name in ("MSVCP140.dll", "VCRUNTIME140.dll"):
        (fake_pkg / name).write_bytes(b"dll-" + name.encode())
    monkeypatch.setitem(sys.modules, "PySide6", SimpleNamespace(__file__=str(fake_pkg / "__init__.py")))

    import nanqi.llm as llm

    manager = llm.LlmManager(tmp_path / "data")
    manager.runtime_dir.mkdir(parents=True)
    manager._stage_vc_runtime()
    assert (manager.runtime_dir / "MSVCP140.dll").read_bytes() == b"dll-MSVCP140.dll"
    assert (manager.runtime_dir / "VCRUNTIME140.dll").read_bytes() == b"dll-VCRUNTIME140.dll"

    # 已存在的文件不覆盖（幂等）；PySide6 里没有的文件也不炸。
    (manager.runtime_dir / "MSVCP140.dll").write_bytes(b"keep")
    manager._stage_vc_runtime()
    assert (manager.runtime_dir / "MSVCP140.dll").read_bytes() == b"keep"
