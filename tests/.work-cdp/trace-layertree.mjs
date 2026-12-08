// 用 LayerTree 域直接查看合成层树：是否存在巨型层（整列内容一层）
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

await evalexpr(`(()=>{
  document.querySelector('.nav-item[data-view=calendar]')?.click();
  document.querySelector('.segmented [data-mode=list]')?.click();
  const el=document.querySelector('#calendar');
  el.scrollTop=0;
  return true})()`);
await new Promise(r => setTimeout(r, 500));

await cdpSend('DOM.enable', {});
await cdpSend('LayerTree.enable', {});
await new Promise(r => setTimeout(r, 800));

// 滚到中部触发重光栅，再看层树
await evalexpr(`(()=>{const el=document.querySelector('#calendar');el.scrollTop=el.scrollHeight/3;return true})()`);
await new Promise(r => setTimeout(r, 1200));

const lt = await cdpSend('LayerTree.getLayerTree', {});
const layers = (lt.layers || []).map(l => ({
  id: l.layerId,
  node: l.backendNodeId,
  bounds: l.bounds,
  children: (l.childLayers || []).length,
  paints: l.paintCount,
  content: l.contentRect,
  scor: l.scrollOffset,
  wsc: l.debugLine ? undefined : undefined,
}));
console.log('layers:', layers.length);
for (const l of layers) {
  const b = l.bounds || {};
  const area = (b.width || 0) * (b.height || 0);
  console.log(`  layer ${l.id} node=${l.node} bounds=${b.width}x${b.height} paints=${l.paints} scrollOffset=${JSON.stringify(l.scor)} area=${(area / 1e6).toFixed(1)}Mpx`);
}

// 把大层映射回 DOM 节点名字
const bigs = layers.filter(l => (l.bounds?.width || 0) * (l.bounds?.height || 0) > 2e6);
for (const l of bigs.slice(0, 6)) {
  try {
    const nd = await cdpSend('DOM.describeNode', { backendNodeId: l.node });
    const n = nd.node;
    console.log(`BIG layer ${l.id} -> <${n.nodeName.toLowerCase()}${n.attributes ? ' ' + n.attributes.join(' ').slice(0, 120) : ''}>`);
  } catch (e) { console.log(`BIG layer ${l.id} -> describe failed: ${e.message.slice(0, 80)}`); }
}
process.exit(0);
