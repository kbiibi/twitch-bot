const {test}=require('node:test'),assert=require('node:assert/strict');
const R=require('../twitch_bot/static/rest-state.js');
test('corrupt browser state is recoverable',()=>{for(const raw of ['null','[]','broken','42'])assert.deepEqual(R.read(raw),{});});
test('resume uses precise per episode time with validation',()=>{assert.equal(R.position({positions:{'1-2':75.43}},'1-2'),75.43);for(const value of [-1,Infinity,'50',NaN])assert.equal(R.position({positions:{'1-2':value}},'1-2'),0);});
test('legacy saved links migrate into a real single variant',()=>{const rows=R.variants({kind:'youtube',url:'https://www.youtube-nocookie.com/embed/xfDOoxNICVM'});assert.equal(rows.length,1);assert.equal(rows[0].id,'default');});
test('source override is specific to a dub and does not remove other dubs',()=>{const rows=R.variants([{id:'en',kind:'video',url:'/english'},{id:'ru',kind:'video',url:'/old'}],[{id:'ru',kind:'video',url:'blob:replacement'}]);assert.equal(rows.length,2);assert.equal(rows.find(r=>r.id==='ru').url,'blob:replacement');});
test('voice is inferred only from explicit file naming or user label',()=>{assert.equal(R.fileIdentity('S01E01.ru-karusel.mp4').id,'ru-karusel');assert.equal(R.fileIdentity('1x02.en.mp4').language,'en');assert.equal(R.fileIdentity('S03E04.mp4').language,'und');assert.equal(R.fileIdentity('video.mp4','ru-karusel').id,'ru-karusel');});
