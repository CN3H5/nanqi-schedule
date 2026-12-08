// settings 关闭失败定向诊断：读全局词法变量 + 手动触发 requestSettingsClose
import { pathToFileURL } from 'node:url';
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
  if (r.exceptionDetails) return { __pageError: String(r.exceptionDetails.exception?.description || r.exceptionDetails).slice(0, 300) };
  return r.result.value;
}
const sleep = ms => new Promise(r => setTimeout(r, ms));

console.log('[state] ' + JSON.stringify(await evalexpr(`({
  dlgOpen: document.querySelector('#settings-dialog')?.open,
  busy: typeof settingsBusy!=='undefined'?settingsBusy:'<unreachable>',
  saved: typeof settingsSaved!=='undefined'?!!settingsSaved:'<unreachable>',
  quitAfter: typeof settingsQuitAfterClose!=='undefined'?settingsQuitAfterClose:'<unreachable>',
  changes: typeof settingsChanges!=='undefined'?Object.keys(settingsChanges()):'<unreachable>',
  closeN: document.querySelectorAll('#settings-close').length,
  closeType: typeof document.querySelector('#settings-close')?.onclick,
  closeDisabled: document.querySelector('#settings-close')?.disabled,
  closeId: document.querySelector('#settings-close')?.id,
  closeTag: document.querySelector('#settings-close')?.tagName,
  closeInDialog: !!document.querySelector('#settings-close')?.closest('#settings-dialog'),
})`)));

console.log('[manual click #settings-close] ' + JSON.stringify(await evalexpr(`(()=>{
  const c=document.querySelector('#settings-close');
  c.click();
  return {afterClick:{dlgOpen:document.querySelector('#settings-dialog').open,
    closeDlgOpen:document.querySelector('#settings-close-dialog')?.open||false}};
})()`)));
await sleep(600);
console.log('[after 600ms] ' + JSON.stringify(await evalexpr(`({
  dlgOpen: document.querySelector('#settings-dialog').open,
  closeDlgOpen: document.querySelector('#settings-close-dialog')?.open||false,
  busy: typeof settingsBusy!=='undefined'?settingsBusy:'<unreachable>',
})`)));

// 如果还开着：直接调用 requestSettingsClose()
const still = await evalexpr(`document.querySelector('#settings-dialog').open`);
if (still) {
  console.log('[invoke requestSettingsClose()] ' + JSON.stringify(await evalexpr(`(()=>{
    const before=document.querySelector('#settings-dialog').open;
    let threw=null;
    try{requestSettingsClose();}catch(e){threw=String(e&&e.message||e);}
    return {before,after:document.querySelector('#settings-dialog').open,threw,
      closeDlgOpen:document.querySelector('#settings-close-dialog')?.open||false};
  })()`)));
  await sleep(400);
  console.log('[after invoke] ' + JSON.stringify(await evalexpr(`({
    dlgOpen: document.querySelector('#settings-dialog').open,
    closeDlgOpen: document.querySelector('#settings-close-dialog')?.open||false,
    busy: typeof settingsBusy!=='undefined'?settingsBusy:'<unreachable>',
  })`)));
}
process.exit(0);
