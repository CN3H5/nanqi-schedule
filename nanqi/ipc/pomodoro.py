r"""pomodoro.py —— 番茄专注的 IPC 处理器（v0.5.0 新增）。

【四个接口】
  * pomodoro-config  更新配置（时长/休息/每日目标…，支持只传要改的键）；
  * pomodoro-start   开始一段会话（work/short/long，可关联一项计划）；
  * pomodoro-cancel  放弃当前会话（专注放弃不计数，休息跳过）；
  * pomodoro-complete 结束当前会话——work 会话给今天 +1，然后清掉 active。

计时本身在前端（锚定 startedAt 时间戳），后端只记录三个事件，所以刷新
界面、重启应用都不会丢「还剩多久」。所有写操作都返回完整快照。
"""

from __future__ import annotations

from datetime import date as _date

from ..core.clock import date_key
from ..core.numbers import now_ms
from ..pomodoro import (
    POMODORO_KINDS,
    clean_pomodoro_active,
    clean_pomodoro_config,
    log_task_session,
    log_work_session,
)
from .base import HandlerMixin
from .envelope import ok

__all__ = ["PomodoroHandlers"]

_KIND_LABELS = {"work": "专注", "short": "短休息", "long": "长休息"}


class PomodoroHandlers(HandlerMixin):
    """番茄专注。"""

    def _handle_pomodoro_config(self, settings=None) -> dict:
        if settings is not None and not isinstance(settings, dict):
            raise ValueError("番茄设置格式不正确")

        def mutate(next_state: dict) -> None:
            existing = (next_state.get("pomodoro") or {}).get("config")
            next_state.setdefault("pomodoro", {})["config"] = clean_pomodoro_config(
                settings, existing=existing
            )

        return ok(self.store.change(mutate))

    def _handle_pomodoro_start(self, kind=None, task_id=None) -> dict:
        if kind not in POMODORO_KINDS:
            raise ValueError("番茄会话类型无效")
        if task_id is not None and not isinstance(task_id, str):
            raise ValueError("关联的计划无效")
        if not isinstance(task_id, str):
            task_id = None

        def mutate(next_state: dict) -> None:
            if task_id is not None and not any(t["id"] == task_id for t in next_state["tasks"]):
                raise ValueError("关联的计划不存在")
            if (next_state.get("pomodoro") or {}).get("active"):
                raise ValueError("已有一段进行中的番茄，先结束或放弃它")
            next_state.setdefault("pomodoro", {})["active"] = clean_pomodoro_active(
                {"kind": kind, "startedAt": now_ms(), "taskId": task_id}
            )

        return ok(self.store.change(mutate))

    def _handle_pomodoro_cancel(self) -> dict:
        def mutate(next_state: dict) -> None:
            active = (next_state.get("pomodoro") or {}).get("active")
            if not active:
                raise ValueError("当前没有进行中的番茄")
            next_state.setdefault("pomodoro", {})["active"] = None

        return ok(self.store.change(mutate))

    def _handle_pomodoro_complete(self) -> dict:
        def mutate(next_state: dict) -> None:
            active = (next_state.get("pomodoro") or {}).get("active")
            if not active:
                raise ValueError("当前没有进行中的番茄")
            next_state.setdefault("pomodoro", {})["active"] = None
            # 计数记在「完成那天」：跨零点的会话归属新的一天。
            if active["kind"] == "work":
                day = date_key(_date.today())
                log_work_session(next_state, day)
                if active.get("taskId"):
                    log_task_session(next_state, day, active["taskId"])

        return ok(self.store.change(mutate))
