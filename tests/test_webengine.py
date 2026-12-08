"""Rendering mode selection: acceleration, explicit overrides and saved fallback."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from nanqi import webengine


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """把数据目录指到临时目录，并清掉可能影响判断的环境变量。"""
    monkeypatch.setenv("NANQI_DATA_DIR", str(tmp_path))
    for name in (
        webengine.WEBENGINE_SOFTWARE_ENV,
        "NANQI_WEBENGINE_GPU",
        "ORANGESCHEDULE_WEBENGINE_GPU",
    ):
        monkeypatch.delenv(name, raising=False)
    yield tmp_path


def test_default_uses_software_rendering(isolated_data_dir: Path, monkeypatch) -> None:
    """默认软件渲染：GPU 模式在这台目标机器的缩放路径上呈现不稳（黑屏/比例异常）。"""
    assert webengine.render_mode() == "software"
    assert webengine.render_mode_forced() is False
    monkeypatch.delenv('QTWEBENGINE_CHROMIUM_FLAGS', raising=False)
    flags = webengine.prepare_webengine()['flags'].split()
    assert '--disable-gpu' in flags
    assert '--disable-direct-composition' not in flags


def test_recorded_software_mode_wins_over_the_default(isolated_data_dir: Path) -> None:
    """显式记录的 software 与 gpu 都要生效（用户手动切换/看门狗记录）。"""
    assert webengine.set_render_mode("software") is True
    assert webengine.render_mode() == "software"
    assert (isolated_data_dir / "webengine_mode.txt").read_text(encoding="utf-8").strip() == "software"
    # 再切回 gpu 也要生效（用户手动改文件/再次探测成功的情况）
    assert webengine.set_render_mode("gpu") is True
    assert webengine.render_mode() == "gpu"


def test_explicit_environment_variables_override_the_recorded_mode(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """用户用环境变量显式指定时，优先于记录值，并且不再自动回退。"""
    webengine.set_render_mode("software")

    monkeypatch.setenv("NANQI_WEBENGINE_GPU", "1")
    assert webengine.render_mode() == "gpu"
    assert webengine.render_mode_forced() is True

    monkeypatch.delenv("NANQI_WEBENGINE_GPU")
    monkeypatch.setenv(webengine.WEBENGINE_SOFTWARE_ENV, "1")
    assert webengine.render_mode() == "software"
    assert webengine.render_mode_forced() is True

    # 上一代用过的名字继续认（老脚本/老文档不会失效）
    monkeypatch.delenv(webengine.WEBENGINE_SOFTWARE_ENV)
    monkeypatch.setenv("ORANGESCHEDULE_WEBENGINE_GPU", "1")
    assert webengine.render_mode() == "gpu"
    assert webengine.render_mode_forced() is True


def test_rejects_unknown_modes(isolated_data_dir: Path) -> None:
    with pytest.raises(ValueError):
        webengine.set_render_mode("fastest")


def test_chromium_flags_follow_the_mode(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """两种模式必须给出不同的开关：GPU 模式不能带 --disable-gpu。"""
    monkeypatch.delenv("QTWEBENGINE_CHROMIUM_FLAGS", raising=False)

    webengine.set_render_mode("gpu")
    gpu_flags = webengine.prepare_webengine()["flags"].split()
    assert "--no-sandbox" not in gpu_flags
    assert "--disable-gpu" not in gpu_flags
    # GPU 模式保留对话框显示兼容开关（Intel 核显「弹层不重绘」毛刺）
    assert "--disable-direct-composition" in gpu_flags

    webengine.set_render_mode("software")
    monkeypatch.delenv("QTWEBENGINE_CHROMIUM_FLAGS", raising=False)
    software_flags = webengine.prepare_webengine()["flags"].split()
    assert "--disable-gpu" in software_flags
    assert "--disable-gpu-compositing" in software_flags


def test_existing_chromium_flags_are_never_overwritten(
    isolated_data_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """用户/系统已经设过的开关要保留，只补充缺的那些。"""
    monkeypatch.setenv("QTWEBENGINE_CHROMIUM_FLAGS", "--enable-logging --disable-gpu")
    webengine.set_render_mode("gpu")
    flags = webengine.prepare_webengine()["flags"].split()
    assert "--enable-logging" in flags
    # 用户显式关掉了 GPU，就不该再被我们的默认值改回去
    assert flags.count("--disable-gpu") == 1
    assert "--no-sandbox" not in flags


@pytest.mark.parametrize('flags,expected', [
    ('--disable-gpu', 'software'), ('--disable-gpu=1 --enable-logging', 'software'),
    ('--disable-gpu-compositing', 'software'), ('--enable-logging', 'gpu'),
    ('--disable-gpu-rasterization', 'gpu'),
])
def test_effective_mode_respects_explicit_chromium_overrides(isolated_data_dir, monkeypatch, flags, expected):
    monkeypatch.setenv('QTWEBENGINE_CHROMIUM_FLAGS', flags)
    webengine.set_render_mode('gpu')
    assert webengine.render_mode() == 'gpu'
    assert webengine.effective_render_mode() == expected


def test_prepare_webengine_reports_where_the_engine_lives() -> None:
    """体检结果要能说清渲染子进程与资源包在哪（白屏排查全靠它）。"""
    info = webengine.prepare_webengine()
    report = webengine.diagnose()
    assert info["flags"]
    assert report["process"], "找不到 QtWebEngineProcess.exe，内置浏览器会白屏"
    assert report["resources"]
    assert report["render_mode"] in ("gpu", "software")
    assert os.environ.get("QTWEBENGINEPROCESS_PATH")


@pytest.mark.parametrize('record,gpu,software,expected', [
    (None, '0', '0', 'software'), ('gpu', '0', '0', 'gpu'),
    ('software', '0', '0', 'software'), ('invalid', '0', '0', 'software'),
    ('software', '1', '0', 'gpu'), ('gpu', '1', '1', 'software'),
])
def test_packaged_fallback_matches_source_mode(isolated_data_dir, monkeypatch, record, gpu, software, expected):
    import runpy
    from unittest.mock import patch
    if record is not None:
        (isolated_data_dir/'webengine_mode.txt').write_text(record, encoding='utf-8')
    monkeypatch.setenv('NANQI_WEBENGINE_GPU', gpu)
    monkeypatch.setenv('NANQI_WEBENGINE_SOFTWARE', software)
    monkeypatch.delenv('QTWEBENGINE_CHROMIUM_FLAGS', raising=False)
    hook = Path(__file__).resolve().parents[1]/'packaging/rthook_webengine.py'
    with patch.object(webengine, 'prepare_webengine', side_effect=ImportError('Shared hook unavailable')):
        namespace = runpy.run_path(str(hook))
    assert namespace['_fallback_render_mode']() == webengine.render_mode() == expected
    flags = os.environ['QTWEBENGINE_CHROMIUM_FLAGS'].split()
    assert '--disable-pinch' in flags
    assert ('--disable-gpu' in flags) == (expected == 'software')
