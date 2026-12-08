// 验证 settings 关闭修复：套件形状 settings ×5（打开 → 不等 busy 立刻点关闭）
import { pathToFileURL } from 'node:url';
const cdpmod = await import(pathToFileURL('D:/文档/Deepseek Harness工作区/自研项目/nanqi-schedule-main/tests/.work-cdp/cdp-ws.mjs').href);

let ws = null;
for (let i = 0; i < 30; i++) {
  try {
    const targets = await cdpmod.listTargets(9777);
    const page = targets.find(t => t.type === 'page');
    if (page) {
      ws = new cdpmod.WS();
      const u = new URL(page.webSocketDebuggerUrl);
      await ws.connect(Number(u.port || 9777), u.pathname + (u.search || ''));
      break;
    }
  } catch (e) { /* not up yet */ }
  await new Promise(r => setTimeout(r, 2000));
}
if (!ws) { console.log('FAIL: no CDP target'); process.exit(1); }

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

// 等 boot + bg 链收尾（与套件条件一致）
console.log('[*] waiting 105s for bg chain to settle ...');
await sleep(105000);
console.log('[boot] ' + JSON.stringify(await evalexpr(`({state:typeof state!=='undefined'&&!!state,tasks:state?.tasks?.length,loadingFlag:typeof settingsLoading!=='undefined'})`)));

const SETTINGS = `(async()=>{
  const dlg=document.querySelector('#settings-dialog');
  let t=performance.now();document.querySelector('#settings-button').click();
  for(;;){await new Promise(r=>requestAnimationFrame(r));if(dlg.open)break;
    if(performance.now()-t>5000)return -1;}
  const a=Math.round(performance.now()-t);
  t=performance.now();document.querySelector('#settings-close').click();
  for(;;){await new Promise(r=>requestAnimationFrame(r));if(!dlg.open)break;
    if(performance.now()-t>5000)return -2;}
  return [a,Math.round(performance.now()-t)];})()`;

const results = [];
for (let i = 1; i <= 5; i++) {
  const r = await evalexpr(SETTINGS);
  results.push(r);
  await sleep(400);
}
const opens = results.filter(r => Array.isArray(r)).map(r => r[0]);
const closes = results.filter(r => Array.isArray(r)).map(r => r[1]);
const fails = results.filter(r => typeof r === 'number');
const med = a => a.length ? a.slice().sort((x, y) => x - y)[Math.floor(a.length / 2)] : null;
console.log('[settings x5] opens=' + JSON.stringify(results) + ' fail=' + fails.length);
console.log('[settings-fix] VERDICT: ' + (fails.length === 0
  ? 'PASS open med=' + med(opens) + 'ms close med=' + med(closes) + 'ms'
  : 'FAIL codes=' + JSON.stringify(fails)));
process.exit(0);
