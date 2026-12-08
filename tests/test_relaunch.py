"""Exercise render fallback and packaged restart without launching a child."""

import os
import runpy
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

import main
from nanqi import webengine
from nanqi.paths import user_data_dir


@pytest.mark.parametrize("packaged", [False, True])
def test_relaunch_uses_an_independent_packaged_environment(monkeypatch, tmp_path, packaged):
    bundle = tmp_path / "bundle"
    resources = bundle / "PySide6" / "resources"
    process = bundle / "PySide6" / "QtWebEngineProcess.exe"
    locales = tmp_path / "bundle-custom" / "locales"
    monkeypatch.setattr(main, "is_packaged", lambda: packaged)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setenv("QTWEBENGINE_RESOURCES_PATH", str(resources))
    monkeypatch.setenv("QTWEBENGINEPROCESS_PATH", str(process))
    monkeypatch.setenv("QTWEBENGINE_LOCALES_PATH", str(locales))
    monkeypatch.delenv("PYINSTALLER_RESET_ENVIRONMENT", raising=False)
    calls = []
    child_env = {}

    def spawn(command, *, env):
        calls.append(command)
        child_env.update(env)

    monkeypatch.setattr(subprocess, "Popen", spawn)
    monkeypatch.setattr(os, "_exit", lambda code: calls.append(code))
    main._relaunch(["entry", "--browser", "https://example.com"])

    arguments = ["--browser", "https://example.com"]
    assert calls == [[sys.executable, *(arguments if packaged else ["entry", *arguments])], 0]
    assert child_env["QTWEBENGINE_LOCALES_PATH"] == str(locales)
    if packaged:
        assert child_env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
        assert "QTWEBENGINE_RESOURCES_PATH" not in child_env
        assert "QTWEBENGINEPROCESS_PATH" not in child_env
    else:
        assert "PYINSTALLER_RESET_ENVIRONMENT" not in child_env
        assert child_env["QTWEBENGINE_RESOURCES_PATH"] == str(resources)
        assert child_env["QTWEBENGINEPROCESS_PATH"] == str(process)
    assert os.environ["QTWEBENGINE_RESOURCES_PATH"] == str(resources)


def test_watchdog_closes_single_instance_server_before_relaunch(monkeypatch):
    calls = []
    timers = []
    monkeypatch.setattr(webengine, "render_mode_forced", lambda: False)
    monkeypatch.setattr(webengine, "render_mode", lambda: "gpu")
    monkeypatch.setattr(webengine, "effective_render_mode", lambda: "gpu")
    monkeypatch.setattr(webengine, "set_render_mode", lambda mode: calls.append(mode) or True)
    monkeypatch.setattr(main, "_relaunch", lambda args: calls.append(args))
    monkeypatch.setattr(main, "QTimer", SimpleNamespace(singleShot=lambda _ms, fn: timers.append(fn)))
    signal = SimpleNamespace(connect=lambda _fn: None)
    page = SimpleNamespace(renderProcessTerminated=signal)
    view = SimpleNamespace(loadFinished=signal, page=lambda: page)
    controller = SimpleNamespace(
        main_window=SimpleNamespace(view=view),
        _single_instance_server=SimpleNamespace(close=lambda: calls.append("close")),
    )

    main._arm_render_watchdog(controller, ["main.py", "--hidden"])
    timers[0]()
    timers[0]()
    assert calls == ["software", "close", ["main.py", "--hidden"]]


def test_packaged_fallback_reads_source_mode_file_without_appdata(monkeypatch, tmp_path):
    for name in (
        "APPDATA", "NANQI_DATA_DIR", "WEEKLIGHT_DATA_DIR", "NANQI_WEBENGINE_SOFTWARE",
        "NANQI_WEBENGINE_GPU", "ORANGESCHEDULE_WEBENGINE_GPU", "QTWEBENGINE_CHROMIUM_FLAGS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    data_dir = user_data_dir()
    data_dir.mkdir()
    (data_dir / "webengine_mode.txt").write_text("software", encoding="utf-8")
    hook = Path(__file__).resolve().parents[1] / "packaging" / "rthook_webengine.py"

    with patch.dict(os.environ), patch.object(webengine, "prepare_webengine", side_effect=ImportError):
        namespace = runpy.run_path(str(hook))
        assert Path(namespace["_data_dir"]()) == data_dir
        assert namespace["_fallback_render_mode"]() == webengine.render_mode() == "software"
        assert "--disable-gpu" in os.environ["QTWEBENGINE_CHROMIUM_FLAGS"].split()
