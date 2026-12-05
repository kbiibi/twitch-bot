"use strict";
// Count time spent actively stroking, rather than time a page has been open.
(() => {
  const interval=120000,phrases=[
    'Спасибо, что побыл рядом… Мне с тобой спокойно. ♡',
    'Можно я ещё немного побуду здесь, с тобой?',
    'От твоей заботы даже самый тихий день становится теплее. ♡',
    'Кажется, я совсем задремала… Спасибо за поглаживания.'
  ];
  const twilightPhrases=['Спасибо, что побыл рядом… С тобой даже мысли становятся спокойнее. ✦','Кажется, пора сделать перерыв от книг. Можно я побуду с тобой?','Немного дружбы — и обычный день становится волшебным. ✦','Спасибо за заботу. Это магия, которую не найдёшь в учебнике.'];
  const linesByCharacter={fluttershy:phrases,twilight:twilightPhrases};
  let channel='',character='fluttershy',elapsed=0,last=null,index=0,bubble=null,hideTimer;
  function reset(target){
    const next=typeof state!=='undefined'?state?.channel||'':'';
    const nextCharacter=target?.closest('[data-character]')?.dataset.character||document.documentElement.dataset.siteTheme||'fluttershy';
    if(next!==channel||character!==nextCharacter){channel=next;character=nextCharacter;elapsed=0;last=null;index=0;hide();}
  }
  function hide(){
    clearTimeout(hideTimer);
    if(bubble){const old=bubble;bubble=null;old.classList.remove('is-visible');setTimeout(()=>old.remove(),350);}
  }
  function speak(target){
    hide();const current=document.createElement('span');
    current.className='pet-dialogue';current.setAttribute('role','status');
    const lines=linesByCharacter[character];
    current.textContent=lines[index++%lines.length];target.append(current);bubble=current;
    requestAnimationFrame(()=>{
      if(!current.isConnected)return;
      const rect=current.getBoundingClientRect();
      const shift=rect.left<12?12-rect.left:rect.right>innerWidth-12?innerWidth-12-rect.right:0;
      current.style.setProperty('--dialogue-shift',shift+'px');current.classList.add('is-visible');
    });
    hideTimer=setTimeout(hide,10000);
  }
  window.FluttershyAffection={
    stroke(target){
      reset(target);
      if(!Object.hasOwn(linesByCharacter,character))return;
      const now=performance.now();
      if(document.hidden||document.querySelector('#panel')?.hidden){last=null;return;}
      if(last!==null&&now-last<=2000)elapsed+=Math.min(1200,Math.max(0,now-last));
      last=now;
      if(elapsed>=interval){elapsed=0;speak(target);}
    }
  };
  window.addEventListener('site-theme-change',()=>{elapsed=0;last=null;index=0;hide();});
  document.addEventListener('visibilitychange',()=>{last=null;if(document.hidden)hide();});
  document.addEventListener('pointerdown',event=>{if(bubble&&!bubble.parentElement.contains(event.target))hide();});
  const panel=document.querySelector('#panel');
  if(panel)new MutationObserver(()=>{if(panel.hidden){last=null;hide();}}).observe(panel,{attributes:true,attributeFilter:['hidden']});
})();
