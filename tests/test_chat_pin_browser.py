"""Intercepted UI only; these tests do not access or modify a real Twitch chat."""
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import AsyncMock
import pytest
pytest.importorskip('playwright.async_api')
from playwright.async_api import async_playwright
from twitch_bot.chat_pin import ChatPin
from twitch_bot.config import Config
from twitch_bot.errors import UserError


@pytest.fixture
async def pin_browser(tmp_path,monkeypatch):
    monkeypatch.setenv('PIN_BROWSER_PROFILE',str(tmp_path/'profile'))
    async with async_playwright() as runtime:
        options={'headless':True}
        if Path('/usr/bin/chromium').exists():options.update(executable_path='/usr/bin/chromium',args=['--no-sandbox'])
        browser=await runtime.chromium.launch(**options);context=await browser.new_context();page=await context.new_page()
        flags={'wrong':False,'logged_out':False,'clicks':0,'react':False,'row_wrong':False}
        async def route(request):
            body='<button>Войти</button>' if flags['logged_out'] else ''
            await request.fulfill(body=body+'<div data-a-target="chat-input" contenteditable="true">Chat</div><div id="messages"></div><div data-a-target="pinned-message" id="pinned"></div>',content_type='text/html; charset=utf-8')
        await context.route('https://www.twitch.tv/**',route)
        async def send(text):
            await page.evaluate('''({text,wrong,react,row_wrong})=>{
              const row=document.createElement('div');row.setAttribute('data-a-target','chat-line-message');row.textContent=text;
              const id=row_wrong?'other-id':'msg-1';
              if(react) row.__reactFiber$fixture={stateNode:row,memoizedProps:{},return:{memoizedProps:{message:{id}},return:{stateNode:document.getElementById('messages'),memoizedProps:{message:{id:'msg-1'}}}}};
              else row.dataset.id=id;
              const button=document.createElement('button');button.textContent='Закрепить';
              button.onclick=()=>{const pinned=document.getElementById('pinned');if(react) pinned.__reactProps$fixture={message:{id:wrong?'other-id':'msg-1'}};else pinned.dataset.id=wrong?'other-id':'msg-1';pinned.textContent=text;window.pinClicks=(window.pinClicks||0)+1;};
              row.append(button);document.getElementById('messages').append(row);
            }''',{'text':text,'wrong':flags['wrong'],'react':flags['react'],'row_wrong':flags['row_wrong']})
            return 'msg-1'
        api=SimpleNamespace(bot_scopes={'user:write:chat'},send_bot_message=AsyncMock(side_effect=send))
        pin=ChatPin(Config('client','token','streamer'),api);pin.settings();pin.context=context;pin.page=page;pin.start=AsyncMock()
        try:yield pin,flags
        finally:await context.close();await browser.close()


async def test_real_ui_targets_exact_message_id(pin_browser):
    pin,flags=pin_browser
    assert await pin.send_and_pin('Text')=='msg-1'
    pin.api.send_bot_message.assert_awaited_once_with('Text')
    assert await pin.page.evaluate('window.pinClicks')==1


async def test_wrong_pinned_id_is_not_success(pin_browser,monkeypatch):
    import twitch_bot.chat_pin as module
    monkeypatch.setattr(module,'VERIFY_SECONDS',.1)
    pin,flags=pin_browser;flags['wrong']=True
    with pytest.raises(UserError,match='не подтверждено'):await pin.send_and_pin('Text')
    pin.api.send_bot_message.assert_awaited_once()


async def test_logged_out_profile_does_not_send(pin_browser):
    pin,flags=pin_browser;flags['logged_out']=True
    with pytest.raises(UserError,match='нет входа'):await pin.send_and_pin('Text')
    pin.api.send_bot_message.assert_not_awaited()


async def test_component_ids_without_html_attributes(pin_browser):
    pin,flags=pin_browser;flags['react']=True
    assert await pin.send_and_pin('Text')=='msg-1'
    assert pin.stage=='PIN_DONE'


async def test_component_wrong_pinned_id_is_not_success(pin_browser,monkeypatch):
    import twitch_bot.chat_pin as module
    monkeypatch.setattr(module,'VERIFY_SECONDS',.1)
    pin,flags=pin_browser;flags.update(react=True,wrong=True)
    with pytest.raises(UserError,match='stage=PIN_VERIFY'):
        await pin.send_and_pin('Text')


async def test_duplicate_text_and_unrelated_parent_id_never_pin(pin_browser):
    pin,flags=pin_browser;flags.update(react=True,row_wrong=True)
    pin.ui_timeout=.1
    with pytest.raises(UserError,match='stage=MESSAGE_LOOKUP'):
        await pin.send_and_pin('Text')
    assert await pin.page.evaluate('window.pinClicks||0')==0
    pin.api.send_bot_message.assert_awaited_once()


async def test_diagnosis_is_read_only(pin_browser):
    pin,flags=pin_browser
    result=await pin.diagnose()
    assert result['stage']=='CHAT_READY'
    assert result['chat_rows']==0
    pin.api.send_bot_message.assert_not_awaited()


async def test_navigation_timeout_with_ready_chat_can_continue(pin_browser,monkeypatch):
    from playwright.async_api import TimeoutError
    pin,flags=pin_browser
    navigate=pin.page.goto
    async def timed_navigation(*args,**kwargs):
        await navigate(*args,**kwargs)
        raise TimeoutError('navigation wait expired')
    monkeypatch.setattr(pin.page,'goto',timed_navigation)
    assert await pin.send_and_pin('Text')=='msg-1'


async def test_hidden_pin_button_does_not_hide_visible_action(pin_browser):
    pin,flags=pin_browser
    original=pin.api.send_bot_message.side_effect
    async def send(text):
        result=await original(text)
        await pin.page.evaluate('''()=>{
          const hidden=document.createElement('button');hidden.textContent='Закрепить';hidden.style.display='none';
          document.querySelector('[data-id="msg-1"]').prepend(hidden);
        }''')
        return result
    pin.api.send_bot_message.side_effect=send
    assert await pin.send_and_pin('Text')=='msg-1'
    assert await pin.page.evaluate('window.pinClicks')==1


@pytest.mark.parametrize('title_only',[False,True])
async def test_nested_message_id_with_sibling_menu_actions(pin_browser,title_only):
    pin,flags=pin_browser
    pin.tooltip_pin_button=AsyncMock(side_effect=AssertionError('Known menu must not wait for unrelated tooltips'))
    original=pin.api.send_bot_message.side_effect
    async def send(text):
        result=await original(text)
        await pin.page.evaluate('''titleOnly=>{
          const row=document.querySelector('[data-id="msg-1"]');
          row.removeAttribute('data-id');
          const content=document.createElement('span');content.dataset.id='msg-1';content.textContent='Text';
          row.prepend(content);
          const pin=row.querySelector('button');pin.remove();
          const more=document.createElement('button');
          if(titleOnly) more.title='More options';else more.textContent='More options';
          more.onclick=()=>{
            const menu=document.createElement('div');menu.setAttribute('role','menu');
            pin.setAttribute('role','menuitem');menu.append(pin);document.body.append(menu);
          };
          row.append(more);
          // A different message's action must not be clicked.
          const other=document.createElement('button');other.textContent='Закрепить';
          other.onclick=()=>{throw new Error('wrong message')};document.body.append(other);
        }''',title_only)
        return result
    pin.api.send_bot_message.side_effect=send
    assert await pin.send_and_pin('Text')=='msg-1'
    assert await pin.page.evaluate('window.pinClicks')==1


async def test_missing_menu_reports_specific_stage_without_resending(pin_browser):
    pin,flags=pin_browser
    original=pin.api.send_bot_message.side_effect
    async def send(text):
        result=await original(text)
        await pin.page.locator('[data-id="msg-1"] button').evaluate('node=>node.remove()')
        return result
    pin.api.send_bot_message.side_effect=send
    with pytest.raises(UserError,match='stage=PIN_MENU_OPEN'):
        await pin.send_and_pin('Text')
    pin.api.send_bot_message.assert_awaited_once()


@pytest.mark.parametrize('kind',['child_title','tooltip','sibling_tooltip'])
async def test_icon_pin_button_with_owned_label(pin_browser,kind):
    pin,flags=pin_browser
    original=pin.api.send_bot_message.side_effect
    async def send(text):
        result=await original(text)
        await pin.page.evaluate('''kind=>{
          const pin=document.querySelector('[data-id="msg-1"] button');pin.textContent='';
          pin.style.width='32px';pin.style.height='32px';
          if(kind==='child_title') {
            const icon=document.createElement('span');icon.title='Закрепить сообщение';icon.textContent='📌';pin.append(icon);
          } else {
            if(kind==='tooltip') pin.setAttribute('aria-describedby','pin-tip');
            else {const wrapper=document.createElement('span');pin.replaceWith(wrapper);wrapper.append(pin);}
            pin.onmouseenter=()=>{
              const tip=document.createElement('div');tip.id='pin-tip';tip.setAttribute('role','tooltip');
              tip.textContent='Закрепить сообщение';
              if(kind==='tooltip') document.body.append(tip);else pin.parentElement.append(tip);
            };
            pin.onmouseleave=()=>document.getElementById('pin-tip')?.remove();
          }
        }''',kind)
        return result
    pin.api.send_bot_message.side_effect=send
    assert await pin.send_and_pin('Text')=='msg-1'
    assert await pin.page.evaluate('window.pinClicks')==1


async def test_unidentified_icon_never_opens_browser_context_menu(pin_browser):
    pin,flags=pin_browser
    original=pin.api.send_bot_message.side_effect
    async def send(text):
        result=await original(text)
        await pin.page.evaluate('''()=>{
          const button=document.querySelector('[data-id="msg-1"] button');button.textContent='?';
          document.addEventListener('contextmenu',()=>window.contextClicks=(window.contextClicks||0)+1);
        }''')
        return result
    pin.api.send_bot_message.side_effect=send
    with pytest.raises(UserError,match='stage=PIN_MENU_OPEN'):await pin.send_and_pin('Text')
    assert await pin.page.evaluate('window.contextClicks||0')==0
    assert await pin.page.evaluate('window.pinClicks||0')==0
    pin.api.send_bot_message.assert_awaited_once()


async def test_delayed_confirmation_is_handled_and_click_logged(pin_browser,caplog):
    import logging
    caplog.set_level(logging.INFO,logger='twitch_bot.chat_pin')
    pin,flags=pin_browser
    original=pin.api.send_bot_message.side_effect
    async def send(text):
        result=await original(text)
        await pin.page.evaluate('''()=>{
          const pin=document.querySelector('[data-id="msg-1"] button');
          const finish=pin.onclick;
          pin.onclick=()=>setTimeout(()=>{
            const dialog=document.createElement('div');dialog.setAttribute('role','dialog');
            const confirm=document.createElement('button');confirm.textContent='Закрепить';
            confirm.onclick=()=>{finish();dialog.remove()};dialog.append(confirm);document.body.append(dialog);
          },1300);
        }''')
        return result
    pin.api.send_bot_message.side_effect=send
    assert await pin.send_and_pin('Text')=='msg-1'
    assert 'stage=PIN_CLICK' in caplog.text
    assert 'stage=PIN_CLICKED' in caplog.text
    assert 'подтверждение нажато' in caplog.text
    assert await pin.page.evaluate('window.pinClicks')==1
    pin.api.send_bot_message.assert_awaited_once()


async def test_unrecognized_control_reports_labels_without_message_body(pin_browser,caplog):
    pin,flags=pin_browser
    original=pin.api.send_bot_message.side_effect
    async def send(text):
        result=await original(text)
        await pin.page.evaluate('''()=>{
          const button=document.querySelector('[data-id="msg-1"] button');
          button.textContent='?';button.setAttribute('aria-label','Unknown control');
          button.setAttribute('data-a-target','unrecognized-control');
        }''')
        return result
    pin.api.send_bot_message.side_effect=send
    with pytest.raises(UserError,match='stage=PIN_MENU_OPEN'):
        await pin.send_and_pin('PRIVATE_MESSAGE_BODY')
    assert 'button_labels=' in caplog.text
    assert 'Unknown control' in caplog.text
    assert 'unrecognized-control' in caplog.text
    assert 'PRIVATE_MESSAGE_BODY' not in caplog.text
    assert await pin.page.evaluate('window.pinClicks||0')==0


async def test_inspect_existing_message_never_sends_or_clicks(pin_browser):
    pin,flags=pin_browser
    await pin.open_chat()
    await pin.api.send_bot_message.side_effect('Text')
    result=await pin.inspect_pin('msg-1')
    assert result['recognized_pin_buttons']==1
    assert result['button_labels'][0]['enabled']
    pin.api.send_bot_message.assert_not_awaited()
    assert await pin.page.evaluate('window.pinClicks||0')==0


@pytest.mark.parametrize('label',['Закрепить это сообщение','Закрепить это сообщение kbiibiiisi_bot','Pin this message kbiibiiisi_bot'])
async def test_pin_toolbar_beside_inner_chat_row(pin_browser,label):
    pin,flags=pin_browser
    original=pin.api.send_bot_message.side_effect
    async def send(text):
        result=await original(text)
        await pin.page.evaluate('''label=>{
          const inner=document.querySelector('[data-id="msg-1"]');
          const outer=document.createElement('div');outer.className='chat-line__message';
          inner.replaceWith(outer);outer.append(inner);
          const toolbar=document.createElement('div');
          const button=inner.querySelector('button');button.textContent='';
          button.setAttribute('aria-label',label);
          button.style.width='32px';button.style.height='32px';
          toolbar.append(button);outer.append(toolbar);
          toolbar.style.display='none';
          outer.onmouseenter=()=>toolbar.style.display='block';
          outer.onmouseleave=()=>toolbar.style.display='none';
        }''',label)
        return result
    pin.api.send_bot_message.side_effect=send
    assert await pin.send_and_pin('Text')=='msg-1'
    assert await pin.page.evaluate('window.pinClicks')==1


async def test_warmed_chat_is_reused_without_navigation_or_early_post(pin_browser,monkeypatch):
    pin,flags=pin_browser
    pin.profile.mkdir(parents=True,exist_ok=True)
    await pin.warmup()
    pin.api.send_bot_message.assert_not_awaited()
    navigation=AsyncMock(wraps=pin.page.goto)
    monkeypatch.setattr(pin.page,'goto',navigation)
    assert await pin.send_and_pin('Text')=='msg-1'
    navigation.assert_not_awaited()
    pin.api.send_bot_message.assert_awaited_once_with('Text')
    assert pin.stage=='PIN_DONE'


async def test_menu_without_pin_falls_back_to_owned_toolbar_tooltip(pin_browser):
    pin,flags=pin_browser
    original=pin.api.send_bot_message.side_effect
    async def send(text):
        result=await original(text)
        await pin.page.evaluate('''()=>{
          const row=document.querySelector('[data-id="msg-1"]'),pin=row.querySelector('button');
          pin.textContent='';pin.style.width='32px';pin.style.height='32px';
          pin.setAttribute('aria-describedby','pin-tip');
          pin.onmouseenter=()=>{
            const tip=document.createElement('div');tip.id='pin-tip';tip.setAttribute('role','tooltip');
            tip.textContent='Закрепить сообщение';document.body.append(tip);
          };
          pin.onmouseleave=()=>document.getElementById('pin-tip')?.remove();
          const more=document.createElement('button');more.textContent='More options';
          more.onclick=()=>{
            const menu=document.createElement('div');menu.setAttribute('role','menu');
            menu.textContent='No pin action in this layout';document.body.append(menu);
          };
          row.append(more);
          document.addEventListener('keydown',event=>{if(event.key==='Escape')document.querySelector('[role="menu"]')?.remove()});
        }''')
        return result
    pin.api.send_bot_message.side_effect=send
    assert await pin.send_and_pin('Text')=='msg-1'
    pin.api.send_bot_message.assert_awaited_once_with('Text')
    assert await pin.page.evaluate('window.pinClicks')==1
