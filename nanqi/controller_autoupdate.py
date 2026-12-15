r"""controller_autoupdate.py —— 一课 / 二课 / 考试的后台自动更新。

启动后约 90 秒、之后按设置的间隔，在一个**专用隐藏浏览器窗口**里把教务 / 团学的
页面重新抓一遍、沿用 ImportService 的导入语义合并入库；真的新增了日程才用
托盘气泡知会一声。

【为什么用专用窗口而不是用户那个浏览器窗口】
后台更新要导航、抓取、关标签页——拿用户的窗口做这些事，他正在看的页面会被
抢走。专用窗口与用户窗口共用同一个 QWebEngineProfile（登录态共享、互不干扰），
始终隐藏、复用不销毁（与既有「close 只隐藏」的窗口策略一致）。

【为什么失败是「静默跳过」】
自动更新发生时没有用户在场：没登录、站点改版、接口超时都是常态，弹窗只会
烦人。所以除了「确实新增了日程」，一切失败都只留状态、不出声。想要完全体的
导入体验（浮动按钮、结果浮层、兜底提示）走主界面「一键添加」，两条链路互不影响。

【各条路的把握程度】
二课走团学页面自带的接口（与手动导入的全量抓取同一条 JS，把握最大）；一课
/ 考试要靠「在教务首页找含『课表/考试』的链接 → 导航 → 抓页面」的启发式，
教务改版就会失效——所以它们是尽力而为，失败静默。

【为什么要给每一步挂超时】
runJavaScript 的回调可能永远不回来（页面正在导航、渲染进程刚死）。手动导入
用重置按钮解决，后台没有按钮——所以每一段都由「看门狗定时器」兜底推进到
下一步，绝不让整个后台流程挂在某个回调上。
"""

from __future__ import annotations

import json
import time

from PySide6.QtCore import QTimer

from .browser import BrowserWindow, is_webengine_available
from .controller_import import (
    _CAPTURE_PAGE_JS,
    _CAPTURE_PAYLOAD_JS,
    _ERC_CRAWL_JS,
    _ERC_CRAWL_READ_JS,
    ERC_CRAWL_TIMEOUT_S,
    ERCOURSE_URL,
    SCHEDULE_URL,
)
from .core.state import DEFAULT_SYNC_MINUTES
from .paths import icon_path
from .ustc_auth import is_login_url

__all__ = ["AutoUpdateMixin"]

BG_UPDATE_FIRST_DELAY_MS = 90_000
BG_UPDATE_INTERVAL_MS = DEFAULT_SYNC_MINUTES * 60_000
BG_PAGE_LOAD_TIMEOUT_MS = 25_000
BG_CLICK_SETTLE_MS = 3_500
BG_MENU_TIMEOUT_MS = 15_000

#: 教务页面找菜单链接的在页脚本。返回 JSON：{"course": href, "exam": href}。
#: 菜单若是真实 <a> 就拿 href；拿不到（SPA 点击式导航）时上层再走点击兜底。
#: 文字长度限 12：教务菜单都是短词，避免匹配到大段正文。
_BG_MENU_HREF_JS = (
    "(function(){"
    "function find(keys){"
    "var links=document.querySelectorAll('a,li,span,div');"
    "for(var i=0;i<links.length;i++){var el=links[i];"
    "var t=(el.innerText||el.textContent||'').trim();"
    "if(!t||t.length>12)continue;"
    "for(var j=0;j<keys.length;j++){if(t.indexOf(keys[j])<0)continue;"
    "if(el.tagName==='A'&&el.href)return el.href;"
    "var a=el.closest?el.closest('a'):null;if(a&&a.href)return a.href;"
    "return '';}}"
    "return '';}"
    "return JSON.stringify({course:find(%s),exam:find(%s)});})()"
)

#: 点击兜底：找不到可跳转的链接时，直接点一下匹配文字的元素（SPA 菜单）。
_BG_MENU_CLICK_JS = (
    "(function(){"
    "var keys=%s;"
    "var all=document.querySelectorAll('a,li,span,div');"
    "for(var i=0;i<all.length;i++){var el=all[i];"
    "var t=(el.innerText||el.textContent||'').trim();"
    "if(!t||t.length>12)continue;"
    "for(var j=0;j<keys.length;j++){if(t.indexOf(keys[j])<0)continue;"
    "el.click();return 'clicked';}}"
    "return '';})()"
)

_COURSE_MENU_KEYS = ("我的课表", "课程表", "课表")
_EXAM_MENU_KEYS = ("考试安排", "考试查询", "考试")

#: step_safely 看门狗的时长上限（覆盖「找菜单 → 导航 → 抓取 → 导入」一整段）。
_BG_STEP_TIMEOUT_MS = BG_PAGE_LOAD_TIMEOUT_MS * 2 + BG_MENU_TIMEOUT_MS


def _js_array(keys) -> str:
    return json.dumps(list(keys), ensure_ascii=False)


class AutoUpdateMixin:
    """一课 / 二课 / 考试的后台自动更新（宿主须提供 store / importer / notifier）。"""

    # ================================================================= 入口

    def start_background_course_updates(self) -> None:
        """启动后自动刷新一课/二课/考试：先跑一次，之后按设置的间隔同步。"""
        if getattr(self, "_auto_update_timer", None) is not None:
            return
        timer = QTimer(self)
        timer.setInterval(self._course_sync_interval_ms())
        timer.timeout.connect(self._run_background_update)
        timer.start()
        self._auto_update_timer = timer
        QTimer.singleShot(BG_UPDATE_FIRST_DELAY_MS, self._run_background_update)

    def _course_sync_interval_ms(self) -> int:
        return self.store.state["settings"].get("courseSyncMinutes", DEFAULT_SYNC_MINUTES) * 60_000

    def refresh_course_sync_interval(self) -> None:
        timer = getattr(self, "_auto_update_timer", None)
        if timer is not None:
            interval = self._course_sync_interval_ms()
            if timer.interval() != interval:
                timer.setInterval(interval)

    def _run_background_update(self) -> None:
        """后台更新入口：空闲才开跑；跑完在 _bg_finish 里复位。"""
        if getattr(self, "quitting", False):
            return
        if getattr(self, "_auto_update_busy", False) or getattr(self, "_import_busy", False):
            return  # 用户正在手动导入 / 上一轮还没跑完
        if not is_webengine_available():
            return
        self._auto_update_busy = True
        self._auto_report: dict[str, int] = {}
        if getattr(self, "_bg_window", None) is None:
            self._bg_window = BrowserWindow(profile=self.browser_profile(), icon_path=str(icon_path()))
        self._bg_step_ercourse()

    # ================================================================= 二课（接口全量抓取）

    def _bg_step_ercourse(self) -> None:
        self._bg_load_page(ERCOURSE_URL, self._bg_start_erc_crawl, self._bg_step_course)

    def _bg_start_erc_crawl(self, tab=None, page=None) -> None:
        """在团学页面里跑全量抓取脚本，然后轮询结果（复用手动导入的 JS）。"""
        if page is None:
            self._bg_step_course()
            return
        self._bg_erc_page = page
        self._bg_erc_deadline = time.monotonic() + ERC_CRAWL_TIMEOUT_S
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(self._bg_poll_erc)
        self._bg_erc_timer = timer
        try:
            page.runJavaScript(_ERC_CRAWL_JS, lambda _started: None)
        except Exception:  # noqa: BLE001 - 页面没起来就放弃二课，继续一课
            self._bg_step_course()
            return
        # 不依赖 runJavaScript 的回调起轮询：回调可能永远不来，而轮询读到的
        # 状态在脚本没跑起来时就是 done:false，一样会走到超时收尾。
        timer.start(400)

    def _bg_poll_erc(self) -> None:
        if getattr(self, "quitting", False):
            return
        page = getattr(self, "_bg_erc_page", None)
        if page is None or time.monotonic() > getattr(self, "_bg_erc_deadline", 0.0):
            self._bg_finish_erc(None)
            return
        try:
            page.runJavaScript(_ERC_CRAWL_READ_JS, self._bg_on_erc_state)
        except Exception:  # noqa: BLE001 - 页面没了：放弃二课，继续一课
            self._bg_finish_erc(None)

    def _bg_on_erc_state(self, raw) -> None:
        if getattr(self, "quitting", False):
            return
        payload = {}
        if isinstance(raw, str) and raw:
            try:
                payload = json.loads(raw) or {}
            except ValueError:
                payload = {}
        if payload.get("done"):
            self._bg_finish_erc(payload.get("records") or [])
            return
        timer = getattr(self, "_bg_erc_timer", None)
        if timer is not None:
            timer.start(250)

    def _bg_finish_erc(self, records) -> None:
        timer = getattr(self, "_bg_erc_timer", None)
        if timer is not None:
            timer.stop()
        self._bg_erc_page = None
        try:
            from .course_erc import parse_erc_api_records

            items = parse_erc_api_records(records or [])
            if items:
                self._auto_report["ercourse"] = self.importer._create_ercourse_tasks(items)
        except Exception:  # noqa: BLE001 - 二课失败不挡一课
            pass
        self._bg_step_course()

    # ================================================================= 一课 / 考试（启发式导航）

    def _bg_step_course(self, tab=None, page=None) -> None:
        self._bg_load_page(SCHEDULE_URL, self._bg_on_jw_home(), self._bg_step_exam)

    def _bg_on_jw_home(self):
        """教务入口加载完成：登录了才继续找课表菜单，没登录静默跳到考试路。"""

        def handle(tab, page) -> None:
            url = tab.current_url()
            if is_login_url(url):
                self._bg_finish()
                return
            self._bg_import_menu_page(page, url, _COURSE_MENU_KEYS, "schedule", self._bg_step_exam)

        return handle

    def _bg_step_exam(self, tab=None, page=None) -> None:
        # 考试与一课共用教务入口：上一路导航后的标签页还停在教务里，复用它。
        tab = self._bg_current_tab()
        page = tab.web_view.page() if tab is not None and tab.web_view else None
        if page is None:
            self._bg_finish()
            return
        url = tab.current_url()
        if is_login_url(url):
            self._bg_finish()
            return
        self._bg_import_menu_page(page, url, _EXAM_MENU_KEYS, "exam", self._bg_finish)

    def _bg_import_menu_page(self, page, url: str, keys, prefer: str, next_step) -> None:
        """教务里找菜单 → 导航（或点击兜底）→ 抓页面 → 导入；失败静默进 next_step。

        整段包一个看门狗：runJavaScript 的回调可能永远不回来，超时就推进。
        """
        watchdog = {"done": False}
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(self._bg_step_guard(watchdog, timer, next_step))
        timer.start(_BG_STEP_TIMEOUT_MS)

        def step_safely(tab=None, page=None) -> None:
            if watchdog["done"] or getattr(self, "quitting", False):
                timer.stop()
                return
            watchdog["done"] = True
            timer.stop()
            next_step()

        def on_href(raw) -> None:
            if watchdog["done"] or getattr(self, "quitting", False):
                timer.stop()
                return
            href = ""
            try:
                href = str((json.loads(raw) if isinstance(raw, str) else {}).get(prefer) or "")
            except (ValueError, AttributeError):
                href = ""
            if href and href != url:
                self._bg_navigate_current(href, self._bg_capture_and_import(prefer, step_safely), step_safely)
                return
            self._bg_click_menu(page, keys, prefer, step_safely)

        try:
            page.runJavaScript(_BG_MENU_HREF_JS % (_js_array(keys), _js_array(_EXAM_MENU_KEYS)), on_href)
        except Exception:  # noqa: BLE001
            step_safely()

    def _bg_step_guard(self, watchdog: dict, timer: QTimer, next_step):
        """看门狗回调：这段流程还没被任何分支收尾时，超时推进到 next_step。"""

        def on_timeout() -> None:
            if watchdog["done"] or getattr(self, "quitting", False):
                return
            watchdog["done"] = True
            next_step()

        return on_timeout

    def _bg_click_menu(self, page, keys, prefer: str, next_step) -> None:
        def on_click(raw) -> None:
            if getattr(self, "quitting", False):
                return
            if raw == "clicked":
                QTimer.singleShot(BG_CLICK_SETTLE_MS, self._bg_capture_and_import(prefer, next_step))
                return
            next_step()

        try:
            page.runJavaScript(_BG_MENU_CLICK_JS % _js_array(keys), on_click)
        except Exception:  # noqa: BLE001
            next_step()

    def _bg_capture_and_import(self, prefer: str, next_step):
        """抓当前页（HTML + 结构化 payload）并按页面类型导入；抓不到也静默推进。"""

        def run(tab=None, page=None) -> None:
            if getattr(self, "quitting", False):
                return
            tab = self._bg_current_tab() if tab is None else tab
            page = tab.web_view.page() if tab is not None and tab.web_view else None
            if page is None:
                next_step()
                return
            url = tab.current_url()
            holder: dict = {"html": ""}

            def on_html(html) -> None:
                holder["html"] = html or ""
                try:
                    page.runJavaScript(_CAPTURE_PAYLOAD_JS, on_payload)
                except Exception:  # noqa: BLE001
                    self._bg_import_html(holder["html"], None, url, prefer)
                    next_step()

            def on_payload(raw) -> None:
                payload = {}
                if isinstance(raw, str) and raw:
                    try:
                        payload = json.loads(raw) or {}
                    except ValueError:
                        payload = {}
                self._bg_import_html(holder["html"], payload, url, prefer)
                next_step()

            try:
                page.runJavaScript(_CAPTURE_PAGE_JS, on_html)
            except Exception:  # noqa: BLE001
                next_step()

        return run

    def _bg_navigate_current(self, url: str, on_ready, on_fail) -> None:
        tab = self._bg_current_tab()
        if tab is None or tab.web_view is None:
            on_fail()
            return
        self._bg_wait_load(tab, on_ready, on_fail)
        tab.navigate(url)

    def _bg_wait_load(self, tab, on_ready, on_fail, timeout_ms: int = BG_PAGE_LOAD_TIMEOUT_MS) -> None:
        """等 tab 加载完成（或超时）后推进；回调统一拿到 (tab, page)。

        【为什么回调要兜异常】后台链上任何一步抛错（参数不匹配、页面没了）都
        不能让流程半路死掉——否则隐藏窗口和它加载的外网页面会永远留在后台，
        空闲 CPU 与内存都会被它吃掉（v1.2 实测：一轮回调崩溃后空闲 CPU 128%）
        。出错一律走 _bg_finish() 清场。
        """
        page = tab.web_view.page() if tab.web_view else None
        if page is None:
            on_fail(tab, page)
            return
        finished = {"done": False}
        timer = QTimer(self)
        timer.setSingleShot(True)

        def dispatch(ok: bool) -> None:
            callback = on_ready if ok else on_fail
            try:
                callback(tab, page)
            except Exception:  # noqa: BLE001 - 步骤崩溃也要清场，见函数头说明
                self._bg_finish()

        def handle(ok: bool) -> None:
            if finished["done"]:
                return
            finished["done"] = True
            timer.stop()
            try:
                tab.web_view.loadFinished.disconnect(handle)
            except Exception:  # noqa: BLE001
                pass
            dispatch(ok)

        def on_timeout() -> None:
            if finished["done"]:
                return
            finished["done"] = True
            try:
                tab.web_view.loadFinished.disconnect(handle)
            except Exception:  # noqa: BLE001
                pass
            dispatch(False)

        timer.timeout.connect(on_timeout)
        tab.web_view.loadFinished.connect(handle)
        timer.start(timeout_ms)

    def _bg_import_html(self, html: str, payload: dict | None, url: str, prefer: str) -> int:
        """按页面类型解析入库（与手动导入同一组解析器），返回新增条数。

        与 `_import_from_html` 的区别：不写结果浮层、不排自动关窗、不写诊断文件
        ——后台更新没有用户在看，只把「新增了多少」记进 `_auto_report`。
        """
        from .course_import import describe_page, semester_start_from_html

        try:
            report = describe_page(html or "", url=url, prefer=prefer)
            kind = report.get("import") or ""
            if kind == "schedule":
                from .course_import import parse_course_html

                courses = parse_course_html(html or "")
                if not courses and payload:
                    from .course_fallback import courses_from_payload

                    courses = courses_from_payload(payload)
                if not courses:
                    return 0
                semester_start = semester_start_from_html(html or "") or self._resolve_semester_start()
                created = self.importer._create_course_tasks(courses, semester_start)
            elif kind == "exam":
                from .course_exam import parse_exam_html

                items = parse_exam_html(html or "")
                if not items and payload:
                    from .course_fallback import exams_from_payload

                    items = exams_from_payload(payload)
                if not items:
                    return 0
                created = self.importer._create_exam_tasks(items)
            elif kind == "ercourse":
                from .course_erc import parse_ercourse

                items = parse_ercourse(html or "")
                if not items:
                    return 0
                created = self.importer._create_ercourse_tasks(items)
            else:
                return 0
            if created:
                # 报告键统一为 course/ercourse/exam（_bg_finish 的通知标签按这三个键查）。
                key = "course" if kind == "schedule" else kind
                self._auto_report[key] = self._auto_report.get(key, 0) + created
            return created
        except Exception:  # noqa: BLE001 - 后台导入的任何失败都静默跳过
            return 0

    # ================================================================= 收尾

    def _bg_current_tab(self):
        window = getattr(self, "_bg_window", None)
        return window.browser.current_tab() if window is not None else None

    def _bg_load_page(self, url: str, on_ready, on_fail) -> None:
        """在专用隐藏窗口里新开标签页加载 url；一切失败走 on_fail。"""
        window = getattr(self, "_bg_window", None)
        tab = window.browser._add_tab("") if window is not None else None
        if tab is None or tab.web_view is None:
            on_fail()
            return
        self._bg_wait_load(tab, on_ready, on_fail)
        tab.navigate(url)

    def _bg_finish(self) -> None:
        created = getattr(self, "_auto_report", {}) or {}
        self._auto_update_busy = False
        window = getattr(self, "_bg_window", None)
        if window is not None:
            try:
                window.browser.close_all_tabs()
            except Exception:  # noqa: BLE001 - 清场失败下次再清
                pass
        if not created or getattr(self, "quitting", False):
            return
        labels = {"course": "课程", "ercourse": "二课", "exam": "考试"}
        parts = [
            f"{labels[kind]} {count} 项"
            for kind, count in created.items()
            if count and kind in labels
        ]
        if parts:
            try:
                self.notifier.notify("南七日程 · 后台更新", "已自动更新：" + "、".join(parts), silent=True)
            except Exception:  # noqa: BLE001
                pass
