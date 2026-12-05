const {test}=require('node:test'),assert=require('node:assert/strict');
const {DesktopPonyModel}=require('../twitch_bot/static/desktop-pony-engine.js');
const fs=require('node:fs'),path=require('node:path');
const image={width:100,height:80,url:'/assets/test/right.gif',frames:2,duration:100};
function behavior(name,more={}){return {name,chance:.1,minDuration:5,maxDuration:15,speed:0,right:'right.gif',left:'left.gif',rightCenter:[51,32],leftCenter:[49,32],movement:'None',group:1,...more};}
function fixture(){return {variants:{adult:{id:'adult',defaultGroup:1,urlBase:'/assets/test/',assets:{'voice.mp3':{url:'/assets/test/voice.mp3'},'right.gif':image,'left.gif':{...image,url:'/assets/test/left.gif'}},behaviors:[
  behavior('stand',{chance:.1}),behavior('walk',{chance:.3,speed:3}),behavior('dress',{group:2,chance:1}),
  behavior('any',{group:0,chance:.1}),behavior('manual',{skip:true,chance:1}),behavior('partner',{followTarget:'Angel',chance:1}),
  behavior('broken',{right:'missing.gif',chance:1})
],speeches:[{name:'hi',text:'Hi...',skip:false,group:0},{name:'normal',files:['voice.mp3'],text:'Hello',skip:false,group:1},{name:'dress',files:['voice.mp3'],text:'Gala',skip:false,group:2},{name:'manual',files:['voice.mp3'],text:'Theme',skip:true,group:0}]}}};}
test('relative weights honor group, skip, missing images and absent partners',()=>{
  const model=new DesktopPonyModel(fixture());
  assert.deepEqual(model.eligibleBehaviors(1).map(b=>b.name),['stand','walk','any']);
  assert.equal(model.chooseBehavior(1,()=>0).name,'stand');
  assert.equal(model.chooseBehavior(1,()=>.3).name,'walk');
  assert.equal(model.chooseBehavior(1,()=>.99).name,'any');
  model.setPartners(['ANGEL']);assert(model.eligibleBehaviors(1).some(b=>b.name==='partner'));
});
test('duration is uniform seconds converted to milliseconds and speed matches upstream',()=>{
  const m=new DesktopPonyModel(fixture()),b=m.getBehavior('WaLk');
  assert.equal(m.durationMs(b,()=>0),5000);assert.equal(m.durationMs(b,()=>.5),10000);assert.equal(m.durationMs(b,()=>1),15000);
  assert.equal(m.speedPixelsPerSecond(b),100);
});
test('sprite preserves original left/right assets and explicit anchor centers',()=>{
  const m=new DesktopPonyModel(fixture()),b=m.getBehavior('stand');
  assert.deepEqual(m.sprite(b,'right').center,[51,32]);assert.deepEqual(m.sprite(b,false).center,[49,32]);
  assert.equal(m.sprite(b,'left').url,'/assets/test/left.gif');
  assert.equal(m.sprite('broken'),null);
  assert.deepEqual(m.sprite({...b,rightCenter:[0,0]}).center,[50,40]);
  assert.equal(m.sprite({...b,right:'../secret'}),null);
});
test('speech lookup is case insensitive, random speeches filter skip and groups',()=>{
  const m=new DesktopPonyModel(fixture());
  assert.equal(m.speech('HI').text,'Hi...');assert.equal(m.randomSpeech(1,()=>0).name,'normal');
  assert.equal(m.randomSpeech(1,()=>1).name,'normal');assert.equal(m.randomSpeech(2,()=>1).name,'dress');
});
test('actual upstream catalogue preserves models, links and group-specific aliases',()=>{
  const file=path.join(__dirname,'../twitch_bot/static/companion/desktop-ponies/catalogue.json');
  const catalogue=JSON.parse(fs.readFileSync(file,'utf8')),m=new DesktopPonyModel(catalogue);
  assert.equal(m.defaultGroup,1);assert.equal(m.getBehavior('goto_galla').linkedBehavior,'stand_left');
  assert.equal(m.poseBehavior('drag',2).name,'gala_drag');
  assert.equal(m.poseBehavior('walk',2).name,'trot');
  assert.equal(m.poseBehavior('fly',2).name,'fly_gala');
  for(const id of ['adult','filly','flutterbat']){
    m.setVariant(id);assert.equal(m.variantId,id);
    for(const behavior of m.allBehaviors()){
      assert(m.sprite(behavior,'left'),id+': '+behavior.name+' left');
      assert(m.sprite(behavior,'right'),id+': '+behavior.name+' right');
    }
  }
  m.setVariant('filly');assert.equal(m.poseBehavior('sit').name,'Sit');assert.equal(m.poseBehavior('drag').name,'Sleep');
  assert.deepEqual(m.sprite(m.poseBehavior('sit'),'left').center,[24,24]);
  m.setVariant('flutterbat');assert.equal(m.defaultGroup,3);assert.equal(m.poseBehavior('sleep').name,'bat-stand');
});

test('Twilight characters keep native adult, filly and princess pose aliases and groups',()=>{
  const catalogue=JSON.parse(require('node:fs').readFileSync(require('node:path').join(__dirname,'../twitch_bot/static/companion/desktop-ponies/catalogue.json'),'utf8'));
  const model=new DesktopPonyModel(catalogue,'twilight');
  assert.equal(model.characterId,'twilight');
  // Source warp2 is an invisible 1×1 transit frame; directed navigation stays visible.
  assert.equal(model.poseBehavior('fly').name,'walk');
  assert.deepEqual(model.variantsForCharacter('twilight').map(([id])=>id),['twilight','twilight_filly','twilight_princess']);
  assert.deepEqual(model.variantsForCharacter('fluttershy').map(([id])=>id),['adult','filly','flutterbat']);
  assert.equal(model.poseBehavior('stand').name,'stand');
  assert.equal(model.poseBehavior('sleep').name,'Read');
  assert.equal(model.poseBehavior('drag').name,'Drag');
  assert.equal(model.poseBehavior('poke').name,'Conga');
  model.setVariant('twilight_filly');
  assert.equal(model.poseBehavior('stand').name,'stand2');
  assert.equal(model.poseBehavior('walk').name,'walk2');
  model.setVariant('twilight_princess');
  assert.equal(model.poseBehavior('fly',1).name,'fly');
  assert.equal(model.poseBehavior('stand',2).name,'dress stand');
  assert.equal(model.poseBehavior('walk',2).name,'dress walk');
  assert.equal(model.poseBehavior('fly',2).name,'dress fly');
  for(const id of ['twilight','twilight_filly','twilight_princess']){
    model.setVariant(id);
    for(const group of model.variant.groups.length?model.variant.groups.map(g=>g.id):[0])
      for(const pose of ['stand','sit','walk','fly','drag','sleep','poke','flee']){
        const behavior=model.poseBehavior(pose,group);
        assert(behavior&&model.available(behavior),id+' / '+group+' / '+pose);
        assert(model.inGroup(behavior,group),id+' uses a costume from another group');
      }
  }
});

test('all pony variants offer only original recordings, never text-only speech',()=>{
 const catalogue=JSON.parse(fs.readFileSync(path.join(__dirname,'../twitch_bot/static/companion/desktop-ponies/catalogue.json'),'utf8'));
 const model=new DesktopPonyModel(catalogue);
 for(const [id,count] of Object.entries({adult:26,filly:0,flutterbat:0,twilight:26,twilight_filly:1,twilight_princess:0,starlight:0,starlight_season5:0})){
  model.setVariant(id);assert.equal(model.recordedSpeeches().length,count,id);
  for(const line of model.recordedSpeeches())assert(model.speechAudio(line),line.name);
  if(!count)assert.equal(model.randomSpeech(),null);
  else assert(model.speechAudio(model.randomSpeech()));
 }
});
