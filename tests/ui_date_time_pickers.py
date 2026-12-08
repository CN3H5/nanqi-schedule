"""Check every date and time field in real Qt WebEngine windows with isolated data."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(theme):
    with tempfile.TemporaryDirectory(prefix="nanqi-pickers-", ignore_cleanup_errors=True) as data:
        os.environ["NANQI_DATA_DIR"] = data
        from nanqi.webengine import prepare_webengine

        prepare_webengine()
        from PySide6 import QtWebEngineWidgets  # noqa: F401
        from PySide6.QtCore import QPoint, QPointF, Qt
        from PySide6.QtGui import QWheelEvent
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
        popup = "#date-time-picker:popover-open"

        def js(view, expression):
            replies = []
            view.page().runJavaScript(f"JSON.stringify(({expression}))", replies.append)
            for _ in range(500):
                if replies:
                    return json.loads(replies[0]) if replies[0] else None
                QTest.qWait(10)
            raise AssertionError(f"JavaScript timed out: {expression}")

        def wait(view, expression):
            for _ in range(120):
                if js(view, expression):
                    return
                QTest.qWait(30)
            raise AssertionError(expression)

        def element(selector):
            return f"document.querySelector({json.dumps(selector)})"

        def point(view, selector):
            rect = js(view, f"{element(selector)}.getBoundingClientRect().toJSON()")
            assert rect["width"] and rect["height"], (selector, rect)
            pos = QPoint(round(rect["left"] + rect["width"] / 2), round(rect["top"] + rect["height"] / 2))
            proxy = view.focusProxy()
            return proxy, proxy.mapFrom(view, pos)

        def click(view, selector):
            proxy, pos = point(view, selector)
            QTest.mouseClick(proxy, Qt.MouseButton.LeftButton, pos=pos)
            QTest.qWait(70)

        def key(view, code):
            QTest.keyClick(view.focusProxy(), code)
            QTest.qWait(50)

        def month(view, selector, value, end=Qt.Key.Key_Return):
            click(view, selector)
            assert js(view, "document.activeElement.matches('.picker-month-input')")
            QTest.keyClicks(view.focusProxy(), value)
            key(view, end)

        def open_picker(view, selector):
            click(view, selector + " + .picker-toggle")
            wait(view, f"!!{element(popup)}")
            box = js(view, f"(()=>{{const r={element(popup)}.getBoundingClientRect();"
                          "return [r.left,r.top,r.right,r.bottom,innerWidth,innerHeight];})()")
            left, top, right, bottom, width, height = box
            assert 0 <= left < right <= width and 0 <= top < bottom <= height, box
            assert QApplication.activePopupWidget() is None

        def pick_date(view, selector, value):
            open_picker(view, selector)
            month(view, popup + " .picker-month-toggle", value[:7])
            assert js(view, f"{element(popup + ' .picker-month-toggle')}.textContent") == (
                f"{int(value[:4])}年 {int(value[5:7])}月"
            )
            click(view, f'{popup} [data-picker-day="{value}"]')
            wait(view, f"{element(selector)}.value === {json.dumps(value)} && !{element(popup)}")
            print(f"PASS calendar {selector}", flush=True)

        def wheel(view, column, delta):
            proxy, pos = point(view, f'{popup} [data-time-column="{column}"] [data-time-step="0"]')
            event = QWheelEvent(QPointF(pos), QPointF(proxy.mapToGlobal(pos)), QPoint(), QPoint(0, delta),
                                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                Qt.ScrollPhase.NoScrollPhase, False)
            QApplication.sendEvent(proxy, event)
            QTest.qWait(85)

        def pick_time(view, selector):
            js(view, f"({element(selector)}.value='23:59')")
            open_picker(view, selector)
            wheel(view, 0, -120)
            hour = f'{popup} [data-time-column="0"] [data-time-step="0"]'
            minute = f'{popup} [data-time-column="1"] [data-time-step="0"]'
            assert js(view, f"{element(hour)}.textContent") == "00"
            assert js(view, f"{element(minute)}.textContent") == "59"
            wheel(view, 1, -120)
            assert js(view, f"{element(minute)}.textContent") == "00"
            wheel(view, 1, 120)
            assert js(view, f"{element(minute)}.textContent") == "59"
            assert js(view, f"{element(selector)}.value") == "23:59"
            click(view, f'{popup} [data-picker-action="confirm"]')
            wait(view, f"{element(selector)}.value === '00:59' && !{element(popup)}")
            open_picker(view, selector)
            wheel(view, 0, 120)
            key(view, Qt.Key.Key_Escape)
            assert js(view, f"!{element(popup)} && {element(selector)}.value === '00:59'")
            print(f"PASS clock {selector}", flush=True)

        try:
            window = controller.main_window
            window.resize(1050, 720)
            controller.show_main()
            window.raise_()
            window.activateWindow()
            view = window.view
            wait(view, "typeof state !== 'undefined' && !!state && !!document.querySelector('#mini-label').textContent")
            assert js(view, "document.documentElement.dataset.theme") == theme
            test_date = "2028-02-29"
            mini = ".mini-head .picker-month-toggle"
            assert not js(view, "document.querySelector('.mini-head .picker-month-input').checkVisibility()")
            assert js(view, """(() => {
              const label = document.querySelector('#mini-label'), button = label.parentElement;
              const geometry = () => JSON.stringify(label.getBoundingClientRect().toJSON());
              const current = geometry();
              button.replaceWith(label);
              const original = geometry();
              label.replaceWith(button);
              button.append(label);
              return current === original;
            })()"""), "Idle sidebar title moved from its original position"
            month(view, mini, "2028-02")
            assert js(view, "document.querySelector('#mini-label').textContent") == "2028年 2月"
            assert js(view, "!!" + element(f'[data-mini="{test_date}"]'))
            month(view, mini, "2028-13")
            assert js(view, "document.activeElement.getAttribute('aria-invalid') === 'true'")
            key(view, Qt.Key.Key_Escape)
            month(view, mini, "2029-04", Qt.Key.Key_Escape)
            assert js(view, "document.querySelector('#mini-label').textContent") == "2028年 2月"
            print("PASS sidebar month entry and cancellation", flush=True)

            pick_date(view, "#jump-date", test_date)
            assert js(view, "selected") == test_date
            js(view, "(document.querySelector('[data-action=new]').click(),document.querySelector('#more-options').click(),true)")
            QTest.qWait(380)
            pick_date(view, "#editor-date", "2028-02-28")
            js(view, "(document.querySelector('[name=repeat]').value='daily',document.querySelector('[name=repeat]').dispatchEvent(new Event('change',{bubbles:true})))")
            open_picker(view, "#editor-repeatUntil")
            month(view, popup + " .picker-month-toggle", "2028-02")
            before_min = element(popup + ' [data-picker-day="2028-02-27"]')
            assert js(view, f"{before_min}.disabled")
            key(view, Qt.Key.Key_Escape)
            pick_date(view, "#editor-repeatUntil", test_date)
            js(view, "(document.querySelector('[name=kind]').value='review',document.querySelector('[name=kind]').dispatchEvent(new Event('change',{bubbles:true})))")
            pick_date(view, "#editor-examDate", test_date)
            pick_time(view, "#editor-time")
            pick_time(view, "#editor-endTime")
            assert js(view, "document.querySelector('#editor').open && manual.time && manual.endTime && manual.date")
            open_picker(view, "#editor-endTime")
            click(view, f'{popup} [data-picker-action="clear"]')
            assert js(view, "!document.querySelector('#editor-endTime').value")
            js(view, """(() => {
              const form = document.querySelector('#task-form');
              for (const [name, value] of Object.entries({kind:'schedule', repeat:'1', quick:'Calendar picker test'})) {
                const control = form.elements[name];
                control.value = value;
                control.dispatchEvent(new Event('input', {bubbles:true}));
              }
              return true;
            })()""")
            click(view, "#more-options")
            click(view, "#task-form button[type=submit]")
            wait(view, "state.tasks.some(task => task.title === 'Calendar picker test' && "
                       "task.date === '2028-02-28' && task.time === '00:59')")

            controller.open_widget()
            widget = controller.widget_window
            widget.resize(340, 380)
            widget.raise_()
            widget.activateWindow()
            wait(widget.view, "typeof state !== 'undefined' && !!state")
            QTest.qWait(250)
            pick_date(widget.view, "#widget-date", "0096-02-29")
            wait(widget.view, "prefs.anchor === '0096-02-29'")
            pick_date(widget.view, "#quick-form [name=date]", "2028-03-01")
            pick_time(widget.view, "#quick-form [name=time]")
            js(widget.view, "(document.querySelector('#quick-form [name=title]').value='Widget picker test')")
            click(widget.view, "#quick-submit")
            wait(widget.view, "state.tasks.some(task => task.title === 'Widget picker test' && "
                              "task.date === '2028-03-01' && task.time === '00:59')")
            print(f"PASS all calendar and clock fields ({theme})", flush=True)
        finally:
            controller.request_quit()
            QTest.qWait(150)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--theme", choices=("light", "dark", "glass"), default="light")
    main(parser.parse_args().theme)
