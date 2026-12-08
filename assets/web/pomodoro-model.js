// pomodoro-model.js —— 番茄专注的纯计算（v0.5.0，UMD，node 可测）。
// 计时锚定 startedAt 时间戳：剩余时间 = 会话总长 − 已流逝，界面刷新、
// 重启应用都只是重新读一次时间，不会丢会话。
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.NanqiPomodoro = factory();
})(typeof self !== 'undefined' ? self : this, function () {
  'use strict';

  var KINDS = ['work', 'short', 'long'];
  var KIND_NAMES = { work: '专注', short: '短休息', long: '长休息' };
  // 每种会话读配置里的哪个键、配置缺失/非法时的兜底分钟数。
  var SESSION_TABLE = { work: ['duration', 25], short: ['shortRest', 5], long: ['longRest', 15] };

  function sessionMs(kind, config) {
    var entry = SESSION_TABLE[kind] || SESSION_TABLE.work;
    var minutes = Number(config ? config[entry[0]] : NaN);
    if (!isFinite(minutes) || minutes <= 0) minutes = entry[1];
    return minutes * 60000;
  }

  function remainingMs(active, config, now) {
    if (!active || !KINDS.includes(active.kind)) return null;
    return sessionMs(active.kind, config) - (now - active.startedAt);
  }

  // 展示用 mm:ss；负数（已到点）钳成 00:00，向上取整让 59.2s 显示 60 前不跳秒。
  function formatClock(ms) {
    var total = Math.max(0, Math.ceil((ms || 0) / 1000));
    var mm = String(Math.floor(total / 60)).padStart(2, '0');
    var ss = String(total % 60).padStart(2, '0');
    return mm + ':' + ss;
  }

  // 完成一个专注后进入哪种休息：每 longRestInterval 个进长休（该配置 2–10，
  // 非法时按 4）；休息结束回专注。workCount 是含刚完成这个的总数。
  function nextKind(kind, workCount, config) {
    if (kind !== 'work') return 'work';
    var interval = Number(config ? config.longRestInterval : NaN);
    if (!isFinite(interval) || interval < 2) interval = 4;
    return workCount > 0 && workCount % Math.floor(interval) === 0 ? 'long' : 'short';
  }

  function isWork(kind) { return kind === 'work'; }

  return {
    KINDS: KINDS,
    KIND_NAMES: KIND_NAMES,
    sessionMs: sessionMs,
    remainingMs: remainingMs,
    formatClock: formatClock,
    nextKind: nextKind,
    isWork: isWork
  };
});
