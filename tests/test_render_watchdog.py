"""Exercise the actual acceleration fallback without restarting a process."""
from types import SimpleNamespace

import pytest

import main
from nanqi import webengine


class Signal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def emit(self, *args):
        for callback in self.callbacks:
            callback(*args)


@pytest.fixture
def watchdog(monkeypatch):
    timers, modes, launches = [], [], []
    monkeypatch.setattr(main, 'QTimer', SimpleNamespace(singleShot=lambda ms, fn: timers.append((ms, fn))))
    monkeypatch.setattr(main, '_relaunch', lambda args: launches.append(args))
    monkeypatch.setattr(main, '_print', lambda *_: None)
    monkeypatch.setattr(webengine, 'render_mode_forced', lambda: False)
    monkeypatch.setattr(webengine, 'render_mode', lambda: 'gpu')
    monkeypatch.setattr(webengine, 'effective_render_mode', lambda: 'gpu')
    monkeypatch.setattr(webengine, 'set_render_mode', lambda mode: modes.append(mode) or True)
    loaded, crashed = Signal(), Signal()
    page = SimpleNamespace(renderProcessTerminated=crashed)
    view = SimpleNamespace(loadFinished=loaded, page=lambda: page)
    host = SimpleNamespace(main_window=SimpleNamespace(view=view), quitting=False)
    return SimpleNamespace(host=host, timers=timers, modes=modes, launches=launches, loaded=loaded, crashed=crashed)


def test_successful_page_keeps_acceleration(watchdog):
    main._arm_render_watchdog(watchdog.host, ['main.py'])
    watchdog.loaded.emit(True)
    watchdog.timers[0][1]()
    assert watchdog.modes == watchdog.launches == []


@pytest.mark.parametrize('load_result', [None, False])
def test_failed_or_stalled_page_records_fallback_before_restart(watchdog, load_result):
    main._arm_render_watchdog(watchdog.host, ['main.py', '--hidden'])
    if load_result is not None:
        watchdog.loaded.emit(load_result)
    watchdog.timers[0][1]()
    watchdog.timers[0][1]()
    assert watchdog.modes == ['software']
    assert watchdog.launches == [['main.py', '--hidden']]


def test_renderer_crash_falls_back_even_after_page_load(watchdog):
    main._arm_render_watchdog(watchdog.host, ['main.py'])
    watchdog.loaded.emit(True)
    watchdog.crashed.emit(1, -1)
    assert watchdog.timers[-1][0] == 0
    watchdog.timers[-1][1]()
    assert watchdog.modes == ['software']
    assert watchdog.launches == [['main.py']]


def test_explicit_mode_is_respected(watchdog, monkeypatch):
    monkeypatch.setattr(webengine, 'render_mode_forced', lambda: True)
    main._arm_render_watchdog(watchdog.host, ['main.py'])
    assert watchdog.timers == []


def test_shutdown_does_not_restart_the_app(watchdog):
    main._arm_render_watchdog(watchdog.host, ['main.py'])
    watchdog.host.quitting = True
    watchdog.timers[0][1]()
    assert watchdog.modes == watchdog.launches == []


def test_unwritable_fallback_record_does_not_restart(watchdog, monkeypatch):
    monkeypatch.setattr(webengine, 'set_render_mode', lambda _: False)
    main._arm_render_watchdog(watchdog.host, ['main.py'])
    watchdog.timers[0][1]()
    assert watchdog.launches == []


def test_legacy_explicit_gpu_does_not_restart_repeatedly(monkeypatch, tmp_path):
    # Use the real selection functions, including a fallback file from a previous run.
    timers = []
    monkeypatch.setattr(main, 'QTimer', SimpleNamespace(singleShot=lambda ms, fn: timers.append((ms, fn))))
    page = SimpleNamespace(renderProcessTerminated=Signal())
    view = SimpleNamespace(loadFinished=Signal(), page=lambda: page)
    host = SimpleNamespace(main_window=SimpleNamespace(view=view), quitting=False)
    monkeypatch.setenv('NANQI_DATA_DIR', str(tmp_path))
    monkeypatch.delenv('NANQI_WEBENGINE_GPU', raising=False)
    monkeypatch.delenv('NANQI_WEBENGINE_SOFTWARE', raising=False)
    monkeypatch.setenv('ORANGESCHEDULE_WEBENGINE_GPU', '1')
    assert webengine.set_render_mode('software')
    assert webengine.render_mode() == 'gpu'
    main._arm_render_watchdog(host, ['main.py'])
    assert timers == []
