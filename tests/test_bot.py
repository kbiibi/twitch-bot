from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
import pytest

from twitch_bot.auth import validate_bot_token
from twitch_bot.bot import StreamBot
from twitch_bot.config import Config
from twitch_bot.errors import UserError
from twitch_bot.instance import InstanceLock
from twitch_bot.service import CommandService

@pytest.fixture
def config():
    return Config("client", "bot-secret", "streamer")

@pytest.mark.parametrize("command", [
    "!командадел !имя",
    "!закрепдел !имя", "!пиво", "!пивотоп", "!кредит",
])
async def test_privileged_and_previously_removed_commands_do_nothing(command):
    assert await CommandService().execute(command, actor_id="viewer") == []

async def test_unknown_saved_commands_do_not_execute():
    assert await CommandService().execute("!правила", actor_id="viewer") == []

@pytest.mark.parametrize("tags", [None,{}, {"mod":"0"}, {"mod":"1"}])
@pytest.mark.parametrize("command", ["!пинг", "!сколько 2+2"])
async def test_real_twitch_messages_without_roles_or_tags(config,tags,command):
    from twitchio import Message
    channel = SimpleNamespace(name="streamer",send=AsyncMock())
    # Intentionally no is_mod/badges attributes: the handler must not inspect roles.
    author = SimpleNamespace(id="9",name="viewer")
    message = Message(content=command,author=author,channel=channel,tags={})
    message._tags = tags
    await StreamBot.event_message(SimpleNamespace(config=config,service=CommandService()),message)
    channel.send.assert_not_awaited()

async def test_echo_and_other_channels_are_ignored(config):
    from twitchio import Message
    channel = SimpleNamespace(name="streamer",send=AsyncMock())
    message = Message(content="!пинг",author=SimpleNamespace(id="9",name="viewer"),channel=channel,tags={},echo=True)
    service = SimpleNamespace(execute=AsyncMock())
    bot = SimpleNamespace(config=config,service=service)
    await StreamBot.event_message(bot,message)
    message.echo = False
    channel.name = "other"
    await StreamBot.event_message(bot,message)
    service.execute.assert_not_awaited()

async def test_chat_only_token_passes_validation(config):
    class Response:
        status = 200
        async def __aenter__(self): return self
        async def __aexit__(self,*args): return False
        async def json(self):
            return {"client_id":"client","user_id":"9","scopes":["chat:read","chat:edit"]}
    session = SimpleNamespace(get=Mock(return_value=Response()))
    result = await validate_bot_token(config,session)
    assert result["user_id"] == "9"

def test_minimal_configuration_and_local_check(tmp_path,monkeypatch,capsys):
    import main
    import twitch_bot.config as module
    monkeypatch.setattr(module,"ROOT",tmp_path)
    for name in ["TWITCH_CLIENT_ID","TWITCH_BOT_TOKEN","TWITCH_CHANNEL","LOG_LEVEL"]:
        monkeypatch.delenv(name,raising=False)
    (tmp_path / ".env").write_text("TWITCH_CLIENT_ID=client\nTWITCH_BOT_TOKEN=oauth:secret\nTWITCH_CHANNEL=Streamer\n")
    monkeypatch.setattr("sys.argv",["main.py","--check"])
    assert main.main() == 0
    assert "Конфигурация исправна" in capsys.readouterr().out
    assert Config.load().channel == "streamer"
    assert "secret" not in repr(Config.load())

async def test_startup_preserves_legacy_tables(config,tmp_path,monkeypatch):
    import asyncio
    import main
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    legacy = tmp_path / "data/bot.sqlite3"
    import sqlite3
    connection = sqlite3.connect(legacy)
    connection.execute("CREATE TABLE old_data(value TEXT)")
    connection.execute("INSERT INTO old_data VALUES('keep')")
    connection.commit()
    connection.close()
    validate = AsyncMock(return_value={"user_id":"9","scopes":["chat:read","chat:edit"]})
    monkeypatch.setattr(main,"validate_bot_token",validate)
    bot = SimpleNamespace(start=AsyncMock(), service=CommandService(), chat_connected=False)
    monkeypatch.setattr(main, "start_panel", AsyncMock(return_value=SimpleNamespace(cleanup=AsyncMock())))
    monkeypatch.setattr(main,"StreamBot",Mock(return_value=bot))
    monkeypatch.setattr(asyncio.get_running_loop(),"add_signal_handler",lambda *args: None)
    await main.run(config)
    bot.start.assert_awaited_once()
    connection = sqlite3.connect(legacy)
    assert connection.execute("SELECT value FROM old_data").fetchone()[0] == "keep"
    connection.close()
    assert not list((tmp_path / "data").glob("*-wal"))

def test_single_instance_lock_releases(tmp_path):
    with InstanceLock("streamer",tmp_path):
        with pytest.raises(ValueError,match="уже запущен"):
            with InstanceLock("STREAMER",tmp_path): pass
    with InstanceLock("streamer",tmp_path): pass

async def test_unexpected_error_logs_locations_without_exception_secrets(config,caplog):
    from twitchio import Message
    service = SimpleNamespace(moderate=AsyncMock(return_value=False),execute=AsyncMock(side_effect=RuntimeError("PRIVATE-SECRET")))
    channel = SimpleNamespace(name="streamer",send=AsyncMock())
    message = Message(content="!пинг",author=SimpleNamespace(id="9",name="viewer"),channel=channel,tags={})
    await StreamBot.event_message(SimpleNamespace(config=config,service=service),message)
    assert "Код ошибки:" in channel.send.await_args.args[0]
    assert "bot.py:" in caplog.text
    assert "PRIVATE-SECRET" not in caplog.text

@pytest.mark.parametrize('role',['owner','mod_attribute','mod_tag','mod_badge','viewer'])
async def test_help_requires_owner_or_moderator(config,role):
    from twitchio import Message
    from twitch_bot.service import HELP
    channel=SimpleNamespace(name='streamer',send=AsyncMock())
    author=SimpleNamespace(id='9',name='streamer' if role=='owner' else 'viewer',
                           is_mod=role=='mod_attribute',badges={'moderator':'1'} if role=='mod_badge' else {})
    message=Message(content='!помощь',author=author,channel=channel,
                    tags={'mod':'1'} if role=='mod_tag' else {})
    await StreamBot.event_message(SimpleNamespace(config=config,service=CommandService()),message)
    if role=='viewer':
        channel.send.assert_not_awaited()
    else:
        reply=channel.send.await_args.args[0]
        assert reply == HELP
        assert '!казик' not in reply
        assert '!трек' not in reply and '!закрепадд' not in reply

@pytest.mark.parametrize('allowed',[False,True])
async def test_removed_music_and_pin_commands_do_nothing(allowed):
    service=CommandService()
    for command in ['!трек', '!закрепадд !x text']:
        assert await service.execute(command,actor_id='1',can_manage=allowed) == []

async def test_legacy_pin_templates_are_inactive(tmp_path):
    import sqlite3
    from twitch_bot.custom_commands import CommandStore
    path=tmp_path/'legacy.sqlite3'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE pin_commands(name TEXT PRIMARY KEY,text TEXT,created_by TEXT)')
        connection.execute("INSERT INTO pin_commands VALUES('oldpin','old text','1')")
    with CommandStore(path) as store:
        assert await CommandService(store=store).execute('!oldpin',actor_id='1',can_manage=True) == []
        assert store.connection.execute('SELECT text FROM pin_commands').fetchone()[0]=='old text'

async def test_plain_replies_cannot_send_slash_commands():
    from twitch_bot.bot import send_replies
    channel=SimpleNamespace(send=AsyncMock())
    await send_replies(channel,['/pin text','/ban user'])
    assert [call.args[0] for call in channel.send.await_args_list]==['Сообщение: /pin text','Сообщение: /ban user']

@pytest.mark.parametrize("can_manage", [False, True])
@pytest.mark.parametrize("command", [
    "!я крутой", "!пони", "!пинг", "!сколько 2+2", "!казик 5",
    "!додеп", "!кража @viewer", "!казтоп", "!число 1 500", "237",
])
async def test_removed_viewer_features_are_ignored(command, can_manage):
    service = CommandService()
    assert await service.execute(command, actor_id="viewer", can_manage=can_manage) == []

def test_help_excludes_removed_commands():
    from twitch_bot.service import HELP
    names = set(HELP.replace("Команды: ", "").split(" | "))
    assert not names.intersection({
        "!я", "!пони", "!пинг", "!сколько", "!казик",
        "!додеп", "!кража", "!казтоп", "!число",
    })
    assert {"!помощь", "!пулл", "!пред", "!командадд", "!ам"} <= names
