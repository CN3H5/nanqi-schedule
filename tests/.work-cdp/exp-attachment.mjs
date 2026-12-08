// 验证：body::before 的 background-attachment:fixed 是否为每帧全量重光栅元凶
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

await sleep(300);
const base = await kick('base (attachment:fixed)');

// expA：把 ::before 的 attachment 改成 scroll（元素本身 position:fixed，视觉不变）
await setExp('body:has(.shell)::before{background-attachment:scroll!important}');
await sleep(1200);
const a = await kick('attachment:scroll');

// expB：整个极光层隐藏（上界参考）
await setExp('body:has(.shell)::before{display:none!important}');
await sleep(1200);
const b = await kick('no-aurora (display:none)');

// expC：极光恢复但 attachment 沿用 scroll 再确认一次（排除顺序效应）
await setExp('body:has(.shell)::before{display:block!important;background-attachment:scroll!important}');
await sleep(1200);
const c = await kick('aurora + scroll again');

await setExp('');
await evalexpr(`(()=>{document.getElementById('perf-exp')?.remove();return true})()`);
console.log('[result]', JSON.stringify({ base, a, b, c }));
process.exit(0);
