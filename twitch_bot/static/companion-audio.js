"use strict";
(function(root,factory){
  const api=factory();if(typeof module==='object'&&module.exports)module.exports=api;
  if(root)root.CompanionAudio=api.CompanionAudio;
})(typeof window!=='undefined'?window:globalThis,()=>{
  function gainFor(buffer){
    let peak=0,power=0,count=0;
    for(let channel=0;channel<buffer.numberOfChannels;channel++){
      const samples=buffer.getChannelData(channel);
      for(const sample of samples){peak=Math.max(peak,Math.abs(sample));power+=sample*sample;count++;}
    }
    if(peak<.0001)return 0;
    return Math.min(4,Math.max(1,.13/Math.sqrt(power/Math.max(1,count))));
  }
  class CompanionAudio{
    constructor({env=globalThis,onState=()=>{}}={}){
      this.env=env;this.onState=onState;this.volume=1;this.serial=0;this.context=null;this.end=null;this.nodes=[];this.timers=[];
    }
    contextFor(){
      if(!this.context){const Type=this.env.AudioContext||this.env.webkitAudioContext;if(Type)this.context=new Type();}
      return this.context;
    }
    unlock(){
      try{const context=this.contextFor();if(context&&context.state!=='running')return Promise.resolve(context.resume()).catch(()=>{});}catch{}
      return Promise.resolve();
    }
    setVolume(value){
      this.volume=Math.max(0,Math.min(1,Number.isFinite(value)?value:1));
      if(this.output)this.output.gain.value=this.volume;
      if(this.media)this.media.volume=this.volume;
    }
    cleanup(){
      for(const timer of this.timers)this.env.clearTimeout(timer);this.timers=[];
      this.abort?.abort();this.abort=null;
      for(const node of this.nodes){try{node.onended=null;node.stop?.();node.disconnect?.();}catch{}}
      this.nodes=[];this.output=null;
      if(this.media){this.media.onended=this.media.onerror=this.media.onloadedmetadata=null;this.media.pause();this.media=null;}
    }
    cancel(){
      this.serial++;const end=this.end;this.end=null;this.cleanup();if(end)end({status:'cancelled'});
    }
    play({url=null}={}){
      this.cancel();const ticket=this.serial;
      return new Promise(resolve=>{
        this.end=resolve;
        const active=()=>ticket===this.serial&&this.end===resolve;
        const emit=(status,kind)=>{if(active())this.onState({status,kind});};
        const finish=(status,kind)=>{if(!active())return;this.end=null;this.cleanup();this.onState({status,kind});resolve({status,kind});};
        const watch=(fn,ms)=>{if(active())this.timers.push(this.env.setTimeout(()=>{if(active())fn();},ms));};
        const unavailable=()=>finish('unavailable','original');
        const media=async()=>{
          if(!active())return;
          if(!this.env.Audio){unavailable();return;}
          const audio=new this.env.Audio(url);this.media=audio;audio.volume=this.volume;
          audio.onended=()=>finish('ended','original');audio.onerror=()=>{if(active()){audio.onended=audio.onerror=null;audio.pause();this.media=null;unavailable();}};
          try{await audio.play();if(!active()){audio.pause();return;}emit('playing','original');}
          catch(error){if(!active())return;if(error.name==='NotAllowedError')finish('blocked','original');else unavailable();}
          watch(()=>finish('unavailable','original'),90000);
        };
        const startBuffer=async(buffer,kind,context)=>{
          if(!active())return;
          if(context.state!=='running')await Promise.race([Promise.resolve(context.resume()),new Promise(resolve=>watch(resolve,1500))]);
          if(!active())return;
          if(context.state!=='running'){finish('blocked',kind);return;}
          const gain=gainFor(buffer);if(!gain){unavailable();return;}
          const source=context.createBufferSource(),boost=context.createGain(),output=context.createGain();
          source.buffer=buffer;boost.gain.value=gain;output.gain.value=this.volume;
          source.connect(boost);
          if(context.createDynamicsCompressor){
            const compressor=context.createDynamicsCompressor();compressor.threshold.value=-12;compressor.knee.value=12;compressor.ratio.value=4;compressor.attack.value=.003;compressor.release.value=.15;
            boost.connect(compressor);compressor.connect(output);this.nodes.push(compressor);
          }else boost.connect(output);
          output.connect(context.destination);this.output=output;this.nodes.push(source,boost,output);
          source.onended=()=>finish('ended',kind);source.start();emit('playing',kind);
          watch(()=>finish('unavailable',kind),buffer.duration*1000+8000);
        };
        const start=async()=>{
          if(!url){unavailable();return;}
          emit('loading','original');
          let context;try{context=this.contextFor();}catch{}
          if(!context||!this.env.fetch){await media();return;}
          this.abort=new this.env.AbortController();
          watch(()=>this.abort?.abort(),12000);
          try{
            const response=await this.env.fetch(url,{signal:this.abort.signal});if(!response.ok)throw new Error('audio');
            const data=await response.arrayBuffer();if(!active())return;
            const buffer=await context.decodeAudioData(data);if(active())await startBuffer(buffer,'original',context);
          }catch(error){if(!active())return;if(error.name==='NotAllowedError')finish('blocked','original');else await media();}
        };
        start().catch(()=>{if(active())unavailable();});
        watch(()=>finish('unavailable','original'),90000);
      });
    }
  }
  return {CompanionAudio,gainFor};
});
