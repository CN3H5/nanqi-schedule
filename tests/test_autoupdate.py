"""test_autoupdate.py —— 一课/二课/考试后台自动更新（AutoUpdateMixin）的纯逻辑测试。

不建窗口、不开事件循环：QTimer 打桩记录排期，导入解析走真实的
course_import / course_exam 解析器（与手动导入同一组），窗口与通知用假对象。
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

import nanqi.controller_autoupdate as ca
import nanqi.course_erc as course_erc
from nanqi.controller_autoupdate import AutoUpdateMixin

# ------------------------------------------------------------------ 测试夹具

GRID_HTML = """
<html><body>
<table id="kbgrid">
  <tr><th>节次</th><th>星期一</th><th>星期二</th><th>星期三</th><th>星期四</th><th>星期五</th><th>星期六</th><th>星期日</th></tr>
  <tr><td>1-2</td>
      <td>数学分析(B1)<br>张教授<br>1-16周<br>第二教学楼 2201</td>
      <td></td>
      <td>数学分析(B1)<br>张教授<br>1-16周<br>第二教学楼 2201</td>
      <td></td><td></td><td></td><td></td></tr>
  <tr><td>3-4</td>
      <td></td>
      <td rowspan="2">大学物理实验<br>李老师<br>3-12周<br>物理实验楼 305</td>
      <td></td><td></td><td></td><td></td><td></td></tr>
  <tr><td>5-6</td>
      <td>程序设计<br>王老师<br>1-8,10-16周<br>信息楼 110</td>
      <td></td><td></td><td></td><td></td><td></td></tr>
</table>
{anchor}
</body></html>
"""

SCHEDULE_HTML_ANCHOR = GRID_HTML.format(anchor='<span id="startDate">2026-08-30</span>')
SCHEDULE_HTML_PLAIN = GRID_HTML.format(anchor="")

_EXAM_HTML = """
<html><body><div class="ant-table">
<table><thead><tr>
  <th>课程名称</th><th>考试时间</th><th>考场</th><th>座位号</th><th>考核方式</th>
</tr></thead><tbody>
<tr><td>力学A</td><td>2026-12-18 14:00-16:00</td><td>5107</td><td>32</td><td>闭卷</td></tr>
<tr><td>线性代数(B1)</td><td>2026-12-21 09:00-11:00</td><td>5204</td><td>7</td><td>闭卷</td></tr>
</tbody></table>
</div></body></html>
"""


class FakeImporter:
    def __init__(self) -> None:
        self.courses: list = []
        self.exams: list = []
        self.ercourse: list = []

    def _create_course_tasks(self, courses, semester_start=None):
        self.courses.append((list(courses), semester_start))
        return len(courses)

    def _create_exam_tasks(self, items):
        self.exams.append(list(items))
        return len(items)

    def _create_ercourse_tasks(self, items):
        self.ercourse.append(list(items))
        return len(items)


class Host(AutoUpdateMixin):
    def __init__(self) -> None:
        self.store = SimpleNamespace(state={"settings": {}})
        self.quitting = False
        self._auto_update_busy = False
        self._import_busy = False
        self._auto_report: dict[str, int] = {}
        self.importer = FakeImporter()
        self._semester = date(2026, 9, 6)
        self.notifier = SimpleNamespace(notify=lambda *a, **k: None)

    def _resolve_semester_start(self):
        return self._semester

    def browser_profile(self):  # pragma: no cover - 只有真窗口路径会用到
        return None


# ------------------------------------------------------------------ _bg_import_html


def test_bg_import_html_schedule_with_anchor():
    host = Host()
    created = host._bg_import_html(SCHEDULE_HTML_ANCHOR, None, "https://jw.ustc.edu.cn/x", "schedule")
    assert created == 4  # 数学分析×2 + 物理实验(rowspan 合并) + 程序设计
    (courses, semester) = host.importer.courses[0]
    assert semester == date(2026, 8, 31)  # startDate 2026-08-30 → 周一 08-31
    assert {c["name"] for c in courses} == {"数学分析(B1)", "大学物理实验", "程序设计"}
    # 报告键是 course（通知标签按 course 查），不是解析层的 schedule。
    assert host._auto_report == {"course": 4}


def test_bg_import_html_schedule_falls_back_to_resolved_semester():
    host = Host()
    created = host._bg_import_html(SCHEDULE_HTML_PLAIN, None, "https://jw.ustc.edu.cn/x", "schedule")
    assert created == 4
    assert host.importer.courses[0][1] == date(2026, 9, 6)


def test_bg_import_html_exam():
    host = Host()
    created = host._bg_import_html(_EXAM_HTML, None, "https://jw.ustc.edu.cn/exam", "exam")
    assert created == 2
    assert [item["name"] for item in host.importer.exams[0]] == ["力学A", "线性代数(B1)"]
    assert host._auto_report == {"exam": 2}


def test_bg_import_html_unrelated_page_creates_nothing():
    host = Host()
    created = host._bg_import_html("<html><body><p>随便一个页面</p></body></html>", None, "https://example.com/", "schedule")
    assert created == 0
    assert host.importer.courses == [] and host.importer.exams == []
    assert host._auto_report == {}


def test_bg_import_html_accumulates_counts():
    host = Host()
    first = host._bg_import_html(SCHEDULE_HTML_ANCHOR, None, "", "schedule")
    second = host._bg_import_html(_EXAM_HTML, None, "", "exam")
    assert first + second == 6
    assert host._auto_report == {"course": 4, "exam": 2}


# ------------------------------------------------------------------ 守卫与排期


def test_run_update_skips_when_quitting_or_busy(monkeypatch):
    monkeypatch.setattr(ca, "is_webengine_available", lambda: True)
    host = Host()

    host.quitting = True
    host._run_background_update()
    assert host._auto_update_busy is False

    host.quitting = False
    host._import_busy = True
    host._run_background_update()
    assert host._auto_update_busy is False

    host._import_busy = False
    host._auto_update_busy = True
    host._run_background_update()
    assert host._auto_update_busy is True  # 上一轮还没跑完：不重入


def test_run_update_skips_without_webengine(monkeypatch):
    monkeypatch.setattr(ca, "is_webengine_available", lambda: False)
    host = Host()
    host._run_background_update()
    assert host._auto_update_busy is False


def test_start_schedules_interval_and_first_shot(monkeypatch):
    connected: list = []
    fired: list[int] = []

    class FakeTimer:
        def __init__(self, parent=None) -> None:
            self.interval = 0
            self.running = False
            self.timeout = SimpleNamespace(connect=connected.append)

        def setInterval(self, ms: int) -> None:
            self.interval = ms

        def start(self) -> None:
            self.running = True

        @staticmethod
        def singleShot(ms: int, fn) -> None:
            fired.append(ms)

    monkeypatch.setattr(ca, "QTimer", FakeTimer)
    host = Host()
    host.start_background_course_updates()
    assert host._auto_update_timer.interval == ca.BG_UPDATE_INTERVAL_MS
    assert host._auto_update_timer.running is True
    assert connected == [host._run_background_update]
    assert fired == [ca.BG_UPDATE_FIRST_DELAY_MS]

    changes = []
    host._auto_update_timer = SimpleNamespace(interval=lambda: ca.BG_UPDATE_INTERVAL_MS, setInterval=changes.append)
    host.refresh_course_sync_interval()
    assert changes == []
    for minutes in (180, 75):
        host.store.state["settings"]["courseSyncMinutes"] = minutes
        host.refresh_course_sync_interval()
        assert changes[-1] == minutes * 60_000

    host.start_background_course_updates()  # 幂等：已排期就不再排
    assert fired == [ca.BG_UPDATE_FIRST_DELAY_MS]


# ------------------------------------------------------------------ 加载派发

class _FakeSignalObject:
    """用 PySide6 真信号模拟 web_view.loadFinished：emit 即同步回调。"""

    def __init__(self) -> None:
        self._page = object()
        self.loadFinished = _Signal()

    def page(self):
        return self._page


class _Signal:
    def __init__(self) -> None:
        self.slots: list = []

    def connect(self, slot) -> None:
        self.slots.append(slot)

    def disconnect(self, slot) -> None:
        if slot in self.slots:
            self.slots.remove(slot)

    def emit(self, *args) -> None:
        for slot in list(self.slots):
            slot(*args)


class _FakeTab:
    def __init__(self) -> None:
        self.web_view = _FakeSignalObject()


def _wait_load_host(monkeypatch):
    """给 _bg_wait_load 换上可手动触发的假 QTimer。"""
    timers: list = []

    class FakeTimer:
        def __init__(self, parent=None) -> None:
            self.timeout = SimpleNamespace(connect=lambda fn: timers.append(("timeout", fn)))

        def setSingleShot(self, flag) -> None:
            pass

        def start(self, ms: int) -> None:
            timers.append(("start", ms))

        def stop(self) -> None:
            timers.append(("stop", None))

    monkeypatch.setattr(ca, "QTimer", FakeTimer)
    return Host(), timers


def test_bg_wait_load_dispatch_passes_tab_and_page(monkeypatch):
    host, timers = _wait_load_host(monkeypatch)
    tab = _FakeTab()
    seen: list = []
    host._bg_wait_load(tab, lambda t, p: seen.append(("ready", t, p)),
                       lambda t, p: seen.append(("fail", t, p)))
    assert ("start", ca.BG_PAGE_LOAD_TIMEOUT_MS) in timers
    tab.web_view.loadFinished.emit(True)
    assert seen == [("ready", tab, tab.web_view.page())]


def test_bg_wait_load_timeout_and_load_fail_dispatch_fail(monkeypatch):
    host, timers = _wait_load_host(monkeypatch)
    tab = _FakeTab()
    seen: list = []
    host._bg_wait_load(tab, lambda t, p: seen.append("ready"),
                       lambda t, p: seen.append(("fail", t, p)))
    timeout_fn = next(fn for kind, fn in timers if kind == "timeout")
    timeout_fn()  # 超时路径：on_fail 也要拿到 (tab, page)
    assert seen == [("fail", tab, tab.web_view.page())]
    tab2 = _FakeTab()
    seen.clear()
    host._bg_wait_load(tab2, lambda t, p: seen.append("ready"),
                       lambda t, p: seen.append(("fail", t, p)))
    tab2.web_view.loadFinished.emit(False)  # 加载失败：同样走 on_fail
    assert seen == [("fail", tab2, tab2.web_view.page())]


def test_bg_wait_load_callback_crash_still_finishes(monkeypatch):
    host, _timers = _wait_load_host(monkeypatch)
    tab = _FakeTab()
    finished: list = []
    monkeypatch.setattr(host, "_bg_finish", lambda: finished.append(True))

    def broken(tab, page) -> None:
        raise TypeError("missing 1 required positional argument")

    host._bg_wait_load(tab, broken, lambda t, p: None)
    tab.web_view.loadFinished.emit(True)
    # 回调崩溃不能让链条死掉留下隐藏窗口：必须走 _bg_finish 清场
    assert finished == [True]
    assert host._auto_update_busy is False


def test_bg_start_erc_crawl_without_page_continues_to_course(monkeypatch):
    host = Host()
    steps: list = []
    monkeypatch.setattr(host, "_bg_step_course", lambda *a, **k: steps.append("course"))
    host._bg_start_erc_crawl(None, None)
    assert steps == ["course"]


# ------------------------------------------------------------------ 二课收尾


def test_bg_finish_erc_empty_continues_to_course_step(monkeypatch):
    monkeypatch.setattr(course_erc, "parse_erc_api_records", lambda records: [])
    host = Host()
    stopped: list = []
    host._bg_erc_timer = SimpleNamespace(stop=lambda: stopped.append(1))
    steps: list = []
    host._bg_step_course = lambda: steps.append("course")
    host._bg_finish_erc([])
    assert stopped == [1]
    assert steps == ["course"]
    assert host._auto_report == {}


def test_bg_finish_erc_creates_tasks_and_reports(monkeypatch):
    monkeypatch.setattr(course_erc, "parse_erc_api_records", lambda records: [{"name": "讲座"}])
    host = Host()
    host._bg_erc_timer = SimpleNamespace(stop=lambda: None)
    host._bg_step_course = lambda: None
    host._bg_finish_erc([{"a": 1}])
    assert len(host.importer.ercourse[0]) == 1
    assert host._auto_report == {"ercourse": 1}


# ------------------------------------------------------------------ 整轮收尾


def test_bg_finish_resets_busy_closes_tabs_and_notifies():
    host = Host()
    closed: list = []
    host._bg_window = SimpleNamespace(browser=SimpleNamespace(close_all_tabs=lambda: closed.append(1)))
    host._auto_report = {"course": 3, "exam": 0}
    notified: list = []
    host.notifier = SimpleNamespace(notify=lambda title, body, silent=False: notified.append((title, body, silent)))
    host._bg_finish()
    assert host._auto_update_busy is False
    assert closed == [1]
    assert len(notified) == 1
    title, body, silent = notified[0]
    assert silent is True
    assert "课程 3 项" in body and "考试" not in body  # 0 项的不进通知


def test_bg_finish_without_creations_is_silent():
    host = Host()
    notified: list = []
    host.notifier = SimpleNamespace(notify=lambda *a, **k: notified.append(1))
    host._auto_report = {}
    host._bg_finish()
    assert host._auto_update_busy is False
    assert notified == []


def test_bg_finish_without_window_still_resets():
    host = Host()
    host._auto_report = {"course": 1}
    host._bg_finish()
    assert host._auto_update_busy is False
