"use strict";
(() => {
  const panel=document.querySelector('#practice-chat-window'),handle=document.querySelector('#practice-drag');
  let floating=false,drag=null,restored=false;
  const key=()=> 'practice-window:'+state.channel;
  function save(){if(!floating)return;const r=panel.getBoundingClientRect();try{localStorage.setItem(key(),JSON.stringify({x:r.x,y:r.y,width:r.width,height:r.height}));}catch{}}
  function place(x,y,width,height){
    width=Math.min(Math.max(300,width),innerWidth-16);height=Math.min(Math.max(260,height),innerHeight-16);
    panel.style.width=width+'px';panel.style.height=height+'px';
    panel.style.left=Math.max(8,Math.min(x,innerWidth-width-8))+'px';
    panel.style.top=Math.max(8,Math.min(y,innerHeight-height-8))+'px';
  }
  function float(position){
    const r=panel.getBoundingClientRect();floating=true;panel.classList.add('practice-floating');
    place(position?.x??8,position?.y??8,position?.width??Math.min(384,innerWidth-16),position?.height??Math.min(576,innerHeight-16));save();
  }
  window.restorePracticeWindow=()=>{if(restored){if(floating){const r=panel.getBoundingClientRect();place(r.x,r.y,r.width,r.height);save();}return;}restored=true;try{const p=JSON.parse(localStorage.getItem(key()));if(p&&['x','y','width','height'].every(k=>Number.isFinite(p[k])))float(p);}catch{}};
  document.querySelector('#practice-float').onclick=()=>{float();handle.focus();};
  document.querySelector('#practice-dock').onclick=()=>{floating=false;drag=null;panel.classList.remove('practice-floating');panel.removeAttribute('style');try{localStorage.removeItem(key());}catch{}};
  document.querySelector('#practice-window-dock').onclick=()=>document.querySelector('#practice-dock').click();
  document.querySelector('#practice-window-preset').onclick=()=>{float({x:8,y:8,width:384,height:576});handle.focus();};
  handle.addEventListener('pointerdown',event=>{
    if(!floating||event.button!==0||event.target.closest('button'))return;
    const r=panel.getBoundingClientRect();drag={id:event.pointerId,x:event.clientX-r.x,y:event.clientY-r.y};
    handle.setPointerCapture(event.pointerId);event.preventDefault();
  });
  handle.addEventListener('pointermove',event=>{if(!drag||drag.id!==event.pointerId)return;const r=panel.getBoundingClientRect();place(event.clientX-drag.x,event.clientY-drag.y,r.width,r.height);});
  const finish=()=>{if(drag){drag=null;save();}};
  handle.addEventListener('pointerup',finish);handle.addEventListener('pointercancel',finish);handle.addEventListener('lostpointercapture',finish);
  handle.addEventListener('keydown',event=>{if(!floating||!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(event.key))return;event.preventDefault();const r=panel.getBoundingClientRect(),step=event.shiftKey?40:10;place(r.x+(event.key==='ArrowRight'?step:event.key==='ArrowLeft'?-step:0),r.y+(event.key==='ArrowDown'?step:event.key==='ArrowUp'?-step:0),r.width,r.height);save();});
  window.addEventListener('resize',()=>{if(floating&&panel.getClientRects().length){const r=panel.getBoundingClientRect();place(r.x,r.y,r.width,r.height);save();}});
  new ResizeObserver(()=>{if(floating&&panel.getClientRects().length){const r=panel.getBoundingClientRect();place(r.x,r.y,r.width,r.height);save();}}).observe(panel);
})();
