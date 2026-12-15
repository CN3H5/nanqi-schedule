"""Pure scheduling and persisted delivery bookkeeping, separate from windows."""
from datetime import datetime, timedelta

from .core.clock import at
from .core.reminder import reminder_at
from .course_reminder import notifications, is_course, classroom_of
from .weather import weather_note


def schedule_key(task):
    return "|".join(str(task.get(k, "")) for k in ("date", "time", "reminder", "duration"))


def homework_entries(tasks, moment, delivered):
    tomorrow = moment.date() + timedelta(days=1)
    monday = (tomorrow - timedelta(days=tomorrow.weekday())).isoformat()
    tomorrow_key = tomorrow.isoformat()
    today = moment.date().isoformat()
    yesterday = (moment.date() - timedelta(days=1)).isoformat()
    first = {}
    unfinished = {}
    for task in tasks:
        if moment.hour >= 20 and task.get("homeworkCourse") and not task.get("done"):
            unfinished.setdefault(task["homeworkCourse"], []).append(task)
        if task.get("category") not in ("course", "er-course"):
            continue
        day, title = task["date"], task["title"]
        if moment.hour >= 20 and monday <= day <= tomorrow_key:
            if title not in first or (day, task["time"]) < (first[title]["date"], first[title]["time"]):
                first[title] = task
        if day in (today, yesterday) and not task.get("done") and task["reminder"] >= 0:
            end = datetime.fromisoformat(day + "T" + task["time"]) + timedelta(minutes=task["duration"])
            if end <= moment < end + timedelta(minutes=10) and f"{day}:{task['id']}:assign" not in delivered:
                yield {"task": task, "stage": "assign", "title": f"{title} 已下课",
                       "body": "有作业吗？点击添加作业待办。"}
    if moment.hour < 20:
        return
    for title, task in first.items():
        work = unfinished.get(title)
        if not work or task.get("done") or task["date"] != tomorrow_key or task["reminder"] < 0:
            continue
        if f"{tomorrow_key}:{task['id']}:submit" not in delivered:
            yield {"task": task, "stage": "submit", "title": f"明天记得交{title}作业",
                   "body": f"{len(work)} 项未完成 · " + "、".join(w["title"] for w in work),
                   "homeworkIds": [w["id"] for w in work]}


class ReminderService:
    def __init__(self, store):
        self.store = store
        self._tasks = None

    def _index(self, tasks, day, zone):
        # Store.persist 原子替换整个状态。只保留当前快照的索引，跨日和时区变化时重算。
        tomorrow = day + timedelta(days=1)
        start = min(day - timedelta(days=1), tomorrow - timedelta(days=tomorrow.weekday())).isoformat()
        end = tomorrow.isoformat()
        today = day.isoformat()
        staged, alarms = [], []
        next_alarm = float("inf")
        for task in tasks:
            course = is_course(task)
            if ((course and task["date"] == today)
                    or (task["category"] in ("course", "er-course") and start <= task["date"] <= end)
                    or (task.get("homeworkCourse") and not task.get("done"))):
                staged.append(task)
            if not course or task.get("snoozeUntil"):
                due = reminder_at(task)
                if due is not None:
                    alarms.append((due, task))
                    next_alarm = min(next_alarm, due)
        self._tasks, self._day, self._zone = tasks, day, zone
        self._staged, self._alarms, self._next_alarm = staged, alarms, next_alarm
        self._checked = None

    def collect(self, now=None, weather=None):
        moment = now or datetime.now()
        milliseconds = int(moment.timestamp() * 1000)
        snapshot = self.store.state["tasks"]
        day = moment.date()
        # 使用本地墙钟与绝对时间之差识别夏令时和运行期间的时区调整。
        zone = moment.hour * 3600 + moment.minute * 60 + moment.second - milliseconds // 1000
        if self._tasks is not snapshot or self._day != day or self._zone != zone:
            self._index(snapshot, day, zone)
        tasks = self._staged
        bad = bool(isinstance(weather, dict) and (weather.get("judge") or {}).get("bad"))
        minute = (moment.hour, moment.minute, bad)
        # 课程按分钟判定，稍后提醒保留毫秒精度。写入失败时不标记已检查。
        if milliseconds < self._next_alarm and (not tasks or minute == self._checked):
            return []
        delivered = set()
        for task in tasks:
            saved = task.get("deliveryState", {})
            if saved.get("schedule") is not None and saved.get("schedule") == schedule_key(task):
                delivered.update(f"{task['date']}:{task['id']}:{s}" for s in saved.get("stages", []))
        pending = [t for t in tasks if not t.get("snoozeUntil")]
        entries = notifications(pending, moment, delivered=delivered,
                                bad_weather=bad, weather_note=weather_note(weather))
        # Snooze is independent of task category and takes precedence over stages.
        snooze_stages = None
        due = (t for when, t in self._alarms if when <= milliseconds) if milliseconds >= self._next_alarm else ()
        for task in sorted(due, key=at):
            consume = []
            if is_course(task) and task.get("snoozeUntil"):
                if snooze_stages is None:
                    snooze_stages = {}
                    for entry in notifications(tasks, moment, delivered=delivered, bad_weather=bad):
                        snooze_stages.setdefault(entry["task"]["id"], []).append(entry["stage"])
                consume = snooze_stages.get(task["id"], [])
            entries.append({"task": task, "stage": "snooze" if task.get("snoozeUntil") else "due", "consumeStages": consume,
                            "title": task["title"], "body": f"{task['date']} {task['time']} · 计划提醒"})
        # Adjacent course room changes are also stages and survive restarts.
        today = moment.strftime("%Y-%m-%d")
        courses = sorted((t for t in pending if t.get("category") == "course" and
                          t["date"] == today and not t.get("done") and t["reminder"] >= 0), key=lambda t: t["time"])
        minutes = moment.hour * 60 + moment.minute
        for current, following in zip(courses, courses[1:]):
            clock = lambda t: int(t["time"][:2]) * 60 + int(t["time"][3:])
            end, start = clock(current) + current["duration"], clock(following)
            key = f"{following['date']}:{following['id']}:change"
            room, previous_room = classroom_of(following), classroom_of(current)
            if room and previous_room and room != previous_room and 0 <= start - end <= 5 and end <= minutes < start + 5 and key not in delivered:
                entries.append({"task": following, "stage": "change", "title": "换教室",
                                "body": f"下节课 {following['title']}（{following['time']} 开始） · {classroom_of(following)}"})
        entries.extend(homework_entries(tasks, moment, delivered))
        if not entries:
            self._checked = minute
            return []

        def commit(state):
            self.store.next_reminder_message(state)
            by_id = {t["id"]: t for t in state["tasks"]}
            for entry in entries:
                task = by_id[entry["task"]["id"]]
                if entry["stage"] == "assign":
                    self.store.push_history(state, task["id"], milliseconds)
                    state["history"][-1]["homeworkStage"] = "assign"
                elif entry["stage"] == "submit":
                    for task_id in entry["homeworkIds"]:
                        self.store.push_history(state, task_id, milliseconds)
                        state["history"][-1]["homeworkStage"] = "submit"
                else:
                    task["notifiedAt"] = milliseconds
                    task["snoozeUntil"] = None
                consume = entry.get("consumeStages", [])
                if entry["stage"] in ("assign", "submit") or (is_course(task) and (consume or entry["stage"] not in ("due", "snooze"))):
                    old = task.get("deliveryState", {})
                    stages = old.get("stages", []) if old.get("schedule") == schedule_key(task) else []
                    add = consume if entry["stage"] == "snooze" else [entry["stage"]]
                    task["deliveryState"] = {"schedule": schedule_key(task), "stages": sorted(set(stages + add))}
                # 课程（课表）与计划相互独立：上课提醒是「到了就走」的瞬时通知，
                # 不进提醒中心、不提供「完成」按钮（用户明确要求）；
                # 考试与普通待办照旧留历史。
                if task.get("category") != "course" and entry["stage"] not in ("assign", "submit"):
                    self.store.push_history(state, task["id"], milliseconds)
        self.store.change(commit)
        return entries
