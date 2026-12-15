const api=window.nanqi,model=window.NanqiWidget,$=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
// 分类是数据（state.categories），不再是写死的三个；未加载时给一个中性兜底。
const catList=()=>state&&state.categories&&state.categories.length?state.categories:[{id:'work',name:'工作',color:'#77a58b'},{id:'study',name:'学习',color:'#ab94be'},{id:'life',name:'生活',color:'#c4a776'}];
const catOf=id=>catList().find(c=>c.id===id)||{id,name:id,color:'#8a9a8f'};
const icon=window.NanqiIcons.icon;
const catIds=()=>catList().map(c=>c.id);
let state,prefs,busy=false,lastDate,toastTimer;
const today=()=>model.dateKey(new Date()),parse=d=>new Date(d+'T12:00:00'),fmt=d=>{const v=parse(d);return v.getMonth()+1+'月'+v.getDate()+'日';};
function toast(msg){$('#widget-toast').textContent=msg;$('#widget-toast').classList.add('visible');clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('#widget-toast').classList.remove('visible'),2400);}
async function run(fn){try{return await fn();}catch(e){toast('操作未完成，请重试');return null;}}
let renderedAt=0, nextChange=Infinity, renderedDay='';
function row(t){
 const deadline=t.done?Infinity:new Date(t.date+'T'+t.time+':00').getTime();
 const overdue=deadline<renderedAt;
 if(!overdue&&deadline<nextChange)nextChange=deadline;
 const c=catOf(t.category);
 return '<div class="widget-task '+(t.done?'done':'')+'"><button class="check-task" data-toggle="'+esc(t.id)+'" aria-label="'+(t.done?'撤销完成 ':'完成 ')+esc(t.title)+'" aria-pressed="'+t.done+'">'+(t.done?icon('check'):'')+'</button><button class="task-text" data-edit="'+esc(t.id)+'" title="编辑计划"><span class="task-title">'+'<span>'+esc(t.title)+'</span>'+(t.priority==='high'?'<span class="priority" title="高优先级" role="img" aria-label="高优先级">'+icon('flag')+'</span>':'')+'</span><span class="task-meta"><span>'+t.time+'</span><span class="task-category"><i aria-hidden="true" style="--category:'+esc(c.color)+'"></i><span>'+esc(c.name.split('/')[0].trim())+'</span></span>'+(overdue?'<span class="late">已过计划时间</span>':'')+'</span></button></div>';
}
function renderList(ts,isDone=false){
 if(!ts.length)return '<div class="empty-message">'+(isDone?'暂无已完成计划':'暂无待办计划')+'</div>';
 if(prefs.mode==='day')return ts.map(row).join('');
 const byDay=new Map(),currentDay=today();
 for(const t of ts){
  const date=t.date,group=byDay.get(date);
  if(group)group.push(t);else byDay.set(date,[t]);
 }
 return Array.from(byDay,([d,group])=>'<div class="day-group">'+fmt(d)+' · 周'+['日','一','二','三','四','五','六'][parse(d).getDay()]+(d===currentDay?' · 今天':'')+'</div>'+group.map(row).join('')).join('');
}
function syncQuickDate(d){if(lastDate!==d){const f=$('#quick-form');f.elements.date.value=d;if(!lastDate){const now=new Date();now.setMinutes(Math.ceil((now.getMinutes()+1)/15)*15,0,0);f.elements.time.value=d===model.dateKey(now)?String(now.getHours()).padStart(2,'0')+':'+String(now.getMinutes()).padStart(2,'0'):'09:00';}lastDate=d;}}
function render(){
 renderedAt=Date.now();renderedDay=today();nextChange=Infinity;
 prefs=model.normalizePrefs(state.settings.widget,catIds());const range=model.selectTasks(state.tasks,prefs,new Date(),catIds()),d=prefs.anchor||today();
 const select=$('#widget-category'),options='<option value="all">全部分类</option>'+catList().map(c=>'<option value="'+esc(c.id)+'">'+esc(c.name.split('/')[0].trim())+'</option>').join('');
 if(select.dataset.optionsCache!==options){select.innerHTML=options;select.dataset.optionsCache=options;}
 $('.widget').dataset.theme=prefs.theme;$('#widget-pin').setAttribute('aria-pressed',String(prefs.onTop));$('#widget-pin').title=prefs.onTop?'取消置顶':'置顶便签';$('#widget-pin').setAttribute('aria-label',$('#widget-pin').title);
 $$('.segmented button').forEach(b=>{const active=b.dataset.mode===prefs.mode;b.classList.toggle('active',active);b.setAttribute('aria-pressed',String(active));});
 $('#widget-category').value=prefs.category;$('#widget-date').value=d;
 $('#widget-today').setAttribute('aria-pressed',String(!prefs.anchor));
 $('#widget-title').textContent=prefs.mode==='day'?(d===today()?'今天的计划':fmt(d)+'的计划'):'这一周的计划';
 const end=parse(range.end);end.setDate(end.getDate()-1);
 $('#widget-range').textContent=prefs.mode==='day'?parse(d).getFullYear()+'年 '+fmt(d)+' · 周'+['日','一','二','三','四','五','六'][parse(d).getDay()]:parse(range.start).getFullYear()+'年 '+fmt(range.start)+' — '+fmt(model.dateKey(end));
 $('#done-count').textContent=range.done.length;$('#progress-number').textContent=range.pending.length;
 $('.progress-ring').style.setProperty('--progress',(range.tasks.length?range.done.length/range.tasks.length*100:0)+'%');$('.progress-ring').title=range.done.length+' / '+range.tasks.length+' 已完成';
 const focusId=document.activeElement?.dataset.toggle;const scroll=$('.task-scroll').scrollTop;
 for(const [selector,html] of [['#pending-list',renderList(range.pending)],['#done-list',renderList(range.done,true)]]){
  const list=$(selector);
  if(list._lastHTML!==html){list.innerHTML=html;list._lastHTML=html;}
 }
 $('#done-list').hidden=!prefs.showCompleted;$('#toggle-done').setAttribute('aria-expanded',String(prefs.showCompleted));$('#show-completed').checked=prefs.showCompleted;
 $$('.swatches button').forEach(b=>{const active=b.dataset.theme===prefs.theme;b.classList.toggle('active',active);b.setAttribute('aria-pressed',String(active));});
 $('.task-scroll').scrollTop=scroll;if(focusId)$$('[data-toggle]').find(b=>b.dataset.toggle===focusId)?.focus({preventScroll:true});
 syncQuickDate(d);
}
function settings(patch){return run(()=>api.widgetSettings(patch));}
$('#widget-pin').onclick=()=>settings({onTop:!prefs.onTop});
$('#widget-close').onclick=()=>run(()=>api.closeWidget());
$('#widget-open-main').onclick=()=>run(()=>api.showMain());
$('#widget-preferences').onclick=e=>{const panel=$('#preferences');panel.hidden=!panel.hidden;e.currentTarget.setAttribute('aria-expanded',String(!panel.hidden));};
$('#widget-today').onclick=()=>settings({anchor:null});
function navigate(direction){const d=parse(prefs.anchor||today());d.setDate(d.getDate()+direction*(prefs.mode==='week'?7:1));settings({anchor:model.dateKey(d)});}
$('#widget-prev').onclick=()=>navigate(-1);$('#widget-next').onclick=()=>navigate(1);
$('#widget-date').onchange=e=>{if(e.target.value)settings({anchor:e.target.value});};
$('#widget-category').onchange=e=>settings({category:e.target.value});
$('#toggle-done').onclick=()=>settings({showCompleted:!prefs.showCompleted});
$('#show-completed').onchange=e=>settings({showCompleted:e.target.checked});
document.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;if(b.dataset.mode)settings({mode:b.dataset.mode});if(b.dataset.theme)settings({theme:b.dataset.theme});if(b.dataset.toggle){const t=state.tasks.find(t=>t.id===b.dataset.toggle);if(t)run(()=>window.NanqiTaskActions.act(t.id,t.done?'reopen':'complete'));}if(b.dataset.edit)run(()=>api.editTask(b.dataset.edit));});
$('#quick-form').onsubmit=async e=>{
 e.preventDefault();if(busy)return;busy=true;$('#quick-submit').disabled=true;$('#quick-error').textContent='';
 try{const data=Object.fromEntries(new FormData(e.target));await api.saveTask({...data,reminder:Number(data.reminder),duration:30,category:prefs.category==='all'?catIds()[0]:prefs.category,priority:'normal',notes:''},1);e.target.elements.title.value='';if(data.date!==(prefs.anchor||today()))await api.widgetSettings({anchor:data.date});toast('已添加到日历');e.target.elements.title.focus();}
 catch(err){$('#quick-error').textContent='操作未保存，请重试';}
 finally{busy=false;$('#quick-submit').disabled=false;}
};
api.onState(s=>{state=s;render();});api.onError(toast);api.get().then(s=>{state=s;render();}).catch(e=>toast('无法读取数据，请重试'));
function refreshTime(){
 if(!state||document.hidden)return;
 const now=Date.now();
 if(now<renderedAt||now>nextChange||today()!==renderedDay)render();
}
setInterval(refreshTime,30000);
document.addEventListener('visibilitychange',refreshTime);
