"""课表 HTML 解析（course_import.parse_course_html）的测试。

两种版面各一份贴近真实的夹具：
  * 网格式：表头「节次/星期一…星期日」，课程格带 rowspan 与 <br> 分行；
  * 列表式：表头「课程名称/星期/节次/地点/教师/周次」，每行一门课。
"""

from nanqi.course_import import parse_course_html

GRID_HTML = """
<html><body>
<table id="kbgrid">
  <tr><th>节次</th><th>星期一</th><th>星期二</th><th>星期三</th><th>星期四</th><th>星期五</th><th>星期六</th><th>星期日</th></tr>
  <tr><td>1-2</td>
      <td>数学分析(B1)<br>张教授<br>1-16周<br>第二教学楼 2201</td>
      <td></td>
      <td>数学分析(B1)<br>张教授<br>1-16周<br>第二教学楼 2201</td>
      <td></td><td></td><td></td><td></td></tr>
  <tr><td>3-4</td>
      <td></td>
      <td rowspan="2">大学物理实验<br>李老师<br>3-12周<br>物理实验楼 305</td>
      <td></td><td></td><td></td><td></td><td></td></tr>
  <tr><td>5-6</td>
      <td>程序设计<br>王老师<br>1-8,10-16周<br>信息楼 110</td>
      <td></td><td></td><td></td><td></td><td></td></tr>
</table>
</body></html>
"""

GRID_HTML_CLOCK_LABELS = """
<html><body>
<table>
  <tr><th>时间</th><th>周一</th><th>周二</th><th>周三</th><th>周四</th><th>周五</th></tr>
  <tr><td>07:50-09:25</td><td>英语读写<br>陈教师<br>1-16周<br>东区 5101</td>
      <td></td><td></td><td></td><td></td></tr>
</table>
</body></html>
"""

LIST_HTML = """
<html><body>
<table class="kblist">
  <tr><th>课程名称</th><th>星期</th><th>节次</th><th>地点</th><th>教师</th><th>周次</th></tr>
  <tr><td>数据结构</td><td>星期三</td><td>6-7</td><td>西区 3C 201</td><td>刘老师</td><td>1-16周</td></tr>
  <tr><td>数据结构</td><td>星期五</td><td>6-7</td><td>西区 3C 201</td><td>刘老师</td><td>1-16周</td></tr>
</table>
</body></html>
"""


def test_grid_layout_extracts_courses_with_times_and_weeks():
    courses = parse_course_html(GRID_HTML)
    by_name = {}
    for course in courses:
        by_name.setdefault(course["name"], []).append(course)

    analysis = by_name["数学分析(B1)"]
    assert len(analysis) == 2
    assert {c["weekday"] for c in analysis} == {1, 3}
    assert analysis[0]["start_time"] == "07:50"
    assert analysis[0]["end_time"] == "09:25"
    assert (analysis[0]["first_week"], analysis[0]["last_week"]) == (1, 16)
    assert analysis[0]["location"] == "第二教学楼 2201"
    assert analysis[0]["teacher"] == "张教授"

    physics = by_name["大学物理实验"]
    assert len(physics) == 1
    # rowspan=2 从「3-4」行跨到「5-6」行：节次范围应合并为 3-6
    assert (physics[0]["start_section"], physics[0]["end_section"]) == (3, 6)
    assert physics[0]["start_time"] == "09:45"
    assert physics[0]["end_time"] == "14:45"

    programming = by_name["程序设计"]
    # 多段周次「1-8,10-16周」取整体首尾
    assert (programming[0]["first_week"], programming[0]["last_week"]) == (1, 16)


def test_grid_layout_with_clock_row_labels():
    courses = parse_course_html(GRID_HTML_CLOCK_LABELS)
    assert len(courses) == 1
    assert courses[0]["name"] == "英语读写"
    assert courses[0]["weekday"] == 1
    assert (courses[0]["start_section"], courses[0]["end_section"]) == (1, 2)


def test_list_layout_extracts_courses():
    courses = parse_course_html(LIST_HTML)
    assert len(courses) == 2
    assert all(c["name"] == "数据结构" for c in courses)
    assert {c["weekday"] for c in courses} == {3, 5}
    assert courses[0]["start_time"] == "14:00"
    assert courses[0]["location"] == "西区 3C 201"
    assert courses[0]["teacher"] == "刘老师"


def test_unrelated_html_returns_empty_list():
    assert parse_course_html("<html><body><p>没有课表</p></body></html>") == []
    assert parse_course_html("") == []
    assert parse_course_html("<table><tr><td>只有一格</td></tr></table>") == []


def test_course_name_with_digits_is_not_mistaken_for_section_label():
    html = """
    <table>
      <tr><th>节次</th><th>星期一</th><th>星期二</th><th>星期三</th><th>星期四</th><th>星期五</th></tr>
      <tr><td>1-2</td><td>数学分析(B1)<br>1-16周</td><td></td><td></td><td></td><td></td></tr>
    </table>
    """
    courses = parse_course_html(html)
    assert len(courses) == 1
    assert courses[0]["name"] == "数学分析(B1)"
    assert courses[0]["start_section"] == 1


# ------------------------------------------------------------------ 重复导入自愈
#
# v0.2.x 的课表解析把星期整体错位：旧导入的任务日期全错（分类还停留在 work），而
# 逐条去重的键是 标题+日期+时刻，对不上键。所以重复导入时把「备注带『来源：教务
# 系统课表导入』」的旧任务**整组替换**——不管它当初被写进哪个分类、哪个时刻。用户
# 升级后再点一次「一键添加」，脏日程以正确日期长回来。课程没有过期概念：过去的
# 周次也照常生成，导入文案不再出现「跳过已过期」。


def _course(weekday=2, weeks=None):
    return {
        "name": "线性代数(B1)",
        "weekday": weekday,
        "start_section": 3,
        "end_section": 4,
        "start_time": "09:45",
        "end_time": "11:20",
        "first_week": 1,
        "last_week": 18,
        "weeks": weeks if weeks is not None else [2, 3, 4],
        "weeks_text": "2-4",
        "location": "5204",
        "teacher": "张老师",
        "code": "MATH1002.01",
    }


def _semester_start():
    from datetime import date, timedelta

    today = date.today()
    return today - timedelta(days=today.weekday())  # 本周一


def _import(store, courses):
    from nanqi.import_service import ImportService

    return ImportService._create_course_tasks(ImportService(store), courses, _semester_start())


def test_reimport_replaces_stale_imported_course_tasks(tmp_path):
    from nanqi.store import Store

    store = Store(data_dir=str(tmp_path / "data"), packaged=False)
    stale_date = _semester_start().strftime("%Y-%m-%d")  # 旧解析产生的错误日期
    store.state["tasks"].append(
        {
            "id": "stale-1",
            "title": "线性代数(B1)",
            "date": stale_date,
            "time": "09:45",
            "duration": 95,
            "reminder": 30,
            "category": "work",  # v0.2 时代连分类都没归位（这正是旧版真实数据的样子）
            "notes": "来源：教务系统课表导入",
        }
    )
    created = _import(store, [_course()])
    assert created == 3  # 第 2-4 周各一项（fixture 的 weeks 只给了 2-4 周）
    dates = sorted(t["date"] for t in store.state["tasks"] if t["title"] == "线性代数(B1)")
    assert stale_date not in dates  # 错误日期的旧任务被替换掉了
    assert len(dates) == 3
    for task in store.state["tasks"]:
        if task["title"] == "线性代数(B1)":
            assert (task["date"], task["time"]) != (stale_date, "09:45")
            assert task["category"] == "course"  # 重建时归位到课程分类


def test_reimport_keeps_user_created_same_title_task(tmp_path):
    from nanqi.store import Store

    store = Store(data_dir=str(tmp_path / "data"), packaged=False)
    manual_date = (_semester_start().strftime("%Y-%m-%d"))
    store.state["tasks"].append(
        {
            "id": "manual-1",
            "title": "线性代数(B1)",
            "date": manual_date,
            "time": "09:45",
            "duration": 95,
            "reminder": 30,
            "category": "course",
            "notes": "自己手动记的一节答疑课",  # 备注无「导入」——不许动
        }
    )
    _import(store, [_course()])
    manual = [t for t in store.state["tasks"] if t.get("id") == "manual-1"]
    assert len(manual) == 1  # 用户手建的任务不被替换


def test_course_batch_indexes_existing_tasks_once(tmp_path, monkeypatch):
    from datetime import timedelta

    from nanqi import import_service
    from nanqi.core import clean_task
    from nanqi.store import Store

    store = Store(data_dir=str(tmp_path / "data"), packaged=False)
    course = _course(weeks=[1, 2])
    manual = clean_task({"title": course["name"],
                         "date": (_semester_start() + timedelta(days=1)).isoformat(),
                         "time": course["start_time"], "duration": 95, "reminder": -1, "category": "work"})
    store.change(lambda state: state["tasks"].append(manual))
    original_key = import_service.task_key
    manual_lookups = 0

    def count_key(task):
        nonlocal manual_lookups
        if task["id"] == manual["id"]:
            manual_lookups += 1
        return original_key(task)

    monkeypatch.setattr(import_service, "task_key", count_key)
    assert _import(store, [course, course]) == 1
    assert [task["id"] for task in store.state["tasks"]].count(manual["id"]) == 1
    assert manual_lookups == 1


def test_course_import_keeps_past_instances(tmp_path):
    """课程没有「过期」：学期开始以来已经上过的周次也照常生成，不丢。"""
    from datetime import date, timedelta

    from nanqi.import_service import ImportService
    from nanqi.store import Store

    store = Store(data_dir=str(tmp_path / "data"), packaged=False)
    start = _semester_start() - timedelta(days=14)  # 学期两周前就开始了
    created = ImportService._create_course_tasks(
        ImportService(store), [_course(weeks=[1, 3])], start
    )
    assert created == 2  # 第 1 周（两周前）与第 3 周（本周）都在
    first = min(t["date"] for t in store.state["tasks"])
    assert first < date.today().strftime("%Y-%m-%d")  # 过去的那一节没有被丢


def test_exam_reimport_replaces_stale_rows(tmp_path):
    """考试重复导入：旧导入（时刻可能是错的）整组替换，而不是越积越多。"""
    from datetime import date, timedelta

    from nanqi.import_service import ImportService
    from nanqi.store import Store

    store = Store(data_dir=str(tmp_path / "data"), packaged=False)
    exam_day = (date.today() + timedelta(days=7)).strftime("%Y-%m-%d")
    store.state["tasks"].append(
        {
            "id": "stale-exam",
            "title": "线性代数",
            "date": exam_day,
            "time": "08:00",  # 旧数据写错的时刻
            "duration": 120,
            "reminder": 30,
            "category": "work",
            "notes": "来源：教务系统考试导入",
        }
    )
    created = ImportService._create_exam_tasks(
        ImportService(store),
        [
            {
                "name": "线性代数",
                "date": exam_day,
                "time": "09:00",
                "end_time": "11:00",
                "location": "5201",
            }
        ],
    )
    assert created == 1
    times = [t["time"] for t in store.state["tasks"] if t["title"] == "线性代数"]
    assert times == ["09:00"]  # 错误的 08:00 被替换，不是并存


def test_ercourse_reimport_replaces_only_covered_dates(tmp_path):
    """二课替换只覆盖本次读到的日期范围：单日 HTML 兜底不误删其它天的导入日程。"""
    from datetime import date, timedelta

    from nanqi.import_service import ImportService
    from nanqi.store import Store

    store = Store(data_dir=str(tmp_path / "data"), packaged=False)
    this_day = (date.today() + timedelta(days=7)).strftime("%Y-%m-%d")
    other_day = (date.today() + timedelta(days=14)).strftime("%Y-%m-%d")
    store.state["tasks"].extend(
        [
            {
                "id": "old-time",
                "title": "团日活动",
                "date": this_day,
                "time": "08:00",  # 旧数据写错的时刻
                "duration": 120,
                "reminder": 30,
                "category": "er-course",
                "notes": "来源：二课（团学活动）导入",
            },
            {
                "id": "other-day",
                "title": "马拉松",
                "date": other_day,
                "time": "09:00",
                "duration": 180,
                "reminder": 30,
                "category": "er-course",
                "notes": "来源：二课（团学活动）导入",
            },
        ]
    )
    created = ImportService._create_ercourse_tasks(
        ImportService(store),
        [{"title": "团日活动", "date": this_day, "time": "10:00", "end_time": "12:00"}],
    )
    assert created == 1
    remaining = {t["id"]: t["time"] for t in store.state["tasks"]}
    assert "old-time" not in remaining  # 本次读到的日期：错误时刻被替换
    assert remaining.get("other-day") == "09:00"  # 范围外的导入日程：没被动
    assert list(remaining.values()).count("10:00") == 1


def test_semester_start_anchor_from_html():
    """教务课表页的 startDate 是第 1 周锚点（周日开头排周），换算成第 1 周周一。"""
    from datetime import date

    from nanqi.course_import import semester_start_from_html

    # 2026-08-30 是周日：第 1 周的周一就是下一天
    assert semester_start_from_html('<span id="startDate">2026-08-30</span>') == date(2026, 8, 31)
    # 锚点落在周内其它天时，回到那一周的周一
    assert semester_start_from_html('<span id="startDate">2026-09-02</span>') == date(2026, 8, 31)
    assert semester_start_from_html("没有锚点的页面") is None
    assert semester_start_from_html('<span id="startDate">乱写的</span>') is None
