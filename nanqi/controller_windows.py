r"""controller_windows.py —— 窗口层：桌面便签、桌面时钟、内置浏览器、邮箱窗口、便签回调。

从 controller.py 拆出来的第二块（v0.7.2）。这几个方法的共同点是**只碰窗口对象**
（`widget_window` / `clock_window` / `browser_window` / `mail_window`）与它自己的
偏好读写，不参与提醒、导入、退出这些流程；`store` 只在存便签/时钟偏好、
清 Cookie 时用到。

`AppController` 通过 `class AppController(QObject, ImportFlowMixin, WindowLayerMixin)`
继承。bridge.py 的 IPC（widget-open / browser-open / clear-login-data 等）调用的仍是
同一个 `self.xxx`，调用点不变。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices

from .browser import BrowserWindow, is_webengine_available
from .clock_model import normalize_clock_prefs
from .paths import icon_path, web_dir
from .widget_model import normalize_prefs
from .windows.widget_window import WidgetWindow

__all__ = ["WindowLayerMixin", "WIDGET_FALLBACK_ERROR"]

#: 便签层级设置失败时给前端的提示前缀（原 controller.py 的 `_WIDGET_FALLBACK_ERROR`）。
WIDGET_FALLBACK_ERROR = "便签层级设置失败："


class WindowLayerMixin:
    # =================================================================== 桌面便签

    def _widget_prefs(self) -> dict:
        return normalize_prefs(
            self.store.state["settings"].get("widget"),
            categories=[c["id"] for c in self.store.state.get("categories", [])],
        )

    def _save_widget_bounds(self, bounds: dict) -> None:
        def mutate(next_state: dict) -> None:
            next_state["settings"]["widget"] = normalize_prefs(
                {**next_state["settings"]["widget"], "bounds": bounds}
            )

        self.store.change(mutate)

    def open_mail(self) -> bool:
        """打开邮箱窗口（收件箱 / 读信 / 写信 / 网页登录）。"""
        if self.store.mail is None:
            return False
        if self.mail_window is None:
            from .windows.mail_window import MailWindow

            self.mail_window = MailWindow(self.store.mail, host=self)
        self.mail_window.show()
        self.mail_window.raise_()
        self.mail_window.activateWindow()
        return True

    def mail_available(self) -> bool:
        return self.store.mail is not None

    def open_widget(self) -> None:
        if not self._widget_prefs()["enabled"]:
            def mutate(next_state: dict) -> None:
                next_state["settings"]["widget"] = normalize_prefs(
                    {**next_state["settings"]["widget"], "enabled": True}
                )

            self.store.change(mutate)

        if self.widget_window is None:
            self.widget_window = WidgetWindow(
                self.bridge,
                web_dir(),
                self._widget_prefs,
                self._save_widget_bounds,
                packaged=self.store.packaged,
                report_error=lambda message: self.bridge.emit_error(WIDGET_FALLBACK_ERROR + message),
            )
        self.widget_window.show_widget()

    def close_widget(self) -> None:
        if self.widget_window is not None:
            self.widget_window.save_bounds_now()
        if self._widget_prefs()["enabled"]:
            def mutate(next_state: dict) -> None:
                next_state["settings"]["widget"] = normalize_prefs(
                    {**next_state["settings"]["widget"], "enabled": False}
                )

            self.store.change(mutate)
        if self.widget_window is not None:
            self.widget_window.hide_widget()

    def _restore_widget(self) -> None:
        if self._widget_prefs()["enabled"]:
            self.open_widget()

    # =================================================================== 桌面时钟

    def _save_clock_bounds(self, bounds: dict) -> None:
        def mutate(next_state: dict) -> None:
            next_state["settings"]["clock"] = normalize_clock_prefs(
                {**next_state["settings"]["clock"], "bounds": bounds}
            )

        self.store.change(mutate)

    def _set_clock_theme(self, theme: str) -> None:
        def mutate(next_state: dict) -> None:
            next_state["settings"]["clock"] = normalize_clock_prefs(
                {**next_state["settings"]["clock"], "theme": theme}
            )

        self.store.change(mutate)

    def _clock_pomodoro(self, action: str) -> str | None:
        """时钟专注按钮 → 复用 IPC 层的番茄 handler，校验与计数口径和主界面一致。

        start 固定开 work 会话；错误（如已有进行中的番茄）以文案返回，
        由时钟窗口显示几秒。
        """
        try:
            if action == "start":
                self.bridge._handle_pomodoro_start("work")
            elif action == "complete":
                self.bridge._handle_pomodoro_complete()
            elif action == "cancel":
                self.bridge._handle_pomodoro_cancel()
            else:
                return "未知的专注操作"
        except ValueError as error:
            return str(error)
        return None

    def open_clock(self) -> None:
        if self.clock_window is None:
            from .windows.clock_window import ClockWindow

            self.clock_window = ClockWindow(
                self.store,
                focus_action=self._clock_pomodoro,
                save_bounds=self._save_clock_bounds,
                set_theme=self._set_clock_theme,
                packaged=self.store.packaged,
            )
        self.clock_window.show_clock()
        self.clock_window.raise_()
        self.clock_window.activateWindow()

    def update_widget_layer(self) -> None:
        if self.widget_window is not None:
            self.widget_window.settle_layer()

    def set_drag_regions(self, regions) -> None:
        if self.widget_window is not None:
            self.widget_window.set_drag_regions(regions)

    # =================================================================== 内置浏览器

    def browser_available(self) -> bool:
        return is_webengine_available()
    def browser_profile(self):
        """浏览器使用**持久化**配置：登录状态、Cookie 与缓存跨次启动保留。"""
        if self._browser_profile is not None:
            return self._browser_profile
        try:
            from PySide6.QtWebEngineCore import QWebEngineProfile

            root = Path(self.store.data_dir) / "browser"
            (root / "storage").mkdir(parents=True, exist_ok=True)
            (root / "cache").mkdir(parents=True, exist_ok=True)
            profile = QWebEngineProfile("orange-schedule-browser", self)
            profile.setPersistentStoragePath(str(root / "storage"))
            profile.setCachePath(str(root / "cache"))
            profile.setPersistentCookiesPolicy(
                QWebEngineProfile.PersistentCookiesPolicy.ForcePersistentCookies
            )
            self._browser_profile = profile
        except Exception:  # noqa: BLE001 - 建不了持久化配置就退回默认配置
            self._browser_profile = False
        return self._browser_profile or None

    def clear_login_data(self) -> dict:
        """清除内置浏览器的登录数据：Cookie 与 HTTP 缓存（借鉴 myustc_desktop）。

        登录态全部依赖 Chromium Profile 的持久化 Cookie，所以清掉 Cookie 就等于
        「所有站点退出登录」——统一身份认证、教务、团学、邮箱都一样。
        localStorage 不动（清它需要删磁盘上的 Profile 目录，Profile 运行中被锁，
        而且 localStorage 里没有凭据，只有二课接口用的访问令牌）。
        浏览器窗口开着时顺手重载当前页，让用户立刻看到「已退出」的效果。
        """
        profile = self.browser_profile()
        cleared = False
        if profile is not None:
            try:
                profile.cookieStore().deleteAllCookies()
            except Exception as error:  # noqa: BLE001 - CookieStore 异常要原样上报
                raise ValueError(f"清除登录数据失败：{error}") from None
            try:
                profile.clearHttpCache()
            except Exception:  # noqa: BLE001 - 旧版 Qt 没有这个接口：忽略
                pass
            cleared = True
        window = self.browser_window
        tab = window.browser.current_tab() if window else None
        if tab is not None and getattr(tab, "web_view", None) is not None:
            try:
                tab.web_view.reload()
            except Exception:  # noqa: BLE001
                pass
        return {"cleared": cleared}

    def open_browser(self, url: str = "") -> bool:
        """打开内置浏览器；组件不可用时退回系统默认浏览器。"""
        if not is_webengine_available():
            if url:
                QDesktopServices.openUrl(QUrl(url))
            return False
        if self.browser_window is None:
            self.browser_window = BrowserWindow(
                profile=self.browser_profile(),
                icon_path=str(icon_path()),
            )
        if url:
            self.browser_window.open_url(url)
        else:
            self.browser_window.show_and_raise()
        return True

    # =================================================================== 便签回调

    def allow_widget_close(self) -> None:
        if self.widget_window is not None:
            self.widget_window.allow_close()

    def mark_main_allowed(self) -> None:
        if self.main_window is not None:
            self.main_window.allow_close()
