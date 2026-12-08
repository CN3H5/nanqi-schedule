const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../assets/web/board-layout.js'), 'utf8');
const calls = [];
const callbacks = new Map();
const listeners = new Map();
let id = 0;
let observedResize;

function schedule(callback) {
  callbacks.set(++id, callback);
  return id;
}

function next(time = 8) {
  const [id, callback] = callbacks.entries().next().value;
  callbacks.delete(id);
  callback({ timeRemaining: () => time });
}

const window = {
  innerWidth: 1080,
  innerHeight: 760,
  devicePixelRatio: 1,
  nanqiRenderMode: 'gpu',
  addEventListener: (type, callback) => listeners.set(type, callback),
  requestIdleCallback: schedule,
  cancelIdleCallback: id => callbacks.delete(id),
};
vm.runInNewContext(source, {
  window,
  document: {
    documentElement: { dataset: { theme: 'light' } },
    createElement: () => ({}),
    head: { append() {} },
    fonts: { status: 'loaded', addEventListener() {} },
  },
  CSS: { supports: () => true },
  ResizeObserver: class {
    constructor(callback) { observedResize = callback; }
    observe() {}
    unobserve() {}
    disconnect() {}
  },
  MutationObserver: class { observe() {} },
  performance: { now: () => 0 },
  requestAnimationFrame: schedule,
  cancelAnimationFrame: id => callbacks.delete(id),
  getComputedStyle: element => ({
    height: '91.625px', transform: 'none', boxSizing: 'border-box',
    borderTopWidth: '0px', borderBottomWidth: '0px', paddingTop: '0px', paddingBottom: '0px',
    ...element.css,
  }),
});

function element(children = []) {
  return {
    children, childElementCount: children.length, firstElementChild: children[0],
    matches: () => true,
  };
}

function column(width = 200, rectHeight = 91.625) {
  const attrs = new Map();
  const taskInfo = element([element(), element([element()]), element()]);
  const card = Object.assign(element([element([element(), taskInfo])]), {
    setAttribute: (key, val) => { calls.push('write'); attrs.set(key, val); },
    getAttribute: key => attrs.get(key),
    removeAttribute: key => attrs.delete(key),
    style: {
      setProperty: (key, value) => attrs.set(key, value),
      removeProperty: key => attrs.delete(key),
    },
    getBoundingClientRect() { calls.push('layout'); return { width, height: rectHeight }; },
    scrollWidth: width,
    clientWidth: width,
  });
  return {
    isConnected: true,
    parentElement: { dataset: { priority: 'normal' } },
    children: [card],
    get clientWidth() { calls.push('layout'); return width; },
    clientHeight: 70,
    scrollWidth: 200,
    scrollHeight: 92,
  };
}

const board = { querySelectorAll: () => [list] };
let list = column();
const layout = window.NanqiBoardLayout;
layout.reconcile(board, ['lane']);
assert.deepEqual(calls, []);
next();
next();
assert.deepEqual(calls, []);
next();
assert.ok(calls.includes('layout'));
assert.ok(!calls.includes('write'));

const oldList = list;
layout.reconcile(board);
oldList.isConnected = false;
observedResize([{ target: oldList }]);
list = column();
calls.length = 0;
layout.reconcile(board, ['lane']);
assert.equal(calls[0], 'write');
assert.equal(layout.last.optimized, 1);
assert.equal(list.children[0].getAttribute('data-board-layout'), '');

window.nanqiRenderMode = 'software';
layout.reconcile(board, ['lane']);
assert.equal(list.children[0].getAttribute('data-board-layout'), undefined);
assert.equal(callbacks.size, 0);

window.nanqiRenderMode = 'gpu';
layout.reconcile(board, ['changed lane']);
assert.equal(layout.last.optimized, 0);
listeners.get('resize')();
assert.equal(callbacks.size, 0);
layout.reconcile(board, ['lane']);
assert.equal(layout.last.optimized, 0);
next();
next();
next();
layout.reconcile(board);
list = column(190);
layout.reconcile(board, ['lane']);
assert.equal(layout.last.geometryMismatch, true);
assert.equal(list.children[0].getAttribute('data-board-layout'), undefined);

list = column(200, 91.6248);
layout.reconcile(board, ['lane']);
next();
next();
next(0);
const measured = layout.stats.measured;
layout.reconcile(board);
list = column();
layout.reconcile(board, ['lane']);
next();
next();
next();
assert.equal(layout.stats.resumed, 1);
assert.equal(layout.stats.measured, measured);
layout.reconcile(board);
list = column(200, 91.6248);
layout.reconcile(board, ['lane']);
assert.equal(layout.last.optimized, 1);
assert.equal(list.children[0].getAttribute('--board-layout-height'), '91.625px');

function listView() {
  const section = column();
  section.parentElement.getAnimations = () => [];
  section.querySelectorAll = selector => {
    assert.equal(selector, ':scope > :is(.list-day-group, .today-group) > .task-row');
    return section.children;
  };
  section.children[0].css = { paddingTop: '14px', paddingBottom: '14px', borderBottomWidth: '1px' };
  return section;
}

const calendar = column();
calendar.querySelector = selector => {
  assert.equal(selector, '.list-view');
  return list;
};
const signature = (...parts) => ({ kind: 'list', key: 'calendar', parts });
layout.reconcile(board);
list = listView();
layout.reconcile(calendar, signature('day one', 'day two'));
assert.equal(layout.last.optimized, 0);
assert.equal(list.children[0].getAttribute('data-board-layout'), undefined);
next();
next();
next();
layout.reconcile(calendar);
list = listView();
layout.reconcile(calendar, signature('day one', 'day two'));
assert.equal(layout.last.optimized, 1);
let previousRow = list.children[0];
assert.equal(previousRow.getAttribute('--board-layout-height'), 'calc(91.625px - 14px - 14px - 0px - 1px)');
layout.reconcile(calendar, signature('day one', 'day two'));
assert.equal(previousRow.getAttribute('data-board-layout'), '');

// A changed date group can replace rows while preserving the .list-view element.
list.children = listView().children;
layout.reconcile(calendar, signature('new day one', 'day two'));
assert.equal(previousRow.getAttribute('data-board-layout'), undefined);
assert.equal(list.children[0].getAttribute('data-board-layout'), undefined);
next();
next();
next();
layout.reconcile(calendar);
list = listView();
calendar.scrollHeight++;
layout.reconcile(calendar, signature('new day one', 'day two'));
assert.equal(layout.last.geometryMismatch, true);
assert.equal(list.children[0].getAttribute('data-board-layout'), undefined);
assert.equal(callbacks.size, 0);

function entrance() {
  let resolve, reject;
  const animation = {
    animationName: 'nanqi-view-enter', playState: 'running',
    finished: new Promise((finish, cancel) => { resolve = finish; reject = cancel; }),
    finish() { this.playState = 'finished'; resolve(); },
    cancel() { this.playState = 'idle'; reject(new Error('cancelled')); },
  };
  list.parentElement.getAnimations = () => [animation];
  return animation;
}

(async () => {
  const staticScrollHeight = calendar.scrollHeight;
  list = listView();
  let animation = entrance();
  calendar.scrollHeight += 6;
  const completed = layout.stats.completed;
  layout.reconcile(calendar, signature('animated day'));
  next();
  next();
  next();
  assert.equal(callbacks.size, 0);
  assert.equal(layout.stats.completed, completed);
  assert.equal(list.children[0].getAttribute('data-board-layout'), undefined);
  calendar.scrollHeight = staticScrollHeight;
  animation.finish();
  await animation.finished;
  next();
  next();
  next();
  assert.equal(layout.stats.completed, completed + 1);

  layout.reconcile(calendar);
  list = listView();
  animation = entrance();
  calendar.scrollHeight += 6;
  layout.reconcile(calendar, signature('animated day'));
  assert.equal(layout.last.optimized, 1);
  assert.equal(list.children[0].getAttribute('data-board-layout'), '');
  calendar.scrollHeight = staticScrollHeight;
  animation.finish();
  await animation.finished;
  assert.equal(list.children[0].getAttribute('data-board-layout'), '');

  layout.reconcile(calendar);
  list = listView();
  animation = entrance();
  calendar.scrollHeight += 6;
  layout.reconcile(calendar, signature('animated day'));
  assert.equal(layout.last.optimized, 1);
  layout.reconcile(calendar, signature('animated day'));
  calendar.scrollHeight = staticScrollHeight;
  animation.cancel();
  await animation.finished.catch(() => {});
  assert.equal(list.children[0].getAttribute('data-board-layout'), '');

  layout.reconcile(calendar);
  list = listView();
  animation = entrance();
  calendar.scrollHeight += 6;
  layout.reconcile(calendar, signature('animated day'));
  assert.equal(layout.last.optimized, 1);
  const replacement = entrance();
  animation.cancel();
  await animation.finished.catch(() => {});
  assert.equal(list.children[0].getAttribute('data-board-layout'), '');
  calendar.scrollHeight = staticScrollHeight;
  replacement.finish();
  await replacement.finished;
  assert.equal(list.children[0].getAttribute('data-board-layout'), '');

  layout.reconcile(calendar);
  list = listView();
  animation = entrance();
  calendar.scrollHeight += 6;
  layout.reconcile(calendar, signature('animated day'));
  assert.equal(layout.last.optimized, 1);
  calendar.scrollHeight = staticScrollHeight + 1;
  animation.cancel();
  await animation.finished.catch(() => {});
  assert.equal(layout.last.reason, 'enter-geometry');
  assert.equal(list.children[0].getAttribute('data-board-layout'), undefined);
  assert.equal(layout.stats.invalidated['enter-geometry'], 1);

  list = listView();
  animation = entrance();
  layout.reconcile(calendar, signature('cancelled day'));
  next();
  next();
  next();
  layout.reconcile(calendar);
  list = listView();
  layout.reconcile(calendar, signature('replacement day'));
  animation.cancel();
  await animation.finished.catch(() => {});
  assert.equal(layout.stats.invalidated['enter-geometry'], 1);
  assert.equal(callbacks.size, 1);
  next();
  next();
  next(0);
  calendar.scrollHeight++;
  next();
  assert.equal(layout.stats.measurementGeometry.priority, 'list-calendar');
  assert.equal(layout.stats.measurementGeometry.expected[7] + 1, layout.stats.measurementGeometry.actual[7]);

  layout.reconcile(calendar);
  list = listView();
  animation = entrance();
  layout.reconcile(calendar, signature('cancelled active day'));
  next();
  next();
  next();
  const completedBeforeCancel = layout.stats.completed;
  animation.cancel();
  await animation.finished.catch(() => {});
  assert.equal(callbacks.size, 1);
  next();
  next();
  next();
  assert.equal(layout.stats.completed, completedBeforeCancel + 1);
  assert.equal(callbacks.size, 0);

  list = listView();
  delete list.parentElement.getAnimations;
  layout.reconcile(calendar, signature('animation unavailable'));
  assert.equal(layout.last.pending, 0);
  assert.equal(callbacks.size, 0);
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
