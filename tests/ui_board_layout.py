"""Check cached board geometry, scrolling and task interactions in real WebEngine."""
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
args=parser.parse_args()
temp=tempfile.TemporaryDirectory(prefix='nanqi-board-layout-')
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
        date=(date.today()+timedelta(days=i%28)).isoformat(),time=f'{i%24:02d}:00',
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

def draw(enabled):
    js('(()=>{window.nanqiRenderMode='+json.dumps('gpu' if enabled else 'software')+';view="calendar";mode="board";calKey="";renderNow();return true})()')
    pump(.3)

GEOMETRY=r'''(()=>{
 const box=element=>{const r=element.getBoundingClientRect();return [r.x,r.y,r.width,r.height].map(n=>Math.round(n*1000)/1000);};
 return [...document.querySelectorAll('.board-list')].map(list=>({
   width:list.clientWidth,height:list.clientHeight,scrollWidth:list.scrollWidth,scrollHeight:list.scrollHeight,
   cards:[...list.children].filter(e=>e.matches('.board-card')).map(card=>({id:card.dataset.dragTask,box:box(card),row:box(card.firstElementChild)}))
 }));
})()'''

def focus_cycle():
    js('(()=>{const list=document.querySelector(".board-column[data-priority=normal] .board-list");list.scrollTop=list.scrollHeight;return true})()')
    pump(.2)
    return js('(()=>{const list=document.querySelector(".board-column[data-priority=normal] .board-list");const target=list.querySelector(".task-info");target.focus();const r=target.getBoundingClientRect(),p=list.getBoundingClientRect();return {active:document.activeElement===target,visible:r.bottom>p.top&&r.top<p.bottom,height:list.scrollHeight}})()')

try:
    wait('typeof state!=="undefined"&&!!state&&state.tasks.length===800&&!!window.NanqiBoardLayout')
    js('(()=>{const s=document.createElement("style");s.textContent=".view-enter,#day-panel .day-panel-inner{animation:none!important}";document.head.append(s);return true})()')
    for width,height in [(1400,900),(1050,720)]:
        window.resize(width,height)
        pump(.3)
        draw(False)
        reference=js(GEOMETRY)
        baseline_focus=focus_cycle()
        print('REFERENCE focus:',width,baseline_focus,'initial height:',reference[1]['scrollHeight'],flush=True)
        draw(True)
        pump(1.5)  # Populate measured sizes after the first rendered board.
        draw(True)
        wait('document.querySelectorAll(".board-card[data-board-layout]").length>500||!!window.NanqiBoardLayout.last.geometryMismatch')
        optimized=js('document.querySelectorAll(".board-card[data-board-layout]").length')
        mismatch=js('!!window.NanqiBoardLayout.last.geometryMismatch')
        if not args.mixed and width==1400:
            assert optimized>500,js('({last:window.NanqiBoardLayout.last,stats:window.NanqiBoardLayout.stats})')
        if mismatch:assert optimized==0,'Rejected geometry retained placeholders'
        assert js(GEOMETRY)==reference,('Board geometry changed',width,height)
        # Focus an offscreen task using native DOM focus; it must become visible.
        result=focus_cycle()
        assert result['active'] and result['visible'],result
        assert result['height']==baseline_focus['height'],(result,baseline_focus,js('window.NanqiBoardLayout.last'),js('window.NanqiBoardLayout.stats'))
        print(f'PASS {width}x{height}: {optimized} cached cards, fallback={mismatch}; all rectangles and scroll sizes match; offscreen focus works',flush=True)

    task_id=js('document.querySelector(".board-column[data-priority=normal] .board-card").dataset.dragTask')
    js('(()=>{document.querySelector(".board-column[data-priority=normal] .task-info").click();return true})()')
    wait('document.querySelector("#editor").open')
    assert js('document.querySelector("#task-form").elements.id.value')==task_id
    js('(()=>{document.querySelector("#editor .close-dialog").click();return true})()')
    js('(()=>{const card=document.querySelector(".board-column[data-priority=normal] .board-card"),target=document.querySelector(".board-column[data-priority=high]"),transfer=new DataTransfer();card.dispatchEvent(new DragEvent("dragstart",{bubbles:true,dataTransfer:transfer}));target.dispatchEvent(new DragEvent("drop",{bubbles:true,cancelable:true,dataTransfer:transfer}));return true})()')
    wait('state.tasks.find(t=>t.id==='+json.dumps(task_id)+').priority==="high"')
    stored=next(t for t in json.loads(controller.store.data_file.read_text(encoding='utf-8'))['tasks'] if t['id']==task_id)
    assert stored['priority']=='high'
    assert len(controller.store.state['tasks'])==800
    print('PASS cached task editing and drag/drop priority change persist without losing tasks',flush=True)
    draw(False)
    assert js('document.querySelectorAll(".board-card[data-board-layout]").length')==0
    print('PASS software-mode cleanup',flush=True)
finally:
    controller.request_quit()
