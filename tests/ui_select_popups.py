"""Exercise select popups in real Qt WebEngine windows with isolated data.

Run with the desktop available: .venv/Scripts/python.exe tests/ui_select_popups.py
The script opens application windows and moves the mouse.
"""

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main(theme):
    with tempfile.TemporaryDirectory(prefix="nanqi-select-ui-", ignore_cleanup_errors=True) as data:
        os.environ["NANQI_DATA_DIR"] = data
        os.environ["WEEKLIGHT_DATA_DIR"] = data
        from nanqi.webengine import prepare_webengine

        prepare_webengine()
        from PySide6 import QtWebEngineWidgets  # noqa: F401
        from PySide6.QtCore import QPoint, Qt
        from PySide6.QtGui import QCursor
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication
        from nanqi.controller import AppController
        from nanqi.core import initial_state

        state = initial_state()
        state["settings"]["theme"] = theme
        (Path(data) / "plans.json").write_text(json.dumps(state), encoding="utf-8")
        app = QApplication([])
        app.setQuitOnLastWindowClosed(False)
        controller = AppController(app, start_hidden=True)
        cursor = QCursor.pos()

        def pump(seconds=0.08):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.processEvents()
                time.sleep(0.005)

        def js(view, expression):
            result = []
            view.page().runJavaScript("JSON.stringify((" + expression + "))", result.append)
            end = time.monotonic() + 10
            while not result and time.monotonic() < end:
                pump(0.02)
            assert result, "JavaScript callback timeout"
            return json.loads(result[0]) if result[0] else None

        def wait(view, expression):
            end = time.monotonic() + 12
            while time.monotonic() < end:
                value = js(view, expression)
                if value:
                    return value
                pump()
            raise AssertionError(f"Timed out: {expression}")

        def target(view):
            return view.focusProxy() or view

        def point(view, expression):
            p = js(view, f"(() => {{const r=({expression}).getBoundingClientRect(); return {{x:r.x+r.width/2,y:r.y+r.height/2}}}})()")
            # Chromium CSS coordinates and Qt widget logical coordinates coincide.
            return QPoint(round(p["x"]), round(p["y"]))

        def local_point(view, pos):
            widget = target(view)
            return widget.mapFrom(view, pos) if widget is not view else pos

        def click_point(view, pos):
            QTest.mouseClick(target(view), Qt.MouseButton.LeftButton, pos=local_point(view, pos))
            pump()

        def click(view, expression):
            click_point(view, point(view, expression))

        def key(view, code):
            QTest.keyClick(target(view), code)
            pump()

        def open_select(view, selector):
            select = f"document.querySelector({json.dumps(selector)})"
            click(view, select)
            wait(view, f"{select}.getAttribute('aria-expanded') === 'true' && !!document.querySelector('.select-popup:popover-open')")
            assert QApplication.activePopupWidget() is None, "Unexpected native Qt popup"
            snapshot = js(view, f"(() => {{const s={select},p=document.querySelector('.select-popup:popover-open'),r=p.getBoundingClientRect(); return {{value:s.value,index:s.selectedIndex,count:p.querySelectorAll('[role=option]').length,selected:p.querySelectorAll('[role=option][aria-selected=true]').length,rect:[r.left,r.top,r.right,r.bottom],viewport:[innerWidth,innerHeight]}}}})()")
            assert snapshot["count"] >= 2 and snapshot["selected"] == 1, snapshot
            left, top, right, bottom = snapshot["rect"]
            width, height = snapshot["viewport"]
            assert 0 <= left < right <= width and 0 <= top < bottom <= height, snapshot
            return snapshot

        def exercise(view, selector, dialog=None):
            initial = open_select(view, selector)
            key(view, Qt.Key.Key_End)
            key(view, Qt.Key.Key_Enter)
            wait(view, "!document.querySelector('.select-popup:popover-open')")
            result = js(view, f"(() => {{const s=document.querySelector({json.dumps(selector)}); return {{index:s.selectedIndex,count:s.options.length,value:s.value}}}})()")
            assert result["index"] == result["count"] - 1, (selector, result)
            before = open_select(view, selector)["value"]
            key(view, Qt.Key.Key_Home)
            key(view, Qt.Key.Key_Escape)
            wait(view, "!document.querySelector('.select-popup:popover-open')")
            assert js(view, f"document.querySelector({json.dumps(selector)}).value") == before, selector
            if dialog:
                assert js(view, f"document.querySelector({json.dumps(dialog)}).open"), dialog
            print(f"PASS {selector}: keyboard commit, Escape, viewport", flush=True)
            return initial

        try:
            view = controller.main_window.view
            controller.show_main()
            wait(view, f"typeof state !== 'undefined' && !!state && document.documentElement.dataset.theme === {json.dumps(theme)}")
            controller.main_window.raise_()
            controller.main_window.activateWindow()
            controller.main_window.resize(1050, 720)
            pump(0.3)
            js(view, "(document.querySelector('[data-action=new]').click(), document.querySelector('#more-options').click(), true)")
            pump(0.35)
            for selector in ("#task-form select[name=kind]", "#task-form select[name=category]", "#task-form select[name=reminder]", "#task-form select[name=repeat]"):
                exercise(view, selector, "#editor")
            js(view, "(document.querySelector('#editor').close(), document.querySelector('#settings-button').click(), true)")
            wait(view, "document.querySelector('#settings-dialog').open && !settingsBusy")
            pump(0.35)
            exercise(view, "#setting-theme", "#settings-dialog")
            js(view, "(document.querySelector('#settings-dialog').close(), true)")
            # 回归钉：打开后紧跟的关闭点击必须生效（加载中的 api.get() 不得吞掉关闭，
            # 2026-12-05 实测 settingsBusy 占锁把关闭点击静默丢弃导致弹窗关不上）
            js(view, "(document.querySelector('#settings-button').click(), true)")
            js(view, "(document.querySelector('#settings-close').click(), true)")
            assert js(view, "!document.querySelector('#settings-dialog').open"), "settings close right after open"
            print("PASS settings: immediate close after open", flush=True)

            # Seed the in-memory task list to exercise a popup longer than its viewport.
            js(view, """(() => { state.tasks = Array.from({length:50}, (_, i) => ({
              id:'popup-test-'+i, title:'Popup target '+i, date:today(), time:'09:00',
              duration:30, category:'work', kind:'schedule', done:false
            })); openPomodoro(); return true; })()""")
            pump(0.35)
            open_select(view, "#pomo-task")
            popup = "document.querySelector('.select-popup:popover-open')"
            rows = f"{popup}.querySelectorAll('[role=option]')"
            assert js(view, f"{rows}.length") == 51
            # Hover separate visible rows and verify the previous row loses its state and color.
            samples = []
            for index in (1, 2, 3):
                r = js(view, f"{rows}[{index}].getBoundingClientRect().toJSON()")
                samples.append((r["right"] - 28, r["top"] + r["height"] / 2))
            colors = []
            frames = []
            for index in (1, 2, 3):
                element = f"{rows}[{index}]"
                pos = local_point(view, point(view, element))
                QTest.mouseMove(target(view), pos)
                pump(0.15)
                state = js(view, f"(() => {{const a=[...{rows}]; return {{active:a.map((e,i)=>e.hasAttribute('data-active')?i:-1).filter(i=>i>=0), selected:a.filter(e=>e.getAttribute('aria-selected')==='true').length, colors:a.slice(1,4).map(e=>getComputedStyle(e).backgroundColor)}}}})()")
                assert state["active"] == [index] and state["selected"] == 1, state
                colors.append(state["colors"])
                pixmap = view.grab()
                frame = pixmap.toImage()
                scale = pixmap.devicePixelRatio()
                frames.append([frame.pixelColor(round(x * scale), round(y * scale)).name() for x, y in samples])
            assert colors[0][0] != colors[1][0] and colors[1][0] == colors[2][0], colors
            for active, frame in enumerate(frames):
                inactive = [color for index, color in enumerate(frame) if index != active]
                assert inactive[0] == inactive[1] and frame[active] != inactive[0], frames
            rect = js(view, f"{popup}.getBoundingClientRect().toJSON()")
            click_point(view, QPoint(round(rect["right"] - 6), round(rect["bottom"] - 20)))
            scroll_state = js(view, f"({{open:!!{popup},focus:document.activeElement.id,position:{popup}?.scrollTop}})")
            assert scroll_state["open"] and scroll_state["focus"] == "pomo-task", scroll_state
            wait(view, f"{popup}?.scrollTop > 0")
            key(view, Qt.Key.Key_End)
            assert js(view, f"{rows}[50].getBoundingClientRect().bottom < {popup}.getBoundingClientRect().bottom")
            key(view, Qt.Key.Key_Enter)
            assert js(view, "document.querySelector('#pomo-task').selectedIndex") == 50
            exercise(view, "#pomo-task", "#pomodoro-dialog")
            open_select(view, "#pomo-task")
            key(view, Qt.Key.Key_Home)
            click(view, f"{rows}[2]")
            assert js(view, "document.querySelector('#pomo-task').selectedIndex") == 2
            assert not js(view, popup)
            js(view, "(document.querySelector('#pomodoro-dialog').close(), true)")
            print("PASS pomo sequential hover and long-list scrolling", flush=True)

            controller.open_widget()
            widget_window = controller.widget_window
            widget = widget_window.view
            wait(widget, "typeof state !== 'undefined' && !!state && !!window.nanqi")
            widget_window.resize(340, 380)
            widget_window.raise_()
            widget_window.activateWindow()
            pump(0.3)
            exercise(widget, "#widget-category")
            exercise(widget, "#quick-form select[name=reminder]")
            print(f"PASS all eight selectors ({theme})", flush=True)
        finally:
            controller.request_quit()
            QCursor.setPos(cursor)
            pump()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--theme", choices=("light", "dark", "glass"), default="light")
    main(parser.parse_args().theme)
