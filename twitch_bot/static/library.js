"use strict";
(() => {
  const el = selector => document.querySelector(selector);
  let catalogue = null, catalogueRequest = null, activeBook = null, chapter = 0, requestId = 0;
  const storageKey = id => "twilight-library:" + (state?.channel || "local") + ":" + id;
  function saved(id) {
    try { return JSON.parse(localStorage.getItem(storageKey(id)) || "{}") || {}; } catch { return {}; }
  }
  function save(id, value) {
    try { localStorage.setItem(storageKey(id), JSON.stringify(value)); } catch {}
  }
  function readingProgress(book) {
    const value=saved(book.id);
    return value.revision===book.revision?value:{...value,complete:false};
  }
  function error(message) { el("#library-error").textContent=message;el("#library-error").hidden=false; }
  function text(tag, value, className) {
    const node=document.createElement(tag);node.textContent=value;if(className)node.className=className;return node;
  }
  function renderShelves() {
    if(!catalogue)return;
    const query=el("#library-search").value.trim().toLocaleLowerCase("ru");
    const category=el("#library-category").value, era=el("#library-era").value;
    const rows=catalogue.filter(book=>(!category||book.category===category)&&(!era||book.era===era)&&
      (book.title+" "+book.summary+" "+book.era).toLocaleLowerCase("ru").includes(query));
    el("#book-grid").replaceChildren();
    el("#library-total").textContent=catalogue.length+" книг · модерация: "+catalogue.filter(book=>book.category==="moderation").length+" · истории MLP: "+catalogue.filter(book=>book.category==="mlp").length;
    el("#library-count").textContent="На полке: "+rows.length;
    el("#library-empty").hidden=rows.length>0;
    rows.forEach(book=>{
      const link=document.createElement("a");link.href="#library/"+book.id;link.className="book-card";
      link.dataset.tint=String(catalogue.indexOf(book)%5);
      const cover=document.createElement("div");cover.className="book-cover";
      cover.append(text("span",book.category==="moderation"?"ПРАКТИКА МОДЕРАЦИИ":book.era.toUpperCase(),"book-overline"),
        text("span","✦","book-star"),text("h3",book.title),text("span","БИБЛИОТЕКА ТВАЙЛАЙТ","book-imprint"));
      const description=text("p",book.summary,"book-description");
      const meta=document.createElement("div");meta.className="book-meta";
      meta.append(text("span",book.chapters_count+" гл. · ≈"+book.minutes+" мин"));
      const progress=readingProgress(book);
      meta.append(text("span",progress.complete?"Прочитано ✓":progress.chapter>0?"Продолжить →":"Читать →","book-read"));
      link.append(cover,description,meta);el("#book-grid").append(link);
    });
  }
  async function ensureCatalogue() {
    if(catalogue)return;
    if(!catalogueRequest)catalogueRequest=api("/library").then(data=>{
      catalogue=data.books;
      const select=el("#library-era");
      for(const era of [...new Set(catalogue.map(book=>book.era))]) {
        const option=document.createElement("option");option.value=era;option.textContent=era;select.append(option);
      }
    }).catch(exc=>{catalogueRequest=null;throw exc;});
    await catalogueRequest;
  }
  function renderChapter(move=false) {
    if(!activeBook)return;
    const book=activeBook, section=book.chapters[chapter], progress=readingProgress(book);
    el("#reader-title").textContent=book.title;el("#reader-summary").textContent=book.summary;
    el("#reader-era").textContent=book.era+" · ≈"+book.minutes+" мин · "+book.words+" слов";
    el("#chapter-number").textContent="ГЛАВА "+(chapter+1);
    el("#chapter-title").textContent=section.title;
    el("#chapter-text").replaceChildren(...section.paragraphs.map(paragraph=>text("p",paragraph)));
    el("#reader-progress").textContent="Глава "+(chapter+1)+" из "+book.chapters.length;
    el("#reader-chapters").replaceChildren();
    book.chapters.forEach((section,index)=>{
      const button=text("button",String(index+1).padStart(2,"0")+"  "+section.title);
      button.type="button";button.classList.toggle("selected",index===chapter);
      button.setAttribute("aria-current",index===chapter?"step":"false");
      button.onclick=()=>{chapter=index;save(book.id,{chapter,complete:!!readingProgress(book).complete,revision:book.revision});renderChapter(true);};
      el("#reader-chapters").append(button);
    });
    el("#chapter-prev").disabled=chapter===0;
    el("#chapter-next").textContent=chapter<book.chapters.length-1?"Следующая глава →":progress.complete?"Прочитано ✓":"Завершить чтение ✓";
    el("#chapter-next").disabled=chapter===book.chapters.length-1&&!!progress.complete;
    el("#reader-complete").hidden=!progress.complete;
    const sizes=["small","medium","large"], size=saved("_font").size;
    el(".reader-paper").dataset.size=sizes.includes(size)?size:"medium";
    if(move){el(".reader-paper").scrollIntoView({block:"start"});el("#chapter-title").focus({preventScroll:true});}
  }
  window.openLibrary=async()=>{
    const token=++requestId;
    el("#library-error").hidden=true;
    el("#library-catalogue").hidden=false;el("#book-reader").hidden=true;
    try {
      await ensureCatalogue();
      if(token!==requestId || !location.hash.startsWith("#library"))return;
      const id=decodeURIComponent(location.hash.split("/")[1]||"");
      if(!id){renderShelves();return;}
      const book=await api("/library/"+encodeURIComponent(id));
      if(token!==requestId || location.hash!=="#library/"+id)return;
      activeBook=book;
      const progress=readingProgress(book);
      chapter=Number.isInteger(progress.chapter)?Math.max(0,Math.min(book.chapters.length-1,progress.chapter)):0;
      el("#library-catalogue").hidden=true;el("#book-reader").hidden=false;
      renderChapter();window.scrollTo({top:0});
    }catch(exc){if(token===requestId){renderShelves();error(exc.message);}}
  };
  for(const id of ["library-search","library-category","library-era"]) {
    el("#"+id).addEventListener(id==="library-search"?"input":"change",renderShelves);
  }
  el("#chapter-prev").onclick=()=>{
    if(!activeBook||chapter===0)return;
    chapter--;save(activeBook.id,{chapter,complete:!!readingProgress(activeBook).complete,revision:activeBook.revision});renderChapter(true);
  };
  el("#chapter-next").onclick=()=>{
    if(!activeBook)return;
    if(chapter<activeBook.chapters.length-1){chapter++;save(activeBook.id,{chapter,complete:!!readingProgress(activeBook).complete,revision:activeBook.revision});}
    else save(activeBook.id,{chapter,complete:true,revision:activeBook.revision});
    renderChapter(true);
  };
  function changeSize(delta) {
    const sizes=["small","medium","large"], current=el(".reader-paper").dataset.size;
    const size=sizes[Math.max(0,Math.min(2,sizes.indexOf(current)+delta))];
    save("_font",{size});el(".reader-paper").dataset.size=size;
  }
  el("#reader-smaller").onclick=()=>changeSize(-1);
  el("#reader-larger").onclick=()=>changeSize(1);
})();
