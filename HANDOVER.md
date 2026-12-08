# 南七日程 v1.4.2 开发交接

## v1.4.2（AI 改造 + 应用互通 + 重复扩档 + 单行渲染）

这一版按用户多选题勾选落地四组改动：AI 助手改造（解析精度 / 流式 / 多轮 / 快捷动作）、与其它日程应用互通（ICS 双向 + 滴答清单 CSV + 粘贴批量导入）、重复计划扩档（每月 / 每年）、改动增量渲染（单行通路）+ 搜索定位与便签联动。版本号源 `nanqi/__init__.py` 的 `__version__ = "1.4.2"`；`一键发版.bat` 的 `RELEASE_VERSION`（ASCII 行直接 Edit）与 `一键运行.bat` 第 2 行注释（GBK，PowerShell 936 编码往返替换）已同步。**安装包未打**（等用户指令后跑 `一键发版.bat`）。

### AI 助手改造（llm.py + renderer.js 990–1092）

- 解析提示词重写：`build_messages`（llm.py:94）——字段定义全量给出、附 14 天日期（周X）对照表（`_date_table` llm.py:86）、两条 few-shot 示例；新增 endTime / reminder / kind / priority / tags；输出由 `_RESPONSE_SCHEMA`（llm.py:159）约束，旧 llama-server 不认 schema 时退普通请求再 `_extract_json`；`clean_result`（llm.py:178）严格收敛越界字段。
- 流式：`request_parse` 的 job 带 partial，`_chat_stream`/`_sse_content`（llm.py:656/679）走 SSE 逐块回调；前端 `aiPartialFields`（renderer.js:990）逐字预览。
- 多轮：解析完成后前端快照编辑器状态，追问再点 AI 时带 task 上下文（build_messages 尾段「没提到的字段沿用原值」）。
- 快捷动作：`_ACTION_SCHEMAS`（postpone/split/retitle，llm.py:236）+ `action_messages`/`clean_action`；前端 `runAiAction`（renderer.js:1055–1092）结果落回编辑器供确认。

### 应用互通（ics.py + dida_csv.py + controller_data.py + paste-model.js）

- ICS：`nanqi/ics.py`（export_ics / parse_events / build_tasks）；入口在 `controller_data.py:94` 起的「日历互通」区（export_ics:96 / import_ics:112），bridge.js:128–131。导出按展开事项写 VEVENT、X-NANQI-* 私有属性往返；导入只收单次事件、克制降级（跨天截 24h、复杂重复取第一次）。
- 滴答 CSV：`nanqi/dida_csv.py`（export_csv / parse_rows）宽别名表（中英表头都认）；controller_data.py export_csv:129 / import_csv:145，bridge.js:132–133。
- 粘贴批量导入：`assets/web/paste-model.js` 前端逐行识别 + AI 排版开关；后端 `controller_data.build_paste_tasks`（:28，PASTE_MAX_ITEMS=100，每条独立过 ics.build_tasks）；前端弹窗 renderer.js:1336–1400（入口 = 新建日程弹窗的「粘贴导入」卡，kind='paste' → openPaste）。
- 教务旧入口（controller_import.py 的 .ics/.txt 课表导入）是不复用的专用通路，行为不变。

### 重复扩档（recurrence.py + 全链）

- `_month_dates`（recurrence.py，make_series 前）：每 step 月展开，月末截断按 start.day 对每个落点独立生效（1/31→2/28→3/31 不漂移），闰日 2/29 平年落 2/28；MAX_SERIES 在 UUID 分配前检查，year>9999 break。
- `make_series`：frequency 白名单加 monthly/yearly，早返回分支先生成全部日期再分配 seriesId（count-first 失败语义不变）。
- 前端全链：index.html 选择器加每月/每年；repeatUntil 默认 183/730 天；`syncEditorHint` 次数预估与后端同款截断算法；三处标签映射（renderChips / paste 预览 / syncEditorHint）；quickparse 每月/每年正则（「每半年」「每两年」不误伤）；paste-model REPEAT_SPAN；llm.py `_REPEATS` + prompt 枚举。

### 单行渲染通路（renderer.js 225–263 + renderList/renderBoard）

- `paintCalendar` 支持每组可选 rows 分解（{head, sel, items}）：块内逐行比对，只替换变化行 + 变化标题；行数 / 选择器 / DOM 对不上回退整块 outerHTML。`calRows` 与 `calCache` 平行维护，reload 时按 parts 长度切片。
- renderList 全部分组、renderBoard 三列带 rows；`scheduleBoardFill` 补齐后把列登记为完整块（顺带修了填充列从未入 calCache 的旧问题）；`scheduleListFill` 同步推行分解。
- 字节一致由构造保证（行字符串与整块来自同一 map 结果）；renderer.js 不可 node 直测，靠 node --check + 既有套件 + 真窗口验收。

### 搜索定位与便签联动（renderer.js + style.css:153）

- `locateTask`（renderer.js:1563）：清单行图钉（row() 的 data-locate，点击分发 :1186）跳周视图 + flashTask 高亮，不开编辑器。
- 便签任务点编辑走 widget.js data-edit → api.editTask → onEditTask（renderer.js:1877，v1.4.1 已升级为强制周视图 + 高亮）——便签反向联动共用这条通路。

### 测试基线与待办

- pytest 全量 708 通过；新增 tests/test_ics.py、test_dida_csv.py、test_paste_import.py；test_task_series 加 4 组每月/每年用例（独立标识、月末截断、闰年展开、上限拒绝）；test_core / test_llm 的旧负例同步（monthly/yearly 已合法，改用 quarterly/decade）。node 7 份 56 条通过（quickparse / paste 新增每月每年与默认跨度断言）。
- 待办：① 真窗口视觉验收（粘贴弹窗、导入确认框、图钉高亮、AI 逐字预览）按用户排期；② 800/3000 条长清单探针（`NANQI_PERF_SEED=800 py -X utf8 tests/ui_perf_probe.py interact`）决定滚动虚拟化做不做；③ 安装包待用户指令（`一键发版.bat`）；④ 上一版遗留：`.venv-broken-bak`（652 MB）待确认后删除。

## v1.4.1（动画时序 + 周视图防溢出 + 联动增强）

这一版在 `v1.4.0` 之上按用户勾选的三道多选题落地：动画时序取「两阶段渲染」、课程显示取「周视图防溢出」、联动取「四周点日下钻 + 选中日期全联动 + 提醒定位升级」。版本号源 `nanqi/__init__.py` 的 `__version__ = "1.4.1"`；`一键发版.bat` 的 `RELEASE_VERSION`（UTF-8）与 `一键运行.bat` 第 2 行注释（GBK）已同步。**安装包未打**（补丁版本，等用户指令后跑 `一键发版.bat`）。

### 两阶段渲染（renderer.js 341–440、399–432、489–500）

- 切换日历视图（four/week/agenda/matrix）时 `renderNow` 先走 `paintShell()` 画骨架壳层（区块数与 sel 与全量构建完全一致，four=28 空日格、week=7 表头+7 小时列、agenda=按 busy 天的分组骨架、matrix=4 空格），随即 `wrapForAnimation()`，再 `render()` 下一帧补内容——补帧走 `paintCalendar` 逐块补丁（calKey 已等于 calBase），**不动 `.view-enter` 容器**，动画从头播完。
- `no-enter` 门控改为 `!newView&&!shellPhase`：壳层帧与补帧期间动画可用；`shellPhase` 在主路径 `finally` 里清除。`renderPanel(newView||shellPhase,…)` 让右栏入场动画照常重放。
- 壳层帧周视图把 `scrollTop` 预置 8*72，补帧的 `scroll??8*72` 恢复逻辑读到同一值；看板/清单不进两阶段（board-layout 全量签名 / 渐进填充兜底）。拖拽期间不进壳层（deferredRender 照旧）。
- agenda 壳层不能用 `viewTasks()`（壳层帧没有 frameCache），直接 `filtered().filter(inRange)`（inRange 有无 frameCache 的兜底）。

### 周视图防溢出（renderer.js 525–529、555–580）

- `WEEK_LANE_CAP=4`：重叠事件泳道超上限时复用「最早结束」泳道（`laneEnds.indexOf(Math.min(...laneEnds))`），极端日程列内叠放，不再把天挤出去。
- 列宽自适应：`avail=$('.week-scroll').clientWidth-48`，总最小宽超出时按 `avail/totalMin` 比例压缩（下限 32px），7 天完整可见。读 clientWidth 强制布局一次，换视图/翻页本来就伴随布局。

### 联动增强（renderer.js 386–398、1022–1030、1591）

- 四周点日下钻：click 分发 `data-date` 分支中 `mode==='four'` 时 `anchor=monday(parse(selected))` + `setCalendarMode('week')`（localStorage 持久化）。
- 选中列联动：`.week-column` 加 `data-date`；`revealWeekColumn(force)` 在进入周视图（newView||shellPhase）或 selected 变化时把选中列滚入可视区（rect 判断，完整可见不动滚动条）；`revealedSel` 防重复滚动。
- 提醒定位升级：`onEditTask` 强制 `setCalendarMode('week')`（已在周视图则直接 render）+ `flashTask(id)` 登记高亮——`renderNow` 在 DOM 更新后给 `.week-column [data-task=id]` 挂 `locate-flash`（style.css 新增：品牌绿描边闪两下 2.4s，reduced-motion 静态描边），编辑器照常打开。

### 测试基线与待办

- pytest 全量 658 通过；node 9 份 45 条通过。`test_renderer_totals` 帧循环桩补 rAF/定时器队列（draw 后排空到稳定态）+ `getBoundingClientRect` 桩；oracle 对拍以 v1.4.0 发布包 renderer.js 为基线跑 11 种视图配置，逐字节一致（唯一有意差异 `.week-column` 的 `data-date`，对拍前归一化剥离）。
- 真窗口视觉验收（壳层→内容两帧观感、压缩列宽、下钻、定位高亮）待用户排期；安装包待用户指令。
- 环境修复（2026-12-07）：两个一键脚本报错的根因是根目录 `.venv` 为外来机器拷贝（pyvenv.cfg 指向不存在的 `C:\Users\rycyj\...`），四个 bat 都优先探测 `.venv` 故全被挡死；已把它改名为 `.venv-broken-bak`（652 MB，待确认后删除），四个 bat 全部落回全局 py/python 回退分支并验证（一键运行.bat 真启动成功；一键发版.bat 前置三步通过）。bat 文件本体未改动。

## v1.4.0（性能与稳定 + Apple 文案，首个正式 1.x 版本）

这一版在 `v1.3.0preview` 之上做两件事：性能稳定性打磨到底 + 界面文案全面按 Apple HIG 精简。版本号源 `nanqi/__init__.py` 的 `__version__ = "1.4.0"`；`一键发版.bat` 的 `RELEASE_VERSION` 已同步为 `1.4.0`；`一键运行.bat` 第 2 行注释（GBK）同步 v1.4.0。

### 渐进填充（renderer.js 245–270、698）

- 软件渲染专属：行/卡数超首屏预算时先画前几个整组，剩余按 rAF 分帧追加。`FILL_FIRST_ROWS=150, FILL_CHUNK_ROWS=90, BOARD_FIRST_CARDS=60`。GPU 渲染（`html.software` 为假）直接整块画。
- 首帧只提交「整组」，帧间隙不出现半个组；缓存清单与渐进清单共用同一签名，中途搜索/筛选/重渲染走同一数据源，不会闪变。完整性验收 `tests/verify_fill_completeness.py`（GPU 模式 oracle + 中途打断重渲染一致性，8 项全过）。
- 实测（800 条计划中位，软件渲染）：清单首帧 774→329ms、看板 951→127ms。

### 启动屏连续反馈（controller.py 164–172、main.py 350–365）

- 装配阶段边界各 `processEvents()` 一轮，启动屏进度条每秒左右扫一格（只泵事件、不改装配顺序、可重入无副作用）。
- `loadFinished` 后先 `splash.set_status("即将完成")` 再留 400ms 让首帧画好，避免淡出闪空白；8 秒兜底不变。

### 动画门控校准（本轮实测结论）

- 工具弹出面板等满帧（60fps）路径不再加门控；弹窗开合与视图切换（实测 124–960ms 阻塞帧）保留门控。探针 `tests/bench_anim_software.py`。
- 经验：滚动容器/背景层归因要看 RasterTask 不要被 ScrollLayer 误导；性能结论必须 reload 后复核级联。

### Apple 文案改造（index.html / renderer.js / reminder.html / widget.html / widget.js）

- 词表：新建计划→新建（kbd N 保留）、计划日历→日历、提醒中心→提醒、设置与备份→设置、开始专注→开始、发送测试提醒→测试提醒、本地 AI 助手→本地 AI、载入示例→示例（标题「示例」+按钮「载入」）；状态词统一「已完成」（含 view-count「N 待办 · M 已完成」、便签「已完成 N」、`暂无已完成计划`）。
- 选择器：提醒 `-1`→「无」；重复 `无/每天/每个工作日/每周`，结束标签「重复至」（含当天说明走 aria-label/title，未加 CSS）；编辑器提交「完成」、删除「删除」；附件「添加」；重要「标记为重要」。
- 省略号约定：打开另一界面/窗口的按钮加 `…`（新建日程…、导出备份…、导入备份…；title/aria 不带省略号）。
- aria 原则：功能而非外观；「开机自启」「恶劣天气提醒」的 aria 保留全称。工具面板 segmented 加 `aria-label="视图"`。
- renderer.js 配套：page-title 映射改 `日历/今天/提醒/已完成`；空状态「未找到匹配的计划」；toast「操作未完成，请重试」（renderer.js + widget.js 同步）；提醒 chip 改条件前缀，`-1` 只显示「不提醒」（避免「提醒 不提醒」）。reminder.html/widget.html 底部「打开计划日历」→「打开日历」。
- 后端同步一处用户可见文案：`llm.py:402` 「设置与备份」→「设置」。桌面时钟 clock_window.py 的原生文案（开始专注）属独立原生界面，不动。quickparse.js 的 `不提醒` 是用户输入解析词表，不是界面文案，不能改。
- 图标零新增：`ui-icons.js` 既有 22 个线形图标全部够用。

### 测试基线与待办

- pytest 全量 658 通过；node 测试 9 份 45 条通过（`test_renderer_totals` 三处计数断言随换词改「已完成」）。
- 真窗口视觉验收（文案观感、启动屏进度、渐进填充流畅度、暗色/玻璃主题下新文案对比度）待用户排期执行；`一键发版.bat` 打包由用户择时运行。

## v1.3.0preview（Apple 动效细节 + 模块联动 + 效率与防错）

这一版在 `v1.2.0preview` 之上按用户勾选的 12 项体验清单打磨。版本号源 `nanqi/__init__.py` 的 `__version__ = "1.3.0preview"`；`一键发版.bat` 的 `RELEASE_VERSION` 已同步为 `1.3.0preview`。

### 弹窗退场与焦点管理（renderer.js openDialog/closeDialog）

- `openDialog()` 用 WeakMap 记触发元素、移入焦点；`closeDialog(dialog)` 在软件渲染（`html.software`）或 `prefers-reduced-motion` 下直接 `dialog.close()`，否则挂 `.closing` 播 `nanqi-dialog-out`（160ms exit 曲线，translateY(14px)+scale(.97)——与进场同路径、退场更快），`animationend` + 180ms 兜底后真正 close，焦点归还触发元素。cancel 事件统一接 closeDialog。
- 除 import 对话框手动路径（保持瞬时 close，紧接着 openEditor，两个弹窗不叠动画）外，所有 `dialog.close()` 调用点都已换 closeDialog。

### 任务完成三段编排（celebrateComplete + playCompleteSound）

- 时序：0ms `.completing`（圆底填充 160ms）→ 160ms 打勾 + `.popping`（240ms 一次过冲，唯一允许过冲的动量类反馈）+ `playCompleteSound()` → 400ms `.strikethrough`（`text-decoration-color` 过渡；伪元素画线只盖单行所以弃用）→ 约 560ms 后才调 act()。act 提前发会被状态广播的整块行 DOM 重绘腰斩动画。
- previewTaskAction('complete') 的 followingCount>1（弹范围对话框）、reduced-motion、非任务行三种情况跳过编排直接 act；act 失败（含取消）render() 回渲染真值，防假勾挂屏。
- 音效：WebAudio 两音上行（740→1175Hz @+90ms 正弦），gate 在 `settings.sound`（与系统通知同一开关）；AudioContext 在勾选手势里 resume。

### toast 撤销化（toast/hideToast）

- `#toast` 容器 `pointer-events:none`、`#toast-action` `pointer-events:auto`；带动作的 toast 6.5s。删除流：先 `previewTaskAction(id,'delete')` 抓全量受影响计划副本 → act() → toast('已删除…',{撤销}) → 点击时按「当前状态里缺失的 id」恢复（单删与「删除后续项」scope 通吃）；恢复用 `saveTask({...t,id:''},1,null)` 新 id 重建（后端对旧 id 抛「计划已被删除」守卫，seriesId 保留重复分组语义）。

### 分段滑块（syncSegThumb）

- `.segmented` relative + `.seg-thumb` absolute，translate 到 active 段的 offsetLeft/offsetTop；首次定位 `transition:none` + `void offsetWidth` 强制回流，否则会「从左上角滑进来」。guard 写成 `seg.querySelector?`——test_renderer_totals 的最小 DOM stub 没有 querySelector。

### 模块联动

- **提醒窗定位**：reminder.js 行标题 `[data-locate]`（role=button + Enter/Space keydown）→ `api.editTask(id)` + `api.closeReminder()`（置顶提醒窗不收会挡住编辑器）；close-reminder 走 `system.py _handle_close_reminder` → `controller.close_reminder()`，ALLOWED_CALLS 已加 `"close-reminder"`（test_ipc_dispatch 双向断言覆盖）。
- **通知点击**：controller `_notify(task_id=…)` 逐条记 `_notify_task_id` → `Notifier.clicked` 信号（此前无人消费）→ `_on_notify_clicked` → edit_task，任务不存在则 show_main。
- **番茄 tasks 键**：`nanqi/pomodoro.py` 新增 `normalize_pomodoro_task_days`（日期→计划 id→当日计数，MAX_POMODORO_TASKS=500/天，坏数据宁严勿松）与 `log_task_session`；`ipc/pomodoro.py _handle_pomodoro_complete` 在 active.taskId 存在时记当日计数；`core/state.py` 的 normalize_pomodoro 直通 → 快照自动带出。renderer.js `row()` 输出 `.pomo-chip`（running 变体带呼吸点，prefers-reduced-motion 下 animation:none；课程块无徽章）。
- **统计下钻**：statsBody 的柱子/分类行改真 button（`data-stats-date`/`data-stats-cat`，glass-dialogs.css 里重置按钮外观 + 分类行 width:100%）；点击分支关统计弹窗 → setCalendarMode('list')（setView 内含 render，勿重复调）。

### 键盘效率键与空状态引导

- keydown 主处理器：无 `dialog[open]` 且焦点不在 INPUT/TEXTAREA/SELECT 时——N 新建；焦点在 `.task-info[role=button]` 时 J/K/↑↓ 行间移动（querySelectorAll 顺序）、D 勾选（closest('.task-row') 的 [data-toggle]）、E 编辑（click）。方向键焦点不在行上时交给默认滚动。
- 四象限/看板空格 `<p>空</p>` → `<button class="quadrant-empty" data-new-priority>`；点击 openEditor() 后重要格预填 `priority.checked=true`（editorDefaults 快照在 openEditor 内取，预填属于「用户改动」语义，正确）。

### 测试基线与待办

- pytest 全量 **658** 通过（较 v1.2 的 650 新增：计划级番茄 normalize/log 6 条 + IPC 白名单同步；黄金语料 tests/fixtures/validate_golden.json 随 pomodoro.tasks 重新生成 38 条并回放通过）；node 测试 9 份全部通过。
- 真窗口视觉验收（弹窗退场、完成编排 + 音效、分段滑块、番茄徽章、统计下钻、撤销 toast、效率键）待用户排期执行；`一键发版.bat` 打包由用户择时运行。

## v1.2.0preview（Apple 动效 + 统一新建入口 + 后台自动更新 + 内置 Qwen3-0.6B）

这一版在 `v1.1.0preview` 之上打磨交互细节并补自动化能力。版本号源 `nanqi/__init__.py` 的 `__version__ = "1.2.0preview"`；`一键发版.bat` 的 `RELEASE_VERSION` 已同步为 `1.2.0preview`。

### 动效系统（assets/web/ui-tokens.css + style.css）

- 令牌：`--ease-standard/--ease-emphasized/--ease-exit` 与 `--dur-fast 160ms / --dur-base 240ms / --dur-slow 320ms / --dur-sheet 400ms`。全部动效只用 transform/opacity；背景、边框类过渡 ≤ --dur-fast。glass 主题（glass-dialogs/glass-shell/glass-planner）的手写秒数已统一替换为令牌。
- 入场：`dialog[open]` 用 `nanqi-dialog-in`（400ms emphasized，translateY(16px)+scale(.97) 归位），**刻意不做 ::backdrop 渐隐**——软件渲染下 backdrop 动画等于每帧全屏重绘（v0.6.0 卡顿教训）；`.tools-popover/.extras-popover` 用 `nanqi-pop-in`（transform-origin top right）。
- 按钮「按下瞬时、松手回弹」：CSS 过渡取目标状态的 transition 值，`button:not(:disabled):active` 里写 `transition:… 0s` 让按下立即生效，松手回到基础规则才走 --dur-fast 平滑回位。
- reduced-motion 通配压平：`*{transition:none!important;animation-duration:.01ms!important;animation-iteration-count:1!important}`。

### 统一「新建日程」入口（index.html #import-dialog）

- 弹窗重排为标题「新建日程」+ 副标题 + 五张分类卡 `data-import= manual|schedule|ercourse|exam|text`，各自走原有导入链路；manual 分支 `dialog.close()` 后 `openEditor()`。顶栏按钮文案「新建日程」，浏览器悬浮按钮保持「一键添加」避免歧义。

### 工具三合一（tools 面板 + open-clock IPC）

- 顶栏 `.tools-wrap > #tools-button + #tools-panel`（role=menu、aria-haspopup/aria-expanded），文档级外点与 Esc 关闭并把焦点还给按钮；三项 tools-widget / tools-browser / tools-clock。
- open-clock 链路：`bridge.js api.openClock` → `ALLOWED_CALLS` → `ipc/system.py _handle_open_clock` → `_host_call("open_clock")` → `controller_windows.open_clock`。
- **bridge.py 白名单抽成模块级 `ALLOWED_CALLS = frozenset({...})`**（`__all__` 一并导出）；tests/test_ipc_dispatch.py 做双向同步断言（`_handle_*` 方法名集合 == ALLOWED_CALLS），以后加处理器忘登记直接红。

### 一课 / 待办口径（renderer.js）

- `isCourseBlock`（category==='course'）与 `isCourse`（course||exam）集中在 renderer.js:41-42；`frameCache` 汇总循环里 `if(course)continue`——待办计数、逾期标签、番茄候选、今日摘要用时（分钟求和）全部不含课程。

### 一课 / 二课后台自动更新（controller_autoupdate.py · AutoUpdateMixin）

- 接入：controller.py MRO 挂 `AutoUpdateMixin`，`_finish_startup` 末尾 `start_background_course_updates()`（首轮 90 秒 singleShot + 之后每 6 小时 QTimer，二者守卫幂等，异常只打 stderr 不影响启动）。
- 结构：专用隐藏 BrowserWindow（共享 browser_profile，不抢用户窗口）；教务课表/考试走启发式菜单导航（_BG_MENU_HREF_JS/_BG_MENU_CLICK_JS），二课走 erc headless 爬取（poll timer 无条件启动，回调可能不触发也要有入口）；每步 65 秒看门狗（step_safely + _bg_step_guard）；任何失败静默跳过，只有 created>0 才 `notifier.notify(..., silent=True)`。
- **报告键统一为 course/ercourse/exam**：_bg_import_html 原以 "schedule" 键写报告，而 _bg_finish 的标签表按 course/ercourse/exam 查，课表导入永远进不了托盘通知；现 `key = "course" if kind == "schedule" else kind`。tests/test_autoupdate.py 13 条覆盖解析建课、起始日期锚点学期、守卫、调度与 _bg_finish 两态。

### 导入后浏览器自动关窗（import flow）

- `_schedule_browser_autoclose`：**先关 import 模式再** `QTimer.singleShot(5200ms)` → `_auto_close_browser_window`（guard：`_import_busy` 或 course_btn 仍可见则不关）。顺序调换会出现「关窗瞬间又弹回导入态」的竞争，勿动。tests/test_import_autoclose.py 6 条。

### 内置 Qwen3-0.6B（models/ + build.py + llm.py）

- `models/Qwen3-0.6B-Q4_K_M.gguf`（396,705,472 字节，unsloth 仓库）进源码树；`build.py --add-data models` 打进 `assets/models`，**仅 onedir 文件夹版内置**；单文件版无此目录时按 `MODEL_URLS` 按需下载（modelscope → hf-mirror → huggingface，支持 mirrors 前缀参数）。
- `llm.py _resolve_model_file` 优先 `assets_dir()/models`，其次数据目录 ai/；`_stage_vc_runtime()` 把 PySide6 自带的 MSVCP140.dll 等拷进 llama.cpp 运行目录（llama-server 0xC0000005 崩溃根因）。tests/test_llm.py 现为 20 项（含内置模型解析与 VC 运行库 staging）。

### 测试基线与待办

- pytest 全量 **650** 通过（较 v1.1 的 624 新增：后台自动更新 13、IPC 白名单 3、导入自动关窗 6、内置模型 4 等）；`tests/js/{editor,habits,markdown,pomodoro,quickparse,task-actions}.test.cjs` 六份全部通过。
- 真窗口视觉验收（统一新建界面、工具面板、动效观感、自动关窗时序）待用户排期执行；`一键发版.bat` 打包由用户择时运行。

## v1.1.0preview（桌面时钟 + 启动动画恢复）

这一版在 `v1.0.0preview` 之上新增桌面时钟，并把此前一度丢失的启动动画工作恢复回源码树。版本号源仍是 `nanqi/__init__.py`；`一键发版.bat` 的 `RELEASE_VERSION` 与之同步为 `1.1.0preview`，`build.py` 动态读取 `__version__` 写入 EXE 版本资源。

### 桌面时钟

- 新文件：`nanqi/clock_model.py`（纯逻辑）、`nanqi/windows/clock_window.py`（原生 Qt 绘制窗口）、`tests/test_clock_model.py`。入口是托盘菜单「桌面时钟」→ `controller_windows.open_clock()`（ClockWindow 按需惰性构建，与 MailWindow 同法）。
- 【数据流】ClockWindow 直接持有 `Store`，`stateChanged`（JSON 字符串载荷）只当「有变化」的触发信号用，不解析载荷；每秒 tick 只重算专注分钟与跨天检查。待办口径 = 非课程、未完成、`date <= today`（与主界面四象限「紧急」一致）；专注分钟 = 完成个数×配置时长（近似）+ 进行中 work 会话的 `(now-startedAt)//60000`（精确）。
- 【专注按钮】经 `controller_windows._clock_pomodoro()` 复用 `bridge._handle_pomodoro_start("work")/complete/cancel`，校验与计数口径和主界面完全一致；`ValueError` 以文案返回，窗口底栏显示 4 秒。
- 【偏好】`settings.clock = {"theme": auto|day|night, "bounds"}`，归一化在 `clock_model.normalize_clock_prefs`（非法一律回退默认，绝不抛错——与 widget_model 同哲学）。`validate_state` 与 `initial_state` 都带 clock 键。保存位置走 moveEvent 400ms 防抖 + 退出前 `save_bounds_now()`（request_quit 与 _on_about_to_quit 两处都有）。
- 【导入纪律（重要）】`clock_model` 被 `core.state` 顶层引用，而 `core.numbers`/`pomodoro` 挂在 core 包下——顶层导入它们会在「先 import clock_model」时循环。参照 widget_model 先例：clock_model 顶层零依赖，需要的常量与判定在函数内惰性导入。改动时别把它挪回顶层。
- 黄金语料 `tests/fixtures/validate_golden.json` 因 settings 新增 clock 键重新生成（36 条），回放逐键通过。

### 启动动画（本次从会话记录恢复）

- 背景：2026-12-04 早间项目树被外部重构成根树（原 `nanqi_schedule-v1.0.0preview-source/` 嵌套目录被删除），splash 与时钟半成品一度丢失；本版把 splash 全链路与时钟半成品按会话记录逐条回放恢复进根树并全部验证。`main.py`/`webengine.py`/`paths.py`/`rthook_webengine.py`/`test_webengine.py`/`main_window.py` 均以恢复版为准。
- 【不做淡入】控制器装配会同步阻塞事件循环约 1.5 秒，淡入动画走不动只会停在半透明状态（实测），启动屏直接不透明显示最稳。
- 顺序：QApplication 建好后立即 `splash.show()` + `app.processEvents()`（先出第一帧再进入阻塞装配）；页面 `loadFinished` 后再缓冲 400ms（DOM 完 ≠ 首帧渲染完）才淡出；8 秒兜底强制 reveal。`start_hidden` 判定包含 splash 存在的情形。`should_show_splash()` 跳过 `--hidden` 与全部自检/诊断参数。
- 【缩放预览已移除】`main_window.py` 的 WM_WINDOWPOSCHANGING 旧帧预览机制**删掉**：盖在 WebEngine 渲染控件上的原生子 HWND 会让 Chromium 停止出帧，最大化/还原整屏变黑（实测必现）。缩放期间交给 Chromium 自己处理，页面底色已在 webview.py 设为应用背景色。
- 【渲染默认回到软件模式】`webengine.py` 默认 `software`；GPU 仅显式开启（`NANQI_WEBENGINE_GPU=1` 或 `webengine_mode.txt=gpu`），rthook 回退目标也是 software。黄金用例 `test_webengine.py` 与实现同步。

### 测试基线与待办

- pytest 全量 624 通过（时钟新增 33 条）；`tests/js/*.test.cjs` 与 `tests/test_*.cjs` 共 9 份通过。
- 真窗口视觉验收（时钟昼夜配色/拖动/位置记忆、启动屏淡出、缩放黑屏回归）待用户排期执行；发版打包（`一键发版.bat`）由用户择时运行。

## v1.0.0preview

这一版汇总 `v0.7.0` 发布后进入产品源码的全部更新。早期的写入优化、控制器拆分和玻璃界面改版均归入本版。后面的 `v0.7.0` 及更早章节是历史交接记录。

### 版本、基线与发布物

- 对照基线为本地 `dist/nanqi_schedule-v0.7.0-source.zip`。开发过程另有用于性能 A/B 比较的源码快照，两者的用途分别是核对发布内容和复现当时的计时。
- 版本源为 `nanqi/__init__.py` 中的 `__version__ = "1.0.0preview"`。`main.py --version`、状态快照中的 `appVersion` 和 `build.py` 的 Windows 版本资源使用同一字符串。版本资源的数值元组为 `(1, 0, 0, 0)`，文件版本和产品版本的文本保留 `1.0.0preview`。日程数据的结构版本为 `1`。
- `一键发版.bat` 在项目目录运行，先校验目标版本，再检查 Node.js 和 Python 依赖。Python 运行 `pytest tests -q`，JavaScript 覆盖 `tests/js/*.test.cjs` 与 `tests/test_*.cjs`。可选运行 `ui_smoke.py`、`ui_v2_smoke.py`、`ui_import_smoke.py`、`ui_erc_api_smoke.py`。任一步失败则结束流程。
- `packaging/prepare_release.py` 将 `build.py` 产物写到独立暂存目录，避免因旧程序占用 `dist` 下的 EXE 或 DLL 而覆盖失败。两种 EXE 构建和自查通过后，脚本压缩整个文件夹版，移动单文件 EXE，并按源码与资源范围生成源码 ZIP。SHA256 按最终文件字节计算。三个文件和校验清单齐备后才移动到发布目录。
- 首次输出使用 `dist/releases/v1.0.0preview`，同版本重复运行时按顺序使用 `v1.0.0preview-2` 等目录。发布目录包含 `nanqi_schedule-v1.0.0preview-windows-x64.zip`、`nanqi_schedule.exe`、`nanqi_schedule-v1.0.0preview-source.zip` 和 `SHA256SUMS.txt`。源码包收录源码、随附资源、文档、测试和启动脚本。工作环境、测试缓存、历史压缩包及分发产物不进入源码包。
- 构建入口和运行依赖见 `requirements.txt`、`requirements-lock.txt` 与 `build.py`。PyInstaller 构建保留 Qt WebEngine 的 QML、资源、语言包和运行时钩子。`build.py` 可直接生成文件夹版和单文件版，发布归档由 `一键发版.bat` 调用的发布助手整理。
- 当前本地发布目录中三个分发文件均匹配 `SHA256SUMS.txt`。文件夹 ZIP 和源码 ZIP 都含离线天气数据库。数据库原始大小 98,115,584 字节，在两个 ZIP 中各占约 78.4 MiB 的压缩数据。
- 当前本地预览版源码 ZIP 生成于这三份交接文档更新之前。准备最终上传文件时，使用同一次输出目录中的 ZIP、EXE 和校验清单，避免混用不同批次的哈希。

### 设置和离线天气地点

- `assets/web/index.html`、`renderer.js`、`glass-dialogs.css` 增加设置草稿状态。打开设置时重新读取快照，`settingsChanges()` 只提取变动项。主题、提醒声音、提醒窗口、开机启动、天气开关和坐标通过 `api.settings` 提交。关闭、Esc 与设置页的退出操作走同一套未应用确认。提交过程中禁止重复操作，失败后保留草稿与错误。
- 纬度和经度成对校验，采用 WGS84 十进制度。`weather.patch_settings()` 校验范围并保留六位小数，用新坐标替换旧地名。默认坐标是 `31.8402`、`117.2578`，对应合肥市蜀山区的中国科学技术大学中校区。`weather.normalize_settings()` 识别旧版默认位置 `31.84`、`117.26`，自定义坐标不走默认迁移。保存的手工地名用 `cityOverride` 标记，修改坐标后清除标记。
- `nanqi/ipc/settings.py` 在写入天气和其他设置前验证主题与天气参数。开机启动注册表更新失败时直接返回错误。对需要识别的坐标执行本地查询，随后把坐标与地名一起交给 `Store.change()`。快照提供 `defaultLatitude`、`defaultLongitude`、`defaultCity` 给「恢复默认」。持久化配置使用已选择的坐标和地名。
- `nanqi/geocoding.py` 以只读方式打开 `assets/weather/geodata.sqlite3`。SQLite R-tree 先按包围盒缩小候选，随后用经纬度定点整数计算点和多边形的关系。计算处理离岛、飞地、孔洞、共享边界和 ±180° 的两种输入。中国优先查区县，缺少区县时再查地市和省级区划。其他地区按随附地图覆盖范围返回地名。查不到时返回空地名，界面保留坐标并允许再次应用。启动读取旧设置时也可用随附数据更新未手工指定的地名。
- `packaging/generate_weather_geodata.py` 将中国区划、Terrae 全球 ADM2、澳大利亚细化地图和伦敦区划构建为 SQLite 索引。构建时使用 Shapely，程序运行时使用 Python 标准库。输入文件、优先级、地图来源和许可见 [离线天气地点数据](assets/weather/SOURCE.md)。分发物直接携带生成好的数据库。
- `AppController._today_weather()` 在启用天气且当天有未完成课程或考试时请求 Open-Meteo。线程结果按 `(日期, 纬度, 经度)` 及对应的 Future 读取。应用新坐标或天气开关后清除当前请求引用并重新判断；先前请求返回时只完成自己的 Future。预报失败按常规提醒处理。
- 天气回归覆盖默认坐标迁移、手工地名保留、区县边界、孔洞、重叠海岸区划、反子午线、数据库缺失、离线识别、校验失败、保存后重新读取、开机启动失败、坐标修改后的预报竞争和重试。定位用本地数据，测试将网络访问替换为桩或禁止访问。

### Web 界面、图标与交互布局

- `assets/web/ui-tokens.css` 管理共享配色、圆角、阴影与字号。`style.css` 保留基础布局和早期样式，之后按界面加载 `glass-shell.css`、`glass-planner.css`、`glass-dialogs.css`。独立提醒窗口另加载 `glass-reminder.css`，桌面便签使用 `widget.css`。基础字号变量为 26、20、16、15、13、12 px。侧栏紧凑版用独立比例计算，主导航和分类名称为 16.56 px，计数为 11.96 px。
- 浅色、深色、跟随系统和液态玻璃共用基础界面。玻璃视觉由半透明底色、高光、细边线和阴影绘制。液态玻璃额外调用 `glass-material.js`，通过 WebGL 在侧栏与弹窗绘制折射。纹理绘制将 CSS 像素统一换算为设备像素，修复高 DPI 下底部填充不足。
- `ui-icons.js` 提供共享线形 SVG。静态 HTML 通过 `data-icon` 注入，`renderer.js`、`task-actions.js`、`widget.js`、`reminder.js` 的动态节点使用同一套图标。原生 Qt 浏览器使用 SVG 转 QIcon，为导航、新标签和 16 个书签提供对应图标。
- 侧栏品牌区使用 `assets/web/assets/nanqi-logo.png`。主界面移除口号、重复副标题、版本行、部分角标和说明性文字，以短状态与必要错误代替。批量确认保留任务标题、日期、范围、预览清单、旧数据提示及所选数量。测试涵盖重复点击、保存失败后的提示和重试。
- 侧栏主导航和分类列表的行距缩小 15%，字号缩小 8%，对应样式倍率 `0.85` 和 `0.92`。分类标题区以单行排列「计划分类」「全部」「管理」，侧栏容器负责纵向滚动。分类名较长时省略，计数和色点各占独立位置，最多 20 个分类。`tests/ui_smoke.py` 在最小窗口检查 20 条分类、操作按钮同排和末项可滚动可点击。
- 主窗口最小尺寸为 1050×720。日历工具栏可以换行；周视图的重叠事件使用密集排列，横向滚动容器同步时间轴和星期表头，日面板日期保留单行。日期跳转弹层同时支持按钮、方向键、Esc 和外部点击，窗口变化时重新定位。确认日期后选中日期、侧栏月份和起始周同步更新。
- 计划编辑器、分类管理、统计、设置、习惯、番茄和导入弹窗共用外观。新增习惯的事件委托用 `hasAttribute` 判断空值属性。番茄的今日统计改为 `pomo-today`，`pomo-goal` 专用于目标输入。一键添加选项改为单行对齐图标与标题，导入错误和操作结果有单独区域。
- 桌面便签调整日期、置顶、偏好、完成折叠、快捷添加、任务分类和高优先级标识。日周控件、颜色、跟随今天和置顶状态使用 `aria-pressed`，偏好区使用 `aria-expanded`。任务列表重绘后保留滚动位置并恢复完成按钮焦点。提醒窗口整理名句、空状态、完成、稍后提醒与忽略。
- `nanqi/browser/view.py` 去除主页重复标题和书签卡片上的常驻网址，保留悬停地址。`nanqi/windows/mail_window.py` 将账号信息与刷新、撰写、网页登录操作分行排列。IMAP 和授权码操作条件保留在账号区。

### Windows 主窗口与 WebEngine 启动

- `app.setApplicationVersion` 使用源码版本。`nanqi/window_branding.py` 在 Windows 11 使用 DWM 设置主窗口浅色边框、标题背景和文字。用透明小图标实现标题左侧只显示「南七日程」，大图标仍供任务栏使用。保持原生最小化、最大化、还原和关闭，关闭主窗口仍进入托盘。
- `nanqi/windows/main_window.py` 在 `WM_WINDOWPOSCHANGING` 计算实际尺寸变化。连续调整时抓取 WebEngine 上一帧，由独立原生 QLabel 作为预览。预览不接收鼠标事件。尺寸稳定 120 毫秒后隐藏预览并释放图像。WebEngine 在预览下继续按新尺寸重绘。这项处理针对窗口交换链暴露的黑块。液态玻璃高 DPI 底图修复发生在 WebGL 纹理绘制路径。
- `nanqi/webengine.py` 按显式软件设置、显式硬件设置（包括旧环境变量）、已有 `webengine_mode.txt`、默认 GPU 的顺序选模式。GPU 模式关闭 DirectComposition。`effective_render_mode()` 识别外部 Chromium 参数禁用 GPU 或 GPU 合成的情况，`WebPageView` 在文档创建时注入实际模式供布局缓存使用。源码和 PyInstaller 运行时钩子的选项和数据目录查找保持一致。
- `main.py` 在 Windows 启动 Qt WebEngine 前用命名管道尝试唤起旧实例，首次启动仍在 QApplication 建好后获取单实例监听来处理启动竞争。`--version`、`--doctor`、`--reset-webengine` 和自检按各自入口执行。
- 默认 GPU 下，主页面 10 秒未成功加载或渲染进程异常退出时，启动看门狗先写 `software`，再释放单实例监听并重启。显式选择模式、回退记录写入失败、已触发切换或正在退出时结束回退流程。单文件版重启设置 `PYINSTALLER_RESET_ENVIRONMENT=1`，只移除子进程环境里指向旧解包目录的进程、资源和语言包路径。`--disable-pinch` 在源码和钩子两个模式下继续生效。

### 存储、序列化、导入与提醒

- `nanqi/state_copy.py` 用结构化复制替代写入时的全量深拷贝。复制外层状态、任务列表、各任务字典，以及标签、附件、提醒分阶段状态等可变子结构。习惯、番茄、设置、分类和历史等较小的 JSON 结构递归复制。新增可变任务字段时应和 `_copy_task()` 一起覆盖。
- `Store.change()` 在独立副本上修改，校验、写入成功后才更新内存并发送状态。`Store.persist()` 写 `plans.json.tmp`，将当前主文件的内容保留在 `plans.json.bak`，最后原子替换主文件。备份优先硬链接，失败时复制。Windows 写入使用 LF，序列化保持 UTF-8、键顺序和 Electron 格式，旧 CRLF 备份仍可读。
- `core/tasks.py` 优先检查已规范的键序、必填键、字段类型、日期及可选分组字段。`core/state.py` 只构建一次分类集合，验证任务时直接复用这一判定。需要补齐、规范化或拒绝的数据继续走完整路径。只将包含系列字段的任务送入全局系列检查。日期纯函数有 4,096 项缓存，数字有限性判断复用常量。
- `nanqi/jsjson.py` 使用原生 JSON 字符串转义，并按缩进、层级、记录 ID 复用字典片段。每线程的 LRU 上限为 12,000，覆盖最大计划量及常用历史记录。缓存命中要求键序、值类型及值内容一致。嵌套可变值的快照独立复制。对照测试包含重排键、嵌套修改、冷缓存、乱序替换、10,000 项连续保存及线程隔离。
- `core/recurrence.py` 使用日历日期做重复展开，开始日期只解析一次，保留工作日与每周计算。`import_service.py` 每批课程导入只建立一次已有计划键集合，随后随新增事项更新；继续按来源替换导入任务并保留手动任务。没有待导入课程时不重复扫描计划。旧课程修复对独立副本运行，从磁盘复制原始文件作为修复前备份，落盘失败时保留已加载状态。
- `course_reminder.py` 解析一次时间并在上午下课、下午首课和具体提醒阶段复用。`reminder_service.py` 在同轮处理多个稍后提醒时复用按任务归组的待消费阶段，按原始日程键判断已发送的阶段。同日课程排序和换教室逻辑保留。多课程同时到期和重复提醒消费有专项用例。

### 前后台状态与日历响应

- `ipc/tasks.py` 新增 `begin-task-action`。对普通计划完成和恢复，后端直接保存并返回状态；有后续项或删除时返回预览。`task_series.py` 将单项校验和令牌生成单独复用。批量范围持有系列令牌，单项删除持有单项令牌；保存时校验最新任务。重复点击由前端门控，失败返回可重试状态。
- 习惯与番茄的七个写入入口复用 `Store.change()` 返回快照。`Store.stateChanged` 使用 `Signal(object)` 传递已经生成的 JSON，免去 Python 与 QString 的往返转换。没有监听者时跳过无用的序列化。`_broadcast_snapshot` 只在同步广播期间暴露，随后通过 `finally` 恢复。
- `bridge.js` 和 `ipc/bridge.py` 提供可协商的紧凑通信。请求 nonce 匹配广播的状态序号，支持广播先到和回调先到。只有提交结果与当前广播快照是同一对象时才复用广播。各请求、监听者和业务回调分别持有自己的可修改对象。旧 `invoke` 和 `stateChanged` 协议仍可使用。800 项计划的保存广播及回调 JSON 合计由 426,488 字节降至 213,264 字节，计数不包含 Qt 的封装。
- `renderer.js` 为一帧复用今天、当前范围、分类索引、筛选结果、按日索引与摘要。计数、提醒、预计用时、周进度和日面板消费同一帧数据。内容无变化时跳过 DOM 写入。日历以日期格、星期列、日程日期组、看板列、清单分组和四象限格为更新单位。结构键变化才整区重建，拖放时延后可能替换任务节点的重绘。
- `board-layout.js` 仅在实际 GPU 模式下缓存测量过的 CSS 尺寸。看板针对可验证的简单卡片，清单针对日历、今天、已完成的直接任务行。应用占位后比较任务和滚动容器几何，任何失配退回常规布局。保留 DOM、滚动位置、焦点和拖放。主题、窗口、字体或内容变化使缓存失效。视图切换及分组替换清理旧节点，动画结束、取消后复核临时受影响的滚动容器尺寸。冷缓存测量分片执行。

### 控制器拆分

`AppController` 继续持有 QObject、Store、窗口对象、托盘、提醒定时器、天气请求和生命周期。以下 mixin 由控制器调用，初始化仍集中在 `AppController.__init__`。

| 模块 | 职责 |
| --- | --- |
| `nanqi/controller_import.py` | 导入窗口入口、教务与二课网页抓取、二课接口和页面兜底、考试、纯文本、ICS 与课程整体平移 |
| `nanqi/controller_windows.py` | 桌面便签显示、位置、置顶和拖动，内置浏览器配置与登录数据清理，邮箱窗口 |
| `nanqi/controller_data.py` | 导入导出备份、打开数据目录、附件选择和打开 |
| `nanqi/controller_shutdown.py` | 退出、保存窗口状态、关闭服务、退出看门狗 |

继承列表将 QObject 放在首位，保持原来的调用入口。退出先保存必要状态再隐藏窗口；沿用旧版 WebEngine 退出处理，避免在退出路径同步销毁窗口导致挂起。`erc_api_allowed` 和 `WIDGET_FALLBACK_ERROR` 仍可经原控制器模块访问。

### 性能记录与未采用的实验

- `tests/bench.py` 修正了填充数据阶段从未执行以及 JavaScript 取模表达式的问题。早期以空数据运行的计时不能代表 800 项任务。`bench_core.py`、`bench_store.py` 分别测数据层计算和真实落盘，`profile_render.py` 分析界面脚本与绘制，`bench_interactions.py` 负责实际 Qt 交互测量，`compare_interactions.py` 比较同条件结果。
- 写入链路的早期分环节基准记录 JSON 序列化由约 14.2 毫秒降至 2.4 至 3.9 毫秒，数据校验由约 16.5 降至 2.0 毫秒，`Store.change()` 由约 68.2 降至 23.7 毫秒。序列化初次写入未预热缓存时仍有建立缓存的开销。这些是开发时分项结果，完整按钮数据见 [性能验证记录](docs/performance-2026-11-30.md)。
- 在 800 项合成计划、1400×900 CSS 像素、DPR 1.5 下，实际窗口的 28 类操作中有 17 类的中位耗时达到两倍。四周 6.02 倍、周 2.05 倍、日程 3.38 倍、看板 2.32 倍、四象限 4.97 倍、清单 2.21 倍。另有 11 类未达到两倍，包括今天、已完成、日期前后翻页、迷你月历上月与下月、搜索展开收起、分类筛选、选择日期、完成或恢复、保存计划。
- 测量比较的是同台电脑重复切换的中位数，清单单次样本为 263 至 447 毫秒。双绘制帧计时包含刷新等待。保存与完成使用业务调用入口，表单交互另有功能实测。主机窗口创建、附件与备份对话框、真实邮件、联网导入、模型下载及推理不在该次计时中。动画取消复核、独立回调副本和新增习惯入口的收尾改动另有功能验证，完整性能套件未为这些改动重跑。
- 早期软件渲染对照中，切换视图从约 344 毫秒降到 326 毫秒。跨时段测量曾出现空闲双帧等待从 33 毫秒升至 349 毫秒的情况。缩短列表到 40 行后仍测得约 589 毫秒，说明短列表也有绘制成本。逐行开启 `content-visibility:auto` 的软件渲染样本曾达到约 5,994 毫秒。另有缩小阴影、隔离渲染、换布局、缓存背景和关闭入场动画的实验，未形成可复现的整体收益。
- GPU 下直接跳过屏幕外布局曾缩短看板和清单切换耗时，但看板滚动高度从 73,383 改为 79,843 CSS 像素。交付实现改为先实测尺寸再验证占位，保留全部任务 DOM。完整虚拟化及全按钮提速工作在 2026-11-30 收尾后暂停。临时动画开关实验中断，未形成可纳入统计的结果。当时的对照样本文件名为 `before-normalized-suite.json` 和 `after-compact-layout-suite.json`，原位置为 `.workbuddy/performance/`。开发基线 `before.zip` 仅包含所选源码目录。上述原始样本和快照不在当前源码包中。

### 验证、运行和复现

| 验证范围 | 已记录结果 |
| --- | --- |
| 源码单元及模型 | Python 586 项通过，JavaScript 45 项通过。早期拆分前后曾各有 516 项 Python、39 项 Node 测试通过的记录 |
| 写入及渲染专项 | 131 项专项 Python 通过。Node 校验快照顺序、动作防重、布局缓存、动画取消及过期回调。36 条校验黄金语料核对键序与错误。另有 11 组前端固定对照及 72 组合成数据审查 |
| 真实 Qt 通信 | 双窗口同步、50 次并发保存、单份状态信号、监听者数据隔离、旧协议兼容、失败回滚与重试 |
| 看板和清单 | 1400×900 与 1050×720 下检查清单的日历、今天、已完成三页，共 6 组，并覆盖长文本、动画、焦点与滚动。同容器替换、软件渲染回退、看板跨列拖放及落盘均有专项 |
| 真实窗口 | 主窗口与通道冒烟 18/18，表单与按钮 7/7。实测六种日历视图、三种主题、桌面便签、独立提醒、内置浏览器和邮箱 |
| 窗口缩放与玻璃 | Windows 11、150% 显示缩放下，硬件及软件渲染的三主题窗口缩放共采样 180 帧，未出现大片黑块。三主题弹窗另有 15 次像素检查 |
| 打包自查 | `build/verification/onedir` 与 `build/verification/onefile` 均有对应版本的 `--doctor` 和 `--selftest-ui` 报告。两种形态 `--selfcheck` 通过，界面自检各 10/10 |
| 发布资产 | 本地清单与三个发布文件的 SHA256 一致。单文件 EXE 的 Windows 文件版本和产品版本均为 `1.0.0preview` |

从现有托盘实例切换到源码时，先退出旧实例，再运行 `一键运行.bat` 或 `.venv/Scripts/python.exe main.py`。需要指定软件渲染时，在启动前设置 `NANQI_WEBENGINE_SOFTWARE=1`。GUI 复现和性能采样使用独立数据目录。`tests/ui_render_stability.py` 的设置页关闭按钮应按当前页面的 `#settings-close` 查找，发布前的临时像素检查使用了这个选择器。

```powershell
.venv/Scripts/python.exe -m pytest tests -q
node --test tests/js/*.test.cjs tests/test_*.cjs
.venv/Scripts/python.exe tests/ui_smoke.py
.venv/Scripts/python.exe tests/ui_v2_smoke.py
.venv/Scripts/python.exe tests/ui_compact_roundtrip.py
.venv/Scripts/python.exe tests/ui_board_layout.py --mixed
.venv/Scripts/python.exe tests/ui_list_layout.py --mixed --animations
.venv/Scripts/python.exe tests/bench_interactions.py --suite --repeats 3 --output .work_v2/recheck.json
```

项目目录的 Git 可能向上定位到 `D:\.git`，差异核对和暂存操作应保留项目路径范围。当前版本说明见 [发布说明](RELEASE_NOTES.md)，项目使用方式见 [README](README.md)。

## v0.7.0 增量（2026-11-28 · .bak 自动恢复 + 打包减重 50 MB）

- **损坏自动恢复（store.py）**：`_load` 失败时先走 `_load_from_backup`（plans.json.bak，写前复制的上一次落盘）——成功则留两份 plans-recovery-*.json（损坏原件 + bak 副本，因 persist 会把 bak 覆盖成损坏字节）、persist 重写主文件、migrationNote 告知；重写失败转只读保护并提示导出；bak 也坏保持原只读流程。恢复语义 = 最多丢最后一次写入。测试在 test_v2_regressions.py 两条。
- **语言包裁剪（build.py）**：`trim_qt_translations(onefile)` 在 PyInstaller 之后、复查之前执行，只删盘上文件——Chromium 语言包留 zh-CN.pak/en-US.pak、.qm 留 *_zh_CN.qm，实测 208 个文件 51.7 MB；**只作用于文件夹版**（单文件归档一步成型无法重打包）。verify_webengine_bundle 新增 zh-CN/en-US pak 在包内的断言。qml 目录不可裁剪：Qt6 的 QWebEngineView 内部基于 QtQuick 场景图。
- **盘点证据（勿重复调查）**：Python 导入链 0.40 s（QtCore 0.19/WebEngine 0.05/业务 0.15，惰性导入无收益）；落盘 tmp→bak→原子改名；天气/LLM 线程化；点击路径 47.7 ms@800 项；controller 无「检查更新」功能（docstring 已清理）。
- **打包排障**：dist/nanqi_schedule.exe 被运行中的实例锁死时，PyInstaller 在 os.remove 旧 exe 处 PermissionError——用 `NANQI_DIST_DIR=dist_staged build.py --onefile` 打到暂存目录，再「改名让位」（mv 运行中 exe 允许，删除/覆盖不允许）后移入。`build.py ... | tail` 会掩盖退出码，判断成败要看 BUILD_EXIT 或完整输出。窗口版 exe 无控制台，自检报告在数据目录 doctor-report.txt；直接调 exe 别经 `py` 启动器。
- 版本号 0.7.0：源头 `nanqi/__init__.py`，随动 `build/version_info.txt`、README、RELEASE_NOTES。

## v0.6.3 增量（2026-11-28 · 滴答式界面焕新 + 日程视图 + 定时渲染收紧）

- **新增「日程」视图**：renderer.js 新增 renderAgenda/agendaItem——14 天窗口（inRange 的 agenda 分支）内全部事项含课表按天分组、组内按时间排序；MODES 白名单、date-range、calendar-tip、#previous/#next 步长（±14）四处分支同步；segmented 新增按钮由既有 data-mode 委托自动生效。
- **周视图时间段**：event() 按 className==='week-event' 显示「开始 – 结束」（时长推算、钳 24 点前）；月格保持开始时间。
- **滴答式样式（全部走变量，三主题自动适配）**：分段控件内嵌式白块；事件块去左边框改品类色描环（浅色 base / 深色 color-mix 填充 / 玻璃描环+白高光三条规则）；task-check 圆角方形 + row() 注入 --cat-c 品类描边；due-date/overdue-date 徽章片；input.toggle iOS 开关——只作用于明确挂 .toggle 的 7 个复选框（设置页 4 个、显示已办、pomo-auto、priority），规则放文件末尾以同特异性覆盖 .setting-line input 尺寸，习惯重复日复选框不动；摘要卡 icon-* 着色。
- **性能**：60s 定时渲染收紧——仅 week 模式逐分钟 render（现在线），其余视图跨天（lastTickDate）才刷；.view-enter 移除常驻 will-change 合成层。
- **harness 新坑**：harness.html 是 index.html 的独立静态副本（只多一行 mock.js），改 index.html 后必须用 sed 重新生成，否则 DOM 旧、脚本新，出现「renderer 新代码跑了但界面没变」的假象；rAF 延迟渲染下同步读 DOM 拿到旧内容，断言前必须直调 renderNow()。
- 版本号 0.6.3：源头 `nanqi/__init__.py`，随动 `build/version_info.txt`、README、RELEASE_NOTES。

## v0.6.2 增量（2026-11-28 · 捏合缩放锁补全 + 点击路径提速 + 交互反馈）

- **捏合缩放为什么 v0.6.1 锁不住**：触控板双指捏合在 QtWebEngine 里是 QNativeGestureEvent（Qt 原生手势）直接映射到 Chromium 合成器缩放，**页面 JS 收不到任何 wheel 事件**——renderer.js 的 Ctrl+wheel preventDefault 对它无效（Qt 论坛 154348 同款问题，页面级拦截方案被证实不可行）。修复两层：`webengine.py` SAFE_FLAGS/_MINIMAL_FLAGS 加 `--disable-pinch`（合成器捏合禁用，软件/GPU 两模式都生效）；`webview.py` 对 focusProxy()（渲染子控件，loadFinished 后才存在）装事件过滤器吞掉 ZoomNativeGesture/SmartZoomNativeGesture。**枚举坑**：PySide6 6.12 是 Qt6 命名（ZoomNativeGesture/SmartZoomNativeGesture），Qt5 的 ZoomBegin/ZoomUpdate/ZoomEnd 已不存在；Begin/End 手势相位不能吞（Pan 序列共用，吞了可能伤滚动）。加上既有的页面拦截、viewport meta、setZoomFactor 复位共五层。
- **点击卡顿定位（基准脚本，临时数据目录；脚本已随 `.work_v2/` 清理一并删除，需要时按此思路重写）**：Store.change() 单击全流程 60 项 ≈15ms / 300 项 ≈31ms / 800 项 ≈62ms——大头是 jsjson 落盘与全量校验，课程导入后几百任务是常态，Python 侧每击 20-40ms 是真实开销。两项修复：① js_string 加正则快判（`[\x00-\x1f"\]` 不匹配直接包引号），输出逐字一致（test_jsjson 全过），800 项落盘 28.7→12.1ms，change() 全流程 61.6→47.7ms；② **入场动画门控**——.view-enter 150ms 淡入挂在每次渲染重建的容器上，勾选/保存/广播的数据更新也整窗重放（软件渲染=每帧整窗重绘，「每点一下闪一下」主因）。renderer.js 记录 lastViewKey（view+'|'+mode），同视图数据更新给 html 挂 `no-enter` 类，style.css 用 `html.no-enter .view-enter,html.no-enter #day-panel .day-panel-inner{animation:none}` 关掉；换视图/模式照常播过渡。类切换与渲染同任务同步完成，绘制取最终状态，必然生效。
- **交互反馈**：`button{transition:...transform 0s}` + `button:not(:disabled):active{transform:translateY(1px)}`（按压即时下沉）；`.event.dragging,.board-card.dragging{opacity:.45}`（dragstart 加类、clearDrag 一并清）；`.event:active,.board-card:active{cursor:grabbing}`。拖拽链路排查结论：dropCell/dragZone/deferredRender 的既有实现无实质 bug，仅补视觉反馈。
- **rthook 兜底清单修正**：packaging/rthook_webengine.py 的 _shared_flags() 里残留 `--disable-software-rasterizer`（v0.6.1 只改了 webengine.py 主清单，兜底路径一旦生效玻璃主题 WebGL2 永远降级）——已删；兜底清单与主清单同步加 --disable-pinch。**教训：两份开关清单的「同步」不能只改一份。**
- **harness 验收（browser-use，结构断言）**：动画门控序列正确（数据渲染 no-enter=true → setView 后 false → 再 render true → 回 calendar false）；dragging 类随 dragstart/dragend 加卸；button 按压规则存在；four 模式强制 .shell 高度后网格零溢出；控制台零报错。**新坑：harness 浏览器 prefers-reduced-motion=true，动画 computed 恒为 none——动画只能验类门控，视觉过渡留给真窗口冒烟。**
- 版本号 0.6.2：源头 `nanqi/__init__.py`，随动 `build/version_info.txt`、README、RELEASE_NOTES。

## v0.6.1 增量（2026-11-28 · 液态玻璃 WebGL 重做 + 缩放锁定 + 单屏布局 + 性能）

- **液态玻璃重做（参考第三方 webgl-apple-liquid-glass-main，与 ui-design-skill 内置 v2.6.0 快照同源）**：新文件 `assets/web/vendor/liquid-glass.v2.iife.js`（esbuild IIFE，85.5kb，带 MIT banner，全局 `NanqiGlass`；**file:// 下 ESM 会被 CORS 拦**，必须 IIFE）+ `assets/web/glass-material.js`（挂载器）。架构：Canvas2D 静态底图（复刻 body 极光渐变、视口坐标系按画布偏移平移；弹窗叠 dim rgba(51,64,79,.26)）→ `LiquidGlassWebGLV2` compositeMode:'overlay' 一次性渲染折射/色散/rim → `.glass-canvas` absolute inset:-39px（BLEED=ceil(min(96,24+84×.17))）+ z-index:-1 + 宿主 isolation:isolate。**静止零 RAF 零 GPU**。挂载条件：`data-theme=glass` 且 `webgl2OK()`；失配即卸载，CSS 半透明底兜底。材质只认 v2.6.0 真实参数（`makeMaterialV2({tint:.4})`——**没有 tintTone 参数**，传了直接 throw）；减少透明度换 REDUCED_TRANSPARENCY_MATERIAL_V2。
- **webengine.py SAFE_FLAGS**：移除 `--disable-software-rasterizer`（它把 SwiftShader 一起禁了，默认模式下 WebGL2 根本不存在，玻璃永远挂不上）；`--disable-gpu`/`--disable-gpu-compositing` 保持，合成路径不变。
- **弹窗玻璃几何**：dialog.glass-gl 变 flex 容器（padding:0、overflow:hidden），内容收进 JS 包的 `.dialog-scroll`（flex:1 + overflow:auto + padding:20px）滚动，画布才能钉满整窗；::backdrop 色值与画布内 dim 同为 .26 透明度，接缝一致。**坑**：弹窗 open 瞬间可能拿不到尺寸/隐藏页 rAF 永不触发——mount 对弹窗做一次 160ms 有界重试，ResizeObserver 与 open 观察者全部 rAF+120ms setTimeout 双保险（renderer.js render() 同款教训）。
- **缩放锁定（四层）**：renderer.js 顶部 wheel（ctrlKey → preventDefault，passive:false）+ keydown（Ctrl/Meta + =/+/-/_/0）；style.css `html{touch-action:pan-x pan-y}`（触屏捏合靠祖先链交集阻断）；index.html viewport meta maximum-scale=1；webview.py `loadFinished → setZoomFactor(1.0)`（QtWebEngine 捏合不走页面 JS，只能事后复位）。
- **单屏布局**：.workspace 由整页滚动改 flex 纵向（页头/摘要/底栏 shrink:0 固定，`.calendar-content`=`#calendar` 同一元素、flex:1 内部滚动）；四周网格 `#calendar[data-mode=four]` 关滚动 + `.view-enter{height:100%}`（**min-height 不行**——flex 容器高度 auto 时 1fr 行不压缩，网格会撑出 822px 被裁掉，必须钉死 100% 才得到确定的行高）+ weekday-row flex-shrink:0；周/看板/四象限/清单全改内部滚动容器；1350/1150 媒体查询只紧凑化不堆叠（堆叠必溢出），删 900px 死断点（<最小窗宽 1050）。renderer.js renderNow 把 `view/mode` 写到 `#calendar` 的 data 属性供 CSS 选择。
- **性能**：backdrop-filter 全项目清零（style.css 玻璃块两处 + task-actions.css ::backdrop 一处——软件渲染下 = 每次重绘一次全屏模糊，v0.6.0 卡顿主因）；去玻璃 body background-attachment:fixed。
- **harness 验收记录（browser-use，viewport 0×0 截图不可用，全部为结构断言）**：侧栏玻璃挂载（glass-gl + canvas 255×978 + 宿主底色透明）、dark↔glass 往返干净卸载/重挂、设置与编辑器弹窗画布尺寸 = (clientW+78)×(clientH+78) 精确吻合、.dialog-scroll 20px 内边距、五视图 workspace 全部不溢出（four 精确 604/604）、缩放锁定三事件断言（ctrl+wheel prevented、ctrl+'+' prevented、普通 wheel 不拦）、控制台零报错。**零尺寸视口的 artifact**：dialog max-width:calc(100vw-32px) 被钳到 0，弹窗验收须 inline max-width 兜底；RO+rAF 重绘在隐藏页不触发，真实窗口可见态才可测。
- 版本号 0.6.1：源头 `nanqi/__init__.py`，随动 `build/version_info.txt`、README、RELEASE_NOTES。

## v0.6.0 增量（2026-11-28 · AI 下载修复 + 液态玻璃主题 + 界面焕新 + 拖拽/缩放稳定性）

- **llama.cpp 下载修复**：`nanqi/llm.py` 的 RUNTIME_API 从 `/releases/latest` 改为 `/releases?per_page=30`——v1.x 语义化发布只带源码，latest 指向它导致永远找不到 Windows CPU zip。新增纯函数 `select_runtime_asset(releases)`（新→旧找第一个带 `bin-win-cpu-x64.zip` 且有 browser_download_url 的资产，非法输入返回 None），`_download_runtime` 消费之；tests/test_llm.py 补 5 条。**教训**：上游发版策略变化（latest 不再是可安装构建）会让「查 latest」悄悄失效，选资产要遍历列表并对输入防御。
- **第四主题 glass**：`nanqi/core/state.py` THEMES += "glass"（validate_state 报错口径不变：非法值 raise，缺失回 system）；renderer.js applyTheme 加 glass 分支写 `data-theme=glass`（color-scheme:light 由 CSS 承担）；style.css 末尾 `:root[data-theme=glass]` 全变量块 + body 固定极光渐变（background-attachment:fixed）+ 侧栏/弹窗 backdrop-filter 真毛玻璃 + 卡片高光描边；浅色/深色块一字未动。**边界**：弹窗 blur 只在玻璃主题引入，浅色/深色维持第 250 行「不再用 backdrop-filter」的历史结论（GPU 合成迟滞重绘；玻璃的 blur 依赖 v0.3.0 起的软件渲染默认）。
- **界面焕新（CSS only）**：style.css 末尾 v0.6.0 块——.list-view 卡片化（与右栏 day-panel-inner/week-focus 卡片语言统一）、任务行药丸悬停（**特异性陷阱**：.list-view .task-row 的 padding 简写会压掉单类选择器的 padding-inline，必须用同特异性分组选择器 `.task-row,.list-view .task-row,...` 一并声明，否则负 margin 会让行错位）、::-webkit-scrollbar 圆角细滚动条、nav-item/count 圆角统一。index.html 设置下拉加「液态玻璃」选项。
- **拖拽/缩放**：webview.py 非透明视图 page.setBackgroundColor("#f5f5f7")——软件渲染下缩放未及重绘区域不再闪白（便签透明路径不变）；renderer.js dragover 高亮改 dragZone 缓存（同格零 DOM 操作，preventDefault/dropEffect 仍每次必发，否则 drop 不触发；clearDrag 一并清 dragZone）。
- **harness 同步**：index.html 重生成 harness.html（bridge.js 后插 mock.js），style.css/renderer.js 已拷贝；mock.js theme 白名单加 glass。

## v0.5.0 增量（2026-11-28 · 番茄专注 + 标签筛选 + 统计增强，参考 our-task/tick-list）

- **番茄专注**：新模块 `nanqi/pomodoro.py`（clean_pomodoro_config 支持部分更新合并；days 逐日计数、日期键与计数严格校验、上限 3650 天；active 会话 kind ∈ work/short/long，startedAt 必须是毫秒时间戳）。IPC：`nanqi/ipc/pomodoro.py` 四个处理器 pomodoro-config/start/cancel/complete（start 校验关联计划存在、已有会话时拒绝；complete 给 work 会话按**完成那天** +1），bridge.py 白名单同步；全部返回完整快照。**状态键为顶层 `pomodoro`（config/days/active），validate_state/initial_state 同步补键**——与 habits/theme 一样，漏掉会被重建流程丢弃。
- **计时在前端**：`assets/web/pomodoro-model.js`（UMD，node 可测）——sessionMs（每类会话读配置对应键、非法回默认）、remainingMs（锚定 startedAt，不倒计时递减，刷新/重启/休眠唤醒都不丢会话）、formatClock（向上取整、负数钳 00:00）、nextKind（每 longRestInterval 个专注进长休，非法配置按 4）。renderer.js 侧：`pomoEnsureTick` 只在有活动会话时开 1 秒 interval，空闲零开销；到点自动 finishPomo（工作会话 toast + 按 autoStart 链式开下一轮）；对话框含目标选择（今天及之前的未完成计划，前 50 条）、设置表单（pomodoro-config 部分更新）。
- **标签点击筛选**：`row()` 的 #标签 chips 变 `<button data-tag>`；点击委托里 `dataset.tag` 分支**必须排在 dataset.task 之前**（chip 在 .task-info 里，closest 命中 chip 自己，顺序错了会先开编辑器）。侧栏 topTags()（排除课表块，按用量 top 8）+ renderSidebarTags()。filtered() 增加 `(!tagFilter||(t.tags||[]).includes(tagFilter))` 条件——frameCache 每帧重建，无需额外失效。
- **统计增强**：statsBody 新增第二行卡片（本周/上周/本月完成，doneIn() 按 updatedAt 落日区间过滤，与近 7 天同口径）、番茄行（今日/目标/累计）、习惯最长连续（HABITS().bestStreak，从最早记录逐日扫到今天，起点夹 3650 天地平线）。
- **性能**：搜索输入 150ms 防抖（clear-search 一并清 timer）。
- harness/mock 已同步：mock.js 带默认番茄配置与前两天记录、四个 pomodoro 假实现、今天计划带两个标签；harness.html 重生成，pomodoro-model.js 进 script 链。
- 版本号 0.5.0：源头 `nanqi/__init__.py`，随动 `build/version_info.txt`、README、RELEASE_NOTES。

## v0.4.0 增量（2026-11-28 · 习惯打卡 + 数据统计 + 看板视图 + 深色模式）

- **习惯打卡**：新模块 `nanqi/habits.py`（clean_habit/normalize_habits：名称 1–40 字、weekdays 1–7 非空去重、records 只存 True 的日期键、上限 20 个习惯 / 3650 条记录；校验宁严勿松，坏数据直接抛错不静默修）。IPC：`nanqi/ipc/habits.py` 三个处理器 habit-save/habit-remove/habit-check（打卡不能打未来日期），bridge.py 白名单同步；**返回值均为完整 snapshot**（与 saveCategory 等变更类处理器约定一致，前端 `state=await api.x(); render()`）。状态键新增 `habits`，`validate_state`/`initial_state` 同步补键（settings 新增 `theme`，同理必须两处都加，否则重建 settings 时被丢弃）。
- **习惯数学在前端**：`assets/web/habit-model.js`（UMD，node 可测）——`isDue`（周几循环）、`streak`（连续天数：跳过非打卡日不断链；今天未打卡先退到昨天判定，链长以记录条数封顶保证终止）、`adherence`（近 N 天按时完成率）、`weekDots`（本周 7 点视图）。「今天」视图新增习惯分区（打卡圆圈 / 周点阵 / 连续天数 / 编辑 / 新增）。测试 `tests/js/habits.test.cjs` 5 项、`tests/test_habits.py` 14 项。
- **数据统计**：设置旁新增统计弹窗（`openStats`/`statsBody`）——累计完成、计划完成率、习惯 30 天坚持率、近 7 天完成柱状图、分类分布条形图；口径与 v0.3.0 一致排除课程块。近 7 天完成以 `updatedAt` 落日为完成日的近似（无独立完成时刻字段，已注释说明）。
- **看板视图**：mode 新增 `board`（MODES=['four','week','board','matrix','list']），重要 ◆ / 普通 / 低三列，卡片拖到别的列即改优先级（走 saveTask 现有 id 编辑路径，不破坏重复序列；课程块不参与）。为此 `nanqi/core/tasks.py` 导出 `PRIORITIES=("high","normal","low")`，clean_task 的 priority 校验改为白名单三档。
- **深色模式**：settings 新增 `theme`（system/light/dark，`THEMES` 常量在 core/state.py；settings IPC 白名单校验「主题设置无效」）。`style.css` 全量变量化（约 70 处 hex→var），`:root[data-theme=dark]` 统一覆盖 + 组件级适配（对话框、任务操作菜单、分类 chips 用 color-mix 混色）；renderer.js `applyTheme()` 写 `document.documentElement.dataset.theme`，system 档监听 matchMedia change。
- **视图模式记忆修正**：mode 恢复改为按 MODES 白名单校验——顺带修掉旧 bug：localStorage 里存 'list' 时曾被静默重置为 'week'。
- **一键运行最新化**：`一键运行.bat` 源码模式优先仓库根目录的 .venv/python（不再可能跑进旧的打包目录或上一代副本）。
- harness 已同步：`harness.html` 由 index.html 重生成（mock.js 注入，带 habits 样例与 theme 白名单）；该临时目录随 `.work_v2/` 一并清理，需要时按同样方式重建。
- 版本号 0.4.0：源头 `nanqi/__init__.py`，随动 `build/version_info.txt`、README、RELEASE_NOTES。

## v0.3.0 增量（2026-11-26 · 课程与计划独立 + 本地 AI 助手）

- **课程重分类修复**：`course_repair.py` 新增 `_reclassify_and_clean`——按备注「来源：教务系统课表导入/考试导入/二课导入」把错放进 work/study/life 的任务归回 course/exam/er-course（幂等，备份 before-repair-*.json），并清掉课程遗留的提醒中心历史。这修掉了「过期课程弹计划提醒」：根因是旧导入未建课程分类，259 门课以 category=work 存放，过期后走通用补发通道。
- **课程提醒不进历史**：`reminder_service.commit()` 里 `category=="course"` 不再 `push_history`（课程是时间表，没有完成概念）；考试仍保留历史。`renderer.js row()` 课程块不渲染完成勾选框。二课/考试仍算普通计划。
- **导入整组替换 + 课程无过期（2026-11-26 追加）**：`import_service._replace_imported_tasks` 按备注「来源：」标记整组替换旧导入（旧条件「课程名+时刻+category==course」清不掉 v0.2 错位数据）；课程替换无日期范围（课表是完整学期），考试/二课只替换本次读到的日期范围（单日 HTML 兜底不误删其它天）。课程导入不再丢过去的周次（`_create_course_tasks` 删掉 past-skip，`_last_import_skipped` 恒为 0）；考试/二课仍跳过过去项。**升级后需重导一次课表。**
- **学期起点锚点（2026-11-26 追加）**：`course_import.semester_start_from_html` 读教务课表页 `<span id="startDate">`（第 1 周的周日，周日开头排周），换算第 1 周周一；controller 课表 HTML 导入优先用它，认不出才退 `_resolve_semester_start`（本周一猜测，文本/ICS 路径仍用）。
- **界面统计去课程化（2026-11-26 追加）**：`renderer.js` 摘要卡、视图「待办/已办」计数、周聚焦完成率、日期面板「N 项计划」、侧栏分类计数（课程只数今天及以后）全部排除 `isCourseBlock`。
- **渲染默认改软件（2026-11-26 追加）**：`webengine.render_mode()` 无记录时返回 software（原 gpu）——GPU 合成在这台机器上让弹窗「闪现又消失」；GPU 改为 opt-in（`NANQI_WEBENGINE_GPU=1` 或 webengine_mode.txt 写 gpu），`--disable-direct-composition` 与移除 backdrop-filter 保留为 GPU 模式缓解。main.py 看门狗只对显式 GPU 用户生效。
- **本地 AI 助手**：新模块 `nanqi/llm.py`（LlmManager：按需下载 ModelScope 的 Qwen3-4B-GGUF Q4_K_M + GitHub Releases 的 llama.cpp CPU 版 llama-server.exe，镜像链兜底；后台线程解析，json_schema 约束解码失败退普通请求再手工抠 JSON；`NANQI_AI_DIR` 可覆盖数据目录）。IPC：`nanqi/ipc/ai.py` 四个处理器 ai-status/ai-download/ai-parse/ai-remove，bridge.py 白名单同步。前端：编辑器「AI」按钮走「提交 → ai-status 轮询」协议，结果整形成 quickparse 形状后走同一套 renderChips/syncPopover（manual 字段不被覆盖）；设置页新增本地 AI 助手行（下载进度轮询/删除）。测试 `tests/test_llm.py` 12 项。
- 版本号 0.3.0：源头 `nanqi/__init__.py`，随动 `build/version_info.txt`、README、RELEASE_NOTES。

## v0.2.1 增量（2026-11-26 · 课表错位修复与界面优化）

- `course_jw` 课表解析修正两处错位源：表头「星期X」剥 `<div>` 等标签取字（表头星期日开头也认得）；主循环跳过 `display:none` 占位 `<td>`、按**可见列序**对齐星期。测试在 `tests/test_course_jw.py`（真实 DOM 形状的 fixture）。
- `import_service._create_course_tasks` 重导入自愈：按（课程名+开始时间）匹配且备注含「导入」的旧课程日程先整体移除再排入，计数在 `_last_import_replaced`，controller 提示「刷新旧日程 N 项」。用户旧数据（错期课表）靠重导一次矫正。
- `renderer.js renderPanel` 补回缺失的 `</div>`（panel-list 此前嵌进 flex 标题容器 → 右栏窄条竖排文字）；右栏加宽 272px（分档 244/240/205）。
- 默认日历模式改「周」（localStorage `nanqi.mode` 记忆）；新增四象限视图（mode=matrix，`renderMatrix`，重要×紧急，课表不参与）；清单分组标题 `dayGroupTitle`（今天/明天/周X/日期）。
- 版本号 0.2.1：源头 `nanqi/__init__.py`，随动 `build/version_info.txt`、README、RELEASE_NOTES。

## v0.2.0 增量（2026-11-25 · 借鉴 myustc_desktop）

- 新模块：`nanqi/ustc_auth.py`（CAS 统一入口与登录页判定，LOGIN_HOSTS 是唯一域名清单）；`nanqi/course_weeks.py`（周次解析/压缩）；`nanqi/course_fallback.py`（几何+表格双路兜底、文本与 ICS 导入）。
- `controller._CAPTURE_PAGE_JS` 之外新增 `_CAPTURE_PAYLOAD_JS`：一次点击两段抓取（HTML → 结构化 payload），`_import_from_html` 增加可选 payload 参数，schedule/exam 分支解析为空时走 course_fallback 兜底。
- 「一键添加」课表/考试入口改为 CAS 统一登录 URL（`ustc_auth.cas_login_url()`）；IPC 白名单新增 `import-text` 与 `clear-login-data`，宿主方法为 `import_from_text` / `clear_login_data`。
- 版本号自 v0.2 起重编为 0.x 线：v0.1.0 = 此前全部改动（原 2.0.0）。源头 `nanqi/__init__.py`，随动 `build/version_info.txt`（build.py 每次构建重生成）、README、RELEASE_NOTES（v0.2）、V2_RELEASE_NOTES（v0.1 历史）。

## v0.1.0 初始交接（2026-10-26）

日期：2026-10-26。目标：修复现有问题，整理代码，不增加新业务功能。

### 环境

Windows x64 / Python 3.12.4 / PySide6 6.10.0 / PyInstaller 6.16.0 / pytest 8.3.5。完整依赖见 requirements-lock.txt。用 .venv 运行测试及 build.py。

### 核心边界

- Store：写入前做无副作用全局校验；损坏加载锁定普通写入，restore_backup 是显式恢复入口。
- ImportService：课程、考试和二课的任务构造、分类与去重；AppController 保留浏览器抓取、窗口和 UI 结果通知。
- ReminderService：通知候选与持久化阶段；控制器只触发扫描、显示系统通知和窗口。
- MailService：单 SMTP 队列；MailRequests：单 IMAP 工作线程及请求代次。
- WebPageView：只允许对应应用 HTML；浏览器页面没有宿主通道。
- IPC：显式白名单；save-task 第三参数为可选考试日期，仅用于原子创建现有复习安排。

### 数据兼容与安全

日程结构版本保持 1；任务可选 deliveryState 保存 schedule/stages；改期清除失效阶段。邮件新增 lastDigestAttemptDate 区分尝试与成功，失败当天不自动重试。旧 checkUpdates 被忽略，无更新联网代码。不要恢复启动时 prune_past。

文件损坏时不自动清空、不自动覆盖；恢复走设置导入。不要清理用户备份。附件只允许登记的本机安全类型，邮件资源加载关闭，打开外链限定协议。不要为解决白屏重新全局关闭 Chromium 沙箱。

### 删除和暂缓

已移除：旧更新实现、相关 IPC/页面资源/测试、无调用邮件 IPC、旧增删/导入包装、过期删除函数、失效调试脚本和死样式。性能测试已经改用批量操作入口。

暂缓：学期起点设置、重复规则编辑、考试日期编辑/复习联动、邮件搜索/附件下载/新邮通知/转任务、SQLite/LLM/同步。保留历史审计资料，旧审计结论应结合本次修复清单判断。

发布前应核对 V2_RELEASE_NOTES.md 和 build/verification 中的报告；用户数据目录不得用于测试。使用 Computer Use 验收独立实例，禁止发送真实邮件或登录真实账号。
