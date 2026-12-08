const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../assets/web/bridge.js'), 'utf8');

function connect(supportsCompact) {
  const calls = [];
  const callbacks = new Map();
  const timers = new Map();
  let count = 0;
  const backend = {
    invoke(name, args, done) { calls.push({ name, args, done }); },
    stateChanged: { connect: handler => callbacks.set('legacy', handler) },
    appError: { connect() {} },
  };
  if (supportsCompact) {
    backend.invokeCached = (name, args, nonce, done) => calls.push({ name, args, nonce, done });
    backend.stateReady = { connect: handler => callbacks.set('compact', handler) };
  }
  const qt = { webChannelTransport: {} };
  const window = { qt };
  vm.runInNewContext(source, {
    window, qt,
    QWebChannel: function (_transport, ready) { ready({ objects: { bridge: backend } }); },
    document: { getElementById: () => null, querySelector: () => null },
    setTimeout(callback) { timers.set(++count, callback); return count; },
    clearTimeout: timer => timers.delete(timer),
    crypto: require('node:crypto').webcrypto,
  });
  return { api: window.nanqi, calls, callbacks, timers };
}

async function run() {
  const { api, calls, callbacks, timers } = connect(true);
  const received = [];
  api.onState(snapshot => {
    received.push(snapshot.tasks[0].title);
    snapshot.tasks[0].title = 'listener edit';
  });
  const payload = title => JSON.stringify({ tasks: [{ title }] });
  const response = (serial, nestedSnapshot) => JSON.stringify({ ok: true, stateSerial: serial, nestedSnapshot });
  const first = api.saveTask({});
  const second = api.beginTaskAction('task', 'complete');
  await Promise.resolve();
  const [a, b] = calls;
  assert.notEqual(a.nonce, b.nonce);
  const emit = callbacks.get('compact');
  assert.equal(callbacks.has('legacy'), false);
  a.done(response('10'));
  emit('10', b.nonce, payload('wrong serial for second'));
  emit('11', b.nonce, payload('second'));
  b.done(response('11', true));
  emit('10', a.nonce, payload('first'));
  assert.equal((await first).tasks[0].title, 'first');
  assert.equal((await second).snapshot.tasks[0].title, 'second');
  assert.deepEqual(received, ['wrong serial for second', 'second', 'first']);
  assert.equal(timers.size, 0);

  const failure = api.saveTask({});
  await Promise.resolve();
  calls.at(-1).done(JSON.stringify({ ok: false, error: 'disk error' }));
  await assert.rejects(failure, /disk error/);
  assert.equal(timers.size, 0);
  const timeout = api.saveTask({});
  await Promise.resolve();
  const waiting = calls.at(-1);
  waiting.done(response('12'));
  timers.values().next().value();
  await assert.rejects(timeout, /应用通信超时/);
  emit('12', waiting.nonce, payload('late'));
  assert.equal(received.at(-1), 'late');
  assert.equal(timers.size, 0);

  const legacy = connect(false);
  const saved = legacy.api.saveTask({});
  await Promise.resolve();
  assert.equal(legacy.callbacks.has('legacy'), true);
  assert.equal(legacy.calls[0].nonce, undefined);
  legacy.calls[0].done(JSON.stringify({ ok: true, value: { saved: true } }));
  assert.equal((await saved).saved, true);
}

run().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
