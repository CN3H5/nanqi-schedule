r"""controller_shutdown.py —— 退出流程（含 5 秒看门狗）。

从 controller.py 拆出来的第四块（v0.7.2）。单独成文件的原因不是行数，而是**这块
代码的约束特别多**：`request_quit` 为什么必须先落盘、先隐藏再 exit(0)、为什么要
挂看门狗，`_on_about_to_quit` 为什么不能在退出时销毁 QWebEngineView/Profile——
这些坑写在方法自己的 docstring 里，和启动流程放一起容易被后来的人当成可优化的
冗余。放在单独文件里，改动它的人一定会先读到这些约束。
"""

from __future__ import annotations

import os
import sys
import threading
import time

__all__ = ["ShutdownMixin"]


class ShutdownMixin:
    # =================================================================== 退出

    def request_quit(self) -> None:
        """彻底退出（托盘菜单与设置页的「彻底退出」都走这里）。

        【为什么不是简单一句 app.quit()】
        实测（PySide6 6.12 + QtWebEngine，Windows 11）：当半透明无边框便签窗口与
        内置浏览器窗口**同时打开**时，`app.quit()` 会返回但主事件循环不退出，
        进程留在后台不走（托盘图标一直挂着，而单实例机制会让用户再也打不开程序）。
        逐个排查后的结论是这一类窗口组合下的退出流程不可靠，因此这里做三件事：

          1. **先把便签位置落盘**——退出流程万一卡住，用户数据也已经保存；
          2. **先隐藏所有窗口再退出**：隐藏之后 `app.exit(0)` 能稳定结束
             （只做其中任何一件都不够，两件一起做才稳）；
          3. **arm 一个看门狗**：5 秒内进程还没结束就强制结束自己，
             绝不把「点了退出却还在后台」留给用户。

        用 `exit(0)` 而不是 `quit()`：两者在 Qt 文档里等价，但实测只有前者
        在上述窗口组合下真正让事件循环返回。
        """
        if self.quitting:
            return
        self.quitting = True

        try:
            if self.widget_window is not None:
                self.widget_window.save_bounds_now()
        except Exception:  # noqa: BLE001
            pass
        try:
            if self.clock_window is not None:
                self.clock_window.save_bounds_now()
        except Exception:  # noqa: BLE001
            pass

        for window in (
            self.widget_window,
            self.clock_window,
            self.browser_window,
            self.reminder_window,
            self.main_window,
        ):
            try:
                if window is not None:
                    window.hide()
            except Exception:  # noqa: BLE001
                pass

        if self._tray is not None:
            try:
                self._tray.hide()
            except Exception:  # noqa: BLE001
                pass

        self._arm_quit_watchdog()
        self.app.exit(0)

    def _arm_quit_watchdog(self, timeout_s: float = 5.0) -> None:
        """兜底：正常退出流程若在 timeout 内没结束，直接结束进程。"""

        def watch() -> None:
            time.sleep(timeout_s)
            try:
                print("[退出] 正常退出超时，强制结束进程", file=sys.stderr, flush=True)
            except Exception:  # noqa: BLE001
                pass
            os._exit(0)

        threading.Thread(target=watch, name="quit-watchdog", daemon=True).start()

    def _on_about_to_quit(self) -> None:
        self.quitting = True
        if self._tick_timer is not None:
            self._tick_timer.stop()
        try:
            if self.widget_window is not None:
                self.widget_window.save_bounds_now()
                self.widget_window.allow_close()
                self.widget_window.hide()
        except Exception:  # noqa: BLE001
            pass
        try:
            if self.clock_window is not None:
                self.clock_window.save_bounds_now()
        except Exception:  # noqa: BLE001
            pass
        for window in (self.main_window, self.reminder_window, self.browser_window, self.clock_window):
            try:
                if window is not None:
                    window.hide()
            except Exception:  # noqa: BLE001
                pass
        # 【不要在这里 close() 或 deleteLater() 浏览器窗口/配置】
        # 实测在 PySide6 6.12 + QtWebEngine 下，退出流程里销毁 QWebEngineView 或
        # 删除 QWebEngineProfile 会把 app.exec() 卡住不返回。隐藏就足够了：
        # 进程结束时会自然释放，代价是运行期间数据目录里的 browser/ 子目录被占用
        # （与 Electron 版占用 userData 的情况一样）。
        if self._tray is not None:
            self._tray.hide()
        if self._power_filter is not None:
            try:
                self.app.removeNativeEventFilter(self._power_filter)
            except Exception:  # noqa: BLE001
                pass
        # 让 Qt 处理掉上面的隐藏/销毁，减少带 WebEngine 退出时的收尾异常。
        self.app.processEvents()
