r"""controller.py —— 应用控制器（移植自 src/main.cjs 的 `app.whenReady()` 那一段）。

【它把哪些东西接在一起】
    Store（数据/设置/更新状态）
      ↕
    Bridge（前端调用入口，注册进每个页面的 QWebChannel）
      ↕
    主窗口 / 桌面便签 / 提醒窗口 / 内置浏览器
      + 托盘图标与菜单、系统通知、提醒定时器、自动更新检查

原版这些都在 `main.cjs` 里平铺，这里按职责拆成方法，但**行为顺序刻意保持一致**：

  * 启动：迁移旧版开机启动项 → 建主窗口 → 建便签控制器 → 建托盘菜单 → 注册 IPC →
    按 `--widget` / 便签偏好决定是否显示便签 → 3 秒后首次提醒扫描（之后每 5 秒）；
  * 提醒：`dueTasks()` 找出到点的计划 → 写 `notifiedAt` 与 history（并推进名句）→
    发系统通知 → 弹提醒窗口；从休眠恢复后立刻补扫一次；
  * 退出：主窗口与便签都只是隐藏，只有托盘「退出南七日程」或设置里的退出才真的结束。
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
from concurrent.futures import Future
from datetime import datetime

from PySide6.QtCore import QAbstractNativeEventFilter, QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon, QWidget

from . import __version__
from .browser import BrowserWindow  # 仅用于类型注解
from .import_service import ImportService
from .reminder_service import ReminderService
from .course_reminder import is_course
from .notify import Notifier
from .paths import icon_path, web_dir
from .store import Store
from .windows.main_window import MainWindow
from .windows.reminder_window import ReminderWindow
from .controller_import import ImportFlowMixin, erc_api_allowed  # noqa: F401 - 对外保持原入口
from .controller_data import DataOpsMixin
from .controller_autoupdate import AutoUpdateMixin
from .controller_shutdown import ShutdownMixin
from .controller_windows import WIDGET_FALLBACK_ERROR, WindowLayerMixin
from .windows.widget_window import WidgetWindow

__all__ = ["AppController"]

# 与 Electron 版一致的时间常量。
FIRST_TICK_DELAY_MS = 3000
TICK_INTERVAL_MS = 5000

# 「一键添加」（课表 / 二课 / 考试）与文本导入整块在 controller_import.py。

RESUME_TICK_DELAY_MS = 1500

_MOUSE_BUTTON_EVENTS = (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick)

# Windows 电源广播（对应 powerMonitor 的 resume 事件）。
WM_POWERBROADCAST = 0x0218
PBT_APMRESUMESUSPEND = 0x0007
PBT_APMRESUMEAUTOMATIC = 0x0012



class _PowerResumeFilter(QAbstractNativeEventFilter):
    """系统从休眠/待机恢复时回调一次（原版用 `powerMonitor.on('resume')`）。

    恢复后必须尽快补扫一次提醒——关机或休眠期间到点的计划要在回来后立刻提醒，
    而不是等下一个 5 秒轮询（虽然差别很小，但这正是原版专门监听它的原因）。
    """

    def __init__(self, callback) -> None:
        super().__init__()
        self._callback = callback

    def nativeEventFilter(self, event_type, message):  # noqa: N802
        try:
            if bytes(event_type) in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                from ctypes import wintypes

                msg = ctypes.cast(int(message), ctypes.POINTER(wintypes.MSG)).contents
                if msg.message == WM_POWERBROADCAST and int(msg.wParam) in (
                    PBT_APMRESUMESUSPEND,
                    PBT_APMRESUMEAUTOMATIC,
                ):
                    QTimer.singleShot(RESUME_TICK_DELAY_MS, self._callback)
        except Exception:  # noqa: BLE001 - 事件过滤器绝不能把异常抛回 Qt
            pass
        return False


class AppController(QObject, ImportFlowMixin, WindowLayerMixin, DataOpsMixin, AutoUpdateMixin, ShutdownMixin):
    """应用运行时：窗口、托盘、通知、定时器与前端桥接。"""

    def __init__(
        self,
        app: QApplication,
        *,
        start_hidden: bool = False,
        start_with_widget: bool = False,
        version: str = __version__,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.app = app
        self.app.installEventFilter(self)
        self.version = version
        self.quitting = False

        self.store = Store(parent=self)
        self.importer = ImportService(self.store)
        self.reminders = ReminderService(self.store)
        self._picked_attachments = set()
        self.store.stateChanged.connect(self._on_state_changed)

        # 邮件服务：把「什么时候发」留在界面线程（tick 里判断），
        # 「怎么发」丢到后台线程（见 nanqi/mail/service.py 的说明）。
        from .mail import MailService

        self.mail = MailService(self.store.mail, parent=self) if self.store.mail else None
        if self.mail is not None:
            self.mail.finished.connect(self._on_mail_finished)

        # 循环导入（bridge 需要 host，host 需要 bridge）用分两步构造来避开：
        # 先建 Bridge 并把它自己的 host 指回 self。
        from .bridge import Bridge, MainSignals

        self.main_signals = MainSignals(self)
        self.bridge = Bridge(self.store, self, parent=self)

        self.main_window: MainWindow | None = None
        self.widget_window: WidgetWindow | None = None
        self.clock_window = None  # ClockWindow（按需惰性构建，见 controller_windows.open_clock）
        self.reminder_window: ReminderWindow | None = None
        self.browser_window: BrowserWindow | None = None
        self.mail_window = None
        self._browser_profile = None
        self._tray: QSystemTrayIcon | None = None
        self._tray_menu: QMenu | None = None
        self._tick_timer: QTimer | None = None
        self._power_filter: _PowerResumeFilter | None = None
        # 课程提醒的「已发阶段」去重集合（(日期, 任务ID, 阶段)），只活在本进程里：
        # 与应用重启后补发迟到提醒的既有取舍一致（见 core/reminder.py 的说明）。
        # 当日天气缓存：{"date": "YYYY-MM-DD", "data": dict|None}。一天最多查一次。
        self._weather_request: tuple[tuple[str, float, float], Future] | None = None
        # 「一键添加」的抓取重入锁：连点按钮时只允许一轮在飞（避免叠加回调/重复写入）。
        self._import_busy = False
        # 用户这次选的导入类型（课表/二课/考试），用作页面判定的强证据。
        self._import_prefer = ""
        # 二课接口抓取的轮询定时器 + 本次点击是否已经试过接口。
        self._erc_timer: QTimer | None = None
        self._erc_api_attempted = False
        self._erc_api_state: dict = {}
        # 上一次导入因为「已经过去」而跳过的条数（用于结果文案）。

        self.notifier = Notifier()
        # 最近一条通知所属的计划 id：提醒类通知带 id，点击气泡据此定位；
        # 测试/邮件失败等不带 id 的通知会把它们清空，点击只回主窗口。
        self._notify_task_id: str | None = None
        # 【启动顺序】先把主窗口建出来并显示，再在事件循环的下一轮做托盘、定时器、
        # 开机启动迁移、便签恢复这些「不挡视线」的事。这样用户看到窗口的时间只取决于
        # 建窗口本身（QtWebEngine 初始化约 0.9 秒），而不是全部初始化之和。
        # 启动屏的不确定进度条由事件循环驱动：装配全程同步阻塞约 3.5 秒，期间循环
        # 不转动、进度条会冻住（观感像「卡死」）。在装配阶段边界各泵一轮事件，让
        # 进度条每秒左右都能扫一格——只泵事件不改顺序，随时可重入且无副作用。
        self.app.processEvents()
        self._build_main_window()
        self.app.processEvents()
        if not start_hidden:
            self.show_main()
        QTimer.singleShot(0, lambda: self._finish_startup(start_with_widget))

    def eventFilter(self, target, event) -> bool:  # noqa: N802
        # Keep the system tray menu available while ignoring right-clicks in app windows.
        kind = event.type()
        if kind == QEvent.Type.ContextMenu or (kind in _MOUSE_BUTTON_EVENTS and event.button() == Qt.MouseButton.RightButton):
            if isinstance(target, QWidget):
                event.accept()
                return True
        return super().eventFilter(target, event)

    def _finish_startup(self, start_with_widget: bool) -> None:
        """主窗口显示之后才需要做的事（延后一轮事件循环执行）。"""
        self._build_tray()
        self._start_timers()
        # 一课/二课后台自动更新：启动 90 秒后跑第一轮，之后按设置的间隔同步。
        # 放在 _finish_startup 尾段，避开启动瞬间的 WebEngine 初始化高峰。
        try:
            self.start_background_course_updates()
        except Exception as error:  # noqa: BLE001 - 自动更新失败绝不影响启动
            print("Background schedule update disabled:", error, file=sys.stderr)

        if self.store.packaged:
            try:
                self.store.login["migrate_legacy_once"]()
            except Exception as error:  # noqa: BLE001 - 迁移失败不该阻止启动
                print("Startup shortcut migration skipped:", error, file=sys.stderr)

        # 便签：`--widget` 直接打开；否则按上次保存的「开着」状态恢复。
        if start_with_widget:
            self.open_widget()
        else:
            self._restore_widget()
        self.app.aboutToQuit.connect(self._on_about_to_quit)

    # =================================================================== 构建

    def _build_main_window(self) -> None:
        self.main_window = MainWindow(
            self.bridge,
            self.main_signals,
            web_dir(),
            packaged=self.store.packaged,
        )
        # 应用页面里的外链（例如更新说明里的链接）交给内置浏览器。
        self.main_window.view.set_external_opener(self.open_browser)

    def _build_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        icon = QIcon(str(icon_path()))
        self._tray = QSystemTrayIcon(icon, self)
        self._tray.setToolTip("南七日程 · 提醒在后台运行")
        menu = QMenu()
        menu.addAction("打开南七日程", self.show_main)
        menu.addAction("桌面便签", self.open_widget)
        menu.addAction("桌面时钟", self.open_clock)
        menu.addAction("内置浏览器", lambda: self.open_browser(""))
        menu.addAction("新建计划", self.request_new_task)
        menu.addSeparator()
        menu.addAction("退出南七日程（停止提醒）", self.request_quit)
        self._tray_menu = menu
        self._tray.setContextMenu(menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()
        self.notifier.set_tray(self._tray)
        # 系统通知被点击（托盘 messageClicked 由 Notifier 转发）：提醒类通知
        # 定位到对应计划，其余打开主窗口。此前这个信号没有任何消费者——点击
        # 气泡是死的。
        self.notifier.clicked.connect(self._on_notify_clicked)

    def _start_timers(self) -> None:
        QTimer.singleShot(FIRST_TICK_DELAY_MS, self.tick)
        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(TICK_INTERVAL_MS)
        self._tick_timer.timeout.connect(self.tick)
        self._tick_timer.start()

        if os.name == "nt":
            try:
                self._power_filter = _PowerResumeFilter(self.tick)
                self.app.installNativeEventFilter(self._power_filter)
            except Exception:  # noqa: BLE001
                self._power_filter = None

    # =================================================================== 状态广播

    def _on_state_changed(self, payload: str) -> None:
        """Store 的快照直接转给所有页面（同一份 Bridge 被注册进每个页面的通道）。"""
        self.refresh_course_sync_interval()
        self.bridge.emit_state(payload)

    # =================================================================== 邮件

    def _on_mail_finished(self, ok: bool, message: str) -> None:
        """邮件发送结束：成功时静默（只在设置页显示），失败时给一次明确提示。"""
        if not ok:
            self._notify("邮件发送失败", message)
            self.bridge.emit_error("邮件发送失败：" + message)
        # 无论成败都刷新一次快照：界面上的「上次发送」提示靠它更新。
        self.store.broadcast()


    def _maybe_send_digest(self) -> None:
        """每次 tick 顺带判断「今天到点了吗」——比单独开一个 24 小时的定时器可靠
        （后者在休眠/改系统时间后会错位，而这里每次都用当前时间重新判断）。"""
        if self.mail is None:
            return
        try:
            self.mail.maybe_send_digest(
                self.store.state["tasks"], message_text=self.store.encouragement()
            )
        except Exception as error:  # noqa: BLE001 - 摘要失败不该影响提醒主流程
            self.bridge.emit_error("每日摘要发送失败：" + str(error))

    # =================================================================== 提醒

    def tick(self) -> None:
        try:
            self._maybe_send_digest()
            entries = self.reminders.collect(weather=self._today_weather())
            for entry in entries:
                self._notify(entry["title"], entry["body"], task_id=(entry.get("homeworkIds") or [entry["task"]["id"]])[0])
            if entries:
                self.show_reminder()
                if self.mail is not None:
                    tasks = {e["task"]["id"]: e["task"] for e in entries if e["stage"] not in ("nap", "early", "change", "assign", "submit")}
                    if tasks:
                        self.mail.on_reminders(list(tasks.values()), self.store.encouragement())
        except Exception as error:
            self.bridge.emit_error("提醒失败：" + str(error))

    def refresh_weather(self) -> None:
        self._weather_request = None
        self._today_weather()

    def _today_weather(self) -> dict | None:
        """后台查询当天有课时的天气，按日期及坐标复用结果。"""
        from .weather import fetch_daily

        settings = self.store.state["settings"]["weather"]
        if not settings["enabled"]:
            self._weather_request = None
            return None

        today = _today_key()
        key = (today, settings["latitude"], settings["longitude"])
        request = self._weather_request
        if request is not None and request[0] == key:
            return request[1].result() if request[1].done() else None

        if not any(
            is_course(task) and task.get("date") == today and not task.get("done")
            for task in self.store.state["tasks"]
        ):
            return None

        result = Future()

        def work() -> None:
            try:
                data = fetch_daily(key[1], key[2], key[0])
            except Exception:  # noqa: BLE001 - 天气查不到就按常规节奏提醒
                data = None
            result.set_result(data)

        try:
            threading.Thread(target=work, name="weather", daemon=True).start()
        except RuntimeError:
            result.set_result(None)
        self._weather_request = (key, result)
        return None

    def show_reminder(self) -> None:
        """弹出独立提醒窗口（关闭后销毁，下次重新创建，与原版一致）。"""
        if not self.store.state["settings"].get("popup"):
            return
        if self.reminder_window is None:
            from PySide6.QtCore import Qt

            window = ReminderWindow(self.bridge, web_dir(), packaged=self.store.packaged)
            # 关闭即销毁（原版 `popup.on('closed')` 也是这样把引用清掉的）。
            window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
            window.destroyed.connect(self._on_reminder_destroyed)
            self.reminder_window = window
            window.show()
            return
        self.reminder_window.show_inactive()

    def _on_reminder_destroyed(self) -> None:
        self.reminder_window = None

    def _notify(self, title: str, body: str, task_id: str | None = None) -> None:
        """发系统通知并记住「这条通知属于哪项计划」（气泡点击时据此定位）。"""
        self._notify_task_id = task_id
        self.notifier.notify(title, body, silent=not self.store.state["settings"].get("sound", True))

    def _on_notify_clicked(self) -> None:
        """点击系统通知：提醒类通知定位到对应计划并打开编辑器，其余打开主窗口。"""
        task_id = self._notify_task_id
        if task_id and any(t.get("id") == task_id for t in self.store.state["tasks"]):
            if any(h.get("homeworkStage") == "assign" and h["taskId"] == task_id and not h.get("dismissed")
                   for h in self.store.state["history"]):
                self.new_homework(task_id)
                return
            self.edit_task(task_id)
            return
        self.show_main()

    def close_reminder(self) -> None:
        """提醒窗定位计划后收起自己：置顶的提醒窗不收会挡住主窗口刚打开的编辑器。"""
        if self.reminder_window is not None:
            self.reminder_window.close()

    def test_reminder(self) -> None:
        """设置页的「发送测试提醒」。"""
        self._notify("南七日程提醒已准备好", "这是一条测试通知。\n" + self.store.encouragement())
        self.show_reminder()

    # =================================================================== 窗口

    def show_main(self) -> None:
        if self.main_window is not None:
            self.main_window.show_main()

    def new_homework(self, task_id):
        self.show_main()
        self.main_signals.newTask.emit("homework:" + task_id)
        self.close_reminder()

    def request_new_task(self) -> None:
        self.show_main()
        self.main_signals.newTask.emit("")

    def edit_task(self, task_id: str) -> None:
        self.show_main()
        self.main_signals.editTask.emit(str(task_id))

    def _on_tray_activated(self, reason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.show_main()

def _now_ms() -> int:
    return int(datetime.now().timestamp() * 1000)


def _today_key() -> str:
    """本地日期 `YYYY-MM-DD`（与计划里的日期字段同一口径）。"""
    return datetime.now().strftime("%Y-%m-%d")
