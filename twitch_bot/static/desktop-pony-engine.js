"use strict";
// A small, data-driven adapter for Desktop Ponies' original pony.ini rules.
(function(root,factory){
  const api=factory();
  if(typeof module==='object'&&module.exports)module.exports=api;
  if(root)root.DesktopPonyModel=api.DesktopPonyModel;
})(typeof window!=='undefined'?window:globalThis,()=>{
  const lower=value=>String(value??'').toLowerCase();
  const number=(value,fallback=0)=>Number.isFinite(Number(value))?Number(value):fallback;
  const sample=rng=>Math.max(0,Math.min(1,number(rng(),0)));
  const vector=value=>Array.isArray(value)&&value.length===2&&value.every(v=>Number.isFinite(Number(v)))?value.map(Number):null;
  const localUrl=value=>typeof value==='string'&&value.startsWith('/assets/')&&!value.startsWith('//')&&!/[\\]|(?:^|\/)\.\.(?:\/|$)|%2f|%5c/i.test(value)?value:null;

  class DesktopPonyModel{
    constructor(catalogue,variant='adult'){
      this.catalogue=catalogue&&typeof catalogue==='object'?catalogue:{};
      const variants=this.catalogue.variants||{};
      this.variants=Array.isArray(variants)?Object.fromEntries(variants.filter(v=>v&&v.id).map(v=>[v.id,v])):variants;
      this.partners=new Set();
      this.setVariant(variant);
    }
    setVariant(id){
      const selected=Object.prototype.hasOwnProperty.call(this.variants,id)?id:Object.keys(this.variants)[0];
      this.variantId=selected||'';
      this._variant=this.variants[selected]||{id:'',behaviors:[],assets:{},speeches:[]};
      return this._variant;
    }
    get variant(){return this._variant;}
    characterFor(id){return this.variants[id]?.character||(/^twilight(?:_|$)/.test(id)?'twilight':'fluttershy');}
    get characterId(){return this.characterFor(this.variantId);}
    variantsForCharacter(character){return Object.entries(this.variants).filter(([id])=>this.characterFor(id)===character);}
    get defaultGroup(){return number(this._variant.defaultGroup,this.behaviors[0]?.group??0);}
    get behaviors(){return Array.isArray(this._variant.behaviors)?this._variant.behaviors:[];}
    allBehaviors(){return this.behaviors.slice();}
    getBehavior(name){return this.behaviors.find(b=>lower(b.name)===lower(name))||null;}
    setPartners(names){this.partners=new Set((Array.isArray(names)?names:[]).map(lower));}
    asset(filename){
      if(typeof filename!=='string'||!filename||/[/\\]/.test(filename)||filename==='.'||filename==='..')return null;
      const assets=this._variant.assets||{};
      return Object.prototype.hasOwnProperty.call(assets,filename)?assets[filename]:null;
    }
    sprite(behavior,direction='right'){
      const b=typeof behavior==='string'?this.getBehavior(behavior):behavior;
      if(!b)return null;
      const right=direction!==false&&lower(direction)!=='left';
      const name=b[right?'right':'left'];
      const asset=this.asset(name);
      if(!asset)return null;
      const width=number(asset.width),height=number(asset.height);
      const url=localUrl(asset.url||((this._variant.urlBase||'')+encodeURIComponent(name)));
      if(!url||width<=0||height<=0)return null;
      let center=vector(b[right?'rightCenter':'leftCenter']);
      if(!center||center[0]===0&&center[1]===0)center=[width/2,height/2];
      return {url,width,height,center,frames:number(asset.frames,1),duration:number(asset.duration)};
    }
    scenePartner(behavior, direction='right'){
      if(this.variantId!=='starlight'||behavior?.followTarget!=='Sunburst')return null;
      const outfits={friendship1:'sunburst-cape-idle',friendship2:'sunburst-idle'};
      const outfit=outfits[behavior.name];
      if(!outfit)return null;
      const lead=this.sprite(behavior,direction),width=88,height=92,gap=4;
      if(!lead)return null;
      const facingLeft=direction==='left';
      // Express the partner's bounds relative to the same widget anchor as the lead.
      const cx=lead.center[0]+(facingLeft?width+gap:-lead.width-gap);
      const cy=lead.center[1]+height-lead.height;
      return {url:'/assets/companion/desktop-ponies/sunburst/'+outfit+'-'+(facingLeft?'right':'left')+'.gif',
        width,height,center:[cx,cy]};
    }
    available(behavior){return !!(this.sprite(behavior,'right')&&this.sprite(behavior,'left'));}
    reachable(behavior){return !behavior.followTarget||this.partners.has(lower(behavior.followTarget));}
    inGroup(behavior,group){return number(behavior.group)===0||number(behavior.group)===number(group);}
    eligibleBehaviors(group=this.defaultGroup){
      return this.behaviors.filter(b=>!b.skip&&this.inGroup(b,group)&&this.reachable(b)&&this.available(b));
    }
    chooseBehavior(group=this.defaultGroup,rng=Math.random){
      let candidates=this.eligibleBehaviors(group);
      if(!candidates.length)candidates=this.behaviors.filter(b=>!b.skip&&this.reachable(b)&&this.available(b));
      if(!candidates.length)candidates=this.behaviors.filter(b=>this.reachable(b)&&this.available(b));
      if(!candidates.length)return null;
      const weighted=candidates.filter(b=>number(b.chance)>0);
      if(!weighted.length)return candidates[0];
      const total=weighted.reduce((sum,b)=>sum+number(b.chance),0);
      let threshold=sample(rng)*total;
      for(const behavior of weighted){threshold-=number(behavior.chance);if(threshold<0)return behavior;}
      return weighted[weighted.length-1];
    }
    durationMs(behavior,rng=Math.random){
      const b=typeof behavior==='string'?this.getBehavior(behavior):behavior;
      if(!b)return 0;
      const a=Math.max(0,number(b.minDuration,5)),z=Math.max(0,number(b.maxDuration,15));
      return (Math.min(a,z)+Math.abs(z-a)*sample(rng))*1000;
    }
    speedPixelsPerSecond(behavior){
      const b=typeof behavior==='string'?this.getBehavior(behavior):behavior;
      return Math.max(0,number(b?.speed))*100/3;
    }
    poseBehavior(pose,group=this.defaultGroup){
      const key=lower(pose),g=number(group),behaviors=this.behaviors.filter(b=>this.available(b));
      const flagged=movement=>behaviors.find(b=>number(b.group)===g&&lower(b.movement)===movement);
      const stationary=()=>behaviors.find(b=>number(b.group)===g&&!b.skip&&!b.followTarget&&this.speedPixelsPerSecond(b)===0)||
        behaviors.find(b=>this.inGroup(b,g)&&this.speedPixelsPerSecond(b)===0)||behaviors.find(b=>this.speedPixelsPerSecond(b)===0)||behaviors[0]||null;
      if(key==='drag')return flagged('dragged')||behaviors.find(b=>lower(b.movement)==='sleep')||flagged('mouseover')||stationary();
      if(key==='sleep')return behaviors.find(b=>lower(b.movement)==='sleep')||stationary();
      if(['pet','hover','mouseover','shy','surprised'].includes(key))return flagged('mouseover')||stationary();
      const names=this.variantId==='twilight_filly'?{
        stand:['stand2'],sit:['stand2'],walk:['walk2','walk'],fly:['walk2','walk'],poke:['stand'],flee:['walk2','walk']
      }:this.variantId==='twilight_princess'?(g===2?{
        stand:['dress stand'],sit:['dress stand'],walk:['dress walk'],fly:['dress fly'],flyup:['dress fly'],poke:['dress stand'],flee:['dress fly']
      }:{
        stand:['stand'],sit:['stand'],walk:['walk'],fly:['fly'],flyup:['fly'],poke:['stand'],flee:['gallop','zoom']
      }):this.variantId==='twilight'?{
        stand:['stand'],sit:['Read','stand'],walk:['walk'],fly:['walk'],flyup:['walk'],poke:['Conga'],flee:['gallop'],stare:['stand']
      }:this.variantId==='filly'?{
        stand:['Stand'],sit:['Sit'],walk:['Trot'],fly:['Fly'],flyup:['FlyUp'],poke:['Stand']
      }:this.variantId==='flutterbat'?{
        stand:['bat-stand'],sit:['bat-stand'],walk:['bat-walk'],fly:['bat-fly'],poke:['bat-stand']
      }:g===2?{
        stand:['stand_left','stand_wings'],sit:['stand_left'],walk:['trot','trot_wings'],fly:['fly_gala'],poke:['critter_catch','critter']
      }:{
        stand:['stand'],sit:['mouseover'],walk:['walk'],fly:['fly_straight','fly'],flyup:['fly'],poke:['Conga'],flee:['gallop'],stare:['stare']
      };
      for(const name of names[key]||[pose]){const b=this.getBehavior(name);if(b&&this.available(b)&&this.inGroup(b,g))return b;}
      if(['walk','fly','flyup','flee'].includes(key))return behaviors.find(b=>this.inGroup(b,g)&&this.speedPixelsPerSecond(b)>0&&!b.followTarget)||stationary();
      return stationary();
    }
    aliases(pose,group=this.defaultGroup){return this.poseBehavior(pose,group);}
    speech(name){return (this.variant.speeches||[]).find(s=>lower(s.name)===lower(name))||null;}
    speechAudio(line){return (line?.files||[]).map(file=>this.asset(file)).find(asset=>asset&&localUrl(asset.url))||null;}
    recordedSpeeches(){return (this.variant.speeches||[]).filter(line=>this.speechAudio(line));}
    randomSpeech(group=this.defaultGroup,rng=Math.random){
      const speeches=this.recordedSpeeches().filter(s=>!s.skip&&this.inGroup(s,group));
      return speeches.length?speeches[Math.min(speeches.length-1,Math.floor(sample(rng)*speeches.length))]:null;
    }
  }
  return {DesktopPonyModel};
});
