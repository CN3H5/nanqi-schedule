"""渐进填充完整性回归探针（软件渲染）。

以 GPU 模式重渲染的 DOM 数量为基准（填充路径与非填充路径必须一致），
覆盖三条危险路径：填充结束后完整性、填充中搜索重渲染、填充中勾选重渲染。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
temp = tempfile.TemporaryDirectory(prefix='nanqi-fill-verify-')
os.environ['NANQI_DATA_DIR'] = temp.name
os.environ['NANQI_WEBENGINE_SOFTWARE'] = '1'

from nanqi import webengine
webengine.prepare_webengine()
from PySide6 import QtWebEngineWidgets  # noqa: F401
from PySide6.QtWidgets import QApplication
from nanqi.controller import AppController
from nanqi.core.state import validate_state

app = QApplication([])
app.setQuitOnLastWindowClosed(False)
controller = AppController(app, start_hidden=True)
tasks = []
for i in range(800):
    tasks.append(dict(id=f'fill-{i}', title=f'Fill check {i}',
        date=(date.today()+timedelta(days=i % 28)).isoformat(),
        time=f'{i % 24:02d}:00', duration=30, reminder=-1,
        category=['work', 'study', 'life'][i % 3], priority='normal',
        notes='', done=False, createdAt=1700000000000+i, updatedAt=1700000000000+i))
tasks = validate_state({**controller.store.state, 'tasks': tasks})['tasks']
controller.store.change(lambda s: s['tasks'].extend(tasks))
window = controller.main_window
window.resize(1400, 900)
window.show()
page = window.view.page()

def pump(seconds=.1):
    until = time.monotonic()+seconds
    while time.monotonic() < until:
        app.processEvents()
        time.sleep(.005)

def js(expression):
    result = []
    page.runJavaScript('JSON.stringify(('+expression+'))', result.append)
    until = time.monotonic()+10
    while not result and time.monotonic() < until:
        pump(.02)
    assert result, 'JavaScript callback timeout: '+expression
    return json.loads(result[0]) if result[0] is not None else None

def wait(expression, timeout=15):
    until = time.monotonic()+timeout
    while time.monotonic() < until:
        if js(expression):
            return
        pump(.05)
    raise AssertionError('Timeout: '+expression)

failures = []

def check(name, actual, expected):
    ok = actual == expected
    print(('PASS' if ok else 'FAIL'), name, 'actual=', actual, 'expected=', expected, flush=True)
    if not ok:
        failures.append(name)

# GPU 基准：关掉渐进填充重渲染同一视图，DOM 数量即全量真值。
ORACLE = ('(()=>{window.nanqiRenderMode="gpu";view="calendar";mode="MODE";renderNow();'
          'return document.querySelectorAll("SEL").length})()')
RESTORE = '(()=>{window.nanqiRenderMode="software";view="calendar";mode="MODE";renderNow();return true})()'

try:
    wait('typeof state!=="undefined"&&!!state')

    js('(()=>{document.querySelector(\'[data-mode="list"]\').click();return true})()')
    pump(5)
    rows = js('document.querySelectorAll("#calendar .list-view .task-row").length')
    groups = js('(()=>{const v=document.querySelector("#calendar .list-view");'
                'return {dom:v?v.children.length:-1,cache:(typeof calCache!=="undefined"&&calCache[0])?calCache[0].length:-1}})()')
    check('list cache aligned with DOM', groups['dom'], groups['cache'])
    oracle = js(ORACLE.replace('MODE', 'list').replace('SEL', '#calendar .list-view .task-row'))
    check('list rows complete', rows, oracle)
    js(RESTORE.replace('MODE', 'list'))
    pump(5)

    # 填充进行中搜索：重渲染打断填充，结束后行数仍与基准一致。
    js('(()=>{const s=document.querySelector("#search");s.value="Fill check 7";'
       's.dispatchEvent(new Event("input"));return true})()')
    pump(4)
    rows_q = js('document.querySelectorAll("#calendar .list-view .task-row").length')
    oracle_q = js(ORACLE.replace('MODE', 'list').replace('SEL', '#calendar .list-view .task-row'))
    check('list rows after mid-fill query', rows_q, oracle_q)
    check('query filtered something', oracle_q > 0, True)
    js('(()=>{const s=document.querySelector("#search");s.value="";'
       's.dispatchEvent(new Event("input"));return true})()')
    pump(3)

    js('(()=>{document.querySelector(\'[data-mode="board"]\').click();return true})()')
    pump(5)
    cards = js('document.querySelectorAll("#calendar .board-card").length')
    columns = js('document.querySelectorAll("#calendar .board-grid > .board-column").length')
    check('board columns intact', columns, 3)
    oracle_b = js(ORACLE.replace('MODE', 'board').replace('SEL', '#calendar .board-card'))
    check('board cards complete', cards, oracle_b)
    js(RESTORE.replace('MODE', 'board'))
    pump(4)

    # 填充进行中勾选：重渲染后行数与数据状态都一致。
    js('(()=>{document.querySelector(\'[data-mode="list"]\').click();return true})()')
    pump(.35)
    js('(()=>{const row=document.querySelector("#calendar .list-view .task-check");'
       'if(row)row.click();return true})()')
    pump(4)
    rows_t = js('document.querySelectorAll("#calendar .list-view .task-row").length')
    oracle_t = js(ORACLE.replace('MODE', 'list').replace('SEL', '#calendar .list-view .task-row'))
    check('list rows after mid-fill toggle', rows_t, oracle_t)
    done = js('state.tasks.filter(t=>t.done).length')
    check('toggle persisted', done, 1)
    print('RESULT', 'PASS' if not failures else 'FAIL: '+', '.join(failures), flush=True)
finally:
    controller.request_quit()
