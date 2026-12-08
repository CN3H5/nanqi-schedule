"""启动屏的显示条件与淡出安全性（纯逻辑，不开窗口）。"""

from nanqi.windows.splash import should_show_splash


def test_normal_launch_shows_splash():
    assert should_show_splash(["main.py"]) is True


def test_hidden_autostart_never_shows_splash():
    assert should_show_splash(["main.py", "--hidden"]) is False


def test_diagnostic_and_selfcheck_modes_skip_splash():
    for flag in ("--doctor", "--selfcheck", "--selftest-ui", "--reset-webengine"):
        assert should_show_splash(["main.py", flag]) is False


def test_info_flags_skip_splash():
    for flag in ("--version", "--help", "-h"):
        assert should_show_splash(["main.py", flag]) is False


def test_widget_and_browser_still_show_splash():
    assert should_show_splash(["main.py", "--widget"]) is True
    assert should_show_splash(["main.py", "--browser", "https://example.com"]) is True
