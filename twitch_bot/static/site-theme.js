"use strict";
// Restore before styles paint; theme selection is local to this browser, also at login.
(() => {
  const root=document.documentElement,key='site-theme:v1';
  const themes={
    fluttershy:{name:'Флаттершай',edition:'Fluttershy',eyebrow:'A LITTLE KINDNESS',footer:'С добротой к каждому зрителю.',
      title:'Флаттершай & Штрих заботятся о чатике.',rest:'Флаттершай отдыхает',description:'Немного доброты, щепотка магии — и всё для уютного стрима. Твои команды всегда под рукой.',
      login:'/assets/fluttershy-angel-login.png',loginAlt:'Флаттершай и кролик Энджел',loginWidth:736,loginHeight:286,
      hero:'/assets/fluttershy-sleeping-cutout.png',heroAlt:'Спящая Флаттершай',heroWidth:330,heroHeight:110,stamp:'/assets/fluttershy-stamp.gif'},
    starlight:{name:'Старлайт Глиммер',edition:'Starlight Glimmer',eyebrow:'STARLIGHT GLIMMER',footer:'С дружбой от Старлайт.',
      title:'Старлайт Глиммер заботится о чатике.',rest:'Старлайт Глиммер отдыхает',description:'Команды, заметки и немного магии для твоего стрима.',
      login:'/assets/starlight-login-cutout.png',loginAlt:'Старлайт закрыла лицо копытом',loginWidth:693,loginHeight:442,
      hero:'/assets/starlight-rest-cutout.png',heroAlt:'Старлайт Глиммер лежит боком',heroWidth:640,heroHeight:387,
      stamp:'/assets/starlight-login-transition.gif',stampWidth:576,stampHeight:325},
    twilight:{name:'Твайлайт',edition:'Twilight Sparkle',eyebrow:'A LITTLE MAGIC',footer:'Немного магии в каждом сообщении.',
      title:'Твайлайт заботится о чатике.',rest:'Твайлайт отдыхает',description:'Немного дружбы, щепотка магии — и всё для твоего стрима. Команды и заметки всегда под рукой.',
      login:'/assets/twilight-login-cutout.png',loginAlt:'Твайлайт со слезами под глазами',loginWidth:1320,loginHeight:1191,
      hero:'/assets/twilight-rest-cutout.png',heroAlt:'Твайлайт закрылась копытами',heroWidth:1606,heroHeight:979,stamp:'/assets/twilight-stamp.gif'}
  };
  const valid=value=>Object.hasOwn(themes,value);
  let current='fluttershy',enabled=true;
  try{const saved=localStorage.getItem(key);if(valid(saved))current=saved;}catch{}
  root.dataset.siteTheme=current;
  function text(selector,value){const node=document.querySelector(selector);if(node&&node.textContent!==value)node.textContent=value;}
  function picture(selector,src,alt,width,height){
    const node=document.querySelector(selector);if(!node)return;
    if(node.getAttribute('src')!==src)node.src=src;
    if(alt!==undefined)node.alt=alt;
    if(width){node.width=width;node.height=height;}
  }
  const motion=matchMedia('(prefers-reduced-motion: reduce)');
  let titleTimer;
  function setTitle(){
    document.title='KbiibiiisiBot — '+themes[current].edition+' edition';
  }
  function animateTitle(){
    clearInterval(titleTimer);
    titleTimer=null;
    if(!document.hidden || motion.matches){
      setTitle();
      return;
    }
    const symbols='&?~"№%^*@#$';
    function scramble(){
      const length=3+Math.floor(Math.random()*3);
      document.title=Array.from({length},()=>symbols[Math.floor(Math.random()*symbols.length)]).join('');
    }
    scramble();
    // Allow the browser to throttle this decorative effect on hidden tabs.
    titleTimer=setInterval(scramble,250);
  }
  document.addEventListener('visibilitychange',animateTitle);
  motion.addEventListener('change',animateTitle);
  animateTitle();

  function render(options={}){
    if(typeof options.enabled==='boolean')enabled=options.enabled;
    const theme=themes[current];
    if(!titleTimer)setTitle();
    text('#hero-title',enabled?theme.title:theme.rest);
    text('#hero-description',enabled?theme.description:'Чат-команды на паузе. Включи бота, когда будешь готов вернуться к стриму.');
    text('.pet-caption',theme.name+' довольна ♡');
    text('footer>span:first-child','♡   '+theme.eyebrow);
    text('footer>span:last-child',theme.footer);
    text('#theme-current',theme.name);
    picture('.login-companions',theme.login,theme.loginAlt,theme.loginWidth,theme.loginHeight);
    picture('.sleeping-fluttershy',theme.hero,theme.heroAlt,theme.heroWidth,theme.heroHeight);
    picture('#login-transition img',theme.stamp,'',theme.stampWidth??101,theme.stampHeight??57);
    const hero=document.querySelector('.fluttershy-pet');
    if(hero){hero.setAttribute('aria-label','Погладить '+theme.name);hero.title='Погладь '+theme.name+' курсором или нажми три раза, чтобы появился питомец';hero.dataset.character=current;}
    for(const button of document.querySelectorAll('[data-site-theme-choice]'))button.setAttribute('aria-pressed',String(button.dataset.siteThemeChoice===current));
  }
  function apply(value,{persist=true}={}){
    if(!valid(value))return;
    const changed=current!==value;current=value;root.dataset.siteTheme=current;
    if(persist)try{localStorage.setItem(key,current);}catch{}
    render();
    if(changed)window.dispatchEvent(new CustomEvent('site-theme-change',{detail:{theme:current}}));
  }
  window.SiteTheme={get current(){return current;},apply,render};
  window.addEventListener('storage',event=>{if(event.key===key)apply(valid(event.newValue)?event.newValue:'fluttershy',{persist:false});});
  document.addEventListener('DOMContentLoaded',()=>{
    render();
    const switcher=document.querySelector('#theme-switcher'),toggle=document.querySelector('#theme-toggle'),options=document.querySelector('#theme-options');
    if(!switcher||!toggle||!options)return;
    let opened=false;
    function open(value){opened=value;options.hidden=!value;toggle.setAttribute('aria-expanded',String(value));switcher.classList.toggle('is-open',value);}
    function closeAndFocus(){open(false);toggle.focus({preventScroll:true});}
    switcher.addEventListener('focusout',()=>{setTimeout(()=>{if(!switcher.contains(document.activeElement))open(false);},0);});
    toggle.addEventListener('click',()=>open(!opened));
    switcher.addEventListener('keydown',event=>{
      if(event.key==='Escape'){event.preventDefault();event.stopPropagation();closeAndFocus();}
      if(event.key==='ArrowDown'||event.key==='ArrowUp'){
        event.preventDefault();open(true);const buttons=[...options.querySelectorAll('button')],index=buttons.indexOf(document.activeElement);
        const direction=event.key==='ArrowDown'?1:-1;
        const next=index<0?(direction>0?0:buttons.length-1):(index+direction+buttons.length)%buttons.length;
        buttons[next].focus();
      }
    });
    for(const button of options.querySelectorAll('[data-site-theme-choice]'))button.addEventListener('click',()=>{apply(button.dataset.siteThemeChoice);closeAndFocus();});
    document.addEventListener('pointerdown',event=>{if(opened&&!switcher.contains(event.target))open(false);});
  },{once:true});
})();
