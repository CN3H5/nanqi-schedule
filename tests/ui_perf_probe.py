"""真窗口性能/稳定性探针（非 pytest 收集，手动运行）。

软件渲染 + 临时数据目录 + 420 条种子任务，测三件事：
  1. 空闲契约：无交互时进程树 CPU 是否趋近 0、页面是否有残留动画（apple-design-windows 契约第 1 条）；
  2. 交互时延：视图/模式切换、弹窗与面板开合、任务勾选、搜索、滚动的「点击→界面变化」毫秒数；
  3. 稳定性：控制台错误、长任务（>50ms）、弹窗反复开合后的内存回落。

用法（在项目根目录）：
  py -X utf8 tests/ui_perf_probe.py layout     # 长清单、窗口边界、视图切换、搜索恢复
  py -X utf8 tests/ui_perf_probe.py interact   # 只跑交互时延（约 60-80 秒）
  py -X utf8 tests/ui_perf_probe.py idle       # 只跑空闲契约（约 2 分 10 秒，覆盖 90 秒后台更新前后）
  py -X utf8 tests/ui_perf_probe.py all        # 先交互后空闲
  NANQI_PERF_SEED=800 py -X utf8 tests/ui_perf_probe.py interact   # 800 条种子对照

绝不触碰用户数据目录；绝不杀自己启动以外的进程。
"""
import ctypes
import json
import os
import statistics
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MODE = sys.argv[1] if len(sys.argv) > 1 else "all"
# 种子规模可用 NANQI_PERF_SEED 覆盖（v1.4.2 长清单探针：800/3000 与 400 对照，
# 决定滚动虚拟化是否值得做）。400 是既有基线，保持默认不变。
SEED_TASKS = int(os.environ.get("NANQI_PERF_SEED") or 400)
SEED_TAGGED = 50

# ── 种子数据（临时目录）───────────────────────────────────────────────────────
data_dir = Path(tempfile.mkdtemp(prefix="nanqi-perf-"))
os.environ["NANQI_DATA_DIR"] = os.environ["WEEKLIGHT_DATA_DIR"] = str(data_dir)
# --expose-gc：debug 相位先 gc() 再量一遍。gc() 后毛刺骤降 → 之前量到的是
# V8 大垃圾回收；不变 → 是应用的真实渲染成本。prepare_webengine 会保留此开关。
# --remote-debugging-port：cdp-hold 模式供外部 CDP Profiler 精确归因热点栈。
os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = (
    os.environ.get("QTWEBENGINE_CHROMIUM_FLAGS", "")
    + " --js-flags=--expose-gc --remote-debugging-port=9777").strip()

from nanqi.core.categories import DEFAULT_CATEGORIES  # noqa: E402
from nanqi.core.tasks import clean_task  # noqa: E402
from datetime import date, timedelta  # noqa: E402


def seed_plans() -> None:
    today = date.today()
    tasks = []
    categories = [dict(c) for c in DEFAULT_CATEGORIES]
    categories.append({"id": "course", "name": "课程", "color": "#5b8fc9"})
    categories.append({"id": "exam", "name": "考试", "color": "#a4514a"})
    cats = ["work", "study", "life"]
    for i in range(SEED_TASKS):
        offset = i % 62 - 40  # -40..+21 天分布
        d = (today + timedelta(days=offset)).isoformat()
        tag = {"tags": ["perf-t"]} if i % 8 == 0 else {}
        note = {"notes": "探针种子数据 " + "x" * 40} if i % 5 == 0 else {}
        base = {
            "title": f"压力任务 {i:03d}", "date": d, "time": f"{i % 24:02d}:{i % 60:02d}",
            "duration": 30, "reminder": -1, "category": cats[i % 3],
            "priority": ("high" if i % 11 == 0 else "normal"),
        }
        base.update(tag)
        base.update(note)
        task = clean_task(base, None)
        if offset < 0 and i % 2 == 0:
            task["done"] = True
        tasks.append(task)
    for i in range(12):  # 一课：课表块
        d = (today + timedelta(days=i % 7)).isoformat()
        tasks.append(clean_task({
            "title": f"探针课程 {i}", "date": d, "time": f"{8 + i:02d}:00", "duration": 90,
            "reminder": -1, "category": "course", "kind": "schedule",
        }, None, {"course", "exam"}))
    for i in range(8):  # 考试
        d = (today + timedelta(days=5 + i)).isoformat()
        tasks.append(clean_task({
            "title": f"探针考试 {i}", "date": d, "time": "09:00", "duration": 120,
            "reminder": 1440, "category": "exam", "kind": "schedule",
        }, None, {"course", "exam"}))
    state = {
        "version": 1,
        "tasks": tasks,
        "categories": categories,
        "habits": [
            {"id": "probe-habit-1", "name": "探针习惯一", "weekdays": [1, 3, 5], "records": {}},
            {"id": "probe-habit-2", "name": "探针习惯二", "weekdays": [2, 4], "records": {}},
        ],
        "settings": {},
    }
    (data_dir / "plans.json").write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    print(f"[seed] {len(tasks)} tasks -> {data_dir}", flush=True)


# ── 进程树 CPU / 内存（覆盖 Chromium 渲染子进程）─────────────────────────────
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260),
    ]


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


def _pid_cpu(pid: int) -> float:
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return 0.0
    try:
        creation, exit_, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
        if not kernel32.GetProcessTimes(handle, ctypes.byref(creation), ctypes.byref(exit_),
                                        ctypes.byref(kernel), ctypes.byref(user)):
            return 0.0
        k = (kernel.dwHighDateTime << 32 | kernel.dwLowDateTime) / 1e7
        u = (user.dwHighDateTime << 32 | user.dwLowDateTime) / 1e7
        return k + u
    finally:
        kernel32.CloseHandle(handle)


def _tree_pids() -> list[int]:
    me = kernel32.GetCurrentProcessId()
    snap = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if snap == -1:
        return [me]
    try:
        parent: dict[int, int] = {}
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            parent[entry.th32ProcessID] = entry.th32ParentProcessID
            ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snap)
    pids, frontier = [me], [me]
    while frontier:
        nxt = [pid for pid, pp in parent.items() if pp in frontier and pid not in pids]
        pids.extend(nxt)
        frontier = nxt
    return pids


def tree_sample() -> dict:
    pids = _tree_pids()
    cpu = sum(_pid_cpu(pid) for pid in pids)
    mem = 0
    for pid in pids:
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            continue
        try:
            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
            if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                mem += counters.WorkingSetSize
        finally:
            kernel32.CloseHandle(handle)
    return {"pids": len(pids), "cpu": cpu, "mem": mem}


# ── 应用启动 ─────────────────────────────────────────────────────────────────
if MODE != "seed-only":
    seed_plans()
    from nanqi.webengine import prepare_webengine  # noqa: E402
    prepare_webengine()
    from PySide6 import QtWebEngineWidgets  # noqa: F401,E402
    from PySide6.QtWidgets import QApplication  # noqa: E402
    from nanqi.controller import AppController  # noqa: E402

    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    t_launch = time.monotonic()
    if MODE == "layout":
        AppController.start_background_course_updates = lambda self: None
    controller = AppController(app, start_hidden=True)
    # 探针必须在一扇「没被遮挡」的窗口里量：Chromium 会把被遮挡页面的 rAF
    # 节流到 ~1fps，而合成 click() 不算可信输入、不触发紧急产帧——不置顶的话
    # 所有「等下一帧」的测量都会被拉长到 ~1s，量出的是节流而不是应用开销。
    from PySide6.QtCore import Qt  # noqa: E402

    main_win = controller.main_window
    main_win.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    main_win.show_main()
    main_win.raise_()
    main_win.activateWindow()
    try:
        controller.main_window.view.page().setLifecycleState(
            controller.main_window.view.page().LifecycleState.Active)
    except Exception as exc:  # noqa: BLE001 - 旧 Qt 没有该 API 时忽略
        print(f"[boot] setLifecycleState 不可用: {exc}", flush=True)

    # 观察后台更新链的收尾时刻：交互相位必须等它收尾（爬取页的软件渲染吃满
    # CPU，叠在测量上全是伪影），空闲相位的采样窗口也必须避开它的工作期
    _bg_done = False
    _bg_finish_orig = type(controller)._bg_finish

    def _bg_finish_logged(self):
        global _bg_done
        _bg_done = True
        print(f"[bg] 后台更新收尾 t={time.monotonic() - t_launch:.1f}s "
              f"report={getattr(self, '_auto_report', None)}", flush=True)
        _bg_finish_orig(self)

    type(controller)._bg_finish = _bg_finish_logged

    def pump(seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)

    def js(view, expression):
        result = []
        view.page().runJavaScript("JSON.stringify((" + expression + "))", result.append)
        deadline = time.monotonic() + 15
        while not result and time.monotonic() < deadline:
            pump(0.05)
        assert result, "JavaScript callback timeout: " + expression[:120]
        return json.loads(result[0]) if result[0] else None

    def js_async(view, expression, timeout=20):
        """异步探针：expression 是已调用的 async IIFE（返回 Promise），
        结果经 window.__probeResult 轮询回来（runJavaScript 不等待 Promise）。"""
        payload = ("window.__probeResult=undefined;" + expression +
                   ".then(v=>{window.__probeResult=JSON.stringify(v===undefined?null:v)})"
                   ".catch(e=>{window.__probeResult=JSON.stringify({__error:String((e&&e.message)||e)})})")
        view.page().runJavaScript(payload, lambda _v: None)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = js(view, "window.__probeResult===undefined?null:JSON.parse(window.__probeResult)")
            if value is not None:
                if isinstance(value, dict) and value.get("__error"):
                    raise RuntimeError("probe failed: " + value["__error"])
                return value
            pump(0.02)
        raise RuntimeError("async probe timeout: " + expression[:120])

    view = controller.main_window.view

    def frame_gaps(n: int = 3, timeout: float = 10) -> list:
        return js_async(view, f"""(async()=>{{
          const gaps=[];let last=performance.now();
          for(let i=0;i<{n};i++){{await new Promise(r=>requestAnimationFrame(r));
            gaps.push(Math.round(performance.now()-last));last=performance.now();}}
          return gaps;}})()""", timeout=timeout)

    def focus_window() -> None:
        """把主窗口推到前台拿焦点，并用「空闲帧间隔」自证成功。

        Chromium 对无焦点窗口把产帧节流到 ~1fps，合成 click() 又不算可信输入、
        不触发紧急产帧——不前置这一步，所有「等下一帧」的测量都是节流伪影。
        而 SetForegroundWindow 在调用方没有输入权时会被系统**静默拒绝**，所以
        量一次帧间隔做验证；失败就抖一下 ALT（让系统认为有用户输入）再升级到
        AttachThreadInput 抢前台。实测：前台后空闲帧间隔 2-17ms，无焦点 300-2100ms。
        """
        user32 = ctypes.windll.user32
        hwnd = int(main_win.winId())
        for _attempt in range(6):
            user32.SetForegroundWindow(hwnd)
            pump(0.4)
            try:
                gaps = frame_gaps(3)
            except RuntimeError:
                gaps = [9999]
            if max(gaps) < 120:
                return
            # 升级 1：ALT 抖动让系统记一次「用户输入」，解除前台锁。
            user32.keybd_event(0xA4, 0, 0, 0)
            user32.keybd_event(0xA4, 0, 2, 0)
            pump(0.1)
            user32.SetForegroundWindow(hwnd)
            pump(0.3)
            if user32.GetForegroundWindow() == hwnd:
                continue
            # 升级 2：把前台窗口的线程输入队列挂到我们线程上再抢。
            fg = user32.GetForegroundWindow()
            tid_fg = user32.GetWindowThreadProcessId(fg, None) if fg else 0
            tid_me = user32.GetWindowThreadProcessId(hwnd, None)
            attached = bool(tid_fg and tid_fg != tid_me)
            if attached:
                user32.AttachThreadInput(tid_fg, tid_me, True)
            user32.SetForegroundWindow(hwnd)
            user32.BringWindowToTop(hwnd)
            if attached:
                user32.AttachThreadInput(tid_fg, tid_me, False)
            pump(0.3)
        print("[probe] 警告：多次尝试后窗口仍未获得稳定前台帧率，测量可能被节流污染",
              flush=True)

    if MODE == "layout":
        main_win.resize(1260, 820)
        view.page().setVisible(True)
    else:
        focus_window()
    pump(1.0)
    print(f"[store] seed_dir={data_dir}", flush=True)
    print(f"[store] data_file={controller.store.data_file} exists={controller.store.data_file.exists()}", flush=True)
    print(f"[store] tasks={len(controller.store.state['tasks'])} "
          f"cats={[c['id'] for c in controller.store.state['categories']]}", flush=True)
    print(f"[store] load_failed={controller.store._load_failed} "
          f"startup_error={controller.store.startup_error!r} "
          f"migration={controller.store.migration_note!r}", flush=True)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            if js(view, "typeof state!=='undefined'&&!!state"):
                break
        except AssertionError:
            pass
        pump(0.2)
    t_ready = time.monotonic()
    print(f"[boot] page ready {t_ready - t_launch:.2f}s after launch", flush=True)
    vis = js(view, "document.visibilityState")
    print(f"[boot] visibilityState={vis} (visible 才代表节流已解除)", flush=True)

    # 注入探针仪器：错误收集 + 长任务观测
    js(view, """(()=>{window.__probe={errors:[],longtasks:[]};
      window.addEventListener('error',e=>__probe.errors.push(String(e.message).slice(0,160)));
      window.addEventListener('unhandledrejection',e=>__probe.errors.push('rej:'+String(e.reason).slice(0,160)));
      try{new PerformanceObserver(l=>{for(const e of l.getEntries())__probe.longtasks.push([Math.round(e.startTime),Math.round(e.duration)])}).observe({entryTypes:['longtask']});}catch(e){}
      return true})()""")

    # ── CDP 挂机相位（cdp-hold）：等 bg 链收尾后挂 240 秒，供外部 CDP Profiler
    #    连 9777 端口抓热点栈（app 已加载真实数据，窗口在前台）。
    if MODE == "cdp-hold":
        hold_seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 240.0
        if not _bg_done and time.monotonic() - t_launch < 185:
            print("[cdp] 等待后台更新链收尾…", flush=True)
            while not _bg_done and time.monotonic() - t_launch < 190:
                pump(0.5)
        focus_window()
        print(f"[cdp] hold {hold_seconds:.0f}s，CDP 端口 9777", flush=True)
        pump(hold_seconds)
        controller.request_quit()
        pump(1.5)
        sys.exit(0)

    def report(label: str, samples: list) -> str:
        if not samples:
            return f"[PERF] {label}: 无样本"
        bad = sum(1 for s in samples if s < 0)
        good = [s for s in samples if s >= 0]
        if not good:
            return f"[PERF] {label}: 全部超时 ({bad})"
        p95 = sorted(good)[min(len(good) - 1, round(0.95 * len(good)) - 1)]
        return (f"[PERF] {label}: n={len(good)} median={statistics.median(good):.0f}ms "
                f"p95={p95}ms max={max(good)}ms" + (f" 超时={bad}" if bad else ""))

    failure = 0

    if MODE == "layout":
        # 每次先等待完整内容，再检查可滚动区域和数据一致性。
        result = js_async(view, """(async()=>{
          const frame=()=>new Promise(resolve=>requestAnimationFrame(resolve));
          const settle=async()=>{do{await frame();}while(renderPending||fillRAF||shellPhase);await frame();};
          const verify=(condition,msg)=>{if(!condition)throw new Error(msg);};
          const cal=document.getElementById('calendar'), timings={};
          async function change(name){
            const start=performance.now();
            document.querySelector('.segmented [data-mode="'+name+'"]').click();
            await settle();
            timings[name]=Math.round(performance.now()-start);
            verify(cal.dataset.mode===name,'mode '+name);
          }
          await settle();
          await change('week');
          const week=cal.querySelector('.week-scroll');
          verify(week.clientHeight<=cal.clientHeight&&week.scrollHeight>week.clientHeight,'week scroll');
          verify(week.scrollWidth<=week.clientWidth+1,'week overflow');
          await change('matrix');
          verify([...cal.querySelectorAll('.quadrant')].every(q=>q.clientHeight<=cal.clientHeight/2),'matrix overflow');
          await change('board');
          verify(cal.querySelectorAll('.board-column').length===3,'board columns');
          for(const col of cal.querySelectorAll('.board-column')){
            verify(col.clientHeight<=cal.clientHeight,'board overflow');
            verify(+col.querySelector('h3 span').textContent===col.querySelectorAll('.board-card').length,'missing card');
          }
          await change('list');
          const list=cal.querySelector('.list-view'), count=list.querySelectorAll('.task-row').length;
          const input=document.querySelector('#search');
          cal.scrollTop=380; await settle();
          const before=cal.scrollTop;
          input.value='perf-t';input.dispatchEvent(new Event('input'));
          await new Promise(r=>setTimeout(r,220));await settle();
          verify(cal.querySelectorAll('.task-row').length<count,'search did not filter');
          document.querySelector('#clear-search').click();await settle();
          verify(cal.querySelectorAll('.task-row').length===count,'lost rows');
          if(window.nanqiRenderMode==='software'&&count<=1500){
            verify(cal.querySelector('.list-view')===list,'list replaced');
            verify(Math.abs(cal.scrollTop-before)<3,'scroll lost');
          }
          for(const name of ['board','list','week','board','four']){
            document.querySelector('.segmented [data-mode="'+name+'"]').click();await frame();
          }
          await settle();
          verify(cal.querySelectorAll('.day-cell').length===28&&!cal.querySelector('.board-card'),'stale fill');
          verify(!__probe.errors.length,'page errors');
          return {timings,count};
        })()""", timeout=90)
        print("[layout]", result, flush=True)

    # ── 诊断相位（debug）────────────────────────────────────────────────────
    if MODE == "debug":
        pump(3.0)  # 等首帧大渲染（rAF 合并 + 120ms 兜底）彻底结束
        info = js(view, """(()=>{const c=document.querySelector('#calendar');
          const scrollers=['#calendar','.planner','.content-layout','.workspace','main','.app-shell','body']
            .map(s=>{const el=document.querySelector(s);if(!el)return null;
              return {sel:s,scrollH:el.scrollHeight,clientH:el.clientHeight,
                      overX:getComputedStyle(el).overflowX,overY:getComputedStyle(el).overflowY};})
            .filter(Boolean);
          return {stateTasks:(typeof state!=='undefined')?state.tasks.length:-1,
                  stateCats:(typeof state!=='undefined')?state.categories.map(x=>x.id):[],
                  summaryCount:document.querySelector('#summary-count')?.textContent,
                  todayCount:document.querySelector('#today-count')?.textContent,
                  viewCount:document.querySelector('#view-count')?.textContent,
                  eventCount:document.querySelectorAll('#calendar .event').length,
                  listFilterHidden:document.querySelector('#list-filter')?.hidden,
                  calHTMLHead:c.innerHTML.slice(0,200),
                  scrollers};})()""")
        print("[debug] 全局:", json.dumps(info, ensure_ascii=False, indent=1), flush=True)
        # 切到 list 再看一次
        js(view, "(()=>{document.querySelector('.segmented [data-mode=list]').click();return true})()")
        pump(0.5)
        info2 = js(view, "({mode:document.querySelector('.segmented .active')?.textContent,"
                        "tasks:document.querySelectorAll('#calendar .task').length,"
                        "checks:document.querySelectorAll('#calendar .task-check').length,"
                        "calChildren:document.querySelector('#calendar').children.length,"
                        "calHTMLHead:document.querySelector('#calendar').innerHTML.slice(0,300)})")
        print("[debug] list 模式:", json.dumps(info2, ensure_ascii=False), flush=True)
        # 打开新建弹窗：同步 handler 耗时 vs open 属性
        sync = js(view, """(()=>{const dlg=document.querySelector('#import-dialog');
          const t0=performance.now();document.querySelector('#import-anything').click();
          const t1=performance.now();const opened=dlg.open;
          return {handlerMs:Math.round(t1-t0),openImmediately:opened};})()""")
        print("[debug] 新建弹窗同步打开:", json.dumps(sync), flush=True)
        pump(1.0)
        js(view, "(()=>{document.querySelector('#import-dialog .close-dialog')?.click();return true})()")
        # 编辑器 openEditor 同步耗时
        sync2 = js(view, """(()=>{const ed=document.querySelector('#editor');
          const t0=performance.now();openEditor();const t1=performance.now();
          return {handlerMs:Math.round(t1-t0),openImmediately:ed.open};})()""")
        print("[debug] 编辑器同步打开:", json.dumps(sync2), flush=True)
        pump(1.0)
        js(view, "(()=>{document.querySelector('#editor .close-dialog')?.click();return true})()")
        # 渲染一次 420 条清单的纯耗时（从 render() 调用到返回）
        rtime = js(view, """(()=>{const t0=performance.now();renderNow();
          return {renderMs:Math.round(performance.now()-t0)};})()""")
        print("[debug] renderNow 纯耗时:", json.dumps(rtime), flush=True)
        # ── 第一帧分解：一秒钟的「下一帧」到底花在哪一段？───────────────────
        # 对照组：空闲帧节奏（页面静止时 Chromium 只在「有脏区」才产帧，
        # rAF 回调要等下一帧才跑——如果基线间隔就很大，说明 rAF 计时法
        # 量的是「产帧调度」而不是「卡顿」）。
        frame = js_async(view, """(async()=>{
          const idle=[];let last=performance.now();
          for(let i=0;i<4;i++){await new Promise(r=>requestAnimationFrame(r));
            const now=performance.now();idle.push(Math.round(now-last));last=now;}
          const dlg=document.querySelector('#import-dialog');
          const t0=performance.now();
          document.querySelector('#import-anything').click();
          const t1=performance.now();
          await new Promise(r=>requestAnimationFrame(r));
          const t2=performance.now();
          await new Promise(r=>requestAnimationFrame(r));
          const t3=performance.now();
          dlg.querySelector('.close-dialog').click();
          await new Promise(r=>requestAnimationFrame(r));
          const t4=performance.now();
          return {idleGaps:idle,clickGap:Math.round(t0-last),
                  handler:Math.round(t1-t0),firstFrame:Math.round(t2-t1),
                  secondFrame:Math.round(t3-t2),closeFirst:Math.round(t4-t3)};})()""", timeout=30)
        print("[debug] 真实弹窗第一帧分解:", json.dumps(frame), flush=True)
        # 纯损伤重绘（无弹窗）：改一个 outline，量两帧间隔
        damage = js_async(view, """(async()=>{
          const b=document.querySelector('#import-anything');
          let t0=performance.now();b.style.outline='1px solid red';
          await new Promise(r=>requestAnimationFrame(r));
          const t1=performance.now();b.style.outline='';
          await new Promise(r=>requestAnimationFrame(r));
          const t2=performance.now();
          return {first:Math.round(t1-t0),second:Math.round(t2-t1)};})()""", timeout=15)
        print("[debug] 纯损伤重绘两帧:", json.dumps(damage), flush=True)
        # 空弹窗（无内容、无样式来源）：分离「dialog 机制」与「弹窗内容」
        bare = js_async(view, """(async()=>{
          const d=document.createElement('dialog');d.textContent='probe';
          document.body.append(d);
          const t0=performance.now();d.showModal();
          const t1=performance.now();
          await new Promise(r=>requestAnimationFrame(r));
          const t2=performance.now();
          d.close();d.remove();
          return {handler:Math.round(t1-t0),firstFrame:Math.round(t2-t1)};})()""", timeout=15)
        print("[debug] 空弹窗 showModal:", json.dumps(bare), flush=True)
        # 焦点对照：把窗口真正拉到前台拿焦点，再量一次空闲帧节奏。
        # 若差距消失 → 之前是「无焦点窗口」的产帧节流；若依旧 → 是软件渲染
        # 「按需产帧」模型本身的静默期延迟（与真实用户无关）。
        focus_window()
        frame2 = js_async(view, """(async()=>{
          const idle=[];let last=performance.now();
          for(let i=0;i<4;i++){await new Promise(r=>requestAnimationFrame(r));
            const now=performance.now();idle.push(Math.round(now-last));last=now;}
          return {idleGaps:idle};})()""", timeout=15)
        print(f"[debug] 前台焦点帧节奏:", json.dumps(frame2), flush=True)
        # 渲染模式自证：software 类是否真的挂上了、弹窗动画是否真的被关掉
        env = js(view, """({mode:window.nanqiRenderMode||null,cls:document.documentElement.className,
          dlgAnim:getComputedStyle(document.querySelector('#import-dialog')).animationName,
          heapMB:performance.memory?Math.round(performance.memory.usedJSHeapSize/1048576):-1,
          hasGc:typeof gc==='function'})""")
        print("[debug] 渲染模式与堆:", json.dumps(env), flush=True)
        # GC 归因：gc() 后立刻量同一操作。骤降 → 毛刺来自 GC；不变 → 真实渲染成本
        gced = js_async(view, """(async()=>{
          if(typeof gc==='function')gc();
          const dlg=document.querySelector('#import-dialog');
          let t=performance.now();document.querySelector('#import-anything').click();
          for(;;){await new Promise(r=>requestAnimationFrame(r));if(dlg.open)break;
            if(performance.now()-t>5000)return [-1];}
          const a=Math.round(performance.now()-t);
          t=performance.now();dlg.querySelector('.close-dialog').click();
          for(;;){await new Promise(r=>requestAnimationFrame(r));if(!dlg.open)break;
            if(performance.now()-t>5000)return [-2];}
          return {openAfterGc:a,closeAfterGc:Math.round(performance.now()-t)};})()""", timeout=20)
        print("[debug] gc() 后弹窗开合:", json.dumps(gced), flush=True)
        # 归因分解：MutationObserver 在 renderNow 改 class 的同步任务结束后立刻触发
        # （微任务时机），于是 flipMs ≈ renderNow 纯 JS 时长，frameMs-flip ≈ 布局+光栅。
        navsplit = js_async(view, """(async()=>{
          async function measure(sel){
            const el=document.querySelector(sel);
            let flip=0;const t0=performance.now();
            const mo=new MutationObserver(()=>{flip=performance.now()-t0;});
            mo.observe(el,{attributes:true,attributeFilter:['class']});
            el.click();
            while(!flip&&performance.now()-t0<5000)await new Promise(r=>setTimeout(r,0));
            mo.disconnect();
            const flipMs=Math.round(flip);
            await new Promise(r=>requestAnimationFrame(r));
            return {flipMs,frameMs:Math.round(performance.now()-t0)};
          }
          const out={};
          await measure('.nav-item[data-view=today]');
          out.calendar=await measure('.nav-item[data-view=calendar]');
          out.inboxFirst=await measure('.nav-item[data-view=inbox]');
          out.calendar2=await measure('.nav-item[data-view=calendar]');
          out.inboxSecond=await measure('.nav-item[data-view=inbox]');
          out.boardFirst=await measure('.segmented [data-mode=board]');
          out.listSecond=await measure('.segmented [data-mode=list]');
          return out;})()""", timeout=60)
        print("[debug] 首访/复访分解(JS段 vs 帧):", json.dumps(navsplit), flush=True)
        # 打开过程中的长任务快照（真实弹窗那一次的）
        lts = js(view, "__probe.longtasks.slice(-8)")
        print("[debug] 最近长任务 [start,ms]:", json.dumps(lts), flush=True)
        failure = 0

    # ── GPU 渲染模式定性实验（gpu-exp）───────────────────────────────────────
    # board/list/agenda 切换秒级卡顿的归因：用 NANQI_WEBENGINE_GPU=1 环境变量
    # 强制 GPU 模式启动本探针，把同一组测量再量一遍——
    #   快 → 瓶颈是软件光栅，修法 = 减少光栅面积（content-visibility 路线）；
    #   慢 → 瓶颈是布局/CSS 本身，修法 = 改样式结构。
    if MODE == "gpu-exp":
        if not _bg_done and time.monotonic() - t_launch < 185:
            print("[gpu-exp] 等待后台更新链收尾…", flush=True)
            while not _bg_done and time.monotonic() - t_launch < 190:
                pump(0.5)
        focus_window()
        pump(2.0)
        env = js(view, """({mode:window.nanqiRenderMode||null,
          cls:document.documentElement.className,
          dlgAnim:getComputedStyle(document.querySelector('#import-dialog')).animationName,
          hasBoardLayout:!!window.NanqiBoardLayout})""")
        print("[gpu-exp] 渲染环境:", json.dumps(env), flush=True)
        js(view, "(()=>{document.querySelector('.nav-item[data-view=calendar]').click();return true})()")
        pump(0.5)
        mode_samples: dict[str, list] = {}
        for m in ("week", "matrix", "list", "board", "agenda"):
            for _ in range(2):
                ok = js_async(view, f"""(async()=>{{
                  const b=document.querySelector('.segmented [data-mode="{m}"]');
                  const t=performance.now();b.click();
                  for(;;){{await new Promise(r=>requestAnimationFrame(r));if(b.classList.contains('active'))break;
                    if(performance.now()-t>15000)return -1;}}
                  return Math.round(performance.now()-t);}})()""", timeout=30)
                mode_samples.setdefault(m, []).append(ok)
        for m, samples in mode_samples.items():
            print(report("mode-" + m, samples), flush=True)
        split = js_async(view, """(async()=>{
          async function measure(sel){
            const el=document.querySelector(sel);
            let flip=0;const t0=performance.now();
            const mo=new MutationObserver(()=>{flip=performance.now()-t0;});
            mo.observe(el,{attributes:true,attributeFilter:['class']});
            el.click();
            while(!flip&&performance.now()-t0<15000)await new Promise(r=>setTimeout(r,0));
            mo.disconnect();
            const flipMs=Math.round(flip);
            await new Promise(r=>requestAnimationFrame(r));
            return {flipMs,frameMs:Math.round(performance.now()-t0)};
          }
          return {listFirst:await measure('.segmented [data-mode=list]'),
                  boardFirst:await measure('.segmented [data-mode=board]'),
                  listSecond:await measure('.segmented [data-mode=list]'),
                  boardSecond:await measure('.segmented [data-mode=board]')};})()""", timeout=90)
        print("[gpu-exp] 分解(JS段 vs 帧):", json.dumps(split), flush=True)
        bl = js(view, "({stats:window.NanqiBoardLayout?window.NanqiBoardLayout.stats:null,"
                     "last:window.NanqiBoardLayout?window.NanqiBoardLayout.last:null})")
        print("[gpu-exp] board-layout:", json.dumps(bl), flush=True)
        for label, scroller in (("list", "#calendar"), ("board", ".board-grid .board-list")):
            for _ in range(2):
                result = js_async(view, """(async()=>{
                  const b=document.querySelector('.segmented [data-mode=%s]');
                  if(!b.classList.contains('active')){
                    const tW=performance.now();b.click();
                    for(;;){await new Promise(r=>requestAnimationFrame(r));if(b.classList.contains('active'))break;
                      if(performance.now()-tW>15000)return -3;}
                    await new Promise(r=>requestAnimationFrame(r));
                  }
                  const el=document.querySelector('%s');
                  el.scrollTop=0;let frames=0,maxGap=0,last=performance.now();
                  const t0=performance.now();
                  for(;;){await new Promise(r=>requestAnimationFrame(r));const gap=performance.now()-last;
                    if(gap>maxGap)maxGap=gap;last=performance.now();frames++;
                    el.scrollTop+=el.clientHeight*0.55;
                    if(el.scrollTop+el.clientHeight>=el.scrollHeight-2)break;
                    if(performance.now()-t0>8000)return -1;}
                  return {ms:Math.round(performance.now()-t0),frames,maxGap:Math.round(maxGap)};})()"""
                          % (label, scroller), timeout=30)
                print(f"[PERF] gpu-scroll-{label}: {json.dumps(result)}", flush=True)
        lts = js(view, "__probe.longtasks.slice(-12)")
        print("[gpu-exp] 最近长任务 [start,ms]:", json.dumps(lts), flush=True)
        print("[PERF] gpu-exp done", flush=True)

    # ── 软件渲染光栅归因实验（paint-exp，软件模式下运行）─────────────────────
    # GPU 对照已证明软件模式下 list/board/agenda 的切换耗时几乎全是「产帧」
    # （JS 段只有 45-86ms）。这里用「无内容变化的全窗损伤」把纯光栅成本从切换
    # 成本里拆出来，再用探针类逐项关掉可疑光栅原语（大阴影/圆角/渐变底），
    # 看哪一项把成本打下来——打下来的那项就是软件模式要收紧的样式。
    # 注意：不能给逐行 content-visibility（HANDOVER 记录软件渲染下曾测得 ~6s）。
    if MODE == "paint-exp":
        if not _bg_done and time.monotonic() - t_launch < 185:
            print("[paint-exp] 等待后台更新链收尾…", flush=True)
            while not _bg_done and time.monotonic() - t_launch < 190:
                pump(0.5)
        focus_window()
        pump(2.0)
        js(view, "(()=>{document.querySelector('.nav-item[data-view=calendar]').click();return true})()")
        pump(0.5)
        paint = js_async(view, """(async()=>{
          const inject=(id,css)=>{let s=document.getElementById(id);
            if(!s){s=document.createElement('style');s.id=id;document.head.append(s);}
            s.textContent=css;};
          const remove=id=>{const s=document.getElementById(id);if(s)s.remove();};
          // 全窗损伤两次，取第二次的 b：b = 损伤帧的布局+光栅时长（内容未变）。
          async function damage(){
            document.body.style.outline='1px solid transparent';
            let last=performance.now();
            await new Promise(r=>requestAnimationFrame(r));
            await new Promise(r=>requestAnimationFrame(r));
            const b=Math.round(performance.now()-last);
            document.body.style.outline='';
            await new Promise(r=>requestAnimationFrame(r));
            return b;
          }
          async function modeSwitch(m){
            const b=document.querySelector('.segmented [data-mode='+m+']');
            const t=performance.now();b.click();
            for(;;){await new Promise(r=>requestAnimationFrame(r));if(b.classList.contains('active'))break;
              if(performance.now()-t>15000)return -1;}
            await new Promise(r=>requestAnimationFrame(r));
            return Math.round(performance.now()-t);
          }
          const variants={
            noshadow:'.probe-noshadow .planner,.probe-noshadow .list-view,.probe-noshadow .day-panel-inner,.probe-noshadow .week-focus,.probe-noshadow .board-column,.probe-noshadow .quadrant,.probe-noshadow .stat-card{box-shadow:none!important}',
            noradius:'.probe-noradius .planner,.probe-noradius .list-view,.probe-noradius .day-panel-inner,.probe-noradius .week-focus,.probe-noradius .board-column,.probe-noradius .quadrant,.probe-noradius .task-row,.probe-noradius .agenda-item,.probe-noradius .board-card,.probe-noradius .event,.probe-noradius .day-cell{border-radius:0!important}',
            nobg:'.probe-nobg body{background:#fff!important}'};
          const out={};
          for(const m of ['list','week','board','agenda']){
            const entry={switchMs:await modeSwitch(m)};
            await damage();
            entry.rasterMs=await damage();
            for(const [name,css] of Object.entries(variants)){
              inject('probe-'+name,css);
              document.documentElement.classList.add('probe-'+name);
              await damage();
              entry[name+'Ms']=await damage();
              document.documentElement.classList.remove('probe-'+name);
              remove('probe-'+name);
            }
            out[m]=entry;
          }
          return out;})()""", timeout=300)
        print("[paint-exp] 光栅归因:", json.dumps(paint, indent=1), flush=True)
        print("[PERF] paint-exp done", flush=True)

    # ── content-visibility 软件模式 A/B（cv-exp，软件模式下运行）──────────────
    # board-layout.js 只在 GPU 模式启用（HANDOVER 记录软件渲染逐行 CV 曾 ~6s）。
    # 但那是「裸 CV」时代的数字；现行机制是「先实测尺寸→应用占位→几何校验，
    # 失配即回退」。这里在**软件渲染**下用 JS 把 nanqiRenderMode 临时改成 gpu
    # 单独启用该机制（CSS 入场动画门控走 html.software 类，不受影响），
    # 量：基线切换 vs 机制启用后的切换、滚动 maxGap、几何是否失配。
    # 若启用后明显更快且无失配 → 拆门禁；若复现 ~6s 或失配 → 保持门禁。
    if MODE == "cv-exp":
        if not _bg_done and time.monotonic() - t_launch < 185:
            print("[cv-exp] 等待后台更新链收尾…", flush=True)
            while not _bg_done and time.monotonic() - t_launch < 190:
                pump(0.5)
        focus_window()
        pump(2.0)
        js(view, "(()=>{document.querySelector('.nav-item[data-view=calendar]').click();return true})()")
        pump(0.5)

        def switch_sample(m):
            return js_async(view, """(async()=>{
              const b=document.querySelector('.segmented [data-mode=%s]');
              const t=performance.now();b.click();
              for(;;){await new Promise(r=>requestAnimationFrame(r));if(b.classList.contains('active'))break;
                if(performance.now()-t>15000)return -1;}
              await new Promise(r=>requestAnimationFrame(r));
              return Math.round(performance.now()-t);})()""" % m, timeout=30)

        def scroll_pass(m):
            return js_async(view, """(async()=>{
              const b=document.querySelector('.segmented [data-mode=%s]');
              if(!b.classList.contains('active')){
                const tW=performance.now();b.click();
                for(;;){await new Promise(r=>requestAnimationFrame(r));if(b.classList.contains('active'))break;
                  if(performance.now()-tW>15000)return -3;}
                await new Promise(r=>requestAnimationFrame(r));
              }
              const el=document.querySelector('#calendar');
              el.scrollTop=0;let frames=0,maxGap=0,last=performance.now();
              const t0=performance.now();
              for(;;){await new Promise(r=>requestAnimationFrame(r));const gap=performance.now()-last;
                if(gap>maxGap)maxGap=gap;last=performance.now();frames++;
                el.scrollTop+=el.clientHeight*0.55;
                if(el.scrollTop+el.clientHeight>=el.scrollHeight-2)break;
                if(performance.now()-t0>10000)return -1;}
              return {ms:Math.round(performance.now()-t0),frames,maxGap:Math.round(maxGap)};})()""" % m,
                timeout=40)

        def damage_b():
            # 全窗损伤（内容不变），b = 损伤帧布局+光栅时长；先空跑一趟热身。
            return js_async(view, """(async()=>{
              async function once(){
                document.body.style.outline='1px solid transparent';
                const t=performance.now();
                await new Promise(r=>requestAnimationFrame(r));
                await new Promise(r=>requestAnimationFrame(r));
                document.body.style.outline='';
                await new Promise(r=>requestAnimationFrame(r));
                return Math.round(performance.now()-t);
              }
              await once();
              return await once();})()""", timeout=40)

        result = {}
        for m in ("list", "board"):
            base = [switch_sample(m) for _ in range(2)]
            dmg = [damage_b() for _ in range(2)]
            result[m] = {"baseSwitch": base, "baseDamage": dmg}
        print("[cv-exp] 基线（机制关闭）:", json.dumps(result), flush=True)

        js(view, "(()=>{window.nanqiRenderMode='gpu'})()")
        for m in ("list", "board"):  # 两次暖机：触发空闲实测并写缓存
            switch_sample(m)
        pump(3.0)  # 空闲测量分片跑完
        stats = js(view, "({stats:window.NanqiBoardLayout?.stats,last:window.NanqiBoardLayout?.last})")
        print("[cv-exp] 机制状态:", json.dumps(stats), flush=True)
        for m in ("list", "board"):
            withcv = [switch_sample(m) for _ in range(2)]
            dmg = [damage_b() for _ in range(2)]
            result[m]["cvSwitch"] = withcv
            result[m]["cvDamage"] = dmg
        result["scrollListBase"] = scroll_pass("list")
        pump(1.0)
        result["scrollListCv"] = scroll_pass("list")
        print("[cv-exp] 机制启用后:", json.dumps(result, indent=1), flush=True)
        mismatch = js(view, "window.NanqiBoardLayout?.last?.geometryMismatch||null")
        print("[cv-exp] 几何失配:", json.dumps(mismatch), flush=True)
        js(view, "(()=>{window.nanqiRenderMode='software'})()")
        print("[PERF] cv-exp done", flush=True)

    # ── 交互相位 ─────────────────────────────────────────────────────────────
    if MODE in ("interact", "all"):
        if not _bg_done and time.monotonic() - t_launch < 185:
            print("[interact] 等待后台更新链收尾（爬取吃 CPU，不能叠在测量上）…", flush=True)
            while not _bg_done and time.monotonic() - t_launch < 190:
                pump(0.5)
        focus_window()
        pump(2.0)
        js(view, "(()=>{document.querySelector('.nav-item[data-view=calendar]').click();return true})()")
        pump(0.5)

        # 视图切换（真实侧栏点击）
        nav_samples: dict[str, list] = {}
        for v in ("today", "inbox", "done", "calendar"):
            for _ in range(3):
                ok = js_async(view, f"""(async()=>{{
                  const b=document.querySelector('.nav-item[data-view="{v}"]');
                  const t=performance.now();b.click();
                  for(;;){{await new Promise(r=>requestAnimationFrame(r));
                    if(b.classList.contains('active')&&document.querySelector('#page-title').textContent.length>0)break;
                    if(performance.now()-t>5000)return -1;}}
                  return Math.round(performance.now()-t);}})()""")
                nav_samples.setdefault(v, []).append(ok)
                if ok == -1:
                    failure += 1
        for v, samples in nav_samples.items():
            print(report("nav-" + v, samples), flush=True)

        # 日历内部模式切换
        mode_samples: dict[str, list] = {}
        for m in ("list", "week", "board", "matrix", "agenda"):
            for _ in range(2):
                ok = js_async(view, f"""(async()=>{{
                  const b=document.querySelector('.segmented [data-mode="{m}"]');
                  const t=performance.now();b.click();
                  for(;;){{await new Promise(r=>requestAnimationFrame(r));if(b.classList.contains('active'))break;
                    if(performance.now()-t>5000)return -1;}}
                  return Math.round(performance.now()-t);}})()""")
                mode_samples.setdefault(m, []).append(ok)
                if ok == -1:
                    failure += 1
        for m, samples in mode_samples.items():
            print(report("mode-" + m, samples), flush=True)

        # 新建日程弹窗 → 手动 → 编辑器 → 关闭，完整链 ×12
        ws_before = tree_sample()["mem"]
        chain_open, chain_swap, chain_close = [], [], []
        for _ in range(12):
            result = js_async(view, """(async()=>{
              const dlg=document.querySelector('#import-dialog'), ed=document.querySelector('#editor');
              let t=performance.now();document.querySelector('#import-anything').click();
              for(;;){await new Promise(r=>requestAnimationFrame(r));if(dlg.open)break;
                if(performance.now()-t>5000)return [-1];}
              const a=Math.round(performance.now()-t);
              t=performance.now();dlg.querySelector('[data-import=manual]').click();
              for(;;){await new Promise(r=>requestAnimationFrame(r));if(ed.open&&!dlg.open)break;
                if(performance.now()-t>5000)return [-2];}
              const b=Math.round(performance.now()-t);
              t=performance.now();ed.querySelector('.close-dialog').click();
              for(;;){await new Promise(r=>requestAnimationFrame(r));if(!ed.open)break;
                if(performance.now()-t>5000)return [-3];}
              return [a,b,Math.round(performance.now()-t)];})()""", timeout=30)
            if -1 in result or -2 in result or -3 in result:
                failure += 1
            else:
                chain_open.append(result[0])
                chain_swap.append(result[1])
                chain_close.append(result[2])
        print(report("chain-import-dialog-open", chain_open), flush=True)
        print(report("chain-manual-to-editor", chain_swap), flush=True)
        print(report("chain-editor-close", chain_close), flush=True)
        ws_after = tree_sample()["mem"]
        print(f"[PERF] editor-chain 12x: working set {ws_before//1048576}MB -> {ws_after//1048576}MB "
              f"(delta {(ws_after-ws_before)//1048576}MB)", flush=True)

        # 工具面板开合 ×10
        tools_open, tools_close = [], []
        for _ in range(10):
            ok = js_async(view, """(async()=>{
              const btn=document.querySelector('#tools-button'), panel=document.querySelector('#tools-panel');
              let t=performance.now();btn.click();
              for(;;){await new Promise(r=>requestAnimationFrame(r));if(!panel.hidden)break;
                if(performance.now()-t>4000)return -1;}
              const a=Math.round(performance.now()-t);
              t=performance.now();btn.click();
              for(;;){await new Promise(r=>requestAnimationFrame(r));if(panel.hidden)break;
                if(performance.now()-t>4000)return -2;}
              return [a,Math.round(performance.now()-t)];})()""")
            if -1 in ok or -2 in ok:
                failure += 1
            else:
                tools_open.append(ok[0])
                tools_close.append(ok[1])
        print(report("tools-open", tools_open), flush=True)
        print(report("tools-close", tools_close), flush=True)

        # 任务勾选 ×8（list 模式下真实 IPC 落盘）
        focus_window()
        js(view, "(()=>{const b=document.querySelector('.segmented [data-mode=list]');if(!b.classList.contains('active'))b.click();return true})()")
        pump(0.3)
        toggle_on, toggle_off = [], []
        for _ in range(8):
            ok = js_async(view, """(async()=>{
              const all=document.querySelectorAll('#calendar .task-check');
              if(!all.length)return -1;
              const target=Array.from(all).find(c=>!c.classList.contains('checked'))||all[0];
              const id=target.getAttribute('data-toggle');
              let t=performance.now();target.click();
              for(;;){await new Promise(r=>requestAnimationFrame(r));
                const b=document.querySelector('[data-toggle="'+id+'"]');
                if(b&&b.classList.contains('checked'))break;
                if(performance.now()-t>5000)return -2;}
              const a=Math.round(performance.now()-t);
              t=performance.now();
              const fresh=document.querySelector('[data-toggle="'+id+'"]');
              if(!fresh)return -4;
              fresh.click();
              for(;;){await new Promise(r=>requestAnimationFrame(r));
                const b2=document.querySelector('[data-toggle="'+id+'"]');
                if(b2&&!b2.classList.contains('checked'))break;
                if(performance.now()-t>5000)return -3;}
              return [a,Math.round(performance.now()-t)];})()""")
            if isinstance(ok, int):
                failure += 1
            else:
                toggle_on.append(ok[0])
                toggle_off.append(ok[1])
        print(report("task-toggle-on", toggle_on), flush=True)
        print(report("task-toggle-off", toggle_off), flush=True)

        # 搜索过滤 + 清除 ×3（基线相对计数：搜索后条数必须变少，清除后恢复基线）
        search_hit, search_clear = [], []
        for _ in range(3):
            ok = js_async(view, """(async()=>{
              const input=document.querySelector('#search'), row=document.querySelector('#search-row');
              const base=document.querySelectorAll('#calendar .task-check').length;
              if(!base)return -3;
              let t=performance.now();
              if(row.hidden){document.querySelector('#search-button').click();
                for(;;){await new Promise(r=>requestAnimationFrame(r));if(!row.hidden)break;}}
              input.value='perf-t';input.dispatchEvent(new Event('input',{bubbles:true}));
              for(;;){await new Promise(r=>requestAnimationFrame(r));
                const n=document.querySelectorAll('#calendar .task-check').length;
                if(n>0&&n<base)break;
                if(performance.now()-t>5000)return -1;}
              const a=Math.round(performance.now()-t);
              t=performance.now();document.querySelector('#clear-search').click();
              for(;;){await new Promise(r=>requestAnimationFrame(r));
                if(document.querySelectorAll('#calendar .task-check').length===base)break;
                if(performance.now()-t>5000)return -2;}
              return [a,Math.round(performance.now()-t)];})()""")
            if isinstance(ok, int):
                failure += 1
            else:
                search_hit.append(ok[0])
                search_clear.append(ok[1])
        print(report("search-filter", search_hit), flush=True)
        print(report("search-clear", search_clear), flush=True)

        # 清单滚动 ×4 趟（软件渲染全量重绘路径）
        for _ in range(4):
            result = js_async(view, """(async()=>{const el=document.querySelector('#calendar');
              el.scrollTop=0;let frames=0,maxGap=0,last=performance.now();
              const t0=performance.now();
              for(;;){await new Promise(r=>requestAnimationFrame(r));const gap=performance.now()-last;
                if(gap>maxGap)maxGap=gap;last=performance.now();frames++;
                el.scrollTop+=el.clientHeight*0.55;
                if(el.scrollTop+el.clientHeight>=el.scrollHeight-2)break;
                if(performance.now()-t0>6000)return -1;}
              return {ms:Math.round(performance.now()-t0),frames,maxGap:Math.round(maxGap),
                      longtasks:__probe.longtasks.length};})()""", timeout=20)
            if result == -1:
                failure += 1
            else:
                print(f"[PERF] scroll-pass: {result['ms']}ms frames={result['frames']} "
                      f"maxGap={result['maxGap']}ms totalLongtasks={result['longtasks']}", flush=True)

        # 设置弹窗开合 ×5、统计弹窗开合 ×3
        focus_window()
        settings_open, settings_close = [], []
        for _ in range(5):
            ok = js_async(view, """(async()=>{
              const dlg=document.querySelector('#settings-dialog');
              let t=performance.now();document.querySelector('#settings-button').click();
              for(;;){await new Promise(r=>requestAnimationFrame(r));if(dlg.open)break;
                if(performance.now()-t>5000)return -1;}
              const a=Math.round(performance.now()-t);
              t=performance.now();document.querySelector('#settings-close').click();
              for(;;){await new Promise(r=>requestAnimationFrame(r));if(!dlg.open)break;
                if(performance.now()-t>5000)return -2;}
              return [a,Math.round(performance.now()-t)];})()""")
            if ok == -1 or ok == -2:
                failure += 1
            else:
                settings_open.append(ok[0])
                settings_close.append(ok[1])
        print(report("settings-open", settings_open), flush=True)
        print(report("settings-close", settings_close), flush=True)
        stats_open, stats_close = [], []
        for _ in range(3):
            ok = js_async(view, """(async()=>{
              const dlg=document.querySelector('#stats-dialog');
              let t=performance.now();document.querySelector('[data-action=stats]').click();
              for(;;){await new Promise(r=>requestAnimationFrame(r));if(dlg.open)break;
                if(performance.now()-t>5000)return -1;}
              const a=Math.round(performance.now()-t);
              t=performance.now();dlg.querySelector('.close-dialog').click();
              for(;;){await new Promise(r=>requestAnimationFrame(r));if(!dlg.open)break;
                if(performance.now()-t>5000)return -2;}
              return [a,Math.round(performance.now()-t)];})()""")
            if ok == -1 or ok == -2:
                failure += 1
            else:
                stats_open.append(ok[0])
                stats_close.append(ok[1])
        print(report("stats-open", stats_open), flush=True)
        print(report("stats-close", stats_close), flush=True)

        print("[PERF] interactions done", flush=True)

    # ── 空闲契约相位 ─────────────────────────────────────────────────────────
    if MODE in ("idle", "all"):
        # 等到启动后 200 秒再测：90 秒触发的后台更新链（加载失败最坏也要
        # ~180s 才走完看门狗）必须已经收尾，这里量的才是真正的空闲稳态。
        wait_left = (t_launch + 200.0) - time.monotonic()
        if wait_left > 0:
            print(f"[idle] 等待后台更新链收尾（{wait_left:.0f}s）…", flush=True)
            pump(wait_left)
        focus_window()  # 等待期间焦点可能被抢走：量空闲 CPU 前强制回前台
        pump(3.0)  # 归于静止

        js(view, "(()=>{document.body.focus&&document.body.focus();return true})()")
        anims = js(view, "document.getAnimations?document.getAnimations().length:-1")
        a = tree_sample()
        pump(25.0)
        b = tree_sample()
        wall = 25.0
        cpu_pct = (b["cpu"] - a["cpu"]) / wall * 100.0
        print(f"[idle] CPU（整树，含渲染子进程）: {cpu_pct:.1f}% of one core  "
              f"(pids={b['pids']} mem={b['mem']//1048576}MB)", flush=True)
        print(f"[idle] 页面残留动画数: {anims}", flush=True)
        if cpu_pct > 5.0:
            failure += 1
        if anims not in (0, -1):
            failure += 1
        anims2 = js(view, "document.getAnimations?document.getAnimations().length:-1")
        print(f"[idle] 二次检查残留动画: {anims2}", flush=True)

    # ── 稳定性汇总 ───────────────────────────────────────────────────────────
    errors = js(view, "__probe.errors")
    longtasks = js(view, "__probe.longtasks")
    print(f"[stab] 页面错误/未处理拒绝: {len(errors)}", flush=True)
    for e in errors[:10]:
        print("   -", e, flush=True)
    if longtasks:
        worst = sorted(longtasks, key=lambda x: -x[1])[:10]
        print(f"[stab] 长任务(>50ms) 共 {len(longtasks)} 个；最重 10 个 [start,duration]:", flush=True)
        for s, d in worst:
            print(f"   - start={s}ms duration={d}ms", flush=True)
    else:
        print("[stab] 长任务(>50ms): 0", flush=True)

    controller.request_quit()
    pump(1.5)
    print(f"[done] failures={failure}", flush=True)
    sys.exit(1 if failure else 0)
