const {test}=require('node:test');
const assert=require('node:assert/strict');
const {Session}=require('../twitch_bot/static/training-engine.js');
const cases=['none','delete','timeout','ban'].map(severity=>({severity,text:severity,explanation:'reason'}));
const setup=()=>{const s=new Session(cases,{random:()=>.1});s.start();return s;};
test('safe messages and duplicate decisions',()=>{const s=setup();const row=s.messages[0];s.act(row.id,'keep');s.act(row.id,'keep');assert.equal(s.correct,1);assert.equal(s.mistakes,0);});
test('held severe message requires rejection and sanction',()=>{const s=setup();const row=s.spawn(cases[3],{held:true});s.act(row.id,'reject-ban');assert.equal(s.correct,2);assert.equal(row.user.banned,true);assert.equal(row.deleted,true);assert.equal(s.act(row.id,'ban'),false);});
test('reject without sanction still expires',()=>{const s=setup();const row=s.spawn(cases[2],{held:true});s.act(row.id,'reject');s.advance(19000);assert.equal(row.missed,true);});
test('timeout lasts two simulated minutes',()=>{const s=setup();const row=s.spawn(cases[2]);s.act(row.id,'timeout');assert.equal(row.user.timeoutUntil,120000);assert.equal(s.correct,1);});
test('pause stops actions and time',()=>{const s=setup();s.paused=true;s.advance(30000);assert.equal(s.elapsed,0);assert.equal(s.act(s.messages[0].id,'delete'),false);assert.equal(s.mistakes,0);});
test('false positive counts as mistake',()=>{const s=setup();s.act(s.messages[0].id,'ban');assert.equal(s.mistakes,1);});
test('finish prevents later actions',()=>{const s=setup();s.advance(s.duration);assert.equal(s.finished,true);assert.equal(s.running,false);assert.equal(s.act(s.messages[0].id,'keep'),false);});
test('message and feedback buffers are bounded',()=>{const s=setup();for(let i=0;i<100;i++){const row=s.spawn(cases[0]);s.act(row.id,'keep');}assert.equal(s.messages.length,70);assert.equal(s.history.length,8);});
test('violations are independently spaced 5 to 10 minutes, including first',()=>{
 for(const random of [()=>0,()=>.999]){
  const s=new Session(cases,{random});s.start({duration:3600000,difficulty:'hard'});
  let last=0,seen=new Set(),count=0;
  for(let t=0;t<3500000;t+=1000){
   s.advance(1000);
   for(const row of s.messages){if(row.example.severity==='none'||seen.has(row.id))continue;
    seen.add(row.id);const interval=row.created-last;assert.ok(interval>=300000&&interval<=601000,interval);last=row.created;count++;
   }
  }
  assert.ok(count>=5);
 }
});
test('normal conversation has a calmer independent cadence',()=>{
 const s=setup();assert.ok(s.nextArrival>=12000&&s.nextArrival<=25000);
 const initial=s.messages.length;s.advance(10000);assert.equal(s.messages.length,initial);
 s.advance(20000);assert.equal(s.messages.filter(row=>row.example.severity!=='none').length,0);
});
test('selected timeout duration is applied and invalid duration ignored',()=>{
 const s=setup(),row=s.spawn(cases[2]);assert.equal(s.act(row.id,'timeout',0),false);
 s.act(row.id,'timeout',3600);assert.equal(row.user.timeoutUntil,3600000);assert.equal(s.correct,1);
});
test('inline and queue decisions operate on the same held message once',()=>{
 const s=setup(),row=s.spawn(cases[1],{held:true});s.act(row.id,'reject');assert.equal(s.act(row.id,'allow'),false);assert.equal(s.correct,1);assert.equal(row.published,false);
});
test('pause preserves the violation deadline',()=>{
 const s=setup(),deadline=s.nextViolation;s.paused=true;s.advance(600000);assert.equal(s.elapsed,0);assert.equal(s.nextViolation,deadline);
});
