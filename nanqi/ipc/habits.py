r"""habits.py —— 习惯打卡的 IPC 处理器（v0.4.0 新增）。

【三个接口】
  * habit-save   新建或编辑一个习惯（带 id 且存在 = 编辑，继承 createdAt）；
  * habit-remove 删除习惯（记录随之删除——习惯不是任务，没有回收站）；
  * habit-check  打卡 / 取消某一天的打卡（done=false 时删掉那条记录）。

所有写操作都走 `store.change`：深拷贝上修改 → 校验落盘 → 广播快照，
失败时数据原样不动，前端拿到的仍是旧状态。
"""

from __future__ import annotations

from datetime import date as _date

from ..habits import MAX_HABITS, clean_habit
from ..core.clock import parse_calendar_date
from .base import HandlerMixin
from .envelope import ok

__all__ = ["HabitHandlers"]


class HabitHandlers(HandlerMixin):
    """习惯打卡。"""

    def _handle_habit_save(self, habit=None) -> dict:
        if not isinstance(habit, dict):
            raise ValueError("习惯格式不正确")
        habits = list(self.store.state.get("habits") or [])
        existing = None
        if habit.get("id"):
            existing = next((h for h in habits if h.get("id") == habit["id"]), None)
            if existing is None:
                raise ValueError("要编辑的习惯不存在")
        cleaned = clean_habit(habit, existing=existing)
        if existing is None and len(habits) >= MAX_HABITS:
            raise ValueError(f"习惯最多 {MAX_HABITS} 个")

        def mutate(next_state: dict) -> None:
            kept = [h for h in next_state["habits"] if h["id"] != cleaned["id"]]
            kept.append(cleaned)
            # 按创建时间排序，编辑不会让习惯在列表里跳位。
            kept.sort(key=lambda h: h.get("createdAt") or 0)
            next_state["habits"] = kept

        return ok(self.store.change(mutate))

    def _handle_habit_remove(self, habit_id=None) -> dict:
        if not isinstance(habit_id, str) or not habit_id:
            raise ValueError("习惯 ID 无效")

        def mutate(next_state: dict) -> None:
            kept = [h for h in next_state["habits"] if h.get("id") != habit_id]
            if len(kept) == len(next_state["habits"]):
                raise ValueError("要删除的习惯不存在")
            next_state["habits"] = kept

        return ok(self.store.change(mutate))

    def _handle_habit_check(self, habit_id=None, date_text=None, done=True) -> dict:
        if not isinstance(habit_id, str) or not habit_id:
            raise ValueError("习惯 ID 无效")
        if not isinstance(date_text, str) or parse_calendar_date(date_text) is None:
            raise ValueError("打卡日期无效")
        if parse_calendar_date(date_text) > _date.today():
            raise ValueError("不能打卡未来的日期")

        def mutate(next_state: dict) -> None:
            for habit in next_state["habits"]:
                if habit["id"] == habit_id:
                    records = habit.setdefault("records", {})
                    if done:
                        records[date_text] = True
                    else:
                        records.pop(date_text, None)
                    return
            raise ValueError("习惯不存在")

        return ok(self.store.change(mutate))
