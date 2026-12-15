"""Clock, persistence and retry boundaries for the background reminder index."""
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from nanqi.core import clean_task
from nanqi.store import Store
from nanqi.reminder_service import ReminderService


def schedule(tmp_path):
    store = Store(data_dir=str(tmp_path), packaged=False)
    category = store.state["categories"][0]["id"]
    task = clean_task(dict(title="作业", category=category, date="2026-12-15", time="11:00",
                           duration=30, reminder=10), categories=[category])
    store.change(lambda s: s["tasks"].append(task))
    return store, ReminderService(store)


def test_alarm_index_does_not_rescan_or_miss_a_new_snooze(tmp_path):
    store, service = schedule(tmp_path)
    moment = datetime(2026, 12, 15, 10, 49)
    with patch.object(service, "_index", wraps=service._index) as index:
        for seconds in range(60):
            assert not service.collect(moment + timedelta(seconds=seconds))
        assert index.call_count == 1
        deadline = moment + timedelta(seconds=59, milliseconds=500)
        store.change(lambda s: s["tasks"][0].update(snoozeUntil=int(deadline.timestamp()*1000)))
        assert not service.collect(deadline - timedelta(milliseconds=1))
        assert [e["stage"] for e in service.collect(deadline)] == ["snooze"]
        assert index.call_count == 2
        assert not service.collect(moment + timedelta(minutes=1))


def test_due_alarm_retries_after_failed_commit(tmp_path, monkeypatch):
    store, service = schedule(tmp_path)
    now = datetime(2026, 12, 15, 10, 50)
    with monkeypatch.context() as context:
        def fail(_):
            raise OSError("disk full")
        context.setattr(store, "persist", fail)
        with pytest.raises(OSError):
            service.collect(now)
    assert [e["stage"] for e in service.collect(now)] == ["due"]
    assert not service.collect(now)


def test_sleep_midnight_and_disabled_reminder(tmp_path):
    store, service = schedule(tmp_path)
    assert not service.collect(datetime(2026, 12, 14, 18))
    store.change(lambda s: s["tasks"][0].update(reminder=-1))
    assert not service.collect(datetime(2026, 12, 16, 8))
    store.change(lambda s: s["tasks"][0].update(reminder=10))
    assert [e["stage"] for e in service.collect(datetime(2026, 12, 16, 8))] == ["due"]
