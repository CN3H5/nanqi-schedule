// 开关旋钮视觉验证：translateX 改造后位置必须与 left 版本一致
import { pathToFileURL } from 'node:url';
import { writeFileSync } from 'node:fs';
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
  } catch (e) { /* retry */ }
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

await sleep(105000);

const geom = await evalexpr(`(()=>{
  const t=document.querySelector('#setting-sound');
  t.click();
  const after=t.querySelector ? null : null;
  const st=getComputedStyle(t,':after');
  const r=t.getBoundingClientRect();
  return {checked:t.checked, left:st.left, transform:st.transform,
          trackW:r.width, transition:st.transition};
})()`);
console.log('[toggle checked] ' + JSON.stringify(geom));

await evalexpr(`(()=>{document.querySelector('#settings-button').click();return true})()`);
await sleep(700);
const shot1 = await cdpSend('Page.captureScreenshot', { format: 'png' });
writeFileSync('D:/文档/Deepseek Harness工作区/自研项目/nanqi-schedule-main/tests/.work-cdp/toggle-checked.png', Buffer.from(shot1.data, 'base64'));
console.log('[shot] settings open saved');

// 关掉（顺带再验一次关闭），切回 unchecked 再截图
await evalexpr(`(()=>{document.querySelector('#settings-close').click();return true})()`);
await sleep(400);
console.log('[closed] ' + JSON.stringify(await evalexpr(`!document.querySelector('#settings-dialog').open`)));
await evalexpr(`(()=>{document.querySelector('#setting-sound').click();document.querySelector('#settings-button').click();return true})()`);
await sleep(700);
const shot2 = await cdpSend('Page.captureScreenshot', { format: 'png' });
writeFileSync('D:/文档/Deepseek Harness工作区/自研项目/nanqi-schedule-main/tests/.work-cdp/toggle-unchecked.png', Buffer.from(shot2.data, 'base64'));
console.log('[shot] unchecked saved');
const geom2 = await evalexpr(`(()=>{const st=getComputedStyle(document.querySelector('#setting-sound'),':after');return {checked:document.querySelector('#setting-sound').checked,left:st.left,transform:st.transform}})()`);
console.log('[toggle unchecked] ' + JSON.stringify(geom2));
process.exit(0);
