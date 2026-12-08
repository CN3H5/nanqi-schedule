(function(root,factory){
 if(typeof module==='object'&&module.exports)module.exports=factory();
 else root.NanqiHabits=factory();
})(typeof globalThis!=='undefined'?globalThis:this,function(){
 'use strict';
 // 日期一律走 UTC「第几天」运算（与 renderer.js 的 key/add/parse 同一套约定），
 // 星期几也取 UTC，避免本地时区把晚上 8 点后算成下一天。
 const parse=d=>new Date(d+'T00:00:00Z');
 const key=d=>d.toISOString().slice(0,10);
 const add=(d,n)=>new Date(d.getTime()+n*86400000);
 // JS getUTCDay(): 0=周日…6=周六 → 这里统一成 1=周一…7=周日（与 Python 侧 weekdays 一致）。
 const jsDay=d=>d.getUTCDay()===0?7:d.getUTCDay();
 function weekStart(d){return add(d,1-jsDay(d));}
 function isDue(habit,dateKey){return (habit.weekdays||[]).includes(jsDay(parse(dateKey)));}
 // 连续天数：从今天往前数连续完成的应打卡日，中间的非应打卡日只是跳过不打断；
 // 今天应打卡但还没打不算断签（当天打上卡连续就会恢复）。
 // 扫描上限 = 记录条数（连续链里每一天都必须有一条记录），保证必然终止。
 function streak(habit,todayKey){
  const records=habit.records||{};
  if(!Object.keys(records).length)return 0;
  let d=parse(todayKey),count=0,left=Object.keys(records).length;
  if(isDue(habit,key(d))&&!records[key(d)])d=add(d,-1);
  while(!isDue(habit,key(d)))d=add(d,-1);
  while(left>0){
   if(isDue(habit,key(d))){
    if(!records[key(d)])break;
    count++;left--;
   }
   d=add(d,-1);
  }
  return count;
 }
 // 最近 N 天里应打卡日子的完成率（百分比，四舍五入）；一次都没排到时返回 null。
 function adherence(habit,todayKey,days){
  const records=habit.records||{};let due=0,done=0;
  for(let i=0;i<days;i++){
   const k=key(add(parse(todayKey),-i));
   if(isDue(habit,k)){due++;if(records[k])done++;}
  }
  return due?Math.round(done/due*100):null;
 }
 // 本周一到周日，每天一格：是否应打卡 / 是否已打 / 是否还没到。
 function weekDots(habit,todayKey){
  const start=weekStart(parse(todayKey)),records=habit.records||{};
  return Array.from({length:7},(_,i)=>{
   const k=key(add(start,i));
   return {date:k,due:isDue(habit,k),done:!!records[k],future:k>todayKey};
  });
 }
 function dueToday(habit,todayKey){return !habit.archived&&isDue(habit,todayKey);}
 // 历史最长连续打卡：从最早一条记录走到今天逐日扫（应打卡日才累计/清零）。
 // 记录最多 3650 条但日期跨度可能更长，扫描起点再夹一层 3650 天的地平线，
 // 保证单次计算有硬上限。
 function bestStreak(habit,todayKey){
  const records=habit.records||{};
  const first=Object.keys(records).sort()[0];
  if(!first)return 0;
  const horizon=add(parse(todayKey),-3650);
  let d=parse(first);
  if(d<horizon)d=horizon;
  const end=parse(todayKey);
  let count=0,best=0;
  while(d<=end){
   const k=key(d);
   if(isDue(habit,k)){
    if(records[k]){count++;if(count>best)best=count;}
    else count=0;
   }
   d=add(d,1);
  }
  return best;
 }
 return {parse,key,add,jsDay,weekStart,isDue,streak,adherence,weekDots,dueToday,bestStreak};
});
