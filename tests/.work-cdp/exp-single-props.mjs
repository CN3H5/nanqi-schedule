// 单属性定位：.list-view 的 bg / border / radius 各自贡献多少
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
await sleep(400);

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
  return { label, per, maxGap: r.maxGap };
}

// 交错两轮：base → bg → border → radius → 全剥离 → base
const seq = ['base', 'bg-only', 'border-only', 'radius-only', 'all-stripped', 'base2'];
const cssMap = {
  base: '',
  'bg-only': '.list-view{background:none!important}',
  'border-only': '.list-view{border:none!important}',
  'radius-only': '.list-view{border-radius:0!important}',
  'all-stripped': '.list-view{background:none!important;border:none!important;box-shadow:none!important;border-radius:0!important}',
};
const out = {};
for (const key of seq) {
  await setExp(cssMap[key]);
  await sleep(900);
  out[key] = await kick(key);
}
await setExp('');
await evalexpr(`(()=>{document.getElementById('perf-exp')?.remove();return true})()`);
console.log('[result]', JSON.stringify(out));

// 截图：容器剥离态 vs 原始态（视觉对比）
await setExp('');
await sleep(600);
const shot1 = await cdpSend('Page.captureScreenshot', { format: 'png' });
const fs = await import('node:fs');
fs.writeFileSync('shot-list-original.png', Buffer.from(shot1.data, 'base64'));
await setExp(cssMap['all-stripped']);
await sleep(600);
const shot2 = await cdpSend('Page.captureScreenshot', { format: 'png' });
fs.writeFileSync('shot-list-stripped.png', Buffer.from(shot2.data, 'base64'));
await setExp('');
await sleep(300);
console.log('screenshots saved');
process.exit(0);
