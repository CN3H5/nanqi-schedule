// 落地后截图（清单视图原始状态）+ 深色主题快查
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
const fs = await import('node:fs');

await evalexpr(`(()=>{
  document.querySelector('.nav-item[data-view=calendar]')?.click();
  document.querySelector('.segmented [data-mode=list]')?.click();
  return true})()`);
await sleep(800);
const s1 = await cdpSend('Page.captureScreenshot', { format: 'png' });
fs.writeFileSync('shot-list-landed.png', Buffer.from(s1.data, 'base64'));
console.log('light landed screenshot saved');

// 深色主题切换 + 截图（验证暗色下卡片观感）
const theme = await evalexpr(`(async()=>{
  const api=window.nanqiAPI||window.qt?.bridge;
  if(api?.settings?.get){const s=await api.settings.get();return s?.settings?.theme||'none';}
  return 'no-api';
})()`);
console.log('theme api probe:', JSON.stringify(theme));
process.exit(0);
