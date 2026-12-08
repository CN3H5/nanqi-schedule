"""Check cached list rows, owner scrolling, focus and same-container updates in real WebEngine."""
import json
import argparse
import os
from pathlib import Path
import sys
import tempfile
import time
from datetime import date, timedelta

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
parser=argparse.ArgumentParser(__doc__)
parser.add_argument('--mixed',action='store_true',help='Include wrapped titles, tags and review badges; exact-layout fallback is allowed')
parser.add_argument('--animations',action='store_true',help='Exercise real entry animations before each geometry check')
args=parser.parse_args()
temp=tempfile.TemporaryDirectory(prefix='nanqi-list-layout-')
os.environ['NANQI_DATA_DIR']=temp.name
from nanqi.webengine import prepare_webengine
prepare_webengine()
from PySide6 import QtWebEngineWidgets  # noqa: F401
from PySide6.QtWidgets import QApplication
from nanqi.controller import AppController

app=QApplication([])
app.setQuitOnLastWindowClosed(False)
controller=AppController(app,start_hidden=True)
tasks=[]
for i in range(800):
    task=dict(id=f'board-{i}',title=('A long title with wrapping text '*3 if args.mixed and i%19==0 else f'Board task {i}'),
        date=(date.today()+timedelta(days=(i%28 if i%2 else -(i%14)))).isoformat(),time=f'{i%24:02d}:00',
        duration=30,reminder=-1,category=['work','study','life'][i%3],
        priority='high' if i%31==0 else 'normal',notes='',done=i%5==0,
        createdAt=1700000000000+i,updatedAt=1700000000000+i)
    if args.mixed and i%17==0:task['tags']=['extra-tag']
    if args.mixed and i%29==0:task['kind']='review'
    tasks.append(task)
controller.store.change(lambda state:state['tasks'].extend(tasks))
window=controller.main_window
window.resize(1400,900)
window.show()
page=window.view.page()

def pump(seconds=.1):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        app.processEvents()
        time.sleep(.005)

def js(expression):
    result=[]
    page.runJavaScript('JSON.stringify(('+expression+'))',result.append)
    until=time.monotonic()+15
    while not result and time.monotonic()<until:pump(.02)
    assert result,'JavaScript callback timeout'
    return json.loads(result[0]) if result[0] else None

def wait(expression):
    until=time.monotonic()+15
    while time.monotonic()<until:
        if js(expression):return
        pump(.1)
    raise AssertionError(('Timeout',expression,js('({last:window.NanqiBoardLayout?.last,stats:window.NanqiBoardLayout?.stats})')))

def draw(target,enabled):
    if args.animations:
        js('(()=>{view="calendar";mode="four";calKey="";renderNow();return true})()')
        pump(.25)
    js('(()=>{window.nanqiRenderMode='+json.dumps('gpu' if enabled else 'software')+';view='+json.dumps(target)+';mode="list";anchor=monday(new Date());calKey="";renderNow();document.querySelector("#calendar").scrollTop=0;return true})()')
    pump(.3)

GEOMETRY=r'''(()=>{
 const box=element=>{const r=element.getBoundingClientRect();return [r.x,r.y,r.width,r.height].map(n=>Math.round(n*1000)/1000);};
 const owner=document.querySelector('#calendar'),list=owner.querySelector('.list-view');
 return {owner:[owner.clientWidth,owner.clientHeight,owner.scrollWidth,owner.scrollHeight],
   list:[list.clientWidth,list.clientHeight,list.scrollWidth,list.scrollHeight],
   rows:[...list.querySelectorAll('.task-row')].map(row=>({id:row.querySelector('[data-task]').dataset.task,box:box(row),info:box(row.querySelector('.task-info'))}))};
})()'''

def focus_cycle():
    js('(()=>{const owner=document.querySelector("#calendar");owner.scrollTop=owner.scrollHeight;return true})()')
    pump(.2)
    return js('(()=>{const owner=document.querySelector("#calendar"),target=owner.querySelector(".list-view .task-info");target.focus();const r=target.getBoundingClientRect(),p=owner.getBoundingClientRect();return {active:document.activeElement===target,visible:r.bottom>p.top&&r.top<p.bottom,height:owner.scrollHeight,listHeight:owner.querySelector(".list-view").scrollHeight}})()')

try:
    wait('typeof state!=="undefined"&&!!state&&state.tasks.length===800&&!!window.NanqiBoardLayout')
    if not args.animations:
        js('(()=>{const s=document.createElement("style");s.textContent=".view-enter,#day-panel .day-panel-inner{animation:none!important}";document.head.append(s);return true})()')
    for width,height in [(1400,900),(1050,720)]:
        window.resize(width,height)
        pump(.3)
        for target in ['calendar','today','done']:
            draw(target,False)
            reference=js(GEOMETRY)
            baseline_focus=focus_cycle()
            draw(target,True)
            pump(1.5)
            draw(target,True)
            wait('(window.NanqiBoardLayout.last.optimized>0)||!!window.NanqiBoardLayout.last.geometryMismatch')
            count=js('document.querySelectorAll(".list-view .task-row[data-board-layout]").length')
            mismatch=js('!!window.NanqiBoardLayout.last.geometryMismatch')
            if mismatch:assert count==0,'Rejected list retained placeholders'
            assert js(GEOMETRY)==reference,(target,width,'row or owner geometry changed',js('window.NanqiBoardLayout.last'))
            result=focus_cycle()
            assert result==baseline_focus,(target,width,'scroll/focus differs',result,baseline_focus)
            print(f'PASS {target} {width}x{height}: cached={count} fallback={mismatch}; exact geometry, scroll and focus match',flush=True)

    draw('calendar',True)
    task_id=js('document.querySelector(".list-view .task-info").dataset.task')
    js('(()=>{window.__oldList=document.querySelector(".list-view");window.__oldRow=window.__oldList.querySelector(".task-row");window.__updated=false;const t=state.tasks.find(t=>t.id==='+json.dumps(task_id)+');api.saveTask({...t,title:"Updated cached list task"},1).then(s=>{state=s;render();window.__updated=true;});return true})()')
    wait('window.__updated&&!window.__oldRow.isConnected&&document.querySelector(".list-view").textContent.includes("Updated cached list task")')
    assert js('window.__oldList===document.querySelector(".list-view")'),'List test did not exercise in-place group replacement'
    assert not js('window.__oldRow.hasAttribute("data-board-layout")'),'Detached row retained stale placeholder'
    stored=next(t for t in controller.store.state['tasks'] if t['id']==task_id)
    assert stored['title']=='Updated cached list task'
    print('PASS same-list group replacement clears old rows and persists the update',flush=True)
    draw('calendar',False)
    assert js('document.querySelectorAll(".task-row[data-board-layout]").length')==0
    print('PASS list software-mode cleanup',flush=True)
finally:
    controller.request_quit()

