"""main_window.py —— 主日历窗口。

对应 Electron 版 `main.cjs` 里的 `createWindow()`：

    width 1450 / height 950 / min 1050x720，标题「南七日程」,
    关掉菜单栏，关闭按钮**不退出程序**（收进托盘继续提醒）。

`minWidth/minHeight` 在 Qt 里用 `setMinimumSize`，`autoHideMenuBar` 对应
`setMenuBar(None)`（本来就没建菜单栏，所以只需不建即可）。

【缩放呈现】窗口缩放（最大化/还原/拖拽）期间**不要**做「旧帧预览」之类的
原生子窗口遮挡：盖在 WebEngine 渲染控件上的原生子 HWND 会让 Chromium 把
渲染控件当成被遮挡而停止出帧——最大化/还原后整屏变黑（实测必现，还原也
可能不再恢复）。缩放期间短暂的未重绘区域交给 Chromium 自己处理，页面底色
已在 webview.py 里设为应用背景色。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMainWindow

from ..window_branding import apply_branding, apply_main_window_caption
from .webview import WebPageView

__all__ = ["MainWindow"]

TITLE = "南七日程"
DEFAULT_SIZE = (1450, 950)
MINIMUM_SIZE = (1050, 720)


class MainWindow(QMainWindow):
    def __init__(self, bridge, main_signals, web_dir: Path, packaged: bool | None = None, parent=None) -> None:
        super().__init__(parent)
        self._quitting = False
        self.setWindowTitle(TITLE)
        self.resize(*DEFAULT_SIZE)
        self.setMinimumSize(*MINIMUM_SIZE)

        self.view = WebPageView(
            str(web_dir / "index.html"),
            {"bridge": bridge, "main": main_signals},
            parent=self,
        )
        self.setCentralWidget(self.view)
        apply_branding(self, packaged)
        apply_main_window_caption(self)

    # ------------------------------------------------------------------ 行为

    def show_main(self) -> None:
        """把主窗口带到前台（对应 `showMain()`）。"""
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()

    def allow_close(self) -> None:
        """真正要退出时调用，让 `close()` 生效。"""
        self._quitting = True

    def closeEvent(self, event) -> None:  # noqa: N802
        # 与 Electron 版一致：关闭主窗口只是隐藏，托盘与提醒继续工作。
        if self._quitting:
            event.accept()
            return
        event.ignore()
        self.hide()
