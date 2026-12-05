const {test}=require('node:test'),assert=require('node:assert/strict');
const {CompanionAudio,gainFor}=require('../twitch_bot/static/companion-audio.js');
const flush=async()=>{for(let i=0;i<12;i++)await Promise.resolve();};
function buffer(value=.02,duration=2){return {numberOfChannels:1,duration,getChannelData:()=>new Float32Array(1000).fill(value)};}
function environment(){
 const nodes=[],spoken=[],contexts=[],states=[];
 class AudioContext{
  constructor(){this.state='running';this.sampleRate=44100;this.destination={};contexts.push(this);}
  resume(){this.state='running';return Promise.resolve();}
  decodeAudioData(){return Promise.resolve(buffer());}
  createBufferSource(){const node={connect(){},disconnect(){},start(){this.started=true;},stop(){this.stopped=true;}};nodes.push(node);return node;}
  createGain(){return {gain:{value:1},connect(){},disconnect(){}};}
  createBuffer(channels,length,rate){const data=new Float32Array(length);return {numberOfChannels:channels,duration:length/rate,getChannelData:()=>data};}
 }
 class Utterance{constructor(text){this.text=text;}}
 const env={AudioContext,SpeechSynthesisUtterance:Utterance,AbortController,setTimeout,clearTimeout,
  fetch:async()=>({ok:true,arrayBuffer:async()=>new ArrayBuffer(8)}),
  speechSynthesis:{getVoices:()=>[{name:'Microsoft Aria',lang:'en-US'}],speak:u=>{spoken.push(u);u.onstart?.();},cancel(){this.cancelled=true;}}};
 const player=new CompanionAudio({env,onState:s=>states.push(s)});
 return {player,env,nodes,spoken,contexts,states};
}
test('quiet recordings receive bounded gain, silent recordings are detected',()=>{
 assert.equal(gainFor(buffer(0)),0);assert.equal(gainFor(buffer(.01)),4);
 assert(gainFor(buffer(.07))>1);assert.equal(gainFor(buffer(.3)),1);
});
test('original audio plays at full configured volume and resolves on its end',async t=>{
 const f=environment();t.after(()=>f.player.cancel());
 const playback=f.player.play({url:'/voice.mp3',text:'Hello'});await flush();
 assert.equal(f.nodes.length,1);assert(f.nodes[0].started);assert.equal(f.player.output.gain.value,1);
 f.player.setVolume(.65);assert.equal(f.player.output.gain.value,.65);
 f.nodes[0].onended();assert.deepEqual(await playback,{status:'ended',kind:'original'});
});
test('text-only lines and Flutterbat never invoke synthesis or generated audio',async()=>{
 const f=environment();
 for(const text of ['Um...','Hi...','Spiiiiike?','Hsss.']){
  assert.equal((await f.player.play({text,fallback:true})).status,'unavailable');
 }
 assert.equal(f.spoken.length,0);assert.equal(f.nodes.length,0);assert.equal(f.player.context,null);
});
test('changing variant cancels pending loading and prevents stale playback',async t=>{
 const f=environment();t.after(()=>f.player.cancel());let resolveFetch;
 f.env.fetch=()=>new Promise(resolve=>resolveFetch=resolve);
 const old=f.player.play({url:'/old.mp3',text:'old'});
 const current=f.player.play({text:'New model'});
 resolveFetch({ok:true,arrayBuffer:async()=>new ArrayBuffer(8)});await flush();
 assert.equal((await old).status,'cancelled');assert.equal(f.nodes.length,0);
 assert.equal((await current).status,'unavailable');assert.equal(f.spoken.length,0);
});
test('missing speech support is reported and leaves no timers or active playback',async()=>{
 const f=environment();delete f.env.speechSynthesis;
 const result=await f.player.play({text:'Hi...'});
 assert.equal(result.status,'unavailable');assert.equal(f.player.timers.length,0);
});

test('failed original recording never substitutes a system voice',async()=>{
 const f=environment();f.env.fetch=async()=>{throw new Error('offline');};
 const result=await f.player.play({url:'/voice.mp3',text:'Hello',fallback:true});
 assert.equal(result.status,'unavailable');assert.equal(f.spoken.length,0);assert.equal(f.player.timers.length,0);
});
