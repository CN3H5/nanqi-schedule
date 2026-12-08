"""Exercise compact state replies in real Qt WebEngine windows with temporary data."""

import json
import os
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    with tempfile.TemporaryDirectory(prefix="nanqi-compact-ui-") as data:
        os.environ["NANQI_DATA_DIR"] = data
        os.environ["WEEKLIGHT_DATA_DIR"] = data
        from nanqi.webengine import prepare_webengine

        prepare_webengine()
        from PySide6 import QtWebEngineWidgets  # noqa: F401
        from PySide6.QtWidgets import QApplication

        from nanqi.controller import AppController
        from nanqi.core import initial_state

        # An existing empty state prevents the normal startup migration from importing real data.
        (Path(data) / "plans.json").write_text(json.dumps(initial_state()), encoding="utf-8")
        app = QApplication([])
        app.setQuitOnLastWindowClosed(False)
        controller = AppController(app, start_hidden=True)

        def pump(seconds=0.05):
            until = time.monotonic() + seconds
            while time.monotonic() < until:
                app.processEvents()
                time.sleep(0.005)

        def js(view, expression):
            result = []
            view.page().runJavaScript("JSON.stringify((" + expression + "))", result.append)
            until = time.monotonic() + 15
            while not result and time.monotonic() < until:
                pump()
            assert result, "JavaScript callback timeout"
            return json.loads(result[0]) if result[0] else None

        def wait(view, expression):
            until = time.monotonic() + 25
            while time.monotonic() < until:
                result = js(view, expression)
                if result:
                    return result
                pump()
            raise AssertionError(f"Timed out waiting for {expression}")

        def promise(view, expression):
            js(view, """(() => {
              window.compactTestResult = null;
              Promise.resolve().then(() => %s).then(
                value => { window.compactTestResult = { ok: true, value }; },
                error => { window.compactTestResult = { ok: false, error: String(error.message) }; },
              );
              return true;
            })()""" % expression)
            return wait(view, "window.compactTestResult")

        def titles_on_disk():
            return [task["title"] for task in json.loads(
                controller.store.data_file.read_text(encoding="utf-8")
            )["tasks"]]

        draft = {
            "title": "Original title", "date": date.today().isoformat(), "time": "10:00",
            "category": "work", "duration": 30, "reminder": -1,
        }
        try:
            view = controller.main_window.view
            wait(view, "typeof state !== 'undefined' && !!state && !!window.nanqi?.saveTask")
            controller.open_widget()
            widget = controller.widget_window.view
            wait(widget, "typeof state !== 'undefined' && !!state && !!window.nanqi?.saveTask")
            # Showing the widget schedules an independent bounds write. Finish it
            # before counting broadcasts produced by the tested save operation.
            controller.widget_window.save_bounds_now()
            pump()

            broadcasts = []
            controller.bridge.stateReady.connect(
                lambda serial, nonce, payload: broadcasts.append((serial, nonce, payload))
            )
            js(view, """(() => {
              window.compactWire = { ready: 0, legacy: 0, replies: [] };
              const transport = qt.webChannelTransport, receive = transport.onmessage;
              transport.onmessage = function(event) {
                const packet = JSON.parse(event.data);
                if (packet.type === 1 && packet.object === 'bridge') {
                  if (packet.args?.length === 3) window.compactWire.ready++;
                  else if (packet.args?.length === 1 && String(packet.args[0]).startsWith('{')) window.compactWire.legacy++;
                }
                if (packet.type === 10) window.compactWire.replies.push(packet.data);
                return receive.call(transport, event);
              };
              window.compactMutate = true;
              window.nanqi.onState(snapshot => {
                if (window.compactMutate && snapshot.tasks.length) {
                  snapshot.tasks[0].title = 'Changed by main window listener';
                  window.compactMutated = true;
                }
              });
              return true;
            })()""")
            first = promise(view, f"window.nanqi.saveTask({json.dumps(draft)}, 1)")
            assert first["ok"], first
            first_task = first["value"]["tasks"][0]
            assert first_task["title"] == draft["title"]
            assert js(view, "window.compactMutated")
            assert titles_on_disk() == [draft["title"]]
            wait(widget, f"state.tasks[0]?.title === {json.dumps(draft['title'])}")
            assert len(broadcasts) == 1 and broadcasts[0][1], broadcasts
            wire = js(view, 'window.compactWire')
            assert wire['ready'] == 1 and wire['legacy'] == 0,wire
            assert any(isinstance(reply,str) and 'stateSerial' in reply for reply in wire['replies']),wire
            js(view, "(window.compactMutate = false, true)")
            print("PASS callback, main listener, and widget receive independent state", flush=True)
            print('PASS actual Qt transport sends one state signal and a compact callback, without a duplicate legacy state signal',flush=True)

            concurrent = promise(view, """Promise.all(Array.from({ length: 50 }, (_, index) => {
              const title = 'Concurrent task ' + index;
              return window.nanqi.saveTask({ ...%s, title }, 1).then(snapshot => ({
                count: snapshot.tasks.length,
                last: snapshot.tasks[snapshot.tasks.length - 1].title,
                containsOwnTitle: snapshot.tasks.some(task => task.title === title),
              }));
            }))""" % json.dumps(draft))
            assert concurrent["ok"], concurrent
            for index, result in enumerate(concurrent["value"]):
                assert result == {
                    "count": index + 2, "last": f"Concurrent task {index}", "containsOwnTitle": True,
                }, (index, result)
            wait(widget, "state.tasks.length === 51 && state.tasks[50].title === 'Concurrent task 49'")
            assert len(broadcasts) == 51
            assert len({nonce for _, nonce, _ in broadcasts}) == 51
            assert len({serial for serial, _, _ in broadcasts}) == 51
            assert len(titles_on_disk()) == 51
            print("PASS 50 concurrent saves return distinct, ordered committed snapshots", flush=True)

            task_id = json.dumps(first_task["id"])
            complete = promise(view, f"window.nanqi.beginTaskAction({task_id}, 'complete')")
            assert complete["ok"], complete
            assert list(complete["value"]) == ["snapshot"]
            assert complete["value"]["snapshot"]["tasks"][0]["done"]
            wait(widget, "state.tasks[0].done === true")

            legacy = json.loads(controller.bridge.invoke(
                "apply-task-action",
                json.dumps([{"id": first_task["id"], "action": "reopen", "scope": "single"}]),
            ))
            assert legacy["ok"] and "stateSerial" not in legacy
            assert not legacy["value"]["tasks"][0]["done"]
            wait(view, "state.tasks[0].done === false")
            wait(widget, "state.tasks[0].done === false")
            assert broadcasts[-1][1] == ""
            print("PASS nested replies and legacy writes synchronize both windows", flush=True)

            before = controller.store.data_file.read_bytes()
            saved_state = controller.store.state
            broadcast_count = len(broadcasts)
            persist = controller.store.persist

            def fail(_state):
                raise OSError("compact roundtrip write failure")

            controller.store.persist = fail
            try:
                failure = promise(view, f"window.nanqi.beginTaskAction({task_id}, 'complete')")
                assert failure == {"ok": False, "error": "compact roundtrip write failure"}
                assert controller.store.data_file.read_bytes() == before
                assert controller.store.state is saved_state
                assert len(broadcasts) == broadcast_count
                assert js(widget, "state.tasks[0].done === false")
            finally:
                controller.store.persist = persist
            retry = promise(view, f"window.nanqi.beginTaskAction({task_id}, 'complete')")
            assert retry["ok"] and retry["value"]["snapshot"]["tasks"][0]["done"], retry
            wait(widget, "state.tasks[0].done === true")
            assert len(broadcasts) == broadcast_count + 1
            assert controller.bridge._request is None
            assert controller.store._broadcast_snapshot is None
            print("PASS failed writes stay atomic and a later write succeeds", flush=True)
        finally:
            controller.request_quit()
            pump()


if __name__ == "__main__":
    main()
