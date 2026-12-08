"""Check actual Qt-rendered dialog pixels across themes and repeated openings.

Uses an isolated data directory. --mode allows explicit software/GPU comparisons.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
parser=argparse.ArgumentParser(__doc__)
parser.add_argument('--mode',choices=['software','gpu'])
parser.add_argument('--cycles',type=int,default=3)
parser.add_argument('--output',type=Path)
parser.add_argument('--root',type=Path,default=ROOT)
parser.add_argument('--themes',default='light,dark,glass')
args=parser.parse_args()
sys.path.insert(0,str(args.root.resolve()))
temp=tempfile.TemporaryDirectory(prefix='nanqi-render-stability-')
os.environ['NANQI_DATA_DIR']=temp.name
if args.mode:
    os.environ['NANQI_WEBENGINE_SOFTWARE']='1' if args.mode=='software' else '0'
    os.environ['NANQI_WEBENGINE_GPU']='1' if args.mode=='gpu' else '0'
from nanqi.webengine import prepare_webengine,render_mode
prepare_webengine()
from PySide6 import QtWebEngineWidgets  # noqa: F401
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication
from nanqi.controller import AppController

app=QApplication([])
app.setQuitOnLastWindowClosed(False)
controller=AppController(app,start_hidden=True)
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
    until=time.monotonic()+10
    while not result and time.monotonic()<until:
        pump(.02)
    assert result,'JavaScript callback timeout'
    return json.loads(result[0]) if result[0] else None

def wait(expression):
    until=time.monotonic()+15
    while time.monotonic()<until:
        if js(expression):return
        pump()
    raise AssertionError('Timeout: '+expression)

def pixels():
    image=window.view.grab().toImage().convertToFormat(QImage.Format.Format_RGBA8888)
    # Center crop includes dialog text and controls, excluding outer backdrop.
    image=image.copy(image.width()//3,image.height()//4,image.width()//3,image.height()//2)
    raw=bytes(image.constBits())
    assert len(set(raw))>16,'Rendered image is blank'
    return hashlib.sha256(raw).hexdigest()

def check_glass_texture(id_):
    rect=js('(()=>{const r=document.getElementById('+json.dumps(id_)+').getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height}})()')
    image=window.view.grab().toImage()
    scale=image.width()/window.view.width()
    # Empty areas near the bottom of the sidebar/dialog should retain the light
    # backdrop, including at devicePixelRatio > 1. A partial texture turned black.
    for x,y in [(8,window.view.height()-20),(rect['x']+rect['width']-12,rect['y']+rect['height']-16)]:
        color=image.pixelColor(round(x*scale),round(y*scale))
        assert min(color.red(),color.green(),color.blue())>90,('Unfilled glass texture',id_,x,y,color.name())

try:
    wait('typeof state!=="undefined"&&!!state')
    cases=[('[data-action="new"]','editor'),('#manage-categories','categories-dialog'),
        ('#settings-button','settings-dialog'),('[data-action="stats"]','stats-dialog'),
        ('[data-action="pomodoro"]','pomodoro-dialog')]
    count=0
    geometry={}
    if args.output:args.output.mkdir(parents=True,exist_ok=True)
    for theme in args.themes.split(','):
        js('(()=>{window.__themeDone=false;api.settings({theme:'+json.dumps(theme)+'}).then(s=>{state=s;render();window.__themeDone=true;});return true})()')
        wait('window.__themeDone&&document.documentElement.dataset.theme==='+json.dumps(theme))
        pump(.6)
        closed=pixels()
        for cycle in range(args.cycles):
            hashes=set()
            for selector,id_ in cases:
                js('(()=>{document.querySelector('+json.dumps(selector)+').click();return true})()')
                wait('document.getElementById('+json.dumps(id_)+').open')
                if id_=='settings-dialog':wait('!settingsBusy')
                pump(.4)
                opened=pixels()
                # glass 主题软件渲染整屏重绘慢（弹窗大模糊区），grab 可能拿到上一张
                # 弹窗的旧合成帧：等到帧内容与已见帧不同再断言（上限约 5 秒）。
                for _ in range(18):
                    if opened!=closed and opened not in hashes:break
                    pump(.3)
                    opened=pixels()
                assert opened!=closed,(theme,id_,'Dialog did not render')
                assert opened not in hashes,(theme,id_,'Dialog pixels did not change')
                hashes.add(opened)
                if theme=='glass':check_glass_texture(id_)
                rect=js('(()=>{const r=document.getElementById('+json.dumps(id_)+').getBoundingClientRect();return {x:r.x,y:r.y,width:r.width,height:r.height}})()')
                assert rect['width']>100 and rect['height']>50
                geometry[theme+'/'+id_]=rect
                if args.output and cycle==0:
                    window.view.grab().save(str(args.output/(theme+'-'+id_+'.png')))
                js('(()=>{document.querySelector('+json.dumps('#'+id_+' .close-dialog')+').click();return true})()')
                wait('!document.getElementById('+json.dumps(id_)+').open')
                pump(.25)
                count+=1
        print(f'PASS {theme}: {len(cases)*args.cycles} dialog openings and closes',flush=True)
    if args.output:
        (args.output/'geometry.json').write_text(json.dumps(geometry,indent=2),encoding='utf-8')
    print(f'PASS mode={render_mode()} {count} actual rendered dialog checks',flush=True)
finally:
    controller.request_quit()
