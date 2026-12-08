// 交错 A/B：容器 vs 组标题 vs 行；控制电池漂移（每组重测 base）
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
await sleep(300);

const KICK = `(async()=>{
  const el=document.querySelector('#calendar');
  el.scrollTop=0;
  let frames=0,maxGap=0,last=performance.now();
  const t0=performance.now();
  for(;;){
    await new Promise(r=>requestAnimationFrame(r));
    const gap=performance.now()-last;if(gap>maxGap)maxGap=gap;last=performance.now();frames++;
    el.scrollTop+=el.clientHeight*0.55;
    if(el.scrollTop+el.clientHeight>=el.scrollHeight-2)break;
    if(performance.now()-t0>6000)return{ms:Math.round(performance.now()-t0),frames,maxGap:Math.round(maxGap),timeout:true};
  }
  return{ms:Math.round(performance.now()-t0),frames,maxGap:Math.round(maxGap)};
})()`;

function setExp(css) {
  return evalexpr(`(()=>{let s=document.getElementById('perf-exp');if(!s){s=document.createElement('style');s.id='perf-exp';document.head.appendChild(s);}s.textContent=${JSON.stringify(css)};return true})()`);
}
async function kick(label) {
  const r = await evalexpr(KICK);
  const per = Math.round(r.ms / Math.max(1, r.frames));
  console.log(`[${label}] ${r.ms}ms ${r.frames}f ${per}ms/f maxGap ${r.maxGap}${r.timeout ? ' TIMEOUT' : ''}`);
  return r;
}

async function round(roundNo) {
  const seq = [
    ['base', ''],
    ['listview-hidden', '.list-view{visibility:hidden!important}'],
    ['rows-hidden', '.task-row{visibility:hidden!important}'],
    ['grouptitles-hidden', '.list-group-title{visibility:hidden!important}'],
    ['container-stripped', '.list-view{background:none!important;border:none!important;box-shadow:none!important;border-radius:0!important}'],
    ['per-group-contain', '.list-day-group{contain:layout style paint!important}'],
  ];
  const out = {};
  for (const [label, css] of seq) {
    await setExp(css);
    await sleep(900);
    out[label] = await kick(`r${roundNo}:${label}`);
  }
  return out;
}

const r1 = await round(1);
const r2 = await round(2);
await setExp('');
await evalexpr(`(()=>{document.getElementById('perf-exp')?.remove();return true})()`);

console.log('\n== 汇总（两轮，ms/f）==');
for (const k of Object.keys(r1)) {
  const f = x => Math.round(x.ms / Math.max(1, x.frames));
  console.log(`  ${k}: r1=${f(r1[k])}ms/f r2=${f(r2[k])}ms/f`);
}
process.exit(0);
