"use strict";
(() => {
  const node = selector => document.querySelector(selector);
  let cursor=0, stream="", connected=false, botName="Бот", ownerName="Владелец";
  let rows=new Map(), polling=false, sending=false, canUseOwner=false;
  const formatter=new Intl.DateTimeFormat("ru-RU",{timeStyle:"medium"});
  function accountNote(){
    node("#chat-account-note").textContent=node("#chat-sender").value==="owner"
      ?"От имени "+ownerName+". Для сообщений нужен user:write:chat; для слэш-команд — соответствующие права."
      :"От имени "+botName+". Сообщения передаются в Twitch.";
  }
  function render(){
    const area=node("#chat-lines");
    const oldTop=area.scrollTop;
    area.replaceChildren();
    if(!rows.size){
      const empty=document.createElement("p");empty.className="chat-empty";
      empty.textContent="Здесь появятся новые сообщения.";area.append(empty);
    }
    for(const row of rows.values()){
      const line=document.createElement("div");line.className="chat-line";
      if(row.deleted)line.classList.add("chat-deleted");
      if(row.kind==="system")line.classList.add("chat-system");
      const time=document.createElement("time");time.dateTime=row.time;time.textContent=formatter.format(new Date(row.time));
      const author=document.createElement("strong");author.textContent=row.display;author.className="chat-author "+row.role;
      const text=document.createElement("span");text.textContent=row.text;text.className="chat-body";
      line.append(time,author,text);
      if(row.kind!=="system"&&/^[a-zA-Z0-9_]{1,25}$/.test(row.login)&&row.role!=="owner"){
        const actions=document.createElement('span');actions.className='chat-actions';
        function action(label,command,unavailable=false){
          const button=document.createElement('button');button.type='button';button.className='chat-action';button.textContent=label;
          button.setAttribute('aria-label',label+' · '+row.display);button.dataset.unavailable=String(unavailable);button.disabled=sending||unavailable;
          button.onclick=()=>transmit(command());actions.append(button);
        }
        action('Бан',()=>'/ban '+row.login);
        line.append(actions);
      }
      area.append(line);
    }
    if(node("#chat-autoscroll").checked)area.scrollTop=area.scrollHeight;
    else area.scrollTop=oldTop;
  }
  async function poll(){
    if(polling || node("#panel").hidden || node("#chat").hidden)return;
    polling=true;
    try {
      const query=new URLSearchParams({after:String(cursor),stream});
      const result=await api("/chat?"+query);
      const changed=result.reset || result.events.length>0;
      if(result.reset){rows.clear();for(const message of result.messages)rows.set(message.id,message);}
      for(const event of result.events){
        if(event.op==="message")rows.set(event.message.id,event.message);
        if(event.op==="clear")rows.clear();
        if(event.op==="delete")for(const id of event.ids){const row=rows.get(id);if(row){row.deleted=true;row.text="Сообщение удалено";}}
      }
      while(rows.size>result.capacity)rows.delete(rows.keys().next().value);
      stream=result.stream;cursor=result.cursor;connected=result.connected;
      botName=result.bot_login;ownerName=result.channel;canUseOwner=result.owner_configured;
      node("#chat-channel").textContent="#"+result.channel;
      node("#chat-status").textContent=connected?"● Чат подключён":"○ Бот не подключён — ожидание";
      node("#chat-sender option[value=bot]").textContent="Бот · "+botName;
      node("#chat-sender option[value=owner]").textContent="Владелец · "+ownerName;
      node("#chat-sender option[value=owner]").disabled=!canUseOwner;
      node("#chat-poll-error").hidden=true;
      node("#chat-send").disabled=sending||(!connected&&node("#chat-sender").value==="bot");
      accountNote();if(changed)render();
    }catch(error){node("#chat-poll-error").textContent=error.message;node("#chat-poll-error").hidden=false;}
    finally{polling=false;}
  }
  window.openChat=poll;
  node("#chat-sender").onchange=()=>{accountNote();node("#chat-send").disabled=sending||(!connected&&node("#chat-sender").value==="bot");};
  node("#chat-clear").onclick=()=>{rows.clear();render();};
  node("#chat-text").oninput=()=>{node("#chat-char-count").textContent=node("#chat-text").value.length+" / 450";};
  function setSending(value){
    sending=value;node('#chat-send').disabled=value||(!connected&&node('#chat-sender').value==='bot');node('#chat-sender').disabled=value;
    document.querySelectorAll('.chat-action').forEach(button=>button.disabled=value||button.dataset.unavailable==='true');
  }
  async function transmit(original,clearInput=false){
    if(sending)return;
    const input=node('#chat-text'),sender=node('#chat-sender').value;
    setSending(true);node('#chat-error').hidden=true;node('#chat-send-result').hidden=true;
    try{
      const result=await api('/chat/send','POST',{text:original,sender});
      if(clearInput&&input.value===original){input.value='';input.dispatchEvent(new Event('input'));}
      node('#chat-send-result').textContent=result.status+' · '+result.sender;node('#chat-send-result').hidden=false;
      await poll();
    }catch(error){node('#chat-error').textContent=error.message;node('#chat-error').hidden=false;}
    finally{setSending(false);if(clearInput)input.focus();}
  }
  node('#chat-form').onsubmit=event=>{event.preventDefault();transmit(node('#chat-text').value,true);};
  setInterval(poll,1500);
})();
