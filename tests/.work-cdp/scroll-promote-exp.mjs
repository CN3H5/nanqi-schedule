// CDP 活体实验：#calendar 连续滚动 → will-change:scroll-position 提升合成层 A/B
const { pathToFileURL } = await import('node:url');
const cdpmod = await import(pathToFileURL('D:/文档/Deepseek Harness工作区/自研项目/nanqi-schedule-main/tests/.work-cdp/cdp-ws.mjs').href);

const targets = await cdpmod.listTargets(9777);
const page = targets.find(t => t.type === 'page');
if (!page) throw new Error('no page target: ' + JSON.stringify(targets.map(t => t.type)));
const ws = new cdpmod.WS();
const u = new URL(page.webSocketDebuggerUrl);
await ws.connect(Number(u.port || 9777), u.pathname + (u.search || ''));

async function cdpSend(method, params) {
  const msg = await ws.send({ method, params });
  if (msg.error) throw new Error(method + ': ' + JSON.stringify(msg.error));
  return msg.result;
}
// 直连页面 socket：无需 attachToTarget，命令自动路由到该页面
async function evalexpr(expr) {
  const r = await cdpSend('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error('page exc: ' + JSON.stringify(r.exceptionDetails.exception?.description || r.exceptionDetails).slice(0, 400));
  return r.result.value;
}

// 切到 日历·清单 视图 + 基线信息 + 长任务观察器
const sanity = await evalexpr(`(()=>{
  if(!window.__lt2){window.__lt2=[];new PerformanceObserver(l=>{for(const e of l.getEntries())window.__lt2.push([Math.round(e.startTime),Math.round(e.duration)])}).observe({entryTypes:['longtask']});}
  document.querySelector('.nav-item[data-view=calendar]')?.click();
  document.querySelector('.segmented [data-mode=list]')?.click();
  const cal=document.querySelector('#calendar');
  return {calCls:cal.className,clientH:cal.clientHeight,scrollH:cal.scrollHeight,mode:document.querySelector('.segmented .active')?.textContent,software:document.documentElement.classList.contains('software')};
})()`);
console.log('[sanity]', JSON.stringify(sanity));

// 连续滚动 kick（与探针 scroll-pass 同形）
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

async function runKick(label) {
  const r = await evalexpr(KICK);
  const lt = await evalexpr(`(()=>{const tail=window.__lt2.slice(-6);window.__lt2.length=0;return tail})()`);
  console.log(`[${label}]`, JSON.stringify(r), 'longtasks:', JSON.stringify(lt));
  return r;
}

const sleep = ms => new Promise(r => setTimeout(r, ms));

// exp0：基线（当前状态，极光修复已生效但未做滚动层提升）
const base = await runKick('base');

// exp1：will-change:scroll-position
await evalexpr(`(()=>{let s=document.getElementById('perf-exp');if(!s){s=document.createElement('style');s.id='perf-exp';document.head.appendChild(s);}s.textContent='#calendar{will-change:scroll-position!important}';return true})()`);
await sleep(1500);
const wc = await runKick('will-change-scroll-position');

// exp2：translateZ(0) 强制提升
await evalexpr(`(()=>{document.getElementById('perf-exp').textContent='#calendar{transform:translateZ(0)!important}';return true})()`);
await sleep(1500);
const tz = await runKick('translateZ0');

// 收尾：移除实验样式
await evalexpr(`(()=>{document.getElementById('perf-exp')?.remove();return true})()`);

console.log('[result]', JSON.stringify({ base, wc, tz }));
process.exit(0);
