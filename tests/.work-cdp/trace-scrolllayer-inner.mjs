// 分解最大的 ScrollLayer 事件：看它内部嵌套了什么工作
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
await cdpSend('Tracing.start', { traceConfig: { includedCategories: ['devtools.timeline'] } });
await sleep(300);
await evalexpr(KICK);
await sleep(500);
await cdpSend('Tracing.end', {});
await sleep(800);
ws.onMessage(() => {});

const xs = events.filter(e => e.ph === 'X' && String(e.cat || '').includes('devtools.timeline'));
xs.sort((a, b) => a.ts - b.ts);

// 找最大的 ScrollLayer
let big = null;
for (const e of xs) if (e.name === 'ScrollLayer' && (!big || (e.dur || 0) > big.dur)) big = e;
if (!big) { console.log('no ScrollLayer found'); process.exit(0); }
console.log(`largest ScrollLayer: ${(big.dur / 1000).toFixed(0)}ms @ts=${big.ts}`);

// 完全包含在它内部的事件，按总时长聚合
const agg = new Map();
for (const e of xs) {
  if (e === big) continue;
  if (e.ts >= big.ts && e.ts + (e.dur || 0) <= big.ts + big.dur) {
    const a = agg.get(e.name) || { n: 0, total: 0, max: 0 };
    a.n++; a.total += e.dur || 0; a.max = Math.max(a.max, e.dur || 0);
    agg.set(e.name, a);
  }
}
const rows = [...agg.entries()].sort((x, y) => y[1].total - x[1].total).slice(0, 15);
let covered = 0;
for (const [name, a] of rows) {
  covered += a.total;
  console.log(`  ${name}: n=${a.n} total=${(a.total / 1000).toFixed(1)}ms max=${(a.max / 1000).toFixed(1)}ms`);
}
console.log(`covered by children: ${(covered / 1000).toFixed(1)}ms / ${(big.dur / 1000).toFixed(0)}ms`);

// FunctionCall 细节：哪个 JS 在拖时间
const fns = xs.filter(e => e.name === 'FunctionCall' && e.ts >= big.ts && e.ts + (e.dur || 0) <= big.ts + big.dur)
  .sort((a, b) => (b.dur || 0) - (a.dur || 0)).slice(0, 6);
for (const f of fns) console.log(`  fn: ${(f.dur / 1000).toFixed(1)}ms ${f.args?.data || {} | JSON.stringify || ''} ${JSON.stringify(f.args?.data || {}).slice(0, 120)}`);

process.exit(0);
