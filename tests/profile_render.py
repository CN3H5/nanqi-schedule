"""profile_render.py —— 页内剖析：一次重渲染/一次点击的时间都花在哪。

注入 N 项计划后，分别测量（都是页内 performance.now 的真实值）：

  1. renderNow()            —— 纯脚本 + DOM 重建
  2. renderNow + rAF×2      —— 再加上软件渲染真正画到屏幕上
  3. nanqi.get()            —— Python 侧快照 + JSON 序列化 + 回传（无渲染）
  4. 各视图的 renderNow     —— 找出最贵的视图

用法：
    python tests/profile_render.py --tasks 800
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TEMP_DATA_DIR = tempfile.mkdtemp(prefix="nanqi-profile-")
os.environ.setdefault("NANQI_DATA_DIR", _TEMP_DATA_DIR)

TASKS = 800
# --css "选择器{...}" 可以在不落盘改样式的前提下试一条性能假设（如 contain）。
EXTRA_CSS = ""
for index, argument in enumerate(sys.argv):
    if argument == "--tasks" and index + 1 < len(sys.argv):
        TASKS = max(0, int(sys.argv[index + 1]))
    if argument == "--css" and index + 1 < len(sys.argv):
        EXTRA_CSS = sys.argv[index + 1]

from nanqi import webengine  # noqa: E402

webengine.prepare_webengine()

from PySide6 import QtWebEngineWidgets  # noqa: E402,F401
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication([])
app.setQuitOnLastWindowClosed(False)

from nanqi.controller import AppController  # noqa: E402

controller = AppController(app, start_hidden=True)
view = controller.main_window.view
controller.main_window.show()

SEED = """
(function(){
  window.__seed = null;
  var today = new Date().toISOString().slice(0,10);
  var base = new Date(today + 'T12:00:00');
  var chain = Promise.resolve();
  for (var i = 0; i < COUNT; i++) {
    (function(i){
      var day = new Date(base.getTime() + (i % 28) * 86400000);
      chain = chain.then(function(){ return window.nanqi.saveTask({
        title: '压测计划 ' + i, date: day.toISOString().slice(0,10),
        time: ('0' + (i % 24)).slice(-2) + ':00',
        duration: 30, category: ['work','study','life'][i % 3], reminder: -1,
        priority: 'normal', notes: 'x' }, 1); });
    })(i);
  }
  chain.then(function(){ window.__seed = 'ok'; })
       .catch(function(e){ window.__seed = 'ERR ' + e.message; });
})()
""".replace("COUNT", str(TASKS))

PROFILE = """
window.__profile = '';
(async function(){
  const med = a => { a = a.slice().sort((x,y)=>x-y); return a[a.length>>1]; };
  const frame = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  const out = {};
  const cal = document.querySelector('#calendar');

  const t1 = [];
  for (let i=0;i<6;i++){ renderNow(); const s=performance.now(); renderNow(); t1.push(performance.now()-s); }
  out.renderNow = med(t1);

  // 1b) 空转两帧的基线（软件渲染下 vsync/合成也占时间，要减掉才算真实绘制成本）
  const tFrame = [];
  for (let i=0;i<6;i++){ const s=performance.now(); await frame(); tFrame.push(performance.now()-s); }
  out.frameOnly = med(tFrame);

  // 1c) 只改动一个小节点后的两帧：增量更新能达到的下限
  const probe = cal.querySelector('[data-task]') || cal.firstElementChild;
  const tTiny = [];
  if (probe) {
    for (let i=0;i<6;i++){
      const s=performance.now();
      probe.classList.toggle('done');
      await frame();
      tTiny.push(performance.now()-s);
    }
    out.tinyChange = med(tTiny);
  } else {
    out.tinyChange = 0;
  }

  const t2 = [];
  for (let i=0;i<5;i++){ renderNow(); const s=performance.now(); renderNow(); await frame(); t2.push(performance.now()-s); }
  out.renderAndPaint = med(t2);

  const t3 = [];
  for (let i=0;i<5;i++){ const s=performance.now(); await window.nanqi.get(); t3.push(performance.now()-s); }
  out.pythonGet = med(t3);

  out.modes = {};
  const pairs = [['calendar','four'],['calendar','week'],['calendar','agenda'],['calendar','board'],['calendar','matrix'],['calendar','list'],['today',''],['done','']];  const sv = view, sm = mode;
  for (const pair of pairs){
    const v = pair[0], m = pair[1];
    view = v; if (m) mode = m;
    const samples=[];
    for (let i=0;i<4;i++){ renderNow(); const s=performance.now(); renderNow(); samples.push(performance.now()-s); }
    out.modes[v + (m?'/'+m:'')] = med(samples);
  }
  // 4b) 各视图的「重建 + 真正绘制」成本（这才是换视图时用户感受到的时间）
  out.modePaints = {};
  for (const pair of pairs){
    const v = pair[0], m = pair[1];
    view = v; if (m) mode = m;
    const samples=[];
    for (let i=0;i<3;i++){ renderNow(); const s=performance.now(); renderNow(); await frame(); samples.push(performance.now()-s); }
    out.modePaints[v + (m?'/'+m:'')] = med(samples);
  }
  view = sv; mode = sm;
  renderNow();

  out.taskCount = state.tasks.length;
  out.nodes = cal.querySelectorAll('*').length;
  out.totalNodes = document.querySelectorAll('*').length;
  window.__profile = JSON.stringify(out);
})().catch(function(e){ window.__profile = JSON.stringify({error: String(e && e.stack || e)}); });
"""


def poll(key: str, then, attempt: int = 0) -> None:
    if attempt > 600:
        print(f"等待 {key} 超时", flush=True)
        controller.request_quit()
        return

    def got(raw):
        if raw in (None, ""):
            QTimer.singleShot(100, lambda: poll(key, then, attempt + 1))
            return
        then(raw)

    view.page().runJavaScript(f"window.{key} || ''", got)


def report(raw: str) -> None:
    data = json.loads(raw)
    if "error" in data:
        print("剖析脚本出错：", data["error"], flush=True)
        controller.request_quit()
        return
    print(f"任务数 {data['taskCount']}   #calendar 节点 {data['nodes']}   全页节点 {data['totalNodes']}")
    print()
    print(f"  renderNow（脚本 + DOM 重建）      {data['renderNow']:8.1f} ms")
    print(f"  空转两帧基线（vsync/合成）        {data['frameOnly']:8.1f} ms")
    print(f"  改动单个节点 + 两帧              {data['tinyChange']:8.1f} ms")
    print(f"  renderNow + 绘制（rAF×2）        {data['renderAndPaint']:8.1f} ms")
    print(f"  Python get() 往返（无渲染）        {data['pythonGet']:8.1f} ms")
    print()
    for name, ms in data["modes"].items():
        print(f"    {name:<20} {ms:8.1f} ms")
    print()
    for name, ms in data.get("modePaints", {}).items():
        print(f"    {name:<20} 重建+绘制 {ms:8.1f} ms")
    controller.request_quit()


def inject_css() -> None:
    if not EXTRA_CSS:
        return
    script = "var s=document.createElement('style');s.id='perf-probe';s.textContent=%s;document.head.appendChild(s);" % json.dumps(EXTRA_CSS)
    view.page().runJavaScript(script)
    print(f"注入实验样式：{EXTRA_CSS}")


def on_seeded(raw: str) -> None:
    if raw != "ok":
        print("种子失败：", raw, flush=True)
        controller.request_quit()
        return
    inject_css()
    view.page().runJavaScript(PROFILE)
    QTimer.singleShot(200, lambda: poll("__profile", report))


if __name__ == "__main__":
    view.loadFinished.connect(
        lambda ok: QTimer.singleShot(400, lambda: view.page().runJavaScript(SEED))
    )
    QTimer.singleShot(300, lambda: poll("__seed", on_seeded))
    QTimer.singleShot(300000, controller.request_quit)
    app.exec()
    shutil.rmtree(_TEMP_DATA_DIR, ignore_errors=True)
