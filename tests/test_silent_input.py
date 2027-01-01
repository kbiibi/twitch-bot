from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from twitchio import Message
from twitch_bot.bot import StreamBot
from twitch_bot.config import Config
from twitch_bot.custom_commands import CommandStore
from twitch_bot.errors import UserError
from twitch_bot.service import CommandService


@pytest.mark.parametrize('command',[
    '!банс', '!банс "bad', '!банс bad 999d', '!банс удалить missing',
    '!командадд', '!командадд !помощь text', '!командадд !text duplicate',
    '!командел', '!командел !missing', '!преддел !missing',
    '!пулл', '!пред Т | Да | Да', '!предадд !bad Т | Да | Нет | 31м',
    '!предвин 0', '!предз extra', '!эндпред extra', '!эндпулл extra',
    '!ам wrong', '!ам блок', '!ам блок x', '!выкл extra', '!казвыкл extra',
    '!titlen !name', '!titlen !x bad\x00title', '!titlen !x '+'a'*141, '!titlen удалить !category',
    '!gamen !name', '!mc extra', '!t bad\x00title', '!t '+'a'*141,
    '!число 10 1', '!text extra', '!category extra', '!prediction extra', '!помощь extra',
])
async def test_invalid_admin_input_is_silent_and_does_not_mutate(tmp_path,command):
    from twitch_bot.helix import Helix, AUTOMOD_SCOPE, BLOCKED_TERMS_SCOPE
    with CommandStore(tmp_path/'db.sqlite3') as store:
        store.add('text','original','1')
        store.add_category('category','Minecraft','1')
        store.add_prediction('prediction','Т',['Да','Нет'],'1')
        api=Helix(Config('client','token','streamer'),None,
                  {'user_id':'7','scopes':[AUTOMOD_SCOPE,BLOCKED_TERMS_SCOPE]})
        api.channel_id='42'
        api.request=AsyncMock()
        channel=SimpleNamespace(name='streamer',send=AsyncMock())
        message=Message(content=command,author=SimpleNamespace(id='1',name='streamer'),channel=channel,tags={})
        service=CommandService(store=store,events=api)
        await StreamBot.event_message(SimpleNamespace(config=Config('client','token','streamer'),service=service),message)
        channel.send.assert_not_awaited()
        api.request.assert_not_awaited()
        assert store.get('text')=='original'
        assert store.get_category('category')=='Minecraft'
        assert store.get_prediction('prediction') is not None
        assert not store.rules() and service.enabled and service.casino_enabled




async def test_automod_failure_only_logged(caplog):
    api=SimpleNamespace(set_automod=AsyncMock(side_effect=UserError('Twitch не подтвердил действие')))
    channel=SimpleNamespace(name='streamer',send=AsyncMock())
    message=Message(content='!ам офф',author=SimpleNamespace(id='1',name='streamer'),channel=channel,tags={})
    await StreamBot.event_message(SimpleNamespace(config=Config('client','token','streamer'),service=CommandService(events=api)),message)
    channel.send.assert_not_awaited()
    assert 'Twitch не подтвердил действие' in caplog.text


@pytest.mark.parametrize("command", ["!амагр 1", "!амдом 0", "!амумн 2"])
async def test_automod_filter_chat_is_silent(command, caplog):
    api = SimpleNamespace(set_automod_filter=AsyncMock())
    channel = SimpleNamespace(name="streamer", send=AsyncMock())
    author = SimpleNamespace(id="1", name="streamer")
    message = Message(content=command, author=author, channel=channel, tags={})
    bot = SimpleNamespace(config=Config("client", "token", "streamer"), service=CommandService(events=api))
    await StreamBot.event_message(bot, message)
    api.set_automod_filter.side_effect = UserError("AutoMod failed")
    await StreamBot.event_message(bot, message)
    assert api.set_automod_filter.await_count == 2
    channel.send.assert_not_awaited()
    assert "AutoMod failed" in caplog.text
