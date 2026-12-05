/* A local-only state machine. No fetch, Twitch client, or moderation API exists here. */
(function(root,factory){
  const value=factory();
  if(typeof module==="object"&&module.exports)module.exports=value;
  else root.ModerationPractice=value;
})(typeof globalThis!=="undefined"?globalThis:this,function(){
  "use strict";
  class Session {
    constructor(cases,{random=Math.random}={}) {
      this.cases=cases;this.random=random;this.reset();
    }
    reset(){
      this.elapsed=0;this.running=false;this.paused=false;this.finished=false;this.duration=1800000;
      this.messages=[];this.people=new Map();this.history=[];this.nextId=1;this.nextArrival=0;this.nextViolation=Infinity;
      this.correct=0;this.mistakes=0;this.missed=0;this.streak=0;this.best=0;this.goodRun=0;
      this.difficulty="normal";
    }
    start({duration=1800000,difficulty="normal"}={}) {
      this.reset();this.running=true;this.duration=duration;this.difficulty=difficulty;
      const safe=this.cases.filter(item=>item.severity==="none");
      for(let i=0;i<4;i++)this.spawn(safe[i%safe.length],{held:false});
      this.schedule();this.scheduleViolation();
    }
    schedule(){
      const ranges={easy:[20000,40000],normal:[12000,25000],hard:[8000,16000]};
      const [min,max]=ranges[this.difficulty]||ranges.normal;
      this.nextArrival=this.elapsed+min+this.random()*(max-min);
    }
    user(){
      const active=[...this.people.values()].filter(p=>!p.banned&&p.timeoutUntil<=this.elapsed);
      if(active.length&&this.random()<.55)return active[Math.floor(this.random()*active.length)];
      const id="viewer_"+(this.people.size+1);
      const names=["MoonReader","TeaAndStars","CloudPony","NightOwl","MintCookie","PixelHoof","CozyFox","PurpleComet","QuietLeaf","StarGuest"];
      const user={id,name:names[this.people.size%names.length]+"_"+(this.people.size+1),banned:false,timeoutUntil:0};
      this.people.set(id,user);return user;
    }
    spawn(example,{held=false,user=null}={}) {
      user=user||this.user();
      const row={id:this.nextId++,user,text:example.text,example,held,reviewed:false,published:!held,
        deleted:false,chatDecision:false,created:this.elapsed,missed:false};
      this.messages.push(row);
      if(this.messages.length>70)this.messages.shift();
      return row;
    }
    scheduleViolation(){this.nextViolation=this.elapsed+300000+this.random()*300000;}
    generate(bad=false){
      const pool=this.cases.filter(item=>(item.severity!=="none")===bad);
      const item=pool[Math.floor(this.random()*pool.length)];
      this.spawn(item,{held:this.random()<(bad?.5:.08)});
    }
    advance(ms){
      if(!this.running||this.paused)return;
      this.elapsed=Math.min(this.duration,this.elapsed+Math.max(0,ms));
      if(this.elapsed>=this.nextArrival&&this.elapsed<this.duration){this.generate();this.schedule();}
      if(this.elapsed>=this.nextViolation&&this.elapsed<this.duration){this.generate(true);this.scheduleViolation();}
      for(const row of this.messages){
        const unresolved=(row.held&&!row.reviewed)||(row.example.severity!=="none"&&!row.chatDecision&&(row.published||["timeout","ban"].includes(row.example.severity)));
        if(unresolved&&!row.missed&&this.elapsed-row.created>18000){row.missed=true;this.missed++;this.streak=0;}
      }
      if(this.elapsed>=this.duration){this.running=false;this.finished=true;}
    }
    score(correct,row,message){
      if(correct){this.correct++;this.streak++;this.best=Math.max(this.best,this.streak);}
      else{this.mistakes++;this.streak=0;}
      this.history.unshift({correct,text:message+" "+row.example.explanation});
      this.history=this.history.slice(0,8);
    }
    review(row,allow){
      if(!row.held||row.reviewed)return false;
      row.reviewed=true;row.published=allow;
      this.score(allow===(row.example.severity==="none"),row,allow?"Сообщение разрешено.":"Сообщение отклонено.");
      if(!allow&&row.example.severity==="delete")row.chatDecision=true;
      return true;
    }
    moderate(row,action,duration=120){
      if(!row.chatDecision){
        this.score(action===(row.example.severity==="none"?"keep":row.example.severity),row,
          {keep:"Решено оставить.",delete:"Сообщение удалено.",timeout:"Выдан таймаут.",ban:"Выдан бан."}[action]);
        row.chatDecision=true;
      }
      if(action==="keep")return;
      if(action==="delete"){row.deleted=true;return;}
      if(action==="ban")row.user.banned=true;
      else row.user.timeoutUntil=this.elapsed+duration*1000;
      for(const message of this.messages){
        if(message.user.id!==row.user.id)continue;
        message.deleted=true;message.chatDecision=true;
        if(message.held&&!message.reviewed){message.reviewed=true;message.published=false;}
      }
    }
    act(id,action,duration=120){
      if(!this.running||this.paused)return false;
      if(!Number.isInteger(duration)||duration<1||duration>1209600)return false;
      const row=this.messages.find(row=>row.id===id);
      const actions=["allow","reject","reject-timeout","reject-ban","keep","delete","timeout","ban"];
      if(!row||!actions.includes(action))return false;
      if(action.startsWith("reject")||action==="allow"){
        if(!this.review(row,action==="allow"))return false;
        if(action==="reject-timeout")this.moderate(row,"timeout",duration);
        if(action==="reject-ban")this.moderate(row,"ban");
      }else{
        if(row.deleted)return false;
        this.moderate(row,action,duration);
      }
      return true;
    }
    stats(){
      const total=this.correct+this.mistakes+this.missed;
      return {correct:this.correct,mistakes:this.mistakes,missed:this.missed,best:this.best,
        accuracy:total?Math.round(this.correct/total*100):100,
        remaining:Math.max(0,this.duration-this.elapsed)};
    }
  }
  return {Session};
});
