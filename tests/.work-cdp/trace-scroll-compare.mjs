// 对比 trace：连续滚动时主线程长任务由什么构成（base vs will-change:scroll-position）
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
    if(performance.now()-t0>6000)break;
  }
  return true})()`;

async function traceKick(label) {
  const events = [];
  ws.onMessage(m => {
    if (m.method === 'Tracing.dataCollected') events.push(...m.params.value);
  });
  await cdpSend('Tracing.start', {
    traceConfig: {
      includedCategories: ['devtools.timeline'],
      excludedCategories: ['disabled-by-default-devtools.timeline.frame'],
    },
  });
  await sleep(300);
  await evalexpr(KICK);
  await sleep(500);
  await cdpSend('Tracing.end', {});
  await sleep(800);
  ws.onMessage(() => {});

  // 只统计主线程 renderer 完整事件（ph='X'，cat 含 devtools.timeline）
  const agg = new Map();
  for (const e of events) {
    if (e.ph !== 'X') continue;
    if (!String(e.cat || '').includes('devtools.timeline')) continue;
    if (e.name === 'FireAnimationFrame' || e.name === 'FunctionCall' || e.name === 'EventDispatch') continue;
    const a = agg.get(e.name) || { n: 0, total: 0, max: 0 };
    a.n++; a.total += e.dur || 0; a.max = Math.max(a.max, e.dur || 0);
    agg.set(e.name, a);
  }
  const rows = [...agg.entries()]
    .filter(([, a]) => a.total > 5000)
    .sort((x, y) => y[1].total - x[1].total)
    .slice(0, 12)
    .map(([name, a]) => `${name}: n=${a.n} total=${(a.total / 1000).toFixed(0)}ms max=${(a.max / 1000).toFixed(0)}ms`);
  console.log(`\n== ${label} ==`);
  console.log(rows.join('\n') || '(no event >5ms total)');
}

// trace1：base（无实验样式）
await traceKick('BASE 无提升');

// 注入 will-change 并 trace2
await evalexpr(`(()=>{let s=document.getElementById('perf-exp');if(!s){s=document.createElement('style');s.id='perf-exp';document.head.appendChild(s);}s.textContent='#calendar{will-change:scroll-position!important}';return true})()`);
await sleep(1500);
await traceKick('WILL-CHANGE scroll-position');

// 恢复
await evalexpr(`(()=>{document.getElementById('perf-exp')?.remove();return true})()`);
process.exit(0);
