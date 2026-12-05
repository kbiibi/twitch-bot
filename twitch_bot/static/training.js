"use strict";
(() => {
  const el=s=>document.querySelector(s);
  let session=null,loading=null,signature="",lastTime=performance.now(),lastUserSecond=-1;
  const format=ms=>{const value=Math.ceil(ms/1000);return String(Math.floor(value/60)).padStart(2,"0")+":"+String(value%60).padStart(2,"0");};
  function text(tag,value,className){const node=document.createElement(tag);node.textContent=value;if(className)node.className=className;return node;}
  function icon(name){
    const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");svg.setAttribute("viewBox","0 0 20 20");svg.setAttribute("aria-hidden","true");
    const paths={delete:"M3 5h14M7 5V2h6v3M5 5l1 13h8l1-13M8 8v7M12 8v7",ban:"M17 3L3 17M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0",sword:"M4 16L16 4l-1 5-5 5M3 11l6 6M2 18l3-3",people:"M8 6a3 3 0 1 1-6 0 3 3 0 0 1 6 0M17 7a2 2 0 1 1-4 0 2 2 0 0 1 4 0M1 18v-3a4 4 0 0 1 8 0v3ZM12 12h2a4 4 0 0 1 4 4v2h-6"};
    const path=document.createElementNS(svg.namespaceURI,"path");path.setAttribute("d",paths[name]);svg.append(path);return svg;
  }
  el("#practice-mod-icons").append(icon("sword"));el("#practice-people-toggle").append(icon("people"));
  el("#practice-mod-icons").onclick=()=>{const hidden=el("#practice-chat-window").classList.toggle("practice-hide-mod-icons");el("#practice-mod-icons").setAttribute("aria-pressed",String(!hidden));};
  el("#practice-people-toggle").onclick=()=>el("#practice-users").scrollIntoView({behavior:"smooth",block:"center"});
  el("#practice-emote").onclick=()=>{el("#practice-compose-text").value+=" ☺";el("#practice-compose-text").focus();};
  el("#practice-compose").onsubmit=event=>{
    event.preventDefault();const input=el("#practice-compose-text"),value=input.value.trim();
    if(!value||!session?.running||session.paused)return;
    session.spawn({severity:"none",text:value,explanation:"Обычное учебное сообщение.",reason:""},{user:{id:"self",name:state.channel,banned:false,timeoutUntil:0}});input.value="";draw(true);
  };
  function controls(row,held){
    const box=document.createElement("div");box.className="practice-actions";
    const actions=held?(row.reviewed?[["timeout","Таймаут 120 с"],["ban","Бан"]]:
      [["allow","Принять"],["reject","Отклонить"],["reject-timeout","Отклонить + таймаут"],["reject-ban","Отклонить + бан"]]):
      [["timeout","12h",43200],["timeout","5m",300],["timeout","2s",2],["timeout","30m",1800],["timeout","9m",540],["timeout","6m",360],["timeout","10m",600],["timeout","5m",300],["delete","delete"],["timeout","2h",7200],["timeout","1m",60],["timeout","1s",1],["ban","ban"],["timeout","10m",600],["timeout","15s",15]];
    for(const [action,label,duration=120] of actions){
      const button=text("button",label,"practice-action action-"+action);button.type="button";
      button.title=action==="timeout"?"Отстранить на "+duration+" сек.":({delete:"Удалить сообщение",ban:"Забанить",keep:"Оставить сообщение"}[action]||label);button.setAttribute("aria-label",button.title);
      button.disabled=!session.running||session.paused||row.deleted||(!held&&row.chatDecision&&action==="keep");
      if(!held){
        button.replaceChildren();
        if(action==="timeout"){
          button.classList.add("practice-duration-icon");
          button.append(text("span",label.slice(0,-1)),text("small",label.slice(-1)));
        }else button.append(icon(action));
      }
      button.onclick=()=>{session.act(row.id,action,duration);draw(true);};box.append(button);
    }
    return box;
  }
  function drawUsers(){
    if(!session)return;
    el("#practice-users").replaceChildren();
    const people=[...session.people.values()].slice(-10);
    if(!people.length)el("#practice-users").append(text("p","Никто ещё не присоединился."));
    for(const person of people){
      const row=document.createElement("div");row.className="practice-person";
      const status=person.banned?"Бан":person.timeoutUntil>session.elapsed?"Таймаут · "+format(person.timeoutUntil-session.elapsed):"В чате";
      row.append(text("span",person.name),text("small",status,person.banned?"practice-person-banned":""));
      el("#practice-users").append(row);
    }
  }
  function draw(force=false){
    if(!session)return;
    el("#practice-channel").textContent=state.channel;
    el("#practice-compose-text").placeholder="Send message as "+state.channel+"...";
    el("#practice-compose-text").disabled=!session.running||session.paused;
    const stats=session.stats();
    el("#practice-clock").textContent=format(stats.remaining);
    el("#practice-correct").textContent=stats.correct;el("#practice-mistakes").textContent=stats.mistakes;
    el("#practice-missed").textContent=stats.missed;el("#practice-accuracy").textContent=stats.accuracy+"%";
    el("#practice-status").textContent=session.finished?"Сессия завершена":session.paused?"На паузе":session.running?"Тренировка идёт":"Готов к запуску";
    el("#practice-start").disabled=session.running;
    el("#practice-pause").disabled=!session.running;
    el("#practice-pause").textContent=session.paused?"Продолжить":"Пауза";
    el("#practice-difficulty").disabled=el("#practice-duration").disabled=session.running;
    el("#practice-finished").hidden=!session.finished;
    if(session.finished)el("#practice-finished").textContent="Сессия завершена · точность "+stats.accuracy+"% · лучшая серия: "+stats.best+". Посмотри разбор решений и попробуй ещё раз.";
    const nextSignature=JSON.stringify([session.running,session.paused,session.finished,stats.correct,stats.mistakes,stats.missed,session.messages.map(row=>[row.id,row.reviewed,row.published,row.deleted,row.chatDecision])]);
    if(!force&&signature===nextSignature){
      const second=Math.floor(session.elapsed/1000);if(second!==lastUserSecond){lastUserSecond=second;drawUsers();}return;
    }
    signature=nextSignature;
    const chat=el("#practice-chat"), nearBottom=chat.scrollHeight-chat.scrollTop-chat.clientHeight<70, oldTop=chat.scrollTop;
    chat.replaceChildren();el("#practice-automod").replaceChildren();
    for(const row of session.messages.filter(row=>row.published||row.held).slice(-70)){
      const card=document.createElement("article");card.className="practice-message";if(row.deleted)card.classList.add("practice-deleted");
      if(row.held&&!row.reviewed){
        card.classList.add("practice-inline-automod");
        card.append(text("strong","AutoMod", "practice-automod-label"),text("span"," · Удержано: "+row.example.reason));
        const message=text("p",row.user.name+": "+row.text);card.append(message,controls(row,true));
      }else if(row.held&&row.reviewed&&!row.published){
        card.classList.add("practice-inline-automod");card.append(text("span","AutoMod · Сообщение "+row.user.name+" отклонено"));
        if(!row.chatDecision&&!row.deleted)card.append(controls(row,true));
      }else{
        card.append(text("time",format(row.created)));
        if(!row.deleted)card.append(controls(row,false));
        const name=text("strong",row.user.name+": ");
        name.dataset.color=String(Number(row.user.id.replace(/\D/g,""))%5);
        card.append(name,text("span",row.deleted?"Сообщение удалено":row.text,"practice-message-text"));
      }
      chat.append(card);
    }
    if(!chat.children.length)chat.append(text("p","Сообщения появятся после запуска."));
    if(nearBottom||force)chat.scrollTop=chat.scrollHeight;else chat.scrollTop=oldTop;
    const held=session.messages.filter(row=>row.held&&!row.reviewed);
    const reviewed=session.messages.filter(row=>row.held&&row.reviewed&&!row.published).slice(-4);
    el("#practice-queue-count").textContent=held.length+" на проверке";
    for(const row of [...held,...reviewed]){
      const card=document.createElement("article");card.className="practice-held";
      const header=document.createElement("div");header.append(text("strong",row.user.name),text("small",row.reviewed?"Отклонено":"На проверке"));
      card.append(header,text("p",row.text),text("small",row.example.reason,"practice-reason"));
      if(!row.reviewed)card.append(controls(row,true));
      else if(!row.chatDecision&&!row.deleted&&["timeout","ban"].includes(row.example.severity))card.append(controls(row,true));
      el("#practice-automod").append(card);
    }
    if(!held.length&&!reviewed.length)el("#practice-automod").append(text("p","Очередь пуста. Среди удержанных сообщений будут и безопасные."));
    el("#practice-feedback").replaceChildren();
    for(const item of session.history)el("#practice-feedback").append(text("p",(item.correct?"✓ ":"✕ ")+item.text,item.correct?"practice-right":"practice-wrong"));
    if(!session.history.length)el("#practice-feedback").append(text("p","Выбери действие, чтобы увидеть разбор."));
    drawUsers();
  }
  async function ensure(){
    if(session)return;
    if(!loading)loading=api("/training/scenarios").then(data=>{session=new ModerationPractice.Session(data.cases);}).catch(error=>{loading=null;throw error;});
    await loading;
  }
  window.openPractice=async()=>{try{await ensure();window.restorePracticeWindow?.();draw(true);}catch(error){el("#practice-error").textContent=error.message;el("#practice-error").hidden=false;}};
  window.pausePractice=()=>{if(session?.running){session.paused=true;draw(true);}};
  el("#practice-start").onclick=async()=>{
    try{await ensure();session.start({duration:Number(el("#practice-duration").value),difficulty:el("#practice-difficulty").value});lastTime=performance.now();draw(true);}
    catch(error){el("#practice-error").textContent=error.message;el("#practice-error").hidden=false;}
  };
  el("#practice-pause").onclick=()=>{if(session?.running){session.paused=!session.paused;lastTime=performance.now();draw(true);}};
  el("#practice-reset").onclick=()=>{if(session){session.reset();session.duration=Number(el("#practice-duration").value);draw(true);}};
  el("#practice-duration").onchange=()=>{if(session&&!session.running){session.duration=Number(el("#practice-duration").value);draw(true);}};
  document.addEventListener("visibilitychange",()=>{if(document.hidden)window.pausePractice();});
  setInterval(()=>{
    const now=performance.now(), delta=now-lastTime;lastTime=now;
    if(!session)return;
    if(el("#panel").hidden||el("#training").hidden||document.hidden){if(session.running&&!session.paused)window.pausePractice();return;}
    session.advance(Math.min(delta,2000));draw();
  },250);
})();
