from datetime import datetime
from nanqi.core import clean_category, clean_task
from nanqi.reminder_service import ReminderService
from nanqi.store import Store


def setup_tasks(tmp_path):
    store = Store(data_dir=str(tmp_path), packaged=False)

    def mutate(state):
        category = state["categories"][0]["id"]
        state["categories"].append(clean_category({"id": "course", "name": "课程"}))
        for day in ("2026-12-14", "2026-12-16"):
            state["tasks"].append(clean_task({
                "title": "数学", "date": day, "time": "09:00", "duration": 90,
                "category": "course", "reminder": 30}, categories=["course"]))
        state["tasks"].append(clean_task({
            "title": "习题", "date": "2026-12-10", "time": "18:00", "duration": 30,
            "category": category, "reminder": -1, "homeworkCourse": "数学"}, categories=[category]))
    store.change(mutate)
    return store


def test_after_class(tmp_path):
    service = ReminderService(setup_tasks(tmp_path))
    for day in (14, 16):
        assert not service.collect(datetime(2026, 12, day, 10, 29))
        assert [e["stage"] for e in service.collect(datetime(2026, 12, day, 10, 30))] == ["assign"]
        service = ReminderService(Store(data_dir=str(tmp_path), packaged=False))
        assert not service.collect(datetime(2026, 12, day, 10, 31))


def test_sunday_before_first_class(tmp_path):
    store = setup_tasks(tmp_path)
    service = ReminderService(store)
    assert not service.collect(datetime(2026, 12, 13, 19, 59))
    entry, = service.collect(datetime(2026, 12, 13, 20))
    assert entry["stage"] == "submit"
    assert store.state["history"][-1]["taskId"] == entry["homeworkIds"][0]
    service = ReminderService(Store(data_dir=str(tmp_path), packaged=False))
    assert any(t.get("homeworkCourse") == "数学" for t in service.store.state["tasks"])
    assert not service.collect(datetime(2026, 12, 13, 20, 1))
    assert not service.collect(datetime(2026, 12, 15, 20))


def test_finished_or_unrelated(tmp_path):
    store = setup_tasks(tmp_path)
    work = next(t for t in store.state["tasks"] if t.get("homeworkCourse"))
    work["done"] = True
    assert not ReminderService(store).collect(datetime(2026, 12, 13, 20))
    work.update(done=False, homeworkCourse="物理")
    assert not ReminderService(store).collect(datetime(2026, 12, 13, 20))


def test_multiple_subjects_and_week_boundary(tmp_path):
    store = setup_tasks(tmp_path)

    def seed(state):
        category = state["categories"][0]["id"]
        state["categories"].append(clean_category({"id": "er-course", "name": "第二课堂"}))
        for day, time in (("2026-12-14", "15:00"), ("2026-12-14", "12:00"), ("2026-12-21", "14:00")):
            state["tasks"].append(clean_task({
                "title": "写作", "date": day, "time": time, "duration": 60,
                "category": "er-course", "reminder": 30}, categories=["er-course"]))
        for title in ("提纲", "初稿"):
            state["tasks"].append(clean_task({
                "title": title, "date": "2026-12-10", "time": "10:00", "duration": 30,
                "category": category, "reminder": -1, "homeworkCourse": "写作"}, categories=[category]))
    store.change(seed)
    service = ReminderService(store)
    entries = service.collect(datetime(2026, 12, 13, 21))
    assert sorted((e["task"]["time"], len(e["homeworkIds"])) for e in entries) == [
        ("09:00", 1), ("12:00", 2)]
    assert len(store.state["history"]) == 3
    assert not service.collect(datetime(2026, 12, 13, 22))
    assert any(e["stage"] == "assign" for e in service.collect(datetime(2026, 12, 14, 13, 3)))
    assert not service.collect(datetime(2026, 12, 14, 13, 4))
    # 二课原有的活动开始提醒和课后作业提醒各自独立。
    assert [e["stage"] for e in service.collect(datetime(2026, 12, 14, 14, 30))] == ["due"]
    assert [e["stage"] for e in service.collect(datetime(2026, 12, 20, 20))] == ["submit"]


def test_cross_midnight_and_late_launch(tmp_path):
    store = setup_tasks(tmp_path)
    course = next(t for t in store.state["tasks"] if t["date"] == "2026-12-14")
    course.update(time="23:30", duration=60)
    service = ReminderService(store)
    assert [e["stage"] for e in service.collect(datetime(2026, 12, 15, 0, 39))] == ["assign"]
    assert not service.collect(datetime(2026, 12, 16, 10, 40))
