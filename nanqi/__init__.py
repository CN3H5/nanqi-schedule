"""南七日程（Python 重编译版）应用包。

模块分工与 Electron 版一一对应：

    jsjson.py           —— JSON.stringify 兼容的序列化（数据文件互通、令牌可复现）
    paths.py            —— 资源目录 / 数据目录（源码运行与打包运行统一）
    core.py             ← src/core.cjs              计划校验、提醒判定、重复展开
    task_series.py      ← src/task-series.cjs       重复分组与批量操作确认
    widget_model.py     ← src/widget-model.cjs      便签偏好与范围选取
    reminder_copy.py    ← src/reminder-copy.cjs     名句文案与轮换
    data_path.py        ← src/data-path.cjs         数据目录解析
    login_settings.py   ← src/login-settings.cjs    开机自动启动（注册表）
    window_branding.py  ← src/window-branding.cjs   任务栏身份与图标
    window_layer.py     ← src/window-layer.cjs      便签沉底（SetWindowPos）
    store.py            ← src/main.cjs 的状态层     持久化、快照、变更广播
    bridge.py           ← src/preload.cjs + ipcMain 前端与 Python 之间的通道
    notify.py           ← Notification             系统通知
    webengine.py        ← （来自 ustc-assistant）   QtWebEngine 启动环境修复
    browser/            ← （来自 ustc-assistant）   内置浏览器
    windows/            ← 主窗口 / 便签窗口 / 提醒窗口
"""

__all__ = ["__version__"]

# 版本线说明：v0.1（2026-10-26，内部曾用版本号 1.0.0 / 2.0.0）为 Python 重编译
# 与更名后的全部既有改动基线；自 v0.2（2026-11-25）起按 0.x 次版本号记录演进；
# v1.0.0preview（2026-12-01，曾按 0.x 演进到 v0.7.0）起进入 1.x 预览线；
# v1.4.0（2026-12-06）起 1.x 转为正式版本线，去掉 preview 后缀。
__version__ = "1.4.2"
