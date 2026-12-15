/*
 * bridge.js —— 把页面接到 Python 上（替代 Electron 的 preload.cjs）
 * ================================================================
 *
 * 【它替代了什么】
 * Electron 版里，preload 脚本用 contextBridge 往页面注入了一个 `window.nanqi`，
 * 里面每个方法都是 `ipcRenderer.invoke('xxx', ...)`。三个页面的脚本
 * （renderer.js / widget.js / reminder.js / updates.js / task-actions.js）
 * 全部直接调用 `window.nanqi.*`，所以这里必须**提供同名同形的方法**，
 * 才能让那些文件一个字都不用改。
 *
 * 【为什么必须是外部文件】
 * 三个 HTML 都带内容安全策略 `script-src 'self'`，内联 <script> 会被浏览器拒绝；
 * 因此连接逻辑放在这个外部文件里。qwebchannel.js 由 Python 在
 * DocumentCreation 时注入（注入脚本不受页面 CSP 约束）。
 *
 * 【协议】
 * `bridge.invoke(name, argsJson, callback)` 兼容完整返回：
 *   - 调用成功 → 回调收到 {"ok": true, "value": ...}
 *   - 调用失败 → 回调收到 {"ok": false, "error": "中文提示"}
 * 这里把失败还原成 `throw new Error(提示)`，于是原来的 `catch(e){toast(e.message)}`
 * 逻辑照常工作（和 ipcRenderer.invoke 被 reject 时的行为一致）。
 * 支持 `bridge.invokeCached(name, argsJson, nonce, callback)` 时，回调可以返回快照序号，
 * 页面用序号和 nonce 匹配 `bridge.stateReady`。旧通道使用 `bridge.stateChanged`。
 * 错误推送使用 `bridge.appError`，主窗口还额外有
 * `main.newTask` / `main.editTask`（只送主窗口，不广播）。
 */
(function () {
  'use strict';

  var handlers = { state: [], error: [], newTask: [], editTask: [] };
  var bridgeObject = null;
  var compactTransport = false;
  var pending = new Map();
  var nextRequest = 0;
  var requestPrefix;
  var resolveReady;
  var ready = new Promise(function (resolve) { resolveReady = resolve; });

  function emit(kind, payload) {
    handlers[kind].forEach(function (fn) {
      try { fn(payload); } catch (error) { console.error(error); if(kind!=='error')emit('error','界面更新失败，请重试'); }
    });
  }

  function call(name, args) {
    return ready.then(function () {
      return new Promise(function (resolve, reject) {
        var nonce = compactTransport ? requestPrefix + ':' + ++nextRequest : '';
        var request = { states: new Map(), serial: null, nested: false };
        var finished = false;
        var timer = setTimeout(function () {
          finish(new Error('应用通信超时，请重试'));
        }, 15000);
        function finish(error, value) {
          if (finished) return;
          finished = true;
          clearTimeout(timer);
          if (nonce) pending.delete(nonce);
          if (error) reject(error);
          else resolve(value);
        }
        request.complete = function () {
          if (!request.states.has(request.serial)) return;
          var snapshot = request.states.get(request.serial);
          finish(null, request.nested ? { snapshot: snapshot } : snapshot);
        };
        function onResult(raw) {
          if (finished) return;
          var envelope;
          try {
            envelope = JSON.parse(raw);
          } catch (error) {
            finish(new Error('与应用的通信失败，请重启南七日程'));
            return;
          }
          if (!envelope || !envelope.ok) {
            finish(new Error((envelope && envelope.error) || '操作失败'));
          } else if (nonce && typeof envelope.stateSerial === 'string') {
            request.serial = envelope.stateSerial;
            request.nested = envelope.nestedSnapshot === true;
            request.complete();
          } else {
            finish(null, envelope.value);
          }
        }
        try {
          var parameters = JSON.stringify(args || []);
          if (nonce) {
            pending.set(nonce, request);
            bridgeObject.invokeCached(name, parameters, nonce, onResult);
          } else {
            bridgeObject.invoke(name, parameters, onResult);
          }
        } catch (error) {
          finish(error);
        }
      });
    });
  }

  function receiveState(payload, serial, nonce) {
    var snapshot;
    try { snapshot = JSON.parse(payload); } catch (error) { return; }
    var request = pending.get(nonce);
    if (request && (!request.serial || request.serial === serial)) {
      // Reparse the original JSON so listener mutations cannot affect the callback.
      request.states.set(serial, JSON.parse(payload));
      request.complete();
    }
    emit('state', snapshot);
  }

  // 与 preload.cjs 一一对应的接口清单。
  var api = {
    get: function () { return call('get'); },
    saveTask: function (task, repeat, examDate) { return call('save-task', [task, repeat, examDate || null]); },
    beginTaskAction: function (id, action) { return call('begin-task-action', [id, action]); },
    previewTaskAction: function (id, action) { return call('preview-task-action', [id, action]); },
    applyTaskAction: function (request) { return call('apply-task-action', [request]); },
    moveTask: function (id, date, time) { return call('move-task', [id, date, time]); },
    reminderAction: function (id, action) { return call('reminder-action', [id, action]); },
    settings: function (settings) { return call('settings', [settings]); },
    testReminder: function () { return call('test-reminder'); },
    nextReminderMessage: function () { return call('next-reminder-message'); },
    exportData: function () { return call('export'); },
    importData: function () { return call('import'); },
    // 日历互通（v1.4.2）：全部任务导出 .ics / 从 .ics 导入日历事件。
    exportIcs: function () { return call('export-ics'); },
    importIcs: function () { return call('import-ics'); },
    // 滴答清单 CSV 互通（v1.4.2）：中英表头自动识别。
    exportCsv: function () { return call('export-csv'); },
    importCsv: function () { return call('import-csv'); },
    // 粘贴批量导入（v1.4.2）：前端逐行识别出的草稿整批入库。
    pasteImport: function (tasks) { return call('paste-import', [tasks]); },
    openData: function () { return call('open-data'); },
    openWidget: function () { return call('open-widget'); },
    closeWidget: function () { return call('close-widget'); },
    widgetSettings: function (patch) { return call('widget-settings', [patch]); },
    editTask: function (id) { return call('edit-task', [id]); },
    showMain: function () { return call('show-main'); },
    // 提醒窗「定位计划」后收起提醒窗（置顶窗会挡住主窗口刚打开的编辑器）。
    closeReminder: function () { return call('close-reminder'); },
    quit: function () { return call('quit'); },
    // 本版本新增：打开内置浏览器（移植自 ustc-assistant 的 QtWebEngine 浏览器）。
    openBrowser: function (url) { return call('open-browser', [url || '']); },
    // 桌面时钟（原生绘制的独立小窗）。
    openClock: function () { return call('open-clock'); },
  openMail: function () { return call('open-mail'); },
    // 「一键添加」：kind = schedule / ercourse / exam（选择类型 → 打开对应网页）。
    importFrom: function (kind) { return call('import-from', [kind || 'schedule']); },
    // 「文本 / 日历导入」：选课表文本或 .ics 文件，离线解析导入（v0.2 新增）。
    importText: function () { return call('import-text'); },
    // 清除内置浏览器的登录数据（Cookie 与缓存；v0.2 新增，借鉴 myustc_desktop）。
    clearLoginData: function () { return call('clear-login-data'); },
    // 课程整体平移 N 天（对齐真实教学周）。
    shiftCourses: function (days) { return call('shift-courses', [days]); },
    setDragRegions: function (regions) { return call('set-drag-regions', [regions]); },
    // 自定义分类 / 附件 / 课表导入（v1.1 新增）。
    saveCategory: function (category) { return call('save-category', [category]); },
    deleteCategory: function (id) { return call('delete-category', [id]); },
    // 习惯打卡（v0.4 新增）：保存 / 删除 / 打卡都返回完整快照，前端直接 state=返回值。
    habitSave: function (habit) { return call('habit-save', [habit]); },
    habitRemove: function (id) { return call('habit-remove', [id]); },
    habitCheck: function (id, date, done) { return call('habit-check', [id, date, done]); },
    // 番茄专注（v0.5 新增）：计时锚定 startedAt 时间戳，前端只发开始/放弃/完成
    // 三个事件；四个接口都返回完整快照，前端直接 state=返回值。
    pomodoroConfig: function (settings) { return call('pomodoro-config', [settings]); },
    pomodoroStart: function (kind, taskId) { return call('pomodoro-start', [kind, taskId]); },
    pomodoroCancel: function () { return call('pomodoro-cancel', []); },
    pomodoroComplete: function () { return call('pomodoro-complete', []); },
    pickAttachments: function () { return call('pick-attachments'); },
    openAttachment: function (path) { return call('open-attachment', [path]); },
    // 本地 AI 助手（v0.3 新增）：aiParse 只把解析任务交给后台线程就返回，
    // 结果（成功/失败）要轮询 aiStatus 读取——本地推理要几十秒，
    // 后端绝不能在 Qt 主线程里同步等待（见 nanqi/llm.py 的线程模型）。
    aiStatus: function () { return call('ai-status'); },
    aiDownload: function () { return call('ai-download'); },
    aiParse: function (payload) { return call('ai-parse', [payload]); },
    aiRemove: function () { return call('ai-remove'); },
    // 事件订阅（与 preload 的 onState/onNew/onEditTask/onError 同名同义）。
    onState: function (fn) { handlers.state.push(fn); },
    onNew: function (fn) { handlers.newTask.push(fn); },
    onEditTask: function (fn) { handlers.editTask.push(fn); },
    onError: function (fn) { handlers.error.push(fn); }
  };
  window.nanqi = api;

  function wireExtras() {
    // 桌面便签：把「标题栏可拖动区域」和「按钮等不可拖动区域」上报给 Python。
    //    Qt 侧据此在 WM_NCHITTEST 里回 HTCAPTION / HTCLIENT，
    //    从而得到与普通窗口一致的拖动体验，而标题栏里的按钮仍然可以点击。
    var chrome = document.querySelector('.widget-chrome');
    if (chrome && !chrome.dataset.bound) {
      chrome.dataset.bound = '1';
      var previousRegions = '';
      var report = function () {
        var drag = [];
        var noDrag = [];
        var box = chrome.getBoundingClientRect();
        if (box.width > 0 && box.height > 0) drag.push([box.left, box.top, box.width, box.height]);
        var protectedNodes = document.querySelectorAll(
          '.widget-chrome button, .widget-chrome input, .widget-chrome select, .widget-chrome .chrome-actions'
        );
        Array.prototype.forEach.call(protectedNodes, function (node) {
          var rect = node.getBoundingClientRect();
          if (rect.width > 0 && rect.height > 0) {
            noDrag.push([rect.left, rect.top, rect.width, rect.height]);
          }
        });
        var regions = { drag: drag, noDrag: noDrag };
        var signature = JSON.stringify(regions);
        if (signature === previousRegions) return;
        previousRegions = signature;
        api.setDragRegions(regions).catch(function () {
          if (previousRegions === signature) previousRegions = '';
        });
      };
      var timer;
      function schedule() {
        clearTimeout(timer);
        timer = setTimeout(report, 60);
      }
      report();
      window.addEventListener('resize', schedule);
      window.addEventListener('pageshow', schedule);
      // 标题栏与按钮的几何变化才需要通知原生拖动区域。
      var observer = new ResizeObserver(schedule);
      observer.observe(chrome);
      chrome.querySelectorAll('button,input,select,.chrome-actions').forEach(function (node) {
        observer.observe(node);
      });
      new MutationObserver(schedule).observe(chrome, { childList: true, subtree: true });

    }
  }

  function connect() {
    if (typeof QWebChannel === 'undefined' || !window.qt || !qt.webChannelTransport) {
      // 通道还没就绪（注入脚本尚未执行）：短暂等待后重试。
      setTimeout(connect, 30);
      return;
    }
    new QWebChannel(qt.webChannelTransport, function (channel) {
      bridgeObject = channel.objects.bridge;
      if (!bridgeObject) {
        setTimeout(connect, 60);
        return;
      }
      compactTransport = typeof bridgeObject.invokeCached === 'function' &&
        typeof bridgeObject.stateReady?.connect === 'function';
      if (compactTransport) {
        requestPrefix = Array.from(crypto.getRandomValues(new Uint32Array(4))).join('.');
        bridgeObject.stateReady.connect(function (serial, nonce, payload) {
          receiveState(payload, serial, nonce);
        });
      } else {
        bridgeObject.stateChanged.connect(function (payload) { receiveState(payload); });
      }
      bridgeObject.appError.connect(function (message) { emit('error', message); });

      var main = channel.objects.main;
      if (main) {
        main.newTask.connect(function (date) { emit('newTask', date); });
        main.editTask.connect(function (id) { emit('editTask', id); });
      }
      resolveReady();
      wireExtras();
    });
  }

  connect();
})();
