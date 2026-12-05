/* Pure validation and selection helpers shared by the player and its tests. */
(function(root,factory){const value=factory();if(typeof module==='object'&&module.exports)module.exports=value;else root.RestState=value;})(globalThis,function(){
  const presets={default:{label:'Исходная озвучка',language:'und'},'ru-karusel':{label:'Русский · Карусель',language:'ru'},'ru-dub':{label:'Русский · другая озвучка',language:'ru'},'en-original':{label:'English · Original',language:'en'}};
  const seconds=value=>Number.isFinite(value)&&value>=0?Math.min(value,604800):0;
  function read(raw){try{const value=JSON.parse(raw||'{}');return value&&typeof value==='object'&&!Array.isArray(value)?value:{};}catch{return {};}}
  function position(state,id){return seconds(state.positions?.[id]);}
  function variants(...groups){const rows=new Map();for(const group of groups){for(const row of Array.isArray(group)?group:group?[group]:[]){if(row&&['video','youtube','audio'].includes(row.kind)&&typeof row.url==='string')rows.set(row.id||'default',{...row,id:row.id||'default',label:row.label||presets.default.label});}}return [...rows.values()];}
  function fileIdentity(name,fallback='default'){
    const match=name.match(/s(\d{1,2})e(\d{1,2})|(\d{1,2})x(\d{1,2})/i);
    const suffix=match?name.slice(match.index+match[0].length).replace(/^[-_. ]+/,'').replace(/\.[^.]+$/,'').toLowerCase():'';
    const aliases={ru:'ru-dub',rus:'ru-dub',karusel:'ru-karusel','карусель':'ru-karusel',en:'en-original',eng:'en-original',english:'en-original'};
    const id=aliases[suffix]|| (presets[suffix]?suffix:fallback);
    return {season:match?Number(match[1]||match[3]):null,episode:match?Number(match[2]||match[4]):null,id,...(presets[id]||presets.default)};
  }
  return {presets,seconds,read,position,variants,fileIdentity};
});
