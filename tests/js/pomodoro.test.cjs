const {test}=require('node:test');
const assert=require('node:assert/strict');
const P=require('../../assets/web/pomodoro-model.js');

const config={duration:25,shortRest:5,longRest:15,longRestInterval:4,autoStart:false,dailyGoal:0};

test('sessionMs reads per-kind config with safe fallbacks',()=>{
 assert.equal(P.sessionMs('work',config),25*60000);
 assert.equal(P.sessionMs('short',config),5*60000);
 assert.equal(P.sessionMs('long',config),15*60000);
 // 配置缺失 / 非法时按每类的兜底时长
 assert.equal(P.sessionMs('work',{}),25*60000);
 assert.equal(P.sessionMs('short',{shortRest:-3}),5*60000);
 assert.equal(P.sessionMs('long',{longRest:0}),15*60000);
 // 未知类型按专注兜底
 assert.equal(P.sessionMs('pause',config),25*60000);
 assert.equal(P.sessionMs('work',null),25*60000);
});

test('remainingMs anchors on startedAt and is null without an active session',()=>{
 const now=1000*60000;
 const active={kind:'work',startedAt:now-10*60000,taskId:null};
 assert.equal(P.remainingMs(active,config,now),15*60000);
 // 已到点：剩余为负（调用方据 r<=0 触发完成）
 assert.equal(P.remainingMs(active,config,now+16*60000),-60000);
 assert.equal(P.remainingMs(null,config,now),null);
 assert.equal(P.remainingMs({kind:'pause',startedAt:now},config,now),null);
});

test('formatClock renders mm:ss and clamps overdue sessions',()=>{
 assert.equal(P.formatClock(0),'00:00');
 assert.equal(P.formatClock(59000),'00:59');
 assert.equal(P.formatClock(60000),'01:00');
 assert.equal(P.formatClock(25*60000),'25:00');
 // 向上取整：剩 0.4 秒时仍显示 00:01，不提前跳 0
 assert.equal(P.formatClock(400),'00:01');
 assert.equal(P.formatClock(-1234),'00:00');
});

test('nextKind alternates rest after work and returns to work after rest',()=>{
 assert.equal(P.nextKind('work',1,config),'short');
 assert.equal(P.nextKind('work',3,config),'short');
 // 第 4 个专注之后进长休息
 assert.equal(P.nextKind('work',4,config),'long');
 assert.equal(P.nextKind('work',8,config),'long');
 assert.equal(P.nextKind('short',4,config),'work');
 assert.equal(P.nextKind('long',4,config),'work');
 // 非法间隔配置按 4 兜底
 assert.equal(P.nextKind('work',4,{longRestInterval:1}),'long');
 assert.equal(P.nextKind('work',4,{}),'long');
 assert.equal(P.nextKind('work',4,null),'long');
});
