const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)],api=window.nanqi;
const {icon}=window.NanqiIcons;
// ── 软件渲染降级开关（v1.2 UI 实测门控）─────────────────────────────────────
// Python 在 DocumentCreation 阶段注入 window.nanqiRenderMode（nanqi/windows/webview.py）。
// 软件渲染（默认）没有 GPU 合成：弹窗/气泡的入场动画每帧都是大块 CPU 光栅化，
// 实测弹窗开、关后的下一帧要等 0.5-1.7s；100px 模糊阴影在软件光栅化下同样按帧
// 收费。这里给 <html> 挂 software 类，CSS 据此关掉大面积入场动画并收紧阴影半径。
// GPU 模式不加类，完整动效照常。v0.6.2 的 no-enter 门控是同一思路的先例。
if(window.nanqiRenderMode&&window.nanqiRenderMode!=='gpu')document.documentElement.classList.add('software');
// ── 缩放锁定（v0.6.1）：双指捏合/Ctrl+滚轮/Ctrl±改字号一律不再生效 ────────────
// 触控板捏合在 Windows Chromium 里就是 Ctrl+wheel，页面可以 preventDefault 拦下；
// CSS 层还有 html{touch-action} 与 viewport meta maximum-scale 两道保险，Python
// 侧 loadFinished 会把 Qt 的 setZoomFactor 拉回 1（见 nanqi/windows/webview.py）。
// 桌面布局是按一屏设计的，放大字号/模块只会制造出需要滚动的半成品界面。
addEventListener('wheel',e=>{if(e.ctrlKey)e.preventDefault();},{passive:false});
addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&['=','+','-','_','0'].includes(e.key))e.preventDefault();});
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const key=d=>[String(d.getFullYear()).padStart(4,'0'),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-');
const parse=s=>new Date(s+'T12:00:00');const add=(d,n)=>{d=new Date(d);d.setDate(d.getDate()+n);return d;};
let frameCache=null;
const monday=d=>add(d,-(d.getDay()+6)%7);const today=()=>frameCache?.today||key(new Date());
// 分类是数据（state.categories），不再是写死的常量；state 未加载时用默认三分类兜底。
const FALLBACK_CATS=[{id:'work',name:'工作 / 项目',color:'#6b9b87',bg:'#e9f3ed',ink:'#355e4b'},{id:'study',name:'学习 / 成长',color:'#a195b9',bg:'#f1edf7',ink:'#6b5784'},{id:'life',name:'生活 / 日常',color:'#c6a574',bg:'#fbf1df',ink:'#84602f'}];
const CATEGORY_SLOT_LIMIT=7;
let categoriesExpanded=false;
const catList=()=>state&&state.categories&&state.categories.length?state.categories:FALLBACK_CATS;
const catOf=id=>{
 if(frameCache)return frameCache.categoryById.get(id)||frameCache.categories[0];
 const categories=catList();
 return categories.find(c=>c.id===id)||categories[0];
};
const catShort=c=>String(c.name||'').split('/')[0].trim();
// 模式持久化：只接受已知视图，避免 localStorage 里塞过脏值后界面开不出日历。
const MODES=['four','week','agenda','board','matrix','list'];
const savedMode=localStorage.getItem('nanqi.mode');
let state,view='calendar',mode=MODES.includes(savedMode)?savedMode:'four',anchor=monday(new Date()),selected=today(),mini=new Date(),filter=null,tagFilter=null,query='',toastTimer,editing=null,busy=false;
let dragId=null,dragCandidate=false,deferredRender=false;
// 入场动画门控（v0.6.2）：记录上一次渲染的「视图|模式」。数据更新（勾选、保存、
// 广播、每分钟的定时刷新）重建的是**同一视图**的内容，这时再放 150ms 整窗淡入，
// 观感就是「每点一下都闪一下」，软件渲染下每次动画都是整窗重绘——卡顿感的主要
// 来源。只有视图/模式真正变化（换页面、切四周/周/看板…）才播放入场动画。
let lastViewKey='';
function flushDeferredRender(){if(deferredRender&&!dragId&&!dragCandidate){deferredRender=false;render();}}
let showCompleted=(localStorage.getItem('nanqi.showCompleted') ?? localStorage.getItem('weeklight.showCompleted'))!=='false',listStatus='all';
const matchesStatus=t=>listStatus==='all'||(listStatus==='done'?t.done:!t.done);
// 课表是「时间表」，不是待办：不算待办数、不算待办用时，也不参与过期判断。
// 考试(exam)要算进去——它是一件要去完成的事，只是提醒方式与上课相同。
const isCourseBlock=t=>t.category==='course';
const canAssignHomework=t=>isCourseBlock(t)||t.category==='er-course';
const isCourse=t=>t.category==='course'||t.category==='exam';
const isOverdue=t=>!isCourseBlock(t)&&!t.done&&t.date<today();
// 日期和时间已补零。按字段比较，避免排序时反复拼接日期字符串。
function compareSchedule(a,b){
 if(a.date!==b.date)return a.date<b.date?-1:1;
 return a.time===b.time?0:a.time<b.time?-1:1;
}
// ── 渲染期缓存（性能优化，输出与原实现完全一致）──────────────────────────────
// Bridge 每次交付完整快照，前端只读。只保留当前快照和当前筛选的索引。
let snapshotCache;
function beginFrame(){
 const now=new Date(),date=key(now),categories=catList();
 if(snapshotCache?.state!==state||snapshotCache.today!==date){
  const categoryById=new Map();
  for(const c of categories)if(!categoryById.has(c.id))categoryById.set(c.id,c);
  snapshotCache={state,today:date,categories,categoryById,rows:new WeakMap()};
 }
 const cache=snapshotCache;
 if(cache.filter!==filter||cache.tagFilter!==tagFilter||cache.query!==query){
  if(cache.tagFilter!==tagFilter)cache.rows=new WeakMap();
  Object.assign(cache,{filter,tagFilter,query,list:null,byDay:null,views:new Map()});
 }
 frameCache={now,today:date,categories,categoryById:cache.categoryById,
  rangeStart:key(anchor),rangeEnd:key(add(anchor,mode==='week'?7:mode==='agenda'?14:28))};
}
function endFrame(){frameCache=null;}
function filtered(ts=state.tasks){
 const cache=frameCache&&ts===state.tasks?snapshotCache:null;
 if(cache?.list)return cache.list;
 const needle=query.toLowerCase();
 const ordered=cache?(cache.sorted??=ts.slice().sort(compareSchedule)):ts.slice().sort(compareSchedule);
 const matches=t=>{
  if(filter&&t.category!==filter)return false;
  if(tagFilter&&!t.tags?.includes(tagFilter))return false;
  if(!needle)return true;
  const index=cache&&(cache.search??=new WeakMap());
  let text=index?.get(t);
  if(text===undefined){
   text=(t.title+' '+t.notes+' '+(t.tags||[]).join(' ')).toLowerCase();
   index?.set(t,text);
  }
  return text.includes(needle);
 };
 const result=filter||tagFilter||needle?ordered.filter(matches):ordered;
 if(cache)cache.list=result;
 return result;
}
function dayIndex(){
 if(!frameCache)return null;
 if(!snapshotCache.byDay){
  const map=new Map();
  for(const t of filtered()){
   const bucket=map.get(t.date);
   if(bucket)bucket.push(t);else map.set(t.date,[t]);
  }
  snapshotCache.byDay=map;
 }
 return snapshotCache.byDay;
}
function firstOnOrAfter(list,date){
 let left=0,right=list.length;
 while(left<right){
  const mid=(left+right)>>>1;
  if(list[mid].date<date)left=mid+1;else right=mid;
 }
 return left;
}
function viewTasks(){
 if(frameCache.viewTasks)return frameCache.viewTasks;
 const list=filtered();
 if(view==='today'||view==='done'){
  const views=snapshotCache.views;
  if(!views.has(view))views.set(view,list.filter(view==='done'?t=>t.done:t=>t.date===frameCache.today||isOverdue(t)));
  frameCache.viewTasks=views.get(view);
 }else{
  frameCache.viewTasks=list.slice(firstOnOrAfter(list,frameCache.rangeStart),firstOnOrAfter(list,frameCache.rangeEnd));
 }
 return frameCache.viewTasks;
}
function inRange(t){
 const start=frameCache?.rangeStart??key(anchor);
 const end=frameCache?.rangeEnd??key(add(anchor,mode==='week'?7:mode==='agenda'?14:28));
 return t.date>=start&&t.date<end;
}
const summaryIsWeekly=()=>view==='calendar'&&mode==='week';
function frameTotals(summaryDays){
 const summaryStart=monday(frameCache.now),start=key(summaryStart),end=key(add(summaryStart,summaryDays));
 const weekStart=monday(parse(selected)),weekStartKey=key(weekStart),weekEndKey=key(add(weekStart,7));
 const previous=snapshotCache.totals;
 if(previous?.start===weekStartKey&&previous.days===summaryDays){
  frameCache.pendingDays=previous.pendingDays;
  return previous.values;
 }
 const openIds=new Set(),pendingDays=new Set(),categoryCounts=new Map(),courseIds=new Set();
 let todayCount=0,summaryCount=0,done=0,minutes=0,weekCount=0,weekDone=0;
 for(const task of state.tasks){
  const course=isCourseBlock(task),date=task.date;
  if(course)courseIds.add(task.id);
  if(!task.done){
   openIds.add(task.id);
   if(!course)pendingDays.add(date);
   if(!course&&date<=frameCache.today)todayCount++;
   if(!course||date>=frameCache.today){
    categoryCounts.set(task.category,(categoryCounts.get(task.category)||0)+1);
   }
  }
  if(course)continue;
  if(date>=weekStartKey&&date<weekEndKey){
   weekCount++;
   if(task.done)weekDone++;
  }
  if(date<start||date>=end)continue;
  summaryCount++;
  if(task.done)done++;
  else minutes+=task.duration;
 }
 frameCache.pendingDays=pendingDays;
 const values={todayCount,openIds,courseIds,categoryCounts,summaryCount,done,hours:minutes/60,weekCount,weekDone};
 snapshotCache.totals={start:weekStartKey,days:summaryDays,pendingDays,values};
 return values;
}
function dayTasks(d){const index=dayIndex();if(index)return index.get(d)||[];return filtered().filter(t=>t.date===d);}
function calendarDayTasks(d){return dayTasks(d).filter(t=>showCompleted||!t.done);}
function style(t){const c=catOf(t.category);return '--event-bg:'+c.bg+';--event-ink:'+c.ink+';--event-border:'+c.color;}
function fmt(d){return d.getMonth()+1+'月'+d.getDate()+'日';}
// toast 支持一个操作按钮（如「撤销」）：按钮自己恢复 pointer-events，出现操作时
// 停留时间放长到 6.5s，给用户足够的反应窗口。
function toast(s,action){
 const btn=$('#toast-action');
 setText($('#toast-text'),s);
 if(action){btn.hidden=false;btn.textContent=action.label;btn.onclick=()=>{hideToast();action.run();};}
 else{btn.hidden=true;btn.onclick=null;}
 $('#toast').classList.add('visible');
 clearTimeout(toastTimer);
 toastTimer=setTimeout(hideToast,action?6500:3500);
}
function hideToast(){$('#toast').classList.remove('visible');}
async function run(fn,message){try{const result=await fn();if(message&&result!==null)toast(message);return result;}catch(e){toast('操作未完成，请重试');return null;}}
// 弹窗焦点管理：打开时记下触发元素，关闭后把焦点还给它（Esc、取消、提交都走
// close 事件，一处 wiring 全覆盖）；Esc 取消也走 closeDialog 的退场动画，
// 与点「取消」按钮同一条路径（进出同路径）。
const dialogTriggers=new WeakMap();
function openDialog(el){
 if(!el.dataset.focusWired){
  el.dataset.focusWired='1';
  el.addEventListener('close',()=>{
   const t=dialogTriggers.get(el);
   if(t&&t.isConnected&&!t.disabled)t.focus({preventScroll:true});
  });
  el.addEventListener('cancel',e=>{
   if(e.defaultPrevented)return;
   e.preventDefault();
   closeDialog(el);
  });
 }
 dialogTriggers.set(el,document.activeElement);
 el.classList.remove('closing');
 if(!el.open)el.showModal();
}
// 弹窗退场：160ms 淡出下沉（--ease-exit，比 350ms 入场快——Apple「退出更快」），
// 进出走 translateY 同一路径。底板(::backdrop)永不参与动画（软件渲染下逐帧全窗
// 重绘是 v0.6.0 卡顿老路，见 ui-tokens.css 运动系统注释），软件渲染直接瞬时关。
function closeDialog(el){
 if(!el||!el.open)return;
 const reduce=window.matchMedia&&matchMedia('(prefers-reduced-motion: reduce)').matches;
 if(document.documentElement.classList.contains('software')||reduce){el.close();return;}
 if(el.classList.contains('closing'))return;
 el.classList.add('closing');
 let done=false;
 const finish=()=>{if(done)return;done=true;el.classList.remove('closing');el.close();};
 el.addEventListener('animationend',finish,{once:true});
 setTimeout(finish,180);
}
// ── 按帧合并重渲染（流畅度优化）────────────────────────────────────────────
// 一次操作往往会触发两次重渲染：Python 侧 change() 会广播一次状态（onState），
// 而调用本身的返回值（await api.saveTask(...) = state）后面还会再 render() 一次。
// 连续操作（连续勾选、连续拖拽、批量保存）更会把好几帧的重绘堆在一起。
// 这里把 render() 变成「排到下一帧」，同一帧里多次调用只真正执行一次：
//   * 省掉重复的整表过滤/排序与 DOM 重建；
//   * 重绘与屏幕刷新对齐，不会在一帧中间做一半又被打断，观感更顺。
//
// 【必须配一个定时器兜底】窗口被隐藏（`--hidden` 启动、或最小化到托盘）时，
// Chromium 不会触发 requestAnimationFrame。只靠 rAF 会让「排好的那次渲染」永远
// 不执行，页面停在旧内容上——界面自检正是这么发现它的（它故意不显示窗口）。
// 所以同时挂一个 120ms 的定时器，谁先到用谁。
let renderPending=0,renderFallback=0;
function render(){
 if(renderPending||renderFallback)return;
 const fire=()=>{
  if(!renderPending&&!renderFallback)return;
  if(renderPending)cancelAnimationFrame(renderPending);
  clearTimeout(renderFallback);
  renderPending=0;renderFallback=0;
  renderNow();
 };
 renderPending=requestAnimationFrame(fire);
 renderFallback=setTimeout(fire,120);
}
// ── 界面主题（浅色 / 深色 / 液态玻璃 / 跟随系统）──────────────────────────────
// 解析放 JS：system 用 matchMedia 判定，结果写到 <html data-theme>，
// CSS 只认这个属性（见 style.css 末尾的深色/玻璃块）。便签与提醒窗口不带属性，保持浅色。
const themeMedia=window.matchMedia?window.matchMedia('(prefers-color-scheme: dark)'):null;
function applyTheme(){
 const pref=state?.settings?.theme||'system';
 // 同值不写：data-theme 一变所有颜色变量都要重算，软件渲染下就是一次整窗重绘。
 const set=w=>{if(document.documentElement.dataset.theme!==w)document.documentElement.dataset.theme=w;};
 if(pref==='glass'){set('glass');return;}
 const dark=pref==='dark'||(pref==='system'&&!!(themeMedia&&themeMedia.matches));
 set(dark?'dark':'light');
}
if(themeMedia&&themeMedia.addEventListener)themeMedia.addEventListener('change',()=>{if(!state||state.settings.theme==='system')applyTheme();});
// ── 增量渲染工具（v0.7）────────────────────────────────────────────────────
// 软件渲染下**每一次 innerHTML 赋值**都会让整个窗口重绘一次（几十毫秒），哪怕内容
// 一个字都没变；而只改一个节点的 class 几乎不花钱。所以这里给每次写入夹一层缓存：
// 上一帧写进去的字符串挂在元素自己身上（`__h`/`__t`），相同就完全跳过赋值。
// 缓存不需要失效逻辑——内容变了字符串自然不同；唯一例外是「换视图」时要重播右栏
// 入场动画，那种情况由 setHTML 的 force 参数显式放行（见 renderPanel）。
const setHTML=(el,h,force)=>{if(!el)return;if(force||el.__h!==h){el.__h=h;el.innerHTML=h;}};
const setText=(el,v)=>{if(el&&el.__t!==v){el.__t=v;el.textContent=v;}};
const setAttr=(el,n,v)=>{if(el&&el.getAttribute(n)!==v)el.setAttribute(n,v);};
const setValue=(el,v)=>{if(el&&el.value!==v)el.value=v;};
const setHidden=(el,v)=>{if(el&&el.hidden!==v)el.hidden=v;};
const setDisabled=(el,v)=>{if(el&&el.disabled!==v)el.disabled=v;};
const setDisplay=(el,v)=>{if(el&&el.style.display!==v)el.style.display=v;};
// ── #calendar 分块补丁（v0.7）──────────────────────────────────────────────
// 每个视图把内容拆成「叶子区块」：四周/周视图是日格/天列，看板是三列，四象限是四格，
// 日程与清单是按天分组。先算新 HTML 字符串，再和上一帧缓存逐块比较，**只替换变化的
// 那一块**（outerHTML 只解析这一小块，重绘范围也限制在它上面）。
// 整块重建的条件只有两个：结构键变了（换视图/模式/锚点/筛选 → key），或区块数量变了
// （换锚点日期、分组增减）。其余数据变化（勾选、编辑、拖拽改期）都走逐块替换——
// 这正是「勾选一项只重画一个日格」的关键。缓存在整块重建时重置，跨帧不会拿到旧内容。
// v1.4.2 再往下钻一层（单行通路）：清单/看板的分块带「行分解」（标题 + 每行 HTML，
// 与整块字符串同源拼出，逐字节一致），块内容变化时先逐行比对、只 outerHTML 真正
// 变了的行——大组里勾选一项只重排一行；行数对不上（增删行）才退回整组重写。
let calKey='',calBase='',calCache=[],calRows=[];
function paintCalendar(groups,shell){
 cancelFill();
 const cal=$('#calendar');
 const reload=()=>{calKey=calBase;cal.innerHTML=shell();calCache=groups.map(g=>g.parts.slice());calRows=groups.map(g=>(g.rows||g.parts.map(()=>null)).slice(0,g.parts.length));};
 let stale=calKey!==calBase;
 for(let g=0;!stale&&g<groups.length;g++)stale=!calCache[g]||calCache[g].length!==groups[g].parts.length;
 if(stale)return reload();
 for(let g=0;g<groups.length;g++){
  const parts=groups[g].parts,cache=calCache[g],rows=groups[g].rows;
  if(parts.every((html,i)=>html===cache[i]))continue;
  const els=cal.querySelectorAll(groups[g].sel);
  if(els.length!==parts.length)return reload();   // DOM 与缓存脱节（不该发生）：兜底整块重建
  for(let i=0;i<parts.length;i++){
   if(parts[i]===cache[i])continue;
   const old=calRows[g][i],next=rows&&rows[i];
   let patched=false;
   if(old&&next&&old.sel===next.sel&&old.items.length===next.items.length){
    const roots=els[i].querySelectorAll(next.sel);
    if(roots.length===next.items.length){
     const headEl=old.head!==next.head&&els[i].querySelector('.list-group-title');
     if(old.head===next.head||headEl){
      if(headEl)headEl.outerHTML=next.head;
      for(let j=0;j<next.items.length;j++)if(old.items[j]!==next.items[j])roots[j].outerHTML=next.items[j];
      patched=true;
     }
    }
   }
   if(!patched)els[i].outerHTML=parts[i];
   cache[i]=parts[i];calRows[g][i]=next||null;
  }
 }
}
// ── 渐进填充（软件渲染专属）：超大清单/看板先画首屏、其余分组分帧补齐 ─────────
// 实测（800 项、软件渲染）：清单切换 = 脚本 ~80ms + 布局 235-346ms + 光栅 ~420ms，
// 看板 ~950ms，全部压在一次一帧里。先只画首屏（约 36 行 / 每列 20 卡）让切换
// 立即出内容，剩余部分每帧补一批：滚动条随内容增长，首屏内容不变，与分块补丁
// 完全兼容（calCache 与 DOM 同步增长）。GPU 模式不启用：合成器本来便宜，且
// board-layout 的测量布局按全量 DOM 计数，补齐会让它的 items 索引脱节。
// 每个填充步先核对 calCache 引用与 children 数：任何一次整块重建（换视图、数据
// 更新）都会让两者脱节，此时立即停手——新渲染会按新数据重新调度，绝不重复追加。
const FILL_FIRST_ROWS=36,FILL_CHUNK_ROWS=48,BOARD_FIRST_CARDS=20;
let fillRAF=0;
function cancelFill(){if(fillRAF){cancelAnimationFrame(fillRAF);fillRAF=0;}}
function scheduleListFill(queue){
 cancelFill();
 const cacheRef=calCache[0],startAt=cacheRef?cacheRef.length:0;
 const host=$('#calendar .list-view');
 if(!cacheRef||!queue.length||!host||typeof host.insertAdjacentHTML!=='function')return;
 let index=0;
 const step=()=>{
  fillRAF=0;
  const target=$('#calendar .list-view');
  if(!target||calCache[0]!==cacheRef||target.children.length!==startAt+index)return;
  let html='',rows=0;
  const from=index;
  while(index<queue.length&&rows<FILL_CHUNK_ROWS){rows+=queue[index].rows;index++;}
  for(let i=from;i<index;i++)html+=queue[i].html;
  try{target.insertAdjacentHTML('beforeend',html);}catch(error){return;}
  for(let i=from;i<index;i++){cacheRef.push(queue[i].html);if(calRows[0])calRows[0].push(queue[i].decomp||null);}
  if(index<queue.length)fillRAF=requestAnimationFrame(step);
 };
 fillRAF=requestAnimationFrame(step);
}
function scheduleBoardFill(queue){
 cancelFill();
 const cacheRef=calCache[0];
 if(!cacheRef||!queue.length)return;
 let index=0,cursor=BOARD_FIRST_CARDS;
 const step=()=>{
  fillRAF=0;
  const cal=$('#calendar');
  if(!cal||calCache[0]!==cacheRef)return;
  const column=cal.querySelector('.board-grid > .board-column[data-priority="'+queue[index].prio+'"]');
  const list=column&&column.querySelector('.board-list');
  // 卡片数对不上说明该列刚被数据更新重写过：停手，交给新渲染重新调度。
  if(!list||list.children.length!==cursor||typeof list.insertAdjacentHTML!=='function')return;
  const cards=queue[index].rows.items;
  const end=Math.min(cursor+FILL_CHUNK_ROWS,cards.length);
  list.insertAdjacentHTML('beforeend',cards.slice(cursor,end).join(''));
  cursor=end;
  if(cursor<cards.length){fillRAF=requestAnimationFrame(step);return;}
  cursor=BOARD_FIRST_CARDS;
  // 补齐完成：把该列缓存登记成「完整块」，否则下一帧分块比对会把整列再重写一遍。
  calCache[0][queue[index].part]=queue[index].full;
  if(calRows[0])calRows[0][queue[index].part]=queue[index].rows||null;
  index++;
  if(index<queue.length)fillRAF=requestAnimationFrame(step);
 };
 fillRAF=requestAnimationFrame(step);
}
function renderCategories(categories,counts){
 const hasOverflow=!categoriesExpanded&&categories.length>CATEGORY_SLOT_LIMIT;
 const visible=hasOverflow?categories.slice(0,CATEGORY_SLOT_LIMIT-1):categories;
 const overflow=hasOverflow?categories.slice(CATEGORY_SLOT_LIMIT-1):[];
 const list=$('#categories'),other=$('#other-categories'),popover=$('#category-popover'),toggle=$('#toggle-categories');
 const button=c=>{
  const name=esc(c.name);
  return '<button type="button" class="category-button" data-category="'+esc(c.id)+'">'
   +'<i class="category-dot" aria-hidden="true" style="--category:'+esc(c.color)+'"></i>'
   +'<span class="category-name" title="'+name+'">'+name+'</span><span class="category-total">'+(counts.get(c.id)||0)+'</span></button>';
 };
 if(!hasOverflow&&!popover.hidden)setCategoryPopoverOpen(false);
 setText(toggle,categoriesExpanded?'折叠':'展开');
 setAttr(toggle,'aria-expanded',String(categoriesExpanded));
 setHTML(list,visible.map(button).join(''));
 setHTML(popover,overflow.map(button).join(''));
 for(const row of $$('#category-section [data-category]')){
  const active=row.dataset.category===filter;
  row.classList.toggle('active',active);
  setAttr(row,'aria-pressed',String(active));
 }
 setHidden(other,!hasOverflow);
 other.classList.toggle('active',overflow.some(c=>c.id===filter));
}
// 分段控件滑块：跟随 .active 段的几何位置（offsetLeft/offsetTop 与 thumb 的
// 绝对定位同一原点，直接 translate 即可）。首次定位不走过渡——thumb 初始
// 停在原点，不跳一次「从左上角滑进来」；之后模式切换才播 240ms 滑动。
function syncSegThumb(){
 const seg=$('.segmented'),thumb=seg&&seg.querySelector?seg.querySelector('.seg-thumb'):null;
 if(!thumb||seg.hidden)return;
 const active=seg.querySelector('button.active');
 if(!active)return;
 const target='translate('+active.offsetLeft+'px,'+active.offsetTop+'px)';
 if(!thumb.style.transform){
  thumb.style.transition='none';
  thumb.style.width=active.offsetWidth+'px';
  thumb.style.height=active.offsetHeight+'px';
  thumb.style.transform=target;
  void thumb.offsetWidth;
  thumb.style.transition='';
  return;
 }
 thumb.style.width=active.offsetWidth+'px';
 thumb.style.height=active.offsetHeight+'px';
 thumb.style.transform=target;
}
// ── 两阶段渲染（v1.4.1）：切换日历视图时先画骨架壳层并立即播入场动画，重内容 ──
// （事件块、任务行）放到下一帧，经 paintCalendar 的逐块补丁填进去——补丁只替换
// 内部区块、不动 .view-enter 容器，动画得以从头播完，构建卡顿被推到动画背后。
// 壳层的区块数量与选择器必须和全量构建完全一致，否则 paintCalendar 会整块重建、
// 换掉 .view-enter 容器打断动画。看板要给 board-layout 供全量签名、清单已有渐进
// 填充兜底，都不进两阶段。
let shellPhase=false,flashTaskId='';
function paintShell(){
 const date=today();
 if(mode==='four'){
  const cells=Array.from({length:28},(_,i)=>{
   const d=add(anchor,i),k=key(d);
   return '<div class="day-cell" data-date="'+k+'"><div class="day-number"><b class="'+(k===date?'today':'')+'">'+d.getDate()+'</b><span>'+(d.getDate()===1?d.getMonth()+1+'月':'')+'</span><button class="day-add" data-new-date="'+k+'" aria-label="'+k+' 新建计划">'+icon('plus')+'</button></div></div>';
  });
  paintCalendar([{sel:'.month-grid > .day-cell',parts:cells}],()=>'<div class="weekday-row">'+WEEKDAYS.map(d=>'<span>'+d+'</span>').join('')+'</div><div class="month-grid">'+cells.join('')+'</div>');
 }else if(mode==='week'){
  const days=Array.from({length:7},(_,i)=>add(anchor,i));
  const heads=days.map((d,i)=>'<button data-select="'+key(d)+'" class="'+(key(d)===date?'today':'')+'">周'+SHORT[i]+'<b>'+d.getDate()+'</b></button>');
  const cols=days.map(d=>'<div class="week-column" data-date="'+key(d)+'">'+hourCells(key(d))+'</div>');
  paintCalendar([{sel:'.week-header > button',parts:heads},{sel:'.week-body > .week-column',parts:cols}],()=>'<div class="week-scroll" tabindex="0" role="region" aria-label="周日历"><div class="week-grid"><div class="week-header"><span></span>'+heads.join('')+'</div><div class="week-body"><div class="time-labels">'+HOURS+'</div>'+cols.join('')+'</div></div></div>');
  // 壳层没有事件块，列宽按单泳道最小值给；滚动先落到 8 点——下一帧 renderNow
  // 的 scrollTop 恢复（scroll??8*72）读到的是这个值，与全量构建的初始位置一致。
  const grid=$('.week-grid');
  grid.style.setProperty('--week-tracks','48px '+days.map(()=>'minmax(56px,1fr)').join(' '));
  grid.style.minWidth=(48+7*56)+'px';
  const sc=$('.week-scroll');
  if(sc)sc.scrollTop=8*72;
 }else if(mode==='agenda'){
  // 只算「哪些天有内容」（一遍线性过滤，便宜），分组行下一帧再拼。不能调
  // viewTasks()：壳层帧没有 frameCache，这里直接用 inRange 的兜底逻辑。
  let ts=filtered().filter(inRange);
  if(!showCompleted)ts=ts.filter(t=>!t.done);
  const busy=new Set(ts.map(t=>t.date));
  const parts=Array.from({length:14},(_,i)=>add(anchor,i)).filter(d=>busy.has(key(d))).map(d=>'<section class="agenda-day"><div class="agenda-date"><b>'+d.getDate()+'</b><span>'+['周日','周一','周二','周三','周四','周五','周六'][d.getDay()]+'</span></div><div class="agenda-list"></div></section>');
  const blank=empty(query?'未找到匹配的计划':'这段时间还没有计划');
  paintCalendar([{sel:'.agenda-view > *',parts:parts.length?parts:[blank]}],()=>'<div class="agenda-view">'+(parts.join('')||blank)+'</div>');
 }else{   // matrix
  const cell=(title,cls)=>'<section class="quadrant '+cls+'"><h3>'+title+'<span></span></h3><div class="quadrant-list"></div></section>';
  const cells=[cell('重要 · 不紧急','q-in'),cell('重要 · 紧急','q-iu'),cell('不重要 · 不紧急','q-nn'),cell('不重要 · 紧急','q-nu')];
  paintCalendar([{sel:'.matrix-grid > .quadrant',parts:cells}],()=>'<div class="matrix-grid">'+cells.join('')+'</div>');
 }
}
// 提醒定位的高亮标记：onEditTask 只登记 id，真正的 class 由下一次 renderNow
// 在 DOM 更新后挂上（render() 是 rAF 延迟的，当场查不到新块）。
function flashTask(id){flashTaskId=id;}
// 选中列滚入可视区：周视图横向溢出或刚进入时，把选中的那列带到时间刻度旁。
// 只在视图刚进入（force）或选中日期变化时滚动；列已完整可见时不动滚动条。
let revealedSel='';
function revealWeekColumn(force){
 if(view!=='calendar'||mode!=='week')return;
 const col=$('#calendar .week-column[data-date="'+selected+'"]'),sc=$('.week-scroll');
 if(!col||!sc)return;
 if(!force&&selected===revealedSel)return;
 revealedSel=selected;
 const c=col.getBoundingClientRect(),s=sc.getBoundingClientRect();
 if(c.left<s.left+48)sc.scrollLeft+=c.left-(s.left+48);
 else if(c.right>s.right)sc.scrollLeft+=c.right-s.right+8;
}
function renderNow(){
 if(!state)return;
 applyTheme();
 // 当前视图/模式写到 #calendar 的 data 属性，CSS 用它做一屏布局
 // （如 #calendar[data-mode=four] 的四周网格 1fr 行，见 style.css）。
 // 属性值没变就不写：写同名属性同样会触发样式失效。
 const cal=$('#calendar'),calView=view,calMode=view==='calendar'?mode:'';
 if(cal.dataset.view!==calView)cal.dataset.view=calView;
 if(cal.dataset.mode!==calMode)cal.dataset.mode=calMode;
 // 动画门控：本次渲染若是同一视图的数据更新，就给 <html> 挂 no-enter，
 // CSS 层据此关掉 .view-enter 与右栏面板的入场动画（style.css 有对应规则）。
 // 类名在渲染的同一个同步任务里切换，浏览器绘制时取的是最终状态，来得及生效。
 const viewKey=view+'|'+(view==='calendar'?mode:'');
 const newView=viewKey!==lastViewKey;
 if(newView)searchReturn=null;
 // 壳层帧与补帧期间保持动画可用（no-enter 关着），.view-enter 才能播完整场。
 document.documentElement.classList.toggle('no-enter',!newView&&!shellPhase);
 lastViewKey=viewKey;
 // Keep native drag sources attached while cross-window state updates arrive.
 if(dragId||dragCandidate){deferredRender=true;return;}
 deferredRender=false;
 // 结构键：视图|模式|锚点|筛选。只有它变化（或区块数量变化）才整块重建 #calendar；
 // 勾选、编辑、拖拽改期只替换真正变了的日格/分组。
 calBase=viewKey+'|'+key(anchor)+'|'+(filter||'')+'|'+(tagFilter||'')+'|'+query;
 // 两阶段入口：只画壳层就返回，内容等下一帧（render() 的 rAF；窗口隐藏时
 // 由 120ms 定时器兜底）。拖拽期间不进壳层，deferredRender 逻辑照旧。
 if(newView&&window.nanqiRenderMode==='gpu'&&view==='calendar'&&mode!=='board'&&mode!=='list'){
  shellPhase=true;
  paintShell();
  wrapForAnimation();
  render();
  return;
 }
 beginFrame();try{   // 本帧只算一次「过滤+排序」，见 filtered()/dayIndex() 的说明
 $$('.nav-item[data-view]').forEach(b=>{
  const active=b.dataset.view===view;
  b.classList.toggle('active',active);
  setAttr(b,'aria-pressed',String(active));
 });
 const weekly=summaryIsWeekly();
 const {todayCount,openIds,courseIds,categoryCounts,summaryCount,done,hours,weekCount,weekDone}=frameTotals(weekly?7:28);
 setText($('#today-count'),todayCount);
 setAttr($('#today-count'),'title','今天及之前尚未完成的计划（不含课表）');
 // 原来这里是 state.history.filter(h => ... state.tasks.some(...))：待处理提醒最多 300 条、
 // 任务最多 10000 项，最坏情况是 300 万次比较，每次广播都会做一遍。改成先建 id 集合，
 // 变成 O(任务数 + 提醒数)，结果完全一致。
 // 普通上课提醒不保留。作业提示只在发出当天显示，关闭独立弹窗时也能从这里添加。
 const pending=state.history.filter(h=>!h.dismissed&&openIds.has(h.taskId)&&
  (h.homeworkStage?key(new Date(h.at))===today():!courseIds.has(h.taskId)));
 setText($('#reminder-count'),pending.length);setDisplay($('#bell-dot'),pending.length?'block':'none');
 renderCategories(frameCache.categories,categoryCounts);
 // 摘要卡只统计「计划」：课程是整学期的固定占用，没有完成与否的概念，
 // 不计入摘要卡的计划数、完成率和用时。
 setText($('#summary-period'),weekly?'本周':'未来四周');
 setText($('#summary-count'),summaryCount);
 setText($('#summary-done'),done);
 setText($('#summary-hours'),Number(hours.toFixed(1)));
 setText($('#summary-rate-value'),summaryCount?Math.round(done/summaryCount*100):'');
 setHidden($('#summary-rate'),!summaryCount);
 setText($('#page-title'),({calendar:'日历',today:'今天',inbox:'提醒',done:'已完成'}[view]));
 setAttr($('#inbox-button'),'aria-pressed',String(view==='inbox'));
 const activeFilters=[filter?catOf(filter).name:'',tagFilter?'#'+tagFilter:''].filter(Boolean);
 const filterText=activeFilters.join(' · ');
 setText($('#filter-label span'),filterText);
 setAttr($('#filter-label'),'aria-label','清除筛选：'+filterText);
 setHidden($('#filter-label'),!activeFilters.length);
 setHidden($('.segmented'),view!=='calendar');
 setDisabled($('#previous'),view!=='calendar');setDisabled($('#next'),view!=='calendar');
 $$('.segmented button').forEach(b=>b.classList.toggle('active',b.dataset.mode===mode));
 syncSegThumb();
 setText($('#date-range'),view==='calendar'? (anchor.getFullYear()+'年 '+fmt(anchor)+' — '+fmt(add(anchor,mode==='week'?6:mode==='agenda'?13:27))):({today:fmt(frameCache.now)+' · 今天',inbox:'待处理提醒',done:'已完成计划'}[view]));
 const isList=view==='today'||(view==='calendar'&&mode==='list');
 setHidden($('#list-filter'),!isList);
 setHidden($('#date-jump-label'),view!=='calendar');
 setValue($('#jump-date'),selected);
 setHidden($('#calendar-completed-label'),view!=='calendar'||mode==='list');
 if($('#show-completed').checked!==showCompleted)$('#show-completed').checked=showCompleted;
 setHidden($('.view-options'),view==='inbox'&&!activeFilters.length);
 setHidden($('#view-count'),view==='inbox');
 $$('#list-filter button').forEach(b=>{b.classList.toggle('active',b.dataset.status===listStatus);setAttr(b,'aria-pressed',String(b.dataset.status===listStatus));});
 let visible=viewTasks();
 if(isList)visible=visible.filter(matchesStatus);
 else if(view==='calendar'&&!showCompleted)visible=visible.filter(t=>!t.done);
 setText($('#view-count'),visible.filter(t=>!isCourseBlock(t)&&!t.done).length+' 待办 · '+visible.filter(t=>!isCourseBlock(t)&&t.done).length+' 已完成');
 const scroll=$('.week-scroll')?.scrollTop;
 let layoutSignatures;
 if(view==='calendar'&&mode==='four')renderFour();
 else if(view==='calendar'&&mode==='week')renderWeek();
 else if(view==='calendar'&&mode==='agenda')renderAgenda();
 else if(view==='calendar'&&mode==='board')layoutSignatures=renderBoard();
 else if(view==='calendar'&&mode==='matrix')renderMatrix();
 else layoutSignatures=renderList(pending);
 if($('.week-scroll'))$('.week-scroll').scrollTop=scroll??8*72;
 if(view==='calendar'&&mode==='week')revealWeekColumn(newView||shellPhase);
 if(flashTaskId){
  // 高亮不限周视图：周块、清单行（.task-info）、日程行都带 data-task，哪认得到闪哪。
  const el=$('#calendar [data-task="'+flashTaskId+'"]');
  if(el){el.classList.add('locate-flash');setTimeout(()=>el.classList.remove('locate-flash'),2400);}
  flashTaskId='';
 }
 renderMini();renderPanel(window.nanqiRenderMode==='gpu'&&(newView||shellPhase),weekCount,weekDone);renderSidebarTags();
 updatePomoBadge();pomoEnsureTick();
 wrapForAnimation();   // 统一套一层入场容器，让每次切换都有一次轻量过渡
 window.NanqiBoardLayout?.reconcile(cal,layoutSignatures);
 }finally{endFrame();shellPhase=false;}   // endFrame 清帧缓存；补帧完成后壳层阶段结束
}
// 给当前视图的内容套一层新容器：元素是新建的，CSS 入场动画会自动播放一次，
// 不需要「移除类 → 强制回流 → 再加类」那套写法（那样会让每次渲染多一次同步布局）。
// 这里只是把已有子节点搬进新父节点，不重新解析 HTML，代价可以忽略。
function wrapForAnimation(){
 // 软件渲染下入场动画已被 CSS 门控关掉（style.css html.software 规则），
 // 再搬几百个节点进新容器就是纯浪费的布局失效，直接跳过。
 if(document.documentElement.classList.contains('software'))return;
 const cal=$('#calendar');
 if(!cal||!cal.firstChild||cal.firstElementChild?.classList.contains('view-enter'))return;
 const box=document.createElement('div');
 box.className='view-enter';
 while(cal.firstChild)box.appendChild(cal.firstChild);
 cal.appendChild(box);
}
function event(t,placement){
 const range=placement?t.time+' – '+minToTime(Math.min(timeToMin(t.time)+t.duration,1440)):t.time;
 const classes=placement?(placement.height<44?' week-event short-event':' week-event'):'';
 const important=t.priority==='high';
 const description=t.title+' · '+range+(important?' · 重要':'')+(t.done?' · 已完成':'');
 const markers=(t.done?icon('check'):'')+(important?icon('flag'):'');
 const extra=placement?';top:'+placement.top+'px;height:'+placement.height+'px;left:calc('+placement.left+'% + 2px);width:calc('+placement.width+'% - 4px)':'';
 return '<button class="event'+classes+(t.done?' done':'')+'" draggable="true" data-task="'+esc(t.id)+'" style="'+style(t)+extra+'" title="'+esc(description)+'" aria-label="'+esc(description)+'"><span class="event-time">'+esc(range)+'</span><span class="event-content"><span class="event-title">'+esc(t.title)+'</span>'+(markers?'<span class="event-markers">'+markers+'</span>':'')+'</span></button>';
}
const WEEKDAYS=['周一','周二','周三','周四','周五','周六','周日'],SHORT='一二三四五六日';
// 周视图单列泳道上限（v1.4.1）：再多就复用最早结束的泳道，配合列宽按比例压缩，
// 保证 7 天完整可见——无限泳道会把后面的天推出横向滚动区外。
const WEEK_LANE_CAP=4;
// 24 个小时刻度与小时格是常量模板：周视图每次重绘要拼 7×24 个，抽出来只拼一次。
const HOURS=Array.from({length:24},(_,h)=>'<div>'+String(h).padStart(2,'0')+':00</div>').join('');
const hourCells=k=>Array.from({length:24},(_,h)=>'<div class="hour-cell" data-date="'+k+'" data-time="'+String(h).padStart(2,'0')+':00"></div>').join('');
function renderFour(){
 // 区块 = 28 个日格：勾选一项只重写那一格，月网格与入场容器都不动。
 const cells=Array.from({length:28},(_,i)=>{
  const d=add(anchor,i),k=key(d),ts=calendarDayTasks(k);
  return '<div class="day-cell '+(k===selected?'selected':'')+'" data-date="'+k+'"><div class="day-number"><b class="'+(k===today()?'today':'')+'">'+d.getDate()+'</b><span>'+(d.getDate()===1?d.getMonth()+1+'月':'')+'</span><button class="day-add" data-new-date="'+k+'" aria-label="'+k+' 新建计划">'+icon('plus')+'</button></div>'+ts.slice(0,3).map(t=>event(t)).join('')+(ts.length>3?'<button class="more-button" data-select="'+k+'">还有 '+(ts.length-3)+' 项</button>':'')+'</div>';
 });
 paintCalendar([{sel:'.month-grid > .day-cell',parts:cells}],()=>'<div class="weekday-row">'+WEEKDAYS.map(d=>'<span>'+d+'</span>').join('')+'</div><div class="month-grid">'+cells.join('')+'</div>');
}
function renderWeek(){
 const days=Array.from({length:7},(_,i)=>add(anchor,i));
 const {now,today:date}=frameCache;
 const nowLineTop=minuteOffset(now);
 // 区块 = 7 个天列（24 个整点格 + 事件块 + 现在线）与表头 7 个日期按钮；
 // 表头只有跨天时 today 角标才变，所以它单独一组，日常勾选不会连带重写。
 const heads=days.map((d,i)=>'<button data-select="'+key(d)+'" class="'+(key(d)===date?'today':'')+'">周'+SHORT[i]+'<b>'+d.getDate()+'</b></button>');
 const minWidths=[];
 const cols=days.map(d=>{
  const dateKey=key(d), dayHeight=24*72, cardHeight=28;
  const placements=[];
  let cluster=[], laneEnds=[], clusterEnd=-1, maxLanes=1;
  function flush(){
   const width=100/laneEnds.length;
   for(const e of cluster)placements.push(event(e.task,{top:e.top,height:e.height,left:e.lane*width,width}));
   maxLanes=Math.max(maxLanes,laneEnds.length);
   cluster=[];laneEnds=[];clusterEnd=-1;
  }
  for(const task of calendarDayTasks(dateKey)){
   const top=Math.min(timeToMin(task.time)*1.2,dayHeight-cardHeight);
   const height=Math.min(Math.max(cardHeight,task.duration*1.2-3),dayHeight-top);
   if(cluster.length&&top>=clusterEnd)flush();
   // 泳道封顶（v1.4.1）：重叠事件太多时不再无限加泳道把天挤出去，超出上限
   // 就复用「最早结束」的泳道，让极端日程在列内部分叠放，7 天始终可见。
   let lane=laneEnds.findIndex(end=>end<=top);
   if(lane===-1)lane=laneEnds.length<WEEK_LANE_CAP?laneEnds.length:laneEnds.indexOf(Math.min(...laneEnds));
   laneEnds[lane]=top+height;
   clusterEnd=Math.max(clusterEnd,top+height);
   cluster.push({task,top,height,lane});
  }
  if(cluster.length)flush();
  minWidths.push(maxLanes===1?56:maxLanes*60);
  return '<div class="week-column" data-date="'+dateKey+'">'+hourCells(dateKey)+placements.join('')+(dateKey===date?'<div class="now-line" style="top:'+nowLineTop+'px"></div>':'')+'</div>';
 });
 // 按可用宽度实时缩小泳道下限，拖动窗口时无需读取布局或重建事件块。
 const totalMin=minWidths.reduce((sum,width)=>sum+width,0);
 const tracks='48px '+minWidths.map(width=>
  'minmax(min('+width+'px, calc((100% - 48px) * '+(width/totalMin)+')),1fr)').join(' ');
 paintCalendar([{sel:'.week-header > button',parts:heads},{sel:'.week-body > .week-column',parts:cols}],()=>'<div class="week-scroll" tabindex="0" role="region" aria-label="周日历"><div class="week-grid"><div class="week-header"><span></span>'+heads.join('')+'</div><div class="week-body"><div class="time-labels">'+HOURS+'</div>'+cols.join('')+'</div></div></div>');
 $('.week-grid').style.setProperty('--week-tracks',tracks);
 $('.week-grid').style.minWidth='';
}
// 四象限视图：把未完成计划按 重要×紧急 分成四格（参照滴答清单的四象限）。
// 课表是固定时间表不是待办，不进矩阵；「重要」= 标记为重要计划，「紧急」= 今天到期或已逾期。
// withDate=true 时行内显示未来日期（今天到期的行已有逾期红字，不重复）。
function renderMatrix(){
 const q=(important,urgent)=>filtered().filter(t=>!t.done&&!isCourseBlock(t)&&(t.priority==='high')===important&&(t.date<=today())===urgent);
 const cell=(title,ts,cls,prio)=>'<section class="quadrant '+cls+'"><h3>'+title+'<span>'+ts.length+'</span></h3><div class="quadrant-list">'+(ts.length?ts.slice(0,30).map(t=>row(t,true)).join(''):'<button type="button" class="quadrant-empty" data-new-priority="'+prio+'">'+icon('plus')+'新建</button>')+'</div></section>';
 const cells=[
  cell('重要 · 不紧急',q(true,false),'q-in','high'),
  cell('重要 · 紧急',q(true,true),'q-iu','high'),
  cell('不重要 · 不紧急',q(false,false),'q-nn','normal'),
  cell('不重要 · 紧急',q(false,true),'q-nu','normal')
 ];
 paintCalendar([{sel:'.matrix-grid > .quadrant',parts:cells}],()=>'<div class="matrix-grid">'+cells.join('')+'</div>');
}
// 看板视图（参照滴答清单）：按优先级三列，卡片拖到另一列即改优先级。
// 课程是固定时间表，不进看板；完成/搜索/分类过滤与清单一致。
function renderBoard(){
 const ts=viewTasks().filter(t=>!isCourseBlock(t)&&(showCompleted||!t.done)&&matchesStatus(t));
 const cardOf=t=>'<div class="board-card" draggable="true" data-drag-task="'+esc(t.id)+'">'+row(t,true)+'</div>';
 const fillQueue=[],colRows=[];
 const col=(prio,title,idx)=>{
  const items=ts.filter(t=>(t.priority||'normal')===prio);
  const head='<h3 class="list-group-title">'+title+'<span>'+items.length+'</span></h3>';
  const cards=items.map(cardOf);
  colRows[idx]=items.length?{head,sel:'.board-card',items:cards}:null;
  // 只在新视图首绘时分批填充。更新已有列时比较完整内容，避免清空后重建。
  const soft=window.nanqiRenderMode!=='gpu'&&calKey!==calBase&&items.length>BOARD_FIRST_CARDS;
  const shown=soft?cards.slice(0,BOARD_FIRST_CARDS):cards;
  if(soft)fillQueue.push({prio,part:idx,full:'<section class="board-column'+(prio==='high'?' q-iu':'')+'" data-priority="'+prio+'">'+head+'<div class="board-list">'+cards.join('')+'</div></section>',rows:colRows[idx]});
  return '<section class="board-column'+(prio==='high'?' q-iu':'')+'" data-priority="'+prio+'">'+head+'<div class="board-list">'+(items.length?shown.join(''):'<button type="button" class="quadrant-empty" data-new-priority="'+prio+'">'+icon('plus')+'新建</button>')+'</div></section>';};
 const cols=[col('high','重要',0),col('normal','普通',1),col('low','低',2)];
 paintCalendar([{sel:'.board-grid > .board-column',parts:cols,rows:colRows}],()=>'<div class="board-grid">'+cols.join('')+'</div>');
 if(fillQueue.length){
  for(const entry of fillQueue)calRows[0][entry.part]=null;
  scheduleBoardFill(fillQueue);
 }
 return cols;
}
// 日程视图（v0.6.3，参照滴答清单「日程」）：窗口内的全部事项（含课表）按天分组、
// 组内按开始时间排序；左侧日期列 + 右侧时间列表。点击条目编辑，不提供拖拽落点。
function renderAgenda(){
 const days=Array.from({length:14},(_,i)=>add(anchor,i));
 let ts=viewTasks();
 if(!showCompleted)ts=ts.filter(t=>!t.done);
 const byDay=new Map();
 for(const t of ts){const b=byDay.get(t.date);if(b)b.push(t);else byDay.set(t.date,[t]);}
 const parts=days.map(d=>{
  const k=key(d),items=byDay.get(k)||[];
  if(!items.length)return '';
  return '<section class="agenda-day'+(k===today()?' today':'')+'"><div class="agenda-date"><b>'+d.getDate()+'</b><span>'+['周日','周一','周二','周三','周四','周五','周六'][d.getDay()]+'</span></div><div class="agenda-list">'+items.map(agendaItem).join('')+'</div></section>';
 }).filter(Boolean);
 const blank=empty(query?'未找到匹配的计划':'这段时间还没有计划');
 paintCalendar([{sel:'.agenda-view > *',parts:parts.length?parts:[blank]}],()=>'<div class="agenda-view">'+(parts.join('')||blank)+'</div>');
}
function agendaItem(t){
 const end=minToTime(Math.min(timeToMin(t.time)+Math.max(t.duration,25),1439));
 return '<button class="agenda-item'+(t.done?' done':'')+'" data-task="'+esc(t.id)+'" style="'+style(t)+'" title="'+esc(t.title+' · '+t.time+' – '+end)+'"><span class="agenda-time">'+esc(t.time)+' – '+end+'</span><i class="agenda-dot" aria-hidden="true"></i><span class="agenda-main"><strong>'+esc(t.title)+(t.priority==='high'?' <span class="event-important" role="img" aria-label="重要">'+icon('flag')+'</span>':'')+(t.kind==='review'?' <span class="kind-badge">复习</span>':t.kind==='plan'?' <span class="kind-badge">计划</span>':'')+'</strong><span class="agenda-cat">'+esc(catShort(catOf(t.category)))+'</span></span></button>';
}
function row(t,withDate){
 if(!frameCache)return buildRow(t,withDate);
 const rows=snapshotCache.rows;
 let pair=rows.get(t);
 if(!pair){pair=[];rows.set(t,pair);}
 // Only search presence changes row markup (the locate button).
 const variant=(withDate?1:0)+(query?2:0);
 return pair[variant]??(pair[variant]=buildRow(t,withDate));
}
function buildRow(t,withDate){const c=catOf(t.category);const tags=(t.tags||[]).map(g=>'<button type="button" class="tag tag-plain'+(tagFilter===g?' active':'')+'" data-tag="'+esc(g)+'" title="按 #'+esc(g)+' 过滤">#'+esc(g)+'</button>').join('');
 // 番茄联动徽章：进行中的会话带脉冲点；今天的累计番茄数只在 >0 时出现（课程块除外）。
 const pomo=pomoState(),pomoCount=((pomo.tasks&&pomo.tasks[today()])||{})[t.id]||0;
 const pomoChips=isCourseBlock(t)?'':(pomo.active&&pomo.active.taskId===t.id?'<span class="pomo-chip running" title="番茄专注进行中"><i class="pomo-pulse" aria-hidden="true"></i>专注中</span>':'')+(pomoCount>0?'<span class="pomo-chip" title="今天完成 '+pomoCount+' 个番茄">'+icon('timer')+pomoCount+'</span>':'');
 // 课程与计划相互独立：课表块不是待办，没有「完成」圆圈、也没有过期红字
 // （二课/考试算计划，照旧有勾选与逾期样式）。
 const check=isCourseBlock(t)?'':'<button class="task-check'+(t.done?' checked':'')+'" style="--cat-c:'+c.color+'" data-toggle="'+esc(t.id)+'" aria-label="'+(t.done?'取消完成 ':'完成 ')+esc(t.title)+'">'+(t.done?icon('check'):'')+'</button>';
 return '<div class="task-row '+(t.done?'done':'')+(isOverdue(t)?' overdue':'')+'">'+check+'<div class="task-info" role="button" tabindex="0" data-task="'+esc(t.id)+'"><strong>'+esc(t.title)+(t.priority==='high'?' <span class="event-important" role="img" aria-label="重要">'+icon('flag')+'</span>':'')+(t.kind==='review'?' <span class="kind-badge">复习</span>':t.kind==='plan'?' <span class="kind-badge">计划</span>':'')+'</strong><p>'+(isOverdue(t)?'<span class="overdue-date">'+fmt(parse(t.date))+' · </span>':withDate?'<span class="due-date">'+fmt(parse(t.date))+' · </span>':'')+t.time+' · '+t.duration+' 分钟'+'</p><span class="tag" style="--cat-c:'+c.color+';background:'+c.bg+';color:'+c.ink+'">'+esc(catShort(c))+'</span>'+tags+pomoChips+'</div>'+(query?'<button type="button" class="icon-button task-locate" data-locate="'+esc(t.id)+'" title="在日历中定位" aria-label="在日历中定位">'+icon('pin')+'</button>':'')+'</div>';}
function empty(title,canAdd=!query){
 return '<div class="empty-state"><h3>'+title+'</h3>'+(canAdd?'<button class="secondary" data-action="new">'+icon('plus')+'新建</button>':'')+'</div>';
}
// 清单分组标题按「今天 / 明天 / 周X / M月D日」递进（参照滴答清单的日期分组习惯）。
function dayGroupTitle(d){const wd='周'+['日','一','二','三','四','五','六'][d.getDay()],diff=Math.round((d-parse(today()))/86400000);
 if(diff===0)return '今天 · '+wd;if(diff===1)return '明天 · '+wd;if(diff>1&&diff<7)return wd;return fmt(d)+' · '+wd;}
// ── 习惯打卡（今天视图的一个分区；数学在 habit-model.js，后端在 nanqi/habits.py）──
const HABITS=()=>window.NanqiHabits;
function habitRow(h){
 const t=today(),H=HABITS(),checked=!!(h.records&&h.records[t]),due=H.dueToday(h,t);
 const dots=H.weekDots(h,t).map(d=>'<i class="habit-dot'+(d.done?' done':d.future?' future':'')+(d.date===t?' today':'')+'" title="'+d.date+'"></i>').join('');
 const rate=H.adherence(h,t,30),streak=H.streak(h,t);
 return '<div class="habit-row"><button class="habit-check'+(checked?' checked':'')+(due?'':' notdue')+'" data-habit-check="'+esc(h.id)+'" aria-label="'+(checked?'取消打卡 ':'打卡 ')+esc(h.name)+'" title="'+(due?'打卡 / 取消今天':'今天不是打卡日')+'">'+(checked?icon('check'):'')+'</button><div class="habit-main"><button class="habit-name" data-habit-edit="'+esc(h.id)+'">'+esc(h.name)+'</button><p class="habit-meta">'+(streak?'连续 '+streak+' 天':'还没开始')+(rate!==null?' · 30 天 '+rate+'%':'')+'</p></div><div class="habit-dots" aria-hidden="true">'+dots+'</div></div>';
}
function habitsSection(){
 const habits=(state.habits||[]).filter(h=>!h.archived),t=today(),H=HABITS();
 const add='<button class="habit-add" data-habit-add>'+icon('plus')+'添加习惯</button>';
 if(!habits.length)return '<section class="today-group habits-section"><h3 class="list-group-title">习惯 <span>0</span></h3>'+add+'</section>';
 const due=habits.filter(h=>H.dueToday(h,t)),doneCount=due.filter(h=>h.records&&h.records[t]).length;
 return '<section class="today-group habits-section"><h3 class="list-group-title">习惯 <span>'+doneCount+'/'+due.length+'</span></h3>'+habits.map(habitRow).join('')+add+'</section>';
}
// ── 番茄专注（v0.5.0；借鉴 our-task 的 TomatoSet）────────────────────────────
// 数学在 pomodoro-model.js，后端在 nanqi/pomodoro.py。计时只锚定 startedAt：
// 剩余时间每秒重算一次，界面刷新或重启应用都不会丢会话；到点后如果已经
// 超时（比如休眠唤醒），下一次 tick 会自动把这次专注记进当天计数。
const POMO=()=>window.NanqiPomodoro;
let pomoTick=0,pomoFinishing=false,pomoIdleKind='work';
const pomoState=()=>(state&&state.pomodoro)||{config:{},days:{},active:null};
function pomoRemaining(){const p=pomoState();return p.active?POMO().remainingMs(p.active,p.config,Date.now()):null;}
function updatePomoBadge(){
 const badge=$('#pomo-badge');if(!badge)return;
 const r=pomoRemaining();
 // 每秒 tick 都会走到这里：隐藏时别再碰 textContent，否则徽章所在的头部会一直重绘。
 if(r===null){if(!badge.hidden)badge.hidden=true;return;}
 if(badge.hidden)badge.hidden=false;
 setText(badge,POMO().formatClock(r));
}
function pomoEnsureTick(){
 // 空闲时没有 1 秒定时器——番茄页关着也只多这一个布尔判断。
 if(pomoRemaining()!==null){if(!pomoTick)pomoTick=setInterval(pomoOnTick,1000);}
 else if(pomoTick){clearInterval(pomoTick);pomoTick=0;}
}
function pomoOnTick(){
 const r=pomoRemaining();updatePomoBadge();
 if($('#pomodoro-dialog').open)renderPomoDialog();
 if(r!==null&&r<=0)finishPomo();
}
async function startPomo(kind,taskId){
 const r=await run(()=>api.pomodoroStart(kind,taskId||null));
 if(!r)return;
 state=r;render();
}
async function finishPomo(){
 if(pomoFinishing)return;const p=pomoState();if(!p.active)return;
 pomoFinishing=true;
 const kind=p.active.kind,config=p.config||{},before=(p.days&&p.days[today()])||0;
 try{state=await api.pomodoroComplete();}catch(e){pomoFinishing=false;return;}
 pomoFinishing=false;
 if(kind==='work'){
  toast('专注完成！休息一下');
  pomoIdleKind=POMO().nextKind('work',before+1,config);
  if(config.autoStart)await startPomo(pomoIdleKind);
 }else{
  toast('休息结束，开始下一个专注吧');
  pomoIdleKind='work';
  if(config.autoStart)await startPomo('work');
 }
 render();
}
function renderPomoDialog(){
 const p=pomoState(),P=POMO(),active=p.active,config=p.config||{};
 $('#pomo-kind').textContent=P.KIND_NAMES[active?active.kind:pomoIdleKind];
 $('#pomo-kind').dataset.kind=active?active.kind:pomoIdleKind;
 $('#pomo-clock').textContent=P.formatClock(active?P.remainingMs(active,config,Date.now()):P.sessionMs(pomoIdleKind,config));
 const count=(p.days&&p.days[today()])||0,goal=config.dailyGoal||0;
 $('#pomo-today').textContent='今日专注 '+count+' 个'+(goal>0?' / 目标 '+goal+'（'+Math.min(100,Math.round(count/goal*100))+'%）':'');
 $('#pomo-start').hidden=!!active;
 $('#pomo-skip').hidden=!(active&&active.kind!=='work');
 $('#pomo-cancel').hidden=!active;
 $('#pomo-target-row').hidden=!!active;
 if(!active)$('#pomo-start').textContent='开始'+P.KIND_NAMES[pomoIdleKind];
}
function fillPomoTargets(){
 const options=state.tasks.filter(t=>!isCourseBlock(t)&&!t.done&&t.date<=today());
 $('#pomo-task').innerHTML='<option value="">不关联</option>'+options.slice(0,50).map(t=>'<option value="'+esc(t.id)+'">'+esc(t.title)+'</option>').join('');
}
function syncPomoSettings(){
 const config=pomoState().config||{};
 $('#pomo-duration').value=config.duration??25;$('#pomo-short').value=config.shortRest??5;
 $('#pomo-long').value=config.longRest??15;$('#pomo-interval').value=config.longRestInterval??4;
 $('#pomo-goal').value=config.dailyGoal??0;$('#pomo-auto').checked=!!config.autoStart;
 $('#pomo-error').textContent='';
}
function openPomodoro(){
 $('#pomo-error').textContent='';fillPomoTargets();syncPomoSettings();renderPomoDialog();
 openDialog($('#pomodoro-dialog'));
 pomoEnsureTick();
}
async function savePomoSettings(){
 const num=(el,low,high,name)=>{const v=Number(el.value);if(!Number.isInteger(v)||v<low||v>high)throw new Error(name+'须为 '+low+'–'+high+' 的整数');return v;};
 $('#pomo-error').textContent='';
 try{
  const r=await api.pomodoroConfig({
   duration:num($('#pomo-duration'),1,180,'番茄时长'),
   shortRest:num($('#pomo-short'),1,60,'短休息时长'),
   longRest:num($('#pomo-long'),1,120,'长休息时长'),
   longRestInterval:num($('#pomo-interval'),2,10,'长休息间隔'),
   dailyGoal:num($('#pomo-goal'),0,50,'每日目标'),
   autoStart:$('#pomo-auto').checked});
  state=r;render();toast('专注设置已保存');
 }catch(e){$('#pomo-error').textContent=e.message.replace(/^Error invoking remote method '[^']+': Error: /,'');}
}
// 搜索期间只保留进入搜索前的一个清单。恢复前比对完整分组，确保改动过的任务不会回退。
let searchReturn=null;
function reuseList(sections,rows){
 if(window.nanqiRenderMode!=='software'||view!=='calendar'||mode!=='list')return false;
 const cal=$('#calendar');
 if(query){
  const originalKey=calBase.slice(0,-query.length);
  if(!searchReturn&&calKey===originalKey&&!fillRAF&&cal.firstElementChild?.matches('.list-view')
    &&calRows[0].reduce((n,group)=>n+(group?.items.length||0),0)<=1500){
   searchReturn={key:calKey,element:cal.firstElementChild,parts:calCache[0],scroll:cal.scrollTop};
  }
  return false;
 }
 const saved=searchReturn;
 searchReturn=null;
 if(!saved||saved.key!==calBase||saved.parts.length!==sections.length||
    !sections.every((html,i)=>html===saved.parts[i]))return false;
 cancelFill();
 cal.replaceChildren(saved.element);
 calKey=calBase;calCache=[sections.slice()];calRows=[rows.slice()];
 cal.scrollTop=saved.scroll;
 return true;
}
function renderList(pending){
 // 区块 = .list-view 的直接子节点（按天分组 / 提醒行 / 空状态）。分组数量一变就整块重建，
 // 否则只重写内容变了的组。
 if(view==='inbox'){
  const visible=new Map(filtered().map(t=>[t.id,t]));
  const hs=pending.filter(h=>visible.has(h.taskId)).reverse();
  const rows=hs.map(h=>{const t=visible.get(h.taskId);
   if(h.homeworkStage==='assign')return '<div class="reminder-row"><h3>'+esc(t.title)+' 已下课</h3><div class="actions"><button class="small-button" data-reminder="'+esc(t.id)+'" data-action="homework">添加作业待办</button><button class="text-button" data-reminder="'+esc(t.id)+'" data-action="dismiss">没有作业</button></div></div>';
   const label=h.homeworkStage==='submit'?'明天交作业 · '+esc(t.homeworkCourse||'')+' · ':'';
   return '<div class="reminder-row"><h3>'+label+esc(t.title)+'</h3><p>'+t.date+' '+t.time+' · '+esc(catOf(t.category).name)+'</p><div class="actions"><button class="small-button" data-reminder="'+t.id+'" data-action="done">'+icon('check')+'完成</button>'+(t.reminder<0?'':'<button class="small-button" data-reminder="'+t.id+'" data-action="snooze">10 分钟后提醒</button>')+'<button class="text-button" data-reminder="'+t.id+'" data-action="dismiss">知道了</button></div></div>';});
  const blank=empty('没有待处理的提醒',false);
  paintCalendar([{sel:'.list-view > *',parts:hs.length?rows:[blank]}],()=>'<div class="list-view">'+(hs.length?rows.join(''):blank)+'</div>');return;
 }
 let ts=viewTasks();
 if(view!=='done')ts=ts.filter(matchesStatus);

 // 分组内容按日期建索引：原来是每个分组各扫一遍整份列表（28 个组 × N 项）。
 const byDay=new Map();if(view!=='today')for(const t of ts){const b=byDay.get(t.date);if(b)b.push(t);else byDay.set(t.date,[t]);}

 const parts=[],counts=[],rowsArr=[];
 if(view==='today'){
  const overdue=ts.filter(isOverdue),current=ts.filter(t=>t.date===today()&&!isCourseBlock(t));
  // 「今天」是待办视角：课程节次在日历视图按时间块呈现，不作为待办行混进这里。
  if(overdue.length){const items=overdue.map(row);const head='<h3 class="list-group-title">逾期未完成 <span>'+overdue.length+'</span></h3>';parts.push('<section class="today-group overdue-group">'+head+items.join('')+'</section>');rowsArr.push({head,sel:'.task-row',items});}
  if(current.length){const items=current.map(row);const head='<h3 class="list-group-title">今天 <span>'+current.length+'</span></h3>';parts.push('<section class="today-group">'+head+items.join('')+'</section>');rowsArr.push({head,sel:'.task-row',items});}
  parts.push(habitsSection());rowsArr.push(null);
 }else for(const [d,items] of byDay){const itemRows=items.map(row);counts.push(items.length);const head='<h3 class="list-group-title">'+dayGroupTitle(parse(d))+'<span>'+items.length+'</span>'+(view==='calendar'?'<button type="button" class="list-day-add" data-new-date="'+d+'" aria-label="'+d+' 添加计划">'+icon('plus')+'添加计划</button>':'')+'</h3>';parts.push('<section class="list-day-group" data-list-date="'+d+'">'+head+itemRows.join('')+'</section>');rowsArr.push({head,sel:'.task-row',items:itemRows});}
 const emptyTitle=view==='done'||listStatus==='done'?'还没有已完成的计划':listStatus==='todo'?'当前没有待办计划':'这段时间还没有计划';
 const blank=empty(query?'未找到匹配的计划':emptyTitle,view!=='done'&&listStatus!=='done'&&!query);
 const sections=parts.length?parts:[blank];
 if(reuseList(sections,rowsArr))return {kind:'list',key:view,parts:sections};
 let shown=sections,shownRows=rowsArr,fillQueue=null;
 // 渐进填充：行数超首屏预算时先画前几个整组，剩余组分帧追加（软件渲染专属）。
 if(window.nanqiRenderMode!=='gpu'&&calKey!==calBase&&counts.length>1){
  let rows=0,cut=0;
  while(cut<counts.length&&(rows===0||rows+counts[cut]<=FILL_FIRST_ROWS)){rows+=counts[cut];cut++;}
  if(cut<counts.length){
   shown=parts.slice(0,cut);
   shownRows=rowsArr.slice(0,cut);
   fillQueue=parts.slice(cut).map((html,offset)=>({html,rows:counts[cut+offset],decomp:rowsArr[cut+offset]||null}));
  }
 }
 paintCalendar([{sel:'.list-view > *',parts:shown,rows:shownRows}],()=>'<div class="list-view">'+(shown.join('')||blank)+'</div>');
 if(fillQueue)scheduleListFill(fillQueue);
 return {kind:'list',key:view,parts:sections};
}
// ── 标签筛选（v0.5.0）：侧栏「常用标签」+ 任务上的 #标签可点击 ──────────────
// 只统计计划（课表块没有标签）；top 8，点击即切换 tagFilter，再点一次取消。
function topTags(){
 if(frameCache&&snapshotCache.tags)return snapshotCache.tags;
 const counts=new Map();
 for(const t of state.tasks){if(isCourseBlock(t))continue;for(const g of t.tags||[])counts.set(g,(counts.get(g)||0)+1);}
 const tags=[...counts.entries()].sort((a,b)=>b[1]-a[1]).slice(0,8);
 if(frameCache)snapshotCache.tags=tags;
 return tags;
}
function renderSidebarTags(){
 const block=$('#sidebar-tags'),label=$('#tags-label');if(!block)return;
 const tags=topTags();
 setHidden(label,!tags.length);setHidden(block,!tags.length);
 setHTML(block,tags.map(([g,n])=>'<button type="button" class="tag-chip'+(tagFilter===g?' active':'')+'" data-tag="'+esc(g)+'">#'+esc(g)+'<span>'+n+'</span></button>').join(''));
}
function renderMini(){
 const year=mini.getFullYear(),month=mini.getMonth();
 const title=year+'年 '+(month+1)+'月',label=$('#mini-label');
 setText(label,title);
 setAttr(label.parentElement,'aria-label','编辑侧栏日历年月，当前为'+title);
 setDisabled($('#mini-prev'),year===1&&month===0);
 setDisabled($('#mini-next'),year===9999&&month===11);
 const start=new Date(mini);start.setDate(1);
 const first=monday(start);
 // 原来的写法对 42 个格子各扫一遍全部任务（state.tasks.some），任务多时是 42×N 次比较。
 // 改成一次遍历建「有未完成计划的日期」集合，结果一致但只在任务数上线性。
 let pendingDays=frameCache?.pendingDays;
 if(!pendingDays){
  pendingDays=new Set();
  for(const task of state.tasks)if(!task.done)pendingDays.add(task.date);
 }
 setHTML($('#mini-days'),Array.from({length:42},(_,i)=>{
  const d=add(first,i),k=key(d);
  if(d.getFullYear()<1||d.getFullYear()>9999)return '<span></span>';
  return '<button data-mini="'+k+'" class="'+(d.getMonth()!==month?'outside ':'')+(k===selected?'selected ':'')+(pendingDays.has(k)?'dot':'')+'" aria-label="'+k+'">'+d.getDate()+'</button>';
 }).join(''));
}
function renderPanel(force,weekCount,done){
 const d=parse(selected),ts=dayTasks(selected),planCount=ts.filter(t=>!isCourseBlock(t)).length;
 const pct=weekCount?Math.round(done/weekCount*100):0;
 const weekday='周'+['日','一','二','三','四','五','六'][d.getDay()];
 const heading='<div class="panel-heading"><div class="panel-date"><h2 class="panel-title">'+fmt(d)+'</h2><div class="panel-subtitle">'+weekday+' · '+planCount+' 项计划</div></div>'+dayNav()+'</div>';
 const list='<div class="panel-list">'+(ts.length?ts.map(row).join(''):'<div class="empty-panel">当天无计划</div>')+'</div>';
 const addButton='<button class="panel-add" data-new-date="'+selected+'">'+icon('plus')+'添加计划</button>';
 const progress='<div class="week-focus"><h3>本周进度</h3><p><strong>'+pct+'<span class="week-unit">%</span></strong><span class="week-total">'+done+' / '+weekCount+' 已完成</span></p><div class="progress-track"><i style="width:'+pct+'%"></i></div></div>';
 setHTML($('#day-panel'),'<div class="day-panel-inner">'+heading+list+addButton+'</div>'+progress,force);
}
function setView(v){view=v;if(v==='today')selected=today();render();}
function setCalendarMode(nextMode){
 mode=nextMode;
 localStorage.setItem('nanqi.mode',mode);
 setView('calendar');
}
$('#inbox-button').addEventListener('click',()=>setView('inbox'));
// 日期前后翻页：原来只能在迷你月历上点日期，或者用「上一段/下一段」跳整周。
// 用户在「今天」视图里想看看昨天、明天，没有就近的按钮。这里补上。
function shiftDay(delta){const next=add(parse(selected),delta);selected=key(next);mini=parse(selected);render();}
function dayNav(){return '<div class="day-nav"><button class="icon-button" data-shift="-1" aria-label="前一天" title="前一天">'+icon('left')+'</button><button class="text-button" data-shift="0" title="回到今天">今天</button><button class="icon-button" data-shift="1" aria-label="后一天" title="后一天">'+icon('right')+'</button></div>';}
// ── 编辑器：自由文本 + 自然语言识别 + ⋯ 弹出面板 ────────────────────────────
// 输入的第一行被 quickparse.js 拆成 日期/时间/重复/标签/分类 等字段；
// 弹出面板的控件在「用户没手动改过」时跟随识别结果，手动改过就以用户为准。
const timeToMin=t=>+t.slice(0,2)*60+ +t.slice(3);
const minToTime=m=>String(Math.floor(m/60)).padStart(2,'0')+':'+String(m%60).padStart(2,'0');
const KIND_NAMES={schedule:'日程',plan:'计划',review:'复习计划'};
let manual={},attachmentsDraft=[],repeatUntilAuto=true,popoverSyncing=false,editorDefaults={},originalEnd="";
function effectiveParse(){const f=$('#task-form');return window.NanqiQuick.parse(f.elements.quick.value,{categories:catList()});}
function renderChips(parsed){
 const d=parsed.detected,chips=[];
 const label={'daily':'每天','weekdays':'工作日','weekly':'每周','monthly':'每月','yearly':'每年'}[parsed.repeat&&parsed.repeat.frequency];
 if(d.date)chips.push('日期 '+parsed.date);
 if(d.time)chips.push('时间 '+parsed.time+(d.endTime?' – '+parsed.endTime:''));
 if(d.repeat&&parsed.repeat)chips.push('重复 '+label+(parsed.repeat.until?' 至 '+parsed.repeat.until:''));
 if(d.reminder)chips.push(parsed.reminder===-1?'不提醒':parsed.reminder===0?'提醒 开始时':'提醒 提前 '+parsed.reminder+' 分钟');
 if(d.priority)chips.push('重要');
 if(d.kind)chips.push(KIND_NAMES[parsed.kind]);
 if(d.category)chips.push('分类 '+catShort(catOf(parsed.category)));
 if(d.tags)chips.push(parsed.tags.map(t=>'#'+t).join(' '));
 $('#parsed-chips').innerHTML=chips.length?'<span class="chips-label">已识别</span>'+chips.map(c=>'<span class="chip">'+esc(c)+'</span>').join(''):'';
}
function renderPreview(){
 const f=$('#task-form'),text=f.elements.quick.value,box=$('#quick-preview');
 if(!text.trim()){box.hidden=true;box.innerHTML='';return;}
 box.hidden=false;box.innerHTML=window.NanqiMarkdown.render(text);
}
function renderAttachments(){
 $('#attachment-list').innerHTML=attachmentsDraft.length?attachmentsDraft.map((a,i)=>'<span class="attachment-chip"><button type="button" class="attachment-name" data-open-attachment="'+i+'" title="打开附件">'+esc(a.name)+'</button><button type="button" class="attachment-remove" data-remove-attachment="'+i+'" aria-label="移除附件">'+icon('close')+'</button></span>').join(''):'';
}
function syncPopover(parsed){
 const f=$('#task-form');popoverSyncing=true;
 try{
  const fields=window.NanqiEditor.autoFields(parsed,editorDefaults,manual);
  for(const [name,value] of Object.entries(fields)){
   if(name==='repeat'&&editing)continue;
   if(name==='priority')f.elements.priority.checked=value;
   else f.elements[name].value=value;
  }
  if(!manual.repeatUntil)repeatUntilAuto=!(parsed.repeat&&parsed.repeat.until);
 }finally{popoverSyncing=false;}
 syncEditorVisibility();syncEditorHint();
}
function syncEditorVisibility(){
 const f=$('#task-form'),kind=f.elements.kind.value,repeat=f.elements.repeat.value,ranged=!editing&&repeat!=='1';
 $('#exam-date-field').hidden=kind!=='review'||!!editing;
 $('#repeat-field').hidden=!!editing;
 $('#repeat-until-field').hidden=!ranged;f.elements.repeatUntil.disabled=!ranged;
 if(ranged&&repeatUntilAuto&&!manual.repeatUntil){
  const start=f.elements.date.value||today();
  f.elements.repeatUntil.value=key(add(parse(start),repeat==='weekly'?83:repeat==='monthly'?183:repeat==='yearly'?730:29));
 }
 f.elements.repeatUntil.min=f.elements.date.value;
}
function syncEditorHint(){
 const f=$('#task-form');
 if(editing){$('#form-hint').textContent='';return;}
 const repeat=f.elements.repeat.value,start=f.elements.date.value,until=f.elements.repeatUntil.value;
 if(repeat==='1'){$('#form-hint').textContent='';return;}
 const days=start&&until?(Date.parse(until+'T00:00:00Z')-Date.parse(start+'T00:00:00Z'))/86400000+1:0;
 let count=days;
 if(repeat==='weekdays'&&days>0){count=Math.floor(days/7)*5;const firstDay=parse(start).getDay();for(let i=0;i<days%7;i++)if((firstDay+i)%7!==0&&(firstDay+i)%7!==6)count++;}
 if(repeat==='weekly'&&days>0)count=Math.floor((days-1)/7)+1;
 if((repeat==='monthly'||repeat==='yearly')&&days>0){
  // 与后端 _month_dates 相同的月末截断：每个落点独立按首日截断，防止越截越早。
  const step=repeat==='monthly'?1:12,base=parse(start),limit=parse(until),day=base.getDate();
  let y=base.getFullYear(),m=base.getMonth(),moment=base;count=0;
  while(moment<=limit&&count<=10000){count++;const next=y*12+m+step;y=Math.floor(next/12);m=next%12;moment=new Date(y,m,Math.min(day,new Date(y,m+1,0).getDate()));}
 }
 const label={daily:'每日',weekdays:'工作日',weekly:'每周',monthly:'每月',yearly:'每年'}[repeat];
 $('#form-hint').textContent=days<=0?'请选择不早于开始日期的结束日期。':count===0?'所选日期范围内没有匹配的日子，请调整日期。':count>10000?'最多生成 10000 项，请缩短日期范围。':'将创建 '+count+' 项'+label+'计划';
}
$('#quick-input').addEventListener('input',()=>{const parsed=effectiveParse();renderChips(parsed);renderPreview();syncPopover(parsed);});
function setEditorOptions(open){
 $('#extras-popover').hidden=!open;
 $('#more-options').setAttribute('aria-expanded',String(open));
}
$('#more-options').onclick=()=>setEditorOptions($('#extras-popover').hidden);
// ── AI 解析：把输入框里的自然语言交给本地 Qwen3-0.6B ──────────────────────────
// 协议是「提交任务 → 轮询状态」：本地推理要几十秒，后端只在主线程排队就返回。
// 推理是 SSE 流式的：job.partial 带着模型已生成的 JSON 前缀随 aiStatus 陆续回来，
// 前端从里抠出「已完成」的字段边生成边填进气泡；最终结果与规则解析合并后落定。
// 这样用户手动改过的字段（manual）自始至终不会被覆盖。
let aiBusy=false;
function mergeAi(ai,base){
 // AI 没提到的字段沿用规则解析的结果；detected 标志决定气泡里显示哪些「已识别」。
 return {
  title:ai.title||base.title,notes:ai.notes??base.notes,
  date:ai.date||base.date,time:ai.time||base.time,endTime:ai.endTime||base.endTime,
  repeat:ai.repeat&&ai.repeat!=='1'?{frequency:ai.repeat,until:null}:ai.repeat==='1'?null:base.repeat,
  reminder:ai.reminder!=null?ai.reminder:base.reminder,
  priority:ai.priority==='high'?'high':base.priority,
  tags:ai.tags&&ai.tags.length?ai.tags:base.tags,
  category:ai.category||base.category,kind:ai.kind||base.kind,
  detected:{date:!!ai.date||!!base.detected.date,time:!!ai.time||!!base.detected.time,endTime:!!ai.endTime||!!base.detected.endTime,
   repeat:(!!ai.repeat&&ai.repeat!=='1')||!!base.detected.repeat,reminder:ai.reminder!=null||!!base.detected.reminder,
   priority:ai.priority==='high'||!!base.detected.priority,tags:(!!ai.tags&&ai.tags.length>0)||!!base.detected.tags,
   category:!!ai.category||!!base.detected.category,kind:!!ai.kind||!!base.detected.kind},
 };
}
function applyMerge(merged){renderChips(merged);renderPreview();syncPopover(merged);}
function applyAiResult(ai){
 const f=$('#task-form'),merged=mergeAi(ai,effectiveParse());
 const first=merged.title||f.elements.quick.value.split('\n')[0]||'';
 const body=merged.notes??'';
 f.elements.quick.value=body?first+'\n'+body:first;
 applyMerge(merged);
}
// JSON 按 schema 固定顺序生成，每个字段只在引号闭合后才算「已完成」；
// 取每个字段的首个匹配（notes 的正文里若引用了 JSON 片段不会反向污染）。
function aiPartialFields(partial){
 const ai={};
 const strRe=new RegExp('"(title|notes|date|time|endTime|repeat|kind|priority|category|event)":\\s*"((?:[^"\\\\]|\\\\.)*)"','g');
 for(const m of partial.matchAll(strRe)){
  if(m[1] in ai)continue;
  try{ai[m[1]==='event'?'title':m[1]]=JSON.parse('"'+m[2]+'"');}catch(e){}
 }
 const reminder=/"reminder":\s*(-?\d+|null)(?=\s*[,}])/.exec(partial);
 if(reminder&&reminder[1]!=='null'&&!("reminder" in ai))ai.reminder=+reminder[1];
 const tags=/"tags":\s*(\[[^\]]*\])/.exec(partial);
 if(tags&&!("tags" in ai)){try{ai.tags=JSON.parse(tags[1]);}catch(e){}}
 return ai;
}
function applyAiPartial(partial){
 if(!$('#editor').open)return;
 const ai=aiPartialFields(partial);
 if(Object.keys(ai).length)applyMerge(mergeAi(ai,effectiveParse()));
}
// 多轮追问：一次 AI 解析完成后，把编辑器当前状态（含 AI 合并结果与手动改动）
// 快照下来；用户接着在输入框里写追问（如「改到周六」）再点 AI，就带着这份快照
// 走 task 编辑语义——「没提到的字段沿用原值」。面板关闭即清空；静置 10 分钟后
// 上下文视为过期，再点 AI 按全新解析处理。
let aiContext=null,aiContextAt=0;
function editorContext(){
 const f=$('#task-form'),quick=f.elements.quick.value.trim(),nl=quick.indexOf('\n');
 return {
  title:nl>=0?quick.slice(0,nl).trim():quick,
  notes:nl>=0?quick.slice(nl+1).trim():'',
  date:f.elements.date.value,time:f.elements.time.value,endTime:f.elements.endTime.value,
  repeat:f.elements.repeat.value,reminder:Number(f.elements.reminder.value),
  kind:f.elements.kind.value,priority:f.elements.priority.checked?'high':'normal',
  tags:f.elements.tags.value.trim().split(/[\s,，、]+/).filter(Boolean),
  category:f.elements.category.value,
 };
}
$('#editor').addEventListener('close',()=>{aiContext=null;aiContextAt=0;});
async function pollAiJob(){
 const started=Date.now();let seen='';
 while(Date.now()-started<300000){
  const st=await api.aiStatus(),job=st&&st.job;
  if(job&&job.state==='done')return job;
  if(job&&job.state==='error')throw new Error(job.error||'AI 解析失败');
  if(!job||job.state!=='running')break;
  if(job.partial&&job.partial!==seen){seen=job.partial;applyAiPartial(job.partial);}
  await new Promise(r=>setTimeout(r,300));
 }
 throw new Error('AI 解析超时，请重试');
}
$('#ai-parse').onclick=async()=>{
 if(aiBusy)return;
 const text=$('#quick-input').value.trim();
 if(!text){toast('请输入计划内容');return;}
 const btn=$('#ai-parse');aiBusy=true;btn.disabled=true;btn.textContent='…';
 try{
  const stale=Date.now()-aiContextAt>600000;
  const task=(editing||(aiContext&&!stale))?editorContext():null;
  await api.aiParse({text,task});
  const job=await pollAiJob();
  if($('#editor').open){applyAiResult(job.result);aiContext=editorContext();aiContextAt=Date.now();}
  toast('AI 解析完成');
 }catch(e){toast(e.message.replace(/^Error invoking remote method '[^']+': Error: /,''));}
 finally{aiBusy=false;btn.disabled=false;btn.textContent='AI';}
};
// AI 快捷动作：对编辑器里的当前内容一键完成一件事——推迟（建议更合适的开始
// 时间）、拆分（子步骤写入备注）、起标题（改写得更简洁）。结果只落回编辑器
// 供确认，不直接保存；完成后的状态会刷新多轮追问的上下文快照。
async function runAiAction(action,btn){
 if(aiBusy)return;
 const text=$('#quick-input').value.trim();
 if(!text){toast('请输入计划内容');return;}
 aiBusy=true;btn.disabled=true;const label=btn.textContent;btn.textContent='…';
 try{
  await api.aiParse({text,task:editorContext(),action});
  const job=await pollAiJob();
  if($('#editor').open)applyAction(action,job.result);
  toast('AI 完成');
 }catch(e){toast(e.message.replace(/^Error invoking remote method '[^']+': Error: /,''));}
 finally{aiBusy=false;btn.disabled=false;btn.textContent=label;}
}
function applyAction(action,ai){
 const f=$('#task-form');
 if(action==='postpone'){
  // 推迟是用户的显式意图，直接改表单并标记 manual，避免气泡自动填充又改回去。
  if(ai.date){f.elements.date.value=ai.date;manual.date=true;}
  if(ai.time){f.elements.time.value=ai.time;manual.time=true;}
  if(ai.date||ai.time){renderChips(effectiveParse());renderPreview();syncEditorVisibility();}
  if(ai.reason)toast(ai.reason);
 }else if(action==='split'){
  const steps=(ai.steps||[]).slice(0,8);
  if(!steps.length){toast('AI 没有给出可用的步骤');return;}
  const quick=f.elements.quick.value.trimEnd();
  f.elements.quick.value=(quick?quick+'\n':'')+'- [ ] '+steps.join('\n- [ ] ');
  const parsed=effectiveParse();renderChips(parsed);renderPreview();syncPopover(parsed);
 }else if(action==='retitle'){
  if(!ai.title){toast('AI 没有给出可用的标题');return;}
  const quick=f.elements.quick.value,nl=quick.indexOf('\n');
  f.elements.quick.value=nl>=0?ai.title+'\n'+quick.slice(nl+1):ai.title;
  const parsed=effectiveParse();renderChips(parsed);renderPreview();syncPopover(parsed);
 }
 if($('#editor').open){aiContext=editorContext();aiContextAt=Date.now();}
}
for(const btn of document.querySelectorAll('[data-ai-action]')){
 btn.onclick=()=>runAiAction(btn.dataset.aiAction,btn);
}
// 用户在面板里手动改过的字段，之后不再被自动识别覆盖。
function markManual(e){if(popoverSyncing)return;const n=e.target.name;if(!n)return;manual[n]=true;if(n==='repeatUntil')repeatUntilAuto=false;syncEditorVisibility();syncEditorHint();}
$('#extras-popover').addEventListener('input',markManual);
$('#extras-popover').addEventListener('change',markManual);
$('#extras-popover').addEventListener('click',async e=>{
 const open=e.target.closest('[data-open-attachment]');
 if(open){const a=attachmentsDraft[+open.dataset.openAttachment];if(a)await run(()=>api.openAttachment(a.path));return;}
 const remove=e.target.closest('[data-remove-attachment]');
 if(remove){attachmentsDraft.splice(+remove.dataset.removeAttachment,1);renderAttachments();return;}
 if(e.target.closest('#add-attachments')){
  const picked=await run(()=>api.pickAttachments());
  if(picked&&picked.length){for(const a of picked)if(!attachmentsDraft.some(x=>x.path===a.path))attachmentsDraft.push(a);renderAttachments();}
 }
});
function fillCategoryOptions(selectedId){
 const f=$('#task-form'),select=f.elements.category;
 select.innerHTML=catList().map(c=>'<option value="'+esc(c.id)+'">'+esc(c.name)+'</option>').join('');
 select.value=catList().some(c=>c.id===selectedId)?selectedId:catList()[0].id;
}
function openEditor(t=null,date=selected,time='09:00',course=''){
 editing=t;manual={};repeatUntilAuto=true;popoverSyncing=false;
 attachmentsDraft=(t&&t.attachments||[]).map(a=>({name:a.name,path:a.path}));
 const f=$('#task-form');f.reset();
 f.elements.id.value=t?.id||'';
 const linked=t?.homeworkCourse||course;
 const courses=new Set(state.tasks.filter(canAssignHomework).map(x=>x.title));
 if(linked)courses.add(linked);
 f.elements.homeworkCourse.replaceChildren(new Option('无',''),...[...courses].map(name=>new Option(name,name)));
 f.elements.homeworkCourse.value=linked;
 f.elements.quick.value=t?t.title+(t.notes?'\n'+t.notes:''):'';
 fillCategoryOptions(t?.category||filter||catList()[0].id);
 if(course){
  fillCategoryOptions(catList().find(c=>!['course','er-course','exam'].includes(c.id))?.id);
  manual.category=true;
 }
 f.elements.kind.value=t?.kind&&KIND_NAMES[t.kind]?t.kind:'schedule';
 f.elements.date.value=t?.date||date;f.elements.time.value=t?.time||time;
 f.elements.endTime.value=t?minToTime((timeToMin(t.time)+t.duration)%1440):'';
 f.elements.reminder.value=String(t?t.reminder:course?-1:10);
 f.elements.priority.checked=t?.priority==='high';
 f.elements.tags.value=(t?.tags||[]).join(' ');
 f.elements.repeat.value='1';f.elements.repeatUntil.value='';f.elements.examDate.value='';
 originalEnd=f.elements.endTime.value;editorDefaults={};
 for(const name of ['date','time','endTime','reminder','category','tags','kind','repeat','repeatUntil'])editorDefaults[name]=f.elements[name].value;
 editorDefaults.priority=f.elements.priority.checked;
 if(t)for(const n of ['date','time','endTime','reminder','category','priority','tags','kind'])manual[n]=true;
 $('#editor-title').textContent=t?'编辑计划':'新建计划';$('#delete-task').hidden=!t;$('#form-error').textContent='';
 setEditorOptions(!!course);renderAttachments();
 const parsed=effectiveParse();renderChips(parsed);renderPreview();syncEditorVisibility();syncEditorHint();
 openDialog($('#editor'));setTimeout(()=>f.elements.quick.focus(),50);
}
// 保存由 beginTaskAction 立即提交。动画只装饰已确认的结果，失败或取消无需回滚 DOM。
function celebrateComplete(id){
 if(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches)return;
 playCompleteSound();
 requestAnimationFrame(()=>{
  for(const check of document.querySelectorAll('.task-check.checked[data-toggle]')){
   if(check.dataset.toggle!==id)continue;
   const row=check.closest('.task-row');
   check.classList.add('popping');
   row?.classList.add('strikethrough');
   setTimeout(()=>{check.classList.remove('popping');row?.classList.remove('strikethrough');},300);
  }
 });
}
// 完成音：WebAudio 现场合成两音上行，不引音频文件；gate 在「提醒声音」设置
// （与系统通知同一开关）。AudioContext 需要用户手势——勾选本身就是手势。
let audioCtx=null;
function playCompleteSound(){
 if(!state||!state.settings||!state.settings.sound)return;
 try{
  audioCtx=audioCtx||new (window.AudioContext||window.webkitAudioContext)();
  if(audioCtx.state==='suspended')audioCtx.resume();
  const t=audioCtx.currentTime,o=audioCtx.createOscillator(),g=audioCtx.createGain();
  o.type='sine';
  o.frequency.setValueAtTime(740,t);
  o.frequency.setValueAtTime(1175,t+0.09);
  g.gain.setValueAtTime(0.0001,t);
  g.gain.exponentialRampToValueAtTime(0.16,t+0.02);
  g.gain.setValueAtTime(0.16,t+0.12);
  g.gain.exponentialRampToValueAtTime(0.0001,t+0.3);
  o.connect(g);g.connect(audioCtx.destination);
  o.start(t);o.stop(t+0.32);
 }catch(e){/* 音频失败静默，不影响完成流程 */}
}
document.addEventListener('click',async e=>{
 const b=e.target.closest('button,[data-task],[data-tag],.day-cell,.hour-cell');if(!b)return;
 if(b.dataset.reminder){await run(()=>b.dataset.action==='done'?window.NanqiTaskActions.act(b.dataset.reminder,'complete'):api.reminderAction(b.dataset.reminder,b.dataset.action),'已更新提醒');return;}
 if(b.dataset.habitCheck){const h=(state.habits||[]).find(h=>h.id===b.dataset.habitCheck);if(h){const checked=!!(h.records&&h.records[today()]);const r=await run(()=>api.habitCheck(h.id,today(),!checked));if(r){state=r;render();}}return;}
 if(b.dataset.habitEdit){openHabitDialog((state.habits||[]).find(h=>h.id===b.dataset.habitEdit));return;}
 if(b.hasAttribute('data-habit-add')){openHabitDialog(null);return;}
 // #标签点击筛选：任务卡片里与侧栏「常用标签」的 chips 共用这一个分支。
 // 必须排在 dataset.task 之前——标签 chip 在 .task-info（role=button data-task）里面，
 // closest 命中的是 chip 自己，但分支顺序错了就会先打开编辑器。
 if(b.dataset.tag!==undefined){tagFilter=tagFilter===b.dataset.tag?null:b.dataset.tag;render();return;}
 if(b.dataset.locate){locateTask(b.dataset.locate);return;}
 if(b.dataset.task){const t=state.tasks.find(t=>t.id===b.dataset.task);if(t)openEditor(t);return;}
 if(b.dataset.toggle){
  const t=state.tasks.find(t=>t.id===b.dataset.toggle);
  if(t){
   const result=await run(()=>window.NanqiTaskActions.act(t.id,t.done?'reopen':'complete'));
   if(result&&!t.done&&!t.seriesId)celebrateComplete(t.id);
   return;
  }
 }
 if(b.dataset.newDate){selected=b.dataset.newDate;openEditor(null,selected);return;}
 if(b.dataset.view){if(view!==b.dataset.view||view==='today'&&selected!==today())setView(b.dataset.view);return;}
 if(b.dataset.mode){if(view!=='calendar'||mode!==b.dataset.mode)setCalendarMode(b.dataset.mode);return;}
 if(b.dataset.status){listStatus=b.dataset.status;render();return;}
 // 统计下钻：分类行→按分类过滤清单；柱子→跳到那天的清单。关掉统计后落到日历清单视图。
 if(b.dataset.statsCat){filter=b.dataset.statsCat;tagFilter=null;closeDialog($('#stats-dialog'));setCalendarMode('list');return;}
 if(b.dataset.statsDate){selected=b.dataset.statsDate;anchor=monday(parse(selected));mini=parse(selected);closeDialog($('#stats-dialog'));setCalendarMode('list');return;}
 if(b.dataset.category){
  filter=filter===b.dataset.category?null:b.dataset.category;
  if(b.closest('#category-popover')){
   setCategoryPopoverOpen(false);
   $('#other-categories').focus({preventScroll:true});
  }
  render();return;
 }
 if(b.dataset.mini){selected=b.dataset.mini;anchor=monday(parse(selected));mini=parse(selected);view='calendar';render();return;}
 if(b.dataset.shift!==undefined){const n=Number(b.dataset.shift);if(n===0){selected=today();mini=new Date();}else shiftDay(n);return;}
 if(b.dataset.select){selected=b.dataset.select;mini=parse(selected);render();return;}
 if(b.dataset.newPriority){openEditor();if(b.dataset.newPriority==='high')$('#task-form').elements.priority.checked=true;return;}
 if(b.dataset.action==='new'){openEditor();return;}
 if(b.dataset.action==='toggle-summary-range'){setCalendarMode(summaryIsWeekly()?'four':'week');return;}
 if(b.dataset.action==='stats'){openStats();return;}
 if(b.dataset.action==='pomodoro'){openPomodoro();return;}
 if(b.classList.contains('close-dialog')){closeDialog(b.closest('dialog'));return;}
 if(b.dataset.date){
  selected=b.dataset.date;
  if(b.dataset.time)openEditor(null,selected,b.dataset.time);
  // 四周点日下钻（v1.4.1）：点月格直接跳到那一周的周视图，锚点对齐周一。
  else if(mode==='four'){mini=parse(selected);anchor=monday(parse(selected));setCalendarMode('week');}
  else{mini=parse(selected);render();}
  return;
 }
});
document.addEventListener('dblclick',e=>{const cell=e.target.closest('.day-cell');if(cell&&!e.target.closest('button'))openEditor(null,cell.dataset.date);});
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'&&!$('#category-popover').hidden){
  e.preventDefault();
  setCategoryPopoverOpen(false);
  $('#other-categories').focus({preventScroll:true});
  return;
 }
 if((e.key==='Enter'||e.key===' ')&&e.target.matches('[role=button][data-task]')){e.preventDefault();e.target.click();}
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();$('#search-row').hidden=false;$('#search').focus();}
 // 无对话框时的效率键：N 新建；焦点在任务行上时 J/K 或上下箭头在行间移动，
 // D 勾选当前行，E 打开编辑器。焦点不在行上时方向键交给默认滚动；输入类
 // 元素里全部让路（N 也一样，打字优先）。
 if(!document.querySelector('dialog[open]')&&!['INPUT','TEXTAREA','SELECT'].includes(e.target.tagName)&&!e.ctrlKey&&!e.metaKey&&!e.altKey){
  const k=e.key.toLowerCase();
  if(k==='n'){e.preventDefault();openEditor();return;}
  const rows=document.querySelectorAll('.task-info[role=button]');
  const idx=Array.prototype.indexOf.call(rows,document.activeElement);
  if(idx<0)return;
  if(k==='e'){e.preventDefault();document.activeElement.click();return;}
  if(k==='d'){e.preventDefault();const chk=document.activeElement.closest('.task-row').querySelector('[data-toggle]');if(chk)chk.click();return;}
  if((k==='j'||e.key==='ArrowDown')&&idx<rows.length-1){e.preventDefault();rows[idx+1].focus();}
  else if((k==='k'||e.key==='ArrowUp')&&idx>0){e.preventDefault();rows[idx-1].focus();}
 }
});
function moveRange(days){anchor=add(anchor,days);selected=key(anchor);mini=parse(selected);render();}
$('#previous').onclick=()=>moveRange(mode==='week'?-7:mode==='agenda'?-14:-28);
$('#next').onclick=()=>moveRange(mode==='week'?7:mode==='agenda'?14:28);
$('#go-today').onclick=()=>{anchor=monday(new Date());selected=today();mini=new Date();if(view!=='calendar')view='today';render();};
function moveMiniMonth(offset){
 mini.setDate(1);
 mini.setMonth(mini.getMonth()+offset);
 renderMini();
}
$('#mini-prev').onclick=()=>moveMiniMonth(-1);
$('#mini-next').onclick=()=>moveMiniMonth(1);
window.NanqiDateTimePicker.monthEditor($('#mini-label').closest('button'),()=>mini,date=>{
 mini=date;
 if(state)renderMini();
});
$('#toggle-categories').onclick=()=>{categoriesExpanded=!categoriesExpanded;render();};
function positionCategoryPopover(popover,row){
 const gap=4,above=row.top-gap*2,below=innerHeight-row.bottom-gap*2;
 const openAbove=below<160&&above>below;
 popover.style.width=row.width+'px';
 popover.style.left=row.left+'px';
 popover.style.maxHeight=Math.min(260,openAbove?above:below)+'px';
 popover.style.top=openAbove?'auto':row.bottom+gap+'px';
 popover.style.bottom=openAbove?innerHeight-row.top+gap+'px':'auto';
}
function setCategoryPopoverOpen(open){
 const other=$('#other-categories'),popover=$('#category-popover');
 if(open)positionCategoryPopover(popover,other.getBoundingClientRect());
 setHidden(popover,!open);
 setAttr(other,'aria-expanded',String(open));
}
$('#other-categories').onclick=()=>setCategoryPopoverOpen($('#category-popover').hidden);
function dismissCategoryPopover(e){
 const popover=$('#category-popover');
 if(!popover.hidden&&!popover.contains(e.target)&&!$('#other-categories').contains(e.target))setCategoryPopoverOpen(false);
}
document.addEventListener('pointerdown',dismissCategoryPopover);
document.addEventListener('focusin',dismissCategoryPopover);
function updateCategoryPopoverPosition(){
 const popover=$('#category-popover');
 if(popover.hidden)return;
 const row=$('#other-categories').getBoundingClientRect(),sidebar=$('.sidebar-inner').getBoundingClientRect();
 if(row.bottom<=sidebar.top||row.top>=sidebar.bottom)setCategoryPopoverOpen(false);
 else positionCategoryPopover(popover,row);
}
$('.sidebar-inner').addEventListener('scroll',updateCategoryPopoverPosition);
window.addEventListener('resize',updateCategoryPopoverPosition);
$('#filter-label').onclick=()=>{filter=null;tagFilter=null;render();};
// 「一键添加」：先选这次要加什么（课表 / 二课 / 考试 / 文本），再打开对应网页。
// 网页里右下角的「一键添加」是通用的，会自己识别当前页面类型后导入。
// 课表与考试走统一身份认证（CAS）入口：没登录会显示统一登录页，登录后自动
// 回到教务系统；登录状态会保留在本机，下次无需重复输入。
const IMPORT_HINTS={schedule:'已打开教务系统，点右下角「一键添加」',ercourse:'已打开二课页面，点右下角「一键添加」',exam:'已打开教务系统，切到「考试安排」再点「一键添加」'};
$('#import-anything').onclick=()=>{$('#import-error').textContent='';openDialog($('#import-dialog'));};
for(const button of $$('#import-dialog [data-import]'))button.onclick=async()=>{
 const kind=button.dataset.import;
 // 手动计划：关掉选择弹窗，直接进编辑器（quickparse + AI 解析都在那边）。
 // 这里瞬时关不播退场——马上要开编辑器弹窗，两个弹窗交接不叠加动画。
 if(kind==='manual'){
  $('#import-dialog').close();
  openEditor();
  return;
 }
 if(kind==='paste'){
  // 与手动计划同样的交接：瞬时关选择弹窗，不叠加两个弹窗的动画。
  $('#import-dialog').close();
  openPaste();
  return;
 }
 if(kind==='text'){
  closeDialog($('#import-dialog'));
  const r=await run(()=>api.importText());
  if(r&&r.message)toast(r.message);
  return;
 }
 closeDialog($('#import-dialog'));
 const r=await run(()=>api.importFrom(kind));
 if(r!==null)toast(IMPORT_HINTS[kind]||'已打开页面，点右下角「一键添加」');
};
// ── 粘贴批量导入：多行文本，quickparse 规则先行、AI 兜底逐行 ─────────────────
// 每行先走毫秒级的规则解析（日期+时间+标题都认出来才算成）；认不出的行逐行
// 交给本地 Qwen3-0.6B（复用 aiParse 的「提交→轮询」协议），带进度提示，弹窗
// 关掉即中止。识别结果先预览，点「导入」才整批入库（坏行在后端按条跳过）。
let pasteDrafts=[],pasteFailed=0,pasteBusy=false;
function renderPastePreview(){
 const box=$('#paste-preview');
 if(!pasteDrafts.length){box.hidden=true;box.innerHTML='';return;}
 box.hidden=false;
 box.innerHTML=pasteDrafts.map(d=>{
  const meta=[d.date+' '+d.time];
  if(d.repeat)meta.push({daily:'每天',weekdays:'工作日',weekly:'每周',monthly:'每月',yearly:'每年'}[d.repeat.frequency]+(d.repeat.until?' 至 '+d.repeat.until:''));
  if(d.tags&&d.tags.length)meta.push(d.tags.map(t=>'#'+t).join(' '));
  return '<div class="paste-row"><span class="paste-row-title">'+esc(d.title)+'</span><span class="paste-row-meta">'+esc(meta.join(' · '))+'</span></div>';
 }).join('');
}
function openPaste(){
 pasteDrafts=[];pasteFailed=0;
 $('#paste-input').value='';$('#paste-preview').hidden=true;$('#paste-preview').innerHTML='';
 $('#paste-hint').textContent='';$('#paste-error').textContent='';$('#paste-progress').textContent='';
 $('#paste-import').disabled=true;
 openDialog($('#paste-dialog'));setTimeout(()=>$('#paste-input').focus(),50);
}
$('#paste-parse').onclick=async()=>{
 if(pasteBusy)return;
 const lines=window.NanqiPaste.splitLines($('#paste-input').value);
 if(!lines.length){toast('先粘贴几行日程文字');return;}
 pasteBusy=true;$('#paste-parse').disabled=true;$('#paste-error').textContent='';$('#paste-import').disabled=true;
 try{
  pasteDrafts=[];pasteFailed=0;
  const aiLines=[];
  for(const line of lines){
   const draft=window.NanqiPaste.quickDraft(line,{categories:catList()});
   if(draft)pasteDrafts.push(draft);else aiLines.push(line);
  }
  for(let i=0;i<aiLines.length;i++){
   if(!$('#paste-dialog').open)return; // 弹窗已关：剩下的行不再识别
   $('#paste-progress').textContent='AI 识别第 '+(i+1)+'/'+aiLines.length+' 行…';
   try{
    await api.aiParse({text:aiLines[i]});
    const job=await pollAiJob();
    const draft=window.NanqiPaste.aiDraft(job.result,aiLines[i]);
    if(draft)pasteDrafts.push(draft);else pasteFailed++;
   }catch(e){pasteFailed++;}
  }
  renderPastePreview();
  const parts=['共 '+lines.length+' 行：识别 '+pasteDrafts.length+' 项'];
  if(pasteFailed)parts.push(pasteFailed+' 行没认出，已跳过');
  $('#paste-hint').textContent=parts.join('，');
  $('#paste-import').disabled=!pasteDrafts.length;
  if(!pasteDrafts.length)$('#paste-error').textContent='没有识别出带日期和时间的日程。每行写一条（如「12月18日 15:00 开班会」）；装好本地 AI 后，规则认不出的行也能兜底。';
 }finally{pasteBusy=false;$('#paste-parse').disabled=false;$('#paste-progress').textContent='';}
};
$('#paste-import').onclick=async()=>{
 if(pasteBusy||!pasteDrafts.length)return;
 try{
  const r=await api.pasteImport(pasteDrafts);
  closeDialog($('#paste-dialog'));
  toast('已导入 '+r.imported+' 项日程'+(r.skipped?'，'+r.skipped+' 项无效已跳过':''));
 }catch(e){$('#paste-error').textContent=e.message.replace(/^Error invoking remote method '[^']+': Error: /,'');}
};
// ── 分类管理对话框 ─────────────────────────────────────────────────────────
async function catRun(fn){try{return await fn();}catch(e){$('#category-error').textContent=e.message.replace(/^Error invoking remote method '[^']+': Error: /,'');return null;}}
function renderCategoryList(){
 $('#category-list').innerHTML=catList().map(c=>'<div class="category-row" data-cat-row="'+esc(c.id)+'"><input type="color" value="'+esc(c.color)+'" aria-label="分类颜色" data-cat-color="'+esc(c.id)+'"><input class="category-name" maxlength="20" value="'+esc(c.name)+'" aria-label="分类名称" data-cat-name="'+esc(c.id)+'"><span class="category-count">'+state.tasks.filter(t=>t.category===c.id).length+' 项</span><button type="button" class="text-button category-delete" data-cat-delete="'+esc(c.id)+'" '+(catList().length<=1?'disabled':'')+'>删除</button></div>').join('');
}
$('#manage-categories').onclick=()=>{renderCategoryList();$('#category-error').textContent='';$('#new-category-name').value='';openDialog($('#categories-dialog'));};
$('#categories-dialog').addEventListener('change',async e=>{
 const id=e.target.dataset.catColor?e.target.dataset.catColor:e.target.dataset.catName;
 if(!id)return;
 const row=$('#categories-dialog [data-cat-row="'+CSS.escape(id)+'"]');
 const name=row.querySelector('[data-cat-name]').value.trim();
 const color=row.querySelector('[data-cat-color]').value;
 const r=await catRun(()=>api.saveCategory({id,name,color}));
 if(r){state=r;render();renderCategoryList();$('#category-error').textContent='';}
 else{const fresh=await catRun(()=>api.get());if(fresh){state=fresh;renderCategoryList();}}
});
$('#categories-dialog').addEventListener('click',async e=>{
 const del=e.target.closest('[data-cat-delete]');
 if(!del)return;
 const r=await catRun(()=>api.deleteCategory(del.dataset.catDelete));
 if(r){state=r;if(filter===del.dataset.catDelete)filter=null;render();renderCategoryList();$('#category-error').textContent='';}
});
$('#add-category').onclick=async()=>{
 const name=$('#new-category-name').value.trim();
 if(!name){$('#category-error').textContent='请填写分类名称';return;}
 const r=await catRun(()=>api.saveCategory({name}));
 if(r){state=r;render();renderCategoryList();$('#new-category-name').value='';$('#category-error').textContent='';}
};
$('#categories-dialog').addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.id==='new-category-name'){e.preventDefault();$('#add-category').click();}});
// ── 习惯管理对话框（新建 / 编辑 / 删除共用一个表单）─────────────────────────
let habitEditing=null;
function openHabitDialog(h){
 habitEditing=h||null;
 const f=$('#habit-form');f.reset();
 f.elements.id.value=h?.id||'';
 f.elements.name.value=h?.name||'';
 for(const cb of f.querySelectorAll('[data-weekday]'))cb.checked=!!(h&&h.weekdays.includes(Number(cb.dataset.weekday)));
 $('#habit-title').textContent=h?'编辑习惯':'新习惯';
 $('#habit-delete').hidden=!h;
 $('#habit-error').textContent='';
 openDialog($('#habit-dialog'));setTimeout(()=>f.elements.name.focus(),50);
}
$('#habit-form').onsubmit=async e=>{
 e.preventDefault();
 const f=e.target,weekdays=[...f.querySelectorAll('[data-weekday]')].filter(cb=>cb.checked).map(cb=>Number(cb.dataset.weekday));
 if(!weekdays.length){$('#habit-error').textContent='请至少选择一个重复日';return;}
 try{
  state=await api.habitSave({id:f.elements.id.value||undefined,name:f.elements.name.value.trim(),weekdays,
   records:habitEditing?.records||{},archived:habitEditing?.archived||false});
  closeDialog($('#habit-dialog'));render();toast(habitEditing?'习惯已更新':'习惯已添加');
 }catch(error){$('#habit-error').textContent=error.message.replace(/^Error invoking remote method '[^']+': Error: /,'');}
};
$('#habit-delete').onclick=async()=>{
 if(!habitEditing)return;
 const r=await run(()=>api.habitRemove(habitEditing.id),'习惯已删除');
 if(r){state=r;closeDialog($('#habit-dialog'));render();}
};
$('#habit-form').addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.name==='name'){e.preventDefault();e.target.form.requestSubmit();}});
// 番茄对话框按钮：开始（带可选目标）/ 跳过休息（直接进下一个专注）/ 放弃本次 / 保存设置。
$('#pomo-start').onclick=async()=>{
 const kind=pomoIdleKind,taskId=$('#pomo-task').value||null;
 pomoIdleKind='work';
 await startPomo(kind,taskId);
 renderPomoDialog();
};
$('#pomo-skip').onclick=async()=>{
 await run(()=>api.pomodoroCancel());
 pomoIdleKind='work';
 await startPomo('work',null);
};
$('#pomo-cancel').onclick=async()=>{
 const r=await run(()=>api.pomodoroCancel());
 if(r){state=r;render();renderPomoDialog();}
};
$('#pomo-save').onclick=savePomoSettings;
// ── 数据统计（参照滴答清单的统计页）───────────────────────────────────────────
// 「近 7 天完成」用 updatedAt 近似完成日：勾选完成时会刷新 updatedAt，之后
// 只读不改的完成项是准确的；对已完成项再编辑会让柱子偏移——本地数据没有
// 专门的「完成时间」字段，这是当前取舍。
function openStats(){
 if(!state)return;
 $('#stats-body').innerHTML=statsBody();
 openDialog($('#stats-dialog'));
}
function statsBody(){
 const plans=state.tasks.filter(t=>!isCourseBlock(t)),done=plans.filter(t=>t.done);
 const rate=plans.length?Math.round(done.length/plans.length*100):null;
 const habits=(state.habits||[]).filter(h=>!h.archived),H=HABITS();
 const rates=habits.map(h=>H.adherence(h,today(),30)).filter(r=>r!==null);
 const habitRate=rates.length?Math.round(rates.reduce((a,b)=>a+b,0)/rates.length):null;
 const bestStreak=habits.length?Math.max(...habits.map(h=>H.bestStreak(h,today()))):0;
 // 本周 / 上周 / 本月完成：与「近 7 天」同一口径——updatedAt 的落日即完成日
 // （本地数据没有独立的完成时刻字段，见下方注释）。
 const now=new Date(),weekStart=monday(new Date(now.getFullYear(),now.getMonth(),now.getDate()));
 const monthStart=new Date(now.getFullYear(),now.getMonth(),1),monthEnd=new Date(now.getFullYear(),now.getMonth()+1,1);
 const doneDay=t=>t.updatedAt?key(new Date(t.updatedAt)):null;
 const doneIn=(t,from,to)=>{const k=doneDay(t);return !!k&&k>=key(from)&&k<key(to);};
 const weekDone=done.filter(t=>doneIn(t,weekStart,add(weekStart,7))).length;
 const lastWeekDone=done.filter(t=>doneIn(t,add(weekStart,-7),weekStart)).length;
 const monthDone=done.filter(t=>doneIn(t,monthStart,monthEnd)).length;
 const days=Array.from({length:7},(_,i)=>{const d=add(parse(today()),i-6),k=key(d);
  return {d,k,count:plans.filter(t=>t.done&&t.updatedAt&&key(new Date(t.updatedAt))===k).length};});
 const maxCount=Math.max(1,...days.map(x=>x.count));
 // 统计可下钻：柱子跳到那天的清单，分类行按该分类过滤（真实 button，键盘原生可达）。
 const bars=days.map(x=>'<button type="button" class="stats-bar-col" data-stats-date="'+x.k+'" title="查看 '+x.k+' 的计划"><span class="stats-bar-num">'+(x.count||'')+'</span><div class="stats-bar-track"><i class="stats-bar-fill" style="height:'+Math.round(x.count/maxCount*100)+'%"></i></div><span class="stats-bar-label">'+(x.k===today()?'今天':'周'+'日一二三四五六'[x.d.getDay()])+'</span></button>').join('');
 const total=plans.length||1;
 const catRows=catList().map(c=>{const n=plans.filter(t=>t.category===c.id).length;
  return '<button type="button" class="stats-cat-row" data-stats-cat="'+esc(c.id)+'" title="按 '+esc(catShort(c))+' 过滤清单"><span class="stats-cat-name">'+esc(catShort(c))+'</span><div class="stats-cat-track"><i style="width:'+Math.round(n/total*100)+'%;background:'+c.color+'"></i></div><span class="stats-cat-num">'+n+'</span></button>';}).join('');
 const pomo=state.pomodoro||{},pomoDays=pomo.days||{},pomoConfig=pomo.config||{};
 const pomoToday=pomoDays[today()]||0,pomoTotal=Object.values(pomoDays).reduce((a,b)=>a+b,0),pomoGoal=pomoConfig.dailyGoal||0;
 const card=(label,value,unit)=>'<div class="stats-card"><span>'+label+'</span><strong>'+value+(unit?'<small>'+unit+'</small>':'')+'</strong></div>';
 return '<div class="stats-row">'
  +card('累计完成',done.length,'项')
  +card('计划完成率',rate===null?'—':rate+'<small>%</small>','')
  +card('习惯坚持率',habitRate===null?'—':habitRate+'<small>%</small>','')
  +'</div>'
  +'<div class="stats-row">'
  +card('本周完成',weekDone,'项')
  +card('上周完成',lastWeekDone,'项')
  +card('本月完成',monthDone,'项')
  +'</div>'
  +'<div class="stats-meta">'
  +'<span>番茄专注：今日 '+pomoToday+' 个'+(pomoGoal>0?' / 目标 '+pomoGoal:'')+' · 累计 '+pomoTotal+' 个</span>'
  +(bestStreak>0?'<span>习惯最长连续 '+bestStreak+' 天</span>':'')
  +'</div>'
  +'<h3 class="stats-heading">近 7 天完成</h3><div class="stats-bars">'+bars+'</div>'
  +'<h3 class="stats-heading">分类分布</h3><div class="stats-cats">'+catRows+'</div>';
}
// 三合一工具入口（v1.2）：桌面便签 / 内置浏览器 / 桌面时钟收进一个弹出面板，
// 顶栏不再各占一个按钮。点按钮开合；点面板外或按 Esc 关闭（归还焦点到按钮）。
const toolsButton=$('#tools-button');
const toolsPanel=$('#tools-panel');
function closeToolsPanel(){if(toolsPanel.hidden)return;toolsPanel.hidden=true;toolsButton.setAttribute('aria-expanded','false');}
toolsButton.addEventListener('click',()=>{
  const willOpen=toolsPanel.hidden;
  toolsPanel.hidden=!willOpen;
  toolsButton.setAttribute('aria-expanded',String(willOpen));
});
$('#tools-widget').addEventListener('click',()=>{closeToolsPanel();run(()=>api.openWidget());});
$('#tools-browser').addEventListener('click',()=>{closeToolsPanel();run(()=>api.openBrowser());});
$('#tools-clock').addEventListener('click',()=>{closeToolsPanel();run(()=>api.openClock());});
document.addEventListener('click',e=>{
  if(toolsPanel.hidden)return;
  if(toolsPanel.contains(e.target)||toolsButton.contains(e.target))return;
  closeToolsPanel();
});
document.addEventListener('keydown',e=>{
  if(e.key==='Escape'&&!toolsPanel.hidden){closeToolsPanel();toolsButton.focus();}
});
$('#open-mail').onclick=()=>run(()=>api.openMail());
$('#show-completed').onchange=e=>{showCompleted=e.target.checked;localStorage.setItem('nanqi.showCompleted',String(showCompleted));render();};
function jumpToDate(value){
 if(!/^\d{4}-\d{2}-\d{2}$/.test(value))return;
 selected=value;
 mini=parse(selected);
 anchor=monday(mini);
 render();
}
$('#jump-date').onchange=e=>jumpToDate(e.target.value);
$('#search-button').onclick=()=>{$('#search-row').hidden=!$('#search-row').hidden;if(!$('#search-row').hidden)$('#search').focus();};
// 搜索防抖（v0.5.0）：每个按键都全表过滤 + 整页重绘太浪费，停手 40ms 再渲染一次。
let searchTimer=0;
$('#search').oninput=e=>{clearTimeout(searchTimer);const v=e.target.value;searchTimer=setTimeout(()=>{const next=v.trim();if(query!==next){query=next;render();}},40);};
$('#clear-search').onclick=()=>{clearTimeout(searchTimer);query='';$('#search').value='';render();};
// 搜索结果定位（v1.4.2）：清单行上的图钉按钮，跳到那天的周视图并高亮任务，
// 不开编辑器——先看清上下文再决定是否编辑。与提醒定位共用 flashTask 通路。
function locateTask(id){
 const t=state.tasks.find(t=>t.id===id);
 if(!t){toast('这项计划已被删除');return;}
 selected=t.date;anchor=monday(parse(selected));mini=parse(selected);
 if(view!=='calendar'||mode!=='week')setCalendarMode('week');else render();
 flashTask(id);
}
$('#task-form').onsubmit=async e=>{
 e.preventDefault();if(busy)return;busy=true;const submit=e.target.querySelector('[type=submit]');submit.disabled=true;
 try{
  const f=e.target,parsed=effectiveParse(),title=(parsed.title||'').trim();
  if(!title)throw new Error('请输入计划内容');
  const tagsText=f.elements.tags.value.trim();
  const tags=(tagsText?tagsText.split(/[\s,，、]+/):parsed.tags).filter(Boolean).slice(0,10);
  const duration=window.NanqiEditor.duration(f.elements.time.value,f.elements.endTime.value,editing,originalEnd);
  const data={id:f.elements.id.value,title,notes:parsed.notes,date:f.elements.date.value,time:f.elements.time.value,duration,
   category:f.elements.category.value,reminder:Number(f.elements.reminder.value),priority:f.elements.priority.checked?'high':'normal',
   kind:f.elements.kind.value,homeworkCourse:f.elements.homeworkCourse.value,tags,attachments:attachmentsDraft,done:editing?.done||false};
  if(data.homeworkCourse&&['course','er-course','exam'].includes(data.category))throw new Error('作业待办请选择课程和考试以外的分类');
  const repeatValue=f.elements.repeat.value;
  const repeat=editing?1:repeatValue==='1'?1:{frequency:repeatValue,until:f.elements.repeatUntil.value};
  if(!editing&&repeatValue!=='1'&&(!f.elements.repeatUntil.value||f.elements.repeatUntil.value<data.date))throw new Error('请选择不早于开始日期的重复结束日期');
  state=await api.saveTask(data,repeat,!editing&&data.kind==='review'?f.elements.examDate.value:null);
  closeDialog($('#editor'));selected=data.date;
  if(!editing&&repeatValue==='weekdays'){while([0,6].includes(parse(selected).getDay()))selected=key(add(parse(selected),1));}
  mini=parse(selected);if(!inRange({date:selected}))anchor=monday(mini);if(view==='inbox'||view==='done')view='calendar';render();
  toast(editing?'计划已更新':'计划已保存');
 }catch(error){$('#form-error').textContent=error.message;}
 finally{busy=false;submit.disabled=false;}
};
// 删除计划的撤销：act() 之前用 previewTaskAction 拿到「这次会删到哪些」（仅此项
// 或此项及后续），抓下它们的完整副本；撤销时对当前 state 里已不存在的逐项重建
// （saveTask 传 id:'' 生成新 id——后端会拦「复活已删除的旧 id」，这是有意取舍）。
$('#delete-task').onclick=async()=>{
 if(!editing)return;
 const id=editing.id;
 let undoTasks=null;
 try{
  const preview=await api.previewTaskAction(id,'delete');
  const ids=new Set((preview&&preview.items||[]).map(x=>x.id));
  undoTasks=state.tasks.filter(t=>ids.has(t.id)).map(t=>({...t}));
 }catch(e){/* 预览失败不拦删除，只是没有撤销入口 */}
 const result=await run(()=>window.NanqiTaskActions.act(id,'delete'),'计划已删除');
 if(result){
  state=result;closeDialog($('#editor'));render();
  if(undoTasks&&undoTasks.length)toast('计划已删除',{label:'撤销',run:async()=>{
   let restored=0;
   for(const t of undoTasks){
    if(state.tasks.some(x=>x.id===t.id))continue;
    try{state=await api.saveTask({...t,id:''},1,null);restored++;}
    catch(e){/* 单项恢复失败继续恢复其余 */}
   }
   render();
   toast(restored===undoTasks.length?'已恢复 '+restored+' 项计划':restored?'恢复了 '+restored+' 项，其余恢复失败':'恢复失败，请重试');
  }});
 }
};
document.addEventListener('pointerdown',e=>{dragCandidate=!!e.target.closest('.event');});
for(const name of ['pointerup','pointercancel'])document.addEventListener(name,()=>{dragCandidate=false;setTimeout(flushDeferredRender,0);});
function dropCell(e){
 const cell=e.target.closest('.day-cell,.hour-cell');if(cell)return cell;
 const column=e.target.closest('.week-column');if(!column)return null;
 const hour=Math.max(0,Math.min(23,Math.floor((e.clientY-column.getBoundingClientRect().top)/72)));
 return column.querySelectorAll('.hour-cell')[hour];
}
function clearDrag(){dragId=null;dragCandidate=false;dragZone=null;$$('.dragging').forEach(e=>e.classList.remove('dragging'));$$('.dragover').forEach(e=>e.classList.remove('dragover'));}
let dragZone=null;
document.addEventListener('dragstart',e=>{const src=e.target.closest('.event,.board-card');if(src){dragCandidate=false;dragId=src.dataset.task||src.dataset.dragTask;src.classList.add('dragging');e.dataTransfer.setData('text/plain',dragId);e.dataTransfer.effectAllowed='move';}});
document.addEventListener('dragover',e=>{const col=e.target.closest('.board-column');
 if(col&&dragId){e.preventDefault();e.dataTransfer.dropEffect='move';if(dragZone!==col){$$('.dragover').forEach(el=>el.classList.remove('dragover'));col.classList.add('dragover');dragZone=col;}return;}
 const cell=dropCell(e);if(cell&&dragId){e.preventDefault();e.dataTransfer.dropEffect='move';if(dragZone!==cell){$$('.dragover').forEach(el=>el.classList.remove('dragover'));cell.classList.add('dragover');dragZone=cell;}}});
document.addEventListener('dragleave',e=>{const zone=e.target.closest('.day-cell,.hour-cell,.board-column');if(zone&&!zone.contains(e.relatedTarget)){zone.classList.remove('dragover');if(dragZone===zone)dragZone=null;}});
document.addEventListener('dragend',()=>{clearDrag();flushDeferredRender();});
document.addEventListener('drop',async e=>{
 const id=dragId||e.dataTransfer.getData('text/plain');
 const col=e.target.closest('.board-column');
 if(col&&id){e.preventDefault();clearDrag();flushDeferredRender();
  const t=state.tasks.find(t=>t.id===id),prio=col.dataset.priority;
  if(t&&!isCourseBlock(t)&&(t.priority||'normal')!==prio){const r=await run(()=>api.saveTask({...t,priority:prio},1),'优先级已调整');if(r){state=r;render();}}
  return;}
 const cell=dropCell(e);
 if(cell&&state.tasks.some(t=>t.id===id)){e.preventDefault();clearDrag();await run(()=>api.moveTask(id,cell.dataset.date,cell.dataset.time),'计划已改期');flushDeferredRender();}
});
let settingsBusy=false,settingsError='',settingsSaved=null,settingsRestoreDefault=false,settingsQuitAfterClose=false,settingsLoading=false;
const settingsChecks={sound:'setting-sound',popup:'setting-popup',autostart:'setting-startup'};
const settingsErrorText=e=>e.message.replace(/^Error invoking remote method '[^']+': Error: /,'');
// 打开时的 api.get() 刷新用 settingsLoading，不占 settingsBusy：requestSettingsClose 只挡
// 保存中的关闭，加载中点关闭必须生效（实测 IPC 全量读 420 任务 >50ms，占锁会把紧跟
// 的关闭点击静默吞掉，弹窗关不上）。
$('#settings-button').onclick=async()=>{
 settingsLoading=true;settingsError='';loadSettingsForm();syncSettings();openDialog($('#settings-dialog'));
 $('#settings-title').focus();
 try{state=await api.get();loadSettingsForm();}catch(e){settingsError=settingsErrorText(e);}finally{settingsLoading=false;syncSettings();}
 refreshAiStatus();
};
function readWeatherCoordinates(){
 const read=id=>{const field=$('#'+id);return field.value===''?null:Number(field.value);};
 return {latitude:read('weather-lat'),longitude:read('weather-lon')};
}
function weatherDefaults(){
 const w=state?.settings?.weather;
 if(!Number.isFinite(w?.defaultLatitude)||!Number.isFinite(w?.defaultLongitude))return null;
 return {latitude:w.defaultLatitude,longitude:w.defaultLongitude,city:w.defaultCity||''};
}
function readSettingsForm(){
 const toggles=Object.fromEntries(Object.entries(settingsChecks).map(([key,id])=>[key,$('#'+id).checked]));
 const sync=$('#setting-sync').value;
 const courseSyncMinutes=sync==='custom'?$('#sync-minutes').valueAsNumber:Number(sync);
 return {...toggles,courseSyncMinutes,theme:$('#setting-theme').value,weather:{enabled:$('#setting-weather').checked,...readWeatherCoordinates()}};
}
function loadSettingsForm(){
 settingsRestoreDefault=false;
 if(!state){settingsSaved=null;return;}
 const {settings}=state,w=settings.weather||{};
 for(const [key,id] of Object.entries(settingsChecks))$('#'+id).checked=!!(key==='autostart'?state.autostart:settings[key]);
 const minutes=settings.courseSyncMinutes??360;
 $('#setting-sync').value=[180,360].includes(minutes)?String(minutes):'custom';
 $('#sync-minutes').value=minutes;
 $('#setting-theme').value=settings.theme||'system';
 $('#setting-weather').checked=!!w.enabled;
 $('#weather-lat').value=w.latitude??'';$('#weather-lon').value=w.longitude??'';
 settingsSaved={...readSettingsForm(),city:w.city||''};
}
function settingsChanges(){
 if(!settingsSaved)return {};
 const form=readSettingsForm(),patch={},weather={};
 for(const key of ['theme','sound','popup','autostart','courseSyncMinutes']){
  if(form[key]!==settingsSaved[key]&&(key!=='autostart'||state.packaged))patch[key]=form[key];
 }
 if(form.weather.enabled!==settingsSaved.weather.enabled)weather.enabled=form.weather.enabled;
 if(settingsRestoreDefault)weather.restoreDefault=true;
 else if(form.weather.latitude!==settingsSaved.weather.latitude||form.weather.longitude!==settingsSaved.weather.longitude){
  weather.latitude=form.weather.latitude;weather.longitude=form.weather.longitude;
 }
 if(Object.keys(weather).length)patch.weather=weather;
 return patch;
}
function savedWeatherStatus(){
 const w=state?.settings?.weather,saved=settingsSaved?.weather;
 return w&&saved&&w.latitude===saved.latitude&&w.longitude===saved.longitude?w:null;
}
function canRetryWeatherLookup(){
 const w=savedWeatherStatus();
 return w?.city===''&&Number.isFinite(w.latitude)&&Number.isFinite(w.longitude);
}
function refreshSettingsLocation(changes,defaults){
 const w=savedWeatherStatus(),locationChanging=changes.weather&&'latitude' in changes.weather;
 const city=settingsRestoreDefault?defaults?.city:locationChanging?'':w?.city??settingsSaved?.city;
 const status=city||(!locationChanging&&!settingsRestoreDefault&&canRetryWeatherLookup()?'本地数据未找到地点':'');
 setText($('#weather-city'),status);
 setHidden($('#weather-city'),!status);
 setHidden($('#weather-attribution'),!city||city===defaults?.city);
 setDisabled($('#settings-apply'),settingsBusy||settingsLoading||!settingsSaved||(!Object.keys(changes).length&&!canRetryWeatherLookup()));
}
function syncSettings(){
 const disabled=settingsBusy||settingsLoading||!settingsSaved,changes=settingsChanges(),defaults=weatherDefaults();
 $('#sync-custom').hidden=$('#setting-sync').value!=='custom';
 for(const id of ['setting-sync','sync-minutes','setting-theme','setting-sound','setting-popup','setting-weather','weather-lat','weather-lon','shift-days','shift-courses'])setDisabled($('#'+id),disabled);
 setDisabled($('#setting-startup'),disabled||!state?.packaged);
 setDisabled($('#weather-reset'),disabled||!defaults);
 setDisabled($('#settings-close'),settingsBusy);
 $('#startup-hint').hidden=!!state?.packaged;
 $('#startup-hint').textContent=state?.packaged?'':'安装版可启用';
 refreshSettingsLocation(changes,defaults);
 setText($('#settings-error'),settingsError||state?.autostartError||(!state&&!settingsBusy?'数据尚未加载，请稍后重试':''));
 $('#open-data').title=state?.dataDir||'';
}
async function saveSetting(patch){
 settingsBusy=true;settingsError='';syncSettings();
 try{state=await api.settings(patch);loadSettingsForm();render();return true;}
 catch(e){settingsError=settingsErrorText(e);return false;}
 finally{settingsBusy=false;syncSettings();}
}
async function applySettings(){
 if(settingsBusy)return false;
 const patch=settingsChanges();
 if(!Object.keys(patch).length){
  if(!canRetryWeatherLookup())return true;
  patch.weather=readWeatherCoordinates();
 }
 if('courseSyncMinutes' in patch&&!$('#sync-minutes').validity.valid&&$('#setting-sync').value==='custom'){
  settingsError='同步间隔需为 1 至 35791 之间的整数分钟。';
  syncSettings();
  $('#sync-minutes').focus();
  $('#settings-error').scrollIntoView({block:'nearest'});
  return false;
 }
 if(patch.weather&&'latitude' in patch.weather){
  const {latitude,longitude}=patch.weather;
  const invalidLatitude=!Number.isFinite(latitude)||latitude<-90||latitude>90;
  if(invalidLatitude||!Number.isFinite(longitude)||longitude<-180||longitude>180){
   settingsError='纬度须在 −90 到 90 之间，经度须在 −180 到 180 之间。';
   syncSettings();
   $(invalidLatitude?'#weather-lat':'#weather-lon').focus({preventScroll:true});
   $('#settings-error').scrollIntoView({block:'nearest'});
   return false;
  }
 }
 $('#settings-title').focus({preventScroll:true});
 const applied=await saveSetting(patch);
 if(applied)toast('设置已应用');
 else $('#settings-error').scrollIntoView({block:'nearest'});
 return applied;
}
function finishSettingsClose(){
 closeDialog($('#settings-dialog'));
 if(settingsQuitAfterClose)run(()=>api.quit());
 settingsQuitAfterClose=false;
}
function requestSettingsClose(quit=false){
 if(settingsBusy)return;
 settingsQuitAfterClose=quit;
 if(Object.keys(settingsChanges()).length)openDialog($('#settings-close-dialog'));
 else finishSettingsClose();
}
$('#settings-apply').onclick=applySettings;
$('#settings-close').onclick=()=>requestSettingsClose();
$('#settings-dialog').oncancel=e=>{e.preventDefault();requestSettingsClose();};
$('#settings-dialog').addEventListener('keydown',e=>{
 if(e.key!=='Escape'||e.isComposing)return;
 e.preventDefault();
 requestSettingsClose();
});
$('#settings-cancel-close').onclick=()=>closeDialog($('#settings-close-dialog'));
$('#settings-discard').onclick=()=>{closeDialog($('#settings-close-dialog'));finishSettingsClose();};
$('#settings-apply-close').onclick=async()=>{
 closeDialog($('#settings-close-dialog'));
 if(await applySettings())finishSettingsClose();
};
$('#sync-minutes').oninput=()=>{settingsError='';syncSettings();};
for(const id of [...Object.values(settingsChecks),'setting-sync','setting-theme','setting-weather'])$('#'+id).onchange=()=>{settingsError='';syncSettings();};
for(const id of ['weather-lat','weather-lon'])$('#'+id).oninput=()=>{
 settingsRestoreDefault=false;settingsError='';syncSettings();
};
$('#weather-reset').onclick=()=>{
 const defaults=weatherDefaults();
 if(!defaults||!settingsSaved)return;
 $('#weather-lat').value=defaults.latitude;$('#weather-lon').value=defaults.longitude;
 const saved=settingsSaved.weather;
 settingsRestoreDefault=saved.latitude!==defaults.latitude||saved.longitude!==defaults.longitude||settingsSaved.city!==defaults.city;
 settingsError='';syncSettings();
};
// 课程整体平移：把课程日程挪 N 天，用于对齐真实教学周（二课不参与）。
$('#shift-courses').onclick=async()=>{
 if(settingsBusy)return;
 const days=Number($('#shift-days').value||0);
 if(!isFinite(days)||days===0){$('#settings-error').textContent='请填写要平移的天数（可以是负数）';return;}
 settingsBusy=true;settingsError='';syncSettings();
 try{
  const next=await api.shiftCourses(Math.trunc(days));
  state=next;render();
  toast(next.shiftedCourses?('已整体平移 '+next.shiftedCourses+' 项课程日程'):'没有可平移的课程日程');
  $('#shift-days').value=0;
 }catch(e){settingsError=settingsErrorText(e);try{state=await api.get();}catch{}}
 finally{settingsBusy=false;syncSettings();}
};
$('#test-reminder').onclick=()=>run(()=>api.testReminder(),'测试提醒已发送');
// 清除登录数据：统一身份认证/教务/团学的 Cookie 与缓存（借鉴 myustc_desktop）。
$('#clear-login-data').onclick=async()=>{
 if(settingsBusy)return;
 settingsBusy=true;settingsError='';syncSettings();
 try{await api.clearLoginData();toast('浏览器登录数据已清除');}
 catch(e){settingsError=settingsErrorText(e);}
 finally{settingsBusy=false;syncSettings();}
};
// ── 设置页：本地 AI 助手（Qwen3-0.6B）的状态 / 下载 / 删除 ────────────────────
// 下载进度同样走轮询：模型约 397MB，只有打开着设置页才刷新状态，离开就停。
function describeAi(st){
 if(!st)return '正在查询本地 AI 状态…';
 const d=st.download;
 if(d.state==='downloading')return '正在下载：'+d.message+'（'+Math.round(d.progress)+'%）';
 if(d.state==='error')return '下载失败，请重试';
 if(st.modelReady&&!st.runtimeReady)return '模型已内置 · 需下载推理运行时';
 if(!st.modelReady&&st.runtimeReady)return '未就绪 · 需下载模型（约 400 MB）';
 if(!st.modelReady&&!st.runtimeReady)return '未就绪 · 需下载模型与运行时（约 440 MB）';
 const parts=[];
 if(st.job&&st.job.state==='running')parts.push('正在解析一条日程');
 return parts.join('，')||'就绪';
}
async function refreshAiStatus(){
 try{
  const st=await api.aiStatus();
  $('#ai-status-text').textContent=describeAi(st);
  const ready=st.runtimeReady&&st.modelReady;
  $('#ai-download').hidden=ready;
  $('#ai-download').disabled=st.download.state==='downloading';
  $('#ai-remove').disabled=!(st.runtimeReady||st.modelReady);
 }catch(e){$('#ai-status-text').textContent='本地 AI 状态查询失败';}
}
$('#ai-download').onclick=async()=>{
 $('#ai-download').disabled=true;$('#settings-error').textContent='';
 try{await api.aiDownload();}
 catch(e){$('#settings-error').textContent=settingsErrorText(e);$('#ai-download').disabled=false;return;}
 while($('#settings-dialog').open){
  await new Promise(r=>setTimeout(r,800));
  let st;try{st=await api.aiStatus();}catch{break;}
  $('#ai-status-text').textContent=describeAi(st);
  if(st.download.state==='done'){toast('本地 AI 已就绪');$('#ai-download').hidden=true;$('#ai-remove').disabled=false;break;}
  if(st.download.state==='error'){$('#settings-error').textContent=st.download.message;break;}
  if(st.download.state==='idle')break;
 }
 $('#ai-download').disabled=false;
};
$('#ai-remove').onclick=async()=>{
 try{
  const st=await api.aiRemove();
  $('#ai-status-text').textContent=describeAi(st);
  $('#ai-download').hidden=false;$('#ai-download').disabled=false;$('#ai-remove').disabled=true;
 }catch(e){$('#settings-error').textContent=settingsErrorText(e);}
};
$('#export-data').onclick=()=>run(()=>api.exportData(),'备份已导出');
$('#import-data').onclick=()=>run(()=>api.importData(),'备份已合并');
$('#export-ics').onclick=()=>run(()=>api.exportIcs(),'日历已导出');
$('#import-ics').onclick=()=>run(()=>api.importIcs(),'日历已导入');
$('#export-csv').onclick=()=>run(()=>api.exportCsv(),'CSV 已导出');
$('#import-csv').onclick=()=>run(()=>api.importCsv(),'CSV 已导入');
$('#open-data').onclick=()=>run(()=>api.openData());
$('#quit').onclick=()=>requestSettingsClose(true);
$('#load-samples').onclick=async()=>{
 if(busy)return;busy=true;$('#load-samples').disabled=true;
 try{
 const base=monday(new Date());const examples=[['梳理本周优先事项',0,'09:00','work',60],['留给深度工作的时间',1,'10:00','work',120],['读完一章，记下想法',2,'19:30','study',45],['散步，给自己充充电',3,'18:00','life',30],['整理项目进展',4,'14:00','work',60],['一周回顾与下周计划',6,'17:00','life',30],['把一个新想法做成小实验',8,'09:30','study',90],['推进关键里程碑',10,'14:00','work',120],['和朋友一起吃晚餐',12,'18:30','life',90],['整理阅读笔记',16,'20:00','study',60],['项目阶段复盘',18,'15:00','work',60],['为下个月留出方向',25,'10:00','life',60]];
 for(const [title,i,time,category,duration]of examples){const name='[示例] '+title;const cid=catList().some(c=>c.id===category)?category:catList()[0].id;if(!state.tasks.some(t=>t.title===name))await api.saveTask({title:name,date:key(add(base,i)),time,category:cid,duration,reminder:-1,notes:'',priority:'normal'},1);}
 toast('已添加示例计划，提醒均为关闭');requestSettingsClose();view='calendar';anchor=base;selected=today();mini=new Date();render();
 }catch(e){toast('示例计划添加失败，请重试');}finally{busy=false;$('#load-samples').disabled=false;}
};
api.onState(s=>{state=s;render();if($('#settings-dialog').open)refreshSettingsLocation(settingsChanges(),weatherDefaults());});
api.onNew(async date=>{
 if(typeof date==='string'&&date.startsWith('homework:')){
  try{
   state=await api.get();
   const course=state.tasks.find(t=>t.id===date.slice(9)&&canAssignHomework(t));
   if(!course)return toast('课程已删除');
   openEditor(null,today(),new Date().toTimeString().slice(0,5),course.title);
   $('#editor-title').textContent='添加作业 · '+course.title;
   await api.reminderAction(course.id,'dismiss');
  }catch(e){toast('无法处理作业提醒，请重试');}
  return;
 }
 openEditor(null,typeof date==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(date)?date:selected);});api.onError(toast);
// 提醒定位升级（v1.4.1）：无论当前在哪个视图都落到周视图（锚点=任务所在周），
// 并登记 flashTaskId——renderNow 在 DOM 更新后给目标事件块挂 locate-flash 高亮。
api.onEditTask?.(async id=>{try{state=await api.get();const task=state.tasks.find(t=>t.id===id);if(!task){toast('这项计划已被删除');return;}selected=task.date;anchor=monday(parse(selected));mini=parse(selected);view='calendar';if(mode!=='week')setCalendarMode('week');else render();flashTask(id);openEditor(task);}catch(e){toast('无法打开计划，请重试');}});
api.get().then(s=>{state=s;render();if(s.startupError)toast(s.startupError);else if(s.migrationNote)toast(s.migrationNote);}).catch(e=>toast('无法读取数据，请重试'));
// 同一天只移动现在线，跨日才刷新日期、逾期标记和统计。
function minuteOffset(now){return (now.getHours()*60+now.getMinutes())*1.2;}
let lastTickDate=today();
function refreshClock(){
 if(document.hidden||document.querySelector('dialog[open]'))return;
 const now=new Date(),date=key(now);
 if(date!==lastTickDate){lastTickDate=date;render();return;}
 if(view==='calendar'&&mode==='week'){
  const line=document.querySelector('.week-column .now-line');
  if(line)line.style.top=minuteOffset(now)+'px';
 }
}
setInterval(refreshClock,60000);
document.addEventListener('visibilitychange',refreshClock);

window.addEventListener("unhandledrejection",e=>{console.warn(e.reason);});
window.addEventListener("error",e=>{console.error(e.message);});
