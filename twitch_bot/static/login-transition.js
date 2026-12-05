"use strict";
(() => {
  let finishCurrent=null;
  window.playLoginTransition=()=>{
    finishCurrent?.();
    const overlay=document.querySelector('#login-transition'),panel=document.querySelector('#panel');
    if(!overlay||!panel||document.hidden||matchMedia('(prefers-reduced-motion: reduce)').matches)return Promise.resolve();
    return new Promise(resolve=>{
      let fadeTimer,endTimer,frame,finished=false;
      const previousInert=panel.inert;
      const finish=()=>{
        if(finished)return;
        finished=true;clearTimeout(fadeTimer);clearTimeout(endTimer);cancelAnimationFrame(frame);
        document.removeEventListener('visibilitychange',onVisibility);
        overlay.classList.remove('is-visible');overlay.hidden=true;panel.inert=previousInert;
        finishCurrent=null;
        if(!panel.hidden&&!document.hidden){
          const heading=panel.querySelector('.page:not([hidden]) h1');
          if(heading){heading.tabIndex=-1;heading.focus({preventScroll:true});}
        }
        resolve();
      };
      const onVisibility=()=>{if(document.hidden)finish();};
      finishCurrent=finish;overlay.hidden=false;panel.inert=true;
      // Establish the hidden frame before beginning the gentle entrance.
      void overlay.offsetWidth;
      frame=requestAnimationFrame(()=>overlay.classList.add('is-visible'));
      fadeTimer=setTimeout(()=>overlay.classList.remove('is-visible'),3500);
      endTimer=setTimeout(finish,4500);
      document.addEventListener('visibilitychange',onVisibility);
    });
  };
})();
