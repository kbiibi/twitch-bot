from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
import pytest
from aiohttp.test_utils import TestClient, TestServer
from twitch_bot.chat_console import ChatConsole
from twitch_bot.bot import StreamBot
from twitch_bot.config import Config
from twitch_bot.custom_commands import CommandStore
from twitch_bot.errors import UserError
from twitch_bot.helix import Helix
from twitch_bot.service import CommandService
from twitch_bot.web import create_app


def console(*, owner=False, capacity=300):
    config=Config("client","bot-secret","streamer",channel_token="owner-secret" if owner else "")
    api=SimpleNamespace(send_owner_message=AsyncMock(return_value="owner-id"))
    return ChatConsole(config,api,{"login":"my_bot","user_id":"9"},clock=lambda:10,capacity=capacity)


def incoming(id="a", channel="streamer", login="viewer", text="Привет"):
    return f"@id={id};display-name={login};badges=moderator/1 :{login}!{login}@{login}.tmi.twitch.tv PRIVMSG #{channel} :{text}"


def test_chat_is_bounded_deduplicated_and_excludes_auth_and_other_channels():
    chat=console(capacity=2)
    chat.ingest("PASS oauth:PRIVATE\r\n"+incoming(channel="other")+"\r\n"+incoming())
    chat.ingest(incoming()+"\r\n"+incoming("b")+"\r\n"+incoming("c"))
    data=chat.snapshot()
    assert [row["id"] for row in data["messages"]]==["twitch:b","twitch:c"]
    assert "PRIVATE" not in str(data)
    assert data["messages"][0]["role"]=="moderator"
    assert not data["owner_configured"]


def test_incremental_updates_delete_timeout_clear_and_reset():
    chat=console()
    first=chat.snapshot()
    chat.ingest(incoming())
    update=chat.snapshot(after=first["cursor"],stream=first["stream"])
    assert not update["reset"] and len(update["events"])==1
    chat.ingest("@target-msg-id=a :tmi.twitch.tv CLEARMSG #streamer :Привет")
    assert chat.snapshot()["messages"][0]["deleted"]
    assert chat.snapshot()["messages"][0]["text"]=="Сообщение удалено"
    chat.ingest(incoming("b"))
    chat.ingest("@ban-duration=60 :tmi.twitch.tv CLEARCHAT #streamer :viewer")
    assert all(row["deleted"] for row in chat.snapshot()["messages"])
    chat.ingest(":tmi.twitch.tv CLEARCHAT #streamer")
    assert len(chat.snapshot()["messages"])==1
    assert chat.snapshot()["messages"][0]["kind"]=="system"
    chat.changes.clear()
    chat.publish("clear")
    assert chat.snapshot(after=0,stream=chat.stream)["reset"]


def test_deletion_before_late_message_does_not_resurrect_text():
    chat=console()
    chat.ingest("@target-msg-id=a :tmi.twitch.tv CLEARMSG #streamer :deleted")
    chat.ingest(incoming())
    assert chat.snapshot()["messages"][0]["text"]=="Сообщение удалено"


async def test_bot_send_uses_existing_channel_and_echo_does_not_execute_commands():
    chat=console()
    channel=SimpleNamespace(name="streamer",send=AsyncMock())
    bot=SimpleNamespace(chat_connected=True,get_channel=Mock(return_value=channel),
        chat_console=chat,config=chat.config,service=SimpleNamespace(execute=AsyncMock()))
    chat.attach(bot)
    result=await chat.send(" hello ", "bot")
    channel.send.assert_awaited_once_with("hello")
    assert result["sender"]=="my_bot"
    assert chat.snapshot()["messages"]==[]
    await StreamBot.event_message(bot,SimpleNamespace(echo=True,channel=channel,author=None,content="hello"))
    assert chat.snapshot()["messages"][0]["login"]=="my_bot"
    bot.service.execute.assert_not_awaited()
    with pytest.raises(UserError,match="2 секунды"):
        await chat.send("again","bot")


@pytest.mark.parametrize("text,sender", [
    ("","bot"), ("x"*451,"bot"), ("a\nb","bot"), ("a\rb","bot"), ("a\x00b","bot"),
    (".unsupported","bot"), (".ban viewer","bot"), ("hi","arbitrary"), ("hi",[]), (None,"bot")
])
async def test_invalid_input_never_calls_a_sender(text,sender):
    chat=console(owner=True)
    channel=SimpleNamespace(send=AsyncMock())
    chat.attach(SimpleNamespace(chat_connected=True,get_channel=lambda name:channel))
    with pytest.raises(UserError):
        await chat.send(text,sender)
    chat.events.send_owner_message.assert_not_awaited()
    channel.send.assert_not_awaited()


async def test_disconnection_and_missing_owner_token_are_clear_errors():
    chat=console()
    with pytest.raises(UserError,match="не подключён"):
        await chat.send("hello","bot")
    with pytest.raises(UserError,match="TWITCH_CHANNEL_TOKEN"):
        await chat.send("hello","owner")
    chat.events.send_owner_message.assert_not_awaited()


async def test_owner_success_is_deduplicated_against_irc():
    chat=console(owner=True)
    result=await chat.send("hello","owner")
    assert result["sender"]=="streamer"
    chat.events.send_owner_message.assert_awaited_once_with("hello")
    chat.ingest(incoming("owner-id",login="streamer",text="hello"))
    rows=chat.snapshot()["messages"]
    assert len(rows)==1 and rows[0]["role"]=="owner"


async def test_owner_failure_never_inserts_fake_success_or_leaks_exception():
    chat=console(owner=True)
    chat.events.send_owner_message.side_effect=RuntimeError("PRIVATE")
    with pytest.raises(UserError) as exc:
        await chat.send("hello","owner")
    assert "PRIVATE" not in str(exc.value)
    assert chat.snapshot()["messages"]==[]


@pytest.mark.parametrize("user_id,client,scope,allowed",[
    ("42","client","user:write:chat",True),
    ("99","client","user:write:chat",False),
    ("42","wrong","user:write:chat",False),
    ("42","client","chat:edit",False),
])
async def test_owner_helix_requires_real_owner_same_app_and_write_scope(user_id,client,scope,allowed):
    class Response:
        status=200
        async def __aenter__(self):return self
        async def __aexit__(self,*args):return False
        async def json(self):return {"user_id":user_id,"client_id":client,"scopes":[scope]}
    config=replace(Config("client","bot-secret","streamer"),channel_token="owner-secret")
    api=Helix(config,SimpleNamespace(get=Mock(return_value=Response())),{"user_id":"9"})
    api.channel_id="42"
    api.request=AsyncMock(return_value={"data":[{"is_sent":True,"message_id":"sent-id"}]})
    if allowed:
        assert await api.send_owner_message("hello")=="sent-id"
        api.request.assert_awaited_once_with("POST","/chat/messages",token="owner-secret",
            body={"broadcaster_id":"42","sender_id":"42","message":"hello"})
    else:
        with pytest.raises(UserError):
            await api.send_owner_message("hello")
        api.request.assert_not_awaited()


@pytest.mark.parametrize("data",[[],[{"is_sent":False,"message_id":"x"}],[{"is_sent":True}],[{"is_sent":True,"message_id":True}]])
async def test_dropped_or_unconfirmed_helix_messages_are_not_success(data):
    api=Helix(Config("client","secret","streamer"),None,{"user_id":"42"})
    api.owner_access=AsyncMock(return_value=("42","owner-secret"))
    api.request=AsyncMock(return_value={"data":data})
    with pytest.raises(UserError):
        await api.send_owner_message("hello")


async def test_chat_api_uses_auth_and_shared_live_console_even_when_commands_paused(tmp_path):
    chat=console(owner=True)
    with CommandStore(tmp_path/"bot.sqlite3") as store:
        service=CommandService(store=store)
        service.enabled=False
        async with TestClient(TestServer(create_app(service,"streamer","secret",chat_console=chat))) as client:
            assert (await client.get("/api/chat")).status==401
            assert (await client.post("/api/chat/send",json={"text":"hello","sender":"owner"})).status==401
            chat.events.send_owner_message.assert_not_awaited()
            await client.post("/api/login",json={"password":"secret"})
            chat.ingest(incoming())
            response=await client.get("/api/chat")
            assert response.status==200
            data=await response.json()
            assert len(data["messages"])==1 and data["owner_configured"]
            assert (await client.post("/api/chat/send",json={"text":"hello","sender":"owner"})).status==200
            assert (await client.get("/api/chat",params={"after":"-1"})).status==400
            assert (await client.get("/api/chat",params={"stream":"x"*65})).status==400
            assert not service.enabled


async def test_real_raw_hook_populates_console_and_still_records_moderation():
    chat=console()
    observer=SimpleNamespace(feed=Mock())
    bot=SimpleNamespace(chat_console=chat,moderation_observer=observer)
    await StreamBot.event_raw_data(bot,incoming())
    assert chat.snapshot()["messages"][0]["login"]=="viewer"
    observer.feed.assert_called_once()
    await StreamBot.event_raw_data(bot,"@target-msg-id=a :tmi.twitch.tv CLEARMSG #streamer :deleted")
    assert chat.snapshot()["messages"][0]["deleted"]


async def test_ready_event_updates_actual_bot_login():
    chat=console()
    bot=SimpleNamespace(chat_console=chat,config=chat.config,nick="actual_bot")
    await StreamBot.event_ready(bot)
    assert chat.bot_login=="actual_bot"


async def test_console_api_without_running_bot_reports_unavailable(tmp_path):
    with CommandStore(tmp_path/"bot.sqlite3") as store:
        async with TestClient(TestServer(create_app(CommandService(store=store),"streamer","secret"))) as client:
            await client.post("/api/login",json={"password":"secret"})
            assert (await client.get("/api/chat")).status==503
            assert (await client.post("/api/chat/send",json={"text":"hello","sender":"bot"})).status==503


async def test_slash_is_not_sent_as_chat_and_success_is_local_only():
    chat=console(owner=True)
    chat.events.execute_slash=AsyncMock(return_value='/mod — выполнено')
    result=await chat.send('/mod viewer','owner')
    chat.events.execute_slash.assert_awaited_once_with('/mod viewer','owner')
    chat.events.send_owner_message.assert_not_awaited()
    assert result['sender']=='streamer'
    assert chat.snapshot()['messages'][0]['kind']=='system'


async def test_failed_slash_never_creates_success_message():
    chat=console(owner=True)
    chat.events.execute_slash=AsyncMock(side_effect=UserError('Нет прав'))
    with pytest.raises(UserError):
        await chat.send('/mod viewer','owner')
    assert not chat.messages


async def test_slash_http_requires_login_and_preserves_sender(tmp_path):
    chat=console(owner=True)
    chat.events.execute_slash=AsyncMock(return_value='/unmod — выполнено')
    with CommandStore(tmp_path/'commands.sqlite3') as store:
        async with TestClient(TestServer(create_app(CommandService(store=store),'streamer','secret',chat_console=chat))) as client:
            payload={'text':'/unmod viewer','sender':'owner'}
            assert (await client.post('/api/chat/send',json=payload)).status==401
            chat.events.execute_slash.assert_not_awaited()
            await client.post('/api/login',json={'password':'secret'})
            response=await client.post('/api/chat/send',json=payload)
            assert response.status==200
            chat.events.execute_slash.assert_awaited_once_with('/unmod viewer','owner')
            chat.events.send_owner_message.assert_not_awaited()


async def test_messages_sent_by_bot_api_do_not_execute_commands():
    chat=console()
    service=SimpleNamespace(execute=AsyncMock())
    bot=SimpleNamespace(chat_console=chat,config=chat.config,service=service)
    message=SimpleNamespace(echo=False,author=SimpleNamespace(name='my_bot',id='9',is_mod=True),channel=SimpleNamespace(name='streamer'),content='!выкл')
    await StreamBot.event_message(bot,message)
    service.execute.assert_not_awaited()


async def test_owner_commands_still_work_when_bot_account_is_owner():
    chat=console();chat.bot_login='streamer'
    service=SimpleNamespace(execute=AsyncMock(return_value=[]))
    bot=SimpleNamespace(chat_console=chat,config=chat.config,service=service)
    message=SimpleNamespace(echo=False,author=SimpleNamespace(name='streamer',id='42',is_mod=True),channel=SimpleNamespace(name='streamer',send=AsyncMock()),content='!помощь')
    await StreamBot.event_message(bot,message)
    service.execute.assert_awaited_once()


async def test_bot_action_uses_trusted_me_transport():
    chat = console()
    channel = SimpleNamespace(send=AsyncMock(), send_me=AsyncMock())
    chat.attach(SimpleNamespace(chat_connected=True, get_channel=lambda name: channel))
    result = await chat.send(' машет чату ', 'bot', action=True)
    assert result['sender'] == 'my_bot'
    channel.send_me.assert_awaited_once_with('машет чату')
    channel.send.assert_not_awaited()


@pytest.mark.parametrize('text,sender,action', [
    ('привет', 'bot', 'yes'), ('привет', 'bot', 1), ('привет', 'owner', True),
    ('/ban viewer', 'bot', True), ('.ban viewer', 'bot', True),
])
async def test_invalid_action_cannot_invoke_chat_or_moderation(text, sender, action):
    chat = console(owner=True)
    channel = SimpleNamespace(send=AsyncMock(), send_me=AsyncMock())
    chat.events.execute_slash = AsyncMock()
    chat.attach(SimpleNamespace(chat_connected=True, get_channel=lambda name: channel))
    with pytest.raises(UserError):
        await chat.send(text, sender, action=action)
    channel.send.assert_not_awaited()
    channel.send_me.assert_not_awaited()
    chat.events.execute_slash.assert_not_awaited()
    chat.events.send_owner_message.assert_not_awaited()


async def test_manual_bot_moderator_commands_after_access_restored(tmp_path):
    chat = console()
    api = Helix(chat.config, None, {"user_id": "9", "scopes": ["user:write:chat"]})
    api.channel_id = "42"
    api.get_title = AsyncMock(return_value="Стрим")
    channel = SimpleNamespace(name="streamer", send=AsyncMock())
    with CommandStore(tmp_path / "chat.sqlite") as store:
        service = CommandService(store=store, events=api)
        bot = SimpleNamespace(chat_console=chat, config=chat.config, service=service)

        async def receive(text, mid, login="my_bot"):
            author = SimpleNamespace(name=login, id="9", is_mod=True)
            await StreamBot.event_message(bot, SimpleNamespace(echo=False, author=author,
                channel=channel, content=text, tags={"id": mid, "mod": "1"}))

        service.staff_chat_enabled = False
        await receive("!t", "1")
        await receive("!командадд !123 123", "2")
        channel.send.assert_not_awaited()
        assert store.get("123") is None
        service.staff_chat_enabled = True
        await receive("!t", "3")
        channel.send.assert_awaited_once_with("Название стрима: Стрим")
        await receive("!командадд !123 123", "4")
        assert store.get("123") == "123"
        await receive("!123", "5", "other_mod")
        channel.send.assert_called_with("123")

        async def post(*args, **kwargs):
            await receive("!выкл", "6")
            return {"data": [{"is_sent": True, "message_id": "6"}]}

        api.request = post
        await api.send_bot_message("!выкл")
        await receive("!выкл", "6")
        assert service.enabled
