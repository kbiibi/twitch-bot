"use strict";
(() => {
  const targets='.hero,.stats article,.control-card,.info-card,.table-wrap,.book-card,.reader-paper,.practice-chat-panel,.practice-automod-panel,.rest-source-card,.rest-episodes,.rest-screen,.practice-controls,.practice-stats article,.login-card,dialog';
  const fine=matchMedia('(hover: hover) and (pointer: fine)'),reduced=matchMedia('(prefers-reduced-motion: reduce)');
  const light=document.createElement('div');light.id='cursor-magic';light.setAttribute('aria-hidden','true');document.body.append(light);
  let point=null,frame=0,active=null;
  function clear(){light.classList.remove('visible');active?.removeAttribute('data-cursor-lit');active=null;point=null;if(frame)cancelAnimationFrame(frame);frame=0;}
  function render(){
    frame=0;if(!point||!fine.matches||reduced.matches){clear();return;}
    light.style.transform=`translate3d(${point.x-130}px,${point.y-130}px,0)`;light.classList.add('visible');
    const target=point.target?.closest?.(targets);
    if(active!==target){active?.removeAttribute('data-cursor-lit');active=target;}
    if(!active)return;
    if(!active.querySelector(':scope > .cursor-surface-light')){
      const overlay=document.createElement('span');overlay.className='cursor-surface-light';overlay.setAttribute('aria-hidden','true');
      if(getComputedStyle(active).position==='static')active.classList.add('cursor-relative');active.append(overlay);
    }
    const rect=active.getBoundingClientRect();active.style.setProperty('--cursor-x',(point.x-rect.left)+'px');active.style.setProperty('--cursor-y',(point.y-rect.top)+'px');active.setAttribute('data-cursor-lit','');
  }
  document.addEventListener('pointermove',event=>{if(event.pointerType!=='mouse'||!fine.matches||reduced.matches)return;point={x:event.clientX,y:event.clientY,target:event.target};if(!frame)frame=requestAnimationFrame(render);},{passive:true});
  document.documentElement.addEventListener('pointerleave',clear);window.addEventListener('blur',clear);
  document.addEventListener('visibilitychange',()=>{if(document.hidden)clear();});
  window.addEventListener('scroll',clear,{passive:true,capture:true});fine.addEventListener('change',clear);reduced.addEventListener('change',clear);
})();
