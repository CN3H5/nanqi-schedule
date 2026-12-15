/* 液态玻璃材质层（v0.6.1 重做，渲染核心：vendor/liquid-glass.v2.iife.js，MIT）。
   参考苹果液态玻璃 V2 的做法：Canvas2D 先把玻璃底下的世界——极光渐变（弹窗再
   叠一层暗化）画成静态底图，WebGL 对底图做 SDF 折射、色散、rim 高光与内容感知
   轮廓线，输出叠在宿主背景之上、内容之下（.glass-canvas z-index:-1）。
   软件渲染友好是硬约束：
   * 背景是静态位图 → 只在挂载/尺寸变化时渲染一次，静止时零 RAF、零 GPU 工作；
   * 不用 backdrop-filter（软件合成器下等价于每次重绘一次全屏模糊，v0.6.0 卡顿主因）；
   * WebGL2 不可用或渲染器抛错 → 不挂画布，CSS 半透明底兜底（style.css 已内置）。
   玻璃只做侧栏与弹窗这两类「外壳」；主内容区保持清晰前景，文字不进任何折射。 */
(function(){
'use strict';
const G=window.NanqiGlass;
if(!G||!G.LiquidGlassWebGLV2)return;
const BLEED=39;                       // 画布外扩：ceil(min(96,24+refraction84×.17))，与参考实现一致
const HOSTS=[['.sidebar',0],['#editor',16],['#categories-dialog',16],['#settings-dialog',16],['#import-dialog',16],['#pomodoro-dialog',16],['#stats-dialog',16],['#habit-dialog',16]];
const mounted=new Map();              // 宿主元素 -> {glass,canvas,backdrop,ro,timer}
let active=false;
const reduced=window.matchMedia?window.matchMedia('(prefers-reduced-transparency: reduce)'):null;

function webgl2OK(){try{return !!document.createElement('canvas').getContext('webgl2');}catch(e){return false;}}
// 极光渐变与 style.css 玻璃主题 body 完全同源（视口坐标系），按画布偏移平移采样。
function paintBackdrop(bctx,w,h,offX,offY,dim,scale){
 bctx.setTransform(1,0,0,1,0,0);bctx.clearRect(0,0,w,h);
 const vw=window.innerWidth,vh=window.innerHeight;
 // The texture uses device pixels; gradients and host offsets use CSS pixels.
 // Scale once so 150%/200% displays fill the entire texture as at 100%.
 bctx.save();bctx.scale(scale,scale);bctx.translate(-offX,-offY);
 const lin=bctx.createLinearGradient(0,0,0,vh);lin.addColorStop(0,'#f0f3f7');lin.addColorStop(1,'#e9eef5');
 bctx.fillStyle=lin;bctx.fillRect(0,0,vw,vh);
 const soft=(cx,cy,rx,ry,color,stop)=>{bctx.save();bctx.translate(cx,cy);bctx.scale(rx/ry,1);
  const g=bctx.createRadialGradient(0,0,0,0,0,ry);g.addColorStop(0,color);g.addColorStop(stop,color+'00');
  bctx.fillStyle=g;bctx.beginPath();bctx.arc(0,0,ry,0,Math.PI*2);bctx.fill();bctx.restore();};
 soft(.08*vw,-.04*vh,1100,700,'#d9efe3',.58);
 soft(.96*vw,.02*vh,1000,680,'#e2ddf6',.56);
 soft(.55*vw,1.08*vh,960,720,'#fbe9d8',.60);
 if(dim){bctx.fillStyle='rgba(51,64,79,.26)';bctx.fillRect(0,0,vw,vh);}
 bctx.restore();
}
// 弹窗自身的滚动收进 .dialog-scroll（glass-gl 时 dialog 变 flex 容器），玻璃画布
// 才能固定铺满整窗而不跟着内容滚走；非玻璃主题下这个包装层是无样式透明 div。
function ensureDialogScroll(d){
 if(d._nanqiScroll)return;
 const w=document.createElement('div');w.className='dialog-scroll';
 while(d.firstChild)w.appendChild(d.firstChild);
 d.appendChild(w);d._nanqiScroll=w;
}
function material(){
 // 系统要求「减少透明度」时换近不透明、零折射材质（参考实现的规范做法）。
 return reduced&&reduced.matches?G.makeMaterialV2(G.REDUCED_TRANSPARENCY_MATERIAL_V2):G.makeMaterialV2({tint:.4});
}
function mount(host,radius){
 if(!host||host._nanqiGlass)return;
 const isDialog=host.tagName==='DIALOG';
 if(isDialog)ensureDialogScroll(host);
 const w=host.clientWidth,h=host.clientHeight;
 if(w<10||h<10){
  // 弹窗刚 open 的瞬间布局可能还没给出尺寸（尤其页面隐藏时）：
  // 有界重试一次，拿到真实几何再挂载；仍拿不到就放弃（等下次 open 信号）。
  if(isDialog&&host.open&&!host._nanqiRetry){
   host._nanqiRetry=true;
   setTimeout(()=>{host._nanqiRetry=false;if(active&&host.open)mount(host,radius);},160);
  }
  return;
 }
 const canvas=document.createElement('canvas');
 canvas.className='glass-canvas';canvas.setAttribute('aria-hidden','true');
 host.insertBefore(canvas,host.firstChild);
 host.classList.add('glass-gl');
 let glass;
 try{glass=new G.LiquidGlassWebGLV2(canvas,{compositeMode:'overlay',material:material()});}
 catch(e){canvas.remove();host.classList.remove('glass-gl');return;}
 const backdrop=document.createElement('canvas');
 const state={glass,canvas,backdrop,ro:null,timer:0};
 host._nanqiGlass=state;mounted.set(host,state);
 const rec=()=>{
  const cw=host.clientWidth,ch=host.clientHeight;
  if(cw<10||ch<10)return;
  const dpr=Math.min(window.devicePixelRatio||1,2);
  const r=host.getBoundingClientRect();
  const geometry=[cw,ch,dpr,r.left,r.top,window.innerWidth,window.innerHeight].join('|');
  if(state.geometry===geometry)return;
  state.geometry=geometry;
  const width=Math.round((cw+2*BLEED)*dpr),height=Math.round((ch+2*BLEED)*dpr);
  if(canvas.width!==width)canvas.width=backdrop.width=width;
  if(canvas.height!==height)canvas.height=backdrop.height=height;
  const scale=width/(cw+2*BLEED);
  paintBackdrop(backdrop.getContext('2d'),canvas.width,canvas.height,r.left-BLEED,r.top-BLEED,!!radius,scale);
  try{
   glass.setBackdrop&&glass.setBackdrop(backdrop,{update:'static'});
   glass.setElements&&glass.setElements([{shape:'rect',x:BLEED,y:BLEED,width:cw,height:ch,radius:radius||0}]);
   glass.render&&glass.render();
  }catch(e){unmount(host);}
 };
 state.rec=rec;
 // 拖动时 CSS 缩放上一帧。等尺寸稳定后再分配纹理和采样背景。
 state.schedule=()=>{
  clearTimeout(state.timer);
  state.timer=setTimeout(()=>{if(mounted.get(host)===state)rec();},120);
 };
 state.ro=new ResizeObserver(state.schedule);
 state.ro.observe(host);
 rec();
}
function unmount(host){
 const s=mounted.get(host);if(!s)return;
 clearTimeout(s.timer);
 s.ro&&s.ro.disconnect();
 try{s.glass.destroy&&s.glass.destroy();}catch(e){}
 s.canvas.remove();
 host.classList.remove('glass-gl');
 host._nanqiGlass=null;mounted.delete(host);
}
// 仅改变窗口宽度时，侧栏尺寸可能没变，背景采样位置仍需更新。
window.addEventListener('resize',()=>{for(const s of mounted.values())s.schedule();});
function unmountAll(){for(const host of[...mounted.keys()])unmount(host);}
function mountAll(){
 for(const[sel,radius]of HOSTS){
  const el=document.querySelector(sel);if(!el)continue;
  if(el.tagName==='DIALOG'&&!el.open)continue;   // 关着的弹窗不建 context，open 时再挂
  mount(el,radius);
 }
}
function sync(){
 const want=document.documentElement.dataset.theme==='glass'&&webgl2OK();
 if(want===active)return;
 active=want;
 if(active)mountAll();else unmountAll();
}
// 主题写到 <html data-theme>（renderer.js 的 applyTheme），这里只认这一个属性
new MutationObserver(sync).observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});
// 弹窗打开/关闭时挂载或重渲染玻璃（尺寸从 0 变为实际值的那一刻才有几何可用）。
// 与 renderer.js 的 render() 同一个坑：窗口隐藏/无头时 rAF 永不触发，必须配
// 一个定时器兜底，谁先到用谁（mount 入口有 _nanqiGlass 防重入）。
const dlgObserver=new MutationObserver(muts=>{
 if(!active)return;
 for(const m of muts){
  const d=m.target;
  if(d.open){
   if(d._nanqiGlass&&d._nanqiGlass.rec)d._nanqiGlass.rec();
   else{
    cancelAnimationFrame(d._nanqiRaf);clearTimeout(d._nanqiT);
    const go=()=>{if(active&&d.open&&!d._nanqiGlass)mount(d,16);};
    d._nanqiRaf=requestAnimationFrame(go);d._nanqiT=setTimeout(go,120);
   }
  }
 }
});
for(const[sel]of HOSTS){
 const el=document.querySelector(sel);
 if(el&&el.tagName==='DIALOG')dlgObserver.observe(el,{attributes:true,attributeFilter:['open']});
}
reduced&&reduced.addEventListener&&reduced.addEventListener('change',()=>{if(active){unmountAll();mountAll();}});
sync();
})();
