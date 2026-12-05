"use strict";
(()=>{
 const el=id=>document.getElementById(id);let pages=[],active='',key='',selectionVersion=0,selectionTransition=null;
 function persist(){try{localStorage.setItem(key,JSON.stringify({pages,active}));el('note-status').textContent='Сохранено в этом браузере';}catch{el('note-status').textContent='Не удалось сохранить. Скопируй важный текст перед закрытием.';}}
 function links(){const box=el('note-links');box.replaceChildren();for(const url of new Set(el('note-text').value.match(/https?:\/\/[^\s<>"']+/g)||[])){try{const parsed=new URL(url);if(!['http:','https:'].includes(parsed.protocol))continue;const a=document.createElement('a');a.href=parsed.href;a.textContent=url;a.target='_blank';a.rel='noopener noreferrer';box.append(a);}catch{}}}
 function cancelSelection(){selectionVersion++;selectionTransition?.skipTransition();selectionTransition=null;}
 function selectPage(id){
  if(!pages.some(p=>p.id===id))return;
  if(id===active){cancelSelection();return;}
  cancelSelection();const version=selectionVersion;
  const change=()=>{if(version!==selectionVersion||!pages.some(p=>p.id===id))return;active=id;persist();draw();el('note-tabs').querySelector('[aria-pressed="true"]')?.focus({preventScroll:true});};
  if(document.startViewTransition&&!matchMedia('(prefers-reduced-motion: reduce)').matches){selectionTransition=document.startViewTransition(change);selectionTransition.ready.catch(()=>{});selectionTransition.finished.catch(()=>{});}
  else{change();if(!matchMedia('(prefers-reduced-motion: reduce)').matches)document.querySelector('.note-body').animate([{opacity:0,transform:'translateY(4px)'},{opacity:1,transform:'translateY(0)'}],{duration:200,easing:'ease-out'});}
 }
 function removePage(id){
  const page=pages.find(p=>p.id===id);if(!page)return;
  cancelSelection();
  const index=pages.findIndex(p=>p.id===id);pages=pages.filter(p=>p.id!==id);
  if(!pages.length)pages=[{id:crypto.randomUUID(),title:'Заметки',text:''}];
  if(active===id)active=pages[Math.min(index,pages.length-1)].id;
  persist();draw();el('note-tabs').querySelector('[aria-pressed="true"]')?.focus();
 }
 function draw(){
  el('note-tabs').replaceChildren();
  for(const p of pages){
   const tab=document.createElement('div');tab.className='note-tab'+(p.id===active?' selected':'');
   const b=document.createElement('button');b.type='button';b.className='note-tab-title'+(p.id===active?' selected':'');
   b.textContent='▤ '+(p.title||'Без названия');b.setAttribute('aria-pressed',String(p.id===active));
   b.onclick=()=>selectPage(p.id);
   const close=document.createElement('button');close.type='button';close.className='note-tab-close';close.textContent='×';
   close.setAttribute('aria-label','Удалить страницу «'+(p.title||'Без названия')+'»');close.title='Удалить страницу';close.onclick=()=>removePage(p.id);
   tab.append(b,close);el('note-tabs').append(tab);
  }
  const p=pages.find(p=>p.id===active);el('note-title').value=p.title;el('note-text').value=p.text;links();
 }
 window.openNotebook=()=>{const next='notebook:'+state.channel;if(next===key)return;cancelSelection();key=next;try{const data=JSON.parse(localStorage.getItem(key)||'{}');pages=Array.isArray(data.pages)?data.pages.filter(p=>typeof p.id==='string'&&typeof p.title==='string'&&typeof p.text==='string'):[];active=data.active;}catch{pages=[];}if(!pages.length)pages=[{id:crypto.randomUUID(),title:'Заметки',text:''}];if(!pages.some(p=>p.id===active))active=pages[0].id;draw();};
 el('note-add').onclick=()=>{cancelSelection();const p={id:crypto.randomUUID(),title:'Страница '+(pages.length+1),text:''};pages.push(p);active=p.id;persist();draw();el('note-title').focus();};
 el('note-title').oninput=()=>{
  pages.find(p=>p.id===active).title=el('note-title').value;persist();
  pages.forEach((p,i)=>{const tab=el('note-tabs').children[i];tab.querySelector('.note-tab-title').textContent='▤ '+(p.title||'Без названия');tab.querySelector('.note-tab-close').setAttribute('aria-label','Удалить страницу «'+(p.title||'Без названия')+'»');});
 };
 el('note-text').oninput=()=>{pages.find(p=>p.id===active).text=el('note-text').value;persist();links();};
 el('note-delete').onclick=()=>removePage(active);
})();
