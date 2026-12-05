const {test}=require('node:test'),assert=require('node:assert/strict');
const {limits,advance,fitScale}=require('../twitch_bot/static/companion-motion.js');
const {DesktopPonyModel}=require('../twitch_bot/static/desktop-pony-engine.js');
const catalogue=require('../twitch_bot/static/companion/desktop-ponies/catalogue.json');

test('both facing directions share one safe movement interval',()=>{
 const model=new DesktopPonyModel(catalogue),b=model.getBehavior('gallop');
 const pair=[model.sprite(b,'right'),model.sprite(b,'left')],r=limits(pair,1440,1000);
 assert.equal(r.left,34);
 for(const s of pair)for(const x of [r.left,r.right]){
  const left=x+54-s.center[0];assert(left>=4);assert(left+s.width<=1436);
 }
});
test('cursor avoidance escapes a wall rather than flipping on every frame',()=>{
 const r={left:34,right:1300,top:4,bottom:886};
 for(const pointer of [{x:100,y:457},{x:200,y:457}]){
  let state={x:40,y:400,vx:-200,vy:0},turns=0,previous=state.vx;
  for(let i=0;i<190;i++){
   const next=advance(state,.016,r,pointer);
   assert(Math.abs(next.x-state.x)<=4);assert(next.x>=r.left&&next.x<=r.right);
   if(Math.sign(next.vx)!==Math.sign(previous))turns++;previous=next.vx;state=next;
  }
  assert(state.x>200);assert(turns<5,{turns});
 }
});
test('all edges reflect velocity without losing progress or exceeding frame speed',()=>{
 const r={left:10,right:100,top:20,bottom:120};
 for(const initial of [{x:10,y:60,vx:-100,vy:0},{x:100,y:60,vx:100,vy:0},
  {x:50,y:20,vx:0,vy:-100},{x:50,y:120,vx:0,vy:100}]){
  const next=advance(initial,.02,r);assert(next.x>=10&&next.x<=100&&next.y>=20&&next.y<=120);
  assert(Math.hypot(next.x-initial.x,next.y-initial.y)>0);
  assert(Math.hypot(next.x-initial.x,next.y-initial.y)<=2.01);
 }
});
test('tiny screens have finite non-inverted bounds',()=>{
 const model=new DesktopPonyModel(catalogue,'flutterbat'),b=model.poseBehavior('drag');
 const r=limits([model.sprite(b,'right'),model.sprite(b,'left')],90,80,2);
 assert(r.left<=r.right&&r.top<=r.bottom);assert(Object.values(r).every(Number.isFinite));
 const next=advance({x:r.left,y:r.top,vx:100,vy:100},5,r);
 assert(Number.isFinite(next.x)&&Number.isFinite(next.y));
});
test('large poses on narrow screens use native pixels instead of being trapped at 2x',()=>{
 const model=new DesktopPonyModel(catalogue),b=model.getBehavior('gallop');
 const pair=[model.sprite(b,'right'),model.sprite(b,'left')];
 assert.equal(fitScale(pair,320,640,2),1);assert.equal(fitScale(pair,1440,1000,2),2);
 const r=limits(pair,320,640,fitScale(pair,320,640,2));assert(r.right-r.left>100);
});
