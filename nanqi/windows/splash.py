r"""splash.py —— 启动动画界面（品牌化启动屏）。

【为什么要它】
页面加载完成前（实测热启动约 4 秒）主窗口区域只有一片应用底色，用户感知为
「点了没反应」。启动屏在 QApplication 建好后立刻出现，覆盖控制器装配与页面
加载这段空窗，页面 loadFinished 后淡出，视觉上就是「启动动画 → 直接进入已
加载好的界面」。

【边界】
- 不动启动顺序约束：QtWebEngineWidgets 仍必须在 QApplication 前 import，
  所以启动屏只能覆盖 QApplication 之后的部分（恰好就是最长的空窗）。
- `Qt.Tool + WA_ShowWithoutActivating + NoFocus`：不进任务栏、不抢前台焦点。
- `should_show_splash()` 负责跳过 --hidden（开机自启不应弹窗）与各类自检/
  诊断模式；单实例的后来者进程在 QApplication 之前就退出，天然不会显示。
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import QLabel, QWidget

from nanqi.paths import icon_path

BG = "#f5f5f7"
BRAND = "#2f6f59"
TITLE = "#1f2328"
MUTED = "#6b7280"
TRACK = "#e5e7eb"

WIDTH, HEIGHT = 400, 232
RADIUS = 16

SKIP_FLAGS = (
    "--hidden",
    "--doctor",
    "--selfcheck",
    "--selftest-ui",
    "--reset-webengine",
    "--version",
    "--help",
    "-h",
)


def should_show_splash(argv: list[str]) -> bool:
    """隐藏启动与诊断/自检模式不显示启动屏。"""
    return not any(arg in SKIP_FLAGS for arg in argv)


class StartupSplash(QWidget):
    """无边框启动屏：品牌图标 + 标题 + 状态文案 + 不确定进度条，结束时淡出。"""

    def __init__(self) -> None:
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFixedSize(WIDTH, HEIGHT)
        self._closing = False
        self._t = 0.0

        icon_label = QLabel(self)
        icon = icon_path()
        if icon.is_file():
            icon_label.setPixmap(_icon_pixmap(str(icon)))
        icon_label.setGeometry((WIDTH - 64) // 2, 34, 64, 64)
        icon_label.setAlignment(Qt.AlignCenter)

        title = QLabel("南七日程", self)
        title.setGeometry(0, 104, WIDTH, 30)
        title.setAlignment(Qt.AlignCenter)
        font = QFont()
        font.setPixelSize(21)
        font.setWeight(QFont.DemiBold)
        title.setFont(font)
        title.setStyleSheet(f"color: {TITLE}; background: transparent;")

        status = QLabel("正在启动…", self)
        status.setObjectName("splashStatus")
        status.setGeometry(0, 138, WIDTH, 20)
        status.setAlignment(Qt.AlignCenter)
        font2 = QFont()
        font2.setPixelSize(13)
        status.setFont(font2)
        status.setStyleSheet(f"color: {MUTED}; background: transparent;")
        self._status = status

        self._bar = QVariantAnimation(self)
        self._bar.setStartValue(0.0)
        self._bar.setEndValue(1.0)
        self._bar.setDuration(900)
        self._bar.setLoopCount(-1)
        self._bar.setEasingCurve(QEasingCurve.InOutSine)
        self._bar.valueChanged.connect(self._on_tick)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        screen = self.screen()
        if screen is not None:
            geo = screen.availableGeometry()
            self.move(
                geo.x() + (geo.width() - WIDTH) // 2,
                geo.y() + (geo.height() - HEIGHT) // 2,
            )
        # 不做淡入：控制器装配会同步阻塞事件循环约 1.5 秒，动画根本走不动，
        # 只会停在半透明状态（实测）；直接不透明显示最稳。
        self._bar.start()

    def _on_tick(self, value: float) -> None:
        self._t = float(value)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        path_rect = QRectF(0.5, 0.5, WIDTH - 1, HEIGHT - 1)
        painter.setPen(QColor(0, 0, 0, 16))
        painter.setBrush(QColor(BG))
        painter.drawRoundedRect(path_rect, RADIUS, RADIUS)
        track = QRectF(120, 178, 160, 4)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(TRACK))
        painter.drawRoundedRect(track, 2, 2)
        thumb_w = 48.0
        x = 120 + self._t * (160 - thumb_w)
        painter.setBrush(QColor(BRAND))
        painter.drawRoundedRect(QRectF(x, 178, thumb_w, 4), 2, 2)
        painter.end()

    def set_status(self, text: str) -> None:
        """更新状态文案（页面就绪 → 「即将完成」，让等待有一个收尾的节拍）。"""
        self._status.setText(text)

    def finish(self, *_args) -> None:
        """淡出并关闭；重复调用与未显示时调用都安全。"""
        if self._closing or not self.isVisible():
            return
        self._closing = True
        self._bar.stop()
        # 进程退出阶段事件循环可能被主窗口装配占住，动画要在结束后再关闭窗口。
        fade = QPropertyAnimation(self, b"windowOpacity", self)
        fade.setDuration(180)
        fade.setStartValue(1.0)
        fade.setEndValue(0.0)
        fade.finished.connect(self.close)
        fade.start()


def _icon_pixmap(path: str):
    """按当前 DPR 取清晰的应用图标。"""
    from PySide6.QtGui import QIcon

    return QIcon(path).pixmap(64, 64)
