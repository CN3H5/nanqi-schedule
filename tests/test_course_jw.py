"""test_course_jw.py —— 教务系统课表专用解析器（course_jw.parse_jw_schedule）的回归。

夹具按**真实快照的 DOM 结构**复刻（样本见 %APPDATA%/nanqi_schedule/course-pages/）：

  * 表头星期文本包在 div 里，且列序是**周日开头**：
    `<th scope="col"><div>星期日</div></th> … <div>星期六</div></th>`；
  * 行里混有 `<td style="display:none">` 占位列（真实页面第 3/8 节行开头各一个）。

这两点叠加导致 v0.2.0 的导入整体错位（第一课堂 bug1）：表头认不出 → 回退
「td 序号 = 星期序号」，再被隐藏列右推。本文件的期望值以滴答清单截图里的
真实上课星期为准（力学周二 / 线代周二与周四 / 数分一三五 / 体育周三 …）。
"""

from nanqi.course_jw import parse_jw_schedule


def _cell(name, weeks, timespan, start, end, code="XX0000.01 [1]", teacher="李老师", room="5204"):
    return f"""<td><div class="cell" data-range="{timespan.count(',') + 1}">
          <span class="start">{start}</span><span class="end">{end}</span>
          <div class="c">
            <h4 class="number">{code}</h4>
            <h3 class="title">{name}</h3>
            <p class="teacher" title="{teacher}"><span class="name">{teacher}</span></p>
            <p class="time"><span class="week">{weeks}</span><span class="timespan">{timespan}</span></p>
            <p class="classroom"><span class="name" title="{room}">{room}</span></p>
          </div></div></td>"""


def _section_th(number, start, end):
    return f'<th scope="row" class="span" data-start="{start}" data-end="{end}">{number}</th>'


JW_HTML = f"""
<html><body>
<table>
<thead><tr>
  <th colspan="2"></th>
  <th scope="col"><div>星期日</div></th>
  <th scope="col"><div>星期一</div></th>
  <th scope="col"><div>星期二</div></th>
  <th scope="col"><div>星期三</div></th>
  <th scope="col"><div>星期四</div></th>
  <th scope="col"><div>星期五</div></th>
  <th scope="col"><div>星期六</div></th>
</tr></thead>
<tbody>
<tr class="1"><th rowspan="5">上午</th>{_section_th(1, "07:50", "08:35")}
  {_cell("科普英语交流A", "4", "1,2", "07:50", "09:25")}
  <td></td>
  {_cell("力学A", "2-5,7-18", "1,2", "07:50", "09:25", code="PH1001A.01 [1]")}
  <td></td>
  {_cell("线性代数(B1)", "2-4,6-18", "1,2", "07:50", "09:25", code="MATH1002.01 [1]")}
  {_cell("科普英语交流A", "3,6-14", "1,2", "07:50", "09:25", code="FL1102A.02 [2]")}
  {_cell("力学A", "6", "1,2", "07:50", "09:25", code="PH1001A.01 [1]")}
</tr>
<tr class="2">{_section_th(2, "08:40", "09:25")}
  <td></td><td></td><td></td><td></td><td></td><td></td><td></td>
</tr>
<tr class="3"><td style="display: none;"></td>{_section_th(3, "09:45", "10:30")}
  {_cell("数学分析(B1)", "4", "3,4", "09:45", "11:20", code="MATH1001B.01 [1]")}
  {_cell("数学分析(B1)", "2-5,7-18", "3,4", "09:45", "11:20", code="MATH1001B.01 [1]")}
  {_cell("线性代数(B1)", "2-5,7-18", "3,4", "09:45", "11:20", code="MATH1002.02 [1]")}
  {_cell("数学分析(B1)", "2-5,7-18", "3,4", "09:45", "11:20", code="MATH1001B.02 [1]")}
  {_cell("力学A", "2-4,6-18", "3,4", "09:45", "11:20", code="PH1001A.02 [2]")}
  {_cell("数学分析(B1)", "3,6-18", "3,4", "09:45", "11:20", code="MATH1001B.02 [1]")}
  {_cell("线性代数(B1)", "6", "3,4", "09:45", "11:20", code="MATH1002.02 [1]")}
</tr>
<tr class="6"><th rowspan="5">下午</th>{_section_th(6, "14:00", "14:45")}
  <td></td><td></td><td></td>
  {_cell("基础体育", "2-5,7-18", "6,7", "14:00", "15:35", code="PE00001.15 [1]", room="西区操场（男生）")}
  <td></td><td></td><td></td>
</tr>
</tbody>
</table>
</body></html>
"""


def _keys(entries):
    return {(e["name"], e["start_time"], e["weekday"]) for e in entries}


def test_sunday_first_header_maps_columns_correctly():
    keys = _keys(parse_jw_schedule(JW_HTML))
    # 期望值与真实课表（滴答清单截图）逐条对齐
    assert ("力学A", "07:50", 2) in keys
    assert ("线性代数(B1)", "07:50", 4) in keys
    assert ("科普英语交流A", "07:50", 5) in keys
    assert ("基础体育", "14:00", 3) in keys


def test_hidden_filler_column_does_not_shift_later_cells():
    keys = _keys(parse_jw_schedule(JW_HTML))
    # 第 3 节行以 display:none 的占位列开头：修复前整行右移一格
    assert ("数学分析(B1)", "09:45", 1) in keys
    assert ("线性代数(B1)", "09:45", 2) in keys
    assert ("数学分析(B1)", "09:45", 3) in keys
    assert ("力学A", "09:45", 4) in keys
    assert ("数学分析(B1)", "09:45", 5) in keys
    # 修复前的错位结果（线代落在周四、数分落在周二）不该再出现
    assert ("线性代数(B1)", "09:45", 4) not in keys
    assert ("数学分析(B1)", "09:45", 2) not in keys


def test_single_week_makeups_keep_their_own_day_and_weeks():
    keys = _keys(parse_jw_schedule(JW_HTML))
    # 单周调课：第 4 周周日的数分、第 6 周周六的力学
    assert ("数学分析(B1)", "09:45", 7) in keys
    assert ("力学A", "07:50", 6) in keys
    sunday_math = [e for e in parse_jw_schedule(JW_HTML)
                   if e["name"] == "数学分析(B1)" and e["weekday"] == 7]
    assert len(sunday_math) == 1 and sunday_math[0]["weeks"] == [4]


def test_monday_first_plain_header_still_works():
    # 没有周日列、星期文本不包 div 的常见布局：回退映射仍然按表头顺序
    html = f"""
<html><body><table>
<thead><tr><th>节次</th><th>星期一</th><th>星期二</th><th>星期三</th>
<th>星期四</th><th>星期五</th><th>星期六</th><th>星期日</th></tr></thead>
<tbody>
<tr class="1">{_section_th(1, "08:00", "08:45")}
  {_cell("程序设计", "1-16", "1,2", "08:00", "09:35")}
  <td></td><td></td><td></td><td></td><td></td><td></td>
</tr>
</tbody></table></body></html>
"""
    entries = parse_jw_schedule(html)
    assert len(entries) == 1
    assert entries[0]["weekday"] == 1 and entries[0]["start_time"] == "08:00"


def test_page_without_cells_returns_empty():
    assert parse_jw_schedule("") == []
    assert parse_jw_schedule(None) == []
    assert parse_jw_schedule("<html><body><p>加载中…</p></body></html>") == []
