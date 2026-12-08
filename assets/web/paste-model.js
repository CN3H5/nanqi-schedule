/*
 * paste-model.js —— 粘贴批量导入的识别管线（纯逻辑，node --test 可测）。
 * ================================================================
 *
 * 【流程】splitLines 把多行文本拆成逐行（去空行、上限 100 行）；
 * 每行先走 quickDraft（quickparse.js 规则先行，毫秒级），规则认不出的
 * 行由渲染层交给本地 AI（aiDraft 收敛 clean_result 形状的结果）。
 * 两路最终都汇到 toDraft：产出 ics.build_tasks 能直接清洗入库的草稿。
 *
 * 【约定】
 *   - 日期与时间缺一不可（本应用的任务没有全天事项）；
 *   - 没提到提醒时默认「提前 10 分钟」，与新建计划一致；
 *   - AI 给出 daily/weekdays/weekly/monthly/yearly 但没给结束日期时，按编辑器同款默认
 *     补 until（每周 12 周 = 83 天，其余 29 天）；
 *   - 时长取 结束−开始，越界或倒挂回退 60 分钟，不让一行废数据卡住整批。
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) module.exports = factory();
  else root.NanqiPaste = factory();
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  var MAX_LINES = 100;
  var REPEAT_SPAN = { weekly: 83, daily: 29, weekdays: 29, monthly: 183, yearly: 730 };

  function pad2(n) { return (n < 10 ? '0' : '') + n; }
  function dateKey(d) { return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate()); }
  function addDays(d, n) { var x = new Date(d); x.setDate(x.getDate() + n); return x; }
  function minutes(t) { return Number(t.slice(0, 2)) * 60 + Number(t.slice(3)); }

  function defaultUntil(frequency, dateText) {
    if (!(frequency in REPEAT_SPAN)) return null;
    var base = dateText ? new Date(dateText + 'T12:00:00') : new Date();
    return dateKey(addDays(base, REPEAT_SPAN[frequency]));
  }

  function splitLines(text) {
    return String(text == null ? '' : text)
      .replace(/\r\n?/g, '\n')
      .split('\n')
      .map(function (line) { return line.trim(); })
      .filter(Boolean)
      .slice(0, MAX_LINES);
  }

  function toDraft(parsed, fallbackTitle) {
    if (!parsed || !parsed.date || !parsed.time || !String(parsed.title || '').trim()) return null;
    var repeat = parsed.repeat && parsed.repeat.frequency && parsed.repeat.frequency !== '1'
      ? { frequency: parsed.repeat.frequency, until: parsed.repeat.until || defaultUntil(parsed.repeat.frequency, parsed.date) }
      : null;
    var duration = 60;
    if (parsed.endTime) {
      // 批量文本里「结束早于开始」多半是误写，直接回退 60；跨午夜语义只在
      // 编辑器里成立（那里有明确的时间选择控件）。
      var value = minutes(parsed.endTime) - minutes(parsed.time);
      if (value >= 15 && value <= 1440) duration = value;
    }
    var draft = {
      title: String(parsed.title || fallbackTitle || '').trim().slice(0, 160),
      date: parsed.date,
      time: parsed.time,
      duration: duration,
      reminder: typeof parsed.reminder === 'number' ? parsed.reminder : 10,
      priority: parsed.priority === 'high' ? 'high' : 'normal',
      notes: String(parsed.notes || '').slice(0, 5000),
      kind: parsed.kind || 'schedule',
    };
    if (parsed.tags && parsed.tags.length) draft.tags = parsed.tags.slice(0, 10);
    if (parsed.category) draft.category = parsed.category;
    if (repeat) draft.repeat = repeat;
    return draft;
  }

  // 规则先行：quickparse 把一行拆成字段；日期+时间+标题都认出来才算成。
  // 「每天晨跑」这类纯重复行没有起点，按编辑器同款语义从今天开始。
  function quickDraft(line, options) {
    options = options || {};
    var parsed = globalThis.NanqiQuick.parse(line, options);
    if (parsed.detected.repeat && !parsed.date && options.now) parsed.date = dateKey(options.now);
    return toDraft(parsed, line);
  }

  // AI 兜底：clean_result 形状（repeat 是 "1"/daily/… 字符串）收敛成草稿。
  function aiDraft(ai, fallbackTitle) {
    if (!ai || typeof ai !== 'object') return null;
    return toDraft({
      title: ai.title, notes: ai.notes, date: ai.date, time: ai.time, endTime: ai.endTime,
      repeat: ai.repeat && ai.repeat !== '1' ? { frequency: ai.repeat } : null,
      reminder: ai.reminder, priority: ai.priority, tags: ai.tags, category: ai.category,
    }, fallbackTitle);
  }

  return { MAX_LINES: MAX_LINES, splitLines: splitLines, toDraft: toDraft, quickDraft: quickDraft, aiDraft: aiDraft, defaultUntil: defaultUntil };
});
