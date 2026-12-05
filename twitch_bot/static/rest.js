"use strict";
(() => {
  const el=s=>document.querySelector(s),R=RestState;
  let catalogue=null,season=1,episode=1,playing=null,player=null,loadId=0,playId=0,ytPromise=null;
  const files=new Map(),audioFiles=new Map(),objectUrls=new Set();
  const key=()=>"mlp-rest:"+state.channel;
  const saved=()=>{try{return R.read(localStorage.getItem(key()));}catch{return {};}};
  function save(value){try{localStorage.setItem(key(),JSON.stringify(value));}catch{}}
  const episodeKey=(s=season,e=episode)=>s+"-"+e;
  const currentRow=()=>catalogue?.seasons.find(s=>s.number===season)?.episodes[episode-1];
  function sources(row,s=season){return R.variants(row?.sources||(row?.source?[{...row.source,id:'default'}]:[]),saved().links?.[episodeKey(s,row.number)],files.get(episodeKey(s,row.number)));}
  function tracks(row,s=season){return R.variants(row?.audio_tracks,audioFiles.get(episodeKey(s,row.number)));}
  function sourceFor(row,s=season,preferred=saved().voice){const list=sources(row,s);return list.find(x=>x.id===preferred)||list[0];}
  function youtubeSource(raw){
    const url=new URL(raw);if(url.protocol!=="https:"||url.username||url.password)throw Error("Используй HTTPS-ссылку на YouTube.");
    let id='';if(url.hostname==='youtu.be')id=url.pathname.slice(1);else if(['www.youtube.com','youtube.com','www.youtube-nocookie.com'].includes(url.hostname))id=url.searchParams.get('v')||url.pathname.match(/^\/(?:embed|shorts)\/([\w-]+)/)?.[1]||'';
    if(!/^[\w-]{11}$/.test(id))throw Error("Нужна ссылка на конкретное видео YouTube.");
    return {kind:'youtube',url:'https://www.youtube-nocookie.com/embed/'+id};
  }
  function fail(message){el('#rest-error').textContent=message;el('#rest-error').hidden=false;}
  function choose(s,e){season=s;episode=e;const value=saved();value.season=s;value.episode=e;save(value);render();}
  function option(select,value,label){const o=document.createElement('option');o.value=value;o.textContent=label;select.append(o);}
  function render(){
    if(!catalogue)return;
    el('#rest-season').value=String(season);const current=catalogue.seasons[season-1];
    el('#rest-season-title').textContent='Сезон '+season;
    el('#rest-available').textContent=current.episodes.length+' серий · подключено '+current.episodes.filter(row=>sources(row).length).length;
    el('#rest-selected-label').textContent='Сезон '+season+', серия '+episode;
    el('#rest-episode-list').replaceChildren();
    for(const row of current.episodes){
      const button=document.createElement('button');button.type='button';button.className='rest-episode';button.classList.toggle('selected',row.number===episode);
      for(const [tag,value] of [['span',String(row.number).padStart(2,'0')],['strong',row.title],['small',sources(row).length?'▶ Смотреть · '+sources(row).length+' озв.':'Нет подключённого видео']]){const node=document.createElement(tag);node.textContent=value;button.append(node);}
      button.onclick=()=>{choose(season,row.number);const source=sourceFor(row);if(source)play(source,{season,episode,kind:'episode'});else fail('Эта серия ещё не подключена. Добавь видео или ссылку.');};el('#rest-episode-list').append(button);
    }
    const list=sources(currentRow()),voice=el('#rest-voice');voice.replaceChildren();
    for(const source of list)option(voice,source.id,source.label);
    if(!list.length)option(voice,'','Озвучки не подключены');
    voice.value=playing?.season===season&&playing?.episode===episode?playing.source.id:(sourceFor(currentRow())?.id||'');voice.disabled=list.length<2;
    const audio=el('#rest-audio');audio.replaceChildren();option(audio,'embedded','Звук выбранного видео');
    for(const track of tracks(currentRow()))option(audio,track.id,track.label);
    audio.value=playing?.kind==='episode'&&playing.season===season&&playing.episode===episode?playing.audioId||'embedded':'embedded';
    audio.disabled=!playing||playing.kind!=='episode'||playing.source.kind!=='video'||playing.season!==season||playing.episode!==episode||!tracks(currentRow()).length;
    const watch=saved().lastWatch;el('#rest-resume').hidden=!watch;
    if(watch)el('#rest-resume').textContent='Продолжить: '+(watch.kind==='playlist'?'плейлист':'сезон '+watch.season+', серия '+watch.episode)+' · '+format(watch.seconds);
  }
  function format(time){time=Math.floor(R.seconds(time));return Math.floor(time/60)+':'+String(time%60).padStart(2,'0');}
  function remember(){
    if(!playing)return;
    const video=el('#rest-screen video');let seconds=playing.seconds||0;
    if(video&&Number.isFinite(video.currentTime)&&video.readyState>=1)seconds=video.currentTime;
    if(playing.ytReady&&player?.getCurrentTime){const value=player.getCurrentTime();if(Number.isFinite(value)&&(!playing.pendingSeek||value>0||playing.seconds===0)){seconds=value;playing.pendingSeek=false;}const info=player.getVideoData?.();if(info?.video_id)playing.videoId=info.video_id;const index=player.getPlaylistIndex?.();if(Number.isInteger(index)&&index>=0)playing.index=index;}
    playing.seconds=R.seconds(seconds);
    const value=saved();value.positions={...(value.positions||{}),[playing.key]:playing.seconds};
    value.lastWatch={kind:playing.kind,season:playing.season,episode:playing.episode,sourceId:playing.source.id,audioId:playing.audioId||'embedded',seconds:playing.seconds,videoId:playing.videoId,list:playing.list,index:playing.index};save(value);
  }
  function stopAudio(){const audio=el('#rest-screen audio');if(audio){audio.pause();audio.remove();}}
  function stop(){remember();playId++;stopAudio();const video=el('#rest-screen video');if(video)video.pause();if(player){try{player.destroy();}catch{}player=null;}el('#rest-screen').replaceChildren();playing=null;}
  function youtubeAPI(){
    if(window.YT?.Player)return Promise.resolve(window.YT);
    if(!ytPromise)ytPromise=new Promise((resolve,reject)=>{
      const previous=window.onYouTubeIframeAPIReady;
      const timer=setTimeout(()=>{ytPromise=null;reject(Error('YouTube API не загрузился.'));},15000);
      window.onYouTubeIframeAPIReady=()=>{clearTimeout(timer);previous?.();resolve(window.YT);};
      const script=document.createElement('script');script.src='https://www.youtube.com/iframe_api';script.onerror=()=>{clearTimeout(timer);ytPromise=null;reject(Error('YouTube API недоступен.'));};document.head.append(script);
    });return ytPromise;
  }
  function externalLink(source){
    const node=el('#rest-external');node.hidden=!!source.local||source.url.startsWith('/');
    if(!node.hidden){if(source.kind==='youtube'){const original=new URL(source.url),link=new URL('https://www.youtube.com/watch');link.searchParams.set('v',original.pathname.split('/').pop());if(playing.list)link.searchParams.set('list',playing.list);node.href=link.href;}else node.href=source.url;}
  }
  async function play(source,watch,{time,autoplay=false,audioId}={}){
    const previous=saved().lastWatch;stop();const token=playId;el('#rest-error').hidden=true;
    const id=watch.kind==='playlist'?'playlist':episodeKey(watch.season,watch.episode);
    playing={...watch,source,key:id,seconds:R.seconds(time??R.position(saved(),id)),audioId:audioId||watch.audioId||(previous?.kind==='episode'&&previous.season===watch.season&&previous.episode===watch.episode?previous.audioId:'embedded')||'embedded',ytReady:false,pendingSeek:true};
    el('#rest-playing-title').textContent=watch.kind==='playlist'?'Присланный плейлист MLP':'Сезон '+watch.season+' · Серия '+watch.episode;
    el('#rest-source-label').textContent=source.label||'ПЛЕЕР ИСТОЧНИКА';externalLink(source);remember();render();
    if(source.kind==='youtube'){
      try{
        const YT=await youtubeAPI();if(token!==playId)return;
        const host=document.createElement('div');el('#rest-screen').append(host);
        const videoId=watch.videoId||new URL(source.url).pathname.split('/').pop();
        player=new YT.Player(host,{host:'https://www.youtube-nocookie.com',videoId,width:'100%',height:'100%',
          playerVars:{origin:location.origin,playsinline:1,start:Math.floor(playing.seconds),...(watch.list?{list:watch.list,listType:'playlist'}:{})},
          events:{onReady:event=>{
            if(token!==playId)return;
            if(watch.list)event.target.cuePlaylist({listType:'playlist',list:watch.list,index:watch.index||0,startSeconds:playing.seconds});
            else event.target.seekTo(playing.seconds,true);
            if(autoplay)event.target.playVideo();
          },onStateChange:event=>{if(token!==playId)return;if([0,1,2,5].includes(event.data))playing.ytReady=true;remember();if(event.data===YT.PlayerState.ENDED&&watch.kind!=='playlist')nextEpisode();},
          onError:()=>{if(token===playId)fail('YouTube не воспроизвёл видео. Используй «Открыть источник» или другую подключённую версию.');}}});
      }catch(error){
        if(token!==playId)return;
        const frame=document.createElement('iframe'),url=new URL(source.url);url.searchParams.set('start',String(Math.floor(playing.seconds)));if(watch.list)url.searchParams.set('list',watch.list);
        frame.src=url.href;frame.title='MLP';frame.allowFullscreen=true;frame.referrerPolicy='strict-origin-when-cross-origin';el('#rest-screen').append(frame);
        fail('Плеер YouTube открыт без API. Точное сохранение позиции недоступно до подключения API.');
      }
    }else{
      const video=document.createElement('video');video.controls=true;video.preload='metadata';video.src=source.url;
      video.onloadedmetadata=()=>{if(token!==playId)return;video.currentTime=Number.isFinite(video.duration)&&playing.seconds>=video.duration-1?0:playing.seconds;setAudio(playing.audioId);if(autoplay)video.play().catch(()=>{});};
      video.ontimeupdate=()=>{if(token!==playId)return;remember();syncAudio();};video.onpause=()=>{if(token!==playId)return;el('#rest-screen audio')?.pause();remember();};video.onplay=()=>{if(token!==playId)return;const audio=el('#rest-screen audio');if(audio){syncAudio(true);audio.play().catch(()=>{video.pause();fail('Нажми воспроизведение аудиодорожки, затем продолжи видео.');});}};
      video.onseeked=()=>{if(token!==playId)return;syncAudio(true);remember();};video.onvolumechange=()=>{if(el('#rest-screen audio')&&!video.muted)video.muted=true;};video.onratechange=()=>{const audio=el('#rest-screen audio');if(audio)audio.playbackRate=video.playbackRate;};
      video.onended=()=>{if(token!==playId)return;remember();nextEpisode();};video.onerror=()=>{if(token===playId)fail('Видео не удалось воспроизвести. Проверь файл или выбери другую версию.');};el('#rest-screen').append(video);
    }
  }
  function setAudio(id){
    stopAudio();const video=el('#rest-screen video');if(!video||!playing)return;
    playing.audioId=id;video.muted=false;
    if(id!=='embedded'){
      const row=catalogue.seasons[playing.season-1].episodes[playing.episode-1],track=tracks(row,playing.season).find(t=>t.id===id);
      if(!track){playing.audioId='embedded';render();return;}
      const audio=document.createElement('audio');audio.controls=true;audio.src=track.url;audio.setAttribute('aria-label','Громкость выбранной аудиодорожки');video.muted=true;
      audio.onloadedmetadata=()=>{if(audio!==el('#rest-screen audio'))return;syncAudio(true);if(!video.paused)audio.play().catch(()=>video.pause());};
      audio.onpause=()=>{if(audio===el('#rest-screen audio')&&!video.paused)video.pause();};audio.onplay=()=>{if(audio===el('#rest-screen audio')&&video.paused)video.play().catch(()=>audio.pause());};audio.onseeked=()=>{if(audio===el('#rest-screen audio')&&Math.abs(audio.currentTime-video.currentTime)>.35)video.currentTime=audio.currentTime;};
      audio.onerror=()=>{if(audio!==el('#rest-screen audio'))return;video.pause();fail('Аудиодорожка недоступна. Выбери другую дорожку или звук видео.');};el('#rest-screen').append(audio);
    }
    remember();render();
  }
  function syncAudio(force=false){const video=el('#rest-screen video'),audio=el('#rest-screen audio');if(video&&audio&&audio.readyState>=1){if(force||Math.abs(audio.currentTime-video.currentTime)>.35)audio.currentTime=video.currentTime;audio.playbackRate=video.playbackRate;}}
  function nextEpisode(){
    if(!el('#rest-autoplay').checked||!playing||playing.kind!=='episode')return;
    let s=playing.season,e=playing.episode+1;if(e>catalogue.seasons[s-1].episodes.length){s++;e=1;}if(s>9)return;choose(s,e);
    const source=sourceFor(currentRow());if(source)play(source,{kind:'episode',season:s,episode:e},{time:0,autoplay:true});else fail('Следующая серия не подключена.');
  }
  window.openRest=async()=>{
    const token=++loadId;if(catalogue){render();return;}
    try{const result=await api('/rest');if(token!==loadId)return;catalogue=result;
      for(const row of result.seasons)option(el('#rest-season'),String(row.number),'Сезон '+row.number);
      const value=saved();season=Number.isInteger(value.season)&&value.season>=1&&value.season<=9?value.season:1;episode=Number.isInteger(value.episode)?Math.max(1,Math.min(value.episode,result.seasons[season-1].episodes.length)):1;
      render();if(result.unavailable)fail('Некоторые подключённые видео или дорожки недоступны.');
    }catch(error){fail(error.message);}
  };
  window.pauseRest=()=>{remember();el('#rest-screen video')?.pause();el('#rest-screen audio')?.pause();try{player?.pauseVideo?.();}catch{}const frame=el('#rest-screen iframe');if(frame&&!player){frame.remove();}};
  el('#rest-resume').onclick=()=>{
    const watch=saved().lastWatch;if(!watch||!catalogue)return;
    if(watch.kind==='playlist'){const source=youtubeSource(catalogue.playlist_url);play(source,{...watch,list:new URL(catalogue.playlist_url).searchParams.get('list')},{time:watch.seconds});return;}
    if(!Number.isInteger(watch.season)||!Number.isInteger(watch.episode)||!catalogue.seasons[watch.season-1]?.episodes[watch.episode-1])return;
    choose(watch.season,watch.episode);const source=sourceFor(currentRow(),season,watch.sourceId);
    if(source)play(source,watch,{time:watch.seconds});else fail('Для продолжения выбери ранее открытый локальный файл или подключи источник этой серии.');
  };
  el('#rest-voice').onchange=()=>{const source=sources(currentRow()).find(x=>x.id===el('#rest-voice').value);if(!source)return;remember();const same=playing?.kind==='episode'&&playing.season===season&&playing.episode===episode;
    const time=same?playing.seconds:R.position(saved(),episodeKey()),autoplay=same&&((el('#rest-screen video')&&!el('#rest-screen video').paused)||player?.getPlayerState?.()===1);
    const value=saved();value.voice=source.id;save(value);play(source,{kind:'episode',season,episode},{time,autoplay,audioId:'embedded'});};
  el('#rest-audio').onchange=()=>setAudio(el('#rest-audio').value);
  el('#rest-season').onchange=()=>{stop();choose(Number(el('#rest-season').value),1);el('#rest-playing-title').textContent='Выбери серию сезона '+season;};
  el('#rest-playlist').onclick=()=>{if(catalogue)play(youtubeSource(catalogue.playlist_url),{kind:'playlist',list:new URL(catalogue.playlist_url).searchParams.get('list')});};
  el('#rest-url-form').onsubmit=event=>{event.preventDefault();try{const id=el('#rest-bind-voice').value,source={...youtubeSource(el('#rest-url').value.trim()),id,...R.presets[id]};const value=saved();value.links={...(value.links||{}),[episodeKey()]:R.variants(value.links?.[episodeKey()],source)};save(value);play(source,{kind:'episode',season,episode});}catch(error){fail(error.message);}};
  el('#rest-files').onchange=()=>{
    if(!catalogue){fail('Дождись загрузки каталога.');return;}
    const list=[...el('#rest-files').files];let matched=0;
    for(const file of list){const info=R.fileIdentity(file.name,el('#rest-bind-voice').value),s=info.season||season,e=info.episode||episode;
      if(!catalogue.seasons[s-1]?.episodes[e-1]||(!info.season&&list.length>1))continue;
      const isAudio=/\.(mp3|m4a|aac|ogg|wav|opus)$/i.test(file.name),map=isAudio?audioFiles:files,id=episodeKey(s,e),old=map.get(id)?.find(x=>x.id===info.id);
      if(old){URL.revokeObjectURL(old.url);objectUrls.delete(old.url);}const url=URL.createObjectURL(file);objectUrls.add(url);
      map.set(id,R.variants(map.get(id),{id:info.id,label:info.label,language:info.language,kind:isAudio?'audio':'video',url,local:true}));matched++;
    }
    const source=sourceFor(currentRow());if(source)play(source,{kind:'episode',season,episode});else render();
    if(!matched)fail('Назови файлы S01E01.ru-karusel.mp4, S01E01.en.mp4 или выбери один файл для текущей серии.');el('#rest-files').value='';
  };
  setInterval(()=>{if(playing&&!document.hidden&&!el('#rest').hidden)remember();},1000);
  window.addEventListener('pagehide',remember);window.addEventListener('beforeunload',remember);
  document.addEventListener('visibilitychange',()=>{if(document.hidden)window.pauseRest();});
})();
