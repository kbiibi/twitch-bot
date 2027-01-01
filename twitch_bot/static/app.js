"use strict";
const $ = selector => document.querySelector(selector);
// This deferred script can finish before the notebook/chat companion scripts.
const panelScriptsReady=new Promise(resolve=>document.addEventListener("DOMContentLoaded",resolve,{once:true}));
let state, filter = "recent", busy = false, editing = null;
let auditChannel=null;
let auditRows = [], auditNext = null, auditRequest = 0, auditMoreLoaded = false, actorEditing = null;
const descriptions = {
  "закреп":"Отправить сохранённый текст и закрепить сообщение",
  "вкл":"Включить бота", "выкл":"Приостановить бота", "помощь":"Список команд",
  "казвкл":"Включить режим казино (игры удалены)", "казвыкл":"Отключить режим казино",
  "амумн":"AutoMod 0–4 · Умное обнаружение", "амдом":"AutoMod 0–4 · Сексуальные домогательства",
  "амагр":"AutoMod 0–4 · Агрессия", "аминв":"AutoMod 0–4 · Дискриминация по инвалидности",
  "амизд":"AutoMod 0–4 · Издевательства", "амгендерн":"AutoMod 0–4 · Ориентация, пол и гендер",
  "амшов":"AutoMod 0–4 · Шовинизм в отношении женщин", "аммат":"AutoMod 0–4 · Ненормативная лексика",
  "амраса":"AutoMod 0–4 · Раса, этническая принадлежность и религия",
  "амсекс":"AutoMod 0–4 · Лексика сексуального характера",
  "ам":"Управление Twitch AutoMod", "банс":"Правила удаления сообщений (del), банов и таймаутов",
  "командаизм":"Изменить текст команды из чата", "команданастр":"Изменить доступ и настройки команды из чата",
  "командадд":"Создать текстовую команду", "командел":"Удалить пользовательскую команду",
  "пулладд":"Создать шаблон опроса", "пуллдел":"Удалить шаблон опроса",
  "пулл":"Создать опрос Twitch", "эндпулл":"Закрыть опрос Twitch",
  "предз":"Закрыть приём ставок прогноза", "пред":"Создать прогноз Twitch", "предвин":"Выбрать победителя прогноза",
  "эндпред":"Отменить прогноз и вернуть баллы", "предадд":"Создать шаблон прогноза",
  "преддел":"Удалить шаблон прогноза", "t":"Изменить название стрима",
  "g":"Изменить категорию", "mc":"Категория Minecraft", "rb":"Категория ROBLOX",
  "cs":"Категория Counter-Strike", "j":"Категория Just Chatting", "gamen":"Создать команду категории",
  "titlen":"Сохранить название стрима · !titlen !вечер Вечерний стрим"
};
const kinds = {builtin:"Встроенная", text:"Сообщение", prediction:"Прогноз", poll:"Опрос", category:"Категория", title:"Название стрима"};
function toast(message) { $("#toast").textContent=message; $("#toast").hidden=false; clearTimeout(toast.timer); toast.timer=setTimeout(()=>$("#toast").hidden=true,4500); }
async function api(path, method="GET", data) {
  const response = await fetch("/api"+path,{method,headers:{"Content-Type":"application/json"}, ...(data === undefined ? {} : {body:JSON.stringify(data)})});
  if(response.status===401) { $("#panel").hidden=true; $("#login").hidden=false; throw new Error("Неверный пароль или сессия завершена."); }
  if(!response.ok) {
    let message="Не удалось выполнить запрос. Попробуй ещё раз.";
    try { const body=await response.json(); message=body.error || message; } catch {}
    throw new Error(message);
  }
  return response.json();
}
let currentPage=null,pageTransition=null,navigationVersion=0;
function showSections(expanded) {
  $("#sections-toggle").setAttribute("aria-expanded",String(expanded));
  $("#sections").classList.toggle("expanded",expanded);
  if (!expanded && matchMedia("(max-width: 800px)").matches) {
    const active=$("#sections .active");
    if(active)active.scrollIntoView({block:"nearest",inline:"center"});
  }
}
$("#sections-toggle").onclick=()=>showSections(!$("#sections").classList.contains("expanded"));
$("#sections").addEventListener("click",event=>{
  if(event.target.closest("a.active"))showSections(false);
});
$("#panel").addEventListener("keydown",event=>{
  if(event.key==="Escape" && $("#sections").classList.contains("expanded")){
    showSections(false);
    $("#sections-toggle").focus();
  }
});
function navigate() {
  const page=location.hash==="#balloon-game"?"balloon-game":location.hash==="#notebook"?"notebook":location.hash==="#chat"?"chat":location.hash.startsWith("#library")?"library":location.hash==="#moderation"?"moderation":location.hash==="#commands"?"commands":location.hash==="#launcher"?"launcher":"dashboard";
  const version=++navigationVersion;
  const change=()=>{
    if(version!==navigationVersion)return;
    for(const id of ["dashboard","commands","launcher","moderation","library","chat","notebook","balloon-game"]) $("#"+id).hidden=page!==id;
    if(page==="moderation") loadAudit();
    if(page==="library") window.openLibrary?.();
    if(page==="chat") window.openChat?.();
    if(page==="notebook") window.openNotebook?.();
    for(const link of document.querySelectorAll("nav a[data-page]")){
      const active=link.dataset.page===page;
      link.classList.toggle("active",active);
      if(active)link.setAttribute("aria-current","page");
      else link.removeAttribute("aria-current");
    }
    showSections(false);
    window.scrollTo(0,0);
  };
  pageTransition?.skipTransition();
  if(currentPage!==null&&currentPage!==page&&document.startViewTransition&&!matchMedia('(prefers-reduced-motion: reduce)').matches){
    pageTransition=document.startViewTransition(change);
    pageTransition.ready.catch(()=>{});pageTransition.finished.catch(()=>{});
  }else{
    change();
    if(currentPage!==null&&currentPage!==page&&!matchMedia('(prefers-reduced-motion: reduce)').matches)$("#"+page).animate([{opacity:0,transform:'translateY(5px)'},{opacity:1,transform:'translateY(0)'}],{duration:220,easing:'ease-out'});
  }
  currentPage=page;
}
function softenCommands(){
  if(!matchMedia('(prefers-reduced-motion: reduce)').matches)$("#command-rows").animate([{opacity:.25},{opacity:1}],{duration:180,easing:'ease-out'});
}
function cell(text, className) { const td=document.createElement("td"); td.textContent=text; if(className)td.className=className; return td; }
function render() {
  if(auditChannel!==state.channel){auditChannel=state.channel;auditRequest++;auditRows=[];auditNext=null;auditMoreLoaded=false;$("#audit-rows").replaceChildren();$("#audit-count").textContent="Журнал канала #"+state.channel;}
  $("#channel-name").textContent=state.channel;
  $("#channel-link").href="https://www.twitch.tv/"+encodeURIComponent(state.channel);
  $("#connection").classList.toggle("connected",state.connected);
  $("#connection").textContent=state.connected?"Twitch подключён":"Twitch не подключён";
  $("#bot-toggle").checked=state.enabled;
  $("#bot-label").textContent=state.enabled?"Включён":"На паузе";
  $("#hero-title").textContent=state.enabled?"Флаттершай & Штрих заботятся о чатике.":"Флаттершай отдыхает";
  $("#hero-description").textContent=state.enabled?"Немного доброты, щепотка магии — и всё для уютного стрима. Твои команды всегда под рукой.":"Чат-команды на паузе. Включи бота, когда будешь готов вернуться к стриму.";
  window.SiteTheme?.render({enabled:state.enabled});
  $("#total").textContent=state.commands.length;
  $("#nav-count").textContent=state.commands.length;
  $("#active").textContent=state.commands.filter(c=>c.enabled).length;
  $("#custom-total").textContent=state.commands.filter(c=>c.kind!=="builtin").length;
  const search=$("#search").value.trim().toLowerCase();
  const matching=state.commands.filter(c=>(filter==="all" || filter==="recent"&&c.updated_at || (filter==="custom"?c.kind!=="builtin":c.kind===filter)) && ("!"+c.name+" "+c.value+" "+(c.response||"")+" "+(descriptions[c.name]||"")).toLowerCase().includes(search)).sort(commandRecency);
  const rows=filter==="recent"?matching.slice(0,12):matching;
  $("#commands-summary").textContent=filter==="recent"?"Последние добавленные и обновлённые · "+rows.length+(matching.length>12?" из "+matching.length:""):"Команд: "+rows.length+" · сначала обновлённые";
  $("#empty").textContent=filter==="recent"?"Обновлённых команд пока нет. Создай команду или открой вкладку «Все команды».":"Ничего не найдено. Попробуй другой запрос.";
  $(".mass-actions>div").hidden=filter==="recent"||filter==="custom";
  renderDeck();
  const previousEnabled=new Map([...document.querySelectorAll("#command-rows input[data-command]")].map(input=>[input.dataset.command,input.checked]));
  $("#empty").hidden=rows.length>0; $("#command-rows").replaceChildren();
  rows.forEach(c=>{
    const tr=document.createElement("tr");
    const commandCell=cell("!"+c.name),responseCell=cell(c.kind==="builtin"?(c.response || descriptions[c.name] || "Управление каналом"):c.value);
    if(c.editable){const editName=document.createElement('button');editName.type='button';editName.className='command-name-edit';editName.textContent='!'+c.name;editName.setAttribute('aria-label','Изменить текст !'+c.name);commandCell.classList.add('command-edit-cell');commandCell.onclick=()=>openEdit(c);commandCell.replaceChildren(editName);}
    const type=cell(""); const badge=document.createElement("span"); badge.className="kind";badge.textContent=kinds[c.kind];type.append(badge);const access=document.createElement("small");access.className="command-access";access.textContent=commandLevels[c.options?.user_level||"moderator"];type.append(access);if(c.updated_at){const date=document.createElement("small");date.className="command-updated";date.textContent="Обновлено "+new Date(c.updated_at).toLocaleDateString("ru-RU",{day:"numeric",month:"short"});date.title=new Date(c.updated_at).toLocaleString("ru-RU");type.append(date);}
    const control=cell(""),label=document.createElement("label"),input=document.createElement("input"),track=document.createElement("span");
    label.className="switch"; input.type="checkbox"; input.checked=c.enabled;input.dataset.command=c.name; input.setAttribute("aria-label","Включить !"+c.name);
    if(previousEnabled.has(c.name)&&previousEnabled.get(c.name)!==c.enabled&&!matchMedia('(prefers-reduced-motion: reduce)').matches){input.checked=previousEnabled.get(c.name);requestAnimationFrame(()=>requestAnimationFrame(()=>{input.checked=c.enabled;}));}
    input.addEventListener("change",async()=>{
      input.disabled=true;busy=true;
      try {const [updated]=await Promise.all([api("/commands/"+encodeURIComponent(c.name),"PATCH",{enabled:input.checked}),new Promise(resolve=>setTimeout(resolve,200))]);state=updated;render();toast("Настройки сохранены");}catch(e){input.checked=c.enabled;toast(e.message);}finally{input.disabled=false;busy=false;}
    });
    label.append(input,track);control.append(label);tr.append(control,commandCell,responseCell,type);
    const action=cell("");
    if(c.editable){
      const edit=document.createElement("button");edit.className="text-button";edit.textContent="✎";edit.setAttribute("aria-label","Редактировать !"+c.name);edit.title="Изменить текст";
      edit.onclick=()=>openEdit(c);action.append(edit);
    }
    if(c.kind!=="builtin"){
      const button=document.createElement("button");button.className="delete";button.textContent="✕";button.setAttribute("aria-label","Удалить !"+c.name);
      button.onclick=async()=>{if(!confirm("Удалить команду !"+c.name+"?"))return;try{state=await api("/commands/"+encodeURIComponent(c.name),"DELETE");render();toast("Команда удалена");}catch(e){toast(e.message);}};
      action.append(button);
    }else{
      const button=document.createElement("button");button.className="text-button run-command";button.textContent="↗";button.setAttribute("aria-label","Подготовить !"+c.name);
      button.onclick=()=>{$("#execute-command").value="!"+c.name+" ";$("#execute-command").scrollIntoView({behavior:"smooth",block:"center"});$("#execute-command").focus({preventScroll:true});};
      action.append(button);
    }tr.append(action);$("#command-rows").append(tr);
  });
}
async function refresh() {
  if($("#panel").hidden || busy)return;
  try {state=await api("/state");render();if(!$("#moderation").hidden && !auditMoreLoaded && !$("#audit-rows").contains(document.activeElement))loadAudit();}catch(e){toast(e.message);}
}
$("#login-form").onsubmit=async event=>{
  event.preventDefault(); const button=event.submitter;button.disabled=true;
  try{await api("/login","POST",{password:$("#password").value});$("#password").value="";await enter();}
  catch(e){$("#login-error").textContent=e.message;}finally{button.disabled=false;}
};
async function enter(){await panelScriptsReady;state=await api("/state");$("#login").hidden=true;$("#panel").hidden=false;render();navigate();await window.playLoginTransition?.();}
$("#logout").onclick=async()=>{try{await api("/logout","POST",{});$("#panel").hidden=true;$("#login").hidden=false;}catch(e){toast(e.message);}};
$("#bot-toggle").onchange=async event=>{
  const input=event.target;input.disabled=true;
  try{state=await api("/bot","PATCH",{enabled:input.checked});render();toast(state.enabled?"Бот включён":"Бот приостановлен");}catch(e){input.checked=state.enabled;toast(e.message);}finally{input.disabled=false;}
};
document.querySelectorAll("[data-filter]").forEach(button=>button.onclick=()=>{filter=button.dataset.filter;document.querySelectorAll("[data-filter]").forEach(b=>{b.classList.toggle("selected",b===button);b.setAttribute("aria-selected",String(b===button));});render();softenCommands();});
$("#search").oninput=()=>render();
$("#open-create").onclick=()=>{$("#create-form").reset();setEditorOptions("create",{});selectEditorTab("create","basic");$("#create-kind").dispatchEvent(new Event("change"));$("#create-error").textContent="";$("#create-dialog").showModal();};
$("#close-dialog").onclick=$("#cancel-create").onclick=()=>$("#create-dialog").close();
$("#create-kind").onchange=()=>{
 const kind=$("#create-kind").value;
 $("#create-value").maxLength=kind==="text"?450:kind==="title"?140:kind==="category"?100:2000;
 $("#value-label").textContent={text:"Текст ответа",prediction:"Название | Вариант 1 | Вариант 2 | Время",poll:"Название | Вариант 1 | Вариант 2 | Время",category:"Название игры или категории",title:"Название стрима"}[kind];
 $("#create-value").placeholder={text:"Рады видеть тебя на стриме!",prediction:"Победим? | Да | Нет | 5м",poll:"Во что играем? | Minecraft | ROBLOX | 2м",category:"Minecraft",title:"Вечерний стрим — играем и общаемся"}[kind];
 syncEditorKind("create",kind);
 $("#create-hint").textContent=["prediction","poll"].includes(kind)?"Отделяй название, варианты и время символом |. Доступные варианты ограничены Twitch API.":kind==="title"?"До 140 символов в одну строку. Название изменится при вызове команды.":kind==="category"?"Название категории Twitch, от 1 до 100 символов.":"До 450 символов. Переменные $(…) подставляются при вызове. Выбери, кто сможет выполнять команду.";
};
$("#create-form").onsubmit=async event=>{
 event.preventDefault();busy=true;event.submitter.disabled=true;
 try{
  await api("/commands","POST",{kind:$("#create-kind").value,name:$("#create-name").value.trim(),value:$("#create-value").value.trim(),options:getEditorOptions("create")});
  $("#create-dialog").close();$("#create-form").reset();$("#create-kind").dispatchEvent(new Event("change"));
  state=await api("/state");render();toast("Команда создана");
 }catch(e){$("#create-error").textContent=e.message;}finally{busy=false;event.submitter.disabled=false;}
};
$("#execute-form").onsubmit=async event=>{
 event.preventDefault();busy=true;event.submitter.disabled=true;$("#execute-result").textContent="Выполняется…";
 try{const result=await api("/execute","POST",{command:$("#execute-command").value.trim()});$("#execute-result").textContent=result.replies.join("\n")||(result.executed?"Команда выполнена":"Команда не выполнена: проверь ввод, переключатели и состояние бота.");state=await api("/state");render();}
 catch(e){$("#execute-result").textContent=e.message;}finally{busy=false;event.submitter.disabled=false;}
};
window.addEventListener("hashchange",navigate);
enter().catch(()=>{ if($("#panel").hidden && $("#login").hidden) $("#login").hidden=false; });
setInterval(refresh,10000);


async function setBuiltins(enabled) {
  const buttons=[$("#enable-builtins"),$("#disable-builtins")];
  buttons.forEach(b=>b.disabled=true);busy=true;
  try{state=await api("/commands/bulk","POST",{enabled});render();toast(enabled?"Встроенные команды включены":"Встроенные команды отключены");}
  catch(e){toast(e.message);}finally{buttons.forEach(b=>b.disabled=false);busy=false;}
}
$("#enable-builtins").onclick=()=>setBuiltins(true);
$("#disable-builtins").onclick=()=>setBuiltins(false);

function openEdit(command) {
  editing=command;
  setEditorOptions("edit",command.options||{});
  selectEditorTab("edit","basic");
  const builtin=command.kind==="builtin";
  $("#edit-title").textContent="Редактировать !"+command.name;
  $("#edit-label").textContent=builtin?"Ответ после успешного выполнения":["prediction","poll"].includes(command.kind)?"Название | Варианты | Время":command.kind==="title"?"Название стрима":command.kind==="category"?"Категория":"Текст ответа";
  $("#edit-value").value=builtin?(command.response ?? "{result}"):command.value;
  $("#edit-value").maxLength=["prediction","poll"].includes(command.kind)?2000:command.kind==="title"?140:command.kind==="category"?100:450;
  $("#edit-value").required=!builtin;
  $("#edit-hint").textContent=builtin?"До 450 символов в одной строке. {result} подставляет исходный ответ с названием, вариантами или результатом. Ошибки Twitch остаются без изменений.":["prediction","poll"].includes(command.kind)?"Разделяй название, варианты и время символом |.":command.kind==="title"?"До 140 символов в одну строку. Название изменится при вызове команды.":"Изменения применятся сразу и сохранятся после перезапуска.";
  $("#reset-response").hidden=$("#insert-result").hidden=!builtin;
  if(command.name==="закреп"){
    $("#edit-label").textContent="Текст закрепляемого сообщения";
    $("#edit-value").value=command.response||"";
    $("#edit-hint").textContent="Бот отправит и закрепит этот текст по команде !закреп. Пустое поле возвращает исходный текст.";
    $("#insert-result").hidden=true;
  }
  $("#edit-error").textContent="";
  syncEditorKind("edit",command.kind);
  $("#edit-dialog").showModal();
}
$("#close-edit").onclick=$("#cancel-edit").onclick=()=>$("#edit-dialog").close();
$("#reset-response").onclick=()=>{$("#edit-value").value="";};
$("#insert-result").onclick=()=>{const field=$("#edit-value");field.setRangeText("{result}",field.selectionStart,field.selectionEnd,"end");field.focus();};
$("#edit-form").onsubmit=async event=>{
  event.preventDefault();busy=true;event.submitter.disabled=true;
  try{
    state=await api("/commands/"+encodeURIComponent(editing.name),"PUT",{value:$("#edit-value").value.trim(),options:getEditorOptions("edit")});
    $("#edit-dialog").close();render();toast("Изменения сохранены");
  }catch(e){$("#edit-error").textContent=e.message;}finally{busy=false;event.submitter.disabled=false;}
};

function auditQuery() {
  if($("#audit-since").value && $("#audit-until").value && $("#audit-since").value>$("#audit-until").value)
    throw new Error("Начальная дата должна быть не позже конечной.");
  const params=new URLSearchParams();
  for(const key of ["search","source","status"]) {
    const value=$("#audit-"+key).value.trim();
    if(value)params.set(key,value);
  }
  for(const key of ["since","until"]) {
    const value=$("#audit-"+key).value;
    if(value) {
      const date=new Date(value+"T00:00:00");
      if(key==="until")date.setDate(date.getDate()+1);
      params.set(key,date.toISOString());
    }
  }
  return params;
}
function auditValue(value) {
  if(value===null || value===undefined)return "Не задано";
  if(typeof value==="boolean")return value?"Включено":"Выключено";
  if(typeof value!=="object")return String(value);
  if(Array.isArray(value))return value.length?value.map(row=>Array.isArray(row)?row[0]+" — "+(row[1]===null?"бан":row[1]+" сек."):auditValue(row)).join("\n"):"Нет правил";
  return Object.entries(value).map(([key,item])=>key+": "+(key==="Тип"?(kinds[item]||item):auditValue(item))).join("\n");
}
function renderAudit(total) {
  const expanded=new Set([...document.querySelectorAll("#audit-rows details[open]")].map(el=>el.dataset.id));
  $("#audit-rows").replaceChildren();
  const formatter=new Intl.DateTimeFormat("ru-RU",{dateStyle:"short",timeStyle:"medium"});
  auditRows.forEach(row=>{
    const tr=document.createElement("tr");
    const when=cell("");
    const time=document.createElement("time");time.dateTime=row.created_at;time.textContent=formatter.format(new Date(row.created_at));time.title=row.created_at;when.append(time);
    const who=cell("");const actor=document.createElement("strong");actor.textContent=row.actor_display || row.actor_name;
    const origin=document.createElement("small");origin.textContent=({chat:"Команды в чате",panel:"Панель управления",twitch:"Модерация Twitch"}[row.source]||row.source)+(row.source==="chat"?" · ID "+row.actor_id:"");who.append(actor,origin);
    if(row.actor_editable) {
      const note=document.createElement("small");note.className="audit-manual";note.textContent="Ручная подпись";
      const edit=document.createElement("button");edit.className="text-button";edit.textContent="✎ Изменить";edit.setAttribute("aria-label","Изменить автора записи "+row.id);
      edit.onclick=()=>{actorEditing=row;$("#actor-label").value=row.actor_display;$("#actor-error").textContent="";$("#actor-dialog").showModal();};
      who.append(note,edit);
    }
    const action=cell("");const title=document.createElement("strong");title.textContent=row.action;
    const target=document.createElement("small");target.textContent=row.target;action.append(title,target);
    const status=cell("");const badge=document.createElement("span");badge.className="audit-status "+row.status;badge.textContent=row.status==="success"?"Выполнено":"Ошибка";status.append(badge);
    const info=cell("");const details=document.createElement("details");details.dataset.id=String(row.id);details.open=expanded.has(String(row.id));
    const summary=document.createElement("summary");summary.textContent="Смотреть";
    const body=document.createElement("div");body.className="audit-details";
    for(const [key,value] of Object.entries(row.details)){
      // Hide the old explanatory field in already saved Twitch events.
      if(row.source==="twitch" && key==="Модератор" && value==="Twitch IRC не передаёт имя выполнившего действие.")continue;
      if(value===null || (typeof value==="object" && Object.keys(value).length===0))continue;
      const label=document.createElement("strong");label.textContent=key;body.append(label);
      if(key==="Изменения") {
        for(const [target,change] of Object.entries(value)) {
          const heading=document.createElement("h4");heading.textContent=target;body.append(heading);
          const pair=document.createElement("div");pair.className="audit-pair";
          for(const side of ["Было","Стало"]) {
            const box=document.createElement("div");const caption=document.createElement("small");caption.textContent=side;
            const text=document.createElement("pre");text.textContent=auditValue(change[side]);
            box.append(caption,text);pair.append(box);
          }
          body.append(pair);
        }
      }else{
        const text=document.createElement("pre");text.textContent=Array.isArray(value)?value.join("\n"):auditValue(value);body.append(text);
      }
    }
    const noteForm=document.createElement('form'),noteLabel=document.createElement('label'),noteInput=document.createElement('textarea'),noteSave=document.createElement('button'),noteResult=document.createElement('span');
    noteLabel.textContent='Причина / пометка';noteInput.value=row.note||'';noteInput.maxLength=2000;noteInput.rows=3;noteInput.setAttribute('aria-label','Пометка к записи '+row.id);noteLabel.append(noteInput);
    noteSave.type='submit';noteSave.className='secondary';noteSave.textContent='Сохранить пометку';noteResult.setAttribute('role','status');
    noteForm.append(noteLabel,noteSave,noteResult);body.append(noteForm);
    noteForm.onsubmit=async event=>{event.preventDefault();noteSave.disabled=true;try{await api('/audit/'+row.id+'/note','PATCH',{note:noteInput.value});row.note=noteInput.value;noteResult.textContent=' Сохранено';}catch(e){noteResult.textContent=e.message;}finally{noteSave.disabled=false;}};
    details.append(summary,body);info.append(details);tr.append(when,who,action,status,info);$("#audit-rows").append(tr);
  });
  $("#audit-count").textContent="Показано "+auditRows.length+" из "+total;
  $("#audit-empty").hidden=auditRows.length>0;
  $("#audit-more").hidden=auditNext===null;
}
async function loadAudit(more=false) {
  const request=++auditRequest;
  $("#audit-error").hidden=true;
  $("#audit-more").disabled=$("#audit-refresh").disabled=true;
  try {
    const query=auditQuery();if(more && auditNext!==null)query.set("before",auditNext);
    const data=await api("/audit?"+query);
    if(request!==auditRequest)return;
    $("#unban-status").textContent=data.unban_status||"";
    auditMoreLoaded=more;
    auditRows=more?[...auditRows,...data.entries.filter(row=>!auditRows.some(old=>old.id===row.id))]:data.entries;
    auditNext=data.next_before;renderAudit(data.total);
  }catch(e){
    if(request===auditRequest){$("#audit-error").textContent=e.message;$("#audit-error").hidden=false;}
  }finally{
    if(request===auditRequest)$("#audit-more").disabled=$("#audit-refresh").disabled=false;
  }
}
$("#audit-filters").onsubmit=event=>{event.preventDefault();loadAudit();};
$("#audit-refresh").onclick=()=>loadAudit();
$("#audit-more").onclick=()=>loadAudit(true);

$("#close-actor").onclick=$("#cancel-actor").onclick=()=>$("#actor-dialog").close();
$("#actor-form").onsubmit=async event=>{
  event.preventDefault();event.submitter.disabled=true;
  try {
    const label=$("#actor-label").value.trim().toLowerCase();
    await api("/audit/"+actorEditing.id+"/actor","PATCH",{label});
    $("#actor-dialog").close();
    await loadAudit();
    toast("Подпись автора сохранена");
  }catch(e){$("#actor-error").textContent=e.message;}finally{event.submitter.disabled=false;}
};


const commandLevels={everyone:"Все зрители",subscriber:"Подписчики и выше",vip:"VIP и выше",moderator:"Модераторы и стример",broadcaster:"Только стример"};
const editorDefaults={user_level:"moderator",response_type:"say",global_cooldown:0,user_cooldown:0,aliases:[],stream_status:"both",title_keywords:"",keywords:[],regex:"",success_response:""};
const variableReference=[
 ["$(user)","Ник автора команды"],["$(touser)","Первый аргумент или автор"],
 ["$(channel)","Текущий канал"],["$(1)","Первый аргумент"],["$(2)","Второй аргумент"],
 ["$(1:)","Все аргументы"],["$(1=друг)","Аргумент со значением по умолчанию"],
 ["$(random.number 1 100)","Случайное целое число"],["$(random.pick Да | Нет)","Случайный вариант через |"],
 ['$(random) -- "Рарити", "ЭпплДжек", "Твайлайт"',"Случайная фраза: список в кавычках ставится в конце ответа"],
 ["$(numbergame 1 100)","Один раунд: зрители пишут числа без команды; бот объявляет победителя"],
 ["$(math 2 + 2)","Вычисление; можно вложить $(1)"],
 ['$(if "$(1)" == "да" "Согласен" "Не согласен")',"Условие с двумя вариантами"],
 ["$(count)","Увеличить счётчик этой команды"],["$(getcount)","Прочитать счётчик"],
 ["$(title)","Текущее название стрима"],["$(game)","Текущая категория"],
 ["$(msgid)","ID сообщения вызова"],["$(userid)","ID автора"],["$(provider)","Платформа"],
 ["$(queryescape $(1:))","Кодирование параметра URL"],["$(pathescape $(1))","Кодирование части пути URL"]
];
const commandPresets={
 welcome:{text:"Привет, $(1=друг)! Добро пожаловать на канал $(channel).",user_level:"everyone"},
 random:{text:"$(user), твоё число: $(random.number 1 100)!",user_level:"everyone",global_cooldown:2,user_cooldown:15},
 phrases:{text:'$(user), ты из пони $(random) -- "Рарити", "ЭпплДжек", "Твайлайт"',user_level:"everyone",global_cooldown:5},
 guess:{text:"$(numbergame 1 100)",user_level:"everyone",global_cooldown:0,user_cooldown:0},
 count:{text:"Эту команду вызвали $(count) раз.",user_level:"everyone",global_cooldown:5},
 condition:{text:'$(if "$(1)" == "да" "$(user), принято!" "$(user), напиши да.")',user_level:"everyone"},
 pin:{text:"Сегодня на канале $(channel) — $(1:)",response_type:"pin",user_level:"moderator"},
 chain:{text:"!t $(1:)",response_type:"command",user_level:"moderator"},
 timeout:{text:"/timeout $(1) 600 $(2:)",response_type:"moderation",user_level:"moderator",global_cooldown:2,success_response:"Таймаут для $(1) выдан."}
};
function selectEditorTab(prefix,tab){
 document.querySelectorAll(`#${prefix}-dialog [data-editor-tab]`).forEach(button=>{const active=button.dataset.editorTab===tab;button.classList.toggle("selected",active);button.setAttribute("aria-selected",String(active));});
 for(const name of ["basic","advanced"])$("#"+prefix+"-"+name).hidden=name!==tab;
 if($("#"+prefix+"-dialog").open&&!matchMedia("(prefers-reduced-motion: reduce)").matches)$("#"+prefix+"-"+tab).animate([{opacity:0,transform:"translateY(3px)"},{opacity:1,transform:"translateY(0)"}],{duration:160,easing:"ease-out"});
}
function setEditorOptions(prefix,options){
 const values={...editorDefaults,...options};
 for(const [key,value] of Object.entries(values)){
  const field=$("#"+prefix+"-"+key.replaceAll("_","-"));
  if(field)field.value=Array.isArray(value)?value.join(key==="keywords"?" | ":", "):value;
 }
 $("#"+prefix+"-preview-output").textContent="";
 $("#"+prefix+"-preview-args").value="";
 syncResponseType(prefix);
}
function getEditorOptions(prefix){
 const value=key=>$("#"+prefix+"-"+key).value;
 return {user_level:value("user-level"),response_type:value("response-type"),global_cooldown:Number(value("global-cooldown")),user_cooldown:Number(value("user-cooldown")),
 aliases:value("aliases").split(",").map(s=>s.trim()).filter(Boolean),stream_status:value("stream-status"),title_keywords:value("title-keywords"),
 keywords:value("keywords").split("|").map(s=>s.trim()).filter(Boolean),regex:value("regex"),success_response:value("success-response")};
}
function syncEditorKind(prefix,kind){
 const text=kind==="text",type=$("#"+prefix+"-response-type"),level=$("#"+prefix+"-user-level");
 type.closest("label").hidden=kind==="title";
 type.disabled=!text;if(!text)type.value="say";
 [...level.options].forEach(option=>option.disabled=!text&&["everyone","subscriber","vip"].includes(option.value));
 if(!text&&["everyone","subscriber","vip"].includes(level.value))level.value="moderator";
 document.querySelector(`[data-template-tools="${prefix}"]`).hidden=!text;
 $("#"+prefix+"-preview-button").closest("details").hidden=!text;
 if(!text){$("#"+prefix+"-keywords").value="";$("#"+prefix+"-regex").value="";}
 $("#"+prefix+"-dialog").dataset.commandKind=kind;
 syncResponseType(prefix);
}
function syncResponseType(prefix){
 const type=$("#"+prefix+"-response-type").value;
 const level=$("#"+prefix+"-user-level");
 if($("#"+prefix+"-dialog").dataset.commandKind==="text")$(prefix==="create"?"#value-label":"#edit-label").textContent={say:"Текст ответа",action:"Текст действия /me",command:"Вызов !команды",pin:"Текст закрепляемого сообщения",moderation:"Действие Twitch"}[type];
 [...level.options].forEach(option=>{if(["everyone","subscriber","vip"].includes(option.value))option.disabled=["moderation","pin"].includes(type)||$("#"+prefix+"-response-type").disabled;});
 if(["moderation","pin"].includes(type)&&["everyone","subscriber","vip"].includes(level.value))level.value="moderator";
 $("#"+prefix+"-type-hint").textContent=$("#"+prefix+"-dialog").dataset.commandKind==="title"?"Текст передаётся в Twitch без подстановки переменных.":{say:"Бот отправит текст с подстановками.",action:"Бот отправит сообщение действием /me.",command:"Укажи !команду и аргументы. Вложенный вызов проверяет права автора; до 5 уровней.",pin:"Бот отправит и закрепит текст после подстановок. Только для стримера и модераторов. До 450 символов.",moderation:"Укажи /timeout, /ban, /unban, /warn или режим чата. Действие выполняет аккаунт бота через Twitch API и записывает в журнал."}[type];
 $("#"+prefix+"-success-label").hidden=!["command","moderation"].includes(type);
 updateGameHint(prefix);
 const triggers=$("#"+prefix+"-message-triggers");triggers.hidden=!["say","action"].includes(type)||$("#"+prefix+"-response-type").disabled;
 if(triggers.hidden){$("#"+prefix+"-keywords").value="";$("#"+prefix+"-regex").value="";}
}
for(const prefix of ["create","edit"]){
 document.querySelectorAll(`#${prefix}-dialog [data-editor-tab]`).forEach(button=>button.onclick=()=>selectEditorTab(prefix,button.dataset.editorTab));
 $("#"+prefix+"-response-type").onchange=()=>syncResponseType(prefix);
 for(const [token,description] of variableReference){
  const button=document.createElement("button");button.type="button";button.textContent=token;
  const hint=document.createElement("small");hint.textContent=description;button.append(hint);
  button.onclick=()=>{const field=$("#"+prefix+"-value");field.setRangeText(token,field.selectionStart,field.selectionEnd,"end");button.closest("details").open=false;field.focus();};
  $("#"+prefix+"-variables").append(button);
 }
 $("#"+prefix+"-preset").onchange=event=>{
  const preset=commandPresets[event.target.value];if(!preset)return;
  $("#"+prefix+"-value").value=preset.text;setEditorOptions(prefix,preset);syncEditorKind(prefix,"text");
  if(prefix==="create")$("#create-kind").value="text";
  event.target.value="";updateGameHint(prefix);
 };
 $("#"+prefix+"-preview-button").onclick=async event=>{
  event.target.disabled=true;
  try{const result=await api("/commands/preview","POST",{value:$("#"+prefix+"-value").value,name:prefix==="edit"?editing.name:$("#create-name").value.replace(/^!/,"")||"preview",arguments:$("#"+prefix+"-preview-args").value});$("#"+prefix+"-preview-output").textContent=result.text;}
  catch(error){$("#"+prefix+"-preview-output").textContent=error.message;}finally{event.target.disabled=false;}
 };
}

for(const prefix of ["create","edit"]){
 $("#"+prefix+"-form").addEventListener("invalid",event=>{
  const pane=event.target.closest(".editor-tab-panel");if(pane?.hidden)selectEditorTab(prefix,pane.id.endsWith("advanced")?"advanced":"basic");
 },true);
}


function commandRecency(a,b){
  return (Number(b.update_order)||0)-(Number(a.update_order)||0) || String(b.updated_at||"").localeCompare(String(a.updated_at||"")) || a.name.localeCompare(b.name,"ru");
}
let deckSignature="";
const deckResults=new Map();
let selectedPredictionWinner={id:"",value:""};
function predictionControls(prediction,commandName){
  const box=document.createElement("section");box.className="deck-prediction";box.dataset.predictionId=prediction.id;
  box.setAttribute("aria-label","Прогноз, запущенный командой !"+commandName);
  const heading=document.createElement("strong");heading.textContent=prediction.title;
  const status=document.createElement("span");status.className="deck-prediction-status";
  status.textContent={ACTIVE:"Приём ставок открыт",LOCKED:"Ставки закрыты · выбери победителя",RESOLVED:"Прогноз завершён",CANCELED:"Прогноз отменён · баллы возвращены"}[prediction.status]||"Состояние неизвестно";
  box.append(heading,status);
  if(prediction.status==="RESOLVED"){
    const winner=prediction.outcomes.find(item=>item.id===prediction.winning_outcome_id);
    if(winner){const label=document.createElement("span");label.textContent="Победивший вариант: "+winner.title;box.append(label);}
  }
  if(!["ACTIVE","LOCKED"].includes(prediction.status))return box;
  const feedback=document.createElement("output");feedback.className="deck-prediction-feedback";feedback.setAttribute("aria-live","polite");
  if(!prediction.verified){feedback.textContent=prediction.sync_error||"Не удалось проверить состояние прогноза";box.append(feedback);return box;}
  const actions=document.createElement("div");actions.className="deck-prediction-actions";
  async function perform(action,outcomeId){
    if(busy)return;
    busy=true;box.setAttribute("aria-busy","true");
    const controls=[...box.querySelectorAll("button,select")];controls.forEach(node=>node.disabled=true);
    feedback.textContent="Выполняется…";
    try{
      const result=await api("/deck/prediction","POST",{id:prediction.id,action,outcome_id:outcomeId});
      deckResults.set(commandName,{lock:"Приём ставок закрыт",resolve:"Прогноз завершён",cancel:"Прогноз отменён · баллы возвращены"}[action]);
      state.deck_prediction=result.prediction;render();
    }catch(error){
      feedback.textContent=error.message;deckResults.set(commandName,error.message);
      // Do not retry a channel action: refresh its exact state after an uncertain response.
      try{const updated=await api("/state");state=updated;render();}catch{}
    }finally{
      busy=false;box.removeAttribute("aria-busy");
      controls.forEach(node=>node.disabled=false);
      if(resolve)resolve.disabled=!winner.value;
    }
  }
  if(prediction.status==="ACTIVE"){
    const lock=document.createElement("button");lock.type="button";lock.className="secondary";lock.textContent="Закрыть приём ставок";
    lock.onclick=()=>perform("lock");actions.append(lock);
  }
  const winner=document.createElement("select");winner.className="deck-prediction-outcome";winner.setAttribute("aria-label","Победивший вариант !"+commandName);
  const placeholder=document.createElement("option");placeholder.value="";placeholder.textContent="Выбери победивший вариант…";winner.append(placeholder);
  for(const outcome of prediction.outcomes){const option=document.createElement("option");option.value=outcome.id;option.textContent=outcome.title;winner.append(option);}
  if(selectedPredictionWinner.id===prediction.id)winner.value=selectedPredictionWinner.value;
  const resolve=document.createElement("button");resolve.type="button";resolve.className="secondary";resolve.textContent="Завершить прогноз";resolve.disabled=!winner.value;
  winner.onchange=()=>{selectedPredictionWinner={id:prediction.id,value:winner.value};resolve.disabled=!winner.value;};
  resolve.onclick=()=>{if(winner.value)perform("resolve",winner.value);};
  const cancel=document.createElement("button");cancel.type="button";cancel.className="text-button";cancel.textContent="Отменить и вернуть баллы";cancel.onclick=()=>perform("cancel");
  actions.append(winner,resolve,cancel);box.append(actions,feedback);return box;
}
function renderDeck(){
  const query=$("#deck-search").value.trim().toLowerCase(),kind=$("#deck-kind").value;
  const rows=state.commands.filter(c=>(kind==="all"||(kind==="custom"?c.kind!=="builtin":c.kind==="builtin"))&&("!"+c.name+" "+c.value+" "+(descriptions[c.name]||"")).toLowerCase().includes(query)).sort(commandRecency);
  $("#deck-count").textContent=rows.length+" команд";
  $("#deck-empty").hidden=rows.length>0;
  $("#deck-connection").textContent=!state.connected?"Twitch не подключён. Запуск станет доступен после подключения.":!state.enabled?"Бот на паузе. Включи его на главной странице или командой !вкл.":"Подключено к #"+state.channel+" · готово к запуску";
  $("#deck-connection").classList.toggle("ready",state.connected&&state.enabled);
  const signature=JSON.stringify([rows,state.enabled,state.connected,state.deck_prediction]);
  if(signature===deckSignature)return;
  deckSignature=signature;
  $("#command-deck").classList.toggle("has-deck-prediction",rows.some(command=>command.name===state.deck_prediction?.command));
  const argumentsByName=new Map([...document.querySelectorAll(".deck-arguments")].map(input=>[input.dataset.command,input.value]));
  $("#command-deck").replaceChildren();
  for(const command of rows){
    const card=document.createElement("article");card.className="command-tile";
    card.dataset.command=command.name;
    const run=document.createElement("button");run.type="button";run.className="tile-trigger";
    const activePrediction=state.deck_prediction?.command===command.name&&["ACTIVE","LOCKED"].includes(state.deck_prediction.status);
    run.disabled=!state.connected||!command.enabled||!state.enabled&&command.name!=="вкл"||activePrediction;
    run.setAttribute("aria-label","Запустить !"+command.name);
    const heading=document.createElement("span");heading.className="tile-heading";
    const name=document.createElement("strong");name.textContent="!"+command.name;
    const icon=document.createElement("span");icon.className="tile-play";icon.textContent="↗";icon.setAttribute("aria-hidden","true");heading.append(name,icon);
    const type=document.createElement("span");type.className="tile-type";type.textContent=command.enabled?(kinds[command.kind]||"Команда"):"Выключена";
    const description=document.createElement("span");description.className="tile-description";description.textContent=command.kind==="builtin"?(descriptions[command.name]||"Управление каналом"):command.value;
    run.append(heading,type,description);
    if(command.game_status){const status=document.createElement("span");status.className="tile-game-status";status.textContent=command.game_status.active?"Раунд идёт · пишите числа в чат":"Раунд завершён"+(command.game_status.winner?" · победитель "+command.game_status.winner:"");run.append(status);}
    const args=document.createElement("input");args.type="text";args.className="deck-arguments";args.dataset.command=command.name;args.maxLength=1900;args.placeholder="Аргументы, если нужны…";args.setAttribute("aria-label","Аргументы !"+command.name);args.value=argumentsByName.get(command.name)||"";
    const output=document.createElement("output");output.className="tile-result";output.setAttribute("aria-live","polite");output.textContent=deckResults.get(command.name)||"";
    const execute=async()=>{
      if(run.disabled||busy)return;
      run.disabled=true;busy=true;card.classList.add("running");output.textContent="Выполняется…";
      try{
        const result=await api("/execute","POST",{command:"!"+command.name+(args.value.trim()?" "+args.value.trim():""),send_reply:true,from_deck:true});
        const reply=result.replies?.join("\n")||(result.executed?"Команда выполнена":"Команда не выполнена: проверь аргументы и задержку.");
        output.textContent=reply+(result.delivery_error?"\n"+result.delivery_error:"");
        deckResults.set(command.name,output.textContent);
        state=await api("/state");render();
      }catch(error){output.textContent=error.message;deckResults.set(command.name,error.message);}
      finally{busy=false;card.classList.remove("running");run.disabled=!state.connected||!command.enabled||!state.enabled&&command.name!=="вкл";}
    };
    run.onclick=execute;
    args.onkeydown=event=>{if(event.key==="Enter"){event.preventDefault();execute();}};
    if(command.kind==="title"){args.disabled=true;args.placeholder="Вызов без аргументов";}
    card.append(run,args);
    if(state.deck_prediction?.command===command.name)card.append(predictionControls(state.deck_prediction,command.name));
    card.append(output);$("#command-deck").append(card);
  }
}
$("#deck-search").oninput=()=>renderDeck();
$("#deck-kind").onchange=()=>renderDeck();

function updateGameHint(prefix){
 let hint=$("#"+prefix+"-game-hint");
 if(!hint){hint=document.createElement("p");hint.id=prefix+"-game-hint";hint.className="numbergame-hint";document.querySelector(`[data-template-tools="${prefix}"]`).after(hint);}
 hint.hidden=!$("#"+prefix+"-value").value.includes("$(numbergame")||$("#"+prefix+"-dialog").dataset.commandKind!=="text";
 hint.textContent="Один раунд начнётся после сохранения. Все зрители пишут обычные числа в чат, без !команды. Бот объявит победителя и завершит игру. Новое число автоматически не загадывается; загаданное число видно только в терминале.";
}
for(const prefix of ["create","edit"])$("#"+prefix+"-value").addEventListener("input",()=>updateGameHint(prefix));
