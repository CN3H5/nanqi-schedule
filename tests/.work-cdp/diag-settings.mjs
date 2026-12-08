// settings 复现诊断：boot 后立刻开 → 跑电池相位 → 再开；失败时抓异常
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
  if (r.exceptionDetails) throw new Error('page exc: ' + JSON.stringify(r.exceptionDetails.exception?.description || r.exceptionDetails).slice(0, 600));
  return r.result.value;
}
const sleep = ms => new Promise(r => setTimeout(r, ms));

await sleep(2500);

// 窗口置顶由探针负责（cdp-hold 模式已做），直接测
async function settingsProbe(label) {
  const r = await evalexpr(`(async()=>{
    const dlg=document.querySelector('#settings-dialog');
    let t=performance.now();
    let err='';
    try{document.querySelector('#settings-button').click();}
    catch(e){err='click threw: '+e.message;}
    for(;;){await new Promise(r=>requestAnimationFrame(r));if(dlg.open)break;
      if(performance.now()-t>4000)return{open:false,ms:Math.round(performance.now()-t),err};}
    return{open:true,ms:Math.round(performance.now()-t),err};
  })()`);
  console.log(`[${label}]`, JSON.stringify(r));
  if (r.open) {
    await evalexpr(`(()=>{const d=document.querySelector('#settings-dialog');if(d.open)d.querySelector('#settings-close')?.click();return !d.open})()`);
    await sleep(400);
  }
  return r;
}

await settingsProbe('boot 后立即');

// 复刻套件电池的关键相位（压缩版）
await evalexpr(`(async()=>{
  // 导入链 ×3
  for(let i=0;i<3;i++){
    document.querySelector('#import-button')?.click();
    await new Promise(r=>requestAnimationFrame(r));
    document.querySelector('#import-dialog')?.close();
  }
  // 切视图
  for(const v of ['today','inbox','done','calendar']){
    document.querySelector('.nav-item[data-view='+v+']')?.click();
    await new Promise(r=>requestAnimationFrame(r));
  }
  // 模式切换
  for(const m of ['list','week','board','matrix','agenda','list']){
    document.querySelector('.segmented [data-mode='+m+']')?.click();
    await new Promise(r=>requestAnimationFrame(r));
  }
  // toggle ×4
  const cals=document.querySelectorAll('#calendar .task-check');
  for(let i=0;i<4&&i<cals.length;i++){cals[i].click();await new Promise(r=>requestAnimationFrame(r));await new Promise(r=>requestAnimationFrame(r));}
  return true})()`);
await sleep(1000);
console.log('battery phases done');

await settingsProbe('电池后');

// 若失败：逐个组件诊断
const diag = await evalexpr(`(async()=>{
  const out={};
  try{loadSettingsForm();out.loadSettingsForm='ok';}catch(e){out.loadSettingsForm='THROW: '+e.message+' | '+(e.stack||'').split('\\n')[1];}
  try{syncSettings();out.syncSettings='ok';}catch(e){out.syncSettings='THROW: '+e.message;}
  try{out.btnExists=!!document.querySelector('#settings-button');}catch(e){out.btn='THROW';}
  try{const dlg=document.querySelector('#settings-dialog');out.dlgExists=!!dlg;out.dlgOpen=dlg?.open;}
  try{openDialog(document.querySelector('#settings-dialog'));out.openDialog='ok, open='+document.querySelector('#settings-dialog').open;}catch(e){out.openDialog='THROW: '+e.message;}
  try{out.stateSettings=JSON.stringify(state?.settings||null).slice(0,200);}catch(e){out.state='THROW: '+e.message;}
  return out;
})()`);
console.log('[diag]', JSON.stringify(diag, null, 1));
process.exit(0);
