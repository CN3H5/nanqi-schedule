"""Real WebEngine interaction benchmark; isolated synthetic data, no user files.

Run: python tests/bench_interactions.py --tasks 800 --css '...'
The optional CSS is compared with the unmodified stylesheet in the same process.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
from datetime import date, timedelta

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
parser = argparse.ArgumentParser(__doc__)
parser.add_argument('--tasks', type=int, default=800)
parser.add_argument('--css', default='')
parser.add_argument('--output')
parser.add_argument('--modes', default='four,week,agenda,board,matrix,list')
parser.add_argument('--repeats', type=int, default=4)
parser.add_argument('--root', type=Path, default=ROOT, help='Source tree for before/after runs')
parser.add_argument('--suite', action='store_true', help='Include navigation, dialogs and persisted actions')
parser.add_argument('--profile',action='store_true',help='Separate script and forced layout costs (diagnostic runs only)')
parser.add_argument('--probe-script',type=Path,help='Experimental board-layout script, used only for the probe variant')
parser.add_argument('--layout-ab',action='store_true',help='Compare measured-layout cache disabled/enabled without changing Qt rendering')
parser.add_argument('--warm-layout',action='store_true',help='Diagnostic only: allow idle measurements before the timed samples')
args = parser.parse_args()
sys.path.insert(0, str(args.root.resolve()))
temp = tempfile.TemporaryDirectory(prefix='nanqi-interactions-')
os.environ['NANQI_DATA_DIR'] = temp.name

from nanqi import webengine
webengine.prepare_webengine()
from PySide6 import QtWebEngineWidgets  # noqa: F401
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from nanqi.controller import AppController
from nanqi.core.state import validate_state

app = QApplication([])
app.setQuitOnLastWindowClosed(False)
controller = AppController(app, start_hidden=True)
tasks = []
for i in range(args.tasks):
    tasks.append(dict(id=f'bench-{i}', title=f'Benchmark plan {i}',
        date=(date.today()+timedelta(days=i % 28)).isoformat(),
        time=f'{i % 24:02d}:00', duration=30, reminder=-1,
        category=['work','study','life'][i % 3], priority='normal',
        notes='Synthetic benchmark', done=i % 5 == 0,
        createdAt=1700000000000+i, updatedAt=1700000000000+i))
tasks=validate_state({**controller.store.state,'tasks':tasks})['tasks']
controller.store.change(lambda s: s['tasks'].extend(tasks))
window = controller.main_window
window.resize(1400, 900)
window.show()
page = window.view.page()
status = 1

SCRIPT = r'''
window.__benchResult = null;
(async () => {
 const css = document.createElement('style'); document.head.append(css);
 const frame = () => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
 const settle = () => new Promise(r => setTimeout(r,220));
 const median = xs => xs.slice().sort((a,b)=>a-b)[Math.floor(xs.length/2)];
 let probeCSS = PROBE_CSS;
 const targets = TARGET_MODES;
 const result = {tasks:state.tasks.length,dataShape:'normalized',modes:{},environment:{width:innerWidth,height:innerHeight,dpr:devicePixelRatio}};
 let probeEnabled=false;
 const nativeMode=window.nanqiRenderMode;
 if(window.optimizeBoardLayout){
   result.boardLayout=[];const original=window.renderNow;
   window.renderNow=function(){original();if(probeEnabled&&view==='calendar'&&mode==='board')result.boardLayout.push(window.optimizeBoardLayout({reuse:true}));};
 }
 if(PROFILE){
   result.renderCalls=[];const original=window.renderNow;
   window.renderNow=function(){const start=performance.now();original();const script=performance.now();void document.body.offsetHeight;result.renderCalls.push({view,mode,script:script-start,layout:performance.now()-script,boardCache:window.NanqiBoardLayout?.last});};
 }
 for (const target of targets) {
   if(WARM_LAYOUT){
     window.nanqiRenderMode=nativeMode;view='calendar';mode=target;renderNow();
     await new Promise(resolve=>setTimeout(resolve,1800));await frame();
   }
   const samples = {base:[],probe:[]};
   const scrollHeights = {base:[],probe:[]};
   for (let repeat=0;repeat<REPEATS;repeat++) {
     for (const variant of (repeat%2 ? ['probe','base'] : ['base','probe'])) {
       css.textContent = variant==='probe' ? probeCSS : '';
       probeEnabled=variant==='probe';
       if(LAYOUT_AB)window.nanqiRenderMode=probeEnabled?nativeMode:'software';
       view='calendar'; mode=target==='four'?'week':'four'; renderNow(); await settle(); await frame();
       const start = performance.now();
       document.querySelector('[data-mode="'+target+'"]').click();
       await frame();
       samples[variant].push(performance.now()-start);
       if(PROFILE)scrollHeights[variant].push([...document.querySelectorAll('.board-list')].map(el=>el.scrollHeight));
       await settle();
     }
   }
   result.modes[target]={base:median(samples.base),probe:median(samples.probe),samples,...(PROFILE?{scrollHeights}:{})};
   console.log('BENCH '+target+' '+JSON.stringify(result.modes[target]));
 }
 css.remove();
 window.nanqiRenderMode=nativeMode;
 if (SUITE) {
   result.buttons={};
   const click=s => {const el=document.querySelector(s);if(!el)throw Error('Missing '+s);el.click();};
   const reset=async () => {
     document.querySelectorAll('dialog[open]').forEach(d=>d.close());
     view='calendar';mode='four';anchor=monday(new Date());filter=null;tagFilter=null;query='';renderNow();await settle();await frame();
   };
   const measure=async (name,prepare,action,check) => {
     const samples=[];
     for(let i=0;i<REPEATS;i++) {
       await reset();if(prepare)await prepare();await settle();await frame();
       const start=performance.now();await action();await frame();
       samples.push(performance.now()-start);
       if(check&&!check())throw Error('Interaction did not finish: '+name);
       await settle();
     }
     result.buttons[name]={median:median(samples),samples};console.log('BUTTON '+name+' '+JSON.stringify(result.buttons[name]));
   };
   for(const v of ['today','inbox','done'])await measure('nav/'+v,null,()=>click('[data-view="'+v+'"]'),()=>view===v);
   for(const id of ['previous','next','mini-prev','mini-next','search-button'])await measure(id,null,()=>click('#'+id));
   await measure('category',null,()=>click('[data-category="work"]'),()=>filter==='work');
   await measure('select-date',null,()=>click('#mini-days button:not(.selected)'),()=>!!document.querySelector('#mini-days .selected'));
   const dialogs=[['new','[data-action="new"]','editor'],['categories','#manage-categories','categories-dialog'],['settings','#settings-button','settings-dialog'],['stats','[data-action="stats"]','stats-dialog'],['pomodoro','[data-action="pomodoro"]','pomodoro-dialog']];
   for(const [name,selector,id] of dialogs){
     await measure('open/'+name,null,()=>click(selector),()=>document.getElementById(id).open);
     await measure('close/'+name,async()=>{click(selector);await settle();},()=>click('#'+id+' .close-dialog'),()=>!document.getElementById(id).open);
   }
   const id=state.tasks.find(t=>!t.done).id;
   await measure('task/complete-reopen',null,async()=>{
     const task=state.tasks.find(t=>t.id===id);
     const next=await window.NanqiTaskActions.act(id,task.done?'reopen':'complete');
     if(!next)throw Error('Task action returned no state');state=next;render();
   });
   await measure('task/save',null,async()=>{state=await api.saveTask({...state.tasks.find(t=>t.id===id),notes:'Saved '+performance.now()},1);render();});
 }
 result.layoutStats=window.NanqiBoardLayout?.stats;
 window.__benchResult=JSON.stringify(result);
})().catch(e => window.__benchResult=JSON.stringify({error:String(e.stack||e)}));
'''.replace('PROBE_CSS', json.dumps(args.css)).replace('WARM_LAYOUT',str(args.warm_layout).lower()).replace('LAYOUT_AB',str(args.layout_ab).lower()).replace('PROFILE',str(args.profile).lower()).replace('SUITE',str(args.suite).lower()).replace('TARGET_MODES',json.dumps(args.modes.split(','))).replace('REPEATS',str(args.repeats))
if args.probe_script:
    SCRIPT=args.probe_script.read_text(encoding='utf-8')+'\n'+SCRIPT

def poll():
    def got(raw):
        global status
        if not raw:
            QTimer.singleShot(100, poll)
            return
        data=json.loads(raw)
        if args.output:
            output=Path(args.output)
            output.parent.mkdir(parents=True,exist_ok=True)
            output.write_text(json.dumps(data, indent=2),encoding='utf-8')
            print(f'Saved benchmark: {output}',flush=True)
        else:
            print(json.dumps(data, ensure_ascii=True, indent=2), flush=True)
        status=int('error' in data)
        controller.request_quit()
    page.runJavaScript('window.__benchResult || ""',got)

def ready():
    def got(ok):
        if not ok:
            QTimer.singleShot(100, ready)
            return
        page.runJavaScript(SCRIPT)
        poll()
    page.runJavaScript('typeof state!=="undefined" && !!state && state.tasks.length==='+str(args.tasks),got)

QTimer.singleShot(1000, ready)
QTimer.singleShot(240000, controller.request_quit)
app.exec()
sys.exit(status)
