const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const test = require('node:test');

test('glass keeps its frame during a resize burst and resamples at the final DPR', () => {
  let resize, observe, sequence = 0;
  const timers = new Map(), draws = [];
  const ctx = new Proxy({}, { get: () => () => ({addColorStop() {}}) });
  const host = {
    clientWidth: 200, clientHeight: 720, classList: {add() {}, remove() {}},
    getBoundingClientRect: () => ({left: 0, top: 0}), insertBefore() {},
  };
  const window = {
    innerWidth: 1100, innerHeight: 720, devicePixelRatio: 1,
    addEventListener(name, cb) { if (name === 'resize') resize = cb; },
    NanqiGlass: {
      makeMaterialV2: () => ({}),
      LiquidGlassWebGLV2: class {
        constructor(canvas) { this.canvas = canvas; }
        render() { draws.push([this.canvas.width, this.canvas.height]); }
      },
    },
  };
  const document = {
    documentElement: { dataset: {theme: 'glass'} },
    querySelector: sel => sel === '.sidebar' ? host : null,
    createElement: () => ({setAttribute() {}, getContext: () => ctx}),
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../assets/web/glass-material.js'), 'utf8'), {
    window, document,
    ResizeObserver: class { constructor(cb) { observe = cb; } observe() {} },
    MutationObserver: class { observe() {} },
    setTimeout(cb) { timers.set(++sequence, cb); return sequence; },
    clearTimeout(id) { timers.delete(id); },
  });
  function settle() {
    assert.equal(timers.size, 1);
    const [cb] = timers.values();
    timers.clear();
    cb();
  }
  observe();
  settle();
  assert.deepEqual(draws, [[278, 798]]);
  for (let i = 0; i < 80; ++i) {
    host.clientHeight = ++window.innerHeight;
    resize();
    observe();
  }
  assert.equal(draws.length, 1);
  window.devicePixelRatio = 1.5;
  settle();
  assert.deepEqual(draws[1], [417, 1317]);
  ++window.innerWidth;
  resize();
  settle();
  assert.equal(draws.length, 3);
});
