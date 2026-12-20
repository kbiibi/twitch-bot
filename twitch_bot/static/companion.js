"use strict";
(() => {
  const panel=document.querySelector('#panel'),trigger=document.querySelector('.fluttershy-pet'),balloonPage=document.querySelector('#balloon-game');
  if(!panel||!trigger)return;
  const reduced=matchMedia('(prefers-reduced-motion: reduce)');
  const siteTheme=()=>window.SiteTheme?.current||'fluttershy';
  const characters={
    fluttershy:{name:'Флаттершай',label:'Флаттершай',variant:'adult'},
    twilight:{name:'Твайлайт',label:'Твайлайт Спаркл',variant:'twilight'},
    starlight:{name:'Старлайт Глиммер',label:'Старлайт Глиммер',variant:'starlight'}
  };
  let characterId=siteTheme(),characterSelections={},model=null,variantId=characters[characterId].variant,behaviorGroup=1,currentBehavior=null,displaySprite=null;
  const characterName=()=>characters[characterId].name;
  let speechEnabled=true,soundEnabled=false,voiceVolume=1,speechTimer=0,speechCooldown=0,lastScare=-Infinity;
  let speechRun=0,voicePending=false,textUntil=0,lastLine=null;
  let originalUntil=0,hoverResume=null;
  const sprites={
    stand:['stand_fluttershy_right.gif',102,78],
    sit:['flutter_mouseover_right.gif',96,82],
    walk:['trotcycle_fluttershy_right.gif',102,86],
    fly:['fly_fluttershy_right.gif',104,90],
    poke:['congafluttershy_right.gif',102,90],
    drag:['fluttershy_drag_right.gif',102,68],
    pet:['flutter_mouseover_right.gif',96,82],
    sleep:['sleeping_fluttershy_right.gif',78,78]
  };
  const twilightSprites={
    stand:['desktop-ponies/twilight/stand_twilight_right.gif',98,80,50,34],
    sit:['desktop-ponies/twilight/read.gif',132,88,85,26],
    walk:['desktop-ponies/twilight/trotcycle_twilight_right.gif',98,84,50,36],
    fly:['desktop-ponies/twilight/trotcycle_twilight_right.gif',98,84,50,36],
    poke:['desktop-ponies/twilight/congatwilight_right.gif',94,88,47,43],
    drag:['desktop-ponies/twilight/twilightdrag_right.gif',62,134,29,52],
    pet:['desktop-ponies/twilight/stand_twilight_right.gif',98,80,50,34],
    sleep:['desktop-ponies/twilight/read.gif',132,88,85,26]
  };
  function fallbackSprite(pose){
    if(characterId==='starlight'){
      const season5=variantId==='starlight_season5';
      const moving=pose==='walk'||pose==='fly';
      const folder=season5?'starlight_season5':'starlight';
      const file=moving?'starlightglimmer-trot-right.gif':'starlightglimmer-idle-right.gif';
      const width=season5?80:78;
      const trotCenterY=season5&&pose==='walk'?47:46;
      return ['desktop-ponies/'+folder+'/'+file,width,moving?94:90,width/2,moving?trotCenterY:44];
    }
    return (characterId==='twilight'?twilightSprites:sprites)[pose];
  }
  const widget=document.createElement('div');widget.id='pixel-companion';widget.className='pixel-companion';widget.hidden=true;widget.setAttribute('role','group');widget.setAttribute('aria-label','Пиксельная Флаттершай');
  const handle=document.createElement('button');handle.type='button';handle.className='companion-handle';handle.setAttribute('aria-label','Питомец Флаттершай: перетащить или погладить');handle.title='Перетащи меня. Действия — в кнопке ⋯. Стрелки — переместить.';
  const image=document.createElement('img');image.alt='';image.draggable=false;handle.append(image);
  const toggle=document.createElement('button');toggle.type='button';toggle.className='companion-menu-toggle';toggle.textContent='⋯';toggle.title='Действия питомца';toggle.setAttribute('aria-label','Действия питомца');toggle.setAttribute('aria-expanded','false');toggle.setAttribute('aria-controls','companion-menu');
  const menu=document.createElement('div');menu.id='companion-menu';menu.className='companion-menu';menu.hidden=true;menu.setAttribute('role','group');menu.setAttribute('aria-label','Действия питомца');
  const mood=document.createElement('span');mood.className='companion-mood';mood.textContent='♡';mood.setAttribute('aria-hidden','true');
  const status=document.createElement('span');status.className='sr-only';status.setAttribute('role','status');
  const speechBubble=document.createElement('span');speechBubble.className='companion-speech';speechBubble.hidden=true;speechBubble.setAttribute('role','status');
  const speechText=document.createElement('span'),speechNote=document.createElement('small'),retryVoice=document.createElement('button');
  speechNote.className='companion-audio-note';speechNote.hidden=true;retryVoice.type='button';retryVoice.textContent='Повторить звук';retryVoice.hidden=true;
  speechBubble.append(speechText,speechNote,retryVoice);
  const effectImage=document.createElement('img');effectImage.className='companion-effect';effectImage.alt='';effectImage.hidden=true;
  const partnerImage=document.createElement('img');partnerImage.className='companion-partner';partnerImage.alt='Сунбурст';partnerImage.hidden=true;
  widget.append(partnerImage,handle,toggle,menu,mood,status,speechBubble,effectImage);document.body.append(widget);
  for(const pose of Object.keys(sprites)){const preload=new Image();preload.src='/assets/companion/'+fallbackSprite(pose)[0];}
  let active=false,key='',mode='auto',navigation=true,x=24,y=80,size=1,preferredSize=1,pose='',restPose='stand';
  let frame=0,roamTimer=0,actionTimer=0,reactionTimer=0,saveTimer=0,rehomeTimer=0,epoch=0;
  let drag=null,hovered=false,followTarget=null,ignoreClickUntil=0,clicks=0,lastClick=0,exploreRequested=false;
  let lastHuman=performance.now(),lastNavigation=performance.now(),lastPointerRecord=-Infinity,pointerPosition=null;
  const voicePlayer=new CompanionAudio({onState({status,kind}){
    widget.dataset.audioStatus=status;speechBubble.dataset.audioKind=kind||'';
    const unavailable=status==='unavailable',blocked=status==='blocked';
    speechNote.textContent=blocked?'Браузер ожидает нажатия для включения звука':unavailable?'Не удалось воспроизвести запись':'';
    speechNote.hidden=!speechNote.textContent;retryVoice.hidden=!(blocked||unavailable);
  }});
  const safePages=new Set(['dashboard','commands','launcher','library','notebook']);
  function dimensions(){return {w:108*size,h:114*size};}
  function sceneSprites(){
    if(!model||!currentBehavior)return [displaySprite];
    return [model.sprite(currentBehavior,'right'),model.sprite(currentBehavior,'left'),
      model.scenePartner(currentBehavior,widget.dataset.facing)];
  }
  function limits(){
    return CompanionMotion.limits(sceneSprites(),innerWidth,innerHeight,size);
  }
  function bounds(px,py){const r=limits();return {x:Math.round(Math.max(r.left,Math.min(r.right,px))),y:Math.round(Math.max(r.top,Math.min(r.bottom,py)))};}
  function place(px,py){const point=bounds(px,py);x=point.x;y=point.y;widget.style.transform=`translate(${x}px,${y}px)`;}
  function setPose(next){
    if(!sprites[next])next='stand';
    if(model){showOriginal(model.poseBehavior(next,behaviorGroup),next);return;}
    const [file,w,h,cx,cy]=fallbackSprite(next),url='/assets/companion/'+file;
    if(pose!==next||image.getAttribute('src')!==url){pose=next;image.src=url;}
    widget.dataset.pose=next;image.width=w*size;image.height=h*size;
    image.style.width=(w*size)+'px';image.style.height=(h*size)+'px';
    image.style.left=(Number.isFinite(cx)?(54-cx)*size:(108-w)*size/2)+'px';
    image.style.top=Number.isFinite(cy)?((57-cy)*size)+'px':'';image.style.bottom=Number.isFinite(cy)?'auto':'0px';
    displaySprite=Number.isFinite(cx)?{width:w,height:h,center:[cx,cy]}:null;
  }
  function showOriginal(behavior,semantic='stand'){
    if(!behavior)return;
    currentBehavior=behavior;pose=semantic;widget.dataset.pose=semantic;widget.dataset.behavior=behavior.name;
    paintOriginal();
  }
  function paintOriginal(){
    const sprite=model?.sprite(currentBehavior,widget.dataset.facing||'right');if(!sprite)return;
    const fitted=CompanionMotion.fitScale(sceneSprites(),innerWidth,innerHeight,preferredSize);
    if(fitted!==size){
      const dx=54*(size-fitted),dy=57*(size-fitted);x+=dx;y+=dy;
      if(drag){drag.dx-=dx;drag.dy-=dy;}size=fitted;
    }
    widget.dataset.size=String(size);widget.dataset.preferredSize=String(preferredSize);
    displaySprite=sprite;widget.dataset.original='true';
    if(image.getAttribute('src')!==sprite.url)image.src=sprite.url;
    image.width=sprite.width*size;image.height=sprite.height*size;
    image.style.width=(sprite.width*size)+'px';image.style.height=(sprite.height*size)+'px';
    image.style.left=Math.round((54-sprite.center[0])*size)+'px';image.style.top=Math.round((57-sprite.center[1])*size)+'px';image.style.bottom='auto';
    const partner=model.scenePartner(currentBehavior,widget.dataset.facing);
    partnerImage.hidden=!partner;
    if(partner){
      if(partnerImage.getAttribute('src')!==partner.url)partnerImage.src=partner.url;
      partnerImage.width=partner.width*size;partnerImage.height=partner.height*size;
      partnerImage.style.left=Math.round((54-partner.center[0])*size)+'px';
      partnerImage.style.top=Math.round((57-partner.center[1])*size)+'px';
    }
    const effect=model.variant.effects.find(e=>e.behavior.toLowerCase()===currentBehavior.name.toLowerCase());
    const asset=effect&&model.asset(effect[widget.dataset.facing==='left'?'left':'right']);
    effectImage.hidden=!asset;
    if(asset){effectImage.src=asset.url;effectImage.width=asset.width*size;effectImage.height=asset.height*size;effectImage.style.left=Math.round(54*size-asset.width*size/2)+'px';effectImage.style.top=Math.round(57*size-asset.height*size/2)+'px';}
    place(x,y);
  }
  function face(right){widget.classList.toggle('facing-left',!right);widget.dataset.facing=right?'right':'left';if(model&&currentBehavior)paintOriginal();}
  function reflect(){widget.dataset.mode=mode;widget.dataset.navigation=String(navigation);navToggle.setAttribute('aria-checked',String(navigation));}
  function savedVariantFor(character,id){const candidates=model.variantsForCharacter(character);return candidates.some(([key])=>key===id)?id:candidates[0]?.[0]||'adult';}
  function rememberCharacter(){characterSelections[characterId]={variantId,behaviorGroup};}
  function save(){if(!key)return;rememberCharacter();try{localStorage.setItem(key,JSON.stringify({active,mode,navigation,x,y,size:preferredSize,renderedSize:size,characterId,siteTheme:siteTheme(),characters:characterSelections,variantId,behaviorGroup,speechEnabled,soundEnabled,voiceVolume}));}catch{}}
  function reflectCharacter(){
    widget.dataset.character=characterId;widget.setAttribute('aria-label','Пиксельная '+characterName());
    handle.setAttribute('aria-label','Питомец '+characterName()+': перетащить или погладить');
    galleryTitle.textContent='Образы '+characterName();
    characterSelect.value=characterId;
    speakButton.disabled=!model?.recordedSpeeches().length;
  }
  function announce(text){status.textContent=text;}
  function visible(){return active&&!panel.hidden&&!document.hidden&&(!balloonPage||balloonPage.hidden);}
  function editing(){
    if(document.querySelector('dialog[open]')||document.querySelector('#login-transition:not([hidden])'))return true;
    if(document.activeElement?.matches('input,textarea,select,[contenteditable="true"]'))return true;
    return false;
  }
  function navigationBlocked(manual=false){
    if(editing())return true;
    // Let her roam around notes, but only leave this writing space on an explicit request.
    if(!manual&&document.querySelector('#notebook:not([hidden])'))return true;
    return [...panel.querySelectorAll('textarea,input:not([type="search"]):not([type="checkbox"]):not([type="radio"])')]
      .some(input=>!input.closest('#notebook')&&input.getClientRects().length&&input.value.trim()&&input.value!==input.defaultValue);
  }
  function paused(){return !visible()||drag||hovered||widget.contains(document.activeElement)||!menu.hidden||editing();}
  function clearTarget(){
    document.querySelectorAll('.companion-inspecting').forEach(node=>node.classList.remove('companion-inspecting'));
    delete widget.dataset.targetPage;delete widget.dataset.motion;widget.dataset.moving='false';
  }
  function stop(settle=true){
    epoch++;cancelAnimationFrame(frame);frame=0;clearTimeout(roamTimer);roamTimer=0;clearTimeout(rehomeTimer);delete widget.dataset.reaction;
    clearTimeout(actionTimer);actionTimer=0;exploreRequested=false;clearTimeout(reactionTimer);widget.classList.remove('reacting');followTarget=null;clearTarget();
    originalUntil=0;
    if(settle&&['walk','fly','poke'].includes(pose))setPose(restPose);
  }
  function obstacleRects(){
    return [...panel.querySelectorAll('input,textarea,select,button,a,summary,h1,h2,h3,label,.stats strong,.chat-line,.reader-paper p')]
      .filter(node=>node.getClientRects().length).slice(0,600).map(node=>node.getBoundingClientRect());
  }
  function free(point,obstacles=obstacleRects()){
    const {w,h}=dimensions();return point.x>=4&&point.y>=4&&point.x+w<=innerWidth-4&&point.y+h<=innerHeight-4&&!obstacles.some(r=>point.x<r.right+5&&point.x+w>r.left-5&&point.y<r.bottom+5&&point.y+h>r.top-5);
  }
  function surfaces(obstacles=obstacleRects()){
    const {w,h}=dimensions(),result=[];
    for(const element of panel.querySelectorAll('.hero,.stats article,.control-card,.info-card,.table-wrap,.notebook,.reader-paper,.chat-console,.command-tile')){
      if(!element.getClientRects().length)continue;
      const r=element.getBoundingClientRect();if(r.width<w+24)continue;
      const shelf={left:Math.ceil(r.left+8),right:Math.floor(r.right-w-8),y:Math.round(r.top-h+3)};
      if(shelf.y<4||shelf.y+h>innerHeight-4)continue;
      for(const px of [shelf.left,shelf.right,Math.round((shelf.left+shelf.right)/2)]){
        const point={x:px,y:shelf.y,shelf};if(free(point,obstacles))result.push(point);
      }
    }
    const ground={left:12,right:innerWidth-w-12,y:innerHeight-h-8};
    for(const px of [ground.left,Math.round((ground.left+ground.right)/2),ground.right]){
      const point={x:px,y:ground.y,shelf:ground};if(free(point,obstacles))result.push(point);
    }
    return result;
  }
  function destination(nearest=false){
    const available=surfaces().filter(point=>Math.hypot(point.x-x,point.y-y)>24);
    if(!available.length)return null;
    return nearest?available.sort((a,b)=>Math.hypot(a.x-x,a.y-y)-Math.hypot(b.x-x,b.y-y))[0]:available[Math.floor(Math.random()*available.length)];
  }
  function clearViewportPoint(nextPose){
    const sprite=model?.sprite(model.poseBehavior(nextPose,behaviorGroup),widget.dataset.facing||'right');
    const [,sw,sh]=sprite?['',sprite.width,sprite.height]:fallbackSprite(nextPose),obstacles=obstacleRects(),{w,h}=dimensions();
    const points=[],stepX=Math.max(20,Math.ceil(innerWidth/20)),stepY=Math.max(20,Math.ceil(innerHeight/20));
    for(let py=4;py<=innerHeight-h-4;py+=stepY)for(let px=4;px<=innerWidth-w-4;px+=stepX){
      const left=px+(sprite?54-sprite.center[0]:(108-sw)/2)*size,top=py+(sprite?57-sprite.center[1]:114-sh)*size;
      if(!obstacles.some(r=>left<r.right+4&&left+sw*size>r.left-4&&top<r.bottom+4&&top+sh*size>r.top-4))points.push({x:px,y:py});
    }
    return points.sort((a,b)=>Math.hypot(a.x-x,a.y-y)-Math.hypot(b.x-x,b.y-y))[0];
  }
  function queueRehome(){
    clearTimeout(rehomeTimer);const ticket=epoch,humanStamp=lastHuman;
    // Navigation transitions need a moment to expose the new page's actual geometry.
    rehomeTimer=setTimeout(()=>{
      if(ticket!==epoch||humanStamp!==lastHuman||!visible()||drag||editing()||!menu.hidden||free({x,y}))return;
      const point=surfaces().sort((a,b)=>Math.hypot(a.x-x,a.y-y)-Math.hypot(b.x-x,b.y-y))[0];
      if(point){travel(point,{manual:true,onArrival(){rest(restPose);}});return;}
      // Dense pages may have a clear space for the sprite but not its invisible drag rig.
      for(const next of ['sit','sleep']){const fallback=clearViewportPoint(next);if(fallback){travel(fallback,{manual:true,onArrival(){rest(next);}});break;}}
    },850);
  }
  function walkingTargets(from,points,obstacles){
    return points.filter(point=>{
      if(Math.abs(point.y-from.y)>5||Math.abs(point.x-from.x)<=40)return false;
      for(let px=Math.min(from.x,point.x);px<=Math.max(from.x,point.x);px+=12){
        if(!free({x:px,y:point.y},obstacles))return false;
      }
      return true;
    });
  }
  function walkingDestination(){
    const obstacles=obstacleRects(),points=walkingTargets({x,y},surfaces(obstacles),obstacles);
    return points[Math.floor(Math.random()*points.length)]??null;
  }
  function startingPosition(){
    // The margins beside a centred panel may fit the sprite but leave no room to walk.
    const obstacles=obstacleRects(),points=surfaces(obstacles);
    points.sort((a,b)=>Math.hypot(a.x-x,a.y-y)-Math.hypot(b.x-x,b.y-y));
    return points.find(point=>walkingTargets(point,points,obstacles).length)??points[0];
  }
  function schedule(delay=6500){
    clearTimeout(roamTimer);roamTimer=0;
    if(!visible()||mode!=='auto'||reduced.matches||frame||actionTimer||widget.dataset.moving==='true'||widget.dataset.targetPage||exploreRequested)return;
    roamTimer=setTimeout(think,delay);
  }
  function rest(next,delay){restPose=next;setPose(next);save();schedule(delay??(6500+Math.random()*6000));}
  function travel(point,{onArrival=null,target=null,manual=false,walking=false}={}){
    stop(false);const ticket=epoch,from={x,y},distance=Math.hypot(point.x-x,point.y-y);
    const motion=walking?'walk':'fly';face(point.x>=x);setPose(motion);widget.dataset.moving='true';
    widget.dataset.motion='travel';
    if(target)widget.dataset.targetPage=target.dataset.page;
    const duration=Math.max(700,Math.min(16000,distance/(walking?55:115)*1000)),start=performance.now();
    function finish(){
      frame=0;place(point.x,point.y);widget.dataset.moving='false';delete widget.dataset.motion;save();
      if(onArrival)onArrival(ticket);else rest(Math.random()<.6?'sit':'stand');
    }
    function step(now){
      if(ticket!==epoch)return;
      if(!visible()||drag||(!manual&&paused())||target&&navigationBlocked(manual)){stop();save();schedule(1800);return;}
      if(target&&(!target.isConnected||!target.getClientRects().length)){stop();schedule();return;}
      const progress=Math.min(1,(now-start)/duration),ease=progress*progress*(3-2*progress);
      place(from.x+(point.x-from.x)*ease,from.y+(point.y-from.y)*ease-(walking?0:Math.sin(Math.PI*progress)*18));
      if(progress<1)frame=requestAnimationFrame(step);else finish();
    }
    if(reduced.matches||distance<2)finish();else frame=requestAnimationFrame(step);
  }
  function validTab(link){return link.isConnected&&safePages.has(link.dataset.page)&&link.getAttribute('href')==='#'+link.dataset.page&&!link.classList.contains('active')&&link.getClientRects().length;}
  function availableTabs(){
    return [...panel.querySelectorAll('nav a[data-page]')].filter(validTab);
  }
  function explore(manual=false){
    if(!visible()||navigationBlocked(manual)||!manual&&(paused()||!navigation||reduced.matches||performance.now()-lastHuman<30000||performance.now()-lastNavigation<45000))return false;
    const tabs=availableTabs();if(!tabs.length)return false;
    const link=tabs[Math.floor(Math.random()*tabs.length)],r=link.getBoundingClientRect(),{w,h}=dimensions();
    const point=bounds(r.right-8*size,r.top+r.height/2-h*.59);
    if(point.x<r.right-8*size&&r.left-w+8*size>=4)point.x=Math.round(r.left-w+8*size);
    lastNavigation=performance.now();
    announce(characterName()+' идёт посмотреть вкладку «'+link.textContent.trim()+'»');
    travel(point,{target:link,manual,onArrival(ticket){
      if(ticket!==epoch||navigationBlocked(manual)||!validTab(link)){stop();schedule();return;}
      face(point.x<r.left);setPose('poke');link.classList.add('companion-inspecting');
      // Let the original raised-hoof animation finish one whole cycle first.
      actionTimer=setTimeout(()=>{
        if(ticket!==epoch||!visible()||navigationBlocked(manual)||!validTab(link)){stop();schedule();return;}
        link.classList.remove('companion-inspecting');delete widget.dataset.targetPage;
        announce(characterName()+' открыла вкладку «'+link.textContent.trim()+'»');
        link.click();rest('sit',9000);
      },720);
    }});
    return true;
  }
  function hideSpeech(){speechRun++;clearTimeout(speechTimer);voicePending=false;voicePlayer.cancel();speechBubble.hidden=true;lastLine=null;delete widget.dataset.audioStatus;}
  function finishSpeech(ticket){
    if(ticket!==speechRun||voicePending)return;
    const remaining=textUntil-performance.now();
    if(remaining>0){clearTimeout(speechTimer);speechTimer=setTimeout(()=>finishSpeech(ticket),remaining);return;}
    speechBubble.hidden=true;speechCooldown=performance.now()+10000;
  }
  function say(line,explicit=false,listen=false){
    if(!model?.speechAudio(line)||!speechEnabled&&!listen||!visible()||!explicit&&(voicePending||performance.now()<speechCooldown))return;
    hideSpeech();const ticket=speechRun;lastLine=line;
    speechText.textContent=(model.variant.ponyName||model.variant.name)+': “'+line.text+'”';speechNote.hidden=true;retryVoice.hidden=true;speechBubble.hidden=false;
    speechBubble.dataset.speech=line.name;widget.classList.toggle('dialogue-below',y<100);
    const duration=500+speechText.textContent.length/15*1000;textUntil=performance.now()+duration;
    speechBubble.style.marginLeft='0px';
    const bubbleRect=speechBubble.getBoundingClientRect();
    speechBubble.style.marginLeft=(bubbleRect.left<8?8-bubbleRect.left:bubbleRect.right>innerWidth-8?innerWidth-8-bubbleRect.right:0)+'px';
    speechCooldown=textUntil+10000;speechTimer=setTimeout(()=>finishSpeech(ticket),duration);
    if(soundEnabled||listen){
      const audio=model.speechAudio(line);voicePending=true;
      voicePlayer.setVolume(voiceVolume);
      voicePlayer.play({url:audio.url}).then(result=>{
        if(ticket!==speechRun)return;voicePending=false;speechCooldown=performance.now()+10000;
        if(result.status==='blocked'||result.status==='unavailable')textUntil=Math.max(textUntil,performance.now()+4000);
        else textUntil=Math.max(textUntil,performance.now()+300);
        finishSpeech(ticket);
      });
    }
  }
  retryVoice.onclick=()=>{if(!lastLine)return;const line=lastLine;voicePlayer.unlock();say(line,true,true);};
  function semanticPose(b){
    const name=b.name.toLowerCase(),movement=b.movement.toLowerCase();
    if(movement==='sleep')return 'sleep';if(movement==='dragged')return 'drag';
    if(name.includes('sit')||movement==='mouseover')return 'sit';
    return b.speed>0?(name.includes('fly')||name.includes('breezie')?'fly':'walk'):'stand';
  }
  function runOriginal(behavior,{duration=null,flee=false,preview=false}={}){
    if(!model||!behavior)return;
    stop(false);const ticket=epoch;
    if(behavior.group)behaviorGroup=behavior.group;
    widget.dataset.group=String(behaviorGroup);showOriginal(behavior,semanticPose(behavior));
    if(behavior.startSpeech)say(model.speech(behavior.startSpeech),true);
    const lifespan=duration??model.durationMs(behavior),start=performance.now();originalUntil=start+lifespan;
    function done(){
      if(ticket!==epoch)return;
      frame=0;actionTimer=0;widget.dataset.moving='false';
      if(behavior.endSpeech)say(model.speech(behavior.endSpeech),true);
      else if(Math.random()<.01)say(model.randomSpeech(behaviorGroup));
      const linked=model.getBehavior(behavior.linkedBehavior);
      if(linked&&model.reachable(linked)){runOriginal(linked,{preview});return;}
      restPose='stand';if(preview&&mode!=='auto')setPose('stand');save();schedule(100);
    }
    const speed=model.speedPixelsPerSecond(behavior)*size,movement=behavior.movement.toLowerCase();
    if(!speed||reduced.matches||behavior.followTarget&&!model.reachable(behavior)){
      actionTimer=setTimeout(done,lifespan);return;
    }
    let dx=Math.random()<.5?-1:1,dy=Math.random()<.5?-1:1,last=start;
    if(movement==='horizontal_only')dy=0;
    else if(movement==='vertical_only')dx=0;
    else if(movement==='diagonal_horizontal')dy*=.5;
    else if(movement==='diagonal_vertical')dx*=.5;
    if(flee&&pointerPosition){dx=Math.sign(x+54*size-pointerPosition.x)||1;dy=Math.sign(y+57*size-pointerPosition.y)||-1;}
    const length=Math.hypot(dx,dy)||1;dx=dx/length*speed;dy=dy/length*speed;
    let motion={x,y,vx:dx,vy:dy};widget.dataset.moving='true';
    function step(now){
      if(ticket!==epoch)return;
      if(!visible()||drag||hovered||editing()||!menu.hidden){stop();schedule(1500);return;}
      const dt=Math.min(50,Math.max(0,now-last))/1000;last=now;
      motion=CompanionMotion.advance(motion,dt,limits(),pointerPosition,size);
      if(motion.vx)face(motion.vx>0);place(motion.x,motion.y);
      if(now-start>=lifespan)done();else frame=requestAnimationFrame(step);
    }
    frame=requestAnimationFrame(step);
  }
  function startle(){
    if(!model||mode!=='auto'||!visible()||editing()||drag||!menu.hidden||reduced.matches||performance.now()-lastScare<10000)return;
    lastScare=performance.now();stop();setPose('pet');widget.dataset.reaction='startled';
    say(model.speech('Soundboard #17')||model.randomSpeech(behaviorGroup),true);
    reactionTimer=setTimeout(()=>{delete widget.dataset.reaction;hovered=false;runOriginal(model.poseBehavior('flee',behaviorGroup),{duration:1400,flee:true});},850);
  }
  function think(){
    if(!visible()||mode!=='auto'||reduced.matches||frame||actionTimer||widget.dataset.moving==='true'||widget.dataset.targetPage||exploreRequested)return;
    if(paused()||performance.now()-lastHuman<1500){schedule(1800);return;}
    if(explore())return;
    if(model){runOriginal(model.chooseBehavior(behaviorGroup));return;}
    const roll=Math.random();
    if(roll<.28){rest(roll<.08?'sleep':'sit');return;}
    if(roll<.44){rest('stand');return;}
    const walk=walkingDestination();
    if(walk&&roll<.8){travel(walk,{walking:true});return;}
    const point=destination();if(point)travel(point);else rest('sit');
  }
  function setMenu(open,focus=false){
    menu.hidden=!open;toggle.setAttribute('aria-expanded',String(open));
    if(open){
      stop();menu.style.maxHeight=Math.max(40,innerHeight-16)+'px';
      const {w,h}=dimensions(),width=menu.offsetWidth,height=menu.offsetHeight;
      menu.style.left=(Math.max(8,Math.min(innerWidth-width-8,x+w-width))-x)+'px';
      const desired=y+h+height+14<=innerHeight?y+h+6:y-height-6;
      menu.style.top=(Math.max(8,Math.min(innerHeight-height-8,desired))-y)+'px';menu.style.bottom='auto';
      widget.classList.remove('menu-above');
      if(focus)menu.querySelector('button')?.focus();
    }else schedule(1200);
  }
  const gallery=document.createElement('dialog');gallery.id='companion-gallery';gallery.className='companion-gallery';
  const galleryTitle=document.createElement('h2');galleryTitle.textContent='Образы '+characterName();
  const characterLabel=document.createElement('label');characterLabel.textContent='Питомец';
  const characterSelect=document.createElement('select');characterSelect.id='companion-character';
  for(const [id,{label}] of Object.entries(characters)){const option=document.createElement('option');option.value=id;option.textContent=label;characterSelect.append(option);}
  characterLabel.append(characterSelect);
  const galleryDescription=document.createElement('p');galleryDescription.textContent='Оригинальные модели, анимации и реплики Desktop Ponies.';
  const variants=document.createElement('div');variants.className='companion-variants';
  const groupLabel=document.createElement('label');groupLabel.textContent='Костюм';
  const groupSelect=document.createElement('select');groupSelect.id='companion-group';groupLabel.append(groupSelect);
  const behaviorLabel=document.createElement('label');behaviorLabel.textContent='Анимация';
  const behaviorSelect=document.createElement('select');behaviorSelect.id='companion-behavior';behaviorLabel.append(behaviorSelect);
  const previewImage=document.createElement('img');previewImage.alt='Предпросмотр оригинальной анимации';previewImage.className='companion-preview';
  const previewBox=document.createElement('div');previewBox.className='companion-preview-box';
  const previewPartner=document.createElement('img');
  previewPartner.alt='Сунбурст';previewPartner.hidden=true;previewPartner.className='companion-preview-partner';
  previewBox.append(previewImage,previewPartner);
  const partnerNote=document.createElement('p');partnerNote.className='muted';
  const phraseLabel=document.createElement('label');phraseLabel.textContent='Реплика';
  const phraseSelect=document.createElement('select');phraseSelect.id='companion-phrase';phraseLabel.append(phraseSelect);
  const phraseHelp=document.createElement('p');phraseHelp.className='muted';phraseHelp.id='companion-phrase-help';
  const listenButton=document.createElement('button');listenButton.type='button';listenButton.className='secondary';listenButton.textContent='Прослушать реплику';
  const volumeLabel=document.createElement('label');volumeLabel.textContent='Громкость озвучки';
  const volumeControl=document.createElement('input');volumeControl.id='companion-volume';volumeControl.type='range';volumeControl.min='0';volumeControl.max='100';volumeControl.step='1';volumeControl.setAttribute('aria-label','Громкость озвучки');
  const volumeOutput=document.createElement('output');volumeLabel.append(volumeControl,volumeOutput);
  const galleryActions=document.createElement('div');galleryActions.className='companion-gallery-actions';
  const previewButton=document.createElement('button');previewButton.type='button';previewButton.className='secondary';previewButton.textContent='Показать анимацию';
  const galleryClose=document.createElement('button');galleryClose.type='button';galleryClose.className='primary';galleryClose.textContent='Готово';
  galleryActions.append(previewButton,galleryClose);gallery.append(galleryTitle,galleryDescription,characterLabel,variants,groupLabel,behaviorLabel,previewBox,partnerNote,phraseLabel,phraseHelp,volumeLabel,listenButton,galleryActions);document.body.append(gallery);
  function previewSelection(){
    const b=model?.getBehavior(behaviorSelect.value),sprite=model?.sprite(b,'right');
    if(sprite){previewImage.src=sprite.url;previewImage.width=sprite.width;previewImage.height=sprite.height;}
    const partner=model?.scenePartner(b);
    previewPartner.hidden=!partner;
    if(partner){previewPartner.src=partner.url;previewPartner.width=partner.width;previewPartner.height=partner.height;}
    partnerNote.textContent=partner?'Старлайт и Сунбурст.':b?.followTarget?'В оригинале эта сцена выполняется вместе с '+b.followTarget+'. Здесь можно посмотреть её анимацию.':'';
  }
  function fillBehaviors(){
    behaviorSelect.replaceChildren();
    for(const b of model.allBehaviors()){
      const option=document.createElement('option');option.value=b.name;option.textContent=b.name;behaviorSelect.append(option);
    }
    behaviorSelect.value=model.poseBehavior('stand',behaviorGroup).name;previewSelection();
  }
  function fillGallery(){
    if(!model)return;reflectCharacter();variants.replaceChildren();
    for(const [id,v] of model.variantsForCharacter(characterId)){
      const button=document.createElement('button');button.type='button';button.dataset.variant=id;button.setAttribute('aria-pressed',String(id===variantId));
      const temporary=new DesktopPonyModel(model.catalogue,id),sprite=temporary.sprite(temporary.poseBehavior('stand'),'right');
      if(!sprite)continue;
      const thumbnail=document.createElement('img');thumbnail.alt='';thumbnail.src=sprite.url;thumbnail.width=sprite.width;thumbnail.height=sprite.height;
      const label=document.createElement('span');label.textContent=v.label;button.append(thumbnail,label);
      button.onclick=()=>{switchVariant(id);fillGallery();};variants.append(button);
    }
    groupSelect.replaceChildren();
    for(const group of model.variant.groups.length?model.variant.groups:[{id:0,name:'Обычный'}]){
      const option=document.createElement('option');option.value=String(group.id);option.textContent=group.name==='Gala_Dress'?'Платье для Гала':group.name==='Normal'?'Обычный':group.name;groupSelect.append(option);
    }
    groupSelect.value=String(behaviorGroup);groupLabel.hidden=groupSelect.options.length<2;fillBehaviors();
    phraseSelect.replaceChildren();for(const line of model.recordedSpeeches()){const option=document.createElement('option');option.value=line.name;option.textContent=line.text;phraseSelect.append(option);}
    volumeControl.value=String(Math.round(voiceVolume*100));volumeOutput.textContent=volumeControl.value+'%';describePhrase();
    phraseLabel.hidden=listenButton.hidden=phraseSelect.options.length===0;
  }
  function describePhrase(){
    phraseHelp.textContent=phraseSelect.options.length?'Оригинальная запись Desktop Ponies.':'В этом образе нет оригинальных аудиореплик.';
  }
  phraseSelect.onchange=describePhrase;
  volumeControl.oninput=()=>{voiceVolume=Number(volumeControl.value)/100;volumeOutput.textContent=volumeControl.value+'%';voicePlayer.setVolume(voiceVolume);save();};
  listenButton.onclick=()=>{const line=model.speech(phraseSelect.value);voicePlayer.unlock();gallery.close();say(line,true,true);};
  function switchVariant(id){
    stop();hideSpeech();speechCooldown=0;hoverResume=null;model.setVariant(id);variantId=model.variantId;characterId=model.characterId;behaviorGroup=model.defaultGroup;reflectCharacter();
    widget.dataset.variant=variantId;widget.dataset.group=String(behaviorGroup);restPose='stand';setPose('stand');save();
  }
  function switchCharacter(id){
    if(!Object.hasOwn(characters,id)||id===characterId)return;
    rememberCharacter();characterId=id;
    const selection=characterSelections[id]||{};
    variantId=selection.variantId||characters[id].variant;
    behaviorGroup=Number.isInteger(selection.behaviorGroup)?selection.behaviorGroup:1;
    stop(false);hideSpeech();speechCooldown=0;hoverResume=null;restPose='stand';
    if(model){
      variantId=savedVariantFor(id,variantId);
      model.setVariant(variantId);characterId=model.characterId;
      if(!model.variant.groups.some(group=>group.id===behaviorGroup)&&behaviorGroup!==0)behaviorGroup=model.defaultGroup;
      widget.dataset.variant=variantId;widget.dataset.group=String(behaviorGroup);
    }
    reflectCharacter();setPose('stand');save();schedule(1200);
    if(gallery.open)fillGallery();
  }
  characterSelect.onchange=()=>switchCharacter(characterSelect.value);
  window.addEventListener('site-theme-change',event=>switchCharacter(event.detail?.theme||siteTheme()));
  groupSelect.onchange=()=>{stop();hideSpeech();speechCooldown=0;behaviorGroup=Number(groupSelect.value);widget.dataset.group=String(behaviorGroup);setPose('stand');fillBehaviors();save();};
  behaviorSelect.onchange=previewSelection;
  galleryClose.onclick=()=>{gallery.close();schedule(100);save();};
  gallery.addEventListener('close',()=>schedule(1200));
  previewButton.onclick=()=>{const b=model.getBehavior(behaviorSelect.value);gallery.close();mode='stay';reflect();runOriginal(b,{preview:true});save();};
  function action(label,fn){
    const button=document.createElement('button');button.type='button';button.textContent=label;
    button.onclick=()=>{hoverResume=null;setMenu(false);if(widget.contains(document.activeElement))document.activeElement.blur();fn();};menu.append(button);return button;
  }
  action('Гулять самостоятельно',()=>{stop();mode='auto';reflect();rest('stand',600);save();announce(characterName()+' сама гуляет, летает и отдыхает');});
  const galleryButton=action('Образы и анимации',()=>{if(!model)return;fillGallery();gallery.showModal();});galleryButton.disabled=true;
  const speakButton=action('Сказать фразу',()=>{if(model)say(model.randomSpeech(behaviorGroup),true);});
  const speechToggle=action('Показывать реплики',()=>{speechEnabled=!speechEnabled;speechToggle.setAttribute('aria-checked',String(speechEnabled));if(!speechEnabled)hideSpeech();save();});
  speechToggle.setAttribute('role','checkbox');speechToggle.setAttribute('aria-label','Показывать реплики');speechToggle.setAttribute('aria-checked','true');
  const soundToggle=action('Озвучивать реплики',()=>{soundEnabled=!soundEnabled;soundToggle.setAttribute('aria-checked',String(soundEnabled));if(soundEnabled)voicePlayer.unlock();else voicePlayer.cancel();save();});
  soundToggle.setAttribute('role','checkbox');soundToggle.setAttribute('aria-label','Озвучивать реплики');soundToggle.setAttribute('aria-checked','false');
  action('Сесть на панель',()=>{stop();mode='stay';reflect();const point=destination(true);if(point)travel(point,{manual:true,onArrival(){rest('sit');announce(characterName()+' устроилась на панели');}});else rest('sit');save();});
  action('Прогуляться',()=>{
    stop();mode='stay';reflect();save();
    const walk=walkingDestination();
    if(walk){travel(walk,{manual:true,walking:true});return;}
    const shelf=destination(true);
    if(!shelf){rest('stand');return;}
    travel(shelf,{manual:true,onArrival(){const next=walkingDestination();if(next)travel(next,{manual:true,walking:true});else rest('stand');}});
  });
  action('Исследовать вкладку',()=>{
    stop();if(navigationBlocked(true)){rest('stand');announce(characterName()+' подождёт, пока ты закончишь ввод');return;}
    // Closing the menu must not count as an interruption of this explicit request.
    exploreRequested=true;
    actionTimer=setTimeout(()=>{exploreRequested=false;if(!explore(true)){announce('Сейчас нет свободной вкладки для прогулки');schedule();}},200);
  });
  const navToggle=action('Открывать вкладки самостоятельно',()=>{navigation=!navigation;reflect();save();announce(navigation?'Самостоятельное открытие вкладок включено':characterName()+' не будет открывать вкладки');});
  navToggle.setAttribute('role','checkbox');
  navToggle.setAttribute('aria-label','Открывать вкладки самостоятельно');
  action('Следовать за курсором',()=>{stop();mode='follow';reflect();setPose('stand');save();announce(characterName()+' следует за курсором');});
  action('Остаться здесь',()=>{stop();mode='stay';reflect();rest('sit');save();announce(characterName()+' отдыхает на месте');});
  action('Изменить размер',()=>{stop();preferredSize=preferredSize===1?2:1;if(!model)size=preferredSize;widget.dataset.size=String(size);setPose(pose);place(x,y);save();schedule();announce(preferredSize===2&&size===1?'Для этой позы пока используется 1×, чтобы она помещалась в окне':size===2?characterName()+' стала крупнее':characterName()+' стала меньше');});
  action('Спрятать',()=>{stop();active=false;widget.hidden=true;save();});
  function react(){
    clearTimeout(reactionTimer);stop();setPose('pet');widget.classList.add('reacting');announce(characterName()+' рада поглаживанию');
    widget.classList.toggle('dialogue-below',y<110);window.FluttershyAffection?.stroke(handle);
    reactionTimer=setTimeout(()=>{widget.classList.remove('reacting');setPose(restPose);schedule();},1500);
  }
  function load(){
    const channel=typeof state!=='undefined'?state?.channel:'';if(!channel)return;
    const next='fluttershy-companion:v1:'+channel;
    if(next!==key){
      stop();key=next;let value={};try{value=JSON.parse(localStorage.getItem(key)||'{}')||{};}catch{}
      active=value.active===true;mode=['auto','stay','follow'].includes(value.mode)?value.mode:'auto';navigation=value.navigation!==false;
      preferredSize=value.size===2?2:1;size=[1,2].includes(value.renderedSize)?value.renderedSize:preferredSize;speechCooldown=0;
      characterSelections={};
      for(const id of Object.keys(characters)){
        const selection=value.characters?.[id];
        if(selection&&typeof selection.variantId==='string'&&Number.isInteger(selection.behaviorGroup))characterSelections[id]={variantId:selection.variantId,behaviorGroup:selection.behaviorGroup};
      }
      if(!characterSelections.fluttershy&&['adult','filly','flutterbat'].includes(value.variantId))characterSelections.fluttershy={variantId:value.variantId,behaviorGroup:Number.isInteger(value.behaviorGroup)?value.behaviorGroup:(value.variantId==='flutterbat'?3:value.variantId==='filly'?0:1)};
      characterId=(value.siteTheme===siteTheme()&&Object.hasOwn(characters,value.characterId))?value.characterId:siteTheme();
      const selection=characterSelections[characterId]||{};
      variantId=selection.variantId||characters[characterId].variant;behaviorGroup=selection.behaviorGroup??1;
      speechEnabled=value.speechEnabled!==false;soundEnabled=value.soundEnabled===true;
      voiceVolume=typeof value.voiceVolume==='number'&&Number.isFinite(value.voiceVolume)?Math.max(0,Math.min(1,value.voiceVolume)):1;
      voicePlayer.setVolume(voiceVolume);
      speechToggle.setAttribute('aria-checked',String(speechEnabled));soundToggle.setAttribute('aria-checked',String(soundEnabled));
      if(model){
        const candidates=model.variantsForCharacter(characterId);
        if(!candidates.some(([id])=>id===variantId))variantId=candidates[0]?.[0]||'adult';
        model.setVariant(variantId);characterId=model.characterId;
        if(!model.variant.groups.some(group=>group.id===behaviorGroup)&&behaviorGroup!==0)behaviorGroup=model.defaultGroup;
      }
      widget.dataset.variant=variantId;widget.dataset.group=String(behaviorGroup);reflectCharacter();
      x=Number.isFinite(value.x)?value.x:innerWidth-140;y=Number.isFinite(value.y)?value.y:innerHeight-160;
      widget.dataset.size=String(size);setPose('stand');reflect();place(x,y);
    }
    widget.hidden=!visible();if(visible())schedule();else stop();
  }
  function activate(){
    load();stop();active=true;widget.hidden=false;restPose=Math.random()<.5?'stand':'sit';setPose(restPose);place(x,y);
    const point=startingPosition();if(point)place(point.x,point.y);
    reflect();save();announce(characterName()+' появилась. Перетащи её или открой действия через ⋯.');
    if(typeof toast==='function')toast(characterName()+' теперь с тобой ♡');schedule(6500);
  }
  trigger.addEventListener('click',()=>{const now=performance.now();clicks=now-lastClick<1600?clicks+1:1;lastClick=now;if(clicks===3){clicks=0;activate();}});
  handle.addEventListener('pointerdown',event=>{
    if(event.button!==0)return;
    event.preventDefault();stop();setMenu(false);clearTimeout(reactionTimer);widget.classList.remove('reacting');
    drag={id:event.pointerId,dx:event.clientX-x,dy:event.clientY-y,startX:event.clientX,startY:event.clientY,moved:false};
    handle.setPointerCapture(event.pointerId);
  });
  handle.addEventListener('pointermove',event=>{
    if(!drag||event.pointerId!==drag.id)return;
    drag.moved ||= Math.hypot(event.clientX-drag.startX,event.clientY-drag.startY)>4;
    if(drag.moved){setPose('drag');widget.classList.add('is-dragging');face(event.clientX-drag.dx>=x);place(event.clientX-drag.dx,event.clientY-drag.dy);}
  });
  function drop(event){
    if(!drag||event.pointerId!==drag.id)return;
    const moved=drag.moved;drag=null;widget.classList.remove('is-dragging');
    if(handle.hasPointerCapture(event.pointerId))handle.releasePointerCapture(event.pointerId);
    if(moved){ignoreClickUntil=performance.now()+350;restPose='stand';setPose('stand');}
    save();schedule(6000);
  }
  handle.addEventListener('pointerup',drop);handle.addEventListener('pointercancel',drop);
  handle.addEventListener('lostpointercapture',event=>{if(drag?.id===event.pointerId){drag=null;widget.classList.remove('is-dragging');setPose('stand');save();schedule();}});
  handle.addEventListener('click',()=>{if(performance.now()>=ignoreClickUntil)react();});
  let strokePoint=null,strokeDistance=0,lastStroke=-Infinity;
  handle.addEventListener('pointermove',event=>{
    if(drag||event.pointerType!=='mouse'){strokePoint=null;return;}
    if(strokePoint)strokeDistance+=Math.hypot(event.clientX-strokePoint.x,event.clientY-strokePoint.y);
    strokePoint={x:event.clientX,y:event.clientY};const now=performance.now();
    if(strokeDistance>=28&&now-lastStroke>=600){strokeDistance=0;lastStroke=now;react();}
  });
  handle.addEventListener('pointerleave',()=>{strokePoint=null;strokeDistance=0;});
  handle.addEventListener('dblclick',()=>{if(performance.now()<ignoreClickUntil)return;stop();mode=mode==='auto'?'stay':'auto';reflect();rest('stand',1200);handle.blur();save();announce(mode==='auto'?characterName()+' снова гуляет':characterName()+' осталась рядом');});
  handle.addEventListener('contextmenu',event=>{event.preventDefault();setMenu(true,true);});
  handle.addEventListener('keydown',event=>{
    const directions={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,-1],ArrowDown:[0,1]},direction=directions[event.key];
    if(!direction)return;event.preventDefault();stop();mode='stay';reflect();face(direction[0]>=0);setPose('walk');const step=event.shiftKey?24:8;place(x+direction[0]*step,y+direction[1]*step);save();
    clearTimeout(reactionTimer);reactionTimer=setTimeout(()=>setPose('stand'),350);
  });
  toggle.onclick=()=>setMenu(menu.hidden,true);
  widget.addEventListener('keydown',event=>{if(event.key==='Escape'&&!menu.hidden){setMenu(false);toggle.focus();event.stopPropagation();}});
  widget.addEventListener('pointerenter',()=>{
    // A moving pony can cross a parked cursor; that is not a user interruption.
    if(widget.dataset.moving==='true')return;
    if(pose==='sleep')return;
    if(model&&mode==='auto'&&originalUntil>performance.now())hoverResume={behavior:currentBehavior,remaining:originalUntil-performance.now(),variantId};
    hovered=true;stop();setPose('pet');if(model)say(model.randomSpeech(behaviorGroup));
  });
  widget.addEventListener('pointerleave',()=>{hovered=false;if(!drag){
    const previous=hoverResume;hoverResume=null;
    if(previous&&previous.variantId===variantId&&mode==='auto'&&!editing()&&menu.hidden&&!frame&&!exploreRequested&&!widget.dataset.targetPage){runOriginal(previous.behavior,{duration:previous.remaining});return;}
    if(pose==='pet')setPose(restPose);schedule(1200);
  }});
  widget.addEventListener('focusin',()=>stop());widget.addEventListener('focusout',()=>schedule(1500));
  function humanInput(event){
    if(widget.contains(event.target))return;
    lastHuman=performance.now();
    if(widget.dataset.targetPage||exploreRequested){stop();schedule(6000);}
    if(editing()){stop();schedule(2000);}
  }
  document.addEventListener('pointerdown',event=>{pointerPosition={x:event.clientX,y:event.clientY};humanInput(event);if(!menu.hidden&&!widget.contains(event.target))setMenu(false);});
  document.addEventListener('keydown',humanInput);document.addEventListener('input',humanInput);
  document.addEventListener('pointerleave',()=>{pointerPosition=null;});
  let previousPointerTime=performance.now();
  document.addEventListener('pointermove',event=>{
    const now=performance.now(),distance=pointerPosition?Math.hypot(event.clientX-pointerPosition.x,event.clientY-pointerPosition.y):0;
    const pointerSpeed=distance/Math.max(16,now-previousPointerTime)*1000;previousPointerTime=now;
    const pointerMoved=!pointerPosition||event.clientX!==pointerPosition.x||event.clientY!==pointerPosition.y;
    pointerPosition={x:event.clientX,y:event.clientY};
    if(pointerMoved&&!widget.contains(event.target)&&performance.now()-lastPointerRecord>400){lastPointerRecord=performance.now();humanInput(event);}
    if(pointerMoved&&pointerSpeed>900&&distance>30&&Math.hypot(event.clientX-x-54*size,event.clientY-y-57*size)<115*size)startle();
    if(mode!=='follow'||event.pointerType!=='mouse'||!visible()||paused()||reduced.matches)return;
    const point=bounds(event.clientX+30,event.clientY+20);if(!free(point))return;followTarget=point;
    if(frame)return;let last=performance.now();setPose('fly');widget.dataset.moving='true';
    function follow(now){
      if(!visible()||paused()||mode!=='follow'||!followTarget){stop();return;}
      const amount=1-Math.exp(-Math.min(50,now-last)/180);last=now;face(followTarget.x>=x);
      const dx=followTarget.x-x,dy=followTarget.y-y;
      // Whole-pixel placement must still make progress near the destination.
      const sx=Math.abs(dx*amount)<.5?Math.sign(dx):dx*amount,sy=Math.abs(dy*amount)<.5?Math.sign(dy):dy*amount;
      place(x+sx,y+sy);
      if(Math.hypot(followTarget.x-x,followTarget.y-y)>1)frame=requestAnimationFrame(follow);else{frame=0;place(followTarget.x,followTarget.y);widget.dataset.moving='false';setPose('stand');save();}
    }
    frame=requestAnimationFrame(follow);
  },{passive:true});
  function viewportChanged(){
    stop();setMenu(false);if(model)paintOriginal();place(x,y);clearTimeout(saveTimer);saveTimer=setTimeout(save,250);queueRehome();schedule();
  }
  window.addEventListener('resize',viewportChanged);
  window.addEventListener('hashchange',()=>{stop();setMenu(false);queueRehome();schedule(9000);});
  document.addEventListener('scroll',event=>{
    if(widget.contains(event.target)||gallery.contains(event.target)||gallery.open)return;
    lastHuman=performance.now();
    if(widget.dataset.motion==='travel'||widget.dataset.targetPage||exploreRequested){stop();queueRehome();}
    else if(!frame&&!actionTimer)queueRehome();
    schedule(3000);
  },{passive:true,capture:true});
  document.addEventListener('visibilitychange',()=>{stop();widget.hidden=!visible();if(visible())schedule();else hideSpeech();});
  reduced.addEventListener('change',()=>{stop();setPose(restPose);if(!reduced.matches)schedule();});
  new MutationObserver(()=>{if(panel.hidden){stop();hideSpeech();if(gallery.open)gallery.close();widget.hidden=true;setMenu(false);}else load();}).observe(panel,{attributes:true,attributeFilter:['hidden']});
  // Keep the player's targets clear without changing their saved pet preference.
  if(balloonPage){
    let gameOpen=!balloonPage.hidden;
    new MutationObserver(()=>{
      const next=!balloonPage.hidden;if(next===gameOpen)return;gameOpen=next;
      stop();setMenu(false);widget.hidden=!visible();
      if(gameOpen){hideSpeech();if(gallery.open)gallery.close();}else if(visible())schedule();
    }).observe(balloonPage,{attributes:true,attributeFilter:['hidden']});
  }
  setPose('stand');reflect();load();
  fetch('/assets/companion/desktop-ponies/catalogue.json').then(response=>{if(!response.ok)throw new Error('catalogue');return response.json();}).then(catalogue=>{
    model=new DesktopPonyModel(catalogue,variantId);variantId=savedVariantFor(characterId,variantId);model.setVariant(variantId);characterId=model.characterId;reflectCharacter();
    if(!model.variant.groups.some(group=>group.id===behaviorGroup)&&behaviorGroup!==0)behaviorGroup=model.defaultGroup;
    widget.dataset.catalogue='ready';widget.dataset.variant=variantId;widget.dataset.group=String(behaviorGroup);
    galleryButton.disabled=false;setPose(pose||'stand');if(visible())schedule();
  }).catch(()=>{widget.dataset.catalogue='unavailable';galleryButton.disabled=true;});
})();
