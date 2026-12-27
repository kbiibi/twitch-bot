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


@pytest.fixture
def api():
    client = Helix(Config('client','token','streamer'), None,
                   {'user_id':'9','scopes':['user:write:chat','moderator:manage:chat_messages']})
    client.channel_id = '42'
    client.request = AsyncMock()
    return client


async def test_send_pin_verifies_without_reposting(api):
    api.request.side_effect = [
        {'data':[{'is_sent':True,'message_id':'new'}]},
        {'data':[{'message_id':'old'}]},
    ]
    with pytest.raises(UserError, match='Сообщение отправлено'):
        await ChatPin(api).send_and_pin('Text')
    assert api.request.await_count == 2
    assert api.request.await_args_list[0].kwargs['body'] == {
        'broadcaster_id':'42','sender_id':'9','message':'Text','pin':True}
    assert api.request.await_args.args == ('GET','/chat/pins')


async def test_manage_pin(api):
    from unittest.mock import call
    service = CommandService(pinner=ChatPin(api))
    current = {'data':[{'message_id':'abc'}]}
    api.request.side_effect = [{}, current, current, {}, current, current, {}, {'data':[]}]

    async def run(args):
        return await service.execute('!закреп '+args, actor_id='9', can_manage=True)

    await run('id abc')
    await run('время 60')
    assert await run('статус') == ['Закреплено сообщение (ID abc)']
    await run('снять')
    assert await run('статус') == ['Нет закреплённого сообщения']
    params = {'broadcaster_id':'42','moderator_id':'9'}
    assert api.request.await_args_list == [
        call(method, '/chat/pins', params={**params, **query})
        for method, query in [('PUT', {'message_id':'abc'}), ('GET', {}), ('GET', {}),
                              ('PATCH', {'message_id':'abc', 'duration_seconds':60}),
                              ('GET', {}), ('GET', {}), ('DELETE', {'message_id':'abc'}), ('GET', {})]
    ]


async def test_confirmed_pin_and_missing_scope(api):
    pin = ChatPin(api)
    api.bot_scopes.clear()
    with pytest.raises(UserError, match='user:write:chat'):
        await pin.send_and_pin('Text')
    api.request.assert_not_awaited()
    api.bot_scopes.add('user:write:chat')
    with pytest.raises(UserError, match='moderator:manage:chat_messages'):
        await pin.send_and_pin('Text')
    api.request.assert_not_awaited()
    api.bot_scopes.add('moderator:manage:chat_messages')
    api.request.side_effect = [
        {'data':[{'is_sent':True,'message_id':'new'}]},
        {'data':[{'message_id':'new'}]},
    ]
    assert await pin.send_and_pin('Text') == 'new'


@pytest.mark.parametrize("command", ["!закреп снять", "!закреп время 60"])
async def test_no_current_pin_never_changes_another_message(api, command):
    api.request.return_value = {"data": []}
    with pytest.raises(UserError, match="нет закреплённого"):
        await CommandService(pinner=ChatPin(api)).execute(command, actor_id="7", can_manage=True, source="panel")
    assert api.request.await_count == 1
    assert api.request.await_args.args[0] == "GET"


@pytest.mark.parametrize("duration", [0, 29, 1801, -1])
async def test_invalid_duration_never_calls_twitch(api, duration):
    with pytest.raises(InputError):
        await CommandService(pinner=ChatPin(api)).execute(f"!закреп время {duration}", actor_id="7", can_manage=True)
    api.request.assert_not_awaited()


async def test_custom_pin_through_helix_once_with_rendered_text(tmp_path, api):
    from unittest.mock import call
    api.request.side_effect = [
        {"data": [{"is_sent": True, "message_id": "announcement"}]},
        {"data": [{"message_id": "announcement"}]},
    ]
    with CommandStore(tmp_path / "db") as store:
        service = CommandService(store=store, events=api, pinner=ChatPin(api))
        mod = {"actor_id": "9", "can_manage": True}
        await service.execute("!командадд !анонс --тип=закреп -- Сегодня на канале $(channel) — $(1:)", **mod)
        api.request.assert_not_awaited()
        result = await service.execute("!анонс Турнир в 19:00", **mod)
        assert result.confirmed and not result
        assert api.request.await_args_list == [
            call("POST", "/chat/messages", body={
                "broadcaster_id": "42", "sender_id": "9", "pin": True,
                "message": "Сегодня на канале streamer — Турнир в 19:00",
            }),
            call("GET", "/chat/pins", params={"broadcaster_id": "42", "moderator_id": "9"}),
        ]
