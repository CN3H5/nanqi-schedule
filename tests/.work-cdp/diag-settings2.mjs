// settings 无样本复现：boot 态快照 → 仪器注入 → 与 ui_perf_probe.py 同序全套电池 → settings ×5
// 目标：判定 handler 是否运行、open 属性是否翻转过、哪个函数抛异常（若有）
import { pathToFileURL } from 'node:url';
const cdpmod = await import(pathToFileURL('D:/文档/Deepseek Harness工作区/自研项目/nanqi-schedule-main/tests/.work-cdp/cdp-ws.mjs').href);

let ws = null, page = null;
for (let i = 0; i < 30; i++) {
  try {
    const targets = await cdpmod.listTargets(9777);
    page = targets.find(t => t.type === 'page');
    if (page) {
      ws = new cdpmod.WS();
      const u = new URL(page.webSocketDebuggerUrl);
      await ws.connect(Number(u.port || 9777), u.pathname + (u.search || ''));
      break;
    }
  } catch (e) { /* probe not up yet */ }
  await new Promise(r => setTimeout(r, 2000));
}
if (!ws) { console.log('FAIL: no CDP target on 9777'); process.exit(1); }

async function cdpSend(method, params) {
  const msg = await ws.send({ method, params });
  if (msg.error) throw new Error(method + ': ' + JSON.stringify(msg.error));
  return msg.result;
}
async function evalexpr(expr, timeoutMs) {
  const r = await cdpSend('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error('page exc: ' + JSON.stringify(r.exceptionDetails.exception?.description || r.exceptionDetails).slice(0, 400));
  return r.result.value;
}
const sleep = ms => new Promise(r => setTimeout(r, ms));

// 等后台更新链收尾（套件在 interact 前也等它）；QUICK=1 跳过（bg 已收尾的探针）
if (!process.env.QUICK) {
  console.log('[*] waiting 105s for bg chain to settle ...');
  await sleep(105000);
}

// ── boot 态快照 ──
const boot = await evalexpr(`({
  state: typeof state!=='undefined'&&!!state,
  settingsTheme: state?.settings?.theme,
  softwareMode: document.documentElement.classList.contains('software'),
  dialogs: [...document.querySelectorAll('dialog')].map(d=>d.id+(d.open?':OPEN':'')),
  btnDisabled: document.querySelector('#settings-button')?.disabled,
  btnOnclick: typeof document.querySelector('#settings-button')?.onclick,
  globalFns: {lf:typeof window.loadSettingsForm, ss:typeof window.syncSettings, od:typeof window.openDialog},
})`);
console.log('[boot] ' + JSON.stringify(boot));
if (!boot.globalFns.lf || boot.globalFns.lf === 'undefined') {
  console.log('!! loadSettingsForm not on window (module scope?) — function-level wraps unavailable, relying on showModal/MutationObserver/onclick');
}

// ── 仪器注入 ──
const instr = await evalexpr(`(()=>{
  if(window.__diag){
    for(const d of document.querySelectorAll('dialog')){if(Object.prototype.hasOwnProperty.call(d,'showModal'))delete d.showModal;}
    window.__diag={btnRan:0,ev:[],errs:[],openFlips:[],calls:{lf:0,ss:0,od:0,show:0},throws:{}};
    return {repaired:true};
  }
  window.__diag={btnRan:0,ev:[],errs:[],openFlips:[],calls:{lf:0,ss:0,od:0,show:0},throws:{}};
  window.addEventListener('error',e=>__diag.errs.push('err:'+String(e.message).slice(0,140)));
  window.addEventListener('unhandledrejection',e=>__diag.errs.push('rej:'+String(e.reason&&e.reason.message||e.reason).slice(0,140)));
  const t=n=>__diag.ev.push(n+'@'+Math.round(performance.now()));
  if(typeof window.loadSettingsForm==='function'){const o=window.loadSettingsForm;
    window.loadSettingsForm=(...a)=>{__diag.calls.lf++;try{return o(...a)}catch(e){(__diag.throws.lf=__diag.throws.lf||[]).push(String(e&&e.message||e));t('lf-THROW');throw e}};}
  if(typeof window.syncSettings==='function'){const o=window.syncSettings;
    window.syncSettings=(...a)=>{__diag.calls.ss++;try{return o(...a)}catch(e){(__diag.throws.ss=__diag.throws.ss||[]).push(String(e&&e.message||e));t('ss-THROW');throw e}};}
  if(typeof window.openDialog==='function'){const o=window.openDialog;
    window.openDialog=(el,...a)=>{__diag.calls.od++;t('od:'+(el&&el.id));try{return o(el,...a)}catch(e){(__diag.throws.od=__diag.throws.od||[]).push(String(e&&e.message||e));t('od-THROW');throw e}};}
  for(const d of document.querySelectorAll('dialog')){
    d.showModal=function(){__diag.calls.show++;t('showModal:'+this.id);
      try{HTMLDialogElement.prototype.showModal.call(this);t('show-ok:'+this.id+' open='+this.open)}
      catch(e){(__diag.throws.show=__diag.throws.show||[]).push(this.id+': '+String(e&&e.message||e));t('show-THROW:'+this.id+':'+e.name);throw e}};
    new MutationObserver(()=>{__diag.openFlips.push(d.id+' open='+d.open+'@'+Math.round(performance.now()))}).observe(d,{attributes:true,attributeFilter:['open']});
  }
  const btn=document.querySelector('#settings-button');
  const oc=btn.onclick;
  btn.onclick=function(...a){__diag.btnRan++;t('settings-btn-click');return oc.apply(this,a)};
  return {wrapped:true, btnHadHandler:typeof oc==='function'};
})()`);
console.log('[instr] ' + JSON.stringify(instr));

// ── 电池（与 ui_perf_probe.py interact 相位同序同 JS）──
const NAV = v => `(async()=>{
  const b=document.querySelector('.nav-item[data-view="${v}"]');
  const t=performance.now();b.click();
  for(;;){await new Promise(r=>requestAnimationFrame(r));
    if(b.classList.contains('active')&&document.querySelector('#page-title').textContent.length>0)break;
    if(performance.now()-t>5000)return -1;}
  return Math.round(performance.now()-t);})()`;
const MODE = m => `(async()=>{
  const b=document.querySelector('.segmented [data-mode="${m}"]');
  const t=performance.now();b.click();
  for(;;){await new Promise(r=>requestAnimationFrame(r));if(b.classList.contains('active'))break;
    if(performance.now()-t>5000)return -1;}
  return Math.round(performance.now()-t);})()`;
const CHAIN = `(async()=>{
  const dlg=document.querySelector('#import-dialog'), ed=document.querySelector('#editor');
  let t=performance.now();document.querySelector('#import-anything').click();
  for(;;){await new Promise(r=>requestAnimationFrame(r));if(dlg.open)break;
    if(performance.now()-t>5000)return [-1];}
  const a=Math.round(performance.now()-t);
  t=performance.now();dlg.querySelector('[data-import=manual]').click();
  for(;;){await new Promise(r=>requestAnimationFrame(r));if(ed.open&&!dlg.open)break;
    if(performance.now()-t>5000)return [-2];}
  const b=Math.round(performance.now()-t);
  t=performance.now();ed.querySelector('.close-dialog').click();
  for(;;){await new Promise(r=>requestAnimationFrame(r));if(!ed.open)break;
    if(performance.now()-t>5000)return [-3];}
  return [a,b,Math.round(performance.now()-t)];})()`;
const TOOLS = `(async()=>{
  const btn=document.querySelector('#tools-button'), panel=document.querySelector('#tools-panel');
  let t=performance.now();btn.click();
  for(;;){await new Promise(r=>requestAnimationFrame(r));if(!panel.hidden)break;
    if(performance.now()-t>4000)return -1;}
  const a=Math.round(performance.now()-t);
  t=performance.now();btn.click();
  for(;;){await new Promise(r=>requestAnimationFrame(r));if(panel.hidden)break;
    if(performance.now()-t>4000)return -2;}
  return [a,Math.round(performance.now()-t)];})()`;
const TOGGLE = `(async()=>{
  const all=document.querySelectorAll('#calendar .task-check');
  if(!all.length)return -1;
  const target=Array.from(all).find(c=>!c.classList.contains('checked'))||all[0];
  const id=target.getAttribute('data-toggle');
  let t=performance.now();target.click();
  for(;;){await new Promise(r=>requestAnimationFrame(r));
    const b=document.querySelector('[data-toggle="'+id+'"]');
    if(b&&b.classList.contains('checked'))break;
    if(performance.now()-t>5000)return -2;}
  const a=Math.round(performance.now()-t);
  t=performance.now();
  const fresh=document.querySelector('[data-toggle="'+id+'"]');
  if(!fresh)return -4;
  fresh.click();
  for(;;){await new Promise(r=>requestAnimationFrame(r));
    const b2=document.querySelector('[data-toggle="'+id+'"]');
    if(b2&&!b2.classList.contains('checked'))break;
    if(performance.now()-t>5000)return -3;}
  return [a,Math.round(performance.now()-t)];})()`;
const SEARCH = `(async()=>{
  const input=document.querySelector('#search'), row=document.querySelector('#search-row');
  const base=document.querySelectorAll('#calendar .task-check').length;
  if(!base)return -3;
  let t=performance.now();
  if(row.hidden){document.querySelector('#search-button').click();
    for(;;){await new Promise(r=>requestAnimationFrame(r));if(!row.hidden)break;}}
  input.value='perf-t';input.dispatchEvent(new Event('input',{bubbles:true}));
  for(;;){await new Promise(r=>requestAnimationFrame(r));
    const n=document.querySelectorAll('#calendar .task-check').length;
    if(n>0&&n<base)break;
    if(performance.now()-t>5000)return -1;}
  const a=Math.round(performance.now()-t);
  t=performance.now();document.querySelector('#clear-search').click();
  for(;;){await new Promise(r=>requestAnimationFrame(r));
    if(document.querySelectorAll('#calendar .task-check').length===base)break;
    if(performance.now()-t>5000)return -2;}
  return [a,Math.round(performance.now()-t)];})()`;
const SCROLL = `(async()=>{const el=document.querySelector('#calendar');
  el.scrollTop=0;let frames=0,maxGap=0,last=performance.now();
  const t0=performance.now();
  for(;;){await new Promise(r=>requestAnimationFrame(r));const gap=performance.now()-last;
    if(gap>maxGap)maxGap=gap;last=performance.now();frames++;
    el.scrollTop+=el.clientHeight*0.55;
    if(el.scrollTop+el.clientHeight>=el.scrollHeight-2)break;
    if(performance.now()-t0>6000)return -1;}
  return {ms:Math.round(performance.now()-t0),frames,maxGap:Math.round(maxGap)};})()`;
// settings：与套件同构 + 快照/诊断
const SETTINGS = `(async()=>{
  const dlg=document.querySelector('#settings-dialog');
  const btn=document.querySelector('#settings-button');
  const snap=()=>({dlgOpen:dlg.open,btnDisabled:btn.disabled,btnRan:__diag.btnRan,
    openDialogs:[...document.querySelectorAll('dialog[open]')].map(d=>d.id)});
  const pre=snap();
  let t=performance.now();btn.click();
  for(;;){await new Promise(r=>requestAnimationFrame(r));if(dlg.open)break;
    if(performance.now()-t>5000)return {pre,outcome:'timeout-open',waitMs:Math.round(performance.now()-t),
      post:snap(),evTail:__diag.ev.slice(-14),errs:__diag.errs.slice(),openFlips:__diag.openFlips.slice(-14),throws:__diag.throws};}
  const a=Math.round(performance.now()-t);
  t=performance.now();document.querySelector('#settings-close').click();
  for(;;){await new Promise(r=>requestAnimationFrame(r));if(!dlg.open)break;
    if(performance.now()-t>5000)return {pre,outcome:'timeout-close',openMs:a,waitMs:Math.round(performance.now()-t),
      post:snap(),evTail:__diag.ev.slice(-14),errs:__diag.errs.slice(),openFlips:__diag.openFlips.slice(-14),throws:__diag.throws};}
  return {pre,outcome:'ok',openMs:a,closeMs:Math.round(performance.now()-t)};})()`;

let batteryFail = 0;
await evalexpr(`(()=>{document.querySelector('.nav-item[data-view=calendar]').click();return true})()`);
await sleep(500);

const navRes = {};
for (const v of ['today','inbox','done','calendar']) {
  navRes[v] = [];
  for (let i = 0; i < 3; i++) {
    const r = await evalexpr(NAV(v));
    navRes[v].push(r);
    if (r === -1) batteryFail++;
  }
  await sleep(300);
}
console.log('[battery nav] ' + JSON.stringify(navRes));

const modeRes = {};
for (const m of ['list','week','board','matrix','agenda']) {
  modeRes[m] = [];
  for (let i = 0; i < 2; i++) {
    const r = await evalexpr(MODE(m));
    modeRes[m].push(r);
    if (r === -1) batteryFail++;
  }
  await sleep(300);
}
console.log('[battery mode] ' + JSON.stringify(modeRes));

const chainRes = [];
for (let i = 0; i < 12; i++) {
  const r = await evalexpr(CHAIN);
  chainRes.push(r);
  if (Array.isArray(r) && (r.includes(-1) || r.includes(-2) || r.includes(-3))) batteryFail++;
}
console.log('[battery chain x12] ' + JSON.stringify(chainRes));
console.log('[battery chain diag] ' + JSON.stringify(await evalexpr(`({calls:__diag.calls,openFlips:__diag.openFlips.length,errs:__diag.errs})`)));
await sleep(500);

const toolsRes = [];
for (let i = 0; i < 10; i++) {
  const r = await evalexpr(TOOLS);
  toolsRes.push(r);
  if (typeof r === 'number') batteryFail++;
}
console.log('[battery tools x10] ' + JSON.stringify(toolsRes));

await evalexpr(`(()=>{const b=document.querySelector('.segmented [data-mode=list]');if(!b.classList.contains('active'))b.click();return true})()`);
await sleep(300);
const toggleRes = [];
for (let i = 0; i < 8; i++) {
  const r = await evalexpr(TOGGLE);
  toggleRes.push(r);
  if (typeof r === 'number') batteryFail++;
}
console.log('[battery toggles x8] ' + JSON.stringify(toggleRes));

const searchRes = [];
for (let i = 0; i < 3; i++) {
  const r = await evalexpr(SEARCH);
  searchRes.push(r);
  if (typeof r === 'number') batteryFail++;
}
console.log('[battery search x3] ' + JSON.stringify(searchRes));

const scrollRes = [];
for (let i = 0; i < 4; i++) {
  const r = await evalexpr(SCROLL, 0);
  scrollRes.push(r);
  if (r === -1) batteryFail++;
  await sleep(400);
}
console.log('[battery scroll x4] ' + JSON.stringify(scrollRes));

// ── settings ×5 ──
const settingsRes = [];
for (let i = 1; i <= 5; i++) {
  const r = await evalexpr(SETTINGS);
  settingsRes.push({ attempt: i, ...r });
  console.log('[settings #' + i + '] ' + JSON.stringify(r).slice(0, 700));
  await sleep(400);
}

// ── 总诊断 dump ──
const dump = await evalexpr(`({calls:__diag.calls,throws:__diag.throws,errs:__diag.errs,
  btnRan:__diag.btnRan,openFlips:__diag.openFlips,ev:__diag.ev.slice(-40)})`);
console.log('[diag dump] ' + JSON.stringify(dump));
console.log('[batteryFail] ' + batteryFail);
process.exit(0);
