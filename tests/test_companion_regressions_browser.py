"""Companion movement and playback regressions exercised through the real panel."""
import pytest
from test_desktop_pony_browser import desktop_pony, gallery


async def fake_audio_devices(page):
    await page.evaluate('''() => {
        window.voiceBuffers=[];window.voiceUtterances=[];window.voiceCancelled=0;window.audioLocked=false;
        class Context {
            constructor(){this.state=window.audioLocked?'suspended':'running';this.sampleRate=8000;this.destination={};}
            resume(){if(window.audioLocked)return Promise.reject(new DOMException('blocked','NotAllowedError'));this.state='running';return Promise.resolve();}
            createBuffer(channels,length,rate){const data=new Float32Array(length).fill(.02);return {numberOfChannels:channels,duration:length/rate,getChannelData:()=>data};}
            decodeAudioData(){return Promise.resolve(this.createBuffer(1,40000,8000));}
            createGain(){return {gain:{value:1},connect(){},disconnect(){}};}
            createBufferSource(){
                const node={connect(){},disconnect(){},start(){this.started=true;this.timer=setTimeout(()=>{this.finished=true;this.onended?.();},this.buffer.duration*1000);},stop(){this.stopped=true;clearTimeout(this.timer);}};
                window.voiceBuffers.push(node);return node;
            }
        }
        window.AudioContext=Context;
        window.SpeechSynthesisUtterance=class {constructor(text){this.text=text;}};
        Object.defineProperty(window,'speechSynthesis',{configurable:true,value:{
            getVoices:()=>[{name:'Microsoft Aria',lang:'en-US'}],
            speak(utterance){this.current=utterance;window.voiceUtterances.push(utterance);utterance.onstart?.();
                this.timer=setTimeout(()=>utterance.onend?.(),5000);},
            cancel(){window.voiceCancelled++;clearTimeout(this.timer);}
        }});
    }''')


async def listen(page,pet,name,variant=None):
    pane=await gallery(page,pet,variant)
    await pane.locator('#companion-phrase').select_option(name)
    await pane.get_by_role('button',name='Прослушать реплику',exact=True).click()
    await pane.wait_for(state='hidden')
    await page.wait_for_function("()=>document.querySelector('#pixel-companion').dataset.audioStatus==='playing'")


async def test_original_audio_is_not_cut_off_when_short_text_expires(desktop_pony):
    page,pet=desktop_pony;await fake_audio_devices(page)
    await page.clock.install();await page.clock.pause_at(await page.evaluate('Date.now()')+100)
    await listen(page,pet,'Soundboard #17')
    assert await pet.locator('.companion-speech').get_attribute('data-audio-kind')=='original'
    await page.clock.run_for(3000)
    assert await pet.locator('.companion-speech').is_visible()
    assert await page.evaluate('window.voiceBuffers[0].started&&!window.voiceBuffers[0].stopped')
    await page.clock.run_for(2600)
    assert await page.evaluate('window.voiceBuffers[0].finished')
    assert await pet.locator('.companion-speech').is_hidden()


async def test_only_original_speech_remains_and_model_switch_cancels_old_voice(desktop_pony):
    page,pet=desktop_pony;await fake_audio_devices(page)
    await page.clock.install();await page.clock.pause_at(await page.evaluate('Date.now()')+100)
    await listen(page,pet,'Soundboard #17')
    pane=await gallery(page,pet,'flutterbat')
    assert await page.evaluate('window.voiceBuffers[0].stopped')
    assert await pet.locator('.companion-speech').is_hidden()
    for character,variant,count in [('fluttershy','adult',26),('fluttershy','filly',0),
            ('fluttershy','flutterbat',0),('twilight','twilight',26),
            ('twilight','twilight_filly',1),('twilight','twilight_princess',0)]:
        await pane.locator('#companion-character').select_option(character)
        await pane.locator('[data-variant="'+variant+'"]').click()
        assert await pane.locator('#companion-phrase option').count()==count
        if not count:assert await pane.get_by_role('button',name='Прослушать реплику',exact=True).is_hidden()
        else:assert await pane.get_by_role('button',name='Прослушать реплику',exact=True).is_visible()
        assert await pet.get_by_role('checkbox',name='Резервная озвучка',exact=True).count()==0
    # Explicit source behavior captions also must not bypass the recording filter.
    await pane.locator('[data-variant="twilight"]').click()
    await pane.locator('#companion-behavior').select_option('truck_twilight2')
    await pane.get_by_role('button',name='Показать анимацию',exact=True).click()
    assert await pet.locator('.companion-speech').is_hidden()
    assert await page.evaluate('window.voiceUtterances.length')==0
    assert await page.evaluate('window.voiceBuffers.length')==1


async def test_blocked_audio_can_be_retried_by_clicking_and_volume_is_saved(desktop_pony):
    page,pet=desktop_pony;await fake_audio_devices(page)
    await page.evaluate('window.audioLocked=true')
    pane=await gallery(page,pet)
    await pane.locator('#companion-volume').fill('73')
    await pane.locator('#companion-phrase').select_option('Soundboard #17')
    await pane.get_by_role('button',name='Прослушать реплику',exact=True).click()
    await page.wait_for_function("()=>document.querySelector('#pixel-companion').dataset.audioStatus==='blocked'")
    retry=pet.get_by_role('button',name='Повторить звук',exact=True);assert await retry.is_visible()
    await page.evaluate('window.audioLocked=false')
    await retry.click()
    await page.wait_for_function("()=>document.querySelector('#pixel-companion').dataset.audioStatus==='playing'")
    assert await retry.is_hidden()
    assert await page.evaluate("JSON.parse(localStorage.getItem('fluttershy-companion:v1:preview')).voiceVolume")==.73


async def test_large_gallop_on_phone_fits_at_native_scale_and_keeps_preference(desktop_pony):
    page,pet=desktop_pony
    await page.set_viewport_size({'width':320,'height':640})
    pane=await gallery(page,pet,'adult')
    await pane.get_by_role('button',name='Готово',exact=True).click()
    from test_desktop_pony_browser import pet_menu
    await pet_menu(pet,'Изменить размер')
    pane=await gallery(page,pet)
    await pane.locator('#companion-behavior').select_option('gallop')
    await pane.get_by_role('button',name='Показать анимацию',exact=True).click()
    image=pet.locator('.companion-handle img');await image.evaluate('im=>im.decode()')
    assert await pet.get_attribute('data-size')=='1',await pet.evaluate("n=>({state:{...n.dataset},src:n.querySelector('.companion-handle img').src,width:innerWidth})")
    assert await pet.get_attribute('data-preferred-size')=='2'
    assert await image.evaluate('im=>im.getBoundingClientRect().width===im.naturalWidth')
    rect=await image.bounding_box();assert rect['x']>=0 and rect['x']+rect['width']<=320


async def test_gallop_does_not_stick_or_jump_at_left_edge(desktop_pony):
    page,pet=desktop_pony
    await page.evaluate('''() => {
        const key='fluttershy-companion:v1:preview',value=JSON.parse(localStorage.getItem(key));
        Object.assign(value,{x:40,y:400,mode:'stay',navigation:false});localStorage.setItem(key,JSON.stringify(value));
    }''')
    await page.reload();await pet.wait_for(state='visible')
    await page.wait_for_function("()=>document.querySelector('#pixel-companion').dataset.catalogue==='ready'")
    await page.emulate_media(reduced_motion='no-preference')
    await page.clock.install();await page.clock.pause_at(await page.evaluate('Date.now()')+100)
    pane=await gallery(page,pet,'adult')
    await pane.locator('#companion-behavior').select_option('gallop')
    await page.evaluate('Math.random=()=>0.9')
    await pane.get_by_role('button',name='Показать анимацию',exact=True).click()
    await page.evaluate('''() => {
        document.dispatchEvent(new PointerEvent('pointermove',{clientX:100,clientY:457,bubbles:true,pointerType:'mouse'}));
        window.edgeFrames=[];
        function sample(){const node=document.querySelector('#pixel-companion'),r=node.getBoundingClientRect();
            window.edgeFrames.push({x:r.x,y:r.y,facing:node.dataset.facing});requestAnimationFrame(sample);}
        sample();
    }''')
    await page.clock.run_for(3000)
    frames=await page.evaluate('window.edgeFrames')
    jumps=[abs(b['x']-a['x']) for a,b in zip(frames,frames[1:])]
    turns=sum(a['facing']!=b['facing'] for a,b in zip(frames,frames[1:]))
    assert jumps and max(jumps)<=10,{'max_jump':max(jumps),'turns':turns}
    assert turns<10,{'turns':turns,'positions':[p['x'] for p in frames[-15:]]}
    assert max(p['x'] for p in frames)>75,'The pony never escaped the left edge'
