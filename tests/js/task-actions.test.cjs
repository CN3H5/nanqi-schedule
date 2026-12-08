const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function actions(beginTaskAction) {
  const window = { nanqi: {
    beginTaskAction,
    previewTaskAction() { throw new Error('Unexpected extra preview request'); },
    applyTaskAction() { throw new Error('Unexpected extra apply request'); },
  } };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../../assets/web/task-actions.js'), 'utf8'), { window });
  return window.NanqiTaskActions;
}

test('single completion and reopening each use one request and return the committed snapshot', async () => {
  const calls = [];
  const snapshot = { tasks: [{ id: 'one', done: true }] };
  const api = actions(async (...args) => { calls.push(args); return { snapshot }; });
  assert.equal(await api.act('one', 'complete'), snapshot);
  assert.equal(await api.act('one', 'reopen'), snapshot);
  assert.deepEqual(calls, [['one', 'complete'], ['one', 'reopen']]);
});

test('a pending click does not start a second mutation', async () => {
  let release;
  let requests = 0;
  const snapshot = { tasks: [] };
  const api = actions(() => { requests++; return new Promise(resolve => { release = resolve; }); });
  const first = api.act('one', 'complete');
  assert.equal(await api.act('one', 'complete'), null);
  release({ snapshot });
  assert.equal(await first, snapshot);
  assert.equal(requests, 1);
});

test('failed writes remain errors and release the click guard for retry', async () => {
  let requests = 0;
  const snapshot = { tasks: [] };
  const api = actions(async () => {
    if (++requests === 1) throw new Error('Write failed');
    return { snapshot };
  });
  await assert.rejects(api.act('one', 'complete'), /Write failed/);
  assert.equal(await api.act('one', 'complete'), snapshot);
  assert.equal(requests, 2);
});
