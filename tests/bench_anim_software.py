"""bench_anim_software.py —— 实测被门控动画在软件渲染下的逐帧成本。

v0.6.2 把弹窗出入场 / 视图入场 / popover 动画按 html.software 整体禁掉，之后落地了
 aurora 背景独立层（2026-12-05）与分块渲染两笔大优化，重绘成本格局已变。本探针
 用 rAF 时间戳采样重新测量每个动画的真实帧耗（软件渲染下 rAF 节拍即光栅节拍），
 为「哪些门控可以解除、哪些必须保留」提供数据。

用法：
    py -X utf8 tests/bench_anim_software.py            # 400 项种子数据
    py -X utf8 tests/bench_anim_software.py --tasks 800

绝不触碰用户数据目录。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

parser = argparse.ArgumentParser(__doc__)
parser.add_argument('--tasks', type=int, default=400)
args = parser.parse_args()

temp = tempfile.TemporaryDirectory(prefix='nanqi-anim-')
os.environ['NANQI_DATA_DIR'] = temp.name

from nanqi import webengine  # noqa: E402

webengine.prepare_webengine()
from PySide6 import QtWebEngineWidgets  # noqa: E402,F401
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from nanqi.controller import AppController  # noqa: E402
from nanqi.core.state import validate_state  # noqa: E402

app = QApplication([])
app.setQuitOnLastWindowClosed(False)
controller = AppController(app, start_hidden=True)

tasks = []
for i in range(args.tasks):
    tasks.append(dict(id=f'anim-{i}', title=f'动画基准计划 {i}',
        date=(date.today() + timedelta(days=i % 28)).isoformat(),
        time=f'{i % 24:02d}:00', duration=30, reminder=-1,
        category=['work', 'study', 'life'][i % 3], priority='normal',
        notes='动画探针', done=i % 5 == 0,
        createdAt=1700000000000 + i, updatedAt=1700000000000 + i))
tasks = validate_state({**controller.store.state, 'tasks': tasks})['tasks']
controller.store.change(lambda s: s['tasks'].extend(tasks))
window = controller.main_window
window.resize(1400, 900)
window.show()
page = window.view.page()
status = 1

SCRIPT = r'''
window.__animResult = null;
(async () => {
 const css = document.createElement('style'); document.head.append(css);
 // 解除三处软件模式门控（与 style.css 的禁用规则同源同值，只在此探针内生效）。
 css.textContent = [
  'dialog[open]{animation:nanqi-dialog-in var(--dur-sheet) var(--ease-emphasized) both!important}',
  'dialog.closing{animation:nanqi-dialog-out var(--dur-fast) var(--ease-exit) both!important}',
  '.tools-popover,.extras-popover{animation:nanqi-pop-in var(--dur-base) var(--ease-emphasized)!important}',
  '.view-enter{animation:nanqi-view-enter var(--dur-base) var(--ease-emphasized) both!important}',
  '#day-panel .day-panel-inner{animation:nanqi-view-enter var(--dur-slow) var(--ease-emphasized) both!important}'
 ].join('\n');
 const root = document.documentElement;
 const frame = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
 const settle = () => new Promise(r => setTimeout(r, 260));
 let longTasks = 0;
 try { new PerformanceObserver(list => { longTasks += list.getEntries().length; }).observe({entryTypes:['longtask']}); } catch (e) {}
 // rAF 时间戳差分 = 软件渲染下每帧的真实光栅耗时。
 const sample = async ms => {
  const stamps = []; const t0 = performance.now();
  await new Promise(res => { const tick = () => { stamps.push(performance.now()); (performance.now() - t0 < ms) ? requestAnimationFrame(tick) : res(); }; requestAnimationFrame(tick); });
  const d = []; for (let i = 1; i < stamps.length; i++) d.push(Math.round((stamps[i] - stamps[i-1]) * 10) / 10);
  return d;
 };
 const stats = a => { if (!a.length) return {n:0}; const s = a.slice().sort((x,y)=>x-y);
  const q = p => s[Math.min(s.length-1, Math.floor(s.length*p))];
  return {n:s.length, median:s[s.length>>1], p90:q(0.9), max:s[s.length-1], over32:a.filter(x=>x>32).length, over50:a.filter(x=>x>50).length}; };
 const result = {tasks:state.tasks.length, software:root.classList.contains('software'), dpr:devicePixelRatio,
   w:innerWidth, h:innerHeight, targets:{}, longTasksStart:0};
 const openEditor = () => { const b=document.querySelector('[data-action="new"]'); if(!b) throw Error('no new button'); b.click(); return document.getElementById('editor'); };
 const reset = async () => {
  document.querySelectorAll('dialog[open]').forEach(d=>{d.classList.remove('closing');d.close();});
  document.querySelectorAll('.tools-popover').forEach(p=>p.hidden=true);
  root.classList.remove('anim-probing');
  view='calendar'; mode='four'; anchor=monday(new Date()); filter=null; tagFilter=null; query=''; renderNow();
  await settle(); await frame();
 };

 // 1) 弹窗入场（编辑器，最大的一块玻璃面）
 {
  await reset();
  const start = performance.now();
  openEditor();
  const deltas = await sample(460);
  result.targets['dialog-in'] = stats(deltas);
  await reset();
 }

 // 2) 弹窗退场（软件类临时摘除 → closeDialog 走动画分支）
 {
  await reset();
  openEditor(); await settle(); await frame();
  root.classList.remove('software');
  const start = performance.now();
  document.querySelector('#editor .close-dialog').click();
  const deltas = await sample(220);
  root.classList.add('software');
  result.targets['dialog-out'] = stats(deltas);
  await reset();
 }

 // 3) popover 入场（小元素）
 {
  await reset();
  const btn = document.querySelector('#more-options');
  if (!btn) throw Error('no popover trigger');
  const start = performance.now();
  btn.click();
  const deltas = await sample(280);
  result.targets['popover-in'] = stats(deltas);
  await reset();
 }

 // 4) 视图入场（整窗重建 + wrap；临时摘除 software 类让 wrapForAnimation 生效）
 {
  await reset();
  root.classList.remove('software');
  const start = performance.now();
  document.querySelector('[data-mode="week"]').click();
  const deltas = await sample(300);
  root.classList.add('software');
  result.targets['view-enter'] = stats(deltas);
  await reset();
 }

 // 5) 对照组：同一视图切换不做动画（当前线上行为）
 {
  await reset();
  const start = performance.now();
  document.querySelector('[data-mode="week"]').click();
  const deltas = await sample(300);
  result.targets['view-switch-noanim'] = stats(deltas);
  await reset();
 }

 // 6) 对照组：弹窗入场一次性成本（不做动画 = 当前线上行为）
 {
  await reset();
  const start = performance.now();
  openEditor();
  await frame();
  result.targets['dialog-open-noanim'] = {oneShot: Math.round(performance.now() - start)};
  await reset();
 }

 css.remove();
 result.longTasksObserved = longTasks;
 window.__animResult = JSON.stringify(result);
})().catch(e => window.__animResult = JSON.stringify({error:String(e.stack||e)}));
'''

def poll():
    def got(raw):
        global status
        if not raw:
            QTimer.singleShot(100, poll)
            return
        data = json.loads(raw)
        print(json.dumps(data, ensure_ascii=True, indent=2), flush=True)
        status = int('error' in data)
        controller.request_quit()
    page.runJavaScript('window.__animResult || ""', got)

def ready():
    def got(ok):
        if not ok:
            QTimer.singleShot(100, ready)
            return
        page.runJavaScript(SCRIPT)
        poll()
    page.runJavaScript('typeof state!=="undefined" && !!state && state.tasks.length==' + str(args.tasks), got)

QTimer.singleShot(1000, ready)
QTimer.singleShot(120000, controller.request_quit)
app.exec()
sys.exit(status)
