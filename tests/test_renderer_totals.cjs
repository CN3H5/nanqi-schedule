const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { performance } = require('node:perf_hooks');

const rendererPath = path.join(__dirname, '../assets/web/renderer.js');
const now = new Date(2026, 10, 30, 12, 0);

function loadRenderer(filename) {
  const elements = new Map();
  const rafQueue = [], timerQueue = [];
  function element() {
    return {
      classList: { toggle() {}, contains() { return true; } },
      dataset: {},
      style: { setProperty() {} },
      querySelectorAll: () => [],
      firstChild: {},
      firstElementChild: { classList: { contains() { return true; } } },
      closest() { return this; },
      addEventListener() {},
      getAttribute() {},
      setAttribute() {},
      getBoundingClientRect: () => ({ left: 0, right: 0, top: 0, bottom: 0, width: 0, height: 0 }),
    };
  }
  const context = vm.createContext({
    Date: class extends Date {
      constructor(...args) { super(...(args.length ? args : [now.getTime()])); }
      static now() { return now.getTime(); }
    },
    window: {
      nanqi: {
        onState() {}, onNew() {}, onError() {},
        get: () => new Promise(() => {}),
      },
      NanqiDateTimePicker: { monthEditor() {} },
      addEventListener() {},
    },
    document: {
      documentElement: element(),
      addEventListener() {},
      querySelectorAll: () => [],
      querySelector(selector) {
        if (!elements.has(selector)) elements.set(selector, element());
        return elements.get(selector);
      },
    },
    addEventListener() {},
    localStorage: { getItem() { return null; } },
    setInterval() {},
    // 帧循环桩：render() 挂的 rAF/定时器回调存进队列，由 draw() 末尾统一排空，
    // 模拟「壳层帧 → 下一帧补内容」跑到稳定态（两阶段渲染，v1.4.1）。
    requestAnimationFrame: cb => (rafQueue.push(cb), rafQueue.length),
    cancelAnimationFrame() {},
    setTimeout: cb => (timerQueue.push(cb), timerQueue.length),
    clearTimeout() {},
  });
  const icons = path.join(path.dirname(filename), 'ui-icons.js');
  vm.runInContext(fs.readFileSync(icons, 'utf8'), context, { filename: icons });
  vm.runInContext(fs.readFileSync(filename, 'utf8'), context, { filename });
  const drawScript = new vm.Script('renderNow()');
  const drain = () => {
    for (const cb of rafQueue.splice(0)) cb();
    for (const cb of timerQueue.splice(0)) cb();
  };
  return {
    init(data, options = {}) {
      Object.assign(context, { data, options });
      vm.runInContext(
        `state=data; view=options.view||'calendar'; mode=options.mode||'four';
         anchor=parse(options.anchor||'2026-11-30'); selected='2026-11-30';
         categoriesExpanded=options.categoriesExpanded??false;
         filter=options.filter||null; showCompleted=options.showCompleted??true;`,
        context,
      );
    },
    draw: () => { drawScript.runInContext(context); drain(); },
    text: selector => elements.get(selector)?.textContent,
    html: selector => elements.get(selector)?.innerHTML,
  };
}

const categories = ['work', 'course', 'exam'].map(id => ({
  id, name: id, color: '#111111', bg: '#eeeeee', ink: '#222222',
}));
function task(id, date, category = 'work', done = false, duration = 30) {
  return { id, title: id, date, category, done, duration, time: '09:00', priority: 'normal', tags: [], notes: '' };
}
const tasks = [
  task('overdue', '2026-11-29'),
  task('today-open', '2026-11-30'),
  task('today-done', '2026-11-30', 'work', true),
  task('past-class', '2026-11-29', 'course'),
  task('today-class', '2026-11-30', 'course'),
  task('next-exam', '2026-12-06', 'exam', false, 90),
  task('next-week', '2026-12-07'),
  task('four-weeks-end', '2026-12-27', 'work', true),
  task('past-range', '2026-12-28'),
];
const data = {
  categories, tasks,
  history: [
    { taskId: 'today-open' }, { taskId: 'today-done' },
    { taskId: 'overdue', dismissed: true }, { taskId: 'missing' },
    { taskId: 'today-class' },
  ],
  settings: {},
};

const renderer = loadRenderer(rendererPath);
renderer.init(data);
renderer.draw();
assert.equal(renderer.text('#today-count'), 2);
assert.equal(renderer.text('#reminder-count'), 1);
assert.equal(renderer.text('#view-count'), '3 待办 · 2 已完成');
assert.match(renderer.html('#categories'), /data-category="work"[^]*?work<\/span><span class="category-total">4<\/span>/);
assert.match(renderer.html('#categories'), /data-category="course"[^]*?course<\/span><span class="category-total">1<\/span>/);
assert.equal(renderer.text('#summary-period'), '未来四周');
assert.equal(renderer.text('#summary-count'), 5);
assert.equal(renderer.text('#summary-done'), 2);
assert.equal(renderer.text('#summary-rate-value'), 40);
assert.equal(renderer.text('#summary-hours'), 2.5);
assert.match(renderer.html('#day-panel'), /1 \/ 3 已完成/);

renderer.init(data, { view: 'today' });
renderer.draw();
assert.equal(renderer.text('#view-count'), '2 待办 · 1 已完成');
assert.match(renderer.html('#calendar'), /逾期未完成 <span>1<\/span>/);
assert.doesNotMatch(renderer.html('#calendar'), /past-class/);
// 「今天」组只呈现待办：课程行不进列表（计数含已完成行，与展示行数一致）；课程历史不进铃铛。
assert.match(renderer.html('#calendar'), /今天 <span>2<\/span>/);
assert.doesNotMatch(renderer.html('#calendar'), /today-class/);
assert.equal(renderer.text('#reminder-count'), 1);

renderer.init(data, { mode: 'week', showCompleted: false, filter: 'exam' });
renderer.draw();
assert.equal(renderer.text('#view-count'), '1 待办 · 0 已完成');
assert.equal(renderer.text('#today-count'), 2);
assert.equal(renderer.text('#summary-period'), '本周');
assert.equal(renderer.text('#summary-count'), 3);
assert.equal(renderer.text('#summary-done'), 1);
assert.equal(renderer.text('#summary-rate-value'), 33);
assert.equal(renderer.text('#summary-hours'), 2);

const eightCategories = categories.concat(Array.from({ length: 5 }, (_, index) => ({
  ...categories[0], id: `extra-${index}`, name: `Extra ${index}`,
})));
const categoryIdsIn = selector => Array.from(renderer.html(selector).matchAll(/data-category="([^"]+)"/g), ([, id]) => id);
for (const [count, categoriesExpanded, sidebarCount] of [[7, false, 7], [7, true, 7], [8, false, 6], [8, true, 8]]) {
  const sample = eightCategories.slice(0, count);
  renderer.init({ ...data, categories: sample }, { categoriesExpanded });
  renderer.draw();
  assert.deepEqual(categoryIdsIn('#categories'), sample.slice(0, sidebarCount).map(c => c.id));
  assert.deepEqual(categoryIdsIn('#category-popover'), sample.slice(sidebarCount).map(c => c.id));
}

if (process.argv[2]) {
  // v1.4.1 有意为周视图天列加 data-date（选中列联动定位用），对拍前从两边剥离，
  // 让 oracle 只守护「无意图」的回归。
  const normalize = html => String(html ?? '').replace(/(<div class="week-column") data-date="\d{4}-\d{2}-\d{2}"/g, '$1');
  const before = loadRenderer(path.resolve(process.argv[2]));
  const after = loadRenderer(rendererPath);
  for (const options of [
    { mode: 'four' }, { mode: 'week' }, { mode: 'agenda' }, { mode: 'list' },
    { mode: 'board' }, { mode: 'matrix' }, { view: 'today' }, { view: 'done' },
    { view: 'inbox' }, { mode: 'week', filter: 'exam', showCompleted: false },
    { mode: 'list', anchor: '2026-12-14' },
  ]) {
    for (const engine of [before, after]) {
      engine.init(data, options);
      engine.draw();
    }
    for (const selector of ['#calendar', '#categories', '#day-panel']) {
      assert.equal(normalize(after.html(selector)), normalize(before.html(selector)), JSON.stringify({ options, selector }));
    }
    for (const selector of ['#today-count', '#reminder-count', '#view-count']) {
      assert.equal(after.text(selector), before.text(selector), JSON.stringify({ options, selector }));
    }
  }
  for (const count of [50, 800, 3000]) {
    const sample = Array.from({ length: count }, (_, i) => {
      const month = String(i % 12 + 1).padStart(2, '0');
      const day = String(i % 28 + 1).padStart(2, '0');
      return task('sample-' + i, '2026-' + month + '-' + day, categories[i % 3].id, i % 2 === 0);
    });
    const samples = new Map([[before, []], [after, []]]);
    for (const engine of samples.keys()) engine.init({ ...data, tasks: sample }, { mode: 'four' });
    for (let i = 0; i < 90; i++) {
      for (const [engine, times] of samples) {
        const started = performance.now();
        engine.draw();
        if (i >= 10) times.push(performance.now() - started);
      }
    }
    const [oldMs, newMs] = [...samples.values()].map(values => values.sort((a, b) => a - b)[40]);
    console.log(`${count} tasks: ${oldMs.toFixed(2)} ms → ${newMs.toFixed(2)} ms (${(oldMs / newMs).toFixed(2)}×)`);
  }
}
