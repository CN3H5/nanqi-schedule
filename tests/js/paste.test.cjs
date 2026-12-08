/*
 * paste-model 的 node --test 测试。
 * 运行：node --test tests/js/
 */
'use strict';

const { test } = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const NanqiQuick = require(path.join(__dirname, '..', '..', 'assets', 'web', 'quickparse.js'));
globalThis.NanqiQuick = NanqiQuick;
const NanqiPaste = require(path.join(__dirname, '..', '..', 'assets', 'web', 'paste-model.js'));

const NOW = new Date(2026, 9, 19, 12, 0, 0); // 2026-10-19 周一
const CATS = [
  { id: 'work', name: '工作' },
  { id: 'life', name: '生活' },
];

test('quickDraft：完整一行收敛成草稿', () => {
  const d = NanqiPaste.quickDraft('明天下午3点到5点 组会 #项目 @工作 提前10分钟', { now: NOW, categories: CATS });
  assert.equal(d.title, '组会');
  assert.equal(d.date, '2026-10-20');
  assert.equal(d.time, '15:00');
  assert.equal(d.duration, 120);
  assert.equal(d.reminder, 10);
  assert.equal(d.priority, 'normal');
  assert.deepEqual(d.tags, ['项目']);
  assert.equal(d.category, 'work');
  assert.equal(d.kind, 'schedule');
  assert.equal(d.repeat, undefined); // 无重复时不带 repeat 键
});

test('quickDraft：quickparse 自带的重复规则保留 until，起点默认今天', () => {
  const d = NanqiPaste.quickDraft('每天晨跑 8点', { now: NOW, categories: CATS });
  assert.equal(d.date, '2026-10-19'); // 纯重复行没有起点：从今天开始
  assert.equal(d.repeat.frequency, 'daily');
  assert.equal(d.repeat.until, '2026-11-17'); // 默认 30 天（10-19 + 29）
});

test('quickDraft：缺时间或没标题返回 null（交给 AI 兜底）', () => {
  assert.equal(NanqiPaste.quickDraft('周五开班会', { now: NOW, categories: CATS }), null);
  assert.equal(NanqiPaste.quickDraft('随便写的一句话', { now: NOW, categories: CATS }), null);
});

test('aiDraft：AI 结果收敛；date/time 缺一返回 null', () => {
  const d = NanqiPaste.aiDraft({
    title: '班会', date: '2026-10-20', time: '15:00', endTime: null, repeat: '1',
    reminder: null, kind: 'schedule', priority: 'high', tags: ['重点'], category: 'work', notes: '带上材料',
  }, '原文');
  assert.equal(d.title, '班会');
  assert.equal(d.duration, 60);
  assert.equal(d.reminder, 10); // 没提到提醒 → 默认提前 10 分钟
  assert.equal(d.priority, 'high');
  assert.deepEqual(d.tags, ['重点']);
  assert.equal(d.category, 'work');
  assert.equal(d.notes, '带上材料');
  assert.equal(d.repeat, undefined); // 无重复时不带 repeat 键
  assert.equal(NanqiPaste.aiDraft({ title: '只有时间', date: null, time: '15:00' }, 'x'), null);
  assert.equal(NanqiPaste.aiDraft(null, 'x'), null);
});

test('aiDraft：weekly 自动补 12 周 until，与编辑器默认一致', () => {
  const d = NanqiPaste.aiDraft({ title: '例会', date: '2026-10-20', time: '09:00', repeat: 'weekly' }, '例会');
  assert.equal(d.repeat.frequency, 'weekly');
  assert.equal(d.repeat.until, '2027-01-11'); // 2026-10-20 + 83 天
});

test('每月/每年重复：quickparse 规则行与 AI 结果都补默认 until', () => {
  const m = NanqiPaste.quickDraft('每月交房租 9点', { now: NOW, categories: CATS });
  assert.equal(m.date, '2026-10-19'); // 纯重复行没有起点：从今天开始
  assert.equal(m.repeat.frequency, 'monthly');
  assert.equal(m.repeat.until, '2027-04-20'); // 10-19 + 183 天

  const y = NanqiPaste.aiDraft({ title: '年检', date: '2027-03-10', time: '09:00', repeat: 'yearly' }, '年检');
  assert.equal(y.repeat.frequency, 'yearly');
  assert.equal(y.repeat.until, '2029-03-09'); // 2027-03-10 + 730 天（中途跨 2028 闰年）

  assert.equal(NanqiPaste.defaultUntil('quarterly', '2026-10-19'), null); // 未知频率不造日期
});

test('toDraft：时长倒挂回退 60 分钟，正常区间照算', () => {
  assert.equal(NanqiPaste.toDraft({ title: 'x', date: '2026-10-20', time: '15:00', endTime: '14:00' }, 'x').duration, 60);
  assert.equal(NanqiPaste.toDraft({ title: 'x', date: '2026-10-20', time: '15:00', endTime: '15:30' }, 'x').duration, 30);
});

test('splitLines：去空行、按 100 行截断', () => {
  assert.deepEqual(NanqiPaste.splitLines('a\r\n\r\n b \nc'), ['a', 'b', 'c']);
  const many = Array.from({ length: 130 }, (_, i) => '第' + i + '条 9点');
  assert.equal(NanqiPaste.splitLines(many.join('\n')).length, 100);
});
