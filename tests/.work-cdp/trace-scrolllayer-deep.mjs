// ScrollLayer 深挖：扩展分类 + 线程归属 + 子事件（含 disabled-by-default）
const { pathToFileURL } = await import('node:url');
const cdpmod = await import(pathToFileURL('D:/文档/Deepseek Harness工作区/自研项目/nanqi-schedule-main/tests/.work-cdp/cdp-ws.mjs').href);

const targets = await cdpmod.listTargets(9777);
const page = targets.find(t => t.type === 'page');
const ws = new cdpmod.WS();
const u = new URL(page.webSocketDebuggerUrl);
await ws.connect(Number(u.port || 9777), u.pathname + (u.search || ''));

async function cdpSend(method, params) {
  const msg = await ws.send({ method, params });
  if (msg.error) throw new Error(method + ': ' + JSON.stringify(msg.error));
  return msg.result;
}
async function evalexpr(expr) {
  const r = await cdpSend('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error('page exc: ' + JSON.stringify(r.exceptionDetails.exception?.description || r.exceptionDetails).slice(0, 300));
  return r.result.value;
}
const sleep = ms => new Promise(r => setTimeout(r, ms));

await evalexpr(`(()=>{
  document.querySelector('.nav-item[data-view=calendar]')?.click();
  document.querySelector('.segmented [data-mode=list]')?.click();
  return true})()`);

const KICK = `(async()=>{
  const el=document.querySelector('#calendar');
  el.scrollTop=0;
  const t0=performance.now();
  for(;;){
    await new Promise(r=>requestAnimationFrame(r));
    el.scrollTop+=el.clientHeight*0.55;
    if(el.scrollTop+el.clientHeight>=el.scrollHeight-2)break;
    if(performance.now()-t0>5000)break;
  }
  return true})()`;

const events = [];
ws.onMessage(m => {
  if (m.method === 'Tracing.dataCollected') events.push(...m.params.value);
});
await cdpSend('Tracing.start', {
  traceConfig: {
    includedCategories: [
      'devtools.timeline',
      'disabled-by-default-devtools.timeline',
      'disabled-by-default-devtools.timeline.frame',
    ],
  },
});
await sleep(300);
await evalexpr(KICK);
await sleep(500);
await cdpSend('Tracing.end', {});
await sleep(1000);
ws.onMessage(() => {});

const xs = events.filter(e => e.ph === 'X');
xs.sort((a, b) => a.ts - b.ts);
console.log('total X events:', xs.length);

let big = null;
for (const e of xs) if (e.name === 'ScrollLayer' && (!big || (e.dur || 0) > big.dur)) big = e;
if (!big) { console.log('no ScrollLayer'); process.exit(0); }
console.log(`largest ScrollLayer: dur=${(big.dur / 1000).toFixed(0)}ms tid=${big.tid} pid=${big.pid} cat=${big.cat}`);
const end = big.ts + big.dur;
const inner = xs.filter(e => e !== big && e.ts >= big.ts && e.ts + (e.dur || 0) <= end && e.pid === big.pid);
const agg = new Map();
for (const e of inner) {
  const key = `${e.name} [tid=${e.tid}]`;
  const a = agg.get(key) || { n: 0, total: 0, max: 0 };
  a.n++; a.total += e.dur || 0; a.max = Math.max(a.max, e.dur || 0);
  agg.set(key, a);
}
let covered = 0;
const rows = [...agg.entries()].sort((x, y) => y[1].total - x[1].total).slice(0, 18);
for (const [name, a] of rows) {
  covered += a.total;
  console.log(`  ${name}: n=${a.n} total=${(a.total / 1000).toFixed(1)}ms max=${(a.max / 1000).toFixed(1)}ms`);
}
console.log(`covered: ${(covered / 1000).toFixed(1)}ms / ${(big.dur / 1000).toFixed(0)}ms`);

// 全 trace 各 tid 的事件分布（确认 ScrollLayer 在哪个线程）
const tidAgg = new Map();
for (const e of xs) {
  const k = e.tid;
  const a = tidAgg.get(k) || { n: 0, total: 0 };
  a.n++; a.total += e.dur || 0;
  tidAgg.set(k, a);
}
console.log('\ntid distribution:');
for (const [tid, a] of [...tidAgg.entries()].sort((x, y) => y[1].total - x[1].total).slice(0, 6)) {
  const names = new Map();
  for (const e of xs) if (e.tid === tid) names.set(e.name, (names.get(e.name) || 0) + (e.dur || 0));
  const top = [...names.entries()].sort((m, n) => n[1] - m[1]).slice(0, 4).map(([nm, t]) => `${nm}:${(t / 1000).toFixed(0)}ms`).join(', ');
  console.log(`  tid=${tid}: n=${a.n} total=${(a.total / 1000).toFixed(0)}ms | ${top}`);
}
process.exit(0);
