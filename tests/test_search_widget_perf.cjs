const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

function source(name) { return fs.readFileSync(path.join(__dirname, '../assets/web', name), 'utf8'); }
function between(code, start, end) {
  const a = code.indexOf(start), b = code.indexOf(end, a + start.length);
  assert.ok(a >= 0 && b > a);
  return code.slice(a, b);
}

test('search keystrokes share row markup without leaking locate buttons or active tags', () => {
  const code = source('renderer.js');
  const state = {};
  const ctx = vm.createContext({ state, filter:null, tagFilter:null, query:'', anchor:0, mode:'list',
    frameCache:null, key:x=>x instanceof Date?'2026-12-15':String(x),
    add:(x,y)=>x+y, catList:()=>[], calls:0,
    tasks:Array.from({length: 1500}, (_, id) => ({id})),
  });
  vm.runInContext(between(code,'let snapshotCache;','function filtered(') +
    between(code,'function row(t,withDate){','function buildRow(') +
    'function buildRow(t,d){calls++;return [t.id,!!d,!!query,tagFilter].join("|");}',ctx);
  vm.runInContext('beginFrame();for(const t of tasks)row(t,false);endFrame();',ctx);
  assert.equal(ctx.calls,1500);
  for(const query of ['p','py','pyt','python','']) {
    ctx.query=query;
    vm.runInContext('beginFrame();for(const t of tasks)row(t,false);endFrame();',ctx);
  }
  assert.equal(ctx.calls,3000);
  assert.equal(vm.runInContext('beginFrame();row(tasks[0],false)',ctx),'0|false|false|');
  ctx.tagFilter='study';ctx.query='python';
  assert.equal(vm.runInContext('beginFrame();row(tasks[0],true)',ctx),'0|true|true|study');
  assert.equal(vm.runInContext('beginFrame();row(tasks[0],false)',ctx),'0|false|true|study');
  ctx.state={};
  vm.runInContext('beginFrame();row(tasks[0],false)',ctx);
  assert.equal(ctx.calls,3003);
});

test('weekly widget groups each task once and preserves date and task order', () => {
  const code=source('widget.js');
  let reads=0;
  const tasks=['0','1','2','3'].map((id,i)=>({id,get date(){reads++;return ['2026-12-15','2026-12-16','2026-12-15','2026-12-17'][i];}}));
  const ctx=vm.createContext({tasks,prefs:{mode:'week'},row:t=>'<b>'+t.id+'</b>',fmt:d=>d,parse:d=>new Date(d+'T12:00:00'),today:()=> '2026-12-15'});
  vm.runInContext(between(code,'function renderList(','function syncQuickDate('),ctx);
  const html=vm.runInContext('renderList(tasks)',ctx);
  assert.match(html,/2026-12-15[^<]*<\/div><b>0<\/b><b>2<\/b>.*2026-12-16[^<]*<\/div><b>1<\/b>.*2026-12-17[^<]*<\/div><b>3<\/b>/);
  assert.equal(reads,tasks.length);
  ctx.prefs.mode='day';
  assert.equal(vm.runInContext('renderList(tasks)',ctx),'<b>0</b><b>1</b><b>2</b><b>3</b>');
  assert.match(vm.runInContext('renderList([],true)',ctx),/暂无已完成计划/);
});
