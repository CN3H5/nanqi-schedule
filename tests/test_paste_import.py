"""test_paste_import.py —— 粘贴批量导入的清洗管线（controller_data.build_paste_tasks）。

不碰 Qt、不碰前端：纯函数层——草稿逐条过 ics.build_tasks（clean_task 校验 +
make_series 展开重复），坏草稿跳过计数，容量护栏抛 ValueError。
"""

from __future__ import annotations

import pytest

from nanqi.controller_data import build_paste_tasks

IDS = ["work", "life"]
GOOD = {"title": "班会", "date": "2026-12-10", "time": "15:00", "duration": 60, "reminder": 10}


def test_build_creates_and_skips_bad_rows():
    drafts = [
        GOOD,
        {"title": "缺时间", "date": "2026-12-10"},
        {"title": "", "date": "2026-12-10", "time": "15:00"},
    ]
    created, skipped = build_paste_tasks(drafts, IDS, 0)
    assert len(created) == 1 and skipped == 2
    assert created[0]["title"] == "班会"
    assert created[0]["category"] == "work"  # 缺分类落到第一个


def test_repeat_expands_into_series():
    created, skipped = build_paste_tasks(
        [{**GOOD, "repeat": {"frequency": "weekly", "until": "2026-12-31"}}], IDS, 0
    )
    assert skipped == 0 and len(created) == 4  # 12-10 起每周一次，到 12-31
    assert len({task["seriesId"] for task in created}) == 1


def test_rejects_when_nothing_survives():
    with pytest.raises(ValueError, match="没有识别出可导入"):
        build_paste_tasks([{"title": "x", "date": "bad"}], IDS, 0)


def test_rejects_when_total_exceeds_cap():
    with pytest.raises(ValueError, match="10000"):
        build_paste_tasks([GOOD], IDS, 10000)
    # 恰好在容量内不报错
    created, _ = build_paste_tasks([GOOD], IDS, 9999)
    assert len(created) == 1
