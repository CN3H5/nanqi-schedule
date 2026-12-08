// 行内二分：title/meta/tag/check 哪部分绘制贵 + 层提升变体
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
  console.log(`[${label}]`, JSON.stringify(r));
  return r;
}

const variants = [
  ['base', ''],
  ['rows hidden', '.task-row{visibility:hidden!important}'],
  ['titles hidden', '.task-info strong{visibility:hidden!important}'],
  ['meta p hidden', '.task-info p{visibility:hidden!important}'],
  ['tags hidden', '.task-row .tag{visibility:hidden!important}'],
  ['check buttons hidden', '.task-check{visibility:hidden!important}'],
  ['text transparent', '.task-info,.task-info *{color:transparent!important}'],
  ['list will-change transform', '.list-view{will-change:transform!important}'],
  ['no transitions', '*{transition:none!important;animation:none!important}'],
];

const out = {};
for (const [label, css] of variants) {
  await setExp(css);
  await sleep(1000);
  out[label] = await kick(label);
}
await setExp('');
await evalexpr(`(()=>{document.getElementById('perf-exp')?.remove();return true})()`);
console.log('[result]', JSON.stringify(out));
process.exit(0);
