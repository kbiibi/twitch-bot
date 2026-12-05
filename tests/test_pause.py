from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from twitchio import Message
from twitch_bot.bot import StreamBot
from twitch_bot.config import Config
from twitch_bot.custom_commands import CommandStore
from twitch_bot.errors import UserError
from twitch_bot.service import CommandService, HELP


async def test_pause_resume_and_help():
    service = CommandService()
    assert 'отключён' in (await service.execute('!выкл',actor_id='1',can_manage=True))[0]
    for command in ['!пинг','!помощь','!казик 1','!вкл','обычный чат']:
        assert await service.execute(command,actor_id='viewer') == []
    assert await service.execute('!помощь',actor_id='1',can_manage=True) == []
    assert await service.execute('!ВКЛ\u200b',actor_id='1',can_manage=True) == ['Бот включён']
    assert await service.execute('!пинг',actor_id='viewer') == []
    assert '!вкл' in HELP and '!выкл' in HELP


@pytest.mark.parametrize('command',['!вкл','!выкл'])
async def test_viewer_cannot_control_bot(command):
    service = CommandService()
    assert await service.execute(command,actor_id='viewer') == []
    assert service.enabled


async def test_bad_control_arguments_do_not_change_state():
    service = CommandService()
    with pytest.raises(UserError):
        await service.execute('!выкл сейчас',actor_id='1',can_manage=True)
    assert service.enabled
    await service.execute('!выкл',actor_id='1',can_manage=True)
    with pytest.raises(UserError):
        await service.execute('!вкл сейчас',actor_id='1',can_manage=True)
    assert not service.enabled




@pytest.mark.parametrize('role',['owner','moderator','viewer'])
async def test_paused_chat_can_only_be_resumed_by_channel_managers(role):
    service=CommandService()
    service.enabled=False
    channel=SimpleNamespace(name='streamer',send=AsyncMock())
    author=SimpleNamespace(id='1',name='streamer' if role=='owner' else 'viewer',is_mod=role=='moderator')
    message=Message(content='!вкл',author=author,channel=channel,tags={})
    await StreamBot.event_message(SimpleNamespace(config=Config('id','token','streamer'),service=service),message)
    assert service.enabled == (role!='viewer')
    if role=='viewer':
        channel.send.assert_not_awaited()
    else:
        channel.send.assert_awaited_once_with('Бот включён')




@pytest.mark.parametrize('role',['owner','moderator','viewer'])
async def test_casino_controls_check_chat_roles(role):
    service=CommandService()
    channel=SimpleNamespace(name='streamer',send=AsyncMock())
    author=SimpleNamespace(id='1',name='streamer' if role=='owner' else 'user',is_mod=role=='moderator')
    message=Message(content='!казвыкл',author=author,channel=channel,tags={})
    bot=SimpleNamespace(config=Config('id','token','streamer'),service=service)
    await StreamBot.event_message(bot,message)
    assert service.casino_enabled == (role=='viewer')
    message.content='!казвкл'
    await StreamBot.event_message(bot,message)
    assert service.casino_enabled
    if role=='viewer':
        channel.send.assert_not_awaited()
    else:
        assert channel.send.await_count == 2


@pytest.mark.parametrize('command',['!казвкл','!казвыкл'])
async def test_casino_switch_rejects_arguments_without_changing_state(command):
    service=CommandService()
    with pytest.raises(UserError,match='Формат'):
        await service.execute(command+' bad',actor_id='admin',can_manage=True)
    assert service.casino_enabled


async def test_twitch_automod_does_not_disable_local_word_moderation(tmp_path):
    with CommandStore(tmp_path/'rules.sqlite3') as store:
        store.set_rule('bad',60,'1')
        moderator=SimpleNamespace(enabled=True,punish=AsyncMock())
        api=SimpleNamespace(set_automod=AsyncMock())
        service=CommandService(store=store,moderator=moderator,events=api)
        assert await service.execute('!ам офф',actor_id='1',can_manage=True)==['Twitch AutoMod отключён (уровень 0)']
        api.set_automod.assert_awaited_once_with(False)
        assert await service.moderate('bad',actor_id='viewer',protected=False)
        moderator.punish.assert_awaited_once_with('viewer',60)
        assert len(store.rules())==1
        await service.execute('!выкл',actor_id='1',can_manage=True)
        assert await service.execute('!ам',actor_id='1',can_manage=True)==[]
        assert api.set_automod.await_count==1
        await service.execute('!вкл',actor_id='1',can_manage=True)
        assert await service.execute('!ам',actor_id='1',can_manage=True)==['Twitch AutoMod включён (уровень 1)']
        api.set_automod.assert_awaited_with(True)
        assert '!ам' in HELP


@pytest.mark.parametrize('role',['owner','moderator','viewer'])
async def test_chat_twitch_automod_permissions(role):
    api=SimpleNamespace(set_automod=AsyncMock())
    service=CommandService(events=api)
    channel=SimpleNamespace(name='streamer',send=AsyncMock())
    author=SimpleNamespace(id='1',name='streamer' if role=='owner' else 'user',is_mod=role=='moderator')
    message=Message(content='!АМ ОФФ',author=author,channel=channel,tags={})
    bot=SimpleNamespace(config=Config('client','token','streamer'),service=service)
    await StreamBot.event_message(bot,message)
    message.content='!ам'
    await StreamBot.event_message(bot,message)
    if role=='viewer':
        channel.send.assert_not_awaited()
        api.set_automod.assert_not_awaited()
    else:
        assert [call.args for call in api.set_automod.await_args_list]==[(False,),(True,)]
        assert channel.send.await_count==2


async def test_twitch_automod_bad_arguments_and_failures():
    api=SimpleNamespace(set_automod=AsyncMock(side_effect=UserError('Twitch denied')))
    service=CommandService(events=api)
    with pytest.raises(UserError,match='Формат'):
        await service.execute('!ам nonsense',actor_id='1',can_manage=True)
    api.set_automod.assert_not_awaited()
    assert await service.execute('!ам nonsense',actor_id='viewer')==[]
    with pytest.raises(UserError,match='Twitch denied'):
        await service.execute('!ам офф',actor_id='1',can_manage=True)
    assert api.set_automod.await_count==1
