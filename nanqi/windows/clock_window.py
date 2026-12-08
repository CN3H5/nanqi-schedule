r"""clock_window.py —— 桌面时钟窗口（v1.1.0 新增）。

【为什么不用 WebEngine】
时钟常驻每秒走针，而 WebEngine 每个视图都是一个 Chromium 渲染进程（启动屏、
便签、提醒窗口已经各占一份）；原生 QPainter 每秒重绘一个 300×400 的圆角卡片
在软件渲染下开销可以忽略。数据也不走 JSON 快照——窗口直接持有 `Store`，
`stateChanged` 只当「有变化」的信号用（载荷是给页面准备的 JSON 字符串，这里不解析）。

【窗口形状】
Frameless + Tool + WA_TranslucentBackground（与便签同一套做法），但拖动不用
便签那套 WM_NCHITTEST——那是为了让网页里的按钮还能收到点击；这里整个窗口都
是自己画的，Qt 鼠标事件足够：按下后移动超过阈值调 `startSystemMove()`（原生拖动，
手感与系统一致），没超过就当点击。点击区域：右上角「随/昼/夜」主题切换与 ×、
底部主按钮（开始/完成/跳过）、主按钮旁的「放弃」。

【专注按钮的语义】
动作直接复用 IPC 层的三个 handler（经控制器回调），校验与计数口径与主界面
完全一致：work 完成 +1（记在完成那天）、放弃不计数、休息跳过；已有一段
进行中的番茄时后端会拒绝——错误文案显示在底栏几秒钟。
"""

from __future__ import annotations

from datetime import date as _date
from datetime import datetime

from PySide6.QtCore import QRect, QTimer, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from ..clock_model import (
    CLOCK_SIZE,
    focus_minutes_today,
    normalize_clock_prefs,
    resolve_day_night,
    today_pending_count,
)
from ..core.clock import date_key
from ..core.numbers import now_ms
from ..pomodoro import DEFAULT_POMODORO_CONFIG
from ..window_branding import apply_branding

__all__ = ["ClockWindow"]

TITLE = "南七日程 · 桌面时钟"
SAVE_DELAY_MS = 400
DRAG_THRESHOLD = 6
ERROR_TICKS = 4  # 错误文案显示的秒数

WEEKDAY_NAMES = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")

_DAY = {
    "card": QColor(251, 253, 251, 242),
    "border": QColor(0, 0, 0, 26),
    "text": QColor(43, 54, 48),
    "sub": QColor(112, 124, 116),
    "button": QColor(47, 111, 89),
    "button_text": QColor(255, 255, 255),
    "ghost_border": QColor(206, 215, 209),
    "ghost_text": QColor(88, 104, 96),
    "warn": QColor(178, 84, 70),
}
_NIGHT = {
    "card": QColor(24, 28, 26, 244),
    "border": QColor(255, 255, 255, 30),
    "text": QColor(230, 237, 232),
    "sub": QColor(146, 160, 152),
    "button": QColor(47, 111, 89),
    "button_text": QColor(255, 255, 255),
    "ghost_border": QColor(74, 84, 78),
    "ghost_text": QColor(168, 181, 173),
    "warn": QColor(216, 138, 124),
}

CARD_RADIUS = 26
CHIP_SIZE = 30
BUTTON_HEIGHT = 46


class ClockWindow(QWidget):
    """桌面时钟：中央大字时间 + 日期 + 今日待办 + 专注按钮。"""

    def __init__(self, store, *, focus_action, save_bounds, set_theme,
                 packaged: bool | None = None, parent=None) -> None:
        super().__init__(parent, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool)
        self._store = store
        self._focus_action = focus_action  # callable(action: str) -> str | None
        self._save_bounds = save_bounds
        self._set_theme = set_theme  # callable(theme: str) -> None
        self._bounds_restored = False
        self._press_pos = None
        self._dragged = False
        self._error_message = ""
        self._error_ticks = 0

        # 以下数据由 _refresh_static 从 store 快照取；每秒只重算专注分钟。
        self._clock_theme = "auto"
        self._app_theme = "system"
        self._today = ""
        self._todo_count = 0
        self._focus_minutes = 0
        self._duration = DEFAULT_POMODORO_CONFIG["duration"]
        self._active = None

        self.setWindowTitle(TITLE)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(*CLOCK_SIZE)
        apply_branding(self, packaged)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_DELAY_MS)
        self._save_timer.timeout.connect(self.save_bounds_now)

        self._tick = QTimer(self)
        self._tick.setInterval(1000)
        self._tick.timeout.connect(self._on_tick)

        self._store.stateChanged.connect(self._on_state_changed)
        self._refresh_static()

    # ------------------------------------------------------------------ 数据

    def _on_state_changed(self, *_args) -> None:
        self._refresh_static()

    def _refresh_static(self) -> None:
        state = self._store.state
        settings = state.get("settings") or {}
        self._clock_theme = normalize_clock_prefs(settings.get("clock"))["theme"]
        self._app_theme = settings.get("theme") or "system"
        pomodoro = state.get("pomodoro") or {}
        config = pomodoro.get("config") or {}
        duration = config.get("duration")
        if isinstance(duration, int) and not isinstance(duration, bool) and duration > 0:
            self._duration = duration
        self._active = pomodoro.get("active")
        self._today = date_key(_date.today())
        self._todo_count = today_pending_count(state.get("tasks") or [], self._today)
        self._focus_minutes = focus_minutes_today(state, now_ms(), self._today)
        self.update()

    def _system_dark(self) -> bool:
        try:
            return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
        except Exception:  # noqa: BLE001 - 老平台拿不到明暗信息就按浅色
            return False

    def _on_tick(self) -> None:
        if self._error_ticks > 0:
            self._error_ticks -= 1
            if self._error_ticks == 0:
                self._error_message = ""
        if date_key(_date.today()) != self._today:
            self._refresh_static()
            return
        self._focus_minutes = focus_minutes_today(self._store.state, now_ms(), self._today)
        self.update()

    # ------------------------------------------------------------------ 位置

    def restore_bounds(self) -> None:
        """按保存的偏好恢复位置（只在首次显示时做一次；时钟尺寸固定，只取 x/y）。"""
        if self._bounds_restored:
            return
        self._bounds_restored = True
        saved = normalize_clock_prefs(
            (self._store.state.get("settings") or {}).get("clock")
        ).get("bounds")
        primary = QGuiApplication.primaryScreen()
        if primary is None:
            return
        area = primary.availableGeometry()
        if isinstance(saved, dict):
            x, y = int(saved["x"]), int(saved["y"])
        else:
            # 默认贴主屏左上角（便签的默认位置在右上角，两边错开互不遮挡）。
            x = area.x() + 28
            y = area.y() + 44
        width, height = CLOCK_SIZE
        x = min(max(x, area.x()), area.x() + area.width() - width)
        y = min(max(y, area.y()), area.y() + area.height() - height)
        self.move(x, y)

    def save_bounds_now(self) -> None:
        self._save_timer.stop()
        geometry = self.geometry()
        current = {
            "x": geometry.x(),
            "y": geometry.y(),
            "width": geometry.width(),
            "height": geometry.height(),
        }
        saved = normalize_clock_prefs(
            (self._store.state.get("settings") or {}).get("clock")
        ).get("bounds")
        if saved == current:
            return
        try:
            self._save_bounds(current)
        except Exception:  # noqa: BLE001 - 位置保存失败不影响时钟功能
            pass

    # ------------------------------------------------------------------ 生命周期

    def show_clock(self) -> None:
        self.restore_bounds()
        self._refresh_static()
        self.show()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._tick.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._tick.stop()

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        self._save_timer.start()

    # ------------------------------------------------------------------ 鼠标

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
            self._dragged = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._press_pos is not None and not self._dragged:
            if (event.position().toPoint() - self._press_pos).manhattanLength() > DRAG_THRESHOLD:
                self._press_pos = None
                self._dragged = True
                handle = self.windowHandle()
                if handle is not None:
                    handle.startSystemMove()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._press_pos is not None and not self._dragged:
            self._click(event.position().toPoint())
        self._press_pos = None
        super().mouseReleaseEvent(event)

    def _click(self, pos) -> None:
        if self._chip_rect().contains(pos):
            self._cycle_theme()
        elif self._close_rect().contains(pos):
            self.hide()
        elif self._primary_rect().contains(pos):
            self._run_focus(self._primary_action())
        elif self._secondary_rect().contains(pos):
            self._run_focus("cancel")

    def _cycle_theme(self) -> None:
        order = ("auto", "day", "night")
        try:
            index = order.index(self._clock_theme)
        except ValueError:
            index = 0
        try:
            self._set_theme(order[(index + 1) % len(order)])
        except Exception:  # noqa: BLE001 - 写偏好失败就保持原样
            pass
        self._refresh_static()

    def _run_focus(self, action: str) -> None:
        error = self._focus_action(action)
        if error:
            self._error_message = error
            self._error_ticks = ERROR_TICKS
        else:
            self._error_message = ""
            self._error_ticks = 0
        self.update()

    def _primary_action(self) -> str:
        active = self._active
        if isinstance(active, dict):
            return "complete" if active.get("kind") == "work" else "cancel"
        return "start"

    # ------------------------------------------------------------------ 布局

    def _chip_rect(self) -> QRect:
        return QRect(self.width() - 16 - CHIP_SIZE * 2 - 8, 16, CHIP_SIZE, CHIP_SIZE)

    def _close_rect(self) -> QRect:
        return QRect(self.width() - 16 - CHIP_SIZE, 16, CHIP_SIZE, CHIP_SIZE)

    def _time_rect(self) -> QRect:
        return QRect(0, 76, self.width(), 104)

    def _date_rect(self) -> QRect:
        return QRect(0, 188, self.width(), 26)

    def _todo_rect(self) -> QRect:
        return QRect(0, 216, self.width(), 24)

    def _primary_rect(self) -> QRect:
        if self._secondary_visible():
            return QRect((self.width() - 200) // 2, 254, 132, BUTTON_HEIGHT)
        return QRect((self.width() - 190) // 2, 254, 190, BUTTON_HEIGHT)

    def _secondary_visible(self) -> bool:
        return isinstance(self._active, dict) and self._active.get("kind") == "work"

    def _secondary_rect(self) -> QRect:
        return QRect((self.width() - 200) // 2 + 140, 254, 60, BUTTON_HEIGHT)

    def _caption_rect(self) -> QRect:
        return QRect(0, 318, self.width(), 24)

    # ------------------------------------------------------------------ 绘制

    def _palette(self) -> dict:
        if resolve_day_night(self._clock_theme, self._app_theme, self._system_dark()) == "night":
            return _NIGHT
        return _DAY

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pal = self._palette()

        card = QPainterPath()
        card.addRoundedRect(0.5, 0.5, self.width() - 1.0, self.height() - 1.0, CARD_RADIUS, CARD_RADIUS)
        painter.fillPath(card, pal["card"])
        painter.setPen(QPen(pal["border"], 1))
        painter.drawPath(card)

        self._paint_chips(painter, pal)
        self._paint_clock(painter, pal)
        self._paint_buttons(painter, pal)
        self._paint_caption(painter, pal)

    def _paint_chips(self, painter: QPainter, pal: dict) -> None:
        font = self.font()
        font.setPixelSize(13)
        painter.setFont(font)
        glyph = {"auto": "随", "day": "昼", "night": "夜"}.get(self._clock_theme, "随")
        chip = self._chip_rect()
        painter.setPen(QPen(pal["ghost_border"], 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(chip, CHIP_SIZE // 2, CHIP_SIZE // 2)
        painter.setPen(pal["sub"])
        painter.drawText(chip, Qt.AlignmentFlag.AlignCenter, glyph)
        close = self._close_rect()
        painter.setPen(QPen(pal["sub"], 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        inset = 10
        painter.drawLine(close.left() + inset, close.top() + inset,
                         close.right() - inset, close.bottom() - inset)
        painter.drawLine(close.right() - inset, close.top() + inset,
                         close.left() + inset, close.bottom() - inset)

    def _paint_clock(self, painter: QPainter, pal: dict) -> None:
        moment = datetime.now()
        font = self.font()
        font.setPixelSize(74)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(pal["text"])
        painter.drawText(self._time_rect(), Qt.AlignmentFlag.AlignCenter, moment.strftime("%H:%M"))

        font = self.font()
        font.setPixelSize(15)
        font.setBold(False)
        painter.setFont(font)
        painter.setPen(pal["sub"])
        painter.drawText(
            self._date_rect(), Qt.AlignmentFlag.AlignCenter,
            f"{moment.month}月{moment.day}日 {WEEKDAY_NAMES[moment.weekday()]}",
        )

        font.setPixelSize(14)
        painter.setFont(font)
        todo = "今天没有待办" if self._todo_count == 0 else f"今日待办 {self._todo_count} 项"
        painter.drawText(self._todo_rect(), Qt.AlignmentFlag.AlignCenter, todo)

    def _paint_buttons(self, painter: QPainter, pal: dict) -> None:
        label = {
            "start": f"开始专注 {self._duration} 分钟",
            "complete": "完成专注",
            "cancel": "跳过休息",
        }[self._primary_action()]
        primary = self._primary_rect()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(pal["button"])
        painter.drawRoundedRect(primary, BUTTON_HEIGHT // 2, BUTTON_HEIGHT // 2)
        font = self.font()
        font.setPixelSize(16)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(pal["button_text"])
        painter.drawText(primary, Qt.AlignmentFlag.AlignCenter, label)

        if self._secondary_visible():
            secondary = self._secondary_rect()
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(pal["ghost_border"], 1))
            painter.drawRoundedRect(secondary, BUTTON_HEIGHT // 2, BUTTON_HEIGHT // 2)
            font.setPixelSize(14)
            font.setBold(False)
            painter.setFont(font)
            painter.setPen(pal["ghost_text"])
            painter.drawText(secondary, Qt.AlignmentFlag.AlignCenter, "放弃")

    def _paint_caption(self, painter: QPainter, pal: dict) -> None:
        font = self.font()
        font.setPixelSize(13)
        painter.setFont(font)
        if self._error_message:
            painter.setPen(pal["warn"])
            painter.drawText(self._caption_rect(), Qt.AlignmentFlag.AlignCenter, self._error_message)
            return
        painter.setPen(pal["sub"])
        painter.drawText(
            self._caption_rect(), Qt.AlignmentFlag.AlignCenter,
            f"今日专注 {self._focus_minutes} 分钟",
        )
