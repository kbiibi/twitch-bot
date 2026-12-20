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
})();
