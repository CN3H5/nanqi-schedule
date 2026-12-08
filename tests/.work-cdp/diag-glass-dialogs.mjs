// glass 主题下 editor vs categories 弹窗截图对比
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
console.log('[boot] ' + JSON.stringify(await evalexpr(`({state:typeof state!=='undefined'&&!!state})`)));

await cdpSend('Page.enable', {});
await cdpSend('Emulation.setDefaultBackgroundColorOverride', {});

// 切 glass 主题
await evalexpr(`(async()=>{await api.settings({theme:'glass'});return true})()`);
await sleep(1500);
console.log('[theme] ' + JSON.stringify(await evalexpr(`document.documentElement.dataset.theme`)));

const shot = async name => {
  const r = await cdpSend('Page.captureScreenshot', { format: 'png' });
  writeFileSync('D:/文档/Deepseek Harness工作区/自研项目/nanqi-schedule-main/tests/.work-cdp/' + name + '.png', Buffer.from(r.data, 'base64'));
  console.log('[shot] ' + name + ' saved');
};

await shot('glass-base');

// editor
await evalexpr(`(()=>{document.querySelector('[data-action=new]').click();return true})()`);
await sleep(900);
console.log('[editor open] ' + JSON.stringify(await evalexpr(`document.querySelector('#editor').open`)));
await shot('glass-editor');

// 关 editor 开 categories
await evalexpr(`(()=>{document.querySelector('#editor .close-dialog').click();return true})()`);
await sleep(600);
await evalexpr(`(()=>{document.querySelector('#manage-categories').click();return true})()`);
await sleep(900);
console.log('[cats open] ' + JSON.stringify(await evalexpr(`({ed:document.querySelector('#editor').open,cats:document.querySelector('#categories-dialog').open})`)));
await shot('glass-categories');

// 中心裁剪等价性直接在页面里验证（模拟 harness 裁剪区域的内容差异）
console.log('[crop probe] ' + JSON.stringify(await evalexpr(`(()=>{
  const w=innerWidth,h=innerHeight,x=Math.floor(w/3),y=Math.floor(h/4),cw=Math.floor(w/3),ch=Math.floor(h/2);
  const dlg=document.querySelector('#categories-dialog');
  const r=dlg.getBoundingClientRect();
  return {viewport:{w,h},crop:{x,y,cw,ch},catsRect:{x:Math.round(r.x),y:Math.round(r.y),w:Math.round(r.width),h:Math.round(r.height)},
    cropIntersectsCats:r.x<w/3*2&&r.x+r.width>w/3&&r.y<h/4*1.5&&r.y+r.height>h/4};
})()`)));
process.exit(0);
