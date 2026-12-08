import json

from nanqi.ipc.bridge import Bridge
from nanqi.paths import DATA_DIR_ENV, LEGACY_DATA_DIR_ENV
from nanqi.store import Store

DRAFT = {
    "title": "单项", "date": "2031-01-02", "time": "10:00", "category": "work",
    "duration": 30, "reminder": -1,
}


def make_bridge(tmp_path, monkeypatch):
    monkeypatch.delenv(DATA_DIR_ENV, raising=False)
    monkeypatch.delenv(LEGACY_DATA_DIR_ENV, raising=False)
    store = Store(data_dir=str(tmp_path), packaged=False)
    bridge = Bridge(store, None)
    store.stateChanged.connect(bridge.emit_state)
    return store, bridge


def send(bridge, method, nonce, *args):
    return json.loads(bridge.invokeCached(method, json.dumps(args), nonce))


def test_compact_bridge_sends_snapshot_once_and_preserves_legacy_signal(tmp_path, monkeypatch):
    store, bridge = make_bridge(tmp_path, monkeypatch)
    ready, legacy = [], []
    bridge.stateReady.connect(lambda serial, nonce, payload: ready.append((serial, nonce, payload)))
    bridge.stateChanged.connect(legacy.append)

    response = send(bridge, "save-task", "first", DRAFT)
    serial, nonce, payload = ready[0]
    assert response == {"ok": True, "stateSerial": serial}
    assert nonce == "first"
    assert legacy == [payload]
    snapshot = json.loads(payload)
    task_id = snapshot["tasks"][0]["id"]
    assert json.loads(store.data_file.read_text(encoding="utf-8"))["tasks"][0]["id"] == task_id

    response = send(bridge, "begin-task-action", "second", task_id, "complete")
    serial, nonce, payload = ready[1]
    assert response == {"ok": True, "stateSerial": serial, "nestedSnapshot": True}
    assert nonce == "second"
    assert legacy[-1] == payload
    assert json.loads(payload)["tasks"][0]["done"]
    assert send(bridge, "get", "third")["value"] == json.loads(payload)
    assert len(ready) == len(legacy) == 2
    assert store._broadcast_snapshot is None


def test_compact_bridge_falls_back_without_listener_and_keeps_failure_atomic(tmp_path, monkeypatch):
    store, bridge = make_bridge(tmp_path, monkeypatch)
    old = []
    bridge.stateChanged.connect(old.append)
    response = send(bridge, "save-task", "no-listener", DRAFT)
    assert response == {"ok": True, "value": json.loads(old[0])}
    original = store.data_file.read_bytes()
    ready = []
    bridge.stateReady.connect(lambda *args: ready.append(args))

    def fail(_state):
        raise OSError("disk error")

    monkeypatch.setattr(store, "persist", fail)
    task_id = response["value"]["tasks"][0]["id"]
    failed = send(bridge, "begin-task-action", "failed", task_id, "complete")
    assert failed == {"ok": False, "error": "disk error"}
    assert not ready and len(old) == 1
    assert store.data_file.read_bytes() == original
    assert not store.state["tasks"][0]["done"]


def test_compact_bridge_requires_snapshot_identity_during_active_call(tmp_path, monkeypatch):
    store, bridge = make_bridge(tmp_path, monkeypatch)
    ready = []
    bridge.stateReady.connect(lambda *args: ready.append(args))

    def report():
        store.broadcast()
        return {"ok": True, "value": store.snapshot()}

    monkeypatch.setattr(bridge, "_handle_get", report)
    response = send(bridge, "get", "live")
    assert ready[0][1] == "live"
    assert response == {"ok": True, "value": json.loads(ready[0][2])}
    store.broadcast()
    assert ready[1][1] == ""
