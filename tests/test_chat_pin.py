from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from twitch_bot.config import Config
from twitch_bot.custom_commands import CommandStore,DEFAULT_PIN_TEXT,RESERVED
from twitch_bot.service import CommandService,HELP
from twitch_bot.helix import Helix
from twitch_bot.chat_pin import ChatPin,validate_text
from twitch_bot.errors import UserError,InputError


async def test_bare_command_posts_saved_text_once_and_audits(tmp_path):
    pinner=SimpleNamespace(send_and_pin=AsyncMock(return_value='msg-1'))
    with CommandStore(tmp_path/'db.sqlite3') as store:
        service=CommandService(store=store,pinner=pinner)
        assert await service.execute('!закреп',actor_id='1',can_manage=True)==[]
        pinner.send_and_pin.assert_awaited_once_with(DEFAULT_PIN_TEXT)
        assert store.audit_entries()['entries'][0]['status']=='success'
        assert store.response('закреп')==DEFAULT_PIN_TEXT
        store.edit_command('закреп','Новый текст https://example.org')
        await service.execute('!закреп',actor_id='1',can_manage=True)
        pinner.send_and_pin.assert_awaited_with('Новый текст https://example.org')
        store.edit_command('закреп','')
        assert store.response('закреп')==DEFAULT_PIN_TEXT
    assert 'закреп' in RESERVED and '!закреп' in HELP


async def test_viewers_bad_syntax_and_disabled_command_never_post(tmp_path):
    pinner=SimpleNamespace(send_and_pin=AsyncMock())
    with CommandStore(tmp_path/'db') as store:
        service=CommandService(store=store,pinner=pinner)
        assert await service.execute('!закреп',actor_id='viewer')==[]
        with pytest.raises(InputError):await service.execute('!закреп extra',actor_id='mod',can_manage=True)
        store.set_command_enabled('закреп',False)
        assert await service.execute('!закреп',actor_id='mod',can_manage=True)==[]
        pinner.send_and_pin.assert_not_awaited()


async def test_api_posts_as_bot_and_returns_confirmed_id():
    api=Helix(Config('client','bot-token','streamer'),None,{'user_id':'9','scopes':['user:write:chat']})
    api.channel_id='42';api.request=AsyncMock(return_value={'data':[{'is_sent':True,'message_id':'msg-1'}]})
    assert await api.send_bot_message(DEFAULT_PIN_TEXT)=='msg-1'
    api.request.assert_awaited_once_with('POST','/chat/messages',body={'broadcaster_id':'42','sender_id':'9','message':DEFAULT_PIN_TEXT})


@pytest.mark.parametrize('data',[[],[{'is_sent':False,'message_id':'x'}],[{'is_sent':True}],[{'is_sent':True,'message_id':12}]])
async def test_unconfirmed_messages_are_not_pin_targets(data):
    api=Helix(Config('client','bot-token','streamer'),None,{'user_id':'9','scopes':['user:write:chat']})
    api.channel_id='42';api.request=AsyncMock(return_value={'data':data})
    with pytest.raises(UserError):await api.send_bot_message('Text')


async def test_missing_scope_does_not_open_browser_or_send():
    api=SimpleNamespace(bot_scopes=set(),send_bot_message=AsyncMock())
    pin=ChatPin(Config('client','token','streamer'),api);pin.start=AsyncMock()
    with pytest.raises(UserError,match='user:write:chat'):await pin.send_and_pin('Text')
    pin.start.assert_not_awaited();api.send_bot_message.assert_not_awaited()


async def test_failed_pin_never_reposts_or_claims_success():
    api=SimpleNamespace(bot_scopes={'user:write:chat'},send_bot_message=AsyncMock(return_value='msg-1'))
    pin=ChatPin(Config('client','token','streamer'),api);pin.start=AsyncMock();pin.open_chat=AsyncMock();pin.pin_id=AsyncMock(side_effect=RuntimeError('SECRET'))
    with pytest.raises(UserError,match='Сообщение отправлено') as error:await pin.send_and_pin('Text')
    assert 'SECRET' not in str(error.value)
    api.send_bot_message.assert_awaited_once_with('Text');pin.pin_id.assert_awaited_once_with('msg-1')


@pytest.mark.parametrize('text',['','x'*451,'/ban viewer','.ban viewer','one\ntwo','a\x00b','!выкл'])
def test_invalid_stored_text(text):
    with pytest.raises(InputError):validate_text(text)


@pytest.mark.parametrize('source',['chat','panel'])
async def test_pin_failure_is_silent_in_chat_but_visible_in_panel(tmp_path,source):
    pinner=SimpleNamespace(send_and_pin=AsyncMock(side_effect=UserError('Закрепление не подтверждено [stage=PIN_VERIFY]')))
    with CommandStore(tmp_path/'db') as store:
        service=CommandService(store=store,pinner=pinner)
        if source=='chat':
            from twitchio import Message
            from twitch_bot.bot import StreamBot
            channel=SimpleNamespace(name='streamer',send=AsyncMock())
            message=Message(content='!закреп',author=SimpleNamespace(id='9',name='mod',is_mod=True),channel=channel,tags={})
            await StreamBot.event_message(SimpleNamespace(config=Config('client','token','streamer'),service=service),message)
            channel.send.assert_not_awaited()
        else:
            with pytest.raises(UserError,match='PIN_VERIFY'):
                await service.execute('!закреп',actor_id='9',can_manage=True,source=source)
        assert store.audit_entries()['entries'][0]['status']=='failed'
        pinner.send_and_pin.assert_awaited_once()


async def test_reconnection_does_not_send_pin_message():
    from twitch_bot.bot import StreamBot
    pinner=SimpleNamespace(send_and_pin=AsyncMock())
    bot=SimpleNamespace(config=Config('client','token','streamer'),service=CommandService(pinner=pinner))
    await StreamBot.event_ready(bot)
    await StreamBot.event_ready(bot)
    pinner.send_and_pin.assert_not_awaited()


@pytest.mark.parametrize('configured,scopes',[(False,{'user:write:chat'}),(True,set())])
async def test_warmup_skips_unconfigured_profile_or_missing_scope(tmp_path,monkeypatch,configured,scopes):
    profile=tmp_path/'profile'
    if configured:profile.mkdir()
    monkeypatch.setenv('PIN_BROWSER_PROFILE',str(profile))
    api=SimpleNamespace(bot_scopes=scopes,send_bot_message=AsyncMock())
    pin=ChatPin(Config('client','token','streamer'),api)
    pin.start=AsyncMock();pin.open_chat=AsyncMock()
    await pin.warmup()
    pin.start.assert_not_awaited();pin.open_chat.assert_not_awaited();api.send_bot_message.assert_not_awaited()


async def test_warmup_prepares_without_posting_and_pin_uses_exact_sent_id(tmp_path,monkeypatch):
    profile=tmp_path/'profile';profile.mkdir()
    monkeypatch.setenv('PIN_BROWSER_PROFILE',str(profile))
    api=SimpleNamespace(bot_scopes={'user:write:chat'},send_bot_message=AsyncMock(return_value='new-id'))
    pin=ChatPin(Config('client','token','streamer'),api)
    pin.start=AsyncMock();pin.open_chat=AsyncMock();pin.pin_id=AsyncMock()
    await pin.warmup()
    pin.start.assert_awaited_once();pin.open_chat.assert_awaited_once();api.send_bot_message.assert_not_awaited()
    assert await pin.send_and_pin('Text')=='new-id'
    api.send_bot_message.assert_awaited_once_with('Text');pin.pin_id.assert_awaited_once_with('new-id')


async def test_failed_warmup_does_not_disable_explicit_pin(tmp_path,monkeypatch):
    profile=tmp_path/'profile';profile.mkdir()
    monkeypatch.setenv('PIN_BROWSER_PROFILE',str(profile))
    api=SimpleNamespace(bot_scopes={'user:write:chat'},send_bot_message=AsyncMock(return_value='new-id'))
    pin=ChatPin(Config('client','token','streamer'),api)
    pin.start=AsyncMock();pin.open_chat=AsyncMock(side_effect=[UserError('Not ready'),None]);pin.pin_id=AsyncMock()
    await pin.warmup()
    api.send_bot_message.assert_not_awaited()
    assert await pin.send_and_pin('Text')=='new-id'
    api.send_bot_message.assert_awaited_once_with('Text')


async def test_pin_waits_for_warmup_without_racing_the_browser(tmp_path,monkeypatch):
    import asyncio
    profile=tmp_path/'profile';profile.mkdir()
    monkeypatch.setenv('PIN_BROWSER_PROFILE',str(profile))
    api=SimpleNamespace(bot_scopes={'user:write:chat'},send_bot_message=AsyncMock(return_value='new-id'))
    pin=ChatPin(Config('client','token','streamer'),api)
    started=asyncio.Event();release=asyncio.Event()
    async def start():
        started.set()
        await release.wait()
    pin.start=AsyncMock(side_effect=start);pin.open_chat=AsyncMock();pin.pin_id=AsyncMock()
    warming=asyncio.create_task(pin.warmup())
    await started.wait()
    sending=asyncio.create_task(pin.send_and_pin('Text'))
    await asyncio.sleep(0)
    assert pin.start.await_count==1
    api.send_bot_message.assert_not_awaited()
    release.set()
    await warming
    assert await sending=='new-id'
    api.send_bot_message.assert_awaited_once_with('Text')
