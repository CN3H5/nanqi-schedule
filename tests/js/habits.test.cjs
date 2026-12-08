const {test}=require('node:test');
const assert=require('node:assert/strict');
const H=require('../../assets/web/habit-model.js');

// 2026-11-23 周一 … 2026-11-29 周日（测试锚点：周一所在的周）
const MON='2026-11-23',TUE='2026-11-24',SAT='2026-11-28',SUN='2026-11-29';
const weekdays=[1,3,5]; // 周一 / 周三 / 周五
const habit=(patch={})=>({id:'h',name:'背单词',weekdays,records:{},archived:false,...patch});

test('weekdays use Mon=1..Sun=7 across the UTC boundary',()=>{
 assert.equal(H.jsDay(H.parse(MON)),1);
 assert.equal(H.jsDay(H.parse(SAT)),6);
 assert.equal(H.jsDay(H.parse(SUN)),7);
 assert.equal(H.isDue(habit(),MON),true);
 assert.equal(H.isDue(habit(),SAT),false);
});

test('streak counts consecutive completed due days, tolerating an unchecked today',()=>{
 assert.equal(H.streak(habit(),MON),0);
 // 最近一个应打卡日（周五）没打 → 0
 assert.equal(H.streak(habit({records:{[MON]:true}}),SAT),0);
 // 周五打了：周六（非应打卡日）看，连续为 1（中间的非应打卡日不打断）
 assert.equal(H.streak(habit({records:{[MON]:true,'2026-11-27':true}}),SAT),1);
 // 周一、周三连续：周五看是 2；周五没打则停在周三
 const two={records:{[MON]:true,'2026-11-25':true}};
 assert.equal(H.streak(habit(two),'2026-11-27'),2);
 // 周五没打：周六看最近应打卡日未完成 → 断签为 0
 assert.equal(H.streak(habit(two),SAT),0);
 // 今天（周五）应打卡但没打：不断签，从周四往前数
 const checkedWed={records:{'2026-11-25':true,'2026-11-23':true}};
 assert.equal(H.streak(habit(checkedWed),'2026-11-27'),2);
});

test('adherence counts only scheduled days of the last N days',()=>{
 const h=habit({records:{[MON]:true,TUE:true}}); // 周二不算应打卡
 assert.equal(H.adherence(h,SUN,7),Math.round(1/3*100));
 assert.equal(H.adherence(habit(),SUN,7),0);
 assert.equal(H.adherence(habit({weekdays:[]}),SUN,7),null);
});

test('weekDots marks the whole Mon..Sun week with due/done/future',()=>{
 const h=habit({records:{[MON]:true}});
 const dots=H.weekDots(h,SAT);
 assert.equal(dots.length,7);
 assert.equal(dots[0].date,MON);
 assert.deepEqual(dots.map(d=>d.due),[true,false,true,false,true,false,false]);
 assert.equal(dots[0].done,true);
 assert.equal(dots[5].future,false); // 今天不算未来
 assert.equal(dots[6].future,true);  // 未来的周日
});

test('dueToday respects the archived flag',()=>{
 assert.equal(H.dueToday(habit(),MON),true);
 assert.equal(H.dueToday(habit({archived:true}),MON),false);
});

test('bestStreak scans history for the longest due-day chain',()=>{
 // 第一周全勤（周一/周三/周五都打了）→ 最长连续 3
 const two=habit({records:{[MON]:true,'2026-11-25':true,'2026-11-27':true}});
 assert.equal(H.bestStreak(two,SUN),3);
 // 第二周又打了周一、周三 → 3+2 = 5（周六周日不是应打卡日，不打断）
 const three=habit({records:{[MON]:true,'2026-11-25':true,'2026-11-27':true,'2026-11-30':true,'2026-12-02':true}});
 assert.equal(H.bestStreak(three,'2026-12-04'),5);
 // 中间断了一周（周一打了、下个周一没打）→ 最长停在 1
 const broken=habit({records:{[MON]:true,'2026-11-30':false,'2026-12-07':true}});
 assert.equal(H.bestStreak(broken,'2026-12-08'),1);
 // 无记录 → 0
 assert.equal(H.bestStreak(habit(),SUN),0);
});

