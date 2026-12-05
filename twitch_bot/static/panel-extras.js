"use strict";
(() => {
  const key='sidebar-groups:v1',groups=[...document.querySelectorAll('[data-nav-group]')];
  let saved={};try{saved=JSON.parse(localStorage.getItem(key)||'{}')||{};}catch{}
  const folding=new Map();
  function saveGroups(){const values={};for(const item of groups)values[item.dataset.navGroup]=folding.get(item)?.open??item.open;try{localStorage.setItem(key,JSON.stringify(values));}catch{}}
  for(const group of groups){
    if(saved[group.dataset.navGroup]===false)group.open=false;
    const summary=group.querySelector('summary'),content=group.querySelector('nav');
    summary.setAttribute('aria-expanded',String(group.open));
    summary.addEventListener('click',event=>{
      event.preventDefault();
      const previous=folding.get(group),open=!(previous?.open??group.open);
      const from=content.getBoundingClientRect().height,opacity=getComputedStyle(content).opacity;
      previous?.animation.cancel();folding.delete(group);
      if(matchMedia('(prefers-reduced-motion: reduce)').matches){group.open=open;summary.setAttribute('aria-expanded',String(open));saveGroups();return;}
      group.open=true;summary.setAttribute('aria-expanded',String(open));
      const animation=content.animate([{height:from+'px',opacity},{height:(open?content.scrollHeight:0)+'px',opacity:open?1:0}],{duration:240,easing:'cubic-bezier(.2,.7,.3,1)'});
      const record={animation,open};folding.set(group,record);content.classList.add('nav-folding');saveGroups();
      animation.finished.then(()=>{if(folding.get(group)!==record)return;folding.delete(group);group.open=open;content.classList.remove('nav-folding');saveGroups();}).catch(()=>{});
    });
    group.addEventListener('toggle',()=>{if(!folding.has(group))summary.setAttribute('aria-expanded',String(group.open));saveGroups();});
  }
  const pony=document.querySelector('.fluttershy-pet');if(!pony)return;
  const reduced=matchMedia('(prefers-reduced-motion: reduce)');
  let last=null,distance=0,lastPet=-Infinity,settle;
  function pet(event){
    const now=performance.now();if(now-lastPet<600)return;lastPet=now;
    window.FluttershyAffection?.stroke(pony);
    clearTimeout(settle);pony.classList.add('is-petted');
    document.querySelector('#pet-feedback').textContent=document.querySelector('#theme-current').textContent+' довольна поглаживанием';
    if(!reduced.matches){
      const rect=pony.getBoundingClientRect();
      const x=event?.clientX?Math.max(16,Math.min(rect.width-16,event.clientX-rect.left)):rect.width*.65;
      for(let i=0;i<3;i++){
        const heart=document.createElement('span');heart.className='pet-heart';heart.textContent='♡';heart.setAttribute('aria-hidden','true');
        heart.style.left=(x+(i-1)*16)+'px';heart.style.top='25%';heart.style.animationDelay=(i*.1)+'s';
        pony.append(heart);setTimeout(()=>heart.remove(),1300);
      }
    }
    settle=setTimeout(()=>pony.classList.remove('is-petted'),1600);
  }
  pony.addEventListener('pointerenter',event=>{last={x:event.clientX,y:event.clientY};distance=0;});
  pony.addEventListener('pointermove',event=>{
    if(!last){last={x:event.clientX,y:event.clientY};return;}
    distance+=Math.hypot(event.clientX-last.x,event.clientY-last.y);last={x:event.clientX,y:event.clientY};
    if(distance>=28){pet(event);distance=0;}
  });
  pony.addEventListener('pointerleave',()=>{last=null;distance=0;});
  pony.addEventListener('click',event=>pet(event.detail?event:null));
})();
